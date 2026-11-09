Esta copia independiente agrega el [protocolo prospectivo de diez sesiones](PROTOCOLO.md), registrado y sin activar. La guia siguiente conserva las rutas y antecedentes de la modalidad v1; para la ventana nueva use PROTOCOLO.md.

# Observación predictiva conectada — entrega del 9 de noviembre de 2026

Copia permanente: C:\Users\jmns2\Documents\Codex\2026-11-09\trading-bot-model-observation-v1\repositorio.
Parte de la entrega 47f3f93 y conserva la corrección local del gráfico SVG.
El dashboard activo anterior permanece intacto.

Esta modalidad consulta únicamente barras de mercado mediante GET. No consulta la cuenta,
no abre la contabilidad y no conecta el modelo al ejecutor. No envía órdenes paper ni reales.
Arranca **pausada** y requiere **Iniciar actualización** después de autenticarse.
La política congelada es **NO OPERAR**, incluso si una probabilidad parece alta.

## Iniciar únicamente el dashboard de observación

Use el entorno de investigación existente, sin instalar paquetes en el entorno operativo.
No ejecute main.py ni run_bot.ps1. Primero compruebe que el puerto está libre:

~~~powershell
Get-NetTCPConnection -State Listen -LocalPort 8787 -ErrorAction SilentlyContinue
~~~

Si aparece un proceso, no inicie otra instancia ni lo termine automáticamente.
Si corresponde al panel anterior, ciérrelo desde su propia consola cuando quiera sustituirlo.
No se modifican tareas ni el proxy privado. Para uso exclusivamente local puede elegir otro
puerto libre y omitir --origin; ese puerto no sustituye la ruta del celular.

~~~powershell
$Repo = 'C:\Users\jmns2\Documents\Codex\2026-11-09\trading-bot-model-observation-v1\repositorio'
$Python = 'C:\Users\jmns2\Documents\Codex\2026-11-08\trading-bot-predictive-research-v1\.venv-research\Scripts\python.exe'
$Paper = 'C:\Users\jmns2\Documents\Codex\2026-11-04\trading-bot-alpaca-paper-20261104\repositorio\config\alpaca-paper.local.json'
$Auth = 'C:\Users\jmns2\Documents\Codex\2026-11-05\trading-bot-dashboard-8c1cce6\repositorio\config\dashboard-auth.local.json'
Set-Location -LiteralPath $Repo
& $Python -B -m dashboard serve --observe-model --paper-config $Paper --auth-file $Auth --model-run "$Repo\research\experiments\v1-iex-20261108" --observation-dir "$Repo\observation-data\live-observation" --port 8787 --origin 'https://chemaslap.tail76df7f.ts.net'
~~~

Abra **https://chemaslap.tail76df7f.ts.net** desde el PC o celular conectado a su red privada
Tailscale, con la contraseña propia existente. La configuración de Serve ya conservada
redirige HTTPS privado a 127.0.0.1:8787. Este comando no configura ni publica Tailscale.
Con --origin HTTPS no utilice la URL HTTP para iniciar sesión: la cookie exige HTTPS.
Si no está disponible su red privada, no abra el puerto al exterior ni omita advertencias TLS.

Seleccione **Iniciar actualización** para comenzar GET e inferencias; antes de pulsarlo no se
cargan las credenciales de Alpaca ni se crea el diario. El resumen inicial es desconocido,
no cero. **Pausar** detiene las siguientes consultas; puede terminar un GET en vuelo.
**Salir** cierra su sesión, no pausa el trabajador compartido. Cierre el servidor con Ctrl+C.
No hay arranque automático. Al reiniciar, siempre queda pausado.

Use la misma carpeta live-observation para continuar su diario, sin borrarlo.
La carpeta connected-validation conserva la evidencia de desarrollo, separada de esta nueva
observación. Nunca use las carpetas de QA para observación real. Un bloqueo de escritor
impide que dos procesos usen el mismo diario; utilice una sola instancia.

## Qué muestra el panel

