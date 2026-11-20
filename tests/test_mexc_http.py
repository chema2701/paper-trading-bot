"""MEXC routes on the real local HTTP server: auth/CSRF/origin, simulated flows, isolation from Alpaca."""
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

import test_integrated_http
from test_mexc import CONFIG, FakeTransport, load
from mexc.public import PublicClient
from mexc.service import MexcService

_base = test_integrated_http.HTTPTests


class MexcHTTPTests(unittest.TestCase):
    setUp_alpaca, cleanup, request, login, control = _base.setUp, _base.cleanup, _base.request, _base.login, _base.control

    def setUp(self):
        self.setUp_alpaca()
        root = Path(self.temp.name)
        (root / 'mexc.local.json').write_text(json.dumps(CONFIG), encoding='utf-8')
        last_close = load('spot_klines_btc_1m.json')[-1][6] / 1000 + 1
        self.mexc_now = datetime.fromtimestamp(last_close, timezone.utc)
        self.transport = FakeTransport(None)
        self.mexc = MexcService(root, PublicClient(self.transport, min_interval=0, sleep=lambda s: None), clock=lambda: self.mexc_now,
                                config_path=root / 'mexc.local.json', autostart_thread=False)
        self.server.mexc = self.mexc
        self.addCleanup(self.mexc.close)

    def mx(self, path, body, headers=None):
        return self.request('/api/mexc/' + path, 'POST', body, headers)

    def ready(self, market):
        self.login()
        self.assertEqual(self.mx('control', dict(action='observe'))[0], 200)
        self.mexc.tick()
        status, body, _ = self.mx('control', dict(market=market, action='start'))
        self.assertEqual(status, 200, body)

    def test_auth_csrf_origin_and_reads_never_trade(self):
        self.assertEqual(self.request('/api/mexc/state')[0], 401)
        self.assertEqual(self.mx('control', dict(action='observe'))[0], 401)       # no session: rejected before any action
        self.assertFalse(self.mexc.observing)
        self.login()
        self.assertEqual(self.mx('order', dict(market='spot', id='x' * 20, order={}), {'X-CSRF-Token': ''})[0], 403)
        self.assertEqual(self.mx('order', dict(market='spot', id='x' * 20, order={}), {'Origin': 'https://evil.example'})[0], 403)
        for _ in range(3):
            status, state, _ = self.request('/api/mexc/state')
            self.assertEqual(status, 200)
        self.assertEqual(state['markets']['spot']['mode'], 'simulated_local')
        self.assertFalse(state['markets']['futures']['real_mode']['available'])
        self.assertTrue(all('/private/' not in u for u in self.transport.calls))
        self.assertFalse(state['markets']['spot']['orders'])
        status, body, _ = self.mx('control', dict(market='futures', action='start_real'))
        self.assertEqual(status, 409)
        self.assertIn('Modo real bloqueado', body['error'])

    def test_spot_and_futures_flows_with_idempotent_ids(self):
        self.ready('spot')
        order = dict(symbol='BTCUSDT', side='BUY', type='MARKET', quote_qty='20')
        status, body, _ = self.mx('order', dict(market='spot', id='http-spot-buy-00001', order=order))
        self.assertEqual((status, body['order']['status']), (200, 'filled'), body)
        status, body, _ = self.mx('order', dict(market='spot', id='http-spot-buy-00001', order=order))
        self.assertTrue(body['order']['repeated'])
        status, body, _ = self.mx('order', dict(market='spot', id='http-spot-same-und-1',
                                                order=dict(symbol='BTCUSDT', side='BUY', type='LIMIT', quantity='0.0002', price='50000')))
        self.assertEqual(status, 409)
        self.assertIn('una posición por subyacente', body['error'])
        status, body, _ = self.mx('order', dict(market='spot', id='http-spot-limit-001',
                                                order=dict(symbol='ETHUSDT', side='BUY', type='LIMIT', quantity='0.0002', price='50000')))
        self.assertEqual(body['order']['status'], 'new', body)
        status, body, _ = self.mx('cancel', dict(market='spot', id='http-spot-limit-001'))
        self.assertEqual(body['order']['status'], 'canceled')
        status, body, _ = self.mx('order', dict(market='spot', id='http-spot-too-big-01', order=dict(order, quote_qty='500')))
        self.assertEqual(status, 409)
        self.assertIn('max_order_quote', body['error'])
        held = self.mexc.engines['spot'].status()['positions'][0]['qty']
        status, body, _ = self.mx('order', dict(market='spot', id='http-spot-sell-0001',
                                                order=dict(symbol='BTCUSDT', side='SELL', type='MARKET', quantity=held)))
        self.assertEqual(body['order']['status'], 'filled', body)

        status, body, _ = self.mx('control', dict(market='futures', action='start'))
        self.assertEqual(status, 200, body)
        fut = dict(symbol='BTC_USDT', side='1', type='5', vol='7', leverage='5', stop_loss_price='60000')
        status, body, _ = self.mx('order', dict(market='futures', id='http-fut-open-long-1', order=fut))
        self.assertIn("order", body, body)
        self.assertEqual(body["order"]["status"], "filled", body)
        status, body, _ = self.mx('protection', dict(market='futures', symbol='BTC_USDT', side='long', stop='61000', take='90000'))
        self.assertEqual(status, 200, body)
        position = body['state']['markets']['futures']['account']['positions'][0]
        self.assertEqual((position['stop'], position['take']), ('61000', '90000'))
        spot_orders = body['state']['markets']['spot']['orders']
        self.assertTrue(all(o['client_id'].startswith('sim') for o in spot_orders))
        self.assertEqual(self.mx('control', dict(market='futures', action='pause'))[0], 200)
        self.assertEqual(self.mx('order', dict(market='futures', id='http-fut-paused-0001', order=fut))[0], 409)

    def test_mexc_failures_never_disarm_alpaca_and_alpaca_controls_never_touch_mexc(self):
        self.login()
        self.assertEqual(self.control('observe')[0], 200)
        self.assertEqual(self.control('start')[0], 200)
        self.assertTrue(self.engine.entries)
        original = self.mexc.order
        self.mexc.order = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('boom'))
        status, body, _ = self.mx('order', dict(market='spot', id='http-boom-000000001', order={}))
        self.assertEqual(status, 500)
        self.assertIn('Alpaca no se ve afectada', body['error'])
        self.assertTrue(self.engine.entries, 'A MEXC failure must not pause Alpaca')
        self.mexc.order = original
        self.assertEqual(self.mx('control', dict(action='observe'))[0], 200)
        self.mexc.tick()
        self.assertEqual(self.mx('control', dict(market='spot', action='start'))[0], 200)
        self.assertEqual(self.control('stop')[0], 200)
        self.assertFalse(self.engine.entries)
        self.assertTrue(self.mexc.engines['spot'].entries, 'Alpaca stop must not stop MEXC simulation')
        self.assertEqual(len(self.provider.posts), 0, 'MEXC actions never reach the Alpaca broker')

    def test_policy_selection_route_needs_session_csrf_and_confirmation(self):
        from test_mexc_neural_live import VERSION, make_package
        make_package(self.mexc.models_dir, dict(long_net=None, short_net=None))
        body = dict(market='futures', policy='neural', version=VERSION, confirm_experimental=True)
        self.assertEqual(self.mx('policy', body)[0], 401)
        self.login()
        self.assertEqual(self.mx('policy', body, {'X-CSRF-Token': ''})[0], 403)
        status, reply, _ = self.mx('policy', dict(body, confirm_experimental=False))
        self.assertEqual(status, 409)
        status, reply, _ = self.mx('policy', dict(body, market='spot'))
        self.assertEqual(status, 409)
        self.assertIn('Spot no tiene candidato neuronal', reply['error'])
        status, reply, _ = self.mx('policy', body)
        self.assertEqual(status, 200, reply)
        decider = reply['state']['markets']['futures']['decider']
        self.assertEqual((decider['policy'], decider['loaded'], decider['validated']), ('neural', True, False))
        self.assertEqual(reply['state']['markets']['spot']['decider']['id'], 'mexc-rules-v1')
        self.assertEqual(reply['state']['brain']['mexc_deciders']['futures'], f'neural:{VERSION}')
        self.assertFalse(reply['state']['brain']['decides_in_mexc'])
        self.assertTrue(reply['state']['candidates']['futures'][0]['selected'])
        status, reply, _ = self.mx('policy', dict(market='futures', policy='rules'))
        self.assertEqual((status, reply['state']['markets']['futures']['decider']['id']), (200, 'mexc-rules-v1'))


del _base

if __name__ == '__main__':
    unittest.main()
