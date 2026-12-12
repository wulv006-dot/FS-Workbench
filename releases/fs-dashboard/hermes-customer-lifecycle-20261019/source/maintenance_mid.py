"""Run the FC27 mid retention experiment through the coupon and mail ledgers."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from functools import lru_cache
import json
import logging
import sqlite3
from subprocess import SubprocessError

from customer_segments import load_config
from maintenance_email import (MAX_DAILY_LIMIT, CouponMail, campaign_mail_history, frequency_reason, mail_countries,
                               mail_slots, quiet_hours)
from maintenance_ledger import (AWAITING, DISPATCHED_PENDING, REVOCABLE, enqueue_entry, fetch_entry, fetch_rule,
                                marks, quota_used, stamp, transition)
from maintenance_review import SHANGHAI, canonical, coupon_time, digest, email_key, valid_email
from maintenance_stages import cohort, day_end, day_start, stock_event


EXPERIMENT = 'fc27-mid-retention-20261207'
LOGGER = logging.getLogger(__name__)
DEFAULT_SIMULATION_LIMIT = 120
TERMS = {'lost': ('mid-lost', 94, 0, 7), 'long_lost': ('mid-long-lost', 93, 0, 14)}
BANDS = ('100-199', '200-499')
ERRORS = (LookupError, OSError, ValueError, TypeError, sqlite3.Error, SubprocessError)
SCHEMA = '''
CREATE TABLE IF NOT EXISTS maintenance_mid_policy (
    id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL, enabled INTEGER NOT NULL,
    changed_at TEXT, actor TEXT, reason TEXT
);
INSERT OR IGNORE INTO maintenance_mid_policy VALUES(1,0,0,NULL,NULL,NULL);
CREATE TABLE IF NOT EXISTS maintenance_mid_simulation (
    day TEXT PRIMARY KEY, body TEXT NOT NULL
);
'''


class SnapshotLate(LookupError):
    def __init__(self, cutoff, required):
        super().__init__('maintenance_mid_snapshot_late')
        self.cutoff = cutoff
        self.required = required


def assignment(customer_id):
    return 'control' if int(digest([EXPERIMENT, customer_id]), 16) % 100 < 20 else 'treatment'


def advances_to_long_loss(entry, customer):
    return (entry['rule_id'] == TERMS['lost'][0] and customer['stage'] == 'long_lost'
            and not entry['batch'] and entry['last_order_key'] == customer['last_order_key'])


def check_rule(body, template):
    terms = TERMS.get(body['stage'])
    if (not terms or body['id'] != terms[0] or body['owner'] is not None or body['alert']
            or body['customer_type'] is not None):
        raise ValueError('maintenance_mid_rule')
    if body['enabled']:
        try:
            actual = tuple(Decimal(str((template or {}).get(key))) for key in
                           ('mode_type', 'time_effect', 'reduce', 'max_reduce', 'days'))
        except InvalidOperation:
            raise ValueError('maintenance_mid_coupon_terms') from None
        if actual != (2, 2, *terms[1:]):
            raise ValueError('maintenance_mid_coupon_terms')


class MidRetention:
    def __init__(self, maintenance):
        self.maintenance = maintenance
        self.ledger = maintenance.ledger
        with self.ledger.db() as db:
            db.executescript(SCHEMA)

    def config(self, db=None):
        if db is None:
            with self.ledger.db() as connection:
                return self.config(connection)
        row = dict(db.execute('SELECT revision,enabled,changed_at,actor,reason FROM maintenance_mid_policy').fetchone())
        return dict(row, enabled=bool(row['enabled']))

    def save(self, actor, expected, enabled, reason):
        if type(expected) is not int or type(enabled) is not bool or not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 300:
            raise ValueError('maintenance_mid_setting')
        with self.ledger.db(write=True) as db:
            changed = db.execute('UPDATE maintenance_mid_policy SET revision=revision+1,enabled=?,changed_at=?,'
                                 'actor=?,reason=? WHERE revision=?',
                                 (enabled, stamp(self.maintenance.clock()), actor, reason.strip(), expected)).rowcount
            if changed != 1:
                raise ValueError('maintenance_mid_revision')
            return self.config(db)

    @lru_cache(maxsize=2)
    def _cohort(self, facts, day, version):
        config = load_config(self.maintenance.config_path)[0]
        return sorted((row for row in facts.stage_cohort(day, config, include_mid=True).values()
                       if row['tier'] == 'mid'), key=lambda row: (-Decimal(row['amount_usd']), row['customer_id']))

    def _candidates(self, now):
        facts = self.maintenance.facts(latest=True)
        day = now.astimezone(SHANGHAI).date()
        required = day_start(day)
        if facts.cutoff < required:
            raise SnapshotLate(facts.cutoff, required)
        rows = self._cohort(facts, day, load_config(self.maintenance.config_path)[1])
        return facts, rows

    def _rules(self, db):
        return {phase: rule for phase, (ident, *_) in TERMS.items()
                if (rule := fetch_rule(db, ident)) and rule['enabled'] and rule['tier'] == 'mid'}

    @staticmethod
    def _remaining(db, now, limit, measured):
        day = now.astimezone(SHANGHAI).date().isoformat()
        outbox = mail_slots(limit, measured['today'], measured.get('mid_today', 0), mid=True)
        outstanding = db.execute("""SELECT e.batch FROM maintenance_entries e
                                    JOIN maintenance_mid_enrollments m ON m.entry_id=e.id
                                    WHERE e.dispatch_day=? AND e.state IN ('dispatching','unknown','issued','pending_register')""",
                                 (day,))
        return max(0, outbox - sum(batch not in measured['sent'] for batch, in outstanding))

    def reminder_limit(self, now, measured):
        if not self.config()['enabled']:
            return None
        policy = self.maintenance.coupon_mail.config()
        # The existing reminder switches remain independent of the receipt switch.
        with self.ledger.db() as db:
            if self._remaining(db, now, policy['daily_limit'], measured):
                return policy['daily_limit']
        return None

    def _policy(self, now):
        mail = self.maintenance.coupon_mail
        config = mail.config()
        measured = mail.outbox.state(now)
        return config, measured, self._mail_ready(config, measured)

    @staticmethod
    def _mail_ready(config, measured):
        return bool(config['enabled'] and not CouponMail.circuit_reason(measured))

    def can_claim(self, db, entry, now, day, country):
        member = db.execute('SELECT arm FROM maintenance_mid_enrollments WHERE experiment=? AND entry_id=?',
                            (EXPERIMENT, entry['id'])).fetchone()
        if not member or member['arm'] != 'treatment' or not self.config(db)['enabled']:
            return False
        config = db.execute('SELECT enabled,daily_limit FROM maintenance_email_policy WHERE id=1').fetchone()
        measured = self.maintenance.coupon_mail.outbox.state(now)
        address = email_key(entry['email'])
        if (now.astimezone(SHANGHAI).date() != day or quiet_hours(now, country)
                or not self._mail_ready(config, measured) or address in measured['suppressed']
                or frequency_reason(measured.get('history', {}).get(address, []) +
                                    campaign_mail_history(self.ledger, now, address, db=db)[address], now)
                or not self._remaining(db, now, config['daily_limit'], measured)):
            raise LookupError('maintenance_mid_mail_unavailable')
        return True

    def mail_eligible(self, row, now):
        if not self.config()['enabled']:
            return False
        event = json.loads(row['event_body'])
        cid, address = event['customer_id'], email_key(row['email'])
        try:
            facts = self.maintenance.facts(latest=True)
            latest = facts.latest_fc_order_keys({cid}, now)
            config = load_config(self.maintenance.config_path)[0]
            current = cohort(facts.customer_orders(cid), now.astimezone(SHANGHAI).date(), config,
                             facts.covered_snapshot, include_mid=True).get(cid)
            live = self.maintenance.admin.reminder_orders({address}, coupon_time(event['payment_start']), now)
            return (current and current['tier'] == 'mid' and not current['unknown_amount_orders']
                    and latest.get(cid) == event['last_order_key']
                    and facts.exact_customers({address}).get(address) == facts.canonical_customer(cid)
                    and not facts.email_conflict(cid, address) and address not in live)
        except ERRORS:
            return False

    def _enroll(self, customer, rule, now, cutoff):
        cid = customer['customer_id']
        aliases = customer.get('identity_link', {}).get('source_customer_ids', (cid,))
        with self.ledger.db(write=True) as db:
            if not self.config(db)['enabled']:
                return None
            prior = db.execute('SELECT customer_id,arm,entry_id FROM maintenance_mid_enrollments WHERE experiment=? '
                               f'AND customer_id IN ({marks(aliases)}) ORDER BY enrolled_at,customer_id LIMIT 1',
                               (EXPERIMENT, *aliases)).fetchone()
            payment_start = cutoff.isoformat()
            if prior:
                if prior['entry_id'] is None:
                    return None
                old = fetch_entry(db, prior['entry_id'])
                if old['rule_id'] == rule['id']:
                    return old['id']
                event = db.execute('SELECT last_order_key,body FROM maintenance_events WHERE id=?',
                                   (old['event_id'],)).fetchone()
                if not advances_to_long_loss(dict(old, last_order_key=event['last_order_key']), customer):
                    return None
                payment_start = json.loads(event['body'])['payment_start']
                if old['state'] in REVOCABLE:
                    transition(db, old, 'void', 'system-maintenance-mid', now, {'reason': 'stage_changed'})
                db.execute("UPDATE maintenance_events SET status='void' WHERE id=?", (old['event_id'],))
            arm = prior['arm'] if prior else assignment(cid)
            ident = None
            if arm == 'treatment':
                event = dict(stock_event(customer, now), origin='mid', payment_start=payment_start)
                event['id'] = 'me_' + digest([EXPERIMENT, event['id']])
                db.execute("INSERT OR IGNORE INTO maintenance_events VALUES(?,?,?,?,?,'active',0)",
                           (event['id'], cid, event['last_order_key'], event['event_at'], canonical(event)))
                ident = enqueue_entry(db, event['id'], cid, customer['email'], rule, now)
            if prior:
                db.execute('UPDATE maintenance_mid_enrollments SET entry_id=? WHERE experiment=? AND customer_id=?',
                           (ident, EXPERIMENT, prior['customer_id']))
            else:
                db.execute('INSERT INTO maintenance_mid_enrollments VALUES(?,?,?,?,?,?,?)',
                           (EXPERIMENT, cid, stamp(now), customer['mid_band'], customer['stage'], arm, ident))
            return ident

    def _filters(self, now, facts, rows, measured):
        latest = facts.latest_fc_order_keys({row['customer_id'] for row in rows}, now)
        campaigns = campaign_mail_history(self.ledger, now)
        addresses = {email_key(row['email']) for row in rows if valid_email(row['email'])}
        live_orders = self.maintenance.admin.reminder_orders(addresses, facts.cutoff, now) if addresses else {}
        for row in rows:
            cid, address = row['customer_id'], email_key(row['email'])
            if (row['unknown_amount_orders'] or latest.get(cid) != row['last_order_key']
                    or address in live_orders):
                yield row, 'in_stage'
            elif not valid_email(address) or facts.email_conflict(cid, address):
                yield row, 'order_eligible'
            elif address in measured['suppressed'] or frequency_reason(
                    measured.get('history', {}).get(address, []) + campaigns[address], now):
                yield row, 'unique_email'
            else:
                yield row, 'after_guards'

    def run(self, *, dispatch=True):
        if not self.config()['enabled']:
            return
        mail = self.maintenance.coupon_mail
        self.maintenance.mail_step('mid_coupon', lambda: mail.run(mid=True))
        self.maintenance.mail_step('mid_reminder', lambda: self.maintenance.reminder_mail.run(mid=True))
        if not dispatch:
            return
        now = self.maintenance.clock()
        config, measured, ready = self._policy(now)
        if not ready:
            return
        with self.ledger.db() as db:
            rules = self._rules(db)
            if not rules or not self._remaining(db, now, config['daily_limit'], measured):
                return
            used = {phase: quota_used(db, rule['id'], now.astimezone(SHANGHAI).date().isoformat())
                    for phase, rule in rules.items()}
            prior = {row['customer_id']: row for row in db.execute(
                'SELECT m.customer_id,e.state,e.deferred_day,e.rule_id,e.batch,v.last_order_key,'
                'r.retry_at AS review_retry,d.retry_at AS dispatch_retry '
                'FROM maintenance_mid_enrollments m LEFT JOIN maintenance_entries e ON e.id=m.entry_id '
                'LEFT JOIN maintenance_events v ON v.id=e.event_id '
                'LEFT JOIN maintenance_review_retries r ON r.entry_id=e.id '
                'LEFT JOIN maintenance_dispatch_checks d ON d.entry_id=e.id WHERE m.experiment=?', (EXPERIMENT,))}
        try:
            facts, rows = self._candidates(now)
        except SnapshotLate as error:
            LOGGER.info('Mid retention waiting for user analysis: snapshot_cutoff=%s required_cutoff=%s',
                        error.cutoff.isoformat(), error.required.isoformat())
            return 'waiting_for_user_analysis'
        pending = []
        shanghai_day = now.astimezone(SHANGHAI).date().isoformat()
        until = stamp(now)
        for row in rows:
            if row['stage'] not in rules:
                continue
            enrolled = prior.get(row['customer_id'])
            if enrolled and not advances_to_long_loss(enrolled, row) and (
                    enrolled['state'] not in ('reviewing', *AWAITING)
                    or (enrolled['deferred_day'] or '') >= shanghai_day
                    or (enrolled['review_retry'] or '') > until or (enrolled['dispatch_retry'] or '') > until):
                continue
            pending.append(row)
        if not pending:
            return
        candidates = [row for row, step in self._filters(now, facts, pending, measured) if step == 'after_guards']
        evidence_rows = [dict(email=row['email'], body=canonical(row)) for row in candidates]
        countries = mail_countries(self.maintenance.admin, evidence_rows)
        for row in candidates:
            at = self.maintenance.clock()
            if at.astimezone(SHANGHAI).date() != now.astimezone(SHANGHAI).date():
                return
            config, measured, ready = self._policy(at)
            with self.ledger.db() as db:
                if not ready or not self._remaining(db, at, config['daily_limit'], measured):
                    return
            address = email_key(row['email'])
            rule = rules[row['stage']]
            if used[row['stage']] >= rule['daily_quota'] or quiet_hours(at, countries[address]):
                continue
            ident = self._enroll(row, rule, at, facts.cutoff)
            if not ident:
                continue
            try:
                entry = self.ledger.entry(ident)
                if entry['state'] == 'reviewing' and not self.maintenance.review(
                        entry, facts, at, self.maintenance.usage(facts, at)):
                    raise LookupError('maintenance_review_input_changed')
                self.maintenance.dispatcher.once(ident)
                entry = self.ledger.entry(ident)
                if entry['batch']:
                    used[row['stage']] += 1
                    if entry['state'] in ('issued', 'pending_register'):
                        mail.run(mid=True, batch=entry['batch'])
            except ERRORS as error:
                # Keep the original enrollment and entry for the next safe read/recheck.
                code = type(error).__name__
                self.ledger.fail_review(ident, at, code)
                self.ledger.defer_dispatch(ident, at, code)

    def simulate(self, *, daily_limit=DEFAULT_SIMULATION_LIMIT, subscription=True):
        if type(daily_limit) is not int or not 1 <= daily_limit <= MAX_DAILY_LIMIT:
            raise ValueError('maintenance_mid_simulation_limit')
        now = self.maintenance.clock()
        day = now.astimezone(SHANGHAI).date()
        counts = {(band, phase): Counter() for band in BANDS for phase in TERMS}
        config, measured, _ = self._policy(now)
        facts, rows = self._candidates(now)
        with self.ledger.db() as db:
            remaining = self._remaining(db, now, daily_limit, measured)
            rules = self._rules(db)
            quotas = {phase: max(0, rule['daily_quota'] - quota_used(db, rule['id'], day.isoformat()))
                      for phase, rule in rules.items()}
        eligible_addresses = set()
        slots = remaining
        staged = list(self._filters(now, facts, rows, measured)) if measured['available'] else []
        countries = mail_countries(self.maintenance.admin, (dict(email=row['email'], body=canonical(row))
                                  for row, step in staged if step == 'after_guards'))
        for row, step in staged:
            if step in ('unique_email', 'after_guards'):
                eligible_addresses.add(email_key(row['email']))
        subscriptions = {}
        if eligible_addresses and subscription:
            try:
                subscriptions = self.maintenance.mamba_sync.adapter.audience(eligible_addresses, scan_suppressions=False)
            except ERRORS:
                subscriptions = dict.fromkeys(eligible_addresses)
        order = ('in_stage', 'order_eligible', 'unique_email', 'after_guards')
        ready = []
        for row, step in staged:
            bucket = counts[row['mid_band'], row['stage']]
            bucket.update(order[:order.index(step) + 1])
            if step in ('unique_email', 'after_guards') and subscription:
                address = email_key(row['email'])
                match = subscriptions.get(address)
                state = ('subscribed' if match['subscribed'] else 'unsubscribed') if match else (
                    'unknown' if address in subscriptions else 'missing')
                bucket[state] += 1
            phase = row['stage']
            if step == 'after_guards' and phase in rules and not quiet_hours(now, countries[email_key(row['email'])]):
                ready.append(row)
        if not measured['available']:
            for row in rows:
                counts[row['mid_band'], row['stage']]['in_stage'] += 1
        day_key = day.isoformat()
        window_start = (day - timedelta(days=6)).isoformat()
        with self.ledger.db(write=True) as db:
            prior = {cid for cid, in db.execute('SELECT customer_id FROM maintenance_mid_enrollments '
                                                'WHERE experiment=?', (EXPERIMENT,))}
            previous, earlier_members = {}, set()
            for key, body in db.execute('SELECT day,body FROM maintenance_mid_simulation WHERE day<?', (day_key,)):
                snapshot = json.loads(body)
                earlier_members.update(snapshot.pop('simulated_members', []))
                if key >= window_start:
                    previous[key] = snapshot
            simulated_members = []
            for row in ready:
                if not slots:
                    break
                cid, phase = row['customer_id'], row['stage']
                member_key = digest([EXPERIMENT, 'simulation', cid])
                if cid in prior or member_key in earlier_members or not quotas[phase]:
                    continue
                arm = assignment(cid)
                bucket = counts[row['mid_band'], phase]
                bucket['enrollment'] += 1
                bucket[arm] += 1
                simulated_members.append(member_key)
                if arm == 'treatment':
                    slots -= 1
                    quotas[phase] -= 1
            report = dict(day=day_key, mail_available=measured['available'], remaining=remaining,
                          current_daily_limit=config['daily_limit'], simulated_daily_limit=daily_limit,
                          rows=[dict(band=band, stage=phase, **dict.fromkeys(
                              (*order, 'enrollment', 'control', 'treatment',
                               'subscribed', 'unsubscribed', 'missing', 'unknown'), 0)
                              | dict(values)) for (band, phase), values in counts.items()])
            db.execute('INSERT OR REPLACE INTO maintenance_mid_simulation VALUES(?,?)',
                       (day_key, canonical(dict(report, simulated_members=simulated_members))))
            previous[day_key] = report
        return dict(days=[previous.get(key.isoformat(), dict(day=key.isoformat(), status='unobserved'))
                          for key in (day - timedelta(days=offset) for offset in range(6, -1, -1))])

    def effects(self, as_of=None, period='realized'):
        from maintenance_mid_effects import measure

        if period not in ('realized', 'mature'):
            raise ValueError('maintenance_mid_effect_period')
        now = self.maintenance.clock()
        today = now.astimezone(SHANGHAI).date()
        day = date.fromisoformat(as_of) if as_of else today - timedelta(days=1)
        if day > today:
            raise ValueError('maintenance_mid_effect_date')
        with self.ledger.db() as db:
            members = [dict(row) for row in db.execute(
                f"SELECT m.*,e.batch,CASE WHEN e.state='issued' OR ({DISPATCHED_PENDING}) THEN e.dispatch_at END AS action_at "
                'FROM maintenance_mid_enrollments m LEFT JOIN maintenance_entries e '
                'ON e.id=m.entry_id WHERE m.experiment=? AND enrolled_at<?',
                (EXPERIMENT, stamp(min(day_end(day), now + timedelta(microseconds=1)))))]
        return measure(self.maintenance, members, BANDS, day, period, now)
