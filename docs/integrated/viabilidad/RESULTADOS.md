# viabilidad-v1 · resultados (generado desde los JSON; no editar a mano)

## Diagnóstico de mexc-rules-v1 (1 min, descriptivo)

| Mercado | Variante | Operaciones | Bruto pb/op | Comisión pb/op | Spread+desliz. pb/op | Financiación pb/op | Neto pb/op | Acierto bruto | Permanencia media (min) | t bruto |
|---|---|---|---|---|---|---|---|---|---|---|
| mexc_futures | referencia (15 min, reversión) | 24883 | -0.6 | 10.0 | 4.0 | 0.0 | -14.6 | 0.342 | 9.8 | -2.58 |
| mexc_futures | sin salida por reversión | 20533 | -0.96 | 10.0 | 4.0 | 0.01 | -14.97 | 0.471 | 15.0 | -3.04 |
| mexc_futures | tiempo máximo 60 min | 22020 | -1.23 | 10.0 | 4.0 | 0.01 | -15.23 | 0.311 | 13.1 | -2.52 |
| mexc_futures | tiempo máximo 240 min | 21968 | -1.2 | 10.0 | 4.0 | 0.01 | -15.21 | 0.311 | 13.2 | -2.46 |
| mexc_futures | 240 min sin reversión | 2442 | 8.58 | 9.99 | 4.0 | 0.18 | -5.59 | 0.473 | 202.7 | 1.76 |
| mexc_spot | referencia (15 min, reversión) | 940 | -2.48 | 10.0 | 4.0 | 0.0 | -16.48 | 0.319 | 34.8 | -2.12 |
| mexc_spot | sin salida por reversión | 803 | -1.9 | 10.0 | 4.0 | 0.0 | -15.9 | 0.421 | 44.5 | -1.16 |
| mexc_spot | tiempo máximo 60 min | 809 | -1.15 | 10.0 | 4.0 | 0.0 | -15.15 | 0.309 | 42.4 | -0.77 |
| mexc_spot | tiempo máximo 240 min | 807 | -1.24 | 10.0 | 4.0 | 0.0 | -15.24 | 0.307 | 42.5 | -0.83 |
| mexc_spot | 240 min sin reversión | 132 | 3.94 | 10.0 | 4.0 | 0.0 | -10.07 | 0.439 | 740.5 | 0.2 |

### Acierto con intervalo de Wilson (95 %)

Derivado de los aciertos y operaciones guardados (redondeados a 3 decimales; el intervalo se ensancha para cubrir
todas las cuentas compatibles con ese redondeo). Las operaciones se solapan entre activos, así que el intervalo
supone independencia y es optimista.

| Mercado | Variante | Operaciones | Acierto neto | IC 95 % neto | Acierto bruto | IC 95 % bruto |
|---|---|---|---|---|---|---|
| mexc_futures | referencia (15 min, reversión) | 24883 | 18.5 % | [18.0 %, 19.0 %] | 34.2 % | [33.6 %, 34.8 %] |
| mexc_futures | sin salida por reversión | 20533 | 24.4 % | [23.8 %, 25.0 %] | 47.1 % | [46.4 %, 47.8 %] |
| mexc_futures | tiempo máximo 60 min | 22020 | 15.3 % | [14.8 %, 15.8 %] | 31.1 % | [30.4 %, 31.8 %] |
| mexc_futures | tiempo máximo 240 min | 21968 | 15.3 % | [14.8 %, 15.8 %] | 31.1 % | [30.4 %, 31.8 %] |
| mexc_futures | 240 min sin reversión | 2442 | 39.9 % | [38.0 %, 41.9 %] | 47.3 % | [45.3 %, 49.3 %] |
| mexc_spot | referencia (15 min, reversión) | 940 | 19.4 % | [17.0 %, 22.0 %] | 31.9 % | [29.0 %, 35.0 %] |
| mexc_spot | sin salida por reversión | 803 | 25.0 % | [22.2 %, 28.1 %] | 42.1 % | [38.7 %, 45.5 %] |
| mexc_spot | tiempo máximo 60 min | 809 | 16.8 % | [14.4 %, 19.5 %] | 30.9 % | [27.8 %, 34.2 %] |
| mexc_spot | tiempo máximo 240 min | 807 | 16.9 % | [14.4 %, 19.6 %] | 30.7 % | [27.6 %, 34.0 %] |
| mexc_spot | 240 min sin reversión | 132 | 37.1 % | [29.4 %, 45.6 %] | 43.9 % | [35.8 %, 52.5 %] |

### Acierto de equilibrio

Costo de ida y vuelta supuesto: 0.14 % (comisión 0.05 % + deslizamiento 0.02 % por lado). Si una operación solo saliera por su objetivo (+T) o su stop (−S), el
acierto mínimo para no perder sería p = (S + costo) / (T + S):

| Objetivo T | Stop S | Acierto de equilibrio |
|---|---|---|
| 4.0 % | 2.0 % | 35.7 % |
| 2.0 % | 2.0 % | 53.5 % |
| 1.0 % | 1.0 % | 57.0 % |
| 0.5 % | 0.5 % | 64.0 % |

La fila 4 % / 2 % es el perfil de `config/mexc-sim.example.json`. Pero en la repetición de referencia (MEXC futuros)
solo 40 de 24883 operaciones salieron por stop u objetivo, y en los libros simulados reales 0: casi todas
salen por tiempo o reversión. Por eso lo que decide la viabilidad es el neto por operación («Neto pb/op»),
negativo en todas las variantes, y no este acierto de equilibrio.

### Por motivo de salida (referencia, MEXC futuros 1 min)

| Salida | Operaciones | Bruto pb/op | Neto pb/op | Permanencia (min) |
|---|---|---|---|---|
| objetivo | 14 | 400.0 | 386.12 | 7.6 |
| reversión | 17797 | -14.3 | -28.3 | 7.8 |
| stop | 26 | -200.0 | -214.0 | 3.2 |
| tiempo | 7046 | 33.93 | 19.93 | 15.0 |

Operaciones por día (MEXC futuros, 10 posiciones como máximo): 638.0. Periodo: ['2026-10-20', '2026-11-27'].

### Libros simulados reales (20/11–27/11, copia de solo lectura)

