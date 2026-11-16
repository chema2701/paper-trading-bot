# Candidata integrada Alpaca Paper v1

Actualización: 2026-11-15, Ciudad de México. Rama `candidate/integrated-paper-v1`.

## Autorización y límites permanentes

Implementar y probar autónomamente la solicitud adjunta completa. Nunca enviar órdenes externas durante el desarrollo, ejecutar main.py/run_bot.ps1, modificar SPY/cartera original, reiniciar procesos existentes ni cambiar tareas, proxy o firewall. No hay activación programada: el usuario iniciará manualmente, previsto el 16-11-2026 a las 09:00 de Ciudad de México.

## Guardado y comprobado

- Candidata permanente independiente: este directorio, clon sin hardlinks de `../red-neuronal-v1/consulta` en b2b21e8. Incluye contabilidad, ejecución, investigación, observación, protocolo y vista neuronal.
- Base neuronal limpia y `git fsck --full` sin corrupción (solo blobs colgantes). Bundle completo verificado: `../entregas-paper-v1/base-neuronal.bundle`.
- Cambio previo ajeno en dashboard/static/app.js del repositorio padre conservado; parche en `../entregas-paper-v1/dashboard-original-sin-commit.patch`. No tocarlo.
- Python reutilizable: `C:\Users\jmns2\Documents\Codex\2026-11-08\trading-bot-predictive-research-v1\.venv-research\Scripts\python.exe`. No instalar dependencias.
- Modelo congelado umbral 1.01 / NO OPERAR: conservar byte por byte. No entrenar con test consultado ni ventana prospectiva actual.

## Pendientes

1. Implementar paquete integrado, controles autenticados con CSRF e idempotencia durable y perfil experimental separado.
2. Conectar observación independiente y vista neuronal usando caché; mantener protocolo original intacto.
3. Integrar motor y recuperación: efectivo sin margen, USD 10, diez posiciones incluyendo SPY, sin nuevas compras SPY; mantener bloqueo de protección legado.
4. Política de salidas por protección, tiempo y deterioro; flujo candidato por lotes sin promoción automática.
5. Pruebas dirigidas y E2E con broker simulado y fallos; QA visual si disponible.
6. Lanzador .cmd, entrega, commits y bundle final restaurado/verificado.

## Evidencia y fallos encontrados

- Motor heredado exige límites diarios y brackets enteros: el perfil nuevo debe ser separado; nunca flexibilizar el modelo congelado.
- Alpaca documenta órdenes fraccionarias DAY; brackets activan hijos al llenado completo. No asumir fracciones GTC/bracket ni protección inmediata de parciales.
- Git del protocolo externo requiere `git -c safe.directory=<ruta> ...` por propietario distinto. No cambiar configuración global.
- `python` no está en PATH: usar el ejecutable existente anterior.
- No se han ejecutado entrenamientos ni pruebas costosas en esta tarea.

## Avance de implementación (2026-11-15)

- `integrated/`: perfil cash-10 versionado, motor derivado de Engine/Ledger, controles durables/idempotentes, servidor autenticado con CSRF, caché/observación independiente, explorador neuronal reutilizado, interfaz responsive española, aprendizaje por lotes y simulador explícito.
- Salidas por tiempo/señal reemplazan take-profit propio conservando stop; guardan identidad antes de PATCH y recuperan por GET. Alias e identidad auténtica quedan en ix_exits/ix_evidence. Nunca gestionan SPY ni posiciones importadas.
- Se detectó durante revisión que el lock propietario heredado no podía liberarse desde otro hilo HTTP: `integrated/lease.py` usa descriptor de proceso compatible con el lock anterior. Añadida prueba de inicio/parada entre hilos.
- Primera suite dirigida: 25 pruebas, 24 correctas; falló propagación de timeout previo. Corregido. Reejecución dirigida de timeout, dos instancias y salida temporal: 3/3 correctas, red bloqueada.
- Comando ejecutado (Python con ruta absoluta anterior): `-B -X utf8 tests/run_multiasset_tests.py . test-output/integrated-directed-01 test_integrated`; luego `... test-output/integrated-directed-02 test_integrated.EngineTests.test_timeout_before_remains_pending_after_restart test_integrated.EngineTests.test_two_instances test_integrated.EngineTests.test_pause_manages_time_exit_retaining_stop`.
- Python existente requiere ejecución fuera del sandbox porque su ejecutable base da Acceso denegado. La revisión automática permitió las pruebas. No se instalaron paquetes.

Siguiente acción exacta: terminar `integrated/recovery.py`, añadir pruebas HTTP/E2E y lote sintético pequeño, ejecutar solo esas pruebas y los dos casos nuevos de lease; después integración/regresión final, QA visual, documentación y bundle final restaurado. No ejecutar aún el lanzador conectado ni órdenes externas.

## Segundo punto de recuperación

