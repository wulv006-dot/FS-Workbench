"""Prepare and audit Mamba campaign tags against a frozen FC27 audience."""
from collections import Counter
import csv
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from io import StringIO
import re
import sqlite3
from time import time

from customer_segments import SHANGHAI, load_config
from maintenance_audience import COUNTRY, PLATFORMS, STAGE_TAGS, buyers
from maintenance_email import channel, read_coupon_activity
from maintenance_mamba_sync import MambaAudience, MambaEventRejected
from maintenance_review import digest, email_key, valid_email
from maintenance_stages import GID, payment


ENGAGEMENT = '近 90 天有 FS 邮件打开或点击回执，或有 FC27 有效付款'
UTM = 'FS 订单投影没有 utm_campaign 字段'
SLUG = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')
TAG = re.compile(r'CAMP-[0-9]{8}-[a-z0-9]+(?:-[a-z0-9]+)*')
SCHEMA = """
CREATE TABLE IF NOT EXISTS maintenance_campaigns (
    tag TEXT PRIMARY KEY, name TEXT NOT NULL, count INTEGER NOT NULL, fingerprint TEXT NOT NULL,
    planned_at TEXT NOT NULL, actual_at TEXT, mamba_id TEXT,
    state TEXT NOT NULL, method TEXT NOT NULL, actor TEXT NOT NULL, updated_at TEXT NOT NULL,
    sent_by TEXT, issue TEXT
);
CREATE TABLE IF NOT EXISTS maintenance_campaign_members (
    tag TEXT NOT NULL, customer_id TEXT NOT NULL, email TEXT NOT NULL, state TEXT NOT NULL,
    PRIMARY KEY(tag,email)
);
"""


def import_blacklist(content):
    if not isinstance(content, str) or not content or len(content.encode()) > 14000:
        raise ValueError('mamba_blacklist_csv')
    try:
        rows = csv.reader(StringIO(content.lstrip('\ufeff')), strict=True)
        header = [cell.strip().casefold() for cell in next(rows, ())]
        email_column = next((index for index, name in enumerate(header)
                             if name in ('email', '邮箱', '电子邮件', '邮箱地址')), None)
        status_column = next((index for index, name in enumerate(header) if name in ('status', '状态')), None)
        if email_column is None:
            raise ValueError('mamba_blacklist_email_header')
        addresses, skipped = set(), 0
        for row in rows:
            if not row:
                continue
            address = email_key(row[email_column]) if len(row) > email_column else None
            blacklisted = status_column is None or (len(row) > status_column and
                row[status_column].strip().casefold() in ('黑名单', 'blacklist', 'blacklisted'))
            if not valid_email(address) or not blacklisted or address in addresses:
                skipped += 1
            else:
                addresses.add(address)
    except csv.Error:
        raise ValueError('mamba_blacklist_csv') from None
    with channel().connect() as db:
        before = db.total_changes
        db.executemany('INSERT OR IGNORE INTO external_suppressions VALUES(?,?,?,?)',
                       ((address, 'mamba_blacklist', 'mamba_blacklist', time()) for address in addresses))
        added = db.total_changes - before
        return dict(added=added, skipped=skipped + len(addresses) - added)


def campaign_filters(raw):
    options = dict(tier=('high', 'ultra', 'other'), stage=STAGE_TAGS, platform=PLATFORMS)
    bounds = {'min_days', 'max_days', 'min_spend', 'country', 'engaged'}
    if not isinstance(raw, dict) or set(raw) - (options.keys() | bounds):
        raise ValueError('campaign_filters')
    if any(name in raw and (not isinstance(raw[name], str) or raw[name] not in choices)
           for name, choices in options.items()):
        raise ValueError('campaign_filter_choice')
    country = raw.get('country', '')
    if not isinstance(country, str) or (country and not COUNTRY.fullmatch(country)):
        raise ValueError('campaign_filter_country')
    minimum, maximum = raw.get('min_days', 0), raw.get('max_days', 10000)
    if type(minimum) is not int or type(maximum) is not int or not 0 <= minimum <= maximum <= 10000:
        raise ValueError('campaign_filter_days')
    spend = raw.get('min_spend', '0')
    if not isinstance(spend, str) or len(spend) > 18:
        raise ValueError('campaign_filter_spend')
    try:
        spend = Decimal(spend)
    except InvalidOperation:
        raise ValueError('campaign_filter_spend') from None
    if not spend.is_finite() or spend < 0:
        raise ValueError('campaign_filter_spend')
    engaged = raw.get('engaged', True)
    if type(engaged) is not bool:
        raise ValueError('campaign_filter_engagement')
    selected = {key: raw[key] for key in options if key in raw}
    if country:
        selected['country'] = country
    return selected, minimum, maximum, spend, engaged


