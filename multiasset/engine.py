"""Autonomous paper engine. No entry point starts on import.

Public internal interface: analyze(), status(), begin(), enable(), cycle(),
pause(), close(). It exposes JSON-compatible signals, positions and events for
a future API, without opening any server or remote access.
"""
import json
import threading
import uuid
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN, ROUND_UP

from broker.alpaca_paper import APIError, PaperError, UncertainResponse, number
from execution.accounting_lock import contexto_datos, BloqueoOcupadoError
from execution.alpaca_ledger import TERMINAL
from multiasset.ledger import Ledger, identity, stamp
from multiasset.provider import instant, eastern_day
from multiasset.strategy import rank, quote_info

ACTIVE_PROTECTION = {'new', 'accepted', 'partially_filled'}
_owners = set()
_owners_guard = threading.Lock()


def analyze(provider, settings, at=None):
    at = at or datetime.now(timezone.utc)
    provider.account()  # Fail closed on wrong account, even for analysis.
    market = provider.market(at)
    assets = provider.assets()
    bars, quotes = provider.data(list(settings.universe), market)
    ranking = rank(settings, assets, bars, quotes, market, at)
    return dict(at=at.isoformat(), market=market, ranking=ranking,
                configuration=settings.fingerprint, strategy=settings.rules['version'],
                decision='candidatos' if any(r['decision'] == 'candidato' for r in ranking) else 'no_operar',
                orders_sent=False, disclaimer='Puntuaciones de reglas comparativas; no garantizan rentabilidad')


def protection_issues(report):
    issues = []
    for symbol, position in report['positions'].items():
        qty = number(position['qty'])
        if qty <= 0:
            continue
        totals = {'stop': Decimal(0), 'limit': Decimal(0)}
        parents = {o['client_order_id']: o for o in report['orders'] if o['parent'] is None}
        for order in report['orders']:
            if order['symbol'] != symbol or order['status'] not in ACTIVE_PROTECTION or not order['parent']:
                continue
            parent = parents.get(order['parent'])
            if not parent or parent['status'] != 'filled':
                continue
            req = json.loads(order['request'])
            if req['type'] in totals:
                totals[req['type']] += max(Decimal(0), number(req['qty']) - number(order['filled_qty']))
        if any(q < qty for q in totals.values()):
            issues.append(symbol + ': posición sin stop y take-profit nativos activos para toda la cantidad; entrada parcial o legado requiere revisión')
    return issues


