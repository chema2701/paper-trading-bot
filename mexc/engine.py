"""Simulated MEXC spot and futures engines with a durable accounting book.

Order lifecycle (both markets):
  1. request_id already known  -> return the stored result (double click / retry safe)
  2. any intent prepared/uncertain -> no new orders until resolved by query
  3. rules + risk + data freshness checks
  4. intent written durably as 'prepared' with a deterministic client id
  5. venue submit; a lost reply marks 'uncertain' -> later resolved ONLY by query(client_id)
The same client id is never submitted twice.
"""
import hashlib
import json
import sqlite3
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from .rules import D, RuleError, floor_step
from .venue import Duplicate, LostResponse, NotReceived, SimVenue

QUOTE_MAX_AGE = 15          # seconds; data-quality control, not a risk limit
GAP_SECONDS = 120           # observation gap that forces a review with open exposure
TERMINAL = ('filled', 'canceled', 'rejected', 'not_received')

BOOK_SCHEMA = '''
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS intents(request_id TEXT PRIMARY KEY, client_id TEXT UNIQUE NOT NULL, symbol TEXT NOT NULL,
  origin TEXT NOT NULL, payload TEXT NOT NULL, status TEXT NOT NULL, filled TEXT NOT NULL, reason TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS fills(venue_seq INTEGER PRIMARY KEY, client_id TEXT NOT NULL, symbol TEXT NOT NULL,
  direction TEXT NOT NULL, qty TEXT NOT NULL, price TEXT NOT NULL, fee TEXT NOT NULL, liquidity TEXT NOT NULL,
  realized TEXT NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS balances(asset TEXT PRIMARY KEY, amount TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS lots(symbol TEXT PRIMARY KEY, qty TEXT NOT NULL, cost TEXT NOT NULL, stop TEXT, take TEXT, opened_at TEXT);
CREATE TABLE IF NOT EXISTS positions(symbol TEXT NOT NULL, side TEXT NOT NULL, vol TEXT NOT NULL, entry TEXT NOT NULL,
  margin TEXT NOT NULL, leverage INTEGER NOT NULL, stop TEXT, take TEXT, realized TEXT NOT NULL, funding TEXT NOT NULL,
  opened_at TEXT NOT NULL, PRIMARY KEY(symbol, side));
CREATE TABLE IF NOT EXISTS funding(symbol TEXT NOT NULL, side TEXT NOT NULL, settle_ms INTEGER NOT NULL, rate TEXT NOT NULL,
  amount TEXT NOT NULL, PRIMARY KEY(symbol, side, settle_ms));
CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL);
'''


class Book:
    def __init__(self, path, market, asset, initial):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript(BOOK_SCHEMA)
        try:
            self._bind(market, asset, initial)
        except BaseException:
            self.db.close()
            raise

    def _bind(self, market, asset, initial):
        known = dict(self.db.execute('SELECT k,v FROM meta'))
        if not known:
            with self.tx():
                for k, v in dict(market=market, mode='simulated_local', asset=asset, initial=str(initial), fill_seq='0').items():
                    self.db.execute('INSERT INTO meta VALUES(?,?)', (k, v))
                self.db.execute('INSERT INTO balances VALUES(?,?)', (asset, str(initial)))
        elif known.get('market') != market or known.get('mode') != 'simulated_local' or known.get('asset') != asset:
            raise RuleError('Libro MEXC de otro mercado/modo; no se mezcla ni se sobrescribe')
        elif D(known['initial']) != D(initial):
            raise RuleError('El saldo inicial configurado no coincide con el del libro existente; no se reinicializa')

    def tx(self):
        db = self.db

        class _Tx:
            def __enter__(self):
                db.execute('BEGIN IMMEDIATE')

            def __exit__(self, kind, *_):
                db.execute('ROLLBACK' if kind else 'COMMIT')
        return _Tx()

    def meta(self, k):
        row = self.db.execute('SELECT v FROM meta WHERE k=?', (k,)).fetchone()
        return row and row[0]

    def set_meta(self, k, v):
        self.db.execute('INSERT INTO meta VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v', (k, str(v)))

    def balance(self, asset):
        row = self.db.execute('SELECT amount FROM balances WHERE asset=?', (asset,)).fetchone()
        return D(row[0]) if row else Decimal(0)

    def add(self, asset, delta):
        self.db.execute('INSERT INTO balances VALUES(?,?) ON CONFLICT(asset) DO UPDATE SET amount=?',
                        (asset, str(delta), str(self.balance(asset) + delta)))

    def event(self, kind, at, **detail):
        self.db.execute('INSERT INTO events(at,kind,detail) VALUES(?,?,?)', (at.isoformat(), kind, json.dumps(detail, default=str)))

    def intent(self, request_id):
        row = self.db.execute('SELECT request_id,client_id,symbol,origin,payload,status,filled,reason,created_at,updated_at '
                              'FROM intents WHERE request_id=?', (request_id,)).fetchone()
        return None if row is None else _intent(row)

    def intents(self, statuses=None, limit=200):
        sql = 'SELECT request_id,client_id,symbol,origin,payload,status,filled,reason,created_at,updated_at FROM intents'
        args = ()
        if statuses:
            sql += ' WHERE status IN (%s)' % ','.join('?' * len(statuses))
            args = tuple(statuses)
        return [_intent(r) for r in self.db.execute(sql + ' ORDER BY created_at DESC LIMIT ?', args + (limit,))]

    def close(self):
        self.db.close()

    def backup(self, destination):
        copy_db(self.db, destination)


