"""Artificial fixtures below verify SOFTWARE ONLY. They are never financial evidence."""
import copy
import importlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from research.predictive.common import ResearchError, cost_rates, load_json, validate_config
from research.predictive.data import (COLUMNS, HOST, MarketGET, audit_frame, load_dataset, minute_calendar)
from research.predictive.features import FEATURES, contract, feature_matrix, labeled, variables
from research.predictive.metrics import probability_metrics, session_bootstrap_difference
from research.predictive.model import calibrate, fit_family, predict_frame
from research.predictive.replay import replay
from research.predictive.splits import STAGES, expanding_folds, partition


def fixture(minutes=90, symbols=('AAPL', 'MSFT', 'SPY')):
    idx = pd.date_range('2026-03-02T14:30:00Z', periods=minutes, freq='min')
    rows=[]
    for j,s in enumerate(symbols):
        for i,t in enumerate(idx):
            price=100+j*10 + .08*i + .2*np.sin(i)
            rows.append([s,t,price,price+.2,price-.2,price+.05,1000+i,100,price+.03])
    frame=pd.DataFrame(rows,columns=COLUMNS)
    manifest=dict(source='SOFTWARE_TEST_FIXTURE_NOT_MARKET_DATA',universe=list(symbols),feed='iex',adjustment='raw',currency='USD',
                  start='2026-03-02T00:00:00Z',end_exclusive='2026-03-03T00:00:00Z')
    regular,cal,_,_=audit_frame(frame,manifest,asof='2026-03-04T00:00:00Z')
    return regular,cal,manifest


def config():
    return load_json(Path(__file__).parents[1]/'config.v1.json')


class AuditTests(unittest.TestCase):
    def test_closed_bar_gate(self):
        bars,_,m=fixture()
        with self.assertRaisesRegex(ResearchError,'Open/future'):
            audit_frame(bars,m,asof='2026-03-02T14:30:20Z')

    def test_duplicate_rejected(self):
        b,_,m=fixture()
        with self.assertRaisesRegex(ResearchError,'Duplicate'):
            audit_frame(pd.concat([b,b.iloc[:1]]),m)

    def test_empty_rejected(self):
        b,_,m=fixture()
        with self.assertRaisesRegex(ResearchError,'Empty'):
            audit_frame(b.iloc[:0],m)

    def test_invalid_and_nonfinite_rejected(self):
        for col,val in [('close',0),('volume',-1),('open',np.inf),('low',10000)]:
            b,_,m=fixture()
            b.loc[0,col]=val
            with self.assertRaises(ResearchError): audit_frame(b,m)

    def test_nonminute_rejected(self):
        b,_,m=fixture()
        b.loc[0,'timestamp']+=pd.Timedelta(seconds=1)
        with self.assertRaisesRegex(ResearchError,'exact one-minute'):
            audit_frame(b,m)

    def test_zero_volume_excluded_and_reported(self):
        b,_,m=fixture()
        b.loc[0,'volume']=0
        result,_,audit,_=audit_frame(b,m)
        self.assertEqual(audit['zero_volume_or_trades_excluded'],1)
        self.assertEqual(len(result),len(b)-1)
        self.assertEqual(audit['gaps_filled'],0)

    def test_holiday_early_close_dst_calendar(self):
        cal=minute_calendar('2026-11-26T00:00:00Z','2026-11-28T00:00:00Z')
        self.assertEqual(cal.session.unique().tolist(),['2026-11-27'])
        self.assertEqual(len(cal),210)
        self.assertEqual(cal.timestamp.min().hour,14)
        summer=minute_calendar('2026-07-06T00:00:00Z','2026-07-07T00:00:00Z')
        self.assertEqual(summer.timestamp.min().hour,13)

    def test_synthetic_manifest_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d,'manifest.json').write_text(json.dumps(dict(complete=True,authenticity='synthetic')))
            with self.assertRaisesRegex(ResearchError,'non-provider'): load_dataset(d)


