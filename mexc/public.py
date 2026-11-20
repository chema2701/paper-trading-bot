"""Public MEXC market data. GET only, whitelisted documented paths, no credentials."""
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = 'https://api.mexc.com'
USER_AGENT = 'trading-bot-research/1.0'
# Documented public endpoints only (spot v3 market data and futures market endpoints).
SPOT_PATHS = {'/api/v3/time', '/api/v3/exchangeInfo', '/api/v3/klines', '/api/v3/ticker/bookTicker', '/api/v3/ticker/24hr'}
FUTURES_PATHS = ('/api/v1/contract/detail', '/api/v1/contract/ticker', '/api/v1/contract/kline/',
                 '/api/v1/contract/funding_rate/', '/api/v1/contract/funding_rate/history')


class MarketDataError(RuntimeError):
    """Public data unavailable, rate-limited or malformed; never retried silently in a loop."""


def _urllib(url, timeout):
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT, 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            return reply.status, reply.read(8_000_000)
    except urllib.error.HTTPError as error:
        return error.code, error.read(4096)


class PublicClient:
    """Spot IP weight budget is 300 per 10 s; futures market endpoints are 10-20 per 2 s.
    A conservative global pace (min_interval) keeps well below both."""

    def __init__(self, transport=_urllib, min_interval=0.25, timeout=10, clock=time.monotonic, sleep=time.sleep):
        self.transport, self.min_interval, self.timeout = transport, min_interval, timeout
        self.clock, self.sleep, self.lock, self.last = clock, sleep, threading.Lock(), None
        self.blocked_until = 0.0

    def get(self, path, params=None):
        if path not in SPOT_PATHS and not any(path.startswith(p) for p in FUTURES_PATHS):
            raise MarketDataError(f'Ruta no permitida: {path}')
        query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None})
        url = BASE + urllib.parse.quote(path) + ('?' + query if query else '')
        with self.lock:
            now = self.clock()
            if now < self.blocked_until:
                raise MarketDataError('Límite de ritmo de MEXC activo; esperar Retry-After')
            if self.last is not None and now - self.last < self.min_interval:
                self.sleep(self.min_interval - (now - self.last))
            self.last = self.clock()
            try:
                status, body = self.transport(url, self.timeout)
            except (OSError, ValueError) as error:
                raise MarketDataError(f'Sin conexión con MEXC ({type(error).__name__})') from None
            if status in (418, 429):
                self.blocked_until = self.clock() + 60
                raise MarketDataError(f'MEXC devolvió {status}: pausa de 60 s')
        if status != 200:
            raise MarketDataError(f'MEXC devolvió HTTP {status}')
        try:
            data = json.loads(body)
        except ValueError:
            raise MarketDataError('Respuesta no JSON') from None
        if path.startswith('/api/v1/'):
            if not isinstance(data, dict) or data.get('success') is not True:
                raise MarketDataError(f'Futuros: respuesta sin success (code={data.get("code") if isinstance(data, dict) else "?"})')
            return data['data']
        return data

    # Spot
    def spot_time(self):
        return int(self.get('/api/v3/time')['serverTime'])

    def spot_exchange_info(self, symbols):
        return self.get('/api/v3/exchangeInfo', dict(symbols=','.join(symbols)))['symbols']

    def spot_book(self, symbol):
        return self.get('/api/v3/ticker/bookTicker', dict(symbol=symbol))

    def spot_klines(self, symbol, interval='1m', start_ms=None, limit=500):
        return self.get('/api/v3/klines', dict(symbol=symbol, interval=interval, startTime=start_ms, limit=min(limit, 500)))

    # Spot, whole market (public lists used for universe discovery and bulk quotes)
    def spot_exchange_info_all(self):
        return self.get('/api/v3/exchangeInfo')['symbols']

    def spot_book_all(self):
        return self.get('/api/v3/ticker/bookTicker')

    def spot_ticker24_all(self):
        return self.get('/api/v3/ticker/24hr')

    # Futures
    def contract_detail(self, symbol):
        return self.get('/api/v1/contract/detail', dict(symbol=symbol))

    def contract_detail_all(self):
        return self.get('/api/v1/contract/detail')

    def contract_ticker_all(self):
        return self.get('/api/v1/contract/ticker')

    def contract_ticker(self, symbol):
        return self.get('/api/v1/contract/ticker', dict(symbol=symbol))

    def contract_kline(self, symbol, interval='Min1', start_s=None, end_s=None):
        return self.get('/api/v1/contract/kline/' + symbol, dict(interval=interval, start=start_s, end=end_s))

    def funding_rate(self, symbol):
        return self.get('/api/v1/contract/funding_rate/' + symbol)

    def funding_history(self, symbol, page_size=100, page_num=1):
        return self.get('/api/v1/contract/funding_rate/history', dict(symbol=symbol, page_num=page_num, page_size=page_size))
