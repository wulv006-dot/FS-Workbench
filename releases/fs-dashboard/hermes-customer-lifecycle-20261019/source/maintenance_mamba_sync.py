"""Plan the previous Shanghai week's FC27 new buyers against Mamba contacts."""
from collections import Counter
from datetime import timedelta
from decimal import Decimal
import json
import sqlite3
from time import monotonic, sleep, time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from customer_segments import SHANGHAI, load_config, tier
from maintenance_alerts import DingTalkAlerts
from maintenance_email import CHANNEL_DIR, channel, record_unsubscribed_contacts
from maintenance_review import canonical, digest, email_key, valid_email
from maintenance_sources import NoRedirect
from maintenance_stages import GID, day_start, payment


AUDIENCE = 'https://front-api.mambasms.com/api/v1/audience'
EVENTS = 'https://api.mambasms.com/api/v1/events'
TAGS = {'high': 'FC27-high', 'ultra': 'FC27-ultra', None: 'FC27-other'}
PAGE_SIZE = 5000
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
"""
FAILED_STATES = {'unavailable', 'needs_review', 'stopped', 'interrupted'}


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
            raise ValueError(f'mamba_http_{error.code}') from None
        except (OSError, ValueError):
            raise ValueError('mamba_response_unavailable') from None
        if not isinstance(result, dict):
            raise ValueError('mamba_response_contract')
        return result

    def audience(self, wanted):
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
                    or count < 0 or pages < 0 or pages > 5000 or (total is not None and count != total)):
                raise ValueError('mamba_audience_coverage')
            total = count
            received += len(rows)
            unsubscribed = set()
            for row in rows:
                if not isinstance(row, dict):
                    raise ValueError('mamba_audience_contact_contract')
                match = email_key(row.get('email'))
                consent = row.get('emailSubscribed', row.get('email_subscribed'))
                if consent is False and valid_email(match):
                    unsubscribed.add(match)
                if match not in wanted:
                    continue
                origin = row.get('originId', row.get('origin_id'))
                tags = row.get('platformTags', row.get('platform_tags'))
                if (match in matches or not isinstance(origin, str) or not origin or
                        not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags)
                        or type(consent) is not bool):
                    matches[match] = None
                else:
                    matches[match] = dict(origin=origin, tags=tags, subscribed=consent)
            if unsubscribed:
                if store is None:
                    store = channel(self.directory)
                record_unsubscribed_contacts(store, unsubscribed)
            if page >= pages:
                if received != total:
                    raise ValueError('mamba_audience_incomplete')
                return matches
            if not rows:
                raise ValueError('mamba_audience_early_end')
            page += 1

    def write(self, event):
        result = self._request(EVENTS, event)
        code = result.get('code', result.get('state'))
        if code not in (200, 304) or (code == 200 and result.get('success') is False):
            raise ValueError('mamba_event_not_accepted')
        return 'replayed' if code == 304 else 'accepted'


def new_buyers(facts, first, end, config):
    result, excluded = {}, Counter()
    start, stop = day_start(first), day_start(end)
    if not facts.covered(start, stop):
        raise ValueError('mamba_sync_order_coverage')
    for ident, orders in facts.customer_groups(paid_window=(start, stop)):
        valid = [row for row in orders if row['valid'] and payment(row) < stop]
        initial = min(valid, key=lambda row: (payment(row), row['order_key']), default=None)
        if not initial or str(initial['gid']) != GID or payment(initial) < start:
            continue
        if initial.get('new_customer_flag') != 'new':
            excluded['new_customer_unverified'] += 1
            continue
        address = email_key(initial['email'])
        if not valid_email(address) or facts.email_conflict(ident, address):
            excluded['identity_unverified'] += 1
            continue
        fc_amounts = [Decimal(str(row['amount_usd'])) for row in valid if str(row['gid']) == GID
                      and row['amount_usd'] is not None]
        tag = TAGS[tier(sum(fc_amounts, Decimal(0)), GID, config)]
        result[address] = dict(id=ident, email=address, tag=tag, created=int(payment(initial).timestamp()))
    return result, excluded


def event_for(week, buyer, existing):
    if existing:
        tags = [tag for tag in existing['tags'] if tag not in TAGS.values()]
        data = dict(id=existing['origin'], tags=[*tags, buyer['tag']], ignore_flow='Y')
        endpoint = 'customers/update'
    else:
        data = dict(id=buyer['id'], email=buyer['email'], created_at=buyer['created'], tags=[buyer['tag']],
                    ignore_flow='Y', email_marketing_consent={'state':'subscribed', 'updatedAt':buyer['created']})
        endpoint = 'customers/create'
    source_id = 'fs-fc27-' + digest([week, buyer['id'], endpoint, buyer['tag']])[:32]
    return dict(endpoint=endpoint, source_id=source_id, data=data)


class WeeklySync:
    def __init__(self, maintenance, adapter=None, alerts=None):
        self.maintenance = maintenance
        self.adapter = adapter or MambaAudience()
        self.alerts = alerts or DingTalkAlerts(maintenance.ledger)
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
            unresolved = self._unresolved(db, now)
        latest = {mode: next((row for row in runs if row['mode'] == mode), None) for mode in ('live', 'dry_run')}
        live, preview = latest['live'], latest['dry_run']
        anomalous = (unresolved or (live and live['state'] in FAILED_STATES)
                     or (preview and preview['state'] in FAILED_STATES
                         and (not live_success or preview['updated_at'] > live_success)))
        health = 'anomaly' if anomalous else 'ready' if settings['enabled'] and live_success else 'pending'
        return dict(enabled=bool(settings['enabled']), revision=settings['revision'], actor=settings['actor'],
                    changed_at=settings['changed_at'], runs=runs, health=health, last_success_at=live_success)

    @staticmethod
    def _unresolved(db, now):
        return db.execute("SELECT 1 FROM maintenance_mamba_sync_requests WHERE status='unknown' "
                          "OR (status='submitting' AND updated_at<?) LIMIT 1",
                          ((now - timedelta(minutes=20)).isoformat(),)).fetchone() is not None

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
                    (row['state'] == 'ready' and not json.loads(row['body']).get('suppression_scanned'))):
                db.execute("INSERT OR REPLACE INTO maintenance_mamba_sync_runs VALUES(?,'dry_run','queued',?,'{}')",
                           (week, now.isoformat()))
                state = 'queued'
            else:
                state = row['state']
        return dict(week=week, mode='dry_run', state=state)

    def submit(self, week, event, revision):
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
        state = 'unknown'
        try:
            state = self.adapter.write(event)
            return state
        finally:
            with self.maintenance.ledger.db(write=True) as db:
                db.execute('UPDATE maintenance_mamba_sync_requests SET status=?,updated_at=? WHERE source_id=?',
                           (state, self.maintenance.clock().astimezone(SHANGHAI).isoformat(), source_id))

    def run(self):
        now, first, stop = self.window()
        week = first.isoformat()
        with self.maintenance.ledger.db(write=True) as db:
            settings = db.execute('SELECT enabled,revision FROM maintenance_mamba_sync_config WHERE id=1').fetchone()
            stale = (now - timedelta(minutes=20)).isoformat()
            interrupted = db.execute("UPDATE maintenance_mamba_sync_runs SET state='interrupted' WHERE state='running' "
                                     "AND updated_at<?", (stale,)).rowcount
            unresolved = self._unresolved(db, now)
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
        if unresolved:
            self.alerts.notify('mamba_sync_unknown')
        if not current:
            return
        counts = dict(new=0, update=0, skip=0, written=0, replayed=0)
        coverage = dict(end=(stop-timedelta(days=1)).isoformat())
        state = 'ready'
        try:
            facts = self.maintenance.facts(latest=True)
            if facts.day < stop - timedelta(days=1):
                raise ValueError('mamba_sync_waiting_for_week_end')
            buyers, excluded = new_buyers(facts, first, stop, load_config(self.maintenance.config_path)[0])
            coverage.update(order_revision=list(facts.token), exclusions=dict(excluded))
            counts['skip'] += sum(excluded.values())
            contacts = self.adapter.audience(set(buyers))
            coverage['suppression_scanned'] = True
            pending = []
            for address, buyer in buyers.items():
                existing = contacts.get(address)
                if address not in contacts:
                    counts['new'] += 1
                elif existing and set(existing['tags']).intersection(TAGS.values()) != {buyer['tag']}:
                    counts['update'] += 1
                else:
                    counts['skip'] += 1
                    excluded['audience_identity_unverified' if existing is None else 'already_tagged'] += 1
                    continue
                pending.append(event_for(week, buyer, existing))
            coverage['exclusions'] = dict(excluded)
            if mode == 'live':
                for event in pending:
                    result = self.submit(week, event, settings['revision'])
                    if result == 'stopped':
                        state = 'stopped'
                        break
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
