# Entrega actual: [guía de uso, evaluación y recuperación v3](CIERRE_PAPER.md)

El contenido siguiente documenta la entrega histórica del 17 de noviembre. La guía v3 la sustituye, incluidos el flujo SPY, el lanzador y la ruta privada.

La candidata implementa observación independiente, comprobaciones separadas, activación manual autenticada, pausa y parada. **Las compras conectadas siguen bloqueadas por SPY sin protección y por falta de validación independiente de la política experimental.** No se enviaron órdenes externas ni se activó una sesión operativa durante el desarrollo. Las pruebas simuladas no acreditan ejecución aceptada por Alpaca ni rentabilidad.

## Abrir y utilizar

Desde PowerShell, un solo comando:

```powershell
& 'C:\Users\jmns2\Documents\Codex\2026-11-05\trading-bot-dashboard-8c1cce6\repositorio\candidata-paper-v1\Abrir-Paper.cmd'
```

El lanzador abre el navegador en `http://127.0.0.1:8792`. Reutiliza Python, autenticación y credenciales privadas existentes. No instala dependencias. **Si sigue abierta la consola de la versión anterior, ciérrela con Ctrl+C antes de abrir esta versión**; no cierre el servidor del protocolo en 8787. No se detuvieron los procesos existentes durante esta tarea. Un proceso ya iniciado no recarga el código editado.

1. Introducir la contraseña existente y pulsar **Abrir panel**.
2. Pulsar **Iniciar observación**. Recopila datos y guarda pronósticos sin autorizar órdenes.
3. Pulsar **Comprobar requisitos**, entrar a **Estado** y revisar cada causa. El botón de inicio explica los impedimentos y permanece deshabilitado mientras existan.
4. Cuando todos los requisitos se cumplan: **Iniciar operaciones PAPER** → revisar el perfil del diálogo → **Activar esta sesión PAPER**. El servidor vuelve a comprobar todo. Esto solo lo hará el usuario, mediante su sesión autenticada; puede no aparecer ninguna compra válida.
5. **Pausar nuevas entradas** mantiene las salidas propias previstas. Las compras ya aceptadas pueden todavía ejecutarse.
6. **Detener operaciones** termina entradas y TODA gestión local. No vende posiciones, no cancela compras ni stops. Los stops fraccionarios DAY permanecen hasta ejecución/cancelación/vencimiento al cierre; TP, tiempo y recuperación de protección fraccionaria necesitan el servidor con gestión activa.

**Activar solo salidas propias** es un control adicional autenticado para recuperar gestión y protección de posiciones compradas por la candidata después de un reinicio. Exige cuenta, exclusión de escritores, conciliación y libro sin bloqueo. Nunca autoriza compras ni gestiona SPY o posiciones importadas.

Reinicio y reconexión dejan entradas apagadas; doble clic y respuesta perdida no repiten una intención. Cerrar sesión pausa entradas; ausencia de pulso del navegador durante 90 segundos las pausa en el siguiente control. La vigilancia local no garantiza tiempos exactos ni liquidez.

## Qué quedó preparado

