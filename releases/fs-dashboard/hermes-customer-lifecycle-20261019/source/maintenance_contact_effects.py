"""Aggregate recorded contacts using the private maintenance and order ledgers."""
from collections import Counter, defaultdict
from datetime import date, timedelta, timezone
from decimal import Decimal
import hashlib
import json

from customer_segments import SHANGHAI, is_repeat, load_config
from maintenance_email import AUTO_MODES, MODE, coupon_receipts_available, read_coupon_activity
from maintenance_ledger import DISPATCHED_PENDING, marks
from maintenance_mid_effects import add_order, available_costs, dollars, gross, numeric
from maintenance_review import CouponIndex, canonical, coupon_time, digest, email_key
from maintenance_stages import FOLLOW_UP, GID, day_end, latest_fc_order_keys, payment


WINDOWS = (7, 14, 30)
CHANNELS = ('whatsapp', 'email', 'email_auto', 'email_history', 'other')
SNAPSHOT_FIELDS = ('last_order_key', 'tier', 'stage', 'config_version', 'observation_date')


def contact_snapshot(db, customer_id):
    row = db.execute('SELECT body FROM maintenance_customers WHERE customer_id=?', (customer_id,)).fetchone()
    if row:
        customer = json.loads(row['body'])
        return {key: customer[key] for key in SNAPSHOT_FIELDS}
    return None


def contacts(db):
    result = []
    for request_id, body in db.execute("SELECT request_id,payload FROM vip_events WHERE case_id<>''"):
        event = json.loads(body)
        if event.get('event') == 'contacted' and event.get('maintenance_customer_id'):
            result.append(dict(id=request_id, customer=event['maintenance_customer_id'],
                               channel=event.get('channel', 'other'), snapshot=event.get('contact_snapshot'),
                               at=coupon_time(event['contacted_at'])))
    return result


def historical_mail(db):
    """Confirmed manual mail cohort. Dispatch is the time proxy, never a provider receipt."""
    rows = db.execute(f"""SELECT e.batch,e.customer_id,e.dispatch_at,v.body
                          FROM maintenance_entries e JOIN maintenance_events v ON v.id=e.event_id
                          WHERE e.dispatch_day BETWEEN '2026-11-30' AND '2026-12-05'
                            AND length(e.batch)>0 AND length(e.dispatch_at)>0
                            AND (e.state='issued' OR ({DISPATCHED_PENDING}))
                            AND EXISTS (SELECT 1 FROM maintenance_transitions t
                                        WHERE t.entry_id=e.id AND t.next='confirmed')""")
    result = []
    for batch, customer, at, body in rows:
        event = json.loads(body)
        if event.get('tier') in ('high', 'ultra'):
            result.append(dict(id='email_history:' + batch, customer=customer, channel='email_history',
                               at=coupon_time(at), snapshot={k: event[k] for k in SNAPSHOT_FIELDS}
                               if all(k in event for k in SNAPSHOT_FIELDS) else None))
    return result


def _batch_rows(db, query, sends):
    batches = list(sends)
    for offset in range(0, len(batches), 500):
        chunk = batches[offset:offset + 500]
        yield from db.execute(query.format(batches=marks(chunk)), chunk)


def automatic_contacts(db, sends, *, include_mid=False):
    by_batch = defaultdict(list)
    for ident, send in sends.items():
        by_batch[send.get('batch', ident)].append((ident, send))
    query = """SELECT e.batch,e.customer_id,e.email,v.body,
                      EXISTS (SELECT 1 FROM maintenance_mid_enrollments m WHERE m.entry_id=e.id) AS enrolled_mid
               FROM maintenance_entries e JOIN maintenance_events v ON v.id=e.event_id
               WHERE e.batch IN ({batches})"""
    if not include_mid:
        query += ' AND NOT enrolled_mid'
    rows = _batch_rows(db, query, by_batch)
    result = []
    for batch, customer, email, body, enrolled_mid in rows:
        snapshot = json.loads(body)
        for ident, send in by_batch[batch]:
            if email_key(email) == email_key(send['recipient']):
                result.append(dict(id=ident, batch=batch, mode=send.get('mode', MODE),
                                   customer=customer, channel='email_auto', at=send['at'],
                                   is_mid=bool(enrolled_mid or snapshot.get('tier') == 'mid'),
                                   snapshot={key: snapshot[key] for key in SNAPSHOT_FIELDS}
                                   if all(key in snapshot for key in SNAPSHOT_FIELDS) else None))
    return result


