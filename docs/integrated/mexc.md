# MEXC spot y futuros · simulación automática con datos reales

MEXC es la plataforma operativa del bot, **solo con dinero simulado**. Los datos de mercado son públicos y reales; todas las órdenes se ejecutan en un venue simulado local. **No existe ninguna ruta que envíe órdenes, cancelaciones, transferencias ni retiros a MEXC**, y no hace falta cuenta ni API key para simular.

Alpaca queda en **modo consulta**: se conservan sus datos, el libro, el lote SPY y la observación, pero «Iniciar operaciones» y «Solo salidas» están bloqueados. Alpaca no tiene posiciones propias gestionadas, así que nada queda sin atender.

## Centro de operaciones (vista Mercado)

Mercado es la plataforma principal. Desde ahí, sin entrar en otro módulo:

- **Iniciar observación**, **Iniciar operaciones simuladas** (observa si hace falta e inicia spot y futuros), **Pausar nuevas entradas (conserva salidas)** y **Detener sesión…** con un cuadro que explica las consecuencias exactas: no se abre nada, *se dejan de gestionar* stop, take-profit y salidas por tiempo/horizonte, las posiciones y órdenes se conservan, no se reanuda sola. **Preparar cierre seguro** pausa entradas, copia los libros a `runtime/mexc/shutdown-backups/<fecha>/`, guarda `runtime/mexc/shutdown-receipt.json` y explica cómo cerrar con Ctrl+C.
- **Terminal** (plegable, usable en celular): patrimonio total, efectivo disponible, capital invertido (spot, al costo), margen utilizado, resultado realizado y no realizado, curva de patrimonio persistente (`runtime/mexc/equity/*.jsonl`), gráfica de velas con volumen y rangos 1 h/6 h/24 h/7 d, marcadores ▲ entrada / ▼ salida simuladas, líneas de entrada/stop/take-profit/liquidación estimada, y la tabla de **todas** las operaciones abiertas (activo, mercado, dirección, apertura, cantidad, nominal, entrada, valoración, margen y apalancamiento, stop, take-profit, ganancia o pérdida en USDT y %, comisiones pagadas frente a comisión de cierre estimada, financiación). Al elegir una fila se muestra su activo y sus operaciones en la gráfica.
- **Activos analizados**, **Quién decide**, **Universo**, órdenes, ejecuciones/comisiones, eventos y errores. Configuración, orden manual, reglas y capacidades quedan en el bloque plegable técnico. Alpaca y SPY son antecedentes plegados al final de Mercado y en Cartera/Estado; no inician nada ni tocan sus archivos.

### Contabilidad y valoración (los libros siguen siendo la fuente de verdad; `mexc/portfolio.py` solo lee)

- Spot: `patrimonio = efectivo + Σ(bid × cantidad − comisión de venta estimada)`. Una compra no es una pérdida: pasa a «capital invertido» al costo (incluye la comisión de entrada). `efectivo + costo abierto = capital inicial + realizado`.
- Futuros: `patrimonio = billetera + Σ(ganancia no realizada − comisión de cierre estimada)`. El margen sigue dentro de la billetera: no es ganancia ni dinero extra. Largos se valoran al bid, cortos al ask; el precio justo se informa aparte (es la base de stop/take-profit). Realizado = ejecuciones (con comisiones) + financiación + liquidaciones simuladas, y cuadra con la billetera.
- Porcentajes: spot sobre el costo pagado; futuros sobre el margen (el apalancamiento ya está en la ganancia, no se multiplica otra vez); también se da el % sobre el nominal.
- Spot y futuros son libros separados: el capital se reparte, no se duplica. Con cotización antigua (>90 s) se conserva la última valoración con aviso y **no se guarda** historial; nunca se inventan movimientos.

### Universo automático (`mexc/universe.py`)

Cuatro GET públicos masivos descubren todos los pares USDT; filtros verificables con motivo: habilitado/compatible con el simulador, presupuesto nominal + costos frente a mínimos y precisión, liquidez 24 h, spread, frescura, compatibilidad de las reglas (spread ≤ 5 pb). Se observa un subconjunto acotado (1–40 por mercado, por defecto 12): símbolos fijados y con posición abierta primero, luego los cubiertos por el modelo, luego por volumen. Controles de incluir/excluir y tamaño en la vista Mercado → Universo (`runtime/mexc/app-settings.json`). Las cotizaciones usan **una** petición masiva por mercado y ciclo; las barras se descargan incrementalmente y escalonadas. **Observado ≠ operable ≠ cobertura neuronal**: un modelo solo cubre los símbolos con que se entrenó.

### Aprendizaje automático (`mexc/learning.py`, `mexc/trainer.py`)

Ciclo persistente sin comandos: recopilación (histórico público incremental, presupuesto de peticiones) → resultados conocidos (pronósticos resueltos) → preparación → entrenamiento por lotes en un **proceso aparte de prioridad baja** → calibración Platt → umbrales congelados → prueba sellada **nueva** → comparación con referencias y con el modelo vigente → registro. Reglas de evidencia: partición cronológica con embargo; `runtime/mexc/learning/examined.json` guarda hasta dónde llegó cualquier prueba ya examinada y la siguiente prueba usa solo filas posteriores; `selection.json` se congela y se registra su hash antes de abrir la prueba. Criterios de publicación (numéricos, en la vista Modelo): Brier de selección y de prueba nueva no peor que las referencias, umbral congelado con ≥ 50 operaciones en selección, y en la prueba nueva ≥ 30 operaciones, media neta > 0 y t ≥ 1; además no empeorar al modelo vigente. Un sentido que no cumple queda sin umbral (no opera). Si nada cumple, se conserva la política seleccionada y se muestra el motivo. Entrenar no garantiza mejorar. Presupuesto de recursos editable (horas mínimas entre entrenamientos, tiempo máximo, peticiones por ciclo, filas máximas, hilos).

