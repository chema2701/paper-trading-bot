"""Dumps a state/chart/equity/inspect produced by the REAL service (spot + futures positions, entry and exit markers,
a real fitted network) and runs the terminal DOM test against it. Not a visual approval."""
import json
import shutil
import subprocess
import unittest
from decimal import Decimal
from pathlib import Path

from test_mexc_terminal import RealNetworkInspectionTests, make_real_package

ROOT = Path(__file__).resolve().parents[1]


class TerminalUiState(RealNetworkInspectionTests):
    @unittest.skipUnless(shutil.which('node'), 'node no disponible')
    def test_terminal_dom_with_real_service_state(self):
        make_real_package(self.root / 'runtime' / 'mexc' / 'models', dict(long_net=0.6, short_net=None))
        s = self.service()
        self.tick(s)
        for _ in range(3):
            self.tick(s, 31)
        qty = s.engines['futures']._position('BTC_USDT', 'long')['vol']
        s.order('futures', 'close-btc-manual-000001', dict(symbol='BTC_USDT', side=4, type=5, vol=str(qty)))
        self.tick(s, 31)
        out = self.root / 'ui'
        out.mkdir()
        state = s.state()
        self.assertTrue({p['market'] for p in state['portfolio']['positions']} == {'spot', 'futures'})
        (out / 'state.json').write_text(json.dumps(state, default=str), encoding='utf-8')
        chart = s.chart('futures', 'BTC_USDT', '1h')
        self.assertEqual([m['action'] for m in chart['markers']], ['entrada', 'salida'])
        (out / 'chart.json').write_text(json.dumps(chart, default=str), encoding='utf-8')
        other = s.chart('futures', 'AAA_USDT', '1h')
        (out / 'chart-open.json').write_text(json.dumps(other, default=str), encoding='utf-8')
        (out / 'equity.json').write_text(json.dumps(s.equity_series(24), default=str), encoding='utf-8')
        (out / 'inspect.json').write_text(json.dumps(s.inspect('futures', 'BTC_USDT'), default=str), encoding='utf-8')
        import os
        if os.environ.get('DEBUG_DUMP'):
            shutil.copytree(out, os.environ['DEBUG_DUMP'], dirs_exist_ok=True)
        run = subprocess.run(['node', 'tests/test_terminal_ui.js', str(out)], cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('terminal UI DOM: OK', run.stdout)


if __name__ == '__main__':
    unittest.main()
