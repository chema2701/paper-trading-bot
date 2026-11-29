"""Integration + recovery check of the viability tracking inside the REAL server, in an ISOLATED copy (another port).

usage: python tests/viability_isolated_server.py <candidate root> <NEW work dir> [port]
The code, the runtime/viability ledgers and COPIES of the MEXC books are copied into <work>; the owner's server (8792), books,
credentials and sessions are never touched. Starts the real launcher, checks, sends a genuine console Ctrl+C, restarts and
checks again (helpers adapted from tests/e2e_isolated_instance.py). Only public GET traffic leaves the machine.
"""
import http.cookiejar
import json
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

src, work = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
port = int(sys.argv[3]) if len(sys.argv) > 3 else 8795
PY = sys.executable
root = work / 'repo' / 'candidata'
origin = f'http://127.0.0.1:{port}'
PASSWORD = 'prueba-aislada-viabilidad-2026'
log = []


def step(name, ok, **info):
    log.append(dict(step=name, ok=bool(ok), at=datetime.now(timezone.utc).isoformat(), **info))
    print(('PASS ' if ok else 'FAIL ') + name, json.dumps(info, default=str, ensure_ascii=False)[:500], flush=True)
    return ok


# ---- isolated copy ----------------------------------------------------------------------------------------------------
work.mkdir(parents=True)
sys.path.insert(0, str(src))
from integrated.launcher import CODE_PACKAGES  # noqa: E402
sys.path.remove(str(src))
for name in set(CODE_PACKAGES) | {'config', 'strategy', 'risk', 'data', 'monitoring', 'deployment'}:
    if (src / name).exists():
        shutil.copytree(src / name, root / name, ignore=shutil.ignore_patterns('__pycache__', 'runtime', 'test-output', '*.local.json', 'okx-demo-history'))
for f in ('Abrir-Paper.cmd', 'AGENTS.md'):
    shutil.copy2(src / f, root / f)
shutil.copy2(src / 'config' / 'mexc-sim.local.json', root / 'config' / 'mexc-sim.local.json')      # simulation profile only, no secrets
shutil.copytree(src / 'runtime' / 'viability', root / 'runtime' / 'viability')
for m in ('spot', 'futures'):
    dst = root / 'runtime' / 'mexc' / f'sim-{m}'
    dst.mkdir(parents=True)
    for p in (src / 'runtime' / 'mexc' / f'sim-{m}').glob('*.sqlite3'):
        s = sqlite3.connect(f'file:{p}?mode=ro', uri=True)
        d = sqlite3.connect(dst / p.name)
        s.backup(d)                                   # consistent copy (includes the WAL), source opened read-only
        d.close()
        s.close()
auth_file = work / 'repo' / 'config' / 'dashboard-auth.local.json'
auth_file.parent.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(root))
from dashboard.auth import create_auth  # noqa: E402  (the COPIED code)
from integrated.launcher import code_fingerprint  # noqa: E402
create_auth(auth_file, PASSWORD)
DISK_FP = code_fingerprint(root)
sys.path.remove(str(root))


class Client:
    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.csrf = None

    def call(self, path, body=None, raw=False):
        headers = {'Origin': origin}
        if body is not None:
            headers['Content-Type'] = 'application/json'
            if self.csrf:
                headers['X-CSRF-Token'] = self.csrf
        req = urllib.request.Request(origin + path, data=None if body is None else json.dumps(body).encode(), headers=headers)
        try:
            with self.opener.open(req, timeout=60) as r:
                data = r.read()
                return data if raw else json.loads(data)
        except urllib.error.HTTPError as error:
            return dict(_status=error.code)

    def login(self):
        self.csrf = self.call('/api/session/login', dict(password=PASSWORD)).get('csrf')


def ps(script):
    return subprocess.run(['powershell', '-NoProfile', '-Command', script], capture_output=True, text=True).stdout.strip()


def start(n):
    logf = work / f'server-{n}.log'
    cmd = f'cmd /c "set BROWSER=cmd /c rem %s&& "{PY}" -B -X utf8 -m integrated.launcher --port {port} --auth-file "{auth_file}" > "{logf}" 2>&1"'
    pid = ps("$si = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}; "
             f"$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{{CommandLine='{cmd}'; CurrentDirectory='{root}'; ProcessStartupInformation=$si}}; $r.ProcessId")
    pid = int(pid.split()[-1])
    end = time.time() + 120
    while time.time() < end:
        try:
            with urllib.request.urlopen(origin + '/api/build', timeout=3) as r:
                return pid, json.loads(r.read())
        except OSError:
            time.sleep(1)
    raise SystemExit('server did not start: ' + logf.read_text(encoding='utf-8', errors='replace')[-1500:])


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
    return dict(helper_exit=r.returncode, processes_gone=not any(alive(x) for x in pids), seconds=round(time.time() - t0, 1))