def copy_db(db, destination):
    """Consistent SQLite online backup into a NEW file; never overwrites."""
    destination = Path(destination)
    if destination.exists():
        raise RuleError('El destino del respaldo ya existe; no se sobrescribe')
    destination.parent.mkdir(parents=True, exist_ok=True)
    target = sqlite3.connect(destination)
    try:
        db.backup(target)
    finally:
        target.close()


def _intent(row):
    keys = ('request_id', 'client_id', 'symbol', 'origin', 'payload', 'status', 'filled', 'reason', 'created_at', 'updated_at')
    item = dict(zip(keys, row))
    item['payload'] = json.loads(item['payload'])
    return item


class BaseEngine:
    market: str | None = None

    def __init__(self, directory, risk, rules, clock):
        self.directory, self.risk, self.rules, self.clock = Path(directory), risk, rules, clock
        asset, initial = self._capital()
        self.book = Book(self.directory / 'ledger.sqlite3', self.market, asset, initial)
        self.venue = SimVenue(self.directory / 'venue.sqlite3')
        self.asset = asset
        self.session = False      # never resumes automatically after restart
        self.entries = False
        self.quotes, self.quote_at, self.last_update = {}, {}, None
        self.review_required = None
        self.guard = None          # service-level global limits (positions, underlying, daily loss)
        self.reconcile()

    # ---- session controls -------------------------------------------------
    def start(self):
        blockers = self.blockers(for_start=True)
        if blockers:
            raise RuleError('Inicio simulado bloqueado: ' + '; '.join(blockers))
        self.session = self.entries = True
        self.review_required = None
        with self.book.tx():
            self.book.event('session_started', self.clock(), entries=True, mode='simulated_local')

    def pause(self):
        self.entries = False
        with self.book.tx():
            self.book.event('entries_paused', self.clock(), management_retained=self.session)

    def stop(self):
        self.session = self.entries = False
        with self.book.tx():
            self.book.event('session_stopped', self.clock(), orders_cancelled=False, positions_closed=False)

    def manage_only(self):
        self.session, self.entries = True, False
        with self.book.tx():
            self.book.event('exits_only', self.clock(), entries=False)

    def blockers(self, for_start=False):
        out = []
        if self.review_required:
            out.append(self.review_required)
        unresolved = self.book.intents(('prepared', 'submitted', 'uncertain'))
        if unresolved:
            out.append(f'{len(unresolved)} orden(es) de resultado incierto; resolver por consulta antes de continuar')
        if not self.quotes:
            out.append('Sin datos de mercado recientes; iniciar observación MEXC')
        elif self.last_update is None or (self.clock() - self.last_update).total_seconds() > QUOTE_MAX_AGE:
            out.append(f'Datos de mercado con más de {QUOTE_MAX_AGE} s')
        limit = self._daily_limit()
        loss = self.daily_realized() if limit is not None else None
        if limit is not None and loss <= -limit:
            out.append(f'Pérdida diaria simulada {loss} alcanzó el límite configurado')
        return out

    def daily_realized(self):
        day = self.clock().date().isoformat()
        rows = self.book.db.execute('SELECT realized FROM fills WHERE substr(at,1,10)=?', (day,)).fetchall()
        funding = self.book.db.execute("SELECT detail FROM events WHERE kind IN ('funding','liquidation_simulated') AND substr(at,1,10)=?", (day,)).fetchall()
        total = sum((D(r[0]) for r in rows), Decimal(0))
        for (detail,) in funding:
            total += D(json.loads(detail).get('pnl', 0))
        return total

    # ---- order pipeline ---------------------------------------------------
    def submit(self, request_id, order, origin='manual'):
        if not isinstance(request_id, str) or not 16 <= len(request_id) <= 64:
            raise RuleError('Identificador de solicitud inválido (16-64 caracteres)')
        known = self.book.intent(request_id)
        if known:
            return dict(known, repeated=True)
        if origin in ('manual', 'auto'):
            if not (self.session and self.entries):
                raise RuleError('Sesión simulada sin entradas habilitadas')
            if not self._reduces(order):
                blockers = self.blockers()
                if blockers:
                    raise RuleError('; '.join(blockers))
        elif self.book.intents(('prepared', 'submitted', 'uncertain')):
            raise RuleError('Salida automática aplazada: hay órdenes de resultado incierto')
        prepared = self._prepare(order)             # rules + risk; raises RuleError
        if self.guard and prepared.get('opening'):
            self.guard(self.market, prepared['symbol'])
        client_id = 'sim' + hashlib.sha256(f'{self.market}:{request_id}'.encode()).hexdigest()[:29]
        now = self.clock()
        with self.book.tx():
            self.book.db.execute('INSERT INTO intents VALUES(?,?,?,?,?,?,?,?,?,?)', (request_id, client_id, prepared['symbol'],
                origin, json.dumps(prepared['record'], default=str), 'prepared', '0', None, now.isoformat(), now.isoformat()))
            self.book.event('order_prepared', now, request_id=request_id, client_id=client_id, origin=origin)
        try:
            self.venue.submit(client_id, prepared['venue'], self.quotes[prepared['symbol']], now)
        except (LostResponse, NotReceived, OSError):
            self._status(request_id, 'uncertain', 'Respuesta no confirmada; se resolverá consultando el id de cliente')
            return self.book.intent(request_id)
        except Duplicate:
            pass                                    # resolved by the query below
        self.sync()
        return self.book.intent(request_id)

    def reconcile(self):
        """Resolve prepared/uncertain intents by query only. Never re-submits."""
        resolved = 0
        for item in self.book.intents(('prepared', 'submitted', 'uncertain')):
            try:
                found = self.venue.query(item['client_id'])
            except (NotReceived, OSError):
                continue
            if found is None:
                self._status(item['request_id'], 'not_received', 'La consulta confirma que el venue no recibió la orden')
            resolved += 1
        self.sync()
        return resolved

    def sync(self):
        seq = int(self.book.meta('fill_seq'))
        for fill in self.venue.fills_after(seq):
            with self.book.tx():
                if not self.book.db.execute('SELECT 1 FROM fills WHERE venue_seq=?', (fill['seq'],)).fetchone():
                    self._apply_fill(fill)
                self.book.set_meta('fill_seq', fill['seq'])
        for item in self.book.intents(('prepared', 'submitted', 'uncertain', 'new', 'partially_filled')):
            try:
                found = self.venue.query(item['client_id'])
            except (NotReceived, OSError):
                continue
            if found:
                self._status(item['request_id'], found['status'], found['reason'], found['filled'])

    def _status(self, request_id, status, reason=None, filled=None):
        now = self.clock()
        with self.book.tx():
            sets = 'status=?,reason=?,updated_at=?' + (',filled=?' if filled is not None else '')
            args = [status, reason, now.isoformat()] + ([str(filled)] if filled is not None else []) + [request_id]
            self.book.db.execute(f'UPDATE intents SET {sets} WHERE request_id=?', args)
            self.book.event('order_status', now, request_id=request_id, status=status, reason=reason)

    def cancel(self, request_id):
        item = self.book.intent(request_id)
        if item is None:
            raise RuleError('Orden desconocida')
        if self.venue.cancel(item['client_id'], self.clock(), 'Cancelada por el propietario (simulación)'):
            self.sync()
        return self.book.intent(request_id)

    # ---- market data ------------------------------------------------------
    def on_market(self, quotes, now, extra=None):
        if self.last_update is not None and (now - self.last_update).total_seconds() > GAP_SECONDS and self._exposed():
            self.entries = False
            self.review_required = (f'Hueco de observación de {int((now - self.last_update).total_seconds())} s con exposición; '
                                    'los eventos durante el hueco no se reconstruyen. Revisar y reiniciar la sesión.')
            with self.book.tx():
                self.book.event('observation_gap', now, seconds=(now - self.last_update).total_seconds())
        self.quotes.update(quotes)
        self.last_update = now
        self.venue.match(quotes, now)
        self.reconcile()
        self._venue_events(quotes, now, extra or {})
        if self.session:
            self._expire(now)
            self._protect(now)
        limit = self._daily_limit()
        if limit is not None and self.entries and self.daily_realized() <= -limit:
            self.entries = False
            with self.book.tx():
                self.book.event('daily_loss_pause', now, realized=self.daily_realized())

    def _expire(self, now):
        ttl = timedelta(seconds=self.risk.order_ttl_seconds)
        for item in self.book.intents(('new', 'partially_filled')):
            if now - _parse(item['created_at']) >= ttl:
                self.venue.cancel(item['client_id'], now, 'Caducidad local configurada (order_ttl_seconds)')
        self.sync()

    def _exposed(self):
        return bool(self.venue.open_orders()) or self._has_positions()

    def _venue_events(self, quotes, now, extra):
        pass

    def _reduces(self, order):
        return False

    def pending_symbols(self):
        return {i['symbol'] for i in self.book.intents(('prepared', 'submitted', 'uncertain', 'new', 'partially_filled'))}

    def _with_quote(self, symbol, quote, request_id, order):
        """Submit an exit against a reconstructed quote, then restore the live one."""
        live = self.quotes.get(symbol)
        self.quotes[symbol] = quote
        try:
            return self.submit(request_id, order, origin='protection')
        finally:
            if live is not None:
                self.quotes[symbol] = live

    def replay_gap(self, bars_by_symbol, since, now):
        """After an observation gap, check every open position against the real closed bars of the gap.

        A stop / take-profit (and, in futures, the estimated liquidation) touched inside the gap is
        executed at the trigger price, or at the bar open when the bar opened beyond it.
        Bars are last-trade prices; the live check uses fair price for futures (documented approximation).
        """
        handled = []
        for position in self.open_positions():
            symbol = position['symbol']
            for bar in sorted(bars_by_symbol.get(symbol, []), key=lambda b: b['open_time']):
                if bar['open_time'] + 60_000 <= since.timestamp() * 1000:
                    continue
                hit = self._gap_trigger(position, bar)
                if hit:
                    kind, price = hit
                    handled.append(dict(symbol=symbol, kind=kind, price=str(price), bar=bar['open_time']))
                    self._gap_exit(position, kind, price, bar, now)
                    break
        self.review_required = None
        with self.book.tx():
            self.book.event('gap_replayed', now, since=since, positions=len(self.open_positions()) + len(handled), handled=handled)
        return handled

    def _gap_trigger(self, position, bar):
        long = position['direction'] == 'long'
        low, high, opened = D(bar['low']), D(bar['high']), D(bar['open'])
        checks = []
        if position.get('liquidation') is not None:
            checks.append(('liquidation', D(position['liquidation'])))
        if position.get('stop'):
            checks.append(('stop', D(position['stop'])))
        if position.get('take'):
            checks.append(('take', D(position['take'])))
        for kind, level in checks:
            adverse = kind != 'take'
            if long and ((adverse and low <= level) or (not adverse and high >= level)):
                return kind, (min(level, opened) if adverse else max(level, opened))
            if not long and ((adverse and high >= level) or (not adverse and low <= level)):
                return kind, (max(level, opened) if adverse else min(level, opened))
        return None


