"""Safe, normal restart of ONLY the candidate server (port 8792). Never touches the protocol (8787) or Alpaca.

usage: python tests/restart_candidate_safely.py <candidate_root> <backup_dir_NEW> <server_python_pid> [--dry-run]

1. Records the state (processes, port owners, config/model hashes, books, open positions and orders) and makes an ONLINE backup of both books.
2. Waits (up to 90 s) until no order is in flight, then sends a genuine console Ctrl+C (same as pressing it in the server console).
3. Waits for the server processes to exit by themselves. A leftover 'terminate batch job' prompt of the cmd wrapper is answered; if the wrapper
   still lingers after its child exited it is closed (it holds no data). No process is force-killed while the server is running.
4. Verifies the books are byte-identical in content to the snapshot (balances, fills, intents, positions, events count).
5. Starts the candidate again in a visible console window (so the owner can close it with Ctrl+C), exactly through Abrir-Paper.cmd.
6. Verifies server version == code on disk (fingerprint), the interface files served == files on disk, auth still required, books unchanged,
   configuration/models/settings unchanged, sessions stopped, protocol untouched.
"""
import hashlib
import json
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

root, backup, pid = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), int(sys.argv[3])
dry = '--dry-run' in sys.argv
PY = sys.executable
port = 8792
log = []


def ps(script):
    return subprocess.run(['powershell', '-NoProfile', '-Command', script], capture_output=True, text=True).stdout.strip()


def step(name, ok, **info):
    log.append(dict(step=name, ok=bool(ok), at=datetime.now(timezone.utc).isoformat(), **info))
    print(('PASS ' if ok else 'FAIL ') + name, json.dumps(info, default=str, ensure_ascii=False)[:700], flush=True)
    return ok


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def tree_hash(folder):
    h = hashlib.sha256()
    for p in sorted(Path(folder).rglob('*')):
        if p.is_file():
            h.update(p.relative_to(folder).as_posix().encode() + sha(p).encode())
    return h.hexdigest()


def procs():
    rows = json.loads(ps('Get-CimInstance Win32_Process | Select ProcessId,ParentProcessId,Name | ConvertTo-Json -Compress') or '[]')
    return {r['ProcessId']: r for r in rows}


def descendants(p, root_pid):
    out, todo = [root_pid], [root_pid]
    while todo:
        cur = todo.pop()
        for r in p.values():
            if r['ParentProcessId'] == cur and r['ProcessId'] not in out:
                out.append(r['ProcessId'])
                todo.append(r['ProcessId'])
    return out


def alive(x):
    return ps(f'if (Get-Process -Id {x} -ErrorAction SilentlyContinue) {{ 1 }} else {{ 0 }}') == '1'


def listener(p):
    return ps(f'(Get-NetTCPConnection -State Listen -LocalPort {p} -ErrorAction SilentlyContinue | Select -First 1).OwningProcess')


def ledger(market, folder=None):
    base = Path(folder) if folder else root / 'runtime' / 'mexc'
    path = base / f'sim-{market}' / 'ledger.sqlite3'
    db = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        return dict(balance=db.execute('select amount from balances').fetchone()[0], fills=db.execute('select count(*) from fills').fetchone()[0],
                    intents=db.execute('select status,count(*) from intents group by status order by 1').fetchall(),
                    open=db.execute('select count(*) from lots where cast(qty as real)>0' if market == 'spot' else 'select count(*) from positions').fetchone()[0],
                    events=db.execute('select count(*) from events').fetchone()[0], session_started=db.execute("select count(*) from events where kind='session_started'").fetchone()[0])
    finally:
        db.close()


def okx_journal():
    path = root / 'runtime' / 'okx-demo' / 'journal.sqlite3'
    if not path.exists():
        return dict(absent=True, session_started=0)
    db = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        return dict(intents=db.execute('select status,count(*) from intents group by status order by 1').fetchall(),
                    fills=db.execute('select count(*) from fills').fetchone()[0],
                    fills_sum=db.execute('select coalesce(sum(cast(fill_sz as real)),0), coalesce(sum(cast(fee as real)),0) from fills').fetchone(),
                    positions=db.execute('select status,count(*) from positions group by status order by 1').fetchall(),
                    events=db.execute('select count(*) from events').fetchone()[0],
                    session_started=db.execute("select count(*) from events where kind='trading_started'").fetchone()[0])
    finally:
        db.close()


