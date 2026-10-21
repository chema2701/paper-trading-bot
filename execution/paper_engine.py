import csv
import json
import math

from pathlib import Path

from data.market_data import (
    obtener_tasa_tbill,
    obtener_tasas_tbill_desde
)


# ============================================================
# CONFIGURACIÓN
# ============================================================

CAPITAL_INICIAL_DEFAULT = 10000.00

COSTO_TRANSACCION = 0.0005

TOLERANCIA_ACCIONES = 0.0001


# ============================================================
# RUTAS
# ============================================================

BASE_DIR = Path(
    __file__
).resolve().parent.parent

LOGS_DIR = (
    BASE_DIR
    / "logs"
)

ESTADO_PATH = (
    LOGS_DIR
    / "paper_portfolio.json"
)

TRADES_PATH = (
    LOGS_DIR
    / "paper_trades.csv"
)

CASH_INTEREST_PATH = (
    LOGS_DIR
    / "cash_interest.csv"
)


# ============================================================
# PREPARAR LOGS
# ============================================================

def preparar_logs():

    LOGS_DIR.mkdir(
        parents=True,
        exist_ok=True
    )


# ============================================================
# ESTADO INICIAL
# ============================================================

def crear_estado_inicial(
    capital_inicial=CAPITAL_INICIAL_DEFAULT
):

    return {

        "cash":
            float(capital_inicial),

        "posiciones":
            {},

        "ultima_actualizacion":
            None,

        "ultima_semana_rebalanceada":
            None,

        "ultima_exposicion_objetivo":
            None,

        "orden_pendiente":
            None,

        "ultima_fecha_rendimiento_cash":
            None
    }


# ============================================================
# GUARDAR ESTADO
# ============================================================

def guardar_estado(
    estado
):

    preparar_logs()

    with open(
        ESTADO_PATH,
        "w",
        encoding="utf-8"
    ) as archivo:

        json.dump(
            estado,
            archivo,
            indent=4,
            ensure_ascii=False
        )


# ============================================================
# CARGAR ESTADO
# ============================================================

def cargar_estado(
    capital_inicial=CAPITAL_INICIAL_DEFAULT
):

    preparar_logs()

    if not ESTADO_PATH.exists():

        estado = crear_estado_inicial(
            capital_inicial
        )

        guardar_estado(
            estado
        )

        return estado


    with open(
        ESTADO_PATH,
        "r",
        encoding="utf-8"
    ) as archivo:

        estado = json.load(
            archivo
        )


    estado_modificado = False


    valores_default = {

        "cash":
            float(capital_inicial),

        "posiciones":
            {},

        "ultima_actualizacion":
            None,

        "ultima_semana_rebalanceada":
            None,

        "ultima_exposicion_objetivo":
            None,

        "orden_pendiente":
            None,

        "ultima_fecha_rendimiento_cash":
            None
    }


    for clave, valor in valores_default.items():

        if clave not in estado:

            estado[
                clave
            ] = valor

            estado_modificado = True


    if estado_modificado:

        guardar_estado(
            estado
        )


    return estado


# ============================================================
# REGISTRAR INTERÉS DEL CASH
# ============================================================

def registrar_interes_cash(
    fecha,
    fecha_tasa_usada,
    tasa_irx,
    tasa_diaria,
    cash_anterior,
    interes,
    cash_final
):

    preparar_logs()

    fecha = str(
        fecha
    )

    fecha_tasa_usada = str(
        fecha_tasa_usada
    )

    columnas = [
        "fecha",
        "fecha_tasa_usada",
        "tasa_irx",
        "tasa_diaria",
        "cash_anterior",
        "interes",
        "cash_final"
    ]

    nueva_fila = {

        "fecha":
            fecha,

        "fecha_tasa_usada":
            fecha_tasa_usada,

        "tasa_irx":
            float(tasa_irx),

        "tasa_diaria":
            float(tasa_diaria),

        "cash_anterior":
            float(cash_anterior),

        "interes":
            float(interes),

        "cash_final":
            float(cash_final)
    }


    # ========================================================
    # CREAR ARCHIVO SI NO EXISTE
    # ========================================================

    if not CASH_INTEREST_PATH.exists():

        with open(
            CASH_INTEREST_PATH,
            "w",
            newline="",
            encoding="utf-8"
        ) as archivo:

            writer = csv.DictWriter(
                archivo,
                fieldnames=columnas
            )

            writer.writeheader()

            writer.writerow(
                nueva_fila
            )

        return True


    # ========================================================
    # PROTECCIÓN EXTRA CONTRA DUPLICADOS
    # ========================================================

    with open(
        CASH_INTEREST_PATH,
        "r",
        newline="",
        encoding="utf-8"
    ) as archivo:

        reader = csv.DictReader(
            archivo
        )

        for fila in reader:

            if str(
                fila.get(
                    "fecha",
                    ""
                )
            ) == fecha:

                return False


    # ========================================================
    # AGREGAR NUEVA ACREDITACIÓN
    # ========================================================

    with open(
        CASH_INTEREST_PATH,
        "a",
        newline="",
        encoding="utf-8"
    ) as archivo:

        writer = csv.DictWriter(
            archivo,
            fieldnames=columnas
        )

        writer.writerow(
            nueva_fila
        )


    return True


