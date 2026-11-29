"""Complementary indicators for the research of «Análisis del bot» (ATR, ADX, relative volume, RSI).

Definitions (Wilder, «New Concepts in Technical Trading Systems», 1978; the same formulas are mirrored in
integrated/static/terminal.js, PaperAnalysis._calc, and both are cross-checked by tests/test_indicators_v1.py):
  TR_t   = max(high_t - low_t, |high_t - close_{t-1}|, |low_t - close_{t-1}|)            (needs the previous close)
  ATR_n  = mean of the first n TR, then ATR_t = (ATR_{t-1} * (n - 1) + TR_t) / n           first value at index n
  +DM_t  = up if up > down and up > 0 else 0, with up = high_t - high_{t-1}, down = low_{t-1} - low_t;  -DM mirrored
  Wilder sums S_t = S_{t-1} - S_{t-1} / n + x_t (first = sum of the first n values) for TR, +DM and -DM
  +DI = 100 * S(+DM) / S(TR), -DI likewise, DX = 100 * |+DI - -DI| / (+DI + -DI)
  ADX_n  = mean of the first n DX, then Wilder smoothing                                    first value at index 2n - 1
  RVOL_n = volume_t / mean(volume_{t-n} .. volume_{t-1})                                    first value at index n
  RSI_n  = Wilder RSI on closes                                                              first value at index n
Every series is computed per run of consecutive bars: a gap (missing minute) restarts the warm-up, so no value
spans a hole. Missing values are None («Datos insuficientes»); nothing is interpolated.
"""


def runs(times, step_ms):
    """Index ranges [start, end) of consecutive bars."""
    out, start = [], 0
    for i in range(1, len(times)):
        if times[i] - times[i - 1] != step_ms:
            out.append((start, i))
            start = i
    if times:
        out.append((start, len(times)))
    return out


def _per_run(fn, times, step_ms, *cols):
    n = len(times)
    out = [None] * n
    for a, b in runs(times, step_ms):
        part = fn(*[c[a:b] for c in cols])
        out[a:b] = part
    return out


def atr(high, low, close, n=14):
    m = len(close)
    out = [None] * m
    if m <= n:
        return out
    tr = [None] + [max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1])) for i in range(1, m)]
    value = sum(tr[1:n + 1]) / n
    out[n] = value
    for i in range(n + 1, m):
        value = (value * (n - 1) + tr[i]) / n
        out[i] = value
    return out


def adx(high, low, close, n=14):
    """Returns (adx, plus_di, minus_di)."""
    m = len(close)
    a, p, q = [None] * m, [None] * m, [None] * m
    if m <= n:
        return a, p, q
    tr, pdm, mdm = [0.0] * m, [0.0] * m, [0.0] * m
    for i in range(1, m):
        up, down = high[i] - high[i - 1], low[i - 1] - low[i]
        pdm[i] = up if up > down and up > 0 else 0.0
        mdm[i] = down if down > up and down > 0 else 0.0
        tr[i] = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
    s_tr, s_p, s_m = sum(tr[1:n + 1]), sum(pdm[1:n + 1]), sum(mdm[1:n + 1])
    dx = [None] * m
    for i in range(n, m):
        if i > n:
            s_tr, s_p, s_m = s_tr - s_tr / n + tr[i], s_p - s_p / n + pdm[i], s_m - s_m / n + mdm[i]
        if s_tr == 0:
            continue
        pi, mi = 100 * s_p / s_tr, 100 * s_m / s_tr
        p[i], q[i] = pi, mi
        dx[i] = 0.0 if pi + mi == 0 else 100 * abs(pi - mi) / (pi + mi)
    first = 2 * n - 1
    if m <= first or any(dx[j] is None for j in range(n, first + 1)):
        return a, p, q
    value = sum(dx[n:first + 1]) / n
    a[first] = value
    for i in range(first + 1, m):
        if dx[i] is None:
            break
        value = (value * (n - 1) + dx[i]) / n
        a[i] = value
    return a, p, q


def rvol(volume, n=20):
    m = len(volume)
    out = [None] * m
    for i in range(n, m):
        base = sum(volume[i - n:i]) / n
        out[i] = None if base <= 0 else volume[i] / base
    return out


def rsi(close, n=14):
    m = len(close)
    out = [None] * m
    if m < n + 1:
        return out
    g = l = 0.0
    for i in range(1, n + 1):
        d = close[i] - close[i - 1]
        g, l = g + max(d, 0), l + max(-d, 0)
    g, l = g / n, l / n

    def val():
        return (50.0 if g == 0 else 100.0) if l == 0 else 100 - 100 / (1 + g / l)
    out[n] = val()
    for i in range(n + 1, m):
        d = close[i] - close[i - 1]
        g, l = (g * (n - 1) + max(d, 0)) / n, (l * (n - 1) + max(-d, 0)) / n
        out[i] = val()
    return out


def all_series(bars, step_ms=60_000, n_atr=14, n_adx=14, n_rvol=20, n_rsi=14):
    """bars: dicts open_time/high/low/close/volume (closed bars, sorted). Indicators per consecutive run."""
    t = [b['open_time'] for b in bars]
    h, lo, c, v = ([float(b[k]) for b in bars] for k in ('high', 'low', 'close', 'volume'))
    adx_runs = [None] * len(t), [None] * len(t), [None] * len(t)
    for a, b in runs(t, step_ms):
        x, p, q = adx(h[a:b], lo[a:b], c[a:b], n_adx)
        adx_runs[0][a:b], adx_runs[1][a:b], adx_runs[2][a:b] = x, p, q
    return dict(atr=_per_run(lambda H, L, C: atr(H, L, C, n_atr), t, step_ms, h, lo, c),
                adx=adx_runs[0], plus_di=adx_runs[1], minus_di=adx_runs[2],
                rvol=_per_run(lambda V: rvol(V, n_rvol), t, step_ms, v),
                rsi=_per_run(lambda C: rsi(C, n_rsi), t, step_ms, c))
