"""viabilidad-v1: evaluation of the pre-registered families F1–F5 (see protocol.json). Research only.

usage: python backtests/viabilidad_v1/research.py <data dir> <results dir> <stage: train|selection|test> [market]
Reads only the downloaded public candles. Never imports the live services, never writes books, never sends orders.
The test stage is examined ONCE per market (test-examined-<market>.json); the script refuses to repeat it.
"""
import hashlib
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
PROTOCOL_PATH = HERE / 'protocol.json'
PROTOCOL = json.loads(PROTOCOL_PATH.read_text(encoding='utf-8'))
PROTOCOL_SHA = hashlib.sha256(PROTOCOL_PATH.read_bytes()).hexdigest()
ASSETS = PROTOCOL['universe']['assets']
SPLITS = PROTOCOL['splits_utc']
H = pd.Timedelta(hours=1)
SEED, REPS = 20261128, 4000
DIRECTIONAL = ('mexc_spot', 'mexc_futures', 'okx_spot', 'okx_swap')
CARRY = {'mexc_carry': ('mexc_spot', 'mexc_futures'), 'okx_carry': ('okx_spot', 'okx_swap')}
PRICE_SOURCE = dict(mexc_spot='okx_spot', mexc_futures='mexc_futures', okx_spot='okx_spot', okx_swap='okx_swap')
SHORTS = dict(mexc_spot=False, mexc_futures=True, okx_spot=False, okx_swap=True)
DD_LIMIT = dict(mexc_spot=0.30, okx_spot=0.30, mexc_futures=0.25, okx_swap=0.25, mexc_carry=0.10, okx_carry=0.10)
DEFAULT_FUNDING = 0.0001          # per 8 h settlement, charged AGAINST the position when no record exists


def ts(iso):
    return pd.Timestamp(iso, tz='UTC')