def effect_mail(db, sends, *, include_mid=False):
    # The Dec 7 recovery used a distinct deterministic request ID for three
    # rejected notices. Keep the accepted send's time and the original coupon.
    linked = dict(sends)
    for batch, at in db.execute("""SELECT batch,dispatch_at FROM maintenance_entries
                                   WHERE dispatch_day='2026-12-07' AND batch IS NOT NULL"""):
        retry = 'FCSM_' + hashlib.md5(('retry-20261207:' + batch).encode(), usedforsecurity=False).hexdigest().upper()
        send = sends.get(retry)
        if (send and send.get('mode', MODE) == MODE and batch not in sends and at
                and send['at'] >= coupon_time(at) and send['at'].astimezone(SHANGHAI).date() == date(2026, 12, 7)):
            linked[retry] = dict(send, batch=batch)
    return automatic_contacts(db, linked, include_mid=include_mid)


def index_contacts(events, config, facts, orders):
    snapshots = {}
    indexed = []
    for event in events:
        at, customer = event['at'], event['customer']
        day = at.astimezone(SHANGHAI).date()
        snapshot = event['snapshot']
        if snapshot and day_end(date.fromisoformat(snapshot['observation_date'])) > at:
            snapshot = None
        if not snapshot:
            # Earlier feedback did not store its cohort. Historical matches are
            # unavailable when the original config or as-of order coverage is missing.
            observation = day - timedelta(days=1)
            key = observation, config['version']
            if key not in snapshots:
                snapshots[key] = facts.stage_cohort(observation, config) if config['version'] == 0 else {}
            snapshot = snapshots[key].get(customer)
            if snapshot and snapshot['stage'] not in FOLLOW_UP:
                snapshot = None
        snapshot = snapshot or {}
        # The snapshot identifies the cohort. The last purchase at contact time identifies the cycle.
        last_order = latest_fc_order_keys(row for row in orders[customer]
                                          if str(row['gid']) == GID and payment(row) <= at).get(customer)
        cycle = customer, last_order or ('unknown', day)
        indexed.append(dict(event, snapshot=snapshot, cycle=cycle, week=week_of(at),
                            tier=snapshot.get('tier', 'unverified')))
    first, next_whatsapp, mail = {}, {}, {}
    touches = defaultdict(list)
    for event in reversed(indexed):
        cycle, channel = event['cycle'], event['channel']
        first[cycle, channel] = event
        touches[cycle].append({key: event.get(key) for key in ('channel', 'mode', 'tier', 'week')})
        if channel == 'whatsapp':
            next_whatsapp[cycle] = event['at']
        if channel == 'email_auto':
            following = next_whatsapp.get(cycle)
            mail[event['id']] = dict(event, whatsapp_after=following if following and following > event['at'] else None)
    for event in first.values():
        event['cycle_first'] = touches[event['cycle']][-1]['channel'] == event['channel']
    return sorted(first.values(), key=lambda event: (event['at'], event['id'])), mail, touches


def week_of(at):
    day = at.astimezone(SHANGHAI).date()
    return (day - timedelta(days=day.weekday())).isoformat()


def selected_cohort(tier, week, filters):
    return (filters.get('tier', tier) == tier
            and filters.get('start_week', week) <= week <= filters.get('end_week', week))


def overall_effect(first, indexed, through, facts, costs, overrides):
    totals = Counter()
    for customer, at in first.items():
        if at >= through:
            totals['awaiting'] += 1
            continue
        if not facts.covered(at, through):
            totals['incomplete'] += 1
        orders = returns(indexed[customer], at, through, False)
        totals['returned'] += bool(orders)
        for order in orders.values():
            add_order(totals, numeric(order.get('amount_usd')), gross(order, costs, overrides))
    return dict(people=len(first), returned=totals['returned'], orders=totals['orders'],
                awaiting=totals['awaiting'], incomplete=totals['incomplete'],
                paid_usd=None if totals['missing_revenue_orders'] else dollars(Decimal(totals['revenue'])),
                gross_usd=None if totals['orders'] and totals['orders'] == totals['missing_cost_orders']
                else dollars(Decimal(totals['profit'])), missing_cost_orders=totals['missing_cost_orders'])


