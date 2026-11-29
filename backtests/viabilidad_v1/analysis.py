"""Descriptive, POST-HOC breakdown of the evaluated viabilidad-v1 configurations (nothing here selects or accepts).

usage: python backtests/viabilidad_v1/analysis.py <data dir> <results dir>
For each directional market and each train-chosen configuration (plus buy-and-hold): net return by calendar year,
gross contribution by asset in each segment, and mean daily net return by BTC regime (close above/below its 200-day mean).
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import research as rs  # noqa: E402


def breakdown(data, market, family, params):
    O, E = rs.exposure(data, market, family, params)
    R = (O.shift(-1) / O - 1).fillna(0.0)
    cost = E.diff().abs().fillna(E.abs()) * rs.costs_for(market)
    contrib = E * R - cost                                   # funding omitted here (shown in the main results)
    net_h = contrib.sum(axis=1)
    daily = (1 + net_h).groupby(net_h.index.normalize()).prod() - 1
    btc_o, btc_c, _ = data.prices('okx_spot')
    btc = rs.bars(btc_o, btc_c, '1d')['BTC']
    regime = (btc > btc.rolling(200).mean()).shift(1).reindex(daily.index)   # known at the start of the day
    out = dict(by_year={}, by_segment={}, by_regime={})
    for y, v in daily.groupby(daily.index.year):
        out['by_year'][int(y)] = round(float((1 + v).prod() - 1), 4)
    for seg_name in ('train', 'selection', 'test'):
        a, b = rs.SPLITS[seg_name]
        m = (contrib.index >= rs.ts(a)) & (contrib.index < rs.ts(b))
        per = contrib[m].sum()
        out['by_segment'][seg_name] = dict(by_asset={k: round(float(x), 4) for k, x in per.sort_values().items()})
        dm = (daily.index >= rs.ts(a)) & (daily.index < rs.ts(b))
        for name, flag in (('alcista (BTC > media 200 d)', True), ('bajista (BTC <= media 200 d)', False)):
            sel = daily[dm & (regime == flag).values]
            out['by_regime'].setdefault(seg_name, {})[name] = dict(days=int(len(sel)), ann_mean=round(float(sel.mean() * 365), 4) if len(sel) else None)
    return out


def main(data_dir, res_dir):
    d = rs.Data(data_dir)
    out = {}
    for market in rs.DIRECTIONAL:
        f = res_dir / f'train-{market}.json'
        if not f.exists():
            continue
        tr = json.loads(f.read_text(encoding='utf-8'))
        configs = {k: tr['results'][k] for k in tr['chosen'].values()}
        configs['buy_and_hold'] = dict(family='buy_and_hold', params={})
        out[market] = {k: breakdown(d, market, v['family'], v['params']) for k, v in configs.items()}
    (res_dir / 'analysis.json').write_text(json.dumps(dict(note='descriptivo, a posteriori: no se usa para elegir', results=out), indent=1, ensure_ascii=False),
                                           encoding='utf-8')
    for m, r in out.items():
        for k, v in r.items():
            print(m, k, v['by_year'], {s: {n: x['ann_mean'] for n, x in g.items()} for s, g in v['by_regime'].items()})


if __name__ == '__main__':
    main(Path(sys.argv[1]), Path(sys.argv[2]))
