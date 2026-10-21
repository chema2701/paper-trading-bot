import pandas as pd

from execution.paper_engine import (
    guardar_estado,
    exigir_estado_activo,
    _libro,
    _sincronizar,
)


# ============================================================
# OBTENER ORDEN PENDIENTE
# ============================================================

def obtener_orden_pendiente(
    estado: dict
):

    return estado.get(
        "orden_pendiente"
    )


# ============================================================
# CREAR ORDEN PENDIENTE
# ============================================================

def crear_orden_pendiente(estado, ticker, clave_semana, fecha_senal, exposicion_objetivo, permitir_fracciones=True, order_id=None):
    exigir_estado_activo(estado)
    libro = _libro(); libro.exigir_igual(estado)
    request = dict(ticker=ticker, semana=str(clave_semana), fecha_senal=str(pd.Timestamp(fecha_senal).date()),
                   exposicion_objetivo=float(exposicion_objetivo), creada_en=pd.Timestamp.now(tz="America/New_York").isoformat(),
                   permitir_fracciones=permitir_fracciones)
    result = libro.crear_orden(request, order_id=order_id)
    _sincronizar(estado)
    return result


# ============================================================
# ELIMINAR ORDEN PENDIENTE
# ============================================================

def eliminar_orden_pendiente(estado):
    exigir_estado_activo(estado)
    libro = _libro(); libro.exigir_igual(estado)
    libro.cancelar_pendiente()
    _sincronizar(estado)
