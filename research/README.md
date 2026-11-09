# Investigación probabilística de un minuto, versión 1

Resultados reales y límites: [RESULTADOS.md](RESULTADOS.md). La política validada quedó en no operar; no se conectó al ejecutor.

Esta copia permanente contiene un experimento offline independiente. El motor operativo,
el dashboard activo, la cuenta, las posiciones y las tareas no se conectan a este paquete.
No importa `main`, `broker`, `execution` ni `multiasset`. Su único cliente de red tiene un
host fijo (`data.alpaca.markets`), un endpoint de barras y el método GET.
La puntuación de indicadores del dashboard sigue siendo una puntuación de reglas; jamás
se convierte aquí en una probabilidad. Un modelo ajustado y recalibrado produce estimaciones,
cuya calidad debe juzgarse con el test temporal, no con su nombre ni con pruebas de software.

## Ubicación y recuperación

Copia de trabajo permanente:
`C:\Users\jmns2\Documents\Codex\2026-11-08\trading-bot-predictive-research-v1\repositorio`.
Entorno nuevo, adyacente: `..\.venv-research`; no se instalaron paquetes en el entorno operativo.
El directorio hermano `..\respaldo` contiene `base.bundle`, verificado por Git, y
`dashboard-local.patch`. El bundle conserva el commit base
`4603aa02092f219003e2e2e20ac6e8dee7a87fdd` y su historia. La copia exacta de
`dashboard/static/app.js` tiene SHA256
`ffcc103df181bc6f1ba5a80a5986dbd8949e239f7a4ff3151e9561eeff7daba3`.
El cambio local se conserva en un commit propio de esta copia, antes del experimento.

Para recuperar en OTRO directorio nuevo: `git clone ..\respaldo\base.bundle <destino>`;
seleccionar el commit base y aplicar `git apply ..\respaldo\dashboard-local.patch`.
El bundle final añade código, informe y artefactos pequeños. Las barras originales quedan
permanentemente en esta copia, identificadas por hashes y excluidas de Git por tamaño.
No contienen claves. No archivar ni copiar las configuraciones locales del bot.

## Reproducción en PowerShell

Desde esta copia:

```powershell
$ResearchPython = 'C:\Users\jmns2\Documents\Codex\2026-11-08\trading-bot-predictive-research-v1\.venv-research\Scripts\python.exe'
$Data = 'research/data/alpaca-iex-v1'
$Run = 'research/experiments/v1-iex-20261108'
& $ResearchPython -B -m unittest discover -s research/tests -v
& $ResearchPython -B -m research.predictive audit --data $Data
# Una reproducción de entrenamiento necesita un directorio nuevo:
& $ResearchPython -B -m research.predictive train --data $Data --run research/experiments/v1-reproduction
# Se evalúa lo que ya quedó congelado; no ajusta ningún parámetro:
& $ResearchPython -B -m research.predictive evaluate --data $Data --run research/experiments/v1-reproduction
# Reproducir exactamente el test YA CONSULTADO se registra como replay, no como test nuevo:
& $ResearchPython -B -m research.predictive evaluate --data $Data --run $Run --output research/experiments/v1-exact-test-replay
# Pronóstico offline a una fecha histórica explícita, sin respuesta futura en la salida:
& $ResearchPython -B -m research.predictive predict --data $Data --run $Run --asof '2026-11-06T15:31:01Z' --output research/predictions/asof-20261106-153101.csv
```

Para descargar de nuevo se exige un directorio NUEVO; no se sobrescribe la evidencia.
Las únicas credenciales se leen del archivo paper existente y se mantienen en memoria:

```powershell
$PaperConfig = 'C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-alpaca-paper-20261104\repositorio\config\alpaca-paper.local.json'
& $ResearchPython -B -m research.predictive download --credentials-file $PaperConfig --data research/data/alpaca-iex-redownload
```

