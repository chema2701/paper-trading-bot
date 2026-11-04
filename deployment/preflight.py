"""Fail-closed startup checks. No main/market imports, no initialization."""
import ast
import hashlib
import importlib.metadata
import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def regular(path, directory=False):
    path = Path(path).absolute()
    for part in (path, *path.parents):
        if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
            raise ValueError(f"Linked/reparse path forbidden: {part}")
    if not (path.is_dir() if directory else path.is_file()):
        raise ValueError(f"Missing regular {'directory' if directory else 'file'}: {path}")
    return path.resolve()


def same_path(a, b):
    return os.path.normcase(str(Path(a).absolute())) == os.path.normcase(str(Path(b).absolute()))


def verify_release(manifest_path, root=None):
    manifest_path = regular(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    root = regular(root or manifest_path.parent, directory=True)
    if manifest["format"] != 1 or not same_path(root, manifest["planned_root"]):
        raise ValueError("Unapproved candidate location")
    if manifest_path != root/"runtime-manifest.json":
        raise ValueError("Manifest outside candidate")
    if not same_path(manifest["data_root"], root/"logs") or not same_path(manifest["log_path"], root/"logs/runtime.log"):
        raise ValueError("Data/log paths differ from candidate")
    identity = manifest["interpreter"]
    if not same_path(sys.executable, identity["executable"]) or sys.version != identity["version"]:
        raise ValueError("Unexpected Python interpreter/version")
    for name in ("python", "base_python", "venv_config"):
        if sha(regular(identity[name+"_path"]).read_bytes()) != identity[name+"_sha256"]:
            raise ValueError("Interpreter changed: "+name)
    for name, version in identity["packages"].items():
        if importlib.metadata.version(name) != version:
            raise ValueError("Dependency changed: "+name)
    for name, expected in manifest["files"].items():
        path = root/name
        if Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("Manifest traversal")
        if sha(regular(path).read_bytes()) != expected:
            raise ValueError("Code differs from candidate manifest: "+name)
    actual = {p.relative_to(root).as_posix() for p in root.rglob("*")
              if p.suffix.lower() in (".py", ".ps1") and "logs" not in p.relative_to(root).parts}
    expected_code = {p for p in manifest["files"] if Path(p).suffix.lower() in (".py", ".ps1")}
    if actual != expected_code:
        raise ValueError("Unexpected/missing executable code")
    tree = ast.parse((root/"main.py").read_text(encoding="utf-8-sig"))
    paper = [n.value.value for n in tree.body if isinstance(n, ast.Assign)
             and any(isinstance(t, ast.Name) and t.id == "EJECUTAR_PAPER" for t in n.targets)
             and isinstance(n.value, ast.Constant)]
    if paper != [True]:
        raise ValueError("Paper mode is not explicitly True")
    return manifest


def validate_authority(root, binding):
    root = regular(root, directory=True)
    logs = regular(root/"logs", directory=True)
    if not same_path(binding["project_root"], root) or not same_path(binding["data_root"], logs):
        raise ValueError("Activation paths differ")
    if binding["format"] != 1:
        raise ValueError("Unknown activation format")
    for path in logs.rglob("*"):
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError("Linked data/log path forbidden: "+str(path))
    db = regular(logs/"paper_accounting.sqlite3")
    marker = json.loads(regular(logs/".paper-authority.json").read_text(encoding="utf-8"))
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro", uri=True)) as c:
        uuid, fingerprint = c.execute("SELECT uuid,fingerprint FROM wallet WHERE singleton=1").fetchone()
    if marker != {"format": 1, "uuid": uuid} or uuid != binding["wallet_uuid"] or fingerprint != binding["fingerprint"]:
        raise ValueError("Wrong accounting authority/identity")
    sys.path.insert(0, str(root))
    from execution.accounting_lock import contexto_datos
    from execution.ledger import Libro
    with contexto_datos(logs):
        return Libro(logs).inspeccionar()  # Full checks, no projection or creation.


def check(manifest_path, binding_path):
    manifest = verify_release(manifest_path)
    root = Path(manifest["planned_root"])
    if Path(binding_path).absolute() != root/"candidate-activation.json":
        raise ValueError("Activation file outside candidate")
    binding = json.loads(regular(binding_path).read_text(encoding="utf-8"))
    if binding["release_manifest_sha256"] != sha(Path(manifest_path).read_bytes()):
        raise ValueError("Activation belongs to another candidate release")
    return validate_authority(root, binding)


if __name__ == "__main__":
    try:
        if len(sys.argv) != 4 or sys.argv[1] != "check":
            raise ValueError("Usage: preflight.py check MANIFEST ACTIVATION")
        result = check(sys.argv[2], sys.argv[3])
        print(json.dumps(result, sort_keys=True))
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(78)
