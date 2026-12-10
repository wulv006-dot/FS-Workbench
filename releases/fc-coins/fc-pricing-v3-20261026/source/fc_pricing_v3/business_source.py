"""Real Coins evidence; private historical rows stay behind aggregate API projections."""
from collections import Counter, defaultdict
from concurrent.futures import Future, TimeoutError as FutureTimeoutError
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from http.client import HTTPException, IncompleteRead
import hashlib
import html
import json
from pathlib import Path
import re
from socket import timeout as SocketTimeout
import sqlite3
from threading import Thread
from time import monotonic, sleep
from urllib.error import HTTPError, URLError

from .financial import fingerprint

TZ = timezone(timedelta(hours=8))
OBSERVED_PRICE_WINDOWS = {'confirmed_public_price_window', 'observed_native_curve_window'}
POINTS_PER_USD = Decimal('100')
POINTS_CAP = Decimal('.10')
RECENT_READ_BUDGET_SECONDS = 45
HOURLY_ADMIN_FAILURES = frozenset((
    'admin_page_failed', 'admin_pagination_changed', 'admin_duplicate_page', 'admin_incomplete_pages',
    'pricing_incremental_outcome_scope_invalid', 'window_coupon_log_scope_invalid',
    'source_timeout', 'source_io_failed', 'source_response_invalid',
))
PLATFORMS = {'PS': 'PlayStation 4|5', 'XBOX': 'Xbox One|X|S', 'PC': 'PC Platform'}
PLATFORM_AIDS = {'21587': 'PS', '21585': 'XBOX', '21589': 'PC'}
CURVE_COUPON_ELIGIBILITY = {
    '1343': (1, 'ordinary_new_registration'),
    '1323': (3, 'welcome_event_eligible_member'),
    '1327': (3, 'voucher_event_eligible_member'),
    '1329': (3, 'voucher_event_eligible_member'),
    '1331': (3, 'voucher_event_eligible_member'),
    '1303': (4, 'directed_fc_event_recipient'),
}


def amount(value):
    if value is None or isinstance(value, bool) or str(value).strip() in ('', '-', '—'):
        return None
    try:
        n = Decimal(re.sub(r'[$￥¥,\s]', '', str(value)))
    except InvalidOperation:
        return None
    return n if n.is_finite() else None


def _period_population(period):
    from coins_evidence import CoinsEvidence, es_metadata, GOLD
    from channel_effects import accounting_row, fraud
    reader = CoinsEvidence()
    data = reader.channel_data(period)
    if not data:
        return None, dict(status='unavailable', period=period, reason='canonical_period_cache_missing')
    meta, coverage = es_metadata(period['start'], period['end'], reader.archive)
    selected = {}
    missing = 0
    missing_usd = Decimal(0)
    for raw in data['orders']:
        if str(raw.get('gid')) != '1327':
            continue
        row = accounting_row(raw, data.get('costOverrides', {}), data.get('testOrders', {}), admin_revenue=True)
        if row.get('testOrder') or fraud(row) or row.get('refunded') or str(row.get('payStatus')) != '1':
            continue
        info = meta.get(hashlib.sha256(raw['orderNo'].encode()).hexdigest())
        if not info:
            missing += 1
            missing_usd += amount(row.get('salesUsd')) or Decimal(0)
            continue
        if info['product'] != GOLD:
            continue
        selected[raw['orderNo']] = (row, info)
    provenance = dict(status='complete' if coverage['complete'] and not missing else 'partial', period=period,
        canonical_archive_sha256=fingerprint(data), ES_source_sha256=coverage['source_sha256'],
        ES_complete=coverage['complete'], missing_product_identity=missing,
        unclassified_paid_FC_usd=str(missing_usd),
        eligible_count=len(selected), source_generated_at=data.get('generatedAt'))
    return selected, provenance


def summarize(selected):
    counts = Counter()
    totals = defaultdict(Decimal)
    for row, es in selected.values():
        counts['orders'] += 1
        net = amount(row.get('salesUsd'))
        discount = amount(es.get('discount_usd'))
        if net is not None:
            totals['net_paid_usd'] += net
            counts['net_usd_known'] += 1
        if discount is not None:
            totals['actual_discount_usd'] += discount
            counts['discount_known'] += 1
        if row.get('customerType') in ('新客', '老客'):
            counts['customer_type_known'] += 1
            counts['new_customer_orders' if row['customerType'] == '新客' else 'returning_customer_orders'] += 1
        if row.get('status') == '已完成':
            counts['completed'] += 1
            cost, revenue = amount(row.get('costCny')), amount(row.get('saleCny'))
            if cost is not None and revenue is not None:
                counts['covered_cost_orders'] += 1
                totals['covered_cost_cny'] += cost
                totals['covered_revenue_cny'] += revenue
                totals['covered_gross_profit_cny'] += revenue - cost
        else:
            counts['not_completed'] += 1
    total = counts['orders']
    result = dict(orders=total, **{k: str(v) for k, v in totals.items()}, coverage=dict(counts))
    result['new_customer_order_ratio'] = str(Decimal(counts['new_customer_orders']) / total) if total and counts['customer_type_known'] == total else None
    result['effective_new_customers'] = None
    result['net_paid_usd'] = str(totals['net_paid_usd']) if counts['net_usd_known'] == total else None
    return result


def _coupon_path(template):
    values = {k: amount(template.get(k)) for k in ('reduce', 'attain', 'max_reduce')}
    if any(v is None or v < 0 for v in values.values()):
        raise ValueError('history_coupon_terms_missing')
    path = dict(threshold_usd=str(values['attain']), cap_usd=str(values['max_reduce']) if values['max_reduce'] else None)
    if str(template.get('mode_type')) == '2':
        if values['reduce'] > 100:
            raise ValueError('history_coupon_ratio_invalid')
        return dict(path, kind='ratio', retained_ratio=str(values['reduce'] / 100))
    if str(template.get('mode_type')) in ('1', '3'):
        return dict(path, kind='fixed', discount_usd=str(values['reduce']))
    raise ValueError('history_coupon_mode_unknown')


def promotion_path(order, es_discount, coupon_logs, templates):
    """Check historical amount layers; project the observed eligibility under current terms."""
    before, percent, discount = (amount(order.get('before_discount')), amount(order.get('discount')), amount(es_discount))
    points = amount(order.get('points'))
    if before is None or before <= 0 or percent is None or not 0 < percent <= 100 or discount is None or discount < 0 or points is None or points < 0:
        raise ValueError('history_price_layer_fields_missing')
    coupon_amounts = [amount(log.get('discount_amount')) for log in coupon_logs]
    if any(v is None or v < 0 for v in coupon_amounts):
        raise ValueError('history_coupon_log_amount_missing')
    actual_coupon = sum(coupon_amounts, Decimal(0))
    code_discount = before * (1 - percent / 100)
    credit = points / POINTS_PER_USD
    if abs(code_discount + actual_coupon + credit - discount) > Decimal('.02'):
        raise ValueError('history_discount_layer_mismatch')
    if points:
        if coupon_logs or percent != 100 or credit > before * POINTS_CAP + Decimal('.02'):
            raise ValueError('history_points_exclusivity_or_cap')
        return dict(kind='points', credit_usd=str(credit), cap_ratio=str(POINTS_CAP))
    paths = []
    if percent != 100:
        paths.append(dict(kind='ratio', retained_ratio=str(percent / 100), threshold_usd='0', cap_usd=None))
    for log in coupon_logs:
        template = templates.get(str(log.get('coupon_id')))
        if not template:
            raise ValueError('history_coupon_template_missing')
        if template.get('_current_active') is False:
            continue  # Current availability follows the original active() contract, not an expired historical offer.
        if paths and str(template.get('is_open')) == '0':
            raise ValueError('history_exclusive_promotions_overlap')
        paths.append(_coupon_path(template))
    if not paths:
        return dict(kind='none')
    return paths[0] if len(paths) == 1 else dict(kind='sequence', paths=paths)


def _used_coupon_template_ids(selected,logs):
    identities=set()
    for archived,_ in selected.values():
        for coupon in archived.get('coupons',[]):
            log=logs.get(str(coupon['id']))
            if not log or not log.get('coupon_id'):
                raise ValueError('history_coupon_log_amount_missing')
            identities.add(str(log['coupon_id']))
    return identities


def read_used_templates(session,pages,identities):
    """Complete original template rows for observed coupon IDs; inactive rows matter."""
    wanted=sorted(set(str(identity) for identity in identities))
    if any(not identity.isdigit() for identity in wanted):
        raise ValueError('selective_current_coupon_template_identity')
    result={}
    for offset in range(0,len(wanted),100):
        group=wanted[offset:offset+100]
        for row in pages(session,'/admin/market.Coupon/index',[('id','IN',','.join(group))]):
            identity=str(row.get('id'))
            if identity not in group or identity in result:
                raise ValueError('selective_current_coupon_template_scope')
            result[identity]=row
    if set(result)!=set(wanted):
        raise ValueError('selective_current_coupon_template_missing')
    return result


class _CurveAdminRead:
    def __init__(self, manager, *, recent_deadline=None):
        self.manager = manager
        self.recent_deadline = recent_deadline

    def get_admin(self, path, **params):
        from urllib.parse import urlencode
        recent = self.recent_deadline is not None
        if recent and monotonic() >= self.recent_deadline:
            raise RecentCurveReadFailure('source_deadline_exceeded')
        try:
            status, raw = self.manager.request(path + '?' + urlencode(params))
        except (OSError, HTTPException) as exc:
            # The transport may fail while reading the body of an HTTP error.
            http_error = exc if isinstance(exc, HTTPError) else exc.__context__
            if not recent or not isinstance(http_error, HTTPError):
                raise
            status, raw = http_error.code, b''
        if recent and status != 200:
            raise RecentCurveReadFailure('source_http_' + str(status) if type(status) is int and 100 <= status <= 599
                                         else 'source_response_invalid')
        return status, json.loads(raw)


class RecentCurveReadFailure(ValueError):
    """A sanitized recent population read failure suitable for frozen evidence."""


def _read_recent_curve_batch(manager, filters):
    deadline = monotonic() + RECENT_READ_BUDGET_SECONDS
    result = Future()

    def collect():
        try:
            result.set_result(_retry_recent_curve_batch(manager, filters, deadline))
        except Exception as exc:
            result.set_exception(exc)

    # The Admin socket timeout measures inactivity. Stop waiting even if a response keeps streaming.
    Thread(target=collect, name='fc-recent-orders', daemon=True).start()
    try:
        rows = result.result(timeout=max(0, deadline - monotonic()))
    except FutureTimeoutError:
        raise RecentCurveReadFailure('source_deadline_exceeded') from None
    if monotonic() >= deadline:
        raise RecentCurveReadFailure('source_deadline_exceeded')
    return rows


def _retry_recent_curve_batch(manager, filters, deadline):
    session = _CurveAdminRead(manager, recent_deadline=deadline)
    for attempt in range(3):
        try:
            return _recent_curve_native_rows(session, filters)
        except RecentCurveReadFailure as exc:
            if str(exc) not in {'source_http_502', 'source_http_503', 'source_http_504'} or attempt == 2:
                raise
        except (OSError, IncompleteRead) as exc:
            reason = exc.reason if isinstance(exc, URLError) else exc
            if isinstance(reason, (TimeoutError, SocketTimeout)):
                code = 'source_timeout'
            elif isinstance(reason, (ConnectionError, IncompleteRead)):
                code = 'source_connection_interrupted'
            else:
                raise RecentCurveReadFailure('source_transport_failed') from exc
            if attempt == 2:
                raise RecentCurveReadFailure(code) from exc
        except (HTTPException, ValueError, TypeError, AttributeError, KeyError) as exc:
            reason = str(exc) if isinstance(exc, ValueError) else None
            if reason in ('admin_pagination_changed', 'admin_duplicate_page', 'admin_incomplete_pages'):
                raise RecentCurveReadFailure('source_pagination_invalid') from None
            if reason in ('recent_curve_native_identity_missing', 'recent_curve_native_identity_conflict'):
                raise RecentCurveReadFailure('source_order_identity_invalid') from None
            raise RecentCurveReadFailure('source_response_invalid') from None
        delay = 2 ** attempt
        if monotonic() + delay >= deadline:
            raise RecentCurveReadFailure('source_deadline_exceeded')
        sleep(delay)


def _offer_time(value):
    from .financial import instant
    if value in (None, '', 0, '0', '~'):
        return None
    return (datetime.fromtimestamp(int(value), timezone.utc) if str(value).isdigit() else instant(value))


def collect_curve_coupon_terms(manager, *, clock):
    """Read the current terms of the registration and observed Coins event templates once per run."""
    from channel_source import pages
    from pricing_sources import active

    ids = ','.join(sorted(CURVE_COUPON_ELIGIBILITY))
    rows = pages(_CurveAdminRead(manager), '/admin/market.Coupon/index', [('id', 'IN', ids)], 100)
    now = clock()
    by_id = {str(row['id']): row for row in rows}
    if len(by_id) != len(rows) or by_id.keys() - CURVE_COUPON_ELIGIBILITY.keys():
        raise ValueError('curve_coupon_query_scope_mismatch')
    terms, gaps = {}, []
    for identity, (scene, eligibility) in CURVE_COUPON_ELIGIBILITY.items():
        row = by_id.get(identity)
        if row is None:
            gaps.append('current_coupon_template_missing:' + identity)
            continue
        if str(row.get('status')) == '0':
            continue
        try:
            if (str(row['status']) != '1' or str(row['fetch_scene']) != str(scene)
                    or str(row['site_id']) not in ('0', '266') or str(row['game_id']) not in ('0', '1327')
                    or str(row['product_type']) not in ('0', '1') or str(row['goods_id']) != '0'
                    or str(row['is_open']) != '0'):
                raise ValueError('curve_coupon_scope_or_exclusivity_changed')
            bindings = row.get('scope_bindings')
            bindings = json.loads(bindings) if isinstance(bindings, str) else bindings
            if bindings and not any(str(binding['game_id']) == '1327'
                    and (not binding['category_ids'] or '9623' in map(str, binding['category_ids']))
                    for binding in bindings):
                raise ValueError('curve_coupon_goods_scope_unverified')
            validity = str(row['time_effect'])
            end = None
            if validity == '1':
                start, end = (_offer_time(row[field]) for field in ('start_time', 'end_time'))
                if not start or not end or end <= start:
                    raise ValueError('curve_coupon_absolute_window_missing')
                if end <= now:
                    continue
            elif validity != '2' or not str(row['days']).isdigit() or int(row['days']) <= 0:
                raise ValueError('curve_coupon_relative_window_missing')
            if not active(row, now, coupon=True):
                continue
            path = _coupon_path(row)
            if path['kind'] == 'ratio' and not 0 < Decimal(path['retained_ratio']) < 1:
                raise ValueError('curve_coupon_ratio_invalid')
            terms[identity] = dict(path=path, eligibility=eligibility,
                                   source_revision=fingerprint(row), valid_until=end.isoformat() if end else None)
        except (ArithmeticError, KeyError, TypeError, ValueError):
            gaps.append('current_coupon_terms_unverified:' + identity)
    return dict(terms=terms, coverage_gaps=gaps)


def collect_curve_code_terms(manager, code_names, *, clock):
    """Read each observed code's current rules with the original scoped Admin API."""
    from channel_source import pages
    from pricing_sources import active

    names = sorted({name.casefold():name for name in sorted(code_names)
                    if re.fullmatch(r'[A-Za-z0-9_-]{1,80}', name)}.values(), key=str.casefold)
    source = _CurveAdminRead(manager)
    by_code = defaultdict(list)
    for offset in range(0, len(names), 75):
        batch = names[offset:offset + 75]
        wanted = {name.casefold() for name in batch}
        filters = [('code', 'IN', ','.join(batch)), ('site_id', 'IN', '0,266')]
        for row in pages(source, '/admin/market.Discount/index', filters, 100):
            code = str(row['code']).casefold()
            if code not in wanted or str(row.get('site_id')) not in ('0', '266'):
                raise ValueError('curve_discount_code_query_scope_mismatch')
            by_code[code].append(row)
    now = clock()
    output = {}
    for name in names:
        key = name.casefold()
        current = [row for row in by_code[key] if active(row, now)]
        if len(current) != 1:
            continue
        row = current[0]
        categories = {part.strip() for part in str(row.get('cid') or '').split(',')}
        aid = str(row.get('aid'))
        if (str(row.get('type')) != '1' or not categories & {'-1', '0', '1', '9623'}
                or aid not in {'0', *PLATFORM_AIDS}):
            continue
        retained, threshold = amount(row.get('discount')), amount(row.get('attain'))
        if retained is None or not 0 < retained <= 100 or threshold is None or threshold < 0:
            continue
        end = _offer_time(row.get('timeend'))
        if end and end <= now:
            continue
        path = dict(kind='ratio', retained_ratio=str(retained / 100), threshold_usd=str(threshold), cap_usd=None)
        revision = fingerprint({field:row.get(field) for field in ('id', 'site_id', 'gid', 'exclude_gids',
            'cid', 'aid', 'uid', 'type', 'discount', 'attain', 'status', 'timestart', 'timeend', 'repeat_qty')})
        output[fingerprint(key)] = dict(path=path, aid=aid, source_revision=revision,
                                        eligibility='same_observed_discount_code_eligible_order',
                                        valid_until=end.isoformat() if end else None)
    return output


def _live_traces(session, pages, period, selected, *, reconcile_population=False, used_templates_only=False):
    rows = pages(session, '/admin/order.Order/index', [('site_id', '=', '266'), ('gid', '=', '1327'),
                 ('paytime', 'RANGE', period['start'] + ' 00:00:00,' + period['end'] + ' 23:59:59')], 100)
    def changed_population():
        error=ValueError('history_order_state_changed_since_archive')
        # In-process handoff only; the accounting rebuild rechecks the original scope.
        error.native_rows=tuple(rows)
        raise error
    if reconcile_population:
        new_paid = [row for row in rows if str(row.get('order_no')) not in selected
                    and str(row.get('site_id')) == '266' and str(row.get('gid')) == '1327'
                    and str(row.get('pay_status')) == '1']
        if new_paid:
            from coins_evidence import CoinsEvidence, es_metadata, GOLD
            metadata, _ = es_metadata(period['start'], period['end'], CoinsEvidence().archive)
            for row in new_paid:
                info = metadata.get(hashlib.sha256(str(row['order_no']).encode()).hexdigest())
                if not info or info.get('product') in (None, '', 'unknown', 'ambiguous'):
                    raise ValueError('history_new_paid_product_identity_missing')
                if info['product'] == GOLD:
                    changed_population()
    orders = {}
    for row in rows:
        sn = str(row.get('order_no'))
        if sn not in selected:
            continue
        if str(row.get('site_id')) != '266' or str(row.get('gid')) != '1327' or sn in orders:
            raise ValueError('history_live_order_scope')
        if str(row.get('pay_status')) != '1':
            changed_population()
        orders[sn] = row
    if set(orders) != set(selected):
        raise ValueError('history_live_order_coverage')
    # Only original used-coupon orders need the existing complete log lookup.
    coupon_orders = sorted(sn for sn, (r, _) in selected.items() if r.get('coupons'))
    logs = {}
    for offset in range(0, len(coupon_orders), 100):
        group = coupon_orders[offset:offset + 100]
        for log in pages(session, '/admin/user.MemberCouponLog/index', [('site_id', '=', '266'), ('order_no', 'IN', ','.join(group))]):
            if str(log.get('site_id')) != '266' or str(log.get('order_no')) not in group or str(log['id']) in logs:
                raise ValueError('history_coupon_log_scope')
            logs[str(log['id'])] = log
    templates = (read_used_templates(session,pages,_used_coupon_template_ids(selected,logs)) if used_templates_only
                 else {str(t['id']): t for t in pages(session, '/admin/market.Coupon/index')})
    return orders, logs, templates


