"""Manual activation readiness with the synthetic broker (no external network).

Covers the opening-warmup case: the session is activated while bars are recent
but the frozen model still has no valid forecast (21-bar warmup). Activation
must hold, send nothing, not auto-pause, and become usable once forecasts exist.
Reading screens must never create orders, cancellations or training.
"""
import unittest

import test_integrated_http

READS = ('/api/state', '/api/workspace', '/api/activity', '/api/history/AAPL', '/neural/api/state', '/')


_base = test_integrated_http.HTTPTests


class ActivationReadinessTests(unittest.TestCase):
    # Reuse the real-HTTP synthetic fixture without re-running its own tests.
    setUp, cleanup, request, login, control = _base.setUp, _base.cleanup, _base.request, _base.login, _base.control

    def external_calls(self):
        return len(self.provider.posts), len(self.provider.patches), len(self.provider.deletes)

    def read_everything(self):
        before = self.external_calls()
        statuses = {path: self.request(path)[0] for path in READS}
        self.assertEqual(self.external_calls(), before, 'A read-only screen produced a broker call')
        self.assertNotEqual(self.service.learning_job.get('state'), 'running', 'A read started training')
        return statuses

    def test_warmup_activation_waits_without_orders_then_pause_manage_stop(self):
        signals = dict(self.provider.fixture_signals)
        self.provider.fixture_signals = {}          # opening warmup: no valid forecast yet
        self.login()
        self.assertEqual(self.control('observe')[0], 200)
        status, body, _ = self.control('preflight')
        self.assertEqual(status, 200)
        failed = [c['name'] for c in body['checks'] if not c['ok']]
        self.assertEqual(failed, [], failed)
        self.assertEqual(self.control('start')[0], 200)
        self.assertTrue(self.engine.entries and self.engine.management)
        for _ in range(3):
            self.service.tick()
        self.assertEqual(self.external_calls(), (0, 0, 0), 'Warmup without forecasts must not send orders')
        self.assertTrue(self.engine.entries, 'Activation must not auto-pause for lack of forecasts')
        self.assertIsNotNone(self.engine.session)
        self.assertIsNone(self.service.last_error)
        ranking = self.service.execution['ranking']
        self.assertTrue(ranking and all(r['decision'] in {'esperar', 'referencia'} for r in ranking))
        self.assertEqual(self.read_everything()['/api/state'], 200)

        self.provider.fixture_signals = signals     # forecasts become available
        self.service.tick()
        self.assertEqual(len(self.provider.posts), 1, 'Same activation must work once a forecast exists')
        self.assertNotIn('SPY', [p.get('symbol') for p in self.provider.posts])
        self.assertLessEqual(float(self.provider.posts[0].get('notional') or 0), 10)

        self.assertEqual(self.control('pause')[0], 200)
        self.assertFalse(self.engine.entries)
        self.assertTrue(self.engine.management)
        posts = len(self.provider.posts)
        self.service.tick()
        self.read_everything()
        self.assertEqual(len(self.provider.posts), posts, 'Paused entries must not buy')

        self.assertEqual(self.control('stop')[0], 200)
        self.assertIsNone(self.engine.session)
        self.assertFalse(self.engine.entries)
        deletes = len(self.provider.deletes)
        self.read_everything()
        self.assertEqual(len(self.provider.deletes), deletes, 'Stop must not cancel provider orders')

        self.login()
        self.assertEqual(self.control('manage', 'manage-after-stop-12345')[0], 200)
        self.assertTrue(self.engine.management)
        self.assertFalse(self.engine.entries, 'Exits-only recovery must never enable buys')
        self.assertEqual(self.control('stop', 'stop-final-1234567890')[0], 200)

    def test_start_rejected_when_preflight_fails_and_get_never_activates(self):
        self.login()
        self.read_everything()
        self.assertIsNone(self.engine.session)
        self.provider.open = False
        self.control('observe')
        status, body, _ = self.control('start')
        self.assertEqual(status, 409)
        self.assertFalse(self.engine.entries)
        self.assertEqual(self.external_calls(), (0, 0, 0))


del _base  # keep the loader from collecting the reused base class twice

if __name__ == '__main__':
    unittest.main()
