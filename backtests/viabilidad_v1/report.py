"""Builds RESULTADOS.md (tables only, every figure read from the results JSON) for viabilidad-v1.

usage: python backtests/viabilidad_v1/report.py <results dir> <output .md>
"""
import importlib.util
import json
import sys
from pathlib import Path

_spec = importlib.util.spec_from_file_location('viabilidad_stats', Path(__file__).with_name('stats.py'))
assert _spec is not None and _spec.loader is not None
stats = importlib.util.module_from_spec(_spec)      # by path: the repo also has an unrelated `research` package on sys.path
_spec.loader.exec_module(stats)

# (take, stop) as fractions of the entry price; the first one is the profile of config/mexc-sim.example.json
BREAKEVEN_PROFILES = ((0.04, 0.02), (0.02, 0.02), (0.01, 0.01), (0.005, 0.005))

MARKETS = ('mexc_spot', 'mexc_futures', 'okx_spot', 'okx_swap', 'mexc_carry', 'okx_carry')
NAMES = dict(mexc_spot='MEXC spot (solo largos)', mexc_futures='MEXC futuros (largos/cortos)', okx_spot='OKX spot (solo largos)',
             okx_swap='OKX swap (largos/cortos)', mexc_carry='Carry MEXC (spot + perpetuo)', okx_carry='Carry OKX (spot + swap)')


def pc(x, d=1):
    return '—' if x is None else f'{x * 100:+.{d}f} %'


def row(name, v, ref=None):
    ci = v.get('ann_ci95') or [None, None]
    return (f"| {name} | {pc(v.get('ann_return'))} | [{pc(ci[0])}, {pc(ci[1])}] | {v.get('sharpe', 0):.2f} | {pc(-v.get('max_drawdown', 0))} | "
            f"{v.get('trades')} | {pc(v.get('gross_ann'))} | {pc(-v.get('cost_ann', 0))} | {pc(-v.get('funding_ann', 0))} | {v.get('turnover_ann')} |")


HEAD = ('| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |\n'
        '|---|---|---|---|---|---|---|---|---|---|')


