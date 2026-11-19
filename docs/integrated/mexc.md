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

1. **Capital virtual total (USDT)** y **Asignado a futuros para margen**. Spot recibe el resto: un único presupuesto, sin duplicados.
2. **Presupuesto máximo por entrada:** viene con 10 USDT. Es la **exposición nominal + costos de entrada**, tanto en spot como en futuros. En futuros el apalancamiento solo determina el **margen** que exige esa exposición (margen ≈ nominal / apalancamiento); nunca convierte 10 USDT en 30, 50 o 100 de exposición.
3. **Pérdida por operación: stop sobre el precio (%)**. Es un disparador, no una garantía del precio de salida ni de la pérdida máxima. Un stop a s % del precio equivale a ≈ s × apalancamiento % del margen, más los costos; el formulario lo calcula mientras escribes.
4. **Take-profit %**, **salida por tiempo** y **límite global de posiciones** (spot + futuros).
5. **Limitar también la pérdida diaria global:** opción independiente. Desmárcala para no usar límite diario; el campo queda vacío y no se aceptan cifras sustitutas. Los perfiles v2 guardados con una pérdida diaria la conservan activa con su mismo valor.
6. **Mercados, símbolos, apalancamiento simulado y cortos.**
7. **Iniciar simulación automáticamente al conectar** y **Guardar configuración de simulación**.

Si el mínimo de un contrato no cabe en el presupuesto, ese símbolo aparece como **no operable** con el motivo. No se aumenta el importe ni se cambian los mínimos. Ejemplo con 10 USDT: 1 contrato de ETH_USDT vale ~18-30 USDT nominales y queda fuera; BTC_USDT (~6,4) y SOL_USDT (~7,5) caben con 1 contrato.

Cada posición de futuros muestra por separado:
- Exposición nominal, margen, apalancamiento, costos de entrada y presupuesto usado.
- Stop sobre el precio y la pérdida en el stop expresada sobre el margen.
- Pérdida estimada en el stop.

## Qué hace el bot solo

Con la opción activa, al arrancar el servidor (o al guardar la opción) se conecta a los datos. En cada mercado, antes de empezar o reanudar, comprueba:
- Datos recientes (15 s como máximo).
- Configuración válida.
- Libros coherentes.
- Ninguna orden de resultado incierto.

Después inicia la sesión y decide sin pedirte confirmación:

- **Entradas:** política `mexc-rules-v1`, con reglas explícitas y sin probabilidades. Cierre > EMA20 > EMA50 y retorno de 15 min positivo, o el espejo para cortos si están permitidos. Además exige spread ≤ 5 bps, rango de 30 min ≤ 3 %, 60 barras de calentamiento, barra reciente y 15 min de enfriamiento tras una salida. Si nada se cumple, no compra. **No usa el modelo de acciones.**
- **Límites:** presupuesto por entrada (nominal + costos), stop en cada posición, límite global de posiciones, una posición por subyacente (no abre BTC en spot y en futuros a la vez), margen y comisiones. El límite diario global solo se aplica si lo activas.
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

## Modelo neuronal cripto: estado real

**Decide hoy `mexc-rules-v1`**, una política de reglas sin probabilidades. El cerebro animado de la sección Cerebro es el MLP congelado de acciones: no decide en MEXC.

`mexc/neural.py` prepara un modelo propio, que **no decide órdenes**:
- **Contrato de variables** `mexc-nn-features-v1`: retornos de 1, 5, 15 y 60 minutos; volatilidad de 15 y 60; rango; volumen relativo; hora; en futuros, además, la última financiación liquidada. Las filas sin financiación conocida se descartan.
- **Objetivos a 15 minutos**, con entrada en la apertura siguiente:
  - Largo neto: retorno mayor que el costo de 0,12 % (2 × 0,05 % de comisión + 0,02 % de spread).
  - Corto neto: lo mismo en sentido contrario, solo en futuros.
- **Partición temporal:** 60 % entrenamiento, 20 % validación y 20 % prueba sellada, con embargo de 16 minutos.
- **Comparación** en validación contra la frecuencia previa y una regresión logística: Brier, log-loss y AUC.
- **Registro:** `runtime/mexc/models/<mercado>/<versión>/`, con manifiesto (procedencia, cortes y hashes de código y artefactos).

Datos disponibles:
- **Futuros:** 30 días de histórico público, con `python -m mexc.backfill --market futures --symbols BTC_USDT,SOL_USDT --days 30`.
- **Spot:** la API pública solo ofrece las últimas 500 barras de 1 minuto. La historia se acumula con la observación en vivo; se necesitan semanas.

Un candidato solo podrá decidir si mejora a las referencias en validación, se evalúa **una vez** en la prueba sellada y tú lo autorizas expresamente. Esa promoción todavía no está implementada.

## Pendiente

- Promoción y uso del modelo neuronal para decidir.
- Calibración de las probabilidades.
- Historia spot suficiente.
- Lectura opcional de una cuenta propia; nunca financiaría la simulación.
- Margen cruzado, modo one-way y profundidad del libro.
- Trading real: bloqueado.

Las pruebas técnicas no demuestran rentabilidad.
