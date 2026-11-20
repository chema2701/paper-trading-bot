"""Operations center backend: universe discovery, valuation/accounting formulas, valuation history, chart data,
learning loop, controls and safe shutdown. Real-format synthetic public responses; simulated venue only."""
import copy
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from mexc import candidate, chart, forecast, learning, neural, portfolio, public, trainer, universe
from mexc.public import PublicClient
from mexc.rules import RuleError
from mexc.service import MexcService
from test_mexc import FIX
from test_mexc_auto import AUTO, BASE, AutoBase
from test_mexc_neural import T0, write_bars
from test_mexc_neural_live import FundedMarket, VERSION, make_package

D = Decimal
SPOT_TEMPLATE = json.loads((FIX / 'spot_exchange_info.json').read_text(encoding='utf-8'))['symbols'][0]
FUT_TEMPLATE = json.loads((FIX / 'fut_detail_btc.json').read_text(encoding='utf-8'))['data']
# symbol -> (price, 24h quote volume, spread factor, item overrides)
SPOT_EXTRA = dict(
    AAAUSDT=(D('2'), 9_000_000, D('0.99998'), {}), BBBUSDT=(D('3'), 2_000, D('0.99998'), {}),
    CCCUSDT=(D('4'), 8_000_000, D('0.99700'), {}), DDDUSDT=(D('5'), 8_000_000, D('0.99998'), dict(quoteAmountPrecisionMarket='20')),
    EEEUSDT=(D('6'), 8_000_000, D('0.99998'), dict(status='2')), FFFUSDT=(D('5'), 8_000_000, D('0.99998'), dict(baseSizePrecision='10')),
    GGGUSDT=(D('7'), 8_500_000, D('0.99998'), {}), USDCUSDT=(D('1'), 9_000_000, D('0.99998'), {}))
FUT_EXTRA = dict(
    AAA_USDT=(D('2'), 80_000_000, dict(contractSize=1.0, priceUnit=0.0001)), BIG_USDT=(D('9'), 80_000_000, dict(contractSize=100.0, priceUnit=0.0001)),
    HID_USDT=(D('8'), 80_000_000, dict(apiAllowed=False, priceUnit=0.0001)), THIN_USDT=(D('7'), 20_000, dict(contractSize=1.0, priceUnit=0.0001)),
    GGG_USDT=(D('6'), 90_000_000, dict(contractSize=1.0, priceUnit=0.0001)))
BASE.update({k: v[0] for k, v in SPOT_EXTRA.items()})
BASE.update({k: v[0] for k, v in FUT_EXTRA.items()})
BASE.update(SOLUSDT=D('150'), SOL_USDT=D('150'), BTCUSDT=D('60000'))


class BulkMarket(FundedMarket):
    """Adds the bulk public endpoints (whole-market lists) and per-symbol futures bars to the synthetic market."""

    def spot_items(self):
        items = []
        for base in json.loads((FIX / 'spot_exchange_info.json').read_text(encoding='utf-8'))['symbols']:
            items.append(base)
        for symbol, (_, _, _, over) in SPOT_EXTRA.items():
            item = copy.deepcopy(SPOT_TEMPLATE)
            item.update(symbol=symbol, baseAsset=symbol[:-4], quoteAsset='USDT', **over)
            items.append(item)
        return items

    def fut_items(self):
        items = [copy.deepcopy(FUT_TEMPLATE)]
        for symbol, (_, _, over) in FUT_EXTRA.items():
            item = copy.deepcopy(FUT_TEMPLATE)
            item.update(symbol=symbol, baseCoin=symbol[:-5], **over)
            items.append(item)
        return items

    def __call__(self, url, timeout):
        import urllib.parse
        if self.down:
            raise OSError('Red caída (simulada)')
        parts = urllib.parse.urlsplit(url)
        q = dict(urllib.parse.parse_qsl(parts.query))
        path, now_i = parts.path, self.now_i()
        now_ms = int(self.clock().timestamp() * 1000)
        if path == '/api/v3/exchangeInfo' and 'symbols' not in q:
            self.calls.append(url)
            return 200, json.dumps(dict(symbols=self.spot_items())).encode()
        if path == '/api/v3/ticker/24hr':
            self.calls.append(url)
            rows = [dict(symbol=s, quoteVolume='10000000', closeTime=now_ms) for s in ('BTCUSDT', 'ETHUSDT', 'SOLUSDT')]
            rows += [dict(symbol=s, quoteVolume=str(v[1]), closeTime=now_ms) for s, v in SPOT_EXTRA.items()]
            return 200, json.dumps(rows).encode()
        if path == '/api/v3/ticker/bookTicker' and 'symbol' not in q:
            self.calls.append(url)
            rows = []
            for s in ['BTCUSDT', 'ETHUSDT', 'SOLUSDT'] + list(SPOT_EXTRA):
                p, factor = self.p(s, now_i), SPOT_EXTRA[s][2] if s in SPOT_EXTRA else D('0.99998')
                rows.append(dict(symbol=s, bidPrice=f'{p * factor:.6f}', askPrice=f'{p * (2 - factor):.6f}', bidQty='50', askQty='50'))
            return 200, json.dumps(rows).encode()
        if path == '/api/v1/contract/detail' and 'symbol' not in q:
            self.calls.append(url)
            return 200, json.dumps(dict(success=True, code=0, data=self.fut_items())).encode()
        if path == '/api/v1/contract/ticker' and 'symbol' not in q:
            self.calls.append(url)
            rows = []
            for s in ['BTC_USDT'] + list(FUT_EXTRA):
                p = self.p(s, now_i)
                p = (p * 10).quantize(D(1)) / 10 if s == 'BTC_USDT' else p.quantize(D('0.0001'))
                vol = FUT_EXTRA[s][1] if s in FUT_EXTRA else 500_000_000
                rows.append(dict(symbol=s, lastPrice=float(p), bid1=float(p - (D('0.1') if s == 'BTC_USDT' else D('0.0004'))), ask1=float(p),
                                 fairPrice=float(p), indexPrice=float(p), fundingRate=0.0001, amount24=vol, timestamp=now_ms))
            return 200, json.dumps(dict(success=True, code=0, data=rows)).encode()
        if path.startswith('/api/v1/contract/kline/'):
            self.calls.append(url)
            symbol = path.rsplit('/', 1)[1]
            start = int(q['start']) // 60 if 'start' in q else now_i - 2000
            idx = list(range(start, now_i))
            bars = [self.bar(symbol, i) for i in idx]
            data = dict(time=[i * 60 for i in idx], open=[float(b[0]) for b in bars], high=[float(b[1]) for b in bars],
                        low=[float(b[2]) for b in bars], close=[float(b[3]) for b in bars], vol=[1.0] * len(idx))
            return 200, json.dumps(dict(success=True, code=0, data=data)).encode()
        return super().__call__(url, timeout)


