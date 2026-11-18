"""Optional replacement of an owned native take-profit; fixed PAPER origin only."""
import http.client
import json
import re
import ssl
import copy
import hashlib
from datetime import timedelta

from broker.alpaca_paper import APIError, PAPER_URL, PaperError, UncertainResponse, number
from multiasset.provider import Provider, Transport,instant,eastern_day
from .fractional import validate_simple


class ExitTransport(Transport):
    def request(self, service, method, path, payload=None, guard=None, remaining=None, *, legacy_spy=False):
        simple=method=='POST' and isinstance(payload,dict) and payload.get('order_class')=='simple'
        cancel=method=='DELETE'
        if simple or cancel:
            if (service!='trade' or self.config.base_url!=PAPER_URL or remaining is not None
                or (simple and path!='/v2/orders')
                or (cancel and (payload is not None or not re.fullmatch(r'/v2/orders/[a-zA-Z0-9-]+',path)))
                or guard is None):raise PaperError('Falta ruta/guardia de sesión PAPER para fracciones')
            if simple:
                if legacy_spy:
                    from .legacy_spy import validate
                    validate(payload)
                else:validate_simple(payload)
            self.gate.acquire();guard()
            conn=http.client.HTTPSConnection('paper-api.alpaca.markets',timeout=15,context=ssl.create_default_context())
            try:
                conn.request(method,path,body=None if cancel else json.dumps(payload,allow_nan=False).encode(),headers={
                    'APCA-API-KEY-ID':self.config.key_id,'APCA-API-SECRET-KEY':self.config.secret,
                    'Content-Type':'application/json','Accept':'application/json'})
                response=conn.getresponse()
                if not 200<=response.status<300:raise APIError(response.status)
                raw=response.read(1024*1024+1)
                if cancel:return None
                if len(raw)>1024*1024:raise ValueError
                return json.loads(raw)
            except (OSError,ValueError,http.client.HTTPException):
                raise UncertainResponse('Respuesta fraccionaria incierta; recuperar GET sin reenviar') from None
            finally:conn.close()
        if method != 'PATCH':
            return super().request(service, method, path, payload, guard, remaining)
        if (service != 'trade' or self.config.base_url != PAPER_URL or remaining is not None
                or not re.fullmatch(r'/v2/orders/[a-zA-Z0-9-]+', path)
                or not isinstance(payload, dict) or set(payload) != {'limit_price', 'client_order_id'}
                or not re.fullmatch(r'ix-[0-9a-f]{32}', payload['client_order_id'])
                or number(payload['limit_price']) < 1
                or number(payload['limit_price']).as_tuple().exponent < -2):
            raise PaperError('Reemplazo de salida paper inválido')
        if guard is None:
            raise PaperError('Falta autorización de sesión y protección para reemplazar salida')
        self.gate.acquire()
        guard()
        conn = http.client.HTTPSConnection('paper-api.alpaca.markets', timeout=15,
            context=ssl.create_default_context())
        try:
            conn.request('PATCH', path, body=json.dumps(payload).encode(), headers={
                'APCA-API-KEY-ID': self.config.key_id, 'APCA-API-SECRET-KEY': self.config.secret,
                'Content-Type': 'application/json', 'Accept': 'application/json'})
            response = conn.getresponse()
            if not 200 <= response.status < 300:
                raise APIError(response.status)
            raw = response.read(1024*1024+1)
            if len(raw) > 1024*1024:
                raise UncertainResponse('Reemplazo incierto; recuperar por GET')
            return json.loads(raw)
        except (OSError, ValueError, http.client.HTTPException):
            raise UncertainResponse('Reemplazo incierto; no repetir PATCH') from None
        finally:
            conn.close()