def _historical_paid_lower_bound(order, coupon_logs):
    """Replay the original amount only; historical coupon amounts are not future fixed coupons."""
    from .engine import replay_promotion
    before = amount(order['before_discount'])
    retained = amount(order['discount']) / 100
    paths = []
    if retained != 1:
        paths.append(dict(kind='ratio', retained_ratio=str(retained)))
    coupon = sum((amount(log['discount_amount']) for log in coupon_logs), Decimal(0))
    if coupon:
        paths.append(dict(kind='fixed', discount_usd=str(coupon)))
    credit = (amount(order.get('points')) or Decimal(0)) / POINTS_PER_USD
    if credit:
        paths.append(dict(kind='points', credit_usd=str(credit), cap_ratio=str(POINTS_CAP)))
    path = paths[0] if len(paths) == 1 else dict(kind='sequence', paths=paths) if paths else dict(kind='none')
    return replay_promotion(before, path)


def build_replay(selected, orders, logs, templates, provenance, *, include_regions=True):
    grouped = {}
    counts, failures, old_factors = Counter(), Counter(), Counter()
    gross = net = discount = residual_total = Decimal(0)
    trace = []
    negative_groups = {}
    residual_min = None
    negative_sum = Decimal(0)
    for sn, (archived, es) in selected.items():
        order = orders[sn]
        used = [logs.get(str(c['id'])) for c in archived.get('coupons', [])]
        current_net, es_discount = amount(order.get('amount_usd_format')), amount(es.get('discount_usd'))
        try:
            if any(log is None for log in used):
                raise ValueError('history_coupon_log_missing')
            if current_net is None or current_net < 0 or es_discount is None or es_discount < 0:
                raise ValueError('history_amount_missing')
            if current_net != amount(archived.get('salesUsd')):
                raise ValueError('history_net_changed_since_archive')
            region = str(order.get('is_region_price')) == '1'
            factor = amount(order.get('region_price_factor')) if region else Decimal(1)
            if factor is None or factor <= 0:
                raise ValueError('history_region_factor_missing')
            path = promotion_path(order, es_discount, used, templates)
            weight = current_net + es_discount
            if weight <= 0:
                # Zero-revenue observations have zero influence on the original amount-weighted formula.
                counts['zero_weight_orders'] += 1
                continue
            coupon_terms = [{k: templates[str(log['coupon_id'])].get(k) for k in
                ('mode_type', 'reduce', 'attain', 'max_reduce', 'is_open', 'type', 'time_effect', 'start_time', 'end_time', 'days', 'fetch_scene', 'product_type', 'site_id', 'game_id', '_current_active')} for log in used]
            counts['historical_coupon_currently_inactive'] += sum(t['_current_active'] is False for t in coupon_terms)
            identity = dict(denominator_basis='regional_regular', promotion_path_excludes_region=True,
                            promotion_path=path, coupon_eligibility_terms=coupon_terms)
            key = fingerprint(identity)
            sample = grouped.setdefault(key, dict(identity, weight_usd='0', orders=0))
            sample['weight_usd'] = str(Decimal(sample['weight_usd']) + weight)
            sample['orders'] += 1
            counts['matched'] += 1
            counts['points' if amount(order.get('points')) else 'coupon' if used else 'code' if order.get('discount_code') else 'automatic_or_none'] += 1
            if region:
                counts['region_matched'] += 1
            old_factors[str(factor)] += 1
            net += current_net
            discount += es_discount
            gross += weight
            before = amount(order.get('before_discount'))
            historical_paid = _historical_paid_lower_bound(order, used)
            residual = current_net - historical_paid
            residual_total += residual
            residual_min = residual if residual_min is None else min(residual_min, residual)
            if residual >= 0:
                counts['net_residual_nonnegative'] += 1
            else:
                counts['net_residual_negative'] += 1
                negative_sum += residual
                if residual < Decimal('-.02'):
                    counts['negative_residual_over_2c'] += 1
                if residual < Decimal('-.05'):
                    counts['negative_residual_over_5c'] += 1
                label = dict(currency=str(order.get('currency_code') or 'unknown'),
                    payment=str(order.get('paytype_display') or order.get('paytype') or 'unknown'),
                    promotion=path['kind'], status=str(order.get('status_format') or 'unknown'),
                    pay_status=str(order.get('pay_status') or 'unknown'))
                label = {k: v if len(v) <= 100 and not re.search(r'[@<>\r\n]|https?://', v) else 'unknown' for k, v in label.items()}
                group = negative_groups.setdefault(fingerprint(label), dict(label, orders=0, total_usd='0', minimum_usd='0'))
                group['orders'] += 1
                group['total_usd'] = str(Decimal(group['total_usd']) + residual)
                group['minimum_usd'] = str(min(Decimal(group['minimum_usd']), residual))
            trace.append({k: order.get(k) for k in ('order_no', 'pay_status', 'amount_usd_format', 'before_discount', 'discount', 'points', 'is_region_price', 'region_price_factor', 'region_price_lang_region_id')})
        except (ValueError, KeyError, InvalidOperation) as error:
            failures[str(error) if isinstance(error, ValueError) else type(error).__name__] += 1
    paths = [grouped[k] for k in sorted(grouped)]
    source = dict(provenance, live_trace_sha256=fingerprint(trace), coupon_logs_sha256=fingerprint(logs),
                  current_coupon_terms_sha256=fingerprint(templates), eligible_count=len(selected))
    complete = provenance.get('status') == 'complete' and not failures and counts['matched'] + counts['zero_weight_orders'] == len(selected) and gross > 0
    result = dict(status='verified' if complete else 'partial', period=provenance['period'], source_sha256=fingerprint(source),
        provenance=source, eligible_count=len(selected), coverage=dict(counts), failures=dict(failures),
        paths=paths, paths_sha256=fingerprint(paths), original_amount_weight_usd=str(gross),
        original_net_usd=str(net), original_discount_usd=str(discount),
        original_retained_ratio=str(net / gross) if gross else None,
        old_region_factor_counts=dict(old_factors), source_scope='global_pooled_actual_mix',
        application_scope='each_candidate_region_and_tier', projection='historical_eligibility_current_terms_projected',
        residual_semantics='Admin_net_minus_original_ROUND_UP_promotion_cash_lower_bound; not_assumed_payment_fees',
        original_net_amount_residual_usd=str(residual_total),
        residual_minimum_usd=str(residual_min) if residual_min is not None else None, negative_residual_total_usd=str(negative_sum),
        negative_residual_groups=[negative_groups[k] for k in sorted(negative_groups)],
        sufficient_promotion_lower_bound=complete and counts['net_residual_negative'] == 0,
        basis_lower_bound_sufficient=complete and counts['net_residual_negative'] == 0,
        observed_negative_residual_within_2c=complete and counts['negative_residual_over_2c'] == 0,
        original_basis_reconciliation='Original v15 N/(N+ES_discount) is preserved separately. Original historical paths use actual code percentage, actual coupon-log USD amount and actual points credit with engine ROUND_UP deduction; current expired-template none projection is never used to validate old N. Every historical replay cash amount must be <= original Admin N. Differences are explicit cash lower bounds, not invented fee functions.',
        points_contract=dict(points_per_usd='100', cap_ratio='.10', basis='actual_closed_seven_day_points_identity_and_existing_cart_cap'),
        promotion_paths_exclude_region=True, no_customer_or_order_identity_returned=True)
    if include_regions:
        regions = defaultdict(dict)
        for sn, pair in selected.items():
            if str(orders[sn].get('is_region_price')) == '1':
                regions[str(orders[sn].get('region_price_lang_region_id'))][sn] = pair
        result['region_layers'] = {region: build_replay(entries, orders, logs, templates,
            dict(provenance, eligible_count=len(entries), source_scope='actual_region_' + region), include_regions=False)
            for region, entries in regions.items()}
        for region, layer in result['region_layers'].items():
            layer.update(source_scope='actual_region_' + region, application_scope='same_region_or_explicit_projection')
    return result


def _customer_assignments(selected, orders, customer_keys=None):
    identities = {}
    assigned = {}
    known_flags = 0
    for sn in sorted(selected, key=lambda key: (str(selected[key][0].get('paidAt') or ''), key)):
        row = selected[sn][0]
        email = str(orders[sn].get('email') or '').strip().casefold()
        identity=(customer_keys or {}).get(sn)
        if identity is not None and not re.fullmatch(r'[a-f0-9]{64}',identity):
            raise ValueError('pricing_customer_hash_invalid')
        if identity is None and not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email):
            continue
        identity = identity or hashlib.sha256(email.encode()).hexdigest()
        identities[sn] = identity
        if row.get('customerType') in ('新客', '老客'):
            known_flags += 1
        if row.get('customerType') == '新客' and identity not in assigned:
            assigned[identity] = sn
    complete = len(identities) == len(selected) and known_flags == len(selected)
    return identities, assigned, dict(status='complete' if complete else 'partial',
        identity_known_orders=len(identities), backend_customer_flag_known_orders=known_flags,
        eligible_orders=len(selected), known_unique_customers=len(set(identities.values())),
        known_unique_new_customers=len(assigned), effective_new_customers=len(assigned) if complete else None,
        source_sha256=fingerprint(dict(identities=identities, assignments=assigned)),
        identity_basis='Admin_customer_email; payer_email_not_substituted; UID0_included',
        attribution='first_backend_flagged_new_order_per_email_in_this_window')


def _platform(order):
    if str(order.get('aid')) in PLATFORM_AIDS:
        return PLATFORM_AIDS[str(order['aid'])]
    # Old Xbox label was checked against native product pid163329277/aid21585.
    text = str(order.get('content') or '') + ' ' + str(order.get('show_game_pro') or '')
    found = [p for p, label in PLATFORMS.items() if label in text]
    # Earlier native orders used this server label before the PlayStation 4|5 rename.
    if '[PlayStation 5]' in html.unescape(re.sub(r'<[^>]*>', '', text)):
        found.append('PS')
    if 'Xbox Series X|S' in text:
        found.append('XBOX')
    found = list(set(found))
    return found[0] if len(found) == 1 else None


def _quantity(order):
    """Strict native K-coins item titles, checked against getOrderAdd.quantity (gift included)."""
    text = html.unescape(str(order.get('content') or ''))
    items = re.findall(r'<span\s+class=[\"\']?item[\"\']?\s*>(.*?)</span>', text, re.I | re.S)
    items = [line for item in items for line in re.split(r'<br\s*/?>', item, flags=re.I)
             if re.sub(r'<[^>]*>', '', line).strip()]
    if not items:
        return None
    totals = dict(purchase_k=Decimal(0), bonus_k=Decimal(0), delivered_k=Decimal(0))
    lines = []
    for item in items:
        title = re.sub(r'<[^>]*>', '', item).strip()
        match = re.fullmatch(r'[\s☑]*([\d,]+(?:\.\d+)?)\s*K\s+coins(?:\s*\+\s*([\d,]+(?:\.\d+)?)\s*K\s+Free)?\s*[x×]\s*(\d+)\s*=[^=]*', title, re.I)
        if not match:
            return None
        purchase = amount(match[1])
        bonus = amount(match[2]) if match[2] is not None else Decimal(0)
        count = int(match[3])
        if purchase is None or purchase <= 0 or bonus is None or count <= 0:
            return None
        line = dict(purchase_k=purchase * count, bonus_k=bonus * count, delivered_k=(purchase + bonus) * count)
        for key in totals:
            totals[key] += line[key]
        lines.append(dict(multiplier=count, **{k: str(v) for k, v in line.items()}))
    return dict(**{k: str(v) for k, v in totals.items()}, lines=lines,
                basis='native_historical_K_coins_title_times_num; gift_included_in_delivered_K')


def marketing_context(period):
    """Existing published data only; no range refresh, credentials, account rows or causal CAC."""
    try:
        from marketing_snapshot import PUBLISHED, projection
        # Published local model is currently 12.1 MB; the HTTP reply cap is not its file contract.
        raw = PUBLISHED.read_bytes()
        value = projection(json.loads(raw), dict(profile='FC27', **period), hashlib.sha256(raw).hexdigest())
    except (ImportError, OSError, ValueError, KeyError, TypeError) as error:
        return dict(status='unavailable', reason=type(error).__name__, attribution='cannot_allocate_incremental_CAC')
    project = cross_game = Decimal(0)
    complete = bool(value.get('ads_accounts'))
    for account in value.get('ads_accounts', []):
        campaigns = account.get('campaigns') or {}
        complete = complete and campaigns.get('calculation_complete') is True and campaigns.get('rejected_rows') == 0 and account.get('coverage', {}).get('query_range_complete') is True
        for row in campaigns.get('rows', []):
            cost = amount((row.get('metrics') or {}).get('cost'))
            if row.get('game_target') == 'FC27' and row.get('campaign_scope') == 'project':
                if cost is None:
                    complete = False
                else:
                    project += cost
            elif row.get('project_game') == 'FC27' and row.get('metric_scope') == 'cross_game':
                if cost is None:
                    complete = False
                else:
                    cross_game += cost
    return dict(status='fixed_context_available' if complete else 'partial_or_unavailable', period=period,
        fc_project_name_scoped_cost_usd=str(project) if complete else None,
        fc_project_cross_game_cost_usd=str(cross_game) if complete else None,
        fc_project_total_cost_usd=str(project + cross_game) if complete else None,
        Coins_attributed_cost_usd=None, incremental_CAC_usd=None, attribution='cannot_allocate_incremental_CAC',
        cost_scope='FC project fixed context; includes user-confirmed cross-game PMax; not allocated to Coins or region',
        source_sha256=value.get('source_sha256'), captured_at=value.get('captured_at'),
        source_rule_version=value.get('source_rule_version'), reason=value.get('reason'),
        traffic_context={key: {field: source.get(field) for field in ('status', 'coverage', 'metrics')} for key, source in value.get('sources', {}).items()},
        traffic_scope='whole-site background; GA newUsers are not effective new buyers')


def fulfillment_context(selected, orders, provenance):
    """Actual cached delivery rows for this paid cohort; measured throughput is not a capacity promise."""
    try:
        from channel_source import load_costs
        rows, source = load_costs()
    except (ImportError, OSError, ValueError, KeyError, TypeError) as error:
        return dict(status='unavailable', reason=type(error).__name__, promised_capacity_k_per_block=None)
    period = provenance['period']
    hours = Decimal((datetime.fromisoformat(period['end']) - datetime.fromisoformat(period['start'])).days + 1) * 24
    total = Decimal(0)
    matched = known = 0
    for row in rows:
        if str(row.get('sn')) not in selected or not period['start'] <= str(row.get('trade_at'))[:10] <= period['end']:
            continue
        matched += 1
        qty, gift = amount(row.get('qty')), amount(row.get('gift'))
        if qty is not None and gift is not None and qty >= 0 and gift >= 0:
            total += qty + gift
            known += 1
    return dict(status='observed_paid_cohort_throughput', period=period, rate_window_hours=6,
        observed_delivery_rows=matched, quantity_known_rows=known,
        observed_delivered_k=str(total) if known == matched and matched else None,
        observed_delivered_k_per_block=str(total / (hours / 6)) if known == matched and matched else None,
        promised_capacity_k_per_block=None, exact_remaining_backlog_k=None,
        outstanding_paid_orders=sum(pair[0].get('status') != '已完成' for pair in selected.values()),
        scope='same seven-day paid Coins cohort, actual delivery trade dates in period; excludes older-paid cohorts, not global capacity',
        source_generated_at=source.get('generatedAt'), source_period=source.get('period'), source_sha256=fingerprint(rows))


def _normal_order_queue(session):
    """Read only native Order status1/2, FC27 gid1322, main site; raw rows never leave memory."""
    from lxml import html as lxml_html
    normal = set()
    source_hashes = []
    counts = Counter()
    seen = set()
    for state, label in (('1', '新订单'), ('2', '交易中')):
        page = 1
        total_pages = None
        while True:
            status, text = session.get_order('/order/admin_order/index.html', status=state, page=str(page),
                start='', end='', **{'gid[]': '1322', 'source[]': 'www.mmoexp.com'})
            doc = lxml_html.fromstring(text)
            if status != 200 or doc.xpath('//input[@name="password"]'):
                raise ValueError('normal_Order_shared_session_unavailable')
            if not doc.xpath('//select[@name="gid[]"]/option[@value="1322"][@selected]'):
                raise ValueError('normal_Order_game_filter_unverified')
            tables = doc.xpath('//table[contains(@class,"table-list")]')
            if len(tables) != 1:
                raise ValueError('normal_Order_table_changed')
            page_numbers = [int(n) for link in doc.xpath('//*[contains(@class,"pagination")]//a/@href') for n in re.findall(r'[?&]page=(\d+)', link)]
            declared = max(page_numbers + [page])
            if total_pages is None:
                total_pages = declared
            if declared != total_pages:
                raise ValueError('normal_Order_pagination_changed')
            count = 0
            for tr in tables[0].xpath('.//tbody/tr'):
                cells = tr.xpath('./td')
                if tr.xpath('./td[@colspan]') or not cells:
                    continue
                if len(cells) != 13:
                    raise ValueError('normal_Order_columns_changed')
                merchant = ' '.join(cells[2].itertext())
                names = set(re.findall(r'D\d{18}', merchant))
                game = ' '.join(cells[3].itertext())
                labels = set(re.findall('新订单|交易中|问题单|再次发货|已完成|已暂停|已取消', ' '.join(cells[11].itertext())))
                identities = tr.xpath('.//input[@name="ids[]"]/@value')
                if len(names) != 1 or 'www.mmoexp.com' not in merchant or not re.search(r'FC\s*27', game, re.I) or labels != {label} or len(identities) != 1:
                    raise ValueError('normal_Order_scope_unverified')
                if identities[0] in seen:
                    raise ValueError('normal_Order_duplicate_page')
                seen.add(identities[0])
                normal.update(names)
                counts[label] += 1
                count += 1
            source_hashes.append(hashlib.sha256(text.encode()).hexdigest())
            if page == total_pages:
                break
            if not count or page >= 100:
                raise ValueError('normal_Order_incomplete_pages')
            page += 1
    return normal, dict(status='native_Order_status_1_2_verified', status_counts=dict(counts),
        scope='Order_gid1322_main_site_status1_new_and2_trading_only; excludes4_paused6_problem22_redelivery',
        source_sha256=fingerprint(source_hashes))


