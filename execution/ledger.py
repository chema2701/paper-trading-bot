"""Autoridad SQLite del simulador paper. Sin imports de mercado ni inicialización implícita."""
import copy
import csv
import hashlib
import io
import json
import math
import os
import sqlite3
import tempfile
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

from execution.accounting_lock import exigir_ciclo
from execution.state_store import validar_estado, _decodificar, _temporal_verificado, _existe

DB_NAME = "paper_accounting.sqlite3"
MARKER_NAME = ".paper-authority.json"
FILES = ("paper_portfolio.json", "paper_trades.csv", "cash_interest.csv", "equity_history.csv")
TRADE_FIELDS = ["fecha", "ticker", "accion", "cantidad", "precio", "costo", "cash_final", "acciones_finales"]
INTEREST_FIELDS = ["fecha", "fecha_tasa_usada", "tasa_irx", "tasa_diaria", "cash_anterior", "interes", "cash_final"]
EQUITY_FIELDS = ["fecha", "timestamp", "ticker", "precio", "fuente_precio", "cash", "acciones", "valor_posicion", "patrimonio", "exposicion_actual", "regimen", "exposicion_objetivo"]


class AutoridadError(RuntimeError): pass
class ConflictoIdentidadError(ValueError): pass
class ImportacionAmbiguaError(ValueError): pass
class ProyeccionPendienteError(RuntimeError):
    def __init__(self, result, error):
        super().__init__("La transacción está confirmada; proyecciones pendientes. Reintente por la misma identidad.")
        self.resultado_confirmado = result
        self.error_exportacion = error


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _sha(data): return hashlib.sha256(data).hexdigest()


def _punto(nombre):
    """Punto de inyección de fallos en pruebas; producción no realiza ninguna acción."""


def estado_inicial(capital=10000.0):
    state = validar_estado(dict(cash=capital, posiciones={}, ultima_actualizacion=None,
        ultima_semana_rebalanceada=None, ultima_exposicion_objetivo=None,
        orden_pendiente=None, ultima_fecha_rendimiento_cash=None))
    state["cash"] = float(state["cash"])
    return state


def _numero(value, name, positivo=False):
    if type(value) not in (int, float) or value < 0 or (positivo and value == 0):
        raise ValueError(f"{name}: número inválido")
    try: finito = math.isfinite(value)
    except OverflowError: finito = False
    if not finito: raise ValueError(f"{name}: no finito")


SCHEMA = """
CREATE TABLE wallet(singleton INTEGER PRIMARY KEY CHECK(singleton=1), uuid TEXT NOT NULL,
 state TEXT NOT NULL, revision INTEGER NOT NULL, fingerprint TEXT NOT NULL,
 receipt TEXT NOT NULL, export_revision INTEGER NOT NULL DEFAULT -1, export_hashes TEXT NOT NULL DEFAULT '{}');
CREATE TABLE orders(id TEXT PRIMARY KEY, request TEXT NOT NULL, status TEXT NOT NULL
 CHECK(status IN ('pending','filled','cancelled')), result TEXT);
CREATE UNIQUE INDEX one_pending ON orders(status) WHERE status='pending';
CREATE TABLE movements(order_id TEXT PRIMARY KEY REFERENCES orders(id), data TEXT NOT NULL);
CREATE TABLE interests(date TEXT PRIMARY KEY, request TEXT NOT NULL, data TEXT NOT NULL, legacy INTEGER NOT NULL DEFAULT 0);
CREATE TABLE batches(id TEXT PRIMARY KEY, request TEXT NOT NULL, result TEXT NOT NULL);
CREATE TABLE legacy_files(name TEXT PRIMARY KEY, content BLOB NOT NULL, sha256 TEXT NOT NULL);
CREATE TABLE equity_versions(seq INTEGER PRIMARY KEY, date TEXT NOT NULL, data TEXT NOT NULL, origin TEXT NOT NULL);
PRAGMA user_version=1;
PRAGMA application_id=1346457682;
"""


