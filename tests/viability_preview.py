"""Temporary local UI preview of Modelo → «Viabilidad económica» (synthetic broker; viability ledgers COPIED to the output dir).

usage: python tests/viability_preview.py <new output dir>
Owns only its own process and data; stops when <output>/stop-preview exists. No orders, no step: it only reads the copies.
"""
import json
import shutil
import sys
import threading
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from broker.alpaca_paper import Config  # noqa: E402
from dashboard.auth import create_auth  # noqa: E402
from integrated.audit import Audit  # noqa: E402
from integrated.engine import CandidateEngine  # noqa: E402
from integrated.fixtures import FixtureObserver  # noqa: E402
from integrated.profile import settings  # noqa: E402
from integrated.server import IntegratedServer, SessionAuth  # noqa: E402
from integrated.service import IntegratedService  # noqa: E402
from integrated.simulation import ACCOUNT, SimulatedProvider, bootstrap  # noqa: E402
from viability.forward import ViabilityService  # noqa: E402

output = Path(sys.argv[1]).resolve()
output.mkdir(parents=True, exist_ok=False)
shutil.copytree(root / 'runtime' / 'viability', output / 'runtime' / 'viability')
provider = SimulatedProvider(Config(ACCOUNT, root=output))
bootstrap(provider)
engine = CandidateEngine(provider, settings(True), clock=lambda: provider.now)
authfile = output / 'auth.local.json'
create_auth(authfile, 'synthetic-preview-only')
service = IntegratedService(Audit(output / 'controls.sqlite3'), FixtureObserver(provider), engine=engine, clock=lambda: provider.now)
server = IntegratedServer(0, service, SessionAuth(authfile))
server.viability = ViabilityService(output)            # reads the copied ledgers; no worker, no network
(output / 'preview.json').write_text(json.dumps(dict(url=server.origin, synthetic_broker=True)), encoding='utf-8')
print(json.dumps(dict(url=server.origin)), flush=True)


def shutdown():
    while not (output / 'stop-preview').exists():
        threading.Event().wait(.25)
    server.shutdown()


threading.Thread(target=shutdown, daemon=True).start()
try:
    server.serve_forever(poll_interval=.2)
finally:
    server.server_close()
    server.viability.close()
    service.close()
