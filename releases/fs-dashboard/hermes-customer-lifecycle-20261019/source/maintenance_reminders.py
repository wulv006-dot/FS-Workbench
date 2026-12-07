"""Select, preview and send one reminder of each kind per original grant."""
from collections import Counter
from datetime import timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json
import sqlite3
from subprocess import SubprocessError
from zoneinfo import ZoneInfo

from maintenance_alerts import DingTalkAlerts
from maintenance_email import (REMINDER_MODES, CouponMail, MambaOutbox, campaign_mail_history,
                               frequency_reason, mail_validity, read_delivery_guard,
                               selected_message)
from maintenance_outreach import COUNTRIES
from maintenance_review import coupon_time, email_key, valid_email
from maintenance_stages import FOLLOW_UP


REMINDERS = {'register': 'pending_register', 'expiry': 'issued'}
POLICY = 'maintenance_reminder_policy'
SCHEMA = f"""CREATE TABLE IF NOT EXISTS {POLICY} (
    kind TEXT PRIMARY KEY, revision INTEGER NOT NULL, enabled INTEGER NOT NULL, actor TEXT, changed_at TEXT, reason TEXT
)"""
EVIDENCE_ERRORS = (OSError, LookupError, ValueError, TypeError, SubprocessError)


def request_id(batch, kind):
    return 'FCSM_' + sha256(f'{batch}:{kind}'.encode()).hexdigest()[:32].upper()


