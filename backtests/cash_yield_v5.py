import yfinance as yf
import pandas as pd
import numpy as np


# ============================================================
# CONFIGURACIÓN
# ============================================================

ACTIVOS = [
    "SPY",
    "QQQ",
    "IWM",
    "DIA"
]

TICKER_CASH = "^IRX"

FECHA_INICIO = "2005-01-01"

CAPITAL_INICIAL = 10000

COSTO_TRANSACCION = 0.0005

TARGET_VOL = 0.15

UMBRAL_REBALANCEO = 0.05


# ============================================================
# MÉTRICAS
# ============================================================

def max_drawdown(retornos):

    curva = (
        1 + retornos.fillna(0)
    ).cumprod()

    maximo = curva.cummax()

    dd = (
        curva / maximo
        - 1
    )

    return float(
        dd.min()
    )


def sharpe(retornos):

    r = retornos.dropna()

    if r.empty:
        return 0.0

    desviacion = r.std()

    if (
        desviacion == 0
        or np.isnan(desviacion)
    ):
        return 0.0

    return float(
        r.mean()
        / desviacion
        * np.sqrt(252)
    )


def cagr(retornos):

    r = retornos.dropna()

    if r.empty:
        return 0.0

    crecimiento = float(
        (1 + r).prod()
    )

    anios = (
        len(r)
        / 252
    )

    if (
        crecimiento <= 0
        or anios <= 0
    ):
        return 0.0

    return (
        crecimiento ** (1 / anios)
        - 1
    )


# ============================================================
# REBALANCEO SEMANAL
# ============================================================

def rebalancear_semanal(
    datos,
    objetivo,
    umbral=0.05
):

    posiciones_cierre = []

    posicion_actual = 0.0

    semanas = pd.Series(
        datos.index.to_period("W-FRI"),
        index=datos.index
    )

    for i in range(len(datos)):

        if i == len(datos) - 1:

            es_fin_semana = True

        else:

            es_fin_semana = (
                semanas.iloc[i]
                != semanas.iloc[i + 1]
            )

        if es_fin_semana:

            nuevo_objetivo = float(
                objetivo.iloc[i]
            )

            diferencia = abs(
                nuevo_objetivo
                - posicion_actual
            )

            if diferencia >= umbral:

                posicion_actual = nuevo_objetivo

        posiciones_cierre.append(
            posicion_actual
        )

    posiciones_cierre = pd.Series(
        posiciones_cierre,
        index=datos.index
    )

    return (
        posiciones_cierre
        .shift(1)
        .fillna(0)
    )


# ============================================================
# EJECUTAR ESTRATEGIA
# ============================================================

def ejecutar(
    datos,
    nombre,
    posicion,
    usar_cash
):

    df = datos.copy()

    df["POSICION"] = posicion

    # Parte no invertida en acciones
    df["CASH_WEIGHT"] = (
        1 - df["POSICION"]
    )

    # Cambios de posición
    df["CAMBIO"] = (
        df["POSICION"]
        .diff()
        .abs()
        .fillna(
            df["POSICION"].abs()
        )
    )

    # Costos de transacción
    df["COSTO"] = (
        df["CAMBIO"]
        * COSTO_TRANSACCION
    )

    # Rendimiento de la parte invertida
    retorno_acciones = (
        df["RETORNO_MERCADO"]
        * df["POSICION"]
    )

    # Rendimiento del efectivo
    if usar_cash:

        retorno_cash = (
            df["RETORNO_CASH"]
            * df["CASH_WEIGHT"]
        )

    else:

        retorno_cash = 0

    df["RETORNO"] = (
        retorno_acciones
        + retorno_cash
        - df["COSTO"]
    )

    df = df.dropna(
        subset=[
            "RETORNO"
        ]
    )

    df["CAPITAL"] = (
        CAPITAL_INICIAL
        *
        (
            1 + df["RETORNO"]
        ).cumprod()
    )

    return {
        "Estrategia":
            nombre,

        "Capital_Final":
            df["CAPITAL"].iloc[-1],

        "CAGR":
            cagr(
                df["RETORNO"]
            ),

        "MaxDD":
            max_drawdown(
                df["RETORNO"]
            ),

        "Sharpe":
            sharpe(
                df["RETORNO"]
            ),

        "Exposicion":
            df["POSICION"].mean(),

        "Cambios":
            int(
                (
                    df["CAMBIO"] > 0
                ).sum()
            ),

        "Turnover":
            df["CAMBIO"].sum()
    }


