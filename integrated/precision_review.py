"""Explicit repair of THIS candidate's recorded sub-cent comparison false alarm.

No balances, FILL, orders or original books are changed. No generic unblock API.
"""
import json
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path

from broker.alpaca_paper import PaperError,number
from execution.accounting_lock import contexto_datos
from .learning import save,sha
from .recovery import _sqlite_copy

BLOCK='Evidencia externa incompatible o conciliación fallida; revisar órdenes y FILL'


def resolve(engine,prior_path):
    prior_path=Path(prior_path).resolve()
    if not prior_path.is_relative_to(engine.config.root.resolve()/'runtime'):raise PaperError('Revisión debe proceder del runtime de esta candidata')
    prior=json.loads(prior_path.read_text(encoding='utf-8'))
    if (prior.get('ledger_block')!=BLOCK or prior.get('external_orders_sent')!=0
        or prior.get('entries_activated') is not False or prior.get('error')!='Discrepancia financiera confirmada en tres observaciones completas estables'):
        raise PaperError('No corresponde al falso bloqueo revisado; conservar bloqueo')
    if engine.entries or engine.management or engine.session:raise PaperError('Detener sesión antes de esta revisión explícita')
    with contexto_datos(engine.book.path.parent):
        before=engine.book.report()
        if before['blocked']!=BLOCK or before['cash']!=prior['cash'] or before['positions']!=prior['positions']:
            raise PaperError('Libro cambió desde revisión; no retirar bloqueo')
        try:
            engine.begin(engine.config.account_id)
            if engine.sync_status['state']!='coherent':raise PaperError('Conciliación GET no coherente')
            snap=engine.last_snapshot;remote=number(snap['account']['cash']);cash=number(before['cash'])
            difference=remote-cash
            if not (Decimal('.01')<abs(difference)<Decimal('.010001')
                and abs(remote.quantize(Decimal('.01'))-cash.quantize(Decimal('.01')))<=Decimal('.01')
                and str(snap['account']['cash'])==str(prior['remote_evidence']['cash'])
                and engine.book.report()['fills']==before['fills']):
                raise PaperError('La diferencia no es exclusivamente el caso de precisión revisado')
            backup=engine.config.root/'runtime/precision-review-backups'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')/'account.sqlite3'
            confirmed=engine.book.report()
            _sqlite_copy(engine.book.path,backup)
            with engine.book.tx() as c:
                if c.execute('UPDATE binding SET blocked=NULL WHERE blocked=?',(BLOCK,)).rowcount!=1:raise PaperError('Bloqueo cambió')
            receipt=dict(prior_review_sha256=sha(prior_path),backup_sha256=sha(backup),raw_difference=str(difference),
                usd_tolerance='.01',balances_changed=False,fills_changed=False,external_orders_sent=0,entries_enabled=False,
                old_block=BLOCK,reason='Comparación USD a centavos; no se ajusta el saldo subcentavo ni el remoto')
            engine.book.event('explicit_precision_review',receipt)
            after=engine.book.report()
            assert after['cash']==before['cash'] and after['fills']==before['fills'] and after['orders']==confirmed['orders']
            save(backup.parent/'receipt.json',receipt)
            return receipt
        finally:engine.close()
