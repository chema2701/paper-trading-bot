"""Replay the production rank for every diagnostic signal against historical IEX quotes."""
import argparse
import gzip
import hashlib
import http.client
import json
import math
from pathlib import Path
from urllib.parse import urlencode

import numpy as np
import pandas as pd
import exchange_calendars as xcals

from multiasset.strategy import rank
from .evaluate import DATA, PLAN, RUN, ROOT, load_dataset, audit_frame, variables, FEATURES, load_run, calibrated_probabilities
from .profile import settings


def executable_scenario(ticks,stamps,at,probabilities):
    timestamp=pd.Timestamp(at);minute=pd.Timedelta(minutes=1);second=pd.Timedelta(seconds=1)
    def index(moment):return int(stamps.searchsorted(moment,side='right'))-1
    quote=index(timestamp)
    if quote<0 or timestamp-stamps.iloc[quote]>30*second:return dict(outcome='stale_entry_quote')
    limit=math.ceil(float(ticks.ap.iloc[quote])*1.001*100)/100
    first=int(stamps.searchsorted(timestamp+second));last=index(timestamp+minute)
    if first>last:return dict(outcome='no_strict_penetration')
    crossings=np.flatnonzero(ticks.ap.iloc[first:last+1].to_numpy() < limit)
    if not len(crossings):return dict(outcome='no_strict_penetration')
    entered=first+int(crossings[0]);fill_time=stamps.iloc[entered];stop=math.ceil(limit*.98*100)/100
    begin=entered;low_count=0;prev_signal=None
    for elapsed in range(1,62):
        decision=fill_time+elapsed*minute;end=index(decision)
        if end<begin or decision-stamps.iloc[end]>30*second:return dict(outcome='unknown_path_gap')
        path=ticks.bp.iloc[begin:end+1].to_numpy();cross=np.flatnonzero(path<=stop)
        if len(cross):
            if elapsed==1:return dict(outcome='cross_before_confirmed_protection')
            reason='stop_proxy';exit_bid=float(path[cross[0]]);break
        issued=decision.floor('min')+second
        if issued>decision:issued-=minute
        probability=probabilities.get(issued)
        if probability is None:low_count=0
        elif issued!=prev_signal:low_count=low_count+1 if probability<.5 else 0
        prev_signal=issued
        bid=float(ticks.bp.iloc[end]);reason='local_take' if bid>=limit*1.04 else 'time_60' if elapsed>=60 else 'deterioration' if low_count>=2 else None
        if reason:
            exit_index=int(stamps.searchsorted(decision+second))
            if exit_index>=len(stamps) or stamps.iloc[exit_index]-decision>30*second:return dict(outcome='no_fresh_exit')
            exit_bid=float(ticks.bp.iloc[exit_index]);break
        begin=end+1
    return dict(outcome=reason,entry_limit=limit,entry_at=fill_time.isoformat(),exit_bid_proxy=exit_bid,net_bps=10000*(exit_bid*(1-.0005)*(1-.0001)/(limit*(1+.0001))-1))


