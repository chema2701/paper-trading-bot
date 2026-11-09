import hashlib
import json
import platform
from pathlib import Path

import numpy as np
import pandas as pd

VERSION = 'minute-probability-v1'
UNIVERSE = 'SPY QQQ DIA IWM VTI VOO IVV RSP XLK XLF XLE XLV XLI XLP XLY XLU XLB XLRE XLC TLT IEF SHY BND GLD IAU SLV USO AAPL MSFT NVDA AMZN GOOGL META BRK.B JPM V MA UNH JNJ PG HD COST WMT KO PEP'.split()


class ResearchError(RuntimeError):
    """Safe, actionable message; never contains credentials or remote bodies."""


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def save_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=True, allow_nan=False, default=str) + '\n', encoding='utf-8')


def load_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def utc(value):
    result = pd.Timestamp(value)
    if result.tzinfo is None:
        raise ResearchError('Timestamp must include timezone (UTC recommended).')
    return result.tz_convert('UTC')


def versions():
    import importlib.metadata
    packages = ['numpy', 'pandas', 'scikit-learn', 'joblib', 'exchange-calendars', 'tzdata']
    return dict(python=platform.python_version(), platform=platform.platform(),
                packages={p: importlib.metadata.version(p) for p in packages}, device='CPU')


def validate_config(cfg):
    if cfg['version'] != VERSION or cfg['feed'] not in ('iex', 'sip'):
        raise ResearchError('Unsupported research version or explicit feed.')
    if cfg['universe'] != UNIVERSE:
        raise ResearchError('Keep the 45-symbol universe; eligibility is determined using training only.')
    if cfg['horizon_minutes'] != 5 or cfg['bar_minutes'] != 1:
        raise ResearchError('v1 requires closed 1-minute bars and a 5-minute forecast horizon.')
    if cfg['availability_delay_seconds'] != 1 or cfg['execution_delay_bars'] != 1:
        raise ResearchError('v1 fixes availability delay at 1 second and execution delay at one full minute.')
    if not 0 < cfg['max_fit_rows'] or cfg['thresholds'][-1] != 1.01:
        raise ResearchError('Require positive fit cap and explicit no-trade candidate 1.01.')
    costs = cfg['costs']
    if set(costs) != {'spread_bps', 'slippage_bps_per_side', 'fee_bps_per_side'}:
        raise ResearchError('Declare spread, slippage and fees explicitly.')
    if any(not isinstance(v, (int, float)) or not np.isfinite(v) or not 0 <= v < 100 for v in costs.values()):
        raise ResearchError('Invalid costs.')
    risk = cfg['simulation']
    if (not 0 < risk['entry_usd'] <= 10 or not 1 <= risk['max_positions'] <= 10
            or risk['initial_cash_usd'] <= 0 or risk['daily_loss_enabled'] is not False
            or not 0 < risk['stop_fraction'] <= .02 or risk['existing_position_slots'] < 0
            or risk['existing_position_slots'] > 10):
        raise ResearchError('Simulation risk profile invalid.')
    return cfg


def cost_rates(cfg, multiplier=1.):
    c = cfg['costs']
    impact = multiplier * (c['spread_bps'] / 2 + c['slippage_bps_per_side']) / 10000
    fee = multiplier * c['fee_bps_per_side'] / 10000
    return impact, fee