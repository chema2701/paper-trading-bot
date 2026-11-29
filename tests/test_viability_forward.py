"""Prospective paper tracker (viability/): frozen spec, closed candles only, live vs reconstructed days, costs, funding,
deterministic replay, and identical targets to backtests/viabilidad_v1/research.py. Fake public data, no network."""
import json
import shutil
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from viability import forward, strategies  # noqa: E402
import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location('viabilidad_research', ROOT / 'backtests' / 'viabilidad_v1' / 'research.py')
rs = importlib.util.module_from_spec(_spec)   # loaded by path: the repo also has an unrelated `research` package
_spec.loader.exec_module(rs)

DAY = 86_400_000
ASSETS = ['BTC', 'ETH', 'SOL', 'XRP']


def spec(**kw):
    s = dict(id='test-xs', family='F4_xs_mom', params=dict(lookback_days=28), market='mexc_futures', assets=ASSETS, shorts=False,
             fee_per_side=0.0005, slippage_per_side=0.0002, frozen_at='2026-11-20T00:00:00+00:00',
             prospective_acceptance=dict(min_days=90, min_trades=20))
    s.update(kw)
    body = {k: s[k] for k in ('id', 'family', 'params', 'market', 'assets', 'shorts', 'fee_per_side', 'slippage_per_side', 'frozen_at')}
    import hashlib
    s['spec_sha256'] = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    return s


