"""Persistent journal of the OKX DEMO account activity driven by this bot (runtime/okx-demo/journal.sqlite3).

The source of truth is OKX: order states and fills are written from OKX answers/pushes (REST order details, fills,
orders channel). The journal adds what OKX cannot know: why an order was sent (decision, policy), which position it
belongs to and how the bot protects it. Every row is tagged platform=okx, environment=demo; no MEXC data is stored here.

Intent life cycle (client id = clOrdId, created and saved BEFORE sending):
  prepared -> submitted -> live/partially_filled -> filled | canceled          (OKX states)
  prepared/submitted -> uncertain (no reply) -> resolved by GET order?clOrdId -> OKX state | not_received
  prepared -> rejected (OKX answered sCode != 0)
"""
import json
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

SCHEMA = '''
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS intents(cl_ord_id TEXT PRIMARY KEY, inst_id TEXT NOT NULL, inst_type TEXT NOT NULL, purpose TEXT NOT NULL,
  direction TEXT NOT NULL, side TEXT NOT NULL, pos_side TEXT, td_mode TEXT NOT NULL, ord_type TEXT NOT NULL, sz TEXT NOT NULL,
  px TEXT, status TEXT NOT NULL, ord_id TEXT, acc_fill_sz TEXT NOT NULL DEFAULT '0', avg_px TEXT, fee TEXT, fee_ccy TEXT,
  reason TEXT, policy TEXT, position_id TEXT, payload TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  exp_ms INTEGER, platform TEXT NOT NULL DEFAULT 'okx', environment TEXT NOT NULL DEFAULT 'demo');
CREATE TABLE IF NOT EXISTS fills(inst_id TEXT NOT NULL, trade_id TEXT NOT NULL, cl_ord_id TEXT, ord_id TEXT, side TEXT NOT NULL,
  pos_side TEXT, fill_px TEXT NOT NULL, fill_sz TEXT NOT NULL, fee TEXT NOT NULL, fee_ccy TEXT, fill_pnl TEXT, exec_type TEXT,
  ts INTEGER NOT NULL, position_id TEXT, role TEXT, source TEXT NOT NULL, platform TEXT NOT NULL DEFAULT 'okx',
  environment TEXT NOT NULL DEFAULT 'demo', PRIMARY KEY(inst_id, trade_id));
CREATE TABLE IF NOT EXISTS positions(position_id TEXT PRIMARY KEY, inst_id TEXT NOT NULL, inst_type TEXT NOT NULL, direction TEXT NOT NULL,
  status TEXT NOT NULL, opened_at TEXT NOT NULL, closed_at TEXT, entry_cl_ord_id TEXT NOT NULL, stop_px TEXT, take_px TEXT,
  protection TEXT NOT NULL DEFAULT 'pendiente', algo_ids TEXT, policy TEXT, close_reason TEXT, note TEXT,
  platform TEXT NOT NULL DEFAULT 'okx', environment TEXT NOT NULL DEFAULT 'demo');
CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, at TEXT NOT NULL, detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS equity(at TEXT PRIMARY KEY, total_eq TEXT, usdt_eq TEXT, usdt_avail TEXT, upl TEXT);
CREATE INDEX IF NOT EXISTS fills_ts ON fills(ts);
CREATE INDEX IF NOT EXISTS intents_status ON intents(status);
'''
OPEN_STATUSES = ('prepared', 'submitted', 'uncertain', 'live', 'partially_filled')
TERMINAL = ('filled', 'canceled', 'mmp_canceled', 'rejected', 'not_received')


def utc():
    return datetime.now(timezone.utc)


def new_client_id(prefix='pd'):
    """Alphanumeric, <= 32 chars (OKX clOrdId rule), unique: prefix + base36 ms time + 10 random hex."""
    ms = int(time.time() * 1000)
    digits = '0123456789abcdefghijklmnopqrstuvwxyz'
    out = ''
    while ms:
        ms, r = divmod(ms, 36)
        out = digits[r] + out
    return f'{prefix}{out}{secrets.token_hex(5)}'


