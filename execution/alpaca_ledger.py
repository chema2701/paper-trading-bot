"""Durable outbox + confirmed Alpaca fills, separate from the internal simulator.

The process lock covers decision/network/commit. SQLite transactions cover local
changes only. A crash after the committed 'submitting' marker is resolved by GET,
never by blindly repeating POST. All amounts are decimal strings.
"""
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from decimal import Decimal

from broker.alpaca_paper import MODE, PAPER_URL, PaperError, number, regular_path, validate_order
from execution.accounting_lock import exigir_ciclo

TERMINAL = {"filled", "rejected", "canceled", "expired"}
BROKER_STATUSES = TERMINAL | {"new", "accepted", "pending_new", "partially_filled",
    "pending_cancel", "done_for_day", "accepted_for_bidding", "stopped", "suspended", "calculated"}
APP_ID = 1095520321


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def now():
    return datetime.now(timezone.utc).isoformat()


SCHEMA = """
CREATE TABLE binding(singleton INTEGER PRIMARY KEY CHECK(singleton=1), account_id TEXT NOT NULL,
 mode TEXT NOT NULL, endpoint TEXT NOT NULL, database_path TEXT NOT NULL,
 initial_cash TEXT NOT NULL, cash TEXT NOT NULL, qty TEXT NOT NULL,
 bound_at TEXT NOT NULL, blocked TEXT, last_reconciled TEXT);
CREATE TABLE intents(client_order_id TEXT PRIMARY KEY, intent_key TEXT UNIQUE NOT NULL,
 request TEXT NOT NULL, signal TEXT NOT NULL, status TEXT NOT NULL,
 broker_id TEXT UNIQUE, filled_qty TEXT NOT NULL DEFAULT '0', updated_at TEXT NOT NULL);
CREATE UNIQUE INDEX one_active ON intents((1))
 WHERE status NOT IN ('filled','rejected','canceled','expired');
CREATE TABLE fills(id TEXT PRIMARY KEY, client_order_id TEXT NOT NULL REFERENCES intents(client_order_id),
 broker_order_id TEXT NOT NULL, qty TEXT NOT NULL, price TEXT NOT NULL, side TEXT NOT NULL,
 transaction_time TEXT NOT NULL);
CREATE TABLE weeks(week TEXT PRIMARY KEY, exposure TEXT NOT NULL, client_order_id TEXT);
CREATE TABLE reconciliations(seq INTEGER PRIMARY KEY, observed_at TEXT NOT NULL,
 cash TEXT NOT NULL, qty TEXT NOT NULL, ok INTEGER NOT NULL, reason TEXT);
PRAGMA user_version=1;
PRAGMA application_id=1095520321;
"""


