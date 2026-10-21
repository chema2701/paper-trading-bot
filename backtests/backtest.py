import yfinance as yf
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt

# ==========================================
# CONFIGURACIÓN
# ==========================================

ticker = "SPY"

CAPITAL_INICIAL = 10000

# 0.0005 = 0.05% por cambio de posición
COSTO_TRANSACCION = 0.0005

MOSTRAR_GRAFICA = True
GUARDAR_OPERACIONES = True

# ==========================================
# DESCARGAR DATOS
# ==========================================

print(f"Descargando 5 años de datos de {ticker}...")

datos = yf.download(
    ticker,
    period="5y",
    interval="1d",
    auto_adjust=False,
    progress=False
)

if datos.empty:
    print("ERROR: No se pudieron descargar datos.")
    exit()

if isinstance(datos.columns, pd.MultiIndex):
    datos.columns = datos.columns.get_level_values(0)

# ==========================================
# INDICADORES
# ==========================================

# SMA 20
datos["SMA_20"] = (
    datos["Close"]
    .rolling(window=20)
    .mean()
)

# SMA 50
datos["SMA_50"] = (
    datos["Close"]
    .rolling(window=50)
    .mean()
)

# Volumen promedio 20 días
datos["VOL_20"] = (
    datos["Volume"]
    .rolling(window=20)
    .mean()
)

# ==========================================
# RSI 14
# ==========================================

delta = datos["Close"].diff()

ganancias = delta.clip(lower=0)
perdidas = -delta.clip(upper=0)

media_ganancias = (
    ganancias
    .rolling(window=14)
    .mean()
)

media_perdidas = (
    perdidas
    .rolling(window=14)
    .mean()
)

rs = media_ganancias / media_perdidas

datos["RSI_14"] = (
    100 - (100 / (1 + rs))
)

# Quitar filas incompletas
datos = datos.dropna().copy()

# ==========================================
# PUNTUACIÓN
# ==========================================

datos["PUNTUACION"] = 0

# Tendencia alcista
datos.loc[
    datos["SMA_20"] > datos["SMA_50"],
    "PUNTUACION"
] += 1

# Tendencia bajista
datos.loc[
    datos["SMA_20"] < datos["SMA_50"],
    "PUNTUACION"
] -= 1

# RSI bajo
datos.loc[
    datos["RSI_14"] < 40,
    "PUNTUACION"
] += 1

# RSI alto
datos.loc[
    datos["RSI_14"] > 60,
    "PUNTUACION"
] -= 1

# Volumen alto
datos.loc[
    datos["Volume"] > datos["VOL_20"],
    "PUNTUACION"
] += 1

# ==========================================
# SEÑALES
# ==========================================

datos["SENAL"] = "HOLD"

datos.loc[
    datos["PUNTUACION"] >= 2,
    "SENAL"
] = "BUY"

datos.loc[
    datos["PUNTUACION"] <= -2,
    "SENAL"
] = "SELL"

# ==========================================
# CONSTRUIR POSICIÓN
# ==========================================

posicion_deseada = 0
posiciones_deseadas = []

for senal in datos["SENAL"]:

    if senal == "BUY":
        posicion_deseada = 1

    elif senal == "SELL":
        posicion_deseada = 0

    posiciones_deseadas.append(posicion_deseada)

datos["POSICION_DESEADA"] = posiciones_deseadas

# La decisión de hoy se aplica al siguiente día.
# Esto evita utilizar información futura.
datos["POSICION"] = (
    datos["POSICION_DESEADA"]
    .shift(1)
    .fillna(0)
)

# ==========================================
# RENDIMIENTOS
# ==========================================

datos["RETORNO_MERCADO"] = (
    datos["Close"]
    .pct_change()
    .fillna(0)
)

datos["RETORNO_ESTRATEGIA_BRUTO"] = (
    datos["RETORNO_MERCADO"]
    * datos["POSICION"]
)

# ==========================================
# COSTOS
# ==========================================

datos["CAMBIO_POSICION"] = (
    datos["POSICION"]
    .diff()
    .abs()
    .fillna(0)
)

datos["COSTO"] = (
    datos["CAMBIO_POSICION"]
    * COSTO_TRANSACCION
)

datos["RETORNO_NETO"] = (
    datos["RETORNO_ESTRATEGIA_BRUTO"]
    - datos["COSTO"]
)

# ==========================================
# CURVA DE CAPITAL
# ==========================================

datos["CAPITAL_BOT"] = (
    CAPITAL_INICIAL
    * (1 + datos["RETORNO_NETO"]).cumprod()
)

