"""Export a data-free candidate from a verified clean checkout at an exact commit; no bot execution."""
import argparse
import hashlib
import importlib.metadata
import json
import subprocess
import sys
from pathlib import Path


def build(repository, destination, expected_commit):
    repository, destination = Path(repository).resolve(), Path(destination).absolute()
    def git(*args):
        return subprocess.run(["git",*args],cwd=repository,check=True,capture_output=True).stdout
    head = git("rev-parse","HEAD").decode().strip()
    if head != expected_commit or git("status","--porcelain").strip():
        raise ValueError("Expected a clean repository at the specified commit")
    if destination.exists():
        raise ValueError("Candidate destination must not exist")
    if not destination.parent.is_dir():
        raise ValueError("Missing destination parent")
    names = git("ls-tree","-r","--name-only",head).decode().splitlines()
    selected = [name for name in names if (
        name.endswith(".py") and not name.startswith("tests/") and name != "deployment/build_candidate.py"
        or name in ("run_bot.ps1","deployment/launcher-core.ps1","deployment/ventana.example.json","deployment/validated-base-files.json","AGENTS.md")
        or name.startswith("docs/") and name.endswith(".md"))]
    reference = json.loads(git("show",head+":deployment/validated-base-files.json"))
    destination.mkdir()
    hashes = {}
    for name in selected:
        data = git("show",head+":"+name)
        # Recreate the validated representation, even after a fresh Git checkout
        # applies its own CRLF policy. A recorded SHA must match exactly.
        if name in reference:
            lf = data.replace(b"\r\n",b"\n")
            variants = (data,lf,lf.replace(b"\n",b"\r\n"))
            data = next((v for v in variants if hashlib.sha256(v).hexdigest()==reference[name]), None)
            if data is None:
                raise ValueError("Cannot reproduce validated bytes: "+name)
        # Canonical Git content must still match the exact selected commit.
        expected_blob = git("rev-parse",head+":"+name).decode().strip()
        actual_blob = subprocess.run(["git","hash-object","--path",name,"--stdin"],
            input=data,cwd=repository,check=True,capture_output=True).stdout.decode().strip()
        if actual_blob != expected_blob:
            raise ValueError("Export differs from commit: "+name)
        target=destination/name
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(data)
        hashes[name]=hashlib.sha256(data).hexdigest()
    python = Path(sys.executable).resolve()
    base = Path(sys._base_executable).resolve()
    config = python.parent.parent/"pyvenv.cfg"
    identity = dict(executable=str(python),version=sys.version,
        packages={n:importlib.metadata.version(n) for n in ("pandas","numpy","yfinance","curl_cffi","platformdirs")})
    for name,path in (("python",python),("base_python",base),("venv_config",config)):
        identity[name+"_path"]=str(path)
        identity[name+"_sha256"]=hashlib.sha256(path.read_bytes()).hexdigest()
    manifest=dict(format=1,source_commit=head,planned_root=str(destination),
        interpreter=identity,files=hashes,data_root=str(destination/"logs"),
        log_path=str(destination/"logs/runtime.log"),paper_only=True,
        activation_file="candidate-activation.json",data_included=False)
    (destination/"runtime-manifest.json").write_text(json.dumps(manifest,indent=2,sort_keys=True),encoding="utf-8")
    assert not (destination/"logs").exists()
    assert not list(destination.rglob("*.sqlite3")) and not list(destination.rglob("*.csv"))
    return manifest


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository",required=True)
    parser.add_argument("--destination",required=True)
    parser.add_argument("--commit",required=True)
    args=parser.parse_args()
    print(json.dumps(build(args.repository,args.destination,args.commit),indent=2))