class Libro:
    def __init__(self, directorio):
        self.root = Path(directorio).resolve()
        self.path = self.root / DB_NAME

    def _guard(self): exigir_ciclo(self.root)

    def _connect(self, marker=True):
        self._guard()
        if not self.path.is_file() or self.path.is_symlink():
            raise AutoridadError("Falta la autoridad SQLite. Inicialización/importación explícita requerida; sin fallback JSON.")
        try:
            c = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=5, isolation_level=None)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA synchronous=EXTRA")
            c.execute("PRAGMA busy_timeout=5000")
            if c.execute("PRAGMA journal_mode").fetchone()[0].lower() != "delete":
                raise AutoridadError("Modo de journal inesperado; no se cambia silenciosamente")
            if c.execute("PRAGMA quick_check").fetchone()[0] != "ok": raise AutoridadError("SQLite corrupto")
            if c.execute("PRAGMA user_version").fetchone()[0] != 1 or c.execute("PRAGMA application_id").fetchone()[0] != 1346457682:
                raise AutoridadError("Formato autoritativo desconocido")
            row = c.execute("SELECT * FROM wallet WHERE singleton=1").fetchone()
            if row is None: raise AutoridadError("Autoridad incompleta; no se recrea capital")
            state = _decodificar(row["state"].encode(), self.path)
            if c.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise AutoridadError("Referencias contables inválidas")
            for legacy in c.execute("SELECT content,sha256 FROM legacy_files"):
                if _sha(bytes(legacy["content"])) != legacy["sha256"]: raise AutoridadError("Procedencia heredada alterada")
            pending = c.execute("SELECT * FROM orders WHERE status='pending'").fetchall()
            p = state["orden_pendiente"]
            if (p is None and pending) or (p is not None and (len(pending) != 1 or p.get("order_id") != pending[0]["id"])):
                raise AutoridadError("Pendiente desalineada con las órdenes persistidas")
            if p is not None: _same_intent(_intent(p), json.loads(pending[0]["request"]))
            if state["ultima_fecha_rendimiento_cash"] != c.execute("SELECT max(date) FROM interests").fetchone()[0]:
                raise AutoridadError("Control temporal de intereses desalineado")
            for order in c.execute("SELECT * FROM orders WHERE status='filled'"):
                result = json.loads(order["result"])
                movement = c.execute("SELECT data FROM movements WHERE order_id=?", (order["id"],)).fetchone()
                if result["order_id"] != order["id"] or (result["accion"] == "MANTENER" and movement) or (result["accion"] != "MANTENER" and (movement is None or json.loads(movement[0]) != result)):
                    raise AutoridadError("Resultado confirmado y movimiento desalineados")
            if marker:
                markpath = self.root / MARKER_NAME
                if not _existe(markpath): raise AutoridadError("Falta marker de autoridad")
                mark = json.loads(markpath.read_text(encoding="utf-8"))
                if mark != {"format": 1, "uuid": row["uuid"]}: raise AutoridadError("Identidad de autoridad incompatible")
            return c
        except (sqlite3.Error, ValueError, OSError, TypeError, KeyError, AutoridadError) as error:
            if "c" in locals(): c.close()
            if isinstance(error, AutoridadError): raise
            raise AutoridadError(f"Autoridad ausente/corrupta/incompleta: {error}") from error

    @contextmanager
    def _transaction(self):
        with closing(self._connect()) as c:
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
                _punto("before_commit")
                c.commit()
            except BaseException:
                if c.in_transaction: c.rollback()
                raise
        _punto("after_commit")

    def _finish(self, result):
        try: self.asegurar_proyecciones()
        except Exception as error: raise ProyeccionPendienteError(result, error) from error
        _punto("before_return")
        return result

    @staticmethod
    def _state(c): return _decodificar(c.execute("SELECT state FROM wallet").fetchone()[0].encode(), "SQLite.wallet")

    @staticmethod
    def _set_state(c, state):
        c.execute("UPDATE wallet SET state=?, revision=revision+1", (_json(validar_estado(state)),))

    def leer_estado(self, proyectar=True):
        if proyectar: self.asegurar_proyecciones()
        with closing(self._connect()) as c: return self._state(c)

    def exigir_igual(self, state):
        if state != self.leer_estado(proyectar=False):
            raise ConflictoIdentidadError("El diccionario difiere de la autoridad; vuelva a cargar, no guarde saldos libres")

    def inicializar(self, capital=10000):
        self._guard()
        state = estado_inicial(capital)
        fingerprint = "initial:" + _sha(_json(state).encode())
        if not self.path.exists():
            from execution.state_store import _comprobar_instalacion_nueva
            _comprobar_instalacion_nueva(self.root / FILES[0], [self.root / x for x in FILES])
        return self._crear(state, {}, fingerprint, {"origin": "explicit-initialization", "capital": capital})

    def _crear(self, state, archivos, fingerprint, receipt, interest_rows=(), equity_rows=()):
        self._guard()
        if self.path.exists():
            with closing(self._connect(marker=False)) as c:
                row = c.execute("SELECT * FROM wallet").fetchone()
                if row["fingerprint"] != fingerprint: raise ConflictoIdentidadError("Otra importación/inicialización ya existe")
                marker = {"format": 1, "uuid": row["uuid"]}
                original = json.loads(row["receipt"])
            markpath = self.root / MARKER_NAME
            if _existe(markpath) and json.loads(markpath.read_text(encoding="utf-8")) != marker:
                raise AutoridadError("Marker de otra autoridad; no se restaura automáticamente")
            if not markpath.exists(): _atomic_bytes(markpath, _json(marker).encode())
            return self._finish(original)
        if _existe(self.root / MARKER_NAME): raise AutoridadError("Autoridad perdida: existe marker sin SQLite")
        if any(_existe(self.root / name) for name in FILES): raise AutoridadError("Destino no vacío; no se sobrescriben históricos")
        self.root.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600); os.close(fd)
        # Un fallo durante la creación deja evidencia que bloquea una nueva creación.
        with closing(sqlite3.connect(self.path, isolation_level=None)) as c:
            c.execute("PRAGMA journal_mode=DELETE"); c.execute("PRAGMA synchronous=EXTRA"); c.execute("PRAGMA foreign_keys=ON")
            c.executescript("BEGIN IMMEDIATE;" + SCHEMA)
            try:
                wallet = str(uuid.uuid4())
                state = copy.deepcopy(validar_estado(state))
                pending = state["orden_pendiente"]
                if pending is not None:
                    pending.setdefault("order_id", str(uuid.uuid5(uuid.NAMESPACE_URL, fingerprint + ":pending")))
                    pending.setdefault("permitir_fracciones", True)
                    request = _intent(pending)
                    c.execute("INSERT INTO orders VALUES(?,?, 'pending',NULL)", (pending["order_id"], _json(request)))
                receipt = dict(receipt, fingerprint=fingerprint, wallet_uuid=wallet)
                c.execute("INSERT INTO wallet(singleton,uuid,state,revision,fingerprint,receipt) VALUES(1,?,?,0,?,?)",
                          (wallet, _json(validar_estado(state)), fingerprint, _json(receipt)))
                for name, content in archivos.items(): c.execute("INSERT INTO legacy_files VALUES(?,?,?)", (name, content, _sha(content)))
                for row in interest_rows:
                    c.execute("INSERT INTO interests VALUES(?,?,?,1)", (row["fecha"], _json(_rate_request(row, compatibilidad_heredada=True)), _json(row)))
                for row in equity_rows:
                    c.execute("INSERT INTO equity_versions(date,data,origin) VALUES(?,?,'legacy')", (row["fecha"], _json(row)))
                _punto("initial:before_commit"); c.commit()
            except BaseException:
                c.rollback(); raise
        _punto("initial:after_commit")
        _atomic_bytes(self.root / MARKER_NAME, _json({"format": 1, "uuid": wallet}).encode())
        return self._finish(receipt)

    def crear_orden(self, request, order_id=None):
        request = _intent(request)
        with self._transaction() as c:
            wallet = c.execute("SELECT uuid FROM wallet").fetchone()[0]
            if order_id is None: order_id = str(uuid.uuid5(uuid.UUID(wallet), request["semana"] + ":" + request["ticker"]))
            if not isinstance(order_id, str) or not order_id: raise ValueError("Identidad de orden inválida")
            row = c.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
            if row:
                _same_intent(json.loads(row["request"]), request)
                result = dict(json.loads(row["request"]), order_id=order_id)
            else:
                state = self._state(c)
                if state["orden_pendiente"] is not None: raise ConflictoIdentidadError("Existe otra orden pendiente")
                if state["ultima_semana_rebalanceada"] is not None and request["semana"] <= state["ultima_semana_rebalanceada"]:
                    raise ConflictoIdentidadError("La semana ya fue procesada; no se crea otra identidad")
                result = dict(request, order_id=order_id)
                c.execute("INSERT INTO orders VALUES(?,?,'pending',NULL)", (order_id, _json(request)))
                state["orden_pendiente"] = result; self._set_state(c, state)
                _punto("order:created")
        return self._finish(result)

    def resultado_orden(self, order_id, expected=None):
        with closing(self._connect()) as c:
            row = c.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
            if row is None: raise ConflictoIdentidadError("Orden no persistida")
            if expected is not None: _same_intent(json.loads(row["request"]), _intent(expected))
            return json.loads(row["result"]) if row["status"] == "filled" else None

    def confirmar_orden(self, order_id, precio, fecha, expected=None, objetivo_esperado=None):
        with self._transaction() as c:
            row = c.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
            if row is None: raise ConflictoIdentidadError("Orden no persistida antes de ejecución")
            request = json.loads(row["request"])
            if expected is not None: _same_intent(request, _intent(expected))
            if row["status"] == "filled":
                result = json.loads(row["result"])  # Antes de validar/cotizar/recalcular.
            elif row["status"] != "pending": raise ConflictoIdentidadError("Orden cancelada")
            else:
                state = self._state(c)
                if state["orden_pendiente"] is None or state["orden_pendiente"].get("order_id") != order_id:
                    raise AutoridadError("Orden y cartera desalineadas en la autoridad")
                _numero(precio, "precio", positivo=True)
                from risk.risk_manager import calcular_posicion_objetivo
                ticker = request["ticker"]
                capital = state["cash"] + state["posiciones"].get(ticker, 0) * precio
                target = calcular_posicion_objetivo(capital, precio, request["exposicion_objetivo"], request["permitir_fracciones"])["acciones_objetivo"]
                if objetivo_esperado is not None and objetivo_esperado != target: raise ConflictoIdentidadError("Objetivo incompatible con la orden persistida")
                from execution.trade_math import simular_ajuste
                nuevo, result = simular_ajuste(state, ticker, precio, target, fecha)
                nuevo.update(ultima_semana_rebalanceada=request["semana"], ultima_exposicion_objetivo=request["exposicion_objetivo"],
                             ultima_actualizacion=str(fecha), orden_pendiente=None)
                result = dict(result, order_id=order_id, fecha=str(fecha), ticker=ticker)
                self._set_state(c, nuevo); _punto("order:state")
                if result["accion"] != "MANTENER":
                    c.execute("INSERT INTO movements VALUES(?,?)", (order_id, _json(result)))
                _punto("order:movement")
                c.execute("UPDATE orders SET status='filled',result=? WHERE id=?", (_json(result), order_id))
                _punto("order:closed")
        return self._finish(result)

    def cancelar_pendiente(self):
        with self._transaction() as c:
            state = self._state(c); pending = state["orden_pendiente"]
            if pending is not None:
                changed = c.execute("UPDATE orders SET status='cancelled' WHERE id=? AND status='pending'", (pending["order_id"],)).rowcount
                if changed != 1: raise AutoridadError("Pendiente no cancelable")
                state["orden_pendiente"] = None; self._set_state(c, state)
        return self._finish(None)

    def marcar_semana(self, semana, exposicion, fecha):
        with self._transaction() as c:
            state = self._state(c)
            if state["orden_pendiente"] is not None: raise ConflictoIdentidadError("La ejecución debe cerrar y marcar su orden en la misma transacción")
            if state["ultima_semana_rebalanceada"] is not None and semana < state["ultima_semana_rebalanceada"]: raise ConflictoIdentidadError("Semana regresiva")
            if state["ultima_semana_rebalanceada"] == semana and state["ultima_exposicion_objetivo"] != exposicion:
                raise ConflictoIdentidadError("Semana ya marcada con otra exposición")
            state.update(ultima_semana_rebalanceada=str(semana), ultima_exposicion_objetivo=exposicion, ultima_actualizacion=str(fecha))
            self._set_state(c, state)
        return self._finish(None)

    def acreditar_dias(self, filas, batch_id=None):
        if not filas: return self._sin_interes()
        with self._transaction() as c:
            # Only already imported dates accept the legacy decimal representation.
            heredadas = {r[0] for r in c.execute("SELECT date FROM interests WHERE legacy=1")}
            solicitudes = [_rate_request(row, compatibilidad_heredada=str(row["fecha"]) in heredadas) for row in filas]
            if [r["fecha"] for r in solicitudes] != sorted({r["fecha"] for r in solicitudes}): raise ValueError("Fechas duplicadas o fuera de orden")
            pedido = _json(solicitudes)
            if batch_id is None: batch_id = _sha(pedido.encode())
            if not isinstance(batch_id, str) or not batch_id: raise ValueError("Identidad de lote inválida")
            receipt = c.execute("SELECT * FROM batches WHERE id=?", (batch_id,)).fetchone()
            if receipt:
                if receipt["request"] != pedido: raise ConflictoIdentidadError("Identidad de lote con otro contenido")
                result = json.loads(receipt["result"])
                for raw, req in zip(filas, solicitudes): self._comprobar_interes_existente(c, raw, req)
            else:
                state = self._state(c); cash_inicial = float(state["cash"]); cash = cash_inicial
                detalle = []; nuevos = 0; total = 0.0
                for raw, req in zip(filas, solicitudes):
                    existente = self._comprobar_interes_existente(c, raw, req)
                    if existente is not None: continue
                    if state["ultima_fecha_rendimiento_cash"] is not None and req["fecha"] <= state["ultima_fecha_rendimiento_cash"]:
                        raise ConflictoIdentidadError("Control temporal sin acreditación verificable")
                    amount = cash * req["tasa_diaria"]
                    data = dict(req, cash_anterior=cash, interes=amount, cash_final=cash + amount)
                    _same_amounts(raw, data)
                    cash = data["cash_final"]; total += amount; nuevos += 1; detalle.append(data)
                    c.execute("INSERT INTO interests VALUES(?,?,?,0)", (req["fecha"], _json(req), _json(data)))
                    state["ultima_fecha_rendimiento_cash"] = req["fecha"]
                    _punto("interest:row")
                # Exactamente un redondeo al final del lote, como el bucle heredado.
                if nuevos:
                    state["cash"] = round(cash, 8); self._set_state(c, state)
                last = detalle[-1] if detalle else {"fecha": state["ultima_fecha_rendimiento_cash"], "tasa_diaria": 0.0}
                result = dict(aplicado=bool(nuevos), dias_aplicados=nuevos, fecha_tasa=last["fecha"], ultima_fecha_aplicada=last["fecha"],
                              tasa_diaria=last["tasa_diaria"], interes=total, interes_total=total, cash_anterior=cash_inicial, cash_final=cash, detalle=detalle)
                c.execute("INSERT INTO batches VALUES(?,?,?)", (batch_id, pedido, _json(result)))
                _punto("interest:state")
        return self._finish(result)

    @staticmethod
    def _comprobar_interes_existente(c, raw, req):
        row = c.execute("SELECT * FROM interests WHERE date=?", (req["fecha"],)).fetchone()
        if row is None: return None
        if row["request"] != _json(req): raise ConflictoIdentidadError("La fecha ya fue acreditada con parámetros diferentes")
        data = json.loads(row["data"]); _same_amounts(raw, data)
        return data

    def _sin_interes(self):
        state = self.leer_estado(); fecha = state["ultima_fecha_rendimiento_cash"]
        return dict(aplicado=False, dias_aplicados=0, fecha_tasa=fecha, ultima_fecha_aplicada=fecha, tasa_diaria=0.0,
                    interes=0.0, interes_total=0.0, cash_anterior=state["cash"], cash_final=state["cash"], detalle=[])

    def _archivos_esperados(self, c):
        legacy = {r["name"]: bytes(r["content"]) for r in c.execute("SELECT * FROM legacy_files")}
        trades = [json.loads(r[0]) for r in c.execute("SELECT data FROM movements ORDER BY rowid")]
        interests = [json.loads(r[0]) for r in c.execute("SELECT data FROM interests WHERE legacy=0 ORDER BY date")]
        equity = {}
        for row in c.execute("SELECT date,data FROM equity_versions ORDER BY seq"): equity[row["date"]] = json.loads(row["data"])
        original_eq = leer_csv(legacy.get(FILES[3]), EQUITY_FIELDS)
        eqbytes = legacy.get(FILES[3]) if list(equity.values()) == original_eq else _csv_bytes(EQUITY_FIELDS, [equity[k] for k in sorted(equity)]) if equity else None
        return {FILES[0]: json.dumps(self._state(c), indent=4, ensure_ascii=False, allow_nan=False).encode(),
                FILES[1]: _append_csv(legacy.get(FILES[1]), TRADE_FIELDS, trades),
                FILES[2]: _append_csv(legacy.get(FILES[2]), INTEREST_FIELDS, interests), FILES[3]: eqbytes}

    def asegurar_proyecciones(self, force_json=False):
        self._guard()
        with closing(self._connect()) as c:
            c.execute("BEGIN")
            revision = c.execute("SELECT revision FROM wallet").fetchone()[0]
            archivos = self._archivos_esperados(c); c.commit()
        hashes = {}
        for name, content in archivos.items():
            target = self.root / name
            hashes[name] = _sha(content) if content is not None else None
            actual = target.read_bytes() if _existe(target) else None
            if actual == content and not (force_json and name == FILES[0]): continue
            _punto("export:before_file")
            if content is None:
                if target.exists(): target.unlink()
            elif name == FILES[0]: _proyectar_json(target, content)
            else: _atomic_bytes(target, content)
            _punto("export:after_file")
        _punto("export:before_ack")
        with closing(self._connect()) as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("UPDATE wallet SET export_revision=?,export_hashes=?", (revision, _json(hashes)))
            c.commit()

    def adoptar_equity_derivado(self):
        self._guard()
        path = self.root / FILES[3]
        rows = leer_csv(path.read_bytes() if path.exists() else None, EQUITY_FIELDS)
        _validar_equity(rows)
        with self._transaction() as c:
            actuales = {}
            for r in c.execute("SELECT date,data FROM equity_versions ORDER BY seq"): actuales[r["date"]] = json.loads(r["data"])
            if set(actuales) - {r["fecha"] for r in rows}: raise ConflictoIdentidadError("No se permite borrar patrimonio heredado")
            changed = False
            for row in rows:
                if actuales.get(row["fecha"]) != row:
                    c.execute("INSERT INTO equity_versions(date,data,origin) VALUES(?,?,'observation')", (row["fecha"], _json(row))); changed = True
            if changed: c.execute("UPDATE wallet SET revision=revision+1")
        return self._finish(None)

    def inspeccionar(self):
        with closing(self._connect()) as c:
            return dict(state=self._state(c), counts={t: c.execute("SELECT count(*) FROM " + t).fetchone()[0]
                for t in ("orders", "movements", "interests", "batches", "equity_versions", "legacy_files")},
                revision=c.execute("SELECT revision FROM wallet").fetchone()[0])