datos["CAPITAL_BUY_HOLD"] = (
    CAPITAL_INICIAL
    * (1 + datos["RETORNO_MERCADO"]).cumprod()
)

# ==========================================
# DRAWDOWN
# ==========================================

datos["MAX_CAPITAL"] = (
    datos["CAPITAL_BOT"]
    .cummax()
)

datos["DRAWDOWN"] = (
    datos["CAPITAL_BOT"]
    / datos["MAX_CAPITAL"]
    - 1
)

max_drawdown = datos["DRAWDOWN"].min()

# ==========================================
# REGISTRO DE OPERACIONES
# ==========================================

operaciones = []

en_posicion = False

fecha_entrada = None
precio_entrada = None

for i in range(1, len(datos)):

    posicion_anterior = datos["POSICION"].iloc[i - 1]
    posicion_actual = datos["POSICION"].iloc[i]

    # --------------------------------------
    # ENTRADA
    # --------------------------------------

    if posicion_anterior == 0 and posicion_actual == 1:

        # La posición empieza hoy,
        # pero la señal se generó al cierre anterior.
        fecha_entrada = datos.index[i - 1]
        precio_entrada = datos["Close"].iloc[i - 1]

        en_posicion = True

    # --------------------------------------
    # SALIDA
    # --------------------------------------

    elif (
        posicion_anterior == 1
        and posicion_actual == 0
        and en_posicion
    ):

        fecha_salida = datos.index[i - 1]
        precio_salida = datos["Close"].iloc[i - 1]

        retorno_bruto = (
            precio_salida / precio_entrada
            - 1
        )

        retorno_neto = (
            (
                precio_salida
                * (1 - COSTO_TRANSACCION)
            )
            /
            (
                precio_entrada
                * (1 + COSTO_TRANSACCION)
            )
            - 1
        )

        duracion = (
            fecha_salida
            - fecha_entrada
        ).days

        operaciones.append(
            {
                "Entrada": fecha_entrada.date(),
                "Salida": fecha_salida.date(),
                "Precio_Entrada": precio_entrada,
                "Precio_Salida": precio_salida,
                "Retorno_Bruto_%": retorno_bruto * 100,
                "Retorno_Neto_%": retorno_neto * 100,
                "Duracion_Dias": duracion
            }
        )

        en_posicion = False

# ==========================================
# SI QUEDA UNA OPERACIÓN ABIERTA
# ==========================================

if en_posicion:

    fecha_salida = datos.index[-1]
    precio_salida = datos["Close"].iloc[-1]

    retorno_bruto = (
        precio_salida / precio_entrada
        - 1
    )

    retorno_neto = (
        (
            precio_salida
            * (1 - COSTO_TRANSACCION)
        )
        /
        (
            precio_entrada
            * (1 + COSTO_TRANSACCION)
        )
        - 1
    )

    duracion = (
        fecha_salida
        - fecha_entrada
    ).days

    operaciones.append(
        {
            "Entrada": fecha_entrada.date(),
            "Salida": fecha_salida.date(),
            "Precio_Entrada": precio_entrada,
            "Precio_Salida": precio_salida,
            "Retorno_Bruto_%": retorno_bruto * 100,
            "Retorno_Neto_%": retorno_neto * 100,
            "Duracion_Dias": duracion
        }
    )

# Convertir a DataFrame
df_operaciones = pd.DataFrame(operaciones)

# ==========================================
# ESTADÍSTICAS DE OPERACIONES
# ==========================================

if not df_operaciones.empty:

    total_operaciones = len(df_operaciones)

    ganadoras = (
        df_operaciones["Retorno_Neto_%"] > 0
    ).sum()

    perdedoras = (
        df_operaciones["Retorno_Neto_%"] < 0
    ).sum()

    win_rate = (
        ganadoras
        / total_operaciones
        * 100
    )

    ganancias = df_operaciones[
        df_operaciones["Retorno_Neto_%"] > 0
    ]["Retorno_Neto_%"]

    perdidas = df_operaciones[
        df_operaciones["Retorno_Neto_%"] < 0
    ]["Retorno_Neto_%"]

    ganancia_media = (
        ganancias.mean()
        if not ganancias.empty
        else 0
    )

    perdida_media = (
        perdidas.mean()
        if not perdidas.empty
        else 0
    )

    mejor_operacion = (
        df_operaciones["Retorno_Neto_%"]
        .max()
    )

    peor_operacion = (
        df_operaciones["Retorno_Neto_%"]
        .min()
    )

    duracion_media = (
        df_operaciones["Duracion_Dias"]
        .mean()
    )