- Completados recuperación/preparación de libro solo por copia explícita, respaldo SQLite consistente, restauración nueva, simulación completa, ventanas de mercado incrementales y caché diaria versionada. No se cambió ningún archivo de observation/, research/, protocols/ ni carteras originales.
- HTTP + bloqueos entre hilos: 8/8. Lote sintético único: 7/7 (640 filas sintéticas, cuatro particiones; no entrenamiento histórico ni repetición). Ensayo E2E: falló inicialmente una comparación textual 0 vs 0.0; corregida comparación Decimal; reejecución solo ensayo 1/1.
- Incremental/reservas/timeout de salida: 5/5. DOM neuronal heredado 13/13 y observación 10/10. DOM integrado pasó después de corregir el parser del fixture para aceptar etiquetas h1/h2; no era un error del producto.
- Respaldo original adicional verificado y cartera restaurada en carpeta nueva: `../entregas-paper-v1/datos-originales-20261115/preservation.json`. Captura coherente de 14136 eventos/1195 archivos raw. Cuenta SQLite abierta solo lectura y copia restaurada con dump lógico idéntico. Sin credenciales copiadas.
- QA visual BLOQUEADA: CUA devuelve `The browser access host is unavailable`; abrir Edge devolvió `Computer Use app approval timed out`. No declarar aprobación visual de escritorio ni móvil. Servidor sintético propio preview-02 recibió stop-preview; conservar sus archivos.
- Añadido bloqueo de cuenta compartido en TEMP para impedir dos candidatas integradas con el mismo UUID aunque sus carpetas sean diferentes. Falta ejecutar su prueba nueva.

Siguiente acción exacta: ejecutar integración final sin `BatchTests` (ya entrenó una vez), incluyendo nuevo bloqueo entre carpetas, suites heredadas pertinentes y neural/observación; corregir solo fallos concretos. Guardar resultados en docs/integrated/reports. Después comprobar instalación sin GET/órdenes, documentar impedimentos reales (libro independiente aún no preparado, SPY y política NO OPERAR, ruta móvil independiente y QA visual), ejecutar demostración CLI persistente, crear commit y bundle final y restaurar a carpeta nueva. No detener procesos originales.

## Integración y entrega preparadas

- Integración: 245 pruebas, cero fallos de aserción. Un caso heredado y su limpieza dieron dos errores por ruta temporal Windows demasiado larga. Reejecutado solo ese caso en TEMP corto: pasó. Ambos informes en docs/integrated/reports.
- Cierre: impedir controles al cerrar y conservar lease hasta cerrar trabajadores. Dos pruebas nuevas pasaron. Total: 254 pruebas Python distintas (245 +2 cierre +7 lote sintético previo), sin repetir entrenamiento.
- DOM neuronal 13/13, observación 10/10 y flujo integrado correcto. Sin aprobación visual, bloqueo CUA documentado.
- Verificador de instalación corregido para resolver ruta de respaldo a absoluta; pasó. Auth/config paper válidos en estructura. No libro independiente preparado; SPY pendiente de protección en respaldo. Ninguna verificación externa de cuenta ni orden.
- Demostración CLI en ../entregas-paper-v1/demostracion-final y sus backup/restored: un POST y un PATCH sintéticos, tres FILL, reinicio apagado y restauración exacta. Resultado simulado -USD 0.01.
- Guía: ENTREGA_PAPER.md; política/fuentes, aprendizaje y validación en docs/integrated/. Lanzador Abrir-Paper.cmd. PC http://127.0.0.1:8792. Móvil pendiente de ruta privada independiente; ruta del protocolo conservada.

Siguiente acción exacta: guardar commit final de código/documentación/evidencia; crear ../entregas-paper-v1/candidata-final.bundle; restaurar en ../entregas-paper-v1/restauracion-codigo y verificar fsck/HEAD/contenido. Ejecutar solo humo DOM y CLI --help restaurados, sin entrenamiento ni repetir 245 pruebas. Guardar recibo externo entrega-final.json. Verificar originales/parche previo y cierre del helper propio. Después entregar resumen y enlace a ENTREGA_PAPER.md. No activar observación u operaciones conectadas.

## Cierre de desarrollo

- Código integrado/documentado en `d5dc50a`, con working tree limpio. Bundle completo creado/verificado y restaurado en ../entregas-paper-v1/restauracion-codigo; fsck correcto y HEAD idéntico. El último commit posterior solo actualiza este punto de recuperación y se incorpora también al bundle/restauración.
- Modelo del código restaurado: hashes congelados exactos, carga real y cálculo sobre vector sintético verificados; ninguna red ni lectura de test histórico. CLI --help y DOM de humo del restaurado comprobados. No se repitió entrenamiento ni la integración costosa.
- Helper propio preview-02 cerrado, proceso terminó con código 0. Original neuronal y protocolo siguen limpios en Git; el parche ajeno del dashboard padre permanece intacto.
- Recibo externo de cierre: ../entregas-paper-v1/entrega-final.json (commit efectivo del último checkpoint, bundle SHA256, restauración y pruebas). Su ubicación externa evita un hash autorreferencial.

Estado entregado: candidata lista para apertura local y observación manual; **no habilitada para compras**. Bloqueos conservados: libro independiente pendiente, SPY sin protección acreditada, NO OPERAR del congelado, ausencia de ruta móvil nueva y QA visual bloqueada. No enviar órdenes ni eliminar bloqueos para producir actividad.

Siguiente acción exacta del usuario: abrir Abrir-Paper.cmd, entrar a http://127.0.0.1:8792 con su contraseña existente, revisar Estado/perfil y pulsar Iniciar observación si desea recopilar datos. Para nuevas tareas, leer primero este archivo y entrega-final.json y verificar git status/log; no empezar desde cero ni repetir entrenamiento/pruebas ya acreditadas. Resolver SPY o preparar libro exige el procedimiento explícito descrito en ENTREGA_PAPER.md, conservando movimientos nuevos. Nunca usar main.py/run_bot.ps1 para esta entrega.

## Comandos y siguiente acción exacta

Desde este directorio, usar el Python anterior con `-B -X utf8`. Siguiente: implementar `integrated/` y sus pruebas offline reutilizando Engine/Ledger/ObservationSource/Inspector; después ejecutar solo la nueva suite y registrar sus resultados aquí. Todos los datos de prueba en directorios temporales, originales solo lectura.
