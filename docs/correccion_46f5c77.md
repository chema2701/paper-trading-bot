# Corrección de conciliación y frescura — 2026-11-05

Base: `46f5c775b2f32b71fff5200a2bb7b7861ff36a18`. Se leyó el informe
`revision-multiactivo-46f5c77.md` indicado por el usuario antes de modificar.
El bundle `multiasset-v1.bundle` de la entrega anterior fue verificado como
historial completo y restaurado en una copia independiente con HEAD exacto.
La entrega anterior permanece en ese commit y no se usa como destino de cambios.

Entrega corregida:
`C:\Users\jmns2\Documents\Codex\2026-11-05\trading-bot-multiactivo-fix-46f5c77\repositorio`.
El bundle de esta nueva entrega permite restaurar la corrección y su base.
Solo se copia contenido de Git y evidencia sintética, sin configuración local,
credenciales ni runtime de una cartera.

## Conciliación de observaciones REST

Antes, una ejecución entre el resumen de orden y las actividades producía un
bloqueo permanente. Ahora `PendingEvidence` distingue un desfase recuperable
de evidencia incompatible. La primera detección pausa entradas en memoria y
SQLite, conserva las identidades y descarta la observación incompleta.

Cada intento captura, únicamente por GET, cuenta, órdenes y sus protecciones,
actividades y snapshot financiero. Después aplica las protecciones, estados,
FILL identificados y conciliación en **una sola transacción**. Si cualquier
parte no concuerda, se revierte toda la observación, incluyendo cantidades,
efectivo, estados de órdenes y `last_reconciled`. La red permanece fuera de
la transacción. No se reconstruyen movimientos desde diferencias de saldos.

Se repite la captura completa hasta tres veces, dentro de una ventana GET de
20 s medida con reloj monotónico inyectable. La espera de cuota y cada GET
reciben el presupuesto restante; el timeout de transporte es el menor entre
15 s y ese resto. Se comprueba el plazo antes y después de cada lectura y
antes de adoptar evidencia. Un I/O ya iniciado depende del timeout del sistema;
no se promete una interrupción de proceso exactamente en el segundo 20.
No comienza otra lectura tras agotar el presupuesto. El procesamiento local
de una transacción coherente no es una operación de red.

El desfase entre cantidad/precio medio de orden y FILL sigue pendiente si no
converge. También permanece pendiente un snapshot que pueda corresponder a
límites de FILL conocidos —cada endpoint puede retrasarse de forma distinta—
o a ejecuciones aún posibles de una orden persistida. Esas posibilidades sirven
solo para decidir **esperar**, nunca para contabilizar una ejecución hipotética.
La mera repetición de una respuesta antigua explicable no confirma un error.

Una discrepancia financiera que no admite esas explicaciones requiere tres
observaciones completas consecutivas con evidencia financiera idéntica y
resúmenes/FILL concordantes para quedar bloqueada permanentemente. El criterio
es conservador: si la evidencia cambia o el tiempo se agota antes, queda
pendiente y pausada. No es una garantía de atomicidad de la API del proveedor.
Conflictos inequívocos de cuenta, identidad, parámetros inmutables o contenido
de un ID de FILL siguen bloqueando de inmediato. Los bloqueos ya confirmados
**no se eliminan** aunque GET posteriores concuerden; tampoco se limpian los
bloqueos antiguos al instalar esta corrección.

Tras recuperar evidencia coherente, la conciliación puede continuar pero las
entradas permanecen pausadas hasta una habilitación explícita. Si se agotó la
ventana, un ciclo posterior continúa únicamente con GET. `status` incorpora
`synchronization.state/attempts`; se registran `sync_recovering` y
`sync_recovered`. Se conservan los controles de encendido y reinicio apagado.
Ni recuperar, pausar ni detener cancela compras GTC o protecciones existentes.
Nunca se repite POST para resolver una lectura o respuesta incierta.

## Frescura al recibir y evaluar

