"""Loopback/auth integration; market data are clearly software fixtures."""
import http.client
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from dashboard.auth import Auth,create_auth
from dashboard.server import DashboardServer
from multiasset.settings import Settings,example
from observation.service import ObservationService
from observation.source import ObservationSource
from observation.tests.test_observation import Clock,FixtureClient,MODEL

PASSWORD='only-temporary-observation-http-test'


class ObservationHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.clock=Clock()
        auth_path=self.root/'auth.local.json';create_auth(auth_path,PASSWORD)
        self.source=ObservationSource('unused-software-credentials',Settings.parse(example()),MODEL,self.root/'data',clock=self.clock,client_factory=FixtureClient)
        self.service=ObservationService(self.source,self.source.settings)
        self.server=DashboardServer(0,self.service,Auth(auth_path))
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.02},daemon=True);self.thread.start()
        self.service.start_worker();self.origin='http://127.0.0.1:'+str(self.server.server_port)
        self.cookie='';self.csrf=''
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.service.close();self.thread.join(2);self.temp.cleanup()
    def request(self,method,path,body=None,headers=None):
        c=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
        h={'Origin':self.origin,'Content-Type':'application/json'}
        if self.cookie:h['Cookie']=self.cookie
        if self.csrf:h['X-CSRF-Token']=self.csrf
        h.update(headers or {})
        try:
            c.request(method,path,body=json.dumps(body) if body is not None else None,headers=h)
            r=c.getresponse();return r.status,dict(r.getheaders()),r.read()
        finally:c.close()
    def login(self):
        status,h,b=self.request('POST','/api/session/login',dict(password=PASSWORD));self.assertEqual(status,200)
        self.cookie=h['Set-Cookie'].split(';')[0];self.csrf=json.loads(b)['csrf'];return h
    def activate(self):
        self.assertEqual(self.request('POST','/api/analysis/start',{})[0],200)
        end=time.monotonic()+4
        while time.monotonic()<end:
            state=self.service.state()
            if state['refresh']['count']:
                return state
            time.sleep(.02)
        self.fail('Observation worker did not complete fixture cycle')
    def test_authenticated_paused_start_has_no_market_request_or_journal(self):
        self.assertEqual(self.request('GET','/api/state')[0],401)
        h=self.login();self.assertIn('HttpOnly',h['Set-Cookie']);self.assertIn('SameSite=Strict',h['Set-Cookie'])
        status,h,b=self.request('GET','/api/state');state=json.loads(b)
        self.assertEqual(status,200);self.assertEqual(h['Cache-Control'],'no-store')
        self.assertFalse(state['refresh']['enabled']);self.assertIsNone(self.source.client)
        self.assertFalse((self.root/'data').exists());self.assertFalse(state['model_observation']['executor_connected'])
    def test_csrf_origin_and_manual_activation_then_pause(self):
        self.login()
        self.assertEqual(self.request('POST','/api/analysis/start',{},headers={'X-CSRF-Token':''})[0],403)
        self.assertEqual(self.request('POST','/api/analysis/start',{},headers={'Origin':'http://evil.invalid'})[0],403)
        state=self.activate();self.assertEqual(state['model_observation']['summary']['registered'],2)
        self.assertEqual(self.request('POST','/api/analysis/pause',{})[0],200)
        state=json.loads(self.request('GET','/api/state')[2]);self.assertFalse(state['refresh']['enabled'])
        p=next(r['prediction'] for r in state['model_observation']['rows'] if r['prediction']);self.assertTrue(p['stale'])
    def test_screen_reads_share_cache_and_do_not_query_alpaca(self):
        self.login();self.activate();calls=len(self.source.client.calls)
        for _ in range(10):
            self.assertEqual(self.request('GET','/api/state')[0],200)
            self.assertEqual(self.request('GET','/api/history/AAPL')[0],200)
        self.assertEqual(len(self.source.client.calls),calls)
    def test_no_order_route_or_browser_parameter_override(self):
        self.login()
        for method,path in [('POST','/api/orders'),('DELETE','/api/orders/1'),('POST','/api/model/train'),('POST','/api/model/configure')]:
            self.assertIn(self.request(method,path,dict(policy='trade',threshold=.1))[0],{404,405})
        self.activate();self.assertEqual(self.source.frozen['thresholds']['mlp'],1.01)
        self.assertFalse(self.service.state()['risk']['entries_enabled'])
    def test_prediction_not_outcome_and_future_evaluation_visible(self):
        self.login();state=self.activate();before=state['model_observation']['summary'];self.assertEqual(before['evaluated'],0)
        self.clock.advance(minutes=6);self.assertTrue(self.service.refresh_once())
        state=json.loads(self.request('GET','/api/state')[2]);self.assertEqual(state['model_observation']['summary']['evaluated'],2)
        self.assertTrue(state['model_observation']['recent_outcomes'])
        self.assertFalse(state['finance']['verified']);self.assertIsNone(state['finance']['positions'])
    def test_existing_chart_correction_and_model_labels_served(self):
        status,_,html=self.request('GET','/');self.assertEqual(status,200)
        for marker in ['P(subida 5m)','P(neto positivo)','NO OPERAR','Puntuación de reglas']:
            self.assertIn(marker.encode('utf-8'),html)
        _,_,js=self.request('GET','/app.js')
        self.assertIn(b"$('chart').setAttribute('hidden','')",js)
        self.assertIn(b"$('chart').toggleAttribute('hidden',rows.length<2)",js)
        self.assertIn(b'renderModelFreshness()',js)
    def test_private_https_origin_keeps_secure_cookie(self):
        self.server.origin='https://phone.tailnet.example';self.server.secure=True;self.origin=self.server.origin
        h=self.login();self.assertIn('; Secure',h['Set-Cookie'])
        self.assertEqual(self.server.server_address[0],'127.0.0.1')
    def test_logout_and_no_config_or_raw_download(self):
        self.login()
        for path in ['/observation-data/default/journal.jsonl','/config/alpaca-paper.local.json','/research/experiments/v1-iex-20261108/bundle.joblib']:
            self.assertEqual(self.request('GET',path)[0],404)
        self.assertEqual(self.request('POST','/api/session/logout',{})[0],200)
        self.assertEqual(self.request('GET','/api/state')[0],401)


if __name__=='__main__':unittest.main()