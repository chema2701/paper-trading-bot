

def _lectura_autoritativa(funcion):
    from functools import wraps
    @wraps(funcion)
    def protegido(*args, **kwargs):
        from execution.accounting_lock import contexto_datos, identidad_datos, ContextoContableError
        from execution.ledger import Libro
        with contexto_datos(LOGS_DIR):
            for ruta in (HISTORIAL_PATH, TRADES_PATH, CASH_INTEREST_PATH):
                if identidad_datos(ruta.resolve().parent) != identidad_datos(LOGS_DIR):
                    raise ContextoContableError("Los reportes deben leer el mismo directorio contable protegido.")
            Libro(LOGS_DIR).asegurar_proyecciones()
            return funcion(*args, **kwargs)
    return protegido


from pathlib import Path
import math

import pandas as pd


# ============================================================
# RUTAS
# ============================================================

BASE_DIR = Path(
    __file__
).resolve().parent.parent

LOGS_DIR = (
    BASE_DIR
    / "logs"
)

HISTORIAL_PATH = (
    LOGS_DIR
    / "equity_history.csv"
)

TRADES_PATH = (
    LOGS_DIR
    / "paper_trades.csv"
)

CASH_INTEREST_PATH = (
    LOGS_DIR
    / "cash_interest.csv"
)


# ============================================================
# CONFIGURACIÓN
# ============================================================

CAPITAL_INICIAL_DEFAULT = 10000.00

DIAS_TRADING_ANIO = 252

MIN_REGISTROS_RIESGO = 3


# ============================================================
# CARGAR HISTORIAL DE EQUITY
# ============================================================

@_lectura_autoritativa
def cargar_historial_equity():

    if not HISTORIAL_PATH.exists():

        raise ValueError(
            "No existe equity_history.csv."
        )


    df = pd.read_csv(
        HISTORIAL_PATH
    )


    if df.empty:

        raise ValueError(
            "equity_history.csv está vacío."
        )


    columnas_necesarias = [
        "fecha",
        "timestamp",
        "precio",
        "patrimonio"
    ]


    faltantes = [

        columna

        for columna in columnas_necesarias

        if columna not in df.columns
    ]


    if faltantes:

        raise ValueError(
            f"Faltan columnas en equity_history.csv: "
            f"{faltantes}"
        )


    df[
        "precio"
    ] = pd.to_numeric(
        df[
            "precio"
        ],
        errors="coerce"
    )


    df[
        "patrimonio"
    ] = pd.to_numeric(
        df[
            "patrimonio"
        ],
        errors="coerce"
    )


    df[
    "timestamp"
] = pd.to_datetime(
    df[
        "timestamp"
    ],
    format="mixed",
    errors="coerce",
    utc=True
)


    df = df.dropna(
        subset=[
            "precio",
            "patrimonio",
            "timestamp"
        ]
    )


    if df.empty:

        raise ValueError(
            "No hay registros válidos en equity_history.csv."
        )


    df = (
        df
        .sort_values(
            "timestamp"
        )
        .reset_index(
            drop=True
        )
    )


    return df


# ============================================================
# CARGAR HISTORIAL DE TRADES
# ============================================================

@_lectura_autoritativa
def cargar_historial_trades():

    columnas = [
        "fecha",
        "ticker",
        "accion",
        "cantidad",
        "precio",
        "costo",
        "cash_final",
        "acciones_finales"
    ]


    if not TRADES_PATH.exists():

        return pd.DataFrame(
            columns=columnas
        )


    df = pd.read_csv(
        TRADES_PATH
    )


    if df.empty:

        return pd.DataFrame(
            columns=columnas
        )


    faltantes = [

        columna

        for columna in columnas

        if columna not in df.columns
    ]


    if faltantes:

        raise ValueError(
            f"Faltan columnas en paper_trades.csv: "
            f"{faltantes}"
        )


    columnas_numericas = [
        "cantidad",
        "precio",
        "costo",
        "cash_final",
        "acciones_finales"
    ]


    for columna in columnas_numericas:

        df[
            columna
        ] = pd.to_numeric(
            df[
                columna
            ],
            errors="coerce"
        )


    df = df.dropna(
        subset=[
            "cantidad",
            "precio",
            "costo"
        ]
    )


    df[
        "accion"
    ] = (
        df[
            "accion"
        ]
        .astype(str)
        .str.upper()
        .str.strip()
    )


    df = df.reset_index(
        drop=True
    )


    return df


