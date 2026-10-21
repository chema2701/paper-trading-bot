import csv
import json
from contextlib import closing
import math

from pathlib import Path
from functools import wraps

from execution.accounting_lock import (
    contexto_datos, exigir_ciclo, exigir_estado, exigir_estado_cargado,
    _vincular_derivado, identidad_datos, ContextoContableError, ESPERA_DEFAULT,
)

from execution.state_store import (
    cargar_estado_estricto,
    guardar_estado_atomico,
)

from data.market_data import (
    obtener_tasa_tbill,
    obtener_tasas_tbill_desde
)




def ciclo_contable(timeout=ESPERA_DEFAULT):
    """Mantener desde antes de cargar hasta la última escritura relacionada."""
    return contexto_datos(LOGS_DIR, timeout=timeout)


def proteger_ciclo_contable(funcion):
    @wraps(funcion)
    def protegido(*args, **kwargs):
        with ciclo_contable():
            return funcion(*args, **kwargs)
    return protegido


def _verificar_rutas_contables():
    exigir_ciclo(LOGS_DIR)
    for ruta in (ESTADO_PATH, TRADES_PATH, CASH_INTEREST_PATH):
        if identidad_datos(ruta.resolve().parent) != identidad_datos(LOGS_DIR):
            raise ContextoContableError("Las rutas contables deben compartir el directorio protegido.")


def exigir_estado_activo(estado):
    _verificar_rutas_contables()
    exigir_estado(ESTADO_PATH, estado)


def _vincular_valoracion(cartera, estado):
    try:
        exigir_ciclo(LOGS_DIR)
    except ContextoContableError:
        return cartera  # Válida para lectura, no para registrar patrimonio.
    exigir_estado_activo(estado)
    _libro().exigir_igual(estado)
    return _vincular_derivado(ESTADO_PATH, cartera, estado)


# ============================================================
# CONFIGURACIÓN
# ============================================================

CAPITAL_INICIAL_DEFAULT = 10000.00

COSTO_TRANSACCION = 0.0005

TOLERANCIA_ACCIONES = 0.0001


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

