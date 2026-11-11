# Validación de Red neuronal

Fecha: 11 de noviembre de 2026. Entrega local, sin despliegue sobre el servidor actual.

## Evidencia numérica auténtica

[reports/correspondencia-real.json](reports/correspondencia-real.json) registra la
comprobación de **290 vectores** prospectivos del 9 de noviembre y **580 comparaciones**
por objetivo. El máximo error absoluto en ambos objetivos es
`1.1102230246251565e-16`, inferior a la tolerancia `1e-12`.
La salida sin calibrar también se comparó con sklearn, y la calibrada con la función
existente. Esto verifica correspondencia de software, no precisión predictiva ni rentabilidad.

El auditor original verificó barras archivadas, cadena, hashes, inputs, plazos, confirmación
y resultados auténticos registrados. Se recalcularon únicamente diagnósticos sobre etiquetas
ya existentes. No se creó ninguna etiqueta ni se leyó el test histórico.

## Pruebas

| Suite | Resultado |
| --- | --- |
| neural_view/tests · Python | 25 correctas |
| neural_view/tests/test_ui.js · DOM de software | 13 correctas, 0 solicitudes de mercado |
| observation/tests · regresión de observación, HTTP y protocolo | 85 correctas |
| tests/test_dashboard.py · compatibilidad | 25 correctas |
| observation/tests/test_ui_render.js · DOM heredado | 10 correctas, 0 solicitudes de red |
| node --check de ambos JS nuevos y parser PowerShell del lanzador | Correctos |

Las pruebas nuevas verifican arquitectura real, clasificadores/calibradores independientes,
transformación y recorrido numérico, orden/forma/valores finitos, rechazo de artefacto
alterado antes de joblib.load, capturas corruptas, rutas fuera del directorio y archivos
no listados; datos desconocidos, caducados, ausentes, pendientes, inválidos y evaluados;
resultado registrado sin maduración ficticia por reloj; rechazo de probabilidades que
no coinciden; ausencia de fit, recalibración, mercado o escritor al iniciar y consultar;
inicio/pausa rechazados, sesión, expiración, logout, CSRF, Host, origen, Secure, CSP,
cookie independiente y falta de rutas privadas, órdenes o entrenamiento.

El DOM comprueba ambos objetivos y sus etapas separadas, variables originales y escaladas,
SPY, selector de evidencia, pesos/activaciones, resultados por objetivo, reglas separadas,
cambio de pestaña/activo/objetivo/neurona sin nuevas solicitudes, limpieza al salir y
reglas CSS para una etapa móvil y movimiento reducido. Es un DOM artificial; no sustituye
el cálculo de layout de un navegador ni confirma apariencia, desbordamientos o tacto reales.

Los logs nuevos están en [reports/pruebas-python.txt](reports/pruebas-python.txt) y
[reports/pruebas-dom.txt](reports/pruebas-dom.txt). Las regresiones heredadas se ejecutaron
en temporales con fixtures, sin tocar registros reales. Se observaron advertencias de
deprecación Pandas4Warning de código heredado; no hubo errores de pruebas.

Desde la copia `consulta`, con el Python existente:

```powershell
$ResearchPython = 'C:\Users\jmns2\Documents\Codex\2026-11-08\trading-bot-predictive-research-v1\.venv-research\Scripts\python.exe'
& $ResearchPython -B -m unittest discover -s neural_view/tests -v
node neural_view/tests/test_ui.js
& $ResearchPython -B -m unittest discover -s observation/tests -v
& $ResearchPython -B -m unittest discover -s tests -p test_dashboard.py -v
node observation/tests/test_ui_render.js
# Elegir un archivo NUEVO; no sobrescribir la evidencia de entrega.
& $ResearchPython -B -m neural_view.verify --capture '..\captura-20261109' --output 'neural_view/reports/verificacion-nueva.json'
```

## Preservación

`git diff --exit-code 2a34012 -- observation dashboard research/predictive protocols`
no presenta diferencias. También permanecen exactos bundle.joblib, frozen.json y
feature_contract.json. `observation.protocol.load` acepta el registro r2 original,
incluidos sus hashes de código: no se cambió ni se recalculó el registro para aceptar
esta ampliación. El módulo nuevo no activa ese protocolo y carece de trabajador.

No se instalaron dependencias, consultaron Alpaca/cuenta, modificaron cartera, SPY,
históricos activos, diarios originales, tareas, proxy, Tailscale o servidor activo.
No se ejecutaron main.py o run_bot.ps1. Las únicas escuchas de pruebas fueron locales,
efímeras, autenticadas y cerradas al terminar. La nueva consulta no se dejó ejecutándose.

## Revisión visual pendiente

Se intentó usar Computer Use. El inventario informó:
`Browsers: Error: The browser access host is unavailable`.
Al seleccionar el navegador existente, la herramienta se detuvo porque no pudo
determinar la URL actual con confianza suficiente para aplicar su política.
No se intentó sortear ese bloqueo ni automatizar el navegador mediante otro mecanismo.

Por ello **no hay aprobación visual de escritorio o móvil**, ni prueba en un celular real,
de zoom, lector de pantalla, foco o visualización de movimiento reducido en navegador.
El responsive, foco y movimiento reducido tienen implementación y comprobaciones de
DOM/CSS; su revisión visual debe completarse en el entorno del propietario.
El acceso HTTPS privado a este puerto nuevo tampoco se habilitó ni se probó: requiere
una configuración independiente autorizada, preservando la ruta de evaluación actual.

## Archivos agregados

- `Abrir-red-neuronal.ps1`: apertura manual, puerto independiente y autenticación existente.
- `RED_NEURONAL.md`: uso, límites, captura y recuperación.
- `neural_view/__init__.py`, `__main__.py`: paquete y CLI de consulta/importación.
- `neural_view/model.py`: inspección del artefacto y recorrido numérico verificado.
- `neural_view/capture.py`: lectura y auditoría de capturas inmutables.
- `neural_view/service.py`: caché fija, proyección de campos permitidos y reglas archivadas.
- `neural_view/server.py`: servidor autenticado con cookie propia y sin activación de mercado.
- `neural_view/static/index.html`, `app.js`, `neural.js`, `neural.css`: pestaña y recursos locales propios.
- `neural_view/tests/test_neural.py`, `test_ui.js`: pruebas nuevas.
- `neural_view/verify.py`: comprobación offline reproducible de registros prospectivos.
- `neural_view/VALIDACION.md` y `reports/`: evidencia y límites de esta entrega.
- `neural_view/.gitattributes`: formato propio y preservación exacta de la evidencia nueva.

No se modificó ningún archivo preexistente del commit 2a34012.