def _parse(text):
    from datetime import datetime
    return datetime.fromisoformat(text)


class SpotEngine(BaseEngine):
    market = 'spot'

    def _capital(self):
        return self.risk.quote_asset, self.risk.initial_quote_balance

    def _daily_limit(self):
        return self.risk.max_daily_loss_quote

    def _has_positions(self):
        return bool(self.book.db.execute("SELECT 1 FROM lots WHERE CAST(qty AS REAL)>0").fetchone())

    def _reduces(self, order):
        return order.get('side') == 'SELL'

    def _prepare(self, order):
        symbol, side, kind = order.get('symbol'), order.get('side'), order.get('type')
        if symbol not in self.risk.symbols or symbol not in self.rules:
            raise RuleError(f'{symbol}: fuera de los símbolos configurados')
        rules, quote = self.rules[symbol], self.quotes.get(symbol)
        if quote is None:
            raise RuleError('Sin cotización del símbolo')
        if rules.quote != self.asset:
            raise RuleError(f'{symbol}: cotiza en {rules.quote}, el libro usa {self.asset}')
        quantity = order.get('quantity')
        if kind == 'MARKET' and order.get('quote_qty') is not None:
            # Convert the quote amount into a stepped quantity at the current ask.
            rules.check(side, kind, quote_qty=order['quote_qty'])
            quantity = floor_step(D(order['quote_qty']) / quote['ask'], rules.qty_step)
        reference = quote['ask'] if side == 'BUY' else quote['bid']
        checked = rules.check(side, kind, quantity=quantity, price=order.get('price'),
                              reference_price=reference if kind == 'MARKET' else None)
        qty = checked['quantity']
        price = checked['price'] if kind != 'MARKET' else None
        notional = qty * (price or reference)
        fee = notional * rules.taker_fee
        if side == 'BUY':
            if notional + fee > self.risk.max_order_quote:
                raise RuleError(f'Importe {notional} + comisión {fee:.8f} supera max_order_quote {self.risk.max_order_quote}')
            held = {r[0] for r in self.book.db.execute("SELECT symbol FROM lots WHERE CAST(qty AS REAL)>0")}
            pending = {i['symbol'] for i in self.book.intents(('new', 'partially_filled')) if i['payload']['side'] == 'BUY'}
            if symbol not in held | pending and len(held | pending) >= self.risk.max_open_positions:
                raise RuleError('Límite de posiciones abiertas configurado alcanzado')
            if self._available_quote() < notional + fee:
                raise RuleError('Saldo simulado insuficiente incluyendo comisión y órdenes abiertas')
        else:
            if self._available_base(symbol) < qty:
                raise RuleError('Cantidad a vender superior a la tenencia simulada disponible')
        for key in ('stop_price', 'take_price'):
            if order.get(key) is not None and side != 'BUY':
                raise RuleError('Protección local solo al comprar')
        record = dict(symbol=symbol, side=side, type=kind, quantity=str(qty), price=_s(price), notional=str(notional),
                      stop_price=_s(order.get('stop_price')), take_price=_s(order.get('take_price')))
        venue_kind = dict(LIMIT='LIMIT', LIMIT_MAKER='POST_ONLY', MARKET='MARKET')[kind]
        top = quote['ask_qty'] if side == 'BUY' else quote['bid_qty']
        return dict(symbol=symbol, opening=side == 'BUY', record=record, venue=dict(symbol=symbol, direction='buy' if side == 'BUY' else 'sell',
                    kind=venue_kind, qty=qty, price=price, top_qty=top, payload=record))

    def _reserved(self):
        quote, base = Decimal(0), {}
        for item in self.book.intents(('new', 'partially_filled', 'prepared', 'uncertain')):
            p = item['payload']
            left = D(p['quantity']) - D(item['filled'])
            if p['side'] == 'BUY':
                price = D(p['price']) if p['price'] else self.quotes[p['symbol']]['ask']
                quote += left * price * (1 + self.rules[p['symbol']].taker_fee)
            else:
                base[p['symbol']] = base.get(p['symbol'], Decimal(0)) + left
        return quote, base

    def _available_quote(self):
        return self.book.balance(self.asset) - self._reserved()[0]

    def _available_base(self, symbol):
        row = self.book.db.execute('SELECT qty FROM lots WHERE symbol=?', (symbol,)).fetchone()
        return (D(row[0]) if row else Decimal(0)) - self._reserved()[1].get(symbol, Decimal(0))

    def _apply_fill(self, fill):
        """Fees are charged in the quote asset (simplification: MEXC may charge the received asset)."""
        symbol, qty, price = fill['symbol'], D(fill['qty']), D(fill['price'])
        rules = self.rules[symbol]
        fee = qty * price * (rules.taker_fee if fill['liquidity'] == 'taker' else rules.maker_fee)
        row = self.book.db.execute('SELECT qty,cost,stop,take FROM lots WHERE symbol=?', (symbol,)).fetchone()
        held, cost = (D(row[0]), D(row[1])) if row else (Decimal(0), Decimal(0))
        realized = Decimal(0)
        if fill['direction'] == 'buy':
            self.book.add(self.asset, -(qty * price + fee))
            held, cost = held + qty, cost + qty * price + fee
            item = self.book.db.execute('SELECT payload FROM intents WHERE client_id=?', (fill['client_id'],)).fetchone()
            payload = json.loads(item[0]) if item else {}
            stop, take = payload.get('stop_price') or (row and row[2]), payload.get('take_price') or (row and row[3])
        else:
            average = cost / held if held else Decimal(0)
            self.book.add(self.asset, qty * price - fee)
            realized = qty * price - fee - average * qty
            held, cost = held - qty, cost - average * qty
            stop, take = (row[2], row[3]) if row and held > 0 else (None, None)
        opened = fill['at'] if fill['direction'] == 'buy' and (row is None or D(row[0]) <= 0) else None
        self.book.db.execute('INSERT INTO lots VALUES(?,?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET qty=excluded.qty,cost=excluded.cost,'
                             'stop=excluded.stop,take=excluded.take,opened_at=COALESCE(excluded.opened_at,CASE WHEN CAST(excluded.qty AS REAL)>0 THEN lots.opened_at END)',
                             (symbol, str(held), str(cost), stop, take, opened))
        self.book.db.execute('INSERT INTO fills VALUES(?,?,?,?,?,?,?,?,?,?)', (fill['seq'], fill['client_id'], symbol,
            fill['direction'], str(qty), str(price), str(fee), fill['liquidity'], str(realized), fill['at']))

    def _protect(self, now):
        """MEXC spot API documents no stop/OCO order (STOP_MARKET is query-only): protection is local."""
        for symbol, qty, stop, take in self.book.db.execute('SELECT symbol,qty,stop,take FROM lots').fetchall():
            qty, quote = D(qty), self.quotes.get(symbol)
            if qty <= 0 or quote is None or not (stop or take):
                continue
            bid = quote['bid']
            reason = 'stop' if stop and bid <= D(stop) else 'take' if take and bid >= D(take) else None
            if reason is None:
                continue
            sellable = floor_step(self._available_base(symbol), self.rules[symbol].qty_step)
            if sellable <= 0 or sellable < self.rules[symbol].min_qty:
                continue
            count = self.book.db.execute("SELECT COUNT(*) FROM intents WHERE origin='protection' AND symbol=?", (symbol,)).fetchone()[0]
            try:
                self.submit(f'protect-{symbol}-{count:06d}-spot', dict(symbol=symbol, side='SELL', type='MARKET', quantity=str(sellable)),
                            origin='protection')
            except RuleError as error:
                with self.book.tx():
                    self.book.event('protection_blocked', now, symbol=symbol, reason=str(error))

    def open_positions(self):
        out = []
        for symbol, qty, stop, take, opened in self.book.db.execute('SELECT symbol,qty,stop,take,opened_at FROM lots').fetchall():
            if D(qty) > 0:
                out.append(dict(symbol=symbol, direction='long', size=D(qty), stop=stop, take=take, liquidation=None,
                                opened_at=_parse(opened) if opened else None))
        return out

    def last_exit(self, symbol):
        row = self.book.db.execute("SELECT max(at) FROM fills WHERE symbol=? AND direction='sell'", (symbol,)).fetchone()
        return _parse(row[0]) if row and row[0] else None

    def _gap_exit(self, position, kind, price, bar, now):
        symbol = position['symbol']
        qty = floor_step(self._available_base(symbol), self.rules[symbol].qty_step)
        if qty <= 0 or qty < self.rules[symbol].min_qty:
            return
        quote = dict(bid=price, ask=price, bid_qty=qty, ask_qty=qty)
        self._with_quote(symbol, quote, f'gap-{symbol}-{bar["open_time"]}-{kind}',
                         dict(symbol=symbol, side='SELL', type='MARKET', quantity=str(qty)))

    def status(self):
        lots = []
        for symbol, qty, cost, stop, take in self.book.db.execute('SELECT symbol,qty,cost,stop,take FROM lots').fetchall():
            qty, cost = D(qty), D(cost)
            if qty <= 0:
                continue
            bid = self.quotes.get(symbol, {}).get('bid')
            lots.append(dict(symbol=symbol, qty=str(qty), cost=str(cost), average=str(cost / qty), stop=stop, take=take,
                             value=_s(bid and qty * bid), unrealized=_s(bid and qty * bid - cost)))
        realized = sum((D(r[0]) for r in self.book.db.execute('SELECT realized FROM fills')), Decimal(0))
        return dict(balance=str(self.book.balance(self.asset)), available=str(self._available_quote()), asset=self.asset,
                    positions=lots, realized=str(realized), daily_realized=str(self.daily_realized()))


