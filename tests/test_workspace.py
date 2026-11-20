"""Unified workspace: immutable reports, auth, no GET effects, guarded manual analysis."""
import hashlib
import json
import tempfile
import threading
import unittest
from html.parser import HTMLParser
from pathlib import Path

from integrated.workspace import Workspace
from observation.common import digest
import test_integrated_http


def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value),encoding='utf-8')


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.protocol=self.root/'protocol'
        self.workspace=Workspace(self.root,self.protocol)

    def publication(self):
        folder=self.protocol/'reports/cuts/cut-20261118T000000-test'
        plan=dict(protocol_id='synthetic-software-test',policy='NO OPERAR')
        ph=digest(plan)
        write(folder/'registered_protocol.json',dict(protocol=plan,sha256=ph))
        write(self.root/'protocols/xnys-20261110-20261123-v1-r2.json',dict(protocol=plan,sha256=ph))
        data=dict(protocol_sha256=ph,cumulative=dict(as_of='2026-11-18T00:00:00Z',counts=dict(registered=11),
            sessions=[dict(session='2026-11-10',status='sin_observacion',registered=0)],metrics=[],profitability_proven=False))
        write(folder/'publication.json',data)
        raw=(folder/'publication.json').read_bytes()
        write(folder/'MANIFEST.json',dict(protocol_sha256=ph,files=[dict(path='publication.json',bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())]))
        return folder

    def test_report_hashes_and_read_only_provenance(self):
        folder=self.publication();before={p.name:p.read_bytes() for p in folder.iterdir()}
        value=self.workspace.snapshot()['protocol']
        self.assertTrue(value['available']);self.assertFalse(value['live_process_verified'])
        self.assertEqual(value['snapshot']['counts']['registered'],11)
        self.assertEqual(value['snapshot']['sessions'][0]['status'],'sin_observacion')
        self.assertEqual(before,{p.name:p.read_bytes() for p in folder.iterdir()})

    def test_changed_publication_is_not_reported_as_valid(self):
        folder=self.publication();write(folder/'publication.json',dict(fake=True))
        self.assertFalse(self.workspace.snapshot()['protocol']['available'])

    def test_different_protocol_hash_is_rejected(self):
        folder=self.publication();write(folder/'registered_protocol.json',dict(protocol={},sha256='bad'))
        self.assertFalse(self.workspace.snapshot()['protocol']['available'])

    def test_absent_reports_and_models_remain_unknown(self):
        value=self.workspace.snapshot();self.assertIsNone(value['validation']);self.assertFalse(value['protocol']['available'])
        self.assertFalse(value['learning']['rollback_available']);self.assertEqual(value['learning']['versions'],[])

    def test_manifest_catalog_cannot_select_synthetic_or_arbitrary_paths(self):
        directory=self.root/'config/training-manifests'
        write(directory/'real.json',dict(source_kind='eligible_historical_training',version='batch-test-eligible'))
        write(directory/'synthetic.json',dict(source_kind='synthetic_fixture',version='batch-test-fake'))
        self.assertEqual([m['id'] for m in self.workspace.learning()['manifests']],['real'])
        for name in ['../secret','C:/private','synthetic',None]:
            with self.assertRaises(ValueError):self.workspace.manifest(name)
        self.assertEqual(self.workspace.manifest('real').name,'real.json')

    def test_inventory_is_copy_and_cache_does_not_rewrite_files(self):
        self.publication();a=self.workspace.snapshot();a['protocol']['available']=False
        self.assertTrue(self.workspace.snapshot()['protocol']['available'])

    def test_protocol_must_match_the_registered_local_plan(self):
        self.publication();write(self.root/'protocols/xnys-20261110-20261123-v1-r2.json',dict(protocol={},sha256=digest({})))
        self.assertFalse(self.workspace.snapshot()['protocol']['available'])

    def test_dashboard_markup_balanced_unique_and_eight_sibling_views(self):
        class Markup(HTMLParser):
            def __init__(self):super().__init__();self.stack=[];self.ids=set();self.views=[]
            def handle_starttag(self,tag,attrs):
                attrs=dict(attrs)
                if 'id' in attrs:
                    assert attrs['id'] not in self.ids,attrs['id'];self.ids.add(attrs['id'])
                    if attrs['id'].startswith('view-'):
                        assert self.stack[-1]=='main';self.views.append(attrs['id'])
                if tag not in {'meta','link','input','br','hr','img','source','wbr'}:self.stack.append(tag)
            def handle_endtag(self,tag):assert self.stack.pop()==tag
            def handle_startendtag(self,tag,attrs):pass
        check=Markup();check.feed((Path(__file__).resolve().parents[1]/'integrated/static/index.html').read_text(encoding='utf-8'))
        self.assertFalse(check.stack);self.assertEqual(len(check.views),7);self.assertNotIn('view-mexc',check.views)


