"""Regressions for read skew and receipt-time freshness; every service is fake."""
import copy
import sqlite3
import unittest
from contextlib import closing
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

import test_multiasset as fixtures
from broker.alpaca_paper import PaperError
from execution.accounting_lock import contexto_datos
from multiasset.engine import analyze
from multiasset.evidence import ReadDeadline
from multiasset.provider import Provider, Throttle, Transport
from multiasset.settings import Settings, example
from multiasset.strategy import rank

NOW, ACCOUNT = fixtures.NOW, fixtures.ACCOUNT


class RecoveryTests(unittest.TestCase):
    setUp = fixtures.MultiassetTests.setUp
    tearDown = fixtures.MultiassetTests.tearDown
    engine = fixtures.MultiassetTests.engine

    def accepted(self):
        self.provider.behavior = 'accepted'
        engine = self.engine(fixtures.settings(max_positions=1))
        engine.cycle()
        self.assertEqual(len(self.provider.posts), 1)
        return engine, self.provider.posts[0]

    def fill_entry(self, payload, qty=None, status='filled'):
        self.provider.fill(payload['client_order_id'], qty or payload['qty'], '100', status)

    def assert_recovered(self, engine, payload, qty='9'):
        report = engine.status()
        self.assertIsNone(report['blocked'])
        self.assertFalse(report['entries_enabled'])
        self.assertEqual(report['control']['paused'], 1)
        self.assertEqual(Decimal(report['positions'][payload['symbol']]['qty']), Decimal(qty))
        self.assertEqual(len(report['fills']), 1)
        self.assertEqual(len(self.provider.posts), 1)
        self.assertEqual(report['orders'][0]['client_order_id'], payload['client_order_id'])
        self.assertEqual(report['orders'][0]['broker_id'], self.provider.orders[payload['client_order_id']]['id'])
        self.assertEqual(report['synchronization']['state'], 'coherent')
        self.assertGreater(report['synchronization']['attempts'], 1)
        self.assertTrue(any(e['kind'] == 'sync_recovered' for e in report['events']))

    def test_fill_between_order_and_activities_recovers_without_permanent_block(self):
        engine, payload = self.accepted()
        original = self.provider.activities
        calls = []
        def activities():
            calls.append(1)
            if len(calls) == 1:
                self.fill_entry(payload)
            elif len(calls) == 2:
                # Recovery has paused entries BEFORE the next GET, and has not adopted a partial cohort.
                self.assertFalse(engine.entries)
                with contexto_datos(engine.book.path.parent):
                    report = engine.book.report()
                self.assertEqual(report['control']['paused'], 1)
                self.assertEqual(report['fills'], [])
            return original()
        self.provider.activities = activities
        engine.cycle()
        self.assert_recovered(engine, payload)
        engine.enable(ACCOUNT)  # Explicit enable is possible after a transient incident.
        engine.cycle()
        self.assertEqual(len(self.provider.posts), 1)

    def test_order_ahead_of_activity_feed_recovers(self):
        engine, payload = self.accepted()
        self.fill_entry(payload)
        original = self.provider.activities
        calls = []
        def activities():
            calls.append(1)
            return [] if len(calls) == 1 else original()
        self.provider.activities = activities
        engine.cycle()
        self.assert_recovered(engine, payload)

    def test_fill_between_activities_and_snapshot_recovers(self):
        engine, payload = self.accepted()
        original = self.provider.snapshot
        calls = []
        def snapshot():
            calls.append(1)
            if len(calls) == 1:
                self.fill_entry(payload)
            return original()
        self.provider.snapshot = snapshot
        engine.cycle()
        self.assert_recovered(engine, payload)

    def test_snapshot_behind_new_order_and_fills_recovers(self):
        engine, payload = self.accepted()
        previous = self.provider.snapshot()
        self.fill_entry(payload)
        original = self.provider.snapshot
        calls = []
        def snapshot():
            calls.append(1)
            return copy.deepcopy(previous) if len(calls) == 1 else original()
        self.provider.snapshot = snapshot
        engine.cycle()
        self.assert_recovered(engine, payload)

    def test_account_and_positions_can_lag_in_either_direction(self):
        for stale_component in ['account', 'positions']:
            with self.subTest(stale_component=stale_component):
                # Each subcase has its own independent synthetic book/provider.
                case = RecoveryTests('runTest')
                case.setUp()
                try:
                    engine, payload = case.accepted()
                    previous = case.provider.snapshot()
                    case.fill_entry(payload)
                    original = case.provider.snapshot
                    calls = []
                    def snapshot():
                        calls.append(1)
                        result = original()
                        if len(calls) == 1:
                            result[stale_component] = copy.deepcopy(previous[stale_component])
                        return result
                    case.provider.snapshot = snapshot
                    engine.cycle()
                    case.assert_recovered(engine, payload)
                finally:
                    case.tearDown()
                    case.doCleanups()

    def test_partial_fill_recovery_keeps_protection_block_and_same_ids(self):
        engine, payload = self.accepted()
        original = self.provider.activities
        calls = []
        def activities():
            calls.append(1)
            if len(calls) == 1:
                self.fill_entry(payload, '1', 'partially_filled')
            return original()
        self.provider.activities = activities
        engine.cycle()
        self.assert_recovered(engine, payload, qty='1')
        self.assertTrue(engine.status()['protection_issues'])
        with self.assertRaises(PaperError):
            engine.enable(ACCOUNT)
        self.assertEqual(len(self.provider.posts), 1)

    def test_native_exit_between_reads_is_not_a_discrepancy_or_new_buy(self):
        engine = self.engine(fixtures.settings(max_positions=1))
        engine.cycle()
        payload = self.provider.posts[0]
        original = self.provider.snapshot
        calls = []
        def snapshot():
            calls.append(1)
            if len(calls) == 1:
                self.provider.fill(payload['client_order_id']+'-tp', payload['qty'], payload['take_profit']['limit_price'])
            return original()
        self.provider.snapshot = snapshot
        engine.cycle()
        report = engine.status()
        self.assertIsNone(report['blocked'])
        self.assertEqual(len(report['fills']), 2)
        self.assertEqual(Decimal(report['positions'][payload['symbol']]['qty']), 0)
        self.assertGreater(Decimal(report['positions'][payload['symbol']]['realized']), 0)
        self.assertEqual(len(self.provider.posts), 1)
        self.assertFalse(report['entries_enabled'])

    def test_exhausted_activity_lag_remains_pending_and_rolls_back_entire_cohort(self):
        engine, payload = self.accepted()
        before = engine.status()
        self.fill_entry(payload)
        original = self.provider.activities
        self.provider.activities = lambda: []
        with self.assertRaises(PaperError):
            engine.cycle()
        report = engine.status()
        self.assertEqual(report['synchronization']['attempts'], 3)
        self.assertEqual(report['synchronization']['state'], 'pending')
        self.assertIsNone(report['blocked'])
        self.assertEqual(report['fills'], [])
        self.assertEqual(report['cash'], before['cash'])
        self.assertEqual(report['last_reconciled'], before['last_reconciled'])
        self.provider.activities = original
        engine.cycle()
        self.assertEqual(len(engine.status()['fills']), 1)
        self.assertFalse(engine.entries)
        self.assertEqual(len(self.provider.posts), 1)

    def test_repeated_old_snapshots_are_not_confirmed_discrepancies(self):
        engine, payload = self.accepted()
        previous = self.provider.snapshot()
        self.fill_entry(payload)
        original = self.provider.snapshot
        self.provider.snapshot = lambda: copy.deepcopy(previous)
        with self.assertRaises(PaperError):
            engine.cycle()
        report = engine.status()
        self.assertIsNone(report['blocked'])
        self.assertEqual(report['fills'], [])
        self.provider.snapshot = original
        engine.cycle()
        self.assertEqual(len(engine.status()['fills']), 1)
        self.assertFalse(engine.entries)
        self.assertEqual(len(self.provider.posts), 1)

    def test_pending_entry_can_explain_repeated_ahead_snapshots(self):
        engine, payload = self.accepted()
        old_find, old_activities = self.provider.find, self.provider.activities
        order_before = old_find(payload['client_order_id'])
        self.fill_entry(payload)
        self.provider.find = lambda cid: copy.deepcopy(order_before)
        self.provider.activities = lambda: []
        with self.assertRaises(PaperError):
            engine.cycle()
        self.assertIsNone(engine.status()['blocked'])
        self.provider.find, self.provider.activities = old_find, old_activities
        engine.cycle()
        self.assertEqual(len(engine.status()['fills']), 1)
        self.assertEqual(len(self.provider.posts), 1)

    def test_time_budget_stops_additional_gets_without_post_or_permanent_block(self):
        engine, _ = self.accepted()
        elapsed, snapshots = [0.0], []
        engine.monotonic = lambda: elapsed[0]
        engine.read_timeout = 2
        activities = self.provider.activities
        snapshot = self.provider.snapshot
        def delayed():
            elapsed[0] += 3
            return activities()
        self.provider.activities = delayed
        self.provider.snapshot = lambda: snapshots.append(1) or snapshot()
        with self.assertRaises(PaperError):
            engine.cycle()
        self.assertEqual(snapshots, [])
        report = engine.status()
        self.assertEqual(report['synchronization']['attempts'], 1)
        self.assertIsNone(report['blocked'])
        self.assertFalse(report['entries_enabled'])
        self.assertEqual(len(self.provider.posts), 1)

    def test_three_stable_unexplained_discrepancies_stay_blocked_after_recovery(self):
        engine = self.engine()
        self.provider.cash += 1
        with self.assertRaises(PaperError):
            engine.cycle()
        report = engine.status()
        self.assertEqual(report['synchronization']['attempts'], 3)
        self.assertTrue(report['blocked'])
        self.provider.cash -= 1
        engine.cycle()  # Good GETs may reconcile but cannot clear the confirmed block.
        self.assertTrue(engine.status()['blocked'])
        with self.assertRaises(PaperError):
            engine.enable(ACCOUNT)
        self.assertEqual(self.provider.posts, [])

    def test_two_skewed_snapshots_then_good_third_do_not_block(self):
        engine = self.engine()
        original = self.provider.snapshot
        calls = []
        def snapshot():
            calls.append(1)
            result = original()
            if len(calls) < 3:
                result['account']['cash'] = str(Decimal(result['account']['cash']) + 1)
            return result
        self.provider.snapshot = snapshot
        engine.cycle()
        self.assertIsNone(engine.status()['blocked'])
        self.assertFalse(engine.entries)
        self.assertEqual(engine.status()['synchronization']['attempts'], 3)

    def test_changed_financial_evidence_does_not_confirm_a_discrepancy(self):
        engine = self.engine()
        original = self.provider.snapshot
        calls = []
        def snapshot():
            calls.append(1)
            result = original()
            result['account']['cash'] = str(Decimal(result['account']['cash']) + len(calls))
            return result
        self.provider.snapshot = snapshot
        with self.assertRaises(PaperError):
            engine.cycle()
        self.assertIsNone(engine.status()['blocked'])
        self.assertEqual(engine.status()['synchronization']['state'], 'pending')

    def test_incompatible_identity_blocks_immediately_and_is_never_auto_cleared(self):
        engine, payload = self.accepted()
        self.provider.orders[payload['client_order_id']]['symbol'] = 'QQQ'
        with self.assertRaises(PaperError):
            engine.cycle()
        self.assertTrue(engine.status()['blocked'])
        self.assertEqual(engine.status()['synchronization']['attempts'], 1)
        self.provider.orders[payload['client_order_id']]['symbol'] = payload['symbol']
        with self.assertRaises(PaperError):
            engine.enable(ACCOUNT)
        self.assertEqual(len(self.provider.posts), 1)

    def test_gets_run_outside_accounting_transactions_even_during_recovery(self):
        engine, payload = self.accepted()
        original = self.provider.activities
        calls = []
        def activities():
            with closing(sqlite3.connect(engine.book.path)) as connection:
                connection.execute('BEGIN IMMEDIATE')
                connection.rollback()
            calls.append(1)
            if len(calls) == 1:
                self.fill_entry(payload)
            return original()
        self.provider.activities = activities
        engine.cycle()
        self.assert_recovered(engine, payload)

    def test_fresh_quotes_after_slow_download_and_quota_wait_are_candidates(self):
        original = self.provider.data
        for delay in [10, 120]:
            with self.subTest(delay=delay):
                self.provider.now = NOW
                def data(symbols, market):
                    self.provider.now += timedelta(seconds=delay)
                    return original(symbols, market)
                self.provider.data = data
                result = analyze(self.provider, fixtures.settings(), clock=lambda: self.provider.now)
                self.assertEqual(sum(r['decision'] == 'candidato' for r in result['ranking']), 45)
                self.assertEqual(result['started_at'], NOW.isoformat())
                self.assertEqual(result['received_at'], self.provider.now.isoformat())
                self.assertEqual(result['finished_at'], self.provider.now.isoformat())
                self.assertTrue(all(r['age_seconds'] == 0 for r in result['ranking']))
        self.assertEqual(self.provider.posts, [])

    def test_quotes_growing_stale_in_transit_are_rejected_at_receipt(self):
        original = self.provider.data
        def data(symbols, market):
            result = original(symbols, market)
            self.provider.now += timedelta(seconds=61)
            return result
        self.provider.data = data
        result = analyze(self.provider, fixtures.settings(), clock=lambda: self.provider.now)
        self.assertEqual(result['decision'], 'no_operar')
        self.assertTrue(all('Cotización antigua o futura' in r['reasons'] for r in result['ranking']))

    def test_future_quotes_keep_original_five_second_tolerance(self):
        original = self.provider.data
        def data(symbols, market):
            bars, quotes = original(symbols, market)
            for q in quotes.values():
                q['t'] = (self.provider.now+timedelta(seconds=6)).isoformat()
            return bars, quotes
        self.provider.data = data
        result = analyze(self.provider, fixtures.settings(), clock=lambda: self.provider.now)
        self.assertEqual(result['decision'], 'no_operar')

    def test_quotes_are_re_evaluated_after_wait_for_clock_refresh(self):
        original = self.provider.clock
        calls = []
        def remote_clock():
            calls.append(1)
            if len(calls) == 2:
                self.provider.now += timedelta(seconds=61)
            return original()
        self.provider.clock = remote_clock
        result = analyze(self.provider, fixtures.settings(), clock=lambda: self.provider.now)
        self.assertEqual(result['decision'], 'no_operar')
        self.assertNotEqual(result['received_at'], result['evaluated_at'])

    def test_true_clock_skew_and_backward_local_clock_still_block(self):
        original = self.provider.clock
        def remote_clock():
            return dict(original(), timestamp=(self.provider.now+timedelta(seconds=31)).isoformat())
        self.provider.clock = remote_clock
        with self.assertRaises(PaperError):
            analyze(self.provider, fixtures.settings(), clock=lambda: self.provider.now)
        self.provider.clock = original
        original_data = self.provider.data
        def data(symbols, market):
            result = original_data(symbols, market)
            self.provider.now -= timedelta(seconds=10)
            return result
        self.provider.data = data
        with self.assertRaises(PaperError):
            analyze(self.provider, fixtures.settings(), clock=lambda: self.provider.now)

    def test_explicit_start_timestamp_cannot_freeze_freshness(self):
        result = analyze(self.provider, fixtures.settings(), at=NOW-timedelta(seconds=10), clock=lambda: self.provider.now)
        self.assertEqual(sum(r['decision'] == 'candidato' for r in result['ranking']), 45)
        self.assertNotEqual(result['started_at'], result['evaluated_at'])

    def test_ranking_samples_clock_for_each_asset(self):
        market = self.provider.market(NOW)
        bars, quotes = self.provider.data(fixtures.settings().universe, market)
        elapsed = [0]
        def clock():
            value = NOW+timedelta(seconds=elapsed[0])
            elapsed[0] += 2
            return value
        result = rank(fixtures.settings(), self.provider.assets(), bars, quotes, market, clock=clock)
        self.assertGreater(sum(r['decision'] == 'candidato' for r in result), 0)
        self.assertGreater(sum(r['decision'] == 'esperar' for r in result), 0)

    def test_provider_clock_is_checked_at_receipt_after_quota_wait(self):
        now = [NOW]
        class Rest:
            def request(_, service, method, path, payload=None):
                if path.startswith('/v2/clock'):
                    now[0] += timedelta(seconds=40)
                    return dict(timestamp=now[0].isoformat(), is_open=True)
                return [dict(date='2026-11-04'), dict(date='2026-11-05')]
        provider = Provider(self.config, Settings.parse(example()), Rest())
        result = provider.market(clock=lambda: now[0])
        self.assertEqual(result['clock_received_at'], now[0].isoformat())

    def test_quota_wait_and_transport_timeout_respect_read_budget(self):
        elapsed = [0.0]
        gate = Throttle(1, clock=lambda: elapsed[0], sleep=lambda delay: elapsed.__setitem__(0, elapsed[0]+delay))
        gate.acquire()
        with self.assertRaises(ReadDeadline):
            gate.acquire(remaining=lambda: 2-elapsed[0])
        self.assertEqual(elapsed[0], 2)
        cfg = fixtures.Config(ACCOUNT, 'synthetic-key', 'synthetic-secret', root=self.root)
        transport = Transport(cfg, Settings.parse(example()))
        timeouts = []
        class Response:
            status = 200
            def read(_, amount):
                elapsed[0] += 3
                return b'{}'
        class Connection:
            def __init__(_, host, timeout, context):
                timeouts.append(timeout)
            def request(_, *args, **kwargs):
                pass
            def getresponse(_):
                return Response()
            def close(_):
                pass
        elapsed[0] = 0
        with patch('multiasset.provider.http.client.HTTPSConnection', Connection), self.assertRaises(ReadDeadline):
            transport.request('trade', 'GET', '/v2/account', remaining=lambda: 2-elapsed[0])
        self.assertEqual(timeouts, [2])


if __name__ == '__main__':
    unittest.main()
