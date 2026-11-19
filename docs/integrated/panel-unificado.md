# Una candidata, un dashboard

Versión del servidor: `paper-20261119-codehash-v1` (además, `/api/build` publica la huella SHA256 del código cargado y el lanzador rechaza un proceso cuyo código difiera del disco). Dirección local: **http://127.0.0.1:8792/**.

## Abrir la versión nueva

La integración incluye rutas nuevas del servidor. Ctrl+F5 por sí solo no actualiza un proceso Python que ya estaba abierto. Cuando no haya gestión de operaciones activa, cierra **solo la consola de la candidata** con Ctrl+C y vuelve a abrirla:

```powershell
& 'C:\Users\jmns2\Documents\Codex\2026-11-05\trading-bot-dashboard-8c1cce6\repositorio\candidata-paper-v1\Abrir-Paper.cmd'
```

Conserva el protocolo independiente en 8787. El lanzador detecta la versión anterior y no la reutiliza como si fuera la nueva. El arranque conserva las operaciones apagadas y exige activación manual; abrir el navegador no envía órdenes. Detener la candidata termina la gestión local, conserva posiciones/órdenes en Alpaca y no renueva stops DAY.

## Qué puedes ver y hacer

| Sección | Funciones integradas |
|---|---|
| Mercado | Monitor de 45 activos, filtros, cierres guardados, probabilidades y su caducidad, SPY como referencia, ranking/decisiones y envíos/salidas del último ciclo disponible. |
| Modelo | Metadatos y calidad del observador, conteos y métricas, estado del aprendizaje, candidatos e informes, reanálisis separado. Controles manuales para crear un candidato, usar una versión aceptada en el análisis o revertirla. |
| Cerebro | Dos MLP originales, silueta con hemisferios y pliegues, acercamiento, giro y selección de variables/neuronas/registro. El explorador matemático anterior permanece dentro del mismo panel. |
| Históricos | Todos los cierres presentes en la respuesta de caché, sin el antiguo recorte a cien filas; resultados recientes y último corte publicado verificable del protocolo del 10 al 23 de noviembre. |
| Cartera | Efectivo, posiciones, SPY heredada solo como referencia, protecciones, órdenes y FILL de la lectura contable, búsqueda por activo/identificador, conciliación y salidas locales. |
| Actividad | Últimos controles, eventos contables y páginas anteriores del historial durable de controles. |
| Estado | Perfil, requisitos de activación, salud de observación/entradas/salidas, errores y evaluación científica independiente. |

Los siete controles de sesión siguen disponibles desde cualquier sección: iniciar/pausar observación, comprobar requisitos, iniciar PAPER con confirmación del perfil, pausar entradas, detener gestión y recuperar solo salidas propias. No se añadieron órdenes de compra/venta sobre SPY.

## Aprendizaje: datos elegibles y confirmación

No se entrena al abrir una sección ni al consultar el estado. Los tres controles nuevos llaman a las funciones existentes de `BatchRegistry`, con confirmación explícita, origen/CSRF, registro durable e identidad de solicitud. Solo pueden ejecutarse con entradas **y gestión** detenidas. Mientras un trabajo está activo, se bloquea también activar entradas o gestión. La observación puede continuar.

El catálogo usa únicamente archivos `config/training-manifests/<identificador>.json`, con `source_kind=eligible_historical_training`. La función existente vuelve a comprobar recibos, hashes, versión, datos finitos, mínimos de muestra, particiones temporales y exclusión del test y de la ventana prospectiva antes de entrenar. No se aceptan rutas arbitrarias desde el navegador. El catálogo de versiones procede de `runtime/learning`; solo ofrece promover candidatos aceptados no sintéticos o volver al modelo congelado. La reversión requiere historial previo.

**En esta revisión no había manifiestos elegibles ni candidatos nuevos preparados.** Los botones que dependen de ellos lo indican y permanecen bloqueados; no se inventaron datos, no se reutilizó el test y no se ejecutó un entrenamiento real. Cambiar el análisis no cambia el clasificador original, el protocolo ni la autorización de compras. Los trabajos no se reanudan automáticamente tras una caída.

## Procedencia y límites de las vistas

- Órdenes/FILL y saldos se muestran desde la última lectura contable de la candidata, con fecha de conciliación. No se consulta Alpaca al cambiar de sección. **Comprobar requisitos** conserva su consulta/conciliación existente y no activa operaciones.
- Históricos significa la caché disponible del servidor: no se promete que contenga todas las barras que existen en Alpaca. Un pronóstico guardado no se reconstruye ni se reescribe.
- El protocolo se lee de su copia independiente, sin adquirir su lock, arrancarlo ni modificarlo. Se verifican el protocolo registrado de esta entrega y los hashes de la publicación y su manifiesto. La fecha de corte siempre se muestra; leer un informe no certifica que el otro proceso esté activo. Sus métricas permanecen separadas del ensayo.
- La actividad se consulta en páginas de cien eventos mediante SQLite de solo lectura. El endpoint no devuelve la tabla de propietarios/sesiones. Los diarios originales y datos del protocolo no se convierten en datos de entrenamiento.
- La estrategia sigue sin validación independiente suficiente. El permiso experimental PAPER y la evidencia científica se presentan por separado. Mercado cerrado, datos caducados o requisitos incumplidos siguen bloqueando compras.
- El acceso móvil privado y el teléfono no se configuraron ni se probaron en esta tarea. No se cambiaron Tailscale, firewall o credenciales.

## Verificación de la entrega

Se ejecutó la regresión Python con bróker ficticio, cuentas temporales y conexiones externas prohibidas. La primera corrida detectó una autorización ficticia antigua sin `version` en una prueba: se corrigió **la prueba**, no el motor. El caso y las pruebas afectadas volvieron a pasar. Los detalles y conteos distintos están en `reports/workspace-20261118.json`; las corridas originales y finales se conservan por separado en `test-output/workspace-20261118/`.

Las pruebas DOM incluyen las siete vistas, confirmación/CSRF, órdenes y FILL, filtros, informes del protocolo, trabajo manual, bloqueos durante operaciones y limpieza al cerrar sesión. La geometría/inspección del cerebro mantiene sus diez grupos de comprobaciones con una captura auténtica. Se verifica además estructura HTML equilibrada e identificadores únicos.

Se observó el dashboard real conectado y el cerebro mostrando la caché de observación. El servidor temporal de revisión fue de solo lectura, sin motor ni órdenes, pero Edge no pudo alcanzar su dirección local. La revisión visual completa de esta última integración quedó pendiente y el usuario detuvo Computer Use mediante Escape. No se continuó controlando el navegador. El servidor temporal se cerró mediante su propio centinela; los servidores del usuario permanecieron intactos.

Código y respaldo no incluyen nuevos registros financieros o credenciales. Esta revisión no envió órdenes externas, no promovió un modelo real y no modificó el lote SPY ni el protocolo.
