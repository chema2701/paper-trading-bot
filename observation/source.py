"""Connected prospective source; no account reads, ledger or order adapter."""
import copy
import gzip
import json
import math
import os
import threading
import uuid
from datetime import timedelta
from zoneinfo import ZoneInfo
from pathlib import Path

import pandas as pd

from research.predictive.common import cost_rates

from .common import EXPECTED_FROZEN_SHA, ObservationError, digest, finite, instant, now, sha, stamp
from .journal import Journal
from .market import MarketDataGET
from .model import FrozenPredictor, inspect_model
from .rules import Calendar,daily_score


class ObservationSource:
    origin='live'

    def __init__(self, credential_file, settings, model_run, directory, clock=now, client_factory=MarketDataGET,
                 predictor_factory=FrozenPredictor):
        self.settings,self.model_run,self.directory=settings,Path(model_run),Path(directory)
        self.clock,self.credential_file,self.client_factory,self.predictor_factory=clock,credential_file,client_factory,predictor_factory
        self.authenticity=getattr(client_factory,'authenticity','provider_market_data')
        self.frozen=inspect_model(self.model_run)
        if list(settings.universe)!=self.frozen['config']['universe'] or settings.feed!='iex':
            raise ObservationError('observation_universe_or_feed_mismatch')
        self.calendar=Calendar(clock())
        self.calendar_day=instant(clock()).date()
        self.client=self.predictor=self.journal=None
        self.cache={};self.daily={};self.daily_last_complete=None
        self.meta_lock=threading.RLock(); self.fetch_lock=threading.Lock(); self.closing=threading.Event()
        self.meta=dict(last_received_at=None,last_latency_ms=None,clock_offset_seconds=None,last_error=None,
                       last_request_status=None,last_cycle_at=None,last_cycle_ms=None,open_bars_excluded=0,revisions=0,
                       requests_this_cycle=0,market=self.calendar.market(clock()),coverage={},last_registered=0)
        self.covered=[]

    def _initialize(self):
        if self.journal is not None:
            return
        self.predictor=self.predictor_factory(self.model_run)
        self.client=self.client_factory(self.credential_file,self.settings.universe,clock=self.clock)
        self.journal=Journal(self.directory,self.frozen['bundle_sha256'],EXPECTED_FROZEN_SHA,clock=self.clock,authenticity=self.authenticity)
        self.journal.append('control',dict(action='manual_activation',at=stamp(self.clock()),policy='no_operar'))
        recent=instant(self.clock())-timedelta(minutes=100)
        pending=self.journal.pending()
        for request in self.journal.requests:
            if request['params']['timeframe']!='1Min':
                continue
            start,end=instant(request['params']['start']),instant(request['params']['end'])
            relevant=instant(request['received_at'])>=recent or any(start<=instant(p['timestamp']) and end>=instant(p['forecast_end']) for p in pending)
            if relevant:
                path=self.journal.root/request['archive']
                if sha(path)!=request['archive_sha256']:
                    raise ObservationError('raw_archive_changed')
                with gzip.open(path,'rb') as f:
                    obj=json.loads(f.read())
                parsed=self._parse(obj,request)
                self._ingest(parsed,request,record_revisions=False)
        self.journal.append('control',dict(action='resumed_pending_outcomes',at=stamp(self.clock()),pending=len(pending)))

    def _parse(self, obj, meta):
        result=[];seen=set()
        for symbol,rows in obj['bars'].items():
            if symbol not in self.settings.universe or not isinstance(rows,list):
                raise ObservationError('market_symbol_schema')
            for b in rows:
                try:
                    ts=instant(b['t'])
                    row=dict(symbol=symbol,timestamp=stamp(ts),open=b['o'],high=b['h'],low=b['l'],close=b['c'],volume=b['v'],trade_count=b['n'],vwap=b['vw'])
                except (KeyError,TypeError):
                    raise ObservationError('market_bar_schema') from None
                values=[row[k] for k in ['open','high','low','close','volume','trade_count','vwap']]
                if (not all(finite(v) for v in values) or min(row[k] for k in ['open','high','low','close','vwap'])<=0
                    or row['low']>min(row['open'],row['close']) or row['high']<max(row['open'],row['close'])
                    or row['low']>row['high'] or row['volume']<0 or row['trade_count']<0):
                    raise ObservationError('market_invalid_ohlcv')
                if meta['params']['timeframe']=='1Min':
                    if ts.second or ts.microsecond:
                        raise ObservationError('market_nonminute_timestamp')
                    if not meta.get('provider_date'):
                        raise ObservationError('clock_not_verified')
                    closed_asof=min(instant(meta['started_at']),instant(meta['provider_date'])-timedelta(seconds=1))
                    if ts+timedelta(minutes=1)>closed_asof:
                        self.meta['open_bars_excluded']+=1
                        continue
                if ts<instant(meta['params']['start']) or ts>instant(meta['params']['end']):
                    raise ObservationError('market_bar_outside_request')
                key=(symbol,ts)
                if key in seen:
                    raise ObservationError('market_duplicate_timestamp')
                seen.add(key)
                if row['volume']<=0 or row['trade_count']<=0:
                    continue
                row.update(received_at=meta['received_at'],archive=meta['archive'])
                result.append(row)
        return result

    def _get_pages(self, symbols, start, end, timeframe, phase, cancelled):
        all_rows=[]; seen_tokens=set(); token=None; seen_rows=set(); last_meta=None
        for _ in range(8):
            if cancelled():
                raise ObservationError('paused')
            params=dict(symbols=','.join(symbols),start=stamp(start),end=stamp(end),timeframe=timeframe,
                        adjustment='raw' if timeframe=='1Min' else 'all',feed='iex',asof='-',currency='USD',sort='asc',limit=10000)
            if token:
                params['page_token']=token
            obj,raw,meta=self.client.bars_page(params,cancelled)
            request_id=uuid.uuid4().hex
            archive=self.journal.root/'raw'/(request_id+'.json.gz')
            with archive.open('xb') as file:
                with gzip.GzipFile(fileobj=file,mode='wb',mtime=0) as compressed:
                    compressed.write(raw)
                file.flush();os.fsync(file.fileno())
            meta.update(phase=phase,request_id=request_id,archive=archive.relative_to(self.journal.root).as_posix(),archive_sha256=sha(archive))
            self.journal.append('market_response',meta)
            with self.meta_lock:
                self.meta.update(last_received_at=meta['received_at'],last_latency_ms=meta['latency_ms'],
                    clock_offset_seconds=meta.get('clock_offset_seconds'),last_request_status=meta['http_status'])
                self.meta['requests_this_cycle']+=1
            parsed=self._parse(obj,meta)
            for row in parsed:
                key=(row['symbol'],row['timestamp'])
                if key in seen_rows:
                    raise ObservationError('market_duplicate_across_pages')
                seen_rows.add(key)
            all_rows.extend(parsed);last_meta=meta
            token=obj.get('next_page_token')
            if not token:
                if timeframe=='1Min':
                    self.covered.append((instant(start),instant(end),meta['received_at']))
                    self.covered=self.covered[-200:]
                return all_rows,last_meta
            if not isinstance(token,str) or token in seen_tokens:
                raise ObservationError('market_pagination_incomplete')
            seen_tokens.add(token)
        raise ObservationError('market_page_budget')

    def _ingest(self, rows, meta, record_revisions=True):
        for row in rows:
            ts=instant(row['timestamp']); symbol=row['symbol']
            day=ts.astimezone(ZoneInfo('America/New_York')).date().isoformat()
            try:
                schedule=self.calendar.schedule.loc[day]
            except KeyError:
                continue
            if not (schedule['open']<=pd.Timestamp(ts)<schedule['close']):
                continue
            key=(symbol,stamp(ts)); values={k:row[k] for k in ['symbol','timestamp','open','high','low','close','volume','trade_count','vwap']}
            fingerprint=digest(values);existing=self.cache.get(key)
            if existing is None:
                self.cache[key]=dict(bar=values,first=dict(values),sha256=fingerprint,first_sha256=fingerprint,
                    received_at=row['received_at'],first_received_at=row['received_at'],archive=row['archive'],first_archive=row['archive'])
            elif fingerprint!=existing['sha256']:
                if record_revisions:
                    self.journal.append('bar_revision',dict(symbol=symbol,timestamp=stamp(ts),received_at=row['received_at'],
                        previous_sha256=existing['sha256'],new_sha256=fingerprint,archive=row['archive'],forecasts_rewritten=False))
                    self.meta['revisions']+=1
                existing.update(bar=values,sha256=fingerprint,received_at=row['received_at'],archive=row['archive'])

    def _features(self):
        cutoff=instant(self.clock())-timedelta(minutes=90)
        bars=[v['bar'] for (_,ts),v in self.cache.items() if instant(ts)>=cutoff]
        return self.calendar.regular(bars)

    def _register(self, rows, cancelled):
        registered=0
        for row in rows:
            if cancelled():
                break
            row=copy.deepcopy(row)
            if row['symbol'] not in self.frozen['eligible_symbols'] or row['policy']!='no_operar' or row['model_sha256']!=self.frozen['bundle_sha256']:
                raise ObservationError('inference_contract_mismatch')
            row['network_latency_ms']=self.meta['last_latency_ms']
            row['clock_offset_seconds']=self.meta['clock_offset_seconds']
            row['registration_deadline']=stamp(instant(row['entry_time'])-timedelta(seconds=max(0,self.meta['clock_offset_seconds'] or 0)+1))
            row['valid_until']=row['registration_deadline']
            ts=instant(row['timestamp'])
            inputs=[]
            for symbol in [row['symbol'],'SPY']:
                for lag in range(20,-1,-1):
                    key=(symbol,stamp(ts-timedelta(minutes=lag)))
                    bar=self.cache.get(key)
                    if bar is None:
                        raise ObservationError('feature_evidence_missing')
                    inputs.append(dict(symbol=symbol,timestamp=key[1],sha256=bar['sha256'],archive=bar['archive'],received_at=bar['received_at']))
            row.update(id=digest([row['model_sha256'],row['symbol'],row['signal_time']]),
                issued_at=stamp(self.clock()),input_available_at=max(x['received_at'] for x in inputs),
                latency_since_signal_ms=round((instant(self.clock())-instant(row['signal_time'])).total_seconds()*1000,3),
                source='Alpaca/iex',data_authenticity=getattr(self.client,'authenticity','software_test_fixture'),
                inputs=inputs,feature_vector_sha256=digest(row['feature_values']))
            if self.journal.register(row,cancelled):
                registered+=1
        return registered

    def _evaluate(self, cancelled):
        at=instant(self.clock())
        for p in self.journal.pending():
            if cancelled():
                return
            due=instant(p['target_observed_time'])
            if at<due:
                continue
            ts=instant(p['timestamp']); future=[]
            for step in range(1,7):
                future.append(self.cache.get((p['symbol'],stamp(ts+timedelta(minutes=step)))))
            if all(future):
                entry=future[1];end=future[5];close=future[4]
                impact,fee=cost_rates(self.frozen['config'])
                net=end['first']['open']*(1-impact)*(1-fee)/(entry['first']['open']*(1+impact)*(1+fee))-1
                move=close['first']['close']/p['observed_close']-1
                evidence=[dict(timestamp=x['first']['timestamp'],sha256=x['first_sha256'],archive=x['first_archive'],received_at=x['first_received_at']) for x in future]
                self.journal.append('outcome',dict(id=p['id'],symbol=p['symbol'],status='evaluated',observed_at=stamp(at),
                    up_5m=int(move>0),net_positive=int(net>0),future_return_5m=move,net_return=net,
                    entry_price_proxy=entry['first']['open'],exit_price_proxy=end['first']['open'],
                    future_close=close['first']['close'],evidence=evidence,
                    outcome_data_policy='first_received_valid_closed_bars; immutable after evaluation',
                    observation_delay_ms=round((at-due).total_seconds()*1000,3),
                    late=bool(self.journal.outcomes.get(p['id'],{}).get('status')=='missing'),
                    realized_trading_profit=None))
            elif at>=due+timedelta(minutes=3):
                old=self.journal.outcomes.get(p['id'])
                if old is None:
                    missing=[stamp(ts+timedelta(minutes=i)) for i,b in enumerate(future,start=1) if b is None]
                    self.journal.append('outcome',dict(id=p['id'],symbol=p['symbol'],status='missing',observed_at=stamp(at),
                        reason='closed_target_bars_not_observed',missing_minutes=missing,realized_trading_profit=None))

    def _backfill_pending(self, recent_start, cancelled):
        at=instant(self.clock());windows={}
        for p in self.journal.pending():
            due=instant(p['target_observed_time'])
            old=self.journal.outcomes.get(p['id'])
            if due>at or instant(p['timestamp'])>=recent_start:
                continue
            if old and at-instant(old['observed_at'])<timedelta(hours=1):
                continue
            windows.setdefault(p['timestamp'],set()).add(p['symbol'])
        for anchor,symbols in sorted(windows.items())[:3]:
            start=instant(anchor);end=start+timedelta(minutes=7)-timedelta(microseconds=1)
            rows,meta=self._get_pages(sorted(symbols),start,end,'1Min','pending_outcome_recovery',cancelled)
            self._ingest(rows,meta)

    def _daily_rules(self, cancelled):
        completed=self.calendar.completed_sessions(self.clock());last=completed[-1]
        if self.daily_last_complete==last:
            return
        start=instant(last+'T00:00:00Z')-timedelta(days=550)
        end=instant(last+'T23:59:59Z')
        rows,_=self._get_pages(list(self.settings.universe),start,end,'1Day','daily_rules',cancelled)
        daily={s:[] for s in self.settings.universe}
        for row in rows:
            day=instant(row['timestamp']).date().isoformat()
            if day in completed:
                daily[row['symbol']].append(dict(date=day,close=float(row['close']),volume=float(row['volume'])))
        for symbol in daily:
            daily[symbol].sort(key=lambda b:b['date'])
        self.daily=daily;self.daily_last_complete=last

    def _dashboard_data(self):
        at=instant(self.clock());market=self.calendar.market(at)
        completed=self.calendar.completed_sessions(at);ranking=[];histories={}
        recent_closes=[]
        for symbol in self.settings.universe:
            observations=self.daily.get(symbol,[])
            score,metrics,reasons=daily_score(observations,self.settings.rules,completed)
            latest=max((v for (s,_),v in self.cache.items() if s==symbol),key=lambda v:v['bar']['timestamp'],default=None)
            if latest:
                metrics['last_price']=float(latest['bar']['close']); recent_closes.append(instant(latest['bar']['timestamp'])+timedelta(minutes=1))
            reasons.insert(0,'Política congelada: no operar. Este panel no envía órdenes.')
            ranking.append(dict(symbol=symbol,score=score if score is not None else 0.,score_calculated=score is not None,
                decision='esperar',reasons=reasons,metrics=metrics,quote_timestamp=None,
                bar_date=observations[-1]['date'] if observations else None,evaluated_at=stamp(at)))
            histories[symbol]=[dict(date=b['date'],close=b['close']) for b in observations[-500:]]
        ranking.sort(key=lambda r:(-r['score'] if r['score_calculated'] else 1,r['symbol']))
        # This is the data's latest closed interval, never the time we merely reread a cache.
        daily_dates=[bars[-1]['date'] for bars in self.daily.values() if bars]
        if recent_closes:
            observed=max(recent_closes)
        elif daily_dates:
            observed=self.calendar.schedule.loc[max(daily_dates),'close'].to_pydatetime()
        else:
            observed=None
        analysis=(dict(observed_at=stamp(observed),ranking=ranking,market=market,strategy=self.settings.rules['version'])
                  if observed is not None else {})
        return dict(analysis=analysis,
            histories=histories,finance=dict(verified=False,observed_at=None,positions=None,orders=None,fills=None,results=None,
                reason='Observación del modelo: no se consulta cuenta, cartera, órdenes ni ejecuciones'),
            origin=self.origin if self.authenticity=='provider_market_data' else 'simulation',source='Alpaca/iex' if self.authenticity=='provider_market_data' else 'SOFTWARE TEST FIXTURE',note='Observación prospectiva. Probabilidades estimadas; política congelada: no operar.')

    def fetch(self, cancelled=lambda:False):
        gate=getattr(self,'protocol_gate',None)
        if gate is not None and not gate(self.clock()):
            raise ObservationError('outside_registered_prospective_window')
        if not self.fetch_lock.acquire(blocking=False):
            raise ObservationError('observation_already_refreshing')
        start=self.clock()
        try:
            if cancelled() or self.closing.is_set():
                raise ObservationError('paused')
            self._initialize();self.client.begin_cycle()
            with self.meta_lock:
                self.meta.update(requests_this_cycle=0,last_registered=0)
            at=instant(self.clock())
            if at.date()!=self.calendar_day:
                self.calendar=Calendar(at);self.calendar_day=at.date()
            boundary=at.replace(second=0,microsecond=0)
            recent_start=boundary-timedelta(minutes=90)
            rows,meta=self._get_pages(list(self.settings.universe),recent_start,boundary-timedelta(microseconds=1),'1Min','minute_observation',cancelled)
            if cancelled():
                raise ObservationError('paused')
            self._ingest(rows,meta)
            offset=meta.get('clock_offset_seconds')
            if offset is None or abs(offset)>5:
                raise ObservationError('clock_not_verified','Reloj local no concordante con HTTP Date; no emitir predicciones.')
            decision_at=instant(self.clock())+timedelta(seconds=max(0,offset)+1)
            predictions,coverage=self.predictor.infer(self._features(),decision_at)
            count=self._register(predictions,cancelled)
            with self.meta_lock:
                self.meta.update(coverage=coverage,last_registered=count,market=self.calendar.market(self.clock()),last_error=None)
            # Old targets can only be evaluated after predictions have been durably registered.
            self._evaluate(cancelled)
            self._backfill_pending(recent_start,cancelled)
            self._evaluate(cancelled)
            try:
                self._daily_rules(cancelled)
            except ObservationError as e:
                if e.code=='paused':
                    raise
                self.journal.append('error',dict(at=stamp(self.clock()),phase='daily_rules',code=e.code))
                with self.meta_lock:
                    self.meta['daily_rules_error']=e.code
            if cancelled():
                raise ObservationError('paused')
            with self.meta_lock:
                self.meta.update(last_cycle_at=stamp(self.clock()),last_cycle_ms=round((instant(self.clock())-instant(start)).total_seconds()*1000,3))
            return self._dashboard_data()
        except Exception as e:
            code=e.code if isinstance(e,ObservationError) else 'observation_internal_error'
            if code!='paused':
                network_meta=getattr(self.client,'last_meta',None)
                if self.journal and network_meta:
                    self.journal.append('market_failure',network_meta)
                with self.meta_lock:
                    self.meta['last_error']=code
                    if network_meta:
                        self.meta.update(last_request_status=network_meta.get('http_status'),last_latency_ms=network_meta.get('latency_ms'),last_received_at=network_meta.get('received_at'))
                if self.journal:
                    self.journal.append('error',dict(at=stamp(self.clock()),phase='observation_cycle',code=code))
            raise
        finally:
            if self.client:
                self.meta['requests_this_cycle']=12-self.client.remaining
            if self.closing.is_set() and self.journal:
                self.journal.close()
            self.fetch_lock.release()

    def snapshot(self, enabled=False, error=False):
        with self.meta_lock:
            meta=copy.deepcopy(self.meta)
        if self.journal:
            summary=self.journal.summary();latest,recent=self.journal.display()
        else:
            summary=dict(loaded=False,registered=None,pending=None,evaluated=None,missing=None,invalid=None,scores={})
            latest,recent={},[]
        rows=[];at=instant(self.clock())
        for symbol in self.settings.universe:
            prediction=latest.get(symbol)
            status=meta['coverage'].get(symbol,'awaiting_closed_bars')
            if symbol=='SPY':status='reference'
            elif symbol not in self.frozen['eligible_symbols']:status='not_eligible'
            if prediction:
                prediction['stale']=(not enabled or bool(error) or meta['last_error'] is not None or at>=instant(prediction['valid_until']))
            rows.append(dict(symbol=symbol,status=status,prediction=prediction))
        return dict(mode='prospective_connected_observation' if self.authenticity=='provider_market_data' else 'software_test_fixture',feed='iex',transport='REST GET only',
            model_version=self.frozen['version'],model_family=self.frozen['champion'],
            model_sha256=self.frozen['bundle_sha256'],frozen_sha256=EXPECTED_FROZEN_SHA,
            feature_contract_sha256=self.frozen['feature_contract']['sha256'],horizon_minutes=5,
            policy='no_operar',threshold=1.01,costs=self.frozen['config']['costs'],
            entries_enabled=False,executor_connected=False,historical_test=False,enabled=enabled,
            cadence='una consulta de barras cerradas por minuto; sin vigilancia por segundo',
            metadata=meta,summary=summary,rows=rows,recent_outcomes=recent,
            outcome_data_policy='first_received_valid_closed_bars; forecasts and evaluated outcomes immutable')

    def close(self):
        self.closing.set()
        if self.fetch_lock.acquire(blocking=False):
            try:
                if self.journal:self.journal.close()
            finally:self.fetch_lock.release()