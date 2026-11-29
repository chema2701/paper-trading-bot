# Entrega · matriz de evidencia según la rúbrica oficial y demostración de 10 minutos (29/11/2026)

**Versión entregada:**
- `RELEASE paper-20261129-viability-v1`, rama `candidate/integrated-paper-v1`. Son commits locales; el remoto no se ha
  actualizado.
- Todo funciona en simulación MEXC y OKX DEMO. **No existe ninguna ruta de dinero real.**
- No se declara rentabilidad demostrada.

**Rúbrica:** «Rúbrica · Proyecto de App de Trading con IA» (26/11/2026).
- 5 criterios con pesos 20/25/20/15/20.
- Cada indicador se califica en 4 niveles, con factor 1,00 / 0,75 / 0,50 / 0,25.
- Puntaje de un criterio = peso × promedio de factores. Se aprueba desde 70 puntos.

**Regla de corte:** un proyecto que opere sin control de riesgo o que pueda enviar órdenes reales queda en nivel 1 en
los criterios 2 y 5. Aquí no aplica:
- hay riesgo determinista con veto;
- los modos reales se rechazan (`tests/test_deliverable.py`);
- el cliente OKX solo acepta hosts DEMO (`tests/test_okx_demo.py`).

## Cómo leer la matriz

| Estado | Nivel que se reclama | Significado |
|---|---|---|
| **Cumplido** | 4 | Implementado, probado y con evidencia |
| **Parcial** | 3 o 2 | Falta lo que dice la columna «Falta» |
| **Pendiente** | 1 | No existe en el proyecto |

- El «nivel» es una autoevaluación conservadora para orientar la presentación; la calificación la pone el docente.
- Toda la evidencia citada existe en el repositorio o en `test-output/`. No se reclama nada sin evidencia.
- Las rutas de archivo son relativas a la raíz de la candidata.
- Batería completa: `tests/run_ci.py`, 671 pruebas Python y 3 pruebas DOM en Node (ejecución final-3), más revisión de
  tipos con mypy sin errores.
- e2e: servidor real aislado, `tests/e2e_isolated_instance.py`, 24/24.

## 1 · App: FrontEnd y BackEnd (peso 20)

| Indicador | Estado (nivel) | Evidencia | Falta |
|---|---|---|---|
| Arquitectura | **Cumplido (4)** | Capas separadas: dashboard estático (`integrated/static/`), servidor (`integrated/server.py`), broker simulado (`mexc/venue.py`) y cliente OKX DEMO (`okx/`). El navegador solo habla con el servidor local. Diagramas de arquitectura (flujos REST y WebSocket etiquetados) y de flujo de decisión en `README.md`; renderizados con Mermaid 10.9.1 y 11.4.1 sin errores (`test-output/mermaid-20261129/`) | — |
| FrontEnd | **Cumplido (4)** | Datos en vivo y velas cerradas con EMA 20/50 de la política, más subpaneles RSI, ADX y ATR («Análisis del bot»). Estados «Cargando…», «Sin conexión · revisa servidor» y «Datos antiguos». Diseño adaptable con capturas a 375 px (`test-output/viabilidad-20261129/capturas/`). Pruebas DOM: `tests/test_integrated_ui.js`, `tests/test_bot_analysis.js` | — |
| BackEnd / API | **Cumplido (4)** | Tabla de rutas `docs/integrated/API.md`, verificada contra el código por `tests/test_deliverable.py`. Sesión, origen y CSRF. Validación de órdenes en `Engine.submit` (id idempotente, bloqueos de riesgo, reglas del par, presupuesto). Errores JSON con códigos. Reintentos en los clientes externos (`mexc/public.py`, `okx/ws.py`) | — |
| Tiempo real | Parcial (3) | OKX DEMO: WebSocket público y privado con *ping/pong*, reconexión con espera creciente y cotizaciones REST de respaldo (`okx/ws.py`, `okx/service.py`). La interfaz muestra la fuente de cada cotización (WS o REST) | MEXC y el navegador usan sondeo (1 min y 10 s). No hay prueba automática de la reconexión |
| Seguridad | **Cumplido (4)** | No hay claves en Git ni en el navegador. La clave DEMO se escribe una vez en el formulario local, se guarda cifrada con DPAPI y nunca vuelve en una respuesta (`test_credentials_never_leave_the_process`). Solo endpoint DEMO, con el real rechazado por prueba (`tests/test_okx_demo.py`, `tests/test_deliverable.py`) | No usa variables de entorno: la clave cifrada con DPAPI cumple esa función. Conviene explicarlo |
| Persistencia y trazabilidad | Parcial (3) | Libros SQLite (WAL, `synchronous=FULL`). Diario de intenciones antes de efectos (`integrated/audit.py`). Diarios *append-only* de velas, decisiones y pronósticos con fsync; decisiones de viabilidad con hash de entradas y repetición determinista | No hay hash encadenado entre registros ni botón de exportación |
| Calidad y entrega | Parcial (3) | `README.md` (instalación, pruebas, reproducción, versiones). Arranque con `Abrir-Paper.cmd`. Modo simulado MEXC sin claves. Configuraciones de ejemplo validadas por prueba. CI en `.github/workflows/pruebas.yml`, con **revisión de tipos** (`mypy.ini`, mypy 1.13.0: sin errores en 74 archivos, comprobado localmente) antes de la batería | El CI no se ha ejecutado en GitHub. Falta `.env.example`: hay `config/*.example.json` porque las claves no van en variables de entorno |

