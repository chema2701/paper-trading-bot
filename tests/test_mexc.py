"""MEXC simulated spot/futures: rules from real public responses, local venue, no network."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from mexc import risk as risk_config
from mexc.engine import FuturesEngine, SpotEngine
from mexc.observation import Collector
from mexc.public import MarketDataError, PublicClient
from mexc.research import dataset, evaluate
from mexc.rules import FuturesRules, RuleError, SpotRules
from mexc.service import MexcService

FIX = Path(__file__).parent / 'fixtures' / 'mexc'
D = Decimal


def load(name):
    return json.loads((FIX / name).read_text(encoding='utf-8'))


SPOT = {i['symbol']: SpotRules.parse(i) for i in load('spot_exchange_info.json')['symbols']}
FUT = {'BTC_USDT': FuturesRules.parse(load('fut_detail_btc.json')['data'])}
CONFIG = dict(mode='simulated_local', version=2, virtual_capital='2000', futures_allocation='1000', per_entry_usd='50',
              max_open_positions=2, stop_loss_pct='0.02', take_profit_pct='0.04', max_hold_minutes=60, max_daily_loss='100',
              auto_start_on_connect=False,
              spot=dict(enabled=True, symbols=['BTCUSDT', 'ETHUSDT', 'SOLUSDT']),
              futures=dict(enabled=True, symbols=['BTC_USDT'], leverage=5, allow_short=True))


class Clock:
    def __init__(self):
        self.now = datetime(2026, 11, 19, 15, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += timedelta(seconds=seconds)
        return self.now


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        cfg = self.root / 'mexc-sim.local.json'
        cfg.write_text(json.dumps(CONFIG), encoding='utf-8')
        self.config = risk_config.load(cfg)
        self.clock = Clock()

    def spot(self, directory='spot'):
        engine = SpotEngine(self.root / directory, self.config['spot'], SPOT, self.clock)
        self.addCleanup(lambda: (engine.book.close(), engine.venue.close()))
        return engine

    def futures(self, directory='futures'):
        engine = FuturesEngine(self.root / directory, self.config['futures'], FUT, self.clock)
        self.addCleanup(lambda: (engine.book.close(), engine.venue.close()))
        return engine

    @staticmethod
    def book(bid, ask, size='5'):
        return dict(BTCUSDT=dict(bid=D(bid), ask=D(ask), bid_qty=D(size), ask_qty=D(size)))

    @staticmethod
    def ticker(bid, ask, fair=None, rate='0.0001', settle_ms=None):
        return dict(BTC_USDT=dict(bid=D(bid), ask=D(ask), fair=D(fair or bid), funding_rate=D(rate), next_settle_ms=settle_ms))


class RulesTests(Base):
    def test_real_spot_rules_minimums_steps_and_types(self):
        btc = SPOT['BTCUSDT']
        self.assertEqual(btc.order_types, ('LIMIT', 'MARKET', 'LIMIT_MAKER'))
        self.assertEqual(btc.qty_step, D('0.00000001'), 'increment = baseAssetPrecision (8 decimals)')
        self.assertEqual(btc.min_qty, D('0.000001'), 'baseSizePrecision = min order quantity (official docs)')
        with self.assertRaises(RuleError):
            btc.check('BUY', 'IMMEDIATE_OR_CANCEL', quantity='0.001', price='60000')
        with self.assertRaises(RuleError):          # below min order amount (1 USDT)
            btc.check('BUY', 'LIMIT', quantity='0.000010', price='60000')
        with self.assertRaises(RuleError):          # more decimals than baseAssetPrecision (8)
            btc.check('BUY', 'LIMIT', quantity='0.000100005', price='60000')
        with self.assertRaises(RuleError):          # below the minimum quantity (amount alone would pass at this price)
            btc.check('BUY', 'LIMIT', quantity='0.0000009', price='2000000')
        self.assertEqual(btc.check('BUY', 'LIMIT', quantity='0.00001234', price='100000')['quantity'], D('0.00001234'),
                         '8 decimals are accepted (they used to be rejected as "not a multiple of 0.000001")')
        with self.assertRaises(RuleError):          # too many price decimals
            btc.check('BUY', 'LIMIT', quantity='0.001', price='60000.123')
        self.assertEqual(btc.check('BUY', 'LIMIT', quantity='0.001', price='60000.12')['notional'], D('60.00012'))

    def test_real_contract_rules_and_conservative_fees(self):
        btc = FUT['BTC_USDT']
        self.assertTrue(btc.api_allowed and btc.enabled)
        self.assertEqual(btc.taker_fee, max(btc.detail_taker_fee, D('0.0005')))
        with self.assertRaises(RuleError):
            btc.check('0.5', '60000', 5, 1, True)    # fractional contracts
        with self.assertRaises(RuleError):
            btc.check('1', '60000.05', 5, 1, True)   # off tick
        with self.assertRaises(RuleError):
            btc.check('1', '60000', 5, 2, True)      # cross margin not simulated
        self.assertEqual(btc.notional('10', '60000'), D('60.0000'))


class ConfigTests(Base):
    def test_no_defaults_single_budget_and_real_mode_refused(self):
        empty = risk_config.load(self.root / 'absent.json')
        self.assertIsNone(empty['spot'])
        self.assertIsNone(empty['futures'])
        self.assertIn('virtual_capital', empty['missing'])
        bad = self.root / 'real.json'
        bad.write_text(json.dumps(dict(CONFIG, mode='real')), encoding='utf-8')
        self.assertIn('simulated_local', risk_config.load(bad)['error'])
        partial = self.root / 'partial.json'
        partial.write_text(json.dumps(dict(CONFIG, futures=dict(CONFIG['futures'], leverage=None))), encoding='utf-8')
        loaded = risk_config.load(partial)
        self.assertIsNone(loaded['spot'])
        self.assertEqual(loaded['missing'], ['futures.leverage'])
        spot, futures = self.config['spot'], self.config['futures']
        self.assertEqual(spot.initial_quote_balance + futures.initial_margin_balance, D('2000'), 'No duplicated budget')
        self.assertEqual(futures.max_entry_budget, D('50'), 'Leverage never multiplies the entry budget')
        for bad_values in (dict(futures_allocation='3000'), dict(take_profit_pct='0.001'), dict(stop_loss_pct='0.2'),
                           dict(max_open_positions=0), dict(auto_start_on_connect='yes')):
            with self.assertRaises(RuleError):
                risk_config.validate(dict(CONFIG, **bad_values))


class SpotTests(Base):
    def test_start_requires_fresh_data_then_market_buy_and_fee(self):
        engine = self.spot()
        with self.assertRaises(RuleError):
            engine.start()
        engine.on_market(self.book('60000', '60001'), self.clock())
        engine.start()
        result = engine.submit('req-market-buy-0001', dict(symbol='BTCUSDT', side='BUY', type='MARKET', quote_qty='30'))
        self.assertEqual(result['status'], 'filled')
        qty = D(result['payload']['quantity'])
        self.assertEqual(qty, D('0.00049999'), '30 / 60001 floored to 8 decimals (baseAssetPrecision), not to the 0.000001 minimum')
        fee = qty * D('60001') * SPOT['BTCUSDT'].taker_fee
        self.assertEqual(engine.book.balance('USDT'), D('1000') - qty * D('60001') - fee)
        again = engine.submit('req-market-buy-0001', dict(symbol='BTCUSDT', side='BUY', type='MARKET', quote_qty='30'))
        self.assertTrue(again['repeated'])
        self.assertEqual(len(engine.venue.fills_after(0)), 1)

    def test_limit_rests_then_maker_fill_and_limit_maker_rejected(self):
        engine = self.spot()
        engine.on_market(self.book('60000', '60001'), self.clock())
        engine.start()
        r = engine.submit('req-limit-buy-00001', dict(symbol='BTCUSDT', side='BUY', type='LIMIT', quantity='0.0005', price='59900'))
        self.assertEqual(r['status'], 'new')
        maker = engine.submit('req-maker-cross-001', dict(symbol='BTCUSDT', side='BUY', type='LIMIT_MAKER', quantity='0.0005', price='60002'))
        self.assertEqual(maker['status'], 'rejected')
        engine.on_market(self.book('59880', '59890'), self.clock.advance(5))
        r = engine.book.intent('req-limit-buy-00001')
        self.assertEqual(r['status'], 'filled')
        fill = engine.book.db.execute('SELECT price,liquidity,fee FROM fills').fetchone()
        self.assertEqual((fill[0], fill[1], D(fill[2])), ('59900', 'maker', D(0)))

    def test_risk_limits_sell_pnl_local_stop_and_ttl(self):
        engine = self.spot()
        engine.on_market(self.book('60000', '60001'), self.clock())
        engine.start()
        with self.assertRaises(RuleError):
            engine.submit('req-too-large-0001', dict(symbol='BTCUSDT', side='BUY', type='MARKET', quote_qty='60'))
        with self.assertRaises(RuleError):
            engine.submit('req-sell-nothing-01', dict(symbol='BTCUSDT', side='SELL', type='MARKET', quantity='0.0001'))
        engine.submit('req-buy-with-stop-1', dict(symbol='BTCUSDT', side='BUY', type='MARKET', quote_qty='30', stop_price='58800'))
        engine.on_market(self.book('58790', '58795'), self.clock.advance(5))
        self.assertEqual(engine.book.intent('protect-BTCUSDT-000000-spot')['status'], 'filled')
        self.assertFalse(engine.status()['positions'])
        self.assertLess(D(engine.status()['realized']), 0)
        engine.submit('req-limit-expire-01', dict(symbol='BTCUSDT', side='BUY', type='LIMIT', quantity='0.0005', price='50000'))
        engine.on_market(self.book('58790', '58795'), self.clock.advance(301))
        self.assertEqual(engine.book.intent('req-limit-expire-01')['status'], 'canceled')

    def test_position_limit_counts_pending_orders(self):
        engine = self.spot()
        quotes = dict(BTCUSDT=dict(bid=D('60000'), ask=D('60001'), bid_qty=D(1), ask_qty=D(1)),
                      ETHUSDT=dict(bid=D('3000'), ask=D('3001'), bid_qty=D(1), ask_qty=D(1)),
                      SOLUSDT=dict(bid=D('150'), ask=D('150.01'), bid_qty=D(10), ask_qty=D(10)))
        engine.on_market(quotes, self.clock())
        engine.start()
        engine.submit('req-pos-btc-000001', dict(symbol='BTCUSDT', side='BUY', type='MARKET', quote_qty='10'))
        engine.submit('req-pos-eth-000001', dict(symbol='ETHUSDT', side='BUY', type='LIMIT', quantity='0.003', price='2900'))
        with self.assertRaises(RuleError):
            engine.submit('req-pos-sol-000001', dict(symbol='SOLUSDT', side='BUY', type='MARKET', quote_qty='10'))


class UncertaintyTests(Base):
    def test_lost_response_blocks_new_orders_and_resolves_by_query_without_resend(self):
        engine = self.spot()
        engine.on_market(self.book('60000', '60001'), self.clock())
        engine.start()
        engine.venue.fault = 'lost_after_accept'
        r = engine.submit('req-lost-reply-0001', dict(symbol='BTCUSDT', side='BUY', type='MARKET', quote_qty='20'))
        self.assertEqual(r['status'], 'uncertain')
        engine.venue.fault = 'query_down'
        engine.reconcile()
        self.assertEqual(engine.book.intent('req-lost-reply-0001')['status'], 'uncertain')
        with self.assertRaises(RuleError):
            engine.submit('req-blocked-new-001', dict(symbol='BTCUSDT', side='BUY', type='MARKET', quote_qty='20'))
        engine.venue.fault = None
        engine.reconcile()
        self.assertEqual(engine.book.intent('req-lost-reply-0001')['status'], 'filled')
        self.assertEqual(engine.venue.db.execute('SELECT COUNT(*) FROM v_orders').fetchone()[0], 1)

    def test_failure_before_acceptance_becomes_not_received(self):
        engine = self.futures()
        engine.on_market(self.ticker('60000', '60000.1'), self.clock())
        engine.start()
        engine.venue.fault = 'fail_before_accept'
        r = engine.submit('req-fut-notsent-001', dict(symbol='BTC_USDT', side=1, type=5, vol=8, leverage=5, stop_loss_price='59000'))
        self.assertEqual(r['status'], 'uncertain')
        engine.reconcile()
        self.assertEqual(engine.book.intent('req-fut-notsent-001')['status'], 'not_received')
        self.assertIsNone(engine.venue.query(r['client_id']))

    def test_restart_resolves_and_backup_restore_keeps_idempotency(self):
        engine = self.spot()
        engine.on_market(self.book('60000', '60001'), self.clock())
        engine.start()
        engine.venue.fault = 'lost_after_accept'
        engine.submit('req-restart-000001', dict(symbol='BTCUSDT', side='BUY', type='MARKET', quote_qty='20'))
        engine.book.close(); engine.venue.close()
        restarted = SpotEngine(self.root / 'spot', self.config['spot'], SPOT, self.clock)
        self.addCleanup(lambda: (restarted.book.close(), restarted.venue.close()))
        self.assertFalse(restarted.session or restarted.entries, 'Sessions never resume automatically')
        self.assertEqual(restarted.book.intent('req-restart-000001')['status'], 'filled')
        from mexc.engine import copy_db
        copy_db(restarted.book.db, self.root / 'restored' / 'ledger.sqlite3')
        copy_db(restarted.venue.db, self.root / 'restored' / 'venue.sqlite3')
        with self.assertRaises(RuleError):
            copy_db(restarted.book.db, self.root / 'restored' / 'ledger.sqlite3')
        restored = self.spot('restored')
        self.assertEqual(restored.book.balance('USDT'), restarted.book.balance('USDT'))
        restored.on_market(self.book('60000', '60001'), self.clock())
        restored.start()
        again = restored.submit('req-restart-000001', dict(symbol='BTCUSDT', side='BUY', type='MARKET', quote_qty='20'))
        self.assertTrue(again['repeated'])
        self.assertEqual(restored.venue.db.execute('SELECT COUNT(*) FROM v_orders').fetchone()[0], 1)

    def test_changed_initial_balance_is_never_reinitialized(self):
        engine = self.spot()
        engine.book.close(); engine.venue.close()
        changed = dict(self.config['spot'].values, initial_quote_balance=D('5000'))
        from mexc.risk import MarketRisk
        with self.assertRaises(RuleError):
            SpotEngine(self.root / 'spot', MarketRisk('spot', changed), SPOT, self.clock)


class FuturesTests(Base):
    def test_leverage_stop_requirement_margin_and_close_pnl(self):
        engine = self.futures()
        engine.on_market(self.ticker('60000', '60000.1'), self.clock())
        engine.start()
        with self.assertRaises(RuleError):
            engine.submit('req-fut-lev-high-01', dict(symbol='BTC_USDT', side=1, type=5, vol=8, leverage=10, stop_loss_price='59000'))
        with self.assertRaises(RuleError):
            engine.submit('req-fut-no-stop-001', dict(symbol='BTC_USDT', side=1, type=5, vol=8, leverage=5))
        with self.assertRaises(RuleError):
            engine.submit('req-fut-big-000001', dict(symbol='BTC_USDT', side=1, type=5, vol=400, leverage=5, stop_loss_price='59000'))
        r = engine.submit('req-fut-open-long-1', dict(symbol='BTC_USDT', side=1, type=5, vol=8, leverage=5, stop_loss_price='59000'))
        self.assertEqual(r['status'], 'filled')
        p = engine.status()['positions'][0]
        notional = D('8') * D('0.0001') * D('60000.1')
        self.assertEqual(D(p['margin']), notional / 5)
        fee = notional * FUT['BTC_USDT'].taker_fee
        self.assertEqual(engine.book.balance('USDT'), D('1000') - fee)
        engine.on_market(self.ticker('61000', '61000.1'), self.clock.advance(5))
        engine.submit('req-fut-close-long1', dict(symbol='BTC_USDT', side=4, type=5, vol=8))
        self.assertFalse(engine.status()['positions'])
        pnl = (D('61000') - D('60000.1')) * D('8') * D('0.0001')
        close_fee = D('8') * D('0.0001') * D('61000') * FUT['BTC_USDT'].taker_fee
        self.assertEqual(engine.book.balance('USDT'), D('1000') - fee + pnl - close_fee)

    def test_short_funding_once_tpsl_and_liquidation(self):
        engine = self.futures()
        settle = int((self.clock.now + timedelta(seconds=30)).timestamp() * 1000)
        engine.on_market(self.ticker('60000', '60000.1', rate='0.001', settle_ms=settle), self.clock())
        engine.start()
        engine.submit('req-fut-open-short1', dict(symbol='BTC_USDT', side=3, type=5, vol=8, leverage=5, stop_loss_price='61000'))
        before = engine.book.balance('USDT')
        for _ in range(3):   # crossing the settle time several times pays only once
            engine.on_market(self.ticker('60000', '60000.1', rate='0.0005', settle_ms=settle + 8 * 3600_000), self.clock.advance(20))
        paid = engine.book.balance('USDT') - before
        self.assertEqual(paid, D('8') * D('0.0001') * D('60000') * D('0.001'))   # shorts receive positive funding
        engine.on_market(self.ticker('61000', '61000.1', fair='61000'), self.clock.advance(5))
        self.assertEqual(engine.book.intent('tpsl-BTC_USDT-short-000000')['status'], 'filled')
        self.assertFalse(engine.status()['positions'])
        engine.submit('req-fut-open-long-2', dict(symbol='BTC_USDT', side=1, type=5, vol=8, leverage=5, stop_loss_price='50000'))
        liq = D(engine.status()['positions'][0]['liquidation_estimate'])
        balance = engine.book.balance('USDT')
        margin = D(engine.status()['positions'][0]['margin'])
        engine.on_market(self.ticker(str(liq - 100), str(liq - D('99.9')), fair=str(liq - 100)), self.clock.advance(5))
        self.assertFalse(engine.status()['positions'])
        self.assertEqual(engine.book.balance('USDT'), balance - margin)
        kinds = [r[0] for r in engine.book.db.execute('SELECT kind FROM events')]
        self.assertIn('liquidation_simulated', kinds)

    def test_observation_gap_with_exposure_requires_review(self):
        engine = self.futures()
        engine.on_market(self.ticker('60000', '60000.1'), self.clock())
        engine.start()
        engine.submit('req-fut-gap-open-01', dict(symbol='BTC_USDT', side=1, type=5, vol=8, leverage=5, stop_loss_price='50000'))
        engine.on_market(self.ticker('60000', '60000.1'), self.clock.advance(600))
        self.assertFalse(engine.entries)
        self.assertTrue(any('Hueco' in b for b in engine.blockers()))
        with self.assertRaises(RuleError):
            engine.start()


class FakeTransport:
    def __init__(self, clock):
        self.clock, self.calls = clock, []

    def __call__(self, url, timeout):
        self.calls.append(url)
        if '/api/v3/exchangeInfo' in url:
            return 200, (FIX / 'spot_exchange_info.json').read_bytes()
        if '/api/v3/ticker/bookTicker' in url:
            return 200, (FIX / 'spot_book_btc.json').read_bytes()
        if '/api/v3/klines' in url:
            return 200, (FIX / 'spot_klines_btc_1m.json').read_bytes()
        if '/contract/detail' in url:
            return 200, (FIX / 'fut_detail_btc.json').read_bytes()
        if '/contract/ticker' in url:
            return 200, (FIX / 'fut_ticker_btc.json').read_bytes()
        if '/funding_rate/history' in url:
            return 200, (FIX / 'fut_funding_hist_btc.json').read_bytes()
        if '/funding_rate/' in url:
            return 200, (FIX / 'fut_funding_btc.json').read_bytes()
        if '/contract/kline/' in url:
            return 200, (FIX / 'fut_kline_btc_1m.json').read_bytes()
        return 404, b'{}'


class CollectorTests(Base):
    def setUp(self):
        super().setUp()
        bars = load('spot_klines_btc_1m.json')
        # Place the clock just after the last fixture bar closed.
        self.clock.now = datetime.fromtimestamp(bars[-1][6] / 1000 + 1, timezone.utc)
        self.transport = FakeTransport(self.clock)
        self.client = PublicClient(self.transport, min_interval=0, sleep=lambda s: None)

    def test_closed_bars_stored_once_funding_history_and_quotes(self):
        collector = Collector(self.client, self.root / 'data', self.clock)
        spot, futures, _ = collector.poll(['BTCUSDT'], ['BTC_USDT'])
        self.assertEqual(collector.errors, [])
        self.assertIn('BTCUSDT', spot)
        self.assertTrue(futures['BTC_USDT']['fair'] > 0 and futures['BTC_USDT']['next_settle_ms'] > 0)
        stored = collector.counts['spot_bars']
        self.assertEqual(stored, 500)
        self.assertGreater(collector.counts['futures_bars'], 0)
        self.assertGreater(collector.counts['funding'], 0)
        self.clock.advance(60)
        collector.poll(['BTCUSDT'], ['BTC_USDT'])
        self.assertEqual(collector.counts['spot_bars'], 500, 'Same bars are never stored twice')
        fresh = Collector(self.client, self.root / 'data', self.clock)   # restart reads last stored bar
        fresh.poll(['BTCUSDT'], ['BTC_USDT'])
        self.assertEqual(fresh.counts['spot_bars'], 0)
        self.assertEqual(fresh.counts['funding'], 0)
        self.assertTrue(all('api.mexc.com' in u and '/private/' not in u for u in self.transport.calls))

    def test_whitelist_and_rate_limit(self):
        with self.assertRaises(MarketDataError):
            self.client.get('/api/v3/account')
        with self.assertRaises(MarketDataError):
            self.client.get('/api/v1/private/order/create')
        limited = PublicClient(lambda url, t: (429, b''), min_interval=0, sleep=lambda s: None, clock=lambda: 100.0)
        with self.assertRaises(MarketDataError):
            limited.spot_time()
        with self.assertRaisesRegex(MarketDataError, 'ritmo'):
            limited.spot_time()


class ServiceAndResearchTests(Base):
    def test_service_missing_config_real_mode_and_separation(self):
        transport = FakeTransport(self.clock)
        service = MexcService(self.root, PublicClient(transport, min_interval=0, sleep=lambda s: None), clock=self.clock,
                              config_path=self.root / 'absent.json', autostart_thread=False)
        self.addCleanup(service.close)
        state = service.state()
        self.assertFalse(state['markets']['spot']['configured'])
        self.assertIn('virtual_capital', state['config_missing'])
        with self.assertRaisesRegex(RuleError, 'Modo real bloqueado'):
            service.control('futures', 'start_real')
        with self.assertRaises(RuleError):
            service.control('spot', 'start')
        configured = MexcService(self.root, PublicClient(transport, min_interval=0, sleep=lambda s: None), clock=self.clock,
                                 config_path=self.root / 'mexc-sim.local.json', autostart_thread=False)
        self.addCleanup(configured.close)
        self.clock.now = datetime.fromtimestamp(load('spot_klines_btc_1m.json')[-1][6] / 1000 + 1, timezone.utc)
        configured.control(None, 'observe')
        configured.tick()
        configured.control('spot', 'start')
        configured.order('spot', 'svc-order-000000001', dict(symbol='BTCUSDT', side='BUY', type='MARKET', quote_qty='20'))
        self.assertEqual(configured.state()['markets']['spot']['orders'][0]['status'], 'filled')
        self.assertFalse(configured.state()['markets']['futures']['session'])
        files = {p.relative_to(self.root).parts[0] for p in self.root.rglob('*') if p.is_file()}
        self.assertTrue(files <= {'mexc-sim.local.json', 'runtime', 'observation-data'}, files)
        self.assertTrue(all(p.parts[:2] == ('runtime', 'mexc') for p in (q.relative_to(self.root) for q in (self.root / 'runtime').rglob('*'))))
        done = configured.backup(self.root / 'backup-new')
        self.assertIn('spot', done)
        with self.assertRaises(RuleError):
            configured.backup(self.root / 'backup-new')

    def test_independent_dataset_seals_test_and_never_imports_stock_model(self):
        bars = [dict(open_time=r[0], open=r[1], high=r[2], low=r[3], close=r[4], volume=r[5]) for r in load('spot_klines_btc_1m.json')]
        rows = dataset(bars)
        self.assertEqual(len(rows), 500 - 15 - 5)
        report = evaluate(rows, minimum=100)
        self.assertIn('baselines', report)
        self.assertIn('timestamps_sha256', report['test_sealed'])
        self.assertFalse(report['contract']['stock_model_reused'])
        import subprocess
        probe = subprocess.run([sys.executable, '-B', '-c', 'import sys, mexc.service, mexc.research; '
                                'print(sorted(m for m in sys.modules if m.split(".")[0] in '
                                '{"research","neural_view","observation","integrated","multiasset","broker"}))'],
                               cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=60)
        self.assertEqual(probe.stdout.strip(), '[]', probe.stderr)


if __name__ == '__main__':
    unittest.main()
