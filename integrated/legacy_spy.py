"""Single-use manual disposition of the specifically reviewed legacy lot."""
import secrets
from decimal import Decimal

from broker.alpaca_paper import PaperError, number
from execution.accounting_lock import contexto_datos
from multiasset.ledger import encoded, stamp
from multiasset.provider import instant
from multiasset.strategy import quote_info

CID='spy-legacy-review-20261117-exit-v1'
QTY='0.01311323'
PHRASE='VENDER '+QTY+' SPY EN PAPER'
ORDER=dict(symbol='SPY',qty=QTY,side='sell',type='market',time_in_force='day',order_class='simple',extended_hours=False,client_order_id=CID)


def validate(payload):
    if payload!=ORDER:raise PaperError('Orden distinta del cierre heredado autorizado')


def snapshot(engine,snap):
    report=engine.book.report();local=report['positions'].get('SPY',{})
    rows=[row for row in snap['positions'] if row['symbol']=='SPY'];pos=rows[0] if len(rows)==1 else {}
    qty=number(pos.get('qty',0));available=number(pos.get('qty_available',0));cost=number(local.get('cost',0));clock=snap['clock']
    q=engine.provider.quote('SPY');reasons=[];now=engine.clock()
    try:quote_info(q,now,30)
    except PaperError as error:reasons.append(str(error))
    if snap['account']['id']!=engine.config.account_id:raise PaperError('Cuenta PAPER distinta de la vinculada')
    if abs((now-instant(clock['timestamp'])).total_seconds())>30 or not clock['is_open'] or now>=instant(clock['next_close']):reasons.append('Mercado cerrado o reloj antiguo')
    if len(rows)!=1 or qty!=Decimal(QTY) or qty!=available or qty!=number(local.get('qty',0)) or pos.get('side')!='long':reasons.append('Cantidad larga heredada, libre y contable no coinciden con el lote aprobado')
    if snap['open_orders']:reasons.append('Hay órdenes pendientes; no cancelar ni vender')
    fills=[row for row in report['fills'] if row['symbol']=='SPY']
    if len(fills)!=1 or fills[0]['side']!='buy' or number(fills[0]['qty'])!=Decimal(QTY):reasons.append('Movimientos distintos de la única compra heredada')
    estimate=qty*number(q['bp']);previous=next((row for row in report['orders'] if row['client_order_id']==CID),None)
    return dict(qty=str(qty),available=str(available),cost=str(cost),estimated_proceeds=str(estimate),estimated_pnl=str(estimate-cost),cash=report['cash'],
        bid=q['bp'],ask=q['ap'],quote_at=q['t'],checked_at=now.isoformat(),account_suffix=engine.config.account_id[-6:],
        orders=[{k:o.get(k) for k in ('symbol','side','qty','status')} for o in snap['open_orders']],fills=len(fills),prior_status=previous['status'] if previous else None,reasons=reasons)


def action(service,token,body):
    kind=body.get('action');engine=service.engine
    if kind not in ('review','confirm') or not engine:raise PaperError('Revisión SPY requiere cuenta y libro PAPER preparados')
    reference_only=engine.policy_status().get('mode')=='experimental_paper'
    if kind=='confirm' and reference_only:
        raise PaperError('SPY es exclusivamente referencia; no hay autorización para comprarla ni venderla en este ensayo')
    with service.lock,engine.mutex,contexto_datos(engine.book.path.parent):
        service._owner(token)
        if engine.entries or engine.management or service.stop_event.is_set():raise PaperError('Detén la gestión antes de revisar el cierre de SPY')
        if not engine.session:engine.begin(engine.config.account_id)
        engine.book.ready()
        if kind=='review':
            service.spy_review=None
            preview=snapshot(engine,engine._sync());nonce=None
            if reference_only:
                preview['reasons'].append('SPY solo referencia: revisión de lectura, sin autorización de venta')
            if not preview['reasons'] and not preview['prior_status']:
                nonce=secrets.token_urlsafe(32);service.spy_review=(token,nonce,engine.session,service.monotonic()+120,preview)
            return dict(ok=True,preview=preview,challenge=nonce,phrase=PHRASE,identity=CID)
        ticket=getattr(service,'spy_review',None)
        if not ticket or ticket[:3]!=(token,body.get('challenge'),engine.session) or body.get('confirmation')!=PHRASE:
            raise PaperError('Se requiere la revisión de esta sesión y la confirmación literal del lote')
        service.spy_review=None
        def eligible(snap):
            if service.monotonic()>=ticket[3] or not service.auth_valid(token) or service.stop_event.is_set() or engine.entries or engine.management:raise PaperError('Revisión caducada o sesión no válida')
            latest=snapshot(engine,snap)
            if latest['reasons'] or number(latest['bid'])<number(ticket[4]['bid']) or latest['cost']!=ticket[4]['cost']:
                raise PaperError('Cambió la evidencia; revisa de nuevo: '+('; '.join(latest['reasons']) or 'bid inferior o costo distinto'))
            return latest
        latest=eligible(engine._sync());engine.book.ready()
        if latest['prior_status'] or engine.provider.find(CID):raise PaperError('Cierre ya registrado; solo recuperar por GET')
        if engine.provider.assets().get('SPY',{}).get('fractionable') is not True:raise PaperError('SPY no admite fracciones según GET')
        from .recovery import _sqlite_copy,sha
        backup=engine.config.root/'runtime/spy-review-backups'/secrets.token_hex(8)/'account.sqlite3'
        _sqlite_copy(engine.book.path,backup)
        backup_hash=sha(backup);attempted=False
        def guard():
            nonlocal attempted
            eligible(engine.provider.snapshot());engine.book.ready()
            if service.monotonic()>=ticket[3] or not service.auth_valid(token):raise PaperError('Confirmación caducada antes del envío')
            with engine.book.tx() as conn:
                conn.execute('INSERT INTO ma_orders(client_order_id,intent_key,symbol,side,request,status,updated_at) VALUES(?,?,?,?,?,?,?)',(CID,CID,'SPY','sell',encoded(ORDER),'submitting',stamp()))
                conn.execute('INSERT INTO ma_events(at,kind,detail) VALUES(?,?,?)',(stamp(),'manual_spy_approval',encoded(dict(review=ticket[4],backup=str(backup),backup_sha256=backup_hash))))
            attempted=True
        try:engine.provider.submit_legacy_spy(dict(ORDER),guard)
        except PaperError:
            if not attempted:raise
            engine.book.uncertain(CID)
        engine._sync();service.finance=engine.status();service.preflight_result=[]
        result=next(row for row in engine.book.orders() if row['client_order_id']==CID)
        return dict(ok=True,status=result['status'],filled_qty=result['filled_qty'],identity=CID,entries_enabled=False)
