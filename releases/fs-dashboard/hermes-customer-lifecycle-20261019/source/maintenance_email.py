"""Maintenance coupon notifications backed by the existing Mamba send ledger."""
from collections import Counter, defaultdict
from contextlib import ExitStack, closing, nullcontext
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from html import escape, unescape
import importlib.util
import json
from pathlib import Path
import re
import sqlite3
from subprocess import SubprocessError
from time import time
from urllib.parse import parse_qsl, urlencode, urlsplit
from zoneinfo import ZoneInfo

from maintenance_alerts import DingTalkAlerts
from maintenance_ledger import SHANGHAI
from maintenance_outreach import COUPONS, COUNTRIES, SHOP, STAGES, coupon_validity
from maintenance_review import canonical, coupon_time, email_key, valid_email
from maintenance_stages import FOLLOW_UP
from maintenance_weekly_content import weekly_for


CHANNEL_DIR = Path('/opt/marketing-worker/_email_private')
CHANNEL_SOURCE = CHANNEL_DIR.parent / 'email_channels.py'
SEND_URL = 'https://sending.mambasms.com/open/api/international/email/batch/send'
TEMPLATES = Path(__file__).with_name('coupon-email-templates')
COPY_TABLE = TEMPLATES / 'coupon-copy.json'
SIGNUP_URL = 'https://www.mmoexp.com/events/fc27-coupon-signup.html'
MODE = 'maintenance_coupon'
RECOVERY = 'maintenance-recovery-20261212'
REMINDER_MODES = {kind: 'maintenance_reminder_' + kind for kind in ('register', 'expiry')}
AUTO_MODES = (MODE, *REMINDER_MODES.values())
AUTO_MODE_SQL = '?,?,?'
SUPPRESSION_GROUPS = {
    'fs_unsubscribe': {'list_unsubscribe', 'link_unsubscribe'},
    'mamba_unsubscribe': {'mamba_unsubscribe'},
    'mamba_blacklist': {'mamba_blacklist'},
    'complaint': {'spam_complaint'},
    'bounce': {'bounce'},
}
CALLBACK_SUPPRESSIONS = ('bounce', 'spam_complaint', 'list_unsubscribe', 'link_unsubscribe')
SAMPLE = dict(mode_type=2, reduce='90', max_reduce='30', time_effect=2, days=7)
MAX_DAILY_LIMIT = 300
HIGH_RESERVE = 30
TEST_MODE = 'test_coupon_email'
TEST_RECIPIENTS = frozenset(('wulv006@gmail.com', 'wulyu006@gmail.com'))
SCHEMA = """CREATE TABLE IF NOT EXISTS maintenance_email_policy (
    id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL, enabled INTEGER NOT NULL,
    daily_limit INTEGER NOT NULL, changed_at TEXT, actor TEXT, reason TEXT, enabled_at TEXT
)"""
DEFER_REASONS = {'frequency_72h', 'frequency_30d', 'quiet_hours'}
PAUSED_DOMAINS_PATH = Path('/var/lib/fs-hermes-fc/maintenance-paused-domains.json')
DEFAULT_PAUSED_DOMAINS = frozenset({'icloud.com', 'me.com', 'mac.com'})
DOMAIN_LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?')
MULTI_ZONE_COUNTRIES = {
    'US': ('America/New_York', 'America/Los_Angeles'),
    'CA': ('America/Vancouver', 'America/Edmonton', 'America/Winnipeg', 'America/Toronto',
           'America/Halifax', 'America/St_Johns'),
    'AU': ('Australia/Perth', 'Australia/Darwin', 'Australia/Adelaide', 'Australia/Brisbane', 'Australia/Sydney'),
    'BR': ('America/Rio_Branco', 'America/Manaus', 'America/Sao_Paulo', 'America/Noronha'),
    'MX': ('America/Tijuana', 'America/Hermosillo', 'America/Chihuahua', 'America/Mexico_City', 'America/Cancun'),
    'RU': ('Europe/Kaliningrad', 'Europe/Moscow', 'Europe/Samara', 'Asia/Yekaterinburg', 'Asia/Omsk',
           'Asia/Krasnoyarsk', 'Asia/Irkutsk', 'Asia/Yakutsk', 'Asia/Vladivostok', 'Asia/Magadan', 'Asia/Kamchatka'),
}


def paused_mail_domains():
    try:
        items = json.loads(PAUSED_DOMAINS_PATH.read_text('utf-8'))['paused_domains']
        if not isinstance(items, list):
            return DEFAULT_PAUSED_DOMAINS
        domains = set()
        for item in items:
            domain = item.strip().lower() if isinstance(item, str) else ''
            if len(domain) > 253 or not all(DOMAIN_LABEL.fullmatch(label) for label in domain.split('.')):
                return DEFAULT_PAUSED_DOMAINS
            domains.add(domain)
        return frozenset(domains)
    except (OSError, ValueError, KeyError, TypeError):
        return DEFAULT_PAUSED_DOMAINS


def mail_domain_paused(address, domains):
    return isinstance(address, str) and email_key(address).rsplit('@', 1)[-1] in domains


class AutoSuppressions(dict):
    """Callback suppressions; membership also covers mailbox domains automatic mail skips."""

    def __init__(self, callbacks, domains):
        super().__init__(callbacks)
        self.domains = domains

    def __contains__(self, address):
        return dict.__contains__(self, address) or mail_domain_paused(address, self.domains)


def quiet_hours(now, country):
    country = str(country).strip().upper()
    if country in MULTI_ZONE_COUNTRIES:
        zones = MULTI_ZONE_COUNTRIES[country]
    else:
        zone = COUNTRIES.get(country, (None, '', False))[1]
        zones = (zone or 'UTC',)
    return any(now.astimezone(ZoneInfo(zone)).hour < 7 for zone in zones)