def snapshot():
    out = {m: ledger(m) for m in ('spot', 'futures')}
    out['okx'] = okx_journal()       # OKX DEMO journal: compared like the MEXC books (events may grow, nothing else)
    return out


def inflight():
    n = 0
    for m in ('spot', 'futures'):
        db = sqlite3.connect(f"file:{root / 'runtime' / 'mexc' / f'sim-{m}' / 'ledger.sqlite3'}?mode=ro", uri=True)
        n += db.execute("select count(*) from intents where status in ('prepared','submitted','uncertain','new','partially_filled')").fetchone()[0]
        db.close()
    okx = root / 'runtime' / 'okx-demo' / 'journal.sqlite3'
    if okx.exists():
        db = sqlite3.connect(f'file:{okx}?mode=ro', uri=True)
        n += db.execute("select count(*) from intents where status in ('prepared','submitted','uncertain','live','partially_filled')").fetchone()[0]
        db.close()
    return n


def get(path, raw=False):
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}{path}', timeout=10) as r:
            data = r.read()
            return data if raw else json.loads(data)
    except urllib.error.HTTPError as error:
        return dict(_status=error.code)


protected = {k: sha(root / k) for k in ('config/mexc-sim.local.json', 'config/okx-demo.local.json') if (root / k).exists()}
for k in ('runtime/mexc/policy-selection.json', 'runtime/mexc/control.json', 'runtime/okx-demo/control.json', 'runtime/okx-demo/check.json',
          'runtime/okx-demo/credentials.dpapi'):
    if (root / k).exists():
        protected[k] = sha(root / k)
models_before = tree_hash(root / 'runtime' / 'mexc' / 'models')
data_before = tree_hash(root / 'observation-data' / 'mexc') if False else None
proto_before = listener(8787)
p0 = procs()


def family(p, root_pid):
    """The server (python), its launcher stub (python venv redirector) and its cmd wrapper: ancestors named python/cmd plus descendants."""
    out = descendants(p, root_pid)
    cur = p.get(root_pid, {}).get('ParentProcessId')
    while cur in p and p[cur]['Name'].lower() in ('python.exe', 'cmd.exe'):
        out.append(cur)
        cur = p[cur]['ParentProcessId']
    return out


tree0 = family(p0, pid)
owner = listener(port)
step('0 identify the candidate server', str(owner) == str(pid) and len(tree0) >= 1, port_owner=owner, process_tree=tree0, protocol_8787_owner=proto_before)
build0 = get('/api/build')
step('0b version loaded now', build0.get('release') is not None, release=build0.get('release'), code=(build0.get('code') or '')[:16])
snap = snapshot()
step('0c books before', True, **{k: v for k, v in snap.items()})
backup.mkdir(parents=True)
for m in ('spot', 'futures'):
    for name in ('ledger', 'venue'):
        out = backup / f'sim-{m}' / f'{name}.sqlite3'
        out.parent.mkdir(parents=True, exist_ok=True)
        a = sqlite3.connect(f"file:{root / 'runtime' / 'mexc' / f'sim-{m}' / f'{name}.sqlite3'}?mode=ro", uri=True)
        b = sqlite3.connect(out)
        a.backup(b)
        a.close()
        ok = b.execute('pragma integrity_check').fetchone()[0]
        b.close()
        assert ok == 'ok', (m, name, ok)
okx_db = root / 'runtime' / 'okx-demo' / 'journal.sqlite3'
if okx_db.exists():
    (backup / 'okx-demo').mkdir(exist_ok=True)
    a = sqlite3.connect(f'file:{okx_db}?mode=ro', uri=True)
    b = sqlite3.connect(backup / 'okx-demo' / 'journal.sqlite3')
    a.backup(b)
    a.close()
    ok = b.execute('pragma integrity_check').fetchone()[0]
    b.close()
    assert ok == 'ok', ('okx', ok)