class ReminderMail:
    def __init__(self, maintenance, outbox=None, alerts=None):
        self.maintenance = maintenance
        self.alerts = alerts or DingTalkAlerts(maintenance.ledger)
        self.outbox = outbox or MambaOutbox(alerts=self.alerts, ledger=maintenance.ledger)

    def config(self):
        settings = {kind: dict(revision=0, enabled=False) for kind in REMINDERS}
        with self.maintenance.ledger.db() as db:
            if db.execute('SELECT 1 FROM sqlite_master WHERE name=?', (POLICY,)).fetchone():
                for kind, revision, enabled, reason in db.execute(f'SELECT kind,revision,enabled,reason FROM {POLICY}'):
                    settings[kind] = dict(revision=revision, enabled=bool(enabled))
                    if reason:
                        settings[kind]['reason'] = reason
        return settings

    def save(self, actor, kind, expected, enabled, *, reason=None):
        if kind not in REMINDERS or type(expected) is not int or type(enabled) is not bool:
            raise ValueError('maintenance_reminder_setting')
        now = self.maintenance.clock()
        if enabled and CouponMail.circuit_reason(self.outbox.state(now)):
            raise ValueError('maintenance_email_circuit_open')
        with self.maintenance.ledger.db(write=True) as db:
            db.execute(SCHEMA)
            db.execute(f'INSERT OR IGNORE INTO {POLICY} VALUES(?,0,0,NULL,NULL,NULL)', (kind,))
            changed = db.execute(f"""UPDATE {POLICY} SET revision=revision+1,enabled=?,actor=?,changed_at=?,reason=?
                                     WHERE kind=? AND revision=?""",
                                 (enabled, actor, now.isoformat(), reason, kind, expected)).rowcount
            if changed != 1:
                raise ValueError('maintenance_email_revision')
        return self.config()[kind]

    def receipts(self):
        now = self.maintenance.clock()
        result = {}
        for kind, mode in REMINDER_MODES.items():
            measured = self.outbox.state(now, mode=mode)
            result[kind] = {key: measured[key] for key in ('available', 'recent', 'failures')}
        return result

    def _grants(self, kind):
        with self.maintenance.ledger.db() as db:
            return [dict(row) for row in db.execute(
                """SELECT e.id,e.batch,e.email,e.state,e.job_id,e.dispatch_at,e.rule_body,c.body,v.body AS event_body
                   FROM maintenance_entries e JOIN maintenance_customers c USING(customer_id)
                   JOIN maintenance_events v ON v.id=e.event_id
                   WHERE e.state=? AND e.batch IS NOT NULL AND e.dispatch_at IS NOT NULL
                   ORDER BY e.dispatch_at,e.batch""", (REMINDERS[kind],))]

    @staticmethod
    def _window(kind, row, now, expiry):
        customer = json.loads(row['body'])
        event = json.loads(row['event_body'])
        if (event['tier'] not in ('high', 'ultra') or customer['tier'] not in ('high', 'ultra')
                or event['stage'] not in FOLLOW_UP or customer.get('email_conflict')
                or Decimal(customer['amount_usd']) < 500
                or not valid_email(row['email']) or email_key(customer['email']) != email_key(row['email'])):
            return 'customer_ineligible'
        dispatched = coupon_time(row['dispatch_at'])
        terms = json.loads(row['rule_body']).get('template') or {}
        if kind == 'expiry':
            if expiry is None:
                return 'recheck_unavailable'
            if expiry <= now:
                return 'coupon_inactive'
            if not timedelta(hours=36) <= expiry - now <= timedelta(hours=48):
                return 'outside_expiry_window'
            return None
        if dispatched > now or not mail_validity(terms, row['dispatch_at'], now, False):
            return 'coupon_inactive'
        if now - dispatched < timedelta(hours=48):
            return 'too_soon'
        return None

    def _usage(self, start, now):
        used = set()
        while start < now:
            stop = min(start + timedelta(days=7), now)
            for row in self.maintenance.admin.logs(start, stop):
                member = row.get('memberCoupon')
                if isinstance(member, dict):
                    used.add(member.get('grant_batch_no'))
            start = stop
        return used

    @staticmethod
    def _order_reason(row, orders):
        if orders.get(email_key(row['email']), 0) >= int(coupon_time(row['dispatch_at']).timestamp()):
            return 'ordered'

    def _coupon_reason(self, kind, row, used):
        if row['batch'] in used:
            return 'coupon_used'
        if kind == 'register':
            try:
                registration = self.maintenance.admin.reminder_registration(row)
            except EVIDENCE_ERRORS:
                return 'recheck_unavailable'
            if registration == 'confirmed':
                return 'registered'
            if registration != 'pending_register':
                return 'recheck_unavailable'
        return None

    @staticmethod
    def _message(kind, row, expiry):
        event = json.loads(row['event_body'])
        terms = json.loads(row['rule_body'])['template']
        return selected_message(event['tier'], event['stage'], row['state'], terms, row['dispatch_at'],
                                reminder=kind, expires_at=expiry)

    def _expiries(self, kind, rows):
        if kind != 'expiry' or not rows:
            return {}
        try:
            return self.maintenance.admin.reminder_expiries({row['batch'] for row in rows})
        except EVIDENCE_ERRORS:
            return {}

    @staticmethod
    def _guard_reason(kind, row, now, measured, campaigns, country):
        address = email_key(row['email'])
        if request_id(row['batch'], kind) in measured['sent']:
            return 'already_processed'
        if address in measured['suppressed']:
            return 'suppressed'
        reason = frequency_reason(measured['history'].get(address, []) + campaigns[address], now)
        if reason:
            return reason
        zone = COUNTRIES.get(str(country).strip().upper(), (None, '', False))[1]
        return 'quiet_hours' if now.astimezone(ZoneInfo(zone) if zone else timezone.utc).hour < 7 else None

    def _countries(self, rows):
        countries, orders = {}, {}
        for row in rows:
            address = email_key(row['email'])
            customer = json.loads(row['body'])
            countries[address] = customer.get('country')
            key = customer.get('last_order_key') or ''
            if not countries[address] and key.startswith('admin:266:'):
                orders[key.removeprefix('admin:266:')] = address
        if orders:
            countries.update(self.maintenance.admin.reminder_countries(orders))
        return countries

    def simulate(self, kind):
        if kind not in REMINDERS:
            raise ValueError('maintenance_reminder_setting')
        now = self.maintenance.clock()
        counts = Counter()
        rows = self._grants(kind)
        try:
            measured = read_delivery_guard(now)
            campaigns = campaign_mail_history(self.maintenance.ledger, now)
        except (OSError, sqlite3.Error):
            return dict(available=False, counts={'mail_ledger_unavailable': len(rows)}, preview=None)
        candidates = []
        expiries = self._expiries(kind, rows)
        for row in rows:
            reason = self._window(kind, row, now, expiries.get(row['batch']))
            if reason:
                counts[reason] += 1
            else:
                candidates.append(row)
        preview = None
        due = candidates
        if candidates:
            try:
                countries = self._countries(candidates)
                due = []
                for row in candidates:
                    reason = self._guard_reason(kind, row, now, measured, campaigns, countries[email_key(row['email'])])
                    if reason:
                        counts[reason] += 1
                    else:
                        due.append(row)
                used, orders = self._live_evidence(due, now)
            except EVIDENCE_ERRORS:
                counts['recheck_unavailable'] += len(due)
            else:
                seen = set()
                for row in due:
                    address = email_key(row['email'])
                    reason = ('duplicate_mailbox' if address in seen else
                              self._order_reason(row, orders) or self._coupon_reason(kind, row, used))
                    if not reason:
                        try:
                            message = self._message(kind, row, expiries.get(row['batch']))
                        except EVIDENCE_ERRORS:
                            reason = 'template_unavailable'
                        else:
                            seen.add(address)
                            preview = preview or message
                    counts[reason or 'candidates'] += 1
        return dict(available=True, counts=dict(counts), preview=preview)

    def _live_evidence(self, rows, now):
        if not rows:
            return set(), {}
        start = min(coupon_time(row['dispatch_at']) for row in rows) - timedelta(seconds=1)
        used = self._usage(start, now)
        orders = self.maintenance.admin.reminder_orders({email_key(row['email']) for row in rows}, start, now)
        return used, orders

    def run(self):
        for kind, config in self.config().items():
            if config['enabled']:
                self._send_due(kind, config)

    def _send_due(self, kind, config):
        measured = self.outbox.state(self.maintenance.clock())
        if self._trip(kind, config, measured):
            return
        rows = self._grants(kind)
        expiries = self._expiries(kind, rows)
        for row in rows:
            now = self.maintenance.clock()
            if self._window(kind, row, now, expiries.get(row['batch'])):
                continue
            measured = self.outbox.state(now)
            if self._trip(kind, config, measured):
                return
            if measured['today'] >= self.maintenance.coupon_mail.config()['daily_limit']:
                return
            ident = request_id(row['batch'], kind)
            address = email_key(row['email'])
            try:
                countries = self._countries([row])
                campaigns = campaign_mail_history(self.maintenance.ledger, now)
                if self._guard_reason(kind, row, now, measured, campaigns, countries[address]):
                    continue
                expiry = self._expiries(kind, [row]).get(row['batch'])
                if self._window(kind, row, self.maintenance.clock(), expiry):
                    continue
                message = self._message(kind, row, expiry)
                start = coupon_time(row['dispatch_at']) - timedelta(seconds=1)
                if self._coupon_reason(kind, row, self._usage(start, now)):
                    continue
                orders = self.maintenance.admin.reminder_orders({address}, start, self.maintenance.clock())
                if self._order_reason(row, orders):
                    continue
            except EVIDENCE_ERRORS:
                continue
            now = self.maintenance.clock()
            if self.config()[kind] != config:
                return
            fresh = self.maintenance.ledger.entry(row['id'])
            if (fresh and all(fresh[key] == row[key] for key in ('state', 'batch', 'email', 'dispatch_at'))
                    and not self._window(kind, row, now, expiry)
                    and not self._guard_reason(kind, row, now, measured, campaigns, countries[address])):
                self.outbox.send(dict(batch=ident, email=address), message, now,
                                 mode=REMINDER_MODES[kind], original_batch=row['batch'])

    def _trip(self, kind, config, measured):
        reason = CouponMail.circuit_reason(measured)
        if reason is None:
            return False
        self.save('mamba-circuit', kind, config['revision'], False, reason=reason)
        self.alerts.notify('coupon_circuit')
        return True
