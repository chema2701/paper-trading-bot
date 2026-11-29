"""Dedicated entry point. Never imports main.py or runs an operational launcher."""
import argparse
import getpass
import json
import sys
import tempfile
from pathlib import Path

from broker.alpaca_paper import Config, PaperError, regular_path
from dashboard.auth import create_auth
from execution.accounting_lock import contexto_datos
from multiasset.ledger import database
from multiasset.settings import Settings, example
from neural_view.capture import VerifiedCapture
from neural_view.model import Inspector
from neural_view.service import ConsultationService
from observation.service import ObservationService
from .audit import Audit
from .broker import ManagedProvider
from .engine import CandidateEngine
from .learning import BatchRegistry
from .profile import settings
from .server import IntegratedServer, SessionAuth
from .service import IntegratedService
from .observation import IncrementalObservationSource
from .workspace import Workspace

ROOT=Path(__file__).resolve().parent.parent
RUN=ROOT/'research/experiments/v1-iex-20261108'
ALPACA_LOCK=('Alpaca en modo consulta: MEXC simulado es la plataforma operativa. No se envían nuevas operaciones a Alpaca; '
    'se conservan sus datos, posiciones y el lote SPY.')
# Carpeta común de los proyectos en el equipo del propietario (Documents/Codex). En otra ubicación (p. ej. un clon en CI)
# puede no haber tantos niveles: entonces se usa la carpeta padre y la ruta simplemente no existe, sin fallar al importar.
PROJECTS=ROOT.parents[3] if len(ROOT.parents)>3 else ROOT.parent
EXISTING_PAPER=PROJECTS/'2026-11-04/trading-bot-alpaca-paper-20261104/repositorio/config/alpaca-paper.local.json'


def read_config(path, root=ROOT):
    path=regular_path(path)
    if not path.name.endswith('.local.json'):raise PaperError('Archivo privado *.local.json requerido')
    raw=json.loads(path.read_text(encoding='utf-8-sig'))
    if set(raw)!={'account_id','key_id','secret','mode','base_url'}:raise PaperError('Configuración paper incompatible')
    config=Config(**raw,root=root);config.require_credentials()
    return config


