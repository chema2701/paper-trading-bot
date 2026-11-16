# Política exacta v1 y protección

Versión de ejecución: `paper-cash-10-v1`. Modelo original: bundle SHA256 `9a48f35926db02f190c5acb2df79ac661e00fca008e7ad5b961b238e6d1b8782`; frozen.json SHA256 `b64de65d7a3f240f34402bad15f59953ddbbe1795c1c1d6d5d106f928c9fc3c4`. Ambos conservan umbral 1.01 y NO OPERAR. No hay cambio de umbral, reentrenamiento histórico ni nueva política de compra conectada aceptada.

## Comprar

En conexión Alpaca, **nunca compra con la política entregada**, aunque exista probabilidad alta o puntuación de reglas alta. Una sesión manual puede funcionar sin órdenes. Un modelo de análisis promovido tampoco sustituye esta regla: incorporar una política operativa distinta exigiría otra versión explícita, evidencia permitida y revisión.

Para acreditar la infraestructura, el broker **exclusivamente sintético** permite una política fixture separada. Exige conjuntamente: ranking diario válido (tendencia, momentum, volatilidad, liquidez, precio, calendario y spread de las reglas trend-momentum-v1 existentes), validación aceptada identificada como fixture, probabilidad neta >=0.80, calidad de datos, y expectativa bruta menos spread observado menos 2×(1 pb de comisión +5 pb de deslizamiento) >=5 pb. No usa esa fórmula ni su umbral para comprar en Alpaca.

La infraestructura de entrada exige además:

- Acción manual autenticada con CSRF, identidad durable, sesión vigente y propietario de sesión autorizado.
- Endpoint paper fijo, UUID de cuenta esperado, cuenta ACTIVE/USD sin bloqueo, deuda ni cortos.
- Conciliación por órdenes y actividades FILL, libro íntegro, sin bloqueos persistentes ni identidades inciertas.
- Mercado regular abierto, reloj remoto con desfase <=30 s; ninguna orden nueva se encola fuera de sesión.
- Quote bid/ask y tamaños auténticos, antigüedad <=30 s, spread <=30 pb; precio mínimo USD 5.
- Una acción entera, límite = ask×1.001 redondeado hacia arriba al centavo; importe <=USD 10; no se recurre a fracciones ni se aumenta capital por entrada.
- Stop = límite×0.98 redondeado **hacia arriba**, para no ampliar el 2% por redondeo; debe quedar al menos USD 0.01 por debajo del bid. Take-profit = límite×1.04 redondeado hacia arriba.
- Bracket nativo limit/GTC, extended_hours=false. No SPY, símbolo ya mantenido o con entrada pendiente; máximo diez símbolos contando ambos conjuntos y SPY. Efectivo suficiente para todas las reservas y la nueva intención; no usa buying_power con margen ni exige invertir efectivo restante.
- Protecciones nativas completas de posiciones previas; SPY sin protección bloquea la habilitación. No se modifica su posición durante esta entrega.

Una identidad por símbolo/sesión/perfil impide duplicados incluso tras rechazo, cancelación o timeout. La reserva se calcula sobre cantidades pendientes a su límite. Antes del POST se verifica otra vez sesión, pausa, quote y mercado, después de cualquier espera por cuota. El marcador submitting está comprometido en disco antes de la red.

## Mantener y salir

- Mantener mientras no se produzca una salida y exista protección íntegra. Falta de datos no fabrica una señal. Un stop o take-profit alojado en Alpaca puede ejecutarse sin navegador ni proceso local.
- Protección: contabilizar únicamente FILL auténticos del stop/take-profit y la cancelación/ajuste del hermano. Un disparador del 2% **no garantiza pérdida máxima del 2%**: gaps, latencia, ejecución parcial, liquidez y fallos del proveedor pueden excederlo. En mercados extremos ambos hijos pueden llenarse antes de cancelarse; la contabilidad detecta exceso/posible corto y bloquea, sin corregir saldos automáticamente.
- Tiempo: desde el primer FILL confirmado, >=60 minutos de reloj, en la siguiente observación de sesión regular. No son 60 minutos de garantía de liquidación ni se descuentan noches.
- Deterioro: dos señales distintas, cada una con fecha de emisión de antigüedad entre 0 y 90 s, con P(neto positivo)<0.50. Repetir la misma observación no incrementa el contador. Una señal favorable o caducada reinicia el contador. Después de reinicio se necesitan de nuevo dos observaciones.
- Tiempo/deterioro solo gestionan entradas propias `paper-cash-10-v1:`; nunca SPY ni compras heredadas. Requieren entrada llena, ambos hijos nativos activos y posición conciliada. Reemplazan el take-profit por un límite al bid vigente si queda por encima del stop +USD 0.01; conservan el stop. Si el precio está en zona de stop, conservan la protección sin crear otra venta.
- Un PATCH tiene identidad ix persistida antes del envío y solo un intento. GET recupera el nuevo broker_id y su relación replaces. Se conserva evidencia auténtica y alias contables, sin inferir FILL. Rechazo/timeout pendiente se muestran y bloquean nuevas entradas; no se cancela el grupo para vender ni se repite PATCH automáticamente. La orden límite puede permanecer sin llenar; la salida no está garantizada.
- Un parcial de entrada se registra y pausa entradas por protección incompleta: Alpaca no activa los hijos hasta completar la entrada. No se presenta como protegido ni se fuerza una segunda compra para completarlo. Cualquier intervención adicional necesita revisión; la infraestructura conserva su identidad, reserva y evidencia.

El seguimiento local obtiene barras cerradas por minuto y consulta evidencia del broker por ciclos de 60 s, con límites y recuperación GET acotada (20 s, hasta tres observaciones para confirmar discrepancias). No genera ticks ni hace seguimiento auténtico por segundo. La comprobación ligera del pulso de navegador cada 5 s no descarga mercado.

Pausa, detención, desconexión, cierre de navegador o cierre del servidor no cancelan protecciones nativas. Pausar conserva gestión local; detener la termina. Las entradas GTC ya aceptadas pueden llenarse posteriormente, incluso después de detener. El estado del proveedor debe revisarse antes de volver a habilitar.

## Documentación oficial consultada el 15-11-2026

- [Fractional Trading](https://docs.alpaca.markets/us/docs/fractional-trading): documenta market/limit/stop/stop-limit fraccionarios con DAY y hasta nueve decimales de qty, así como restricciones y declaraciones que no son totalmente uniformes dentro de la página. Eso no acredita una combinación fraccionaria bracket/GTC con protección persistente.
- [Placing Orders](https://docs.alpaca.markets/us/docs/orders-at-alpaca): fracciones no admiten GTC en la matriz de vigencias; bracket permite DAY/GTC, no extended hours, y activa hijos solo cuando la entrada se llena por completo. Explica reemplazos y riesgos de ejecución de ambos hijos.
- [Replace Order by ID](https://docs.alpaca.markets/us/reference/patchorderbyorderid-1): reemplazar crea una orden con nueva identidad; documenta replaces/replaced_by y restricciones. La candidata recupera evidencia por GET y no presupone éxito por haber enviado PATCH.

Decisión conservadora de esta versión: no ofrecer fracciones protegidas como función acreditada ni sustituir protección nativa por vigilancia de software. No se enviaron órdenes externas para experimentar con capacidades del proveedor.
