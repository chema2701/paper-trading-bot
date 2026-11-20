# Cuenta externa OKX DEMO

Integración con **OKX Demo Trading**: el bot opera en tu cuenta demo de OKX, con los fondos virtuales que da OKX, y las órdenes aparecen en la plataforma (Trade → Demo Trading). Es una cuenta externa distinta de la **simulación local MEXC**. No se trasladan saldos, operaciones, datos ni modelos entre las dos.

## Garantías de seguridad

- **Solo demo.** El código fija el host REST documentado `https://openapi.okx.com` y la cabecera `x-simulated-trading: 1` en cada petición. Los WebSocket solo pueden ir a `wss://wspap.okx.com/ws/v5/{public,private,business}`. No hay parámetro, variable de entorno ni ajuste que cambie a producción.
- **Lista blanca de endpoints.** Solo los que usa la integración. Retiros, transferencias, depósitos y subcuentas no se pueden llamar.
- **Sin falsos éxitos.**
  - Una conexión fallida nunca pasa a producción, al simulador local ni a ejecuciones inventadas.
  - Si una orden se queda sin respuesta, se marca `uncertain` y se resuelve consultando OKX por `clOrdId`.
  - Cada orden lleva `expTime` (5 s), así que OKX la descarta si llega tarde. Cuando ha pasado ese plazo y OKX no la conoce, se marca `not_received`. Nunca se reenvía a ciegas.
- **Credenciales.**
  - Se escriben en el dashboard y se cifran con DPAPI de Windows (usuario actual) en `runtime/okx-demo/credentials.dpapi`, que Git ignora.
  - El navegador nunca recibe la clave. El estado solo muestra una huella SHA-256 corta.
  - Los registros del servidor no guardan peticiones.
  - No se escriben en chats ni en archivos del proyecto.
- **Las operaciones empiezan solo al pulsar «Iniciar operaciones demo»** y nunca se reanudan solas tras un reinicio. La observación y la gestión de posiciones abiertas sí se reanudan.

## Datos verificados en la documentación oficial (v5, leída el 20/11/2026)

| Tema | Dato |
|---|---|
| REST demo | `https://openapi.okx.com` + cabecera `x-simulated-trading: 1` |
| WebSocket demo | `wss://wspap.okx.com/ws/v5/public` · `/private` · `/business` |
| Firma | Base64(HMAC-SHA256(secret, timestamp + MÉTODO + ruta + cuerpo)), marca ISO en ms y tolerancia de 30 s (error 50102) |
| Login WS | `op: login`, firma sobre `timestamp(seg) + 'GET' + '/users/self/verify'`; sin datos durante 30 s se cae la conexión, por eso se envía `ping` cada 20 s |
| `clOrdId` | Hasta 32 caracteres alfanuméricos; único entre órdenes vivas |
| Tamaños | SPOT en moneda base; SWAP en contratos (`ctVal`); `lotSz`, `minSz` y `tickSz` por instrumento |
| TP/SL | `attachAlgoOrds`; se activan cuando la orden madre se ejecuta y corren en los servidores de OKX |
| Canal `fills` | Solo VIP4 o superior: se usan el canal `orders` y REST `/trade/fills` |
| `cancel-all-after` | 0 o 10–120 s. No se usa: las entradas son IOC y no quedan órdenes pendientes |
| Modos de cuenta | 1 Spot (sin perpetuos), 2 Futuros, 3 Multimoneda (compatibles), 4 Cartera (no compatible: aquí se usa margen aislado) |
| Instrumentos de la cuenta | `GET /api/v5/account/instruments?instType=…`: «instrumentos disponibles de la cuenta actual», 20 peticiones/2 s (añadido el 20/11 a la lista blanca, solo lectura) |
| Restricciones de clave | `/account/config` devuelve `perm` (read_only, trade, withdraw) e `ip`; no hay lista de instrumentos por clave |
| Cambio de modo | `POST /account/set-account-level` existe, pero «la primera vez de cada modo» debe hacerse en la web/app. No se usa ni está en la lista blanca |
| Límites WebSocket | 3 conexiones/s por IP; 480 suscripciones/bajas/login por hora y conexión; mensajes de suscripción ≤ 64 KB |
| No disponible en demo | Retiros, depósitos, compra/rescate, etc. (lista abierta de OKX) |

Sin verificar en la documentación: si las cuentas registradas en `my.okx.com` (EEA) o `app.okx.com` (EE. UU.) necesitan otro dominio también en demo. La comprobación de requisitos lo detectará como error de autenticación o de conexión.

