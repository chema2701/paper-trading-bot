"""Copy-only preparation, consistent backups and an offline complete rehearsal."""
import json
import shutil
import sqlite3
from contextlib import closing
from datetime import timedelta
from pathlib import Path

from broker.alpaca_paper import Config, MODE, PAPER_URL, PaperError, regular_path, number
from execution.accounting_lock import contexto_datos
from execution.alpaca_ledger import APP_ID
from multiasset.ledger import Ledger, database, migrate_copy
from .audit import Audit
from .engine import CandidateEngine
from .fixtures import FixtureObserver
from .learning import save, sha
from .lease import Lease, ExistingLease
from .profile import settings
from .service import IntegratedService
from .simulation import ACCOUNT, SimulatedProvider, bootstrap


def _sqlite_copy(source,target):
    target.parent.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as src:
        with closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
            if dst.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise PaperError('Copia SQLite dañada')


def prepare_account(source,config):
    """Explicit user-run operation, destination must not exist; no account GET/POST."""
    source=regular_path(source);target=database(config)
    if target.exists() or source==target:raise PaperError('Destino ya existe: conservar movimientos; nunca sobrescribir')
    from contextlib import nullcontext
    from datetime import datetime,timezone
    import tempfile
    backup=config.root/'runtime/preparation-backups'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')/'source.sqlite3'
    from execution.accounting_lock import NOMBRE_BLOQUEO
    fence=ExistingLease(source.parent) if (source.parent/NOMBRE_BLOQUEO).is_file() else nullcontext()
    with Lease(config.root/'runtime/model-session-owner'), Lease(Path(tempfile.gettempdir())/'trading-bot-paper-account-leases'/config.account_id),fence:
        with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as src:
            if src.execute('PRAGMA application_id').fetchone()[0]!=APP_ID:raise PaperError('Libro de origen no reconocido')
            version=src.execute('PRAGMA user_version').fetchone()[0]
            binding=src.execute('SELECT account_id,mode,endpoint FROM binding').fetchone()
            if binding!=(config.account_id,MODE,PAPER_URL):raise PaperError('Origen de otra cuenta o modalidad')
        _sqlite_copy(source,backup)
        if version==1:
            report=migrate_copy(backup,config)
            save(backup.parent/'receipt.json',dict(source=str(source),backup_sha256=sha(backup),destination=str(target),
                consistent_sqlite_backup=True,original_opened_read_only=True,balances_reset=False,blocked=report['blocked'],
                fills_copied=len(report['fills']),entries_enabled=False))
            return report
        if version!=2:raise PaperError('Versión contable no compatible')
        with contexto_datos(target.parent):
            _sqlite_copy(source,target)
            with closing(sqlite3.connect(target)) as c:
                c.execute('UPDATE binding SET database_path=?',(str(target),))
                c.execute('UPDATE ma_meta SET paused=1,session_owner=NULL,session_active=0');c.commit()
            report=Ledger(config).report()
            Ledger(config).event('copy_prepared',dict(source_sha256=sha(source),cash_or_fills_changed=False))
            save(backup.parent/'receipt.json',dict(source=str(source),backup_sha256=sha(backup),destination=str(target),
                consistent_sqlite_backup=True,original_opened_read_only=True,balances_reset=False,blocked=report['blocked'],
                fills_copied=len(report['fills']),entries_enabled=False))
            return report


def backup_runtime(root,output):
    root=regular_path(root);output=regular_path(output)
    if output.exists() or output.is_relative_to(root/'runtime') or output.is_relative_to(root/'observation-data'):
        raise PaperError('Respaldo requiere carpeta nueva independiente de runtime/observación')
    with Lease(root/'runtime/integrated-server-owner'), Lease(root/'runtime/model-session-owner'):
        output.mkdir(parents=True)
        files=[]
        folders=['runtime/integrated','runtime/multiasset-paper','runtime/learning','runtime/market','runtime/spy-review-backups','runtime/eval-v3-iex-raw','runtime/eval-v3-quotes','observation-data/candidate-v1']
        for folder in folders:
            source_dir=root/folder
            if not source_dir.exists():continue
            for source in sorted(source_dir.rglob('*')):
                regular_path(source)
                if not source.is_file() or source.name.endswith(('-journal','-wal','-shm','.lock','.local.json')):continue
                rel=source.relative_to(root);target=output/rel;target.parent.mkdir(parents=True,exist_ok=True)
                if source.suffix=='.sqlite3':_sqlite_copy(source,target)
                else:shutil.copyfile(source,target)
                files.append(dict(path=rel.as_posix(),bytes=target.stat().st_size,sha256=sha(target)))
        manifest=dict(schema=1,files=files,credentials_copied=False,source_writes=False,
            requires_get_reconciliation=True,automatic_restart=False)
        save(output/'data-manifest.json',manifest)
        return manifest


