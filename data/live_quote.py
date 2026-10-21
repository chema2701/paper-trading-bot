import yfinance as yf
import pandas as pd
from datetime import time


# ============================================================
# HORARIO REGULAR NYSE
# ============================================================

HORA_APERTURA = time(9, 30)
HORA_CIERRE = time(16, 0)

MAX_MINUTOS_ANTIGUEDAD = 10


# ============================================================
# OBTENER COTIZACIÓN INTRADÍA
# ============================================================

def obtener_cotizacion_actual(
    ticker: str
) -> dict:

    ticker = (
        ticker
        .strip()
        .upper()
    )

    if not ticker:

        raise ValueError(
            "El ticker no puede estar vacío."
        )


    ahora_ny = pd.Timestamp.now(
        tz="America/New_York"
    )


    # ========================================================
    # HORARIO DE MERCADO
    # ========================================================

    if ahora_ny.weekday() >= 5:

        raise ValueError(
            "El mercado regular está cerrado por fin de semana."
        )


    if not (
        HORA_APERTURA
        <= ahora_ny.time()
        <
        HORA_CIERRE
    ):

        raise ValueError(
            "El mercado regular está cerrado en este momento."
        )


    # ========================================================
    # DESCARGAR INTRADÍA
    # ========================================================

    datos = yf.download(
        ticker,
        period="1d",
        interval="1m",
        auto_adjust=True,
        progress=False,
        prepost=False
    )


    if datos.empty:

        raise ValueError(
            f"No hay datos intradía disponibles para {ticker}."
        )


    if isinstance(
        datos.columns,
        pd.MultiIndex
    ):

        datos.columns = (
            datos.columns
            .get_level_values(0)
        )


    datos = datos.dropna(
        subset=[
            "Close"
        ]
    )


    if datos.empty:

        raise ValueError(
            f"No hay precios válidos para {ticker}."
        )


    # ========================================================
    # ÚLTIMA COTIZACIÓN
    # ========================================================

    timestamp = (
        datos.index[-1]
    )


    if timestamp.tz is None:

        timestamp_ny = (
            timestamp.tz_localize(
                "America/New_York"
            )
        )

    else:

        timestamp_ny = (
            timestamp.tz_convert(
                "America/New_York"
            )
        )


    if (
        timestamp_ny.date()
        !=
        ahora_ny.date()
    ):

        raise ValueError(
            f"La última cotización de {ticker} "
            f"no corresponde a hoy."
        )


    antiguedad = (
        ahora_ny
        -
        timestamp_ny
    )


    minutos_antiguedad = (
        antiguedad.total_seconds()
        / 60
    )


    if (
        minutos_antiguedad
        >
        MAX_MINUTOS_ANTIGUEDAD
    ):

        raise ValueError(
            f"La cotización de {ticker} está desactualizada. "
            f"Antigüedad: {minutos_antiguedad:.1f} minutos."
        )


    precio_actual = float(
        datos[
            "Close"
        ].iloc[-1]
    )


    apertura_sesion = float(
        datos[
            "Open"
        ].iloc[0]
    )


    return {

        "ticker":
            ticker,

        "timestamp":
            timestamp_ny,

        "precio_actual":
            precio_actual,

        "apertura_sesion":
            apertura_sesion,

        "mercado_abierto":
            True
    }