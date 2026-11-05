# Validación del motor multiactivo — 2026-11-05

Base: `26afbcd74925362a2eba5c3787e750ea63d02fba`.
Entrega permanente independiente:
`C:\Users\jmns2\Documents\Codex\2026-11-05\trading-bot-multiactivo-paper-20261105\repositorio`.

| Comprobación final | Pruebas | Fallos | Errores |
| --- | ---: | ---: | ---: |
| Suite aislada completa (154 existentes + 43 nuevas) | 197 | 0 | 0 |
| Tres pruebas adicionales de los comandos nuevos | 3 | 0 | 0 |
| Estrategia Alpaca anterior, integración pandas | 8 | 0 | 0 |
| Simulador anterior, integración pandas | 3 | 0 | 0 |
| Total distinto | 211 | 0 | 0 |

Las 46 pruebas nuevas cubren 45 activos, reglas y ausencia de oportunidades,
disponibilidad, frescura y sesiones faltantes, límites financieros y reservas
compartidas, idempotencia, FILL parciales y duplicados, salidas stop/take-profit,
ajustes de cantidad de protecciones, interrupciones antes/después de recepción,
reinicio apagado, pérdida diaria persistente, desconexión, concurrencia,
exclusión de otro motor, pausa durante envío, mercado cerrado, contratos HTTP,
feeds y paginación, destinos fijos TLS, secreto de errores y comandos CLI.

Todos los runners bloquearon red y restringieron escrituras a directorios
sintéticos nuevos. No se ejecutaron `main.py`, `run_bot.ps1`, el motor conectado,
procesos permanentes, tareas programadas ni servicios. No se enviaron órdenes,
no se consultaron credenciales y no se instaló ninguna dependencia. Las pruebas
del comando `run` interceptan el primer ciclo con KeyboardInterrupt y usan un
proveedor sintético; no arrancan la versión operativa.

Los primeros recorridos encontraron conexiones SQLite sin cerrar en el proveedor
de pruebas, que impedían limpiar temporales en Windows; se corrigió el simulador
y las comprobaciones finales anteriores pasaron. La evidencia final está junto
a la entrega en `test-output/stdlib-final.txt` y `test-output/cli-final.txt`.
La comprobación con pandas figura también en el registro de ejecución de esta
entrega; los comandos reproducibles están en `motor_multiactivo.md`.

Antes de modificar código se verificó el bundle Git base completo y se restauró
el commit indicado. Los históricos JSON/CSV se copiaron y cotejaron byte a byte;
la base Alpaca se capturó con SQLite backup, integrity_check y restauración
comparada. Están fuera del repositorio en `respaldo-private/`, sin archivos de
credenciales. No son una captura futura apta para activar automáticamente.

El ensayo `migration-rehearsal-result.json` migró solo una copia de ese respaldo:
una orden SPY y un FILL. Conservó efectivo, cantidad SPY, client_order_id, ID de
orden Alpaca e ID de actividad. El respaldo de origen no cambió, no hubo red y
las entradas quedaron apagadas. Los runtime del ensayo no se entregan dentro
del repositorio operativo ni se promueven sobre la contabilidad existente.

Comparación de 51 archivos originales de código/datos al finalizar: 50 coincidían
con sus hashes iniciales. Se observó un cambio en
`C:\Users\jmns2\trading-bot\logs\equity_history.csv` de la instalación activa,
fuera de los directorios de escritura del desarrollo y de las pruebas aisladas.
No se modificó ni se revirtió ese archivo. No se investigaron ni cambiaron sus
posibles escritores. El contenido lógico completo de la base Alpaca original
seguía coincidiendo con el respaldo. Esto **no acredita una ventana sin
escritores** para una activación futura.

Solo se agregan `multiasset/*.py`, `config/multiasset.example.json`,
`tests/test_multiasset.py`, `tests/run_multiasset_tests.py` y las dos guías
multiactivo. Ningún archivo existente del commit base se modifica.

Limitaciones deliberadas: no dashboard/API pública/remoto; no validación conectada
de permisos ni aceptación de órdenes; entradas enteras con bracket nativa, sin
fracciones nuevas; SPY heredado sin las protecciones exigidas bloquea entradas;
flujos externos/acciones corporativas requieren revisión; polling REST con cupo
e historia acotada. El estado se consulta con su timestamp, no como una garantía
de observación en tiempo real. Los siete límites financieros permanecen `null`
y `reviewed=false`. No se realizó despliegue ni primera sesión paper.