# ============================================================
# CARGAR HISTORIAL CASH / T-BILLS
# ============================================================

@_lectura_autoritativa
def cargar_historial_cash_interest():

    columnas = [
        "fecha",
        "fecha_tasa_usada",
        "tasa_irx",
        "tasa_diaria",
        "cash_anterior",
        "interes",
        "cash_final"
    ]


    if not CASH_INTEREST_PATH.exists():

        return pd.DataFrame(
            columns=columnas
        )


    df = pd.read_csv(
        CASH_INTEREST_PATH
    )


    if df.empty:

        return pd.DataFrame(
            columns=columnas
        )


    faltantes = [

        columna

        for columna in columnas

        if columna not in df.columns
    ]


    if faltantes:

        raise ValueError(
            f"Faltan columnas en cash_interest.csv: "
            f"{faltantes}"
        )


    columnas_numericas = [
        "tasa_irx",
        "tasa_diaria",
        "cash_anterior",
        "interes",
        "cash_final"
    ]


    for columna in columnas_numericas:

        df[
            columna
        ] = pd.to_numeric(
            df[
                columna
            ],
            errors="coerce"
        )


    df = df.dropna(
        subset=[
            "tasa_irx",
            "tasa_diaria",
            "interes"
        ]
    )


    df[
        "fecha"
    ] = pd.to_datetime(
        df[
            "fecha"
        ],
        errors="coerce"
    )


    df = df.dropna(
        subset=[
            "fecha"
        ]
    )


    df = (
        df
        .sort_values(
            "fecha"
        )
        .reset_index(
            drop=True
        )
    )


    return df


# ============================================================
# CALCULAR DRAWDOWN
# ============================================================

def calcular_drawdown(
    serie
):

    serie = pd.Series(
        serie,
        dtype=float
    )


    maximos = (
        serie
        .cummax()
    )


    drawdowns = (
        serie
        /
        maximos
        -
        1
    )


    return {

        "drawdown_actual":
            float(
                drawdowns.iloc[-1]
            ),

        "max_drawdown":
            float(
                drawdowns.min()
            ),

        "maximo_historico":
            float(
                maximos.iloc[-1]
            )
    }


# ============================================================
# MÉTRICAS DE RIESGO
# ============================================================

def calcular_metricas_riesgo(
    serie
):

    serie = pd.Series(
        serie,
        dtype=float
    )


    if len(
        serie
    ) < MIN_REGISTROS_RIESGO:

        return {

            "disponible":
                False,

            "numero_retornos":
                max(
                    len(serie) - 1,
                    0
                ),

            "rendimiento_medio_diario":
                None,

            "volatilidad_diaria":
                None,

            "volatilidad_anual":
                None,

            "sharpe":
                None
        }


    retornos = (
        serie
        .pct_change()
        .dropna()
    )


    if len(
        retornos
    ) < 2:

        return {

            "disponible":
                False,

            "numero_retornos":
                len(retornos),

            "rendimiento_medio_diario":
                None,

            "volatilidad_diaria":
                None,

            "volatilidad_anual":
                None,

            "sharpe":
                None
        }


    rendimiento_medio_diario = float(
        retornos.mean()
    )


    volatilidad_diaria = float(
        retornos.std(
            ddof=1
        )
    )


    volatilidad_anual = (
        volatilidad_diaria
        *
        math.sqrt(
            DIAS_TRADING_ANIO
        )
    )


    if volatilidad_diaria > 0:

        sharpe = (
            rendimiento_medio_diario
            /
            volatilidad_diaria
            *
            math.sqrt(
                DIAS_TRADING_ANIO
            )
        )

    else:

        sharpe = None


    return {

        "disponible":
            True,

        "numero_retornos":
            len(retornos),

        "rendimiento_medio_diario":
            rendimiento_medio_diario,

        "volatilidad_diaria":
            volatilidad_diaria,

        "volatilidad_anual":
            volatilidad_anual,

        "sharpe":
            sharpe
    }