class CausalityTests(unittest.TestCase):
    def test_label_prices_horizon_and_execution(self):
        bars,_,_=fixture()
        cfg=config()
        f=labeled(bars,cfg)
        first=f[f.symbol=='AAPL'].iloc[0]
        t=first.timestamp
        source=bars[bars.symbol=='AAPL'].set_index('timestamp')
        self.assertEqual(first.signal_time,t+pd.Timedelta(minutes=1))
        self.assertEqual(first.available_time,t+pd.Timedelta(minutes=1,seconds=1))
        self.assertEqual(first.entry_time,t+pd.Timedelta(minutes=2))
        self.assertEqual(first.forecast_end,t+pd.Timedelta(minutes=6))
        self.assertEqual(first.target_observed_time,t+pd.Timedelta(minutes=7))
        self.assertEqual(first.entry_price_proxy,source.loc[t+pd.Timedelta(minutes=2),'open'])
        impact,fee=cost_rates(cfg)
        expected=(source.loc[t+pd.Timedelta(minutes=6),'open']*(1-impact)*(1-fee)/(first.entry_price_proxy*(1+impact)*(1+fee))-1)
        self.assertAlmostEqual(first.net_return,expected)
        self.assertAlmostEqual(first.future_return_5m,source.loc[t+pd.Timedelta(minutes=5),'close']/first.close-1)
        self.assertLess(first.available_time,first.entry_time)

    def test_features_do_not_see_future(self):
        b,_,_=fixture()
        boundary=pd.Timestamp('2026-03-02T15:15:00Z')
        before=variables(b)
        b.loc[b.timestamp>boundary,['open','high','low','close','vwap']]*=3
        after=variables(b)
        a=before[before.timestamp<=boundary][FEATURES].to_numpy()
        z=after[after.timestamp<=boundary][FEATURES].to_numpy()
        np.testing.assert_allclose(a,z,equal_nan=True)

    def test_gap_resets_warmup_and_future_horizon(self):
        b,_,_=fixture()
        gap=pd.Timestamp('2026-03-02T15:10:00Z')
        b=b[~((b.symbol=='AAPL')&(b.timestamp==gap))]
        out=labeled(b,config())
        near=out[(out.symbol=='AAPL')&(out.timestamp>=gap-pd.Timedelta(minutes=6))&(out.timestamp<gap+pd.Timedelta(minutes=21))]
        self.assertTrue(near.empty)

    def test_spy_alignment_is_exact(self):
        b,_,_=fixture()
        missing=pd.Timestamp('2026-03-02T15:10:00Z')
        b=b[~((b.symbol=='SPY')&(b.timestamp==missing))]
        out=variables(b)
        self.assertTrue(out[out.timestamp==missing].spy_return_1.isna().all())
        self.assertFalse(((labeled(b,config()).timestamp==missing)).any())

    def test_no_overnight_labels(self):
        b,_,m=fixture()
        other=b.copy()
        other.timestamp+=pd.Timedelta(days=1)
        other.session='2026-03-03'
        together=pd.concat([b,other])
        result=labeled(together,config())
        self.assertTrue((result.forecast_end.dt.date==result.timestamp.dt.date).all())
        self.assertTrue((result.forecast_end-result.signal_time==pd.Timedelta(minutes=5)).all())

    def test_matrix_shape_and_order_guard(self):
        b,_,_=fixture()
        f=labeled(b,config())
        with self.assertRaises(ResearchError): feature_matrix(f,list(reversed(FEATURES)))
        f.loc[f.index[0],FEATURES[0]]=np.nan
        with self.assertRaises(ResearchError): feature_matrix(f)

    def test_contract_records_distinct_events(self):
        c=contract(config())
        self.assertIn('net_positive',c)
        self.assertIn('up_5m',c)
        self.assertEqual(c['holding_minutes'],4)
        self.assertNotIn('score',c['names'])