def active_backlog_context(session, pages):
    """User's normal-delivery queue only, across all payment dates; no problem-order investigation."""
    included = {'11': '已支付', '21': '验证·通过', '31': '发货·发货中'}
    excluded = {'12': 'Pending/未核正常交付', '22': '验证·未通过', '32': '联系买家/待客户动作',
                '33': '部分发货/非用户白名单', '34': '已交付', '4~8': '争议/调查/退款', '91': '问题订单', '11x/19x': '欺诈/删除'}
    try:
        from channel_source import apply_cost_overrides
        settings = apply_cost_overrides(dict(sources={}))
        rows = []
        for progress in (1, 2, 3):
            batch = pages(session, '/admin/order.Order/index', [('site_id', '=', '266'), ('gid', '=', '1327'),
                          ('progress', '=', str(progress))], 200)
            # Native index omits progress; verify via the shipped status enum, not a missing field.
            if any(str(r.get('site_id')) != '266' or str(r.get('gid')) != '1327' or int(r['status']) // 10 != progress for r in batch):
                raise ValueError('active_backlog_scope_invalid')
            rows.extend(batch)
        normal_order_names, order_source = _normal_order_queue(session)
    except (ImportError, OSError, ValueError, KeyError, TypeError) as error:
        return dict(status='unavailable', reason=str(error) if isinstance(error, ValueError) else type(error).__name__, gross_ordered_delivery_k=None,
                    included_statuses=included, excluded_statuses=excluded)
    counts = Counter()
    total = Decimal(0)
    by_status = {}
    for row in rows:
        if str(row.get('pay_status')) != '1' or str(row.get('status')) not in included:
            continue
        if str(row.get('order_no')) not in normal_order_names:
            counts['excluded_not_Order_normal_1_2'] += 1
            continue
        test = settings.get('testOrders', {}).get(str(row.get('order_no')))
        if test and str(test.get('gid')) == '1327' and amount(test.get('salesUsd')) == amount(row.get('amount_usd_format')):
            counts['excluded_test'] += 1
            continue
        quantity = _quantity(row)
        if quantity is None:
            counts['unmapped_Coins_title' if 'coins' in str(row.get('content')).lower() else 'non_Coins_product'] += 1
            continue
        counts['active_Coins_orders'] += 1
        delivered = Decimal(quantity['delivered_k'])
        total += delivered
        group = by_status.setdefault(str(row['status']), dict(orders=0, gross_ordered_delivery_k='0'))
        group['orders'] += 1
        group['gross_ordered_delivery_k'] = str(Decimal(group['gross_ordered_delivery_k']) + delivered)
    return dict(status='normal_delivery_gross_quantity_upper_estimate', checked_at=datetime.now(timezone.utc).isoformat(),
        gross_ordered_delivery_k=str(total), exact_remaining_backlog_k=None, counts=dict(counts), by_status=by_status,
        included_statuses=included, excluded_statuses=excluded,
        scope='all_dates_site266_FC27_paid_normal_delivery_K_coins; historical_order_gifts_included',
        order_status_intersection=order_source, pause_filter='native_Order_only1_new2_trading;4_paused6_problem_not_in_normal_queue',
        partial_delivery='not_subtracted; gross_order_K_is_initial_remaining_upper_estimate',
        source_sha256=fingerprint(dict(rows=rows, test_source=settings.get('sources', {}).get('accounting'), included=included)))


def demand_snapshot(selected, orders, storefront, provenance):
    period = provenance['period']
    start = datetime.fromisoformat(period['start'])
    end = datetime.fromisoformat(period['end']) + timedelta(days=1)
    window_hours = Decimal(str((end - start).total_seconds())) / 3600
    rate_window_hours = Decimal(6)
    if window_hours <= 0:
        raise ValueError('business_rate_window_invalid')
    blocks = window_hours / rate_window_hours
    buckets = defaultdict(dict)
    region_buckets = defaultdict(dict)
    known_platform = known_quantity = 0
    quantities = {sn: _quantity(orders[sn]) for sn in selected}
    known_quantity = sum(q is not None for q in quantities.values())
    identities, new_assignments, customer_coverage = _customer_assignments(selected, orders)
    for sn, pair in selected.items():
        order = orders[sn]
        platform = _platform(order)
        if not platform:
            continue
        known_platform += 1
        if str(order.get('is_region_price')) == '1':
            region_buckets[(str(order.get('region_price_lang_region_id')), platform)][sn] = pair
        else:
            buckets[platform][sn] = pair
    groups = {}
    for group, entries in buckets.items():
        metrics = summarize(entries)
        platform = group
        complete_quantity = all(quantities[sn] is not None for sn in entries)
        quantity_totals = {key: sum((Decimal(quantities[sn][key]) for sn in entries if quantities[sn] is not None), Decimal(0)) for key in ('purchase_k', 'bonus_k', 'delivered_k')}
        groups[group] = dict(observed_orders_per_block=str(Decimal(len(entries)) / blocks),
            orders_per_block=str(Decimal(len(entries)) / blocks) if complete_quantity else None,
            rate_window_hours=6, observed_window_hours=str(window_hours),
            reference_regular_usd=str(storefront['rows'][platform]['package_usd']),
            observed_net_usd_per_order=str(Decimal(metrics['net_paid_usd']) / len(entries)) if metrics['net_paid_usd'] is not None else None,
            delivered_k_per_order=str(quantity_totals['delivered_k'] / len(entries)) if complete_quantity else None,
            target_revenue_per_order_usd=str(Decimal(metrics['net_paid_usd']) / len(entries)) if complete_quantity and metrics['net_paid_usd'] is not None else None,
            quantity_totals={k: str(v) for k, v in quantity_totals.items()}, quantity_known_orders=sum(quantities[sn] is not None for sn in entries),
            new_customer_ratio=str(Decimal(sum(sn in entries for sn in new_assignments.values())) / len(entries)) if customer_coverage['status'] == 'complete' else None,
            new_customer_order_ratio=metrics['new_customer_order_ratio'], metrics=metrics,
            new_customer_ratio_basis='unique_backend_flagged_new_email_first_order_per_window',
            forecast_status='observed_rate_AOV_quantity_with_central_elasticity_prior' if complete_quantity else 'quantity_projection_not_available')
    observed_segments = []
    for (region, platform), entries in sorted(region_buckets.items()):
        metrics = summarize(entries)
        complete_quantity = all(quantities[sn] is not None for sn in entries)
        delivered = sum((Decimal(quantities[sn]['delivered_k']) for sn in entries if quantities[sn]), Decimal(0))
        factors = {str(orders[sn].get('region_price_factor')) for sn in entries}
        net = amount(metrics['net_paid_usd'])
        discount = amount(metrics.get('actual_discount_usd'))
        observed_segments.append(dict(region_id=int(region), platform=platform,
            observed_orders_per_block=str(Decimal(len(entries)) / blocks),
            orders_per_block=str(Decimal(len(entries)) / blocks) if complete_quantity else None,
            target_revenue_per_order_usd=str(net / len(entries)) if net is not None else None,
            delivered_k_per_order=str(delivered / len(entries)) if complete_quantity else None,
            retained_ratio=str(net / (net + discount)) if net is not None and discount is not None and net + discount > 0 else None,
            reference_coefficient=next(iter(factors)) if len(factors) == 1 else None,
            reference_basis='current_regional_public_100K_reference_must_be_attached_by_sources; historical_factor_for_crosscheck_only',
            rate_window_hours=6, observed_window_hours=str(window_hours),
            new_customer_ratio=str(Decimal(sum(sn in entries for sn in new_assignments.values())) / len(entries)) if customer_coverage['status'] == 'complete' else None,
            metrics=metrics))
    return dict(status='observed_rate_quantity_partial_platform' if known_platform < len(selected) else 'observed_rate_quantity_available', version='fc27-real-business-source-platform-v2',price_scope_contract='fc27_three_platform_v1',
        rate_window_hours=6, observed_window_hours=str(window_hours), period=period,
        groups=groups, segments=[], observed_segments=observed_segments, summary=dict(summarize(selected), **customer_coverage),
        coverage=dict(eligible_orders=len(selected), platform_known_orders=known_platform, quantity_known_orders=known_quantity,
                      advertising='not_loaded_not_assumed_zero', customer_identity=customer_coverage),
        source_sha256=fingerprint(dict(provenance=provenance, quantities=quantities, customer_source=customer_coverage['source_sha256'])), missing_context=(['verified_historical_delivery_quantity'] if known_quantity < len(selected) else []) + ['causal_elasticity', 'same_scope_advertising_attribution'],
        scope='groups_exclude_observed_region_orders; observed_segments_are_disjoint; no platform apportionment',
        allocation=dict(global_group_orders=sum(len(entries) for entries in buckets.values()),
            regional_segment_orders=sum(len(entries) for entries in region_buckets.values()),
            platform_unallocated_orders=len(selected) - known_platform),
        forecast_basis='actual_paid_order_rate_and_mixed_order_AOV_plus_delivery_K; current_100K_price_anchor; elasticity_prior_not_causal_fit')


def _amount_mix(selected, provenance, *, history_window_contract=None):
    pairs = [(amount(r.get('salesUsd')), amount(es.get('discount_usd'))) for r, es in selected.values()]
    known = [(n, d) for n, d in pairs if n is not None and d is not None and n >= 0 and d >= 0]
    net, discount = (sum((p[i] for p in known), Decimal(0)) for i in (0, 1))
    gross = net + discount
    body = dict(status='available' if provenance.get('status') == 'complete' and len(known) == len(selected) else 'partial',
        observed_orders=len(known), eligible_orders=len(selected), net_order_usd=str(net), actual_discount_usd=str(discount),
        undiscounted_order_usd=str(gross), retained_ratio=str(net / gross) if gross else None,
        period=provenance['period'], source_times=dict(orders=provenance.get('source_generated_at')),
        source_coverage=dict(ES_complete=provenance.get('ES_complete'), missing_product_identity=provenance.get('missing_product_identity')),
        population='identified main-site Coins paid nonrefund nonfraud nontest orders; all platforms combined',
        formula='sum(Admin order USD) / sum(Admin order USD + matched ES actual discount USD)',
        canonical_archive_sha256=provenance.get('canonical_archive_sha256'), ES_source_sha256=provenance.get('ES_source_sha256'))
    if history_window_contract is not None:body['history_window_contract']=history_window_contract
    return dict(body, sha256=fingerprint(body))


def _platform_cohorts(selected, orders):
    groups={p:{} for p in PLATFORMS};unknown=0
    for identity,pair in selected.items():
        platform=_platform(orders.get(identity) or {})
        if platform is None:unknown+=1
        else:groups[platform][identity]=pair
    return groups,unknown


def historical_mix(selected, provenance, *, orders=None, history_window_contract=None):
    """Native platform identity, never Console pooling or amount-based allocation."""
    if orders is None:raise ValueError('pricing_history_platform_identity_required')
    from .financial import HISTORY_PLATFORM_CONTRACT,HISTORY_WINDOW_CONTRACT
    window=history_window_contract or HISTORY_WINDOW_CONTRACT
    groups,unknown=_platform_cohorts(selected,orders)
    coverage=dict(ES_complete=provenance.get('ES_complete'),missing_product_identity=provenance.get('missing_product_identity'),
        eligible_orders=len(selected),classified_orders=len(selected)-unknown,unknown_platform_orders=unknown,
        platform_identity_complete=unknown==0,by_platform_orders={p:len(rows) for p,rows in groups.items()})
    children={}
    for platform,entries in groups.items():
        child=_amount_mix(entries,provenance,history_window_contract=window)
        child.pop('sha256')
        child.update(platform=platform,population='identified '+platform+' main-site Coins paid nonrefund nonfraud nontest orders',
            source_coverage=dict(coverage,eligible_orders=len(entries),classified_orders=len(entries)))
        if not entries:
            child.update(status='unavailable',net_order_usd=None,actual_discount_usd=None,undiscounted_order_usd=None,retained_ratio=None)
        elif unknown:child['status']='partial'
        child['sha256']=fingerprint(child);children[platform]=child
    aggregate=_amount_mix(selected,provenance,history_window_contract=window)
    aggregate={key:aggregate[key] for key in ('observed_orders','eligible_orders','net_order_usd','actual_discount_usd','undiscounted_order_usd')}
    body=dict(platform_contract=HISTORY_PLATFORM_CONTRACT,history_window_contract=window,period=provenance['period'],
        status='available' if not unknown and all(v['status']=='available' for v in children.values()) else 'partial',
        by_platform=children,aggregate=aggregate,source_coverage=coverage,
        source_times=dict(orders=provenance.get('source_generated_at')),
        canonical_archive_sha256=provenance.get('canonical_archive_sha256'),ES_source_sha256=provenance.get('ES_source_sha256'))
    return dict(body,sha256=fingerprint(body))


def platform_replay(selected,orders,logs,templates,provenance,mix):
    groups,_=_platform_cohorts(selected,orders)
    replay={}
    for platform,entries in groups.items():
        value=build_replay(entries,orders,logs,templates,provenance)
        value.update(platform=platform,source_scope='actual_platform_'+platform,
            original_mix_sha256=mix['by_platform'][platform]['sha256'],history_window_contract=mix['history_window_contract'])
        value['points_contract']['basis']='actual_d9_d2_eight_day_points_identity_and_existing_cart_cap'
        replay[platform]=value
    return dict(platform_contract=mix['platform_contract'],by_platform=replay,period=mix['period'],
        status='verified' if all(v['status']=='verified' for v in replay.values()) else 'partial',
        original_mix_sha256=mix['sha256'],source_sha256=fingerprint({p:v['source_sha256'] for p,v in replay.items()}),
        provenance=dict(provenance),history_window_contract=mix['history_window_contract'])


def historical_attachment(selected, orders, logs, provenance, observed_at):
    """Private snapshot attachment only. Never print or expose these anonymous order rows."""
    from .financial import instant
    rows, counts, gaps = [], Counter(), Counter()
    totals = defaultdict(Decimal)
    for sn, (archived, es) in selected.items():
        order = orders.get(sn) or {}
        coverage = []
        quantity = _quantity(order)
        platform = _platform(order)
        before, paid = amount(order.get('before_discount')), amount(order.get('amount_usd_format'))
        if paid != amount(archived.get('salesUsd')):
            coverage.append('Admin_archive_paid_amount_mismatch')
            paid = None
        try:
            paid_at = instant(archived['paidAt']).isoformat()
        except (KeyError, ValueError):
            paid_at = None
            coverage.append('historical_paid_time_missing')
        try:
            created_at = _native_created_at(order).isoformat()
        except ValueError:
            created_at = None
            coverage.append('native_creation_epoch_display_missing_or_mismatch')
        regional = str(order.get('is_region_price')) == '1'
        factor = amount(order.get('region_price_factor')) if regional else Decimal(1)
        region = amount(order.get('region_price_lang_region_id')) if regional else Decimal(0)
        region_id = int(region) if region is not None and region >= 0 and region == int(region) else None
        if regional and (not region_id or factor is None or factor <= 0):
            coverage.append('historical_region_identity_or_factor_missing')
            region_id = None
        revenue_cny = amount(order.get('amount_rmb_format'))
        cost_cny = amount(archived.get('costCny'))
        delivery_rows = amount(archived.get('deliveryRows')) or Decimal(0)
        actual_cost = (archived.get('status') == '已完成' and cost_cny is not None and cost_cny >= 0
                       and (delivery_rows > 0 or archived.get('zeroCost') is True))
        if not actual_cost:
            cost_cny = None
            coverage.append('historical_actual_Order_cost_CNY_missing_or_not_completed')
        if revenue_cny is None or revenue_cny < 0:
            revenue_cny = None
            coverage.append('current_Admin_CNY_revenue_snapshot_missing')
        # These are actual historical deductions, never invented fixed-coupon terms.
        used = [logs.get(str(c['id'])) for c in archived.get('coupons', [])]
        coupon_values = [amount(log.get('discount_amount')) if log else None for log in used]
        coupon = sum(coupon_values, Decimal(0)) if all(v is not None and v >= 0 for v in coupon_values) else None
        percent, points, discount = amount(order.get('discount')), amount(order.get('points')), amount(es.get('discount_usd'))
        no_promotion = percent == 100 and points == 0 and coupon == 0 and discount == 0
        path = dict(kind='none') if no_promotion else None
        if path is None:
            coverage.append('historical_counterfactual_promotion_terms_version_missing')
        if not quantity:coverage.append('historical_native_quantity_missing')
        if not platform:coverage.append('historical_platform_identity_missing')
        if before is None or before < 0:coverage.append('historical_regional_regular_USD_missing')
        coverage.extend(('historical_USD_CNY_FX_missing_cost_USD_unknown','historical_price_version_and_window_missing'))
        original = dict(regular_usd=str(before) if before is not None else None,
            retained_percent=str(percent) if percent is not None else None,
            actual_coupon_discount_usd=str(coupon) if coupon is not None else None,
            actual_points_credit_usd=str(points / POINTS_PER_USD) if points is not None else None,
            actual_ES_discount_usd=str(discount) if discount is not None else None,
            basis='observed_original_amount_deductions_only; not_counterfactual_coupon_or_points_terms')
        row = dict(order_key=hashlib.sha256(('site266:FC27:Coins:' + sn).encode()).hexdigest(),
            paid_at=paid_at, created_at=created_at, available_at=observed_at.isoformat(),
            base_k=quantity['purchase_k'] if quantity else None, bonus_k=quantity['bonus_k'] if quantity else None,
            single_line_unit_purchase=bool(quantity and len(quantity['lines']) == 1
                                           and quantity['lines'][0]['multiplier'] == 1),
            delivered_k=quantity['delivered_k'] if quantity else None, platform=platform, region_id=region_id,
            original_region_factor=str(factor) if factor is not None else None,
            regular_usd=str(before) if before is not None else None, paid_usd=str(paid) if paid is not None else None,
            regular_price_basis='actual_Admin_before_discount_regional_regular_USD; region_already_included',
            revenue_cny=str(revenue_cny) if revenue_cny is not None else None,
            cost_cny=str(cost_cny) if cost_cny is not None else None,
            actual_cny_gross=str(revenue_cny - cost_cny) if revenue_cny is not None and cost_cny is not None else None,
            cost_usd=None, historical_fx=None,
            cny_basis='current_Admin_amount_rmb_format_snapshot_minus_same_order_Order_historical_actual_cost_CNY; not_USD_settlement',
            promotion_path=path, actual_promotion_reconstruction=original,
            price_version=None, price_window_id=None, package_retained_ratio=None,
            refund_usd='0', paid_is_net_of_refunds=False, status=archived.get('status'),
            coverage=coverage, source_sha256=fingerprint(dict(canonical=provenance['canonical_archive_sha256'],
                ES=provenance['ES_source_sha256'], original=original, paid_usd=str(paid), revenue_cny=str(revenue_cny),
                cost_cny=str(cost_cny), quantity=quantity, platform=platform, region_id=region_id)))
        rows.append(row)
        counts['orders'] += 1
        for field in ('paid_at','created_at','base_k','platform','regular_usd','paid_usd','revenue_cny','cost_cny','actual_cny_gross','promotion_path'):
            counts[field + '_known'] += row[field] is not None
        gaps.update(coverage)
        if paid is not None:totals['net_paid_usd'] += paid
        if revenue_cny is not None and cost_cny is not None:
            totals['covered_Admin_snapshot_revenue_cny'] += revenue_cny
            totals['covered_historical_Order_cost_cny'] += cost_cny
            totals['covered_actual_cny_gross'] += revenue_cny - cost_cny
    metadata = dict(status='partial', period=provenance['period'], coverage=dict(counts), gaps=dict(gaps),
        totals={key:str(value) for key,value in totals.items()}, available_at=observed_at.isoformat(),
        availability_basis='these_Admin_and_cost_facts_verified_at_current_collection; never_backdated_to_payment_time',
        longer_window_coverage='only_this_exact_period; 14d_28d_month_require_additional_original_archives_and_traces',
        original_mix_sha256=historical_mix(selected, provenance, orders=orders)['sha256'],
        canonical_archive_sha256=provenance['canonical_archive_sha256'], ES_source_sha256=provenance['ES_source_sha256'],
        privacy='anonymous_rows_for_private_snapshot_only; no_customer_identifiers_or_raw_order_numbers')
    metadata['source_sha256'] = fingerprint(dict(rows=rows, provenance=provenance))
    return rows, metadata


def _today_summary(session, pages, now):
    from coins_evidence import CoinsEvidence, es_metadata, GOLD
    from channel_source import apply_cost_overrides
    today = now.astimezone(TZ).date().isoformat()
    period = dict(start=today, end=today)
    reader = CoinsEvidence()
    meta, coverage = es_metadata(today, today, reader.archive)
    if not meta:
        return dict(status='unavailable', period=period, net_paid_usd=None, reason='today_exact_Coins_identity_archive_missing',
                    source_sha256=coverage.get('source_sha256'))
    rows = pages(session, '/admin/order.Order/index', [('site_id', '=', '266'), ('gid', '=', '1327'),
                 ('paytime', 'RANGE', today + ' 00:00:00,' + now.astimezone(TZ).strftime('%Y-%m-%d %H:%M:%S'))], 100)
    settings = apply_cost_overrides(dict(sources={}))
    selected, missing = {}, 0
    for row in rows:
        if str(row.get('site_id')) != '266' or str(row.get('gid')) != '1327':
            raise ValueError('today_native_scope_invalid')
        if str(row.get('pay_status')) != '1' or str(row.get('status_format') or '').startswith('已退款') or str(row.get('status_format') or '').replace(' ', '').replace('·', '') == '验证未通过':
            continue
        sn = str(row.get('order_no'))
        test = settings.get('testOrders', {}).get(sn)
        if test and str(test.get('gid')) == '1327' and amount(test.get('salesUsd')) == amount(row.get('amount_usd_format')):
            continue
        info = meta.get(hashlib.sha256(sn.encode()).hexdigest())
        if not info:
            missing += 1
            continue
        if info['product'] == GOLD:
            selected[sn] = (dict(salesUsd=row.get('amount_usd_format'), status=row.get('status_format')), info)
    result = summarize(selected)
    complete = coverage['complete'] and missing == 0
    return dict(status='complete' if complete else 'partial', period=period,
        net_paid_usd=result['net_paid_usd'] if complete else None, known_net_paid_usd=result['net_paid_usd'],
        eligible_known_orders=len(selected), missing_product_identity=missing,
        source_sha256=fingerprint(dict(Admin_rows=rows, ES_source_sha256=coverage['source_sha256'])))


def _native_created_at(order):
    """Require independent native epoch/display agreement; payment time is never creation time."""
    epoch = amount(order.get('timestamp'))
    display = re.sub(r'<[^>]*>', '', str(order.get('timestamp_format') or '')).strip()
    if epoch is None or epoch < 1000000000 or epoch > 100000000000:
        raise ValueError('native_created_epoch_missing')
    created = datetime.fromtimestamp(float(epoch), timezone.utc)
    formatted = None
    for pattern in ('%Y-%m-%d %H:%M:%S', '%y-%m-%d %H:%M:%S'):
        try:
            formatted = datetime.strptime(display, pattern).replace(tzinfo=TZ)
            break
        except ValueError:
            pass
    if formatted is None or abs((created - formatted).total_seconds()) > 1:
        raise ValueError('native_created_epoch_display_mismatch')
    return created


def _window_instant(value):
    instant = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    if instant.tzinfo is None:
        raise ValueError('price_window_timezone_missing')
    return instant


def _window_base_group(action, platform):
    from .platforms import action_key
    return platform if 'curves' in action else action_key(action, platform)


def _window_group(window, order, platform):
    group = _window_base_group(window['action'], platform)
    region = str(order.get('region_price_lang_region_id')) if str(order.get('is_region_price')) == '1' else None
    mutable = window.get('mutable_resources') or []
    key = region + ':' + platform if region else group
    if platform not in window.get('platforms', []) or not ('base:' + group in mutable or region and 'region:' + key in mutable):
        return None
    return key


def _window_end(window, group, windows, now, *, platform=None):
    from .platforms import native_resources,groups_for
    # Physical dependencies decode the original record, including old Console
    # windows; a later native PS change must close its old combined exposure.
    platforms=(platform,) if platform is not None else (group.rsplit(':',1)[1],) if ':' in group else groups_for(window)[group]
    dependencies = {'base:' + platform for platform in platforms}
    if ':' in group:
        dependencies.add('region:' + group)
    ends = [now]
    resource_closures = window.get('resource_closed_at')
    if resource_closures is not None:
        ends += [_window_instant(value) for key, value in resource_closures.items() if dependencies.intersection(native_resources([key])) and value]
    elif window.get('closed_at'):
        ends.append(_window_instant(window['closed_at']))
    # A later price change affects the group's effective price even when it owns another dependency.
    opened = _window_instant(window['opened_at'])
    ends += [_window_instant(other['opened_at']) for other in windows
             if _window_instant(other['opened_at']) > opened and dependencies.intersection(native_resources(other.get('mutable_resources', [])))]
    return min(ends)


def _window_curve(action, platform):
    from .price_curve import read_curve, CATALOGUE_ORIGIN_FIELD, EDITOR_CATALOGUE_ORIGIN
    from .admin_readback import PLATFORM_AID, GID_FC27, MID_FC27_COINS, SITE_MAIN
    curves = action.get('curves')
    curve = curves.get(platform) if isinstance(curves, dict) else None
    if not isinstance(curve, dict):
        raise ValueError('window_frozen_curve_missing')
    checked = read_curve(curve['native_payload'], curve['identity'], curve['native_contract'])
    if (curve.get('compilation_status') == 'EDITOR_CANDIDATE'
            or checked['native_contract'].get(CATALOGUE_ORIGIN_FIELD) == EDITOR_CATALOGUE_ORIGIN):
        raise ValueError('window_curve_saved_tier_unverified')
    identity = checked['identity']
    if (identity['aid'] != PLATFORM_AID.get(platform) or identity['site_id'] != SITE_MAIN
            or identity['gid'] != GID_FC27 or identity['mid'] != MID_FC27_COINS):
        raise ValueError('window_curve_scope_mismatch')
    return checked


def _window_decision_key(window, platform, actual_key):
    mapping = (window.get('curve_confirmations') or {}).get(platform) or {}
    target = (window.get('decision_curve_keys') or {}).get(platform)
    if (target and mapping.get('operation_id') and mapping.get('target_curve_key') == target
            and mapping.get('actual_site266_curve_key') == actual_key
            and mapping.get('basis') == 'full_prices_and_tier_specs_readback'):
        return target
    return None


def _window_regular(window, action, order, platform, quantity):
    if 'curves' in action:
        from .price_curve import quote_native
        curve = _window_curve(action, platform)
        if str(order.get('gid')) != curve['identity']['gid']:
            raise ValueError('window_curve_order_game_mismatch')
        if str(order.get('is_region_price')) == '1':
            raise ValueError('window_curve_region_quote_unverified')
        if len(quantity['lines']) != 1:
            raise ValueError('window_curve_multiline_quote_unverified')
        line = quantity['lines'][0]
        count = line['multiplier']
        quote = quote_native(curve, dict(purchase_k=str(Decimal(line['purchase_k']) / count),
            promised_bonus_k=str(Decimal(line['bonus_k']) / count), multiplier=count,
            site_id=str(order.get('site_id')), currency='USD',
            region_id=order.get('region_price_lang_region_id') if str(order.get('is_region_price')) == '1' else None))
        if quote['catalogue_status'] != 'saved_tier' or quote.get('regular_usd') is None:
            raise ValueError('window_curve_saved_tier_unverified')
        return Decimal(quote['regular_usd'])
    from .engine import render
    from .platforms import action_key
    group = action_key(action,platform)
    region = str(order.get('region_price_lang_region_id')) if str(order.get('is_region_price')) == '1' else None
    coefficient = action.get('region_coefficients', {}).get(region + ':' + platform) if region else '1'
    if coefficient is None:
        raise ValueError('window_region_price_trace_missing')
    tiers = window['catalog'][platform]['tiers']
    total = Decimal(0)
    for line in quantity['lines']:
        count = Decimal(line['multiplier'])
        purchase, bonus = Decimal(line['purchase_k']) / count, Decimal(line['bonus_k']) / count
        matches = [tier for tier in tiers if amount(tier.get('base_k')) == purchase and amount(tier.get('bonus_k')) == bonus]
        if len(matches) != 1:
            # Current shipped blur() uses the next tier's rounded derived unit, max with regional unit.
            # Only the verified all-100%-retained catalog is reconstructed here; other terms stay explicit gaps.
            ordered = sorted(tiers, key=lambda tier: Decimal(tier['base_k']))
            if bonus != 0 or purchase != purchase.to_integral_value() or purchase < Decimal(window['catalog'][platform].get('min_custom_k', ordered[0]['base_k'])) or purchase > Decimal(ordered[-1]['base_k']) * 100 or any(Decimal(t['base_k']) == purchase for t in ordered) or any(Decimal(t['retained_ratio']) != 1 for t in ordered):
                raise ValueError('native_custom_or_historical_tier_price_trace_pending')
            next_tier = next((tier for tier in ordered if Decimal(tier['base_k']) > purchase), ordered[-1])
            unit = Decimal(action['base_prices'][group]) / 100
            regional_unit = unit * Decimal(coefficient)
            derived = (Decimal(render(unit, next_tier, coefficient)['exact_regular_usd']) / Decimal(next_tier['base_k'])).quantize(Decimal('.00001'), rounding=ROUND_HALF_UP)
            total += (max(regional_unit, derived) * purchase).quantize(Decimal('.01'), rounding=ROUND_HALF_UP) * count
        else:
            total += Decimal(render(Decimal(action['base_prices'][group]) / 100, matches[0], coefficient)['regular_usd']) * count
    return total


def attach_window_customers(outcomes, bound_customers, orders, archived, customer_keys, shared_customers=None):
    customer_rows = {sn: archived[sn] for sn in bound_customers if archived.get(sn)}
    if shared_customers is not None:
        flags, proof = shared_customers
        for sn, flag in flags.items():
            if sn in bound_customers:
                prior = (customer_rows.get(sn) or [{}])[0]
                customer_rows[sn] = [dict(prior, customerType=flag, paidAt=orders[sn]['paytime'])]
    identities, assignments, coverage = _customer_assignments(customer_rows, orders, customer_keys)
    if len(customer_rows) != len(bound_customers):
        coverage['status'] = 'partial'
        coverage['missing_archive_orders'] = len(bound_customers) - len(customer_rows)
    for sn, index in bound_customers.items():
        row = (customer_rows.get(sn) or [{}])[0]
        identity = identities.get(sn)
        outcomes[index].update(customer_key=identity,
            new_customer=(assignments.get(identity) == sn) if identity and row.get('customerType') in ('新客','老客') else None)
    if shared_customers is not None:
        coverage['shared_es'] = dict(proof,
            matched_flags=sum(sn in bound_customers and flag is not None for sn, flag in flags.items()),
            flag_conflicts=sum(sn in bound_customers and flag is None for sn, flag in flags.items()))
        coverage['source_sha256'] = fingerprint(dict(customer_coverage=coverage['source_sha256'], shared_es=coverage['shared_es']))
    return coverage


def bind_price_windows(orders, windows, now, *, archived=None, coupon_logs=None, query_complete=True,customer_keys=None,shared_order_facts=None, shared_customers=None):
    """Server-local anonymous settlement records and window aggregates, never customer identities."""
    from .engine import replay_promotion
    from .platforms import action_key
    archived, coupon_logs = archived or {}, coupon_logs or {}
    orders_by_id = {str(o['order_no']): o for o in orders if o.get('order_no')}
    bound_customers = {}
    valid = [w for w in windows if w.get('origin') in OBSERVED_PRICE_WINDOWS and w.get('mode') == 'production']
    coverage = Counter()
    failures = Counter()
    blocked_windows = set()
    unscoped_time_gaps = False
    blocked_groups = set()
    gap_events = []
    counts = Counter()
    settlements = []
    actual_outcomes = []
    source = fingerprint(dict(orders=orders, windows=valid, coupon_logs=coupon_logs, as_of=now.isoformat()))
    for order in orders:
        quantity = _quantity(order)
        if quantity is None:
            if 'coins' not in str(order.get('content') or '').lower():
                continue
            failures['native_Coins_quantity_missing'] += 1
        try:
            created = _native_created_at(order)
        except ValueError as error:
            failures[str(error)] += 1
            unscoped_time_gaps = True
            blocked_windows.update(w['operation_id'] for w in valid)
            continue
        active = [w for w in valid if _window_instant(w['opened_at']) <= created < now
                  and (not w.get('closed_at') or created < _window_instant(w['closed_at']))]
        if not active:
            coverage['created_outside_price_windows'] += 1
            continue
        gap_amount = amount(order.get('amount_usd_format'))
        gap_usd = str(gap_amount) if gap_amount is not None and gap_amount >= 0 else None
        platform = _platform(order)
        matches = []
        for window in active:
            if not platform:
                blocked_windows.add(window['operation_id'])
                gap_events.append(dict(price_window_id=window['operation_id'], group=None, occurred_at=created.isoformat(), reason='unknown_platform', amount_usd=gap_usd))
                continue
            group = _window_group(window, order, platform)
            if group is None or created >= _window_end(window, group, valid, now,platform=platform):
                continue
            if quantity is None:
                blocked_groups.add((window['operation_id'], group))
                gap_events.append(dict(price_window_id=window['operation_id'], group=group, occurred_at=created.isoformat(), reason='unknown_quantity', amount_usd=gap_usd))
                continue
            try:
                regular = _window_regular(window, window['action'], order, platform, quantity)
                observed_regular = amount(order.get('before_discount'))
                price_matches = (regular == observed_regular if 'curves' in window['action'] else
                                 abs(regular - observed_regular) <= Decimal('.01'))
                if price_matches:
                    matches.append((window, group, regular))
                else:
                    failures['actual_regular_price_not_window_price'] += 1
                    blocked_groups.add((window['operation_id'],group))
                    gap_events.append(dict(price_window_id=window['operation_id'], group=group, occurred_at=created.isoformat(), reason='price_mismatch', amount_usd=gap_usd))
            except (ValueError, KeyError, TypeError, InvalidOperation) as error:
                failures[str(error) if isinstance(error, ValueError) else type(error).__name__] += 1
                blocked_groups.add((window['operation_id'],group))
                gap_events.append(dict(price_window_id=window['operation_id'], group=group, occurred_at=created.isoformat(), reason='price_trace_unknown', amount_usd=gap_usd))
        if quantity is None:
            continue
        if len(matches) != 1:
            coverage['unbound_or_ambiguous_orders'] += 1
            blocked_groups.update((w['operation_id'],group) for w,group,_ in matches)
            gap_events.extend(dict(price_window_id=w['operation_id'], group=group, occurred_at=created.isoformat(), reason='ambiguous_binding', amount_usd=gap_usd) for w,group,_ in matches)
            continue
        window, group, regular = matches[0]
        excluded_state=str(order.get('status')) in ('22','111','112','191')
        if excluded_state or str(order.get('pay_status')) != '1' or str(order.get('status_format') or '').startswith('已退款'):
            failures['refund_or_unpaid_requires_native_USD_reconciliation'] += 1
            reason='excluded_native_order_state' if excluded_state and not str(order.get('status_format') or '').startswith('已退款') else 'refund_or_unpaid'
            gap_events.append(dict(price_window_id=window['operation_id'], group=group, occurred_at=created.isoformat(), reason=reason, amount_usd=gap_usd))
            continue
        coverage['created_and_actual_price_uniquely_bound'] += 1
        # Original combined learning stops at its combined exposure boundary;
        # real Xbox outcomes can remain bound after only PS has changed price.
        if created < _window_end(window,group,valid,now):counts[(window['operation_id'], group)] += 1
        sn = str(order['order_no'])
        net = amount(order.get('amount_usd_format'))
        old = (archived.get(sn) or [None])[0]
        contribution = None
        if old and net is not None:
            cost, cny = amount(old.get('costCny')), amount(old.get('saleCny'))
            # Order shipping CNY margin is authoritative; Admin display CNY can use another FX rounding.
            if old.get('status') == '已完成' and cost is not None and cost >= 0 and cny is not None and cny > 0 and amount(old.get('salesUsd')) == net:
                contribution = str((cny - cost) * net / cny)
        actual_outcomes.append(dict(order_key=hashlib.sha256(('FC27:266:' + sn).encode()).hexdigest(),
            price_window_id=window['operation_id'], group=_window_base_group(window['action'], platform), price_group=group, platform=platform, occurred_at=created.isoformat(),
            actual_net_usd=str(net) if net is not None else None, actual_contribution_usd=contribution,
            coupon_present=bool(coupon_logs.get(sn)), cost_status='same_order_confirmed' if contribution is not None else 'pending',
            cost_basis='same_order_Order_shipping_CNY_margin_at_actual_USD_receipt' if contribution is not None else None))
        bound_customers[sn]=len(actual_outcomes)-1
        if 'curves' in window['action']:
            from .price_curve import curve_key
            actual_outcomes[-1].update(curve_key=curve_key(window['action']['curves'][platform]),
                purchase_k=quantity['purchase_k'], promised_bonus_k=quantity['bonus_k'],
                promised_delivered_k=quantity['delivered_k'],
                price_basis='frozen_saved_native_tier_and_observed_order_regular')
            actual_outcomes[-1]['decision_curve_key'] = _window_decision_key(
                window, platform, actual_outcomes[-1]['curve_key'])
        if coupon_logs.get(sn):
            failures['budget_reference_historical_coupon_terms_pending'] += 1
            continue
        percent, points, net = amount(order.get('discount')), amount(order.get('points')), amount(order.get('amount_usd_format'))
        if percent is None or points is None or net is None or not 0 < percent <= 100 or points < 0:
            failures['budget_actual_promotion_fields_missing'] += 1
            continue
        if points and (percent != 100 or points / POINTS_PER_USD > regular * POINTS_CAP + Decimal('.02')):
            failures['budget_points_exclusivity_or_cap'] += 1
            continue
        path = dict(kind='points', credit_usd=str(points / POINTS_PER_USD), cap_ratio=str(POINTS_CAP)) if points else dict(kind='ratio', retained_ratio=str(percent / 100))
        actual_cash = replay_promotion(regular, path)
        if abs(actual_cash - net) > Decimal('.01'):
            failures['budget_reference_cash_residual_unresolved'] += 1
            continue
        try:
            reference_regular = _window_regular(window, window['budget_reference'], order, platform, quantity)
        except (ValueError, KeyError, TypeError, InvalidOperation):
            failures['budget_reference_price_trace_missing'] += 1
            continue
        budget_source = fingerprint(dict(
            order={key: order.get(key) for key in ('order_no', 'timestamp', 'timestamp_format', 'before_discount', 'discount', 'points', 'amount_usd_format', 'amount_rmb_format', 'status', 'pay_status', 'is_region_price', 'region_price_factor', 'region_price_lang_region_id', 'content')},
            accounting={key: old.get(key) for key in ('costCny', 'saleCny', 'salesUsd', 'status')} if old else None,
            window={key: window.get(key) for key in ('operation_id', 'action', 'budget_reference', 'catalog')}))
        settlements.append(dict(order_key=hashlib.sha256(('FC27:266:' + sn).encode()).hexdigest(),
            origin='actual_bound_order', mode='production', operation_id=window['operation_id'], price_window_id=window['operation_id'],
            group=_window_base_group(window['action'], platform), price_group=group, platform=platform,
            occurred_at=created.isoformat(), reference_net_usd=str(replay_promotion(reference_regular, path)),
            actual_net_usd=str(net), actual_contribution_usd=contribution, source_sha256=budget_source,
            refund=False, status=str(order.get('status_format') or ''),
            coverage=dict(created_epoch_display_verified=True, unique_regular_price_window=True,
                          cost='same_order_Order_shipping_CNY_margin_at_actual_USD_receipt' if contribution is not None else 'pending; reservation_retained',
                          reference='same_realized_code_or_points_path; cash_residual_within_one_cent')))
    customer_coverage = attach_window_customers(actual_outcomes, bound_customers, orders_by_id, archived,
                                                customer_keys, shared_customers)
    training = []
    curve_training = []
    for window in valid:
        operation = window['operation_id']
        if not query_complete or operation in blocked_windows:
            continue
        if window.get('assignment_probability') is None:
            continue
        groups = set()
        for resource in window.get('mutable_resources', []):
            if resource.startswith('base:'):
                groups.add(resource.split(':', 1)[1])
            elif resource.startswith('region:'):
                groups.add(resource.split(':', 1)[1])
        for key in window['action'].get('region_coefficients', {}):
            platform = key.split(':')[-1]
            base_group = _window_base_group(window['action'], platform)
            regional_identity=(Decimal(window['action']['region_coefficients'][key])!=1 or
                               'region:'+key in window.get('mutable_resources',[]) or counts[(operation,key)]>0)
            if regional_identity and platform in window.get('platforms', []) and 'base:' + base_group in window.get('mutable_resources', []):
                groups.add(key)
        for group in sorted(groups):
            if (operation,group) in blocked_groups:
                continue
            end = _window_end(window, group, valid, now)
            hours = Decimal(str((end - _window_instant(window['opened_at'])).total_seconds())) / 3600
            if hours <= 0:
                continue
            is_curve = 'curves' in window['action']
            base_group = _window_base_group(window['action'], group.rsplit(':', 1)[-1]) if is_curve else (
                group if group in window['action']['base_prices'] else action_key(window['action'], group.rsplit(':', 1)[-1]))
            if is_curve:
                from .price_curve import curve_key
                if ':' in group:
                    continue
                try:
                    frozen = _window_curve(window['action'], base_group)
                    price = Decimal(next(t['native_price_usd'] for t in frozen['tiers'] if t['purchase_k']=='100'))
                except (ValueError, KeyError, TypeError, InvalidOperation, StopIteration) as error:
                    failures[str(error) if isinstance(error, ValueError) else type(error).__name__] += 1
                    continue
            else:
                price = Decimal(window['action']['base_prices'][base_group])
                if ':' in group:
                    price *= Decimal(window['action']['region_coefficients'][group])
            observation = dict(mode='production', origin='actual_order_and_price_window', price_window_id=operation,
                price_group=group, offset_kind='effective_hours', exposure=str(hours), paid_orders=counts[(operation, group)],
                effective_price_usd=str(price), assignment_probability=window['assignment_probability'],
                randomization_verified=window.get('randomization_verified') is True,
                inference='randomized' if window.get('randomization_verified') is True else 'observational; not_causal',
                as_of=now.isoformat(), source_sha256=source)
            if is_curve:
                observation.update(curve_key=curve_key(frozen),
                    price_basis='complete_frozen_curve; scalar_100k_is_projection_only')
                observation['decision_curve_key'] = _window_decision_key(window, base_group, observation['curve_key'])
                curve_training.append(observation)
            else:
                training.append(observation)
    result = dict(budget_settlements=settlements, actual_outcomes=actual_outcomes, training_observations=training,
        curve_training_observations=curve_training,
        learning_coverage=dict(status='available' if training or curve_training else 'price_binding_coverage_pending',
            price_windows=len(valid), counts=dict(coverage), gaps=dict(failures), source_sha256=source,
            observed_at=now.isoformat(),blocked_price_groups=[dict(price_window_id=op,price_group=group) for op,group in sorted(blocked_groups)],
            gap_events=gap_events, unscoped_time_gaps=unscoped_time_gaps,
            query_complete=query_complete, customer_coverage=customer_coverage, binding='native_creation_epoch_and_display plus actual_regular_price; never payment_time_assignment',
            source_rows_returned=False, customer_identifiers_returned=False))
    return attach_shared_marketing(result, shared_order_facts) if shared_order_facts is not None else result


def attach_shared_marketing(context, facts):
    """Enrich bound outcomes without rebinding prices or replacing cost evidence.

    D2 payment-day facts are business context, not first-purchase attribution or
    a price-window clock. Private raw fields stay in the original shared facts.
    """
    from copy import deepcopy
    result = deepcopy(context)
    scope = facts.get('input_scope', {}) if isinstance(facts, dict) else {}
    valid = (isinstance(facts, dict) and facts.get('private') is True
        and facts.get('version') == 'same-order-facts-20261113-v1'
        and isinstance(scope,dict) and scope.get('site_id') == '266' and scope.get('gid') == '1327'
        and isinstance(facts.get('orders'), list))
    rows, conflicts = {}, set()
    if valid:
        for row in facts['orders']:
            if (not isinstance(row,dict) or row.get('site_id') != '266' or row.get('gid') != '1327'
                    or not isinstance(row.get('order_no'),str) or not row['order_no']):
                valid = False
                break
            key = hashlib.sha256(('FC27:266:' + row['order_no']).encode()).hexdigest()
            if key in rows and rows[key] != row:
                conflicts.add(key)
            rows[key] = row
    sources = (facts.get('source_coverage') or {}) if valid else {}
    if not isinstance(sources,dict):sources = {}
    attribution = sources.get('attribution') or {}
    if not isinstance(attribution,dict):attribution = {}
    revisions = dict(admin=sources.get('source_revision'),
        attribution=attribution.get('source_revision'), data=attribution.get('data_revision'))
    buckets, matched, attributed = {}, 0, 0
    for outcome in result.get('actual_outcomes', []):
        row = rows.get(outcome['order_key']) if valid else None
        reason = 'unmatched' if valid else 'shared_facts_scope_or_contract_invalid'
        if outcome['order_key'] in conflicts:
            row, reason = None, 'shared_order_revision_conflict'
        if row is not None and (amount(row.get('admin_paid_usd')) is None
                or amount(row.get('admin_paid_usd')) != amount(outcome.get('actual_net_usd'))):
            row, reason = None, 'shared_order_amount_revision_mismatch'
        fact = (row.get('marketing_attribution') or {}) if row is not None else {}
        if not isinstance(fact,dict):fact = {}
        if row is not None:matched += 1
        channel = row.get('channel') if row is not None else 'unknown'
        if channel not in ('SEO','Direct','PPC','Referral','Campaign') or fact.get('status') != 'available':
            channel = 'unknown'
        if channel != 'unknown':attributed += 1
        outcome['marketing_attribution'] = dict(channel=channel,
            status=fact.get('status',reason), source_revision=fact.get('source_revision'),
            available_at=fact.get('available_at'), payment_at=row.get('paid_at') if row else None,
            first_purchase_channel=None, first_purchase_status='not_proven',
            basis='pinned_ES_order_channel_with_Admin_same_order_identity', raw_fields='retained_in_private_shared_facts')
        bucket = buckets.setdefault(channel,dict(orders=0,known_paid_usd=Decimal(0),missing_revenue_orders=0))
        bucket['orders'] += 1
        revenue = amount(outcome.get('actual_net_usd'))
        if revenue is None:bucket['missing_revenue_orders'] += 1
        else:bucket['known_paid_usd'] += revenue
    for bucket in buckets.values():bucket['known_paid_usd'] = str(bucket['known_paid_usd'])
    total = len(result.get('actual_outcomes', []))
    status = ('unavailable' if not valid or not attributed else
              'available' if attributed == total and attribution.get('status') == 'available' else 'partial')
    result['marketing_context'] = dict(status=status,
        revisions=revisions, channels=buckets, scope='already_bound_Coins_outcomes_only',
        source_status=attribution.get('status','unavailable'), matched_orders=matched,
        attributed_orders=attributed, unmatched_orders=total-matched,
        first_purchase_channel_status='not_proven', retention_status='mature_cohort_not_proven',
        price_window_binding='unchanged_creation_and_price_evidence', fee_coverage='unknown')
    result['marketing_context']['revision'] = fingerprint(dict(
        revisions=revisions, outcomes=[dict(order_key=r['order_key'],marketing=r['marketing_attribution'])
            for r in result.get('actual_outcomes',[])]))
    return result


def closed_delivery_days(root, first, recent, now):
    """Read only complete, same-scope closed trade-day publications."""
    archived, captures, missing = {}, {}, []
    start, stop = datetime.fromisoformat(first).date(), datetime.fromisoformat(recent).date()
    for offset in range((stop-start).days):
        day = start+timedelta(days=offset)
        name = day.isoformat()
        try:
            value = json.loads((root / 'delivery-days' / (name+'.json')).read_text(encoding='utf-8'))
            captured = _window_instant(value['generatedAt'])
            close = datetime.combine(day+timedelta(days=1), datetime.min.time(), tzinfo=TZ)
            if (value.get('contract') != 'channel-order-deliveries-v1' or value.get('complete') is not True
                    or value.get('scope') is not None or value.get('period') != dict(start=name, end=name)
                    or not close <= captured <= now or not isinstance(value['rows'], list)):
                raise ValueError('incomplete_delivery_day')
            day_rows = {}
            for row in value['rows']:
                identity = str(row['delivery_id'])
                trade_at = datetime.fromisoformat(row['trade_at'])
                if (not identity.isdecimal() or identity in day_rows or trade_at.date() != day
                        or trade_at.tzinfo is not None or row['source'] != 'www.mmoexp.com' or str(row['genre']) != '1'
                        or not {'sn', 'cost_total', 'sale_total'} <= row.keys()):
                    raise ValueError('invalid_delivery_day_row')
                day_rows[identity] = row
        except (OSError, ValueError, KeyError, TypeError):
            missing.append(name)
            continue
        for identity, row in day_rows.items():
            archived.setdefault(identity, row)
        captures[name] = value['generatedAt']
    return archived, captures, missing


def hourly_accounting(rows, logs, start, now, cost_since, *, reuse_closed_days=False, lock_deadline=None,
                      progress=lambda *args, **kwargs: None):
    """Recompute existing same-order accounting using the shared delivery cache and ES flags."""
    import channel_source as channel
    from channel_cache import delivery_bounds
    from channel_effects import accounting_row
    coupons = [log for values in logs.values() for log in values]
    first = (start if reuse_closed_days else cost_since).astimezone(TZ).date().isoformat()
    local_now = now.astimezone(TZ)
    today = local_now.date().isoformat()
    cutoff = (local_now.replace(second=0, microsecond=0)-timedelta(minutes=1)).strftime('%Y-%m-%d %H:%M:59')
    cohort_start = first
    def indexed_costs(checked_at):
        if not reuse_closed_days or cohort_start + ' 00:00:00' > cutoff:
            return None
        try:
            from order_delivery_index import MAIN_SITE, InvalidDeliveryEvidence, read_evidence
        except ImportError as exc:
            if exc.name == 'order_delivery_index':
                return None
            raise
        keys = [(MAIN_SITE, row['order_no']) for row in rows]
        since = cohort_start + ' 00:00:00'
        try:
            evidence = read_evidence(keys, root=channel.ROOT, as_of=checked_at, since=since, until=cutoff)
        except InvalidDeliveryEvidence:
            return None
        if evidence and evidence['covered']:
            return evidence['rows'], dict(status='partial', source='Order 逐条订单发货记录',
                revision=evidence['revision'], generatedAt=evidence['generatedAt'],
                period=dict(start=cohort_start, end=cutoff[:10], until=cutoff))
        return None
    background = lock_deadline is not None
    checked_at = datetime.now(timezone.utc) if background else now
    deliveries, cost_info = indexed_costs(checked_at) or channel.load_costs()
    def native_bounds(cost):
        period = cost.get('period')
        if not isinstance(period, dict):
            return None
        period_end = period.get('end')
        if not isinstance(period_end, str) or period_end > today or (period_end == today and not period.get('until')):
            return None
        try:
            begin, end = delivery_bounds(period)
            captured = _window_instant(cost['generatedAt'])
            last_trade = datetime.fromisoformat(end).replace(tzinfo=TZ)
        except (AttributeError, KeyError, TypeError, ValueError):
            return None
        if last_trade <= captured <= datetime.now(timezone.utc):
            return begin, end
        return None

    def covers_requested_window(cost):
        bounds = native_bounds(cost)
        return bool(bounds and bounds[0] <= first+' 00:00:00' <= cutoff <= bounds[1])

    cache_reused = covers_requested_window(cost_info)
    archive = None
    recent = (local_now.date()-timedelta(days=1)).isoformat()
    if reuse_closed_days and not cache_reused and first < recent:
        archive = closed_delivery_days(Path(channel.ROOT), first, recent, now)
    historical_days, missing_days = {}, []
    if archive is not None:
        archived_deliveries, historical_days, missing_days = archive
        first = recent
        cache_reused = covers_requested_window(cost_info)
    normalized=[] if archive is not None or background else channel.normalize(rows,[],coupons,[],deliveries,{},dict(entries=[]))
    data=dict(orders=normalized,period=dict(start=first,end=today),sources=dict(cost=cost_info))
    if not cache_reused:
        if archive is not None or background:
            deliveries = []
        progress('order_cost_native', 'start', native_refresh_start=first, requested_end=today,
                 closed_trade_days=len(historical_days))
        if archive is not None or background:
            data['include_cost_delivery_rows'] = True
        if background:
            channel.enrich(data, required_until=cutoff, lock_deadline=lock_deadline)
        else:
            channel.enrich(data)
        # The rolling file certifies only the freshly read tail. The index also pins its prefix.
        checked_at = datetime.now(timezone.utc)
        wait_seconds = data['sources']['cost'].get('lock_wait_seconds')
        updated = indexed_costs(checked_at)
        if updated:
            deliveries, data['sources']['cost'] = updated
            if wait_seconds is not None:
                data['sources']['cost']['lock_wait_seconds'] = wait_seconds
            data.pop('cost_delivery_rows', None)
            archived_deliveries = {}
            archive, first, missing_days = None, cohort_start, []
            if not background:
                data['orders'] = channel.normalize(rows,[],coupons,[],deliveries,{},dict(entries=[]))
        elif archive is not None and wait_seconds is not None:
            # A completed recheck may have changed a closed archive during the wait.
            archived_deliveries, historical_days, missing_days = closed_delivery_days(
                Path(channel.ROOT), cohort_start, recent, checked_at)
    if archive is not None:
        if 'cost_delivery_rows' in data:
            # Use the rows loaded with the successful refresh's source revision under its lock.
            deliveries = data.pop('cost_delivery_rows')
        elif not cache_reused:
            deliveries, latest_cost = channel.load_costs()
            data['sources']['cost'] = dict(latest_cost, **{key: data['sources']['cost'][key]
                for key in ('status', 'limitation', 'refresh_reason', 'lock_wait_seconds') if key in data['sources']['cost']})
        bounds = native_bounds(data['sources']['cost'])
        for row in deliveries:
            trade = str(row.get('trade_at') or '')
            if background and trade > cutoff:
                continue
            day = trade[:10]
            identity = str(row['delivery_id'])
            if day in historical_days:
                continue
            if day >= recent and bounds and bounds[0] <= trade <= bounds[1]:
                archived_deliveries[identity] = row
            elif day < recent or trade <= (bounds[1] if bounds else cutoff):
                # Retained evidence outside the verified recent period cannot replace an archived delivery.
                archived_deliveries.setdefault(identity, row)
        data['orders'] = channel.normalize(rows,[],coupons,[],list(archived_deliveries.values()),{},dict(entries=[]))
        data['sources']['cost']['closed_trade_day_captures'] = historical_days
        data['sources']['cost']['missing_closed_trade_days'] = missing_days
        data['sources']['cost']['native_refresh_start'] = first
        if archived_deliveries and (missing_days or not covers_requested_window(data['sources']['cost'])):
            data['sources']['cost']['status'] = 'partial'
    elif background:
        if 'cost_delivery_rows' in data:
            source_deliveries = data.pop('cost_delivery_rows')
        elif cache_reused or deliveries:
            source_deliveries = deliveries
        else:
            source_deliveries, _ = channel.load_costs()
        deliveries = [row for row in source_deliveries
                      if str(row.get('trade_at') or '') <= cutoff]
        data['orders'] = channel.normalize(rows,[],coupons,[],deliveries,{},dict(entries=[]))
    data['period']['start']=start.astimezone(TZ).date().isoformat()
    channel.apply_customer_types(data,request=False)
    channel.apply_cost_overrides(data)
    # Preserve the binder's existing Order shipping-CNY margin basis, not Admin display-CNY conversion.
    cost=data['sources']['cost']
    return dict(archived={row['orderNo']:[accounting_row(row,data['costOverrides'],data['testOrders'],admin_revenue=False)] for row in data['orders']},
                cost_source=cost, cost_cache_reused=cache_reused,
                cost_cursor_at=cost.get('generatedAt') if not missing_days and covers_requested_window(cost) else None)


def shared_customer_flags(rows, *, publication_id=None):
    """Read native new/old labels for these orders from one published ES revision."""
    payments = {str(row['order_no']): row['paytime'] for row in rows if row.get('order_no') and row.get('paytime')}
    if not payments:
        return {}, dict(status='unavailable', reason='no_orders')
    try:
        from shared_es_facts import latest_publication, read
        from order_facts_source import project_order_facts
        pin = latest_publication() if publication_id is None else None
        if publication_id is None and not pin:
            return {}, dict(status='unavailable', reason='no_shared_publication')
        publication_id = publication_id or pin['publication_id']
        days = {paid[:10] for paid in payments.values()}
        if pin:
            days = {day for day in days if day < pin['cutoff']}
        if not days:
            return {}, dict(status='unavailable', reason='no_closed_paid_days', publication_id=publication_id)
        scope = dict(start=min(days), end=max(days), site_id='266', gid='1327')
        shared = read(scope, publication_id=publication_id)
        proof = {key: shared['coverage'].get(key) for key in ('publication_id', 'data_revision', 'day_revisions')}
        if proof['publication_id'] != publication_id or not proof['day_revisions']:
            return {}, dict(status='unavailable', reason='no_published_paid_days', publication_id=publication_id)
        projected = project_order_facts(shared['rows'], shared['dataset'], [], scope=scope,
            source_coverage=shared['coverage'], identity_catalog=shared['identity_catalog'])
        history = {row['order_no']: (row.get('tracking') or {}).get('customerType') for row in shared['rows']}
        flags = {}
        for fact in projected['orders']:
            sn, paid = fact['order_no'], fact['paid_at']
            if (fact['site_id'] != '266' or fact['gid'] != '1327' or sn not in payments
                    or paid != payments[sn] or paid[:10] not in proof['day_revisions']):
                continue
            flag = {'是':'新客', '否':'老客'}.get(fact.get('pinned_customer_flag'), history.get(sn))
            if fact.get('pinned_customer_flag_conflict'):
                flags[sn] = None
            elif flag in ('新客','老客'):
                flags[sn] = flag
        return flags, dict(proof, status=shared['status'])
    except (ImportError, OSError, sqlite3.Error, ValueError, KeyError, TypeError) as error:
        return {}, dict(status='unavailable', reason=type(error).__name__, publication_id=publication_id)


def _hourly_admin_read(session, pages, path, filters, limit, progress, source, *, claim_retry=None):
    from types import SimpleNamespace

    status = None

    def get_admin(*args, **kwargs):
        nonlocal status
        status = None
        status, payload = session.get_admin(*args, **kwargs)
        if status == 502 and claim_retry is not None and claim_retry():
            progress('admin_paging', 'retry', source=source, http_status=502)
            status = None
            status, payload = session.get_admin(*args, **kwargs)
        return status, payload

    try:
        page_limit = () if limit is None else (limit,)
        return pages(SimpleNamespace(get_admin=get_admin), path, filters, *page_limit)
    except Exception as error:
        if isinstance(error, (TimeoutError, SocketTimeout)):
            reason = 'source_timeout'
        elif isinstance(error, OSError):
            reason = 'source_io_failed'
        elif isinstance(error, ValueError) and str(error) in HOURLY_ADMIN_FAILURES:
            reason = str(error)
        else:
            reason = 'source_response_invalid'
        progress('admin_paging', 'failed', source=source, reason=reason, http_status=status)
        raise


def incremental_window_context(session,pages,windows,now,previous, *, use_shared_customer_flags=False,
                               progress=lambda *args, **kwargs: None):
    """Increment paid membership; keep the full private cohort and rebind late costs to original windows."""
    from copy import deepcopy
    started = monotonic()
    valid=[w for w in windows if w.get('origin') in OBSERVED_PRICE_WINDOWS and w.get('mode')=='production']
    if not valid:
        return dict(state=previous,online=dict(actual_outcomes=[],learning_coverage=dict(status='await_first_confirmed_exposure',query_complete=False)))
    start=min(_window_instant(w['opened_at']) for w in valid)
    state=deepcopy(previous)
    rows=state.setdefault('rows',{})
    logs=state.setdefault('coupon_logs',{})
    checks=state.setdefault('rechecked_days',{})
    missing=state.setdefault('missing_rows',{})
    cursor=_window_instant(state['cursor_at']) if state.get('cursor_at') else start
    if cursor>now:raise ValueError('pricing_outcome_cursor_in_future')
    lower=max(start,cursor-timedelta(minutes=1))
    ranges=[(lower.astimezone(TZ).strftime('%Y-%m-%d %H:%M:%S'),now.astimezone(TZ).strftime('%Y-%m-%d %H:%M:%S'))]
    first_day,last_day=start.astimezone(TZ).date(),now.astimezone(TZ).date()
    days=[(first_day+timedelta(days=index)).isoformat() for index in range((last_day-first_day).days+1)]
    pending={str(row['paytime'])[:10] for row in rows.values() if str(row.get('pay_status'))=='1' and
             _quantity(row) is not None and str(row.get('status')) not in ('22','111','112','191') and
             row.get('status_format')!='已完成' and not str(row.get('status_format','')).startswith('已退款')}
    if days:pending.add(min(days,key=lambda day:(checks.get(day,''),day)))
    for day in sorted(pending):
        begin=max(start.astimezone(TZ).strftime('%Y-%m-%d %H:%M:%S'),day+' 00:00:00')
        end=min(now.astimezone(TZ).strftime('%Y-%m-%d %H:%M:%S'),day+' 23:59:59')
        if begin<=end:ranges.append((begin,end))
    disjoint = []
    # Native paytime ranges include both endpoints and use whole seconds.
    for begin, end in sorted(ranges):
        if disjoint and datetime.fromisoformat(begin) - datetime.fromisoformat(disjoint[-1][1]) <= timedelta(seconds=1):
            disjoint[-1] = (disjoint[-1][0], max(end, disjoint[-1][1]))
        else:
            disjoint.append((begin, end))
    fields=('id','order_no','site_id','gid','aid','timestamp','timestamp_format','paytime','pay_status','status',
            'status_format','content','show_game_pro','before_discount','discount','points','amount_usd_format','is_region_price',
            'region_price_factor','region_price_lang_region_id')
    changed={}
    admin_started = monotonic()
    order_retry_available = True

    def claim_order_retry():
        nonlocal order_retry_available
        if not order_retry_available:
            return False
        order_retry_available = False
        return True

    progress('admin_paging', 'start', order_ranges=len(disjoint))
    order_reads = coupon_reads = 0
    for begin,end in disjoint:
        # Respect the existing Admin detail limit even after a prolonged outage.
        day=datetime.fromisoformat(begin[:10]).date();stop=datetime.fromisoformat(end[:10]).date()
        while day<=stop:
            last=min(stop,day+timedelta(days=27))
            lo,hi=max(begin,day.isoformat()+' 00:00:00'),min(end,last.isoformat()+' 23:59:59')
            # Match the verified native page size already used by the shared ES producer.
            batch=_hourly_admin_read(session,pages,'/admin/order.Order/index',
                [('site_id','=','266'),('gid','=','1327'),('paytime','RANGE',lo+','+hi)],1000,progress,'orders',
                claim_retry=claim_order_retry)
            order_reads += 1
            fresh={}
            for row in batch:
                ident=str(row.get('id') or '')
                if not ident or ident in fresh or str(row.get('site_id'))!='266' or str(row.get('gid'))!='1327' or not lo<=str(row.get('paytime'))<=hi:
                    progress('admin_paging','failed',source='orders',reason='pricing_incremental_outcome_scope_invalid')
                    raise ValueError('pricing_incremental_outcome_scope_invalid')
                item={key:row.get(key) for key in fields}
                email=str(row.get('email') or '').strip().casefold()
                item['customer_key']=hashlib.sha256(email.encode()).hexdigest() if re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email) else None
                fresh[ident]=item
            for ident,row in list(rows.items()):
                if lo<=str(row['paytime'])<=hi and ident not in fresh:
                    missing[ident]=dict(occurred_at=_native_created_at(row).isoformat(),reason='previous_paid_order_not_returned',amount_usd=row.get('amount_usd_format'))
                    del rows[ident]
            for ident,row in fresh.items():
                missing.pop(ident,None);changed[row['order_no']]=row;rows[ident]=row
            day=last+timedelta(days=1)
    for day in pending:checks[day]=now.isoformat()
    if not previous.get('cursor_at'):
        checks.update({day:now.isoformat() for day in days})
    coupon_started = monotonic()
    names=sorted(sn for sn,row in changed.items() if _quantity(row))
    for offset in range(0,len(names),100):
        batch_names=names[offset:offset+100]
        for sn in batch_names:logs[sn]=[]
        for log in _hourly_admin_read(session,pages,'/admin/user.MemberCouponLog/index',
                [('site_id','=','266'),('order_no','IN',','.join(batch_names))],None,progress,'coupons'):
            sn=str(log.get('order_no'))
            if sn not in batch_names or str(log.get('site_id'))!='266':
                progress('admin_paging','failed',source='coupons',reason='window_coupon_log_scope_invalid')
                raise ValueError('window_coupon_log_scope_invalid')
            logs[sn].append({key:log.get(key) for key in ('id','order_no','site_id','use_time','coupon_id','status')})
        coupon_reads += 1
    admin_finished = monotonic()
    progress('admin_paging', 'done', elapsed_seconds=round(admin_finished-admin_started, 3),
             order_seconds=round(coupon_started-admin_started, 3),
             coupon_seconds=round(admin_finished-coupon_started, 3),
             order_reads=order_reads, coupon_reads=coupon_reads)
    live=list(rows.values())
    cost_cursor=_window_instant(state['cost_cursor_at']) if state.get('cost_cursor_at') else start
    cost_days=pending | set(state.get('pending_cost_days',[]))
    cost_since=min([cost_cursor-timedelta(days=1)]+[datetime.fromisoformat(day).replace(tzinfo=TZ) for day in cost_days])
    cost_started = monotonic()
    progress('order_cost', 'start', requested_start=max(start,cost_since).astimezone(TZ).date().isoformat(),
             requested_end=last_day.isoformat())
    accounting=hourly_accounting(live,logs,start,now,max(start,cost_since), **(
        # Keep at least the final three minutes of the existing 600s job for the refresh and binding.
        {'reuse_closed_days':True, 'progress':progress, 'lock_deadline':min(cost_started+180, started+420)}
        if use_shared_customer_flags else {}))
    cost_period=accounting['cost_source'].get('period') or {}
    progress('order_cost', 'done', elapsed_seconds=round(monotonic()-cost_started, 3),
             covered_start=cost_period.get('start'), covered_end=cost_period.get('end'),
             covered_until=cost_period.get('until'), request_covered=bool(accounting.get('cost_cursor_at')),
             cache_reused=accounting.get('cost_cache_reused', False))
    archived=accounting['archived']
    if accounting.get('cost_cursor_at'):state['cost_cursor_at']=accounting['cost_cursor_at']
    state['pending_cost_days']=sorted({str(row['paytime'])[:10] for row in live
        if _quantity(row) is not None and str(row.get('pay_status'))=='1' and str(row.get('status')) not in ('22','111','112','191') and
        not str(row.get('status_format','')).startswith('已退款') and not (archived.get(row['order_no']) or [{}])[0].get('testOrder') and
        any((archived.get(row['order_no']) or [{}])[0].get(key) is None for key in ('costCny','saleCny'))})
    filtered=[row for row in live if not (archived.get(row['order_no']) or [{}])[0].get('testOrder')]
    es_started = monotonic()
    progress('es', 'start', enabled=use_shared_customer_flags)
    shared_customers = shared_customer_flags(filtered) if use_shared_customer_flags else None
    progress('es', 'done', elapsed_seconds=round(monotonic()-es_started, 3))
    binding_started = monotonic()
    progress('binding', 'start', orders=len(filtered))
    online=bind_price_windows(filtered,valid,now,archived=archived,coupon_logs=logs,
                customer_keys={row['order_no']:row['customer_key'] for row in filtered if row.get('customer_key')},
                shared_customers=shared_customers)
    online['learning_coverage']['gap_events'].extend(dict(gap,group=None,amount_usd=str(amount(gap['amount_usd'])) if amount(gap['amount_usd']) is not None else None) for gap in missing.values())
    online['learning_coverage'].update(refresh_mode='incremental_paid_membership_and_all_saved_outcome_rebinding',
        cost_source=accounting['cost_source'],
        cost_recheck_from=max(start,cost_since).isoformat(),
        cost_recheck_basis=('recent_trade_days_and_verified_closed_delivery_archives' if use_shared_customer_flags
            else 'recent_transactions_plus_pending_cost_days_and_fixed_historical_day_rotation; capture_time_is_not_a_change_watermark'),
        paid_cursor_at=now.isoformat(),historical_recheck_days=sorted(pending),
        oldest_status_rechecked_at=min(checks.values()) if checks else None,
        status_recheck_basis='one_oldest_paid_day_each_hour_plus_unfinished_days; not_final_refund_clearance')
    state['cursor_at']=now.isoformat()
    progress('binding', 'done', elapsed_seconds=round(monotonic()-binding_started, 3),
             outcomes=len(online['actual_outcomes']))
    return dict(state=state,online=online)


