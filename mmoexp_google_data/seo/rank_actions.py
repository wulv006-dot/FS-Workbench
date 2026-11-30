"""FC27's append-only local action ledger. Never opens the working facts database."""
import datetime as dt
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from .contracts import BUSINESS_TZ, normalize_keyword
from .store import encode


class ActionStore:
    def __init__(self, root):
        self.path = Path(root) / 'rank-actions.db'
        if self.path.is_symlink() or self.path.parent.is_symlink():
            raise ValueError('SEO_CONTROL_SYMLINK')

    def rows(self):
        if not self.path.exists():
            return []
        with closing(sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro', uri=True, timeout=2)) as db:
            return [dict(json.loads(body),id=revision,actor=actor) for revision,body,actor in db.execute(
                'SELECT id,body,actor FROM actions ORDER BY id DESC')]

    def append(self, body, revision, actor):
        if not actor.manage or not actor.id or 'FC27' not in actor.games:
            raise PermissionError('SEO_ACTION_DENIED')
        sizes = dict(date=10,country=2,group=160,keyword=160,page=1024,action_type=120,note=2000,owner=128)
        if (type(revision) is not int or revision < 0 or not isinstance(body,dict) or set(body)!=set(sizes)
                or any(not isinstance(v,str) or len(v)>sizes[k] for k,v in body.items())):
            raise ValueError('INVALID_ACTION')
        row = {k:v.strip() for k,v in body.items()}
        row.update(country=row['country'].lower(),keyword=normalize_keyword(row['keyword']))
        if (not re.fullmatch(r'[a-z]{2}',row['country']) or bool(row['group'])==bool(row['keyword'])
                or not all(row[k] for k in ('page','action_type','owner')) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',row['date'])
                or dt.date.fromisoformat(row['date'])>dt.datetime.now(BUSINESS_TZ).date()):
            raise ValueError('INVALID_ACTION')
        self.path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with closing(sqlite3.connect(str(self.path),timeout=2)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS actions(id INTEGER PRIMARY KEY,body TEXT NOT NULL,actor TEXT NOT NULL,created_at TEXT NOT NULL)')
            if db.execute('SELECT COALESCE(MAX(id),0) FROM actions').fetchone()[0]!=revision:
                raise ValueError('ACTION_REVISION_CONFLICT')
            db.execute('INSERT INTO actions VALUES (?,?,?,?)',(revision+1,encode(row),actor.id,dt.datetime.now(dt.timezone.utc).isoformat()))
        return dict(revision=revision+1,row=dict(row,id=revision+1,actor=actor.id))