def refresh_contact_effects(maintenance, facts, now):
    activity = read_coupon_activity(engagement=True, include_reminders=True)
    if activity is None:
        return
    sends = activity['sends']
    with maintenance.ledger.db() as db:
        all_mail = effect_mail(db, sends, include_mid=True)
        automatic = [row for row in all_mail if not row['is_mid']]
        raw = contacts(db) + historical_mail(db) + automatic
        raw.sort(key=lambda event: (event['at'], event['id']))
        grants = db.execute(f"""SELECT customer_id,batch,state,dispatch_at FROM maintenance_entries
                                WHERE length(batch)>0 AND length(dispatch_at)>0
                                  AND (state='issued' OR ({DISPATCHED_PENDING})) ORDER BY batch""").fetchall()
        control = {r[0] for r in db.execute("SELECT customer_id FROM maintenance_mid_enrollments WHERE arm='control'")}
        previous = db.execute('SELECT body FROM maintenance_contact_outcomes WHERE days=7').fetchone()
    receipts = {row['id']: dict(at=row['at'].isoformat(), events={
        kind: occurred.isoformat() for kind, occurred in sends[row['id']]['events'].items()}) for row in automatic}
    first = {event['customer']: event['at'] for event in reversed(raw) if event['customer'] not in control}
    for event in all_mail:
        cid, at = event['customer'], event['at']
        if cid not in control:
            first[cid] = min(at, first.get(cid, at))
    for grant in grants:
        cid, at = grant['customer_id'], coupon_time(grant['dispatch_at'])
        if cid not in control:
            first[cid] = min(at, first.get(cid, at))
    costs, overrides, cost_source = available_costs() if first else ({}, {}, None)
    cost_revision = digest([cost_source, overrides, {key: row.get('costCny') for key, row in costs.items()}])
    fingerprint = digest(['contact_effect_overall_v1', cost_revision, list(facts.token), now.astimezone(SHANGHAI).date().isoformat(),
                          sorted((key, at.isoformat()) for key, at in first.items()),
                          [event['id'] for event in raw], [list(row) for row in grants], receipts])
    if previous and json.loads(previous['body']).get('fingerprint') == fingerprint:
        return
    start = min((event['at'] for event in raw), default=facts.cutoff) - timedelta(seconds=1)
    end = min(now, facts.cutoff)
    logs = []
    try:
        while start < end:
            stop = min(start + timedelta(days=7), end)
            logs.extend(maintenance.admin.logs(start, stop))
            start = stop
    except (OSError, ValueError, TypeError, KeyError):
        logs = None
    numbers = {str(log['order_no']) for log in logs or () if log.get('order_no')}
    orders = list(facts.effect_orders(set(first) | {event['customer'] for event in raw}, numbers))
    indexed = defaultdict(list)
    for order in orders:
        if order['valid'] and order.get('customer_id'):
            indexed[order['customer_id']].append(order)
    config = load_config(maintenance.config_path)[0]
    overall = overall_effect(first, indexed, end, facts, costs, overrides)
    events, mail, touches = index_contacts(raw, config, facts, indexed)
    owner_index = CouponIndex(orders, logs, facts.uid_customers if logs else {}) if logs is not None else None
    matches = defaultdict(list)
    for grant in grants:
        matches[grant['customer_id']].append(grant)
    recorded = defaultdict(list)
    for event in raw:
        recorded[event['customer']].append(event['at'])
    cohorts = {}
    context = (facts, now, indexed, owner_index, matches, recorded, cohorts, config,
               maintenance.config_path, costs, overrides)
    realized = contact_samples(events, None, *context)
    stored = []
    for days in WINDOWS:
        samples = contact_samples(events, days, *context)
        for sample, current, event in zip(samples, realized, reversed(events)):
            sample['realized'] = current
            sample['touches'] = touches[event['cycle']]
        email = {}
        for batch, event in mail.items():
            at = event['at']
            end = at + timedelta(days=days)
            # For this week's snapshot, evaluate the part covered by the published order source.
            through = min(end, now, facts.cutoff)
            paid = None
            if at < through and facts.covered(at, through):
                paid = contact_coupon(event, through, owner_index, indexed, matches)[2]
            email[batch] = dict(customer=event['customer'], tier=event['tier'], week=event['week'],
                                batch=event['batch'], mode=event['mode'],
                                mature=end <= now, paid=paid if through == end else None, paid_to_date=paid,
                                whatsapp_followup=bool(event['whatsapp_after'] and event['whatsapp_after'] < end),
                                **receipts[batch])
        value = dict(days=days, samples=samples, overall=overall, updated_at=now.astimezone(timezone.utc).isoformat(),
                     observation_date=facts.day.isoformat(), revision=list(facts.token),
                     orders_through=min(now, facts.cutoff).isoformat(), cost_generated_at=cost_source,
                     email=email, coupon_paid_through=facts.cutoff.astimezone(timezone.utc).isoformat(),
                     email_receipts_as_of=now.astimezone(timezone.utc).isoformat(),
                     fingerprint=fingerprint if logs is not None and (not first or cost_source) else None)
        stored.append((days, canonical(value)))
    with maintenance.ledger.db(write=True) as db:
        db.executemany('INSERT OR REPLACE INTO maintenance_contact_outcomes VALUES(?,?)', stored)


