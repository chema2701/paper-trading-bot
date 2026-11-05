"""Alpaca-only transport: fixed TLS hosts, throttling, no POST retry, no redirects."""
import http.client
import json
import re
import ssl
import threading
import time
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlsplit

from broker.alpaca_paper import APIError, PaperError, UncertainResponse, number
from multiasset.evidence import ReadDeadline

UTC = timezone.utc


def instant(text):
    try:
        value = datetime.fromisoformat(text.replace('Z', '+00:00'))
        if value.tzinfo is None:
            raise ValueError
        return value.astimezone(UTC)
    except (AttributeError, ValueError, TypeError):
        raise PaperError('Timestamp del proveedor inválido') from None


def eastern_day(value):
    # Modern US DST rules, valid 2007 onward. No external tzdata dependency on Windows.
    year = value.year
    if year < 2007:
        raise PaperError('Calendario anterior a 2007 no soportado')
    march = datetime(year, 3, 1, tzinfo=UTC)
    november = datetime(year, 11, 1, tzinfo=UTC)
    start = march + timedelta(days=(6 - march.weekday()) % 7 + 7, hours=7)
    end = november + timedelta(days=(6 - november.weekday()) % 7, hours=6)
    return value.astimezone(timezone(timedelta(hours=-4 if start <= value < end else -5))).date().isoformat()


class Throttle:
    def __init__(self, limit, clock=time.monotonic, sleep=time.sleep):
        self.limit, self.clock, self.sleep = limit, clock, sleep
        self.calls, self.lock = deque(), threading.Lock()
        self.blocked_until = 0

    def acquire(self, remaining=None):
        with self.lock:
            while True:
                budget = remaining() if remaining is not None else None
                if budget is not None and budget <= 0:
                    raise ReadDeadline('Ventana GET agotada durante espera de cuota')
                now = self.clock()
                while self.calls and now - self.calls[0] >= 60:
                    self.calls.popleft()
                delay = max(0, self.blocked_until - now)
                if len(self.calls) >= self.limit:
                    delay = max(delay, 60 - (now - self.calls[0]))
                if delay <= 0:
                    self.calls.append(now)
                    return
                self.sleep(min(delay + 0.01, 1, budget) if budget is not None else min(delay + 0.01, 1))

    def cooldown(self, seconds):
        with self.lock:
            self.blocked_until = self.clock() + max(60, min(seconds, 3600))


def validate_entry(p):
    fields = {'symbol', 'side', 'type', 'time_in_force', 'qty', 'limit_price', 'order_class',
              'take_profit', 'stop_loss', 'extended_hours', 'client_order_id'}
    if (not isinstance(p, dict) or set(p) != fields or p['side'] != 'buy' or p['type'] != 'limit'
            or p['time_in_force'] != 'gtc' or p['order_class'] != 'bracket' or p['extended_hours'] is not False
            or not re.fullmatch(r'[A-Z]{1,5}(?:\.[A-Z])?', str(p['symbol']))
            or not re.fullmatch(r'ma-[0-9a-f]{32}', str(p['client_order_id']))):
        raise PaperError('Solo entrada larga limit/gtc bracket nativa, sin horario extendido')
    q, price = number(p['qty']), number(p['limit_price'])
    if q <= 0 or q != q.to_integral_value() or price < 1 or price.as_tuple().exponent < -2:
        raise PaperError('Bracket requiere acciones enteras y precio en centavos >= USD 1')
    if set(p['take_profit']) != {'limit_price'} or set(p['stop_loss']) != {'stop_price'}:
        raise PaperError('Protecciones bracket inválidas')
    stop, take = number(p['stop_loss']['stop_price']), number(p['take_profit']['limit_price'])
    if not 0 < stop <= price - number('0.01') < price < take:
        raise PaperError('Precios de bracket inválidos')
    if any(v.as_tuple().exponent < -2 for v in [stop, take]):
        raise PaperError('Protecciones deben expresarse en centavos')


