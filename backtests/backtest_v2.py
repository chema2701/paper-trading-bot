import yfinance as yf
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt

# ==========================================
# CONFIGURACIÓN
# ==========================================

TICKER = "SPY"
CAPITAL_INICIAL = 10000
COSTO_TRANSACCION = 0.0005

ANIOS_DATOS = "10y"
ANIOS_TEST = 3

MOSTRAR_GRAFICA = True

# ==========================================
# FUNCIONES
# ==========================================

def max_drawdown(retornos):

    curva = (1 + retornos).cumprod()

    maximo = curva.cummax()

    drawdown = curva / maximo - 1

    return drawdown.min()


def sharpe_anual(retornos):

    retornos = retornos.dropna()

    if retornos.empty or retornos.std() == 0:
        return 0.0

    return (
        retornos.mean()
        / retornos.std()
        * np.sqrt(252)
    )


def cagr(retornos):

    retornos = retornos.dropna()

    if retornos.empty:
        return 0.0

    capital = (1 + retornos).prod()

    anios = len(retornos) / 252

    if anios <= 0:
        return 0.0

    return (
        capital ** (1 / anios)
        - 1
    )


def resumen_periodo(df, nombre):

    r_bot = df["RETORNO_NETO"].dropna()

    r_bh = df["RETORNO_MERCADO"].dropna()

    capital_bot = (
        CAPITAL_INICIAL
        * (1 + r_bot).cumprod()
    )

    capital_bh = (
        CAPITAL_INICIAL
        * (1 + r_bh).cumprod()
    )

    rent_bot = (
        capital_bot.iloc[-1]
        / CAPITAL_INICIAL
        - 1
    ) * 100

    rent_bh = (
        capital_bh.iloc[-1]
        / CAPITAL_INICIAL
        - 1
    ) * 100

    dd_bot = (
        max_drawdown(r_bot)
        * 100
    )

    dd_bh = (
        max_drawdown(r_bh)
        * 100
    )

    sharpe_bot = sharpe_anual(r_bot)

    sharpe_bh = sharpe_anual(r_bh)

    cagr_bot = (
        cagr(r_bot)
        * 100
    )

    cagr_bh = (
        cagr(r_bh)
        * 100
    )

    exposicion = (
        df.loc[
            r_bot.index,
            "POSICION"
        ].mean()
        * 100
    )

    entradas = (
        (df["CAMBIO_POSICION"] > 0)
        &
        (df["POSICION"] == 1)
    ).sum()

    salidas = (
        (df["CAMBIO_POSICION"] > 0)
        &
        (df["POSICION"] == 0)
    ).sum()

    retorno_dentro = (
        (
            1
            +
            df["RETORNO_MERCADO"]
            * df["POSICION"]
        ).prod()
        - 1
    ) * 100

    retorno_fuera = (
        (
            1
            +
            df["RETORNO_MERCADO"]
            * (1 - df["POSICION"])
        ).prod()
        - 1
    ) * 100

    print("\n==========================================")
    print(nombre)
    print("==========================================")

    print(
        f"PERIODO: "
        f"{df.index[0].date()} "
        f"a "
        f"{df.index[-1].date()}"
    )

    print("\n--- RENTABILIDAD --------------------------")

    print(
        f"CAPITAL FINAL BOT: "
        f"${capital_bot.iloc[-1]:,.2f}"
    )

    print(
        f"RENTABILIDAD BOT: "
        f"{rent_bot:.2f}%"
    )

    print(
        f"CAGR BOT: "
        f"{cagr_bot:.2f}%"
    )

    print(
        f"\nCAPITAL FINAL BUY & HOLD: "
        f"${capital_bh.iloc[-1]:,.2f}"
    )

    print(
        f"RENTABILIDAD BUY & HOLD: "
        f"{rent_bh:.2f}%"
    )

    print(
        f"CAGR BUY & HOLD: "
        f"{cagr_bh:.2f}%"
    )

    print("\n--- RIESGO --------------------------------")

    print(
        f"MAX DRAWDOWN BOT: "
        f"{dd_bot:.2f}%"
    )

    print(
        f"MAX DRAWDOWN BUY & HOLD: "
        f"{dd_bh:.2f}%"
    )

    print(
        f"SHARPE BOT: "
        f"{sharpe_bot:.2f}"
    )

    print(
        f"SHARPE BUY & HOLD: "
        f"{sharpe_bh:.2f}"
    )

    print("\n--- COMPORTAMIENTO ------------------------")

    print(
        f"TIEMPO INVERTIDO: "
        f"{exposicion:.2f}%"
    )

    print(
        f"ENTRADAS: "
        f"{entradas}"
    )

    print(
        f"SALIDAS: "
        f"{salidas}"
    )

    print(
        f"RETORNO DEL MERCADO MIENTRAS DENTRO: "
        f"{retorno_dentro:.2f}%"
    )

    print(
        f"RETORNO DEL MERCADO MIENTRAS FUERA: "
        f"{retorno_fuera:.2f}%"
    )

    return {
        "nombre": nombre,
        "capital_bot": capital_bot.iloc[-1],
        "capital_bh": capital_bh.iloc[-1],
        "rent_bot": rent_bot,
        "rent_bh": rent_bh,
        "cagr_bot": cagr_bot,
        "cagr_bh": cagr_bh,
        "dd_bot": dd_bot,
        "dd_bh": dd_bh,
        "sharpe_bot": sharpe_bot,
        "sharpe_bh": sharpe_bh,
        "exposicion": exposicion,
        "entradas": entradas,
        "salidas": salidas,
        "retorno_dentro": retorno_dentro,
        "retorno_fuera": retorno_fuera
    }