# ============================================================
# MÉTRICAS DE OPERACIONES
# ============================================================

def calcular_metricas_operaciones():

    df = cargar_historial_trades()


    if df.empty:

        return {

            "numero_trades":
                0,

            "compras":
                0,

            "ventas":
                0,

            "volumen_compras":
                0.0,

            "volumen_ventas":
                0.0,

            "volumen_total":
                0.0,

            "costos_totales":
                0.0,

            "costo_promedio":
                0.0,

            "ultima_operacion":
                None
        }


    compras_df = df[
        df[
            "accion"
        ] == "COMPRAR"
    ]


    ventas_df = df[
        df[
            "accion"
        ] == "VENDER"
    ]


    volumen_compras = float(
        (
            compras_df[
                "cantidad"
            ]
            *
            compras_df[
                "precio"
            ]
        ).sum()
    )


    volumen_ventas = float(
        (
            ventas_df[
                "cantidad"
            ]
            *
            ventas_df[
                "precio"
            ]
        ).sum()
    )


    volumen_total = (
        volumen_compras
        +
        volumen_ventas
    )


    costos_totales = float(
        df[
            "costo"
        ].sum()
    )


    numero_trades = int(
        len(df)
    )


    if numero_trades > 0:

        costo_promedio = (
            costos_totales
            /
            numero_trades
        )

    else:

        costo_promedio = 0.0


    ultima = df.iloc[-1]


    ultima_operacion = {

        "fecha":
            str(
                ultima[
                    "fecha"
                ]
            ),

        "ticker":
            str(
                ultima[
                    "ticker"
                ]
            ),

        "accion":
            str(
                ultima[
                    "accion"
                ]
            ),

        "cantidad":
            float(
                ultima[
                    "cantidad"
                ]
            ),

        "precio":
            float(
                ultima[
                    "precio"
                ]
            ),

        "costo":
            float(
                ultima[
                    "costo"
                ]
            ),

        "cash_final":
            float(
                ultima[
                    "cash_final"
                ]
            ),

        "acciones_finales":
            float(
                ultima[
                    "acciones_finales"
                ]
            )
    }


    return {

        "numero_trades":
            numero_trades,

        "compras":
            int(
                len(
                    compras_df
                )
            ),

        "ventas":
            int(
                len(
                    ventas_df
                )
            ),

        "volumen_compras":
            volumen_compras,

        "volumen_ventas":
            volumen_ventas,

        "volumen_total":
            volumen_total,

        "costos_totales":
            costos_totales,

        "costo_promedio":
            costo_promedio,

        "ultima_operacion":
            ultima_operacion
    }


# ============================================================
# MÉTRICAS CASH / T-BILLS
# ============================================================

def calcular_metricas_cash_interest():

    df = cargar_historial_cash_interest()


    if df.empty:

        return {

            "dias_rendimiento":
                0,

            "interes_total":
                0.0,

            "interes_promedio":
                0.0,

            "ultima_fecha":
                None,

            "ultima_fecha_tasa_usada":
                None,

            "ultima_tasa_irx":
                None,

            "ultima_tasa_diaria":
                None,

            "ultimo_interes":
                0.0,

            "cash_anterior_ultimo":
                None,

            "cash_final_ultimo":
                None
        }


    interes_total = float(
        df[
            "interes"
        ].sum()
    )


    dias_rendimiento = int(
        len(df)
    )


    interes_promedio = (
        interes_total
        /
        dias_rendimiento
    )


    ultima = df.iloc[-1]


    return {

        "dias_rendimiento":
            dias_rendimiento,

        "interes_total":
            interes_total,

        "interes_promedio":
            interes_promedio,

        "ultima_fecha":
            ultima[
                "fecha"
            ].date().isoformat(),

        "ultima_fecha_tasa_usada":
            str(
                ultima[
                    "fecha_tasa_usada"
                ]
            ),

        "ultima_tasa_irx":
            float(
                ultima[
                    "tasa_irx"
                ]
            ),

        "ultima_tasa_diaria":
            float(
                ultima[
                    "tasa_diaria"
                ]
            ),

        "ultimo_interes":
            float(
                ultima[
                    "interes"
                ]
            ),

        "cash_anterior_ultimo":
            float(
                ultima[
                    "cash_anterior"
                ]
            ),

        "cash_final_ultimo":
            float(
                ultima[
                    "cash_final"
                ]
            )
    }