| Mercado | Idas y vueltas | Bruto al toque pb/op | Comisión pb/op | Neto pb/op | Permanencia (min) | Spread estimado pb/op |
|---|---|---|---|---|---|---|
| mexc_spot | 434 | -1.53 | 9.1 | -10.63 | 12.2 | 1.94 |
| mexc_spot · reversal | 193 | -17.1 | 9.32 | -26.42 | 10.6 | |
| mexc_spot · time | 241 | 10.95 | 8.93 | 2.02 | 13.4 | |
| mexc_futures | 438 | 6.46 | 10.0 | -3.54 | 14.0 | 0.83 |
| mexc_futures · reversal | 272 | -17.41 | 10.0 | -27.41 | 7.7 | |
| mexc_futures · time | 166 | 45.58 | 10.0 | 35.58 | 24.2 | |

## MEXC spot (solo largos)

### Entrenamiento 2022-01-01 → 2024-07-01 (11 configuraciones)

| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |
|---|---|---|---|---|---|---|---|---|---|
| Referencia: comprar y mantener 1/N | +20.9 % | [-50.6 %, +93.2 %] | 0.34 | -68.8 % | 12 | +22.3 % | -0.1 % | -0.0 % | 0.87 |
| F1_ema_lenta(bar=1h) | -20.7 % | [-46.7 %, +7.0 %] | -0.83 | -49.3 % | 7072 | +13.9 % | -34.1 % | -0.0 % | 487.64 |
| F1_ema_lenta(bar=4h) | +5.2 % | [-24.7 %, +39.2 %] | 0.21 | -28.5 % | 1654 | +13.8 % | -8.0 % | -0.0 % | 113.82 |
| F1_ema_lenta(bar=1d) ← elegida | +17.7 % | [-14.4 %, +51.4 %] | 0.71 | -30.6 % | 247 | +19.4 % | -1.2 % | -0.0 % | 16.92 |
| F2_tsmom(lookback_days=20) | +21.2 % | [-22.0 %, +64.4 %] | 0.61 | -40.2 % | 510 | +24.4 % | -2.5 % | -0.0 % | 35.14 |
| F2_tsmom(lookback_days=60) | +5.0 % | [-38.0 %, +47.9 %] | 0.14 | -50.1 % | 354 | +7.3 % | -1.7 % | -0.0 % | 24.5 |
| F2_tsmom(lookback_days=120) ← elegida | +28.4 % | [-8.7 %, +65.8 %] | 0.88 | -23.8 % | 167 | +29.8 % | -0.8 % | -0.0 % | 11.47 |
| F4_xs_mom(lookback_days=14) | +26.4 % | [-36.9 %, +89.4 %] | 0.46 | -45.0 % | 144 | +30.9 % | -2.7 % | -0.0 % | 38.38 |
| F4_xs_mom(lookback_days=28) ← elegida | +40.2 % | [-31.8 %, +112.9 %] | 0.67 | -42.4 % | 102 | +42.7 % | -1.9 % | -0.0 % | 27.19 |
| F4_xs_mom(lookback_days=56) | +22.4 % | [-47.2 %, +94.1 %] | 0.37 | -63.4 % | 70 | +25.5 % | -1.3 % | -0.0 % | 18.66 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) ← elegida | +21.7 % | [-0.8 %, +44.9 %] | 1.15 | -13.1 % | 167 | +22.6 % | -0.7 % | -0.0 % | 10.19 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.8) | +27.8 % | [-6.2 %, +62.6 %] | 0.96 | -21.7 % | 167 | +29.2 % | -0.8 % | -0.0 % | 11.83 |

### Selección 2024-07-01 → 2025-07-01

| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |
|---|---|---|---|---|---|---|---|---|---|
| Referencia: comprar y mantener 1/N | +54.6 % | [-84.3 %, +192.9 %] | 0.81 | -50.0 % | 12 | +58.4 % | -0.1 % | -0.0 % | 1.0 |
| F1_ema_lenta(bar=1d) → pasa a prueba | +30.1 % | [-39.7 %, +113.6 %] | 0.94 | -30.0 % | 123 | +32.6 % | -1.4 % | -0.0 % | 20.36 |
| F2_tsmom(lookback_days=120) | +25.6 % | [-68.3 %, +126.1 %] | 0.56 | -41.1 % | 84 | +29.3 % | -1.0 % | -0.0 % | 13.63 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | +19.2 % | [-25.6 %, +68.7 %] | 0.91 | -17.2 % | 84 | +20.4 % | -0.8 % | -0.0 % | 10.7 |
| F4_xs_mom(lookback_days=28) → pasa a prueba | +64.7 % | [-75.9 %, +213.6 %] | 1.00 | -50.4 % | 57 | +72.2 % | -2.6 % | -0.0 % | 37.56 |

Pasan a prueba: F4_xs_mom(lookback_days=28), F1_ema_lenta(bar=1d)

### Prueba (examinada una vez) 2025-07-01 → 2026-11-28

| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |
|---|---|---|---|---|---|---|---|---|---|
| Referencia: comprar y mantener 1/N | -29.9 % | [-120.7 %, +58.7 %] | -0.54 | -67.1 % | 12 | -30.2 % | -0.1 % | -0.0 % | 0.0 |
| F1_ema_lenta(bar=1d) | +2.1 % | [-33.3 %, +38.9 %] | 0.10 | -25.2 % | 145 | +3.5 % | -1.2 % | -0.0 % | 16.95 |
| F1_ema_lenta(bar=1d) · costos x2 / desliz. x3 | +0.5 % | [-34.8 %, +37.0 %] | 0.03 | -26.4 % | 145 | +3.5 % | -2.7 % | -0.0 % | 16.95 |
| F1_ema_lenta(bar=1d) · ejecución +1 h | +2.1 % | [-32.4 %, +38.2 %] | 0.10 | -24.4 % | 145 | +3.5 % | -1.2 % | -0.0 % | 16.95 |
| F2_tsmom(lookback_days=120) | -14.1 % | [-68.1 %, +37.1 %] | -0.43 | -48.1 % | 67 | -13.9 % | -0.5 % | -0.0 % | 7.62 |
| F2_tsmom(lookback_days=120) · costos x2 / desliz. x3 | -14.8 % | [-68.6 %, +36.2 %] | -0.45 | -48.5 % | 67 | -13.9 % | -1.2 % | -0.0 % | 7.62 |
| F2_tsmom(lookback_days=120) · ejecución +1 h | -14.1 % | [-68.0 %, +37.3 %] | -0.43 | -48.2 % | 70 | -13.9 % | -0.6 % | -0.0 % | 7.8 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | -8.3 % | [-44.2 %, +25.8 %] | -0.41 | -33.5 % | 67 | -8.0 % | -0.5 % | -0.0 % | 6.8 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) · costos x2 / desliz. x3 | -8.9 % | [-44.9 %, +25.1 %] | -0.44 | -33.9 % | 67 | -8.0 % | -1.1 % | -0.0 % | 6.8 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) · ejecución +1 h | -8.2 % | [-43.9 %, +25.8 %] | -0.40 | -33.7 % | 70 | -7.9 % | -0.5 % | -0.0 % | 6.92 |
| F4_xs_mom(lookback_days=28) | -13.0 % | [-83.7 %, +58.7 %] | -0.28 | -58.5 % | 70 | -11.1 % | -2.3 % | -0.0 % | 32.37 |
| F4_xs_mom(lookback_days=28) · costos x2 / desliz. x3 | -15.9 % | [-86.7 %, +55.7 %] | -0.35 | -59.4 % | 70 | -11.1 % | -5.3 % | -0.0 % | 32.37 |
| F4_xs_mom(lookback_days=28) · ejecución +1 h | -14.1 % | [-84.8 %, +58.0 %] | -0.30 | -59.8 % | 70 | -12.1 % | -2.3 % | -0.0 % | 32.37 |

