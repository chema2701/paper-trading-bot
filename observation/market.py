"""Market-data-only fixed-origin GET; explicit IEX, pagination and low quota."""
import http.client
import json
import ssl
import time
from collections import deque
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode

from .common import ObservationError, instant, now, read_json, stamp

HOST = 'data.alpaca.markets'
PATH = '/v2/stocks/bars'


class MarketDataGET:
    authenticity = 'provider_market_data'

    def __init__(self, credential_file, universe, clock=now, monotonic=time.monotonic, sleep=time.sleep):
        try:
            config = read_json(credential_file)
        except (OSError, ValueError):
            raise ObservationError('credentials_unavailable', 'Archivo paper existente no disponible; detalles ocultos.') from None
        if config.get('mode') != 'alpaca_paper' or config.get('base_url') != 'https://paper-api.alpaca.markets':
            raise ObservationError('paper_credentials_required')
        values = [config.get('key_id'),config.get('secret')]
        if any(not isinstance(v,str) or not v.strip() or '<' in v or '\n' in v or '\r' in v for v in values):
            raise ObservationError('invalid_paper_credentials')
        self._headers = {'APCA-API-KEY-ID':values[0], 'APCA-API-SECRET-KEY':values[1], 'Accept':'application/json'}
        self.universe, self.clock, self.monotonic, self.sleep = set(universe), clock, monotonic, sleep
        self.calls, self.blocked_until = deque(), 0.
        self.remaining = 0
        self.last_meta = None

    def begin_cycle(self):
        self.remaining = 12

    def bars_page(self, params, cancelled=lambda: False):
        self.last_meta = None
        allowed = {'symbols','timeframe','start','end','limit','adjustment','feed','sort','asof','currency','page_token'}
        if (set(params)-allowed or params.get('feed') != 'iex' or params.get('sort') != 'asc'
                or params.get('asof') != '-' or params.get('currency') != 'USD'
                or params.get('timeframe') not in ('1Min','1Day') or params.get('limit') != 10000
                or not set(params.get('symbols','').split(',')) <= self.universe
                or params.get('adjustment') != ('raw' if params['timeframe']=='1Min' else 'all')):
            raise ObservationError('market_request_rejected')
        current = self.monotonic()
        while self.calls and current-self.calls[0]>=60:
            self.calls.popleft()
        if self.remaining <= 0 or len(self.calls)>=30 or current<self.blocked_until:
            raise ObservationError('market_rate_budget', 'Cuota local o espera del proveedor; no se cambia de feed.')
        if self.calls:
            delay = max(0., .55-(current-self.calls[-1]))
            while delay>0:
                if cancelled():
                    raise ObservationError('paused')
                self.sleep(min(delay,.1)); delay -= min(delay,.1)
        if cancelled():
            raise ObservationError('paused')
        self.calls.append(self.monotonic()); self.remaining-=1
        started, tick = self.clock(), self.monotonic()
        self.last_meta = dict(started_at=stamp(started), host=HOST, path=PATH, method='GET', params=dict(params),
                              authenticity=self.authenticity, http_status=None)
        conn = http.client.HTTPSConnection(HOST, timeout=10, context=ssl.create_default_context())
        try:
            conn.request('GET', PATH+'?'+urlencode(params), headers=self._headers)
            response = conn.getresponse()
            self.last_meta['http_status'] = response.status
            received = self.clock()
            date_header = response.getheader('Date')
            try:
                server = instant(parsedate_to_datetime(date_header))
                offset = (server-instant(received)).total_seconds()
            except (ValueError,TypeError,ObservationError):
                server,offset = None,None
            self.last_meta.update(received_at=stamp(received), latency_ms=round((self.monotonic()-tick)*1000,3),
                                  provider_date=stamp(server) if server else None, clock_offset_seconds=offset)
            if response.status != 200:
                if response.status == 429:
                    try:
                        wait = min(3600,max(60,int(response.getheader('Retry-After') or '60')))
                    except ValueError:
                        wait = 60
                    self.blocked_until = self.monotonic()+wait
                raise ObservationError(f'market_http_{response.status}', f'Alpaca datos: HTTP {response.status}; cuerpo oculto, sin fallback.')
            raw = response.read(16*1024*1024+1)
            self.last_meta.update(received_at=stamp(self.clock()), latency_ms=round((self.monotonic()-tick)*1000,3))
            if len(raw)>16*1024*1024:
                raise ObservationError('market_response_too_large')
            try:
                obj = json.loads(raw, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
            except (ValueError,UnicodeError):
                raise ObservationError('market_invalid_json') from None
            if not isinstance(obj,dict) or not isinstance(obj.get('bars'),dict):
                raise ObservationError('market_invalid_schema')
            return obj,raw,dict(self.last_meta)
        except (OSError,http.client.HTTPException):
            self.last_meta.update(received_at=stamp(self.clock()),latency_ms=round((self.monotonic()-tick)*1000,3))
            raise ObservationError('market_transport_error','No se pudo obtener datos de mercado; detalles privados ocultos.') from None
        finally:
            conn.close()