class Journal:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript(SCHEMA)
        self.lock = threading.RLock()
        if self.meta('platform') is None:
            with self.tx():
                self.set_meta('platform', 'okx')
                self.set_meta('environment', 'demo')
                self.set_meta('created_at', utc().isoformat())
        if self.meta('platform') != 'okx' or self.meta('environment') != 'demo':
            raise RuntimeError('El diario no pertenece a OKX DEMO: no se mezcla con otros entornos')

    def close(self):
        self.db.close()

    @contextmanager
    def tx(self):
        with self.lock:
            self.db.execute('BEGIN IMMEDIATE')
            try:
                yield self.db
            except BaseException:
                self.db.execute('ROLLBACK')
                raise
            self.db.execute('COMMIT')

    def meta(self, k):
        row = self.db.execute('SELECT v FROM meta WHERE k=?', (k,)).fetchone()
        return row[0] if row else None

    def set_meta(self, k, v):
        self.db.execute('INSERT OR REPLACE INTO meta VALUES(?,?)', (k, str(v)))

    def event(self, kind, **detail):
        self.db.execute('INSERT INTO events(kind, at, detail) VALUES(?,?,?)',
                        (kind, utc().isoformat(), json.dumps(detail, default=str, ensure_ascii=False)))

    def log(self, kind, **detail):
        with self.tx():
            self.event(kind, **detail)

    # ---- intents --------------------------------------------------------------------------------
    def prepare(self, cl_ord_id, inst, purpose, direction, side, pos_side, td_mode, ord_type, sz, px, policy, position_id, payload,
                exp_ms, decision=None):
        now = utc().isoformat()
        with self.tx():
            self.db.execute('INSERT INTO intents(cl_ord_id, inst_id, inst_type, purpose, direction, side, pos_side, td_mode, ord_type, sz, px,'
                            ' status, policy, position_id, payload, created_at, updated_at, exp_ms) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (cl_ord_id, inst.inst_id, inst.inst_type, purpose, direction, side, pos_side, td_mode, ord_type, str(sz),
                             None if px is None else str(px), 'prepared', policy, position_id, json.dumps(payload), now, now, exp_ms))
            self.event('order_prepared', cl_ord_id=cl_ord_id, inst_id=inst.inst_id, purpose=purpose, direction=direction, side=side,
                       sz=str(sz), px=None if px is None else str(px), policy=policy, decision=decision)

    def set_status(self, cl_ord_id, status, **fields):
        cols = dict(fields, status=status, updated_at=utc().isoformat())
        with self.tx():
            self.db.execute(f'UPDATE intents SET {", ".join(k + "=?" for k in cols)} WHERE cl_ord_id=?',
                            [None if v is None else str(v) for v in cols.values()] + [cl_ord_id])
            self.event('order_status', cl_ord_id=cl_ord_id, status=status, **{k: v for k, v in fields.items() if k != 'payload'})

    def apply_okx_order(self, order):
        """Update an intent from an OKX order record (REST order details or orders-channel push). Returns the intent or None."""
        cid = order.get('clOrdId')
        if not cid:
            return None
        row = self.intent(cid)
        if row is None:
            return None
        state = order.get('state') or row['status']
        changed = (state != row['status'] or (order.get('accFillSz') or '0') != row['acc_fill_sz'] or
                   (order.get('ordId') and order.get('ordId') != row['ord_id']))
        if changed:
            self.set_status(cid, state, ord_id=order.get('ordId') or row['ord_id'], acc_fill_sz=order.get('accFillSz') or row['acc_fill_sz'],
                            avg_px=order.get('avgPx') or row['avg_px'], fee=order.get('fee') or row['fee'],
                            fee_ccy=order.get('feeCcy') or row['fee_ccy'],
                            reason=(order.get('cancelSourceReason') or row['reason']) if state == 'canceled' else row['reason'])
        return self.intent(cid)

    def intent(self, cl_ord_id):
        cur = self.db.execute('SELECT * FROM intents WHERE cl_ord_id=?', (cl_ord_id,))
        row = cur.fetchone()
        return dict(zip([c[0] for c in cur.description], row)) if row else None

    def intents(self, statuses=None, limit=200, purpose=None):
        sql, args = 'SELECT * FROM intents', []
        where = []
        if statuses:
            where.append(f'status IN ({",".join("?" * len(statuses))})')
            args += list(statuses)
        if purpose:
            where.append('purpose=?')
            args.append(purpose)
        if where:
            sql += ' WHERE ' + ' AND '.join(where)
        sql += ' ORDER BY created_at DESC LIMIT ?'
        cur = self.db.execute(sql, args + [limit])
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    # ---- fills (from OKX) -------------------------------------------------------------------------
    def add_fill(self, fill, source):
        """Insert an OKX fill once (inst_id + tradeId). Returns True when new."""
        trade = fill.get('tradeId')
        if not trade or trade == '0':
            return False
        cid = fill.get('clOrdId') or None
        intent = self.intent(cid) if cid else None
        position = intent['position_id'] if intent else None
        role = intent['purpose'] if intent else None
        with self.tx():
            cur = self.db.execute('INSERT OR IGNORE INTO fills(inst_id, trade_id, cl_ord_id, ord_id, side, pos_side, fill_px, fill_sz, fee, fee_ccy,'
                                  ' fill_pnl, exec_type, ts, position_id, role, source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                                  (fill['instId'], trade, cid, fill.get('ordId'), fill.get('side'), fill.get('posSide'),
                                   fill.get('fillPx'), fill.get('fillSz'), fill.get('fee') or fill.get('fillFee') or '0',
                                   fill.get('feeCcy') or fill.get('fillFeeCcy'), fill.get('fillPnl') or fill.get('pnl'),
                                   fill.get('execType'), int(fill.get('fillTime') or fill.get('ts') or 0), position, role, source))
            new = cur.rowcount == 1
            if new:
                self.event('fill', inst_id=fill['instId'], trade_id=trade, cl_ord_id=cid, side=fill.get('side'), px=fill.get('fillPx'),
                           sz=fill.get('fillSz'), fee=fill.get('fee') or fill.get('fillFee'), source=source, position_id=position, role=role)
        return new

    def fills(self, position_id=None, inst_id=None, since_ms=None, limit=500):
        sql, args, where = 'SELECT * FROM fills', [], []
        if position_id:
            where.append('position_id=?')
            args.append(position_id)
        if inst_id:
            where.append('inst_id=?')
            args.append(inst_id)
        if since_ms:
            where.append('ts>=?')
            args.append(since_ms)
        if where:
            sql += ' WHERE ' + ' AND '.join(where)
        cur = self.db.execute(sql + ' ORDER BY ts DESC LIMIT ?', args + [limit])
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    def unassigned_fills(self, inst_id, side, since_ms):
        cur = self.db.execute('SELECT * FROM fills WHERE inst_id=? AND side=? AND position_id IS NULL AND ts>=? ORDER BY ts',
                              (inst_id, side, since_ms))
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    def assign_fill(self, inst_id, trade_id, position_id, role):
        with self.tx():
            self.db.execute('UPDATE fills SET position_id=?, role=? WHERE inst_id=? AND trade_id=?', (position_id, role, inst_id, trade_id))
            self.event('fill_assigned', inst_id=inst_id, trade_id=trade_id, position_id=position_id, role=role)

    # ---- positions ----------------------------------------------------------------------------------
    def open_position(self, position_id, inst, direction, entry_cl_ord_id, stop, take, policy):
        with self.tx():
            self.db.execute('INSERT OR IGNORE INTO positions(position_id, inst_id, inst_type, direction, status, opened_at, entry_cl_ord_id,'
                            ' stop_px, take_px, policy) VALUES(?,?,?,?,?,?,?,?,?,?)',
                            (position_id, inst.inst_id, inst.inst_type, direction, 'opening', utc().isoformat(), entry_cl_ord_id,
                             str(stop), str(take), policy))

    def update_position(self, position_id, **fields):
        if not fields:
            return
        with self.tx():
            self.db.execute(f'UPDATE positions SET {", ".join(k + "=?" for k in fields)} WHERE position_id=?',
                            [None if v is None else (json.dumps(v) if isinstance(v, (list, dict)) else str(v)) for v in fields.values()]
                            + [position_id])
            self.event('position_update', position_id=position_id, **fields)

    def positions(self, statuses=('opening', 'open', 'closing')):
        cur = self.db.execute(f'SELECT * FROM positions WHERE status IN ({",".join("?" * len(statuses))}) ORDER BY opened_at',
                              list(statuses))
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    def position(self, position_id):
        cur = self.db.execute('SELECT * FROM positions WHERE position_id=?', (position_id,))
        row = cur.fetchone()
        return dict(zip([c[0] for c in cur.description], row)) if row else None

    def position_amounts(self, position):
        """(open_qty, entry_qty, avg_entry, exit_qty, avg_exit, fees_usdt_estimate, realized_gross) from OKX fills only.
        SPOT buy fees are charged in the base currency: the net base received is fill_sz + fee (fee is negative)."""
        rows = self.db.execute('SELECT role, side, fill_px, fill_sz, fee, fee_ccy FROM fills WHERE position_id=? ORDER BY ts',
                               (position['position_id'],)).fetchall()
        entry_qty = entry_gross = exit_qty = entry_cost = exit_value = fees = Decimal(0)
        for role, side, px, sz, fee, fee_ccy in rows:
            px, sz, fee = Decimal(px), Decimal(sz), Decimal(fee or '0')
            base_fee = position['inst_type'] == 'SPOT' and fee_ccy and fee_ccy != 'USDT'
            if role == 'entry':
                entry_qty += sz + (fee if base_fee else 0)
                entry_gross += sz
                entry_cost += px * sz
            else:
                exit_qty += sz
                exit_value += px * sz
            fees += (fee * px) if base_fee else fee
        avg_entry = entry_cost / entry_gross if entry_gross else Decimal(0)
        avg_exit = exit_value / exit_qty if exit_qty else None
        return entry_qty - exit_qty, entry_qty, avg_entry, exit_qty, avg_exit, fees

    def recent_events(self, limit=60):
        rows = self.db.execute('SELECT seq, kind, at, detail FROM events ORDER BY seq DESC LIMIT ?', (limit,)).fetchall()
        return [dict(seq=s, kind=k, at=a, detail=json.loads(d)) for s, k, a, d in rows]

    def sample_equity(self, total_eq, usdt_eq, usdt_avail, upl):
        with self.tx():
            self.db.execute('INSERT OR REPLACE INTO equity VALUES(?,?,?,?,?)', (utc().isoformat(), str(total_eq), str(usdt_eq),
                                                                                str(usdt_avail), str(upl)))

    def equity_series(self, since_iso):
        rows = self.db.execute('SELECT at, total_eq, usdt_eq FROM equity WHERE at>=? ORDER BY at', (since_iso,)).fetchall()
        return [dict(at=a, total_eq=t, usdt_eq=u) for a, t, u in rows]

    def backup(self, destination):
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        target = sqlite3.connect(destination)
        with self.lock:
            self.db.backup(target)
        target.close()
