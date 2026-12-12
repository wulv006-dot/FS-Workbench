"""SQLite state machine for maintenance coupon entries and reservations."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from heapq import nsmallest
from itertools import islice
import json
import re
import sqlite3

from maintenance_review import REVIEW_ACTOR, canonical, coupon_time, digest


SHANGHAI = timezone(timedelta(hours=8))
AWAITING = ('confirmed', 'auto_confirmed', 'deferred')
MANUAL_RULE = 'manual_coupon'
MANUAL_WAITING = 'manual_confirmed'
MANUAL_DAILY_QUOTA = 20
CLAIMABLE = AWAITING + (MANUAL_WAITING,)
REVOCABLE = ('reviewing', 'needs_decision', 'ready') + CLAIMABLE
RESERVED = ('dispatching', 'issued', 'pending_register', 'unknown')
IN_FLIGHT = ('dispatching', 'pending_register', 'unknown')
DISPATCHED_PENDING = "state='pending_register' AND length(batch)>0 AND length(job_id)>0 AND length(dispatch_at)>0"
ALLOWED = {
    'reviewing': {'reviewing', 'ready', 'auto_confirmed', 'held', 'void', 'needs_decision', 'skipped'},
    'needs_decision': {'ready', 'removed', 'void'},
    'ready': {'confirmed', 'removed', 'expired', 'auto_confirmed', 'void'},
    **{state: {'dispatching', 'deferred', 'recheck_failed', 'void', 'held', 'skipped', 'needs_decision'}
       for state in AWAITING},
    MANUAL_WAITING: {'dispatching', 'limited', 'recheck_failed', 'void'},
    'dispatching': {'dispatching', 'issued', 'pending_register', 'limited', 'rejected', 'unknown'},
    'pending_register': {'issued', 'limited', 'rejected', 'manually_closed', 'unknown'},
    'unknown': {'issued', 'limited', 'rejected', 'manually_closed', 'unknown'},
}
for terminal in ('held', 'removed', 'expired', 'void', 'recheck_failed', 'issued',
                 'limited', 'rejected', 'manually_closed', 'skipped'):
    ALLOWED[terminal] = frozenset()
ALLOWED = {state: frozenset(targets) for state, targets in ALLOWED.items()}

SCHEMA = '''
CREATE TABLE IF NOT EXISTS maintenance_rules (
    id TEXT PRIMARY KEY, version INTEGER NOT NULL, body TEXT NOT NULL, enabled_at TEXT
);
CREATE TABLE IF NOT EXISTS maintenance_auto_history (
    revision INTEGER PRIMARY KEY, rule_id TEXT NOT NULL, at TEXT NOT NULL,
    actor TEXT NOT NULL, enabled INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS maintenance_auto_asof ON maintenance_auto_history(rule_id,at,revision);
CREATE TABLE IF NOT EXISTS maintenance_entries (
    id TEXT PRIMARY KEY, event_id TEXT NOT NULL, customer_id TEXT NOT NULL, email TEXT NOT NULL,
    rule_id TEXT NOT NULL, rule_version INTEGER NOT NULL, rule_body TEXT NOT NULL, state TEXT NOT NULL,
    created_at TEXT NOT NULL, ready_at TEXT, deferred_day TEXT, dispatch_at TEXT, dispatch_day TEXT,
    batch TEXT UNIQUE, job_id TEXT, result TEXT, UNIQUE(customer_id,rule_id,event_id)
);
CREATE INDEX IF NOT EXISTS maintenance_customer_quota ON maintenance_entries(customer_id,dispatch_at,state);
CREATE INDEX IF NOT EXISTS maintenance_rule_quota ON maintenance_entries(rule_id,dispatch_day,state);
CREATE INDEX IF NOT EXISTS maintenance_entry_state ON maintenance_entries(state,created_at);
CREATE TABLE IF NOT EXISTS maintenance_dispatch_checks (
    entry_id TEXT PRIMARY KEY, retry_at TEXT, identity_checked_at TEXT, identity_reason TEXT
);
CREATE TABLE IF NOT EXISTS maintenance_reconcile_checks (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT, entry_id TEXT UNIQUE NOT NULL, retry_at TEXT
);
CREATE TABLE IF NOT EXISTS maintenance_review_retries (
    entry_id TEXT PRIMARY KEY, day TEXT NOT NULL, failures INTEGER NOT NULL,
    attempted_at TEXT NOT NULL, retry_at TEXT
);
CREATE TABLE IF NOT EXISTS maintenance_reviews (
    entry_id TEXT NOT NULL, digest TEXT NOT NULL, actor TEXT NOT NULL, at TEXT NOT NULL, result TEXT NOT NULL,
    PRIMARY KEY(entry_id,digest)
);
CREATE TABLE IF NOT EXISTS maintenance_transitions (
    entry_id TEXT NOT NULL, prior TEXT NOT NULL, next TEXT NOT NULL, actor TEXT NOT NULL, at TEXT NOT NULL,
    details TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS maintenance_transition_approval ON maintenance_transitions(entry_id,prior,next);
CREATE TABLE IF NOT EXISTS maintenance_mid_enrollments (
    experiment TEXT NOT NULL, customer_id TEXT NOT NULL, enrolled_at TEXT NOT NULL, band TEXT NOT NULL,
    stage TEXT NOT NULL, arm TEXT NOT NULL, entry_id TEXT UNIQUE,
    PRIMARY KEY(experiment,customer_id)
);
'''


def stamp(at):
    if at.utcoffset() is None:
        raise ValueError('maintenance_timezone_required')
    return at.astimezone(timezone.utc).isoformat(timespec='microseconds')


def within_reconcile_window(row, at):
    template = row['rule_body'].get('template') or {}
    mode = str(template.get('time_effect'))
    try:
        if mode == '1':
            end = coupon_time(template['end_time'])
        elif mode == '2' and int(template['days']) > 0:
            end = coupon_time(row['dispatch_at']) + timedelta(days=int(template['days']))
        else:
            return True
        return at <= end + timedelta(days=1)
    except (ValueError, KeyError, TypeError, OverflowError):
        # An unverified legacy expiry is insufficient evidence to stop recovery.
        return True


def marks(values):
    return ','.join('?' for _ in values)


def batch_for(customer, rule, event):
    return 'FCSM_' + digest([customer, rule, event])[:32].upper()


def entry_view(row):
    result = dict(row)
    for name in ('rule_body', 'result'):
        result[name] = json.loads(result[name]) if result[name] else None
    return result


def rule_view(row):
    if row is None:
        return None
    return dict(id=row['id'], version=row['version'], enabled_at=row['enabled_at'], **json.loads(row['body']))


def fetch_entry(db, ident):
    row = db.execute('SELECT * FROM maintenance_entries WHERE id=?', (ident,)).fetchone()
    return entry_view(row) if row else None


def fetch_rule(db, rule_id):
    return rule_view(db.execute('SELECT * FROM maintenance_rules WHERE id=?', (rule_id,)).fetchone())


def transition(db, row, state, actor, at, details=None, **fields):
    prior, ident = row['state'], row['id']
    if state not in ALLOWED[prior]:
        return False
    fields.update(state=state, result=canonical(details or {}))
    updated = db.execute(
        'UPDATE maintenance_entries SET ' + ','.join(name + '=?' for name in fields)
        + ' WHERE id=? AND state=?', (*fields.values(), ident, prior)).rowcount
    if updated:
        db.execute('INSERT INTO maintenance_transitions VALUES(?,?,?,?,?,?)',
                   (ident, prior, state, actor, stamp(at), fields['result']))
    return bool(updated)


def apply_review(db, row, result, at, actor):
    decision = result['decision']
    state = {'pass': 'ready', 'hold': 'held', 'skip': 'skipped', 'needs_decision': 'needs_decision'}.get(decision)
    if row['rule_body'].get('tier') == 'mid':
        if state == 'ready':
            state = 'auto_confirmed'
        elif state == 'needs_decision':
            state = 'held'
    day = None
    if decision == 'defer':
        state = 'reviewing' if row['state'] == 'reviewing' else 'deferred'
        day = at.astimezone(SHANGHAI).date().isoformat()
    if result.get('reasons'):
        result = dict(result, reason=result['reasons'][0])
    db.execute('INSERT OR IGNORE INTO maintenance_reviews VALUES(?,?,?,?,?)',
               (row['id'], result['digest'], actor, stamp(at), canonical(result)))
    return transition(db, row, state, actor, at, result,
                      ready_at=stamp(at) if state == 'ready' else None, deferred_day=day)


def enqueue_entry(db, event, customer, email, rule, at, *, state='reviewing'):
    ident = 'm_' + digest([customer, rule['id'], event])
    if not db.execute('SELECT 1 FROM maintenance_entries WHERE customer_id=? AND rule_id=? AND event_id=?',
                      (customer, rule['id'], event)).fetchone():
        db.execute('INSERT INTO maintenance_entries '
                   '(id,event_id,customer_id,email,rule_id,rule_version,rule_body,state,created_at) '
                   'VALUES(?,?,?,?,?,?,?,?,?)',
                   (ident, event, customer, email, rule['id'], rule['version'], canonical(rule), state, stamp(at)))
    return ident


def dispatch_check(db, ident):
    return db.execute('SELECT 1 FROM maintenance_dispatch_checks WHERE entry_id=?', (ident,)).fetchone()


def record_dispatch_identity(db, ident, at, reason=None):
    values = (stamp(at), reason, ident)
    if dispatch_check(db, ident):
        db.execute('UPDATE maintenance_dispatch_checks SET identity_checked_at=?,identity_reason=? WHERE entry_id=?',
                   values)
    else:
        db.execute('INSERT INTO maintenance_dispatch_checks(identity_checked_at,identity_reason,entry_id) VALUES(?,?,?)',
                   values)


def active_customer(db, customer, at, *, aliases=None):
    owners = aliases or (customer,)
    occupied = db.execute(
        f'SELECT id,batch,dispatch_at FROM maintenance_entries WHERE customer_id IN ({marks(owners)}) '
        f'AND state IN ({marks(RESERVED)}) '
        'AND dispatch_at>? ORDER BY dispatch_at,id',
        (*owners, *RESERVED, stamp(at - timedelta(days=30))))
    return [dict(row) for row in occupied]


def with_customer_snapshots(db, rows):
    """Keep original ledger IDs and read the current cohort body for their aliases."""
    aliases = None
    for row in rows:
        body = row['body']
        if body is None:
            if aliases is None:
                aliases = {}
                for (snapshot,) in db.execute('SELECT body FROM maintenance_customers WHERE body LIKE ?',
                                              ('%"identity_link"%',)):
                    for ident in json.loads(snapshot).get('identity_link', {}).get('source_customer_ids', ()):
                        aliases[ident] = snapshot
            body = aliases.get(row['customer_id'])
        if body is not None:
            yield dict(row, body=body)


def quota_used(db, rule_id, day):
    return db.execute(
        f'SELECT count(*) FROM maintenance_entries WHERE rule_id=? AND dispatch_day=? '
        f'AND state IN ({marks(RESERVED)})', (rule_id, day, *RESERVED)).fetchone()[0]


class Ledger:
    def __init__(self, connection):
        self.connection = connection
        self.on_result = None
        with self.db() as db:
            db.executescript(SCHEMA)
            if not any(col['name'] == 'retry_at' for col in db.execute('PRAGMA table_info(maintenance_reconcile_checks)')):
                db.execute('BEGIN IMMEDIATE')
                if not any(col['name'] == 'retry_at' for col in db.execute('PRAGMA table_info(maintenance_reconcile_checks)')):
                    db.execute('ALTER TABLE maintenance_reconcile_checks ADD COLUMN retry_at TEXT')

    @contextmanager
    def db(self, write=False):
        with self.connection() as db:
            db.row_factory = sqlite3.Row
            if write:
                db.execute('BEGIN IMMEDIATE')
            yield db

    def save_rule(self, ident, expected_version, body, actor, at):
        with self.db(write=True) as db:
            previous = fetch_rule(db, ident)
            version = previous['version'] if previous else 0
            if version != expected_version:
                raise ValueError('maintenance_rule_version_conflict')
            enabled_at = previous['enabled_at'] if previous and previous['enabled'] else None
            if body['enabled'] and not enabled_at:
                enabled_at = stamp(at)
            values = (version + 1, canonical(body), enabled_at, ident)
            if previous:
                db.execute('UPDATE maintenance_rules SET version=?,body=?,enabled_at=? WHERE id=?', values)
            else:
                db.execute('INSERT INTO maintenance_rules(version,body,enabled_at,id) VALUES(?,?,?,?)', values)
                db.execute('INSERT INTO maintenance_auto_history(rule_id,at,actor,enabled) VALUES(?,?,?,0)',
                           (ident, stamp(at), actor))
            if not body['enabled']:
                self.void(db, at, actor, rule_id=ident)
            saved = fetch_rule(db, ident)
            if (previous and previous.get('tier') == 'mid' and previous.get('template') and saved.get('template')
                    and dict(previous, version=saved['version'], template=dict(
                        previous['template'], max_reduce=saved['template']['max_reduce'])) == saved
                    and previous['template']['max_reduce'] != saved['template']['max_reduce']):
                # Only unreviewed entries can adopt the uncapped terms. Keep the original experiment and event.
                db.execute("UPDATE maintenance_entries SET rule_version=?,rule_body=? "
                           "WHERE rule_id=? AND rule_version=? AND state='reviewing' AND batch IS NULL",
                           (saved['version'], canonical(saved), ident, version))
            return saved

    def set_auto(self, ident, enabled, actor, at):
        with self.db(write=True) as db:
            at = at() if callable(at) else at
            rule = fetch_rule(db, ident)
            if rule and rule.get('tier') == 'mid':
                raise ValueError('maintenance_mid_rule')
            latest = db.execute('SELECT * FROM maintenance_auto_history WHERE rule_id=? '
                                'ORDER BY at DESC,revision DESC LIMIT 1', (ident,)).fetchone()
            if latest is None:
                raise LookupError('maintenance_rule_missing')
            if latest['at'] > stamp(at):
                raise ValueError('maintenance_auto_clock_regressed')
            if bool(latest['enabled']) == enabled:
                return latest['revision']
            return db.execute('INSERT INTO maintenance_auto_history(rule_id,at,actor,enabled) VALUES(?,?,?,?)',
                              (ident, stamp(at), actor, int(enabled))).lastrowid

    def rules(self):
        with self.db() as db:
            result = []
            for row in db.execute('SELECT * FROM maintenance_rules ORDER BY id'):
                rule = rule_view(row)
                history = db.execute('SELECT * FROM maintenance_auto_history WHERE rule_id=? '
                                     'ORDER BY at DESC,revision DESC LIMIT 1', (rule['id'],)).fetchone()
                rule.update(auto_enabled=bool(history['enabled']), auto_revision=history['revision'])
                result.append(rule)
            return sorted(result, key=lambda rule: (rule['priority'], rule['id']))

    def enqueue(self, event, customer, email, rule_id, at):
        with self.db(write=True) as db:
            rule = fetch_rule(db, rule_id)
            if not rule or not rule['enabled'] or not rule['template']:
                raise ValueError('maintenance_rule_cannot_enqueue')
            return enqueue_entry(db, event, customer, email, rule, at)

    def entry(self, ident):
        with self.db() as db:
            return fetch_entry(db, ident)

    def reviews(self, ident):
        with self.db() as db:
            return [json.loads(row['result']) for row in db.execute(
                'SELECT result FROM maintenance_reviews WHERE entry_id=? ORDER BY at', (ident,))]

    def queue_display(self, row, review):
        """Project decisions and recorded receipts without polling or updating a job."""
        decision = review or {}
        receipt = {}
        checked_at = None
        with self.db() as db:
            history = db.execute("SELECT actor,at,details FROM maintenance_transitions "
                                 "WHERE entry_id=? ORDER BY at,rowid", (row['id'],))
            for actor, at, raw in history:
                details = json.loads(raw)
                if details.get('decision'):
                    decision = details
                if details.get('bridge_state'):
                    receipt = dict(state=details['bridge_state'], at=at)
                    if actor == 'system-maintenance-reconcile':
                        checked_at = at
        state = row['state']
        if state == 'pending_register' and all(row.get(k) for k in ('batch', 'job_id', 'dispatch_at')):
            state = 'dispatched'
        if state == 'reviewing':
            state = 'review_again' if decision else 'first_review'
        day = row.get('deferred_day')
        next_day = (datetime.fromisoformat(day).date() + timedelta(days=1)).isoformat() if day and row['state'] in ('reviewing','deferred') else None
        return dict(state=state, decision=decision.get('decision'), reasons=decision.get('reasons') or
                    ([decision['reason']] if decision.get('reason') else []), review_day=next_day,
                    receipt=receipt, checked_at=checked_at)

    def review_queue(self, at, limit=25):
        day = at.astimezone(SHANGHAI).date().isoformat()
        with self.db() as db:
            rows = db.execute("""
                SELECT e.* FROM maintenance_entries e
                LEFT JOIN maintenance_review_retries r ON r.entry_id=e.id
                WHERE e.state='reviewing' AND (e.deferred_day IS NULL OR e.deferred_day<?)
                  AND (r.retry_at IS NULL OR r.retry_at<=?)
                  AND NOT EXISTS (SELECT 1 FROM maintenance_mid_enrollments m WHERE m.entry_id=e.id)
                ORDER BY COALESCE(r.attempted_at,e.created_at),e.created_at,e.id LIMIT ?
            """, (day, stamp(at), limit))
            return [entry_view(row) for row in rows]

    @staticmethod
    def _record_review_attempt(db, ident, at, failed):
        day = at.astimezone(SHANGHAI).date().isoformat()
        prior = db.execute('SELECT day,failures FROM maintenance_review_retries WHERE entry_id=?',
                           (ident,)).fetchone()
        failures = (prior['failures'] if prior and prior['day'] == day else 0) + int(failed)
        retry_at = stamp(at + timedelta(minutes=10 * 2**(failures - 1))) if failed and failures < 6 else None
        values = (day, failures, stamp(at), retry_at, ident)
        if prior:
            db.execute("UPDATE maintenance_review_retries SET day=?,failures=?,attempted_at=?,retry_at=? "
                       "WHERE entry_id=?", values)
        else:
            db.execute("INSERT INTO maintenance_review_retries(day,failures,attempted_at,retry_at,entry_id) "
                       "VALUES(?,?,?,?,?)", values)
        return failures

    def fail_review(self, ident, at, error_code):
        with self.db(write=True) as db:
            row = fetch_entry(db, ident)
            if not row or row['state'] != 'reviewing':
                return
            count = self._record_review_attempt(db, ident, at, failed=True)
            if count >= 6:
                result = dict(decision='needs_decision', reasons=['review_retry_exhausted'],
                              error_code=error_code, attempts=count)
                result['digest'] = digest([result, stamp(at)])
                apply_review(db, row, result, at, REVIEW_ACTOR)

    def defer_review_identity(self, ident, at, reason):
        with self.db(write=True) as db:
            details = dict(identity_reason=reason, identity_checked_at=stamp(at))
            updated = db.execute("UPDATE maintenance_entries SET result=? WHERE id=? AND state='reviewing'",
                                 (canonical(details), ident))
            if updated.rowcount:
                self._record_review_attempt(db, ident, at, failed=False)

    def commit_review(self, ident, result, checked_digest, at):
        with self.db(write=True) as db:
            row = fetch_entry(db, ident)
            if not row or row['state'] != 'reviewing':
                return False
            if callable(checked_digest):
                checked_digest = checked_digest(db, row)
            if result['digest'] != checked_digest:
                return False
            db.execute('DELETE FROM maintenance_review_retries WHERE entry_id=?', (ident,))
            return apply_review(db, row, result, at, REVIEW_ACTOR)

    def decide(self, ident, decision, actor, at):
        if decision not in ('confirmed', 'removed'):
            raise ValueError('maintenance_decision_invalid')
        with self.db(write=True) as db:
            row = fetch_entry(db, ident)
            return bool(row and row['state'] == 'ready' and transition(db, row, decision, actor, at))

    def expire(self, ident, at):
        with self.db(write=True) as db:
            row = fetch_entry(db, ident)
            if not row or row['state'] != 'ready':
                return False
            due = datetime.fromisoformat(row['ready_at']) + timedelta(hours=72)
            if at < due:
                return False
            switch = db.execute('SELECT * FROM maintenance_auto_history WHERE rule_id=? AND at<=? '
                                'ORDER BY at DESC,revision DESC LIMIT 1', (row['rule_id'], stamp(due))).fetchone()
            details = {'due_at': stamp(due)}
            state = 'expired'
            if switch and switch['enabled']:
                state = 'auto_confirmed'
                details.update(action='超时自动发放', revision=switch['revision'],
                               enabled_by=switch['actor'], enabled_at=switch['at'])
            return transition(db, row, state, 'system-maintenance-timeout', at, details)

    def void(self, db, at, actor, **where):
        if set(where) not in ({'rule_id'}, {'event_id'}, set()):
            raise ValueError('maintenance_void_filter')
        filters = ''.join(f' AND {field}=?' for field in where)
        rows = db.execute(f'SELECT * FROM maintenance_entries WHERE state IN ({marks(REVOCABLE)})' + filters,
                          (*REVOCABLE, *where.values())).fetchall()
        for row in rows:
            transition(db, row, 'void', actor, at, where)
        return len(rows)

    def stop_dispatch(self, at):
        actor = 'system-maintenance-rollback'
        with self.db(write=True) as db:
            for raw in db.execute('SELECT * FROM maintenance_rules').fetchall():
                body = json.loads(raw['body'])
                if body['enabled']:
                    body['enabled'] = False
                    db.execute('UPDATE maintenance_rules SET version=version+1,body=?,enabled_at=NULL WHERE id=?',
                               (canonical(body), raw['id']))
                last = db.execute('SELECT at,enabled FROM maintenance_auto_history WHERE rule_id=? '
                                  'ORDER BY at DESC,revision DESC LIMIT 1', (raw['id'],)).fetchone()
                if last and last['enabled']:
                    db.execute('INSERT INTO maintenance_auto_history(rule_id,at,actor,enabled) VALUES(?,?,?,0)',
                               (raw['id'], max(last['at'], stamp(at)), actor))
            self.void(db, at, actor)

    def active_customer(self, customer, at):
        with self.db() as db:
            return active_customer(db, customer, at)

    def claim(self, ident, at, recheck=None, *, validate=None):
        """Recheck local facts under the claim lock and validate at the recorded dispatch time."""
        actor = 'system-maintenance-dispatch'
        with self.db(write=True) as db:
            row = fetch_entry(db, ident)
            if not row or row['state'] not in CLAIMABLE:
                return None
            manual = row['state'] == MANUAL_WAITING
            snapshot = row['rule_body']
            if manual:
                actor = snapshot['manual_actor']
            rule = fetch_rule(db, snapshot['approved_rule_id'] if manual else row['rule_id'])
            reason = recheck(db, row) if recheck is not None else None
            if not rule or not rule['enabled'] or rule['version'] != row['rule_version']:
                reason = 'rule_changed'
            at = at() if callable(at) else at
            day = at.astimezone(SHANGHAI).date().isoformat()
            if row['deferred_day'] and row['deferred_day'] >= day:
                return None
            if not reason and validate is not None:
                reason = validate(row, at)
            if isinstance(reason, dict):
                if manual:
                    transition(db, row, 'recheck_failed', actor, at, dict(reason, reason=reason['reasons'][0]))
                else:
                    apply_review(db, row, reason, at, actor)
                return None
            if reason:
                transition(db, row, 'recheck_failed', actor, at, {'reason': reason})
                return None
            occupied = quota_used(db, row['rule_id'], day)
            if occupied >= (MANUAL_DAILY_QUOTA if manual else rule['daily_quota']):
                if manual:
                    transition(db, row, 'limited', actor, at, {'reason': 'manual_daily_quota'})
                else:
                    transition(db, row, 'deferred', actor, at, {'reason': 'daily_quota'}, deferred_day=day)
                return None
            if active_customer(db, row['customer_id'], at):
                transition(db, row, 'recheck_failed', actor, at, {'reason': 'customer_quota'})
                return None
            batch = batch_for(row['customer_id'], row['rule_id'], row['event_id'])
            if transition(db, row, 'dispatching', actor, at, dispatch_at=stamp(at), dispatch_day=day, batch=batch):
                return fetch_entry(db, ident)
        return None

    def result(self, ident, expected, receipt, at, source='system-maintenance-dispatch', *, reconciled=False):
        if expected not in IN_FLIGHT:
            raise ValueError('maintenance_result_state')
        receipt_state = receipt.get('state')
        job = receipt.get('job_id')
        job = job if isinstance(job, str) and re.fullmatch(r'[a-zA-Z0-9_.:-]{1,128}', job) else None
        coupon_id = str(receipt.get('member_coupon_id') or '')
        with self.db(write=True) as db:
            row = fetch_entry(db, ident)
            if (not row or row['state'] != expected
                    or (row['result'] or {}).get('identity_conflicts')):
                return False
            conflicts = receipt.get('identity_conflicts')
            if row['job_id'] and job and row['job_id'] != job:
                conflicts = [*(conflicts or ()), 'job_id']
            if conflicts:
                return transition(db, row, 'unknown', source, at,
                                  {'identity_conflicts': conflicts, 'bridge_state': 'unknown'})
            job = row['job_id'] or job
            state = {
                'confirmed': 'issued' if re.fullmatch(r'[1-9][0-9]*', coupon_id) else 'unknown',
                'pending': 'dispatching' if job else 'unknown',
                'pending_register': 'pending_register',
                'limit': 'limited',
                'rejected': 'rejected',
            }.get(receipt_state, 'unknown')
            if reconciled and row['job_id']:
                retry_at = None
                if expected == 'pending_register' or state == 'pending_register':
                    age = at - coupon_time(row['dispatch_at'] or row['created_at'])
                    delay = (timedelta(minutes=5) if age < timedelta(hours=1) else
                             timedelta(hours=1) if age <= timedelta(days=1) else timedelta(hours=6))
                    retry_at = stamp(at + delay)
                db.execute('INSERT OR REPLACE INTO maintenance_reconcile_checks(entry_id,retry_at) VALUES(?,?)',
                           (ident, retry_at))
            if expected != 'dispatching' and state in ('dispatching', 'unknown', 'pending_register'):
                return False
            details = {'bridge_state': receipt_state if isinstance(receipt_state, str) else 'unknown'}
            if receipt.get('error_code'):
                details['error_code'] = receipt['error_code']
            if state == 'issued':
                details['member_coupon_id'] = coupon_id
            if state == 'dispatching' and row['job_id'] == job:
                return False
            updated = transition(db, row, state, source, at, details, job_id=job)
            if updated and state in IN_FLIGHT and job and not row['job_id']:
                # First lookup joins the same queue as subsequent lookups.
                db.execute('INSERT OR IGNORE INTO maintenance_reconcile_checks(entry_id) VALUES(?)', (ident,))
        if updated and self.on_result:
            self.on_result(state, bool(job and not row['job_id'] and state in IN_FLIGHT))
        return updated

    def manual_result(self, ident, state, actor, at, proof):
        if state not in ('issued', 'rejected', 'manually_closed') or not proof:
            raise ValueError('maintenance_manual_result')
        with self.db(write=True) as db:
            row = fetch_entry(db, ident)
            return bool(row and row['state'] in ('unknown', 'pending_register')
                        and (not row['job_id'] or (row['result'] or {}).get('identity_conflicts'))
                        and transition(db, row, state, actor, at, {'admin_batch_evidence': proof}))

    def queue(self, states, *, limit=100, offset=0, sql_filter='', params=()):
        with self.db() as db:
            rows = db.execute(f'SELECT * FROM maintenance_entries WHERE state IN ({marks(states)}) '
                              + sql_filter + ' ORDER BY created_at,id LIMIT ? OFFSET ?',
                              (*states, *params, limit, offset))
            return [entry_view(row) for row in rows]

    def dispatched_on(self, day):
        # Claim records dispatch_day and dispatch_at together. Read the entire day in
        # one SELECT so reconciliation cannot change the result between pages.
        with self.db() as db:
            return db.execute(
                'SELECT id,email,dispatch_at,rule_body,state,batch,job_id FROM maintenance_entries '
                f"WHERE dispatch_day=? AND length(dispatch_at)>0 AND (state='issued' OR ({DISPATCHED_PENDING})) "
                'ORDER BY dispatch_at,id', (day,)).fetchall()

    def defer_dispatch(self, ident, at, identity_reason=None):
        with self.db(write=True) as db:
            row = fetch_entry(db, ident)
            if not row or row['state'] not in AWAITING:
                return
            retry_at = stamp(at + timedelta(minutes=1))
            if dispatch_check(db, ident):
                db.execute('UPDATE maintenance_dispatch_checks SET retry_at=? WHERE entry_id=?', (retry_at, ident))
            else:
                db.execute('INSERT INTO maintenance_dispatch_checks(entry_id,retry_at) VALUES(?,?)', (ident, retry_at))
            if identity_reason:
                record_dispatch_identity(db, ident, at, identity_reason)

    def dispatch_queue(self, at):
        day = at.astimezone(SHANGHAI).date().isoformat()
        now = stamp(at)
        # Choose the first rule per event before checking its retry time.
        with self.db() as db:
            db.execute('BEGIN')
            rows = db.execute(f"""
                SELECT e.id,e.event_id,e.rule_body,e.created_at,c.retry_at
                FROM maintenance_entries e LEFT JOIN maintenance_dispatch_checks c ON c.entry_id=e.id
                WHERE e.state IN ({marks(AWAITING)}) AND (e.deferred_day IS NULL OR e.deferred_day<?)
            """, (*AWAITING, day))
            heads = {}
            for ident, event, body, created, retry in rows:
                rule = json.loads(body)
                if rule.get('tier') == 'mid':
                    continue
                priority = rule['priority']
                rank = (priority, created, ident)
                if event not in heads or rank < heads[event][0]:
                    heads[event] = (rank, retry)
            ready = ((retry or created, priority, ident)
                     for (priority, created, ident), retry in heads.values() if retry is None or retry <= now)
            return [fetch_entry(db, ident) for _, _, ident in nsmallest(100, ready)]

    def manual_queue(self, *, limit=100, offset=0):
        with self.db() as db:
            rows = db.execute("SELECT * FROM maintenance_entries WHERE state IN ('pending_register','unknown') "
                              'ORDER BY created_at,id')
            entries = (entry_view(row) for row in rows)
            manual = (entry for entry in entries if entry['job_id'] is None or
                      (entry['result'] or {}).get('identity_conflicts') is not None)
            return list(islice(manual, offset, offset + limit))

    def reconcile_queue(self, at):
        with self.db() as db:
            rows = db.execute(f'SELECT e.* FROM maintenance_entries e '
                              'LEFT JOIN maintenance_reconcile_checks c ON c.entry_id=e.id '
                              f'WHERE e.state IN ({marks(IN_FLIGHT)}) AND e.job_id IS NOT NULL '
                              'AND (c.retry_at IS NULL OR c.retry_at<=?) '
                              'ORDER BY c.sequence,e.created_at,e.id', (*IN_FLIGHT, stamp(at)))
            entries = (entry_view(row) for row in rows)
            automatic = (entry for entry in entries if (entry['result'] or {}).get('identity_conflicts') is None)
            due = (row for row in automatic if within_reconcile_window(row, at))
            return list(islice(due, 100))

    def recover_dispatches(self, at, maximum_age):
        rows = self.queue(('dispatching',), sql_filter='AND job_id IS NULL AND dispatch_at<=?',
                          params=(stamp(at - maximum_age),))
        for row in rows:
            self.result(row['id'], 'dispatching', {}, at, 'system-maintenance-reconcile')
