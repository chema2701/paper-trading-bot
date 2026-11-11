"""Explicit consultation entry point; never activates the registered protocol."""
import argparse
import shutil
import sys
from pathlib import Path

from dashboard.auth import Auth
from multiasset.settings import load_settings
from observation.common import ObservationError, safe_path
from observation.model import inspect_model
from .capture import VerifiedCapture, member
from .server import ConsultationServer
from .service import ConsultationService

ROOT = Path(__file__).resolve().parent.parent


def main(argv=None):
    parser = argparse.ArgumentParser(description='MLP local verificado. Solo consulta, sin mercado, órdenes ni escritor.')
    sub = parser.add_subparsers(dest='command', required=True)
    serve = sub.add_parser('serve')
    source = serve.add_mutually_exclusive_group(required=True)
    source.add_argument('--capture', help='Captura INMUTABLE con manifest_captura.json; nunca un diario activo')
    source.add_argument('--empty', action='store_true', help='Solo arquitectura real; valores y predicciones desconocidos')
    serve.add_argument('--auth-file', required=True, help='Archivo de autenticación existente; no se copia ni modifica')
    serve.add_argument('--port', type=int, default=8791)
    serve.add_argument('--origin', help='Origen HTTPS privado previamente configurado; no configura Tailscale')
    copy = sub.add_parser('import-capture', help='Verificar y copiar una captura publicada a una carpeta NUEVA')
    copy.add_argument('--source', required=True)
    copy.add_argument('--output', required=True)
    args = parser.parse_args(argv)
    server = service = None
    try:
        if args.command=='import-capture':
            capture = VerifiedCapture(args.source)
            dest = safe_path(args.output).resolve()
            if dest.exists() or dest.is_relative_to(capture.root) or capture.root.is_relative_to(dest):
                raise ObservationError('new_independent_destination_required')
            dest.mkdir(parents=True)
            names = [item['path'] for item in capture.manifest['files']]
            names += ['manifest_captura.json', 'referencia_congelada.json']
            for name in names:
                target = member(dest, name)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(member(capture.root, name), target)
            VerifiedCapture(dest)
            print('Captura copiada y verificada. Sin red ni cambios a la fuente.')
            return 0
        if not 1024 <= args.port <= 65535 or args.port==8787:
            raise ObservationError('use_dedicated_consultation_port')
        run = ROOT/'research/experiments/v1-iex-20261108'
        inspect_model(run)
        capture = VerifiedCapture(args.capture) if args.capture else None
        service = ConsultationService(load_settings(ROOT/'config/multiasset.example.json'), run, capture)
        server = ConsultationServer(args.port, service, Auth(args.auth_file), args.origin)
        print(f'Consulta MLP: http://127.0.0.1:{server.server_port} · NO OPERAR', flush=True)
        print('Captura fija; sin trabajador, diario escritor, mercado o activación de protocolo. Ctrl+C para cerrar.', flush=True)
        server.serve_forever(poll_interval=.2)
    except KeyboardInterrupt:
        print('Consulta cerrada; la instancia de evaluación no se modifica.')
    except Exception:
        print('Consulta no disponible: comprueba captura, artefactos, entorno, autenticación y puerto independiente. No se muestran rutas privadas.', file=sys.stderr)
        return 2
    finally:
        if server:
            server.server_close()
        if service:
            service.close()
    return 0


if __name__=='__main__':
    sys.exit(main())