# ==========================================
# DESCARGAR DATOS
# ==========================================

print(
    f"Descargando "
    f"{ANIOS_DATOS} "
    f"de datos de {TICKER}..."
)

datos = yf.download(
    TICKER,
    period=ANIOS_DATOS,
    interval="1d",
    auto_adjust=True,
    progress=False
)

if datos.empty:

    print(
        "ERROR: No se pudieron descargar datos."
    )

    raise SystemExit


if isinstance(
    datos.columns,
    pd.MultiIndex
):

    datos.columns = (
        datos.columns
        .get_level_values(0)
    )


# ==========================================
# QUITAR VELA INCOMPLETA DE HOY
# ==========================================

hoy_ny = pd.Timestamp.now(
    tz="America/New_York"
).date()

if datos.index[-1].date() == hoy_ny:

    datos = datos.iloc[:-1].copy()


# ==========================================
# INDICADORES
# ==========================================

datos["SMA_20"] = (
    datos["Close"]
    .rolling(20)
    .mean()
)

datos["SMA_50"] = (
    datos["Close"]
    .rolling(50)
    .mean()
)

datos["VOL_20"] = (
    datos["Volume"]
    .rolling(20)
    .mean()
)


# ==========================================
# RSI
# ==========================================

delta = (
    datos["Close"]
    .diff()
)

ganancias = (
    delta.clip(
        lower=0
    )
)

perdidas = (
    -delta.clip(
        upper=0
    )
)

media_ganancias = (
    ganancias
    .rolling(14)
    .mean()
)

media_perdidas = (
    perdidas
    .rolling(14)
    .mean()
)

rs = (
    media_ganancias
    /
    media_perdidas
)

datos["RSI_14"] = (
    100
    -
    (
        100
        /
        (1 + rs)
    )
)

datos = datos.dropna(
    subset=[
        "SMA_20",
        "SMA_50",
        "VOL_20",
        "RSI_14"
    ]
).copy()


# ==========================================
# PUNTUACIÓN
# ==========================================

datos["PUNTUACION"] = 0


# Tendencia
datos.loc[
    datos["SMA_20"]
    >
    datos["SMA_50"],
    "PUNTUACION"
] += 1

datos.loc[
    datos["SMA_20"]
    <
    datos["SMA_50"],
    "PUNTUACION"
] -= 1


# RSI
datos.loc[
    datos["RSI_14"]
    <
    40,
    "PUNTUACION"
] += 1

datos.loc[
    datos["RSI_14"]
    >
    60,
    "PUNTUACION"
] -= 1


# ==========================================
# VOLUMEN DIRECCIONAL
# ==========================================

volumen_alto = (
    datos["Volume"]
    >
    datos["VOL_20"]
)

# Día alcista con volumen alto
datos.loc[
    volumen_alto
    &
    (
        datos["Close"]
        >
        datos["Open"]
    ),
    "PUNTUACION"
] += 1

# Día bajista con volumen alto
datos.loc[
    volumen_alto
    &
    (
        datos["Close"]
        <
        datos["Open"]
    ),
    "PUNTUACION"
] -= 1


# ==========================================
# SEÑALES
# ==========================================

datos["SENAL"] = "HOLD"

datos.loc[
    datos["PUNTUACION"]
    >=
    2,
    "SENAL"
] = "BUY"

datos.loc[
    datos["PUNTUACION"]
    <=
    -2,
    "SENAL"
] = "SELL"


# ==========================================
# POSICIÓN DESEADA
# ==========================================

posicion = 0

posiciones = []

for senal in datos["SENAL"]:

    if senal == "BUY":
        posicion = 1

    elif senal == "SELL":
        posicion = 0

    posiciones.append(
        posicion
    )


datos["POSICION_DESEADA"] = (
    posiciones
)


