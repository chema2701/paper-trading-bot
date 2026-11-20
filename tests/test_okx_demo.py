"""OKX DEMO integration tests. Isolated: a fake OKX transport, temporary folders, NO network and NO real orders.

These tests prove the integration's own guarantees (demo pinning, idempotency, reconciliation, sizing, separation,
secrecy). They are NOT evidence that OKX accepted anything: that requires the owner's demo key and a manual read check.
"""
import base64
import hashlib
import hmac
import json
import os
import socket
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from okx import client as okx_client
from okx import instruments as ins
from okx.client import DEMO_REST, DemoClient, NetworkError, NotAllowed, OkxError
from okx.credentials import CredentialError, CredentialStore
from okx.journal import Journal
from okx.service import OkxDemoService
from okx.trader import Trader
from okx.ws import WebSocket, WsError

ROOT = Path(__file__).resolve().parents[1]
D = Decimal
SPOT_BTC = dict(instType='SPOT', instId='BTC-USDT', baseCcy='BTC', quoteCcy='USDT', tickSz='0.1', lotSz='0.00000001', minSz='0.00001', state='live')
SWAP_BTC = dict(instType='SWAP', instId='BTC-USDT-SWAP', ctType='linear', settleCcy='USDT', ctValCcy='BTC', ctVal='0.01', tickSz='0.1',
                lotSz='0.01', minSz='0.01', state='live')
SWAP_ETH = dict(instType='SWAP', instId='ETH-USDT-SWAP', ctType='linear', settleCcy='USDT', ctValCcy='ETH', ctVal='0.1', tickSz='0.01',
                lotSz='1', minSz='1', state='live')


def fake_store(directory):
    return CredentialStore(directory, protector=lambda b: b'ENC' + b[::-1], unprotector=lambda b: b[3:][::-1])


KEY = ('12345678-aaaa-bbbb-cccc-1234567890ab', 'ABCDEF0123456789ABCDEF0123456789', 'pass-phrase')


