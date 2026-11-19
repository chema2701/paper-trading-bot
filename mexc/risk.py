"""Simulation configuration v2: ONE virtual capital shared by spot and futures.

The owner completes it from the dashboard (or config/mexc-sim.local.json). Nothing
is assumed: until every field is set, no simulated session starts. The only mode is
"simulated_local"; real trading is not implemented.

Budget without duplication:
  spot book    = virtual_capital - futures_allocation
  futures book = futures_allocation (simulated margin wallet)
  max_open_positions and max_daily_loss are GLOBAL across both markets.
Per entry: spot spends per_entry_usd (fee included); futures commits per_entry_usd
of margin plus fee, so exposure = margin x leverage.
"""
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from .rules import D, RuleError

TOP = ('virtual_capital', 'futures_allocation', 'per_entry_usd', 'max_open_positions', 'stop_loss_pct',
       'take_profit_pct', 'max_hold_minutes', 'max_daily_loss', 'auto_start_on_connect')
SPOT = ('enabled', 'symbols')
FUTURES = ('enabled', 'symbols', 'leverage', 'allow_short')
ORDER_TTL_SECONDS = 120            # policy constant: automatic orders are marketable; limit leftovers expire
MIN_TAKE_PCT = Decimal('0.002')    # must exceed a simulated round trip (2 x 0.05% taker) plus spread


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
    return dict(mode='simulated_local', version=2, **{k: None for k in TOP},
                spot=dict(enabled=None, symbols=[]), futures=dict(enabled=None, symbols=[], leverage=None, allow_short=None))


def missing(raw):
    out = [k for k in TOP if raw.get(k) in (None, '')]
    for market, fields in (('spot', SPOT), ('futures', FUTURES)):
        section = raw.get(market) or {}
        out += [f'{market}.{k}' for k in fields if section.get(k) in (None, '')]
        if section.get('enabled') and not section.get('symbols'):
            out.append(f'{market}.symbols')
    return out


def validate(raw):
    """Returns normalized dict or raises RuleError. Does not assume any value."""
    if not isinstance(raw, dict) or raw.get('mode') != 'simulated_local':
        raise RuleError('Solo se admite mode="simulated_local"; el trading real no está implementado')
    gaps = missing(raw)
    if gaps:
        raise RuleError('Faltan: ' + ', '.join(gaps))
    v = dict(mode='simulated_local', version=2)
    for k in ('virtual_capital', 'futures_allocation', 'per_entry_usd', 'stop_loss_pct', 'take_profit_pct', 'max_daily_loss'):
        v[k] = D(raw[k])
    for k in ('max_open_positions', 'max_hold_minutes'):
        if not isinstance(raw[k], int) or isinstance(raw[k], bool) or raw[k] < 1:
            raise RuleError(f'{k} debe ser entero positivo')
        v[k] = raw[k]
    if not isinstance(raw['auto_start_on_connect'], bool):
        raise RuleError('auto_start_on_connect debe ser verdadero o falso')
    v['auto_start_on_connect'] = raw['auto_start_on_connect']
    if v['virtual_capital'] <= 0 or not 0 <= v['futures_allocation'] <= v['virtual_capital']:
        raise RuleError('futures_allocation debe estar entre 0 y el capital virtual')
    if v['per_entry_usd'] <= 0:
        raise RuleError('per_entry_usd debe ser positivo')
    if not 0 < v['stop_loss_pct'] < Decimal('0.5'):
        raise RuleError('stop_loss_pct debe estar entre 0 y 0.5 (fracción, p. ej. 0.02)')
    if v['take_profit_pct'] < MIN_TAKE_PCT:
        raise RuleError(f'take_profit_pct debe ser al menos {MIN_TAKE_PCT} para cubrir costos simulados')
    if not 0 < v['max_daily_loss'] <= v['virtual_capital']:
        raise RuleError('max_daily_loss debe ser positiva y no mayor que el capital virtual')
    if v['max_hold_minutes'] > 1440:
        raise RuleError('max_hold_minutes no puede superar 1440')
    for market, suffix in (('spot', 'USDT'), ('futures', '_USDT')):
        s = raw[market]
        if not isinstance(s['enabled'], bool):
            raise RuleError(f'{market}.enabled debe ser verdadero o falso')
        symbols = s['symbols']
        if not isinstance(symbols, list) or not all(isinstance(x, str) and x.isascii() and x.upper() == x and x.endswith(suffix) for x in symbols):
            raise RuleError(f'{market}.symbols: lista de símbolos en mayúsculas terminados en {suffix}')
        if len(set(symbols)) != len(symbols) or len(symbols) > 20:
            raise RuleError(f'{market}.symbols sin repetidos y como máximo 20')
        v[market] = dict(enabled=s['enabled'], symbols=list(symbols))
    f = raw['futures']
    if not isinstance(f['leverage'], int) or isinstance(f['leverage'], bool) or f['leverage'] < 1:
        raise RuleError('futures.leverage debe ser entero >= 1 elegido por el propietario')
    if not isinstance(f['allow_short'], bool):
        raise RuleError('futures.allow_short debe ser verdadero o falso')
    v['futures'].update(leverage=f['leverage'], allow_short=f['allow_short'])
    if v['futures']['enabled']:
        # The stop must trigger well before an isolated liquidation (~1/leverage away).
        if v['stop_loss_pct'] >= Decimal(1) / f['leverage'] * Decimal('0.7'):
            raise RuleError('Con ese apalancamiento el stop quedaría demasiado cerca de la liquidación; reduce stop o apalancamiento')
        if v['futures_allocation'] < v['per_entry_usd']:
            raise RuleError('futures_allocation menor que el importe por entrada')
    if v['spot']['enabled'] and v['virtual_capital'] - v['futures_allocation'] < v['per_entry_usd']:
        raise RuleError('El capital spot (capital - futures_allocation) es menor que el importe por entrada')
    return v