def baseline(event, end, facts, recorded, cohorts, config, config_path, indexed, costs, overrides, mature_only):
    snap = event['snapshot']
    if snap['stage'] not in FOLLOW_UP:
        return None
    day = date.fromisoformat(snap['observation_date'])
    key = day, snap['config_version']
    if key not in cohorts:
        try:
            if key[1] == config['version']:
                selected = config
            else:
                history = config_path.parent / 'history' / f'{key[1]}.json'
                selected = json.loads(history.read_text('utf-8')) if key[1] == 0 else load_config(history)[0]
            cohorts[key] = facts.stage_cohort(day, selected) if selected['version'] == key[1] else None
        except (OSError, ValueError, KeyError):
            cohorts[key] = None
    if cohorts[key] is None:
        return None
    candidates = []
    for customer, row in cohorts[key].items():
        if (row['tier'], row['stage']) != (snap['tier'], snap['stage']) or row.get('email_conflict'):
            continue
        if facts.email_conflict(customer, row.get('email')) or any(at < end for at in recorded[customer]):
            continue
        candidates.append(customer)
    # Read each reference customer's history once across contacts and windows.
    unseen = set(candidates).difference(indexed)
    if unseen:
        indexed.update({customer: [] for customer in unseen})
        for order in facts.effect_orders(unseen, set()):
            indexed[order['customer_id']].append(order)
    result = {}
    for customer in candidates:
        paid = returns(indexed[customer], event['at'], end, mature_only)
        values = [gross(order, costs, overrides) for order in paid.values()]
        # False denotes no return. A paid order with unknown cost is still a return.
        result[customer] = (None if None in values else str(sum(values))) if paid else False
    return result


def returns(orders, at, end, mature_only):
    paid = [row for row in orders if row['valid'] and not row.get('test_order')]
    first = min((payment(row) for row in paid), default=None)
    return {row['order_key']: row for row in paid if str(row['gid']) == GID
            and at <= payment(row) < end and (not mature_only or is_repeat(first, payment(row)))}


def coupon_outcome(customer, at, end, owner_index, grants, paid_order_numbers):
    batches = {row['batch'] for row in grants if row['state'] in ('issued', 'pending_register')
               and coupon_time(row['dispatch_at']) < end}
    if not batches:
        return False, False, False
    if owner_index is None or any((log.get('memberCoupon') or {}).get('grant_batch_no') in batches
                                  and at <= coupon_time(log.get('use_time')) < end
                                  for log in owner_index.unattributed):
        return None, None, None
    uses = [log for log in owner_index.matched.get(customer, ())
            if (log.get('memberCoupon') or {}).get('grant_batch_no') in batches
            and at <= coupon_time(log.get('use_time')) < end]
    return True, bool(uses), any(str(log.get('order_no')) in paid_order_numbers for log in uses)


