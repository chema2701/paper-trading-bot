"""Per-trade loss control, optional daily limit, and a leverage-independent 10 USDT entry budget."""
import json
from decimal import Decimal

import test_mexc_auto
from mexc import risk as risk_config
from mexc.rules import FuturesRules, RuleError
from mexc.service import MexcService
from test_mexc import FIX, load
from test_mexc_auto import AUTO, AutoBase, BASE

D = Decimal
NEW = dict(AUTO, version=3, daily_loss_limit_enabled=False, max_daily_loss=None)


def detail(symbol, contract_size, base):
    data = dict(load('fut_detail_btc.json')['data'], symbol=symbol, contractSize=contract_size, baseCoin=base)
    return json.dumps(dict(success=True, code=0, data=data)).encode()


class MultiContractMarket(test_mexc_auto.Market):
    SIZES = {'BTC_USDT': ('0.0001', 'BTC'), 'ETH_USDT': ('0.01', 'ETH')}

    def __call__(self, url, timeout):
        if '/api/v1/contract/detail' in url:
            symbol = url.split('symbol=')[1].split('&')[0]
            return 200, detail(symbol, *self.SIZES[symbol])
        if '/api/v1/contract/ticker' in url or '/api/v1/contract/kline/' in url:
            symbol = url.split('symbol=')[1].split('&')[0] if 'symbol=' in url else url.split('/kline/')[1].split('?')[0]
            status, body = super().__call__(url.replace(symbol, 'BTC_USDT'), timeout)
            if symbol == 'BTC_USDT':
                return status, body
            scale = BASE[symbol] / BASE['BTC_USDT']
            data = json.loads(body)['data']
            for key, value in list(data.items()):
                if key in ('lastPrice', 'bid1', 'ask1', 'fairPrice', 'indexPrice'):
                    data[key] = float((D(str(value)) * scale).quantize(D('0.01')))
                elif key in ('open', 'high', 'low', 'close'):
                    data[key] = [float((D(str(v)) * scale).quantize(D('0.01'))) for v in value]
            data['symbol'] = symbol
            return status, json.dumps(dict(success=True, code=0, data=data)).encode()
        return super().__call__(url, timeout)


BASE.setdefault('ETH_USDT', D('3000'))


class DailyLimitTests(AutoBase):
    def test_new_profile_can_disable_daily_limit_explicitly(self):
        valid = risk_config.validate(NEW)
        self.assertFalse(valid['daily_loss_limit_enabled'])
        self.assertIsNone(valid['max_daily_loss'])
        spot, futures = risk_config.markets(valid)
        self.assertIsNone(spot.max_daily_loss_quote)
        with self.assertRaisesRegex(RuleError, 'deja max_daily_loss vacío'):
            risk_config.validate(dict(NEW, max_daily_loss='999999999'))      # no huge stand-in figures
        with self.assertRaisesRegex(RuleError, 'max_daily_loss'):
            risk_config.validate(dict(NEW, daily_loss_limit_enabled=True))
        with self.assertRaisesRegex(RuleError, 'daily_loss_limit_enabled'):
            risk_config.validate({k: v for k, v in NEW.items() if k not in ('daily_loss_limit_enabled', 'max_daily_loss')})

    def test_existing_v2_profile_keeps_its_limit_and_books(self):
        legacy = dict(AUTO)                         # v2: max_daily_loss='50', no flag
        legacy.pop('daily_loss_limit_enabled', None)
        loaded = risk_config.validate(legacy)
        self.assertTrue(loaded['daily_loss_limit_enabled'])
        self.assertEqual(loaded['max_daily_loss'], D('50'))
        s = self.service()
        self.tick(s)
        balances = {m: s.engines[m].book.balance('USDT') for m in ('spot', 'futures')}
        orders = {m: len(self.orders(s, m)) for m in ('spot', 'futures')}
        s.close()
        again = self.service()
        self.tick(again)
        self.assertEqual({m: again.engines[m].book.balance('USDT') for m in ('spot', 'futures')}, balances)
        self.assertEqual({m: len(self.orders(again, m)) for m in ('spot', 'futures')}, orders)
        self.assertEqual(json.loads((self.root / 'config/mexc-sim.local.json').read_text(encoding='utf-8')), AUTO, 'File untouched')

    def test_disabled_limit_never_blocks_or_pauses_on_daily_loss(self):
        self.write(NEW)
        s = self.service()
        self.tick(s)
        engine = s.engines['spot']
        with engine.book.tx():                      # a large simulated realized loss today
            engine.book.event('liquidation_simulated', self.clock(), pnl='-500', symbol='TEST', note='prueba')
        self.assertFalse(any('diaria' in b for b in engine.blockers()))
        self.tick(s)
        self.assertTrue(engine.entries, 'No daily pause when the option is disabled')
        s._guard('futures', 'SOL_USDT')             # no daily-loss refusal from the global guard
        self.write(dict(AUTO))                      # enabled limit (legacy 50): the same loss blocks
        s.config = risk_config.load(self.root / 'config/mexc-sim.local.json')
        with self.assertRaisesRegex(RuleError, 'Pérdida diaria'):
            s._guard('futures', 'SOL_USDT')