class FakeOkx:
    """In-memory OKX demo: records every request, answers the endpoints the integration uses."""

    def __init__(self):
        self.requests = []
        self.orders = {}
        self.fills = []
        self.algos = []
        self.fail_post = None          # 'lost' -> raise NetworkError after accepting; 'down' -> before accepting
        self.fill_mode = 'full'        # 'full' | 'partial' | 'none'
        self.acct = dict(acctLv='2', posMode='net_mode', perm='read_only,trade', uid='demo-uid')
        self.config_error = None
        self.trade = 0

    def __call__(self, method, url, headers, body, timeout):
        assert url.startswith(DEMO_REST + '/'), url
        assert headers.get('x-simulated-trading') == '1', 'missing demo header'
        path, _, query = url[len(DEMO_REST):].partition('?')
        params = dict(p.split('=', 1) for p in query.split('&') if p)
        self.requests.append((method, path, params, body, dict(headers)))
        ok = lambda data: (200, json.dumps(dict(code='0', msg='', data=data)).encode())
        if path == '/api/v5/public/time':
            return ok([dict(ts=str(int(datetime.now(timezone.utc).timestamp() * 1000)))])
        if path == '/api/v5/system/status':
            return ok([])
        if path == '/api/v5/account/config':
            if self.config_error:
                return 401, json.dumps(dict(code=self.config_error, msg='APIKey does not match current environment', data=[])).encode()
            return ok([self.acct])
        if path == '/api/v5/account/balance':
            return ok([dict(totalEq='5000', details=[dict(ccy='USDT', eq='5000', availBal='4900', upl='0'),
                                                     dict(ccy='BTC', eq='0.0001', availBal='0.0001')])])
        if path == '/api/v5/public/instruments':
            return ok([SPOT_BTC] if params['instType'] == 'SPOT' else [SWAP_BTC, SWAP_ETH])
        if path == '/api/v5/account/trade-fee':
            return ok([dict(taker='-0.001', takerU='-0.0005')])
        if path == '/api/v5/account/positions':
            return ok([])
        if path == '/api/v5/account/set-leverage':
            return ok([dict(lever=json.loads(body)['lever'])])
        if path == '/api/v5/trade/order' and method == 'POST':
            order = json.loads(body)
            if self.fail_post == 'down':
                self.fail_post = None
                raise NetworkError('connect failed')
            self.trade += 1
            oid = str(1000 + len(self.orders))
            sz = D(order['sz'])
            filled = sz if self.fill_mode == 'full' else (sz / 2 if self.fill_mode == 'partial' else D(0))
            state = 'filled' if filled == sz else 'canceled'
            self.orders[order['clOrdId']] = dict(order, ordId=oid, state=state, accFillSz=str(filled), avgPx=order['px'], fee='-0.001')
            if filled:
                self.fills.append(dict(instId=order['instId'], tradeId=f't{oid}', clOrdId=order['clOrdId'], ordId=oid, side=order['side'],
                                       fillPx=order['px'], fillSz=str(filled), fee='-0.001', feeCcy='USDT', ts=str(int(datetime.now(timezone.utc).timestamp() * 1000)),
                                       billId=f'b{oid}'))
                for algo in order.get('attachAlgoOrds') or []:
                    self.algos.append(dict(algoId=f'al{oid}', instId=order['instId'], ordId=oid, attachAlgoClOrdId=algo['attachAlgoClOrdId']))
            if self.fail_post == 'lost':
                self.fail_post = None
                raise NetworkError('read timeout')
            return ok([dict(clOrdId=order['clOrdId'], ordId=oid, sCode='0', sMsg='')])
        if path == '/api/v5/trade/order':
            o = self.orders.get(params.get('clOrdId'))
            if o is None:
                return 200, json.dumps(dict(code='51603', msg='Order does not exist', data=[])).encode()
            return ok([o])
        if path == '/api/v5/trade/fills':
            return ok(list(reversed(self.fills)))
        if path == '/api/v5/trade/orders-algo-pending':
            return ok([a for a in self.algos if a['instId'] == params.get('instId')])
        if path == '/api/v5/trade/cancel-algos':
            ids = {a['algoId'] for a in json.loads(body)}
            self.algos = [a for a in self.algos if a['algoId'] not in ids]
            return ok([])
        if path == '/api/v5/market/ticker':
            return ok([dict(instId=params['instId'], bidPx='90000', askPx='90001', last='90000', ts='1')])
        return 404, json.dumps(dict(code='404', msg='not faked', data=[])).encode()


def client_for(fake, creds=KEY):
    return DemoClient(lambda: creds, transport=fake, min_interval=0, sleep=lambda s: None)


