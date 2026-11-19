# MEXC spot y futuros · simulación local con datos reales

Rama `feature/mexc-simulated`, desarrollada en un worktree separado (`candidata-mexc-dev`) para no tocar los archivos que sirve la candidata de Alpaca en 8792. **No hay ninguna ruta de envío de órdenes reales a MEXC.** Alpaca PAPER, su libro, su modelo y el protocolo prospectivo no cambian.

## Documentación oficial revisada (19/11/2026)

- Spot v3, base `https://api.mexc.com`. Datos públicos sin clave: `GET /api/v3/time`, `/exchangeInfo`, `/klines` (máximo 500, intervalos 1m…1M), `/ticker/bookTicker`. Privados con firma HMAC-SHA256: `/api/v3/account`, `POST/GET/DELETE /api/v3/order` (con `newClientOrderId`/`origClientOrderId`), `/openOrders`, `/myTrades` (último mes) y `POST /api/v3/order/test`, que no pasa por el motor de emparejamiento.
- Tipos spot: `LIMIT`, `MARKET`, `LIMIT_MAKER`, `IMMEDIATE_OR_CANCEL`, `FILL_OR_KILL`. `STOP_MARKET_ORDER` es solo de consulta. **No existen órdenes stop ni OCO en la API spot.** En vivo, BTCUSDT, ETHUSDT y SOLUSDT solo listan `LIMIT`, `MARKET` y `LIMIT_MAKER`.
- Futuros, misma base. Públicos: `/api/v1/contract/detail`, `/ticker`, `/kline/{s}` (Min1…Month1, 2000 puntos), `/funding_rate/{s}`, `/funding_rate/history`, `/fair_price/{s}`, `/index_price/{s}`. Privados: `order/create` (side 1-4, type 1-5, openType 1/2, `externalOid`), `stoporder/place` (TP/SL por posición), `change_leverage`, `open_positions` (con `liquidatePrice` en aislado), `order/external/{s}/{id}`, `cancel_with_external`.
- Anuncio oficial del 31/03/2026: trading de futuros por API para usuarios **con KYC**, en todos los pares salvo Innovation Zone. Comisiones API maker 0.01 % y taker 0.05 %. Según el anuncio, la disponibilidad puede variar por región.
- Acuerdo de usuario: la lista de países prohibidos (no exhaustiva, sujeta a cambios) incluye Estados Unidos, Canadá, China continental, Singapur, Indonesia, Cuba, Irán, Corea del Norte, Siria, Sudán, Venezuela y Crimea. **México no aparece.** No se nombran restricciones de derivados por país. Esto no verifica tu cuenta: KYC, permisos de la clave y elegibilidad deben comprobarse en tu perfil de MEXC.
- **No hay testnet ni sandbox documentados.** Por eso todo se ejecuta en un venue simulado local.

## Qué hace el módulo

| Pieza | Archivo | Detalle |
|---|---|---|
| Datos públicos | `mexc/public.py` | Solo GET, rutas en lista blanca, sin claves, ritmo conservador y pausa ante 418/429. |
| Reglas | `mexc/rules.py` | Paso de cantidad, decimales, importe mínimo y máximo, tipos, `tradeSideType`; contrato, tick, paso, mín./máx., apalancamiento y `apiAllowed`. Usa Decimal exacto. |
| Observación | `mexc/observation.py` | Barras cerradas spot 1m y futuros Min1, cotizaciones y financiación en `observation-data/mexc/`, sin duplicados ni reescrituras. |
| Venue simulado | `mexc/venue.py` | Emparejamiento local con la mejor cotización real, persistente y separado del libro. |
| Libros y motores | `mexc/engine.py` | `runtime/mexc/sim-spot/` y `runtime/mexc/sim-futures/`, cada uno con `ledger.sqlite3` y `venue.sqlite3`. |
| Riesgo | `mexc/risk.py` | Sin valores por defecto. Solo `mode=simulated_local`. |
| Investigación | `mexc/research.py` | Contrato propio de variables, partición temporal con embargo y prueba sellada; solo referencias. |
| Panel | sección **Cripto MEXC** | Mercado spot/futuros, modo simulado o real (bloqueado), observación, controles, cuenta, órdenes, ejecuciones, posiciones, reglas, diario, eventos, configuración pendiente y matriz de capacidades. |

