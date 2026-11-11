"""Software fixtures only; no historical test, real market, portfolio or original journal."""
import copy
import http.client
import json
import shutil
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from dashboard.auth import Auth, create_auth
from multiasset.settings import Settings, example
from neural_view.capture import VerifiedCapture, member
from neural_view.model import Inspector
from neural_view.server import ConsultationServer
from neural_view.service import ConsultationService
from observation.capture import capture
from observation.common import EXPECTED_MODEL_SHA, ObservationError, canonical, digest, read_json, sha, stamp
from observation.model import FrozenPredictor
from observation.protocol import load
from observation.source import ObservationSource
from observation.tests.test_observation import Clock, FixtureClient
from research.predictive.features import FEATURES

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT/'research/experiments/v1-iex-20261108'
PASSWORD = 'ephemeral-software-neural-http-test'


class FixtureCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='neural-software-')
        cls.root = Path(cls.temp.name)
        cls.clock = Clock()
        cls.settings = Settings.parse(example())
        source = ObservationSource('unused-software-credentials', cls.settings, RUN, cls.root/'journal',
            clock=cls.clock, client_factory=FixtureClient)
        source.fetch()
        capture(source.directory, cls.root/'pending', RUN, at=cls.clock)
        cls.clock.advance(minutes=6)
        source.fetch()
        capture(source.directory, cls.root/'evaluated', RUN, at=cls.clock)
        source.close()
        cls.pending = VerifiedCapture(cls.root/'pending', _software_fixture=True)
        cls.evaluated = VerifiedCapture(cls.root/'evaluated', _software_fixture=True)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def service(self, cap=None):
        return ConsultationService(self.settings, RUN, cap, clock=self.clock)


class ModelTests(FixtureCase):
    def test_real_independent_models_scaler_and_calibrators(self):
        i = Inspector(RUN)
        self.assertEqual(set(i.networks), {'up_5m', 'net_positive'})
        self.assertTrue(all(n['sizes']==[15,16,8,1] for n in i.networks.values()))
        self.assertIsNot(i.bundle['models']['up_5m'], i.bundle['models']['net_positive'])
        self.assertIsNot(i.bundle['calibrators']['up_5m'], i.bundle['calibrators']['net_positive'])
        self.assertFalse(np.array_equal(i.bundle['models']['up_5m'].coefs_[0],i.bundle['models']['net_positive'].coefs_[0]))
        self.assertNotEqual(i.networks['up_5m']['calibration'], i.networks['net_positive']['calibration'])

    def test_every_recorded_fixture_vector_matches_existing_inference(self):
        i = Inspector(RUN)
        for record in self.evaluated.records:
            if record['kind']!='prediction':
                continue
            p = record['payload'];trace = i.trace(p['feature_values'])
            np.testing.assert_allclose(trace['scaled'], i.scaler.transform([p['feature_values']])[0], rtol=0, atol=1e-12)
            for target, field in [('up_5m','p_up_5m'),('net_positive','p_net')]:
                self.assertAlmostEqual(trace['targets'][target]['calibrated'], p[field], places=12)
                self.assertEqual([len(l['a']) for l in trace['targets'][target]['layers']], [16,8,1])
        self.assertNotEqual(trace['targets']['up_5m']['raw'], trace['targets']['up_5m']['calibrated'])
        self.assertNotEqual(trace['targets']['net_positive']['raw'], trace['targets']['net_positive']['calibrated'])

    def test_nonfinite_missing_wrong_shape_rejected_never_imputed(self):
        i = Inspector(RUN)
        for values in [[0.]*14,[None]*15,[float('nan')]*15,[float('inf')]*15]:
            with self.assertRaises(ObservationError):
                i.trace(values)

    def test_artifact_tamper_rejected_before_deserialization(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            shutil.copyfile(RUN/'frozen.json', root/'frozen.json')
            (root/'bundle.joblib').write_bytes(b'untrusted')
            with patch('joblib.load', side_effect=AssertionError('must not deserialize')):
                with self.assertRaises(ObservationError):
                    Inspector(root)

    def test_registered_protocol_and_all_frozen_hashes_unchanged(self):
        plan, ph = load(ROOT/'protocols/xnys-20261110-20261123-v1-r2.json')
        self.assertEqual(ph,'a8569580ac9a6d607f30ce52d6801e2e504f61ecff4c1c7377ead0032c508897')
        self.assertEqual(plan['model_sha256'], EXPECTED_MODEL_SHA)
        self.assertEqual(plan['thresholds']['mlp'],1.01)


class CaptureTests(FixtureCase):
    def test_software_capture_cannot_be_presented_as_authentic(self):
        with self.assertRaises(ObservationError):
            VerifiedCapture(self.root/'evaluated')

    def test_traversal_drives_and_outside_paths_rejected(self):
        for path in ['../private','/private','C:private','C:/private','raw/../../private','raw\\secret']:
            with self.assertRaises(ObservationError):
                member(self.root,path)

    def test_corrupt_archive_rejected_without_changing_original(self):
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d)/'copy'
            shutil.copytree(self.root/'evaluated',dest)
            original = sha(self.root/'evaluated'/self.evaluated.manifest['snapshot']/'journal.jsonl')
            p = next((dest/self.evaluated.manifest['snapshot']/'raw').glob('*.gz'))
            p.write_bytes(p.read_bytes()+b'corrupt')
            with self.assertRaises(ObservationError):
                VerifiedCapture(dest, _software_fixture=True)
            self.assertEqual(original,sha(self.root/'evaluated'/self.evaluated.manifest['snapshot']/'journal.jsonl'))

    def test_archives_must_be_explicitly_in_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d)/'copy';shutil.copytree(self.root/'pending',dest)
            manifest = read_json(dest/'manifest_captura.json')
            manifest['files'] = [f for f in manifest['files'] if '/raw/' not in f['path']]
            (dest/'manifest_captura.json').write_bytes(canonical(manifest))
            with self.assertRaisesRegex(ObservationError,'capture_archive_not_listed'):
                VerifiedCapture(dest, _software_fixture=True)