La configuración reproducible es `research/config.v1.json`: 45 símbolos; IEX explícito;
2026-03-02 inclusive a 2026-11-07 exclusivo; barras raw, USD y UTC. No cambia de feed
ante fallos. Una descarga fallida queda incompleta y no puede entrenar. Nunca genera
precios sintéticos de reemplazo. Para otro periodo se crea otra configuración versionada
con `--config <ruta>` ANTES del subcomando y se reserva un test independiente.

Para reconstruir el entorno, usar un Python 3.13 independiente y crear un nuevo venv;
instalar `research/requirements.lock.txt` en ese venv. El MLP pequeño usa CPU mediante
scikit-learn. No necesita TensorFlow, GPU, yfinance, notebook, LLM ni servicio web.
`pypdf` se utilizó únicamente para leer la referencia educativa.

## Semántica temporal y variables

Una barra con timestamp 14:50:00 cubre [14:50:00, 14:51:00).
Sus variables se conocen al cerrar a las 14:51:00; el experimento supone disponibilidad
14:51:01. La apertura más próxima compatible con ese retraso es 14:52:00.
El horizonte termina a las 14:56:00, cinco minutos después del cierre de señal.
Esto da **cuatro minutos de tenencia ejecutable**, no cinco minutos de tenencia a un
precio de cierre ya conocido. El contrato conserva ambas fechas sin cambiar el horizonte.

Se estiman dos eventos distintos con dos clasificadores por familia:

- `up_5m`: cierre de la barra 14:55 mayor que cierre de la barra 14:50; movimiento
  de cinco minutos entre cierres. Retorno cero se agrupa en clase 0, sin llamarlo caída.
- `net_positive`: liquidación proxy a apertura 14:56 frente a compra proxy a apertura
  14:52, después de spread, deslizamiento y tarifas asumidos. Complemento: resultado
  neto no positivo; no equivale al complemento del primer evento.

Las etiquetas quedan observadas conservadoramente cuando cierra la barra de salida
(14:57), pues los históricos entregan esa apertura dentro de la barra completa.
Las etiquetas necesitan seis barras futuras consecutivas, en la misma sesión y activo.
Los huecos reinician las ventanas; no se interpolan. SPY se une por timestamp exacto,
sin arrastrar una cotización anterior. SPY no se usa como candidato a nueva compra.
No se emiten pronósticos nuevos que crucen el cierre de sesión.

Quince variables: retornos logarítmicos de 1/5/20 minutos, volatilidad de 20 retornos
(ddof=1, sin anualizar), rango medio de 20 barras, distancia a SMA20, log de volumen
en dólares, volumen relativo a 20 barras, log de número de operaciones, retorno SPY
1/5, volatilidad SPY20, retorno relativo a SPY5 y seno/coseno del minuto de sesión.
Las fórmulas y orden están en `feature_contract.json`. Un rango OHLC no se presenta
como spread observado. Se requieren 21 barras consecutivas para activo y referencia.

## Particiones y decisiones previas al test

Las fronteras se determinan por sesiones XNYS del calendario solicitado, comunes a todos
los activos. Incluyen festivos, DST y cierres tempranos. Proporciones 55/12/10/10/13%:
TR, VA selección, VA calibración, VA política y TE, respectivamente. Se exige un mínimo
60/15/10/10/20 sesiones y 20000/3000/2000/2000/4000 ejemplos válidos. Se excluye cualquier
etiqueta cuyo instante de observación alcance o cruce el final del bloque. Las ventanas
solo usan historia disponible; no se mezcla un minuto en TR de un activo con TE de otro.

La elegibilidad usa exclusivamente TR: al menos 80% de minutos y 3000 ejemplos consecutivos
por activo; SPY necesita 90%; al menos tres activos elegibles. Se auditan siempre los 45
símbolos, aunque algunos no alcancen el mínimo. No se seleccionan por rendimiento en TE.
Estos mínimos son controles experimentales, no una garantía de suficiente diversidad.