class Transport:
    def __init__(self, config, settings):
        config.require_credentials()
        if settings.environment != 'paper':
            raise PaperError('Configuración sintética nunca puede crear un transporte conectado')
        self.config = config
        self.gate = Throttle(settings.requests_per_minute)

    def request(self, service, method, path, payload=None, guard=None, remaining=None):
        parsed = urlsplit(path)
        if parsed.scheme or parsed.netloc or parsed.fragment or '\\' in path or '..' in path:
            raise PaperError('Ruta rechazada')
        valid = service == 'trade' and method == 'GET' and (
            parsed.path in {'/v2/account', '/v2/positions', '/v2/clock', '/v2/calendar', '/v2/assets',
                            '/v2/orders', '/v2/orders:by_client_order_id', '/v2/account/activities'}
            or re.fullmatch(r'/v2/orders/[a-zA-Z0-9-]+', parsed.path))
        valid = valid or (service == 'data' and method == 'GET' and parsed.path in
                         {'/v2/stocks/bars', '/v2/stocks/quotes/latest'})
        if service == 'trade' and method == 'POST' and path == '/v2/orders':
            validate_entry(payload)
            valid = True
        if not valid:
            raise PaperError('Operación fuera del motor paper')
        if remaining is not None and method != 'GET':
            raise PaperError('La ventana de recuperación solo admite GET')
        self.gate.acquire(remaining=remaining)
        timeout = 15 if remaining is None else min(15, remaining())
        if timeout <= 0:
            raise ReadDeadline('Ventana GET agotada antes de conectar')
        if guard is not None:
            guard()  # Last local gate AFTER rate-limit waits, immediately before network.
        host = 'paper-api.alpaca.markets' if service == 'trade' else 'data.alpaca.markets'
        connection = http.client.HTTPSConnection(host, timeout=timeout, context=ssl.create_default_context())
        try:
            body = None if payload is None else json.dumps(payload, allow_nan=False).encode()
            connection.request(method, path, body=body, headers={'APCA-API-KEY-ID': self.config.key_id,
                'APCA-API-SECRET-KEY': self.config.secret, 'Content-Type': 'application/json', 'Accept': 'application/json'})
            response = connection.getresponse()
            if response.status == 429:
                try:
                    retry = int(response.getheader('Retry-After', '60'))
                except ValueError:
                    retry = 60
                self.gate.cooldown(retry)
            if not 200 <= response.status < 300:
                raise APIError(response.status)
            raw = response.read(16 * 1024 * 1024 + 1)
            if remaining is not None and remaining() <= 0:
                raise ReadDeadline('Respuesta fuera de la ventana GET; no adoptar evidencia')
            if len(raw) > 16 * 1024 * 1024:
                raise UncertainResponse('Respuesta demasiado grande; operativa bloqueada')
            try:
                return json.loads(raw)
            except (ValueError, UnicodeError):
                raise UncertainResponse('Respuesta JSON inválida') from None
        except (OSError, http.client.HTTPException):
            raise UncertainResponse('Conexión Alpaca interrumpida; no reenviar órdenes') from None
        finally:
            connection.close()


