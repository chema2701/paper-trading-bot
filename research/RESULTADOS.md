# Resultados reales del experimento v1 - 2026-11-08

El experimento de investigación funciona de extremo a extremo: descarga auténtica, auditoría, entrenamiento, calibración, test temporal reservado, replay e inferencia offline. **No quedó justificada una política activa rentable.** El MLP estima mejor el evento neto bajo estos supuestos, pero la evidencia direccional a cinco minutos es débil y la política congelada permanece en efectivo.

## Datos y separación temporal

Se descargaron 2,571,478 barras auténticas de un minuto de Alpaca IEX para los 45 símbolos, del 2 de marzo al 6 de noviembre de 2026: 175 sesiones. 2,551,527 barras pertenecen a sesión regular y 19,951 quedan fuera. No hay duplicados ni valores OHLCV inválidos; no se rellenaron huecos. Los hashes y respuestas originales se conservan localmente en `data/alpaca-iex-v1`, con recibo versionado en `reports/data-receipt.json`.

Treinta y un activos cumplieron los mínimos de TR; trece quedaron excluidos por cobertura/muestras consecutivas insuficientes: DIA, VTI, VOO, IVV, XLRE, IEF, SHY, BND, IAU, USO, BRK.B, COST y PEP. SPY se conserva como referencia explicativa, nunca como nueva compra. Estas decisiones usaron exclusivamente entrenamiento; los 45 permanecen en la auditoría.

| Bloque | Primera sesión | Última sesión | Sesiones | Ejemplos tras purga | Objetivos purgados |
|---|---|---|---:|---:|---:|
| Entrenamiento | 2026-03-02 | 2026-07-17 | 96 | 581,234 | 26 |
| VA selección | 2026-07-20 | 2026-08-17 | 21 | 116,645 | 23 |
| VA calibración | 2026-08-18 | 2026-09-10 | 17 | 82,948 | 26 |
| VA política | 2026-09-11 | 2026-10-05 | 17 | 86,614 | 24 |
| Test final | 2026-10-06 | 2026-11-06 | 24 | 135,662 | 25 |

Las fronteras son comunes a todos los activos. Se purgó por instante de observación del objetivo, no solo por timestamp de señal. Los 135,662 ejemplos de TE se solapan y comparten mercado; no equivalen a 135,662 ensayos independientes.

## Modelos y probabilidades fuera de muestra

La selección previa al test eligió MLP de 16/8 neuronas, alpha=0.01 y 25 épocas. Hay dos cabezas independientes de 401 parámetros cada una: 802 en total. La logística eligió C=0.1. Se usaron tres ventanas expansivas dentro de TR, semilla 20261108 y hasta 100000 filas distribuidas en el tiempo para cada ajuste CPU. El escalador se ajustó solo en el TR correspondiente; Platt se ajustó en VA calibración separado. La referencia conserva la prevalencia del TR ajustado.

**Advertencia real del entrenamiento:** ambas cabezas MLP alcanzaron las 25 épocas máximas con `ConvergenceWarning`; no se afirma convergencia ni estabilidad entre semillas. Se mantuvo ese presupuesto predeclarado y no se prolongó el entrenamiento después de ver TE. Las curvas y advertencias están guardadas en `frozen.json`.

Objetivo neto: probabilidad de retorno ejecutable positivo después de costos, desde la apertura posterior permitida hasta el final del horizonte. Frecuencia observada en TE: 9.9512%. No es la misma pregunta que si el cierre sube.

| Modelo | Brier neto | Log-loss neto | AUC neta | ECE (10 bins) |
|---|---:|---:|---:|---:|
| prior | 0.089754 | 0.324761 | 0.500000 | 0.012008 |
| logistic | 0.086940 | 0.304245 | 0.717260 | 0.019634 |
| mlp | 0.084408 | 0.294722 | 0.727987 | 0.009416 |

Diferencia Brier MLP - referencia: -0.005345; IC bootstrap 95% [-0.006156, -0.004606], con 500 remuestreos de sesiones completas y todos los activos conjuntamente. En esta muestra hay mejora en esta puntuación probabilística. No demuestra expectativa neta positiva ni rentabilidad de una estrategia. Brier combina calibración y discriminación; la fiabilidad también se publica por bins.

