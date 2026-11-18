# Entrega PAPER · 18 de noviembre de 2026

**Actualización posterior por autorización expresa:** ver [ENSAYO_PAPER.md](ENSAYO_PAPER.md). El usuario autorizó un ensayo PAPER sin validación de rentabilidad y especificó SPY solo como referencia. La candidata incorpora un perfil separado y mantiene la evaluación científica insuficiente. Los estados y procedimientos que siguen describen el cierre anterior; la venta de SPY ya no está autorizada en el perfil de ensayo. El recibo local no activa compras: cada sesión requiere el botón autenticado.

**Uso disponible: observación y simulación. Resultado conectado: NO OPERAR.** La evaluación terminó con evidencia insuficiente; no hay promoción que confirmar. No se envió ninguna orden externa durante el desarrollo. El protocolo del 10–23 de noviembre sigue separado y no se utilizó para evaluar.

## Abrir y usar

Desde PowerShell, en la carpeta padre `repositorio`:

```powershell
& ".\candidata-paper-v1\Abrir-Paper.cmd"
```

Si informa que 8792 tiene una versión anterior, cierra **solo la consola de la candidata** con Ctrl+C y repite el comando. No cierres el observatorio en 8787. Una segunda apertura de la misma versión reutiliza la instancia. Para ensayar con broker ficticio, añade `--demo` al mismo comando: abre un servidor separado en 8793 y exige la contraseña del panel. En demo las señales son fixtures y el reloj simulado no representa el mercado actual.

| Objetivo | Recorrido |
|---|---|
| Recopilar | Contraseña → **Abrir panel** → **Iniciar observación** → **Mercado**. **Pausar observación** detiene nuevas observaciones y compras; conserva la gestión de salidas que ya estuviera activa. |
| Consultar evidencia | **Históricos** → símbolo → **Consultar caché**. La misma vista muestra los resultados recientes disponibles: el retorno a cinco minutos es una estimación con precios históricos, no una ganancia de cartera. |
| Inspeccionar el modelo | **Red neuronal** → **Cargar explorador neuronal**. **Modelo** distingue el MLP de señales y el modelo de reanálisis, y permite desplegar los comandos de lotes. [Datos elegibles, evaluación, promoción y reversión](docs/integrated/aprendizaje.md). |
| Revisar o activar | **Comprobar requisitos** → **Estado**. Solo con todos cumplidos: **Iniciar operaciones PAPER** → revisar perfil → **Activar esta sesión PAPER**. El servidor vuelve a verificar. Hoy no procede en la cuenta conectada. |
| Pausar, recuperar y parar | **Pausar nuevas entradas** conserva las salidas activas. Tras un reinicio: **Activar solo salidas propias**, con cuenta y libro conciliados. **Detener operaciones** apaga la gestión local sin vender, cancelar órdenes pendientes ni pausar por sí mismo el observador. |
| Revisar la cartera | **Cartera** muestra posiciones, reservas y protecciones; **Actividad**, controles y bloqueos. Cerrar la pestaña deja de renovar la sesión: nuevas compras se pausan tras perder el latido (90 s); las salidas locales requieren el servidor activo. |
| Revisar SPY sin vender | Con gestión detenida: **Cartera** → **Revisar SPY por GET**. Muestra cantidad libre, costo, bid/ask con hora, efectivo estimado de venta, efecto contable y pendientes. No hay confirmación disponible con mercado cerrado, quote antiguo, cantidad cambiada u órdenes abiertas. |

**Si decides cerrar SPY**, solo después de leer esa revisión: escribe la frase exacta mostrada y pulsa **Confirmar venta única de SPY en PAPER**. La revisión dura 120 s, pertenece a la sesión y se repiten los GET antes del envío. La venta market DAY no garantiza un precio. La candidata respalda su libro y registra el cierre por sus FILL sin borrar la compra. El libro original no se actualiza: tras una venta no se debe reanudar un escritor antiguo sobre ese libro sin conciliarlo por separado. Ante parcial o respuesta perdida, vuelve a **Revisar SPY por GET**; no envíes otra venta desde otro cliente. Cerrar SPY no promueve la política.

## Resultado de la estrategia

[Informe usado por la política](docs/integrated/reports/strategy-v3.json) · [Cobertura por sesión y activo](docs/integrated/reports/evaluation-v3/sessions-assets.csv) · [Ranking de las 155 señales](docs/integrated/reports/quotes-v3/ranking.csv) · [Recorridos con cotizaciones](docs/integrated/reports/quotes-v3/quoted-scenarios.csv).

Se descargaron por GET 370.924 barras IEX, del 26 de enero al 27 de febrero: 24 sesiones anteriores al ajuste del modelo. Se generaron 184.785 pronósticos utilizables; 155 superaron o igualaron 0,80 (GLD: 12; SLV: 143). Al aplicar el ranking y los spreads históricos, solo pasó GLD el 29 de enero a las 15:38:01 UTC: probabilidad 0,8417 y spread 9,88 pb. Bajo la hipótesis de protección tardía, el bid cruzó el nivel del stop antes de poder confirmar protección. No se asignó una ejecución ni un rendimiento a ese recorrido.

