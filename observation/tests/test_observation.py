"""Artificial fixtures are SOFTWARE ONLY, separate from connected evidence."""
import copy
import gzip
import http.client
import json
import math
import socket
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from multiasset.settings import Settings,example
from multiasset.strategy import rank
from observation.common import (EXPECTED_FROZEN_SHA,EXPECTED_MODEL_SHA,ObservationError,canonical,digest,instant,sha,stamp)
from observation.journal import Journal,read_records
from observation.market import HOST,MarketDataGET
from observation.model import FrozenPredictor
from observation.rules import Calendar,daily_score
from observation.service import ObservationService
from observation.source import ObservationSource
from research.predictive.common import cost_rates

ROOT=Path(__file__).resolve().parents[2]
MODEL=ROOT/'research/experiments/v1-iex-20261108'
UTC=timezone.utc


class Clock:
    def __init__(self):self.at=instant('2026-11-09T15:31:03Z')
    def __call__(self):return self.at
    def advance(self,**kwargs):self.at+=timedelta(**kwargs)


def software_bars(clock,missing=None):
    rows={s:[] for s in ['AAPL','MSFT','SPY']}
    end=clock().replace(second=0,microsecond=0)
    start=instant('2026-11-09T14:30:00Z')
    for j,symbol in enumerate(rows):
        t=start;i=0
        while t<end:
            if missing is None or (symbol,stamp(t)) not in missing:
                price=100+j*10+i*.025+.1*math.sin(i)
                rows[symbol].append(dict(t=stamp(t),o=price,h=price+.2,l=price-.2,c=price+.04,v=1000+i,n=100,vw=price+.02))
            t+=timedelta(minutes=1);i+=1
    return rows


class FixtureClient:
    authenticity='software_test_fixture'
    def __init__(self,credentials,universe,clock):
        self.clock=clock;self.remaining=0;self.last_meta=None;self.calls=[];self.missing=set();self.fail=False;self.skew=0
    def begin_cycle(self):self.remaining=12
    def bars_page(self,params,cancelled=lambda:False):
        self.calls.append(dict(params));self.remaining-=1
        if self.fail:raise ObservationError('market_http_503')
        data=software_bars(self.clock,self.missing) if params['timeframe']=='1Min' else {}
        data={s:[b for b in bars if instant(params['start'])<=instant(b['t'])<=instant(params['end'])] for s,bars in data.items() if s in params['symbols'].split(',')}
        obj=dict(bars=data,next_page_token=None)
        meta=dict(started_at=stamp(self.clock()),received_at=stamp(self.clock()),latency_ms=2.,
                  clock_offset_seconds=self.skew,provider_date=stamp(self.clock()),http_status=200,
                  host=HOST,path='/v2/stocks/bars',method='GET',params=dict(params),authenticity=self.authenticity)
        self.last_meta=meta
        return obj,canonical(obj),meta


