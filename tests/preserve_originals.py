"""Read-only coherent capture and SQLite backups. No portfolio/model mutation."""
import hashlib
import json
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root))
from observation.capture import capture
from integrated.learning import save,sha

output=Path(sys.argv[1]).resolve();output.mkdir(parents=True,exist_ok=False)
codex=root.parents[3]
protocol=codex/'2026-11-09/trading-bot-prospective-protocol-v1'
run=root/'research/experiments/v1-iex-20261108'
manifest=capture(protocol/'observations',output/'protocol-capture',run)
account_root=codex/'2026-11-04/trading-bot-alpaca-paper-20261104/repositorio/runtime/alpaca-paper'
books=[]
for source in sorted(account_root.glob('*/account.sqlite3')):
    target=output/'account-backup'/source.parent.name/'account.sqlite3';target.parent.mkdir(parents=True)
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as src:
        with closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
            assert dst.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
            financial=hashlib.sha256('\n'.join(dst.iterdump()).encode()).hexdigest()
    restored=output/'account-restored'/source.parent.name/'account.sqlite3';restored.parent.mkdir(parents=True)
    shutil.copyfile(target,restored)
    with closing(sqlite3.connect(restored)) as dst:
        assert dst.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        assert hashlib.sha256('\n'.join(dst.iterdump()).encode()).hexdigest()==financial
    books.append(dict(backup=target.relative_to(output).as_posix(),restored=restored.relative_to(output).as_posix(),
        sha256=sha(target),logical_sha256=financial,restored_exactly=True,source_opened_read_only=True))
receipt=dict(protocol_capture_head=manifest['journal_head'],protocol_records=manifest['journal_records'],
    protocol_archives=manifest['archives'],no_original_writes=True,no_credentials_copied=True,account_books=books,
    frozen_model_sha256=sha(run/'bundle.joblib'),frozen_policy_sha256=sha(run/'frozen.json'))
save(output/'preservation.json',receipt)
print(json.dumps(dict(protocol_records=manifest['journal_records'],protocol_archives=manifest['archives'],
    account_backups_restored=len(books),source_writes=False,credentials_copied=False)))
