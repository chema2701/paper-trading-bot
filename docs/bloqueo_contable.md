> En C2/C3 este documento describe el contrato histórico de su etapa. La autoridad actual es SQLite; consulte [transacciones_contables.md](transacciones_contables.md) para carga, escritura, migración y reversión vigentes.

# C5: ciclo contable protegido

Parte del commit C1/C4 `63ecd41c4a926ff51f80593c084824b1c4937c28`.
No cambia comisiones, estrategia, exposición objetivo, cálculo de intereses ni
reglas de ejecución. No implementa C2/C3: exclusión y transacción son distintas.

## Identidad y propiedad

`execution/accounting_lock.py` usa `.paper-accounting.lock` en el directorio
canónico de datos (`Path.resolve` + `normcase`). El lockfile es independiente de
paper_portfolio.json y no se reemplaza ni elimina. La mera existencia del archivo
no acredita un propietario. En Windows se bloquea un byte con msvcrt.LK_NBLCK;
no es necesario escribir el byte. La validación se hizo en Windows/Python 3.13.15.
Existe una alternativa fcntl para POSIX que no se validó en este entorno.

Cada proceso combina el bloqueo del kernel con un RLock por directorio. Solo el
hilo propietario puede reentrar y usar su sesión; otro hilo debe adquirir su
propio ciclo. El descriptor no se hereda a procesos hijos. El context manager
libera al salir, incluyendo excepciones; el SO cierra el descriptor al terminar
el proceso. Hay pruebas con salida abrupta y terminación forzada de auxiliares.
No mover directorios ni eliminar/recrear el lockfile mientras haya escritores.

La espera predeterminada es 5 segundos, configurable entre 0 y 60 segundos. Al
agotarse, BloqueoOcupadoError impide continuar; no se carga ni modifica el estado.
Los errores de acceso/kernel se propagan. Este plazo limita la espera por el
bloqueo, no la duración del ciclo propietario ni de consultas externas. Se
mantiene el ciclo completo, incluso durante las decisiones y consultas, para
evitar operar con un estado leído antes de otra modificación.

## Contrato de uso

```python
from execution.paper_engine import ciclo_contable, cargar_estado, guardar_estado

with ciclo_contable():
    estado = cargar_estado()  # Siempre después de adquirir.
    # Leer, decidir y actualizar aquí; incluir los registros relacionados.
    guardar_estado(estado)
```

La API ahora exige este contexto. Cargar/guardar fuera de él se rechaza,
incluida una posible inicialización. La carga vincula la identidad del
diccionario al ciclo, archivo, proceso e hilo actuales, sin añadir campos al
JSON. Una copia del diccionario, una lectura de un ciclo anterior, o una lectura
anterior a la última carga del mismo archivo no se puede guardar ni pasar a
mutadores. No hay API pública para adoptar estados externos. Las funciones
privadas de vinculación son internas de la carga y valoración.

Los snapshots se calculan desde un estado vinculado con
calcular_valor_portafolio dentro del ciclo. registrar_equity rechaza snapshots
ajenos/de otro ciclo o derivados de un estado que después cambió. Una valoración
fuera del ciclo sigue siendo útil para lectura, pero no habilita persistencia.
Una excepción de persistencia debe abortar el flujo; no continuar con un
diccionario que el llamador ya pudo haber modificado en memoria.

## Mapa de accesos y protección

| Acceso | Protección |
|---|---|
| main.main | Decorador proteger_ciclo_contable: adquiere antes del cuerpo y libera después de todas sus salidas/escrituras |
| main.procesar_orden_pendiente | Exige estado del ciclo vigente antes de leer la orden |
| state_store.cargar_estado_estricto | Exige ciclo antes de leer/inicializar; vincula el estado |
| state_store.guardar_estado_atomico | Exige el estado vinculado; conserva la escritura C1/C4 |
| paper_engine.cargar_estado/guardar_estado | Verifican directorio y procedencia; no adquieren tarde alrededor de un saldo antiguo |
| paper_engine.aplicar_rendimiento_cash/ejecutar_orden_paper/marcar_semana_procesada | Exigen estado vigente antes de decisiones o cambios |
| paper_engine.registrar_interes_cash/registrar_trade | Exigen ciclo y lectura de estado previa; cubren consulta de duplicados y escritura CSV |
| paper_engine.preparar_logs | Exige directorio protegido |
| order_manager.crear_orden_pendiente/eliminar_orden_pendiente | Exigen estado vigente antes de cambiar el diccionario |
| equity_tracker.registrar_equity | Exige ciclo y valoración vinculada; protege backfill y snapshot hasta el guardado final |
| equity_tracker.rellenar_equity_faltante | Adquiere ciclo propio antes de leer archivos; reentrante si el llamador ya lo posee |

