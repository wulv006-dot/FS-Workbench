"""Publish and retain the private weekly CSV editions."""
from contextlib import contextmanager
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import sqlite3

from fc_audience import SITE, build_issue
from user_contract import TZ, canonical, stamp
from user_store import safe

ROOT = Path('/var/lib/fs-fc-audience')
SEGMENT_CONFIG = Path('/var/lib/fs-customer-segments/segments.json')
RETENTION = 8


class Archive:
    def __init__(self, root=ROOT):
        self.path = Path(os.path.abspath(root)) / 'editions.sqlite3'

    @contextmanager
    def _connect(self, *, write=False):
        safe(self.path)
        if write:
            _private(self.path.parent)
            try:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            except FileExistsError:
                pass
        try:
            _private(self.path.parent)
            _private(self.path)
        except FileNotFoundError:
            if write:
                raise
            yield None
            return
        db = sqlite3.connect(self.path.as_uri() + ('?mode=rw' if write else '?mode=ro'), uri=True)
        try:
            with db:
                if write:
                    db.execute('PRAGMA secure_delete=ON')
                    db.execute('BEGIN IMMEDIATE')
                    db.execute('''CREATE TABLE IF NOT EXISTS editions (
                        cutoff_date TEXT PRIMARY KEY, metadata TEXT NOT NULL, csv BLOB NOT NULL)''')
                yield db
        finally:
            db.close()

    def publish(self, metadata, payload):
        with self._connect(write=True) as db:
            inserted = db.execute('INSERT OR IGNORE INTO editions VALUES (?,?,?)',
                                  (metadata['cutoff_date'], canonical(metadata), payload)).rowcount == 1
            db.execute('DELETE FROM editions WHERE cutoff_date NOT IN '
                       '(SELECT cutoff_date FROM editions ORDER BY cutoff_date DESC LIMIT ?)', (RETENTION,))
            return inserted

    def periods(self):
        with self._connect() as db:
            if not _published(db):
                return []
            return [json.loads(row[0]) for row in db.execute('SELECT metadata FROM editions ORDER BY cutoff_date DESC')]

    def download(self, cutoff_date=None):
        with self._connect() as db:
            if not _published(db):
                return None
            if cutoff_date is None:
                return db.execute('SELECT cutoff_date,csv FROM editions ORDER BY cutoff_date DESC LIMIT 1').fetchone()
            return db.execute('SELECT cutoff_date,csv FROM editions WHERE cutoff_date=?', (cutoff_date,)).fetchone()


def _private(path):
    info = path.stat()
    if os.name == 'posix' and (info.st_uid != os.geteuid() or info.st_mode & 0o077):
        raise PermissionError('audience_private_file_permissions')


def _published(db):
    return db is not None and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='editions'").fetchone()


def run(store, archive, now, segment_config=SEGMENT_CONFIG):
    from customer_segments import load_config
    from fc_audience_contacts import read_contacts
    from user_lifecycle import covered
    from user_weekly import stored_publication

    now = now.astimezone(TZ)
    if now.weekday() != 0 or now.hour < 6:
        return {'status': 'not_scheduled'}
    cutoff = now.replace(hour=0, minute=0, second=0, microsecond=0)
    cutoff_date = (cutoff.date() - timedelta(days=1)).isoformat()
    if any(period['cutoff_date'] == cutoff_date for period in archive.periods()):
        return {'status': 'reused', 'cutoff_date': cutoff_date}
    publication = stored_publication(store)
    if not publication or publication.get('cadence') != 'daily' or stamp(publication['cutoff']) != cutoff:
        raise ValueError('audience_waiting_for_daily_publication')
    start = stamp(publication['config']['history_backfill_start'])
    if not start < cutoff or not covered(publication['jobs'], [SITE], start, cutoff):
        raise ValueError('audience_order_history_incomplete')
    config, config_version, _ = load_config(segment_config)
    version = publication['data_version']
    orders = store.read_at(version, start.isoformat(), cutoff.isoformat())
    metadata, payload = build_issue(orders, read_contacts(store, start.isoformat(), cutoff), cutoff, config)
    metadata.update(generated_at=datetime.now(TZ).isoformat(timespec='seconds'),
                    publication_id=publication['publication_id'], data_version=version, config_version=config_version)
    status = 'published' if archive.publish(metadata, payload) else 'reused'
    return dict(status=status, **metadata)


def main():
    from user_runtime import load_store

    try:
        print(canonical(run(load_store(), Archive(), datetime.now(TZ))), flush=True)
    except Exception as error:
        # Admin source data and CSV bytes must never enter the journal.
        code = str(error) if isinstance(error, ValueError) and str(error) in {
            'audience_waiting_for_daily_publication', 'audience_order_history_incomplete',
            'audience_contact_backfill_incomplete'} else type(error).__name__
        print(canonical({'status': 'failed', 'error': code}), flush=True)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
