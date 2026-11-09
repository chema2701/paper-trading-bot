"""Immutable registration and fixed XNYS schedule. No activation or network on import."""
from datetime import timedelta
from importlib.metadata import version
from pathlib import Path
import exchange_calendars as xcals
import joblib
from .common import EXPECTED_MODEL_SHA,EXPECTED_FROZEN_SHA,ObservationError,canonical,digest,instant,now,read_json,sha,stamp,safe_path
from .model import inspect_model

ROOT=Path(__file__).resolve().parent.parent
QUALITY=dict(min_successful_minute_coverage=.90,min_registration_coverage=.30,min_assets_with_20pct_registration=15,min_asset_registration_fraction=.20,min_resolved_fraction=.90,max_invalid_fraction=.01,max_signal_to_issue_p95_ms=20000,min_commit_margin_ms=2000,minimum_qualified_sessions=8,integrity_required=True)
def session_schedule(first,count=10):
    first=instant(first+'T00:00:00Z')
    cal=xcals.get_calendar('XNYS',start=(first-timedelta(days=7)).date(),end=(first+timedelta(days=max(70,count*3))).date())
    schedule=cal.schedule[cal.schedule.index>=first.date().isoformat()].iloc[:count]
    if len(schedule)!=count:raise ObservationError('calendar_window_unavailable')
    out=[]
    for day,row in schedule.iterrows():
        opened=row['open'].to_pydatetime();closed=row['close'].to_pydatetime()
        minutes=int((closed-opened).total_seconds()/60)
        # Same frozen features/model conditions: minute>=20; minute+6<session_minutes.
        signals=[stamp(opened+timedelta(minutes=m+1)) for m in range(20,minutes-6)]
        out.append(dict(session=str(day.date()),open=stamp(opened),close=stamp(closed),minutes=minutes,first_signal=signals[0],last_signal=signals[-1],expected_minutes=len(signals),report_due=stamp(closed+timedelta(minutes=15))))
    return out
def expected_signals(session):
    at=instant(session['first_signal']);last=instant(session['last_signal']);out=[]
    while at<=last:out.append(stamp(at));at+=timedelta(minutes=1)
    return out
def code_hashes(root=ROOT):
    paths=list((root/'observation').glob('*.py'))+list((root/'observation/analysis').glob('*.py'))
    paths += [root/'dashboard/__main__.py',root/'dashboard/static/app.js',root/'dashboard/static/index.html']
    return {p.relative_to(root).as_posix():sha(p) for p in sorted(paths)}
def register(path,first='2026-11-10',at=None,root=ROOT):
    if first!='2026-11-10':raise ObservationError('fixed_window_cannot_be_shifted')
    at=instant(at or now());frozen=inspect_model(root/'research/experiments/v1-iex-20261108')
    sessions=session_schedule(first,10)
    if at>=instant(sessions[0]['open']):raise ObservationError('registration_must_precede_window')
    models=joblib.load(root/'research/experiments/v1-iex-20261108/bundle.joblib')['models']
    prior=models['prior']
    if prior['family']!='prior' or any(x is not None for x in prior['calibrators'].values()):raise ObservationError('training_prior_not_recoverable')
    plan=dict(schema='ten-session-prospective-v1',protocol_id='xnys-20261110-20261123-v1',registered_at=stamp(at),activation='manual_dashboard_start_only',policy='no_operar',calendar='XNYS',calendar_package_version=version('exchange-calendars'),sessions=sessions,window_session_count=10,extension_allowed=False,exploratory_through='2026-11-09',primary_target='net_positive',primary_score='brier',supporting_score='log_loss',secondary_target='up_5m',model_sha256=EXPECTED_MODEL_SHA,frozen_sha256=EXPECTED_FROZEN_SHA,feature_contract=frozen['feature_contract'],eligible_symbols=frozen['eligible_symbols'],costs=frozen['config']['costs'],thresholds=frozen['thresholds'],training_reference=dict(constants=prior['prior'],fit_rows=prior['fit_rows'],fit_first_signal=prior['fit_first_signal'],fit_last_target=prior['fit_last_target'],calibrators=None),quality=QUALITY,report_delay_minutes=15,minimum_revision_interval_seconds=900,relative_data_directory='observations',relative_state_directory='reports',quality_policy='Flag every session; never select rows/assets/sessions by outcomes or remove low-quality rows from descriptive pooled scores.',uncertainty='No confidence intervals or p-values. Ten sessions do not guarantee power; overlapping forecasts and common market exposure remain dependent.',conclusion_policy='Evidence insufficient remains admissible. A score improvement never authorizes trades or proves profitability.',source_hashes=code_hashes(root))
    envelope=dict(protocol=plan,sha256=digest(plan))
    target=Path(path);target.parent.mkdir(parents=True,exist_ok=True)
    with target.open('xb') as f:f.write(canonical(envelope)+b'\n')
    return envelope