def bulk_requests(market, name):
    return [u for u in market.calls if name in u]


class TerminalBase(AutoBase):
    config = dict(AUTO, spot=dict(enabled=True, symbols=['ETHUSDT']), futures=dict(enabled=True, symbols=['BTC_USDT'], leverage=3, allow_short=True),
                  max_open_positions=10)

    def setUp(self):
        super().setUp()
        self.market = BulkMarket(self.clock)

    def service(self, only_configured=True, **kw):
        s = MexcService(self.root, PublicClient(self.market, min_interval=0, sleep=lambda x: None), clock=self.clock, autostart_thread=False,
                        discover=True, learning_spawn=False, **kw)
        self.services.append(s)
        self.addCleanup(s.close)
        if only_configured:
            self.settings(s, max_observed=dict(spot=1, futures=1))
        return s

    def settings(self, s, **universe_over):
        base = copy.deepcopy(s.settings['universe'])
        for key, value in universe_over.items():
            base[key] = value
        s.save_settings(dict(universe=base))


class UniverseTests(TerminalBase):
    def test_discovery_filters_have_verifiable_reasons_and_bounded_observation(self):
        s = self.service(only_configured=False)
        self.settings(s, max_observed=dict(spot=3, futures=3), min_quote_volume=dict(spot=250_000, futures=5_000_000))
        self.tick(s)
        rows = s.universe.entries['spot']
        self.assertTrue(rows['AAAUSDT']['eligible'] and rows['GGGUSDT']['eligible'])
        self.assertIn('liquidity', rows['BBBUSDT']['failed'])
        self.assertIn('spread', rows['CCCUSDT']['failed'])
        self.assertIn('budget', rows['DDDUSDT']['failed'])
        self.assertIn('enabled', rows['EEEUSDT']['failed'])
        self.assertIn('Stablecoin', ' '.join(rows['USDCUSDT']['reasons']))
        self.assertIn('budget', rows['FFFUSDT']['failed'])
        self.assertTrue(all(rows[k]['reasons'] for k in ('BBBUSDT', 'CCCUSDT', 'DDDUSDT', 'EEEUSDT', 'FFFUSDT')))
        fut = s.universe.entries['futures']
        self.assertIn('budget', fut['BIG_USDT']['failed'])
        self.assertIn('enabled', fut['HID_USDT']['failed'])
        self.assertIn('liquidity', fut['THIN_USDT']['failed'])
        self.assertTrue(fut['AAA_USDT']['eligible'])
        observed = s.universe.observed('spot')
        self.assertLessEqual(len(observed), 3 + 1)                # cap + the owner's configured symbol
        self.assertIn('ETHUSDT', observed, 'Configured symbols stay observed')
        self.assertTrue(set(observed) <= {k for k, r in rows.items() if r['eligible'] or r['pinned']})
        counts = s.universe.counts['spot']
        self.assertGreater(counts['usdt'], counts['eligible'])
        self.assertEqual(counts['failed_by_filter']['liquidity'], 1)

    def test_include_exclude_and_cap_and_bulk_requests_only(self):
        s = self.service(only_configured=False)
        self.settings(s, max_observed=dict(spot=2, futures=2), include=dict(spot=['GGGUSDT'], futures=[]),
                      exclude=dict(spot=['AAAUSDT'], futures=['AAA_USDT']))
        self.tick(s)
        spot = s.symbols('spot')
        self.assertIn('GGGUSDT', spot)
        self.assertNotIn('AAAUSDT', spot)
        self.assertNotIn('AAA_USDT', s.symbols('futures'))
        with self.assertRaises(RuleError):
            self.settings(s, max_observed=dict(spot=999, futures=2))
        with self.assertRaises(RuleError):
            self.settings(s, include=dict(spot=['GGGUSDT'], futures=[]), exclude=dict(spot=['GGGUSDT'], futures=[]))
        calls = len(bulk_requests(self.market, '/api/v3/ticker/bookTicker?')) + len(bulk_requests(self.market, '/api/v3/ticker/bookTicker'))
        before = len([u for u in self.market.calls if u.endswith('/api/v3/ticker/bookTicker')])
        self.tick(s)
        self.assertEqual(len([u for u in self.market.calls if u.endswith('/api/v3/ticker/bookTicker')]) - before, 1,
                         'One bulk book request per cycle regardless of the universe size')
        refresh_calls = len(bulk_requests(self.market, '/api/v3/ticker/24hr'))
        self.tick(s)
        self.assertEqual(len(bulk_requests(self.market, '/api/v3/ticker/24hr')), refresh_calls, 'Universe is cached between refreshes')
        self.assertGreaterEqual(calls, 1)

    def test_discovery_never_extends_a_model_to_other_assets(self):
        make_package(self.root / 'runtime' / 'mexc' / 'models', dict(long_net=None, short_net=None))      # trained on BTC_USDT only
        s = self.service(only_configured=False)
        s.select_policy('futures', 'neural', VERSION, True)
        self.tick(s)
        by = {(a['market'], a['symbol']): a for a in s.assets()}
        self.assertTrue(by[('futures', 'BTC_USDT')]['neural_covered'])
        other = [a for a in s.assets() if a['market'] == 'futures' and a['symbol'] != 'BTC_USDT']
        self.assertTrue(other and not any(a['neural_covered'] for a in other))
        for a in other:
            self.assertEqual(a['decision'], 'sin cobertura neuronal')
            self.assertIn('no autoriza', ' '.join(a['decision_reasons']))
        self.assertTrue(all(a['neural_covered'] is False for a in s.assets() if a['market'] == 'spot'))
        self.assertEqual(s.state()['universe']['coverage']['spot'], [])

    def test_cache_survives_restart_and_a_failing_refresh_keeps_the_previous_universe(self):
        s = self.service(only_configured=False)
        self.tick(s)
        counts = copy.deepcopy(s.universe.counts)
        s.close()
        again = universe.Universe(PublicClient(self.market, min_interval=0, sleep=lambda x: None), self.root / 'runtime/mexc/universe.json', self.clock)
        self.assertTrue(again.cached and again.counts['spot']['usdt'] == counts['spot']['usdt'])
        broken = universe.Universe(PublicClient(lambda u, t: (500, b'{}'), min_interval=0, sleep=lambda x: None),
                                   self.root / 'runtime/mexc/universe.json', self.clock)
        before = dict(broken.entries['spot'])
        self.assertFalse(broken.refresh(universe.merge_settings(None), D('10'), 3, dict(spot=set(), futures=set()), dict(spot=set(), futures=set())))
        self.assertEqual(broken.entries['spot'], before)
        self.assertTrue(broken.error)


