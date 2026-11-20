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

- **Entradas:** la política seleccionada para ese mercado (por defecto `mexc-rules-v1`, con reglas explícitas y sin probabilidades; ver «Política de decisión por mercado»). Reglas: Cierre > EMA20 > EMA50 y retorno de 15 min positivo, o el espejo para cortos si están permitidos. Además exige spread ≤ 5 bps, rango de 30 min ≤ 3 %, 60 barras de calentamiento, barra reciente y 15 min de enfriamiento tras una salida. Si nada se cumple, no compra. **No usa el modelo de acciones.**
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

## Política de decisión por mercado (selección del propietario)

En **Cripto MEXC → Quién decide** eliges, para cada mercado, entre:

- **Reglas experimentales `mexc-rules-v1`** (valor por defecto).
- **Candidato neuronal cripto** calibrado y evaluado en la prueba sellada, si existe para ese mercado. Exige marcar que es un **experimento con dinero simulado, no validado**.

Para cambiarla, el mercado debe estar pausado o detenido. La selección se guarda en `runtime/mexc/policy-selection.json` (con historial en `policy-selection-history.jsonl` y un evento `policy_selected` en el libro), se conserva al reiniciar y **no inicia la sesión**: la pausa o parada del propietario sigue vigente hasta pulsar **Iniciar sesión simulada**. Las posiciones abiertas se gestionan con la política que las abrió (evento `entry_decision`).

**Spot no tiene candidato neuronal**: no hay historia spot suficiente y nunca se usa el modelo de futuros para spot. Spot sigue con reglas.

### Qué hace el candidato neuronal cuando está seleccionado

1. Carga el paquete solo si su estado es `evaluado_prueba_sellada`, su contrato coincide con el código y los SHA256 de pesos, `selection.json` y `sealed-test.json` coinciden con el manifiesto. Si falla, el mercado **no opera** y lo muestra; no recurre a las reglas.
2. Por cada barra cerrada de 1 min y símbolo entrenado calcula las variables `mexc-nn-features-v1` y las probabilidades calibradas de «largo neto» y «corto neto» (horizonte 15 min, costo 0,12 %).
3. **Registra el pronóstico antes de decidir** en `runtime/mexc/forecasts/<mercado>/forecasts-<día>.jsonl` (append + fsync): fecha, modelo, contrato, variables de entrada, hash de las 61 barras, financiación usada, probabilidades calibradas y brutas, umbrales, caducidad (cierre de barra + 120 s) y vencimiento del resultado. El resultado se añade después, en `outcomes-<día>.jsonl`, sin reescribir el pronóstico.
4. Entra solo si la probabilidad supera el **umbral congelado**, el pronóstico no ha caducado, el spread es ≤ 2 pb (lo incluido en el costo) y han pasado 16 min desde la última salida del símbolo. Después aplica los mismos límites que las reglas: presupuesto por entrada (nominal + costos), stop por operación, take-profit, límite global, una posición por subyacente y pérdida diaria opcional.
5. Sale por stop, take-profit, horizonte de 15 min o tiempo máximo configurado. Cada decisión y orden indica la política o el modelo que la produjo.

## Candidato neuronal cripto: resultado real (19/11/2026)

`mexc-mlpcal-futures-20261120T002136Z` (futuros; BTC_USDT, ETH_USDT, SOL_USDT):

- **Pesos reutilizados** del entrenamiento base `mexc-mlp-futures-20261119T154147Z` (MLP 16-8; nunca pesos de acciones). Se verificó su hash, se reconstruyó el mismo conjunto (129 392 filas, mismos cortes y mismo hash de la prueba sellada) y los pesos reprodujeron el Brier de validación del base.
- **Calibración Platt** en la primera mitad de validación (12 867 filas); **umbrales** elegidos en la segunda mitad (12 918 filas) con una regla fijada de antemano (≥ 50 operaciones sin solapamiento y media neta > 0; mayor estadístico t). `selection.json` se congeló y se registró su hash **antes** de abrir la prueba sellada, que se evaluó **una vez** (25 871 filas).
- **Ningún umbral cumplió la regla** en largo ni en corto: los umbrales quedaron vacíos y el candidato **no abre posiciones**. Registra pronósticos y decide «esperar» con ese motivo.
- Brier (selección → prueba sellada), largo: MLP calibrado 0,1976 → 0,2212; logística 0,1960 → 0,2173; frecuencia 0,1974 → 0,2216. Corto: 0,2233 → 0,2326; 0,2137 → 0,2289; 0,2217 → 0,2376. AUC sellada MLP 0,53 / 0,54 frente a logística 0,57 / 0,58. **El MLP no supera a las referencias.**
- Referencia `mexc-rules-v1` con el mismo costo y salida a 15 min (sin stop): media neta de −10 a −15 pb por operación en selección y en la prueba sellada (cientos de operaciones). Las reglas tampoco muestran ventaja.
- Prueba en vivo aislada con datos públicos reales: pronósticos registrados por barra, decisiones «esperar», 0 órdenes, 93 peticiones GET públicas.

Archivos: `runtime/mexc/models/futures/<versión>/` (manifest, selection, sealed-test, pesos); informe `runtime/mexc/reports/candidate-build-20261119.json`. Reproducción: `python -m mexc.candidate --market futures --base mexc-mlp-futures-20261119T154147Z` crea una versión nueva; la prueba sellada de una versión no se reevalúa.

El cerebro animado de la sección **Cerebro** es el MLP congelado de acciones (Alpaca, consulta) y **no** corresponde a ninguna política MEXC; la sección muestra qué decide en cada mercado.

## Pendiente

- Un candidato con ventaja demostrada: con 30 días de futuros no existe. Más historia (la observación en vivo la acumula) o variables nuevas exigirían un entrenamiento y una prueba sellada nuevos.
- Historia spot suficiente para un candidato spot propio.
- Lectura opcional de una cuenta propia; nunca financiaría la simulación.
- Margen cruzado, modo one-way y profundidad del libro.
- Trading real: bloqueado.

Las pruebas técnicas no demuestran rentabilidad.
