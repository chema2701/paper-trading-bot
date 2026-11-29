"""Cartera OKX DEMO, live refresh and the expanded universe. Isolated: a richer FAKE OKX, temporary folders, NO network, NO real orders.

Covers: long/short positions, partial fills, fees (spot fees charged in the base currency), stale quotes, empty portfolio,
restart, OKX initial funds not attributed to the bot, account in Spot mode, 60 + 60 universe with discard reasons,
pinned instruments with open positions, live view without OKX requests and without the trading lock, data worker that does
not delay position management, persistent universe settings and the 10 USDT / 10 positions hard limits.
These tests prove the integration's own logic; they are NOT a confirmation from OKX.
"""
import json
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from okx import profile as profile_mod
from okx.client import DemoClient
from okx.service import OkxDemoService
from okx.ws import WsError
try:
    from tests.test_okx_demo import KEY, FakeOkx, fake_store
except ImportError:          # run from tests/ or by the preview
    from test_okx_demo import KEY, FakeOkx, fake_store

D = Decimal
ROOT = Path(__file__).resolve().parents[1]
MEXC_PROFILE = dict(per_entry_usd='10', max_open_positions=10, stop_loss_pct='0.02', take_profit_pct='0.04', max_hold_minutes=15,
                    daily_loss_limit_enabled=False, max_daily_loss=None, spot=dict(enabled=True),
                    futures=dict(enabled=True, leverage=1, allow_short=True))


def now_ms():
    return int(datetime.now(timezone.utc).timestamp() * 1000)


