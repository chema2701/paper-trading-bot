"""python -m viability [--status]: one step of every frozen prospective PAPER tracker (public GET only, own ledgers).

Safe to run at any time: it decides only closed UTC days not decided yet, never sends orders and never touches the
MEXC books or the OKX DEMO account. --status prints the state without fetching anything.
"""
import json
import sys
from pathlib import Path

from .forward import ViabilityService

ROOT = Path(__file__).resolve().parents[1]


def main(argv):
    service = ViabilityService(ROOT)
    try:
        states = [t.status() for t in service.trackers] if '--status' in argv else service.step_all()
        for s in states:
            print(json.dumps({k: s[k] for k in ('id', 'role', 'last_decision_day', 'decisions_by_origin', 'prospective_days', 'days_marked', 'trades', 'return_pct',
                                                 'reference_buy_and_hold', 'max_drawdown_pct', 'current_weights', 'last_error')}, ensure_ascii=False))
            if s['replay']['mismatches']:
                print('  REPETICIÓN CON DIFERENCIAS:', s['replay']['mismatches'][:3])
        return 1 if any(s['replay']['mismatches'] for s in states) else 0
    finally:
        service.close()


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
