import yfinance as yf
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from itertools import product


# ============================================================
# CONFIGURACIÓN GENERAL
# ============================================================

TICKER = "SPY"

CAPITAL_INICIAL = 10000

COSTO_TRANSACCION = 0.0005

# Usaremos aproximadamente 20 años
FECHA_INICIO = "2005-01-01"

# Cada prueba usa los 5 años anteriores
ANIOS_ENTRENAMIENTO = 5

MOSTRAR_GRAFICA = True


# ============================================================
# PARÁMETROS A PROBAR
# ============================================================

FAST_LIST = [
    20,
    50
]

SLOW_LIST = [
    150,
    200
]

MOMENTUM_LIST = [
    63,     # ~3 meses
    126,    # ~6 meses
    252     # ~1 año
]

TARGET_VOL_LIST = [
    0.10,   # 10%
    0.15,   # 15%
    0.20    # 20%
]

BUFFER_LIST = [
    0.00,
    0.01,
    0.02
]


# ============================================================
# FUNCIONES DE MÉTRICAS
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
        /
        desviacion
        *
        np.sqrt(252)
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
        /
        252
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


def evaluar(df):

    r = (
        df["RETORNO_NETO"]
        .dropna()
    )

    if r.empty:
        return None

    valor_cagr = cagr(r)

    valor_dd = max_drawdown(r)

    valor_sharpe = sharpe(r)

    exposicion = float(
        df.loc[
            r.index,
            "POSICION"
        ].mean()
    )

    if valor_dd < 0:

        calmar = (
            valor_cagr
            /
            abs(valor_dd)
        )

    else:

        calmar = 0.0

    return {
        "CAGR": valor_cagr,
        "MaxDD": valor_dd,
        "Sharpe": valor_sharpe,
        "Calmar": calmar,
        "Exposicion": exposicion
    }


# ============================================================
# CONSTRUIR UNA ESTRATEGIA
# ============================================================

def construir_estrategia(
    base,
    fast,
    slow,
    momentum_period,
    target_vol,
    buffer
):

    df = base.copy()

    # --------------------------------------------------------
    # MEDIAS MÓVILES
    # --------------------------------------------------------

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

    # --------------------------------------------------------
    # MOMENTUM
    # --------------------------------------------------------

    df["MOMENTUM"] = (
        df["Close"]
        /
        df["Close"].shift(
            momentum_period
        )
        -
        1
    )

    # --------------------------------------------------------
    # VOLATILIDAD REALIZADA
    # --------------------------------------------------------

    df["RETORNO_DIARIO"] = (
        df["Close"]
        .pct_change()
    )

    df["VOL_20"] = (
        df["RETORNO_DIARIO"]
        .rolling(20)
        .std()
        *
        np.sqrt(252)
    )

    # --------------------------------------------------------
    # RÉGIMEN ALCISTA
    # --------------------------------------------------------

    condicion_precio = (
        df["Close"]
        >
        df["SMA_SLOW"]
        *
        (1 + buffer)
    )

    condicion_medias = (
        df["SMA_FAST"]
        >
        df["SMA_SLOW"]
    )

    condicion_momentum = (
        df["MOMENTUM"]
        >
        0
    )

    df["REGIMEN_ALCISTA"] = (
        condicion_precio
        &
        condicion_medias
        &
        condicion_momentum
    )

    # --------------------------------------------------------
    # TAMAÑO DE POSICIÓN SEGÚN VOLATILIDAD
    # --------------------------------------------------------

    # Ejemplo:
    #
    # volatilidad mercado = 30%
    # objetivo = 15%
    #
    # posición = 15 / 30 = 50%

    df["POSITION_SIZE"] = (
        target_vol
        /
        df["VOL_20"]
    )

    # Nunca usamos apalancamiento en esta V2.
    df["POSITION_SIZE"] = (
        df["POSITION_SIZE"]
        .clip(
            lower=0,
            upper=1
        )
    )

    # Si no hay régimen alcista:
    # posición = 0

    df["POSICION_DESEADA"] = np.where(
        df["REGIMEN_ALCISTA"],
        df["POSITION_SIZE"],
        0.0
    )

    # --------------------------------------------------------
    # EJECUCIÓN AL DÍA SIGUIENTE
    # --------------------------------------------------------

    df["POSICION"] = (
        df["POSICION_DESEADA"]
        .shift(1)
        .fillna(0)
    )

    # --------------------------------------------------------
    # RETORNO OPEN -> OPEN
    # --------------------------------------------------------

    df["RETORNO_MERCADO"] = (
        df["Open"]
        .shift(-1)
        /
        df["Open"]
        -
        1
    )

    # --------------------------------------------------------
    # CAMBIO DE POSICIÓN
    # --------------------------------------------------------

    df["CAMBIO_POSICION"] = (
        df["POSICION"]
        .diff()
        .abs()
        .fillna(
            df["POSICION"].abs()
        )
    )

    # --------------------------------------------------------
    # COSTO
    # --------------------------------------------------------

    df["COSTO"] = (
        df["CAMBIO_POSICION"]
        *
        COSTO_TRANSACCION
    )

    # --------------------------------------------------------
    # RETORNO DEL BOT
    # --------------------------------------------------------

    df["RETORNO_BRUTO"] = (
        df["RETORNO_MERCADO"]
        *
        df["POSICION"]
    )

    df["RETORNO_NETO"] = (
        df["RETORNO_BRUTO"]
        -
        df["COSTO"]
    )

    return df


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