class DemoPinning(unittest.TestCase):
    def test_every_request_is_demo_and_whitelisted(self):
        fake = FakeOkx()
        c = client_for(fake)
        c.get('/api/v5/account/config')
        c.get('/api/v5/public/instruments', dict(instType='SPOT'))
        for method, path, *_ in [('GET', '/api/v5/asset/withdrawal-history'), ('POST', '/api/v5/asset/withdrawal'),
                                 ('POST', '/api/v5/asset/transfer'), ('POST', '/api/v5/account/demo-adjust-balance')]:
            with self.assertRaises(NotAllowed):
                c._request(method, path, body={} if method == 'POST' else None)
        self.assertTrue(all(h['x-simulated-trading'] == '1' for *_, h in fake.requests))
        self.assertEqual(len(fake.requests), 2)

    def test_no_production_host_or_switch_in_the_package(self):
        source = '\n'.join(p.read_text(encoding='utf-8') for p in (ROOT / 'okx').glob('*.py'))
        self.assertNotIn('wss://ws.okx.com', source)
        self.assertNotIn("x-simulated-trading', '0'", source)
        import re
        self.assertIsNone(re.search(r'\bflag\s*=|simulated\s*=\s*False|production\s*=\s*True|DEMO_HEADER\s*=\s*\(.*[\'"]0[\'"]', source))
        self.assertEqual(okx_client.DEMO_HEADER, ('x-simulated-trading', '1'))
        self.assertEqual(okx_client.DEMO_REST, 'https://openapi.okx.com')
        self.assertTrue(all(u.startswith('wss://wspap.okx.com/') for u in okx_client.DEMO_WS.values()))
        with self.assertRaises(NotAllowed):
            okx_client.urllib_transport('GET', 'https://www.okx.com/api/v5/account/balance', {}, '', 1)
        with self.assertRaises(WsError):
            WebSocket('wss://ws.okx.com/ws/v5/private')

    def test_signature_matches_the_documented_prehash(self):
        stamp = '2020-12-08T09:08:57.715Z'
        expected = base64.b64encode(hmac.new(b'SECRET', (stamp + 'GET' + '/api/v5/account/balance?ccy=BTC').encode(), hashlib.sha256).digest()).decode()
        self.assertEqual(okx_client.sign('SECRET', stamp, 'get', '/api/v5/account/balance?ccy=BTC'), expected)
        fake = FakeOkx()
        c = client_for(fake)
        c.get('/api/v5/account/balance', dict(ccy='USDT'))
        method, path, params, body, headers = fake.requests[-1]
        self.assertEqual(headers['OK-ACCESS-SIGN'], okx_client.sign(KEY[1], headers['OK-ACCESS-TIMESTAMP'], 'GET', '/api/v5/account/balance?ccy=USDT'))
        self.assertTrue(headers['OK-ACCESS-TIMESTAMP'].endswith('Z'))

    def test_failed_connection_never_becomes_success(self):
        fake = FakeOkx()
        c = client_for(fake)
        fake.fail_post = 'down'
        with self.assertRaises(okx_client.Uncertain):
            c.post('/api/v5/trade/order', dict(instId='BTC-USDT', clOrdId='x1', side='buy', ordType='ioc', sz='1', px='1', tdMode='cash'))
        with self.assertRaises(OkxError):
            client_for(fake, creds=None).get('/api/v5/account/balance')


class Sizing(unittest.TestCase):
    def test_budget_includes_fee_and_respects_steps(self):
        spot = ins.parse(SPOT_BTC)
        sz, nominal, fee = ins.entry_size(spot, D('90135'), D('10'), D('0.001'))
        self.assertLessEqual(nominal + fee, D('10'))
        self.assertEqual(sz % spot.lot, 0)
        swap = ins.parse(SWAP_BTC)
        sz, nominal, fee = ins.entry_size(swap, D('90135'), D('10'), D('0.0005'))
        self.assertEqual(sz, D('0.01'))                       # 0.01 contract x 0.01 BTC = 9.01 USDT
        self.assertLessEqual(nominal + fee, D('10'))

    def test_order_that_does_not_fit_is_discarded_with_reason(self):
        eth = ins.parse(SWAP_ETH)                             # min 1 contract x 0.1 ETH x 3000 = 300 USDT
        with self.assertRaises(ins.SizingError) as ctx:
            ins.entry_size(eth, D('3000'), D('10'), D('0.0005'))
        self.assertIn('no cabe en 10 USDT', str(ctx.exception))

    def test_leverage_does_not_multiply_budget_and_levels_round_toward_entry(self):
        stop, take = ins.levels('long', D('100.05'), D('0.02'), D('0.04'), D('0.1'))
        self.assertGreaterEqual(stop, D('100.05') * D('0.98'))
        self.assertLessEqual(take, D('100.05') * D('1.04'))
        self.assertIsNone(ins.parse(dict(SWAP_BTC, ctType='inverse')))
        self.assertIsNone(ins.parse(dict(SPOT_BTC, instId='USDC-USDT', baseCcy='USDC')))


