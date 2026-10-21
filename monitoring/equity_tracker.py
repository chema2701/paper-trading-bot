import csv
from pathlib import Path
from functools import wraps

from execution.accounting_lock import (
    contexto_datos, exigir_ciclo, exigir_derivado, identidad_datos, ContextoContableError,
)

import pandas as pd

from data.market_data import obtener_datos






def _persistir_equity(funcion):
    @wraps(funcion)
    def protegido(*args, **kwargs):
        from execution.ledger import Libro
        if funcion.__name__ == "registrar_equity":
            _exigir_rutas_equity()
            cartera = kwargs.get("cartera", args[4] if len(args)>4 else None)
            exigir_derivado(LOGS_DIR / "paper_portfolio.json", cartera)
        with contexto_datos(LOGS_DIR):
            _exigir_rutas_equity()
            libro = Libro(LOGS_DIR)
            if funcion.__name__ == "registrar_equity":
                actual = libro.leer_estado(proyectar=False)
                ticker = kwargs.get("ticker", args[0] if args else None)
                if cartera["cash"] != actual["cash"] or cartera["acciones"] != actual["posiciones"].get(ticker, 0):
                    raise ContextoContableError("La valoración quedó obsoleta respecto a SQLite; vuelva a cargar y valorar.")
            libro.asegurar_proyecciones()
            result = funcion(*args, **kwargs)
            libro.adoptar_equity_derivado()
            return result
    return protegido


def _leer_equity(funcion):
    @wraps(funcion)
    def protegido(*args, **kwargs):
        from execution.ledger import Libro
        with contexto_datos(LOGS_DIR):
            _exigir_rutas_equity()
            Libro(LOGS_DIR).asegurar_proyecciones()
            return funcion(*args, **kwargs)
    return protegido


def _exigir_rutas_equity():
    exigir_ciclo(LOGS_DIR)
    for ruta in (HISTORIAL_PATH, TRADES_PATH, CASH_INTEREST_PATH):
        if identidad_datos(ruta.resolve().parent) != identidad_datos(LOGS_DIR):
            raise ContextoContableError("Equity debe compartir el directorio contable protegido.")


def _backfill_protegido(funcion):
    @wraps(funcion)
    def protegido(*args, **kwargs):
        with contexto_datos(LOGS_DIR):
            _exigir_rutas_equity()
            return funcion(*args, **kwargs)
    return protegido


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
# COLUMNAS
# ============================================================

COLUMNAS = [
    "fecha",
    "timestamp",
    "ticker",
    "precio",
    "fuente_precio",
    "cash",
    "acciones",
    "valor_posicion",
    "patrimonio",
    "exposicion_actual",
    "regimen",
    "exposicion_objetivo"
]


# ============================================================
# CARGAR TRADES PARA BACKFILL
# ============================================================

@_leer_equity
def cargar_trades_backfill():

    if not TRADES_PATH.exists():

        return pd.DataFrame()


    df = pd.read_csv(
        TRADES_PATH
    )


    if df.empty:

        return df


    columnas_necesarias = [
        "fecha",
        "cash_final",
        "acciones_finales"
    ]


    faltantes = [

        columna

        for columna in columnas_necesarias

        if columna not in df.columns
    ]


    if faltantes:

        return pd.DataFrame()


    df[
        "cash_final"
    ] = pd.to_numeric(
        df[
            "cash_final"
        ],
        errors="coerce"
    )


    df[
        "acciones_finales"
    ] = pd.to_numeric(
        df[
            "acciones_finales"
        ],
        errors="coerce"
    )


    df[
        "fecha_dia"
    ] = pd.to_datetime(
        df[
            "fecha"
        ],
        errors="coerce"
    ).dt.date


    df = df.dropna(
        subset=[
            "fecha_dia",
            "cash_final",
            "acciones_finales"
        ]
    )


    return df


# ============================================================
# CARGAR INTERESES PARA BACKFILL
# ============================================================

