"""Public, whitelisted read models. No execution engine or ledger is instantiated."""
import hashlib
import json
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from broker.alpaca_paper import Config, PaperError, number, regular_path
from multiasset.engine import analyze
from multiasset.provider import Provider, Transport, instant
from multiasset.settings import Settings, example, load_settings
from multiasset.strategy import rank

UTC = timezone.utc
METRICS = {'sma_fast', 'sma_slow', 'momentum', 'volatility', 'dollar_volume', 'spread_bps', 'ask'}
READ_ENDPOINTS = {'trade': {'/v2/account', '/v2/clock', '/v2/calendar', '/v2/assets',
                          '/v2/positions', '/v2/orders', '/v2/account/activities'},
                  'data': {'/v2/stocks/bars', '/v2/stocks/quotes/latest'}}


def utcnow():
    return datetime.now(UTC)


def empty_finance(reason='La fuente no contiene datos de cartera verificados'):
    return dict(verified=False, observed_at=None, positions=None, orders=None, fills=None,
                results=None, reason=reason)


def clean_analysis(raw, universe):
    """Never serialize a config/account object or arbitrary remote fields."""
    if not isinstance(raw, dict) or len(raw.get('ranking', [])) != len(universe):
        raise PaperError('Clasificación incompleta; se conserva la observación anterior')
    rows = []
    for row in raw['ranking']:
        if row.get('symbol') not in universe or row.get('decision') not in {'candidato', 'esperar', 'descartar'}:
            raise PaperError('Clasificación de símbolos inválida')
        score = float(number(row['score']))
        if not 0 <= score <= 100 or not isinstance(row.get('reasons'), list):
            raise PaperError('Puntuación o motivos inválidos')
        metrics = {k: float(number(v)) for k, v in row.get('metrics', {}).items() if k in METRICS}
        if any(not math.isfinite(v) for v in metrics.values()):
            raise PaperError('Métricas no finitas')
        reasons = [str(r)[:400] for r in row['reasons'][:12]]
        rows.append(dict(symbol=row['symbol'], score=score, score_calculated=bool(metrics),
                         decision=row['decision'], reasons=reasons,
                         metrics=metrics, quote_timestamp=row.get('quote_timestamp'),
                         bar_date=row.get('bar_date'), evaluated_at=row.get('observed_at')))
    if {r['symbol'] for r in rows} != set(universe):
        raise PaperError('Símbolos duplicados en clasificación')
    at = instant(raw.get('finished_at', raw.get('at'))).isoformat()
    market = raw.get('market', {})
    clock = market.get('clock', {})
    return dict(observed_at=at, ranking=rows, market=dict(is_open=clock.get('is_open'),
        observed_at=clock.get('timestamp'), next_open=clock.get('next_open'), next_close=clock.get('next_close'),
        last_complete=market.get('last_complete')), strategy=str(raw.get('strategy', 'trend-momentum-v1'))[:60])


def history_rows(bars):
    rows = [dict(date=instant(b['t']).date().isoformat(), close=float(number(b['c']))) for b in bars[-500:]]
    if any(r['close'] <= 0 or not math.isfinite(r['close']) for r in rows):
        raise PaperError('Histórico de precios inválido')
    if [r['date'] for r in rows] != sorted({r['date'] for r in rows}):
        raise PaperError('Histórico duplicado o desordenado')
    return rows


class SnapshotSource:
    origin = 'historical'

    def __init__(self, directory, settings):
        self.directory = regular_path(directory)
        self.settings = settings

    def fetch(self, cancelled=lambda: False):
        if cancelled():
            raise PaperError('Actualización pausada')
        manifest = json.loads((self.directory/'hashes-sha256.json').read_text(encoding='utf-8'))
        loaded = {}
        for name in ['analisis.json', 'resumen.json', 'solicitudes-get.json']:
            path = regular_path(self.directory/name)
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != manifest.get(name):
                raise PaperError('La captura no coincide con su manifiesto; no publicar datos alterados')
            loaded[name] = json.loads(data)
        summary = loaded['resumen.json']
        if (not summary.get('completed') or summary.get('orders_sent') != 0
                or not all(r.get('method') == 'GET' and r.get('http_status') == 200 for r in loaded['solicitudes-get.json'])):
            raise PaperError('La captura no tiene evidencia de consulta completa')
        analysis = clean_analysis(loaded['analisis.json'], self.settings.universe)
        return dict(analysis=analysis, histories={}, finance=empty_finance(), origin=self.origin,
                    source='Alpaca/'+summary['feed'], note='Captura histórica. No describe el estado actual del mercado.')


