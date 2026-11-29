"""Economic summary and valuation of the simulated books. The books (ledgers) stay the only source of truth.

Nothing here writes to a ledger. Formulas (USDT, per market, no fund is counted twice):

  spot     cash    = ledger balance (purchases and fees already deducted)
           cost    = what the open lots cost INCLUDING entry fees (purchases are not losses: they become holdings)
           exit    = bid of the book (market sale), minus the estimated taker fee of that sale
           unreal. = exit value - cost
           equity  = cash + sum(exit value net of fee)           = initial + realized + unrealized
           realized= sum of fills.realized (net of fees, average-cost basis)
  futures  wallet  = ledger balance (fees, realized PnL, funding and liquidations already applied; margin stays inside it)
           margin  = isolated margin held by each position (NOT a profit and NOT extra money)
           exit    = bid to close a long / ask to close a short, minus the estimated taker fee of the close
           unreal. = (exit price - entry) x contracts x contract size x direction - closing fee
           equity  = wallet + sum(unrealized)                    = initial + realized + unrealized
           realized= sum of fills.realized (includes entry/close fees) + funding + simulated liquidations
  total    = spot + futures; capital is split between the two books, never duplicated.

Percentages state their base: spot over the total cost paid (nominal + entry fee); futures over the margin
(leverage is already inside the PnL, never applied again); nominal-based % is also given.
Without a fresh quote the LAST valuation is kept (no invented movement) and the position is flagged stale
(reliable=False, quote_age_s); a position that never had a quote is valued at cost (spot) / zero unrealized (futures).
The valuation history only records rows when every position has a fresh quote.
"""
import json
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from .rules import D

ZERO = Decimal(0)
Q4 = Decimal('0.0001')


def _f(x, digits=4):
    return None if x is None else float(x.quantize(Decimal(1).scaleb(-digits)))


def _age(quote, now):
    try:
        return (now - datetime.fromisoformat(quote['received_at'])).total_seconds()
    except (KeyError, TypeError, ValueError):
        return None


def _last_close(bars_of, symbol):
    bars = bars_of(symbol) if bars_of else []
    return (D(bars[-1]['close']), bars[-1]['open_time'] + 60_000) if bars else (None, None)


def lot_entry_fee(db, symbol, opened):
    """Entry fee still contained in the cost of the open spot lot (display only: nominal, entry price, fees paid).

    The engine keeps the lot at AVERAGE cost (cost = Σ buys qty·price + fee, each sale removes average·qty), so the fee
    part follows the same rule: a buy adds its fee, a sale removes fee_part/held·qty. Replaying only the fills since the
    lot opened gives the exact share. (Summing every buy fee since opening over-counted closed round trips of lots that
    never went back to zero, e.g. residues, producing negative nominals and entry prices.) Balances are not touched."""
    held, part = D(0), D(0)
    for direction, qty, fee in db.execute('SELECT direction,qty,fee FROM fills WHERE symbol=? AND at>=? ORDER BY venue_seq',
                                          (symbol, opened or '')).fetchall():
        qty, fee = D(qty), D(fee)
        if direction == 'buy':
            held, part = held + qty, part + fee
        elif held > 0:
            part -= part / held * min(qty, held)
            held -= min(qty, held)
    return max(part, ZERO)


