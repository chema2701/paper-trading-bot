"""Automatic discovery of the public MEXC markets that the SIMULATOR can observe and trade.

Four bulk GETs (exchangeInfo, 24h tickers, contract detail, contract tickers) describe every USDT
market at once; nothing is hand-listed. Every market passes verifiable filters, each with its reason:

  enabled      spot: status 1, spot trading allowed, MARKET orders, not ST;  futures: state 0, apiAllowed,
               not hidden, perpetual, USDT settled, isolated margin allowed, contract leverage >= configured
  budget       per-entry budget (nominal exposure + entry costs) fits the exchange minimum amount/quantity/
               contract count and its step/precision, leverage never multiplies the budget
  liquidity    24 h turnover in USDT >= the configured minimum
  spread       best bid/ask spread <= the configured maximum
  fresh        the ticker timestamp is recent
  strategy     mexc-rules-v1 needs spread <= policy.MAX_SPREAD_BPS (a reason is shown when not met)
  neural       a trained package only covers the symbols it was trained on (set by the service, never inferred)

"Eligible" = enabled + budget + liquidity + spread + fresh. "Observed" is a bounded subset (settings
max_observed per market): owner-pinned and held symbols first, then symbols covered by the selected
neural package, then by 24 h turnover. The owner can include or exclude symbols and cap the size.
A discovered market never inherits a model trained for another one.
"""
import json
import os
from datetime import datetime, timezone
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

from . import policy
from .rules import D, FuturesRules, RuleError, SpotRules

DEFAULTS = dict(mode='auto', max_observed=dict(spot=12, futures=12), include=dict(spot=[], futures=[]),
                exclude=dict(spot=[], futures=[]), min_quote_volume=dict(spot=250_000, futures=5_000_000),
                max_spread_bps=dict(spot=10, futures=10), refresh_minutes=15, stale_seconds=300)
HARD_MAX_OBSERVED = 40
STABLES = {'USDC', 'USD1', 'FDUSD', 'TUSD', 'DAI', 'USDE', 'PYUSD', 'USDP', 'USDD', 'BUSD', 'USDT'}
SUFFIX = dict(spot='USDT', futures='_USDT')


def merge_settings(raw):
    """Defaults + validated owner overrides. Raises ValueError with a readable reason."""
    out = json.loads(json.dumps(DEFAULTS))
    raw = raw or {}
    if raw.get('mode', out['mode']) not in ('auto', 'manual'):
        raise ValueError('mode debe ser auto o manual')
    out['mode'] = raw.get('mode', out['mode'])
    for key in ('max_observed', 'min_quote_volume', 'max_spread_bps'):
        for market in ('spot', 'futures'):
            if market in (raw.get(key) or {}):
                value = raw[key][market]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                    raise ValueError(f'{key}.{market} debe ser un número no negativo')
                out[key][market] = value
    for market in ('spot', 'futures'):
        if not 1 <= int(out['max_observed'][market]) <= HARD_MAX_OBSERVED:
            raise ValueError(f'max_observed.{market} debe estar entre 1 y {HARD_MAX_OBSERVED} (límite de API y de la computadora)')
        out['max_observed'][market] = int(out['max_observed'][market])
        for key in ('include', 'exclude'):
            items = (raw.get(key) or {}).get(market, out[key][market])
            if not isinstance(items, list) or not all(isinstance(x, str) and x.upper() == x and x.endswith(SUFFIX[market]) for x in items):
                raise ValueError(f'{key}.{market}: símbolos en mayúsculas terminados en {SUFFIX[market]}')
            out[key][market] = sorted(set(items))
        if set(out['include'][market]) & set(out['exclude'][market]):
            raise ValueError(f'{market}: un símbolo no puede estar a la vez incluido y excluido')
    for key, low, high in (('refresh_minutes', 5, 240), ('stale_seconds', 30, 3600)):
        value = raw.get(key, out[key])
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise ValueError(f'{key} debe ser un entero entre {low} y {high}')
        out[key] = value
    return out


def _spread_bps(bid, ask):
    if bid is None or ask is None or bid <= 0 or ask <= 0 or ask < bid:
        return None
    return float((ask - bid) / ((ask + bid) / 2) * 10_000)


