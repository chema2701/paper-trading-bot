"""Visual preview of the OKX DEMO panel with the FAKE OKX of tests/test_okx_demo.py: no network, no keys, no real orders.

usage: python tests/okx_preview.py <new folder>   (stop: create <folder>/stop-preview)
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
fake = FakeOkx()
store = fake_store(output / 'okx')
store.save(*KEY)
okx = OkxDemoService(root, runtime_dir=output / 'okx', data_dir=output / 'okx-data', profile_path=output / 'okx.local.json',
                     mexc_profile_path=root / 'config/mexc-sim.local.json', store=store,
                     client=DemoClient(store.get, transport=fake, min_interval=0, sleep=lambda s: None),
                     start_streams=False, learning_spawn=False, autostart_thread=False)
check = okx.run_check()
okx.check['passed'] = True            # the fake has no WebSocket; the preview marks the check as passed to show later steps
okx.control.update(observing=True)
okx.trader.load_account()
okx.trader.load_instruments()
okx.trader.load_fees()
okx.market.universe.update(spot=['BTC-USDT'], swap=['BTC-USDT-SWAP'], refreshed_at=datetime.now(timezone.utc).isoformat())
now = datetime.now(timezone.utc)
okx.market.quotes['BTC-USDT-SWAP'] = dict(bid=__import__('decimal').Decimal('90000'), ask=__import__('decimal').Decimal('90001'),
                                          last=__import__('decimal').Decimal('90000'), ts_ms=0, received=now, source='websocket')
okx.trader.open(okx.trader.instruments['BTC-USDT-SWAP'], 'long', okx.market.quotes['BTC-USDT-SWAP'], okx.valid['per_entry_usd'],
                okx.valid['stop_loss_pct'], okx.valid['take_profit_pct'], 1, 'okx-rules-v1', dict(preview=True))
okx.trader.reconcile_orders()
okx.trader.sync_fills()
okx.trader.refresh_positions()
okx._refresh_balance()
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
    okx.close()
    service.close()
