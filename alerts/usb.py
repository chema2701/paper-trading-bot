"""USB tunnel for pairing: `adb reverse tcp:8792 tcp:8792` lets the phone reach 127.0.0.1:8792 of THIS computer
through the USB cable only. Nothing listens on the local network and the dashboard keeps its own login."""
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def adb_path():
    env = os.environ.get('PAPER_ADB')
    if env:
        return Path(env)
    return ROOT.parents[3] / 'android-toolchain' / 'sdk' / 'platform-tools' / ('adb.exe' if os.name == 'nt' else 'adb')


def _run(args, timeout=15):
    adb = adb_path()
    if not adb.is_file():
        raise ValueError(f'adb no encontrado en {adb}')
    flags = 0x08000000 if os.name == 'nt' else 0          # CREATE_NO_WINDOW
    result = subprocess.run([str(adb)] + args, capture_output=True, text=True, timeout=timeout, creationflags=flags)
    return result.returncode, (result.stdout + result.stderr).strip()


def devices():
    code, out = _run(['devices', '-l'])
    rows = [line for line in out.splitlines()[1:] if line.strip() and not line.startswith('*')]
    return [dict(serial=r.split()[0], state=r.split()[1] if len(r.split()) > 1 else '?',
                 model=next((p[6:] for p in r.split() if p.startswith('model:')), '')) for r in rows]


def reverse(port=8792):
    found = devices()
    ready = [d for d in found if d['state'] == 'device']
    if not ready:
        hint = ('Teléfono conectado pero sin autorizar: acepta «¿Permitir depuración USB?» en el teléfono'
                if any(d['state'] == 'unauthorized' for d in found) else
                'No hay teléfono con depuración USB conectado')
        raise ValueError(hint)
    if len(ready) > 1:
        raise ValueError('Hay más de un dispositivo Android conectado; deja solo el teléfono a vincular')
    code, out = _run(['-s', ready[0]['serial'], 'reverse', f'tcp:{port}', f'tcp:{port}'])
    if code:
        raise ValueError(f'adb reverse falló: {out[:200]}')
    return dict(device=ready[0]['model'] or ready[0]['serial'], port=port,
                note='Túnel USB activo: el teléfono alcanza 127.0.0.1:%d de esta computadora solo por el cable.' % port)
