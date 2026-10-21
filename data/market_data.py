import yfinance as yf
import pandas as pd


# ============================================================
# CONFIGURACIÓN
# ============================================================

INTERVALO_DEFAULT = "1d"
PERIODO_DEFAULT = "2y"

TBILL_TICKER = "^IRX"
DIAS_TRADING_ANIO = 252


# ============================================================
# LIMPIAR COLUMNAS DE YFINANCE
# ============================================================

def limpiar_columnas(
    datos: pd.DataFrame
) -> pd.DataFrame:

    df = datos.copy()

    # yfinance a veces devuelve MultiIndex
    if isinstance(
        df.columns,
        pd.MultiIndex
    ):

        df.columns = (
            df.columns
            .get_level_values(0)
        )

    return df


# ============================================================
# QUITAR VELA ACTUAL INCOMPLETA
# ============================================================

def quitar_vela_incompleta(
    datos: pd.DataFrame
) -> pd.DataFrame:

    if datos.empty:
        return datos

    df = datos.copy()

    hoy_nueva_york = pd.Timestamp.now(
        tz="America/New_York"
    ).date()

    ultima_fecha = (
        df.index[-1].date()
    )

    # Si Yahoo Finance ya está devolviendo una vela
    # correspondiente al día actual, la quitamos.
    #
    # Así evitamos usar una vela diaria todavía incompleta.
    if ultima_fecha == hoy_nueva_york:

        df = (
            df.iloc[:-1]
            .copy()
        )

    return df


# ============================================================
# VALIDAR DATOS
# ============================================================

def validar_datos(
    datos: pd.DataFrame,
    ticker: str
):

    if datos.empty:

        raise ValueError(
            f"No se obtuvieron datos para {ticker}."
        )

    columnas_necesarias = [
        "Open",
        "High",
        "Low",
        "Close",
        "Volume"
    ]

    faltantes = [

        columna

        for columna in columnas_necesarias

        if columna not in datos.columns
    ]

    if faltantes:

        raise ValueError(
            f"Faltan columnas para {ticker}: {faltantes}"
        )

    if len(datos) < 200:

        raise ValueError(
            f"{ticker} tiene solamente {len(datos)} registros. "
            f"Se necesitan al menos 200 para calcular SMA200."
        )


# ============================================================
# OBTENER DATOS
# ============================================================

def obtener_datos(
    ticker: str,
    periodo: str = PERIODO_DEFAULT,
    intervalo: str = INTERVALO_DEFAULT
) -> pd.DataFrame:

    ticker = (
        ticker
        .strip()
        .upper()
    )

    if not ticker:

        raise ValueError(
            "El ticker no puede estar vacío."
        )

    datos = yf.download(
        ticker,
        period=periodo,
        interval=intervalo,
        auto_adjust=True,
        progress=False
    )

    datos = limpiar_columnas(
        datos
    )

    datos = (
        datos
        .sort_index()
        .copy()
    )

    # Por seguridad eliminamos índices duplicados
    datos = datos[
        ~datos.index.duplicated(
            keep="last"
        )
    ]

    # Eliminamos filas sin precio de cierre
    datos = datos.dropna(
        subset=[
            "Close"
        ]
    )

    datos = quitar_vela_incompleta(
        datos
    )

    validar_datos(
        datos,
        ticker
    )

    return datos


# ============================================================
# OBTENER ÚLTIMA TASA T-BILL
# ============================================================

def obtener_tasa_tbill():

    datos = yf.download(
        TBILL_TICKER,
        period="1mo",
        interval="1d",
        auto_adjust=True,
        progress=False
    )

    datos = limpiar_columnas(
        datos
    )

    datos = (
        datos
        .sort_index()
        .copy()
    )

    # Eliminar fechas duplicadas
    datos = datos[
        ~datos.index.duplicated(
            keep="last"
        )
    ]

    # Eliminar filas sin cierre
    datos = datos.dropna(
        subset=["Close"]
    )

    # No queremos usar la vela de hoy
    # si todavía está incompleta
    datos = quitar_vela_incompleta(
        datos
    )

    if datos.empty:

        raise ValueError(
            "No se pudo obtener la tasa de T-Bills."
        )

    # Última tasa COMPLETA disponible
    tasa_irx = float(
        datos["Close"].iloc[-1]
    )

    fecha_tasa = (
        datos.index[-1]
        .date()
    )

    # ^IRX viene expresado como porcentaje.
    # Ejemplo: 4.25 significa 4.25% anual.
    tasa_anual = (
        tasa_irx / 100
    )

    # Convertimos la tasa anual a tasa diaria
    tasa_diaria = (
        tasa_anual /
        DIAS_TRADING_ANIO
    )

    return {
        "ticker": TBILL_TICKER,
        "fecha": fecha_tasa,
        "tasa_irx": tasa_irx,
        "tasa_anual": tasa_anual,
        "tasa_diaria": tasa_diaria
    }