| Campo | Significado |
| --- | --- |
| Puntuación de reglas actuales | Fórmula diaria existente; no es una probabilidad. Se calcula con sesiones diarias completas y se identifica su origen. |
| P(subida 5m) | Estimación calibrada de que el cierre cinco minutos después supere el último cierre cerrado conocido. |
| P(neto positivo) | Estimación de retorno positivo entre aperturas posteriores bajo los costos fijos del experimento. No es PnL de la cuenta. |
| Política congelada: NO OPERAR | Umbral 1.01; no existe activación del ejecutor. |
| Pendiente / ausente / evaluado | Resultado todavía inmaduro, barras objetivo insuficientes, o etiqueta respaldada por barras recibidas después del pronóstico. |
| Disponible / caducada / error | Fecha de recepción, emisión, vencimiento, latencia y calidad de la última observación. |

La pestaña Modelo incluye versión/hash, disponibilidad y resultados prospectivos.
Las dos probabilidades se muestran separadas del score de reglas.
SPY solo es referencia; los trece símbolos excluidos por entrenamiento no reciben
probabilidades. Un guion significa dato desconocido, no 0%.
Los precios de observación son cierres de barras, no cotizaciones ejecutables.
Cartera permanece sin verificar en esta modalidad: no se inventan saldos o posiciones.

## Consultar resultados guardados sin red

Con el servidor cerrado, o leyendo su diario sin modificarlo, cree un informe NUEVO:

~~~powershell
$Informe = Join-Path $Repo ('observation-data\informe-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.json')
& $Python -B -m observation report --data-dir "$Repo\observation-data\live-observation" --model-run "$Repo\research\experiments\v1-iex-20261108" --output $Informe
~~~

Para revisar la evidencia ya guardada, sustituya live-observation por connected-validation.
Report no carga credenciales ni descarga datos, no entrena, no calcula etiquetas nuevas
y no sobrescribe informes existentes. Si se lee mientras otro proceso está escribiendo,
un final parcial puede rechazar la lectura; vuelva a leer después del ciclo, sin truncar el archivo.

La activación manual finita también está disponible mediante observation once, pero no la
ejecute junto al dashboard sobre el mismo directorio:

~~~powershell
# Hace un ciclo GET auténtico y termina. Solo si desea activarlo manualmente.
& $Python -B -m observation once --paper-config $Paper --data-dir "$Repo\observation-data\live-observation" --model-run "$Repo\research\experiments\v1-iex-20261108" --output "$Repo\observation-data\ciclo-manual-nuevo.json"
~~~

## Resultados y recuperación

Se verificaron 67 pronósticos auténticos de una sesión: 39 evaluados, 8 ausentes y 20 pendientes.
No se forzaron etiquetas ni operaciones. Son evidencia inicial de observación, insuficiente para
demostrar ventaja predictiva estable. Cero operaciones no demuestra una estrategia rentable.

La documentación completa y los límites están en [observation/README.md](observation/README.md);
las pruebas, métricas y cambios, en [observation/VALIDACION.md](observation/VALIDACION.md).
Las 282 pruebas de software de la etapa anterior y el test histórico de 135662 ejemplos /
24 sesiones se conservan como antecedentes distintos, sin reentrenarlos o volver a evaluarlos.

El bundle final se conserva en la carpeta hermana respaldo/observation-final-20261109.bundle.
Su manifiesto de verificación adyacente identifica el commit, SHA256 y restauración comprobada.
Para recuperar código en un destino NUEVO:

~~~powershell
$HomeObservacion = Split-Path -Parent $Repo
$Bundle = Join-Path $HomeObservacion 'respaldo\observation-final-20261109.bundle'
git -C $Repo bundle verify $Bundle
git clone --branch observation/connected-model-v1 $Bundle (Join-Path $HomeObservacion 'recuperacion-nueva')
~~~

El bundle incluye modelos, escaladores, calibradores, contrato, parámetros y resultados
saneados; excluye credenciales, autenticación, entorno y datos grandes.
Conserve por separado estos respaldos independientes, con sus backup-manifest.json:

- Barras originales y CSV grandes: C:\Users\jmns2\Documents\Codex\2026-11-09\trading-bot-research-data-backup-47f3f93
  (280 archivos, 111133260 bytes, hashes de originales y copias verificados).
- Diario y respuestas auténticas de esta etapa: C:\Users\jmns2\Documents\Codex\2026-11-09\trading-bot-observation-data-backup-20261109
  (12 archivos, 2636467 bytes; no contiene writer.lock ni credenciales).

Para restaurar datos, verifique los SHA256 del manifiesto y copie a un directorio NUEVO,
sin sobrescribir una observación existente. Los originales permanecen conservados.
