"""Connection settings shared by the community bot's writable SQLite stores."""
import sqlite3


def connect(path):
    db = sqlite3.connect(path, timeout=5)  # The driver sets busy_timeout=5000.
    try:
        # synchronous is connection-local, even when journal_mode persists.
        db.execute('PRAGMA synchronous=NORMAL')
        return db
    except BaseException:
        db.close()
        raise


def enable_wal(db):
    if db.execute('PRAGMA journal_mode=WAL').fetchone()[0].lower() != 'wal':
        raise sqlite3.OperationalError('Community database requires WAL mode')
