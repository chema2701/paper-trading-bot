import yfinance as yf
import pandas as pd
import numpy as np
from itertools import product

# ==========================================
# CONFIGURACIÓN
# ==========================================

TICKER = "SPY"
CAPITAL_INICIAL = 10000
COSTO_TRANSACCION = 0.0005

# Datos usados para diseñar la estrategia
TRAIN_END = "2022-12-31"

# Datos usados para comprobar si generaliza
VALIDATION_START = "2023-01-01"
VALIDATION_END = "2024-12-31"

# 2025-2026 se reservan para la prueba final

FAST_LIST = [10, 20, 30, 50]
SLOW_LIST = [50, 100, 150, 200]

RSI_MODES = [
    "none",
    "momentum",
    "mean_reversion"
]

USAR_VOLUMEN_LIST = [
    False,
    True
]

BUY_THRESHOLDS = [1, 2]
SELL_THRESHOLDS = [-1, -2]

MIN_ENTRADAS_TRAIN = 5
MIN_EXPOSICION_TRAIN = 0.25
MAX_DRAWDOWN_PERMITIDO = -0.40


# ==========================================
# FUNCIONES DE MÉTRICAS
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


def cagr(retornos):

    r = retornos.dropna()

    if r.empty:
        return 0.0

    total = float(
        (1 + r).prod()
    )

    anios = (
        len(r) / 252
    )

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


def evaluar(df):

    r = (
        df["RETORNO_NETO"]
        .dropna()
    )

    if r.empty:
        return None

    cagr_valor = cagr(r)

    maxdd = max_drawdown(r)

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
                ]
                == 1
            )
        ).sum()
    )

    salidas = int(
        (
            (cambios > 0)
            &
            (
                df.loc[
                    r.index,
                    "POSICION"
                ]
                == 0
            )
        ).sum()
    )

    capital_final = (
        CAPITAL_INICIAL
        *
        float(
            (1 + r).prod()
        )
    )

    if maxdd < 0:

        calmar = (
            cagr_valor
            /
            abs(maxdd)
        )

    else:

        calmar = 0

    return {
        "Capital_Final": capital_final,
        "CAGR": cagr_valor,
        "MaxDD": maxdd,
        "Sharpe": sharpe_valor,
        "Calmar": calmar,
        "Exposicion": exposicion,
        "Entradas": entradas,
        "Salidas": salidas
    }


def evaluar_buy_hold(df):

    r = (
        df["RETORNO_MERCADO"]
        .dropna()
    )

    return {
        "Capital_Final":
            CAPITAL_INICIAL
            *
            float(
                (1 + r).prod()
            ),

        "CAGR":
            cagr(r),

        "MaxDD":
            max_drawdown(r),

        "Sharpe":
            sharpe(r)
    }


# ==========================================
# CONSTRUIR ESTRATEGIA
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
    # MEDIAS MÓVILES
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

    # ======================================
    # TENDENCIA
    # ======================================

    score += np.where(
        df["SMA_FAST"]
        >
        df["SMA_SLOW"],
        1,
        0
    )

    score += np.where(
        df["SMA_FAST"]
        <
        df["SMA_SLOW"],
        -1,
        0
    )

    # ======================================
    # RSI
    # ======================================

    if rsi_mode == "momentum":

        # RSI alto = momentum positivo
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

        # RSI bajo = posible rebote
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

    # RSI "none" no suma ni resta

    # ======================================
    # VOLUMEN DIRECCIONAL
    # ======================================

    if usar_volumen:

        volumen_alto = (
            df["Volume"]
            >
            df["VOL_20"]
        )

        # Día alcista con volumen fuerte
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

        # Día bajista con volumen fuerte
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

    # ======================================
    # POSICIÓN DESEADA
    # ======================================

    posicion = 0
    posiciones = []

    for puntuacion in df["PUNTUACION"]:

        if puntuacion >= buy_threshold:

            posicion = 1

        elif puntuacion <= sell_threshold:

            posicion = 0

        posiciones.append(
            posicion
        )

    df["POSICION_DESEADA"] = (
        posiciones
    )

    # La señal de hoy se ejecuta mañana
    df["POSICION"] = (
        df["POSICION_DESEADA"]
        .shift(1)
        .fillna(0)
    )

    # ======================================
    # RETORNO OPEN -> SIGUIENTE OPEN
    # ======================================

    df["RETORNO_MERCADO"] = (
        df["Open"]
        .shift(-1)
        /
        df["Open"]
        -
        1
    )

    # ======================================
    # COSTOS
    # ======================================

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
# DESCARGAR DATOS
# ==========================================

