"""Freezes the prospective PAPER trackers of viabilidad-v1 into viability/frozen.json (run once, after the test stage).

usage: python backtests/viabilidad_v1/freeze.py <data dir> <results dir> <frozen_at ISO>
Per protocol ('otherwise'): no candidate met criteria 1–4, so the best selection candidate of each market is tracked IN
OBSERVATION (not approved). The next pre-registered experiment (viabilidad-v2, H6) is tracked prospectively only.
The acceptance band is the 5th percentile of the 90-day net return obtained by block bootstrap of the TEST daily returns.
"""
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import research as rs  # noqa: E402

LABELS = {'F1_ema_lenta': 'Tendencia EMA 20/50 diaria', 'F2_tsmom': 'Momentum de serie temporal', 'F3_tsmom_vol': 'Momentum con objetivo de volatilidad',
          'F4_xs_mom': 'Rotación semanal top-3 (momentum 28 d)', 'F5_carry': 'Carry de financiación (spot + perpetuo corto)'}
LEGS = dict(mexc_carry=[dict(market='mexc_spot', sign=1), dict(market='mexc_futures', sign=-1)],
            okx_carry=[dict(market='okx_spot', sign=1), dict(market='okx_swap', sign=-1)])


def band(daily, horizon=90, reps=4000, seed=rs.SEED, block=7):
    x = np.asarray(daily)
    rng = np.random.default_rng(seed)
    nb = math.ceil(horizon / block)
    starts = rng.integers(0, len(x), size=(reps, nb))
    idx = ((starts[:, :, None] + np.arange(block)[None, None, :]) % len(x)).reshape(reps, -1)[:, :horizon]
    total = np.prod(1 + x[idx], axis=1) - 1
    return dict(p5=round(float(np.quantile(total, 0.05)), 4), p50=round(float(np.quantile(total, 0.5)), 4), p95=round(float(np.quantile(total, 0.95)), 4))


def costs(market):
    if market in LEGS:
        legs = LEGS[market]
        return (sum(rs.PROTOCOL['markets'][l['market']]['fee_per_side'] for l in legs),
                sum(rs.PROTOCOL['markets'][l['market']]['slippage_per_side'] for l in legs))
    m = rs.PROTOCOL['markets'][market]
    return m['fee_per_side'], m['slippage_per_side']


def entry(d, market, family, params, role, frozen_at, test_daily, note):
    fee, slip = costs(market)
    b = band(test_daily) if test_daily is not None else None
    s = dict(id=f'{family.split("_")[0].lower()}-{market.replace("_", "-")}-v1', label=LABELS[family], family=family, params=params, market=market,
             assets=rs.ASSETS, shorts=rs.SHORTS.get(market, False), fee_per_side=fee, slippage_per_side=slip, frozen_at=frozen_at, role=role, note=note,
             prospective_acceptance=dict(min_days=90, min_trades=20, band_90d=b,
                                         rule=('>= 90 días y >= 20 operaciones; rendimiento paper a 90 días >= percentil 5 de la prueba '
                                               f'({b["p5"] * 100:+.1f} %)' if b else '>= 90 días y >= 20 operaciones') +
                                              '; 100 % de decisiones reproducibles; 0 errores de integridad. El costo realizado por lado no es medible '
                                              'en este seguimiento (precios de vela): requiere ejecución en OKX DEMO.'))
    if market in LEGS:
        s['legs'] = LEGS[market]
    return s


def test_daily(d, market, family, params):
    m = rs.run(d, market, family, params, rs.SPLITS['test'])
    return m['_daily'].values


def main(data_dir, res_dir, frozen_at):
    d = rs.Data(data_dir)
    strategies_, summary = [], []
    for market in list(rs.DIRECTIONAL) + list(rs.CARRY):
        sel_f, test_f = res_dir / f'selection-{market}.json', res_dir / f'test-{market}.json'
        if not test_f.exists():
            continue
        sel, te = json.loads(sel_f.read_text(encoding='utf-8')), json.loads(test_f.read_text(encoding='utf-8'))
        accepted = [k for k, v in te['verdict'].items() if v['accepted_1_to_4']]
        best = sel['passed_to_test'][0] if sel['passed_to_test'] else max(sel['results'], key=lambda k: sel['results'][k]['sharpe'])
        v = te['results'][best]
        summary.append(dict(market=market, best=best, test_ann=v['ann_return'], ci95=f"[{v['ann_ci95'][0] * 100:+.1f} %, {v['ann_ci95'][1] * 100:+.1f} %]",
                            test_dd=v['max_drawdown'], verdict=('cumple 1–4: pendiente de validación prospectiva' if best in accepted else
                                                                'no cumple: ' + ', '.join(te['verdict'][best]['failed']))))
        role = 'aprobada 1–4, validación prospectiva' if best in accepted else 'en observación (no aprobada)'
        strategies_.append(entry(d, market, v['family'], v['params'], role, frozen_at, test_daily(d, market, v['family'], v['params']),
                                 'Mejor candidato de selección de su mercado (protocolo: «otherwise»).'))
    # viabilidad-v2 / H6, pre-registered in protocol-v2.json: prospective only (its historical numbers are post-hoc)
    for market in ('mexc_spot', 'mexc_futures'):
        strategies_.append(entry(d, market, 'F1_ema_lenta', dict(bar='1d'), 'viabilidad-v2 H6: solo prospectiva', frozen_at, None,
                                 'Hipótesis H6 (filtro de tendencia diario) registrada tras ver la prueba: solo cuenta la evidencia nueva desde la congelación.'))
    for s in strategies_:
        if s['role'].startswith('viabilidad-v2'):
            s['id'] = s['id'].replace('-v1', '-v2')
    out = dict(protocol=dict(name='viabilidad-v1', sha256=rs.PROTOCOL_SHA, v2='backtests/viabilidad_v1/protocol-v2.json'), frozen_at=frozen_at,
               summary=summary,
               recommendation=('Ninguna estrategia cumple todavía los criterios 1–4 fijados de antemano: NO se recomienda operar con dinero real ni '
                               'activar ninguna como política del bot. Configuración recomendada: mantener MEXC en simulación y OKX en DEMO, no usar '
                               'mexc-rules-v1 (1 min) como estrategia económica y seguir en paper los candidatos congelados hasta cumplir su duración.'),
               strategies=strategies_)
    path = HERE.parents[1] / 'viability' / 'frozen.json'
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    for s in summary:
        print(s)
    for s in strategies_:
        print(s['id'], s['role'], s['prospective_acceptance']['band_90d'])


if __name__ == '__main__':
    main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