Una versión publicada solo cambia las **nuevas entradas**, y solo si el propietario marcó «adoptar automáticamente»; una posición abierta se gestiona hasta cerrarse con la política y versión que la abrió (evento `entry_decision`). Una versión que no verifica sus hashes nunca se adopta.

### Cerebro

La vista Cerebro dibuja la red cripto seleccionada, o la última evaluada en sombra, con las entradas reales del último pronóstico registrado, las activaciones, los pesos y las salidas bruta/calibrada/umbral (`/api/mexc/inspect`, solo lectura). Distingue inferencia (lo mostrado), entrenamiento (proceso aparte), decisión (solo con política neuronal) y animación decorativa (ninguna). El cerebro de acciones queda plegado como antecedente y se rotula como no perteneciente a MEXC. Los pronósticos se registran aunque decidan las reglas.

## Cierre, reinicio y recuperación (20/11/2026)

- **Reinicio seguro de la candidata** (solo 8792; nunca el protocolo 8787 ni Alpaca): `python tests/restart_candidate_safely.py <raíz candidata> <carpeta de respaldo NUEVA> <pid del servidor python>`. Respalda en línea ambos libros (API de respaldo de SQLite, con comprobación de integridad), espera a que no haya órdenes en vuelo, envía un Ctrl+C real a la consola, espera la salida del servidor (nunca lo mata mientras corre), comprueba que los libros no cambiaron, vuelve a abrir `Abrir-Paper.cmd` en una ventana visible y verifica versión (huella de código, no solo RELEASE), interfaz servida, autenticación, libros, configuración, modelos y que no se inició ninguna sesión.
- Las sesiones nunca se reanudan solas. Durante el reinicio las posiciones se conservan en los libros pero **no se gestionan** stop, take-profit ni salidas; tras reiniciar, la vista Mercado muestra las posiciones tal como están en el libro (sin valorar, con aviso) y al pulsar «Iniciar observación» se valoran y las barras reales del hueco reconstruyen los disparos que ocurrieron.
- **Huella de código** (`/api/build`): SHA256 de los `.py` cargados, **insensible a finales de línea** (CRLF/LF son el mismo código). Una diferencia anterior entre el código original y el restaurado venía exclusivamente de eso (22 archivos, contenido idéntico tras normalizar).
- **Residuos invendibles (spot):** una venta parcial (el simulador llena solo el mejor nivel) puede dejar una cantidad menor que el paso o que el importe mínimo de venta de MEXC. Ese residuo se muestra («residuo no vendible»), sigue en el libro y en el patrimonio, no cuenta para los límites, no genera órdenes ni eventos repetidos, y una compra posterior del mismo símbolo lo vuelve a hacer vendible. Los eventos repetidos que generó la versión anterior (258) se conservan como histórico.
- **Eventos de decisión** (`entry_decision`, `exit_decision`): una sola vez por solicitud.

### Aprendizaje: qué muestra el dashboard y cuándo trabaja

El ciclo solo trabaja con la **observación iniciada** (antes: «en espera»; al pulsar «Iniciar observación» reacciona al instante) y muestra: si está habilitado, último y próximo ciclo, último entrenamiento y su motivo de aceptación o rechazo, datos nuevos frente a los requisitos de la próxima prueba sellada, motivo de espera por mercado (sin símbolos / intervalo mínimo / datos insuficientes / listo / entrenando), versión publicada vigente, candidatos con su estado y qué política decide en cada mercado.

**Publicar ≠ seleccionar para operar.** «Publicada» significa que el candidato cumplió los criterios en una prueba nueva y se observa en sombra (solo pronostica). Operar con una red neuronal exige tu selección explícita con confirmación de experimento; «adoptar automáticamente versiones publicadas» es una opción aparte, persistente (`runtime/mexc/policy-selection.json`), solo para nuevas entradas. Recuperación: al arrancar, una ejecución interrumpida se registra como tal; si ya había evaluado su prueba sellada, esa prueba queda registrada como examinada (`examined.json`) y no se reutiliza; las pruebas examinadas antes de existir el registro (candidatos evaluados) se siembran en él. Un proceso de entrenamiento que supera el tiempo o muere sin resultado se informa y el ciclo continúa. Los criterios de producción (3000 filas nuevas, 50 señales en selección, 30 operaciones y t ≥ 1 en la prueba nueva) no se alteran: las demostraciones con mínimos reducidos corrieron solo en copias.

## Arranque

```powershell
& 'C:\Users\jmns2\Documents\Codex\2026-11-05\trading-bot-dashboard-8c1cce6\repositorio\candidata-paper-v1\Abrir-Paper.cmd'
```

Abre `http://127.0.0.1:8792/` e inicia sesión: **Mercado** es el centro de operaciones MEXC (ya no hay un módulo separado).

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