def mail_countries(admin, rows):
    countries, orders = {}, {}
    for row in rows:
        address = email_key(row['email'])
        customer = json.loads(row['body'])
        countries[address] = customer.get('country')
        key = customer.get('last_order_key') or ''
        if not countries[address] and key.startswith('admin:266:'):
            orders[key.removeprefix('admin:266:')] = address
    if orders:
        countries.update(admin.reminder_countries(orders))
    return countries


def coupon_expiry(terms, dispatch_at):
    if str(terms['time_effect']) == '1':
        return coupon_time(terms['end_time'])
    return coupon_time(dispatch_at) + timedelta(days=int(terms['days']))


def mail_validity(terms, dispatch_at, now, recovering):
    return (coupon_validity(terms, dispatch_at, now) == 'active' and
            (not recovering or coupon_expiry(terms, dispatch_at) - now >= timedelta(hours=48)))


# Inbox previews show body text after the preheader unless enough invisible filler follows it.
PREHEADER_PAD = '&#847;&zwnj;&nbsp;' * 80


def campaign_url(url, campaign):
    parts = urlsplit(url)
    utm = dict(utm_source='fs_email', utm_medium='retention', utm_campaign=campaign)
    query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True) if key not in utm]
    query.extend(utm.items())
    return parts._replace(query=urlencode(query)).geturl()


def coupon_copy(key, values, variant=None, overrides=None):
    table = json.loads(COPY_TABLE.read_text('utf-8'))
    fields = ('subject', 'preheader', 'intro', 'instructions', 'cta')
    try:
        entry = table[key]
        if variant:
            entry = {**entry[variant], **overrides, 'instructions': entry['instructions']}
        if not all(isinstance(entry[field], str) and entry[field].strip() for field in fields):
            raise ValueError('maintenance_email_copy')
        content = [entry[field].format_map(values) for field in fields]
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        raise ValueError('maintenance_email_copy') from None
    if any('{' in value or '}' in value for value in content):
        raise ValueError('maintenance_email_template_values')
    return content


def sample_coupon(tier, stage):
    if tier == 'mid':
        from maintenance_mid import TERMS

        if stage not in TERMS:
            raise ValueError('maintenance_email_template')
        _, reduce, cap, days = TERMS[stage]
        return dict(SAMPLE, reduce=reduce, max_reduce=cap, days=days)
    return SAMPLE


def selected_message(tier, stage, state, coupon, dispatch_at=None, *, now=None, reminder=None, expires_at=None,
                     customer_id=None, email=None, weekly_content=None):
    if (tier not in ('high', 'ultra', 'mid') or stage not in FOLLOW_UP
            or state not in ('none', 'issued', 'pending_register')
            or (tier == 'mid' and (stage == 'silent' or state == 'none'))):
        raise ValueError('maintenance_email_template')
    layout_state = 'none' if state == 'none' else 'granted'
    variant = None
    weekly_images = ''
    name = f'{tier}-{STAGES[stage]}-email-{layout_state}'
    layout = name.replace('mid-', 'high-', 1) if tier == 'mid' else name
    html = (TEMPLATES / (layout + '.html')).read_text('utf-8')
    plain = (TEMPLATES / (layout + '.txt')).read_text('utf-8')
    subject = unescape(re.search(r'<title>([^<]+)</title>', html)[1])
    values = dict(shop_url=SHOP, coupons_url=COUPONS)
    if layout_state == 'granted':
        try:
            percent = Decimal(100) - Decimal(str(coupon['reduce']))
            cap = Decimal(str(coupon['max_reduce']))
            if str(coupon.get('mode_type')) != '2' or not 0 < percent < 100 or cap < 0 or (cap == 0 and tier != 'mid'):
                raise ValueError('maintenance_email_coupon_terms')
            if expires_at is not None:
                end = expires_at
            elif dispatch_at:
                end = coupon_expiry(coupon, dispatch_at)
            else:
                days = int(coupon['days'])
                if days <= 0:
                    raise ValueError('maintenance_email_coupon_terms')
                end = (now or datetime.now(timezone.utc)) + timedelta(days=days)
            expiry = end.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
        except (InvalidOperation, KeyError, TypeError, OverflowError):
            raise ValueError('maintenance_email_coupon_terms') from None
        terms = dict(coupon_percent=format(percent.normalize(), 'f'))
        key = f'reminder-{reminder}' if reminder else f'{tier}-{STAGES[stage]}-{state}'
        overrides = {}
        if reminder or tier == 'mid':
            identity = str(customer_id) if customer_id not in (None, '') else email_key(email)
            variant = ('a', 'b')[sha256(identity.encode()).digest()[0] % 2] if identity else 'a'
            name += '-' + variant
            overrides, weekly_images = weekly_for(key, variant, now, weekly_content)
            if not reminder:
                key = 'mid-' + state
        subject, preheader, intro, instructions, cta = coupon_copy(
            key, dict(terms, expiry_utc=expiry), variant, overrides)
        values.update(terms)
        if state == 'pending_register':
            values['coupons_url'] = SIGNUP_URL
            html = html.replace('>Account Coupon</p>', '>Reserved Coupon</p>')
            plain = plain.replace('ACCOUNT COUPON (NO CODE NEEDED)', 'RESERVED COUPON (SIGN UP TO CLAIM)')
        if variant:
            values['coupons_url'] = SHOP
        html = html.replace('>View My Coupon</', '>' + escape(cta) + '</')
        plain = plain.replace('View My Coupon: ', cta + ': ')
        html = re.sub(r'<title>[^<]+</title>', lambda _: '<title>' + escape(subject) + '</title>', html, count=1)
        html = re.sub(r'(mso-hide:all;">).*?(?=&#847;)',
                      lambda match: match[1] + escape(preheader) + PREHEADER_PAD, html, count=1)
        html = re.sub(r'(<p class="text-body"[^>]*>)[^<]+', lambda match: match[1] + escape(intro), html, count=1)
        html = re.sub(r'(<p class="coupon-note"[^>]*>)[^<]+', lambda match: match[1] + escape(instructions), html, count=1)
        plain = re.sub(r'(?m)^Hi there,\n\n[^\n]+', lambda _: 'Hi there,\n\n' + intro, plain, count=1)
        plain = re.sub(r'(?m)^How to use: .+', lambda _: 'How to use: ' + instructions, plain, count=1)
        html = html.replace('Valid for: {coupon_valid_days} days', 'Expires: ' + expiry)
        html = html.replace('Valid for:</span>', 'Expires:</span>')
        html = html.replace('Valid for: <strong', 'Expires: <strong')
        html = html.replace('{coupon_valid_days} days', '<span style="white-space:nowrap;">' + expiry + '</span>')
        plain = plain.replace('Valid for: {coupon_valid_days} days', 'Expires: ' + expiry)

    campaign = (f'reminder_{reminder}_{tier}_{STAGES[stage]}' if reminder
                else f'coupon_{state}_{tier}_{STAGES[stage]}')
    if variant:
        campaign += '_' + variant
    for key in ('shop_url', 'coupons_url'):
        values[key] = campaign_url(values[key], campaign)

    def render(content, *, html=False):
        for key, value in values.items():
            content = content.replace('{' + key + '}', escape(value) if html else value)
        if re.search(r'\{(?:coupon_\w+|shop_url|coupons_url)\}', content):
            raise ValueError('maintenance_email_template_values')
        return content

    content, text = render(html, html=True), render(plain)
    content = content.replace('<!-- weekly-images -->', weekly_images)
    revision = sha256((content + '\0' + text).encode()).hexdigest()
    return dict(template=name, revision=f'{variant}-{revision}' if variant else revision,
                subject=render(subject), html=content, text=text, variant=variant)


