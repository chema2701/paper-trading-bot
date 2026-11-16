"""One small, explicitly synthetic batch; reuse it across validation tests."""
import json
import tempfile
import unittest
from pathlib import Path

from broker.alpaca_paper import PaperError
from integrated.learning import BatchRegistry,sha,save
from integrated.recovery import demonstrate,restore_data

RUN=Path(__file__).resolve().parents[1]/'research/experiments/v1-iex-20261108'


class BatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import numpy as np
        import pandas as pd
        from integrated.learning import STAGES
        from research.predictive.features import FEATURES
        cls.temp=tempfile.TemporaryDirectory();cls.root=Path(cls.temp.name)
        cls.registry=BatchRegistry(cls.root,RUN)
        rng=np.random.default_rng(123);rows=[]
        for j,stage in enumerate(STAGES):
            for i in range(160):
                values=rng.normal(size=len(FEATURES));label=int(values[0]>0)
                at=pd.Timestamp('2026-01-05T15:00:00Z')+pd.Timedelta(days=j*5+i//80,minutes=i%80)
                rows.append(dict(zip(FEATURES,values))|dict(stage=stage,symbol='AAPL',signal_time=at.isoformat(),
                    target_observed_time=(at+pd.Timedelta(minutes=7)).isoformat(),session=at.date().isoformat(),
                    up_5m=label,net_positive=label,net_return=.003 if label else -.003))
        cls.frame=pd.DataFrame(rows);cls.csv=cls.root/'eligible.csv';cls.frame.to_csv(cls.csv,index=False)
        receipt=cls.root/'source.txt';receipt.write_text('software_test_fixture; deterministic generated features; no historical test',encoding='utf-8')
        frozen=json.loads((RUN/'frozen.json').read_text(encoding='utf-8'))
        cls.manifest=dict(version='batch-synthetic-once',source_kind='synthetic_fixture',csv=cls.csv.name,
            csv_sha256=sha(cls.csv),feature_contract_sha256=frozen['feature_contract']['sha256'],
            source_receipts=[dict(path=receipt.name,sha256=sha(receipt))])
        cls.manifestfile=cls.root/'eligible.json';save(cls.manifestfile,cls.manifest)
        cls.report=cls.registry.train(cls.manifestfile)

    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()

    def invalid(self,change):
        import pandas as pd
        with tempfile.TemporaryDirectory(dir=self.root) as td:
            folder=Path(td);f=self.frame.copy();change(f)
            f.to_csv(folder/'eligible.csv',index=False)
            (folder/'source.txt').write_bytes((self.root/'source.txt').read_bytes())
            manifest=dict(self.manifest,csv_sha256=sha(folder/'eligible.csv'),version='batch-invalid')
            save(folder/'eligible.json',manifest)
            with self.assertRaises(PaperError):BatchRegistry(folder,RUN).train(folder/'eligible.json')

    def test_temporal_calibrated_report_reuses_prior_and_frozen(self):
        r=self.report
        self.assertTrue(r['synthetic']);self.assertFalse(r['used_historical_test']);self.assertFalse(r['used_prospective_window'])
        self.assertIn('training_prior',r['references']);self.assertIn('frozen_model',r['references'])
        self.assertEqual(r['metrics']['net_positive']['samples'],160)
        self.assertFalse(r['trading_policy_promoted'])
        self.assertEqual(self.registry.state()['active_model'],'frozen')

    def test_no_retraining_same_version(self):
        with self.assertRaises(PaperError):self.registry.train(self.manifestfile)

    def test_synthetic_never_promoted(self):
        with self.assertRaises(PaperError):self.registry.promote('batch-synthetic-once')

    def test_manual_frozen_rollback_preserves_history(self):
        self.registry.promote('frozen');self.registry.rollback()
        self.assertEqual(self.registry.state()['active_model'],'frozen')

    def test_consulted_test_prohibited(self):
        def change(f):f.loc[0,'target_observed_time']='2026-10-07T15:07:00Z';f.loc[0,'signal_time']='2026-10-07T15:00:00Z'
        self.invalid(change)

    def test_current_prospective_window_prohibited(self):
        def change(f):f.loc[0,'target_observed_time']='2026-11-16T15:07:00Z';f.loc[0,'signal_time']='2026-11-16T15:00:00Z'
        self.invalid(change)

    def test_overlap_duplicates_and_missing_data_rejected(self):
        self.invalid(lambda f:f.__setitem__('target_observed_time',f['signal_time']))
        self.invalid(lambda f:f.__setitem__('stage','test'))


class RehearsalTests(unittest.TestCase):
    def test_e2e_partial_protection_exit_restart_backup_restore(self):
        with tempfile.TemporaryDirectory() as td:
            report=demonstrate(Path(td)/'demo')
            self.assertEqual(report['external_orders'],0);self.assertEqual(report['external_requests'],0)
            self.assertEqual(report['entry_posts'],1);self.assertEqual(report['exit_patches'],1)
            self.assertEqual(report['fills'],3);self.assertFalse(report['active_after_restart'])
            self.assertFalse(report['restore']['balances_or_fills_changed'])
            with self.assertRaises(PaperError):demonstrate(Path(td)/'demo')


if __name__=='__main__':unittest.main()