# ==========================================
# EJECUCIÓN AL DÍA SIGUIENTE
# ==========================================

datos["POSICION"] = (
    datos["POSICION_DESEADA"]
    .shift(1)
    .fillna(0)
)


# ==========================================
# RETORNOS APERTURA A APERTURA
# ==========================================

datos["RETORNO_MERCADO"] = (
    datos["Open"]
    .shift(-1)
    /
    datos["Open"]
    -
    1
)


# ==========================================
# CAMBIOS DE POSICIÓN
# ==========================================

datos["CAMBIO_POSICION"] = (
    datos["POSICION"]
    .diff()
    .abs()
    .fillna(
        datos["POSICION"].abs()
    )
)


# ==========================================
# COSTOS
# ==========================================

datos["COSTO"] = (
    datos["CAMBIO_POSICION"]
    *
    COSTO_TRANSACCION
)


# ==========================================
# RETORNO DEL BOT
# ==========================================

datos["RETORNO_BRUTO"] = (
    datos["RETORNO_MERCADO"]
    *
    datos["POSICION"]
)

datos["RETORNO_NETO"] = (
    datos["RETORNO_BRUTO"]
    -
    datos["COSTO"]
)


# Último día no tiene apertura siguiente
datos = datos.dropna(
    subset=[
        "RETORNO_MERCADO"
    ]
).copy()


# ==========================================
# ENTRENAMIENTO Y PRUEBA
# ==========================================

fecha_final = (
    datos.index[-1]
)

fecha_corte = (
    fecha_final
    -
    pd.DateOffset(
        years=ANIOS_TEST
    )
)


train = datos[
    datos.index
    <
    fecha_corte
].copy()


test = datos[
    datos.index
    >=
    fecha_corte
].copy()


if train.empty or test.empty:

    print(
        "ERROR: No hay suficientes datos."
    )

    raise SystemExit


print("\n==========================================")
print("SEPARACIÓN DE DATOS")
print("==========================================")

print(
    f"ENTRENAMIENTO: "
    f"{train.index[0].date()} "
    f"a "
    f"{train.index[-1].date()}"
)

print(
    f"PRUEBA: "
    f"{test.index[0].date()} "
    f"a "
    f"{test.index[-1].date()}"
)


# ==========================================
# RESULTADOS
# ==========================================

resumen_train = resumen_periodo(
    train,
    "ENTRENAMIENTO"
)

resumen_test = resumen_periodo(
    test,
    "PRUEBA FUERA DE MUESTRA"
)

resumen_total = resumen_periodo(
    datos,
    "PERIODO COMPLETO"
)


# ==========================================
# RENTABILIDAD POR AÑO
# ==========================================

datos["ANIO"] = (
    datos.index.year
)

filas_anuales = []

for anio, grupo in datos.groupby(
    "ANIO"
):

    r_bot = (
        grupo["RETORNO_NETO"]
    )

    r_bh = (
        grupo["RETORNO_MERCADO"]
    )

    rent_bot = (
        (1 + r_bot).prod()
        -
        1
    ) * 100

    rent_bh = (
        (1 + r_bh).prod()
        -
        1
    ) * 100

    filas_anuales.append(
        {
            "Anio": anio,
            "Bot_%": rent_bot,
            "BuyHold_%": rent_bh
        }
    )


df_anual = pd.DataFrame(
    filas_anuales
)


print("\n==========================================")
print("RENTABILIDAD POR AÑO")
print("==========================================")

print(
    df_anual.to_string(
        index=False,
        formatters={
            "Bot_%": "{:.2f}".format,
            "BuyHold_%": "{:.2f}".format
        }
    )
)


df_anual.to_csv(
    "resultados_anuales.csv",
    index=False
)


# ==========================================
# CURVAS DE CAPITAL
# ==========================================

datos["CAPITAL_BOT"] = (
    CAPITAL_INICIAL
    *
    (
        1
        +
        datos["RETORNO_NETO"]
    ).cumprod()
)

datos["CAPITAL_BUY_HOLD"] = (
    CAPITAL_INICIAL
    *
    (
        1
        +
        datos["RETORNO_MERCADO"]
    ).cumprod()
)


# ==========================================
# GRÁFICA
# ==========================================

if MOSTRAR_GRAFICA:

    plt.figure(
        figsize=(12, 6)
    )

    plt.plot(
        datos.index,
        datos["CAPITAL_BOT"],
        label="Bot"
    )

    plt.plot(
        datos.index,
        datos["CAPITAL_BUY_HOLD"],
        label="Buy & Hold"
    )

    plt.axvline(
        fecha_corte,
        linestyle="--",
        label="Inicio prueba"
    )

    plt.title(
        f"{TICKER} - Entrenamiento vs prueba"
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