def restore_data(source,output):
    source=regular_path(source);output=regular_path(output)
    if output.exists() or output.is_relative_to(source):raise PaperError('Restaurar solo a carpeta nueva independiente')
    manifest=json.loads((source/'data-manifest.json').read_text(encoding='utf-8'))
    if manifest.get('schema')!=1 or manifest.get('credentials_copied') is not False:raise PaperError('Manifiesto incompatible')
    for item in manifest['files']:
        path=regular_path(source/item['path'])
        if not path.is_relative_to(source) or sha(path)!=item['sha256']:raise PaperError('Hash/ruta de respaldo inválido')
    output.mkdir(parents=True)
    for item in manifest['files']:
        target=regular_path(output/item['path'])
        if not target.is_relative_to(output):raise PaperError('Ruta de restauración inválida')
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source/item['path'],target)
        if target.suffix=='.sqlite3':
            with closing(sqlite3.connect(target)) as c:
                if c.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise PaperError('SQLite restaurado dañado')
                if c.execute('PRAGMA application_id').fetchone()[0]==APP_ID:
                    # Identity binding metadata changes, never balances or FILL.
                    c.execute('UPDATE binding SET database_path=?',(str(target),))
                    if c.execute('PRAGMA user_version').fetchone()[0]==2:
                        c.execute('UPDATE ma_meta SET paused=1,session_owner=NULL,session_active=0')
                    c.commit()
    result=dict(files_verified=len(manifest['files']),automatic_restart=False,
        balances_or_fills_changed=False,originals_unchanged=True,requires_get_reconciliation=True)
    save(output/'restore-receipt.json',result)
    return result


def demonstrate(output):
    output=regular_path(output)
    if output.exists():raise PaperError('Ensayo solo en directorio nuevo')
    output.mkdir(parents=True)
    config=Config(ACCOUNT,root=output)
    provider=SimulatedProvider(config);bootstrap(provider)
    engine=CandidateEngine(provider,settings(True),clock=lambda:provider.now)
    observer=FixtureObserver(provider)
    audit=Audit(output/'runtime/integrated/controls.sqlite3')
    service=IntegratedService(audit,observer=observer,engine=engine,clock=lambda:provider.now)
    service.auth_valid=lambda t:t=='simulated-user'
    steps=[]
    try:
        control=lambda kind,key:service.control(kind,'simulated-user',key)
        control('observe','observe-00000000000001')
        response=control('start','start-0000000000000001')
        assert response['ok'],response
        control('start','start-0000000000000001')
        steps.append('Activación manual simulada e idempotencia de doble clic')
        provider.behavior='partial';service.tick()
        cid=provider.posts[0]['client_order_id']
        assert not engine.entries and engine.status()['protection_issues']
        steps.append('Analizar universo, decidir, reservar, persistir identidad, ejecutar parcial y contabilizar FILL')
        provider.fill(cid,'.5',provider.mark);service.tick()
        assert not engine.status()['protection_issues']
        steps.append('Completar entrada y verificar stop/take-profit nativos sin duplicar POST')
        provider.disconnected=True;service.tick();provider.disconnected=False;service.tick()
        assert not engine.entries
        steps.append('Desconexión y recuperación GET sin reactivar entradas')
        provider.now+=timedelta(minutes=61);provider.exit_behavior='timeout_after_fill';service.tick()
        assert number(engine.status()['positions']['AAPL']['qty'])==0
        steps.append('Salida temporal mediante take-profit reemplazado, stop conservado y respuesta perdida recuperada')
        control('stop','stop-00000000000000001')
        engine.begin(ACCOUNT);engine.cycle()
        assert not engine.entries and not engine.management and len(provider.posts)==1 and len(provider.patches)==1
        steps.append('Reinicio apagado; un POST de entrada y un PATCH de salida en todo el ensayo')
        report=engine.status()
    finally:service.close()
    backup=output.parent/(output.name+'-backup');restored=output.parent/(output.name+'-restored')
    backup_runtime(output,backup);receipt=restore_data(backup,restored)
    with contexto_datos(database(Config(ACCOUNT,root=restored)).parent):
        restored_report=Ledger(Config(ACCOUNT,root=restored)).report()
    assert restored_report['cash']==report['cash'] and restored_report['fills']==report['fills']
    steps.append('Respaldo SQLite y restauración nueva conservan efectivo y FILL exactos')
    result=dict(source='software_test_fixture',external_requests=0,external_orders=0,steps=steps,
        entry_posts=len(provider.posts),exit_patches=len(provider.patches),fills=len(report['fills']),
        final_cash=report['cash'],final_positions=report['positions'],restore=receipt,
        active_after_restart=False,profitable_strategy_demonstrated=False)
    save(output/'demonstration.json',result)
    return result


