"""Isolated live smoke: REAL public MEXC data + a COPY of a calibrated candidate, simulated venue only.

usage: python tests/mexc_neural_live_smoke.py <models_dir> <version> <new_output_dir> [minutes]

Writes only inside the new output directory (audit hook). Every network request is recorded at the
urllib level and must be a GET to https://api.mexc.com on a whitelisted public path, with no body
and no key headers. The owner's configuration, journals and books are never read or written.
"""
import json
import os
import shutil
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
models_src, version, out = Path(sys.argv[1]).resolve(), sys.argv[2], Path(sys.argv[3]).resolve()
minutes = float(sys.argv[4]) if len(sys.argv) > 4 else 3
out.mkdir(parents=True, exist_ok=False)
requests = []


def inside(path):
    if isinstance(path, int):
        return
    path = os.fsdecode(path)
    if path.startswith('file:'):
        return
    if not Path(path).absolute().is_relative_to(out) and not Path(path).absolute().is_relative_to(Path(sys.prefix)):
        raise PermissionError(f'Escritura fuera del directorio de la prueba: {path}')


def audit(event, args):
    if event == 'open':
        path, mode, flags = args
        if (mode and any(x in mode for x in 'wax+')) or flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            inside(path)
    elif event == 'sqlite3.connect' and args[0] != ':memory:':
        inside(args[0])
    elif event in {'os.remove', 'os.rename', 'os.mkdir'}:
        inside(args[0])
    elif event == 'urllib.Request':
        url, data, headers, method = args
        requests.append(dict(url=url, method=method or ('POST' if data else 'GET'), body=data is not None,
                             headers=sorted(h.lower() for h in headers)))


shutil.copytree(models_src / 'futures' / version, out / 'runtime' / 'mexc' / 'models' / 'futures' / version)
config = dict(mode='simulated_local', version=3, virtual_capital='1000', futures_allocation='400', per_entry_usd='10',
              max_open_positions=3, stop_loss_pct='0.01', take_profit_pct='0.02', max_hold_minutes=60,
              daily_loss_limit_enabled=False, max_daily_loss=None, auto_start_on_connect=True,
              spot=dict(enabled=True, symbols=['BTCUSDT']),
              futures=dict(enabled=True, symbols=['BTC_USDT', 'SOL_USDT'], leverage=3, allow_short=True))
(out / 'config').mkdir()
(out / 'config' / 'mexc-sim.local.json').write_text(json.dumps(config), encoding='utf-8')
sys.addaudithook(audit)

from mexc.public import PublicClient  # noqa: E402
from mexc.service import MexcService  # noqa: E402

s = MexcService(out, PublicClient(), autostart_thread=False)
s.select_policy('futures', 'neural', version, True)
stop = time.time() + minutes * 60
ticks = 0
while time.time() < stop:
    s.tick()
    ticks += 1
    time.sleep(10)
state = s.state()
s.close()
fut, spot = state['markets']['futures'], state['markets']['spot']
bad = [r for r in requests if r['method'] != 'GET' or r['body'] or not r['url'].startswith('https://api.mexc.com/api/')
       or any(k in h for h in r['headers'] for k in ('key', 'sign', 'auth'))]
report = dict(at=datetime.now(timezone.utc).isoformat(), ticks=ticks, minutes=minutes, version=version,
              futures_decider=fut['decider']['id'], futures_loaded=fut['decider']['loaded'], futures_error=fut['decider']['error'],
              spot_decider=spot['decider']['id'],
              forecasts=fut['forecast_log'], recent=[{k: f[k] for k in ('symbol', 'bar_close', 'at', 'expires_at', 'probabilities', 'model')}
                                                     for f in fut['forecast_recent'][:6]],
              futures_decisions=fut['decisions'], spot_decisions=spot['decisions'],
              futures_orders=len(fut['orders']), spot_orders=len(spot['orders']),
              requests=len(requests), non_public_or_non_get=bad, errors=state['errors'],
              paths=sorted({r['url'].split('?')[0].replace('https://api.mexc.com', '') for r in requests}))
(out / 'report.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
print(json.dumps(report, indent=1, default=str))
sys.exit(0 if not bad and fut['decider']['loaded'] else 1)
