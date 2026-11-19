"""Fractions, conditional connected policy and authenticated recovery, offline."""
import copy
import hashlib
import json
import unittest
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from broker.alpaca_paper import PaperError
from execution.accounting_lock import contexto_datos
from integrated.fractional import validate_simple
from integrated.policy import decide,VERSION,CRITERIA,validation_status
from integrated.service import IntegratedService
from integrated.fixtures import FixtureObserver
from integrated.audit import Audit
from integrated.lease import ExistingLease
from integrated.engine import CandidateEngine
from integrated.profile import settings
from integrated.broker import ManagedProvider,ExitTransport
from integrated.simulation import ACCOUNT
from broker.alpaca_paper import Config,UncertainResponse
from integrated.precision_review import resolve as resolve_precision,BLOCK
from test_integrated import EngineTests
from test_integrated_http import HTTPTests


class Fractions(unittest.TestCase):
    setUp=EngineTests.setUp
    start=EngineTests.start
    report=EngineTests.report
    def buy(self,behavior='filled'):
        self.provider.mark=Decimal('100');self.provider.behavior=behavior
        self.start();self.engine.cycle()
        return self.provider.posts[0]['client_order_id']

    def test_partial_cancels_remainder_then_protects_exact_fill(self):
        cid=self.buy('partial')
        self.assertEqual(len(self.provider.deletes),1)
        self.assertEqual(self.provider.orders[cid]['status'],'canceled')
        self.assertFalse(self.engine.entries)
        self.assertFalse(self.report()['protection_issues'])
        self.assertEqual(self.provider.posts[1]['qty'],self.provider.orders[cid]['filled_qty'])
        self.engine.cycle();self.assertEqual(len(self.provider.posts),2)

    def test_take_profit_cancels_stop_before_exact_sell(self):
        self.buy();self.engine.pause();self.provider.mark=Decimal('105');self.engine.cycle()
        self.assertEqual([p['type'] for p in self.provider.posts],['limit','stop','market'])
        self.assertEqual(self.report()['positions']['AAPL']['qty'],'0E-9')
        self.assertEqual(len(self.provider.deletes),1)

    def test_time_exit_in_pause_and_stop_leaves_native_orders(self):
        self.buy();self.engine.pause();self.provider.now+=timedelta(minutes=61);self.engine.cycle()
        self.assertEqual(self.provider.posts[-1]['type'],'market')
        self.assertEqual(Decimal(self.report()['positions']['AAPL']['qty']),0)
        before=copy.deepcopy(self.provider.orders);self.engine.close()
        self.assertEqual(before,self.provider.orders)

    def test_stop_fill_during_cancel_never_sells_twice(self):
        self.buy();self.provider.now+=timedelta(minutes=61);self.provider.cancel_behavior='fill_race'
        self.engine.cycle();self.engine.cycle()
        self.assertEqual(len(self.provider.posts),2)
        self.assertEqual(Decimal(self.report()['positions']['AAPL']['qty']),0)

    def test_cancel_lost_after_acceptance_recovers_via_get(self):
        self.buy();self.provider.now+=timedelta(minutes=61);self.provider.cancel_behavior='timeout_after'
        self.engine.cycle();self.engine.cycle()
        self.assertEqual(len(self.provider.deletes),1);self.assertEqual(len(self.provider.posts),3)

    def test_cancel_lost_before_acceptance_does_not_duplicate_or_sell(self):
        self.buy();self.provider.now+=timedelta(minutes=61);self.provider.cancel_behavior='timeout_before'
        self.engine.cycle();self.engine.cycle()
        self.assertEqual(len(self.provider.deletes),1);self.assertEqual(len(self.provider.posts),2)
        self.assertFalse(self.engine.entries)

    def test_stop_rejected_blocks_entries(self):
        original=self.provider.submit
        def reject_stop(p,guard=None):
            self.provider.behavior='rejected' if p['type']=='stop' else 'filled'
            return original(p,guard)
        with patch.object(self.provider,'submit',reject_stop):self.buy()
        self.assertFalse(self.engine.entries);self.assertTrue(self.report()['protection_issues'])
        before=len(self.provider.posts);self.engine.cycle();self.assertEqual(len(self.provider.posts),before)

    def test_fraction_unavailable_blocks(self):
        with patch.object(self.provider,'assets',return_value={s:dict(a,fractionable=False) for s,a in self.provider.assets().items()}):
            self.provider.mark=Decimal('100');self.start();self.engine.cycle()
        self.assertFalse(self.provider.posts)

    def test_insufficient_cash_has_no_reservation_or_post(self):
        self.provider.cash=Decimal('1')
        # book must agree; initial synthetic budget is changed before binding in
        # this test's own database only, with no fabricated financial adjustment.
        with contexto_datos(self.engine.book.path.parent),self.engine.book.tx() as c:
            c.execute("UPDATE binding SET initial_cash='1',cash='1'")
        self.provider.mark=Decimal('100');self.start();result=self.engine.cycle()
        self.assertFalse(self.provider.posts)
        self.assertTrue(any('Efectivo' in r.get('reason','') for r in result['execution']))

    def test_ten_slots_include_fractional_reservations(self):
        self.provider.mark=Decimal('100');self.provider.behavior='accepted'
        self.provider.fixture_signals={s:self.provider.fixture_signals['AAPL'] for s in self.engine.settings.universe if s!='SPY'}
        self.start();self.engine.cycle();self.assertEqual(len(self.provider.posts),10)
        self.engine.cycle();self.assertEqual(len(self.provider.posts),10)
        with contexto_datos(self.engine.book.path.parent):
            self.assertLessEqual(Decimal(self.engine._risk(self.engine.last_snapshot)['reserved']),100)

    def test_restart_expired_stop_requires_manual_management(self):
        self.buy();self.engine.close()
        stop=self.provider.orders[self.provider.posts[1]['client_order_id']];stop['status']='expired'
        self.engine.begin(self.provider.config.account_id);self.engine.cycle()
        self.assertEqual(len(self.provider.posts),2);self.assertTrue(self.report()['protection_issues'])
        service=IntegratedService(Audit(self.root/'controls.sqlite3'),FixtureObserver(self.provider),engine=self.engine,clock=lambda:self.provider.now)
        try:
            result=service.control('manage','manual-user','manage-1234567890123456');self.assertTrue(result['ok'])
            self.engine.cycle();self.assertEqual(len(self.provider.posts),3)
            self.assertFalse(self.engine.entries);self.assertFalse(self.report()['protection_issues'])
        finally:service.close()

    def test_original_writer_kernel_lock_is_fenced(self):
        original=self.root/'legacy';original.mkdir()
        with contexto_datos(original):
            with self.assertRaises(PaperError):
                with ExistingLease(original):pass
        with ExistingLease(original):
            with self.assertRaises(TimeoutError):
                with contexto_datos(original,timeout=0):pass

    def test_precision_reconciliation_preserves_subcent_cash_and_fills(self):
        with contexto_datos(self.engine.book.path.parent),self.engine.book.tx() as c:
            c.execute("UPDATE binding SET initial_cash='1000.01000044202',cash='1000.01000044202'")
        self.start()
        self.assertEqual(self.report()['cash'],'1000.01000044202')
        self.assertFalse(self.report()['blocked'])

    def test_explicit_precision_review_only_clears_recorded_false_block(self):
        with contexto_datos(self.engine.book.path.parent),self.engine.book.tx() as c:
            c.execute("UPDATE binding SET initial_cash='1000.01000044202',cash='1000.01000044202',blocked=?",(BLOCK,))
        report=self.report();prior=self.root/'runtime/prior-review.json';prior.parent.mkdir(exist_ok=True)
        prior.write_text(json.dumps(dict(ledger_block=BLOCK,external_orders_sent=0,entries_activated=False,
            error='Discrepancia financiera confirmada en tres observaciones completas estables',cash=report['cash'],
            positions=report['positions'],remote_evidence=dict(cash='1000'))),encoding='utf-8')
        result=resolve_precision(self.engine,prior)
        self.assertFalse(result['balances_changed']);self.assertFalse(self.report()['blocked'])
        self.assertFalse(self.engine.entries)

    def test_connected_engine_evaluates_real_signal_path_in_offline_transport(self):
        # A simulation marked as connected exercises the exact connected branch;
        # the provider remains in-memory, never credentials or a real POST.
        self.engine.close();self.provider.synthetic=False;self.provider.mark=Decimal('100')
        engine=CandidateEngine(self.provider,settings(),clock=lambda:self.provider.now)
        authorization=Policy().authorization()
        try:
            with patch.object(engine,'policy_status',return_value=authorization):
                engine.begin(self.provider.config.account_id,True)
                signal=dict(Policy().signal(),observed_at=self.provider.now.isoformat(),valid_until=(self.provider.now+timedelta(minutes=1)).isoformat())
                result=engine.cycle({'AAPL':signal})
                self.assertEqual([o['type'] for o in self.provider.posts],['limit','stop'])
                self.assertTrue(next(r for r in result['ranking'] if r['symbol']=='AAPL')['policy_decision']['allowed'])
                self.assertTrue(all(r['policy_decision']['allowed'] is False for r in result['ranking'] if r['symbol'] not in {'AAPL','SPY'}))
                self.assertTrue(any(e['kind']=='entry_final_policy_check' for e in engine.status()['events']))
        finally:engine.close();self.provider.synthetic=True

    def test_daily_cache_restart_only_downloads_missing_days(self):
        provider=object.__new__(ManagedProvider);provider.config=self.config;provider.settings=settings();calls=[]
        market=self.provider.market();market['last_complete']='2026-11-13'
        def get(path,service='trade',**params):
            calls.append((path,params))
            return dict(quotes={'AAPL':self.provider.quote('AAPL')}) if 'quotes' in path else dict(bars={'AAPL':[dict(t=market['last_complete']+'T05:00:00Z',c=100,v=1)]})
        provider.get=get
        provider.data(['AAPL'],market);provider.data(['AAPL'],market)
        self.assertEqual(sum('bars' in p for p,_ in calls),1)
        other=object.__new__(ManagedProvider);other.config=self.config;other.settings=settings();other.get=get
        other.data(['AAPL'],market);self.assertEqual(sum('bars' in p for p,_ in calls),1)
        market['last_complete']='2026-11-16';other.data(['AAPL'],market)
        self.assertEqual([p['start'] for name,p in calls if 'bars' in name][-1],'2026-11-09')

    def test_fraction_transport_exact_day_contract_and_final_guard(self):
        from unittest.mock import MagicMock
        transport=ExitTransport(Config(ACCOUNT,'synthetic-key','synthetic-secret',root=self.root),settings())
        key,payload=self.engine._payload(self.provider.fixture_signals['AAPL']|{'symbol':'AAPL'},'2026-11-16',self.provider.quote('AAPL'))
        # Explicit fraction payload, with no real credential or network.
        payload=dict(symbol='AAPL',side='buy',type='limit',time_in_force='day',qty='.01',limit_price='100.00',
            order_class='simple',extended_hours=False,client_order_id=payload['client_order_id'])
        response=MagicMock(status=200);response.read.return_value=b'{"status":"accepted"}'
        connection=MagicMock();connection.getresponse.return_value=response
        guards=[]
        with patch('integrated.broker.http.client.HTTPSConnection',return_value=connection) as factory:
            transport.request('trade','POST','/v2/orders',payload,guard=lambda:guards.append(True))
            self.assertEqual(factory.call_args.args[0],'paper-api.alpaca.markets')
            args,kwargs=connection.request.call_args
            self.assertEqual(args,('POST','/v2/orders'));self.assertEqual(json.loads(kwargs['body']),payload)
            self.assertEqual(guards,[True])
            factory.reset_mock()
            def deny():raise PaperError('Sesión apagada')
            with self.assertRaises(PaperError):transport.request('trade','POST','/v2/orders',payload,guard=deny)
            factory.assert_not_called()
            with self.assertRaises(PaperError):transport.request('trade','POST','/v2/orders',dict(payload,time_in_force='gtc'),guard=lambda:None)
            previous_calls=connection.request.call_count
            connection.request.side_effect=OSError('synthetic timeout')
            with self.assertRaises(UncertainResponse):transport.request('trade','POST','/v2/orders',payload,guard=lambda:None)
            self.assertEqual(connection.request.call_count-previous_calls,1)  # No retry.

    def test_connected_final_guard_recalculates_net_cost_after_spread_change(self):
        self.provider.synthetic=False
        engine=CandidateEngine(self.provider,settings(),clock=lambda:self.provider.now)
        signal=dict(Policy().signal(),observed_at=self.provider.now.isoformat(),valid_until=(self.provider.now+timedelta(minutes=1)).isoformat())
        engine.entry_signals['intent']=signal
        quote=dict(self.provider.quote('AAPL'),bp='99.75',ap='100')
        try:
            with patch.object(engine,'policy_status',return_value=Policy().authorization()):
                engine._entry_signal_guard(dict(client_order_id='intent',limit_price='100.10'))
                with self.assertRaises(PaperError):engine._entry_signal_guard(dict(client_order_id='intent',limit_price='100.10'),quote)
        finally:engine.close();self.provider.synthetic=True