else:

    total_operaciones = 0
    ganadoras = 0
    perdedoras = 0
    win_rate = 0
    ganancia_media = 0
    perdida_media = 0
    mejor_operacion = 0
    peor_operacion = 0
    duracion_media = 0

# ==========================================
# SHARPE RATIO
# ==========================================

retornos = datos["RETORNO_NETO"]

desviacion_diaria = retornos.std()

if desviacion_diaria != 0:

    sharpe = (
        retornos.mean()
        / desviacion_diaria
        * np.sqrt(252)
    )

else:

    sharpe = 0

# ==========================================
# VOLATILIDAD ANUALIZADA
# ==========================================

volatilidad_anual = (
    retornos.std()
    * np.sqrt(252)
    * 100
)

# ==========================================
# RESULTADOS GENERALES
# ==========================================

capital_final = (
    datos["CAPITAL_BOT"]
    .iloc[-1]
)

capital_buy_hold = (
    datos["CAPITAL_BUY_HOLD"]
    .iloc[-1]
)

rentabilidad_bot = (
    capital_final
    / CAPITAL_INICIAL
    - 1
) * 100

rentabilidad_buy_hold = (
    capital_buy_hold
    / CAPITAL_INICIAL
    - 1
) * 100

# ==========================================
# EXPOSICIÓN
# ==========================================

exposicion = (
    datos["POSICION"].mean()
    * 100
)

# ==========================================
# MOSTRAR RESULTADOS
# ==========================================

print("\n==========================================")
print("BACKTEST COMPLETADO")
print("==========================================")

print(f"ACTIVO: {ticker}")

print(
    f"PERIODO: "
    f"{datos.index[0].date()} "
    f"a "
    f"{datos.index[-1].date()}"
)

print("\n--- CAPITAL --------------------------------")

print(
    f"CAPITAL INICIAL: "
    f"${CAPITAL_INICIAL:,.2f}"
)

print(
    f"CAPITAL FINAL BOT: "
    f"${capital_final:,.2f}"
)

print(
    f"RENTABILIDAD BOT: "
    f"{rentabilidad_bot:.2f}%"
)

print(
    f"CAPITAL BUY & HOLD: "
    f"${capital_buy_hold:,.2f}"
)

print(
    f"RENTABILIDAD BUY & HOLD: "
    f"{rentabilidad_buy_hold:.2f}%"
)

print("\n--- RIESGO ---------------------------------")

print(
    f"MÁXIMO DRAWDOWN: "
    f"{max_drawdown * 100:.2f}%"
)

print(
    f"SHARPE RATIO: "
    f"{sharpe:.2f}"
)

print(
    f"VOLATILIDAD ANUAL: "
    f"{volatilidad_anual:.2f}%"
)

print(
    f"TIEMPO INVERTIDO: "
    f"{exposicion:.2f}%"
)

print("\n--- OPERACIONES ----------------------------")

print(
    f"TOTAL OPERACIONES: "
    f"{total_operaciones}"
)

print(
    f"GANADORAS: "
    f"{ganadoras}"
)

print(
    f"PERDEDORAS: "
    f"{perdedoras}"
)

print(
    f"WIN RATE: "
    f"{win_rate:.2f}%"
)

print(
    f"GANANCIA MEDIA: "
    f"{ganancia_media:.2f}%"
)

print(
    f"PÉRDIDA MEDIA: "
    f"{perdida_media:.2f}%"
)

print(
    f"MEJOR OPERACIÓN: "
    f"{mejor_operacion:.2f}%"
)

print(
    f"PEOR OPERACIÓN: "
    f"{peor_operacion:.2f}%"
)

print(
    f"DURACIÓN MEDIA: "
    f"{duracion_media:.1f} días"
)

print("==========================================")

# ==========================================
# MOSTRAR OPERACIONES
# ==========================================

if not df_operaciones.empty:

    print("\nÚLTIMAS OPERACIONES:\n")

    print(
        df_operaciones
        .tail(10)
        .to_string(index=False)
    )

# ==========================================
# GUARDAR CSV
# ==========================================

if GUARDAR_OPERACIONES and not df_operaciones.empty:

    archivo = "operaciones_backtest.csv"

    df_operaciones.to_csv(
        archivo,
        index=False
    )

    print(
        f"\nOperaciones guardadas en: {archivo}"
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

    plt.title(
        f"{ticker} - Bot vs Buy & Hold"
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