def spot_positions(engine, now, stale_seconds, bars_of=None):
    rows = []
    for symbol, qty, cost, stop, take, opened in engine.book.db.execute('SELECT symbol,qty,cost,stop,take,opened_at FROM lots').fetchall():
        qty, cost = D(qty), D(cost)
        if qty <= 0:
            continue
        fee_in = lot_entry_fee(engine.book.db, symbol, opened)
        nominal = cost - fee_in
        quote = engine.quotes.get(symbol)
        age = _age(quote, now) if quote else None
        fresh = quote is not None and age is not None and age <= stale_seconds
        rules = engine.rules.get(symbol)
        bid = quote['bid'] if quote else None
        value = qty * bid if bid is not None else None
        exit_fee = value * rules.taker_fee if value is not None and rules else None
        net = value - exit_fee - cost if value is not None and exit_fee is not None else None
        last, last_at = _last_close(bars_of, symbol)
        rows.append(dict(
            market='spot', symbol=symbol, direction='long', opened_at=opened, qty=str(qty), nominal=_f(nominal), entry_price=_f(nominal / qty, 8),
            valuation_price=_f(bid, 8), valuation_basis='bid del libro (venta a mercado)', last_price=_f(last, 8),
            last_price_basis='último cierre de barra de 1 min', last_price_at=last_at, fair_price=None,
            margin=None, leverage=None, stop=stop, take=take,
            unrealized=_f(net), unrealized_gross=_f(value - nominal) if value is not None else None,
            pct=_f(net / cost * 100, 2) if net is not None and cost else None, pct_base='sobre el costo total pagado (nominal + comisión de entrada)',
            pct_nominal=_f(net / nominal * 100, 2) if net is not None and nominal else None,
            fees_paid=_f(fee_in, 8), funding_paid=None, close_fee_estimated=_f(exit_fee, 8),
            cost=_f(cost), value=_f(value), valuation_at=quote and quote.get('received_at'), quote_age_s=age, reliable=bool(fresh and net is not None),
            _net=net, _value=value, _cost=cost, _exit_fee=exit_fee))
    return rows


def futures_positions(engine, now, stale_seconds, bars_of=None):
    rows = []
    for symbol, side in engine.book.db.execute('SELECT symbol,side FROM positions').fetchall():
        p = engine._position(symbol, side)
        rules = engine.rules.get(symbol)
        quote = engine.quotes.get(symbol)
        direction = 1 if side == 'long' else -1
        nominal = rules.notional(p['vol'], p['entry']) if rules else None
        exit_price = None
        if quote:
            exit_price = quote['bid'] if side == 'long' else quote['ask']
        age = _age(quote, now) if quote else None
        fresh = quote is not None and age is not None and age <= stale_seconds
        gross = (exit_price - p['entry']) * p['vol'] * rules.contract_size * direction if exit_price is not None and rules else None
        exit_fee = rules.notional(p['vol'], exit_price) * rules.taker_fee if exit_price is not None and rules else None
        net = gross - exit_fee if gross is not None else None
        costs = engine.cost_breakdown(symbol, side, p) if rules else {}
        last, last_at = _last_close(bars_of, symbol)
        rows.append(dict(
            market='futures', symbol=symbol, direction=side, opened_at=p['opened_at'], qty=str(p['vol']), nominal=_f(nominal), entry_price=_f(p['entry'], 8),
            valuation_price=_f(exit_price, 8), valuation_basis='bid para cerrar largo / ask para cerrar corto',
            last_price=_f(quote.get('last'), 8) if quote else None, last_price_basis='último precio negociado (ticker)',
            last_price_at=None, fair_price=_f(quote.get('fair'), 8) if quote else None, last_bar_close=_f(last, 8),
            margin=_f(p['margin']), leverage=p['leverage'], stop=p['stop'], take=p['take'],
            stop_trigger_basis='precio justo', unrealized=_f(net), unrealized_gross=_f(gross),
            unrealized_fair=_f((quote['fair'] - p['entry']) * p['vol'] * rules.contract_size * direction) if quote and rules else None,
            pct=_f(net / p['margin'] * 100, 2) if net is not None and p['margin'] else None,
            pct_base='sobre el margen aislado (el apalancamiento ya está incluido en la ganancia; no se multiplica otra vez)',
            pct_nominal=_f(net / nominal * 100, 2) if net is not None and nominal else None,
            fees_paid=_f(D(costs.get('entry_fee', '0')), 8), funding_paid=_f(p['funding'], 8),
            close_fee_estimated=_f(exit_fee, 8), liquidation_estimate=_f(engine.liquidation_price(symbol, side, p), 8) if rules else None,
            valuation_at=quote and quote.get('received_at'), quote_age_s=age, reliable=bool(fresh and net is not None),
            _net=net, _margin=p['margin']))
    return rows