Se comparan prevalencia empírica de TR, regresión logística (C=0.1 o 1) y MLP pequeño
(16 neuronas o 16/8; ReLU/Adam, 25 épocas). Cada objetivo tiene su propia cabeza binaria.
Tres ventanas expansivas dentro de TR eligen hiperparámetros por log-loss medio de ambos
objetivos; cada fold ajusta un escalador propio. Ajuste final de modelos/escaladores solo
con TR. El límite CPU de 100000 filas distribuidas temporalmente y semilla 20261108
está declarado; las filas evaluadas no se submuestrean. MLP no usa validación aleatoria
interna ni parada temprana; se conservan curvas y advertencias de convergencia.

VA selección elige familia por log-loss bruto del objetivo neto (en empate prima el modelo
más simple). VA calibración ajusta Platt regularizado sobre logits, sin cambiar pesos ni
escalador. La referencia conserva su prevalencia de TR sin recalibrarse. Los bins de
calibración estiman retorno neto medio y cuantiles 5/50/95, con mínimo 200 ejemplos o
fallback global explícito. Son distribuciones empíricas aproximadas; no intervalos de
confianza de la probabilidad ni garantías de pérdida máxima.

VA política compara los umbrales predeclarados 0.50/0.60/0.70/0.80 y no-operar 1.01.
Exige expectativa empírica neta positiva y al menos 25 operaciones con PnL positivo en VA;
si no, congela no operar. No se busca rentabilidad en TE. Después de congelar pesos,
calibradores, variables, costos, umbrales y hashes se permite abrir TE. `test_access.json`
registra cada acceso. Modificar parámetros después de consultarlo exige otro periodo
futuro independiente; repetir los mismos datos no renueva el test.

## Simulación histórica y métricas

Presupuesto HIPOTÉTICO USD1000, efectivo sin margen; máximo USD10 por entrada incluyendo
comisión; diez plazas entre posiciones abiertas, entradas pendientes y plazas heredadas
configuradas. Se reserva efectivo/plaza al señalizar, no cuando llega el fill simulado.
Una posición por símbolo, sin piramidar, reentrada con un minuto de separación.
No se lee ni se valora la posición SPY real. El caso base tiene cero posiciones iniciales;
el parámetro `existing_position_slots` permite ensayar reservas heredadas sin importar
cartera ni saldos reales. Las pruebas verifican ese conteo.

Costos base por lado: medio spread 4 pb + deslizamiento 2 pb + tarifa 0.5 pb;
spread completo supuesto 8 pb. Se carga cada lado, sin convertir 13 pb en un umbral
universal de rentabilidad. Se publica sensibilidad de 2x costos con señales congeladas.
No hay NBBO histórico observado, fills reales, rechazos reales ni validación de capacidad;
las aperturas IEX son proxies educativos y no precios ejecutables garantizados.

Salida fija al horizonte y disparador de pérdida 2% del importe ejecutado. Solo se detecta
el mínimo de una barra cuando cierra; la salida ocurre en una apertura POSTERIOR con sus
costos, nunca al precio ideal del stop. Puede perder más de USD0.20 por entrada de USD10.
La red no amplía ese riesgo. La salida adaptativa y la vigilancia por segundo quedan
pendientes de un experimento independiente; esta salida fija es una referencia de estudio.
No hay corte diario obligatorio: `daily_loss_enabled=false` explícito.

Se publican Brier, log-loss, AUC, ECE y bins de fiabilidad, antes/después de calibración,
por modelo, activo y sesión. Intervalos bootstrap de diferencia Brier frente a la referencia
usan sesiones completas con todos los activos juntos: ejemplos solapados y acciones
correlacionadas no se cuentan como observaciones independientes. No se interpreta menor
Brier como prueba exclusiva de calibración. Se conservan PnL, drawdown con marcas de apertura
por minuto, VaR/ES empíricos diarios, rotación, peores pérdidas y costos; no se anualiza una
muestra corta. VaR/ES son diagnósticos, no límites garantizados.