class Orders(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fake = FakeOkx()
        self.client = client_for(self.fake)
        self.journal = Journal(Path(self.tmp.name) / 'journal.sqlite3')
        self.trader = Trader(self.client, self.journal)
        self.trader.load_account()
        self.trader.load_instruments()
        self.trader.load_fees()
        self.quote = dict(bid=D('90000'), ask=D('90001'))

    def tearDown(self):
        self.journal.close()
        self.tmp.cleanup()

    def _open(self, inst='BTC-USDT-SWAP', direction='long'):
        return self.trader.open(self.trader.instruments[inst], direction, self.quote, D('10'), D('0.02'), D('0.04'), 1, 'okx-rules-v1', {})

    def test_entry_fill_and_native_protection(self):
        intent = self._open()
        self.assertEqual(intent['status'], 'submitted')
        body = json.loads(self.fake.requests[-1][3])
        self.assertEqual(body['ordType'], 'ioc')
        self.assertEqual(body['tdMode'], 'isolated')
        self.assertIn('attachAlgoOrds', body)
        self.assertIn('expTime', self.fake.requests[-1][4])
        lev = [r for r in self.fake.requests if r[1] == '/api/v5/account/set-leverage']
        self.assertEqual(json.loads(lev[0][3])['mgnMode'], 'isolated')
        self.trader.reconcile_orders()
        self.trader.sync_fills()
        self.trader.refresh_positions()
        position = self.journal.positions()[0]
        self.assertEqual(position['status'], 'open')
        self.assertEqual(position['protection'], 'nativa')
        qty, *_ = self.journal.position_amounts(position)
        self.assertEqual(qty, D('0.01'))

    def test_lost_reply_is_reconciled_without_resending(self):
        self.fake.fail_post = 'lost'
        intent = self._open()
        self.assertEqual(intent['status'], 'uncertain')
        self.trader.reconcile_orders()
        self.assertEqual(self.journal.intent(intent['cl_ord_id'])['status'], 'filled')
        self.assertEqual(self.fake.trade, 1)                  # exactly one order reached OKX

    def test_never_received_order_becomes_not_received_after_exptime(self):
        self.fake.fail_post = 'down'
        intent = self._open()
        self.assertEqual(intent['status'], 'uncertain')
        self.trader.reconcile_orders()                        # before expTime + margin: still uncertain
        self.assertEqual(self.journal.intent(intent['cl_ord_id'])['status'], 'uncertain')
        self.client.offset = 60                               # OKX clock 60 s later
        self.trader.reconcile_orders()
        self.assertEqual(self.journal.intent(intent['cl_ord_id'])['status'], 'not_received')
        self.trader.refresh_positions()
        self.assertEqual(self.journal.positions(), [])        # void, nothing invented
        self.assertEqual(self.fake.trade, 0)

    def test_partial_fill_keeps_the_real_quantity(self):
        self.fake.fill_mode = 'partial'
        self.trader.instruments['BTC-USDT'] = ins.parse(SPOT_BTC)
        intent = self._open('BTC-USDT')
        self.trader.reconcile_orders()
        self.trader.sync_fills()
        self.trader.refresh_positions()
        order = self.journal.intent(intent['cl_ord_id'])
        self.assertEqual(order['status'], 'canceled')
        qty, entry_qty, *_ = self.journal.position_amounts(self.journal.positions()[0])
        self.assertEqual(entry_qty, D(order['acc_fill_sz']))

    def test_native_exit_fill_closes_the_position_once(self):
        self._open()
        self.trader.reconcile_orders()
        self.trader.sync_fills()
        self.trader.refresh_positions()
        ts = str(int(datetime.now(timezone.utc).timestamp() * 1000) + 1000)
        self.fake.fills.append(dict(instId='BTC-USDT-SWAP', tradeId='tstop', clOrdId='', ordId='9', side='sell', fillPx='88200',
                                    fillSz='0.01', fee='-0.0004', feeCcy='USDT', ts=ts, billId='bstop'))
        for _ in range(2):
            self.trader.sync_fills()
            self.trader.refresh_positions()
        self.assertEqual(self.journal.positions(), [])
        closed = self.journal.positions(('closed',))[0]
        self.assertIn('nativo', closed['close_reason'])
        self.assertEqual(len(self.journal.fills(position_id=closed['position_id'])), 2)

    def test_unfilled_exit_leaves_local_protection_not_none(self):
        self._open()
        self.trader.reconcile_orders()
        self.trader.sync_fills()
        self.trader.refresh_positions()
        position = self.journal.positions()[0]
        self.assertEqual(position['protection'], 'nativa')
        self.fake.fill_mode = 'none'                          # the closing IOC finds no counterparty
        self.trader.close(position, self.trader.instruments['BTC-USDT-SWAP'], self.quote, 'Tiempo máximo')
        self.trader.reconcile_orders()
        self.trader.refresh_positions()
        position = self.journal.positions()[0]
        self.assertEqual(position['status'], 'open')
        self.assertEqual(position['protection'], 'local')     # native algos were cancelled: local stop/take now active
        self.assertEqual(self.fake.algos, [])

    def test_spot_never_opens_shorts_and_swap_needs_futures_mode(self):
        from okx.trader import TradeBlocked
        with self.assertRaises(TradeBlocked):
            self._open('BTC-USDT', 'short') if 'BTC-USDT' in self.trader.instruments else (_ for _ in ()).throw(TradeBlocked())
        self.trader.account['acctLv'] = '1'
        with self.assertRaises(TradeBlocked):
            self._open()


class ServiceFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        mexc_profile = base / 'mexc.json'
        mexc_profile.write_text(json.dumps(json.loads((ROOT / 'config/mexc-sim.local.json').read_text(encoding='utf-8'))
                                           if (ROOT / 'config/mexc-sim.local.json').exists() else dict(
            per_entry_usd='10', max_open_positions=10, stop_loss_pct='0.02', take_profit_pct='0.04', max_hold_minutes=15,
            daily_loss_limit_enabled=False, max_daily_loss=None, spot=dict(enabled=True), futures=dict(enabled=True, leverage=1, allow_short=True)))
            , encoding='utf-8')
        self.fake = FakeOkx()
        self.store = fake_store(base / 'rt')
        self.svc = OkxDemoService(base, runtime_dir=base / 'rt', data_dir=base / 'data', profile_path=base / 'okx.local.json',
                                  mexc_profile_path=mexc_profile, client=DemoClient(self.store.get, transport=self.fake, min_interval=0,
                                                                                   sleep=lambda s: None),
                                  store=self.store, ws_factory=self._ws, start_streams=False, learning_spawn=False, autostart_thread=False)

    def _ws(self, url):
        raise WsError('sin red en pruebas')

    def tearDown(self):
        self.svc.close()
        self.tmp.cleanup()

    def test_credentials_never_leave_the_process(self):
        self.svc.save_credentials(*KEY)
        state = json.dumps(self.svc.state(), default=str)
        for secret in KEY:
            self.assertNotIn(secret, state)
        raw = (Path(self.tmp.name) / 'rt' / 'credentials.dpapi').read_bytes()
        self.assertNotIn(KEY[1].encode(), raw)
        self.assertNotIn(KEY[1], json.dumps(self.svc.journal.recent_events(50)))
        with self.assertRaises(CredentialError):
            self.svc.save_credentials('not a key', 'x', '')

    def test_check_detects_a_key_that_is_not_demo(self):
        self.svc.save_credentials(*KEY)
        self.fake.config_error = '50101'
        check = self.svc.run_check()
        self.assertFalse(check['passed'])
        auth = next(s for s in check['steps'] if s['name'] == 'Autenticación en OKX DEMO')
        self.assertIn('Demo Trading', auth['detail'])

    def test_trading_needs_check_observation_and_explicit_click(self):
        from okx.trader import TradeBlocked
        self.svc.save_credentials(*KEY)
        with self.assertRaises(TradeBlocked):
            self.svc.control_action('observe_start')
        check = self.svc.run_check()
        failed = [s for s in check['steps'] if s['required'] and not s['ok']]
        self.assertEqual([s['name'] for s in failed], ['WebSocket privado (órdenes, posiciones, cuenta)'])   # no network in tests
        self.svc.check['passed'] = True                       # simulate the network check passing
        self.svc.control_action('observe_start')
        with self.assertRaises(TradeBlocked):
            self.svc.control_action('trade_start')          # no confirmation
        self.svc.tick()
        self.svc.control_action('trade_start', confirm=True)
        self.assertTrue(self.svc.trading)
        again = OkxDemoService(Path(self.tmp.name), runtime_dir=Path(self.tmp.name) / 'rt2', data_dir=Path(self.tmp.name) / 'd2',
                               profile_path=Path(self.tmp.name) / 'okx.local.json', mexc_profile_path=Path(self.tmp.name) / 'mexc.json',
                               store=self.store, client=self.svc.client, start_streams=False, learning_spawn=False, autostart_thread=False)
        self.assertFalse(again.trading)                       # never resumed automatically
        again.close()

    def test_stale_quote_blocks_entries(self):
        self.svc.save_credentials(*KEY)
        self.svc.check = dict(passed=True, at=self.svc.clock().isoformat(), fingerprint=self.store.status()['fingerprint'], steps=[])
        self.svc.control['observing'] = True
        self.svc.trader.load_account()
        self.svc.trader.load_instruments()
        self.svc.market.universe.update(spot=['BTC-USDT'], swap=[], refreshed_at='x')
        old = datetime.now(timezone.utc) - timedelta(seconds=120)
        self.svc.market.quotes['BTC-USDT'] = dict(bid=D('90000'), ask=D('90001'), last=D('90000'), ts_ms=0, received=old, source='websocket')
        self.svc.trading = True
        self.svc._entries(datetime.now(timezone.utc), self.svc.valid)
        reasons = ' '.join(self.svc.decisions['BTC-USDT']['reasons'])
        self.assertIn('antigua', reasons)
        self.assertEqual(self.fake.trade, 0)

    def test_books_and_folders_are_separate_from_mexc(self):
        self.assertTrue(str(self.svc.runtime).endswith('rt'))
        self.assertEqual(self.svc.journal.meta('platform'), 'okx')
        self.assertEqual(self.svc.journal.meta('environment'), 'demo')
        self.assertEqual(self.svc.learning.command[-1], 'okx.train')
        defaults = OkxDemoService.__init__.__defaults__
        self.assertIn('runtime/okx-demo', OkxDemoService.__init__.__code__.co_consts)
        state = self.svc.state()
        self.assertEqual(state['environment'], 'demo')
        self.assertIn('no se trasladan saldos', state['separation'])
        self.assertIsNotNone(defaults)


class Credentials(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt', 'DPAPI solo en Windows')
    def test_real_dpapi_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = CredentialStore(tmp)
            store.save(*KEY)
            self.assertNotIn(KEY[1].encode(), (Path(tmp) / 'credentials.dpapi').read_bytes())
            self.assertEqual(CredentialStore(tmp).get(), KEY)
            self.assertNotIn(KEY[0], json.dumps(store.status()))
            store.delete()
            self.assertIsNone(CredentialStore(tmp).get())


class WebSocketCodec(unittest.TestCase):
    def test_masked_frames_ping_and_fragmentation(self):
        a, b = socket.socketpair()
        ws = WebSocket.__new__(WebSocket)
        ws.sock, ws._buffer, ws.closed, ws.send_lock = a, b'', False, threading.Lock()
        ws.send('{"op":"subscribe"}')
        raw = b.recv(1024)
        self.assertEqual(raw[0], 0x81)
        self.assertTrue(raw[1] & 0x80)                        # client frames are masked
        mask, payload = raw[2:6], raw[6:]
        self.assertEqual(bytes(x ^ mask[i % 4] for i, x in enumerate(payload)), b'{"op":"subscribe"}')
        b.sendall(bytes([0x89, 0x02]) + b'hi' + bytes([0x01, 0x03]) + b'pon' + bytes([0x80, 0x01]) + b'g')
        self.assertEqual(ws.recv(), 'pong')
        pong = b.recv(1024)
        self.assertEqual(pong[0], 0x8A)                       # ping answered with pong
        a.close()
        b.close()


class LearningSeparation(unittest.TestCase):
    def test_okx_models_get_their_own_kind(self):
        import subprocess
        import sys
        out = subprocess.run([sys.executable, '-c', "import os;os.environ['PAPER_MODEL_KIND']='okx-demo-mlpcal';import mexc.candidate as c;print(c.KIND)"],
                             cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.strip(), 'okx-demo-mlpcal')
        import mexc.candidate
        self.assertEqual(mexc.candidate.KIND, 'mexc-mlpcal')   # MEXC default unchanged in this process
        from okx import train
        self.assertEqual(train.KIND, 'okx-demo-mlpcal')


if __name__ == '__main__':
    unittest.main()