def _intent(request):
    required = {"ticker", "semana", "fecha_senal", "exposicion_objetivo", "creada_en"}
    if not isinstance(request, dict) or not required.issubset(request): raise ValueError("Solicitud incompleta")
    result = {k: request[k] for k in required}
    result["permitir_fracciones"] = request.get("permitir_fracciones", True)
    if type(result["permitir_fracciones"]) is not bool: raise ValueError("Fracciones debe ser bool")
    state = estado_inicial(); state["orden_pendiente"] = result; validar_estado(state)
    return result


def _same_intent(a, b):
    # creada_en pertenece al primer registro; una repetición no crea otra orden.
    if {k: v for k, v in a.items() if k != "creada_en"} != {k: v for k, v in b.items() if k != "creada_en"}:
        raise ConflictoIdentidadError("Misma identidad con otra intención")


def _rate_request(row, *, compatibilidad_heredada=False):
    from execution.state_store import _fecha
    result = {k: row[k] for k in ("fecha", "fecha_tasa_usada", "tasa_irx", "tasa_diaria")}
    for k in ("fecha", "fecha_tasa_usada"): result[k] = str(result[k]); _fecha(result[k], k)
    for k in ("tasa_irx", "tasa_diaria"): _numero(result[k], k); result[k] = float(result[k])
    if result["fecha_tasa_usada"] > result["fecha"]: raise ValueError("Tasa futura")
    calculada = result["tasa_irx"] / 100 / 252
    if result["tasa_diaria"] != calculada:
        # Format compatibility, not a general financial isclose: only the fixed
        # decimal rendering at 16 places, rounded half-even by Python.
        # Decimal error <= 0.5e-16; a positive rate must not disappear to zero.
        # Import and existing legacy dates only. Canonicalize request identity,
        # preserving original data/bytes and exact amount comparisons.
        decimal_heredado = float(format(calculada, ".16f"))
        if not (compatibilidad_heredada and decimal_heredado != 0
                and result["tasa_diaria"] == decimal_heredado):
            raise ValueError("Tasa diaria incompatible con la fórmula heredada IRX/100/252")
    result["tasa_diaria"] = calculada
    return result


