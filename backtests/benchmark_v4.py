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

# No cambiamos posición si el ajuste es menor a 5%
UMBRAL_REBALANCEO = 0.05

MOSTRAR_GRAFICA = True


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

    return float(dd.min())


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

    anios = len(r) / 252

    if crecimiento <= 0 or anios <= 0:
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

    # Identificar la semana de cada fecha
    semanas = pd.Series(
        datos.index.to_period("W-FRI"),
        index=datos.index
    )

    for i in range(len(datos)):

        # Es el último registro del dataset
        if i == len(datos) - 1:

            es_fin_semana = True

        else:

            # Si la siguiente fila pertenece a otra semana,
            # entonces hoy es el último día bursátil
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

        posiciones_cierre.append(
            posicion_actual
        )

    posiciones_cierre = pd.Series(
        posiciones_cierre,
        index=datos.index
    )

    # Decisión al cierre -> ejecución al día siguiente
    posicion_ejecutada = (
        posiciones_cierre
        .shift(1)
        .fillna(0)
    )

    return posicion_ejecutada


# ============================================================
# EJECUTAR ESTRATEGIA
# ============================================================

def ejecutar(
    datos,
    nombre,
    posicion
):

    df = datos.copy()

    df["POSICION"] = posicion

    df["CAMBIO"] = (
        df["POSICION"]
        .diff()
        .abs()
        .fillna(
            df["POSICION"].abs()
        )
    )

    df["COSTO"] = (
        df["CAMBIO"]
        * COSTO_TRANSACCION
    )

    df["RETORNO"] = (
        df["RETORNO_MERCADO"]
        * df["POSICION"]
        - df["COSTO"]
    )

    df = df.dropna(
        subset=["RETORNO"]
    )

    df["CAPITAL"] = (
        CAPITAL_INICIAL
        *
        (
            1 + df["RETORNO"]
        ).cumprod()
    )

    resultado = {

        "Estrategia": nombre,

        "Capital_Final":
            df["CAPITAL"].iloc[-1],

        "Rentabilidad_Total":
            (
                df["CAPITAL"].iloc[-1]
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
            ),

        "Turnover":
            df["CAMBIO"].sum()
    }

    return resultado, df["CAPITAL"]


# ============================================================
# DATOS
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
# QUITAR VELA INCOMPLETA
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


datos["RETORNO_CLOSE"] = (
    datos["Close"]
    .pct_change()
)


datos["VOL_20"] = (
    datos["RETORNO_CLOSE"]
    .rolling(20)
    .std()
    * np.sqrt(252)
)


# ============================================================
# RETORNO OPEN -> OPEN
# ============================================================

datos["RETORNO_MERCADO"] = (
    datos["Open"]
    .shift(-1)
    /
    datos["Open"]
    - 1
)


datos = datos.dropna(
    subset=[
        "SMA_50",
        "SMA_200",
        "VOL_20",
        "RETORNO_MERCADO"
    ]
).copy()


# ============================================================
# VOLATILITY TARGET BASE
# ============================================================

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


# ============================================================
# ESTRATEGIA 1
# BUY & HOLD
# ============================================================

pos_bh = pd.Series(
    1.0,
    index=datos.index
)


# ============================================================
# ESTRATEGIA 2
# VOL TARGET DIARIO ORIGINAL
# ============================================================

pos_vol_diario = (
    vol_target.shift(1)
    .fillna(0)
)


# ============================================================
# ESTRATEGIA 3
# VOL TARGET SEMANAL
# ============================================================

pos_vol_semanal = (
    rebalancear_semanal(
        datos,
        vol_target,
        UMBRAL_REBALANCEO
    )
)


# ============================================================
# ESTRATEGIA 4
# TENDENCIA SUAVE
# ============================================================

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


multiplicador_regimen = pd.Series(
    0.25,
    index=datos.index
)


multiplicador_regimen.loc[
    tendencia_mixta
] = 0.50


multiplicador_regimen.loc[
    tendencia_fuerte
] = 1.00


objetivo_soft = (
    vol_target
    *
    multiplicador_regimen
)


pos_soft = (
    rebalancear_semanal(
        datos,
        objetivo_soft,
        UMBRAL_REBALANCEO
    )
)


# ============================================================
# ESTRATEGIA 5
# TENDENCIA SUAVE SIN VOL TARGET
# ============================================================

objetivo_soft_sin_vol = (
    multiplicador_regimen
)


pos_soft_sin_vol = (
    rebalancear_semanal(
        datos,
        objetivo_soft_sin_vol,
        UMBRAL_REBALANCEO
    )
)


# ============================================================
# EJECUTAR
# ============================================================

estrategias = [

    (
        "Buy & Hold",
        pos_bh
    ),

    (
        "Vol Target diario",
        pos_vol_diario
    ),

    (
        "Vol Target semanal",
        pos_vol_semanal
    ),

    (
        "Soft Trend + Vol",
        pos_soft
    ),

    (
        "Soft Trend",
        pos_soft_sin_vol
    )
]


resultados = []

curvas = {}


for nombre, posicion in estrategias:

    resultado, capital = ejecutar(
        datos,
        nombre,
        posicion
    )

    resultados.append(
        resultado
    )

    curvas[nombre] = capital


# ============================================================
# RESULTADOS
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
print("=" * 90)
print("BENCHMARK V4")
print("=" * 90)

print(
    f"Periodo: "
    f"{datos.index[0].date()} "
    f"a "
    f"{datos.index[-1].date()}"
)

print()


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
                "{:.2f}%".format,

            "Turnover":
                "{:.2f}".format
        }
    )
)


# ============================================================
# GUARDAR
# ============================================================

df_resultados.to_csv(
    "benchmark_v4_resultados.csv",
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
        f"{TICKER} - Benchmark V4"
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