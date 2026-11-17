# Validación técnica y límites de entrega (archivo histórico del 15-11-2026)

La entrega vigente y sus comprobaciones del 17-11-2026 están en [validacion-v2.md](validacion-v2.md). Los impedimentos de configuración y la ruta fraccionaria descritos abajo corresponden a la versión anterior, conservada aquí como evidencia histórica.

Fecha de referencia: 15 de noviembre de 2026, Ciudad de México. No se ejecutó main.py/run_bot.ps1 ni un servidor conectado. No se enviaron órdenes externas, cambiaron credenciales, configuraron tareas/proxy/firewall o modificaron carteras/SPY originales.

## Resultado

**254 pruebas Python distintas acreditadas**: 245 de integración, dos casos adicionales de cierre y siete del lote sintético ejecutado una sola vez. Un caso heredado del protocolo excedió la longitud de ruta temporal de Windows y produjo error de archivo y limpieza. Reejecutado aisladamente en TEMP corto, pasó; el reintento no se cuenta como prueba distinta. Se conservan ambos informes.

- [Integración de 245 pruebas](reports/final-tests.txt): controles/motor integrado, HTTP en loopback, incremental, ensayo E2E, multiactivo/recuperación, dashboard, observación, protocolo y vista neuronal. Cero fallos de aserción; un caso tuvo errores de ruta/limpieza.
- [Reintento y cierre](reports/targeted-final-corrections.txt): 3/3 correctas. No se modificó el protocolo ni la configuración de Windows para acomodar la prueba.
- Lote sintético: siete pruebas correctas, cuatro particiones y 640 filas sintéticas; entrenamiento, calibración y referencias existentes. No se repitió el lote ni se entrenó con históricos reales/test/ventana prospectiva.
- DOM: 13 casos neuronales y 10 de observación correctos; flujo DOM integrado correcto para login, siete secciones, cinco controles, doble clic, CSRF, etiqueta sintética, texto seguro y limpieza al cerrar sesión. No son capturas visuales.
- [Demostración CLI](reports/demostracion-cli.txt): cero solicitudes/órdenes externas; un POST sintético, un PATCH sintético, tres FILL y posición cerrada. Resultado simulado -USD 0.01; no demuestra rentabilidad.
- [Instalación/preservación](reports/install-check.json): autenticación y credenciales paper válidas en estructura, artefactos congelados exactos, prefijo original intacto. Cuenta no verificada contra Alpaca; lo hará el botón manual. Libro independiente pendiente y SPY pendiente de protección.

## Escenarios cubiertos

Activación manual, doble clic y recarga, dos instancias incluso en carpetas distintas, pérdida de sesión, propietario autorizado, CSRF/origen/Host, datos caducados, mercado cerrado, bloqueo SPY, expectativa insuficiente pese a probabilidad alta, fracción/acción fuera de USD 10, reservas/diez entradas pendientes, parciales, rechazo, stop nativo, tiempo, deterioro con dos observaciones distintas, timeout de entrada/salida, desconexión/reinicio sin reactivación, escritura fallida, discrepancias sin reparación y restauración con FILL exactos.

El runner prohíbe red externa. HTTP solo usa loopback y todos los libros/diarios escritos son sintéticos y nuevos. La suite neuronal contrasta cálculos con sklearn/calibración. La navegación usa caché.

## Revisión visual pendiente

CUA informó **The browser access host is unavailable**. Abrir Edge terminó en **Computer Use app approval timed out**. No se aprobaron visualmente escritorio, móvil ni la incrustación neuronal. Hay CSS adaptable y comprobaciones DOM/CSP/HTTP. Falta observación visual con herramientas disponibles.

El helper sintético preview-02 recibió su archivo propio stop-preview; no se cerró ni reemplazó ningún servidor original.

## Comandos reproducibles

Reutilice informes y CONTINUAR.md. Repita únicamente por cambios o fallos concretos. Desde la candidata con el Python indicado en ENTREGA_PAPER.md:

```powershell
& $PaperPython -B -X utf8 tests/run_candidate_checks.py . "$env:TEMP\paper-v1-final-nuevo" test_integrated test_integrated_http test_integrated_incremental test_integrated_learning.RehearsalTests test_multiasset test_multiasset_recovery test_dashboard observation.tests.test_observation observation.tests.test_protocol observation.tests.test_observation_http neural_view.tests.test_neural test_integrated_lifecycle
node tests/test_integrated_ui.js
node neural_view/tests/test_ui.js
node observation/tests/test_ui_render.js
```

TEMP corto evita el límite de Windows en capturas anidadas. Use un destino nuevo. BatchTests está excluido porque ya entrenó una vez; ejecútelo solo si cambia ese flujo o aparece un fallo que lo justifique.

## Respaldo y preservación

Bundle base verificado antes de cambios; commits coherentes en una sola candidata independiente. Respaldo original: 14136 eventos y 1195 respuestas raw, sin credenciales. Cuenta SQLite abierta ro, respaldada mediante API y restaurada en otra carpeta con dump lógico idéntico.

El bundle final se restaura en una carpeta nueva y se comprueban Git/fsck, HEAD y contenido. El recibo externo `../entregas-paper-v1/entrega-final.json` identifica commit/SHA256. La demostración verifica también backup/restauración después de FILL nuevos, conservando saldos y ejecuciones.

El lease de cuenta coordina candidatas integradas bajo el mismo usuario/área TEMP. Procesos ajenos, otro usuario o intervenciones manuales requieren revisión; la conciliación bloquea evidencia inesperada. No se afirma que impida transacciones ajenas.
