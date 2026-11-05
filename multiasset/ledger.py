"""V2 copy-only migration and durable multi-symbol outbox/accounting.

Legacy tables are retained as migration evidence. ma_fills, identified by broker
activity ID, are authoritative. Every write requires the existing cross-process
accounting lock. Network never runs within a SQLite transaction.
"""
import hashlib
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from broker.alpaca_paper import MODE, PAPER_URL, PaperError, number, regular_path
from execution.accounting_lock import exigir_ciclo, contexto_datos
from execution.alpaca_ledger import APP_ID, BROKER_STATUSES, TERMINAL
from multiasset.settings import encoded
from multiasset.provider import instant
from multiasset.evidence import PendingEvidence, SnapshotMismatch

SUPPORTED_STATUSES = BROKER_STATUSES | {'held'}


def stamp():
    return datetime.now(timezone.utc).isoformat()


def identity(account_id, key):
    return 'ma-' + hashlib.sha256((account_id + ':' + key).encode()).hexdigest()[:32]


def database(config):
    return regular_path(config.root / 'runtime' / 'multiasset-paper' / config.account_id / 'account.sqlite3')


SCHEMA = '''
CREATE TABLE ma_meta(singleton INTEGER PRIMARY KEY CHECK(singleton=1), origin_hash TEXT NOT NULL,
 configuration TEXT, paused INTEGER NOT NULL DEFAULT 1, session_owner TEXT, session_active INTEGER NOT NULL DEFAULT 0);
CREATE TABLE ma_orders(client_order_id TEXT PRIMARY KEY, intent_key TEXT UNIQUE NOT NULL,
 symbol TEXT NOT NULL, side TEXT NOT NULL, request TEXT NOT NULL, status TEXT NOT NULL,
 broker_id TEXT UNIQUE, parent TEXT REFERENCES ma_orders(client_order_id), filled_qty TEXT NOT NULL DEFAULT '0',
 snapshot TEXT NOT NULL DEFAULT '{}', updated_at TEXT NOT NULL);
CREATE UNIQUE INDEX ma_active_symbol ON ma_orders(symbol) WHERE parent IS NULL
 AND status NOT IN ('filled','rejected','canceled','expired');
CREATE TABLE ma_fills(id TEXT PRIMARY KEY, client_order_id TEXT NOT NULL REFERENCES ma_orders(client_order_id),
 broker_order_id TEXT NOT NULL, symbol TEXT NOT NULL, qty TEXT NOT NULL, price TEXT NOT NULL,
 side TEXT NOT NULL, transaction_time TEXT NOT NULL);
CREATE TABLE ma_days(day TEXT PRIMARY KEY, previous_equity TEXT NOT NULL, breached INTEGER NOT NULL DEFAULT 0);
CREATE TABLE ma_events(seq INTEGER PRIMARY KEY, at TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL);
CREATE TABLE ma_analysis(singleton INTEGER PRIMARY KEY CHECK(singleton=1), at TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE ma_analysis_history(seq INTEGER PRIMARY KEY, at TEXT NOT NULL, payload TEXT NOT NULL);
PRAGMA user_version=2;
'''


def replay(initial_cash, fills):
    cash, positions = number(initial_cash), {}
    # Insertion order preserves cumulative cost/realized P&L across partial fills.
    for fill in fills:
        q, p = number(fill['qty']), number(fill['price'])
        if q <= 0 or p <= 0 or fill['side'] not in {'buy', 'sell'}:
            raise PaperError('Ejecución inválida')
        pos = positions.setdefault(fill['symbol'], dict(qty=Decimal(0), cost=Decimal(0), realized=Decimal(0)))
        if fill['side'] == 'buy':
            cash -= q * p
            pos['qty'] += q
            pos['cost'] += q * p
        else:
            if q > pos['qty']:
                raise PaperError('Una ejecución vendería más que la posición larga')
            basis = pos['cost'] * q / pos['qty']
            pos['realized'] += q * p - basis
            pos['qty'] -= q
            pos['cost'] -= basis
            cash += q * p
    if cash < 0:
        raise PaperError('El libro presenta deuda')
    return cash, {s: {k: str(v) for k, v in p.items()} for s, p in positions.items()}


