# Aprendizaje progresivo de la candidata

El observador conserva originales comprimidos con hashes y fechas de recepción, barras y revisiones, variables, pronósticos con emisión/confirmación durable, resultados posteriores y decisiones. Recupera el diario al reiniciar y no reescribe pronósticos ni resultados evaluados. La candidata usa `observation-data/candidate-v1`; nunca el diario del protocolo original.

La descarga inicial de minuto está acotada a 90 minutos. Ciclos posteriores piden desde la última ventana completa, con tres minutos de solapamiento para correcciones. Tras una desconexión larga se recupera como máximo ese calentamiento y hasta tres ventanas de resultados pendientes por ciclo, respetando paginación/cuota heredadas. Las barras diarias se conservan en caché persistente verificada por el diario y se actualizan desde la última sesión, con cuatro días de solapamiento. Los huecos no se rellenan artificialmente: invalidan características/cobertura.

## Contrato de un lote elegible

`integrated train-candidate --manifest "<manifiesto.json>"` es un comando explícito, sin temporizador. Use el Python y directorio de ENTREGA_PAPER.md. No ejecute el antiguo entrenamiento completo para esta candidata: podría abrir las particiones ya consultadas.

El manifiesto JSON requiere exactamente:

```json
{
  "version": "batch-mi-candidato-v1",
  "source_kind": "eligible_historical_training",
  "csv": "eligible.csv",
  "csv_sha256": "<SHA256>",
  "feature_contract_sha256": "<hash del contrato congelado>",
  "source_receipts": [{"path": "recibo-origen.json", "sha256": "<SHA256>"}]
}
```

CSV y recibos deben estar dentro de la carpeta del manifiesto. Conserve en los recibos la procedencia, versiones de barras, fecha de disponibilidad y supuestos de costos. No se aceptan rutas enlazadas ni hashes cambiados.

CSV: las quince FEATURES existentes, `up_5m`, `net_positive`, `stage`, `symbol`, `signal_time`, `target_observed_time`, `session`, `net_return`. Las etiquetas deben proceder de evidencia posterior auténtica; net_return ya debe incorporar los costos declarados. No derive etiquetas de predicciones. Las cuatro etapas permitidas son train, validation_select, validation_calibrate y validation_policy; mínimo 2000 muestras y dos sesiones en cada una para datos históricos.

Solo se admiten fechas anteriores al inicio del test ya consultado, **2026-10-06 13:30 UTC**, también para el vencimiento del objetivo. Esto excluye además toda la ventana prospectiva en curso y cualquier dato posterior en esta versión. No se lee el dataset histórico completo ni sus resultados de test. SPY, duplicados, datos no finitos, etiquetas no binarias y solapamiento de objetivos entre etapas se rechazan antes de entrenar. No se usa un reparto aleatorio entre fechas/activos.

Los fixtures `synthetic_fixture` están identificados por separado, admiten lotes pequeños para software y **nunca se pueden promover**, aunque pasen métricas.

## Flujo, aceptación y versiones

Se reutilizan escalado, clasificación logística, calibración Platt y métricas del paquete de investigación. Se ajustan dos C en train y se selecciona en validation_select; se calibra solo en validation_calibrate y se informa en validation_policy. Se compara Brier/log-loss/reliability con prevalencia de train y con el MLP congelado. Exige mejor Brier y log-loss no mayor que ambas referencias, además de >=25 señales a umbral 0.8 o 0.9 con neto medio >=5 pb después de una reserva adicional de 5 pb. Si falla, umbral 1.01 y rechazo explícito. Son criterios experimentales de análisis, no rentabilidad demostrada ni autorización de trading.

Se conservan manifiesto, model.joblib, report.json, hashes y estado en `runtime/learning/batch-...`. Nunca se sobrescribe una versión entrenada para evitar consumo repetido. Un fallo deja constancia y no cambia el modelo activo.

La interfaz distingue recopilando, entrenando candidato, validando y modelo activo. El estado persiste; al entrenar desde otra consola puede consultarse mientras no exista sesión contable/operativa. El registro y el modelo original están separados.

Promoción explícita de **análisis de la candidata**:

```powershell
& $PaperPython -B -X utf8 -m integrated promote-analysis --version 'batch-mi-candidato-v1'
& $PaperPython -B -X utf8 -m integrated rollback-analysis
& $PaperPython -B -X utf8 -m integrated promote-analysis --version 'frozen'
```

Solo se promueve un lote histórico aceptado con hash íntegro; no un fixture. Se registra historial de versiones y existe reversión. Entrenamiento, promoción y reversión toman el mismo lease que la sesión del motor y fallan si está activa, incluso pausada. Use Detener operaciones para liberar esa sesión; nunca cambie pesos en operaciones.

El análisis candidato de vectores registrados se guarda separado en controls.sqlite3/analyses, con fecha real de cálculo, fecha de la señal fuente y etiqueta `retrospective_reanalysis=true`, `usable_for_trading=false`. No se cuenta como pronóstico emitido en vivo ni se incorpora a las diez sesiones del protocolo. El explorador neuronal y el diario congelado siguen mostrando el modelo original; el registro de análisis no cambia la política conectada NO OPERAR.