class RichOkx(FakeOkx):
    """FakeOkx with a catalogue of ~90 spot and ~90 linear USDT perpetuals, tickers, candles, account instruments,
    a demo balance with OKX initial funds in several currencies and one perpetual position opened outside the bot."""

    def __init__(self, n=90, candle_delay=0.0):
        super().__init__()
        self.candle_delay = candle_delay
        self.spot, self.swap, self.tick = {}, {}, {}
        for i in range(n):
            base = f'C{i:02d}'
            price = D(1 + i)
            spot_state = 'suspend' if i == 7 else 'live'
            self.spot[f'{base}-USDT'] = dict(instType='SPOT', instId=f'{base}-USDT', baseCcy=base, quoteCcy='USDT', tickSz='0.0001',
                                             lotSz='0.0001', minSz='0.001' if i != 5 else '100', state=spot_state)
            self.swap[f'{base}-USDT-SWAP'] = dict(instType='SWAP', instId=f'{base}-USDT-SWAP', ctType='linear', settleCcy='USDT', ctValCcy=base,
                                                  ctVal='0.1', tickSz='0.0001', lotSz='0.01', minSz='0.01', state='live')
            spread = D('0.02') if i == 9 else D('0.0002')        # C09: very wide spread
            vol = D(1000) if i == 11 else D(10_000_000 - i * 50_000)   # C11: illiquid
            for inst in (f'{base}-USDT', f'{base}-USDT-SWAP'):
                self.tick[inst] = dict(instId=inst, last=str(price), bidPx=str(price * (1 - spread / 2)), askPx=str(price * (1 + spread / 2)),
                                       bidSz='5000', askSz='5000', volCcy24h=str(vol if inst.endswith('USDT') else vol / price), ts=str(now_ms()))
        self.spot['BTC-USDT'] = dict(instType='SPOT', instId='BTC-USDT', baseCcy='BTC', quoteCcy='USDT', tickSz='0.1', lotSz='0.00000001',
                                     minSz='0.00001', state='live')
        self.tick['BTC-USDT'] = dict(instId='BTC-USDT', last='90000', bidPx='90000', askPx='90001', bidSz='3', askSz='3', volCcy24h='900000000', ts='1')
        self.hidden_for_account = {'C03-USDT-SWAP'}           # catalogued but not available for this account
        self.manual = [dict(instId='C88-USDT-SWAP', posSide='net', pos='-3', avgPx='89', markPx='88.5', upl='0.15', margin='26.7', lever='1',
                            liqPx='170', posId='manual-1', mgnMode='isolated')]
        self.base_fee_spot = True
        self.candle_calls = 0

    def __call__(self, method, url, headers, body, timeout):
        path, _, query = url.split('openapi.okx.com', 1)[1].partition('?')
        params = dict(p.split('=', 1) for p in query.split('&') if p)
        ok = lambda data: (200, json.dumps(dict(code='0', msg='', data=data)).encode())
        if path == '/api/v5/public/instruments':
            self.requests.append((method, path, params, body, dict(headers)))
            return ok(list((self.spot if params['instType'] == 'SPOT' else self.swap).values()))
        if path == '/api/v5/account/instruments':
            self.requests.append((method, path, params, body, dict(headers)))
            src = self.spot if params['instType'] == 'SPOT' else self.swap
            return ok([dict(instId=k) for k in src if k not in self.hidden_for_account])
        if path == '/api/v5/market/tickers':
            self.requests.append((method, path, params, body, dict(headers)))
            want = 'SWAP' if params['instType'] == 'SWAP' else 'SPOT'
            return ok([v for k, v in self.tick.items() if k.endswith('-SWAP') == (want == 'SWAP')])
        if path == '/api/v5/market/ticker':
            self.requests.append((method, path, params, body, dict(headers)))
            return ok([self.tick[params['instId']]])
        if path == '/api/v5/market/candles':
            self.requests.append((method, path, params, body, dict(headers)))
            self.candle_calls += 1
            if self.candle_delay:
                time.sleep(self.candle_delay)
            price = float(self.tick.get(params['instId'], dict(last='1'))['last'])
            start = (now_ms() // 60000 - 120) * 60000
            return ok([[str(start + i * 60000), str(price), str(price * 1.001), str(price * 0.999), str(price * (1 + (i % 7 - 3) / 1000)), '10',
                        '0', '0', '1'] for i in reversed(range(120))])
        if path == '/api/v5/account/balance':
            self.requests.append((method, path, params, body, dict(headers)))
            return ok([dict(totalEq='76894.4', uTime=str(now_ms()), details=[
                dict(ccy='USDT', eq='5000', availBal='4900', upl='0', eqUsd='5000'),
                dict(ccy='BTC', eq='1.0001', availBal='1.0001', eqUsd='90009'),
                dict(ccy='OKB', eq='100', availBal='100', eqUsd='5000')])])
        if path == '/api/v5/account/positions':
            self.requests.append((method, path, params, body, dict(headers)))
            mine = []
            for cid, o in self.orders.items():
                if o['instId'].endswith('-SWAP') and D(o['accFillSz']) > 0 and cid.startswith('pe'):
                    sign = 1 if o['side'] == 'buy' else -1
                    mine.append(dict(instId=o['instId'], posSide='net', pos=str(sign * D(o['accFillSz'])), avgPx=o['px'], markPx=o['px'],
                                     upl='0', margin=str(D(o['accFillSz']) * D('0.1') * D(o['px'])), lever='1', liqPx='0.5', posId=cid))
            return ok(mine + self.manual)
        if path == '/api/v5/trade/order' and method == 'POST' and self.base_fee_spot:
            order = json.loads(body)
            if order['instId'].endswith('-USDT') and order['side'] == 'buy':
                status, raw = super().__call__(method, url, headers, body, timeout)
                fill = self.fills[-1]
                fee_base = D(fill['fillSz']) * D('0.001')
                fill.update(fee=str(-fee_base), feeCcy=order['instId'].split('-')[0])    # OKX charges spot buy fees in the base currency
                return status, raw
        return super().__call__(method, url, headers, body, timeout)


class Base(unittest.TestCase):
    acct_lv = '2'
    fake_kwargs = {}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        (self.base / 'mexc.json').write_text(json.dumps(MEXC_PROFILE), encoding='utf-8')
        self.fake = RichOkx(**self.fake_kwargs)
        self.fake.acct['acctLv'] = self.acct_lv
        self.store = fake_store(self.base / 'rt')
        self.store.save(*KEY)
        self.svc = self.make()

    def make(self):
        return OkxDemoService(self.base, runtime_dir=self.base / 'rt', data_dir=self.base / 'data', profile_path=self.base / 'okx.local.json',
                              mexc_profile_path=self.base / 'mexc.json', store=self.store,
                              client=DemoClient(self.store.get, transport=self.fake, min_interval=0, sleep=lambda s: None),
                              ws_factory=self._ws, start_streams=False, learning_spawn=False, autostart_thread=False)

    @staticmethod
    def _ws(url):
        raise WsError('sin red en pruebas')

    def tearDown(self):
        self.svc.close()
        self.tmp.cleanup()

    def ready(self, spot=60, swap=60):
        svc = self.svc
        svc.check = dict(passed=True, at=svc.clock().isoformat(), fingerprint=self.store.status()['fingerprint'], steps=[])
        svc.control['observing'] = True
        raw = json.loads((self.base / 'okx.local.json').read_text(encoding='utf-8'))
        raw['universe'] = dict(spot=spot, swap=swap, refresh_minutes=30)
        profile_mod.save(self.base / 'okx.local.json', raw)
        svc.profile = profile_mod.load(self.base / 'okx.local.json', self.base / 'mexc.json')
        svc.tick()
        return svc

    def quote(self, inst, bid, ask, age=0, source='websocket'):
        self.svc.market.quotes[inst] = dict(bid=D(str(bid)), ask=D(str(ask)), last=D(str(bid)), ts_ms=0,
                                            received=datetime.now(timezone.utc) - timedelta(seconds=age), source=source)

    def open(self, inst, direction, mode='full'):
        svc = self.svc
        self.fake.fill_mode = mode
        q = svc.market.quotes[inst]
        svc.trader.open(svc.trader.instruments[inst], direction, q, svc.valid['per_entry_usd'], svc.valid['stop_loss_pct'],
                        svc.valid['take_profit_pct'], 1, 'okx-rules-v1', dict(test=True))
        svc.trader.reconcile_orders()
        svc.trader.sync_fills()
        svc.trader.refresh_positions()
        svc._rebuild_book()


class Universe(Base):
    def test_60_plus_60_with_eligibility_reasons_and_account_availability(self):
        svc = self.ready()
        uni = svc.market.universe
        rep = uni['report']
        self.assertEqual(rep['spot']['requested'], 60)
        self.assertEqual(rep['swap']['requested'], 60)
        self.assertEqual(len(uni['spot']), 60)
        self.assertEqual(len(uni['swap']), 60)
        self.assertTrue(uni['account_checked'])
        self.assertEqual(rep['swap']['account'], len(self.fake.swap) - 1)
        reasons = {d['inst_id']: ' '.join(d['reasons']) for d in uni['discarded']}
        self.assertIn('estado suspend', reasons['C07-USDT'])
        self.assertIn('spread', reasons['C09-USDT'])
        self.assertIn('volumen', reasons['C11-USDT'])
        self.assertIn('orden mínima', reasons['C05-USDT'])
        self.assertIn('no disponible para esta cuenta', reasons['C03-USDT-SWAP'])
        self.assertTrue(any('fuera de los 60' in r for r in reasons.values()))
        for inst in ('C07-USDT', 'C09-USDT', 'C11-USDT', 'C05-USDT'):
            self.assertNotIn(inst, uni['spot'])
        cap = svc.capabilities()
        self.assertEqual((cap['spot']['requested'], cap['spot']['observed']), (60, 60))
        self.assertEqual(cap['positions']['max'], 10)
        self.assertEqual(svc.coverage()['neural']['instruments'], 0)
        self.assertEqual(svc.coverage()['rules']['instruments'], 120)

    def test_fewer_eligible_than_requested_is_reported_not_hidden(self):
        svc = self.ready()
        for inst in list(self.fake.tick):
            if inst.endswith('-SWAP') and inst != 'C00-USDT-SWAP':
                self.fake.tick[inst]['volCcy24h'] = '1'
        svc.refresh_universe()
        self.assertEqual(svc.market.universe['swap'], ['C00-USDT-SWAP'])
        self.assertTrue(any('solicitados 60, solo 1' in x for x in svc.market.universe['limitations']))
        self.assertEqual(svc.capabilities()['swap']['observed'], 1)

    def test_instrument_with_open_position_stays_observed_outside_the_selection(self):
        svc = self.ready(spot=5, swap=5)
        self.quote('C40-USDT', 41, 41.01)
        self.open('C40-USDT', 'long')
        svc.refresh_universe()
        self.assertNotIn('C40-USDT', svc.market.universe['report']['spot']['chosen'][0]['inst_id'])
        self.assertIn('C40-USDT', svc.market.universe['spot'])
        self.assertIn('C40-USDT', svc.market.universe['pinned'])
        self.assertEqual(svc._watched()[0], 'C40-USDT')        # held instruments first (quotes and candles)

    def test_settings_persist_validate_and_never_trade(self):
        svc = self.ready(spot=15, swap=15)
        svc.trading = True                                    # allowed during a session: it does not change risk limits
        before = self.fake.trade
        state = svc.save_universe(dict(spot=60, swap=60, refresh_minutes=30))
        self.assertEqual(state['profile']['valid']['universe'], dict(spot=60, swap=60, refresh_minutes=30))
        saved = json.loads((self.base / 'okx.local.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['universe'], dict(spot=60, swap=60, refresh_minutes=30))
        self.assertEqual(saved['per_entry_usd'], '10')        # nothing else changed
        self.assertTrue(list((self.base / 'okx-demo-history').glob('*.local.json')))
        self.assertTrue(svc.trading)
        self.assertEqual(self.fake.trade, before)
        for bad in (dict(spot=61, swap=1, refresh_minutes=30), dict(spot=1, swap=1, refresh_minutes=2), dict(spot='x', swap=1, refresh_minutes=30)):
            with self.assertRaises(profile_mod.ProfileError):
                svc.save_universe(bad)
        reloaded = self.make()
        self.assertEqual(reloaded.valid['universe']['spot'], 60)
        reloaded.close()

    def test_hard_limits_10_usdt_and_10_positions(self):
        raw = json.loads((self.base / 'okx.local.json').read_text(encoding='utf-8'))
        for field, value in (('per_entry_usd', '10.01'), ('max_open_positions', 11)):
            with self.assertRaises(profile_mod.ProfileError):
                profile_mod.validate(dict(raw, **{field: value}))
        self.assertEqual(profile_mod.validate(raw)['per_entry_usd'], D('10'))


class SpotMode(Base):
    acct_lv = '1'

    def test_spot_account_blocks_perpetuals_visibly(self):
        check = self.svc.run_check()
        step = next(s for s in check['steps'] if s['name'] == 'Perpetuos operables')
        self.assertFalse(step['ok'])
        self.assertFalse(step['required'])
        self.assertIn('modo Spot', step['detail'])
        key = next(s for s in check['steps'] if s['name'] == 'Autorización por instrumento')
        self.assertNotIn('no limita instrumentos por clave', key['detail'])       # the old claim contradicted OKX's 50123 answers
        self.assertIn('sin verificar', key['detail'])
        sec = check['sections']
        self.assertEqual(sec['swap']['state'], 'bloqueado')
        # (connection here fails on purpose: no WebSocket in this fixture; passed/sections with WS: tests/test_okx_permissions.py)
        svc = self.ready()
        cap = svc.capabilities()['swap']
        self.assertEqual((cap['requested'], cap['observed'], cap['tradable']), (60, 0, False))
        self.assertIn('modo Spot', cap['reason'])
        self.assertTrue(any('Perpetuos: solicitados 60, observados 0' in x for x in svc.market.universe['limitations']))
        self.assertEqual(len(svc.market.universe['spot']), 60)


class Portfolio(Base):
    def test_long_short_partial_fees_and_attribution(self):
        svc = self.ready(spot=20, swap=20)
        self.quote('BTC-USDT', 90000, 90001)
        self.quote('C20-USDT-SWAP', 21, 21.01)
        self.quote('C30-USDT-SWAP', 31, 31.01)
        self.open('BTC-USDT', 'long')                         # spot fee charged in BTC
        self.open('C20-USDT-SWAP', 'long', mode='partial')    # half filled, IOC remainder cancelled by OKX
        self.open('C30-USDT-SWAP', 'short')
        svc.stamps.pop('reconcile', None)
        svc.tick()                                            # reconciliation reads the OKX perpetual positions (margin)
        # Candles are only requested from second 3 of each minute (correct in production): pin a mid-minute instant so the
        # sparkline check never depends on the wall-clock second this test happens to run at (second 1 -> no candles).
        svc.data_pass(datetime.now(timezone.utc).replace(second=30))
        self.quote('BTC-USDT', 90900, 90901)                  # +1 % for the long
        self.quote('C20-USDT-SWAP', 20.79, 20.8)              # -1 % for the long
        self.quote('C30-USDT-SWAP', 30.68, 30.69)             # ~-1 % (gain) for the short
        pf = svc.portfolio()
        by = {p['inst_id']: p for p in pf['positions']}
        self.assertEqual(set(by), {'BTC-USDT', 'C20-USDT-SWAP', 'C30-USDT-SWAP'})
        btc, c20, c30 = by['BTC-USDT'], by['C20-USDT-SWAP'], by['C30-USDT-SWAP']
        self.assertEqual((btc['kind'], btc['direction'], btc['margin']), ('spot', 'long', None))
        fill = next(f for f in self.fake.fills if f['instId'] == 'BTC-USDT')
        self.assertEqual(D(btc['qty']), D(fill['fillSz']) + D(fill['fee']))   # net of the base-currency fee
        self.assertGreater(D(btc['unrealized']), 0)
        self.assertEqual(btc['mark_basis'], 'compra (bid)')
        self.assertTrue(c20['partial'])
        self.assertFalse(c30['partial'])
        entry_order = next(o for o in self.fake.orders.values() if o['instId'] == 'C20-USDT-SWAP')
        self.assertEqual(D(c20['qty']), D(entry_order['accFillSz']))
        self.assertLess(D(entry_order['accFillSz']), D(entry_order['sz']))
        self.assertLess(D(c20['unrealized']), 0)
        self.assertEqual((c30['direction'], c30['mark_basis']), ('short', 'venta (ask)'))
        self.assertGreater(D(c30['unrealized']), 0)
        self.assertEqual(c30['margin_note'], 'OKX (posición aislada)')
        nominal = D(c20['nominal_entry'])
        self.assertAlmostEqual(float(D(c20['pct'])), float(D(c20['unrealized']) / nominal * 100), places=1)
        for p in pf['positions']:
            self.assertLessEqual(D(p['nominal_entry']), D('10'))
            self.assertTrue(len(p['spark']) >= 2)             # real candles from the (fake) OKX, no invented series
        sm = pf['summary']
        self.assertGreater(D(sm['fees_paid']), 0)
        self.assertEqual(D(sm['bot_unrealized']), sum(D(p['unrealized']) for p in pf['positions']))
        self.assertEqual(sm['account_equity'], '76894.4')     # the account figure, shown apart
        self.assertLess(abs(D(sm['bot_result'])), D('1'))     # the bot result is NOT the account equity
        btc_asset = next(a for a in pf['assets'] if a['ccy'] == 'BTC')
        self.assertEqual(D(btc_asset['bot_qty']), D(btc['qty']))
        self.assertEqual(D(btc_asset['not_bot_qty']), D('1.0001') - D(btc['qty']))
        self.assertEqual([p['inst_id'] for p in pf['other_positions']], ['C88-USDT-SWAP'])
        self.assertEqual(pf['other_positions'][0]['owner'], 'cuenta')
        self.assertTrue(any(f['inst_id'] == 'C20-USDT-SWAP' for f in pf['fills']))
        self.assertTrue(any(o['inst_id'] == 'C30-USDT-SWAP' for o in pf['orders']))
        chart = svc.chart('C30-USDT-SWAP')
        self.assertEqual(chart['levels'][0]['direction'], 'short')
        self.assertTrue(chart['markers'])

    def test_stale_and_missing_quotes_are_flagged_never_filled_in(self):
        svc = self.ready(spot=5, swap=5)
        self.quote('C01-USDT-SWAP', 2, 2.001)
        self.open('C01-USDT-SWAP', 'long')
        self.quote('C01-USDT-SWAP', 2, 2.001, age=120)
        live = svc.live()
        self.assertEqual(live['stale'], ['C01-USDT-SWAP'])
        self.assertTrue(live['positions'][0]['stale'])
        self.assertEqual(live['positions'][0]['quote_age_s'] // 1, 120)
        del svc.market.quotes['C01-USDT-SWAP']
        live = svc.live()
        self.assertIsNone(live['positions'][0]['unrealized'])
        self.assertFalse(live['complete'])
        self.assertFalse(svc.portfolio()['summary']['valuation_complete'])

    def test_empty_portfolio(self):
        svc = self.ready(spot=5, swap=5)
        pf, live = svc.portfolio(), svc.live()
        self.assertEqual((pf['positions'], live['positions']), ([], []))
        self.assertEqual(D(pf['summary']['bot_unrealized']), 0)
        self.assertEqual(D(pf['summary']['fees_paid']), 0)
        self.assertEqual(pf['summary']['open_count'], 0)
        self.assertTrue(pf['assets'])                         # account assets still shown, none attributed to the bot
        self.assertTrue(all(D(a['bot_qty']) == 0 for a in pf['assets']))

    def test_restart_shows_the_same_portfolio_and_does_not_trade(self):
        svc = self.ready(spot=5, swap=5)
        self.quote('C02-USDT-SWAP', 3, 3.001)
        self.open('C02-USDT-SWAP', 'short')
        svc.trading = True
        ids = [p['position_id'] for p in svc.portfolio()['positions']]
        svc.close()
        self.svc = again = self.make()
        self.assertFalse(again.trading)
        self.assertEqual(again._held, ['C02-USDT-SWAP'])      # observed again before the first cycle
        self.assertEqual([p['position_id'] for p in again.live()['positions']], ids)
        self.assertIsNone(again.live()['positions'][0]['unrealized'])   # no quote yet after restart: not invented

    def test_views_never_call_okx_privately_or_send_orders(self):
        svc = self.ready(spot=5, swap=5)
        self.quote('C01-USDT-SWAP', 2, 2.001)
        self.open('C01-USDT-SWAP', 'long')
        count, trades = len(self.fake.requests), self.fake.trade
        for _ in range(60):                                    # one minute of 1 s refreshes
            svc.live()
        self.assertEqual(len(self.fake.requests), count)
        svc.portfolio()
        svc.state()
        svc.chart('C01-USDT-SWAP')
        self.assertEqual(len(self.fake.requests), count)
        self.assertEqual(self.fake.trade, trades)
        self.assertFalse([r for r in self.fake.requests[count:] if r[0] == 'POST'])

    def test_live_view_does_not_wait_for_the_trading_lock(self):
        svc = self.ready(spot=5, swap=5)
        held = threading.Event()
        release = threading.Event()

        def hold():
            with svc.lock:
                held.set()
                release.wait(5)
        threading.Thread(target=hold, daemon=True).start()
        held.wait(2)
        started = time.monotonic()
        svc.live()
        self.assertLess(time.monotonic() - started, 0.5)
        release.set()


class SlowData(Base):
    fake_kwargs = dict(candle_delay=0.05)

    def test_candles_for_a_large_universe_do_not_delay_position_management(self):
        svc = self.ready(spot=60, swap=60)
        svc.data_thread = object()                            # pretend the data worker exists: tick() must not fetch candles itself
        svc.stamps.pop('reconcile', None)
        self.fake.candle_calls = 0
        started = time.monotonic()
        svc.tick()
        self.assertEqual(self.fake.candle_calls, 0)
        self.assertLess(time.monotonic() - started, 1.0)
        # the data pass is bounded and runs concurrently with the trading cycle
        svc.bar_polled.clear()
        worker = threading.Thread(target=svc.data_pass, args=(datetime.now(timezone.utc).replace(second=30),))
        worker.start()
        time.sleep(0.1)
        started = time.monotonic()
        svc.tick()
        tick_s = time.monotonic() - started
        worker.join(10)
        self.assertLess(tick_s, 0.6)                          # 20 slow candle requests (1 s) did not block the cycle
        self.assertEqual(self.fake.candle_calls, 20)          # at most BARS_PER_PASS per pass
        self.assertIsNotNone(svc.cycle['manage_ms'])
        svc.data_thread = None


def dump_fixture(out):
    """state/portfolio/live/chart JSON produced by the REAL service over the fake OKX (used by the DOM test and the preview)."""
    import shutil
    case = Portfolio('test_empty_portfolio')
    case.setUp()
    try:
        svc = case.ready(spot=20, swap=20)
        empty = json.loads(json.dumps(svc.portfolio(), default=str))
        case.quote('BTC-USDT', 90000, 90001)
        case.quote('C20-USDT-SWAP', 21, 21.01)
        case.quote('C30-USDT-SWAP', 31, 31.01)
        case.open('BTC-USDT', 'long')
        case.open('C20-USDT-SWAP', 'long', mode='partial')
        case.open('C30-USDT-SWAP', 'short')
        svc.stamps.pop('reconcile', None)
        svc.tick()
        # Candles are polled only from second 3 of each minute (the previous candle must be closed). Pin the data pass to a
        # mid-minute instant so the fixture never depends on the wall-clock second it happens to run at.
        svc.data_pass(datetime.now(timezone.utc).replace(second=30))
        case.quote('BTC-USDT', 90900, 90901)
        case.quote('C20-USDT-SWAP', 20.79, 20.8, age=45)          # one old quote
        case.quote('C30-USDT-SWAP', 30.68, 30.69)
        dump = lambda v: json.loads(json.dumps(v, default=str))
        files = dict(state=dump(svc.state()), portfolio=dump(svc.portfolio()), live=dump(svc.live()), chart=dump(svc.chart('C30-USDT-SWAP')),
                     empty=empty)
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            (out / f'{name}.json').write_text(json.dumps(data), encoding='utf-8')
        return files, case
    except BaseException:
        case.tearDown()
        raise


class UiDom(unittest.TestCase):
    def test_cartera_dom_against_real_service_output(self):
        import shutil
        import subprocess
        if not shutil.which('node'):
            self.skipTest('node no disponible')
        with tempfile.TemporaryDirectory() as tmp:
            _, case = dump_fixture(tmp)
            case.tearDown()
            run = subprocess.run(['node', 'tests/test_okx_portfolio_ui.js', tmp], cwd=ROOT, capture_output=True, text=True, timeout=120)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn('OK', run.stdout)


if __name__ == '__main__':
    unittest.main()