def forecast(clock,symbol='AAPL'):
    signal=clock().replace(second=0,microsecond=0)
    return dict(id=digest([symbol,stamp(signal)]),symbol=symbol,session='2026-11-09',timestamp=stamp(signal-timedelta(minutes=1)),
                issued_at=stamp(clock()),signal_time=stamp(signal),entry_time=stamp(signal+timedelta(minutes=1)),
                forecast_end=stamp(signal+timedelta(minutes=5)),target_observed_time=stamp(signal+timedelta(minutes=6)),
                model_sha256=EXPECTED_MODEL_SHA,policy='no_operar',historical_test=False,p_up_5m=.55,p_net=.12)


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)/'new-observation';self.clock=Clock()
        self.j=Journal(self.root,EXPECTED_MODEL_SHA,EXPECTED_FROZEN_SHA,self.clock)
    def tearDown(self):self.j.close();self.temp.cleanup()
    def test_prediction_is_durable_before_outcome(self):
        p=forecast(self.clock);self.assertTrue(self.j.register(p))
        rows=list(read_records(self.root/'journal.jsonl'))
        self.assertEqual([r['kind'] for r in rows],['prediction','prediction_committed'])
        self.assertLess(instant(rows[-1]['payload']['committed_at']),instant(p['entry_time']))
        self.assertEqual(self.j.summary()['pending'],1)
        self.assertIsNone(self.j.summary()['scores']['up_5m']['brier'])
    def test_duplicate_is_not_revised(self):
        p=forecast(self.clock);self.j.register(p);n=self.j.seq
        p['p_up_5m']=.99
        self.assertFalse(self.j.register(p));self.assertEqual(self.j.seq,n)
        self.assertEqual(self.j.predictions[p['id']]['p_up_5m'],.55)
    def test_restart_preserves_prediction_and_commit(self):
        p=forecast(self.clock);self.j.register(p);head=self.j.previous;self.j.close()
        self.j=Journal(self.root,EXPECTED_MODEL_SHA,EXPECTED_FROZEN_SHA,self.clock)
        self.assertEqual(self.j.previous,head);self.assertFalse(self.j.register(p))
    def test_concurrent_registration_is_once(self):
        p=forecast(self.clock)
        with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(lambda _:self.j.register(p),range(8)))
        self.assertEqual(sum(results),1);self.assertEqual(self.j.seq,2)
    def test_second_writer_blocked(self):
        with self.assertRaisesRegex(ObservationError,'Otra instancia'):
            Journal(self.root,EXPECTED_MODEL_SHA,EXPECTED_FROZEN_SHA,self.clock)
    def test_outcome_cannot_precede_target_or_unregistered_forecast(self):
        p=forecast(self.clock);self.j.register(p);before=self.j.seq
        with self.assertRaises(ObservationError):self.j.append('outcome',dict(id=p['id'],status='evaluated',observed_at=stamp(self.clock())))
        self.assertEqual(self.j.seq,before)
        with self.assertRaises(ObservationError):self.j.append('outcome',dict(id='unknown',status='missing',observed_at=stamp(self.clock())))
    def test_evaluated_outcome_immutable(self):
        p=forecast(self.clock);self.j.register(p);self.clock.advance(minutes=7)
        outcome=dict(id=p['id'],status='evaluated',observed_at=stamp(self.clock()),up_5m=1,net_positive=0)
        self.j.append('outcome',outcome);n=self.j.seq
        with self.assertRaises(ObservationError):self.j.append('outcome',outcome)
        self.assertEqual(self.j.seq,n)
    def test_software_journal_cannot_be_used_as_authentic_market_observation(self):
        self.j.close()
        other=Path(self.temp.name)/'fixture-store'
        fixture=Journal(other,EXPECTED_MODEL_SHA,EXPECTED_FROZEN_SHA,self.clock,authenticity='software_test_fixture')
        fixture.close()
        with self.assertRaises(ObservationError):
            Journal(other,EXPECTED_MODEL_SHA,EXPECTED_FROZEN_SHA,self.clock,authenticity='provider_market_data')
    def test_wrong_data_kind_rejected_before_appending_any_bytes(self):
        self.j.close()
        other=Path(self.temp.name)/'fixture-preflight'
        j=Journal(other,EXPECTED_MODEL_SHA,EXPECTED_FROZEN_SHA,self.clock,authenticity='software_test_fixture')
        try:
            p=forecast(self.clock);p['data_authenticity']='provider_market_data'
            with self.assertRaises(ObservationError):j.register(p)
            self.assertEqual(j.seq,0)
            self.assertEqual((other/'journal.jsonl').read_bytes(),b'')
        finally:j.close()
    def test_partial_or_changed_record_rejected_without_truncation(self):
        self.j.register(forecast(self.clock));self.j.close()
        p=self.root/'journal.jsonl'
        original=p.read_bytes();p.write_bytes(original+b'{')
        with self.assertRaises(ObservationError):list(read_records(p))
        self.assertEqual(p.read_bytes(),original+b'{')
        p.write_bytes(original.replace(b'0.55',b'0.95'))
        with self.assertRaises(ObservationError):list(read_records(p))
    def test_old_portfolio_directory_is_never_written(self):
        old=Path(self.temp.name)/'portfolio';old.mkdir();p=old/'paper_portfolio.json';p.write_text('{}')
        with self.assertRaises(ObservationError):Journal(old,EXPECTED_MODEL_SHA,EXPECTED_FROZEN_SHA,self.clock)
        self.assertEqual([x.name for x in old.iterdir()],['paper_portfolio.json'])
    def test_uncommitted_prediction_not_scored(self):
        p=forecast(self.clock);self.j.append('prediction',p)
        self.assertEqual(self.j.summary()['registered'],0);self.assertEqual(self.j.summary()['invalid'],1)
    def test_late_and_cancelled_predictions_not_committed(self):
        p=forecast(self.clock);self.clock.advance(minutes=2)
        self.assertFalse(self.j.register(p));self.assertEqual(self.j.seq,0)
        self.assertFalse(self.j.register(forecast(self.clock),lambda:True));self.assertEqual(self.j.seq,0)
    def test_invalid_probability_rejected_before_write(self):
        p=forecast(self.clock);p['p_net']=1.5
        with self.assertRaises(ObservationError):self.j.register(p)
        self.assertEqual(self.j.seq,0)


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.clock=Clock();self.root=Path(self.temp.name)/'observation'
        self.settings=Settings.parse(example())
        self.source=ObservationSource('never-read-credentials',self.settings,MODEL,self.root,clock=self.clock,client_factory=FixtureClient)
    def tearDown(self):self.source.close();self.temp.cleanup()
    def activate(self):return self.source.fetch()
    def test_startup_is_paused_no_network_no_credentials_no_files(self):
        with patch('observation.market.read_json',side_effect=AssertionError('credentials touched')):
            service=ObservationService(self.source,self.settings);service.start_worker()
            try:
                state=service.state();self.assertFalse(state['refresh']['enabled']);self.assertFalse(state['model_observation']['summary']['loaded'])
                self.assertFalse(self.root.exists());self.assertIsNone(self.source.client)
            finally:service.close()
    def test_connected_cycle_records_probabilities_not_rule_score(self):
        self.activate();snap=self.source.snapshot(True)
        self.assertEqual(snap['summary']['registered'],2)
        self.assertEqual(snap['summary']['pending'],2);self.assertEqual(snap['threshold'],1.01)
        for p in self.source.journal.pending():
            self.assertTrue(0<=p['p_up_5m']<=1);self.assertTrue(0<=p['p_net']<=1)
            self.assertEqual(len(p['feature_values']),15);self.assertEqual(len(p['inputs']),42)
            self.assertEqual(p['data_authenticity'],'software_test_fixture')
            self.assertLess(instant(p['issued_at']),instant(p['entry_time']))
    def test_target_matures_only_after_future_closed_bars(self):
        self.activate();old=list(self.source.journal.predictions)
        self.clock.advance(minutes=5);self.activate()
        self.assertTrue(all(k not in self.source.journal.outcomes for k in old))
        self.clock.advance(minutes=1);self.activate()
        self.assertTrue(all(self.source.journal.outcomes[k]['status']=='evaluated' for k in old))
        for key in old:
            p=self.source.journal.predictions[key];o=self.source.journal.outcomes[key]
            impact,fee=cost_rates(self.source.frozen['config'])
            expected=o['exit_price_proxy']*(1-impact)*(1-fee)/(o['entry_price_proxy']*(1+impact)*(1+fee))-1
            self.assertAlmostEqual(o['net_return'],expected,places=12)
            self.assertGreater(o['journal_seq'],p['journal_seq'])
            self.assertIsNone(o['realized_trading_profit'])
    def test_missing_future_minute_is_missing_not_next_bar_fill(self):
        self.activate();p=next(v for v in self.source.journal.pending() if v['symbol']=='AAPL')
        missing=instant(p['timestamp'])+timedelta(minutes=2)
        self.source.client.missing.add(('AAPL',stamp(missing)))
        self.clock.advance(minutes=10);self.activate()
        out=self.source.journal.outcomes[p['id']]
        self.assertEqual(out['status'],'missing');self.assertIn(stamp(missing),out['missing_minutes'])
    def test_late_evidence_can_resolve_missing_without_rewriting_forecast(self):
        self.activate();p=next(v for v in self.source.journal.pending() if v['symbol']=='AAPL');original=p['record_sha256']
        missing=instant(p['timestamp'])+timedelta(minutes=2)
        self.source.client.missing.add(('AAPL',stamp(missing)))
        self.clock.advance(minutes=10);self.activate()
        self.source.client.missing.clear();self.clock.advance(minutes=1);self.activate()
        self.assertEqual(self.source.journal.outcomes[p['id']]['status'],'evaluated')
        self.assertTrue(self.source.journal.outcomes[p['id']]['late'])
        self.assertEqual(self.source.journal.predictions[p['id']]['record_sha256'],original)
    def test_stale_and_pause_mark_prediction_unavailable(self):
        self.activate();state=self.source.snapshot(True)
        pred=next(r['prediction'] for r in state['rows'] if r['prediction'])
        self.assertFalse(pred['stale'])
        self.assertTrue(next(r['prediction'] for r in self.source.snapshot(False)['rows'] if r['prediction'])['stale'])
        self.clock.advance(minutes=1)
        self.assertTrue(next(r['prediction'] for r in self.source.snapshot(True)['rows'] if r['prediction'])['stale'])
    def test_feature_gap_and_exact_spy_join_do_not_invent_probabilities(self):
        self.source._initialize()
        self.source.client.missing.add(('AAPL',stamp(self.clock().replace(second=0)-timedelta(minutes=5))))
        self.activate();self.assertEqual(self.source.journal.summary()['registered'],1)
        self.assertFalse(any(p['symbol']=='AAPL' for p in self.source.journal.pending()))
    def test_large_clock_error_does_not_kill_observation_worker(self):
        for offset in [-3600,3600,-4.8,None]:
            with self.subTest(offset=offset):
                service=ObservationService(self.source,self.settings)
                service.enabled=True
                self.source.meta['clock_offset_seconds']=offset
                def wait_and_stop(seconds):
                    self.assertGreater(seconds,0)
                    self.assertLessEqual(seconds,60)
                    service.stopping.set()
                with patch.object(service,'refresh_once',return_value=False),patch.object(service.wake,'wait',side_effect=wait_and_stop):
                    service._loop()
                self.assertIsNone(self.source.client)
    def test_clock_skew_blocks_registration(self):
        self.source._initialize();self.source.client.skew=30
        with self.assertRaises(ObservationError):self.activate()
        self.assertEqual(self.source.journal.summary()['registered'],0)
    def test_network_failure_preserves_probabilities_and_records_error(self):
        self.activate();head=self.source.journal.previous;count=self.source.journal.summary()['registered']
        self.source.client.fail=True
        with self.assertRaises(ObservationError):self.activate()
        self.assertEqual(self.source.journal.summary()['registered'],count)
        self.assertNotEqual(self.source.journal.previous,head)
        self.assertTrue(self.source.snapshot(True)['metadata']['last_error'])
    def test_revision_does_not_rewrite_registered_forecast(self):
        self.activate();p=next(iter(self.source.journal.predictions.values()));key=(p['symbol'],p['timestamp']);row=dict(self.source.cache[key]['bar'])
        row.update(close=row['close']+.01,received_at=stamp(self.clock()),archive=self.source.cache[key]['archive'])
        fingerprint=p['record_sha256'];self.source._ingest([row],{},True)
        self.assertEqual(self.source.journal.predictions[p['id']]['record_sha256'],fingerprint)
        self.assertEqual(self.source.meta['revisions'],1)
    def test_open_bar_is_excluded_and_not_available(self):
        self.source._initialize();at=self.clock().replace(second=0,microsecond=0)
        meta=dict(started_at=stamp(self.clock()),received_at=stamp(self.clock()),provider_date=stamp(self.clock()),archive='software-fixture',params=dict(timeframe='1Min',start=stamp(at-timedelta(minutes=5)),end=stamp(at+timedelta(minutes=2))))
        b=dict(t=stamp(at),o=100,h=101,l=99,c=100,v=10,n=1,vw=100)
        self.assertEqual(self.source._parse(dict(bars={'AAPL':[b]}),meta),[])
        self.assertEqual(self.source.meta['open_bars_excluded'],1)
    def test_provider_clock_prevents_an_open_bar_when_local_clock_is_ahead(self):
        self.source._initialize();end=self.clock().replace(second=0,microsecond=0)
        b=dict(t=stamp(end-timedelta(minutes=1)),o=100,h=101,l=99,c=100,v=10,n=1,vw=100)
        meta=dict(started_at=stamp(end+timedelta(seconds=2)),received_at=stamp(end+timedelta(seconds=2)),
                  provider_date=stamp(end-timedelta(seconds=1)),archive='software-fixture',
                  params=dict(timeframe='1Min',start=stamp(end-timedelta(minutes=2)),end=stamp(end)))
        self.assertEqual(self.source._parse(dict(bars={'AAPL':[b]}),meta),[])
    def test_clock_margin_rejects_prediction_if_entry_is_already_near_provider_time(self):
        self.clock.at=self.clock.at.replace(second=58)
        self.source._initialize();self.source.client.skew=4
        self.activate();self.assertEqual(self.source.journal.summary()['registered'],0)
    def test_no_market_data_has_no_fabricated_observation_timestamp(self):
        self.clock.at=instant('2026-11-09T13:31:03Z')
        data=self.activate()
        self.assertEqual(data['analysis'],{})
        service=ObservationService(self.source,self.settings);service.data=data
        state=service.state()
        self.assertIsNone(state['observed_at']);self.assertTrue(state['stale'])
        self.assertFalse(state['market']['is_open'])
    def test_calendar_refreshes_when_observation_resumes_on_another_day(self):
        self.source._initialize();old=self.source.calendar
        self.clock.advance(days=1);self.activate()
        self.assertIsNot(self.source.calendar,old)
        self.assertEqual(self.source.calendar_day,self.clock().date())
    def test_cancelled_cycle_registers_nothing(self):
        with self.assertRaises(ObservationError):self.source.fetch(lambda:True)
        self.assertFalse(self.root.exists())
    def test_served_state_has_unknown_portfolio_and_no_orders(self):
        self.activate();service=ObservationService(self.source,self.settings);service.data=self.source._dashboard_data()
        state=service.state()
        self.assertFalse(state['finance']['verified']);self.assertIsNone(state['finance']['positions'])
        self.assertFalse(state['risk']['entries_enabled']);self.assertFalse(state['model_observation']['executor_connected'])
        self.assertEqual(len(state['ranking']),45)
    def test_frozen_weights_and_configuration_remain_exact(self):
        self.activate()
        self.assertEqual(sha(MODEL/'frozen.json'),EXPECTED_FROZEN_SHA);self.assertEqual(sha(MODEL/'bundle.joblib'),EXPECTED_MODEL_SHA)
    def test_inference_never_fits_or_calibrates(self):
        from sklearn.linear_model import LogisticRegression
        from sklearn.neural_network import MLPClassifier
        with patch.object(LogisticRegression,'fit',side_effect=AssertionError('fit forbidden')),patch.object(MLPClassifier,'fit',side_effect=AssertionError('fit forbidden')):
            self.activate();self.assertGreater(self.source.journal.summary()['registered'],0)


