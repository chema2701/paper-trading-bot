"""Persistencia estricta del estado paper; requiere un ciclo protegido; no implementa transacciones."""

import json
import math
import os
import tempfile
from datetime import date, datetime
from pathlib import Path

from execution.accounting_lock import exigir_ciclo, exigir_estado, _vincular_estado


class EstadoInvalidoError(ValueError):
    """El documento no representa un estado paper válido."""


class PersistenciaEstadoError(OSError):
    """Una operación de almacenamiento no terminó correctamente."""


# Estos controles no son metadatos opcionales: perderlos puede repetir o perder
# una orden/acreditación. Solo ultima_actualizacion admite un default en memoria.
CAMPOS_OBLIGATORIOS = frozenset({
    "cash", "posiciones", "ultima_semana_rebalanceada",
    "ultima_exposicion_objetivo", "orden_pendiente",
    "ultima_fecha_rendimiento_cash",
})


def _numero(valor, nombre, maximo=None):
    if type(valor) not in (int, float):
        raise EstadoInvalidoError(f"{nombre}: se requiere un número, no bool/string/null.")
    try:
        finito = math.isfinite(valor)
    except OverflowError:
        finito = False
    if not finito or valor < 0 or (maximo is not None and valor > maximo):
        raise EstadoInvalidoError(f"{nombre}: valor fuera del intervalo permitido o no finito.")


def _fecha(valor, nombre):
    if not isinstance(valor, str):
        raise EstadoInvalidoError(f"{nombre}: se requiere fecha ISO YYYY-MM-DD.")
    try:
        if date.fromisoformat(valor).isoformat() != valor:
            raise ValueError("Formato no canónico")
    except ValueError as error:
        raise EstadoInvalidoError(f"{nombre}: fecha ISO inválida.") from error


def _timestamp(valor, nombre, con_zona=False):
    if not isinstance(valor, str):
        raise EstadoInvalidoError(f"{nombre}: se requiere timestamp ISO.")
    try:
        instante = datetime.fromisoformat(valor)
        if con_zona and instante.utcoffset() is None:
            raise ValueError("Falta zona horaria")
    except ValueError as error:
        raise EstadoInvalidoError(f"{nombre}: timestamp inválido.") from error


def _ticker(valor, nombre):
    if not isinstance(valor, str) or not valor.strip() or valor != valor.strip():
        raise EstadoInvalidoError(f"{nombre}: ticker vacío o de tipo inválido.")


def _validar_json(valor, ancestros=None):
    """No permite coerciones silenciosas de keys, tuples u objetos no JSON."""
    if valor is None or type(valor) in (str, bool, int):
        return
    if type(valor) is float:
        if not math.isfinite(valor):
            raise EstadoInvalidoError("El documento contiene números no finitos.")
        return
    if type(valor) not in (dict, list):
        raise EstadoInvalidoError("El documento contiene un tipo no representable en JSON.")
    ancestros = set() if ancestros is None else ancestros
    identidad = id(valor)
    if identidad in ancestros:
        raise EstadoInvalidoError("El documento contiene una referencia circular.")
    ancestros.add(identidad)
    try:
        if type(valor) is dict:
            for clave, hijo in valor.items():
                if type(clave) is not str:
                    raise EstadoInvalidoError("Las claves JSON deben ser strings.")
                _validar_json(hijo, ancestros)
        else:
            for hijo in valor:
                _validar_json(hijo, ancestros)
    finally:
        ancestros.remove(identidad)


