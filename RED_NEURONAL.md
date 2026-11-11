# Red neuronal · consulta independiente v1

Entrega local del 11 de noviembre de 2026. Política permanente: **NO OPERAR**.

Copia de trabajo permanente, con Git propio y sin objetos compartidos con el origen:

`C:\Users\jmns2\Documents\Codex\2026-11-05\trading-bot-dashboard-8c1cce6\repositorio\red-neuronal-v1\consulta`

Base: `2a340124928615d4cf6e1224e7ca49af9f921161`, de la entrega
`C:\Users\jmns2\Documents\Codex\2026-11-09\trading-bot-prospective-protocol-v1\repositorio`.
Se leyeron AGENTS.md, PROTOCOLO.md, la documentación del protocolo, observación,
investigación, dashboard y sus contratos. Los archivos existentes permanecen intactos:
esta ampliación agrega un paquete separado y copias propias de los recursos de interfaz.

## Abrir sin interferir con la evaluación

Ejecutar en PowerShell en la computadora donde están estas rutas:

```powershell
$Consulta = 'C:\Users\jmns2\Documents\Codex\2026-11-05\trading-bot-dashboard-8c1cce6\repositorio\red-neuronal-v1\consulta'
& (Join-Path $Consulta 'Abrir-red-neuronal.ps1')
```

Abrir **http://127.0.0.1:8791** e iniciar sesión con la contraseña existente del panel.
La pestaña inicial es «Red neuronal». El servidor tarda en verificar íntegramente la
captura antes de anunciar que está listo. Ctrl+C cierra únicamente esta consulta.
No se dejó este servidor ejecutándose durante la entrega.

Comando equivalente, sin el lanzador:

```powershell
$Consulta = 'C:\Users\jmns2\Documents\Codex\2026-11-05\trading-bot-dashboard-8c1cce6\repositorio\red-neuronal-v1\consulta'
$ResearchPython = 'C:\Users\jmns2\Documents\Codex\2026-11-08\trading-bot-predictive-research-v1\.venv-research\Scripts\python.exe'
$Autenticacion = 'C:\Users\jmns2\Documents\Codex\2026-11-05\trading-bot-dashboard-8c1cce6\repositorio\config\dashboard-auth.local.json'
Set-Location -LiteralPath $Consulta
& $ResearchPython -B -m neural_view serve --capture '..\captura-20261109' --auth-file $Autenticacion --port 8791
```

Para revisar arquitectura y estados desconocidos sin una captura:

```powershell
& (Join-Path $Consulta 'Abrir-red-neuronal.ps1') -SinDatos
```

`8791` es independiente; `8787` se rechaza. Si el puerto elegido ya está ocupado,
el proceso falla sin terminar ningún servidor. Se puede elegir otro con `-Puerto 8792`.
No se ejecutan main.py ni run_bot.ps1. No se crean tareas, servicios, órdenes,
trabajadores de mercado, escritores de diario o recibos de activación.

## HTTPS privado y celular

Se mantienen el servidor loopback, la autenticación existente, CSRF, origen exacto,
Host permitido, CSP local, caducidad, HttpOnly y SameSite=Strict. El nombre de cookie
es propio (`paper_neural_consultation_session`), por lo que otro puerto del mismo
host no sobrescribe la cookie del dashboard activo. Con origen HTTPS se añade Secure.

La URL Tailscale existente sigue apuntando al servidor actual. **No abre esta vista nueva.**
No se cambió Tailscale, proxy, firewall o exposición de red. El acceso desde el celular
requiere que el propietario configure por separado un destino HTTPS privado hacia el
nuevo puerto, conservando la ruta de evaluación actual. Solo cuando ese origen ya exista,
pasar su URL exacta al mismo lanzador mediante `-Origen`. No usar HTTP para iniciar sesión
si se eligió un origen HTTPS: su cookie es Secure. El proceso nunca escucha fuera de 127.0.0.1.

