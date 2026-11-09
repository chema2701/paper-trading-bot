"""Explicit local server/configuration entry point; no trading engine startup."""
import argparse
import getpass
import sys
from pathlib import Path

from broker.alpaca_paper import PaperError
from dashboard.auth import Auth, create_auth
from dashboard.server import DashboardServer
from dashboard.service import AnalysisService
from dashboard.sources import DemoSource, LiveSource, SnapshotSource
from multiasset.settings import load_settings

ROOT = Path(__file__).resolve().parent.parent


def main(argv=None):
    parser = argparse.ArgumentParser(description='Dashboard de consulta Alpaca Paper. Solo escucha en 127.0.0.1.')
    sub = parser.add_subparsers(dest='command', required=True)
    configure = sub.add_parser('configure-auth', help='Crear un hash de contraseña local, sin sobrescribir')
    configure.add_argument('--auth-file', default=str(ROOT/'config/dashboard-auth.local.json'))
    serve = sub.add_parser('serve', help='Iniciar el servidor local, con actualizaciones pausadas')
    serve.add_argument('--auth-file', default=str(ROOT/'config/dashboard-auth.local.json'))
    serve.add_argument('--settings', default=str(ROOT/'config/multiasset.example.json'))
    serve.add_argument('--snapshot', help='Carpeta de captura histórica con manifiesto SHA256')
    mode = serve.add_mutually_exclusive_group()
    mode.add_argument('--demo', action='store_true', help='Fuente simulada para probar el panel sin red externa')
    mode.add_argument('--paper-config', help='Archivo paper *.local.json existente; solo Python lo lee al iniciar actualización')
    serve.add_argument('--observe-model', action='store_true', help='Observación prospectiva del modelo congelado, sin cuenta ni órdenes')
    serve.add_argument('--model-run', default=str(ROOT/'research/experiments/v1-iex-20261108'))
    serve.add_argument('--observation-dir', default=str(ROOT/'observation-data/default'))
    serve.add_argument('--port', type=int, default=8787)
    serve.add_argument('--origin', help='Preparación de proxy HTTPS privado; no cambia la escucha loopback')
    args = parser.parse_args(argv)
    service, server = None, None
    try:
        if args.command == 'configure-auth':
            password = getpass.getpass('Contraseña del panel (mínimo 14 caracteres): ')
            confirmation = getpass.getpass('Repite la contraseña: ')
            if password != confirmation:
                raise PaperError('Las contraseñas no coinciden')
            create_auth(args.auth_file, password)
            print('Hash local creado. No se guardó la contraseña en texto claro.')
            return 0
        if not 1024 <= args.port <= 65535:
            raise PaperError('Puerto local inválido')
        settings = load_settings(args.settings)
        initial = None
        if args.snapshot:
            initial = SnapshotSource(args.snapshot, settings).fetch()
        if args.observe_model:
            if not args.paper_config or args.demo or args.snapshot:
                raise PaperError('Observación: requiere --paper-config y no admite --demo ni --snapshot')
            from observation.source import ObservationSource
            from observation.service import ObservationService
            source = ObservationSource(args.paper_config, settings, args.model_run, args.observation_dir)
        elif args.demo:
            source = DemoSource(settings)
            initial = source.fetch()
        elif args.paper_config:
            source = LiveSource(args.paper_config, settings, ROOT)
        elif args.snapshot:
            source = SnapshotSource(args.snapshot, settings)
        else:
            raise PaperError('Indica --snapshot, --demo o --paper-config')
        auth = Auth(args.auth_file)
        service = ObservationService(source, settings) if args.observe_model else AnalysisService(source, settings, initial=initial)
        server = DashboardServer(args.port, service, auth, origin=args.origin)
        service.start_worker()
        print(f'Panel de consulta: http://127.0.0.1:{server.server_port}', flush=True)
        print('Actualización pausada. Compras apagadas. Detener completamente: Ctrl+C.', flush=True)
        server.serve_forever(poll_interval=.2)
    except KeyboardInterrupt:
        print('Servidor detenido. No se canceló ninguna orden ni protección.')
    except Exception:
        print('No se pudo abrir el panel. Revisa autenticación, rutas y puerto; no se muestran detalles privados.', file=sys.stderr)
        return 2
    finally:
        if server:
            server.server_close()
        if service:
            service.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
