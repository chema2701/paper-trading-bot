"""Same-process, opt-in reporting coordinator. Never fetches market data or creates labels."""
import copy,os,threading,uuid
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from .capture import capture,write_new
from .common import ObservationError,canonical,digest,instant,now,read_json,safe_path,sha,stamp
from .journal import Journal
from .protocol import ROOT,load,expected_signals
from .session_reports import make_reports

class StateLock:
    def __init__(self,path):
        self.file=Path(path).open('a+b')
        try:
            self.file.seek(0,os.SEEK_END)
            if not self.file.tell():self.file.write(b'0');self.file.flush()
            self.file.seek(0)
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(self.file.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            self.file.close();raise ObservationError('protocol_process_already_running') from None
    def close(self):
        if not self.file:return
        self.file.seek(0)
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(self.file.fileno(),msvcrt.LK_UNLCK,1)
        else:
            import fcntl
            fcntl.flock(self.file.fileno(),fcntl.LOCK_UN)
        self.file.close();self.file=None

class ProtocolManager:
    def __init__(self,plan_path,data_dir,state_dir,model_run,clock=now,runtime_root=ROOT.parent,report_builder=make_reports):
        self.plan_path=Path(plan_path);self.plan,self.protocol_sha=load(self.plan_path)
        self.file_sha=sha(self.plan_path);self.clock=clock;self.root=safe_path(runtime_root)
        self.data_dir=safe_path(data_dir);self.state_dir=safe_path(state_dir);self.model_run=Path(model_run)
        if (self.data_dir!=self.root/self.plan['relative_data_directory']
                or self.state_dir!=self.root/self.plan['relative_state_directory']):
            raise ObservationError('protocol_requires_independent_runtime_paths')
        self.lock=None;self.activation=None;self.report_builder=report_builder
        self.mutex=threading.RLock();self.tick_lock=threading.Lock();self.closing=threading.Event()
        self.latest={};self.latest_keys={};self.cumulative=None;self.last_attempt=None;self.last_error=None
        self.generating=False;self.offline_cache=None;self.offline_stat=None;self.last_cut=None;self.last_attempt_key=None
    def activate(self,reports_only=False):
        if self.lock:return
        receipt=self.state_dir/'activation.json'
        if reports_only and not receipt.exists():raise ObservationError('protocol_not_activated')
        if not receipt.exists() and self.data_dir.exists() and any(self.data_dir.iterdir()):
            raise ObservationError('first_activation_requires_new_empty_journal_directory')
        self.state_dir.mkdir(parents=True,exist_ok=True)
        lock=StateLock(self.state_dir/'protocol.lock')
        try:
            if receipt.exists():
                activation=read_json(receipt)
                if (activation['protocol_sha256']!=self.protocol_sha or activation['protocol_file_sha256']!=self.file_sha or activation['source_directory']!=str(self.data_dir)
                        or activation['state_directory']!=str(self.state_dir)):
                    raise ObservationError('protocol_activation_identity_changed')
            else:
                activation=dict(protocol_sha256=self.protocol_sha,protocol_file_sha256=self.file_sha,activated_at=stamp(self.clock()),source_directory=str(self.data_dir),state_directory=str(self.state_dir),mode='manual_dashboard_start',no_orders=True,policy='NO OPERAR')
                write_new(receipt,activation)
            self.activation=activation;self.lock=lock;self._load_publications()
        except BaseException:
            lock.close();self.lock=None;self.activation=None;raise
    def _load_publications(self):
        for path in sorted((self.state_dir/'cuts').glob('*/publication.json')):
            manifest=read_json(path.parent/'MANIFEST.json')
            found=next((r for r in manifest['files'] if r['path']=='publication.json'),None)
            if not found or sha(path)!=found['sha256']:raise ObservationError('published_report_changed')
            p=read_json(path)
            if p['protocol_sha256']!=self.protocol_sha:raise ObservationError('published_protocol_identity_changed')
            self._accept(p,path.parent)
    def _accept(self,p,folder):
        for day,report in p['sessions'].items():
            self.latest[day]=report;self.latest_keys[day]=p['session_keys'][day]
        self.cumulative=p['cumulative'];self.last_cut=str(folder)
    def allows_observation(self,at):
        if not self.lock or self.closing.is_set():return False
        if sha(self.plan_path)!=self.file_sha:raise ObservationError('registered_protocol_changed')
        at=instant(at)
        return any(instant(s['open'])<=at<instant(s['report_due']) for s in self.plan['sessions'])
    def _journal(self,source):
        if source is not None and source.journal is not None:return source.journal
        marker=self.data_dir/'observer.json'
        if not marker.exists():return None
        stat=(self.data_dir/'journal.jsonl').stat();key=(stat.st_size,stat.st_mtime_ns)
        if self.offline_stat!=key:
            self.offline_cache=Journal(self.data_dir,self.plan['model_sha256'],self.plan['frozen_sha256'],read_only=True)
            self.offline_stat=key
        return self.offline_cache
    def _keys(self,journal,closed):
        keys={}
        if journal is None:return {day:digest([self.protocol_sha,day,'no_source']) for day in closed}
        with journal.lock:
            for day in closed:
                spec=next(s for s in self.plan['sessions'] if s['session']==day);expected=set(expected_signals(spec))
                rows=[]
                for key,p in journal.predictions.items():
                    if p['session']!=day:continue
                    if instant(p['issued_at'])<instant(self.activation['activated_at']):
                        raise ObservationError('forecast_before_protocol_activation')
                    rows.append((key,p.get('record_sha256'),key in journal.committed,journal.invalid.get(key),journal.outcomes.get(key)))
                queries=set()
                for m in journal.requests:
                    pa=m['params']
                    if pa['timeframe']!='1Min' or abs((instant(pa['end'])-instant(pa['start'])).total_seconds()-5400)>1:continue
                    anchor=stamp((instant(pa['end'])+timedelta(microseconds=1)).replace(second=0,microsecond=0))
                    if anchor in expected:queries.add((anchor,m.get('http_status')))
                errors=[e for e in journal.errors if instant(e['at']).astimezone(ZoneInfo('America/New_York')).date().isoformat()==day]
                keys[day]=digest([self.protocol_sha,day,sorted(rows),sorted(queries),errors]) if rows or queries or errors else digest([self.protocol_sha,day,'no_source'])
        return keys
    def tick(self,source=None):
        if not self.lock or self.closing.is_set() or not self.tick_lock.acquire(blocking=False):return False
        stage=None
        try:
            at=instant(self.clock())
            closed=[s['session'] for s in self.plan['sessions'] if instant(s['report_due'])<=at]
            if not closed:return False
            keys=self._keys(self._journal(source),closed)
            changed=[d for d in closed if self.latest_keys.get(d)!=keys[d]]
            if not changed:return False
            attempt_key=digest(keys)
            if self.last_error and self.last_attempt_key==attempt_key and self.last_attempt and (at-self.last_attempt).total_seconds()<self.plan['minimum_revision_interval_seconds']:return False
            self.last_attempt_key=attempt_key
            is_initial=any(d not in self.latest_keys for d in closed)
            if not is_initial and self.last_attempt and (at-self.last_attempt).total_seconds()<self.plan['minimum_revision_interval_seconds']:return False
            self.last_attempt=at
            with self.mutex:self.generating=True;self.last_error=None
            stage=self.state_dir/('incomplete-'+uuid.uuid4().hex[:12]);stage.mkdir()
            snap=stage/'capture'
            manifest=capture(self.data_dir,snap,self.model_run,at=self.clock)
            captured=Journal(snap/manifest['snapshot'],self.plan['model_sha256'],self.plan['frozen_sha256'],read_only=True) if not manifest['no_observation_source'] else None
            try:keys=self._keys(captured,closed)
            finally:
                if captured:captured.close()
            changed=[d for d in closed if self.latest_keys.get(d)!=keys[d]]
            if not changed:
                write_new(stage/'no_effective_change.json',dict(session_keys=keys,no_publication=True))
                return False
            reports,cumulative=self.report_builder(snap,stage/'reports',self.plan,self.protocol_sha,closed,publish_sessions=changed)
            reports={day:report for day,report in reports.items() if day in changed}
            # Do not publish an altered registration or a future-dated capture.
            if sha(self.plan_path)!=self.file_sha:raise ObservationError('registered_protocol_changed')
            (stage/'registered_protocol.json').write_bytes(self.plan_path.read_bytes())
            publication=dict(protocol_sha256=self.protocol_sha,as_of=manifest['cut_recorded_at'],journal_head=manifest['journal_head'],closed_sessions=closed,published_sessions=changed,session_keys={d:keys[d] for d in changed},sessions=reports,cumulative=cumulative)
            write_new(stage/'publication.json',publication)
            files=[dict(path=p.relative_to(stage).as_posix(),bytes=p.stat().st_size,sha256=sha(p)) for p in sorted(stage.rglob('*')) if p.is_file()]
            write_new(stage/'MANIFEST.json',dict(protocol_sha256=self.protocol_sha,files=files,no_source_changes=True,no_network=True,no_new_labels=True))
            target=self.state_dir/'cuts'/('cut-'+at.strftime('%Y%m%dT%H%M%S')+'-'+digest(keys)[:16])
            target.parent.mkdir(exist_ok=True)
            # Both directory targets are checked before the atomic directory move.
            if not stage.resolve().is_relative_to(self.state_dir.resolve()) or not target.resolve().is_relative_to(self.state_dir.resolve()):
                raise ObservationError('publication_path_outside_state')
            if target.exists():raise ObservationError('immutable_report_destination_exists')
            os.rename(stage,target)
            with self.mutex:self._accept(publication,target)
            return True
        except (Exception,SystemExit) as e:
            code=e.code if isinstance(e,ObservationError) else 'protocol_report_integrity_or_generation_error'
            with self.mutex:self.last_error=code
            self.last_attempt=instant(self.clock())
            write_new(self.state_dir/'failures'/(uuid.uuid4().hex+'.json'),dict(at=stamp(self.clock()),code=code,incomplete_directory=stage.name if stage else None,source_unchanged=True))
            return False
        finally:
            with self.mutex:self.generating=False
            self.tick_lock.release()
            if self.closing.is_set():self._release()
    def progress(self):
        at=instant(self.clock())
        with self.mutex:
            rows=[]
            for spec in self.plan['sessions']:
                r=self.latest.get(spec['session']);ended=instant(spec['report_due'])<=at
                status=r['status'] if r else 'informe_pendiente' if ended else 'esperando_corte' if instant(spec['close'])<=at else 'en_curso' if instant(spec['open'])<=at else 'programada'
                rows.append(dict(session=spec['session'],status=status,report_due=spec['report_due'],registered=r['counts']['registered'] if r else None,evaluated=r['counts']['evaluated'] if r else None,pending=r['counts']['pending'] if r else None,missing=r['counts']['missing'] if r else None,invalid=r['counts']['invalid'] if r else None,late_resolutions=r['counts']['late_resolutions'] if r else None,coverage=r['coverage']['registration_coverage'] if r else None,quality_passed=r['quality_passed'] if r else None))
            return dict(protocol_id=self.plan['protocol_id'],protocol_sha256=self.protocol_sha,registered_at=self.plan['registered_at'],activated=self.lock is not None,closed_sessions=sum(instant(s['close'])<=at for s in self.plan['sessions']),published_sessions=len(self.latest),qualified_sessions=sum(r['quality_passed'] for r in self.latest.values()),total_sessions=10,sessions=rows,primary_target='net_positive',secondary_target='up_5m',last_report_cut=self.cumulative['as_of'] if self.cumulative else None,generating=self.generating,last_error=self.last_error,conclusion='evidencia insuficiente para generalizar o autorizar operaciones',policy='NO OPERAR',window_extended=False,no_intervals=True)
    def _release(self):
        with self.mutex:
            if self.lock:self.lock.close();self.lock=None
    def close(self):
        self.closing.set()
        if not self.tick_lock.locked():self._release()
