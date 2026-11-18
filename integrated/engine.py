"""Candidate engine reuses the transactional outbox, reconciliation and OS lock.

Connected entries evaluate a separately authorized experiment. Time/signal exits replace an owned take-profit, retaining the
native stop; they never cancel a bracket or create an independent short sale.
"""
import copy
import hashlib
import json
import uuid
import tempfile
from pathlib import Path
from contextlib import closing
from decimal import Decimal, ROUND_UP, ROUND_DOWN

from broker.alpaca_paper import PaperError, UncertainResponse, APIError, number
from execution.accounting_lock import contexto_datos
from execution.alpaca_ledger import TERMINAL
from multiasset.engine import Engine, analyze
from multiasset.ledger import encoded, identity, stamp
from multiasset.provider import instant
from multiasset.strategy import quote_info
from multiasset.evidence import PendingEvidence
from .profile import PROFILE, entry_decision
from .lease import Lease
from .fractional import CandidateLedger, protection_issues
from .policy import VERSION, decide, validation_status


class CandidateEngine(Engine):
    def __init__(self, *args, **kwargs):
        self.legacy_directory=kwargs.pop('legacy_directory',None)
        kwargs.setdefault('read_timeout',30)
        super().__init__(*args, **kwargs)
        self.book=CandidateLedger(self.config)
        self.management = False
        self.deterioration = {}
        self.model_lease = None
        self.account_lease = None
        self.legacy_lease = None
        self.entry_signals={}
        self.final_entry_checks={}

    def policy_status(self):
        return (dict(authorized=True,version=VERSION,reason='SIMULACIÓN: autorización de fixture sin credenciales')
            if self.provider.synthetic else validation_status(self.config.root, self.config.account_id))

    def protection_issues(self, report=None):
        from .trial import reference_inventory
        report = self.book.report() if report is None else report
        issues = protection_issues(report)
        reference = reference_inventory(report, self.policy_status())
        if reference['exempt_from_owned_protection']:
            issues = [issue for issue in issues if not issue.startswith('SPY:')]
        return issues

    def check_writer(self):
        if self.session:return 'Escritor exclusivo: bloqueo de cuenta, instancia y libro original retenidos'
        from contextlib import ExitStack
        from .lease import ExistingLease
        with ExitStack() as stack:
            stack.enter_context(Lease(Path(tempfile.gettempdir())/'trading-bot-paper-account-leases'/self.config.account_id))
            stack.enter_context(Lease(self.config.root/'runtime/model-session-owner'))
            stack.enter_context(Lease(self.book.path.parent/'engine-owner'))
            if self.legacy_directory:stack.enter_context(ExistingLease(self.legacy_directory))
        return 'Sin otro escritor local compatible; al iniciar se retienen los bloqueos. Aplicaciones externas ajenas no comparten locks.'

    def begin(self, account, enable=False):
        self._authorize(account)
        with self.mutex:
            if self.session:
                raise PaperError('El motor ya tiene una sesión')
            self.model_lease = Lease(self.config.root/'runtime/model-session-owner')
            try:
                self.account_lease = Lease(Path(tempfile.gettempdir())/'trading-bot-paper-account-leases'/self.config.account_id)
                self.account_lease.__enter__()
                if self.legacy_directory:
                    from .lease import ExistingLease
                    self.legacy_lease=ExistingLease(self.legacy_directory)
                    self.legacy_lease.__enter__()
                self.model_lease.__enter__()
                self.owner_lock = Lease(self.book.path.parent/'engine-owner')
                self.owner_lock.__enter__()
                self.session = uuid.uuid4().hex
                with contexto_datos(self.book.path.parent):
                    with self.book.tx() as c:
                        c.execute('UPDATE ma_meta SET paused=1,session_owner=?,session_active=1,configuration=?',
                            (self.session,self.settings.fingerprint))
                    self.book.event('session_started',dict(session=self.session,entries_enabled=False))
                    self._sync(); self.book.abandon_prepared()
                with contexto_datos(self.book.path.parent), self.book.tx() as c:
                    c.execute('''CREATE TABLE IF NOT EXISTS ix_exits(
                identity TEXT PRIMARY KEY, logical_id TEXT UNIQUE NOT NULL,
                old_broker_id TEXT NOT NULL, price TEXT NOT NULL, reason TEXT NOT NULL,
                state TEXT NOT NULL, new_broker_id TEXT, at TEXT NOT NULL)''')
                    c.execute('''CREATE TABLE IF NOT EXISTS ix_evidence(
                seq INTEGER PRIMARY KEY, at TEXT NOT NULL, payload TEXT NOT NULL)''')
                    c.execute('''CREATE TABLE IF NOT EXISTS ix_cancels(
                broker_id TEXT PRIMARY KEY, reason TEXT NOT NULL, at TEXT NOT NULL)''')
                if enable:
                    self.enable(account)
            except BaseException:
                self.close()
                raise

    def enable(self, account):
        if not self.policy_status()['authorized']:
            raise PaperError('Estrategia sin autorización para comprar: '+self.policy_status()['reason'])
        super().enable(account)
        self.management = True

    def close(self):
        self.management = False
        try:
            super().close()
        finally:
            if self.model_lease:
                self.model_lease.__exit__(None,None,None)
                self.model_lease=None
            if self.account_lease:
                self.account_lease.__exit__(None,None,None)
                self.account_lease=None
            if self.legacy_lease:
                self.legacy_lease.__exit__(None,None,None)
                self.legacy_lease=None

    def _risk(self, snap, proposed=None):
        self.settings.require_ready()
        self.book.ready()
        account = snap['account']
        if (account.get('id') != self.config.account_id or account.get('status') != 'ACTIVE'
                or account.get('currency') != 'USD'
                or any(account.get(k) is not False for k in
                    ['trading_blocked', 'account_blocked', 'trade_suspended_by_user'])
                or number(account.get('short_market_value', 0)) != 0
                or number(account['cash']) < 0
                or number(account['long_market_value']) > number(account['equity']) + number('.01')):
            raise PaperError('Cuenta paper bloqueada, deuda, cortos o identidad incompatible')
        if abs((self.clock()-instant(snap['clock']['timestamp'])).total_seconds()) > 30:
            raise PaperError('Reloj del proveedor antiguo o desajustado')
        report = self.book.report()
        with self.book.read() as c:
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='ix_exits'").fetchone():
                if c.execute("SELECT 1 FROM ix_exits WHERE state IN ('attempted','rejected')").fetchone():
                    raise PaperError('Salida pendiente o rechazada requiere revisión; no repetir PATCH ni habilitar entradas')
        if any(o['status'] in {'submitting', 'uncertain', 'prepared'} for o in report['orders']):
            raise PaperError('Intenciones pendientes de evidencia; no repetir órdenes')
        issues = self.protection_issues(report)
        if issues:
            raise PaperError('; '.join(issues))
        held = {p['symbol'] for p in snap['positions'] if number(p['qty']) > 0}
        if any(p.get('side') != 'long' or number(p['qty']) <= 0 for p in snap['positions']):
            raise PaperError('Solo posiciones largas')
        reserved, pending = Decimal(0), set()
        for o in report['orders']:
            if o['side'] == 'buy' and o['status'] not in TERMINAL:
                req = json.loads(o['request'])
                if req.get('order_class') != 'bracket' and not (req.get('order_class')=='simple' and o['intent_key'].startswith('paper-fraction-v2:')):
                    raise PaperError('Entrada pendiente sin protección nativa')
                reserved += max(Decimal(0), number(req['qty'])-number(o['filled_qty'])) * number(req['limit_price']) * number('1.0001')
                pending.add(o['symbol'])
        value = Decimal(0)
        symbols = held | pending
        if proposed:
            value = number(proposed['qty']) * number(proposed['limit_price'])
            if proposed['symbol'] == 'SPY' or proposed['symbol'] in symbols:
                raise PaperError('SPY es referencia o el símbolo ya tiene posición/entrada')
            if value*number('1.0001') > 10 or number(proposed['qty'])<=0:
                raise PaperError('Máximo USD 10 por entrada incluyendo reserva de comisión estimada')
            if proposed.get('order_class')=='bracket' and number(proposed['stop_loss']['stop_price']) < number(proposed['limit_price']) * number('.98'):
                raise PaperError('La protección ampliaría el disparador de pérdida del 2%')
            symbols.add(proposed['symbol'])
        if len(symbols) > 10:
            raise PaperError('Máximo diez posiciones, incluidas SPY y entradas pendientes')
        if reserved + value*number('1.0001') > number(account['cash']):
            raise PaperError('Efectivo disponible insuficiente; margen prohibido')
        return dict(cash=str(number(account['cash'])), reserved=str(reserved), positions=len(symbols),
            budget='available_cash', daily_cutoff=None)

    def _payload(self, signal, session, quote):
        if signal['symbol'] == 'SPY':
            raise PaperError('SPY excluida de nuevas compras')
        allowed, reason = entry_decision(signal, synthetic=self.provider.synthetic,authorization=self.policy_status())
        if not allowed:
            raise PaperError(reason)
        info=quote_info(quote,self.clock(),30)
        price=(number(info['ask'])*number('1.001')).quantize(Decimal('.01'),rounding=ROUND_UP)
        if price*number('1.0001')>10:
            asset=self.provider.assets().get(signal['symbol'],{})
            if asset.get('fractionable') is not True:raise PaperError('Activo sin fracciones verificadas por GET assets')
            qty=(number('10')/(price*number('1.0001'))).quantize(Decimal('.000000001'),rounding=ROUND_DOWN)
            key='paper-fraction-v2:'+session+':'+signal['symbol']+':entry'
            payload=dict(symbol=signal['symbol'],side='buy',type='limit',time_in_force='day',
                qty=str(qty),limit_price=str(price),order_class='simple',extended_hours=False,
                client_order_id=identity(self.config.account_id,key))
            self.entry_signals[payload['client_order_id']]=dict(signal)
            return key,payload
        key, payload = super()._payload(signal, session, quote)
        # One share limits partial exposure and preserves budget; never increase
        # the permitted loss fraction to compensate for cent rounding.
        payload['qty'] = '1'
        price = number(payload['limit_price'])
        payload['stop_loss']['stop_price'] = str((price * number('.98')).quantize(Decimal('.01'), rounding=ROUND_UP))
        info = quote_info(quote, self.clock(), self.settings.quote_max_age)
        if number(payload['stop_loss']['stop_price']) > number(info['bid']) - number('.01'):
            raise PaperError('Protección del 2% incompatible con precio/spread; entrada bloqueada')
        key = 'paper-cash-10-v1:'+session+':'+signal['symbol']
        payload['client_order_id'] = identity(self.config.account_id, key)
        self.entry_signals[payload['client_order_id']]=dict(signal)
        return key, payload

    def _entry_signal_guard(self,payload,quote=None):
        if getattr(self,'browser_entry_guard',None):self.browser_entry_guard()
        if self.provider.synthetic:return
        signal=dict(self.entry_signals.get(payload['client_order_id'],{}))
        if quote is not None:
            info=quote_info(quote,self.clock(),30)
            signal['spread_bps']=info['spread_bps']
            if number(info['ask'])>number(payload['limit_price']) or info['spread_bps']>self.settings.rules['max_spread_bps']:
                raise PaperError('Cotización final excede precio/spread permitido')
        try:signal['fresh']=0<=(self.clock()-instant(signal.get('observed_at'))).total_seconds()<=90 and self.clock()<instant(signal.get('valid_until'))
        except PaperError:signal['fresh']=False
        authorization=self.policy_status()
        decision=decide(signal,authorization=authorization)
        self.final_entry_checks[payload['client_order_id']]=dict(decision=decision,
            quote=None if quote is None else info,checked_at=self.clock().isoformat(),
            authorization_sha256=authorization.get('report_sha256'),model_sha256=signal.get('model_sha256'))
        if not decision['allowed']:raise PaperError('Señal caducada/no autorizada antes de POST: '+decision['reason'])

    def _record_entry_check(self,payload):
        check=self.final_entry_checks.pop(payload['client_order_id'],None)
        if check:self.book.event('entry_final_policy_check',dict(client_order_id=payload['client_order_id'],**check))

    def _send(self,key,payload):
        if payload.get('order_class')!='simple':
            submit=self.provider.submit
            def checked(p,guard=None):
                quote=self.provider.quote(p['symbol'])
                def final():
                    if guard:guard()
                    self._entry_signal_guard(p,quote)
                return submit(p,guard=final)
            self.provider.submit=checked
            try:return super()._send(key,payload)
            finally:
                self.provider.submit=submit
                self._record_entry_check(payload)
        if not self.entries or self._control()['paused']:raise PaperError('Nuevas entradas pausadas')
        snap=self._sync();self._risk(snap,payload)
        market=self.provider.market(clock=self.clock)
        if not self.entries or market['session'] not in key:raise PaperError('Reactivar manualmente o renovar señal de sesión')
        quote=self.provider.quote(payload['symbol'])
        def guard():
            self._fraction_guard()
            self._entry_signal_guard(payload,quote)
            if not self.entries or self._control()['paused']:raise PaperError('Entradas pausadas antes de POST')
            info=quote_info(quote,self.clock(),30)
            if info['spread_bps']>self.settings.rules['max_spread_bps'] or number(info['ask'])>number(payload['limit_price']):
                raise PaperError('Cotización fraccionaria cambió; entrada bloqueada')
        try:return self._simple_attempt(key,payload,guard)
        finally:self._record_entry_check(payload)

    def _fraction_guard(self):
        if not self.management or not self.session:raise PaperError('Gestión manual apagada')
        clock=(self.last_snapshot or {}).get('clock',{})
        if (clock.get('is_open') is not True or abs((self.clock()-instant(clock.get('timestamp'))).total_seconds())>30
            or self.clock()>=instant(clock['next_close'])):
            raise PaperError('Mercado cerrado o reloj antiguo: no enviar órdenes DAY')

    def _simple_attempt(self,key,payload,guard):
        old=next((o for o in self.book.orders() if o['client_order_id']==payload['client_order_id']),None)
        if old:return False  # Even rejected or uncertain identities cannot repeat.
        guard();self.book.stage(key,payload)
        if self.provider.find(payload['client_order_id']) is not None:
            self._sync();return False
        self.book.submitting(payload['client_order_id'])
        try:self.provider.submit(payload,guard=guard)
        except (APIError,UncertainResponse):
            self.book.uncertain(payload['client_order_id']);self.pause()
        except PaperError:
            self.book.uncertain(payload['client_order_id']);self.entries=False;raise
        self._sync()
        current=next(o for o in self.book.orders() if o['client_order_id']==payload['client_order_id'])
        if current['status'] in {'rejected','expired','canceled'}:self.pause()
        return True

    def _cancel_once(self,order,reason):
        # Confirmation comes from order GET, never from the DELETE response.
        with self.book.tx() as c:
            prior=c.execute('SELECT 1 FROM ix_cancels WHERE broker_id=?',(order['broker_id'],)).fetchone()
            if prior:return
            c.execute('INSERT INTO ix_cancels VALUES(?,?,?)',(order['broker_id'],reason,stamp()))
        self.book.event('fraction_cancel_attempt',dict(symbol=order['symbol'],reason=reason,broker_id=order['broker_id']))
        try:self.provider.cancel_owned(order['broker_id'],self._fraction_guard)
        except (APIError,UncertainResponse):self.entries=False

    def _manage_fractions(self,signals):
        actions=[]
        for parent in self.book.orders():
            if parent['side']!='buy' or not parent['intent_key'].startswith('paper-fraction-v2:'):continue
            if parent['symbol']=='SPY':continue
            symbol=parent['symbol'];report=self.book.report()
            qty=number(report['positions'].get(symbol,{}).get('qty',0))
            if qty<=0:continue
            children={o['client_order_id'] for o in report['orders'] if o['side']=='sell' and o['intent_key'].startswith(parent['intent_key']+':')}
            residual=number(parent['filled_qty'])-sum((number(f['qty']) for f in report['fills'] if f['client_order_id'] in children),Decimal(0))
            if residual==0:continue
            if residual!=qty:raise PaperError('Cantidad del lote fraccionario no coincide con la posición; revisar FILL antes de gestionar')
            if parent['status'] not in TERMINAL:
                self.pause();self._cancel_once(parent,'partial_entry_freeze_remainder');self._sync()
                parent=next(o for o in self.book.orders() if o['client_order_id']==parent['client_order_id'])
                if parent['status'] not in TERMINAL:
                    actions.append(dict(symbol=symbol,reason='Parcial expuesto: cancelación pendiente de GET; no vender ni duplicar'))
                    continue
                report=self.book.report();qty=number(report['positions'][symbol]['qty'])
            owned=[o for o in report['orders'] if o['side']=='sell' and o['intent_key'].startswith(parent['intent_key']+':')]
            active=[o for o in owned if o['status'] not in TERMINAL]
            if any(o['status'] in {'prepared','submitting','uncertain'} for o in active):
                self.pause();continue
            if any(json.loads(o['request'])['type']=='market' for o in active):
                self.pause();continue  # Market partial/response missing: retain identity until GET terminal.
            fills=[f for f in report['fills'] if f['client_order_id']==parent['client_order_id']]
            filled=sum((number(f['qty']) for f in fills),Decimal(0))
            basis=sum((number(f['qty'])*number(f['price']) for f in fills),Decimal(0))/filled
            elapsed=(self.clock()-instant(min(f['transaction_time'] for f in fills))).total_seconds()
            quote=self.provider.quote(symbol);info=quote_info(quote,self.clock(),30)
            signal=signals.get(symbol,{})
            if signal.get('observed_at') and 0<=(self.clock()-instant(signal['observed_at'])).total_seconds()<=90:
                prior=self.deterioration.get(symbol,(None,0))
                if prior[0]!=signal['observed_at']:
                    self.deterioration[symbol]=(signal['observed_at'],prior[1]+1 if signal.get('deteriorated') is True else 0)
            else:self.deterioration.pop(symbol,None)
            reason=('stop_2pct_local_backup' if number(info['bid'])<=basis*number('.98') else
                'take_profit_4pct' if number(info['bid'])>=basis*number('1.04') else
                'time_60m' if elapsed>=3600 else 'signal_two_observations' if self.deterioration.get(symbol,(None,0))[1]>=2 else None)
            stop=next((o for o in active if json.loads(o['request'])['type']=='stop'),None)
            if stop and number(json.loads(stop['request'])['qty'])-number(stop['filled_qty'])!=qty:
                reason=reason or 'resize_after_partial_stop'
            if stop and reason:
                self.pause();self._cancel_once(stop,reason);self._sync()
                refreshed=next(o for o in self.book.orders() if o['client_order_id']==stop['client_order_id'])
                if refreshed['status'] not in TERMINAL:
                    actions.append(dict(symbol=symbol,reason='Stop conservado hasta cancelación terminal GET; venta bloqueada'))
                    continue
                qty=number(self.book.report()['positions'][symbol]['qty'])
                if qty<=0:continue  # Stop filled while cancellation was in flight.
                stop=None
            if stop:continue
            # Rejects and lost responses are not silently replaced by fresh IDs.
            if any(o['status']=='rejected' for o in owned):
                self.pause();actions.append(dict(symbol=symbol,reason='Protección/salida rechazada; revisión requerida'));continue
            generation=len(owned)
            kind='market' if reason and reason!='resize_after_partial_stop' else 'stop'
            key=parent['intent_key']+':'+kind+':'+str(generation)
            payload=dict(symbol=symbol,side='sell',type=kind,time_in_force='day',qty=str(qty),
                order_class='simple',extended_hours=False,client_order_id=identity(self.config.account_id,key))
            if kind=='stop':payload['stop_price']=str((basis*number('.98')).quantize(Decimal('.01'),rounding=ROUND_UP))
            def guard():
                self._fraction_guard()
                snap=self.last_snapshot
                remote=next((p for p in snap['positions'] if p['symbol']==symbol),{})
                if number(remote.get('qty_available',0))<qty or any(o['symbol']==symbol and o['side']=='sell' for o in snap['open_orders']):
                    raise PaperError('Cantidad reservada o venta concurrente; no abrir cortos')
                quote_info(quote,self.clock(),30)
            self._simple_attempt(key,payload,guard)
            actions.append(dict(symbol=symbol,reason=reason or 'native_fractional_day_stop',identity=payload['client_order_id']))
        return actions

    def _adopt(self, cohort):
        # The very first begin() runs before the candidate tables exist.
        with closing(self.book.connect()) as c:
            exists = c.execute("SELECT 1 FROM sqlite_master WHERE name='ix_exits'").fetchone()
        if not exists:
            return super()._adopt(cohort)
        original = copy.deepcopy(cohort)
        with self.book.observation():
            with self.book.tx() as c:
                exits = [dict(r) for r in c.execute('SELECT * FROM ix_exits')]
                for ex in exits:
                    replacement = cohort['orders'].get(ex['identity'])
                    if replacement is None:
                        old=cohort['orders'].get(ex['logical_id'])
                        if old and old.get('status') in {'replaced','pending_replace'}:
                            raise PendingEvidence('Reemplazo aún no coherente en GET; conservar identidad y protecciones')
                        continue
                    logical = next(o for o in self.book.orders() if o['client_order_id']==ex['logical_id'])
                    if (replacement.get('replaces') != ex['old_broker_id']
                            or replacement.get('side') != 'sell' or replacement.get('type') != 'limit'
                            or replacement.get('symbol') != logical['symbol']
                            or number(replacement.get('limit_price')) != number(ex['price'])):
                        raise PaperError('Reemplazo de salida ajeno o incompatible')
                    req = json.loads(logical['request']); req['limit_price'] = ex['price']
                    parent = next(o for o in self.book.orders() if o['client_order_id']==logical['parent'])
                    parent_req = json.loads(parent['request'])
                    parent_req['take_profit']['limit_price'] = ex['price']
                    c.execute('UPDATE ma_orders SET request=? WHERE client_order_id=?', (encoded(req), logical['client_order_id']))
                    c.execute('UPDATE ma_orders SET request=? WHERE client_order_id=?', (encoded(parent_req), parent['client_order_id']))
                    c.execute("UPDATE ix_exits SET state='observed',new_broker_id=? WHERE identity=?",
                        (replacement['id'], ex['identity']))
                    actual_id = replacement['id']
                    def normalize(o):
                        if o.get('client_order_id') == ex['identity']:
                            o['client_order_id'] = ex['logical_id']; o['id'] = ex['old_broker_id']
                    for order in cohort['orders'].values():
                        for i,leg in enumerate(order.get('legs') or []):
                            if leg.get('client_order_id')==ex['logical_id']:
                                order['legs'][i]=copy.deepcopy(replacement)
                                leg=order['legs'][i]
                            normalize(leg)
                    for order in cohort['snapshot']['open_orders']:
                        normalize(order)
                    cohort['orders'].pop(ex['identity'])
                    normalize(replacement)
                    cohort['orders'][ex['logical_id']] = replacement
                    for f in cohort['activities']:
                        if f['order_id'] == actual_id:
                            f['order_id'] = ex['old_broker_id']
                # Store authentic replacement IDs/FILL links alongside logical
                # stable leg IDs; never infer fills or erase the original evidence.
                c.execute('INSERT INTO ix_evidence(at,payload) VALUES(?,?)', (stamp(), encoded(original)))
            snapshots, activities = cohort['orders'], cohort['activities']
            for row in self.book.orders():
                if row['parent'] is None and row['client_order_id'] in snapshots:
                    self.book.discover_legs(row, snapshots[row['client_order_id']])
            own = {o['id'] for o in snapshots.values()}
            if any(f.get('order_id') not in own for f in activities):
                raise PaperError('FILL sin orden localizada')
            for row in self.book.orders():
                if row['client_order_id'] in snapshots:
                    order = snapshots[row['client_order_id']]
                    self.book.record(row, order, [f for f in activities if f.get('order_id') == order['id']])
            self.book.reconcile(cohort['snapshot'])

    def manage(self, signals=None):
        if not self.management or not self.session:
            return []
        if (not self.last_snapshot or self.last_snapshot['clock'].get('is_open') is not True
                or self.clock()>=instant(self.last_snapshot['clock']['next_close'])):
            return []  # Leave native protection intact; do not stage a doomed PATCH.
        signals = signals or {}
        report = self.book.report()
        actions = self._manage_fractions(signals)
        for parent in report['orders']:
            if parent['parent'] or parent['side'] != 'buy' or parent['status'] != 'filled' or parent['symbol']=='SPY':
                continue
            symbol = parent['symbol']
            qty = number(report['positions'].get(symbol, {}).get('qty', 0))
            if qty <= 0:
                continue
            # Only manage this candidate's own entries, never imported legacy.
            if not parent['intent_key'].startswith('paper-cash-10-v1:'):
                continue
            legs = [o for o in report['orders'] if o['parent'] == parent['client_order_id']]
            take = next((o for o in legs if json.loads(o['request'])['type']=='limit' and o['status'] in {'new','accepted'}), None)
            stop = next((o for o in legs if json.loads(o['request'])['type']=='stop' and o['status'] in {'new','accepted'}), None)
            if not take or not stop or self.protection_issues(report):
                self.entries = False
                actions.append(dict(symbol=symbol, reason='Protección incompleta: entradas pausadas; revisión requerida'))
                continue
            with self.book.read() as c:
                first = c.execute('SELECT MIN(transaction_time) FROM ma_fills WHERE client_order_id=?', (parent['client_order_id'],)).fetchone()[0]
                old = c.execute('SELECT 1 FROM ix_exits WHERE logical_id=?', (take['client_order_id'],)).fetchone()
            if old:
                continue  # No automatic PATCH retry, even after restart or uncertainty.
            elapsed = (self.clock()-instant(first)).total_seconds()
            signal = signals.get(symbol)
            if signal and signal.get('observed_at') and 0 <= (self.clock()-instant(signal['observed_at'])).total_seconds() <= 90:
                prior = self.deterioration.get(symbol, (None, 0))
                if prior[0] != signal['observed_at']:
                    self.deterioration[symbol] = (signal['observed_at'], prior[1]+1 if signal.get('deteriorated') is True else 0)
            else:
                self.deterioration.pop(symbol, None)
            reason = ('time_60m' if elapsed >= 3600 else 'signal_two_observations'
                if self.deterioration.get(symbol, (None,0))[1] >= 2 else None)
            if reason is None:
                continue
            quote = self.provider.quote(symbol)
            info = quote_info(quote, self.clock(), 30)
            price = number(info['bid']).quantize(Decimal('.01'))
            if price <= number(json.loads(stop['request'])['stop_price']) + number('.01'):
                actions.append(dict(symbol=symbol, reason='Stop nativo en zona de disparo; conservar protección'))
                continue
            identity_ = 'ix-'+hashlib.sha256((take['client_order_id']+':exit-v1').encode()).hexdigest()[:32]
            with self.book.tx() as c:
                c.execute('INSERT INTO ix_exits VALUES(?,?,?,?,?,?,?,?)',
                    (identity_, take['client_order_id'], take['broker_id'], str(price), reason, 'attempted', None, stamp()))
            self.book.event('exit_attempt', dict(symbol=symbol, reason=reason, identity=identity_, native_stop_retained=True))
            def guard():
                if not self.management or not self.session:
                    raise PaperError('Gestión detenida; no reemplazar')
                quote_info(quote, self.clock(), 30)
                snap = self.last_snapshot
                if not snap or snap['clock'].get('is_open') is not True or self.clock() >= instant(snap['clock']['next_close']):
                    raise PaperError('Mercado cerrado; conservar protecciones')
            try:
                self.provider.replace_take(take['broker_id'], str(price), identity_, guard)
            except APIError as e:
                self.entries = False
                if 400 <= e.status < 500 and e.status != 429:
                    with self.book.tx() as c:c.execute("UPDATE ix_exits SET state='rejected' WHERE identity=?",(identity_,))
            except UncertainResponse:
                self.entries = False
            self._sync()
            actions.append(dict(symbol=symbol, reason=reason, identity=identity_))
        return actions

    def cycle(self, signals=None):
        with self.mutex, contexto_datos(self.book.path.parent):
            if not self.session:
                raise PaperError('Activación manual requerida')
            try:
                snap = self._sync()
                exits = self.manage(signals)
                result = analyze(self.provider, self.settings, clock=self.clock)
                result.update(execution=[], exits=exits,policy=self.policy_status()['version'],authorization=self.policy_status())
                if self._control()['paused']:self.entries=False
                for row in result['ranking']:
                    quote=getattr(self.provider,'analysis_quote',self.provider.quote)(row['symbol'])
                    # Connected forecasts come only from the independent observer;
                    # synthetic fixtures are never read by a connected provider.
                    source=(getattr(self.provider,'fixture_signals',{}).get(row['symbol'],{}) if self.provider.synthetic
                        else (signals or {}).get(row['symbol'],{}))
                    row.update(source)
                    try:
                        row['execution_quote']=quote_info(quote,self.clock(),30)
                        row['spread_bps']=row['execution_quote']['spread_bps']
                    except PaperError:row['quality_ok']=False
                    if not self.provider.synthetic:
                        try:row['fresh']=0<=(self.clock()-instant(row.get('observed_at'))).total_seconds()<=90 and self.clock()<instant(row.get('valid_until'))
                        except PaperError:row['fresh']=False
                    decision=decide(row,synthetic=self.provider.synthetic,authorization=self.policy_status())
                    row['policy_decision']=decision
                    if row['symbol']=='SPY':
                        row.update(decision='referencia',reasons=['SPY excluida de compras']);continue
                    if row['decision']!='candidato' or not decision['allowed']:
                        row['decision']='esperar';row['reasons'].append(decision['reason']);continue
                    if not self.entries:continue
                    try:
                        key,payload=self._payload(row,result['market']['session'],quote)
                        self._risk(self.last_snapshot or snap,payload)
                        sent=self._send(key,payload)
                        result['execution'].append(dict(symbol=row['symbol'],sent=sent))
                        if payload.get('order_class')=='simple':
                            result['exits'].extend(self._manage_fractions(signals or {}))
                        if self.protection_issues(self.book.report()):
                            self.pause();break
                    except PaperError as e:
                        result['execution'].append(dict(symbol=row['symbol'],sent=False,reason=str(e)))
                        if isinstance(e,(PendingEvidence,UncertainResponse,APIError)) or self.book.report()['blocked']:raise
                result['decision']='candidatos' if any(r['decision']=='candidato' and r.get('policy_decision',{}).get('allowed') for r in result['ranking']) else 'no_operar'
                self.book.analysis(result)
                self.last_error = None
                return result
            except Exception as e:
                self.entries = False
                self.book.request_pause()
                self.last_error = str(e) if isinstance(e, PaperError) else 'Fallo interno; sesión de entradas pausada'
                raise PaperError(self.last_error) from None

    def _capture(self,remaining):
        cohort=super()._capture(remaining)
        with self.book.read() as c:
            exists=c.execute("SELECT 1 FROM sqlite_master WHERE name='ix_exits'").fetchone()
            exits=[dict(r) for r in c.execute('SELECT * FROM ix_exits')] if exists else []
        for ex in exits:
            if ex['identity'] not in cohort['orders']:
                if remaining()<=0:raise PendingEvidence('Plazo GET agotado recuperando salida')
                order=self.provider.find(ex['identity'])
                if remaining()<=0:raise PendingEvidence('Plazo GET agotado recuperando salida')
                if order:cohort['orders'][ex['identity']]=order
        return cohort

    def status(self):
        result=super().status()
        with self.mutex,contexto_datos(self.book.path.parent),self.book.read() as c:
            exists=c.execute("SELECT 1 FROM sqlite_master WHERE name='ix_exits'").fetchone()
            result['exit_actions']=[dict(r) for r in c.execute('SELECT * FROM ix_exits')] if exists else []
            result['protection_issues']=self.protection_issues(result)
            result['policy']=self.policy_status()
            from .trial import reference_inventory
            result['reference_inventory']=reference_inventory(result,result['policy'])
        return result
