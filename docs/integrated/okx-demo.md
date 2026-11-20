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