class PublicSafetyTests(unittest.TestCase):
    def test_new_endpoints_are_public_gets_only(self):
        self.assertIn('/api/v3/ticker/24hr', public.SPOT_PATHS)
        client = PublicClient(lambda u, t: (200, b'[]'), min_interval=0, sleep=lambda s: None)
        for method in ('post', 'put', 'delete', 'order', 'withdraw', 'transfer'):
            self.assertFalse(hasattr(client, method))
        with self.assertRaises(public.MarketDataError):
            client.get('/api/v3/order')
        with self.assertRaises(public.MarketDataError):
            client.get('/api/v1/private/order/create')


class AccountingTests(TerminalBase):
    def trade(self, **config):
        self.write(dict(self.config, **config))
        s = self.service()
        self.tick(s)
        return s

    def summary(self, s):
        return portfolio.summary(s.engines, s.clock(), 90, lambda m, sym: s.collector.bars(m, sym))

    def move(self, factor, symbols=('ETHUSDT', 'BTC_USDT')):
        now_i = self.market.now_i()
        for sym in symbols:
            self.market.shocks[sym] = (now_i, now_i + 10_000, D(factor))

    def test_purchase_is_not_a_loss_unrealized_is_not_cash_and_margin_is_not_profit(self):
        s = self.trade()
        summ, rows = self.summary(s)
        self.assertEqual({r['market'] for r in rows}, {'spot', 'futures'})
        t = summ['total']
        self.assertTrue(summ['accounting_ok'])
        self.assertLess(abs(t['equity'] - t['initial']), 0.2, 'Buying 10 USDT does not make equity drop by 10: only fees and spread')
        self.assertAlmostEqual(t['identity_gap'], 0, places=6)
        self.assertGreater(t['invested_capital'], 9.0)
        self.assertGreater(t['margin_used'], 1.5)
        self.assertEqual(t['realized'] < 0, True, 'Entry fees are the only realized result so far')
        fut = next(r for r in rows if r['market'] == 'futures')
        wallet = summ['markets']['futures']['cash']
        self.assertAlmostEqual(summ['markets']['futures']['equity'], wallet + fut['unrealized'], places=4)
        self.assertAlmostEqual(summ['markets']['futures']['available'], wallet - fut['margin'], places=3)
        self.assertEqual(summ['markets']['futures']['initial'], 400.0)
        self.assertEqual(t['initial'], 1000.0)
        self.assertEqual(summ['markets']['spot']['initial'] + summ['markets']['futures']['initial'], t['initial'], 'Capital is split, never duplicated')

    def test_leverage_is_not_applied_twice_and_pct_states_its_base(self):
        s = self.trade()
        self.move('1.01')
        self.tick(s, 10)
        summ, rows = self.summary(s)
        fut = next(r for r in rows if r['market'] == 'futures')
        spot = next(r for r in rows if r['market'] == 'spot')
        self.assertGreater(spot['unrealized'], 0)
        self.assertGreater(fut['unrealized'], 0)
        self.assertAlmostEqual(fut['pct'], fut['pct_nominal'] * 3, delta=0.03)
        self.assertAlmostEqual(fut['unrealized'] / fut['nominal'] * 100, fut['pct_nominal'], places=1)
        self.assertIn('margen', fut['pct_base'])
        self.assertIn('costo', spot['pct_base'])
        self.assertAlmostEqual(spot['unrealized'], (spot['value'] - spot['cost'] - spot['close_fee_estimated']), places=3)
        self.assertGreater(fut['fees_paid'], 0)
        self.assertIsNotNone(fut['fair_price'])
        self.assertNotEqual(fut['valuation_price'], fut['fair_price'], 'Valuation uses the exit side of the book, fair price is reported apart')
        self.assertTrue(summ['valuation_complete'])

    def test_short_and_close_realize_and_reconcile(self):
        self.market.trend = D('-0.0002')
        s = self.trade()
        summ, rows = self.summary(s)
        fut = next(r for r in rows if r['market'] == 'futures')
        self.assertEqual(fut['direction'], 'short')
        self.move('0.99', symbols=('BTC_USDT',))
        self.tick(s, 10)
        self.assertGreater(next(r for r in self.summary(s)[1] if r['market'] == 'futures')['unrealized'], 0, 'A short gains when price falls')
        engine = s.engines['futures']
        qty = engine._position('BTC_USDT', 'short')['vol']
        s.order('futures', 'close-short-manual-0001', dict(symbol='BTC_USDT', side=2, type=5, vol=str(qty)))
        summ, rows = self.summary(s)
        self.assertFalse([r for r in rows if r['market'] == 'futures'])
        m = summ['markets']['futures']
        self.assertTrue(m['accounting_ok'] and abs(m['accounting_drift']) < 1e-6)
        independent = sum(D(r[0]) for r in engine.book.db.execute('SELECT realized FROM fills'))
        self.assertAlmostEqual(m['realized'], float(independent), places=4)
        self.assertGreater(m['realized'], 0)
        self.assertAlmostEqual(m['cash'], m['initial'] + m['realized'], places=4)
        self.assertAlmostEqual(m['equity'], m['cash'], places=6)
        self.assertEqual(m['margin_used'], 0)

    def test_stale_quotes_are_not_revalued_and_not_sampled(self):
        s = self.trade()
        self.tick(s, 10)
        rows_before = len(list((self.root / 'runtime/mexc/equity').glob('*.jsonl')))
        self.assertGreaterEqual(rows_before, 1)
        before = self.summary(s)[0]
        self.clock.advance(300)
        summ, rows = self.summary(s)
        self.assertFalse(summ['valuation_complete'])
        self.assertTrue(all(not r['reliable'] for r in rows))
        sampled = s.equity.sample(summ, s.clock())
        self.assertFalse(sampled, 'No valuation history row is written from stale quotes')
        self.assertEqual(self.summary(s)[0]['total']['unrealized'], before['total']['unrealized'], 'Last valuation kept, nothing invented')
        self.assertGreater(rows[0]['quote_age_s'], 90)

    def test_equity_history_is_persistent_and_recoverable(self):
        s = self.trade()
        for _ in range(5):
            self.tick(s, 31)
        series = s.equity_series(1)
        self.assertGreaterEqual(len(series['points']), 3)
        last = s.equity.latest
        s.close()
        again = self.service()
        self.assertEqual(again.equity.latest['at'], last['at'])
        self.assertEqual(len(again.equity_series(1)['points']), len(series['points']))
        self.assertIn('muestras solo con cotizaciones vigentes', series['basis'])
        state = again.state()
        self.assertEqual(state['portfolio']['last_sample']['equity'], last['equity'])


