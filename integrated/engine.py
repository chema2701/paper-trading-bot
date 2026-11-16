"""Candidate engine reuses the transactional outbox, reconciliation and OS lock.

Connected entries remain NO OPERAR. Synthetic accepted decisions test the entire
execution path. Time/signal exits replace an owned take-profit, retaining the
native stop; they never cancel a bracket or create an independent short sale.
"""
import copy
import hashlib
import json
import uuid
import tempfile
from pathlib import Path
from contextlib import closing
from decimal import Decimal, ROUND_UP

from broker.alpaca_paper import PaperError, UncertainResponse, APIError, number
from execution.accounting_lock import contexto_datos
from execution.alpaca_ledger import TERMINAL
from multiasset.engine import Engine, analyze, protection_issues
from multiasset.ledger import encoded, identity, stamp
from multiasset.provider import instant
from multiasset.strategy import quote_info
from multiasset.evidence import PendingEvidence
from .profile import PROFILE, entry_decision
from .lease import Lease


class CandidateEngine(Engine):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.management = False
        self.deterioration = {}
        self.model_lease = None
        self.account_lease = None

    def begin(self, account, enable=False):
        self._authorize(account)
        with self.mutex:
            if self.session:
                raise PaperError('El motor ya tiene una sesión')
            self.model_lease = Lease(self.config.root/'runtime/model-session-owner')
            try:
                self.account_lease = Lease(Path(tempfile.gettempdir())/'trading-bot-paper-account-leases'/self.config.account_id)
                self.account_lease.__enter__()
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
                if enable:
                    self.enable(account)
            except BaseException:
                self.close()
                raise

    def enable(self, account):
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
        issues = protection_issues(report)
        if issues:
            raise PaperError('; '.join(issues))
        held = {p['symbol'] for p in snap['positions'] if number(p['qty']) > 0}
        if any(p.get('side') != 'long' or number(p['qty']) <= 0 for p in snap['positions']):
            raise PaperError('Solo posiciones largas')
        reserved, pending = Decimal(0), set()
        for o in report['orders']:
            if o['side'] == 'buy' and o['status'] not in TERMINAL:
                req = json.loads(o['request'])
                if req.get('order_class') != 'bracket':
                    raise PaperError('Entrada pendiente sin protección nativa')
                reserved += max(Decimal(0), number(req['qty'])-number(o['filled_qty'])) * number(req['limit_price'])
                pending.add(o['symbol'])
        value = Decimal(0)
        symbols = held | pending
        if proposed:
            value = number(proposed['qty']) * number(proposed['limit_price'])
            if proposed['symbol'] == 'SPY' or proposed['symbol'] in symbols:
                raise PaperError('SPY es referencia o el símbolo ya tiene posición/entrada')
            if number(proposed['qty']) != 1 or value > 10:
                raise PaperError('Máximo USD 10 y una acción entera por entrada protegida')
            if number(proposed['stop_loss']['stop_price']) < number(proposed['limit_price']) * number('.98'):
                raise PaperError('La protección ampliaría el disparador de pérdida del 2%')
            symbols.add(proposed['symbol'])
        if len(symbols) > 10:
            raise PaperError('Máximo diez posiciones, incluidas SPY y entradas pendientes')
        if reserved + value > number(account['cash']):
            raise PaperError('Efectivo disponible insuficiente; margen prohibido')
        return dict(cash=str(number(account['cash'])), reserved=str(reserved), positions=len(symbols),
            budget='available_cash', daily_cutoff=None)

    def _payload(self, signal, session, quote):
        if signal['symbol'] == 'SPY':
            raise PaperError('SPY excluida de nuevas compras')
        allowed, reason = entry_decision(signal, synthetic=self.provider.synthetic)
        if not allowed:
            raise PaperError(reason)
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
        return key, payload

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
        actions = []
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
            if not take or not stop or protection_issues(report):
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
                if not self.provider.synthetic:
                    result = dict(at=self.clock().isoformat(), policy='frozen-no-trade-1.01',
                        decision='no_operar', ranking=[], execution=[], exits=exits)
                else:
                    result = analyze(self.provider, self.settings, clock=self.clock)
                    result.update(execution=[], exits=exits)
                    for row in result['ranking']:
                        row.update(getattr(self.provider, 'fixture_signals', {}).get(row['symbol'], {}))
                        if row['symbol']=='SPY':
                            row.update(decision='referencia', reasons=['SPY excluida de compras'])
                            continue
                        if not self.entries or row['decision'] != 'candidato':
                            continue
                        try:
                            key, payload = self._payload(row, result['market']['session'], self.provider.quote(row['symbol']))
                            self._risk(self.last_snapshot or snap, payload)
                            sent = self._send(key, payload)
                            result['execution'].append(dict(symbol=row['symbol'], sent=sent))
                            # A partial must suspend new risk immediately.
                            if protection_issues(self.book.report()):
                                self.pause()
                                break
                        except PaperError as e:
                            result['execution'].append(dict(symbol=row['symbol'], sent=False, reason=str(e)))
                            if isinstance(e, (PendingEvidence, UncertainResponse, APIError)) or self.book.report()['blocked']:
                                raise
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
        return result