class ReadOnlyTransport:
    """Hard transport boundary: no mutations, even if a caller asks for them."""
    def __init__(self, delegate, cancelled):
        self.delegate, self.cancelled = delegate, cancelled
        self.calls = 0

    def request(self, service, method, path, payload=None, **kwargs):
        from urllib.parse import urlsplit
        p = urlsplit(path)
        if method != 'GET' or payload is not None or p.path not in READ_ENDPOINTS.get(service, set()) or p.netloc or p.scheme:
            raise PaperError('El panel solo permite GET de consulta a Alpaca')
        if self.cancelled():
            raise PaperError('Actualización pausada antes de la siguiente consulta')
        self.calls += 1
        return self.delegate.request(service, 'GET', path, **kwargs)


def load_paper_file(path, root):
    # Existing local file stays in place. Credentials never become browser configuration.
    path = regular_path(path)
    if not path.name.endswith('.local.json'):
        raise PaperError('Credenciales paper: use un archivo local excluido de Git')
    raw = json.loads(path.read_text(encoding='utf-8-sig'))
    if set(raw) != {'account_id', 'key_id', 'secret', 'mode', 'base_url'}:
        raise PaperError('Configuración paper local inválida')
    config = Config(**raw, root=root)
    config.require_credentials()
    return config


def verified_finance(provider, clock=utcnow):
    """Two matching canonical GET cohorts; no ledger writes or guessed P&L.

    Whole FILL history must explain current quantities and each order's fills.
    Corporate actions, missing pages or changing evidence yield unavailable data.
    """
    def capture():
        a = provider.account()
        positions = provider.get('/v2/positions')
        orders = provider.get('/v2/orders', status='all', limit=500, nested='false')
        fills = provider.activities()
        if not isinstance(positions, list) or not isinstance(orders, list) or len(orders) >= 500:
            raise PaperError('Cartera incompleta')
        return a, positions, orders, fills

    def key(cohort):
        a,p,o,f = cohort
        return (a['id'], str(number(a['cash'])),
                sorted((x['symbol'], str(number(x['qty']))) for x in p),
                sorted((x['id'], x['status'], str(number(x['filled_qty']))) for x in o),
                sorted((x['id'], x['order_id'], x['symbol'], x['side'], str(number(x['qty'])), str(number(x['price']))) for x in f))

    first, second = capture(), capture()
    if key(first) != key(second):
        raise PaperError('La cartera cambió entre consultas; pendiente de verificación')
    a, positions, orders, fills = second
    if len({p['symbol'] for p in positions}) != len(positions) or len({f['id'] for f in fills}) != len(fills):
        raise PaperError('Identidades de cartera duplicadas')
    quantities, order_qty, order_value = defaultdict(Decimal), defaultdict(Decimal), defaultdict(Decimal)
    own = {o['id']: o for o in orders}
    for f in fills:
        if (f.get('activity_type') != 'FILL' or f['order_id'] not in own
                or f['symbol'] != own[f['order_id']]['symbol'] or f['side'] != own[f['order_id']]['side']
                or f['side'] not in {'buy', 'sell'} or number(f['qty']) <= 0 or number(f['price']) <= 0):
            raise PaperError('FILL incompatible con sus órdenes')
        q, p = number(f['qty']), number(f['price'])
        quantities[f['symbol']] += q if f['side'] == 'buy' else -q
        order_qty[f['order_id']] += q
        order_value[f['order_id']] += q*p
    remote = {p['symbol']: number(p['qty']) for p in positions}
    if any(abs(remote.get(s, Decimal(0))-quantities.get(s, Decimal(0))) > Decimal('0.000000001') for s in set(remote)|set(quantities)):
        raise PaperError('Los FILL no explican las posiciones; no inferir movimientos')
    for o in orders:
        q = order_qty[o['id']]
        if q != number(o['filled_qty']) or (q and abs(order_value[o['id']]-q*number(o['filled_avg_price'])) > Decimal('.01')):
            raise PaperError('Orden y FILL pendientes de concordancia')
    safe_positions = []
    for p in positions:
        if p.get('side') != 'long' or p.get('asset_class') != 'us_equity' or number(p['qty']) <= 0:
            raise PaperError('Posición no admitida')
        safe_positions.append(dict(symbol=p['symbol'], qty=str(number(p['qty'])),
            market_value=str(number(p['market_value'])), average_price=str(number(p['avg_entry_price'])),
            unrealized_pnl=str(number(p['unrealized_pl']))))
    safe_orders = [dict(id=o['id'], symbol=o['symbol'], side=o['side'], status=o['status'],
                        type=o['type'], qty=o.get('qty'), filled_qty=o['filled_qty'], submitted_at=o.get('submitted_at')) for o in orders]
    safe_fills = [dict(id=f['id'], order_id=f['order_id'], symbol=f['symbol'], side=f['side'],
                      qty=str(number(f['qty'])), price=str(number(f['price'])), at=f['transaction_time']) for f in fills]
    return dict(verified=True, observed_at=clock().isoformat(), positions=safe_positions,
                orders=safe_orders, fills=safe_fills,
                results=dict(cash=str(number(a['cash'])), equity=str(number(a['equity'])),
                    unrealized_pnl=str(sum((number(p['unrealized_pnl']) for p in safe_positions), Decimal(0))),
                    realized_pnl=None), reason='Verificado mediante GET concordantes; realizado no disponible sin base de costes y ajustes completos')


