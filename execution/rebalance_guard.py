import pandas as pd


# ============================================================
# OBTENER ÚLTIMA SEMANA COMPLETAMENTE CERRADA
# ============================================================

def obtener_corte_semanal_confirmado(
    datos: pd.DataFrame
) -> dict:

    if datos.empty:

        raise ValueError(
            "No hay datos para determinar el cierre semanal."
        )

    df = datos.copy()

    hoy_ny = pd.Timestamp.now(
        tz="America/New_York"
    ).date()

    periodos = pd.Series(
        df.index.to_period("W-FRI"),
        index=df.index
    )

    finales_semana = pd.Series(
        [
            periodo.end_time.date()
            for periodo in periodos
        ],
        index=df.index
    )

    semanas_confirmadas = (
        finales_semana < hoy_ny
    )

    if not semanas_confirmadas.any():

        raise ValueError(
            "Todavía no existe una semana completa confirmada."
        )

    ultimo_periodo = (
        periodos[
            semanas_confirmadas
        ]
        .iloc[-1]
    )

    pertenece_periodo = (
        periodos == ultimo_periodo
    )

    fecha_cierre = (
        df.index[
            pertenece_periodo
        ][-1]
    )

    datos_hasta_cierre = (
        df.loc[
            :fecha_cierre
        ]
        .copy()
    )

    clave_semana = (
        ultimo_periodo
        .end_time
        .date()
        .isoformat()
    )

    return {

        "datos":
            datos_hasta_cierre,

        "fecha_cierre":
            fecha_cierre,

        "clave_semana":
            clave_semana
    }


# ============================================================
# SIGUIENTE SESIÓN DESPUÉS DE LA SEÑAL
# ============================================================

def obtener_siguiente_sesion(
    datos: pd.DataFrame,
    fecha_senal
) -> dict:

    fecha_senal = pd.Timestamp(
        fecha_senal
    )

    fechas_futuras = (
        datos.index[
            datos.index > fecha_senal
        ]
    )

    if len(fechas_futuras) == 0:

        return {

            "disponible":
                False,

            "fecha":
                None,

            "precio_apertura":
                None
        }

    fecha_ejecucion = (
        fechas_futuras[0]
    )

    precio_apertura = float(
        datos.loc[
            fecha_ejecucion,
            "Open"
        ]
    )

    return {

        "disponible":
            True,

        "fecha":
            fecha_ejecucion,

        "precio_apertura":
            precio_apertura
    }


# ============================================================
# VERIFICAR SEMANA
# ============================================================

def verificar_rebalanceo(
    estado: dict,
    clave_semana: str
) -> dict:

    ultima_semana = (
        estado.get(
            "ultima_semana_rebalanceada"
        )
    )

    permitido = (
        ultima_semana
        != clave_semana
    )

    return {

        "permitido":
            permitido,

        "semana_actual":
            clave_semana,

        "ultima_semana_rebalanceada":
            ultima_semana
    }


# ============================================================
# VERIFICAR SI CAMBIÓ LA EXPOSICIÓN
# ============================================================

def requiere_cambio_exposicion(
    estado: dict,
    nueva_exposicion: float,
    tolerancia: float = 0.05
) -> dict:

    exposicion_anterior = (
        estado.get(
            "ultima_exposicion_objetivo"
        )
    )

    if exposicion_anterior is None:

        return {

            "requiere_cambio":
                True,

            "exposicion_anterior":
                None,

            "nueva_exposicion":
                nueva_exposicion
        }

    diferencia = abs(
        nueva_exposicion
        -
        float(exposicion_anterior)
    )

    return {

        "requiere_cambio":
            diferencia >= tolerancia,

        "exposicion_anterior":
            float(exposicion_anterior),

        "nueva_exposicion":
            nueva_exposicion
    }