## Clics exactos

1. Abre el panel con `Abrir-Paper.cmd` (el único lanzador) e inicia sesión.
2. **Mercado → Entorno → Cuenta externa OKX DEMO.** La vista MEXC sigue funcionando en segundo plano. Cambiar de vista no la detiene.
3. **1 · Configurar conexión demo**
   1. En okx.com abre Trade → Demo Trading → Personal Center → Demo Trading API → Create Demo Trading API Key.
   2. Permisos: **Read + Trade**, sin Withdraw.
   3. Define una passphrase.
   4. Para perpetuos, la cuenta demo debe estar en modo Futuros o Multimoneda (la primera vez se configura en la web o la app de OKX).
   5. Pega la API key, la Secret y la passphrase y pulsa **Guardar cifrada en este equipo**.
4. **Comprobar conexión y requisitos.** Revisa: reloj, mantenimiento, autenticación demo, permisos, modo de cuenta y de posición, saldo USDT, instrumentos *live*, comisiones reales, perfil de riesgo y ambos WebSocket. Vale 24 horas y para esa misma clave.
5. **Iniciar observación.**
   - Cotizaciones por WebSocket.
   - Velas de 1 minuto.
   - Universo de spot y perpetuos USDT ordenado por volumen; no se limita a BTC.
   - Historial para entrenamiento y tasas de financiación.
6. **Iniciar operaciones demo** y confirma. Desde ese momento el bot opera 24/7, fines de semana incluidos, mientras la sesión siga activa. Solo entra cuando se cumplen la señal y todas las restricciones.
7. **Pausar operaciones** detiene las entradas y sigue gestionando las salidas. **Cerrar posiciones del bot…** cierra con órdenes IOC solo las posiciones que abrió el bot.

## Reglas de operación

- **Presupuesto.** Como máximo 10 USDT por entrada, contando exposición nominal y comisión estimada de entrada. La comisión es la real de la cuenta, de `/account/trade-fee`.
- **Apalancamiento.** Solo fija el margen (margen aislado con `set-leverage`); no multiplica el presupuesto.
- **Tamaño.** Se ajusta a `lotSz`, `minSz`, `ctVal` y `tickSz` reales. Si la orden mínima no cabe en 10 USDT, la entrada se descarta y se muestra el motivo. Por ejemplo, ETH-USDT-SWAP con 1 contrato de 0,1 ETH cuesta unos 300 USDT.
- **Posiciones.** Varias a la vez dentro del límite global. Solo una por subyacente, sea spot o perpetuo.
- **Stop y objetivo.** Se adjuntan a cada entrada (`attachAlgoOrds`).
  - Si después de la ejecución OKX muestra el algo pendiente, la protección es **Nativa en OKX**.
  - Si no, es **Local** y solo funciona con este equipo encendido. El panel lo indica.
- **Otras salidas.** Tiempo máximo y reversión (regla okx-rules-v1). Límite diario opcional del perfil.
- **Cotizaciones.** Con una cotización de más de 10 s no hay nuevas entradas ni salidas locales; la protección nativa sigue activa. Si falta el dato del WebSocket se usa REST `/market/ticker`, nunca valores inventados.
- **Mantenimiento.** Si OKX tiene un mantenimiento en curso (`/system/status`), no hay nuevas entradas.
- **Fuente de verdad.** Los estados de orden y las ejecuciones vienen de OKX: canal `orders`, `/trade/order` por `clOrdId` y `/trade/fills`. Las ejecuciones parciales se registran tal cual.
- **No operes a mano** en la cuenta demo los mismos instrumentos que el bot. Una ejecución sin `clOrdId` del bot en el lado de cierre se interpreta como salida nativa de su posición.

## Perfil de riesgo

`config/okx-demo.local.json` (Git lo ignora) se crea una sola vez a partir de los campos compatibles del perfil MEXC. Después es independiente: cambiar el perfil MEXC no cambia el de OKX. Las diferencias aparecen en el panel (capital virtual, símbolos, apalancamiento, arranque automático y comisiones). El historial de cambios se guarda en `config/okx-demo-history/*.local.json`.

## Datos y aprendizaje

