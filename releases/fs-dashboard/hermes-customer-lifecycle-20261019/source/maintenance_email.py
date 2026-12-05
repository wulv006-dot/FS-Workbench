"""Maintenance coupon notifications backed by the existing Mamba send ledger."""
from collections import Counter
from datetime import timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from html import escape, unescape
import importlib.util
import json
from pathlib import Path
import re

from maintenance_outreach import COUPONS, SHOP, STAGES, coupon_validity
from maintenance_review import canonical, coupon_time, email_key, valid_email
from maintenance_stages import FOLLOW_UP


CHANNEL_DIR = Path('/opt/marketing-worker/_email_private')
CHANNEL_SOURCE = CHANNEL_DIR.parent / 'email_channels.py'
SEND_URL = 'https://sending.mambasms.com/open/api/international/email/batch/send'
TEMPLATES = Path(__file__).with_name('coupon-email-templates')
SIGNUP_URL = 'https://www.mmoexp.com/events/fc27-coupon-signup.html'
MODE = 'maintenance_coupon'
SUPPRESSED = {'spam_complaint', 'list_unsubscribe', 'link_unsubscribe', 'bounce'}
SAMPLE = dict(mode_type=2, reduce='90', max_reduce='30', days=7)
SCHEMA = """CREATE TABLE IF NOT EXISTS maintenance_email_policy (
    id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL, enabled INTEGER NOT NULL,
    daily_limit INTEGER NOT NULL, changed_at TEXT, actor TEXT, reason TEXT, enabled_at TEXT
)"""


