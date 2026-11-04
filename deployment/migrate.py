"""Future, explicitly authorized legacy cutover only. Never run the bot or task.
stage: copy/validate/import/reimport/backup/restore in a new operation directory.
install: restore the verified current backup into a candidate with no logs yet.
Quiescence is an operator precondition, NOT inferred from unchanged hashes.
"""
import argparse
import copy
import hashlib
import json
import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from deployment.preflight import regular, sha, verify_release, validate_authority
from execution.accounting_lock import contexto_datos
from execution.ledger import Libro, FILES, DB_NAME
from execution.legacy_import import importar_heredado
from execution.ledger_backup import respaldar, restaurar_a_nuevo


def window(path):
    value = json.loads(regular(path).read_text(encoding="utf-8"))
    for key in ("user_authorized", "task_disabled_verified", "no_writers_verified"):
        if value.get(key) is not True:
            raise ValueError("Operational authorization/quiescence not attested: "+key)
    for key in ("operator", "authorization_reference", "checked_at_utc", "task_xml_path", "process_evidence_path"):
        if not value.get(key):
            raise ValueError("Missing window evidence: "+key)
    if value.get("task_name") != "\\Trading Bot Paper":
        raise ValueError("Wrong task identity")
    for key in ("task_xml_path", "process_evidence_path"):
        regular(value[key])
    # These attestations must be refreshed by the operator during the window.
    # Neither this file nor two equal hashes proves absence of other writers.
    return value


def fresh(path):
    path = Path(path).absolute()
    if path.exists():
        raise ValueError("New destination required: "+str(path))
    regular(path.parent, directory=True)
    return path


def snapshot(root):
    with contexto_datos(root):
        book = Libro(root)
        info = book.inspeccionar()
        with closing(book._connect()) as c:
            tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            data = {name: [list(row) for row in c.execute("SELECT * FROM "+name+" ORDER BY rowid")] for name in tables}
            wallet = dict(c.execute("SELECT uuid,fingerprint FROM wallet").fetchone())
            if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("SQLite integrity failure")
    encoded = json.dumps(data,sort_keys=True,default=lambda b: {"blob": bytes(b).hex()})
    return dict(info=info,wallet=wallet,digest=sha(encoded.encode()))


def capture_bytes(source):
    source = regular(source, directory=True)
    if (source/DB_NAME).exists() or (source/".paper-authority.json").exists():
        raise ValueError("Source already SQLite/marker: stop legacy cutover and review latest authority")
    return {name: regular(source/name).read_bytes() for name in FILES}


def save_new(path, value):
    data = json.dumps(value,indent=2,sort_keys=True).encode()
    # Exclusive file creation; no existing activation/evidence is overwritten.
    with Path(path).open("xb") as out:
        if out.write(data) != len(data):
            raise OSError("Short evidence write")
        out.flush()
        os.fsync(out.fileno())


def stage(source, destination, evidence):
    attestation = window(evidence)
    source = regular(source, directory=True)
    destination = fresh(destination)
    # Never stage in the source or inside the activatable candidate.
    if source == destination or source in destination.parents or ROOT == destination or ROOT in destination.parents:
        raise ValueError("Operation directory must be separate from source and candidate")
    original = capture_bytes(source)
    destination.mkdir()
    capture = destination/"captura"
    capture.mkdir()
    for name, payload in original.items():
        with (capture/name).open("xb") as out:
            out.write(payload); out.flush(); os.fsync(out.fileno())
    if capture_bytes(source) != original:
        raise ValueError("Source changed during capture; preserve failed operation and stop")
    save_new(destination/"captura-manifest.json",dict(
        source=str(source),files={n:sha(b) for n,b in original.items()},
        observed_at_utc=datetime.now(timezone.utc).isoformat(),window=attestation,
        quiescence_not_inferred_from_hashes=True))
    target = destination/"importado"
    receipt = importar_heredado(capture,target)
    baseline = snapshot(target)
    state = json.loads(original[FILES[0]])
    expected = copy.deepcopy(baseline["info"]["state"])
    pending = state.get("orden_pendiente")
    if pending is not None:
        # Import assigns a deterministic pending-order identity, without
        # changing existing financial/control values or inventing filled orders.
        for key in ("order_id","permitir_fracciones"):
            if key not in pending: expected["orden_pendiente"].pop(key,None)
    for key,value in state.items():
        if expected.get(key) != value:
            raise ValueError("Imported state differs: "+key)
    with closing(sqlite3.connect((target/DB_NAME).as_uri()+"?mode=ro",uri=True)) as c:
        archived = {r[0]: bytes(r[1]) for r in c.execute("SELECT name,content FROM legacy_files")}
    if archived != original:
        raise ValueError("Historical bytes differ")
    for name in FILES[1:]:
        if (target/name).read_bytes() != original[name]:
            raise ValueError("Historical CSV projection changed: "+name)
    if importar_heredado(capture,target) != receipt or snapshot(target) != baseline:
        raise ValueError("Reimport changed the authority")
    backed = destination/"backup-api"
    respaldar(target,backed)
    restored = destination/"restaurado"
    restaurar_a_nuevo(backed,restored)
    if snapshot(restored) != baseline:
        raise ValueError("Restore differs from verified authority")
    if capture_bytes(source) != original:
        raise ValueError("Source changed; stop before installation")
    result=dict(receipt=receipt,baseline=baseline,source=str(source),
        capture_files={n:sha(b) for n,b in original.items()},
        snapshots_preserved=True,window=attestation,
        release_manifest_sha256=sha((ROOT/"runtime-manifest.json").read_bytes()))
    save_new(destination/"migracion-verificada.json",result)
    return result