class ClientAndRulesTests(unittest.TestCase):
    def test_fixed_data_host_get_no_redirect_or_secret_error(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'paper.local.json';p.write_text(json.dumps(dict(mode='alpaca_paper',base_url='https://paper-api.alpaca.markets',key_id='ONLY_TEST_KEY',secret='ONLY_TEST_SECRET')))
            client=MarketDataGET(p,['SPY']);client.begin_cycle()
            params=dict(symbols='SPY',start='2026-11-09T15:00:00Z',end='2026-11-09T15:01:00Z',timeframe='1Min',adjustment='raw',feed='iex',asof='-',currency='USD',sort='asc',limit=10000)
            with patch('observation.market.http.client.HTTPSConnection') as conn:
                response=conn.return_value.getresponse.return_value;response.status=403;response.getheader.return_value=None
                with self.assertRaises(ObservationError) as caught:client.bars_page(params)
                self.assertEqual(conn.call_args.args[0],'data.alpaca.markets')
                self.assertEqual(conn.return_value.request.call_args.args[0],'GET')
                self.assertNotIn('ONLY_TEST_SECRET',str(caught.exception));self.assertNotIn('ONLY_TEST_KEY',repr(client))
    def test_local_quota_and_feed_guard_stop_before_request(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'paper.local.json';p.write_text(json.dumps(dict(mode='alpaca_paper',base_url='https://paper-api.alpaca.markets',key_id='X',secret='Y')))
            c=MarketDataGET(p,['SPY'])
            params=dict(symbols='SPY',timeframe='1Min',adjustment='raw',feed='sip',asof='-',currency='USD',sort='asc',limit=10000)
            with patch('observation.market.http.client.HTTPSConnection') as conn:
                with self.assertRaises(ObservationError):c.bars_page(params)
                params['feed']='iex'
                with self.assertRaises(ObservationError):c.bars_page(params)
                conn.assert_not_called()
    def test_daily_indicator_score_matches_existing_rule_formula(self):
        clock=Clock();cal=Calendar(clock());dates=cal.completed_sessions(clock())[-205:]
        observations=[dict(date=d,close=100+i*.2,volume=1000000) for i,d in enumerate(dates)]
        settings=Settings.parse(example());score,metrics,_=daily_score(observations,settings.rules,dates)
        bars=[dict(t=b['date']+'T05:00:00Z',c=b['close'],v=b['volume']) for b in observations]
        quotes={'SPY':dict(t=stamp(clock()),bp=140,ap=140.01,bs=1,**{'as':1})}
        from dataclasses import replace
        settings=replace(settings,universe=['SPY'])
        existing=rank(settings,{'SPY':{}},{'SPY':bars},quotes,dict(last_complete=dates[-1],sessions=dates),at=clock())[0]
        self.assertEqual(score,existing['score']);self.assertAlmostEqual(metrics['volatility'],existing['metrics']['volatility'])
    def test_day_score_missing_sessions_is_not_zero_probability(self):
        settings=Settings.parse(example());score,metrics,_=daily_score([],settings.rules,[])
        self.assertIsNone(score);self.assertEqual(metrics,{})
    def test_untrained_symbols_and_spy_do_not_get_probabilities(self):
        clock=Clock();p=FrozenPredictor(MODEL)
        regular=Calendar(clock()).regular([dict(symbol=s,timestamp=b['t'],open=b['o'],high=b['h'],low=b['l'],close=b['c'],volume=b['v'],trade_count=b['n'],vwap=b['vw']) for s,bars in software_bars(clock).items() for b in bars])
        rows,_=p.infer(regular,clock())
        self.assertNotIn('SPY',[r['symbol'] for r in rows])
    def test_model_tampering_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);(p/'frozen.json').write_text('{}');(p/'bundle.joblib').write_bytes(b'bad')
            with self.assertRaises(ObservationError):FrozenPredictor(p)


if __name__=='__main__':unittest.main()