def validar_estado(estado):
    """Valida sin mutar; conserva valores y extensiones JSON desconocidas."""
    if type(estado) is not dict:
        raise EstadoInvalidoError("El estado debe ser un objeto JSON.")
    faltantes = CAMPOS_OBLIGATORIOS.difference(estado)
    if faltantes:
        raise EstadoInvalidoError(f"Faltan campos obligatorios: {', '.join(sorted(faltantes))}.")
    try:
        _validar_json(estado)
    except RecursionError as error:
        raise EstadoInvalidoError("Estado con anidación excesiva.") from error
    _numero(estado["cash"], "cash")
    if type(estado["posiciones"]) is not dict:
        raise EstadoInvalidoError("posiciones debe ser un objeto de ticker a cantidad.")
    for ticker, cantidad in estado["posiciones"].items():
        _ticker(ticker, "posiciones.ticker")
        _numero(cantidad, f"posiciones.{ticker}")
    for nombre in ("ultima_semana_rebalanceada", "ultima_fecha_rendimiento_cash"):
        if estado[nombre] is not None:
            _fecha(estado[nombre], nombre)
    if estado["ultima_exposicion_objetivo"] is not None:
        _numero(estado["ultima_exposicion_objetivo"], "ultima_exposicion_objetivo", 1)
    actualizacion = estado.get("ultima_actualizacion")
    if actualizacion is not None:
        _timestamp(actualizacion, "ultima_actualizacion")
    orden = estado["orden_pendiente"]
    if orden is not None:
        campos = {"ticker", "semana", "fecha_senal", "exposicion_objetivo", "creada_en"}
        if type(orden) is not dict or not campos.issubset(orden):
            raise EstadoInvalidoError("orden_pendiente incompleta o de tipo inválido.")
        _ticker(orden["ticker"], "orden_pendiente.ticker")
        _fecha(orden["semana"], "orden_pendiente.semana")
        _fecha(orden["fecha_senal"], "orden_pendiente.fecha_senal")
        _numero(orden["exposicion_objetivo"], "orden_pendiente.exposicion_objetivo", 1)
        _timestamp(orden["creada_en"], "orden_pendiente.creada_en", con_zona=True)
    resultado = dict(estado)
    resultado.setdefault("ultima_actualizacion", None)
    return resultado


def _pares_sin_duplicados(pares):
    resultado = {}
    for clave, valor in pares:
        if clave in resultado:
            raise EstadoInvalidoError(f"Clave JSON duplicada: {clave}.")
        resultado[clave] = valor
    return resultado


def _constante_invalida(valor):
    raise EstadoInvalidoError(f"Constante JSON no finita: {valor}.")


def _decodificar(contenido, ruta):
    try:
        return validar_estado(json.loads(
            contenido.decode("utf-8"), object_pairs_hook=_pares_sin_duplicados,
            parse_constant=_constante_invalida,
        ))
    except (ValueError, RecursionError) as error:
        raise EstadoInvalidoError(f"Estado JSON inválido en {ruta}: {error}") from error


def _existe(ruta):
    # lstat evita tratar un enlace roto como una instalación nueva.
    try:
        ruta.lstat()
    except FileNotFoundError:
        return False
    if ruta.is_symlink() or not ruta.is_file():
        raise EstadoInvalidoError(f"Se requiere un archivo regular, no enlace/directorio: {ruta}")
    return True


def ruta_respaldo(ruta):
    ruta = Path(ruta)
    return ruta.with_name(ruta.name + ".bak")


def _comprobar_instalacion_nueva(ruta, historicos):
    sospechosos = [Path(p) for p in historicos if _existe(Path(p))]
    respaldo = ruta_respaldo(ruta)
    if _existe(respaldo):
        sospechosos.append(respaldo)
    # Un temporal huérfano también es evidencia de un intento anterior.
    # scandir propaga errores de acceso; glob puede suprimirlos en Python 3.13.
    try:
        with os.scandir(ruta.parent) as entradas:
            for entrada in entradas:
                if entrada.name.startswith((f".{ruta.name}.", ".ps-", ".pa-")) and entrada.name.endswith(".tmp"):
                    sospechosos.append(Path(entrada.path))
    except FileNotFoundError:
        pass  # El directorio todavía no existe en una instalación nueva.
    if sospechosos:
        raise EstadoInvalidoError(
            f"Falta {ruta}, pero existen registros/respaldo/temporales previos. "
            "Inicialización bloqueada; se requiere revisión manual."
        )


