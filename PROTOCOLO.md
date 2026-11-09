# Protocolo prospectivo de diez sesiones

Entrega independiente:
C:\Users\jmns2\Documents\Codex\2026-11-09\trading-bot-prospective-protocol-v1\repositorio.

El registro está en [protocols/xnys-20261110-20261123-v1-r2.json](protocols/xnys-20261110-20261123-v1-r2.json).
Se entrega **registrado y sin activar**. La revisi?n final r2 corrige solo el formato del informe; el registro inicial se conserva como antecedente sin activar, con el mismo dise?o y ventana. Esta implementación no sustituye ni reinicia el
dashboard que está ejecutándose en la entrega b90f9de. No envía órdenes.
El 9 de noviembre y todos los resultados ya consultados son antecedentes exploratorios;
no se incorporan como sesiones nuevas ni se usan para cambiar pesos, calibradores o umbrales.

## Ventana fija XNYS

| Sesión | Fecha |
| --- | --- |
| 1 | 2026-11-10 |
| 2 | 2026-11-11 |
| 3 | 2026-11-12 |
| 4 | 2026-11-13 |
| 5 | 2026-11-16 |
| 6 | 2026-11-17 |
| 7 | 2026-11-18 |
| 8 | 2026-11-19 |
| 9 | 2026-11-20 |
| 10 | 2026-11-23 |

Calendario XNYS de exchange-calendars 4.13.2. En estas fechas la sesión es 14:30–21:00 UTC,
08:30–15:00 de Ciudad de México. El 11 de noviembre sí es sesión bursátil XNYS.
Los cortes diarios pueden generarse desde las 21:15 UTC, 15:15 de Ciudad de México.
Si el proceso estaba cerrado, se generan en el siguiente inicio manual, indicando el corte
real disponible. No se simula que se publicó a la hora programada.

La ventana no se desplaza si se inicia tarde ni se prolonga por datos insuficientes o un
resultado desfavorable. Una sesión sin observación permanece explícitamente sin observación.
No se activa durante esta entrega; cualquier inicio posterior conservará estas mismas fechas.

## Qué queda congelado

Modelo MLP, escaladores, quince variables, calibración, elegibilidad de los 31 activos,
referencia SPY, costos y umbrales 1.01 de la entrega b90f9de. SPY no es una nueva compra.
Los hashes de modelo y frozen.json siguen siendo:

- 9a48f35926db02f190c5acb2df79ac661e00fca008e7ad5b961b238e6d1b8782
- b64de65d7a3f240f34402bad15f59953ddbbe1795c1c1d6d5d106f928c9fc3c4

El registro contiene fecha real de inscripción, calendario completo con aperturas/cierres,
contrato, configuración, hashes de código y artefactos, referencias y criterios de calidad.
No se reescribe al iniciar. La activación manual se guarda en un recibo distinto.
Cambiar o desplazar el registro, su referencia o el código fijado impide su uso; no se
actualizan hashes automáticamente para aceptar cambios.

La referencia constante procede de models['prior']['prior'] del artefacto congelado:
P(subida)=0.49465; P(neto positivo)=0.11152. Son las prevalencias de las 100000 filas
de entrenamiento usadas por esa referencia, sin calibrador posterior. Nunca se estiman
con esta ventana. El analizador original se conserva byte a byte y se reutiliza mediante
un adaptador de alcance por sesión; no se creó un motor predictivo distinto.

Objetivo principal: calidad de P(neto positivo), con Brier como puntuación principal y
log-loss de apoyo. Objetivo secundario: P(subida 5m), con ambas puntuaciones.
No se selecciona un modelo o una política según estas diez sesiones.

## Requisitos predeclarados de cobertura y calidad

Los criterios se fijan antes de observar esta ventana, sin usar sus resultados.
Son mínimos prácticos de disponibilidad, amplitud y puntualidad para este feed IEX:
no prueban representatividad, potencia estadística o rentabilidad.

La rejilla de cada sesión es exactamente la permitida por el modelo congelado:
primera señal a apertura +21 min; última a cierre −6 min, ambas incluidas.
En una sesión normal son **364 minutos ×31 activos =11284 pares activo/minuto**.
Los huecos no reducen ese denominador. Los trece no elegibles no se añaden o retiran
según sus resultados. El calendario ajusta la rejilla en cierres anticipados.

Una sesión cumple calidad descriptiva solo si cumple todo:

| Requisito | Mínimo/máximo |
| --- | --- |
| Minutos de rejilla con GET de minuto exitoso | ≥90%; al menos 328 de 364 |
| Pronósticos registrados válidos / todos los pares de rejilla | ≥30%; al menos 3386 de 11284 |
| Amplitud de activos con ≥20% de sus minutos registrados | ≥15 de los 31; al menos 73 señales por activo en sesión normal |
| Evaluados / registrados válidos | ≥90% al corte |
| Inválidos / todos los eventos de pronóstico | ≤1% |
| P95 de demora entre señal y emisión | ≤20000 ms |
| Margen mínimo del evento de confirmación al plazo | ≥2000 ms |
| Cadena, artefactos, barras, fechas y registro previo | Integridad completa |

La fase final informa cuántas de las diez sesiones cumplen; el mínimo contextual es ocho.
No se eliminan del acumulado las sesiones o filas que fallen calidad. Las métricas disponibles
se conservan como descriptivas, con sus denominadores. Si no hay observación, cobertura y
métricas quedan desconocidas; los recuentos cero significan únicamente que no hay registros
en el diario de esta entrega, nunca saldo, precisión o rentabilidad cero.

El acumulado publica tanto los scores por fila como la media de diferencias por sesión
con datos. La segunda usa únicamente sesiones con evaluados e indica cuántas contribuyen:
las sesiones ausentes no se imputan con diferencia cero. Todas siguen visibles en la tabla
de diez sesiones. No se calcula una tabla seleccionada por “sesiones favorables”.

## Consultar el protocolo sin activarlo

~~~powershell
$Repo = 'C:\Users\jmns2\Documents\Codex\2026-11-09\trading-bot-prospective-protocol-v1\repositorio'
$Entrega = Split-Path -Parent $Repo
$Python = 'C:\Users\jmns2\Documents\Codex\2026-11-08\trading-bot-predictive-research-v1\.venv-research\Scripts\python.exe'
$Protocolo = Join-Path $Repo 'protocols\xnys-20261110-20261123-v1-r2.json'
Set-Location -LiteralPath $Repo
& $Python -B -m observation.protocol show --protocol $Protocolo
~~~

Show no crea un recibo de activación, no abre el diario como escritor, no carga credenciales
y no descarga. Al entregar, no existen las carpetas reales observations o reports de esta
nueva entrega. Los ensayos se ejecutaron en temporales de software con reloj simulado.

## Inicio manual futuro, únicamente cuando el propietario lo decida

**No ejecute otra instancia mientras el panel actual ocupe 8787.** Esta entrega no lo termina
ni lo sustituye. El propietario deberá decidir por separado cuándo dejar libre ese puerto.
Si mantiene el panel anterior, este protocolo nuevo no habrá recogido observaciones y
registrará las sesiones correspondientes como ausentes de observación; no moverá la ventana.

~~~powershell
Get-NetTCPConnection -State Listen -LocalPort 8787 -ErrorAction SilentlyContinue
~~~

Solo cuando esté libre y se desee activar el protocolo, usar el mismo entorno de investigación
existente y los archivos locales de credenciales/autenticación, sin copiarlos ni mostrar sus valores:

~~~powershell
$Paper = 'C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-alpaca-paper-20261104\repositorio\config\alpaca-paper.local.json'
$Auth = 'C:\Users\jmns2\Documents\Codex\2026-11-05\trading-bot-dashboard-8c1cce6\repositorio\config\dashboard-auth.local.json'
& $Python -B -m dashboard serve --observe-model --prospective-protocol $Protocolo --paper-config $Paper --auth-file $Auth --model-run "$Repo\research\experiments\v1-iex-20261108" --observation-dir "$Entrega\observations" --protocol-state "$Entrega\reports" --port 8787 --origin 'https://chemaslap.tail76df7f.ts.net'
~~~

El argumento --prospective-protocol expresa la activación manual de este protocolo.
El recibo se crea solo después de validar autenticación y conseguir el puerto.
La consulta de mercado **arranca pausada**: hay que autenticarse y pulsar
**Iniciar actualización**. Antes de eso no se cargan claves Alpaca ni se inicia GET.

Se mantienen la contraseña previa y la URL privada HTTPS:
https://chemaslap.tail76df7f.ts.net, accesible desde el celular/PC autorizado por Tailscale.
No se cambia proxy, firewall, tareas o exposición de red. Con ese origen HTTPS, no inicie
sesión mediante HTTP: la cookie es Secure. Solo se escucha en 127.0.0.1.

El nuevo diario está en $Entrega\observations. Nunca se adopta el diario original
observation-data\live-observation. El primer inicio exige un directorio nuevo/vacío.
El bloqueo de proceso evita dos coordinadores sobre el mismo estado; el diario conserva
también su bloqueo de escritor. Una instancia que no consigue puerto no activa la ventana.