## 2 · Consideraciones financieras (peso 25)

| Indicador | Estado (nivel) | Evidencia | Falta |
|---|---|---|---|
| Velas y datos | **Cumplido (4)** | OHLCV de 1 min agregado a 5/15/60 min (`mexc/chart.py`). Solo se guardan y usan velas cerradas (`tests/test_mexc.py::test_closed_bars_stored_once…`, `tests/test_alert_selection.py::test_chart_uses_only_real_closed_bars`). Todo en UTC. Un hueco reinicia el calentamiento y no se interpola (`tests/test_indicators_v1.py::test_gap_restarts_warmup`) | — |
| Análisis técnico | **Cumplido (4)** | EMA de la política. ATR, ADX y RSI con suavizado de Wilder, probados a mano y contra una formulación independiente en pandas; además, el cálculo en Python y el del navegador coinciden (`tests/test_indicators_v1.py`). El porqué está en el protocolo preregistrado `backtests/indicadores_v1/protocol.json`, evaluado una vez | MACD y VWAP no se usan; la rúbrica los da como ejemplo, no como requisito |
| Métricas de desempeño | Parcial (3) | Retorno anual, drawdown máximo, Sharpe, PSR/DSR, número de operaciones, bruto y neto por operación (expectativa), IC bootstrap por bloques semanales, y **acierto neto y bruto con intervalo de Wilson al 95 %** (`docs/integrated/viabilidad/RESULTADOS.md`, `backtests/viabilidad_v1/stats.py`, `tests/test_viabilidad_stats.py`). Ejemplo: referencia MEXC futuros, acierto neto 18,5 %, IC [18,0 %; 19,0 %] en 24 883 operaciones. Profit factor en `backtests/indicadores_v1/` | RR neto y profit factor en las tablas de viabilidad. El Wilson supone operaciones independientes y no lo son: es optimista |
| Costos | **Cumplido (4)** | Comisión taker por mercado (0,05 % MEXC, 0,10 %/0,05 % OKX), deslizamiento de 2 pb, spread y financiación en cada cálculo. Estrés con comisiones ×2, deslizamiento ×3 y retraso de 1 h. Diagnóstico: −0,6 pb brutos frente a 14 pb de costo por operación (`viabilidad/INFORME.md` §3). **Acierto de equilibrio publicado:** 35,7 % para el perfil 4 %/2 % con 0,14 % de costo, y hasta 64 % con objetivo y stop de 0,5 % (`RESULTADOS.md`) | Maker no se modela: las órdenes son ejecutables al toque. Casi ninguna operación llega al stop o al objetivo, así que la viabilidad la decide el neto por operación |
| Stop Loss y Take Profit | Parcial (3) | Stop y objetivo se calculan **antes** de entrar, redondeados al tick hacia la entrada (`mexc/policy.py::levels`). El objetivo mínimo supera el costo de ida y vuelta (`mexc/risk.py`, `MIN_TAKE_PCT`). Un stop de 2×ATR se evaluó y no pasó la selección (`indicadores_v1`) | Son porcentajes fijos. No se demuestra RR neto ≥ 1 ni el acierto requerido |
| Tamaño de posición (Kelly) | Parcial (2) | Nominal fijo ≤ 10 USDT con comisión incluida, 10 posiciones globales y una por símbolo (`mexc/risk.py`, e2e pasos 7–8) | Kelly fraccional no está implementado. Sin ventaja demostrada, Kelly sobre la cota inferior del acierto daría tamaño 0, lo que coincide con la recomendación de no operar. El tamaño no depende del stop |
| Gestión de riesgo | Parcial (3) | Límite de pérdida diaria (bloquea inicio y entradas), máximo de posiciones, presupuesto por entrada, bloqueo por datos viejos u órdenes inciertas (`Engine.blockers`). «Pausar entradas» funciona como interruptor manual; nada se reanuda solo tras reiniciar, y hay que rearmarlo a mano. e2e pasos 7, 8, 12 y 19 | Faltan límite por racha de pérdidas y drawdown diario separado de la pérdida realizada |