Se comparó contra efectivo (0 pb) y contra la primera observación utilizable por símbolo y sesión. Los escenarios de barras usan spreads de 8 y 20 pb, entrada limitada, reserva de costos y cruce estricto; se registran huecos, ambigüedad y exposición antes de la protección. El segundo recorrido usa quotes IEX, retraso de envío, límite como precio adverso de entrada, comisión de 1 pb por lado y deslizamiento de salida de 5 pb. Evalúa stop 2 %, toma local 4 %, 60 minutos y dos observaciones de deterioro. Las medias condicionales de escenarios resueltos **excluyen los no resueltos**; no son la expectativa de una cartera. Ni el cruce de una barra ni el de una cotización demuestra liquidez o prioridad de ejecución. El diagnóstico no reproduce todas las colas, rechazos, parciales, latencias ni ejecuciones del broker.

Las 155 señales ocurrieron en solo cinco sesiones. El solapamiento y la exposición común impiden tratarlas como ensayos independientes. La ventana antecede al entrenamiento; el histórico del ajuste/test, la captura exploratoria del 9 y la ventana prospectiva protegida quedan excluidos, incluidas sus copias. **0 de 20 sesiones posteriores elegibles; ningún intervalo por activo tiene 100 pagos independientes validados.** No hay un límite inferior defendible de +5 pb. No se ajustaron los criterios. El 24 de noviembre es la primera sesión fuera de la ventana protegida, no una fecha de autorización.

## Evidencia y límites de operación

- El GET del 17 de noviembre a las 23:37 CDMX concilió en un intento: 16 GET, SPY larga y disponible 0,01311323, costo USD 9,98999955798, un FILL, cero órdenes abiertas. La cotización ya era de cierre. El panel exige GET nuevos; estos datos no constituyen una oferta actual.
- Se verificaron 76 pruebas integradas; después, 15 comprobaciones dirigidas de los controles modificados. No se suman como casos distintos. Pasaron los recorridos HTTP con autenticación, CSRF, confirmación explícita, parciales, respuesta perdida, recuperación sin duplicados, límites USD 10 y diez símbolos con reservas, cierre/reinicio y exclusión local de escritores. El ensayo de caída terminó abruptamente el trabajador ficticio tras recibir el broker la entrada: al reiniciar se adoptó un FILL, sin segundo POST y con la exposición sin protección visible.
- El ensayo HTTP fraccionario completo produjo una entrada, un stop y una salida **simulados**; restauró efectivo y dos FILL. Se verificó el arranque real del lanzador en modo simulado, la reutilización del servidor, la exigencia de login y el cierre. Pasó el DOM del panel. No se verificó visualmente el escritorio ni el Samsung: el host de navegador no estuvo disponible y la ventana nativa identificada correspondía al observatorio.
- [Fracciones según Alpaca](https://docs.alpaca.markets/us/docs/fractional-trading) y [contratos de órdenes](https://docs.alpaca.markets/us/docs/orders-at-alpaca): la sección de tipos admite cantidades fraccionarias DAY para market, limit y stop; la misma página conserva una nota de alcance más restrictiva. El código exige activo fraccionable y sesión regular. No se comprobó aceptación por POST externo. Un stop DAY vence al cierre y no garantiza precio. Los locks locales no excluyen clientes remotos ajenos.

## Acceso Samsung: decisión separada

Con la candidata actual abierta en el PC, ejecuta el mismo lanzador con `--revisar-movil`: muestra la dirección HTTPS privada prevista en 8443. **Solo si apruebas crear el acceso** ejecútalo con `--confirmar-ruta-privada`. Comprueba el destino local, que no haya conflicto ni Funnel y que el protocolo en 443 → 8787 se conserve. Después, en el Samsung: Tailscale → conectar a tu tailnet → navegador → dirección impresa → contraseña del panel. Requiere permisos del servicio y ACL de la tailnet. La ruta no se creó durante el desarrollo ni se probó desde el teléfono.

## Recuperación y reproducción

El bundle completo `recovery-paper-v3.bundle` contiene código, pruebas e informes, sin credenciales. La verificación se hace clonando a un destino nuevo, sin sobrescribir libros. La copia privada `test-output/v3-data` contiene los datos de evaluación, una captura coherente del observador y copias SQLite independientes. Se verificó su restauración en `test-output/v3-rest`: **524 archivos, 7.930 registros encadenados, 472 archivos crudos de observación; saldos, órdenes y FILL idénticos**. No es una instantánea atómica entre todos los procesos. Conciliar por GET antes de gestionar y no restaurar sobre una cartera más reciente.

Desde la carpeta de la candidata, con el Python de investigación indicado en CONTINUAR.md y destinos **nuevos**, se puede reproducir sin otra descarga:

```powershell
& $PaperPython -B -X utf8 -m integrated.evaluate --output test-output/replay-bars
& $PaperPython -B -X utf8 -m integrated.quote_replay --output test-output/replay-quotes
& $PaperPython -B -X utf8 -m integrated.evaluation_result test-output/replay-bars test-output/replay-quotes test-output/replay-strategy.json
```
