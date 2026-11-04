> Para el lanzador de la candidata y su futura activación, consulte [activacion_candidata.md](activacion_candidata.md). Las referencias al wrapper intacto corresponden a la etapa C2/C3 previa.

# C2/C3: autoridad transaccional de contabilidad paper

Base C5: `cfb35272be8ca3390dec880e578f0bd93cdc8dc9`. Esta entrega se prepara
en otra copia permanente. El proyecto original y la tarea programada no se
modifican. No se importa ni ejecuta main.py/run_bot.ps1 durante las pruebas.

## Elección y durabilidad

`logs/paper_accounting.sqlite3` es la única autoridad: contiene cartera validada,
órdenes e intenciones, resultados de ejecución, movimientos nuevos, intereses,
recibos de lotes, controles temporales, versiones de patrimonio y archivos
heredados completos con sus hashes/procedencia. `.paper-authority.json` conserva
el UUID de esa autoridad; ambos archivos son obligatorios. No hay fallback JSON
ni recreación automática si cualquiera falta o la base resulta inválida.

Se usa sqlite3 de la biblioteca estándar: una conexión por operación y cierre
explícito, `BEGIN IMMEDIATE`, journal `DELETE`, `synchronous=EXTRA`,
`foreign_keys=ON`, `busy_timeout=5000`. Al abrir se verifican formato,
application_id/user_version, quick_check, referencias, identidad, estado C1/C4,
pendiente/resultados/controles y hashes de archivos heredados. Se rechaza un
modo journal distinto, sin convertirlo automáticamente. No se usa WAL.