Objetivo direccional: cierre cinco minutos después mayor que el último cierre conocido. Frecuencia observada en TE: 49.0027%; cero retorno se incluye en clase 0.

| Modelo | Brier subida 5m | Log-loss subida 5m | AUC subida 5m |
|---|---:|---:|---:|
| prior | 0.249922 | 0.692991 | 0.500000 |
| logistic | 0.249934 | 0.693015 | 0.506774 |
| mlp | 0.249797 | 0.692741 | 0.508521 |

Diferencia Brier direccional MLP - referencia: -0.000124; IC 95% [-0.000412, 0.000110]. Incluye cero; con este test no queda demostrada una mejora direccional consistente. La AUC 0.508521 está cerca de 0.5. Las métricas agregadas no sustituyen las tablas por activo y sesión de `evaluation/report.json`.

## Simulación financiera (separada de la calidad probabilística)

Antes de abrir TE, la validación congeló umbral 1.01 (no operar) para las tres familias: ningún candidato satisfizo expectativa empírica neta positiva y los requisitos de política. No se redujeron umbrales ni costos al ver el test. La expectativa utiliza bins empíricos de VA; los bins pequeños declaran fallback global.

Capital de estudio USD1000 hipotético; máximo USD10 por entrada incluyendo tarifa, diez plazas entre abiertas/heredadas/pendientes y reservas sin margen. No corresponde al saldo ni a las posiciones de la cuenta. El caso base arranca sin posiciones heredadas; las pruebas de software sí verifican plazas heredadas y pendientes. No hay corte diario obligatorio.

| Replay | Operaciones | PnL USD | Retorno neto | Drawdown |
|---|---:|---:|---:|---:|
| prior | 0 | 0.00 | 0.0000% | 0.0000% |
| logistic | 0 | 0.00 | 0.0000% | 0.0000% |
| mlp | 0 | 0.00 | 0.0000% | 0.0000% |
| No operar | 0 | 0.00 | 0.0000% | 0.0000% |
| SPY pasivo (benchmark) | 1 compra/venta | -56.18 | -5.6178% | 6.1823% |

Spread supuesto completo 8 pb; deslizamiento 2 pb por lado; tarifa 0.5 pb por lado. Los precios ejecutables son proxies de apertura posteriores a la disponibilidad supuesta de la señal. No son NBBO ni fills confirmados. El benchmark SPY cobró los mismos supuestos y usa precios sin dividendos. Su exposición pasiva es USD1000; la política tiene máximo USD10 por entrada y diez plazas. La comparación es diagnóstica y no equipara riesgos.

El benchmark SPY incurrió en USD0.097191 de tarifas y USD1.166272 de impacto supuesto. Con cero operaciones, el modelo incurrió en cero costos, la tasa de ganancia y la peor operación son indefinidas y VaR/ES observados del efectivo son cero. Esto no valida protección por operación ni capacidad de ejecución. Permanecer en efectivo coincidió exactamente con no operar; evitar la caída de SPY en este periodo no acredita habilidad del modelo.

La sensibilidad predeclarada a 2x costos también queda plana al no existir operaciones; **no aporta evidencia de robustez de una política activa**. El simulador sí aplica costos y salidas posteriores cuando existen entradas; esas mecánicas fueron verificadas con fixtures de software, claramente separadas de esta evaluación financiera.

La comparación exacta con las reglas diarias anteriores no está disponible: faltan 200 sesiones diarias previas para su SMA200 y no se sustituyó por una versión intradía inventada. La puntuación del dashboard no se convirtió en probabilidad.

## Pruebas y reproducción

**Software:** 32 pruebas nuevas y 250 históricas aisladas aprobadas, sin fallos (282). Ver `reports/software-validation.json` y sus logs. Cubren causalidad, huecos, calendario, purga multiactivo, escalado, calibración, serialización, caducidad, GET fijo, costos, reservas y stops ejecutados después del disparador. Las fixtures artificiales nunca reemplazaron datos financieros.