El diseño usa navegación desplazable, una etapa de la red visible a la vez en pantallas
de hasta 700 px, controles táctiles, tablas de conexiones dentro de un desplegable y
entradas originales/escaladas expandibles. Respeta `prefers-reduced-motion`. La revisión
visual de escritorio y móvil permanece pendiente por la limitación descrita en VALIDACION.md.

## Modelo comprobado antes de desarrollar

Artefacto: `research/experiments/v1-iex-20261108`.

| Elemento | Estructura real |
| --- | --- |
| Escalador compartido | StandardScaler, 15 variables y parámetros congelados |
| Clasificador up_5m | MLPClassifier independiente, 15 → 16 → 8 → 1 |
| Clasificador net_positive | Otro MLPClassifier independiente, 15 → 16 → 8 → 1 |
| Capas ocultas | ReLU; pesos y sesgos distintos por objetivo |
| Salida de cada clasificador | Sigmoide, clases [0, 1], probabilidad sin calibrar |
| Calibración posterior | Un LogisticRegression distinto por objetivo sobre logit recortado |

Coeficientes Platt (pendiente, intercepto):
up_5m `(0.3225788770952822, -0.03106991839454287)`;
net_positive `(1.0626479887293385, -0.049510601807069676)`.
El logit se calcula después de recortar la salida a [0.000001, 0.999999], igual que
la inferencia original. No hay una única red con capas ocultas compartidas.

SHA256:

- bundle.joblib: `9a48f35926db02f190c5acb2df79ac661e00fca008e7ad5b961b238e6d1b8782`
- frozen.json: `b64de65d7a3f240f34402bad15f59953ddbbe1795c1c1d6d5d106f928c9fc3c4`
- feature_contract.json: `4c780214b05e5769eb18f8e955fac6ca1140852d2e69b5e8245277856df8e94a`

Se comprueban los hashes fijos antes de deserializar. También se verifica el contrato,
las versiones del entorno y los hashes de la fuente de investigación mediante load_run.
No se aceptan rutas de modelos externos. No se entrenan o ajustan modelos, escaladores,
calibradores, variables, costos, umbrales, SPY o referencias. No se consulta el test histórico.

## Cómo leer la pestaña

Seleccionar activo y objetivo. El selector de pronóstico ofrece el último registro
de cada estado disponible, con fecha y estado visibles. Mantiene el último general como
opción inicial. Esto limita el volumen del navegador; las métricas siguen incluyendo
todos los registros auditados, sin seleccionar sesiones o filas favorables.

Las quince variables muestran nombre del contrato, explicación, fórmula, unidad, fecha,
valor original y z escalado. «Original» ya puede ser un logaritmo o una razón; no implica
un precio bruto. SPY se identifica como referencia y no recibe pronóstico propio.
Un dato desconocido se conserva como desconocido y un dato de captura se marca caducado.

El esquema separa entradas, escalador, cada capa oculta, salida sin calibrar y calibración.
Se construye con las dimensiones del artefacto. Seleccionar una neurona permite ver
su sesgo, suma previa, activación y conexiones de entrada con pesos y productos reales.
Se comprueba la salida bruta contra predict_proba, la calibración contra la inferencia
existente y el valor calibrado contra el registro, con tolerancia absoluta 1e-12.
Los valores visibles se redondean; la verificación usa precisión completa.
Sin vector válido no se muestran activaciones inventadas.

La distribución gráfica es esquemática y está identificada como tal. No hay conexiones
aleatorias ni animación para simular inferencia. Los pesos y productos no son importancia
causal ni una explicación suficiente de una decisión. La puntuación diaria de reglas se
obtiene de barras diarias ya archivadas, con la función existente y su fecha propia;
permanece separada de las probabilidades y del MLP.

Pendiente no cambia de estado por el reloj de esta aplicación. Ausente significa falta
de observación o evidencia, nunca 0%. Inválido no muestra una probabilidad válida.
Evaluado requiere el evento auténtico registrado, su confirmación temporal y las barras
posteriores verificadas por el auditor existente. No se generan etiquetas nuevas.
El retorno neto es un proxy bajo costos, no un fill ni beneficio realizado.

## Captura incluida y actualización manual

