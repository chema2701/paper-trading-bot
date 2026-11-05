# Dashboard y API de consulta

Base: `8c1cce6`. El panel agrega `dashboard/` y no instancia el motor operativo.
No hay funciones para enviar, cancelar o modificar órdenes, liquidar posiciones
o cambiar protecciones. Los siete límites financieros siguen pendientes,
`reviewed=false` y las compras apagadas. SPY conserva su bloqueo de protección.

Entrega permanente:
`C:\Users\jmns2\Documents\Codex\2026-11-05\trading-bot-dashboard-8c1cce6\repositorio`.
Preparación conservada:
`C:\Users\jmns2\trading-bot\dashboard-v1\repositorio`.
Los bundles junto a la entrega contienen el historial Git recuperable, sin
credenciales, sesiones ni autenticación temporal de QA.

## Instalación y contraseña propia

Python 3.13 existente y su biblioteca estándar son suficientes. No necesita
pip, Node, npm ni build. HTML, CSS y JavaScript se editan con Sublime Text en
`dashboard/static/`. No se actualiza el entorno del bot original.

Abra PowerShell:

```powershell
$Repo = 'C:\Users\jmns2\Documents\Codex\2026-11-05\trading-bot-dashboard-8c1cce6\repositorio'
$Python = 'C:\Users\jmns2\trading-bot\.venv\Scripts\python.exe'
$Captura = 'C:\Users\jmns2\Documents\Codex\2026-11-05\consulta-multiactivo-8c1cce6-20261105-01'
Set-Location -LiteralPath $Repo
& $Python -B -m dashboard configure-auth
```

Introduzca y repita una contraseña propia de 14 a 256 caracteres. No aparece
en pantalla ni en argumentos. Solo se guarda su hash PBKDF2 con sal aleatoria
en `config/dashboard-auth.local.json`, excluido de Git. No existe contraseña
predeterminada de producción y el comando no sobrescribe un archivo existente.
No comparta ese archivo. Una recuperación o sustitución de autenticación debe
ser una acción local explícita del propietario, nunca un reinicio automático.

La contraseña del panel no es una clave Alpaca. La cookie de sesión es HttpOnly
y SameSite Strict; las acciones requieren origen exacto y token CSRF. No se usa
localStorage. La sesión caduca por inactividad y como máximo a las ocho horas.

## Abrir localmente en modo histórico

```powershell
& $Python -B -m dashboard serve --snapshot $Captura
```

Abra explícitamente **http://127.0.0.1:8787/**, compruebe la dirección e inicie
sesión con su contraseña. Solo escucha en `127.0.0.1`; no se crean tareas,
reglas de firewall o publicación. No ejecute `main.py` ni `run_bot.ps1`.

Se verifica el manifiesto SHA256 de la captura proporcionada. Sus 45 activos
pertenecen a la observación del 5 de noviembre de 2026 a las 12:27 de Ciudad de
México. Siempre se identifica como **histórica**, aunque se relea hoy. Releer
archivos no cambia la fecha ni genera datos nuevos.

Esta captura no contiene la serie completa de barras ni datos de cartera.
El gráfico indica «Histórico no disponible» y la cartera «Pendiente de
verificación». No se reconstruyen precios desde promedios ni se interpreta
la ausencia de datos como saldo o posiciones cero.

## Modo simulado

Detenga el servidor anterior y ejecute:

```powershell
& $Python -B -m dashboard serve --demo
```

Usa su misma contraseña propia. No carga claves ni contacta Alpaca. Las series
y señales son sintéticas y siempre aparecen con **SIMULACIÓN LOCAL**. El
gráfico permite probar selección y periodos; no muestra precios reales. No
se inventa una cartera. `--demo` no se puede combinar con `--paper-config`.

## Modo conectado de consulta, preparado para uso posterior

Esta modalidad no se ejecutó durante el desarrollo o la revisión visual.
Para una sesión posterior de consulta autorizada, use el archivo local paper
existente, sin copiarlo ni mostrar su contenido:

```powershell
$PaperConfig = 'C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-alpaca-paper-20261104\repositorio\config\alpaca-paper.local.json'
& $Python -B -m dashboard serve --snapshot $Captura --paper-config $PaperConfig
```

Arranca pausado, mostrando la captura. Solo al pulsar «Iniciar actualización»
Python carga las claves en memoria y realiza GET al endpoint paper y a datos
Alpaca. El navegador no recibe claves ni puede elegir archivos de configuración,
destinos o feed. No se inicia `Engine`, no se abre SQLite, no se migra una base
y no se guarda contabilidad. La configuración predeterminada es
`config/multiasset.example.json`: IEX, límites `null` y `reviewed=false`.
Si se configuraron límites financieros, esta versión de consulta no arranca.

No cambia de feed ni reduce filtros para obtener candidatos. Un error conserva
la última observación marcada como no actual. Posiciones, órdenes y FILL solo
se publican tras dos cohortes GET concordantes, paginación completa e identidades
y cantidades explicadas por FILL. Si faltan datos o hay cambios entre consultas,
la cartera queda no disponible. El resultado no realizado procede del proveedor;
el realizado permanece desconocido sin evidencia completa de costes y ajustes.
La verificación de consulta no desbloquea discrepancias ni protecciones del motor.

## Navegación, inicio, pausa y cierre

