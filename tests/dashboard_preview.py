"""Disposable loopback QA; no connected source or Alpaca credentials accepted.

PUBLIC test password: solo-vista-local-sintetica. Production startup uses
dashboard configure-auth/serve, never this helper.
"""
import argparse
import json
import os
import socket
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path


def install_qa_audit(output):
    output = output.resolve()
    def writable(path):
        if not isinstance(path, int) and not Path(os.fsdecode(path)).resolve().is_relative_to(output):
            raise PermissionError('QA: escritura fuera de su carpeta temporal')
    def audit(event, args):
        if event in {'sqlite3.connect', 'subprocess.Popen', 'os.system', 'os.exec', 'os.posix_spawn'}:
            raise PermissionError('QA: base/proceso prohibido')
        if event in {'socket.connect', 'socket.bind'}:
            address = args[1]
            if not isinstance(address, tuple) or address[0] != '127.0.0.1':
                raise PermissionError('QA: solo loopback IPv4')
        if event in {'socket.getaddrinfo', 'socket.gethostbyname'} and args[0] not in {'127.0.0.1', 'localhost'}:
            raise PermissionError('QA: resolución externa prohibida')
        if event == 'open':
            path, mode, flags = args
            if not isinstance(path, int):
                target = Path(os.fsdecode(path)).resolve()
                if (target.name.lower().endswith('.local.json') or target.name.lower().startswith('.env')) and not target.is_relative_to(output):
                    raise PermissionError('QA: no leer configuraciones locales ni credenciales')
            if (mode and any(c in mode for c in 'wax+')) or flags & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_APPEND|os.O_TRUNC):
                writable(path)
        elif event in {'os.mkdir', 'os.remove', 'os.rmdir', 'os.chmod', 'os.truncate'}:
            writable(args[0])
        elif event in {'os.rename', 'os.replace', 'os.link', 'os.symlink'}:
            writable(args[0]); writable(args[1])
    sys.addaudithook(audit)


def self_check(output):
    denied = []
    actions = {
        'sqlite': lambda: sqlite3.connect(':memory:'),
        'credential_read': lambda: (output.parent/'nonexistent.local.json').read_text(),
        'outside_write': lambda: (output.parent/'qa-write-forbidden.txt').write_text('forbidden'),
        'rename_outside': lambda: os.rename(output.parent/'absent', output/'absent'),
        'child_process': lambda: subprocess.Popen([sys.executable, '-c', 'pass']),
        'external_dns': lambda: socket.getaddrinfo('example.invalid', 443),
    }
    for name, action in actions.items():
        try:
            action()
        except PermissionError:
            denied.append(name)
        else:
            raise RuntimeError('La política QA no bloqueó '+name)
    with socket.socket() as probe:
        try:
            probe.connect(('192.0.2.1', 9))
        except PermissionError:
            denied.append('external_connect')
        else:
            raise RuntimeError('La política QA permitió red externa')
    result = dict(passed=True, blocked=denied, credentials_loaded=False, external_requests=0)
    (output/'qa-policy.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result), flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description='QA local aislada. No admite modo conectado.')
    parser.add_argument('repo', type=Path)
    parser.add_argument('output', type=Path, help='Carpeta temporal nueva; no copiar a la entrega')
    parser.add_argument('mode', choices=['historical', 'demo'])
    parser.add_argument('--snapshot', type=Path)
    parser.add_argument('--port', type=int, default=8787)
    parser.add_argument('--max-seconds', type=int, default=900)
    parser.add_argument('--self-check', action='store_true')
    args = parser.parse_args(argv)
    if not args.self_check and args.mode == 'historical' and args.snapshot is None:
        parser.error('historical requiere --snapshot')
    if args.mode == 'demo' and args.snapshot is not None:
        parser.error('demo no admite captura ni configuración paper')
    if not 1024 <= args.port <= 65535 or not 10 <= args.max_seconds <= 3600:
        parser.error('Puerto o duración QA inválidos')
    repo, output = args.repo.resolve(), args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(repo))
    install_qa_audit(output)
    if args.self_check:
        self_check(output)
        return 0
    from dashboard.auth import create_auth, Auth
    from dashboard.server import DashboardServer
    from dashboard.service import AnalysisService
    from dashboard.sources import DemoSource, SnapshotSource
    from multiasset.settings import Settings, example
    settings = Settings.parse(example())
    source = DemoSource(settings) if args.mode == 'demo' else SnapshotSource(args.snapshot, settings)
    authfile = output/'qa-auth.local.json'
    create_auth(authfile, 'solo-vista-local-sintetica')
    service = AnalysisService(source, settings, initial=source.fetch())
    server = DashboardServer(args.port, service, Auth(authfile))
    service.start_worker()
    def console_stop():
        for line in sys.stdin:
            if line.strip() == 'STOP':
                server.shutdown()
                break
    threading.Thread(target=console_stop, name='qa-console-stop', daemon=True).start()
    timer = threading.Timer(args.max_seconds, server.shutdown)
    timer.daemon = True
    timer.start()
    print(f'QA local: http://127.0.0.1:{server.server_port} · {args.mode} · red externa bloqueada', flush=True)
    print('Cerrar: STOP + Enter o Ctrl+C. Caducidad automática de la vista previa.', flush=True)
    try:
        server.serve_forever(poll_interval=.2)
    except KeyboardInterrupt:
        pass
    finally:
        timer.cancel()
        server.server_close()
        service.close()
        print('Vista previa QA detenida.', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