# ============================================================
# OBTENER TASAS T-BILL POSTERIORES A UNA FECHA
#
# Se utiliza el calendario de SPY.
# Para cada sesión se usa la última tasa ^IRX conocida
# ANTES de esa sesión, evitando look-ahead.
# ============================================================

def obtener_tasas_tbill_desde(
    fecha_desde
):

    fecha_desde = pd.Timestamp(
        fecha_desde
    ).date()

    # Descargamos días anteriores para tener
    # una tasa previa disponible.
    inicio_descarga = (
        pd.Timestamp(fecha_desde)
        - pd.Timedelta(days=14)
    )

    # ========================================================
    # DATOS DE ^IRX
    # ========================================================

    datos_irx = yf.download(
        TBILL_TICKER,
        start=str(
            inicio_descarga.date()
        ),
        interval="1d",
        auto_adjust=True,
        progress=False
    )

    datos_irx = limpiar_columnas(
        datos_irx
    )

    datos_irx = (
        datos_irx
        .sort_index()
        .copy()
    )

    datos_irx = datos_irx[
        ~datos_irx.index.duplicated(
            keep="last"
        )
    ]

    datos_irx = datos_irx.dropna(
        subset=["Close"]
    )

    datos_irx = quitar_vela_incompleta(
        datos_irx
    )


    # ========================================================
    # CALENDARIO DE SESIONES DE SPY
    # ========================================================

    datos_spy = yf.download(
        "SPY",
        start=str(
            inicio_descarga.date()
        ),
        interval="1d",
        auto_adjust=True,
        progress=False
    )

    datos_spy = limpiar_columnas(
        datos_spy
    )

    datos_spy = (
        datos_spy
        .sort_index()
        .copy()
    )

    datos_spy = datos_spy[
        ~datos_spy.index.duplicated(
            keep="last"
        )
    ]

    datos_spy = datos_spy.dropna(
        subset=["Close"]
    )

    datos_spy = quitar_vela_incompleta(
        datos_spy
    )


    if datos_irx.empty:

        raise ValueError(
            "No se obtuvieron datos de ^IRX."
        )


    if datos_spy.empty:

        raise ValueError(
            "No se obtuvieron sesiones de SPY."
        )


    # ========================================================
    # ALINEAR ^IRX CON LAS SESIONES DE SPY
    # ========================================================

    tasas_irx = pd.DataFrame(
        index=datos_irx.index
    )

    tasas_irx[
        "tasa_irx"
    ] = datos_irx[
        "Close"
    ]

    tasas_irx[
        "fecha_tasa_usada"
    ] = datos_irx.index


    # Ajustamos ^IRX al calendario de SPY.
    #
    # ffill:
    # Si ^IRX no tiene dato un día, usamos
    # la última tasa conocida.
    #
    # shift(1):
    # Para la sesión actual utilizamos la tasa
    # conocida en la sesión anterior.
    tasas_alineadas = (
        tasas_irx
        .reindex(
            datos_spy.index
        )
        .ffill()
        .shift(1)
    )


    tasas = []


    for fecha, fila in tasas_alineadas.iterrows():

        fecha_sesion = (
            fecha.date()
        )


        if fecha_sesion <= fecha_desde:
            continue


        if pd.isna(
            fila["tasa_irx"]
        ):
            continue


        tasa_irx = float(
            fila["tasa_irx"]
        )

        tasa_anual = (
            tasa_irx / 100
        )

        tasa_diaria = (
            tasa_anual /
            DIAS_TRADING_ANIO
        )


        fecha_tasa_usada = (
            pd.Timestamp(
                fila[
                    "fecha_tasa_usada"
                ]
            )
            .date()
        )


        tasas.append(
            {
                "ticker":
                    TBILL_TICKER,

                "fecha":
                    fecha_sesion,

                "fecha_tasa_usada":
                    fecha_tasa_usada,

                "tasa_irx":
                    tasa_irx,

                "tasa_anual":
                    tasa_anual,

                "tasa_diaria":
                    tasa_diaria
            }
        )


    return tasas