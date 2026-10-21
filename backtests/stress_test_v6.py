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

FECHA_INICIO = "2005-01-01"

TICKER_CASH = "^IRX"

CAPITAL_INICIAL = 10000

UMBRAL_REBALANCEO = 0.05


# ============================================================
# ESCENARIOS DE COSTOS
#
# costo = costo por cambio de posición
# slippage = castigo adicional por ejecución
# ============================================================

ESCENARIOS = {

    "Base": {
        "costo": 0.0005,
        "slippage": 0.0000
    },

    "Costo x2": {
        "costo": 0.0010,
        "slippage": 0.0000
    },

    "Costo x5": {
        "costo": 0.0025,
        "slippage": 0.0000
    },

    "Base + Slippage": {
        "costo": 0.0005,
        "slippage": 0.0005
    },

    "Stress severo": {
        "costo": 0.0025,
        "slippage": 0.0010
    }
}


# ============================================================
# PERIODOS DE CRISIS
# ============================================================

PERIODOS_STRESS = {

    "Crisis 2008": (
        "2008-01-01",
        "2009-03-31"
    ),

    "COVID 2020": (
        "2020-02-19",
        "2020-06-30"
    ),

    "Mercado 2022": (
        "2022-01-01",
        "2022-12-31"
    )
}


# ============================================================
# MÉTRICAS
# ============================================================

def max_drawdown(retornos):

    r = retornos.fillna(0)

    curva = (
        1 + r
    ).cumprod()

    maximo = curva.cummax()

    drawdown = (
        curva / maximo
        - 1
    )

    return float(
        drawdown.min()
    )


def sharpe(retornos):

    r = retornos.dropna()

    if len(r) < 2:
        return np.nan

    desviacion = r.std()

    if (
        desviacion == 0
        or np.isnan(desviacion)
    ):
        return np.nan

    return float(
        r.mean()
        / desviacion
        * np.sqrt(252)
    )


def cagr(retornos):

    r = retornos.dropna()

    if r.empty:
        return np.nan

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
        return np.nan

    return (
        crecimiento ** (1 / anios)
        - 1
    )


def rentabilidad_total(retornos):

    r = retornos.dropna()

    if r.empty:
        return np.nan

    return float(
        (1 + r).prod()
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

    posiciones = []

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
                !=
                semanas.iloc[i + 1]
            )

        if es_fin_semana:

            nuevo_objetivo = float(
                objetivo.iloc[i]
            )

            diferencia = abs(
                nuevo_objetivo
                -
                posicion_actual
            )

            if diferencia >= umbral:

                posicion_actual = (
                    nuevo_objetivo
                )

        posiciones.append(
            posicion_actual
        )

    posiciones = pd.Series(
        posiciones,
        index=datos.index
    )

    # Decisión al cierre
    # ejecución al día siguiente
    return (
        posiciones
        .shift(1)
        .fillna(0)
    )


# ============================================================
# DESCARGAR CASH
# ============================================================

