# Integración Alpaca Paper SPY

Implementación sobre `b649695b0938233a579cfdac226b6ec743f4a4fc`. Copia permanente:
`C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-alpaca-paper-20261104\repositorio`.
El original y la candidata validada permanecen intactos. `main.py`, `run_bot.ps1`,
las tareas programadas y los datos históricos no se modifican ni se ejecutan.

## Configuración local y revisión posterior

No se han realizado conexiones autenticadas ni enviado órdenes. Estos comandos
son para la revisión posterior del usuario, ejecutados desde la nueva copia.
No pegue las claves en el chat, argumentos de comandos ni variables que se impriman.

```powershell
Set-Location -LiteralPath 'C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-alpaca-paper-20261104\repositorio'
$PaperPython = 'C:\Users\jmns2\trading-bot\.venv\Scripts\python.exe'
Copy-Item -LiteralPath config/alpaca-paper.example.json -Destination config/alpaca-paper.local.json
```

Edite **localmente** `config/alpaca-paper.local.json`: UUID exacto `account_id` de
la cuenta **paper**, `key_id` y `secret` de esa misma cuenta. Mantenga `mode` y
`base_url` exactamente como en el ejemplo. Obtenga el UUID de la información de
su cuenta paper; no confundirlo con el número de cuenta. Se rechazan claves
vacías, placeholders y saltos de línea. El archivo local está excluido de Git.
Para revisar la vista previa offline basta configurar el UUID y dejar las claves
vacías. La cuenta real nunca se descubre ni se acepta automáticamente.

No archive todo el directorio: use bundles Git de commits revisados. Git excluye
`*.local.json`, `.env*` y `runtime/`; el conector no copia ni registra credenciales.
Las bases y reportes contienen identificadores de cuenta/órdenes, nunca claves.

## Primera comprobación y compra demo de USD 10

1. Después de revisar las credenciales, ejecute la comprobación **solo lectura**:

   ```powershell
   & $PaperPython -B -m broker.paper_cli check
   ```

   Únicamente hace GET de cuenta, posiciones, SPY, reloj y órdenes abiertas.
   No crea base, lock ni órdenes. Muestra UUID, entorno, efectivo, fracciones,
   estado del mercado y número de órdenes abiertas; oculta secretos.

2. Revise la **vista previa offline**, antes de autorizar una orden:

   ```powershell
   & $PaperPython -B -m broker.paper_cli preview --intent demo-spy-10-20261104
   ```

   Muestra cuenta, base exclusiva, endpoint, `client_order_id` determinista y el
   payload: SPY, buy, notional 10.00, market, day, extended_hours false. No usa
   credenciales ni realiza red o escrituras. El ejemplo sintético está en
   `alpaca_preview.example.json`; no identifica ninguna cuenta conectada.

3. Vincule explícitamente una **cuenta demo dedicada sin posiciones ni órdenes**:

   ```powershell
   $PaperAccount = '<UUID-PAPER-REVISADO>'
   & $PaperPython -B -m broker.paper_cli bind --account $PaperAccount
   ```

   Hace solo GET remotos y crea una base nueva local con el efectivo observado en
   Alpaca. No transfiere capital ni las 13.1686 acciones del simulador. Si la
   cuenta tiene posiciones u órdenes, se detiene: use otra cuenta demo dedicada
   tras revisarla. El software no reinicia cuentas, no liquida posiciones, no
   cancela órdenes y no modifica bases existentes. Repetir `bind` es un error.

4. **Solo después de aprobar la cuenta, vista previa y primera prueba**, durante
   sesión regular, ejecute el envío separado:

   ```powershell
   & $PaperPython -B -m broker.paper_cli send-demo --intent demo-spy-10-20261104 --authorize-paper $PaperAccount
   ```

   La intención se guarda y confirma en SQLite antes del POST. El identificador
   coincide con el preview de esa cuenta. Repetir el comando consulta la misma
   identidad; no vuelve a hacer POST de una intención ya intentada. Cambiar el
   nombre de intención crea una compra distinta: no hacerlo como reintento.

