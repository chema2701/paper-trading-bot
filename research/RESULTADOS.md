# Resultados reales del experimento v1 - 2026-11-08

El experimento de investigaci?n funciona de extremo a extremo: descarga aut?ntica, auditor?a, entrenamiento, calibraci?n, test temporal reservado, replay e inferencia offline. **No qued? justificada una pol?tica activa rentable.** El MLP estima mejor el evento neto bajo estos supuestos, pero la evidencia direccional a cinco minutos es d?bil y la pol?tica congelada permanece en efectivo.

## Datos y separaci?n temporal

Se descargaron 2,571,478 barras aut?nticas de un minuto de Alpaca IEX para los 45 s?mbolos, del 2 de marzo al 6 de noviembre de 2026: 175 sesiones. 2,551,527 barras pertenecen a sesi?n regular y 19,951 quedan fuera. No hay duplicados ni valores OHLCV inv?lidos; no se rellenaron huecos. Los hashes y respuestas originales se conservan localmente en `data/alpaca-iex-v1`, con recibo versionado en `reports/data-receipt.json`.

Treinta y un activos cumplieron los m?nimos de TR; trece quedaron excluidos por cobertura/muestras consecutivas insuficientes: DIA, VTI, VOO, IVV, XLRE, IEF, SHY, BND, IAU, USO, BRK.B, COST y PEP. SPY se conserva como referencia explicativa, nunca como nueva compra. Estas decisiones usaron exclusivamente entrenamiento; los 45 permanecen en la auditor?a.

| Bloque | Primera sesi?n | ?ltima sesi?n | Sesiones | Ejemplos tras purga | Objetivos purgados |
|---|---|---|---:|---:|---:|
| Entrenamiento | 2026-03-02 | 2026-07-17 | 96 | 581,234 | 26 |
| VA selecci?n | 2026-07-20 | 2026-08-17 | 21 | 116,645 | 23 |
| VA calibraci?n | 2026-08-18 | 2026-09-10 | 17 | 82,948 | 26 |
| VA pol?tica | 2026-09-11 | 2026-10-05 | 17 | 86,614 | 24 |
| Test final | 2026-10-06 | 2026-11-06 | 24 | 135,662 | 25 |

Las fronteras son comunes a todos los activos. Se purg? por instante de observaci?n del objetivo, no solo por timestamp de se?al. Los 135,662 ejemplos de TE se solapan y comparten mercado; no equivalen a 135,662 ensayos independientes.

## Modelos y probabilidades fuera de muestra

La selecci?n previa al test eligi? MLP de 16/8 neuronas, alpha=0.01 y 25 ?pocas. Hay dos cabezas independientes de 401 par?metros cada una: 802 en total. La log?stica eligi? C=0.1. Se usaron tres ventanas expansivas dentro de TR, semilla 20261108 y hasta 100000 filas distribuidas en el tiempo para cada ajuste CPU. El escalador se ajust? solo en el TR correspondiente; Platt se ajust? en VA calibraci?n separado. La referencia conserva la prevalencia del TR ajustado.

**Advertencia real del entrenamiento:** ambas cabezas MLP alcanzaron las 25 ?pocas m?ximas con `ConvergenceWarning`; no se afirma convergencia ni estabilidad entre semillas. Se mantuvo ese presupuesto predeclarado y no se prolong? el entrenamiento despu?s de ver TE. Las curvas y advertencias est?n guardadas en `frozen.json`.

Objetivo neto: probabilidad de retorno ejecutable positivo despu?s de costos, desde la apertura posterior permitida hasta el final del horizonte. Frecuencia observada en TE: 9.9512%. No es la misma pregunta que si el cierre sube.

| Modelo | Brier neto | Log-loss neto | AUC neta | ECE (10 bins) |
|---|---:|---:|---:|---:|
| prior | 0.089754 | 0.324761 | 0.500000 | 0.012008 |
| logistic | 0.086940 | 0.304245 | 0.717260 | 0.019634 |
| mlp | 0.084408 | 0.294722 | 0.727987 | 0.009416 |

