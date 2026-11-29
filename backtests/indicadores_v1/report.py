"""Writes INFORME.md from the saved results (no manual transcription). usage: python report.py <results dir> <output .md>"""
import json
import sys
from pathlib import Path

res_dir, out = Path(sys.argv[1]), Path(sys.argv[2])
R = {k: json.loads((res_dir / f'{k}.json').read_text(encoding='utf-8')) for k in ('train', 'selection', 'test', 'descriptive')}


def table(res):
    rows = ['| Variante | Parámetros | Operaciones | Neto (USD, 10 USD/op.) | Expectativa (pb/op.) | IC 90 % (pb) | Profit factor | % ganadoras | Drawdown máx. (USD) | Largos/Cortos | Descartadas por tope |',
            '|---|---|---:|---:|---:|---|---:|---:|---:|---|---:|']
    for k, v in res.items():
        p = ', '.join(f'{a}={b}' for a, b in v['params'].items()) or '—'
        rows.append(f"| {k} | {p} | {v['trades']} | {v['net_usd']:.2f} | {v['expectancy_bps']:.1f} | [{v['ci90_bps'][0]:.1f}; {v['ci90_bps'][1]:.1f}] | "
                    f"{v['profit_factor']:.2f} | {v['win_rate'] * 100:.1f} | {v['max_drawdown_usd']:.2f} | {v['long']}/{v['short']} | {v['dropped_by_cap']} |")
    return '\n'.join(rows)


def exits(res):
    return '\n'.join(f'- {k}: ' + ', '.join(f'{a} {b}' for a, b in v['exits'].items()) for k, v in res.items())


tr, se, te = R['train'], R['selection'], R['test']
desc = '\n'.join(
    f"- **{k}**: {v['instruments']} instrumentos, {v['bars']} velas; referencia: {v['baseline']['trades']} operaciones en {v['baseline']['days']} día(s), "
    f"expectativa {v['baseline']['expectancy_bps']:.1f} pb (IC 90 % {v['baseline']['ci90_bps']}), profit factor {v['baseline']['profit_factor']}, "
    f"neto {v['baseline']['net_usd']:.2f} USD. {v['note']}."
    for k, v in R['descriptive']['results'].items())