def channel(directory=None):
    spec = importlib.util.spec_from_file_location('fs_existing_email_channels', CHANNEL_SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    service = module.Channels(str(directory if directory is not None else CHANNEL_DIR))
    # The marketing callback can be rolled back without replacing this send ledger.
    with service.connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS external_suppressions (
            email TEXT NOT NULL, reason TEXT NOT NULL, source TEXT NOT NULL, recorded_at REAL NOT NULL,
            PRIMARY KEY(email, reason, source))""")
    return service


def _coupon_receipt_db():
    path = CHANNEL_DIR / 'tests.sqlite3'
    return sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)


def coupon_receipts_available():
    try:
        with closing(_coupon_receipt_db()) as db:
            db.execute('SELECT 1 FROM sends, events LIMIT 0')
    except (OSError, sqlite3.Error):
        return False
    return True


def read_coupon_activity(*, engagement=False, suppressions=False, engagement_since=None, suppression_times=False,
                         include_reminders=False, frequency_at=None, recipient=None):
    try:
        with closing(_coupon_receipt_db()) as db:
            db.execute('BEGIN')
            activity = _read_coupon_activity(db, engagement, suppressions, engagement_since, suppression_times,
                                             include_reminders, recipient)
            if frequency_at is not None:
                activity['history'] = _mail_history(db, frequency_at, recipient)
            return activity
    except (OSError, sqlite3.Error):
        return None


def _read_coupon_activity(db, engagement, suppressions, engagement_since=None, suppression_times=False,
                          include_reminders=False, recipient=None):
    # Legacy receipts only record when the request started.
    clock = 's.created'
    join = ''
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='maintenance_coupon_acceptances'").fetchone():
        clock = 'coalesce(a.accepted_at,s.created)'
        join = 'LEFT JOIN maintenance_coupon_acceptances a ON a.send_id=s.id'
    modes = AUTO_MODES if include_reminders else (MODE,)
    slots = ','.join('?' for _ in modes)
    mailbox = 'AND s.recipient=?' if recipient is not None else ''
    params = (*modes, recipient) if recipient is not None else modes
    batch = 's.id'
    if include_reminders and db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='maintenance_reminder_sends'").fetchone():
        join += ' LEFT JOIN maintenance_reminder_sends r ON r.send_id=s.id'
        batch = 'coalesce(r.coupon_batch,s.id)'
    rows = db.execute(f"""SELECT s.id,s.recipient,{clock},s.mode,{batch} FROM sends s {join}
                          WHERE s.provider='mamba' AND s.mode IN ({slots}) AND s.state='accepted' {mailbox}""", params)
    sends = {}
    for ident, recipient, accepted, mode, original_batch in rows:
        if mode != MODE and original_batch == ident:
            continue
        send = dict(recipient=recipient, at=datetime.fromtimestamp(accepted, timezone.utc), events={})
        if include_reminders:
            send.update(mode=mode, batch=original_batch)
        sends[ident] = send
    if engagement:
        rows = db.execute(f"""SELECT s.id,e.status,min(e.occurred) FROM events e JOIN sends s
                             ON s.provider_id=e.batch_id AND s.recipient=e.recipient
                             WHERE s.provider='mamba' AND s.mode IN ({slots}) AND s.state='accepted' {mailbox}
                               AND e.status IN ('delivery','open','click') AND e.occurred>=CAST(s.created AS INTEGER)
                               AND e.occurred>=?
                             GROUP BY s.id,e.status""", (*params, engagement_since.timestamp() if engagement_since else 0))
        for ident, status, occurred in rows:
            if ident in sends:
                sends[ident]['events'][status] = datetime.fromtimestamp(occurred, timezone.utc)
    first_seen = {} if suppression_times else None
    suppressed = _mailbox_suppressions(db, first_seen) if suppressions else {}
    result = dict(sends=sends, suppressed=suppressed)
    if suppression_times:
        result['suppression_first_seen'] = first_seen
    return result


def _mailbox_suppressions(db, first_seen=None):
    rows = db.execute("""SELECT recipient,status,occurred FROM events WHERE status IN (?,?,?,?)
                         UNION ALL SELECT email,
                             CASE WHEN source='mamba_callback' AND reason IN ('list_unsubscribe','link_unsubscribe')
                                  THEN 'mamba_unsubscribe' ELSE reason END,recorded_at
                         FROM external_suppressions""", CALLBACK_SUPPRESSIONS)
    suppressed = {}
    for address, status, at in rows:
        key = email_key(address)
        suppressed.setdefault(key, set()).add(status)
        if first_seen is not None:
            first_seen[key] = min(at, first_seen.get(key, at))
    return suppressed


def record_unsubscribed_contacts(service, addresses):
    now = time()
    with service.connect() as db:
        db.executemany('INSERT OR IGNORE INTO external_suppressions VALUES(?,?,?,?)',
                       ((address, 'mamba_unsubscribe', 'mamba_contact', now) for address in addresses))


EMAIL_PATTERN = re.compile(r'[^\s@<>"\',;:]+@[^\s@<>"\',;:]+')


def rejection_reason(body, secret):
    """Keep Mamba's short status and message, never a raw body, credential or mailbox."""
    if not isinstance(body, dict):
        return ''
    parts = [str(body.get(key) or '') for key in ('status', 'code', 'message', 'msg')]
    text = ' / '.join(part for part in parts if part)
    if secret:
        text = text.replace(secret, '[REDACTED]')
    text = EMAIL_PATTERN.sub('[email]', text)
    return re.sub(r'[\x00-\x1f\x7f]', ' ', text)[:256]


def _recent_failures(db, since, modes):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='diagnostics'").fetchone():
        return []
    slots = ','.join('?' for _ in modes)
    rows = db.execute(f"""SELECT s.created,s.state,d.http_status,d.message FROM sends s
                         LEFT JOIN diagnostics d ON d.id=s.id
                         WHERE s.provider='mamba' AND s.mode IN ({slots})
                           AND s.state IN ('rejected','unknown') AND s.created>=?
                         ORDER BY s.created DESC LIMIT 20""", (*modes, since)).fetchall()
    return [dict(at=datetime.fromtimestamp(created, SHANGHAI).strftime('%Y-%m-%d %H:%M'), state=state,
                 http=http, reason=EMAIL_PATTERN.sub('[email]', message) if message else '')
            for created, state, http, message in rows]


def _callback_daily(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='mamba_callback_daily'").fetchone():
        return []
    outcomes = ('accepted', 'ignored', 'blocked', 'rejected')
    rows = db.execute("""SELECT day,SUM(CASE WHEN outcome=? THEN requests ELSE 0 END),
                             SUM(CASE WHEN outcome=? THEN requests ELSE 0 END),
                             SUM(CASE WHEN outcome=? THEN requests ELSE 0 END),
                             SUM(CASE WHEN outcome=? THEN requests ELSE 0 END)
                         FROM mamba_callback_daily GROUP BY day ORDER BY day DESC LIMIT 30""", outcomes)
    return [dict(day=day, counts=dict(zip(outcomes, counts))) for day, *counts in rows]


def campaign_mail_history(ledger, now, recipient=None, *, skip_tag=None, db=None):
    history = defaultdict(list)
    if ledger is None:
        return history
    floor = (now - timedelta(days=30)).astimezone(SHANGHAI).strftime('%Y-%m-%d')
    tables = ledger.db() if db is None else nullcontext(db)
    with tables as db:
        recorded = db.execute("SELECT 1 FROM sqlite_master WHERE name='maintenance_campaign_contacts'").fetchone()
        if recorded:
            sql = """SELECT t.email,t.contacted_at
                    FROM maintenance_campaign_contacts t JOIN maintenance_campaigns c ON c.tag=t.tag
                    WHERE t.contacted_at>? AND c.state<>'void'
                      AND (? IS NULL OR t.tag<>?)"""
            params = ((now - timedelta(days=30)).timestamp(), skip_tag, skip_tag)
            if recipient is not None:
                sql += ' AND t.email=?'
                params += (recipient,)
            for address, at in db.execute(sql, params):
                history[email_key(address)].append(at)
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='maintenance_campaign_delivery'").fetchone():
            return history
        # Older campaigns may only have aggregate volume and the final audience.
        sql = """SELECT m.email,coalesce(c.actual_at,c.updated_at) FROM maintenance_campaigns c
                 LEFT JOIN maintenance_campaign_delivery d ON d.tag=c.tag
                 JOIN maintenance_campaign_members m ON m.tag=c.tag
                 WHERE (c.actual_at IS NULL OR d.sent_count>0)
                   AND coalesce(c.actual_at,c.updated_at)>=? AND c.state<>'void'
                   AND m.state IN ('accepted','exported') AND (? IS NULL OR c.tag<>?)"""
        params = (floor, skip_tag, skip_tag)
        if recorded:
            sql += """ AND NOT EXISTS (SELECT 1 FROM maintenance_campaign_contacts t
                                       WHERE t.tag=m.tag AND t.email=m.email)"""
        if recipient is not None:
            sql += ' AND m.email=?'
            params += (recipient,)
        for address, actual in db.execute(sql, params):
            history[email_key(address)].append(coupon_time(actual).timestamp())
    return history


def _mail_history(db, now, recipient=None):
    clock = 's.created'
    join = ''
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='maintenance_coupon_acceptances'").fetchone():
        clock = 'coalesce(a.accepted_at,s.created)'
        join = 'LEFT JOIN maintenance_coupon_acceptances a ON a.send_id=s.id'
    sql = f"""SELECT s.recipient,{clock} FROM sends s {join} WHERE s.provider='mamba'
              AND s.mode IN ({AUTO_MODE_SQL}) AND s.state IN ('accepted','sending','unknown') AND {clock}>?"""
    params = (*AUTO_MODES, (now - timedelta(days=30)).timestamp())
    if recipient is not None:
        sql += ' AND s.recipient=?'
        params += (recipient,)
    history = defaultdict(list)
    for address, at in db.execute(sql, params):
        history[email_key(address)].append(at)
    return history


def frequency_reason(times, now):
    cutoff = now.timestamp()
    if any(cutoff - 72 * 3600 < at for at in times):
        return 'frequency_72h'
    if sum(cutoff - 30 * 86400 < at for at in times) >= 4:
        return 'frequency_30d'
    return None


def mail_slots(limit, today, mid_today=0, *, mid=False):
    if mid:
        return max(0, limit - max(HIGH_RESERVE, today - mid_today) - mid_today)
    return max(0, limit - today)


def mid_mail_ids(db, start):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='maintenance_mid_sends'").fetchone():
        return set()
    return {ident for ident, in db.execute('SELECT send_id FROM maintenance_mid_sends WHERE created>=?', (start,))}


def read_delivery_guard(now):
    with closing(_coupon_receipt_db()) as db:
        db.execute('BEGIN')
        return dict(history=_mail_history(db, now), suppressed=_mailbox_suppressions(db),
                    sent={ident for ident, in db.execute(
                        f"SELECT id FROM sends WHERE provider='mamba' AND mode IN ({AUTO_MODE_SQL})", AUTO_MODES)})


class MambaOutbox:
    def __init__(self, load=channel, alerts=None, ledger=None):
        self.load = load
        self.alerts = alerts
        self.ledger = ledger

    def state(self, now, *, mode=None):
        path = CHANNEL_DIR / 'tests.sqlite3'
        if not path.is_file() and self.load is channel:
            return dict(available=False, total={}, recent={}, suppressed={}, sent=set(), today=0, callback_daily=[],
                        failures=[])
        service = self.load()
        since = (now - timedelta(days=7)).timestamp()
        day_start = now.astimezone(SHANGHAI).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        modes = AUTO_MODES if mode is None else (mode,)
        slots = ','.join('?' for _ in modes)
        with service.connect() as db:
            sends = db.execute(f"SELECT id,state,created,actor FROM sends WHERE provider='mamba' AND mode IN ({slots})",
                               modes).fetchall()
            events = db.execute(f"""SELECT s.id,e.status,s.created FROM events e JOIN sends s
                                   ON s.provider_id=e.batch_id AND s.recipient=e.recipient
                                   WHERE s.provider='mamba' AND s.mode IN ({slots})""", modes).fetchall()
            domains = paused_mail_domains()
            suppressed = AutoSuppressions(_mailbox_suppressions(db), domains)
            paused = {ident for ident, recipient in db.execute(
                f"SELECT id,recipient FROM sends WHERE provider='mamba' AND mode IN ({slots})", modes)
                if mail_domain_paused(recipient, domains)}
            callback_daily = _callback_daily(db)
            failures = _recent_failures(db, since, modes)
            history = _mail_history(db, now)
            mid_today = len(mid_mail_ids(db, day_start))
        statuses = Counter()
        recent = Counter()
        # The breaker judges only mailboxes automatic mail still sends to.
        circuit = Counter()
        for ident, state, created, _ in sends:
            statuses[state] += 1
            if created >= since:
                recent[state] += 1
                if ident not in paused:
                    circuit[state] += 1
        for ident, status, created in set(events):
            statuses[status] += 1
            if created >= since:
                recent[status] += 1
                if ident not in paused:
                    circuit[status] += 1
        for prefix, counter in ((statuses, events), (recent, (item for item in events if item[2] >= since))):
            prefix['unsubscribe'] = len({ident for ident, status, _ in counter
                                         if status in ('list_unsubscribe', 'link_unsubscribe')})
        return dict(available=True, total=dict(statuses), recent=dict(recent), circuit_recent=dict(circuit),
                    suppressed=suppressed, callback_daily=callback_daily,
                    failures=failures, sent={row[0] for row in sends},
                    today=sum(row[2] >= day_start and row[3] != RECOVERY for row in sends),
                    history=history, mid_today=mid_today)

    def send(self, row, message, now, *, mode=MODE, original_batch=None, mid_limit=None, recovery=False):
        request_id, recipient = row['batch'], email_key(row['email'])
        if not re.fullmatch(r'FCSM_[A-F0-9]{32}', request_id) or not valid_email(recipient):
            raise ValueError('maintenance_email_recipient')
        if mode == TEST_MODE and recipient not in TEST_RECIPIENTS:
            raise ValueError('maintenance_test_email_recipient')
        service = self.load()
        with ExitStack() as stack:
            # Serialize the frequency decision with the campaign CSV handoff.
            campaign_db = stack.enter_context(self.ledger.db(write=True)) if self.ledger is not None else None
            db = stack.enter_context(service.connect())
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM sends WHERE id=?', (request_id,)).fetchone():
                return 'replayed'
            if mid_limit is not None:
                if campaign_db is not None:
                    if not campaign_db.execute('SELECT enabled FROM maintenance_mid_policy WHERE id=1').fetchone()[0]:
                        return 'mid_disabled'
                    mid_limit = campaign_db.execute('SELECT daily_limit FROM maintenance_email_policy WHERE id=1').fetchone()[0]
                midnight = now.astimezone(SHANGHAI).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
                today = db.execute(f"SELECT count(*) FROM sends WHERE provider='mamba' AND mode IN ({AUTO_MODE_SQL}) "
                                   'AND created>=? AND actor IS NOT ?', (*AUTO_MODES, midnight, RECOVERY)).fetchone()[0]
                if not mail_slots(mid_limit, today, len(mid_mail_ids(db, midnight)), mid=True):
                    return 'daily_limit'
            if mode != TEST_MODE and mail_domain_paused(recipient, paused_mail_domains()):
                return 'suppressed'
            db.create_function('mailbox_key', 1, str.casefold)
            if db.execute("""SELECT 1 FROM external_suppressions WHERE email=?
                             UNION ALL SELECT 1 FROM events WHERE status IN (?,?,?,?) AND mailbox_key(recipient)=?
                             LIMIT 1""", (recipient, *CALLBACK_SUPPRESSIONS, recipient)).fetchone():
                return 'suppressed'
            reason = frequency_reason(_mail_history(db, now, recipient)[recipient] +
                                      campaign_mail_history(self.ledger, now, recipient, db=campaign_db)[recipient], now)
            if reason:
                return reason
            config = service.read().get('mamba', {})
            if not all(config.get(key) for key in ('secret', 'from_email', 'from_name', 'reply_to')):
                raise ValueError('maintenance_email_channel_unavailable')
            payload = dict(request_id=request_id, campaign_id=request_id, from_name=config['from_name'],
                           reply_to=config['reply_to'], emails=recipient, total=1, subject=message['subject'],
                           content=re.sub(r'<meta\b[^>]*>', '', message['html'], flags=re.I))
            # Mamba rejects the optional biz_param shape (email-channels STATUS.md); receipts match on batch_id.
            payload['from'] = config['from_email']
            db.execute('INSERT INTO sends VALUES (?,?,?,?,?,?,?,?,?)',
                       (request_id, message['revision'], 'mamba', recipient, 'sending', None,
                        now.timestamp(), RECOVERY if recovery else 'customer-maintenance', mode))
            if mid_limit is not None:
                db.execute('CREATE TABLE IF NOT EXISTS maintenance_mid_sends (send_id TEXT PRIMARY KEY, created REAL NOT NULL)')
                db.execute('INSERT INTO maintenance_mid_sends VALUES(?,?)', (request_id, now.timestamp()))
            if original_batch is not None:
                db.execute("""CREATE TABLE IF NOT EXISTS maintenance_reminder_sends (
                            send_id TEXT PRIMARY KEY, coupon_batch TEXT NOT NULL)""")
                db.execute('INSERT INTO maintenance_reminder_sends VALUES(?,?)', (request_id, original_batch))
        state, provider_id, accepted_at, http, reason = 'unknown', None, None, None, ''
        try:
            http, body = service.sender(SEND_URL, canonical(payload).encode(),
                {'Content-Type':'application/json', 'X-Mamba-Access-Token':config['secret']})
            reason = rejection_reason(body, config['secret'])
            if http == 200 and isinstance(body, dict):
                provider_id = body.get('batch_id') or body.get('batchId')
                if (body.get('status') == 'all_success' and body.get('total_accepted_recipients') == 1
                        and isinstance(provider_id, str) and len(provider_id) <= 256):
                    state = 'accepted'
                    accepted_at = time()
                elif body.get('status') == 'fail' and body.get('total_accepted_recipients') == 0:
                    state = 'rejected'
                elif (body.get('status') == 'fail' and
                      body.get('message') == 'CallBackUrl is null, please concat system manager'):
                    state = 'rejected'
            elif http in (400, 401, 403, 422, 429):
                state = 'rejected'
        except (OSError, ValueError, TypeError) as error:
            reason = 'transport_' + type(error).__name__
        with service.connect() as db:
            db.execute('UPDATE sends SET state=?,provider_id=? WHERE id=?',
                       (state, provider_id if isinstance(provider_id, str) else None, request_id))
            if state != 'accepted':
                db.execute('INSERT OR REPLACE INTO diagnostics VALUES (?,?,?)', (request_id, http, reason))
            if state == 'accepted':
                db.execute("""CREATE TABLE IF NOT EXISTS maintenance_coupon_acceptances (
                              send_id TEXT PRIMARY KEY, accepted_at REAL NOT NULL)""")
                db.execute('INSERT INTO maintenance_coupon_acceptances VALUES(?,?)', (request_id, accepted_at))
            failures = ()
            if self.alerts and state in ('unknown', 'rejected'):
                failures = db.execute(f"SELECT state FROM sends WHERE provider='mamba' AND mode IN ({AUTO_MODE_SQL}) "
                                      'ORDER BY created DESC, id DESC LIMIT 3', AUTO_MODES).fetchall()
        if failures:
            self.alerts.notify('mamba_api_error')
            if len(failures) == 3 and all(row[0] in ('unknown', 'rejected') for row in failures):
                self.alerts.notify('coupon_send_streak')
        return state


class CouponMail:
    def __init__(self, maintenance, outbox=None, alerts=None):
        self.maintenance = maintenance
        self.alerts = alerts or DingTalkAlerts(maintenance.ledger)
        self.outbox = outbox or MambaOutbox(alerts=self.alerts, ledger=maintenance.ledger)
        with maintenance.ledger.db(write=True) as db:
            db.execute(SCHEMA)
            db.execute('CREATE TABLE IF NOT EXISTS maintenance_email_deferrals (batch TEXT PRIMARY KEY)')
            db.execute('INSERT OR IGNORE INTO maintenance_email_policy VALUES(1,0,0,20,NULL,NULL,NULL,NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS maintenance_email_pauses (started REAL PRIMARY KEY, ended REAL, reason TEXT)')
            legacy = db.execute("SELECT changed_at FROM maintenance_email_policy WHERE enabled=0 AND reason='circuit_open'").fetchone()
            if legacy and legacy['changed_at']:
                db.execute("INSERT OR IGNORE INTO maintenance_email_pauses VALUES(?,NULL,'circuit_open')",
                           (coupon_time(legacy['changed_at']).timestamp(),))

    def config(self):
        with self.maintenance.ledger.db() as db:
            row = dict(db.execute('SELECT * FROM maintenance_email_policy WHERE id=1').fetchone())
        return dict(revision=row['revision'], enabled=bool(row['enabled']), daily_limit=row['daily_limit'],
                    changed_at=row['changed_at'], actor=row['actor'], reason=row['reason'], enabled_at=row['enabled_at'])

    def save(self, actor, expected, enabled, daily_limit, reason=None):
        if (type(expected) is not int or type(enabled) is not bool or type(daily_limit) is not int
                or not 1 <= daily_limit <= MAX_DAILY_LIMIT):
            raise ValueError('maintenance_email_setting')
        if enabled:
            measured = self.outbox.state(self.maintenance.clock())
            if self.circuit_reason(measured):
                raise ValueError('maintenance_email_circuit_open')
        now = self.maintenance.clock()
        at = now.isoformat()
        with self.maintenance.ledger.db(write=True) as db:
            previous = db.execute('SELECT enabled,reason,daily_limit,revision FROM maintenance_email_policy WHERE id=1').fetchone()
            if previous['revision'] != expected:
                raise ValueError('maintenance_email_revision')
            if daily_limit != previous['daily_limit'] and (not isinstance(reason, str) or not reason.strip()):
                raise ValueError('maintenance_email_limit_reason')
            if not enabled and not previous['enabled'] and reason is None:
                reason = previous['reason']
            count = db.execute("""UPDATE maintenance_email_policy SET revision=revision+1,enabled=?,daily_limit=?,
                                  changed_at=?,actor=?,reason=?,enabled_at=CASE
                                  WHEN ?=0 THEN NULL WHEN enabled=0 THEN ? ELSE enabled_at END
                                  WHERE id=1 AND revision=?""",
                               (enabled, daily_limit, at, actor, reason, enabled, at, expected)).rowcount
            if count != 1:
                raise ValueError('maintenance_email_revision')
            if previous['enabled'] and not enabled:
                db.execute('INSERT OR IGNORE INTO maintenance_email_pauses VALUES(?,NULL,?)', (now.timestamp(), reason))
            elif enabled and not previous['enabled']:
                db.execute('UPDATE maintenance_email_pauses SET ended=? WHERE ended IS NULL', (now.timestamp(),))
        return self.config()

    @staticmethod
    def circuit_reason(measured):
        if not measured['available']:
            return 'circuit_unavailable'
        recent = measured.get('circuit_recent', measured['recent'])
        accepted = recent.get('accepted', 0)
        bounces, complaints = recent.get('bounce', 0), recent.get('spam_complaint', 0)
        # Floors keep the small-sample counts once the 5% / 0.1% rates take over (bounce line raised 2%→5% on 12/09).
        complaint_limit = max(1, accepted / 1000)
        bounce_limit = max(3, accepted / 20)
        if complaints >= complaint_limit:
            return 'circuit_complaint'
        if bounces >= bounce_limit:
            return 'circuit_bounce'
        return None

    def receipts(self):
        measured = self.outbox.state(self.maintenance.clock(), mode=MODE)
        suppressed = measured['suppressed'].values()
        reasons = Counter(reason for statuses in suppressed for reason in statuses)
        grouped = {key: sum(bool(statuses & group) for statuses in suppressed)
                   for key, group in SUPPRESSION_GROUPS.items()}
        return dict(available=measured['available'], counts=measured['total'], recent=measured['recent'],
                    suppressed=dict(reasons), suppression_counts=grouped, callback_daily=measured['callback_daily'],
                    failures=measured.get('failures', []))

    def candidates(self, now, since=None, *, mid=False, batch=None):
        from maintenance_mail_recovery import pending_batches
        waiting = set() if mid else pending_batches(self.maintenance.ledger)
        earliest = now - timedelta(days=30)
        with self.maintenance.ledger.db() as db:
            pauses = db.execute('SELECT started,ended FROM maintenance_email_pauses WHERE ended IS NOT NULL').fetchall() if since else []
            floor = min([earliest.timestamp(), *(pause['started'] for pause in pauses)])
            dispatch_day = datetime.fromtimestamp(floor, SHANGHAI).date().isoformat()
            rows = db.execute("""SELECT e.customer_id,e.batch,e.email,e.state,e.dispatch_at,e.rule_body,e.job_id,
                                        CASE WHEN m.entry_id IS NULL THEN c.body ELSE v.body END AS body,
                                        v.body AS event_body,d.batch AS deferred
                                 FROM maintenance_entries e LEFT JOIN maintenance_customers c USING(customer_id)
                                 JOIN maintenance_events v ON v.id=e.event_id
                                 LEFT JOIN maintenance_mid_enrollments m ON m.entry_id=e.id
                                 LEFT JOIN maintenance_email_deferrals d ON d.batch=e.batch
                                 WHERE e.state IN ('issued','pending_register') AND e.batch IS NOT NULL
                                 AND e.rule_id<>? AND (m.entry_id IS NOT NULL)=? AND (? IS NULL OR e.batch=?)
                                 AND (m.entry_id IS NOT NULL OR c.body IS NOT NULL)
                                 AND e.dispatch_day>=? ORDER BY e.dispatch_at,e.batch""", (RECOVERY, mid, batch, batch, dispatch_day)).fetchall()
            for row in rows:
                if row['batch'] in waiting:
                    continue
                when = coupon_time(row['dispatch_at'])
                recovering = bool(since and when < since)
                if recovering and not any(start <= when.timestamp() < end for start, end in pauses):
                    continue
                if not recovering and when < earliest:
                    continue
                customer = json.loads(row['body'])
                event = json.loads(row['event_body'])
                if (customer['tier'] not in (('mid',) if mid else ('high', 'ultra')) or event['stage'] not in FOLLOW_UP
                        or customer.get('email_conflict') or (not mid and Decimal(customer['amount_usd']) < 500)
                        or email_key(customer['email']) != email_key(row['email']) or not valid_email(row['email'])):
                    continue
                terms = json.loads(row['rule_body']).get('template') or {}
                if not row['deferred'] and not mail_validity(terms, row['dispatch_at'], now, recovering):
                    continue
                yield dict(row), dict(tier=event['tier'], stage=event['stage']), terms

    def simulate(self):
        now = self.maintenance.clock()
        measured = self.outbox.state(now)
        config = self.config()
        since = coupon_time(config['enabled_at']) if config['enabled'] else None
        eligible = self._eligibility(since)
        counts = Counter()
        previews = {}
        campaigns = campaign_mail_history(self.maintenance.ledger, now)
        rows = list(self.candidates(now, since))
        try:
            countries = mail_countries(self.maintenance.admin, (row for row, _, _ in rows))
        except (OSError, LookupError, ValueError, TypeError):
            return dict(counts={'recheck_unavailable': len(rows)}, previews={}, available=measured['available'])
        for row, customer, terms in rows:
            address = email_key(row['email'])
            reason = self._delay_reason(address, countries, measured, campaigns, now)
            if row['batch'] in measured['sent']:
                counts['already_processed'] += 1
            elif address in measured['suppressed']:
                counts['suppressed'] += 1
            elif reason:
                counts[reason] += 1
            else:
                try:
                    prepared = self._message(row, customer, terms, now, since, eligible)
                except (ValueError, OSError):
                    counts['template_unavailable'] += 1
                    continue
                if prepared:
                    state, message = prepared
                    counts[state] += 1
                    previews.setdefault(state, message)
        return dict(counts=dict(counts), previews=previews, available=measured['available'])

    @staticmethod
    def _delay_reason(address, countries, measured, campaigns, now):
        reason = frequency_reason(measured.get('history', {}).get(address, []) + campaigns[address], now)
        return reason or ('quiet_hours' if quiet_hours(now, countries[address]) else None)

    def _defer(self, batches):
        with self.maintenance.ledger.db(write=True) as db:
            db.executemany('INSERT OR IGNORE INTO maintenance_email_deferrals VALUES(?)',
                           ((batch,) for batch in batches))

    def _message(self, row, customer, terms, now, since, eligible):
        state, expiry = row['state'], None
        if row['deferred']:
            dispatched = coupon_time(row['dispatch_at'])
            if coupon_validity(terms, row['dispatch_at'], now) == 'not_started':
                return None
            try:
                if state == 'pending_register':
                    registration = self.maintenance.admin.deferred_coupon_registration(row)
                    if registration == 'confirmed':
                        state = 'issued'
                    elif registration != 'pending_register':
                        return None
                expiry = (self.maintenance.admin.reminder_expiries({row['batch']}).get(row['batch'])
                          if state == 'issued' else coupon_expiry(terms, row['dispatch_at']))
            except (OSError, LookupError, ValueError, TypeError, SubprocessError):
                return None
            used = self._redeemed_batches(dispatched, self.maintenance.clock())
            if expiry is None or used is None or row['batch'] in used:
                return None
            remaining = expiry - self.maintenance.clock()
            if remaining <= timedelta(0) or (since and dispatched < since and remaining < timedelta(hours=48)):
                return None
        elif not eligible(row, terms, now):
            return None
        return state, selected_message(customer['tier'], customer['stage'], state, terms, row['dispatch_at'],
                                       now=now, expires_at=expiry, customer_id=row['customer_id'], email=row['email'])

    def _trip_if_needed(self, config, measured):
        reason = self.circuit_reason(measured)
        if reason is None:
            return False
        self.save('mamba-circuit', config['revision'], False, config['daily_limit'], reason=reason)
        self.alerts.notify('coupon_circuit')
        return True

    def _redeemed_batches(self, dispatched, now):
        used = set()
        start = dispatched - timedelta(seconds=1)
        try:
            while start < now:
                stop = min(start + timedelta(days=7), now)
                for row in self.maintenance.admin.logs(start, stop):
                    member = row.get('memberCoupon') or {}
                    if not isinstance(member, dict):
                        return None
                    used.add(member.get('grant_batch_no'))
                start = stop
        except (LookupError, OSError, ValueError, TypeError):
            return None
        return used

    def _eligibility(self, since):
        checked_usage = False
        redeemed = None

        def eligible(row, terms, now):
            nonlocal checked_usage, redeemed
            dispatched = coupon_time(row['dispatch_at'])
            recovering = since is not None and dispatched < since
            if not mail_validity(terms, row['dispatch_at'], now, recovering):
                return False
            if not recovering:
                return True
            if not checked_usage:
                redeemed = self._redeemed_batches(dispatched, now)
                checked_usage = True
            return redeemed is not None and row['batch'] not in redeemed and mail_validity(
                terms, row['dispatch_at'], self.maintenance.clock(), True)

        return eligible

    def run(self, *, mid=False, batch=None):
        config = self.config()
        if not config['enabled']:
            return
        now = self.maintenance.clock()
        measured = self.outbox.state(now)
        if self._trip_if_needed(config, measured):
            return
        since = coupon_time(config['enabled_at'])
        eligible = self._eligibility(since)
        rows = list(self.candidates(now, since, mid=mid, batch=batch))
        if mid:
            rows = [(row, customer, terms) for row, customer, terms in rows if row['batch'] not in measured['sent']]
        try:
            countries = mail_countries(self.maintenance.admin, (row for row, _, _ in rows))
        except (OSError, LookupError, ValueError, TypeError):
            return
        for index, (row, customer, terms) in enumerate(rows):
            now = self.maintenance.clock()
            current = self.config()
            if current['revision'] != config['revision']:
                return
            measured = self.outbox.state(now)
            if self._trip_if_needed(current, measured):
                return
            if not mail_slots(current['daily_limit'], measured['today'], measured.get('mid_today', 0), mid=mid):
                self._defer(waiting['batch'] for waiting, _, _ in rows[index:]
                            if waiting['batch'] not in measured['sent']
                            and email_key(waiting['email']) not in measured['suppressed'])
                return
            address = email_key(row['email'])
            if row['batch'] not in measured['sent'] and address not in measured['suppressed']:
                campaigns = campaign_mail_history(self.maintenance.ledger, now, address)
                if self._delay_reason(address, countries, measured, campaigns, now):
                    self._defer((row['batch'],))
                    continue
                try:
                    prepared = self._message(row, customer, terms, now, since, eligible)
                except (ValueError, OSError):
                    continue
                if not prepared:
                    continue
                now = self.maintenance.clock()
                if self.config()['revision'] != config['revision']:
                    return
                if quiet_hours(now, countries[address]):
                    self._defer((row['batch'],))
                    continue
                if mid and not self.maintenance.mid.mail_eligible(row, now):
                    continue
                options = {'mid_limit': current['daily_limit']} if mid else {}
                if self.outbox.send(row, prepared[1], now, **options) in DEFER_REASONS:
                    self._defer((row['batch'],))
