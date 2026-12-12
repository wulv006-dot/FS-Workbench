"""Customer-stage refresh, case attachment, and program review."""
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import cached_property
import json
import os
import logging
from pathlib import Path
import re
import sqlite3
import subprocess
from threading import Lock
from time import perf_counter

from customer_segments import ConfigCommitUnknown, load_config, thresholds, write_config
from maintenance_contact_effects import outreach_mail, read_contact_effects, read_email_funnel, refresh_contact_effects
from maintenance_dispatch import Bridge, Dispatcher, checked_template
from maintenance_effects import effects
from maintenance_ledger import (AWAITING, DISPATCHED_PENDING, IN_FLIGHT, MANUAL_RULE, MANUAL_WAITING,
                                REVOCABLE, Ledger, SHANGHAI, active_customer,
                                enqueue_entry, entry_view, fetch_entry, fetch_rule, marks, quota_used,
                                record_dispatch_identity, rule_view, stamp, transition, with_customer_snapshots)
from maintenance_outreach import Outreach, TEMPLATE_PATH, coupon_validity
from maintenance_review import (CouponIndex, canonical, coupon_time, digest, email_key,
                                manual_evidence, member_id, review_evidence, valid_email)
from maintenance_sources import AdminFacts, ProjectionChanged, UserProjection, locally_flagged_order
from maintenance_stages import (BANDS, FOLLOW_UP, GID, RANK, cohort, coupon_terms, day_end, matches_rule,
                                mid_band, new_event, payment, rank_customers, stock_event)
from vip_maintenance import PREFERRED, UK_US, case_closed, events_for, worker_error


LOGGER = logging.getLogger(__name__)
CONFIG_PATH = Path('/var/lib/fs-customer-segments/segments.json')
ACTOR = 'system-maintenance-stage'
REVIEW_READ_ERRORS = (LookupError, OSError, ValueError, TypeError, sqlite3.Error)
WHATSAPP_DAILY_LIMIT = 20
APPROVED_MANUAL_COUPONS = frozenset((1539, 1541, 1543, 1545))
# Rule ids of maintenance_mid.TERMS. Mid entries never enter manual queues or rule effects,
# including older entries left behind when a customer moves from lost to long_lost.
MID_RULE_IDS = ('mid-lost', 'mid-long-lost')
MID_RULE_SQL = "('mid-lost','mid-long-lost')"
ID = re.compile(r'[A-Za-z0-9_.:-]{1,128}')
ACCOUNT = re.compile(r'[A-Za-z0-9_.-]{1,64}')
SCHEMA = '''
CREATE TABLE IF NOT EXISTS maintenance_runs (
    day TEXT PRIMARY KEY, config_version INTEGER NOT NULL, publication TEXT NOT NULL, completed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS maintenance_customers (
    customer_id TEXT PRIMARY KEY, body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS maintenance_events (
    id TEXT PRIMARY KEY, customer_id TEXT NOT NULL, last_order_key TEXT NOT NULL,
    event_at TEXT NOT NULL, body TEXT NOT NULL, status TEXT NOT NULL, alert INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS maintenance_customer_events ON maintenance_events(customer_id,event_at);
CREATE TABLE IF NOT EXISTS maintenance_cases (
    customer_id TEXT PRIMARY KEY, case_id TEXT UNIQUE, status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS maintenance_overrides (
    customer_id TEXT PRIMARY KEY, tier TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS maintenance_changes (
    request_id TEXT PRIMARY KEY, actor TEXT NOT NULL, action TEXT NOT NULL, subject TEXT NOT NULL,
    before_json TEXT NOT NULL, after_json TEXT NOT NULL, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS maintenance_outcomes (
    days INTEGER PRIMARY KEY, observed_at TEXT NOT NULL, body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS maintenance_effect_schedule (
    day TEXT PRIMARY KEY, runs INTEGER NOT NULL, facts_token TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS maintenance_contact_outcomes (days INTEGER PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS maintenance_decisions (
    request_id TEXT PRIMARY KEY, actor TEXT NOT NULL, intent TEXT NOT NULL, receipt TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS maintenance_whatsapp_daily (
    day TEXT NOT NULL, customer_id TEXT NOT NULL, batch TEXT NOT NULL, PRIMARY KEY(day,customer_id)
);
CREATE TABLE IF NOT EXISTS maintenance_stock_days (day TEXT PRIMARY KEY, observation_day TEXT NOT NULL UNIQUE);
'''


class PendingIdentity(LookupError):
    pass


def strict_id(value):
    if not isinstance(value, str) or ID.fullmatch(value) is None:
        raise ValueError('maintenance_id')
    return value


def account(value):
    if not isinstance(value, str) or ACCOUNT.fullmatch(value) is None:
        raise ValueError('maintenance_account')
    return value


def keys(body, fields):
    if set(body) != set(fields.split()):
        raise ValueError('maintenance_request_fields')


def case_identities(db):
    query = '''SELECT common.id,common.baseline,
                      preferred.baseline AS preferred, known.customer_id AS customer_id
               FROM vip_cases AS common
               LEFT JOIN vip_preferred_cases AS preferred ON preferred.id=common.id
               LEFT JOIN maintenance_cases AS known ON known.case_id=common.id'''
    for case in db.execute(query):
        bodies = [json.loads(body) for body in (case['baseline'], case['preferred']) if body]
        identities = [body.get('identity') or {} for body in bodies]
        emails = {email_key(value) for item in identities for value in item.get('emails', ())
                  if isinstance(value, str)}
        uids = {member_id(value) for item in identities for value in item.get('uids', ())}
        yield case, emails, uids


def index_case_identities(db):
    by_email, by_uid = defaultdict(list), defaultdict(list)
    for item in case_identities(db):
        _, emails, uids = item
        for email in emails:
            by_email[email].append(item)
        for uid in uids - {None}:
            by_uid[uid].append(item)
    return by_email, by_uid


def matching_cases(db, customer, case_index=None):
    ident, email = customer['customer_id'], email_key(customer['email'])
    aliases = customer.get('identity_link', {}).get('source_customer_ids', (ident,))
    exact, conflicts = [], []
    uid_conflict = False
    uid = member_id(customer.get('uid'))
    if case_index is None:
        candidates = case_identities(db)
    else:
        by_email, by_uid = case_index
        candidates = {item[0]['id']: item for item in by_email[email] + by_uid[uid]}.values()
    for case, emails, uids in candidates:
        if not (email in emails or uid and uid in uids) or case_closed(db, case['id']):
            continue
        if emails == {email} and (case['customer_id'] is None or case['customer_id'] in aliases):
            exact.append(case['id'])
        else:
            conflicts.append(case['id'])
            uid_conflict |= bool(email not in emails and uid and uid in uids)
    return sorted(exact), sorted(conflicts), uid_conflict


def create_case(db, customer, at):
    ident, email = customer['customer_id'], customer['email']
    case_id = digest([ident, stamp(at)])[:32]
    body = dict(buyerId=ident, siteId='266',
                identity=dict(emails=[email], uids=[], esBuyerIds=[], customerIds=[ident]))
    db.execute('INSERT INTO vip_cases(id,week,opened_at,baseline) VALUES(?,?,?,?)',
               (case_id, '', stamp(at), canonical(body)))
    return case_id


def store_case_link(db, customer, case_id, status):
    if db.execute('SELECT 1 FROM maintenance_cases WHERE customer_id=?', (customer,)).fetchone():
        db.execute('UPDATE maintenance_cases SET case_id=?,status=? WHERE customer_id=?', (case_id, status, customer))
    else:
        db.execute('INSERT INTO maintenance_cases VALUES(?,?,?)', (customer, case_id, status))


def case_bindings(db, customer):
    aliases = customer.get('identity_link', {}).get('source_customer_ids', (customer['customer_id'],))
    return {row['customer_id']: row for row in db.execute(
        f'SELECT customer_id,case_id,status FROM maintenance_cases WHERE customer_id IN ({marks(aliases)})', aliases)}


def case_binding(db, customer, *, entering_stage=False, case_index=None):
    ident = customer['customer_id']
    bindings = case_bindings(db, customer)
    prior = bindings.get(ident)
    if customer.get('email_conflict'):
        return None, 'pending_identity', [], [], 'email_conflict'
    if not valid_email(customer['email']):
        return None, 'pending_identity', [], [], 'invalid_email'
    exact, conflicts, uid_conflict = matching_cases(db, customer, case_index)
    reason = 'case_binding_pending'
    if uid_conflict:
        reason = 'uid_case_conflict'
    elif conflicts:
        reason = 'email_case_conflict'
    elif len(exact) > 1:
        reason = 'multiple_open_cases'
    if any(binding['status'] == 'pending_identity' for binding in bindings.values()):
        return None, 'pending_identity', exact, conflicts, reason
    ambiguous = bool(conflicts or len(exact) > 1)
    if prior is None and not ambiguous and exact and customer.get('identity_link'):
        owner = db.execute('SELECT customer_id FROM maintenance_cases WHERE case_id=?', (exact[0],)).fetchone()
        if owner:
            return exact[0], 'linked', exact, conflicts, None
    if prior and prior['case_id'] in exact and not ambiguous:
        return prior['case_id'], 'linked', exact, conflicts, None
    if prior and prior['status'] == 'linked':
        resolution = db.execute("SELECT after_json FROM maintenance_changes WHERE action='case_link' "
                                f'AND subject IN ({marks(bindings)}) ORDER BY rowid DESC LIMIT 1', tuple(bindings)).fetchone()
        if resolution:
            selected = json.loads(resolution['after_json'])
            if (selected['case_id'] in exact and prior['case_id'] in (None, selected['case_id'])
                    and selected.get('candidates') == [exact, conflicts]):
                return selected['case_id'], 'linked', exact, conflicts, None
    if ambiguous or (prior and not (entering_stage and case_closed(db, prior['case_id']))):
        return None, 'pending_identity', exact, conflicts, reason
    return None, 'unlinked', exact, conflicts, reason


def case_link(db, customer, at):
    case_id, status, exact, _, _ = case_binding(db, customer, entering_stage=True)
    if status == 'unlinked':
        case_id, status = (exact[0] if exact else create_case(db, customer, at)), 'linked'
        store_case_link(db, customer['customer_id'], case_id, status)
    elif status == 'pending_identity':
        # Keep a prior assignment reserved until it is explicitly resolved.
        ident = customer['customer_id']
        if not db.execute('SELECT 1 FROM maintenance_cases WHERE customer_id=?', (ident,)).fetchone():
            db.execute("INSERT INTO maintenance_cases VALUES(?,NULL,'pending_identity')", (ident,))
    return case_id, status


def case_contacts(db, case_id):
    contacts = []
    for request_id, actor, at, body in db.execute(
            'SELECT request_id,actor,at,payload FROM vip_events WHERE case_id=?', (case_id,)):
        event = json.loads(body)
        if event['event'] == 'contacted':
            contacts.append(dict(request_id=request_id, at=at, actor=actor,
                                 contacted_at=event.get('contacted_at')))
    return contacts


def contact_evidence(db, customer):
    case_id, status, _, _, reason = case_binding(db, customer)
    if status != 'linked':
        raise PendingIdentity(reason)
    return case_contacts(db, case_id)


def event_order_valid(facts, event, customer, orders=None):
    if not event or event['status'] != 'active' or event['customer_id'] != customer:
        return False
    key = event['last_order_key']
    order = facts.find_order(key) if orders is None else orders.get(key)
    return bool(order and order['valid'] and order['customer_id'] in facts.identity_ids(customer)
                and str(order['gid']) == GID)


