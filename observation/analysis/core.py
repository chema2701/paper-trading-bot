"""Offline audit and paired scores of recorded outcomes; no network, inference, fit or new labels."""
import argparse,collections,csv,datetime,gzip,hashlib,json,math
from pathlib import Path
from zoneinfo import ZoneInfo
FROZEN='b64de65d7a3f240f34402bad15f59953ddbbe1795c1c1d6d5d106f928c9fc3c4'
MODEL='9a48f35926db02f190c5acb2df79ac661e00fca008e7ad5b961b238e6d1b8782'
TARGETS=[('up_5m','p_up_5m'),('net_positive','p_net')]
def instant(s):
    d=datetime.datetime.fromisoformat(s.replace('Z','+00:00'));assert d.tzinfo is not None
    return d.astimezone(datetime.timezone.utc)
def stamp(d):return d.astimezone(datetime.timezone.utc).isoformat()
def canonical(x):return json.dumps(x,ensure_ascii=True,sort_keys=True,separators=(',',':'),allow_nan=False).encode('ascii')
def digest(x):return hashlib.sha256(canonical(x)).hexdigest()
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def dump(p,x):
    with Path(p).open('x',encoding='utf-8',newline='\n') as f:json.dump(x,f,ensure_ascii=True,sort_keys=True,indent=2,allow_nan=False);f.write('\n')
def csvout(p,rows,fields=None):
    fields=fields or (list(rows[0]) if rows else [])
    with Path(p).open('x',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)
def metrics(y,p):
    assert len(y)==len(p)
    if not y:return dict(n=0,events=0,event_frequency=None,mean_probability=None,brier=None,log_loss=None)
    assert all(v in (0,1) for v in y) and all(math.isfinite(v) and 0<=v<=1 for v in p)
    clipped=[max(1e-12,min(1-1e-12,v)) for v in p];n=len(y)
    return dict(n=n,events=sum(y),event_frequency=sum(y)/n,mean_probability=sum(p)/n,brier=sum((v-z)**2 for v,z in zip(p,y))/n,log_loss=-sum(z*math.log(v)+(1-z)*math.log(1-v) for v,z in zip(clipped,y))/n)
def quantile(x,q):
    if not x:return None
    x=sorted(x);i=(len(x)-1)*q;lo=math.floor(i);hi=math.ceil(i)
    return x[lo]+(x[hi]-x[lo])*(i-lo)
def describe(x):
    return dict(n=len(x),min=min(x) if x else None,median=quantile(x,.5),p95=quantile(x,.95),max=max(x) if x else None,mean=sum(x)/len(x) if x else None)
def read_records(path):
    rows=[];previous='0'*64
    with Path(path).open('rb') as f:
        for seq,line in enumerate(f,1):
            assert line.endswith(b'\n'),'journal_incomplete_tail'
            r=json.loads(line);c=dict(r);found=c.pop('sha256')
            assert r['seq']==seq and r['previous']==previous and digest(c)==found,'journal_hash_mismatch'
            previous=found;rows.append(r)
    return rows
def paired(group,baseline,level='',symbol='',session=''):
    out=[];ids=digest(sorted(x['id'] for x in group))
    for target,field in TARGETS:
        y=[x[target] for x in group];prior=metrics(y,[baseline[target]]*len(group))
        for model,prob in [('mlp',[x[field] for x in group]),('prior_training_constant',[baseline[target]]*len(group))]:
            m=metrics(y,prob)
            out.append(dict(level=level,symbol=symbol,session=session,target=target,model=model,**m,delta_brier_vs_prior=m['brier']-prior['brier'] if group else None,delta_log_loss_vs_prior=m['log_loss']-prior['log_loss'] if group else None,evaluated_ids_sha256=ids))
    return out