| Configuración | Elegible | 1 Expectativa | 2 Muestra | 3 Riesgo | 3b vs referencia | 4 Estrés | PSR | DSR | Aceptada 1–4 |
|---|---|---|---|---|---|---|---|---|---|
| F1_ema_lenta(bar=1d) | sí | NO | sí | sí | sí | sí | 0.5465 | 0.181 | NO |
| F2_tsmom(lookback_days=120) | NO | NO | sí | NO | sí | NO | 0.3009 | 0.0581 | NO |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | NO | NO | sí | NO | sí | NO | 0.3111 | 0.0611 | NO |
| F4_xs_mom(lookback_days=28) | sí | NO | sí | NO | sí | NO | 0.3691 | 0.0863 | NO |

## MEXC futuros (largos/cortos)

### Entrenamiento 2022-01-01 → 2024-07-01 (11 configuraciones)

| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |
|---|---|---|---|---|---|---|---|---|---|
| Referencia: comprar y mantener 1/N | +19.0 % | [-51.8 %, +89.6 %] | 0.31 | -65.6 % | 12 | +23.5 % | -0.1 % | -3.4 % | 0.8 |
| F1_ema_lenta(bar=1h) | -58.5 % | [-98.2 %, -17.3 %] | -1.40 | -81.6 % | 14798 | +15.0 % | -69.0 % | -3.0 % | 985.99 |
| F1_ema_lenta(bar=4h) | +0.9 % | [-43.6 %, +49.1 %] | 0.02 | -39.9 % | 3574 | +23.3 % | -16.7 % | -3.9 % | 238.14 |
| F1_ema_lenta(bar=1d) ← elegida | +9.6 % | [-34.6 %, +58.9 %] | 0.23 | -58.7 % | 572 | +17.8 % | -2.7 % | -4.1 % | 38.11 |
| F2_tsmom(lookback_days=20) | +13.4 % | [-39.5 %, +72.2 %] | 0.29 | -59.7 % | 1080 | +25.3 % | -5.0 % | -4.4 % | 71.96 |
| F2_tsmom(lookback_days=60) | -19.2 % | [-71.5 %, +32.9 %] | -0.40 | -73.7 % | 743 | -10.7 % | -3.5 % | -4.2 % | 49.51 |
| F2_tsmom(lookback_days=120) ← elegida | +26.5 % | [-23.7 %, +78.5 %] | 0.60 | -41.3 % | 360 | +34.2 % | -1.7 % | -4.6 % | 23.99 |
| F4_xs_mom(lookback_days=14) | +23.1 % | [-39.2 %, +86.0 %] | 0.40 | -44.8 % | 146 | +32.0 % | -2.7 % | -4.0 % | 38.91 |
| F4_xs_mom(lookback_days=28) ← elegida | +37.6 % | [-33.5 %, +110.1 %] | 0.63 | -39.6 % | 104 | +44.4 % | -1.9 % | -3.9 % | 27.72 |
| F4_xs_mom(lookback_days=56) | +16.2 % | [-52.8 %, +85.9 %] | 0.27 | -65.3 % | 71 | +22.9 % | -1.3 % | -3.3 % | 18.92 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) ← elegida | +18.1 % | [-9.6 %, +46.9 %] | 0.78 | -20.6 % | 360 | +22.2 % | -1.5 % | -2.3 % | 21.0 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.8) | +26.1 % | [-18.6 %, +72.1 %] | 0.68 | -33.6 % | 360 | +32.4 % | -1.7 % | -3.8 % | 24.84 |

### Selección 2024-07-01 → 2025-07-01

| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |
|---|---|---|---|---|---|---|---|---|---|
| Referencia: comprar y mantener 1/N | +50.1 % | [-87.9 %, +188.4 %] | 0.74 | -50.5 % | 12 | +58.4 % | -0.1 % | -4.5 % | 1.0 |
| F1_ema_lenta(bar=1d) | -6.5 % | [-97.1 %, +92.2 %] | -0.14 | -47.3 % | 272 | +0.7 % | -3.2 % | -2.5 % | 44.54 |
| F2_tsmom(lookback_days=120) | -6.4 % | [-115.3 %, +103.4 %] | -0.11 | -55.9 % | 166 | +0.4 % | -1.9 % | -1.5 % | 26.59 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | -0.9 % | [-57.4 %, +55.3 %] | -0.03 | -28.0 % | 166 | +1.7 % | -1.6 % | -0.4 % | 21.6 |
| F4_xs_mom(lookback_days=28) → pasa a prueba | +61.5 % | [-79.6 %, +209.8 %] | 0.95 | -50.7 % | 57 | +72.6 % | -2.6 % | -3.6 % | 37.56 |

Pasan a prueba: F4_xs_mom(lookback_days=28)

### Prueba (examinada una vez) 2025-07-01 → 2026-11-28

| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |
|---|---|---|---|---|---|---|---|---|---|
| Referencia: comprar y mantener 1/N | -31.1 % | [-121.6 %, +57.4 %] | -0.56 | -67.4 % | 12 | -30.4 % | -0.1 % | -1.2 % | 0.0 |
| F1_ema_lenta(bar=1d) | +32.4 % | [-30.5 %, +99.1 %] | 0.77 | -30.5 % | 347 | +36.9 % | -2.8 % | -1.4 % | 39.87 |
| F1_ema_lenta(bar=1d) · costos x2 / desliz. x3 | +28.8 % | [-34.4 %, +95.7 %] | 0.69 | -31.4 % | 347 | +36.9 % | -6.4 % | -1.4 % | 39.87 |
| F1_ema_lenta(bar=1d) · ejecución +1 h | +32.5 % | [-30.1 %, +98.2 %] | 0.78 | -29.9 % | 347 | +37.0 % | -2.8 % | -1.4 % | 39.93 |
| F2_tsmom(lookback_days=120) | +1.4 % | [-73.8 %, +75.8 %] | 0.03 | -47.2 % | 139 | +2.9 % | -1.1 % | -0.7 % | 15.0 |
| F2_tsmom(lookback_days=120) · costos x2 / desliz. x3 | +0.0 % | [-75.1 %, +74.6 %] | 0.00 | -47.6 % | 139 | +2.9 % | -2.5 % | -0.7 % | 15.0 |
| F2_tsmom(lookback_days=120) · ejecución +1 h | +1.2 % | [-73.8 %, +76.0 %] | 0.03 | -47.9 % | 142 | +2.7 % | -1.1 % | -0.7 % | 15.36 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | +3.3 % | [-48.5 %, +55.2 %] | 0.11 | -36.8 % | 139 | +4.4 % | -1.1 % | -0.2 % | 14.83 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) · costos x2 / desliz. x3 | +2.0 % | [-49.7 %, +53.9 %] | 0.06 | -37.2 % | 139 | +4.4 % | -2.5 % | -0.2 % | 14.83 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) · ejecución +1 h | +3.3 % | [-48.5 %, +55.6 %] | 0.11 | -37.3 % | 142 | +4.4 % | -1.1 % | -0.2 % | 15.06 |
| F4_xs_mom(lookback_days=28) | -14.6 % | [-84.8 %, +56.8 %] | -0.32 | -58.1 % | 71 | -12.1 % | -2.4 % | -0.7 % | 32.84 |
| F4_xs_mom(lookback_days=28) · costos x2 / desliz. x3 | -17.6 % | [-87.8 %, +53.6 %] | -0.38 | -59.1 % | 71 | -12.1 % | -5.4 % | -0.7 % | 32.84 |
| F4_xs_mom(lookback_days=28) · ejecución +1 h | -15.8 % | [-85.8 %, +56.2 %] | -0.34 | -59.4 % | 71 | -13.3 % | -2.4 % | -0.7 % | 32.84 |

| Configuración | Elegible | 1 Expectativa | 2 Muestra | 3 Riesgo | 3b vs referencia | 4 Estrés | PSR | DSR | Aceptada 1–4 |
|---|---|---|---|---|---|---|---|---|---|
| F1_ema_lenta(bar=1d) | NO | NO | sí | NO | sí | sí | 0.8224 | 0.3849 | NO |
| F2_tsmom(lookback_days=120) | NO | NO | sí | NO | sí | sí | 0.5143 | 0.1208 | NO |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | NO | NO | sí | NO | sí | sí | 0.5511 | 0.1403 | NO |
| F4_xs_mom(lookback_days=28) | sí | NO | sí | NO | sí | NO | 0.3529 | 0.0564 | NO |

## OKX spot (solo largos)

### Entrenamiento 2022-01-01 → 2024-07-01 (11 configuraciones)

| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |
|---|---|---|---|---|---|---|---|---|---|
| Referencia: comprar y mantener 1/N | +20.9 % | [-50.6 %, +93.1 %] | 0.34 | -68.8 % | 12 | +22.3 % | -0.1 % | -0.0 % | 0.87 |
| F1_ema_lenta(bar=1h) | -45.0 % | [-70.8 %, -17.8 %] | -1.79 | -71.1 % | 7072 | +13.9 % | -58.5 % | -0.0 % | 487.64 |
| F1_ema_lenta(bar=4h) | -0.4 % | [-30.5 %, +33.7 %] | -0.02 | -31.8 % | 1654 | +13.8 % | -13.7 % | -0.0 % | 113.82 |
| F1_ema_lenta(bar=1d) ← elegida | +16.9 % | [-15.4 %, +50.7 %] | 0.68 | -31.5 % | 247 | +19.4 % | -2.0 % | -0.0 % | 16.92 |
| F2_tsmom(lookback_days=20) | +19.4 % | [-23.7 %, +62.6 %] | 0.56 | -41.0 % | 510 | +24.4 % | -4.2 % | -0.0 % | 35.14 |
| F2_tsmom(lookback_days=60) | +3.8 % | [-39.2 %, +46.7 %] | 0.11 | -51.2 % | 354 | +7.3 % | -2.9 % | -0.0 % | 24.5 |
| F2_tsmom(lookback_days=120) ← elegida | +27.8 % | [-9.3 %, +65.2 %] | 0.86 | -24.0 % | 167 | +29.8 % | -1.4 % | -0.0 % | 11.47 |
| F4_xs_mom(lookback_days=14) | +24.5 % | [-38.6 %, +87.7 %] | 0.42 | -46.5 % | 144 | +30.9 % | -4.6 % | -0.0 % | 38.38 |
| F4_xs_mom(lookback_days=28) ← elegida | +38.8 % | [-33.2 %, +111.5 %] | 0.65 | -42.9 % | 102 | +42.7 % | -3.3 % | -0.0 % | 27.19 |
| F4_xs_mom(lookback_days=56) | +21.5 % | [-48.0 %, +93.1 %] | 0.36 | -64.0 % | 70 | +25.5 % | -2.2 % | -0.0 % | 18.66 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) ← elegida | +21.1 % | [-1.3 %, +44.3 %] | 1.12 | -13.2 % | 167 | +22.6 % | -1.2 % | -0.0 % | 10.19 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.8) | +27.3 % | [-6.8 %, +61.9 %] | 0.94 | -21.9 % | 167 | +29.2 % | -1.4 % | -0.0 % | 11.83 |

### Selección 2024-07-01 → 2025-07-01

| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |
|---|---|---|---|---|---|---|---|---|---|
| Referencia: comprar y mantener 1/N | +54.5 % | [-84.4 %, +192.7 %] | 0.81 | -50.0 % | 12 | +58.4 % | -0.2 % | -0.0 % | 1.0 |
| F1_ema_lenta(bar=1d) → pasa a prueba | +29.1 % | [-40.8 %, +112.6 %] | 0.91 | -30.4 % | 123 | +32.6 % | -2.5 % | -0.0 % | 20.36 |
| F2_tsmom(lookback_days=120) | +24.9 % | [-68.9 %, +125.4 %] | 0.55 | -41.3 % | 84 | +29.3 % | -1.7 % | -0.0 % | 13.63 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | +18.6 % | [-26.2 %, +68.2 %] | 0.89 | -17.4 % | 84 | +20.4 % | -1.3 % | -0.0 % | 10.7 |
| F4_xs_mom(lookback_days=28) → pasa a prueba | +62.8 % | [-77.7 %, +211.8 %] | 0.97 | -50.6 % | 57 | +72.2 % | -4.5 % | -0.0 % | 37.56 |

Pasan a prueba: F4_xs_mom(lookback_days=28), F1_ema_lenta(bar=1d)

### Prueba (examinada una vez) 2025-07-01 → 2026-11-28

| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |
|---|---|---|---|---|---|---|---|---|---|
| Referencia: comprar y mantener 1/N | -29.9 % | [-120.7 %, +58.6 %] | -0.54 | -67.1 % | 12 | -30.2 % | -0.1 % | -0.0 % | 0.0 |
| F1_ema_lenta(bar=1d) | +1.2 % | [-34.2 %, +37.9 %] | 0.06 | -25.9 % | 145 | +3.5 % | -2.1 % | -0.0 % | 16.95 |
| F1_ema_lenta(bar=1d) · costos x2 / desliz. x3 | -1.2 % | [-36.6 %, +35.5 %] | -0.06 | -27.6 % | 145 | +3.5 % | -4.5 % | -0.0 % | 16.95 |
| F1_ema_lenta(bar=1d) · ejecución +1 h | +1.3 % | [-33.5 %, +37.3 %] | 0.06 | -25.0 % | 145 | +3.5 % | -2.1 % | -0.0 % | 16.95 |
| F2_tsmom(lookback_days=120) | -14.5 % | [-68.3 %, +36.6 %] | -0.44 | -48.3 % | 67 | -13.9 % | -0.9 % | -0.0 % | 7.62 |
| F2_tsmom(lookback_days=120) · costos x2 / desliz. x3 | -15.6 % | [-69.5 %, +35.3 %] | -0.48 | -48.9 % | 67 | -13.9 % | -2.0 % | -0.0 % | 7.62 |
| F2_tsmom(lookback_days=120) · ejecución +1 h | -14.5 % | [-68.4 %, +36.7 %] | -0.44 | -48.4 % | 70 | -13.9 % | -1.0 % | -0.0 % | 7.8 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | -8.6 % | [-44.6 %, +25.4 %] | -0.42 | -33.7 % | 67 | -8.0 % | -0.8 % | -0.0 % | 6.8 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) · costos x2 / desliz. x3 | -9.6 % | [-45.6 %, +24.3 %] | -0.47 | -34.4 % | 67 | -8.0 % | -1.8 % | -0.0 % | 6.8 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) · ejecución +1 h | -8.5 % | [-44.3 %, +25.4 %] | -0.42 | -33.9 % | 70 | -7.9 % | -0.9 % | -0.0 % | 6.92 |
| F4_xs_mom(lookback_days=28) | -14.6 % | [-85.4 %, +57.0 %] | -0.32 | -59.0 % | 70 | -11.1 % | -4.0 % | -0.0 % | 32.37 |
| F4_xs_mom(lookback_days=28) · costos x2 / desliz. x3 | -19.2 % | [-89.8 %, +52.2 %] | -0.42 | -60.5 % | 70 | -11.1 % | -8.6 % | -0.0 % | 32.37 |
| F4_xs_mom(lookback_days=28) · ejecución +1 h | -15.7 % | [-86.6 %, +56.4 %] | -0.34 | -60.3 % | 70 | -12.1 % | -4.0 % | -0.0 % | 32.37 |

| Configuración | Elegible | 1 Expectativa | 2 Muestra | 3 Riesgo | 3b vs referencia | 4 Estrés | PSR | DSR | Aceptada 1–4 |
|---|---|---|---|---|---|---|---|---|---|
| F1_ema_lenta(bar=1d) | sí | NO | sí | sí | sí | NO | 0.5274 | 0.0736 | NO |
| F2_tsmom(lookback_days=120) | NO | NO | sí | NO | sí | NO | 0.2958 | 0.0185 | NO |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | NO | NO | sí | NO | sí | NO | 0.3036 | 0.0193 | NO |
| F4_xs_mom(lookback_days=28) | sí | NO | sí | NO | sí | NO | 0.3531 | 0.0289 | NO |

## OKX swap (largos/cortos)

### Entrenamiento 2022-01-01 → 2024-07-01 (11 configuraciones)

| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |
|---|---|---|---|---|---|---|---|---|---|
| Referencia: comprar y mantener 1/N | +17.9 % | [-53.8 %, +89.4 %] | 0.29 | -67.3 % | 12 | +22.9 % | -0.1 % | -3.6 % | 0.87 |
| F1_ema_lenta(bar=1h) | -58.4 % | [-98.3 %, -16.9 %] | -1.40 | -81.6 % | 14277 | +15.3 % | -68.9 % | -3.1 % | 984.87 |
| F1_ema_lenta(bar=4h) | +1.1 % | [-42.9 %, +48.9 %] | 0.03 | -41.0 % | 3466 | +24.0 % | -16.7 % | -4.0 % | 239.2 |
| F1_ema_lenta(bar=1d) ← elegida | +10.6 % | [-33.2 %, +59.9 %] | 0.26 | -58.6 % | 549 | +19.0 % | -2.6 % | -4.2 % | 37.86 |
| F2_tsmom(lookback_days=20) | +14.5 % | [-39.3 %, +73.2 %] | 0.31 | -59.6 % | 1031 | +26.5 % | -5.0 % | -4.3 % | 71.05 |
| F2_tsmom(lookback_days=60) | -16.7 % | [-69.7 %, +36.0 %] | -0.34 | -72.4 % | 707 | -8.0 % | -3.4 % | -4.3 % | 48.94 |
| F2_tsmom(lookback_days=120) ← elegida | +25.1 % | [-25.6 %, +76.7 %] | 0.56 | -43.8 % | 347 | +32.9 % | -1.7 % | -4.7 % | 23.82 |
| F4_xs_mom(lookback_days=14) | +22.8 % | [-40.0 %, +85.4 %] | 0.40 | -45.6 % | 143 | +31.4 % | -2.7 % | -4.1 % | 38.11 |
| F4_xs_mom(lookback_days=28) ← elegida | +36.5 % | [-34.4 %, +109.0 %] | 0.61 | -42.1 % | 101 | +43.2 % | -1.9 % | -4.2 % | 26.92 |
| F4_xs_mom(lookback_days=56) | +18.6 % | [-50.1 %, +89.1 %] | 0.31 | -63.7 % | 69 | +25.4 % | -1.3 % | -3.8 % | 18.39 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) ← elegida | +16.7 % | [-10.7 %, +44.8 %] | 0.72 | -22.5 % | 347 | +20.8 % | -1.5 % | -2.4 % | 20.84 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.8) | +24.6 % | [-19.6 %, +70.3 %] | 0.64 | -35.5 % | 347 | +31.0 % | -1.7 % | -3.9 % | 24.7 |