def dispatch_event(db, row):
    return db.execute('SELECT customer_id,last_order_key,status FROM maintenance_events WHERE id=?',
                      (row['event_id'],)).fetchone()


def same_cycle(entry, customer):
    return all(entry['event'].get(key) == customer[key] for key in ('stage', 'last_order_key'))


def recommendation_item(customer, rule, entry, source):
    fields = ('tier', 'stage', 'customer_type', 'rank', 'score', 'reason', 'email',
              'amount_usd', 'purchase_days', 'days_since_last_paid', 'last_paid_at')
    return dict({key: customer[key] for key in fields}, source=source, coupon=coupon_terms(rule),
                rule_id=rule['id'], unknown_amount_orders=customer.get('unknown_amount_orders', 0),
                id=entry['id'] if entry else None, state=entry['state'] if entry else 'stock')


def assign_empty(db, case_id, owner, event, rule, at):
    if not case_id or owner is None:
        return
    updated = db.execute('UPDATE vip_cases SET owner=? WHERE id=? AND owner IS NULL', (owner, case_id)).rowcount
    request_id = 'ma_' + digest([event, rule])[:32]
    db.execute('INSERT INTO maintenance_changes VALUES(?,?,?,?,?,?,?)',
               (request_id, ACTOR, 'rule_assign' if updated else 'rule_assign_skipped', case_id,
                'null', canonical(owner), stamp(at)))


class RecommendationPool:
    """Rank the four FC27 bands and apply one eligibility policy to stock and outreach."""

    def __init__(self, ledger, admin, usage):
        self.ledger = ledger
        self.admin = admin
        self.usage = usage
        self._recent_grants = None

    def _coupon_exclusions(self, facts, at, customers, *, refresh=False):
        owners = {uid: next(iter(ids)) for uid, ids in facts.uid_customers.items()
                  if len(ids) == 1 and not customers.isdisjoint(ids)}
        cached = self._recent_grants
        if (refresh or not cached or not owners.keys() <= cached[1]
                or not timedelta(0) <= at - cached[0] < timedelta(minutes=5)):
            cached = at, set(owners), self.admin.recent_grant_members(owners, at)
            self._recent_grants = cached
        grants = {owners[uid] for uid in cached[2] if uid in owners}
        return grants, self.usage(facts, at, refresh=refresh)

    def _recommendation_inputs(self, db, facts, *, outreach=False, source_rows=None):
        bands = BANDS + (('ultra', 'silent'), ('high', 'silent')) if outreach else BANDS
        if source_rows is not None:
            bands += tuple(('unverified', stage) for stage in FOLLOW_UP)
        customers = []
        for row in db.execute('SELECT body FROM maintenance_customers'):
            customer = json.loads(row['body'])
            if (customer['tier'], customer['stage']) in bands and (
                    source_rows is None or customer['customer_id'] in source_rows):
                if 'purchase_days' not in customer:
                    # Read snapshots written before purchase-day counts were stored.
                    end = day_end(date.fromisoformat(customer['observation_date']))
                    customer['purchase_days'] = len({payment(order).date() for order in
                        facts.customer_orders(customer['customer_id'])
                        if order['valid'] and str(order['gid']) == GID and payment(order) < end})
                customers.append(customer)
        if source_rows is not None:
            existing = {row['customer_id'] for row in customers}
            customers.extend(row for ident, row in source_rows.items() if ident not in existing)
        rules = [rule_view(row) for row in db.execute('SELECT * FROM maintenance_rules')]
        rules = sorted((rule for rule in rules if rule['enabled'] and rule['template']),
                       key=lambda rule: (rule['priority'], rule['id']))
        entries = defaultdict(list)
        owners = {alias: customer['customer_id'] for customer in customers
                  for alias in customer.get('identity_link', {}).get('source_customer_ids', (customer['customer_id'],))}
        rows = db.execute('SELECT e.*, v.body AS event_body, v.status AS event_status '
                          'FROM maintenance_entries e JOIN maintenance_events v ON v.id=e.event_id '
                          'ORDER BY e.created_at,e.id')
        for row in rows:
            ident = owners.get(row['customer_id'])
            if ident is None or (row['rule_id'] == MANUAL_RULE and not outreach):
                continue
            entry = entry_view(row)
            entry['event'] = json.loads(entry.pop('event_body'))
            entries[ident].append(entry)
        return rank_customers(customers, bands=bands), rules, entries

    def _candidate(self, db, customer, at, exclusions, case_index, *, outreach=False):
        ident = customer['customer_id']
        address = customer['email']
        grants, usage = exclusions
        aliases = customer.get('identity_link', {}).get('source_customer_ids', (ident,))
        if (not valid_email(address) or customer.get('email_conflict') or grants.intersection(aliases)
                or (not outreach and active_customer(db, ident, at, aliases=aliases))
                or any(not str((row.get('memberCoupon') or {}).get('grant_batch_no') or '').startswith('FCSM_')
                       for row in usage.for_customer(ident)['matched'])):
            return None
        case_id, status, exact, _, _ = case_binding(db, customer, entering_stage=True, case_index=case_index)
        if status == 'pending_identity':
            return None
        case_id = case_id or next(iter(exact), None)
        owner = db.execute('SELECT owner FROM vip_cases WHERE id=?', (case_id,)).fetchone()['owner'] if case_id else None
        # A case may have been closed or replaced since the last actual contact.
        email = email_key(address)
        exact_history = [case['id'] for case, emails, _ in case_index[0][email]
                         if emails == {email} and (case['customer_id'] is None or case['customer_id'] in aliases)]
        contacts = (coupon_time(row['contacted_at'] or row['at'])
                    for historical_id in exact_history for row in case_contacts(db, historical_id))
        last_contact = max((contact for contact in contacts if contact <= at), default=None)
        if last_contact and at - timedelta(days=14) <= last_contact:
            return None
        return dict(owner=owner, last_contact_date=last_contact.astimezone(SHANGHAI).date().isoformat()
                    if last_contact else None)

    def enqueue_stock(self, facts, clock):
        at = clock()
        local_day = at.astimezone(SHANGHAI).date()
        if facts.day != local_day - timedelta(days=1):
            return
        today = local_day.isoformat()
        observation = facts.day.isoformat()
        processed = 'SELECT 1 FROM maintenance_stock_days WHERE day=? OR observation_day=?'
        with self.ledger.db() as db:
            if db.execute(processed, (today, observation)).fetchone():
                return
            if db.execute('SELECT max(day) FROM maintenance_runs').fetchone()[0] != observation:
                return
            if not any(rule['enabled'] and rule['template'] and (rule['tier'], rule['stage']) in BANDS
                       for rule in (rule_view(row) for row in db.execute('SELECT * FROM maintenance_rules'))):
                return
            ranked, rules, entries = self._recommendation_inputs(db, facts)
        customers = {row['customer_id'] for pool in ranked.values() for row in pool
                     if any(matches_rule(rule, row) for rule in rules) and not any(
                         entry['state'] in REVOCABLE + IN_FLIGHT or same_cycle(entry, row)
                         for entry in entries[row['customer_id']])}
        if not customers:
            return
        exclusions = self._coupon_exclusions(facts, at, customers)
        with self.ledger.db(write=True) as db:
            generation = clock()
            if generation.astimezone(SHANGHAI).date().isoformat() != today:
                return
            if db.execute(processed, (today, observation)).fetchone():
                return
            if db.execute('SELECT max(day) FROM maintenance_runs').fetchone()[0] != observation:
                return
            ranked, rules, entries = self._recommendation_inputs(db, facts)
            if not any(ranked.values()):
                return
            used = {rule['id']: quota_used(db, rule['id'], today) for rule in rules}
            case_index = index_case_identities(db)
            for band, pool in ranked.items():
                pending = sum(any((entry['event'].get('tier'), entry['event'].get('stage')) == band
                                  and same_cycle(entry, customer)
                                  and self._occupies_stock_slot(entry)
                                  for entry in entries[customer['customer_id']]) for customer in pool)
                for customer in pool:
                    if pending >= 10:
                        break
                    if customer['customer_id'] not in customers:
                        continue
                    history = entries[customer['customer_id']]
                    if any(entry['state'] in REVOCABLE + IN_FLIGHT or same_cycle(entry, customer)
                           for entry in history):
                        continue
                    rule = next((rule for rule in rules if matches_rule(rule, customer)), None)
                    if not rule or used[rule['id']] >= rule['daily_quota'] or self._candidate(
                            db, customer, at, exclusions, case_index) is None:
                        continue
                    event = stock_event(customer, generation)
                    saved = db.execute("INSERT OR IGNORE INTO maintenance_events VALUES(?,?,?,?,?,'active',?)",
                                       (event['id'], customer['customer_id'], event['last_order_key'],
                                        event['event_at'], canonical(event), int(rule['alert'])))
                    if not saved.rowcount:
                        continue
                    case_id, _ = case_link(db, customer, generation)
                    assign_empty(db, case_id, rule['owner'], event['id'], rule['id'], generation)
                    enqueue_entry(db, event['id'], customer['customer_id'], customer['email'], rule, generation)
                    used[rule['id']] += 1
                    pending += 1
            db.execute('INSERT INTO maintenance_stock_days VALUES (?,?)', (today, observation))

    @staticmethod
    def _occupies_stock_slot(entry):
        if entry['state'] == 'reviewing':
            # First reviews still reserve slots; known blockers stay on the review queue.
            result = entry['result'] or {}
            return result.get('decision') != 'defer' and not result.get('identity_reason')
        return entry['state'] in ('ready', 'needs_decision')

    def view(self, facts, at, limit, *, export=False, source_rows=None, refresh=True):
        with self.ledger.db() as db:
            db.execute('BEGIN')
            ranked, rules, entries = self._recommendation_inputs(db, facts, outreach=export, source_rows=source_rows)
        customers = {row['customer_id'] for pool in ranked.values() for row in pool if export or any(
            entry['state'] == 'ready' and same_cycle(entry, row) for entry in entries[row['customer_id']])}
        exclusions = None
        verified = True
        latest = facts.latest_fc_order_keys(customers, at) if customers else {}
        if customers:
            try:
                exclusions = self._coupon_exclusions(facts, at, customers, refresh=export and refresh)
            except REVIEW_READ_ERRORS:
                if export:
                    raise
                verified = False
        today = at.astimezone(SHANGHAI).date()
        bands, decisions, exported = [], [], []
        with self.ledger.db() as db:
            db.execute('BEGIN')
            case_index = index_case_identities(db) if exclusions else None
            for (tier, stage), pool in ranked.items():
                offers = [rule for rule in rules if (rule['tier'], rule['stage']) == (tier, stage)]
                quota = [dict(rule_id=rule['id'], customer_type=rule['customer_type'], coupon=coupon_terms(rule),
                              used=quota_used(db, rule['id'], today.isoformat()), limit=rule['daily_quota'])
                         for rule in offers]
                ready, manual, decision_count = [], [], 0
                for customer in pool:
                    customer_entries = entries[customer['customer_id']]
                    automatic = [entry for entry in customer_entries if entry['rule_id'] != MANUAL_RULE]
                    history = [entry for entry in automatic if same_cycle(entry, customer)]
                    ready_entry = next((entry for entry in history if entry['state'] == 'ready'
                                        and entry['event_status'] == 'active'
                                        and email_key(entry['email']) == email_key(customer['email'])
                                        and any((offer['id'], offer['version']) == (entry['rule_id'], entry['rule_version'])
                                                and matches_rule(offer, customer) for offer in offers)), None)
                    reviews = [entry for entry in automatic if entry['state'] == 'needs_decision'
                               and entry['event_status'] == 'active'
                               and (entry['event'].get('tier'), entry['event'].get('stage')) in ranked
                               and entry['event'].get('last_order_key') == customer['last_order_key']
                               and email_key(entry['email']) == email_key(customer['email'])]
                    offer = next((rule for rule in offers if matches_rule(rule, customer)), None)
                    decision_count += bool(reviews)
                    if not export:
                        for review in reviews:
                            item = recommendation_item(customer, review['rule_body'], review, 'decision')
                            item['result'] = {key: review['result'][key] for key in ('reasons', 'digest')}
                            order_keys = [row['order_key'] for row in review['result'].get('order_exceptions', [])]
                            item['order_keys'] = list(dict.fromkeys(order_keys + [customer['last_order_key']]))
                            decisions.append(item)
                    if (exclusions is None or latest.get(customer['customer_id']) != customer['last_order_key']
                            or (not export and not ready_entry)):
                        continue
                    if export and source_rows is None and Decimal(customer['amount_usd']) < 500:
                        continue
                    contact = self._candidate(db, customer, at, exclusions, case_index, outreach=export)
                    if contact is None or facts.email_conflict(customer['customer_id'], customer['email']):
                        continue
                    latest_coupon = max((entry for entry in customer_entries if (entry['batch'] or '').startswith('FCSM_')),
                                        key=lambda entry: (entry['dispatch_at'], entry['id']), default=None)
                    coupon_status = {'issued': 'confirmed', 'pending_register': 'pending_register',
                                     'unknown': 'unknown', 'dispatching': 'unknown'}.get(
                                         latest_coupon['state'] if latest_coupon else None, 'none')
                    if export and latest_coupon and coupon_status != 'none' and (
                            latest_coupon['event']['last_order_key'] == customer['last_order_key']):
                        item = recommendation_item(customer, latest_coupon['rule_body'], latest_coupon, 'granted')
                    elif ready_entry:
                        item = recommendation_item(customer, ready_entry['rule_body'], ready_entry, 'recommendation')
                        ready.append(item)
                    elif reviews:
                        item = recommendation_item(customer, reviews[0]['rule_body'], reviews[0], 'decision')
                    elif (offer or (export and (stage == 'silent' or source_rows is not None))) and not history and not any(entry['state'] in REVOCABLE + IN_FLIGHT
                                                          for entry in automatic):
                        item = recommendation_item(customer, offer or {'id': None}, None, 'stock')
                    else:
                        continue
                    if export:
                        contact_coupon = item['coupon']
                        validity = None
                        if coupon_status in ('confirmed', 'pending_register'):
                            actual = coupon_terms(latest_coupon['rule_body'])
                            validity = coupon_validity(actual, latest_coupon['dispatch_at'], at)
                            contact_coupon = actual if validity == 'active' else {}
                        manual.append(dict(item, **contact, customer_id=customer['customer_id'],
                                           last_order_key=customer['last_order_key'], coupon_status=coupon_status,
                                           wait_for_coupon=coupon_status == 'unknown' or (
                                               ready_entry is not None and coupon_status == 'none'),
                                           sources=source_rows[customer['customer_id']]['sources'] if source_rows is not None else [],
                                           manual_eligible=bool(customer['tier'] in ('high', 'ultra')
                                                                and Decimal(customer['amount_usd']) >= 500),
                                           coupon_validity=validity, contact_coupon=contact_coupon))
                bands.append(dict(tier=tier, stage=stage, pool_count=len(pool), ready_count=len(ready) if verified else None,
                                  decision_count=decision_count, rules=quota, items=ready[:limit]))
                exported.extend(manual[:limit])
        if export:
            return dict(week=(today - timedelta(days=today.weekday())).isoformat(), items=exported)
        return dict(bands=bands, decisions=decisions,
                    ready_count=sum(band['ready_count'] for band in bands) if verified else None,
                    decision_count=sum(band['decision_count'] for band in bands),
                    coupon_verification='ready' if verified else 'unavailable')