`..\captura-20261109` conserva una copia íntegra verificada de una captura ya existente:
corte `2026-11-09T17:58:06.892276+00:00`, **antecedente exploratorio**, fuera de la ventana
del 10 al 23 de noviembre. Tiene 290 registrados: 202 evaluados, 67 pendientes, 21 ausentes
y 0 inválidos. No describe el estado de las diez sesiones ni el mercado actual.

No se copian claves, autenticación, cartera o archivos de ejecución. Los diarios y respuestas
copiados quedan fuera de Git y de las rutas HTTP; la API entrega solo campos permitidos.
El manifiesto original conserva su procedencia local y no se sirve al navegador.

La captura se verifica al abrir: rutas contenidas, sin enlaces/junctions, lista de archivos
y hashes, artefactos fijos, cadena completa, marcador auténtico, barras, fechas, confirmación
de predicciones y evidencia de resultados. Una captura corrupta detiene el inicio; no se
trunca, repara ni mezcla con fixtures de software. La caché queda fija en memoria.
Abrir otra pestaña o cambiar una selección no genera inferencia adicional ni GET de mercado.
La sesión se comprueba con un GET local liviano; la captura completa no se descarga cada 5 s.

Para usar un corte futuro, seleccionar su carpeta `capture` ya publicada e inmutable.
No apuntar al diario activo ni ejecutar generadores de informes de la instancia activa.
Ejemplo para copiar y verificar una captura seleccionada explícitamente:

```powershell
# Asignar una ruta existente y explícita de un corte publicado, con manifest_captura.json.
$CapturaPublicada = 'C:\RUTA\DEL\CORTE\capture'
$NuevaCaptura = Join-Path (Split-Path -Parent $Consulta) ('captura-' + [guid]::NewGuid().ToString('N'))
& $ResearchPython -B -m neural_view import-capture --source $CapturaPublicada --output $NuevaCaptura
& (Join-Path $Consulta 'Abrir-red-neuronal.ps1') -Captura $NuevaCaptura
```

La salida debe ser nueva y no solaparse con la fuente. El importador conserva bytes,
verifica origen y copia, y nunca abre un escritor o consulta un proveedor. Se necesita
cerrar y volver a abrir esta consulta para ver otro corte. Los hashes son verificaciones
de integridad local; no sustituyen firma o sellado de tiempo independiente.

## Recuperación

Antes de modificar se creó `..\protocolo.bundle`, SHA256
`fb9dd08c35684c411ad1137b0a94c24458b3d84e4c8054d9dc9e115e19d1dce1`.
Se verificó con git bundle verify, se restauró a `..\restauracion-protocolo`, pasó
git fsck --full y recuperó exactamente `2a340124928615d4cf6e1224e7ca49af9f921161`.
La copia `consulta` se clonó sin hardlinks y se eliminó su remote de origen.

El respaldo final es `..\red-neuronal-final.bundle`; su restauración y hashes se
registran en `..\ENTREGA.json`, fuera de Git para poder identificar el commit final.
Recuperar siempre a una carpeta nueva, sin sustituir ninguna instancia:

```powershell
$Entrega = Split-Path -Parent $Consulta
git bundle verify (Join-Path $Entrega 'red-neuronal-final.bundle')
git clone --no-hardlinks (Join-Path $Entrega 'red-neuronal-final.bundle') (Join-Path $Entrega 'recuperacion-nueva')
git -C (Join-Path $Entrega 'recuperacion-nueva') fsck --full
```

La captura local requiere conservar también `captura-20261109` con su manifiesto.
No necesita copiar autenticación ni credenciales para restaurar código o verificar el modelo.
Las carpetas auxiliares `repositorio`, `respaldo-restaurado` y el bundle
`protocolo-2a34012.bundle` corresponden a una copia inicial del dashboard anterior,
no a la base del protocolo. Se conservaron porque la revisión automática rechazó su
limpieza. Para esta entrega usar exclusivamente `consulta`, `protocolo.bundle` y
`red-neuronal-final.bundle` como se indica arriba.

[Pruebas, archivos y límites](neural_view/VALIDACION.md).