def online_window_context(session, pages, windows, now, archived, *, payment_days=None, use_shared_customer_flags=False):
    if not windows:
        return dict(budget_settlements=[], training_observations=[], learning_coverage=dict(status='await_first_confirmed_exposure', price_windows=0))
    try:
        valid = [w for w in windows if w.get('origin') in OBSERVED_PRICE_WINDOWS and w.get('mode') == 'production']
        if not valid:
            raise ValueError('no_confirmed_public_price_window')
        start = min(_window_instant(w['opened_at']) for w in valid).astimezone(TZ)
        # Payment time only bounds candidate retrieval; actual assignment below uses independent creation time.
        from channel_source import windows as range_windows
        begin, end = start.strftime('%Y-%m-%d %H:%M:%S'), now.astimezone(TZ).strftime('%Y-%m-%d %H:%M:%S')
        rows, seen = [], {}
        for lower, upper in range_windows(dict(start=begin[:10], end=end[:10])):
            lower, upper = max(lower, begin), min(upper, end)
            batch = pages(session, '/admin/order.Order/index', [('site_id', '=', '266'), ('gid', '=', '1327'),
                          ('paytime', 'RANGE', lower + ',' + upper)], 100)
            for row in batch:
                identity = str(row.get('id') or '')
                if not identity or not lower <= str(row.get('paytime')) <= upper:
                    raise ValueError('window_candidate_range_invalid')
                if identity in seen:
                    if seen[identity] != row: raise ValueError('window_candidate_conflict')
                    continue
                seen[identity] = row
                rows.append(row)
        if any(str(r.get('site_id')) != '266' or str(r.get('gid')) != '1327' for r in rows):
            raise ValueError('window_candidate_scope_invalid')
        from channel_source import apply_cost_overrides
        settings = apply_cost_overrides(dict(sources={}))
        filtered = []
        for row in rows:
            test = settings.get('testOrders', {}).get(str(row.get('order_no')))
            if test and str(test.get('gid')) == '1327' and amount(test.get('salesUsd')) == amount(row.get('amount_usd_format')):
                continue
            if str(row.get('status')) in ('22', '111', '112', '191'):
                continue
            filtered.append(row)
        rows = filtered
        logs = defaultdict(list)
        names = sorted(str(r['order_no']) for r in rows if _quantity(r))
        for offset in range(0, len(names), 100):
            group = names[offset:offset + 100]
            for log in pages(session, '/admin/user.MemberCouponLog/index', [('site_id', '=', '266'), ('order_no', 'IN', ','.join(group))]):
                if str(log.get('order_no')) not in group or str(log.get('site_id')) != '266':
                    raise ValueError('window_coupon_log_scope_invalid')
                logs[str(log['order_no'])].append(log)
        shared_customers = shared_customer_flags(rows) if use_shared_customer_flags else None
        online = bind_price_windows(rows, valid, now, archived=archived, coupon_logs=logs, shared_customers=shared_customers)
        if payment_days is not None:
            bound = {row['order_key'] for row in online['actual_outcomes']}
            for row in rows:
                key = hashlib.sha256(('FC27:266:' + str(row.get('order_no'))).encode()).hexdigest()
                if key in bound:
                    payment_days[key] = row['paytime'][:10]
        return online
    except (ValueError, OSError, KeyError, TypeError) as error:
        return dict(budget_settlements=[], training_observations=[], learning_coverage=dict(status='price_binding_coverage_pending',
            price_windows=len(windows), reason=str(error) if isinstance(error, ValueError) else type(error).__name__, query_complete=False))


