"""Visual preview of Cartera OKX DEMO (long/short/partial, old quote, other assets) with the FAKE OKX of tests/test_okx_portfolio.py: no network, no keys, no real orders.

usage: python tests/okx_portfolio_preview.py <new folder>   (stop: create <folder>/stop-preview)
What it shows is the integration's own rendering with invented test data; it is NOT a confirmation from OKX.
"""
import json
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
sys.path.insert(0, str(root / 'tests'))
from broker.alpaca_paper import Config  # noqa: E402
from dashboard.auth import create_auth  # noqa: E402
from integrated.audit import Audit  # noqa: E402
from integrated.engine import CandidateEngine  # noqa: E402
from integrated.fixtures import FixtureObserver  # noqa: E402
from integrated.profile import settings  # noqa: E402
from integrated.server import IntegratedServer, SessionAuth  # noqa: E402
from integrated.service import IntegratedService  # noqa: E402
from integrated.simulation import ACCOUNT, SimulatedProvider, bootstrap  # noqa: E402
from multiasset.settings import Settings, example  # noqa: E402
from neural_view.capture import VerifiedCapture  # noqa: E402
from neural_view.service import ConsultationService  # noqa: E402
from okx.client import DemoClient  # noqa: E402
from okx.service import OkxDemoService  # noqa: E402
from test_okx_demo import KEY, FakeOkx, fake_store  # noqa: E402

output = Path(sys.argv[1]).resolve()
output.mkdir(parents=True, exist_ok=False)
provider = SimulatedProvider(Config(ACCOUNT, root=output))
bootstrap(provider)
engine = CandidateEngine(provider, settings(True), clock=lambda: provider.now)
create_auth(output / 'auth.local.json', 'synthetic-preview-only')
consultation = ConsultationService(Settings.parse(example()), root / 'research/experiments/v1-iex-20261108',
                                   VerifiedCapture(root.parent / 'red-neuronal-v1/captura-20261109'))
service = IntegratedService(Audit(output / 'controls.sqlite3'), FixtureObserver(provider), consultation, engine, clock=lambda: provider.now)
server = IntegratedServer(0, service, SessionAuth(output / 'auth.local.json'))
service.start_worker()
from test_okx_portfolio import Portfolio  # noqa: E402
case = Portfolio('test_empty_portfolio')
case.setUp()
okx = case.ready(spot=20, swap=20)
case.quote('BTC-USDT', 90000, 90001)
case.quote('C20-USDT-SWAP', 21, 21.01)
case.quote('C30-USDT-SWAP', 31, 31.01)
case.open('BTC-USDT', 'long')
case.open('C20-USDT-SWAP', 'long', mode='partial')
case.open('C30-USDT-SWAP', 'short')
okx.stamps.pop('reconcile', None)
okx.tick()
case.quote('BTC-USDT', 90900, 90901)
case.quote('C20-USDT-SWAP', 20.79, 20.8, age=45)
case.quote('C30-USDT-SWAP', 30.68, 30.69)
server.okx = okx
meta = dict(url=server.origin, synthetic=True, fake_okx=True, external_requests=0)
(output / 'preview.json').write_text(json.dumps(meta), encoding='utf-8')
print(json.dumps(meta), flush=True)


def shutdown():
    while not (output / 'stop-preview').exists():
        threading.Event().wait(.25)
    server.shutdown()


threading.Thread(target=shutdown, daemon=True).start()
try:
    server.serve_forever(poll_interval=.2)
finally:
    server.server_close()
    case.tearDown()
    service.close()
