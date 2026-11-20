"""Risk profile of the OKX DEMO account: config/okx-demo.local.json (ignored by Git).

Created ONCE from the compatible fields of the MEXC simulation profile, then independent (editing MEXC never changes
OKX silently). Fields that do not apply are listed as differences for the owner to review.
"""
import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

D = Decimal
COPIED = ('per_entry_usd', 'max_open_positions', 'stop_loss_pct', 'take_profit_pct', 'max_hold_minutes', 'daily_loss_limit_enabled',
          'max_daily_loss')


MAX_PER_ENTRY = D(10)        # owner's hard limit: 10 USDT nominal + estimated fee per entry
MAX_POSITIONS = 10           # owner's hard limit: 10 simultaneous OKX positions
UNIVERSE_LIMITS = dict(spot=(0, 60), swap=(0, 60), refresh_minutes=(5, 240))


class ProfileError(ValueError):
    pass


def from_mexc(mexc_raw):
    raw = mexc_raw or {}
    fut, spot = raw.get('futures') or {}, raw.get('spot') or {}
    profile = dict(mode='okx_demo', version=1, **{k: raw.get(k) for k in COPIED},
                   spot=dict(enabled=bool(spot.get('enabled', True))),
                   swap=dict(enabled=bool(fut.get('enabled', True)), leverage=fut.get('leverage', 1), allow_short=bool(fut.get('allow_short', False))),
                   universe=dict(spot=15, swap=15, refresh_minutes=30),
                   created_from='config/mexc-sim.local.json (campos compatibles)', created_at=datetime.now(timezone.utc).isoformat())
    return profile


def differences(mexc_raw):
    raw = mexc_raw or {}
    out = [dict(field='virtual_capital / futures_allocation', mexc=f'{raw.get("virtual_capital")} / {raw.get("futures_allocation")} USDT virtuales locales',
                okx='No aplica: el saldo y el patrimonio vienen de la cuenta demo de OKX'),
           dict(field='spot.symbols / futures.symbols', mexc=', '.join((raw.get('spot') or {}).get('symbols') or []) or '—',
                okx='No aplica: universo OKX propio (instrumentos spot y perpetuos USDT disponibles en la cuenta demo)'),
           dict(field='futures.leverage', mexc=str((raw.get('futures') or {}).get('leverage')),
                okx='Se aplica en OKX con set-leverage en margen aislado; solo define el margen, no el presupuesto'),
           dict(field='auto_start_on_connect', mexc=str(raw.get('auto_start_on_connect')),
                okx='No aplica: las operaciones demo empiezan solo al pulsar «Iniciar operaciones demo»'),
           dict(field='Comisiones', mexc='Simuladas', okx='Tasas reales de la cuenta (GET /account/trade-fee)')]
    return out


def validate(raw):
    if not isinstance(raw, dict) or raw.get('mode') != 'okx_demo':
        raise ProfileError('El perfil OKX debe tener mode="okx_demo" (no existe modo real)')
    v = dict(mode='okx_demo')
    try:
        for k in ('per_entry_usd', 'stop_loss_pct', 'take_profit_pct'):
            v[k] = D(str(raw[k]))
    except (KeyError, ArithmeticError, TypeError):
        raise ProfileError('Faltan per_entry_usd, stop_loss_pct o take_profit_pct') from None
    for k in ('max_open_positions', 'max_hold_minutes'):
        if not isinstance(raw.get(k), int) or isinstance(raw.get(k), bool) or raw[k] < 1:
            raise ProfileError(f'{k} debe ser entero positivo')
        v[k] = raw[k]
    if not 0 < v['per_entry_usd'] <= MAX_PER_ENTRY:
        raise ProfileError(f'per_entry_usd debe estar entre 0 y {MAX_PER_ENTRY} USDT (nominal + comisión estimada)')
    if v['max_open_positions'] > MAX_POSITIONS:
        raise ProfileError(f'max_open_positions no puede superar {MAX_POSITIONS} posiciones simultáneas en OKX')
    if not 0 < v['stop_loss_pct'] < D('0.5'):
        raise ProfileError('stop_loss_pct es una fracción entre 0 y 0.5 (0.02 = 2 %)')
    if v['take_profit_pct'] < D('0.002'):
        raise ProfileError('take_profit_pct debe ser al menos 0.002 para cubrir comisiones')
    if not isinstance(raw.get('daily_loss_limit_enabled'), bool):
        raise ProfileError('daily_loss_limit_enabled debe ser verdadero o falso')
    v['daily_loss_limit_enabled'] = raw['daily_loss_limit_enabled']
    v['max_daily_loss'] = D(str(raw['max_daily_loss'])) if raw['daily_loss_limit_enabled'] else None
    if v['daily_loss_limit_enabled'] and not v['max_daily_loss'] > 0:
        raise ProfileError('max_daily_loss debe ser positiva si el límite diario está activo')
    swap, spot = raw.get('swap') or {}, raw.get('spot') or {}
    lever = swap.get('leverage')
    if not isinstance(lever, int) or isinstance(lever, bool) or not 1 <= lever <= 20:
        raise ProfileError('swap.leverage debe ser entero entre 1 y 20')
    if swap.get('enabled') and v['stop_loss_pct'] >= D(1) / lever * D('0.7'):
        raise ProfileError('Con ese apalancamiento el stop quedaría demasiado cerca de la liquidación')
    v['spot'] = dict(enabled=bool(spot.get('enabled')))
    v['swap'] = dict(enabled=bool(swap.get('enabled')), leverage=lever, allow_short=bool(swap.get('allow_short')))
    uni = raw.get('universe') or {}
    v['universe'] = universe_settings(uni)
    return v


def universe_settings(uni, strict=False):
    """Universe size per market and refresh interval within the technical limits. strict=True rejects instead of clamping."""
    out = {}
    for key, default in (('spot', 15), ('swap', 15), ('refresh_minutes', 30)):
        lo, hi = UNIVERSE_LIMITS[key]
        raw = (uni or {}).get(key, default)
        if isinstance(raw, bool):
            raise ProfileError(f'universe.{key} debe ser un entero')
        try:
            value = int(raw)
        except (TypeError, ValueError):
            raise ProfileError(f'universe.{key} debe ser un entero') from None
        if strict and not lo <= value <= hi:
            raise ProfileError(f'universe.{key} debe estar entre {lo} y {hi}')
        out[key] = max(lo, min(hi, value))
    return out


def load(path, mexc_path):
    path, mexc_path = Path(path), Path(mexc_path)
    try:
        mexc_raw = json.loads(mexc_path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        mexc_raw = None
    result = dict(path=str(path), raw=None, valid=None, error=None, differences=differences(mexc_raw), created=False)
    if not path.is_file():
        if mexc_raw is None:
            result['error'] = 'Perfil OKX pendiente: no hay perfil MEXC del que copiar los límites'
            return result
        save(path, from_mexc(mexc_raw))
        result['created'] = True
    try:
        raw = json.loads(path.read_text(encoding='utf-8-sig'))
        result['raw'] = raw
        result['valid'] = validate(raw)
    except (ValueError, ProfileError) as error:
        result['error'] = f'Perfil OKX inválido: {error}'
    return result


def save(path, raw):
    path = Path(path)
    if raw.get('mode') != 'okx_demo':
        raise ProfileError('mode debe ser okx_demo')
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        history = path.parent / 'okx-demo-history'
        history.mkdir(exist_ok=True)
        (history / f'{datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")}.local.json').write_bytes(path.read_bytes())   # *.local.json: ignored by Git
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(raw, indent=1, default=str), encoding='utf-8')
    os.replace(tmp, path)
