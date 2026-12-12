"""Private durable purchase facts and frozen snapshots, independent of short-lived caches."""
import hmac
import gzip
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import stat
import uuid
from zlib import error as GzipError
from contextlib import contextmanager, closing
from pathlib import Path

from user_contract import canonical, digest, stamp, money
from fc_audience_contacts import update_contacts
import user_version_index

BOUNDED_TAIL_REVISIONS = 16
BOUNDED_TAIL_BYTES = 8 * 1024 * 1024
V4_ARCHIVE_RAW_LIMIT = 64 * 1024 * 1024


class StoreUnavailable(OSError):
    """Authoritative facts are unavailable; never interpret this as an empty cache."""


def require_database(path):
    path = Path(path)
    safe(path)
    if not path.is_file() or path.stat().st_size == 0:
        raise StoreUnavailable('users_store_missing')
    try:
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=15)) as db:
            require_schema(db)
    except sqlite3.DatabaseError as error:
        raise StoreUnavailable('users_store_unreadable') from error


def require_schema(db):
    required = {'meta', 'orders', 'identities', 'revisions', 'jobs', 'snapshots', 'snapshot_members'}
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not required <= tables or db.execute("SELECT value FROM meta WHERE key='revision'").fetchone() is None:
        raise StoreUnavailable('users_store_incomplete')


def safe(path):
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError('private_store_symlink')


def _public_targeted_attempt(value):
    status = value['status']
    if status not in ('complete', 'partial', 'failed', 'deferred'):
        raise ValueError('targeted_refresh_status')
    public = dict(status=status, at=stamp(value['at']).isoformat())
    counts = ('requested_rows', 'returned_rows', 'missing_rows', 'changed_rows')
    for key in counts:
        if key in value:
            number = value[key]
            if type(number) is not int or not 0 <= number <= 400:
                raise ValueError('targeted_refresh_counts')
            public[key] = number
    if status in ('complete', 'partial'):
        if (any(key not in public for key in counts)
                or public['requested_rows'] != public['returned_rows'] + public['missing_rows']
                or public['changed_rows'] > public['returned_rows']
                or (status == 'complete') != (public['missing_rows'] == 0)):
            raise ValueError('targeted_refresh_counts')
    if 'error' in value:
        error = value['error']
        public['error'] = error if isinstance(error, str) and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,79}', error) else 'source_error'
    if 'retryable' in value:
        if type(value['retryable']) is not bool:
            raise ValueError('targeted_refresh_retryable')
        public['retryable'] = value['retryable']
    return public


def _validate_targeted_cursors(value, sites):
    if not isinstance(value, dict) or set(value) - set(sites):
        raise ValueError('targeted_refresh_cursors')
    for cursors in value.values():
        if (not isinstance(cursors, dict) or set(cursors) - {'fast', 'watch'}
                or any(type(cursor) is not int or not 0 <= cursor < 2**63 for cursor in cursors.values())):
            raise ValueError('targeted_refresh_cursors')