class FakeRegistry:
    def __init__(self):
        self.calls=[];self.entered=threading.Event();self.release=threading.Event();self.fail=False
    def state(self):return dict(state='recopilando',active_model='frozen')
    def train(self,path):
        self.calls.append(('train',Path(path).name));self.entered.set();self.release.wait(10)
        if self.fail:raise ValueError('PRIVATE_EXCEPTION_MUST_NOT_LEAK')
        return {}
    def promote(self,version):self.calls.append(('promote',version));return {}
    def rollback(self):self.calls.append(('rollback',None));return {}


class WorkspaceHTTP(test_integrated_http.HTTPTests):
    def setUp(self):
        super().setUp();self.service.workspace=Workspace(Path(self.temp.name))
        self.registry=FakeRegistry();self.service.registry=self.registry
        write(Path(self.temp.name)/'config/training-manifests/eligible.json',dict(source_kind='eligible_historical_training',version='batch-test-eligible'))
        self.addCleanup(self.registry.release.set)
    def learn(self,action='train',selection='eligible',key='analysis-1234567890123456',headers=None):
        return self.request('/api/learning','POST',dict(action=action,selection=selection,id=key),headers)

    def test_workspace_requires_login_and_get_never_trains(self):
        self.assertEqual(self.request('/api/workspace')[0],401);self.login()
        self.assertEqual(self.request('/api/workspace')[0],200)
        self.assertEqual(self.registry.calls,[]);self.assertFalse(self.engine.entries)

    def test_activity_is_authenticated_read_only_and_paginated(self):
        self.assertEqual(self.request('/api/activity')[0],401);self.login()
        for i in range(205):self.service.audit.event('fixture-event',dict(index=i))
        seen=set();cursor='';pages=0
        while True:
            status,data,_=self.request('/api/activity'+cursor);self.assertEqual(status,200);pages+=1
            for e in data['events']:
                self.assertNotIn(e['seq'],seen);seen.add(e['seq']);self.assertNotIn('owner',e)
            if data['next_before'] is None:break
            cursor='?before='+str(data['next_before'])
        self.assertEqual(pages,3);self.assertEqual(len(seen),206)
        self.assertEqual(self.request('/api/activity?before=-1')[0],400)
        self.assertEqual(self.request('/api/activity?before=invalid')[0],400)
        self.assertEqual(self.registry.calls,[])

    def test_learning_requires_origin_csrf_and_whitelisted_manifest(self):
        self.login();self.assertEqual(self.learn(headers={'X-CSRF-Token':'bad'})[0],403)
        self.assertEqual(self.learn(headers={'Origin':'http://evil.test'})[0],403)
        self.assertEqual(self.learn(selection='../private')[0],409);self.assertEqual(self.registry.calls,[])

    def test_manual_job_blocks_activation_duplicates_and_keeps_observer(self):
        self.login();self.control('observe')
        self.assertEqual(self.learn()[0],200);self.assertTrue(self.registry.entered.wait(2))
        self.assertEqual(self.control('start')[0],409);self.assertEqual(self.control('manage')[0],409)
        self.assertEqual(self.learn(key='analysis-other-1234567890')[0],409)
        self.assertTrue(self.service.observer.state()['model_observation']['enabled'])
        self.registry.release.set();self.service.learning_thread.join(3)
        self.assertEqual(self.service.learning_job['state'],'done');self.assertFalse(self.engine.entries)
        self.assertEqual(self.learn()[0],200);self.assertEqual(len(self.registry.calls),1)

    def test_active_operations_block_model_changes(self):
        self.start();self.assertEqual(self.learn()[0],409);self.assertEqual(self.registry.calls,[])
        self.control('stop')

    def test_analysis_promotion_and_failure_never_enable_trading(self):
        self.login();self.assertEqual(self.learn('promote','frozen')[0],200);self.service.learning_thread.join(3)
        self.assertEqual(self.registry.calls,[('promote','frozen')]);self.assertFalse(self.engine.entries)
        self.registry.fail=True;self.registry.release.set();self.assertEqual(self.learn(key='analysis-failure-123456789')[0],200)
        self.service.learning_thread.join(3);payload=json.dumps(self.service.state())
        self.assertEqual(self.service.learning_job['state'],'failed');self.assertNotIn('PRIVATE_EXCEPTION',payload);self.assertFalse(self.engine.entries)
