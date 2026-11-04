"""Ensayo reproducible sobre copia nueva de una captura conservada.
Uso: python -I -B rehearse_c23.py WORKTREE ORIGEN_SOLO_LECTURA DESTINO_NUEVO
No se ejecuta el bot, no hay proveedores de mercado ni reparacion de snapshots.
"""
import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

worktree, preserved, sandbox = map(lambda x: Path(x).resolve(), sys.argv[1:4])
if sandbox == preserved or preserved in sandbox.parents:
    raise ValueError("El ensayo debe estar separado de los historicos conservados")
sandbox.mkdir(parents=True, exist_ok=False)
sys.path[:0] = [str(worktree), str(worktree/"tests")]
from test_isolation import instalar_aislamiento
instalar_aislamiento(worktree, sandbox)
from execution import ledger as db
from execution.accounting_lock import contexto_datos
from execution.legacy_import import importar_heredado, _conciliar
from execution.ledger_backup import respaldar, restaurar_a_nuevo

def sha(payload): return hashlib.sha256(payload).hexdigest()

def logical(root):
    with contexto_datos(root):
        info = db.Libro(root).inspeccionar()
        with closing(db.Libro(root)._connect()) as c:
            tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            content = {name: [list(row) for row in c.execute("SELECT * FROM "+name+" ORDER BY rowid")] for name in tables}
            identity = dict(c.execute("SELECT uuid,fingerprint,receipt,state FROM wallet").fetchone())
            integrity = c.execute("PRAGMA integrity_check").fetchone()[0]
            assert integrity == "ok"
    serial = json.dumps(content, sort_keys=True, default=lambda value: {"blob_sha256": sha(value), "bytes": len(value)})
    return dict(info=info, identity=identity, logical_sha256=sha(serial.encode()), integrity=integrity)

source = sandbox/"entrada-copia"
source.mkdir()
original = {name: (preserved/name).read_bytes() for name in db.FILES}
for name, data in original.items(): (source/name).write_bytes(data)
assert all((source/name).read_bytes() == data for name, data in original.items())
target = sandbox/"importado"
receipt = importar_heredado(source, target)
before = logical(target)
state = json.loads(original[db.FILES[0]])
assert before["info"]["state"] == state
trade_rows = db.leer_csv(original[db.FILES[1]], db.TRADE_FIELDS)
raw = db.leer_csv(original[db.FILES[2]], db.INTEREST_FIELDS)
rows = [dict(row, **{key: float(row[key]) for key in db.INTEREST_FIELDS[2:]}) for row in raw]
eq = db.leer_csv(original[db.FILES[3]], db.EQUITY_FIELDS)
db._validar_equity(eq)
_conciliar(state, trade_rows, rows, 10000)
assert before["info"]["counts"] == dict(orders=0, movements=0, interests=len(rows), batches=0,
    equity_versions=len(eq), legacy_files=4)
with closing(sqlite3.connect((target/db.DB_NAME).as_uri()+"?mode=ro", uri=True)) as c:
    for name, content, digest in c.execute("SELECT name,content,sha256 FROM legacy_files"):
        assert content == original[name] and sha(content) == digest
    stored = [json.loads(r[0]) for r in c.execute("SELECT data FROM interests ORDER BY date")]
    assert stored == rows
    snapshots = [json.loads(r[0]) for r in c.execute("SELECT data FROM equity_versions ORDER BY seq")]
    assert snapshots == eq
for name in db.FILES[1:]: assert (target/name).read_bytes() == original[name]
assert importar_heredado(source, target) == receipt
assert logical(target) == before

# Retry both spellings of the observed rate. Only no-op batch receipts are added.
observed = next(r for r in rows if r["fecha"] == "2026-09-24")
with contexto_datos(target):
    book = db.Libro(target)
    first = book.acreditar_dias([observed])
    canonical = dict(observed, tasa_diaria=observed["tasa_irx"]/100/252)
    assert book.acreditar_dias([canonical]) == first
    assert not first["aplicado"]
after_retry = logical(target)
assert after_retry["info"]["state"] == state
assert after_retry["info"]["revision"] == before["info"]["revision"]
assert after_retry["info"]["counts"] == dict(before["info"]["counts"], batches=1)
assert importar_heredado(source, target) == receipt
assert logical(target) == after_retry
backup = sandbox/"backup-api"
manifest = respaldar(target, backup)
restored = sandbox/"restaurado"
assert restaurar_a_nuevo(backup, restored) == after_retry["info"]
assert logical(restored) == after_retry
with contexto_datos(restored):
    assert db.Libro(restored).acreditar_dias([canonical]) == first
assert logical(restored) == after_retry

# Separate synthetic continuation proves re-import cannot reset later movements.
continuation = sandbox/"continuidad-sintetica"
restaurar_a_nuevo(backup, continuation)
with contexto_datos(continuation):
    book = db.Libro(continuation)
    intent = dict(ticker="SYNTH", semana="2026-10-23", fecha_senal="2026-10-23",
                  exposicion_objetivo=.5, creada_en="2026-10-26T09:30:00-04:00")
    book.crear_orden(intent, "ensayo-sintetico")
    movement = book.confirmar_orden("ensayo-sintetico", 100., "2026-10-26T10:00:00-04:00")
    assert movement["accion"] == "COMPRAR"
continued = logical(continuation)
assert continued["info"]["counts"]["movements"] == 1
assert importar_heredado(source, continuation) == receipt
assert logical(continuation) == continued
continuation_backup = sandbox/"backup-continuidad"
respaldar(continuation, continuation_backup)
continuation_restore = sandbox/"restaurado-continuidad"
restaurar_a_nuevo(continuation_backup, continuation_restore)
assert logical(continuation_restore) == continued
with contexto_datos(continuation_restore):
    assert db.Libro(continuation_restore).confirmar_orden("ensayo-sintetico", 9999, "2026-10-27") == movement
assert logical(continuation_restore) == continued

# Detailed temporal differences are evidence, never a patch to snapshots.
interest_by_date = {r["fecha"]: r for r in rows}
differences = [dict(fecha=r["fecha"], cash_snapshot=r["cash"],
    cash_final_interest=interest_by_date[r["fecha"]]["cash_final"],
    delta=float(r["cash"])-interest_by_date[r["fecha"]]["cash_final"])
    for r in eq if r["fecha"] in interest_by_date and
    abs(float(r["cash"])-interest_by_date[r["fecha"]]["cash_final"]) > 1e-8]
assert [r["fecha"] for r in differences] == receipt["snapshots_con_diferencia_temporal"]
for name, data in original.items():
    assert (source/name).read_bytes() == data and (preserved/name).read_bytes() == data
    for destination in (target, restored):
        if name != db.FILES[0]: assert (destination/name).read_bytes() == data
result = dict(receipt=receipt, initial=before, after_retry=after_retry,
    restored=logical(restored), synthetic_continuation=continued,
    backup_manifest=manifest, temporal_differences= differences,
    sources_sha256={n: sha(b) for n,b in original.items()},
    raw_snapshots_preserved=True, histories_byte_identical=True,
    import_repeated_without_reset=True, backup_restored_logically_identical=True,
    network_blocked=True, no_extra_inconsistency=True)
(sandbox/"resultado.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
print(json.dumps(result, indent=2))