# ============================================================
# MÉTRICAS DEL BOT
# ============================================================

def calcular_metricas_bot(
    capital_inicial=CAPITAL_INICIAL_DEFAULT
):

    capital_inicial = float(
        capital_inicial
    )


    if capital_inicial <= 0:

        raise ValueError(
            "El capital inicial debe ser mayor que cero."
        )


    df = cargar_historial_equity()


    patrimonio_inicial_registrado = float(
        df[
            "patrimonio"
        ].iloc[0]
    )


    patrimonio_actual = float(
        df[
            "patrimonio"
        ].iloc[-1]
    )


    ganancia_perdida_total = (
        patrimonio_actual
        -
        capital_inicial
    )


    rendimiento_total = (
        patrimonio_actual
        /
        capital_inicial
        -
        1
    )


    ganancia_periodo = (
        patrimonio_actual
        -
        patrimonio_inicial_registrado
    )


    rendimiento_periodo = (
        patrimonio_actual
        /
        patrimonio_inicial_registrado
        -
        1
    )


    indice_bot = (
        df[
            "patrimonio"
        ]
        /
        patrimonio_inicial_registrado
        *
        100
    )


    equity_total = pd.concat(
        [
            pd.Series(
                [capital_inicial]
            ),

            df[
                "patrimonio"
            ].reset_index(
                drop=True
            )
        ],
        ignore_index=True
    )


    drawdown_total = calcular_drawdown(
        equity_total
    )


    drawdown_periodo = calcular_drawdown(
        indice_bot
    )


    riesgo = calcular_metricas_riesgo(
        df[
            "patrimonio"
        ]
    )


    return {

        "capital_inicial":
            capital_inicial,

        "patrimonio_inicial_registrado":
            patrimonio_inicial_registrado,

        "patrimonio_actual":
            patrimonio_actual,

        "ganancia_perdida_total":
            ganancia_perdida_total,

        "rendimiento_total":
            rendimiento_total,

        "ganancia_periodo":
            ganancia_periodo,

        "rendimiento_periodo":
            rendimiento_periodo,

        "indice_actual":
            float(
                indice_bot.iloc[-1]
            ),

        "maximo_historico":
            drawdown_total[
                "maximo_historico"
            ],

        "drawdown_actual":
            drawdown_total[
                "drawdown_actual"
            ],

        "max_drawdown":
            drawdown_total[
                "max_drawdown"
            ],

        "drawdown_periodo_actual":
            drawdown_periodo[
                "drawdown_actual"
            ],

        "max_drawdown_periodo":
            drawdown_periodo[
                "max_drawdown"
            ],

        "riesgo":
            riesgo,

        "numero_registros":
            int(
                len(df)
            ),

        "fecha_inicio":
            str(
                df[
                    "fecha"
                ].iloc[0]
            ),

        "fecha_actual":
            str(
                df[
                    "fecha"
                ].iloc[-1]
            )
    }


# ============================================================
# BENCHMARK BUY & HOLD SPY
# ============================================================