# ---- data ----------------------------------------------------------------------------------------------------------
class Data:
    def __init__(self, root):
        self.root = Path(root)
        self._px, self._fund = {}, None

    def prices(self, source):
        """Hourly open/close matrices (index = hour open time UTC, columns = assets); NaN before listing."""
        if source not in self._px:
            opens, closes = {}, {}
            for a in ASSETS:
                f = self.root / source / f'{a}.csv'
                if not f.exists():
                    continue
                df = pd.read_csv(f)
                if df.empty:
                    continue
                idx = pd.to_datetime(df['open_time'], unit='ms', utc=True)
                opens[a], closes[a] = pd.Series(df['open'].values, idx), pd.Series(df['close'].values, idx)
            grid = pd.date_range(ts(SPLITS['train'][0]), ts(SPLITS['test'][1]) - H, freq='h')
            O = pd.DataFrame(opens).reindex(grid)
            C = pd.DataFrame(closes).reindex(grid)
            first = O.apply(pd.Series.first_valid_index)
            O, C = O.ffill(), C.ffill()                      # gaps: price carried, zero return
            for a in O:
                O.loc[O.index < first[a], a] = np.nan
                C.loc[C.index < first[a], a] = np.nan
            self._px[source] = (O, C, first)
        return self._px[source]

    def funding(self, venue):
        """Rates per settlement (index = settlement time UTC). MEXC record if any, else Binance (amendment A1), else NaN.
        OKX swap uses the same merged series as proxy (OKX publishes only ~3 months)."""
        if self._fund is None:
            merged, self.funding_source = {}, {}
            for a in ASSETS:
                parts = {}
                for src in ('mexc_funding', 'binance_funding'):
                    f = self.root / src / f'{a}.csv'
                    if f.exists():
                        df = pd.read_csv(f)
                        if not df.empty:
                            idx = pd.to_datetime((df['settle_ms'] // 3_600_000) * 3_600_000, unit='ms', utc=True)
                            parts[src] = pd.Series(df['rate'].astype(float).values, idx).groupby(level=0).last()
                if not parts:
                    continue
                m = parts.get('mexc_funding', pd.Series(dtype=float))
                b = parts.get('binance_funding', pd.Series(dtype=float))
                merged[a] = m.combine_first(b).sort_index()
                self.funding_source[a] = dict(mexc=int(len(m)), binance_only=int(len(b.index.difference(m.index))))
            self._fund = pd.DataFrame(merged)
        return self._fund


def eligible(O, first):
    """An asset enters 60 days after its first candle."""
    E = pd.DataFrame(False, index=O.index, columns=O.columns)
    for a in O:
        E[a] = O.index >= first[a] + pd.Timedelta(days=60)
    return E


def bars(O, C, rule):
    """Decision bars from hourly candles: close of the last hour of each bar; available at the bar end."""
    if rule == '1h':
        return C
    return C.resample(rule.replace('d', 'D'), label='left', closed='left').last()


def at_exec(target, rule, index, delay_hours=0):
    """Target decided at the close of a bar → in force from the hourly open at bar end (+ delay)."""
    step = pd.Timedelta(rule.replace('d', 'D')) if rule != '1h' else H
    t = target.copy()
    t.index = t.index + step + pd.Timedelta(hours=delay_hours)
    return t.reindex(index, method='ffill').fillna(0.0)


# ---- strategies: return target exposure per asset in [-1, 1] on their decision bars ---------------------------------
def ema(x, n):
    return x.ewm(span=n, adjust=False).mean()


def f1_ema(Cb, shorts):
    e20, e50 = ema(Cb, 20), ema(Cb, 50)
    r15, r5 = Cb / Cb.shift(15) - 1, Cb / Cb.shift(5) - 1
    enter_l = (Cb > e20) & (e20 > e50) & (r15 > 0)
    exit_l = (Cb < e20) & (r5 < 0)
    enter_s = (Cb < e20) & (e20 < e50) & (r15 < 0)
    exit_s = (Cb > e20) & (r5 > 0)
    warm = Cb.notna() & Cb.shift(60).notna()
    out = pd.DataFrame(0.0, index=Cb.index, columns=Cb.columns)
    for a in Cb:
        el, xl, es, xs, w = (v[a].values for v in (enter_l, exit_l, enter_s, exit_s, warm))
        p, res = 0.0, np.zeros(len(Cb))
        for i in range(len(Cb)):
            if not w[i]:
                p = 0.0
            elif p > 0 and xl[i]:
                p = 0.0
            elif p < 0 and xs[i]:
                p = 0.0
            if w[i] and p == 0:
                p = 1.0 if el[i] else (-1.0 if shorts and es[i] else 0.0)
            res[i] = p
        out[a] = res
    return out


def f2_tsmom(Cd, shorts, lookback):
    r = Cd / Cd.shift(lookback) - 1
    s = np.sign(r).fillna(0.0)
    return s if shorts else s.clip(lower=0)


def f3_tsmom_vol(Cd, shorts, lookback, target):
    base = f2_tsmom(Cd, shorts, lookback)
    vol = (Cd / Cd.shift(1) - 1).rolling(30).std() * math.sqrt(365)
    scale = (target / vol).clip(upper=1.0).fillna(0.0)
    return base * scale


def f4_xs(Cd, lookback, k=3):
    """Weekly (Monday 00:00 UTC decision on the Sunday daily close): top k by L-day return if > 0, weight 1/k each."""
    r = Cd / Cd.shift(lookback) - 1
    w = pd.DataFrame(0.0, index=Cd.index, columns=Cd.columns)
    last = None
    for i, d in enumerate(Cd.index):
        if d.weekday() == 6 or last is None:          # Sunday bar closes at Monday 00:00
            row = r.loc[d].dropna()
            row = row[row > 0].sort_values(ascending=False).head(k)
            last = pd.Series(0.0, index=Cd.columns)
            last[row.index] = 1.0 / k
        w.iloc[i] = last.values
    return w


# ---- backtest --------------------------------------------------------------------------------------------------------
def costs_for(market, fee_mult=1.0, slip_mult=1.0):
    m = PROTOCOL['markets'][market]
    return m['fee_per_side'] * fee_mult + m['slippage_per_side'] * slip_mult


def exposure(data, market, family, params, delay=0):
    """Hourly exposure matrix (fraction of the market capital per asset) and the hourly opens it applies to."""
    O, C, first = data.prices(PRICE_SOURCE[market])
    shorts = SHORTS[market]
    elig = eligible(O, first)
    rule = params.get('bar', '1d')
    Cb = bars(O, C, rule)
    if family == 'F1_ema_lenta':
        target = f1_ema(Cb, shorts)
    elif family == 'F2_tsmom':
        target = f2_tsmom(Cb, shorts, params['lookback_days'])
    elif family == 'F3_tsmom_vol':
        target = f3_tsmom_vol(Cb, shorts, params['lookback_days'], params['target_vol_annual'])
    elif family == 'F4_xs_mom':
        Cb = Cb.where(bars(O, elig.astype(float), rule) > 0)       # only eligible assets can be ranked
        target = f4_xs(Cb, params['lookback_days'])
    elif family == 'buy_and_hold':
        target = pd.DataFrame(1.0, index=Cb.index, columns=Cb.columns)
    else:
        raise ValueError(family)
    P = at_exec(target, rule, O.index, delay)
    P = P.where(elig, 0.0)
    if family == 'F4_xs_mom':
        E = P                                         # already portfolio weights
    else:
        n = elig.sum(axis=1).replace(0, np.nan)
        E = P.div(n, axis=0).fillna(0.0)
    return O, E


def run_directional(data, market, family, params, seg, fee_mult=1.0, slip_mult=1.0, delay=0):
    O, E = exposure(data, market, family, params, delay)
    return evaluate(O, E, seg, costs_for(market, fee_mult, slip_mult), data.funding(market) if SHORTS[market] else None)


def evaluate(O, E, seg, cost_rate, funding):
    start, end = ts(seg[0]), ts(seg[1])
    inside = (O.index >= start) & (O.index < end)
    E = E.where(pd.Series(inside, index=O.index), 0.0, axis=0)
    R = (O.shift(-1) / O - 1).fillna(0.0)
    dE = E.diff().abs()
    dE.iloc[0] = E.iloc[0].abs()
    # the forced close at segment end is the change at the first hour after the segment
    gross_h = (E * R).sum(axis=1)
    cost_h = (dE * cost_rate).sum(axis=1)
    fund_h = pd.Series(0.0, index=O.index)
    if funding is not None:
        hours = O.index
        settle = hours[(hours.hour % 8 == 0)]
        for a in E:
            held = E[a].shift(1).reindex(settle).fillna(0.0)          # exposure during the hour ending at the settlement
            rate = funding[a].reindex(settle) if a in funding else pd.Series(np.nan, index=settle)
            rate = rate.where(rate.notna(), np.sign(held) * DEFAULT_FUNDING)
            fund_h.loc[settle] += (held * rate).values
    net_h = gross_h - cost_h - fund_h
    sel = (O.index >= start) & (O.index <= end)                     # include the closing hour's cost
    trades = 0
    for a in E:
        s = np.sign(E[a].values[sel])
        prev = np.concatenate([[0.0], s[:-1]])
        trades += int(((s != 0) & (s != prev)).sum())
    return summarize(net_h[sel], gross_h[sel], cost_h[sel], fund_h[sel], trades, E[sel])


def run_carry(data, name, params, seg, fee_mult=1.0, slip_mult=1.0, delay=0):
    spot_m, perp_m = CARRY[name]
    Os, _, first_s = data.prices(PRICE_SOURCE[spot_m])
    Op, _, first_p = data.prices(PRICE_SOURCE[perp_m])
    fund = data.funding(perp_m)
    cols = [a for a in Os.columns if a in Op.columns and a in fund.columns]
    Os, Op = Os[cols], Op[cols]
    elig = eligible(Os, first_s[cols]) & eligible(Op, first_p[cols])
    # signal at daily close: trailing 7-day mean settled rate, annualised (3 settlements per day)
    f = fund[cols].sort_index()
    daily_idx = pd.date_range(Os.index[0].normalize(), Os.index[-1].normalize(), freq='D', tz='UTC')
    trailing = pd.DataFrame({a: f[a].dropna().rolling('7D').mean().reindex(daily_idx + pd.Timedelta(days=1), method='ffill').values for a in cols},
                            index=daily_idx) * 3 * 365
    have = pd.DataFrame({a: f[a].dropna().rolling('7D').count().reindex(daily_idx + pd.Timedelta(days=1), method='ffill').values for a in cols},
                        index=daily_idx) >= 21
    thr = params['threshold_annual']
    target = pd.DataFrame(0.0, index=daily_idx, columns=cols)
    for a in cols:
        on, res = False, []
        for v, ok in zip(trailing[a].values, have[a].values):
            if not ok or np.isnan(v):
                on = False
            elif not on and v > thr:
                on = True
            elif on and v < 0:
                on = False
            res.append(1.0 if on else 0.0)
        target[a] = res
    P = at_exec(target, '1d', Os.index, delay).where(elig, 0.0)
    n = elig.sum(axis=1).replace(0, np.nan)
    E = P.div(n, axis=0).fillna(0.0) / 2.0          # capital: spot fully paid + perpetual margin at 1x = 2 x notional
    start, end = ts(seg[0]), ts(seg[1])
    inside = pd.Series((Os.index >= start) & (Os.index < end), index=Os.index)
    E = E.where(inside, 0.0, axis=0)
    Rs, Rp = (Os.shift(-1) / Os - 1).fillna(0.0), (Op.shift(-1) / Op - 1).fillna(0.0)
    dE = E.diff().abs()
    dE.iloc[0] = E.iloc[0].abs()
    cost_rate = costs_for(spot_m, fee_mult, slip_mult) + costs_for(perp_m, fee_mult, slip_mult)
    gross_h = (E * (Rs - Rp)).sum(axis=1)
    cost_h = (dE * cost_rate).sum(axis=1)
    settle = Os.index[Os.index.hour % 8 == 0]
    fund_h = pd.Series(0.0, index=Os.index)
    for a in cols:
        held = E[a].shift(1).reindex(settle).fillna(0.0)
        rate = f[a].reindex(settle).fillna(0.0)                       # no record → no carry income assumed
        fund_h.loc[settle] -= (held * rate).values                    # short perpetual RECEIVES a positive rate
    net_h = gross_h - cost_h - fund_h
    sel = (Os.index >= start) & (Os.index <= end)
    trades = 0
    for a in cols:
        s = np.sign(E[a].values[sel])
        prev = np.concatenate([[0.0], s[:-1]])
        trades += int(((s != 0) & (s != prev)).sum())
    coverage = float(have.reindex(Os.index[sel].normalize().unique()).mean().mean()) if sel.any() else 0.0
    out = summarize(net_h[sel], gross_h[sel], cost_h[sel], fund_h[sel], trades, E[sel])
    out['funding_coverage'] = round(coverage, 3)
    return out


# ---- metrics ---------------------------------------------------------------------------------------------------------
def summarize(net_h, gross_h, cost_h, fund_h, trades, E):
    daily = (1 + net_h).groupby(net_h.index.normalize()).prod() - 1
    n = len(daily)
    mu, sd = float(daily.mean()), float(daily.std(ddof=1)) if n > 1 else 0.0
    eq = (1 + daily).cumprod()
    dd = float((1 - eq / eq.cummax()).max()) if n else 0.0
    sharpe = mu / sd * math.sqrt(365) if sd > 0 else 0.0
    lo, hi = block_ci(daily.values)
    skew = float(pd.Series(daily).skew()) if n > 2 else 0.0
    kurt = float(pd.Series(daily).kurt()) + 3 if n > 3 else 3.0
    return dict(days=n, trades=trades, ann_return=round(mu * 365, 4), ann_ci95=[round(lo * 365, 4), round(hi * 365, 4)],
                total_return=round(float(eq.iloc[-1] - 1) if n else 0.0, 4), ann_vol=round(sd * math.sqrt(365), 4), sharpe=round(sharpe, 3),
                max_drawdown=round(dd, 4), gross_ann=round(float(gross_h.sum()) * 365 / max(n, 1), 4),
                cost_ann=round(float(cost_h.sum()) * 365 / max(n, 1), 4), funding_ann=round(float(fund_h.sum()) * 365 / max(n, 1), 4),
                turnover_ann=round(float(E.diff().abs().sum().sum()) * 365 / max(n, 1), 2),
                avg_exposure=round(float(E.abs().sum(axis=1).mean()), 3), skew=round(skew, 3), kurtosis=round(kurt, 3),
                _daily=daily)


def block_ci(x, block=7, reps=REPS, seed=SEED, alpha=0.05):
    n = len(x)
    if n < 2 * block:
        return float('nan'), float('nan')
    rng = np.random.default_rng(seed)
    nb = int(math.ceil(n / block))
    starts = rng.integers(0, n, size=(reps, nb))
    idx = (starts[:, :, None] + np.arange(block)[None, None, :]) % n
    means = x[idx.reshape(reps, -1)[:, :n]].mean(axis=1)
    return float(np.quantile(means, alpha / 2)), float(np.quantile(means, 1 - alpha / 2))


def psr(daily, sr_star=0.0):
    """Probabilistic Sharpe ratio (per-period SR), Bailey & López de Prado (2012)."""
    x = np.asarray(daily)
    n = len(x)
    if n < 3 or x.std(ddof=1) == 0:
        return float('nan')
    sr = x.mean() / x.std(ddof=1)
    g3, g4 = float(pd.Series(x).skew()), float(pd.Series(x).kurt()) + 3
    from math import erf, sqrt
    z = (sr - sr_star) * sqrt(n - 1) / sqrt(max(1e-12, 1 - g3 * sr + (g4 - 1) / 4 * sr ** 2))
    return 0.5 * (1 + erf(z / sqrt(2)))


def deflated(daily, n_trials, trial_sr_var):
    """Deflated Sharpe ratio: PSR against the expected max SR of n_trials (per-period units)."""
    if n_trials < 2 or not trial_sr_var or trial_sr_var <= 0:
        return psr(daily)
    from statistics import NormalDist
    emc = 0.5772156649
    nd = NormalDist()
    sr0 = math.sqrt(trial_sr_var) * ((1 - emc) * nd.inv_cdf(1 - 1 / n_trials) + emc * nd.inv_cdf(1 - 1 / (n_trials * math.e)))
    return psr(daily, sr0)


def public(m):
    return {k: v for k, v in m.items() if not k.startswith('_')}


# ---- stages ----------------------------------------------------------------------------------------------------------
def grid(market):
    fam = PROTOCOL['families']
    if market in CARRY:
        return [('F5_carry', dict(threshold_annual=t)) for t in fam['F5_carry']['grid']['threshold_annual']]
    out = [('F1_ema_lenta', dict(bar=b)) for b in fam['F1_ema_lenta']['grid']['bar']]
    out += [('F2_tsmom', dict(lookback_days=L)) for L in fam['F2_tsmom']['grid']['lookback_days']]
    out += [('F4_xs_mom', dict(lookback_days=L)) for L in fam['F4_xs_mom']['grid']['lookback_days']]
    return out                                     # F3 is added after F2's train choice (its L comes from F2)


def run(data, market, family, params, seg, **kw):
    if market in CARRY:
        return run_carry(data, market, params, seg, **kw)
    return run_directional(data, market, family, params, seg, **kw)


def key(family, params):
    return family + '(' + ','.join(f'{k}={v}' for k, v in params.items()) + ')'


def stage_train(data, market, out):
    seg = SPLITS['train']
    res, configs = {}, list(grid(market))
    for fam, p in configs:
        res[key(fam, p)] = dict(family=fam, params=p, **run(data, market, fam, p, seg))
    if market not in CARRY:
        f2 = best(res, 'F2_tsmom')
        for tv in PROTOCOL['families']['F3_tsmom_vol']['grid']['target_vol_annual']:
            p = dict(lookback_days=res[f2]['params']['lookback_days'], target_vol_annual=tv)
            res[key('F3_tsmom_vol', p)] = dict(family='F3_tsmom_vol', params=p, **run(data, market, 'F3_tsmom_vol', p, seg))
        ref = run(data, market, 'buy_and_hold', {}, seg)
    else:
        ref = None
    chosen = {}
    for fam in sorted({v['family'] for v in res.values()}):
        chosen[fam] = best(res, fam)
    srs = [v['_daily'].mean() / v['_daily'].std(ddof=1) for v in res.values() if v['_daily'].std(ddof=1) > 0]
    save(out / f'train-{market}.json', dict(stage='train', market=market, protocol_sha256=PROTOCOL_SHA, segment=seg, n_configs=len(res),
         trial_sr_var=float(np.var(srs, ddof=1)) if len(srs) > 1 else None, reference_buy_and_hold=public(ref) if ref else None,
         results={k: public(v) for k, v in res.items()}, chosen=chosen))


def best(res, fam):
    opts = [(v['sharpe'] if v['trades'] >= 30 else -1e9, -i, k) for i, (k, v) in enumerate(res.items()) if v['family'] == fam]
    return max(opts)[2]


def stage_selection(data, market, out):
    tr = json.loads((out / f'train-{market}.json').read_text(encoding='utf-8'))
    seg = SPLITS['selection']
    ref = None if market in CARRY else run(data, market, 'buy_and_hold', {}, seg)
    res = {}
    for fam, k in tr['chosen'].items():
        p = tr['results'][k]['params']
        res[k] = dict(family=fam, params=p, **run(data, market, fam, p, seg))
    passed = []
    for k, v in res.items():
        if v['sharpe'] <= 0:
            continue
        if ref is None or v['sharpe'] > ref['sharpe'] or v['max_drawdown'] < 0.6 * ref['max_drawdown']:
            passed.append(k)
    passed = sorted(passed, key=lambda k: -res[k]['sharpe'])[:2]
    save(out / f'selection-{market}.json', dict(stage='selection', market=market, protocol_sha256=PROTOCOL_SHA, segment=seg,
         reference_buy_and_hold=public(ref) if ref else None, results={k: public(v) for k, v in res.items()}, passed_to_test=passed))


def stage_test(data, market, out):
    guard = out / f'test-examined-{market}.json'
    if guard.exists():
        raise SystemExit(f'La prueba de {market} ya fue examinada: no se repite.')
    tr = json.loads((out / f'train-{market}.json').read_text(encoding='utf-8'))
    sel = json.loads((out / f'selection-{market}.json').read_text(encoding='utf-8'))
    seg = SPLITS['test']
    guard.write_text(json.dumps(dict(examined_at=datetime.now(timezone.utc).isoformat(), protocol_sha256=PROTOCOL_SHA, segment=seg,
                                     eligible=sel['passed_to_test']), indent=1), encoding='utf-8')
    ref = None if market in CARRY else run(data, market, 'buy_and_hold', {}, seg)
    res, verdict = {}, {}
    for k, v0 in sel['results'].items():          # every train-chosen config is REPORTED; only passed_to_test can be accepted
        fam, p = v0['family'], v0['params']
        m = run(data, market, fam, p, seg)
        stress = run(data, market, fam, p, seg, fee_mult=2.0, slip_mult=3.0)
        late = run(data, market, fam, p, seg, delay=1)
        m['dsr'] = round(deflated(m['_daily'].values, tr['n_configs'], tr['trial_sr_var']), 4)
        m['psr'] = round(psr(m['_daily'].values), 4)
        checks = {
            '1_expectancy': m['ann_return'] > 0 and m['ann_ci95'][0] > 0,
            '2_sample': m['trades'] >= 30 and m['days'] >= 365,
            '3_risk': m['max_drawdown'] <= DD_LIMIT[market],
            '3b_vs_reference': True if ref is None else (m['sharpe'] > ref['sharpe'] and m['max_drawdown'] < ref['max_drawdown']),
            '4_cost_stress': stress['ann_return'] > 0 and late['ann_return'] > 0,
        }
        eligible_ = k in sel['passed_to_test']
        verdict[k] = dict(eligible=eligible_, checks=checks, accepted_1_to_4=eligible_ and all(checks.values()),
                          failed=[c for c, ok in checks.items() if not ok] + ([] if eligible_ else ['no pasó la selección']))
        res[k] = dict(family=fam, params=p, **public(m), stress_costs=public(stress), delayed_1h=public(late))
    save(out / f'test-{market}.json', dict(stage='test', market=market, protocol_sha256=PROTOCOL_SHA, segment=seg,
         reference_buy_and_hold=public(ref) if ref else None, results=res, verdict=verdict))


def save(path, obj):
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False, default=float), encoding='utf-8')
    brief = {k: obj[k] for k in ('chosen', 'passed_to_test') if k in obj}
    if 'verdict' in obj:
        brief['verdict'] = {k: (v['accepted_1_to_4'], v['failed']) for k, v in obj['verdict'].items()}
    print(path.name, json.dumps(brief, ensure_ascii=False))


if __name__ == '__main__':
    data_dir, out_dir, stage = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    markets = sys.argv[4:] or list(DIRECTIONAL) + list(CARRY)
    out_dir.mkdir(parents=True, exist_ok=True)
    d = Data(data_dir)
    for mk in markets:
        dict(train=stage_train, selection=stage_selection, test=stage_test)[stage](d, mk, out_dir)