5. Consulte ejecuciones y conciliación, y después el reporte local:

   ```powershell
   & $PaperPython -B -m broker.paper_cli status
   & $PaperPython -B -m broker.paper_cli report
   ```

   `status` hace GET y registra únicamente FILL confirmados, con sus IDs, precios
   y cantidades efectivos. `report` no requiere claves ni conexión. Aceptación
   no significa ejecución. Una orden puede permanecer abierta o ejecutarse por
   partes; consulte `status` posteriormente, también después de reiniciar.

## Estrategia existente

El modo interno conserva sus archivos y funcionamiento. El nuevo punto de entrada
paper es `broker.paper_cli`; no reemplaza el launcher validado ni se agenda.

```powershell
# CSV diario ascendente, sin duplicados: columnas Date,Close, sesiones completas.
& $PaperPython -B -m broker.paper_cli plan-strategy --daily-csv '<RUTA-CSV-SPY>'
# Revise el request y client_order_id persistidos que muestra el plan.
& $PaperPython -B -m broker.paper_cli send --client-order-id '<ID-REVISADO>' --authorize-paper $PaperAccount
& $PaperPython -B -m broker.paper_cli status
```

`PaperExecution.plan_strategy(data)` reutiliza directamente `soft_trend`, el corte
semanal confirmado, `verificar_rebalanceo`, `requiere_cambio_exposicion` y el sizing
de `risk_manager`. Mantiene SMA 50/200, exposiciones 25/50/100%, tolerancia 5 puntos
y cantidades calculadas a 4 decimales. No descarga datos ni importa/ejecuta main.
El CSV debe contener cierres diarios completos de SPY; el precio de referencia
del plan es el último Close del CSV, visible en la intención. La API Python
permite proporcionar un precio de referencia actualizado explícito.

Cambios necesarios de ejecución externa:

- Compras por importe, redondeado hacia abajo a centavos y limitado al efectivo
  de Alpaca. No se usa `buying_power` de margen. La cantidad final depende del
  precio externo y puede diferir del sizing de referencia. Compras externas
  requieren fracciones; no se emiten compras market por cantidad sin límite de
  gasto. El mínimo de compra es USD 1. Ventas por cantidad larga disponible.
- Solo market/day en sesión regular, con SPY activo y fraccionable si corresponde.
  Si el mercado está cerrado, no se envía ni se encola para la próxima sesión.
- La semana se confirma al completarse la ejecución externa, o por MANTENER.
  Una aceptación/parcial no la confirma. Cancelación, expiración o rechazo no
  generan una orden de reemplazo automáticamente. El mismo plan semanal devuelve
  su intención original; una incidencia exige revisión explícita.
- No se acreditan T-bills ficticios ni comisiones locales. Flujos ajenos, tarifas
  o ajustes no representados por los FILL bloquean conciliación y requieren
  revisión; nunca se incorporan como supuestos movimientos de Alpaca.

## Persistencia, estados y recuperación

La ruta se deriva del UUID, no es configurable:
`runtime/alpaca-paper/<UUID>/account.sqlite3`. El vínculo incluye cuenta, modo,
endpoint y ruta absoluta de base. Una base de otra cuenta, ruta o del simulador
se rechaza. No hay fallback, migración ni inicialización implícita de saldos.

Flujo: `prepared -> submitting -> accepted/new -> partially_filled -> filled`.
También soporta `rejected`, `canceled`, `expired` y estados de espera de Alpaca.
`uncertain` conserva la identidad cuando una respuesta no permite decidir.
Estados no soportados, reemplazos o evidencia incompatible bloquean la cuenta.

