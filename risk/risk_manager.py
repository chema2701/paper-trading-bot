import math


# ============================================================
# CONFIGURACIÓN DE RIESGO
# ============================================================

EXPOSICION_MAXIMA = 1.00
EXPOSICION_MINIMA = 0.00

DECIMALES_FRACCIONALES = 4


# ============================================================
# VALIDACIONES
# ============================================================

def validar_parametros(
    capital: float,
    precio: float,
    exposicion_objetivo: float
):

    if capital <= 0:

        raise ValueError(
            "El capital debe ser mayor que 0."
        )

    if precio <= 0:

        raise ValueError(
            "El precio debe ser mayor que 0."
        )

    if exposicion_objetivo is None:

        raise ValueError(
            "La exposición objetivo no puede ser None."
        )

    if not (
        EXPOSICION_MINIMA
        <= exposicion_objetivo
        <= EXPOSICION_MAXIMA
    ):

        raise ValueError(
            "La exposición objetivo debe estar entre 0% y 100%."
        )


# ============================================================
# CALCULAR POSICIÓN OBJETIVO
# ============================================================

def calcular_posicion_objetivo(
    capital: float,
    precio: float,
    exposicion_objetivo: float,
    permitir_fracciones: bool = True
) -> dict:

    validar_parametros(
        capital,
        precio,
        exposicion_objetivo
    )

    # ========================================================
    # DINERO OBJETIVO
    # ========================================================

    capital_en_activo = (
        capital
        * exposicion_objetivo
    )

    cash_objetivo = (
        capital
        - capital_en_activo
    )

    # ========================================================
    # CANTIDAD DE ACCIONES
    # ========================================================

    acciones_teoricas = (
        capital_en_activo
        / precio
    )

    if permitir_fracciones:

        acciones_objetivo = round(
            acciones_teoricas,
            DECIMALES_FRACCIONALES
        )

    else:

        # Nunca nos pasamos del capital disponible
        acciones_objetivo = math.floor(
            acciones_teoricas
        )

    # ========================================================
    # VALOR REAL DE LA POSICIÓN
    # ========================================================

    valor_posicion = (
        acciones_objetivo
        * precio
    )

    cash_estimado = (
        capital
        - valor_posicion
    )

    exposicion_real = (
        valor_posicion
        / capital
    )

    return {

        "capital_total":
            float(capital),

        "precio":
            float(precio),

        "exposicion_objetivo":
            float(exposicion_objetivo),

        "capital_objetivo_activo":
            float(capital_en_activo),

        "cash_objetivo":
            float(cash_objetivo),

        "acciones_objetivo":
            float(acciones_objetivo),

        "valor_posicion":
            float(valor_posicion),

        "cash_estimado":
            float(cash_estimado),

        "exposicion_real":
            float(exposicion_real)
    }


# ============================================================
# CALCULAR AJUSTE DESDE POSICIÓN ACTUAL
# ============================================================

def calcular_ajuste(
    acciones_actuales: float,
    acciones_objetivo: float
) -> dict:

    diferencia = (
        acciones_objetivo
        - acciones_actuales
    )

    if abs(diferencia) < 0.0001:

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
            round(
                float(cantidad),
                DECIMALES_FRACCIONALES
            ),

        "acciones_actuales":
            float(acciones_actuales),

        "acciones_objetivo":
            float(acciones_objetivo)
    }