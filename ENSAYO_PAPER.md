# Ensayo PAPER autorizado · 18 de noviembre de 2026

El usuario autorizó pruebas experimentales con dinero virtual y confirmó que **SPY es únicamente referencia para los cálculos de otros activos**. Esta autorización configura la elegibilidad del ensayo; no activa el motor ni autoriza un envío durante mantenimiento.

## Abrir

Cerrar únicamente la consola anterior de la candidata en 8792 con Ctrl+C y ejecutar:

```powershell
& 'C:\Users\jmns2\Documents\Codex\2026-11-05\trading-bot-dashboard-8c1cce6\repositorio\candidata-paper-v1\Abrir-Paper.cmd'
```

Entrar en `http://127.0.0.1:8792/`: **Abrir panel → Iniciar observación → Comprobar requisitos → Estado**. Con requisitos actuales cumplidos: **Iniciar operaciones PAPER → revisar el perfil → Activar esta sesión PAPER**. Se comprueba de nuevo cuenta, conciliación, efectivo, reservas, exclusión de escritores, reloj, mercado, calidad y antigüedad de los datos. El mercado debe estar abierto; no se encolan compras para la apertura.

El arranque conserva compras y gestión apagadas. Los procesos en curso no se actualizan automáticamente. No cerrar el recolector del protocolo en 8787.

## Política separada y honesta

`paper-manual-trial-v1` permite probar una estrategia sin exigir todavía evidencia de rentabilidad. Se identifica como **ENSAYO PAPER · SIN VALIDAR**. La probabilidad neta mínima sigue en 0.80, junto con el ranking diario, liquidez, spread, datos válidos y modelo congelado correcto. No se rebajan umbrales para provocar actividad. Es posible tener cero compras; no hay promesa de ganancia ni una expectativa neta inventada.

El informe científico anterior sigue intacto y su conclusión continúa siendo insuficiente. No se fabrica ni se promueve un informe aceptado. Se conservan el modelo, los objetivos a cinco minutos y el protocolo original. La autorización explícita de ensayo es una condición distinta de la validación científica.

El recibo privado `config/paper-trial.local.json` está vinculado a esta cuenta PAPER, el modelo congelado y el perfil autorizado: USD 10 máximo por entrada con reserva de comisión, diez posiciones contando SPY y compras pendientes, sin margen, cortos ni piramidación. Si el recibo falta o cambia de forma incompatible, se bloquean las compras. No contiene claves, no se publica ni se copia a otra cuenta. Antes de un POST se vuelve a comprobar la política vigente.

## SPY como referencia, sin órdenes

El modelo ya usa retornos de SPY a uno y cinco minutos, su volatilidad y el retorno del activo menos el de SPY. Es una comparación de mercado; no es un precio mínimo ni una garantía de seguridad.

La compra heredada de **0.01311323 SPY** permanece visible, conciliada y contabilizada, sin compras, ventas, cambios de costo ni protección gestionada por la candidata. Su exposición sigue existiendo y consume un cupo de las diez posiciones. Solo ese lote original, con identidad, cantidad, costo y FILL intactos, se excluye de las protecciones exigidas a operaciones gestionadas. Cualquier alteración o posición adicional de SPY vuelve a bloquear la excepción. Las protecciones de los demás activos siguen siendo obligatorias.

En **Cartera**, la revisión de SPY es de lectura. La ruta de confirmación de venta rechaza la acción incluso si se intenta llamar directamente. Las nuevas compras y las salidas automáticas también excluyen SPY.

## Gestión y límites

Se conservan entrada limitada, stop 2%, take-profit 4%, salida temporal a 60 minutos y deterioro de dos observaciones recientes distintas. El stop no garantiza pérdida ni precio. Las fracciones usan stop DAY después de confirmar el FILL; existen intervalos sin protección y los stops DAY vencen al cierre. Las salidas locales necesitan el servidor activo. Rechazos, parciales inciertos, datos antiguos, desconexión y respuestas perdidas conservan sus bloqueos.

**Pausar nuevas entradas** conserva salidas propias. **Detener operaciones** termina gestión local sin vender ni cancelar órdenes externas. Tras reiniciar, **Activar solo salidas propias** recupera gestión después de conciliar; nunca gestiona SPY ni habilita compras. Un reinicio o recuperación de Internet no reactiva entradas.

La aceptación de órdenes de esta cuenta por Alpaca solo se comprueba después de la activación manual del usuario. Las pruebas durante mantenimiento usan un broker ficticio con conexión externa prohibida. Ninguna prueba simulada demuestra rentabilidad o ejecución real. La revisión visual y el acceso Samsung conservan los pendientes documentados en CIERRE_PAPER.md.

El aprendizaje permanece por lotes y promoción manual. No se cambia el modelo mientras opera. Los datos del protocolo protegido no se reutilizan para ajustar el ensayo.
