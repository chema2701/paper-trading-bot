"""Daily strategy rules of viabilidad-v1, as pure functions on UTC daily closes (no I/O, no clock).

They are the SAME rules evaluated in backtests/viabilidad_v1/research.py; tests/test_viability_forward.py checks
that both produce identical targets on the same data. Input: {asset: [(day_start_ms, close), ...]} sorted by day.
Output: {asset: target exposure as a fraction of the market capital}; the sum of |weights| is <= 1.
"""
import math


def _ret(closes, lookback):
    if len(closes) <= lookback or closes[-1 - lookback] <= 0:
        return None
    return closes[-1] / closes[-1 - lookback] - 1


def tsmom(closes_by_asset, lookback_days, shorts):
    """F2: sign of the L-day return, 1/N per eligible asset (flat if not shortable and negative)."""
    out = {}
    n = len(closes_by_asset)                 # 1/N of the whole (listed) universe, as in research.py
    for a, c in closes_by_asset.items():
        r = _ret(c, lookback_days)
        s = 0.0 if r is None or r == 0 else (1.0 if r > 0 else (-1.0 if shorts else 0.0))
        out[a] = s / n
    return out


def tsmom_vol(closes_by_asset, lookback_days, target_vol_annual, shorts):
    """F3: F2 scaled by min(1, target / realised 30-day volatility, annualised with sqrt(365))."""
    base = tsmom(closes_by_asset, lookback_days, shorts)
    out = {}
    for a, w in base.items():
        c = closes_by_asset[a]
        if len(c) < 31:
            out[a] = 0.0
            continue
        rets = [c[i] / c[i - 1] - 1 for i in range(len(c) - 30, len(c))]
        mu = sum(rets) / 30
        sd = math.sqrt(sum((x - mu) ** 2 for x in rets) / 29) * math.sqrt(365)
        out[a] = w * (min(1.0, target_vol_annual / sd) if sd > 0 else 0.0)
    return out


def xs_momentum(closes_by_asset, lookback_days, k=3):
    """F4: top k by L-day return, only if > 0, weight 1/k each (rest in cash). Rebalanced weekly by the caller."""
    scored = []
    for a, c in closes_by_asset.items():
        r = _ret(c, lookback_days)
        if r is not None and r > 0:
            scored.append((r, a))
    scored.sort(key=lambda x: (-x[0], x[1]))
    chosen = {a for _, a in scored[:k]}
    return {a: (1.0 / k if a in chosen else 0.0) for a in closes_by_asset}


def _ema(values, span):
    k, out, e = 2 / (span + 1), [], None
    for v in values:
        e = v if e is None else v * k + e * (1 - k)          # pandas ewm(span, adjust=False)
        out.append(e)
    return out


def ema_trend(closes_by_asset, shorts):
    """F1 on daily closes: long when close > EMA20 > EMA50 and the 15-day return > 0; exit when close < EMA20 and the
    5-day return < 0 (mirror for shorts). Path dependent: the state machine is replayed over the whole history given."""
    out, n = {}, len(closes_by_asset)
    for a, c in closes_by_asset.items():
        e20, e50, p = _ema(c, 20), _ema(c, 50), 0.0
        for i in range(len(c)):
            if i < 60:                                         # warm-up: 60 earlier closes required
                p = 0.0
                continue
            r15, r5 = c[i] / c[i - 15] - 1, c[i] / c[i - 5] - 1
            if p > 0 and c[i] < e20[i] and r5 < 0:
                p = 0.0
            elif p < 0 and c[i] > e20[i] and r5 > 0:
                p = 0.0
            if p == 0:
                if c[i] > e20[i] > e50[i] and r15 > 0:
                    p = 1.0
                elif shorts and c[i] < e20[i] < e50[i] and r15 < 0:
                    p = -1.0
        out[a] = p / n
    return out


def carry(funding_by_asset, day_end_ms, threshold_annual, previous):
    """F5: per asset, ON when the trailing 7-day mean settled funding rate (annualised x 3 x 365) exceeds the threshold,
    OFF when it turns negative; needs >= 21 settlements in the window. Weight per leg = 1/N/2 (spot + perpetual margin).
    funding_by_asset: {asset: {settle_ms: rate}} known at day_end_ms; previous: {asset: bool} state of the day before."""
    out, state, n = {}, {}, len(funding_by_asset)
    for a, rates in funding_by_asset.items():
        window = [r for t, r in rates.items() if day_end_ms - 7 * 86_400_000 < t <= day_end_ms]
        on = bool(previous.get(a))
        if len(window) < 21:
            on = False
        else:
            v = sum(window) / len(window) * 3 * 365
            if not on and v > threshold_annual:
                on = True
            elif on and v < 0:
                on = False
        state[a] = on
        out[a] = (1.0 / n / 2) if on else 0.0
    return out, state


def is_rebalance_day(family, day_start_ms):
    """F4 decides on the Sunday daily close (in force from Monday 00:00 UTC); the others every day."""
    if family != 'F4_xs_mom':
        return True
    weekday = (day_start_ms // 86_400_000 + 3) % 7          # 1970-01-01 was a Thursday → Monday = 0
    return weekday == 6


def targets(family, params, closes_by_asset, shorts):
    if family == 'F2_tsmom':
        return tsmom(closes_by_asset, params['lookback_days'], shorts)
    if family == 'F3_tsmom_vol':
        return tsmom_vol(closes_by_asset, params['lookback_days'], params['target_vol_annual'], shorts)
    if family == 'F4_xs_mom':
        return xs_momentum(closes_by_asset, params['lookback_days'])
    if family == 'F1_ema_lenta':
        return ema_trend(closes_by_asset, shorts)
    if family == 'buy_and_hold':
        return {a: 1.0 / len(closes_by_asset) for a in closes_by_asset} if closes_by_asset else {}
    raise ValueError(f'Familia no admitida en el seguimiento diario: {family}')