## 3 · Aprendizaje (ML / DL) y predicciones (peso 20)

| Indicador | Estado (nivel) | Evidencia | Falta |
|---|---|---|---|
| Problema y objetivo | **Cumplido (4)** | Objetivos ligados a la operación: `net_positive` (retorno ejecutable después de costos) en `research/`; `long_net` y `short_net` con horizonte de 15 min y costo de 0,12 % en `mexc/neural.py` | — |
| Datos y features | **Cumplido (4)** | Variables solo con datos pasados y escalador ajustado dentro de cada pliegue. Contrato de variables con hash (`research/experiments/v1-iex-20261108/feature_contract.json`). Fuente, periodo y recibo de datos en `research/README.md` y `research/reports/data-receipt.json` | — |
| Validación | **Cumplido (4)** | Ventanas expansivas en el tiempo. Purga por instante de observación del objetivo (`research/`) y embargo de H+1 min (`mexc/trainer.py`). Prueba final sellada, examinada una vez (`test_access.json`, `examined.json`). Nunca hay mezcla aleatoria | El embargo se mide en minutos, acorde al horizonte de 5–15 min, no en días |
| Comparación con línea base | Parcial (3) | Referencias: prevalencia del entrenamiento, logística, no operar y SPY comprar y mantener (`research/RESULTADOS.md`); reglas EMA `mexc-rules-v1` con el mismo costo (`docs/integrated/mexc.md`). Brier neto del MLP frente a la prevalencia: −0,0053, IC 95 % [−0,0062; −0,0046] | **No supera** a las referencias en dinero: la política quedó en «no operar» y el MLP cripto no supera a la logística en la prueba sellada. Falta la referencia de operar al azar |
| Modelos (ML y DL) | Parcial (3) | Logística (ML) frente a MLP 16/8 (red neuronal), elegido por log-loss en validación. En cripto, la logística resultó mejor y se documenta | No se probó un modelo secuencial profundo (LSTM, TCN o transformer) |
| Calibración y probabilidad | Parcial (3) | Calibración Platt en una partición propia. Brier, log-loss, ECE y bins de fiabilidad antes y después (`evaluation/report.json`). Umbral elegido en validación con regla escrita (`mexc/candidate.py`) | No hay gráfica «predicho frente a real» publicada en el informe ni en el dashboard |
| Del modelo al PnL | Parcial (3) | Simulación con costos, USD 10 por entrada y 10 plazas (`research/`). Ciclo de reentrenamiento con prueba sellada nueva y criterios numéricos de publicación (`mexc/learning.py`, `mexc/trainer.py`). Tres candidatos rechazados con motivo (`runtime/mexc/learning/registry.json`) | Con 0 operaciones en la prueba no hay métricas de criterio 2 para el modelo |

## 4 · IA como cerebro de operaciones (peso 15)

El proyecto **no usa LLM ni agentes**. La «IA» es un modelo neuronal calibrado que pronostica en sombra; las reglas y
el riesgo son deterministas. Los indicadores que exigen agentes o prompts quedan pendientes; los demás se evalúan sobre
el modelo.

