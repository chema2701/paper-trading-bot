"""Protocol software fixtures only; no API, credentials, orders or financial evidence."""
import copy,gzip,http.client,json,math,os,shutil,tempfile,threading,unittest,uuid
from collections import Counter
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from observation.common import ObservationError,canonical,digest,instant,read_json,sha,stamp,EXPECTED_MODEL_SHA,EXPECTED_FROZEN_SHA
from observation.protocol import ROOT,register,load,session_schedule,expected_signals
from observation.protocol_runtime import ProtocolManager
from observation.capture import capture,write_new
from observation.analysis import core
from observation.session_reports import make_reports,csvread
from observation.journal import Journal
from observation.source import ObservationSource
from observation.service import ObservationService
from multiasset.settings import Settings,example
RUN=ROOT/'research/experiments/v1-iex-20261108'

class Clock:
    def __init__(self,at='2026-11-09T12:30:00Z'):self.at=instant(at)
    def __call__(self):return self.at
    def set(self,at):self.at=instant(at)

class FixtureClient:
    authenticity='software_test_fixture'
    def __init__(self,credentials,universe,clock):
        self.clock=clock;self.remaining=0;self.last_meta=None;self.missing=set();self.calls=[]
    def begin_cycle(self):self.remaining=12
    def bars_page(self,params,cancelled=lambda:False):
        self.calls.append(params);self.remaining-=1;rows={}
        if params['timeframe']=='1Min':
            # Historical fixture windows support late resolution; still no network.
            day=instant(params['start']).date().isoformat()
            first=instant(day+'T14:30:00Z');end=min(instant(params['end']),self.clock().replace(second=0,microsecond=0)-timedelta(microseconds=1))
            for j,symbol in enumerate(['AAPL','MSFT','SPY']):
                data=[];t=first;i=0
                while t<=end:
                    if t>=instant(params['start']) and (symbol,stamp(t)) not in self.missing:
                        price=100+j*10+i*.025+.1*math.sin(i)
                        data.append(dict(t=stamp(t),o=price,h=price+.2,l=price-.2,c=price+.04,v=1000+i,n=100,vw=price+.02))
                    i+=1;t+=timedelta(minutes=1)
                if symbol in params['symbols'].split(','):rows[symbol]=data
        obj=dict(bars=rows,next_page_token=None)
        meta=dict(started_at=stamp(self.clock()),received_at=stamp(self.clock()),latency_ms=2.,clock_offset_seconds=0,provider_date=stamp(self.clock()),http_status=200,host='data.alpaca.markets',path='/v2/stocks/bars',method='GET',params=dict(params),authenticity=self.authenticity)
        self.last_meta=meta;return obj,canonical(obj),meta

class Base(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='pt-');self.root=Path(self.temp.name);self.clock=Clock()
        self.plan_path=self.root/'p.json';register(self.plan_path,at=instant('2026-11-09T12:00:00Z'));self.plan,self.ph=load(self.plan_path)
        self.managers=[];self.sources=[]
        self.no_http=patch.object(http.client,'HTTPSConnection',side_effect=AssertionError('External network forbidden in protocol software tests'));self.no_http.start()
    def tearDown(self):
        for source in self.sources:source.close()
        for manager in self.managers:manager.close()
        self.no_http.stop()
        # Check the precise temporary deletion target before recursive cleanup on Windows.
        assert self.root.resolve().parent==Path(tempfile.gettempdir()).resolve() and self.root.name.startswith('pt-')
        self.temp.cleanup()
    def manager(self,builder=make_reports):
        m=ProtocolManager(self.plan_path,self.root/self.plan['relative_data_directory'],self.root/self.plan['relative_state_directory'],RUN,clock=self.clock,runtime_root=self.root,report_builder=builder)
        self.managers.append(m);return m
    def source(self,path=None):
        s=ObservationSource('unused-software-credentials',Settings.parse(example()),RUN,path or self.root/self.plan['relative_data_directory'],clock=self.clock,client_factory=FixtureClient)
        self.sources.append(s);return s