def timestamp(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError('campaign_timestamp')
    at = datetime.fromisoformat(value)
    if at.tzinfo is None:
        raise ValueError('campaign_timestamp')
    return at.astimezone(SHANGHAI)


class Campaigns:
    def __init__(self, maintenance, adapter=None, activity=None):
        self.maintenance = maintenance
        self.adapter = adapter if adapter is not None else MambaAudience()
        self.activity = activity if activity is not None else read_coupon_activity
        with maintenance.ledger.db() as db:
            db.executescript(SCHEMA)

    @property
    def ledger(self):
        return self.maintenance.ledger

    def now(self):
        return self.maintenance.clock().astimezone(SHANGHAI)

    def _activity(self, now, *, engagement=False):
        since = now - timedelta(days=90)
        activity = self.activity(engagement=engagement, suppressions=True, engagement_since=since)
        if activity is None:
            raise LookupError('campaign_email_ledger_unavailable')
        recent, engaged = set(), set()
        for send in activity['sends'].values():
            address = email_key(send['recipient'])
            if now - timedelta(days=7) <= send['at'] <= now:
                recent.add(address)
            if engagement and any(since <= when <= now for kind, when in send['events'].items()
                                  if kind in ('open', 'click')):
                engaged.add(address)
        return activity['suppressed'], recent, engaged

    def _select(self, filters):
        selected, minimum, maximum, spend, engaged = campaign_filters(filters)
        now = self.now()
        blacklisted, recent, interacted = self._activity(now, engagement=engaged)
        facts = self.maintenance.facts(latest=True)
        config = load_config(self.maintenance.config_path)[0]
        excluded = Counter()
        members = []
        for buyer in buyers(facts, facts.day, config, excluded):
            if (any(buyer[key] != value for key, value in selected.items())
                    or not minimum <= buyer['days'] <= maximum or buyer['amount'] < spend):
                continue
            address = buyer['email']
            if address in blacklisted:
                excluded['blacklisted'] += 1
            elif address in recent:
                excluded['recent_auto_email'] += 1
            elif engaged and address not in interacted and buyer['updated'] < now - timedelta(days=90):
                excluded['not_engaged'] += 1
            else:
                members.append((buyer['id'], address))
        members.sort()
        return dict(count=len(members), excluded=dict(excluded), as_of=facts.cutoff.isoformat(),
                    engagement=ENGAGEMENT if engaged else None,
                    fingerprint=digest([filters, members])), members

    def preview(self, filters):
        return self._select(filters)[0]

    def list(self):
        with self.ledger.db() as db:
            rows = db.execute("""SELECT c.tag,c.name,c.count,c.state,c.planned_at,c.actual_at,c.mamba_id,c.issue,
                                  sum(CASE WHEN m.state='accepted' THEN 1 ELSE 0 END) AS accepted,
                                  sum(CASE WHEN m.state IN ('manual','exported') THEN 1 ELSE 0 END) AS manual,
                                  sum(CASE WHEN m.state='excluded' THEN 1 ELSE 0 END) AS excluded
                                  FROM (SELECT * FROM maintenance_campaigns ORDER BY planned_at DESC LIMIT 100) c
                                  LEFT JOIN maintenance_campaign_members m ON m.tag=c.tag
                                  GROUP BY c.tag ORDER BY c.planned_at DESC,c.tag""")
            return [dict(row) for row in rows]

    def prepare(self, actor, data):
        name, slug, method = data['name'], data['slug'], data['method']
        if not isinstance(name, str) or not name.strip() or len(name) > 120:
            raise ValueError('campaign_name')
        if not isinstance(slug, str) or len(slug) > 36 or not SLUG.fullmatch(slug):
            raise ValueError('campaign_slug')
        if method not in ('events', 'csv'):
            raise ValueError('campaign_import_method')
        now, planned = self.now(), timestamp(data['planned_at'])
        tag = f'CAMP-{planned:%Y%m%d}-{slug}'
        summary, members = self._select(data['filters'])
        if not members or summary['fingerprint'] != data['fingerprint']:
            raise ValueError('campaign_preview_changed')
        with self.ledger.db(write=True) as db:
            prior = db.execute('SELECT * FROM maintenance_campaigns WHERE tag=?', (tag,)).fetchone()
            values = (name.strip(), planned.isoformat(), summary['fingerprint'], method)
            if prior is not None:
                if tuple(prior[key] for key in ('name','planned_at','fingerprint','method')) != values:
                    raise ValueError('campaign_tag_exists')
                return dict(tag=tag, state=prior['state'])
            db.execute("""INSERT INTO maintenance_campaigns
                          (tag,name,count,fingerprint,planned_at,state,method,actor,updated_at)
                          VALUES(?,?,?,?,?,'queued',?,?,?)""",
                       (tag, name.strip(), len(members), summary['fingerprint'], planned.isoformat(),
                        method, actor, now.isoformat()))
            db.executemany("INSERT INTO maintenance_campaign_members VALUES(?,?,?,'pending')",
                           ((tag, ident, email) for ident, email in members))
        return dict(tag=tag, state='queued')

    def _load(self, db, tag):
        if not isinstance(tag, str) or not TAG.fullmatch(tag):
            raise ValueError('campaign_tag')
        row = db.execute('SELECT * FROM maintenance_campaigns WHERE tag=?', (tag,)).fetchone()
        if row is None:
            raise LookupError('campaign_not_found')
        return row

    def _members(self, db, tag, states):
        return [dict(row) for row in db.execute(
            'SELECT customer_id,email,state FROM maintenance_campaign_members WHERE tag=? ORDER BY email',
            (tag,)) if row['state'] in states]

    def _save_states(self, tag, states):
        with self.ledger.db(write=True) as db:
            db.executemany('UPDATE maintenance_campaign_members SET state=? WHERE tag=? AND email=?',
                           ((state, tag, email) for email, state in states))
            db.execute('UPDATE maintenance_campaigns SET updated_at=? WHERE tag=?', (self.now().isoformat(), tag))

    def run(self):
        now = self.now()
        with self.ledger.db(write=True) as db:
            db.execute("""UPDATE maintenance_campaigns SET state='attention',issue='campaign_interrupted'
                          WHERE state='importing' AND updated_at<?""", ((now - timedelta(minutes=20)).isoformat(),))
            if db.execute("SELECT 1 FROM maintenance_campaigns WHERE state='importing'").fetchone():
                return
            row = db.execute("SELECT tag,method FROM maintenance_campaigns WHERE state='queued' ORDER BY updated_at LIMIT 1").fetchone()
            if row is None:
                return
            tag = row['tag']
            db.execute("UPDATE maintenance_campaigns SET state='importing',updated_at=? WHERE tag=?", (now.isoformat(), tag))
            members = self._members(db, tag, {'pending'})
        state, issue = 'ready', None
        try:
            self._import(tag, row['method'], members)
        except (LookupError, OSError, ValueError, TypeError, sqlite3.Error) as error:
            state, issue = 'attention', str(error) if str(error) in ('campaign_email_ledger_unavailable',
                'campaign_event_unknown') else 'campaign_import_interrupted'
        with self.ledger.db(write=True) as db:
            db.execute('UPDATE maintenance_campaigns SET state=?,issue=?,updated_at=? WHERE tag=?',
                       (state, issue, self.now().isoformat(), tag))

    def _import(self, tag, method, members):
        wanted = {member['email'] for member in members}
        contacts = self.adapter.audience(wanted)
        # The audience scan imports Mamba opt-outs. Check after the scan and
        # during long imports so FS receipts can continue arriving.
        for offset in range(0, len(members), 128):
            suppressed, recent, _ = self._activity(self.now())
            results = []
            for member in members[offset:offset + 128]:
                email = member['email']
                contact = contacts.get(email)
                if (email in suppressed or email in recent or (email in contacts and contact is None)
                        or (contact and not contact['subscribed'])):
                    result = 'excluded'
                elif method == 'csv' or not contact or not contact['origin']:
                    result = 'manual'
                elif tag in contact['tags']:
                    result = 'accepted'
                else:
                    event = dict(endpoint='customers/update', source_id='fs-camp-' + digest([tag, contact['origin']])[:32],
                                 data=dict(id=contact['origin'], tags=[*contact['tags'], tag], ignore_flow='Y'))
                    self._save_states(tag, [(email, 'submitting')])
                    try:
                        self.adapter.write(event)
                        self._save_states(tag, [(email, 'accepted')])
                        continue
                    except MambaEventRejected:
                        result = 'manual'
                    except (ValueError, OSError) as error:
                        self._save_states(tag, [(email, 'unknown'), *results])
                        raise ValueError('campaign_event_unknown') from error
                results.append((email, result))
            self._save_states(tag, results)

    def export(self, tag):
        suppressed, recent, _ = self._activity(self.now())
        with self.ledger.db(write=True) as db:
            campaign = self._load(db, tag)
            if campaign['state'] != 'ready' or campaign['actual_at']:
                raise ValueError('campaign_export_unavailable')
            members = self._members(db, tag, {'manual','exported'})
            rows = []
            for item in members:
                email = item['email']
                if email in suppressed or email in recent:
                    # A prior download may already have been imported in Mamba.
                    if item['state'] == 'manual':
                        db.execute("UPDATE maintenance_campaign_members SET state='excluded' WHERE tag=? AND email=?",
                                   (tag, email))
                    continue
                db.execute("UPDATE maintenance_campaign_members SET state='exported' WHERE tag=? AND email=?",
                           (tag, email))
                rows.append(dict(email=email, tags=[tag]))
            return rows

    def record_sent(self, actor, tag, actual_at, mamba_id):
        now, actual = self.now(), timestamp(actual_at)
        if actual > now or (mamba_id is not None and
                            (not isinstance(mamba_id, str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', mamba_id))):
            raise ValueError('campaign_sent_details')
        with self.ledger.db(write=True) as db:
            campaign = self._load(db, tag)
            if campaign['state'] != 'ready':
                raise ValueError('campaign_not_ready')
            if db.execute("SELECT 1 FROM maintenance_campaign_members WHERE tag=? AND state='manual' LIMIT 1",
                          (tag,)).fetchone():
                raise ValueError('campaign_csv_not_exported')
            if campaign['actual_at'] and (campaign['actual_at'], campaign['mamba_id']) != (actual.isoformat(), mamba_id):
                raise ValueError('campaign_sent_already_recorded')
            db.execute('UPDATE maintenance_campaigns SET actual_at=?,mamba_id=?,sent_by=?,updated_at=? WHERE tag=?',
                       (actual.isoformat(), mamba_id, actor, now.isoformat(), tag))
        return dict(tag=tag, actual_at=actual.isoformat())

    def review(self, tag):
        with self.ledger.db() as db:
            campaign = self._load(db, tag)
            members = self._members(db, tag, {'accepted','exported'})
        start = timestamp(campaign['actual_at']) if campaign['actual_at'] else None
        result = dict(tag=tag, utm_orders=None, utm_scope=UTM)
        if start is None:
            return dict(result, state='unsent')
        end = start + timedelta(days=7)
        facts = self.maintenance.facts(latest=True)
        result.update(start=start.isoformat(), end=end.isoformat(), as_of=facts.cutoff.isoformat())
        if end > self.now():
            return dict(result, state='observing')
        if not facts.covered(start, end):
            return dict(result, state='coverage_missing')
        orders = {row['order_key']: row for row in
                  facts.campaign_orders({item['customer_id'] for item in members}, start, end)
                  if row['valid'] and str(row['gid']) == GID and start <= payment(row) < end}
        amounts = [row['amount_usd'] for row in orders.values()]
        coupons = [row.get('coupons') for row in orders.values()]
        return dict(result, state='ready', orders=len(orders),
                    amount_usd=f"{sum((Decimal(str(value)) for value in amounts if value is not None), Decimal(0)):.2f}",
                    unknown_amount_orders=amounts.count(None), coupon_orders=sum(bool(value) for value in coupons),
                    unknown_coupon_orders=coupons.count(None))