# ============================================================
# DESCARGAR TASA DE EFECTIVO
# ============================================================

print(
    "Descargando tasa de Treasury Bills..."
)

cash = yf.download(
    TICKER_CASH,
    start=FECHA_INICIO,
    interval="1d",
    auto_adjust=False,
    progress=False
)

if cash.empty:

    raise SystemExit(
        "ERROR: no se pudo descargar ^IRX."
    )


if isinstance(
    cash.columns,
    pd.MultiIndex
):

    cash.columns = (
        cash.columns
        .get_level_values(0)
    )


# ^IRX se expresa aproximadamente como porcentaje anual
# Usamos la tasa conocida del día anterior
# para evitar utilizar información futura.

cash["TASA_ANUAL"] = (
    cash["Close"]
    .shift(1)
    / 100
)

cash["RETORNO_CASH"] = (
    cash["TASA_ANUAL"]
    / 252
)


# ============================================================
# RESULTADOS
# ============================================================

todos_resultados = []


# ============================================================
# CADA ACTIVO
# ============================================================

for ticker in ACTIVOS:

    print("\n")
    print("=" * 75)
    print(f"ANALIZANDO {ticker}")
    print("=" * 75)

    datos = yf.download(
        ticker,
        start=FECHA_INICIO,
        interval="1d",
        auto_adjust=True,
        progress=False
    )

    if datos.empty:

        print(
            f"No se pudieron descargar datos de {ticker}"
        )

        continue


    if isinstance(
        datos.columns,
        pd.MultiIndex
    ):

        datos.columns = (
            datos.columns
            .get_level_values(0)
        )


    # ========================================================
    # INDICADORES
    # ========================================================

    datos["SMA_50"] = (
        datos["Close"]
        .rolling(50)
        .mean()
    )

    datos["SMA_200"] = (
        datos["Close"]
        .rolling(200)
        .mean()
    )


    datos["RETORNO_CLOSE"] = (
        datos["Close"]
        .pct_change()
    )


    datos["VOL_20"] = (
        datos["RETORNO_CLOSE"]
        .rolling(20)
        .std()
        *
        np.sqrt(252)
    )


    # ========================================================
    # RETORNO DEL MERCADO
    # ========================================================

    datos["RETORNO_MERCADO"] = (
        datos["Open"]
        .shift(-1)
        /
        datos["Open"]
        -
        1
    )


    # ========================================================
    # AGREGAR TASA DE EFECTIVO
    # ========================================================

    datos = datos.join(
        cash[
            [
                "RETORNO_CASH"
            ]
        ],
        how="left"
    )


    datos["RETORNO_CASH"] = (
        datos["RETORNO_CASH"]
        .ffill()
        .fillna(0)
    )


    datos = datos.dropna(
        subset=[
            "SMA_50",
            "SMA_200",
            "VOL_20",
            "RETORNO_MERCADO"
        ]
    ).copy()


    # ========================================================
    # VOL TARGET
    # ========================================================

    vol_target = (
        TARGET_VOL
        /
        datos["VOL_20"]
    )

    vol_target = (
        vol_target.clip(
            lower=0,
            upper=1
        )
    )


    # ========================================================
    # RÉGIMEN SOFT TREND
    # ========================================================

    tendencia_fuerte = (
        (
            datos["Close"]
            >
            datos["SMA_200"]
        )
        &
        (
            datos["SMA_50"]
            >
            datos["SMA_200"]
        )
    )


    tendencia_mixta = (
        (
            datos["Close"]
            >
            datos["SMA_200"]
        )
        |
        (
            datos["SMA_50"]
            >
            datos["SMA_200"]
        )
    )


    multiplicador = pd.Series(
        0.25,
        index=datos.index
    )


    multiplicador.loc[
        tendencia_mixta
    ] = 0.50


    multiplicador.loc[
        tendencia_fuerte
    ] = 1.00


    # ========================================================
    # POSICIONES
    # ========================================================

    pos_bh = pd.Series(
        1.0,
        index=datos.index
    )


    pos_soft = (
        rebalancear_semanal(
            datos,
            multiplicador,
            UMBRAL_REBALANCEO
        )
    )


    objetivo_soft_vol = (
        multiplicador
        * vol_target
    )


    pos_soft_vol = (
        rebalancear_semanal(
            datos,
            objetivo_soft_vol,
            UMBRAL_REBALANCEO
        )
    )


    # ========================================================
    # EJECUTAR
    # ========================================================

    estrategias = [

        (
            "Buy & Hold",
            pos_bh,
            False
        ),

        (
            "Soft Trend",
            pos_soft,
            False
        ),

        (
            "Soft Trend + Cash",
            pos_soft,
            True
        ),

        (
            "Soft Trend + Vol + Cash",
            pos_soft_vol,
            True
        )
    ]


    resultados_activo = []


    for (
        nombre,
        posicion,
        usar_cash
    ) in estrategias:

        resultado = ejecutar(
            datos,
            nombre,
            posicion,
            usar_cash
        )

        resultado[
            "Activo"
        ] = ticker

        todos_resultados.append(
            resultado
        )

        resultados_activo.append(
            resultado
        )


    # ========================================================
    # MOSTRAR
    # ========================================================

    tabla = pd.DataFrame(
        resultados_activo
    )

    tabla_mostrar = tabla.copy()


    for columna in [
        "CAGR",
        "MaxDD",
        "Exposicion"
    ]:

        tabla_mostrar[
            columna
        ] *= 100


    print(
        tabla_mostrar[
            [
                "Activo",
                "Estrategia",
                "Capital_Final",
                "CAGR",
                "MaxDD",
                "Sharpe",
                "Exposicion",
                "Cambios",
                "Turnover"
            ]
        ].to_string(
            index=False,
            formatters={

                "Capital_Final":
                    "${:,.2f}".format,

                "CAGR":
                    "{:.2f}%".format,

                "MaxDD":
                    "{:.2f}%".format,

                "Sharpe":
                    "{:.2f}".format,

                "Exposicion":
                    "{:.2f}%".format,

                "Turnover":
                    "{:.2f}".format
            }
        )
    )


