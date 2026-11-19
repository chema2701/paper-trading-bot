"""Local startup diagnostics before importing the scientific stack."""
import argparse
import http.client
import importlib.metadata
import json
import socket
import sys
import webbrowser
from pathlib import Path

RELEASE='paper-20261118-workspace-v1'
ROOT=Path(__file__).resolve().parents[1]


def launch(argv=None):
    parser=argparse.ArgumentParser(description='Abrir candidata PAPER sin duplicar procesos')
    parser.add_argument('--port',type=int);parser.add_argument('--demo',action='store_true');parser.add_argument('--origin')
    mobile=parser.add_mutually_exclusive_group();mobile.add_argument('--revisar-movil',action='store_true');mobile.add_argument('--confirmar-ruta-privada',action='store_true')
    args,extra=parser.parse_known_args(argv)
    if args.port is None:args.port=8793 if args.demo else 8792
    if args.revisar_movil or args.confirmar_ruta_privada:
        from .mobile import configure
        configure(args.confirmar_ruta_privada);return 0
    if args.port in (8787,8791) or not 1024<=args.port<=65535:raise ValueError('Puerto reservado o inválido')
    origin=args.origin or f'http://127.0.0.1:{args.port}'
    import errno
    occupied=False
    with socket.socket() as probe:
        if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):
            probe.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        try:probe.bind(('127.0.0.1',args.port))
        except OSError as error:
            if error.errno not in (errno.EADDRINUSE,errno.EACCES,10048,10013):raise
            occupied=True
    if occupied:
        conn=http.client.HTTPConnection('127.0.0.1',args.port,timeout=3)
        try:
            conn.request('GET','/api/build');reply=conn.getresponse()
            if reply.status!=200:raise ValueError('instancia anterior u otro servicio')
            build=json.loads(reply.read(2048))
            if any(build.get(k)!=value for k,value in dict(application='candidata-paper',release=RELEASE,origin=origin,simulation=args.demo).items()):raise ValueError('origen, versión o modo distintos')
        except (ValueError,OSError,http.client.HTTPException) as error:
            raise ValueError(f'Puerto {args.port} ocupado ({error}). Cierra solo la consola de la candidata anterior con Ctrl+C. Conserva el protocolo en 8787.') from None
        finally:conn.close()
        print('Candidata ya abierta: '+origin,flush=True);webbrowser.open(origin);return 0
    for line in (ROOT/'research/requirements.lock.txt').read_text(encoding='utf-8-sig').splitlines():
        if '==' not in line or line.startswith('#'):continue
        name,expected=line.strip().split('==',1)
        try:actual=importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:actual='ausente'
        if actual!=expected:raise ValueError(f'Dependencia {name}: se requiere {expected}, instalada {actual}. Usa el entorno de investigación de CONTINUAR.md.')
    from .__main__ import main
    return main(['serve','--open-browser','--port',str(args.port),'--origin',origin]+(['--demo'] if args.demo else [])+extra)


if __name__=='__main__':
    try:sys.exit(launch())
    except (ValueError,ImportError,OSError) as error:
        print('Arranque detenido:',error,file=sys.stderr);sys.exit(2)
