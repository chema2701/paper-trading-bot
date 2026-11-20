"""OKX v5 REST client pinned to DEMO Trading.

Facts from the official v5 documentation (read 2026-11-20, https://www.okx.com/docs-v5/en/):
  - Demo REST host: https://openapi.okx.com, and every demo request carries the header `x-simulated-trading: 1`.
  - Signature: Base64(HMAC-SHA256(secret, timestamp + METHOD + requestPath(+query) + body)), ISO-8601 UTC ms timestamp;
    requests more than 30 s away from server time are rejected (50102).
  - `expTime` request header (Unix ms): OKX discards the request if it is processed after that time. Orders use it so a
    lost reply can be resolved: once expTime has passed and OKX does not know the clOrdId, the order was never accepted.

Safety properties enforced HERE, not by callers:
  - The host and the demo header are constants; there is no parameter, environment variable or setting that removes them.
  - Only the endpoints listed in ALLOWED can be called (no withdrawals, transfers, deposits or sub-account operations).
  - A transport failure on a trading POST raises Uncertain (never "success"); the caller must reconcile by clOrdId.
"""
import base64
import hashlib
import hmac
import json
import socket
import ssl
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from urllib.parse import urlencode

DEMO_REST = 'https://openapi.okx.com'
DEMO_HEADER = ('x-simulated-trading', '1')
DEMO_WS = dict(public='wss://wspap.okx.com/ws/v5/public', private='wss://wspap.okx.com/ws/v5/private',
               business='wss://wspap.okx.com/ws/v5/business')
USER_AGENT = 'paper-candidate-okx-demo/1'

PUBLIC = {('GET', '/api/v5/public/time'), ('GET', '/api/v5/public/instruments'), ('GET', '/api/v5/public/funding-rate-history'),
          ('GET', '/api/v5/market/tickers'), ('GET', '/api/v5/market/ticker'), ('GET', '/api/v5/market/candles'),
          ('GET', '/api/v5/market/history-candles'), ('GET', '/api/v5/system/status')}
PRIVATE = {('GET', '/api/v5/account/config'), ('GET', '/api/v5/account/instruments'), ('GET', '/api/v5/account/balance'), ('GET', '/api/v5/account/positions'),
           ('GET', '/api/v5/account/trade-fee'), ('GET', '/api/v5/trade/order'), ('GET', '/api/v5/trade/orders-pending'),
           ('GET', '/api/v5/trade/orders-history'), ('GET', '/api/v5/trade/fills'), ('GET', '/api/v5/trade/fills-history'),
           ('GET', '/api/v5/trade/orders-algo-pending'),
           ('POST', '/api/v5/account/set-leverage'), ('POST', '/api/v5/trade/order'), ('POST', '/api/v5/trade/cancel-order'),
           ('POST', '/api/v5/trade/cancel-algos'), ('POST', '/api/v5/trade/order-algo')}
ALLOWED = PUBLIC | PRIVATE
TRADING = {('POST', '/api/v5/trade/order'), ('POST', '/api/v5/trade/cancel-order'), ('POST', '/api/v5/trade/cancel-algos'),
           ('POST', '/api/v5/trade/order-algo'), ('POST', '/api/v5/account/set-leverage')}

# Documented codes the integration reacts to
ORDER_NOT_FOUND = {'51603'}
WRONG_ENVIRONMENT = {'50101', '50119'}   # key not for this environment / key does not exist
TIMESTAMP = {'50102'}


class OkxError(RuntimeError):
    """OKX answered and rejected the request (definitive)."""

    def __init__(self, code, message, data=None, path=''):
        self.code, self.message, self.data, self.path = str(code), message or '', data, path
        super().__init__(f'OKX {code}: {message}' if message else f'OKX {code}')


class NetworkError(ConnectionError):
    """The request could not be completed (no answer). For GETs: retry later."""


class Uncertain(NetworkError):
    """A trading POST may or may not have reached OKX. Reconcile by client id before anything else."""


class NotAllowed(PermissionError):
    """Endpoint outside the demo whitelist: never sent."""


