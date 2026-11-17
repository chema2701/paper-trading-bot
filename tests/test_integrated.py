"""Directed candidate acceptance tests. Synthetic books only, no networking."""
import copy
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from broker.alpaca_paper import Config, PaperError
from execution.accounting_lock import contexto_datos
from integrated.audit import Audit
from integrated.engine import CandidateEngine
from integrated.profile import settings, entry_decision
from integrated.service import IntegratedService
from integrated.simulation import ACCOUNT, SimulatedProvider, bootstrap
from integrated.learning import BatchRegistry


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.config=Config(ACCOUNT,root=self.root)
        self.provider=SimulatedProvider(self.config)
        bootstrap(self.provider)
        self.engine=CandidateEngine(self.provider,settings(True),clock=lambda:self.provider.now)
        self.addCleanup(self.engine.close)

    def start(self):
        self.engine.begin(ACCOUNT,True)

    def report(self):
        return self.engine.status()

    def buy(self):
        self.start();self.engine.cycle()
        return self.provider.posts[0]['client_order_id']

    def test_activation_required_and_restart_disarmed(self):
        with self.assertRaises(PaperError):self.engine.cycle()
        self.buy();self.engine.close()
        other=CandidateEngine(self.provider,settings(True),clock=lambda:self.provider.now)
        try:
            other.begin(ACCOUNT)
            self.assertFalse(other.entries)
            self.assertFalse(other.management)
            other.cycle();self.assertEqual(len(self.provider.posts),1)
        finally:other.close()

    def test_full_budget_and_no_daily_cutoff(self):
        self.provider.cash=__import__('decimal').Decimal('1000')
        self.start()
        self.engine.cycle()
        report=self.report()
        self.assertEqual(len(self.provider.posts),1)
        payload=self.provider.posts[0]
        self.assertLessEqual(float(payload['qty'])*float(payload['limit_price']),10)
        self.assertGreaterEqual(float(payload['stop_loss']['stop_price']),.98*float(payload['limit_price']))
        self.assertFalse(report['protection_issues'])

    def test_partial_then_complete_not_duplicated(self):
        self.provider.behavior='partial';cid=self.buy()
        self.assertFalse(self.engine.entries)
        self.assertTrue(self.report()['protection_issues'])
        self.provider.fill(cid,'.5',self.provider.mark)
        self.engine.cycle()
        self.assertFalse(self.report()['protection_issues'])
        self.assertEqual(len(self.report()['fills']),2)
        self.assertEqual(len(self.provider.posts),1)

    def test_timeout_after_fill_uses_get_not_duplicate(self):
        self.provider.behavior='timeout_after_fill'
        self.buy();self.engine.cycle()
        self.assertEqual(len(self.provider.posts),1)
        self.assertEqual(len(self.report()['fills']),1)

    def test_timeout_before_remains_pending_after_restart(self):
        self.provider.behavior='timeout_before';self.start()
        with self.assertRaises(PaperError):self.engine.cycle()
        self.assertFalse(self.engine.entries)
        self.engine.close()
        with self.assertRaises(PaperError):self.engine.begin(ACCOUNT,True)
        self.assertEqual(len(self.provider.posts),1)

    def test_reject_and_cancel_no_duplicate(self):
        self.provider.behavior='rejected';self.buy();self.engine.cycle()
        self.assertFalse(self.engine.entries)
        self.assertEqual(len(self.provider.posts),1)

    def test_disconnect_does_not_reactivate(self):
        self.buy();self.provider.disconnected=True
        with self.assertRaises(PaperError):self.engine.cycle()
        self.provider.disconnected=False;self.engine.cycle()
        self.assertFalse(self.engine.entries)
        self.assertEqual(len(self.provider.posts),1)

    def test_stale_quote_no_orders(self):
        self.provider.stale=True;self.start();self.engine.cycle()
        self.assertFalse(self.provider.posts)

    def test_spy_excluded(self):
        self.provider.fixture_signals['SPY']=self.provider.fixture_signals['AAPL']
        self.buy();self.assertTrue(all(p['symbol']!='SPY' for p in self.provider.posts))

    def test_existing_spy_discrepancy_blocks_without_modification(self):
        self.provider.quantities['SPY']=__import__('decimal').Decimal('.1')
        with self.assertRaises(PaperError):self.start()
        self.assertEqual(str(self.provider.quantities['SPY']),'.1'.replace('.1','0.1'))
        self.assertFalse(self.provider.posts)

    def test_two_instances(self):
        self.start()
        other=CandidateEngine(self.provider,settings(True),clock=lambda:self.provider.now)
        with self.assertRaises(PaperError):other.begin(ACCOUNT,True)
        other.close()

    def test_start_and_stop_from_different_http_threads(self):
        with ThreadPoolExecutor(max_workers=1) as pool:pool.submit(self.start).result()
        self.engine.cycle()
        with ThreadPoolExecutor(max_workers=1) as pool:pool.submit(self.engine.close).result()
        self.assertIsNone(self.engine.session)

    def test_training_promotion_blocked_during_session(self):
        self.start()
        registry=BatchRegistry(self.root,Path(__file__).resolve().parents[1]/'research/experiments/v1-iex-20261108')
        with self.assertRaises(PaperError):registry.promote('frozen')

    def test_two_independent_roots_same_account_blocked(self):
        self.start()
        provider=SimulatedProvider(Config(ACCOUNT,root=self.root/'other-candidate'))
        bootstrap(provider)
        other=CandidateEngine(provider,settings(True),clock=lambda:provider.now)
        with self.assertRaises(PaperError):other.begin(ACCOUNT,True)
        other.close()

    def test_pause_manages_time_exit_retaining_stop(self):
        self.buy();self.engine.pause();self.provider.now+=timedelta(minutes=61)
        self.engine.cycle()
        self.assertEqual(len(self.provider.patches),1)
        self.assertEqual(self.report()['positions']['AAPL']['qty'],'0')
        self.assertFalse(self.engine.entries)

    def test_signal_requires_distinct_recent_observations(self):
        self.buy()
        signal=lambda:dict(AAPL=dict(deteriorated=True,observed_at=self.provider.now.isoformat()))
        self.engine.cycle(signal());self.engine.cycle(signal())
        self.assertFalse(self.provider.patches)
        self.provider.now+=timedelta(minutes=1);self.engine.cycle(signal())
        self.assertEqual(len(self.provider.patches),1)
        self.assertEqual(self.report()['positions']['AAPL']['qty'],'0')

    def test_native_stop_fill_accounted_once(self):
        cid=self.buy();self.engine.pause();stop=self.provider.orders[cid+'-sl']['stop_price']
        self.provider.fill(cid+'-sl','1',stop)
        self.engine.cycle();self.engine.cycle()
        self.assertEqual(len(self.report()['fills']),2)
        self.assertEqual(self.report()['positions']['AAPL']['qty'],'0')

    def test_uncertain_exit_recovery(self):
        self.buy();self.engine.pause();self.provider.exit_behavior='timeout_after_fill'
        self.provider.now+=timedelta(minutes=61);self.engine.cycle();self.engine.cycle()
        self.assertEqual(len(self.provider.patches),1)
        self.assertEqual(self.report()['positions']['AAPL']['qty'],'0')

    def test_write_failed_no_post(self):
        self.start()
        with patch.object(self.engine.book,'stage',side_effect=OSError('disk full')):
            with self.assertRaises(PaperError):self.engine.cycle()
        self.assertFalse(self.provider.posts)
        self.assertFalse(self.engine.entries)

    def test_discrepant_cash_never_repaired(self):
        self.provider.cash-=__import__('decimal').Decimal('2')
        with self.assertRaises(PaperError):self.start()
        self.assertFalse(self.provider.posts)
        self.assertEqual(self.report()['cash'],'1000')

    def test_frozen_and_high_probability_alone_never_buy(self):
        self.assertFalse(entry_decision(dict(probability_net=1),synthetic=True)[0])
        self.assertFalse(entry_decision(self.provider.fixture_signals['AAPL'],synthetic=False)[0])
        self.provider.fixture_signals['AAPL']['expected_gross_bps']=20
        self.start();self.engine.cycle();self.assertFalse(self.provider.posts)

    def test_unaffordable_whole_share_uses_day_fraction_with_native_stop(self):
        self.provider.mark=__import__('decimal').Decimal('100')
        self.start();self.engine.cycle()
        self.assertEqual([p['type'] for p in self.provider.posts],['limit','stop'])
        self.assertEqual(self.provider.posts[0]['time_in_force'],'day')
        self.assertFalse(self.report()['protection_issues'])

    def test_close_keeps_native_orders(self):
        self.buy();before=copy.deepcopy(self.provider.orders);self.engine.close()
        self.assertEqual(before,self.provider.orders)

    def test_pending_orders_reserve_cash_and_ten_slots(self):
        from multiasset.settings import UNIVERSE
        signal=self.provider.fixture_signals['AAPL']
        self.provider.fixture_signals={s:signal for s in UNIVERSE if s!='SPY'}
        self.provider.behavior='accepted';self.start();self.engine.cycle()
        self.assertEqual(len(self.provider.posts),10)
        self.assertFalse(self.report()['positions'])
        self.assertLessEqual(sum(float(p['qty'])*float(p['limit_price']) for p in self.provider.posts),100)
        self.engine.cycle();self.assertEqual(len(self.provider.posts),10)

    def test_uncertain_exit_not_retried_and_blocks_new_enable(self):
        self.buy();self.engine.pause();self.provider.exit_behavior='timeout_before'
        self.provider.now+=timedelta(minutes=61)
        self.engine.cycle();self.engine.cycle()
        self.assertEqual(len(self.provider.patches),1)
        self.assertEqual(self.report()['exit_actions'][0]['state'],'attempted')
        with self.assertRaises(PaperError):self.engine.enable(ACCOUNT)


class ControlsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.audit=Audit(self.root/'controls.sqlite3')

    def test_durable_double_click_and_reload(self):
        effects=[];key='action-1234567890123456'
        for _ in range(2):self.audit.action(key,'owner','start',lambda:effects.append(1) or {'ok':True})
        other=Audit(self.root/'controls.sqlite3')
        other.action(key,'owner','start',lambda:effects.append(2) or {'ok':True})
        self.assertEqual(effects,[1])
        with self.assertRaises(PaperError):other.action(key,'other','start',lambda:{})

    def test_failed_save_never_replays_effect(self):
        effects=[];key='action-1234567890123456'
        def fail():effects.append(1);raise OSError('disk')
        with self.assertRaises(OSError):self.audit.action(key,'owner','start',fail)
        with self.assertRaises(PaperError):self.audit.action(key,'owner','start',fail)
        self.assertEqual(effects,[1])

    def test_control_specific_missing_configuration(self):
        service=IntegratedService(self.audit)
        response=service.control('start','token','action-1234567890123456')
        self.assertFalse(response['ok'])
        self.assertIn('Credenciales PAPER',response['error'])
        self.assertIn('Libro independiente',response['error'])
        self.assertFalse(service.state()['operations']['running'])

    def test_browser_session_lost_pauses_but_manages(self):
        provider=SimulatedProvider(Config(ACCOUNT,root=self.root));bootstrap(provider)
        engine=CandidateEngine(provider,settings(True),clock=lambda:provider.now)
        self.addCleanup(engine.close);engine.begin(ACCOUNT,True)
        service=IntegratedService(self.audit,engine=engine,clock=lambda:provider.now,monotonic=lambda:200)
        service.owner='expired';service.heartbeat=0;service.auth_valid=lambda _:False
        service.tick()
        self.assertFalse(engine.entries);self.assertTrue(engine.management)
        self.assertEqual(service.audit.recent()[0]['kind'],'browser_session_lost')

    def test_real_endpoint_and_environment_paths_forbidden(self):
        with self.assertRaises(PaperError):Config(ACCOUNT,base_url='https://api.alpaca.markets')
        with self.assertRaises(PaperError):CandidateEngine(
            SimulatedProvider(Config(ACCOUNT,root=self.root)),settings())


if __name__=='__main__':unittest.main()