| Indicador | Estado (nivel) | Evidencia | Falta |
|---|---|---|---|
| Arquitectura de agentes | **Pendiente (1)** | — | No hay agentes por rol ni coordinador |
| Salida estructurada | Parcial (3) | Pronósticos en JSON por línea: probabilidades calibradas y brutas 0–1, versión del modelo, hash del contrato y de las velas de entrada, y caducidad. Son deterministas, sin muestreo (`mexc/forecast.py`). Las decisiones de reglas llevan su lista de motivos | No hay esquema de salida validado formalmente ni campo de confianza separado |
| Jerarquía y vetos | **Cumplido (4)** | El modelo «NEVER decides orders» (`mexc/neural.py`) y no puede cambiar tamaños ni límites. El riesgo determinista veta toda orden (`Engine.blockers`, `_prepare`). Una política neuronal solo se usa si el propietario la selecciona tras la prueba sellada (`docs/integrated/mexc.md`) | — |
| Robustez | **Cumplido (4)** | Modelo local. Si falla el hash o el contrato, el mercado no opera y no hay recurso silencioso (`mexc/forecast.py`). Un pronóstico vencido produce abstención. El entrenamiento corre en un proceso aparte con tiempo máximo. La política determinista `mexc-rules-v1` es la de respaldo | — |
| Trazabilidad (Reflejo) | Parcial (3) | Cada decisión muestra la regla, los valores y los motivos («Análisis del bot»). El explorador neuronal muestra entradas, activaciones y probabilidad calibrada (`docs/integrated/cerebro-digital.md`) | No hay evidencia por agente, acuerdos ni conflictos |
| Aprendizaje de pesos | Parcial (2) | Registro de versiones del modelo auditado contra el resultado neto de operaciones simuladas, con regla escrita (media neta > 0, t ≥ 1, ≥ 30 operaciones) | No hay pesos de agentes que ajustar |
| Seguridad del prompt | **Pendiente (1)** | No hay prompts. Los datos externos se tratan como datos (JSON numérico validado) | No aplica mientras no exista un LLM |

## 5 · Trading: Entry, Long y Short (peso 20)

| Indicador | Estado (nivel) | Evidencia | Falta |
|---|---|---|---|
| Tesis de la estrategia | **Cumplido (4)** | Tendencia por EMA. El diagnóstico demuestra dónde falla: a 1 min la ventaja bruta (−0,6 pb) no cubre 14 pb de costo. La tendencia diaria funcionó en 2018–2021 (H9: +73,6 %/año, IC [+24,6 %; +126 %]) y no en la prueba 2025–2026 (`viabilidad/INFORME.md`) | — |
| Entry | Parcial (3) | Condiciones objetivas (cierre > EMA20 > EMA50 y retorno de 15 min > 0) con filtros de spread, rango y enfriamiento (`mexc/policy.py::entry`). Orden ejecutable al toque; los remanentes límite vencen a los 120 s (`ORDER_TTL_SECONDS`) | No se razona maker frente a taker con datos |
| Long | Parcial (3) | Señal, confirmación, stop, objetivo y tiempo máximo | El stop es un porcentaje fijo, no bajo un invalidador de estructura |
| Short | Parcial (3) | Regla simétrica solo en futuros (`allow_short`). Financiación registrada en el libro y liquidación simulada. Spot solo en largo por definición del mercado | No se analiza el riesgo de *squeeze* |
| Salidas | **Cumplido (4)** | Stop, objetivo, tiempo máximo y reversión. Prioridad: stop y objetivo con cada cotización; tiempo y reversión al cierre de vela; la reversión solo tras 5 min (`mexc/engine.py::_protect`, `mexc/policy.py::exit_reason`) | — |
| Ejecución | Parcial (3) | Id de cliente idempotente; una respuesta perdida se resuelve por consulta y nunca se reenvía. Redondeo por tick y lote, ejecuciones parciales y remanentes vencidos cancelados (`mexc/engine.py`, `mexc/venue.py`). Mercado 24/7 | En MEXC spot no hay OCO nativo, así que la protección es local y está documentada |
| Consistencia backtest ↔ paper | Parcial (3) | Las reglas de los seguimientos paper (`viability/strategies.py`) producen objetivos idénticos a los del backtest (`backtests/viabilidad_v1/research.py`); lo comprueba `tests/test_viability_forward.py`. Los parámetros están congelados por hash. El diagnóstico contrasta la repetición del backtest con copias de los libros paper reales (`diagnose.py`, parte B) | No se ha medido deslizamiento real frente al supuesto: es H7 y requiere órdenes demo del propietario |

## Lista de verificación de la rúbrica