- **Datos OKX.** `observation-data/okx-demo/{spot,futures}/{bars,backfill}/<instId>/` y `futures/funding/`. Siguen el mismo formato que el entrenador, en una raíz separada de MEXC.
- **Diario.** `runtime/okx-demo/journal.sqlite3` guarda órdenes, ejecuciones, posiciones, eventos y patrimonio. Cada fila lleva `platform=okx` y `environment=demo`.
- **Aprendizaje.** El ciclo propio (`runtime/okx-demo/learning`, `runtime/okx-demo/models`) reutiliza la canalización auditada de `mexc.trainer`, lanzada con `python -m okx.train`:
  - partición temporal;
  - prueba sellada solo con datos posteriores a cualquier prueba ya examinada;
  - criterios de publicación.
- **Nombres de paquete.** Los paquetes de OKX se llaman `okx-demo-mlpcal-…` y nunca se cargan como modelos MEXC. El único cambio en `mexc/` es que `candidate.KIND` se lee de `PAPER_MODEL_KIND` y, por defecto, sigue siendo `mexc-mlpcal`.
- **Política actual.** Reglas experimentales `okx-rules-v1`. No se aplica ningún modelo MEXC a OKX. Usar un modelo OKX publicado para decidir queda pendiente.
- **Ritmos.** El entrenamiento es por lotes, con presupuesto y en un proceso de baja prioridad; recibir datos continuamente no significa reentrenar.

## ¿Qué pasa si cierro la computadora?

- **Sigue funcionando en OKX:** las posiciones siguen abiertas en tu cuenta demo, y los stops y objetivos marcados como nativos siguen activos en los servidores de OKX.
- **Se detiene:**
  - las nuevas entradas;
  - las salidas por tiempo o por reversión;
  - la protección local, si alguna posición la tiene.
- **Al volver:**
  1. se reconcilia con OKX;
  2. se gestionan las posiciones abiertas;
  3. no hay nuevas entradas hasta que pulses Iniciar operaciones demo.

## Cartera, universo ampliado y actualización continua (20/11/2026, RELEASE `paper-20261120-okx-portfolio-v1`)

**Dónde está cada cosa**

- **Cartera** (menú izquierdo) es ahora la cartera de la cuenta OKX DEMO: resumen (patrimonio y efectivo de la cuenta, exposición, margen, no realizado, realizado y comisiones del bot, con hora de actualización), tabla de posiciones, gráfica grande, otros activos de la cuenta, órdenes y ejecuciones, historial y costos. Alpaca/SPY queda al final, plegado y separado («Antecedente Alpaca PAPER · SPY»). La simulación MEXC sigue en Mercado.
- **Mercado → Cuenta externa OKX DEMO** conserva conexión, comprobación, observación, operaciones, pausas, «Decisiones y motivos de espera», datos y perfil. La cartera ya no se duplica: hay un resumen corto con el botón **Abrir Cartera →**, y Cartera enlaza de vuelta a Mercado.
- Ver, ordenar, filtrar o elegir una gráfica solo hace consultas GET al servidor local: nunca abre, cierra ni cancela operaciones.

**Tabla de posiciones**: símbolo y nombre, spot o perpetuo, largo o corto, minigráfica de cierres reales de 1 minuto, cantidad (contratos y su equivalente), entrada media, precio de valoración con su base (compra/bid para largos, venta/ask para cortos), fuente y antigüedad, nominal actual y de entrada, G/P no realizada en USDT y en % sobre el nominal de entrada (sin comisión de cierre), margen y apalancamiento (de OKX; estimado si OKX aún no lo informó), stop, objetivo y protección (nativa en OKX o local). Se puede ordenar por columna, filtrar por texto, tipo, dirección y resultado. Al pulsar una fila se dibuja la gráfica grande con ejecuciones, entrada, stop, objetivo y la última cotización. Las ejecuciones parciales se marcan como «parcial».

**Atribución**: patrimonio y efectivo son los de la cuenta demo completa (incluyen los fondos iniciales de OKX). Resultados, exposición, margen y comisiones «del bot» salen solo de las ejecuciones de órdenes del bot. La tabla «Otros activos y posiciones de la cuenta demo» muestra por moneda la parte del bot y la no atribuida, y los perpetuos que no abrió el bot. Las tasas de financiación no se incluyen en los resultados.

**Actualización continua**: con Cartera visible, el panel pide cada segundo `/api/okx/live`, que solo lee memoria del servidor (posiciones en caché y cotizaciones ya recibidas por WebSocket/REST): no consulta a OKX y no espera al ciclo de operaciones. La cartera completa se pide cada 10 s y la gráfica cada minuto. La conciliación privada con OKX sigue cada 10 s, como antes. Se muestran cotizaciones antiguas (> 10 s), WebSocket desconectado, observación detenida y falta de conexión con el servidor local; nunca se rellenan valores. Con la pestaña oculta el panel deja de pedir datos; el bot sigue gestionando en el servidor.

