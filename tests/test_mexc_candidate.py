"""Calibrated candidate: reuse of verified base weights, temporal calibration/selection, single sealed test, loader."""
import json
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mexc import candidate, forecast, neural
from test_mexc_neural import T0, write_bars


def make_base(root, n=5000):
    write_bars(root, 'futures', 'backfill', 'BTC_USDT', n, seed=3)
    write_bars(root, 'futures', 'backfill', 'SOL_USDT', n, seed=5)
    funding = Path(root) / 'futures' / 'funding'
    funding.mkdir(parents=True, exist_ok=True)
    for symbol in ('BTC_USDT', 'SOL_USDT'):
        (funding / f'{symbol}.jsonl').write_text('\n'.join(json.dumps(dict(settle_ms=T0 - 8 * 3600_000 + k * 8 * 3600_000, rate='0.0001'))
                                                           for k in range(30)) + '\n', encoding='utf-8')
    return neural.train(root, Path(root) / 'models', 'futures', ['BTC_USDT', 'SOL_USDT'], min_train=1000, min_days=1,
                        now=datetime(2026, 11, 19, 15, tzinfo=timezone.utc))


class CandidateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.base = make_base(cls.root)
        cls.manifest = candidate.build(cls.root, cls.root / 'models', 'futures', cls.base['version'],
                                       now=datetime(2026, 11, 19, 16, tzinfo=timezone.utc))
        cls.folder = cls.root / 'models' / 'futures' / cls.manifest['version']

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_reuses_verified_base_and_reproduces_dataset(self):
        sel = json.loads((self.folder / 'selection.json').read_text(encoding='utf-8'))
        self.assertTrue(all(sel['dataset_checks'].values()))
        self.assertTrue(all(sel['base_weights_reproduce_validation'].values()), 'Same weights and same features as the base')
        base_dir = self.root / 'models' / 'futures' / self.base['version']
        for target in ('long_net', 'short_net'):
            self.assertEqual((self.folder / f'{target}.joblib').read_bytes(), (base_dir / f'{target}.joblib').read_bytes())

    def test_temporal_order_and_frozen_selection_before_sealed_test(self):
        sel = json.loads((self.folder / 'selection.json').read_text(encoding='utf-8'))
        self.assertGreater(sel['selection_split']['starts'], self.base['cuts']['validation_start'])
        self.assertLess(sel['selection_split']['starts'], self.base['cuts']['validation_end'])
        sealed = json.loads((self.folder / 'sealed-test.json').read_text(encoding='utf-8'))
        self.assertEqual(sealed['selection_sha256'], self.manifest['selection_sha256'])
        self.assertTrue(sealed['evaluated_once'])
        self.assertEqual(sealed['rows'], self.base['test_sealed']['rows'])
        self.assertEqual(self.manifest['status'], 'evaluado_prueba_sellada')
        self.assertFalse(self.manifest['validated'])
        for target in ('long_net', 'short_net'):
            self.assertEqual(set(sealed['results'][target]['metrics']), {'prior', 'logistic', 'logistic_calibrated', 'mlp_raw', 'mlp_calibrated'})
            th = self.manifest['thresholds'][target]
            self.assertTrue(th is None or th in candidate.THRESHOLDS)

    def test_sealed_test_is_never_evaluated_twice(self):
        with self.assertRaises(SystemExit):
            candidate.evaluate_sealed(self.folder, [], {}, {}, {}, {}, neural.contract('futures'), self.manifest['selection_sha256'])

    def test_changed_source_data_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(self.root / 'futures', Path(d) / 'futures')
            path = Path(d) / 'futures' / 'backfill' / 'BTC_USDT' / '2026-10-20.jsonl'
            lines = path.read_text(encoding='utf-8').splitlines()
            path.write_text('\n'.join(lines[:-10]) + '\n', encoding='utf-8')
            shutil.copytree(self.root / 'models' / 'futures' / self.base['version'], Path(d) / 'models' / 'futures' / self.base['version'])
            with self.assertRaises(SystemExit):
                candidate.build(d, Path(d) / 'models', 'futures', self.base['version'])

    def test_loader_verifies_hashes_and_predicts_calibrated_probabilities(self):
        decider = forecast.NeuralDecider(self.root / 'models', 'futures', self.manifest['version'])
        bars, funding, _ = neural.load(self.root, 'futures', 'BTC_USDT')
        last = bars[-1]['open_time']
        now = datetime.fromtimestamp(last / 1000 + 70, timezone.utc)
        f, reason = decider.predict('BTC_USDT', bars, funding, now)
        self.assertIsNone(reason)
        self.assertEqual(f['bar_open_time'], last)
        self.assertEqual(set(f['probabilities']), {'long_net', 'short_net'})
        self.assertTrue(all(0 < p < 1 for p in f['probabilities'].values()))
        self.assertEqual(set(f['inputs']['features']), set(neural.FUTURES_FEATURES))
        late = now + timedelta(seconds=forecast.EXPIRY_SECONDS + 60)
        self.assertIsNone(decider.predict('BTC_USDT', bars, funding, late)[0])
        self.assertIn('no estaba en el entrenamiento', decider.predict('XRP_USDT', bars, funding, now)[1])
        self.assertIn('Financiación', decider.predict('BTC_USDT', bars, [], now)[1])
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(self.folder, Path(d) / 'futures' / self.manifest['version'])
            weights = Path(d) / 'futures' / self.manifest['version'] / 'long_net.joblib'
            weights.write_bytes(weights.read_bytes() + b'x')
            with self.assertRaises(forecast.ModelLoadError):
                forecast.NeuralDecider(d, 'futures', self.manifest['version'])

    def test_decision_rule_never_invents_a_side(self):
        th = dict(long_net=0.4, short_net=None)
        self.assertEqual(candidate.decide(dict(long_net=0.41, short_net=0.9), th, True), 'long')
        self.assertIsNone(candidate.decide(dict(long_net=0.39, short_net=0.9), th, True), 'Null threshold: side never opens')
        self.assertIsNone(candidate.decide(dict(long_net=0.5), dict(long_net=None, short_net=None), True))
        self.assertIsNone(candidate.decide(dict(long_net=0.2, short_net=0.6), dict(long_net=0.4, short_net=0.5), False))


if __name__ == '__main__':
    unittest.main()
