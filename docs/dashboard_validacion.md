# Validación del panel de consulta — 2026-11-05

Base del motor: `8c1cce6`. Checkpoint del trabajo parcial: `043e400`.
Antes de modificarlo se creó `dashboard-parcial.bundle`, se restauró en la
copia permanente y se ejecutó `git fsck --full` sin errores. SHA256 del bundle:
`5DA680BEE45663645FC6089B83EFA702D11929C17B4CDF5568F613690F396EC0`.
La preparación se conserva; no se eliminaron sus archivos.

Entrega permanente:
`C:\Users\jmns2\Documents\Codex\2026-11-05\trading-bot-dashboard-8c1cce6\repositorio`.
El bundle final y las evidencias saneadas están en su carpeta padre.
La restauración por Git excluye `.local.json`, `.env`, runtime y autenticación
temporal. No se copia una carpeta completa de pruebas con sus claves QA.

## Pruebas automáticas

| Comprobación | Resultado |
| --- | --- |
| Suite completa aislada: 225 anteriores y 25 del panel | 250 aprobadas; 0 fallos y 0 errores |
| Integración HTTP local del panel | 9 aprobadas; 0 fallos y 0 errores |
| Integración de estrategia Alpaca anterior | 8 aprobadas; 0 fallos y 0 errores |
| Integración pandas del simulador anterior | 3 aprobadas; 0 fallos y 0 errores |
| `node --check dashboard/static/app.js` | Sintaxis válida; no equivale a prueba visual |
| Autoensayo del aislamiento QA | 7 acciones prohibidas bloqueadas, 0 credenciales y 0 solicitudes externas |

Total distinto de pruebas unittest aprobadas: **270** (250 + 9 + 8 + 3).
El autoensayo de aislamiento y la prueba HTTP de la vista previa real se
conservan como comprobaciones adicionales, sin contarlas de nuevo como tests
unitarios ni como validación visual.

El runner completo bloquea red y limita escrituras a datos sintéticos nuevos.
La integración HTTP permite únicamente loopback, bloquea SQLite y conexiones
externas y cierra sus servidores temporales. No se ejecutó `main.py`,
`run_bot.ps1`, el motor conectado o una sesión de análisis Alpaca. No se
modificaron datos, cartera, tareas o protecciones de SPY.

Cobertura: sesión, hash de contraseña, caducidad y limitación de intentos,
cookie HttpOnly/SameSite, CSRF/origen, bloqueo de rutas de órdenes y de acceso
a configuración, caché común entre pantallas, exclusión de consultas duplicadas,
pausa durante una consulta y reinicio apagado. La ausencia de cartera no se
convierte en saldos cero. Las capturas históricas conservan su fecha y no se
reconstruye una serie ausente. Se distingue puntuación no calculada de un cero
calculado, tanto en el modelo de API como en el texto accesible del cliente.

## Vista previa ejecutada y aislamiento

Se revisó `tests/dashboard_preview.py` y se reforzó su política. Solo admite
`historical` o `demo`, sin opción de archivo paper ni modo conectado. Rechaza
lecturas de configuración `.local.json` o `.env` fuera de su temporal, SQLite,
procesos hijos, escritura/renombrado fuera del temporal y DNS/red externos.
El autoensayo ejecutó y comprobó esos rechazos antes de la vista previa.

Se inició exclusivamente en `127.0.0.1:8787` con la captura histórica. GET a la
URL exacta devolvió HTTP 200 y `Cache-Control: no-store`. Esta comprobación
es HTTP, no una dirección verificada en un navegador. Ese proceso se cerró
de forma dirigida al no disponer de stdin en el ejecutor inicial.

Se abrió después una vista previa simulada con consola interactiva. La prueba
HTTP sobre esa instancia verificó login, 45 activos, 240 barras sintéticas de
SPY, cartera desconocida, caché compartida, inicio/pausa y logout. No guardó
cookies ni contraseñas en su evidencia. El comando `STOP` cerró el servidor
limpiamente con salida 0; se comprobó que ya no respondía el puerto local.

El helper también tiene caducidad automática de 15 minutos. Su contraseña
pública de QA no es la de producción y no accede a una cuenta. Sus archivos
temporales de autenticación no forman parte de la entrega ni de Git.

## Revisión visual bloqueada: comprobaciones no aprobadas

Se intentó abrir **explícitamente** `http://127.0.0.1:8787/` por la API permitida
de Browser Use, primero en el navegador integrado (`iab`) y luego en Edge.
Ambos intentos devolvieron exactamente:

> The browser access host is unavailable

No se recibió una pestaña, URL actual de navegador, DOM o imagen. No se hicieron
clics ni se introdujeron credenciales en un navegador, ni se intentó usar otro
mecanismo para eludir la restricción. El error actual es indisponibilidad del
host de Browser Use; no se presenta el GET HTTP satisfactorio como aprobación
de la UI. **Capturas auténticas obtenidas: 0.** No se generaron imágenes que
simulen capturas o aprobación visual.

| Verificación visual solicitada | Escritorio | Tamaño de celular |
| --- | --- | --- |
| Dirección loopback visible e inicio de sesión | Pendiente | Pendiente |
| Tabla de 45 activos, legibilidad y desplazamiento | Pendiente | Pendiente |
| Búsqueda y filtros desde controles de la UI | Pendiente | Pendiente |
| Selección de activo y detalle de motivos | Pendiente | Pendiente |
| Gráfico simulado y cambio de periodo | Pendiente | Pendiente |
| Ausencia de gráfico en captura histórica | Pendiente | Pendiente |
| Cartera, órdenes, ejecuciones y resultados ausentes | Pendiente | Pendiente |
| Pantalla de actividad | Pendiente | Pendiente |
| Botones de inicio y pausa de consultas | Pendiente | Pendiente |
| Avisos de datos antiguos, ausentes y desconexión | Pendiente | Pendiente |
| Distribución responsive, foco y ausencia de recortes | Pendiente | Pendiente |

La funcionalidad de servicio y API que respalda algunos de esos controles sí
se probó automáticamente, pero su interacción y representación visual siguen
pendientes. El modo conectado tampoco se ejecutó en esta revisión. Para
retomar manualmente, siga `dashboard_consulta.md`, verifique la URL loopback,
pruebe histórico y simulado en ambos tamaños y guarde capturas reales indicando
modo, tamaño y fecha. No use credenciales Alpaca para esa comprobación.

## Evidencia y límites de la entrega

Archivos junto a la entrega: `suite-entrega.txt`, `http-entrega.txt`,
`alpaca-entrega.txt`, `pandas-entrega.txt`, `qa-policy.json`,
`preview-http-final.json`, `visual-pendiente.json` y manifiesto de hashes.
Los resultados anteriores corresponden a datos sintéticos o a la lectura
de la captura pública proporcionada, nunca a una cartera activa.

No se instalaron dependencias, se abrió firewall o se habilitó acceso remoto.
Solo se usó un listener temporal loopback permitido para QA, ya cerrado.
La entrega contiene aplicación, pruebas y documentación completas; su
verificación visual permanece expresamente sin aprobar por la restricción
anterior. Los siete límites financieros y el bloqueo de SPY no se modifican.