### Órdenes y recuperación

1. Cada clic lleva un identificador de solicitud. Repetirlo devuelve el resultado guardado, sin crear otra orden.
2. Antes de enviar, el intento se guarda de forma durable con un id de cliente determinista.
3. Si la respuesta se pierde, la orden queda **incierta** y bloquea nuevas órdenes. Solo se resuelve **consultando** ese id de cliente; nunca se reenvía.
4. Al reiniciar, las sesiones quedan apagadas y las inciertas se consultan antes de permitir nada.
5. Un hueco de observación de más de 120 s con exposición apaga las entradas y exige revisión. Lo ocurrido durante el hueco no se reconstruye.

### Futuros simulados

Modo hedge (el de MEXC por defecto), margen aislado y lados 1-4 como en la API. Comisión simulada: la mayor entre la del contrato y la anunciada para API. La financiación usa la tasa real observada antes de cada liquidación y se aplica una sola vez. Liquidación aislada aproximada con el margen de mantenimiento del nivel 1: se pierde todo el margen de la posición. TP/SL por posición se dispara localmente con el precio justo.

### Spot simulado

`LIMIT`, `MARKET` (por cantidad o importe) y `LIMIT_MAKER`, que se rechaza si cruzaría el libro. Comisión maker/taker de `exchangeInfo`, cobrada en la moneda de cotización (simplificación). Stop y take **locales**, porque la API spot no los ofrece: solo funcionan mientras el servidor está abierto.

## Aproximaciones declaradas

- Solo el mejor nivel del libro; sin profundidad ni posición en la cola.
- Spot a mercado: se ejecuta como máximo el tamaño visible; el resto se cancela.
- El ticker de futuros no publica tamaños, así que la orden se llena completa al mejor precio.
- Las órdenes límite en reposo se llenan completas cuando el precio contrario las alcanza.
- Sin margen cruzado, modo one-way, cambio de apalancamiento con posición abierta ni niveles de riesgo superiores.
- El filtro `PERCENT_PRICE_BY_SIDE` no se aplica porque la documentación no define su semántica exacta.

## Configuración pendiente (la decides tú)

Copia `docs/integrated/mexc-sim.example.json` a `config/mexc-sim.local.json` (ignorado por Git) y rellena todos los campos. Mientras falte alguno, ese mercado no arranca. Incluso el saldo simulado inicial lo decides tú. Una vez creado un libro, no se reinicializa con otro saldo.

## Lo que sigue pendiente

- Datos privados reales y órdenes reales: requieren API key, KYC, permisos y una autorización expresa; no están implementados.
- Modelo predictivo para cripto: solo hay datos y referencias. No se reutiliza el modelo de acciones y no hay entradas automáticas.
- Margen cruzado, modo one-way, niveles de riesgo y profundidad del libro.

## Verificación

- `tests/test_mexc.py`: reglas con respuestas reales guardadas, configuración, spot, futuros, incertidumbre, reinicio, respaldo y restauración, recolector, servicio e investigación.
- `tests/test_mexc_http.py`: autenticación, CSRF, origen, recorridos spot y futuros por HTTP, y aislamiento con Alpaca.
- Recolector en vivo contra la API pública: sin errores y sin duplicados al repetir.
- Revisión visual con Edge sin ventana sobre una demostración: escritorio y 412 px, sin errores de consola ni peticiones externas. Capturas en `test-output/mexc-visual-20261119/`.

Nada de esto es evidencia de rentabilidad ni de ejecución real en MEXC.
