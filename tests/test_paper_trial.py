"""Manual PAPER trial and benchmark inventory; no external broker or credentials."""
import copy
import json
import tempfile
import unittest
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from broker.alpaca_paper import PaperError
from integrated import trial
from integrated.policy import decide, validation_status
from integrated.profile import session_profile
from multiasset.ledger import encoded, stamp
from execution.accounting_lock import contexto_datos
from test_integrated import EngineTests as EngineFixture
from test_integrated_http import HTTPTests as HTTPFixture


def receipt(root, account):
    body = dict(version=trial.VERSION, mode='experimental_paper', account_id=account,
        model_sha256=trial.MODEL_SHA, authorized_on='2026-11-18',
        allow_unvalidated_strategy=True, manual_activation_required=True,
        per_entry_usd=10, max_positions=10, spy_reference_only=True,
        legacy_spy_managed=False, reference_order=trial.REFERENCE_ORDER,
        reference_qty=trial.REFERENCE_QTY, reference_cost=trial.REFERENCE_COST)
    path=root/'config/paper-trial.local.json';path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(body),encoding='utf-8')
    return path


class Policy(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.path=receipt(self.root,'test-account')
        self.auth=validation_status(self.root,'test-account')
        self.signal=dict(symbol='AAPL',probability_net=.9,spread_bps=8,quality_ok=True,
            fresh=True,model_sha256=trial.MODEL_SHA)

    def test_trial_is_not_scientific_acceptance_or_expected_payoff(self):
        self.assertTrue(self.auth['authorized']);self.assertFalse(self.auth['strategy_validated'])
        decision=decide(self.signal,authorization=self.auth)
        self.assertTrue(decision['allowed']);self.assertIsNone(decision['net_expectation_bps'])
        self.assertFalse(session_profile(self.auth)['expected_return_required'])

    def test_receipt_cannot_raise_limits_or_bind_another_account(self):
        self.assertFalse(validation_status(self.root,'another-account')['authorized'])
        for key,value in [('per_entry_usd',100),('legacy_spy_managed',True),('manual_activation_required',False),('model_sha256','changed')]:
            body=json.loads(self.path.read_text());body[key]=value;self.path.write_text(json.dumps(body))
            self.assertFalse(validation_status(self.root,'test-account')['authorized'])
            receipt(self.root,'test-account')

    def test_trial_rejects_spy_stale_bad_quality_and_model(self):
        for changes in [dict(symbol='SPY'),dict(probability_net=.79),dict(probability_net=float('nan')),
            dict(probability_net=1.01),dict(spread_bps=-1),dict(fresh=False),
            dict(quality_ok=False),dict(model_sha256='another'),dict(model_sha256=None)]:
            self.assertFalse(decide(dict(self.signal,**changes),authorization=self.auth)['allowed'],changes)

    def test_no_receipt_keeps_original_unvalidated_policy_blocked(self):
        self.path.unlink()
        self.assertFalse(validation_status(self.root)['authorized'])


class ConnectedContract(unittest.TestCase):
    """Exercise the connected decision branch with a wholly local fake provider."""
    setUp=EngineFixture.setUp

    def configure_trial(self):
        receipt(self.root,self.config.account_id)
        # The provider remains an in-memory object. This toggles only the branch
        # under test after construction, and can never instantiate an HTTP client.
        self.provider.synthetic=False
        self.engine.browser_entry_guard=lambda:None

    def seed_spy(self):
        cid=trial.REFERENCE_ORDER
        buy=dict(symbol='SPY',qty=trial.REFERENCE_QTY,side='buy',type='market',time_in_force='day',
            order_class='simple',extended_hours=False,client_order_id=cid)
        self.provider.orders[cid]=dict(buy,id='original-spy',status='new',filled_qty='0',filled_avg_price=None)
        self.provider.fill(cid,trial.REFERENCE_QTY,'761.826')
        with contexto_datos(self.engine.book.path.parent),self.engine.book.tx() as c:
            c.execute('INSERT INTO ma_orders(client_order_id,intent_key,symbol,side,request,status,updated_at) VALUES(?,?,?,?,?,?,?)',
                (cid,'demo-spy-10-20261104','SPY','buy',encoded(buy),'prepared',stamp()))

    def signal(self):
        return dict(observed_at=self.provider.now.isoformat(),valid_until=(self.provider.now+timedelta(seconds=60)).isoformat(),
            probability_net=.9,model_sha256=trial.MODEL_SHA,quality_ok=True)

    def test_legacy_spy_stays_accounted_and_only_own_fraction_is_managed(self):
        self.seed_spy();self.configure_trial();self.provider.mark=Decimal('100')
        self.engine.begin(self.config.account_id)
        self.assertFalse(self.engine.entries);self.assertFalse(self.provider.posts)
        status=self.engine.status();self.assertFalse(status['protection_issues'])
        self.assertTrue(status['reference_inventory']['exempt_from_owned_protection'])
        with contexto_datos(self.engine.book.path.parent):
            self.assertEqual(self.engine._risk(self.engine.last_snapshot)['positions'],1)
        self.engine.enable(self.config.account_id)
        result=self.engine.cycle({'AAPL':self.signal(),'SPY':self.signal()})
        self.assertEqual(result['policy'],trial.VERSION)
        self.assertEqual([p['type'] for p in self.provider.posts],['limit','stop'])
        self.assertTrue(all(p['symbol']=='AAPL' for p in self.provider.posts))
        self.assertEqual(self.provider.quantities['SPY'],Decimal(trial.REFERENCE_QTY))
        self.engine.pause();self.provider.now+=timedelta(minutes=61)
        self.engine.cycle()
        self.assertEqual(self.provider.posts[-1]['type'],'market')
        self.assertTrue(all(p['symbol']!='SPY' for p in self.provider.posts))
        self.assertEqual(self.provider.quantities['SPY'],Decimal(trial.REFERENCE_QTY))
        self.assertEqual(self.engine.status()['positions']['SPY']['cost'],trial.REFERENCE_COST)

    def test_changed_reference_and_unprotected_other_assets_remain_blocked(self):
        self.seed_spy();self.configure_trial();self.engine.begin(self.config.account_id)
        report=self.engine.status()
        changed=copy.deepcopy(report);changed['positions']['SPY']['qty']='0.02'
        self.assertTrue(any(x.startswith('SPY:') for x in self.engine.protection_issues(changed)))
        changed=copy.deepcopy(report);changed['orders'][0]['client_order_id']='another-lot'
        self.assertTrue(any(x.startswith('SPY:') for x in self.engine.protection_issues(changed)))
        changed=copy.deepcopy(report);changed['positions']['MSFT']=dict(qty='1',cost='100',realized='0')
        self.assertTrue(any(x.startswith('MSFT:') for x in self.engine.protection_issues(changed)))

    def test_receipt_revocation_blocks_before_post_and_restart_stays_off(self):
        self.configure_trial();self.provider.mark=Decimal('100');self.engine.begin(self.config.account_id)
        self.engine.enable(self.config.account_id)
        signal=dict(self.signal(),symbol='AAPL',spread_bps=1,fresh=True)
        key,payload=self.engine._payload(signal,'2026-11-16',self.provider.quote('AAPL'))
        (self.root/'config/paper-trial.local.json').unlink()
        with self.assertRaises(PaperError):self.engine._entry_signal_guard(payload,self.provider.quote('AAPL'))
        self.assertFalse(self.provider.posts)
        self.engine.close();receipt(self.root,self.config.account_id);self.engine.begin(self.config.account_id)
        self.assertFalse(self.engine.entries);self.assertFalse(self.engine.management)

    def test_spy_sale_requires_no_orders_even_with_forged_confirmation(self):
        self.configure_trial()
        from integrated.legacy_spy import action
        class Service:pass
        service=Service();service.engine=self.engine
        with self.assertRaisesRegex(PaperError,'exclusivamente referencia'):
            action(service,'test',dict(action='confirm',confirmation='forged',challenge='forged'))
        self.assertFalse(self.provider.posts)


class TrialHTTP(unittest.TestCase):
    setUp=HTTPFixture.setUp
    cleanup=HTTPFixture.cleanup
    request=HTTPFixture.request
    login=HTTPFixture.login
    control=HTTPFixture.control
    seed_spy=ConnectedContract.seed_spy

    def test_manual_activation_reference_preservation_and_sale_rejection(self):
        self.root=self.engine.config.root;self.config=self.engine.config
        self.seed_spy();receipt(self.root,self.config.account_id);self.provider.synthetic=False
        self.provider.mark=Decimal('100')
        observer=self.service.observer;original_state=observer.state
        def contract_observation():
            state=original_state();snap=state['model_observation']
            # Entire test uses an in-memory provider with zero credentials.
            # Inject the observer contract, not an approved production fixture.
            snap['mode']='offline_contract_test_only';snap['model_sha256']=trial.MODEL_SHA
            snap['rows']=[dict(symbol='AAPL',prediction=dict(stale=False,p_net=.9,
                issued_at=self.provider.now.isoformat(),valid_until=(self.provider.now+timedelta(seconds=60)).isoformat()))]
            return state
        with patch.object(observer,'state',side_effect=contract_observation):
            self.login();self.control('observe')
            code,result,_=self.control('preflight');self.assertEqual(code,200,result)
            self.assertTrue(all(c['ok'] for c in result['checks']),result)
            self.assertFalse(self.provider.posts)
            state=self.request('/api/state')[1]
            self.assertTrue(state['can_start']);self.assertFalse(state['policy']['strategy_validated'])
            self.assertEqual(state['profile']['execution_policy'],trial.VERSION)
            self.assertFalse(state['operations']['entries_enabled'])
            code,result,_=self.control('start');self.assertEqual(code,200,result)
            self.assertTrue(result['entries_enabled']);self.assertFalse(self.provider.posts)
            self.service.tick()
            self.assertEqual([p['type'] for p in self.provider.posts],['limit','stop'])
            self.assertTrue(all(p['symbol']=='AAPL' for p in self.provider.posts))
            self.control('stop')
            code,review,_=self.request('/api/legacy-spy','POST',dict(action='review'))
            self.assertEqual(code,200,review);self.assertIsNone(review['challenge'])
            code,result,_=self.request('/api/legacy-spy','POST',dict(action='confirm',confirmation='forged',challenge='forged'))
            self.assertEqual(code,409,result);self.assertIn('referencia',result['error'])
            self.assertEqual(self.provider.quantities['SPY'],Decimal(trial.REFERENCE_QTY))
            self.assertEqual(len(self.provider.posts),2)


if __name__=='__main__':unittest.main()
