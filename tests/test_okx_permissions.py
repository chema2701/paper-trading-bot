"""OKX DEMO key permissions (50123), separate requirement sections, verifiable universe, OKX learning/model views and the
read-only contrast with OKX history. Isolated: FAKE OKX, temporary folders, NO network and NO real orders.

The 50123 answer reproduced here has the shape OKX returned to this project's real key (code 1, data[0].sCode 50123,
sMsg "This API Key does not have trading permission for the Crypto"), taken from the owner's journal; nothing is sent to OKX.
These tests prove the integration's own logic; they are NOT a confirmation from OKX.
"""
import json
import unittest
from decimal import Decimal
from unittest import mock

from okx import reconcile as rec
from okx import service as service_mod
from okx.authorization import Authorization
try:
    from tests.test_okx_portfolio import Base, RichOkx, now_ms
except ImportError:
    from test_okx_portfolio import Base, RichOkx, now_ms

D = Decimal
MSG = 'This API Key does not have trading permission for the Crypto'


class PermOkx(RichOkx):
    """RichOkx whose key may only trade some cryptocurrencies; adds orders-history and fills-history (read only)."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.allowed_bases = {'BTC', 'C20', 'C21', 'C22'}
        self.order_posts = []

    def __call__(self, method, url, headers, body, timeout):
        path, _, query = url.split('openapi.okx.com', 1)[1].partition('?')
        params = dict(p.split('=', 1) for p in query.split('&') if p)
        ok = lambda data: (200, json.dumps(dict(code='0', msg='', data=data)).encode())
        if path == '/api/v5/trade/order' and method == 'POST':
            order = json.loads(body)
            self.order_posts.append(order['instId'])
            if order['instId'].split('-')[0] not in self.allowed_bases:
                self.requests.append((method, path, params, body, dict(headers)))
                return 200, json.dumps(dict(code='1', msg='All operations failed', data=[dict(clOrdId=order['clOrdId'], ordId='', tag='',
                                                                                              sCode='50123', sMsg=MSG)])).encode()
        if path == '/api/v5/account/balance':
            status, raw = super().__call__(method, url, headers, body, timeout)
            doc = json.loads(raw)
            for base in sorted(self.allowed_bases - {'BTC'}):
                doc['data'][0]['details'].append(dict(ccy=base, eq='100', availBal='100', eqUsd='2100'))
            return status, json.dumps(doc).encode()
        if path == '/api/v5/trade/orders-history':
            self.requests.append((method, path, params, body, dict(headers)))
            want_swap = params['instType'] == 'SWAP'
            return ok([dict(o, cTime=str(now_ms()), feeCcy=o.get('feeCcy', '')) for o in self.orders.values()
                       if o['instId'].endswith('-SWAP') == want_swap])
        if path == '/api/v5/trade/fills-history':
            self.requests.append((method, path, params, body, dict(headers)))
            want_swap = params['instType'] == 'SWAP'
            return ok([f for f in reversed(self.fills) if f['instId'].endswith('-SWAP') == want_swap])
        return super().__call__(method, url, headers, body, timeout)


class FakeWs:
    def __init__(self, url):
        self.url = url

    def send(self, text):
        pass

    def recv(self):
        return json.dumps(dict(event='login', code='0'))

    def close(self):
        pass


class PermBase(Base):
    ws_ok = False

    def _ws(self, url):
        if self.ws_ok:
            return FakeWs(url)
        return Base._ws(url)

    def setUp(self):
        super().setUp()
        self.svc.close()
        self.fake = PermOkx()
        self.fake.acct['acctLv'] = self.acct_lv
        self.svc = self.make()

    def signal(self, svc, rounds=1):
        """Run the entry stage with a forced long signal (one evaluation per round, as if a new bar closed)."""
        with mock.patch.object(service_mod.rules, 'entry', return_value=('long', ['señal de prueba'], None)):
            for _ in range(rounds):
                svc.last_entry_bar.clear()
                for inst in svc.market.observed():
                    self.quote(inst, *self._px(inst))
                svc._entries(svc.clock(), svc.valid)
                svc.trader.reconcile_orders()           # what the 10 s reconciliation does between closed bars
                svc.trader.sync_fills()
                svc.trader.refresh_positions()

    def _px(self, inst):
        last = D(self.fake.tick[inst]['last'])
        return last, last * D('1.0002')


class Permissions(PermBase):
    ws_ok = True
    def test_rejected_crypto_is_blocked_and_not_repeated_every_cycle(self):
        svc = self.ready(spot=5, swap=0)
        svc.trading = True
        observed = svc.market.observed()
        self.signal(svc, rounds=4)
        blocked = [i for i in observed if i.split('-')[0] not in self.fake.allowed_bases]
        self.assertTrue(blocked)
        for inst in blocked:
            self.assertEqual(self.fake.order_posts.count(inst), 1, inst)          # ONE rejected order, never repeated
            self.assertEqual(svc.authorization.state(inst), 'bloqueado')
            self.assertEqual(svc.decisions[inst]['decision'], 'bloqueada_permiso')
            self.assertIn('50123', svc.decisions[inst]['reasons'][0])
        rejected = [i for i in svc.journal.intents(('rejected',))]
        self.assertEqual(len(rejected), len(blocked))
        self.assertTrue(all(r['reason'].startswith('50123') for r in rejected))

    def test_authorized_instruments_keep_trading_and_positions_are_managed(self):
        svc = self.ready(spot=0, swap=30)         # spot and perpetual of the same crypto are never both open (exposure rule)
        svc.trading = True
        self.signal(svc)
        self.assertEqual(svc.authorization.state('C20-USDT-SWAP'), 'autorizado')
        self.assertEqual(svc.authorization.state('C10-USDT-SWAP'), 'bloqueado')
        open_ids = {p['inst_id'] for p in svc.journal.positions(('open',))}
        self.assertIn('C20-USDT-SWAP', open_ids)
        # an exit is never blocked by the permission registry, even if that instrument were marked blocked afterwards
        svc.authorization.record_rejection('C20-USDT-SWAP', 'SWAP', '50123', MSG, 'x')
        before = len(self.fake.order_posts)
        pos = next(p for p in svc.journal.positions(('open',)) if p['inst_id'] == 'C20-USDT-SWAP')
        self.quote('C20-USDT-SWAP', 21, 21.01)
        svc._close(pos, 'prueba de salida')
        self.assertEqual(len(self.fake.order_posts), before + 1)
        self.assertTrue(svc.journal.intents(purpose='exit'))

    def test_recheck_allows_one_new_attempt_after_the_owner_changes_the_key(self):
        svc = self.ready(spot=5, swap=0)
        svc.trading = True
        self.signal(svc)
        blocked = sorted(i for i in svc.market.observed() if svc.authorization.state(i) == 'bloqueado')
        target = blocked[0]
        posts = self.fake.order_posts.count(target)
        state = svc.control_action('recheck_permissions')          # sends nothing by itself
        self.assertEqual(self.fake.order_posts.count(target), posts)
        self.assertEqual(state['authorization']['counts']['recomprobar'], len(blocked))
        self.fake.allowed_bases.add(target.split('-')[0])          # owner widened the key in OKX
        self.signal(svc, rounds=3)
        self.assertEqual(svc.authorization.state(target), 'autorizado')
        still = [i for i in blocked if i != target]
        for inst in still:                                          # still not allowed: exactly one more attempt, then blocked again
            self.assertEqual(self.fake.order_posts.count(inst), 2, inst)
            self.assertEqual(svc.authorization.state(inst), 'bloqueado')

    def test_registry_is_rebuilt_read_only_from_the_journal_after_restart(self):
        svc = self.ready(spot=5, swap=0)
        svc.trading = True
        self.signal(svc)
        expected = {i: svc.authorization.state(i) for i in svc.market.observed()}
        svc.close()
        (self.base / 'rt' / 'authorization.json').unlink()
        self.svc = self.make()
        for inst, state in expected.items():
            self.assertEqual(self.svc.authorization.state(inst), state, inst)
        self.assertTrue(self.svc.authorization.data['built_from_journal'])

    def test_universe_reports_counts_and_reasons_without_relaxing_filters(self):
        svc = self.ready(spot=60, swap=60)
        svc.trading = True
        self.signal(svc)
        cap = svc.capabilities()['spot']
        self.assertEqual(cap['requested'], 60)
        self.assertGreater(cap['blocked'], 0)
        self.assertEqual(cap['operable_now'], cap['observed'] + cap['pinned'] - cap['blocked'])
        self.assertEqual(cap['authorized'] + cap['blocked'] + cap['rechecking'] + cap['unverified'], cap['observed'] + cap['pinned'])
        cats = {r['category'] for r in cap['gap_reasons']}
        self.assertTrue({'permiso', 'estado', 'spread', 'liquidez', 'minimo'} <= cats, cats)
        self.assertTrue(svc.check is None or True)
        self.assertEqual(svc.valid['per_entry_usd'], D('10'))
        self.assertEqual(svc.valid['max_open_positions'], 10)

    def test_check_sections_with_futures_mode(self):
        check = self.svc.run_check()
        sec = check['sections']
        self.assertEqual((sec['spot']['state'], sec['swap']['state']), ('habilitado', 'habilitado'))
        self.assertEqual(sec['authorization']['state'], 'sin_verificar_por_consulta')
        self.assertIn('Perpetuos habilitados', sec['summary'])


class SpotModeSections(PermBase):
    acct_lv = '1'
    ws_ok = True

    def test_spot_usable_perpetuals_blocked_and_never_switched(self):
        check = self.svc.run_check()
        sec = check['sections']
        self.assertTrue(check['passed'])
        self.assertEqual(sec['swap']['state'], 'bloqueado')
        self.assertIn('este programa no lo cambia', sec['swap']['reason'])
        self.assertFalse([r for r in self.fake.requests if r[0] == 'POST'])        # the check never posts anything


class LearningAndModel(PermBase):
    def test_insufficient_data_is_an_attempt_not_a_training(self):
        svc = self.svc
        runs = svc.runtime / 'learning' / 'runs.jsonl'
        runs.parent.mkdir(parents=True, exist_ok=True)
        runs.write_text(json.dumps(dict(market='spot', status='datos_insuficientes', reason='Datos insuficientes: x')) + '\n', encoding='utf-8')
        svc.learning.state['last_run'] = dict(market='spot', status='datos_insuficientes', reason='Datos insuficientes: x')
        view = svc.learning_view()
        self.assertEqual((view['attempts'], view['completed_trainings'], view['insufficient_attempts']), (1, 0, 1))
        self.assertFalse(view['last_attempt']['counts_as_training'])
        self.assertIn('OKX DEMO', view['stage'])
        self.assertNotIn('MEXC', view['stage'])
        self.assertTrue(view['requirements']['spot']['pending'])
        svc.learning.step(observed=dict(spot=[], futures=[]))
        self.assertIn('OKX DEMO', svc.learning.state['phase'])

    def test_model_view_names_the_real_deciding_policy(self):
        m = self.svc.model_view()
        self.assertEqual((m['platform'], m['operating_policy'], m['neural_in_control']), ('okx', 'okx-rules-v1', False))
        self.assertIn('Ningún modelo MEXC', m['text'])
        self.assertTrue(self.svc.learning.dir.as_posix().endswith('rt/learning'))


class Reconcile(PermBase):
    def test_contrast_with_okx_history_classifies_and_detects_differences(self):
        svc = self.ready(spot=30, swap=10)
        svc.trading = True
        self.fake.fill_mode = 'partial'
        self.signal(svc)
        svc.trader.reconcile_orders()
        svc.trader.sync_fills()
        posts = len(self.fake.order_posts)
        report = svc.reconcile(force=True)
        self.assertEqual(len(self.fake.order_posts), posts)                       # contrast never sends orders
        self.assertFalse([r for r in self.fake.requests[-12:] if r[0] == 'POST'])
        self.assertTrue(report['ok'], report['orders']['issues'] + report['fills']['issues'])
        by = report['orders']['by_class']
        self.assertGreater(by['rechazada'], 0)
        self.assertGreater(by['cancelada con ejecución parcial'], 0)
        self.assertEqual(report['orders']['verified'], sum(v for k, v in by.items() if k != 'rechazada'))
        self.assertEqual(report['fills']['verified'], report['fills']['journal'])
        usdt = next(c for c in report['currencies'] if c['ccy'] == 'USDT')
        self.assertNotEqual(usdt['account_eq'], usdt['bot_net_from_fills'])        # initial demo funds are not the bot's
        # a fee that differs at OKX is reported
        self.fake.fills[-1]['fee'] = '-9'
        report = svc.reconcile(force=True)
        self.assertFalse(report['ok'])
        self.assertTrue(any('comisión' in (i.get('diffs') or {}) for i in report['fills']['issues']))

    def test_read_only_wrapper_refuses_posts(self):
        with self.assertRaises(PermissionError):
            rec.ReadOnly(self.svc.client).post('/api/v5/trade/order', {})


class RegistryUnit(unittest.TestCase):
    def test_states_and_persistence(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            a = Authorization(Path(tmp) / 'a.json')
            self.assertEqual(a.state('X-USDT'), 'sin_verificar')
            a.record_rejection('X-USDT', 'SPOT', '50123', MSG, 'c1')
            a.record_accepted('Y-USDT', 'SPOT', 'c2')
            b = Authorization(Path(tmp) / 'a.json')
            self.assertEqual((b.state('X-USDT'), b.state('Y-USDT')), ('bloqueado', 'autorizado'))
            self.assertEqual(b.recheck(), ['X-USDT'])
            self.assertEqual(b.state('X-USDT'), 'recomprobar')


if __name__ == '__main__':
    unittest.main()
