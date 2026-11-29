# Carga de archivos Firebase: seguimiento del 26/11/2026

El propietario seleccionaba el archivo y no veía una respuesta. Se revisó el frontend: la respuesta estaba lejos del selector, no había manejo de errores de FileReader y una acción concurrente podía descartar la carga silenciosamente.

Se añadieron botones explícitos «Cargar configuración» y «Cargar credencial», mensajes por archivo, errores de lectura/JSON/tamaño y reintentos visibles. La selección sola ya no envía el archivo. Se conservan autenticación y validación del servidor. No se han leído ni cargado credenciales reales, reiniciado servicios, cambiado libros ni enviado notificaciones.

Verificación: `node tests/test_alerts_upload_ui.js` aprobado, incluyendo rechazo del servidor, lectura fallida y acción concurrente seguida de reintento; `node --check integrated/static/alerts.js` aprobado. Con el Python del lanzador, 21 de 23 pruebas de `test_phone_alerts.py` pasaron; las dos HTTP no pudieron conectar al servidor temporal por WinError 10013 (permisos de conexión de este entorno). El Python global carece de dependencias del bot; usar el del lanzador.

Pendiente: propietario recarga el navegador con Ctrl+F5, selecciona google-services.json, pulsa «Cargar configuración» y verifica el mensaje junto al selector. Recepción en el teléfono sigue sin estar verificada en esta revisión. Son cambios estáticos: no se necesita reiniciar la candidata para cargarlos.
