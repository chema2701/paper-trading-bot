# Paper Terminal · revisión del 18 de noviembre de 2026

Diseño nativo inspirado en [Tabler](https://github.com/tabler/tabler), cuyo README y licencia MIT se revisaron por el conector de GitHub. Se adaptaron la organización de paneles, la navegación lateral y la jerarquía de tarjetas a este proyecto. No se incorporan Bootstrap, React, gráficos de ApexCharts ni recursos externos; los controles existentes siguen usando los mismos endpoints autenticados.

El tema oscuro inicial y el claro se alternan desde el encabezado. Solo la preferencia visual se guarda en el navegador. Las siete secciones y los siete controles operativos permanecen disponibles. Las explicaciones de pausa y parada pueden desplegarse, y la confirmación de operaciones sigue siendo explícita.

El monitor permite buscar símbolos y filtrar pronósticos vigentes o SPY. Seleccionar un activo consulta `/api/history/<símbolo>`, que lee la caché existente. El gráfico SVG usa únicamente cierres recibidos de ese endpoint; muestra el último cierre histórico y su fecha, nunca un precio de ejecución. Los rangos 3M y 1A representan 63 y 252 cierres disponibles. Menos de dos cierres no generan una línea. Cambiar rango no consulta el broker ni activa órdenes. Las probabilidades de la observación se presentan por separado; SPY indica Referencia.

Se mantuvo el aviso de estrategia no validada, SPY solo como referencia, el perfil de riesgo, CSRF y activación manual. No se cambia Python operativo, el motor ni la autorización local del ensayo. Si el servidor está abierto, basta recargar el panel con Ctrl+F5 para obtener los nuevos archivos visuales; no hace falta interrumpir la gestión por este rediseño.

Licencia del proyecto de referencia: [Tabler MIT](licenses/Tabler-MIT.txt). La apariencia se implementó específicamente con HTML/CSS/JavaScript locales y SVG; no se afirma que esté instalada la biblioteca Tabler. El código de operaciones, modelos y datos no procede de esa plantilla.

## Revisión visual y límites

El acceso interactivo al navegador falló con `failed to write kernel assets` (os error 3). La alternativa de renderizado de prueba con Edge aislado falló al crear su AppContainer (`0x80070057`); no se desactivó su aislamiento ni se generaron capturas ficticias. No hay aprobación visual de escritorio ni prueba física del Samsung. El código adaptable, las estructuras HTML, los controles DOM y los endpoints locales se comprueban por separado y no equivalen a una captura del navegador.

La vista auxiliar de pruebas no crea motor ni bróker y rechaza todo POST. Emplea la captura histórica existente identificada y no altera los procesos de producción. Evidencia de pruebas en `test-output/terminal-design-20261118/`.