def calcular_benchmark_spy(
    valor_base
):

    valor_base = float(
        valor_base
    )


    if valor_base <= 0:

        raise ValueError(
            "El valor base debe ser mayor que cero."
        )


    df = cargar_historial_equity()


    precio_inicial = float(
        df[
            "precio"
        ].iloc[0]
    )


    precio_actual = float(
        df[
            "precio"
        ].iloc[-1]
    )


    rendimiento_periodo = (
        precio_actual
        /
        precio_inicial
        -
        1
    )


    indice_spy = (
        df[
            "precio"
        ]
        /
        precio_inicial
        *
        100
    )


    indice_actual = float(
        indice_spy.iloc[-1]
    )


    valor_actual = (
        valor_base
        *
        (
            1
            +
            rendimiento_periodo
        )
    )


    ganancia_periodo = (
        valor_actual
        -
        valor_base
    )


    drawdown = calcular_drawdown(
        indice_spy
    )


    riesgo = calcular_metricas_riesgo(
        df[
            "precio"
        ]
    )


    return {

        "valor_base":
            valor_base,

        "precio_inicial":
            precio_inicial,

        "precio_actual":
            precio_actual,

        "valor_actual":
            valor_actual,

        "ganancia_periodo":
            ganancia_periodo,

        "rendimiento_periodo":
            rendimiento_periodo,

        "indice_actual":
            indice_actual,

        "drawdown_actual":
            drawdown[
                "drawdown_actual"
            ],

        "max_drawdown":
            drawdown[
                "max_drawdown"
            ],

        "riesgo":
            riesgo,

        "fecha_inicio":
            str(
                df[
                    "fecha"
                ].iloc[0]
            ),

        "fecha_actual":
            str(
                df[
                    "fecha"
                ].iloc[-1]
            )
    }


# ============================================================
# COMPARACIÓN BOT VS SPY
# ============================================================

@_lectura_autoritativa
def calcular_comparacion(
    capital_inicial=CAPITAL_INICIAL_DEFAULT
):

    bot = calcular_metricas_bot(
        capital_inicial
    )


    spy = calcular_benchmark_spy(
        bot[
            "patrimonio_inicial_registrado"
        ]
    )


    operaciones = calcular_metricas_operaciones()


    cash_interest = calcular_metricas_cash_interest()


    diferencia_rendimiento = (
        bot[
            "rendimiento_periodo"
        ]
        -
        spy[
            "rendimiento_periodo"
        ]
    )


    diferencia_valor = (
        bot[
            "patrimonio_actual"
        ]
        -
        spy[
            "valor_actual"
        ]
    )


    return {

        "bot":
            bot,

        "benchmark":
            spy,

        "operaciones":
            operaciones,

        "cash_interest":
            cash_interest,

        "diferencia_rendimiento":
            diferencia_rendimiento,

        "diferencia_valor":
            diferencia_valor
    }


# ============================================================
# MOSTRAR MÉTRICAS DE RIESGO
# ============================================================

def mostrar_metricas_riesgo(
    nombre,
    riesgo
):

    print("\n")
    print("-" * 60)
    print(f"RIESGO - {nombre}")
    print("-" * 60)


    if not riesgo[
        "disponible"
    ]:

        print(
            "Volatilidad diaria: "
            "DATOS INSUFICIENTES"
        )

        print(
            "Volatilidad anual: "
            "DATOS INSUFICIENTES"
        )

        print(
            "Sharpe Ratio: "
            "DATOS INSUFICIENTES"
        )

        print(
            f"Retornos disponibles: "
            f"{riesgo['numero_retornos']}"
        )

        return


    print(
        f"Retorno medio diario: "
        f"{riesgo['rendimiento_medio_diario'] * 100:.4f}%"
    )


    print(
        f"Volatilidad diaria: "
        f"{riesgo['volatilidad_diaria'] * 100:.4f}%"
    )


    print(
        f"Volatilidad anualizada: "
        f"{riesgo['volatilidad_anual'] * 100:.2f}%"
    )


    if riesgo[
        "sharpe"
    ] is None:

        print(
            "Sharpe Ratio: "
            "NO DISPONIBLE"
        )

    else:

        print(
            f"Sharpe Ratio: "
            f"{riesgo['sharpe']:.3f}"
        )


# ============================================================
# MOSTRAR OPERACIONES
# ============================================================