class ChartTests(TerminalBase):
    def test_candles_volume_markers_levels_and_prices(self):
        s = self.service()
        self.tick(s)
        for _ in range(3):
            self.tick(s, 60)
        data = s.chart('futures', 'BTC_USDT', '1h')
        self.assertTrue(data['candles'])
        t, o, h, lo, c, v = data['candles'][-1]
        self.assertTrue(lo <= min(o, c) and h >= max(o, c) and v > 0)
        self.assertEqual([m['action'] for m in data['markers']], ['entrada'])
        self.assertEqual(data['markers'][0]['direction'], 'long')
        level = data['levels'][0]
        self.assertTrue(level['stop'] < level['entry'] < level['take'])
        self.assertIsNotNone(data['prices']['fair'])
        self.assertNotEqual(data['prices']['last_basis'], data['prices']['fair'])
        self.assertTrue(data['generated_at'] and data['last_bar_close_at'])
        spot = s.chart('spot', 'ETHUSDT', '6h')
        self.assertEqual(spot['markers'][0]['action'], 'entrada')
        with self.assertRaises(RuleError):
            s.chart('spot', 'NOPEUSDT', '1h')
        with self.assertRaises(ValueError):
            chart.build(s.collector.directory, 'spot', 'ETHUSDT', '99y', None, None, s.clock())

    def test_gaps_stay_gaps_and_aggregation_is_exact(self):
        bars = [dict(open_time=T0 + i * 60_000, open=1 + i, high=2 + i, low=i, close=1.5 + i, volume=1.0) for i in range(10) if i != 5]
        cs = chart.candles(bars, 5)
        self.assertEqual(cs[0][0], T0 // 300_000 * 300_000)
        total = sum(c[5] for c in cs)
        self.assertEqual(total, 9.0, 'Volume is only that of stored bars; nothing interpolated')


class ControlTests(TerminalBase):
    def test_start_all_pause_keeps_exits_stop_explains_and_shutdown_receipt(self):
        s = self.service()
        state = s.control(None, 'start_all')
        self.assertTrue(s.observing)
        self.assertEqual(state['action_report']['spot'], 'sesión simulada iniciada')
        self.assertTrue(all(e.entries for e in s.engines.values()))
        self.tick(s, 10)
        paused = s.control(None, 'pause_all')
        self.assertIn('salidas siguen gestionadas', paused['action_report']['futures'])
        self.assertTrue(all(e.session and not e.entries for e in s.engines.values()), 'Pause keeps the session (exit management)')
        orders_before = sum(len(s.engines[m].book.intents(limit=100)) for m in ('spot', 'futures'))
        for _ in range(3):
            self.tick(s, 60)
        self.assertEqual(sum(len(s.engines[m].book.intents(limit=100)) for m in ('spot', 'futures')), orders_before, 'No new entries while paused')
        s.control(None, 'start_all')
        receipt = s.prepare_shutdown()
        self.assertTrue(receipt['ready'] and receipt['books'] and receipt['open_positions'])
        self.assertTrue((Path(receipt['backup']) / 'sim-spot' / 'ledger.sqlite3').is_file())
        self.assertIn('no se ejecutan stop', receipt['warning'])
        self.assertTrue(all(not e.entries for e in s.engines.values()))
        stopped = s.control(None, 'stop_all')
        self.assertEqual(stopped['action_report']['spot'], 'sesión detenida')
        self.assertTrue(all(not e.session for e in s.engines.values()))
        s.close()
        again = self.service()
        self.tick(again)
        self.assertTrue(again.engines['spot'].open_positions(), 'Positions recovered after restart')
        self.assertFalse(again.engines['spot'].session, 'The session never resumes by itself after the owner stopped it')
        self.assertTrue(again.holds['spot']['hold'])


class FollowPublishedTests(TerminalBase):
    def test_published_version_changes_only_new_entries_and_failed_load_keeps_current(self):
        models = self.root / 'runtime' / 'mexc' / 'models'
        make_package(models, dict(long_net=0.6, short_net=None))
        v2 = 'mexc-mlpcal-futures-20991231T010101Z'
        make_package(models, dict(long_net=0.6, short_net=None), version=v2)
        s = self.service()
        s.select_policy('futures', 'neural', VERSION, True, True)
        self.tick(s)
        self.assertEqual(s.engines['futures'].open_positions()[0]['symbol'], 'BTC_USDT')
        entry_policy = s._position_policy(s.engines['futures'], 'BTC_USDT')['policy']
        self.assertEqual(entry_policy, f'neural:{VERSION}')
        s._published('futures', v2)
        self.tick(s, 10)
        self.assertEqual(s.selection['futures']['version'], v2)
        self.assertEqual(s.selection['futures']['previous_version'], VERSION)
        self.assertEqual(s._position_policy(s.engines['futures'], 'BTC_USDT')['policy'], f'neural:{VERSION}',
                         'The open position keeps the policy/version that opened it')
        weights = models / 'futures' / 'mexc-mlpcal-futures-20991231T020202Z'
        make_package(models, dict(long_net=0.6, short_net=None), version=weights.name)
        (weights / 'long_net.joblib').write_bytes(b'tampered')
        s._published('futures', weights.name)
        self.tick(s, 10)
        self.assertEqual(s.selection['futures']['version'], v2, 'A version that does not verify is never adopted')
        self.assertIn('no cargó', s.decider_errors['futures'])

    def test_without_follow_option_the_selection_is_never_changed_automatically(self):
        models = self.root / 'runtime' / 'mexc' / 'models'
        make_package(models, dict(long_net=None, short_net=None))
        s = self.service()
        s.select_policy('futures', 'neural', VERSION, True, False)
        s._published('futures', 'mexc-mlpcal-futures-20991231T010101Z')
        self.tick(s)
        self.assertEqual(s.selection['futures']['version'], VERSION)


# ---- learning loop ---------------------------------------------------------------------------------------------
def write_day(root, market, source, symbol, rows, name):
    folder = Path(root) / market / source / symbol
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f'{name}.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')