def selected_message(tier, stage, state, coupon, dispatch_at=None):
    if tier not in ('high', 'ultra') or stage not in FOLLOW_UP or state not in ('none', 'issued', 'pending_register'):
        raise ValueError('maintenance_email_template')
    variant = 'none' if state == 'none' else 'granted'
    name = f'{tier}-{STAGES[stage]}-email-{variant}'
    html = (TEMPLATES / (name + '.html')).read_text('utf-8')
    plain = (TEMPLATES / (name + '.txt')).read_text('utf-8')
    subject = unescape(re.search(r'<title>([^<]+)</title>', html)[1])
    values = dict(shop_url=SHOP, coupons_url=COUPONS)
    if variant == 'granted':
        try:
            percent = Decimal(100) - Decimal(str(coupon['reduce']))
            cap = Decimal(str(coupon['max_reduce']))
            if str(coupon.get('mode_type')) != '2' or not 0 < percent < 100 or cap <= 0:
                raise ValueError('maintenance_email_coupon_terms')
            if dispatch_at:
                end = coupon_time(coupon['end_time']) if str(coupon['time_effect']) == '1' else (
                    coupon_time(dispatch_at) + timedelta(days=int(coupon['days'])))
                expiry = end.astimezone(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
                validity = 'until ' + expiry
                card = 'Expires: ' + expiry
                card_label, card_value = 'Expires:', expiry
            else:
                days = int(coupon['days'])
                if days <= 0:
                    raise ValueError('maintenance_email_coupon_terms')
                validity = f'for {days} days'
                card = f'Valid for: {days} days'
                card_label, card_value = 'Valid for:', f'{days} days'
        except (InvalidOperation, KeyError, TypeError, OverflowError):
            raise ValueError('maintenance_email_coupon_terms') from None
        values.update(coupon_percent=format(percent.normalize(), 'f'), coupon_cap_usd=format(cap.normalize(), 'f'))
        if state == 'issued':
            subject = 'Your {coupon_percent}% FC 27 coupon is in My Coupons'
            intro = 'Your {coupon_percent}% off FC 27 coupon (up to ${coupon_cap_usd} off) is available in My Coupons ' + validity + '.'
            preheader = 'Your account coupon is ready for your next FC 27 order.'
            instructions = 'Sign in with this email and select the coupon at checkout. No code is needed.'
        else:
            subject = 'Register to claim your {coupon_percent}% FC 27 coupon'
            intro = 'We reserved a {coupon_percent}% off FC 27 coupon (up to ${coupon_cap_usd} off) for this email. It is valid ' + validity + '.'
            preheader = 'An FC 27 coupon is reserved for this email address.'
            instructions = 'Register with this exact email to load your coupon into My Coupons, then select it at checkout.'
            cta = 'Register & Claim Coupon'
            values['coupons_url'] = SIGNUP_URL
            html = html.replace('>View My Coupon</', '>' + escape(cta) + '</')
            plain = plain.replace('View My Coupon:', cta + ':')
        html = re.sub(r'<title>[^<]+</title>', '<title>' + escape(subject) + '</title>', html, count=1)
        html = re.sub(r'(mso-hide:all;">)[^<&]+(?=&#847;)', lambda match: match[1] + escape(preheader), html, count=1)
        html = re.sub(r'(<p class="text-body"[^>]*>)[^<]+', lambda match: match[1] + escape(intro), html, count=1)
        html = re.sub(r'(<p class="coupon-note"[^>]*>)[^<]+', lambda match: match[1] + escape(instructions), html, count=1)
        plain = re.sub(r'(?m)^Hi there,\n\n[^\n]+', 'Hi there,\n\n' + intro, plain, count=1)
        plain = re.sub(r'(?m)^How to use: .+', 'How to use: ' + instructions, plain, count=1)
        html = html.replace('Valid for: {coupon_valid_days} days', escape(card))
        html = html.replace('Valid for:</span>', escape(card_label) + '</span>')
        html = html.replace('{coupon_valid_days} days', escape(card_value))
        plain = plain.replace('Valid for: {coupon_valid_days} days', card)

    def render(content):
        for key, value in values.items():
            content = content.replace('{' + key + '}', value)
        if re.search(r'\{(?:coupon_\w+|shop_url|coupons_url)\}', content):
            raise ValueError('maintenance_email_template_values')
        return content

    content, text = render(html), render(plain)
    return dict(template=name, revision=sha256((content + '\0' + text).encode()).hexdigest(),
                subject=render(subject), html=content, text=text)


def channel():
    spec = importlib.util.spec_from_file_location('fs_existing_email_channels', CHANNEL_SOURCE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Channels(str(CHANNEL_DIR))


class MambaOutbox:
    def __init__(self, load=channel):
        self.load = load

    def state(self, now):
        path = CHANNEL_DIR / 'tests.sqlite3'
        if not path.is_file() and self.load is channel:
            return dict(available=False, total={}, recent={}, suppressed={}, sent=set(), today=0)
        service = self.load()
        since = (now - timedelta(hours=24)).timestamp()
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        with service.connect() as db:
            sends = db.execute("SELECT id,state,created FROM sends WHERE provider='mamba' AND mode=?", (MODE,)).fetchall()
            events = db.execute("""SELECT s.id,e.status,s.created FROM events e JOIN sends s
                                   ON s.provider_id=e.batch_id AND s.recipient=e.recipient
                                   WHERE s.provider='mamba' AND s.mode=?""", (MODE,)).fetchall()
            suppress = db.execute("SELECT DISTINCT recipient,status FROM events WHERE status IN (?,?,?,?)",
                                  tuple(sorted(SUPPRESSED))).fetchall()
        statuses = Counter()
        recent = Counter()
        for ident, state, created in sends:
            statuses[state] += 1
            if created >= since:
                recent[state] += 1
        for ident, status, created in set(events):
            statuses[status] += 1
            if created >= since:
                recent[status] += 1
        for prefix, counter in ((statuses, events), (recent, (item for item in events if item[2] >= since))):
            prefix['unsubscribe'] = len({ident for ident, status, _ in counter
                                         if status in ('list_unsubscribe', 'link_unsubscribe')})
        suppressed = {}
        for address, status in suppress:
            suppressed.setdefault(email_key(address), set()).add(status)
        return dict(available=True, total=dict(statuses), recent=dict(recent), suppressed=suppressed,
                    sent={row[0] for row in sends}, today=sum(row[2] >= day_start for row in sends))

    def send(self, row, message, now):
        request_id, recipient = row['batch'], email_key(row['email'])
        if not re.fullmatch(r'FCSM_[A-F0-9]{32}', request_id) or not valid_email(recipient):
            raise ValueError('maintenance_email_recipient')
        service = self.load()
        config = service.read().get('mamba', {})
        if not all(config.get(key) for key in ('secret', 'from_email', 'from_name', 'reply_to')):
            raise ValueError('maintenance_email_channel_unavailable')
        payload = dict(request_id=request_id, campaign_id=request_id, from_name=config['from_name'],
                       reply_to=config['reply_to'], emails=recipient, total=1, subject=message['subject'],
                       content=re.sub(r'<meta\b[^>]*>', '', message['html'], flags=re.I),
                       biz_param={'notification_key':request_id})
        payload['from'] = config['from_email']
        with service.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM sends WHERE id=?', (request_id,)).fetchone():
                return 'replayed'
            if db.execute("SELECT 1 FROM events WHERE lower(recipient)=? AND status IN (?,?,?,?)",
                          (recipient, *sorted(SUPPRESSED))).fetchone():
                return 'suppressed'
            db.execute('INSERT INTO sends VALUES (?,?,?,?,?,?,?,?,?)',
                       (request_id, message['revision'], 'mamba', recipient, 'sending', None,
                        now.timestamp(), 'customer-maintenance', MODE))
        state, provider_id = 'unknown', None
        try:
            http, body = service.sender(SEND_URL, canonical(payload).encode(),
                {'Content-Type':'application/json', 'X-Mamba-Access-Token':config['secret']})
            if http == 200 and isinstance(body, dict):
                provider_id = body.get('batch_id') or body.get('batchId')
                if (body.get('status') == 'all_success' and body.get('total_accepted_recipients') == 1
                        and isinstance(provider_id, str) and len(provider_id) <= 256):
                    state = 'accepted'
                elif body.get('status') == 'fail' and body.get('total_accepted_recipients') == 0:
                    state = 'rejected'
            elif http in (400, 401, 403, 422, 429):
                state = 'rejected'
        except (OSError, ValueError, TypeError):
            pass
        with service.connect() as db:
            db.execute('UPDATE sends SET state=?,provider_id=? WHERE id=?',
                       (state, provider_id if isinstance(provider_id, str) else None, request_id))
        return state


class CouponMail:
    def __init__(self, maintenance, outbox=None):
        self.maintenance = maintenance
        self.outbox = outbox or MambaOutbox()
        with maintenance.ledger.db(write=True) as db:
            db.execute(SCHEMA)
            db.execute('INSERT OR IGNORE INTO maintenance_email_policy VALUES(1,0,0,20,NULL,NULL,NULL,NULL)')

    def config(self):
        with self.maintenance.ledger.db() as db:
            row = dict(db.execute('SELECT * FROM maintenance_email_policy WHERE id=1').fetchone())
        return dict(revision=row['revision'], enabled=bool(row['enabled']), daily_limit=row['daily_limit'],
                    changed_at=row['changed_at'], actor=row['actor'], reason=row['reason'], enabled_at=row['enabled_at'])

    def save(self, actor, expected, enabled, daily_limit, reason=None):
        if type(expected) is not int or type(enabled) is not bool or type(daily_limit) is not int or not 1 <= daily_limit <= 20:
            raise ValueError('maintenance_email_setting')
        if enabled:
            measured = self.outbox.state(self.maintenance.clock())
            if not measured['available'] or self.tripped(measured['recent']):
                raise ValueError('maintenance_email_circuit_open')
        at = self.maintenance.clock().isoformat()
        with self.maintenance.ledger.db(write=True) as db:
            count = db.execute("""UPDATE maintenance_email_policy SET revision=revision+1,enabled=?,daily_limit=?,
                                  changed_at=?,actor=?,reason=?,enabled_at=CASE
                                  WHEN ?=0 THEN NULL WHEN enabled=0 THEN ? ELSE enabled_at END
                                  WHERE id=1 AND revision=?""",
                               (enabled, daily_limit, at, actor, reason, enabled, at, expected)).rowcount
            if count != 1:
                raise ValueError('maintenance_email_revision')
        return self.config()

    @staticmethod
    def tripped(recent):
        accepted = recent.get('accepted', 0)
        return accepted > 0 and (100 * recent.get('bounce', 0) >= 2 * accepted
                                 or 1000 * recent.get('spam_complaint', 0) >= accepted)

    def receipts(self):
        measured = self.outbox.state(self.maintenance.clock())
        reasons = Counter(reason for statuses in measured['suppressed'].values() for reason in statuses)
        return dict(available=measured['available'], counts=measured['total'], recent=measured['recent'],
                    suppressed=dict(reasons))

    def candidates(self, now, since=None):
        earliest = now - timedelta(days=30)
        with self.maintenance.ledger.db() as db:
            rows = db.execute("""SELECT e.batch,e.email,e.state,e.dispatch_at,e.rule_body,c.body,v.body AS event_body
                                 FROM maintenance_entries e JOIN maintenance_customers c USING(customer_id)
                                 JOIN maintenance_events v ON v.id=e.event_id
                                 WHERE e.state IN ('issued','pending_register') AND e.batch IS NOT NULL
                                 AND e.dispatch_day>=? ORDER BY e.dispatch_at,e.batch""", (earliest.date().isoformat(),)).fetchall()
            for row in rows:
                when = coupon_time(row['dispatch_at'])
                if when < (since or earliest):
                    continue
                customer = json.loads(row['body'])
                event = json.loads(row['event_body'])
                if (customer['tier'] not in ('high', 'ultra') or event['stage'] not in FOLLOW_UP
                        or customer.get('email_conflict') or Decimal(customer['amount_usd']) < 500
                        or email_key(customer['email']) != email_key(row['email']) or not valid_email(row['email'])):
                    continue
                terms = json.loads(row['rule_body']).get('template') or {}
                if coupon_validity(terms, row['dispatch_at'], now) != 'active':
                    continue
                yield dict(row), dict(tier=event['tier'], stage=event['stage']), terms

    def simulate(self):
        now = self.maintenance.clock()
        measured = self.outbox.state(now)
        counts = Counter()
        previews = {}
        for row, customer, terms in self.candidates(now):
            if row['batch'] in measured['sent']:
                counts['already_processed'] += 1
            elif email_key(row['email']) in measured['suppressed']:
                counts['suppressed'] += 1
            else:
                try:
                    message = selected_message(customer['tier'], customer['stage'], row['state'], terms, row['dispatch_at'])
                except (ValueError, OSError):
                    counts['template_unavailable'] += 1
                    continue
                counts[row['state']] += 1
                previews.setdefault(row['state'], message)
        return dict(counts=dict(counts), previews=previews, available=measured['available'])

    def run(self):
        config = self.config()
        if not config['enabled']:
            return
        now = self.maintenance.clock()
        measured = self.outbox.state(now)
        if not measured['available'] or self.tripped(measured['recent']):
            self.save('mamba-circuit', config['revision'], False, config['daily_limit'], reason='circuit_open')
            return
        since = coupon_time(config['enabled_at'])
        for row, customer, terms in self.candidates(now, since):
            now = self.maintenance.clock()
            current = self.config()
            if current['revision'] != config['revision']:
                return
            measured = self.outbox.state(now)
            if not measured['available'] or self.tripped(measured['recent']):
                self.save('mamba-circuit', current['revision'], False, current['daily_limit'], reason='circuit_open')
                return
            if measured['today'] >= current['daily_limit']:
                return
            if coupon_validity(terms, row['dispatch_at'], now) != 'active':
                continue
            if row['batch'] not in measured['sent'] and email_key(row['email']) not in measured['suppressed']:
                try:
                    message = selected_message(customer['tier'], customer['stage'], row['state'], terms, row['dispatch_at'])
                except (ValueError, OSError):
                    continue
                self.outbox.send(row, message, now)