class ManagedProvider(Provider):
    def __init__(self, config, settings):
        super().__init__(config, settings, ExitTransport(config, settings))
        self.market_cache=None

    def find(self,identity):
        try:
            order=self.get('/v2/orders:by_client_order_id',client_order_id=identity)
            # A simple order has no bracket hierarchy to expand. Keep the exact
            # canonical GET response, avoiding a redundant ID request.
            return order if order.get('order_class')=='simple' else self.order(order['id'])
        except APIError as e:
            if e.status==404:return None
            raise

    def market(self,at=None,clock=None):
        from datetime import datetime,timezone
        evaluate=clock or ((lambda:at) if at is not None else lambda:datetime.now(timezone.utc))
        remote=self.clock();now=evaluate()
        if abs((now-instant(remote['timestamp'])).total_seconds())>30:raise PaperError('Reloj del proveedor antiguo')
        if self.market_cache and self.market_cache['session']==eastern_day(instant(remote['timestamp'])):
            return dict(self.market_cache,clock=remote,observed_at=remote['timestamp'],clock_received_at=now.isoformat())
        result=super().market(at=at,clock=clock);self.market_cache=copy.deepcopy(result)
        return result

    def data(self,symbols,market):
        from .learning import save
        path=self.config.root/'runtime/integrated/market-cache.json'
        cached=None
        if path.is_file():
            try:
                cached=json.loads(path.read_text(encoding='utf-8'))
                if cached['symbols']!=symbols or cached['feed']!=self.settings.feed:raise ValueError
            except Exception:raise PaperError('Caché de mercado incompatible; conservar y revisar') from None
        bars=copy.deepcopy(cached['bars']) if cached else {s:[] for s in symbols}
        if not cached or cached['last_complete']!=market['last_complete']:
            start=((instant(cached['last_complete']+'T00:00:00Z')-timedelta(days=4)).date().isoformat() if cached
                else (instant(market['observed_at'])-timedelta(days=550)).date().isoformat())
            token=None;seen=set()
            for _ in range(100):
                params=dict(symbols=','.join(symbols),timeframe='1Day',start=start,
                    end=market['last_complete']+'T23:59:59Z',adjustment='all',feed=self.settings.feed,limit=10000,sort='asc')
                if token:params['page_token']=token
                page=self.get('/v2/stocks/bars',service='data',**params)
                for symbol,rows in page['bars'].items():
                    if symbol not in bars:raise PaperError('Símbolo inesperado en caché')
                    merged={b['t']:b for b in bars[symbol]};merged.update({b['t']:b for b in rows})
                    bars[symbol]=[merged[t] for t in sorted(merged)][-550:]
                token=page.get('next_page_token')
                if not token:break
                if token in seen:raise PaperError('Paginación incompleta')
                seen.add(token)
            else:raise PaperError('Paginación incompleta')
            snapshot=dict(symbols=symbols,feed=self.settings.feed,bars=bars,last_complete=market['last_complete'])
            fingerprint=hashlib.sha256(json.dumps(snapshot,sort_keys=True).encode()).hexdigest()
            # Keep Windows paths below MAX_PATH in nested synthetic/restored
            # workspaces. Compare content to detect even a prefix collision.
            history=path.parent/'market-cache-history'/(fingerprint[:24]+'.json')
            if history.exists():
                if json.loads(history.read_text(encoding='utf-8'))!=snapshot:raise PaperError('Colisión de identidad de caché; conservar ambos datos y revisar')
            else:save(history,snapshot)
            save(path,snapshot)
        quotes=self.get('/v2/stocks/quotes/latest',service='data',symbols=','.join(symbols),feed=self.settings.feed)['quotes']
        self.analysis_quotes=copy.deepcopy(quotes)
        return bars,quotes

    def analysis_quote(self,symbol):
        # Policy analysis uses the same batched authentic quotes as ranking.
        # Freshness is rechecked per row; sending obtains a fresh single quote.
        return copy.deepcopy(getattr(self,'analysis_quotes',{}).get(symbol))

    def replace_take(self, broker_id, price, identity, guard):
        return self.transport.request('trade', 'PATCH', '/v2/orders/'+broker_id,
            dict(limit_price=price, client_order_id=identity), guard=guard)

    def submit(self,payload,guard=None):
        if payload.get('order_class')=='simple':
            validate_simple(payload)
            return self.transport.request('trade','POST','/v2/orders',payload,guard=guard)
        return super().submit(payload,guard)

    def cancel_owned(self,broker_id,guard):
        return self.transport.request('trade','DELETE','/v2/orders/'+broker_id,guard=guard)

    def submit_legacy_spy(self,payload,guard):
        return self.transport.request('trade','POST','/v2/orders',payload,guard=guard,legacy_spy=True)
