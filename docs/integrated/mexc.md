# MEXC spot y futuros · simulación automática con datos reales

MEXC es la plataforma operativa del bot, **solo con dinero simulado**. Los datos de mercado son públicos y reales; todas las órdenes se ejecutan en un venue simulado local. **No existe ninguna ruta que envíe órdenes, cancelaciones, transferencias ni retiros a MEXC**, y no hace falta cuenta ni API key para simular.

Alpaca queda en **modo consulta**: se conservan sus datos, el libro, el lote SPY y la observación, pero «Iniciar operaciones» y «Solo salidas» están bloqueados. Alpaca no tiene posiciones propias gestionadas, así que nada queda sin atender.

## Arranque

```powershell
& 'C:\Users\jmns2\Documents\Codex\2026-11-05\trading-bot-dashboard-8c1cce6\repositorio\candidata-paper-v1\Abrir-Paper.cmd'
```

Abre `http://127.0.0.1:8792/`, inicia sesión y entra en **Cripto MEXC**.

## Configuración inicial (una vez)

En **Capital virtual y riesgo**:

1. **Capital virtual total (USDT)** y **Asignado a futuros como margen**. Spot recibe el resto: un único presupuesto, sin duplicados.
2. **Importe por entrada:** viene con 10, tu objetivo. En spot es el importe con comisión incluida; en futuros es el margen más la comisión, y la exposición es margen × apalancamiento.
3. **Límite global de posiciones** (spot + futuros), **stop %** (pérdida por operación), **take-profit %**, **salida por tiempo** y **pérdida diaria máxima global**.
4. **Mercados y símbolos** (por ejemplo `BTCUSDT, ETHUSDT` y `BTC_USDT, ETH_USDT`), **apalancamiento simulado** y si se permiten **cortos** en futuros.
5. **Iniciar simulación automáticamente al conectar**, si quieres que el bot arranque solo.
6. **Guardar configuración de simulación.** Se valida y se guarda en `config/mexc-sim.local.json`; la versión anterior queda en `runtime/mexc/config-history/`.

Ningún campo se rellena por su cuenta, salvo el 10 de entrada que pediste. La configuración solo se cambia con la simulación detenida. Una vez creado un libro, su capital no se reinicializa.

## Qué hace el bot solo

Con la opción activa, al arrancar el servidor (o al guardar la opción) se conecta a los datos. En cada mercado, antes de empezar o reanudar, comprueba:
- Datos recientes (15 s como máximo).
- Configuración válida.
- Libros coherentes.
- Ninguna orden de resultado incierto.

Después inicia la sesión y decide sin pedirte confirmación:

- **Entradas:** política `mexc-rules-v1`, con reglas explícitas y sin probabilidades. Cierre > EMA20 > EMA50 y retorno de 15 min positivo, o el espejo para cortos si están permitidos. Además exige spread ≤ 5 bps, rango de 30 min ≤ 3 %, 60 barras de calentamiento, barra reciente y 15 min de enfriamiento tras una salida. Si nada se cumple, no compra. **No usa el modelo de acciones.**
- **Límites:** USD por entrada, límite global de posiciones, una posición por subyacente (no abre BTC en spot y en futuros a la vez), pérdida diaria global, margen y comisiones.
- **Mantenimiento y salidas:**
  - El stop y el take-profit se fijan al entrar. En spot son locales, porque la API no ofrece órdenes stop; en futuros, TP/SL por posición sobre el precio justo.
  - Salida por tiempo.
  - Salida por reversión de tendencia, tras 5 minutos de permanencia mínima.
  - Financiación y liquidación aislada simuladas.
- **Duplicados:** cada orden lleva un id determinista (por barra, por posición o por minuto). Una respuesta perdida queda «incierta», bloquea nuevas órdenes y se resuelve solo consultando. Al reiniciar se recuperan posiciones y órdenes sin reenviarlas.
- **Desconexión:** sin datos no decide. Al volver, si hubo exposición, revisa las barras reales del hueco y ejecuta los stops, take-profit o liquidaciones que se tocaron dentro de él. Después reanuda automáticamente.

**Pausar nuevas órdenes** y **Detener sesión** siguen disponibles. Tu pausa o parada **persiste**: el arranque automático no la anula, ni siquiera tras reiniciar, hasta que pulses **Iniciar sesión simulada**.

## Seguridad: ninguna orden alcanza MEXC

- El único cliente de red (`mexc/public.py`) solo hace GET a rutas públicas en lista blanca. No tiene firma, claves ni métodos POST, DELETE o PUT.
- Las pruebas registran cada petición real de `urllib` durante sesiones automáticas con compras y salidas. Todas son GET a `api.mexc.com`, por rutas públicas, sin cuerpo ni cabeceras de clave.
- Un barrido del código del paquete confirma que no aparecen rutas `/private/`, `/api/v3/order`, `/capital/`, `withdraw(`, `transfer(` ni firmas HMAC.
- La prueba en vivo con datos reales hizo 76 peticiones: todas GET públicas.

## Documentación oficial y límites (revisada el 19/11/2026)

- No hay testnet ni sandbox documentados; por eso el simulador es local.
- La API spot no tiene stops ni OCO (`STOP_MARKET` es solo de consulta). En vivo, BTC, ETH y SOL solo admiten `LIMIT`, `MARKET` y `LIMIT_MAKER`.
- Futuros por API: con KYC, todos los pares salvo Innovation Zone (anuncio del 31/03/2026). Comisiones API 0.01 % y 0.05 %; el simulador cobra la mayor entre esta y la del contrato.
- México no aparece en la lista de países prohibidos del acuerdo de usuario. Esto no verifica tu cuenta.

### Aproximaciones del simulador

- Solo el mejor nivel del libro.
- Los futuros se llenan completos al mejor precio.
- Margen aislado y modo hedge únicamente.
- Mantenimiento con el nivel de riesgo 1.
- La liquidación aproximada pierde todo el margen.
- Las comisiones de spot se cobran en USDT.
- La reconstrucción de huecos usa barras del último precio (en vivo se usa el precio justo).
- USDT se trata como USD.

## Pendiente

- Lectura opcional de una cuenta propia: necesita una clave de solo lectura y no está implementada. La simulación no la necesita y nunca usaría sus fondos.
- Modelo cripto evaluado; `mexc.research` solo prepara datos y referencias.
- Margen cruzado, modo one-way y profundidad del libro.
- Trading real: bloqueado.

Las pruebas técnicas no demuestran rentabilidad.
