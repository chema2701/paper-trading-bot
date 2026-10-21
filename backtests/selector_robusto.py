import yfinance as yf
import pandas as pd
import numpy as np

# ==========================================
# CONFIGURACIÓN
# ==========================================

TICKER = "SPY"
CAPITAL_INICIAL = 10000
COSTO_TRANSACCION = 0.0005

TRAIN_END = "2022-12-31"

VALIDATION_START = "2023-01-01"
VALIDATION_END = "2024-12-31"

ARCHIVO_OPTIMIZACION = "resultados_optimizacion_train.csv"


# ==========================================
# FUNCIONES
# ==========================================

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


def cagr(retornos):

    r = retornos.dropna()

    if r.empty:
        return 0.0

    total = float(
        (1 + r).prod()
    )

    anios = len(r) / 252

    if anios <= 0 or total <= 0:
        return -1.0

    return (
        total ** (1 / anios)
        - 1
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


def evaluar(df):

    r = (
        df["RETORNO_NETO"]
        .dropna()
    )

    if r.empty:
        return None

    cagr_valor = cagr(r)

    dd = max_drawdown(r)

    sharpe_valor = sharpe(r)

    exposicion = float(
        df.loc[
            r.index,
            "POSICION"
        ].mean()
    )

    cambios = (
        df.loc[
            r.index,
            "POSICION"
        ]
        .diff()
        .abs()
        .fillna(0)
    )

    entradas = int(
        (
            (cambios > 0)
            &
            (
                df.loc[
                    r.index,
                    "POSICION"
                ] == 1
            )
        ).sum()
    )

    if dd < 0:
        calmar = (
            cagr_valor
            / abs(dd)
        )
    else:
        calmar = 0.0

    return {
        "CAGR": cagr_valor,
        "MaxDD": dd,
        "Sharpe": sharpe_valor,
        "Calmar": calmar,
        "Exposicion": exposicion,
        "Entradas": entradas
    }


# ==========================================
# CREAR ESTRATEGIA
# ==========================================

def construir_estrategia(
    base,
    fast,
    slow,
    rsi_mode,
    usar_volumen,
    buy_threshold,
    sell_threshold
):

    df = base.copy()

    # --------------------------------------
    # MEDIAS
    # --------------------------------------

    df["SMA_FAST"] = (
        df["Close"]
        .rolling(fast)
        .mean()
    )

    df["SMA_SLOW"] = (
        df["Close"]
        .rolling(slow)
        .mean()
    )

    score = pd.Series(
        0,
        index=df.index,
        dtype="int64"
    )

    # --------------------------------------
    # TENDENCIA
    # --------------------------------------

    score += np.where(
        df["SMA_FAST"] > df["SMA_SLOW"],
        1,
        0
    )

    score += np.where(
        df["SMA_FAST"] < df["SMA_SLOW"],
        -1,
        0
    )

    # --------------------------------------
    # RSI
    # --------------------------------------

    if rsi_mode == "momentum":

        score += np.where(
            df["RSI_14"] >= 55,
            1,
            0
        )

        score += np.where(
            df["RSI_14"] <= 45,
            -1,
            0
        )

    elif rsi_mode == "mean_reversion":

        score += np.where(
            df["RSI_14"] <= 35,
            1,
            0
        )

        score += np.where(
            df["RSI_14"] >= 65,
            -1,
            0
        )

    # --------------------------------------
    # VOLUMEN
    # --------------------------------------

    if usar_volumen:

        volumen_alto = (
            df["Volume"]
            >
            df["VOL_20"]
        )

        score += np.where(
            volumen_alto
            &
            (
                df["Close"]
                >
                df["Open"]
            ),
            1,
            0
        )

        score += np.where(
            volumen_alto
            &
            (
                df["Close"]
                <
                df["Open"]
            ),
            -1,
            0
        )

    df["PUNTUACION"] = score

    # --------------------------------------
    # POSICIÓN
    # --------------------------------------

    posicion = 0

    posiciones = []

    for puntos in df["PUNTUACION"]:

        if puntos >= buy_threshold:
            posicion = 1

        elif puntos <= sell_threshold:
            posicion = 0

        posiciones.append(
            posicion
        )

    df["POSICION_DESEADA"] = posiciones

    # Ejecutamos al día siguiente
    df["POSICION"] = (
        df["POSICION_DESEADA"]
        .shift(1)
        .fillna(0)
    )

    # --------------------------------------
    # RETORNO OPEN -> OPEN
    # --------------------------------------

    df["RETORNO_MERCADO"] = (
        df["Open"]
        .shift(-1)
        /
        df["Open"]
        -
        1
    )

    # --------------------------------------
    # COSTOS
    # --------------------------------------

    df["CAMBIO_POSICION"] = (
        df["POSICION"]
        .diff()
        .abs()
        .fillna(
            df["POSICION"].abs()
        )
    )

    df["COSTO"] = (
        df["CAMBIO_POSICION"]
        *
        COSTO_TRANSACCION
    )

    df["RETORNO_NETO"] = (
        df["RETORNO_MERCADO"]
        *
        df["POSICION"]
        -
        df["COSTO"]
    )

    return df


# ==========================================
# LEER RESULTADOS DEL OPTIMIZADOR
# ==========================================

print(
    "Leyendo configuraciones del entrenamiento..."
)

resultados_train = pd.read_csv(
    ARCHIVO_OPTIMIZACION
)

print(
    f"Configuraciones encontradas: "
    f"{len(resultados_train)}"
)


# ==========================================
# DESCARGAR MERCADO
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


# ==========================================
# QUITAR DÍA INCOMPLETO
# ==========================================

hoy_ny = pd.Timestamp.now(
    tz="America/New_York"
).date()

if datos.index[-1].date() == hoy_ny:

    datos = (
        datos.iloc[:-1]
        .copy()
    )


# ==========================================
# RSI
# ==========================================

delta = datos["Close"].diff()

ganancias = delta.clip(
    lower=0
)

perdidas = -delta.clip(
    upper=0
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
# EVALUAR VALIDACIÓN
# ==========================================

comparaciones = []

print(
    "Evaluando todas las configuraciones "
    "en 2023-2024..."
)

for _, fila in resultados_train.iterrows():

    fast = int(
        fila["FAST"]
    )

    slow = int(
        fila["SLOW"]
    )

    rsi_mode = fila["RSI_MODE"]

    usar_volumen = bool(
        fila["VOLUMEN"]
    )

    buy_t = int(
        fila["BUY_T"]
    )

    sell_t = int(
        fila["SELL_T"]
    )

    estrategia = construir_estrategia(
        datos,
        fast,
        slow,
        rsi_mode,
        usar_volumen,
        buy_t,
        sell_t
    )

    validation = estrategia[
        (
            estrategia.index
            >=
            VALIDATION_START
        )
        &
        (
            estrategia.index
            <=
            VALIDATION_END
        )
    ].copy()

    validation = validation.dropna(
        subset=[
            "SMA_FAST",
            "SMA_SLOW",
            "RSI_14",
            "VOL_20",
            "RETORNO_MERCADO"
        ]
    )

    metricas_val = evaluar(
        validation
    )

    if metricas_val is None:
        continue

    comparaciones.append(
        {
            "FAST": fast,
            "SLOW": slow,
            "RSI_MODE": rsi_mode,
            "VOLUMEN": usar_volumen,
            "BUY_T": buy_t,
            "SELL_T": sell_t,

            "CAGR_TRAIN":
                fila["CAGR"],

            "DD_TRAIN":
                fila["MaxDD"],

            "SHARPE_TRAIN":
                fila["Sharpe"],

            "CALMAR_TRAIN":
                fila["Calmar"],

            "EXPOSICION_TRAIN":
                fila["Exposicion"],

            "CAGR_VAL":
                metricas_val["CAGR"],

            "DD_VAL":
                metricas_val["MaxDD"],

            "SHARPE_VAL":
                metricas_val["Sharpe"],

            "CALMAR_VAL":
                metricas_val["Calmar"],

            "EXPOSICION_VAL":
                metricas_val["Exposicion"],

            "ENTRADAS_VAL":
                metricas_val["Entradas"]
        }
    )


df = pd.DataFrame(
    comparaciones
)


# ==========================================
# FILTROS MÍNIMOS
# ==========================================

df = df[
    (
        df["CAGR_VAL"] > 0
    )
    &
    (
        df["SHARPE_VAL"] > 0
    )
    &
    (
        df["ENTRADAS_VAL"] >= 2
    )
].copy()


# ==========================================
# MÉTRICAS DE ROBUSTEZ
# ==========================================

# Nos importa especialmente el peor periodo,
# no únicamente el promedio.

df["SHARPE_PEOR"] = df[
    [
        "SHARPE_TRAIN",
        "SHARPE_VAL"
    ]
].min(
    axis=1
)

df["CAGR_PEOR"] = df[
    [
        "CAGR_TRAIN",
        "CAGR_VAL"
    ]
].min(
    axis=1
)

df["CALMAR_PEOR"] = df[
    [
        "CALMAR_TRAIN",
        "CALMAR_VAL"
    ]
].min(
    axis=1
)

# Más negativo = peor
df["DD_PEOR"] = df[
    [
        "DD_TRAIN",
        "DD_VAL"
    ]
].min(
    axis=1
)

df["GAP_SHARPE"] = (
    df["SHARPE_TRAIN"]
    -
    df["SHARPE_VAL"]
).abs()

df["GAP_CAGR"] = (
    df["CAGR_TRAIN"]
    -
    df["CAGR_VAL"]
).abs()


# ==========================================
# ORDEN CONSERVADOR
# ==========================================

df = (
    df
    .sort_values(
        by=[
            "SHARPE_PEOR",
            "CALMAR_PEOR",
            "CAGR_PEOR",
            "GAP_SHARPE",
            "GAP_CAGR"
        ],
        ascending=[
            False,
            False,
            False,
            True,
            True
        ]
    )
    .reset_index(
        drop=True
    )
)


# ==========================================
# TOP 10 ROBUSTOS
# ==========================================

print("\n==========================================")
print("TOP 10 CONFIGURACIONES ROBUSTAS")
print("==========================================")

mostrar = df[
    [
        "FAST",
        "SLOW",
        "RSI_MODE",
        "VOLUMEN",
        "BUY_T",
        "SELL_T",

        "CAGR_TRAIN",
        "CAGR_VAL",

        "SHARPE_TRAIN",
        "SHARPE_VAL",

        "DD_TRAIN",
        "DD_VAL",

        "SHARPE_PEOR",
        "GAP_SHARPE"
    ]
].head(10).copy()


for columna in [
    "CAGR_TRAIN",
    "CAGR_VAL",
    "DD_TRAIN",
    "DD_VAL"
]:

    mostrar[columna] *= 100


print(
    mostrar.to_string(
        index=False,
        formatters={
            "CAGR_TRAIN":
                "{:.2f}%".format,

            "CAGR_VAL":
                "{:.2f}%".format,

            "DD_TRAIN":
                "{:.2f}%".format,

            "DD_VAL":
                "{:.2f}%".format,

            "SHARPE_TRAIN":
                "{:.2f}".format,

            "SHARPE_VAL":
                "{:.2f}".format,

            "SHARPE_PEOR":
                "{:.2f}".format,

            "GAP_SHARPE":
                "{:.2f}".format
        }
    )
)


# ==========================================
# GANADOR ROBUSTO
# ==========================================

ganador = df.iloc[0]

print("\n==========================================")
print("GANADOR ROBUSTO")
print("==========================================")

print(
    f"SMA: "
    f"{int(ganador['FAST'])}/"
    f"{int(ganador['SLOW'])}"
)

print(
    f"RSI: "
    f"{ganador['RSI_MODE']}"
)

print(
    f"Volumen: "
    f"{bool(ganador['VOLUMEN'])}"
)

print(
    f"BUY >= "
    f"{int(ganador['BUY_T'])}"
)

print(
    f"SELL <= "
    f"{int(ganador['SELL_T'])}"
)

print("\nENTRENAMIENTO")

print(
    f"CAGR: "
    f"{ganador['CAGR_TRAIN'] * 100:.2f}%"
)

print(
    f"Sharpe: "
    f"{ganador['SHARPE_TRAIN']:.2f}"
)

print(
    f"Drawdown: "
    f"{ganador['DD_TRAIN'] * 100:.2f}%"
)

print("\nVALIDACIÓN")

print(
    f"CAGR: "
    f"{ganador['CAGR_VAL'] * 100:.2f}%"
)

print(
    f"Sharpe: "
    f"{ganador['SHARPE_VAL']:.2f}"
)

print(
    f"Drawdown: "
    f"{ganador['DD_VAL'] * 100:.2f}%"
)

print("\nROBUSTEZ")

print(
    f"Peor Sharpe: "
    f"{ganador['SHARPE_PEOR']:.2f}"
)

print(
    f"Diferencia Sharpe: "
    f"{ganador['GAP_SHARPE']:.2f}"
)


# ==========================================
# GUARDAR
# ==========================================

df.to_csv(
    "resultados_robustez.csv",
    index=False
)

print("\n==========================================")

print(
    "Guardado: resultados_robustez.csv"
)

print(
    "2025-2026 SIGUEN SIN UTILIZARSE."
)

print("==========================================")