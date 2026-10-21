> En C2/C3 este documento describe el contrato histórico de su etapa. La autoridad actual es SQLite; consulte [transacciones_contables.md](transacciones_contables.md) para carga, escritura, migración y reversión vigentes.

# Estado JSON: escritura atómica y carga estricta (C1/C4)

> Este documento conserva el contrato base C1/C4. En la entrega C5, las llamadas de lectura/modificación requieren el ciclo protegido descrito en [bloqueo_contable.md](bloqueo_contable.md).


Este cambio está preparado en una copia independiente. No cambia estrategia,
ejecución de órdenes, intereses, métricas ni backtests. No corrige C2/C3/C5 ni
las escrituras CSV de equity. No utiliza dependencias externas.

## Comportamiento y contrato

`execution.paper_engine.guardar_estado(estado)` mantiene su firma y devuelve
`None` al terminar. `cargar_estado(capital_inicial=10000)` mantiene su firma y
devuelve un diccionario. Las llamadas de órdenes e intereses siguen usando
estas interfaces. Los errores de validación (`EstadoInvalidoError`, ValueError)
y persistencia (`PersistenciaEstadoError`, OSError) se propagan con contexto.

Antes, se truncaba el JSON y se completaban claves ausentes con saldos iniciales.
Ahora se valida antes de escribir, se prepara y sincroniza un temporal en el
mismo directorio, se vuelve a leer/validar y se compara byte a byte. Con un
destino válido, se prepara su contenido original en otro temporal sincronizado,
se reemplaza `paper_portfolio.json.bak` y finalmente se reemplaza el destino
mediante `os.replace`. Los archivos se cierran antes de reemplazarlos en Windows.
El respaldo contiene la versión inmediatamente anterior; no es un historial de
versiones. En el primer guardado no existe una versión anterior que respaldar.

No se rota un destino corrupto al respaldo. Si el destino es corrupto, se aborta
sin tocar el respaldo aunque el estado nuevo sea válido. Si el destino es válido
y el respaldo está corrupto, solo se sustituye este último por el destino ya
validado. No se recuperan respaldos automáticamente. Un fallo antes del reemplazo
final deja el destino anterior intacto; si la copia anterior ya se confirmó,
también permanece recuperable. Un error de limpieza se informa, no se silencia.

## Restricciones derivadas del modelo paper actual

- `cash` y `posiciones` son obligatorios. Efectivo y cantidades deben ser números
  JSON (`int`/`float`) finitos y no negativos. Se admite cero, posiciones vacías
  y fracciones; no se redondea ni modifica ningún valor. No se impone precisión
  decimal adicional, techo de capital ni nuevos límites de cantidad.
- Se rechazan booleanos, strings numéricos, null financiero, NaN, Infinity,
  infinitos por desbordamiento, claves duplicadas y tipos no representables
  fielmente en JSON. Los tickers son strings no vacíos sin espacios exteriores.
- También son obligatorios `ultima_semana_rebalanceada`,
  `ultima_exposicion_objetivo`, `orden_pendiente` y
  `ultima_fecha_rendimiento_cash`. Son controles financieros: omitirlos puede
  repetir o perder una orden/acreditación. Admiten `null` como el estado inicial
  existente. Las exposiciones no nulas están entre 0 y 1.
- Las fechas de controles y señal usan YYYY-MM-DD válido. Una pendiente no nula
  exige los cinco campos existentes: ticker, semana, fecha_senal,
  exposicion_objetivo y creada_en. Esta última incluye zona horaria.
- Solo `ultima_actualizacion` tiene default `None`, exclusivamente en memoria al
  cargar. Si está presente debe ser null o fecha/timestamp ISO válido; se admiten
  timestamps sin zona por compatibilidad con los registros existentes. La carga
  no escribe ni migra el documento por completar este metadato.
- Las extensiones JSON desconocidas se conservan. No se reparan ni normalizan
  saldos, órdenes, tickers o fechas. No se añade una validación de vigencia de
  órdenes o de secuencia semanal en esta etapa.

Si falta el JSON, se comprueba la ausencia de `paper_trades.csv`,
`cash_interest.csv`, `equity_history.csv`, `.json.bak` y temporales huérfanos del
estado. Incluso un CSV vacío o solo con cabecera bloquea la inicialización:
existencia no equivale a instalación nueva. Solo sin esas evidencias se crea el
estado inicial existente. La misma protección se aplica al guardado directo con
las rutas históricas proporcionadas por paper_engine. Un error de acceso nunca
se interpreta como ausencia legítima. No se reconstruye efectivo desde CSV.

## Pruebas reproducibles, aisladas

Desde esta copia, usar el Python ya instalado (sin instalar paquetes):

```powershell
$work = (Get-Location).Path
$sandbox = Join-Path $env:TEMP ('trading-bot-state-tests-' + [guid]::NewGuid())
& 'C:\Users\jmns2\AppData\Local\Programs\Python\Python313\python.exe' -I -B tests/run_isolated_tests.py $work $sandbox
```

El runner inspecciona la sintaxis y los efectos superiores antes de importar,
impide escrituras Python fuera del sandbox temporal, bloquea red y procesos
hijos, y sustituye data.market_data durante las pruebas de integración. No
ejecuta main.py/run_bot.ps1 ni funciones de trading/intereses. Prueba también
la lectura del JSON histórico copiado, sin escribirlo. `-I -B` aísla imports y
evita bytecode. Las interrupciones se simulan por excepción antes del replace;
no se mata el bot ni se corta alimentación al equipo.

## Límites y aplicación posterior

La sincronización de archivos no acredita durabilidad total ante pérdida de
alimentación o fallos del sistema de archivos; no se sincroniza el directorio en
Windows. Se confía en las garantías de os.replace del sistema de archivos local.
No hay bloqueo común, compare-and-swap ni transacción entre JSON y CSV. Dos
escritores aún pueden perder actualizaciones; una interrupción entre la cartera,
el trade y sus marcas sigue siendo un riesgo C2/C3. Los errores también pueden
dejar modificado el diccionario en memoria del llamador; los consumidores deben
abortar ante el fallo. No continuar ni comunicar ejecución confirmada al fallar.

Aplicación futura, todavía no autorizada: obtener autorización para una ventana
sin escritores, registrar/exportar configuración de la tarea, impedir nuevos
arranques y confirmar que terminó cualquier ejecución activa. Capturar de nuevo
código/datos con hashes y comprobar que las partes a cambiar conservan la base.
Validar de solo lectura el estado actual, revisar el diff y aplicar únicamente
execution/state_store.py y el cambio de execution/paper_engine.py. No copiar el
directorio logs, no restaurar saldos y no ejecutar el bot como prueba de despliegue.
Reactivar la tarea solo con autorización y después de verificar la instalación.

Reversión futura: en la misma ventana sin escritores y con respaldo reciente,
reponer paper_engine.py desde el commit base y retirar state_store.py únicamente
si conserva el hash de esta entrega. Conservar cualquier dato/backup creado
durante el uso. El formato financiero sigue siendo compatible con la versión
anterior: revertir código no exige revertir la cartera. Nunca usar git reset
--hard ni sobrescribir logs del proyecto activo para revertir este cambio.