def _escribir_y_sincronizar(archivo, contenido):
    if archivo.write(contenido) != len(contenido):
        raise OSError("Escritura incompleta del temporal.")
    archivo.flush()
    os.fsync(archivo.fileno())


def _temporal_verificado(ruta, contenido, temporales):
    with tempfile.NamedTemporaryFile(
        mode="wb", dir=ruta.parent, prefix=".ps-", suffix=".tmp", delete=False,
    ) as archivo:
        temporal = Path(archivo.name)
        temporales.append(temporal)
        _escribir_y_sincronizar(archivo, contenido)
    # Se cierra antes de leer/reemplazar para respetar las reglas de Windows.
    recuperado = temporal.read_bytes()
    _decodificar(recuperado, temporal)
    if recuperado != contenido:
        raise EstadoInvalidoError(f"El temporal no coincide con el contenido previsto: {temporal}")
    return temporal


def guardar_estado_atomico(ruta, estado, historicos=()):
    """Confirma el JSON por replace y preserva el anterior válido en .json.bak.

    No recupera automáticamente un estado corrupto/ausente. El contexto externo coordina escritores.
    Todo error previo al replace final deja el destino anterior intacto.
    """
    exigir_estado(ruta, estado)
    ruta = Path(ruta)
    _exigir_backend_heredado(ruta)
    validado = validar_estado(estado)
    try:
        contenido = json.dumps(validado, indent=4, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, UnicodeError) as error:
        raise EstadoInvalidoError(f"No se puede codificar el estado: {error}") from error
    temporales = []
    fallo = None
    try:
        anterior = None
        if _existe(ruta):
            anterior = ruta.read_bytes()
            _decodificar(anterior, ruta)  # No rotar contenido corrupto al respaldo.
        else:
            _comprobar_instalacion_nueva(ruta, historicos)
        respaldo = ruta_respaldo(ruta)
        _existe(respaldo)  # Rechazar enlaces/directorios antes de reemplazar nada.
        ruta.parent.mkdir(parents=True, exist_ok=True)
        temporal = _temporal_verificado(ruta, contenido, temporales)
        if anterior is not None:
            previo = _temporal_verificado(ruta, anterior, temporales)
            os.replace(previo, respaldo)
        os.replace(temporal, ruta)  # Última operación de confirmación; no hay escrituras después.
    except OSError as error:
        fallo = PersistenciaEstadoError(f"No se confirmó el guardado de {ruta}: {error}")
        raise fallo from error
    except BaseException as error:
        fallo = error
        raise
    finally:
        for temporal in temporales:
            try:
                temporal.unlink(missing_ok=True)
            except OSError as error:
                if fallo is not None:
                    fallo.add_note(f"No se pudo eliminar el temporal {temporal}: {error}")
                else:
                    raise PersistenciaEstadoError(f"No se pudo limpiar {temporal}: {error}") from error


def cargar_estado_estricto(ruta, crear_inicial, historicos=()):
    """Lee sin reparar ni persistir defaults; solo inicializa si no hay evidencia previa."""
    exigir_ciclo(Path(ruta).parent)
    ruta = Path(ruta)
    _exigir_backend_heredado(ruta)
    try:
        if _existe(ruta):
            return _vincular_estado(ruta, _decodificar(ruta.read_bytes(), ruta))
        _comprobar_instalacion_nueva(ruta, historicos)
    except OSError as error:
        raise PersistenciaEstadoError(f"No se pudo cargar el estado {ruta}: {error}") from error
    estado = _vincular_estado(ruta, validar_estado(crear_inicial()))
    guardar_estado_atomico(ruta, estado, historicos)
    return estado


def _exigir_backend_heredado(ruta):
    # Una API antigua no puede convertir una cache en autoridad ni recrear saldos.
    for nombre in ("paper_accounting.sqlite3", ".paper-authority.json"):
        try:
            (ruta.parent / nombre).lstat()
        except FileNotFoundError:
            continue
        raise EstadoInvalidoError("Este directorio utiliza SQLite; use Libro bajo contexto_datos, sin fallback JSON.")