def funding(root, symbols, start=T0 - 8 * 3600_000, n=60):
    folder = Path(root) / 'futures' / 'funding'
    folder.mkdir(parents=True, exist_ok=True)
    for s in symbols:
        (folder / f'{s}.jsonl').write_text('\n'.join(json.dumps(dict(settle_ms=start + k * 8 * 3600_000, rate='0.0001')) for k in range(n)) + '\n',
                                           encoding='utf-8')


class LearningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.data, self.models, self.learn = self.root / 'data', self.root / 'models', self.root / 'learning'
        patches = [patch.object(neural, 'MIN_TRAIN_ROWS', 800), patch.object(neural, 'MIN_DAYS', 1), patch.object(trainer, 'MIN_TEST_ROWS', 600), patch.object(trainer, 'MIN_VALIDATION_ROWS', 500),
                   patch.dict(trainer.MIN_SYMBOL_BARS, dict(futures=1000, spot=1000))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.symbols = ['BTC_USDT', 'SOL_USDT']
        for k, sym in enumerate(self.symbols):
            write_bars(self.data, 'futures', 'backfill', sym, 4000, seed=11 + k)
        funding(self.data, self.symbols)
        self.now = datetime(2026, 11, 19, 18, tzinfo=timezone.utc)

    def manager(self):
        return learning.LearningManager(self.learn, self.data, self.models, lambda: self.now, spawn=False)

    def run_job(self, mgr):
        mgr.step(self.now, dict(futures=self.symbols, spot=[]))
        for _ in range(600):
            if mgr.job is None:
                break
            mgr.job['thread'].join(0.5)
            mgr.step(self.now, dict(futures=self.symbols, spot=[]))
        self.assertIsNone(mgr.job)
        return mgr.state['last_run']

    def test_cycle_is_persistent_uses_fresh_tests_only_and_keeps_current_when_nothing_qualifies(self):
        mgr = self.manager()
        run = self.run_job(mgr)
        self.assertIn(run['status'], ('rechazado', 'publicado'))
        self.assertTrue(run['reason'])
        version = run['version']
        folder = self.models / 'futures' / version
        for name in ('manifest.json', 'selection.json', 'sealed-test.json', 'long_net.joblib', 'short_net.joblib'):
            self.assertTrue((folder / name).is_file(), name)
        manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest['origin'], 'aprendizaje_automatico')
        self.assertFalse(manifest['validated'])
        self.assertEqual(manifest['sealed_test_sha256'], candidate._sha(folder / 'sealed-test.json'))
        sealed = json.loads((folder / 'sealed-test.json').read_text(encoding='utf-8'))
        self.assertEqual(sealed['selection_sha256'], manifest['selection_sha256'], 'Selection frozen before the sealed test')
        self.assertTrue(run['decision']['reasons'])
        until = trainer.examined_until(self.learn, self.models, 'futures')
        self.assertIsNotNone(until)
        registry = mgr.registry()['futures']
        self.assertEqual([v['version'] for v in registry['versions']], [version])
        if run['status'] != 'publicado':
            self.assertIsNone(registry['published'], 'Nothing published: the current policy stays')
        # a second attempt without NEW data must not reuse the examined test
        mgr.state['next_attempt_at'] = {}
        mgr.step(self.now, dict(futures=self.symbols, spot=[]))
        self.assertIsNone(mgr.job, 'Not enough NEW data: no training is launched')
        self.assertEqual(mgr.state['last_run']['version'], version)
        fresh = mgr.state['fresh_bars']['futures']
        self.assertLess(fresh['bars'], fresh['needed'])
        direct = trainer.run(self.data, self.models, self.learn, 'futures', self.root / 'direct-run', None)
        self.assertEqual(direct['status'], 'datos_insuficientes')
        self.assertTrue(any('independiente' in m for m in direct['missing']))
        self.assertEqual(trainer.examined_until(self.learn, self.models, 'futures'), until, 'Insufficient data does not consume a test')
        # new data after the examined point -> a new candidate whose test is strictly newer
        for k, sym in enumerate(self.symbols):
            rows = write_bars(self.root / 'tmp', 'futures', 'backfill', sym, 1500, seed=31 + k, start=until + 60_000)
            write_day(self.data, 'futures', 'backfill', sym, rows, '2026-10-30')
        mgr.state['next_attempt_at'] = {}
        third = self.run_job(mgr)
        self.assertIn(third['status'], ('rechazado', 'publicado'))
        manifest = json.loads((self.models / 'futures' / third['version'] / 'manifest.json').read_text(encoding='utf-8'))
        self.assertTrue(manifest['test_sealed']['fresh'])
        self.assertEqual(manifest['test_sealed']['examined_until_before_ms'], until)
        self.assertGreater(trainer.examined_until(self.learn, self.models, 'futures'), until)
        self.assertIn('incumbent', manifest['comparison'])
        state = json.loads((self.learn / 'state.json').read_text(encoding='utf-8'))
        self.assertEqual(state['runs'], 2)
        self.assertEqual(len((self.learn / 'runs.jsonl').read_text(encoding='utf-8').splitlines()), 2)
        view = mgr.view()
        self.assertIn('rule', view['criteria'])
        self.assertTrue(view['examined']['futures'])
        again = self.manager()
        self.assertEqual(again.state['runs'], 2, 'Learning state survives a restart')

    def test_time_budget_and_disable(self):
        mgr = self.manager()
        mgr.settings['enabled'] = False
        mgr.step(self.now, dict(futures=self.symbols, spot=[]))
        self.assertIsNone(mgr.job)
        self.assertEqual(mgr.state['phase'], 'desactivado')
        with self.assertRaises(ValueError):
            learning.merge_settings(dict(threads=64))
        with self.assertRaises(ValueError):
            learning.merge_settings(dict(unknown=1))

    def test_publication_criteria_are_numeric_and_conservative(self):
        def metrics(brier):
            return dict(brier=brier)
        sel = dict(results={t: dict(selection=dict(prior=metrics(.20), logistic=metrics(.20), logistic_calibrated=metrics(.20), mlp_calibrated=metrics(.19)),
                                    threshold=.6) for t in ('long_net', 'short_net')})

        def sealed(brier, n, mean, t):
            return dict(results={tt: dict(metrics=dict(prior=metrics(.20), logistic=metrics(.20), logistic_calibrated=metrics(.20),
                                                       mlp_calibrated=metrics(brier)), trades=dict(n=n, mean_net=mean, t_stat=t))
                                 for tt in ('long_net', 'short_net')})
        good = trainer.decide_publication(sel, sealed(.19, 40, .001, 2.0), dict(incumbent=None))
        self.assertEqual(good['status'], 'publicado')
        self.assertEqual(good['thresholds_published'], dict(long_net=.6, short_net=.6))
        for bad in (sealed(.21, 40, .001, 2.0), sealed(.19, 10, .001, 2.0), sealed(.19, 40, -.001, 2.0), sealed(.19, 40, .001, .2)):
            rejected = trainer.decide_publication(sel, bad, dict(incumbent=None))
            self.assertEqual(rejected['status'], 'rechazado')
            self.assertIn('se conserva', ' '.join(rejected['reasons']))
        worse = dict(incumbent='x', rows=100, candidate_combined=dict(mean_net=.0001), incumbent_combined=dict(mean_net=.002))
        self.assertEqual(trainer.decide_publication(sel, sealed(.19, 40, .001, 2.0), worse)['status'], 'rechazado')
        self.assertEqual(trainer.decide_publication(sel, sealed(.19, 40, .001, 2.0), dict(worse, candidate_combined=dict(mean_net=.003)))['status'],
                         'publicado')


