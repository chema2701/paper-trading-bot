# Cerebro digital y tema nocturno

Actualización del 18 de noviembre de 2026 sobre la terminal integrada. Interfaz en azul marino casi negro, datos cian, modelo violeta y avisos/parada en rojo. El tema claro sigue disponible. El cambio afecta a `integrated/static/index.html`, `app.css` y `app.js`; conserva los siete controles y las siete secciones.

## Abrir y explorar

Con la candidata ya abierta en http://127.0.0.1:8792/, pulsa **Ctrl+F5** y entra en **Cerebro**. Si guardaste antes el modo claro, pulsa **Modo oscuro**. Los archivos se sirven desde disco: este cambio visual no requiere reiniciar el servidor ni interrumpir la sesión.

1. Elige un activo y uno de los dos objetivos independientes: subida a cinco minutos o resultado neto positivo bajo los costos del experimento.
2. Arrastra el cerebro para girarlo y usa la rueda o el control **Acercamiento**. En el celular utiliza el control de acercamiento. El giro se puede pausar y respeta la preferencia de movimiento reducido.
3. Selecciona un nodo con el ratón o con la lista **Variable o neurona**, accesible por teclado. Las entradas muestran su valor original y escalado; las neuronas, suma, activación, sesgo y conexiones. La salida distingue el valor logístico de la probabilidad calibrada.
4. Selecciona un registro o un elemento de la memoria para conservarlo mientras llegan actualizaciones. **Seguir el último registro** vuelve a la evidencia más reciente disponible. La lista es una selección acotada de la caché existente, no todo el diario histórico.
5. **Procedencia y conexiones** muestra las fechas originales y las huellas disponibles. **Abrir el explorador matemático completo** conserva la vista anterior de pesos, escalado y calibración.

## Qué representa

La silueta con hemisferios, pliegues, cerebelo y tallo es una representación digital decorativa. Los nodos interiores son las 40 unidades y las 376 conexiones de **uno** de los MLP reales 15 → 16 → 8 → 1, según el objetivo elegido. Las conexiones de la silueta no son conexiones adicionales del modelo. Las unidades ocultas no tienen nombres económicos ni se presentan como explicaciones causales.

Los valores se leen de `neural_explorer`, la misma caché del inspector existente. No se ejecuta inferencia, entrenamiento, descargas ni órdenes desde el cerebro. La probabilidad se muestra únicamente con recorrido verificado, captura auténtica/verificada y concordancia con la probabilidad registrada. Un dato desconocido queda como `—`, nunca como cero. SPY es referencia y no tiene un clasificador propio en esta vista.

El giro no significa aprendizaje. Un destello solo se admite al cambiar la huella de una caché activa y aparecer un pronóstico guardado nuevo con ambas salidas verificadas; la primera carga establece la referencia y no destella. La captura exploratoria del 9 de noviembre se identifica como histórica. No se mezcla con la observación actual ni se presenta como evidencia nueva. Los pesos siguen congelados y la política del protocolo sigue separada de la autorización del ensayo PAPER.

El dibujo se detiene fuera de la sección y cuando la página está oculta. Al cerrar sesión se vacían los datos, el inspector y el lienzo. No se guardan vectores ni registros financieros en el almacenamiento del navegador. La preferencia de tema utiliza el almacenamiento ya existente.

## Verificación y límites

- Pasaron los controles DOM existentes de acceso, siete secciones/controles, confirmación, CSRF, doble clic, bloqueo explicado, filtros, rangos y cierre de sesión.
- Diez grupos nuevos comprueban ambos clasificadores con vectores auténticos de la captura verificada, productos de pesos, selección persistente, desconocidos, SPY, geometría/proyección, lienzo visible/oculto, movimiento reducido, pulsos y contraste del tema oscuro. No son diez sesiones predictivas.
- Pasaron siete pruebas HTTP con bróker ficticio: autenticación/origen, activación manual, controles, protección de SPY y cabeceras. Se prohibieron conexiones externas. El primer intento de estas pruebas encontró WinError 10013 por permisos de red local; el intento posterior con permiso concluyó correctamente.
- Se inspeccionaron tres proyecciones de la geometría exportada desde la función de producción. **No son capturas del dashboard.** La revisión visual real en navegador de escritorio/celular sigue pendiente por el fallo de las herramientas de navegador documentado en la entrega anterior. Las pruebas DOM y el contraste no sustituyen esa revisión.
- No hubo cambios en el motor, modelos, configuración privada, diarios, balances, FILL, SPY, protocolo, Tailscale ni servidores operativos. No se enviaron órdenes externas.

Reproducción desde la raíz de la candidata, con el Python de investigación ya instalado:

```powershell
& 'C:\Users\jmns2\Documents\Codex\2026-11-08\trading-bot-predictive-research-v1\.venv-research\Scripts\python.exe' -B -X utf8 tests/brain_fixture.py test-output/brain-review
node tests/test_integrated_ui.js
node tests/test_digital_brain.js test-output/brain-review/brain-fixture.json
```

Evidencia de esta entrega en `test-output/brain-20261118/` (ignorada por Git). La exportación verifica la captura original antes de leerla y no modifica los registros. El informe público contiene solamente hashes y resultados de software.

## Referencias de diseño

Organización de navegación y métricas: [shadcn-admin](https://github.com/satnaing/shadcn-admin) y [Tremor dashboard](https://github.com/tremorlabs/template-dashboard-oss). Interacción de giro/acercamiento: [3d-force-graph](https://github.com/vasturiano/3d-force-graph). La implementación utiliza canvas nativo propio; no incorpora código, paquetes, CDN ni dependencias de esos proyectos. Se conserva la atribución Tabler de la terminal anterior en `diseno-dashboard.md`.