# ============================================================
# QUITAR VELA ACTUAL INCOMPLETA
# ============================================================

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


# ============================================================
# COMBINACIONES
# ============================================================

combinaciones = [

    c

    for c in product(

        FAST_LIST,

        SLOW_LIST,

        MOMENTUM_LIST,

        TARGET_VOL_LIST,

        BUFFER_LIST
    )

    if c[0] < c[1]
]


print(
    f"Configuraciones por ventana: "
    f"{len(combinaciones)}"
)


# ============================================================
# AÑOS DISPONIBLES
# ============================================================

primer_anio = (
    datos.index[0].year
)

ultimo_anio = (
    datos.index[-1].year
)


primer_test = (
    primer_anio
    +
    ANIOS_ENTRENAMIENTO
    +
    1
)


# ============================================================
# WALK FORWARD
# ============================================================

resultados_anuales = []

segmentos_oos = []

posicion_anterior_real = 0.0


for anio_test in range(
    primer_test,
    ultimo_anio + 1
):

    print(
        f"\nProcesando año {anio_test}..."
    )

    train_inicio = (
        anio_test
        -
        ANIOS_ENTRENAMIENTO
    )

    train_fin = (
        anio_test
        -
        1
    )

    mejores = []

    # ========================================================
    # OPTIMIZAR SOLAMENTE CON EL PASADO
    # ========================================================

    for (
        fast,
        slow,
        mom,
        target_vol,
        buffer
    ) in combinaciones:

        estrategia = construir_estrategia(

            datos,

            fast,

            slow,

            mom,

            target_vol,

            buffer
        )

        train = estrategia[
            (
                estrategia.index.year
                >=
                train_inicio
            )
            &
            (
                estrategia.index.year
                <=
                train_fin
            )
        ].copy()

        train = train.dropna(
            subset=[
                "SMA_FAST",
                "SMA_SLOW",
                "MOMENTUM",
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

        # ----------------------------------------------------
        # FILTROS MÍNIMOS
        # ----------------------------------------------------

        if (
            metricas["CAGR"]
            <=
            0
        ):
            continue

        if (
            metricas["Exposicion"]
            <
            0.20
        ):
            continue

        if (
            metricas["MaxDD"]
            <
            -0.40
        ):
            continue

        mejores.append(
            {
                "FAST": fast,
                "SLOW": slow,
                "MOM": mom,
                "TARGET_VOL": target_vol,
                "BUFFER": buffer,

                **metricas
            }
        )

    if not mejores:

        print(
            "No hubo configuración válida."
        )

        continue


    ranking = pd.DataFrame(
        mejores
    )

    # ========================================================
    # SELECCIÓN DEL GANADOR
    # ========================================================

    ranking = (
        ranking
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


    ganador = (
        ranking.iloc[0]
    )


    print(
        f"Ganador: "
        f"SMA "
        f"{int(ganador['FAST'])}/"
        f"{int(ganador['SLOW'])}"
        f" | MOM "
        f"{int(ganador['MOM'])}"
        f" | VOL "
        f"{ganador['TARGET_VOL']:.0%}"
        f" | BUFFER "
        f"{ganador['BUFFER']:.0%}"
    )


    # ========================================================
    # PROBAR EL AÑO SIGUIENTE
    # ========================================================

    estrategia_ganadora = construir_estrategia(

        datos,

        int(
            ganador["FAST"]
        ),

        int(
            ganador["SLOW"]
        ),

        int(
            ganador["MOM"]
        ),

        float(
            ganador["TARGET_VOL"]
        ),

        float(
            ganador["BUFFER"]
        )
    )


    test = estrategia_ganadora[
        estrategia_ganadora.index.year
        ==
        anio_test
    ].copy()


    test = test.dropna(
        subset=[
            "RETORNO_MERCADO"
        ]
    )


    if test.empty:
        continue


    # ========================================================
    # CORREGIR COSTO EN CAMBIO DE AÑO
    # ========================================================

    posicion_primera = (
        test["POSICION"]
        .iloc[0]
    )


    cambio_inicial = abs(
        posicion_primera
        -
        posicion_anterior_real
    )


    test.loc[
        test.index[0],
        "CAMBIO_POSICION"
    ] = cambio_inicial


    test.loc[
        test.index[0],
        "COSTO"
    ] = (
        cambio_inicial
        *
        COSTO_TRANSACCION
    )


    test.loc[
        test.index[0],
        "RETORNO_NETO"
    ] = (
        test.loc[
            test.index[0],
            "RETORNO_MERCADO"
        ]
        *
        posicion_primera
        -
        test.loc[
            test.index[0],
            "COSTO"
        ]
    )


    posicion_anterior_real = (
        test["POSICION"]
        .iloc[-1]
    )


    # ========================================================
    # MÉTRICAS DEL AÑO
    # ========================================================

    metricas_test = evaluar(
        test
    )


    retorno_bh = (
        (
            1
            +
            test["RETORNO_MERCADO"]
        ).prod()
        -
        1
    )


    resultado = {

        "AÑO":
            anio_test,

        "FAST":
            int(
                ganador["FAST"]
            ),

        "SLOW":
            int(
                ganador["SLOW"]
            ),

        "MOM":
            int(
                ganador["MOM"]
            ),

        "TARGET_VOL":
            float(
                ganador["TARGET_VOL"]
            ),

        "BUFFER":
            float(
                ganador["BUFFER"]
            ),

        "CAGR_TRAIN":
            ganador["CAGR"],

        "SHARPE_TRAIN":
            ganador["Sharpe"],

        "BOT_AÑO":
            (
                (
                    1
                    +
                    test["RETORNO_NETO"]
                ).prod()
                -
                1
            ),

        "BUY_HOLD_AÑO":
            retorno_bh,

        "DD_BOT":
            metricas_test["MaxDD"],

        "SHARPE_BOT":
            metricas_test["Sharpe"],

        "EXPOSICION":
            metricas_test["Exposicion"]
    }


    resultados_anuales.append(
        resultado
    )


    segmentos_oos.append(
        test
    )


# ============================================================
# UNIR TODO EL OUT-OF-SAMPLE
# ============================================================

if not segmentos_oos:

    raise SystemExit(
        "No se generaron resultados."
    )


oos = pd.concat(
    segmentos_oos
).sort_index()


# ============================================================
# CURVAS DE CAPITAL
# ============================================================

oos["CAPITAL_BOT"] = (

    CAPITAL_INICIAL

    *

    (
        1
        +
        oos["RETORNO_NETO"]
    ).cumprod()
)


oos["CAPITAL_BUY_HOLD"] = (

    CAPITAL_INICIAL

    *

    (
        1
        +
        oos["RETORNO_MERCADO"]
    ).cumprod()
)


# ============================================================
# MÉTRICAS FINALES
# ============================================================

r_bot = (
    oos["RETORNO_NETO"]
)

r_bh = (
    oos["RETORNO_MERCADO"]
)


capital_bot = (
    oos["CAPITAL_BOT"]
    .iloc[-1]
)

capital_bh = (
    oos["CAPITAL_BUY_HOLD"]
    .iloc[-1]
)


rent_bot = (
    capital_bot
    /
    CAPITAL_INICIAL
    -
    1
)

rent_bh = (
    capital_bh
    /
    CAPITAL_INICIAL
    -
    1
)


cagr_bot = cagr(
    r_bot
)

cagr_bh = cagr(
    r_bh
)


dd_bot = max_drawdown(
    r_bot
)

dd_bh = max_drawdown(
    r_bh
)


sharpe_bot = sharpe(
    r_bot
)

sharpe_bh = sharpe(
    r_bh
)


exposicion = (
    oos["POSICION"]
    .mean()
)


# ============================================================
# RESULTADOS POR AÑO
# ============================================================

df_resultados = pd.DataFrame(
    resultados_anuales
)


print("\n")
print("=" * 60)
print("WALK-FORWARD V2 COMPLETADO")
print("=" * 60)


print(
    f"Periodo fuera de muestra: "
    f"{oos.index[0].date()} "
    f"a "
    f"{oos.index[-1].date()}"
)


print("\n--- BOT -----------------------------------")

print(
    f"Capital final: "
    f"${capital_bot:,.2f}"
)

print(
    f"Rentabilidad total: "
    f"{rent_bot * 100:.2f}%"
)

print(
    f"CAGR: "
    f"{cagr_bot * 100:.2f}%"
)

print(
    f"Max Drawdown: "
    f"{dd_bot * 100:.2f}%"
)

print(
    f"Sharpe: "
    f"{sharpe_bot:.2f}"
)

print(
    f"Exposición media: "
    f"{exposicion * 100:.2f}%"
)


print("\n--- BUY & HOLD ----------------------------")

print(
    f"Capital final: "
    f"${capital_bh:,.2f}"
)

print(
    f"Rentabilidad total: "
    f"{rent_bh * 100:.2f}%"
)

print(
    f"CAGR: "
    f"{cagr_bh * 100:.2f}%"
)

print(
    f"Max Drawdown: "
    f"{dd_bh * 100:.2f}%"
)

print(
    f"Sharpe: "
    f"{sharpe_bh:.2f}"
)


# ============================================================
# TABLA ANUAL
# ============================================================

tabla = df_resultados.copy()


for columna in [
    "CAGR_TRAIN",
    "BOT_AÑO",
    "BUY_HOLD_AÑO",
    "DD_BOT",
    "EXPOSICION"
]:

    tabla[columna] *= 100


print("\n")
print("=" * 60)
print("RESULTADOS POR AÑO")
print("=" * 60)


print(
    tabla[
        [
            "AÑO",
            "FAST",
            "SLOW",
            "MOM",
            "TARGET_VOL",
            "BUFFER",
            "BOT_AÑO",
            "BUY_HOLD_AÑO",
            "DD_BOT",
            "SHARPE_BOT",
            "EXPOSICION"
        ]
    ].to_string(
        index=False,
        formatters={

            "TARGET_VOL":
                "{:.0%}".format,

            "BUFFER":
                "{:.0%}".format,

            "BOT_AÑO":
                "{:.2f}%".format,

            "BUY_HOLD_AÑO":
                "{:.2f}%".format,

            "DD_BOT":
                "{:.2f}%".format,

            "SHARPE_BOT":
                "{:.2f}".format,

            "EXPOSICION":
                "{:.2f}%".format
        }
    )
)


# ============================================================
# GUARDAR ARCHIVOS
# ============================================================

df_resultados.to_csv(
    "walk_forward_v2_anual.csv",
    index=False
)


oos.to_csv(
    "walk_forward_v2_datos.csv"
)


print("\nGuardados:")

print(
    "walk_forward_v2_anual.csv"
)

print(
    "walk_forward_v2_datos.csv"
)


# ============================================================
# GRÁFICA
# ============================================================

if MOSTRAR_GRAFICA:

    plt.figure(
        figsize=(12, 6)
    )

    plt.plot(
        oos.index,
        oos["CAPITAL_BOT"],
        label="Bot V2"
    )

    plt.plot(
        oos.index,
        oos["CAPITAL_BUY_HOLD"],
        label="Buy & Hold"
    )

    plt.title(
        f"{TICKER} - Walk Forward V2"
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