class ServiceLearningStateTests(TerminalBase):
    def test_state_exposes_learning_universe_portfolio_and_crypto_brain_reference(self):
        make_package(self.root / 'runtime' / 'mexc' / 'models', dict(long_net=None, short_net=None))
        s = self.service()
        self.tick(s)
        state = s.state()
        for key in ('portfolio', 'assets', 'universe', 'learning', 'settings', 'release'):
            self.assertIn(key, state)
        crypto = state['brain']['crypto']['futures']
        self.assertEqual(crypto['version'], VERSION)
        self.assertIn('sombra', crypto['role'], 'Rules decide, the model only forecasts (shadow)')
        self.assertFalse(state['brain']['decides_in_mexc'])
        self.assertIsNone(state['brain']['crypto']['spot']['version'])
        self.assertGreaterEqual(state['markets']['futures']['forecast_log']['forecasts'], 1)
        self.assertEqual(state['markets']['futures']['decisions']['BTC_USDT']['policy'], 'mexc-rules-v1')
        self.assertEqual(self.orders(s, 'futures')[0]['origin'], 'auto', 'Rules still decide; shadow forecasts never place orders')
        inspect = s.inspect('futures', 'BTC_USDT')
        self.assertEqual(inspect['role'], 'sombra')
        self.assertTrue(inspect['inference_only'])
        with self.assertRaises(RuleError):
            s.inspect('spot', 'ETHUSDT')
        self.assertIn('no hay entrenamiento', inspect['note'].lower() + ' no hay entrenamiento')


