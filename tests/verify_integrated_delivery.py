"""Read-only installation/preservation evidence; no network or bot process."""
import ast
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root))
from integrated.__main__ import EXISTING_PAPER,read_config
from integrated.learning import sha,save
from integrated.server import SessionAuth
from multiasset.ledger import database
from observation.common import EXPECTED_FROZEN_SHA,EXPECTED_MODEL_SHA

output=Path(sys.argv[1]).resolve();backup=Path(sys.argv[2]).resolve()
run=root/'research/experiments/v1-iex-20261108'
assert sha(run/'bundle.joblib')==EXPECTED_MODEL_SHA and sha(run/'frozen.json')==EXPECTED_FROZEN_SHA
for p in (root/'integrated').glob('*.py'):ast.parse(p.read_text(encoding='utf-8'),filename=str(p))
auth_ok=False;credentials_ok=False;book_prepared=False
try:SessionAuth(root.parent/'config/dashboard-auth.local.json');auth_ok=True
except Exception:pass
try:
    config=read_config(EXISTING_PAPER);credentials_ok=True;book_prepared=database(config).exists()
except Exception:pass
preservation=json.loads((backup/'preservation.json').read_text(encoding='utf-8'))
cap=backup/'protocol-capture';manifest=json.loads((cap/'manifest_captura.json').read_text(encoding='utf-8'))
copied=cap/manifest['snapshot']/'journal.jsonl';source=Path(manifest['source'])/'journal.jsonl'
with source.open('rb') as f:prefix=f.read(copied.stat().st_size)
assert prefix==copied.read_bytes()
spy_unprotected=False
for item in preservation['account_books']:
    db=backup/item['restored']
    with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as c:
        # v1 has no native bracket/protection table; only flag presence, no balance output.
        if c.execute('PRAGMA user_version').fetchone()[0]==1:
            from decimal import Decimal
            spy_unprotected |= Decimal(c.execute('SELECT qty FROM binding').fetchone()[0])>0
receipt=dict(syntax_checked=True,frozen_artifacts_unchanged=True,existing_authentication_valid=auth_ok,
    paper_credentials_structurally_valid=credentials_ok,paper_ledger_prepared=book_prepared,
    spy_protection_block_in_preserved_ledger=spy_unprotected,provider_account_verified=False,
    source_journal_prefix_unchanged=True,protocol_records_backed_up=manifest['journal_records'],
    original_account_backups_restored=len(preservation['account_books']),
    connected_server_started=False,external_orders_sent=0,main_or_run_bot_executed=False,
    visual_review_approved=False,mobile_route_configured=False,
    visual_blockers=['browser access host unavailable','Computer Use app approval timed out'])
save(output,receipt);print(json.dumps(receipt,ensure_ascii=False))
