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

# ==========================================
# ESTRATEGIA CONGELADA
# ==========================================

SMA_FAST = 10
SMA_SLOW = 150

RSI_BAJO = 35
RSI_ALTO = 65

BUY_THRESHOLD = 2
SELL_THRESHOLD = -1

USAR_VOLUMEN = True

# ==========================================
# PERIODO FINAL
# ==========================================

TEST_START = "2025-01-01"

MOSTRAR_GRAFICA = True


# ==========================================
# FUNCIONES
# ==========================================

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

    total = float(
        (1 + r).prod()
    )

    anios = (
        len(r)
        / 252
    )

    if (
        anios <= 0
        or total <= 0
    ):
        return 0.0

    return (
        total ** (1 / anios)
        - 1
    )


# ==========================================
# DESCARGAR DATOS
# ==========================================

print(
    f"Descargando datos de {TICKER}..."
)

datos = yf.download(
    TICKER,
    period="10y",
    interval="1d",
    auto_adjust=True,
    progress=False
)

if datos.empty:

    raise SystemExit(
        "ERROR: No se pudieron descargar datos."
    )


# ==========================================
# COLUMNAS YFINANCE
# ==========================================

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

if (
    datos.index[-1].date()
    ==
    hoy_ny
):

    datos = (
        datos.iloc[:-1]
        .copy()
    )


# ==========================================
# SMA
# ==========================================

datos["SMA_FAST"] = (
    datos["Close"]
    .rolling(SMA_FAST)
    .mean()
)

datos["SMA_SLOW"] = (
    datos["Close"]
    .rolling(SMA_SLOW)
    .mean()
)


# ==========================================
# RSI 14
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


# ==========================================
# VOLUMEN
# ==========================================

datos["VOL_20"] = (
    datos["Volume"]
    .rolling(20)
    .mean()
)


# ==========================================
# PUNTUACIÓN
# ==========================================

score = pd.Series(
    0,
    index=datos.index,
    dtype="int64"
)


# ==========================================
# TENDENCIA
# ==========================================

score += np.where(
    datos["SMA_FAST"]
    >
    datos["SMA_SLOW"],
    1,
    0
)

score += np.where(
    datos["SMA_FAST"]
    <
    datos["SMA_SLOW"],
    -1,
    0
)


# ==========================================
# RSI MEAN REVERSION
# ==========================================

score += np.where(
    datos["RSI_14"]
    <=
    RSI_BAJO,
    1,
    0
)

score += np.where(
    datos["RSI_14"]
    >=
    RSI_ALTO,
    -1,
    0
)


# ==========================================
# VOLUMEN DIRECCIONAL
# ==========================================

if USAR_VOLUMEN:

    volumen_alto = (
        datos["Volume"]
        >
        datos["VOL_20"]
    )

    # Día alcista + volumen fuerte
    score += np.where(
        volumen_alto
        &
        (
            datos["Close"]
            >
            datos["Open"]
        ),
        1,
        0
    )

    # Día bajista + volumen fuerte
    score += np.where(
        volumen_alto
        &
        (
            datos["Close"]
            <
            datos["Open"]
        ),
        -1,
        0
    )


datos["PUNTUACION"] = score


# ==========================================
# GENERAR POSICIONES
# ==========================================

posicion = 0

posiciones = []

for puntos in datos["PUNTUACION"]:

    if (
        puntos
        >=
        BUY_THRESHOLD
    ):

        posicion = 1

    elif (
        puntos
        <=
        SELL_THRESHOLD
    ):

        posicion = 0

    posiciones.append(
        posicion
    )


datos["POSICION_DESEADA"] = posiciones


# ==========================================
# EJECUCIÓN AL DÍA SIGUIENTE
# ==========================================

datos["POSICION"] = (
    datos["POSICION_DESEADA"]
    .shift(1)
    .fillna(0)
)


# ==========================================
# RETORNO OPEN -> OPEN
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
# CAMBIO DE POSICIÓN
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


# ==========================================
# QUITAR DATOS INCOMPLETOS
# ==========================================

datos = datos.dropna(
    subset=[
        "SMA_FAST",
        "SMA_SLOW",
        "RSI_14",
        "VOL_20",
        "RETORNO_MERCADO"
    ]
).copy()


# ==========================================
# ABRIR SOLAMENTE 2025-2026
# ==========================================

test = datos[
    datos.index
    >=
    TEST_START
].copy()

if test.empty:

    raise SystemExit(
        "ERROR: No hay datos del periodo final."
    )


# ==========================================
# RETORNOS
# ==========================================

r_bot = (
    test["RETORNO_NETO"]
    .dropna()
)

r_bh = (
    test["RETORNO_MERCADO"]
    .dropna()
)


# ==========================================
# CAPITAL
# ==========================================

test["CAPITAL_BOT"] = (
    CAPITAL_INICIAL
    *
    (
        1
        +
        test["RETORNO_NETO"]
    ).cumprod()
)