def _sum(db, sql, params=()):
    return sum((D(r[0]) for r in db.execute(sql, params).fetchall()), ZERO)


def _offline(market, path):
    """Read-only view of a ledger whose engine is not running yet (after a restart, before observation): the open positions are
    shown as recorded, WITHOUT valuation (no quotes) and flagged; equity is cash plus cost (spot) or the wallet (futures)."""
    import sqlite3
    db = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        initial = D(db.execute("SELECT v FROM meta WHERE k='initial'").fetchone()[0])
        cash = D(db.execute('SELECT amount FROM balances').fetchone()[0])
        fills = _sum(db, 'SELECT realized FROM fills')
        fees = _sum(db, 'SELECT fee FROM fills')
        rows, base = [], dict(valuation_price=None, valuation_basis='sin cotización: la observación MEXC no está iniciada', last_price=None,
                              fair_price=None, unrealized=None, unrealized_gross=None, pct=None, pct_nominal=None, close_fee_estimated=None,
                              valuation_at=None, quote_age_s=None, reliable=False, last_price_basis='—', last_price_at=None)
        if market == 'spot':
            for symbol, qty, cost, stop, take, opened in db.execute('SELECT symbol,qty,cost,stop,take,opened_at FROM lots').fetchall():
                qty, cost = D(qty), D(cost)
                if qty <= 0:
                    continue
                fee_in = lot_entry_fee(db, symbol, opened)
                rows.append(dict(base, market='spot', symbol=symbol, direction='long', opened_at=opened, qty=str(qty), nominal=_f(cost - fee_in),
                                 entry_price=_f((cost - fee_in) / qty, 8), margin=None, leverage=None, stop=stop, take=take, funding_paid=None,
                                 fees_paid=_f(fee_in, 8), pct_base='sobre el costo total pagado (nominal + comisión de entrada)', cost=_f(cost), _cost=cost))
            invested = sum((r['_cost'] for r in rows), ZERO)
            realized, margin, funding, liq = fills, ZERO, ZERO, ZERO
            equity, drift, available = cash + invested, cash + invested - initial - realized, cash
        else:
            for symbol, side, vol, entry, margin_, leverage, stop, take, realized_, funding_, opened in db.execute(
                    'SELECT symbol,side,vol,entry,margin,leverage,stop,take,realized,funding,opened_at FROM positions').fetchall():
                margin_ = D(margin_)
                rows.append(dict(base, market='futures', symbol=symbol, direction=side, opened_at=opened, qty=str(D(vol)), nominal=_f(margin_ * leverage),
                                 entry_price=_f(D(entry), 8), margin=_f(margin_), leverage=leverage, stop=stop, take=take, funding_paid=_f(D(funding_), 8),
                                 fees_paid=None, pct_base='sobre el margen aislado', _margin=margin_))
            invested = ZERO
            margin = sum((r['_margin'] for r in rows), ZERO)
            funding = _sum(db, 'SELECT amount FROM funding')
            liq = ZERO
            for (detail,) in db.execute("SELECT detail FROM events WHERE kind='liquidation_simulated'").fetchall():
                liq += D(json.loads(detail).get('pnl', 0))
            realized = fills + funding + liq
            equity, drift, available = cash, cash - initial - realized, cash - margin
        return dict(initial=_f(initial), cash=_f(cash), available=_f(available), invested=_f(invested), margin_used=_f(margin), realized=_f(realized),
                    unrealized=0.0, equity=_f(equity), fees_paid=_f(fees), funding=_f(funding), liquidations=_f(liq), positions=len(rows), valued=0,
                    accounting_drift=_f(drift, 8), accounting_ok=abs(drift) < Decimal('0.000001'), offline=True,
                    _equity=equity, _realized=realized, _unreal=ZERO, _initial=initial, _available=available, _invested=invested, _margin=margin), rows
    finally:
        db.close()