def collect(session, pages, storefront, products, price_windows=None):
    now = datetime.now(timezone.utc)
    today = now.astimezone(TZ).date()
    last = today - timedelta(days=1)
    period = dict(start=(today - timedelta(days=7)).isoformat(), end=last.isoformat())
    selected, provenance = _period_population(period)
    if selected is None or provenance.get('status') != 'complete' or not selected:
        raise ValueError('pricing_v3_business_history_source_incomplete')
    orders, logs, templates = _live_traces(session, pages, period, selected)
    from pricing_sources import active
    templates = {key: dict(value, _current_active=active(value, now, coupon=True)) for key, value in templates.items()}
    from .selective_sources import history_period,project_cached_history
    # Full/report reads keep their seven-day learning cohort, while every current
    # financial entry uses the same independently reconciled D-9..D-2 sources.
    financial_cache,financial_templates=build_shared_history_cache(session,pages,storefront,products,
        fingerprint(dict(source='uncached_full_business_collection',period=history_period(now))),now)
    mix=financial_cache['historical_discount_mix']
    replay=project_cached_history(financial_cache,financial_templates,now)
    model = demand_snapshot(selected, orders, storefront, provenance)
    model['advertising_context'] = marketing_context(period)
    model['fulfillment_context'] = fulfillment_context(selected, orders, provenance)
    model['coverage']['advertising'] = model['advertising_context']['status']
    backlog = active_backlog_context(session, pages)
    fulfillment_estimates = dict(estimated=True, rate_window_hours=6,
        capacity_k_per_block=model['fulfillment_context'].get('observed_delivered_k_per_block'),
        backlog_k=backlog.get('gross_ordered_delivery_k'),
        capacity_basis='initial_capacity_estimate_from_observed_recent_paid_cohort_throughput; not_promised_capacity',
        backlog_basis='initial_backlog_upper_estimate_from_all_dates_normal_delivery_gross_order_K; partial_delivery_unknown',
        observed_capacity_source=model['fulfillment_context'], current_backlog_source=backlog)
    month_period = dict(start=today.replace(day=1).isoformat(), end=last.isoformat())
    month_rows, month_source = _period_population(month_period)
    closed = summarize(month_rows) if month_rows is not None else None
    try:
        current_day = _today_summary(session, pages, now)
    except (ValueError, OSError) as error:
        current_day = dict(status='unavailable', net_paid_usd=None, reason=str(error) if isinstance(error, ValueError) else type(error).__name__)
    closed_net = closed['net_paid_usd'] if closed and month_source.get('status') == 'complete' else None
    full_mtd = closed_net is not None and current_day.get('status') == 'complete'
    known_closed = closed['net_paid_usd'] if closed else None
    partial_closed = known_closed is not None and month_source.get('ES_complete') is True
    mtd = str(Decimal(closed_net) + Decimal(current_day['net_paid_usd'])) if full_mtd else known_closed
    upper = str(Decimal(known_closed) + Decimal(month_source.get('unclassified_paid_FC_usd', '0'))) if partial_closed else None
    monthly = dict(amount=None, mtd=mtd, mtd_exact=mtd if full_mtd or closed_net is not None else None,
        mtd_lower_bound=mtd, mtd_upper_bound=mtd if full_mtd else upper,
        target_basis='net_paid_USD', target_scope='site266_FC27_Coins',
        status='target_not_configured', mtd_status='complete_through_current_read' if full_mtd else 'closed_days_only' if closed_net is not None else 'partial_closed_day_interval' if partial_closed else 'unavailable',
        through_date=today.isoformat() if full_mtd else last.isoformat() if partial_closed else None,
        period=dict(start=month_period['start'], end=today.isoformat() if full_mtd else month_period['end']),
        closed_day_metrics=closed, today=current_day, coverage=month_source,
        known_closed_day_net_usd=closed['net_paid_usd'] if closed else None,
        source_sha256=fingerprint(dict(closed=month_source, today=current_day)))
    online = online_window_context(session, pages, price_windows, now, selected)
    historical, historical_coverage = historical_attachment(selected, orders, logs, provenance, datetime.now(timezone.utc))
    return dict(monthly_target=monthly, demand_model=model, history_replay=replay, historical_discount_mix=mix,
        historical_orders=historical, historical_orders_coverage=historical_coverage,
        fulfillment_estimates=fulfillment_estimates, **online)


