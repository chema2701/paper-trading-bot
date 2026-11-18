from decimal import Decimal
from unittest import TestCase
from unittest.mock import patch

from execution.accounting_lock import contexto_datos
from integrated.legacy_spy import CID,PHRASE,QTY
from multiasset.ledger import encoded,stamp
from test_integrated_http import HTTPTests as HTTPFixture
from test_integrated import EngineTests as EngineFixture


class LegacyHTTP(TestCase):
    setUp=HTTPFixture.setUp
    cleanup=HTTPFixture.cleanup
    request=HTTPFixture.request
    login=HTTPFixture.login
    control=HTTPFixture.control

    def seed(self):
        buy=dict(symbol='SPY',qty=QTY,side='buy',type='market',time_in_force='day',order_class='simple',extended_hours=False,client_order_id='imported-buy')
        self.provider.orders['imported-buy']=dict(buy,id='original-spy',status='new',filled_qty='0',filled_avg_price=None)
        self.provider.fill('imported-buy',QTY,'761.826');self.provider.mark=Decimal('732')
        with contexto_datos(self.engine.book.path.parent),self.engine.book.tx() as conn:
            conn.execute('INSERT INTO ma_orders(client_order_id,intent_key,symbol,side,request,status,updated_at) VALUES(?,?,?,?,?,?,?)',('imported-buy','legacy','SPY','buy',encoded(buy),'prepared',stamp()))

    def review(self):return self.request('/api/legacy-spy','POST',dict(action='review'))
    def confirm(self,ticket,phrase=PHRASE):return self.request('/api/legacy-spy','POST',dict(action='confirm',confirmation=phrase,challenge=ticket['challenge']))

    def test_partial_confirmed_only_once_and_restart(self):
        self.seed();self.assertEqual(self.review()[0],401);self.login()
        self.assertEqual(self.request('/api/legacy-spy','POST',{'action':'review'},{'X-CSRF-Token':''})[0],403)
        code,ticket,_=self.review();self.assertEqual(code,200,ticket);self.assertEqual(ticket['preview']['qty'],QTY)
        self.assertEqual(self.confirm(ticket,'NO')[0],409);self.assertFalse(self.provider.posts)
        self.provider.behavior='partial';code,result,_=self.confirm(ticket);self.assertEqual(code,200,result)
        self.assertEqual(result['status'],'partially_filled');self.assertEqual(self.confirm(ticket)[0],409)
        self.assertIsNone(self.review()[1]['challenge']);self.engine.close()
        leftover=self.provider.quantities['SPY'];self.provider.fill(CID,str(leftover),'732');code,review,_=self.review()
        self.assertEqual(code,200,review);self.assertEqual(Decimal(review['preview']['qty']),0);self.assertEqual(review['preview']['prior_status'],'filled')
        self.assertEqual(review['preview']['fills'],3);self.assertEqual(len(self.provider.posts),1);self.assertFalse(self.engine.entries)
        self.assertEqual(len(list((self.engine.config.root/'runtime/spy-review-backups').glob('*/account.sqlite3'))),1)

    def test_lost_response_recovered_by_get(self):
        self.seed();self.login();ticket=self.review()[1];self.provider.behavior='timeout_after_fill';code,result,_=self.confirm(ticket)
        self.assertEqual(code,200,result);self.assertEqual(result['status'],'filled');self.assertFalse(self.review()[1]['challenge']);self.assertEqual(len(self.provider.posts),1)

    def test_expiry_closed_market_and_reprice(self):
        self.seed();self.login();self.provider.open=False;self.assertFalse(self.review()[1]['challenge']);self.provider.open=True
        ticket=self.review()[1];self.provider.mark-=1;self.assertEqual(self.confirm(ticket)[0],409)
        ticket=self.review()[1]
        with patch.object(self.service,'monotonic',return_value=self.service.monotonic()+121):self.assertEqual(self.confirm(ticket)[0],409)
        self.assertFalse(self.provider.posts)

    def test_pause_observer_and_disarm_entries(self):
        self.login();self.control('observe');self.assertTrue(self.control('start')[1]['ok'])
        self.assertTrue(self.control('pause_observation','pause-observe-1234567890')[1]['ok']);self.assertFalse(self.engine.entries);self.assertTrue(self.engine.management);self.assertFalse(self.service.observer.enabled)


class Reentry(TestCase):
    setUp=EngineFixture.setUp

    def test_new_lot_after_completed_fraction(self):
        from datetime import timedelta
        self.provider.mark=Decimal('100');self.engine.begin(self.provider.config.account_id,True);self.engine.cycle()
        self.provider.mark=Decimal('105');self.engine.cycle();self.assertEqual(self.provider.quantities['AAPL'],0)
        self.provider.now+=timedelta(days=1);self.provider.mark=Decimal('150');self.engine.enable(self.provider.config.account_id);self.engine.cycle()
        self.assertEqual([p['type'] for p in self.provider.posts],['limit','stop','market','limit','stop'])
        self.assertEqual(self.provider.posts[-1]['stop_price'],'147.00')


class Route(TestCase):
    def test_private_route_and_conflicts(self):
        from integrated.mobile import inspect
        base=dict(Web={'host.tail123.ts.net:443':{'Handlers':{'/':{'Proxy':'http://127.0.0.1:8787'}}}},TCP={'443':{'HTTPS':True}})
        self.assertEqual(inspect(base),('https://host.tail123.ts.net:8443',False))
        with self.assertRaises(ValueError):inspect(dict(base,AllowFunnel={'host.tail123.ts.net:8443':True}))
        with self.assertRaises(ValueError):inspect(dict(base,TCP={'8443':{'TCPForward':'127.0.0.1:1'}}))