def demonstrate_fractional(output):
    """Persistent HTTP-authenticated offline rehearsal, including restore proof."""
    import http.client
    import threading
    from dashboard.auth import create_auth
    from .server import IntegratedServer,SessionAuth
    output=regular_path(output)
    if output.exists():raise PaperError('Ensayo solo en directorio nuevo')
    output.mkdir(parents=True)
    provider=SimulatedProvider(Config(ACCOUNT,root=output));bootstrap(provider)
    provider.mark=number('100');provider.behavior='partial'
    engine=CandidateEngine(provider,settings(True),clock=lambda:provider.now)
    observer=FixtureObserver(provider)
    service=IntegratedService(Audit(output/'runtime/integrated/controls.sqlite3'),observer=observer,
        engine=engine,clock=lambda:provider.now)
    authfile=output/'fixture-auth.local.json';password='offline-rehearsal-fixture-only'
    create_auth(authfile,password)
    server=IntegratedServer(0,service,SessionAuth(authfile))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    cookie=csrf='';steps=[]
    def request(path,body):
        connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=30)
        try:
            connection.request('POST',path,body=json.dumps(body),headers=dict(Origin=server.origin,
                Cookie=cookie,**{'Content-Type':'application/json','X-CSRF-Token':csrf}))
            response=connection.getresponse();result=json.loads(response.read())
            assert response.status==200,(response.status,result)
            return result,dict(response.getheaders())
        finally:connection.close()
    try:
        result,headers=request('/api/session/login',dict(password=password))
        cookie=headers['Set-Cookie'].split(';')[0];csrf=result['csrf']
        def control(kind,key):return request('/api/control',dict(action=kind,id=key))[0]
        control('observe','observe-fraction-000001')
        assert not engine.entries and not provider.posts
        control('preflight','preflight-fraction-0001')
        assert not engine.entries and not engine.management
        assert control('start','start-fraction-00000001')['ok']
        control('start','start-fraction-00000001')
        steps.append('HTTP login, CSRF, observación sin órdenes, preflight, activación manual e idempotencia')
        service.tick()
        partial=engine.status()
        assert len(provider.posts)==2 and len(provider.deletes)==1 and not engine.entries
        assert not partial['protection_issues']
        steps.append('Señal aceptada, reserva <=10, compra parcial, cancelación terminal y stop DAY exacto')
        control('pause','pause-fraction-00000001')
        assert engine.management and not engine.entries
        provider.disconnected=True;service.tick();provider.disconnected=False;service.tick()
        assert not engine.entries
        steps.append('Pausa conserva salidas; desconexión y GET de recuperación no reactivan entradas')
        provider.behavior='timeout_after_fill';provider.now+=timedelta(minutes=61);service.tick()
        report=engine.status()
        assert number(report['positions']['AAPL']['qty'])==0 and len(provider.posts)==3 and len(provider.deletes)==2
        steps.append('Salida temporal: cancelar stop, confirmar GET, vender restante una vez y recuperar respuesta perdida')
        control('stop','stop-fraction-000000001')
        engine.begin(ACCOUNT);engine.cycle()
        assert not engine.entries and not engine.management and len(provider.posts)==3
        report=engine.status()
        steps.append('Parada y reinicio con entradas y gestión apagadas; ninguna orden duplicada')
    finally:
        server.shutdown();server.server_close();thread.join();service.close()
    backup=output.parent/(output.name+'-backup');restored=output.parent/(output.name+'-restored')
    backup_runtime(output,backup);restoration=restore_data(backup,restored)
    with contexto_datos(database(Config(ACCOUNT,root=restored)).parent):
        restored_report=Ledger(Config(ACCOUNT,root=restored)).report()
    assert report['cash']==restored_report['cash'] and report['fills']==restored_report['fills']
    steps.append('Respaldo consistente y restauración nueva: efectivo y FILL idénticos')
    result=dict(source='software_test_fixture',external_requests=0,external_orders=0,http_authenticated=True,
        steps=steps,entry_posts=1,stop_posts=1,exit_posts=1,cancel_attempts=2,fills=len(report['fills']),
        partial_snapshot=partial,final_report=report,restoration=restoration,active_after_restart=False,
        provider_acceptance_verified=False,profitable_strategy_demonstrated=False)
    save(output/'demonstration-fractional.json',result)
    return {k:v for k,v in result.items() if k not in {'partial_snapshot','final_report'}}