# ============================================================
# APLICAR RENDIMIENTO AL CASH
# ============================================================

def aplicar_rendimiento_cash(
    estado
):

    ultima_fecha = estado.get(
        "ultima_fecha_rendimiento_cash"
    )

    # ========================================================
    # PRIMERA EJECUCIÓN
    # ========================================================

    if ultima_fecha is None:

        datos_tbill = obtener_tasa_tbill()

        fecha_tasa = str(
            datos_tbill["fecha"]
        )

        tasa_irx = float(
            datos_tbill["tasa_irx"]
        )

        tasa_diaria = float(
            datos_tbill["tasa_diaria"]
        )

        cash_anterior = float(
            estado["cash"]
        )

        interes = (
            cash_anterior
            * tasa_diaria
        )

        cash_final = (
            cash_anterior
            + interes
        )


        # Primero registramos el interés.
        # El registro tiene protección contra duplicados.
        registrar_interes_cash(
            fecha=fecha_tasa,
            fecha_tasa_usada=fecha_tasa,
            tasa_irx=tasa_irx,
            tasa_diaria=tasa_diaria,
            cash_anterior=cash_anterior,
            interes=interes,
            cash_final=cash_final
        )


        estado["cash"] = round(
            cash_final,
            8
        )

        estado[
            "ultima_fecha_rendimiento_cash"
        ] = fecha_tasa

        guardar_estado(
            estado
        )


        return {
            "aplicado": True,
            "dias_aplicados": 1,
            "fecha_tasa": fecha_tasa,
            "ultima_fecha_aplicada": fecha_tasa,
            "tasa_diaria": tasa_diaria,
            "interes": interes,
            "interes_total": interes,
            "cash_anterior": cash_anterior,
            "cash_final": cash_final,
            "detalle": [
                {
                    "fecha": fecha_tasa,
                    "fecha_tasa_usada": fecha_tasa,
                    "tasa_irx": tasa_irx,
                    "tasa_diaria": tasa_diaria,
                    "cash_anterior": cash_anterior,
                    "interes": interes,
                    "cash_final": cash_final
                }
            ]
        }


    # ========================================================
    # BUSCAR DÍAS PENDIENTES
    # ========================================================

    tasas_pendientes = obtener_tasas_tbill_desde(
        ultima_fecha
    )


    # ========================================================
    # NO HAY NADA NUEVO
    # ========================================================

    if not tasas_pendientes:

        cash_actual = float(
            estado["cash"]
        )

        return {
            "aplicado": False,
            "dias_aplicados": 0,
            "fecha_tasa": str(
                ultima_fecha
            ),
            "ultima_fecha_aplicada": str(
                ultima_fecha
            ),
            "tasa_diaria": 0.0,
            "interes": 0.0,
            "interes_total": 0.0,
            "cash_anterior": cash_actual,
            "cash_final": cash_actual,
            "detalle": []
        }


    # ========================================================
    # ACUMULAR TODOS LOS DÍAS PENDIENTES
    # ========================================================

    cash_inicial = float(
        estado["cash"]
    )

    cash_actual = cash_inicial

    interes_total = 0.0

    detalle = []


    for dato in tasas_pendientes:

        tasa_irx = float(
            dato["tasa_irx"]
        )

        tasa_diaria = float(
            dato["tasa_diaria"]
        )

        cash_anterior_dia = cash_actual

        interes_dia = (
            cash_anterior_dia
            * tasa_diaria
        )

        cash_actual = (
            cash_anterior_dia
            + interes_dia
        )

        interes_total += interes_dia

        fecha_dia = str(
            dato["fecha"]
        )

        fecha_tasa_usada = str(
            dato[
                "fecha_tasa_usada"
            ]
        )


        # Guardamos cada día por separado.
        registrar_interes_cash(
            fecha=fecha_dia,
            fecha_tasa_usada=fecha_tasa_usada,
            tasa_irx=tasa_irx,
            tasa_diaria=tasa_diaria,
            cash_anterior=cash_anterior_dia,
            interes=interes_dia,
            cash_final=cash_actual
        )


        detalle.append(
            {
                "fecha":
                    fecha_dia,

                "fecha_tasa_usada":
                    fecha_tasa_usada,

                "tasa_irx":
                    tasa_irx,

                "tasa_diaria":
                    tasa_diaria,

                "cash_anterior":
                    cash_anterior_dia,

                "interes":
                    interes_dia,

                "cash_final":
                    cash_actual
            }
        )


    ultima_tasa = (
        tasas_pendientes[-1]
    )

    ultima_fecha_aplicada = str(
        ultima_tasa["fecha"]
    )


    # ========================================================
    # ACTUALIZAR ESTADO
    # ========================================================

    estado["cash"] = round(
        cash_actual,
        8
    )

    estado[
        "ultima_fecha_rendimiento_cash"
    ] = ultima_fecha_aplicada


    guardar_estado(
        estado
    )


    return {
        "aplicado": True,
        "dias_aplicados": len(
            tasas_pendientes
        ),
        "fecha_tasa": ultima_fecha_aplicada,
        "ultima_fecha_aplicada": ultima_fecha_aplicada,
        "tasa_diaria": float(
            ultima_tasa[
                "tasa_diaria"
            ]
        ),
        "interes": interes_total,
        "interes_total": interes_total,
        "cash_anterior": cash_inicial,
        "cash_final": cash_actual,
        "detalle": detalle
    }