**Universo**: la tarjeta «Universo que analiza el bot» (Mercado → OKX DEMO) muestra por mercado solicitados / observados, elegibles, catálogo (live y disponibles para la cuenta según `GET /account/instruments`), cuántos reciben cotización reciente, posiciones abiertas y cupos libres, reglas frente a cobertura neuronal (0: no hay modelo OKX publicado y ningún modelo MEXC se aplica a OKX), limitaciones, activos observados y descartados con su motivo. Selección: todo el catálogo USDT por volumen 24 h, con filtros de estado live, disponibilidad para la cuenta, volumen ≥ 10 000 USDT, spread ≤ 50 pb, profundidad en el mejor precio ≥ presupuesto y orden mínima ≤ 10 USDT con comisión. Los instrumentos con posición abierta se vigilan siempre aunque salgan de la selección. Ajustes persistentes en el formulario de la misma tarjeta (spot y perpetuos 0–60, actualización 5–240 min; se guardan en `config/okx-demo.local.json` con copia en `config/okx-demo-history/`). Guardar no abre ni cierra operaciones. **Objetivo configurado el 20/11 a petición del propietario: 60 spot y 60 perpetuos, cada 30 min.**

**Recursos y límites de OKX**: las velas de 1 minuto se piden en un hilo de datos separado del ciclo de operaciones (máx. 20 peticiones por pasada, primero los instrumentos con posición). Con 120 instrumentos son ~2 peticiones públicas por segundo, por debajo del límite de OKX; el panel muestra la duración del ciclo de gestión y del hilo de datos. Las cotizaciones de respaldo REST usan una sola petición `/market/tickers` por tipo para el universo (y `/market/ticker` solo para posiciones abiertas). WebSocket público: 120 suscripciones en una conexión (OKX: máx. 480 peticiones de suscripción por hora y conexión, mensajes ≤ 64 KB; se envían en lotes de 50).

**Cuenta en modo Spot**: la comprobación muestra ahora «Perpetuos operables: NO» como advertencia, y la tarjeta de universo indica «Perpetuos: solicitados 60, observados 0». Para operar perpetuos hay que cambiar la cuenta demo a modo Futuros o Margen multimoneda **en la web o la app de OKX** (según la documentación, la primera vez de cada modo solo se puede hacer allí). Este programa nunca cambia el modo ni los permisos. **[CORREGIDO el 20/11, ver la sección siguiente]** La afirmación anterior de que OKX no restringe instrumentos por clave era falsa: OKX rechazó órdenes con 50123 (cripto no autorizada para la clave).

**Límites fijos**: el perfil OKX rechaza más de 10 USDT por entrada (nominal + comisión estimada) y más de 10 posiciones simultáneas. Analizar más activos no abre más operaciones.

## Permisos de la clave, requisitos por mercado y aprendizaje verificable (20/11/2026, RELEASE `paper-20261120-okx-permissions-v1`)

