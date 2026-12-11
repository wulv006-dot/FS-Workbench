"""Reconcile weekly FC27 buyer tags against Mamba contacts."""
from collections import Counter
from datetime import date, timedelta
import json
import sqlite3
from time import monotonic, sleep, time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from customer_segments import SHANGHAI, load_config
from maintenance_alerts import DingTalkAlerts
from maintenance_audience import STAGE_TAGS, VALUE_RANK, VALUE_TAGS, buyers, managed_tag, target_tags
from maintenance_email import CHANNEL_DIR, channel, read_coupon_activity, record_unsubscribed_contacts
from maintenance_review import canonical, digest, email_key, valid_email
from maintenance_sources import NoRedirect
from maintenance_stages import day_start


AUDIENCE = 'https://front-api.mambasms.com/api/v1/audience'
EVENTS = 'https://api.mambasms.com/api/v1/events'
PAGE_SIZE = 5000
WEEKLY_LIMIT = 3000
TAG_POLICY = 'fc27-tag-v3'
SCHEMA = """
CREATE TABLE IF NOT EXISTS maintenance_mamba_sync_config (
    id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL, revision INTEGER NOT NULL,
    changed_at TEXT, actor TEXT
);
CREATE TABLE IF NOT EXISTS maintenance_mamba_sync_runs (
    week TEXT NOT NULL, mode TEXT NOT NULL, state TEXT NOT NULL, updated_at TEXT NOT NULL,
    body TEXT NOT NULL, PRIMARY KEY(week,mode)
);
CREATE TABLE IF NOT EXISTS maintenance_mamba_sync_requests (
    source_id TEXT PRIMARY KEY, week TEXT NOT NULL, payload TEXT NOT NULL,
    status TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS maintenance_mamba_sync_request_week
    ON maintenance_mamba_sync_requests(week,status,source_id);
CREATE TABLE IF NOT EXISTS maintenance_mamba_manual (
    week TEXT NOT NULL, mode TEXT NOT NULL, email TEXT NOT NULL, tags TEXT NOT NULL,
    PRIMARY KEY(week,mode,email)
);
CREATE TABLE IF NOT EXISTS maintenance_mamba_deferred_new (
    customer_id TEXT PRIMARY KEY, initial_key TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS maintenance_mamba_deferred_updates (customer_id TEXT PRIMARY KEY);
"""
FAILED_STATES = {'unavailable', 'needs_review', 'stopped', 'interrupted'}


class MambaEventRejected(ValueError):
    """Mamba returned 412. Its message can contain contact information."""


def within_page_tolerance(actual, expected):
    return actual == expected or abs(actual - expected) * 200 < expected