# ============================================================
# ACCIONES ACTUALES
# ============================================================

def obtener_acciones(
    estado,
    ticker
):

    return float(
        estado[
            "posiciones"
        ].get(
            ticker,
            0.0
        )
    )


# ============================================================
# VALOR DEL PORTAFOLIO
# ============================================================

def calcular_valor_portafolio(
    estado,
    ticker,
    precio
):

    acciones = obtener_acciones(
        estado,
        ticker
    )

    valor_posicion = (
        acciones
        * precio
    )

    cash = float(
        estado["cash"]
    )

    patrimonio = (
        cash
        +
        valor_posicion
    )

    exposicion = (
        valor_posicion
        / patrimonio
        if patrimonio > 0
        else 0
    )

    return {

        "cash":
            cash,

        "acciones":
            acciones,

        "valor_posicion":
            valor_posicion,

        "patrimonio":
            patrimonio,

        "exposicion":
            exposicion
    }


# ============================================================
# CALCULAR ORDEN
# ============================================================

def calcular_orden(
    estado,
    ticker,
    acciones_objetivo
):

    acciones_actuales = obtener_acciones(
        estado,
        ticker
    )

    diferencia = (
        acciones_objetivo
        -
        acciones_actuales
    )


    if abs(
        diferencia
    ) < TOLERANCIA_ACCIONES:

        accion = "MANTENER"

        cantidad = 0.0


    elif diferencia > 0:

        accion = "COMPRAR"

        cantidad = diferencia


    else:

        accion = "VENDER"

        cantidad = abs(
            diferencia
        )


    return {

        "accion":
            accion,

        "cantidad":
            float(cantidad),

        "acciones_actuales":
            float(acciones_actuales),

        "acciones_objetivo":
            float(acciones_objetivo)
    }


# ============================================================
# REGISTRAR TRADE
# ============================================================

