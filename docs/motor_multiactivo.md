# Motor autónomo multiactivo v1 — Alpaca Paper

Corrección posterior a `46f5c77`: véase
[recuperación de lecturas y frescura al recibir datos](correccion_46f5c77.md).

Base: `26afbcd74925362a2eba5c3787e750ea63d02fba`. Solo acciones y ETF estadounidenses,
posiciones largas, USD, sin margen. No hay dashboard, API pública ni acceso remoto.
No se inicia ningún servicio al importar módulos. No se modifica `main.py`,
`run_bot.ps1`, la estrategia anterior, las tareas programadas ni el libro activo.

## Prueba inmediata SIN credenciales, red u órdenes

Desde esta copia independiente, en PowerShell:

```powershell
$Repo = (Get-Location).Path
$Python = 'C:\Users\jmns2\trading-bot\.venv\Scripts\python.exe'
$Salida = Join-Path (Split-Path $Repo) ('prueba-offline-' + [guid]::NewGuid())
& $Python -I -B tests/run_multiasset_tests.py $Repo $Salida
```

El runner instala una política de auditoría que bloquea conexiones, escucha de
sockets y procesos, y permite escrituras únicamente en esa carpeta sintética
nueva. Prueba análisis de 45 activos, cartera, compras y salidas simuladas,
concurrencia, recuperaciones y encendido. Sus límites de prueba viven en un
entorno `synthetic`: ese entorno es rechazado por el transporte conectado.
No copie sus valores a su configuración operativa.

Compatibilidad completa, también sin red:

```powershell
& $Python -I -B tests/run_isolated_tests.py $Repo ($Salida + '-completa')
& $Python -I -B tests/alpaca_strategy_integration.py $Repo ($Salida + '-alpaca')
& $Python -I -B tests/pandas_integration.py $Repo ($Salida + '-pandas')
```

No se instalaron dependencias. El motor nuevo usa la biblioteca estándar. Las dos
integraciones anteriores usan el pandas ya instalado. Python probado: 3.13.

## Preparar análisis conectado, SIN órdenes

Los pasos siguientes son para una revisión posterior; no se ejecutaron durante
el desarrollo. Mantenga las claves exclusivamente en el archivo local del
servidor, excluido de Git. No las pase por argumentos, chat, informes o logs.

```powershell
Copy-Item -LiteralPath config/alpaca-paper.example.json -Destination config/alpaca-paper.local.json
Copy-Item -LiteralPath config/multiasset.example.json -Destination config/multiasset.local.json
```

Edite localmente el primer archivo con el UUID y claves de la **misma cuenta
paper existente**, manteniendo el modo y endpoint paper exactos. No cambie de
cuenta ni use `bind`. No se necesita completar los límites para analizar:

```powershell
& $Python -B -m multiasset analyze
```

Este comando únicamente hace GET a Alpaca. Descarga activos, calendario/reloj,
barras diarias y cotizaciones; produce JSON con decisiones, puntuación,
motivos, métricas, fuente y antigüedad. Si ya existe el libro v2, guarda el
análisis en ese libro; nunca prepara ni envía órdenes. Sin libro v2 funciona
igualmente y muestra el informe. Un 403 de datos exige revisar sus permisos;
no cambia automáticamente de feed ni usa datos demorados como actuales.

## Reglas versionadas y datos

`config/multiasset.example.json` contiene 45 símbolos, incluyendo SPY. Se admiten
40–100 únicos. En cada análisis se consulta `/v2/assets`: solo se consideran
`us_equity`, `active`, `tradable=true` de NYSE, NASDAQ, ARCA, AMEX o BATS. No se
incorporan cripto, OTC, MEXC ni Polymarket. Alpaca agrupa acciones y ETF bajo
`us_equity`; la selección nominal del universo sigue siendo responsabilidad del
operador. Una falta de disponibilidad produce `descartar` con motivo.

Estrategia `trend-momentum-v1`; parámetros técnicos configurables:

| Regla | Valor inicial | Condición |
| --- | --- | --- |
| Tendencia | SMA 50 y SMA 200 | cierre > SMA50 > SMA200; SMA50 mayor que 5 sesiones antes |
| Momentum | 20 sesiones | retorno >= 1% |
| Volatilidad | 20 retornos logarítmicos | desviación muestral anualizada con sqrt(252) <= 45% |
| Liquidez | 20 sesiones | media(cierre × volumen) >= USD 500,000 del feed seleccionado |
| Precio | USD 5 | ask >= mínimo |
| Spread | 30 bps | (ask-bid)/punto medio <= máximo |
| Puntuación | 60/100 | además deben cumplirse todas las reglas anteriores |

