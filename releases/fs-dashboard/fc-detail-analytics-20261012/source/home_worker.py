"""The timer is the only writer of private FC homepage snapshots."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile

from home_snapshot import BJ, periods, selector, signature


class Publications:
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = directory / 'published.sqlite3'
        # The single timer owns initialization. Readers see a complete schema from first open.
        if not self.path.exists():
            fd, name = tempfile.mkstemp(dir=directory)
            os.close(fd)
            try:
                with closing(sqlite3.connect(name)) as db, db:
                    db.execute('CREATE TABLE snapshots(selector TEXT PRIMARY KEY, payload TEXT, published REAL, '
                               'previous TEXT, previous_at REAL, failure TEXT, touched REAL NOT NULL)')
                os.replace(name, self.path)
            finally:
                if os.path.exists(name):
                    os.unlink(name)

    def publish(self, key, data, at):
        stamp = at.timestamp()
        payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT INTO snapshots(selector,payload,published,touched) VALUES(?,?,?,?) '
                       'ON CONFLICT(selector) DO UPDATE SET previous=payload, previous_at=published, '
                       'payload=excluded.payload, published=excluded.published, touched=excluded.touched, failure=NULL',
                       (key, payload, stamp, stamp))
            db.execute('DELETE FROM snapshots WHERE touched < ?', (stamp - 9 * 86400,))

    def failed(self, key, code, at):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT INTO snapshots(selector,failure,touched) VALUES(?,?,?) '
                       "ON CONFLICT(selector) DO UPDATE SET failure=CASE WHEN failure='denied' THEN failure ELSE excluded.failure END, touched=excluded.touched",
                       (key, code, at.timestamp()))
