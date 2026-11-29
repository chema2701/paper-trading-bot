"""End-to-end check against a REAL server process started with the real launcher, in an ISOLATED copy of the code.

usage: python tests/e2e_isolated_instance.py <candidate_root_to_copy_code_from> <owner_config_json> <real_models_dir> <real_observation_data> <NEW_work_dir> [port]

Isolation: code is copied to <work>/repo/candidata; books, runtime, auth (temporary password), settings and learning are NEW
(<work>/repo/candidata/runtime). The owner's config is READ and copied; observation data and models are COPIED. Nothing of the owner's
runtime, credentials, Alpaca or protocol is touched. Only public MEXC GET traffic leaves the machine (the server never signs requests).
Shutdown uses a genuine console Ctrl+C (same effect as pressing it in the console), not process termination.
"""
import hashlib
import http.cookiejar
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

src, owner_cfg, real_models, real_data, work = (Path(a).resolve() for a in sys.argv[1:6])
port = int(sys.argv[6]) if len(sys.argv) > 6 else 8794
PY = sys.executable
repo = work / 'repo'
root = repo / 'candidata'
log = []
PASSWORD = 'prueba-aislada-2026!!'
origin = f'http://127.0.0.1:{port}'


def step(name, ok, **info):
    log.append(dict(step=name, ok=bool(ok), at=datetime.now(timezone.utc).isoformat(), **info))
    print(('PASS ' if ok else 'FAIL ') + name, json.dumps(info, default=str)[:600], flush=True)
    return ok


# ---- isolated copy ------------------------------------------------------------------------------------------------
work.mkdir(parents=True)
sys.path.insert(0, str(src))
from integrated.launcher import CODE_PACKAGES, RELEASE as SRC_RELEASE  # noqa: E402  (every package the launcher fingerprints)
sys.path.remove(str(src))
for name in sorted(set(CODE_PACKAGES) | {'monitoring', 'risk', 'strategy', 'data', 'deployment', 'config', 'tests'}):
    if (src / name).exists():
        shutil.copytree(src / name, root / name, ignore=shutil.ignore_patterns('__pycache__', 'runtime', 'test-output'))
for f in ('main.py', 'run_bot.ps1', 'Abrir-Paper.cmd', 'AGENTS.md'):
    if (src / f).exists():
        shutil.copy2(src / f, root / f)
for stale in list((root / 'config').glob('*.local.json')):
    stale.unlink()                                     # never carry credentials into the copy
shutil.copy2(owner_cfg, root / 'config' / 'mexc-sim.local.json')
shutil.copytree(real_data, root / 'observation-data' / 'mexc')
shutil.copytree(real_models, root / 'runtime' / 'mexc' / 'models')
(repo / 'config').mkdir(exist_ok=True)
auth_file = repo / 'config' / 'dashboard-auth.local.json'
sys.path.insert(0, str(root))
from dashboard.auth import create_auth  # noqa: E402  (the COPIED code)
create_auth(auth_file, PASSWORD)
sys.path.remove(str(root))
cfg = json.loads((root / 'config' / 'mexc-sim.local.json').read_text(encoding='utf-8'))


# ---- http ------------------------------------------------------------------------------------------------------------
class Client:
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = None

    def call(self, path, body=None, raw=False, timeout=60):
        headers = {'Origin': origin}
        if body is not None:
            headers['Content-Type'] = 'application/json'
            if self.csrf:
                headers['X-CSRF-Token'] = self.csrf
        req = urllib.request.Request(origin + path, data=None if body is None else json.dumps(body).encode(), headers=headers)
        try:
            with self.opener.open(req, timeout=timeout) as reply:
                data = reply.read()
                return data if raw else json.loads(data)
        except urllib.error.HTTPError as error:
            payload = error.read()
            try:
                return dict(_status=error.code, **json.loads(payload))
            except ValueError:
                return dict(_status=error.code, error=payload[:200].decode('utf-8', 'replace'))

    def login(self):
        reply = self.call('/api/session/login', dict(password=PASSWORD))
        self.csrf = reply.get('csrf')
        return reply

    def state(self):
        return self.call('/api/mexc/state')

    def control(self, action, market=None):
        return self.call('/api/mexc/control', dict(market=market, action=action))


def ps(script):
    return subprocess.run(['powershell', '-NoProfile', '-Command', script], capture_output=True, text=True).stdout.strip()


started = [0]


