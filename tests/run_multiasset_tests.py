"""Offline multiasset runner, writes only to a new synthetic directory."""
import sys
import unittest
from pathlib import Path

worktree = Path(sys.argv[1]).resolve()
test_root = Path(sys.argv[2]).resolve()
test_root.mkdir(parents=True, exist_ok=False)
sys.path[:0] = [str(worktree), str(worktree / 'tests')]
from test_isolation import instalar_aislamiento
instalar_aislamiento(worktree, test_root)
suite = (unittest.defaultTestLoader.loadTestsFromNames(sys.argv[3:]) if len(sys.argv) > 3 else
         unittest.defaultTestLoader.discover(str(worktree / 'tests'), pattern='test_multiasset*.py'))
result = unittest.TextTestRunner(verbosity=2, stream=sys.stdout).run(suite)
assert 'main' not in sys.modules
print(f'RESULTADO: tests={result.testsRun}, fallos={len(result.failures)}, errores={len(result.errors)}; red bloqueada')
sys.exit(0 if result.wasSuccessful() else 1)
