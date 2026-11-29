# Viabilidad económica de la estrategia · informe de investigación (viabilidad-v1 y v2)

Fecha: 29/11/2026 (UTC). Todo en simulación MEXC y OKX DEMO; ninguna orden con dinero real. Las tablas completas, generadas
directamente de los resultados, están en [RESULTADOS.md](RESULTADOS.md); los JSON originales en [resultados/](resultados/).

## 1. Conclusión

**Todavía no hay una estrategia con rentabilidad neta demostrada.** Ninguno de los candidatos evaluados cumple a la vez los
criterios fijados antes de ver los datos (expectativa positiva con incertidumbre, muestra suficiente, drawdown limitado,
mejora frente a una referencia sencilla y resistencia a costos). Por eso **no se recomienda operar con dinero real ni activar
ninguna estrategia como política del bot**.

Lo que sí queda demostrado:

1. La estrategia vigente (`mexc-rules-v1`, EMA 20/50 en velas de 1 minuto, 15 minutos de permanencia máxima) **no tiene
   ventaja antes de costos**: −0,6 pb por operación (t = −2,6) en 24 883 operaciones, frente a 14 pb de costo por ida y vuelta.
   Los libros simulados reales lo confirman: spot −10,6 pb y futuros −3,5 pb netos por operación (20–27/11).
2. **La frecuencia es la causa principal de las pérdidas**: con la misma regla, el costo anual pasa del 69 % (velas de 1 h)
   al 2,7 % (velas diarias).
3. Una regla de **tendencia diaria** (F1) es el candidato más prometedor: redujo el drawdown frente a comprar y mantener en
   todos los periodos y en la historia independiente 2018–2021 rindió +73,6 %/año (IC 95 % [+24,6; +126] %) con un drawdown del
   40 % frente al 81 % de la referencia. Pero en la prueba 2025–2026 no fue significativa en spot (+2,1 %/año) y en futuros no
   había superado la selección; como esa hipótesis se formuló después de ver la prueba, **solo los datos nuevos pueden
   confirmarla**. Está congelada y en seguimiento paper diario desde el 29/11/2026.
4. El **carry de financiación** (largo spot + corto perpetuo) es la única familia con expectativa neta positiva y significativa
   en prueba (MEXC +0,52 %/año, IC [+0,29; +0,78] %), pero con solo 20 operaciones y un rendimiento demasiado pequeño para
   compensar riesgos que el modelo no incluye (contraparte, liquidación del perpetuo corto).

## 2. Método

Protocolo preregistrado y commiteado antes de descargar los datos y de calcular cualquier resultado:
`backtests/viabilidad_v1/protocol.json` (commit `84055e7`), enmienda A1 antes de resultados (`896d9af`) y protocolo de la
siguiente fase `protocol-v2.json` (`e6ef966`) antes de cualquier dato prospectivo.

- **Datos**: velas horarias públicas 2022-01-01 → 2026-11-28 de OKX spot, OKX swap y MEXC futuros (12 activos fijados de
  antemano: BTC, ETH, SOL, XRP, BNB, DOGE, ADA, LTC, LINK, AVAX, DOT, TRX), financiación de MEXC (desde el 07/06/2025) y, por la
  enmienda A1, de Binance donde MEXC no tiene registro (correlación MEXC–Binance 0,79–0,995 en el tramo común). Manifiesto
  SHA-256: `resultados/data-manifest.json`. MEXC spot no sirve historia antigua por API: sus precios se aproximan con OKX spot y
  se le aplican los costos de MEXC.
- **Separación temporal**: entrenamiento 2022-01 → 2024-06, selección 2024-07 → 2025-06, prueba 2025-07 → 2026-11-28,
  examinada **una sola vez por mercado** (archivos `test-examined-*.json`; el script se niega a repetirla).
- **Mercados evaluados por separado**: MEXC spot (solo largos), MEXC futuros (largos/cortos), OKX spot, OKX swap y carry
  MEXC / OKX. Una mejora en uno no se supone válida en otro.
- **Costos**: comisión taker por lado (MEXC spot 0,05 %, MEXC futuros 0,05 %, OKX spot 0,10 %, OKX swap 0,05 %),
  deslizamiento 2 pb por lado, financiación por liquidación de 8 h (sin registro: 0,01 % en contra). Estrés: comisiones ×2 y
  deslizamiento ×3; ejecución 1 hora tarde.
