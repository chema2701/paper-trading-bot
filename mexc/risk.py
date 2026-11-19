"""Explicit, per-market risk configuration. Nothing here has a default value.

The file config/mexc-sim.local.json must be written by the owner. Until every
field of a market is set, that market's simulated session cannot start. The
only accepted mode is "simulated_local"; real trading is not implemented.
"""
import json
from dataclasses import dataclass
from pathlib import Path

from .rules import D, RuleError

SPOT_FIELDS = ('initial_quote_balance', 'quote_asset', 'max_order_quote', 'max_open_positions',
               'max_daily_loss_quote', 'order_ttl_seconds', 'symbols')
FUTURES_FIELDS = ('initial_margin_balance', 'settle_asset', 'max_leverage', 'max_position_notional',
                  'max_open_positions', 'max_daily_loss', 'order_ttl_seconds', 'require_stop_loss', 'symbols')


@dataclass(frozen=True)
class MarketRisk:
    market: str
    values: dict

    def __getattr__(self, name):
        try:
            return self.values[name]
        except KeyError:
            raise AttributeError(name) from None


def template():
    """What the owner must fill. Shown in the dashboard; never written automatically."""
    return dict(mode='simulated_local',
                spot={k: None for k in SPOT_FIELDS},
                futures={k: None for k in FUTURES_FIELDS})


def load(path):
    """Returns {'spot': MarketRisk|None, 'futures': MarketRisk|None, 'missing': {...}, 'error': str|None}."""
    path = Path(path)
    result = dict(spot=None, futures=None, missing=dict(spot=list(SPOT_FIELDS), futures=list(FUTURES_FIELDS)),
                  error=None, path=str(path))
    if not path.is_file():
        result['error'] = 'Configuración de riesgo MEXC ausente; ningún valor se asume por defecto'
        return result
    try:
        raw = json.loads(path.read_text(encoding='utf-8-sig'))
        if raw.get('mode') != 'simulated_local':
            raise RuleError('Solo se admite mode="simulated_local"; el trading real no está implementado')
        for market, fields in (('spot', SPOT_FIELDS), ('futures', FUTURES_FIELDS)):
            section = raw.get(market) or {}
            missing = [f for f in fields if section.get(f) in (None, '', [])]
            result['missing'][market] = missing
            if not missing:
                result[market] = MarketRisk(market, _validate(market, section))
    except (ValueError, RuleError, TypeError, AttributeError) as error:
        result.update(spot=None, futures=None, error=f'Configuración MEXC inválida: {error}')
    return result


def _validate(market, s):
    v = dict(s)
    positive = ['max_open_positions', 'order_ttl_seconds']
    if market == 'spot':
        for k in ('initial_quote_balance', 'max_order_quote', 'max_daily_loss_quote'):
            v[k] = D(s[k])
            if v[k] <= 0:
                raise RuleError(f'spot.{k} debe ser positivo')
    else:
        for k in ('initial_margin_balance', 'max_position_notional', 'max_daily_loss'):
            v[k] = D(s[k])
            if v[k] <= 0:
                raise RuleError(f'futures.{k} debe ser positivo')
        if not isinstance(s['max_leverage'], int) or s['max_leverage'] < 1:
            raise RuleError('futures.max_leverage debe ser entero >= 1 elegido por el propietario')
        if not isinstance(s['require_stop_loss'], bool):
            raise RuleError('futures.require_stop_loss debe ser true o false')
    for k in positive:
        if not isinstance(s[k], int) or s[k] < 1:
            raise RuleError(f'{market}.{k} debe ser entero positivo')
    if not isinstance(s['symbols'], list) or not all(isinstance(x, str) and x for x in s['symbols']):
        raise RuleError(f'{market}.symbols debe ser una lista de símbolos')
    return v