# Shared current financial cache and explicit historical attachment adapters.

def history_ES_blocker(period, *, ES_root=None, receipt_root=None):
    """Observe existing export evidence before collection; never requests an export."""
    from pathlib import Path
    ES_root=Path(ES_root or '/var/lib/fc27-es-exports')
    receipt_root=Path(receipt_root or '/var/lib/fs-hermes-fc/fs/es-structures')
    if not receipt_root.is_dir():return None
    manifests=[]
    for path in ES_root.glob('*.json'):
        if path.stat().st_size>2*1024*1024:continue
        value=json.loads(path.read_text());query=value.get('query') if isinstance(value,dict) else None
        if isinstance(query,dict) and query.get('start') and query.get('end'):manifests.append(query)
    missing=[];day=datetime.fromisoformat(period['start']).date();stop=datetime.fromisoformat(period['end']).date()
    while day<=stop:
        text=day.isoformat()
        if not any(q['start']<=text<=q['end'] for q in manifests):missing.append(text)
        day+=timedelta(days=1)
    if not missing:return None
    # Any original in-flight/unknown window is reconciled separately, never called a permission refusal.
    for path in receipt_root.glob('*.attempt'):
        value=json.loads(path.read_text());query=value.get('query') or {}
        if any(query.get('start','')<=day<=query.get('end','') for day in missing):
            return dict(reason='es_export_previous_attempt_unknown_requires_reconcile',period=period,missing_days=missing,original_attempt=str(path))
    import sys
    sys.path.insert(0,'/opt/fs-hermes-fc')
    from es_order_structure import checked_query,RULE_VERSION
    for day in missing:
        for profile in ('ALL','FC27'):
            query=checked_query(dict(profile=profile,start=day,end=day))
            key=hashlib.sha256(json.dumps(dict(query=query,rule=RULE_VERSION),sort_keys=True).encode()).hexdigest()
            path=receipt_root/(key+'.json')
            if not path.is_file():continue
            value=json.loads(path.read_text());result=value.get('value') or {}
            unknown=('es_export_previous_attempt_unknown_requires_reconcile','es_export_result_unknown_poll_only','es_export_request_failed_or_unknown','es_export_manifest_invalid','es_archive_not_saved_capacity_or_io')
            if result.get('stage')=='export_sent' or result.get('reason') in unknown or value.get('last_attempt') in unknown:
                return dict(reason='es_export_previous_attempt_unknown_requires_reconcile',period=period,missing_days=missing,original_receipt=str(path))
            if result.get('reason')=='es_export_permission_denied' and result.get('stage')=='not_generated' and not path.with_suffix('.attempt').exists():
                return dict(reason='selective_history_ES_permission_denied',period=period,missing_days=missing,original_receipt=str(path),stage='not_generated')
    return None


