"""Runner C1/C4/C5/C2/C3: sin red, escrituras sintéticas y auxiliares autorizados.

usage: python tests/run_isolated_tests.py <worktree> <NEW sandbox dir> [módulos separados por comas]
Sin módulos ejecuta toda la batería dentro del sandbox. Con módulos (p. ej. test_accounting_lock,test_transactions) ejecuta solo
esos y escribe <sandbox>/report.json con el resultado de cada prueba (lo usan los proxies de la batería normal).
"""
import ast
import json
import sys
import unittest
from pathlib import Path

worktree = Path(sys.argv[1]).resolve()
test_root = Path(sys.argv[2]).resolve()
test_root.mkdir(parents=True, exist_ok=False)
sys.path[:0] = [str(worktree), str(worktree / "tests")]
from test_isolation import instalar_aislamiento
instalar_aislamiento(worktree, test_root, permitir_auxiliares=True)
# Variables solo del proceso de pruebas; no son configuración del bot.
import test_isolation
test_isolation.WORKTREE = worktree
test_isolation.SANDBOX = test_root

for relative in ("execution/__init__.py", "data/__init__.py", "monitoring/__init__.py",
                 "execution/accounting_lock.py", "execution/state_store.py", "execution/paper_engine.py",
                 "execution/order_manager.py", "monitoring/equity_tracker.py", "data/market_data.py",
                 "execution/ledger.py", "execution/legacy_import.py", "execution/ledger_backup.py",
                 "execution/trade_math.py", "monitoring/performance_tracker.py", "risk/risk_manager.py"):
    tree = ast.parse((worktree / relative).read_text(encoding="utf-8-sig"), filename=relative)
    if relative.endswith("__init__.py") and tree.body:
        raise RuntimeError(f"Paquete con efectos no revisados: {relative}")
    if relative in {"execution/paper_engine.py", "execution/order_manager.py",
                    "monitoring/equity_tracker.py", "data/market_data.py"}:
        if any(not isinstance(n, (ast.Import, ast.ImportFrom, ast.Assign, ast.FunctionDef)) for n in tree.body):
            raise RuntimeError(f"Efectos superiores no revisados: {relative}")
    if relative in {"execution/ledger.py", "execution/legacy_import.py", "execution/ledger_backup.py", "execution/trade_math.py"}:
        if any(not isinstance(n, (ast.Import, ast.ImportFrom, ast.Assign, ast.FunctionDef, ast.ClassDef))
               and not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)) for n in tree.body):
            raise RuntimeError(f"Efectos superiores no revisados: {relative}")

modules = [m for m in (sys.argv[3].split(",") if len(sys.argv) > 3 else []) if m]
if modules:
    suite = unittest.defaultTestLoader.loadTestsFromNames(modules)
else:
    suite = unittest.defaultTestLoader.discover(str(worktree / "tests"), pattern="test_*.py")


class _Recorder(unittest.TextTestResult):
    outcomes = {}

    def addSuccess(self, test):
        super().addSuccess(test); self.outcomes[test.id()] = dict(status="ok")

    def addFailure(self, test, err):
        super().addFailure(test, err); self.outcomes[test.id()] = dict(status="fail", detail=self._exc_info_to_string(err, test))

    def addError(self, test, err):
        super().addError(test, err); self.outcomes[test.id()] = dict(status="error", detail=self._exc_info_to_string(err, test))

    def addSkip(self, test, reason):
        super().addSkip(test, reason); self.outcomes[test.id()] = dict(status="skip", detail=reason)


result = unittest.TextTestRunner(verbosity=2, stream=sys.stdout, resultclass=_Recorder).run(suite)
assert not {"main", "yfinance", "pandas"}.intersection(sys.modules)
if result.wasSuccessful():
    from execution.state_store import validar_estado
    state = worktree / "tests" / "fixtures" / "paper_state" / "paper_portfolio.json"  # Estado ficticio, no el libro real.
    before = state.read_bytes()
    loaded = validar_estado(json.loads(before))  # Compatibilidad de esquema, solo lectura.
    assert state.read_bytes() == before
    assert loaded["cash"] == json.loads(before)["cash"]
    assert loaded["posiciones"] == json.loads(before)["posiciones"]
    print("Compatibilidad JSON C1/C4 sobre el estado ficticio: correcta, sin escrituras.")
if modules:
    (test_root / "report.json").write_text(json.dumps(dict(modules=modules, outcomes=_Recorder.outcomes,
                                                            successful=result.wasSuccessful()), ensure_ascii=False), encoding="utf-8")
print(f"RESULTADO: tests={result.testsRun}, fallos={len(result.failures)}, errores={len(result.errors)}, omitidos={len(result.skipped)}")
sys.exit(0 if result.wasSuccessful() else 1)
