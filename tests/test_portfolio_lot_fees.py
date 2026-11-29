"""Entry fee of an open spot lot after closed round trips (display fields: nominal, entry price, fees paid).

Regression of 26/11/2026: summing every buy fee since the lot opened made residual lots show negative nominals
and entry prices (e.g. BTC -29,531). The average-cost replay must give the fee share still in the lot.
"""
import sqlite3
import unittest
from decimal import Decimal as D

from mexc.portfolio import lot_entry_fee


def book(fills):
    db = sqlite3.connect(':memory:')
    db.execute('CREATE TABLE fills(venue_seq INTEGER, symbol TEXT, direction TEXT, qty TEXT, fee TEXT, at TEXT)')
    for i, (direction, qty, price, fee) in enumerate(fills, 1):
        db.execute('INSERT INTO fills VALUES(?,?,?,?,?,?)', (i, 'BTCUSDT', direction, str(qty), str(fee), f'2026-11-20T00:{i:02d}:00'))
    return db


def engine_cost(fills):
    """Same average-cost rule as mexc.engine.SpotEngine._apply_fill."""
    held, cost = D(0), D(0)
    for direction, qty, price, fee in fills:
        qty, price, fee = D(str(qty)), D(str(price)), D(str(fee))
        if direction == 'buy':
            held, cost = held + qty, cost + qty * price + fee
        else:
            avg = cost / held
            held, cost = held - qty, cost - avg * qty
    return held, cost


class LotFeeTests(unittest.TestCase):
    def test_residue_after_many_round_trips_has_a_positive_real_entry(self):
        fills = [('buy', '0.0001', 60000, '0.003'), ('sell', '0.00009901', 60100, '0.003')]   # residue 9.9e-7 stays
        for i in range(40):                                                                     # closed round trips on top
            fills += [('buy', '0.0002', 61000 + i, '0.0061'), ('sell', '0.0002', 61010 + i, '0.0061')]
        db = book(fills)
        held, cost = engine_cost(fills)
        fee = lot_entry_fee(db, 'BTCUSDT', '2026-11-20T00:00:00')
        nominal = cost - fee
        self.assertGreater(nominal, 0)
        entry = nominal / held
        self.assertTrue(59000 < entry < 62000, entry)
        old = sum(D(f[3]) for f in fills if f[0] == 'buy')
        self.assertLess(cost - old, 0, 'the previous sum produced a negative nominal')

    def test_single_open_lot_keeps_its_whole_fee(self):
        fills = [('buy', '0.001', 60000, '0.03'), ('buy', '0.001', 61000, '0.0305')]
        self.assertEqual(lot_entry_fee(book(fills), 'BTCUSDT', ''), D('0.0605'))

    def test_partial_sale_removes_the_proportional_fee(self):
        fills = [('buy', '0.002', 60000, '0.06'), ('sell', '0.001', 61000, '0.0305')]
        self.assertEqual(lot_entry_fee(book(fills), 'BTCUSDT', ''), D('0.03'))


if __name__ == '__main__':
    unittest.main()