class LiveSource:
    origin = 'live'

    def __init__(self, credential_file, settings, root):
        self.credential_file, self.settings, self.root = credential_file, settings, root

    def fetch(self, cancelled=lambda: False):
        config = load_paper_file(self.credential_file, self.root)
        transport = ReadOnlyTransport(Transport(config, self.settings), cancelled)
        class CaptureProvider(Provider):
            histories = {}
            def data(inner, symbols, market):
                bars, quotes = super().data(symbols, market)
                inner.histories = {s: history_rows(b) for s,b in bars.items()}
                return bars, quotes
        provider = CaptureProvider(config, self.settings, transport=transport)
        result = clean_analysis(analyze(provider, self.settings), self.settings.universe)
        if cancelled():
            raise PaperError('Actualización pausada')
        try:
            finance = verified_finance(provider)
        except Exception:
            finance = empty_finance('Cartera pendiente de evidencia completa y concordante; no se publica una observación parcial')
        return dict(analysis=result, histories=provider.histories, finance=finance, origin='live',
                    source='Alpaca/'+self.settings.feed, note='Consulta autenticada GET; ninguna función de órdenes disponible')


class DemoSource:
    origin = 'simulation'

    def __init__(self, settings, clock=utcnow):
        self.settings, self.clock = settings, clock
        self.calls = 0

    def fetch(self, cancelled=lambda: False):
        if cancelled():
            raise PaperError('Actualización pausada')
        self.calls += 1
        at = self.clock()
        dates = []
        d = at.date()-timedelta(days=400)
        while d < at.date():
            if d.weekday() < 5:
                dates.append(d.isoformat())
            d += timedelta(days=1)
        dates = dates[-240:]
        bars, quotes, assets = {}, {}, {}
        for k,s in enumerate(self.settings.universe):
            trend = .16 if k%4 else -.06
            values = [max(10, 150+k*2+trend*i+2*math.sin(i/9+k)) for i in range(len(dates))]
            bars[s] = [dict(t=d+'T05:00:00Z', c=v, v=1000000) for d,v in zip(dates,values)]
            quotes[s] = dict(t=at.isoformat(), bp=values[-1]-.01, ap=values[-1]+.01, bs=100, **{'as':100})
            assets[s] = dict(symbol=s)
        market = dict(clock=dict(timestamp=at.isoformat(), is_open=None), sessions=dates,
                      session=at.date().isoformat(), last_complete=dates[-1])
        rows = rank(self.settings, assets, bars, quotes, market, at=at)
        raw = dict(at=at.isoformat(), ranking=rows, market=market, strategy=self.settings.rules['version'])
        return dict(analysis=clean_analysis(raw, self.settings.universe),
                    histories={s:history_rows(b) for s,b in bars.items()}, finance=empty_finance('La simulación no representa una cartera'),
                    origin='simulation', source='Simulación local', note='DATOS SIMULADOS · sin conexión a Alpaca')
