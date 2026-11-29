"""Wilson interval and break-even hit rate of viabilidad-v1 (backtests/viabilidad_v1/stats.py), and the published
RESULTADOS.md being exactly what report.py builds from the stored results (nothing edited by hand, no backtest run)."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'backtests' / 'viabilidad_v1'


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stats = _load('viabilidad_stats_t', BASE / 'stats.py')
report = _load('viabilidad_report_t', BASE / 'report.py')


class Wilson(unittest.TestCase):
    def test_textbook_values(self):
        # Wilson (1927) / Newcombe (1998): 0/10 -> [0, 0.2775], 5/10 -> [0.2366, 0.7634], 81/263 -> [0.2553, 0.3662]
        for (k, n), (lo, hi) in {(0, 10): (0.0, 0.2775), (5, 10): (0.2366, 0.7634), (81, 263): (0.2553, 0.3662)}.items():
            got = stats.wilson(k, n)
            self.assertAlmostEqual(got[0], lo, places=4)
            self.assertAlmostEqual(got[1], hi, places=4)

    def test_rounded_rate_interval_covers_every_compatible_count(self):
        rate, n = 0.185, 24883
        lo, hi = stats.wilson_from_rate(rate, n)
        for k in range(n + 1):
            if round(k / n, 3) == rate:
                w = stats.wilson(k, n)
                self.assertLessEqual(lo, w[0])
                self.assertGreaterEqual(hi, w[1])

    def test_invalid_input_is_rejected(self):
        for args in ((3, 2), (-1, 5), (0, 0)):
            with self.assertRaises(ValueError):
                stats.wilson(*args)


class BreakEven(unittest.TestCase):
    def test_formula_gives_zero_expectancy(self):
        take, stop, cost = 0.04, 0.02, 0.0014
        p = stats.breakeven_hit(take, stop, cost)
        self.assertAlmostEqual(p * take - (1 - p) * stop - cost, 0.0, places=12)
        self.assertAlmostEqual(p, 0.357, places=3)

    def test_costs_raise_the_required_hit_rate(self):
        self.assertAlmostEqual(stats.breakeven_hit(0.01, 0.01, 0.0), 0.5)
        self.assertGreater(stats.breakeven_hit(0.005, 0.005, 0.0014), stats.breakeven_hit(0.01, 0.01, 0.0014))

    def test_example_profile_is_the_first_published_row(self):
        import json
        cfg = json.loads((ROOT / 'config' / 'mexc-sim.example.json').read_text(encoding='utf-8'))
        self.assertEqual(report.BREAKEVEN_PROFILES[0], (float(cfg['take_profit_pct']), float(cfg['stop_loss_pct'])))


class PublishedResults(unittest.TestCase):
    def test_resultados_md_is_generated_from_the_stored_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'RESULTADOS.md'
            report.main(ROOT / 'docs' / 'integrated' / 'viabilidad' / 'resultados', out)
            built = out.read_text(encoding='utf-8')
        published = (ROOT / 'docs' / 'integrated' / 'viabilidad' / 'RESULTADOS.md').read_text(encoding='utf-8')
        self.assertEqual(built, published.replace('\r\n', '\n'))
        self.assertIn('### Acierto con intervalo de Wilson (95 %)', built)
        self.assertIn('### Acierto de equilibrio', built)


if __name__ == '__main__':
    unittest.main()