print(
    "Descargando Treasury Bills (^IRX)..."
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


# Usamos la tasa conocida del día anterior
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

resultados_costos = []

resultados_crisis = []


# ============================================================
# CADA ACTIVO
# ============================================================

for ticker in ACTIVOS:

    print("\n")
    print("=" * 80)
    print(f"PROCESANDO {ticker}")
    print("=" * 80)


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
    # QUITAR VELA ACTUAL INCOMPLETA
    # ========================================================

    hoy_ny = pd.Timestamp.now(
        tz="America/New_York"
    ).date()


    if (
        datos.index[-1].date()
        ==
        hoy_ny
    ):

        datos = (
            datos.iloc[:-1]
            .copy()
        )


    # ========================================================
    # INDICADORES FIJOS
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


    # ========================================================
    # RETORNO OPEN -> OPEN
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
    # CASH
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
            "RETORNO_MERCADO"
        ]
    ).copy()


    # ========================================================
    # SOFT TREND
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


    objetivo = pd.Series(
        0.25,
        index=datos.index
    )


    objetivo.loc[
        tendencia_mixta
    ] = 0.50


    objetivo.loc[
        tendencia_fuerte
    ] = 1.00


    # ========================================================
    # POSICIÓN REAL
    # ========================================================

    datos["POSICION"] = (
        rebalancear_semanal(
            datos,
            objetivo,
            UMBRAL_REBALANCEO
        )
    )


    datos["CASH_WEIGHT"] = (
        1
        -
        datos["POSICION"]
    )


    datos["CAMBIO"] = (
        datos["POSICION"]
        .diff()
        .abs()
        .fillna(
            datos["POSICION"].abs()
        )
    )


    # ========================================================
    # RETORNO ANTES DE COSTOS
    # ========================================================

    datos["RETORNO_BRUTO"] = (
        datos["POSICION"]
        *
        datos["RETORNO_MERCADO"]
        +
        datos["CASH_WEIGHT"]
        *
        datos["RETORNO_CASH"]
    )


    # ========================================================
    # BUY & HOLD PARA CRISIS
    # ========================================================

    datos["RETORNO_BH"] = (
        datos["RETORNO_MERCADO"]
    )


    # ========================================================
    # ESCENARIOS DE COSTOS
    # ========================================================

    for nombre_escenario, parametros in ESCENARIOS.items():

        costo = parametros[
            "costo"
        ]

        slippage = parametros[
            "slippage"
        ]


        friccion_total = (
            costo
            +
            slippage
        )


        retorno_neto = (
            datos["RETORNO_BRUTO"]
            -
            datos["CAMBIO"]
            *
            friccion_total
        )


        capital_final = (
            CAPITAL_INICIAL
            *
            (
                1 + retorno_neto
            ).cumprod()
        ).iloc[-1]


        resultados_costos.append(
            {
                "Activo":
                    ticker,

                "Escenario":
                    nombre_escenario,

                "Capital_Final":
                    capital_final,

                "Rentabilidad_Total":
                    rentabilidad_total(
                        retorno_neto
                    ),

                "CAGR":
                    cagr(
                        retorno_neto
                    ),

                "MaxDD":
                    max_drawdown(
                        retorno_neto
                    ),

                "Sharpe":
                    sharpe(
                        retorno_neto
                    ),

                "Exposicion":
                    datos[
                        "POSICION"
                    ].mean(),

                "Cambios":
                    int(
                        (
                            datos["CAMBIO"]
                            > 0
                        ).sum()
                    ),

                "Turnover":
                    datos[
                        "CAMBIO"
                    ].sum()
            }
        )


    # ========================================================
    # CRISIS
    #
    # Aquí usamos el escenario Base
    # ========================================================

    costo_base = (
        ESCENARIOS[
            "Base"
        ][
            "costo"
        ]
        +
        ESCENARIOS[
            "Base"
        ][
            "slippage"
        ]
    )


    datos["RETORNO_BOT_BASE"] = (
        datos["RETORNO_BRUTO"]
        -
        datos["CAMBIO"]
        *
        costo_base
    )


    for (
        nombre_periodo,
        fechas
    ) in PERIODOS_STRESS.items():

        inicio = fechas[0]
        fin = fechas[1]


        periodo = datos.loc[
            inicio:fin
        ].copy()


        if periodo.empty:
            continue


        retorno_bot = (
            periodo[
                "RETORNO_BOT_BASE"
            ]
        )


        retorno_bh = (
            periodo[
                "RETORNO_BH"
            ]
        )


        resultados_crisis.append(
            {
                "Activo":
                    ticker,

                "Periodo":
                    nombre_periodo,

                "Bot_Retorno":
                    rentabilidad_total(
                        retorno_bot
                    ),

                "BH_Retorno":
                    rentabilidad_total(
                        retorno_bh
                    ),

                "Bot_MaxDD":
                    max_drawdown(
                        retorno_bot
                    ),

                "BH_MaxDD":
                    max_drawdown(
                        retorno_bh
                    ),

                "Bot_Sharpe":
                    sharpe(
                        retorno_bot
                    ),

                "BH_Sharpe":
                    sharpe(
                        retorno_bh
                    ),

                "Exposicion_Media":
                    periodo[
                        "POSICION"
                    ].mean()
            }
        )


# ============================================================
# TABLA DE COSTOS
# ============================================================

df_costos = pd.DataFrame(
    resultados_costos
)


df_crisis = pd.DataFrame(
    resultados_crisis
)


df_costos.to_csv(
    "stress_test_v6_costos.csv",
    index=False
)


df_crisis.to_csv(
    "stress_test_v6_crisis.csv",
    index=False
)


# ============================================================
# MOSTRAR COSTOS
# ============================================================

mostrar_costos = (
    df_costos.copy()
)


for columna in [
    "Rentabilidad_Total",
    "CAGR",
    "MaxDD",
    "Exposicion"
]:

    mostrar_costos[
        columna
    ] *= 100


print("\n")
print("=" * 110)
print("STRESS TEST DE COSTOS")
print("=" * 110)


print(
    mostrar_costos[
        [
            "Activo",
            "Escenario",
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
# PROMEDIO DE COSTOS ENTRE ACTIVOS
# ============================================================

promedio_costos = (
    df_costos
    .groupby(
        "Escenario"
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

        CAPITAL_PROMEDIO=(
            "Capital_Final",
            "mean"
        )
    )
    .reset_index()
)


mostrar_promedio = (
    promedio_costos.copy()
)


mostrar_promedio[
    "CAGR_PROMEDIO"
] *= 100


mostrar_promedio[
    "DD_PROMEDIO"
] *= 100


print("\n")
print("=" * 110)
print("PROMEDIO DE STRESS DE COSTOS")
print("=" * 110)


print(
    mostrar_promedio.to_string(
        index=False,
        formatters={

            "CAGR_PROMEDIO":
                "{:.2f}%".format,

            "DD_PROMEDIO":
                "{:.2f}%".format,

            "SHARPE_PROMEDIO":
                "{:.2f}".format,

            "CAPITAL_PROMEDIO":
                "${:,.2f}".format
        }
    )
)


# ============================================================
# MOSTRAR CRISIS
# ============================================================

mostrar_crisis = (
    df_crisis.copy()
)


for columna in [
    "Bot_Retorno",
    "BH_Retorno",
    "Bot_MaxDD",
    "BH_MaxDD",
    "Exposicion_Media"
]:

    mostrar_crisis[
        columna
    ] *= 100


print("\n")
print("=" * 120)
print("COMPORTAMIENTO EN PERIODOS DE CRISIS")
print("=" * 120)


print(
    mostrar_crisis.to_string(
        index=False,
        formatters={

            "Bot_Retorno":
                "{:.2f}%".format,

            "BH_Retorno":
                "{:.2f}%".format,

            "Bot_MaxDD":
                "{:.2f}%".format,

            "BH_MaxDD":
                "{:.2f}%".format,

            "Bot_Sharpe":
                "{:.2f}".format,

            "BH_Sharpe":
                "{:.2f}".format,

            "Exposicion_Media":
                "{:.2f}%".format
        }
    )
)