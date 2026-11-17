"""Explicit maintenance review: GET only, never activation or protection changes."""
from datetime import datetime,timezone
from pathlib import Path

from broker.alpaca_paper import PaperError
from execution.accounting_lock import contexto_datos
from .broker import ManagedProvider
from .engine import CandidateEngine
from .learning import save,sha
from .profile import settings
from .fractional import protection_issues


def review(config,output,legacy_directory=None):
    provider=ManagedProvider(config,settings())
    request=provider.transport.request
    methods=[]
    def readonly(service,method,path,*args,**kwargs):
        if method!='GET':raise PaperError('Revisión de mantenimiento solo permite GET')
        methods.append(method)
        return request(service,method,path,*args,**kwargs)
    provider.transport.request=readonly
    result=dict(at=datetime.now(timezone.utc).isoformat(),endpoint='https://paper-api.alpaca.markets',
        account_suffix=config.account_id[-6:],external_orders_sent=0,entries_activated=False,
        reconciliation='pending',protection_changes=0)
    engine=CandidateEngine(provider,settings(),legacy_directory=legacy_directory)
    try:
        provider.account();result['credentials_and_account_verified']=True
        snapshot=provider.snapshot();activities=provider.activities()
        result['remote_evidence']=dict(cash=snapshot['account']['cash'],positions=snapshot['positions'],
            open_orders=snapshot['open_orders'],fills=activities)
        result['spy_quote']=provider.quote('SPY')
        result['fractionable_assets']={s:a.get('fractionable') for s,a in provider.assets().items() if s in engine.settings.universe}
        with contexto_datos(engine.book.path.parent):engine.begin(config.account_id)
        result['reconciliation']=engine.sync_status
    except PaperError as e:result['error']=str(e)
    finally:
        with contexto_datos(engine.book.path.parent):
            report=engine.book.report()
            result.update(ledger_block=report['blocked'],protection_issues=protection_issues(report),
                cash=report['cash'],positions=report['positions'],fills=len(report['fills']),orders=len(report['orders']))
        engine.close()
    result['get_requests']=len(methods)
    save(Path(output),result)
    return result
