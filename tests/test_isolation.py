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


# ---- batería normal (unittest discover) --------------------------------------------------------------------------------
# test_accounting_lock y test_transactions necesitan el sandbox de auditoría de este módulo, que no se puede desinstalar de un
# proceso: compartir proceso con el resto de la batería bloquearía sus escrituras legítimas. Por eso, cuando no los carga
# run_isolated_tests.py, cada prueba se sustituye por un representante con el MISMO identificador que ejecuta la prueba real en un
# proceso aislado (una sola ejecución compartida) y falla con su traza si allí falla, da error, se omite o no se ejecuta.
MODULOS_AISLADOS = ("test_accounting_lock", "test_transactions")
_informe = {}


def _ejecutar_aislados():
    if "outcomes" in _informe:
        return _informe
    import json
    import shutil
    import subprocess
    worktree = Path(__file__).resolve().parents[1]
    base = Path(tempfile.mkdtemp(prefix="sandbox-contable-"))
    sandbox = base / "sandbox"
    try:
        proc = subprocess.run([sys.executable, "-B", str(worktree / "tests" / "run_isolated_tests.py"), str(worktree), str(sandbox),
                               ",".join(MODULOS_AISLADOS)], cwd=str(worktree), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=1800)
        report = sandbox / "report.json"
        data = json.loads(report.read_text(encoding="utf-8")) if report.exists() else {}
        _informe.update(outcomes=data.get("outcomes", {}), returncode=proc.returncode, tail=(proc.stdout + proc.stderr)[-4000:])
    finally:
        shutil.rmtree(base, ignore_errors=False)          # el sandbox no deja archivos residuales
    return _informe


def cargar_en_proceso_aislado(loader, tests, modulo):
    """Protocolo load_tests de los módulos contables. Dentro del runner aislado devuelve las pruebas reales."""
    import unittest
    if hasattr(sys.modules[__name__], "WORKTREE"):
        return tests

    def ids(suite):
        for t in suite:
            if isinstance(t, unittest.TestSuite):
                yield from ids(t)
            else:
                yield t.id()

    clases = {}
    for test_id in ids(tests):
        _, clase, metodo = test_id.rsplit(".", 2)

        def prueba(self, test_id=test_id):
            info = _ejecutar_aislados()
            resultado = info["outcomes"].get(test_id)
            if resultado is None:
                self.fail(f"{test_id} no se ejecutó en el proceso aislado (código {info['returncode']}):\n{info['tail']}")
            if resultado["status"] != "ok":
                self.fail(f"{test_id} en el proceso aislado: {resultado['status']}\n{resultado.get('detail', '')}")
        clases.setdefault(clase, {"__module__": modulo})[metodo] = prueba
    suite = unittest.TestSuite()
    for nombre, cuerpo in clases.items():
        suite.addTests(loader.loadTestsFromTestCase(type(nombre, (unittest.TestCase,), cuerpo)))
    return suite