class SplitModelTests(unittest.TestCase):
    def test_purge_across_all_symbols(self):
        t=pd.Timestamp('2026-03-02T14:30:00Z')
        frame=pd.DataFrame([dict(symbol=s,signal_time=t+pd.Timedelta(minutes=i),target_observed_time=t+pd.Timedelta(minutes=i+6))
                            for i in range(100) for s in ('AAPL','MSFT')])
        plan={name:dict(start=str(t+pd.Timedelta(minutes=i*20)),end_exclusive=str(t+pd.Timedelta(minutes=(i+1)*20)),sessions=['fixture']) for i,name in enumerate(STAGES)}
        pieces,summary=partition(frame,plan)
        for a,b in zip(STAGES[:-1],STAGES[1:]):
            self.assertLess(pieces[a].target_observed_time.max(),pieces[b].signal_time.min())
        self.assertEqual(summary['train']['purged'],12)

    def training_fixture(self):
        b,_,_=fixture(100)
        f=labeled(b,config())
        f['net_positive']=(np.arange(len(f))%3==0).astype(int)
        f['up_5m']=(np.arange(len(f))%2==0).astype(int)
        return f

    def test_scaler_fits_training_only(self):
        f=self.training_fixture()
        cfg=config()
        tr=f.iloc[:100].copy()
        model=fit_family(tr,'logistic',{'C':.1},cfg)
        np.testing.assert_allclose(model['scaler'].mean_,tr[FEATURES].mean().to_numpy())
        prior_mean=model['scaler'].mean_.copy()
        va=f.iloc[100:].copy()
        va[FEATURES]*=100
        calibrate(model,va,cfg)
        np.testing.assert_allclose(model['scaler'].mean_,prior_mean)

    def test_test_values_cannot_change_fitted_weights(self):
        f=self.training_fixture()
        cfg=config()
        tr=f.iloc[:100].copy()
        a=fit_family(tr,'logistic',{'C':.1},cfg)
        f.iloc[100:,f.columns.get_loc('net_positive')]=1
        f.loc[f.index[100:],FEATURES]*=100
        z=fit_family(tr,'logistic',{'C':.1},cfg)
        for target in ('up_5m','net_positive'):
            np.testing.assert_array_equal(a['models'][target].coef_,z['models'][target].coef_)

    def test_both_families_calibrate_and_predict(self):
        f=self.training_fixture()
        for kind,params in [('logistic',{'C':.1}),('mlp',{'hidden':[4],'alpha':.01,'epochs':3}),('prior',{})]:
            m=fit_family(f.iloc[:100],kind,params,config())
            calibrate(m,f.iloc[100:170],config())
            p=predict_frame(m,f.iloc[170:])
            self.assertTrue(p.p_net.between(0,1).all())
            self.assertTrue(p.p_up_5m.between(0,1).all())
            self.assertEqual(len(p),len(f)-170)

    def test_expanding_folds_purge(self):
        dates=pd.date_range('2026-01-01',periods=20,tz='UTC')
        f=pd.DataFrame(dict(session=[str(x.date()) for x in dates],signal_time=dates,target_observed_time=dates+pd.Timedelta(minutes=5)))
        folds=list(expanding_folds(f))
        self.assertEqual(len(folds),3)
        self.assertTrue(all(a.target_observed_time.max()<b.signal_time.min() for a,b in folds))


