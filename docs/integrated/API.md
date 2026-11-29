# API del servidor integrado (`integrated/server.py`)

Servidor HTTP local (`127.0.0.1:8792`). Esta tabla se mantiene sincronizada con el código mediante
`tests/test_deliverable.py`: cada ruta `/api/...` del servidor debe aparecer aquí.

## Reglas comunes

- **Host**: toda petición pasa por `valid_host()`. Se rechaza cualquier cabecera Host que no sea la del servidor.
- **Sesión**: las rutas GET de datos y todas las POST salvo el login exigen la cookie `paper_integrated_session`.
- **POST**: además exigen un `Origin` exacto (el del dashboard o el del panel móvil) y la cabecera `X-CSRF-Token` de la
  sesión. Sin ellos la respuesta es 403. Una ruta que no está en la lista blanca recibe 404.
- **Errores**: siempre JSON `{"error": ...}` o `{"ok": false, "error": ...}`.
  - 400: JSON inválido o cursor inválido.
  - 401: contraseña incorrecta.
  - 403: origen o CSRF inválidos.
  - 404: ruta o módulo no disponible.
  - 409: regla de negocio rechazada (`RuleError`, `ProfileError`, `TradeBlocked`, etc.).
  - 429: demasiados intentos de login.
  - 500/503: fallo interno. Ante un fallo de control de Alpaca se **apagan las entradas**.
- **Validación de órdenes**: toda orden simulada MEXC pasa por `mexc.engine.Engine.submit`, que comprueba en este orden:
  1. identificador idempotente de 16–64 caracteres (una repetición devuelve la orden ya registrada);
  2. sesión con entradas habilitadas;
  3. bloqueos de riesgo (`blockers()`), salvo si la orden reduce exposición;
  4. reglas del par y presupuesto (`_prepare`: `mexc.rules` + `mexc.risk`).

  Un rechazo responde 409 antes de registrar la intención.
- **Credenciales**: el cuerpo de `/api/okx/credentials` y de los POST de alertas se borra tras usarse. Las claves nunca
  aparecen en una respuesta (`tests/test_okx_demo.py` lo comprueba).
- **Reintentos**: la API local no reintenta POST. Los clientes externos sí lo hacen: datos públicos MEXC
  (`mexc/public.py`), WebSocket OKX DEMO con reconexión y espera creciente (`okx/ws.py`), y cotizaciones REST de
  respaldo cuando el WebSocket no tiene dato (`okx/service.py`). Un POST de orden perdido nunca se repite a ciegas: se
  recupera por consulta.

## Rutas GET

| Ruta | Sesión | Devuelve |
|---|---|---|
| `/api/build` | no | aplicación, `RELEASE`, huella SHA-256 del código cargado, orígenes |
| `/`, `/app.js`, `/mexc.js`, `/terminal.js`, `/okx.js`, `/alerts.js`, `/viability.js`, `/app.css` | no | archivos estáticos del dashboard |
| `/api/session` | sí | estado de sesión y token CSRF |
| `/api/state` | sí | estado del servicio heredado (Alpaca paper) |
| `/api/workspace` | sí | resumen del panel unificado |
| `/api/activity?before=<id>` | sí | página del diario de acciones (`integrated/audit.py`) |
| `/api/history/<símbolo>` | sí | historial de un activo |
| `/api/mexc/state` | sí | estado completo de la simulación MEXC (mercados, libros, decisiones, riesgo, aprendizaje) |
| `/api/mexc/chart?market=&symbol=&range=1h\|6h\|24h\|7d` | sí | velas cerradas, EMA de la política, ejecuciones y niveles stop/objetivo |
| `/api/mexc/equity?hours=1..720` | sí | serie de patrimonio simulado |
| `/api/mexc/inspect?market=&symbol=` | sí | inspección de red y datos de un símbolo (solo lectura) |
| `/api/okx/state` | sí | estado OKX DEMO (sin credenciales) |
| `/api/okx/live` | sí | cotizaciones en memoria (no llama a OKX) |
| `/api/okx/portfolio` | sí | cartera OKX DEMO del bot |
| `/api/okx/reconcile` | sí | contraste solo lectura con OKX DEMO (órdenes, ejecuciones, posiciones, saldo) |
| `/api/okx/chart?instId=&minutes=30..1440` | sí | velas de un instrumento OKX |
| `/api/okx/equity?hours=1..720` | sí | serie de patrimonio OKX DEMO |
| `/api/alerts/state` | sí | estado de alertas al teléfono |
| `/api/viability` | sí | seguimientos prospectivos de viabilidad (solo lectura) |
| `/neural/api/state` | sí | explorador neuronal (captura verificada) |
| `/neural/api/session`, `/neural/api/history/<símbolo>` | sí | alias de `/api/session` y `/api/history/` para el explorador neuronal |

## Rutas POST (sesión + origen + CSRF)

| Ruta | Cuerpo | Efecto |
|---|---|---|
| `/api/session/login` | `password` | crea la sesión (sin CSRF; con origen y límite de intentos) |
| `/api/session/logout` | — | cierra la sesión |
| `/api/control` | `action`, `id` | controles del servicio heredado; un fallo durable apaga entradas (503) |
| `/api/learning` | `action`, `selection`, `id` | acciones de aprendizaje del modelo heredado |
| `/api/legacy-spy` | acción | gestión de la posición SPY heredada |
| `/api/mexc/control` | `market`, `action` | iniciar u observar, pausar entradas, detener, cerrar posiciones (simulado) |
| `/api/mexc/order` | `market`, `id`, `order` | orden manual simulada con identificador idempotente |
| `/api/mexc/cancel` | `market`, `id` | cancela una orden simulada pendiente |
| `/api/mexc/protection` | `market`, `symbol`, `side`, `stop`, `take` | cambia el stop o el objetivo de una posición simulada |
| `/api/mexc/config` | `config` | guarda el perfil de riesgo (validado por `mexc.risk.validate`; los modos reales se rechazan) |
| `/api/mexc/policy` | `market`, `policy`, `version`, `confirm_experimental`, `follow_latest` | selecciona la política de decisión |
| `/api/mexc/settings` | `settings` | presupuesto de recursos del aprendizaje |
| `/api/mexc/learning` | `action` | controles del ciclo de aprendizaje |
| `/api/mexc/prepare-shutdown` | — | cierre seguro con recibo |
| `/api/okx/credentials` | `api_key`, `secret`, `passphrase` o `action=delete` | guarda (cifrado DPAPI) o borra la clave **demo** |
| `/api/okx/check` | — | comprobación de conexión y requisitos DEMO |
| `/api/okx/control` | `action`, `confirm` | observación y operaciones **demo** |
| `/api/okx/profile` | `profile` | perfil de riesgo OKX (validado; `okx_live` se rechaza) |
| `/api/okx/universe` | `universe` | ajustes del universo observado |
| `/api/alerts/control` | `action`, … | ajustes, emparejamiento y prueba de alertas |

## Rutas de la app Android (solo túnel USB)

`/api/mobile/pair/start`, `/api/mobile/pair/finish`, `/api/mobile/token`, `/api/mobile/ack`.

Se rechazan si traen cabecera `Origin` (un navegador) o si no vienen de `127.*`. El emparejamiento exige el código de un
solo uso que muestra el dashboard autenticado, y los recibos exigen un HMAC con la clave del dispositivo.
