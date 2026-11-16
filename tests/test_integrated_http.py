"""Real local HTTP + synthetic broker. All non-loopback networking is forbidden."""
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from broker.alpaca_paper import Config
from dashboard.auth import create_auth
from integrated.audit import Audit
from integrated.engine import CandidateEngine
from integrated.fixtures import FixtureObserver
from integrated.profile import settings
from integrated.server import IntegratedServer,SessionAuth
from integrated.service import IntegratedService
from integrated.simulation import ACCOUNT,SimulatedProvider,bootstrap


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);root=Path(self.temp.name)
        self.provider=SimulatedProvider(Config(ACCOUNT,root=root));bootstrap(self.provider)
        self.engine=CandidateEngine(self.provider,settings(True),clock=lambda:self.provider.now)
        self.service=IntegratedService(Audit(root/'controls.sqlite3'),FixtureObserver(self.provider),engine=self.engine,clock=lambda:self.provider.now)
        authfile=root/'auth.local.json';create_auth(authfile,'synthetic-test-password-only')
        self.auth=SessionAuth(authfile)
        self.server=IntegratedServer(0,self.service,self.auth)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.addCleanup(self.cleanup)
        self.cookie='';self.csrf=''

    def cleanup(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.service.close()

    def request(self,path,method='GET',body=None,headers=None):
        c=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=30)
        h={'Origin':self.server.origin,'Cookie':self.cookie,'X-CSRF-Token':self.csrf}
        if body is not None:h['Content-Type']='application/json'
        h.update(headers or {})
        c.request(method,path,body=json.dumps(body) if body is not None else None,headers=h)
        r=c.getresponse();data=r.read();response_headers=dict(r.getheaders());status=r.status;c.close()
        return status,json.loads(data) if response_headers.get('Content-Type','').startswith('application/json') else data,response_headers

    def login(self):
        status,data,h=self.request('/api/session/login','POST',{'password':'synthetic-test-password-only'})
        self.assertEqual(status,200);self.cookie=h['Set-Cookie'].split(';')[0];self.csrf=data['csrf']

    def control(self,action,key=None):
        return self.request('/api/control','POST',dict(action=action,id=key or action+'-1234567890123456'))

    def start(self):
        self.login();self.assertEqual(self.control('observe')[0],200);self.assertEqual(self.control('start')[0],200)

    def test_requires_auth_and_csrf_and_exact_origin(self):
        self.assertEqual(self.request('/api/state')[0],401)
        self.login()
        self.assertEqual(self.request('/api/control','POST',dict(action='start',id='0123456789012345'),{'X-CSRF-Token':''})[0],403)
        self.assertEqual(self.request('/api/control','POST',{}, {'Origin':'https://evil.example'})[0],403)
        self.assertFalse(self.engine.entries)

    def test_e2e_double_click_pause_stop_across_threads(self):
        self.start();self.assertTrue(self.engine.entries)
        self.assertEqual(self.control('start')[0],200)
        self.service.tick();self.assertEqual(len(self.provider.posts),1)
        self.assertEqual(self.control('pause')[0],200);self.assertFalse(self.engine.entries);self.assertTrue(self.engine.management)
        self.assertEqual(self.control('stop')[0],200);self.assertIsNone(self.engine.session)
        self.assertTrue(any(o['type']=='stop' and o['status']=='new' for o in self.provider.orders.values()))

    def test_login_loss_and_second_session_authorization(self):
        self.start();first_cookie=self.cookie
        self.login()
        self.assertNotEqual(self.cookie,first_cookie)
        self.assertEqual(self.control('pause')[0],409)
        self.cookie=first_cookie
        token=first_cookie.split('=',1)[1];self.csrf=self.auth.get(token)['csrf']
        self.assertEqual(self.request('/api/session/logout','POST',{})[0],200)
        self.assertFalse(self.engine.entries);self.assertTrue(self.engine.management)

    def test_refresh_get_cannot_activate_and_hosts_rejected(self):
        self.login()
        for _ in range(3):self.assertEqual(self.request('/api/state')[0],200)
        self.assertFalse(self.engine.entries);self.assertIsNone(self.engine.session)
        self.assertEqual(self.request('/api/state',headers={'Host':'evil.example'})[0],403)
        self.assertEqual(self.request('/api/control')[0],404)

    def test_neural_embedding_and_security_headers(self):
        status,body,h=self.request('/neural/')
        self.assertEqual(status,200);self.assertIn(b'/neural/app.js',body)
        self.assertEqual(h['X-Frame-Options'],'SAMEORIGIN')
        self.assertIn("frame-ancestors 'self'",h['Content-Security-Policy'])
        self.assertEqual(self.request('/')[2]['X-Frame-Options'],'DENY')
        self.assertIn(b'/neural/api/state',self.request('/neural/app.js')[1])

    def test_missing_recent_data_and_closed_market(self):
        self.login()
        status,b,_=self.control('start');self.assertEqual(status,409)
        self.assertIn('Datos auténticos recientes',b['error'])
        self.control('observe');self.provider.open=False
        status,b,_=self.control('start','start-closed-123456789')
        self.assertEqual(status,409);self.assertIn('Mercado cerrado',b['error'])


if __name__=='__main__':unittest.main()
