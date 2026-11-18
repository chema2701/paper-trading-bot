# Continuación exacta — candidata PAPER

**Rediseño visual del 18/11:** ver `docs/integrated/diseno-dashboard.md` y `docs/integrated/referencia-day-trader.md`. Interfaz nativa inspirada en Tabler MIT, tema oscuro/claro, monitor filtrable y gráfico SVG de cierres de la caché. Se conservaron los siete controles, autenticación, aviso de ensayo sin validar y SPY solo referencia. No cambió el motor, los modelos, los datos, los endpoints ni la autorización local. Day Trader Skill se revisó como referencia; no se instaló ni ejecutó. Cambios visuales disponibles recargando Ctrl+F5, sin reiniciar por este motivo el servidor. Verificación: 7 casos HTTP con broker ficticio, DOM ampliado (temas, filtros, rangos, ausencia de curvas inventadas), estructura HTML y vista de prueba de solo lectura con 381 cierres SPY. Revisión visual no aprobada por fallos del entorno de navegador; no hay capturas. No se enviaron órdenes ni se reiniciaron servidores operativos. Respaldo: `recovery-paper-terminal-20261118.bundle` y restauración separada en `test-output/restored-paper-terminal-20261118`.

**Actualización autorizada del 18/11: ENSAYO_PAPER.md es la guía vigente para la candidata.** El usuario autorizó un modo experimental PAPER sin exigir ventaja demostrada y confirmó SPY solo como referencia, sin vender el lote heredado. `integrated/trial.py` mantiene la autorización local separada de la evaluación científica. El recibo `config/paper-trial.local.json` configura elegibilidad; el usuario debe activar cada sesión desde el dashboard. No enviar órdenes desde mantenimiento ni iniciar/reiniciar servidores por su cuenta. No modificar diarios, libros, modelo ni protocolo original. La excepción de protección se limita al lote SPY original exacto, que sigue visible y contando en los diez cupos. Revisión SPY de lectura y venta bloqueada en este modo. La evaluación previa no cambia ni se presenta como aceptada. El servidor viejo requiere cierre manual de su consola; el nuevo identificador de versión evita reutilizarlo.

**Verificación del ensayo:** 85 casos distintos aprobados (9 nuevos), prueba dirigida posterior a la corrección de etiqueta de política y DOM del dashboard aprobados. Recibo público: `docs/integrated/reports/trial-20261118-verification.json`; registros privados en `test-output/trial-20261118/`. Todas las órdenes de prueba fueron de un broker ficticio y las conexiones externas se prohibieron. No se verificó aceptación de POST en Alpaca ni se aprobó revisión visual. La autorización local está preparada, pero los servidores existentes no se reiniciaron y las operaciones no se activaron. La ausencia o alteración del recibo deshabilita el ensayo; no confundirla con una validación científica. El respaldo de código de esta actualización es `recovery-paper-trial-20261118.bundle`; la autorización privada se conserva separada del Git.

**Estado vigente del 18/11:** [CIERRE_PAPER.md](CIERRE_PAPER.md) sustituye a los handoffs anteriores. Se ensambló y verificó `docs/integrated/reports/strategy-v3.json`; no hay que repetir descargas, simulaciones ni conciliación histórica. Decisión final: evidencia insuficiente, sin promoción. Previo recuperable: `7b82361` sobre `9fdec26`. Entrega posterior: rama actual y `recovery-paper-v3.bundle`, restauración de código en `test-output/restored-v3`. Evidencia privada: `test-output/v3-all-01.log` (76), `v3-resume-01.log` (15 dirigidas), `v3-crash-02/result.json`, `v3-http-final/demonstration-fractional.json`, `v3-rest/verified-checkpoint.json`. Se corrigieron en el lanzador el sondeo de puerto libre de Windows y el BOM del lock de dependencias; prueba aislada: `tests/launcher_smoke.py`. La aplicación nueva se carga cerrando solo la candidata anterior en 8792 y usando el lanzador; no detener 8787. No se autorizaron ni ejecutaron venta SPY, promoción, órdenes externas ni creación de ruta móvil. No renovar ni quitar bloqueos por el mero paso del tiempo. Cualquier futura revisión de SPY comienza con GET nuevos en el panel. Lo que sigue es contexto histórico.