class ReplayTests(unittest.TestCase):
    def predictions(self):
        b,cal,_=fixture(90,symbols=('AAPL','MSFT','NVDA','SPY'))
        p=labeled(b,config())
        p=p[p.symbol!='SPY'].copy()
        p['p_net']=.9
        p['expected_net']=.01
        return p,b,cal

    def test_cash_slots_pending_and_spy_exclusion(self):
        p,b,cal=self.predictions()
        p=p.copy()
        p.loc[p.index[0],'symbol']='SPY'
        cfg=config()
        cfg['simulation'].update(initial_cash_usd=15.,max_positions=2,existing_position_slots=1)
        metrics,trades,eq,_=replay(p,b,cal,cfg,.5)
        self.assertLessEqual(metrics['max_slots_including_inherited_and_pending'],2)
        self.assertTrue((eq.cash-eq.reserved_cash>=-1e-8).all())
        self.assertTrue((trades.budget_usd<=10).all())
        self.assertNotIn('SPY',trades.symbol.tolist())
        self.assertTrue((pd.to_datetime(trades.entry_time)>pd.to_datetime(trades.signal_time)).all())
        self.assertTrue((eq.cash>=0).all())

    def test_realized_labels_never_drive_entry_decisions(self):
        p,b,cal=self.predictions()
        a,_,_,_=replay(p,b,cal,config(),.5)
        p['net_return']=1000
        p['net_positive']=1
        p['future_return_5m']=-1000
        z,_,_,_=replay(p,b,cal,config(),.5)
        self.assertEqual(a,z)

    def test_costs_make_results_worse_without_changing_signal(self):
        p,b,cal=self.predictions()
        a,_,_,_=replay(p,b,cal,config(),.5)
        z,_,_,_=replay(p,b,cal,config(),.5,2)
        self.assertEqual(a['trades'],z['trades'])
        self.assertLess(z['net_pnl_usd'],a['net_pnl_usd'])

    def test_no_trade_is_valid(self):
        p,b,cal=self.predictions()
        m,_,eq,_=replay(p,b,cal,config(),1.01)
        self.assertEqual(m['trades'],0)
        self.assertEqual(m['net_pnl_usd'],0)
        self.assertTrue((eq.equity==1000).all())

    def test_stop_executes_later_at_market_not_ideal_stop(self):
        p,b,cal=self.predictions()
        p=p.iloc[:1].copy()
        s=p.iloc[0]
        # All modifications here are artificial software fixtures only.
        shock=(b.symbol==s.symbol)&(b.timestamp==s.entry_time)
        b.loc[shock,'low']=50.
        next_after_trigger=s.entry_time+pd.Timedelta(minutes=2)
        b.loc[(b.symbol==s.symbol)&(b.timestamp==next_after_trigger),'open']=70.
        _,trades,_,_=replay(p,b,cal,config(),.5)
        self.assertEqual(trades.iloc[0].reason,'closed_bar_loss_trigger')
        self.assertEqual(trades.iloc[0].exit_time,next_after_trigger)
        self.assertLess(trades.iloc[0].pnl_usd,-.2)


class ClientAndMetricsTests(unittest.TestCase):
    def test_market_get_fixed_host_method_and_redaction(self):
        cfg=dict(mode='alpaca_paper',base_url='https://paper-api.alpaca.markets',key_id='TEST_KEY',secret='TEST_SECRET')
        with tempfile.TemporaryDirectory() as d:
            path=Path(d,'paper.local.json'); path.write_text(json.dumps(cfg))
            client=MarketGET(path)
            with patch('research.predictive.data.http.client.HTTPSConnection') as conn:
                conn.return_value.getresponse.return_value.status=403
                with self.assertRaises(ResearchError) as caught:
                    client.get_bars(dict(timeframe='1Min',feed='iex'))
                self.assertNotIn('TEST_SECRET',str(caught.exception))
                self.assertNotIn('TEST_KEY',repr(client))
                self.assertEqual(conn.call_args.args[0],HOST)
                self.assertEqual(conn.return_value.request.call_args.args[0],'GET')

    def test_invalid_contract_stops_before_network(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d,'paper.local.json')
            path.write_text(json.dumps(dict(mode='live',base_url='https://api.alpaca.markets',key_id='X',secret='Y')))
            with patch('research.predictive.data.http.client.HTTPSConnection') as conn:
                with self.assertRaises(ResearchError): MarketGET(path)
                conn.assert_not_called()

    def test_metrics_and_session_blocks(self):
        y=np.array([0,1,0,1]); p=np.array([.1,.9,.2,.8])
        m=probability_metrics(y,p,['a','a','b','b'])
        self.assertAlmostEqual(m['brier'],.025)
        diff=session_bootstrap_difference(y,p,np.full(4,.5),['a','a','b','b'],1,50)
        self.assertEqual(diff['sessions'],2)
        self.assertLess(diff['ci95'][1],0)

    def test_risk_config_gate(self):
        cfg=config()
        self.assertEqual(validate_config(cfg),cfg)
        cfg['simulation']['entry_usd']=11
        with self.assertRaises(ResearchError): validate_config(cfg)