@_leer_equity
def cargar_intereses_backfill():

    if not CASH_INTEREST_PATH.exists():

        return pd.DataFrame()


    df = pd.read_csv(
        CASH_INTEREST_PATH
    )


    if df.empty:

        return df


    columnas_necesarias = [
        "fecha",
        "cash_final"
    ]


    faltantes = [

        columna

        for columna in columnas_necesarias

        if columna not in df.columns
    ]


    if faltantes:

        return pd.DataFrame()


    df[
        "cash_final"
    ] = pd.to_numeric(
        df[
            "cash_final"
        ],
        errors="coerce"
    )


    df[
        "fecha_dia"
    ] = pd.to_datetime(
        df[
            "fecha"
        ],
        errors="coerce"
    ).dt.date


    df = df.dropna(
        subset=[
            "fecha_dia",
            "cash_final"
        ]
    )


    return df


# ============================================================
# RECONSTRUIR SESIONES FALTANTES
# ============================================================

@_persistir_equity
@_backfill_protegido
def rellenar_equity_faltante(
    ticker
):

    # Si todavía no existe historial,
    # no tenemos un punto de partida fiable.
    if not HISTORIAL_PATH.exists():

        return 0


    historial = pd.read_csv(
        HISTORIAL_PATH
    )


    if historial.empty:

        return 0


    columnas_necesarias = [
        "fecha",
        "cash",
        "acciones",
        "regimen",
        "exposicion_objetivo"
    ]


    faltantes = [

        columna

        for columna in columnas_necesarias

        if columna not in historial.columns
    ]


    if faltantes:

        return 0


    historial[
        "_fecha"
    ] = pd.to_datetime(
        historial[
            "fecha"
        ],
        errors="coerce"
    )


    historial[
        "cash"
    ] = pd.to_numeric(
        historial[
            "cash"
        ],
        errors="coerce"
    )


    historial[
        "acciones"
    ] = pd.to_numeric(
        historial[
            "acciones"
        ],
        errors="coerce"
    )


    historial[
        "exposicion_objetivo"
    ] = pd.to_numeric(
        historial[
            "exposicion_objetivo"
        ],
        errors="coerce"
    )


    historial = historial.dropna(
        subset=[
            "_fecha",
            "cash",
            "acciones"
        ]
    )


    if historial.empty:

        return 0


    historial = (
        historial
        .sort_values(
            "_fecha"
        )
        .reset_index(
            drop=True
        )
    )


    fecha_inicio = (
        historial[
            "_fecha"
        ].iloc[0].date()
    )


    fechas_existentes = set(
        historial[
            "_fecha"
        ].dt.date
    )


    # ========================================================
    # SESIONES COMPLETAS DE SPY
    # ========================================================

    datos = obtener_datos(
        ticker
    )


    if datos.empty:

        return 0


    cierres = {}


    for indice, fila in datos.iterrows():

        fecha = (
            indice.date()
        )


        if fecha < fecha_inicio:
            continue


        cierres[
            fecha
        ] = float(
            fila[
                "Close"
            ]
        )


    if not cierres:

        return 0


    ultima_sesion_completa = max(
        cierres.keys()
    )


    sesiones = sorted(
        fecha

        for fecha in cierres.keys()

        if (
            fecha_inicio
            <= fecha
            <= ultima_sesion_completa
        )
    )


    fechas_faltantes = [

        fecha

        for fecha in sesiones

        if fecha not in fechas_existentes
    ]


    if not fechas_faltantes:

        return 0


    # ========================================================
    # LOGS AUXILIARES
    # ========================================================

    trades = cargar_trades_backfill()

    intereses = cargar_intereses_backfill()


    # ========================================================
    # ESTADO BASE
    #
    # Partimos del primer snapshot real existente.
    # ========================================================

    primera_fila = (
        historial.iloc[0]
    )


    cash_actual = float(
        primera_fila[
            "cash"
        ]
    )


    acciones_actuales = float(
        primera_fila[
            "acciones"
        ]
    )


    regimen_actual = str(
        primera_fila[
            "regimen"
        ]
    )


    exposicion_objetivo_actual = (
        primera_fila[
            "exposicion_objetivo"
        ]
    )


    if pd.isna(
        exposicion_objetivo_actual
    ):

        exposicion_objetivo_actual = None

    else:

        exposicion_objetivo_actual = float(
            exposicion_objetivo_actual
        )


    nuevas_filas = []


    # ========================================================
    # RECORRER TODAS LAS SESIONES
    # ========================================================

    for fecha in sesiones:

        # El primer día ya es nuestro estado base.
        if fecha == fecha_inicio:
            continue


        # ====================================================
        # SI YA EXISTE UN SNAPSHOT REAL
        #
        # Lo usamos como autoridad y reiniciamos
        # nuestro estado desde ahí.
        # ====================================================

        if fecha in fechas_existentes:

            fila_existente = historial[
                historial[
                    "_fecha"
                ].dt.date
                ==
                fecha
            ].iloc[-1]


            cash_actual = float(
                fila_existente[
                    "cash"
                ]
            )


            acciones_actuales = float(
                fila_existente[
                    "acciones"
                ]
            )


            regimen_actual = str(
                fila_existente[
                    "regimen"
                ]
            )


            valor_objetivo = (
                fila_existente[
                    "exposicion_objetivo"
                ]
            )


            if not pd.isna(
                valor_objetivo
            ):

                exposicion_objetivo_actual = float(
                    valor_objetivo
                )


            continue


        # ====================================================
        # 1. APLICAR INTERÉS DE CASH DEL DÍA
        #
        # En main.py el interés ocurre antes que una operación.
        # ====================================================

        if not intereses.empty:

            interes_dia = intereses[
                intereses[
                    "fecha_dia"
                ]
                ==
                fecha
            ]


            if not interes_dia.empty:

                cash_actual = float(
                    interes_dia.iloc[-1][
                        "cash_final"
                    ]
                )


        # ====================================================
        # 2. APLICAR TRADES DEL DÍA
        #
        # Si hubo operación, el cash_final y las acciones_finales
        # del trade pasan a ser el estado definitivo.
        # ====================================================

        if not trades.empty:

            trades_dia = trades[
                trades[
                    "fecha_dia"
                ]
                ==
                fecha
            ]


            if not trades_dia.empty:

                for _, trade in trades_dia.iterrows():

                    cash_actual = float(
                        trade[
                            "cash_final"
                        ]
                    )


                    acciones_actuales = float(
                        trade[
                            "acciones_finales"
                        ]
                    )


        # ====================================================
        # PRECIO DE CIERRE
        # ====================================================

        precio = float(
            cierres[
                fecha
            ]
        )


        valor_posicion = (
            acciones_actuales
            *
            precio
        )


        patrimonio = (
            cash_actual
            +
            valor_posicion
        )


        exposicion_actual = (
            valor_posicion
            /
            patrimonio

            if patrimonio > 0

            else 0.0
        )


        timestamp_backfill = (
            pd.Timestamp(
                fecha
            )
            .tz_localize(
                "America/New_York"
            )
            +
            pd.Timedelta(
                hours=16
            )
        )


        nuevas_filas.append(
            {

                "fecha":
                    fecha.isoformat(),

                "timestamp":
                    str(
                        timestamp_backfill
                    ),

                "ticker":
                    ticker,

                "precio":
                    precio,

                "fuente_precio":
                    "CIERRE BACKFILL",

                "cash":
                    cash_actual,

                "acciones":
                    acciones_actuales,

                "valor_posicion":
                    valor_posicion,

                "patrimonio":
                    patrimonio,

                "exposicion_actual":
                    exposicion_actual,

                # Conservamos la última señal conocida.
                # Las métricas de rendimiento no dependen
                # de estas dos columnas.
                "regimen":
                    regimen_actual,

                "exposicion_objetivo":
                    exposicion_objetivo_actual
            }
        )


    # ========================================================
    # GUARDAR BACKFILL
    # ========================================================

    if not nuevas_filas:

        return 0


    historial = historial.drop(
        columns=[
            "_fecha"
        ]
    )


    historial = pd.concat(
        [
            historial,
            pd.DataFrame(
                nuevas_filas
            )
        ],
        ignore_index=True
    )


    historial[
        "_orden_fecha"
    ] = pd.to_datetime(
        historial[
            "fecha"
        ],
        errors="coerce"
    )


    historial = (
        historial
        .sort_values(
            "_orden_fecha"
        )
        .drop(
            columns=[
                "_orden_fecha"
            ]
        )
        .reset_index(
            drop=True
        )
    )


    # Protección por si algo intentara meter
    # dos snapshots de la misma fecha.
    historial = (
        historial
        .drop_duplicates(
            subset=[
                "fecha"
            ],
            keep="last"
        )
        .reset_index(
            drop=True
        )
    )


    historial.to_csv(
        HISTORIAL_PATH,
        index=False,
        encoding="utf-8"
    )


    return len(
        nuevas_filas
    )


