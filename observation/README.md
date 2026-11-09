# Contrato de observación prospectiva v1

Guía de arranque: [../OBSERVACION.md](../OBSERVACION.md).
Resultados y validación: [VALIDACION.md](VALIDACION.md).
No hay entrenamiento, selección de parámetros, ajuste de calibradores ni rutas de órdenes
en este paquete. El test histórico ya consultado no se reutiliza para decidir cambios.

## Artefactos y significado

Se carga research/experiments/v1-iex-20261108 de la entrega 47f3f93.
La familia elegida previamente es MLP 16/8 con dos cabezas; se mantienen escaladores,
calibración Platt, quince variables, bins de retornos, elegibilidad y umbrales 1.01.
Se fijan SHA256 antes de cargar el joblib de confianza:

- bundle.joblib: 9a48f35926db02f190c5acb2df79ac661e00fca008e7ad5b961b238e6d1b8782
- frozen.json: b64de65d7a3f240f34402bad15f59953ddbbe1795c1c1d6d5d106f928c9fc3c4

load_run también verifica las versiones y los hashes de la fuente de investigación.
No cargue un joblib ajeno. Un hash no es una firma de autenticidad.
La fuente research/predictive y sus artefactos se conservaron sin cambios.
El aviso anterior ConvergenceWarning sigue aplicando: alcanzar 25 épocas no garantiza convergencia.

Para una barra cuyo inicio es t:

| Momento | Uso |
| --- | --- |
| t+1 min | Cierre de barra y señal; disponibilidad histórica nominal un segundo después |
| Recepción real | Solo aquí se admite la evidencia de entrada, registrando su latencia |
| Antes de t+2 min | Emisión y confirmación durable; margen conservador respecto al reloj del proveedor |
| t+2 min | Apertura proxy de entrada hipotética, posterior a la señal |
| t+6 min | Final del pronóstico; cierre t+5 para subida y apertura t+6 para neto |
| t+7 min | La barra de salida ya cerró; comienza la posibilidad de evaluar ambos objetivos |

P(subida 5m) corresponde a close[t+5] > close[t], con empate clase 0.
P(neto positivo) corresponde al retorno entre open[t+2] y open[t+6] después de costos:
spread total 8 pb, deslizamiento 2 pb por lado y comisión 0.5 pb por lado.
Se aplica la misma composición multiplicativa del experimento (aproximadamente 13 pb
de fricción ida/vuelta), no un spread observado. La tenencia ejecutable hipotética es
de cuatro minutos dentro del horizonte de cinco. Son etiquetas de investigación, no fills.

Se exigen 21 barras regulares consecutivas tanto del activo como de SPY, con coincidencia
exacta de timestamps. Los huecos o cambios de sesión reinician las ventanas. No se rellenan
barras. SPY no recibe una propuesta de compra. Se usa el calendario XNYS y se refresca
al cambiar el día, con cierres anticipados y horizonte completo dentro de sesión.

## Obtención y límites

MarketDataGET solo permite TLS a data.alpaca.markets, GET /v2/stocks/bars,
feed iex, USD y parámetros fijos. No hace solicitudes al host de cuenta u órdenes.
Carga el archivo paper existente en memoria al activarse; no lo copia ni publica.
No sigue redirecciones y oculta cuerpos de error y secretos.

Se usa REST, no conexiones de streaming. Se consultan 45 símbolos por lotes/paginación;
31 son elegibles para inferencia, 13 no elegibles y SPY es referencia.
Una vez activado hay un solo trabajador por servidor, alineado al minuto con margen de reloj.
El navegador lee la caché común; cambiar activo, pestaña o periodo no genera GET a Alpaca.

Cada ciclo tiene un máximo de 12 solicitudes; el cliente permite como máximo 30 por
60 segundos y separa peticiones al menos 0.55 segundos. Cada serie admite hasta ocho
páginas, respetando next_page_token. HTTP 429 introduce espera de al menos 60 segundos,
sin cambiar de feed, reducir filtros ni añadir conexiones para eludir la cuota.
El resto de aplicaciones comparte la cuota de la cuenta: el límite local no reserva
capacidad exclusiva. Los límites efectivos del plan pueden cambiar o causar rechazos.

Se descargan 90 minutos recientes; los objetivos antiguos pendientes/ausentes pueden
recuperarse en hasta tres ventanas por ciclo, dentro del mismo presupuesto.
Las barras diarias completas para el score de reglas se solicitan aparte y se cachean
hasta la siguiente sesión completa. Su ajuste all es distinto de las barras raw del modelo.
La fórmula diaria existente se conserva; disponibilidad/ejecutabilidad no se infieren
de volumen, rango o score. No es una comparación financiera de estrategias.

Se excluyen barras abiertas tanto según el instante inicial de GET como según HTTP Date.
Sin Date utilizable o con desfase absoluto superior a cinco segundos no se pronostica.
Se aplica margen adicional al registro y vencimiento. HTTP Date tiene resolución y
latencia limitadas: no sustituye una sincronización fiable del sistema ni un reloj de bolsa.

