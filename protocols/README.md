# Implementación del protocolo

La guía de uso es [../PROTOCOLO.md](../PROTOCOLO.md). El JSON registrado es inmutable:
su SHA256 semántico, fecha, calendario y hashes se guardan antes de incorporar sesiones nuevas.
El recibo runtime está separado de la inscripción; no se ha creado durante la implementación.

Flujo: dashboard → ObservationService existente → ProtocolManager.tick → captura coherente
→ adaptador del analizador existente → informes inmutables. No hay otro motor de señales,
otro ejecutor, procesos de descarga para informes o tareas del sistema.

El plan fija diez fechas y rechaza desplazarlas, cambiar elegibilidad, referencias, costos,
objetivos o parámetros. Los datos se guardarán en la carpeta hermana observations; los
informes en reports. Se eligieron rutas cortas para respetar el límite de rutas de Windows.

observation/analysis/legacy_20261109.py conserva exactamente el analizador original:
SHA256 c9ef692715a65e1ff564575581d3111bfa5067e45c8f2b35aced552ce6338b15.
core.py adapta su alcance a sesiones explícitas y muestras vacías. Se reutilizan read_records,
metrics, paired, cuantiles, comprobación de barras/fechas y comparación con el prior del joblib.
No se ejecuta fit, calibrate, predict o evaluación del test histórico.

La captura copia una lectura completa de JSONL y exige una cadena/hash y cola completos.
Si lee una cola parcial, conserva el intento y repite la copia completa; nunca elimina
bytes ni trunca el original. El cursor de cadena y su instante de lectura identifican el
corte; capture_finished_utc identifica el final de las copias. La fuente puede seguir
agregando eventos fuera de ese cursor. También se verifica su prefijo y las respuestas
comprimidas referenciadas. Un directorio inexistente se declara sin fuente, sin fabricar
un marcador provider_market_data o un diario de precios.

El coordinador conserva el bloqueo de su estado. Un corte solo se publica después de
generar y sincronizar sus archivos; se verifica que origen/destino de la renombración
estén dentro del estado antes del movimiento atómico. No se borra automáticamente ningún
intento fallido. Reiniciar lee publicaciones completas y recupera pendientes sin tocar
el diario como escritor. La generación y sus errores no habilitan órdenes.

Deduplicación: protocolo, sesión, IDs/hashes de predicciones, estado de compromisos,
últimos eventos de resultado, cobertura por minuto y errores relevantes. Los GET repetidos
sin resultados nuevos no multiplican las filas puntuadas. El acumulado puede incorporar
otra sesión sin emitir de nuevo el informe independiente de una sesión sin cambios.
Las resoluciones tardías se publican en un corte nuevo y conservan el anterior.

Integridad no equivale a sellado de tiempo independiente. Quien pudiera sustituir todo el
archivo podría rehacer hashes; se conservan Git y copias independientes. Las fechas de
confirmación son las del evento previo a fsync y el observador verifica el plazo después
de persistir; no son una medición externa del final del fsync.

Límites: los cortes conservan copias de diario y respuestas y consumen espacio. La primera
versión no rota ni borra datos. La generación en el mismo trabajador puede demorar una
actualización, especialmente al recuperar varias sesiones; la cobertura lo hará visible.
No se afirma haber probado diez sesiones reales o estimado potencia con software fixtures.