print(
    f"Descargando 10 años "
    f"de datos de {TICKER}..."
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


if isinstance(
    datos.columns,
    pd.MultiIndex
):

    datos.columns = (
        datos.columns
        .get_level_values(0)
    )


# ==========================================
# QUITAR VELA INCOMPLETA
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
# RSI COMÚN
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
# VOLUMEN PROMEDIO
# ==========================================

datos["VOL_20"] = (
    datos["Volume"]
    .rolling(20)
    .mean()
)


# ==========================================
# MISMO INICIO PARA TODAS LAS PRUEBAS
# ==========================================

max_lookback = max(
    max(SLOW_LIST),
    20,
    14
)

fecha_inicio_comun = (
    datos.index[
        max_lookback - 1
    ]
)


# ==========================================
# CREAR COMBINACIONES
# ==========================================

combinaciones = [
    c
    for c in product(
        FAST_LIST,
        SLOW_LIST,
        RSI_MODES,
        USAR_VOLUMEN_LIST,
        BUY_THRESHOLDS,
        SELL_THRESHOLDS
    )
    if c[0] < c[1]
]

print(
    f"Probando "
    f"{len(combinaciones)} "
    f"configuraciones..."
)


# ==========================================
# OPTIMIZACIÓN SOLO CON TRAIN
# ==========================================

resultados = []

for (
    fast,
    slow,
    rsi_mode,
    usar_volumen,
    buy_t,
    sell_t
) in combinaciones:

    df = construir_estrategia(
        datos,
        fast,
        slow,
        rsi_mode,
        usar_volumen,
        buy_t,
        sell_t
    )

    train = df[
        (
            df.index
            >=
            fecha_inicio_comun
        )
        &
        (
            df.index
            <=
            TRAIN_END
        )
    ].copy()

    train = train.dropna(
        subset=[
            "SMA_FAST",
            "SMA_SLOW",
            "RSI_14",
            "VOL_20",
            "RETORNO_MERCADO"
        ]
    )

    if train.empty:
        continue

    metricas = evaluar(
        train
    )

    if metricas is None:
        continue

    # Filtros mínimos
    if (
        metricas["Entradas"]
        <
        MIN_ENTRADAS_TRAIN
    ):
        continue

    if (
        metricas["Exposicion"]
        <
        MIN_EXPOSICION_TRAIN
    ):
        continue

    if (
        metricas["MaxDD"]
        <
        MAX_DRAWDOWN_PERMITIDO
    ):
        continue

    if metricas["CAGR"] <= 0:
        continue

    resultados.append(
        {
            "FAST": fast,
            "SLOW": slow,
            "RSI_MODE": rsi_mode,
            "VOLUMEN": usar_volumen,
            "BUY_T": buy_t,
            "SELL_T": sell_t,
            **metricas
        }
    )


# ==========================================
# RESULTADOS TRAIN
# ==========================================

resultados_df = pd.DataFrame(
    resultados
)

if resultados_df.empty:

    raise SystemExit(
        "No hubo configuraciones válidas."
    )


# Orden:
# 1. Sharpe
# 2. Calmar
# 3. CAGR
resultados_df = (
    resultados_df
    .sort_values(
        by=[
            "Sharpe",
            "Calmar",
            "CAGR"
        ],
        ascending=False
    )
    .reset_index(
        drop=True
    )
)


# ==========================================
# TOP 10
# ==========================================

print("\n==========================================")
print("TOP 10 - SOLO ENTRENAMIENTO")
print("==========================================")

columnas = [
    "FAST",
    "SLOW",
    "RSI_MODE",
    "VOLUMEN",
    "BUY_T",
    "SELL_T",
    "CAGR",
    "MaxDD",
    "Sharpe",
    "Calmar",
    "Exposicion",
    "Entradas"
]

top10 = (
    resultados_df[
        columnas
    ]
    .head(10)
    .copy()
)

top10["CAGR"] *= 100
top10["MaxDD"] *= 100
top10["Exposicion"] *= 100

print(
    top10.to_string(
        index=False,
        formatters={
            "CAGR":
                "{:.2f}%".format,

            "MaxDD":
                "{:.2f}%".format,

            "Sharpe":
                "{:.2f}".format,

            "Calmar":
                "{:.2f}".format,

            "Exposicion":
                "{:.2f}%".format
        }
    )
)


# ==========================================
# GANADOR EN TRAIN
# ==========================================

mejor = (
    resultados_df.iloc[0]
)

print("\n==========================================")
print("GANADOR DE ENTRENAMIENTO")
print("==========================================")

print(
    f"SMA "
    f"{int(mejor['FAST'])}/"
    f"{int(mejor['SLOW'])}"
)

print(
    f"RSI: "
    f"{mejor['RSI_MODE']}"
)

print(
    f"VOLUMEN: "
    f"{bool(mejor['VOLUMEN'])}"
)

print(
    f"BUY >= "
    f"{int(mejor['BUY_T'])}"
)

print(
    f"SELL <= "
    f"{int(mejor['SELL_T'])}"
)


# ==========================================
# RECONSTRUIR GANADOR
# ==========================================

df_mejor = construir_estrategia(
    datos,

    int(
        mejor["FAST"]
    ),

    int(
        mejor["SLOW"]
    ),

    mejor["RSI_MODE"],

    bool(
        mejor["VOLUMEN"]
    ),

    int(
        mejor["BUY_T"]
    ),

    int(
        mejor["SELL_T"]
    )
)


df_mejor = df_mejor[
    df_mejor.index
    >=
    fecha_inicio_comun
].copy()


df_mejor = df_mejor.dropna(
    subset=[
        "SMA_FAST",
        "SMA_SLOW",
        "RSI_14",
        "VOL_20",
        "RETORNO_MERCADO"
    ]
)


# ==========================================
# TRAIN
# ==========================================

train = df_mejor[
    df_mejor.index
    <=
    TRAIN_END
].copy()


# ==========================================
# VALIDACIÓN
# ==========================================

validation = df_mejor[
    (
        df_mejor.index
        >=
        VALIDATION_START
    )
    &
    (
        df_mejor.index
        <=
        VALIDATION_END
    )
].copy()


# ==========================================
# NO TOCAR TODAVÍA 2025-2026
# ==========================================

m_train = evaluar(
    train
)

m_validation = evaluar(
    validation
)

bh_train = evaluar_buy_hold(
    train
)

bh_validation = evaluar_buy_hold(
    validation
)


# ==========================================
# IMPRIMIR RESULTADOS
# ==========================================

def imprimir(
    nombre,
    bot,
    bh
):

    print("\n==========================================")
    print(nombre)
    print("==========================================")

    print("\nBOT")

    print(
        f"Capital final: "
        f"${bot['Capital_Final']:,.2f}"
    )

    print(
        f"CAGR: "
        f"{bot['CAGR'] * 100:.2f}%"
    )

    print(
        f"Max DD: "
        f"{bot['MaxDD'] * 100:.2f}%"
    )

    print(
        f"Sharpe: "
        f"{bot['Sharpe']:.2f}"
    )

    print(
        f"Calmar: "
        f"{bot['Calmar']:.2f}"
    )

    print(
        f"Exposición: "
        f"{bot['Exposicion'] * 100:.2f}%"
    )

    print(
        f"Entradas: "
        f"{bot['Entradas']}"
    )

    print("\nBUY & HOLD")

    print(
        f"Capital final: "
        f"${bh['Capital_Final']:,.2f}"
    )

    print(
        f"CAGR: "
        f"{bh['CAGR'] * 100:.2f}%"
    )

    print(
        f"Max DD: "
        f"{bh['MaxDD'] * 100:.2f}%"
    )

    print(
        f"Sharpe: "
        f"{bh['Sharpe']:.2f}"
    )


imprimir(
    "ENTRENAMIENTO",
    m_train,
    bh_train
)

imprimir(
    "VALIDACIÓN 2023-2024",
    m_validation,
    bh_validation
)


# ==========================================
# GUARDAR RESULTADOS
# ==========================================

resultados_df.to_csv(
    "resultados_optimizacion_train.csv",
    index=False
)

print("\n==========================================")

print(
    "Guardado: "
    "resultados_optimizacion_train.csv"
)

print("==========================================")

print(
    "\n2025-2026 quedan reservados "
    "para la prueba final."
)