def summary(engines, now, stale_seconds=90, bars_of=None, ledger_dir=None):
    """engines: dict market -> engine (or None). Returns (summary, positions)."""
    out, positions = {}, []
    for market, engine in engines.items():
        if engine is None:
            path = Path(ledger_dir) / f'sim-{market}' / 'ledger.sqlite3' if ledger_dir else None
            if path is not None and path.is_file():
                off, off_rows = _offline(market, path)
                out[market] = off
                positions.extend(off_rows)
            continue
        initial, cash_total = D(engine.book.meta('initial')), engine.book.balance(engine.asset)
        db = engine.book.db
        fills_realized = _sum(db, 'SELECT realized FROM fills')
        fees = _sum(db, 'SELECT fee FROM fills')
        if market == 'spot':
            rows = spot_positions(engine, now, stale_seconds, lambda s: bars_of('spot', s) if bars_of else [])
            invested = sum((r['_cost'] for r in rows), ZERO)
            unreal = sum((r['_net'] if r['_net'] is not None else ZERO for r in rows), ZERO)
            equity = cash_total + sum(((r['_value'] - r['_exit_fee']) if r['_net'] is not None else r['_cost'] for r in rows), ZERO)
            realized, margin, funding, liquidations = fills_realized, ZERO, ZERO, ZERO
            # identity check: cash + open cost = initial + realized
            drift = cash_total + invested - initial - realized
            available = engine._available_quote()
        else:
            rows = futures_positions(engine, now, stale_seconds, lambda s: bars_of('futures', s) if bars_of else [])
            invested = ZERO
            margin = sum((r['_margin'] for r in rows), ZERO)
            unreal = sum((r['_net'] if r['_net'] is not None else ZERO for r in rows), ZERO)
            equity = cash_total + unreal
            funding = _sum(db, 'SELECT amount FROM funding')
            liquidations = ZERO
            for (detail,) in db.execute("SELECT detail FROM events WHERE kind='liquidation_simulated'").fetchall():
                liquidations += D(json.loads(detail).get('pnl', 0))
            realized = fills_realized + funding + liquidations
            drift = cash_total - initial - realized
            available = engine._available()
        out[market] = dict(initial=_f(initial), cash=_f(cash_total), available=_f(available), invested=_f(invested), margin_used=_f(margin),
                           realized=_f(realized), unrealized=_f(unreal), equity=_f(equity), fees_paid=_f(fees), funding=_f(funding),
                           liquidations=_f(liquidations), positions=len(rows), valued=sum(1 for r in rows if r['reliable']),
                           accounting_drift=_f(drift, 8), accounting_ok=abs(drift) < Decimal('0.000001'),
                           _equity=equity, _realized=realized, _unreal=unreal, _initial=initial, _available=available, _invested=invested, _margin=margin)
        positions.extend(rows)
    markets = list(out.values())
    total = dict(initial=sum((m['_initial'] for m in markets), ZERO), equity=sum((m['_equity'] for m in markets), ZERO),
                 realized=sum((m['_realized'] for m in markets), ZERO), unrealized=sum((m['_unreal'] for m in markets), ZERO),
                 available=sum((m['_available'] for m in markets), ZERO), invested=sum((m['_invested'] for m in markets), ZERO),
                 margin=sum((m['_margin'] for m in markets), ZERO))
    stale = [r for r in positions if not r['reliable']]
    times = [r['valuation_at'] for r in positions if r['valuation_at']]
    result = dict(markets={k: {kk: vv for kk, vv in v.items() if not kk.startswith('_')} for k, v in out.items()},
                  total=dict(initial=_f(total['initial']), equity=_f(total['equity']), cash_available=_f(total['available']),
                             invested_capital=_f(total['invested']), margin_used=_f(total['margin']), realized=_f(total['realized']),
                             unrealized=_f(total['unrealized']), return_pct=_f((total['equity'] / total['initial'] - 1) * 100, 3) if total['initial'] else None,
                             identity_gap=_f(total['equity'] - total['initial'] - total['realized'] - total['unrealized'], 8)),
                  positions_count=len(positions), valued=len(positions) - len(stale), stale_positions=len(stale),
                  valuation_complete=not stale, oldest_valuation_at=min(times) if times else None,
                  accounting_ok=all(m['accounting_ok'] for m in out.values()),
                  basis=dict(equity='efectivo/billetera del libro + valoración de salida neta de comisión de cierre (bid para largos/spot, ask para cortos)',
                             margin='el margen aislado permanece dentro de la billetera: no es ganancia ni dinero adicional',
                             realized='ejecuciones contabilizadas (comisiones incluidas), financiación y liquidaciones simuladas',
                             split='spot y futuros usan libros separados; el capital se reparte, no se duplica'))
    for row in positions:
        for key in [k for k in row if k.startswith('_')]:
            del row[key]
    result['offline_markets'] = [m for m, v in out.items() if v.get('offline')]
    return result, positions