def main(argv=None):
    p=argparse.ArgumentParser(description='Candidata integrada Alpaca PAPER; activación manual y arranque apagado')
    sub=p.add_subparsers(dest='command',required=True)
    auth=sub.add_parser('configure-auth');auth.add_argument('--auth-file',default=str(ROOT/'config/integrated-auth.local.json'))
    serve=sub.add_parser('serve');serve.add_argument('--port',type=int,default=8792)
    serve.add_argument('--origin');serve.add_argument('--demo',action='store_true')
    serve.add_argument('--open-browser',action='store_true')
    serve.add_argument('--auth-file',default=str(ROOT.parent/'config/dashboard-auth.local.json'))
    serve.add_argument('--paper-config',default=str(EXISTING_PAPER))
    serve.add_argument('--capture',default=str(ROOT.parent/'red-neuronal-v1/captura-20261109'))
    learn=sub.add_parser('train-candidate');learn.add_argument('--manifest',required=True)
    promote=sub.add_parser('promote-analysis');promote.add_argument('--version',required=True)
    sub.add_parser('rollback-analysis')
    prepare=sub.add_parser('prepare-account');prepare.add_argument('--source',required=True);prepare.add_argument('--paper-config',default=str(EXISTING_PAPER))
    review=sub.add_parser('account-review');review.add_argument('--output',required=True);review.add_argument('--paper-config',default=str(EXISTING_PAPER))
    backup=sub.add_parser('backup');backup.add_argument('--output',required=True)
    restore=sub.add_parser('restore-data');restore.add_argument('--source',required=True);restore.add_argument('--output',required=True)
    simulation=sub.add_parser('simulate');simulation.add_argument('--output',required=True);simulation.add_argument('--fractional',action='store_true')
    args=p.parse_args(argv)
    server=service=None
    try:
        if args.command=='configure-auth':
            first=getpass.getpass('Contraseña (14 caracteres como mínimo): ')
            if first!=getpass.getpass('Repetir contraseña: '):raise PaperError('Contraseñas distintas')
            create_auth(args.auth_file,first);print('Hash privado creado; contraseña no guardada.');return 0
        registry=BatchRegistry(ROOT,RUN)
        if args.command=='account-review':
            from .account_review import review
            config=read_config(args.paper_config)
            result=review(config,args.output,Path(args.paper_config).resolve().parent.parent/'runtime/alpaca-paper'/config.account_id)
            print(json.dumps(result,ensure_ascii=False));return 0
        if args.command=='train-candidate':
            report=registry.train(args.manifest);print(json.dumps(report,ensure_ascii=False));return 0
        if args.command=='promote-analysis':
            print(json.dumps(registry.promote(args.version),ensure_ascii=False));return 0
        if args.command=='rollback-analysis':
            print(json.dumps(registry.rollback(),ensure_ascii=False));return 0
        if args.command in {'backup','restore-data','prepare-account','simulate'}:
            from .recovery import backup_runtime,restore_data,prepare_account,demonstrate,demonstrate_fractional
            if args.command=='backup':print(json.dumps(backup_runtime(ROOT,args.output),ensure_ascii=False))
            elif args.command=='restore-data':print(json.dumps(restore_data(args.source,args.output),ensure_ascii=False))
            elif args.command=='prepare-account':prepare_account(args.source,read_config(args.paper_config));print('Libro preparado en destino nuevo; operaciones apagadas. Requiere conciliación/protecciones.')
            else:print(json.dumps((demonstrate_fractional if args.fractional else demonstrate)(args.output),ensure_ascii=False))
            return 0
        if not 1024<=args.port<=65535 or args.port in {8787,8791}:raise PaperError('Usa puerto independiente; 8787/8791 reservados a originales')
        with contexto_datos(ROOT/'runtime'/('integrated-demo-server-owner' if args.demo else 'integrated-server-owner'),timeout=0):
            consult_settings=Settings.parse(example())
            capture=VerifiedCapture(args.capture) if Path(args.capture).exists() else None
            consultation=ConsultationService(consult_settings,RUN,capture)
            observer=engine=None;configuration=[]
            if args.demo:
                from .simulation import SimulatedProvider,ACCOUNT,bootstrap
                from .fixtures import FixtureObserver
                directory=Path(tempfile.mkdtemp(prefix='demo-',dir=ROOT/'runtime'))
                provider=SimulatedProvider(Config(ACCOUNT,root=directory));bootstrap(provider)
                engine=CandidateEngine(provider,settings(True),clock=lambda:provider.now)
                observer=FixtureObserver(provider)
                audit=Audit(directory/'controls.sqlite3')
            else:
                if Path(args.paper_config).is_file():
                    try:
                        config=read_config(args.paper_config)
                        configuration.append(dict(name='Credenciales PAPER locales',ok=True,detail='Estructura privada válida; autenticación remota se comprueba por GET'))
                        source=IncrementalObservationSource(args.paper_config,consult_settings,RUN,ROOT/'observation-data/candidate-v1')
                        observer=ObservationService(source,consult_settings)
                        prepared=database(config).is_file()
                        configuration.append(dict(name='Libro independiente',ok=prepared,detail='Copia preparada; conserva movimientos' if prepared else 'Libro sin preparar: ejecutar prepare-account --source con el libro original; nunca sobrescribir'))
                        if prepared:
                            original=Path(args.paper_config).resolve().parent.parent/'runtime/alpaca-paper'/config.account_id
                            engine=CandidateEngine(ManagedProvider(config,settings()),settings(),legacy_directory=original)
                    except (PaperError,ValueError,OSError):
                        configuration.append(dict(name='Credenciales PAPER locales',ok=False,detail='Archivo privado inválido o no accesible; revisar formato, permisos y endpoint PAPER'))
                else:
                    configuration.append(dict(name='Credenciales PAPER locales',ok=False,detail='Credenciales ausentes: seleccionar archivo privado existente con --paper-config'))
                    configuration.append(dict(name='Libro independiente',ok=False,detail='No verificable hasta configurar identidad PAPER'))
                audit=Audit(ROOT/'runtime/integrated/controls.sqlite3')
            service=IntegratedService(audit,observer,consultation,engine,Inspector(RUN),
                clock=(lambda:engine.provider.now) if args.demo else None,registry=registry,configuration=configuration,
                operations_locked=None if args.demo else ALPACA_LOCK,
                workspace=Workspace(ROOT,PROJECTS/'2026-11-09/trading-bot-prospective-protocol-v1'))
            auth=SessionAuth(args.auth_file)
            server=IntegratedServer(args.port,service,auth,args.origin)
            from mexc.public import PublicClient
            from mexc.service import MexcService
            if args.demo:
                from mexc.demo import fixture_transport
                mexc=MexcService(ROOT,PublicClient(fixture_transport),runtime_dir=directory/'mexc',data_dir=directory/'mexc-data',
                    config_path=ROOT/'config/mexc-sim.demo.local.json')
                mexc.source='Respuestas reales guardadas (fixture), sin red'
            else:
                mexc=MexcService(ROOT,PublicClient(),discover=True,learning_client=PublicClient(min_interval=0.5,timeout=30));mexc.source='api.mexc.com (público, solo GET)'
            server.mexc=mexc
            from .launcher import RELEASE
            mexc.release=RELEASE   # one release id for the whole server
            # Phone alerts of the MEXC simulation (own thread; failures never stop observation or management).
            from alerts.service import AlertService
            alerts=AlertService((directory/'alerts') if args.demo else ROOT/'runtime/alerts')
            mexc.alerts=alerts;server.alerts=alerts
            # Remote read-only dashboard for the paired phone (encrypted copy in the owner's Firebase project; outgoing HTTPS only).
            remote=None
            if not args.demo:
                from alerts.remote import RemoteDashboard
                remote=RemoteDashboard(alerts,mexc)
            okx=None
            if not args.demo:
                # External OKX DEMO account (OKX virtual funds). Pinned to demo; nothing trades until the owner clicks.
                from okx.service import OkxDemoService
                okx=OkxDemoService(ROOT)
                server.okx=okx
            viability=None
            if not args.demo:
                # Prospective PAPER tracking of the frozen viabilidad-v1 strategies: public daily candles only, own ledger.
                try:
                    from viability.forward import ViabilityService
                    viability=ViabilityService(ROOT);server.viability=viability
                except Exception as error:  # optional: a tracking failure never blocks the server or the simulation
                    print('Seguimiento de viabilidad no disponible: '+type(error).__name__,file=sys.stderr)
            if args.port==8792 and not args.demo:
                from .mobile import inspect,status
                try:
                    server.mobile_origin,_=inspect(status());server.allowed_hosts.add(server.mobile_origin[8:])
                except (ValueError,OSError,__import__('subprocess').SubprocessError) as error:
                    print('Panel local disponible. Ruta móvil no preparada: '+str(error),file=sys.stderr)
            service.start_worker()
            mexc.start_worker()
            if okx is not None:okx.start_worker()
            if viability is not None:viability.start_worker()
            if args.open_browser:
                import webbrowser
                webbrowser.open(server.origin)
            print('Candidata: '+server.origin+' · '+('SIMULACIÓN OFFLINE' if args.demo else 'ALPACA PAPER'),flush=True)
            print('Operaciones APAGADAS. Activación desde el dashboard. Ctrl+C cierra gestión local y conserva órdenes nativas.',flush=True)
            try:
                server.serve_forever(poll_interval=.2)
            finally:
                server.server_close();server=None
                try:
                    if viability is not None:viability.close()
                    if okx is not None:okx.close()
                finally:
                    try:mexc.close()
                    finally:
                        try:
                            if remote is not None:remote.close()
                            alerts.close()
                        finally:service.close();service=None
    except KeyboardInterrupt:
        print('Cierre solicitado; conservar datos y reconciliar en el próximo inicio manual.')
    except OSError as error:
        print(f'Arranque detenido: {type(error).__name__}, código {error.errno}. Revisa el puerto, los permisos y el proceso que conserva el bloqueo.',file=sys.stderr);return 2
    except Exception as e:
        print(str(e) if isinstance(e,PaperError) else 'No disponible: revisa configuración, autenticación, bloqueo y puerto. Detalles privados ocultos.',file=sys.stderr)
        return 2
    finally:
        if server:server.server_close()
        if service:service.close()
    return 0


if __name__=='__main__':sys.exit(main())