class Maintenance:
    def __init__(self, store, *, source=None, admin=None, bridge=None, config_path=CONFIG_PATH, clock=None,
                 template_path=TEMPLATE_PATH):
        self.ledger = Ledger(store.db)
        self.source = source or UserProjection()
        self.admin = admin or AdminFacts()
        self.bridge = bridge or Bridge()
        self.config_path = config_path
        self.clock = clock or (lambda: datetime.now(SHANGHAI))
        self.cache_lock = Lock()
        self._facts_cache = {}
        self._advanced_revision = None
        self._rule_generation = 0
        self._usage = None
        self.recommendation_pool = RecommendationPool(self.ledger, self.admin, self.usage)
        self.outreach = Outreach(lambda *args: self.admin.contact_orders(*args), template_path)
        self.dispatcher = Dispatcher(self.ledger, self.bridge, self.prepare_recheck, self.clock)
        with self.ledger.db() as db:
            db.executescript(SCHEMA)

    def facts(self, latest=False, *, timing=None):
        started = perf_counter()
        with self.cache_lock:
            locked = perf_counter()
            facts = self._facts_cache.get(latest)
            reload = facts is None or facts.token != self.source.token()
            checked = perf_counter()
            if reload:
                facts = self.source.read(self.clock(), latest=latest)
                self._facts_cache[latest] = facts
        finished = perf_counter()
        durations = ((locked - started) * 1000, (checked - locked) * 1000, (finished - checked) * 1000)
        if timing is not None:
            timing.update(zip(('lock_wait_ms', 'token_ms', 'load_ms'), durations))
        if finished - started >= 0.25:
            logging.getLogger(__name__).warning(
                'Customer facts timing lock_wait_ms=%.0f token_ms=%.0f load_ms=%.0f',
                *durations)
        return facts

    @cached_property
    def coupon_mail(self):
        from maintenance_email import CouponMail
        return CouponMail(self)

    def notify_coupon_email(self):
        dispatch = os.environ.get('FS_CUSTOMER_MAINTENANCE_DISPATCH') == '1'
        if dispatch:
            from maintenance_mail_recovery import run
            self.mail_step('recovery', lambda: run(self.coupon_mail))
        self.mail_step('coupon', lambda: self.coupon_mail.run())
        self.mail_step('reminder', lambda: self.reminder_mail.run())
        self.mail_step('mid', lambda: self.mid.run(dispatch=dispatch))

    @staticmethod
    def mail_step(name, run):
        try:
            status = run()
        except Exception as error:
            LOGGER.error('Maintenance mail %s failed: %s', name, worker_error(error))
        else:
            LOGGER.info('Maintenance mail %s %s', name, status or 'completed')

    @cached_property
    def mid(self):
        from maintenance_mid import MidRetention
        return MidRetention(self)

    @cached_property
    def reminder_mail(self):
        from maintenance_reminders import ReminderMail
        return ReminderMail(self)

    @cached_property
    def mamba_sync(self):
        from maintenance_mamba_sync import WeeklySync
        return WeeklySync(self)

    def sync_mamba_audience(self):
        self.mamba_sync.run()
        self.campaigns.run()

    @cached_property
    def campaigns(self):
        from maintenance_campaigns import Campaigns
        return Campaigns(self, self.mamba_sync.adapter)

    def advance(self, facts, config):
        at = self.clock()
        with self.ledger.db() as db:
            last = db.execute('SELECT max(day) FROM maintenance_runs').fetchone()[0]
        if last and date.fromisoformat(last) > facts.day:
            raise ValueError('maintenance_publication_regressed')
        day = date.fromisoformat(last) + timedelta(days=1) if last else facts.day
        while day <= facts.day:
            if not facts.covered(day_end(day) - timedelta(days=1), day_end(day)):
                break
            self._day(facts, day, config, at)
            day += timedelta(days=1)
        self._refresh_identity_links(facts)
        self._void_corrected(facts, at)
        try:
            self.recommendation_pool.enqueue_stock(facts, self.clock)
        except REVIEW_READ_ERRORS as error:
            # A failed stock preflight must not interrupt the existing review queue.
            LOGGER.warning('Maintenance stock preflight unavailable: %s', worker_error(error))
            return False
        return True

    def _require_projection(self, facts):
        observed = self.source.token()
        if observed != facts.token:
            raise ProjectionChanged(facts.token, observed)

    def _refresh_identity_links(self, facts):
        # Older daily rows become actionable as soon as the association is available.
        with self.ledger.db() as db:
            rows = db.execute('SELECT customer_id,body FROM maintenance_customers').fetchall()
        changes = []
        for ident, raw in rows:
            customer = json.loads(raw)
            conflict = facts.email_conflict(ident, customer['email'])
            evidence = facts.identity_evidence(ident)
            if conflict == customer.get('email_conflict') and evidence == customer.get('identity_link', {}):
                continue
            if evidence:
                customer['identity_link'] = evidence
            else:
                customer.pop('identity_link', None)
            customer['email_conflict'] = conflict
            changes.append((canonical(customer), ident, raw))
        if changes:
            with self.ledger.db(write=True) as db:
                db.executemany('UPDATE maintenance_customers SET body=? WHERE customer_id=? AND body=?', changes)
                self._require_projection(facts)

    def _void_corrected(self, facts, at):
        with self.ledger.db() as db:
            active = db.execute("SELECT * FROM maintenance_events WHERE status='active'").fetchall()
        if not active:
            return
        orders = facts.find_orders({row['last_order_key'] for row in active})
        corrected = []
        for row in active:
            if event_order_valid(facts, row, row['customer_id'], orders):
                continue
            end = day_end(coupon_time(json.loads(row['body'])['last_paid_at']).astimezone(SHANGHAI).date())
            if facts.covered(end - timedelta(days=1), end):
                corrected.append(row)
        if not corrected:
            return
        with self.ledger.db(write=True) as db:
            self._require_projection(facts)
            for row in corrected:
                changed = db.execute("UPDATE maintenance_events SET status='void' WHERE id=? AND status='active' "
                                     'AND customer_id=? AND last_order_key=? AND body=?',
                                     (row['id'], row['customer_id'], row['last_order_key'], row['body']))
                if changed.rowcount:
                    self.ledger.void(db, at, ACTOR, event_id=row['id'])
            self._require_projection(facts)

    def _day(self, facts, day, config, at):
        current = facts.stage_cohort(day, config)
        for cid, customer in current.items():
            customer['email_conflict'] = facts.email_conflict(cid, customer['email'])
        with self.ledger.db(write=True) as db:
            if db.execute('SELECT 1 FROM maintenance_runs WHERE day=?', (day.isoformat(),)).fetchone():
                return
            previous = {row['customer_id']: json.loads(row['body']) for row in db.execute(
                'SELECT * FROM maintenance_customers')}
            rules = [fetch_rule(db, row['id']) for row in db.execute('SELECT id FROM maintenance_rules')]
            rules = sorted((rule for rule in rules if rule['enabled']), key=lambda rule: (rule['priority'], rule['id']))
            db.execute('DELETE FROM maintenance_customers')
            db.executemany('INSERT INTO maintenance_customers VALUES(?,?)',
                           [(cid, canonical(value)) for cid, value in current.items()])
            for cid, customer in sorted(current.items()):
                event = new_event(previous.get(cid), customer)
                if event is None:
                    continue
                selected = [rule for rule in rules if matches_rule(rule, customer)
                            and coupon_time(rule['enabled_at']) <= coupon_time(event['event_at'])]
                if db.execute('SELECT 1 FROM maintenance_events WHERE id=?', (event['id'],)).fetchone():
                    continue
                db.execute("INSERT INTO maintenance_events VALUES(?,?,?,?,?,'active',?)",
                           (event['id'], cid, event['last_order_key'], event['event_at'], canonical(event),
                            int(any(rule['alert'] for rule in selected))))
                case_id, _ = case_link(db, customer, at)
                for rule in selected:
                    assign_empty(db, case_id, rule['owner'], event['id'], rule['id'], at)
                    if rule['template'] and valid_email(customer['email']):
                        enqueue_entry(db, event['id'], cid, customer['email'], rule, at)
            db.execute('INSERT INTO maintenance_runs VALUES(?,?,?,?)',
                       (day.isoformat(), config['version'], facts.publication['publication_id'], stamp(at)))

    def usage(self, facts, at, *, refresh=False):
        if not refresh and self._usage and self._usage[2] == facts.token and at - self._usage[0] < timedelta(minutes=10):
            return self._usage[1]
        logs = []
        start = at - timedelta(days=30)
        while start < at:
            end = min(start + timedelta(days=7), at)
            logs.extend(self.admin.logs(start, end))
            start = end
        numbers = {str(log['order_no']) for log in logs if log.get('order_no')}
        owners = [dict(row, customer_id=facts.canonical_customer(row['customer_id']))
                  for row in self.source.coupon_orders(numbers, facts.token)]
        index = CouponIndex(owners, logs, facts.uid_customers if logs else {})
        self._usage = (at, index, facts.token)
        return index

    def whatsapp_followups(self, at, sources, filters):
        from maintenance_contact_effects import contacts, effect_mail
        from maintenance_email import coupon_expiry, read_coupon_activity
        from maintenance_outreach import COUPONS

        day = at.astimezone(SHANGHAI).date()
        result = dict(day=day.isoformat(), week=(day - timedelta(days=day.weekday())).isoformat(), items=[], email_auto_available=False)
        activity = read_coupon_activity(suppressions=True)
        if activity is None:
            return result
        result['email_auto_available'] = True
        with self.ledger.db() as db:
            sent = effect_mail(db, activity['sends'], include_mid=True)
            history = {r['customer']: r['at'] for r in sorted(contacts(db), key=lambda r: r['at'])
                       if r['channel'] == 'whatsapp'}
            chosen = dict(db.execute('SELECT customer_id,batch FROM maintenance_whatsapp_daily WHERE day=?',
                                     (day.isoformat(),)))
            entries = {r['batch']: r for r in db.execute("""
                SELECT e.*,v.body AS customer FROM maintenance_entries e JOIN maintenance_events v ON e.event_id=v.id
                WHERE length(e.batch)>0 AND (e.state='issued' OR e.state='pending_register')""")}
            candidates = []
            latest = {r['customer']:r for r in sorted(sent, key=lambda r: r['at'])}
            for cid, notice in latest.items():
                start, batch = notice['at'], notice['batch']
                row = entries.get(batch)
                if (not row or chosen.get(cid, batch) != batch or at - start < timedelta(hours=72)
                        or (cid in history and history[cid] >= start)
                        or email_key(row['email']) in activity['suppressed']):
                    continue
                customer = json.loads(row['customer'])
                if (customer.get('email_conflict') or email_key(customer.get('email')) != email_key(row['email'])
                        or customer.get('stage') not in ('silent','lost','long_lost')):
                    continue
                entry = entry_view(row)
                terms = coupon_terms(entry['rule_body'])
                customer.update(rank=0, score=None, reason='邮件发券满 72 小时未下单',
                                days_since_last_paid=(day - coupon_time(customer['last_paid_at']).date()).days)
                item = recommendation_item(customer, entry['rule_body'], entry, 'granted')
                item.update(customer_id=cid, last_order_key=customer['last_order_key'], manual_eligible=False,
                            coupon_status='confirmed' if row['state'] == 'issued' else 'pending_register',
                            contact_coupon=terms, coupon_validity='active', wait_for_coupon=False,
                            email_auto=dict(status='sent', sent_at=start.isoformat(), priority_reason='whatsapp_72h'),
                            batch=batch, sent=start, expiry=coupon_expiry(terms, row['dispatch_at']))
                candidates.append(item)
        if not candidates:
            return result
        facts = self.facts(latest=True)
        owner = facts.canonical_customer
        keys = facts.latest_fc_order_keys({r['customer_id'] for r in candidates}, at)
        owners = facts.exact_customers({email_key(r['email']) for r in candidates})
        history = {owner(cid): when for cid, when in sorted(history.items(), key=lambda item: item[1])}
        chosen = {owner(cid): batch for cid, batch in chosen.items()}
        with self.ledger.db() as db:
            cases = index_case_identities(db)
            eligible = []
            for row in candidates:
                cid, batch, sent_at = row['customer_id'], row['batch'], row['sent']
                person = owner(cid)
                if (keys.get(cid) != row['last_order_key'] or owners.get(email_key(row['email'])) != person
                        or chosen.get(person, batch) != batch or (person in history and history[person] >= sent_at)):
                    continue
                identity = dict(json.loads(entries[batch]['customer']), identity_link=facts.identity_evidence(cid))
                if case_binding(db, identity, entering_stage=True, case_index=cases)[1] != 'pending_identity':
                    eligible.append(row)
            candidates = eligible
        if not candidates:
            return result
        begin = min(r['sent'] for r in candidates)
        orders = self.admin.reminder_orders({email_key(r['email']) for r in candidates}, begin, at)
        # A pending registration may now have a member coupon. Read actual grants in batches.
        expiries = self.admin.reminder_expiries({r['batch'] for r in candidates})
        ready = []
        for row in candidates:
            if orders.get(email_key(row['email']), 0) >= int(row['sent'].timestamp()):
                continue
            if row['batch'] in expiries:
                row['coupon_status'] = 'confirmed'
                row['expiry'] = expiries[row['batch']]
            elif row['coupon_status'] == 'confirmed':
                continue
            if row['expiry'] and row['expiry'] > at:
                ready.append(row)
        ready.sort(key=lambda r:(owner(r['customer_id']) not in chosen, r['tier'] != 'ultra', r['expiry'], r['batch']))
        self.outreach.enrich(ready, at)
        # Contact reads can take several seconds. Recheck opt-outs before exposing the list.
        current = read_coupon_activity(suppressions=True)
        if current is None:
            return dict(result, email_auto_available=False)
        used = {cid for cid, when in history.items() if when.astimezone(SHANGHAI).date() == day}
        with self.ledger.db(write=True) as db:
            chosen = {owner(cid): batch for cid, batch in db.execute(
                'SELECT customer_id,batch FROM maintenance_whatsapp_daily WHERE day=?', (day.isoformat(),))}
            for row in ready:
                cid, batch = row['customer_id'], row.pop('batch')
                person = owner(cid)
                if (row['channel'] != 'whatsapp' or person in used or chosen.get(person, batch) != batch
                        or email_key(row['email']) in current['suppressed']):
                    continue
                if person not in chosen:
                    if len(used.union(chosen)) >= WHATSAPP_DAILY_LIMIT:
                        continue
                    db.execute('INSERT INTO maintenance_whatsapp_daily VALUES(?,?,?)', (day.isoformat(), cid, batch))
                    chosen[person] = batch
                source = (sources.get(cid) or sources.get(person)) if sources is not None else None
                if sources is not None and source is None:
                    continue
                if any(row[k] != v for k, v in filters.items() if k != 'email_auto_filter'):
                    continue
                row['sources'] = source['sources'] if source is not None else []
                row['expires_at'] = row.pop('expiry').isoformat()
                row['strategy_zh'] = '只提醒原券，不另发券'
                row['subject'] = ''
                row['body'] = ('Hey! Check the FC 27 coupon in your email to finish signing up.'
                               if row['coupon_status'] == 'pending_register' else
                               'Your FC 27 coupon is still available. Check it here ' + COUPONS)
                row['rank'] = len(result['items']) + 1
                for key in ('sent', 'last_order_key', 'contact_coupon'):
                    del row[key]
                result['items'].append(row)
        return result

    def recommendations(self, limit, *, export=False, source_rows=None, filters=None):
        at = self.clock()
        if export and (filters or {}).get('email_auto_filter') == 'whatsapp_72h':
            return self.whatsapp_followups(at, source_rows, filters)
        result = self.recommendation_pool.view(self.facts(latest=True), at, None if filters else limit,
                                               export=export, source_rows=source_rows)
        if export:
            if filters:
                result['items'] = [row for row in result['items'] if all(row[key] == value
                    for key, value in filters.items() if key not in ('channel', 'email_auto_filter'))]
            with self.ledger.db() as db:
                result['email_auto_available'], result['items'] = outreach_mail(
                    db, result['items'], at, (filters or {}).get('email_auto_filter'))
            self.outreach.enrich(result['items'], at)
            if filters:
                buckets = Counter()
                selected = []
                for row in result['items']:
                    band = row['tier'], row['stage']
                    if ('channel' not in filters or row['channel'] == filters['channel']) and (
                            limit is None or buckets[band] < limit):
                        selected.append(row)
                        buckets[band] += 1
                result['items'] = selected
            for row in result['items']:
                del row['last_order_key'], row['contact_coupon']
        return result

    def weekly_sources(self, vip, scopes):
        facts = self.facts(latest=True)
        config = load_config(self.config_path)[0]
        memberships = defaultdict(set)
        for scope in scopes:
            for item in vip.queue(scope=scope)['items']:
                if valid_email(item.get('email')) and item['status'] not in ('closed', 'returned'):
                    memberships[email_key(item['email'])].add(scope)
        ids = facts.exact_customers(memberships)
        result = {}
        for email, ident in ids.items():
            orders = facts.customer_orders(ident)
            customer = cohort(orders, facts.day, config, facts.covered, include_other=True).get(ident)
            if (not customer or email_key(customer['email']) != email
                    or (customer['tier'] not in ('high', 'ultra') and mid_band(Decimal(customer['amount_usd'])))):
                continue
            customer['sources'] = sorted(memberships[email])
            result[ident] = customer
        return result

    def search(self, query, source_rows=None):
        if not isinstance(query, str) or len(query) > 180:
            raise ValueError('maintenance_search')
        query = query.strip()
        with self.ledger.db() as db:
            rows = (json.loads(body) for (body,) in db.execute('SELECT body FROM maintenance_customers'))
            if source_rows is not None:
                rows = source_rows.values()
            selected = [row for row in rows if not query or query == row['customer_id']
                        or valid_email(query) and email_key(query) == email_key(row['email'])]
        return dict(items=selected[:20], total=len(selected))

    def zone_summary(self):
        at = self.clock().astimezone(SHANGHAI)
        week = at.date() - timedelta(days=at.weekday())
        with self.ledger.db() as db:
            states = dict(db.execute('SELECT state,count(*) FROM maintenance_entries GROUP BY state'))
            issued = dict(db.execute('SELECT state,count(*) FROM maintenance_entries WHERE dispatch_day>=? '
                                     'GROUP BY state', (week.isoformat(),)))
            manual = sum(not row['job_id'] or (json.loads(row['result'] or '{}')).get('identity_conflicts') is not None
                         for row in db.execute("SELECT job_id,result FROM maintenance_entries "
                                               "WHERE state IN ('unknown','pending_register')"))
            channels = defaultdict(set)
            for (body,) in db.execute('SELECT payload FROM vip_events WHERE at>=? AND case_id<>? ',
                                      (day_end(week - timedelta(days=1)).isoformat(), '')):
                event = json.loads(body)
                if event.get('maintenance_customer_id') and event.get('channel'):
                    channels[event['channel']].add(event['maintenance_customer_id'])
        try:
            outreach = self.recommendation_pool.view(self.facts(latest=True), at, None, export=True, refresh=False)
            pending = sum(not row['wait_for_coupon'] for row in outreach['items'])
        except REVIEW_READ_ERRORS:
            pending = None
        return dict(ready=states.get('ready', 0), pending=pending, manual=manual, week=week.isoformat(),
                    whatsapp_today=self.whatsapp_today(), dispatch=issued,
                    contacts={channel: len(channels[channel]) for channel in ('whatsapp', 'email', 'other')})

    def outreach_template_preview(self, data):
        from maintenance_outreach import STAGES, load_templates, render
        keys(data, 'tier stage channel coupon')
        if (data['tier'] not in ('high', 'ultra') or data['stage'] not in FOLLOW_UP
                or data['channel'] not in ('whatsapp', 'email') or data['coupon'] not in ('none', 'granted')):
            raise ValueError('maintenance_template_query')
        key = data['tier'], STAGES[data['stage']], data['channel'], data['coupon']
        template = load_templates(self.outreach.path).get(key)
        rules = self.ledger.rules()
        terms = next((coupon_terms(rule) for rule in rules if rule['enabled'] and rule.get('template') and
                      (rule['tier'], rule['stage']) == (data['tier'], data['stage'])), {})
        return dict(render(template, terms if data['coupon'] == 'granted' else {}), coupon=terms)

    def whatsapp_today(self):
        at = self.clock().astimezone(SHANGHAI)
        start = at.replace(hour=0, minute=0, second=0, microsecond=0)
        with self.ledger.db() as db:
            rows = db.execute('SELECT payload FROM vip_events WHERE at>=?',
                              (start.isoformat(),))
            customers = set()
            for (body,) in rows:
                event = json.loads(body)
                ident = event.get('maintenance_customer_id')
                if (ident and event.get('channel') == 'whatsapp'
                        and start <= coupon_time(event['contacted_at']) <= at):
                    customers.add(ident)
        return dict(count=len(customers), limit=WHATSAPP_DAILY_LIMIT)

    def _evidence(self, entry, facts, at, logs, orders):
        with self.ledger.db() as db:
            event = db.execute('SELECT * FROM maintenance_events WHERE id=?', (entry['event_id'],)).fetchone()
        if not event or event['status'] != 'active':
            raise LookupError('maintenance_event_not_available')
        customer = entry['customer_id']
        if facts.email_conflict(customer, entry['email']):
            raise PendingIdentity('email_conflict')
        event_at = coupon_time(event['event_at'])
        body = json.loads(event['body'])
        # Stock is selected from the completed observation day. Recheck any
        # payment since that snapshot, including before the stock event was written.
        payment_start = (coupon_time(body['payment_start']) if body.get('origin') in ('manual', 'mid')
                         else day_end(date.fromisoformat(body['observation_date'])) if body.get('origin') == 'stock'
                         else event_at)
        if not orders or not facts.covered(payment_start, facts.cutoff):
            raise LookupError('maintenance_order_coverage')
        if isinstance(logs, Exception):
            raise logs
        fc = [row for row in orders if str(row['gid']) == GID and not row.get('test_order')]
        valid = [row for row in fc if row['valid']]
        last = max(valid, key=lambda row: (payment(row), row['order_key']), default=None)
        start = event_at - timedelta(days=90)
        flagged = {row['order_key'] for row in fc if locally_flagged_order(row)}
        scope = [row for row in fc if row is last or row['order_key'] in flagged
                 or start <= payment(row) < event_at]
        exceptions = self.admin.exceptions(scope)
        flagged.update(row['order_key'] for row in exceptions)
        normal = [row for row in valid if row['order_key'] not in flagged]
        last_normal = max(normal, key=payment, default=None)
        payments = [dict(order_key=row['order_key'], paid_at=row['paid_at'])
                    for row in normal if payment_start <= payment(row) <= at]

        owner = facts.canonical_customer(customer)
        used = logs.for_customer(owner)
        # Automatic batches are already covered by the local ledger.
        used['matched'] = [row for row in used['matched'] if not str(
            (row.get('memberCoupon') or {}).get('grant_batch_no') or '').startswith('FCSM_')]
        uids = {member_id(row.get('uid')) for row in orders} - {None}
        relevant = [dict(uid=uid, customer_id=cid) for uid in uids for cid in facts.uid_customers[uid]]
        coupons = manual_evidence(relevant, owner, at, self.admin.grants, used)
        return dict(coupons=coupons, payments=payments, exceptions=exceptions, event_at=event_at,
                    last_normal_paid_at=last_normal['paid_at'] if last_normal else None)

    @staticmethod
    def _review_identity(entry, facts, orders):
        customer = entry['customer_id']
        orders = (row for row in orders
                  if row['valid'] and str(row['gid']) == GID)
        last = max(orders, key=lambda row: (payment(row), row['order_key']), default=None)
        if last is None:
            raise LookupError('maintenance_contact_evidence_missing')
        email = last.get('email')
        return dict(customer_id=customer, email=email, uid=last.get('uid'),
                    email_conflict=facts.email_conflict(customer, email), identity_link=facts.identity_evidence(customer))

    @staticmethod
    def _local_evidence(db, entry, at, evidence, current):
        customer = entry['customer_id']
        if evidence['payments']:
            contacts = []
        elif entry['rule_id'] == MANUAL_RULE:
            _, status, _, _, reason = case_binding(db, current, entering_stage=True)
            if status == 'pending_identity':
                raise PendingIdentity(reason)
            contacts = []
        elif entry['rule_body'].get('tier') == 'mid':
            case_id, status, exact, _, reason = case_binding(db, current, entering_stage=True)
            if status == 'pending_identity':
                raise PendingIdentity(reason)
            cases = [case_id] if case_id else exact
            contacts = [contact for case in cases for contact in case_contacts(db, case)]
        else:
            contacts = contact_evidence(db, current)
        approval = db.execute(
            "SELECT details FROM maintenance_transitions WHERE entry_id=? AND prior='needs_decision' "
            "AND next='ready' ORDER BY rowid DESC LIMIT 1", (entry['id'],)).fetchone()
        approved = json.loads(approval['details'])['evidence']['decision_evidence'] if approval else ()
        aliases = current['identity_link'].get('source_customer_ids', (customer,))
        return review_evidence(**evidence, automatic=active_customer(db, customer, at, aliases=aliases), contacts=contacts,
                               at=at, approved=approved)

    def review(self, entry, facts, at, logs):
        orders = facts.customer_orders(entry['customer_id'])
        initial = self._evidence(entry, facts, at, logs, orders)
        identity = self._review_identity(entry, facts, orders)
        with self.ledger.db() as db:
            result = self._local_evidence(db, entry, at, initial, identity)

        def recheck(db, row):
            if self.source.token() != facts.token:
                return None
            return self._local_evidence(db, row, self.clock(), initial, identity)['digest']

        return self.ledger.commit_review(entry['id'], result, recheck, self.clock())

    def prepare_recheck(self, row, when):
        facts = self.facts(latest=True)
        with self.ledger.db() as db:
            event = dispatch_event(db, row)
        config, version, _ = load_config(self.config_path)
        customer = row['customer_id']
        orders = facts.customer_orders(customer)
        rule = row['rule_body']
        mid = rule.get('tier') == 'mid'
        day = when.astimezone(SHANGHAI).date() if mid else facts.day
        covered = facts.covered_snapshot if mid else facts.covered
        current = cohort(orders, day, config, covered, include_mid=mid).get(customer)
        manual = row['rule_id'] == MANUAL_RULE
        reason = None
        evidence = None
        if not event_order_valid(facts, event, customer):
            reason = 'event_invalid'
        elif current is None or (Decimal(current['amount_usd']) < 500 if manual else current['tier'] != rule['tier']):
            reason = 'tier_changed'
        elif not valid_email(current['email']) or email_key(current['email']) != email_key(row['email']):
            reason = 'recipient_changed'
        elif facts.email_conflict(customer, current['email']):
            raise PendingIdentity('email_conflict')
        elif not manual and rule['customer_type'] is not None and current['customer_type'] != rule['customer_type']:
            reason = 'customer_type_changed'
        elif mid and (current['stage'] != rule['stage'] or current['last_order_key'] != event['last_order_key']):
            reason = 'stage_changed'
        elif not manual and RANK.get(current['stage'], -1) < RANK[rule['stage']]:
            reason = 'stage_changed'
        if reason is None or (not manual and reason in ('stage_changed', 'tier_changed', 'customer_type_changed')):
            evidence = self._evidence(row, facts, when, self.usage(facts, when, refresh=True), orders)
            if evidence['payments']:
                reason = None
        identity = self._review_identity(row, facts, orders) if reason is None else None
        country = None
        if mid and reason is None and not evidence['payments']:
            from maintenance_email import mail_countries

            address = email_key(current['email'])
            country = mail_countries(self.admin, [dict(email=address, body=canonical(current))])[address]
            # Same window as the mail check: a review deferred across midnight must still see yesterday's order.
            with self.ledger.db() as db:
                body = json.loads(db.execute('SELECT body FROM maintenance_events WHERE id=?',
                                             (row['event_id'],)).fetchone()['body'])
            since = coupon_time(body['payment_start']) if body.get('payment_start') else facts.cutoff
            if address in self.admin.reminder_orders({address}, since, self.clock()):
                reason = 'paid_after_event'

        def locked(db, fresh):
            if self.source.token() != facts.token or load_config(self.config_path)[1] != version:
                raise LookupError('maintenance_recheck_input_changed')
            latest_event = dispatch_event(db, fresh)
            if not event_order_valid(facts, latest_event, fresh['customer_id']):
                return 'event_invalid'
            if latest_event != event:
                raise LookupError('maintenance_recheck_input_changed')
            if reason:
                return reason
            checked_at = self.clock()
            result = self._local_evidence(db, fresh, checked_at, evidence, identity)
            record_dispatch_identity(db, fresh['id'], checked_at)
            if result['decision'] != 'pass':
                return result
            if mid and not self.mid.can_claim(db, fresh, self.clock(), day, country):
                return 'mid_mail_unavailable'
            return None
        return locked

    def update(self):
        at = self.clock()
        expiring = self.ledger.queue(('ready',), sql_filter='AND ready_at<=?', params=(stamp(at - timedelta(days=3)),))
        for entry in expiring:
            self.ledger.expire(entry['id'], at)
        try:
            facts = self.facts()
        except LookupError:
            return
        config, version, _ = load_config(self.config_path)
        revision = (facts.token, at.astimezone(SHANGHAI).date(), version, self._rule_generation)
        if self._advanced_revision == revision and not expiring and not self.ledger.review_queue(at, limit=1):
            return
        try:
            self._advanced_revision = revision if self.advance(facts, config) else None
        except ProjectionChanged as error:
            self._advanced_revision = None
            LOGGER.info('Maintenance update waiting for current projection: %s', worker_error(error))
            return
        reviewing = self.ledger.review_queue(at)
        if not reviewing:
            return
        latest_error = None
        try:
            latest = self.facts(latest=True)
        except REVIEW_READ_ERRORS as error:
            latest_error = error
        else:
            try:
                logs = self.usage(latest, at)
            except REVIEW_READ_ERRORS as error:
                logs = error
        failures = Counter()
        for entry in reviewing:
            try:
                if latest_error is not None:
                    raise latest_error
                if not self.review(entry, latest, at, logs):
                    raise LookupError('maintenance_review_input_changed')
            except PendingIdentity as error:
                self.ledger.defer_review_identity(entry['id'], self.clock(), str(error))
            except REVIEW_READ_ERRORS as error:
                detail = str(error)
                code = detail if re.fullmatch(r'maintenance_[a-z_]+', detail) else type(error).__name__
                self.ledger.fail_review(entry['id'], self.clock(), code)
                failures[worker_error(error) if isinstance(error, (sqlite3.OperationalError, ProjectionChanged))
                         else code] += 1
        if failures:
            LOGGER.warning('Maintenance review failures by cause: %s', dict(failures))

    def dispatch(self):
        for row in self.ledger.dispatch_queue(self.clock()):
            try:
                self.dispatcher.once(row['id'])
            except REVIEW_READ_ERRORS + (subprocess.SubprocessError,) as error:
                identity_reason = str(error) if isinstance(error, PendingIdentity) else None
                self.ledger.defer_dispatch(row['id'], self.clock(), identity_reason)
                LOGGER.warning('Maintenance dispatch %s deferred: %s', row['id'], worker_error(error))

    def config_view(self):
        config, version, source = load_config(self.config_path)
        return dict(version=version, source=source, stages=thresholds(GID, config),
                    tiers=config['tiers'].get(GID, {'high': 500, 'ultra': 1000}))

    def save_config(self, body):
        keys(body, 'expected_version stages high ultra')
        config, version, _ = load_config(self.config_path)
        if type(body['expected_version']) is not int or body['expected_version'] != version:
            raise ValueError('maintenance_config_version_conflict')
        candidate = dict(config, version=version + 1,
                         stages=dict(config['stages'], **{GID: body['stages']}),
                         tiers=dict(config['tiers'], **{GID: dict(high=body['high'], ultra=body['ultra'])}))
        try:
            write_config(self.config_path, candidate, version)
        except ConfigCommitUnknown:
            readback, current, _ = load_config(self.config_path)
            if current != candidate['version'] or readback != candidate:
                raise
        return self.config_view()

    def save_rule(self, actor, body):
        from maintenance_mid import TERMS, check_rule

        keys(body, 'id expected_version tier stage customer_type enabled priority daily_quota coupon_id alert owner')
        ident = strict_id(body['id'])
        if body['tier'] != 'mid' and ident in {term[0] for term in TERMS.values()}:
            raise ValueError('maintenance_mid_rule')
        if (ident == MANUAL_RULE or body['tier'] not in ('high', 'ultra', 'mid') or body['stage'] not in FOLLOW_UP
                or body['customer_type'] not in (None, 'new', 'old')
                or any(type(body[key]) is not bool for key in ('enabled', 'alert'))
                or any(type(body[key]) is not int for key in ('expected_version', 'priority', 'daily_quota'))
                or not 1 <= body['daily_quota'] <= 10000 or not 0 <= body['priority'] <= 10000):
            raise ValueError('maintenance_rule_fields')
        if body['owner'] is not None:
            account(body['owner'])
        coupon = body['coupon_id']
        if coupon is not None and (type(coupon) is not int or coupon < 1):
            raise ValueError('maintenance_coupon_id')
        template = None
        if coupon and body['enabled']:
            template = checked_template(self.bridge.detail(coupon), coupon, self.clock())
        if body['tier'] == 'mid':
            check_rule(body, template)
        stored = {field: body[field] for field in (
            'tier', 'stage', 'customer_type', 'enabled', 'priority', 'daily_quota', 'alert', 'owner', 'coupon_id')}
        saved = self.ledger.save_rule(ident, body['expected_version'], dict(stored, template=template), actor, self.clock())
        self._rule_generation += 1
        return saved

    @staticmethod
    def _approved_manual_rules(db):
        grouped = defaultdict(list)
        for raw in db.execute('SELECT * FROM maintenance_rules ORDER BY id'):
            rule = rule_view(raw)
            if rule['enabled'] and rule['coupon_id'] in APPROVED_MANUAL_COUPONS and rule['template']:
                grouped[rule['coupon_id']].append(rule)
        return {coupon: rules[0] for coupon, rules in grouped.items()
                if all(rule['template'] == rules[0]['template'] for rule in rules)}

    @staticmethod
    def _manual_request(db, actor, request_id):
        previous = db.execute('SELECT * FROM maintenance_changes WHERE request_id=?', (request_id,)).fetchone()
        if not previous:
            return None, None
        if previous['actor'] != actor:
            raise PermissionError('maintenance_manual_grant_actor')
        if previous['action'] != 'manual_grant':
            raise ValueError('maintenance_request_conflict')
        intent = json.loads(previous['after_json'])
        row = fetch_entry(db, intent['entry_id'])
        return row, intent

    def manual_grant_receipt(self, actor, request_id):
        with self.ledger.db() as db:
            row, _ = self._manual_request(db, actor, strict_id(request_id))
        if not row:
            return dict(status='missing')
        result = row['result'] or {}
        return dict(status='available', source='manual', id=row['id'], state=row['state'], batch=row['batch'],
                    request_id=request_id, actor=row['rule_body']['manual_actor'], job_id=row['job_id'],
                    reason=result.get('reason'), member_coupon_id=result.get('member_coupon_id'))

    def manual_grant(self, actor, body):
        account(actor)
        keys(body, 'customer_id coupon_id template_revision request_id')
        customer_id, request_id = strict_id(body['customer_id']), strict_id(body['request_id'])
        coupon, revision = body['coupon_id'], strict_id(body['template_revision'])
        if type(coupon) is not int or coupon not in APPROVED_MANUAL_COUPONS:
            raise ValueError('maintenance_manual_coupon_unapproved')
        with self.ledger.db(write=True) as db:
            existing, intent = self._manual_request(db, actor, request_id)
            if existing:
                if (customer_id, coupon, revision) != (existing['customer_id'], intent['coupon_id'], intent['revision']):
                    raise ValueError('maintenance_request_conflict')
                ident = existing['id']
            else:
                rule = self._approved_manual_rules(db).get(coupon)
                if rule is None or digest(rule['template']) != revision:
                    raise ValueError('maintenance_manual_coupon_changed')
                row = db.execute('SELECT body FROM maintenance_customers WHERE customer_id=?', (customer_id,)).fetchone()
                customer = json.loads(row['body']) if row else None
                if (not customer or Decimal(customer['amount_usd']) < 500 or customer.get('email_conflict')
                        or not valid_email(customer['email'])):
                    raise ValueError('maintenance_manual_customer_ineligible')
                at = self.clock()
                event_id = 'me_' + digest(['manual_grant', request_id])
                prior = db.execute(
                    "SELECT body FROM maintenance_events WHERE customer_id=? AND last_order_key=? AND status='active' "
                    'ORDER BY event_at DESC,id', (customer_id, customer['last_order_key']))
                start = day_end(date.fromisoformat(customer['observation_date']))
                for (raw,) in prior:
                    event = json.loads(raw)
                    if event.get('origin') != 'manual' and event['stage'] == customer['stage']:
                        start = (day_end(date.fromisoformat(event['observation_date'])) if event.get('origin') == 'stock'
                                 else coupon_time(event['event_at']))
                        break
                event = dict(customer, id=event_id, event_at=stamp(at), origin='manual', payment_start=stamp(start))
                db.execute("INSERT INTO maintenance_events VALUES(?,?,?,?,?,'active',0)",
                           (event_id, customer_id, customer['last_order_key'], stamp(at), canonical(event)))
                snapshot = dict(rule, id=MANUAL_RULE, approved_rule_id=rule['id'], manual_actor=actor,
                                tier=customer['tier'], stage=customer['stage'])
                ident = enqueue_entry(db, event_id, customer_id, customer['email'], snapshot, at, state=MANUAL_WAITING)
                intent = dict(entry_id=ident, coupon_id=coupon, revision=revision)
                db.execute('INSERT INTO maintenance_changes VALUES(?,?,?,?,?,?,?)',
                           (request_id, actor, 'manual_grant', customer_id, 'null', canonical(intent), stamp(at)))
        try:
            self.dispatcher.once(ident)
        except REVIEW_READ_ERRORS + (subprocess.SubprocessError,) as error:
            # The original request can resume a failed read. A durable claim never calls grant again.
            LOGGER.warning('Manual maintenance dispatch check failed: %s', worker_error(error))
        return self.manual_grant_receipt(actor, request_id)

    def group_view(self, offset=0, *, tier=None, stage=None, customer_type=None):
        group = (tier, stage, customer_type)
        filtered = group != (None, None, None)
        if filtered and (tier not in ('high', 'ultra') or stage not in (*RANK, 'unverified')
                         or customer_type not in ('new', 'old', 'unverified')):
            raise ValueError('maintenance_group')
        expected = self.clock().astimezone(SHANGHAI).date() - timedelta(days=1)
        page_size = 20
        with self.ledger.db() as db:
            db.execute('BEGIN')
            last = db.execute('SELECT * FROM maintenance_runs ORDER BY day DESC LIMIT 1').fetchone()
            rows = db.execute('''SELECT s.body,c.case_id,c.status,v.owner,o.tier
                                 FROM maintenance_customers s LEFT JOIN maintenance_cases c USING(customer_id)
                                 LEFT JOIN vip_cases v ON v.id=c.case_id LEFT JOIN maintenance_overrides o USING(customer_id)
                                 ORDER BY s.customer_id''')
            queue_counts = dict(db.execute(f"""SELECT state,count(*) FROM maintenance_entries e
                WHERE state NOT IN ('reviewing','held','needs_decision','ready')
                   OR rule_id NOT IN {MID_RULE_SQL} GROUP BY state""").fetchall())
            dispatched = db.execute(
                f'SELECT count(*) FROM maintenance_entries WHERE {DISPATCHED_PENDING}').fetchone()[0]
            sent = dict(issued=queue_counts.get('issued', 0), dispatched=dispatched,
                        total=queue_counts.get('issued', 0) + dispatched)
            counts, items, total = Counter(), [], 0
            for row in rows:
                customer = json.loads(row['body'])
                key = (row['tier'] or customer['tier'], customer['stage'], customer['customer_type'])
                counts[key] += 1
                if not (key == group if filtered else customer['stage'] in FOLLOW_UP):
                    continue
                total += 1
                if total <= offset or len(items) == page_size:
                    continue
                conflict = customer.get('email_conflict')
                items.append(dict(customer, case_id=None if conflict else row['case_id'],
                                  case_status='pending_identity' if conflict else row['status'],
                                  owner=None if conflict else row['owner'], override_tier=row['tier']))
            if items:
                ids = [row['customer_id'] for row in items]
                alerts = {tuple(event) for event in db.execute(
                    f"SELECT customer_id,last_order_key FROM maintenance_events WHERE customer_id IN ({marks(ids)}) "
                    "AND status='active' AND alert=1", ids)}
                for row in items:
                    row['alert'] = (row['customer_id'], row['last_order_key']) in alerts
        return dict(status='ready' if last and last['day'] == expected.isoformat() else 'waiting',
                    waiting_for=expected.isoformat(), last_run=dict(last) if last else None,
                    groups=[dict(tier=t, stage=s, customer_type=c, count=n) for (t, s, c), n in sorted(counts.items())],
                    queue_counts=queue_counts, sent=sent, items=items, total=total, offset=offset, page_size=page_size,
                    whatsapp_today=self.whatsapp_today(),
                    next_offset=offset+page_size if total > offset+page_size else None)

    def followup_customer(self, db, ident):
        row = db.execute('''SELECT v.body FROM maintenance_whatsapp_daily w
                             JOIN maintenance_entries e ON e.batch=w.batch AND e.customer_id=w.customer_id
                             JOIN maintenance_events v ON v.id=e.event_id WHERE w.customer_id=? AND w.day=?''',
                          (ident, self.clock().astimezone(SHANGHAI).date().isoformat())).fetchone()
        if row is None:
            return None
        snapshot = db.execute('SELECT body FROM maintenance_customers WHERE customer_id=?', (ident,)).fetchone()
        if snapshot is None:
            snapshot = next(with_customer_snapshots(db, ({'customer_id': ident, 'body': None},)), None)
        if snapshot is None:
            return row
        customer = json.loads(row['body'])
        current = json.loads(snapshot['body'])
        customer['identity_link'] = current.get('identity_link', {})
        customer['email_conflict'] = (bool(current.get('email_conflict'))
                                      or email_key(current['email']) != email_key(customer['email']))
        return {'body': canonical(customer)}

    def customer_view(self, ident, source_rows=None):
        strict_id(ident)
        with self.ledger.db() as db:
            row = db.execute('SELECT body FROM maintenance_customers WHERE customer_id=?', (ident,)).fetchone()
            followup = self.followup_customer(db, ident)
            row = row or followup
            if not row and (not source_rows or ident not in source_rows):
                raise LookupError('maintenance_customer_missing')
            customer = json.loads(row['body']) if row else source_rows[ident]
            case_id, status, exact, _, _ = case_binding(db, customer)
            owner = db.execute('SELECT owner FROM vip_cases WHERE id=?', (case_id,)).fetchone() if case_id else None
            link = dict(customer_id=ident, case_id=case_id, status=status, owner=owner['owner'] if owner else None)
            override = db.execute('SELECT tier FROM maintenance_overrides WHERE customer_id=?', (ident,)).fetchone()
            events = db.execute('SELECT id,event_at,status,alert,body FROM maintenance_events '
                                'WHERE customer_id=? ORDER BY event_at DESC LIMIT 100', (ident,))
            timeline = []
            for event in events:
                body = json.loads(event['body'])
                timeline.append(dict(id=event['id'], at=event['event_at'], stage=body['stage'],
                                     config_version=body['config_version'], status=event['status'],
                                     alert=bool(event['alert'])))
            contacts = events_for(db, case_id) if status == 'linked' else []
            manual = []
            if not customer.get('email_conflict') and valid_email(customer['email']) and Decimal(customer['amount_usd']) >= 500:
                manual = [dict(id=coupon, title=rule['template'].get('title'), coupon=coupon_terms(rule),
                               template_revision=digest(rule['template']))
                          for coupon, rule in sorted(self._approved_manual_rules(db).items())]
            return dict(customer=customer, case=link, matching_cases=exact if not case_id else [],
                        whatsapp_followup=bool(followup),
                        manual_coupons=manual,
                        display_tier=override['tier'] if override else None, timeline=timeline, contacts=contacts)

    def resolve_case(self, actor, body, source_rows=None):
        keys(body, 'customer_id case_id request_id')
        customer_id = strict_id(body['customer_id'])
        request_id = strict_id(body['request_id'])
        value = body['case_id']
        if value is not None:
            strict_id(value)
        with self.ledger.db(write=True) as db:
            prior = db.execute('SELECT * FROM maintenance_changes WHERE request_id=?', (request_id,)).fetchone()
            if prior:
                if prior['actor'] != actor or prior['action'] != 'case_link' or prior['subject'] != customer_id:
                    raise ValueError('maintenance_request_conflict')
                after = json.loads(prior['after_json'])
                if after['selected'] != value:
                    raise ValueError('maintenance_request_conflict')
                return {key: after[key] for key in ('selected', 'case_id')}
            row = db.execute('SELECT body FROM maintenance_customers WHERE customer_id=?', (customer_id,)).fetchone()
            followup = self.followup_customer(db, customer_id)
            row = row or followup
            sourced = source_rows and customer_id in source_rows
            if not row and not sourced:
                raise ValueError('maintenance_case_already_resolved')
            customer = json.loads(row['body']) if row else source_rows[customer_id]
            _, status, exact, conflicts, _ = case_binding(db, customer)
            if status != 'pending_identity' and not (status == 'unlinked' and (
                    Decimal(customer['amount_usd']) >= 500 or sourced or followup)):
                raise ValueError('maintenance_case_already_resolved')
            if customer.get('email_conflict'):
                raise ValueError('maintenance_email_identity_conflict')
            if not valid_email(customer['email']):
                raise ValueError('maintenance_case_email_required')
            if (value is None and exact) or (value is not None and value not in exact):
                raise ValueError('maintenance_case_email_mismatch')
            at = self.clock()
            ident = value or create_case(db, customer, at)
            # One stored owner per case. An existing alias owner retains its original link.
            linked = db.execute('SELECT customer_id FROM maintenance_cases WHERE case_id=?', (ident,)).fetchone()
            pending = [dict(link) for link in case_bindings(db, customer).values()
                       if link['customer_id'] != customer_id and link['status'] == 'pending_identity']
            store_case_link(db, customer_id, None if linked and linked['customer_id'] != customer_id else ident, 'linked')
            for link in pending:
                owner = link['customer_id']
                db.execute("UPDATE maintenance_cases SET status='linked',case_id=? WHERE customer_id=?",
                           (ident if link['case_id'] == ident else None, owner))
            after = {'selected': value, 'case_id': ident}
            resolution = dict(after, candidates=[exact if value else [ident], conflicts])
            if customer.get('identity_link'):
                resolution['identity_link'] = customer['identity_link']
            db.execute('INSERT INTO maintenance_changes VALUES(?,?,?,?,?,?,?)',
                       (request_id, actor, 'case_link', customer_id, canonical(pending) if pending else 'null',
                        canonical(resolution), stamp(at)))
            return after

    def dispatched_view(self, day):
        if not isinstance(day, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', day):
            raise ValueError('maintenance_dispatch_day')
        try:
            selected = date.fromisoformat(day)
        except ValueError:
            raise ValueError('maintenance_dispatch_day') from None
        if selected > self.clock().astimezone(SHANGHAI).date():
            raise ValueError('maintenance_dispatch_day')
        items = []
        for row in self.ledger.dispatched_on(day):
            rule = json.loads(row['rule_body'])
            template = rule.get('template') or {}
            dispatch_at = datetime.fromisoformat(row['dispatch_at']).astimezone(SHANGHAI)
            items.append(dict(id=row['id'], email=row['email'], state=row['state'],
                              dispatch_at=dispatch_at.isoformat(sep=' ', timespec='seconds'),
                              tier=rule.get('tier'), coupon_id=rule.get('coupon_id'), coupon_title=template.get('title'),
                              coupon=coupon_terms(rule), batch=row['batch'], job_id=row['job_id'],
                              source='manual' if rule.get('manual_actor') else 'rule'))
        return dict(day=day, items=items)

    def queue_view(self, view, offset=0, *, source=None):
        state_sets = {
            'review': ('reviewing', 'needs_decision', 'held'),
            'ready': ('ready',),
            'delivery': AWAITING + (MANUAL_WAITING, 'dispatching', 'issued', 'limited', 'rejected', 'unknown', 'pending_register',
                                    'manually_closed', 'recheck_failed', 'void', 'removed', 'expired', 'skipped'),
        }
        if source and view == 'delivery':
            condition = ' AND rule_id=?' if source == 'manual' else ' AND rule_id<>?'
            rows = self.ledger.queue(state_sets[view], limit=21, offset=offset, sql_filter=condition,
                                     params=(MANUAL_RULE,))
        elif view in ('review', 'ready'):
            rows = self.ledger.queue(state_sets[view], limit=21, offset=offset,
                                     sql_filter=f'AND rule_id NOT IN {MID_RULE_SQL}')
        else:
            rows = self.ledger.queue(state_sets[view], limit=21, offset=offset)
        items = []
        customer_ids = list({row['customer_id'] for row in rows[:20]})
        customers, identities, events = {}, {}, {}
        if customer_ids:
            with self.ledger.db() as db:
                entry_ids = [row['id'] for row in rows[:20]]
                identities = {row['entry_id']: row for row in db.execute(
                    'SELECT entry_id,identity_checked_at,identity_reason FROM maintenance_dispatch_checks '
                    f'WHERE identity_checked_at IS NOT NULL AND entry_id IN ({marks(entry_ids)})', entry_ids)}
                stored = db.execute(f'SELECT customer_id,body FROM maintenance_customers '
                                    f'WHERE customer_id IN ({marks(customer_ids)})', customer_ids)
                customers = {cid: json.loads(body) for cid, body in stored}
                if view == 'ready':
                    event_ids = list({row['event_id'] for row in rows[:20]})
                    stored = db.execute(f'SELECT id,body FROM maintenance_events '
                                        f'WHERE id IN ({marks(event_ids)})', event_ids)
                    events = {ident: json.loads(body) for ident, body in stored}
        for row in rows[:20]:
            reviews = self.ledger.reviews(row['id'])
            item = {key: value for key, value in row.items() if key != 'rule_body'}
            if view == 'delivery':
                item.update(source='manual' if row['rule_id'] == MANUAL_RULE else 'rule',
                            actor=row['rule_body'].get('manual_actor'))
            current_review = row['result'] or {}
            item['review'] = current_review if current_review.get('decision') else (reviews[-1] if reviews else None)
            item['display'] = self.ledger.queue_display(row, item['review'])
            customer = customers.get(row['customer_id'], {})
            if view == 'ready':
                event = events.get(row['event_id'], {})
                item.update(tier=event.get('tier'), stage=event.get('stage'),
                            amount_usd=customer.get('amount_usd'),
                            unknown_amount_orders=customer.get('unknown_amount_orders'),
                            coupon=coupon_terms(row['rule_body']))
            identity = identities.get(row['id'])
            review_check = row['result'] or {}
            if row['state'] == 'reviewing' and review_check.get('identity_reason'):
                item.update(identity_status='pending_identity', identity_reason=review_check['identity_reason'],
                            identity_checked_at=review_check['identity_checked_at'])
            elif identity and row['state'] in AWAITING:
                reason = identity['identity_reason']
                item.update(identity_status='pending_identity' if reason else 'verified',
                            identity_reason=reason, identity_checked_at=identity['identity_checked_at'])
            elif customer.get('email_conflict') and row['state'] in ('reviewing', 'ready', *AWAITING):
                item.update(identity_status='pending_identity', identity_reason='email_conflict')
            items.append(item)
        return dict(status='ready', items=items, next_offset=offset+20 if len(rows) > 20 else None)

    def decide_entries(self, actor, body):
        request_id = strict_id(body['request_id']) if 'request_id' in body else None
        keys(body, 'ids decision request_id' if request_id else 'ids decision')
        ids, decision = body['ids'], body['decision']
        if decision not in ('confirmed', 'removed'):
            raise ValueError('maintenance_decision')
        legacy_all = request_id is None and ids == 'all' and decision == 'confirmed'
        if not legacy_all and not (type(ids) is list and 1 <= len(ids) <= 100
                                   and len(set(map(strict_id, ids))) == len(ids)):
            raise ValueError('maintenance_decision_ids')
        intent = canonical([decision, sorted(ids)]) if request_id else None
        with self.ledger.db(write=True) as db:
            if request_id:
                prior = db.execute('SELECT * FROM maintenance_decisions WHERE request_id=?', (request_id,)).fetchone()
                if prior:
                    if (prior['actor'], prior['intent']) != (actor, intent):
                        raise ValueError('maintenance_request_conflict')
                    return json.loads(prior['receipt'])
            if legacy_all:
                rows = db.execute("SELECT * FROM maintenance_entries WHERE state='ready'").fetchall()
            else:
                rows = db.execute(f"SELECT * FROM maintenance_entries WHERE state='ready' AND id IN ({marks(ids)})",
                                  ids).fetchall()
            at = self.clock()
            details = {'request_id': request_id} if request_id else None
            changed = [row['id'] for row in rows if transition(db, row, decision, actor, at, details)]
            receipt = dict(changed=changed, skipped=0 if legacy_all else len(ids)-len(changed))
            if request_id:
                db.execute('INSERT INTO maintenance_decisions VALUES (?,?,?,?)',
                           (request_id, actor, intent, canonical(receipt)))
        return receipt

    def decision_receipt(self, actor, request_id):
        with self.ledger.db() as db:
            row = db.execute('SELECT receipt FROM maintenance_decisions WHERE request_id=? AND actor=?',
                             (strict_id(request_id), actor)).fetchone()
        return dict(status='available', receipt=json.loads(row['receipt'])) if row else dict(status='unknown')

    def decide_review(self, actor, body):
        account(actor)
        keys(body, 'id request_id decision review_digest reason')
        ident, request_id = strict_id(body['id']), strict_id(body['request_id'])
        decision, expected, reason = body['decision'], body['review_digest'], body['reason']
        if (decision not in ('ready', 'removed') or not isinstance(reason, str)
                or not 1 <= len(reason.strip()) <= 300 or not isinstance(expected, str)
                or not re.fullmatch(r'[0-9a-f]{64}', expected)):
            raise ValueError('maintenance_review_decision')
        action = 'review_decide'
        submitted = canonical(dict(decision=decision, reason=reason.strip()))
        with self.ledger.db(write=True) as db:
            prior = db.execute('SELECT * FROM maintenance_changes WHERE request_id=?', (request_id,)).fetchone()
            if prior:
                if (prior['actor'], prior['action'], prior['subject'], prior['before_json'], prior['after_json']) != (
                        actor, action, ident, canonical(expected), submitted):
                    raise ValueError('maintenance_request_conflict')
                return dict(changed=True, reused=True, request_id=request_id, state=decision)
            row = fetch_entry(db, ident)
            if not row or row['state'] != 'needs_decision' or row['result'].get('digest') != expected:
                raise ValueError('maintenance_review_conflict')
            result = row['result']
            details = dict(request_id=request_id, reason=reason.strip(), evidence=dict(
                digest=expected, reasons=result['reasons'], matches=result.get('matches', {}),
                decision_evidence=result.get('decision_evidence', [])))
            at = self.clock()
            if not transition(db, row, decision, actor, at, details,
                              ready_at=stamp(at) if decision == 'ready' else None, deferred_day=None):
                raise ValueError('maintenance_review_conflict')
            db.execute('INSERT INTO maintenance_changes VALUES(?,?,?,?,?,?,?)',
                       (request_id, actor, action, ident, canonical(expected), submitted, stamp(at)))
        return dict(changed=True, reused=False, request_id=request_id, state=decision)

    def modify(self, actor, action, body, source_rows=None):
        if not actor:
            raise PermissionError('maintenance_actor_required')
        account(actor)
        keys(body, 'request_id customer_id expected value')
        request_id, customer_id = strict_id(body['request_id']), strict_id(body['customer_id'])
        expected, value = body['expected'], body['value']
        with self.ledger.db(write=True) as db:
            prior = db.execute('SELECT * FROM maintenance_changes WHERE request_id=?', (request_id,)).fetchone()
            if prior:
                if (prior['actor'], prior['action'], prior['subject'], prior['before_json'], prior['after_json']) != (
                        actor, action, customer_id, canonical(expected), canonical(value)):
                    raise ValueError('maintenance_request_conflict')
                return dict(changed=True, reused=True, request_id=request_id)
            row = db.execute('SELECT body FROM maintenance_customers WHERE customer_id=?', (customer_id,)).fetchone()
            if not row and (not source_rows or customer_id not in source_rows):
                raise LookupError('maintenance_customer_missing')
            if action == 'owner':
                if value is not None:
                    account(value)
                customer = json.loads(row['body']) if row else source_rows[customer_id]
                case_id, status, _, _, _ = case_binding(db, customer)
                case = (db.execute('SELECT id,owner FROM vip_cases WHERE id=?', (case_id,)).fetchone()
                        if status == 'linked' else None)
                if not case or case['owner'] != expected:
                    raise ValueError('maintenance_owner_conflict')
                db.execute('UPDATE vip_cases SET owner=? WHERE id=? AND owner IS ?', (value, case['id'], expected))
            elif action == 'tier':
                if value not in (None, 'high', 'ultra'):
                    raise ValueError('maintenance_tier_invalid')
                prior_value = db.execute('SELECT tier FROM maintenance_overrides WHERE customer_id=?',
                                         (customer_id,)).fetchone()
                if (prior_value['tier'] if prior_value else None) != expected:
                    raise ValueError('maintenance_tier_conflict')
                if value is None:
                    db.execute('DELETE FROM maintenance_overrides WHERE customer_id=?', (customer_id,))
                elif prior_value:
                    db.execute('UPDATE maintenance_overrides SET tier=? WHERE customer_id=?', (value, customer_id))
                else:
                    db.execute('INSERT INTO maintenance_overrides VALUES(?,?)', (customer_id, value))
            else:
                raise ValueError('maintenance_action')
            db.execute('INSERT INTO maintenance_changes VALUES(?,?,?,?,?,?,?)',
                       (request_id, actor, action, customer_id, canonical(expected), canonical(value), stamp(self.clock())))
        return dict(changed=True, reused=False, request_id=request_id)

    def effect_view(self, days):
        if days not in (7, 30, 60):
            raise ValueError('maintenance_effect_window')
        with self.ledger.db() as db:
            result = db.execute('SELECT * FROM maintenance_outcomes WHERE days=?', (days,)).fetchone()
        return json.loads(result['body']) if result else dict(status='waiting', items=[], days=days)

    def contact_effect_view(self, days, filters):
        with self.ledger.db() as db:
            return read_contact_effects(db, days, filters)

    def email_funnel_view(self, days, filters, *, current_week=False):
        with self.ledger.db() as db:
            return read_email_funnel(db, days, filters, self.clock(), current_week=current_week)

    def _baselines(self, entries, facts, days):
        rules = {(e['rule_id'], e['rule_version'], e['config_version']): e for e in entries
                 if e['rule_id'] != MANUAL_RULE}
        result = defaultdict(lambda: {'events': 0, 'returned': 0})
        horizon = timedelta(days=days)
        for (rule_id, _, version), entry in rules.items():
            rule = entry['rule_body']
            if version == 0:
                config = json.loads((self.config_path.parent / 'history' / '0.json').read_text('utf-8')) if self.config_path.exists() else load_config(self.config_path)[0]
            else:
                config = load_config(self.config_path)[0]
                if config['version'] != version:
                    config = load_config(self.config_path.parent / 'history' / (str(version) + '.json'))[0]
            if config['version'] != version:
                continue
            enabled_at = coupon_time(rule['enabled_at']).astimezone(SHANGHAI)
            baseline_end = enabled_at - horizon
            gap = thresholds(GID, config)[RANK[rule['stage']]-1]
            for customer, orders in facts.customer_groups():
                candidate_days = set()
                for row in orders:
                    if row['valid'] and str(row['gid']) == GID:
                        day = payment(row).date() + timedelta(days=gap)
                        at = day_end(day)
                        if baseline_end - timedelta(days=60) < at <= baseline_end and at + horizon <= facts.cutoff:
                            candidate_days.add(day)
                for day in sorted(candidate_days):
                    previous = cohort(orders, day-timedelta(days=1), config, facts.covered).get(customer)
                    current = cohort(orders, day, config, facts.covered).get(customer)
                    event = new_event(previous, current) if current else None
                    at = day_end(day)
                    if not event or not matches_rule(rule, event) or not facts.covered(at, at+horizon):
                        continue
                    value = result[rule_id]
                    value['events'] += 1
                    value['returned'] += any(row['valid'] and str(row['gid']) == GID and
                                             at <= payment(row) < at+horizon for row in orders)
        for value in result.values():
            value['rate'] = value['returned']/value['events']
        return dict(result)

    def run_due_effects(self):
        now = self.clock().astimezone(SHANGHAI)
        if (now.hour, now.minute) < (5, 10):
            return
        day = now.date().isoformat()
        with self.ledger.db() as db:
            last = db.execute('SELECT runs,facts_token FROM maintenance_effect_schedule WHERE day=?', (day,)).fetchone()
        if last and (last['runs'] >= 2 or last['facts_token'] == canonical(self.source.token())):
            return
        facts = self.facts()
        self.update_effects(facts)
        with self.ledger.db(write=True) as db:
            db.execute('INSERT OR REPLACE INTO maintenance_effect_schedule VALUES(?,?,?)',
                       (day, last['runs'] + 1 if last else 1, canonical(facts.token)))

    def update_effects(self, facts=None):
        from maintenance_email import RECOVERY
        at = self.clock()
        if facts is None:
            facts = self.facts()
        with self.ledger.db() as db:
            entries = []
            rows = db.execute(f"""SELECT c.*,e.event_at,e.body FROM maintenance_entries c
                                 JOIN maintenance_events e ON c.event_id=e.id
                                 WHERE (e.status='active' OR c.dispatch_at IS NOT NULL)
                                   AND c.rule_id NOT IN {MID_RULE_SQL} AND c.rule_id<>?""", (RECOVERY,))
            for row in rows:
                entry = dict(row)
                entry['config_version'] = json.loads(entry.pop('body'))['config_version']
                entry['rule_body'] = json.loads(entry['rule_body'])
                entries.append(entry)
        start = min((coupon_time(row['event_at']) for row in entries if row['state'] == 'issued'), default=facts.cutoff)
        logs = []
        try:
            end = min(at, facts.cutoff)
            while start < end:
                next_stop = min(start + timedelta(days=7), end)
                logs.extend(self.admin.logs(start, next_stop))
                start = next_stop
        except (OSError, ValueError, KeyError, TypeError) as error:
            LOGGER.warning('Maintenance effect usage unavailable: %s', type(error).__name__)
            logs = None
        customers = {entry['customer_id'] for entry in entries}
        numbers = {row['order_no'] for row in logs or () if isinstance(row.get('order_no'), str) and row['order_no']}
        outcomes = []
        for days in (7, 30, 60):
            baseline = self._baselines(entries, facts, days)
            items = effects(entries, facts.effect_orders(customers, numbers), logs, days, facts.day, facts.covered, baseline)
            value = dict(status='ready' if logs is not None else 'partial', days=days, items=items,
                         observation_date=facts.day.isoformat(), season='FC27 赛季中',
                         season_note='赛季开启可能抬高同期回购率', baseline_days=60)
            outcomes.append((days, stamp(at), canonical(value)))
        with self.ledger.db(write=True) as db:
            for days, observed_at, body in outcomes:
                if db.execute('SELECT 1 FROM maintenance_outcomes WHERE days=?', (days,)).fetchone():
                    db.execute('UPDATE maintenance_outcomes SET observed_at=?,body=? WHERE days=?',
                               (observed_at, body, days))
                else:
                    db.execute('INSERT INTO maintenance_outcomes VALUES(?,?,?)', (days, observed_at, body))
        refresh_contact_effects(self, facts, at)