def markets(v):
    """Per-market views consumed by the engines (global limits are enforced by the service too)."""
    common = dict(max_open_positions=v['max_open_positions'], order_ttl_seconds=ORDER_TTL_SECONDS,
                  stop_loss_pct=v['stop_loss_pct'], take_profit_pct=v['take_profit_pct'],
                  max_hold_minutes=v['max_hold_minutes'], per_entry_usd=v['per_entry_usd'])
    spot = MarketRisk('spot', dict(common, initial_quote_balance=v['virtual_capital'] - v['futures_allocation'],
                      quote_asset='USDT', max_order_quote=v['per_entry_usd'], max_daily_loss_quote=v['max_daily_loss'],
                      symbols=v['spot']['symbols'], enabled=v['spot']['enabled']))
    leverage = v['futures']['leverage']
    futures = MarketRisk('futures', dict(common, initial_margin_balance=v['futures_allocation'], settle_asset='USDT',
                         max_leverage=leverage, leverage=leverage, max_position_notional=v['per_entry_usd'] * leverage,
                         max_daily_loss=v['max_daily_loss'], require_stop_loss=True, allow_short=v['futures']['allow_short'],
                         symbols=v['futures']['symbols'], enabled=v['futures']['enabled']))
    return spot, futures


def load(path):
    path = Path(path)
    result = dict(raw=None, valid=None, spot=None, futures=None, missing=list(TOP), error=None, path=str(path), auto_start=False)
    if not path.is_file():
        result['error'] = 'Configuración de simulación MEXC pendiente; complétala desde el dashboard'
        return result
    try:
        raw = json.loads(path.read_text(encoding='utf-8-sig'))
        result['raw'] = raw
        result['missing'] = missing(raw) if isinstance(raw, dict) else list(TOP)
        valid = validate(raw)
        spot, futures = markets(valid)
        result.update(valid=valid, spot=spot if valid['spot']['enabled'] else None,
                      futures=futures if valid['futures']['enabled'] else None, missing=[],
                      auto_start=valid['auto_start_on_connect'])
    except (ValueError, RuleError, TypeError, AttributeError, KeyError) as error:
        result['error'] = f'Configuración MEXC inválida: {error}'
    return result


def save(path, raw, history_dir):
    """Validate, keep the previous file in history, then replace atomically."""
    valid = validate(raw)
    path, history_dir = Path(path), Path(history_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        history_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        (history_dir / f'mexc-sim-{stamp}.json').write_bytes(path.read_bytes())
    tmp = path.with_name(path.name + '.tmp')
    with open(tmp, 'w', encoding='utf-8') as handle:
        handle.write(json.dumps(raw, indent=1, ensure_ascii=False))
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    return valid