**Evidencia predictiva:** las métricas anteriores provienen únicamente de los datos auténticos y del test temporal de 24 sesiones. Un test de software aprobado no demuestra poder predictivo. No hay evidencia para promover esta versión a ejecución.

Se comprobó inferencia real offline al corte `2026-11-06T15:31:01Z` con el artefacto recargado y una descarga auténtica de ese día: 26 activos tenían variables frescas y suficientes. `reports/asof-prediction-20261106-153101.csv` conserva probabilidades, entropía, divergencia entre modelos, expectativa, cuantiles, versión/horizonte y el valor futuro observado vacío. Es un replay histórico, no un pronóstico de mercado en vivo ni una observación futura independiente.

Comandos de descarga, auditoría, entrenamiento, evaluación y predicción: [README](README.md). Artefactos: `experiments/v1-iex-20261108/`; métricas y hashes de salidas: `evaluation/report.json` y `evaluation/files.sha256.json`. El bundle joblib contiene modelos, escaladores, calibradores y estimadores empíricos de retorno; el contrato de variables tiene su propia versión y hash.

## Límites y siguientes etapas

- Una sola ventana de prueba, una semilla y universo actual fijo: sesgo de selección/supervivencia y generalización sin demostrar. IEX es un solo mercado; los huecos condicionan la muestra hacia intervalos más líquidos.
- Disponibilidad de barras a +1 segundo y ejecución en apertura posterior son supuestos. Los históricos pueden incluir correcciones tardías y no reconstruyen la versión exacta disponible en vivo. Se necesita observación conectada para medir latencia, revisiones y caducidad.
- Spread/costos constantes, ausencia de NBBO/cola de ejecución/impacto real, fracciones y protecciones nativas sin validar. La salida al horizonte permite cuatro minutos de tenencia ejecutable dentro de un horizonte de cinco minutos desde la señal.
- El disparador de pérdida 2% solo reacciona tras una barra cerrada y puede ejecutar con pérdidas mayores; no es un stop continuo ni una garantía de USD0.20. Las salidas adaptativas y la vigilancia por segundo siguen pendientes.
- Los cuantiles de retorno son estimaciones empíricas condicionales aproximadas; entropía/divergencia no son intervalos de confianza individuales. El bootstrap con 24 sesiones es limitado y no elimina dependencia entre días.
- No se realizó ablación de SPY/indicadores ni repetición multisemilla: no se atribuye causalmente la mejora a una variable particular. Cambiar parámetros después de consultar TE exige otro test independiente futuro.
- El adaptador al ejecutor no existe en este paquete. Preservar efectivo verificado, máximo USD10, diez posiciones contando heredadas y pendientes, control por operación, opción diaria explícita y salidas adaptativas validadas son requisitos de la siguiente etapa.

La cartera, la posición SPY, históricos, tareas, configuración y entorno operativo permanecen intactos. No se ejecutó `main.py` ni `run_bot.ps1`, no se consultó la cuenta ni se enviaron órdenes. La corrección local de `dashboard/static/app.js` se conserva exacta en la copia y en su commit de preservación.

## Cierre documental y respaldo del 2026-11-09

Se confirmó la evidencia guardada sin repetir entrenamientos ni pruebas costosas.
Las 24 sesiones no garantizan independencia estadística entre días. Se corrigió únicamente
la codificación de estos documentos y se completaron los comandos de restauración.
Los modelos, parámetros, umbrales y resultados financieros originales no se modificaron.

El respaldo actualizado está en:
C:\Users\jmns2\Documents\Codex\2026-11-08\trading-bot-predictive-research-v1\respaldo\research-final-20261109.bundle
La copia de trabajo sigue en:
C:\Users\jmns2\Documents\Codex\2026-11-08\trading-bot-predictive-research-v1\repositorio

Consultar [README.md](README.md) para restauración y reproducción. Las barras originales y
los CSV grandes permanecen en esa copia, excluidos de Git por tamaño; modelos, parámetros,
informes y hashes están dentro del bundle. Cero operaciones y PnL cero no constituyen
evidencia de rentabilidad ni validan una política activa.