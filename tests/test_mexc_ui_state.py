"""Runs the mexc.js DOM test against a state produced by the real MexcService (fixture model, simulated venue)."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

from test_mexc_neural_live import NeuralLiveBase

ROOT = Path(__file__).resolve().parents[1]


class MexcUiStateTest(NeuralLiveBase):
    @unittest.skipUnless(shutil.which('node'), 'node no disponible')
    def test_dom_renders_deciders_forecasts_and_requires_confirmation(self):
        s = self.service()
        self.select(s)
        self.tick(s)
        path = self.root / 'state.json'
        path.write_text(json.dumps(s.state(), default=str), encoding='utf-8')
        run = subprocess.run(['node', 'tests/test_mexc_ui.js', str(path)], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('mexc UI DOM: OK', run.stdout)


if __name__ == '__main__':
    unittest.main()
