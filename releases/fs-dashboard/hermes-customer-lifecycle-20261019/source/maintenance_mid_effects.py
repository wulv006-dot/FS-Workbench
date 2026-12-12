"""Intention-to-treat FC27 order, coupon and delivery outcomes."""
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from maintenance_email import read_coupon_activity
from maintenance_review import coupon_time
from maintenance_stages import GID, day_end, payment


def audit_costs():
    """Read the existing closed shipping capture and its approved accounting overrides."""
    from channel_effects import delivery_index
    from channel_source import apply_cost_overrides, load_costs

    deliveries, receipt = load_costs()
    scope = apply_cost_overrides({'sources': {}})
    return delivery_index(deliveries), scope['costOverrides'], receipt.get('generatedAt')


def available_costs():
    try:
        return audit_costs()
    except (ImportError, OSError, ValueError, TypeError, KeyError):
        return {}, {}, None


def dollars(value):
    return format(value.quantize(Decimal('0.01')), 'f')


def numeric(value):
    try:
        result = Decimal(str(value))
        return result if result.is_finite() and result >= 0 else None
    except InvalidOperation:
        return None


def gross(row, costs, overrides):
    # The native USD amount already reflects coupon discounts. Convert the same
    # order's CNY procurement cost using the same Admin order's CNY/USD ratio.
    usd = numeric(row.get('amount_usd'))
    if usd is None or row.get('status_format') != '已完成':
        return None
    number = row['order_no']
    rule = overrides.get(number)
    if rule and str(rule['gid']) == GID and numeric(rule['salesUsd']) == usd:
        return usd
    cost = numeric(costs.get(number, {}).get('costCny'))
    cny = numeric(row.get('amount_rmb'))
    if cost is None or not cny or not usd:
        return None
    return usd - cost * usd / cny


def paid_coupon_orders(admin, batches, start, end):
    used = set()
    while batches and start < end:
        stop = min(start + timedelta(days=7), end)
        for log in admin.logs(start, stop):
            batch = (log.get('memberCoupon') or {}).get('grant_batch_no')
            if batch in batches and log.get('order_no'):
                used.add((batch, str(log['order_no'])))
        start = stop
    return used


def add_order(group, revenue, value):
    group['orders'] += 1
    if revenue is None:
        group['missing_revenue_orders'] += 1
    else:
        group['revenue'] += revenue
    if value is None:
        group['missing_cost_orders'] += 1
        if revenue is not None:
            group['missing_revenue'] += revenue
    else:
        group['profit'] += value


def measure(maintenance, members, bands, day, period, now):
    totals = {(band, arm): Counter() for band in bands for arm in ('treatment', 'control')}
    contacted = Counter()
    facts = maintenance.facts() if members else None
    requested = min(day_end(day), now)
    stop = min(requested, facts.cutoff) if facts else requested
    windows = {}
    for member in members:
        start = coupon_time(member['enrolled_at'])
        mature = start + timedelta(days=30)
        if period == 'mature' and mature > stop:
            continue
        windows[member['customer_id']] = member, start, mature if period == 'mature' else stop
    numbers = {row['batch'] for row, _, _ in windows.values() if row['batch']}
    cost_source = None
    costs, overrides = {}, {}
    used, receipts, orders = set(), {}, defaultdict(list)
    if windows:
        costs, overrides, cost_source = available_costs()
        begin = min(start for _, start, _ in windows.values())
        last = max(end for _, _, end in windows.values())
        try:
            used = paid_coupon_orders(maintenance.admin, numbers, begin, last)
        except (OSError, LookupError, ValueError, TypeError):
            used = None
        activity = read_coupon_activity(engagement=True) if numbers else {'sends': {}}
        receipts = activity['sends'] if activity is not None else None
        for row in facts.effect_orders(windows.keys(), set()):
            if str(row['gid']) == GID and row['valid'] and not row.get('test_order'):
                orders[row['customer_id']].append(row)
    for cid, (member, start, end) in windows.items():
        key = member['band'], member['arm']
        group = totals[key]
        group['enrolled'] += 1
        if end <= start or not facts.covered(start, end):
            group['window_unavailable'] += 1
        if receipts is not None:
            delivery = receipts.get(member['batch'], {}).get('events', {}).get('delivery')
            group['delivered'] += bool(delivery and start <= delivery < min(requested, start + timedelta(days=30)))
        action = coupon_time(member['action_at']) if member.get('action_at') else None
        if action and action < end:
            contacted['enrolled'] += 1
        returned = after_action = False
        for row in orders[cid]:
            paid_at = payment(row)
            if not start <= paid_at < end:
                continue
            returned = True
            if used is not None:
                group['paid_coupon_orders'] += (member['batch'], row['order_no']) in used
            value = gross(row, costs, overrides)
            revenue = numeric(row.get('amount_usd'))
            add_order(group, revenue, value)
            if action and action <= paid_at:
                after_action = True
                add_order(contacted, revenue, value)
        group['returned'] += returned
        contacted['returned'] += after_action

    def result(group, band, arm):
        total, paid, missing = group['enrolled'], group['orders'], group['missing_cost_orders']
        available = total and (period == 'realized' or not group['window_unavailable'])
        profit = Decimal(group['profit'])
        return dict(band=band, arm=arm, enrolled=total, returned=group['returned'], orders=paid,
                    paid_usd=dollars(Decimal(group['revenue'])) if total and not group['missing_revenue_orders'] else None,
                    gross_usd=dollars(profit) if total and (not missing or paid > missing) else None,
                    window_unavailable=group['window_unavailable'],
                    repurchase_rate=group['returned'] / total if available else None,
                    delivered=group['delivered'] if receipts is not None or arm == 'control' else None,
                    paid_coupon_orders=group['paid_coupon_orders'] if used is not None or arm == 'control' else None,
                    missing_cost_orders=missing, missing_cost_revenue_usd=dollars(Decimal(group['missing_revenue'])),
                    missing_revenue_orders=group['missing_revenue_orders'],
                    cost_coverage=(paid - missing) / paid if paid else None,
                    gross_usd_per_member=dollars(profit / total) if available and not missing else None,
                    covered_gross_usd_per_member=dollars(profit / total) if available and paid > missing else None)

    items, differences = [], []
    for arm in ('treatment', 'control'):
        combined = Counter()
        for band in bands:
            combined.update(totals[band, arm])
        totals['all', arm] = combined
    for key in (*bands, 'all'):
        treatment, control = [result(totals[key, arm], key, arm) for arm in ('treatment', 'control')]
        if key != 'all':
            items.extend([treatment, control])
        rates = [treatment['repurchase_rate'], control['repurchase_rate']]
        rate = rates[0] - rates[1] if None not in rates else None
        difference = None
        if treatment['gross_usd_per_member'] is not None and control['gross_usd_per_member'] is not None:
            difference = (Decimal(totals[key, 'treatment']['profit']) / treatment['enrolled']
                          - Decimal(totals[key, 'control']['profit']) / control['enrolled'])
        differences.append(dict(band=key, repurchase_rate_difference=rate,
                                gross_usd_per_member_difference=dollars(difference) if difference is not None else None,
                                realized_gross_usd_difference=(dollars(difference * treatment['enrolled'])
                                                               if difference is not None else None)))
    return dict(as_of=day.isoformat(), period=period, orders_through=stop.isoformat(), items=items,
                contacted=result(contacted, 'all', 'contacted'), groups=[treatment, control], difference=differences[-1],
                cost_generated_at=cost_source, differences=differences[:-1])