Puntuación: 35 puntos por tendencia; hasta 35 por momentum (satura en 10%);
hasta 20 por volatilidad baja: `20*max(0,1-vol/max_vol)`; hasta 10 por liquidez:
`10*min(volumen_dólares/(mínimo*10),1)`. Los empates se ordenan por símbolo.
No es una probabilidad ni garantía de rentabilidad. La puntuación y el hash de
la configuración se registran para poder explicar cada decisión.

`candidato`: cumple todas las reglas y umbral. `descartar`: activo no disponible,
liquidez insuficiente, volatilidad excesiva o precio inferior al mínimo.
`esperar`: tendencia/momentum/spread/puntuación insuficientes o datos faltantes,
antiguos, duplicados, futuros o con sesiones incompletas. Sin candidatos el
resultado es `no_operar`; el motor no fuerza una compra.

Se exigen 205 sesiones para los valores iniciales y coincidencia exacta de las
últimas sesiones con el calendario del proveedor. Se usan barras ajustadas
`all` hasta la sesión anterior al día de Nueva York del reloj Alpaca; no se usa
la barra diaria en formación. Fuera de sesión, el análisis sigue usando ese
mismo corte conservador. El calendario Alpaca determina festivos y sesiones
reducidas. La conversión de fecha ET aplica las reglas estadounidenses de DST
vigentes desde 2007, sin depender de tzdata externo en Windows.

Fuente inicial IEX: es una bolsa, no el mercado consolidado; su volumen es
parcial y puede faltar liquidez/cotización incluso en instrumentos negociados.
SIP requiere suscripción apropiada. No hay fallback silencioso. Se muestran
`bar_date`, `bar_age_seconds` (desde timestamp de la barra),
`quote_timestamp`, `age_seconds` y fecha de observación. Cotizaciones de más
de 60 s o más de 5 s futuras bloquean el activo. Desajuste de reloj >30 s
bloquea entradas. Se vuelve a consultar cotización/reloj antes de cada envío.
El análisis usa un reloj inyectable al recibir/evaluar cada activo, después de
las descargas y esperas de cuota. Registra `started_at`, `received_at`,
`evaluated_at` y `finished_at`; `at` refleja el fin. El parámetro Python `at`
solo etiqueta el inicio y no congela la comprobación de frescura.

Descarga en lotes de símbolos, paginación completa y límite compartido de 150
solicitudes/minuto como máximo entre trading y datos; configurable hacia abajo.
Un 429 impone espera de al menos 60 s y respeta `Retry-After` en segundos. No se
reintenta POST. Durante la espera final del transporte se vuelve a comprobar
pausa, frescura y cierre de sesión. El intervalo inicial es 120 s **después** de
terminar cada ciclo; no se solapan ciclos. Una historia demasiado grande o una
paginación incompleta bloquea, en vez de usar una respuesta truncada.

## Migración, SPY y autoridad contable

El desarrollo verificó el bundle base con historial completo y restauración Git,
respaldó los cuatro históricos JSON/CSV byte a byte y respaldó SQLite con su API
de backup, verificando integridad y restauración. Los respaldos privados están
fuera de Git, junto a esta entrega; no contienen archivos de credenciales.
El ensayo adicional tomó **solo ese respaldo**, conservó efectivo, cantidad SPY,
client_order_id, ID Alpaca e ID de cada FILL y dejó entradas apagadas.

**El ensayo no es una cartera operativa ni acredita que el respaldo sea el más
reciente.** No copie sus archivos runtime sobre ninguna instalación.
La promoción de esta versión queda para una autorización posterior con el otro
escritor paper detenido y un respaldo consistente nuevo. Nunca ejecute dos
motores ni `broker.paper_cli` sobre la misma cuenta en paralelo.

Para preparar una v2 en esta copia, posteriormente, parta de una copia consistente
v1 verificada y use el UUID configurado, sin credenciales en argumentos:

```powershell
& $Python -B -m multiasset migrate-copy --source '<COPIA-SQLITE-V1-VERIFICADA>' --authorize-paper '<UUID-PAPER>'
& $Python -B -m multiasset status
```

La migración es offline, de lectura en el origen y creación exclusiva del destino
`runtime/multiasset-paper/<UUID>/account.sqlite3`. Rechaza destino existente o
incompleto: no lo borre para que se reinicialice. Conserva tablas v1, agrega
tablas `ma_*`, traslada todas las intenciones/FILL con sus IDs y deriva posiciones
por símbolo. Solo cambia en la copia la versión y vínculo de ruta. No llama a
`bind`, no reinicia efectivo ni reinicia la cuenta Alpaca. Una base en otra ruta
es rechazada hasta una intervención de mantenimiento revisada.

