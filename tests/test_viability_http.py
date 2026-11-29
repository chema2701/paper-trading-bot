"""GET /api/viability on the real local HTTP server: requires a session, read-only, serves viability.js. No network."""
import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
import test_integrated_http as base  # noqa: E402
from test_viability_forward import Clock, FakeMarket  # noqa: E402
from viability import forward  # noqa: E402


class ViabilityHTTP(unittest.TestCase):
    # reuse the real-server harness without re-running its own tests
    cleanup, request, login = base.HTTPTests.cleanup, base.HTTPTests.request, base.HTTPTests.login

    def setUp(self):
        base.HTTPTests.setUp(self)
        self.vdir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.vdir, True)
        frozen = dict(protocol=dict(name='viabilidad-v1'), summary=[dict(market='mexc_spot', best='F4', test_ann=-0.1, ci95='[-80 %, +50 %]',
                      test_dd=0.5, verdict='no cumple')], recommendation='No operar con dinero real.',
                      strategies=[dict(id='http-test', family='F4_xs_mom', params=dict(lookback_days=28), market='mexc_futures',
                                       assets=['BTC', 'ETH', 'SOL', 'XRP'], shorts=False, fee_per_side=0.0005, slippage_per_side=0.0002,
                                       frozen_at='2026-11-20T00:00:00+00:00', prospective_acceptance=dict(min_days=90, min_trades=20, rule='prueba'))])
        (self.vdir / 'frozen.json').write_text(json.dumps(frozen), encoding='utf-8')
        clock = Clock(datetime(2026, 11, 20, 0, 30, tzinfo=timezone.utc))
        self.viability = forward.ViabilityService(self.vdir, FakeMarket(clock), clock, frozen_path=self.vdir / 'frozen.json')
        self.addCleanup(self.viability.close)
        self.viability.step_all()

    def test_requires_session_and_is_read_only(self):
        self.server.viability = self.viability
        self.assertEqual(self.request('/api/viability')[0], 401)
        self.login()
        status, data, _ = self.request('/api/viability')
        self.assertEqual(status, 200)
        self.assertFalse(data['real_money'])
        self.assertEqual(data['strategies'][0]['id'], 'http-test')
        self.assertEqual(data['strategies'][0]['replay']['mismatches'], [])
        self.assertNotEqual(self.request('/api/viability', 'POST', {})[0], 200)

    def test_not_configured_is_404_and_static_module_served(self):
        self.login()
        self.assertEqual(self.request('/api/viability')[0], 404)
        status, body, headers = self.request('/viability.js')
        self.assertEqual(status, 200)
        self.assertIn(b"api('/api/viability')", body)
        self.assertNotIn(b"'POST'", body)


if __name__ == '__main__':
    unittest.main()