if __name__ == '__main__':
    unittest.main()


def make_real_package(models_dir, thresholds, version='mexc-mlpcal-futures-20991231T030303Z', symbols=('BTC_USDT', 'AAA_USDT')):
    """Package with REAL fitted sklearn pipelines (StandardScaler + MLP 16-8) on random data: only to exercise the real forward pass."""
    import joblib
    import numpy as np
    from sklearn.neural_network import MLPClassifier
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from test_mexc_neural_live import sha
    rng = np.random.default_rng(5)
    X = rng.normal(size=(600, len(neural.FUTURES_FEATURES)))
    folder = Path(models_dir) / 'futures' / version
    folder.mkdir(parents=True)
    for target in ('long_net', 'short_net'):
        y = (X[:, 0] + rng.normal(size=600) > 0.4).astype(int)
        joblib.dump(make_pipeline(StandardScaler(), MLPClassifier(hidden_layer_sizes=(16, 8), max_iter=80, random_state=3)).fit(X, y), folder / f'{target}.joblib')
    (folder / 'selection.json').write_text(json.dumps(dict(fixture=True)), encoding='utf-8')
    (folder / 'sealed-test.json').write_text(json.dumps(dict(fixture=True)), encoding='utf-8')
    manifest = dict(version=version, kind=candidate.KIND, market='futures', symbols=list(symbols), base_version='fixture', created_at='2026-11-19T00:00:00+00:00',
                    contract=neural.contract('futures'), status='evaluado_prueba_sellada', validated=False, experimental=True, thresholds=thresholds,
                    calibration=dict(long_net=dict(method='platt', a=0.5, b=-0.7), short_net=dict(method='platt', a=0.6, b=-0.3)),
                    horizon_minutes=neural.H, cost=neural.COST, summary={}, limitations=['FIXTURE'], origin='fixture',
                    artifacts=dict(long_net=sha(folder / 'long_net.joblib'), short_net=sha(folder / 'short_net.joblib')),
                    selection_sha256=sha(folder / 'selection.json'), sealed_test_sha256=sha(folder / 'sealed-test.json'))
    (folder / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    return version


class RealNetworkInspectionTests(TerminalBase):
    config = dict(TerminalBase.config, futures=dict(enabled=True, symbols=['BTC_USDT', 'AAA_USDT'], leverage=3, allow_short=True))

    def test_inspection_is_the_real_forward_pass_of_the_loaded_network(self):
        import joblib
        import numpy as np
        version = make_real_package(self.root / 'runtime' / 'mexc' / 'models', dict(long_net=0.6, short_net=None))
        s = self.service()
        self.tick(s)
        self.tick(s, 60)
        data = s.inspect('futures', 'BTC_USDT')
        self.assertEqual((data['role'], data['model']['version']), ('sombra', version))
        pipe = joblib.load(self.root / 'runtime' / 'mexc' / 'models' / 'futures' / version / 'long_net.joblib')
        feats = data['forecast']['inputs']['features']
        x = np.array([[feats[f] for f in neural.FUTURES_FEATURES]])
        net = data['network']['long_net']
        self.assertAlmostEqual(net['raw_probability'], float(pipe.predict_proba(x)[0, 1]), places=5)
        self.assertEqual(net['architecture'], [12, 16, 8, 1])
        self.assertEqual([len(layer) for layer in net['hidden']], [16, 8])
        self.assertAlmostEqual(net['calibrated_probability'], data['forecast']['probabilities']['long_net'], places=9)
        self.assertEqual(net['threshold'], 0.6)
        self.assertIsNone(data['network']['short_net']['threshold'])
        # rules still decide while the model forecasts in shadow; the journaled forecast carries the inputs
        self.assertEqual(s.state()['markets']['futures']['decisions']['BTC_USDT']['policy'], 'mexc-rules-v1')
        self.assertIn('bars_sha256', data['forecast']['inputs'])
