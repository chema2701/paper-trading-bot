"""Offline chronological diagnostic for the frozen model; no trading transport."""
import argparse
import hashlib
import json
import math
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

from research.predictive.data import audit_frame, download, load_dataset
from research.predictive.experiment import load_run
from research.predictive.features import FEATURES, variables
from research.predictive.model import calibrated_probabilities
from .policy import CRITERIA, VERSION

ROOT = Path(__file__).resolve().parents[1]
PLAN = Path(__file__).with_name('evaluation_plan.json')
RUN = ROOT/'research/experiments/v1-iex-20261108'
DATA = ROOT/'runtime/eval-v3-iex-raw'


def scenario(rows, signal, spread):
    half = spread / 20000
    slip = CRITERIA['slippage_bps_per_side'] / 10000
    fee = CRITERIA['fee_bps_per_side'] / 10000
    limit = math.ceil(rows[signal].close * (1 + half) * 1.001 * 100) / 100
    entry = rows.get(signal + 2)
    if not entry or entry.low * (1 + half) >= limit:
        return {'outcome': 'entry_unresolved'}
    basis = limit
    stop = math.ceil(basis * .98 * 100) / 100
    weak = 0
    for delay in range(62):
        minute = signal + 2 + delay
        bar = rows.get(minute)
        if bar is None:
            return {'outcome': 'missing_exit_evidence'}
        if not delay:
            if bar.low * (1-half) <= stop:
                return {'outcome': 'unprotected_entry_bar'}
            continue
        bid = bar.open * (1-half)
        prior = rows.get(minute - 2)
        weak = weak+1 if prior and prior.prob < .5 else 0
        if bid <= stop:
            reason, price = 'gap_stop', bid
        elif bid >= basis * 1.04:
            reason, price = 'local_take', bid
        elif delay >= 60 or weak >= 2:
            reason, price = ('time' if delay >= 60 else 'deterioration'), bid
        elif bar.low * (1-half) <= stop:
            reason, price = 'native_stop_proxy', min(stop, bar.low*(1-half))
        else:
            continue
        return dict(outcome=reason, net_bps=10000*(price*(1-slip)*(1-fee)/(basis*(1+fee))-1))
    raise AssertionError('unreachable')


def evaluate(data, output):
    plan = json.loads(PLAN.read_bytes())
    manifest = json.loads((data/'manifest.json').read_bytes())
    if any(pd.Timestamp(manifest[key]) != pd.Timestamp(plan[field]) for key,field in [('start','start'),('end_exclusive','end')]) or manifest['feed'] != 'iex':
        raise ValueError('Only the predeclared diagnostic window is allowed')
    bars, manifest = load_dataset(data)
    frozen, models = load_run(RUN)
    if manifest['universe'] != frozen['config']['universe']:
        raise ValueError('Universe mismatch')
    regular, calendar, coverage, _ = audit_frame(bars, manifest)
    frame = variables(regular)
    valid = frame.symbol.isin(frozen['eligible_symbols']) & np.isfinite(frame[FEATURES]).all(axis=1)
    frame['prob'] = np.nan
    if valid.any():
        frame.loc[valid,'prob'] = calibrated_probabilities(models[frozen['champion']], frame.loc[valid])['net_positive']
    summaries, trades = [], []
    groups = frame.groupby(['session','symbol'])
    for session, expected in calendar.groupby('session'):
        for symbol in manifest['universe']:
            subset = groups.get_group((session,symbol)) if (session,symbol) in groups.groups else frame.iloc[:0]
            rows = {int(row.minute):row for row in subset.itertuples()}
            signals = subset[subset.prob >= CRITERIA['probability_net_min']]
            usable = subset[subset.prob.notna()]
            summaries.append(dict(session=session,symbol=symbol,bars=len(rows),minutes=len(expected),predictions=len(usable),threshold_signals=len(signals)))
            for name, selected in [('threshold',signals),('first_available',usable)]:
                if selected.empty:continue
                minute=int(selected.iloc[0].minute)
                for spread in plan['assumed_full_spread_bps']:
                    trades.append(dict(session=session,symbol=symbol,rule=name,signal_minute=minute,spread_bps=spread,**scenario(rows,minute,spread)))
    output.mkdir(parents=True,exist_ok=False)
    pd.DataFrame(summaries).to_csv(output/'sessions-assets.csv',index=False)
    pd.DataFrame(trades).to_csv(output/'scenarios.csv',index=False)
    stats=[]
    for name in ['threshold','first_available']:
        for spread in plan['assumed_full_spread_bps']:
            batch=[row for row in trades if row['rule']==name and row['spread_bps']==spread]
            values=[row['net_bps'] for row in batch if 'net_bps' in row]
            stats.append(dict(rule=name,spread_bps=spread,outcomes=dict(Counter(row['outcome'] for row in batch)),resolved=len(values),conditional_mean_bps=float(np.mean(values)) if values else None))
    report=dict(policy_version=VERSION,criteria=CRITERIA,accepted=False,verdict='insufficient_independent_execution_evidence',
        model_sha256=frozen['bundle_sha256'],dataset_sha256=manifest['bars_sha256'],plan_sha256=hashlib.sha256(PLAN.read_bytes()).hexdigest(),
        independent_unseen_data=False,protected_test_used=False,prospective_protocol_used=False,execution_payoffs_validated=False,
        sessions=0,diagnostic_sessions=int(calendar.session.nunique()),raw_bars=len(bars),regular_bars=len(regular),predictions=int(valid.sum()),threshold_signals=int((frame.prob>=.8).sum()),
        eligible_forward_sessions=0,minimum_forward_sessions=20,cash_baseline_bps=0,net_expectation_lower_bound_bps=None,payoff_bins=[],payoff_model_sha256=hashlib.sha256(b'[]').hexdigest(),
        assumptions=plan,scenarios=stats,coverage=coverage['expected_sessions'],evidence_files={name:hashlib.sha256((output/name).read_bytes()).hexdigest() for name in ['sessions-assets.csv','scenarios.csv']})
    (output/'report.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--data',type=Path,default=DATA)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--acquire',action='store_true')
    args=parser.parse_args()
    if args.acquire:
        from .__main__ import EXISTING_PAPER
        plan=json.loads(PLAN.read_bytes())
        cfg=json.loads((RUN/'config.json').read_bytes())
        cfg.update(start=plan['start'],end=plan['end'])
        download(cfg,args.data,EXISTING_PAPER)
    result=evaluate(args.data,args.output)
    print(result['verdict'],result['diagnostic_sessions'],result['predictions'],result['threshold_signals'])