def snapshot():
    out = {}
    for m in ('spot', 'futures'):
        db = sqlite3.connect(f"file:{root / 'runtime' / 'mexc' / f'sim-{m}' / 'ledger.sqlite3'}?mode=ro", uri=True)
        out[m] = dict(balance=db.execute('select amount from balances').fetchone()[0], fills=db.execute('select count(*) from fills').fetchone()[0],
                      lots=db.execute('select count(*) from lots').fetchone()[0], positions=db.execute('select count(*) from positions').fetchone()[0])
        db.close()
    for p in sorted((root / 'runtime' / 'viability').glob('*/ledger.sqlite3')):
        db = sqlite3.connect(f'file:{p}?mode=ro', uri=True)
        out[p.parent.name] = dict(integrity=db.execute('pragma integrity_check').fetchone()[0],
                                  decisions=db.execute('select count(*) from decisions').fetchone()[0], equity=db.execute('select count(*) from equity').fetchone()[0])
        db.close()
    return out


def check_viability(c, tag):
    v = c.call('/api/viability')
    st = v.get('strategies', [])
    frozen = json.loads((root / 'viability' / 'frozen.json').read_text(encoding='utf-8'))
    step(f'{tag} /api/viability: 8 frozen trackers, real money off', len(st) == len(frozen['strategies']) == 8 and v.get('real_money') is False,
         ids=[s['id'] for s in st])
    step(f'{tag} replay deterministic and no data errors', all(not s['replay']['mismatches'] for s in st), errors=[s['last_error'] for s in st if s['last_error']])
    step(f'{tag} origin kept: pre-freeze day not counted as prospective', all(s['decisions_by_origin'].get('previa_congelacion') == 1 for s in st),
         origins={s['id']: s['decisions_by_origin'] for s in st}, prospective={s['id']: s['prospective_days'] for s in st})
    step(f'{tag} not approved candidates are not the operating policy', all('aprobada 1–4' not in s['role'] for s in st)
         and 'mexc-rules' in json.dumps(c.call('/api/mexc/state').get('policy', {})), roles=sorted({s['role'] for s in st}))
    return v


def check_mexc_off(c, tag):
    s = c.call('/api/mexc/state')
    sessions = {m: s['markets'][m].get('session') for m in ('spot', 'futures')}
    step(f'{tag} MEXC: observation off, no session resumed by itself, simulated only', not s.get('observing') and not any(s['markets'][m].get('entries') for m in ('spot', 'futures')),
         sessions=sessions, mode=s.get('mode'))


before = snapshot()
pid, build = start(0)
step('1 loaded code = code on disk (includes viability)', build['code'] == DISK_FP, loaded=build['code'][:16], disk=DISK_FP[:16], release=build.get('release'))
c = Client()
step('2 /api/viability requires a session', c.call('/api/viability').get('_status') == 401)
c.login()
served = c.call('/viability.js', raw=True)
step('3 viability.js served = file on disk', served == (root / 'integrated' / 'static' / 'viability.js').read_bytes())
check_viability(c, '4')
check_mexc_off(c, '5')
time.sleep(20)                                        # let the worker run one step (no new closed UTC day expected → nothing added)
mid = snapshot()
step('6 worker step: no duplicate or extra decisions, ledgers intact', all(mid[k] == before[k] for k in before if k not in ('spot', 'futures')), after=mid)
stop1 = ctrl_c(pid)
step('7 genuine Ctrl+C: server and children exited', stop1['processes_gone'], **stop1)
after1 = snapshot()
step('8 MEXC books identical after start/stop (balances, fills, lots, positions)', all(after1[m] == before[m] for m in ('spot', 'futures')), before={m: before[m] for m in ('spot', 'futures')})
pid, build = start(1)
step('9 restart: same code', build['code'] == DISK_FP)
c = Client()
c.login()
check_viability(c, '10')
check_mexc_off(c, '11')
stop2 = ctrl_c(pid)
step('12 second genuine Ctrl+C', stop2['processes_gone'], **stop2)
final = snapshot()
step('13 everything intact after two cycles', final == before or all(final[m] == before[m] for m in ('spot', 'futures')), final=final)
(work / 'report.json').write_text(json.dumps(dict(at=datetime.now(timezone.utc).isoformat(), port=port, steps=log,
                                                  all_pass=all(x['ok'] for x in log)), indent=1, ensure_ascii=False), encoding='utf-8')
print('ALL PASS' if all(x['ok'] for x in log) else 'SOME FAIL', work / 'report.json')