**Cierre v3 (sobre 9fdec26).** Evaluación ejecutada sin abrir el test ni el protocolo: `docs/integrated/reports/evaluation-v3/report.json`, 24 sesiones anteriores al ajuste, 184785 vectores, 155 señales. Materia prima íntegra en `runtime/eval-v3-iex-raw`; `python -m integrated.evaluate --output <directorio-nuevo>` reproduce desde caché. No es autorización. Ranking con cotizaciones: `python -m integrated.quote_replay --acquire --output <directorio-nuevo>` reutiliza las descargas privadas por símbolo/sesión. GET contable del 17/11 a las 23:37 CDMX: coherente, SPY 0.01311323, 1 FILL, cero órdenes abiertas; cotización antigua de cierre. Sin ventas externas. Implementados revisión/confirmación SPY, pausa de observación, resultados en Históricos y detección de versión al arrancar. Los detalles v2 que siguen son históricos; ver la entrega v3 para el punto de reanudación vigente.

Fecha: 17-11-2026, Ciudad de México. Rama `candidate/integrated-paper-v1`. Base recibida `4898615`; árbol de la candidata limpio al comenzar. Cambio local previo del dashboard padre conservado. Primer commit de avance: `943ec58`.

## Límites

Solo PAPER. Nunca ejecutar `main.py` ni `run_bot.ps1`, enviar órdenes externas durante desarrollo, cambiar el protocolo del 10 al 23 de noviembre o usar test histórico/prospectivo protegido para ajustar estrategia. Mantener SPY, saldos y FILL originales. Autorización explícita de esta tarea: copiar consistentemente el libro original a libro independiente nuevo, con respaldo. El usuario también autorizó retirar exclusivamente el falso bloqueo de precisión generado durante esta tarea, mediante GET y respaldo; no es una autorización para cambiar movimientos ni SPY.

## Estado del código

- Motor conectado evalúa ranking, probabilidad, calidad/caducidad, expectativa independiente, costos y riesgo; política versionada separada. Falta validación independiente de sus pagos/salidas: NO OPERAR es una conclusión condicional real, no un retorno incondicional.
- Fracciones limit DAY <= USD 10 incluyendo reserva estimada de comisión; stop DAY para cantidad confirmada, salidas TP/tiempo/deterioro locales. Cancela remanente de una entrada parcial antes de proteger; cancela stop y exige GET terminal antes de vender. Nunca repite identidades POST/DELETE inciertas. Maneja carrera de fill del stop y cancelación. Un rechazo deja revisión pendiente.
- Rutas enteras bracket conservadas. SPY/importadas excluidas de gestión automática; protección de legado sigue siendo requisito.
- Preflight distingue credenciales, libro, identidad, otro escritor, conciliación, protección, efectivo, mercado, datos y autorización de política. Diálogo de perfil para activación; botón bloqueado explica causas. Control adicional solo de salidas propias para recuperación autenticada sin compras.
- Históricos/diarios/caché persistentes; pesos originales sin cambios. Aprendizaje por lotes existente separado, sin entrenamientos nuevos.
- Libro preparado por copia del original. Respaldos y recibos privados (sin claves) en `runtime/preparation-backups/` y, para corrección autorizada de metadatos, `runtime/precision-review-backups/`.
- `integrated/account_review.py` aplica un filtro GET-only y guarda evidencia íntegra local. No habilita gestión ni compras. La diferencia de efectivo en bruto se conserva: USD 0.01000044202; comparación en centavos USD 0.01 dentro de tolerancia previa. `precision_review.resolve` solo admite el caso registrado, con nueva conciliación, respaldo y comprobación de inmutabilidad financiera. No ofrece desbloqueo genérico desde la UI.

