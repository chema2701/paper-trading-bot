"""Local simulated venue, persisted separately from the accounting book.

It stands in for MEXC's matching engine so that lost responses are a real
uncertainty: the book only learns the outcome by querying the client id,
exactly as it would with MEXC (spot origClientOrderId / futures externalOid).

Matching approximations (documented, not MEXC behaviour):
- Top of book only; no depth walk and no queue position.
- Spot MARKET/IOC fill at most the displayed top quantity; remainder cancelled.
- Futures tickers expose no top size: marketable orders fill completely at bid1/ask1.
- Resting LIMIT orders fill entirely when the opposite top price reaches them.
"""
import json
import sqlite3
from decimal import Decimal
from pathlib import Path


class LostResponse(Exception):
    """The venue accepted the order but the reply never arrived."""


class NotReceived(ConnectionError):
    """The request failed before the venue saw it."""


class Duplicate(Exception):
    """Client id already used; MEXC rejects repeated client ids too."""


SCHEMA = '''
CREATE TABLE IF NOT EXISTS v_orders(client_id TEXT PRIMARY KEY, symbol TEXT NOT NULL, direction TEXT NOT NULL,
  kind TEXT NOT NULL, price TEXT, qty TEXT NOT NULL, top_qty TEXT, filled TEXT NOT NULL, status TEXT NOT NULL,
  reason TEXT, payload TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS v_fills(seq INTEGER PRIMARY KEY AUTOINCREMENT, client_id TEXT NOT NULL, symbol TEXT NOT NULL,
  direction TEXT NOT NULL, qty TEXT NOT NULL, price TEXT NOT NULL, liquidity TEXT NOT NULL, at TEXT NOT NULL);
'''
OPEN = ('new', 'partially_filled')


class SimVenue:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript(SCHEMA)
        self.fault = None          # tests only: 'lost_after_accept' | 'fail_before_accept' | 'query_down'

    def close(self):
        self.db.close()

    def _take_fault(self, *names):
        if self.fault in names:
            fault, self.fault = self.fault, None
            return fault
        return None

    def submit(self, client_id, order, quote, now):
        """order: symbol, direction buy|sell, kind MARKET|LIMIT|POST_ONLY|IOC|FOK, qty, price (opt), payload."""
        if self._take_fault('fail_before_accept'):
            raise NotReceived('Conexión cerrada antes de que el venue recibiera la orden')
        at = now.isoformat()
        try:
            self.db.execute('BEGIN IMMEDIATE')
            if self.db.execute('SELECT 1 FROM v_orders WHERE client_id=?', (client_id,)).fetchone():
                self.db.execute('ROLLBACK')
                raise Duplicate(client_id)
            self.db.execute('INSERT INTO v_orders VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)', (client_id, order['symbol'],
                order['direction'], order['kind'], _s(order.get('price')), str(order['qty']), _s(order.get('top_qty')),
                '0', 'new', None, json.dumps(order.get('payload', {}), default=str), at, at))
            self._match_one(client_id, quote, at, initial=True)
            self.db.execute('COMMIT')
        except Duplicate:
            raise
        except BaseException:
            if self.db.in_transaction:
                self.db.execute('ROLLBACK')
            raise
        if self._take_fault('lost_after_accept'):
            raise LostResponse('Orden aceptada; respuesta perdida')
        return self.query(client_id)

    def query(self, client_id):
        if self.fault == 'query_down':          # persists until cleared, like an outage
            raise NotReceived('Consulta sin respuesta')
        row = self.db.execute('SELECT client_id,symbol,direction,kind,price,qty,filled,status,reason,created_at,updated_at '
                              'FROM v_orders WHERE client_id=?', (client_id,)).fetchone()
        if row is None:
            return None
        keys = ('client_id', 'symbol', 'direction', 'kind', 'price', 'qty', 'filled', 'status', 'reason', 'created_at', 'updated_at')
        return dict(zip(keys, row))

    def cancel(self, client_id, now, reason='cancelled'):
        with_tx = self.db.execute('UPDATE v_orders SET status=?,reason=?,updated_at=? WHERE client_id=? AND status IN (?,?)',
                                  ('canceled', reason, now.isoformat(), client_id) + OPEN)
        return with_tx.rowcount == 1

    def open_orders(self, symbol=None):
        sql = 'SELECT client_id FROM v_orders WHERE status IN (?,?)' + (' AND symbol=?' if symbol else '')
        return [r[0] for r in self.db.execute(sql, OPEN + ((symbol,) if symbol else ()))]

    def fills_after(self, seq):
        rows = self.db.execute('SELECT seq,client_id,symbol,direction,qty,price,liquidity,at FROM v_fills WHERE seq>? ORDER BY seq', (seq,))
        return [dict(zip(('seq', 'client_id', 'symbol', 'direction', 'qty', 'price', 'liquidity', 'at'), r)) for r in rows]

    def match(self, quotes, now):
        """quotes: {symbol: dict(bid, ask, bid_qty?, ask_qty?)} with Decimals."""
        at = now.isoformat()
        self.db.execute('BEGIN IMMEDIATE')
        try:
            for client_id, symbol in self.db.execute('SELECT client_id,symbol FROM v_orders WHERE status IN (?,?)', OPEN).fetchall():
                if symbol in quotes:
                    self._match_one(client_id, quotes[symbol], at, initial=False)
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK')
            raise

    def _match_one(self, client_id, quote, at, initial):
        symbol, direction, kind, price, qty, top_qty, filled = self.db.execute(
            'SELECT symbol,direction,kind,price,qty,top_qty,filled FROM v_orders WHERE client_id=?', (client_id,)).fetchone()
        qty, filled = Decimal(qty), Decimal(filled)
        price = Decimal(price) if price is not None else None
        buy = direction == 'buy'
        touch = quote['ask'] if buy else quote['bid']
        size = quote.get('ask_qty' if buy else 'bid_qty')
        crosses = price is None or (touch <= price if buy else touch >= price)
        remaining = qty - filled
        if initial and kind == 'POST_ONLY' and crosses:
            return self._set(client_id, filled, 'rejected', 'Post-only/LIMIT_MAKER cruzaría el libro', at)
        if not crosses:
            if kind in ('MARKET', 'IOC', 'FOK'):
                return self._set(client_id, filled, 'canceled', 'Sin precio ejecutable inmediato', at)
            return None
        fill_qty = remaining if size is None else min(remaining, size)
        if kind == 'FOK' and fill_qty < remaining:
            return self._set(client_id, filled, 'canceled', 'FOK sin cantidad suficiente en el mejor nivel', at)
        if fill_qty <= 0:
            return None
        liquidity = 'taker' if initial else 'maker'
        fill_price = touch if initial or price is None else price
        self.db.execute('INSERT INTO v_fills(client_id,symbol,direction,qty,price,liquidity,at) VALUES(?,?,?,?,?,?,?)',
                        (client_id, symbol, direction, str(fill_qty), str(fill_price), liquidity, at))
        filled += fill_qty
        if filled >= qty:
            return self._set(client_id, filled, 'filled', None, at)
        if kind in ('MARKET', 'IOC'):
            return self._set(client_id, filled, 'canceled', 'Resto sin liquidez en el mejor nivel', at)
        return self._set(client_id, filled, 'partially_filled', None, at)

    def _set(self, client_id, filled, status, reason, at):
        self.db.execute('UPDATE v_orders SET filled=?,status=?,reason=?,updated_at=? WHERE client_id=?',
                        (str(filled), status, reason, at, client_id))


def _s(value):
    return None if value is None else str(value)