Referencias oficiales consultadas:
[plan de datos](https://docs.alpaca.markets/us/docs/about-market-data-api),
[barras y paginación](https://docs.alpaca.markets/us/reference/stockbars),
[correcciones tardías](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data).
El plan Basic documenta IEX, 200 solicitudes históricas/minuto y 30 símbolos WebSocket;
el límite de símbolos WebSocket no es un permiso para abrir streams adicionales.
Esta implementación utiliza REST con un presupuesto menor.

## Persistencia y evaluación posterior

Cada directorio contiene observer.json, journal.jsonl, raw/*.json.gz y writer.lock.
El marcador impide reutilizar carpetas ajenas. Un bloqueo del sistema operativo permite
un solo escritor. Las pruebas artificiales se identifican software_test_fixture y no
pueden mezclarse con provider_market_data. El lock se libera al cerrar; su archivo vacío
puede permanecer sin significar que haya un proceso activo.

El diario JSONL usa secuencia, enlace SHA256 y fsync. Se guardan respuesta original comprimida
con hash, parámetros saneados, GET/host/ruta, código HTTP, reloj, recepción y latencia.
La predicción incluye vector/contrato, versión/hash, referencias a 42 barras (21 activo,
21 SPY), disponibilidad real, señal, emisión, caducidad, costos y política.
prediction y prediction_committed deben quedar durables antes del plazo de entrada.
Un registro tardío o cancelado no cuenta como pronóstico válido. Los duplicados no reescriben
predicciones. Reiniciar reconstruye el estado y verifica la cadena antes de continuar.

La evaluación necesita las seis barras futuras consecutivas y haber llegado t+7.
Se toma la primera versión válida recibida de cada barra objetivo después del pronóstico.
Las correcciones posteriores se registran y pueden alimentar nuevas inferencias,
pero nunca reescriben pronósticos ni etiquetas ya evaluadas. Es una política de vintage
observado, distinta del histórico final posiblemente revisado por el proveedor.

- Pendiente: objetivo inmaduro o a la espera de evidencia.
- Ausente: faltan barras después de tres minutos de gracia, sin inventar resultado.
- Evaluado: ambas etiquetas tienen evidencia trazable recibida después de pronosticar.
- Inválido: registro no comprometido a tiempo o cancelado; no entra en las métricas.

Un ausente puede resolverse posteriormente con un nuevo evento explícito; el evento original
permanece en la cadena. Los informes separan los grupos y calculan Brier/log-loss solo sobre
evaluados. Sin evaluados las métricas son null, no cero. No se calcula beneficio realizado
de trading, que permanece null: la política no opera. Los rendimientos objetivo son proxies.

La cadena detecta alteraciones accidentales; no impide que un administrador reescriba todo
el conjunto ni sustituye un archivo externo firmado. Conserve respaldos independientes.
No hay rotación ni borrado automático: vigile espacio y haga copias cuando el escritor esté
cerrado. No trunque una cola incompleta ni borre eventos para continuar. Conserve el archivo
y restaure en otra carpeta desde una copia verificada si hay corrupción.

## Errores y controles

La API muestra último error saneado, HTTP, latencia, reloj, ciclo, cobertura y versión.
Un fallo no genera probabilidades sintéticas. Los últimos datos visibles se marcan antiguos.
Al pausar, fallar o alcanzar el vencimiento, las predicciones dejan de presentarse actuales;
el cliente actualiza esa condición cada segundo sin hacer inferencia por segundo.

Errores típicos: credentials_unavailable / paper_credentials_required (archivo existente),
market_http_401/403 (acceso), market_http_429 / market_rate_budget (cuota/espera),
market_transport_error (transporte), clock_not_verified (reloj), frozen_artifact_changed
o incompatibilidad de versiones (artefacto), observation_already_refreshing y errores
de bloqueo/cadena (otro escritor o diario no íntegro). No se revela la respuesta privada
para diagnosticarlos ni se instala/cambia un entorno automáticamente.

La autenticación previa, CSRF, cookie HttpOnly/SameSite/HTTPS Secure, origen exacto,
escucha 127.0.0.1 y rutas permitidas se conservan. El modo observación no admite demo/snapshot.
No se sirve raw, configuración, journal, archivos arbitrarios o credenciales por HTTP.
No hay ruta de entrenamiento o cambio de política desde el navegador.

## Etapas posteriores

No se implementa vigilancia segundo a segundo, ejecución autónoma ni salidas adaptativas.
Requerirán datos y evaluación nuevos, validación de riesgo y autorización explícita.
Se conservan los requisitos: todo el capital virtual disponible como presupuesto sin margen;
máximo USD10 por entrada; diez posiciones contando existentes y pendientes, incluida la SPY
heredada; control de pérdida por operación sin corte diario obligatorio; salidas adaptativas
validadas antes de su uso. Esta etapa no consulta ni modifica esa cartera o sus protecciones.
