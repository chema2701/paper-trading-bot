"""Session and cumulative views over the reused prospective analyzer, with fixed denominators."""
import contextlib,csv,io,json,math
from collections import Counter
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from .analysis import core
from .capture import write_new
from .common import digest,instant,read_json,sha,stamp
from .protocol import expected_signals

def csvread(path):
    with Path(path).open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def rows_csv(path,rows,fields=None):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    core.csvout(path,rows,fields)
def number(x):return None if x is None or x=='' else float(x)
def display(x):return '—' if x is None else f'{x:.6f}' if isinstance(x,float) else str(x)
def markdown_table(rows,fields):
    return '| '+' | '.join(title for key,title in fields)+' |\n| '+' | '.join('---' for _ in fields)+' |\n'+''.join('| '+' | '.join(display(row.get(key)) for key,title in fields)+' |\n' for row in rows)
def read_scored(path):
    rows=csvread(path)
    for r in rows:
        for k in ['p_up_5m','p_net','prior_up_5m','prior_net_positive','observation_delay_ms']:r[k]=float(r[k])
        for k in ['up_5m','net_positive']:r[k]=int(r[k])
        r['late_resolution']=r['late_resolution']=='True'
    return rows
def assess_quality(q,successful_coverage,registration_coverage,broad,resolution,invalid_fraction,p95,minimum_margin):
    # Inputs contain no labels or scores; quality cannot select favorable outcomes.
    return dict(
        successful_minute_coverage=successful_coverage is not None and successful_coverage>=q['min_successful_minute_coverage'],
        registration_coverage=registration_coverage is not None and registration_coverage>=q['min_registration_coverage'],
        breadth=broad>=q['min_assets_with_20pct_registration'],
        resolved_fraction=resolution is not None and resolution>=q['min_resolved_fraction'],
        invalid_fraction=invalid_fraction is not None and invalid_fraction<=q['max_invalid_fraction'],
        signal_latency=p95 is not None and p95<=q['max_signal_to_issue_p95_ms'],
        commit_margin=minimum_margin is not None and minimum_margin>=q['min_commit_margin_ms'],
        integrity=True)