Diferencia Brier MLP - referencia: -0.005345; IC bootstrap 95% [-0.006156, -0.004606], con 500 remuestreos de sesiones completas y todos los activos conjuntamente. En esta muestra hay mejora en esta puntuaci?n probabil?stica. No demuestra expectativa neta positiva ni rentabilidad de una estrategia. Brier combina calibraci?n y discriminaci?n; la fiabilidad tambi?n se publica por bins.

Objetivo direccional: cierre cinco minutos despu?s mayor que el ?ltimo cierre conocido. Frecuencia observada en TE: 49.0027%; cero retorno se incluye en clase 0.

| Modelo | Brier subida 5m | Log-loss subida 5m | AUC subida 5m |
|---|---:|---:|---:|
| prior | 0.249922 | 0.692991 | 0.500000 |
| logistic | 0.249934 | 0.693015 | 0.506774 |
| mlp | 0.249797 | 0.692741 | 0.508521 |

Diferencia Brier direccional MLP - referencia: -0.000124; IC 95% [-0.000412, 0.000110]. Incluye cero; con este test no queda demostrada una mejora direccional consistente. La AUC 0.508521 est? cerca de 0.5. Las m?tricas agregadas no sustituyen las tablas por activo y sesi?n de `evaluation/report.json`.

## Simulaci?n financiera (separada de la calidad probabil?stica)

Antes de abrir TE, la validaci?n congel? umbral 1.01 (no operar) para las tres familias: ning?n candidato satisfizo expectativa emp?rica neta positiva y los requisitos de pol?tica. No se redujeron umbrales ni costos al ver el test. La expectativa utiliza bins emp?ricos de VA; los bins peque?os declaran fallback global.

Capital de estudio USD1000 hipot?tico; m?ximo USD10 por entrada incluyendo tarifa, diez plazas entre abiertas/heredadas/pendientes y reservas sin margen. No corresponde al saldo ni a las posiciones de la cuenta. El caso base arranca sin posiciones heredadas; las pruebas de software s? verifican plazas heredadas y pendientes. No hay corte diario obligatorio.

| Replay | Operaciones | PnL USD | Retorno neto | Drawdown |
|---|---:|---:|---:|---:|
| prior | 0 | 0.00 | 0.0000% | 0.0000% |
| logistic | 0 | 0.00 | 0.0000% | 0.0000% |
| mlp | 0 | 0.00 | 0.0000% | 0.0000% |
| No operar | 0 | 0.00 | 0.0000% | 0.0000% |
| SPY pasivo (benchmark) | 1 compra/venta | -56.18 | -5.6178% | 6.1823% |

Spread supuesto completo 8 pb; deslizamiento 2 pb por lado; tarifa 0.5 pb por lado. Los precios ejecutables son proxies de apertura posteriores a la disponibilidad supuesta de la se?al. No son NBBO ni fills confirmados. El benchmark SPY cobr? los mismos supuestos y usa precios sin dividendos. Su exposici?n pasiva es USD1000; la pol?tica tiene m?ximo USD10 por entrada y diez plazas. La comparaci?n es diagn?stica y no equipara riesgos.

El benchmark SPY incurri? en USD0.097191 de tarifas y USD1.166272 de impacto supuesto. Con cero operaciones, el modelo incurri? en cero costos, la tasa de ganancia y la peor operaci?n son indefinidas y VaR/ES observados del efectivo son cero. Esto no valida protecci?n por operaci?n ni capacidad de ejecuci?n. Permanecer en efectivo coincidi? exactamente con no operar; evitar la ca?da de SPY en este periodo no acredita habilidad del modelo.

La sensibilidad predeclarada a 2x costos tambi?n queda plana al no existir operaciones; **no aporta evidencia de robustez de una pol?tica activa**. El simulador s? aplica costos y salidas posteriores cuando existen entradas; esas mec?nicas fueron verificadas con fixtures de software, claramente separadas de esta evaluaci?n financiera.

