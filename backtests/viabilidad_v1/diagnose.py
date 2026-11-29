"""Diagnosis of mexc-rules-v1 (viabilidad-v1, descriptive only: nothing here selects or activates anything).

usage: python backtests/viabilidad_v1/diagnose.py <copia-datos dir> <books dir (copies: spot/ledger.sqlite3, fut/ledger.sqlite3)> <out dir>

A) Replay of the baseline on the isolated 1-minute copy with a per-trade decomposition:
   gross price move, taker fee, spread/slippage, funding; by exit reason, hold time, asset, hour and volatility regime.
   What-if variants (diagnosis only): max hold 15/60/240 min, no reversal exit, zero costs.
B) Realised round trips from COPIES of the simulated books (opened read-only): fees and exit reasons actually paid.
"""
import json
import math
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE.parents[0] / 'indicadores_v1'))
import evaluate as ev  # noqa: E402  (features/load/funding only; its protocol is not modified)
from mexc import policy  # noqa: E402

MIN = 60_000
FEE = 0.0005
SLIP = 0.0002


def simulate(symbol, F, cand, fund, allow_short, hold=15, reversal=True, fee=FEE, slip=SLIP):
    """Same execution model as indicadores_v1 (decision at close, fill next open, stop first), with decomposition."""
    t, o, h, lo, c = F['t'], F['o'], F['h'], F['l'], F['c']
    trades, i, last_exit, m = [], 0, None, len(t)
    while i < m - 1:
        if last_exit is not None and t[i] + MIN - last_exit < ev.COOLDOWN_MIN * MIN:
            i += 1
            continue
        d = ev.signal(F, i, allow_short, cand)
        if d is None or t[i + 1] != t[i] + MIN:
            i += 1
            continue
        sgn = 1 if d == 'long' else -1
        raw_in = o[i + 1]
        stop, take = raw_in * (1 - sgn * ev.STOP), raw_in * (1 + sgn * ev.TAKE)
        t_in, j, raw_out, reason = t[i + 1], i + 1, None, None
        while j < m:
            if j > i + 1 and t[j] != t[j - 1] + MIN:
                raw_out, reason = o[j], 'hueco'
                break
            if t[j] - t_in >= hold * MIN:
                raw_out, reason = o[j], 'tiempo'
                break
            if (lo[j] <= stop) if sgn > 0 else (h[j] >= stop):
                raw_out, reason = (min(o[j], stop) if sgn > 0 else max(o[j], stop)), 'stop'
                break
            if (h[j] >= take) if sgn > 0 else (lo[j] <= take):
                raw_out, reason = (max(o[j], take) if sgn > 0 else min(o[j], take)), 'objetivo'
                break
            if reversal and t[j] + MIN - t_in >= ev.REV_MIN * MIN and not math.isnan(F['ret5'][j]) and not math.isnan(F['e20'][j]):
                rev = (c[j] < F['e20'][j] and F['ret5'][j] < 0) if sgn > 0 else (c[j] > F['e20'][j] and F['ret5'][j] > 0)
                if rev and j + 1 < m and t[j + 1] == t[j] + MIN:
                    j += 1
                    raw_out, reason = o[j], 'reversión'
                    break
            j += 1
        if raw_out is None:
            break
        t_out = t[j]
        gross = sgn * (raw_out / raw_in - 1)
        slip_cost = slip * (1 + raw_out / raw_in)
        fee_cost = fee * (1 + raw_out / raw_in)
        fcost = 0.0
        if fund is not None:
            for s_ms in range((t_in // (8 * 3_600_000) + 1) * 8 * 3_600_000, t_out + 1, 8 * 3_600_000):
                fcost += sgn * fund.get(s_ms, 0.0001)
        vol = F['rng'][i]
        trades.append(dict(symbol=symbol, side=d, t_in=int(t_in), t_out=int(t_out), reason=reason, gross=gross, fee=fee_cost,
                           slip=slip_cost, funding=fcost, net=gross - fee_cost - slip_cost - fcost, hold_min=(t_out - t_in) / MIN,
                           hour=int((t_in // 3_600_000) % 24), range30=float(vol)))
        last_exit = t_out
        i = int(np.searchsorted(t, t_out))
    return trades


def summary(trades):
    if not trades:
        return dict(trades=0)
    a = {k: np.array([x[k] for x in trades]) for k in ('gross', 'fee', 'slip', 'funding', 'net', 'hold_min')}
    bps = lambda v: round(float(v.mean()) * 1e4, 2)  # noqa: E731
    return dict(trades=len(trades), gross_bps=bps(a['gross']), fee_bps=bps(a['fee']), slip_bps=bps(a['slip']), funding_bps=bps(a['funding']),
                net_bps=bps(a['net']), win_rate_net=round(float((a['net'] > 0).mean()), 3), win_rate_gross=round(float((a['gross'] > 0).mean()), 3),
                mean_hold_min=round(float(a['hold_min'].mean()), 1), gross_t=round(float(a['gross'].mean() / (a['gross'].std(ddof=1) / math.sqrt(len(trades)))), 2) if len(trades) > 2 else None)


def group(trades, key):
    g = defaultdict(list)
    for x in trades:
        g[key(x)].append(x)
    return {str(k): summary(v) for k, v in sorted(g.items(), key=lambda kv: str(kv[0]))}


def replay(data):
    out = {}
    markets = (('mexc_futures', data / 'mexc' / 'futures', True, True), ('mexc_spot', data / 'mexc' / 'spot', False, False))
    for label, root, short, has_funding in markets:
        bars_dir = root / 'bars'
        if not bars_dir.exists():
            continue
        cache = {}
        for p in sorted(bars_dir.iterdir()):
            folders = [root / 'backfill' / p.name, p] if (root / 'backfill' / p.name).exists() else [p]
            bars = ev.load(folders)
            if len(bars) > policy.WARMUP:
                cache[p.name] = (ev.features(bars), ev.funding(data, p.name) if has_funding else None)
        variants = {'referencia (15 min, reversión)': dict(hold=15, reversal=True), 'sin salida por reversión': dict(hold=15, reversal=False),
                    'tiempo máximo 60 min': dict(hold=60, reversal=True), 'tiempo máximo 240 min': dict(hold=240, reversal=True),
                    '240 min sin reversión': dict(hold=240, reversal=False)}
        res = {}
        for name, kw in variants.items():
            trades = []
            for s, (F, fund) in cache.items():
                trades += simulate(s, F, {}, fund, short, **kw)
            trades, dropped = ev.cap(trades, 10)
            r = dict(all=summary(trades), dropped_by_cap=dropped)
            if name.startswith('referencia'):
                days = sorted({x['t_in'] // 86_400_000 for x in trades})
                r.update(period=[str(np.datetime64(days[0], 'D')), str(np.datetime64(days[-1], 'D'))] if days else None,
                         by_exit=group(trades, lambda x: x['reason']), by_side=group(trades, lambda x: x['side']),
                         by_symbol=group(trades, lambda x: x['symbol']), by_hour_block=group(trades, lambda x: f'{x["hour"] // 6 * 6:02d}-{x["hour"] // 6 * 6 + 5:02d} UTC'),
                         by_range30=group(trades, lambda x: 'rango30 < 0,5 %' if x['range30'] < 0.005 else 'rango30 0,5–1 %' if x['range30'] < 0.01 else 'rango30 >= 1 %'),
                         by_week=group(trades, lambda x: str(np.datetime64(x['t_in'] // 86_400_000 // 7 * 7, 'D'))),
                         trades_per_day=round(len(trades) / max(1, len(days)), 1))
            res[name] = r
        out[label] = dict(symbols=sorted(cache), variants=res)
    return out


def books(folder):
    """Round trips realised in COPIES of the simulated books (read-only URI)."""
    out = {}
    for label, sub in (('mexc_spot', 'spot'), ('mexc_futures', 'fut')):
        path = folder / sub / 'ledger.sqlite3'
        if not path.exists():
            continue
        db = sqlite3.connect(f'file:{path.as_posix()}?mode=ro', uri=True)
        prepared = {json.loads(d)['request_id']: json.loads(d)['client_id'] for (d,) in db.execute("SELECT detail FROM events WHERE kind='order_prepared'")}
        intent_notional = {cid: float(json.loads(pl).get('notional') or 0) for cid, pl in db.execute('SELECT client_id, payload FROM intents')}
        fills = defaultdict(list)
        for cid, sym, direction, qty, price, fee, at in db.execute('SELECT client_id,symbol,direction,qty,price,fee,at FROM fills'):
            fills[cid].append((float(qty), float(price), float(fee), at, direction))
        entries = {}
        for (d,) in db.execute("SELECT detail FROM events WHERE kind='entry_decision'"):
            e = json.loads(d)
            spread = None
            for r in e.get('reasons') or []:
                if 'spread' in r:
                    try:
                        spread = float(r.split('spread')[1].split('bps')[0].strip().replace(',', '.'))
                    except ValueError:
                        pass
            entries[e['request_id']] = dict(symbol=e['symbol'], side=e['direction'], spread=spread)
        funding = defaultdict(float)
        for sym, side, amount in db.execute('SELECT symbol, side, amount FROM funding'):
            funding[sym] += float(amount)
        trips = []
        for (d,) in db.execute("SELECT detail FROM events WHERE kind='exit_decision'"):
            x = json.loads(d)
            ent = entries.get(x.get('entry_request_id'))
            fi, fo = fills.get(prepared.get(x.get('entry_request_id'))), fills.get(prepared.get(x['request_id']))
            if not (ent and fi and fo):
                continue
            q_in, q_out = sum(f[0] for f in fi), sum(f[0] for f in fo)
            if q_in <= 0 or q_out <= 0:
                continue
            p_in, p_out = sum(f[0] * f[1] for f in fi) / q_in, sum(f[0] * f[1] for f in fo) / q_out
            sgn = 1 if ent['side'] == 'long' else -1
            notional_in = intent_notional.get(prepared.get(x.get('entry_request_id')), 0.0) or q_in * p_in   # futures qty is in contracts
            fee = (sum(f[2] for f in fi) + sum(f[2] for f in fo) * (q_in / q_out if q_out else 1)) / notional_in if notional_in else 0
            gross = sgn * (p_out / p_in - 1)
            from datetime import datetime
            t_in, t_out = datetime.fromisoformat(fi[0][3]), datetime.fromisoformat(fo[-1][3])
            trips.append(dict(symbol=ent['symbol'], side=ent['side'], reason=x['reason'], gross_touch=gross, fee=fee,
                              half_spread=(ent['spread'] or 0) / 2e4 * 2, net=gross - fee, hold_min=(t_out - t_in).total_seconds() / 60))
        g = lambda key: {k: dict(trades=len(v), gross_touch_bps=round(np.mean([y['gross_touch'] for y in v]) * 1e4, 2),  # noqa: E731
                                 fee_bps=round(np.mean([y['fee'] for y in v]) * 1e4, 2), net_bps=round(np.mean([y['net'] for y in v]) * 1e4, 2),
                                 mean_hold_min=round(np.mean([y['hold_min'] for y in v]), 1))
                         for k, v in sorted(_groupby(trips, key).items())}
        all_ = g(lambda y: 'todas')
        out[label] = dict(round_trips=len(trips), unmatched_exit_decisions=db.execute("SELECT count(*) FROM events WHERE kind='exit_decision'").fetchone()[0] - len(trips),
                          summary=all_.get('todas'), spread_cost_bps_est=round(np.mean([y['half_spread'] for y in trips]) * 1e4, 2) if trips else None,
                          by_exit=g(lambda y: y['reason']), by_symbol=g(lambda y: y['symbol']), funding_usdt=round(sum(funding.values()), 6),
                          note='gross_touch ya incluye el spread pagado (se compra al ask y se vende al bid); spread_cost_bps_est = spread de la entrada x 2 lados / 2 (estimación)')
        db.close()
    return out


def _groupby(items, key):
    g = defaultdict(list)
    for x in items:
        g[key(x)].append(x)
    return g


if __name__ == '__main__':
    data, books_dir, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    result = dict(protocol='viabilidad-v1 (diagnóstico, descriptivo)', replay_1min=replay(data), live_books=books(books_dir),
                  costs_assumed=dict(fee_per_side=FEE, slippage_per_side=SLIP))
    (out / 'diagnosis.json').write_text(json.dumps(result, indent=1, ensure_ascii=False, default=float), encoding='utf-8')
    for m, r in result['replay_1min'].items():
        for v, s in r['variants'].items():
            print(m, v, s['all'])
    for m, r in result['live_books'].items():
        print('libro', m, r['round_trips'], r['summary'], 'spread est', r['spread_cost_bps_est'])