test["CAPITAL_BUY_HOLD"] = (
    CAPITAL_INICIAL
    *
    (
        1
        +
        test["RETORNO_MERCADO"]
    ).cumprod()
)


capital_bot = (
    test["CAPITAL_BOT"]
    .iloc[-1]
)

capital_bh = (
    test["CAPITAL_BUY_HOLD"]
    .iloc[-1]
)


# ==========================================
# RENTABILIDAD TOTAL
# ==========================================

rent_bot = (
    capital_bot
    /
    CAPITAL_INICIAL
    -
    1
) * 100

rent_bh = (
    capital_bh
    /
    CAPITAL_INICIAL
    -
    1
) * 100


# ==========================================
# CAGR
# ==========================================

cagr_bot = (
    cagr(r_bot)
    * 100
)

cagr_bh = (
    cagr(r_bh)
    * 100
)


# ==========================================
# DRAWDOWN
# ==========================================

dd_bot = (
    max_drawdown(r_bot)
    * 100
)

dd_bh = (
    max_drawdown(r_bh)
    * 100
)


# ==========================================
# SHARPE
# ==========================================

sharpe_bot = sharpe(
    r_bot
)

sharpe_bh = sharpe(
    r_bh
)


# ==========================================
# EXPOSICIÓN
# ==========================================

exposicion = (
    test["POSICION"]
    .mean()
    * 100
)


# ==========================================
# OPERACIONES
# ==========================================

entradas = (
    (
        test["CAMBIO_POSICION"]
        >
        0
    )
    &
    (
        test["POSICION"]
        ==
        1
    )
).sum()

salidas = (
    (
        test["CAMBIO_POSICION"]
        >
        0
    )
    &
    (
        test["POSICION"]
        ==
        0
    )
).sum()


# ==========================================
# MERCADO DENTRO VS FUERA
# ==========================================

retorno_dentro = (
    (
        1
        +
        test["RETORNO_MERCADO"]
        *
        test["POSICION"]
    ).prod()
    -
    1
) * 100


retorno_fuera = (
    (
        1
        +
        test["RETORNO_MERCADO"]
        *
        (
            1
            -
            test["POSICION"]
        )
    ).prod()
    -
    1
) * 100


# ==========================================
# RENTABILIDAD ANUAL
# ==========================================

test["ANIO"] = (
    test.index.year
)

filas_anuales = []

for anio, grupo in test.groupby(
    "ANIO"
):

    bot_anual = (
        (
            1
            +
            grupo["RETORNO_NETO"]
        ).prod()
        -
        1
    ) * 100

    bh_anual = (
        (
            1
            +
            grupo["RETORNO_MERCADO"]
        ).prod()
        -
        1
    ) * 100

    filas_anuales.append(
        {
            "Año": anio,
            "Bot_%": bot_anual,
            "BuyHold_%": bh_anual
        }
    )


df_anual = pd.DataFrame(
    filas_anuales
)


# ==========================================
# RESULTADOS
# ==========================================

print("\n==========================================")
print("EXAMEN FINAL FUERA DE MUESTRA")
print("==========================================")

print(
    f"ACTIVO: {TICKER}"
)

print(
    f"PERIODO: "
    f"{test.index[0].date()} "
    f"a "
    f"{test.index[-1].date()}"
)

print("\nESTRATEGIA CONGELADA")

print(
    f"SMA: "
    f"{SMA_FAST}/{SMA_SLOW}"
)

print(
    "RSI: mean_reversion"
)

print(
    f"BUY >= "
    f"{BUY_THRESHOLD}"
)

print(
    f"SELL <= "
    f"{SELL_THRESHOLD}"
)

print(
    f"VOLUMEN: "
    f"{USAR_VOLUMEN}"
)


print("\n--- RENTABILIDAD --------------------------")

print(
    f"CAPITAL FINAL BOT: "
    f"${capital_bot:,.2f}"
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
    f"${capital_bh:,.2f}"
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
    f"MERCADO MIENTRAS DENTRO: "
    f"{retorno_dentro:.2f}%"
)

print(
    f"MERCADO MIENTRAS FUERA: "
    f"{retorno_fuera:.2f}%"
)


print("\n--- RESULTADO ANUAL -----------------------")

print(
    df_anual.to_string(
        index=False,
        formatters={
            "Bot_%":
                "{:.2f}".format,

            "BuyHold_%":
                "{:.2f}".format
        }
    )
)


print("==========================================")


# ==========================================
# GUARDAR RESULTADOS
# ==========================================

df_anual.to_csv(
    "examen_final_anual.csv",
    index=False
)


# ==========================================
# GRÁFICA
# ==========================================

if MOSTRAR_GRAFICA:

    plt.figure(
        figsize=(12, 6)
    )

    plt.plot(
        test.index,
        test["CAPITAL_BOT"],
        label="Bot"
    )

    plt.plot(
        test.index,
        test["CAPITAL_BUY_HOLD"],
        label="Buy & Hold"
    )

    plt.title(
        f"{TICKER} - Examen final 2025-2026"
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