def contact_samples(events, days, facts, now, orders, owner_index, grants, recorded, cohorts, config,
                    path, costs, overrides):
    samples = []
    attributed = defaultdict(set)
    for event in reversed(events):
        customer, at = event['customer'], event['at']
        end = at + timedelta(days=days) if days else min(facts.cutoff, now)
        row = {key: event[key] for key in ('customer', 'tier', 'channel', 'week', 'cycle_first')}
        covered = at < end and facts.covered(at, end)
        row['status'] = ('observing' if end > now else 'missing'
                         if not event['snapshot'] or not covered else 'ready')
        if row['status'] == 'ready' or (not days and at < end):
            paid = returns(orders[customer], at, end, bool(days))
            seen = attributed[event['channel']]
            unique = [order for key, order in paid.items() if key not in seen]
            seen.update(paid)
            values = [numeric(order.get('amount_usd')) for order in unique]
            profits = [gross(order, costs, overrides) for order in unique]
            eligible, used, used_paid = contact_coupon(event, end, owner_index, orders, grants)
            reference = baseline(event, end, facts, recorded, cohorts, config, path, orders,
                                 costs, overrides, bool(days)) if event['snapshot'] and covered else None
            row.update(returned=bool(paid), amount=str(sum(v for v in values if v is not None)),
                       gross=str(sum(v for v in profits if v is not None)), orders=len(unique),
                       missing_cost=profits.count(None), unknown_amount=values.count(None),
                       coupon=eligible, used=used, used_paid=used_paid, baseline=reference)
        samples.append(row)
    return samples


def contact_coupon(event, end, owner_index, orders, grants):
    customer, at = event['customer'], event['at']
    automatic = event['channel'] == 'email_auto'
    matching = grants[customer]
    if automatic:
        matching = [grant for grant in matching if grant['batch'] == event['batch']]
    paid = {str(order.get('order_no')) for order in orders[customer]
            if at <= payment(order) < end and (not automatic or str(order['gid']) == GID)}
    return coupon_outcome(customer, at, end, owner_index, matching, paid)


def summarize(samples, *, mature_only):
    mature_count = len({row['customer'] for row in samples if row['status'] == 'ready'})
    observed = samples if mature_only else [row.get('realized', row) for row in samples]
    counted = [row for row in observed if 'returned' in row]
    customers = {row['customer'] for row in counted}
    returned = {row['customer'] for row in counted if row['returned']}
    coupons = {row['customer'] for row in counted if row['coupon']}
    used = {row['customer'] for row in counted if row['used']}
    paid = {row['customer'] for row in counted if row['used_paid']}
    comparison = {}
    for row in counted:
        # Samples are newest first, so each reference customer uses the oldest
        # matching anchor in the selected period.
        comparison.update(row['baseline'] or {})
    unknown = sum(row['unknown_amount'] for row in counted)
    missing_coupons = len({row['customer'] for row in counted if row['coupon'] is None})
    missing_cost = sum(row.get('missing_cost', 0) for row in counted)
    orders = sum(row.get('orders', 0) for row in counted)
    profit = sum((Decimal(row['gross']) for row in counted if 'gross' in row), Decimal())
    known = counted and all('gross' in row for row in counted)
    reference_returns = [value for value in comparison.values() if value is not False]
    difference = None
    if known and not missing_cost and comparison and None not in reference_returns:
        difference = profit / len(customers) - sum(map(Decimal, reference_returns), Decimal()) / len(comparison)
    return dict(samples=len({row['customer'] for row in samples}), mature=mature_count, measured=len(customers),
                observing=sum(row['status'] == 'observing' for row in samples),
                missing=sum(row['status'] == 'missing' for row in samples),
                returned=len(returned), return_rate=len(returned)/len(customers) if customers else None,
                paid_usd=f"{sum(Decimal(row['amount']) for row in counted):.2f}" if counted and not unknown else None,
                orders=orders, missing_cost_orders=missing_cost,
                gross_usd=dollars(profit) if known and (not missing_cost or orders > missing_cost) else None,
                gross_usd_per_member_difference=dollars(difference) if difference is not None else None,
                unknown_amount_orders=unknown, coupon_eligible=len(coupons), coupon_missing=missing_coupons,
                coupon_used=len(used), coupon_paid=len(paid), coupon_rate=len(used)/len(coupons) if coupons else None,
                baseline=dict(method='non_random', eligible=len(comparison), returned=len(reference_returns),
                              rate=len(reference_returns)/len(comparison) if comparison else None))