class StateTests(FixtureCase):
    def test_verified_capture_with_no_observation_source_remains_explicitly_unknown(self):
        with tempfile.TemporaryDirectory() as directory:
            capture(Path(directory)/'absent',Path(directory)/'capture',RUN,at=self.clock)
            empty = VerifiedCapture(Path(directory)/'capture')
            n = self.service(empty).neural
            self.assertFalse(n['capture']['authentic'])
            self.assertFalse(n['capture']['exploratory'])
            self.assertTrue(all(s['prediction'] is None and s['trace'] is None for s in n['samples'].values()))

    def test_initialization_never_creates_market_client_or_writer_or_fits(self):
        with patch('observation.market.MarketDataGET',side_effect=AssertionError('market client')), \
             patch('observation.journal.Journal',side_effect=AssertionError('writer')), \
             patch('socket.create_connection',side_effect=AssertionError('network')), \
             patch('sklearn.neural_network.MLPClassifier.fit',side_effect=AssertionError('fit')), \
             patch('sklearn.linear_model.LogisticRegression.fit',side_effect=AssertionError('calibrate')):
            self.assertIsNone(self.service(self.pending).thread)

    def test_no_capture_unknown_values_but_real_architecture(self):
        service = self.service()
        state = service.state();n = state['neural_explorer']
        self.assertFalse(n['capture']['available'])
        self.assertTrue(all(s['trace'] is None and s['prediction'] is None for s in n['samples'].values()))
        self.assertEqual(n['model']['networks']['up_5m']['sizes'],[15,16,8,1])
        self.assertIsNone(state['model_observation']['summary']['pending'])

    def test_states_do_not_auto_evaluate_with_wall_clock(self):
        service = self.service(self.pending)
        before = service.state()['neural_explorer']
        self.assertEqual(before['samples']['AAPL']['status'],'pending')
        self.assertIsNone(before['samples']['AAPL']['outcome'])
        with patch.object(service, 'clock', return_value=self.clock()+__import__('datetime').timedelta(days=100)):
            after = service.state()['neural_explorer']
        self.assertEqual(before,after)
        self.assertTrue(after['samples']['AAPL']['stale'])
        self.assertEqual(after['samples']['SPY']['status'],'absent')
        self.assertIsNone(after['samples']['SPY']['trace'])

    def test_alternatives_include_evaluated_evidence_without_changing_latest(self):
        n = self.service(self.evaluated).neural
        self.assertEqual(n['samples']['AAPL']['status'],'pending')
        self.assertEqual(n['alternatives']['AAPL'][0]['status'],'evaluated')
        self.assertIsNotNone(n['alternatives']['AAPL'][0]['outcome']['net_positive'])
        self.assertLessEqual(len(n['alternatives']['AAPL']),3)

    def test_registered_evidence_only_and_invalid_never_shows_probability(self):
        fixture = copy.copy(self.evaluated)
        # Keep an evaluated older forecast and remove the newer pending one in memory.
        first = next(r['payload']['id'] for r in fixture.records if r['kind']=='prediction' and r['payload']['symbol']=='AAPL')
        fixture.records = [r for r in fixture.records if r['kind']!='prediction' or r['payload']['symbol']!='AAPL' or r['payload']['id']==first]
        s = self.service(fixture).state()['neural_explorer']['samples']['AAPL']
        self.assertEqual(s['status'],'evaluated');self.assertIn('net_positive',s['outcome'])
        fixture.records = [r for r in fixture.records if not(r['kind']=='prediction_committed' and r['payload']['id']==first)]
        s = self.service(fixture).state()['neural_explorer']['samples']['AAPL']
        self.assertEqual(s['status'],'invalid');self.assertIsNone(s['trace']);self.assertIsNone(s['outcome']);self.assertIsNone(s['prediction']['p_net'])

    def test_missing_is_separate_from_pending_and_has_no_fabricated_label(self):
        fixture = copy.copy(self.pending)
        prediction = next(r['payload'] for r in fixture.records if r['kind']=='prediction')
        fixture.records = fixture.records+[dict(kind='outcome',payload=dict(id=prediction['id'],status='missing',observed_at=stamp(self.clock()))) ]
        s = self.service(fixture).neural['samples'][prediction['symbol']]
        self.assertEqual(s['status'],'missing');self.assertIsNone(s['outcome']['net_positive'])

    def test_recorded_probability_mismatch_fails_closed(self):
        fixture = copy.copy(self.pending);fixture.records = copy.deepcopy(fixture.records)
        next(r for r in fixture.records if r['kind']=='prediction')['payload']['p_net'] = .999
        with self.assertRaisesRegex(ObservationError,'recorded_probability_mismatch'):
            self.service(fixture)

    def test_reads_never_infer_fetch_open_writer_or_train(self):
        service = self.service(self.evaluated)
        with patch.object(Inspector,'trace',side_effect=AssertionError('inference on read')), \
             patch('observation.market.MarketDataGET',side_effect=AssertionError('market client')), \
             patch('observation.journal.Journal',side_effect=AssertionError('journal writer')), \
             patch('sklearn.neural_network.MLPClassifier.fit',side_effect=AssertionError('fit')):
            for _ in range(5):
                state=service.state()
                for symbol in ['AAPL','MSFT','SPY']:
                    service.history(symbol)
                self.assertFalse(state['refresh']['enabled'])
                self.assertFalse(state['risk']['executor_connected'])
                self.assertEqual(state['neural_explorer']['market_requests'],0)
        for method in [service.start,service.start_worker,service.refresh_once]:
            with self.assertRaises(ObservationError):
                method()


