# SPY heredada: [flujo autenticado vigente](../../CIERRE_PAPER.md)

La propuesta histórica siguiente no es el procedimiento de envío actual. La candidata v3 permite revisar el lote y confirmarlo una sola vez desde Cartera; no vender desde otro cliente ni importar manualmente un segundo FILL.

**No ejecutado.** Se conservaron posición, FILL y ausencia de órdenes externas. La autorización para retirar el falso bloqueo de precisión NO autoriza este procedimiento ni una sesión operativa.

## Evidencia GET

Cuenta PAPER esperada verificada. Posición SPY larga: **0.01311323 acciones**, costo contable exacto USD 9.98999955798; promedio del proveedor USD 761.826. Un FILL original, ninguna orden abierta. Cotización IEX del **17-11-2026 a las 10:06:16, Ciudad de México**: bid 732.17, ask 732.32; esta cotización ya no debe utilizarse para enviar una orden nueva. SPY figura fractionable=true.

Stop del 2% desde el promedio original, redondeado hacia arriba: **746.59**. El mercado observado ya estaba por debajo. Colocar ese stop no recupera el riesgo original del 2%: puede rechazarse o dispararse inmediatamente. No se debe redefinir silenciosamente la referencia ni afirmar que la pérdida máxima será 2%.

## Decisión que necesita autorización

Conservar SPY tal como está mantiene bloqueadas las compras nuevas de la candidata. La ruta automática nueva no gestiona posiciones importadas. No existe un bracket/OCO fraccionario persistente acreditado que permita resolver el requisito simplemente agregando una orden GTC.

Para retirar esta exposición heredada sin inventar una protección imposible desde costo, el procedimiento propuesto para aprobación es **cerrar únicamente SPY en PAPER**, mediante una venta simple market DAY de la cantidad confirmada. Cambia la posición externa: no se realizará sin autorización específica. El usuario deberá ejecutar la operación desde su dashboard de Alpaca PAPER, o autorizar e iniciar expresamente un flujo autenticado específico; la candidata actual excluye SPY y no tiene un botón que lo haga subrepticiamente. No se ejecutará desde mantenimiento.

1. Mantener entradas de la candidata apagadas. Excluir escritor de la cuenta; guardar respaldo contable consistente en destino nuevo.
2. Repetir GET de identidad, reloj, posición SPY, qty_available, órdenes abiertas y FILL. Si cantidad cambió, existe venta pendiente, mercado cerrado o evidencia incompleta: detener el procedimiento y presentar una revisión nueva. No cancelar órdenes ajenas.
3. Presentar para aprobación la cantidad real y costo actualizado. Con la evidencia indicada, el contenido de la orden sería:

```json
{
  "symbol": "SPY",
  "qty": "0.01311323",
  "side": "sell",
  "type": "market",
  "time_in_force": "day",
  "order_class": "simple",
  "extended_hours": false,
  "client_order_id": "spy-legacy-review-20261117-exit-v1"
}
```

4. Solo tras autorización específica y acción manual del usuario, enviar una vez. Una respuesta perdida se recupera por client_order_id/GET; no reenviar ni aumentar qty. Confirmar parciales y cantidad restante; nunca abrir un corto.
5. Guardar respuesta y actividades FILL auténticas. Importar explícitamente esa orden/FILL revisados al libro independiente, con respaldo y trazabilidad, conservando la compra original y todos sus movimientos. Ese cambio contable requerirá la autorización correspondiente: la conciliación actual bloquea movimientos externos desconocidos en vez de inventarlos. No reinicializar saldos ni sobrescribir bases.
6. Conciliar cuenta/efectivo/posiciones/órdenes por GET. Retirar el requisito de protección de SPY solo si la posición confirmada es cero. La autorización de estrategia sigue siendo un requisito independiente; cerrar SPY por sí solo no habilita compras.

Efectos estimados con la cotización histórica citada: ingreso aproximado USD 9.60 y pérdida PAPER realizada aproximada USD 0.39 frente al costo. **No es un precio garantizado**: una orden market admite deslizamiento, comisiones y parciales. El saldo y la cantidad solo se actualizarían a partir de FILL reales.

Si se prefiere conservar SPY con una protección nueva, hace falta aprobar por separado una nueva referencia de riesgo, protección DAY con vencimiento y gestión de legado. Por ejemplo, 2% por debajo del bid citado daría 717.53, que supone una caída aproximada de 5.8% desde el costo original, no 2%. Ese cambio NO está autorizado, no se implementó como excepción oculta y no resuelve por sí solo TP/tiempo ni la conciliación de órdenes importadas. Hasta decidirlo, SPY permanece intacta y bloquea nuevas entradas.