class FakeMarket:
    """Daily candles for 400 days ending at the clock; deterministic random walks; MEXC futures response shape."""

    def __init__(self, clock, seed=7, funding=0.0001):
        self.clock, self.funding, self.calls = clock, funding, []
        rng = np.random.default_rng(seed)
        self.base = datetime(2025, 10, 1, tzinfo=timezone.utc)
        n = 500
        self.paths = {a: 100 * np.exp(np.cumsum(rng.normal(0.001 * (i - 1), 0.03, n))) for i, a in enumerate(ASSETS)}

    def __call__(self, url, params):
        self.calls.append(url)
        now = self.clock()
        if 'funding_rate' in url:
            t0 = int(now.timestamp() * 1000) // (8 * 3_600_000) * (8 * 3_600_000)
            return dict(success=True, data=dict(resultList=[dict(settleTime=t0 - i * 8 * 3_600_000, fundingRate=self.funding) for i in range(100)]))
        days = int((now - self.base).total_seconds() // 86400) + 1          # includes the day in progress
        if url.endswith('/api/v3/klines'):                                   # MEXC spot shape (same prices: perfect hedge)
            a = params['symbol'].replace('USDT', '')
            p = self.paths[a][:days]
            o = np.concatenate([[100.0], p[:-1]])
            return [[int((self.base + timedelta(days=i)).timestamp() * 1000), str(o[i]), '0', '0', str(p[i]), '0',
                     int((self.base + timedelta(days=i + 1)).timestamp() * 1000) - 1] for i in range(days)]
        a = url.rsplit('/', 1)[1].split('_')[0]
        p = self.paths[a][:days]
        t = [int((self.base + timedelta(days=i)).timestamp()) for i in range(days)]
        return dict(success=True, data=dict(time=t, open=list(np.concatenate([[100.0], p[:-1]])), close=list(p)))


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


class TrackerBase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.clock = Clock(datetime(2026, 11, 20, 0, 30, tzinfo=timezone.utc))
        self.market = FakeMarket(self.clock)

    def tearDown(self):
        for t in getattr(self, 'open', []):
            try:
                t.close()
            except Exception:  # noqa: BLE001
                pass
        shutil.rmtree(self.dir, ignore_errors=True)

    def tracker(self, **kw):
        t = forward.Tracker(spec(**kw), self.dir, self.market, self.clock)
        self.open = getattr(self, 'open', []) + [t]
        return t


class TrackerTests(TrackerBase):
    def test_first_step_decides_the_closed_day_before_freeze_live(self):
        t = self.tracker()
        st = t.step()
        self.assertIsNone(st['last_error'])
        self.assertEqual(st['last_decision_day'], '2026-11-19')
        self.assertEqual(st['decisions_days'], {'en_vivo': 1})
        self.assertAlmostEqual(sum(abs(w) for w in st['current_weights'].values()), len(st['current_weights']) / 3, places=3)
        self.assertEqual(st['replay']['mismatches'], [])

    def test_missed_days_are_replayed_and_marked_reconstructed(self):
        t = self.tracker()
        t.step()
        self.clock.t += timedelta(days=5)          # server off for 5 days, back 30 min after a close
        st = t.step()
        self.assertEqual(st['last_decision_day'], '2026-11-24')
        self.assertEqual(st['decisions_days'].get('reconstruido'), 4)
        self.assertEqual(st['decisions_days'].get('en_vivo'), 2)
        self.assertEqual(st['days_marked'], 6)

    def test_pre_freeze_day_is_not_prospective_evidence(self):
        # frozen 02:25 UTC, after the 00:00 close of the day before: that first day is "previa_congelacion", not evidence
        self.clock.t = datetime(2026, 11, 20, 2, 30, tzinfo=timezone.utc)
        t = self.tracker(frozen_at='2026-11-20T02:25:00+00:00')
        st = t.step()
        self.assertEqual(st['decisions_by_origin'], {'previa_congelacion': 1})
        self.assertEqual(st['prospective_days'], 0)
        self.clock.t = datetime(2026, 11, 23, 5, 0, tzinfo=timezone.utc)        # power cut: back 5 h after the close
        st = t.step()
        self.assertEqual(st['decisions_by_origin'], {'previa_congelacion': 1, 'reconstruido': 3})
        self.assertEqual(st['prospective_days'], 2)       # opens 11-22 and 11-23 mark days that start after the freeze
        self.assertEqual(st['progress']['days'], 2)

    def test_never_decides_an_unclosed_day(self):
        t = self.tracker()
        t.step()
        self.clock.t += timedelta(hours=12)        # same UTC day: nothing new
        st = t.step()
        self.assertEqual(st['last_decision_day'], '2026-11-19')

    def test_spec_change_requires_new_id(self):
        t = self.tracker()
        t.step()
        t.close()
        with self.assertRaises(ValueError):
            self.tracker(params=dict(lookback_days=14))

    def test_costs_and_funding_accounting(self):
        t = self.tracker(family='buy_and_hold', params={})
        t.step()
        db = t.db
        cost = db.execute('SELECT cost FROM equity').fetchone()[0]
        self.assertAlmostEqual(cost, 1.0 * (0.0005 + 0.0002))            # entering 100 % of the capital
        self.clock.t += timedelta(days=1)
        t.step()
        gross, funding = db.execute('SELECT gross, funding FROM equity ORDER BY day DESC LIMIT 1').fetchone()
        self.assertAlmostEqual(funding, 3 * 0.0001, places=9)            # three settlements against the long
        e0, e1 = [r[0] for r in db.execute('SELECT equity FROM equity ORDER BY day')]
        self.assertAlmostEqual(e1, e0 * (1 + gross - funding), places=12)

    def test_tampered_inputs_detected(self):
        t = self.tracker()
        t.step()
        t.db.execute("UPDATE inputs SET closes = replace(closes, '1', '2')")
        self.assertTrue(t.status()['replay']['mismatches'])

    def test_unavailable_data_does_not_decide(self):
        def broken(url, params):
            raise forward.SourceError('sin red')
        t = forward.Tracker(spec(), self.dir, broken, self.clock)
        self.open = [t]
        st = t.step()
        self.assertEqual(st['last_error'], 'sin red')
        self.assertIsNone(st['last_decision_day'])

    def test_only_whitelisted_public_get(self):
        with self.assertRaises(forward.SourceError):
            forward.http_get('https://contract.mexc.com/api/v1/private/order/submit', {})


class CarryTracker(TrackerBase):
    def carry(self):
        return self.tracker(id='test-carry', family='F5_carry', params=dict(threshold_annual=0.1), market='mexc_carry', shorts=False,
                            legs=[dict(market='mexc_spot', sign=1), dict(market='mexc_futures', sign=-1)],
                            fee_per_side=0.001, slippage_per_side=0.0004)

    def test_carry_hedged_collects_funding(self):
        t = self.carry()                       # constant funding 0.0001/8 h = 10.95 % a year > 10 % threshold
        st = t.step()
        self.assertEqual(len(st['current_weights']), len(ASSETS))
        for w in st['current_weights'].values():
            self.assertAlmostEqual(w, 1 / len(ASSETS) / 2, places=4)
        self.clock.t += timedelta(days=3)
        st = t.step()
        rows = t.db.execute('SELECT gross, funding FROM equity ORDER BY day').fetchall()[1:]
        for gross, funding in rows:
            self.assertAlmostEqual(gross, 0.0, places=12)                # same price on both legs: hedged
            self.assertAlmostEqual(funding, -3 * 0.0001 * 0.5, places=12)  # the short leg (half the capital) RECEIVES
        self.assertEqual(st['replay']['mismatches'], [])

    def test_carry_stays_out_below_threshold(self):
        self.market.funding = 0.00005           # 5.5 % a year < 10 %
        st = self.carry().step()
        self.assertEqual(st['current_weights'], {})

    def test_carry_rule_hysteresis(self):
        end = 30 * DAY
        rates = lambda r: {end - i * 8 * 3_600_000: r for i in range(21)}  # noqa: E731
        w, state = strategies.carry({'BTC': rates(0.0002)}, end, 0.1, {})
        self.assertTrue(state['BTC'])
        w, state = strategies.carry({'BTC': rates(0.00005)}, end, 0.1, state)   # below threshold but positive: stays ON
        self.assertTrue(state['BTC'])
        w, state = strategies.carry({'BTC': rates(-0.00001)}, end, 0.1, state)  # negative: OFF
        self.assertFalse(state['BTC'])
        self.assertEqual(w['BTC'], 0.0)


class SameRulesAsResearch(unittest.TestCase):
    """viability.strategies == research.py on the same daily closes (the frozen rule is the evaluated rule)."""

    def setUp(self):
        rng = np.random.default_rng(3)
        idx = pd.date_range('2024-01-01', periods=300, freq='D', tz='UTC')
        self.Cd = pd.DataFrame({a: 100 * np.exp(np.cumsum(rng.normal(0, 0.03, 300))) for a in ASSETS}, index=idx)

    def closes(self, i):
        return {a: list(self.Cd[a].values[:i + 1]) for a in ASSETS}

    def test_tsmom_long_short(self):
        ref = rs.f2_tsmom(self.Cd, True, 60) / len(ASSETS)
        for i in range(61, 300, 17):
            got = strategies.tsmom(self.closes(i), 60, True)
            for a in ASSETS:
                self.assertAlmostEqual(got[a], ref[a].iloc[i])

    def test_tsmom_vol(self):
        ref = rs.f3_tsmom_vol(self.Cd, True, 120, 0.4) / len(ASSETS)
        for i in range(121, 300, 13):
            got = strategies.tsmom_vol(self.closes(i), 120, 0.4, True)
            for a in ASSETS:
                self.assertAlmostEqual(got[a], ref[a].iloc[i], places=10)

    def test_ema_trend_daily_long_short(self):
        for shorts in (False, True):
            ref = rs.f1_ema(self.Cd, shorts) / len(ASSETS)
            for i in range(60, 300, 7):
                got = strategies.ema_trend(self.closes(i), shorts)
                for a in ASSETS:
                    self.assertAlmostEqual(got[a], ref[a].iloc[i])

    def test_xs_momentum_weekly(self):
        ref = rs.f4_xs(self.Cd, 28)
        for i in range(29, 300):
            d = self.Cd.index[i]
            if d.weekday() != 6:
                continue
            got = strategies.xs_momentum(self.closes(i), 28)
            day_ms = int(d.timestamp() * 1000)
            self.assertTrue(strategies.is_rebalance_day('F4_xs_mom', day_ms))
            for a in ASSETS:
                self.assertAlmostEqual(got[a], ref[a].iloc[i])


if __name__ == '__main__':
    unittest.main()