def install(operation, evidence):
    window(evidence)
    verify_release(ROOT/"runtime-manifest.json")
    operation = regular(operation,directory=True)
    report = json.loads(regular(operation/"migracion-verificada.json").read_text())
    if report["release_manifest_sha256"] != sha((ROOT/"runtime-manifest.json").read_bytes()):
        raise ValueError("Operation belongs to another release")
    current = capture_bytes(report["source"])
    if {n:sha(b) for n,b in current.items()} != report["capture_files"]:
        raise ValueError("Current source differs from definitive capture")
    if snapshot(operation/"restaurado") != report["baseline"]:
        raise ValueError("Verified staging authority changed")
    destination = fresh(ROOT/"logs")
    if (ROOT/"candidate-activation.json").exists():
        raise ValueError("Candidate already bound")
    restaurar_a_nuevo(operation/"backup-api",destination)
    if snapshot(destination) != report["baseline"]:
        raise ValueError("Installed authority differs; preserve and stop")
    binding=dict(format=1,project_root=str(ROOT),data_root=str(destination),
        wallet_uuid=report["baseline"]["wallet"]["uuid"],
        fingerprint=report["baseline"]["wallet"]["fingerprint"],
        release_manifest_sha256=report["release_manifest_sha256"],
        migration_report=str(operation/"migracion-verificada.json"))
    save_new(ROOT/"candidate-activation.json",binding)
    return validate_authority(ROOT,binding)


def rollback_eligibility(operation):
    # Conservative: any new order, receipt, control or equity version blocks
    # returning to legacy code/data, even without a financial movement.
    report = json.loads(regular(Path(operation)/"migracion-verificada.json").read_text())
    same = snapshot(ROOT/"logs") == report["baseline"]
    if not same:
        raise ValueError("New authority events detected; legacy rollback forbidden")
    return dict(unchanged_authority=True,legacy_rollback_requires_window=True)


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command",required=True)
    stage_parser = commands.add_parser("stage")
    stage_parser.add_argument("--source",required=True)
    stage_parser.add_argument("--destination",required=True)
    stage_parser.add_argument("--window-evidence",required=True)
    installer = commands.add_parser("install")
    installer.add_argument("--operation",required=True)
    installer.add_argument("--window-evidence",required=True)
    rollback = commands.add_parser("rollback-eligibility")
    rollback.add_argument("--operation",required=True)
    args = parser.parse_args()
    verify_release(ROOT/"runtime-manifest.json")
    if args.command == "stage":
        result=stage(args.source,args.destination,args.window_evidence)
    elif args.command == "install":
        result=install(args.operation,args.window_evidence)
    else:
        result=rollback_eligibility(args.operation)
    print(json.dumps(result,indent=2,sort_keys=True))


if __name__ == "__main__":
    try:
        cli()
    except Exception as error:
        print(str(error),file=sys.stderr)
        sys.exit(78)
