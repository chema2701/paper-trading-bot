# Candidata acumulada y activación futura

Esta guía prepara una activación **paper**. No se ha ejecutado el bot, instalado
una cartera vigente ni administrado la tarea. La aprobación de esta preparación
no autoriza los pasos operativos siguientes. Las etapas C1/C4+C5+C2/C3 y sus
correcciones forman una sola candidata; no se aplican por separado al original.

## Rutas y estado de entrega

| Elemento | Ruta exacta |
|---|---|
| Entrega | `C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-candidata-20261104` |
| Código activable | `C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-candidata-20261104\candidata` |
| Repositorio de preparación, NO activable | `C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-candidata-20261104\repositorio` |
| Python existente | `C:\Users\jmns2\trading-bot\.venv\Scripts\python.exe` |
| Python base | `C:\Users\jmns2\AppData\Local\Programs\Python\Python313\python.exe` |
| Datos y derivados futuros | `C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-candidata-20261104\candidata\logs` |
| Autoridad futura | `C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-candidata-20261104\candidata\logs\paper_accounting.sqlite3` |
| Marker futuro | `C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-candidata-20261104\candidata\logs\.paper-authority.json` |
| Salida stdout/stderr | `C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-candidata-20261104\candidata\logs\runtime.log` |
| Cache y temporales de dependencias | `C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-candidata-20261104\candidata\logs\cache`, `logs\tmp` |
| Identidad aprobada de cartera | `C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-candidata-20261104\candidata\candidate-activation.json` |
| Evidencia y ensayos | `C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-candidata-20261104\evidencia` |
| Operaciones futuras | `C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-candidata-20261104\operaciones\<marca-UTC>` |
| Original conservado | `C:\Users\jmns2\trading-bot` |

La candidata se entrega **sin logs, sin JSON/CSV contables, sin SQLite y sin
candidate-activation.json**. Los saldos de octubre permanecen exclusivamente
en la historia Git/repositorio y evidencias anteriores; no se exportan.
El manifiesto runtime-manifest.json incluye commit, hashes de código, ubicación,
Python y versiones instaladas. Cambiar ubicación, intérprete, dependencias o
código requiere preparar y aprobar otro manifiesto; no hay búsqueda ni fallback
al proyecto original. El único uso previsto de una ruta del original es leer su
entorno Python existente. Conservar ese entorno disponible y sin actualizarlo
durante el cambio; no se instala ni clona otro entorno.

Python identificado: 3.13.15; SQLite 3.50.4; pandas 3.0.5, numpy 2.5.3,
yfinance 1.7.0, curl_cffi 0.16.3 y platformdirs según evidencia/python-identificado.json.
El lanzador verifica versiones y hashes del ejecutable, ejecutable base y
pyvenv.cfg. No valida criptográficamente cada archivo de cada dependencia.

## Tarea y escritores que coordinar

Se consultó en lectura `\Trading Bot Paper`, principal jmns2, inicio de sesión
Password, nivel Highest, habilitada/Ready. Acción actual:

- Ejecutable: `powershell.exe`.
- Argumentos: `-NoProfile -ExecutionPolicy Bypass -File "C:\Users\jmns2\trading-bot\run_bot.ps1"`.
- Directorio: `C:\Users\jmns2\trading-bot`.
- Política IgnoreNew, límite PT1H, StartWhenAvailable=True. Calendario semanal
  lunes-viernes, repetición PT1H durante PT8H, inicio configurado
  2026-09-22T07:40:00. La zona horaria y el calendario de estrategia no se cambian.

El XML observado está en evidencia/tarea-observada.xml. La consulta ordinaria de
tarea/procesos devolvió acceso denegado; el reintento elevado de solo lectura
funcionó. En esa instantánea no aparecieron procesos coincidentes. **Ready,
una consulta vacía y dos hashes iguales no acreditan una ventana sin escritores.**
La observación no reemplaza otra consulta durante la activación.

