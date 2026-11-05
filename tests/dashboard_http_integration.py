"""Loopback-only integration. Blocks all external connections and database access."""
import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

repo, output = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
output.mkdir(parents=True,exist_ok=False)
sys.path[:0]=[str(repo),str(repo/'tests')]
tempfile.tempdir=str(output)


def audit(event,args):
    def write(path):
        if not isinstance(path,int) and not Path(os.fsdecode(path)).resolve().is_relative_to(output):
            raise PermissionError('Escritura fuera de datos sintéticos')
    if event=='sqlite3.connect' or event in {'subprocess.Popen','os.system','os.exec','os.posix_spawn'}:
        raise PermissionError('Proceso/base no permitidos')
    if event in {'socket.bind','socket.connect'}:
        address=args[1]
        if not isinstance(address,tuple) or address[0]!='127.0.0.1':
            raise PermissionError('Solo loopback en integración')
    if event=='open':
        path,mode,flags=args
        if (mode and any(c in mode for c in 'wax+')) or flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_APPEND|os.O_TRUNC):write(path)
    elif event in {'os.mkdir','os.remove','os.rmdir','os.chmod'}:write(args[0])
    elif event=='os.rename':write(args[0]);write(args[1])


sys.addaudithook(audit)
from dashboard.auth import Auth,create_auth
from dashboard.server import DashboardServer
from dashboard.service import AnalysisService
from dashboard.sources import DemoSource
from multiasset.settings import Settings,example

PASSWORD='solo-integracion-local-aislada'


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        path=self.root/'auth.local.json';create_auth(path,PASSWORD)
        self.source=DemoSource(Settings.parse(example()))
        self.service=AnalysisService(self.source,self.source.settings,initial=self.source.fetch())
        self.server=DashboardServer(0,self.service,Auth(path))
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.05},daemon=True)
        self.thread.start();self.service.start_worker()
        self.origin=f'http://127.0.0.1:{self.server.server_port}'
        self.cookie='';self.csrf=''

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.service.close();self.thread.join(2);self.temp.cleanup()

    def request(self,method,path,body=None,headers=None):
        connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
        h={'Origin':self.origin,'Content-Type':'application/json'}
        if self.cookie:h['Cookie']=self.cookie
        if self.csrf:h['X-CSRF-Token']=self.csrf
        if headers:h.update(headers)
        payload=None if body is None else json.dumps(body)
        try:
            connection.request(method,path,body=payload,headers=h)
            response=connection.getresponse();raw=response.read();status=response.status;out=dict(response.getheaders())
            return status,out,raw
        finally:connection.close()

    def login(self):
        status,headers,body=self.request('POST','/api/session/login',dict(password=PASSWORD))
        self.assertEqual(status,200)
        self.cookie=headers['Set-Cookie'].split(';')[0];self.csrf=json.loads(body)['csrf']
        return headers

    def test_static_and_auth_gate_and_no_cache(self):
        status,headers,body=self.request('GET','/')
        self.assertEqual(status,200);self.assertIn(b'Observatorio',body)
        self.assertIn("script-src 'self'",headers['Content-Security-Policy'])
        self.assertEqual(self.request('GET','/api/state')[0],401)
        headers=self.login()
        self.assertIn('HttpOnly',headers['Set-Cookie']);self.assertIn('SameSite=Strict',headers['Set-Cookie'])
        status,headers,body=self.request('GET','/api/state')
        self.assertEqual(status,200);self.assertEqual(headers['Cache-Control'],'no-store')
        state=json.loads(body);self.assertEqual(len(state['ranking']),45)
        self.assertFalse(state['risk']['entries_enabled']);self.assertNotIn(PASSWORD,body.decode())
        self.assertNotIn('Access-Control-Allow-Origin',headers)

    def test_csrf_and_origin_control_start_pause(self):
        self.login()
        self.assertEqual(self.request('POST','/api/analysis/start',{},headers={'X-CSRF-Token':''})[0],403)
        self.assertEqual(self.request('POST','/api/analysis/start',{},headers={'Origin':'http://evil.invalid'})[0],403)
        self.assertFalse(self.service.enabled)
        self.assertEqual(self.request('POST','/api/analysis/start',{})[0],200)
        self.assertTrue(self.service.enabled)
        self.assertEqual(self.request('POST','/api/analysis/pause',{})[0],200)
        self.assertFalse(self.service.enabled)

    def test_many_clients_do_not_duplicate_alpaca_reads(self):
        self.login();before=self.source.calls
        for _ in range(12):
            self.assertEqual(self.request('GET','/api/state')[0],200)
            self.assertEqual(self.request('GET','/api/history/SPY')[0],200)
        self.assertEqual(self.source.calls,before)

    def test_orders_have_no_mutation_routes(self):
        self.login()
        for method,path in [('POST','/api/orders'),('POST','/api/orders/cancel'),('DELETE','/api/orders/x'),('PATCH','/api/orders/x'),('PUT','/api/orders/x')]:
            self.assertIn(self.request(method,path,{})[0],{404,405})
        self.assertFalse(self.service.enabled)

    def test_no_path_traversal_or_config_download(self):
        self.login()
        for path in ['/../config/dashboard-auth.local.json','/%2e%2e/config/alpaca-paper.local.json','/.git/config','/api/history/../../config']:
            self.assertEqual(self.request('GET',path)[0],404)
        self.assertEqual(self.request('GET','/api/state',headers={'Host':'evil.invalid'})[0],403)

    def test_logout_invalidates_session(self):
        self.login()
        self.assertEqual(self.request('POST','/api/session/logout',{})[0],200)
        self.assertEqual(self.request('GET','/api/state')[0],401)

    def test_bad_password_rate_limit_and_invalid_body(self):
        for _ in range(5):self.assertEqual(self.request('POST','/api/session/login',dict(password='wrong'))[0],401)
        self.assertEqual(self.request('POST','/api/session/login',dict(password=PASSWORD))[0],429)
        self.assertEqual(self.request('POST','/api/session/login',{},headers={'Content-Type':'text/plain'})[0],400)

    def test_secure_cookie_for_future_private_https_origin(self):
        self.server.origin='https://private.example.invalid';self.server.secure=True;self.origin=self.server.origin
        headers=self.login();self.assertIn('; Secure',headers['Set-Cookie'])

    def test_only_loopback_listener_and_bounded_history(self):
        self.assertEqual(self.server.server_address[0],'127.0.0.1');self.login()
        status,_,body=self.request('GET','/api/history/SPY')
        self.assertEqual(status,200);self.assertEqual(len(json.loads(body)['bars']),240)
        self.assertEqual(self.request('GET','/api/history/BTCUSD')[0],404)


suite=unittest.defaultTestLoader.loadTestsFromTestCase(HTTPTests)
result=unittest.TextTestRunner(verbosity=2,stream=sys.stdout).run(suite)
print(json.dumps(dict(tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),external_network_blocked=True)))
sys.exit(0 if result.wasSuccessful() else 1)