class EquityLog:
    """Valuation history: one JSONL row at most every `every` seconds (only from reliable valuations), recoverable after restart."""

    def __init__(self, directory, every=30):
        self.dir, self.every = Path(directory), every
        self.last_at, self.last_key = None, None
        self.latest = None
        rows = self._tail()
        if rows:
            self.latest = rows[-1]
            self.last_at = datetime.fromisoformat(rows[-1]['at'])

    def _files(self):
        return sorted(self.dir.glob('equity-*.jsonl')) if self.dir.exists() else []

    def _tail(self):
        files = self._files()
        if not files:
            return []
        lines = files[-1].read_text(encoding='utf-8').splitlines()
        return [json.loads(x) for x in lines[-1:] if x]

    def sample(self, summ, now):
        """Append a sample when valuations are reliable and `every` seconds passed (or the position count changed)."""
        if not summ['valuation_complete'] or not summ['accounting_ok']:
            return False
        key = (summ['positions_count'], summ['total']['realized'])
        due = self.last_at is None or (now - self.last_at).total_seconds() >= self.every
        if not due and key == self.last_key:
            return False
        t = summ['total']
        row = dict(at=now.isoformat(), equity=t['equity'], cash=t['cash_available'], invested=t['invested_capital'], margin=t['margin_used'],
                   realized=t['realized'], unrealized=t['unrealized'], positions=summ['positions_count'],
                   spot=summ['markets'].get('spot', {}).get('equity'), futures=summ['markets'].get('futures', {}).get('equity'))
        self.dir.mkdir(parents=True, exist_ok=True)
        with open(self.dir / f'equity-{now.date().isoformat()}.jsonl', 'a', encoding='utf-8') as handle:
            handle.write(json.dumps(row, separators=(',', ':')) + '\n')
            handle.flush()
            os.fsync(handle.fileno())
        self.last_at, self.last_key, self.latest = now, key, row
        return True

    def series(self, hours=24, max_points=300, now=None):
        now = now or datetime.now(timezone.utc)
        since = now - timedelta(hours=hours)
        rows = []
        for path in self._files():
            if path.stem[7:] < since.date().isoformat():
                continue
            rows.extend(json.loads(x) for x in path.read_text(encoding='utf-8').splitlines() if x)
        rows = [r for r in rows if datetime.fromisoformat(r['at']) >= since]
        if len(rows) > max_points:
            step = len(rows) / max_points
            rows = [rows[int(i * step)] for i in range(max_points)] + [rows[-1]]
        return rows