def migrate_copy(source, config):
    """Explicit offline operation. Reads v1; creates v2 at a NEW fixed path only."""
    source, target = regular_path(source), database(config)
    if source == target or target.exists():
        raise PaperError('Migración solo a una base independiente nueva; nunca reemplaza ni reinicia')
    with contexto_datos(target.parent):
        with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as src:
            src.row_factory = sqlite3.Row
            if (src.execute('PRAGMA integrity_check').fetchone()[0] != 'ok'
                    or src.execute('PRAGMA application_id').fetchone()[0] != APP_ID
                    or src.execute('PRAGMA user_version').fetchone()[0] != 1
                    or src.execute('PRAGMA foreign_key_check').fetchone() is not None):
                raise PaperError('Origen no es una base Alpaca Paper v1 íntegra')
            b = dict(src.execute('SELECT * FROM binding').fetchone())
            if (b['account_id'], b['mode'], b['endpoint']) != (config.account_id, MODE, PAPER_URL):
                raise PaperError('Origen pertenece a otra cuenta o modalidad')
            intents = [dict(r) for r in src.execute('SELECT * FROM intents ORDER BY rowid')]
            fills = [dict(r, symbol='SPY') for r in src.execute('SELECT * FROM fills ORDER BY transaction_time,id')]
            cash, positions = replay(b['initial_cash'], fills)
            if cash != number(b['cash']) or number(positions.get('SPY', {}).get('qty', '0')) != number(b['qty']):
                raise PaperError('Origen no concuerda con sus ejecuciones; no se corrige')
            # Hash of a consistent logical SQLite snapshot; no secret configuration.
            fingerprint = hashlib.sha256('\n'.join(src.iterdump()).encode()).hexdigest()
            fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
            with closing(sqlite3.connect(target, isolation_level=None)) as dst:
                src.backup(dst)
                dst.execute('PRAGMA synchronous=EXTRA')
                dst.executescript(SCHEMA)
                dst.execute('BEGIN IMMEDIATE')
                try:
                    dst.execute('UPDATE binding SET database_path=?', (str(target),))
                    dst.execute('INSERT INTO ma_meta(singleton,origin_hash) VALUES(1,?)', (fingerprint,))
                    for row in intents:
                        request = json.loads(row['request'])
                        if request.get('symbol') != 'SPY':
                            raise PaperError('Orden heredada no soportada')
                        dst.execute('INSERT INTO ma_orders(client_order_id,intent_key,symbol,side,request,status,broker_id,filled_qty,updated_at) VALUES(?,?,?,?,?,?,?,?,?)',
                                    (row['client_order_id'], row['intent_key'], 'SPY', request['side'], row['request'], row['status'], row['broker_id'], row['filled_qty'], row['updated_at']))
                    for row in fills:
                        dst.execute('INSERT INTO ma_fills VALUES(?,?,?,?,?,?,?,?)',
                            tuple(row[k] for k in ['id', 'client_order_id', 'broker_order_id', 'symbol', 'qty', 'price', 'side', 'transaction_time']))
                    dst.execute('INSERT INTO ma_events(at,kind,detail) VALUES(?,?,?)',
                                (stamp(), 'migration', encoded(dict(origin_hash=fingerprint, copied=True, entries_enabled=False))))
                    dst.commit()
                except BaseException:
                    dst.rollback()
                    raise
        book = Ledger(config)
        return book.report()


