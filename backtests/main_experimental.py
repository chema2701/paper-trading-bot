import yfinance as yf
import pandas as pd
import matplotlib.pyplot as plt

# ==========================================
# CONFIGURACIÓN
# ==========================================

ticker = "SPY"
MOSTRAR_GRAFICA = False

# ==========================================
# DESCARGAR DATOS
# ==========================================

print(f"Descargando datos de {ticker}...")

datos = yf.download(
    ticker,
    period="6mo",
    interval="1d",
    auto_adjust=False,
    progress=False
)

# Comprobar que existan datos
if datos.empty:
    print("ERROR: No se pudieron descargar datos.")
    exit()

# yfinance puede devolver columnas multinivel
if isinstance(datos.columns, pd.MultiIndex):
    datos.columns = datos.columns.get_level_values(0)

# ==========================================
# USAR SOLO DÍAS COMPLETADOS
# ==========================================

# Hora/fecha del mercado de Nueva York
hoy_nueva_york = pd.Timestamp.now(
    tz="America/New_York"
).date()

# Si yfinance ya está mostrando la vela de hoy,
# la quitamos porque todavía puede estar incompleta
if datos.index[-1].date() == hoy_nueva_york:
    datos = datos.iloc[:-1]

# ==========================================
# INDICADORES
# ==========================================

# Media móvil de 20 días
datos["SMA_20"] = (
    datos["Close"]
    .rolling(window=20)
    .mean()
)

# Media móvil de 50 días
datos["SMA_50"] = (
    datos["Close"]
    .rolling(window=50)
    .mean()
)

# Promedio de volumen de 20 días
datos["VOL_20"] = (
    datos["Volume"]
    .rolling(window=20)
    .mean()
)

# ==========================================
# RSI DE 14 PERIODOS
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

# ==========================================
# COMPROBAR QUE HAYA SUFICIENTES DATOS
# ==========================================

datos_validos = datos.dropna(
    subset=[
        "SMA_20",
        "SMA_50",
        "VOL_20",
        "RSI_14"
    ]
)

if datos_validos.empty:
    print("ERROR: No hay suficientes datos para calcular los indicadores.")
    exit()

# ==========================================
# ÚLTIMO DÍA COMPLETO
# ==========================================

ultimo = datos_validos.iloc[-1]

precio_actual = ultimo["Close"]

sma20_actual = ultimo["SMA_20"]

sma50_actual = ultimo["SMA_50"]

rsi_actual = ultimo["RSI_14"]

volumen_actual = ultimo["Volume"]

volumen_promedio = ultimo["VOL_20"]

fecha_analizada = datos_validos.index[-1].date()

# ==========================================
# SISTEMA DE PUNTUACIÓN
# ==========================================

puntuacion = 0

razones = []

# ------------------------------------------
# TENDENCIA
# ------------------------------------------

if sma20_actual > sma50_actual:

    puntuacion += 1

    razones.append(
        "+1 Tendencia alcista"
    )

elif sma20_actual < sma50_actual:

    puntuacion -= 1

    razones.append(
        "-1 Tendencia bajista"
    )

else:

    razones.append(
        "0 Tendencia neutral"
    )

# ------------------------------------------
# RSI
# ------------------------------------------

if rsi_actual < 40:

    puntuacion += 1

    razones.append(
        "+1 RSI bajo"
    )

elif rsi_actual > 60:

    puntuacion -= 1

    razones.append(
        "-1 RSI alto"
    )

else:

    razones.append(
        "0 RSI neutral"
    )

# ------------------------------------------
# VOLUMEN
# ------------------------------------------

if volumen_actual > volumen_promedio:

    puntuacion += 1

    razones.append(
        "+1 Volumen superior al promedio"
    )

else:

    razones.append(
        "0 Volumen normal/bajo"
    )

# ==========================================
# DECISIÓN
# ==========================================

if puntuacion >= 2:

    senal = "BUY"

elif puntuacion <= -2:

    senal = "SELL"

else:

    senal = "HOLD"

# ==========================================
# ESTADO DEL RSI
# ==========================================

if rsi_actual < 30:

    estado_rsi = "SOBREVENTA"

elif rsi_actual > 70:

    estado_rsi = "SOBRECOMPRA"

else:

    estado_rsi = "NORMAL"

# ==========================================
# RESULTADO
# ==========================================

print("\n===================================")

print(
    f"ACTIVO: {ticker}"
)

print(
    f"FECHA ANALIZADA: {fecha_analizada}"
)

print(
    f"PRECIO: {precio_actual:.2f}"
)

print(
    f"SMA 20: {sma20_actual:.2f}"
)

print(
    f"SMA 50: {sma50_actual:.2f}"
)

print(
    f"RSI 14: {rsi_actual:.2f}"
)

print(
    f"ESTADO RSI: {estado_rsi}"
)

print(
    f"VOLUMEN ACTUAL: {volumen_actual:,.0f}"
)

print(
    f"VOLUMEN PROMEDIO 20D: {volumen_promedio:,.0f}"
)

print("\nRAZONES:")

for razon in razones:

    print(razon)

print("-----------------------------------")

print(
    f"PUNTUACIÓN: {puntuacion}"
)

print(
    f"SEÑAL DEL BOT: {senal}"
)

print("===================================")

# ==========================================
# GRÁFICA OPCIONAL
# ==========================================

if MOSTRAR_GRAFICA:

    plt.figure(
        figsize=(12, 6)
    )

    plt.plot(
        datos_validos.index,
        datos_validos["Close"],
        label="Precio"
    )

    plt.plot(
        datos_validos.index,
        datos_validos["SMA_20"],
        label="Media 20 días"
    )

    plt.plot(
        datos_validos.index,
        datos_validos["SMA_50"],
        label="Media 50 días"
    )

    plt.title(
        f"{ticker} - Precio y medias móviles"
    )

    plt.xlabel(
        "Fecha"
    )

    plt.ylabel(
        "Precio"
    )

    plt.legend()

    plt.grid()

    plt.show()