"""Automatic SIMULATED MEXC trading: start on connect, decisions, exits, gaps, restarts, endpoint safety.

A clock-driven synthetic market serves public-endpoint shaped responses (bars, books,
tickers, funding) for a controlled price path. Rules come from saved REAL responses.
"""
import io
import json
import re
import tempfile
import unittest
import urllib.parse
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import test_integrated_http
from mexc import public
from mexc.public import PublicClient
from mexc.service import MexcService
from test_mexc import FIX, Clock

D = Decimal
AUTO = dict(mode='simulated_local', version=2, virtual_capital='1000', futures_allocation='400', per_entry_usd='10',
            max_open_positions=3, stop_loss_pct='0.02', take_profit_pct='0.04', max_hold_minutes=60, max_daily_loss='50',
            auto_start_on_connect=True, spot=dict(enabled=True, symbols=['ETHUSDT']),
            futures=dict(enabled=True, symbols=['BTC_USDT'], leverage=3, allow_short=True))
BASE = {'ETHUSDT': D('3000'), 'BTC_USDT': D('60000')}


class Market:
    """Price at minute index i is path(symbol, i). Bar i: open=p(i), close=p(i+1)."""

    def __init__(self, clock):
        self.clock, self.down, self.calls = clock, False, []
        self.trend = D('0.0002')
        self.shocks = {}                     # symbol -> (from_minute, to_minute, factor)

    def p(self, symbol, i):
        start = int(self.clock.start.timestamp() // 60)
        price = BASE[symbol] * (1 + self.trend * (i - start + 200))
        shock = self.shocks.get(symbol)
        if shock and shock[0] <= i < shock[1]:
            price *= shock[2]
        return price

    def now_i(self):
        return int(self.clock().timestamp() // 60)

    def bar(self, symbol, i):
        o, c = self.p(symbol, i), self.p(symbol, i + 1)
        return o, max(o, c) * D('1.00005'), min(o, c) * D('0.99995'), c

    def __call__(self, url, timeout):
        self.calls.append(url)
        if self.down:
            raise OSError('Red caída (simulada)')
        parts = urllib.parse.urlsplit(url)
        q = dict(urllib.parse.parse_qsl(parts.query))
        path, now_i = parts.path, self.now_i()
        if path == '/api/v3/exchangeInfo':
            return 200, (FIX / 'spot_exchange_info.json').read_bytes()
        if path == '/api/v1/contract/detail':
            return 200, (FIX / 'fut_detail_btc.json').read_bytes()
        if path == '/api/v3/ticker/bookTicker':
            p = self.p(q['symbol'], now_i)
            return 200, json.dumps(dict(symbol=q['symbol'], bidPrice=f'{p * D("0.99998"):.2f}', askPrice=f'{p * D("1.00002"):.2f}',
                                        bidQty='50', askQty='50')).encode()
        if path == '/api/v3/klines':
            start = int(q['startTime']) // 60000 if 'startTime' in q else now_i - 500
            rows = []
            for i in range(start, min(start + 500, now_i)):
                o, h, lo, c = self.bar(q['symbol'], i)
                rows.append([i * 60000, f'{o:.2f}', f'{h:.2f}', f'{lo:.2f}', f'{c:.2f}', '1.0', i * 60000 + 60000, '100'])
            return 200, json.dumps(rows).encode()
        if path.startswith('/api/v1/contract/ticker'):
            p = (self.p('BTC_USDT', now_i) * 10).quantize(D(1)) / 10
            return 200, json.dumps(dict(success=True, code=0, data=dict(symbol='BTC_USDT', lastPrice=float(p), bid1=float(p - D('0.1')),
                                   ask1=float(p), fairPrice=float(p), indexPrice=float(p)))).encode()
        if path == '/api/v1/contract/funding_rate/history':
            return 200, json.dumps(dict(success=True, code=0, data=dict(resultList=[]))).encode()
        if path.startswith('/api/v1/contract/funding_rate/'):
            settle = (int(self.clock().timestamp()) // 28800 + 1) * 28800 * 1000
            return 200, json.dumps(dict(success=True, code=0, data=dict(fundingRate=0.0001, nextSettleTime=settle))).encode()
        if path.startswith('/api/v1/contract/kline/'):
            start = int(q['start']) // 60 if 'start' in q else now_i - 2000
            idx = list(range(start, now_i))
            bars = [self.bar('BTC_USDT', i) for i in idx]
            data = dict(time=[i * 60 for i in idx], open=[float(b[0]) for b in bars], high=[float(b[1]) for b in bars],
                        low=[float(b[2]) for b in bars], close=[float(b[3]) for b in bars], vol=[1.0] * len(idx))
            return 200, json.dumps(dict(success=True, code=0, data=data)).encode()
        return 404, b'{}'


class AutoBase(unittest.TestCase):
    config = AUTO

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.clock = Clock()
        self.clock.now = datetime(2026, 11, 19, 15, 0, 1, tzinfo=timezone.utc)
        self.clock.start = self.clock.now
        self.market = Market(self.clock)
        self.write(self.config)
        self.services = []

    def write(self, config):
        (self.root / 'config').mkdir(exist_ok=True)
        (self.root / 'config' / 'mexc-sim.local.json').write_text(json.dumps(config), encoding='utf-8')

    def service(self):
        s = MexcService(self.root, PublicClient(self.market, min_interval=0, sleep=lambda x: None), clock=self.clock, autostart_thread=False)
        self.services.append(s)
        self.addCleanup(s.close)
        return s

    def tick(self, service, seconds=10):
        self.clock.advance(seconds)
        service.tick()

    def orders(self, service, market):
        return service.engines[market].book.intents(limit=500)


class AutomaticTests(AutoBase):
    def test_auto_start_on_connect_enters_both_markets_once(self):
        s = self.service()
        self.assertTrue(s.observing, 'Connecting starts observation when auto start is enabled')
        self.tick(s)
        for market in ('spot', 'futures'):
            engine = s.engines[market]
            self.assertTrue(engine.session and engine.entries, market)
            kinds = [r[0] for r in engine.book.db.execute('SELECT kind FROM events')]
            self.assertIn('auto_start', kinds)
            orders = self.orders(s, market)
            self.assertEqual(len(orders), 1, orders)
            self.assertEqual((orders[0]['origin'], orders[0]['status']), ('auto', 'filled'))
        spot = self.orders(s, 'spot')[0]['payload']
        self.assertLessEqual(D(spot['notional']) * (1 + D('0.0005')), D('10'))
        self.assertTrue(spot['stop_price'] and spot['take_price'])
        fut = self.orders(s, 'futures')[0]['payload']
        rules = s.engines['futures'].rules['BTC_USDT']
        margin = D(fut['notional']) / 3 + D(fut['notional']) * rules.taker_fee
        self.assertLessEqual(margin, D('10'))
        self.assertEqual(fut['leverage'], 3)
        for _ in range(3):
            self.tick(s)
        self.assertEqual([len(self.orders(s, m)) for m in ('spot', 'futures')], [1, 1], 'No duplicates')
        self.assertEqual(s.state()['markets']['spot']['decisions']['ETHUSDT']['decision'], 'mantener')

    def test_flat_market_never_forces_entries(self):
        self.market.trend = D(0)
        s = self.service()
        for _ in range(5):
            self.tick(s)
        self.assertEqual([len(self.orders(s, m)) for m in ('spot', 'futures')], [0, 0])
        reasons = s.state()['markets']['spot']['decisions']['ETHUSDT']['reasons']
        self.assertTrue(any('Sin tendencia' in r for r in reasons), reasons)

    def test_stop_exit_then_cooldown_and_no_forced_reentry(self):
        s = self.service()
        self.tick(s)
        now_i = self.market.now_i()
        for symbol in BASE:
            self.market.shocks[symbol] = (now_i + 1, now_i + 10_000, D('0.97'))
        self.tick(s, 70)
        self.assertFalse(s.engines['spot'].open_positions())
        self.assertFalse(s.engines['futures'].open_positions())
        origins = {o['origin'] for m in ('spot', 'futures') for o in self.orders(s, m)}
        self.assertEqual(origins, {'auto', 'protection'})
        self.assertLess(D(s.engines['spot'].status()['realized']), 0)
        for _ in range(6):
            self.tick(s, 60)
        self.assertEqual([len(self.orders(s, m)) for m in ('spot', 'futures')], [2, 2], 'Cooldown, no re-entry')

    def test_time_exit(self):
        self.write(dict(AUTO, max_hold_minutes=3))
        s = self.service()
        self.tick(s)
        for _ in range(4):
            self.tick(s, 60)
        exits = [o for m in ('spot', 'futures') for o in self.orders(s, m) if o['origin'] == 'auto_exit']
        self.assertEqual(len(exits), 2, exits)
        self.assertTrue(all('-time-' in o['request_id'] and o['status'] == 'filled' for o in exits))

    def test_disconnection_gap_replays_stop_and_recovers_without_duplicates(self):
        s = self.service()
        self.tick(s)
        spot_stop = D(self.orders(s, 'spot')[0]['payload']['stop_price'])
        now_i = self.market.now_i()
        for symbol in BASE:
            self.market.shocks[symbol] = (now_i + 2, now_i + 5, D('0.96'))   # dip inside the gap, then recovery
        self.market.down = True
        for _ in range(8):
            self.tick(s, 60)
        self.assertTrue(s.poll_errors)
        self.assertTrue(s.engines['spot'].open_positions(), 'Nothing is decided while disconnected')
        self.market.down = False
        self.tick(s, 60)
        for market in ('spot', 'futures'):
            engine = s.engines[market]
            self.assertFalse(engine.open_positions(), market)
            gap = [o for o in self.orders(s, market) if o['request_id'].startswith('gap-')]
            self.assertEqual(len(gap), 1, market)
            kinds = [r[0] for r in engine.book.db.execute('SELECT kind FROM events')]
            self.assertIn('gap_replayed', kinds)
            self.assertTrue(engine.entries, 'Automatic session resumes after a verified recovery')
        fill = s.engines['spot'].book.db.execute("SELECT price FROM fills WHERE direction='sell'").fetchone()
        self.assertLessEqual(D(fill[0]), spot_stop)
        self.tick(s, 10)
        self.assertEqual([len(self.orders(s, m)) for m in ('spot', 'futures')], [2, 2])

    def test_restart_recovers_positions_and_owner_pause_persists(self):
        s = self.service()
        self.tick(s)
        s.close()
        again = self.service()
        self.tick(again)
        self.assertEqual([len(self.orders(again, m)) for m in ('spot', 'futures')], [1, 1], 'Recovered without duplicates')
        self.assertTrue(again.engines['spot'].open_positions())
        self.assertTrue(again.engines['spot'].entries, 'Auto start resumes after restart')
        again.control('spot', 'pause')
        again.control('futures', 'stop')
        again.close()
        third = self.service()
        self.tick(third)
        self.assertFalse(third.engines['spot'].entries, 'Owner pause survives restart')
        self.assertFalse(third.engines['futures'].session, 'Owner stop survives restart')
        third.control('spot', 'start')
        self.assertTrue(third.engines['spot'].entries)

    def test_uncertain_automatic_order_blocks_then_resolves_once(self):
        self.write(dict(AUTO, auto_start_on_connect=False))
        s = self.service()
        s.control(None, 'observe')
        self.tick(s)
        self.assertEqual([len(self.orders(s, m)) for m in ('spot', 'futures')], [0, 0])
        s.engines['spot'].venue.fault = 'lost_after_accept'
        s.control('spot', 'start')
        self.tick(s)
        self.assertEqual(self.orders(s, 'spot')[0]['status'], 'uncertain')
        self.assertTrue(any('incierto' in b for b in s.engines['spot'].blockers()), 'Uncertain order blocks new automatic orders')
        self.tick(s)
        self.assertEqual(self.orders(s, 'spot')[0]['status'], 'filled', 'Resolved by query on the next cycle')
        self.assertEqual(s.engines['spot'].venue.db.execute('SELECT COUNT(*) FROM v_orders').fetchone()[0], 1)
        kinds = [r[0] for r in s.engines['spot'].book.db.execute("SELECT kind FROM events")]
        statuses = [json.loads(d)['status'] for (d,) in s.engines['spot'].book.db.execute("SELECT detail FROM events WHERE kind='order_status'")]
        self.assertIn('uncertain', statuses)
        self.assertIn('session_started', kinds)
        self.tick(s)
        self.assertEqual(len(self.orders(s, 'spot')), 1)

    def test_global_limits_shared_between_markets(self):
        self.write(dict(AUTO, max_open_positions=1))
        s = self.service()
        self.tick(s)
        total = sum(len(e.open_positions()) for e in s.engines.values())
        self.assertEqual(total, 1, 'Global position limit spans spot and futures')
        blocked = [d for m in ('spot', 'futures') for d in s.state()['markets'][m]['decisions'].values() if d.get('decision') == 'bloqueada']
        self.assertTrue(blocked and 'Límite global' in ' '.join(blocked[0]['reasons']))


class FakeReply(io.BytesIO):
    def __init__(self, status, body):
        super().__init__(body)
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class EndpointSafetyTests(AutoBase):
    def test_every_network_request_is_a_whitelisted_public_get(self):
        seen = []

        def urlopen(request, timeout):
            seen.append((request.get_method(), request.full_url, dict(request.header_items()), request.data))
            status, body = self.market(request.full_url, timeout)
            return FakeReply(status, body)

        with patch.object(public.urllib.request, 'urlopen', urlopen):
            s = MexcService(self.root, PublicClient(min_interval=0, sleep=lambda x: None), clock=self.clock, autostart_thread=False)
            self.addCleanup(s.close)
            self.tick(s)
            now_i = self.market.now_i()
            for symbol in BASE:
                self.market.shocks[symbol] = (now_i + 1, now_i + 10_000, D('0.97'))
            for _ in range(3):
                self.tick(s, 60)
        self.assertTrue(any(o['origin'] == 'protection' for o in s.engines['spot'].book.intents(limit=50)), 'Orders were simulated')
        self.assertTrue(seen)
        allowed = re.compile(r'^/api/v3/(time|exchangeInfo|klines|ticker/bookTicker)$|^/api/v1/contract/(detail|ticker|kline/[A-Z_]+|'
                             r'funding_rate/[A-Z_]+|funding_rate/history)$')
        for method, url, headers, data in seen:
            parts = urllib.parse.urlsplit(url)
            self.assertEqual((method, parts.scheme, parts.netloc, data), ('GET', 'https', 'api.mexc.com', None), url)
            self.assertRegex(parts.path, allowed)
            self.assertFalse({'X-mexc-apikey', 'Apikey', 'Signature'} & set(headers), headers)
            self.assertNotRegex(url.lower(), r'private|order|withdraw|transfer|capital|signature')

    def test_source_has_no_private_trading_or_transfer_calls(self):
        root = Path(__file__).resolve().parents[1] / 'mexc'
        forbidden = re.compile(r'/private/|/api/v3/order|/capital/|/api/v3/sub-account|(withdraw|transfer)\w*\s*\(|X-MEXC-APIKEY|'
                               r'import hmac|urlopen\([^)]*data=|method\s*=\s*.(POST|DELETE|PUT)', re.IGNORECASE)
        for path in root.glob('*.py'):
            if path.name == 'capabilities.py':      # documentation strings only
                continue
            code = '\n'.join(line for line in path.read_text(encoding='utf-8').splitlines() if not line.strip().startswith('#'))
            self.assertIsNone(forbidden.search(code), f'{path.name}: {forbidden.search(code)}')
        with self.assertRaises(public.MarketDataError):
            PublicClient(lambda u, t: (200, b'{}')).get('/api/v1/private/order/create')


class DashboardRoutesTests(unittest.TestCase):
    """Alpaca read-only lock and MEXC configuration through the real HTTP server."""
    _base = test_integrated_http.HTTPTests
    setUp_alpaca, cleanup, request, login, control = _base.setUp, _base.cleanup, _base.request, _base.login, _base.control

    def setUp(self):
        self.setUp_alpaca()
        self.root = Path(self.temp.name)
        self.clock = Clock()
        self.clock.start = self.clock.now
        self.market = Market(self.clock)
        self.mexc = MexcService(self.root, PublicClient(self.market, min_interval=0, sleep=lambda x: None), clock=self.clock,
                                autostart_thread=False)
        self.server.mexc = self.mexc
        self.addCleanup(self.mexc.close)

    def test_alpaca_is_read_only_when_mexc_operates(self):
        self.service.operations_locked = 'Alpaca en modo consulta'
        self.login()
        self.assertEqual(self.control('observe')[0], 200)
        for action in ('start', 'manage'):
            status, body, _ = self.control(action, action + '-locked-1234567890')
            self.assertEqual(status, 409)
            self.assertIn('modo consulta', body['error'])
        self.assertFalse(self.engine.entries)
        self.assertEqual(len(self.provider.posts), 0)
        self.assertEqual(self.control('stop')[0], 200)
        self.assertTrue(self.request('/api/state')[1]['operations']['locked'])

    def test_configuration_from_dashboard_validated_and_locked_while_running(self):
        self.login()
        status, body, _ = self.request('/api/mexc/config', 'POST', dict(config=dict(AUTO, per_entry_usd=None)))
        self.assertEqual(status, 409)
        self.assertIn('per_entry_usd', body['error'])
        status, body, _ = self.request('/api/mexc/config', 'POST', dict(config=AUTO))
        self.assertEqual(status, 200, body)
        self.assertTrue(body['state']['auto_start'])
        saved = json.loads((self.root / 'config' / 'mexc-sim.local.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['per_entry_usd'], '10')
        self.clock.advance(10)
        self.mexc.tick()
        self.assertTrue(self.mexc.engines['spot'].entries)
        status, body, _ = self.request('/api/mexc/config', 'POST', dict(config=dict(AUTO, max_open_positions=5)))
        self.assertEqual(status, 409)
        self.assertIn('Detén la simulación', body['error'])
        for market in ('spot', 'futures'):
            self.assertEqual(self.request('/api/mexc/control', 'POST', dict(market=market, action='stop'))[0], 200)
        status, body, _ = self.request('/api/mexc/config', 'POST', dict(config=dict(AUTO, futures_allocation='500')))
        self.assertEqual(status, 409)
        self.assertIn('no se reinicializa', body['error'])
        status, body, _ = self.request('/api/mexc/config', 'POST', dict(config=dict(AUTO, max_open_positions=5)))
        self.assertEqual(status, 200, body)
        self.assertTrue(list((self.root / 'runtime' / 'mexc' / 'config-history').glob('*.json')))


del DashboardRoutesTests._base

if __name__ == '__main__':
    unittest.main()
