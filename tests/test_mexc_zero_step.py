"""Spot pairs where MEXC publishes baseSizePrecision="0" and market isolation in the cycle.

Official MEXC Spot v3 docs: baseSizePrecision = "min order quantity" (a MINIMUM, not an increment); the quantity increment
follows baseAssetPrecision (public trades of 72 pairs on 26/11/2026 never exceed it). "0" therefore means "no minimum
quantity published" and those pairs (1,315 of 1,667) stay operable, subject to the minimum amount (quoteAmountPrecision).

Regression of 26/11/2026: the code took baseSizePrecision as the increment and divided by 0 (decimal.DivisionByZero),
aborting the tick; because spot is processed first, futures stopped receiving data. Protections kept: floor_step refuses
a zero step, and each market runs isolated in the cycle.
"""
import unittest
from dataclasses import replace
from decimal import Decimal

from mexc.rules import RuleError, SpotRules, floor_step
from test_mexc_auto import AutoBase

ITEM = dict(symbol='PYTHUSDT', baseAsset='PYTH', quoteAsset='USDT', status='1', isSpotTradingAllowed=True,
            orderTypes=['LIMIT', 'MARKET', 'LIMIT_MAKER'], tradeSideType='1', baseSizePrecision='0', baseAssetPrecision=2,
            quotePrecision=5, quoteAmountPrecision='1', quoteAmountPrecisionMarket='1', maxQuoteAmount='2000000',
            makerCommission='0', takerCommission='0.0005')      # shape of the public exchangeInfo entry of PYTHUSDT


class ZeroMinimumTests(AutoBase):
    def test_floor_step_still_refuses_a_zero_step(self):
        with self.assertRaises(RuleError):
            floor_step(Decimal('1.5'), Decimal('0'))
        self.assertEqual(floor_step(Decimal('1.57'), Decimal('0.1')), Decimal('1.5'))

    def test_zero_minimum_quantity_is_operable_with_base_precision(self):
        r = SpotRules.parse(ITEM)
        self.assertEqual((r.qty_step, r.min_qty), (Decimal('0.01'), Decimal('0')))
        ok = r.check('BUY', 'MARKET', quantity='27.94', reference_price='0.08')
        self.assertEqual(ok['quantity'], Decimal('27.94'))
        with self.assertRaises(RuleError):           # 3 decimals > baseAssetPrecision 2
            r.check('BUY', 'MARKET', quantity='27.945', reference_price='0.08')
        with self.assertRaises(RuleError):           # minimum amount (quoteAmountPrecision) still applies
            r.check('BUY', 'MARKET', quantity='1.00', reference_price='0.08')
        with self.assertRaises(RuleError):           # without baseAssetPrecision the precision is unknown: refused, not guessed
            SpotRules.parse({k: v for k, v in ITEM.items() if k != 'baseAssetPrecision'})

    def test_zero_minimum_pair_trades_and_futures_keeps_running(self):
        s = self.service()
        self.tick(s)                                    # sessions active (auto start); rules downloaded
        spot = s.engines['spot']
        spot.rules['ETHUSDT'] = replace(spot.rules['ETHUSDT'], min_qty=Decimal('0'))
        s.collector.rules['spot']['ETHUSDT'] = spot.rules['ETHUSDT']
        before = s.engines['futures'].last_update
        for _ in range(3):
            self.tick(s, 60)
        self.assertFalse([e for e in s.poll_errors if 'DivisionByZero' in e], s.poll_errors)
        self.assertGreater(s.engines['futures'].last_update, before, 'futures keeps receiving data')
        self.assertIsNone(s.entry_capacity('spot', spot, 'ETHUSDT', spot.quotes['ETHUSDT']), 'operable: no invented restriction')

    def test_failure_of_one_market_never_stops_the_other(self):
        s = self.service()
        self.tick(s)

        def broken(*args, **kwargs):
            raise ZeroDivisionError('fallo simulado del ciclo spot')
        s._entries = lambda market, *a, **k: broken() if market == 'spot' else type(s)._entries(s, market, *a, **k)
        before = s.engines['futures'].last_update
        self.tick(s, 60)
        self.assertTrue(any('Ciclo MEXC spot' in e for e in s.poll_errors), s.poll_errors)
        self.assertGreater(s.engines['futures'].last_update, before)


if __name__ == '__main__':
    unittest.main()
