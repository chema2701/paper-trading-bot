"""Optional replacement of an owned native take-profit; fixed PAPER origin only."""
import http.client
import json
import re
import ssl

from broker.alpaca_paper import APIError, PAPER_URL, PaperError, UncertainResponse, number
from multiasset.provider import Provider, Transport


class ExitTransport(Transport):
    def request(self, service, method, path, payload=None, guard=None, remaining=None):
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

    def replace_take(self, broker_id, price, identity, guard):
        return self.transport.request('trade', 'PATCH', '/v2/orders/'+broker_id,
            dict(limit_price=price, client_order_id=identity), guard=guard)
