"""Whole verification battery, the same locally and in CI.

usage: python tests/run_ci.py [report.json]
1. Python: unittest discover over tests/ (the accounting modules run inside their isolated sandbox process, see
   tests/test_isolation.py). 2. Node: the DOM tests that need no fixture directory. 3. Leftovers: no lock_worker or
   run_isolated_tests process may survive and no synthetic sandbox directory may remain in the temp folder.
Exit code 0 only if everything passes. No network is required except where a test explicitly fakes it.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NODE_TESTS = ('tests/test_integrated_ui.js', 'tests/test_bot_analysis.js', 'tests/test_alerts_upload_ui.js')


def python_battery():
    sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
    suite = unittest.defaultTestLoader.discover(str(ROOT / 'tests'), pattern='test_*.py', top_level_dir=str(ROOT / 'tests'))
    t0 = time.time()
    result = unittest.TextTestRunner(verbosity=1, stream=sys.stdout).run(suite)
    return dict(tests=result.testsRun, failures=len(result.failures), errors=len(result.errors), skipped=len(result.skipped),
                seconds=round(time.time() - t0, 1), ok=result.wasSuccessful(),
                problems=[t.id() for t, _ in result.failures + result.errors])


def node_battery():
    out = {}
    for t in NODE_TESTS:
        r = subprocess.run(['node', t], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace')
        out[t] = dict(ok=r.returncode == 0, tail=(r.stdout + r.stderr)[-300:])
    return out


def leftovers():
    procs = []
    if os.name == 'nt':
        r = subprocess.run(['powershell', '-NoProfile', '-Command',
                            "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Select -Expand CommandLine"], capture_output=True, text=True)
        procs = [l for l in r.stdout.splitlines() if 'lock_worker.py' in l or 'run_isolated_tests.py' in l]
    sandboxes = [p.name for p in Path(tempfile.gettempdir()).glob('sandbox-contable-*')]
    return dict(processes=procs, sandbox_dirs=sandboxes, ok=not procs and not sandboxes)


if __name__ == '__main__':
    started = datetime.now(timezone.utc).isoformat()
    py = python_battery()
    node = node_battery()
    rest = leftovers()
    ok = py['ok'] and all(v['ok'] for v in node.values()) and rest['ok']
    report = dict(started=started, finished=datetime.now(timezone.utc).isoformat(), python=py, node=node, leftovers=rest, ok=ok,
                  python_version=sys.version.split()[0])
    if len(sys.argv) > 1:
        Path(sys.argv[1]).write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({k: v for k, v in report.items() if k != 'node'}, ensure_ascii=False))
    print('BATERÍA COMPLETA: ' + ('APROBADA' if ok else 'CON FALLOS'))
    sys.exit(0 if ok else 1)
