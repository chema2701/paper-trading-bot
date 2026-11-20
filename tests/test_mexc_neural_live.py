"""End to end with a selected neural package (SIMULATED venue only):

model loaded -> forecast journaled -> decision -> simulated order -> exit -> recovery after restart.

The package used here is a TEST FIXTURE with constant probabilities, built only to exercise the
mechanics; it says nothing about any real candidate. The real candidate is covered separately:
with null thresholds it logs forecasts and never opens positions.
"""
import hashlib
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from mexc import candidate, forecast, neural
from mexc.rules import RuleError
from test_mexc_auto import AUTO, AutoBase, Market

D = Decimal
VERSION = 'mexc-mlpcal-futures-20991231T000000Z'


class Const:
    """Picklable fixture estimator: constant probability, ignores inputs."""

    def __init__(self, p):
        self.p = p

    def predict_proba(self, X):
        import numpy as np
        return np.array([[1 - self.p, self.p]] * len(X))


class FundedMarket(Market):
    def __call__(self, url, timeout):
        if '/api/v1/contract/funding_rate/history' in url:
            self.calls.append(url)
            settle = (int(self.clock().timestamp()) // 28800) * 28800 * 1000
            rows = [dict(settleTime=settle - k * 28800_000, fundingRate=0.0001, collectCycle=8) for k in range(3)]
            return 200, json.dumps(dict(success=True, code=0, data=dict(resultList=rows))).encode()
        return super().__call__(url, timeout)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def make_package(models_dir, thresholds, p_long=0.7, p_short=0.1, version=VERSION):
    import joblib
    folder = Path(models_dir) / 'futures' / version
    folder.mkdir(parents=True)
    joblib.dump(Const(p_long), folder / 'long_net.joblib')
    joblib.dump(Const(p_short), folder / 'short_net.joblib')
    (folder / 'selection.json').write_text(json.dumps(dict(fixture=True)), encoding='utf-8')
    (folder / 'sealed-test.json').write_text(json.dumps(dict(fixture=True, evaluated_once=True)), encoding='utf-8')
    manifest = dict(version=version, kind=candidate.KIND, market='futures', symbols=['BTC_USDT'], base_version='fixture',
                    created_at='2026-11-19T00:00:00+00:00', contract=neural.contract('futures'), status='evaluado_prueba_sellada',
                    validated=False, experimental=True, thresholds=thresholds,
                    calibration=dict(long_net=dict(method='platt', a=1.0, b=0.0), short_net=dict(method='platt', a=1.0, b=0.0)),
                    horizon_minutes=neural.H, cost=neural.COST, summary={}, limitations=['FIXTURE DE PRUEBA: no es un modelo real'],
                    artifacts=dict(long_net=sha(folder / 'long_net.joblib'), short_net=sha(folder / 'short_net.joblib')),
                    selection_sha256=sha(folder / 'selection.json'), sealed_test_sha256=sha(folder / 'sealed-test.json'))
    (folder / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
    return folder


class NeuralLiveBase(AutoBase):
    config = dict(AUTO, spot=dict(enabled=True, symbols=['ETHUSDT']))
    thresholds = dict(long_net=0.6, short_net=None)

    def setUp(self):
        super().setUp()
        self.market = FundedMarket(self.clock)
        self.package = make_package(self.root / 'runtime' / 'mexc' / 'models', self.thresholds)

    def select(self, s, market='futures', policy='neural', version=VERSION, confirm=True):
        return s.select_policy(market, policy, version, confirm)

    def events(self, s, kind, market='futures'):
        return [json.loads(r[0]) for r in s.engines[market].book.db.execute('SELECT detail FROM events WHERE kind=? ORDER BY seq', (kind,))]

    def journal(self):
        folder = self.root / 'runtime' / 'mexc' / 'forecasts' / 'futures'
        return [json.loads(line) for p in sorted(folder.glob('forecasts-*.jsonl')) for line in p.read_text(encoding='utf-8').splitlines()]

    def outcomes(self):
        folder = self.root / 'runtime' / 'mexc' / 'forecasts' / 'futures'
        return [json.loads(line) for p in sorted(folder.glob('outcomes-*.jsonl')) for line in p.read_text(encoding='utf-8').splitlines()]


class NeuralEndToEndTests(NeuralLiveBase):
    def test_full_path_forecast_decision_order_exit_and_restart(self):
        s = self.service()
        self.select(s)
        self.tick(s)
        st = s.state()['markets']['futures']
        self.assertTrue(st['decider']['loaded'])
        self.assertEqual(st['decider']['id'], f'neural:{VERSION}')
        # forecast journaled before the decision, with model version, inputs and expiry
        journal = self.journal()
        self.assertEqual(len(journal), 1)
        f = journal[0]
        self.assertEqual((f['model'], f['symbol'], f['horizon_minutes']), (VERSION, 'BTC_USDT', neural.H))
        self.assertEqual(set(f['inputs']['features']), set(neural.FUTURES_FEATURES))
        self.assertEqual(f['inputs']['bars'], neural.WARMUP + 1)
        self.assertAlmostEqual(f['probabilities']['long_net'], 0.7)
        # decision and order carry the policy and the forecast id
        decision = st['decisions']['BTC_USDT']
        self.assertEqual(decision['decision'], 'entrada long')
        self.assertEqual((decision['policy'], decision['forecast_id']), (f'neural:{VERSION}', f['id']))
        entry = self.events(s, 'entry_decision')
        self.assertEqual(len(entry), 1)
        self.assertEqual((entry[0]['policy'], entry[0]['forecast_id']), (f'neural:{VERSION}', f['id']))
        orders = self.orders(s, 'futures')
        self.assertEqual([(o['origin'], o['status']) for o in orders], [('auto', 'filled')])
        self.assertLessEqual(datetime.fromisoformat(f['at']), datetime.fromisoformat(orders[0]['created_at']))
        self.assertTrue(orders[0]['payload']['stop_loss_price'] and orders[0]['payload']['take_profit_price'], 'Stop kept')
        # spot still decides with rules
        self.assertEqual(s.state()['markets']['spot']['decisions']['ETHUSDT']['policy'], 'mexc-rules-v1')
        # restart in the middle of the position
        for _ in range(5):
            self.tick(s, 60)
        self.assertTrue(s.engines['futures'].open_positions())
        n_journal = len(self.journal())
        s.close()
        again = self.service()
        self.assertEqual(again.selection['futures']['policy'], 'neural')
        self.assertEqual(len(again.forecast_logs['futures'].items), n_journal, 'Journal recovered from disk')
        self.tick(again)
        self.assertEqual(len(self.orders(again, 'futures')), 1, 'No re-submission after restart')
        self.assertTrue(again.engines['futures'].open_positions())
        for _ in range(11):
            self.tick(again, 60)
        self.assertFalse(again.engines['futures'].open_positions(), 'Exit at the forecast horizon')
        exits = self.events(again, 'exit_decision')
        self.assertEqual(len(exits), 1)
        self.assertEqual((exits[0]['reason'], exits[0]['policy']), ('horizon', f'neural:{VERSION}'))
        exit_order = [o for o in self.orders(again, 'futures') if o['origin'] == 'auto_exit']
        self.assertEqual([o['status'] for o in exit_order], ['filled'])
        # outcomes are appended later, never rewriting the forecast line
        for _ in range(3):
            self.tick(again, 60)
        resolved = {o['id']: o for o in self.outcomes()}
        self.assertIn(f['id'], resolved)
        self.assertEqual(resolved[f['id']]['status'], 'resuelto')
        self.assertEqual(self.journal()[0], f, 'Forecast line unchanged')
        self.assertGreaterEqual(again.state()['markets']['futures']['forecast_log']['resolved'], 1)

    def test_owner_pause_persists_and_blocks_policy_change_while_entries_on(self):
        s = self.service()
        self.select(s)
        self.tick(s)
        with self.assertRaises(RuleError):
            self.select(s, policy='rules')
        s.control('futures', 'pause')
        self.select(s, policy='rules')
        self.select(s)
        s.close()
        again = self.service()
        self.tick(again)
        self.assertFalse(again.engines['futures'].entries, 'Owner pause survives restart; autostart does not override it')
        self.assertEqual(again.selection['futures']['version'], VERSION)
        history = (self.root / 'runtime' / 'mexc' / 'policy-selection-history.jsonl').read_text(encoding='utf-8').splitlines()
        self.assertEqual(len(history), 3)

    def test_selection_requires_confirmation_and_spot_never_gets_futures_model(self):
        s = self.service()
        with self.assertRaises(RuleError):
            self.select(s, confirm=False)
        with self.assertRaises(RuleError) as ctx:
            self.select(s, market='spot')
        self.assertIn('no se usa un modelo de futuros para spot', str(ctx.exception))
        with self.assertRaises(RuleError):
            self.select(s, version='mexc-mlpcal-futures-unknown')

    def test_tampered_model_after_selection_blocks_entries_without_falling_back_to_rules(self):
        s = self.service()
        self.select(s)
        s.close()
        weights = self.package / 'long_net.joblib'
        weights.write_bytes(weights.read_bytes() + b'tamper')
        again = self.service()
        self.tick(again)
        st = again.state()['markets']['futures']
        self.assertFalse(st['decider']['loaded'])
        self.assertIn('Hash', st['decider']['error'])
        self.assertEqual(self.orders(again, 'futures'), [])
        self.assertIn('Modelo seleccionado no cargado', ' '.join(st['decisions']['BTC_USDT']['reasons']))
        self.assertEqual(st['decisions']['BTC_USDT']['policy'], f'neural:{VERSION}')
        self.assertEqual(self.journal(), [], 'No forecast without a verified model')

    def test_expired_forecast_is_not_acted_on(self):
        s = self.service()
        self.select(s)
        self.tick(s)
        made = s.forecasts['futures']['BTC_USDT']
        late = datetime.fromisoformat(made['expires_at']) + timedelta(seconds=1)
        quote = dict(bid=D('60000'), ask=D('60000.1'))
        self.assertIn('Pronóstico caducado', forecast.gates(made, quote, late, None))


class RealCandidateShapeTests(NeuralLiveBase):
    """Same shape as the real frozen candidate: no threshold passed the validation rule."""
    thresholds = dict(long_net=None, short_net=None)

    def test_null_thresholds_log_forecasts_but_never_trade(self):
        s = self.service()
        self.select(s)
        for _ in range(4):
            self.tick(s, 60)
        self.assertEqual(self.orders(s, 'futures'), [])
        self.assertEqual(len(self.journal()), 4, 'One forecast per closed bar, each journaled')
        reasons = ' '.join(s.state()['markets']['futures']['decisions']['BTC_USDT']['reasons'])
        self.assertIn('no abre posiciones', reasons)


if __name__ == '__main__':
    import unittest
    unittest.main()