Coordinar también todas las tareas que invoquen cualquiera de las dos rutas,
powershell/pwsh, python/pythonw/py, ejecuciones manuales desde terminal/IDE,
notebooks y herramientas que invoquen paper_engine, order_manager, equity_tracker,
performance_tracker, legacy_import o ledger_backup. Reportes y backfill pueden
regenerar derivados; también son escritores. Una invocación relativa a main.py
o un proceso iniciado antes del cambio puede no mostrar toda su ruta en CIM.
Revisar terminales, sesiones, proceso padre y posibles tareas adicionales.
El código anterior no necesariamente coopera con C5. No basta adquirir el nuevo
lockfile ni el mutex para declararlo detenido.

## Acción propuesta, preparada sin aplicar

Conservar principal, credenciales, triggers, política IgnoreNew y resto de ajustes.
Cambiar solo la acción y directorio a:

- Ejecutable: `C:\windows\System32\WindowsPowerShell\v1.0\powershell.exe`.
- Argumentos: `-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-candidata-20261104\candidata\run_bot.ps1"`.
- Directorio: `C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-candidata-20261104\candidata`.

propuesta-tarea.json y propuesta-tarea.xml describen estos cambios. El XML no
contiene la contraseña del principal; conservar la credencial existente.
Actualizar la acción de la tarea existente con Set-ScheduledTask, sin registrar
una tarea nueva ni importar el XML completo por defecto. Si solicita credenciales
o rechaza el cambio, detener esa etapa y resolverlo con el usuario.

## 1. Ventana autorizada: inventario y exclusión de escritores

**Requiere autorización para coordinación de escritores.** Ejecutar los comandos
en PowerShell con permisos para consultar/administrar esa tarea, solo cuando el
usuario autorice esta etapa. No fueron ejecutados durante la preparación.

```powershell
$delivery = 'C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-candidata-20261104'
$candidate = 'C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-candidata-20261104\candidata'
$python = 'C:\Users\jmns2\trading-bot\.venv\Scripts\python.exe'
$original = 'C:\Users\jmns2\trading-bot'
$stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
$operationParent = Join-Path $delivery 'operaciones'
New-Item -ItemType Directory -Path $operationParent -Force | Out-Null
$windowDir = Join-Path $operationParent ($stamp + '-ventana')
New-Item -ItemType Directory -Path $windowDir -ErrorAction Stop | Out-Null

# Capturar configuración vigente ANTES de cambiarla.
$task = Get-ScheduledTask -TaskPath '\' -TaskName 'Trading Bot Paper' -ErrorAction Stop
Export-ScheduledTask -TaskPath '\' -TaskName 'Trading Bot Paper' |
    Set-Content -LiteralPath (Join-Path $windowDir 'tarea-antes.xml') -Encoding Unicode
$task | Select-Object TaskPath,TaskName,State |
    ConvertTo-Json | Set-Content (Join-Path $windowDir 'tarea-estado-antes.json') -Encoding UTF8

# Solo tras la autorización correspondiente.
Disable-ScheduledTask -TaskPath '\' -TaskName 'Trading Bot Paper' -ErrorAction Stop | Out-Null
Get-ScheduledTask -TaskPath '\' -TaskName 'Trading Bot Paper' |
    Select-Object TaskPath,TaskName,State

# Buscar también acciones sobre original/candidata en TODAS las tareas.
Get-ScheduledTask -ErrorAction Stop | Where-Object {
    ($_.Actions | Out-String) -match 'trading-bot|run_bot'
} | Select-Object TaskPath,TaskName,State,Actions | Format-List

# Inventario para revisión humana: excluir únicamente esta consulta.
$writers = @(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object {
    $_.ProcessId -ne $PID -and $_.Name -match '^(python.*|py|powershell|pwsh)\.exe$' -and
    $_.CommandLine -match 'trading-bot|main\.py|equity_tracker|performance_tracker|paper_engine|legacy_import|ledger_backup'
} | Select-Object ProcessId,ParentProcessId,Name,ExecutablePath,CommandLine)
$writers | ConvertTo-Json -Depth 4 |
    Set-Content -LiteralPath (Join-Path $windowDir 'procesos.json') -Encoding UTF8
$writers | Format-List
```