Referencias financieras: no operar y comprar/mantener SPY con los mismos costos y calendario
(serie de precio sin dividendos). Ese benchmark no habilita compras SPY en la estrategia.
La comparación exacta con las reglas diarias existentes está marcada como no disponible:
este historial no contiene las 200 sesiones PREVIAS necesarias para SMA200. No se inventó
una versión intradía equivalente ni una probabilidad a partir de su score.

`predict` comparte las mismas variables, carga artefactos locales verificados y filtra
todos los datos posteriores a `--asof` antes de construirlas. Exige antigüedad menor de
60 segundos para la disponibilidad de la última barra. Exporta probabilidades estimadas,
entropía, divergencia entre modelos, expectativa y cuantiles empíricos, horizonte y versión.
El resultado observado futuro queda vacío. Un replay histórico se identifica como tal.
Una probabilidad puntual no expresa por sí sola incertidumbre estadística completa.

## Evidencia y artefactos

- `research/predictive/`: datos, variables, particiones, modelos, métricas, replay y CLI.
- `research/tests/`: fixtures sintéticas solo para verificar software; no entran al informe financiero.
- `research/data/alpaca-iex-v1/`: respuestas originales gzip, barras normalizadas, manifiesto SHA256,
  auditoría global y cobertura por símbolo/sesión. Conservación local; excluido de Git por tamaño.
- `research/experiments/v1-iex-20261108/`: configuración, contrato, bundle de modelos/escaladores/
  calibradores, decisiones congeladas y acceso a TE; versionados junto con el código.
- `evaluation/report.json`: evidencia predictiva real del test y simulación con supuestos;
  CSV de predicciones, fills simulados, operaciones y patrimonio con hashes.
- `research/RESULTADOS.md`: interpretación de los resultados reales y límites.
- `research/reports/`: recibo de datos, referencias educativas, pruebas y preservación.

`research/.gitattributes` conserva los bytes exactos de esta entrega, incluidos sus saltos de línea:
los hashes originales del modelo, fuente y metadatos no se reescribieron después de abrir TE.
La recuperación se verifica cargando el artefacto desde otro checkout con autocrlf activado.

Los modelos joblib se cargan solo desde artefactos locales de confianza, con versión de
paquetes, fuente y hash coincidentes. Un hash detecta cambios accidentales; no sustituye
una firma de autenticidad ni autoriza a cargar pickles desconocidos.

## Integración posterior (sin habilitación en esta entrega)

1. Observación paper de mercado, sin órdenes: eventos con reloj, fuente, secuencia, caducidad,
   barras cerradas e inferencia; panel distinguirá score, probabilidad estimada, simulación
   y observación conectada. Medir cobertura/latencia y respetar el plan de datos. Reservar
   SPY y posiciones/entradas pendientes dentro de los 30 símbolos del stream inicial;
   el resto se analiza por lotes sin eludir límites con conexiones adicionales.
2. Vigilancia de posiciones al menos por segundo cuando lleguen datos válidos, sin fabricar
   ticks, inferencias ni órdenes cada segundo. Cadencia de pantalla e inferencia independientes.
3. Riesgo determinista y adaptador paper separado: patrimonio/efectivo verificado al preparar
   sesión, todo el capital virtual disponible como presupuesto, sin margen ni obligación
   de desplegarlo; reservas compartidas. Máximo USD10 por entrada, diez posiciones contando
   heredadas (incluida SPY) y pendientes; una por activo, sin cortos. Nunca usar buying_power
   de margen como efectivo. Sin corte diario obligatorio en este perfil, opción explícita
   para otros perfiles. Control de pérdida por operación independiente del modelo; si
   volatilidad/riesgo exige una distancia mayor, descartar entrada en vez de ampliar riesgo.
4. Validar salidas adaptativas por deterioro de expectativa, reversión, tiempo y protección
   de beneficios en TR/VA y otro test, con reglas de reentrada. Verificar las protecciones
   nativas compatibles con fracciones; no asumir brackets fraccionarios ni equivalencia de
   un stop local con una protección alojada en el proveedor.