def load(path,root=ROOT,verify_code=True):
    envelope=read_json(path);p=envelope['protocol']
    if digest(p)!=envelope['sha256'] or p['schema']!='ten-session-prospective-v1':raise ObservationError('protocol_hash_mismatch')
    if (p['extension_allowed'] is not False or len(p['sessions'])!=10 or p['policy']!='no_operar'
            or p['model_sha256']!=EXPECTED_MODEL_SHA or p['frozen_sha256']!=EXPECTED_FROZEN_SHA
            or p['quality']!=QUALITY or p['calendar_package_version']!=version('exchange-calendars')):
        raise ObservationError('protocol_contract_changed')
    if p['sessions']!=session_schedule('2026-11-10',10) or instant(p['registered_at'])>=instant(p['sessions'][0]['open']):raise ObservationError('protocol_calendar_changed')
    frozen=inspect_model(root/'research/experiments/v1-iex-20261108')
    if (p['eligible_symbols']!=frozen['eligible_symbols'] or p['costs']!=frozen['config']['costs']
            or p['thresholds']!=frozen['thresholds'] or p['feature_contract']!=frozen['feature_contract']
            or p['training_reference']['constants']!={'up_5m':.49465,'net_positive':.11152}
            or p['primary_target']!='net_positive' or p['secondary_target']!='up_5m'
            or p['primary_score']!='brier' or p['exploratory_through']!='2026-11-09'
            or p['relative_data_directory']!='observations' or p['relative_state_directory']!='reports'):
        raise ObservationError('protocol_frozen_configuration_changed')
    if verify_code and p['source_hashes']!=code_hashes(root):raise ObservationError('protocol_implementation_changed')
    inspect_model(root/'research/experiments/v1-iex-20261108')
    return p,envelope['sha256']

def main(argv=None):
    import argparse,json
    from .protocol_runtime import ProtocolManager
    from .session_reports import make_reports
    from .capture import write_new
    p=argparse.ArgumentParser(description='Protocolo registrado; show es solo lectura. Sin descargas ni ordenes.')
    sub=p.add_subparsers(dest='command',required=True)
    for name in ['show','reports']:
        c=sub.add_parser(name);c.add_argument('--protocol',required=True)
    r=sub.add_parser('reproduce');r.add_argument('--cut',required=True);r.add_argument('--output',required=True)
    args=p.parse_args(argv);manager=None
    try:
        if args.command=='reproduce':
            cut=Path(args.cut);out=safe_path(args.output)
            if out.exists() or out.resolve().is_relative_to(cut.resolve()) or cut.resolve().is_relative_to(out.resolve()):raise ObservationError('new_independent_output_required')
            manifest=read_json(cut/'MANIFEST.json')
            for item in manifest['files']:
                rel=Path(item['path'])
                if rel.is_absolute() or '..' in rel.parts or sha(cut/rel)!=item['sha256']:raise ObservationError('cut_hash_mismatch')
            plan,ph=load(cut/'registered_protocol.json');publication=read_json(cut/'publication.json')
            if publication['protocol_sha256']!=ph:raise ObservationError('cut_protocol_mismatch')
            sessions,cumulative=make_reports(cut/'capture',out,plan,ph,publication['closed_sessions'],publish_sessions=publication['published_sessions'])
            files=[dict(path=f.relative_to(out).as_posix(),sha256=sha(f)) for f in sorted(out.rglob('*')) if f.is_file()]
            write_new(out/'REPRODUCTION.json',dict(protocol_sha256=ph,files=files,no_network=True,no_training=True,no_new_labels=True))
            print(json.dumps(dict(policy='NO OPERAR',reproduced_sessions=len(sessions),output=str(out))))
            return 0
        plan,ph=load(args.protocol)
        manager=ProtocolManager(args.protocol,ROOT.parent/plan['relative_data_directory'],ROOT.parent/plan['relative_state_directory'],ROOT/'research/experiments/v1-iex-20261108')
        if args.command=='reports':
            # Reports-only cannot create an activation receipt or start an observer.
            manager.activate(reports_only=True);manager.tick()
        print(json.dumps(manager.progress(),ensure_ascii=True,allow_nan=False))
        return 2 if manager.last_error else 0
    except (Exception,SystemExit) as e:
        code=e.code if isinstance(e,ObservationError) else 'protocol_unavailable'
        print('Protocolo detenido: '+str(code)+'; fuente y modelo sin cambios.')
        return 2
    finally:
        if manager:manager.close()

if __name__=='__main__':
    raise SystemExit(main())