Esperar que termine cualquier instancia anterior y cerrar/coordinar escritores
manuales con sus operadores. No terminar procesos por fuerza como paso rutinario.
Si no puede demostrarse que no quedan escritores, detener el cambio. Repetir el
inventario y verificar que la tarea permanece deshabilitada. Mantener esta ventana
durante captura, migración, instalación, respaldo y verificación.
El bot original y sus logs permanecen en su lugar; nunca se sobreescriben.

Copiar deployment/ventana.example.json de la candidata a $windowDir/ventana.json y rellenarlo con
autorización concreta, operador, hora UTC y evidencia recién obtenida. Sus tres
booleanos se entregan false. Cambiarlos a true solo documenta la verificación
operativa realizada; la herramienta no puede demostrar por sí sola su veracidad.
Actualizar proceso/hora antes de instalar. La igualdad de hashes solo detecta
algunos cambios de captura, no ausencia de escritores.

## 2. Captura definitiva, conciliación e importación

Primero verificar hashes del paquete con artefactos-sha256.csv y volver a comparar
los archivos del original con evidencia/comparacion-original.json. Si cambió código,
revisar en otra copia antes de proseguir. Si apareció SQLite/marker en el original,
detener la migración heredada y revisar cuál es la autoridad vigente; no importar
sus CSV como si siguieran siendo fuente contable.

Verificación concreta del paquete y del código original, antes de capturar:

```powershell
Import-Csv -LiteralPath (Join-Path $delivery 'artefactos-sha256.csv') | ForEach-Object {
    $item = Join-Path $delivery $_.Path
    if ((Get-FileHash -LiteralPath $item -Algorithm SHA256).Hash -ine $_.SHA256) {
        throw "Artefacto cambiado: $item"
    }
}
$baseline = Get-Content -Raw -LiteralPath (Join-Path $delivery 'evidencia\comparacion-original.json') | ConvertFrom-Json
foreach ($item in $baseline) {
    $path = Join-Path $original $item.path
    if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ine $item.current_sha256) {
        throw "Código original cambió: $path"
    }
}
# Revisar además archivos nuevos/ausentes contra evidencia/inventario-codigo-original.json.
```

**Requiere autorización de captura/migración definitiva en copias, dentro de la
ventana anterior.** La operación usa el capital inicial contractual de 10000;
no infiere otro capital de snapshots. Si la cartera requiere otro origen de capital,
detener y revisar en otra tarea; no ajustar saldos.

```powershell
$evidence = Join-Path $windowDir 'ventana.json'
$operation = Join-Path $operationParent ($stamp + '-migracion')
# $operation debe ser inexistente; conservar los intentos fallidos y usar otro nombre.
& $python -I -B -X utf8 "$candidate\deployment\migrate.py" stage `
    --source "$original\logs" --destination $operation --window-evidence $evidence
if ($LASTEXITCODE -ne 0) { throw 'Captura/migración rechazada; conservar evidencia y detener.' }
Get-Content -LiteralPath "$operation\migracion-verificada.json"
```

La herramienta exige cuatro archivos presentes, copia y sincroniza sus bytes en
captura/, valida esquemas, concilia efectivo y posiciones, verifica fórmulas,
controles y snapshots, e importa a importado/. Conserva los cuatro BLOB históricos
con sus hashes; no convierte trades históricos en órdenes confirmadas inventadas.
Si existe pendiente válida, conserva sus valores y genera su identidad estable
cuando falta; lo documenta el recibo. Conserva discrepancias temporales de snapshots.

Repite la importación y compara todas las tablas; obtiene backup-api/ mediante
Connection.backup y restaura a restaurado/ mediante la API existente. Compara estado,
UUID, fingerprint, recibos, controles, órdenes, movimientos, intereses, equity y
bytes. migracion-verificada.json fija el hash lógico y la procedencia.
Ante error no fuerza la importación, no elimina el intento ni corrige históricos.

## 3. Instalación de esa autoridad en la candidata

**Requiere autorización de instalación y migración a la ubicación candidata.**
Actualizar evidencia de escritores y confirmar que la tarea sigue deshabilitada.
Revisar y aprobar el resultado anterior, especialmente pendientes y diferencias
temporales. Esta etapa no modifica el original ni ejecuta el bot.

```powershell
& $python -I -B -X utf8 "$candidate\deployment\migrate.py" install `
    --operation $operation --window-evidence $evidence
if ($LASTEXITCODE -ne 0) { throw 'Instalación incompleta/rechazada; conservar todo y detener.' }

& $python -I -B -X utf8 "$candidate\deployment\preflight.py" check `
    "$candidate\runtime-manifest.json" "$candidate\candidate-activation.json"