class MambaAudience:
    def __init__(self, directory=CHANNEL_DIR, opener=None, pause=sleep):
        self.directory = directory
        self.opener = opener or build_opener(NoRedirect())
        self.pause = pause
        self.previous = 0.0

    def _request(self, url, body=None):
        try:
            config = json.loads((self.directory / 'channels.json').read_text('utf-8'))
            key = config['mamba']['secret']
        except (OSError, ValueError, KeyError, TypeError):
            raise ValueError('mamba_audience_key_unavailable') from None
        if not isinstance(key, str) or not key.startswith('shop_'):
            raise ValueError('mamba_audience_key_unavailable')
        elapsed = monotonic() - self.previous
        if elapsed < 1.1:
            self.pause(1.1 - elapsed)
        self.previous = monotonic()
        headers = {'X-Mamba-Access-Token': key, 'Accept': 'application/json'}
        data = None
        if body is not None:
            headers['Content-Type'] = 'application/json'
            data = canonical(body).encode()
        try:
            with self.opener.open(Request(url, data=data, headers=headers), timeout=25) as response:
                payload = response.read(12_000_001)
                if len(payload) > 12_000_000:
                    raise ValueError('mamba_audience_page_too_large')
            result = json.loads(payload)
        except HTTPError as error:
            if error.code == 412 and body is not None:
                raise MambaEventRejected('mamba_event_not_accepted') from None
            raise ValueError(f'mamba_http_{error.code}') from None
        except (OSError, ValueError):
            raise ValueError('mamba_response_unavailable') from None
        if not isinstance(result, dict):
            raise ValueError('mamba_response_contract')
        return result

    def audience(self, wanted, *, scan_suppressions=True):
        matches = {}
        page = 1
        total = None
        received = 0
        cutoff = int(time())
        store = None
        while True:
            response = self._request(AUDIENCE + '?' + urlencode(dict(page=page, page_size=PAGE_SIZE, created_at_end=cutoff)))
            data = response.get('data') if isinstance(response.get('data'), dict) else response
            count = data.get('totalCount', data.get('total_count'))
            pages = data.get('totalPages', data.get('total_pages'))
            rows = data.get('data')
            if (response.get('success') is False or not isinstance(rows, list) or len(rows) > PAGE_SIZE
                    or data.get('page') != page or type(count) is not int or type(pages) is not int
                    or count < 0 or pages < 0 or pages > 5000
                    or (total is not None and not within_page_tolerance(count, total))):
                raise ValueError('mamba_audience_coverage')
            if total is None:
                total = count
            received += len(rows)
            unsubscribed = set()
            for row in rows:
                if not isinstance(row, dict):
                    raise ValueError('mamba_audience_contact_contract')
                match = email_key(row.get('email'))
                consent = row.get('emailSubscribed', row.get('email_subscribed'))
                if scan_suppressions and consent is False and valid_email(match):
                    unsubscribed.add(match)
                if match not in wanted:
                    continue
                origin = row.get('originId', row.get('origin_id'))
                tags = row.get('platformTags', row.get('platform_tags'))
                if (match in matches or not isinstance(tags, list)
                        or any(not isinstance(tag, str) for tag in tags) or type(consent) is not bool):
                    matches[match] = None
                else:
                    matches[match] = dict(origin=origin if isinstance(origin, str) and origin.strip() else None,
                                          tags=tags, subscribed=consent)
            if unsubscribed:
                if store is None:
                    store = channel(self.directory)
                record_unsubscribed_contacts(store, unsubscribed)
            if page >= pages:
                if not within_page_tolerance(received, count) or not within_page_tolerance(received, total):
                    raise ValueError('mamba_audience_incomplete')
                return matches
            if not rows:
                raise ValueError('mamba_audience_early_end')
            page += 1

    def write(self, event):
        result = self._request(EVENTS, event)
        code = result.get('code', result.get('state'))
        if code == 412:
            raise MambaEventRejected('mamba_event_not_accepted')
        if code not in (200, 304) or (code == 200 and result.get('success') is False):
            raise ValueError('mamba_event_not_accepted')
        return 'replayed' if code == 304 else 'accepted'


def event_for(week, buyer, existing, tags):
    if existing:
        preserved = [tag for tag in existing['tags'] if not managed_tag(tag)]
        data = dict(id=existing['origin'], tags=[*preserved, *tags], ignore_flow='Y')
        endpoint = 'customers/update'
    else:
        data = dict(id=buyer['id'], email=buyer['email'], created_at=buyer['created'], tags=tags, ignore_flow='Y')
        endpoint = 'customers/create'
    source_id = 'fs-fc27-' + digest([week, buyer['id'], endpoint, tags])[:32]
    return dict(endpoint=endpoint, source_id=source_id, data=data)