- **Mercado:** búsqueda por símbolo o sector, filtro de decisión, ordenación
  por puntuación y selección con ratón o teclado. Motivos completos en el
  detalle. Selección y periodos del gráfico usan la caché, sin nuevas consultas
  a Alpaca por pantalla.
- **Cartera:** solo datos verificados, con fecha. Lo desconocido no se convierte
  en cero y lo antiguo se identifica como tal.
- **Actividad:** actualizaciones, pausas y errores saneados del panel.
- **Iniciar actualización:** activa un único trabajador para todas las pantallas.
  Intervalo predeterminado: 120 s después de terminar cada consulta. Histórico
  revalida la captura; simulado regenera series sintéticas; conectado hace GET.
  Ninguna modalidad habilita compras.
- **Pausar:** impide la siguiente consulta. Un GET en vuelo puede terminar,
  pero se descarta su resultado si la generación fue pausada. No cancela GTC
  pendientes, liquida posiciones o modifica protecciones.
- **Salir:** invalida esa sesión del navegador; no detiene las consultas de
  otras pantallas. Para pausar todas, use «Pausar» antes de salir.

Los clientes consultan la caché cada cinco segundos. Esto no multiplica GET
a Alpaca. El panel distingue conexión con el servidor de actualidad de datos.
Una observación viva de más de 60 s se marca antigua, sin ampliar el filtro
hasta el siguiente ciclo. Candidato significa señal, no orden.

Para cerrar completamente pulse **Ctrl+C** en la terminal y espere el cierre.
Al reabrir siempre inicia pausado; caché y sesiones viven en memoria. Las órdenes
y protecciones existentes permanecen en Alpaca. No se instala inicio automático.
Si 8787 está ocupado, detenga su instancia o use `--port 8788` y abra
http://127.0.0.1:8788/. No use `0.0.0.0` ni abra puertos de red.

## API y autenticación

| Método | Ruta | Función |
| --- | --- | --- |
| POST | `/api/session/login` | Inicio de sesión del panel |
| GET | `/api/session` | Sesión y token CSRF |
| GET | `/api/state` | Caché de análisis y cartera verificada |
| GET | `/api/history/<símbolo>` | Serie ya almacenada |
| POST | `/api/analysis/start` | Iniciar consultas compartidas |
| POST | `/api/analysis/pause` | Pausar consultas compartidas |
| POST | `/api/session/logout` | Invalidar sesión |

Las rutas de datos requieren sesión; los controles requieren CSRF y origen
exacto. PUT/PATCH/DELETE y rutas de órdenes no están implementados. El transporte
rechaza cualquier operación Alpaca distinta de GET. No hay CORS abierto, CDN,
scripts externos ni claves Alpaca en JavaScript. Las respuestas usan
`Cache-Control: no-store` y CSP restringida al mismo origen.

## Celular: preparación sin acceso remoto habilitado

El diseño es adaptable, pero `127.0.0.1` en el teléfono apuntaría al teléfono.
El acceso remoto todavía **no está habilitado**. No se publicó el servidor,
abrió firewall, configuró VPN o cambió tareas.

En otra etapa autorizada: elegir una red privada autenticada, limitar dispositivos
y colocar un proxy HTTPS privado con certificado válido delante del servidor
loopback. `--origin https://nombre-privado` prepara el origen exacto y cookies
Secure sin cambiar la escucha a una IP pública. No confiar en cabeceras de
clientes ni exponer directamente el HTTP a Internet. Alpaca permanece en Python.
Esta guía no activa proxy, VPN o acceso de otros equipos; no omita avisos de TLS.

## Pruebas y vista previa aislada

Use rutas cortas y nuevas para los temporales de Windows:

```powershell
$Salida = Join-Path 'C:\Users\jmns2\Documents\Codex' ('panel-test-' + [guid]::NewGuid().ToString('N').Substring(0,8))
& $Python -I -B tests/run_multiasset_tests.py $Repo $Salida test_dashboard
& $Python -I -B tests/dashboard_http_integration.py $Repo ($Salida + '-http')
```

La integración HTTP solo permite sockets loopback, sin red externa o SQLite.
Para toda la compatibilidad use `tests/run_isolated_tests.py` y otro destino.

`tests/dashboard_preview.py` es **solo QA**. Rechaza modos distintos de
`historical` y `demo`. Bloquea archivos locales de claves, SQLite, procesos
hijos, DNS/conexiones externas y escrituras fuera de un temporal nuevo.
Su contraseña pública de prueba nunca se usa en el servidor de producción
ni con datos de cuenta. No copie su autenticación temporal a la entrega.

```powershell
$QA = Join-Path 'C:\Users\jmns2\Documents\Codex' ('panel-qa-' + [guid]::NewGuid().ToString('N').Substring(0,8))
& $Python -I -B tests/dashboard_preview.py $Repo $QA historical --snapshot $Captura
```

Abra explícitamente http://127.0.0.1:8787/ y verifique la dirección antes de
interactuar. Solo en este helper, la contraseña pública es
`solo-vista-local-sintetica`. Para cerrar: **STOP + Enter** o Ctrl+C. Caduca
a los 15 minutos. Para simulación sustituya `historical --snapshot $Captura`
por `demo` y use otra carpeta QA nueva. Con `--self-check` prueba el aislamiento
sin servidor ni credenciales.

`dashboard_validacion.md` detalla resultados, capturas auténticas y cualquier
verificación visual pendiente. HTTP o comprobaciones estáticas no se presentan
como una aprobación visual.
