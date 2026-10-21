import yfinance as yf
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt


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

CAPITAL_INICIAL = 10000

COSTO_TRANSACCION = 0.0005

TARGET_VOL = 0.15

UMBRAL_REBALANCEO = 0.05

MOSTRAR_GRAFICAS = False


# ============================================================
# MÉTRICAS
# ============================================================

def max_drawdown(retornos):

    curva = (
        1 + retornos.fillna(0)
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
        len(r) / 252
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
                !=
                semanas.iloc[i + 1]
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

    # Señal del cierre -> ejecución siguiente apertura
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

    resultado = {

        "Estrategia":
            nombre,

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
# RESULTADOS GENERALES
# ============================================================

todos_resultados = []


# ============================================================
# PROBAR CADA ACTIVO
# ============================================================

for ticker in ACTIVOS:

    print("\n")
    print("=" * 80)
    print(f"ANALIZANDO {ticker}")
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
            f"ERROR: no se pudieron descargar datos de {ticker}"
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
    # QUITAR VELA INCOMPLETA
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


    datos = datos.dropna(
        subset=[
            "SMA_50",
            "SMA_200",
            "VOL_20",
            "RETORNO_MERCADO"
        ]
    ).copy()


    # ========================================================
    # BUY & HOLD
    # ========================================================

    pos_bh = pd.Series(
        1.0,
        index=datos.index
    )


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


    # ========================================================
    # SOFT TREND PURO
    # ========================================================

    pos_soft = rebalancear_semanal(
        datos,
        multiplicador_regimen,
        UMBRAL_REBALANCEO
    )


    # ========================================================
    # SOFT TREND + VOL
    # ========================================================

    objetivo_soft_vol = (
        multiplicador_regimen
        *
        vol_target
    )


    pos_soft_vol = rebalancear_semanal(
        datos,
        objetivo_soft_vol,
        UMBRAL_REBALANCEO
    )


    # ========================================================
    # EJECUTAR
    # ========================================================

    estrategias = [

        (
            "Buy & Hold",
            pos_bh
        ),

        (
            "Soft Trend",
            pos_soft
        ),

        (
            "Soft Trend + Vol",
            pos_soft_vol
        )
    ]


    curvas = {}


    resultados_activo = []


    for nombre, posicion in estrategias:

        resultado, capital = ejecutar(
            datos,
            nombre,
            posicion
        )

        resultado["Activo"] = ticker

        todos_resultados.append(
            resultado
        )

        resultados_activo.append(
            resultado
        )

        curvas[nombre] = capital


    # ========================================================
    # TABLA DEL ACTIVO
    # ========================================================

    tabla = pd.DataFrame(
        resultados_activo
    )


    tabla_mostrar = tabla.copy()


    for columna in [
        "Rentabilidad_Total",
        "CAGR",
        "MaxDD",
        "Exposicion"
    ]:

        tabla_mostrar[columna] *= 100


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


    # ========================================================
    # GRÁFICA
    # ========================================================

    if MOSTRAR_GRAFICAS:

        plt.figure(
            figsize=(12, 6)
        )

        for nombre, capital in curvas.items():

            plt.plot(
                capital.index,
                capital,
                label=nombre
            )

        plt.title(
            f"{ticker} - Robustez multiactivo"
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


# ============================================================
# TABLA FINAL
# ============================================================

df_final = pd.DataFrame(
    todos_resultados
)


df_final.to_csv(
    "robustez_multiactivo_resultados.csv",
    index=False
)


tabla_final = df_final.copy()


for columna in [
    "Rentabilidad_Total",
    "CAGR",
    "MaxDD",
    "Exposicion"
]:

    tabla_final[columna] *= 100


print("\n")
print("=" * 100)
print("RESUMEN MULTIACTIVO")
print("=" * 100)


print(
    tabla_final[
        [
            "Activo",
            "Estrategia",
            "CAGR",
            "MaxDD",
            "Sharpe",
            "Exposicion",
            "Cambios"
        ]
    ].to_string(
        index=False,
        formatters={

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
# PROMEDIOS POR ESTRATEGIA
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
        )
    )
    .reset_index()
)


promedios_mostrar = (
    promedios.copy()
)


for columna in [
    "CAGR_PROMEDIO",
    "DD_PROMEDIO",
    "EXPOSICION_PROMEDIO"
]:

    promedios_mostrar[columna] *= 100


print("\n")
print("=" * 100)
print("PROMEDIO ENTRE ACTIVOS")
print("=" * 100)


print(
    promedios_mostrar.to_string(
        index=False,
        formatters={

            "CAGR_PROMEDIO":
                "{:.2f}%".format,

            "DD_PROMEDIO":
                "{:.2f}%".format,

            "SHARPE_PROMEDIO":
                "{:.2f}".format,

            "EXPOSICION_PROMEDIO":
                "{:.2f}%".format
        }
    )
)