def _iso_ms(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.') + f'{int(epoch * 1000) % 1000:03d}Z'


def sign(secret, timestamp, method, path, body=''):
    mac = hmac.new(secret.encode(), f'{timestamp}{method.upper()}{path}{body}'.encode(), hashlib.sha256)
    return base64.b64encode(mac.digest()).decode()


def urllib_transport(method, url, headers, body, timeout):
    """Returns (status, bytes). Raises NetworkError when no HTTP answer arrived."""
    if not url.startswith(DEMO_REST + '/'):
        raise NotAllowed('Host fuera del entorno demo')
    request = urllib.request.Request(url, data=body.encode() if body else None, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=ssl.create_default_context()) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:          # OKX answers errors with a JSON body
        return error.code, error.read()
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, ssl.SSLError, OSError) as error:
        raise NetworkError(f'{type(error).__name__}: {getattr(error, "reason", error)}') from None


class DemoClient:
    """REST client for OKX Demo Trading. `credentials` is a callable returning (api_key, secret, passphrase) or None."""

    def __init__(self, credentials=None, transport=urllib_transport, clock=time.time, min_interval=0.12, timeout=10,
                 sleep=time.sleep):
        self.credentials, self.transport, self.clock = credentials, transport, clock
        self.min_interval, self.timeout, self.sleep = min_interval, timeout, sleep
        self.offset = 0.0                 # server - local seconds, measured by sync_time()
        self.lock = threading.Lock()
        self._last = 0.0
        self.calls = 0
        self.last_error = None

    # ---- time -------------------------------------------------------------------------------------
    def sync_time(self):
        before = self.clock()
        data = self.get('/api/v5/public/time')
        after = self.clock()
        server = int(data[0]['ts']) / 1000
        self.offset = server - (before + after) / 2
        return self.offset

    def now(self):
        return self.clock() + self.offset

    # ---- core -------------------------------------------------------------------------------------
    def get(self, path, params=None, private=False):
        return self._request('GET', path, params=params, private=private)

    def post(self, path, body, exp_ms=None):
        return self._request('POST', path, body=body, private=True, exp_ms=exp_ms)

    def _request(self, method, path, params=None, body=None, private=False, exp_ms=None):
        key = (method, path)
        if key not in ALLOWED:
            raise NotAllowed(f'{method} {path} no está permitido en la integración OKX DEMO')
        private = private or key in PRIVATE
        query = ('?' + urlencode({k: v for k, v in (params or {}).items() if v is not None})) if params else ''
        request_path = path + query
        payload = json.dumps(body, separators=(',', ':')) if body is not None else ''
        headers = {'Content-Type': 'application/json', 'Accept': 'application/json', 'User-Agent': USER_AGENT,
                   DEMO_HEADER[0]: DEMO_HEADER[1]}
        if private:
            creds = self.credentials() if self.credentials else None
            if not creds:
                raise OkxError('local', 'Faltan las credenciales DEMO: configúralas desde el dashboard', path=path)
            api_key, secret, passphrase = creds
            stamp = _iso_ms(self.now())
            headers.update({'OK-ACCESS-KEY': api_key, 'OK-ACCESS-SIGN': sign(secret, stamp, method, request_path, payload),
                            'OK-ACCESS-TIMESTAMP': stamp, 'OK-ACCESS-PASSPHRASE': passphrase})
        if exp_ms is not None:
            headers['expTime'] = str(int(exp_ms))
        assert headers[DEMO_HEADER[0]] == '1'            # pinned to demo, independent of any caller
        with self.lock:
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                self.sleep(wait)
            self._last = time.monotonic()
            self.calls += 1
        try:
            status, raw = self.transport(method, DEMO_REST + request_path, headers, payload, self.timeout)
        except NotAllowed:
            raise
        except NetworkError as error:
            self.last_error = str(error)
            if key in TRADING:
                raise Uncertain(f'Sin respuesta de OKX para {path}: {error}') from None
            raise
        try:
            doc = json.loads(raw.decode('utf-8') or '{}')
        except ValueError:
            self.last_error = f'HTTP {status}: respuesta no JSON'
            if key in TRADING and status >= 500:
                raise Uncertain(f'Respuesta ilegible de OKX ({status}) para {path}') from None
            raise NetworkError(f'HTTP {status}: respuesta no JSON') from None
        code = str(doc.get('code', ''))
        if code != '0':
            data = doc.get('data') or []
            detail = next((d for d in data if isinstance(d, dict) and str(d.get('sCode', '0')) != '0'), None)
            if detail is not None:
                raise OkxError(detail.get('sCode'), detail.get('sMsg') or doc.get('msg'), data, path)
            self.last_error = f'{code}: {doc.get("msg")}'
            if key in TRADING and status >= 500 and not code:
                raise Uncertain(f'Error de servidor {status} sin código para {path}')
            raise OkxError(code or status, doc.get('msg'), data, path)
        self.last_error = None
        return doc.get('data') or []