La comparaci?n exacta con las reglas diarias anteriores no est? disponible: faltan 200 sesiones diarias previas para su SMA200 y no se sustituy? por una versi?n intrad?a inventada. La puntuaci?n del dashboard no se convirti? en probabilidad.

## Pruebas y reproducci?n

**Software:** 32 pruebas nuevas y 250 hist?ricas aisladas aprobadas, sin fallos (282). Ver `reports/software-validation.json` y sus logs. Cubren causalidad, huecos, calendario, purga multiactivo, escalado, calibraci?n, serializaci?n, caducidad, GET fijo, costos, reservas y stops ejecutados despu?s del disparador. Las fixtures artificiales nunca reemplazaron datos financieros.

**Evidencia predictiva:** las m?tricas anteriores provienen ?nicamente de los datos aut?nticos y del test temporal de 24 sesiones. Un test de software aprobado no demuestra poder predictivo. No hay evidencia para promover esta versi?n a ejecuci?n.

Se comprob? inferencia real offline al corte `2026-11-06T15:31:01Z` con el artefacto recargado y una descarga aut?ntica de ese d?a: 26 activos ten?an variables frescas y suficientes. `reports/asof-prediction-20261106-153101.csv` conserva probabilidades, entrop?a, divergencia entre modelos, expectativa, cuantiles, versi?n/horizonte y el valor futuro observado vac?o. Es un replay hist?rico, no un pron?stico de mercado en vivo ni una observaci?n futura independiente.

Comandos de descarga, auditor?a, entrenamiento, evaluaci?n y predicci?n: [README](README.md). Artefactos: `experiments/v1-iex-20261108/`; m?tricas y hashes de salidas: `evaluation/report.json` y `evaluation/files.sha256.json`. El bundle joblib contiene modelos, escaladores, calibradores y estimadores emp?ricos de retorno; el contrato de variables tiene su propia versi?n y hash.

## L?mites y siguientes etapas

- Una sola ventana de prueba, una semilla y universo actual fijo: sesgo de selecci?n/supervivencia y generalizaci?n sin demostrar. IEX es un solo mercado; los huecos condicionan la muestra hacia intervalos m?s l?quidos.
- Disponibilidad de barras a +1 segundo y ejecuci?n en apertura posterior son supuestos. Los hist?ricos pueden incluir correcciones tard?as y no reconstruyen la versi?n exacta disponible en vivo. Se necesita observaci?n conectada para medir latencia, revisiones y caducidad.
- Spread/costos constantes, ausencia de NBBO/cola de ejecuci?n/impacto real, fracciones y protecciones nativas sin validar. La salida al horizonte permite cuatro minutos de tenencia ejecutable dentro de un horizonte de cinco minutos desde la se?al.
- El disparador de p?rdida 2% solo reacciona tras una barra cerrada y puede ejecutar con p?rdidas mayores; no es un stop continuo ni una garant?a de USD0.20. Las salidas adaptativas y la vigilancia por segundo siguen pendientes.
- Los cuantiles de retorno son estimaciones emp?ricas condicionales aproximadas; entrop?a/divergencia no son intervalos de confianza individuales. El bootstrap con 24 sesiones es limitado y no elimina dependencia entre d?as.
- No se realiz? ablaci?n de SPY/indicadores ni repetici?n multisemilla: no se atribuye causalmente la mejora a una variable particular. Cambiar par?metros despu?s de consultar TE exige otro test independiente futuro.
- El adaptador al ejecutor no existe en este paquete. Preservar efectivo verificado, m?ximo USD10, diez posiciones contando heredadas y pendientes, control por operaci?n, opci?n diaria expl?cita y salidas adaptativas validadas son requisitos de la siguiente etapa.

La cartera, la posici?n SPY, hist?ricos, tareas, configuraci?n y entorno operativo permanecen intactos. No se ejecut? `main.py` ni `run_bot.ps1`, no se consult? la cuenta ni se enviaron ?rdenes. La correcci?n local de `dashboard/static/app.js` se conserva exacta en la copia y en su commit de preservaci?n.