Bloqueo contable de hilo/proceso heredado durante todo el ciclo; un segundo
bloqueo exclusivo mantiene un solo motor por base. Cada orden tiene identidad
determinista por cuenta/versión/sesión/símbolo. Una intención `submitting` se
confirma en SQLite **antes** de POST, sin transacción abierta durante red.
Una respuesta perdida, incluso seguida de 404, se resuelve mediante GET y nunca
mediante otro POST. Las intenciones preparadas pero no intentadas de sesiones
anteriores se abandonan localmente tras sincronizar; no se envían tras reiniciar.

Los FILL con ID único son autoridad para efectivo, cantidades, coste promedio y
resultado realizado. Se registran entradas y salidas bracket, parciales y
ajustes de cantidad de su orden hermana; los precios medios remotos son una
comprobación, nunca una ejecución inventada. Repetir consultas no duplica FILL.
El libro se reproduce para detectar alteraciones. Conciliación de efectivo con
tolerancia USD 0.01, cantidades 1e-9 y órdenes conocidas. Un desfase entre GET
pausa las entradas y recupera evidencia con hasta tres observaciones en una
ventana GET de 20 s. Solo una observación coherente se incorpora, completa,
en una transacción sin red. Si sigue siendo ambigua permanece pendiente y
pausada. Discrepancias confirmadas o evidencia incompatible bloquean
persistentemente; no existe desbloqueo automático. Véanse los criterios
conservadores y límites de tiempo en `correccion_46f5c77.md`.
Flujos externos, dividendos, splits, tarifas y órdenes manuales requieren
conciliación autorizada aparte; esta v1 no inventa ajustes para adoptarlos.

La estrategia previa permanece sin modificaciones en `strategy/soft_trend.py`,
`execution/alpaca_execution.py` y `broker/paper_cli.py`, con sus comandos y pruebas
descritos en `alpaca_paper.md`. Es una opción independiente; no se mezcla con
las decisiones multiactivo ni consume la base v2.

## Límites que debe definir antes de la primera sesión autónoma

Todos estos campos se entregan en `null`. `reviewed=false` también bloquea:

| Campo | Significado |
| --- | --- |
| `total_capital` | techo USD asignado a toda la cartera, incluyendo SPY heredado |
| `per_trade` | importe máximo USD por entrada |
| `max_positions` | número entero máximo, incluyendo entradas pendientes |
| `max_exposure` | fracción 0..1 del menor entre capital asignado y patrimonio actual |
| `daily_loss` | pérdida máxima USD frente a `last_equity` del proveedor |
| `stop_loss` | fracción 0..1 bajo el precio límite de entrada |
| `take_profit` | fracción 0..1 sobre el precio límite de entrada |

Exposición = valor de mercado de todas las posiciones + compromiso remanente de
compras pendientes. Nunca usa `buying_power` de margen. Reserva efectivo y plazas
de otros símbolos antes de cada entrada. No piramida ni compra un símbolo que
ya tenga posición/entrada. Una sola identidad por símbolo y sesión, aun tras
rechazo o cancelación. USD por operación se redondea hacia abajo a acciones
enteras; si no alcanza una acción no opera.

Pérdida diaria incluye realizada y no realizada de **toda la cuenta**, comparada
con el cierre anterior (`last_equity`); no con el saldo al arrancar a mediodía.
El primer incumplimiento queda bloqueado por fecha de mercado en SQLite, incluso
si el patrimonio se recupera o se reinicia. No liquida posiciones para hacer
cumplir esos límites. No cancela entradas pendientes cuando se alcanza una pérdida;
estas pueden ejecutarse posteriormente. Un cambio del valor de referencia exige
revisión, sin reiniciar silenciosamente el control.

Además debe revisar UUID/cuenta paper, universo, feed y permisos, reglas técnicas,
presupuesto frente a la cartera heredada y estado de sus protecciones. Solo tras
esa revisión cambie `reviewed=true` localmente. Configurar valores no enciende
la operativa; cada proceso empieza apagado y exige autorización explícita.

## Órdenes y protecciones reales del proveedor

Nuevas entradas: `buy`, acciones **enteras**, `limit`, `gtc`, `order_class=bracket`,
sin extended hours. Precio límite = ask × 1.001, redondeado arriba a centavos;
compromiso máximo = cantidad × límite. La salida de beneficio es `limit`; stop
es `stop` de venta, sin limit_price. Precios absolutos calculados sobre el límite
de entrada, no sobre el precio final de ejecución; las distancias porcentuales
efectivas pueden cambiar si hay mejora de precio. GTC se conserva entre sesiones.

Alpaca activa las dos salidas **solo al llenarse por completo la entrada**.
Antes de eso una ejecución parcial puede quedar sin protección activa: se muestra
y bloquea nuevas entradas. No se agregan salidas locales aparentando protección
permanente, ni se liquidan/cancelan automáticamente los restos. Si una entrada es
rechazada, cancelada o expira al sincronizar su envío, la sesión pausa nuevas
compras para revisar la incidencia.