class Policy(unittest.TestCase):
    def signal(self):return dict(symbol='AAPL',probability_net=.9,expected_gross_bps=1000,spread_bps=2,
        quality_ok=True,fresh=True,accepted_validation=True,model_sha256='model')
    def authorization(self):return dict(authorized=True,version=VERSION,model_sha256='model',payoff_model_sha256='payoffs',
        payoff_bins=[dict(symbol='AAPL',probability_min=.8,probability_max=1,gross_lower_bound_bps=40)])

    def test_connected_can_accept_actual_criteria_with_independent_payoffs(self):
        result=decide(self.signal(),authorization=self.authorization())
        self.assertTrue(result['allowed']);self.assertEqual(result['net_expectation_bps'],'26')

    def test_connected_no_self_approved_signal_or_fabricated_expectancy(self):
        self.assertFalse(decide(self.signal())['allowed'])
        auth=self.authorization();auth['payoff_bins'][0]['gross_lower_bound_bps']=0
        self.assertFalse(decide(self.signal(),authorization=auth)['allowed'])

    def test_quality_stale_probability_and_model_rejections(self):
        for key,value in [('quality_ok',False),('fresh',False),('probability_net',.2),('probability_net',float('nan')),('model_sha256','other')]:
            with self.subTest(key=key,value=value):
                self.assertFalse(decide(dict(self.signal(),**{key:value}),authorization=self.authorization())['allowed'])