def read_contact_effects(db, days, filters):
    row = db.execute('SELECT body FROM maintenance_contact_outcomes WHERE days=?', (days,)).fetchone()
    result = json.loads(row['body']) if row else {}
    missing = not coupon_receipts_available()
    if not row or (missing and not result.get('email_receipts_as_of')):
        return dict(status='waiting', days=days, items=[], weeks=[], channels=[],
                    email_auto_whatsapp_followup=None, summary=None if missing else summarize([], mature_only=False),
                    email_receipts_missing=missing)
    result.pop('fingerprint', None)
    items, weeks, channels = defaultdict(list), defaultdict(list), defaultdict(list)
    # Count distinct people before first-touch attribution. Never return individual contacts.
    touched = defaultdict(set)
    notices, reminders = set(), set()
    selected = []
    for sample in result.pop('samples'):
        for touch in sample.get('touches', ()):
            if selected_cohort(touch['tier'], touch['week'], filters):
                touched[touch['channel']].add(sample['customer'])
                if touch['channel'] == 'email_auto':
                    (notices if touch['mode'] == MODE else reminders).add(sample['customer'])
        week, tier, channel = sample['week'], sample['tier'], sample['channel']
        if not selected_cohort(tier, week, filters):
            continue
        channels[channel].append(sample)
        if filters.get('channel', channel) == channel:
            items[channel, tier].append(sample)
        if filters.get('channel', channel) != channel or (
                'channel' not in filters and not sample.get('cycle_first', True)):
            continue
        selected.append(sample)
        weeks[week].append(sample)
    reach = {channel: dict(people=len(people)) for channel, people in touched.items()}
    if 'email_auto' in reach:
        reach['email_auto'].update(coupon_people=len(notices), reminder_people=len(reminders))
    email = result.pop('email', None)
    result.pop('coupon_paid_through', None)
    followup = len({row['customer'] for row in email.values() if row.get('mature') and row['whatsapp_followup']
                    and selected_cohort(row['tier'], row['week'], filters)}) if email is not None else None

    def report(mature_only):
        def stats(rows):
            return summarize(rows, mature_only=mature_only)
        return dict(summary=stats(selected),
                    channels=[dict(channel=channel, **stats(rows)) for channel, rows in sorted(channels.items())],
                    items=[dict(channel=k[0], tier=k[1], **stats(rows)) for k, rows in sorted(items.items())],
                    weeks=[dict(week=week, **stats(rows)) for week, rows in sorted(weeks.items())])

    return dict(result, status='partial' if missing else 'ready', email_receipts_missing=missing,
                email_auto_whatsapp_followup=followup, reach=reach, mature_view=report(True), **report(False))


def read_email_funnel(db, days, filters, now, *, current_week=False):
    activity = read_coupon_activity(engagement=True, include_reminders=True)
    result = dict(status='ready', channel='email_auto', days=days, observing=0, coupon_paid_missing=0,
                  coupon_paid_excluded_mid=0, mid_counts=None,
                  coupon_paid_updated_at=None, email_auto_whatsapp_followup=None, accepted_people=None,
                  email_receipts_missing=activity is None)
    if current_week:
        week = week_of(now)
        filters = dict(filters, start_week=week, end_week=week)
        result['week'] = week
    cached = db.execute('SELECT body FROM maintenance_contact_outcomes WHERE days=?', (days,)).fetchone()
    outcomes = json.loads(cached['body']) if cached else {}
    result['coupon_paid_updated_at'] = outcomes.get('updated_at')
    result['coupon_paid_through'] = outcomes.get('coupon_paid_through')
    evidence = outcomes.get('email')
    if activity is None:
        previous = outcomes.get('email_receipts_as_of')
        if previous is None or filters.get('tier') == 'mid' or (current_week and week_of(coupon_time(previous)) != week):
            return dict(result, status='unavailable', counts=None)
        now = coupon_time(previous)
        result.update(status='partial', email_receipts_as_of=previous)
        mail = [dict(row, id=batch, at=coupon_time(row['at'])) for batch, row in evidence.items()]
        events_by_batch = {batch: {kind: coupon_time(at) for kind, at in row['events'].items()}
                           for batch, row in evidence.items()}
    else:
        sends = activity['sends']
        mail = effect_mail(db, sends, include_mid=True)
        events_by_batch = {batch: send['events'] for batch, send in sends.items()}
    transitions = _batch_rows(db, """SELECT e.batch,
                                        min(CASE WHEN t.next='pending_register' THEN t.at END),
                                        min(CASE WHEN t.next='issued' THEN t.at END)
                                    FROM maintenance_entries e JOIN maintenance_transitions t ON t.entry_id=e.id
                                    WHERE e.batch IN ({batches})
                                      AND t.next IN ('pending_register','issued') GROUP BY e.batch""",
                              {row.get('batch', row['id']) for row in mail})
    registrations = {batch: (coupon_time(pending), coupon_time(issued) if issued else None)
                     for batch, pending, issued in transitions if pending}
    outcomes = _measure_mail(mail, events_by_batch, evidence, registrations, now, days, filters, current_week)
    result.update(outcomes)
    result['by_mode'] = {mode: _measure_mail(
        [row for row in mail if row.get('mode', MODE) == mode],
        events_by_batch, evidence, registrations, now, days, filters, current_week) for mode in AUTO_MODES}
    if activity is None:
        # The cached contact-effect evidence excludes the mid experiment.
        result['mid_counts'] = None
    if result['coupon_paid_missing']:
        result['status'] = 'partial'
    return result