Solo se consideran protegidas cantidades cubiertas por ambas salidas nativas
activas de un bracket reconocido y con entrada completa. La posición SPY heredada,
posiblemente fraccionaria y sin bracket, se **conserva** y bloquea nuevas entradas
si no cumple esa exigencia. Esta v1 no convierte ni protege automáticamente esa
posición. Resolverlo requerirá una acción separada autorizada; no liquide SPY,
no reinicie la cuenta y no borre su historia para eliminar el bloqueo.

Las salidas nativas aceptadas residen en Alpaca y pueden funcionar con esta
computadora apagada. Solo operan en los horarios admitidos por Alpaca para el
bracket (sesión regular); no aseguran ejecución, precio de stop ni protección
frente a gaps, suspensiones, fallos del proveedor o acciones corporativas.
No se usan brackets fraccionarios ni se promete protección de ese tipo.

Fuentes oficiales revisadas el 2026-11-05:

- [Órdenes, bracket, activación completa, ajustes y restricciones](https://docs.alpaca.markets/us/docs/orders-at-alpaca)
- [Ejemplo oficial de bracket con entrada límite](https://docs.alpaca.markets/us/docs/working-with-orders)
- [Fracciones y tipos de orden](https://docs.alpaca.markets/us/docs/fractional-trading)
- [Barras multiactivo y paginación](https://docs.alpaca.markets/us/reference/stockbars)
- [Feeds IEX/SIP y permisos](https://docs.alpaca.markets/us/docs/market-data-faq)

## Encendido, pausa y parada — uso futuro, no ejecutado

El motor no se ejecutó durante el desarrollo. Estos comandos serán para la
primera sesión paper expresamente autorizada después de resolver límites y SPY:

```powershell
# Monitor: analiza y concilia, SIN nuevas órdenes.
& $Python -B -m multiasset run --authorize-paper '<UUID-PAPER>'

# Sesión autónoma explícita: REQUIERE todos los controles anteriores.
& $Python -B -m multiasset run --authorize-paper '<UUID-PAPER>' --enable-entries

# Otra terminal en la misma copia: pausa nuevas compras.
& $Python -B -m multiasset pause

# Estado local, sin red ni claves requeridas (sí UUID configurado).
& $Python -B -m multiasset status
```

`pause` publica inmediatamente un marcador duradero independiente del bloqueo
del ciclo. Se comprueba antes del POST, también después de esperas de cuota. Un
POST ya en vuelo puede haber sido recibido. La pausa **no cancela entradas GTC
pendientes**, que aún pueden ejecutarse, ni salidas protectoras; el motor sigue
analizando y conciliando. La pausa permanece hasta habilitar explícitamente otra
sesión. Para detener completamente el proceso use **Ctrl+C** en su terminal y
espere la salida; no hay tarea, daemon ni reinicio automático instalado.

Al detenerse o al apagarse la computadora, las posiciones y órdenes permanecen
en Alpaca; la conciliación y análisis locales se detienen. Las compras GTC ya
aceptadas pueden ejecutarse. Las protecciones nativas siguen sujetas a las
condiciones del proveedor. Cada reinicio restablece entradas apagadas, aunque
SQLite conserve evidencia de una sesión previa. Tras una desconexión el proceso
continúa monitorizando pero no vuelve a habilitar entradas por su cuenta.

## Interfaz para la siguiente etapa y límites de esta entrega

`multiasset.engine.analyze()` devuelve mercado y ranking JSON; `Engine.status()`
expone encendido efectivo, posiciones, órdenes, FILL, resultados realizados,
último análisis, eventos y bloqueos. `begin/enable/cycle/pause/close` separan
ciclo de vida y ejecución. `ma_analysis_history` conserva las observaciones y
`ma_events` las incidencias; `status` muestra los 100 eventos más recientes.
No hay socket, web server, API externa ni credenciales en estas respuestas.

Polling REST, no streaming. V1 limita la paginación de barras y actividades a
100 páginas; si se supera requiere mantenimiento, sin usar historia parcial.
La cuota local no coordina otros programas de la misma cuenta; deben permanecer
detenidos. El bloqueo es cooperativo, no protege de un editor ajeno. Un estado
incierto sin orden localizada requiere revisión autorizada y no se arregla
cambiando intención, eliminando base o repitiendo POST.

El estado local es la última observación confirmada; consulte `last_reconciled`
y las marcas de datos antes de interpretarlo como actual. `status` no hace GET.
La validación se hizo con servicios simulados y migración offline de una copia,
sin comprobar credenciales, permisos o aceptación real de órdenes por Alpaca.
