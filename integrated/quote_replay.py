"""Replay the production rank for every diagnostic signal against historical IEX quotes."""
import argparse
import gzip
import hashlib
import http.client
import json
from pathlib import Path
from urllib.parse import urlencode

import numpy as np
import pandas as pd
import exchange_calendars as xcals

from multiasset.strategy import rank
from .evaluate import DATA, PLAN, RUN, ROOT, load_dataset, audit_frame, variables, FEATURES, load_run, calibrated_probabilities
from .profile import settings


def replay(cache, output, acquire=False):
    plan=json.loads(PLAN.read_bytes())
    manifest=json.loads((DATA/'manifest.json').read_bytes())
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
    bars,manifest=load_dataset(DATA);regular,*_=audit_frame(bars,manifest)
    frozen,models=load_run(RUN);frame=variables(regular)
    valid=frame.symbol.isin(frozen['eligible_symbols']) & np.isfinite(frame[FEATURES]).all(axis=1)
    frame=frame.loc[valid].copy();frame['prob']=calibrated_probabilities(models[frozen['champion']],frame)['net_positive']
    config=settings();signals=frame[frame.prob>=.8];results=[]
    calendar=xcals.get_calendar('XNYS',start='2024-07-01',end='2026-02-28')
    for (symbol,session),group in signals.groupby(['symbol','session']):
        at=pd.Timestamp(session,tz='America/New_York')+pd.Timedelta(hours=9,minutes=30)
        daily=fetch(symbol+'-daily','bars',dict(symbols=symbol,timeframe='1Day',start='2024-08-01',end='2026-02-27',adjustment='all'))
        history=[row for row in daily if row['t'][:10]<session];days=[str(day.date()) for day in calendar.sessions if str(day.date())<session]
        first=group.available_time.min()-pd.Timedelta(seconds=30);last=min(at+pd.Timedelta(hours=6,minutes=30),group.available_time.max()+pd.Timedelta(minutes=62))
        quotes=fetch(symbol+'-'+session,'quotes',dict(symbols=symbol,start=first.isoformat(),end=last.isoformat()))
        ticks=pd.DataFrame(quotes);timestamps=pd.to_datetime(ticks.t,format='mixed',utc=True) if len(ticks) else pd.DatetimeIndex([])
        if not timestamps.is_monotonic_increasing:raise ValueError('Unsorted quotes')
        for signal in group.itertuples():
            index=timestamps.searchsorted(signal.available_time,side='right')-1
            quote=quotes[index] if index>=0 else None
            ranked=next(row for row in rank(config,{symbol:True},{symbol:history},{symbol:quote},dict(session=session,last_complete=days[-1],sessions=days),at=signal.available_time.to_pydatetime()) if row['symbol']==symbol)
            results.append(dict(session=session,symbol=symbol,at=signal.available_time.isoformat(),prob=signal.prob,decision=ranked['decision'],spread_bps=ranked['metrics'].get('spread_bps'),reasons='; '.join(ranked['reasons'])))
    output.mkdir(parents=True,exist_ok=False)
    pd.DataFrame(results).to_csv(output/'ranking.csv',index=False)
    summary=dict(signals=len(results),ranked_candidates=sum(row['decision']=='candidato' for row in results),decisions=dict(pd.Series([row['decision'] for row in results]).value_counts().items()),quote_and_daily_hashes=hashes,rank_hash=hashlib.sha256((output/'ranking.csv').read_bytes()).hexdigest(),limitations='IEX venue; adjusted historical daily series retrieved retrospectively; no proof of queue priority or fill.')
    (output/'summary.json').write_text(json.dumps(summary,indent=2,default=int)+'\n',encoding='utf-8')
    print('Signals:',len(results),'rank candidates:',summary['ranked_candidates'])


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--acquire',action='store_true');parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();replay(ROOT/'runtime/eval-v3-quotes',args.output,args.acquire)