5. Conservar outbox, identidades durables, conciliación y bloqueo común; ensayar parciales,
   reservas concurrentes, rechazos, reinicios, desconexiones y parada. No quitar bloqueos
   actuales ni modificar la posición SPY heredada. Reanudar operativa exige intervención.
6. Solo una revisión y autorización concreta posterior permitiría una sesión paper con órdenes.
   Este paquete no contiene esa conexión ni una ruta de activación.

## Inferencia rápida con un día de datos auténticos

También se dejó una descarga auténtica pequeña en `research/data/alpaca-iex-prediction-day`.
Solo se usa para comprobar inferencia al mismo corte histórico; no es un nuevo test ni modifica el entrenamiento.

```powershell
& $ResearchPython -B -m research.predictive predict --data research/data/alpaca-iex-prediction-day --run $Run --asof '2026-11-06T15:31:01Z' --output research/predictions/one-day-reproduction.csv
# Descarga equivalente a una carpeta nueva usando la configuración del día:
& $ResearchPython -B -m research.predictive --config research/config.prediction-window.json download --credentials-file $PaperConfig --data research/data/prediction-day-redownload
```

El histórico final del proveedor puede incluir correcciones tardías. La disponibilidad a +1 segundo
es un supuesto que deberá medirse en observación conectada antes de usar pronósticos en vivo.

## Cierre y restauración de la entrega completa (2026-11-09)

La evidencia guardada confirma 282 pruebas de software aprobadas, una evaluación
predictiva de 135662 ejemplos en 24 sesiones y cero operaciones. Cero operaciones no
demuestra rentabilidad. La restauración previa reprodujo 26 probabilidades sin reentrenar.
Este cierre solo corrige documentación y verifica archivos; no repite entrenamiento,
evaluación financiera ni selección de parámetros.

El respaldo actualizado se conserva junto con el anterior research-complete.bundle
(commit 8e039c1). Para restaurar la entrega completa, usar un destino NUEVO:

~~~powershell
$ResearchHome = 'C:\Users\jmns2\Documents\Codex\2026-11-08\trading-bot-predictive-research-v1'
$FinalBundle = Join-Path $ResearchHome 'respaldo\research-final-20261109.bundle'
git -C (Join-Path $ResearchHome 'repositorio') bundle verify $FinalBundle
git clone --branch research/minute-probability-v1 $FinalBundle (Join-Path $ResearchHome 'recuperacion-nueva')
Set-Location -LiteralPath (Join-Path $ResearchHome 'recuperacion-nueva')
$ResearchPython = Join-Path $ResearchHome '.venv-research\Scripts\python.exe'
$Data = Join-Path $ResearchHome 'repositorio\research\data\alpaca-iex-v1'
$PredictionData = Join-Path $ResearchHome 'repositorio\research\data\alpaca-iex-prediction-day'
$Run = 'research/experiments/v1-iex-20261108'
& $ResearchPython -B -m research.predictive predict --data $PredictionData --run $Run --asof '2026-11-06T15:31:01Z' --output research/predictions/restored-asof.csv
~~~

Las barras originales y los CSV grandes de evaluación están excluidos del bundle por
tamaño y se conservan en la copia permanente con sus hashes. Para reproducción exacta,
usar ese $Data; una nueva descarga podría incluir revisiones del proveedor. Los CSV
completos de predicciones, eventos y patrimonio permanecen bajo
research/experiments/v1-iex-20261108/evaluation/ de la copia permanente.
El bundle Git sí contiene código, modelos, escaladores, calibradores, parámetros,
contrato, informes, versiones y hashes. No incluye credenciales ni el entorno virtual;
las versiones fijadas permiten crear un entorno de investigación separado si fuera necesario.
Repetir entrenamiento o evaluación con estos datos reproduce un experimento ya consultado:
no crea un nuevo test independiente ni permite elegir parámetros con TE.