import yfinance as yf
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt


# ============================================================
# CONFIGURACIÓN
# ============================================================

TICKER = "SPY"

FECHA_INICIO = "2005-01-01"

CAPITAL_INICIAL = 10000

COSTO_TRANSACCION = 0.0005

TARGET_VOL = 0.15

MOSTRAR_GRAFICA = True


# ============================================================
# FUNCIONES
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

    if desviacion == 0 or np.isnan(desviacion):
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
        len(r) / 252
    )

    if crecimiento <= 0 or anios <= 0:
        return 0.0

    return (
        crecimiento ** (1 / anios)
        - 1
    )


def ejecutar_estrategia(
    datos,
    nombre,
    posicion_deseada
):

    df = datos.copy()

    # Señal del cierre de hoy
    # se ejecuta mañana
    df["POSICION"] = (
        posicion_deseada
        .shift(1)
        .fillna(0)
    )

    # Cambio de posición
    df["CAMBIO"] = (
        df["POSICION"]
        .diff()
        .abs()
        .fillna(
            df["POSICION"].abs()
        )
    )

    # Costos
    df["COSTO"] = (
        df["CAMBIO"]
        * COSTO_TRANSACCION
    )

    # Retorno de estrategia
    df["RETORNO"] = (
        df["RETORNO_MERCADO"]
        * df["POSICION"]
        -
        df["COSTO"]
    )

    df = df.dropna(
        subset=[
            "RETORNO"
        ]
    )

    capital = (
        CAPITAL_INICIAL
        *
        (
            1 + df["RETORNO"]
        ).cumprod()
    )

    resultado = {
        "Estrategia": nombre,

        "Capital_Final":
            capital.iloc[-1],

        "Rentabilidad_Total":
            (
                capital.iloc[-1]
                / CAPITAL_INICIAL
                - 1
            ),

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
            )
    }

    return resultado, capital


# ============================================================
# DESCARGAR DATOS
# ============================================================

print(
    f"Descargando datos históricos de {TICKER}..."
)

datos = yf.download(
    TICKER,
    start=FECHA_INICIO,
    interval="1d",
    auto_adjust=True,
    progress=False
)

if datos.empty:

    raise SystemExit(
        "ERROR: no se pudieron descargar datos."
    )


if isinstance(
    datos.columns,
    pd.MultiIndex
):

    datos.columns = (
        datos.columns
        .get_level_values(0)
    )


# ============================================================
# QUITAR VELA DE HOY SI ESTÁ INCOMPLETA
# ============================================================

hoy_ny = pd.Timestamp.now(
    tz="America/New_York"
).date()

if datos.index[-1].date() == hoy_ny:

    datos = (
        datos.iloc[:-1]
        .copy()
    )


# ============================================================
# INDICADORES
# ============================================================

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


# ============================================================
# VOLATILIDAD
# ============================================================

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


# ============================================================
# RETORNO OPEN -> OPEN
# ============================================================

datos["RETORNO_MERCADO"] = (
    datos["Open"]
    .shift(-1)
    /
    datos["Open"]
    -
    1
)


# ============================================================
# QUITAR PERIODO INICIAL
# ============================================================

datos = datos.dropna(
    subset=[
        "SMA_50",
        "SMA_200",
        "VOL_20",
        "RETORNO_MERCADO"
    ]
).copy()


# ============================================================
# ESTRATEGIA 1
# BUY & HOLD
# ============================================================

pos_buy_hold = pd.Series(
    1.0,
    index=datos.index
)


# ============================================================
# ESTRATEGIA 2
# PRECIO > SMA 200
# ============================================================

pos_sma200 = pd.Series(
    np.where(
        datos["Close"]
        >
        datos["SMA_200"],
        1.0,
        0.0
    ),
    index=datos.index
)


# ============================================================
# ESTRATEGIA 3
# SMA 50 > SMA 200
# ============================================================

pos_cruce = pd.Series(
    np.where(
        datos["SMA_50"]
        >
        datos["SMA_200"],
        1.0,
        0.0
    ),
    index=datos.index
)


# ============================================================
# ESTRATEGIA 4
# VOLATILITY TARGETING
# ============================================================

pos_vol = (
    TARGET_VOL
    /
    datos["VOL_20"]
)

pos_vol = (
    pos_vol.clip(
        lower=0,
        upper=1
    )
)


# ============================================================
# ESTRATEGIA 5
# TENDENCIA + VOL TARGETING
# ============================================================

regimen_alcista = (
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

pos_trend_vol = pd.Series(
    np.where(
        regimen_alcista,
        pos_vol,
        0.0
    ),
    index=datos.index
)


# ============================================================
# EJECUTAR TODAS
# ============================================================

estrategias = [
    (
        "Buy & Hold",
        pos_buy_hold
    ),

    (
        "Precio > SMA200",
        pos_sma200
    ),

    (
        "SMA50 > SMA200",
        pos_cruce
    ),

    (
        "Vol Target 15%",
        pos_vol
    ),

    (
        "Trend + Vol 15%",
        pos_trend_vol
    )
]


resultados = []

curvas = {}


for nombre, posicion in estrategias:

    resultado, capital = ejecutar_estrategia(
        datos,
        nombre,
        posicion
    )

    resultados.append(
        resultado
    )

    curvas[nombre] = capital


# ============================================================
# TABLA
# ============================================================

df_resultados = pd.DataFrame(
    resultados
)


tabla = df_resultados.copy()


for columna in [
    "Rentabilidad_Total",
    "CAGR",
    "MaxDD",
    "Exposicion"
]:

    tabla[columna] *= 100


print("\n")
print("=" * 80)
print("BENCHMARK V3")
print("=" * 80)


print(
    f"Periodo: "
    f"{datos.index[0].date()} "
    f"a "
    f"{datos.index[-1].date()}"
)


print("\n")


print(
    tabla.to_string(
        index=False,
        formatters={

            "Capital_Final":
                "${:,.2f}".format,

            "Rentabilidad_Total":
                "{:.2f}%".format,

            "CAGR":
                "{:.2f}%".format,

            "MaxDD":
                "{:.2f}%".format,

            "Sharpe":
                "{:.2f}".format,

            "Exposicion":
                "{:.2f}%".format
        }
    )
)


# ============================================================
# GUARDAR
# ============================================================

df_resultados.to_csv(
    "benchmark_v3_resultados.csv",
    index=False
)


# ============================================================
# GRÁFICA
# ============================================================

if MOSTRAR_GRAFICA:

    plt.figure(
        figsize=(13, 7)
    )

    for nombre, capital in curvas.items():

        plt.plot(
            capital.index,
            capital,
            label=nombre
        )

    plt.title(
        f"{TICKER} - Comparación de estrategias"
    )

    plt.xlabel(
        "Fecha"
    )

    plt.ylabel(
        "Capital ($)"
    )

    plt.legend()

    plt.grid()

    plt.show()