`analyze(..., clock=...)` y `Engine(clock=...)` usan una fuente UTC inyectable.
`at`, si se proporciona a `analyze`, solo identifica el inicio. Después de
descargar datos se registra recepción, se consulta de nuevo el reloj Alpaca
y se evalúa cada cotización con la hora de evaluación de ese activo. Una
espera adicional durante la consulta de reloj también envejece correctamente
las cotizaciones. `Provider.market(clock=...)` comprueba el reloj al recibir
su GET, después de cualquier espera de cuota.

El informe separa inicio, recepción, primera evaluación y fin:
`started_at`, `received_at`, `evaluated_at`, `finished_at`. `at` conserva un
timestamp general, ahora del fin; `observed_at` de cada activo es su evaluación.
No se amplían tolerancias: antigüedad máxima configurada (60 s en el ejemplo),
futuro máximo 5 s y desajuste absoluto con el reloj del proveedor 30 s.
Retroceso del reloj local o cambio de día de mercado durante la descarga
impide aceptar el análisis. El guard final previo a POST conserva sus
comprobaciones de cotización, pausa y cierre después de la espera de cuota.

## Validación sin órdenes externas

| Suite | Pruebas | Fallos | Errores |
| --- | ---: | ---: | ---: |
| Completa aislada: 200 anteriores + 25 regresiones | 225 | 0 | 0 |
| Integración de estrategia Alpaca anterior | 8 | 0 | 0 |
| Integración pandas del simulador anterior | 3 | 0 | 0 |
| Total distinto | 236 | 0 | 0 |

Las 25 regresiones incluyen ambos sentidos de desfase orden/actividades y
actividades/snapshot, efectivo y posiciones con distinta antigüedad, parciales,
salidas nativas, rollback completo, ausencia de red dentro de transacciones,
agotamiento de intentos/plazo, respuestas antiguas repetidas, discrepancias
reales persistentes e identidades incompatibles. En las reproducciones de
entrada se conserva exactamente un POST **sintético** con los mismos IDs.

Frescura: 45 candidatos con descarga de 10 s y espera simulada de cuota de
120 s cuando las cotizaciones llegan frescas; rechazo de cotizaciones que
envejecen durante la descarga o consulta de reloj; rechazo de futuro real,
desajuste de reloj y retroceso local. Evaluación independiente por activo.
También pasaron las pruebas anteriores de SPY heredado: conserva cantidad e
identificadores y sigue bloqueando entradas por protección pendiente.

Los runners bloquean red y limitan escrituras a carpetas sintéticas nuevas.
Python/pandas existentes, sin instalaciones. No se ejecutó bot conectado,
`main.py` ni `run_bot.ps1`; no hubo órdenes externas, cambios de credenciales,
cartera activa, históricos o tareas. No se construyó dashboard.
Evidencia: `suite-final.txt`, `alpaca-final.txt` y `pandas-final.txt` junto a la
entrega. La validación no comprueba comportamiento o permisos conectados.

Para reproducir desde el repositorio corregido, use una ruta de salida corta
y nueva, como en la revisión: evita los problemas de longitud/permisos del
entorno Windows descritos en el informe. Esta corrección no cambia la primitiva
de bloqueo ni pretende resolver el soporte general de rutas largas.

```powershell
$Repo = (Get-Location).Path
$Python = 'C:\Users\jmns2\trading-bot\.venv\Scripts\python.exe'
$Salida = Join-Path 'C:\Users\jmns2\Documents\Codex' ('ma-fix-' + [guid]::NewGuid().ToString('N').Substring(0,8))
& $Python -I -B tests/run_multiasset_tests.py $Repo $Salida
```

El comando anterior ejecuta las 46 pruebas originales multiactivo y las 25
regresiones sin credenciales. Para toda la suite use `tests/run_isolated_tests.py`
y otro destino nuevo. No habilite una sesión paper como prueba de mantenimiento.

Archivos: `multiasset/engine.py`, `ledger.py`, `provider.py`, `strategy.py`,
nuevo `evidence.py`; fixture y runner multiactivo, nuevo
`tests/test_multiasset_recovery.py`, esta guía y `motor_multiactivo.md`.
No hay cambio de esquema SQLite, de estrategia/puntuación, de límites
financieros ni del bloqueo de protección de SPY. Los límites de la configuración
entregada siguen pendientes y la operativa sigue apagada.
