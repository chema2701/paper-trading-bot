# Evidencia de validación — 17-11-2026

## Software

Los runners crean carpetas sintéticas nuevas, limitan todas las escrituras a ellas y prohíben sockets externos. HTTP real de prueba se limita a loopback. Se verificó que `main` no se importó. No se instalaron dependencias, se ejecutó main.py/run_bot.ps1 ni se entrenó con datos históricos/prospectivos.

- `v2-directed-03.txt`: 46/46, motor/perfil original de candidata más casos fraccionarios y políticas.
- `v2-final-directed-01.txt`: 27/27, casos nuevos de precisión, caché, ruta conectada con proveedor en memoria, controles HTTP y ensayo con respaldo/restauración.
- `v2-final-all-01.txt`: 133 pruebas, 132 correctas y un fallo del contador del mock de transporte: `reset_mock()` también reiniciaba el contador del hijo. Corregida únicamente esa expectativa; el informe dirigido final documenta la comprobación posterior. No se oculta el intento fallido ni se repite toda la regresión sin necesidad.
- `v2-final-corrections-01.txt`: 28 casos correctos y un error por longitud MAX_PATH de Windows en el nombre de archivo del caché de la carpeta de pruebas. Se acortó su prefijo conservando verificación del contenido ante colisión. `v2-path-final-02.txt`: los dos casos afectados de caché/transporte pasaron. `v2-gate-final-01.txt`: 5/5, y `v2-trace-final-01.txt`: 2/2 para la traza persistente de la decisión conectada y recálculo del costo con el spread final. **134 casos Python distintos comprobados**, contando reintentos una sola vez; no es una afirmación de que la primera invocación conjunta fuera toda correcta.
- La invocación previa `v2-regression-01.txt` pasó sus 81 pruebas reales y tuvo un error de selección de clase inexistente `RecoveryTests`; el ensayo correcto `RehearsalTests` pasó en los informes posteriores. Las primeras dos expectativas antiguas que exigían bloquear toda fracción y el mensaje mezclado se actualizaron al contrato solicitado. La simulación de parciales se corrigió a nueve decimales, igual que el contrato del broker.
- DOM integrado: seis controles, diálogo previo a activación, causa de inicio bloqueado, doble clic, CSRF, caché y texto seguro. DOM neuronal 13/13 y observación 10/10. Informes `v2-dom-*.txt`.

El ensayo HTTP incluye login, observación, activación manual, decisión aceptada, reserva, compra fraccionaria parcial, cancelación confirmada del remanente, stop por cantidad exacta, pausa, desconexión/reconexión sin reactivación, salida temporal con respuesta perdida, parada, reinicio apagado y conciliación. También se ensayaron rechazo de stop, cancelación perdida antes/después de recepción, fill del stop durante cancelación, efectivo insuficiente, diez reservas, ausencia de fracciones, datos antiguos, calidad/probabilidad/modelo inválidos, otro escritor y renovación propia después de reinicio.

El caso de ruta conectada utiliza `synthetic=False` únicamente sobre un proveedor en memoria sin credenciales ni HTTP: comprueba que el motor conectado evalúa criterios y puede aceptar evidencia de prueba, en lugar de omitir el ranking. No es una operación conectada real.

## Cuenta PAPER — consultas GET

Credenciales e identidad verificadas contra endpoint fijo PAPER. Captura íntegra local en `runtime/account-review-final-20261117.json`: conciliación coherente, un FILL original, SPY 0.01311323, ninguna orden abierta; activos del universo con fractionable=true. Hay un residual contable bruto de USD −0.01000044202, equivalente a −0.01 al comparar centavos. Ambos importes se conservan; no se inventó un FILL ni se ajustó el saldo. El indicador persistente generado por la comparación anterior se retira solo mediante la autorización específica del usuario, nueva conciliación y respaldo.

Un intento de esa revisión se detuvo al agotarse el plazo GET, sin retirar el bloqueo. Se amplió la ventana acotada de esta candidata a 30 segundos y se eliminó un GET redundante para órdenes simples, manteniendo respuestas canónicas. La entrega no interpreta un timeout como éxito ni repite escrituras externas.

La corrección de metadatos fue autorizada expresamente por el usuario y completada después, con respaldo SHA256 y conciliación nueva. `v2-account-verification.json` confirma bloqueo retirado, saldo/FILL idénticos, libro pausado y sesión inactiva. El intento de aprobación que agotó su plazo para dos pruebas se reintentó una sola vez y pasó; no fue una denegación por riesgo de la prueba.

Las capacidades fraccionarias se contrastaron con documentación oficial actual, activos GET y contrato de transporte simulado. **No se enviaron POST/PATCH/DELETE externos**, no se probó aceptación real de una orden DAY y no se modificó SPY. Una sesión posterior del usuario será la primera comprobación de ejecución real de esta ruta en PAPER.

## Preservación y límites

`v2-preservation.json`: hashes originales de modelo/política idénticos; 64,756,611 bytes de prefijo del diario original idénticos; 1,195 archivos raw verificados; libro original lógicamente igual al respaldo de preparación; FILL idénticos en candidata; SQLite íntegro y entradas apagadas. No se escribieron originales. El inventario de procesos confirmó los mismos PID de recolector original; no se encontró main/run_bot/motor legado de trading activo. Los locks excluyen escritores locales compatibles; no controlan clientes externos independientes.

Revisión visual **no realizada**: inventario disponible, host de navegador ausente; al seleccionar Edge, Computer Use detuvo la tarea visual porque no pudo establecer con confianza la URL actual. No se intentó saltar esa protección. El helper propio se cerró con su centinela y salida 0. No hay aprobación visual ni móvil y no se modificaron rutas/red del protocolo.

Ninguna prueba acredita rentabilidad o ventaja predictiva. Falta evidencia independiente para los pagos y las salidas de la política; el test consultado y el protocolo de noviembre están protegidos. NO OPERAR y el bloqueo de protección de SPY permanecen como impedimentos reales. [Procedimiento de SPY pendiente](SPY_PROCEDIMIENTO.md).