class CalendarTests(Base):
    def test_ten_future_sessions_fixed_and_veterans_open(self):
        self.assertEqual([s['session'] for s in self.plan['sessions']],['2026-11-10','2026-11-11','2026-11-12','2026-11-13','2026-11-16','2026-11-17','2026-11-18','2026-11-19','2026-11-20','2026-11-23'])
        self.assertFalse(self.plan['extension_allowed']);self.assertEqual(self.plan['exploratory_through'],'2026-11-09')
    def test_holiday_weekend_and_early_close(self):
        s=session_schedule('2026-11-25',3);self.assertEqual([x['session'] for x in s],['2026-11-25','2026-11-27','2026-11-30'])
        self.assertEqual(s[1]['minutes'],210);self.assertEqual(s[1]['expected_minutes'],184)
    def test_grid_matches_frozen_warmup_and_horizon(self):
        grid=expected_signals(self.plan['sessions'][0]);self.assertEqual(len(grid),364)
        self.assertEqual(grid[0],'2026-11-10T14:51:00+00:00');self.assertEqual(grid[-1],'2026-11-10T20:54:00+00:00')
        self.assertEqual(instant(grid[-1])+timedelta(minutes=6),instant(self.plan['sessions'][0]['close']))
    def test_registration_cannot_begin_after_first_open(self):
        with self.assertRaisesRegex(ObservationError,'registration_must_precede_window'):register(self.root/'late.json',at=instant('2026-11-10T14:30:00Z'))
    def test_window_cannot_shift_to_seek_more_sessions(self):
        with self.assertRaisesRegex(ObservationError,'fixed_window_cannot_be_shifted'):register(self.root/'shift.json',first='2026-11-11',at=instant('2026-11-09T12:00Z'))
    def test_frozen_prior_cannot_be_changed_even_with_new_envelope_hash(self):
        p=read_json(self.plan_path);p['protocol']['training_reference']['constants']['net_positive']=.5;p['sha256']=digest(p['protocol']);self.plan_path.write_bytes(canonical(p))
        with self.assertRaisesRegex(ObservationError,'protocol_frozen_configuration_changed'):load(self.plan_path)
    def test_registration_never_overwrites(self):
        before=sha(self.plan_path)
        with self.assertRaises(FileExistsError):register(self.plan_path,at=instant('2026-11-09T12:00:00Z'))
        self.assertEqual(sha(self.plan_path),before)
    def test_modified_configuration_hash_rejected(self):
        p=read_json(self.plan_path);p['protocol']['quality']['min_registration_coverage']=.01;self.plan_path.write_bytes(canonical(p))
        with self.assertRaises(ObservationError):load(self.plan_path)
    def test_code_pin_cannot_be_bypassed_by_rehashing_plan(self):
        p=read_json(self.plan_path);p['protocol']['source_hashes']['observation/source.py']='bad';p['sha256']=digest(p['protocol']);self.plan_path.write_bytes(canonical(p))
        with self.assertRaisesRegex(ObservationError,'protocol_implementation_changed'):load(self.plan_path)
    def test_baseline_and_policy_are_training_only(self):
        self.assertEqual(self.plan['training_reference']['constants'],dict(up_5m=.49465,net_positive=.11152))
        self.assertEqual(set(self.plan['thresholds'].values()),{1.01})
        self.assertEqual(self.plan['primary_target'],'net_positive');self.assertEqual(self.plan['primary_score'],'brier')

class QualityTests(unittest.TestCase):
    def test_predeclared_boundaries_pass_without_any_outcome_input(self):
        from observation.protocol import QUALITY
        from observation.session_reports import assess_quality
        self.assertTrue(all(assess_quality(QUALITY,.9,.3,15,.9,.01,20000,2000).values()))
    def test_each_quality_failure_remains_visible(self):
        from observation.protocol import QUALITY
        from observation.session_reports import assess_quality
        valid=[.9,.3,15,.9,.01,20000,2000]
        for position,value in [(0,.899),(1,.299),(2,14),(3,.899),(4,.011),(5,20001),(6,1999)]:
            args=list(valid);args[position]=value
            with self.subTest(position=position):self.assertFalse(all(assess_quality(QUALITY,*args).values()))
        self.assertFalse(all(assess_quality(QUALITY,None,None,0,None,None,None,None).values()))

