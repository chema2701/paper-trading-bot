"""viabilidad-v1 research engine: no look-ahead, cost and funding accounting, single-examination guard. Synthetic data only."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location('viabilidad_research', ROOT / 'backtests' / 'viabilidad_v1' / 'research.py')
rs = importlib.util.module_from_spec(_spec)   # loaded by path: the repo also has an unrelated `research` package
_spec.loader.exec_module(rs)

START, END = pd.Timestamp('2022-01-01', tz='UTC'), pd.Timestamp('2026-11-28', tz='UTC')


def write_asset(folder, asset, opens):
    folder.mkdir(parents=True, exist_ok=True)
    idx = pd.date_range(START, END - pd.Timedelta(hours=1), freq='h')
    o = np.asarray(opens, dtype=float)
    c = np.append(o[1:], o[-1])
    pd.DataFrame(dict(open_time=((idx - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(milliseconds=1)), open=o, high=np.maximum(o, c), low=np.minimum(o, c), close=c,
                      quote_volume=1.0)).to_csv(folder / f'{asset}.csv', index=False)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.n = len(pd.date_range(START, END - pd.Timedelta(hours=1), freq='h'))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class Accounting(Base):
    def test_buy_and_hold_flat_price_costs_only_entry_and_exit(self):
        for src in ('okx_spot',):
            write_asset(self.dir / src, 'BTC', np.full(self.n, 100.0))
        d = rs.Data(self.dir)
        m = rs.run_directional(d, 'okx_spot', 'buy_and_hold', {}, rs.SPLITS['selection'])
        cost = rs.costs_for('okx_spot')
        self.assertAlmostEqual(m['total_return'], -2 * cost, delta=2e-5)   # costs are additive per hour
        self.assertEqual(m['trades'], 1)
        self.assertAlmostEqual(m['gross_ann'], 0.0, places=9)

    def test_no_lookahead_signal_acts_after_the_bar_closes(self):
        # price doubles at the open of 2024-08-01 00:00; a daily TSMOM long decided at the 07-31 close cannot see it
        idx = pd.date_range(START, END - pd.Timedelta(hours=1), freq='h')
        o = np.where(idx < pd.Timestamp('2024-08-01', tz='UTC'), 100.0, 200.0)
        o = o * (1 + 1e-6 * np.arange(self.n))      # tiny uptrend so the momentum signal is long before the jump
        write_asset(self.dir / 'okx_spot', 'BTC', o)
        d = rs.Data(self.dir)
        O, C, first = d.prices('okx_spot')
        Cd = rs.bars(O, C, '1d')
        target = rs.f2_tsmom(Cd, False, 20)
        P = rs.at_exec(target, '1d', O.index)
        day = pd.Timestamp('2024-07-31', tz='UTC')
        self.assertEqual(target.loc[day, 'BTC'], 1.0)
        # decided at the 07-31 close (= 08-01 00:00) → in force from the 08-01 00:00 open, not during 07-31
        self.assertEqual(P.loc[pd.Timestamp('2024-07-31 23:00', tz='UTC'), 'BTC'], P.loc[pd.Timestamp('2024-07-30 23:00', tz='UTC'), 'BTC'])
        self.assertEqual(P.loc[pd.Timestamp('2024-08-01 00:00', tz='UTC'), 'BTC'], 1.0)
        # the jump is between the 07-31 23:00 open and the 08-01 00:00 open: it belongs to the hour 07-31 23:00
        R = O.shift(-1) / O - 1
        self.assertGreater(R.loc[pd.Timestamp('2024-07-31 23:00', tz='UTC'), 'BTC'], 0.9)

    def test_delay_shifts_execution_by_one_hour(self):
        write_asset(self.dir / 'okx_spot', 'BTC', 100 + np.arange(self.n) * 0.001)
        d = rs.Data(self.dir)
        O, C, _ = d.prices('okx_spot')
        t = rs.f2_tsmom(rs.bars(O, C, '1d'), False, 20)
        p0, p1 = rs.at_exec(t, '1d', O.index), rs.at_exec(t, '1d', O.index, 1)
        self.assertTrue((p1.shift(-1).fillna(0) == p0).iloc[:-2].all().all())

    def test_funding_charged_against_long_and_default_when_missing(self):
        write_asset(self.dir / 'mexc_futures', 'BTC', np.full(self.n, 100.0))
        d = rs.Data(self.dir)
        O, _, first = d.prices('mexc_futures')
        E = pd.DataFrame(1.0, index=O.index, columns=O.columns)
        seg = ['2024-07-01T00:00:00', '2024-07-11T00:00:00']
        m = rs.evaluate(O, E, seg, 0.0, pd.DataFrame())          # no record → DEFAULT_FUNDING against the position
        self.assertAlmostEqual(m['funding_ann'] * m['days'] / 365, 30 * rs.DEFAULT_FUNDING, delta=2e-5)
        idx = pd.date_range('2024-06-01', '2024-08-01', freq='8h', tz='UTC')
        fund = pd.DataFrame({'BTC': np.full(len(idx), -0.0002)}, index=idx)   # negative rate: the long RECEIVES
        m2 = rs.evaluate(O, E, seg, 0.0, fund)
        self.assertGreater(m2['total_return'], 0)

    def test_carry_collects_positive_funding_on_half_the_capital(self):
        for src in ('okx_spot', 'mexc_futures'):
            write_asset(self.dir / src, 'BTC', np.full(self.n, 100.0))
        idx = pd.date_range(START, END, freq='8h', tz='UTC')
        (self.dir / 'mexc_funding').mkdir()
        pd.DataFrame(dict(settle_ms=(idx - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(milliseconds=1), rate=0.0003)).to_csv(self.dir / 'mexc_funding' / 'BTC.csv', index=False)
        d = rs.Data(self.dir)
        m = rs.run_carry(d, 'mexc_carry', dict(threshold_annual=0.1), rs.SPLITS['selection'])
        self.assertEqual(m['trades'], 1)
        expected_income = 0.0003 * 3 * 365 / 2          # per year, half the capital is the short perpetual notional
        self.assertAlmostEqual(-m['funding_ann'], expected_income, delta=0.01)
        self.assertGreater(m['ann_return'], 0)

    def test_segment_isolation_positions_closed_at_end(self):
        write_asset(self.dir / 'okx_spot', 'BTC', 100 + np.arange(self.n) * 0.01)
        d = rs.Data(self.dir)
        O, _, _ = d.prices('okx_spot')
        E = pd.DataFrame(1.0, index=O.index, columns=O.columns)
        seg = rs.SPLITS['selection']
        m = rs.evaluate(O, E, seg, 0.001, None)
        self.assertEqual(m['trades'], 1)
        self.assertAlmostEqual(m['cost_ann'] * m['days'] / 365, 0.002, delta=2e-5)


class Guards(Base):
    def test_test_stage_examined_once(self):
        out = self.dir / 'res'
        out.mkdir()
        (out / 'test-examined-okx_spot.json').write_text('{}', encoding='utf-8')
        with self.assertRaises(SystemExit):
            rs.stage_test(rs.Data(self.dir), 'okx_spot', out)

    def test_budget_matches_protocol(self):
        directional = len(rs.grid('okx_spot')) + len(rs.PROTOCOL['families']['F3_tsmom_vol']['grid']['target_vol_annual'])
        self.assertLessEqual(directional, rs.PROTOCOL['budget']['configs_max_per_market'])
        self.assertEqual(len(rs.grid('mexc_carry')), 2)

    def test_block_ci_deterministic(self):
        x = np.random.default_rng(1).normal(0.001, 0.01, 400)
        self.assertEqual(rs.block_ci(x), rs.block_ci(x))
        lo, hi = rs.block_ci(x)
        self.assertLess(lo, x.mean())
        self.assertGreater(hi, x.mean())


if __name__ == '__main__':
    unittest.main()
