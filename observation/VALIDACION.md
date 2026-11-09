# Evidencia de entrega — observación conectada v1

Código base: 47f3f93. Copia permanente independiente del 9 de noviembre de 2026.
Checkpoint de implementación conservado: dc4252f.
Guía de arranque y recuperación: [../OBSERVACION.md](../OBSERVACION.md).

## Evidencia prospectiva auténtica, distinta del test histórico

Se ejecutaron tres ciclos manuales finitos de consulta GET e inferencia durante la sesión
del 9 de noviembre. No quedó una observación de producción ejecutándose.
Los informes guardados son connected-probe-first.json, connected-probe-followup.json y
connected-probe-mature.json en reports/. No se reemplazaron fallos por datos sintéticos.

El último informe, recibido a las 16:54:47 UTC, contiene:

| Estado | Cantidad |
| --- | ---: |
| Pronósticos registrados y confirmados | 67 |
| Evaluados con evidencia posterior | 39 |
| Ausentes por barras objetivo insuficientes | 8 |
| Pendientes | 20 |
| Inválidos | 0 |
| Sesiones observadas | 1 |
| Eventos del diario | 205 |
| Respuestas originales archivadas | 10 |

Las veinte etiquetas pendientes se conservan tal cual al cerrar la validación. Su estado
puede cambiar solo después de una nueva consulta auténtica; no se realizó otra para
forzar resultados. La fecha 16:35 del marcador corresponde a la creación del diario,
no al instante del primer pronóstico: el primer lote fue emitido a las 16:42 UTC.

| Objetivo, únicamente 39 evaluados | Brier | Log-loss | Frecuencia observada |
| --- | ---: | ---: | ---: |
| Subida a cinco minutos | 0.252596907 | 0.698343280 | 23/39 = 58.9744% |
| Neto positivo con costos del experimento | 0.053811146 | 0.191838633 | 3/39 = 7.6923% |

Estas observaciones se solapan y comparten mercado. Una sesión y 39 etiquetas no permiten
afirmar calibración estable, ventaja predictiva o rentabilidad; tampoco son comparables
directamente con las métricas agregadas del histórico. No se eligió ningún parámetro con
ellas ni con el test anterior. Beneficio realizado de trading: desconocido/null.
Política: NO OPERAR; órdenes enviadas: cero. Cero operaciones no demuestra rentabilidad.

reports/prospective-audit.json verifica cadena, hashes de archivos, vectores y 42 referencias
por predicción; emisión y confirmación antes del plazo; margen de reloj; resultados recibidos
después de cada pronóstico. Cabeza del diario:
23df777da88152dbc8e17d2e4bb161c080444bb2fd0922146ee82b9113d64a60.
SHA256 de journal.jsonl:
31ab7bd53fb6f839cd3c10a611ae8fdc7e07ed565aecd55fad702b8867311386.

El primer intento real encontró un error de máscara pandas/ndarray antes de registrar
pronósticos; se corrigió y probó. También quedó registrado market_transport_error:
se conservó como fallo, sin fallback. Las correcciones posteriores añadieron prevalidación
de autenticidad antes de escribir, fechas desconocidas explícitas cuando faltan barras y
renovación diaria del calendario; la suite final corresponde a esas correcciones.

## Pruebas de software

| Evidencia guardada | Casos distintos aprobados |
| --- | ---: |
| software-tests-final.txt más regresión del planificador: observación y HTTP | 48 |
| ui-render-tests.txt: DOM artificial, sin navegador ni red | 7 |
| legacy-dashboard-tests.txt: compatibilidad del panel | 25 |
| legacy-http-tests.txt más legacy-http-failed-case-retry.txt | 9 |
| Total distinto en esta etapa | 89 |

En la revisión final se reprodujo ValueError: second must be in 0..59 con un
reloj de proveedor desfasado -3600 segundos: el planificador calculaba un segundo
inválido. Se acotó su espera sin cambiar el bloqueo de pronósticos por reloj no
verificado. La regresión nueva y las ocho pruebas HTTP afectadas pasaron (9/9),
sin red externa. Se conserva clock-scheduler-before-fix.txt y after-fix.txt.
Esto añade un caso distinto a los 47 anteriores; los ocho HTTP repetidos no se suman.

La primera ejecución HTTP aprobó ocho de nueve y el noveno terminó con:
ConnectionAbortedError: [WinError 10053] Se ha anulado una conexión establecida por el software en su equipo host.
Se repitió únicamente test_orders_have_no_mutation_routes y pasó. Ese fallo de transporte
local no se ocultó ni se contabilizó dos veces. El registro anterior de 43 pruebas de
observación queda como antecedente, sustituido por la suite final de 47.