class BudgetTests(AutoBase):
    config = dict(NEW, futures=dict(enabled=True, symbols=['BTC_USDT', 'ETH_USDT'], leverage=3, allow_short=True))

    def setUp(self):
        super().setUp()
        self.market = MultiContractMarket(self.clock)

    def test_same_nominal_budget_for_every_leverage(self):
        rules = FuturesRules.parse(json.loads(detail('BTC_USDT', '0.0001', 'BTC'))['data'])
        vols = {lev: MexcService.futures_volume(rules, D('60000'), D('10')) for lev in (1, 3, 10, 20)}
        self.assertEqual(len(set(vols.values())), 1, vols)
        vol = vols[1]
        nominal = rules.notional(vol, D('60000'))
        self.assertLessEqual(nominal * (1 + rules.taker_fee), D('10'))
        self.assertGreater(rules.notional(vol + rules.vol_unit, D('60000')) * (1 + rules.taker_fee), D('10'), 'Largest fitting count')
        for leverage in (1, 3, 10, 20):
            self.write(dict(self.config, futures=dict(self.config['futures'], leverage=leverage, symbols=['BTC_USDT'])))
            s = self.service()
            self.tick(s)
            position = s.engines['futures'].status()['positions'][0]
            self.assertEqual(D(position['vol']), vol, leverage)
            self.assertLessEqual(D(position['entry_budget_used']), D('10'))
            self.assertAlmostEqual(float(D(position['margin']) * leverage), float(D(position['nominal'])), places=3)
            move = D(position['stop_move_pct'])
            self.assertAlmostEqual(float(move), 2.0, delta=0.01)
            self.assertGreater(D(position['stop_pct_of_margin']), move * leverage, 'Costs add to the stop loss on margin')
            self.assertLess(D(position['stop_pct_of_margin']), move * leverage + D('0.11') * leverage, 'Costs are about 0.1% of nominal')
            s.control('futures', 'stop')
            s.control('spot', 'stop')
            s.close()
            self.services.remove(s)
            import shutil
            shutil.rmtree(self.root / 'runtime')
            shutil.rmtree(self.root / 'observation-data')

    def test_incompatible_minimum_is_not_traded_and_explained(self):
        s = self.service()
        self.tick(s)
        eth = s.state()['markets']['futures']['decisions']['ETH_USDT']
        self.assertEqual(eth['decision'], 'no operable', eth)
        self.assertIn('No se aumenta el importe', eth['reasons'][0])
        self.assertFalse([o for o in self.orders(s, 'futures') if o['symbol'] == 'ETH_USDT'])
        self.assertEqual(s.engines['futures'].rules['ETH_USDT'].min_vol, D(1), 'Minimums untouched')
        spot_rules = s.engines['spot'].rules['ETHUSDT']
        tiny = dict(s.config['spot'].values, per_entry_usd=D('1'))
        from mexc.risk import MarketRisk
        s.config['spot'] = MarketRisk('spot', tiny)
        reason = s.entry_capacity('spot', s.engines['spot'], 'ETHUSDT', s.engines['spot'].quotes['ETHUSDT'])
        self.assertIn('importe mínimo de MEXC', reason)
        self.assertEqual(spot_rules.min_quote_market, D('1'))

    def test_manual_order_above_budget_rejected_at_any_leverage(self):
        s = self.service()
        self.tick(s)
        s.control('futures', 'start')
        with self.assertRaisesRegex(RuleError, 'presupuesto por entrada'):
            s.order('futures', 'budget-manual-0000001', dict(symbol='BTC_USDT', side=1, type=5, vol=2, leverage=3, stop_loss_price='59000'))


if __name__ == '__main__':
    import unittest
    unittest.main()
