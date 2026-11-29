"""Visual preview of Estado → «Alertas al teléfono» with the synthetic MEXC of test_mexc_auto and a FAKE FCM.

usage: python tests/phone_alerts_preview.py <new folder>   (stop: create <folder>/stop-preview)
Invented test data, no network, no phone: it is NOT a delivery check. Password: synthetic-preview-only
"""
import json
import sys
import threading
import time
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
from mexc.public import PublicClient  # noqa: E402
from mexc.service import MexcService  # noqa: E402
from alerts.service import AlertService  # noqa: E402
from test_mexc import Clock  # noqa: E402
from test_mexc_auto import AUTO, Market  # noqa: E402
from test_phone_alerts import ACCOUNT as SA, CLIENT, FakeFcm, Phone  # noqa: E402

output = Path(sys.argv[1]).resolve()
output.mkdir(parents=True, exist_ok=False)
provider = SimulatedProvider(Config(ACCOUNT, root=output))
bootstrap(provider)
create_auth(output / 'auth.local.json', 'synthetic-preview-only')
service = IntegratedService(Audit(output / 'controls.sqlite3'), FixtureObserver(provider), None,
                            CandidateEngine(provider, settings(True), clock=lambda: provider.now), clock=lambda: provider.now)
server = IntegratedServer(0, service, SessionAuth(output / 'auth.local.json'))
clock = Clock()
clock.now = clock.start = datetime.now(timezone.utc).replace(microsecond=0)
(output / 'config').mkdir()
(output / 'config' / 'mexc-sim.local.json').write_text(json.dumps(dict(AUTO, auto_start_on_connect=False)), encoding='utf-8')
market = Market(clock)
mexc = MexcService(output, PublicClient(market, min_interval=0, sleep=lambda x: None), clock=clock, autostart_thread=False)
fake = FakeFcm()
alerts = AlertService(output / 'alerts', clock=clock, transport=fake, sender_thread=False)
alerts.update_settings(dict(enabled=True))
alerts.save_firebase_client(json.dumps(CLIENT))
alerts.save_account(json.dumps(SA))
phone = Phone(alerts)
phone.pair(alerts.open_pairing()['code'])
mexc.alerts, mexc.observing = alerts, True
from alerts.remote import RemoteDashboard  # noqa: E402
from test_alert_selection import FakeGoogle  # noqa: E402
remote = RemoteDashboard(alerts, mexc, transport=FakeGoogle(), clock=clock, thread=False)   # fake Google: nothing leaves the computer
remote.provision(phone.device_id)
server.mexc, server.alerts = mexc, alerts
for _ in range(3):
    clock.advance(60)
    mexc.tick()
alerts.deliver()
remote.publish_once()
alerts.open_pairing()
threading.Thread(target=server.serve_forever, daemon=True).start()
print(server.origin, flush=True)
while not (output / 'stop-preview').exists():
    time.sleep(0.5)
server.shutdown()