Cobertura: arranque pausado sin credenciales/red/diario; activación y pausa manuales; CSRF,
origen, sesión y Secure; un solo trabajador/escritor; caché compartida; falta de rutas de
órdenes/configuración; hashes/versiones; inferencia sin fit; barras cerradas y ventanas
consecutivas/SPY; disponibilidad/reloj/plazo durable; cancelación, deduplicación, reinicio,
cola corrupta, no mezcla de fixtures; etiquetas maduras/ausentes/resolución tardía;
revisiones inmutables, reglas diarias iguales a la fórmula anterior, ausencia de datos sin
fecha inventada, calendario y preservación del gráfico. La sintaxis JS fue comprobada.

Los fixtures sintéticos se usan exclusivamente para pruebas de software. No forman parte
de los 67 pronósticos auténticos. reports/software-validation.json conserva los hashes de
los registros y el recuento sin duplicados.

Las 282 pruebas de la entrega de investigación anterior **no se volvieron a ejecutar**.
Son comprobaciones de software, no 282 éxitos financieros. El test histórico permanece en
135662 ejemplos / 24 sesiones con una sola apertura registrada y cero operaciones; su
evidencia está en research/RESULTADOS.md. Los 89 casos de esta etapa comprueban funciones
y compatibilidad; no se suman a 282 como nuevas observaciones predictivas.

## Revisión visual pendiente

No hay aprobación visual de escritorio o celular ni capturas nuevas.
Computer Use se detuvo con el mensaje:

> Computer Use has been stopped for this turn because it could not determine the current browser URL on Windows with enough confidence to enforce policy.

Se detuvieron las interacciones y no se eludió el bloqueo. Las pruebas HTTP y los siete
casos de DOM artificial no son una revisión de navegador, diseño responsive o uso real
en teléfono. La vista previa QA loopback se cerró; no queda un servidor de producción
iniciado por esta entrega.

Para revisión manual posterior, abra el panel con la guía principal, verifique la URL
privada y compruebe en escritorio y celular: login, pestañas, score/probabilidades separados,
SPY como referencia, valores ausentes, caducidad, gráfico, desplazamiento, inicio y pausa.
No habilite órdenes para esta revisión.

## Preservación y archivos modificados

Se verificó y restauró el bundle previo antes de cambios. Los 280 archivos de barras/CSV
excluidos de Git se respaldaron independientemente con SHA256, 111133260 bytes.
La evidencia nueva también se respalda: 12 archivos, 2636467 bytes.
Los manifiestos están en reports/research-data-backup.json y observation-data-backup.json;
los originales permanecen conservados. No se incluyeron credenciales o autenticación.

reports/preservation-final.json confirma modelos/parámetros/fuente de investigación intactos,
una sola apertura del test histórico, 168 archivos de la fuente 47f3f93 verificados,
dashboard activo/históricos sin cambios y corrección local del gráfico preservada.
No se instalaron dependencias. No se ejecutaron main.py o run_bot.ps1, motor, tareas,
órdenes, consultas de cuenta ni cambios de cartera/SPY. El entorno operativo permanece intacto.

Cambios respecto de 47f3f93:

- observation/: cliente GET, inferencia congelada, calendario/reglas, diario, evaluación posterior,
  servicio pausado, CLI, pruebas y evidencia saneada.
- dashboard/__main__.py: opción explícita --observe-model y selección del servicio independiente.
- dashboard/static/index.html, app.js y app.css: vista Modelo, probabilidades separadas,
  estados y resultados; se conserva la corrección local del atributo hidden del SVG.
- .gitignore: exclusión de observation-data; observation/.gitattributes: bytes exactos de evidencia.
- OBSERVACION.md y DASHBOARD.md: instrucciones y enlace a esta etapa.

No se modifican los módulos de ejecución o la fuente research/predictive.
El bundle final y su verificación de restauración se guardan fuera del repositorio,
en la carpeta hermana respaldo. La restauración compara archivos, modelo/contrato,
parámetros y corrección SVG sin volver a entrenar o consultar mercado.

## Límites operativos

IEX es una fracción del mercado y puede omitir minutos; no hay cotizaciones bid/ask
observadas para validar spreads ni garantía de fill a las aperturas proxy.
Las respuestas pueden revisarse; se conserva la política de primera evidencia recibida.
Las métricas solo cubren los evaluados y pueden tener sesgo por datos ausentes.
La cuota es compartida, el reloj requiere sincronización y no existe vigilancia por segundo.
No se implementa rotación de almacenamiento, operación autónoma o salida adaptativa.
No se usa esta muestra para retocar umbrales o reentrenar.