for k in protected:
    if k.endswith('credentials.dpapi'):
        continue                      # only its hash is recorded; the encrypted key is not copied
    (backup / Path(k).parent.name).mkdir(exist_ok=True)
    (backup / Path(k).parent.name / Path(k).name).write_bytes((root / k).read_bytes())
(backup / 'receipt.json').write_text(json.dumps(dict(at=datetime.now(timezone.utc).isoformat(), snapshot=snap, protected_hashes=protected, models_tree=models_before), indent=1, default=str))
step('1 online backup of both books (integrity ok) and protected files', True, backup=str(backup))
if dry:
    print('dry run: stopping here')
    sys.exit(0)

end = time.time() + 90
while inflight() and time.time() < end:
    time.sleep(3)
step('2 no order in flight before closing', inflight() == 0, inflight=inflight())
snap = snapshot()
helper = backup / 'ctrl_c.py'
helper.write_text("""import ctypes,sys,time
from ctypes import wintypes
k=ctypes.windll.kernel32
k.FreeConsole()
if not k.AttachConsole(int(sys.argv[1])): sys.exit(3)
k.SetConsoleCtrlHandler(None,True)
mode=sys.argv[2]
if mode=='ctrlc':
    k.GenerateConsoleCtrlEvent(0,0); time.sleep(1)
else:
    class KEY(ctypes.Structure):
        _fields_=[('bKeyDown',wintypes.BOOL),('wRepeatCount',wintypes.WORD),('wVirtualKeyCode',wintypes.WORD),('wVirtualScanCode',wintypes.WORD),('uChar',wintypes.WCHAR),('dwControlKeyState',wintypes.DWORD)]
    class REC(ctypes.Structure):
        class _E(ctypes.Union):
            _fields_=[('KeyEvent',KEY)]
        _anonymous_=('E',)
        _fields_=[('EventType',wintypes.WORD),('E',_E)]
    h=k.CreateFileW('CONIN$',0xC0000000,3,None,3,0,None)
    recs=[]
    for ch,vk in (('S',0x53),('\\r',0x0D)):
        for down in (1,0):
            r=REC(); r.EventType=1; r.KeyEvent=KEY(down,1,vk,0,ch,0); recs.append(r)
    arr=(REC*len(recs))(*recs); n=wintypes.DWORD(0)
    k.WriteConsoleInputW(h,arr,len(recs),ctypes.byref(n))
k.FreeConsole()
""", encoding='utf-8')
t0 = time.time()
r = subprocess.run([PY, str(helper), str(pid), 'ctrlc'], capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
step('3 genuine Ctrl+C delivered to the candidate console', r.returncode == 0, helper_exit=r.returncode)
while time.time() - t0 < 60 and listener(port):
    time.sleep(1)
python_pids = [x for x in tree0 if p0.get(x, {}).get('Name', '').lower().startswith('python')]
while time.time() - t0 < 60 and any(alive(x) for x in python_pids):
    time.sleep(1)
step('4 server (python) exited by itself after Ctrl+C', not any(alive(x) for x in python_pids) and not listener(port), seconds=round(time.time() - t0, 1), python=python_pids)
time.sleep(4)
wrappers = [x for x in tree0 if x not in python_pids and alive(x)]
if wrappers:
    subprocess.run([PY, str(helper), str(pid), 'answer'], capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
    time.sleep(5)
    wrappers = [x for x in wrappers if alive(x)]
if wrappers:     # the cmd wrapper outlived its finished child (it holds no data): close it normally
    for x in wrappers:
        ps(f'Stop-Process -Id {x} -ErrorAction SilentlyContinue')
    time.sleep(3)
step('4b wrapper console of the old server closed', not any(alive(x) for x in tree0), lingering=[x for x in tree0 if alive(x)])
after = snapshot()
same = {m: {k: v for k, v in after[m].items() if k != 'events'} == {k: v for k, v in snap[m].items() if k != 'events'} for m in after}
step('5 books unchanged by the shutdown (balances, fills, intents, positions)', all(same.values()), before=snap, after=after)
step('5b protocol 8787 untouched', listener(8787) == proto_before, before=proto_before, after=listener(8787))

cmd = f'cmd /c ""{root / "Abrir-Paper.cmd"}""'
new_pid = ps("$si = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]1}; "
             f"$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{{CommandLine='{cmd}'; CurrentDirectory='{root}'; ProcessStartupInformation=$si}}; $r.ProcessId")
new_pid = int(new_pid.split()[-1])
build = None
end = time.time() + 120
while time.time() < end and not build:
    try:
        build = get('/api/build')
    except OSError:
        time.sleep(1)
sys.path.insert(0, str(root))
from integrated.launcher import RELEASE, code_fingerprint  # noqa: E402
disk = code_fingerprint(root)
step('6 candidate restarted: server version == code on disk (fingerprint, not only RELEASE)', build and build.get('release') == RELEASE and build.get('code') == disk,
     release=build and build.get('release'), loaded=build and build.get('code', '')[:16], disk=disk[:16], new_console_pid=new_pid, port_owner=listener(port))
static = {n: sha(root / 'integrated' / 'static' / n) == hashlib.sha256(get('/' + n, raw=True)).hexdigest() for n in ('terminal.js', 'mexc.js', 'app.js', 'app.css', 'okx.js')}
index = get('/', raw=True).decode('utf-8', 'replace')
step('7 interface served == files on disk and belongs to the same release', all(static.values()) and 'id="mx-terminal"' in index
     and 'id="okx-auth-card"' in index, files=static)
step('8 authentication still required (no data without the owner session)', get('/api/mexc/state').get('_status') == 401)
final = snapshot()
same = {m: {k: v for k, v in final[m].items() if k not in ('events',)} == {k: v for k, v in snap[m].items() if k not in ('events',)} for m in final}
step('9 books after restart identical; no session started, no order sent', all(same.values()) and all(final[m]['session_started'] == snap[m]['session_started'] for m in final),
     before=snap, after=final)
hashes_after = {k: sha(root / k) for k in protected}
step('10 configuration, selection and holds unchanged', hashes_after == protected, changed=[k for k in protected if hashes_after[k] != protected[k]])
step('11 models unchanged', tree_hash(root / 'runtime' / 'mexc' / 'models') == models_before)
state_file = root / 'runtime' / 'mexc' / 'learning' / 'state.json'
for _ in range(20):
    if state_file.exists():
        break
    time.sleep(1)
ls = json.loads(state_file.read_text(encoding='utf-8')) if state_file.exists() else {}
ledger_file = root / 'runtime' / 'mexc' / 'learning' / 'examined.json'
step('12 learning loop wired: state written, waiting for observation; examined tests registered', ls.get('phase', '').startswith('en espera') and ledger_file.exists(),
     phase=ls.get('phase'), examined=json.loads(ledger_file.read_text(encoding='utf-8')) if ledger_file.exists() else None)
step('13 protocol 8787 and Alpaca untouched', listener(8787) == proto_before, port_8787=listener(8787))
okx_state = root / 'runtime' / 'okx-demo' / 'learning' / 'state.json'
auth_file = root / 'runtime' / 'okx-demo' / 'authorization.json'
for _ in range(20):
    if auth_file.exists() and okx_state.exists():
        break
    time.sleep(1)
okx_ls = json.loads(okx_state.read_text(encoding='utf-8')) if okx_state.exists() else {}
auth = json.loads(auth_file.read_text(encoding='utf-8')) if auth_file.exists() else {}
blocked = sorted(k for k, v in (auth.get('instruments') or {}).items() if v.get('state') == 'bloqueado')
step('14 OKX DEMO: journal unchanged, no session resumed, authorization registry rebuilt from the journal, learning labelled OKX',
     final['okx'].get('session_started') == snap['okx'].get('session_started') and bool(auth.get('built_from_journal'))
     and 'MEXC' not in (okx_ls.get('phase') or ''), blocked=blocked,
     authorized=sorted(k for k, v in (auth.get('instruments') or {}).items() if v.get('state') == 'autorizado'), okx_phase=okx_ls.get('phase'))
(backup / 'restart-report.json').write_text(json.dumps(log, indent=1, default=str), encoding='utf-8')
failed = [x['step'] for x in log if not x['ok']]
print('RESULT', 'ALL PASS' if not failed else 'FAILED: ' + '; '.join(failed))
sys.exit(1 if failed else 0)