class Engine:
    def __init__(self, provider, settings, clock=None):
        settings.validate()
        if (settings.environment == 'synthetic') != (getattr(provider, 'synthetic', False) is True):
            raise PaperError('Entornos sintético y conectado no pueden mezclarse')
        self.provider, self.settings = provider, settings
        self.config = provider.config
        self.book = Ledger(self.config)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.session = None
        self.owner_lock = None
        self.entries = False
        self.last_error = None
        self.last_snapshot = None
        self.mutex = threading.RLock()
        self.pause_file = self.book.path.parent / 'pause-request'

    def _authorize(self, account):
        if account != self.config.account_id:
            raise PaperError('Debe autorizar el UUID exacto de la cuenta paper revisada')

    def begin(self, account, enable=False):
        self._authorize(account)
        with self.mutex:
            if self.session:
                raise PaperError('El motor ya tiene una sesión')
            with _owners_guard:
                if str(self.book.path) in _owners:
                    raise PaperError('Ya existe otro motor local para esta cuenta/base')
                _owners.add(str(self.book.path))
            self.owner_lock = contexto_datos(self.book.path.parent / 'engine-owner', timeout=0)
            try:
                self.owner_lock.__enter__()  # Held for process/session lifetime; kernel releases on crash.
            except BaseException:
                self.owner_lock = None
                with _owners_guard:
                    _owners.discard(str(self.book.path))
                raise
            self.session = uuid.uuid4().hex
            try:
                with contexto_datos(self.book.path.parent):
                    with self.book.tx() as c:
                        c.execute('UPDATE ma_meta SET paused=1,session_owner=?,session_active=1,configuration=?',
                                  (self.session, self.settings.fingerprint))
                    self.book.event('session_started', dict(session=self.session, entries_enabled=False))
                    self._sync()
                    self.book.abandon_prepared()
                if enable:
                    self.enable(account)
            except BaseException:
                self.close()
                raise

    def enable(self, account):
        self._authorize(account)
        with self.mutex, contexto_datos(self.book.path.parent):
            if not self.session:
                raise PaperError('Inicie una sesión nueva; el arranque siempre restablece APAGADO')
            self.settings.require_ready()
            snap = self._sync()
            self.book.ready()
            self._risk(snap)
            self.pause_file.unlink(missing_ok=True)  # Explicit enable only; never removed at default startup.
            with self.book.tx() as c:
                c.execute('UPDATE ma_meta SET paused=0 WHERE session_owner=?', (self.session,))
            self.entries = True
            self.book.event('entries_enabled', dict(session=self.session, configuration=self.settings.fingerprint))

    def pause(self):
        self.book.request_pause()  # Visible to in-flight cycle before waiting for its mutex.
        self.entries = False
        with self.mutex, contexto_datos(self.book.path.parent):
            self.entries = False
            with self.book.tx() as c:
                c.execute('UPDATE ma_meta SET paused=1')
            self.book.event('paused', dict(message='No se enviarán nuevas compras. Entradas GTC pendientes y salidas nativas permanecen en Alpaca.'))

    def close(self):
        with self.mutex:
            self.entries = False
            try:
                if self.session:
                    with contexto_datos(self.book.path.parent):
                        with self.book.tx() as c:
                            c.execute('UPDATE ma_meta SET paused=1,session_active=0 WHERE session_owner=?', (self.session,))
                        self.book.event('session_stopped', dict(session=self.session, orders_canceled=False, positions_closed=False))
            finally:
                self.session = None
                if self.owner_lock:
                    self.owner_lock.__exit__(None, None, None)
                    self.owner_lock = None
                    with _owners_guard:
                        _owners.discard(str(self.book.path))

    def _sync(self):
        """Canonical REST + unique FILL IDs; events/POST responses never book fills."""
        self.provider.account()
        originals = self.book.orders()
        snapshots = {}
        try:
            for row in originals:
                if row['parent'] is not None:
                    continue
                order = self.provider.find(row['client_order_id'])
                if order is None:
                    # Local abandonment of an unattempted ma intention is also safe.
                    if row['status'] == 'prepared' or (row['status'] == 'canceled' and not row['broker_id']):
                        continue
                    if row['status'] in {'submitting', 'uncertain'}:
                        raise UncertainResponse('Orden intentada aún no localizada: no reenviar ni crear otra identidad')
                    raise PaperError('Orden persistida desapareció de Alpaca')
                self.book.discover_legs(row, order)
                snapshots[row['client_order_id']] = order
                for leg in order.get('legs') or []:
                    snapshots[leg['client_order_id']] = leg
            rows = self.book.orders()
            # If the parent endpoint stops nesting closed legs, retrieve by broker ID.
            for row in rows:
                if row['parent'] and row['client_order_id'] not in snapshots:
                    snapshots[row['client_order_id']] = self.provider.order(row['broker_id'])
            activities = self.provider.activities()
            own_ids = {o['id'] for o in snapshots.values()}
            if any(f.get('order_id') not in own_ids for f in activities):
                raise PaperError('Ejecuciones de órdenes ajenas; no adoptar ni corregir silenciosamente')
            # Record entries before exits, irrespective of arrival order of broker activity pages.
            for row in rows:
                if row['client_order_id'] in snapshots:
                    order = snapshots[row['client_order_id']]
                    self.book.record(row, order, [f for f in activities if f.get('order_id') == order['id']])
            snap = self.provider.snapshot()
            self.book.reconcile(snap)
            self.last_snapshot = snap
            return snap
        except (UncertainResponse, APIError):
            raise  # A transport interruption is recoverable by GET; outbox remains durable.
        except PaperError:
            self.book.block('Evidencia externa incompatible o conciliación fallida; revisar órdenes y FILL')
            raise

    def _risk(self, snap, proposed=None):
        self.settings.require_ready()
        report = self.book.report()
        self.book.ready()
        pending = [o for o in report['orders'] if o['status'] in {'submitting', 'uncertain', 'prepared'}]
        if pending:
            raise PaperError('Órdenes inciertas o preparadas pendientes; no permitir entradas')
        issues = protection_issues(report)
        if issues:
            raise PaperError('; '.join(issues))
        at = self.clock()
        observed = instant(snap['clock']['timestamp'])
        if abs((at - observed).total_seconds()) > 30:
            raise PaperError('Reloj de mercado antiguo o desajustado')
        limits = {k: number(v) for k, v in self.settings.limits.items()}
        account = snap['account']
        equity, previous = number(account['equity']), number(account['last_equity'])
        if previous <= 0 or equity <= 0:
            raise PaperError('Patrimonio anterior/actual inválido para pérdida diaria')
        day = eastern_day(observed)
        with self.book.tx() as c:
            c.execute('INSERT OR IGNORE INTO ma_days(day,previous_equity) VALUES(?,?)', (day, str(previous)))
            baseline = c.execute('SELECT previous_equity,breached FROM ma_days WHERE day=?', (day,)).fetchone()
            if number(baseline[0]) != previous:
                raise PaperError('Cambió el patrimonio de referencia diario; revisar cuenta')
            breached = bool(baseline[1]) or previous - equity >= limits['daily_loss']
            if breached:
                c.execute('UPDATE ma_days SET breached=1 WHERE day=?', (day,))
        if breached:
            raise PaperError('Límite de pérdida diaria alcanzado; bloqueado por el resto de la sesión de mercado')
        held = {p['symbol'] for p in snap['positions'] if number(p['qty']) > 0}
        reserved, pending_symbols = Decimal(0), set()
        for o in report['orders']:
            if o['side'] == 'buy' and o['status'] not in TERMINAL:
                req = json.loads(o['request'])
                if req.get('order_class') != 'bracket':
                    raise PaperError('Orden heredada activa sin bracket; revisión requerida')
                reserved += (number(req['qty']) - number(o['filled_qty'])) * number(req['limit_price'])
                pending_symbols.add(o['symbol'])
        exposure = sum((abs(number(p['market_value'])) for p in snap['positions']), Decimal(0))
        cap = min(limits['total_capital'], equity) * limits['max_exposure']
        value = Decimal(0) if proposed is None else number(proposed['qty']) * number(proposed['limit_price'])
        symbols = held | pending_symbols
        if proposed:
            if proposed['symbol'] in symbols:
                raise PaperError('El activo ya tiene posición o entrada pendiente')
            symbols.add(proposed['symbol'])
        if len(symbols) > int(limits['max_positions']):
            raise PaperError('Máximo de posiciones simultáneas')
        if exposure + reserved + value > cap:
            raise PaperError('Límite de exposición/capital total')
        if reserved + value > number(account['cash']):
            raise PaperError('Efectivo insuficiente sin margen, incluidas reservas de otros activos')
        if value > limits['per_trade']:
            raise PaperError('Importe por operación excedido')
        return dict(equity=str(equity), daily_loss=str(max(Decimal(0), previous-equity)),
                    exposure=str(exposure), reserved=str(reserved), exposure_limit=str(cap))

    def _payload(self, signal, session, quote):
        from multiasset.provider import validate_entry
        info = quote_info(quote, self.clock(), self.settings.quote_max_age)
        if info['spread_bps'] > self.settings.rules['max_spread_bps']:
            raise PaperError('Spread actual excede límite')
        if number(info['ask']) < number(self.settings.rules['min_price']):
            raise PaperError('Precio actual inferior al mínimo')
        # Marketable limit caps dollar commitment, including gaps/slippage above limit.
        price = (number(info['ask']) * number('1.001')).quantize(Decimal('.01'), rounding=ROUND_UP)
        qty = (number(self.settings.limits['per_trade']) / price).to_integral_value(rounding=ROUND_DOWN)
        if qty < 1:
            raise PaperError('Importe insuficiente para una acción entera con bracket nativa')
        stop = (price * (1 - number(self.settings.limits['stop_loss']))).quantize(Decimal('.01'), rounding=ROUND_DOWN)
        take = (price * (1 + number(self.settings.limits['take_profit']))).quantize(Decimal('.01'), rounding=ROUND_UP)
        if stop > number(info['bid']) - number('.01'):
            raise PaperError('Stop demasiado cercano al mercado para bracket')
        key = ':'.join([self.settings.rules['version'], session, signal['symbol']])
        payload = dict(symbol=signal['symbol'], side='buy', type='limit', time_in_force='gtc',
                       qty=str(qty), limit_price=str(price), order_class='bracket',
                       take_profit=dict(limit_price=str(take)), stop_loss=dict(stop_price=str(stop)),
                       extended_hours=False, client_order_id=identity(self.config.account_id, key))
        validate_entry(payload)
        return key, payload

    def _control(self):
        with closing(self.book.connect()) as c:
            result = dict(c.execute('SELECT * FROM ma_meta').fetchone())
        if self.pause_file.exists():
            result['paused'] = 1
        return result

    def _send(self, key, payload):
        if not self.entries or self._control()['paused'] or not self.session:
            raise PaperError('Nuevas entradas pausadas')
        snap = self._sync()
        # Recheck the provider calendar immediately before preparing each POST.
        market = self.provider.market(self.clock())
        if market['clock'].get('is_open') is not True or snap['clock'].get('is_open') is not True:
            raise PaperError('Mercado cerrado; no enviar ni encolar órdenes nuevas')
        if market['session'] not in key:
            raise PaperError('La señal pertenece a otra sesión')
        self._risk(snap, payload)
        # Snapshot and quote can change during reconciliation or throttling.
        quote = quote_info(self.provider.quote(payload['symbol']), self.clock(), self.settings.quote_max_age)
        if (quote['spread_bps'] > self.settings.rules['max_spread_bps']
                or number(quote['ask']) > number(payload['limit_price'])
                or number(payload['stop_loss']['stop_price']) > number(quote['bid']) - number('.01')):
            raise PaperError('Cotización cambió; esperar nuevo análisis')
        old = next((o for o in self.book.orders() if o['client_order_id'] == payload['client_order_id']), None)
        if old:
            return False  # Same symbol/session is never submitted twice, including rejected/canceled.
        self.book.stage(key, payload)
        existing = self.provider.find(payload['client_order_id'])
        if existing is not None:
            self._sync()
            return False
        if not self.entries or self._control()['paused']:
            return False
        self.book.submitting(payload['client_order_id'])  # Durable marker; transaction closes before network.
        def final_guard():
            if not self.entries or self._control()['paused'] or not self.session:
                raise PaperError('Pausa recibida antes de POST; conservar identidad sin reintentar')
            now = self.clock()
            latest = quote_info(quote_for_guard, now, self.settings.quote_max_age)
            if (latest['spread_bps'] > self.settings.rules['max_spread_bps']
                    or number(latest['ask']) > number(payload['limit_price'])
                    or number(payload['stop_loss']['stop_price']) > number(latest['bid']) - number('.01')):
                raise PaperError('Cotización final incompatible con entrada/protección')
            if (abs((now - instant(snap['clock']['timestamp'])).total_seconds()) > 30
                    or now >= instant(snap['clock']['next_close'])):
                raise PaperError('Reloj/sesión cambiaron durante espera del proveedor; no enviar')
        try:
            quote_for_guard = self.provider.quote(payload['symbol'])
            # No network in final_guard; it is also called after Transport throttling.
            quote_info(quote_for_guard, self.clock(), self.settings.quote_max_age)
            self.provider.submit(payload, guard=final_guard)
        except (APIError, UncertainResponse):
            self.book.uncertain(payload['client_order_id'])
        except PaperError:
            self.book.uncertain(payload['client_order_id'])
            self.entries = False
            with self.book.tx() as c:
                c.execute('UPDATE ma_meta SET paused=1')
            raise
        self._sync()
        self.book.event('entry_attempt', dict(symbol=payload['symbol'], client_order_id=payload['client_order_id']))
        latest = next(o for o in self.book.orders() if o['client_order_id'] == payload['client_order_id'])
        if latest['status'] in {'rejected', 'canceled', 'expired'}:
            self.entries = False
            with self.book.tx() as c:
                c.execute('UPDATE ma_meta SET paused=1')
            self.book.event('entry_stopped', dict(symbol=payload['symbol'], status=latest['status'], reason='Revisar incidencia antes de habilitar otra sesión'))
        return True

    def cycle(self):
        with self.mutex, contexto_datos(self.book.path.parent):
            if not self.session:
                raise PaperError('Motor detenido; iniciar explícitamente')
            try:
                snap = self._sync()
                result = analyze(self.provider, self.settings, self.clock())
                result['execution'] = []
                self.book.analysis(result)
                control = self._control()
                if control['paused']:
                    self.entries = False
                if self.entries and result['market']['clock'].get('is_open') is True:
                    self._risk(snap)
                    for signal in result['ranking']:
                        if not self.entries:
                            break
                        if signal['decision'] != 'candidato':
                            continue
                        try:
                            key, payload = self._payload(signal, result['market']['session'], self.provider.quote(signal['symbol']))
                            self._risk(self.last_snapshot or snap, payload)
                            sent = self._send(key, payload)
                            result['execution'].append(dict(symbol=signal['symbol'], sent=sent))
                        except PaperError as e:
                            # Risk stops are visible; never substitute another order for an ambiguous one.
                            result['execution'].append(dict(symbol=signal['symbol'], sent=False, reason=str(e)))
                            if isinstance(e, (UncertainResponse, APIError)) or self.book.report()['blocked']:
                                raise
                    self.book.analysis(result)
                self.last_error = None
                return result
            except Exception as error:
                self.entries = False
                self.last_error = str(error) if isinstance(error, PaperError) else 'Error interno; entradas pausadas, revisar pruebas/configuración'
                with self.book.tx() as c:
                    c.execute('UPDATE ma_meta SET paused=1')
                self.book.event('error', dict(reason=self.last_error, entries_enabled=False))
                raise PaperError(self.last_error) from None

    def status(self):
        with self.mutex, contexto_datos(self.book.path.parent):
            report = self.book.report()
            with _owners_guard:
                running = bool(self.session) or str(self.book.path) in _owners
            if not running:
                try:
                    with contexto_datos(self.book.path.parent / 'engine-owner', timeout=0):
                        pass
                except BloqueoOcupadoError:
                    running = True
            return dict(report, running=running,
                        entries_enabled=running and not bool(self._control()['paused']),
                        pending_limits=self.settings.pending, reviewed=self.settings.reviewed,
                        protection_issues=protection_issues(report), last_error=self.last_error,
                        notice='Pausar/detener no cancela entradas GTC pendientes ni protecciones, ni liquida posiciones. Stops nativos operan en sesión regular, sin garantizar precio.')