# ============================================================
# GUARDAR SNAPSHOT
# ============================================================

@_persistir_equity
def registrar_equity(
    ticker,
    precio,
    fuente_precio,
    timestamp,
    cartera,
    regimen,
    exposicion_objetivo
):

    _exigir_rutas_equity()
    exigir_derivado(LOGS_DIR / "paper_portfolio.json", cartera)
    LOGS_DIR.mkdir(
        parents=True,
        exist_ok=True
    )


    # ========================================================
    # PRIMERO RECUPERAR SESIONES FALTANTES
    #
    # Si falla Yahoo o algún archivo auxiliar, NO queremos
    # impedir que el snapshot actual se guarde.
    # ========================================================

    try:

        sesiones_recuperadas = (
            rellenar_equity_faltante(
                ticker
            )
        )


        if sesiones_recuperadas > 0:

            print(
                f"\nBackfill equity: "
                f"{sesiones_recuperadas} "
                f"sesión(es) recuperada(s)."
            )


    except Exception as error:

        print(
            f"\nAviso: no se pudo completar "
            f"el backfill de equity."
        )

        print(
            f"Motivo: {error}"
        )


    # ========================================================
    # SNAPSHOT ACTUAL
    # ========================================================

    timestamp = pd.Timestamp(
        timestamp
    )


    fecha = (
        timestamp.date().isoformat()
    )


    nueva_fila = {

        "fecha":
            fecha,

        "timestamp":
            str(
                timestamp
            ),

        "ticker":
            ticker,

        "precio":
            float(
                precio
            ),

        "fuente_precio":
            fuente_precio,

        "cash":
            float(
                cartera[
                    "cash"
                ]
            ),

        "acciones":
            float(
                cartera[
                    "acciones"
                ]
            ),

        "valor_posicion":
            float(
                cartera[
                    "valor_posicion"
                ]
            ),

        "patrimonio":
            float(
                cartera[
                    "patrimonio"
                ]
            ),

        "exposicion_actual":
            float(
                cartera[
                    "exposicion"
                ]
            ),

        "regimen":
            regimen,

        "exposicion_objetivo":
            float(
                exposicion_objetivo
            )
    }


    # ========================================================
    # SI TODAVÍA NO EXISTE
    # ========================================================

    if not HISTORIAL_PATH.exists():

        with open(
            HISTORIAL_PATH,
            "w",
            newline="",
            encoding="utf-8"
        ) as archivo:

            writer = csv.DictWriter(
                archivo,
                fieldnames=COLUMNAS
            )


            writer.writeheader()


            writer.writerow(
                nueva_fila
            )


        return


    # ========================================================
    # ACTUALIZAR EL MISMO DÍA
    # ========================================================

    df = pd.read_csv(
        HISTORIAL_PATH
    )


    misma_fecha = (
        df[
            "fecha"
        ].astype(str)
        ==
        fecha
    )


    if misma_fecha.any():

        indice = (
            df[
                misma_fecha
            ].index[-1]
        )


        for columna, valor in nueva_fila.items():

            df.loc[
                indice,
                columna
            ] = valor


    else:

        df = pd.concat(
            [
                df,

                pd.DataFrame(
                    [
                        nueva_fila
                    ]
                )
            ],
            ignore_index=True
        )


    # ========================================================
    # ORDENAR Y GUARDAR
    # ========================================================

    df[
        "_orden_fecha"
    ] = pd.to_datetime(
        df[
            "fecha"
        ],
        errors="coerce"
    )


    df = (
        df
        .sort_values(
            "_orden_fecha"
        )
        .drop(
            columns=[
                "_orden_fecha"
            ]
        )
        .reset_index(
            drop=True
        )
    )


    df.to_csv(
        HISTORIAL_PATH,
        index=False,
        encoding="utf-8"
    )
