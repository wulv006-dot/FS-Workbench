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


def measure(maintenance, members, bands, day, period, now):
    totals = {(band, arm): Counter() for band in bands for arm in ('treatment', 'control')}
    profit = defaultdict(Decimal)
    missing_revenue = defaultdict(Decimal)
    facts = maintenance.facts() if members else None
    requested = min(day_end(day), now)
    stop = min(requested, facts.cutoff) if facts else requested
    windows = {}
    for member in members:
        start = coupon_time(member['enrolled_at'])
        mature = start + timedelta(days=30)
        if period == 'mature' and mature > stop:
            continue
        windows[member['customer_id']] = member, start, min(stop, mature)
    numbers = {row['batch'] for row, _, _ in windows.values() if row['batch']}
    cost_source = None
    costs, overrides = {}, {}
    used, receipts, orders = set(), {}, defaultdict(list)
    if windows:
        try:
            costs, overrides, cost_source = audit_costs()
        except (ImportError, OSError, ValueError, TypeError, KeyError):
            pass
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
        returned = False
        for row in orders[cid]:
            if not start <= payment(row) < end:
                continue
            returned = True
            group['orders'] += 1
            if used is not None:
                group['paid_coupon_orders'] += (member['batch'], row['order_no']) in used
            value = gross(row, costs, overrides)
            if value is None:
                group['missing_cost_orders'] += 1
                revenue = numeric(row.get('amount_usd'))
                if revenue is None:
                    group['missing_revenue_orders'] += 1
                else:
                    missing_revenue[key] += revenue
            else:
                profit[key] += value
        group['returned'] += returned
    items = []
    for (band, arm), group in totals.items():
        total, paid, missing = group['enrolled'], group['orders'], group['missing_cost_orders']
        available = total and not group['window_unavailable']
        items.append(dict(band=band, arm=arm, enrolled=total, returned=group['returned'], orders=paid,
                          window_unavailable=group['window_unavailable'],
                          repurchase_rate=group['returned'] / total if available else None,
                          delivered=group['delivered'] if receipts is not None or arm == 'control' else None,
                          paid_coupon_orders=group['paid_coupon_orders'] if used is not None or arm == 'control' else None,
                          missing_cost_orders=missing, missing_cost_revenue_usd=dollars(missing_revenue[band, arm]),
                          missing_revenue_orders=group['missing_revenue_orders'],
                          cost_coverage=(paid - missing) / paid if paid else None,
                          gross_usd_per_member=dollars(profit[band, arm] / total) if available and not missing else None,
                          covered_gross_usd_per_member=(dollars(profit[band, arm] / total)
                                                       if available and paid > missing else None)))
    differences = []
    for treatment, control in zip(items[::2], items[1::2]):
        key = treatment['band']
        rates = [treatment['repurchase_rate'], control['repurchase_rate']]
        rate = rates[0] - rates[1] if None not in rates else None
        difference = None
        if treatment['gross_usd_per_member'] is not None and control['gross_usd_per_member'] is not None:
            difference = profit[key, 'treatment'] / treatment['enrolled'] - profit[key, 'control'] / control['enrolled']
        differences.append(dict(band=key, repurchase_rate_difference=rate,
                                gross_usd_per_member_difference=dollars(difference) if difference is not None else None,
                                realized_gross_usd_difference=(dollars(difference * treatment['enrolled'])
                                                               if difference is not None else None)))
    return dict(as_of=day.isoformat(), period=period, orders_through=stop.isoformat(), items=items,
                cost_generated_at=cost_source, differences=differences)