def selective_history_signature(period, *, channel_root=None, ES_root=None):
    """Cheap change detector; it never asserts a new content hash or reads order payloads."""
    from pathlib import Path
    channel_root=Path(channel_root or '/var/lib/fs-channel-effects')
    ES_root=Path(ES_root or '/var/lib/fc27-es-exports')
    paths=[channel_root/'accounting-overrides.json']
    day=datetime.fromisoformat(period['start']).date()
    stop=datetime.fromisoformat(period['end']).date()
    manifests=[]
    for path in ES_root.glob('*.json'):
        if path.stat().st_size>2*1024*1024:continue
        value=json.loads(path.read_text())
        query=value.get('query') if isinstance(value,dict) else None
        if isinstance(query,dict) and query.get('start') and query.get('end'):
            manifests.append((path,value))
    chosen={}
    while day<=stop:
        text=day.isoformat();paths.append(channel_root/'days'/(text+'.json'))
        options=[item for item in manifests if item[1]['query']['start']<=text<=item[1]['query']['end']]
        if not options:raise ValueError('selective_history_ES_manifest_missing')
        path,value=max(options,key=lambda item:(item[1].get('captured_at') or '',item[1]['query']['end']))
        chosen[path]=value
        day+=timedelta(days=1)
    for path,value in chosen.items():
        paths.append(path)
        for digest in value.get('file_sha256',[]):
            if not re.fullmatch('[a-f0-9]{64}',str(digest)):raise ValueError('selective_history_ES_digest_invalid')
            paths.append(ES_root/(digest+'.xlsx'))
    signature=[]
    for path in sorted(set(paths)):
        if not path.exists():
            if path.name=='accounting-overrides.json':signature.append([str(path),'absent']);continue
            raise ValueError('selective_history_source_file_missing')
        stat=path.stat()
        signature.append([str(path),stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns])
    # Delivery costs are deliberately excluded: v15 N/D does not change merely because an old cost arrives.
    from .financial import FINANCIAL_CONTRACT_VERSION
    from .selective_sources import PACKAGE_SCOPE
    return fingerprint(dict(period=period,files=signature,contract='amount_and_discount_sources_v5_d9_d2_native_three_platform_100k',
        financial_contract_version=FINANCIAL_CONTRACT_VERSION,package_scope=PACKAGE_SCOPE))


def build_shared_history_cache(session,pages,storefront,products,source_signature,now,*,include_fulfillment=False,used_templates_only=False,prior_cache=None):
    from copy import deepcopy
    from .selective_sources import history_period,seal_history_cache,HISTORY_WINDOW_CONTRACT
    period=history_period(now)
    selected,provenance=_period_population(period)
    if selected is None or provenance.get('status')!='complete' or not selected:
        raise ValueError('pricing_v3_business_history_source_incomplete')
    try:
        orders,logs,templates=_live_traces(session,pages,period,selected,reconcile_population=True,
            **(dict(used_templates_only=True) if used_templates_only else {}))
    except ValueError as error:
        if str(error)!='history_order_state_changed_since_archive':raise
        archived_source=provenance['canonical_archive_sha256']
        selected,provenance,orders,logs=_historical_native_population(period,session,pages,
            **(dict(pricing_only=True) if used_templates_only else {}),
            **(dict(native_rows=error.native_rows) if hasattr(error,'native_rows') else {}))
        if provenance.get('status')!='complete' or not selected:
            raise ValueError('pricing_history_payment_reconciliation_incomplete')
        provenance=dict(provenance,reconciliation='current_Admin_payment_state',prior_archive_sha256=archived_source)
        templates=(read_used_templates(session,pages,_used_coupon_template_ids(selected,logs)) if used_templates_only
                   else {str(t['id']):t for t in pages(session,'/admin/market.Coupon/index')})
    from pricing_sources import active
    templates={key:dict(value,_current_active=active(value,now,coupon=True)) for key,value in templates.items()}
    mix=historical_mix(selected,provenance,orders=orders,history_window_contract=HISTORY_WINDOW_CONTRACT)
    replay=platform_replay(selected,orders,logs,templates,provenance,mix)
    grouped={p:{} for p in PLATFORMS}
    for identity,(archived,es) in selected.items():
        order=orders[identity]
        platform=_platform(order)
        if platform is None:continue
        net,discount=amount(archived.get('salesUsd')),amount(es.get('discount_usd'))
        if net is None or discount is None or net<0 or discount<0:continue
        used=[logs[str(c['id'])] for c in archived.get('coupons',[])]
        scenario=dict(code_retained_ratio=str(amount(order['discount'])/100),
            points_credit_usd=str(amount(order['points'])/POINTS_PER_USD),
            coupon_template_ids=[str(log['coupon_id']) for log in used],
            region_id=int(order['region_price_lang_region_id']) if str(order.get('is_region_price'))=='1' else 0)
        key=fingerprint(scenario)
        item=grouped[platform].setdefault(key,dict(scenario,weight_usd='0',orders=0))
        item['weight_usd']=str(Decimal(item['weight_usd'])+net+discount)
        item['orders']+=1
    # The new financial window does not redefine the independent seven-day demand baseline.
    old_model=legacy_model=None
    if isinstance(prior_cache,dict) and prior_cache.get('cache_sha256')==fingerprint({k:v for k,v in prior_cache.items() if k!='cache_sha256'}):
        old_model=(prior_cache.get('daily_rollups') or {}).get('demand_model')
        legacy_model=(prior_cache.get('daily_rollups') or {}).get('legacy_demand_model')
    if old_model and old_model.get('price_scope_contract')=='fc27_three_platform_v1' and set(old_model.get('groups',{}))<=set(PLATFORMS):
        model=deepcopy(old_model);model.setdefault('history_observed_at',prior_cache['created_at'])
    else:
        legacy_model=old_model or legacy_model
        model=dict(status='not_collected_for_pricing',price_scope_contract='fc27_three_platform_v1',groups={},segments=[],observed_segments=[],history_observed_at=None,
                   missing_context=['seven_day_demand_baseline_not_collected'],forecast_basis='relative_100k_price_prior_not_observed_orders')
    rollups=dict(demand_model=model)
    if legacy_model:rollups['legacy_demand_model']=deepcopy(legacy_model)
    if include_fulfillment:rollups['observed_fulfillment']=fulfillment_context(selected,orders,provenance)
    scenarios=dict(by_platform={p:[rows[k] for k in sorted(rows)] for p,rows in grouped.items()})
    return seal_history_cache(mix,replay,scenarios,rollups,source_signature,now),templates


def _selective_closed_month_rollup(now):
    today=now.astimezone(TZ).date()
    period=dict(start=today.replace(day=1).isoformat(),end=(today-timedelta(days=1)).isoformat())
    if period['end']<period['start']:return dict(status='no_closed_days_this_month',period=period,lower_bound=None,upper_bound=None)
    rows,source=_period_population(period)
    metrics=summarize(rows) if rows is not None else None
    known=(metrics or {}).get('net_paid_usd')
    upper=str(Decimal(known)+Decimal(source.get('unclassified_paid_FC_usd','0'))) if known is not None and source.get('ES_complete') else None
    return dict(status=source.get('status','unavailable'),period=period,lower_bound=known,upper_bound=upper,
        metrics=metrics,source_sha256=fingerprint(source),as_of=now.isoformat())


def collect_selective_business(session,pages,storefront,products,*,active_mode,scope=None,history_cache=None,
                               source_signature=None,current_templates=None,online_context=None,now=None,shared_order_facts=None):
    from .selective_sources import source_plan,history_period,checked_history_cache,context_from_cache,seal_history_cache
    now=now or datetime.now(timezone.utc)
    plan=source_plan(active_mode,scope)
    core_only=(scope or {}).get('catalog_only') is True
    signature=selective_history_signature(history_period(now))
    if source_signature is not None and source_signature!=signature:
        raise ValueError('selective_history_source_signature_changed')
    update=None
    try:cache=checked_history_cache(history_cache,signature,now)
    except ValueError:
        cache,current_templates=build_shared_history_cache(session,pages,storefront,products,signature,now,
            **(dict(used_templates_only=True) if core_only else {}),**(dict(prior_cache=history_cache) if history_cache is not None else {}))
        update=cache
    if current_templates is None:
        current_templates=(read_used_templates(session,pages,
            [identity for rows in cache['promotion_scenarios']['by_platform'].values() for scenario in rows for identity in scenario['coupon_template_ids']]) if core_only
            else {str(row['id']):row for row in pages(session,'/admin/market.Coupon/index')})
    from pricing_sources import active
    current_templates={str(key):dict(row,_current_active=active(row,now,coupon=True)) for key,row in current_templates.items()}
    monthly=None
    if plan['refresh_monthly_target']:
        closed=cache['daily_rollups'].get('closed_month')
        today=now.astimezone(TZ).date()
        expected=dict(start=today.replace(day=1).isoformat(),end=(today-timedelta(days=1)).isoformat())
        if not closed or closed['period']!=expected:
            closed=_selective_closed_month_rollup(now)
            rollups=dict(cache['daily_rollups'],closed_month=closed)
            cache=seal_history_cache(cache['historical_discount_mix'],cache['original_history_replay'],cache['promotion_scenarios'],rollups,signature,datetime.fromisoformat(cache['created_at']))
            update=cache
        try:current=_today_summary(session,pages,now)
        except (ValueError,OSError) as error:current=dict(status='unavailable',net_paid_usd=None,reason=type(error).__name__)
        lower,upper=closed.get('lower_bound'),closed.get('upper_bound')
        complete_today=current.get('status')=='complete' and current.get('net_paid_usd') is not None
        mtd=str(Decimal(lower)+Decimal(current['net_paid_usd'])) if lower is not None and complete_today else lower
        monthly=dict(amount=None,mtd=mtd,mtd_exact=mtd if closed['status']=='complete' and complete_today else None,
            mtd_lower_bound=mtd,mtd_upper_bound=str(Decimal(upper)+Decimal(current['net_paid_usd'])) if upper is not None and complete_today else upper,
            through_date=today.isoformat() if complete_today else expected['end'],today=current,closed_day_rollup=closed,
            target_scope='site266_FC27_Coins',target_basis='net_paid_USD',status='target_not_configured')
    if shared_order_facts is not None and online_context is not None:
        online_context=attach_shared_marketing(online_context,shared_order_facts)
    context=context_from_cache(cache,plan,current_templates,now,monthly=monthly,online=online_context)
    return dict(context=context,private_updates=dict(history_cache=update) if update else {},source_plan=plan)

def _historical_provider_now():
    return datetime.now(timezone.utc)


def historical_period(period, *, now=None):
    """Resolve a closed payment window in the existing business timezone."""
    from datetime import date
    reference = now or _historical_provider_now()
    if reference.tzinfo is None:
        raise ValueError('historical_provider_timezone_missing')
    today = reference.astimezone(TZ).date()
    aliases = {'7d_closed': '7d', '14d_closed': '14d', '28d_closed': '28d',
               'previous_calendar_month': 'last_complete_month', 'month': 'last_complete_month'}
    selector = str(period) + 'd' if type(period) is int and period in (7, 14, 28) else period
    if isinstance(selector, str):
        selector = aliases.get(selector, selector)
        if selector in ('7d', '14d', '28d'):
            end_exclusive = today
            start = today - timedelta(days=int(selector[:-1]))
        elif selector == 'last_complete_month':
            end_exclusive = today.replace(day=1)
            start = (end_exclusive - timedelta(days=1)).replace(day=1)
        else:
            raise ValueError('historical_provider_period_invalid')
    elif isinstance(period, dict) and set(period) == {'start', 'end'}:
        start, end = (date.fromisoformat(period[key]) for key in ('start', 'end'))
        if start.isoformat() != period['start'] or end.isoformat() != period['end']:
            raise ValueError('historical_provider_period_invalid')
        end_exclusive, selector = end + timedelta(days=1), 'explicit_closed_period'
    else:
        raise ValueError('historical_provider_period_invalid')
    if not 1 <= (end_exclusive - start).days <= 31 or end_exclusive > today:
        raise ValueError('historical_provider_period_not_closed_or_too_large')
    lower = datetime.combine(start, datetime.min.time(), TZ)
    upper = datetime.combine(end_exclusive, datetime.min.time(), TZ)
    return dict(period_selector=selector, period=dict(start=start.isoformat(), end=(end_exclusive - timedelta(days=1)).isoformat()),
                paid_window=dict(start=start.isoformat(), end_exclusive=end_exclusive.isoformat(), timezone='Asia/Shanghai'),
                paid_window_start=lower.isoformat(), paid_window_end_exclusive=upper.isoformat(), timezone='Asia/Shanghai')


def _curve_order_offer(retained, points, code, coupons, *, regular=None, discount=None, code_names=None):
    """Use the native order and its shared same-order redemption record."""
    if retained is None or points != 0 or not isinstance(coupons, list):
        return None
    if code and not coupons and 0 < retained < 100:
        if re.fullmatch(r'[A-Za-z0-9_-]{1,80}', code):
            if code_names is not None:
                code_names.add(code)
            return dict(kind='code', code_ref=fingerprint(code.casefold()))
    elif not code and retained == 100 and len(coupons) == 1 and regular is not None and discount is not None:
        redemption = coupons[0]
        template = str(redemption.get('templateId'))
        # The shared producer only includes original same-order logs with use_time.
        # Older pins preserve the IDs and the ES cash discount without redundant log fields.
        if (template in CURVE_COUPON_ELIGIBILITY and str(redemption.get('id', '')).isdigit()
                and (redemption.get('status') in (None, '') or str(redemption['status']) == '1')
                and 0 < discount <= regular):
            return dict(kind='coupon', template_id=template, evidence_ref=fingerprint(redemption),
                        historical_regular_usd=str(regular), historical_discount_usd=str(discount))
    elif not code and retained == 100 and not coupons and discount == 0:
        return {'kind':'none'}
    return None


def shared_curve_attachment(shared, scope, *, as_of, code_names=None):
    """Convert one fixed shared ES/Admin snapshot into private FC pricing inputs."""
    from .financial import instant
    from .planning_baskets_v6 import PAID_SCOPE

    coverage = shared['coverage']
    dataset = shared.get('dataset') or {}
    as_of = instant(as_of)
    capture = instant(coverage['captured_at']) if coverage.get('captured_at') else None
    if (not coverage.get('publication_id') or not coverage.get('source_revision')
            or capture is None or capture > as_of or not dataset):
        return None
    labels, discounts, identities = defaultdict(set), defaultdict(set), defaultdict(set)
    for row in dataset['rows']:
        token = row['订单号']
        labels[token].add(str(row.get('产品类型') or 'unknown'))
        discounts[token].add(amount(row.get('折扣金额')))
    identity_catalog = shared.get('identity_catalog') or {}
    for row in identity_catalog.get('rows', ()):
        identities[hashlib.sha256(row['order_no'].encode()).hexdigest()].add(str(row['site_id']))
    from channel_effects import fraud
    from channel_source import apply_cost_overrides

    settings = apply_cost_overrides(dict(sources={}))
    tests = settings['testOrders']
    projected = []
    gaps = Counter()
    for order in shared['rows']:
        if str(order.get('site_id')) != '266' or str(order.get('gid')) != '1327':
            raise ValueError('curve_shared_native_order_scope')
        number = order['order_no']
        hashed = hashlib.sha256(number.encode()).hexdigest()
        if str(order.get('pay_status')) != '1':
            continue
        status = str(order.get('status_format') or '')
        paid = amount(order.get('amount_usd_format'))
        test = tests.get(number)
        if (status.startswith('已退款') or fraud({'status':status}) or test
                and str(test.get('gid')) == '1327' and amount(test.get('salesUsd')) == paid):
            continue
        types = labels.get(hashed, set())
        if types != {'货币(Gold)'}:
            if not types or 'unknown' in types or '货币(Gold)' in types:
                gaps['shared_product_identity_unresolved'] += 1
            continue
        if identities.get(hashed) != {'266'}:
            gaps['shared_order_identity_ambiguous'] += 1
            continue
        projection = order.get('fc27_coins')
        if not projection or instant(projection['observed_at']) > as_of:
            projection = {}
            gaps['shared_native_coin_quantity_unavailable'] += 1
        tracking = order.get('tracking') or {}
        order_code = str(order.get('discount_code') or '').strip()
        tracked_code = str(tracking.get('code') or '').strip()
        es_discount = next(iter(discounts[hashed])) if len(discounts[hashed]) == 1 else None
        promotion = None
        if not order_code or not tracked_code or order_code.casefold() == tracked_code.casefold():
            promotion = _curve_order_offer(amount(projection.get('retained_percent')), amount(projection.get('points')),
                order_code or tracked_code, tracking.get('coupons'), regular=amount(projection.get('regular_usd')),
                discount=es_discount, code_names=code_names)
        if promotion and promotion['kind'] != 'none' and (projection.get('single_line_unit_purchase') is not True
                or projection.get('region_id') != 0):
            promotion = None
        row = dict(order_key=hashlib.sha256(('site266:FC27:Coins:' + number).encode()).hexdigest(),
                   paid_at=instant(order['paytime']).isoformat(),
                   available_at=max(capture, instant(projection['observed_at'])).isoformat() if projection else capture.isoformat(),
                   platform=projection.get('platform'), base_k=projection.get('purchase_k'),
                   bonus_k=projection.get('bonus_k'), delivered_k=projection.get('delivered_k'),
                   single_line_unit_purchase=projection.get('single_line_unit_purchase'),
                   region_id=projection.get('region_id'), promotion_path=promotion,
                   promotion_basis='Admin_ratio_points_code_same_order_coupon_log_and_ES_discount'
                                   if promotion else None,
                   merchandise_before_discount_usd=projection.get('regular_usd'),
                   actual_es_discount_usd=str(es_discount) if es_discount is not None else None,
                   cost_cny=None, status=status)
        row['source_sha256'] = fingerprint(dict(row=row, shared_source_revision=coverage['source_revision'],
                                               native_projection=projection.get('source_sha256')))
        projected.append(row)
    lower = instant(scope['start'] + ' 00:00:00')
    upper = instant(scope['end'] + ' 00:00:00') + timedelta(days=1)
    population_complete = bool(coverage.get('admin_complete') and not coverage.get('missing_days')
        and (identity_catalog.get('complete') or identity_catalog.get('fc27_paid_scope_complete') is True)
        and settings['sources']['accounting']['status'] == 'available'
        and not gaps['shared_product_identity_unresolved'] and not gaps['shared_order_identity_ambiguous'])
    proof = dict(population_scope=PAID_SCOPE, population_status='complete' if population_complete else 'partial',
                 window_complete=population_complete, paid_window_start=lower.isoformat(),
                 paid_window_end_exclusive=upper.isoformat(), shared_publication_id=coverage['publication_id'],
                 shared_source_revision=coverage['source_revision'],
                 fc27_projection_revision=coverage.get('fc27_projection_revision'),
                 coverage_gaps=dict(+gaps))
    revision = fingerprint(dict(rows=projected, coverage=proof))
    observed = max([capture] + [instant(row['available_at']) for row in projected])
    return dict(period={k:scope[k] for k in ('start','end')}, historical_orders=projected,
                historical_orders_coverage=dict(proof,source_sha256=revision),
                available_at=observed.isoformat(), source_sha256=revision)


def _recent_curve_native_rows(session, filters, *, limit=1000):
    """Count native joined rows for pagination and count each paid order only once."""
    from channel_source import search

    fields = ('site_id', 'gid', 'pay_status', 'status_format', 'paytime', 'aid',
              'content', 'show_game_pro', 'amount_usd_format', 'before_discount',
              'discount', 'points', 'discount_code', 'is_region_price')
    originals, identities = {}, {}
    seen_pages = set()
    total, fetched = None, 0
    for page in range(1, 501):
        status, payload = session.get_admin('/admin/order.Order/index', page=page,
                                            limit=limit, order='id,desc', **search(filters))
        data = payload.get('data') or {}
        rows, count = data.get('list'), int(data.get('total', -1))
        if status != 200 or payload.get('code') != 1 or not isinstance(rows, list) or not 0 <= count <= 100000:
            raise ValueError('admin_page_failed')
        if total is None:
            total = count
        if total != count or len(rows) > limit:
            raise ValueError('admin_pagination_changed')
        page_identity = tuple(sorted(str(row.get('id') or '') for row in rows))
        if page_identity in seen_pages:
            raise ValueError('admin_duplicate_page')
        seen_pages.add(page_identity)
        for row in rows:
            ident, order = str(row.get('id') or ''), row.get('order_no')
            if not ident.isdecimal() or int(ident) <= 0 or not isinstance(order, str) or not order.strip():
                raise ValueError('recent_curve_native_identity_missing')
            if identities.setdefault(order, ident) != ident:
                raise ValueError('recent_curve_native_identity_conflict')
            previous = originals.setdefault(ident, row)
            if order != previous['order_no'] or any(row.get(key) != previous.get(key) for key in fields):
                raise ValueError('recent_curve_native_identity_conflict')
        fetched += len(rows)
        if fetched == total:
            return list(originals.values()), fetched
        if not rows or fetched > total:
            break
    raise ValueError('admin_incomplete_pages')