def registrar_trade(
    fecha,
    ticker,
    accion,
    cantidad,
    precio,
    costo,
    cash_final,
    acciones_finales
):

    preparar_logs()

    existe = (
        TRADES_PATH.exists()
    )

    with open(
        TRADES_PATH,
        "a",
        newline="",
        encoding="utf-8"
    ) as archivo:

        writer = csv.writer(
            archivo
        )

        if not existe:

            writer.writerow(
                [
                    "fecha",
                    "ticker",
                    "accion",
                    "cantidad",
                    "precio",
                    "costo",
                    "cash_final",
                    "acciones_finales"
                ]
            )


        writer.writerow(
            [
                fecha,
                ticker,
                accion,
                cantidad,
                precio,
                costo,
                cash_final,
                acciones_finales
            ]
        )


# ============================================================
# MARCAR SEMANA COMO PROCESADA
# ============================================================

def marcar_semana_procesada(
    estado,
    clave_semana,
    exposicion_objetivo,
    fecha
):

    estado[
        "ultima_semana_rebalanceada"
    ] = str(
        clave_semana
    )

    estado[
        "ultima_exposicion_objetivo"
    ] = float(
        exposicion_objetivo
    )

    estado[
        "ultima_actualizacion"
    ] = str(
        fecha
    )

    guardar_estado(
        estado
    )


# ============================================================
# EJECUTAR ORDEN PAPER
# ============================================================

def ejecutar_orden_paper(
    estado,
    ticker,
    precio,
    acciones_objetivo,
    fecha
):

    orden = calcular_orden(
        estado,
        ticker,
        acciones_objetivo
    )

    accion = orden[
        "accion"
    ]

    cantidad = orden[
        "cantidad"
    ]

    acciones_actuales = orden[
        "acciones_actuales"
    ]

    cash = float(
        estado["cash"]
    )

    costo = 0.0


    # ========================================================
    # MANTENER
    # ========================================================

    if accion == "MANTENER":

        return {

            **orden,

            "precio":
                precio,

            "costo":
                0.0,

            "cash_final":
                cash,

            "acciones_finales":
                acciones_actuales
        }


    # ========================================================
    # COMPRAR
    # ========================================================

    if accion == "COMPRAR":

        maximo_comprable = (
            cash
            /
            (
                precio
                *
                (
                    1
                    +
                    COSTO_TRANSACCION
                )
            )
        )


        cantidad = min(
            cantidad,
            maximo_comprable
        )


        # Redondeamos hacia ABAJO para nunca
        # gastar más cash del disponible.

        cantidad = (
            math.floor(
                cantidad
                * 10000
            )
            /
            10000
        )


        valor = (
            cantidad
            * precio
        )


        costo = (
            valor
            * COSTO_TRANSACCION
        )


        cash -= (
            valor
            +
            costo
        )


        acciones_finales = (
            acciones_actuales
            +
            cantidad
        )


    # ========================================================
    # VENDER
    # ========================================================

    else:

        cantidad = min(
            cantidad,
            acciones_actuales
        )


        cantidad = round(
            cantidad,
            4
        )


        valor = (
            cantidad
            * precio
        )


        costo = (
            valor
            * COSTO_TRANSACCION
        )


        cash += (
            valor
            -
            costo
        )


        acciones_finales = (
            acciones_actuales
            -
            cantidad
        )


    if abs(
        acciones_finales
    ) < 0.0001:

        acciones_finales = 0.0


    if abs(
        cash
    ) < 0.01:

        cash = 0.0


    estado[
        "cash"
    ] = round(
        cash,
        8
    )


    estado[
        "posiciones"
    ][
        ticker
    ] = round(
        acciones_finales,
        4
    )


    estado[
        "ultima_actualizacion"
    ] = str(
        fecha
    )


    guardar_estado(
        estado
    )


    registrar_trade(
        fecha=fecha,
        ticker=ticker,
        accion=accion,
        cantidad=cantidad,
        precio=precio,
        costo=costo,
        cash_final=cash,
        acciones_finales=acciones_finales
    )


    return {

        "accion":
            accion,

        "cantidad":
            cantidad,

        "precio":
            precio,

        "costo":
            costo,

        "cash_final":
            cash,

        "acciones_finales":
            acciones_finales,

        "acciones_objetivo":
            acciones_objetivo
    }