if ($LASTEXITCODE -ne 0) { throw 'Preflight rechazado; no cambiar ni reanudar la tarea.' }
```

install vuelve a comprobar que la captura siga correspondiendo al original,
restaura el backup a logs/ **inexistente**, compara el estado y escribe una
vinculación nueva de release/UUID/fingerprint. No sobreescribe un logs ni una
activación existente. Si cae a mitad, se preserva ese destino; no borrar los
archivos para reintentar a ciegas. Preparar otro destino/candidata con revisión.

El preflight verifica manifiesto, modo paper por AST, intérprete, rutas regulares
sin symlinks/junctions y autoridad completa sin fallback JSON. El bloqueo Python
puede crear el lockfile o permitir recuperación normal del journal SQLite; no
acredita intereses ni ejecuta main ni regenera la cartera desde CSV.

## 4. Cambiar acción de la tarea, manteniéndola deshabilitada

**Requiere autorización específica para cambiar la tarea.** Revalidar acción vigente
contra el XML de la ventana; si cambió externamente, detener y revisar.
Los siguientes comandos están preparados, no aplicados:

```powershell
$action = New-ScheduledTaskAction `
    -Execute 'C:\windows\System32\WindowsPowerShell\v1.0\powershell.exe' `
    -Argument ('-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $candidate + '\run_bot.ps1"') `
    -WorkingDirectory $candidate
Set-ScheduledTask -TaskPath '\' -TaskName 'Trading Bot Paper' -Action $action -ErrorAction Stop | Out-Null

# Comprobar que SIGUE DESHABILITADA y que solo cambió la acción.
Get-ScheduledTask -TaskPath '\' -TaskName 'Trading Bot Paper' |
    Select-Object TaskPath,TaskName,State,Actions,Principal,Triggers,Settings | Format-List
Export-ScheduledTask -TaskPath '\' -TaskName 'Trading Bot Paper' |
    Set-Content -LiteralPath (Join-Path $windowDir 'tarea-candidata.xml') -Encoding Unicode
```

Comparar acciones, directorio, principal y triggers con propuesta-tarea.json y
el XML original. Conservar credenciales y resto de ajustes; no registrar otra
tarea ni activar catch-up durante la preparación.

## 5. Primera ejecución y reanudación, autorizaciones separadas

**Primera ejecución:** requiere autorización explícita. Se recomienda una ejecución
manual controlada de la acción exacta mientras la tarea permanece deshabilitada:

```powershell
& 'C:\windows\System32\WindowsPowerShell\v1.0\powershell.exe' `
    -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$candidate\run_bot.ps1"
$firstExit = $LASTEXITCODE
if ($firstExit -ne 0) { throw "Primera ejecución falló: $firstExit; conservar autoridad y revisar." }
Get-Content -LiteralPath "$candidate\logs\runtime.log" -Tail 100
& $python -I -B -X utf8 "$candidate\deployment\preflight.py" check `
    "$candidate\runtime-manifest.json" "$candidate\candidate-activation.json"
if ($LASTEXITCODE -ne 0) { throw 'Autoridad posterior inválida; no reanudar.' }
```

Revisar IDs, cash, posiciones, controles y movimientos nuevos contra el recibo
de migración. No asumir que exit 0 acredita que había señal o una operación.
Respaldar por API la autoridad posterior a otro destino nuevo antes de cerrar
la revisión. Puede ejecutar la estrategia, consultar mercados y registrar
movimientos paper; por eso este comando no se usa como prueba de mantenimiento.

**Reanudación:** requiere autorización para ciclos posteriores y el catch-up
existente. StartWhenAvailable=True puede disparar una ejecución al habilitar,
aunque el siguiente horario parezca lejano. Una vez aprobada esa posibilidad:

```powershell
Enable-ScheduledTask -TaskPath '\' -TaskName 'Trading Bot Paper' -ErrorAction Stop | Out-Null
Get-ScheduledTaskInfo -TaskPath '\' -TaskName 'Trading Bot Paper' |
    Select-Object LastRunTime,LastTaskResult,NextRunTime
```

No lanzar además una segunda instancia manual para comprobar la habilitación.
PowerShell mantiene Global\TradingBotPaperMutex durante preflight y Python.
El hijo solo adquiere el lock contable; no espera el mutex del padre.
Se drenan stdout/stderr simultáneamente. El padre libera/dispone recursos antes
de salir con el código de Python. Código 70: error del wrapper/preflight; 75:
otra instancia posee el mutex. Los fallos de Python se propagan sin convertirlos
en éxito. Los registros quedan en la ruta candidata; caches/temporales del hijo
usan logs/cache y logs/tmp, sin alterar variables de entorno globales.

## Condiciones para detener

Detener antes de instalar/reanudar si falta autorización, no se puede consultar
o coordinar un escritor, la tarea no está deshabilitada, hay cambios de código o
captura, aparecen DB/marker no previstos, faltan archivos, hay conciliación ambigua,
pendiente parcial, corrupción, UUID/fingerprint distinto, discrepancia lógica de
backup/restauración, ruta enlazada, dependencia/manifiesto cambiado, preflight no
cero, credenciales no disponibles o cambio inesperado de la tarea. Conservar todo.
Las diferencias temporales declaradas de snapshots no se reparan; revisar las
nuevas y decidir explícitamente antes de seguir.

## Reversión antes de eventos nuevos

Requiere nueva ventana autorizada sin escritores y respaldo de todo el intento.
La restauración heredada solo es elegible si TODAS las tablas de la candidata
siguen iguales a la migración, incluso órdenes, recibos, controles y equity:

```powershell
& $python -I -B -X utf8 "$candidate\deployment\migrate.py" rollback-eligibility --operation $operation
if ($LASTEXITCODE -ne 0) { throw 'Hay eventos nuevos; seguir reversión posterior, no volver al original.' }
```

Comprobar también que el original conserva exactamente la captura definitiva y
el código aprobado. Mantener candidata/datos intactos como evidencia. Con la tarea
deshabilitada y autorización de cambio, restaurar únicamente la acción anterior:

```powershell
$oldAction = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument '-NoProfile -ExecutionPolicy Bypass -File "C:\Users\jmns2\trading-bot\run_bot.ps1"' `
    -WorkingDirectory 'C:\Users\jmns2\trading-bot'
Set-ScheduledTask -TaskPath '\' -TaskName 'Trading Bot Paper' -Action $oldAction -ErrorAction Stop | Out-Null
```

Si la acción de la ventana ya difiere de esos valores, usar su XML verificado
como referencia y revisar el cambio; no aplicar estos valores automáticamente.
La reanudación del original requiere otra aprobación. No copiar saldos de
octubre, no sobreescribir logs del original ni eliminar SQLite/marker/lock.

## Reversión después de eventos nuevos

Mantener suspendidos los escritores bajo autorización y conservar DB, marker,
cualquier journal y evidencia. No volver al código CSV ni restaurar la captura
previa: perdería eventos/identidades posteriores. Si SQLite es legible, obtener
un respaldo API reciente y restaurarlo a OTRO destino nuevo para verificarlo.

Ejemplo de respaldo sin lanzar el bot, desde la candidata, tras aprobar esa acción:

```powershell
# Destinos nuevos y fuera de candidata; se mantiene la ventana sin escritores.
$backupNew = Join-Path $operationParent ((Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ') + '-backup-posterior')
$restoreNew = $backupNew + '-restaurado'
# Ejecutar desde $candidate para importar SOLO sus módulos con -E/-s/-B.
Push-Location -LiteralPath $candidate
try {
    & $python -E -s -B -X utf8 -c 'import sys; from execution.ledger_backup import respaldar; print(respaldar(sys.argv[1],sys.argv[2]))' "$candidate\logs" $backupNew
    if ($LASTEXITCODE -ne 0) { throw 'Backup rechazado; conservar autoridad y journal.' }
    & $python -E -s -B -X utf8 -c 'import sys; from execution.ledger_backup import restaurar_a_nuevo; print(restaurar_a_nuevo(sys.argv[1],sys.argv[2]))' $backupNew $restoreNew
    if ($LASTEXITCODE -ne 0) { throw 'Restauración rechazada.' }
    & $python -E -s -B -X utf8 -c 'import sys; from deployment.migrate import snapshot; assert snapshot(sys.argv[1]) == snapshot(sys.argv[2]), "Diferencia logica"; print("Todas las tablas e identidades coinciden")' "$candidate\logs" $restoreNew
    if ($LASTEXITCODE -ne 0) { throw 'Comparación lógica rechazada; conservar ambos destinos y revisar.' }
} finally { Pop-Location }
```

Comparar todas las tablas e identidades mediante deployment.migrate.snapshot,
como en la preparación. Si la autoridad no es legible, no copiar una DB viva
a mano ni eliminar journal: preservar el conjunto y revisar recuperación.
Preparar reparación hacia delante o una nueva candidata compatible con SQLite,
vinculada a la autoridad posterior, con aprobación propia. Volver realmente a CSV
requiere una conversión auditada nueva que conserve todos los eventos/controles;
esta entrega no implementa ese downgrade. No hay reversión automática de datos.

## Aprobaciones pendientes, precisas

1. Coordinar escritores y abrir ventana: exportar estado vigente, deshabilitar
   tarea, esperar/coordinar instancias y herramientas manuales. Terminar a
   fuerza cualquier proceso requeriría autorización adicional expresa.
2. Capturar definitivamente los cuatro archivos vigentes y ensayar su migración
   en los destinos nuevos con revisión del recibo.
3. Instalar esa autoridad verificada en logs de la candidata y generar vinculación.
4. Cambiar acción/directorio de la tarea, manteniéndola deshabilitada.
5. Primera ejecución real del programa en paper y su revisión.
6. Reanudar automatización, incluyendo la posibilidad de catch-up inmediato.
7. Cualquier reversión/recuperación que altere instalación o tarea.

## Verificación de esta etapa

Se reutilizan las 109 pruebas/ensayo independientes de la base cuando sus archivos
conservan hashes. Se añaden 10 pruebas PowerShell de componentes y 15 pruebas
Python enfocadas, todas con datos sintéticos y evidencias fuera de candidata.
No se ejecutan run_bot.ps1 ni main.py. Los fallos de preflight, rutas, identidad,
intérprete, dependencias, fuente cambiante, sobrescritura y eventos posteriores
bloquean el flujo. Pruebas de procesos usan programas sintéticos y mutex Local
con nombres únicos, sin tomar el mutex de producción.

La candidata puede regenerarse desde el repositorio limpio con
deployment/build_candidate.py, --repository, --destination inexistente y
--commit exacto, utilizando el Python identificado. El constructor exporta blobs Git y reproduce los finales de línea de los archivos
heredados solo cuando coinciden exactamente con validated-base-files.json; comprueba que no incluya CSV/SQLite. El manifiesto la vincula a su ubicación.
Esta preparación no certifica pérdida física de energía, proveedores de red ni
ausencia futura de escritores.