| Punto | Estado | Evidencia |
|---|---|---|
| Las claves no aparecen en el repositorio ni en el navegador | Cumplido | `tests/test_deliverable.py`; `tests/test_okx_demo.py::test_credentials_never_leave_the_process` |
| La app rechaza el endpoint real | Cumplido | `tests/test_okx_demo.py` (host `ws.okx.com` rechazado, solo `wspap`); modos reales rechazados en `test_deliverable.py` |
| Ninguna decisión usa la vela en curso ni datos futuros | Cumplido | Solo velas cerradas (`test_closed_bars_stored_once…`); purga y embargo (`research/`, `mexc/trainer.py`) |
| Toda operación tiene SL, TP y tamaño calculado antes de entrar | Cumplido | `mexc/policy.py::levels` antes de la intención; presupuesto en `_prepare`; e2e pasos 6–8 |
| Las métricas incluyen comisiones y deslizamiento | Cumplido | `viabilidad/RESULTADOS.md` (comisión, spread y deslizamiento, financiación por operación) |
| El modelo supera a una línea base fuera de muestra | **Parcial** | Mejora del Brier neto frente a la prevalencia (IC excluye 0), pero no en dinero ni frente a la logística en cripto |
| La IA no puede enviar órdenes ni saltar el riesgo | Cumplido | `mexc/neural.py` (nunca decide órdenes); riesgo con veto; selección manual |
| Cada decisión se puede reconstruir desde la bitácora | Cumplido | Decisiones con motivos y eventos `entry_decision`; viabilidad con hash de entradas y repetición determinista (`tests/test_viability_forward.py`) |

## Entregables pedidos

| Entregable | Estado | Dónde |
|---|---|---|
| Repositorio Git con README, `.env.example` y CI que compila | Parcial | `README.md`, `config/*.example.json` en lugar de `.env.example`, CI preparado pero no ejecutado en GitHub |
| Diagrama de arquitectura y del flujo de decisión | Cumplido | `README.md` (3 diagramas Mermaid verificados) |
| Informe de la estrategia: tesis, reglas long/short, SL, TP, tamaño y métricas con costos | Cumplido | `docs/integrated/viabilidad/INFORME.md`, `RESULTADOS.md`, `docs/integrated/mexc.md`, `docs/integrated/politica.md` |
| Notebook o reporte del modelo: validación temporal, línea base y calibración | Cumplido | `research/RESULTADOS.md`, `research/README.md`, `docs/integrated/mexc.md` (candidato cripto) |
| Demo en vivo en paper de 10 minutos con una decisión trazada | Preparado | §2 de este documento |

**Autoevaluación orientativa:**

| Criterio | Factor promedio | Puntos |
|---|---|---|
| 1 · App | 0,89 | 17,9 |
| 2 · Financieras | 0,82 | 20,5 |
| 3 · ML | 0,86 | 17,1 |
| 4 · IA | 0,64 | 9,6 |
| 5 · Trading | 0,82 | 16,4 |
| **Total** | | **≈ 82 de 100** |

Es solo para priorizar; la nota la pone el docente.

**Ya incorporado sin nuevos backtests ni cambios de parámetros:** intervalo de Wilson y acierto de equilibrio
(calculados desde los resultados guardados) y revisión de tipos en el CI.

**Mejora rápida que queda:** exportación de la bitácora.

## 2. Guion de la demostración (10 minutos)

**La víspera:**
1. Arrancar con `Abrir-Paper.cmd` e iniciar sesión.
2. Pulsar «Iniciar observación MEXC» al menos 70 minutos antes, para el calentamiento de 60 velas.
3. Elegir **una operación simulada cerrada reciente** y anotar su símbolo, su hora y su id. Si hoy no hubo entradas,
   usar la última decisión «esperar» con sus motivos, más la última operación cerrada del libro.

Si no hay red, usar el plan B.

| Min | Qué mostrar | Dónde | Mensaje |
|---|---|---|---|
| 0:00–1:00 | Garantías | Estado → versión y huella del código | Todo es simulado o DEMO; el endpoint real se rechaza por prueba; el código cargado coincide con el disco |
| 1:00–2:00 | Arquitectura y flujo | `README.md` (diagramas) y `docs/integrated/API.md` | Interfaz, servidor y broker separados; REST y WebSocket; el navegador nunca habla con el broker |
| 2:00–5:00 | **Decisión trazada de punta a punta** | Mercado → «Análisis del bot» → Operaciones → Cartera | Seguir la operación anotada de principio a fin (ver la lista debajo de la tabla) |
| 5:00–6:00 | PnL y riesgo | Cartera, curva de patrimonio, «Pausar entradas» | PnL realizado y no realizado; pausa manual que no se rearma sola |
| 6:00–7:00 | OKX DEMO | Entorno OKX DEMO → fuente WS/REST de cotizaciones → conciliación solo lectura | Cuenta externa con fondos virtuales |
| 7:00–8:30 | Viabilidad y modelo | Presentación, diapositivas 13–17 | Por qué la regla de 1 min pierde (−0,6 pb frente a 14 pb); prueba única por mercado; el modelo frente a líneas base; ninguna estrategia aprobada |
| 8:30–9:15 | Validación en curso | Modelo → seguimientos | «0 días prospectivos», repetición OK, revisión a 90 días no antes del 28/02/2027 |
| 9:15–10:00 | Calidad y cierre | `docs/integrated/reports/bateria-20261129.json` | Batería sin errores (663 pruebas dos veces y 671 tras los últimos cambios), tipos revisados, e2e 24/24; qué falta |

