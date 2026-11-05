"""Explicit ranking rules; scores compare observations, never predict returns."""
import math
import statistics
from datetime import datetime, timezone

from broker.alpaca_paper import PaperError, number
from multiasset.provider import instant


def quote_info(quote, at, max_age):
    if not isinstance(quote, dict):
        raise PaperError('Cotización ausente')
    age = (at - instant(quote.get('t'))).total_seconds()
    bid, ask = number(quote.get('bp')), number(quote.get('ap'))
    if age < -5 or age > max_age:
        raise PaperError('Cotización antigua o futura')
    if bid <= 0 or ask < bid or number(quote.get('bs', 0)) <= 0 or number(quote.get('as', 0)) <= 0:
        raise PaperError('Cotización sin liquidez verificable')
    return dict(age_seconds=round(age, 2), bid=str(bid), ask=str(ask),
                spread_bps=float((ask - bid) / ((ask + bid) / 2) * 10000), timestamp=quote['t'])


def rank(settings, assets, bars, quotes, market, at=None, clock=None):
    clock = clock or ((lambda: at) if at is not None else lambda: datetime.now(timezone.utc))
    rules = settings.rules
    rows = []
    for symbol in settings.universe:
        at = clock()
        row = dict(symbol=symbol, decision='esperar', score=0, reasons=[], metrics={},
                   source='Alpaca/' + settings.feed, observed_at=at.isoformat(),
                   bar_date=None, bar_age_seconds=None, quote_timestamp=None, age_seconds=None,
                   strategy=rules['version'], configuration=settings.fingerprint)
        rows.append(row)
        if symbol not in assets:
            row.update(decision='descartar', reasons=['No disponible como us_equity activo, negociable y cotizado en bolsa de EE. UU.'])
            continue
        try:
            observations = bars.get(symbol, [])
            dates = [instant(b['t']).date().isoformat() for b in observations]
            if dates != sorted(set(dates)) or any(d > market['last_complete'] for d in dates):
                raise PaperError('Barras duplicadas, desordenadas o de sesión incompleta')
            needed = rules['slow'] + 5
            if len(observations) < needed:
                raise PaperError('Historial insuficiente')
            expected = market['sessions'][-needed:]
            if dates[-needed:] != expected:
                raise PaperError('Barras antiguas o faltan sesiones del calendario Alpaca')
            closes = [float(number(b['c'])) for b in observations[-needed:]]
            volumes = [float(number(b['v'])) for b in observations[-needed:]]
            if any(c <= 0 or not math.isfinite(c) for c in closes) or any(v < 0 or not math.isfinite(v) for v in volumes):
                raise PaperError('Precios/volúmenes inválidos')
            row['bar_date'] = dates[-1]
            at = clock()  # Actual quote evaluation, after parsing the daily history.
            row['observed_at'] = at.isoformat()
            row['bar_age_seconds'] = round((at - instant(observations[-1]['t'])).total_seconds(), 2)
            info = quote_info(quotes.get(symbol), at, settings.quote_max_age)
            row.update(quote_timestamp=info['timestamp'], age_seconds=info['age_seconds'])
            fast = statistics.mean(closes[-rules['fast']:])
            slow = statistics.mean(closes[-rules['slow']:])
            fast_before = statistics.mean(closes[-rules['fast']-5:-5])
            momentum = closes[-1] / closes[-rules['momentum']-1] - 1
            returns = [math.log(closes[i] / closes[i-1]) for i in range(len(closes)-20, len(closes))]
            vol = statistics.stdev(returns) * math.sqrt(252)
            liquidity = statistics.mean([p * v for p, v in zip(closes[-20:], volumes[-20:])])
            trend = closes[-1] > fast > slow and fast > fast_before
            row['metrics'] = dict(sma_fast=fast, sma_slow=slow, momentum=momentum, volatility=vol,
                                  dollar_volume=liquidity, spread_bps=info['spread_bps'], ask=info['ask'])
            checks = [('Tendencia: cierre > SMA rápida > SMA lenta y SMA rápida creciente', trend),
                      ('Momentum mínimo', momentum >= rules['min_momentum']),
                      ('Volatilidad máxima', vol <= rules['max_volatility']),
                      ('Liquidez media mínima del feed', liquidity >= rules['min_dollar_volume']),
                      ('Precio mínimo', float(info['ask']) >= rules['min_price']),
                      ('Spread máximo', info['spread_bps'] <= rules['max_spread_bps'])]
            row['reasons'] = [name + (': cumple' if good else ': no cumple') for name, good in checks]
            score = (35 if trend else 0) + 35 * min(max(momentum / .10, 0), 1)
            score += 20 * max(0, 1 - vol / rules['max_volatility'])
            score += 10 * min(liquidity / (rules['min_dollar_volume'] * 10), 1)
            row['score'] = round(score, 2)
            if all(good for _, good in checks) and score >= rules['min_score']:
                row['decision'] = 'candidato'
            elif liquidity < rules['min_dollar_volume'] or vol > rules['max_volatility'] or float(info['ask']) < rules['min_price']:
                row['decision'] = 'descartar'
            if score < rules['min_score']:
                row['reasons'].append('Puntuación inferior al umbral')
        except (PaperError, KeyError, ValueError, OverflowError, statistics.StatisticsError) as error:
            # Only our own known error strings enter reports; no HTTP exception bodies.
            row['reasons'] = [str(error) if isinstance(error, PaperError) else 'Datos incompletos o inválidos']
    return sorted(rows, key=lambda r: (-r['score'], r['symbol']))