class Ledger:
    def __init__(self, config):
        self.config, self.path = config, database(config)
        self._observation = None

    def connect(self):
        exigir_ciclo(self.path.parent)
        regular_path(self.path)
        if not self.path.is_file():
            raise PaperError('Falta migración explícita a una base v2 nueva; no se vincula una cuenta vacía')
        c = sqlite3.connect(self.path.as_uri() + '?mode=rw', uri=True, isolation_level=None, timeout=5)
        c.row_factory = sqlite3.Row
        try:
            c.execute('PRAGMA foreign_keys=ON')
            c.execute('PRAGMA synchronous=EXTRA')
            if (c.execute('PRAGMA quick_check').fetchone()[0] != 'ok'
                    or c.execute('PRAGMA application_id').fetchone()[0] != APP_ID
                    or c.execute('PRAGMA user_version').fetchone()[0] != 2
                    or c.execute('PRAGMA journal_mode').fetchone()[0] != 'delete'
                    or c.execute('PRAGMA foreign_key_check').fetchone() is not None):
                raise PaperError('Base multiactivo incompatible o dañada')
            b = c.execute('SELECT * FROM binding').fetchone()
            if not b or (b['account_id'], b['mode'], b['endpoint'], b['database_path']) != (
                    self.config.account_id, MODE, PAPER_URL, str(self.path)):
                raise PaperError('Identidad/ruta de la base multiactivo no coincide')
            cash, positions = self.state(c)
            if number(b['cash']) != cash or number(b['qty']) != number(positions.get('SPY', {}).get('qty', '0')):
                raise PaperError('Contabilidad multiactivo alterada; no se repara')
            return c
        except BaseException:
            c.close()
            raise

    @contextmanager
    def tx(self):
        if self._observation is not None:
            exigir_ciclo(self.path.parent)
            yield self._observation
            return
        with closing(self.connect()) as c:
            c.execute('BEGIN IMMEDIATE')
            try:
                yield c
                c.commit()
            except BaseException:
                c.rollback()
                raise

    @contextmanager
    def observation(self):
        """One already-collected GET cohort, committed together or rolled back.

        No network is allowed inside this context. In particular, a late/stale
        account snapshot cannot leave half an observation in the ledger.
        """
        if self._observation is not None:
            raise PaperError('Observación contable ya abierta')
        with self.tx() as c:
            self._observation = c
            try:
                yield
            finally:
                self._observation = None

    @contextmanager
    def read(self):
        if self._observation is not None:
            exigir_ciclo(self.path.parent)
            yield self._observation
        else:
            with closing(self.connect()) as c:
                yield c

    def state(self, c):
        initial = c.execute('SELECT initial_cash FROM binding').fetchone()[0]
        fills = list(c.execute('SELECT * FROM ma_fills'))
        fills.sort(key=lambda f: (instant(f['transaction_time']), f['side'] != 'buy', f['id']))
        return replay(initial, fills)

    def event(self, kind, detail):
        with self.tx() as c:
            c.execute('INSERT INTO ma_events(at,kind,detail) VALUES(?,?,?)', (stamp(), kind, encoded(detail)))

    def request_pause(self):
        if not self.path.is_file():
            raise PaperError('No existe libro multiactivo')
        path = regular_path(self.path.parent / 'pause-request')
        fd = os.open(path, os.O_CREAT | os.O_WRONLY, 0o600)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def block(self, reason):
        with self.tx() as c:
            c.execute('UPDATE binding SET blocked=COALESCE(blocked,?)', (reason,))
            c.execute('UPDATE ma_meta SET paused=1')
        self.event('blocked', dict(reason=reason))

    def ready(self):
        with self.read() as c:
            if c.execute('SELECT blocked FROM binding').fetchone()[0]:
                raise PaperError('Libro bloqueado persistentemente; revisar eventos y conciliación')

    def orders(self):
        with self.read() as c:
            return [dict(r) for r in c.execute('SELECT * FROM ma_orders ORDER BY rowid')]

    def stage(self, key, payload):
        from multiasset.provider import validate_entry
        validate_entry(payload)
        self.ready()
        if payload['client_order_id'] != identity(self.config.account_id, key):
            raise PaperError('Identidad de intención incorrecta')
        with self.tx() as c:
            old = c.execute('SELECT * FROM ma_orders WHERE client_order_id=? OR intent_key=?', (payload['client_order_id'], key)).fetchone()
            if old:
                if old['request'] != encoded(payload):
                    raise PaperError('Identidad ya utilizada con otros parámetros')
                return dict(old)
            c.execute('INSERT INTO ma_orders(client_order_id,intent_key,symbol,side,request,status,updated_at) VALUES(?,?,?,?,?,?,?)',
                      (payload['client_order_id'], key, payload['symbol'], payload['side'], encoded(payload), 'prepared', stamp()))
        return next(r for r in self.orders() if r['client_order_id'] == payload['client_order_id'])

    def submitting(self, cid):
        self.ready()
        with self.tx() as c:
            if c.execute("UPDATE ma_orders SET status='submitting',updated_at=? WHERE client_order_id=? AND status='prepared'", (stamp(), cid)).rowcount != 1:
                raise PaperError('Solo un intento de POST por identidad')

    def uncertain(self, cid):
        with self.tx() as c:
            c.execute("UPDATE ma_orders SET status='uncertain',updated_at=? WHERE client_order_id=? AND status='submitting'", (stamp(), cid))

    def abandon_prepared(self):
        # Never auto-submit an intention prepared in an earlier/crashed session.
        with self.tx() as c:
            c.execute("UPDATE ma_orders SET status='canceled',updated_at=? WHERE status='prepared' AND client_order_id LIKE 'ma-%'", (stamp(),))

    def discover_legs(self, row, order):
        request = json.loads(row['request'])
        legs = order.get('legs') or []
        if not legs:
            return
        if request.get('order_class') != 'bracket' or len(legs) != 2:
            raise PaperError('Relación bracket inválida')
        kinds = set()
        with self.tx() as c:
            for leg in legs:
                kind = leg.get('type')
                sibling_filled = sum((number(l.get('filled_qty', '0')) for l in legs if l is not leg), Decimal(0))
                allowed_quantities = {number(request['qty']), number(request['qty']) - sibling_filled}
                if (kind not in {'limit', 'stop'} or kind in kinds or leg.get('side') != 'sell'
                        or leg.get('symbol') != row['symbol'] or leg.get('time_in_force') != 'gtc'
                        or leg.get('extended_hours') is not False or number(leg.get('qty')) not in allowed_quantities
                        or number(leg.get('qty')) <= 0 or number(leg.get('qty')) < number(leg.get('filled_qty', '0'))
                        or not leg.get('id') or not leg.get('client_order_id')):
                    raise PaperError('Protección bracket no coincide con entrada')
                kinds.add(kind)
                field = 'limit_price' if kind == 'limit' else 'stop_price'
                expected = request['take_profit' if kind == 'limit' else 'stop_loss'][field]
                if number(leg.get(field)) != number(expected):
                    raise PaperError('Precio de protección alterado')
                cid = leg['client_order_id']
                req = {k: leg[k] for k in ['symbol', 'side', 'type', 'time_in_force', 'qty', 'extended_hours', 'client_order_id', field]}
                old = c.execute('SELECT * FROM ma_orders WHERE client_order_id=? OR broker_id=?', (cid, leg['id'])).fetchone()
                if old:
                    old_req = json.loads(old['request'])
                    if (old['parent'] != row['client_order_id'] or old['broker_id'] != leg['id']
                            or {k: v for k, v in old_req.items() if k != 'qty'} != {k: v for k, v in req.items() if k != 'qty'}
                            ):
                        raise PaperError('Identidad de protección reutilizada o modificada')
                    if number(req['qty']) > number(old_req['qty']):
                        raise PendingEvidence('Cantidad de protección anterior al ajuste ya observado')
                    c.execute('UPDATE ma_orders SET request=? WHERE client_order_id=?', (encoded(req), cid))
                else:
                    c.execute('INSERT INTO ma_orders(client_order_id,intent_key,symbol,side,request,status,broker_id,parent,updated_at) VALUES(?,?,?,?,?,?,?,?,?)',
                              (cid, 'leg:' + leg['id'], row['symbol'], 'sell', encoded(req), 'accepted', leg['id'], row['client_order_id'], stamp()))

    def record(self, row, order, activities):
        req = json.loads(row['request'])
        if (order.get('client_order_id') != row['client_order_id'] or not order.get('id')
                or order.get('symbol') != row['symbol'] or order.get('side') != row['side']
                or row['broker_id'] not in (None, order['id']) or order.get('status') not in SUPPORTED_STATUSES
                or any(order.get(k) != req.get(k) for k in ['type', 'time_in_force', 'extended_hours'])
                or (req.get('order_class') == 'bracket' and order.get('order_class') != 'bracket')):
            raise PaperError('Respuesta externa incompatible con intención persistida')
        for field in ['qty', 'notional', 'limit_price', 'stop_price']:
            if field in req and number(order.get(field)) != number(req[field]):
                raise PaperError('Parámetros de orden cambiaron')
        with self.tx() as c:
            for f in activities:
                if (f.get('activity_type') != 'FILL' or f.get('symbol') != row['symbol'] or f.get('side') != row['side']
                        or f.get('order_id') != order['id'] or not f.get('id') or not f.get('transaction_time')):
                    raise PaperError('FILL ajeno o sin identidad persistente')
                if number(f['qty']) <= 0 or number(f['price']) <= 0:
                    raise PaperError('FILL inválido')
                if req.get('type') == 'limit' and ((row['side'] == 'buy' and number(f['price']) > number(req['limit_price']))
                        or (row['side'] == 'sell' and number(f['price']) < number(req['limit_price']))):
                    raise PaperError('FILL viola el precio límite persistido')
                values = (f['id'], row['client_order_id'], order['id'], row['symbol'], str(number(f['qty'])), str(number(f['price'])), f['side'], f['transaction_time'])
                old = c.execute('SELECT * FROM ma_fills WHERE id=?', (f['id'],)).fetchone()
                if old:
                    if tuple(old) != values:
                        raise PaperError('ID de FILL duplicado con otros datos')
                else:
                    c.execute('INSERT INTO ma_fills VALUES(?,?,?,?,?,?,?,?)', values)
            fills = list(c.execute('SELECT qty,price FROM ma_fills WHERE client_order_id=?', (row['client_order_id'],)))
            total = sum((number(f['qty']) for f in fills), Decimal(0))
            value = sum((number(f['qty']) * number(f['price']) for f in fills), Decimal(0))
            if (('qty' in req and total > number(req['qty']))
                    or ('notional' in req and value > number(req['notional']) + number('.01'))):
                raise PaperError('FILL confirmados exceden los parámetros persistidos')
            if (total != number(order.get('filled_qty')) or total < number(row['filled_qty'])
                    or (total and abs(value - total * number(order.get('filled_avg_price'))) > number('.01'))
                    or (order['status'] == 'filled' and (total <= 0 or ('qty' in req and total != number(req['qty']))))):
                raise PendingEvidence('FILL y resumen de orden aún no concuerdan; recuperar evidencia mediante GET')
            if row['status'] in TERMINAL and order['status'] not in TERMINAL:
                raise PendingEvidence('Resumen anterior al estado terminal ya confirmado')
            c.execute('UPDATE ma_orders SET broker_id=?,status=?,filled_qty=?,snapshot=?,updated_at=? WHERE client_order_id=?',
                      (order['id'], order['status'], str(total), encoded({k: order.get(k) for k in ['id', 'status', 'type', 'qty', 'filled_qty', 'limit_price', 'stop_price']}), stamp(), row['client_order_id']))
            cash, positions = self.state(c)
            c.execute('UPDATE binding SET cash=?,qty=?', (str(cash), positions.get('SPY', {}).get('qty', '0')))

    def reconcile(self, snapshot):
        if snapshot['account']['id'] != self.config.account_id:
            raise PaperError('Snapshot de otra cuenta; no adoptar evidencia')
        with self.tx() as c:
            cash, positions = self.state(c)
            remote = {p['symbol']: number(p['qty']) for p in snapshot['positions']}
            own = {r['client_order_id'] for r in c.execute('SELECT * FROM ma_orders')}
            ok = (snapshot['account']['id'] == self.config.account_id
                  and abs(number(snapshot['account']['cash']) - cash) <= number('.01')
                  and all(abs(remote.get(s, Decimal(0)) - number(positions.get(s, {}).get('qty', '0'))) <= number('.000000001') for s in set(remote) | set(positions))
                  and all(o.get('client_order_id') in own for o in snapshot['open_orders']))
            if ok:
                c.execute('UPDATE binding SET last_reconciled=?', (stamp(),))
        if not ok:
            if self._may_be_temporal(snapshot):
                raise PendingEvidence('Snapshot compatible con un desfase de FILL conocidos o pendientes; continuar solo mediante GET')
            raise SnapshotMismatch('Efectivo, posiciones u órdenes ajenas requieren otra observación coherente')

    def _may_be_temporal(self, snapshot):
        """Classify possible lag only. Never book any hypothetical movement.

        Repeated stale snapshots are not proof of a real discrepancy if their
        components match known fill boundaries or an order can still execute.
        Mixed account/positions endpoints may each lag by a different fill.
        """
        with self.read() as c:
            rows = list(c.execute('SELECT * FROM ma_orders'))
            own = {r['client_order_id'] for r in rows}
            if any(o.get('client_order_id') not in own for o in snapshot['open_orders']):
                return False
            fills = list(c.execute('SELECT * FROM ma_fills'))
            fills.sort(key=lambda f: (instant(f['transaction_time']), f['side'] != 'buy', f['id']))
            cash = number(c.execute('SELECT initial_cash FROM binding').fetchone()[0])
            cash_states, quantities, qty_states = [cash], {}, {}
            for f in fills:
                s, q, p = f['symbol'], number(f['qty']), number(f['price'])
                sign = 1 if f['side'] == 'buy' else -1
                cash -= sign*q*p
                quantities[s] = quantities.get(s, Decimal(0)) + sign*q
                cash_states.append(cash)
                qty_states.setdefault(s, {Decimal(0)}).add(quantities[s])
            remote_cash = number(snapshot['account']['cash'])
            remote = {p['symbol']: number(p['qty']) for p in snapshot['positions']}
            symbols = set(remote) | set(qty_states)
            if (any(abs(remote_cash-v) <= number('.01') for v in cash_states)
                    and all(remote.get(s, Decimal(0)) in qty_states.get(s, {Decimal(0)}) for s in symbols)):
                return True
            active = [r for r in rows if r['status'] not in TERMINAL and r['status'] != 'prepared']
            changes = {s: remote.get(s, Decimal(0))-quantities.get(s, Decimal(0)) for s in symbols}
            for symbol, delta in changes.items():
                if not delta:
                    continue
                side = 'buy' if delta > 0 else 'sell'
                capacity = Decimal(0)
                for row in active:
                    if row['symbol'] == symbol and row['side'] == side:
                        req = json.loads(row['request'])
                        if 'qty' not in req:  # A legacy notional entry also needs canonical GETs.
                            return True
                        capacity += max(Decimal(0), number(req['qty'])-number(row['filled_qty']))
                if abs(delta) > capacity:
                    return False
            if any(changes.values()):
                return True
            return any((r['side'] == 'buy' and remote_cash < cash) or (r['side'] == 'sell' and remote_cash > cash) for r in active)

    def analysis(self, payload):
        with self.tx() as c:
            c.execute('INSERT OR REPLACE INTO ma_analysis VALUES(1,?,?)', (stamp(), encoded(payload)))
            c.execute('INSERT INTO ma_analysis_history(at,payload) VALUES(?,?)', (stamp(), encoded(payload)))

    def report(self):
        with closing(self.connect()) as c:
            b = dict(c.execute('SELECT * FROM binding').fetchone())
            cash, positions = self.state(c)
            meta = dict(c.execute('SELECT * FROM ma_meta').fetchone())
            analysis = c.execute('SELECT payload FROM ma_analysis').fetchone()
            events = [dict(r, detail=json.loads(r['detail'])) for r in c.execute('SELECT * FROM ma_events ORDER BY seq DESC LIMIT 100')]
            fills = [dict(r) for r in c.execute('SELECT * FROM ma_fills ORDER BY transaction_time,id')]
        return dict(mode=MODE, cash=str(cash), positions=positions, orders=self.orders(), fills=fills,
                    blocked=b['blocked'], last_reconciled=b['last_reconciled'], control=meta,
                    analysis=None if analysis is None else json.loads(analysis[0]), events=events)