def replay(cache, output, acquire=False, data=DATA):
    plan=json.loads(PLAN.read_bytes())
    manifest=json.loads((data/'manifest.json').read_bytes())
    if pd.Timestamp(manifest['start'])!=pd.Timestamp(plan['start']) or pd.Timestamp(manifest['end_exclusive'])!=pd.Timestamp(plan['end']):raise ValueError('Wrong interval')
    provider=None
    if acquire:
        from .__main__ import EXISTING_PAPER,read_config
        from .broker import ManagedProvider
        provider=ManagedProvider(read_config(EXISTING_PAPER),settings())
        cache.mkdir(parents=True,exist_ok=True)
    hashes={}
    def fetch(name,kind,params):
        path=cache/(name+'.json.gz')
        if not path.exists():
            if not provider:raise ValueError('Missing cache: '+name)
            rows=[];seen=set();base=dict(params,feed='iex',limit=10000,sort='asc',asof='-')
            while True:
                if kind=='bars':page=provider.get('/v2/stocks/bars',service='data',**base)
                else:
                    provider.transport.gate.acquire()
                    conn=http.client.HTTPSConnection('data.alpaca.markets',timeout=30)
                    try:
                        conn.request('GET','/v2/stocks/quotes?'+urlencode(base),headers={'APCA-API-KEY-ID':provider.config.key_id,'APCA-API-SECRET-KEY':provider.config.secret})
                        response=conn.getresponse()
                        if response.status!=200:raise ValueError('Historical quotes: HTTP '+str(response.status))
                        raw=response.read(16*1024*1024+1)
                        if len(raw)>16*1024*1024:raise ValueError('Oversize quote page')
                        page=json.loads(raw)
                    finally:conn.close()
                rows.extend(page[kind].get(params['symbols'],[]));token=page.get('next_page_token')
                if not token:break
                if token in seen:raise ValueError('Repeated page')
                seen.add(token);base['page_token']=token
            with path.open('xb') as stream:stream.write(gzip.compress(json.dumps(dict(params=params,rows=rows)).encode(),mtime=0))
        raw=path.read_bytes();hashes[name]=hashlib.sha256(raw).hexdigest();record=json.loads(gzip.decompress(raw))
        if record['params']!=params:raise ValueError('Unexpected cached request')
        return record['rows']
    bars,manifest=load_dataset(data);regular,*_=audit_frame(bars,manifest)
    frozen,models=load_run(RUN);frame=variables(regular)
    valid=frame.symbol.isin(frozen['eligible_symbols']) & np.isfinite(frame[FEATURES]).all(axis=1)
    frame=frame.loc[valid].copy();frame['prob']=calibrated_probabilities(models[frozen['champion']],frame)['net_positive']
    config=settings();signals=frame[frame.prob>=.8];results=[];paths=[]
    calendar=xcals.get_calendar('XNYS',start='2024-07-01',end='2026-02-28')
    for (symbol,session),group in signals.groupby(['symbol','session']):
        at=pd.Timestamp(session,tz='America/New_York')+pd.Timedelta(hours=9,minutes=30)
        daily=fetch(symbol+'-daily','bars',dict(symbols=symbol,timeframe='1Day',start='2024-08-01',end='2026-02-27',adjustment='all'))
        history=[row for row in daily if row['t'][:10]<session];days=[str(day.date()) for day in calendar.sessions if str(day.date())<session]
        first=group.available_time.min()-pd.Timedelta(seconds=30);last=min(at+pd.Timedelta(hours=6,minutes=30),group.available_time.max()+pd.Timedelta(minutes=62))
        quotes=fetch(symbol+'-'+session,'quotes',dict(symbols=symbol,start=first.isoformat(),end=last.isoformat()))
        ticks=pd.DataFrame(quotes);timestamps=pd.to_datetime(ticks.t,format='mixed',utc=True) if len(ticks) else pd.DatetimeIndex([])
        if not timestamps.is_monotonic_increasing:raise ValueError('Unsorted quotes')
        forecast=frame[(frame.symbol==symbol)&(frame.session==session)].set_index('available_time').prob.to_dict()
        if not ticks.empty:
            good=(ticks.bp>0)&(ticks.ap>=ticks.bp)&(ticks.bs>0)&(ticks['as']>0)
            valid_ticks=ticks.loc[good].reset_index(drop=True);valid_times=timestamps[good].reset_index(drop=True)
        used=set()
        for signal in group.itertuples():
            index=timestamps.searchsorted(signal.available_time,side='right')-1
            quote=quotes[index] if index>=0 else None
            ranked=next(row for row in rank(config,{symbol:True},{symbol:history},{symbol:quote},dict(session=session,last_complete=days[-1],sessions=days),at=signal.available_time.to_pydatetime()) if row['symbol']==symbol)
            results.append(dict(session=session,symbol=symbol,at=signal.available_time.isoformat(),prob=signal.prob,decision=ranked['decision'],spread_bps=ranked['metrics'].get('spread_bps'),reasons='; '.join(ranked['reasons'])))
            for rule in (['threshold','threshold_and_rank'] if ranked['decision']=='candidato' else ['threshold']):
                if rule in used:continue
                used.add(rule)
                path=executable_scenario(valid_ticks,valid_times,signal.available_time,forecast) if len(ticks) and good.iloc[index] and index>=0 else dict(outcome='invalid_quote')
                paths.append(dict(session=session,symbol=symbol,rule=rule,signal_at=signal.available_time.isoformat(),**path))
    output.mkdir(parents=True,exist_ok=False)
    pd.DataFrame(results).to_csv(output/'ranking.csv',index=False)
    pd.DataFrame(paths).to_csv(output/'quoted-scenarios.csv',index=False)
    summary=dict(signals=len(results),ranked_candidates=sum(row['decision']=='candidato' for row in results),decisions=dict(pd.Series([row['decision'] for row in results]).value_counts().items()),quote_and_daily_hashes=hashes,rank_hash=hashlib.sha256((output/'ranking.csv').read_bytes()).hexdigest(),limitations='IEX venue; adjusted historical daily series retrieved retrospectively; no proof of queue priority or fill.')
    summary.update(quoted_scenarios=paths,proxy_method='Limit penetration only after 1 second, no assumed fills from touches; 60s entry window; adverse limit fill, delay protection by one minute; native stop modeled on bid (not sale-trigger evidence), local polling each minute, 1s cancel+sell proxy, 5bp exit slippage + 1bp fee each side. No simulated payoff qualifies as independent execution evidence.')
    (output/'summary.json').write_text(json.dumps(summary,indent=2,default=int)+'\n',encoding='utf-8')
    print('Signals:',len(results),'rank candidates:',summary['ranked_candidates'])


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--acquire',action='store_true');parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--data',type=Path,default=DATA);parser.add_argument('--cache',type=Path,default=ROOT/'runtime/eval-v3-quotes')
    args=parser.parse_args();replay(args.cache,args.output,args.acquire,args.data)
