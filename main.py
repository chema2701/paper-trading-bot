import pandas as pd

from data.market_data import obtener_datos

from data.live_quote import obtener_cotizacion_actual

from strategy.soft_trend import obtener_ultima_senal

from risk.risk_manager import calcular_posicion_objetivo

from monitoring.equity_tracker import registrar_equity

from execution.paper_engine import (
    cargar_estado,
    proteger_ciclo_contable,
    exigir_estado_activo,
    aplicar_rendimiento_cash,
    calcular_valor_portafolio,
    calcular_orden,
    ejecutar_orden_paper,
    marcar_semana_procesada
)

from execution.rebalance_guard import (
    obtener_corte_semanal_confirmado,
    verificar_rebalanceo,
    requiere_cambio_exposicion
)

from execution.order_manager import (
    obtener_orden_pendiente,
    crear_orden_pendiente,
    eliminar_orden_pendiente
)


# ============================================================
# CONFIGURACIÓN
# ============================================================

TICKER = "SPY"

CAPITAL_INICIAL = 10000.00

PERMITIR_FRACCIONES = True

EJECUTAR_PAPER = True


# ============================================================
# OBTENER PRECIO PARA VALORAR CARTERA
#
# Mercado abierto:
#     precio intradía
#
# Mercado cerrado:
#     último cierre diario completo
# ============================================================

def obtener_precio_valoracion(
    datos
):

    ultimo_cierre = float(
        datos[
            "Close"
        ].iloc[-1]
    )

    try:

        cotizacion = obtener_cotizacion_actual(
            TICKER
        )

        return {

            "precio":
                cotizacion[
                    "precio_actual"
                ],

            "fuente":
                "INTRADÍA",

            "timestamp":
                cotizacion[
                    "timestamp"
                ]
        }


    except ValueError:

        return {

            "precio":
                ultimo_cierre,

            "fuente":
                "ÚLTIMO CIERRE",

            "timestamp":
                datos.index[-1]
        }


# ============================================================
# PROCESAR ORDEN PENDIENTE
# ============================================================

