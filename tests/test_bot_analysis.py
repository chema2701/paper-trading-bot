"""The EMA 20/50 drawn in «Análisis del bot» must equal the values the rule policy computes (mexc.policy.features).

Runs the browser code (integrated/static/terminal.js, PaperAnalysis._calc.botEma) with Node on synthetic 1-minute bars
and compares every reproducible point with mexc.policy.features evaluated on the same bars. Read-only: no server,
no exchange, no state files.
"""
import json
import math
import random
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from mexc import chart, policy

ROOT = Path(__file__).resolve().parent.parent


def bars(n, gap_at=None, seed=7):
    rnd, price, out, t = random.Random(seed), 100.0, [], 1_700_000_000_000
    for i in range(n):
        if gap_at is not None and i == gap_at:
            t += 7 * 60_000
        o = price
        price = max(1.0, price * (1 + rnd.gauss(0, 0.002)))
        out.append(dict(open_time=t, open=o, high=max(o, price) * 1.001, low=min(o, price) * 0.999, close=round(price, 6), volume=1))
        t += 60_000
    return out


@unittest.skipUnless(shutil.which('node'), 'node no disponible')
class BotEmaMatchesPolicy(unittest.TestCase):
    def js(self, rows):
        payload = json.dumps(dict(closes=[r['close'] for r in rows], times=[r['open_time'] for r in rows]))
        out = subprocess.run(['node', 'tests/test_bot_analysis.js', '--bot-ema'], input=payload, capture_output=True, text=True, cwd=ROOT, check=True)
        return json.loads(out.stdout)

    def check(self, rows):
        js, compared = self.js(rows), 0
        for i in range(len(rows)):
            now = datetime.fromtimestamp((rows[i]['open_time'] + 60_000) / 1000, timezone.utc)
            f, problem = policy.features(rows[:i + 1], now)
            for key, name in (('ema_fast', 'ema20'), ('ema_slow', 'ema50')):
                value = js[name][i]
                if value is None:
                    continue           # the panel shows «Datos insuficientes» instead of a value it cannot reproduce
                self.assertIsNone(problem, f'el panel dibuja un valor donde el bot no tiene: barra {i}')
                self.assertTrue(math.isclose(value, float(f[key]), rel_tol=1e-9), f'{name} barra {i}: {value} vs {f[key]}')
                compared += 1
        return compared

    def test_contiguous(self):
        self.assertGreater(self.check(bars(240)), 200)

    def test_gap_restarts_the_run(self):
        rows = bars(240, gap_at=120)
        js = self.js(rows)
        self.assertTrue(all(v is None for v in js['ema20'][120:120 + policy.WARMUP - 1]))
        self.assertIsNotNone(js['ema20'][120 + policy.WARMUP - 1])
        self.assertGreater(self.check(rows), 150)

    def test_parameters_are_the_policy(self):
        self.assertEqual((policy.EMA_FAST, policy.EMA_SLOW, policy.WARMUP), (20, 50, 60))
        src = (ROOT / 'integrated/static/terminal.js').read_text(encoding='utf-8')
        self.assertIn('const RULES={fast:20,slow:50,warmup:60,window:100,barMs:60000}', src)


class ServerSeriesMatchesPolicy(unittest.TestCase):
    """mexc/chart.py bot_ema / build(): the server-side values shown in the panel are policy.features at each candle's last live bar."""

    def write(self, folder, rows):
        folder.mkdir(parents=True, exist_ok=True)
        by_day = {}
        for r in rows:
            by_day.setdefault(datetime.fromtimestamp(r['open_time'] / 1000, timezone.utc).date().isoformat(), []).append(json.dumps(r))
        for day, lines in by_day.items():
            (folder / f'{day}.jsonl').write_text('\n'.join(lines) + '\n', encoding='utf-8')

    def expected(self, live, t):
        upto = [b for b in live if b['open_time'] <= t]
        f, problem = policy.features(upto, datetime.fromtimestamp((t + 60_000) / 1000, timezone.utc))
        return None if problem else (float(f['ema_fast']), float(f['ema_slow']))

    def test_function_matches_features(self):
        rows = bars(300, gap_at=170)
        got, compared = chart.bot_ema(rows, [r['open_time'] for r in rows]), 0
        for i, value in enumerate(got):
            if value is None:
                continue
            exp = self.expected(rows, rows[i]['open_time'])
            self.assertIsNotNone(exp)
            self.assertTrue(math.isclose(value[0], exp[0], rel_tol=1e-12) and math.isclose(value[1], exp[1], rel_tol=1e-12), i)
            compared += 1
        self.assertEqual(compared, 142)                 # 99..169 before the gap and 229..299 after the warm-up
        self.assertTrue(all(v is None for v in got[:99]))                 # history before the first bar is unknown
        self.assertTrue(all(v is None for v in got[170:170 + policy.WARMUP - 1]))   # warm-up after the gap

    def test_build_all_ranges_uses_live_bars_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            live = bars(1700, gap_at=900, seed=3)
            now = datetime.fromtimestamp((live[-1]['open_time'] + 90_000) / 1000, timezone.utc)
            self.write(Path(tmp) / 'futures' / 'bars' / 'BTC_USDT', live)
            # backfill with different prices in the gap and before: the chart shows it, the policy never reads it
            fake = [dict(r, close=r['close'] * 1.5) for r in bars(1700, seed=4)]
            self.write(Path(tmp) / 'futures' / 'backfill' / 'BTC_USDT', fake)
            for rng in ('1h', '6h', '24h'):
                result = chart.build(tmp, 'futures', 'BTC_USDT', rng, None, None, now)
                pts, step = result['bot_ema']['points'], result['candle_minutes'] * 60_000
                self.assertEqual(len(pts), len(result['candles']))
                self.assertEqual((result['bot_ema']['fast'], result['bot_ema']['slow']), (20, 50))
                checked = 0
                for candle, value in zip(result['candles'], pts):
                    ends = [b['open_time'] for b in live if candle[0] <= b['open_time'] < candle[0] + step]
                    exp = self.expected(live, ends[-1]) if ends else None
                    if exp is None:
                        self.assertIsNone(value, (rng, candle[0]))
                    else:
                        self.assertTrue(math.isclose(value[0], exp[0], rel_tol=1e-12) and math.isclose(value[1], exp[1], rel_tol=1e-12), (rng, candle[0]))
                        checked += 1
                self.assertGreater(checked, 0, rng)


if __name__ == '__main__':
    unittest.main()
