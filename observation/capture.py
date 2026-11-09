"""Coherent read-only captures, reusing the existing analyzer's strict chain reader."""
import shutil,time,uuid,os
from pathlib import Path
from .common import EXPECTED_MODEL_SHA,EXPECTED_FROZEN_SHA,ObservationError,canonical,instant,now,read_json,sha,stamp
from .analysis.core import read_records
ZERO='0'*64
def write_new(path,obj):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('xb') as f:f.write(canonical(obj)+b'\n');f.flush();os.fsync(f.fileno())
def capture(source,destination,model_run,at=None,attempts=5,after_copy=None):
    source=Path(source);dest=Path(destination)
    if dest.exists():raise ObservationError('capture_destination_exists')
    if dest.resolve().is_relative_to(source.resolve()) or source.resolve().is_relative_to(dest.resolve()):raise ObservationError('overlapping_capture_paths')
    dest.mkdir(parents=True)
    current=at if callable(at) else lambda: at or now()
    started=stamp(current());accepted=None;history=[]
    for attempt in range(1,attempts+1):
        target=dest/'capturas'/('intento-%02d'%attempt);target.mkdir(parents=True)
        try:
            if not (source/'observer.json').exists():
                # Not an invented market journal: manifest explicitly records no source.
                if source.exists() and any(p.name!='writer.lock' for p in source.iterdir()):raise ObservationError('unidentified_observation_directory')
                (target/'journal.jsonl').write_bytes(b'');records=[];marker=None;data=b''
            else:
                marker=(source/'observer.json').read_bytes()
                shutil.copyfile(source/'journal.jsonl',target/'journal.jsonl')
                if after_copy:after_copy(attempt,target)
                records=read_records(target/'journal.jsonl')
                data=(target/'journal.jsonl').read_bytes()
                with (source/'journal.jsonl').open('rb') as f:
                    if f.read(len(data))!=data:raise ObservationError('source_prefix_changed')
                if (source/'observer.json').read_bytes()!=marker:raise ObservationError('source_marker_changed')
                (target/'observer.json').write_bytes(marker)
            read_at=stamp(current())
            history.append(dict(attempt=attempt,accepted=True,bytes=len(data)));accepted=target;break
        except (AssertionError,ValueError,ObservationError,OSError) as e:
            history.append(dict(attempt=attempt,accepted=False,error=e.code if isinstance(e,ObservationError) else type(e).__name__,copy_preserved=True))
            if attempt==attempts:
                write_new(dest/'capture_failed.json',dict(attempts=history,no_truncation=True,no_source_changes=True))
                raise ObservationError('coherent_capture_unavailable') from None
            time.sleep(.05)
    archives={}
    for row in records:
        if row['kind']!='market_response':continue
        m=row['payload'];rel=Path(m['archive'])
        if len(rel.parts)!=2 or rel.parts[0]!='raw' or '..' in rel.parts or rel.suffix!='.gz':raise ObservationError('archive_path_rejected')
        key=rel.as_posix()
        if key in archives:
            if archives[key]!=m['archive_sha256']:raise ObservationError('archive_identity_changed')
            continue
        original=source/rel
        if original.is_symlink() or (hasattr(original,'is_junction') and original.is_junction()):raise ObservationError('linked_archive_rejected')
        if sha(original)!=m['archive_sha256']:raise ObservationError('raw_archive_changed')
        (accepted/rel).parent.mkdir(exist_ok=True);shutil.copyfile(original,accepted/rel)
        if sha(accepted/rel)!=m['archive_sha256'] or sha(original)!=m['archive_sha256']:raise ObservationError('archive_copy_mismatch')
        archives[key]=m['archive_sha256']
    if marker is not None:
        with (source/'journal.jsonl').open('rb') as f:
            if f.read(len(data))!=data:raise ObservationError('source_prefix_changed')
        if (source/'observer.json').read_bytes()!=marker:raise ObservationError('source_marker_changed')
    run=Path(model_run)
    if sha(run/'bundle.joblib')!=EXPECTED_MODEL_SHA or sha(run/'frozen.json')!=EXPECTED_FROZEN_SHA:raise ObservationError('frozen_artifact_changed')
    art=dest/'artefactos';art.mkdir()
    for name in ['bundle.joblib','frozen.json','feature_contract.json']:
        shutil.copyfile(run/name,art/name)
        if sha(run/name)!=sha(art/name):raise ObservationError('artifact_copy_mismatch')
    import joblib
    prior=joblib.load(art/'bundle.joblib')['models']['prior']
    write_new(dest/'referencia_congelada.json',dict(constants=prior['prior'],training_only=True,fit_rows=prior['fit_rows']))
    files=[dict(path=p.relative_to(dest).as_posix(),bytes=p.stat().st_size,sha256=sha(p)) for folder in [accepted,art] for p in sorted(folder.rglob('*')) if p.is_file()]
    cutoff=read_at;finished=stamp(current())
    if records and instant(records[-1]['recorded_at'])>instant(cutoff):raise ObservationError('capture_clock_before_evidence')
    manifest=dict(schema=1,source=str(source),snapshot=accepted.relative_to(dest).as_posix(),files=files,attempts=history,journal_records=len(records),journal_sha256=sha(accepted/'journal.jsonl'),journal_head=records[-1]['sha256'] if records else ZERO,cut_recorded_at=cutoff,last_recorded_at=records[-1]['recorded_at'] if records else None,capture_started_utc=started,capture_finished_utc=finished,archives=len(archives),no_observation_source=marker is None,no_source_writes=True,no_network=True,no_new_labels=True,credentials_copied=False)
    write_new(dest/'manifest_captura.json',manifest)
    return manifest
