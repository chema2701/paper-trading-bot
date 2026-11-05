"""Autonomous paper engine. No entry point starts on import.

Public internal interface: analyze(), status(), begin(), enable(), cycle(),
pause(), close(). It exposes JSON-compatible signals, positions and events for
a future API, without opening any server or remote access.
"""
import json
import threading
import time
import uuid
from contextlib import closing, nullcontext
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN, ROUND_UP

from broker.alpaca_paper import APIError, PaperError, UncertainResponse, number
from execution.accounting_lock import contexto_datos, BloqueoOcupadoError
from execution.alpaca_ledger import TERMINAL
from multiasset.ledger import Ledger, identity, stamp
from multiasset.evidence import PendingEvidence, ReadDeadline, SnapshotMismatch
from multiasset.provider import instant, eastern_day
from multiasset.settings import encoded
from multiasset.strategy import rank, quote_info

ACTIVE_PROTECTION = {'new', 'accepted', 'partially_filled'}
_owners = set()
_owners_guard = threading.Lock()


def analyze(provider, settings, at=None, clock=None):
    """`at` labels the start only; freshness always uses the evaluation clock."""
    clock = clock or (lambda: datetime.now(timezone.utc))
    started = at if at is not None else clock()
    provider.account()  # Fail closed on wrong account, even for analysis.
    market = provider.market(clock=clock)
    assets = provider.assets()
    bars, quotes = provider.data(list(settings.universe), market)
    received = clock()
    # Refresh after all downloads: distinguish elapsed download time from clock skew.
    remote_clock = provider.clock()
    evaluated = clock()
    observed = instant(remote_clock['timestamp'])
    if abs((evaluated - observed).total_seconds()) > 30 or evaluated < received or received < started:
        raise PaperError('Reloj del proveedor desajustado o reloj local retrocedió durante análisis')
    if eastern_day(observed) != market['session']:
        raise PaperError('Cambió la sesión durante descarga; repetir análisis sin órdenes')
    market = dict(market, clock=remote_clock, clock_received_at=evaluated.isoformat())
    ranking = rank(settings, assets, bars, quotes, market, clock=clock)
    finished = clock()
    if finished < evaluated:
        raise PaperError('Reloj local retrocedió durante evaluación; repetir análisis sin órdenes')
    return dict(at=finished.isoformat(), started_at=started.isoformat(), received_at=received.isoformat(),
                evaluated_at=evaluated.isoformat(), finished_at=finished.isoformat(), market=market, ranking=ranking,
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
    def __init__(self, provider, settings, clock=None, monotonic=None,
                 read_attempts=3, read_timeout=20):
        settings.validate()
        if type(read_attempts) is not int or not 1 <= read_attempts <= 5 or not 0 < read_timeout <= 30:
            raise PaperError('Ventana de recuperación GET inválida')
        if (settings.environment == 'synthetic') != (getattr(provider, 'synthetic', False) is True):
            raise PaperError('Entornos sintético y conectado no pueden mezclarse')
        self.provider, self.settings = provider, settings
        self.config = provider.config
        self.book = Ledger(self.config)
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.monotonic = monotonic or time.monotonic
        self.read_attempts, self.read_timeout = read_attempts, read_timeout
        self.sync_status = dict(state='unobserved', attempts=0)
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

    def _capture(self, remaining):
        """GET only. Capture everything before opening an accounting transaction."""
        def get(method, *args):
            if remaining() <= 0:
                raise ReadDeadline('Se agotó la ventana GET; entradas pausadas')
            value = method(*args)
            if remaining() <= 0:
                raise ReadDeadline('La respuesta excedió la ventana GET; no adoptar observación')
            return value

        get(self.provider.account)  # Validate key/account before order evidence.
        originals = self.book.orders()
        snapshots = {}
        for row in originals:
            if row['parent'] is not None:
                continue
            order = get(self.provider.find, row['client_order_id'])
            if order is None:
                if row['status'] == 'prepared' or (row['status'] == 'canceled' and not row['broker_id']):
                    continue
                if row['status'] in {'submitting', 'uncertain'}:
                    raise PendingEvidence('Orden intentada aún no localizada: conservar identidad, nunca repetir POST')
                raise SnapshotMismatch('Orden previamente visible ausente en esta observación')
            snapshots[row['client_order_id']] = order
            for leg in order.get('legs') or []:
                snapshots[leg['client_order_id']] = leg
        for row in originals:
            if row['parent'] and row['client_order_id'] not in snapshots:
                snapshots[row['client_order_id']] = get(self.provider.order, row['broker_id'])
        return dict(orders=snapshots, activities=get(self.provider.activities), snapshot=get(self.provider.snapshot))

    @staticmethod
    def _evidence_key(cohort):
        """Stable financial evidence only; clock/mark-to-market changes are irrelevant."""
        def fields(row, names):
            numeric = {'qty', 'filled_qty', 'filled_avg_price', 'price', 'cash'}
            return [str(number(row[k]).normalize()) if k in numeric and row.get(k) is not None else row.get(k) for k in names]
        snap = cohort['snapshot']
        return encoded(dict(
            orders=sorted((fields(o, ['id', 'client_order_id', 'symbol', 'side', 'status', 'qty', 'filled_qty', 'filled_avg_price'])
                           for o in cohort['orders'].values()), key=encoded),
            fills=sorted((fields(f, ['id', 'order_id', 'symbol', 'side', 'qty', 'price', 'transaction_time'])
                          for f in cohort['activities']), key=encoded),
            account=fields(snap['account'], ['id', 'cash']),
            positions=sorted((fields(p, ['symbol', 'qty']) for p in snap['positions']), key=encoded),
            open_orders=sorted((fields(o, ['id', 'client_order_id', 'symbol', 'status', 'qty', 'filled_qty'])
                                for o in snap['open_orders']), key=encoded)))

    def _adopt(self, cohort):
        """Atomic application: any unresolved skew rolls back this ENTIRE cohort."""
        snapshots, activities = cohort['orders'], cohort['activities']
        with self.book.observation():
            for row in self.book.orders():
                if row['parent'] is None and row['client_order_id'] in snapshots:
                    self.book.discover_legs(row, snapshots[row['client_order_id']])
            own_ids = {o['id'] for o in snapshots.values()}
            if any(f.get('order_id') not in own_ids for f in activities):
                raise SnapshotMismatch('FILL de orden no localizada; confirmar mediante GET, sin adoptar movimiento ajeno')
            # Entries precede exits; no fill is inferred from account/position deltas.
            for row in self.book.orders():
                if row['client_order_id'] in snapshots:
                    order = snapshots[row['client_order_id']]
                    self.book.record(row, order, [f for f in activities if f.get('order_id') == order['id']])
            self.book.reconcile(cohort['snapshot'])

    def _pause_evidence(self, attempt, reason):
        self.entries = False
        self.last_snapshot = None
        self.sync_status = dict(state='recovering', attempts=attempt, reason=reason)
        with self.book.tx() as c:
            c.execute('UPDATE ma_meta SET paused=1')
        self.book.event('sync_recovering', self.sync_status)

    def _sync(self):
        """Bounded GET recovery. Never retry POST or clear a persistent block.

        Quantity/average/status skew stays pending, even if the read budget ends.
        A financial snapshot mismatch is confirmed only by three consecutive,
        identical complete cohorts whose own order/FILL evidence agrees.
        Immutable identity/parameter/FILL conflicts remain immediately blocking.
        """
        deadline = self.monotonic() + self.read_timeout
        remaining = lambda: deadline - self.monotonic()
        previous, confirmations = None, 0
        self.last_snapshot = None
        try:
            for attempt in range(1, self.read_attempts + 1):
                cohort = None
                try:
                    window = getattr(self.provider, 'read_window', lambda _: nullcontext())
                    with window(remaining):
                        cohort = self._capture(remaining)
                    if remaining() <= 0:
                        raise ReadDeadline('Ventana GET agotada antes de adoptar evidencia')
                    self._adopt(cohort)
                except PendingEvidence as error:
                    self._pause_evidence(attempt, str(error))
                    if isinstance(error, SnapshotMismatch) and cohort is not None:
                        key = self._evidence_key(cohort)
                        confirmations = confirmations + 1 if key == previous else 1
                        previous = key
                        if confirmations >= 3:
                            raise PaperError('Discrepancia financiera confirmada en tres observaciones completas estables')
                    else:
                        previous, confirmations = None, 0
                    if attempt < self.read_attempts and remaining() > 0:
                        continue
                    self.sync_status['state'] = 'pending'
                    raise PendingEvidence('Evidencia aún pendiente tras GET acotados; entradas pausadas, sin bloquear ni reenviar') from None
                self.last_snapshot = cohort['snapshot']
                self.sync_status = dict(state='coherent', attempts=attempt, recovered=attempt > 1)
                if attempt > 1:
                    self.book.event('sync_recovered', dict(self.sync_status, entries_enabled=False))
                return self.last_snapshot
        except (UncertainResponse, APIError):
            if self.sync_status.get('state') != 'pending':
                self._pause_evidence(attempt, 'Lectura interrumpida; conservar identidades y recuperar por GET')
                self.sync_status['state'] = 'pending'
            raise
        except PaperError:
            self.entries = False
            self.sync_status = dict(state='blocked', attempts=attempt)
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
        if not self.entries or self._control()['paused']:
            raise PaperError('Entradas pausadas durante recuperación; no preparar ni enviar otra orden')
        # Recheck the provider calendar immediately before preparing each POST.
        market = self.provider.market(clock=self.clock)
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
                result = analyze(self.provider, self.settings, clock=self.clock)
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
                        synchronization=self.sync_status,
                        notice='Pausar/detener no cancela entradas GTC pendientes ni protecciones, ni liquida posiciones. Stops nativos operan en sesión regular, sin garantizar precio.')
