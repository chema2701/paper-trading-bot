"""Train/freeze -> evaluate once -> offline prediction. No execution integration."""
import json
import subprocess
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from .common import VERSION, ResearchError, digest, load_json, save_json, sha, versions, utc
from .data import audit_dataset, audit_frame, load_dataset
from .features import FEATURES, TARGETS, contract, labeled, variables
from .metrics import probability_metrics, session_bootstrap_difference
from .model import (calibrate, calibrated_probabilities, fit_family, predict_frame,
                    raw_probabilities, tune_on_training)
from .replay import benchmarks, replay
from .splits import STAGES, eligible_symbols, partition, plan


def prepare(data_root, cfg):
    bars, calendar, audit, manifest = audit_dataset(data_root)
    if manifest['feed'] != cfg['feed'] or manifest['universe'] != cfg['universe']:
        raise ResearchError('Config and data feed/universe mismatch.')
    if utc(manifest['start']) != utc(cfg['start']) or utc(manifest['end_exclusive']) != utc(cfg['end']):
        raise ResearchError('Config dates differ from manifest; rebuild explicitly.')
    split_plan = plan(calendar, cfg)
    frame = labeled(bars, cfg)
    eligible, eligibility = eligible_symbols(bars, frame, split_plan, cfg, calendar)
    frame = frame[frame.symbol.isin(eligible)].copy()
    partitions, summary = partition(frame, split_plan)
    for stage, minimum in zip(STAGES, cfg['min_samples']):
        if len(partitions[stage]) < minimum:
            raise ResearchError(f'{stage}: {len(partitions[stage])} consecutive samples; require {minimum}. No training on insufficient data.')
    return bars, calendar, manifest, partitions, summary, split_plan, eligible, eligibility


def source_hashes():
    return {p.name: sha(p) for p in sorted(Path(__file__).parent.glob('*.py'))}


def train(data_root, run_root, cfg):
    run = Path(run_root)
    run.mkdir(parents=True, exist_ok=False)
    save_json(run / 'config.json', cfg)
    save_json(run / 'status.json', dict(status='training_started', test_opened=False))
    start = time.monotonic()
    try:
        bars, calendar, manifest, parts, summary, split_plan, eligible, eligibility = prepare(data_root, cfg)
        # From here until frozen.json is written, no test values are inspected.
        tr, select, cal, policy = [parts[s] for s in STAGES[:-1]]
        print(f'Prepared {len(eligible)} tradable symbols; temporal sample counts: {[len(parts[s]) for s in STAGES]}', flush=True)
        payload, experiments, selection = {}, [], {}
        with threadpool_limits(limits=1):
            for family in ['prior', 'logistic', 'mlp']:
                params = {}
                if family != 'prior':
                    params, history = tune_on_training(tr, family, cfg)
                    experiments.extend(history)
                model = fit_family(tr, family, params, cfg)
                raw = raw_probabilities(model, select)
                selection[family] = {t: probability_metrics(select[t], raw[t], select.session) for t in TARGETS}
                payload[family] = calibrate(model, cal, cfg)
            champion = min(selection, key=lambda f: selection[f]['net_positive']['log_loss'])
            policy_trials, thresholds = {}, {}
            for family, model in payload.items():
                pred = predict_frame(model, policy)
                trials = []
                for threshold in cfg['thresholds']:
                    metrics, _, _, _ = replay(pred, bars, calendar[calendar.session.isin(split_plan['validation_policy']['sessions'])], cfg, threshold)
                    trials.append(metrics)
                qualified = [m for m in trials if m['trades'] >= 25 and m['net_pnl_usd'] > 0]
                chosen = (max(qualified, key=lambda m: (m['net_pnl_usd'], -m['max_drawdown'], m['threshold']))
                          if qualified else next(m for m in trials if m['threshold'] > 1))
                thresholds[family] = chosen['threshold']
                policy_trials[family] = trials
        frozen = dict(version=VERSION, config=cfg, feature_contract=contract(cfg),
                      dataset_sha256=manifest['bars_sha256'], dataset_manifest_sha256=sha(Path(data_root)/'manifest.json'),
                      split_plan=split_plan, partitions=summary, eligible_symbols=eligible,
                      universe_eligibility=eligibility, champion=champion, thresholds=thresholds,
                      selection_criterion='lowest raw net-positive log loss on validation_select; ties preserve simpler family',
                      policy_criterion='positive validation_policy PnL with >=25 trades; otherwise no-trade 1.01',
                      calibration='regularized Platt logit fit on separate validation_calibrate; prior stays TR prevalence',
                      costs_are_assumptions=True, test_used_for_selection=False,
                      validation_selection=selection, policy_trials=policy_trials, experiments=experiments,
                      versions=versions(), seed=cfg['seed'], source_hashes=source_hashes(),
                      duration_seconds=time.monotonic()-start,
                      model_details={f: dict(params=m['params'], fit_rows=m['fit_rows'],
                                             warnings=m['warnings'], prior=m['prior'],
                                             training_loss_curves={t: getattr(o, 'loss_curve_', None) for t,o in m['models'].items()})
                                     for f,m in payload.items()})
        save_json(run / 'feature_contract.json', contract(cfg))
        joblib.dump(dict(models=payload, contract=contract(cfg)), run / 'bundle.joblib', compress=3)
        frozen['bundle_sha256'] = sha(run / 'bundle.joblib')
        save_json(run / 'frozen.json', frozen)
        save_json(run / 'status.json', dict(status='frozen_before_final_test', test_opened=False))
        return frozen
    except ResearchError as e:
        save_json(run / 'status.json', dict(status='blocked', test_opened=False, reason=str(e)))
        raise