class PaperLedger:
    def __init__(self, config):
        self.config = config
        self.path = config.database

    def _connect(self):
        exigir_ciclo(self.path.parent)
        regular_path(self.path)
        if not self.path.is_file():
            raise PaperError("Falta vincular explícitamente la cuenta a una base paper nueva")
        c = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=5)
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA synchronous=EXTRA")
            if (c.execute("PRAGMA quick_check").fetchone()[0] != "ok"
                    or c.execute("PRAGMA application_id").fetchone()[0] != APP_ID
                    or c.execute("PRAGMA user_version").fetchone()[0] != 1
                    or c.execute("PRAGMA journal_mode").fetchone()[0] != "delete"
                    or c.execute("PRAGMA foreign_key_check").fetchone() is not None):
                raise PaperError("Base paper incompatible/corrupta; no se modifica")
            b = c.execute("SELECT * FROM binding WHERE singleton=1").fetchone()
            if b is None or (b["account_id"], b["mode"], b["endpoint"], b["database_path"]) != (
                    self.config.account_id, MODE, PAPER_URL, str(self.path)):
                raise PaperError("Vínculo cuenta/modalidad/base de datos incorrecto")
            cash, qty = number(b["initial_cash"]), Decimal(0)
            for f in c.execute("SELECT * FROM fills"):
                sign = 1 if f["side"] == "buy" else -1
                q, p = number(f["qty"]), number(f["price"])
                if q <= 0 or p <= 0 or f["side"] not in {"buy", "sell"}:
                    raise PaperError("Ejecución contable inválida")
                cash -= sign * q * p
                qty += sign * q
            if cash != number(b["cash"]) or qty != number(b["qty"]):
                raise PaperError("Contabilidad paper alterada; no se repara silenciosamente")
            return c
        except BaseException:
            c.close()
            raise

    @contextmanager
    def transaction(self):
        with closing(self._connect()) as c:
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
                c.commit()
            except BaseException:
                c.rollback()
                raise

    def bind(self, snapshot):
        exigir_ciclo(self.path.parent)
        regular_path(self.path)
        if snapshot["positions"] or snapshot["open_orders"]:
            raise PaperError("Vinculación inicial requiere cuenta demo dedicada sin posiciones ni órdenes; no se liquidan/cancelan")
        account = snapshot["account"]
        if account["id"] != self.config.account_id:
            raise PaperError("Cuenta equivocada para vincular")
        if (number(account["long_market_value"]) != 0
                or abs(number(account["equity"]) - number(account["cash"])) > Decimal("0.01")):
            raise PaperError("Snapshot inicial no corresponde a una cuenta vacía en efectivo")
        # Exclusive creation; never reset, replace, import or migrate an existing DB.
        fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with closing(sqlite3.connect(self.path, isolation_level=None)) as c:
            c.execute("PRAGMA synchronous=EXTRA")
            c.executescript(SCHEMA)
            cash = str(number(account["cash"]))
            c.execute("INSERT INTO binding VALUES(1,?,?,?,?,?,?,?, ?,NULL,NULL)",
                (self.config.account_id, MODE, PAPER_URL, str(self.path), cash, cash, "0", now()))

    def binding(self):
        with closing(self._connect()) as c:
            return dict(c.execute("SELECT * FROM binding").fetchone())

    def assert_ready(self):
        if self.binding()["blocked"]:
            raise PaperError("Cuenta paper bloqueada por discrepancia; revisar reporte sin alterar saldos")

    def block(self, reason):
        with self.transaction() as c:
            c.execute("UPDATE binding SET blocked=COALESCE(blocked,?)", (reason,))

    def intents(self):
        with closing(self._connect()) as c:
            return [dict(r) for r in c.execute("SELECT * FROM intents ORDER BY rowid")]

    def intent(self, identity):
        with closing(self._connect()) as c:
            row = c.execute("SELECT * FROM intents WHERE client_order_id=?", (identity,)).fetchone()
            if row is None:
                raise PaperError("Intención no persistida en esta cuenta paper")
            return dict(row)

    def stage(self, key, payload, signal=None):
        validate_order(payload)
        self.assert_ready()
        signal = signal or {}
        with self.transaction() as c:
            old = c.execute("SELECT * FROM intents WHERE client_order_id=? OR intent_key=?",
                            (payload["client_order_id"], key)).fetchone()
            if old:
                if old["request"] != encoded(payload) or old["signal"] != encoded(signal):
                    raise PaperError("Identidad ya persistida con otros parámetros")
                return dict(old)
            if c.execute("SELECT 1 FROM intents WHERE status NOT IN ('filled','rejected','canceled','expired')").fetchone():
                raise PaperError("Hay una intención activa/incierta; resolverla antes de crear otra")
            c.execute("INSERT INTO intents(client_order_id,intent_key,request,signal,status,updated_at) VALUES(?,?,?,?,?,?)",
                (payload["client_order_id"], key, encoded(payload), encoded(signal), "prepared", now()))
        return self.intent(payload["client_order_id"])

    def submitting(self, identity):
        self.assert_ready()
        with self.transaction() as c:
            changed = c.execute("UPDATE intents SET status='submitting',updated_at=? WHERE client_order_id=? AND status='prepared'",
                                (now(), identity)).rowcount
            if changed != 1:
                raise PaperError("POST solo permitido una vez por intención persistida")

    def uncertain(self, identity):
        with self.transaction() as c:
            c.execute("UPDATE intents SET status='uncertain',updated_at=? WHERE client_order_id=? AND status='submitting'",
                      (now(), identity))

    def record(self, identity, order, activities):
        """Atomically insert each broker FILL once, update cash, qty and lifecycle.

        Order snapshots are evidence of state, not synthetic executions. Missing
        activities block progression until Alpaca exposes them (no guessed price).
        """
        own = self.intent(identity)
        request = json.loads(own["request"])
        if (order.get("client_order_id") != identity or not order.get("id")
                or order.get("symbol") != "SPY" or order.get("side") != request["side"]
                or order.get("type") != "market" or order.get("time_in_force") != "day"
                or order.get("extended_hours") is not False
                or own["broker_id"] not in (None, order["id"])):
            raise PaperError("Respuesta externa incompatible con la intención")
        field = "notional" if "notional" in request else "qty"
        if number(order.get(field)) != number(request[field]):
            raise PaperError("Alpaca devolvió parámetros de orden diferentes")
        if order.get("status") not in BROKER_STATUSES:
            raise PaperError("Estado externo no soportado; requiere revisión")
        filled_qty = number(order.get("filled_qty"))
        if filled_qty < 0:
            raise PaperError("Cantidad ejecutada inválida")
        with self.transaction() as c:
            b = c.execute("SELECT * FROM binding").fetchone()
            cash, qty = number(b["cash"]), number(b["qty"])
            for activity in activities:
                if (activity.get("activity_type") != "FILL" or activity.get("order_id") != order["id"]
                        or activity.get("symbol") != "SPY" or activity.get("side") != request["side"]
                        or not activity.get("id") or not activity.get("transaction_time")):
                    raise PaperError("Ejecución ajena/incompatible")
                q, p = number(activity["qty"]), number(activity["price"])
                if q <= 0 or p <= 0:
                    raise PaperError("Cantidad/precio de ejecución inválido")
                fill = (str(activity["id"]), identity, order["id"], str(q), str(p), request["side"], activity["transaction_time"])
                old = c.execute("SELECT * FROM fills WHERE id=?", (fill[0],)).fetchone()
                if old:
                    if tuple(old) != fill:
                        raise PaperError("Misma ejecución externa con contenido diferente")
                    continue
                c.execute("INSERT INTO fills VALUES(?,?,?,?,?,?,?)", fill)
                sign = 1 if request["side"] == "buy" else -1
                cash -= sign * q * p
                qty += sign * q
            rows = c.execute("SELECT qty,price FROM fills WHERE client_order_id=?", (identity,)).fetchall()
            total_qty = sum((number(r[0]) for r in rows), Decimal(0))
            total_value = sum((number(r[0]) * number(r[1]) for r in rows), Decimal(0))
            # Exact activities remain authoritative; rounded average is only a check.
            consistent = total_qty == filled_qty and filled_qty >= number(own["filled_qty"])
            if filled_qty:
                consistent = consistent and abs(total_value - filled_qty * number(order["filled_avg_price"])) <= Decimal("0.01")
            if "qty" in request:
                consistent = consistent and total_qty <= number(request["qty"])
            else:
                consistent = consistent and total_value <= number(request["notional"]) + Decimal("0.01")
            if order["status"] == "filled":
                consistent = consistent and total_qty > 0
            if order["status"] == "filled" and "qty" in request:
                consistent = consistent and total_qty == number(request["qty"])
            status = order["status"] if consistent else "uncertain"
            if own["status"] in TERMINAL and consistent and status not in TERMINAL:
                status = own["status"]  # delayed snapshot cannot reopen a terminal order
            c.execute("UPDATE intents SET broker_id=?,status=?,filled_qty=?,updated_at=? WHERE client_order_id=?",
                      (order["id"], status, str(total_qty), now(), identity))
            c.execute("UPDATE binding SET cash=?,qty=?", (str(cash), str(qty)))
            if consistent and status == "filled":
                signal = json.loads(own["signal"])
                if signal:
                    c.execute("INSERT OR IGNORE INTO weeks VALUES(?,?,?)",
                              (signal["week"], signal["exposure"], identity))
        if not consistent:
            raise PaperError("Ejecuciones y resumen de orden aún no concuerdan; no reenviar")

    def reconcile(self, snapshot):
        b = self.binding()
        account = snapshot["account"]
        qty = sum((number(p["qty"]) for p in snapshot["positions"]), Decimal(0))
        own = {r["client_order_id"] for r in self.intents() if r["status"] != "prepared"}
        foreign = any(o.get("client_order_id") not in own for o in snapshot["open_orders"])
        ok = (account["id"] == b["account_id"] and abs(number(account["cash"]) - number(b["cash"])) <= Decimal("0.01")
              and abs(qty - number(b["qty"])) <= Decimal("0.000000001") and not foreign
              and number(b["cash"]) >= 0 and number(b["qty"]) >= 0)
        reason = None if ok else "Efectivo, posiciones u órdenes ajenas discrepan con el libro paper"
        with self.transaction() as c:
            c.execute("INSERT INTO reconciliations(observed_at,cash,qty,ok,reason) VALUES(?,?,?,?,?)",
                      (now(), str(number(account["cash"])), str(qty), int(ok), reason))
            c.execute("UPDATE binding SET last_reconciled=?", (now(),))
            if not ok:
                c.execute("UPDATE binding SET blocked=COALESCE(blocked,?)", (reason,))
        if not ok:
            raise PaperError(reason + "; bloqueado sin corregir saldos")
        return self.report()

    def last_week(self):
        with closing(self._connect()) as c:
            row = c.execute("SELECT week,exposure FROM weeks ORDER BY week DESC LIMIT 1").fetchone()
            return (None, None) if row is None else tuple(row)

    def mark_week(self, week, exposure):
        self.assert_ready()
        with self.transaction() as c:
            c.execute("INSERT INTO weeks VALUES(?,?,NULL)", (week, str(number(exposure))))

    def report(self):
        b = self.binding()
        with closing(self._connect()) as c:
            fills = [dict(r) for r in c.execute("SELECT * FROM fills ORDER BY rowid")]
        return dict(mode=MODE, endpoint=PAPER_URL, account_id=b["account_id"], database=str(self.path),
                    initial_cash=b["initial_cash"], cash=b["cash"], spy_qty=b["qty"],
                    blocked=b["blocked"], last_reconciled=b["last_reconciled"],
                    orders=[dict(client_order_id=r["client_order_id"], intent_key=r["intent_key"],
                                 status=r["status"], broker_id=r["broker_id"], filled_qty=r["filled_qty"],
                                 request=json.loads(r["request"]), signal=json.loads(r["signal"])) for r in self.intents()],
                    executions=fills)