### Selección 2024-07-01 → 2025-07-01

| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |
|---|---|---|---|---|---|---|---|---|---|
| Referencia: comprar y mantener 1/N | +50.0 % | [-87.7 %, +188.1 %] | 0.74 | -50.5 % | 12 | +58.3 % | -0.1 % | -4.5 % | 1.0 |
| F1_ema_lenta(bar=1d) | -6.6 % | [-97.0 %, +92.0 %] | -0.14 | -47.3 % | 272 | +0.7 % | -3.2 % | -2.5 % | 44.54 |
| F2_tsmom(lookback_days=120) | -6.9 % | [-115.6 %, +103.0 %] | -0.12 | -56.0 % | 170 | -0.1 % | -2.0 % | -1.5 % | 27.26 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | -1.2 % | [-58.1 %, +54.9 %] | -0.04 | -28.2 % | 170 | +1.4 % | -1.6 % | -0.4 % | 22.06 |
| F4_xs_mom(lookback_days=28) → pasa a prueba | +61.6 % | [-79.6 %, +209.8 %] | 0.96 | -50.5 % | 57 | +72.8 % | -2.6 % | -3.6 % | 37.56 |

Pasan a prueba: F4_xs_mom(lookback_days=28)

### Prueba (examinada una vez) 2025-07-01 → 2026-11-28

| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |
|---|---|---|---|---|---|---|---|---|---|
| Referencia: comprar y mantener 1/N | -31.1 % | [-121.6 %, +57.4 %] | -0.56 | -67.4 % | 12 | -30.1 % | -0.1 % | -1.2 % | 0.0 |
| F1_ema_lenta(bar=1d) | +32.8 % | [-30.4 %, +99.6 %] | 0.78 | -30.6 % | 347 | +37.3 % | -2.8 % | -1.3 % | 39.87 |
| F1_ema_lenta(bar=1d) · costos x2 / desliz. x3 | +29.2 % | [-34.2 %, +96.1 %] | 0.70 | -31.6 % | 347 | +37.3 % | -6.4 % | -1.3 % | 39.87 |
| F1_ema_lenta(bar=1d) · ejecución +1 h | +32.9 % | [-29.6 %, +98.8 %] | 0.79 | -30.0 % | 347 | +37.4 % | -2.8 % | -1.3 % | 39.93 |
| F2_tsmom(lookback_days=120) | +1.4 % | [-73.4 %, +75.9 %] | 0.03 | -47.1 % | 139 | +2.9 % | -1.1 % | -0.7 % | 15.0 |
| F2_tsmom(lookback_days=120) · costos x2 / desliz. x3 | -0.0 % | [-75.1 %, +74.6 %] | -0.00 | -47.6 % | 139 | +2.9 % | -2.5 % | -0.7 % | 15.0 |
| F2_tsmom(lookback_days=120) · ejecución +1 h | +1.2 % | [-73.8 %, +75.9 %] | 0.03 | -47.9 % | 142 | +2.8 % | -1.1 % | -0.7 % | 15.36 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | +3.4 % | [-48.4 %, +55.1 %] | 0.11 | -36.6 % | 139 | +4.5 % | -1.1 % | -0.2 % | 14.84 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) · costos x2 / desliz. x3 | +2.0 % | [-49.9 %, +53.9 %] | 0.06 | -37.1 % | 139 | +4.5 % | -2.5 % | -0.2 % | 14.84 |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) · ejecución +1 h | +3.3 % | [-48.6 %, +55.5 %] | 0.11 | -37.3 % | 142 | +4.5 % | -1.1 % | -0.2 % | 15.08 |
| F4_xs_mom(lookback_days=28) | -13.9 % | [-84.6 %, +57.8 %] | -0.30 | -58.1 % | 70 | -11.2 % | -2.3 % | -0.7 % | 32.37 |
| F4_xs_mom(lookback_days=28) · costos x2 / desliz. x3 | -16.9 % | [-87.4 %, +54.7 %] | -0.37 | -59.1 % | 70 | -11.2 % | -5.3 % | -0.7 % | 32.37 |
| F4_xs_mom(lookback_days=28) · ejecución +1 h | -15.0 % | [-85.7 %, +56.7 %] | -0.33 | -59.5 % | 70 | -12.3 % | -2.3 % | -0.7 % | 32.37 |

| Configuración | Elegible | 1 Expectativa | 2 Muestra | 3 Riesgo | 3b vs referencia | 4 Estrés | PSR | DSR | Aceptada 1–4 |
|---|---|---|---|---|---|---|---|---|---|
| F1_ema_lenta(bar=1d) | NO | NO | sí | NO | sí | sí | 0.8256 | 0.403 | NO |
| F2_tsmom(lookback_days=120) | NO | NO | sí | NO | sí | NO | 0.5137 | 0.1275 | NO |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | NO | NO | sí | NO | sí | sí | 0.5513 | 0.1483 | NO |
| F4_xs_mom(lookback_days=28) | sí | NO | sí | NO | sí | NO | 0.36 | 0.0628 | NO |

## Carry MEXC (spot + perpetuo)

### Entrenamiento 2022-01-01 → 2024-07-01 (2 configuraciones)

| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |
|---|---|---|---|---|---|---|---|---|---|
| F5_carry(threshold_annual=0.1) ← elegida | +2.7 % | [+1.9 %, +3.5 %] | 8.37 | -0.1 % | 65 | +0.1 % | -0.3 % | +2.9 % | 2.25 |
| F5_carry(threshold_annual=0.2) | +1.9 % | [+1.2 %, +2.7 %] | 6.76 | -0.0 % | 16 | +0.0 % | -0.1 % | +1.9 % | 0.54 |

### Selección 2024-07-01 → 2025-07-01

| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |
|---|---|---|---|---|---|---|---|---|---|
| F5_carry(threshold_annual=0.1) → pasa a prueba | +1.8 % | [+1.1 %, +2.8 %] | 7.45 | -0.1 % | 27 | +0.0 % | -0.3 % | +2.1 % | 1.83 |

Pasan a prueba: F5_carry(threshold_annual=0.1)

### Prueba (examinada una vez) 2025-07-01 → 2026-11-28

| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |
|---|---|---|---|---|---|---|---|---|---|
| F5_carry(threshold_annual=0.1) | +0.5 % | [+0.3 %, +0.8 %] | 4.68 | -0.1 % | 20 | +0.1 % | -0.1 % | +0.6 % | 1.06 |
| F5_carry(threshold_annual=0.1) · costos x2 / desliz. x3 | +0.3 % | [+0.1 %, +0.6 %] | 2.47 | -0.2 % | 20 | +0.1 % | -0.4 % | +0.6 % | 1.06 |
| F5_carry(threshold_annual=0.1) · ejecución +1 h | +0.5 % | [+0.3 %, +0.8 %] | 4.88 | -0.1 % | 20 | +0.1 % | -0.1 % | +0.6 % | 1.06 |

| Configuración | Elegible | 1 Expectativa | 2 Muestra | 3 Riesgo | 3b vs referencia | 4 Estrés | PSR | DSR | Aceptada 1–4 |
|---|---|---|---|---|---|---|---|---|---|
| F5_carry(threshold_annual=0.1) | sí | sí | NO | sí | sí | sí | 1.0 | 1.0 | NO |

## Carry OKX (spot + swap)

### Entrenamiento 2022-01-01 → 2024-07-01 (2 configuraciones)

| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |
|---|---|---|---|---|---|---|---|---|---|
| F5_carry(threshold_annual=0.1) ← elegida | +2.5 % | [+1.7 %, +3.4 %] | 8.01 | -0.1 % | 65 | +0.0 % | -0.4 % | +2.9 % | 2.25 |
| F5_carry(threshold_annual=0.2) | +1.8 % | [+1.1 %, +2.6 %] | 6.68 | -0.1 % | 16 | -0.0 % | -0.1 % | +1.9 % | 0.54 |

### Selección 2024-07-01 → 2025-07-01

| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |
|---|---|---|---|---|---|---|---|---|---|
| F5_carry(threshold_annual=0.1) → pasa a prueba | +1.7 % | [+0.9 %, +2.6 %] | 7.39 | -0.1 % | 27 | +0.0 % | -0.4 % | +2.1 % | 1.83 |

Pasan a prueba: F5_carry(threshold_annual=0.1)

### Prueba (examinada una vez) 2025-07-01 → 2026-11-28

| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |
|---|---|---|---|---|---|---|---|---|---|
| F5_carry(threshold_annual=0.1) | +0.4 % | [+0.2 %, +0.6 %] | 3.47 | -0.1 % | 20 | +0.0 % | -0.2 % | +0.6 % | 1.06 |
| F5_carry(threshold_annual=0.1) · costos x2 / desliz. x3 | +0.1 % | [-0.2 %, +0.4 %] | 0.92 | -0.3 % | 20 | +0.0 % | -0.5 % | +0.6 % | 1.06 |
| F5_carry(threshold_annual=0.1) · ejecución +1 h | +0.4 % | [+0.2 %, +0.6 %] | 3.57 | -0.1 % | 20 | +0.0 % | -0.2 % | +0.6 % | 1.06 |

| Configuración | Elegible | 1 Expectativa | 2 Muestra | 3 Riesgo | 3b vs referencia | 4 Estrés | PSR | DSR | Aceptada 1–4 |
|---|---|---|---|---|---|---|---|---|---|
| F5_carry(threshold_annual=0.1) | sí | sí | NO | sí | sí | sí | 0.9996 | 0.9979 | NO |

## Desglose descriptivo a posteriori (no se usa para elegir)

### MEXC spot (solo largos): rendimiento neto por año (sin financiación)

| Configuración | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|
| F1_ema_lenta(bar=1d) | -19.6 % | +51.8 % | +78.9 % | -14.9 % | -0.6 % |
| F2_tsmom(lookback_days=120) | -9.1 % | +70.0 % | +73.9 % | -22.7 % | -24.0 % |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | -4.6 % | +41.9 % | +57.0 % | -3.8 % | -17.6 % |
| F4_xs_mom(lookback_days=28) | -31.1 % | +211.6 % | +77.9 % | -20.4 % | -35.9 % |
| buy_and_hold | -63.1 % | +144.5 % | +97.5 % | -30.6 % | -39.1 % |

### MEXC spot (solo largos): media anualizada por régimen de BTC (cierre frente a su media de 200 días)

| Configuración | Segmento | Alcista | Bajista |
|---|---|---|---|
| F1_ema_lenta(bar=1d) | train | +47.6 % (475 d) | -14.8 % (436 d) |
| F1_ema_lenta(bar=1d) | selection | +44.6 % (257 d) | -4.1 % (108 d) |
| F1_ema_lenta(bar=1d) | test | +13.1 % (207 d) | -5.3 % (308 d) |
| F2_tsmom(lookback_days=120) | train | +54.5 % (475 d) | -0.0 % (436 d) |
| F2_tsmom(lookback_days=120) | selection | +34.8 % (257 d) | +4.1 % (108 d) |
| F2_tsmom(lookback_days=120) | test | -23.5 % (207 d) | -7.8 % (308 d) |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | train | +40.2 % (475 d) | +1.5 % (436 d) |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | selection | +24.2 % (257 d) | +7.4 % (108 d) |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | test | -10.0 % (207 d) | -7.1 % (308 d) |
| F4_xs_mom(lookback_days=28) | train | +73.2 % (475 d) | +4.5 % (436 d) |
| F4_xs_mom(lookback_days=28) | selection | +48.6 % (257 d) | +104.0 % (108 d) |
| F4_xs_mom(lookback_days=28) | test | +47.4 % (207 d) | -53.4 % (308 d) |
| buy_and_hold | train | +72.2 % (475 d) | -34.8 % (436 d) |
| buy_and_hold | selection | +17.1 % (257 d) | +145.0 % (108 d) |
| buy_and_hold | test | +22.3 % (207 d) | -64.9 % (308 d) |