def _same_amounts(request, data):
    for k in ("cash_anterior", "interes", "cash_final"):
        if k in request:
            _numero(request[k], k)
            if float(request[k]) != float(data[k]): raise ConflictoIdentidadError(f"Importe incompatible: {k}")


def leer_csv(content, fields):
    if content is None: return []
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""))
    if reader.fieldnames != fields: raise ImportacionAmbiguaError("CSV de esquema desconocido: columnas/orden incompatibles")
    rows = list(reader)
    obligatorios = [k for k in fields if fields != EQUITY_FIELDS or k not in ("regimen", "exposicion_objetivo")]
    if any(None in r or any(r.get(k) is None or r.get(k) == "" for k in obligatorios) for r in rows): raise ImportacionAmbiguaError("CSV incompleto")
    return rows


def _csv_bytes(fields, rows):
    text = io.StringIO(newline=""); writer = csv.DictWriter(text, fieldnames=fields, extrasaction="ignore")
    writer.writeheader(); writer.writerows(rows)
    return text.getvalue().encode("utf-8")


def _append_csv(original, fields, rows):
    if not rows: return original
    text = io.StringIO(newline=""); writer = csv.DictWriter(text, fieldnames=fields, extrasaction="ignore")
    if original is None: writer.writeheader()
    writer.writerows(rows)
    return (original or b"") + (b"\r\n" if original and not original.endswith((b"\n", b"\r")) else b"") + text.getvalue().encode()


