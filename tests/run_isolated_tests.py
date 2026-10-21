"""Runner de unittest sin red, procesos hijos ni escrituras fuera del sandbox de pruebas."""
import ast
import json
import os
import socket
import sys
import tempfile
import unittest
from pathlib import Path


worktree = Path(sys.argv[1]).resolve()
test_root = Path(sys.argv[2]).resolve()
test_root.mkdir(parents=True, exist_ok=False)
tempfile.tempdir = str(test_root)
prefix = os.path.normcase(str(test_root)) + os.sep


def permitir_ruta(ruta):
    if isinstance(ruta, int):
        return  # Descriptor ya abierto; los nuevos se controlan en el evento open.
    ruta = os.path.normcase(os.path.abspath(os.fsdecode(ruta)))
    if ruta != prefix[:-1] and not ruta.startswith(prefix):
        raise PermissionError(f"Escritura fuera del sandbox sintético bloqueada: {ruta}")


def auditar(evento, args):
    if evento == "open":
        ruta, modo, flags = args
        if (modo and any(c in modo for c in "wax+")) or flags & (
            os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
        ):
            permitir_ruta(ruta)
    elif evento in {"os.remove", "os.rmdir", "os.mkdir", "os.chmod", "os.truncate"}:
        permitir_ruta(args[0])
    elif evento == "os.rename":
        permitir_ruta(args[0])
        permitir_ruta(args[1])
    elif evento in {"socket.connect", "socket.bind", "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn"}:
        raise PermissionError(f"Red/procesos externos bloqueados: {evento}")


sys.addaudithook(auditar)
sys.path.insert(0, str(worktree))
# Revisión sintáctica sin ejecutar módulos, incluidos los imports de integración.
for relative in ("execution/__init__.py", "data/__init__.py", "execution/state_store.py",
                 "execution/paper_engine.py", "data/market_data.py", "tests/test_state_store.py"):
    tree = ast.parse((worktree / relative).read_text(encoding="utf-8-sig"), filename=relative)
    if relative.endswith("__init__.py") and tree.body:
        raise RuntimeError(f"El paquete tiene efectos de import no revisados: {relative}")
    if relative in {"execution/paper_engine.py", "data/market_data.py"}:
        permitidos = (ast.Import, ast.ImportFrom, ast.Assign, ast.FunctionDef)
        if any(not isinstance(node, permitidos) for node in tree.body):
            raise RuntimeError(f"Efecto de nivel superior no revisado: {relative}")

suite = unittest.defaultTestLoader.discover(str(worktree / "tests"), pattern="test_state_store.py")
result = unittest.TextTestRunner(verbosity=2, stream=sys.stdout).run(suite)
assert not {"main", "yfinance", "pandas"}.intersection(sys.modules), "Se importó un módulo prohibido"
if result.wasSuccessful():
    # Compatibilidad de lectura sobre la copia histórica, sin modificar sus datos.
    from execution.state_store import cargar_estado_estricto
    state = worktree / "logs" / "paper_portfolio.json"
    before = state.read_bytes()
    loaded = cargar_estado_estricto(state, lambda: None)
    assert state.read_bytes() == before
    assert loaded["cash"] == json.loads(before)["cash"]
    assert loaded["posiciones"] == json.loads(before)["posiciones"]
    print("Compatibilidad con JSON copiado: correcta, sin escrituras.")
print(f"RESULTADO: tests={result.testsRun}, fallos={len(result.failures)}, errores={len(result.errors)}, omitidos={len(result.skipped)}")
sys.exit(0 if result.wasSuccessful() else 1)