El bloqueo de proceso/hilo cubre decisiones y llamadas; las transacciones SQLite
solo cubren cambios locales. El marcador `submitting` está confirmado y la
transacción cerrada antes de la red. Después de un timeout/HTTP incierto se
consulta `/v2/orders:by_client_order_id`. Incluso si da 404, **nunca se repite
automáticamente POST**: un 404 puede ser transitorio. `status` recupera la orden
si después aparece. No borrar la base ni cambiar la intención para resolverlo.

Los FILL se consultan paginados por orden y se insertan por ID único en una sola
transacción junto con efectivo y posición. Eventos duplicados o retrasados
únicamente disparan una consulta REST canónica. `handle_event` permite integrar
trade_updates sin depender de un websocket; el modo operativo implementado es
polling explícito con `status`, que funciona sin procesos persistentes.

Se comparan cantidad acumulada y promedio externo con los FILL individuales.
La conciliación verifica efectivo (tolerancia USD 0.01 por redondeo), cantidad
(1e-9 acciones), deuda/cortos y órdenes ajenas. Una discrepancia queda registrada
y bloquea envíos persistentemente, aunque un snapshot posterior coincida.
`status` puede seguir registrando ejecuciones confirmadas y `report` conserva la
evidencia. No hay comando para desbloquear, editar saldos, cancelar o liquidar;
la corrección requiere revisar el incidente y autorizar una intervención aparte.

TLS usa validación del sistema, host HTTPS fijo y timeout de 15 s por solicitud.
No sigue ninguna redirección, no usa proxies del entorno, no reintenta HTTP y no
incluye textos remotos ni excepciones de transporte en mensajes. Ni siquiera hay
operaciones de cancelación, cierre de posiciones o cambio de cuenta en el
transporte permitido.

## Documentación oficial verificada el 2026-11-04

- [Paper Trading](https://docs.alpaca.markets/us/docs/paper-trading)
- [Órdenes y estados](https://docs.alpaca.markets/us/docs/orders-at-alpaca)
- [Creación de órdenes](https://docs.alpaca.markets/us/reference/postorder)
- [Consulta por client_order_id](https://docs.alpaca.markets/us/reference/getorderbyclientorderid)
- [Fracciones e importes](https://docs.alpaca.markets/us/docs/fractional-trading)
- [Cuenta](https://docs.alpaca.markets/us/reference/getaccount-1)
- [Actividades y paginación](https://docs.alpaca.markets/us/reference/getaccountactivities-2)
- [Eventos trade_updates](https://docs.alpaca.markets/us/docs/websocket-streaming)

## Pruebas reproducibles sin red

Se usa el Python/pandas ya instalado; no se instalaron dependencias. Cada runner
bloquea red y limita escrituras a una carpeta sintética **nueva**:

```powershell
$PaperRepo = (Get-Location).Path
$PaperTests = 'C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-alpaca-paper-20261104\test-output'
& $PaperPython -I -B tests/run_isolated_tests.py $PaperRepo "$PaperTests\stdlib-revision-nueva"
& $PaperPython -I -B tests/alpaca_strategy_integration.py $PaperRepo "$PaperTests\alpaca-revision-nueva"
& $PaperPython -I -B tests/pandas_integration.py $PaperRepo "$PaperTests\pandas-revision-nueva"
```

Cobertura: HTTP/eventos sintéticos, fills completos/parciales y precios distintos,
rechazo/cancelación/expiración, identidad persistida antes del POST, timeout tras
recepción, 404 incierto, crash antes/después del envío, reinicio, duplicados,
paginación, cuenta equivocada, autorización equivocada, live/redirecciones,
fracciones/horarios/efectivo, bloqueo de discrepancias, falta de credenciales y
recorrido completo de la señal congelada hasta contabilidad y reporte.

El respaldo previo `../base-b649695.bundle` fue verificado con `git bundle verify`
y restaurado en `../verificacion-respaldo`, cuyo HEAD coincide con la base. Solo
contiene contenido de Git; no incorpora archivos locales de credenciales.