## Procesos y uso

Se conservaron procesos originales de protocolo/dashboard (PID 7188/27052) y el servidor de candidata ya abierto (5856/7100); no se terminaron ni reiniciaron. El helper propio de QA visual se cerró mediante su centinela y terminó con código 0. La herramienta visual bloqueó la revisión por no identificar con confianza la URL de Edge; no reintentar con otra tecnología para saltar esa protección.

El proceso viejo de la candidata mantiene código viejo: el usuario debe cerrar **solo su consola** con Ctrl+C y ejecutar `Abrir-Paper.cmd` para cargar la versión nueva. La nueva versión abre navegador; requiere autenticación y activación manual. El protocolo en 8787 permanece independiente. Sin cambios de firewall, proxy, tareas o ruta móvil.

Python existente, sin instalar paquetes:

```powershell
$PaperPython = 'C:\Users\jmns2\Documents\Codex\2026-11-08\trading-bot-predictive-research-v1\.venv-research\Scripts\python.exe'
```

El sandbox no accede a su ejecutable base: usar ejecución aprobada fuera de sandbox. Git puede exigir `-c safe.directory=<ruta-absoluta-de-esta-candidata>` por propietario distinto; no cambiar configuración global.

## Evidencia y siguiente paso

Leer `ENTREGA_PAPER.md`, `docs/integrated/politica.md`, `docs/integrated/validacion-v2.md` y `docs/integrated/SPY_PROCEDIMIENTO.md`. Los informes de pruebas y preservación están en `docs/integrated/reports/v2-*`; los intentos fallidos previos se conservan y se distinguen del informe final. No repetir entrenamiento ni pruebas extensas ya aprobadas sin cambios/fallos nuevos.

Verificar `git status` y último commit antes de continuar. No borrar ni recrear runtime. Revisar el recibo final de cuenta y la corrección autorizada de metadatos; después, los impedimentos reales restantes son SPY y validación independiente de política. La aprobación de un procedimiento para SPY no equivale a activar operaciones desde el dashboard: ningún envío externo durante mantenimiento.

Siguiente decisión del usuario: revisar el procedimiento SPY. No colocar un stop por encima de una cotización que ya cruzó el umbral original ni fabricar una excepción contable para permitir compras. Mantener compras bloqueadas hasta resolver protección y acreditar política con datos independientes permitidos.

## Cierre de esta tarea

La corrección de metadatos autorizada quedó completada, con saldo/FILL intactos y cuenta pausada: ver `docs/integrated/reports/v2-account-verification.json`. 134 casos Python distintos acreditados mediante integración y reintentos dirigidos; DOM neuronal 13/13, observación 10/10 e integrado correctos. La limitación MAX_PATH del caché se corrigió sin cambiar datos originales. La guardia final vuelve a evaluar expectativa con el spread actualizado y registra la decisión junto con la identidad de orden. Las cotizaciones de análisis reutilizan el GET batched del ranking; el envío obtiene cotización fresca.

Ensayo fraccionario autenticado persistente: `test-output/demostracion-fraccionaria-v2-final/demonstration-fractional.json`; respaldo/restauración en carpetas hermanas nuevas. Cero órdenes externas; no se activó la cuenta PAPER real. Ver informe `v2-demostracion-fraccionaria.txt`.

Recuperación de código: bundle base `recovery-4898615.bundle`; bundle final `recovery-paper-v2.bundle`, restauración de comprobación `test-output/restored-v2` y recibo de commit/SHA256/verificación `runtime/delivery-v2-receipt.json`. Estos archivos no se incluyen en Git por ser respaldos/datos; los documentos y evidencias sin claves sí. El hash final se obtiene del recibo para evitar una referencia autorreferencial. Comprobar ese recibo antes de restaurar y nunca copiar sobre una cartera que tenga movimientos posteriores.
