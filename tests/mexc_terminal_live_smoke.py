"""Isolated live smoke of the operations center: REAL public MEXC data, automatic universe, simulated books in a NEW directory.

usage: python tests/mexc_terminal_live_smoke.py <models_dir_to_copy> <new_output_dir> [minutes]
Writes only inside the new directory (audit hook). Every network request is recorded at urllib level and must be a GET to
https://api.mexc.com/api/... without body or key headers. The owner's config, journals and books are never read or written.
"""
import json
import os
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
models_src, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
minutes = float(sys.argv[3]) if len(sys.argv) > 3 else 3
out.mkdir(parents=True, exist_ok=False)
requests = []


def inside(path):
    if isinstance(path, int) or os.fsdecode(path).startswith('file:'):
        return
    p = Path(os.fsdecode(path)).absolute()
    if not p.is_relative_to(out) and not p.is_relative_to(Path(sys.prefix)):
        raise PermissionError(f'Escritura fuera del directorio de la prueba: {p}')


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
        requests.append(dict(url=url, method=method or ('POST' if data else 'GET'), body=data is not None, headers=sorted(h.lower() for h in headers)))


(out / 'runtime' / 'mexc' / 'models').parent.mkdir(parents=True)
shutil.copytree(models_src, out / 'runtime' / 'mexc' / 'models')
(out / 'config').mkdir()
(out / 'config' / 'mexc-sim.local.json').write_text(json.dumps(dict(
    mode='simulated_local', version=3, virtual_capital='1000', futures_allocation='400', per_entry_usd='10', max_open_positions=10,
    stop_loss_pct='0.02', take_profit_pct='0.04', max_hold_minutes=15, daily_loss_limit_enabled=False, max_daily_loss=None,
    auto_start_on_connect=False, spot=dict(enabled=True, symbols=['BTCUSDT']), futures=dict(enabled=True, symbols=['BTC_USDT'], leverage=3, allow_short=True))),
    encoding='utf-8')
sys.addaudithook(audit)

from mexc.public import PublicClient  # noqa: E402
from mexc.service import MexcService  # noqa: E402

s = MexcService(out, PublicClient(), autostart_thread=False, discover=True, learning_spawn=False)
s.control(None, 'observe')
stop, ticks, started = time.time() + minutes * 60, 0, None
while time.time() < stop:
    t0 = time.time()
    s.tick()
    ticks += 1
    if started is None:
        started = s.control(None, 'start_all')['action_report']
    time.sleep(max(0, 10 - (time.time() - t0)))
state = s.state()
receipt = s.prepare_shutdown()
s.close()
bad = [r for r in requests if r['method'] != 'GET' or r['body'] or not r['url'].startswith('https://api.mexc.com/api/')
       or any(k in h for h in r['headers'] for k in ('key', 'sign', 'auth'))]
paths = {}
for r in requests:
    k = r['url'].split('?')[0].replace('https://api.mexc.com', '')
    k = k.rsplit('/', 1)[0] + '/<symbol>' if k.startswith('/api/v1/contract/kline/') or k.startswith('/api/v1/contract/funding_rate/') and not k.endswith('history') else k
    paths[k] = paths.get(k, 0) + 1
u = state['universe']
report = dict(at=datetime.now(timezone.utc).isoformat(), ticks=ticks, minutes=minutes, start_report=started,
              universe=dict(active=u['active'], bulk=u['bulk'], counts={m: {k: v for k, v in c.items() if k != 'taken'} for m, c in u['counts'].items()},
                            observed=u['observed']),
              assets_total=len(state['assets']), operable=sum(1 for a in state['assets'] if a['operable']),
              statuses={k: sum(1 for a in state['assets'] if a['status'] == k) for k in {a['status'] for a in state['assets']}},
              sample_blocked=[dict(symbol=a['symbol'], market=a['market'], reasons=a['reasons'][:2]) for a in state['assets'] if not a['operable']][:4],
              decisions={m: {sym: d['decision'] for sym, d in state['markets'][m]['decisions'].items()} for m in ('spot', 'futures')},
              portfolio=state['portfolio']['summary']['total'], accounting_ok=state['portfolio']['summary']['accounting_ok'],
              positions=[dict(symbol=p['symbol'], market=p['market'], direction=p['direction'], unrealized=p['unrealized'], pct=p['pct'], reliable=p['reliable'])
                         for p in state['portfolio']['positions']],
              orders=dict(spot=len(state['markets']['spot']['orders']), futures=len(state['markets']['futures']['orders'])),
              forecasts_shadow=state['markets']['futures']['forecast_log'], brain=state['brain']['crypto'],
              errors=state['errors'], shutdown_ready=receipt['ready'], requests=len(requests), request_paths=paths, non_public_or_non_get=bad)
(out / 'report.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
print(json.dumps(report, indent=1, default=str))
sys.exit(0 if not bad else 1)
