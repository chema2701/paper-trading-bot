"""Temporary local synthetic UI server; owns only its own process and test data."""
import json
import sys
import tempfile
import threading
from pathlib import Path

root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root))
from broker.alpaca_paper import Config
from dashboard.auth import create_auth
from integrated.audit import Audit
from integrated.engine import CandidateEngine
from integrated.fixtures import FixtureObserver
from integrated.profile import settings
from integrated.server import IntegratedServer,SessionAuth
from integrated.service import IntegratedService
from integrated.simulation import ACCOUNT,SimulatedProvider,bootstrap
from multiasset.settings import Settings,example
from neural_view.capture import VerifiedCapture
from neural_view.service import ConsultationService

output=Path(sys.argv[1]).resolve();output.mkdir(parents=True,exist_ok=False)
provider=SimulatedProvider(Config(ACCOUNT,root=output));bootstrap(provider)
engine=CandidateEngine(provider,settings(True),clock=lambda:provider.now)
authfile=output/'auth.local.json';create_auth(authfile,'synthetic-preview-only')
consultation=ConsultationService(Settings.parse(example()),root/'research/experiments/v1-iex-20261108',
    VerifiedCapture(root.parent/'red-neuronal-v1/captura-20261109'))
service=IntegratedService(Audit(output/'controls.sqlite3'),FixtureObserver(provider),consultation,engine,clock=lambda:provider.now)
server=IntegratedServer(0,service,SessionAuth(authfile))
metadata=dict(url=server.origin,synthetic=True,external_requests=0)
(output/'preview.json').write_text(json.dumps(metadata),encoding='utf-8')
service.start_worker()
print(json.dumps(metadata),flush=True)
# A dedicated sentinel stops only this helper; it never signals an existing server.
def shutdown():
    while not (output/'stop-preview').exists():threading.Event().wait(.25)
    server.shutdown()
threading.Thread(target=shutdown,daemon=True).start()
try:server.serve_forever(poll_interval=.2)
finally:server.server_close();service.close()