El trabajador ya existente realiza observación y generación. No se crean procesos, servicios,
tareas o arranque automático. Fuera de las diez fechas, y fuera de apertura hasta cierre+15 min,
este perfil no consulta mercado. No hay compras, ejecución o vigilancia por segundo.

## Informes y revisión de estados

Cada corte queda en $Entrega\reports\cuts\cut-... con:

- capture/: copia coherente íntegra del diario, respuestas archivadas, artefactos y hashes.
- registered_protocol.json: registro exacto utilizado.
- reports/sessions/AAAA-MM-DD/: informe Markdown, métricas, detalle por activo, estados,
  probabilidades por estado y sensibilidad a ausentes.
- reports/accumulated/: métricas acumuladas, por activo, tabla de las diez sesiones y
  diferencias con igual ponderación de las sesiones con evaluación.
- reports/analysis/: salidas del analizador reutilizado, incluida la auditoría completa.
- publication.json y MANIFEST.json: publicación, claves de deduplicación y hashes de archivos.

Se generan informes de sesiones cerradas desde cierre+15 min, incluso estando pausado el
mercado en el panel. Al siguiente inicio se recuperan los cierres pasados sin llamar a fetch.
El generador solo puntúa etiquetas ya guardadas; no calcula resultados nuevos para pendientes.
La observación, si el usuario la habilita, mantiene su recuperación normal de evidencia;
una resolución tardía registrada puede motivar una revisión posterior, no reescribir un corte.

La huella relevante por sesión evita repetir un informe idéntico al consultar o reiniciar.
Un cambio real de estado/resultado crea otro corte inmutable; una sesión sin cambios no se
vuelve a publicar como informe independiente al cerrar otra. Las revisiones se espacian
al menos quince minutos; el primer informe de una nueva sesión no espera ese intervalo.
Un cierre interrumpido puede dejar incomplete-...; no se considera publicado ni se repara.
El siguiente inicio vuelve a intentar el trabajo pendiente.

La pantalla Modelo muestra avance, sesiones incompletas, pendientes, ausentes, inválidos,
resoluciones tardías y cobertura. Los guiones no son ceros. Si hay un error de informe,
se conserva la fuente y se muestra pendiente/error. La ruta de archivos se consulta localmente;
no se añade un endpoint de descarga de archivos privados.

Con el servidor cerrado y un protocolo previamente activado, puede generar los pendientes
sin observación ni red:

~~~powershell
& $Python -B -m observation.protocol reports --protocol $Protocolo
~~~

Este comando rechaza un protocolo no activado y otra instancia con el bloqueo ocupado.
No lo use para duplicar el coordinador del servidor que ya está funcionando.

Para reproducir un corte ya publicado, seleccione su ruta exacta y una salida NUEVA:

~~~powershell
$Corte = (Get-ChildItem -LiteralPath (Join-Path $Entrega 'reports\cuts') -Directory | Sort-Object Name | Select-Object -Last 1).FullName
if (-not $Corte) { throw 'Todavia no existen cortes publicados.' }
$Salida = Join-Path $Entrega ('reproduccion-' + [guid]::NewGuid().ToString('N').Substring(0,8))
& $Python -B -m observation.protocol reproduce --cut $Corte --output $Salida
~~~

Reproduce verifica el manifiesto y trabaja solo con esa captura, sin activación, fuente,
credenciales, red, nuevas etiquetas o test histórico. No use un joblib de otra procedencia.

## Interpretación

Los objetivos se puntúan emparejados: MLP y constante TR usan exactamente los mismos IDs
evaluados en cada grupo. Se publican Brier, log-loss, diferencias, frecuencia y probabilidad
media. Evaluado no significa acertado. Los costos de spread, slippage y comisión y las
aperturas proxy conservan sus supuestos; no son fills ni ganancias de la cuenta.

Pendientes, ausentes, inválidos y resoluciones tardías se separan en todos los cortes.
La comparación de probabilidades por estado y los extremos de frecuencia de los ausentes
son diagnósticos, sin imputar etiquetas o suponer ausencia al azar. La calidad puede sesgar
qué activos/minutos llegan a evaluarse; no desaparece por aprobar umbrales operativos.

Se conservan solapamiento temporal y dependencia entre activos/mercado/SPY. Este protocolo
no calcula intervalos ni p-valores; diez sesiones no garantizan potencia. Cualquier
inferencia posterior requeriría un diseño que respete esa dependencia y una justificación
adicional, sin retocar esta ventana.

La conclusión admite **evidencia insuficiente**, incluso con algunas métricas favorables.
Una mejora probabilística no demuestra rentabilidad ni autoriza operaciones.
Política permanente de esta entrega: **NO OPERAR**.

[Pruebas, respaldos y límites](protocols/VALIDACION.md).
