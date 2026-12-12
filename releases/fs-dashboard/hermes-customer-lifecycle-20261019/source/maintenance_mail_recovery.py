"""One approved cohort of interrupted coupon notices, drained by the ordinary mail worker."""
from datetime import datetime, timedelta
import json
import logging
from subprocess import SubprocessError

from maintenance_email import (RECOVERY, campaign_mail_history, coupon_expiry, quiet_hours,
                               selected_message)
from maintenance_dispatch import checked_template
from maintenance_ledger import (SHANGHAI, active_customer, batch_for, enqueue_entry, fetch_entry,
                               stamp, transition, with_customer_snapshots)
from maintenance_outreach import COUNTRIES
from maintenance_review import coupon_time, digest, email_key, valid_email


# Aggregate commitment to the 32 approved original grants, excluding the blocked mailbox.
APPROVED = 'a8c17e733d67faa28be1adb577258a4825483225223994ae246ee63a68719e29'
LAST_CAMPAIGN_END = datetime(2026, 12, 11, 10, 50, tzinfo=SHANGHAI)
LOG = logging.getLogger(__name__)


def countries(maintenance, rows, now):
    facts = maintenance.facts()
    addresses = {r['customer_id']: email_key(r['email']) for r in rows}
    orders = facts.campaign_orders(set(addresses), now - timedelta(days=120), now)
    return {r['customer_id']: r['country'] for r in sorted(orders, key=lambda r: r['paid_at'])
            if r.get('country') and email_key(r['email']) == addresses[r['customer_id']]}


def identity(row):
    return [row['batch'], row['customer_id'], email_key(row['email']), row['dispatch_at'],
            json.loads(row['rule_body'])['template']]


