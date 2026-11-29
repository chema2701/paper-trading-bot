"""viabilidad-v2 / H9: independent historical test 2018–2021 of the FROZEN daily trend rule (F1_ema_lenta, bar=1d).

usage: python backtests/viabilidad_v1/h9.py <data dir (new)> <results dir> [fetch]
Daily OKX spot candles (public, UTC days) for the same 12 assets; Binance funding (public) for the futures variant.
Parameters are NOT re-fitted: same rule, same costs as viabilidad-v1. Examined once (h9-examined.json).
"""
import csv
import json
import math
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import research as rs  # noqa: E402

START = datetime(2017, 9, 1, tzinfo=timezone.utc)      # 120 days of warm-up before the evaluation
EVAL = ('2018-01-01T00:00:00', '2022-01-01T00:00:00')
END = datetime(2022, 1, 1, tzinfo=timezone.utc)
MS = lambda d: int(d.timestamp() * 1000)  # noqa: E731


def get(url, params):
    full = url + '?' + urllib.parse.urlencode(params)
    assert full.startswith(('https://www.okx.com/api/v5/market/history-candles', 'https://fapi.binance.com/fapi/v1/fundingRate'))
    for attempt in range(5):
        time.sleep(0.2 * (1 + 3 * attempt))
        try:
            with urllib.request.urlopen(urllib.request.Request(full, headers={'User-Agent': 'research-client/1.0'}), timeout=20) as r:
                return json.loads(r.read())
        except Exception as error:  # noqa: BLE001
            last = error
    raise RuntimeError(f'{full}: {last}')


def fetch(out):
    for a in rs.ASSETS:
        f = out / 'okx_spot_1d' / f'{a}.csv'
        if not f.exists():
            rows, after = {}, MS(END)
            while True:
                d = get('https://www.okx.com/api/v5/market/history-candles', dict(instId=f'{a}-USDT', bar='1Dutc', after=after, limit=100))
                batch = d.get('data') or []
                if not batch:
                    break
                for b in batch:
                    t = int(b[0])
                    if MS(START) <= t < MS(END) and b[8] == '1':
                        rows[t] = (t, b[1], b[4])
                oldest = min(int(b[0]) for b in batch)
                if oldest <= MS(START):
                    break
                after = oldest
            f.parent.mkdir(parents=True, exist_ok=True)
            with f.open('w', newline='', encoding='utf-8') as h:
                w = csv.writer(h)
                w.writerow(('day', 'open', 'close'))
                w.writerows(rows[k] for k in sorted(rows))
            print(a, len(rows), flush=True)
        g = out / 'binance_funding' / f'{a}.csv'
        if not g.exists():
            rows, start = {}, MS(START)
            while start < MS(END):
                batch = get('https://fapi.binance.com/fapi/v1/fundingRate', dict(symbol=f'{a}USDT', startTime=start, endTime=MS(END), limit=1000))
                if not batch:
                    break
                for r in batch:
                    t = round(int(r['fundingTime']) / 3_600_000) * 3_600_000
                    rows[t] = (t, r['fundingRate'])
                start = int(batch[-1]['fundingTime']) + 1
                if len(batch) < 1000:
                    break
            g.parent.mkdir(parents=True, exist_ok=True)
            with g.open('w', newline='', encoding='utf-8') as h:
                w = csv.writer(h)
                w.writerow(('settle_ms', 'rate'))
                w.writerows(rows[k] for k in sorted(rows))


def load(out):
    O, C, F = {}, {}, {}
    for a in rs.ASSETS:
        f = out / 'okx_spot_1d' / f'{a}.csv'
        df = pd.read_csv(f) if f.exists() else pd.DataFrame()
        if df.empty:
            continue
        idx = pd.to_datetime(df['day'], unit='ms', utc=True)
        O[a], C[a] = pd.Series(df['open'].values, idx), pd.Series(df['close'].values, idx)
        g = out / 'binance_funding' / f'{a}.csv'
        if g.exists():
            fd = pd.read_csv(g)
            if not fd.empty:
                F[a] = pd.Series(fd['rate'].astype(float).values, pd.to_datetime(fd['settle_ms'], unit='ms', utc=True))
    grid = pd.date_range(START, END - pd.Timedelta(days=1), freq='D', tz='UTC')
    O, C = pd.DataFrame(O).reindex(grid), pd.DataFrame(C).reindex(grid)
    first = O.apply(pd.Series.first_valid_index)
    O, C = O.ffill(), C.ffill()
    for a in O:
        O.loc[O.index < first[a], a] = np.nan
        C.loc[C.index < first[a], a] = np.nan
    return O, C, first, F