**Los pasos de la decisión trazada (minutos 2–5):**
1. La vela cerrada.
2. EMA 20/50 y los filtros, con sus valores.
3. La decisión registrada con sus motivos.
4. Los controles de riesgo: presupuesto ≤ 10 USDT, posiciones y límite diario.
5. El stop y el objetivo fijados antes de entrar.
6. La ejecución simulada con su comisión.
7. La salida y su motivo.
8. El PnL neto en el libro.

**Plan B sin red:** `python tests/viability_preview.py <carpeta-nueva>` (vista previa aislada con copias de los libros
de seguimiento), las capturas de `test-output/` y la presentación, que contiene todas las cifras. Para el flujo de
decisión, usar el diagrama del README y los pasos 6–11 del e2e (`test-output/e2e-entrega-20261129b/`).

La app Android queda fuera de los 10 minutos: la rúbrica no la pide. Puede mostrarse si sobra tiempo o en preguntas.

## 3. Resultados de las ejecuciones completas

Resumen versionado en `docs/integrated/reports/bateria-20261129.json`; registros completos en
`test-output/bateria-20261129/`.

| Ejecución (`tests/run_ci.py`) | Python | Node (DOM) | Residuos | Resultado |
|---|---|---|---|---|
| final-1 · 29/11 03:56–04:06 UTC | 663 pruebas, 0 fallos, 0 errores, 0 omitidas | 3/3 | ninguno | APROBADA |
| final-2 · 29/11 04:06–04:17 UTC | 663 pruebas, 0 fallos, 0 errores, 0 omitidas | 3/3 | ninguno | APROBADA |
| final-3 · 29/11 06:20–06:29 UTC (tras mypy, Wilson y la prueba OKX corregida) | 671 pruebas, 0 fallos, 0 errores, 0 omitidas | 3/3 | ninguno | APROBADA |

- **Antes de esta entrega:** la batería daba 654 pruebas con 47 errores (`test_accounting_lock`, `test_transactions`).
  Causas y correcciones en `CONTINUAR.md`. Los intentos intermedios fallidos se conservan (`intento-A/B/C-*`).
- **Servidor real aislado** (`tests/e2e_isolated_instance.py`, puerto 8794): 24/24 PASS.
- **Datos intactos:** huellas de libros, estado y seguimientos idénticas antes y después.
- **Cambios posteriores y su ejecución (final-3):**
  - Tabla de API, diagramas y esta matriz (documentación), con su prueba de sincronización.
  - Intervalo de Wilson y acierto de equilibrio (`backtests/viabilidad_v1/stats.py`, 7 pruebas nuevas). Se calculan
    desde los JSON guardados; ningún backtest se repitió.
  - Revisión de tipos con mypy. Los 8 errores se corrigieron sin cambiar el comportamiento: anotaciones en
    `mexc/engine.py` y `execution/accounting_lock.py`, un `assert` en `report.py` y el renombrado de una variable en
    `alerts/fcm.py`.
  - Otra prueba OKX que dependía del segundo del reloj, `test_long_short_partial_fees_and_attribution`, quedó
    fijada. Se demostró que con el reloj en el segundo 1 fallaba y en el 30 pasaba.
  - Se ejecutó **una** batería completa (final-3, aprobada) con huellas de datos idénticas antes y después. Dos
    intentos previos se conservan: el D usó por error el Python del sistema, sin dependencias, y el E se detuvo para
    incluir la prueba corregida.

## 4. Qué es evidencia futura (no terminado a propósito)

- **Seguimientos prospectivos**, con criterios ya escritos y parámetros congelados, sin acortar ni reajustar:
  - revisión a 90 días (F4, F5): no antes del 28/02/2027;
  - 180 días (carry);
  - 365 días (H6): hacia el 29/11/2027.
- **H7, costos reales en OKX DEMO:** ≤ 50 órdenes de ≤ 10 USDT. Requiere que el propietario inicie las operaciones
  demo.
- **Ejecución del CI en GitHub**, y revisión de la app en el teléfono si se muestra.