class ArtifactInferenceTests(unittest.TestCase):
    def model_fixture(self):
        b,cal,m=fixture(100)
        f=labeled(b,config())
        f['net_positive']=(np.arange(len(f))%3==0).astype(int)
        f['up_5m']=(np.arange(len(f))%2==0).astype(int)
        model=calibrate(fit_family(f.iloc[:100],'logistic',{'C':.1},config()),f.iloc[100:170],config())
        return b,cal,m,model

    def test_serialization_reloads_scaler_model_contract(self):
        import joblib
        from research.predictive.common import save_json,sha,versions,VERSION
        from research.predictive.experiment import load_run,source_hashes
        b,_,_,model=self.model_fixture()
        with tempfile.TemporaryDirectory() as d:
            run=Path(d)
            c=contract(config())
            joblib.dump(dict(models={'logistic':model},contract=c),run/'bundle.joblib')
            frozen=dict(version=VERSION,config=config(),feature_contract=c,
                        bundle_sha256=sha(run/'bundle.joblib'),versions=versions(),source_hashes=source_hashes())
            save_json(run/'frozen.json',frozen)
            _,loaded=load_run(run)
            np.testing.assert_array_equal(loaded['logistic']['scaler'].mean_,model['scaler'].mean_)
            with (run/'bundle.joblib').open('ab') as f: f.write(b'tamper')
            with self.assertRaisesRegex(ResearchError,'hash mismatch'): load_run(run)

    def test_inference_is_asof_causal_and_has_no_future_labels(self):
        from research.predictive.experiment import predict
        b,_,m,model=self.model_fixture()
        fixture_cfg=config()
        fixture_cfg['universe']=m['universe']
        frozen=dict(config=fixture_cfg,eligible_symbols=['AAPL','MSFT'],champion='logistic',
                    bundle_sha256='SOFTWARE_FIXTURE',thresholds={'logistic':.6})
        asof='2026-03-02T15:16:01Z'
        with tempfile.TemporaryDirectory() as d:
            with patch('research.predictive.experiment.load_run',return_value=(frozen,{'logistic':model})), patch('research.predictive.experiment.load_dataset',return_value=(b,m)):
                a=predict('unused','unused',asof,Path(d,'a.csv'))
                b.loc[b.timestamp>pd.Timestamp(asof),['open','high','low','close','vwap']]*=100
                z=predict('unused','unused',asof,Path(d,'z.csv'))
                np.testing.assert_array_equal(a.p_net,z.p_net)
                self.assertTrue(a.future_observed_value.isna().all())
                self.assertNotIn('net_return',a.columns)
                self.assertNotIn('net_positive',a.columns)
                self.assertNotIn('SPY',a.symbol.tolist())
                with self.assertRaisesRegex(ResearchError,'No fresh'):
                    predict('unused','unused','2026-03-03T01:00:00Z',Path(d,'stale.csv'))

    def test_loss_and_horizon_labels_match_single_trade(self):
        b,cal,_=fixture()
        p=labeled(b,config())
        p=p[p.symbol=='AAPL'].iloc[:1].copy()
        expected=p.iloc[0].net_return
        p['p_net']=.9
        p['expected_net']=.01
        _,trades,_,_=replay(p,b,cal,config(),.5)
        self.assertAlmostEqual(trades.iloc[0].net_return,expected,places=12)


if __name__=='__main__':
    unittest.main()