def enqueue(mail):
    """Explicit operator action. No customer data is supplied by the caller."""
    m = mail.maintenance
    now = m.clock()
    measured = mail.outbox.state(now)
    if not measured['available']:
        raise ValueError('recovery_channel_unavailable')
    with m.ledger.db() as db:
        rows = [dict(r) for r in db.execute("""
            SELECT e.* FROM maintenance_entries e
            WHERE dispatch_day BETWEEN '2026-11-30' AND '2026-12-05'
              AND state IN ('issued','pending_register')
              AND EXISTS (SELECT 1 FROM maintenance_transitions t WHERE t.entry_id=e.id AND t.next='confirmed')
        """) if email_key(r['email']) not in measured['suppressed']]
    if digest(sorted(map(identity, rows))) != APPROVED:
        raise ValueError('recovery_approval_changed')
    zones = countries(m, rows, now)
    campaigns = campaign_mail_history(m.ledger, now)
    with m.ledger.db(write=True) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS maintenance_recovery_20261212 (
            batch TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, country TEXT NOT NULL, due REAL NOT NULL,
            done INTEGER NOT NULL DEFAULT 0)""")
        for row in rows:
            country = zones.get(row['customer_id'])
            if country not in COUNTRIES:
                raise ValueError('recovery_country_unknown')
            due = now
            if any(t >= LAST_CAMPAIGN_END.replace(hour=0, minute=0).timestamp()
                   for t in campaigns[email_key(row['email'])]):
                due = max(due, LAST_CAMPAIGN_END + timedelta(hours=72))
            db.execute('INSERT OR IGNORE INTO maintenance_recovery_20261212(batch,fingerprint,country,due) VALUES(?,?,?,?)',
                       (row['batch'], digest(identity(row)), country, due.timestamp()))
    return len(rows)


def queue(ledger):
    with ledger.db() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='maintenance_recovery_20261212'").fetchone():
            return []
        rows = db.execute("""
            SELECT e.*,q.country,q.due,q.fingerprint,c.body,v.body AS event_body,r.id AS replacement,r.batch AS new_batch
            FROM maintenance_recovery_20261212 q JOIN maintenance_entries e USING(batch)
            LEFT JOIN maintenance_customers c ON c.customer_id=e.customer_id
            JOIN maintenance_events v ON v.id=e.event_id
            LEFT JOIN maintenance_entries r ON r.customer_id=e.customer_id AND r.event_id=e.event_id AND r.rule_id=?
            WHERE q.done=0 ORDER BY q.due,e.dispatch_at""", (RECOVERY,))
        return list(with_customer_snapshots(db, rows))


def pending_batches(ledger):
    return {b for r in queue(ledger) for b in (r['batch'], r['new_batch']) if b}


def ready(mail, row, config):
    m = mail.maintenance
    now = m.clock()
    address = email_key(row['email'])
    customer = json.loads(row['body'])
    if (now.timestamp() < row['due'] or quiet_hours(now, row['country'])
            or row['fingerprint'] != digest(identity(row)) or not valid_email(address)
            or customer.get('email_conflict') or email_key(customer.get('email')) != address
            or mail.config()['revision'] != config['revision']):
        return False
    measured = mail.outbox.state(now)
    if (mail._trip_if_needed(config, measured) or address in measured['suppressed']
            or row['batch'] in measured['sent'] or row['new_batch'] in measured['sent']):
        return False
    history = campaign_mail_history(m.ledger, now, address)
    return not mail._delay_reason(address, {address: row['country']}, measured, history, now)


def replace_expired(mail, row, terms, config):
    m = mail.maintenance
    template = checked_template(m.bridge.detail(terms['id']), terms['id'], m.clock())
    if template != terms or not ready(mail, row, config):
        return
    facts = m.facts(latest=True)
    customer = row['customer_id']
    if facts.email_conflict(customer, row['email']):
        return
    aliases = facts.identity_ids(customer)
    with m.ledger.db(write=True) as db:
        m._require_projection(facts)
        now = m.clock()
        original = fetch_entry(db, row['id'])
        if (not original or original['state'] != row['state'] or original['batch'] != row['batch']
                or original['email'] != row['email'] or original['rule_body']['template'] != terms
                or quiet_hours(now, row['country'])
                or any(r['id'] != row['id'] for r in active_customer(db, customer, now, aliases=aliases))):
            return
        rule = dict(original['rule_body'], id=RECOVERY, version=1, manual_actor=RECOVERY)
        ident = enqueue_entry(db, row['event_id'], row['customer_id'], row['email'], rule, now, state='confirmed')
        batch = batch_for(row['customer_id'], RECOVERY, row['event_id'])
        if not transition(db, fetch_entry(db, ident), 'dispatching', RECOVERY, now,
                          dispatch_at=stamp(now), dispatch_day=now.astimezone(SHANGHAI).date().isoformat(), batch=batch):
            return
        claimed = fetch_entry(db, ident)
    m.dispatcher.submit(claimed)


def process(mail, original, config):
    m = mail.maintenance
    event = json.loads(original['event_body'])
    terms = json.loads(original['rule_body'])['template']
    row = m.ledger.entry(original['replacement']) if original['replacement'] else original
    if (row['email'] != original['email'] or row['customer_id'] != original['customer_id']
            or row['batch'] != (original['new_batch'] or original['batch'])):
        return
    state = row['state']
    if state == 'pending_register' and row['job_id']:
        status = m.admin.reminder_registration(row)
        if status == 'confirmed':
            state = 'issued'
        elif status != 'pending_register':
            return
    elif state != 'issued':
        return
    expiry = (m.admin.reminder_expiries({row['batch']}).get(row['batch']) if state == 'issued'
              else coupon_expiry(terms, row['dispatch_at']))
    if not expiry:
        return
    used = mail._redeemed_batches(coupon_time(row['dispatch_at']), m.clock())
    if used is None or row['batch'] in used:
        return
    if expiry <= m.clock():
        if not original['replacement']:
            replace_expired(mail, original, terms, config)
        return
    message = selected_message(event['tier'], event['stage'], state, terms, row['dispatch_at'],
                               now=m.clock(), expires_at=expiry, customer_id=row['customer_id'], email=row['email'])
    if not ready(mail, original, config):
        return
    fresh = m.ledger.entry(row['id'])
    now = m.clock()
    if (fresh and all(fresh[k] == row[k] for k in ('batch', 'email', 'state', 'dispatch_at'))
            and expiry > now and not quiet_hours(now, original['country'])):
        mail.outbox.send(row, message, now, recovery=True)


def run(mail):
    config = mail.config()
    if not config['enabled']:
        return
    ledger = mail.maintenance.ledger
    rows = queue(ledger)
    if not rows:
        return
    sent = mail.outbox.state(mail.maintenance.clock())['sent']
    for row in rows:
        try:
            if row['batch'] in sent or row['new_batch'] in sent:
                with ledger.db(write=True) as db:
                    db.execute("UPDATE maintenance_recovery_20261212 SET done=1 WHERE batch=?", (row['batch'],))
            elif ready(mail, row, config):
                process(mail, row, config)
        except (OSError, LookupError, ValueError, TypeError, SubprocessError) as error:
            LOG.warning('Maintenance recovery deferred: %s', type(error).__name__)