class Universe:
    def __init__(self, client, path, clock):
        self.client, self.path, self.clock = client, Path(path), clock
        self.entries = dict(spot={}, futures={})
        self.rules = dict(spot={}, futures={})
        self.counts = dict(spot={}, futures={})
        self.refreshed_at = None
        self.error = None
        self.settings_used = None
        self.cached = False
        self._load()

    # ---- cache -------------------------------------------------------------
    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            self.entries = {m: {e['symbol']: e for e in data['entries'].get(m, [])} for m in ('spot', 'futures')}
            self.counts, self.settings_used = data['counts'], data.get('settings')
            self.refreshed_at = datetime.fromisoformat(data['refreshed_at'])
            self.cached = True
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _save(self, keep=400):
        out = {}
        for market in ('spot', 'futures'):
            rows = sorted(self.entries[market].values(), key=lambda e: (not e['observed'], not e['eligible'], -e['volume24']))
            out[market] = rows[:keep]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(dict(refreshed_at=self.refreshed_at.isoformat(), counts=self.counts, settings=self.settings_used,
                                       entries=out), default=str), encoding='utf-8')
        os.replace(tmp, self.path)

    def due(self, settings):
        if self.refreshed_at is None or self.cached:
            return True
        return (self.clock() - self.refreshed_at).total_seconds() >= settings['refresh_minutes'] * 60

    # ---- discovery -----------------------------------------------------------
    def refresh(self, settings, budget, leverage, pinned, covered, markets=('spot', 'futures')):
        """Network: four bulk GETs. pinned/covered: dict market -> set of symbols. Replaces the entries atomically."""
        now = self.clock()
        new_entries, new_rules, new_counts = dict(self.entries), dict(self.rules), dict(self.counts)
        errors = []
        if 'spot' in markets:
            try:
                new_entries['spot'], new_rules['spot'], new_counts['spot'] = self._spot(settings, budget, pinned['spot'], covered['spot'], now)
            except Exception as error:      # noqa: BLE001 - shown in the dashboard, previous universe kept
                errors.append(f'Universo spot: {error}')
        if 'futures' in markets:
            try:
                new_entries['futures'], new_rules['futures'], new_counts['futures'] = self._futures(
                    settings, budget, leverage, pinned['futures'], covered['futures'], now)
            except Exception as error:      # noqa: BLE001
                errors.append(f'Universo futuros: {error}')
        self.error = ' | '.join(errors) or None
        if len(errors) < len(markets):
            self.entries, self.rules, self.counts = new_entries, new_rules, new_counts
            self.refreshed_at, self.settings_used, self.cached = now, settings, False
            self._save()
        return not errors

    def _select(self, market, rows, settings, pinned, covered):
        """Marks observed rows: pinned (not excluded) first, then covered by the neural package, then by turnover."""
        exclude, include = set(settings['exclude'][market]), set(settings['include'][market])
        limit = settings['max_observed'][market]
        for row in rows.values():
            row['excluded'] = row['symbol'] in exclude
            row['pinned'] = (row['symbol'] in include or row['symbol'] in pinned) and not row['excluded']
            row['observed'] = False
        ordered = sorted((r for r in rows.values() if not r['excluded']),
                         key=lambda r: (not r['pinned'], not (r['eligible'] and r['symbol'] in covered), not r['eligible'], -r['volume24']))
        held = [r for r in ordered if r['pinned']]
        for r in held:
            r['observed'] = True
        left = max(0, limit - len(held))
        for r in ordered:
            if left and not r['observed'] and r['eligible']:
                r['observed'] = True
                left -= 1
        return rows

    def _counts(self, market, rows, raw_total, taken):
        reasons = {}
        for row in rows.values():
            for key in row['failed']:
                reasons[key] = reasons.get(key, 0) + 1
        return dict(discovered=raw_total, usdt=len(rows), eligible=sum(1 for r in rows.values() if r['eligible']),
                    observed=sum(1 for r in rows.values() if r['observed']), excluded=sum(1 for r in rows.values() if r['excluded']),
                    pinned=sum(1 for r in rows.values() if r['pinned']), failed_by_filter=reasons, taken=taken)

    def _spot(self, settings, budget, pinned, covered, now):
        items = self.client.spot_exchange_info_all()
        tickers = {t['symbol']: t for t in self.client.spot_ticker24_all()}
        books = {b['symbol']: b for b in self.client.spot_book_all()}
        rows, rules = {}, {}
        min_volume, max_spread = settings['min_quote_volume']['spot'], settings['max_spread_bps']['spot']
        for item in items:
            if item.get('quoteAsset') != 'USDT':
                continue
            symbol, failed, reasons = item['symbol'], [], []
            if not (str(item.get('status')) == '1' and item.get('isSpotTradingAllowed') and 'MARKET' in item.get('orderTypes', ())
                    and not item.get('st') and int(item.get('tradeSideType', 1)) == 1):
                failed.append('enabled')
                reasons.append('No habilitado para compra y venta a mercado (estado, ST o tipo de orden)')
            if item.get('baseAsset') in STABLES:
                failed.append('enabled')
                reasons.append('Stablecoin contra USDT: sin tendencia que operar ni cobertura de modelo')
            parsed = None
            try:
                parsed = SpotRules.parse(item)
            except RuleError as error:
                failed.append('enabled')
                reasons.append(str(error))
            book, ticker = books.get(symbol), tickers.get(symbol)
            bid = D(book['bidPrice']) if book and book.get('bidPrice') else None
            ask = D(book['askPrice']) if book and book.get('askPrice') else None
            spread = _spread_bps(bid, ask)
            volume = float(ticker['quoteVolume']) if ticker and ticker.get('quoteVolume') not in (None, '') else 0.0
            if parsed and ask:
                spendable = budget / (1 + parsed.taker_fee)
                if spendable < parsed.min_quote_market:
                    failed.append('budget')
                    reasons.append(f'Importe mínimo {parsed.min_quote_market} USDT supera el presupuesto neto de costos ({spendable:.4f})')
                elif max(parsed.min_qty, parsed.qty_step) * ask > spendable:
                    failed.append('budget')
                    reasons.append(f'La cantidad mínima de MEXC cuesta {max(parsed.min_qty, parsed.qty_step) * ask:.4f} USDT, '
                                   f'más que el presupuesto neto ({spendable:.4f})')
            elif parsed:
                failed.append('fresh')
                reasons.append('Sin precio de venta en el libro')
            if volume < min_volume:
                failed.append('liquidity')
                reasons.append(f'Volumen 24 h {volume:,.0f} USDT < mínimo {min_volume:,.0f}')
            if spread is None:
                failed.append('spread')
                reasons.append('Libro sin oferta/demanda válidas')
            elif spread > max_spread:
                failed.append('spread')
                reasons.append(f'Spread {spread:.1f} pb > máximo {max_spread}')
            close = ticker and ticker.get('closeTime')
            if not close or now.timestamp() - int(close) / 1000 > settings['stale_seconds']:
                failed.append('fresh')
                reasons.append('Cotización 24 h antigua o ausente')
            rows[symbol] = dict(symbol=symbol, market='spot', base=item.get('baseAsset'), volume24=volume, spread_bps=spread,
                                price=float(ask) if ask else None, eligible=not failed, failed=sorted(set(failed)), reasons=reasons,
                                rules_ok=spread is not None and spread <= float(policy.MAX_SPREAD_BPS),
                                rules_reason=None if spread is not None and spread <= float(policy.MAX_SPREAD_BPS)
                                else f'mexc-rules-v1 exige spread ≤ {policy.MAX_SPREAD_BPS} pb')
            if parsed:
                rules[symbol] = parsed
        rows = self._select('spot', rows, settings, pinned, covered)
        return rows, {s: r for s, r in rules.items() if rows[s]['observed']}, self._counts('spot', rows, len(items), len(rules))

    def _futures(self, settings, budget, leverage, pinned, covered, now):
        details = [d for d in self.client.contract_detail_all() if str(d.get('symbol', '')).endswith('_USDT')]
        tickers = {t['symbol']: t for t in self.client.contract_ticker_all()}
        rows, rules = {}, {}
        min_volume, max_spread = settings['min_quote_volume']['futures'], settings['max_spread_bps']['futures']
        for item in details:
            symbol, failed, reasons = item['symbol'], [], []
            parsed = None
            try:
                parsed = FuturesRules.parse(item)
            except RuleError as error:
                failed.append('enabled')
                reasons.append(str(error))
            if parsed:
                problems = []
                if not parsed.enabled:
                    problems.append('contrato no habilitado (state)')
                if not parsed.api_allowed:
                    problems.append('apiAllowed=false')
                if item.get('isHidden'):
                    problems.append('contrato oculto')
                if not parsed.perpetual:
                    problems.append('no es perpetuo')
                if parsed.settle != 'USDT':
                    problems.append(f'liquida en {parsed.settle}')
                if parsed.open_types == 2:
                    problems.append('sin margen aislado')
                if leverage and not parsed.min_leverage <= leverage <= parsed.max_leverage:
                    problems.append(f'apalancamiento {leverage} fuera de [{parsed.min_leverage}, {parsed.max_leverage}]')
                if problems:
                    failed.append('enabled')
                    reasons.append('Incompatible con el simulador: ' + ', '.join(problems))
            t = tickers.get(symbol)
            bid = D(t['bid1']) if t and t.get('bid1') else None
            ask = D(t['ask1']) if t and t.get('ask1') else None
            spread = _spread_bps(bid, ask)
            volume = float(t.get('amount24') or 0) if t else 0.0
            if parsed and ask and bid:
                per_contract = parsed.contract_size * max(ask, bid) * (1 + parsed.taker_fee)
                contracts = (budget / per_contract / parsed.vol_unit).to_integral_value(ROUND_DOWN) * parsed.vol_unit
                if contracts < parsed.min_vol:
                    failed.append('budget')
                    reasons.append(f'El mínimo de {parsed.min_vol} contrato(s) cuesta {parsed.min_vol * per_contract:.4f} USDT '
                                   f'nominales con costos, por encima del presupuesto de {budget}')
            if volume < min_volume:
                failed.append('liquidity')
                reasons.append(f'Volumen 24 h {volume:,.0f} USDT < mínimo {min_volume:,.0f}')
            if spread is None:
                failed.append('spread')
                reasons.append('Libro sin oferta/demanda válidas')
            elif spread > max_spread:
                failed.append('spread')
                reasons.append(f'Spread {spread:.1f} pb > máximo {max_spread}')
            stamp = t and t.get('timestamp')
            if not stamp or now.timestamp() - int(stamp) / 1000 > settings['stale_seconds']:
                failed.append('fresh')
                reasons.append('Cotización antigua o ausente')
            rows[symbol] = dict(symbol=symbol, market='futures', base=item.get('baseCoin'), volume24=volume, spread_bps=spread,
                                price=float(ask) if ask else None, eligible=not failed, failed=sorted(set(failed)), reasons=reasons,
                                rules_ok=spread is not None and spread <= float(policy.MAX_SPREAD_BPS),
                                rules_reason=None if spread is not None and spread <= float(policy.MAX_SPREAD_BPS)
                                else f'mexc-rules-v1 exige spread ≤ {policy.MAX_SPREAD_BPS} pb')
            if parsed:
                rules[symbol] = parsed
        rows = self._select('futures', rows, settings, pinned, covered)
        return rows, {s: r for s, r in rules.items() if rows[s]['observed']}, self._counts('futures', rows, len(details), len(rules))

    # ---- views ---------------------------------------------------------------
    def observed(self, market):
        rows = [r for r in self.entries[market].values() if r['observed']]
        return [r['symbol'] for r in sorted(rows, key=lambda r: (not r['pinned'], -r['volume24']))]

    def view(self, market, covered, limit=60):
        """Rows for the dashboard: every observed row plus the best eligible ones, annotated with neural coverage."""
        rows = sorted(self.entries[market].values(), key=lambda r: (not r['observed'], not r['eligible'], -r['volume24']))[:limit]
        return [dict(r, neural_covered=r['symbol'] in covered,
                     neural_reason=None if r['symbol'] in covered else 'Sin cobertura: el modelo no se entrenó con este activo') for r in rows]