def evaluate(O, C, first, F, family, shorts, market):
    elig = pd.DataFrame({a: O.index >= first[a] + pd.Timedelta(days=60) for a in O}, index=O.index)
    if family == 'F1_ema_lenta':
        target = rs.f1_ema(C, shorts)
    else:
        target = pd.DataFrame(1.0, index=C.index, columns=C.columns)
    P = target.shift(1).fillna(0.0).where(elig, 0.0)           # decided at the close of d-1 → held during day d (open d → open d+1)
    E = P.div(elig.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    a0, b0 = rs.ts(EVAL[0]), rs.ts(EVAL[1])
    inside = (E.index >= a0) & (E.index < b0)
    E = E.where(pd.Series(inside, index=E.index), 0.0, axis=0)
    R = (O.shift(-1) / O - 1).fillna(0.0)
    cost_rate = rs.costs_for(market)
    dE = E.diff().abs()
    dE.iloc[0] = E.iloc[0].abs()
    gross, cost = (E * R).sum(axis=1), (dE * cost_rate).sum(axis=1)
    fund = pd.Series(0.0, index=E.index)
    if market == 'mexc_futures':
        for a in E:
            daily_rate = F[a].groupby(F[a].index.normalize()).sum().reindex(E.index) if a in F else pd.Series(np.nan, index=E.index)
            fund += (E[a] * daily_rate.where(daily_rate.notna(), np.sign(E[a]) * 3 * rs.DEFAULT_FUNDING)).fillna(0.0)
    sel = (E.index >= a0) & (E.index <= b0)
    trades = int(sum(((np.sign(E[a].values[sel]) != 0) & (np.sign(E[a].values[sel]) != np.concatenate([[0], np.sign(E[a].values[sel])[:-1]]))).sum() for a in E))
    net = (gross - cost - fund)[sel]
    m = rs.summarize(net, gross[sel], cost[sel], fund[sel], trades, E[sel])
    m['by_year'] = {int(y): round(float((1 + v).prod() - 1), 4) for y, v in m['_daily'].groupby(m['_daily'].index.year)}
    return rs.public(m)


def main(data_dir, res_dir, do_fetch):
    data_dir, res_dir = Path(data_dir), Path(res_dir)
    if do_fetch:
        fetch(data_dir)
    guard = res_dir / 'h9-examined.json'
    if guard.exists():
        raise SystemExit('H9 ya fue examinada: no se repite.')
    O, C, first, F = load(data_dir)
    if do_fetch:
        print('datos:', {a: str(first[a])[:10] for a in first.index}, flush=True)
        return                                     # first run only downloads and checks coverage; the evaluation is a separate, single run
    res = {}
    for market, shorts in (('mexc_spot', False), ('mexc_futures', True), ('okx_spot', False)):
        res[market] = dict(strategy=evaluate(O, C, first, F, 'F1_ema_lenta', shorts, market),
                           buy_and_hold=evaluate(O, C, first, F, 'buy_and_hold', False, market))
        s, b = res[market]['strategy'], res[market]['buy_and_hold']
        res[market]['acceptance_H9'] = dict(net_positive=s['ann_return'] > 0, dd_below_buy_and_hold=s['max_drawdown'] < b['max_drawdown'],
                                             passed=s['ann_return'] > 0 and s['max_drawdown'] < b['max_drawdown'])
    guard.write_text(json.dumps(dict(examined_at=datetime.now(timezone.utc).isoformat(), segment=EVAL, params='F1_ema_lenta bar=1d (congelada)'), indent=1),
                     encoding='utf-8')
    listed = {a: str(first[a])[:10] for a in first.index}
    (res_dir / 'h9.json').write_text(json.dumps(dict(hypothesis='H9', segment=EVAL, first_candle=listed, results=res), indent=1, ensure_ascii=False, default=float),
                                     encoding='utf-8')
    for m, r in res.items():
        print(m, {k: r['strategy'][k] for k in ('ann_return', 'ann_ci95', 'sharpe', 'max_drawdown', 'trades', 'cost_ann', 'funding_ann', 'by_year')})
        print('   ref', {k: r['buy_and_hold'][k] for k in ('ann_return', 'sharpe', 'max_drawdown', 'by_year')}, r['acceptance_H9'])


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], len(sys.argv) > 3 and sys.argv[3] == 'fetch')
