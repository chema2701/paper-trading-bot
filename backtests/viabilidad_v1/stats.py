"""Hit-rate uncertainty and break-even hit rate, derived from stored results only (no backtest is run here).

wilson(k, n)                  Wilson score interval (95 % by default) for k successes in n trials.
wilson_from_rate(rate, n, d)  The stored results keep the hit rate rounded to d decimals, not the count of wins, so the
                              interval is widened to cover every count compatible with that rounding: the lower bound
                              uses the smallest such count and the upper bound the largest. Conservative by construction.
breakeven_hit(take, stop, c)  Hit rate at which a trade that only exits at its take-profit (+take) or stop (-stop) has zero
                              expectancy after a round-trip cost c (all as fractions of the entry price):
                              p * take - (1 - p) * stop - c = 0  ->  p = (stop + c) / (take + stop).
"""
import math


def wilson(k, n, z=1.959963984540054):
    if n <= 0 or not 0 <= k <= n:
        raise ValueError('wilson: se necesita 0 <= k <= n y n > 0')
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, centre - half), min(1.0, centre + half)


def wilson_from_rate(rate, n, decimals=3):
    eps = 0.5 * 10 ** -decimals
    k_low = max(0, math.ceil((rate - eps) * n - 1e-9))
    k_high = min(n, math.floor((rate + eps) * n + 1e-9))
    if k_low > k_high:
        raise ValueError('wilson_from_rate: ninguna cuenta entera es compatible con el acierto redondeado')
    return wilson(k_low, n)[0], wilson(k_high, n)[1]


def breakeven_hit(take, stop, cost):
    if take <= 0 or stop <= 0 or cost < 0:
        raise ValueError('breakeven_hit: objetivo y stop positivos, costo no negativo')
    return (stop + cost) / (take + stop)