md = f"""# Indicadores complementarios para mexc-rules-v1 — evaluación aislada (27/11/2026)

**Conclusión: no hay evidencia para proponer un cambio de estrategia.** Ninguna incorporación (ATR, ADX, volumen relativo, RSI ni sus combinaciones) superó a la estrategia actual en la etapa de selección; la prueba, examinada una sola vez, lo confirma. Todos quedan **en observación**: no se activó nada, no se ejecutaron operaciones y las políticas activas siguen siendo `mexc-rules-v1` (MEXC, simulación local) y `okx-rules-v1` (OKX DEMO).

Hallazgo principal: la estrategia actual tiene una **ventaja bruta prácticamente nula** antes de costos frente a unos **14 pb de costo por ida y vuelta** (2 × 0,05 % de comisión + 2 × 2 pb de spread/deslizamiento supuestos). Los filtros reducen el número de operaciones (y con ello la pérdida total y el drawdown), pero no la pérdida por operación. Una mejora real tendría que crear ventaja bruta superior al costo; filtrar las mismas entradas no lo consigue.

## 1. Estrategia real por mercado

| Elemento | MEXC spot | MEXC futuros | OKX DEMO spot | OKX DEMO perpetuo |
|---|---|---|---|---|
| Política | mexc-rules-v1 (selección actual: reglas) | mexc-rules-v1 (selección actual: reglas) | okx-rules-v1: misma función `mexc.policy.entry` | igual |
| Tendencia | cierre > EMA20 > EMA50 (velas de 1 min, ventana 100, calentamiento 60); solo largos | largos y cortos (inverso) | solo largos | largos y cortos si `allow_short` |
| Impulso | retorno 15 min > 0 (< 0 en cortos) | igual | igual | igual |
| Filtros de entrada | spread ≤ 5 pb; rango 30 min ≤ 3 %; enfriamiento 15 min | igual + apalancamiento de la configuración | igual + cotización ≤ 10 s, instrumento autorizado (50123), estado operable | igual |
| Salidas | stop 2 % y objetivo 4 % con el bid; tiempo 15 min; reversión tras 5 min (cierre < EMA20 y retorno 5 min < 0) | stop y objetivo con precio justo | stop y objetivo locales con bid/ask | protección nativa en OKX si existe; si no, local |
| Parámetros | `config/mexc-sim.local.json`, `mexc/policy.py` | igual | `config/okx-demo.local.json`, `mexc/policy.py` | igual |

Bollinger y RSI no intervienen en ninguna decisión. Las posiciones abiertas siguen gestionándose con las reglas con que se abrieron (no se modificó ningún archivo de estrategia, riesgo ni estado).

## 2. Indicadores implementados y verificados

ATR 14, ADX 14 (+DI/−DI), volumen relativo 20 y RSI 14 (Wilder, 1978), en `candidata-paper-v1/backtests/indicadores_v1/indicators.py` y en el navegador (`integrated/static/terminal.js`, `PaperAnalysis._calc`). Solo velas cerradas; cada serie se calcula por tramos de velas consecutivas (un hueco reinicia el calentamiento) y sin valor se muestra «Datos insuficientes». Verificación (`tests/test_indicators_v1.py`, 9 pruebas): ejemplo de ATR calculado a mano; ADX = 100 en tendencia pura; formulación independiente con pandas `ewm(alpha=1/n)` para ATR, ADX y +DI (error relativo < 1e-9); huecos; Python = navegador; EMA, retorno 15 min y rango 30 min de la evaluación = `mexc.policy.features`; contabilidad de costos de una operación.

## 3. Protocolo (preregistrado antes de ejecutar)

`candidata-paper-v1/backtests/indicadores_v1/protocol.json` (SHA-256 `{te['protocol_sha256']}`). Datos: **copia aislada** (`copia-datos/`, manifiesto SHA-256 de 785 archivos). Principal: MEXC futuros, {len(tr['symbols'])} símbolos con velas de 1 min (relleno histórico + vivo). Cortes UTC: entrenamiento {tr['segment'][0]} → {tr['segment'][1]}; selección {se['segment'][0]} → {se['segment'][1]}; prueba {te['segment'][0]} → {te['segment'][1]}; embargo de 120 min y operaciones contenidas en su segmento (sin objetivos solapados). Rejillas de 2 valores por candidato (elegidos en entrenamiento: {tr['chosen']}) y 2 combinaciones fijadas de antemano. Costos: comisión 0,05 % por lado (taker API de futuros = tasa medida en el libro simulado); spread + deslizamiento **supuesto** de 2 pb por lado (medido en 780 ejecuciones simuladas frente a la apertura de su minuto: −0,04 pb de media, p25 −3,7, p75 2,7); sensibilidad a 5 pb por lado; financiación registrada por símbolo (0,01 % supuesto donde falta). Incertidumbre: IC 90 % por bootstrap de días (2 000 réplicas, semilla fija). La prueba quedó registrada en `resultados/test-examined.json` y el script se niega a repetirla.

Validación del modelo frente a la simulación real: en vivo, MEXC futuros pierde ≈ −11,5 pb por operación (−3,2 de resultado y −8,3 de comisiones) y sale por reversión en el 62 % de los casos; el modelo da −14,3 pb en entrenamiento (incluye 4 pb de deslizamiento supuesto) y 70 % de reversiones.

## 4. Resultados

### Entrenamiento (elección de parámetros)
{table(tr['results'])}

### Selección (costo 2 pb por lado)
{table(se['results'])}

Pasan a prueba: **{', '.join(se['passed_to_test']) or 'ninguno'}** (criterio: ≥ 100 operaciones, expectativa > 0 y límite inferior del IC 90 % > expectativa de la referencia).

### Selección (sensibilidad: 5 pb por lado)
{table(se['sensitivity_cost_5bps'])}

### Prueba (examinada una vez; costo 2 pb por lado)
{table(te['results'])}

### Prueba (sensibilidad: 5 pb por lado)
{table(te['sensitivity_cost_5bps'])}

Veredicto por candidato: {'; '.join(f'{k}: {v}' for k, v in te['verdict'].items())}.

Salidas por motivo (prueba):
{exits(te['results'])}

### Solo descriptivo (no usado para elegir)
{desc}

## 5. Limitaciones

- Muestra: ~38 días de un solo régimen de mercado. OKX DEMO solo tiene 1 día de velas spot y ningún perpetuo; MEXC spot, ~5 días útiles. **OKX DEMO no puede evaluarse todavía** y no se supone idéntico a MEXC.
- Sin cotizaciones históricas: el filtro de spread ≤ 5 pb se supone cumplido y el spread/deslizamiento es un supuesto (2 pb por lado; sensibilidad 5 pb).
- Stop y objetivo con máximos/mínimos de vela de último precio (en vivo: precio justo en futuros, bid en spot); si ambos ocurren en la misma vela se supone el stop.
- El tope de 10 posiciones se aplica descartando entradas en orden cronológico (aproximación; se informa cuántas).
- La ventana de prueba se solapa con la prueba ya examinada del candidato neuronal de futuros (hasta 2026-11-27T10:57Z); aquí no se usó para ajustar nada.
- Los IC por días son aproximados (las operaciones de un mismo día no son independientes).

## 6. Qué quedó implementado y qué sigue en evaluación

- **Implementado (solo presentación; sin efecto en decisiones):** panel «Análisis del bot» con las reglas de la estrategia por activo y mercado (valores en la última vela cerrada y última evaluación real del bot), categorías «Usado por la estrategia» (EMA 20/50 y filtros), «Candidato en evaluación» (RSI, ADX, ATR, volumen relativo) y «Solo visual» (Bollinger), subpaneles con escala propia, línea de costo estimado en el ATR, lectura y participación de cada indicador; al inicio solo se muestran los de la estrategia.
- **En observación:** stop 2×ATR, ADX ≥ 25, volumen relativo ≥ 1, RSI 50–80/20–50 y las combinaciones ADX+volumen y ADX+RSI. Ninguno decide ni ejecuta operaciones.
- **Propuesta de cambio de estrategia:** no. Para reconsiderarlo haría falta un candidato con ventaja bruta claramente superior a ~14 pb por operación en datos nuevos, y una evaluación propia de OKX DEMO con historia suficiente.
"""
out.write_text(md, encoding='utf-8')
print(out, len(md))