def plan_changes(facts, first, stop, config, audience, carryover=None, deferred_updates=(), *, unresolved_updates=()):
    if not facts.covered(day_start(first), day_start(stop)):
        raise ValueError('mamba_sync_order_coverage')
    excluded = Counter()
    cohort = {row['email']: row for row in buyers(facts, stop - timedelta(days=1), config, excluded, first=first)}
    contacts = audience(set(cohort))
    carryover = carryover or {}
    carried_new = {email for email, buyer in cohort.items() if carryover.get(buyer['id']) == buyer['initial_key']}
    carried_updates = {email for email, buyer in cohort.items() if buyer['id'] in deferred_updates}
    counts = dict(new=0, update=0, upgrade=0, stage_change=0, carried=0, carried_updates=0)
    manual, pending = {}, []
    # The previous week's updates come first, followed by the two new-buyer groups.
    for address in sorted(cohort, key=lambda item: (item not in carried_updates, item not in carried_new,
                                                   not cohort[item]['new'], item)):
        buyer = cohort[address]
        existing = contacts.get(address)
        if buyer['stage'] not in STAGE_TAGS:
            excluded['stage_unverified'] += 1
            continue
        tags = target_tags(buyer)
        if address not in contacts:
            if not buyer['new'] and address not in carried_new:
                reason = 'new_customer_unverified' if buyer['new_unverified'] else 'absent_existing_buyer'
                excluded[reason] += 1
                continue
            counts['new'] += 1
            counts['carried'] += address in carried_new
        elif existing is None:
            excluded['audience_identity_unverified'] += 1
            continue
        else:
            current = {tag for tag in existing['tags'] if managed_tag(tag)}
            if current == set(tags):
                excluded['already_tagged'] += 1
                continue
            if existing['origin'] in unresolved_updates:
                excluded['mamba_sync_request_needs_review'] += 1
                continue
            if not existing['origin']:
                excluded['missing_origin_id'] += 1
                manual[address] = tags
                continue
            counts['update'] += 1
            counts['carried_updates'] += address in carried_updates
            current_values = current & VALUE_TAGS
            if current_values and VALUE_RANK[tags[0]] > max(VALUE_RANK[tag] for tag in current_values):
                counts['upgrade'] += 1
            counts['stage_change'] += current.intersection(STAGE_TAGS.values()) != {tags[1]}
        pending.append((address, tags, event_for(first.isoformat(), buyer, existing, tags),
                        (buyer['id'], None if existing else buyer['initial_key'])))
    return counts, excluded, manual, pending


