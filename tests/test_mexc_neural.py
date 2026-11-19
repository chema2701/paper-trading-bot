"""Crypto neural pipeline: targets with costs, temporal splits, sealed test, references, registry, backfill."""
import json
import math
import random
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from mexc import backfill, neural
from mexc.public import PublicClient

T0 = int(datetime(2026, 10, 20, tzinfo=timezone.utc).timestamp() // 60 * 60_000)


def write_bars(root, market, source, symbol, n, seed=1, start=T0, gap_at=None):
    rnd = random.Random(seed)
    price, rows = 100.0, []
    for i in range(n):
        if gap_at and i == gap_at:
            continue
        o = price
        price *= math.exp(rnd.gauss(0, 0.002))
        rows.append(dict(open_time=start + i * 60_000, open=o, high=max(o, price) * 1.0005, low=min(o, price) * 0.9995,
                         close=price, volume=1 + rnd.random()))
    folder = Path(root) / market / source / symbol
    folder.mkdir(parents=True, exist_ok=True)
    (folder / '2026-10-20.jsonl').write_text('\n'.join(json.dumps(r) for r in rows) + '\n', encoding='utf-8')
    return rows


class NeuralTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_targets_include_costs_and_use_next_open(self):
        bars = [dict(open_time=T0 + i * 60_000, open=100.0, high=100.0, low=100.0, close=100.0, volume=1.0) for i in range(80)]
        bars[61 + neural.H]['open'] = 100.0 * (1 + neural.COST / 2)          # below costs: not positive
        rows = neural.rows_for(bars, [], 'spot', 'X')
        self.assertTrue(rows)
        row = next(r for r in rows if r['open_time'] == T0 + 60 * 60_000)
        self.assertEqual(row['long_net'], 0)
        bars[61 + neural.H]['open'] = 100.0 * (1 + neural.COST * 2)
        row = next(r for r in neural.rows_for(bars, [], 'spot', 'X') if r['open_time'] == T0 + 60 * 60_000)
        self.assertEqual(row['long_net'], 1)

    def test_gaps_reset_warmup_and_futures_need_known_funding(self):
        bars = write_bars(self.root, 'futures', 'backfill', 'BTC_USDT', 300, gap_at=150)
        rows = neural.rows_for(bars, [], 'futures', 'BTC_USDT')
        self.assertEqual(rows, [], 'No funding known: rows are dropped, never invented')
        rows = neural.rows_for(bars, [(T0, 0.0001)], 'futures', 'BTC_USDT')
        times = {r['open_time'] for r in rows}
        for t in range(150, 150 + neural.WARMUP):
            self.assertNotIn(T0 + t * 60_000, times, 'Warm-up restarts after a gap')
        self.assertTrue(all('short_net' in r and r['funding_last'] == 0.0001 for r in rows))

    def test_split_is_chronological_with_embargo_and_sealed_test(self):
        bars = write_bars(self.root, 'spot', 'bars', 'BTCUSDT', 3000)
        rows = neural.rows_for(bars, [], 'spot', 'BTCUSDT')
        tr, va, te, cuts = neural.split(rows)
        self.assertLess(max(r['open_time'] for r in tr) + (neural.H + 1) * 60_000, min(r['open_time'] for r in va) + 1)
        self.assertLess(max(r['open_time'] for r in va), min(r['open_time'] for r in te))
        report = neural.train(self.root, self.root / 'models', 'spot', ['BTCUSDT'], min_train=10_000, min_days=1)
        self.assertEqual(report['status'], 'datos_insuficientes')
        self.assertTrue(report['missing'])
        self.assertNotIn('results', report)
        self.assertIn('sha256', report['test_sealed'])

    def test_candidate_compared_with_references_registered_and_never_decides(self):
        write_bars(self.root, 'futures', 'backfill', 'BTC_USDT', 4000, seed=3)
        write_bars(self.root, 'futures', 'bars', 'BTC_USDT', 200, seed=4, start=T0 + 4000 * 60_000)
        funding = self.root / 'futures' / 'funding'
        funding.mkdir(parents=True)
        (funding / 'BTC_USDT.jsonl').write_text('\n'.join(json.dumps(dict(settle_ms=T0 - 8 * 3600_000 + k * 8 * 3600_000, rate='0.0001'))
                                                          for k in range(6)) + '\n', encoding='utf-8')
        report = neural.train(self.root, self.root / 'models', 'futures', ['BTC_USDT'], min_train=1000, min_days=1)
        self.assertEqual(report['status'], 'candidato_entrenado')
        self.assertFalse(report['decides'])
        self.assertEqual(report['active_policy'], 'mexc-rules-v1')
        self.assertEqual(report['provenance']['BTC_USDT']['backfill'], 4000)
        for target in ('long_net', 'short_net'):
            scores = report['results'][target]['validation']
            self.assertEqual(set(scores), {'prior', 'logistic', 'mlp'})
            self.assertIn('mlp_beats_references', report['results'][target])
        folder = self.root / 'models' / 'futures' / report['version']
        self.assertTrue((folder / 'long_net.joblib').exists() and (folder / 'manifest.json').exists())
        status = neural.status(self.root, self.root / 'models', 'futures', ['BTC_USDT'])
        self.assertFalse(status['model_decides'])
        self.assertEqual(status['candidate']['version'], report['version'])
        self.assertIn('Pendiente', status['candidate']['promotion'])

    def test_spot_status_explains_missing_history(self):
        status = neural.status(self.root, self.root / 'models', 'spot', ['BTCUSDT'])
        self.assertTrue(any('500 barras' in n for n in status['needs']))
        self.assertTrue(any('Barras disponibles 0' in n for n in status['needs']))

    def test_neural_module_never_imports_the_stock_model(self):
        probe = subprocess.run([sys.executable, '-B', '-c', 'import sys, mexc.neural, mexc.backfill, mexc.service; '
                                'print(sorted(m for m in sys.modules if m.split(".")[0] in {"research","neural_view","observation","integrated","multiasset"}))'],
                               cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=60)
        self.assertEqual(probe.stdout.strip(), '[]', probe.stderr)


class FakeKlines:
    def __init__(self, now_s):
        self.now_s, self.calls = now_s, []

    def __call__(self, url, timeout):
        self.calls.append(url)
        import urllib.parse
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        if '/funding_rate/history' in url:
            data = dict(resultList=[dict(settleTime=(self.now_s - k * 28800) * 1000, fundingRate=0.0001, collectCycle=8) for k in range(5)])
            return 200, json.dumps(dict(success=True, code=0, data=data)).encode()
        start, end = int(q['start']), int(q['end'])
        times = list(range(start, end + 1, 60))
        data = dict(time=times, open=[1.0] * len(times), high=[1.0] * len(times), low=[1.0] * len(times), close=[1.0] * len(times),
                    vol=[1.0] * len(times))
        return 200, json.dumps(dict(success=True, code=0, data=data)).encode()


class BackfillTests(unittest.TestCase):
    def test_paginates_dedupes_and_records_provenance(self):
        with tempfile.TemporaryDirectory() as d:
            now = datetime(2026, 11, 19, 12, 0, 30, tzinfo=timezone.utc)
            fake = FakeKlines(int(now.timestamp()))
            client = PublicClient(fake, min_interval=0, sleep=lambda s: None)
            first = backfill.futures(client, d, 'BTC_USDT', 2, now=now, pause=0)
            self.assertEqual(first['total_bars'], 2 * 1440 + 1)
            self.assertEqual(first['gaps'], 0)
            self.assertEqual(first['requests'], math.ceil((2 * 1440 + 1) / 2000))
            self.assertEqual(first['funding_added'], 5)
            again = backfill.futures(client, d, 'BTC_USDT', 2, now=now, pause=0)
            self.assertEqual((again['added'], again['funding_added']), (0, 0), 'Nothing rewritten or duplicated')
            manifest = json.loads((Path(d) / 'futures/backfill/BTC_USDT/manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(len(manifest['runs']), 2)
            self.assertTrue(all(len(h) == 64 for h in manifest['files'].values()))
            self.assertTrue(all('/private/' not in u and 'api.mexc.com' in u for u in fake.calls))

    def test_spot_backfill_is_refused_with_reason(self):
        with self.assertRaisesRegex(SystemExit, '500 barras'):
            backfill.main(['--market', 'spot', '--symbols', 'BTCUSDT'])


if __name__ == '__main__':
    unittest.main()