class HTTPTests(FixtureCase):
    def setUp(self):
        self.authdir = tempfile.TemporaryDirectory()
        auth = Path(self.authdir.name)/'auth.local.json';create_auth(auth,PASSWORD)
        self.service_instance = self.service(self.pending)
        self.server = ConsultationServer(0,self.service_instance,Auth(auth))
        self.thread = threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.02},daemon=True)
        self.thread.start();self.cookie='';self.csrf='';self.origin=self.server.origin

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(2);self.service_instance.close();self.authdir.cleanup()

    def request(self,method,path,data=None,headers=None):
        connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
        h={'Origin':self.origin,'Content-Type':'application/json','Cookie':self.cookie,'X-CSRF-Token':self.csrf}
        h.update(headers or {})
        try:
            connection.request(method,path,body=json.dumps(data) if data is not None else None,headers=h)
            r=connection.getresponse();return r.status,dict(r.getheaders()),r.read()
        finally:connection.close()

    def login(self):
        status,h,b=self.request('POST','/api/session/login',dict(password=PASSWORD))
        self.assertEqual(status,200);self.cookie=h['Set-Cookie'].split(';')[0];self.csrf=json.loads(b)['csrf'];return h

    def test_authenticated_only_state_and_local_resources_csp(self):
        self.assertEqual(self.request('GET','/api/state')[0],401)
        self.login()
        for path in ['/','/app.js','/app.css','/neural.js','/neural.css','/api/state']:
            status,h,b=self.request('GET',path);self.assertEqual(status,200)
            self.assertIn("connect-src 'self'",h['Content-Security-Policy']);self.assertEqual(h['Cache-Control'],'no-store')
        payload=json.loads(self.request('GET','/api/state')[2])
        text=json.dumps(payload)
        for key in ['feature_values','inputs','archive','writer.lock','salt','digest','journal.jsonl','source_hashes']:
            self.assertNotIn('"'+key+'"',text)

    def test_origin_csrf_host_logout_and_session_expiry(self):
        h=self.login();self.assertIn('HttpOnly',h['Set-Cookie']);self.assertIn('SameSite=Strict',h['Set-Cookie'])
        self.assertEqual(self.request('POST','/api/analysis/start',{},headers={'X-CSRF-Token':''})[0],403)
        self.assertEqual(self.request('POST','/api/analysis/start',{},headers={'Origin':'https://evil.invalid'})[0],403)
        self.assertEqual(self.request('GET','/',headers={'Host':'evil.invalid'})[0],403)
        self.assertEqual(self.request('POST','/api/session/logout',{})[0],200)
        self.assertEqual(self.request('GET','/api/state')[0],401)
        self.login()
        with patch.object(self.server.auth,'clock',return_value=self.server.auth.clock()+1900):
            self.assertEqual(self.request('GET','/api/state')[0],401)

    def test_cookie_is_isolated_from_the_active_dashboard_even_on_same_host(self):
        headers = self.login()
        self.assertTrue(headers['Set-Cookie'].startswith('paper_neural_consultation_session='))
        active_cookie = self.cookie.replace('paper_neural_consultation_session=', 'paper_dashboard_session=', 1)
        self.assertEqual(self.request('GET','/api/state',headers={'Cookie':active_cookie})[0],401)

    def test_start_pause_blocked_and_private_files_and_orders_not_served(self):
        self.login()
        for path in ['/api/analysis/start','/api/analysis/pause']:
            self.assertEqual(self.request('POST',path,{})[0],409)
        for path in ['/bundle.joblib','/journal.jsonl','/raw/foo.gz','/config/dashboard-auth.local.json','/../AGENTS.md','/api/model/train']:
            self.assertEqual(self.request('GET',path)[0],404)
        self.assertEqual(self.request('POST','/api/orders',{})[0],404)
        self.assertIsNone(self.service_instance.thread)

    def test_repeated_authenticated_reads_never_call_market_or_inference(self):
        self.login()
        with patch.object(Inspector,'trace',side_effect=AssertionError('inference on request')), \
             patch('socket.create_connection',wraps=socket.create_connection) as connections:
            for _ in range(4):
                self.assertEqual(self.request('GET','/api/state')[0],200)
                self.assertEqual(self.request('GET','/api/history/AAPL')[0],200)
            self.assertTrue(all(call.args[0][0]=='127.0.0.1' for call in connections.call_args_list))

    def test_https_secure_cookie_exact_origin_no_proxy_changes(self):
        self.server.origin='https://consulta.example.ts.net';self.server.secure=True
        self.server.allowed_hosts.add('consulta.example.ts.net');self.origin=self.server.origin
        self.assertIn('Secure',self.login()['Set-Cookie'])
        self.assertEqual(self.server.server_address[0],'127.0.0.1')

    def test_entrypoint_refuses_active_port_before_reading_authentication(self):
        from neural_view.__main__ import main
        with patch('neural_view.__main__.Auth',side_effect=AssertionError('auth must not be opened')):
            self.assertEqual(main(['serve','--empty','--auth-file','unused','--port','8787']),2)


if __name__=='__main__':
    unittest.main()