class Provider:
    synthetic = False

    def __init__(self, config, settings, transport=None):
        self.config, self.settings = config, settings
        if settings.environment != 'paper':
            raise PaperError('Provider conectado solo admite configuración paper')
        self.transport = transport or Transport(config, settings)
        self._remaining = None

    @contextmanager
    def read_window(self, remaining):
        previous = self._remaining
        self._remaining = remaining
        try:
            yield
        finally:
            self._remaining = previous

    def get(self, path, service='trade', **params):
        options = {} if self._remaining is None else dict(remaining=self._remaining)
        return self.transport.request(service, 'GET', path + ('?' + urlencode(params) if params else ''), **options)

    def account(self):
        a = self.get('/v2/account')
        if (a.get('id') != self.config.account_id or a.get('status') != 'ACTIVE' or a.get('currency') != 'USD'
                or any(a.get(k) is not False for k in ['trading_blocked', 'account_blocked', 'trade_suspended_by_user'])
                or number(a['cash']) < 0 or number(a['short_market_value']) != 0
                or number(a['long_market_value']) > number(a['equity']) + number('0.01')):
            raise PaperError('Cuenta paper no coincide o tiene bloqueo/deuda/cortos')
        return a

    def clock(self):
        return self.get('/v2/clock')

    def snapshot(self):
        a = self.account()
        positions = self.get('/v2/positions')
        orders = self.get('/v2/orders', status='open', limit=500, nested='false')
        if (not isinstance(positions, list) or not isinstance(orders, list) or len(orders) >= 500
                or any(p.get('side') != 'long' or number(p['qty']) <= 0 or p.get('asset_class') not in (None, 'us_equity') for p in positions)
                or len({p['symbol'] for p in positions}) != len(positions)):
            raise PaperError('Snapshot incompleto o posiciones no soportadas')
        return dict(account=a, positions=positions, open_orders=orders, clock=self.clock())

    def find(self, identity):
        try:
            order = self.get('/v2/orders:by_client_order_id', client_order_id=identity)
            return self.order(order['id'])
        except APIError as e:
            if e.status == 404:
                return None
            raise

    def order(self, broker_id):
        if not re.fullmatch(r'[a-zA-Z0-9-]+', str(broker_id)):
            raise PaperError('ID de orden inválido')
        return self.get('/v2/orders/' + broker_id, nested='true')

    def activities(self):
        result, token, seen = [], None, set()
        for _ in range(100):
            params = dict(activity_types='FILL', direction='asc', page_size=100)
            if token:
                params['page_token'] = token
            page = self.get('/v2/account/activities', **params)
            if not isinstance(page, list):
                raise PaperError('Actividades inválidas')
            result.extend(page)
            if len(page) < 100:
                return result
            token = page[-1]['id']
            if token in seen:
                break
            seen.add(token)
        raise PaperError('Historial FILL incompleto; no operar')

    def submit(self, payload, guard=None):
        validate_entry(payload)
        return self.transport.request('trade', 'POST', '/v2/orders', payload, guard=guard)

    def market(self, at=None, clock=None):
        # Explicit `at` remains usable for a single deterministic observation.
        # Connected callers pass a running clock: receipt follows GET/quota waits.
        evaluate = clock or ((lambda: at) if at is not None else lambda: datetime.now(UTC))
        remote_clock = self.clock()
        received = evaluate()
        observed = instant(remote_clock['timestamp'])
        if abs((received - observed).total_seconds()) > 30:
            raise PaperError('Reloj del proveedor desactualizado o reloj local desajustado')
        end = eastern_day(observed)
        calendar = self.get('/v2/calendar', start=(observed - timedelta(days=550)).date().isoformat(), end=end)
        sessions = sorted({r['date'] for r in calendar if r['date'] < end})
        if not sessions or (remote_clock.get('is_open') is True and not any(r['date'] == end for r in calendar)):
            raise PaperError('Calendario del proveedor incompleto')
        return dict(clock=remote_clock, session=end, last_complete=sessions[-1], sessions=sessions,
                    observed_at=observed.isoformat(), clock_received_at=received.isoformat(), source='Alpaca calendar/clock')

    def assets(self):
        rows = self.get('/v2/assets', status='active', asset_class='us_equity')
        if not isinstance(rows, list):
            raise PaperError('Universo Alpaca incompleto')
        return {r['symbol']: r for r in rows if r.get('class') == 'us_equity'
                and r.get('status') == 'active' and r.get('tradable') is True
                and r.get('exchange') in {'NYSE', 'NASDAQ', 'ARCA', 'AMEX', 'BATS', 'NYSEARCA'}}

    def data(self, symbols, market):
        result = {s: [] for s in symbols}
        start = (instant(market['observed_at']) - timedelta(days=550)).date().isoformat()
        token, seen = None, set()
        for _ in range(100):
            params = dict(symbols=','.join(symbols), timeframe='1Day', start=start,
                          end=market['last_complete'] + 'T23:59:59Z', adjustment='all',
                          feed=self.settings.feed, limit=10000, sort='asc')
            if token:
                params['page_token'] = token
            page = self.get('/v2/stocks/bars', service='data', **params)
            for symbol, bars in page['bars'].items():
                if symbol not in result:
                    raise PaperError('Símbolo ajeno en datos')
                result[symbol].extend(bars)
            token = page.get('next_page_token')
            if not token:
                quotes = self.get('/v2/stocks/quotes/latest', service='data',
                                  symbols=','.join(symbols), feed=self.settings.feed)['quotes']
                return result, quotes
            if token in seen:
                break
            seen.add(token)
        raise PaperError('Paginación de barras incompleta')

    def quote(self, symbol):
        return self.get('/v2/stocks/quotes/latest', service='data', symbols=symbol,
                        feed=self.settings.feed)['quotes'].get(symbol)