ESTADO_PATH = (
    LOGS_DIR
    / "paper_portfolio.json"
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
# PREPARAR LOGS
# ============================================================

def preparar_logs():

    _verificar_rutas_contables()
    LOGS_DIR.mkdir(
        parents=True,
        exist_ok=True
    )


# ============================================================
# ESTADO INICIAL
# ============================================================

def crear_estado_inicial(
    capital_inicial=CAPITAL_INICIAL_DEFAULT
):

    return {

        "cash":
            float(capital_inicial),

        "posiciones":
            {},

        "ultima_actualizacion":
            None,

        "ultima_semana_rebalanceada":
            None,

        "ultima_exposicion_objetivo":
            None,

        "orden_pendiente":
            None,

        "ultima_fecha_rendimiento_cash":
            None
    }


# ============================================================
# GUARDAR ESTADO
# ============================================================

def _historicos_contables():
    return (
        TRADES_PATH,
        CASH_INTEREST_PATH,
        LOGS_DIR / "equity_history.csv",
    )


def guardar_estado(estado):
    """Compatibilidad: solo proyecta un estado idéntico al autoritativo; no guarda saldos libres."""
    exigir_estado_activo(estado)
    libro = _libro(); libro.exigir_igual(estado)
    libro.asegurar_proyecciones(force_json=True)


def cargar_estado(capital_inicial=CAPITAL_INICIAL_DEFAULT):
    """Carga SQLite existente; nunca inicializa ni restaura desde JSON."""
    from execution.accounting_lock import _vincular_estado
    return _vincular_estado(ESTADO_PATH, _libro().leer_estado())


# ============================================================
# REGISTRAR INTERÉS DEL CASH
# ============================================================

def registrar_interes_cash(fecha, fecha_tasa_usada, tasa_irx, tasa_diaria, cash_anterior, interes, cash_final):
    _verificar_rutas_contables(); exigir_estado_cargado(ESTADO_PATH)
    from execution.ledger import AutoridadError
    raise AutoridadError("Un registro suelto no acredita intereses. Use Libro.acreditar_dias bajo ciclo_contable.")


# ============================================================
# APLICAR RENDIMIENTO AL CASH
# ============================================================

def aplicar_rendimiento_cash(estado):
    exigir_estado_activo(estado)
    libro = _libro(); libro.exigir_igual(estado)
    ultima = estado["ultima_fecha_rendimiento_cash"]
    if ultima is None:
        dato = obtener_tasa_tbill()
        filas = [dict(fecha=str(dato["fecha"]), fecha_tasa_usada=str(dato["fecha"]),
                      tasa_irx=float(dato["tasa_irx"]), tasa_diaria=float(dato["tasa_diaria"]))]
    else:
        filas = [dict(fecha=str(r["fecha"]), fecha_tasa_usada=str(r["fecha_tasa_usada"]),
                      tasa_irx=float(r["tasa_irx"]), tasa_diaria=float(r["tasa_diaria"]))
                 for r in obtener_tasas_tbill_desde(ultima)]
    result = libro.acreditar_dias(filas)
    _sincronizar(estado)
    return result


# ============================================================
# ACCIONES ACTUALES
# ============================================================

def obtener_acciones(
    estado,
    ticker
):

    return float(
        estado[
            "posiciones"
        ].get(
            ticker,
            0.0
        )
    )


# ============================================================
# VALOR DEL PORTAFOLIO
# ============================================================

def calcular_valor_portafolio(
    estado,
    ticker,
    precio
):

    acciones = obtener_acciones(
        estado,
        ticker
    )

    valor_posicion = (
        acciones
        * precio
    )

    cash = float(
        estado["cash"]
    )

    patrimonio = (
        cash
        +
        valor_posicion
    )

    exposicion = (
        valor_posicion
        / patrimonio
        if patrimonio > 0
        else 0
    )

    cartera = {

        "cash":
            cash,

        "acciones":
            acciones,

        "valor_posicion":
            valor_posicion,

        "patrimonio":
            patrimonio,

        "exposicion":
            exposicion
    }

    return _vincular_valoracion(cartera, estado)


# ============================================================
# CALCULAR ORDEN
# ============================================================

def calcular_orden(
    estado,
    ticker,
    acciones_objetivo
):

    acciones_actuales = obtener_acciones(
        estado,
        ticker
    )

    diferencia = (
        acciones_objetivo
        -
        acciones_actuales
    )


    if abs(
        diferencia
    ) < TOLERANCIA_ACCIONES:

        accion = "MANTENER"

        cantidad = 0.0


    elif diferencia > 0:

        accion = "COMPRAR"

        cantidad = diferencia


    else:

        accion = "VENDER"

        cantidad = abs(
            diferencia
        )


    return {

        "accion":
            accion,

        "cantidad":
            float(cantidad),

        "acciones_actuales":
            float(acciones_actuales),

        "acciones_objetivo":
            float(acciones_objetivo)
    }


# ============================================================
# REGISTRAR TRADE
# ============================================================

def registrar_trade(fecha, ticker, accion, cantidad, precio, costo, cash_final, acciones_finales):
    _verificar_rutas_contables(); exigir_estado_cargado(ESTADO_PATH)
    from execution.ledger import AutoridadError
    raise AutoridadError("Un trade suelto no confirma una orden. Use ejecutar_orden_paper con su identidad persistida.")


# ============================================================
# MARCAR SEMANA COMO PROCESADA
# ============================================================

def marcar_semana_procesada(estado, clave_semana, exposicion_objetivo, fecha):
    exigir_estado_activo(estado)
    libro = _libro(); libro.exigir_igual(estado)
    libro.marcar_semana(str(clave_semana), float(exposicion_objetivo), str(fecha))
    _sincronizar(estado)


# ============================================================
# EJECUTAR ORDEN PAPER
# ============================================================

def ejecutar_orden_paper(estado, ticker, precio, acciones_objetivo, fecha, order_id=None):
    exigir_estado_activo(estado)
    libro = _libro()
    pending = estado["orden_pendiente"]
    identity = order_id or (pending or {}).get("order_id")
    from execution.ledger import ConflictoIdentidadError
    if not identity: raise ConflictoIdentidadError("Se requiere una orden persistida antes de ejecutar")
    with closing(libro._connect()) as connection:
        row = connection.execute("SELECT request FROM orders WHERE id=?", (identity,)).fetchone()
        if row is None or json.loads(row[0])["ticker"] != ticker: raise ConflictoIdentidadError("Ticker/identidad incompatible")
    result = libro.confirmar_orden(identity, precio, str(fecha), expected=pending if pending else None,
                                   objetivo_esperado=acciones_objetivo)
    _sincronizar(estado)
    return result


def _libro():
    _verificar_rutas_contables()
    from execution.ledger import Libro
    return Libro(LOGS_DIR)


def _sincronizar(estado):
    actual = _libro().leer_estado(proyectar=False)
    estado.clear(); estado.update(actual)


def obtener_resultado_orden(order_id):
    libro = _libro()
    result = libro.resultado_orden(order_id)
    if result is not None: libro.asegurar_proyecciones()
    return result