Contribución por activo en prueba, F1 diaria (mexc_spot), neta de comisiones: DOT -2.6 %, DOGE -2.0 %, ADA -1.7 %, LTC -1.1 %, XRP -0.8 %, BTC -0.1 %, TRX +0.4 %, SOL +0.8 %, AVAX +2.4 %, BNB +2.4 %, ETH +2.4 %, LINK +3.1 %

### MEXC futuros (largos/cortos): rendimiento neto por año (sin financiación)

| Configuración | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|
| F1_ema_lenta(bar=1d) | -7.0 % | +13.4 % | +41.6 % | -29.8 % | +33.2 % |
| F2_tsmom(lookback_days=120) | +31.9 % | +13.2 % | +37.1 % | -25.1 % | -20.6 % |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | +20.6 % | +9.7 % | +31.8 % | -4.2 % | -12.0 % |
| F4_xs_mom(lookback_days=28) | -27.8 % | +210.8 % | +77.6 % | -20.1 % | -36.6 % |
| buy_and_hold | -61.1 % | +141.3 % | +97.3 % | -30.7 % | -39.1 % |

### MEXC futuros (largos/cortos): media anualizada por régimen de BTC (cierre frente a su media de 200 días)

| Configuración | Segmento | Alcista | Bajista |
|---|---|---|---|
| F1_ema_lenta(bar=1d) | train | +28.7 % (475 d) | -2.5 % (436 d) |
| F1_ema_lenta(bar=1d) | selection | +46.5 % (257 d) | -123.7 % (108 d) |
| F1_ema_lenta(bar=1d) | test | +37.3 % (207 d) | +31.4 % (308 d) |
| F2_tsmom(lookback_days=120) | train | +38.5 % (475 d) | +23.2 % (436 d) |
| F2_tsmom(lookback_days=120) | selection | +53.2 % (257 d) | -142.9 % (108 d) |
| F2_tsmom(lookback_days=120) | test | -68.6 % (207 d) | +49.8 % (308 d) |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | train | +30.0 % (475 d) | +10.2 % (436 d) |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | selection | +33.0 % (257 d) | -79.8 % (108 d) |
| F3_tsmom_vol(lookback_days=120,target_vol_annual=0.4) | test | -40.6 % (207 d) | +33.2 % (308 d) |
| F4_xs_mom(lookback_days=28) | train | +73.1 % (475 d) | +7.3 % (436 d) |
| F4_xs_mom(lookback_days=28) | selection | +49.2 % (257 d) | +104.2 % (108 d) |
| F4_xs_mom(lookback_days=28) | test | +47.1 % (207 d) | -54.8 % (308 d) |
| buy_and_hold | train | +71.7 % (475 d) | -31.2 % (436 d) |
| buy_and_hold | selection | +17.0 % (257 d) | +145.3 % (108 d) |
| buy_and_hold | test | +22.1 % (207 d) | -64.8 % (308 d) |

Contribución por activo en prueba, F1 diaria (mexc_futures), neta de comisiones: LTC -1.5 %, TRX +1.5 %, XRP +1.8 %, DOT +1.9 %, BTC +2.7 %, DOGE +3.6 %, ADA +3.9 %, BNB +5.8 %, LINK +6.0 %, SOL +6.8 %, AVAX +7.1 %, ETH +8.5 %

## H9 · prueba histórica independiente 2018–2021 (parámetros congelados, examinada una vez)

Primera vela disponible por activo: BTC 2018-01-11, ETH 2018-01-11, SOL 2020-10-01, XRP 2020-01-01, DOGE 2019-07-18, ADA 2020-01-01, LTC 2020-01-02, LINK 2020-01-01, AVAX 2020-09-23, DOT 2020-08-23, TRX 2020-01-01 (BNB sin datos en OKX).

| Configuración | Rend. anual neto | IC 95 % (bloques semanales) | Sharpe | Drawdown máx. | Operaciones | Bruto anual | Costos anual | Financiación anual | Rotación anual |
|---|---|---|---|---|---|---|---|---|---|
| mexc_spot · F1 diaria | +73.6 % | [+24.6 %, +126.1 %] | 1.61 | -39.6 % | 266 | +74.9 % | -1.3 % | -0.0 % | 18.96 |
| mexc_spot · comprar y mantener | +108.3 % | [+22.9 %, +192.7 %] | 1.24 | -81.4 % | 11 | +108.3 % | -0.1 % | -0.0 % | 0.92 |
| mexc_futures · F1 diaria | +71.8 % | [+12.2 %, +135.8 %] | 1.15 | -45.2 % | 406 | +87.2 % | -2.3 % | -13.2 % | 32.22 |
| mexc_futures · comprar y mantener | +89.8 % | [+6.0 %, +172.8 %] | 1.03 | -82.6 % | 11 | +108.3 % | -0.1 % | -18.5 % | 0.92 |
| okx_spot · F1 diaria | +72.6 % | [+23.6 %, +125.3 %] | 1.59 | -39.9 % | 266 | +74.9 % | -2.3 % | -0.0 % | 18.96 |
| okx_spot · comprar y mantener | +108.2 % | [+22.8 %, +192.7 %] | 1.24 | -81.4 % | 11 | +108.3 % | -0.1 % | -0.0 % | 0.92 |

| Mercado | Neto > 0 | Drawdown < referencia | H9 cumplida | Por año (estrategia) | Por año (referencia) |
|---|---|---|---|---|---|
| mexc_spot | sí | sí | sí | 2018: -15.8 %, 2019: +46.3 %, 2020: +108.9 %, 2021: +383.8 % | 2018: -72.5 %, 2019: +44.2 %, 2020: +248.1 %, 2021: +1074.5 % |
| mexc_futures | sí | sí | sí | 2018: +34.9 %, 2019: +42.9 %, 2020: +36.7 %, 2021: +206.5 % | 2018: -74.9 %, 2019: +29.8 %, 2020: +192.0 %, 2021: +716.9 % |
| okx_spot | sí | sí | sí | 2018: -16.0 %, 2019: +44.9 %, 2020: +106.3 %, 2021: +377.7 % | 2018: -72.5 %, 2019: +44.1 %, 2020: +247.7 %, 2021: +1074.5 % |

