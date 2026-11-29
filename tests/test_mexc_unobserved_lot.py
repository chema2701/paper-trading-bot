"""A held spot lot of a pair that is no longer observed (no MEXC rules / quote) must not break the cycle.

Regression of 26/11/2026: with the sessions active, `_exits` tried to build a time exit for GOLD(XAUT)USDT (lot from 20/11,
pair outside today's universe) and raised KeyError on engine.rules, aborting the whole tick: futures stopped receiving data.
"""
import unittest

from test_mexc_auto import AutoBase


class UnobservedLotTests(AutoBase):
    def test_lot_without_rules_is_kept_and_the_cycle_continues(self):
        s = self.service()
        self.tick(s)                                   # auto start: both sessions active
        spot = s.engines['spot']
        with spot.book.tx():
            spot.book.db.execute("INSERT INTO lots VALUES('GOLD(XAUT)USDT','0.00026','0.9278','3494.95','3708.92','2026-11-20T03:58:12+00:00')")
        before_fut = s.engines['futures'].last_update
        for _ in range(3):
            self.tick(s, 60)
        self.assertFalse([e for e in s.poll_errors if 'Ciclo MEXC' in e], s.poll_errors)
        self.assertGreater(s.engines['futures'].last_update, before_fut, 'futures keeps receiving data')
        self.assertEqual(s.decisions['spot']['GOLD(XAUT)USDT']['decision'], 'salida aplazada')
        row = spot.book.db.execute("SELECT qty,cost FROM lots WHERE symbol='GOLD(XAUT)USDT'").fetchone()
        self.assertEqual(row, ('0.00026', '0.9278'), 'the lot is never touched')
        self.assertFalse([o for o in spot.book.intents(limit=500) if o['symbol'] == 'GOLD(XAUT)USDT'], 'no order for it')


if __name__ == '__main__':
    unittest.main()