def make_reports(capture_root,output,plan,protocol_sha,closed_sessions,runner=core.run,publish_sessions=None):
    capture_root=Path(capture_root);output=Path(output);output.mkdir(parents=True,exist_ok=True)
    closed=set(closed_sessions);publish=set(publish_sessions) if publish_sessions is not None else closed
    manifest=read_json(capture_root/'manifest_captura.json')
    asof=instant(manifest['cut_recorded_at'])
    with contextlib.redirect_stdout(io.StringIO()):
        result=runner(capture_root,output/'analysis',allowed_sessions=sorted(closed))
    scored=read_scored(output/'analysis/observaciones_evaluadas.csv')
    states=csvread(output/'analysis/estado_predicciones.csv')
    cycles=csvread(output/'analysis/cobertura_por_ciclo.csv')
    records=core.read_records(capture_root/manifest['snapshot']/'journal.jsonl')
    predictions={r['payload']['id']:r['payload'] for r in records if r['kind']=='prediction'}
    commits={r['payload']['id']:r for r in records if r['kind']=='prediction_committed'}
    errors=[r['payload'] for r in records if r['kind']=='error']
    session_reports={};baseline=plan['training_reference']['constants']
    if baseline!=result['baseline']:raise AssertionError('frozen_training_reference_changed')
    for spec in plan['sessions']:
        day=spec['session']
        if day not in closed:continue
        group=[r for r in scored if r['session']==day];rows=[r for r in states if r['session']==day]
        counts=Counter(r['status'] for r in rows)
        valid=[r for r in rows if r['status']!='invalid']
        expected=set(expected_signals(spec));slot_count=len(expected)*len(plan['eligible_symbols'])
        cyc=[r for r in cycles if r['signal_anchor'] in expected]
        observed=len({r['signal_anchor'] for r in cyc});successful=len({r['signal_anchor'] for r in cyc if int(r['successful_requests'])>0})
        # Zero counts are known facts; coverage is unknown if no source evidence exists.
        observed_any=bool(rows or cyc)
        registrations=len(valid)
        successful_coverage=successful/len(expected) if observed_any else None
        registration_coverage=registrations/slot_count if observed_any else None
        resolution=len(group)/registrations if registrations else None
        invalid_fraction=counts['invalid']/len(rows) if rows else None
        pc=Counter(r['symbol'] for r in valid)
        broad=sum(pc[s]/len(expected)>=plan['quality']['min_asset_registration_fraction'] for s in plan['eligible_symbols'])
        latency=[predictions[r['id']]['latency_since_signal_ms'] for r in valid]
        margins=[(instant(predictions[r['id']]['registration_deadline'])-instant(commits[r['id']]['recorded_at'])).total_seconds()*1000 for r in valid]
        p95=core.quantile(latency,.95);minimum_margin=min(margins,default=None)
        q=plan['quality']
        quality_checks=assess_quality(q,successful_coverage,registration_coverage,broad,resolution,invalid_fraction,p95,minimum_margin)
        qualified=all(quality_checks.values())
        status='sin_observacion' if not observed_any else 'suficiente_descriptiva' if qualified else 'cobertura_o_calidad_insuficiente'
        counts=dict(registered=registrations,evaluated=len(group),pending=counts['pending'],missing=counts['missing'],invalid=counts['invalid'],late_resolutions=sum(r['late_resolution'] for r in group))
        metrics=core.paired(group,baseline,'session','',day)
        assert len({r['evaluated_ids_sha256'] for r in metrics})==1
        assets=[]
        for symbol in plan['eligible_symbols']:
            assets.extend(core.paired([r for r in group if r['symbol']==symbol],baseline,'asset_session',symbol,day))
        bias=[]
        for state in ['evaluated','missing','pending','invalid']:
            subset=[r for r in rows if r['status']==state]
            bias.append(dict(status=state,n=len(subset),mean_p_up_5m=sum(float(r['p_up_5m']) for r in subset)/len(subset) if subset else None,mean_p_net=sum(float(r['p_net']) for r in subset)/len(subset) if subset else None))
        sensitivity=[]
        for target,field in core.TARGETS:
            n=len(group)+counts['missing'];k=sum(r[target] for r in group)
            sensitivity.append(dict(target=target,evaluated_events=k,denominator_evaluated_plus_missing=n,frequency_all_missing_zero=k/n if n else None,frequency_all_missing_one=(k+counts['missing'])/n if n else None,pending_not_imputed=True))
        report=dict(protocol_sha256=protocol_sha,session=day,as_of=stamp(asof),scheduled_for=spec['report_due'],last_recorded_at=manifest.get('last_recorded_at'),status=status,counts=counts,metrics=metrics,quality_passed=qualified,quality_checks=quality_checks,coverage=dict(expected_minutes=len(expected),eligible_assets=len(plan['eligible_symbols']),expected_asset_minutes=slot_count,query_minutes_observed=observed,query_minutes_successful=successful,successful_minute_coverage=successful_coverage,registration_coverage=registration_coverage,assets_at_least_20pct=broad,resolved_fraction=resolution,invalid_fraction=invalid_fraction),latency=dict(signal_to_issue_p95_ms=p95,min_commit_margin_ms=minimum_margin),error_counts=dict(Counter(e['code'] for e in errors if instant(e['at']).astimezone(ZoneInfo('America/New_York')).date().isoformat()==day)),conclusion='evidencia insuficiente para generalizar o autorizar operaciones',policy='NO OPERAR',profitability_proven=False,historical_test=False,sample_dependence='Overlapping forecasts and common market/SPY exposure; n is not independent trials.',intervals=None)
        if day in publish:
            folder=output/'sessions'/day;folder.mkdir(parents=True)
            write_new(folder/'report.json',report)
            rows_csv(folder/'metrics.csv',metrics);rows_csv(folder/'metrics_by_asset.csv',assets)
            rows_csv(folder/'states.csv',rows,list(rows[0]) if rows else ['id','symbol','session','status'])
            rows_csv(folder/'missing_bias.csv',bias);rows_csv(folder/'missing_sensitivity.csv',sensitivity)
            metric_display=[dict(target=r['target'],model=r['model'],n=r['n'],frequency=r['event_frequency'],mean_probability=r['mean_probability'],brier=r['brier'],log_loss=r['log_loss'],delta_brier=r['delta_brier_vs_prior'],delta_log_loss=r['delta_log_loss_vs_prior']) for r in metrics]
            text=f"""# Sesión {day}

    Política **NO OPERAR**. Estado: **{status}**. Corte real: {stamp(asof)}.
    Corte programado mínimo: {spec['report_due']}; último evento disponible: {manifest.get('last_recorded_at')}.
    Un inicio tardío del programa conserva esta fecha real; no simula haber generado al cierre.

    Registrados {counts['registered']}; evaluados {counts['evaluated']}; pendientes {counts['pending']};
    ausentes {counts['missing']}; inválidos {counts['invalid']}; resoluciones tardías {counts['late_resolutions']}.
    Evaluado significa que existe etiqueta registrada, no acierto.

    """+markdown_table(metric_display,[('target','Objetivo'),('model','Modelo'),('n','n'),('frequency','Frecuencia'),('mean_probability','P media'),('brier','Brier'),('log_loss','Log-loss'),('delta_brier','Delta Brier'),('delta_log_loss','Delta log-loss')])+f"""
    Se usan exactamente los mismos IDs y etiquetas en ambos modelos por objetivo y grupo.
    La referencia TR permanece {baseline}; no se ajustó a estos resultados.
    Objetivo principal: net_positive (Brier, con log-loss de apoyo); secundario: up_5m.

    Denominador fijo: {slot_count} pares de {len(expected)} minutos por {len(plan['eligible_symbols'])} activos.
    Consultas exitosas: {successful}; cobertura {display(successful_coverage)}.
    Cobertura de pronósticos: {display(registration_coverage)}; resueltos {display(resolution)}.
    Calidad aprobada: {qualified}; comprobaciones: {quality_checks}.
    No se excluyeron activos, minutos o sesiones por sus resultados ni por fallar calidad.
    Las métricas vacías se muestran como —; no significan cero.

    metrics_by_asset.csv desglosa cada activo y objetivo, incluido n=0. missing_bias.csv compara las
    probabilidades entre estados y missing_sensitivity.csv da extremos de frecuencia, sin inventar etiquetas.
    Las ausencias pueden seleccionar activos/minutos líquidos o de baja latencia; no se presupone ausencia al azar.
    Los pendientes y ausentes conservan exactamente su estado en el diario; no se crean etiquetas en este proceso.

    Los pronósticos se solapan y los activos dependen de mercado/SPY. No se calculan intervalos o p-valores.
    Diez sesiones no garantizan potencia estadística. Se admite evidencia insuficiente. No se demuestra
    rentabilidad ni se habilitan órdenes por una mejora de score. Costos y aperturas son supuestos del experimento.
    """
            with (folder/'INFORME.md').open('x',encoding='utf-8') as f:f.write('\n'.join(line[4:] if line.startswith('    ') else line for line in text.splitlines())+'\n')
        session_reports[day]=report
    pooled=core.paired(scored,baseline,'accumulated')
    per_asset=[]
    for symbol in plan['eligible_symbols']:per_asset.extend(core.paired([r for r in scored if r['symbol']==symbol],baseline,'asset',symbol))
    macro=[]
    for target,field in core.TARGETS:
        differences=[next(m for m in r['metrics'] if m['model']=='mlp' and m['target']==target) for r in session_reports.values() if r['counts']['evaluated']]
        macro.append(dict(target=target,contributing_sessions=len(differences),mean_session_delta_brier=sum(r['delta_brier_vs_prior'] for r in differences)/len(differences) if differences else None,mean_session_delta_log_loss=sum(r['delta_log_loss_vs_prior'] for r in differences)/len(differences) if differences else None,unobserved_sessions_not_zero=True))
    all_sessions=[]
    for spec in plan['sessions']:
        day=spec['session'];report=session_reports.get(day)
        all_sessions.append(dict(session=day,status=report['status'] if report else 'en_curso' if instant(spec['open'])<=asof<instant(spec['report_due']) else 'programada',report_due=spec['report_due'],registered=report['counts']['registered'] if report else None,evaluated=report['counts']['evaluated'] if report else None,pending=report['counts']['pending'] if report else None,missing=report['counts']['missing'] if report else None,invalid=report['counts']['invalid'] if report else None,late_resolutions=report['counts']['late_resolutions'] if report else None,registration_coverage=report['coverage']['registration_coverage'] if report else None,quality_passed=report['quality_passed'] if report else None))
    qualified=sum(r['quality_passed'] for r in session_reports.values())
    cumulative=dict(counts={k:sum(r['counts'][k] for r in session_reports.values()) for k in ['registered','evaluated','pending','missing','invalid','late_resolutions']},expected_asset_minutes_closed=sum(r['coverage']['expected_asset_minutes'] for r in session_reports.values()),unobserved_sessions=[day for day,r in session_reports.items() if r['status']=='sin_observacion'],protocol_sha256=protocol_sha,as_of=stamp(asof),closed_sessions=len(closed),total_sessions=10,qualified_sessions=qualified,window_complete=len(closed)==10,minimum_qualified_sessions=plan['quality']['minimum_qualified_sessions'],sessions=all_sessions,metrics=pooled,macro_session_differences=macro,conclusion='evidencia insuficiente para generalizar o autorizar operaciones',policy='NO OPERAR',intervals=None,quality_failures_never_removed=True,profitability_proven=False,late_resolutions=sum(r['counts']['late_resolutions'] for r in session_reports.values()))
    folder=output/'accumulated';folder.mkdir()
    write_new(folder/'report.json',cumulative);rows_csv(folder/'metrics.csv',pooled);rows_csv(folder/'metrics_by_asset.csv',per_asset);rows_csv(folder/'sessions.csv',all_sessions);rows_csv(folder/'macro_session_differences.csv',macro)
    with (folder/'INFORME.md').open('x',encoding='utf-8') as f:
        f.write('# Acumulado prospectivo — NO OPERAR\n\nCorte: '+stamp(asof)+'\n\n'+markdown_table(all_sessions,[('session','Sesión'),('status','Estado'),('registered','Registrados'),('evaluated','Evaluados'),('pending','Pendientes'),('missing','Ausentes'),('invalid','Inválidos'),('late_resolutions','Tardíos'),('registration_coverage','Cobertura')])+'\n'+markdown_table(pooled,[('target','Objetivo'),('model','Modelo'),('n','n'),('event_frequency','Frecuencia'),('mean_probability','P media'),('brier','Brier'),('log_loss','Log-loss'),('delta_brier_vs_prior','Delta Brier'),('delta_log_loss_vs_prior','Delta log-loss')])+f'\nCalificadas: {qualified}/10. No se extendió la ventana ni se excluyeron sesiones por calidad o resultados.\n\nEl pooled pondera filas y activos más observados. macro_session_differences.csv pondera por igual solo las sesiones con evaluados e indica su denominador; las faltantes no valen cero. Ambos son descriptivos. No se asume independencia entre filas o activos. No hay intervalos o p-valores y diez sesiones no garantizan potencia.\n\nConclusión admisible: **evidencia insuficiente**. Una mejora probabilística no demuestra rentabilidad ni autoriza operaciones.\n')
    return session_reports,cumulative