class Store:
    def __init__(self, root, key, config, read_only=False, *, create=True):
        self.root, self.key, self.config = Path(root), key, config
        self.read_only = read_only
        self.path = self.root / 'customers.sqlite3'
        if not create and not self.path.is_file():
            raise StoreUnavailable('users_store_missing')
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError('identity_key_required')
        safe(self.root)
        if read_only and not self.root.is_dir():
            raise ValueError('existing_restore_directory_required')
        if not read_only and create:
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.root.stat().st_mode & 0o077:
            raise ValueError('private_directory_permissions')
        safe(self.path)
        if not self.path.exists():
            if not create:
                raise StoreUnavailable('users_store_missing')
            if read_only:
                raise ValueError('existing_restore_database_required')
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
        if self.path.stat().st_mode & 0o077:
            raise ValueError('private_database_permissions')
        with self.db() as db:
            if not create:
                require_schema(db)  # Same mode=rw connection that will inspect metadata.
            if not read_only and create:
                db.executescript('''
              CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
              INSERT OR IGNORE INTO meta VALUES('revision','0');
              CREATE TABLE IF NOT EXISTS identities(lookup TEXT PRIMARY KEY,customer_id TEXT NOT NULL,email TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS orders(order_key TEXT PRIMARY KEY,site TEXT NOT NULL,gid TEXT NOT NULL,
                customer_id TEXT,paid_at TEXT NOT NULL,valid INTEGER NOT NULL,body TEXT NOT NULL,revision INTEGER NOT NULL);
              CREATE INDEX IF NOT EXISTS purchase_time ON orders(paid_at,valid);
              CREATE INDEX IF NOT EXISTS customer_time ON orders(customer_id,paid_at);
              CREATE TABLE IF NOT EXISTS jobs(job_id TEXT PRIMARY KEY,site TEXT,start TEXT,end TEXT,
                state TEXT,body TEXT,revision INTEGER);
              CREATE TABLE IF NOT EXISTS job_attempts(id INTEGER PRIMARY KEY,job_id TEXT NOT NULL,state TEXT NOT NULL,body TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS revisions(id INTEGER PRIMARY KEY,reason TEXT,body TEXT);
              CREATE TABLE IF NOT EXISTS snapshots(id TEXT PRIMARY KEY,query TEXT,body TEXT,members TEXT);
              CREATE TABLE IF NOT EXISTS snapshot_members(id TEXT PRIMARY KEY,body TEXT NOT NULL);
                ''')
            fingerprint = hmac.new(key, b'fs-user-identity-v1', 'sha256').hexdigest()
            mapping = digest({k: config[k] for k in ('sites', 'identity_version', 'scope_version', 'projects')})
            for name, value in (('key_fingerprint', fingerprint), ('mapping_fingerprint', mapping)):
                old = db.execute('SELECT value FROM meta WHERE key=?', (name,)).fetchone()
                if old and old[0] != value:
                    raise ValueError('identity_or_mapping_migration_required')
                if (read_only or not create) and not old:
                    raise ValueError('restore_identity_metadata_missing')
                if not read_only and create:
                    db.execute('INSERT OR IGNORE INTO meta VALUES(?,?)', (name, value))

    @contextmanager
    def db(self):
        safe(self.path)
        if not self.path.is_file():
            raise StoreUnavailable('users_store_missing')
        # mode=rw closes the exists/connect race without silently creating an empty DB.
        try:
            db = sqlite3.connect(self.path.as_uri() + ('?mode=ro' if self.read_only else '?mode=rw'), uri=True, timeout=15)
        except sqlite3.OperationalError as error:
            if not self.path.is_file():
                raise StoreUnavailable('users_store_missing') from error
            raise
        db.row_factory = sqlite3.Row
        if self.read_only:
            db.execute('PRAGMA query_only=ON')
        try:
            with db:
                yield db
        finally:
            db.close()

    def identity(self, db, site, email):
        email = str(email or '').strip()
        if not email or len(email) > 320 or '@' not in email:
            return None
        # Cross-site grouping requires an explicitly verified shared identity group.
        group = self.config['sites'][site].get('verified_identity_group') or ('site:' + site)
        lookup = hmac.new(self.key, canonical([group, email]).encode(), 'sha256').hexdigest()
        row = db.execute('SELECT customer_id FROM identities WHERE lookup=?', (lookup,)).fetchone()
        if row:
            return row[0]
        cid = 'c_' + uuid.uuid4().hex
        db.execute('INSERT INTO identities VALUES(?,?,?)', (lookup, cid, email))
        return cid

    def _normalize_orders(self, site, rows, period=None):
        """The same purpose-specific projection, with no database or identity writes."""
        normalized, keys = [], set()
        for raw in rows:
            if str(raw.get('site_id')) != site:
                raise ValueError('order_site_mismatch')
            paid = stamp(raw.get('paytime')).isoformat()
            if period is not None and not period[0] <= paid < period[1]:
                raise ValueError('order_time_mismatch')
            number, gid = str(raw.get('order_no') or ''), str(raw.get('gid') or '')
            if not number or len(number) > 160 or not gid.isdigit():
                raise ValueError('order_identity_invalid')
            key = 'admin:' + site + ':' + number
            if key in keys:
                # Duplicate source order rows need a verified line-item contract before ingestion.
                raise ValueError('duplicate_order')
            keys.add(key)
            if str(raw.get('pay_status')) not in ('0', '1', '2'):
                raise ValueError('unmapped_payment_status')
            if str(raw.get('status')) not in self.config['known_order_statuses']:
                raise ValueError('unmapped_order_status')
            valid = str(raw['pay_status']) == '1'
            if str(raw.get('status')) in self.config.get('excluded_order_statuses', []):
                valid = False
            test = self.config.get('verified_test_rules', {}).get(number)
            if test:
                if str(test['gid']) != gid or money(test['salesUsd']) != money(raw.get('amount_usd_format')):
                    raise ValueError('test_order_identity_mismatch')
                valid = False
            # Do not retain arbitrary source fields in this purpose-specific private projection.
            body = {k: raw.get(k) for k in ('id', 'order_no', 'email', 'uid', 'pay_status', 'status', 'status_format', 'currency_code', 'payback')}
            body.update(amount_usd=money(raw.get('amount_usd_format')), amount_rmb=money(raw.get('amount_rmb_format')),
                        source_refund_amount=money(raw.get('return_money')), test_order=bool(test))
            normalized.append((key, gid, paid, valid, body))
        return normalized, keys

    def replace_window(self, site, start, end, rows, capture, reason='window_sync'):
        site = str(site)
        if site not in self.config['sites'] or not stamp(start) < stamp(end):
            raise ValueError('window_scope')
        start, end, capture = stamp(start).isoformat(), stamp(end).isoformat(), stamp(capture).isoformat()
        normalized, keys = self._normalize_orders(site, rows, (start, end))
        job = 'j_' + digest([site, start, end])[:24]
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            rev = int(db.execute("SELECT value FROM meta WHERE key='revision'").fetchone()[0])
            previous = {r['order_key']: dict(r) for r in db.execute(
                'SELECT * FROM orders WHERE site=? AND paid_at>=? AND paid_at<?', (site, start, end))}
            changes, contacts = [], []
            for raw, order in zip(rows, normalized):
                key, gid, paid, valid, body = order
                cid = self.identity(db, site, body['email'])
                contacts.append((raw, order, cid))
                old = db.execute('SELECT * FROM orders WHERE order_key=?', (key,)).fetchone()
                if old and 'es_identity' in json.loads(old['body']):body['es_identity'] = json.loads(old['body'])['es_identity']
                encoded = canonical(body)
                values = (site, gid, cid, paid, int(valid), encoded)
                if old and tuple(old[k] for k in ('site', 'gid', 'customer_id', 'paid_at', 'valid', 'body')) == values:
                    continue
                if old:
                    changes.append(dict(old))
                db.execute('INSERT OR REPLACE INTO orders VALUES(?,?,?,?,?,?,?,?)', (key, *values, rev + 1))
            for key, old in previous.items():
                if key not in keys and old['valid']:
                    changes.append(old)
                    db.execute('UPDATE orders SET valid=0,revision=? WHERE order_key=?', (rev + 1, key))
            update_contacts(db, site, contacts, previous.keys() - keys)
            # Coverage itself is versioned even when membership is unchanged.
            payload = dict(captured_at=capture, source_rows=len(rows), identified_rows=sum(bool(self.identity(db, site, r[4].get('email'))) for r in normalized),
                           source_status_rule_sha256=self.config.get('source_status_rule_sha256'),
                           effective_rows=sum(r[3] for r in normalized), excluded_test_rows=sum(bool(r[4]['test_order']) for r in normalized),
                           status_counts={s: sum(str(r[4]['pay_status']) == s for r in normalized) for s in ('0', '1', '2')},
                           correction_coverage='complete_reenumeration_of_payment_window_only')
            db.execute('INSERT OR REPLACE INTO jobs VALUES(?,?,?,?,?,?,?)', (job, site, start, end, 'complete', canonical(payload), rev + 1))
            db.execute('INSERT INTO job_attempts(job_id,state,body) VALUES(?,?,?)', (job, 'complete', canonical(dict(site=site, start=start, end_exclusive=end, captured_at=capture))))
            db.execute('INSERT INTO revisions VALUES(?,?,?)', (rev + 1, reason, canonical(changes)))
            user_version_index.advance(db, rev, rev + 1, changes)
            db.execute("UPDATE meta SET value=? WHERE key='revision'", (str(rev + 1),))
        return dict(job_id=job, state='complete', data_version=str(rev + 1), **payload)

    def correct_orders(self, site, requested, rows, capture):
        """Correct selected existing orders; absent IDs never erase other facts.

        This is not payment-window enumeration and cannot establish coverage.
        Customer reassignment requires a separate verified migration contract.
        """
        site = str(site)
        if (site not in self.config['sites'] or not isinstance(requested, dict) or not 1 <= len(requested) <= 400
                or any(not isinstance(ident, str) or not ident.isascii() or not ident.isdigit()
                       or len(ident) > 32 or int(ident) <= 0 or str(int(ident)) != ident
                       or not isinstance(key, str) or not key.startswith('admin:' + site + ':')
                       or not 0 < len(key) - len('admin:' + site + ':') <= 160
                       for ident, key in requested.items())
                or len(set(requested.values())) != len(requested)):
            raise ValueError('targeted_scope')
        if not isinstance(rows, list) or len(rows) > len(requested):
            raise ValueError('targeted_rows')
        capture_at = stamp(capture)
        capture = capture_at.isoformat()
        normalized, _ = self._normalize_orders(site, rows)
        returned = {}
        for raw, row in zip(rows, normalized):
            if stamp(row[2]) > capture_at:
                raise ValueError('targeted_order_time_after_capture')
            ident = str(row[4].get('id') or '')
            if ident not in requested or requested[ident] != row[0]:
                raise ValueError('targeted_order_identity_mismatch')
            if ident in returned:
                raise ValueError('targeted_duplicate_source_id')
            returned[ident] = (raw, row)
        job = 't_' + digest([site, sorted(requested.items())])[:24]
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            rev = int(db.execute("SELECT value FROM meta WHERE key='revision'").fetchone()[0])
            previous = {}
            for ident, key in requested.items():
                old = db.execute('SELECT * FROM orders WHERE order_key=?', (key,)).fetchone()
                if old is None or old['site'] != site or str(json.loads(old['body']).get('id') or '') != ident:
                    raise ValueError('targeted_existing_order_required')
                previous[ident] = dict(old)
            updates, changes, contacts = [], [], []
            for ident, (raw, order) in returned.items():
                key, gid, paid, valid, body = order
                old = previous[ident]
                if str(body.get('email') or '').strip() != str(json.loads(old['body']).get('email') or '').strip():
                    raise ValueError('targeted_customer_identity_mismatch')
                if 'es_identity' in json.loads(old['body']):body['es_identity'] = json.loads(old['body'])['es_identity']
                contacts.append((raw, order, old['customer_id']))
                values = (site, gid, old['customer_id'], paid, int(valid), canonical(body))
                if tuple(old[k] for k in ('site', 'gid', 'customer_id', 'paid_at', 'valid', 'body')) != values:
                    changes.append(old)
                    updates.append((key, *values, rev + 1))
            update_contacts(db, site, contacts)
            if updates:
                db.executemany('INSERT OR REPLACE INTO orders VALUES(?,?,?,?,?,?,?,?)', updates)
                rev += 1
                db.execute('INSERT INTO revisions VALUES(?,?,?)', (rev, 'targeted_order_correction', canonical(changes)))
                user_version_index.advance(db, rev - 1, rev, changes)
                db.execute("UPDATE meta SET value=? WHERE key='revision'", (str(rev),))
            missing = len(requested) - len(returned)
            payload = dict(mode='targeted', captured_at=capture, requested_rows=len(requested),
                           returned_rows=len(returned), missing_rows=missing, changed_rows=len(updates),
                           data_version=str(rev), correction_coverage='selected_existing_orders_only',
                           source_status_rule_sha256=self.config.get('source_status_rule_sha256'))
            state = 'partial' if missing else 'complete'
            db.execute('INSERT INTO job_attempts(job_id,state,body) VALUES(?,?,?)', (job, state, canonical(payload)))
        return dict(job_id=job, state=state, **payload)

    def enrich_order_identities(self, start, end, identities, source_version):
        """Attach exact-order evidence; never merge customers or alter financial facts."""
        start, end = stamp(start).isoformat(), stamp(end).isoformat()
        if (not start < end or not isinstance(identities, dict)
                or not isinstance(source_version,str) or not re.fullmatch('[a-f0-9]{64}',source_version)):
            raise ValueError('order_identity_evidence_contract')
        for key, value in identities.items():
            if (not isinstance(key,str) or not re.fullmatch('[a-f0-9]{64}',key) or not isinstance(value,dict)
                    or set(value)!={'buyer_id','uid','status'} or value['status'] not in ('verified','unknown','conflict')):
                raise ValueError('order_identity_evidence_contract')
            for field in ('buyer_id','uid'):
                item=value[field]
                if item is not None and (not isinstance(item,str) or not 0<len(item)<=160 or item=='0' or any(ord(c)<32 for c in item)):
                    raise ValueError('order_identity_evidence_contract')
            if (value['status']=='verified') != (value['buyer_id'] is not None):raise ValueError('order_identity_evidence_contract')
        counts=dict(matched_rows=0,changed_rows=0,ambiguous_rows=0,conflict_rows=0,unknown_rows=0)
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            rev=int(db.execute("SELECT value FROM meta WHERE key='revision'").fetchone()[0])
            rows=[dict(r) for r in db.execute('SELECT * FROM orders WHERE paid_at>=? AND paid_at<?',(start,end))]
            keyed={}
            for row in rows:
                number=json.loads(row['body']).get('order_no')
                if number:keyed.setdefault(hashlib.sha256(number.encode()).hexdigest(),[]).append(row)
            changes=[]
            for key, group in keyed.items():
                incoming=identities.get(key)
                if incoming is None:counts['unknown_rows']+=len(group);continue
                if len(group)!=1:counts['ambiguous_rows']+=len(group);continue
                row=group[0]
                if row['site'] not in self.config['sites']:counts['ambiguous_rows']+=1;continue
                counts['matched_rows']+=1
                body=json.loads(row['body']);old=body.get('es_identity',{})
                if incoming['status']=='unknown':counts['unknown_rows']+=1;continue
                if old.get('status')=='conflict':counts['conflict_rows']+=1;continue
                conflict=(incoming['status']=='conflict' or old.get('buyer_id') and old['buyer_id']!=incoming['buyer_id'])
                if conflict:
                    counts['conflict_rows']+=1
                    evidence=dict(old,status='conflict',candidate_buyer_id=incoming['buyer_id'],conflict_source_version=source_version)
                else:
                    evidence=dict(incoming,source_version=source_version,join='unique_existing_order_site')
                    if all(old.get(k)==incoming[k] for k in incoming):continue
                body['es_identity']=evidence;changes.append(row)
                db.execute('UPDATE orders SET body=?,revision=? WHERE order_key=?',(canonical(body),rev+1,row['order_key']))
            if changes:
                db.execute('INSERT INTO revisions VALUES(?,?,?)',(rev+1,'es_order_identity_evidence',canonical(changes)))
                user_version_index.advance(db,rev,rev+1,changes)
                rev+=1;db.execute("UPDATE meta SET value=? WHERE key='revision'",(str(rev),))
            counts['changed_rows']=len(changes)
        return dict(counts,data_version=str(rev),customer_keys_changed=False)

    def failed_window(self, site, start, end, error):
        # Failed attempts never erase a previously complete coverage record.
        job = 'j_' + digest([str(site), stamp(start).isoformat(), stamp(end).isoformat()])[:24]
        with self.db() as db:
            from datetime import datetime
            from user_contract import TZ
            db.execute('INSERT INTO job_attempts(job_id,state,body) VALUES(?,?,?)',
                       (job, 'failed', canonical(dict(site=str(site), start=start, end_exclusive=end, error=error, at=datetime.now(TZ).isoformat()))))
            db.execute('INSERT OR IGNORE INTO jobs VALUES(?,?,?,?,?,?,?)',
                       (job, str(site), stamp(start).isoformat(), stamp(end).isoformat(), 'failed', canonical({'error': error}), None))
        return job

    def read(self, analytics=False, start=None, end=None):
        if (start is None) != (end is None) or start is not None and (not analytics or not stamp(start) < stamp(end)):
            raise ValueError('analytics_period_required')
        with self.db() as db:
            db.execute('BEGIN')
            revision = db.execute("SELECT value FROM meta WHERE key='revision'").fetchone()[0]
            orders = []
            where = ' WHERE valid=1' if analytics else ''
            if start is not None:
                where += ' AND paid_at>=? AND paid_at<?'
            for row in db.execute('SELECT * FROM orders' + where + ' ORDER BY paid_at,order_key', (stamp(start).isoformat(),stamp(end).isoformat()) if start is not None else ()):
                row = dict(row)
                if analytics:
                    row = self.analytics_row_v1(row)
                orders.append(row)
            jobs = [dict(r) for r in db.execute('SELECT * FROM jobs')]
        return revision, orders, jobs

    @staticmethod
    def analytics_row_v1(row):
        """Versioned projection also used by persisted v1 replay inputs."""
        row = dict(row)
        body = json.loads(row['body'])
        row['source_id'] = str(body.get('id') or '')
        row['body'] = canonical({'amount_usd': body.get('amount_usd'), 'order_no_hash': hashlib.sha256(str(body.get('order_no') or '').encode()).hexdigest()})
        return row

    @staticmethod
    def bounded_tail_available(db, target, current):
        if current - target > BOUNDED_TAIL_REVISIONS:
            return False
        remaining = BOUNDED_TAIL_BYTES
        expected = target + 1
        for revision, size in db.execute(
                'SELECT id,length(CAST(body AS BLOB)) FROM revisions WHERE id>? AND id<=? ORDER BY id',
                (target, current)):
            if revision != expected or size is None:
                raise StoreUnavailable('users_revision_history_incomplete')
            remaining -= size
            if remaining < 0:
                return False
            expected += 1
        if expected != current + 1:
            raise StoreUnavailable('users_revision_history_incomplete')
        return True

    def read_at(self, version, start=None, end=None, *, bounded_only=False):
        """Replay a fixed revision, using the date index whenever a period is supplied."""
        if not isinstance(version, str) or not version.isdecimal() or str(int(version)) != version or (start is None) != (end is None):
            raise ValueError('snapshot_replay_version')
        if bounded_only and start is None:
            raise ValueError('analytics_period_required')
        target = int(version)
        if start is not None:
            start, end = stamp(start).isoformat(), stamp(end).isoformat()
            if not start < end:
                raise ValueError('analytics_period_required')
        result = {}
        def include(raw):
            if raw['revision'] <= target:
                old = result.get(raw['order_key'])
                if old is None or raw['revision'] > old['revision']:
                    result[raw['order_key']] = self.analytics_row_v1(raw)
        with self.db() as db:
            db.execute('BEGIN')
            current = int(db.execute("SELECT value FROM meta WHERE key='revision'").fetchone()[0])
            if target > current:
                raise ValueError('snapshot_replay_future_version')
            if target == current and start is not None:
                return [self.analytics_row_v1(row) for row in db.execute(
                    'SELECT * FROM orders WHERE paid_at>=? AND paid_at<? AND valid=1 ORDER BY paid_at,order_key',
                    (start,end))]
            if self.config.get('revision_range_index') is True and user_version_index.ready(db, current):
                return sorted((self.analytics_row_v1(row) for row in user_version_index.read(db, target, start=start, end=end)
                               if row['valid']), key=lambda row: (row['paid_at'], row['order_key']))
            order_query = 'SELECT * FROM orders WHERE revision<=?'
            order_args = (target,)
            if bounded_only and not self.bounded_tail_available(db, target, current):
                return None
            if start is not None:
                order_query = ('SELECT * FROM orders INDEXED BY purchase_time '
                               'WHERE revision<=? AND paid_at>=? AND paid_at<? AND valid=1')
                order_args = (target, start, end)
            for row in db.execute(order_query, order_args):
                include(dict(row))
            for row in db.execute('SELECT body FROM revisions WHERE id>? AND id<=? ORDER BY id', (target,current)):
                for old in json.loads(row[0]):
                    include(old)
        if start is not None:
            start, end = stamp(start).isoformat(), stamp(end).isoformat()
            if not start < end:
                raise ValueError('analytics_period_required')
        return sorted((r for r in result.values() if r['valid'] and (start is None or start <= r['paid_at'] < end)),
                      key=lambda r: (r['paid_at'], r['order_key']))

    @staticmethod
    def decorate_private_v1(private, orders, query, config, global_allowed):
        """Keep the v1 record fields stable for old recipes."""
        if global_allowed:
            by_customer = {}
            cutoff = stamp(query['as_of'])
            for row in orders:
                cid = row['customer_id']
                if cid and cid in private['records'] and row['site'] in config['sites'] and stamp(row['paid_at']) < cutoff and row['valid']:
                    by_customer.setdefault(cid, []).append(row)
            for cid, record in private['records'].items():
                whole = by_customer.get(cid, [])
                record.update(global_earliest_observed_at=min((r['paid_at'] for r in whole), default=None),
                              global_last_paid_at=max((r['paid_at'] for r in whole), default=None))
        private['scope_projects'] = config['projects']
        return private

    def replay_snapshot_v1(self, query, public, recipe):
        """The v1 algorithm and record layout remain readable when future versions are added."""
        if (set(recipe) != {'contract', 'query', 'data_version', 'config', 'jobs', 'global_allowed', 'private_sha256'}
                or recipe['query'] != query or recipe['data_version'] != public['data_version']
                or recipe['config']['scope_version'] != public['scope_version']
                or recipe['config']['identity_version'] != public['identity_version']
                or type(recipe['global_allowed']) is not bool or recipe['global_allowed'] != public.get('requires_global_scope', False)):
            raise ValueError('snapshot_replay_contract')
        from user_replay_v1 import analyze
        cohort = query.get('state_basis') == 'period_cohort'
        rows = self.read_at(recipe['data_version'], **dict(start=query['start'], end=query['end_exclusive']) if cohort else {})
        _, private = analyze(rows, recipe['jobs'], query, recipe['config'])
        self.decorate_private_v1(private, rows, query, recipe['config'], recipe['global_allowed'])
        private.pop('events', None)
        if digest(private) != recipe['private_sha256']:
            raise ValueError('snapshot_replay_integrity')
        return private

    def revision(self):
        with self.db() as db:
            return db.execute("SELECT value FROM meta WHERE key='revision'").fetchone()[0]

    def publication_inputs(self):
        """Pin the order revision and its source coverage in one read transaction."""
        with self.db() as db:
            db.execute('BEGIN')
            revision = db.execute("SELECT value FROM meta WHERE key='revision'").fetchone()[0]
            jobs = [dict(row) for row in db.execute('SELECT * FROM jobs')]
        return revision, jobs

    @staticmethod
    def source_evidence(jobs):
        receipts = [json.loads(job['body']) for job in jobs]
        return dict(captured_at=max((row.get('captured_at', '') for row in receipts), default=None),
                    source_status_rule_versions=sorted({row['source_status_rule_sha256'] for row in receipts
                                                        if row.get('source_status_rule_sha256')}))

    def history_config(self, config, jobs):
        from user_lifecycle import covered

        path = self.root / 'history-origin.json'
        if not path.is_file():
            return config
        safe(path)
        proof = json.loads(path.read_text('utf-8'))
        inventory = self.root / 'history-full-inventory.json'
        safe(inventory)
        if (proof.get('contract') != 'fs-users-available-source-history-v1'
                or proof.get('sites') != sorted(config['sites'])
                or proof.get('inventory_sha256') != digest(json.loads(inventory.read_text('utf-8')))
                or not covered(jobs, list(config['sites']), stamp(proof['start']), stamp(proof['end_exclusive']))):
            raise ValueError('history_completion_proof_mismatch')
        return dict(config, available_history_origin=proof['start'])

    def history_context(self, config, jobs):
        from user_lifecycle import covered

        result = dict(backfill_target_start=config.get('history_backfill_start'))
        progress = self.root / 'history-backfill.json'
        if progress.is_file():
            receipt = json.loads(progress.read_text('utf-8'))
            result['backfill'] = {key: receipt[key] for key in (
                'status', 'start', 'end_exclusive', 'target_start', 'target_end_exclusive',
                'completed_windows', 'source_rows', 'at') if key in receipt}
        path = self.root / 'history-coverage.json'
        if not path.is_file():
            return result
        bounded = json.loads(path.read_text('utf-8'))
        inventory_file = bounded.get('inventory_file', 'history-full-inventory.json')
        if inventory_file != 'history-full-inventory.json' and not re.fullmatch(r'history-inventory-[a-f0-9]{64}\.json', inventory_file):
            raise ValueError('bounded_history_inventory_path')
        inventory = self.root / inventory_file
        safe(inventory)
        if (bounded.get('contract') != 'fs-users-bounded-history-v1'
                or bounded.get('sites') != sorted(config['sites'])
                or stamp(bounded['start']) < stamp(config['history_backfill_start'])
                or bounded.get('inventory_sha256') != digest(json.loads(inventory.read_text('utf-8')))
                or not covered(jobs, list(config['sites']), stamp(bounded['start']), stamp(bounded['end_exclusive']))):
            raise ValueError('bounded_history_proof_mismatch')
        result['history_window'] = dict(start=bounded['start'], end_exclusive=bounded['end_exclusive'],
                                        complete=True, earlier_history_included=False)
        return result

    def coverage(self):
        with self.db() as db:
            return [dict(r) for r in db.execute('SELECT * FROM jobs')]

    def job_health(self):
        with self.db() as db:
            latest = db.execute('SELECT job_id,state,body FROM job_attempts ORDER BY id DESC LIMIT 1').fetchone()
            failures = db.execute("SELECT count(*) FROM job_attempts WHERE state='failed'").fetchone()[0]
        result = dict(failed_attempts=failures, latest_attempt=dict(latest) if latest else None)
        path = self.root / 'targeted-refresh.json'
        if path.exists() or path.is_symlink():
            try:
                safe(path)
                fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
                with os.fdopen(fd, 'rb') as source:
                    info = os.fstat(source.fileno())
                    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                            or info.st_nlink != 1 or info.st_mode & 0o077 or info.st_size > 65536):
                        raise ValueError('targeted_refresh_permissions')
                    raw = source.read(65537)
                if len(raw) > 65536:
                    raise ValueError('targeted_refresh_size')
                value = json.loads(raw)
                if not isinstance(value, dict) or value.get('contract') != 'fs-users-targeted-refresh-v1':
                    raise ValueError('targeted_refresh_contract')
                if 'cursors' in value:
                    _validate_targeted_cursors(value['cursors'], self.config['sites'])
                if 'latest_attempts' in value:
                    attempts = value['latest_attempts']
                    if not isinstance(attempts, dict) or set(attempts) - set(self.config['sites']):
                        raise ValueError('targeted_refresh_sites')
                    sites = {site: _public_targeted_attempt(attempts[site]) if site in attempts else dict(status='deferred')
                             for site in self.config['sites']}
                    ranks = dict(complete=0, deferred=1, partial=2, failed=3)
                    public = dict(status=max((attempt['status'] for attempt in sites.values()), key=ranks.get), sites=sites)
                else:
                    public = _public_targeted_attempt(value['latest_attempt'])
                result['targeted_reconciliation'] = public
            except (OSError, ValueError, KeyError, TypeError):
                result['targeted_reconciliation'] = dict(status='failed', error='targeted_refresh_metadata_invalid')
        return result

    def remap_projects(self, config):
        if any(config[k] != self.config[k] for k in ('sites', 'identity_version')) or config['scope_version'] == self.config['scope_version']:
            raise ValueError('explicit_identity_migration_required')
        fields = ('sites', 'identity_version', 'scope_version', 'projects')
        before = digest({k: self.config[k] for k in fields})
        after = digest({k: config[k] for k in fields})
        with self.db() as db:
            if db.execute("SELECT value FROM meta WHERE key='mapping_fingerprint'").fetchone()[0] != before:
                raise ValueError('mapping_revision_conflict')
            rev = int(db.execute("SELECT value FROM meta WHERE key='revision'").fetchone()[0]) + 1
            db.execute("UPDATE meta SET value=? WHERE key='mapping_fingerprint'", (after,))
            db.execute('INSERT INTO revisions VALUES(?,?,?)', (rev, 'verified_project_mapping_revision', '[]'))
            user_version_index.advance(db, rev - 1, rev, [])
            db.execute("UPDATE meta SET value=? WHERE key='revision'", (str(rev),))
        self.config = config
        return dict(data_version=str(rev), before=before, after=after, identities_preserved=True)

    def orders_at(self, version, customer_id):
        version = int(version)
        with self.db() as db:
            db.execute('BEGIN')
            current = int(db.execute("SELECT value FROM meta WHERE key='revision'").fetchone()[0])
            if version > current or version < 0:
                raise ValueError('snapshot_replay_future_version')
            if self.config.get('revision_range_index') is True and user_version_index.ready(db, current):
                return sorted(user_version_index.read(db, version, customer_id=customer_id),
                              key=lambda row: (row['paid_at'], row['order_key']))
            candidates = [dict(r) for r in db.execute('SELECT * FROM orders WHERE customer_id=? AND revision<=?', (customer_id, version))]
            for row in db.execute('SELECT body FROM revisions WHERE id>?', (version,)):
                candidates.extend(r for r in json.loads(row[0]) if r['customer_id'] == customer_id and r['revision'] <= version)
        result = {}
        for row in candidates:
            if row['order_key'] not in result or row['revision'] > result[row['order_key']]['revision']:
                result[row['order_key']] = row
        return sorted(result.values(), key=lambda r: (r['paid_at'], r['order_key']))

    def email(self, customer_id):
        with self.db() as db:
            row = db.execute('SELECT email FROM identities WHERE customer_id=? LIMIT 1', (customer_id,)).fetchone()
        if not row:
            raise LookupError('customer_missing')
        return row[0]

    def emails(self, customer_ids):
        result = {}
        with self.db() as db:
            for offset in range(0, len(customer_ids), 200):
                batch = customer_ids[offset:offset + 200]
                placeholders = ','.join('?' for _ in batch)
                result.update(db.execute('SELECT customer_id, email FROM identities WHERE customer_id IN (' +
                                         placeholders + ')', batch))
        if len(result) != len(customer_ids):
            raise LookupError('customer_missing')
        return result

    def find_email(self, email, sites):
        # Reuse the identity key without creating an identity for a search miss.
        lookups = [hmac.new(self.key, canonical([self.config['sites'][site].get('verified_identity_group') or ('site:' + site), email]).encode(), 'sha256').hexdigest() for site in sites]
        with self.db() as db:
            return {row[0] for lookup in lookups for row in db.execute('SELECT customer_id FROM identities WHERE lookup=?', (lookup,))}

    def backup(self, destination):
        destination = Path(destination)
        safe(destination)
        if destination.exists():
            raise FileExistsError('backup_already_exists')
        fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        with self.db() as source:
            target = sqlite3.connect(destination)
            try:
                source.backup(target)
                if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                    raise ValueError('backup_integrity')
                revision = target.execute("SELECT value FROM meta WHERE key='revision'").fetchone()[0]
            finally:
                target.close()
        return dict(path=destination.name, revision=revision)

    def cached_v4_snapshot(self, key):
        with self.db() as db:
            row = db.execute("SELECT value FROM meta WHERE key='v4_query_cache'").fetchone()
        return dict(json.loads(row[0])).get(key) if row else None

    def remember_v4_snapshot(self, key, ident):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT value FROM meta WHERE key='v4_query_cache'").fetchone()
            items = dict(json.loads(row[0])) if row else {}
            items.pop(key, None)
            items[key] = ident
            db.execute("INSERT OR REPLACE INTO meta VALUES ('v4_query_cache',?)",
                       (canonical(list(items.items())[-64:]),))

    def v4_archive(self, slot, key, *, check_only=False):
        path = self.root / 'v4-cache' / (slot + '.json.gz')
        safe(path)
        try:
            with gzip.open(path, 'rb') as stream:
                if stream.readline(66) != key.encode('ascii') + b'\n':
                    return None
                if check_only:
                    return True
                raw = stream.read(V4_ARCHIVE_RAW_LIMIT + 1)
            if len(raw) <= V4_ARCHIVE_RAW_LIMIT:
                value = json.loads(raw)
                parts = 3 if slot.startswith('warm-') else 2
                if isinstance(value, list) and len(value) == parts and all(isinstance(part, dict) for part in value):
                    return value
            return None
        except (OSError, EOFError, ValueError, GzipError):
            return None  # Rebuild an absent or incomplete derived archive.

    def v4_size_limited(self, slot, key, max_bytes):
        with self.db() as db:
            row = db.execute('SELECT value FROM meta WHERE key=?', ('v4_size_limit:' + slot,)).fetchone()
        return row is not None and row[0] == canonical([key, V4_ARCHIVE_RAW_LIMIT, max_bytes])

    def write_v4_archive(self, slot, key, value, *, max_bytes):
        path = self.root / 'v4-cache' / (slot + '.json.gz')
        safe(path)
        raw = canonical(value).encode()
        compressed = (gzip.compress(key.encode('ascii') + b'\n' + raw, compresslevel=3, mtime=0)
                      if len(raw) <= V4_ARCHIVE_RAW_LIMIT else None)
        if compressed is None or len(compressed) > max_bytes:
            if slot.startswith('warm-'):
                with self.db() as db:
                    db.execute('INSERT OR REPLACE INTO meta VALUES(?,?)',
                               ('v4_size_limit:' + slot, canonical([key, V4_ARCHIVE_RAW_LIMIT, max_bytes])))
            return False
        path.parent.mkdir(mode=0o700, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(compressed)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        return True

    def save_snapshot(self, query, public, members):
        ident = 'us_' + digest({'query': query, 'data': public})[:32]
        evidence = 'ua_' + ident[3:]
        public = dict(public, snapshot_id=ident, evidence_id=evidence)
        member_id = digest(members)
        reference = canonical(dict(member_ref=member_id, **({'member_kind':'recipe-v1'} if members.get('contract') == 'fs-users-private-replay-v1' else {})))
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            old = db.execute('SELECT query,body,members FROM snapshots WHERE id=?', (ident,)).fetchone()
            if old is not None and tuple(old[:2]) == (canonical(query), canonical(public)) and old[2] not in (reference, canonical(members)):
                previous = self._snapshot_members(db, old[2])
                incoming_recipe = members.get('contract') == 'fs-users-private-replay-v1'
                previous_recipe = previous.get('contract') == 'fs-users-private-replay-v1'
                if incoming_recipe or previous_recipe:
                    before = previous['private_sha256'] if previous_recipe else digest({k: v for k, v in previous.items() if k != 'events'})
                    after = members['private_sha256'] if incoming_recipe else digest({k: v for k, v in members.items() if k != 'events'})
                    if before == after:
                        return public  # Same immutable public ID keeps its original reference during rollout/rollback.
                raise ValueError('snapshot_integrity')
            db.execute('INSERT OR IGNORE INTO snapshot_members VALUES(?,?)', (member_id, canonical(members)))
            db.execute('INSERT OR IGNORE INTO snapshots VALUES(?,?,?,?)',
                       (ident, canonical(query), canonical(public), reference))
            row = db.execute('SELECT query,body,members FROM snapshots WHERE id=?', (ident,)).fetchone()
            if tuple(row[:2]) != (canonical(query), canonical(public)) or row[2] not in (reference, canonical(members)):
                raise ValueError('snapshot_integrity')
        return public

    @staticmethod
    def _snapshot_members(db, encoded):
        members = json.loads(encoded)
        if set(members) == {'member_ref'} or set(members) == {'member_ref','member_kind'} and members['member_kind'] == 'recipe-v1':
            record = db.execute('SELECT body FROM snapshot_members WHERE id=?', (members['member_ref'],)).fetchone()
            if not record:
                raise ValueError('snapshot_members_integrity')
            value = json.loads(record[0])
            if digest(value) != members['member_ref']:
                raise ValueError('snapshot_members_integrity')
            return value
        return members

    def snapshot_token(self, ident):
        """Validate the small recipe before a private-cache hit; legacy lists are not cached."""
        with self.db() as db:
            row = db.execute('SELECT CASE WHEN length(CAST(members AS BLOB))<=256 THEN members ELSE NULL END FROM snapshots WHERE id=?', (ident,)).fetchone()
            if not row:
                raise LookupError('snapshot_missing')
            if row[0] is None:
                return None  # Never decode a large legacy inline list just to decide cacheability.
            reference = json.loads(row[0])
            if reference.get('member_kind') != 'recipe-v1':
                return None
            recipe = self._snapshot_members(db, row[0])
            if recipe.get('contract') != 'fs-users-private-replay-v1':
                raise ValueError('snapshot_replay_contract')
            return digest(reference)

    def snapshot_public(self, ident):
        if not isinstance(ident, str) or len(ident) != 35 or not ident.startswith('us_') or any(c not in '0123456789abcdef' for c in ident[3:]):
            raise LookupError('snapshot_missing')
        with self.db() as db:
            row = db.execute('SELECT query,body FROM snapshots WHERE id=?', (ident,)).fetchone()
        if not row:
            raise LookupError('snapshot_missing')
        public, query = json.loads(row['body']), json.loads(row['query'])
        core = {k: v for k, v in public.items() if k not in ('snapshot_id', 'evidence_id')}
        if ident != 'us_' + digest({'query': query, 'data': core})[:32]:
            raise ValueError('snapshot_integrity')
        return query, public

    def snapshot(self, ident):
        query, public = self.snapshot_public(ident)
        with self.db() as db:
            row = db.execute('SELECT members FROM snapshots WHERE id=?', (ident,)).fetchone()
        if not row:
            raise LookupError('snapshot_missing')
        with self.db() as db:
            members = self._snapshot_members(db, row['members'])
        if members.get('contract') == 'fs-users-private-replay-v1':
            members = self.replay_snapshot_v1(query, public, members)
        return query, public, members