class CaptureTests(Base):
    def test_absent_source_is_unknown_not_fake_market_data(self):
        dest=self.root/'capture';m=capture(self.root/'absent',dest,RUN,at=self.clock)
        self.assertTrue(m['no_observation_source']);self.assertEqual(m['journal_records'],0)
        self.assertFalse((dest/m['snapshot']/'observer.json').exists())
    def test_full_copy_hashes_and_source_preserved(self):
        j=Journal(self.root/'j',EXPECTED_MODEL_SHA,EXPECTED_FROZEN_SHA,self.clock,authenticity='software_test_fixture')
        try:
            j.append('control',dict(action='software_only'));before=sha(self.root/'j/journal.jsonl')
            m=capture(self.root/'j',self.root/'copy',RUN,at=self.clock)
            self.assertEqual(m['journal_sha256'],before);self.assertEqual(sha(self.root/'j/journal.jsonl'),before)
            self.assertFalse((self.root/'copy'/m['snapshot']/'writer.lock').exists())
        finally:j.close()
    def test_concurrent_half_append_retries_whole_copy_no_truncation(self):
        j=Journal(self.root/'j',EXPECTED_MODEL_SHA,EXPECTED_FROZEN_SHA,self.clock,authenticity='software_test_fixture');j.append('control',dict(action='software_only'))
        first_hash=sha(self.root/'j/journal.jsonl');half=threading.Event();finish=threading.Event()
        row=dict(seq=2,previous=j.previous,recorded_at=stamp(self.clock()+timedelta(seconds=1)),kind='control',payload=dict(action='software_concurrent'))
        row['sha256']=digest(row);line=canonical(row)+b'\n'
        def writer():
            j.fd.write(line[:len(line)//2]);os.fsync(j.fd.fileno());half.set();finish.wait(3)
            j.fd.write(line[len(line)//2:]);os.fsync(j.fd.fileno())
        def copying(attempt,target):
            if attempt!=1:return
            thread=threading.Thread(target=writer);thread.start();self.assertTrue(half.wait(3))
            shutil.copyfile(self.root/'j/journal.jsonl',target/'journal.jsonl');finish.set();thread.join(3);self.assertFalse(thread.is_alive())
            self.clock.at+=timedelta(seconds=2)
        try:
            m=capture(self.root/'j',self.root/'capture',RUN,at=self.clock,after_copy=copying)
            self.assertEqual([x['accepted'] for x in m['attempts']],[False,True]);self.assertEqual(m['journal_records'],2)
            self.assertTrue((self.root/'capture/capturas/intento-01/journal.jsonl').exists())
            self.assertEqual(sha(self.root/'j/journal.jsonl'),m['journal_sha256'])
            self.assertNotEqual(first_hash,m['journal_sha256'])
        finally:finish.set();j.close()
    def test_incomplete_tail_preserved_and_not_repaired(self):
        j=Journal(self.root/'j',EXPECTED_MODEL_SHA,EXPECTED_FROZEN_SHA,self.clock,authenticity='software_test_fixture');j.append('control',{})
        j.fd.write(b'{"software_incomplete":');before=sha(self.root/'j/journal.jsonl')
        try:
            with self.assertRaisesRegex(ObservationError,'coherent_capture_unavailable'):capture(self.root/'j',self.root/'bad',RUN,at=self.clock,attempts=2)
            self.assertEqual(sha(self.root/'j/journal.jsonl'),before)
            self.assertTrue((self.root/'bad/capture_failed.json').exists())
        finally:j.close()
    def test_capture_does_not_overwrite(self):
        dest=self.root/'x';dest.mkdir()
        with self.assertRaises(ObservationError):capture(self.root/'absent',dest,RUN,at=self.clock)

class RuntimeTests(Base):
    def test_show_and_constructor_do_not_activate(self):
        m=self.manager();self.assertFalse(m.progress()['activated'])
        self.assertFalse(m.state_dir.exists());self.assertFalse(m.data_dir.exists());self.assertFalse(m.tick())
    def test_reports_only_cannot_activate(self):
        m=self.manager()
        with self.assertRaisesRegex(ObservationError,'protocol_not_activated'):m.activate(reports_only=True)
        self.assertFalse(m.state_dir.exists())
    def test_paths_cannot_target_original_or_another_journal(self):
        with self.assertRaisesRegex(ObservationError,'protocol_requires_independent_runtime_paths'):ProtocolManager(self.plan_path,self.root/'other',self.root/'reports',RUN,runtime_root=self.root)
    def test_existing_nonempty_journal_not_adopted_on_first_activation(self):
        m=self.manager();m.data_dir.mkdir();(m.data_dir/'keep').write_text('software')
        with self.assertRaisesRegex(ObservationError,'first_activation_requires_new_empty_journal_directory'):m.activate()
    def test_second_process_lock_prevents_duplicate_worker(self):
        first=self.manager();first.activate();other=self.manager()
        with self.assertRaisesRegex(ObservationError,'protocol_process_already_running'):other.activate()
    def test_gate_only_fixed_session_times_no_extension(self):
        m=self.manager();m.activate()
        for at,expected in [('2026-11-09T20:00Z',False),('2026-11-10T14:29:59Z',False),('2026-11-10T14:30Z',True),('2026-11-10T21:14:59Z',True),('2026-11-10T21:15Z',False),('2026-11-14T15:00Z',False),('2026-11-24T15:00Z',False)]:
            self.assertEqual(m.allows_observation(instant(at)),expected,at)
    def test_close_plus_grace_and_no_data_quality_unknown(self):
        m=self.manager();m.activate();self.clock.set('2026-11-10T21:14:59Z')
        self.assertFalse(m.tick());self.assertEqual(m.progress()['closed_sessions'],1);self.assertEqual(m.progress()['sessions'][0]['status'],'esperando_corte')
        self.clock.set('2026-11-10T21:15Z');self.assertTrue(m.tick());r=m.latest['2026-11-10']
        self.assertEqual(r['status'],'sin_observacion');self.assertIsNone(r['coverage']['registration_coverage'])
        self.assertEqual(r['counts']['registered'],0);self.assertTrue(all(x['brier'] is None for x in r['metrics']))
        self.assertFalse(m.data_dir.exists())
        markdown=(Path(m.last_cut)/'reports/sessions/2026-11-10/INFORME.md').read_text(encoding='utf-8')
        self.assertIn('\nPol\u00edtica **NO OPERAR**',markdown)
        self.assertFalse(any(line.startswith('    ') for line in markdown.splitlines()))
    def test_dedup_same_cut_and_restart(self):
        m=self.manager();m.activate();self.clock.set('2026-11-10T21:15Z');self.assertTrue(m.tick())
        first=m.last_cut;before=sha(Path(first)/'MANIFEST.json')
        self.assertFalse(m.tick());m.close();second=self.manager();second.activate()
        self.assertFalse(second.tick());self.assertEqual(second.last_cut,first);self.assertEqual(sha(Path(first)/'MANIFEST.json'),before)
        self.assertEqual(len(list((m.state_dir/'cuts').iterdir())),1)
    def test_reproduced_cut_tables_identical_without_new_evidence(self):
        m=self.manager();m.activate();self.clock.set('2026-11-10T21:15Z');self.assertTrue(m.tick())
        cut=Path(m.last_cut);p=read_json(cut/'publication.json')
        make_reports(cut/'capture',self.root/'reproduced',m.plan,m.protocol_sha,p['closed_sessions'],publish_sessions=p['published_sessions'])
        for name in ['metricas_globales.csv','metricas_por_activo.csv','metricas_por_sesion.csv','metricas_por_activo_sesion.csv']:
            self.assertEqual(sha(cut/'reports/analysis'/name),sha(self.root/'reproduced/analysis'/name))
        self.assertFalse(m.data_dir.exists())

    def test_next_start_backfills_closed_session_reports_without_get(self):
        m=self.manager();m.activate();m.close();self.clock.set('2026-11-12T13:00Z')
        second=self.manager();second.activate();self.assertTrue(second.tick())
        self.assertEqual(set(second.latest),{'2026-11-10','2026-11-11'})
        self.assertEqual(second.cumulative['closed_sessions'],2);self.assertFalse(second.data_dir.exists())
    def test_unchanged_session_not_republished_with_next_session(self):
        m=self.manager();m.activate();self.clock.set('2026-11-10T21:15Z');self.assertTrue(m.tick())
        old=m.latest['2026-11-10']['as_of'];self.clock.set('2026-11-11T21:15Z');self.assertTrue(m.tick())
        latest=Path(m.last_cut);p=read_json(latest/'publication.json')
        self.assertEqual(p['published_sessions'],['2026-11-11'])
        self.assertFalse((latest/'reports/sessions/2026-11-10').exists())
        self.assertEqual(m.latest['2026-11-10']['as_of'],old);self.assertEqual(m.cumulative['closed_sessions'],2)
    def test_final_window_includes_all_ten_even_without_data(self):
        m=self.manager();m.activate();self.clock.set('2026-11-24T13:00Z');self.assertTrue(m.tick())
        self.assertEqual(len(m.latest),10);self.assertTrue(m.cumulative['window_complete'])
        self.assertEqual(m.cumulative['qualified_sessions'],0);self.assertEqual(len(m.cumulative['unobserved_sessions']),10)
        self.assertIn('evidencia insuficiente',m.cumulative['conclusion'])
    def test_failures_preserve_stage_and_retry_throttle(self):
        def failing(*a,**k):raise RuntimeError('software-only failure')
        m=self.manager(failing);m.activate();self.clock.set('2026-11-10T21:15Z')
        self.assertFalse(m.tick());self.assertTrue(m.last_error)
        self.assertEqual(len(list(m.state_dir.glob('incomplete-*'))),1)
        self.assertFalse(m.tick());self.assertEqual(len(list(m.state_dir.glob('incomplete-*'))),1)
    def test_failed_port_does_not_activate_protocol(self):
        from dashboard.__main__ import main
        m=self.manager()
        args=['serve','--observe-model','--paper-config','unused','--auth-file','unused','--model-run',str(RUN),'--prospective-protocol',str(self.plan_path)]
        with patch('observation.protocol_runtime.ProtocolManager',return_value=m),patch('dashboard.__main__.Auth',return_value=object()),patch('dashboard.__main__.DashboardServer',side_effect=OSError('software duplicate port')):
            self.assertEqual(main(args),2)
        self.assertIsNone(m.activation);self.assertFalse(m.state_dir.exists())
    def test_protocol_requires_observation_profile(self):
        from dashboard.__main__ import main
        with patch('dashboard.__main__.DashboardServer',side_effect=AssertionError('Must not bind')):
            self.assertEqual(main(['serve','--demo','--prospective-protocol',str(self.plan_path)]),2)

    def test_source_gate_blocks_before_credentials_or_new_journal(self):
        m=self.manager();m.activate();source=self.source();source.protocol_gate=m.allows_observation
        with self.assertRaisesRegex(ObservationError,'outside_registered_prospective_window'):source.fetch()
        self.assertIsNone(source.client);self.assertFalse(source.directory.exists())
    def test_paused_worker_generates_without_calling_market_source(self):
        m=self.manager();m.activate();self.clock.set('2026-11-10T21:15Z');source=self.source()
        service=ObservationService(source,source.settings,protocol=m)
        with patch.object(source,'fetch',side_effect=AssertionError('paused source must never fetch')):
            # One existing worker iteration; stop at its normal wait.
            with patch.object(service.wake,'wait',side_effect=lambda timeout:service.stopping.set()):service._loop()
        self.assertFalse(service.enabled);self.assertEqual(len(m.latest),1);self.assertIsNone(source.client)

class DataTests(Base):
    def fixture_builder(self,*a,**kw):
        return make_reports(*a,**kw,runner=lambda *x,**y:core.run(*x,**y,software_fixture=True))
    def test_paired_ids_missing_late_resolution_and_immutable_old_cut(self):
        m=self.manager(self.fixture_builder);m.activate();self.clock.set('2026-11-10T15:31:03Z')
        source=self.source();source.fetch()
        source.client.missing.add(('AAPL','2026-11-10T15:33:00+00:00'))
        self.clock.set('2026-11-10T15:41:03Z');source.fetch()
        self.clock.set('2026-11-10T21:15Z');self.assertTrue(m.tick(source),m.last_error)
        first=Path(m.last_cut);before=sha(first/'MANIFEST.json');r=m.latest['2026-11-10']
        self.assertGreater(r['counts']['missing'],0);self.assertGreater(r['counts']['evaluated'],0)
        self.assertEqual(len({x['evaluated_ids_sha256'] for x in r['metrics']}),1)
        self.assertEqual({x['n'] for x in r['metrics']},{r['counts']['evaluated']})
        self.assertFalse(r['quality_passed']);self.assertIsNotNone(r['metrics'][0]['brier'])
        source.client.missing.clear();self.clock.set('2026-11-11T14:35:03Z');source.fetch()
        self.assertTrue(m.tick(source),m.last_error)
        updated=m.latest['2026-11-10']
        self.assertGreater(updated['counts']['late_resolutions'],0)
        # The ordinary observer's one-hour recovery cooldown leaves a newly missing
        # MSFT target unresolved this cycle. Do not force it to become evaluated.
        self.assertEqual(updated['counts']['missing'],1)
        self.assertEqual(updated['counts']['pending'],0)
        self.assertEqual(sha(first/'MANIFEST.json'),before);self.assertNotEqual(str(first),m.last_cut)
        for path in [first,Path(m.last_cut)]:
            manifest=read_json(path/'MANIFEST.json')
            for item in manifest['files']:self.assertEqual(sha(path/item['path']),item['sha256'])
    def test_exploratory_nov9_not_scored_in_registered_window(self):
        self.clock.set('2026-11-09T15:31:03Z');source=self.source(self.root/'fixture');source.fetch()
        self.clock.set('2026-11-09T15:37:03Z');source.fetch()
        self.clock.set('2026-11-10T15:31:03Z');source.fetch()
        self.clock.set('2026-11-10T15:37:03Z');source.fetch()
        self.clock.set('2026-11-10T21:15Z')
        capture(source.directory,self.root/'capture',RUN,at=self.clock)
        result=core.run(self.root/'capture',self.root/'scores',allowed_sessions=['2026-11-10'],software_fixture=True)
        self.assertEqual(result['sessions'],['2026-11-10'])
        states=csvread(self.root/'scores/estado_predicciones.csv')
        self.assertTrue(states);self.assertEqual({r['session'] for r in states},{'2026-11-10'})
        for r in result['metrics']:
            if r['model']=='prior_training_constant':
                self.assertAlmostEqual(r['mean_probability'],self.plan['training_reference']['constants'][r['target']])
    def test_scoring_functions_unchanged_and_known_values(self):
        self.assertEqual(core.metrics([0,1],[.5,.5])['brier'],.25)
        self.assertAlmostEqual(core.metrics([0,1],[.2,.8])['log_loss'],-math.log(.8))
        self.assertIsNone(core.metrics([],[])['brier'])

if __name__=='__main__':unittest.main()
