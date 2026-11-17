# Política experimental de la candidata v2

Versión: `paper-experiment-entries-exits-v2`; perfil cash `paper-cash-10-v1`. Modelo y política originales mantienen sus hashes y umbral 1.01. La candidata no modifica esos artefactos.

## Criterios predeclarados

Una entrada exige conjuntamente ranking diario válido (tendencia, momentum, volatilidad, liquidez, precio y calendario de las reglas existentes), P(neto positivo) >= 0.80, datos de calidad y pronóstico vigente con emisión <=90 segundos, cotización bid/ask con tamaños positivos <=30 segundos, spread permitido, mercado regular y reloj reciente.

La expectativa bruta conservadora debe proceder de una tabla de pagos condicionada a símbolo e intervalo de probabilidad, evaluada independientemente para las salidas 2%/4%/60m. Restar spread observado y dos veces (1 pb de comisión estimada + 5 pb de deslizamiento) debe dejar >=5 pb. **P(neto positivo) a cinco minutos no determina la magnitud de ganancias/pérdidas ni acredita la expectativa de este perfil**. No se usa P×4%−(1−P)×2% como estimador ficticio.

El código conectado y el simulado evalúan esos criterios. Solo el simulado admite `accepted_validation=True` de fixtures. En conectado se ignoran esa autoautorización y expectativas recibidas en señales: se necesita un informe independiente fijado por hash y autorización manual local. Falta ese informe en esta entrega, por lo que la política sigue NO OPERAR aunque el sistema reciba probabilidades. Ningún archivo de autorización aprobado se fabricó ni se promovió un modelo.

## Contrato para una validación futura

`integrated/policy.py` contiene `VERSION`, `CRITERIA`, `validation_status` y `decide`. Una autorización manual en `config/experimental-policy.local.json` debe fijar `report` (ruta dentro de esta candidata), `sha256` y `manual_authorization: true`. No crear este archivo antes de obtener y revisar evidencia válida. La promoción del modelo de análisis no lo crea.

El informe debe identificar `policy_version`, los `criteria` exactos, `model_sha256`, `dataset_sha256`, `payoff_model_sha256` y `payoff_bins`. Debe declarar datos independientes no vistos, exclusión del test consultado y protocolo prospectivo, validación de pagos/ejecución, aceptación, al menos 20 sesiones y un límite inferior de expectativa neta >=5 pb. Cada bin contiene símbolo, `probability_min`, `probability_max`, `samples` >=100 y `gross_lower_bound_bps`. El hash del modelo de pagos es SHA256 del JSON de bins ordenado por claves y sin espacios. Bins ambiguos, modelo distinto, hash cambiado, faltantes y números no finitos rechazan. Estos mínimos son condiciones necesarias; no prueban por sí solos independencia estadística, ventaja o rentabilidad. La revisión humana debe comprobar esas afirmaciones y la metodología.

No se entrenó con el test ya consultado ni con el protocolo de noviembre. Una evaluación futura deberá usar datos permitidos y separados, con candidatos versionados y promoción manual fuera de sesión. Los pesos no cambian durante operaciones.

## Riesgo y ejecución

- Solo cuenta PAPER ACTIVE/USD esperada, efectivo virtual sin margen/deuda/cortos; no usar buying power con margen. Hasta diez símbolos en la unión de posiciones y reservas, incluyendo SPY; una posición/entrada por símbolo. SPY no se compra.
- Cada entrada compromete como máximo USD 10 incluyendo la reserva estimada de comisión de 1 pb. El límite de compra caps el precio; la cantidad fraccionaria se redondea hacia abajo a nueve decimales. Reservas pendientes siguen consumiendo efectivo y cupos hasta evidencia terminal GET. No hay obligación de invertir ni corte diario.
- Acciones enteras asequibles conservan bracket limit/GTC nativo. Sus hijos se activan solo al completar entrada: los parciales no se presentan como protegidos y pausan nuevas entradas.
- Fracciones: activo `fractionable=true`, límite simple DAY, sin horario extendido. Después de una entrada parcial: pausar, persistir intento de cancelación de remanente, confirmar estado terminal y cantidad/FILL por GET, después enviar stop DAY por la cantidad realmente mantenida. Hasta entonces puede existir exposición sin protección. Un DELETE perdido no se repite automáticamente ni se supone exitoso.
- Stop fraccionario = precio promedio confirmado ×0.98 redondeado hacia arriba al centavo. TP 4%, tiempo >=60 minutos desde primer FILL y dos observaciones recientes distintas de deterioro P(neto)<0.5 son disparadores locales. Para salir, persistir cancelación del stop propio, exigir GET terminal y nueva cantidad disponible, y persistir/envíar una única venta market DAY de la cantidad restante. Si el stop se ejecutó durante la cancelación, no se vende de nuevo. Existen un intervalo sin stop y riesgo de deslizamiento durante el cambio; no hay OCO fraccionario prometido.
- Si el mercado ya cruzó el stop antes de colocar protección, la ruta propia evalúa salida de emergencia market DAY en la sesión manual autorizada, en vez de colocar un stop inválido sobre el mercado. Puede ejecutarse peor que el umbral.
- Un stop DAY vence al cierre. No hay protección nocturna persistente acreditada para fracciones; detener/caída del servidor termina TP/tiempo y renovación local. La renovación o salida posterior exige gestión manual autenticada después del reinicio. El sistema no cancela ni liquida automáticamente por un corte horario nuevo.
- Rechazo, evidencia incierta, protección ausente, datos caducados y desconexión pausan entradas. Identidades, intentos, FILL, reservas y decisiones quedan persistentes. Nunca repetir POST por respuesta perdida; recuperar por GET. Cualquier modificación de SPY/importadas queda fuera de esta gestión.

## Fuentes oficiales verificadas el 17-11-2026

- [Fractional Trading](https://docs.alpaca.markets/us/docs/fractional-trading): fracciones market/limit/stop/stop-limit DAY, qty hasta nueve decimales, requisito fractionable y disponibilidad por defecto en PAPER. La misma página contiene formulaciones históricas no uniformes sobre market: no se afirma aceptación concreta sin respuesta del broker.
- [Orders at Alpaca](https://docs.alpaca.markets/docs/trading/orders/): brackets y activación de hijos solo después de llenado completo; stops no garantizan precio, restricciones de horarios y riesgo de ejecución de ambos hijos.
- [Replace Order by ID](https://docs.alpaca.markets/us/reference/patchorderbyorderid-1): conservar identidad y relaciones de reemplazo para la ruta bracket existente.

Verificación documental y transporte simulado no equivalen a aceptación de órdenes de esta cuenta. Durante desarrollo solo se usó GET externo.
