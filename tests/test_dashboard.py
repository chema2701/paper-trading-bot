"""Service/security tests: no network and no real credentials or portfolio."""
import copy
import hashlib
import json
import tempfile
import threading
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from broker.alpaca_paper import PaperError
from dashboard.auth import Auth, create_auth
from dashboard.service import AnalysisService
from dashboard.sources import (DemoSource, SnapshotSource, ReadOnlyTransport, clean_analysis,
                               empty_finance, verified_finance)
from multiasset.settings import Settings, example

NOW = datetime(2026,11,5,19,tzinfo=timezone.utc)
PASSWORD = 'contraseña-sintetica-pruebas'


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.settings = Settings.parse(example())
        self.now = NOW
        self.source = DemoSource(self.settings, clock=lambda:self.now)
        self.data = self.source.fetch()
        self.services = []

    def tearDown(self):
        for service in self.services:
            service.close()

    def service(self, source=None, initial=True):
        obj = AnalysisService(source or self.source, self.settings,
                              initial=copy.deepcopy(self.data) if initial else None, clock=lambda:self.now)
        self.services.append(obj)
        return obj

    def fixture_snapshot(self):
        raw = dict(at=NOW.isoformat(), ranking=copy.deepcopy(self.data['analysis']['ranking']),
                   market=self.data['analysis']['market'])
        files = {'analisis.json':raw, 'resumen.json':dict(completed=True, orders_sent=0, feed='iex'),
                 'solicitudes-get.json':[dict(method='GET',http_status=200)]}
        hashes = {}
        for name, value in files.items():
            path = self.root/name
            path.write_text(json.dumps(value), encoding='utf-8')
            hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
        (self.root/'hashes-sha256.json').write_text(json.dumps(hashes), encoding='utf-8')
        return SnapshotSource(self.root, self.settings)

    def test_starts_paused_and_cannot_enable_trading(self):
        service = self.service()
        state = service.state()
        self.assertFalse(state['refresh']['enabled'])
        self.assertFalse(state['risk']['entries_enabled'])
        self.assertEqual(len(state['risk']['pending_limits']),7)
        self.assertFalse(service.refresh_once())

    def test_shared_cache_across_many_screen_reads(self):
        service = self.service()
        before = self.source.calls
        with ThreadPoolExecutor(max_workers=5) as pool:
            result = list(pool.map(lambda _:service.state(), range(30)))
        for state in result:
            self.assertEqual(len(state['ranking']),45)
        for symbol in self.settings.universe:
            self.assertTrue(service.history(symbol)['available'])
        self.assertEqual(self.source.calls,before)

    def test_start_pause_updates_only_one_cache(self):
        service = self.service()
        service.start(); service.start()
        self.assertTrue(service.refresh_once())
        self.assertEqual(service.state()['refresh']['count'],1)
        service.pause()
        self.assertFalse(service.refresh_once())
        self.assertFalse(service.state()['risk']['entries_enabled'])

    def test_single_flight_and_pause_discards_inflight_result(self):
        entered, release = threading.Event(), threading.Event()
        data = self.data
        class Blocking:
            origin='simulation'
            calls=0
            def fetch(inner,cancelled):
                inner.calls+=1;entered.set()
                self.assertTrue(release.wait(4))
                return data
        source = Blocking();service=self.service(source)
        service.start()
        with ThreadPoolExecutor(max_workers=2) as pool:
            first=pool.submit(service.refresh_once)
            self.assertTrue(entered.wait(3))
            self.assertFalse(pool.submit(service.refresh_once).result(timeout=2))
            service.pause();release.set()
            self.assertFalse(first.result(timeout=3))
        self.assertEqual(source.calls,1)
        self.assertEqual(service.state()['refresh']['count'],0)

    def test_worker_handles_pause_then_resume_during_request(self):
        entered, release, second = threading.Event(),threading.Event(),threading.Event()
        data=self.data
        class Blocking:
            origin='simulation'
            calls=0
            def fetch(inner,cancelled):
                inner.calls+=1
                if inner.calls==1:
                    entered.set();release.wait(4)
                else: second.set()
                return data
        source=Blocking();service=self.service(source)
        service.start_worker();service.start()
        self.assertTrue(entered.wait(3))
        service.pause();service.start();release.set()
        self.assertTrue(second.wait(4))
        self.assertEqual(source.calls,2)

    def test_historical_capture_never_becomes_current_after_reload(self):
        source=self.fixture_snapshot();data=source.fetch()
        service=self.service(source);service.data=data
        service.start();service.refresh_once()
        self.assertTrue(service.state()['stale'])
        self.assertEqual(service.state()['origin'],'historical')
        self.assertEqual(service.state()['observed_at'],data['analysis']['observed_at'])

    def test_capture_without_history_does_not_invent_a_chart(self):
        source=self.fixture_snapshot();service=self.service(source);service.data=source.fetch()
        self.assertFalse(service.history('SPY')['available'])
        self.assertEqual(service.history('SPY')['bars'],[])
        self.assertFalse(service.state()['finance']['verified'])
        self.assertIsNone(service.state()['finance']['positions'])

    def test_corrupt_snapshot_not_published(self):
        source=self.fixture_snapshot()
        (self.root/'analisis.json').write_text('{}',encoding='utf-8')
        with self.assertRaises(PaperError): source.fetch()

    def test_demo_is_always_labeled_simulated(self):
        service=self.service()
        self.assertEqual(service.state()['origin'],'simulation')
        self.assertIn('SIMULADOS',service.state()['note'])
        self.assertEqual(service.history('SPY')['origin'],'simulation')
        self.assertIsNone(service.state()['finance']['results'])

    def test_fresh_live_snapshot_expires_without_changing_numbers(self):
        service=self.service();service.data['origin']='live'
        before=service.state()['ranking']
        self.assertFalse(service.state()['stale'])
        self.now+=timedelta(seconds=61)
        self.assertTrue(service.state()['stale'])
        self.assertEqual(service.state()['ranking'],before)

    def test_disconnect_keeps_old_observation_marked_stale_without_secret(self):
        class Failed:
            origin='live'
            def fetch(inner,cancelled): raise RuntimeError('SENTINEL_PRIVATE_API_KEY')
        service=self.service(Failed());service.start();service.refresh_once()
        state=service.state()
        self.assertTrue(state['stale']);self.assertEqual(len(state['ranking']),45)
        self.assertNotIn('SENTINEL',json.dumps(state))
        self.assertIsNotNone(state['error'])

    def test_absent_data_remains_unknown_not_zero_money(self):
        service=self.service(initial=False);state=service.state()
        self.assertIsNone(state['finance']['results']);self.assertEqual(state['ranking'],[])
        self.assertIsNone(state['observed_at']);self.assertTrue(state['stale'])

    def test_refresh_rejects_configured_financial_limits(self):
        raw=example();raw['limits']['per_trade']=100
        with self.assertRaises(PaperError): AnalysisService(self.source,Settings.parse(raw))

    def test_transport_denies_every_order_mutation_and_unsupported_host(self):
        class Delegate:
            calls=0
            def request(inner,*args,**kwargs): inner.calls+=1;return {}
        delegate=Delegate();transport=ReadOnlyTransport(delegate,lambda:False)
        for method,path in [('POST','/v2/orders'),('DELETE','/v2/orders'),('PATCH','/v2/orders/x'),('GET','https://evil.test/v2/account')]:
            with self.subTest(method=method),self.assertRaises(PaperError):transport.request('trade',method,path)
        self.assertEqual(delegate.calls,0)
        transport.request('trade','GET','/v2/account');self.assertEqual(delegate.calls,1)

    def test_pause_guard_blocks_next_get(self):
        transport=ReadOnlyTransport(None,lambda:True)
        with self.assertRaises(PaperError):transport.request('trade','GET','/v2/account')

    def test_whitelist_removes_unknown_keys_and_rejects_invalid_ranking(self):
        raw=dict(at=NOW.isoformat(),ranking=copy.deepcopy(self.data['analysis']['ranking']))
        raw['secret']='SENTINEL';raw['ranking'][0]['secret']='SENTINEL';raw['ranking'][0]['metrics']['key_id']='SENTINEL'
        clean=clean_analysis(raw,self.settings.universe)
        self.assertNotIn('SENTINEL',json.dumps(clean))
        raw['ranking'][1]['symbol']=raw['ranking'][0]['symbol']
        with self.assertRaises(PaperError):clean_analysis(raw,self.settings.universe)

    def test_password_hash_session_csrf_and_expiration(self):
        path=self.root/'auth.local.json';create_auth(path,PASSWORD)
        self.assertNotIn(PASSWORD,path.read_text())
        elapsed=[0.];auth=Auth(path,clock=lambda:elapsed[0])
        self.assertIsNone(auth.login('incorrecta','client'))
        token=auth.login(PASSWORD,'client')
        session=auth.get(token);self.assertGreaterEqual(len(session['csrf']),32)
        elapsed[0]=1801;self.assertIsNone(auth.get(token))

    def test_auth_rate_limit_no_default_password_or_overwrite(self):
        path=self.root/'auth.local.json';create_auth(path,PASSWORD)
        with self.assertRaises(FileExistsError):create_auth(path,PASSWORD)
        auth=Auth(path)
        for _ in range(5):self.assertIsNone(auth.login('incorrecta','client'))
        with self.assertRaises(PermissionError):auth.login(PASSWORD,'client')

    def test_history_selection_is_bounded_to_universe(self):
        service=self.service()
        with self.assertRaises(KeyError):service.history('../config')
        self.assertEqual(len(service.history('SPY')['bars']),240)

    def test_verified_finance_includes_only_concordant_broker_data(self):
        provider=FinanceFake()
        result=verified_finance(provider,clock=lambda:NOW)
        self.assertTrue(result['verified']);self.assertEqual(result['positions'][0]['qty'],'1')
        self.assertEqual(result['results']['unrealized_pnl'],'2')
        self.assertIsNone(result['results']['realized_pnl'])
        self.assertNotIn('SENTINEL',json.dumps(result))

    def test_finance_missing_fill_or_changing_position_is_unavailable(self):
        provider=FinanceFake();provider.fills=[]
        with self.assertRaises(PaperError):verified_finance(provider)
        provider=FinanceFake();provider.changing=True
        with self.assertRaises(PaperError):verified_finance(provider)

    def test_browser_assets_have_no_broker_keys_hosts_or_remote_dependencies(self):
        root=Path(__file__).resolve().parents[1]/'dashboard/static'
        for name in ['index.html','app.js','app.css']:
            text=(root/name).read_text(encoding='utf-8')
            self.assertNotIn('APCA-API',text);self.assertNotIn('paper-api.alpaca',text)
            self.assertNotIn('cdn.',text);self.assertNotIn('localStorage',text)

    def test_uncomputed_score_stays_distinct_from_a_real_zero(self):
        raw=dict(at=NOW.isoformat(),ranking=copy.deepcopy(self.data['analysis']['ranking']))
        raw['ranking'][0].update(score=0,metrics={},reasons=['Cotización antigua o futura'])
        raw['ranking'][1]['score']=0
        clean=clean_analysis(raw,self.settings.universe)
        self.assertFalse(clean['ranking'][0]['score_calculated'])
        self.assertTrue(clean['ranking'][1]['score_calculated'])

    def test_cli_configure_auth_creates_only_local_hash(self):
        from dashboard.__main__ import main
        path=self.root/'cli-auth.local.json'
        with patch('dashboard.__main__.getpass.getpass',side_effect=[PASSWORD,PASSWORD]):
            self.assertEqual(main(['configure-auth','--auth-file',str(path)]),0)
        self.assertNotIn(PASSWORD,path.read_text())
        self.assertIsNotNone(Auth(path).login(PASSWORD,'client'))

    def test_live_source_does_not_read_credentials_until_refresh(self):
        from dashboard.sources import LiveSource
        source=LiveSource(self.root/'absent-paper.local.json',self.settings,self.root)
        service=self.service(source)
        self.assertFalse(service.state()['refresh']['enabled'])
        self.assertFalse(service.refresh_once())
        self.assertFalse((self.root/'absent-paper.local.json').exists())


class FinanceFake:
    def __init__(self):
        self.calls=0;self.changing=False
        self.positions=[dict(symbol='SPY',qty='1',side='long',asset_class='us_equity',market_value='102',avg_entry_price='100',unrealized_pl='2')]
        self.orders=[dict(id='order1',symbol='SPY',side='buy',status='filled',type='market',qty='1',filled_qty='1',filled_avg_price='100',secret='SENTINEL')]
        self.fills=[dict(id='fill1',activity_type='FILL',order_id='order1',symbol='SPY',side='buy',qty='1',price='100',transaction_time=NOW.isoformat())]
    def account(self):return dict(id='account1',cash='9900',equity='10002',secret='SENTINEL')
    def get(self,path,**params):
        if path=='/v2/positions':
            self.calls+=1
            result=copy.deepcopy(self.positions)
            if self.changing and self.calls>1:result[0]['qty']='2'
            return result
        return copy.deepcopy(self.orders)
    def activities(self):return copy.deepcopy(self.fills)