def load_run(run_root):
    run = Path(run_root)
    frozen = load_json(run / 'frozen.json')
    if frozen['version'] != VERSION or frozen['feature_contract'] != contract(frozen['config']):
        raise ResearchError('Artifact feature/version contract mismatch.')
    if sha(run / 'bundle.joblib') != frozen['bundle_sha256']:
        raise ResearchError('Model/scaler artifact hash mismatch. Load trusted local artifacts only.')
    if frozen['versions']['packages'] != versions()['packages']:
        raise ResearchError('Dependency versions differ; use the pinned isolated research environment.')
    if frozen['source_hashes'] != source_hashes():
        raise ResearchError('Research source changed since freeze; use the recorded source commit/version.')
    bundle = joblib.load(run / 'bundle.joblib')
    if bundle['contract'] != frozen['feature_contract']:
        raise ResearchError('Serialized feature contract mismatch.')
    return frozen, bundle['models']


def evaluate(data_root, run_root, output=None):
    run = Path(run_root)
    frozen, models = load_run(run)
    cfg = frozen['config']
    # An exact replay is allowed, but recorded explicitly, never a new untouched test.
    target = Path(output) if output else run / 'evaluation'
    target.mkdir(parents=True, exist_ok=False)
    if sha(Path(data_root)/'bars.csv.gz') != frozen['dataset_sha256']:
        raise ResearchError('Evaluation dataset differs from frozen experiment.')
    bars, calendar, manifest, parts, summary, split_plan, eligible, eligibility = prepare(data_root, cfg)
    if split_plan != frozen['split_plan'] or eligible != frozen['eligible_symbols']:
        raise ResearchError('Frozen temporal plan/eligibility mismatch.')
    prior_accesses = load_json(run / 'test_access.json') if (run / 'test_access.json').exists() else []
    prior_accesses.append(dict(at=str(pd.Timestamp.now(tz='UTC')), output=str(target),
                              frozen_sha256=sha(run / 'frozen.json'), exact_replay=bool(prior_accesses)))
    save_json(run / 'test_access.json', prior_accesses)
    test = parts['test']
    report = dict(version=VERSION, champion=frozen['champion'], partition=summary['test'],
                  source='authentic Alpaca historical bars; financial simulations use assumed costs',
                  first_test_access=len(prior_accesses) == 1, frozen_sha256=sha(run / 'frozen.json'), models={})
    with threadpool_limits(limits=1):
        reference = calibrated_probabilities(models['prior'], test)
        for family, model in models.items():
            pred = predict_frame(model, test)
            raw = raw_probabilities(model, test)
            probabilities = dict(up_5m=pred.p_up_5m.to_numpy(), net_positive=pred.p_net.to_numpy())
            metrics = {t: dict(calibrated=probability_metrics(test[t], probabilities[t], test.session),
                               raw=probability_metrics(test[t], raw[t], test.session),
                               brier_difference_to_prior=session_bootstrap_difference(
                                   test[t], probabilities[t], reference[t], test.session, cfg['seed'])) for t in TARGETS}
            backtest, trades, equity, fills = replay(pred, bars, calendar[calendar.session.isin(split_plan['test']['sessions'])], cfg, frozen['thresholds'][family])
            stressed, _, _, _ = replay(pred, bars, calendar[calendar.session.isin(split_plan['test']['sessions'])], cfg, frozen['thresholds'][family], cost_multiplier=2.)
            prefix = target / family
            prefix.mkdir()
            pred.to_csv(prefix / 'predictions.csv.gz', index=False, compression={'method':'gzip','mtime':0})
            trades.to_csv(prefix / 'trades.csv', index=False)
            equity.to_csv(prefix / 'equity.csv.gz', index=False, compression={'method':'gzip','mtime':0})
            fills.to_csv(prefix / 'events.csv.gz', index=False, compression={'method':'gzip','mtime':0})
            per_symbol = {s: {t: probability_metrics(g[t], g['p_up_5m' if t == 'up_5m' else 'p_net'], g.session)
                               for t in TARGETS} for s,g in pred.groupby('symbol')}
            per_session = {s: {t: probability_metrics(g[t], g['p_up_5m' if t == 'up_5m' else 'p_net'])
                                for t in TARGETS} for s,g in pred.groupby('session')}
            report['models'][family] = dict(probabilities=metrics, replay=backtest,
                                            replay_double_costs=stressed, per_symbol=per_symbol, per_session=per_session)
        report['benchmarks'] = benchmarks(bars, calendar, split_plan['test']['sessions'], cfg)
    report['limitations'] = [
        'This single fixed-universe, single-feed temporal test does not establish a predictive edge or future profitability.',
        'IEX bars are one venue. OHLC opens are execution proxies, not executable NBBO quotes or confirmed fills.',
        'Spread, slippage and fees are fixed assumptions; 2x cost sensitivity is diagnostic and never used to tune.',
        'Targets overlap and assets co-move; row count is not independent sample count. Bootstrap resamples entire sessions.',
        'Calibration fitting does not guarantee good calibration; inspect reliability, ECE, Brier and log loss separately.',
        'Hypothetical USD1000 research cash is unrelated to account cash, historical balances or legacy SPY holdings.',
        'Intraminute loss, gaps, latency and disconnection are not fully modeled; stops are delayed triggers, not guarantees.',
        'Adaptive exits, second-by-second supervision, fractional order protections and autonomous execution are unimplemented.',
        'SPY benchmark is price-only (no dividends), with assumed costs. Legacy daily-rule comparison is unavailable as explained.',
        'After viewing this test, any parameter revision requires a new independent future test period.'
    ]
    save_json(target / 'report.json', report)
    hashes = {p.relative_to(target).as_posix(): sha(p) for p in target.rglob('*') if p.is_file()}
    save_json(target / 'files.sha256.json', hashes)
    save_json(run / 'status.json', dict(status='evaluated_research_only', test_opened=True, test_accesses=len(prior_accesses)))
    return report


