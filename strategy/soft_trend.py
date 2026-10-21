import numpy as np
import pandas as pd


# ============================================================
# PARÁMETROS CONGELADOS DE LA ESTRATEGIA
# ============================================================

SMA_RAPIDA = 50
SMA_LENTA = 200

EXPOSICION_NEGATIVA = 0.25
EXPOSICION_MIXTA = 0.50
EXPOSICION_FUERTE = 1.00


# ============================================================
# VALIDACIÓN
# ============================================================

def validar_datos(datos: pd.DataFrame):

    if not isinstance(datos, pd.DataFrame):

        raise TypeError(
            "Los datos deben ser un DataFrame de pandas."
        )

    if "Close" not in datos.columns:

        raise ValueError(
            "El DataFrame debe contener una columna llamada 'Close'."
        )

    if datos.empty:

        raise ValueError(
            "El DataFrame está vacío."
        )


# ============================================================
# INDICADORES
# ============================================================

def calcular_indicadores(
    datos: pd.DataFrame
) -> pd.DataFrame:

    validar_datos(datos)

    df = datos.copy()

    df["SMA_50"] = (
        df["Close"]
        .rolling(SMA_RAPIDA)
        .mean()
    )

    df["SMA_200"] = (
        df["Close"]
        .rolling(SMA_LENTA)
        .mean()
    )

    return df


# ============================================================
# GENERAR SEÑALES
# ============================================================

def generar_senales(
    datos: pd.DataFrame
) -> pd.DataFrame:

    df = calcular_indicadores(
        datos
    )

    # --------------------------------------------------------
    # Antes de tener 200 días no tenemos información suficiente
    # --------------------------------------------------------

    datos_suficientes = (
        df["SMA_50"].notna()
        &
        df["SMA_200"].notna()
    )

    # --------------------------------------------------------
    # CONDICIONES
    # --------------------------------------------------------

    precio_sobre_sma200 = (
        df["Close"]
        >
        df["SMA_200"]
    )

    sma50_sobre_sma200 = (
        df["SMA_50"]
        >
        df["SMA_200"]
    )

    # --------------------------------------------------------
    # RÉGIMEN FUERTE
    #
    # Precio > SMA200
    # Y
    # SMA50 > SMA200
    # --------------------------------------------------------

    tendencia_fuerte = (
        datos_suficientes
        &
        precio_sobre_sma200
        &
        sma50_sobre_sma200
    )

    # --------------------------------------------------------
    # RÉGIMEN MIXTO
    #
    # Solo una de las dos condiciones es positiva
    # --------------------------------------------------------

    tendencia_mixta = (
        datos_suficientes
        &
        (
            precio_sobre_sma200
            |
            sma50_sobre_sma200
        )
        &
        ~tendencia_fuerte
    )

    # --------------------------------------------------------
    # RÉGIMEN NEGATIVO
    #
    # Ninguna condición es positiva
    # --------------------------------------------------------

    tendencia_negativa = (
        datos_suficientes
        &
        ~precio_sobre_sma200
        &
        ~sma50_sobre_sma200
    )

    # ========================================================
    # ETIQUETA DEL RÉGIMEN
    # ========================================================

    df["REGIMEN"] = "SIN_DATOS"

    df.loc[
        tendencia_negativa,
        "REGIMEN"
    ] = "NEGATIVO"

    df.loc[
        tendencia_mixta,
        "REGIMEN"
    ] = "MIXTO"

    df.loc[
        tendencia_fuerte,
        "REGIMEN"
    ] = "FUERTE"

    # ========================================================
    # EXPOSICIÓN OBJETIVO
    # ========================================================

    df["EXPOSICION_OBJETIVO"] = np.nan

    df.loc[
        tendencia_negativa,
        "EXPOSICION_OBJETIVO"
    ] = EXPOSICION_NEGATIVA

    df.loc[
        tendencia_mixta,
        "EXPOSICION_OBJETIVO"
    ] = EXPOSICION_MIXTA

    df.loc[
        tendencia_fuerte,
        "EXPOSICION_OBJETIVO"
    ] = EXPOSICION_FUERTE

    return df


# ============================================================
# OBTENER ÚLTIMA SEÑAL
# ============================================================

def obtener_ultima_senal(
    datos: pd.DataFrame
) -> dict:

    df = generar_senales(
        datos
    )

    ultima = (
        df.iloc[-1]
    )

    exposicion = (
        ultima[
            "EXPOSICION_OBJETIVO"
        ]
    )

    if pd.isna(exposicion):

        exposicion = None

    else:

        exposicion = float(
            exposicion
        )

    return {

        "fecha":
            df.index[-1],

        "precio":
            float(
                ultima["Close"]
            ),

        "sma_50":
            None
            if pd.isna(
                ultima["SMA_50"]
            )
            else float(
                ultima["SMA_50"]
            ),

        "sma_200":
            None
            if pd.isna(
                ultima["SMA_200"]
            )
            else float(
                ultima["SMA_200"]
            ),

        "regimen":
            ultima["REGIMEN"],

        "exposicion_objetivo":
            exposicion
    }