def run(root,out,allowed_sessions=None,software_fixture=False):
    root=Path(root).resolve();out=Path(out).resolve()
    assert not out.exists(),'Output exists; no overwrite'
    out.mkdir(parents=True)
    manifest=json.loads((root/'manifest_captura.json').read_text())
    for f in manifest['files']:assert sha(root/f['path'])==f['sha256'],f['path']
    data=root/manifest['snapshot'];art=root/'artefactos'
    assert sha(art/'frozen.json')==FROZEN and sha(art/'bundle.joblib')==MODEL
    frozen=json.loads((art/'frozen.json').read_text(encoding='utf-8-sig'))
    contract=json.loads((art/'feature_contract.json').read_text(encoding='utf-8-sig'));assert contract==frozen['feature_contract']
    import joblib
    prior=joblib.load(art/'bundle.joblib')['models']['prior']
    assert prior['family']=='prior' and all(v is None for v in prior['calibrators'].values())
    baseline=prior['prior'];assert baseline==json.loads((root/'referencia_congelada.json').read_text())['constants']
    records=read_records(data/'journal.jsonl')
    head=records[-1]['sha256'] if records else '0'*64
    assert len(records)==manifest['journal_records'] and head==manifest['journal_head']
    scope=set(allowed_sessions) if allowed_sessions is not None else None
    selected_ids={r['payload']['id'] for r in records if r['kind']=='prediction' and (scope is None or r['payload']['session'] in scope)}
    cut=instant(manifest['cut_recorded_at']);captured=instant(manifest['capture_finished_utc'])
    authenticity='software_test_fixture' if software_fixture else 'provider_market_data'
    if not manifest.get('no_observation_source'):
        marker=json.loads((data/'observer.json').read_text())
        assert marker['model_sha256']==MODEL and marker['frozen_sha256']==FROZEN and marker['data_authenticity']==authenticity
    else:
        assert not records
    problems=[];checks=collections.Counter();requests={};indices={};first={};versions=collections.Counter()
    def check(ok,code,context=''):
        checks[code]+=1
        if not ok:problems.append(dict(code=code,context=str(context)))
    prev=None;raw_total=0;raw_invalid=0;raw_open=0;raw_usable=0
    for r in records:
        at=instant(r['recorded_at']);check(prev is None or at>=prev,'record_times_nondecreasing',r['seq']);prev=at
        if r['kind']!='market_response':continue
        m=r['payload'];params=m['params'];requests[m['archive']]=dict(m,seq=r['seq'])
        check(m['method']=='GET' and m['host']=='data.alpaca.markets' and m['path']=='/v2/stocks/bars' and params['feed']=='iex' and m['authenticity']==authenticity,'authentic_market_GET',r['seq'])
        check(sha(data/m['archive'])==m['archive_sha256'],'archive_hash',m['archive'])
        with gzip.open(data/m['archive'],'rb') as f:body=json.load(f)
        index={};seen=set()
        for symbol,bars in body['bars'].items():
            for b in bars:
                raw_total+=1;ts=instant(b['t']);key=(symbol,stamp(ts))
                check(key not in seen,'no_duplicate_bar_within_response',str((r['seq'],key)));seen.add(key)
                bar=dict(symbol=symbol,timestamp=stamp(ts),open=b['o'],high=b['h'],low=b['l'],close=b['c'],volume=b['v'],trade_count=b['n'],vwap=b['vw'])
                vals=[bar[k] for k in ['open','high','low','close','volume','trade_count','vwap']]
                valid=(all(isinstance(v,(int,float)) and math.isfinite(v) for v in vals) and min(bar[k] for k in ['open','high','low','close','vwap'])>0 and bar['low']<=min(bar['open'],bar['close']) and bar['high']>=max(bar['open'],bar['close']) and bar['low']<=bar['high'] and bar['volume']>=0 and bar['trade_count']>=0)
                if not valid:raw_invalid+=1;continue
                if params['timeframe']!='1Min':continue
                closed=min(instant(m['started_at']),instant(m['provider_date'])-datetime.timedelta(seconds=1))
                if ts+datetime.timedelta(minutes=1)>closed:raw_open+=1;continue
                check(instant(params['start'])<=ts<=instant(params['end']),'raw_inside_request',key)
                if bar['volume']<=0 or bar['trade_count']<=0:continue
                raw_usable+=1;index[key]=bar;versions[(symbol,stamp(ts),digest(bar))]+=1
                first.setdefault(key,dict(bar=bar,archive=m['archive'],received_at=m['received_at'],seq=r['seq']))
        indices[m['archive']]=index
    check(raw_invalid==0,'raw_OHLCV_valid',raw_invalid)
    predictions={};pevents={};commits={};invalid={};outcomes={};oevents={};semantic=set();dupids=0;dupkeys=0;overwrites=0;missing_events=[];errors=[];revisions=[]
    for r in records:
        kind=r['kind'];p=r['payload'];key=p.get('id')
        if kind in ('prediction','prediction_committed','prediction_invalid','outcome') and key not in selected_ids:continue
        if kind=='prediction':
            dupids+=key in predictions;sk=(p['symbol'],p['signal_time'],p['model_sha256']);dupkeys+=sk in semantic;semantic.add(sk);predictions[key]=p;pevents[key]=r
        elif kind=='prediction_committed':check(key not in commits,'unique_commit',key);commits[key]=r
        elif kind=='prediction_invalid':invalid[key]=p
        elif kind=='outcome':
            if p['status']=='missing':missing_events.append(p)
            if outcomes.get(key,{}).get('status')=='evaluated':overwrites+=1
            outcomes[key]=p;oevents[key]=r
        elif kind=='error':errors.append(p)
        elif kind=='bar_revision':revisions.append(p)
    check(dupids==0,'unique_prediction_id',dupids);check(dupkeys==0,'unique_symbol_signal_model',dupkeys);check(overwrites==0,'evaluated_immutable',overwrites)
    for k in commits:check(k in predictions,'commit_has_prediction',k)
    valid={k:p for k,p in predictions.items() if k in commits and k not in invalid}
    counts=collections.Counter(outcomes.get(k,{}).get('status','pending') for k in valid)
    counts=dict(registered=len(valid),evaluated=counts['evaluated'],pending=counts['pending'],missing=counts['missing'],invalid=len(predictions)-len(valid),total_prediction_events=len(predictions))
    assessed=[];states=[];input_refs=0;future_refs=0
    def reference(ref,symbol):
        m=requests.get(ref['archive']);check(m is not None,'reference_archive_recorded',ref['archive'])
        if m is None:return None,None
        bar=indices[ref['archive']].get((symbol,stamp(instant(ref['timestamp']))))
        check(bar is not None,'referenced_bar_closed_and_positive',str((symbol,ref['timestamp'])))
        if bar:
            check(digest(bar)==ref['sha256'],'referenced_bar_hash',str((symbol,ref['timestamp'])))
            check(ref['received_at']==m['received_at'],'reference_received_at',ref['archive'])
        return bar,m
    for k,p in predictions.items():
        pe=pevents[k];ts=instant(p['timestamp']);sig=instant(p['signal_time']);issued=instant(p['issued_at']);due=instant(p['target_observed_time'])
        check(p['model_sha256']==MODEL and p['model_family']=='mlp' and p['policy']=='no_operar' and p['historical_test'] is False and p['executor_connected'] is False and p['threshold']==1.01 and p['data_authenticity']==authenticity,'frozen_prospective_contract',k)
        check(p['costs']==frozen['config']['costs'] and p['feature_names']==contract['names'] and p['feature_contract_sha256']==contract['sha256'],'costs_and_features',k)
        check(digest(p['feature_values'])==p['feature_vector_sha256'] and len(p['feature_values'])==15 and all(math.isfinite(v) for v in p['feature_values']),'feature_vector_hash',k)
        check(p['symbol'] in frozen['eligible_symbols'] and p['symbol']!='SPY','eligibility_SPY_excluded',k)
        check(sig==ts+datetime.timedelta(minutes=1) and instant(p['entry_time'])==sig+datetime.timedelta(minutes=1) and instant(p['forecast_end'])==sig+datetime.timedelta(minutes=5) and due==sig+datetime.timedelta(minutes=6),'aligned_timeline',k)
        check(p['session']==ts.astimezone(ZoneInfo('America/New_York')).date().isoformat(),'session_date',k)
        check(instant(p['input_available_at'])<=issued<=instant(pe['recorded_at']),'inputs_before_issue',k)
        check(all(math.isfinite(p[f]) and 0<=p[f]<=1 for _,f in TARGETS),'probabilities_finite',k)
        check(abs(p['clock_offset_seconds'])<=5,'accepted_clock_offset',k)
        if k in valid:
            ce=commits[k];deadline=instant(p['registration_deadline'])
            check(pe['seq']<ce['seq'] and issued<=instant(ce['payload']['committed_at'])<=instant(ce['recorded_at'])<deadline<=instant(p['entry_time']),'durable_commit_before_entry',k)
            check(instant(ce['recorded_at'])+datetime.timedelta(seconds=max(0,p['clock_offset_seconds'])+1)<instant(p['entry_time']),'provider_clock_margin',k)
        expected={(s,stamp(ts-datetime.timedelta(minutes=i))) for s in [p['symbol'],'SPY'] for i in range(21)}
        check(len(p['inputs'])==42 and {(x['symbol'],x['timestamp']) for x in p['inputs']}==expected,'42_consecutive_asset_SPY_bars',k)
        for ref in p['inputs']:
            input_refs+=1;bar,m=reference(ref,ref['symbol'])
            if m:check(m['seq']<pe['seq'] and instant(ref['received_at'])<=issued,'inputs_received_before_prediction',k)
        o=outcomes.get(k);status=o['status'] if o else 'pending'
        states.append(dict(id=k,symbol=p['symbol'],session=p['session'],status=status if k in valid else 'invalid',signal_time=p['signal_time'],issued_at=p['issued_at'],target_observed_time=p['target_observed_time'],valid_until=p['valid_until'],mature_at_cut=due<=cut,grace_exceeded_at_cut=due+datetime.timedelta(minutes=3)<=cut,expired_at_cut=instant(p['valid_until'])<=cut,expired_at_capture=instant(p['valid_until'])<=captured,p_up_5m=p['p_up_5m'],p_net=p['p_net'],outcome_observed_at=o.get('observed_at') if o else None))
        if not o:continue
        oe=oevents[k]
        check(k in valid and commits[k]['seq']<oe['seq'] and instant(o['observed_at'])>=due and instant(oe['recorded_at'])>=instant(o['observed_at']),'outcome_after_commit_and_maturity',k)
        if status=='missing':
            check(bool(o.get('missing_minutes')) and instant(o['observed_at'])>=due+datetime.timedelta(minutes=3),'missing_gap_after_grace',k);continue
        check(status=='evaluated','known_outcome_status',k)
        ev=o.get('evidence',[])
        check(len(ev)==6 and {x['timestamp'] for x in ev}=={stamp(ts+datetime.timedelta(minutes=i)) for i in range(1,7)},'six_future_bars',k)
        bars={}
        for ref in ev:
            future_refs+=1;bar,m=reference(ref,p['symbol'])
            if bar:bars[ref['timestamp']]=bar
            if m:
                check(commits[k]['seq']<m['seq']<oe['seq'] and instant(commits[k]['recorded_at'])<instant(ref['received_at'])<=instant(o['observed_at']),'future_received_after_commit',k)
                first_=first[(p['symbol'],ref['timestamp'])]
                check(first_['archive']==ref['archive'] and digest(first_['bar'])==ref['sha256'],'first_received_target_vintage',k)
        if len(bars)==6:
            entry=bars[stamp(ts+datetime.timedelta(minutes=2))]['open'];exit_=bars[stamp(ts+datetime.timedelta(minutes=6))]['open'];close=bars[stamp(ts+datetime.timedelta(minutes=5))]['close']
            c=p['costs'];impact=(c['spread_bps']/2+c['slippage_bps_per_side'])/10000;fee=c['fee_bps_per_side']/10000
            net=exit_*(1-impact)*(1-fee)/(entry*(1+impact)*(1+fee))-1;move=close/p['observed_close']-1
            check(o['entry_price_proxy']==entry and o['exit_price_proxy']==exit_ and o['future_close']==close and math.isclose(o['net_return'],net,abs_tol=1e-12) and math.isclose(o['future_return_5m'],move,abs_tol=1e-12) and o['up_5m']==int(move>0) and o['net_positive']==int(net>0),'stored_labels_match_archived_future',k)
        if k in valid and status=='evaluated':
            assessed.append(dict(id=k,symbol=p['symbol'],session=p['session'],signal_time=p['signal_time'],issued_at=p['issued_at'],committed_at=commits[k]['recorded_at'],outcome_observed_at=o['observed_at'],target_observed_time=p['target_observed_time'],p_up_5m=p['p_up_5m'],p_net=p['p_net'],prior_up_5m=baseline['up_5m'],prior_net_positive=baseline['net_positive'],up_5m=o['up_5m'],net_positive=o['net_positive'],observation_delay_ms=o['observation_delay_ms'],late_resolution=o['late']))
    audit=dict(software_fixture=software_fixture,allowed_sessions=sorted(scope) if scope is not None else None,integrity_passed=not problems,problems=problems,checks=dict(checks),journal_sha256=sha(data/'journal.jsonl'),journal_head=head,cut=stamp(cut),counts=counts,duplicate_prediction_ids=dupids,duplicate_symbol_signal_model_keys=dupkeys,evaluated_overwrites=overwrites,input_bar_references=input_refs,future_bar_references=future_refs,raw_archives=len(requests),raw_rows=raw_total,raw_usable_closed_minute_rows=raw_usable,raw_open_minute_rows_excluded=raw_open,raw_invalid_rows=raw_invalid,no_new_outcomes=True,no_network=True,no_training=True)
    dump(out/'integridad.json',audit)
    if problems:
        (out/'PROBLEMAS.md').write_text('# Problemas de integridad\n\nNo se modifico la fuente.\n\n'+json.dumps(problems,ensure_ascii=False,indent=2),encoding='utf-8')
        raise SystemExit('Integrity findings; inspect PROBLEMAS.md. No repairs attempted.')
    aggregate=paired(assessed,baseline,'aggregate');universe=frozen['config']['universe'];eligible=frozen['eligible_symbols'];sessions=sorted(scope if scope is not None else {p['session'] for p in valid.values()})
    by_asset=[];by_session=[];by_both=[]
    for s in eligible:by_asset+=paired([r for r in assessed if r['symbol']==s],baseline,'asset',s)
    for day in sessions:
        by_session+=paired([r for r in assessed if r['session']==day],baseline,'session','',day)
        for s in eligible:by_both+=paired([r for r in assessed if r['symbol']==s and r['session']==day],baseline,'asset_session',s,day)
    for name,rows in [('metricas_globales',aggregate),('metricas_por_activo',by_asset),('metricas_por_sesion',by_session),('metricas_por_activo_sesion',by_both),('observaciones_evaluadas',assessed),('estado_predicciones',states)]:csvout(out/(name+'.csv'),rows)
    missing_rows=[]
    for k,p in valid.items():
        o=outcomes.get(k,{})
        if o.get('status')=='missing':missing_rows.append(dict(id=k,symbol=p['symbol'],session=p['session'],signal_time=p['signal_time'],observed_at=o['observed_at'],reason=o['reason'],missing_count=len(o['missing_minutes']),missing_minutes=';'.join(o['missing_minutes']),p_up_5m=p['p_up_5m'],p_net=p['p_net']))
    csvout(out/'ausentes.csv',missing_rows,['id','symbol','session','signal_time','observed_at','reason','missing_count','missing_minutes','p_up_5m','p_net'])
    csvout(out/'errores.csv',errors,['at','phase','code'])
    cycles={}
    for r in records:
        if r['kind'] not in ('market_response','market_failure'):continue
        m=r['payload'];pa=m['params']
        if pa['timeframe']!='1Min' or abs((instant(pa['end'])-instant(pa['start'])).total_seconds()-5400)>1:continue
        anchor=(instant(pa['end'])+datetime.timedelta(microseconds=1)).replace(second=0,microsecond=0)
        if scope is not None and anchor.astimezone(ZoneInfo('America/New_York')).date().isoformat() not in scope:continue
        c=cycles.setdefault(stamp(anchor),dict(requests=0,successful=0,failed=0,received=set(),fresh=set(),consecutive=set(),spy21=False))
        c['requests']+=1
        if r['kind']=='market_failure':c['failed']+=1;continue
        c['successful']+=1;index=indices[m['archive']];latest=anchor-datetime.timedelta(minutes=1)
        c['received'].update(s for s,t in index);c['fresh'].update(s for s in universe if (s,stamp(latest)) in index)
        spy=all(('SPY',stamp(latest-datetime.timedelta(minutes=i))) in index for i in range(21));c['spy21']|=spy
        if spy:c['consecutive'].update(s for s in eligible if all((s,stamp(latest-datetime.timedelta(minutes=i))) in index for i in range(21)))
    cycle_rows=[]
    for anchor,c in sorted(cycles.items()):
        g=[x for x in states if x['signal_time']==anchor]
        cycle_rows.append(dict(signal_anchor=anchor,requests=c['requests'],successful_requests=c['successful'],failed_requests=c['failed'],symbols_received=len(c['received']),symbols_with_latest_bar=len(c['fresh']),spy_21_consecutive=c['spy21'],eligible_with_21_and_spy=len(c['consecutive']),eligible_asset_slots=len(eligible),registered=len(g),evaluated=sum(x['status']=='evaluated' for x in g),missing=sum(x['status']=='missing' for x in g),pending=sum(x['status']=='pending' for x in g)))
    csvout(out/'cobertura_por_ciclo.csv',cycle_rows)
    unique_bars={(s,t) for s,t,h in versions if scope is None or instant(t).astimezone(ZoneInfo('America/New_York')).date().isoformat() in scope};coverage=[]
    for s in universe:
        g=[r for r in states if r['symbol']==s];co=collections.Counter(x['status'] for x in g)
        coverage.append(dict(symbol=s,eligibility='reference_only' if s=='SPY' else 'eligible' if s in eligible else 'excluded_training_only',registered=len(g),evaluated=co['evaluated'],missing=co['missing'],pending=co['pending'],invalid=co['invalid'],evaluation_fraction=co['evaluated']/len(g) if g else None,observed_cycle_slots=len(cycles) if s in eligible else None,registration_fraction=len(g)/len(cycles) if s in eligible and cycles else None,unique_closed_positive_minute_bars=len({t for sym,t in unique_bars if sym==s}),first_signal=min((x['signal_time'] for x in g),default=None),last_signal=max((x['signal_time'] for x in g),default=None)))
    csvout(out/'cobertura_por_activo.csv',coverage)
    bias=[]
    for status in ['evaluated','missing','pending','invalid']:
        g=[x for x in states if x['status']==status]
        bias.append(dict(status=status,n=len(g),mean_p_up_5m=sum(x['p_up_5m'] for x in g)/len(g) if g else None,mean_p_net=sum(x['p_net'] for x in g)/len(g) if g else None,mature_at_cut=sum(x['mature_at_cut'] for x in g),past_grace_at_cut=sum(x['grace_exceeded_at_cut'] for x in g)))
    csvout(out/'probabilidades_por_estado.csv',bias)
    latency=[]
    for name,values,unit in [
        ('prediction_network_latency',[p['network_latency_ms'] for p in valid.values()],'ms'),
        ('signal_to_issue',[p['latency_since_signal_ms'] for p in valid.values()],'ms'),
        ('input_received_to_issue',[(instant(p['issued_at'])-instant(p['input_available_at'])).total_seconds()*1000 for p in valid.values()],'ms'),
        ('issue_to_durable_commit',[(instant(commits[k]['recorded_at'])-instant(p['issued_at'])).total_seconds()*1000 for k,p in valid.items()],'ms'),
        ('commit_deadline_margin',[(instant(p['registration_deadline'])-instant(commits[k]['recorded_at'])).total_seconds()*1000 for k,p in valid.items()],'ms'),
        ('validity_remaining_at_issue',[(instant(p['valid_until'])-instant(p['issued_at'])).total_seconds()*1000 for p in valid.values()],'ms'),
        ('outcome_after_target_maturity',[x['observation_delay_ms'] for x in assessed],'ms'),
        ('successful_GET_latency',[m['latency_ms'] for m in requests.values()],'ms'),
        ('successful_GET_clock_offset',[m['clock_offset_seconds'] for m in requests.values() if m.get('clock_offset_seconds') is not None],'seconds')]:
        latency.append(dict(measure=name,unit=unit,**describe(values)))
    csvout(out/'latencia_y_caducidad.csv',latency)
    gaps=collections.Counter((r['symbol'],t) for r in missing_rows for t in r['missing_minutes'].split(';'))
    csvout(out/'minutos_ausentes.csv',[dict(symbol=s,timestamp=t,affected_forecasts=n) for (s,t),n in sorted(gaps.items())],['symbol','timestamp','affected_forecasts'])
    sensitivity=[]
    for target,field in TARGETS:
        n=counts['evaluated']+counts['missing'];events=sum(x[target] for x in assessed)
        sensitivity.append(dict(target=target,evaluated=counts['evaluated'],missing=counts['missing'],events_evaluated=events,denominator=n,frequency_all_missing_zero=events/n if n else None,frequency_all_missing_one=(events+counts['missing'])/n if n else None,pending_excluded=True,not_imputed=True))
    csvout(out/'sensibilidad_ausencia.csv',sensitivity)
    ids=digest(sorted(x['id'] for x in assessed));assert all(x['evaluated_ids_sha256']==ids for x in aggregate)
    summary=dict(cut_utc=stamp(cut),cut_mexico=cut.astimezone(ZoneInfo('America/Mexico_City')).isoformat(),capture_finished_utc=manifest['capture_finished_utc'],first_signal=min((p['signal_time'] for p in valid.values()),default=None),last_signal=max((p['signal_time'] for p in valid.values()),default=None),last_target_due=max((p['target_observed_time'] for p in valid.values()),default=None),counts=counts,sessions=sessions,baseline=baseline,baseline_fit_rows=prior['fit_rows'],baseline_fit_first_signal=prior['fit_first_signal'],baseline_fit_last_target=prior['fit_last_target'],metrics=aggregate,evaluated_ids_sha256=ids,eligible_symbols=len(eligible),universe=len(universe),symbols_with_forecasts=len({p['symbol'] for p in valid.values()}),symbols_evaluated=len({x['symbol'] for x in assessed}),observed_minute_cycles=len(cycles),successful_cycle_windows=sum(c['successful']>0 for c in cycles.values()),failed_cycle_windows=sum(c['failed']>0 for c in cycles.values()),opportunities_denominator=len(cycles)*len(eligible),registration_fraction=len(valid)/(len(cycles)*len(eligible)) if cycles else None,expired_at_journal_cut=sum(x['expired_at_cut'] for x in states if x['status']!='invalid'),expired_at_capture_finish=sum(x['expired_at_capture'] for x in states if x['status']!='invalid'),unique_missing_asset_minutes=len(gaps),missing_minute_references=sum(gaps.values()),late_evaluated=sum(x['late_resolution'] for x in assessed),missing_events=len(missing_events),bar_revision_events=len(revisions),error_counts=dict(collections.Counter(x['code'] for x in errors)),pending_mature_at_cut=sum(x['mature_at_cut'] for x in states if x['status']=='pending'),pending_past_grace_at_cut=sum(x['grace_exceeded_at_cut'] for x in states if x['status']=='pending'),latency=latency,policy='NO OPERAR',realized_trading_profit=None,profitability_demonstrated=False,significance_claimed=False,no_historical_test_read=True,no_new_market_download=True)
    dump(out/'resumen.json',summary)
    print(json.dumps(dict(counts=counts,cut=stamp(cut),metrics=aggregate,output=str(out)),ensure_ascii=True))
    return summary
def main():
    p=argparse.ArgumentParser();p.add_argument('--captura',required=True);p.add_argument('--salida',required=True);a=p.parse_args();run(a.captura,a.salida)
if __name__=='__main__':main()