class FuturesEngine(BaseEngine):
    """Hedge mode (MEXC default), isolated margin only. side: 1 open long, 2 close short, 3 open short, 4 close long."""
    market = 'futures'
    KIND = {1: 'LIMIT', 2: 'POST_ONLY', 3: 'IOC', 4: 'FOK', 5: 'MARKET'}

    def __init__(self, *args, **kwargs):
        self.funding_seen = {}
        super().__init__(*args, **kwargs)

    def _capital(self):
        return self.risk.settle_asset, self.risk.initial_margin_balance

    def _daily_limit(self):
        return self.risk.max_daily_loss

    def _has_positions(self):
        return bool(self.book.db.execute('SELECT 1 FROM positions').fetchone())

    def _reduces(self, order):
        return order.get('side') in (2, 4)

    def _position(self, symbol, side):
        row = self.book.db.execute('SELECT vol,entry,margin,leverage,stop,take,realized,funding,opened_at FROM positions '
                                   'WHERE symbol=? AND side=?', (symbol, side)).fetchone()
        if row is None:
            return None
        return dict(vol=D(row[0]), entry=D(row[1]), margin=D(row[2]), leverage=row[3], stop=row[4], take=row[5],
                    realized=D(row[6]), funding=D(row[7]), opened_at=row[8])

    def _prepare(self, order):
        symbol, side, kind = order.get('symbol'), order.get('side'), order.get('type')
        if symbol not in self.risk.symbols or symbol not in self.rules:
            raise RuleError(f'{symbol}: fuera de los contratos configurados')
        if side not in (1, 2, 3, 4) or kind not in self.KIND:
            raise RuleError('side debe ser 1-4 y type 1-5 según la documentación de MEXC')
        rules, quote = self.rules[symbol], self.quotes.get(symbol)
        if quote is None:
            raise RuleError('Sin cotización del contrato')
        if rules.settle != self.asset:
            raise RuleError(f'{symbol}: liquida en {rules.settle}, el libro usa {self.asset}')
        opening, buy = side in (1, 3), side in (1, 2)
        reference = quote['ask'] if buy else quote['bid']
        price = D(order['price']) if kind != 5 else reference
        leverage = int(order.get('leverage') or 0)
        vol, price = rules.check(order.get('vol'), price, leverage, int(order.get('open_type', 1)), opening)
        position_side = 'long' if side in (1, 4) else 'short'
        current = self._position(symbol, position_side)
        notional = rules.notional(vol, price)
        fee = notional * rules.taker_fee
        if opening:
            if leverage > self.risk.max_leverage:
                raise RuleError(f'Apalancamiento {leverage} supera max_leverage configurado {self.risk.max_leverage}')
            if current and current['leverage'] != leverage:
                raise RuleError('La posición existente usa otro apalancamiento; cambiarlo no está simulado')
            existing = rules.notional(current['vol'], current['entry']) if current else Decimal(0)
            budget = self.risk.max_entry_budget
            if existing + notional + fee > budget:
                raise RuleError(f'Exposición nominal {existing + notional} + costos {fee:.8f} supera el presupuesto por entrada {budget} USDT; '
                                'el apalancamiento solo reduce el margen, no amplía el presupuesto')
            count = self.book.db.execute('SELECT COUNT(*) FROM positions').fetchone()[0]
            if current is None and count >= self.risk.max_open_positions:
                raise RuleError('Límite de posiciones abiertas configurado alcanzado')
            stop, take = order.get('stop_loss_price'), order.get('take_profit_price')
            if self.risk.require_stop_loss and stop is None:
                raise RuleError('La configuración exige stop_loss_price al abrir')
            for value in (stop, take):
                if value is not None:
                    rules.check(vol, value, leverage, 1, False)
            if stop is not None and ((side == 1 and D(stop) >= price) or (side == 3 and D(stop) <= price)):
                raise RuleError('El stop debe quedar del lado de pérdida respecto al precio de entrada')
            if stop is not None and leverage:
                q = Decimal(1) / leverage
                liq = price * (1 - q) / (1 - rules.mmr) if side == 1 else price * (1 + q) / (1 + rules.mmr)
                if (side == 1 and D(stop) <= liq) or (side == 3 and D(stop) >= liq):
                    raise RuleError(f'El stop {stop} quedaría más allá de la liquidación estimada {liq:.4f}')
            if self._available() < notional / leverage + fee:
                raise RuleError('Margen simulado disponible insuficiente incluyendo comisión')
        else:
            if current is None:
                raise RuleError('No hay posición que cerrar en ese lado')
            pending = sum((D(i['payload']['vol']) - D(i['filled']) for i in self.book.intents(('new', 'partially_filled', 'prepared', 'uncertain'))
                           if i['symbol'] == symbol and i['payload']['side'] == side), Decimal(0))
            if vol + pending > current['vol']:
                raise RuleError('Volumen de cierre superior a la posición (incluyendo cierres pendientes)')
            stop = take = None
        record = dict(symbol=symbol, side=side, type=kind, vol=str(vol), price=str(price), leverage=leverage or None,
                      open_type=1, notional=str(notional), stop_loss_price=_s(stop), take_profit_price=_s(take))
        return dict(symbol=symbol, opening=opening, record=record, venue=dict(symbol=symbol, direction='buy' if buy else 'sell',
                    kind=self.KIND[kind], qty=vol, price=None if kind == 5 else price, payload=record))

    def _reserved_margin(self):
        total = Decimal(0)
        for item in self.book.intents(('new', 'partially_filled', 'prepared', 'uncertain')):
            p = item['payload']
            if p['side'] in (1, 3):
                rules = self.rules[p['symbol']]
                left = rules.notional(D(p['vol']) - D(item['filled']), D(p['price']))
                total += left / p['leverage'] + left * rules.taker_fee
        return total

    def _available(self):
        margins = sum((D(r[0]) for r in self.book.db.execute('SELECT margin FROM positions')), Decimal(0))
        return self.book.balance(self.asset) - margins - self._reserved_margin()

    def _apply_fill(self, fill):
        item = self.book.db.execute('SELECT payload FROM intents WHERE client_id=?', (fill['client_id'],)).fetchone()
        payload = json.loads(item[0])
        symbol, side, vol, price = fill['symbol'], payload['side'], D(fill['qty']), D(fill['price'])
        rules = self.rules[symbol]
        notional = rules.notional(vol, price)
        fee = notional * (rules.taker_fee if fill['liquidity'] == 'taker' else rules.maker_fee)
        position_side = 'long' if side in (1, 4) else 'short'
        current = self._position(symbol, position_side)
        realized = -fee
        self.book.add(self.asset, -fee)
        if side in (1, 3):
            margin = (notional / payload['leverage']).quantize(Decimal('0.00000001'))
            if current:
                total = current['vol'] + vol
                entry = (current['entry'] * current['vol'] + price * vol) / total
                self.book.db.execute('UPDATE positions SET vol=?,entry=?,margin=?,realized=? WHERE symbol=? AND side=?',
                    (str(total), str(entry), str(current['margin'] + margin), str(current['realized'] - fee), symbol, position_side))
            else:
                self.book.db.execute('INSERT INTO positions VALUES(?,?,?,?,?,?,?,?,?,?,?)', (symbol, position_side, str(vol), str(price),
                    str(margin), payload['leverage'], payload.get('stop_loss_price'), payload.get('take_profit_price'),
                    str(-fee), '0', fill['at']))
        elif current is None:
            self.book.event('close_without_position', _parse(fill['at']), symbol=symbol, side=position_side,
                            note='Cierre ejecutado sin posición (p. ej. tras liquidación simulada); solo comisión')
        else:
            direction = 1 if position_side == 'long' else -1
            pnl = (price - current['entry']) * vol * rules.contract_size * direction
            self.book.add(self.asset, pnl)
            realized += pnl
            left = current['vol'] - vol
            if left <= 0:
                self.book.db.execute('DELETE FROM positions WHERE symbol=? AND side=?', (symbol, position_side))
            else:
                self.book.db.execute('UPDATE positions SET vol=?,margin=?,realized=? WHERE symbol=? AND side=?',
                    (str(left), str(current['margin'] * left / current['vol']), str(current['realized'] + pnl - fee), symbol, position_side))
        self.book.db.execute('INSERT INTO fills VALUES(?,?,?,?,?,?,?,?,?,?)', (fill['seq'], fill['client_id'], symbol,
            fill['direction'], str(vol), str(price), str(fee), fill['liquidity'], str(realized), fill['at']))

    def liquidation_price(self, symbol, side, position=None):
        """Isolated-margin approximation with tier-1 maintenance rate; MEXC's value depends on risk tiers and fees."""
        p = position or self._position(symbol, side)
        rules = self.rules[symbol]
        q = p['vol'] * rules.contract_size
        if side == 'long':
            return (p['entry'] * q - p['margin']) / (q * (1 - rules.mmr))
        return (p['entry'] * q + p['margin']) / (q * (1 + rules.mmr))

    def _venue_events(self, quotes, now, extra):
        """Funding and liquidation happen at the venue, so they run even with the session stopped."""
        for symbol, quote in quotes.items():
            fair = quote.get('fair')
            if fair is None:
                continue
            for side in ('long', 'short'):
                p = self._position(symbol, side)
                if p is None:
                    continue
                if (side == 'long' and fair <= self.liquidation_price(symbol, side, p)) or \
                   (side == 'short' and fair >= self.liquidation_price(symbol, side, p)):
                    self._liquidate(symbol, side, p, fair, now, 'Aproximación aislada: se pierde todo el margen de la posición')
            # Keep every announced settlement until it is crossed; the rate of a settlement
            # is the last one observed while that settlement was the next one.
            pending = self.funding_seen.setdefault(symbol, {})
            settle, rate = quote.get('next_settle_ms'), quote.get('funding_rate')
            if settle is not None and rate is not None and now.timestamp() * 1000 < int(settle):
                pending[int(settle)] = D(rate)
            for settle_ms in sorted(s for s in pending if now.timestamp() * 1000 >= s):
                self._fund(symbol, settle_ms, pending.pop(settle_ms), fair, now)

    def _fund(self, symbol, settle_ms, rate, fair, now):
        rules = self.rules[symbol]
        for side in ('long', 'short'):
            p = self._position(symbol, side)
            if p is None:
                continue
            if self.book.db.execute('SELECT 1 FROM funding WHERE symbol=? AND side=? AND settle_ms=?', (symbol, side, settle_ms)).fetchone():
                continue
            amount = p['vol'] * rules.contract_size * fair * rate * (-1 if side == 'long' else 1)
            with self.book.tx():
                self.book.add(self.asset, amount)
                self.book.db.execute('INSERT INTO funding VALUES(?,?,?,?,?)', (symbol, side, settle_ms, str(rate), str(amount)))
                self.book.db.execute('UPDATE positions SET funding=? WHERE symbol=? AND side=?', (str(p['funding'] + amount), symbol, side))
                self.book.event('funding', now, symbol=symbol, side=side, rate=rate, pnl=amount,
                                note='Tasa observada antes de la liquidación de financiación')

    def _protect(self, now):
        """TP/SL by position triggered locally on fair price (MEXC lossTrend/profitTrend=2)."""
        for symbol, side, vol, stop, take in self.book.db.execute('SELECT symbol,side,vol,stop,take FROM positions').fetchall():
            fair = self.quotes.get(symbol, {}).get('fair')
            if fair is None or not (stop or take):
                continue
            long = side == 'long'
            hit = (stop and ((fair <= D(stop)) if long else (fair >= D(stop)))) or (take and ((fair >= D(take)) if long else (fair <= D(take))))
            if not hit:
                continue
            count = self.book.db.execute("SELECT COUNT(*) FROM intents WHERE origin='protection' AND symbol=?", (symbol,)).fetchone()[0]
            try:
                self.submit(f'tpsl-{symbol}-{side}-{count:06d}', dict(symbol=symbol, side=4 if long else 2, type=5, vol=vol),
                            origin='protection')
            except RuleError as error:
                with self.book.tx():
                    self.book.event('protection_blocked', now, symbol=symbol, reason=str(error))

    def cost_breakdown(self, symbol, side, p):
        """Nominal exposure, margin, entry costs and the stop expressed on price and on margin.

        The stop is a trigger: slippage, gaps or delays can make the exit worse than these estimates.
        """
        rules = self.rules[symbol]
        nominal = rules.notional(p['vol'], p['entry'])
        open_side = 1 if side == 'long' else 3
        fees = self.book.db.execute("SELECT COALESCE(SUM(CAST(f.fee AS REAL)),0) FROM fills f JOIN intents i ON f.client_id=i.client_id "
                                    "WHERE f.symbol=? AND json_extract(i.payload,'$.side')=? AND f.at>=?",
                                    (symbol, open_side, p['opened_at'])).fetchone()[0]
        entry_fee = D(fees).quantize(Decimal('0.00000001'))
        out = dict(nominal=str(nominal.quantize(Decimal('0.0001'))), entry_fee=str(entry_fee),
                   entry_budget_used=str((nominal + entry_fee).quantize(Decimal('0.0001'))),
                   stop_move_pct=None, stop_pct_of_margin=None, est_loss_at_stop=None)
        if p['stop']:
            move = abs(D(p['stop']) - p['entry']) / p['entry']
            exit_fee = rules.notional(p['vol'], D(p['stop'])) * rules.taker_fee
            loss = nominal * move + entry_fee + exit_fee
            out.update(stop_move_pct=str((move * 100).quantize(Decimal('0.01'))),
                       stop_pct_of_margin=str((loss / p['margin'] * 100).quantize(Decimal('0.01'))) if p['margin'] else None,
                       est_loss_at_stop=str(loss.quantize(Decimal('0.0001'))))
        return out

    def set_protection(self, symbol, side, stop=None, take=None):
        p = self._position(symbol, side)
        if p is None:
            raise RuleError('Sin posición')
        if self.risk.require_stop_loss and stop is None:
            raise RuleError('La configuración exige stop')
        rules = self.rules[symbol]
        for value in (stop, take):
            if value is not None:
                rules.check(p['vol'], value, p['leverage'], 1, False)
        with self.book.tx():
            self.book.db.execute('UPDATE positions SET stop=?,take=? WHERE symbol=? AND side=?', (_s(stop), _s(take), symbol, side))
            self.book.event('protection_set', self.clock(), symbol=symbol, side=side, stop=stop, take=take)

    def open_positions(self):
        out = []
        for symbol, side in self.book.db.execute('SELECT symbol,side FROM positions').fetchall():
            p = self._position(symbol, side)
            out.append(dict(symbol=symbol, direction=side, size=p['vol'], stop=p['stop'], take=p['take'],
                            liquidation=self.liquidation_price(symbol, side, p), opened_at=_parse(p['opened_at'])))
        return out

    def last_exit(self, symbol):
        rows = self.book.db.execute("SELECT max(f.at) FROM fills f JOIN intents i ON f.client_id=i.client_id "
                                    "WHERE f.symbol=? AND json_extract(i.payload,'$.side') IN (2,4)", (symbol,)).fetchone()
        liq = self.book.db.execute("SELECT max(at) FROM events WHERE kind='liquidation_simulated' AND json_extract(detail,'$.symbol')=?",
                                   (symbol,)).fetchone()
        stamps = [_parse(x) for x in (rows[0], liq[0]) if x]
        return max(stamps) if stamps else None

    def _liquidate(self, symbol, side, p, price, now, note):
        close_side = 4 if side == 'long' else 2
        for item in self.book.intents(('new', 'partially_filled')):
            if item['symbol'] == symbol and item['payload']['side'] == close_side:
                self.venue.cancel(item['client_id'], now, 'Posición liquidada (simulación)')
        with self.book.tx():
            self.book.db.execute('DELETE FROM positions WHERE symbol=? AND side=?', (symbol, side))
            self.book.add(self.asset, -p['margin'])
            self.book.event('liquidation_simulated', now, symbol=symbol, side=side, fair=price, pnl=-p['margin'], note=note)

    def _gap_exit(self, position, kind, price, bar, now):
        symbol, side = position['symbol'], position['direction']
        p = self._position(symbol, side)
        if p is None:
            return
        if kind == 'liquidation':
            return self._liquidate(symbol, side, p, price, now, f'Reconstruida con la barra {bar["open_time"]} del hueco de observación')
        tick = self.rules[symbol].price_unit
        price = (price / tick).to_integral_value() * tick
        quote = dict(bid=price, ask=price, fair=price)
        self._with_quote(symbol, quote, f'gap-{symbol}-{side}-{bar["open_time"]}-{kind}',
                         dict(symbol=symbol, side=4 if side == 'long' else 2, type=5, vol=str(p['vol'])))

    def status(self):
        out = []
        for symbol, side in self.book.db.execute('SELECT symbol,side FROM positions').fetchall():
            p = self._position(symbol, side)
            fair = self.quotes.get(symbol, {}).get('fair')
            rules = self.rules[symbol]
            direction = 1 if side == 'long' else -1
            upnl = fair and (fair - p['entry']) * p['vol'] * rules.contract_size * direction
            out.append(dict(symbol=symbol, side=side, vol=str(p['vol']), entry=str(p['entry']), margin=str(p['margin']),
                            leverage=p['leverage'], stop=p['stop'], take=p['take'], funding=str(p['funding']),
                            realized=str(p['realized']), fair=_s(fair), unrealized=_s(upnl),
                            liquidation_estimate=str(self.liquidation_price(symbol, side, p).quantize(rules.price_unit)),
                            **self.cost_breakdown(symbol, side, p)))
        realized = sum((D(r[0]) for r in self.book.db.execute('SELECT realized FROM fills')), Decimal(0))
        funding = sum((D(r[0]) for r in self.book.db.execute('SELECT amount FROM funding')), Decimal(0))
        return dict(balance=str(self.book.balance(self.asset)), available=str(self._available()), asset=self.asset,
                    positions=out, realized=str(realized), funding=str(funding), daily_realized=str(self.daily_realized()))


def _s(value):
    return None if value is None else str(value)
