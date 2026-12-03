"""Deterministic same-grain metrics; unknown values never become zero."""
from decimal import Decimal


RECORDED_ORDER_CONTRACT = 'admin-recorded-order-attribution-v1'
RECORDED_CHANNELS = ('SEO', 'Direct', 'PPC', 'Referral', 'Campaign')


def number(value):
    value = Decimal(str(value))
    if not value.is_finite() or value < 0:
        raise ValueError('INVALID_METRIC')
    return value


def ratio(numerator, denominator):
    return str(numerator / denominator) if denominator else None


def compute_metrics(rows, contract):
    if contract == 'gsc':
        clicks = impressions = weighted = Decimal(0)
        for row in rows:
            clicks += number(row['clicks'])
            weight = number(row['impressions'])
            impressions += weight
            weighted += number(row['position']) * weight
        return dict(clicks=str(clicks), impressions=str(impressions),
                    ctr=ratio(clicks, impressions), position=ratio(weighted, impressions))
    if contract == 'ga4':
        sessions = engaged = purchases = Decimal(0)
        purchase_known = True
        for row in rows:
            sessions += number(row['sessions'])
            engaged += number(row['engagedSessions'])
            if row.get('ecommercePurchases') is None:
                purchase_known = False
            else:
                purchases += number(row['ecommercePurchases'])
        return dict(sessions=str(sessions), engaged_sessions=str(engaged), engagement_rate=ratio(engaged, sessions),
                    purchase_events=str(purchases) if purchase_known else None)
    if contract == 'admin':
        rows = list(rows)
        if len(rows) != 1:
            raise ValueError('ADMIN_SUMMARY_GRAIN_INVALID')
        return rows[0]
    if contract == 'rankings':
        rows = list(rows)
        valid = [r for r in rows if r['status'] == 'found' or
                 (r['status'] == 'not_found' and r['effective_depth'] >= 10)]
        top = sum(r['status'] == 'found' and 0 < r['rank'] <= 10 for r in valid)
        return dict(top10=ratio(Decimal(top), Decimal(len(valid))),
                    coverage=ratio(Decimal(len(valid)), Decimal(len(rows))))
    if contract == 'orders':
        rows = list(rows)
        if any(row.get('contract') == RECORDED_ORDER_CONTRACT for row in rows):
            return recorded_metrics(rows)
        lines = {}
        for row in rows:
            key = row['order_ref'], row['line_ref']
            if key in lines and lines[key] != row:
                raise ValueError('CONFLICTING_ORDER_LINE')
            lines[key] = row
        paid = [r for r in lines.values() if r['paid']]
        orders = {r['order_ref'] for r in paid}
        seo = {r['order_ref'] for r in paid if r['attribution'] in ('A', 'B')}
        revenue = sum((number(r['revenue_usd']) for r in paid if r['attribution'] in ('A', 'B')), Decimal(0))
        known = {r['order_ref'] for r in paid if r['attribution'] in ('A', 'B', 'non_seo')}
        unknown = bool(orders) and not known
        return dict(paid_orders=len(orders), seo_orders=None if unknown else len(seo), seo_revenue_usd=None if unknown else str(revenue),
                    average_order_usd=ratio(revenue, Decimal(len(seo))),
                    attribution_coverage=ratio(Decimal(len(known)), Decimal(len(orders))),
                    attribution_status='unknown' if unknown else 'partial' if len(known)<len(orders) else 'available')
    raise ValueError('INVALID_METRIC_CONTRACT')


def recorded_metrics(rows):
    """A deduplicated parent-order cohort; unknown income is never filled with zero."""
    unique = {}
    for row in rows:
        if row.get('contract') != RECORDED_ORDER_CONTRACT:
            raise ValueError('MIXED_ORDER_ATTRIBUTION_CONTRACTS')
        key = row['order_ref']
        if key in unique and unique[key] != row:
            raise ValueError('CONFLICTING_PARENT_ORDER')
        unique[key] = row
    rows = list(unique.values())
    known = [r for r in rows if r['channel'] in RECORDED_CHANNELS]
    seo = [r for r in known if r['channel'] == 'SEO']
    revenue_rows = [r for r in rows if r['revenue_usd'] is not None]
    known_revenue = sum((Decimal(r['revenue_usd']) for r in revenue_rows), Decimal(0))
    attributed_revenue = sum((Decimal(r['revenue_usd']) for r in known if r['revenue_usd'] is not None), Decimal(0))
    seo_revenue = sum((Decimal(r['revenue_usd']) for r in seo if r['revenue_usd'] is not None), Decimal(0))
    unknown = bool(rows) and not known
    missing_seo_revenue = sum(r['revenue_usd'] is None for r in seo)
    return dict(contract=RECORDED_ORDER_CONTRACT, paid_orders=len(rows), seo_orders=None if unknown else len(seo),
        seo_revenue_usd=None if unknown or missing_seo_revenue else str(seo_revenue),
        known_recorded_seo_revenue_usd=None if unknown else str(seo_revenue),
        missing_seo_revenue_orders=missing_seo_revenue,
        average_order_usd=None if missing_seo_revenue or unknown else ratio(seo_revenue, Decimal(len(seo))),
        attribution_coverage=ratio(Decimal(len(known)), Decimal(len(rows))),
        attribution_amount_coverage=ratio(attributed_revenue, known_revenue) if known_revenue > 0 and all(Decimal(r['revenue_usd'])>=0 for r in revenue_rows) else None,
        known_paid_revenue_usd=str(known_revenue), missing_revenue_orders=len(rows)-len(revenue_rows),
        attributed_orders=len(known), unknown_channel_orders=len(rows)-len(known),
        attribution_status='unknown' if unknown else 'partial' if len(known)<len(rows) else 'available',
        attribution_basis='admin_recorded_channel', revenue_basis='admin_paid_amount_not_net',
        fee_coverage='unknown', order_session_link='unavailable')
