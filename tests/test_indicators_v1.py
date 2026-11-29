"""Complementary indicators (backtests/indicadores_v1) and their browser twin (integrated/static/terminal.js).

Checks: hand-computed values, an independent pandas formulation of Wilder smoothing, gaps and insufficient data,
Python == browser, the evaluation's policy features == mexc.policy.features, and the cost accounting of one trade.
Read-only: no server, no exchange, no state files.
"""
import json
import math
import random
import shutil
import subprocess
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'backtests' / 'indicadores_v1'))
import indicators as ind  # noqa: E402
import evaluate as ev  # noqa: E402
from mexc import policy  # noqa: E402

try:
    import pandas as pd
except ImportError:          # pragma: no cover
    pd = None


def series(n, seed=1, gap_at=None):
    rnd, p, out, t = random.Random(seed), 100.0, [], 1_700_000_000_000
    for i in range(n):
        if gap_at is not None and i == gap_at:
            t += 3 * 60_000
        o = p
        p = max(1.0, p * (1 + rnd.gauss(0, 0.003)))
        out.append(dict(open_time=t, open=o, high=max(o, p) * (1 + abs(rnd.gauss(0, .001))), low=min(o, p) * (1 - abs(rnd.gauss(0, .001))),
                        close=p, volume=rnd.uniform(1, 10)))
        t += 60_000
    return out


class Hand(unittest.TestCase):
    def test_atr_by_hand(self):
        h, lo, c = [10, 11, 12, 11], [9, 10, 10, 9], [9.5, 10.5, 11, 10]
        a = ind.atr(h, lo, c, 2)                 # TR = 1.5, 2, 2 -> ATR[2] = 1.75, ATR[3] = (1.75 + 2) / 2
        self.assertEqual(a[:2], [None, None])
        self.assertAlmostEqual(a[2], 1.75)
        self.assertAlmostEqual(a[3], 1.875)

    def test_adx_pure_uptrend_is_100(self):
        n = 40
        h = [100 + i for i in range(n)]
        lo = [99 + i for i in range(n)]
        c = [99.5 + i for i in range(n)]
        a, p, q = ind.adx(h, lo, c, 14)
        self.assertIsNone(a[26])
        self.assertAlmostEqual(a[27], 100.0)
        self.assertAlmostEqual(q[30], 0.0)
        self.assertGreater(p[30], 0)

    def test_rvol_and_insufficient(self):
        self.assertEqual(ind.rvol([5] * 25, 20)[20:], [1.0] * 5)
        self.assertAlmostEqual(ind.rvol([5] * 20 + [15], 20)[20], 3.0)
        self.assertEqual(ind.rvol([0] * 21, 20)[20], None)          # no reference volume: no value
        self.assertTrue(all(v is None for v in ind.atr([1] * 14, [1] * 14, [1] * 14, 14)))
        self.assertTrue(all(v is None for v in ind.adx([1] * 27, [1] * 27, [1] * 27, 14)[0]))
        self.assertTrue(all(v is None for v in ind.rsi([1] * 14, 14)))

    def test_gap_restarts_warmup(self):
        bars = series(120, gap_at=60)
        s = ind.all_series(bars)
        self.assertIsNone(s['atr'][60 + 13])
        self.assertIsNotNone(s['atr'][60 + 14])
        self.assertIsNone(s['adx'][60 + 26])
        self.assertIsNotNone(s['adx'][60 + 27])
        self.assertIsNone(s['rvol'][60 + 19])
        self.assertIsNotNone(s['rsi'][60 + 14])
        whole = ind.atr([b['high'] for b in bars[60:]], [b['low'] for b in bars[60:]], [b['close'] for b in bars[60:]], 14)
        self.assertAlmostEqual(s['atr'][119], whole[-1])             # after the gap only post-gap bars are used


@unittest.skipIf(pd is None, 'pandas no disponible')
class PandasReference(unittest.TestCase):
    """Wilder smoothing written independently with pandas ewm(alpha=1/n, adjust=False) seeded with the simple mean."""

    def setUp(self):
        b = series(300, seed=5)
        self.h, self.l, self.c = (np.array([x[k] for x in b]) for k in ('high', 'low', 'close'))
        prev = np.concatenate([[np.nan], self.c[:-1]])
        self.tr = np.nanmax(np.vstack([self.h - self.l, np.abs(self.h - prev), np.abs(self.l - prev)]), axis=0)

    @staticmethod
    def wilder(x, n, start):
        seed = np.mean(x[start - n + 1:start + 1])
        s = pd.Series(np.concatenate([[seed], x[start + 1:]])).ewm(alpha=1 / n, adjust=False).mean().to_numpy()
        return np.concatenate([np.full(start, np.nan), s])

    def test_atr(self):
        ref = self.wilder(self.tr, 14, 14)
        got = ind.atr(list(self.h), list(self.l), list(self.c), 14)
        for i in range(14, 300):
            self.assertTrue(math.isclose(got[i], ref[i], rel_tol=1e-10), i)

    def test_adx(self):
        up, dn = np.diff(self.h, prepend=np.nan), -np.diff(self.l, prepend=np.nan)
        pdm = np.where((up > dn) & (up > 0), up, 0.0)
        mdm = np.where((dn > up) & (dn > 0), dn, 0.0)
        str_, sp, sm = (self.wilder(np.nan_to_num(x), 14, 14) for x in (self.tr, pdm, mdm))
        pdi, mdi = 100 * sp / str_, 100 * sm / str_
        dx = 100 * np.abs(pdi - mdi) / (pdi + mdi)
        ref = self.wilder(dx, 14, 27)
        a, p, q = ind.adx(list(self.h), list(self.l), list(self.c), 14)
        for i in range(27, 300):
            self.assertTrue(math.isclose(a[i], ref[i], rel_tol=1e-9), i)
            self.assertTrue(math.isclose(p[i], pdi[i], rel_tol=1e-9), i)