def mostrar_operaciones(
    operaciones
):

    print("\n")
    print("=" * 60)
    print("OPERACIONES PAPER")
    print("=" * 60)


    print(
        f"Número de trades: "
        f"{operaciones['numero_trades']}"
    )


    print(
        f"Compras: "
        f"{operaciones['compras']}"
    )


    print(
        f"Ventas: "
        f"{operaciones['ventas']}"
    )


    print("\n")


    print(
        f"Volumen en compras: "
        f"${operaciones['volumen_compras']:,.2f}"
    )


    print(
        f"Volumen en ventas: "
        f"${operaciones['volumen_ventas']:,.2f}"
    )


    print(
        f"Volumen total operado: "
        f"${operaciones['volumen_total']:,.2f}"
    )


    print("\n")


    print(
        f"Costos totales: "
        f"${operaciones['costos_totales']:,.4f}"
    )


    print(
        f"Costo promedio por trade: "
        f"${operaciones['costo_promedio']:,.4f}"
    )


    ultima = operaciones[
        "ultima_operacion"
    ]


    if ultima is None:

        print("\n")

        print(
            "Todavía no hay operaciones registradas."
        )

        return


    print("\n")
    print("-" * 60)
    print("ÚLTIMA OPERACIÓN")
    print("-" * 60)


    print(
        f"Fecha: "
        f"{ultima['fecha']}"
    )


    print(
        f"Ticker: "
        f"{ultima['ticker']}"
    )


    print(
        f"Acción: "
        f"{ultima['accion']}"
    )


    print(
        f"Cantidad: "
        f"{ultima['cantidad']:.4f}"
    )


    print(
        f"Precio: "
        f"${ultima['precio']:,.2f}"
    )


    print(
        f"Costo: "
        f"${ultima['costo']:,.4f}"
    )


    print(
        f"Cash final: "
        f"${ultima['cash_final']:,.8f}"
    )


    print(
        f"Acciones finales: "
        f"{ultima['acciones_finales']:.4f}"
    )


# ============================================================
# MOSTRAR CASH / T-BILLS
# ============================================================

def mostrar_cash_interest(
    cash_interest
):

    print("\n")
    print("=" * 60)
    print("CASH / T-BILLS")
    print("=" * 60)


    print(
        f"Días con rendimiento: "
        f"{cash_interest['dias_rendimiento']}"
    )


    print(
        f"Interés total ganado: "
        f"${cash_interest['interes_total']:,.8f}"
    )


    print(
        f"Interés promedio diario: "
        f"${cash_interest['interes_promedio']:,.8f}"
    )


    if cash_interest[
        "ultima_fecha"
    ] is None:

        print("\n")

        print(
            "Todavía no hay rendimiento "
            "de cash registrado."
        )

        return


    print("\n")
    print("-" * 60)
    print("ÚLTIMO RENDIMIENTO")
    print("-" * 60)


    print(
        f"Fecha acreditada: "
        f"{cash_interest['ultima_fecha']}"
    )


    print(
        f"Fecha tasa usada: "
        f"{cash_interest['ultima_fecha_tasa_usada']}"
    )


    print(
        f"Tasa IRX: "
        f"{cash_interest['ultima_tasa_irx']:.4f}%"
    )


    print(
        f"Tasa diaria: "
        f"{cash_interest['ultima_tasa_diaria'] * 100:.6f}%"
    )


    print(
        f"Cash anterior: "
        f"${cash_interest['cash_anterior_ultimo']:,.8f}"
    )


    print(
        f"Interés: "
        f"${cash_interest['ultimo_interes']:,.8f}"
    )


    print(
        f"Cash final: "
        f"${cash_interest['cash_final_ultimo']:,.8f}"
    )


# ============================================================
# MOSTRAR REPORTE
# ============================================================