def main(res, out):
    lines = ['# viabilidad-v1 · resultados (generado desde los JSON; no editar a mano)', '']
    diag = res / 'diagnosis.json'
    if diag.exists():
        d = json.loads(diag.read_text(encoding='utf-8'))
        lines += ['## Diagnóstico de mexc-rules-v1 (1 min, descriptivo)', '',
                  '| Mercado | Variante | Operaciones | Bruto pb/op | Comisión pb/op | Spread+desliz. pb/op | Financiación pb/op | Neto pb/op | Acierto bruto | Permanencia media (min) | t bruto |',
                  '|---|---|---|---|---|---|---|---|---|---|---|']
        for m, r in d['replay_1min'].items():
            for name, v in r['variants'].items():
                a = v['all']
                lines.append(f"| {m} | {name} | {a['trades']} | {a['gross_bps']} | {a['fee_bps']} | {a['slip_bps']} | {a['funding_bps']} | {a['net_bps']} | "
                             f"{a['win_rate_gross']} | {a['mean_hold_min']} | {a['gross_t']} |")
        lines += ['', '### Acierto con intervalo de Wilson (95 %)', '',
                  'Derivado de los aciertos y operaciones guardados (redondeados a 3 decimales; el intervalo se ensancha para cubrir',
                  'todas las cuentas compatibles con ese redondeo). Las operaciones se solapan entre activos, así que el intervalo',
                  'supone independencia y es optimista.', '',
                  '| Mercado | Variante | Operaciones | Acierto neto | IC 95 % neto | Acierto bruto | IC 95 % bruto |', '|---|---|---|---|---|---|---|']
        for m, r in d['replay_1min'].items():
            for name, v in r['variants'].items():
                a = v['all']
                wn, wg = (stats.wilson_from_rate(a[k], a['trades']) for k in ('win_rate_net', 'win_rate_gross'))
                lines.append(f"| {m} | {name} | {a['trades']} | {pc(a['win_rate_net'])[1:]} | [{pc(wn[0])[1:]}, {pc(wn[1])[1:]}] | "
                             f"{pc(a['win_rate_gross'])[1:]} | [{pc(wg[0])[1:]}, {pc(wg[1])[1:]}] |")
        c = d['costs_assumed']
        cost = 2 * (c['fee_per_side'] + c['slippage_per_side'])
        lines += ['', '### Acierto de equilibrio', '',
                  f"Costo de ida y vuelta supuesto: {pc(cost, 2)[1:]} (comisión {pc(c['fee_per_side'], 2)[1:]} + deslizamiento "
                  f"{pc(c['slippage_per_side'], 2)[1:]} por lado). Si una operación solo saliera por su objetivo (+T) o su stop (−S), el",
                  'acierto mínimo para no perder sería p = (S + costo) / (T + S):', '',
                  '| Objetivo T | Stop S | Acierto de equilibrio |', '|---|---|---|']
        for take, stop in BREAKEVEN_PROFILES:
            lines.append(f'| {pc(take)[1:]} | {pc(stop)[1:]} | {pc(stats.breakeven_hit(take, stop, cost))[1:]} |')
        ref_exits = d['replay_1min']['mexc_futures']['variants']['referencia (15 min, reversión)']['by_exit']
        hit = sum(v['trades'] for k, v in ref_exits.items() if k in ('stop', 'objetivo'))
        total = sum(v['trades'] for v in ref_exits.values())
        live = sum(x['trades'] for v in d['live_books'].values() for k, x in v['by_exit'].items() if k in ('stop', 'take'))
        lines += ['', f'La fila 4 % / 2 % es el perfil de `config/mexc-sim.example.json`. Pero en la repetición de referencia (MEXC futuros)',
                  f'solo {hit} de {total} operaciones salieron por stop u objetivo, y en los libros simulados reales {live}: casi todas',
                  'salen por tiempo o reversión. Por eso lo que decide la viabilidad es el neto por operación («Neto pb/op»),',
                  'negativo en todas las variantes, y no este acierto de equilibrio.', '']
        lines += ['### Por motivo de salida (referencia, MEXC futuros 1 min)', '', '| Salida | Operaciones | Bruto pb/op | Neto pb/op | Permanencia (min) |', '|---|---|---|---|---|']
        ref = d['replay_1min']['mexc_futures']['variants']['referencia (15 min, reversión)']
        for k, v in ref['by_exit'].items():
            lines.append(f"| {k} | {v['trades']} | {v['gross_bps']} | {v['net_bps']} | {v['mean_hold_min']} |")
        lines += ['', f"Operaciones por día (MEXC futuros, 10 posiciones como máximo): {ref['trades_per_day']}. Periodo: {ref['period']}.", '',
                  '### Libros simulados reales (20/11–27/11, copia de solo lectura)', '',
                  '| Mercado | Idas y vueltas | Bruto al toque pb/op | Comisión pb/op | Neto pb/op | Permanencia (min) | Spread estimado pb/op |', '|---|---|---|---|---|---|---|']
        for m, v in d['live_books'].items():
            s = v['summary']
            lines.append(f"| {m} | {v['round_trips']} | {s['gross_touch_bps']} | {s['fee_bps']} | {s['net_bps']} | {s['mean_hold_min']} | {v['spread_cost_bps_est']} |")
            for k, x in v['by_exit'].items():
                lines.append(f"| {m} · {k} | {x['trades']} | {x['gross_touch_bps']} | {x['fee_bps']} | {x['net_bps']} | {x['mean_hold_min']} | |")
        lines.append('')
    for m in MARKETS:
        tr, se, te = (res / f'{s}-{m}.json' for s in ('train', 'selection', 'test'))
        if not tr.exists():
            continue
        lines += [f'## {NAMES[m]}', '']
        t = json.loads(tr.read_text(encoding='utf-8'))
        lines += [f"### Entrenamiento {t['segment'][0][:10]} → {t['segment'][1][:10]} ({t['n_configs']} configuraciones)", '', HEAD]
        if t.get('reference_buy_and_hold'):
            lines.append(row('Referencia: comprar y mantener 1/N', t['reference_buy_and_hold']))
        for k, v in t['results'].items():
            lines.append(row(k + (' ← elegida' if k in t['chosen'].values() else ''), v))
        lines.append('')
        if se.exists():
            s = json.loads(se.read_text(encoding='utf-8'))
            lines += [f"### Selección {s['segment'][0][:10]} → {s['segment'][1][:10]}", '', HEAD]
            if s.get('reference_buy_and_hold'):
                lines.append(row('Referencia: comprar y mantener 1/N', s['reference_buy_and_hold']))
            for k, v in s['results'].items():
                lines.append(row(k + (' → pasa a prueba' if k in s['passed_to_test'] else ''), v))
            lines += ['', f"Pasan a prueba: {', '.join(s['passed_to_test']) or 'ninguna'}", '']
        if te.exists():
            x = json.loads(te.read_text(encoding='utf-8'))
            lines += [f"### Prueba (examinada una vez) {x['segment'][0][:10]} → {x['segment'][1][:10]}", '', HEAD]
            if x.get('reference_buy_and_hold'):
                lines.append(row('Referencia: comprar y mantener 1/N', x['reference_buy_and_hold']))
            for k, v in x['results'].items():
                lines.append(row(k, v))
                lines.append(row(k + ' · costos x2 / desliz. x3', v['stress_costs']))
                lines.append(row(k + ' · ejecución +1 h', v['delayed_1h']))
            lines += ['', '| Configuración | Elegible | 1 Expectativa | 2 Muestra | 3 Riesgo | 3b vs referencia | 4 Estrés | PSR | DSR | Aceptada 1–4 |', '|---|---|---|---|---|---|---|---|---|---|']
            for k, v in x['verdict'].items():
                c = v['checks']
                ok = lambda b: 'sí' if b else 'NO'  # noqa: E731
                lines.append(f"| {k} | {ok(v['eligible'])} | {ok(c['1_expectancy'])} | {ok(c['2_sample'])} | {ok(c['3_risk'])} | {ok(c['3b_vs_reference'])} | "
                             f"{ok(c['4_cost_stress'])} | {x['results'][k].get('psr')} | {x['results'][k].get('dsr')} | {ok(v['accepted_1_to_4'])} |")
            lines.append('')
    an = res / 'analysis.json'
    if an.exists():
        a = json.loads(an.read_text(encoding='utf-8'))['results']
        lines += ['## Desglose descriptivo a posteriori (no se usa para elegir)', '']
        for m in ('mexc_spot', 'mexc_futures'):
            if m not in a:
                continue
            years = sorted({y for v in a[m].values() for y in v['by_year']})
            lines += [f'### {NAMES[m]}: rendimiento neto por año (sin financiación)', '', '| Configuración | ' + ' | '.join(years) + ' |',
                      '|---|' + '---|' * len(years)]
            for k, v in a[m].items():
                lines.append(f'| {k} | ' + ' | '.join(pc(v['by_year'].get(y)) for y in years) + ' |')
            lines += ['', f'### {NAMES[m]}: media anualizada por régimen de BTC (cierre frente a su media de 200 días)', '',
                      '| Configuración | Segmento | Alcista | Bajista |', '|---|---|---|---|']
            for k, v in a[m].items():
                for seg, g in v['by_regime'].items():
                    vals = list(g.values())
                    lines.append(f"| {k} | {seg} | {pc(vals[0]['ann_mean'])} ({vals[0]['days']} d) | {pc(vals[1]['ann_mean'])} ({vals[1]['days']} d) |")
            lines.append('')
            f1 = a[m].get('F1_ema_lenta(bar=1d)')
            if f1:
                lines += [f'Contribución por activo en prueba, F1 diaria ({m}), neta de comisiones: ' +
                          ', '.join(f'{k} {pc(x)}' for k, x in f1['by_segment']['test']['by_asset'].items()), '']
    h9 = res / 'h9.json'
    if h9.exists():
        h = json.loads(h9.read_text(encoding='utf-8'))
        lines += ['## H9 · prueba histórica independiente 2018–2021 (parámetros congelados, examinada una vez)', '',
                  'Primera vela disponible por activo: ' + ', '.join(f'{k} {v}' for k, v in h['first_candle'].items()) + ' (BNB sin datos en OKX).', '', HEAD]
        for m, r in h['results'].items():
            lines.append(row(f'{m} · F1 diaria', r['strategy']))
            lines.append(row(f'{m} · comprar y mantener', r['buy_and_hold']))
        lines += ['', '| Mercado | Neto > 0 | Drawdown < referencia | H9 cumplida | Por año (estrategia) | Por año (referencia) |', '|---|---|---|---|---|---|']
        for m, r in h['results'].items():
            c = r['acceptance_H9']
            yr = lambda d: ', '.join(f'{y}: {pc(v)}' for y, v in d.items())  # noqa: E731
            lines.append(f"| {m} | {'sí' if c['net_positive'] else 'NO'} | {'sí' if c['dd_below_buy_and_hold'] else 'NO'} | {'sí' if c['passed'] else 'NO'} | "
                         f"{yr(r['strategy']['by_year'])} | {yr(r['buy_and_hold']['by_year'])} |")
        lines.append('')
    Path(out).write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(out)


if __name__ == '__main__':
    main(Path(sys.argv[1]), Path(sys.argv[2]))
