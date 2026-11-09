"""Global temporal partitions shared by every asset, with target-time purging."""
import numpy as np
import pandas as pd

from .common import ResearchError

STAGES = ['train', 'validation_select', 'validation_calibrate', 'validation_policy', 'test']


def plan(calendar, cfg):
    sessions = sorted(calendar.session.unique())
    n = len(sessions)
    counts = np.floor(np.asarray(cfg['split_fractions']) * n).astype(int)
    counts[-1] = n - counts[:-1].sum()
    if len(counts) != 5 or any(counts < np.asarray(cfg['min_sessions'])):
        raise ResearchError(f'Insufficient sessions: {counts.tolist()}; require {cfg["min_sessions"]}.')
    if abs(sum(cfg['split_fractions']) - 1) > 1e-9:
        raise ResearchError('Temporal split fractions must sum to 1.')
    result, pos = {}, 0
    for name, count in zip(STAGES, counts):
        chosen = sessions[pos:pos + count]
        c = calendar[calendar.session.isin(chosen)]
        result[name] = dict(sessions=chosen, start=str(c.timestamp.min()),
                            end_exclusive=str(c.timestamp.max() + pd.Timedelta(minutes=1)))
        pos += count
    return result


def partition(frame, split_plan):
    result, summary = {}, {}
    for name in STAGES:
        p = split_plan[name]
        start, end = pd.Timestamp(p['start']), pd.Timestamp(p['end_exclusive'])
        candidate = frame[(frame.signal_time >= start) & (frame.signal_time < end)]
        selected = candidate[candidate.target_observed_time < end].copy()
        result[name] = selected
        summary[name] = dict(start=p['start'], end_exclusive=p['end_exclusive'], sessions=len(p['sessions']),
                             samples=len(selected), purged=int(len(candidate) - len(selected)),
                             first_signal=str(selected.signal_time.min()), last_signal=str(selected.signal_time.max()),
                             last_target_observed=str(selected.target_observed_time.max()))
    for left, right in zip(STAGES[:-1], STAGES[1:]):
        a, b = result[left], result[right]
        if len(a) and len(b) and not a.target_observed_time.max() < b.signal_time.min():
            raise ResearchError('Cross-asset target boundary leakage detected.')
    return result, summary


def eligible_symbols(bars, samples, split_plan, cfg, calendar):
    sessions = split_plan['train']['sessions']
    expected = int(calendar.session.isin(sessions).sum())
    history = bars[bars.session.isin(sessions)]
    train = samples[samples.session.isin(sessions)]
    decisions, eligible = [], []
    for s in cfg['universe']:
        coverage = float((history.symbol == s).sum() / expected)
        count = int((train.symbol == s).sum())
        if s == 'SPY':
            if coverage < cfg['training_min_spy_coverage']:
                raise ResearchError(f'Training SPY coverage {coverage:.3f} below preregistered {cfg["training_min_spy_coverage"]}.')
            reason = 'reference_only_never_new_purchase'
        elif coverage >= cfg['training_min_symbol_coverage'] and count >= cfg['training_min_symbol_samples']:
            eligible.append(s)
            reason = 'eligible_from_training_only'
        else:
            reason = 'insufficient_training_coverage_or_consecutive_samples'
        decisions.append(dict(symbol=s, training_coverage=coverage, training_samples=count, decision=reason))
    if len(eligible) < cfg['min_tradable_symbols']:
        raise ResearchError(f'Only {len(eligible)} eligible tradable symbols; require {cfg["min_tradable_symbols"]}.')
    return eligible, decisions


def expanding_folds(train):
    sessions = sorted(train.session.unique())
    # Three expanding evaluations within TR only; never random cross-validation.
    n = len(sessions)
    for a, b in [(0.4, 0.6), (0.6, 0.8), (0.8, 1.)]:
        cut, finish = int(n * a), int(n * b)
        valid = train[train.session.isin(sessions[cut:finish])]
        fit = train[train.session.isin(sessions[:cut])]
        if valid.empty or fit.empty:
            raise ResearchError('Insufficient sessions for expanding training folds.')
        fit = fit[fit.target_observed_time < valid.signal_time.min()]
        yield fit, valid