# ============================================================
# TABLA FINAL
# ============================================================

df_final = pd.DataFrame(
    todos_resultados
)


df_final.to_csv(
    "cash_yield_v5_resultados.csv",
    index=False
)


# ============================================================
# PROMEDIOS
# ============================================================

promedios = (
    df_final
    .groupby(
        "Estrategia"
    )
    .agg(
        CAGR_PROMEDIO=(
            "CAGR",
            "mean"
        ),

        DD_PROMEDIO=(
            "MaxDD",
            "mean"
        ),

        SHARPE_PROMEDIO=(
            "Sharpe",
            "mean"
        ),

        EXPOSICION_PROMEDIO=(
            "Exposicion",
            "mean"
        ),

        CAMBIOS_PROMEDIO=(
            "Cambios",
            "mean"
        )
    )
    .reset_index()
)


mostrar = (
    promedios.copy()
)


for columna in [
    "CAGR_PROMEDIO",
    "DD_PROMEDIO",
    "EXPOSICION_PROMEDIO"
]:

    mostrar[columna] *= 100


print("\n")
print("=" * 100)
print("PROMEDIO ENTRE ACTIVOS - V5")
print("=" * 100)


print(
    mostrar.to_string(
        index=False,
        formatters={

            "CAGR_PROMEDIO":
                "{:.2f}%".format,

            "DD_PROMEDIO":
                "{:.2f}%".format,

            "SHARPE_PROMEDIO":
                "{:.2f}".format,

            "EXPOSICION_PROMEDIO":
                "{:.2f}%".format,

            "CAMBIOS_PROMEDIO":
                "{:.1f}".format
        }
    )
)