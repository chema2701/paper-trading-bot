"""Isolated evaluation of complementary indicators against mexc-rules-v1 (see protocol.json). Research only.

usage: python backtests/indicadores_v1/evaluate.py <copia-datos dir> <results dir> <stage: train|selection|test|descriptive>
Reads ONLY the copied data. Never imports the live services, never writes books, never sends orders.
"""
import hashlib
import json
import math
import random
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
from mexc import policy  # noqa: E402  (constants only: EMA_FAST, EMA_SLOW, WARMUP, RET_BARS, RANGE_BARS, MAX_RANGE, COOLDOWN)
import indicators as ind  # noqa: E402

PROTOCOL_PATH = HERE / 'protocol.json'
PROTOCOL = json.loads(PROTOCOL_PATH.read_text(encoding='utf-8'))
PROTOCOL_SHA = hashlib.sha256(PROTOCOL_PATH.read_bytes()).hexdigest()
MIN = 60_000
STOP, TAKE, HOLD, REV_MIN = 0.02, 0.04, 15, 5
COOLDOWN_MIN = int(policy.COOLDOWN.total_seconds() // 60)
FEE = PROTOCOL['costs']['fee_per_side']


def ms(iso):
    return int(datetime.fromisoformat(iso).replace(tzinfo=timezone.utc).timestamp() * 1000)


# ---- data ----------------------------------------------------------------------------------------------------------
def load(folder_list):
    rows = {}
    for folder in folder_list:
        for f in sorted(folder.glob('*.jsonl')) if folder.exists() else []:
            for line in f.read_text(encoding='utf-8').splitlines():
                if line:
                    r = json.loads(line)
                    rows[r['open_time']] = r          # later folders (live) override earlier ones (backfill)
    return [rows[k] for k in sorted(rows)]


def funding(data, symbol):
    f = data / 'mexc' / 'futures' / 'funding' / f'{symbol}.jsonl'
    if not f.exists():
        return {}
    return {json.loads(l)['settle_ms']: float(json.loads(l)['rate']) for l in f.read_text(encoding='utf-8').splitlines() if l}


# ---- features exactly as the policy computes them (vectorised) ------------------------------------------------------
def windowed_ema(close, run_start, n):
    """policy._ema over closes[max(run_start, i-99) .. i] seeded with the first close of that window."""
    k, W = 2 / (n + 1), policy.EMA_SLOW * 2
    m = len(close)
    out = np.full(m, np.nan)
    w = np.array([(1 - k) ** (W - 1)] + [k * (1 - k) ** (W - 1 - j) for j in range(1, W)])
    full = np.convolve(close, w[::-1], mode='valid') if m >= W else np.array([])   # index i = W-1+j
    for i in range(m):
        ws = max(run_start[i], i - W + 1)
        if i - run_start[i] + 1 < policy.WARMUP:
            continue
        if ws == i - W + 1:
            out[i] = full[i - W + 1]
        else:
            e = close[ws]
            for j in range(ws + 1, i + 1):
                e = close[j] * k + e * (1 - k)
            out[i] = e
    return out


def features(bars):
    t = np.array([b['open_time'] for b in bars], dtype=np.int64)
    o, h, lo, c, v = (np.array([float(b[x]) for b in bars]) for x in ('open', 'high', 'low', 'close', 'volume'))
    run_start = np.zeros(len(t), dtype=np.int64)
    for i in range(1, len(t)):
        run_start[i] = run_start[i - 1] if t[i] - t[i - 1] == MIN else i
    e20, e50 = windowed_ema(c, run_start, policy.EMA_FAST), windowed_ema(c, run_start, policy.EMA_SLOW)
    m = len(t)
    ret15, ret5, rng = np.full(m, np.nan), np.full(m, np.nan), np.full(m, np.nan)
    for i in range(m):
        L = i - run_start[i] + 1
        if L > policy.RET_BARS:
            ret15[i] = c[i] / c[i - policy.RET_BARS] - 1
        if L > 5:
            ret5[i] = c[i] / c[i - 5] - 1
        if L >= 1:
            a = max(run_start[i], i - policy.RANGE_BARS + 1)
            rng[i] = (h[a:i + 1].max() - lo[a:i + 1].min()) / c[i]
    extra = ind.all_series(bars)
    f = {k: np.array([np.nan if x is None else x for x in extra[k]]) for k in ('atr', 'adx', 'rvol', 'rsi')}
    return dict(t=t, o=o, h=h, l=lo, c=c, run_start=run_start, e20=e20, e50=e50, ret15=ret15, ret5=ret5, rng=rng, **f)


# ---- strategy ------------------------------------------------------------------------------------------------------
def signal(F, i, allow_short, cand):
    if math.isnan(F['e50'][i]) or math.isnan(F['ret15'][i]):
        return None
    c, e20, e50, r = F['c'][i], F['e20'][i], F['e50'][i], F['ret15'][i]
    if F['rng'][i] > float(policy.MAX_RANGE):
        return None
    d = 'long' if c > e20 > e50 and r > 0 else 'short' if allow_short and c < e20 < e50 and r < 0 else None
    if d is None:
        return None
    if 'adx' in cand and not (F['adx'][i] >= cand['adx']):           # NaN fails: no value, no entry
        return None
    if 'rvol' in cand and not (F['rvol'][i] >= cand['rvol']):
        return None
    if 'rsi' in cand:
        x, top = F['rsi'][i], cand['rsi']
        if math.isnan(x) or not ((50 <= x <= top) if d == 'long' else (100 - top <= x <= 50)):
            return None
    if 'atr_stop' in cand and (math.isnan(F['atr'][i]) or F['atr'][i] <= 0):
        return None
    return d


def simulate(symbol, F, start, end, cand, slip, fund, allow_short=True):
    """Trades of one symbol entering and leaving inside [start, end)."""
    t, o, h, lo, c = F['t'], F['o'], F['h'], F['l'], F['c']
    trades, i, last_exit = [], int(np.searchsorted(t, start)), None
    m = len(t)
    while i < m - 1 and t[i] < end:
        decide_at = t[i] + MIN
        if last_exit is not None and decide_at - last_exit < COOLDOWN_MIN * MIN:
            i += 1
            continue
        d = signal(F, i, allow_short, cand)
        if d is None or t[i + 1] != t[i] + MIN or t[i + 1] + HOLD * MIN > end or t[i + 1] < start:
            i += 1
            continue
        sgn = 1 if d == 'long' else -1
        entry = o[i + 1] * (1 + sgn * slip)
        if 'atr_stop' in cand:
            sp = cand['atr_stop'] * F['atr'][i] / c[i]
            tp = 2 * sp
        else:
            sp, tp = STOP, TAKE
        stop, take = entry * (1 - sgn * sp), entry * (1 + sgn * tp)
        t_in, j, exit_px, reason = t[i + 1], i + 1, None, None
        while j < m:
            if t[j] != t[j - 1] + MIN and j > i + 1:          # gap while holding: exit at the first price after it
                exit_px, reason = o[j], 'hueco'
                break
            if t[j] - t_in >= HOLD * MIN:
                exit_px, reason = o[j], 'tiempo'
                break
            hit_stop = lo[j] <= stop if sgn > 0 else h[j] >= stop
            hit_take = h[j] >= take if sgn > 0 else lo[j] <= take
            if hit_stop:
                exit_px = min(o[j], stop) if sgn > 0 else max(o[j], stop)
                reason = 'stop'
                break
            if hit_take:
                exit_px = max(o[j], take) if sgn > 0 else min(o[j], take)
                reason = 'objetivo'
                break
            if t[j] + MIN - t_in >= REV_MIN * MIN and not math.isnan(F['ret5'][j]) and not math.isnan(F['e20'][j]):
                rev = (c[j] < F['e20'][j] and F['ret5'][j] < 0) if sgn > 0 else (c[j] > F['e20'][j] and F['ret5'][j] > 0)
                if rev and j + 1 < m and t[j + 1] == t[j] + MIN:
                    j += 1
                    exit_px, reason = o[j], 'reversión'
                    break
            j += 1
        if exit_px is None:
            break
        exit_px *= (1 - sgn * slip)
        t_out = t[j]
        gross = sgn * (exit_px / entry - 1)
        fees = FEE + FEE * exit_px / entry
        fcost = 0.0
        for s_ms in [] if fund is None else range((t_in // (8 * 3600_000) + 1) * 8 * 3600_000, t_out + 1, 8 * 3600_000):
            fcost += sgn * fund.get(s_ms, 0.0001)
        trades.append(dict(symbol=symbol, side=d, t_in=int(t_in), t_out=int(t_out), ret=gross - fees - fcost, reason=reason))
        last_exit = t_out
        i = int(np.searchsorted(t, t_out))           # one position per symbol: next decision from the exit bar
    return trades


def cap(trades, limit):
    trades = sorted(trades, key=lambda x: x['t_in'])
    open_, kept, dropped = [], [], 0
    for tr in trades:
        open_ = [x for x in open_ if x > tr['t_in']]
        if len(open_) >= limit:
            dropped += 1
            continue
        open_.append(tr['t_out'])
        kept.append(tr)
    return kept, dropped


def metrics(trades, notional=10.0, reps=2000, seed=20261127):
    n = len(trades)
    if not n:
        return dict(trades=0, insufficient=True)
    r = np.array([x['ret'] for x in trades])
    pnl = r * notional
    order = np.argsort([x['t_out'] for x in trades])
    cum = np.cumsum(pnl[order])
    dd = float(np.max(np.maximum.accumulate(np.concatenate([[0], cum])) - np.concatenate([[0], cum])))
    gains, losses = pnl[pnl > 0].sum(), -pnl[pnl < 0].sum()
    days = {}
    for x in trades:
        days.setdefault(x['t_in'] // 86_400_000, []).append(x['ret'])
    keys = list(days)
    rnd = random.Random(seed)
    boot = []
    for _ in range(reps):
        pick = [days[keys[rnd.randrange(len(keys))]] for _ in keys]
        flat = [y for d in pick for y in d]
        boot.append(sum(flat) / len(flat))
    boot.sort()
    reasons = {}
    for x in trades:
        reasons[x['reason']] = reasons.get(x['reason'], 0) + 1
    return dict(trades=n, days=len(keys), net_usd=round(float(pnl.sum()), 4), net_pct_of_notional_sum=round(float(r.sum()) * 100, 3),
                expectancy_bps=round(float(r.mean()) * 1e4, 3), ci90_bps=[round(boot[int(.05 * reps)] * 1e4, 3), round(boot[int(.95 * reps) - 1] * 1e4, 3)],
                profit_factor=round(float(gains / losses), 3) if losses > 0 else None, win_rate=round(float((r > 0).mean()), 4),
                max_drawdown_usd=round(dd, 4), exits=reasons, long=sum(1 for x in trades if x['side'] == 'long'),
                short=sum(1 for x in trades if x['side'] == 'short'))


def run_all(data, seg, cands, slip, out_trades=None):
    start, end = ms(seg[0]), ms(seg[1])
    sym_dir = data / 'mexc' / 'futures' / 'bars'
    symbols = sorted(p.name for p in sym_dir.iterdir()) if sym_dir.exists() else []
    res = {}
    cache = {}
    for name, cand in cands.items():
        allt = []
        for s in symbols:
            if s not in cache:
                bars = [b for b in load([data / 'mexc' / 'futures' / 'backfill' / s, sym_dir / s]) if b['open_time'] < end + HOLD * MIN]
                cache[s] = (features(bars), funding(data, s)) if len(bars) > policy.WARMUP else None
            if cache[s] is None:
                continue
            F, fund = cache[s]
            allt += simulate(s, F, start, end, cand, slip, fund)
        kept, dropped = cap(allt, 10)
        res[name] = dict(params=cand, dropped_by_cap=dropped, **metrics(kept))
        if out_trades is not None:
            out_trades[name] = kept
    return res, symbols


def main():
    data, out, stage = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3]
    out.mkdir(parents=True, exist_ok=True)
    slip, sens = PROTOCOL['costs']['spread_slippage_per_side'], PROTOCOL['costs']['sensitivity_spread_slippage_per_side']
    S = PROTOCOL['splits_utc']
    base = {'referencia': {}}
    if stage == 'train':
        cands = dict(base)
        for k in ('adx', 'rvol', 'rsi', 'atr_stop'):
            for g in PROTOCOL['candidates'][k]['grid']:
                cands[f'{k}={g}'] = {k: g}
        res, symbols = run_all(data, S['train'], cands, slip)
        chosen = {}
        for k in ('adx', 'rvol', 'rsi', 'atr_stop'):
            opts = [(res[f'{k}={g}'].get('expectancy_bps', -1e9) if res[f'{k}={g}']['trades'] >= 30 else -1e9, i, g)
                    for i, g in enumerate(PROTOCOL['candidates'][k]['grid'])]
            chosen[k] = max(opts, key=lambda x: (x[0], -x[1]))[2]
        save(out / 'train.json', dict(stage='train', protocol_sha256=PROTOCOL_SHA, segment=S['train'], symbols=symbols, results=res, chosen=chosen))
    elif stage == 'selection':
        chosen = json.loads((out / 'train.json').read_text(encoding='utf-8'))['chosen']
        cands = finals(chosen)
        res, symbols = run_all(data, S['selection'], cands, slip)
        sens_res, _ = run_all(data, S['selection'], cands, sens)
        b = res['referencia']['expectancy_bps']
        passed = [k for k, v in res.items() if k != 'referencia' and v['trades'] >= 100 and v['expectancy_bps'] > 0 and v['ci90_bps'][0] > b]
        passed = sorted(passed, key=lambda k: -res[k]['ci90_bps'][0])[:2]
        save(out / 'selection.json', dict(stage='selection', protocol_sha256=PROTOCOL_SHA, segment=S['selection'], chosen=chosen, results=res,
                                          sensitivity_cost_5bps=sens_res, passed_to_test=passed))
    elif stage == 'test':
        guard = out / 'test-examined.json'
        if guard.exists():
            raise SystemExit('La prueba ya fue examinada (test-examined.json): no se repite.')
        sel = json.loads((out / 'selection.json').read_text(encoding='utf-8'))
        cands = finals(sel['chosen'])                 # every candidate is REPORTED; only passed_to_test can be declared an improvement
        guard.write_text(json.dumps(dict(examined_at=datetime.now(timezone.utc).isoformat(), protocol_sha256=PROTOCOL_SHA, segment=S['test'],
                                         eligible=sel['passed_to_test']), indent=1), encoding='utf-8')
        res, symbols = run_all(data, S['test'], cands, slip)
        sens_res, _ = run_all(data, S['test'], cands, sens)
        b = res['referencia']['expectancy_bps']
        verdict = {}
        for k in cands:
            if k == 'referencia':
                continue
            v = res[k]
            ok = (k in sel['passed_to_test'] and v['trades'] >= 100 and v['expectancy_bps'] > 0 and v['ci90_bps'][0] > 0
                  and (v['profit_factor'] or 0) > 1 and v['expectancy_bps'] > b)
            verdict[k] = 'mejora respaldada' if ok else ('no pasó la selección: en observación' if k not in sel['passed_to_test'] else 'no confirmada en prueba: en observación')
        save(out / 'test.json', dict(stage='test', protocol_sha256=PROTOCOL_SHA, segment=S['test'], results=res, sensitivity_cost_5bps=sens_res, verdict=verdict))
    elif stage == 'descriptive':
        res = {}
        for label, folder, short in (('mexc_spot', data / 'mexc' / 'spot' / 'bars', False), ('okx_demo_spot', data / 'okx-demo' / 'spot' / 'bars', False)):
            allt, n_bars = [], 0
            for p in sorted(folder.iterdir()) if folder.exists() else []:
                bars = load([p])
                n_bars += len(bars)
                if len(bars) <= policy.WARMUP:
                    continue
                F = features(bars)
                spot_slip = slip
                allt += simulate(p.name, F, 0, 2**62, {}, spot_slip, None, allow_short=short)   # spot: no funding
            kept, dropped = cap(allt, 10)
            res[label] = dict(instruments=len(list(folder.iterdir())) if folder.exists() else 0, bars=n_bars, dropped_by_cap=dropped,
                              baseline=metrics(kept), note='solo descriptivo: sin historia para entrenamiento/selección/prueba; nunca se usa para elegir')
        save(out / 'descriptive.json', dict(stage='descriptive', protocol_sha256=PROTOCOL_SHA, results=res))


def finals(chosen):
    c = {'referencia': {}}
    for k, g in chosen.items():
        c[k] = {k: g}
    c['adx+rvol'] = {'adx': chosen['adx'], 'rvol': chosen['rvol']}
    c['adx+rsi'] = {'adx': chosen['adx'], 'rsi': chosen['rsi']}
    return c


def save(path, obj):
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False), encoding='utf-8')
    print(path.name, json.dumps({k: v for k, v in obj.items() if k in ('chosen', 'passed_to_test', 'verdict')}, ensure_ascii=False))


if __name__ == '__main__':
    main()
