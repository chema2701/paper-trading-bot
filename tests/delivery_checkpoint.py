"""Copy-only checkpoint of a running observer, separate from a full stopped backup."""
import json
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from integrated.recovery import _sqlite_copy,restore_data
from integrated.learning import save,sha
from observation.capture import capture
from observation.journal import read_records


def checkpoint(output,restored):
    if not all(path.resolve().is_relative_to(ROOT/'test-output') and not path.exists() for path in (output,restored)):raise ValueError('New private test-output directories required')
    output.mkdir(parents=True)
    source=ROOT/'observation-data/candidate-v1'
    cap=capture(source,output/'capture',ROOT/'research/experiments/v1-iex-20261108')
    snapshot=output/'capture'/cap['snapshot'];files=[]
    def copy(original,relative,db=False):
        target=output/relative;target.parent.mkdir(parents=True,exist_ok=True)
        if db:_sqlite_copy(original.resolve(),target)
        else:
            shutil.copyfile(original,target)
            if sha(original)!=sha(target):raise ValueError('Source changed during copy')
        files.append(dict(path=relative.as_posix(),bytes=target.stat().st_size,sha256=sha(target)))
    for original in snapshot.rglob('*'):
        if original.is_file():copy(original,Path('observation-data/candidate-v1')/original.relative_to(snapshot))
    for folder in ('eval-v3-iex-raw','eval-v3-quotes'):
        for original in (ROOT/'runtime'/folder).rglob('*'):
            if original.is_file():copy(original,original.relative_to(ROOT))
    books=list((ROOT/'runtime/multiasset-paper').glob('*/account.sqlite3'))
    if len(books)!=1:raise ValueError('Expected one candidate book')
    for original in [books[0],ROOT/'runtime/integrated/controls.sqlite3']:copy(original,original.relative_to(ROOT),True)
    save(output/'data-manifest.json',dict(schema=1,files=files,credentials_copied=False,kind='observer_prefix_plus_separate_online_sqlite_snapshots',global_atomic_snapshot=False))
    result=restore_data(output,restored)
    row=None
    for row in read_records(restored/'observation-data/candidate-v1/journal.jsonl'):pass
    if not row or row['sha256']!=cap['journal_head']:raise ValueError('Restored chain head mismatch')
    def financial(path):
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as conn:
            return [conn.execute(query).fetchall() for query in ('SELECT initial_cash,cash,qty,blocked FROM binding','SELECT * FROM ma_fills ORDER BY id','SELECT * FROM ma_orders ORDER BY client_order_id')]
    if financial(output/books[0].relative_to(ROOT))!=financial(restored/books[0].relative_to(ROOT)):raise ValueError('Changed financial state')
    result.update(journal_records=cap['journal_records'],raw_observer_files=cap['archives'],journal_head=cap['journal_head'],financial_rows_match=True,global_atomic_snapshot=False,market_cache_rebuild_from_verified_archives=True)
    print(json.dumps(result));save(restored/'verified-checkpoint.json',result)


if __name__=='__main__':checkpoint(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve())
