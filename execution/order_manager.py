import pandas as pd

from execution.paper_engine import (
    guardar_estado,
    exigir_estado_activo,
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

def crear_orden_pendiente(
    estado: dict,
    ticker: str,
    clave_semana: str,
    fecha_senal,
    exposicion_objetivo: float
):

    exigir_estado_activo(estado)
    existente = obtener_orden_pendiente(
        estado
    )


    if existente is not None:

        raise ValueError(
            "Ya existe una orden pendiente."
        )


    ahora_ny = pd.Timestamp.now(
        tz="America/New_York"
    )


    orden = {

        "ticker":
            ticker,

        "semana":
            str(
                clave_semana
            ),

        "fecha_senal":
            str(
                pd.Timestamp(
                    fecha_senal
                ).date()
            ),

        "exposicion_objetivo":
            float(
                exposicion_objetivo
            ),

        "creada_en":
            ahora_ny.isoformat()
    }


    estado[
        "orden_pendiente"
    ] = orden


    guardar_estado(
        estado
    )


    return orden


# ============================================================
# ELIMINAR ORDEN PENDIENTE
# ============================================================

def eliminar_orden_pendiente(
    estado: dict
):

    exigir_estado_activo(estado)
    estado[
        "orden_pendiente"
    ] = None


    guardar_estado(
        estado
    )