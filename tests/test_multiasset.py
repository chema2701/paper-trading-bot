"""Offline acceptance tests. No credentials, sockets, active files or subprocess bots."""
import copy
import io
import json
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from contextlib import redirect_stdout, redirect_stderr
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from broker.alpaca_paper import Config, PaperError, UncertainResponse, APIError, number, order_payload
from execution.accounting_lock import contexto_datos
from execution.alpaca_ledger import PaperLedger
from multiasset.engine import Engine, analyze, protection_issues
from multiasset.ledger import Ledger, migrate_copy, database
from multiasset.provider import Provider, Transport, Throttle, validate_entry, eastern_day
from multiasset.settings import Settings, example, RULES
from multiasset.strategy import rank
from multiasset.__main__ import main as cli

ACCOUNT = '00000000-0000-4000-8000-000000000001'
NOW = datetime(2026, 11, 5, 16, tzinfo=timezone.utc)


def settings(**limits):
    data = example()
    data.update(environment='synthetic', reviewed=True)
    data['limits'] = dict(total_capital=10000, per_trade=1000, max_positions=2,
                          max_exposure=.8, daily_loss=500, stop_loss=.05, take_profit=.10)
    data['limits'].update(limits)
    return Settings.parse(data)


class FakeProvider:
    synthetic = True

    def __init__(self, config):
        self.config = config
        self.now = NOW
        self.open = True
        self.cash = Decimal('100000')
        self.previous = Decimal('100000')
        self.mark = Decimal('100')
        self.quantities = {}
        self.orders = {}
        self.fills = []
        self.posts = []
        self.behavior = 'filled'
        self.disconnected = False
        self.extra_orders = []
        self.asset_missing = set()
        self.stale = False
        self.downtrend = False
        self.quote_spread = False
        self.before_submit = None
        self.checked_outbox = False

    def account(self):
        if self.disconnected:
            raise UncertainResponse('Desconexión sintética')
        value = sum((q * self.mark for q in self.quantities.values()), Decimal(0))
        return dict(id=ACCOUNT, status='ACTIVE', currency='USD', cash=str(self.cash), equity=str(self.cash+value),
                    last_equity=str(self.previous), long_market_value=str(value), short_market_value='0',
                    trading_blocked=False, account_blocked=False, trade_suspended_by_user=False)

    def clock(self):
        return dict(timestamp=self.now.isoformat(), is_open=self.open,
                    next_close='2026-11-05T21:00:00Z', next_open='2026-11-06T14:30:00Z')

    def snapshot(self):
        return dict(account=self.account(), clock=self.clock(), positions=[dict(symbol=s, qty=str(q),
                    qty_available=str(q), side='long', asset_class='us_equity', market_value=str(q*self.mark))
                    for s, q in self.quantities.items() if q],
                    open_orders=[copy.deepcopy(o) for o in self.orders.values() if o['status'] not in {'filled', 'canceled', 'expired', 'rejected'}] + self.extra_orders)

    def market(self, at=None, clock=None):
        self.account()
        days = []
        current = date(2025, 10, 1)
        while current < date(2026, 11, 5):
            if current.weekday() < 5:
                days.append(current.isoformat())
            current += timedelta(days=1)
        return dict(clock=self.clock(), session='2026-11-05', last_complete=days[-1], sessions=days,
                    observed_at=self.now.isoformat(), source='SYNTHETIC')

    def assets(self):
        return {s: dict(symbol=s, tradable=True, status='active', exchange='NASDAQ', **{'class': 'us_equity'})
                for s in example()['universe'] if s not in self.asset_missing}

    def data(self, symbols, market):
        days = market['sessions'][-240:]
        bars = {s: [dict(t=d+'T05:00:00Z', c=(150-i*.2 if self.downtrend else 52+i*.2), v=1000000)
                    for i, d in enumerate(days)] for s in symbols}
        return bars, {s: self.quote(s) for s in symbols}

    def quote(self, symbol):
        return dict(t=(self.now - timedelta(minutes=10) if self.stale else self.now).isoformat(),
                    bp=99.99, ap=110 if self.quote_spread else 100, bs=100, **{'as': 100})

    def find(self, cid):
        self.account()
        order = self.orders.get(cid)
        if order is None:
            return None
        result = copy.deepcopy(order)
        if order.get('order_class') == 'bracket':
            result['legs'] = [copy.deepcopy(self.orders[cid + '-tp']), copy.deepcopy(self.orders[cid + '-sl'])]
        return result

    def order(self, bid):
        return copy.deepcopy(next(o for o in self.orders.values() if o['id'] == bid))

    def activities(self):
        return copy.deepcopy(self.fills)

    def fill(self, cid, qty, price, status='filled'):
        order = self.orders[cid]
        oldqty = number(order['filled_qty'])
        oldprice = number(order['filled_avg_price'] or 0)
        q, p = number(qty), number(price)
        order.update(filled_qty=str(oldqty+q), filled_avg_price=str((oldqty*oldprice+q*p)/(oldqty+q)), status=status)
        symbol = order['symbol']
        sign = 1 if order['side'] == 'buy' else -1
        self.cash -= sign*q*p
        self.quantities[symbol] = self.quantities.get(symbol, Decimal(0)) + sign*q
        self.fills.append(dict(id='fill-'+str(len(self.fills)), activity_type='FILL', order_id=order['id'],
                               symbol=symbol, side=order['side'], qty=str(q), price=str(p),
                               transaction_time=(NOW + timedelta(seconds=len(self.fills))).isoformat()))
        if order.get('order_class') == 'bracket' and status == 'filled':
            for kind in ['-tp', '-sl']:
                self.orders[cid + kind]['status'] = 'new'
        if order['side'] == 'sell' and status == 'filled':
            sibling = cid[:-3] + ('-sl' if cid.endswith('-tp') else '-tp')
            self.orders[sibling]['status'] = 'canceled'

    def submit(self, payload, guard=None):
        if self.before_submit:
            self.before_submit()
        if guard:
            guard()
        validate_entry(payload)
        # Persisted marker, exclusive cycle and CLOSED SQLite transaction before POST.
        with closing(sqlite3.connect(database(self.config))) as c:
            status = c.execute('SELECT status FROM ma_orders WHERE client_order_id=?', (payload['client_order_id'],)).fetchone()[0]
            assert status == 'submitting'
            c.execute('BEGIN IMMEDIATE')
            c.rollback()
            self.checked_outbox = True
        self.posts.append(copy.deepcopy(payload))
        if self.behavior == 'timeout_before':
            raise UncertainResponse('Timeout sintético antes de recepción')
        cid = payload['client_order_id']
        self.orders[cid] = dict(payload, id='order-'+str(len(self.posts)), status='accepted', filled_qty='0', filled_avg_price=None)
        for suffix, kind, field, price in [('-tp', 'limit', 'limit_price', payload['take_profit']['limit_price']),
                                         ('-sl', 'stop', 'stop_price', payload['stop_loss']['stop_price'])]:
            self.orders[cid+suffix] = dict(id=self.orders[cid]['id']+suffix, client_order_id=cid+suffix,
                symbol=payload['symbol'], side='sell', qty=payload['qty'], type=kind, time_in_force='gtc',
                extended_hours=False, status='held', filled_qty='0', filled_avg_price=None, **{field: price})
        if self.behavior in {'filled', 'timeout_after_fill'}:
            self.fill(cid, payload['qty'], '100')
        elif self.behavior == 'partial':
            self.fill(cid, '1', '100', 'partially_filled')
        elif self.behavior == 'rejected':
            self.orders[cid]['status'] = 'rejected'
            self.orders[cid+'-tp']['status'] = 'canceled'
            self.orders[cid+'-sl']['status'] = 'canceled'
        if self.behavior in {'timeout_after', 'timeout_after_fill'}:
            raise UncertainResponse('Respuesta perdida después de recepción')
        return self.find(cid)


class MultiassetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = Config(ACCOUNT, root=self.root)
        self.provider = FakeProvider(self.config)
        # The analysis clock is now sampled after GETs, including CLI tests.
        time_patch = patch('multiasset.engine.datetime')
        self.analysis_datetime = time_patch.start()
        self.analysis_datetime.now.side_effect = lambda _: self.provider.now
        self.addCleanup(time_patch.stop)
        self.engines = []
        old = PaperLedger(self.config)
        with contexto_datos(old.path.parent):
            old.bind(self.provider.snapshot())
        self.source = old.path
        migrate_copy(self.source, self.config)

    def tearDown(self):
        for engine in self.engines:
            engine.close()

    def engine(self, cfg=None, start=True, enable=True):
        obj = Engine(self.provider, cfg or settings(), clock=lambda: self.provider.now)
        self.engines.append(obj)
        if start:
            obj.begin(ACCOUNT, enable=enable)
        return obj

    def test_analysis_all_45_assets_no_orders(self):
        result = analyze(self.provider, settings(), NOW)
        self.assertEqual(len(result['ranking']), 45)
        self.assertTrue(all(r['decision'] == 'candidato' for r in result['ranking']))
        self.assertTrue(all(len(r['reasons']) >= 6 and r['source'] == 'Alpaca/iex' for r in result['ranking']))
        self.assertEqual(self.provider.posts, [])

    def test_unavailable_asset_discarded(self):
        self.provider.asset_missing.add('SPY')
        result = analyze(self.provider, settings(), NOW)
        self.assertEqual(next(r for r in result['ranking'] if r['symbol']=='SPY')['decision'], 'descartar')

    def test_no_opportunities_does_not_buy(self):
        self.provider.downtrend = True
        e = self.engine()
        self.assertEqual(e.cycle()['decision'], 'no_operar')
        self.assertEqual(self.provider.posts, [])

    def test_stale_quotes_and_spreads_wait(self):
        self.provider.stale = True
        result = analyze(self.provider, settings(), NOW)
        self.assertTrue(all(r['decision'] == 'esperar' for r in result['ranking']))
        self.provider.stale = False
        self.provider.quote_spread = True
        self.assertTrue(all(r['decision'] != 'candidato' for r in analyze(self.provider, settings(), NOW)['ranking']))

    def test_missing_or_duplicate_sessions_wait(self):
        market = self.provider.market(NOW)
        bars, quotes = self.provider.data(settings().universe, market)
        bars['SPY'].pop()
        bars['QQQ'].append(bars['QQQ'][-1])
        result = rank(settings(), self.provider.assets(), bars, quotes, market, NOW)
        self.assertTrue(all(r['decision'] == 'esperar' for r in result if r['symbol'] in {'SPY','QQQ'}))

    def test_liquidity_volatility_and_price_filter(self):
        market = self.provider.market(NOW)
        bars, quotes = self.provider.data(settings().universe, market)
        for b in bars['SPY']:
            b['v'] = 1
        for i, b in enumerate(bars['QQQ']):
            b['c'] = 100 if i%2 else 200
        quotes['DIA'].update(ap=2, bp=1.99)
        result = rank(settings(), self.provider.assets(), bars, quotes, market, NOW)
        self.assertTrue(all(r['decision'] == 'descartar' for r in result if r['symbol'] in {'SPY','QQQ','DIA'}))

    def test_financial_defaults_block_enable(self):
        data = example()
        data['environment'] = 'synthetic'
        e = self.engine(Settings.parse(data), enable=False)
        with self.assertRaises(PaperError):
            e.enable(ACCOUNT)
        e.cycle()
        self.assertFalse(e.entries)
        self.assertEqual(self.provider.posts, [])

    def test_synthetic_settings_cannot_connect(self):
        with self.assertRaises(PaperError):
            Provider(self.config, settings())
        with self.assertRaises(PaperError):
            Transport(Config(ACCOUNT, 'synthetic', 'synthetic', root=self.root), settings())
        cfg = example()
        cfg['limits'] = settings().limits
        cfg['reviewed'] = True
        with self.assertRaises(PaperError):
            Engine(self.provider, Settings.parse(cfg))

    def test_start_off_and_restart_off(self):
        e = self.engine(enable=False)
        e.cycle()
        self.assertFalse(e.status()['entries_enabled'])
        e.enable(ACCOUNT)
        e.close()
        other = self.engine(enable=False)
        other.cycle()
        self.assertFalse(other.entries)
        self.assertEqual(self.provider.posts, [])

    def test_wrong_authorization_does_not_start(self):
        e = self.engine(start=False)
        with self.assertRaises(PaperError):
            e.begin('wrong', enable=True)
        self.assertEqual(self.provider.posts, [])

    def test_multi_symbol_budget_and_idempotent_cycles(self):
        e = self.engine()
        e.cycle()
        e.cycle()
        self.assertEqual(len(self.provider.posts), 2)
        self.assertEqual(len({p['symbol'] for p in self.provider.posts}), 2)
        self.assertTrue(self.provider.checked_outbox)
        report = e.status()
        self.assertEqual(len(report['fills']), 2)
        self.assertFalse(report['protection_issues'])
        self.assertEqual(number(report['cash']), number('98200'))

    def test_pending_orders_reserve_budget_and_positions(self):
        self.provider.behavior = 'accepted'
        e = self.engine()
        e.cycle()
        e.cycle()
        self.assertEqual(len(self.provider.posts), 2)
        self.assertEqual(e.status()['fills'], [])

    def test_exposure_and_cash_limits_across_assets(self):
        e = self.engine(settings(total_capital=2000, max_exposure=.5, max_positions=10))
        e.cycle()
        self.assertEqual(len(self.provider.posts), 1)

    def test_insufficient_funds_whole_share_no_post(self):
        e = self.engine(settings(per_trade=10))
        e.cycle()
        self.assertEqual(self.provider.posts, [])

    def test_daily_loss_latches_across_restart(self):
        e = self.engine()
        e.cycle()
        self.provider.mark = Decimal('50')  # Actual simulated unrealized loss; cash/qty stay reconciled.
        with contexto_datos(e.book.path.parent), self.assertRaises(PaperError):
            e._risk(self.provider.snapshot())
        self.provider.mark = Decimal('110')  # Equity recovers; latch must remain set.
        with contexto_datos(e.book.path.parent), self.assertRaises(PaperError):
            e._risk(self.provider.snapshot())
        e.close()
        other = self.engine(enable=False)
        with self.assertRaises(PaperError):
            other.enable(ACCOUNT)

    def test_partial_entry_blocks_further_entries(self):
        self.provider.behavior = 'partial'
        e = self.engine()
        e.cycle()
        self.assertEqual(len(self.provider.posts), 1)
        report = e.status()
        self.assertEqual(len(report['fills']), 1)
        self.assertTrue(report['protection_issues'])
        cid = self.provider.posts[0]['client_order_id']
        self.provider.fill(cid, number(self.provider.posts[0]['qty'])-1, '100')
        self.provider.behavior = 'filled'
        e.cycle()
        self.assertEqual(len(self.provider.posts), 2)
        self.assertFalse(e.status()['protection_issues'])

    def test_native_take_profit_and_stop_exits_accounted_once(self):
        e = self.engine()
        e.cycle()
        expected = Decimal(0)
        for i, p in enumerate(self.provider.posts):
            cid = p['client_order_id'] + ('-tp' if i == 0 else '-sl')
            price = p['take_profit']['limit_price'] if i == 0 else '95'
            expected += (number(price)-100)*number(p['qty'])
            self.provider.fill(cid, p['qty'], price)
        e.pause()
        e.cycle()
        e.cycle()
        report = e.status()
        self.assertEqual(len(report['fills']), 4)
        self.assertTrue(all(number(p['qty']) == 0 for p in report['positions'].values()))
        self.assertEqual(sum(number(p['realized']) for p in report['positions'].values()), expected)

    def test_partial_take_profit_adjusts_native_sibling_and_recovers(self):
        e = self.engine()
        e.cycle()
        cid = self.provider.posts[0]['client_order_id']
        self.provider.fill(cid+'-tp', '1', '111', 'partially_filled')
        self.provider.orders[cid+'-sl']['qty'] = str(number(self.provider.posts[0]['qty']) - 1)
        e.pause()
        e.cycle()
        self.assertFalse(e.status()['protection_issues'])
        remaining = number(self.provider.orders[cid+'-sl']['qty'])
        self.provider.fill(cid+'-sl', remaining, '95')
        e.cycle()
        self.assertEqual(number(e.status()['positions'][self.provider.posts[0]['symbol']]['qty']), 0)

    def test_final_gate_blocks_stale_data_after_throttle_wait(self):
        e = self.engine()
        self.provider.before_submit = lambda: setattr(self.provider, 'now', NOW + timedelta(minutes=5))
        e.cycle()
        self.assertEqual(self.provider.posts, [])

    def test_timeout_before_is_never_reposted_after_restart(self):
        self.provider.behavior = 'timeout_before'
        e = self.engine()
        with self.assertRaises(PaperError):
            e.cycle()
        self.assertEqual(len(self.provider.posts), 1)
        e.close()
        other = self.engine(start=False)
        with self.assertRaises(PaperError):
            other.begin(ACCOUNT, enable=False)
        self.assertEqual(len(self.provider.posts), 1)

    def test_timeout_after_receipt_recovers_by_get(self):
        self.provider.behavior = 'timeout_after_fill'
        e = self.engine()
        e.cycle()
        e.cycle()
        self.assertEqual(len(self.provider.posts), 2)
        self.assertEqual(len(e.status()['fills']), 2)

    def test_rejection_same_session_never_replaced(self):
        self.provider.behavior = 'rejected'
        e = self.engine()
        e.cycle()
        e.cycle()
        self.assertEqual(len(self.provider.posts), 1)
        self.assertFalse(e.entries)

    def test_crash_marker_submitting_no_automatic_post(self):
        e = self.engine()
        market = self.provider.market(NOW)
        signal = analyze(self.provider, settings(), NOW)['ranking'][0]
        key, payload = e._payload(signal, market['session'], self.provider.quote(signal['symbol']))
        with contexto_datos(e.book.path.parent):
            e.book.stage(key, payload)
            e.book.submitting(payload['client_order_id'])
        e.close()
        other = self.engine(start=False)
        with self.assertRaises(PaperError):
            other.begin(ACCOUNT, enable=True)
        self.assertEqual(self.provider.posts, [])

    def test_prepared_unattempted_is_not_sent_after_restart(self):
        e = self.engine()
        signal = analyze(self.provider, settings(), NOW)['ranking'][0]
        key, payload = e._payload(signal, '2026-11-05', self.provider.quote(signal['symbol']))
        with contexto_datos(e.book.path.parent):
            e.book.stage(key, payload)
        e.close()
        other = self.engine()
        other.cycle()
        self.assertNotIn(payload['client_order_id'], {p['client_order_id'] for p in self.provider.posts})

    def test_concurrent_cycles_cannot_duplicate_orders(self):
        e = self.engine()
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda _: e.cycle(), range(2)))
        self.assertEqual(len(self.provider.posts), 2)
        self.assertEqual(len({p['client_order_id'] for p in self.provider.posts}), 2)

    def test_second_engine_is_excluded(self):
        self.engine()
        other = self.engine(start=False)
        with self.assertRaises(PaperError):
            other.begin(ACCOUNT, enable=True)

    def test_pause_marker_during_submission_prevents_post(self):
        e = self.engine()
        self.provider.before_submit = lambda: e.pause_file.touch()
        e.cycle()
        self.assertEqual(self.provider.posts, [])
        self.assertFalse(e.status()['entries_enabled'])

    def test_pause_and_stop_preserve_pending_orders(self):
        self.provider.behavior = 'accepted'
        e = self.engine()
        e.cycle()
        before = copy.deepcopy(self.provider.orders)
        e.pause()
        e.cycle()
        e.close()
        self.assertEqual(before, self.provider.orders)

    def test_closed_market_does_not_queue_entries(self):
        self.provider.open = False
        e = self.engine()
        e.cycle()
        self.assertEqual(self.provider.posts, [])

    def test_disconnection_pauses_and_never_auto_enables(self):
        e = self.engine()
        self.provider.disconnected = True
        with self.assertRaises(PaperError):
            e.cycle()
        self.provider.disconnected = False
        e.cycle()
        self.assertFalse(e.entries)
        self.assertEqual(self.provider.posts, [])

    def test_foreign_open_order_blocks_persistently(self):
        e = self.engine()
        self.provider.extra_orders = [dict(client_order_id='foreign')]
        with self.assertRaises(PaperError):
            e.cycle()
        self.provider.extra_orders = []
        with self.assertRaises(PaperError):
            e.enable(ACCOUNT)
        self.assertTrue(e.status()['blocked'])

    def test_accounting_discrepancy_does_not_repair(self):
        e = self.engine()
        self.provider.cash += 1
        with self.assertRaises(PaperError):
            e.cycle()
        self.assertEqual(number(e.status()['cash']), 100000)

    def test_migration_does_not_overwrite_or_modify_source(self):
        before = self.source.read_bytes()
        with self.assertRaises(PaperError):
            migrate_copy(self.source, self.config)
        self.assertEqual(before, self.source.read_bytes())

    def test_copy_migration_preserves_existing_spy_and_identifiers(self):
        cfg = Config(ACCOUNT, root=self.root / 'spy-fixture')
        fake = FakeProvider(cfg)
        old = PaperLedger(cfg)
        with contexto_datos(old.path.parent):
            old.bind(fake.snapshot())
            payload = order_payload(ACCOUNT, 'legacy-spy', notional='10')
            old.stage('legacy-spy', payload)
            old.submitting(payload['client_order_id'])
            order = dict(payload, id='legacy-order', status='filled', filled_qty='.1', filled_avg_price='100')
            fill = dict(id='legacy-fill', activity_type='FILL', order_id='legacy-order', symbol='SPY',
                        qty='.1', price='100', side='buy', transaction_time=NOW.isoformat())
            old.record(payload['client_order_id'], order, [fill])
        before = old.path.read_bytes()
        report = migrate_copy(old.path, cfg)
        self.assertEqual(before, old.path.read_bytes())
        self.assertEqual(number(report['positions']['SPY']['qty']), number('.1'))
        self.assertEqual(report['orders'][0]['client_order_id'], payload['client_order_id'])
        self.assertEqual(report['orders'][0]['broker_id'], 'legacy-order')
        self.assertEqual(report['fills'][0]['id'], 'legacy-fill')
        self.assertEqual(number(report['cash']), 99990)
        fake.cash, fake.quantities = number('99990'), {'SPY': number('.1')}
        fake.orders[payload['client_order_id']] = order
        fake.fills = [fill]
        e = Engine(fake, settings(), clock=lambda: NOW)
        self.engines.append(e)
        e.begin(ACCOUNT)
        with self.assertRaises(PaperError):
            e.enable(ACCOUNT)
        e.cycle()
        self.assertEqual(fake.posts, [])

    def test_invalid_parameters_rejected(self):
        for changes in [{'per_trade': -1}, {'max_positions': 1.5}, {'stop_loss': 1}, {'max_exposure': 2}, {'daily_loss': 100000}]:
            with self.subTest(changes=changes), self.assertRaises(PaperError):
                settings(**changes)

    def test_throttle_enforces_budget_and_429_cooldown(self):
        now = [0.0]
        def advance(amount):
            now[0] += amount
        gate = Throttle(2, clock=lambda: now[0], sleep=advance)
        gate.acquire()
        gate.acquire()
        gate.acquire()
        self.assertGreaterEqual(now[0], 60)
        gate.cooldown(120)
        gate.acquire()
        self.assertGreaterEqual(now[0], 180)

    def test_eastern_date_dst_rules(self):
        self.assertEqual(eastern_day(datetime(2026, 7, 1, 4, tzinfo=timezone.utc)), '2026-07-01')
        self.assertEqual(eastern_day(datetime(2026, 11, 5, 4, tzinfo=timezone.utc)), '2026-11-04')

    def test_http_contract_batched_data_pagination_and_feed(self):
        calls = []
        symbols = example()['universe']
        class Rest:
            def request(_, service, method, path, payload=None):
                calls.append((service, method, path))
                url = urlsplit(path)
                params = parse_qs(url.query)
                if url.path == '/v2/stocks/bars':
                    if 'page_token' not in params:
                        return dict(bars={s: [dict(t='2026-11-04T05:00:00Z', c=100, v=1000000)] for s in symbols[:20]}, next_page_token='page2')
                    return dict(bars={s: [dict(t='2026-11-04T05:00:00Z', c=100, v=1000000)] for s in symbols[20:]}, next_page_token=None)
                if url.path == '/v2/stocks/quotes/latest':
                    return dict(quotes={s: dict(t=NOW.isoformat(), bp=100, ap=100.01, bs=5, **{'as':5}) for s in symbols})
                raise AssertionError('Unexpected endpoint')
        provider = Provider(self.config, Settings.parse(example()), Rest())
        market = self.provider.market(NOW)
        bars, quotes = provider.data(symbols, market)
        self.assertEqual(len(bars), 45)
        self.assertTrue(all(len(bars[s]) == 1 for s in symbols))
        self.assertEqual(len(quotes), 45)
        self.assertEqual(len(calls), 3)
        self.assertTrue(all(parse_qs(urlsplit(p).query)['feed'] == ['iex'] for _, _, p in calls))

    def test_provider_verifies_assets_calendar_and_account(self):
        fake = self.provider
        class Rest:
            def request(_, service, method, path, payload=None):
                url = urlsplit(path)
                if url.path == '/v2/account':
                    return fake.account()
                if url.path == '/v2/clock':
                    return fake.clock()
                if url.path == '/v2/calendar':
                    return [dict(date='2026-11-04', open='09:30', close='16:00'), dict(date='2026-11-05', open='09:30', close='16:00')]
                if url.path == '/v2/assets':
                    return [dict(symbol='SPY', status='active', tradable=True, exchange='ARCA', **{'class':'us_equity'}),
                            dict(symbol='BTCUSD', status='active', tradable=True, exchange='CRYPTO', **{'class':'crypto'}),
                            dict(symbol='OTC', status='active', tradable=True, exchange='OTC', **{'class':'us_equity'})]
                raise AssertionError('Unexpected endpoint')
        provider = Provider(self.config, Settings.parse(example()), Rest())
        self.assertEqual(set(provider.assets()), {'SPY'})
        self.assertEqual(provider.market(NOW)['last_complete'], '2026-11-04')
        with self.assertRaises(PaperError):
            provider.market(NOW+timedelta(minutes=5))
        self.config = Config('00000000-0000-4000-8000-000000000002', root=self.root)
        provider.config = self.config
        with self.assertRaises(PaperError):
            provider.account()

    def test_transport_fixed_hosts_no_redirects_no_secrets_and_last_guard(self):
        cfg = Config(ACCOUNT, key_id='synthetic-key', secret='synthetic-secret', root=self.root)
        data = example()
        transport = Transport(cfg, Settings.parse(data))
        hostnames, sent = [], []
        class Response:
            status = 301
            def read(self, amount):
                return b'SENSITIVE-REMOTE-BODY'
            def getheader(self, name, default=None):
                return default
        class Connection:
            def __init__(self, host, **kwargs):
                hostnames.append(host)
            def request(self, *args, **kwargs):
                sent.append(args)
            def getresponse(self):
                return Response()
            def close(self):
                pass
        with patch('multiasset.provider.http.client.HTTPSConnection', Connection):
            with self.assertRaises(APIError) as err:
                transport.request('trade', 'GET', '/v2/account')
            self.assertNotIn('SENSITIVE', str(err.exception))
            self.assertNotIn('synthetic-secret', str(err.exception))
            with self.assertRaises(APIError):
                transport.request('data', 'GET', '/v2/stocks/bars')
            self.assertEqual(hostnames, ['paper-api.alpaca.markets', 'data.alpaca.markets'])
            for path, method in [('/v2/account', 'DELETE'), ('https://evil.invalid/v2/account', 'GET'), ('/v2/orders/../account', 'GET')]:
                with self.assertRaises(PaperError):
                    transport.request('trade', method, path)
            def deny():
                raise PaperError('Paused')
            with self.assertRaises(PaperError):
                transport.request('trade', 'GET', '/v2/account', guard=deny)
            self.assertEqual(len(sent), 2)

    def test_changed_duplicate_fill_blocks_without_rewrite(self):
        e = self.engine()
        e.cycle()
        before = e.status()['fills']
        self.provider.fills[0]['price'] = '99'
        with self.assertRaises(PaperError):
            e.cycle()
        self.assertEqual(before, e.status()['fills'])

    def test_foreign_or_missing_protections_never_silently_repaired(self):
        e = self.engine()
        e.cycle()
        cid = self.provider.posts[0]['client_order_id']
        self.provider.orders[cid+'-sl']['status'] = 'canceled'
        with self.assertRaises(PaperError):
            e.cycle()
        self.assertFalse(e.entries)
        self.assertTrue(e.status()['protection_issues'])

    def test_interrupted_migration_destination_is_not_reinitialized(self):
        cfg = Config(ACCOUNT, root=self.root/'interrupted')
        dest = database(cfg)
        dest.parent.mkdir(parents=True)
        dest.write_bytes(b'incomplete')
        with self.assertRaises(PaperError):
            migrate_copy(self.source, cfg)
        self.assertEqual(dest.read_bytes(), b'incomplete')

    def test_cli_analysis_status_and_pause_without_orders(self):
        with patch('multiasset.__main__.load_config', return_value=self.config), \
                patch('multiasset.__main__.load_settings', return_value=settings()), \
                patch('multiasset.__main__.Provider', return_value=self.provider):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(cli(['analyze']), 0)
            self.assertEqual(len(json.loads(out.getvalue())['ranking']), 45)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(cli(['pause']), 0)
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(cli(['status']), 0)
            self.assertFalse(json.loads(out.getvalue())['entries_enabled'])
        self.assertEqual(self.provider.posts, [])

    def test_cli_run_starts_off_and_control_c_stops_cleanly(self):
        with patch('multiasset.__main__.load_config', return_value=self.config), \
                patch('multiasset.__main__.load_settings', return_value=settings()), \
                patch('multiasset.__main__.Provider', return_value=self.provider), \
                patch('multiasset.__main__.Engine.cycle', side_effect=KeyboardInterrupt), \
                redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli(['run', '--authorize-paper', ACCOUNT]), 0)
        self.assertIn('"entries_enabled": false', out.getvalue())
        self.assertEqual(self.provider.posts, [])
        book = Ledger(self.config)
        with contexto_datos(book.path.parent):
            report = book.report()
        self.assertEqual(report['control']['session_active'], 0)

    def test_cli_enable_cannot_use_pending_financial_defaults(self):
        data = example()
        data['environment'] = 'synthetic'
        with patch('multiasset.__main__.load_config', return_value=self.config), \
                patch('multiasset.__main__.load_settings', return_value=Settings.parse(data)), \
                patch('multiasset.__main__.Provider', return_value=self.provider), \
                redirect_stderr(io.StringIO()):
            self.assertEqual(cli(['run', '--authorize-paper', ACCOUNT, '--enable-entries']), 2)
        self.assertEqual(self.provider.posts, [])


if __name__ == '__main__':
    unittest.main()