- Libro independiente en `runtime/multiasset-paper/<UUID>/account.sqlite3`, copiado consistentemente del original el 17 de noviembre. Respaldo previo y recibo en `runtime/preparation-backups/`. Conserva saldo, FILL, identidad y SPY; nunca se sobrescribió una base existente.
- Identidad y credenciales verificadas por GET contra el endpoint PAPER. La evidencia íntegra, privada y sin claves está en `runtime/account-review-*.json`.
- Comparación contable corregida a precisión USD: el residual bruto de USD 0.01000044202 equivale a USD 0.01 al comparar centavos, dentro de la tolerancia ya existente. Se conservan ambos importes y se registra la diferencia; **no se ajustan saldos ni se inventan movimientos**. El usuario autorizó expresamente la retirada de ese falso bloqueo: se completó con nueva conciliación y respaldo. Recibo privado en `runtime/precision-review-backups/` y recibo sin claves en `docs/integrated/reports/v2-account-verification.json`.
- Política `paper-experiment-entries-exits-v2` evaluada realmente en la ruta conectada. Ya no existe un rechazo incondicional como toda la estrategia. Sin evidencia independiente de expectativa y salidas, la decisión legítima sigue siendo NO OPERAR. [Criterios y autorización](docs/integrated/politica.md).
- Entrada de hasta USD 10 con reserva estimada de comisión, efectivo sin margen, diez símbolos incluyendo posiciones y compras reservadas, sin piramidación, cortos ni nuevas compras de SPY. Sin corte diario obligatorio.
- Acciones enteras asequibles: bracket nativo. Fracciones: límite DAY, qty hasta nueve decimales y stop DAY nativo tras confirmar cantidades. TP 4%, tiempo 60 minutos y deterioro son salidas locales. Parciales congelan el remanente mediante cancelación y GET antes de proteger la cantidad confirmada; una cancelación incierta conserva el bloqueo y expone claramente la falta de cobertura.
- Diario de decisiones, pronósticos/resultados, caché incremental persistente y recuperación contable. Entrenamiento por lotes y promoción de análisis permanecen separados; no se entrenó, reajustó ni promovió el modelo durante esta tarea.
- Exclusión por cuenta e instancia más bloqueo interoperable del libro original durante una sesión contable. El inventario local no encontró un proceso de trading legado activo; el recolector original conservó sus procesos. Aplicaciones externas que no usan estos locks no pueden excluirse por un lock local: órdenes o movimientos ajenos bloquean la conciliación.

## Lo que requiere otra decisión o evidencia

1. **SPY**: se mantiene la cantidad original y su FILL. No existen órdenes abiertas de protección en el GET revisado. Su precio observado estaba por debajo del stop del 2% calculado desde costo. [Procedimiento concreto y efectos para aprobación](docs/integrated/SPY_PROCEDIMIENTO.md). No hay botón para saltar este requisito.
2. **Evidencia de la estrategia**: falta una evaluación independiente del pago condicionado a probabilidades y de las salidas 2%/4%/60m, con costos y ejecuciones. El objetivo original de cinco minutos no demuestra esa expectativa. No se volvió a ajustar usando el test consultado ni la ventana prospectiva protegida. No se creó una autorización ficticia.
3. **Aceptación de órdenes en Alpaca**: no comprobada por POST. Las fracciones y stops DAY están documentados y su contrato se probó con transporte simulado; la aceptación concreta, los fills y la protección real solo podrán comprobarse después de activación manual del usuario. Un rechazo real pausa entradas.
4. **Revisión visual**: bloqueada por la herramienta al no poder identificar con confianza la URL de Edge. DOM/HTTP pasaron; no hay aprobación visual de escritorio/móvil. Tampoco se cambió la ruta móvil existente del protocolo.

## Pruebas, recuperación y archivos

[Validación y límites](docs/integrated/validacion-v2.md). Código modificado principalmente en `integrated/`, sus controles `static/`, `Abrir-Paper.cmd`, pruebas y esta documentación. `observation/`, `research/`, `protocols/`, `neural_view/`, `multiasset/`, `execution/` y el dashboard padre se conservaron.

Punto base completo verificado: `recovery-4898615.bundle`; primer avance de esta tarea: `943ec58`. El bundle final y su recibo se identifican en `CONTINUAR.md`. Los bundles no incluyen credenciales ni runtime. No restaurar código antiguo sobre datos nuevos ni sobrescribir carteras. Conservar ambas copias, verificar FILL y conciliar por GET antes de habilitar.

Para respaldar datos con la candidata detenida, usando el Python existente indicado en `CONTINUAR.md`:

```powershell
& $PaperPython -B -X utf8 -m integrated backup --output '.\test-output\respaldo-nuevo'
& $PaperPython -B -X utf8 -m integrated restore-data --source '.\test-output\respaldo-nuevo' --output '.\test-output\restauracion-nueva'
```

Ambos destinos deben ser nuevos. Nunca sustituir una base que tenga movimientos posteriores. La copia y restauración coherente también se comprobaron en el ensayo simulado. Para repetirlo sin credenciales: `& $PaperPython -B -X utf8 -m integrated simulate --output '.\test-output\ensayo-nuevo'`.

El ensayo fraccionario autenticado y persistente está en `test-output/demostracion-fraccionaria-v2-final/demonstration-fractional.json`, con sus directorios de respaldo y restauración separados. Para repetir ese recorrido en otro destino nuevo, añadir `--fractional` al comando `simulate`.
