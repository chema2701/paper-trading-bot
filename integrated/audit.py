"""Durable action journal: intent BEFORE effects, exactly one attempt, no secrets."""
import json
import re
import sqlite3
import threading
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from broker.alpaca_paper import PaperError, regular_path


class Audit:
    def __init__(self, path):
        self.path = regular_path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with closing(self.connect()) as c:
            c.executescript('''CREATE TABLE IF NOT EXISTS actions(
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, kind TEXT NOT NULL,
                state TEXT NOT NULL, result TEXT, at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY, at TEXT NOT NULL,
                kind TEXT NOT NULL, detail TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS analyses(id TEXT PRIMARY KEY, at TEXT NOT NULL, detail TEXT NOT NULL);''')
            if c.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise PaperError('Registro de controles dañado; restaurar en carpeta nueva')

    def connect(self):
        c = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        c.execute('PRAGMA synchronous=EXTRA')
        return c

    def event(self, kind, detail):
        with self.lock, closing(self.connect()) as c:
            c.execute('INSERT INTO events(at,kind,detail) VALUES(?,?,?)',
                (datetime.now(timezone.utc).isoformat(), kind, json.dumps(detail, allow_nan=False)))

    def action(self, key, owner, kind, perform):
        if not isinstance(key, str) or not re.fullmatch(r'[a-zA-Z0-9-]{16,80}', key):
            raise PaperError('Identidad de acción requerida')
        with self.lock:
            with closing(self.connect()) as c:
                c.execute('BEGIN IMMEDIATE')
                old = c.execute('SELECT owner,kind,state,result FROM actions WHERE id=?', (key,)).fetchone()
                if old:
                    c.rollback()
                    if old[:2] != (owner, kind):
                        raise PaperError('Identidad de acción ya usada por otra sesión o control')
                    if old[2] != 'done':
                        raise PaperError('Acción previa incompleta: revisar estado; no se repite automáticamente')
                    return json.loads(old[3])
                c.execute('INSERT INTO actions VALUES(?,?,?,?,?,?)',
                    (key, owner, kind, 'attempted', None, datetime.now(timezone.utc).isoformat()))
                c.commit()
            try:
                result = perform()
                with closing(self.connect()) as c:
                    c.execute("UPDATE actions SET state='done',result=? WHERE id=?",
                        (json.dumps(result, allow_nan=False), key))
                return result
            except BaseException:
                # If saving the outcome fails, NEVER repeat the effect on retry.
                raise

    def recent(self):
        with self.lock, closing(self.connect()) as c:
            return [dict(at=a, kind=k, detail=json.loads(d)) for a,k,d in
                c.execute('SELECT at,kind,detail FROM events ORDER BY seq DESC LIMIT 40')]

    def record_analysis(self,key,detail):
        with self.lock,closing(self.connect()) as c:
            c.execute('INSERT OR IGNORE INTO analyses VALUES(?,?,?)',
                (key,datetime.now(timezone.utc).isoformat(),json.dumps(detail,allow_nan=False)))

    def page(self, before=None, limit=100):
        """Bounded, read-only event history; never returns session/action ownership."""
        if before is not None and (type(before) is not int or before<1):
            raise PaperError('Cursor de actividad inválido')
        limit=min(100,max(1,int(limit)))
        with self.lock,closing(sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True,timeout=5)) as c:
            items=c.execute('SELECT seq,at,kind,detail FROM events WHERE (? IS NULL OR seq<?) ORDER BY seq DESC LIMIT ?',
                (before,before,limit+1)).fetchall()
        return dict(events=[dict(seq=s,at=a,kind=k,detail=json.loads(d)) for s,a,k,d in items[:limit]],
                    next_before=items[limit-1][0] if len(items)>limit else None)
