"""Política común al runner y a sus únicos auxiliares autorizados."""
import os
import sys
import tempfile
from pathlib import Path


def _argumentos(argv):
    if isinstance(argv, list):
        return argv
    if os.name != "nt" or not isinstance(argv, str):
        return []
    # Windows audita la línea ya citada por subprocess.list2cmdline.
    import ctypes
    from ctypes import wintypes
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    parse = shell.CommandLineToArgvW
    parse.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    parse.restype = ctypes.POINTER(wintypes.LPWSTR)
    kernel.LocalFree.argtypes = [wintypes.HLOCAL]
    kernel.LocalFree.restype = wintypes.HLOCAL
    count = ctypes.c_int()
    pointer = parse(argv, ctypes.byref(count))
    if not pointer:
        return []
    try:
        return [pointer[i] for i in range(count.value)]
    finally:
        kernel.LocalFree(ctypes.cast(pointer, wintypes.HLOCAL))


def instalar_aislamiento(worktree, raiz, permitir_auxiliares=False):
    worktree, raiz = Path(worktree).resolve(), Path(raiz).resolve()
    prefijo = os.path.normcase(str(raiz)) + os.sep
    auxiliar = worktree / "tests" / "lock_worker.py"
    tempfile.tempdir = str(raiz)

    def ruta_permitida(ruta):
        if isinstance(ruta, int):
            return
        normal = os.path.normcase(os.path.abspath(os.fsdecode(ruta)))
        if normal != prefijo[:-1] and not normal.startswith(prefijo):
            raise PermissionError(f"Escritura fuera del sandbox sintético: {normal}")

    def auditar(evento, args):
        if evento == "sqlite3.connect":
            db = os.fsdecode(args[0])
            if db != ":memory:":
                if db.startswith("file:"):
                    from urllib.parse import urlparse, unquote
                    db = unquote(urlparse(db).path)
                    if os.name == "nt" and len(db)>2 and db[0]=="/" and db[2]==":": db=db[1:]
                ruta_permitida(db)
        elif evento == "open":
            ruta, modo, flags = args
            if (modo and any(c in modo for c in "wax+")) or flags & (
                os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
            ):
                ruta_permitida(ruta)
        elif evento in {"os.remove", "os.rmdir", "os.mkdir", "os.chmod", "os.truncate"}:
            ruta_permitida(args[0])
        elif evento == "os.rename":
            ruta_permitida(args[0]); ruta_permitida(args[1])
        elif evento == "subprocess.Popen":
            exe, argv, cwd, env = args
            argv = _argumentos(argv)
            permitido = (permitir_auxiliares and len(argv) == 8
                         and Path(exe).resolve() == Path(sys.executable).resolve()
                         and argv[1:3] == ["-I", "-B"]
                         and Path(argv[3]).resolve() == auxiliar
                         and Path(argv[4]).resolve() == worktree
                         and Path(argv[5]).resolve() == raiz
                         and argv[7] in {"hold", "increment", "probe", "abrupt", "backfill", "transaction"}
                         and Path(cwd).resolve() == raiz
                         and env is not None
                         and set(env).issubset({"SystemRoot", "TEMP", "TMP", "PYTHONUTF8"}))
            if not permitido:
                raise PermissionError("Solo se permiten los auxiliares de prueba explícitos.")
            ruta_permitida(argv[6])
        elif evento in {"socket.connect", "socket.bind", "os.system", "os.exec", "os.posix_spawn"}:
            raise PermissionError(f"Red/proceso no autorizado: {evento}")

    sys.addaudithook(auditar)