**Causa confirmada de los rechazos.** Entre las 07:40 y las 11:36 UTC del 20/11 el diario registró 437 entradas del bot. Solo se ejecutaron órdenes de BTC-USDT, ETH-USDT y SOL-USDT (19 ejecutadas y 1 IOC cancelada). Las otras 417 fueron rechazadas con `50123: This API Key does not have trading permission for the Crypto` en 21 criptomonedas (WLD, OKB, XRP, XMU, LTC, AVAX, LINK, INJ, SUI, ETHFI, ONDO, SHIB, ETC, UNI, NEAR, HBAR, JUP, XAUT, BCH, API3, ICP). Se repitieron cada ciclo porque nada recordaba el rechazo. La FAQ oficial de la API de OKX (https://www.okx.com/en-us/help/api-faq) explica 50123 como «la clave API no tiene permiso para operar esa cripto». `GET /api/v5/account/config` solo devuelve permisos generales (`perm`: read_only/trade/withdraw) e IP. **No existe una consulta oficial documentada que liste las criptomonedas o mercados autorizados por clave.** Por eso:

- Distinguimos **existentes** (catálogo público), **disponibles para la cuenta** (`GET /account/instruments`), **observados** (universo) y **autorizados para esta clave**. Esto último solo se sabe por la respuesta de OKX a una orden: aceptada = `autorizado`; 50123/50124 = `bloqueado`; sin órdenes = `sin verificar`. Tener cotización, liquidez o caber en 10 USDT no lo convierte en operable.
- Un rechazo por permisos bloquea **nuevas entradas** de ese instrumento (`okx/authorization.py`, archivo derivado `runtime/okx-demo/authorization.json`, reconstruido en solo lectura desde el diario al primer arranque). La orden no se repite. Las **salidas** de posiciones abiertas nunca se bloquean.
- Mercado → OKX DEMO → «Autorización por instrumento» → **Volver a comprobar permisos**: marca los bloqueados como «por volver a comprobar». No envía nada. Cada uno se intenta **una sola vez** con la próxima señal (operaciones iniciadas); si OKX lo vuelve a rechazar, queda bloqueado otra vez.

**Comprobación separada.** «Comprobar conexión y requisitos» muestra cuatro bloques: conexión y autenticación, Spot (habilitado/bloqueado), Perpetuos (habilitado/bloqueado, con el motivo: en modo Spot OKX no permite perpetuos) y autorización por instrumento (con evidencia, bloqueados, el resto sin verificar). «Aprobada» significa ahora: conexión correcta **y** al menos un mercado habilitado. Spot puede usarse con los perpetuos bloqueados. El programa nunca cambia el modo de cuenta.

**Universo verificable.** Cada mercado muestra solicitados / observados / operables ahora, existentes, disponibles para la cuenta, elegibles, y los recuentos por motivo: modo de cuenta, perfil, cuenta, estado, liquidez (volumen 24 h o profundidad), spread, orden mínima > 10 USDT (nominal + comisión), datos, cupo (límite técnico 60) y permiso de la clave. El objetivo 60/60, los 10 USDT por entrada y las 10 posiciones no cambian. No se relajan filtros para llenar el cupo.

**Modelo, Cerebro, Históricos y Actividad por entorno.** Estas vistas tienen el mismo selector de entorno que Mercado. Con «Cuenta externa OKX DEMO» seleccionada:
- Modelo muestra el ciclo de OKX: etapa real, intentos frente a entrenamientos completos (un intento detenido por «datos insuficientes» no cuenta como entrenamiento), último intento con su resultado, requisitos pendientes por mercado, próxima comprobación, candidatos OKX y la **política que decide** (`okx-rules-v1`). Publicar un candidato no lo selecciona.
- Cerebro indica la plataforma y que no existe modelo neuronal OKX. El cerebro 3D sigue siendo el modelo MEXC, rotulado como antecedente que no controla OKX.
- Históricos muestra las posiciones cerradas y el último contraste con OKX. Actividad muestra el diario OKX. Los antecedentes Alpaca/SPY y MEXC quedan rotulados y se ven con el entorno MEXC.

**Aprendizaje: estado real.** Único intento: spot, 08:44 UTC, `datos_insuficientes` («ningún símbolo con 2000 barras de 1 min»). Es un intento, no un entrenamiento. El entrenador común (`mexc/neural.py`) **no usa histórico descargado de spot**: spot solo aprende de velas recibidas en vivo. Hace falta al menos un símbolo con 2000 barras, 7 días con datos, 20000 filas de entrenamiento, 2000 de validación y 3000 filas nuevas para la prueba sellada. Con la observación detenida no se recopila nada. En modo Spot no hay perpetuos observados, así que tampoco hay histórico de perpetuos. No se reducen criterios ni se reutilizan pruebas examinadas. La etiqueta de espera decía «observación MEXC»; ahora dice «OKX DEMO» (MEXC sin cambios).

**Contraste con OKX (solo lectura).** Cartera → Órdenes → «Contrastar con OKX (solo lectura)» (`GET /api/okx/reconcile`, máximo una vez cada 30 s; informes en `runtime/okx-demo/reconcile/`). Línea de comandos: `python -m okx.reconcile --runtime runtime/okx-demo --out <carpeta-nueva>` (diario abierto en solo lectura). Compara por clOrdId/ordId/tradeId el estado, la cantidad ejecutada, el precio medio, la comisión y su moneda (`orders-history`, `fills-history`), las posiciones (`account/positions`) y el saldo. Verifica también que las rechazadas no existan en OKX. Clasifica: rechazada, cancelada sin ejecución, cancelada con ejecución parcial, parcialmente ejecutada, ejecutada, viva, incierta. Separa el movimiento neto del bot de los fondos iniciales de la demo. `fills-history` se añadió a la lista blanca solo como GET.

**Resultado del contraste real del 20/11:** no se pudo completar. OKX respondió `50110` («tu IP no está en la lista blanca de IP de la clave») a la primera consulta privada de solo lectura. La comprobación de las 07:39 UTC decía «sin IP vinculada», así que la lista blanca de la clave se cambió después en OKX o cambió la IP pública de este equipo. El archivo de la clave cifrada local no cambió. Mientras dure, cualquier consulta privada (y por tanto la observación y la gestión) fallará con 50110. La comprobación ya explica ese código.

**Pasos para el propietario en OKX Demo (no los hace este programa).** OKX no documenta esta pantalla en su API; los nombres pueden variar ligeramente. Web de OKX → iniciar sesión → *Trade* → *Demo Trading* → menú de perfil → *Demo Trading API* (o *Personal Center → Demo Trading API*). En la clave usada por el bot, *Edit*: (1) en permisos mantener **Read** y **Trade**, sin **Withdraw**; (2) si hay una sección de mercados, incluir **Spot** (y **Perpetual/Swap** si se quiere usar perpetuos); (3) si hay una lista de **criptomonedas permitidas**, añadir las que se quiera operar o elegir todas; (4) en **IP**, añadir la IP pública actual de este equipo o quitar la restricción; (5) confirmar con tu verificación de seguridad. Después, en el dashboard: «Comprobar conexión y requisitos» y luego «Volver a comprobar permisos». Para perpetuos: en *Demo Trading*, ajustes de la página de trading → *Account mode* → **Futures** (o *Multi-currency margin*). No pegues la clave en ningún chat. Si OKX obliga a crear una clave nueva, pégala solo en el formulario del dashboard («Configurar conexión demo»).

**Pruebas.** `tests/test_okx_permissions.py` (12, OKX falso que reproduce la forma de la respuesta 50123 real): rechazo bloqueado sin repetición, autorizados que siguen operando y salidas nunca bloqueadas, «volver a comprobar» con un solo intento, reconstrucción desde el diario, recuentos del universo sin relajar filtros, secciones de la comprobación en modo Futuros y Spot sin ningún POST, intentos frente a entrenamientos, política operativa, contraste que clasifica y detecta diferencias sin enviar órdenes, envoltorio solo lectura. `tests/test_okx_portfolio_ui.js` amplía el DOM (secciones, autorización, motivos, clases de órdenes, vistas por entorno, solo GET). La prueba anterior que exigía la frase falsa se corrigió. Sin red real en las pruebas.

## Estado de entrega (20/11/2026)

- **Implementado y comprobado en entorno aislado (OKX falso, sin red):**
  - fijación a demo y lista blanca;
  - firma con el formato documentado;
  - cálculo de tamaños y descarte por mínimos;
  - entrada IOC con TP/SL adjunto;
  - margen aislado;
  - respuesta perdida conciliada sin reenviar;
  - orden nunca recibida (`not_received`);
  - ejecución parcial;
  - cierre por stop nativo sin duplicados;
  - salida no ejecutada que deja protección local (nunca sin protección);
  - credenciales ausentes del estado y de los eventos;
  - DPAPI real (ida y vuelta);
  - comprobación que detecta una clave que no es demo;
  - arranque solo con clic y sin reanudación;
  - cotización antigua bloqueada;
  - separación de diarios y carpetas;
  - nombres de modelo OKX;
  - códec WebSocket (máscara, ping/pong, fragmentos).

  Son 22 pruebas en `tests/test_okx_demo.py`. Además, la interfaz se revisó en escritorio y móvil con `tests/okx_preview.py`, que usa el OKX falso y datos inventados. Esto **no** es una confirmación de OKX.
- **Preparado, pendiente de tus credenciales demo:**
  - la comprobación real de conexión y lectura (autenticación, saldo, instrumentos, comisiones y WebSockets);
  - la primera prueba controlada desde el dashboard.
- **Esperando datos:** velas propias de OKX para las reglas (calentamiento de 60 velas de 1 minuto por instrumento), historial y funding para el primer entrenamiento de un candidato OKX.
- **No compatible:**
  - cuentas en modo Spot para perpetuos (hay que cambiar a modo Futuros);
  - modo Margen de cartera;
  - perpetuos inversos o no liquidados en USDT;
  - cortos en spot;
  - canal `fills` en WebSocket (requiere VIP4).