def procesar_orden_pendiente(
    estado
):

    exigir_estado_activo(estado)
    orden_pendiente = obtener_orden_pendiente(
        estado
    )


    if orden_pendiente is None:

        return False


    print("\n")
    print("=" * 60)
    print("ORDEN PENDIENTE")
    print("=" * 60)


    print(
        f"Ticker: "
        f"{orden_pendiente['ticker']}"
    )


    print(
        f"Semana: "
        f"{orden_pendiente['semana']}"
    )


    print(
        f"Fecha señal: "
        f"{orden_pendiente['fecha_senal']}"
    )


    print(
        f"Exposición objetivo: "
        f"{orden_pendiente['exposicion_objetivo'] * 100:.0f}%"
    )


    # ========================================================
    # PROTECCIÓN CONTRA DUPLICADOS
    # ========================================================

    if (
        estado.get(
            "ultima_semana_rebalanceada"
        )
        ==
        orden_pendiente[
            "semana"
        ]
    ):

        print("\n")

        print(
            "La semana de esta orden "
            "ya aparece como procesada."
        )

        print(
            "Se elimina la orden pendiente "
            "sin volver a operar."
        )


        eliminar_orden_pendiente(
            estado
        )


        return True


    # ========================================================
    # COTIZACIÓN EN VIVO
    # ========================================================

    try:

        cotizacion = obtener_cotizacion_actual(
            orden_pendiente[
                "ticker"
            ]
        )


    except ValueError as error:

        print("\n")

        print(
            "La orden sigue PENDIENTE."
        )

        print(
            f"Motivo: {error}"
        )


        return True


    precio = (
        cotizacion[
            "precio_actual"
        ]
    )


    timestamp = (
        cotizacion[
            "timestamp"
        ]
    )


    print("\n")
    print("=" * 60)
    print("COTIZACIÓN PARA EJECUCIÓN")
    print("=" * 60)


    print(
        f"Hora NY: "
        f"{timestamp}"
    )


    print(
        f"Precio actual: "
        f"${precio:.2f}"
    )


    print(
        f"Open de hoy: "
        f"${cotizacion['apertura_sesion']:.2f}"
    )


    # ========================================================
    # VALOR DE LA CARTERA
    # ========================================================

    cartera = calcular_valor_portafolio(

        estado,

        orden_pendiente[
            "ticker"
        ],

        precio
    )


    objetivo = calcular_posicion_objetivo(

        capital=
            cartera[
                "patrimonio"
            ],

        precio=
            precio,

        exposicion_objetivo=
            orden_pendiente[
                "exposicion_objetivo"
            ],

        permitir_fracciones=
            PERMITIR_FRACCIONES
    )


    orden = calcular_orden(

        estado,

        orden_pendiente[
            "ticker"
        ],

        objetivo[
            "acciones_objetivo"
        ]
    )


    print("\n")
    print("=" * 60)
    print("ORDEN CALCULADA")
    print("=" * 60)


    print(
        f"Patrimonio actual: "
        f"${cartera['patrimonio']:,.2f}"
    )


    print(
        f"Acciones actuales: "
        f"{orden['acciones_actuales']:.4f}"
    )


    print(
        f"Acciones objetivo: "
        f"{orden['acciones_objetivo']:.4f}"
    )


    print(
        f"Acción: "
        f"{orden['accion']}"
    )


    print(
        f"Cantidad: "
        f"{orden['cantidad']:.4f}"
    )


    # ========================================================
    # PREVIEW
    # ========================================================

    if not EJECUTAR_PAPER:

        print("\n")

        print(
            "EJECUTAR_PAPER = False"
        )

        print(
            "La orden sigue pendiente."
        )


        return True


    # ========================================================
    # EJECUTAR
    # ========================================================

    if orden[
        "accion"
    ] == "MANTENER":

        print("\n")

        print(
            "No es necesario comprar ni vender."
        )


    else:

        resultado = ejecutar_orden_paper(

            estado=estado,

            ticker=
                orden_pendiente[
                    "ticker"
                ],

            precio=
                precio,

            acciones_objetivo=
                objetivo[
                    "acciones_objetivo"
                ],

            fecha=
                timestamp
        )


        print("\n")
        print("=" * 60)
        print("OPERACIÓN PAPER EJECUTADA")
        print("=" * 60)


        print(
            f"Acción: "
            f"{resultado['accion']}"
        )


        print(
            f"Cantidad: "
            f"{resultado['cantidad']:.4f}"
        )


        print(
            f"Precio: "
            f"${resultado['precio']:.2f}"
        )


        print(
            f"Costo: "
            f"${resultado['costo']:.2f}"
        )


        print(
            f"Acciones finales: "
            f"{resultado['acciones_finales']:.4f}"
        )


        print(
            f"Cash final: "
            f"${resultado['cash_final']:,.2f}"
        )


    # ========================================================
    # MARCAR SEMANA PROCESADA
    # ========================================================

    marcar_semana_procesada(

        estado=estado,

        clave_semana=
            orden_pendiente[
                "semana"
            ],

        exposicion_objetivo=
            orden_pendiente[
                "exposicion_objetivo"
            ],

        fecha=
            timestamp
    )


    eliminar_orden_pendiente(
        estado
    )


    print(
        f"\nSemana "
        f"{orden_pendiente['semana']} "
        f"procesada correctamente."
    )


    print(
        "Orden pendiente eliminada."
    )


    return True


# ============================================================
# MAIN
# ============================================================