- **Presupuesto de experimentos**: 5 familias, 11 configuraciones por mercado direccional y 2 por carry (48 en total);
  ninguna se añadió después de ver resultados. Se informa el Sharpe deflactado (Bailey y López de Prado) con ese número de
  intentos. Incertidumbre: bootstrap por bloques semanales, 4 000 réplicas, semilla fija; IC 95 % (Bonferroni para dos
  candidatos por mercado).
- **Referencia sencilla**: comprar y mantener 1/N el mismo universo, con costos.

## 3. Diagnóstico de la estrategia vigente (1 minuto)

| Concepto (MEXC futuros, 20/10–27/11) | pb por operación |
|---|---|
| Señal antes de costos | −0,6 |
| Comisión (2 lados) | −10,0 |
| Spread y deslizamiento (2 lados) | −4,0 |
| Financiación | 0,0 |
| **Neto** | **−14,6** |

- **Frecuencia**: 638 operaciones al día con 10 posiciones como máximo; cada una nace con −14 pb.
- **Salidas por reversión**: 72 % de las salidas, −14,3 pb brutos de media; las que llegan al límite de tiempo ganan +33,9 pb
  brutos. La salida por reversión corta las operaciones que empiezan mal, pero sin ventaja de entrada el conjunto queda en ~0.
  Quitarla no arregla nada (−0,96 pb brutos); alargar la permanencia a 240 min sin reversión sube el bruto a +8,6 pb, todavía
  por debajo del costo.
- **Por activo, hora y volatilidad**: ningún activo, franja horaria ni régimen de rango tiene ventaja bruta que cubra el
  costo (detalle en RESULTADOS.md). En el libro real de futuros algunos tokens de acciones (SOXL, SNDK) dieron bruto positivo
  en una semana, una muestra demasiado corta para elegir mercados.

## 4. Alternativas y resultados

| Familia (hipótesis) | Entrenamiento | Selección | Prueba | Causa del resultado |
|---|---|---|---|---|
| F1 EMA lenta (H1: menos frecuencia) | 1 h pierde (costo 69 %/año), 4 h ≈ 0, diaria positiva | diaria pasa en spot, no en futuros | spot +2,1 %, OKX spot +1,2 %; futuros +32 % (no elegible) | protege en tendencia bajista; IC contienen el 0 |
| F2 momentum de serie temporal (H2) | positiva | por debajo de la referencia | −14 % spot, +1 % futuros | giros de tendencia en 2025–2026 |
| F3 momentum con objetivo de volatilidad (H3) | mejor Sharpe de entrenamiento | no supera la selección | −8 % spot, +3 % futuros | el tamaño reduce el riesgo pero no la falta de señal |
| F4 rotación semanal top-3 (H4: selección de mercados) | positiva | mejor Sharpe de selección | −13 a −15 % en los 4 mercados; drawdown 58 % | sin filtro de mercado, compra los activos fuertes al final de cada subida |
| F5 carry de financiación (H5) | +2,7 %/año | +1,9 %/año | +0,5 %/año MEXC, +0,4 % OKX (significativo) | financiación baja en 2025–2026; solo 20 operaciones |

Comprar y mantener perdió −30 %/año en la prueba, con un drawdown del 67 %: en ese contexto, «perder menos» no basta, el
criterio exige expectativa positiva demostrable.

## 5. Siguiente experimento (viabilidad-v2) y validación prospectiva

Preregistrado en `protocol-v2.json` y en marcha:

| Hipótesis | Qué se mide | Duración / presupuesto | Aceptación |
|---|---|---|---|
| H9 historia larga 2018–2021 | F1 diaria congelada | hecho (1 ejecución) | **cumplida**: neto > 0 y drawdown < referencia en spot y futuros |
| H6 tendencia diaria | paper diario MEXC spot y futuros | ≥ 365 días | IC 95 % > 0, drawdown ≤ 30/25 %, Sharpe > referencia; se descarta a 90 días si DD > 25 % o neto < −15 % |
| H7 costos reales | órdenes ≤ 10 USDT en OKX DEMO a la hora de la decisión | 2 semanas, ≤ 50 órdenes, **requiere el clic del propietario** | costo por lado ≤ 1,5 × el supuesto |
| H8 carry | paper diario MEXC y OKX | ≥ 180 días | > 3 %/año neto, drawdown ≤ 2 %, ≥ 30 entradas |
| Candidatos v1 (F4) | paper diario en los 4 mercados | ≥ 90 días y ≥ 20 operaciones | no quedar por debajo del percentil 5 de la prueba a 90 días (≈ −33 %) |