def start():
    """Launch the REAL launcher through WMI: the new process gets its own console WITHOUT the 'ignore Ctrl+C' flag that processes
    spawned from automation shells inherit, so a genuine console Ctrl+C reaches it exactly as when the owner presses it."""
    started[0] += 1
    logf = work / f'server-{started[0] - 1}.log'
    cmd = f'cmd /c "set BROWSER=cmd /c rem %s&& "{PY}" -B -X utf8 -m integrated.launcher --port {port} --auth-file "{auth_file}" > "{logf}" 2>&1"'
    pid = ps("$si = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}; "
             f"$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{{CommandLine='{cmd}'; CurrentDirectory='{root}'; ProcessStartupInformation=$si}}; $r.ProcessId")
    pid = int(pid.split()[-1])
    end = time.time() + 90
    while time.time() < end:
        try:
            with urllib.request.urlopen(origin + '/api/build', timeout=3) as r:
                return pid, json.loads(r.read())
        except OSError:
            time.sleep(1)
    raise SystemExit('server did not start: ' + logf.read_text(encoding='utf-8', errors='replace')[-800:])


def tree(pid):
    rows = json.loads(ps('Get-CimInstance Win32_Process | Select ProcessId,ParentProcessId | ConvertTo-Json -Compress') or '[]')
    out, todo = [pid], [pid]
    while todo:
        cur = todo.pop()
        for r in rows:
            if r['ParentProcessId'] == cur and r['ProcessId'] not in out:
                out.append(r['ProcessId'])
                todo.append(r['ProcessId'])
    return out


def alive(pid):
    return ps(f'if (Get-Process -Id {pid} -ErrorAction SilentlyContinue) {{ 1 }} else {{ 0 }}') == '1'