def mostrar_reporte(
    capital_inicial=CAPITAL_INICIAL_DEFAULT
):

    comparacion = calcular_comparacion(
        capital_inicial
    )


    bot = comparacion[
        "bot"
    ]


    spy = comparacion[
        "benchmark"
    ]


    operaciones = comparacion[
        "operaciones"
    ]


    cash_interest = comparacion[
        "cash_interest"
    ]


    print("\n")
    print("=" * 60)
    print("RENDIMIENTO PAPER TRADING")
    print("=" * 60)


    print(
        f"Periodo registrado: "
        f"{bot['fecha_inicio']} "
        f"→ "
        f"{bot['fecha_actual']}"
    )


    print(
        f"Registros: "
        f"{bot['numero_registros']}"
    )


    # ========================================================
    # BOT TOTAL
    # ========================================================

    print("\n")
    print("-" * 60)
    print("BOT - DESDE CAPITAL ORIGINAL")
    print("-" * 60)


    print(
        f"Capital inicial: "
        f"${bot['capital_inicial']:,.2f}"
    )


    print(
        f"Patrimonio actual: "
        f"${bot['patrimonio_actual']:,.2f}"
    )


    print(
        f"Ganancia / pérdida: "
        f"${bot['ganancia_perdida_total']:,.2f}"
    )


    print(
        f"Rendimiento total: "
        f"{bot['rendimiento_total'] * 100:.2f}%"
    )


    print(
        f"Máximo histórico: "
        f"${bot['maximo_historico']:,.2f}"
    )


    print(
        f"Drawdown actual: "
        f"{bot['drawdown_actual'] * 100:.2f}%"
    )


    print(
        f"Máximo drawdown: "
        f"{bot['max_drawdown'] * 100:.2f}%"
    )


    # ========================================================
    # BOT VS SPY
    # ========================================================

    print("\n")
    print("=" * 60)
    print("BOT VS BUY & HOLD SPY")
    print("=" * 60)


    print(
        f"Valor base común: "
        f"${bot['patrimonio_inicial_registrado']:,.2f}"
    )


    print("\n")
    print("-" * 60)
    print("BOT")
    print("-" * 60)


    print(
        f"Valor actual: "
        f"${bot['patrimonio_actual']:,.2f}"
    )


    print(
        f"Ganancia periodo: "
        f"${bot['ganancia_periodo']:,.2f}"
    )


    print(
        f"Rendimiento periodo: "
        f"{bot['rendimiento_periodo'] * 100:.4f}%"
    )


    print(
        f"Índice normalizado: "
        f"{bot['indice_actual']:.4f}"
    )


    print(
        f"Máximo drawdown periodo: "
        f"{bot['max_drawdown_periodo'] * 100:.4f}%"
    )


    print("\n")
    print("-" * 60)
    print("SPY")
    print("-" * 60)


    print(
        f"Precio inicial: "
        f"${spy['precio_inicial']:,.2f}"
    )


    print(
        f"Precio actual: "
        f"${spy['precio_actual']:,.2f}"
    )


    print(
        f"Valor actual equivalente: "
        f"${spy['valor_actual']:,.2f}"
    )


    print(
        f"Ganancia periodo: "
        f"${spy['ganancia_periodo']:,.2f}"
    )


    print(
        f"Rendimiento periodo: "
        f"{spy['rendimiento_periodo'] * 100:.4f}%"
    )


    print(
        f"Índice normalizado: "
        f"{spy['indice_actual']:.4f}"
    )


    print(
        f"Máximo drawdown periodo: "
        f"{spy['max_drawdown'] * 100:.4f}%"
    )


    # ========================================================
    # DIFERENCIA
    # ========================================================

    print("\n")
    print("-" * 60)
    print("DIFERENCIA BOT - SPY")
    print("-" * 60)


    print(
        f"Diferencia rendimiento: "
        f"{comparacion['diferencia_rendimiento'] * 100:+.4f} "
        f"puntos porcentuales"
    )


    print(
        f"Diferencia de valor: "
        f"${comparacion['diferencia_valor']:+,.2f}"
    )


    # ========================================================
    # RIESGO
    # ========================================================

    print("\n")
    print("=" * 60)
    print("MÉTRICAS DE RIESGO")
    print("=" * 60)


    mostrar_metricas_riesgo(
        "BOT",
        bot[
            "riesgo"
        ]
    )


    mostrar_metricas_riesgo(
        "SPY",
        spy[
            "riesgo"
        ]
    )


    # ========================================================
    # OPERACIONES
    # ========================================================

    mostrar_operaciones(
        operaciones
    )


    # ========================================================
    # CASH / T-BILLS
    # ========================================================

    mostrar_cash_interest(
        cash_interest
    )


    return comparacion