def _measure_mail(mail, events_by_batch, evidence, registrations, now, days, filters, current_week):
    counts = dict(accepted=0, delivered=0, opened=0, clicked=0, pending_register=0, registered=0, coupon_paid=0)
    mid_counts = dict(accepted=0, delivered=0)
    result = dict(counts=counts, mid_counts=mid_counts, observing=0, coupon_paid_missing=0,
                  coupon_paid_excluded_mid=0, email_auto_whatsapp_followup=None)
    accepted, opened, clicked, followed, paid_batches = set(), set(), set(), set(), set()
    for row in mail:
        at, batch = row['at'], row['id']
        outcome = (evidence or {}).get(batch, {})
        tier = 'mid' if row.get('is_mid') else outcome.get('tier', (row.get('snapshot') or {}).get('tier', 'unverified'))
        if not selected_cohort(tier, week_of(at), filters) or at > now:
            continue
        end = at + timedelta(days=days)
        if end > now:
            result['observing'] += 1
            if not current_week:
                continue
            end = now
        if outcome.get('whatsapp_followup'):
            followed.add(row['customer'])
        counts['accepted'] += 1
        accepted.add(row['customer'])
        events = events_by_batch[batch]
        delivered = events.get('delivery', end) < end
        counts['delivered'] += delivered
        if events.get('open', end) < end:
            opened.add(row['customer'])
        if events.get('click', end) < end:
            clicked.add(row['customer'])
        pending, issued = registrations.get(row.get('batch', batch), (None, None))
        if pending and pending <= at and (issued is None or issued >= at):
            counts['pending_register'] += 1
            counts['registered'] += issued is not None and issued < end
        if tier == 'mid':
            mid_counts['accepted'] += 1
            mid_counts['delivered'] += delivered
            result['coupon_paid_excluded_mid'] += 1
            continue
        payment_confirmed = outcome.get('paid_to_date' if current_week else 'paid')
        if payment_confirmed is True:
            paid_batches.add(row.get('batch', batch))
        result['coupon_paid_missing'] += payment_confirmed is None
    counts.update(opened=len(opened), clicked=len(clicked), coupon_paid=len(paid_batches))
    result['accepted_people'] = len(accepted)
    if evidence is not None:
        result['email_auto_whatsapp_followup'] = len(followed)
    return result


def outreach_mail(db, rows, now, selected):
    activity = read_coupon_activity(engagement=True, suppressions=True, include_reminders=True)
    if activity is None:
        return False, []
    sends = activity['sends']
    latest = {}
    for contact in sorted(automatic_contacts(db, sends), key=lambda row: (row['at'], row['id'])):
        latest[contact['customer']] = sends[contact['id']]
    items = []
    for row in rows:
        send = latest.get(row['customer_id'])
        events = {kind for kind, at in send['events'].items() if at <= now} if send else set()
        suppression = activity['suppressed'].get(email_key(row['email']), set())
        if suppression - {'bounce'}:
            continue
        if 'bounce' in suppression:
            status = 'bounced'
        elif send is None:
            status = 'not_sent'
        elif 'click' in events:
            status = 'clicked'
        elif 'open' in events:
            status = 'opened'
        else:
            status = 'sent_unopened'
        row['email_auto'] = dict(status=status, sent_at=send['at'].isoformat() if send else None)
        reason = None
        if status == 'sent_unopened' and send['at'] <= now - timedelta(hours=48):
            reason = 'unopened_48h'
        if reason:
            row['email_auto']['priority_reason'] = reason
        if (not selected or selected == status == 'clicked'
                or (selected == 'priority' and reason) or selected == reason):
            items.append(row)
    return True, items