Los seguimientos (`viability/`) usan solo velas diarias públicas, deciden al cierre UTC, ejecutan en la apertura siguiente
con los mismos costos, registran el hash de los parámetros y de las entradas de cada decisión y se pueden repetir de forma
determinista (el dashboard muestra «Repetición determinista: OK»). Cada día decidido lleva su origen: `en_vivo` (registrado
≤ 2 h después del cierre), `reconstruido` (registrado más tarde, p. ej. tras un corte de luz o con el servidor apagado, con las
mismas velas cerradas) o `previa_congelacion` (vela cerrada antes de congelar: no cuenta como evidencia). Solo los días
posteriores a la congelación cuentan para los 90/180/365 días. Estado al 29/11/2026: congelado a las 02:25 UTC; el único día
decidido (vela del 28/11) es `previa_congelacion`, así que hay **0 días prospectivos**. Tras el corte de luz de esa madrugada se
comprobó que los ocho libros de seguimiento, los libros MEXC y el diario OKX siguen íntegros.

## 6. Qué impide hoy demostrar rentabilidad o avanzar hacia uso real

1. **Potencia estadística**: con una volatilidad anual del 25–30 %, confirmar un efecto de +20 %/año al 95 % requiere del orden
   de 9 años de datos independientes. 90 días de paper solo pueden refutar; 365 días solo confirman efectos grandes.
2. **Un solo régimen reciente**: la prueba 2025–2026 es casi entera bajista; la historia 2018–2021 ayuda pero tiene menos
   activos (BTC/ETH en 2018–2019, BNB sin datos).
3. **Costos supuestos**: el deslizamiento (2 pb) y las comisiones son supuestos; falta medir costos reales (H7) y la cuenta OKX
   DEMO está en modo Spot (perpetuos no operables hasta que el propietario cambie el modo).
4. **Sesgo de supervivencia** del universo (12 activos que siguen listados) y precio de MEXC spot aproximado con OKX.
5. **Riesgos no modelados**: contraparte de la plataforma, liquidación del perpetuo corto en el carry, interrupciones del
   servidor (hubo un apagado de ~5 h el 27/11 con salidas tardías por tiempo).
6. **Operación continua**: el seguimiento corre dentro del servidor integrado; si el servidor está apagado, hay que ejecutar
   `python -m viability` para registrar los días pendientes (quedan como reconstruidos).

## 7. Configuración recomendada respaldada por la evidencia

- Mantener MEXC en simulación local y OKX en DEMO; **real bloqueado**.
- No usar `mexc-rules-v1` (1 minuto, taker) como estrategia económica: su resultado esperado es −10 a −15 pb por operación. Puede
  seguir como ejercicio del motor, sabiendo que pierde por diseño.
- No activar ninguna de las alternativas como política. Dejar correr los 8 seguimientos paper congelados y revisar a los 90
  días con los criterios ya escritos, sin reajustar parámetros.

## 8. Reproducción

```powershell
$P='C:\Users\jmns2\Documents\Codex\2026-11-08\trading-bot-predictive-research-v1\.venv-research\Scripts\python.exe'
& $P backtests/viabilidad_v1/diagnose.py ../entregas-paper-v1/evaluacion-indicadores-20261127/copia-datos <copia-de-libros> <salida>
& $P backtests/viabilidad_v1/research.py runtime/research/viabilidad-v1/data <salida-nueva> train   # luego selection
& $P backtests/viabilidad_v1/report.py runtime/research/viabilidad-v1/results docs/integrated/viabilidad/RESULTADOS.md
& $P -m viability --status
```

La etapa `test` y `h9.py` se niegan a repetirse sobre la carpeta de resultados original.