def collect_recent_curve_population(manager, closed, paid_cutoff):
    """Add only today's scoped native observations to the saved closed-day evidence."""
    from channel_source import apply_cost_overrides
    from channel_effects import fraud
    from .financial import instant
    from .planning_baskets_v6 import HISTORICAL_SCOPE, PAID_SCOPE

    cutoff = instant(paid_cutoff).astimezone(TZ)
    midnight = cutoff.replace(hour=0, minute=0, second=0, microsecond=0)
    proof = (closed or {}).get('historical_orders_coverage') or {}
    closed_rows = (closed or {}).get('historical_orders') or []
    lower, upper = (proof.get(key) for key in ('paid_window_start', 'paid_window_end_exclusive'))
    start = instant(lower) if lower else midnight
    archive_complete = bool(lower and upper and start <= cutoff - timedelta(days=3) and instant(upper) == midnight
                            and proof.get('window_complete') is True and proof.get('population_status') == 'complete'
                            and proof.get('population_scope') in (PAID_SCOPE, HISTORICAL_SCOPE)
                            and proof.get('source_sha256') == closed.get('source_sha256'))
    if not lower or not upper or instant(upper) != midnight:
        closed_rows = []
    else:
        closed_rows = [row for row in closed_rows if row.get('paid_at')
                       and start <= instant(row['paid_at']) < midnight]

    settings = apply_cost_overrides(dict(sources={}))
    tests = settings['testOrders']
    rows, unknown, seen = [], 0, set()
    latest = cutoff.strftime('%Y-%m-%d %H:%M:%S')
    earliest = midnight.strftime('%Y-%m-%d %H:%M:%S')
    batch, raw_count = _read_recent_curve_batch(manager, [('site_id', '=', '266'), ('gid', '=', '1327'),
                  ('pay_status', '=', '1'), ('paytime', 'RANGE', earliest + ',' + latest),
                  ('cid', '=', '1')]) if cutoff > midnight else ([], 0)
    observed = _historical_provider_now()
    if observed < cutoff:
        raise RecentCurveReadFailure('source_observation_precedes_cutoff')
    status2_refunds = 0
    for raw in batch:
        sn, paytime = raw.get('order_no'), raw.get('paytime')
        if (not isinstance(sn, str) or not sn or sn in seen or str(raw.get('site_id')) != '266'
                or str(raw.get('gid')) != '1327'
                or not isinstance(paytime, str) or not earliest <= paytime <= latest):
            raise RecentCurveReadFailure('source_order_scope_invalid')
        seen.add(sn)
        try:
            paid_at = instant(paytime)
        except ValueError:
            raise RecentCurveReadFailure('source_order_scope_invalid') from None
        if not midnight <= paid_at <= cutoff:
            raise RecentCurveReadFailure('source_order_scope_invalid')
        status = str(raw.get('status_format') or '')
        pay_status = str(raw.get('pay_status'))
        if pay_status == '2' and status.startswith('已退款'):
            status2_refunds += 1
            continue
        if pay_status != '1':
            raise RecentCurveReadFailure('source_order_scope_invalid')
        test = tests.get(sn)
        paid = amount(raw.get('amount_usd_format'))
        if (status.startswith('已退款') or fraud({'status': status}) or
                test and str(test.get('gid')) == '1327' and amount(test.get('salesUsd')) == paid):
            continue
        if paid_at == cutoff:
            continue
        quantity = _quantity(raw)
        if quantity is None:
            unknown += 1
        regular = amount(raw.get('before_discount'))
        no_deduction = (regular is not None and paid == regular and amount(raw.get('discount')) == 100
                        and amount(raw.get('points')) == 0 and not raw.get('discount_code'))
        order = dict(order_key=hashlib.sha256(('site266:FC27:Coins:' + sn).encode()).hexdigest(),
                     paid_at=paid_at.isoformat(), available_at=observed.isoformat(), platform=_platform(raw),
                     base_k=quantity['purchase_k'] if quantity else None,
                     bonus_k=quantity['bonus_k'] if quantity else None,
                     delivered_k=quantity['delivered_k'] if quantity else None,
                     single_line_unit_purchase=bool(quantity and len(quantity['lines']) == 1
                                                    and quantity['lines'][0]['multiplier'] == 1),
                     region_id=0 if str(raw.get('is_region_price')) == '0' else None,
                     promotion_path={'kind':'none'} if no_deduction else None, cost_cny=None, status=status)
        order['source_sha256'] = fingerprint(order)
        rows.append(order)
    complete = archive_complete and settings['sources']['accounting']['status'] == 'available'
    coverage = dict(population_scope=PAID_SCOPE, population_status='complete' if complete else 'partial',
                    window_complete=complete, paid_window_start=start.isoformat(), paid_window_end_exclusive=cutoff.isoformat(),
                    closed_archive_revision=(closed or {}).get('source_sha256'), native_rows=len(batch),
                    native_raw_rows=raw_count, native_status2_refunds_excluded=status2_refunds,
                    native_quantity_unparsed=unknown, native_today_only=True)
    rows = [*closed_rows, *rows]
    source_revision = fingerprint(dict(rows=rows, coverage=coverage))
    return dict(historical_orders=rows, source_sha256=source_revision, available_at=observed.isoformat(),
                historical_orders_coverage=dict(coverage, source_sha256=source_revision))


def _historical_existing_day_blocks(period):
    """File existence only; original reader remains responsible for archive validation."""
    from pathlib import Path
    from coins_evidence import CoinsEvidence
    root = Path(CoinsEvidence().channel_root) / 'days'
    current = datetime.fromisoformat(period['start']).date()
    stop = datetime.fromisoformat(period['end']).date()
    blocks, missing, begin, previous = [], [], None, None
    while current <= stop:
        if (root / (current.isoformat() + '.json')).is_file():
            if begin is None:begin = current
            previous = current
        else:
            missing.append(current.isoformat())
            if begin is not None:
                blocks.append(dict(start=begin.isoformat(), end=previous.isoformat()))
                begin = None
        current += timedelta(days=1)
    if begin is not None:blocks.append(dict(start=begin.isoformat(), end=previous.isoformat()))
    return blocks, missing


def _historical_existing_ES_coverage(period):
    """Existing manifests/XLSX only; never launches an export or an Admin request."""
    from coins_evidence import CoinsEvidence, es_metadata, GOLD
    reader = CoinsEvidence()
    metadata, coverage = es_metadata(period['start'], period['end'], reader.archive)
    return dict(status='complete' if coverage.get('complete') else 'partial',
        source_sha256=coverage.get('source_sha256'), captured_at=coverage.get('captured_at'),
        parsed_files=coverage.get('files'), identified_Gold_orders=sum(value.get('product') == GOLD for value in metadata.values()),
        scope='ES product identity coverage, not Admin-qualified eligible orders or proof that missing canonical days have zero orders')


def _historical_provider_reason(error):
    reason = str(error)
    prefixes = ('historical_', 'history_', 'canonical_', 'coins_', 'admin_', 'invalid_', 'incomplete_', 'duplicate_', 'day_', 'native_', 'pricing_')
    return reason if reason.startswith(prefixes) and re.fullmatch(r'[a-zA-Z0-9_.:-]{1,100}', reason) else type(error).__name__


def _historical_native_population(period, session, pages, *, pricing_only=False, native_rows=None):
    """Fill only explicitly requested missing days using the original accounting and ES identity."""
    from pathlib import Path
    import channel_source as channel
    from channel_effects import accounting_row, fraud
    from coins_evidence import CoinsEvidence, es_metadata, GOLD
    start, end = period['start']+' 00:00:00', period['end']+' 23:59:59'
    native = list(native_rows) if native_rows is not None else pages(session, '/admin/order.Order/index', [('site_id','=','266'), ('gid','=','1327'),
                   ('paytime','RANGE',start+','+end)], 100)
    if any(str(r.get('site_id'))!='266' or str(r.get('gid'))!='1327' or not start<=str(r.get('paytime'))<=end for r in native):
        raise ValueError('historical_native_paid_scope_not_honored')
    reader = CoinsEvidence()
    meta, ES = es_metadata(period['start'], period['end'], reader.archive)
    normalized, logs, accounting = [], [], channel.apply_cost_overrides(dict(sources={}))
    cost_source = None
    if native:
        discounts = [] if pricing_only else pages(session, '/admin/market.Discount/index')
        templates = [] if pricing_only else pages(session, '/admin/market.Coupon/index')
        names = sorted({str(r['order_no']) for r in native})
        for offset in range(0,len(names),100):
            group = names[offset:offset+100]
            batch = pages(session, '/admin/user.MemberCouponLog/index', [('site_id','=','266'), ('order_no','IN',','.join(group))])
            if any(str(r.get('site_id'))!='266' or str(r.get('order_no')) not in group for r in batch):
                raise ValueError('historical_native_coupon_scope_not_honored')
            logs.extend(batch)
        if pricing_only:
            # These lookups only label attribution/cost coverage in the original
            # normalizer. Paid USD, status and real coupon-log identities remain
            # original; actual discount USD comes from the matched ES row below.
            deliveries,directory,mapping=[],{},dict(entries=[])
            cost_source=dict(status='not_collected',reason='historical_CNY_cost_and_attribution_not_required_for_pricing_USD_mix')
        else:
            deliveries, cost_source = channel.load_costs()
            mapping = json.loads(Path(channel.__file__).with_name('channel_mapping.json').read_text('utf-8'))
            directory_path = channel.SALES/'promoter_dir.json'
            directory = json.loads(directory_path.read_text('utf-8')) if directory_path.is_file() else {}
        normalized = channel.normalize(native,discounts,logs,templates,deliveries,directory,mapping)
        if pricing_only:
            for row in normalized:row['marketingDefinitionStatus']='not_collected_for_pricing'
    selected, missing, missing_usd = {}, 0, Decimal(0)
    for raw in normalized:
        row = accounting_row(raw,accounting.get('costOverrides',{}),accounting.get('testOrders',{}),admin_revenue=True)
        if row.get('testOrder') or fraud(row) or row.get('refunded') or str(row.get('payStatus'))!='1':
            continue
        info = meta.get(hashlib.sha256(raw['orderNo'].encode()).hexdigest())
        if info is None:
            missing += 1
            missing_usd += amount(row.get('salesUsd')) or Decimal(0)
        elif info['product']==GOLD:
            selected[raw['orderNo']] = (row,info)
    proof = dict(period=period,status='complete' if ES['complete'] and not missing else 'partial',
        canonical_archive_sha256=fingerprint(dict(native=native,normalized=normalized,cost_source=cost_source,accounting=accounting['sources']['accounting'])),
        ES_source_sha256=ES['source_sha256'],ES_complete=ES['complete'],missing_product_identity=missing,
        unclassified_paid_FC_usd=str(missing_usd),source_generated_at=_historical_provider_now().isoformat(),
        source_kind='native_Admin_backfill_original_accounting_existing_ES_no_shared_archive_write',native_rows=len(native))
    return selected, proof, {r['order_no']:r for r in native if r['order_no'] in selected}, {str(r['id']):r for r in logs}


def collect_historical_attachment(period, session, pages, *, observed_at=None):
    """One explicit private historical input; no writes, retries, public rows or live collect hook.

    observed_at is a source-controlled clock hint, never a user's historical as-of.
    It cannot backdate facts read by this invocation. Preserve each returned version
    in the private input store; consumers select versions by available_at.
    """
    from .financial import instant
    started = _historical_provider_now()
    clock_hint = observed_at or started
    if not isinstance(clock_hint, datetime) or clock_hint.tzinfo is None:
        raise ValueError('historical_provider_timezone_missing')
    window = historical_period(period, now=started)
    target = window['period']
    lower, upper = instant(window['paid_window_start']), instant(window['paid_window_end_exclusive'])
    source_parts, selected, gaps, selection = [], {}, Counter(), Counter()
    missing_days, failed_periods, ES = [], [], None
    preloaded_orders, preloaded_logs, native_backfills = {}, {}, []
    try:
        initial, provenance = _period_population(target)
    except (ValueError, OSError) as error:
        initial, provenance = None, dict(status='unavailable', reason=_historical_provider_reason(error))
        gaps['canonical_source_read_failed'] += 1
    if initial is not None:
        candidates = [(target, initial, provenance)]
        ES = dict(status='complete' if provenance.get('ES_complete') else 'partial',
                  source_sha256=provenance.get('ES_source_sha256'), scope='same-period ES join already checked by original population reader')
    else:
        try:
            blocks, missing_days = _historical_existing_day_blocks(target)
        except (ValueError, OSError) as error:
            blocks, missing_days = [], None
            gaps['canonical_day_inventory_unavailable'] += 1
        candidates = []
        for block in blocks:
            if block == target:
                population, proof = None, provenance  # Do not repeat the same failed exact-range read.
            else:
                try:
                    population, proof = _period_population(block)
                except (ValueError, OSError) as error:
                    population, proof = None, dict(status='unavailable', reason=_historical_provider_reason(error))
            if population is None:
                failed_periods.append(dict(period=block, reason=proof.get('reason', 'canonical_period_cache_missing')))
            else:
                candidates.append((block, population, proof))
        try:
            ES = _historical_existing_ES_coverage(target)
        except (ValueError, OSError) as error:
            ES = dict(status='unavailable', reason=_historical_provider_reason(error))
            gaps['existing_ES_read_failed'] += 1
        blocks = []
        for day in missing_days or []:
            previous = datetime.fromisoformat(blocks[-1]['end']).date() if blocks else None
            current = datetime.fromisoformat(day).date()
            if previous and current==previous+timedelta(days=1) and (current-datetime.fromisoformat(blocks[-1]['start']).date()).days<28:
                blocks[-1]['end'] = day
            else:
                blocks.append(dict(start=day,end=day))
        for block in blocks:
            try:
                population, proof, native, used = _historical_native_population(block,session,pages)
                candidates.append((block,population,proof))
                preloaded_orders.update(native);preloaded_logs.update(used)
                native_backfills.append(dict(period=block,source_sha256=proof['canonical_archive_sha256'],status=proof['status']))
            except (ValueError,OSError,KeyError,TypeError) as error:
                failed_periods.append(dict(period=block,reason=_historical_provider_reason(error)))
                gaps['native_population_backfill_failed'] += 1
    unresolved_days = [day for day in missing_days or [] if not any(b['period']['start']<=day<=b['period']['end'] for b in native_backfills)]
    if unresolved_days:gaps['canonical_days_missing'] += len(unresolved_days)
    if failed_periods:gaps['canonical_periods_unavailable'] += len(failed_periods)
    for block, population, proof in candidates:
        source_parts.append(dict(period=block, **{key:proof.get(key) for key in
            ('status', 'canonical_archive_sha256', 'ES_source_sha256', 'source_generated_at', 'ES_complete', 'missing_product_identity', 'source_kind', 'unclassified_paid_FC_usd')}))
        for identity, pair in population.items():
            selection['canonical_eligible_observations'] += 1
            try:
                paid = instant(pair[0]['paidAt'])
            except (KeyError, ValueError):
                gaps['canonical_paid_at_unknown'] += 1
                continue
            if not lower <= paid < upper:
                selection['excluded_outside_paid_window'] += 1
                continue
            if identity in selected:
                raise ValueError('historical_provider_duplicate_canonical_identity')
            selected[identity] = pair
    selection['eligible_known_in_paid_window'] = len(selected)
    if selection['excluded_outside_paid_window']:gaps['canonical_paid_window_disagreement'] += selection['excluded_outside_paid_window']
    if any(part['status'] != 'complete' for part in source_parts):gaps['canonical_or_ES_population_partial'] += 1
    orders, logs = dict(preloaded_orders), dict(preloaded_logs)
    trace_failures = []
    current = datetime.fromisoformat(target['start']).date()
    stop = datetime.fromisoformat(target['end']).date()
    while current <= stop:
        end = min(current + timedelta(days=27), stop)
        part = dict(start=current.isoformat(), end=end.isoformat())
        part_lower = datetime.combine(current, datetime.min.time(), TZ)
        part_upper = datetime.combine(end + timedelta(days=1), datetime.min.time(), TZ)
        needed = {key:pair for key,pair in selected.items() if key not in orders and part_lower <= instant(pair[0]['paidAt']) < part_upper}
        if needed:
            try:
                native, used, _ = _live_traces(session, pages, part, needed)
                orders.update(native)
                for key, value in used.items():
                    if key in logs and logs[key] != value:raise ValueError('historical_provider_coupon_trace_conflict')
                    logs[key] = value
            except (ValueError, OSError) as error:
                trace_failures.append(dict(period=part, reason=_historical_provider_reason(error)))
                gaps['native_trace_read_failed'] += 1
                break  # No retry or repeated full scan on the same failure.
        current = end + timedelta(days=1)
    ready = {key:pair for key,pair in selected.items() if key in orders}
    selection['eligible_with_native_traces'] = len(ready)
    selection['eligible_without_native_traces'] = len(selected) - len(ready)
    if len(ready) < len(selected):gaps['eligible_native_trace_missing'] += len(selected) - len(ready)
    complete = (bool(source_parts) and missing_days is not None and not unresolved_days and not failed_periods and not trace_failures
                and all(part['status'] == 'complete' for part in source_parts) and ES.get('status') == 'complete'
                and not gaps['canonical_paid_at_unknown'] and not gaps['canonical_paid_window_disagreement'] and len(ready) == len(selected))
    aggregate_proof = dict(period=target, status='complete' if complete else 'partial', eligible_count=len(ready),
        canonical_archive_sha256=source_parts[0]['canonical_archive_sha256'] if len(source_parts) == 1 else fingerprint(source_parts),
        ES_source_sha256=ES.get('source_sha256') or fingerprint(ES), ES_complete=ES.get('status') == 'complete',
        source_generated_at=min((part['source_generated_at'] for part in source_parts if part.get('source_generated_at')), default=None),
        missing_product_identity=sum(part.get('missing_product_identity') or 0 for part in source_parts))
    verified_at = max(_historical_provider_now(), clock_hint)
    rows, metadata = historical_attachment(ready, orders, logs, aggregate_proof, verified_at)
    metadata.update(window)
    metadata.update(as_of=verified_at.isoformat(), available_at=verified_at.isoformat(),
        population_status='complete' if complete else 'partial' if source_parts else 'unavailable', window_complete=complete,
        population_selection=dict(selection), canonical_missing_days=missing_days,
        unresolved_population_days=unresolved_days,native_backfills=native_backfills,
        canonical_failed_periods=failed_periods, native_trace_failures=trace_failures, source_parts=source_parts,
        existing_ES_coverage=ES, request_is_independent_of_production_collect=True,
        population_scope='original Admin-qualified paid nonrefund nonfraud nontest site266 FC27 Coins cohort',
        refund_revision_coverage='not_collected_by_original_population_reader; later refunded orders are excluded, not fabricated as zero refund reversals',
        version_policy='append immutable source versions in private historical_inputs; latest available_at<=asof wins, never overwrite old revisions',
        longer_window_coverage='this exact paid window only; no relabelling another-period attachment')
    metadata['gaps'] = dict(Counter(metadata.get('gaps') or {}) + gaps)
    metadata['gaps']['historical_refund_revision_chain_not_collected'] = 1
    metadata['status'] = 'unavailable' if not source_parts else 'partial' if metadata['gaps'] or not complete else 'complete'
    metadata['source_sha256'] = fingerprint(dict(rows=rows, coverage={key:value for key,value in metadata.items() if key != 'source_sha256'}))
    return dict(period_selector=window['period_selector'], period=target, paid_window=window['paid_window'],
        as_of=verified_at.isoformat(), available_at=verified_at.isoformat(), source_sha256=metadata['source_sha256'],
        historical_orders=rows, historical_orders_coverage=metadata)


def historical_attachment_summary(private_input):
    """Only this aggregate projection may cross the public/API boundary."""
    return json.loads(json.dumps(private_input['historical_orders_coverage']))