@unittest.skipUnless(shutil.which('node'), 'node no disponible')
class BrowserParity(unittest.TestCase):
    def test_python_equals_browser(self):
        bars = series(200, seed=9, gap_at=120)
        js = r"""
const fs=require('fs'),vm=require('vm');const sb={console};sb.globalThis=sb;vm.createContext(sb);
vm.runInContext(fs.readFileSync('integrated/static/terminal.js','utf8'),sb);
const d=JSON.parse(fs.readFileSync(0,'utf8')),C=sb.PaperAnalysis._calc;
const cs=d.map(b=>({t:b.open_time,o:b.open,h:b.high,l:b.low,c:b.close,v:b.volume,x:0}));
const r=C.compute(cs,{oneMinute:true,forming:-1,stepMs:60000});
process.stdout.write(JSON.stringify({atr:r.atr,adx:r.adx,pdi:r.pdi,mdi:r.mdi,rvol:r.rvol,rsi:r.rsi,gaps:r.gaps}));"""
        out = json.loads(subprocess.run(['node', '-e', js], input=json.dumps(bars), capture_output=True, text=True, cwd=ROOT, check=True).stdout)
        py = ind.all_series(bars)
        self.assertEqual(out['gaps'], 1)
        for k_js, k_py in (('atr', 'atr'), ('adx', 'adx'), ('pdi', 'plus_di'), ('mdi', 'minus_di'), ('rvol', 'rvol'), ('rsi', 'rsi')):
            for i, (a, b) in enumerate(zip(out[k_js], py[k_py])):
                if b is None:
                    self.assertIsNone(a, (k_js, i))
                else:
                    self.assertTrue(math.isclose(a, b, rel_tol=1e-9), (k_js, i, a, b))


class EvaluationMatchesPolicy(unittest.TestCase):
    def test_features_equal_policy(self):
        bars = series(260, seed=3, gap_at=150)
        F = ev.features(bars)
        checked = 0
        for i in range(len(bars)):
            now = datetime.fromtimestamp((bars[i]['open_time'] + 60_000) / 1000, timezone.utc)
            f, problem = policy.features(bars[:i + 1], now)
            if problem:
                self.assertTrue(math.isnan(F['e50'][i]), i)
                continue
            self.assertTrue(math.isclose(F['e20'][i], float(f['ema_fast']), rel_tol=1e-9), i)
            self.assertTrue(math.isclose(F['e50'][i], float(f['ema_slow']), rel_tol=1e-9), i)
            self.assertTrue(math.isclose(F['ret15'][i], float(f['ret']), rel_tol=1e-9, abs_tol=1e-12), i)
            self.assertTrue(math.isclose(F['rng'][i], float(f['range']), rel_tol=1e-9), i)
            checked += 1
        self.assertGreater(checked, 120)

    def test_trade_costs_and_take_profit(self):
        n, t0 = 30, 1_700_000_000_000
        t = np.array([t0 + i * 60_000 for i in range(n)])
        o = np.full(n, 100.0)
        h, lo, c = o.copy(), o.copy(), o.copy()
        h[3] = 105.0                                        # take (4 %) reached inside bar 3
        F = dict(t=t, o=o, h=h, l=lo, c=c, e20=np.full(n, 99.0), e50=np.full(n, 98.0), ret15=np.full(n, .001), ret5=np.full(n, .001),
                 rng=np.full(n, .001), atr=np.full(n, np.nan), adx=np.full(n, np.nan), rvol=np.full(n, np.nan), rsi=np.full(n, np.nan))
        trades = ev.simulate('X', F, t0, t0 + n * 60_000, {}, 0.0002, {}, allow_short=False)
        tr = trades[0]
        entry = 100 * 1.0002
        take = entry * 1.04
        exit_px = take * (1 - 0.0002)
        expected = (exit_px / entry - 1) - ev.FEE - ev.FEE * exit_px / entry
        self.assertEqual(tr['reason'], 'objetivo')
        self.assertEqual(tr['t_in'], t0 + 60_000)
        self.assertAlmostEqual(tr['ret'], expected, places=12)


if __name__ == '__main__':
    unittest.main()