EXTRA añade protección al borrado del rollback journal donde el VFS la ofrece;
la durabilidad depende de SQLite, VFS, sistema de archivos y almacenamiento.
No equivale a una prueba física de pérdida de alimentación. Véanse las fuentes
primarias: [synchronous](https://sqlite.org/pragma.html#pragma_synchronous),
[rollback y recuperación](https://sqlite.org/lockingv3.html),
[API de respaldo](https://sqlite.org/backup.html).

Se conserva C5 antes de leer/decidir, hasta terminar proyecciones: archivo
`.paper-accounting.lock`, ruta canónica, exclusión del SO e hilos, reentrada
del mismo hilo y plazo predeterminado de 5 s. `Libro` exige contexto; importación,
respaldo y restauración lo adquieren. El mutex `Global\TradingBotPaperMutex`
lo sigue adquiriendo/liberando exclusivamente el padre PowerShell; Python
adquiere el bloqueo del directorio. El hijo no espera el mutex de su padre.
No se modifica run_bot.ps1 ni se coordinan escritores antiguos que ignoren C5.

## Confirmación de órdenes e identidad

`crear_orden` confirma primero intención y pendiente en SQLite. La intención
incluye ticker, semana, señal, exposición y política de fracciones. El ID
predeterminado UUID5 usa UUID de cartera + semana + ticker; puede suministrarse
otro ID no vacío. La primera `creada_en` se conserva; una repetición no modifica
esa fecha. Una intención incompatible bajo el mismo ID produce conflicto.
Solo puede existir una pendiente; una semana ya procesada no admite otro ID.
Una cancelación no reabre su identidad al repetir la creación.

`confirmar_orden` consulta ID/intención/resultado **antes** de validar una nueva
cotización o calcular ajuste. Si ya está confirmada devuelve el resultado
almacenado; cambiar precio/fecha/objetivo de un reintento no genera otro ajuste.
Un ticker o intención incompatibles producen conflicto. Si sigue pendiente,
calcula desde el estado autoritativo e intención persistida y confirma juntos:

- Efectivo, posiciones y metadato de ejecución.
- Movimiento con cantidad, precio y comisión, si la acción lo genera.
- Semana y exposición procesadas.
- Resultado e identidad de la orden cerrada y pendiente eliminada.

El cálculo puro extraído en trade_math conserva las reglas previas: comisión
0.0005, compra limitada por efectivo con truncado a cuatro decimales, venta
redondeada a cuatro, tolerancia de acciones 0.0001, efectivo menor a 0.01 a cero
y saldo final redondeado a ocho. Se conservan también los casos heredados de
compra con cantidad cero y polvo. MANTENER cierra y marca la orden, persiste su
resultado repetible y no crea un trade. No se cambió risk_manager ni estrategia.

## Confirmación de intereses

La clave es la fecha de devengo dentro de la base/UUID de cartera. Se almacenan
fecha de tasa, IRX, tasa diaria e importes. Se valida la fórmula IRX/100/252 y
se rechaza tasa futura. Se conserva el proveedor/calendario original: primera
acreditación con la última tasa completa y recuperación según sesiones SPY con
la tasa anterior proporcionada por market_data. Ese módulo no se modifica.

Un lote recupera todos sus días en una transacción. Para cada día se calcula
`interes = cash * tasa_diaria` y se encadena el saldo sin redondeos intermedios;
solo se redondea a ocho al final, como antes. Se confirman juntos registros,
saldo final, última fecha y recibo del lote. Una interrupción no confirma un
prefijo del lote, por lo que no introduce nuevos puntos de redondeo al recuperar.

El ID de lote predeterminado es el hash de solicitudes ordenadas. Repetirlo
devuelve su resultado original. Otro lote que incluya fechas ya acreditadas
las comprueba y omite, sin sumar saldo otra vez. Fecha repetida con tasa,
fecha de tasa o importe explícito diferente genera conflicto. Las solicitudes
aceptan importes opcionales para comprobarlos, nunca como saldos libres.
Fechas duplicadas, desordenadas o regresivas sin registro verificable se rechazan.

## Adaptadores, errores y representaciones derivadas

paper_engine.cargar_estado conserva firma pero exige una autoridad existente;
el parámetro de capital ya no inicializa. La instalación vacía requiere una
llamada explícita a `Libro.inicializar`, y los datos heredados requieren importar.
guardar_estado solo valida igualdad con la autoridad y genera la representación;
rechaza cambios libres al diccionario. Las funciones registrar_trade/interes
aisladas rechazan llamadas: escribir una fila por separado no confirma dinero.
Los mutadores conservan las guardas C5 de origen del diccionario y lo actualizan
desde SQLite al terminar. Una valoración persistible también exige igualdad
con la autoridad. Las API JSON heredadas rechazan un directorio con DB/marker.

main.procesar_orden_pendiente consulta identidad antes de cotizar y utiliza la
confirmación única; se retiraron sus escrituras separadas de marca y eliminación.
Las incoherencias no se resuelven eliminando pendientes silenciosamente. main
mantiene EJECUTAR_PAPER y el decorador C5. Solo se inspeccionó su AST y se probó
el componente extraído con cotizaciones simuladas, sin arrancar el programa.

JSON, trades/intereses CSV y equity CSV son proyecciones; no forman una
transacción multiarquivo. Los lectores del motor, reportes y el escritor de
patrimonio adquieren/verifican C5 y regeneran pendientes antes de consumir.
Se compara el contenido real con lo esperado, además de registrar revisión/hashes,
por lo que también se detectan alteraciones posteriores al último acuse.
Un fallo de regeneración impide continuar el consumo. Un lector externo que
abra CSV sin estos adaptadores todavía puede observar una generación incompleta.

Cada archivo se reemplaza desde un temporal del mismo directorio, sincronizado
y verificado. El JSON usa el validador C1/C4 y conserva `.json.bak` válido.
Si su cache está corrupta, se archivan esos bytes como `.corrupt-<SHA256>` y
se regenera desde SQLite; el corrupto nunca sustituye un backup JSON válido.
Esto no restaura una cartera anterior: SQLite tiene el saldo vigente y es
imprescindible para recuperar. `.json.bak` no es un respaldo de la autoridad.

Un fallo exportando después de commit produce ProyeccionPendienteError con
`resultado_confirmado`. No se comunica éxito completo ni se deshace la operación
confirmada; se aborta el ciclo y se reintenta por la misma identidad. Un fallo
de commit puede dejar incierto el resultado para el llamador: consultar esa
identidad desde otra conexión/proceso antes de decidir, nunca inventar otra.

Patrimonio conserva el algoritmo existente: prepara/backfillea bajo C5 y adopta
sus filas en versiones SQLite. Una interrupción antes de esa adopción pierde
solo la observación aún no confirmada; la cache se regenera y puede recomputarse.
La adopción no borra fechas existentes; guarda versiones sin reparar snapshots
heredados. Métricas y backtests mantienen sus fórmulas y archivos de código.

## Importación explícita y verificable

No se ejecutó sobre el original ni sobre los logs conservados de C1/C4/C5/C2C3.
Solo pruebas sintéticas. API, desde código de mantenimiento revisado que no
importe entradas del bot:

```python
from execution.legacy_import import importar_heredado
receipt = importar_heredado(origen_logs_capturados, destino_nuevo, capital_inicial=10000)
```

El destino debe ser independiente, vacío y nuevo. El origen debe ser una copia
inmutable de una captura hecha sin escritores: doble lectura y hashes detectan
cambios durante la importación, pero no demuestran consistencia de una captura
tomada mientras el bot escribía ni detectan un cambio seguido de reversión.

Se exigen esquemas CSV conocidos, JSON estricto, números/fechas válidos,
identidades de efectivo, posiciones, comisiones e intereses. Se verifica una
secuencia única de continuidad de cash entre trades e intereses. Las diferencias
de ocho decimales admiten solo la tolerancia de redondeo documentada en código.
Duplicados, controles sin soporte, saldo/posiciones inconciliables, múltiples
secuencias posibles, columnas desconocidas o una pendiente posiblemente ya
ejecutada bloquean la importación antes de crear autoridad. No se infieren
ejecuciones heredadas ni se inventa su relación con semanas.

Los cuatro archivos existentes se archivan byte a byte dentro de legacy_files,
con SHA256; el recibo conserva ruta, fingerprint, UUID, conteos, avisos y controles
sin vínculo. Trades/intereses conservan sus bytes como prefijo de proyección;
patrimonio permanece exacto mientras no haya observaciones nuevas. Las versiones
heredadas completas permanecen archivadas incluso si luego se actualiza un día.
Un backfill sin señal conocida puede conservar régimen/exposición objetivo
vacíos, como antes; los campos de valoración no admiten vacío/no finitos.

Se detectan y registran diferencias temporales de cash snapshot/interés; no se
corrigen. Las seis diferencias del diagnóstico anterior siguen sin modificarse
y esta entrega no presume que esa captura real sea importable actualmente.
Repetir exactamente la misma captura/capital devuelve el recibo original y no
reinicia saldos, incluso si después hubo movimientos. Otro fingerprint se rechaza.

Si la importación cae después del commit y antes de publicar el marker, la carga
normal se bloquea. Repetir **explícitamente** la importación de igual fingerprint
completa su activación sin duplicar. Una creación incompleta antes del commit
se conserva como evidencia y bloquea recreación: conservarla y repetir en otro
destino desde la captura verificada, no borrarla para que el bot se inicialice.

## Respaldo y recuperación de datos

El respaldo de código Git/bundle no sustituye al respaldo financiero posterior.
Para la autoridad utilizar la API, que adquiere C5, limita el trabajo a 10 s,
comprueba integrity_check, sincroniza y publica el manifiesto al terminar:

```python
from execution.ledger_backup import respaldar, restaurar_a_nuevo
manifest = respaldar(logs_activos, destino_backup_nuevo)
info = restaurar_a_nuevo(destino_backup_nuevo, destino_restauracion_nuevo)
```

El backup incluye `paper_accounting.sqlite3`, `.paper-authority.json` y
`backup-manifest.json` con hashes de los dos anteriores. Todas las identidades,
recibos, movimientos y procedencia heredada están dentro de la DB. Los cuatro
JSON/CSV se regeneran en la restauración. Guardar además por separado código,
configuración, logs diagnósticos y evidencias de caches corruptas si se desean
conservar para auditoría. Ni lockfile ni .json.bak sustituyen los archivos de DB.

No copiar a mano una base abierta. Si se realiza una captura forense tras una
interrupción, conservar DB, marker y cualquier `paper_accounting.sqlite3-journal`
junto con sus rutas/nombres; no eliminar el journal pendiente. SQLite recupera
ese journal al abrir. Después obtener un respaldo validado mediante la API.
Con DELETE no se esperan WAL/SHM; si aparecen, conservar también esos archivos
y bloquear la instalación hasta revisar el modo, sin descartarlos ni convertirlo.

La restauración verifica hashes y autoridad, solo escribe en un directorio nuevo
y regenera derivados. Una restauración no promueve ese destino sobre la cartera
activa ni acredita que sea el backup más reciente. Comparar UUID, resultados,
controles, saldos y movimientos con toda evidencia posterior antes de promover.
Si faltan archivos o hay corrupción no reparable, bloquear y recuperar bajo
revisión explícita; no reconstruir balances ni volver al JSON automáticamente.

## Instalación acumulada futura y reversión

Fuera de esta tarea; el original no recibió ninguna etapa. Se entregan diff C5,
diff acumulado desde la base original y sus versiones solo de runtime. Aplicar
la implementación completa C1/C4+C5+C2/C3, no solo el último parche sobre el
original. La lista runtime exacta consta en el manifiesto de entrega.

1. Obtener autorización para una ventana sin escritores y para administrar la
   tarea. Registrar/exportar su configuración; evitar nuevos inicios y esperar
   a que no quede ningún proceso antiguo. No mezclar versiones de escritores.
2. Capturar de nuevo código y cuatro registros, verificar hashes y respaldo
   recuperable. Comparar originales con la base del diff acumulado; si cambiaron,
   rebasar/revisar en otra copia y repetir pruebas antes de tocar producción.
3. Revisar/aplicar el conjunto runtime en una copia candidata. Importar una
   captura contable estable a otro directorio nuevo; comprobar recibo, bytes
   heredados, posiciones, cash, pendientes, controles y avisos. Cualquier
   ambigüedad detiene la instalación; no corregir históricos para hacerla pasar.
4. Respaldar/restaurar esa autoridad a un tercer directorio y conciliarlo. Preparar
   juntos código y datos migrados de esa captura actual, sin sobrescribir la
   carpeta original ni usar los logs de esta entrega. Cambiar la ubicación de la
   tarea al candidato solo con autorización posterior y conservando su wrapper.
5. Comprobar estáticamente rutas, modo paper, esquema, consumidores, hashes y
   tarea. Las pruebas de mantenimiento no arrancan el bot. La reanudación de la
   tarea y primera ejecución requieren la autorización correspondiente.

**Antes de usar SQLite:** si aún no se han registrado nuevos movimientos,
intereses, órdenes ni controles tras la importación, comprobar esa condición
contra el recibo/revisión y conservar todo. En ventana sin escritores puede
volverse a la ubicación/code anterior y captura heredada exacta que originó
la migración, después de verificar igualdad financiera. No borrar la autoridad
rechazada ni aplicar un parche inverso mientras exista otro escritor.

**Después de registrar eventos nuevos:** NO restaurar esa captura antigua ni
revertir solamente código. Preservar DB/marker/journal y obtener respaldo API
verificado; mantener el candidato detenido ante fallo y preferir corrección
hacia delante conservando identidades/recibos. Si se exige volver a C5/original,
hará falta otra tarea autorizada: conversión auditada del estado vigente y TODOS
los movimientos/controles posteriores, conciliación y pruebas en copia, además
de conservar la DB/IDs como evidencia. Esta entrega no implementa un downgrade
seguro a CSV ni autoriza perder garantías de idempotencia. Un parche inverso
solo es referencia de código y no procedimiento de reversión de datos.

## Pruebas y límites

El runner conserva las 55 pruebas anteriores y añade escenarios C2/C3. Se
adaptan fixtures de integración para inicializar explícitamente SQLite; las API
JSON C1 se siguen probando solas. El motor ya no admite que cargar cree capital
ni guardar altere saldos libres: es un cambio de contrato necesario por la única
autoridad. La comprobación de C5 antes del backfill ocurre ahora también en su
adaptador de proyección. No se debilitan exclusión, estado obsoleto, no creación
con históricos, validación, escrituras atómicas ni conservación del backup.

Datos sintéticos, cotizaciones/tasas simuladas, directorios temporales y procesos
independientes usan señales GO/EXIT y máximos de espera. Se inyectan fallos antes,
dentro y después del commit, antes de responder y en exportación. Se verifican
desde proceso nuevo saldos, acciones, comisión, cantidades, conteos y controles.
Se prueban simultaneidad, conflictos, lotes sin redondeo intermedio, interrupción
forzada, importación repetida, respaldo/restauración y caches incompletas.

El aislamiento permite solo el auxiliar exacto, sin nietos ni red, con rutas y
entorno acotados; se auditan también conexiones sqlite3 antes de acceso nativo.
Es una defensa de las pruebas, no una sandbox general para código hostil.
No se instalaron paquetes. Solo se ejecutó contabilidad local y los componentes
de IO, nunca main/run_bot ni datos de mercado. La suite completa se reproduce:

```powershell
$work = (Get-Location).Path
$sandbox = Join-Path $env:TEMP ('trading-bot-c23-tests-' + [guid]::NewGuid())
& 'C:\Users\jmns2\AppData\Local\Programs\Python\Python313\python.exe' -I -B tests/run_isolated_tests.py $work $sandbox
```

Las pruebas corresponden a Windows local/Python 3.13.15; no hubo corte físico
de alimentación, fallo real de disco, volumen de red, consulta de mercados ni
ensayo completo con pandas/yfinance reales. Se conservaron cálculos originales
de reportes/backtests y no se repararon diferencias históricas ni calendario.
Las copias con la misma identidad de cartera no deben ponerse activas a la vez:
C5 coordina un directorio, no dos ramas independientes en directorios distintos.

## Correccion de precision heredada (2026-11-04)

La fila de 2026-09-24 almacena `0.0001598412649972`: 16 posiciones
decimales. El calculo binario IRX/100/252 es `0.00015984126499720983`.
La representacion fija `format(calculada, ".16f")` produce exactamente el
valor almacenado. Esto acredita compatibilidad de representacion; no acredita
que el productor original utilizara ese formato.

Se aceptan dos representaciones: igualdad binaria con la formula, o exactamente
el float de su formato decimal fijo a 16 posiciones (redondeo al par de Python).
La segunda opcion tiene error decimal maximo de 5e-17 unidades de tasa diaria,
mas la conversion habitual decimal a binary64 (hasta media ULP). Se rechaza
redondear una tasa positiva a cero. No se usa isclose ni una tolerancia relativa
o monetaria. Los floats vecinos, otros redondeos y cambios materiales se rechazan.

Esta excepcion se limita a la importacion explicita y a fechas con legacy=1 ya
persistidas. Las acreditaciones nuevas exigen igualdad exacta. request guarda
la tasa diaria calculada para reconocer ambos reintentos bajo la misma identidad
y el mismo hash de lote; data guarda la tasa e importes originales. legacy_files
conserva todos los bytes/hashes. IRX y ambas fechas permanecen exactos, y los
importes explicitos de reintentos se comparan exactamente, incluso a una ULP.
No se recalculan ni reemplazan intereses, saldos, posiciones ni snapshots.
Las validaciones de conciliacion financiera de la importacion no se modifican.

Los temporales de bytes y JSON usan prefijos constantes .pa- y .ps- en el
directorio destino. Se conserva flush/fsync, lectura de verificacion, cierre
previo y os.replace en el mismo sistema de archivos. La evidencia conserva su
nombre completo .corrupt-SHA256; un fallo al archivarla impide reemplazar la cache.
El respaldo JSON valido permanece intacto al recuperar una cache corrupta.
Esto elimina la amplificacion del nombre temporal que produjo 265 caracteres;
no promete soporte de rutas destino que el propio SO no pueda abrir.

La guarda de instalacion nueva reconoce los prefijos cortos .pa- y .ps- y los
previos basados en el nombre JSON. Un huerfano sigue bloqueando la recreacion
de capital; no se borra ni se ignora como consecuencia del nuevo nombre.

## Reproduccion del ensayo corregido

En un proceso nuevo por comando, con destinos inexistentes dentro de la nueva
entrega (nunca los logs activos):

```powershell
$work = 'RUTA_A_LA_NUEVA_COPIA\worktree'
$out = 'RUTA_A_LA_NUEVA_COPIA\validacion'
$py = 'C:\Users\jmns2\AppData\Local\Programs\Python\Python313\python.exe'
$pandasPy = 'C:\Users\jmns2\trading-bot\.venv\Scripts\python.exe'
& $py -I -B -X utf8 "$work\tests\run_isolated_tests.py" $work "$out\suite-nueva"
& $pandasPy -I -B -X utf8 "$work\tests\pandas_integration.py" $work "$out\pandas-nuevo"
& $py -I -B -X utf8 "$work\tests\rehearse_c23.py" $work 'CAPTURA_CONSERVADA\logs' "$out\ensayo-nuevo"
```

La suite stdlib conserva las 94 pruebas previas y agrega 12 regresiones. La
integracion separada usa pandas real ya instalado, tres pruebas con posiciones,
comisiones e intereses sinteticos, snapshots y backfill, lectores de los tres
reportes, metricas, reparacion de caches y fallo de reparacion. Un proveedor
simulado sustituye data.market_data antes de importar los adaptadores; no se
carga yfinance. El auditor bloquea red, otros procesos y escrituras fuera del
directorio nuevo. El ensayo guarda resultado.json, entrada-copia, autoridades
importada/restaurada y backups API. La continuidad con un movimiento sintetico
se ensaya en otra rama desechable; los snapshots heredados no se reparan.
