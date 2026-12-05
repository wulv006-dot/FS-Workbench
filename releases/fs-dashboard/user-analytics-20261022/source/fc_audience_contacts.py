"""Current Admin contact observations, outside the versioned order bodies."""
import json

from fc_audience import GAMES, SITE
from user_contract import stamp


def _text(value, limit):
    if isinstance(value, (str, int)) and len(str(value)) <= limit:
        return str(value)
    return ''


def update_contacts(db, site, observations, removed=()):
    """Record the fields in the same transaction as the existing order update."""
    if site != SITE:
        return
    db.execute('''CREATE TABLE IF NOT EXISTS fc_audience_contacts (
        order_key TEXT PRIMARY KEY, customer_id TEXT NOT NULL, paid_at TEXT NOT NULL,
        telephone TEXT NOT NULL, country_code TEXT NOT NULL)''')
    db.execute('PRAGMA secure_delete=ON')
    db.executemany('DELETE FROM fc_audience_contacts WHERE order_key=?', ((key,) for key in removed))
    for raw, (key, gid, paid, valid, _), customer_id in observations:
        if valid and customer_id and gid in GAMES:
            db.execute('INSERT OR REPLACE INTO fc_audience_contacts VALUES (?,?,?,?,?)',
                       (key, customer_id, paid, _text(raw.get('telephone'), 64), _text(raw.get('country_code'), 8)))
        else:
            db.execute('DELETE FROM fc_audience_contacts WHERE order_key=?', (key,))


def read_contacts(store, start, cutoff):
    """Load observations for the export process, binding them to the current identity."""
    with store.db() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='fc_audience_contacts' AND type='table'").fetchone():
            return {}
        return {key: (customer_id, paid_at, json.loads(body)['email'].strip(), telephone, country)
                for key, customer_id, paid_at, body, telephone, country in db.execute('''
            SELECT o.order_key, c.customer_id, c.paid_at, o.body, c.telephone, c.country_code
              FROM orders o JOIN fc_audience_contacts c ON o.order_key=c.order_key
                 AND o.customer_id=c.customer_id AND o.paid_at=c.paid_at
             WHERE o.site=? AND o.gid IN (?,?) AND o.valid=1 AND o.paid_at>=? AND o.paid_at<?
        ''', (SITE, *GAMES, stamp(start).isoformat(), cutoff.isoformat()))}