def predict(data_root, run_root, asof, output):
    frozen, models = load_run(run_root)
    cfg = frozen['config']
    asof = utc(asof)
    bars, manifest = load_dataset(data_root)
    if manifest['feed'] != cfg['feed'] or manifest['universe'] != cfg['universe']:
        raise ResearchError('Prediction feed/universe differs from training contract.')
    # Filter before feature building, so appending future bars cannot affect a replayed prediction.
    timestamps = pd.to_datetime(bars.timestamp, utc=True, format='mixed')
    bars = bars[timestamps + pd.Timedelta(minutes=1, seconds=1) <= asof].copy()
    regular, _, _, _ = audit_frame(bars, manifest, asof=asof)
    frame = variables(regular)
    valid = np.isfinite(frame[FEATURES].to_numpy()).all(axis=1)
    frame = frame[valid & frame.symbol.isin(frozen['eligible_symbols'])]
    frame = frame.sort_values(['signal_time', 'symbol']).groupby('symbol', as_index=False).tail(1)
    # Shared asset/SPY clock, no stale last observation or after-hours forecast passed as current.
    age = (asof - frame.available_time).dt.total_seconds()
    frame = frame[(age >= 0) & (age < 60) & (frame.minute + 6 < frame.session_minutes)].copy()
    if frame.empty:
        raise ResearchError('No fresh closed asset/SPY features (<60 seconds since availability) at the requested as-of time.')
    frame['entry_time'] = frame.signal_time + pd.Timedelta(minutes=1)
    frame['forecast_end'] = frame.signal_time + pd.Timedelta(minutes=5)
    family = frozen['champion']
    out = predict_frame(models[family], frame)
    out['model_family'] = family
    out['model_version'] = VERSION
    out['artifact_sha256'] = frozen['bundle_sha256']
    out['horizon_minutes'] = 5
    out['mode'] = 'offline_historical_prediction_no_orders'
    out['rule_indicator_score_is_probability'] = False
    out['research_policy_candidate'] = ((out.p_net >= frozen['thresholds'][family]) & (out.expected_net > 0))
    out['future_observed_value'] = np.nan
    predictions = [calibrated_probabilities(m, frame)['net_positive'] for m in models.values()]
    out['model_disagreement_range'] = np.max(predictions, axis=0)-np.min(predictions, axis=0)
    output = Path(output)
    if output.exists():
        raise ResearchError('Prediction output already exists; choose a new path.')
    output.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(output, index=False)
    return out