"""Experimental, explicit and versioned rule policy for SIMULATED MEXC trading.

It is NOT a predictive model and produces no probabilities. It exists to exercise
the automatic entry/maintenance/exit path until a crypto model is properly
evaluated (see mexc.research). The frozen stock model is never used.

Entry (all conditions, on closed 1-minute bars of the same market):
  - at least WARMUP consecutive bars and the last closed bar not older than MAX_BAR_AGE
  - long:  close > EMA_FAST > EMA_SLOW and return over RET_BARS > 0
  - short (futures only, if allowed): close < EMA_FAST < EMA_SLOW and return < 0
  - spread <= MAX_SPREAD_BPS and RANGE_BARS high/low range <= MAX_RANGE (no erratic markets)
  - no cooldown after a recent exit on the same symbol
Exit (besides the stop / take-profit attached at entry):
  - time: position older than max_hold_minutes
  - reversal (after MIN_HOLD_FOR_REVERSAL): long close < EMA_FAST and 5-bar return < 0 (mirror for shorts)
"""
from datetime import timedelta
from decimal import Decimal, ROUND_DOWN, ROUND_UP

VERSION = 'mexc-rules-v1'
EMA_FAST, EMA_SLOW, WARMUP, RET_BARS, RANGE_BARS = 20, 50, 60, 15, 30
MAX_SPREAD_BPS = Decimal('5')
MAX_RANGE = Decimal('0.03')
MAX_BAR_AGE = timedelta(seconds=180)
COOLDOWN = timedelta(minutes=15)
MIN_HOLD_FOR_REVERSAL = timedelta(minutes=5)   # avoid fee churn on noise; stop/take stay active from entry
DESCRIPTION = dict(version=VERSION, kind='reglas experimentales, sin probabilidades', ema_fast=EMA_FAST, ema_slow=EMA_SLOW,
                   warmup_bars=WARMUP, return_bars=RET_BARS, max_spread_bps=str(MAX_SPREAD_BPS), max_range=str(MAX_RANGE),
                   range_bars=RANGE_BARS, cooldown_minutes=15, min_hold_for_reversal_minutes=5, stock_model_used=False)


def _ema(values, length):
    k = Decimal(2) / Decimal(length + 1)
    ema = values[0]
    for v in values[1:]:
        ema = v * k + ema * (1 - k)
    return ema


def _contiguous(bars):
    """Most recent run of consecutive 1-minute bars."""
    run = []
    for bar in reversed(bars):
        if run and run[-1]['open_time'] - bar['open_time'] != 60_000:
            break
        run.append(bar)
    return list(reversed(run))


def features(bars, now):
    run = _contiguous(bars)
    if len(run) < WARMUP:
        return None, f'Calentamiento: {len(run)}/{WARMUP} barras consecutivas'
    last_open = run[-1]['open_time']
    if now.timestamp() * 1000 - (last_open + 60_000) > MAX_BAR_AGE.total_seconds() * 1000:
        return None, 'Última barra cerrada demasiado antigua'
    closes = [Decimal(str(b['close'])) for b in run]
    window = run[-RANGE_BARS:]
    high, low = max(Decimal(str(b['high'])) for b in window), min(Decimal(str(b['low'])) for b in window)
    return dict(close=closes[-1], ema_fast=_ema(closes[-EMA_SLOW * 2:], EMA_FAST), ema_slow=_ema(closes[-EMA_SLOW * 2:], EMA_SLOW),
                ret=closes[-1] / closes[-1 - RET_BARS] - 1, ret5=closes[-1] / closes[-6] - 1,
                range=(high - low) / closes[-1], bar=last_open), None


def entry(bars, quote, now, allow_short, last_exit=None):
    """Returns (direction 'long'|'short'|None, reasons list, bar open time)."""
    f, problem = features(bars, now)
    if problem:
        return None, [problem], None
    reasons = []
    mid = (quote['bid'] + quote['ask']) / 2
    spread = (quote['ask'] - quote['bid']) / mid * 10_000
    if spread > MAX_SPREAD_BPS:
        reasons.append(f'Spread {spread:.2f} bps > {MAX_SPREAD_BPS}')
    if f['range'] > MAX_RANGE:
        reasons.append(f'Rango {RANGE_BARS}m {f["range"]:.4f} > {MAX_RANGE}')
    if last_exit and now - last_exit < COOLDOWN:
        reasons.append('Enfriamiento tras salida reciente')
    long = f['close'] > f['ema_fast'] > f['ema_slow'] and f['ret'] > 0
    short = allow_short and f['close'] < f['ema_fast'] < f['ema_slow'] and f['ret'] < 0
    if not (long or short):
        reasons.append('Sin tendencia definida (cierre/EMA20/EMA50/retorno 15m)')
    if reasons:
        return None, reasons, f['bar']
    return ('long' if long else 'short'), [f'Tendencia {"alcista" if long else "bajista"} confirmada; spread {spread:.2f} bps'], f['bar']


def exit_reason(direction, opened_at, bars, now, max_hold_minutes):
    if now - opened_at >= timedelta(minutes=max_hold_minutes):
        return 'time'
    if now - opened_at < MIN_HOLD_FOR_REVERSAL:
        return None
    f, problem = features(bars, now)
    if problem:
        return None
    if direction == 'long' and f['close'] < f['ema_fast'] and f['ret5'] < 0:
        return 'reversal'
    if direction == 'short' and f['close'] > f['ema_fast'] and f['ret5'] > 0:
        return 'reversal'
    return None


def levels(direction, price, stop_pct, take_pct, tick):
    """Stop rounded toward the entry (loss never above stop_pct); take rounded toward the entry too."""
    if direction == 'long':
        stop = (price * (1 - stop_pct) / tick).to_integral_value(ROUND_UP) * tick
        take = (price * (1 + take_pct) / tick).to_integral_value(ROUND_DOWN) * tick
    else:
        stop = (price * (1 + stop_pct) / tick).to_integral_value(ROUND_DOWN) * tick
        take = (price * (1 - take_pct) / tick).to_integral_value(ROUND_UP) * tick
    return stop, take
