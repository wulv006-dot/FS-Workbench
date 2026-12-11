"""Prepare and audit Mamba campaign tags against a frozen FC27 audience."""
from base64 import b64encode
from collections import Counter
import csv
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
import json
import logging
import re
import sqlite3
from time import perf_counter, thread_time, time

from customer_segments import SHANGHAI, load_config
from maintenance_audience import COUNTRY, PLATFORMS, STAGE_TAGS, buyers
from maintenance_campaign_effects import channel_costs, measure_orders, order_metrics, read_ga4, utm_query
from maintenance_email import campaign_mail_history, channel, frequency_reason, read_coupon_activity
from maintenance_mamba_sync import MambaAudience, MambaEventRejected
from maintenance_review import canonical, coupon_time, digest, email_key, valid_email
from maintenance_stages import GID, day_start, payment


ENGAGEMENT = '近 90 天有 FS 邮件打开或点击回执，或有 FC27 有效付款'
UTM = 'FS 订单投影没有 utm_campaign 字段'
SLUG = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')
TAG = re.compile(r'CAMP-[0-9]{8}-[a-z0-9]+(?:-[a-z0-9]+)*')
RECEIPTS = ('delivered', 'opened', 'clicked', 'unsubscribed', 'bounced')
UNRESOLVED = {'unknown','submitting'}
MAMBA_IMPORT_NOTE = '说明：不要删除和修改黄色背景行，手机号码、邮箱必须填写一个。如果手机号没有国家区号，填写国家二字代码即可'
MAMBA_IMPORT_HEADERS = ('First name', 'Last name', '邮箱', '手机号码(包含国家区号例：+1**********)', '国家二字代码')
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
CREATE TABLE IF NOT EXISTS maintenance_campaign_requests (
    tag TEXT NOT NULL, email TEXT NOT NULL, source_id TEXT NOT NULL UNIQUE, origin_id TEXT NOT NULL,
    payload TEXT NOT NULL, PRIMARY KEY(tag,email)
);
CREATE TABLE IF NOT EXISTS maintenance_campaign_delivery (
    tag TEXT PRIMARY KEY, final_count INTEGER NOT NULL, sent_count INTEGER NOT NULL,
    coupon_id TEXT, coupon_batch TEXT, receipts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS maintenance_campaign_contacts (
    tag TEXT NOT NULL, email TEXT NOT NULL, contacted_at REAL NOT NULL, PRIMARY KEY(tag,email)
);
CREATE TABLE IF NOT EXISTS maintenance_campaign_receipt_details (
    tag TEXT PRIMARY KEY, as_of TEXT NOT NULL, counts TEXT, link_clicks TEXT
);
CREATE INDEX IF NOT EXISTS maintenance_campaign_contacts_email ON maintenance_campaign_contacts(email,contacted_at);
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


def mamba_import_xlsx(addresses):
    from openpyxl import Workbook
    from openpyxl.styles import PatternFill

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = 'Sheet1'
    sheet.merge_cells('A1:E1')
    yellow = PatternFill(fill_type='solid', fgColor='FFFFFF00')
    sheet['A1'] = MAMBA_IMPORT_NOTE
    sheet['A1'].fill = yellow
    for column, header in enumerate(MAMBA_IMPORT_HEADERS, 1):
        sheet.cell(row=2, column=column, value=header).fill = yellow
    for column, width in zip('ABCDE', (25.75, 23.5, 35.375, 76.25, 51.0)):
        sheet.column_dimensions[column].width = width
    for row, address in enumerate(addresses, 3):
        sheet.cell(row=row, column=3, value=address).data_type = 's'
    with BytesIO() as output:
        workbook.save(output)
        return b64encode(output.getvalue()).decode('ascii')


def campaign_filters(raw):
    options = dict(tier=('high', 'ultra', 'other'), stage=STAGE_TAGS, platform=PLATFORMS)
    bounds = {'min_days', 'max_days', 'min_spend', 'country', 'engaged', 'paid_from', 'paid_through'}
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
    paid_window = None
    if 'paid_from' in raw or 'paid_through' in raw:
        try:
            first, last = (date.fromisoformat(raw[key]) for key in ('paid_from', 'paid_through'))
            if first > last or (first.isoformat(), last.isoformat()) != (raw['paid_from'], raw['paid_through']):
                raise ValueError
            paid_window = day_start(first), day_start(last + timedelta(days=1))
        except (KeyError, TypeError, ValueError, OverflowError):
            raise ValueError('campaign_paid_window') from None
    return selected, minimum, maximum, spend, engaged, paid_window


def timestamp(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError('campaign_timestamp')
    at = datetime.fromisoformat(value)
    if at.tzinfo is None:
        raise ValueError('campaign_timestamp')
    return at.astimezone(SHANGHAI)


def delivery_details(sent_count, coupon_id, coupon_batch, receipts):
    if type(sent_count) is not int or sent_count < 0:
        raise ValueError('campaign_sent_count')
    if coupon_id is not None and (not isinstance(coupon_id, str) or not re.fullmatch(r'[1-9][0-9]{0,19}', coupon_id)):
        raise ValueError('campaign_coupon_id')
    if coupon_batch is not None and (not isinstance(coupon_batch, str) or
                                     not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', coupon_batch)):
        raise ValueError('campaign_coupon_batch')
    if receipts is None:
        receipts = {}
    if (not isinstance(receipts, dict) or set(receipts) - set(RECEIPTS)
            or any(type(value) is not int or value < 0 for value in receipts.values())):
        raise ValueError('campaign_receipt_counts')
    return sent_count, coupon_id, coupon_batch, canonical(receipts)


def coupon_orders(admin, orders, start, end, coupon_id, coupon_batch):
    numbers = {str(row['order_no']) for row in orders}
    if not numbers:
        return 0
    try:
        matched = set()
        for row in admin.logs(start, end):
            number = str(row.get('order_no') or '')
            if number not in numbers or not start <= coupon_time(row.get('use_time')) < end:
                continue
            coupon = row.get('memberCoupon') or {}
            if coupon_id is not None and str(row.get('coupon_id') or coupon.get('coupon_id')) != coupon_id:
                continue
            if coupon_batch is not None and coupon.get('grant_batch_no') != coupon_batch:
                continue
            matched.add(number)
        return len(matched)
    except (LookupError, OSError, TypeError, ValueError, sqlite3.Error):
        return None


class Campaigns:
    def __init__(self, maintenance, adapter=None, activity=None, *, costs=channel_costs, ga4=read_ga4):
        self.maintenance = maintenance
        self.adapter = adapter if adapter is not None else MambaAudience()
        self.activity = activity if activity is not None else read_coupon_activity
        self.costs, self.ga4 = costs, ga4
        with maintenance.ledger.db() as db:
            db.executescript(SCHEMA)

    @property
    def ledger(self):
        return self.maintenance.ledger

    def now(self):
        return self.maintenance.clock().astimezone(SHANGHAI)

    def _receipt_activity(self, *, suppressions=True, **options):
        activity = self.activity(suppressions=suppressions, **options)
        if activity is None:
            raise LookupError('campaign_email_ledger_unavailable')
        return activity

    def _activity(self, now, *, engagement=False, tag=None, db=None, recipient=None):
        since = now - timedelta(days=90)
        activity = self._receipt_activity(engagement=engagement, engagement_since=since, include_reminders=True,
                                          frequency_at=now, recipient=recipient, suppressions=recipient is None)
        recent, engaged = set(), set()
        for send in activity['sends'].values():
            address = email_key(send['recipient'])
            if now - timedelta(days=7) <= send['at'] <= now:
                recent.add(address)
            if engagement and any(since <= when <= now for kind, when in send['events'].items()
                                  if kind in ('open', 'click')):
                engaged.add(address)
        campaigns = campaign_mail_history(self.ledger, now, recipient, skip_tag=tag, db=db)
        automatic = activity.get('history', {})
        limits = {address: frequency_reason(automatic.get(address, []) + campaigns[address], now)
                  for address in automatic.keys() | campaigns.keys()}
        return activity['suppressed'], recent, engaged, limits

    def _select(self, filters):
        selected, minimum, maximum, spend, engaged, paid_window = campaign_filters(filters)
        now = self.now()
        started, cpu_started = perf_counter(), thread_time()
        blacklisted, recent, interacted, limits = self._activity(now, engagement=engaged)
        receipts_done = perf_counter()
        facts_timing = {}
        facts = self.maintenance.facts(latest=True, timing=facts_timing)
        if paid_window and not facts.covered(*paid_window):
            raise ValueError('campaign_paid_coverage_missing')
        facts_done = perf_counter()
        config = load_config(self.maintenance.config_path)[0]
        excluded = Counter()
        members = []
        for buyer in buyers(facts, facts.day, config, excluded, paid_window=paid_window):
            if (any(buyer[key] != value for key, value in selected.items())
                    or not minimum <= buyer['days'] <= maximum or buyer['amount'] < spend):
                continue
            address = buyer['email']
            if address in blacklisted:
                excluded['blacklisted'] += 1
            elif address in recent:
                excluded['recent_auto_email'] += 1
            elif limits.get(address):
                excluded[limits[address]] += 1
            elif engaged and address not in interacted and buyer['updated'] < now - timedelta(days=90):
                excluded['not_engaged'] += 1
            else:
                members.append((buyer['id'], address))
        members.sort()
        finished = perf_counter()
        if finished - started >= 1:
            logging.getLogger(__name__).warning(
                'Customer campaign selection timing receipts_ms=%.0f facts_ms=%.0f filter_ms=%.0f cpu_ms=%.0f '
                'lock_wait_ms=%.0f token_ms=%.0f load_ms=%.0f',
                (receipts_done - started) * 1000, (facts_done - receipts_done) * 1000,
                (finished - facts_done) * 1000, (thread_time() - cpu_started) * 1000,
                facts_timing.get('lock_wait_ms', 0), facts_timing.get('token_ms', 0), facts_timing.get('load_ms', 0))
        return dict(count=len(members), excluded=dict(excluded), as_of=facts.cutoff.isoformat(),
                    engagement=ENGAGEMENT if engaged else None,
                    fingerprint=digest([filters, members])), members

    def preview(self, filters):
        return self._select(filters)[0]

    def list(self):
        with self.ledger.db() as db:
            rows = db.execute("""SELECT c.tag,c.name,c.count,c.state,c.planned_at,c.actual_at,c.mamba_id,c.issue,
                                  d.sent_count,d.coupon_id,d.coupon_batch,coalesce(r.counts,d.receipts) AS receipts,
                                  r.as_of AS receipts_at,r.link_clicks,
                                  coalesce(d.final_count,sum(CASE WHEN m.state IN ('accepted','exported')
                                                                 THEN 1 ELSE 0 END)) AS final_count,
                                  sum(CASE WHEN m.state='accepted' THEN 1 ELSE 0 END) AS accepted,
                                  sum(CASE WHEN m.state IN ('manual','exported') THEN 1 ELSE 0 END) AS manual,
                                  sum(CASE WHEN m.state IN ('unknown','submitting') THEN 1 ELSE 0 END) AS unresolved,
                                  sum(CASE WHEN m.state='excluded' THEN 1 ELSE 0 END) AS excluded
                                  FROM (SELECT * FROM maintenance_campaigns ORDER BY planned_at DESC LIMIT 100) c
                                  LEFT JOIN maintenance_campaign_members m ON m.tag=c.tag
                                  LEFT JOIN maintenance_campaign_delivery d ON d.tag=c.tag
                                  LEFT JOIN maintenance_campaign_receipt_details r ON r.tag=c.tag
                                  GROUP BY c.tag ORDER BY c.planned_at DESC,c.tag""")
            items = [dict(row, receipts=json.loads(row['receipts']) if row['receipts'] else {}) for row in rows]
            for item in items:
                item['utm_query'] = utm_query(item['tag'])
                if item['link_clicks'] is not None:
                    item['link_clicks'] = json.loads(item['link_clicks'])
                if item['unresolved']:
                    item['pending_requests'] = [dict(row) for row in db.execute(
                        """SELECT r.source_id,m.state FROM maintenance_campaign_requests r
                           JOIN maintenance_campaign_members m ON m.tag=r.tag AND m.email=r.email
                           WHERE r.tag=? AND m.state IN ('unknown','submitting') ORDER BY r.source_id""",
                        (item['tag'],))]
            return items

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
                return dict(tag=tag, state=prior['state'], utm_query=utm_query(tag))
            db.execute("""INSERT INTO maintenance_campaigns
                          (tag,name,count,fingerprint,planned_at,state,method,actor,updated_at)
                          VALUES(?,?,?,?,?,'queued',?,?,?)""",
                       (tag, name.strip(), len(members), summary['fingerprint'], planned.isoformat(),
                        method, actor, now.isoformat()))
            db.executemany("INSERT INTO maintenance_campaign_members VALUES(?,?,?,'pending')",
                           ((tag, ident, email) for ident, email in members))
        return dict(tag=tag, state='queued', utm_query=utm_query(tag))

    def _load(self, db, tag):
        if not isinstance(tag, str) or not TAG.fullmatch(tag):
            raise ValueError('campaign_tag')
        row = db.execute('SELECT * FROM maintenance_campaigns WHERE tag=?', (tag,)).fetchone()
        if row is None:
            raise LookupError('campaign_not_found')
        return row

    def _members(self, db, tag, states):
        return [dict(row) for row in db.execute(
            """SELECT m.customer_id,m.email,m.state,EXISTS (
                   SELECT 1 FROM maintenance_campaign_contacts c WHERE c.tag=m.tag AND c.email=m.email
               ) AS contacted FROM maintenance_campaign_members m WHERE m.tag=? ORDER BY m.email""",
            (tag,)) if row['state'] in states]

    @staticmethod
    def _unresolved_count(db, tag):
        return db.execute("""SELECT count(*) FROM maintenance_campaign_members
                             WHERE tag=? AND state IN ('unknown','submitting')""", (tag,)).fetchone()[0]

    def _save_states(self, tag, states, *, rejected_email=None):
        now = self.now()
        with self.ledger.db(write=True) as db:
            db.executemany('UPDATE maintenance_campaign_members SET state=? WHERE tag=? AND email=?',
                           ((state, tag, email) for email, state in states))
            self._record_contacts(db, tag, (email for email, state in states if state == 'accepted'), now)
            if rejected_email is not None:
                db.execute('DELETE FROM maintenance_campaign_contacts WHERE tag=? AND email=?', (tag, rejected_email))
            db.execute('UPDATE maintenance_campaigns SET updated_at=? WHERE tag=?', (now.isoformat(), tag))

    @staticmethod
    def _record_contacts(db, tag, addresses, now):
        db.executemany('INSERT OR IGNORE INTO maintenance_campaign_contacts VALUES(?,?,?)',
                       ((tag, email, now.timestamp()) for email in addresses))

    def void(self, actor, tag):
        with self.ledger.db(write=True) as db:
            campaign = self._load(db, tag)
            if campaign['state'] == 'void':
                return dict(tag=tag, state='void')
            if campaign['state'] not in ('queued', 'ready', 'attention') or campaign['actual_at']:
                raise ValueError('campaign_void_unavailable')
            db.execute("UPDATE maintenance_campaigns SET state='void',actor=?,updated_at=? WHERE tag=?",
                       (actor, self.now().isoformat(), tag))
        return dict(tag=tag, state='void')

    def retry_import(self, tag):
        with self.ledger.db(write=True) as db:
            campaign = self._load(db, tag)
            if campaign['state'] != 'attention' or (campaign['actual_at'] and not self._unresolved_count(db, tag)):
                raise ValueError('campaign_retry_unavailable')
            db.execute("UPDATE maintenance_campaigns SET state='queued',updated_at=? WHERE tag=?",
                       (self.now().isoformat(), tag))
        return dict(tag=tag, state='queued')

    def run(self):
        now = self.now()
        with self.ledger.db(write=True) as db:
            db.execute("""UPDATE maintenance_campaigns SET state='attention',issue='campaign_interrupted'
                          WHERE state='importing' AND updated_at<?""", ((now - timedelta(minutes=20)).isoformat(),))
            if db.execute("SELECT 1 FROM maintenance_campaigns WHERE state='importing'").fetchone():
                return
            row = db.execute("SELECT tag,method,actual_at FROM maintenance_campaigns WHERE state='queued' ORDER BY updated_at LIMIT 1").fetchone()
            if row is None:
                return
            tag = row['tag']
            db.execute("UPDATE maintenance_campaigns SET state='importing',updated_at=? WHERE tag=?", (now.isoformat(), tag))
            states = UNRESOLVED if row['actual_at'] else UNRESOLVED | {'pending'}
            members = self._members(db, tag, states)
            requests = {row['email']: dict(row) for row in db.execute(
                'SELECT * FROM maintenance_campaign_requests WHERE tag=?', (tag,))}
        state, issue = 'ready', None
        try:
            unresolved = (self._reconcile_sent(tag, members, requests) if row['actual_at']
                          else self._import(tag, row['method'], members, requests))
            if unresolved:
                state, issue = 'attention', 'campaign_event_unknown'
        except (LookupError, OSError, ValueError, TypeError, sqlite3.Error) as error:
            state, issue = 'attention', (str(error) if str(error) == 'campaign_email_ledger_unavailable'
                                         else 'campaign_import_interrupted')
        with self.ledger.db(write=True) as db:
            db.execute('UPDATE maintenance_campaigns SET state=?,issue=?,updated_at=? WHERE tag=?',
                       (state, issue, self.now().isoformat(), tag))

    def _reconcile_sent(self, tag, members, requests):
        wanted = {member['email'] for member in members if member['email'] in requests}
        contacts = self.adapter.audience(wanted, scan_suppressions=False) if wanted else {}
        confirmed = [email for email in wanted if (contact := contacts.get(email))
                     and contact['origin'] == requests[email]['origin_id'] and tag in contact['tags']]
        if confirmed:
            with self.ledger.db(write=True) as db:
                db.executemany("UPDATE maintenance_campaign_members SET state='accepted' WHERE tag=? AND email=?",
                               ((tag, email) for email in confirmed))
                self._record_contacts(db, tag, confirmed, coupon_time(
                    db.execute('SELECT actual_at FROM maintenance_campaigns WHERE tag=?', (tag,)).fetchone()[0]))
                db.execute("""UPDATE maintenance_campaign_delivery SET final_count=(
                                  SELECT count(*) FROM maintenance_campaign_members
                                  WHERE tag=? AND state IN ('accepted','exported')
                              ) WHERE tag=?""", (tag, tag))
        return len(confirmed) != len(members)

    def _submit_event(self, tag, email, event):
        with self.ledger.db(write=True) as db:
            now = self.now()
            contacted = db.execute('SELECT 1 FROM maintenance_campaign_contacts WHERE tag=? AND email=?',
                                   (tag, email)).fetchone()
            if not contacted:
                _, recent, _, limits = self._activity(now, tag=tag, db=db, recipient=email)
                if email in recent or limits.get(email):
                    return 'excluded'
            payload = canonical(event)
            prior = db.execute('SELECT payload FROM maintenance_campaign_requests WHERE tag=? AND email=?',
                               (tag, email)).fetchone()
            if prior is None:
                db.execute('INSERT INTO maintenance_campaign_requests VALUES(?,?,?,?,?)',
                           (tag, email, event['source_id'], event['data']['id'], payload))
            elif prior['payload'] != payload:
                raise ValueError('campaign_event_identity')
            db.execute("UPDATE maintenance_campaign_members SET state='submitting' WHERE tag=? AND email=?", (tag, email))
            self._record_contacts(db, tag, (email,), now)
            db.execute('UPDATE maintenance_campaigns SET updated_at=? WHERE tag=?', (now.isoformat(), tag))
        try:
            self.adapter.write(event)
            state = 'accepted'
        except MambaEventRejected:
            state = 'manual'
        except (ValueError, OSError):
            state = 'unknown'
        self._save_states(tag, [(email, state)], rejected_email=email if state == 'manual' else None)
        return state

    def _recover_event(self, tag, email, contact, request, blocked):
        if not request or not contact or contact['origin'] != request['origin_id']:
            return 'unknown'
        if tag in contact['tags']:
            return 'accepted'
        event = json.loads(request['payload'])
        if blocked or set(contact['tags']) != set(event['data']['tags']) - {tag}:
            return 'unknown'
        return self._submit_event(tag, email, event)

    def _import(self, tag, method, members, requests):
        wanted = {member['email'] for member in members}
        contacts = self.adapter.audience(wanted)
        blocked = False
        # The audience scan imports Mamba opt-outs. Check after the scan and
        # during long imports so FS receipts can continue arriving.
        for offset in range(0, len(members), 128):
            suppressed, recent, _, limits = self._activity(self.now(), tag=tag)
            results = []
            for member in members[offset:offset + 128]:
                email = member['email']
                contact = contacts.get(email)
                opted_out = email in suppressed or (contact is not None and not contact['subscribed'])
                unresolved = member['state'] in UNRESOLVED
                if unresolved and member['contacted']:
                    result = self._recover_event(tag, email, contact, requests.get(email), blocked or opted_out)
                elif opted_out or email in recent or limits.get(email):
                    result = 'excluded'
                elif unresolved:
                    result = self._recover_event(tag, email, contact, requests.get(email), blocked)
                elif email in contacts and contact is None:
                    result = 'excluded'
                elif method == 'csv' or not contact or not contact['origin']:
                    result = 'manual'
                elif tag in contact['tags']:
                    result = 'accepted'
                elif blocked:
                    continue
                else:
                    event = dict(endpoint='customers/update', source_id='fs-camp-' + digest([tag, contact['origin']])[:32],
                                 data=dict(id=contact['origin'], tags=[*contact['tags'], tag], ignore_flow='Y'))
                    result = self._submit_event(tag, email, event)
                blocked = blocked or result == 'unknown'
                results.append((email, result))
            self._save_states(tag, results)
        return blocked

    def export(self, tag, *, format='csv'):
        if format not in ('csv', 'xlsx'):
            raise ValueError('campaign_export_format')
        with self.ledger.db(write=True) as db:
            campaign = self._load(db, tag)
            if campaign['state'] not in ('ready','attention') or campaign['actual_at']:
                raise ValueError('campaign_export_unavailable')
            now = self.now()
            suppressed, recent, _, limits = self._activity(now, tag=tag, db=db)
            members = self._members(db, tag, {'manual','exported'})
            rows = []
            filtered_count = 0
            for item in members:
                email = item['email']
                if email in suppressed or email in recent or limits.get(email):
                    if item['state'] == 'manual':
                        db.execute("UPDATE maintenance_campaign_members SET state='excluded' WHERE tag=? AND email=?",
                                   (tag, email))
                    filtered_count += 1
                    continue
                db.execute("UPDATE maintenance_campaign_members SET state='exported' WHERE tag=? AND email=?",
                           (tag, email))
                rows.append(dict(email=email, tags=[tag]))
            self._record_contacts(db, tag, (row['email'] for row in rows), now)
            if format == 'xlsx':
                return dict(filename=f'{tag}-mamba.xlsx', count=len(rows), filtered_count=filtered_count,
                            xlsx=mamba_import_xlsx(row['email'] for row in rows) if rows else None)
            return dict(items=rows, filtered_count=filtered_count)

    def record_sent(self, actor, tag, actual_at, mamba_id, sent_count, *, coupon_id=None, coupon_batch=None, receipts=None):
        now, actual = self.now(), timestamp(actual_at)
        if actual > now or (mamba_id is not None and
                            (not isinstance(mamba_id, str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', mamba_id))):
            raise ValueError('campaign_sent_details')
        details = delivery_details(sent_count, coupon_id, coupon_batch, receipts)
        with self.ledger.db(write=True) as db:
            campaign = self._load(db, tag)
            if campaign['state'] not in ('ready','attention'):
                raise ValueError('campaign_not_ready')
            if campaign['actual_at']:
                prior = db.execute('SELECT sent_count,coupon_id,coupon_batch,receipts FROM maintenance_campaign_delivery WHERE tag=?',
                                   (tag,)).fetchone()
                if (campaign['actual_at'], campaign['mamba_id']) == (actual.isoformat(), mamba_id) and prior and tuple(prior) == details:
                    return dict(tag=tag, actual_at=actual.isoformat())
                raise ValueError('campaign_sent_already_recorded')
            members = self._members(db, tag, {'accepted','exported'})
            if sent_count > campaign['count']:
                raise ValueError('campaign_sent_count')
            if any(value > sent_count for value in (receipts or {}).values()):
                raise ValueError('campaign_receipt_counts')
            if sent_count:
                # Existing handoffs already have a timestamp. Older records only have the campaign clock.
                self._record_contacts(db, tag, (member['email'] for member in members),
                                      min(actual, coupon_time(campaign['updated_at'])))
            db.execute('INSERT INTO maintenance_campaign_delivery VALUES(?,?,?,?,?,?)', (tag, len(members), *details))
            if receipts:
                db.execute('INSERT INTO maintenance_campaign_receipt_details(tag,as_of) VALUES(?,?)',
                           (tag, now.isoformat()))
            db.execute('UPDATE maintenance_campaigns SET actual_at=?,mamba_id=?,sent_by=?,updated_at=? WHERE tag=?',
                       (actual.isoformat(), mamba_id, actor, now.isoformat(), tag))
        return dict(tag=tag, actual_at=actual.isoformat())

    def record_receipts(self, tag, receipts, *, link_clicks=None):
        now = self.now().isoformat()
        with self.ledger.db(write=True) as db:
            campaign = self._load(db, tag)
            delivery = db.execute('SELECT * FROM maintenance_campaign_delivery WHERE tag=?', (tag,)).fetchone()
            if not campaign['actual_at'] or delivery is None:
                raise ValueError('campaign_not_sent')
            if not isinstance(receipts, dict) or (not receipts and link_clicks is None):
                raise ValueError('campaign_receipt_counts')
            previous = db.execute('SELECT counts,link_clicks FROM maintenance_campaign_receipt_details WHERE tag=?',
                                  (tag,)).fetchone()
            original = previous['counts'] if previous and previous['counts'] is not None else delivery['receipts']
            counts = json.loads(original) | receipts
            sent, _, _, encoded = delivery_details(delivery['sent_count'], None, None, counts)
            if any(count > sent for count in counts.values()):
                raise ValueError('campaign_receipt_counts')
            if (link_clicks is not None and (not isinstance(link_clicks, dict) or len(link_clicks) > 30
                    or any(not isinstance(link, str) or not 0 < len(link) <= 300
                           or link != link.strip() or not link.isprintable()
                           or type(value) is not int or not 0 <= value <= sent
                           for link, value in link_clicks.items()))):
                raise ValueError('campaign_receipt_links')
            encoded_links = previous['link_clicks'] if previous else None
            if link_clicks is not None:
                encoded_links = canonical(link_clicks)
            db.execute('INSERT OR REPLACE INTO maintenance_campaign_receipt_details VALUES(?,?,?,?)',
                       (tag, now, encoded, encoded_links))
        return dict(tag=tag, receipts_at=now)

    def review(self, tag):
        with self.ledger.db() as db:
            campaign = self._load(db, tag)
            members = self._members(db, tag, {'accepted','exported'})
            pending_members = self._unresolved_count(db, tag)
            delivery = db.execute('SELECT * FROM maintenance_campaign_delivery WHERE tag=?', (tag,)).fetchone()
            receipt = db.execute('SELECT as_of,counts,link_clicks FROM maintenance_campaign_receipt_details WHERE tag=?',
                                 (tag,)).fetchone()
        result = dict(tag=tag, utm_orders=None, utm_scope=UTM, utm_query=utm_query(tag),
                      pending_members=pending_members)
        if not campaign['actual_at']:
            return dict(result, state='unsent')
        start = timestamp(campaign['actual_at'])
        facts, now = self.maintenance.facts(latest=True), self.now()
        sent = delivery['sent_count'] if delivery else None
        encoded = receipt['counts'] if receipt and receipt['counts'] is not None else None
        if encoded is None and delivery:
            encoded = delivery['receipts']
        counts = json.loads(encoded) if encoded else {}
        links = json.loads(receipt['link_clicks']) if receipt and receipt['link_clicks'] else None

        def rate(value):
            return dict(count=value, rate=value / sent if sent and value is not None else None)

        mamba = dict(sent=sent, as_of=receipt['as_of'] if receipt else None,
                     events={key: rate(counts.get(key)) for key in RECEIPTS},
                     links={link: rate(value) for link, value in links.items()} if links is not None else None)
        ends = {days: start + timedelta(days=days) for days in (7, 14)}
        elapsed = {days: end for days, end in ends.items() if end <= now}
        covered = {days: end for days, end in elapsed.items() if facts.covered(start, end)}
        ga4 = self.ga4(tag, start, elapsed) if elapsed else {}
        orders, measured, cost_as_of, cost_issue = {}, [], None, None
        if covered and sent != 0:
            until = max(covered.values())
            orders = {row['order_key']: row for row in facts.campaign_orders(
                {item['customer_id'] for item in members}, start, until)
                if row['valid'] and str(row['gid']) == GID and start <= payment(row) < until}
            measured, cost_as_of, cost_issue = measure_orders(orders.values(), self.costs)

        windows = []
        for days, end in ends.items():
            state = 'ready' if days in covered else 'coverage_missing' if days in elapsed else 'observing'
            window = dict(days=days, end=end.isoformat(), state=state, ga4=ga4.get(days, dict(state='observing')))
            if days in covered:
                window['outcomes'] = order_metrics((row, profit) for row, profit in measured if payment(row) < end)
            windows.append(window)
        result.update(state=windows[0]['state'], start=start.isoformat(), end=ends[7].isoformat(),
                      as_of=facts.cutoff.isoformat(), cost_as_of=cost_as_of, cost_issue=cost_issue,
                      listed_recipients=len(members), mamba=mamba, windows=windows)
        if 7 in covered:
            result.update(self._legacy_review(start, ends[7], members, orders.values(), delivery))
        return result

    def _legacy_review(self, start, end, members, orders, delivery):
        """Maintain the original seven-day summary and coupon fields for existing callers."""
        activity = self.activity(suppression_times=True, suppressions=True) or {}
        suppressed = activity.get('suppressed', {})
        first_seen = activity.get('suppression_first_seen', {})
        eligible = {item['customer_id'] for item in members if item['email'] not in suppressed}
        rows = [row for row in orders if row['customer_id'] in eligible and payment(row) < end]
        post_send_suppressed = sum(first_seen[email] >= start.timestamp()
                                   for item in members if (email := item['email']) in first_seen)
        amounts = [row['amount_usd'] for row in rows]
        coupons = [row.get('coupons') for row in rows]
        specific = delivery and (delivery['coupon_id'] or delivery['coupon_batch'])
        uses = (coupon_orders(self.maintenance.admin, rows, start, end, delivery['coupon_id'], delivery['coupon_batch'])
                if specific else sum(bool(value) for value in coupons))
        return dict(orders=len(rows),
                    amount_usd=f"{sum((Decimal(str(value)) for value in amounts if value is not None), Decimal(0)):.2f}",
                    unknown_amount_orders=amounts.count(None), coupon_orders=uses,
                    coupon_scope='campaign_coupon' if specific else 'any_coupon',
                    unknown_coupon_orders=None if specific else coupons.count(None),
                    post_send_suppressed=post_send_suppressed)