@proteger_ciclo_contable
def main():

    print("=" * 60)
    print("TRADING BOT - PAPER MODE")
    print("=" * 60)


    # ========================================================
    # ESTADO
    # ========================================================

    estado = cargar_estado(
        CAPITAL_INICIAL
    )


    # ========================================================
    # RENDIMIENTO DEL CASH / T-BILLS
    # ========================================================

    rendimiento_cash = aplicar_rendimiento_cash(
        estado
    )


    print("\n")
    print("=" * 60)
    print("RENDIMIENTO CASH / T-BILLS")
    print("=" * 60)


    print(
        f"Días acreditados: "
        f"{rendimiento_cash['dias_aplicados']}"
    )


    if rendimiento_cash[
        "aplicado"
    ]:

        print(
            f"Última fecha aplicada: "
            f"{rendimiento_cash['ultima_fecha_aplicada']}"
        )

        print(
            f"Interés total: "
            f"${rendimiento_cash['interes_total']:,.8f}"
        )

        print(
            f"Cash anterior: "
            f"${rendimiento_cash['cash_anterior']:,.8f}"
        )

        print(
            f"Cash actualizado: "
            f"${rendimiento_cash['cash_final']:,.8f}"
        )


        if rendimiento_cash[
            "dias_aplicados"
        ] > 1:

            print("\nDetalle de días recuperados:")

            for detalle in rendimiento_cash[
                "detalle"
            ]:

                print(
                    f"  "
                    f"{detalle['fecha']} | "
                    f"Tasa usada: "
                    f"{detalle['tasa_irx']:.4f}% | "
                    f"Interés: "
                    f"${detalle['interes']:.8f}"
                )


    else:

        print(
            "Rendimiento ya actualizado."
        )

        print(
            f"Última fecha aplicada: "
            f"{rendimiento_cash['ultima_fecha_aplicada']}"
        )

        print(
            f"Cash actual: "
            f"${rendimiento_cash['cash_final']:,.8f}"
        )


    # ========================================================
    # PRIMERO REVISAR ÓRDENES PENDIENTES
    # ========================================================

    pendiente = obtener_orden_pendiente(
        estado
    )


    if pendiente is not None:

        procesar_orden_pendiente(
            estado
        )

        return


    # ========================================================
    # DATOS DIARIOS
    # ========================================================

    print(
        f"\nDescargando datos diarios de {TICKER}..."
    )


    datos = obtener_datos(
        TICKER
    )


    print(
        f"Última sesión diaria completa: "
        f"{datos.index[-1].date()}"
    )


    # ========================================================
    # PRECIO PARA VALORACIÓN
    # ========================================================

    valoracion = obtener_precio_valoracion(
        datos
    )


    precio_valoracion = (
        valoracion[
            "precio"
        ]
    )


    # ========================================================
    # CARTERA
    # ========================================================

    cartera = calcular_valor_portafolio(

        estado,

        TICKER,

        precio_valoracion
    )


    print("\n")
    print("=" * 60)
    print("CARTERA PAPER")
    print("=" * 60)


    print(
        f"Precio valoración: "
        f"${precio_valoracion:.2f}"
    )


    print(
        f"Fuente precio: "
        f"{valoracion['fuente']}"
    )


    print(
        f"Timestamp precio: "
        f"{valoracion['timestamp']}"
    )


    print(
        f"Cash: "
        f"${cartera['cash']:,.2f}"
    )


    print(
        f"Acciones {TICKER}: "
        f"{cartera['acciones']:.4f}"
    )


    print(
        f"Valor posición: "
        f"${cartera['valor_posicion']:,.2f}"
    )


    print(
        f"Patrimonio: "
        f"${cartera['patrimonio']:,.2f}"
    )


    print(
        f"Exposición actual: "
        f"{cartera['exposicion'] * 100:.2f}%"
    )


    # ========================================================
    # SEÑAL SEMANAL
    # ========================================================

    corte = obtener_corte_semanal_confirmado(
        datos
    )


    senal = obtener_ultima_senal(
        corte[
            "datos"
        ]
    )


    exposicion = (
        senal[
            "exposicion_objetivo"
        ]
    )


    print("\n")
    print("=" * 60)
    print("SEÑAL SEMANAL")
    print("=" * 60)


    print(
        f"Semana: "
        f"{corte['clave_semana']}"
    )


    print(
        f"Fecha señal: "
        f"{senal['fecha'].date()}"
    )


    print(
        f"Close: "
        f"${senal['precio']:.2f}"
    )


    print(
        f"SMA 50: "
        f"${senal['sma_50']:.2f}"
    )


    print(
        f"SMA 200: "
        f"${senal['sma_200']:.2f}"
    )


    print(
        f"Régimen: "
        f"{senal['regimen']}"
    )


    print(
        f"Exposición objetivo: "
        f"{exposicion * 100:.0f}%"
    )


    # ========================================================
    # GUARDAR HISTORIAL DE PATRIMONIO
    # ========================================================

    registrar_equity(

        ticker=TICKER,

        precio=
            precio_valoracion,

        fuente_precio=
            valoracion[
                "fuente"
            ],

        timestamp=
            valoracion[
                "timestamp"
            ],

        cartera=
            cartera,

        regimen=
            senal[
                "regimen"
            ],

        exposicion_objetivo=
            exposicion
    )


    print(
        "\nHistorial de patrimonio actualizado."
    )


    # ========================================================
    # CONTROL SEMANAL
    # ========================================================

    control = verificar_rebalanceo(

        estado,

        corte[
            "clave_semana"
        ]
    )


    print("\n")
    print("=" * 60)
    print("CONTROL SEMANAL")
    print("=" * 60)


    print(
        f"Última semana procesada: "
        f"{control['ultima_semana_rebalanceada']}"
    )


    if not control[
        "permitido"
    ]:

        print(
            "Estado: SEMANA YA PROCESADA"
        )


        print(
            "\nNo hay nada que hacer."
        )


        return


    print(
        "Estado: NUEVA SEMANA DISPONIBLE"
    )


    # ========================================================
    # CAMBIO DE EXPOSICIÓN
    # ========================================================

    cambio = requiere_cambio_exposicion(

        estado,

        exposicion
    )


    anterior = (
        cambio[
            "exposicion_anterior"
        ]
    )


    if anterior is None:

        print(
            "Exposición anterior: SIN HISTORIAL"
        )


    else:

        print(
            f"Exposición anterior: "
            f"{anterior * 100:.0f}%"
        )


    print(
        f"Nueva exposición: "
        f"{exposicion * 100:.0f}%"
    )


    # ========================================================
    # MISMA EXPOSICIÓN
    # ========================================================

    if not cambio[
        "requiere_cambio"
    ]:

        print("\n")

        print(
            "La exposición objetivo no cambió."
        )


        print(
            "No se genera ninguna orden."
        )


        marcar_semana_procesada(

            estado=estado,

            clave_semana=
                corte[
                    "clave_semana"
                ],

            exposicion_objetivo=
                exposicion,

            fecha=
                pd.Timestamp.now(
                    tz="America/New_York"
                )
        )


        print(
            "Semana marcada como procesada."
        )


        return


    # ========================================================
    # CREAR ORDEN PENDIENTE
    # ========================================================

    orden_pendiente = crear_orden_pendiente(

        estado=estado,

        ticker=TICKER,

        clave_semana=
            corte[
                "clave_semana"
            ],

        fecha_senal=
            senal[
                "fecha"
            ],

        exposicion_objetivo=
            exposicion
    )


    print("\n")
    print("=" * 60)
    print("ORDEN PENDIENTE CREADA")
    print("=" * 60)


    print(
        f"Ticker: "
        f"{orden_pendiente['ticker']}"
    )


    print(
        f"Semana: "
        f"{orden_pendiente['semana']}"
    )


    print(
        f"Exposición objetivo: "
        f"{orden_pendiente['exposicion_objetivo'] * 100:.0f}%"
    )


    print(
        "\nIntentando ejecutar la orden..."
    )


    procesar_orden_pendiente(
        estado
    )


# ============================================================
# EJECUCIÓN
# ============================================================

if __name__ == "__main__":

    main()