def _atomic_bytes(path, payload):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pa-", suffix=".tmp", delete=False) as f:
            temporary = Path(f.name)
            if f.write(payload) != len(payload): raise OSError("Escritura incompleta")
            f.flush(); os.fsync(f.fileno())
        if temporary.read_bytes() != payload: raise OSError("Temporal diferente")
        os.replace(temporary, path)
    finally:
        if temporary is not None: temporary.unlink(missing_ok=True)


def _proyectar_json(path, payload):
    _decodificar(payload, path)
    _existe(path)
    _existe(path.with_name(path.name + ".bak"))
    temporales = []
    try:
        temporal = _temporal_verificado(path, payload, temporales)
        if path.exists():
            previous = path.read_bytes()
            try: _decodificar(previous, path)
            except ValueError:
                evidence = path.with_name(path.name + ".corrupt-" + _sha(previous))
                if not evidence.exists(): _atomic_bytes(evidence, previous)
            else:
                old = _temporal_verificado(path, previous, temporales)
                os.replace(old, path.with_name(path.name + ".bak"))
        os.replace(temporal, path)
    finally:
        for p in temporales: p.unlink(missing_ok=True)


def _validar_equity(rows):
    dates = set()
    from execution.state_store import _fecha
    for r in rows:
        _fecha(r["fecha"], "equity.fecha")
        if r["fecha"] in dates: raise ImportacionAmbiguaError("Patrimonio duplicado por fecha")
        dates.add(r["fecha"])
        values = {}
        for k in ("precio", "cash", "acciones", "valor_posicion", "patrimonio", "exposicion_actual", "exposicion_objetivo"):
            if k == "exposicion_objetivo" and r[k] == "": continue  # Backfill sin señal conocida, contrato previo.
            try: values[k] = float(r[k]); _numero(values[k], k)
            except (ValueError, TypeError) as error: raise ImportacionAmbiguaError(f"Patrimonio inválido: {k}") from error
        if abs(values["cash"] + values["acciones"]*values["precio"] - values["patrimonio"]) > 1e-7:
            raise ImportacionAmbiguaError("Identidad de patrimonio inválida")
        if abs(values["acciones"]*values["precio"] - values["valor_posicion"]) > 1e-7:
            raise ImportacionAmbiguaError("Valor de posición inválido")
        expected = values["valor_posicion"] / values["patrimonio"] if values["patrimonio"] else 0
        if abs(values["exposicion_actual"] - expected) > 1e-12 or any(values[k] > 1 for k in ("exposicion_actual", "exposicion_objetivo") if k in values):
            raise ImportacionAmbiguaError("Exposición de patrimonio inválida")
