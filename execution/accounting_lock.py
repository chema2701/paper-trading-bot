"""Exclusión del ciclo contable completo. No es una transacción entre archivos."""

import copy
import errno
import math
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import fcntl


class BloqueoOcupadoError(TimeoutError):
    """No se adquirió el bloqueo dentro del plazo; no debe continuarse el ciclo."""


class ContextoContableError(RuntimeError):
    """La modificación no procede de una lectura del ciclo protegido vigente."""


NOMBRE_BLOQUEO = ".paper-accounting.lock"
ESPERA_DEFAULT = 5.0
_registro: dict[object, "_Entrada"] = {}
_registro_mutex = threading.Lock()
_local = threading.local()


def identidad_datos(directorio):
    return os.path.normcase(str(Path(directorio).resolve()))


def _clave_estado(ruta):
    return os.path.normcase(str(Path(ruta).resolve()))


class _Entrada:
    def __init__(self):
        self.mutex = threading.RLock()
        self.fd = None


class _Sesion:
    def __init__(self):
        self.pid = os.getpid()
        self.hilo = threading.get_ident()
        self.activa = True
        self.estados = {}
        self.derivados = {}


def exigir_ciclo(directorio):
    sesion = getattr(_local, "sesiones", {}).get(identidad_datos(directorio))
    if (sesion is None or not sesion.activa or sesion.pid != os.getpid()
            or sesion.hilo != threading.get_ident()):
        raise ContextoContableError("Se requiere contexto_datos antes de leer/decidir/modificar.")
    return sesion


def _vincular_estado(ruta, estado):
    sesion = exigir_ciclo(Path(ruta).parent)
    # Solo la última lectura de cada JSON sigue habilitada para modificar.
    sesion.estados[_clave_estado(ruta)] = estado
    return estado


def exigir_estado(ruta, estado):
    sesion = exigir_ciclo(Path(ruta).parent)
    clave = _clave_estado(ruta)
    if clave not in sesion.estados or sesion.estados[clave] is not estado:
        raise ContextoContableError("Estado obsoleto/ajeno: cárguelo dentro del ciclo vigente.")
    return sesion


def exigir_estado_cargado(ruta):
    sesion = exigir_ciclo(Path(ruta).parent)
    if _clave_estado(ruta) not in sesion.estados:
        raise ContextoContableError("Se debe cargar el estado dentro del ciclo antes de registrar movimientos.")


def _vincular_derivado(ruta, derivado, estado):
    sesion = exigir_estado(ruta, estado)
    sesion.derivados[id(derivado)] = (derivado, estado, copy.deepcopy(estado))
    return derivado


def exigir_derivado(ruta, derivado):
    sesion = exigir_ciclo(Path(ruta).parent)
    vinculo = sesion.derivados.get(id(derivado))
    if vinculo is None or vinculo[0] is not derivado:
        raise ContextoContableError("Snapshot ajeno/obsoleto: calcúlelo dentro del ciclo vigente.")
    _, estado, lectura = vinculo
    exigir_estado(ruta, estado)
    if estado != lectura:
        raise ContextoContableError("El estado cambió después de calcular el snapshot.")


def _bloquear(fd):
    os.lseek(fd, 0, os.SEEK_SET)
    if os.name == "nt":
        # Se puede bloquear un byte más allá del EOF: no hace falta escribirlo.
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _desbloquear(fd):
    if os.name == "nt":
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextmanager
def contexto_datos(directorio, timeout=ESPERA_DEFAULT):
    """Adquiere antes de cargar y mantiene hasta terminar todas las escrituras.

    Reentrante solo en el hilo propietario; otros hilos/procesos esperan hasta
    timeout (0..60 s). El kernel libera el descriptor al terminar el proceso.
    Nunca eliminar el lockfile: su existencia no significa bloqueo activo.
    """
    if type(timeout) not in (int, float) or not 0 <= timeout <= 60 or not math.isfinite(timeout):
        raise ValueError("timeout debe ser un número finito entre 0 y 60 segundos.")
    identidad = identidad_datos(directorio)
    limite = time.monotonic() + timeout
    with _registro_mutex:
        entrada = _registro.setdefault(identidad, _Entrada())
    if not entrada.mutex.acquire(timeout=max(0, limite - time.monotonic())):
        raise BloqueoOcupadoError(f"Datos ocupados ({timeout}s): {identidad}")
    sesiones = getattr(_local, "sesiones", None)
    if sesiones is None:
        sesiones = _local.sesiones = {}
    if identidad in sesiones:
        try:
            yield exigir_ciclo(directorio)
        finally:
            entrada.mutex.release()
        return
    fd = None
    adquirido = False
    sesion = None
    fallo = None
    try:
        raiz = Path(identidad)
        raiz.mkdir(parents=True, exist_ok=True)
        lockfile = raiz / NOMBRE_BLOQUEO
        if lockfile.is_symlink():
            raise ContextoContableError("El archivo de bloqueo no puede ser un enlace.")
        fd = os.open(lockfile, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
        entrada.fd = fd
        os.set_inheritable(fd, False)
        while True:
            try:
                _bloquear(fd)
                adquirido = True
                break
            except OSError as error:
                if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                    raise
                restante = limite - time.monotonic()
                if restante <= 0:
                    raise BloqueoOcupadoError(f"Datos ocupados ({timeout}s): {identidad}") from error
                threading.Event().wait(min(0.025, restante))
        sesiones[identidad] = sesion = _Sesion()
        yield sesion
    except BaseException as error:
        fallo = error
        raise
    finally:
        if sesion is not None:
            sesion.activa = False
            sesiones.pop(identidad, None)
        try:
            if fd is not None:
                try:
                    if adquirido:
                        _desbloquear(fd)
                finally:
                    os.close(fd)
        except OSError as error:
            if fallo is not None:
                fallo.add_note(f"Error liberando el bloqueo: {error}")
            else:
                raise
        finally:
            entrada.fd = None
            entrada.mutex.release()


def _despues_fork():
    global _registro, _registro_mutex, _local
    for entrada in _registro.values():
        if entrada.fd is not None:
            os.close(entrada.fd)
    _registro = {}
    _registro_mutex = threading.Lock()
    _local = threading.local()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_despues_fork)