Las rutas JSON, trades, intereses y equity de un componente deben pertenecer al
directorio protegido. Lectores puros, creación de diccionarios iniciales y
cálculos puros no escriben. Los helpers internos de escritura son invocados
dentro de los puntos protegidos. No se modifican métricas ni backtests.

## Coordinación PowerShell/Python

run_bot.ps1 permanece intacto. El padre adquiere Global\TradingBotPaperMutex,
lanza Python y lo espera; el padre libera ese mutex en su finally. El hijo no
adquiere ese mutex. El hijo adquiere exclusivamente el bloqueo Python del
directorio de datos al entrar en main y lo libera al salir. Un Python lanzado
directamente también debe pasar por las mismas guardas/ciclo. No existe la
dependencia circular padre-espera-hijo/hijo-espera-mutex-del-padre.

## Pruebas y aislamiento

Se conservan las 33 pruebas C1/C4. Sus fixtures ahora toman el contexto y realizan
la lectura protegida antes del cambio sintético; una aserción de guardado sin
lectura exige ContextoContableError, que se produce antes de la comprobación de
históricos. Se mantienen las aserciones de integridad y de no reinicialización.

Las pruebas C5 usan procesos independientes con protocolo JSON de salida y
señales GO/RELEASE/EXIT por stdin; lecturas, joins y waits tienen máximos. Solo se
terminan los auxiliares creados por la propia prueba. Se comprueban 40 updates
sintéticos entre dos procesos (cash y ledger auxiliar), 20 entre dos hilos,
exclusión, salida abrupta, terminación, timeout, alias, directorios independientes,
anidamiento, estado obsoleto y guardas de los mutadores. No se ejecutan compras,
ventas ni devengo de mercado; se prueban registros/órdenes/patrimonio sintéticos.

El runner permite únicamente sys.executable -I -B tests/lock_worker.py con
argumentos y entorno restringidos. Los hijos instalan la misma política antes de
importar componentes y no pueden crear nietos. Las escrituras Python se limitan
al sandbox temporal y se bloquean conexiones. No se importa/ejecuta main.py:
se inspecciona su AST y se extrae solo el componente de orden pendiente con
dependencias simuladas. El backfill y los snapshots se prueban sin pandas real ni
conexiones. Ejecutar desde esta copia:

```powershell
$work = (Get-Location).Path
$sandbox = Join-Path $env:TEMP ('trading-bot-c5-tests-' + [guid]::NewGuid())
& 'C:\Users\jmns2\AppData\Local\Programs\Python\Python313\python.exe' -I -B tests/run_isolated_tests.py $work $sandbox
```

## Aplicación/reversión futura y límites

Todavía no se aplica al original. Partir de C1/C4 exacto, verificar un respaldo
nuevo y acordar una ventana autorizada sin escritores; no debe quedar un proceso
antiguo vivo, porque ese proceso no coopera con el nuevo bloqueo. Revisar y
comprobar cambios-runtime.patch antes de aplicar conjuntamente los seis archivos
Python. No copiar logs, lockfiles, saldos u órdenes desde esta entrega ni ejecutar
el bot como prueba de mantenimiento. Reanudar la tarea solo con autorización.

Para revertir, repetir ventana/respaldo y comprobar reversion-runtime.patch: este
vuelve a C1/C4, no al código original sin escritura atómica. No restaurar datos ni
eliminar el lockfile activo. Un lockfile sin propietario puede permanecer al
revertir; C1/C4 no lo considera una cartera ni un temporal financiero. Adaptar o
revertir juntos los consumidores que ya usen ciclo_contable.

El bloqueo es cooperativo: un programa que edite los archivos directamente o un
proceso con código anterior puede ignorarlo. No es un límite de seguridad frente
a código que invoque helpers privados o abra los archivos por su cuenta. No se
garantiza coordinación mediante carpetas replicadas ni semántica de volúmenes de
red. Las pruebas corresponden al sistema local Windows. Una interrupción entre
JSON, trades, intereses, marcas y equity aún puede dejarlos desalineados (C2/C3).
Las escrituras CSV siguen sin ser atómicas. No se repararon diferencias históricas.

Referencia de la primitiva: [Microsoft _locking](https://learn.microsoft.com/en-us/cpp/c-runtime-library/reference/locking?view=msvc-170).