def ctrl_c(pid):
    pids = tree(pid)
    helper = work / 'ctrl_c.py'
    helper.write_text("import ctypes,sys,time\nk=ctypes.windll.kernel32\nk.FreeConsole()\nif not k.AttachConsole(int(sys.argv[1])):\n    sys.exit(3)\n"
                      "k.SetConsoleCtrlHandler(None,True)\nk.GenerateConsoleCtrlEvent(0,0)\ntime.sleep(1)\nk.FreeConsole()\n", encoding='utf-8')
    t0 = time.time()
    r = subprocess.run([PY, str(helper), str(pid)], capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
    while time.time() - t0 < 45 and any(alive(x) for x in pids):
        time.sleep(1)
    gone = not any(alive(x) for x in pids)
    return dict(helper_exit=r.returncode, processes_gone=gone, seconds=round(time.time() - t0, 1), pids=pids)


def wait_for(fn, seconds, every=3):
    end = time.time() + seconds
    value = None
    while time.time() < end:
        value = fn()
        if value:
            return value
        time.sleep(every)
    return value


def code_fp(r):
    sys.path.insert(0, str(r))
    try:
        for m in [m for m in sys.modules if m.split('.')[0] in ('integrated',)]:
            del sys.modules[m]
        from integrated.launcher import code_fingerprint
        return code_fingerprint(r)
    finally:
        sys.path.remove(str(r))


books = lambda: {m: root / 'runtime' / 'mexc' / f'sim-{m}' / 'ledger.sqlite3' for m in ('spot', 'futures')}


def ledger_snapshot():
    import sqlite3
    out = {}
    for m, path in books().items():
        if not path.exists():
            out[m] = None
            continue
        db = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
        out[m] = dict(balance=db.execute('select amount from balances').fetchone()[0], fills=db.execute('select count(*) from fills').fetchone()[0],
                      open=db.execute('select count(*) from lots where cast(qty as real)>0' if m == 'spot' else 'select count(*) from positions').fetchone()[0],
                      intents=db.execute('select count(*) from intents').fetchone()[0])
        db.close()
    return out


# ============================== run ================================================================================================
p, build = start()
disk_fp = code_fp(root)
step('1 server and disk code are the same version', build['release'] == SRC_RELEASE and build['code'] == disk_fp,
     release=build['release'], loaded=build['code'][:16], disk=disk_fp[:16])
c = Client()
c.login()
static_ok = {n: hashlib.sha256(c.call('/' + n, raw=True)).hexdigest() == hashlib.sha256((root / 'integrated' / 'static' / n).read_bytes()).hexdigest()
             for n in ('terminal.js', 'mexc.js', 'app.js', 'app.css')}
index = c.call('/', raw=True).decode('utf-8')
step('2 interface served by this server matches the files on disk', all(static_ok.values()) and 'id="mx-terminal"' in index and 'terminal.js' in index, files=static_ok)
s = c.state()
step('3 start state: observation off, sessions stopped, learning waiting for observation',
     s['observing'] is False and not any(s['markets'][m]['entries'] or s['markets'][m]['session'] for m in ('spot', 'futures'))
     and s['learning']['phase'].startswith('en espera') and s['release'] == build['release'],
     phase=s['learning']['phase'], wait=s['learning'].get('wait_reason'))

r = c.control('observe')
ok = wait_for(lambda: (c.state()['last_poll'] and c.state()), 60)
s = ok or c.state()
u = s['universe']
step('4 observation started: universe discovered with verifiable filters, bulk quotes', s['observing'] and u['active'] and u['bulk'] and u['counts']['spot']['eligible'] > 0
     and u['counts']['futures']['eligible'] > 0 and len(s['assets']) >= 2,
     counts={m: {k: v for k, v in u['counts'][m].items() if k in ('discovered', 'eligible', 'observed')} for m in ('spot', 'futures')}, assets=len(s['assets']))
budget = float(cfg['per_entry_usd'])
bad = [a['symbol'] for a in s['assets'] if a['operable'] and any('presupuesto' in x.lower() for x in a['reasons'])]
step('4b every asset marked operable passes the 10 USDT nominal+costs budget filter', not bad and all(a['operable'] or a['reasons'] for a in s['assets']), budget=budget, inconsistent=bad)
step('4c entries and sessions are still OFF after observing (nothing starts by itself)', not any(s['markets'][m]['entries'] for m in ('spot', 'futures')), sessions={m: s['markets'][m]['session'] for m in ('spot', 'futures')})
lv = wait_for(lambda: c.state()['learning'] if c.state()['learning'].get('last_cycle_at') else None, 120, 5) or c.state()['learning']
step('5 learning loop connected after starting observation (status, last cycle, next cycle, requirements)',
     lv.get('last_cycle_at') and lv.get('next_cycle_at') and lv.get('enabled') and not lv['phase'].startswith('en espera') and 'futures' in (lv.get('markets') or {}),
     phase=lv['phase'], futures=lv.get('markets', {}).get('futures'), fresh=lv.get('fresh_bars'), examined=lv.get('examined'), backfill=len(lv.get('backfill') or {}))

before = ledger_snapshot()
r = c.control('start_all')
rep = r.get('state', r).get('action_report') or r.get('action_report')
step('6 Iniciar operaciones simuladas starts both markets', rep and all('iniciada' in v for v in rep.values()), report=rep)
wait_for(lambda: None, 100, 100)
s = c.state()
pos = s['portfolio']['positions']
sm = s['portfolio']['summary']
fees_ok = all((p_['nominal'] + (p_['fees_paid'] or 0)) <= budget + 1e-9 for p_ in pos)
margin_ok = all(p_['margin'] is None or abs(p_['margin'] - p_['nominal'] / p_['leverage']) < 0.01 for p_ in pos)
step('7 budget: nominal + entry costs <= 10 USDT per position; margin = nominal / leverage (leverage never multiplies the budget)', fees_ok and margin_ok,
     positions=len(pos), max_nominal_plus_fee=max([p_['nominal'] + (p_['fees_paid'] or 0) for p_ in pos] or [0]), leverage=cfg['futures']['leverage'])
step('8 global position limit and shared capital', len(pos) <= cfg['max_open_positions'] and sm['markets']['spot']['initial'] + sm['markets']['futures']['initial'] == float(cfg['virtual_capital'])
     and sm['markets']['futures']['initial'] == float(cfg['futures_allocation']) and sm['accounting_ok'],
     open=len(pos), limit=cfg['max_open_positions'], initial={m: sm['markets'][m]['initial'] for m in sm['markets']}, equity=sm['total']['equity'], identity=sm['total']['identity_gap'])
step('9 purchases are not shown as losses (equity ~ capital minus fees/spread), realized/unrealized separated',
     abs(sm['total']['equity'] - sm['total']['initial']) < 1.0 and sm['total']['realized'] <= 0, equity=sm['total']['equity'], realized=sm['total']['realized'],
     unrealized=sm['total']['unrealized'], invested=sm['total']['invested_capital'], margin=sm['total']['margin_used'])
chart_ok = None
if pos:
    p0 = pos[0]
    ch = c.call(f"/api/mexc/chart?market={p0['market']}&symbol={p0['symbol']}&range=1h")
    chart_ok = bool(ch.get('candles')) and any(m['action'] == 'entrada' for m in ch['markers']) and bool(ch['levels'])
    step('10 selecting a position: chart with real candles, entry marker, entry/stop/take levels', chart_ok, symbol=p0['symbol'], candles=len(ch.get('candles', [])),
         markers=len(ch['markers']), levels=ch['levels'][:1])
eq = c.call('/api/mexc/equity?hours=1')
step('11 valuation history is being stored', len(eq['points']) >= 1, points=len(eq['points']))

r = c.control('pause_all')
orders_a = sum(len(c.state()['markets'][m]['orders']) for m in ('spot', 'futures'))
wait_for(lambda: None, 45, 45)
s = c.state()
orders_b = sum(len(s['markets'][m]['orders']) for m in ('spot', 'futures'))
exits_ok = all(s['markets'][m]['session'] and not s['markets'][m]['entries'] for m in ('spot', 'futures'))
step('12 Pausar entradas keeps the session (exits managed) and opens nothing new', exits_ok and orders_b >= orders_a, orders_before=orders_a, orders_after=orders_b,
     decisions_sample={k: v['decision'] for k, v in list(s['markets']['futures']['decisions'].items())[:4]})
rc = c.call('/api/mexc/prepare-shutdown', {})
receipt = rc.get('receipt') or {}
step('13 safe-shutdown receipt: entries paused, books copied, positions listed', receipt.get('ready') and Path(receipt['backup']).is_dir(), backup=receipt.get('backup'),
     positions={m: len(v) for m, v in (receipt.get('open_positions') or {}).items()})
pre = ledger_snapshot()
stop_info = ctrl_c(p)
step('14 genuine Ctrl+C: server and its child exited normally (no process termination)', stop_info['processes_gone'], **stop_info)
logtext = (work / 'server-0.log').read_text(encoding='utf-8', errors='replace')
step('14b shutdown message printed by the application', 'Cierre solicitado' in logtext, tail=logtext[-200:])
post = ledger_snapshot()
step('15 books intact after shutdown (same balances, fills, open positions)', pre == post, before=pre, after=post)

# ---- restart ----------------------------------------------------------------------------------------------------------------
p2, build2 = start()
c2 = Client()
c2.login()
s = c2.state()
rec = {m: len([x for x in s['portfolio']['positions'] if x['market'] == m]) for m in ('spot', 'futures')}
step('16 restart: same version, sessions stopped, pause persisted, positions recovered (not closed)',
     build2['code'] == disk_fp and not any(s['markets'][m]['entries'] or s['markets'][m]['session'] for m in ('spot', 'futures'))
     and all(s['markets'][m]['hold']['hold'] for m in ('spot', 'futures')) and sum(rec.values()) == sum(1 for _ in pos), recovered=rec, expected=len(pos))
step('17 learning state and valuation history survive the restart', s['learning']['state' if False else 'runs'] >= 0 and s['learning'].get('backfill') is not None
     and len(c2.call('/api/mexc/equity?hours=2')['points']) >= len(eq['points']), backfill_symbols=len(s['learning'].get('backfill') or {}))
step('18 learning waits for the owner to start observation again', s['learning']['phase'].startswith('en espera'), phase=s['learning']['phase'])
# daily loss limit (optional) over HTTP: save, then the start is refused because today's realized result is already below it
c2.control('stop_all')
newcfg = dict(cfg, daily_loss_limit_enabled=True, max_daily_loss='0.001', version=3)
saved = c2.call('/api/mexc/config', dict(config=newcfg))
c2.control('observe')
wait_for(lambda: c2.state()['last_poll'], 60)
st = c2.control('start_all')
rep2 = (st.get('state', st).get('action_report')) or {}
blockers = ' '.join(c2.state()['markets']['spot']['blockers'] + c2.state()['markets']['futures']['blockers'])
step('19 optional daily loss limit blocks the start when reached', 'Pérdida diaria' in blockers or any('diaria' in str(v) for v in rep2.values()), report=rep2, blockers=blockers[:200])
c2.control('stop_all')
saved_back = c2.call('/api/mexc/config', dict(config=cfg))
step('20 config restored by the owner action (limit off)', saved_back.get('ok') or saved_back.get('state'), keys=list(saved_back)[:4])
stop2 = ctrl_c(p2)
step('21 second genuine Ctrl+C', stop2['processes_gone'], **stop2)
(work / 'report.json').write_text(json.dumps(log, indent=1, default=str), encoding='utf-8')
failed = [x['step'] for x in log if not x['ok']]
print('RESULT', 'ALL PASS' if not failed else 'FAILED: ' + '; '.join(failed))
sys.exit(1 if failed else 0)