class WeeklySync:
    def __init__(self, maintenance, adapter=None, alerts=None, *, limit=WEEKLY_LIMIT):
        self.maintenance = maintenance
        self.adapter = adapter or MambaAudience()
        self.alerts = alerts or DingTalkAlerts(maintenance.ledger)
        self.limit = limit
        with maintenance.ledger.db() as db:
            db.executescript(SCHEMA)
            db.execute('INSERT OR IGNORE INTO maintenance_mamba_sync_config VALUES(1,0,0,NULL,NULL)')

    def window(self):
        now = self.maintenance.clock().astimezone(SHANGHAI)
        end = now.date() - timedelta(days=now.weekday())
        return now, end - timedelta(days=7), end

    def state(self):
        now, _, _ = self.window()
        with self.maintenance.ledger.db() as db:
            settings = dict(db.execute('SELECT * FROM maintenance_mamba_sync_config WHERE id=1').fetchone())
            runs = [dict(week=row['week'], mode=row['mode'], state=row['state'], updated_at=row['updated_at'],
                         **json.loads(row['body'])) for row in db.execute(
                         'SELECT * FROM maintenance_mamba_sync_runs ORDER BY week DESC,mode LIMIT 16')]
            for row in runs:
                if row['mode'] == 'live':
                    row['pending_requests'] = [dict(item) for item in db.execute(
                        "SELECT source_id,status FROM maintenance_mamba_sync_requests WHERE week=? "
                        "AND status IN ('submitting','unknown') ORDER BY source_id", (row['week'],))]
            live_success = db.execute("SELECT max(updated_at) FROM maintenance_mamba_sync_runs "
                                      "WHERE mode='live' AND state='ready'").fetchone()[0]
            unresolved = bool(self._unresolved(db, now))
        latest = {mode: next((row for row in runs if row['mode'] == mode), None) for mode in ('live', 'dry_run')}
        live, preview = latest['live'], latest['dry_run']
        anomalous = (unresolved or (live and live['state'] in FAILED_STATES)
                     or (preview and preview['state'] in FAILED_STATES
                         and (not live_success or preview['updated_at'] > live_success)))
        health = 'anomaly' if anomalous else 'ready' if settings['enabled'] and live_success else 'pending'
        return dict(enabled=bool(settings['enabled']), revision=settings['revision'], actor=settings['actor'],
                    changed_at=settings['changed_at'], runs=runs, health=health, last_success_at=live_success)

    @staticmethod
    def _unresolved(db, now=None):
        # Alerts allow time for in-flight requests, while a new update must wait for any original request.
        cutoff = (now - timedelta(minutes=20)).isoformat() if now is not None else None
        return db.execute("SELECT payload FROM maintenance_mamba_sync_requests WHERE status='unknown' "
                          "OR (status='submitting' AND (? IS NULL OR updated_at<?))",
                          (cutoff, cutoff)).fetchall()

    def configure(self, actor, enabled, revision):
        if type(enabled) is not bool or type(revision) is not int:
            raise ValueError('mamba_sync_setting')
        now, week, _ = self.window()
        with self.maintenance.ledger.db(write=True) as db:
            if enabled and not db.execute("SELECT 1 FROM maintenance_mamba_sync_runs "
                                          "WHERE week=? AND mode='dry_run' AND state='ready'", (week.isoformat(),)).fetchone():
                raise ValueError('mamba_sync_preview_required')
            updated = db.execute('UPDATE maintenance_mamba_sync_config SET enabled=?,revision=revision+1,'
                                 'changed_at=?,actor=? WHERE id=1 AND revision=?',
                                 (enabled, now.isoformat(), actor, revision)).rowcount
            if updated != 1:
                raise ValueError('mamba_sync_revision')
        return self.state()

    def preview(self):
        now, week, _ = self.window()
        week = week.isoformat()
        with self.maintenance.ledger.db(write=True) as db:
            row = db.execute("SELECT state,body FROM maintenance_mamba_sync_runs WHERE week=? AND mode='dry_run'",
                             (week,)).fetchone()
            if (not row or row['state'] in ('unavailable', 'interrupted') or
                    (row['state'] == 'ready' and json.loads(row['body']).get('tag_policy') != TAG_POLICY)):
                db.execute("INSERT OR REPLACE INTO maintenance_mamba_sync_runs VALUES(?,'dry_run','queued',?,'{}')",
                           (week, now.isoformat()))
                state = 'queued'
            else:
                state = row['state']
        return dict(week=week, mode='dry_run', state=state)

    def submit(self, week, event, revision, deferred_identity):
        source_id = event['source_id']
        timestamp = self.maintenance.clock().astimezone(SHANGHAI).isoformat()
        with self.maintenance.ledger.db(write=True) as db:
            config = db.execute('SELECT enabled,revision FROM maintenance_mamba_sync_config WHERE id=1').fetchone()
            if not config['enabled'] or config['revision'] != revision:
                return 'stopped'
            prior = db.execute('SELECT payload,status FROM maintenance_mamba_sync_requests WHERE source_id=?',
                               (source_id,)).fetchone()
            payload = canonical(event)
            if prior:
                if prior['payload'] == payload and prior['status'] in ('accepted', 'replayed'):
                    return 'replayed'
                raise ValueError('mamba_sync_request_needs_review')
            db.execute('INSERT INTO maintenance_mamba_sync_requests VALUES(?,?,?,?,?)',
                       (source_id, week, payload, 'submitting', timestamp))
            if deferred_identity[1] is not None:
                db.execute('DELETE FROM maintenance_mamba_deferred_new WHERE customer_id=? AND initial_key=?',
                           deferred_identity)
            else:
                db.execute('DELETE FROM maintenance_mamba_deferred_updates WHERE customer_id=?', deferred_identity[:1])
        state = 'unknown'
        try:
            state = self.adapter.write(event)
            return state
        except MambaEventRejected:
            state = 'rejected'
            return state
        finally:
            with self.maintenance.ledger.db(write=True) as db:
                updated = self.maintenance.clock().astimezone(SHANGHAI).isoformat()
                db.execute('UPDATE maintenance_mamba_sync_requests SET status=?,updated_at=? WHERE source_id=?',
                           (state, updated, source_id))
                db.execute("UPDATE maintenance_mamba_sync_runs SET updated_at=? WHERE week=? AND mode='live'",
                           (updated, week))

    def manual_export(self, week, mode):
        if (not isinstance(week, str) or len(week) != 10 or date.fromisoformat(week).weekday() != 0
                or mode not in ('dry_run', 'live')):
            raise ValueError('mamba_sync_export')
        activity = read_coupon_activity(suppressions=True)
        if activity is None:
            raise LookupError('mamba_sync_suppression_unavailable')
        suppressed = activity['suppressed']
        with self.maintenance.ledger.db() as db:
            rows = db.execute('SELECT email,tags FROM maintenance_mamba_manual WHERE week=? AND mode=? ORDER BY email',
                              (week, mode))
            return [dict(email=email_key(email), tags=json.loads(tags)) for email, tags in rows
                    if email_key(email) not in suppressed]

    def run(self):
        now, first, stop = self.window()
        week = first.isoformat()
        stale = (now - timedelta(minutes=20)).isoformat()
        with self.maintenance.ledger.db() as db:
            unresolved = bool(self._unresolved(db, now))
            work = db.execute("""SELECT 1 FROM maintenance_mamba_sync_config c WHERE c.id=1 AND (
                EXISTS (SELECT 1 FROM maintenance_mamba_sync_runs WHERE state='running' AND updated_at<?)
                OR EXISTS (SELECT 1 FROM maintenance_mamba_sync_runs WHERE week=? AND state='queued'
                           AND (mode='dry_run' OR c.enabled=1))
                OR (c.enabled=1 AND NOT EXISTS
                    (SELECT 1 FROM maintenance_mamba_sync_runs WHERE week=? AND mode='live')))""",
                              (stale, week, week)).fetchone()
        if unresolved:
            self.alerts.notify('mamba_sync_unknown')
        if not work:
            return
        with self.maintenance.ledger.db(write=True) as db:
            settings = db.execute('SELECT enabled,revision FROM maintenance_mamba_sync_config WHERE id=1').fetchone()
            interrupted = db.execute("UPDATE maintenance_mamba_sync_runs SET state='interrupted' WHERE state='running' "
                                     "AND updated_at<?", (stale,)).rowcount
            queued = db.execute("SELECT 1 FROM maintenance_mamba_sync_runs WHERE week=? AND mode='dry_run' "
                                "AND state='queued'", (week,)).fetchone()
            mode = 'dry_run' if queued or not settings['enabled'] else 'live'
            if mode == 'live':
                db.execute("INSERT OR IGNORE INTO maintenance_mamba_sync_runs VALUES(?,'live','queued',?,'{}')",
                           (week, now.isoformat()))
            current = db.execute("UPDATE maintenance_mamba_sync_runs SET state='running',updated_at=? "
                                 "WHERE week=? AND mode=? AND state='queued'",
                                 (now.isoformat(), week, mode)).rowcount
        if interrupted:
            self.alerts.notify('mamba_sync_failed')
        if not current:
            return
        counts = dict(new=0, update=0, skip=0, written=0, replayed=0)
        coverage = dict(end=(stop-timedelta(days=1)).isoformat())
        state = 'ready'
        manual, excluded = {}, Counter()
        try:
            facts = self.maintenance.facts(latest=True)
            if facts.day < stop - timedelta(days=1):
                raise ValueError('mamba_sync_waiting_for_week_end')
            with self.maintenance.ledger.db() as db:
                carryover = dict(db.execute('SELECT customer_id,initial_key FROM maintenance_mamba_deferred_new'))
                deferred_updates = {customer for (customer,) in db.execute('SELECT customer_id FROM maintenance_mamba_deferred_updates')}
                unresolved_updates = {event['data']['id'] for (payload,) in self._unresolved(db)
                                      if (event := json.loads(payload))['endpoint'] == 'customers/update'}
            changes, excluded, manual, pending = plan_changes(
                facts, first, stop, load_config(self.maintenance.config_path)[0], self.adapter.audience,
                carryover, deferred_updates, unresolved_updates=unresolved_updates)
            counts.update(changes, deferred=max(0, len(pending) - self.limit))
            coverage.update(order_revision=list(facts.token), suppression_scanned=True, update_limit=self.limit,
                            tag_policy=TAG_POLICY)
            if mode == 'live':
                with self.maintenance.ledger.db(write=True) as db:
                    db.execute('DELETE FROM maintenance_mamba_deferred_new')
                    db.executemany('INSERT INTO maintenance_mamba_deferred_new VALUES(?,?)',
                                   (identity for _, _, _, identity in pending if identity[1] is not None))
                    db.execute('DELETE FROM maintenance_mamba_deferred_updates')
                    db.executemany('INSERT INTO maintenance_mamba_deferred_updates VALUES(?)',
                                   (identity[:1] for _, _, _, identity in pending if identity[1] is None))
                for address, tags, event, identity in pending[:self.limit]:
                    result = self.submit(week, event, settings['revision'], identity)
                    if result == 'stopped':
                        state = 'stopped'
                        break
                    if result == 'rejected':
                        excluded['event_412'] += 1
                        manual[address] = tags
                    else:
                        counts['replayed' if result == 'replayed' else 'written'] += 1
        except (LookupError, OSError, ValueError, TypeError, sqlite3.Error) as error:
            detail = str(error)
            if detail in ('mamba_sync_waiting_for_week_end', 'maintenance_waiting_for_publication',
                          'maintenance_projection_changed'):
                state = 'queued'
            else:
                state = 'unavailable' if mode == 'dry_run' else 'needs_review'
            if detail.startswith('mamba_') and len(detail) < 64 and detail.replace('_', '').isalnum():
                coverage['reason'] = detail
            else:
                coverage['reason'] = type(error).__name__
        with self.maintenance.ledger.db(write=True) as db:
            if coverage.get('suppression_scanned'):
                db.execute('DELETE FROM maintenance_mamba_manual WHERE week=? AND mode=?', (week, mode))
                db.executemany('INSERT INTO maintenance_mamba_manual VALUES(?,?,?,?)',
                               ((week, mode, address, canonical(tags)) for address, tags in manual.items()))
            counts.update(skip=sum(excluded.values()), manual=len(manual))
            coverage['exclusions'] = dict(excluded)
            db.execute('UPDATE maintenance_mamba_sync_runs SET state=?,updated_at=?,body=? WHERE week=? AND mode=?',
                       (state, self.maintenance.clock().astimezone(SHANGHAI).isoformat(),
                        canonical(dict(counts=counts, **coverage)), week, mode))
            pending = db.execute("SELECT 1 FROM maintenance_mamba_sync_requests "
                                 "WHERE week=? AND status='unknown' LIMIT 1", (week,)).fetchone()
        if state in ('unavailable', 'needs_review'):
            self.alerts.notify('mamba_sync_failed')
            if coverage['reason'].startswith(('mamba_http_', 'mamba_response_', 'mamba_audience_', 'mamba_event_')):
                self.alerts.notify('mamba_api_error')
        if pending and not unresolved:
            self.alerts.notify('mamba_sync_unknown')
        if mode == 'live' and counts.get('deferred'):
            self.alerts.notify('mamba_sync_limit')
