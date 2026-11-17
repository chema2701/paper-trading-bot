"""Read-only preservation check against prior Git/bundle and coherent backups."""
import hashlib
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root))
from integrated.__main__ import EXISTING_PAPER,read_config
from integrated.learning import save,sha
from observation.common import EXPECTED_FROZEN_SHA,EXPECTED_MODEL_SHA
from multiasset.ledger import database

run=root/'research/experiments/v1-iex-20261108'
assert sha(run/'bundle.joblib')==EXPECTED_MODEL_SHA
assert sha(run/'frozen.json')==EXPECTED_FROZEN_SHA
old=root.parent/'entregas-paper-v1/datos-originales-20261115'
manifest=json.loads((old/'protocol-capture/manifest_captura.json').read_text(encoding='utf-8'))
source=Path(manifest['source']);prefix=old/'protocol-capture'/manifest['snapshot']/'journal.jsonl'
h=hashlib.sha256()
with (source/'journal.jsonl').open('rb') as f:
    remaining=prefix.stat().st_size
    while remaining:
        chunk=f.read(min(1024*1024,remaining));assert chunk,'El diario original fue truncado'
        h.update(chunk);remaining-=len(chunk)
assert h.hexdigest()==sha(prefix)
archives=0
for item in manifest['files']:
    if '/raw/' in item['path']:
        assert sha(source/'raw'/Path(item['path']).name)==item['sha256'];archives+=1
receipt=next((root/'runtime/preparation-backups').glob('*/receipt.json'))
prepared=json.loads(receipt.read_text(encoding='utf-8'))
def logical(path):
    with closing(sqlite3.connect(Path(path).as_uri()+'?mode=ro',uri=True)) as c:
        assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        return hashlib.sha256('\n'.join(c.iterdump()).encode()).hexdigest()
original=Path(prepared['source'])
assert logical(original)==logical(receipt.parent/'source.sqlite3')
config=read_config(EXISTING_PAPER)
with closing(sqlite3.connect(database(config).as_uri()+'?mode=ro',uri=True)) as c:
    assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    state=c.execute('SELECT paused,session_active FROM ma_meta').fetchone()
    assert state==(1,0)
    copied=[tuple(r) for r in c.execute('SELECT id,qty,price,side,transaction_time FROM ma_fills ORDER BY id')]
with closing(sqlite3.connect(original.as_uri()+'?mode=ro',uri=True)) as c:
    original_fills=[tuple(r) for r in c.execute('SELECT id,qty,price,side,transaction_time FROM fills ORDER BY id')]
assert copied==original_fills
result=dict(frozen_model_sha256=EXPECTED_MODEL_SHA,frozen_policy_sha256=EXPECTED_FROZEN_SHA,
    original_journal_prefix_bytes=prefix.stat().st_size,original_journal_prefix_unchanged=True,
    original_archives_unchanged=archives,original_account_logically_unchanged_since_preparation=True,
    original_fills_identical_in_candidate=True,independent_ledger_integrity=True,entries_enabled=False,
    original_writes=False,main_or_run_bot_executed=False)
save(root/'docs/integrated/reports/v2-preservation.json',result)
print(json.dumps(result))