class DashboardFraction(unittest.TestCase):
    setUp=HTTPTests.setUp
    cleanup=HTTPTests.cleanup
    request=HTTPTests.request
    login=HTTPTests.login
    control=HTTPTests.control
    start=HTTPTests.start
    def test_http_fractional_roundtrip_partial_pause_disconnect_restart(self):
        self.provider.mark=Decimal('100');self.provider.behavior='partial';self.start()
        self.service.tick();self.assertEqual(len(self.provider.posts),2)
        self.assertFalse(self.engine.entries);self.assertFalse(self.engine.status()['protection_issues'])
        self.assertEqual(self.control('pause')[0],200)
        self.provider.disconnected=True;self.service.tick();self.provider.disconnected=False;self.service.tick()
        self.assertFalse(self.engine.entries)
        self.provider.behavior='timeout_after_fill';self.provider.now+=timedelta(minutes=61);self.service.tick()
        self.assertEqual(Decimal(self.engine.status()['positions']['AAPL']['qty']),0)
        self.assertEqual(self.control('stop')[0],200)
        self.engine.begin(self.provider.config.account_id);self.service.tick()
        self.assertFalse(self.engine.entries);self.assertFalse(self.engine.management)
        self.assertEqual(len(self.provider.posts),3);self.assertEqual(len(self.provider.deletes),2)


del EngineTests,HTTPTests
