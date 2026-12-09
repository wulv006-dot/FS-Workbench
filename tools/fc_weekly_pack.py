"""Collect the FC27 weekly evidence pack on the manager's local machine."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlencode


ROOT = Path(__file__).resolve().parents[1]
REVIEW = ROOT / 'releases/fs-dashboard/fc-project-review/review.py'
SPEC = importlib.util.spec_from_file_location('fc_project_review', REVIEW)
review = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(review)
SWITCHES = '/etc/fc27-cloud/v6-price-perception.json'
BASE = 'http://127.0.0.1:8931'
WEEK = timedelta(days=7)
PARTIAL_EVIDENCE = ('缺少复盘子来源', 'Admin 区间指标保留', '同单已核子集')


@dataclass
class Source:
    key: str
    endpoint: str
    params: dict
    impact: str
    window: dict
    required: bool = True
    unavailable: str = ''


def period(start, end):
    return dict(start=str(start), end=str(end))


def sources(start):
    end = start + WEEK - timedelta(days=1)
    week = period(start, end)
    for label, shift in [('week', timedelta()), ('previous', WEEK)]:
        dates = period(start - shift, end - shift)
        # The requests and fetch commands use this plan. fetch's bearer RPC is for members.
        plan = review.request_plan('FC27', **dates)
        args = plan['metrics']['arguments']
        query = dict(profile=args['profile'], **dates, mode='fc-project-review')
        yield Source('review_' + label, '/range', query, '销售、客户、商品、价格与交付复盘', dates)
        yield Source('same_order_' + label, '/range', dict(query, view='same-order'), '同单收入与成本覆盖', dates)
        for prefix, filters in [('admin_', {}), ('admin_us_', dict(country_code='US'))]:
            yield Source(prefix + label, '/range', dict(args, mode='summary', **filters), '支付成功率、履约率和退款', dates)
    channel = dict(**week, gid='1327', status='valid')
    yield Source('profit_week', '/channels', dict(channel, mode='profit'), '逐日同单实际毛利（人民币）', week)
    for label, first in [('week', start), ('mtd', end.replace(day=1))]:
        dates = period(first, end)
        args = review.request_plan('FC27', **dates)['shipping']['arguments']
        yield Source('shipping_' + label, '/range', dict(args, mode='profit-history'), '发货人民币毛利及月目标进度', dates)
    for mode in ('coupon', 'code'):
        yield Source(mode, '/channels', dict(channel, mode=mode), '券或码汇总及其国家、支付、订单状态维度', week, False)
    yield Source('price_perception', SWITCHES, {}, '三平台当前价感开关', {'as_of': '读取时'}, False)
    for view in ('rank-overview', 'rank-trends'):
        for device in ('mobile', 'desktop'):
            path = f'http://127.0.0.1:8957/dashboard/analytics/seo/api/v1/snapshots/seo-{end}/{view}'
            query = dict(game='FC27', device=device, limit=100, cursor=0)
            if view == 'rank-trends':
                query['window'] = 90
            yield Source(view + '_' + device, path, query,
                         '自然搜索排名周对比', period(end-WEEK, end), False, '8957 需要 FS 会话 Cookie，管理者 SSH 身份头不足')
    yield Source('pricing', '/range', {'mode': 'coins-pricing-parameters'}, '计划参数与周阶梯', {'as_of': '读取时'},
                 False, '参数卡上线待核；旧 V3 plans 初始化写账本，weekly-ladder 无独立 GET')
    for key, params in [
            ('maintenance_effects', dict(kind='hermes_customer_tracking', action='phase_mid_effects',
                                         as_of=str(end), period='realized')),
            ('mail_receipts', dict(mode='hermes', structure='customer_tracking', view='phase_email_records')),
            ('mail_health', dict(mode='hermes', structure='customer_tracking', view='phase_email_config'))]:
        yield Source(key, '/advisor', params, '老客维护效果、邮件健康与回执', week, False,
                     '维护区惰性初始化可建表写策略；stored_only 未提供此视图')


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def load_finite_json(payload):
    def finite_number(token):
        value = float(token)
        if not math.isfinite(value):
            raise ValueError('非有限数值')
        return value
    return json.loads(payload, parse_float=finite_number, parse_constant=finite_number)


class ReadError(Exception):
    """Only locally generated, non-sensitive diagnostics go into the manifest."""


def read(source, budget):
    if source.endpoint == SWITCHES:
        command = ['cat', SWITCHES]
    else:
        url = BASE + source.endpoint + '?' + urlencode(source.params)
        seconds = int(min(120, budget) * 1000) / 1000
        command = ['curl', '-sS', '-m', f'{seconds:.3f}'.rstrip('0').rstrip('.'), '-w', '\\n%{http_code}',
                   '-H', 'X-Auth-User: wulv', url]
    connect_timeout = max(1, min(10, int(budget)))
    result = subprocess.run(['ssh', '-T', '-o', 'BatchMode=yes', '-o', f'ConnectTimeout={connect_timeout}', 'fs-187',
                             shlex.join(command)], capture_output=True, timeout=min(135, budget))
    if result.returncode:
        raise ReadError(f'SSH/远端读取失败（退出码 {result.returncode}）')
    if source.endpoint == SWITCHES:
        return None, result.stdout
    body, code = result.stdout.rsplit(b'\n', 1)
    status = int(code)
    return status, body


def attempt(source, budget):
    code, body = None, None
    try:
        code, payload = read(source, budget)
        if code in (401,403):
            return code, None, '授权失败'
        if code == 202:
            return code, None, 'pending'
        if code not in (None,200):
            return code, None, f'HTTP {code}'
        body = load_finite_json(payload)
        if isinstance(body,dict) and (body.get('status') == 'pending' or
                (body.get('archive') or {}).get('nativeStatus') == 'pending'):
            return code, body, 'pending'
        return code, body, coverage(source,body)
    except ReadError as exc:
        return code, None, str(exc)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return code, None, f'SSH 或远端读取失败（{type(exc).__name__}）'
    except (ValueError, OverflowError):
        return code, None, '源响应无法解析为有效 JSON 或不符合合同'
    except (TypeError, AttributeError, KeyError, IndexError):
        return code, body, '源响应格式或必要字段不符合合同'


def day_coverage(rows, field, window, valid):
    days = review.interval('FC27', window['start'], window['end'])
    labels = [r.get(field) for r in rows]
    if any(d not in days for d in labels) or len(labels) != len(set(labels)):
        return '存在重复或窗口外日期'
    covered = {r[field] for r in rows if valid(r)}
    return '缺少有效日 ' + ', '.join(d for d in days if d not in covered) if covered != set(days) else ''


def admin_day_gaps(admin, window):
    days = review.interval('FC27', **window)
    rows = admin.get('rows')
    if admin.get('labelsVerified') is not True or not isinstance(rows,list):
        return 'labelsVerified 或 rows 未核，缺少有效日 ' + ', '.join(days)
    seen, covered, invalid = set(), set(), set()
    amounts, orders = Decimal(0), 0
    for row in rows:
        label = row.get('date', '') if isinstance(row,dict) else ''
        if not isinstance(label,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}(?: (?:[01]\d|2[0-3]):00)?', label):
            return '逐日标签无效'
        day = label[:10]
        if (label in seen or day not in days or type(row.get('orders')) is not int
                or type(row.get('amount')) not in (int,float)):
            invalid.add(day)
            continue
        seen.add(label)
        covered.add(day)
        amounts += Decimal(str(row['amount']))
        orders += row['orders']
    missing = sorted((set(days) - covered) | invalid)
    if missing:
        return '缺少有效日 ' + ', '.join(missing)
    totals = admin['metrics']
    revenue = totals.get('revenueUsd', {}).get('value')
    if orders != totals.get('orders', {}).get('value') or type(revenue) not in (int,float) or abs(amounts-Decimal(str(revenue))) > Decimal('.02'):
        return '逐日销售额或订单数与区间未核平'
    return ''


def count_value(value):
    return value if type(value) is int and value >= 0 else '未知'


def cost_source_status(body, same_order):
    source = (body.get('revisions', {}).get('channelCost', {}) if same_order else
              body['sources'].get('cost', {}))
    return source.get('status') if isinstance(source, dict) else None


def cost_scope(body, same_order, row_count, day_count):
    totals = body['totals' if same_order else 'denominator']
    status = cost_source_status(body, same_order)
    covered, completed, missing, pending = (count_value(totals.get(k)) for k in
                                           ('coveredOrders','completedOrders','missingCostOrders','pendingOrders'))
    detail = (f'日期行 {row_count}/{day_count}，已完成成本覆盖 {covered}/{completed}，'
              f'缺成本 {missing}，待完成 {pending}')
    if status in ('partial', 'unavailable', 'available', 'complete'):
        detail += f'，成本源 {status}'
    if status == 'partial':
        detail += '（已完成未匹配成本保持未知）'
    return detail


def cost_coverage(body, window, *, same_order):
    if body.get('status') == 'unavailable':
        return '同单来源不可用（unavailable）'
    field = 'date' if same_order else 'key'
    amounts = ('grossCny','coveredSalesCny','actualCostCny') if same_order else ('profitCny','saleCny','costCny')
    totals = body['totals' if same_order else 'denominator']
    rows = body['daily' if same_order else 'trend']
    days = review.interval('FC27', **window)
    labels = [row.get(field) for row in rows]
    if any(d not in days for d in labels) or len(labels) != len(set(labels)):
        return '同单日期重复或超出窗口'

    def limitation(row):
        covered, completed, missing, pending, orders = (count_value(row.get(k)) for k in
                ('coveredOrders','completedOrders','missingCostOrders','pendingOrders','orders'))
        if '未知' in (covered, completed, missing, pending, orders):
            return '订单分母未核'
        if missing or covered != completed:
            return '已完成订单成本未核全'
        if count_value(row.get('missingSalesOrders' if same_order else 'missingRevenueOrders')) != 0:
            return '收入未核全'
        if any(type(row.get(k)) not in (int,float) for k in amounts):
            return '收入、成本或毛利金额缺失'
        if orders != completed + pending or (not covered and (orders or any(row[k] for k in amounts))):
            return '订单数与已核金额不符'
        if not same_order:
            status = row.get('coverageStatus')
            if (status == 'partial' and pending and body.get('completeDayOnly') is True
                    and body.get('revenueBasis') == 'admin_order_cny'):
                return ''  # profit_view marks pending orders partial outside its completed-order denominator.
            if status != 'complete' or pending:
                return '覆盖状态未核'
        return ''

    status = body.get('status')
    reasons = []
    if status != ('complete' if same_order else 'available'):
        reasons.append('视图 partial' if status == 'partial' else '来源状态未核')
    issue = limitation(totals)
    if issue:
        reasons.append('区间' + issue)
    absent = [day for day in days if day not in labels]
    if absent:
        reasons.append('缺日期行 ' + ', '.join(absent))
    invalid = {}
    for row in rows:
        issue = limitation(row)
        if issue:
            invalid.setdefault(issue, []).append(row[field])
    reasons.extend(reason + '（有日行）' + ', '.join(dates) for reason, dates in invalid.items())
    if same_order:
        receipt = body.get('coverage', {})
        if receipt.get('adminComplete') is not True:
            reasons.append('Admin 区间覆盖未核全')
        for key, label in [('missingDays','Admin'), ('missingCompletedStatusDays','完成状态')]:
            missing = [d for d in days if d in receipt.get(key, [])]
            if missing:
                reasons.append(label + '缺回执 ' + ', '.join(missing))
        if totals.get('pendingOrders'):
            reasons.append('待完成订单尚无最终毛利')
        elif any(row.get('pendingOrders') for row in rows):
            reasons.append('逐日待完成数与区间不符')
    elif not reasons and (totals.get('coverageStatus') == 'partial' or any(r.get('coverageStatus') == 'partial' for r in rows)):
        counts = ('orders','pendingOrders','completedOrders','coveredOrders')
        if any(sum(row[k] for row in rows) != totals[k] for k in counts):
            reasons.append('逐日订单分母与区间不符')
        # The producer rounds each daily amount and the interval separately to cents.
        tolerance = Decimal('.005') * (len(rows) + 1)
        if any(abs(sum(Decimal(str(row[k])) for row in rows) - Decimal(str(totals[k]))) > tolerance
               for k in amounts):
            reasons.append('逐日金额与区间不符')
        if cost_source_status(body, False) not in ('complete','available','partial'):
            reasons.append('成本源状态未核')
    if reasons:
        return '同单已核子集，' + '；'.join([cost_scope(body, same_order, len(rows), len(days)), *reasons])
    return ''


def product_category_gap(receipts):
    products = receipts.get('products', {})
    if count_value(products.get('totalOrders')) != 0 or count_value(products.get('coveredOrders')) != 0:
        return ''
    totals = receipts.get('totals', {})
    categories = receipts.get('categories', {})
    covered, total = (categories.get(k) for k in ('coveredOrders','totalOrders'))
    if type(total) is int and type(covered) is int and 0 <= covered < total:
        return f'已识别适用 0 单，尚有 {total-covered} 单类别未知（类别已核 {covered}/{total}）'
    if (categories.get('status') != 'complete' or totals.get('status') != 'complete'
            or count_value(total) == '未知' or count_value(covered) != total
            or count_value(totals.get('coveredOrders')) != total or count_value(totals.get('totalOrders')) != total):
        return '类别分母未核全，适用球员卡／SBC 订单数未知'
    return ''


def coverage(source, body):
    """Check the reporting window and actual business fields even on HTTP 200."""
    if not isinstance(body, dict) or body.get('error'):
        return '响应格式错误或来源报错'
    mode = source.params.get('mode')
    window = source.window
    if source.endpoint == SWITCHES:
        return '' if all(body.get(p) in ('off', 'shadow', 'live') for p in ('PS', 'XBOX', 'PC')) else '缺少有效平台开关'
    if mode == 'summary':
        admin = body['profile']['supplement']
        filters, scope = admin['filters'], admin['effective_scope']
        country = source.params.get('country_code', '')
        bounds = [window['start'] + ' 00:00', str(date.fromisoformat(window['end']) + timedelta(days=1)) + ' 00:00']
        if (body.get('stale') or admin.get('stale') or admin.get('status') != 'available'
                or filters.get('date') != bounds or filters.get('pay_status') != 1 or filters.get('site') != ''
                or str(filters.get('game')) != '1327' or filters.get('country_code', '') != country
                or any(filters.get(k) for k in ('product_type','cid','client','discount_code','pay_type','order_status'))
                or scope.get('country_code') != (country or 'all') or scope.get('site') != 'all'
                or str(scope.get('game')) != '1327' or scope.get('period') != dict(zip(('start','end'), bounds))):
            return 'Admin 日期、国家、站点、游戏、付款筛选或归档状态不符'
        required = ('orders','revenueUsd','refundOrders','refundAmountUsd','paymentSuccessRatePct','fulfillmentRatePct')
        metrics = admin['metrics']
        absent = [k for k in required if metrics.get(k, {}).get('status') != 'available'
                  or metrics[k].get('value') is None]
        issues = [issue for issue in ('缺少指标 ' + ', '.join(absent) if absent else '',
                                      admin_day_gaps(admin, window)) if issue]
        return 'Admin 区间指标保留，' + '；'.join(issues) if issues else ''
    if mode == 'profit-history':
        def valid(row):
            scope = row.get('scope', {})
            return (row.get('status') == 'available' and not row.get('stale')
                    and row.get('sourceContract') == 'order-shipping-v1' and row.get('currency') == 'CNY'
                    and row.get('profileKey') == 'FC27' and str(scope.get('orderStatus')) == '-1'
                    and str(scope.get('orderAreaId')) == '0'
                    and scope.get('sites') == 'all-websites' and str(scope.get('orderGameId')) == '1322'
                    and str(scope.get('orderProductType')) == '-1'
                    and all(row.get(k) is not None for k in ('salesCny', 'costCny', 'profitCny')))
        return day_coverage(body['history']['daily'], 'date', window, valid)
    if mode == 'fc-project-review':
        if source.params.get('view') == 'same-order':
            if body.get('profile') != 'FC27' or body.get('scope') != 'all' or body.get('period') != window:
                return '同单视图范围不符'
            return cost_coverage(body, window, same_order=True)
        packet, = body['packets']
        if (packet.get('game') != 'FC27' or packet.get('scope') != 'all' or
                any(packet.get(k) != v for k,v in window.items())):
            return '复盘包游戏、站点或日期不符'
        missing = [k for k in ('salesUsd','orders','payingCustomers','newCustomers','profitCny') if packet['kpi'].get(k) is None]
        orders = packet.get('ordersData', {})
        category_gap = product_category_gap(orders.get('coverage', {}))
        if category_gap:
            missing.append('ordersData.coverage.categories（' + category_gap + '）')
        if not isinstance(orders.get('products'), list) or orders.get('status') == 'unavailable':
            missing.append('products')
        delivery = orders.get('delivery', {})
        if delivery.get('status') == 'unavailable':
            detail = '上游归档 unavailable'
            if delivery.get('rows') == []:
                detail += '，无样本行'
            if 'Order 交付事件抽样本次未取得，无法核验全程时长' in packet.get('coverage', []):
                detail += '，交付事件抽样未取得'
            if delivery.get('reason') == '完成发货时点和完整问题事件资料不在已读订单快照。':
                detail += '，订单快照缺完成发货时点与完整问题事件'
            missing.append(f'ordersData.delivery（{detail}，无法核验交付全程时长）')
        elif delivery.get('status') not in ('partial','complete') or any(delivery.get(k) != v for k,v in window.items()):
            missing.append('ordersData.delivery（交付样本状态或起止日期未核，无法比较全程时长）')
        prices = packet.get('prices', {})
        if (not prices.get('tiers') or any(prices.get(k) != v for k,v in window.items())
                or any(t.get('medianUsd') is None for t in prices['tiers'])):
            missing.append('prices')
        lifecycle = orders.get('customerLifecycle')
        if not isinstance(lifecycle, list) or (packet['kpi'].get('orders') and not lifecycle):
            missing.append('ordersData.customerLifecycle')
        elif any(row.get('lifecycle') in ('new', 'returning') and row.get('orders', 0) > 0
                 and row.get('customers') is None for row in lifecycle):
            missing.append('ordersData.customerLifecycle.customers')
        for field in ('totals', 'products', 'customerLifecycle'):
            item = orders.get('coverage', {}).get(field, {})
            total, covered = item.get('totalOrders'), item.get('coveredOrders')
            if (type(total) is not int or type(covered) is not int or total < 0 or covered != total
                    or item.get('status') not in (('complete',) if total else ('complete','unavailable'))):
                detail = 'ordersData.coverage.' + field
                if field == 'products':
                    status = item.get('status')
                    receipt = status if status in ('partial','unavailable','complete') else '未核'
                    detail += (f'（上游 {receipt}，球员卡／SBC 已核 {count_value(covered)}/{count_value(total)} 单；'
                               '仅目录可核的单 PID 订单能拆分商品实收，其余商品实收未知）')
                missing.append(detail)
        for k in ('countries', 'payments'):
            rows = packet.get('adminDimensions', {}).get(k)
            if not isinstance(rows, list) or (packet['kpi'].get('orders') and not rows):
                missing.append(k)
        daily = day_coverage(packet['daily'], 'date', window,
                             lambda r: all(r.get(k) is not None for k in ('salesUsd','orders','profitCny')))
        if daily:
            missing.append(daily)
        if missing:
            return '缺少复盘子来源 ' + ', '.join(missing)
        return ''
    if body.get('period') != window:
        return '返回日期与请求不符'
    if mode == 'profit':
        if (body.get('actualContract') != 'same-order-actual-profit-v1' or body.get('currency') != 'CNY'
                or body.get('costError') or body.get('stale')
                or body['sources']['orders'].get('status') != 'complete'):
            return '同单利润合同或有效订单覆盖不足'
        return cost_coverage(body, window, same_order=False)
    if body.get('status') in ('partial', 'unavailable') or body.get('stale') or not isinstance(body.get('summary'),dict):
        return '渠道汇总或归档覆盖缺失'
    if body.get('page') != 1 or any(type(body.get(field)) != int for field in ('total','pages')):
        return '渠道汇总缺少首屏分页回执'
    return '' if all(isinstance(body['breakdowns'].get(k), list) for k in ('country','payment','status')) else '渠道维度缺失'


# Export only explicitly aggregate tables. Do not traverse customer/order detail,
# arbitrary maps, free text, or provenance (some revision keys are real order IDs).
MEASURES = set("""
    orders salesUsd revenueUsd amount count total customers payingCustomers newCustomers
    newCustomerRevenueUsd newPct returningPct repeatRatePct pureSalesUsd averageOrderUsd
    averageCustomerUsd aovUsd refundOrders refundAmountUsd fulfillmentRatePct paymentSuccessRatePct
    profitCny salesCny shippingSalesCny saleCny costCny coveredSalesCny actualCostCny grossCny
    grossMarginPct marginPct costPct coveredOrders completedOrders pendingOrders missingCostOrders
    costCoveragePct excludedOrders observedOrders observedSalesUsd refundedOrders
    missingCostObservedSalesUsd missingCostObservedSalesCny missingSalesOrders
    shareSite shareAllCodes codedOrders observations purchaseK minUsd maxUsd medianUsd
""".split())
ADMIN_DIMENSIONS = {'countries': ('code','name'), 'payments': ('name',)}
ORDER_DIMENSIONS = {'countries': ('game','country'), 'payments': ('game','payment'),
                    'platforms': ('game','platform'), 'categories': ('game','category'),
                    'customerLifecycle': ('game','lifecycle'), 'categoryDaily': ('date','game','category'),
                    'lifecycleDaily': ('date','game','lifecycle')}
IDENTIFIER = re.compile(r'[\w.%+\-]+@[\w.\-]+|\d{8,}|(?:\d{1,3}\.){3}\d{1,3}|(?:[0-9a-f]{0,4}:){2,}[0-9a-f:]+', re.I)


def aggregate(row, labels=()):
    return {k:v for k,v in row.items() if (k in MEASURES and (v is None or type(v) in (int,float))) or
            (k in labels and isinstance(v,str))}


def aggregate_rows(rows, *labels):
    return [aggregate(row, labels) for row in rows if isinstance(row,dict)]


def dimensions(data, tables):
    return {k:aggregate_rows(data[k], *labels) for k,labels in tables.items() if isinstance(data.get(k),list)}


def anonymous(source, body):
    mode = source.params.get('mode')
    if mode == 'summary':
        admin = body['profile']['supplement']
        metrics = {k:v['value'] for k,v in admin['metrics'].items() if k in MEASURES and v.get('status') == 'available'}
        return dict(metrics=aggregate(metrics), dimensions=dimensions(admin.get('dimensions',{}), ADMIN_DIMENSIONS))
    if mode == 'profit-history':
        return dict(currency='CNY', daily=aggregate_rows(body['history']['daily'], 'date'))
    if mode == 'fc-project-review' and not source.params.get('view'):
        packet, = body['packets']
        return dict(kpi=aggregate(packet['kpi']), daily=aggregate_rows(packet['daily'], 'date'),
                    adminDimensions=dimensions(packet.get('adminDimensions',{}), ADMIN_DIMENSIONS),
                    ordersData=dimensions(packet.get('ordersData',{}), ORDER_DIMENSIONS),
                    prices=aggregate_rows(packet.get('prices',{}).get('tiers',[]), 'platform'))
    if mode == 'fc-project-review':
        return dict(totals=aggregate(body['totals']), daily=aggregate_rows(body['daily'], 'date'),
                    breakdown=aggregate_rows(body.get('breakdown',[]), 'website', 'platform'))
    if mode == 'profit':
        return dict(currency='CNY', denominator=aggregate(body['denominator']), trend=aggregate_rows(body['trend'], 'key'))
    if mode in ('coupon','code'):
        return dict(summary=aggregate(body['summary']), breakdowns={k:aggregate_rows(body['breakdowns'][k], 'key','label')
                    for k in ('country','payment','status')})
    return {k:body[k] for k in ('PS','XBOX','PC')}


def scanned_export(raw, sources_by_key, entries):
    result = {}
    for key, source in sources_by_key.items():
        entry = entries[key]
        # A verified FC project packet can lack one subsource while still carrying
        # the period's customer and payment aggregates. Retain its gap alongside them.
        if entry['status'] == 'ok' or str(entry['coverage']).startswith(PARTIAL_EVIDENCE):
            result[key] = dict(window=source.window, status=entry['status'], coverage=entry['coverage'],
                               data=anonymous(source, raw[key]))
    # Inspect every serialized string (including dimension labels), plus long integer
    # tokens. A fractional part of a measured numeric ratio is not an identifier.
    encoded = json.dumps(result, ensure_ascii=False, allow_nan=False)
    if (any(IDENTIFIER.search(token) for token in re.findall(r'"(?:[^"\\]|\\.)*"', encoded))
            or re.search(r'(?<![.\d])\d{8,}(?=\s*[,}\]])', encoded)):
        raise ValueError('去标识扫描命中')
    return result


@contextmanager
def output_lock(out):
    # OS releases the lock even on interruption. Keep the marker outside the evidence pack.
    token = hashlib.sha256(os.path.normcase(str(out)).encode()).hexdigest()
    with (Path(tempfile.gettempdir()) / ('fc-weekly-pack-' + token + '.lock')).open('a+b') as handle:
        if os.name == 'nt':
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--week-start', type=date.fromisoformat)
    parser.add_argument('--redacted', action='store_true')
    args = parser.parse_args(argv)
    today = datetime.now(review.TZ).date()
    start = args.week_start or today - timedelta(days=today.weekday()+7)
    end = start + timedelta(days=6)
    if end >= today:
        parser.error('只取已结束的北京自然日')
    out = args.out.resolve()
    if (str(out).startswith('\\\\') or any((p/'.git').exists() for p in (out, *out.parents))
            or not any(p in out.parents for p in (Path(tempfile.gettempdir()).resolve(), Path('D:/codex/FC27/outputs').resolve()))):
        parser.error('请选择仓库以外的本机 outputs 子目录或临时测试目录')
    try:
        plan = list(sources(start))
        out.mkdir(parents=True, exist_ok=True)
        with output_lock(out):
            return collect(out, period(start, end), plan, args.redacted)
    except (ValueError, OSError) as exc:
        print(f'无法生成周包（{type(exc).__name__}）：请核对输出目录、已有 manifest 和日期。', file=sys.stderr)
        return 2


def write_gaps(out, lines):
    with tempfile.NamedTemporaryFile(mode='w', dir=out, delete=False, encoding='utf-8') as handle:
        handle.write('\n'.join(lines) + '\n')
    os.replace(handle.name, out/'gaps.md')


def coverage_notes(raw, entries):
    for key in ('review_week', 'review_previous', 'profit_week'):
        entry = entries[key]
        if key not in raw or (entry['status'] != 'ok' and not str(entry['coverage']).startswith(PARTIAL_EVIDENCE)):
            continue
        window = entry['window']
        notes = []
        if key == 'profit_week':
            body = raw[key]
            if entry['status'] == 'ok' and (body['denominator'].get('coverageStatus') == 'partial'
                    or cost_source_status(body, False) == 'partial'):
                days = review.interval('FC27', **window)
                scope = cost_scope(body, False, len(body['trend']), len(days))
                status = body['denominator']['coverageStatus']
                notes.append(f'利润接口 available，区间 coverageStatus {status}。{scope}，'
                             '待完成订单计入覆盖状态，逐日实际毛利仅计已核完成订单')
        else:
            packet, = raw[key]['packets']
            orders = packet.get('ordersData', {})
            receipts = orders.get('coverage', {})
            products = receipts.get('products', {})
            if (not product_category_gap(receipts) and orders.get('products') == []
                    and products.get('status') in ('unavailable','complete')
                    and count_value(products.get('totalOrders')) == count_value(products.get('coveredOrders')) == 0):
                notes.append('本期适用球员卡／SBC 订单 0，无商品实收可拆分')
            delivery = orders.get('delivery', {})
            if delivery.get('status') == 'partial' and all(delivery.get(k) == v for k,v in window.items()):
                sample = delivery.get('coverage')
                if isinstance(sample, dict):
                    timed, retained = (count_value(sample.get(k)) for k in ('timed','retained'))
                    if type(timed) is int and type(retained) is int and timed <= retained:
                        notes.append(f'留存交付样本中可计时 {timed}/{retained}，仅用于样本时长比较')
        if notes:
            yield f"- {key}（{window['start']} 至 {window['end']}） " + '；'.join(notes) + '。'


def damaged_pack(out, filename, manifest, redacted):
    share = out/'pack-redacted.json'
    requested = redacted or share.exists() or manifest.get('redaction') in ('pending','scanned','failed')
    share.unlink(missing_ok=True)
    action = ('原窗口可核，按原窗口原目录重跑会重新读取来源。' if manifest.get('week')
              else '原窗口无法核实。恢复原清单后重跑，或在新目录重新取数。')
    reason = filename + ' 缺失或损坏。' + action
    review.save(out/'manifest.json', dict(schema=1, timezone='Asia/Shanghai', week=manifest.get('week'),
                status='partial', redaction='pending' if requested else 'not_requested', sources={},
                recovery=filename))
    write_gaps(out, ['# 数据缺口', '', reason])
    print(reason, file=sys.stderr)
    return 2


def collect(out, week, plan, redacted):
    manifest_path = out/'manifest.json'
    previous, raw, manifest = {}, {}, {}
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
            if not isinstance(manifest, dict) or not isinstance(manifest.get('week'),dict):
                raise ValueError('缺少窗口')
            saved = manifest['week']
            first = date.fromisoformat(saved['start'])
            if saved != period(first, first + timedelta(days=6)):
                raise ValueError('窗口不完整')
        except (ValueError,OSError,KeyError,TypeError):
            return damaged_pack(out, 'manifest.json', {}, redacted)
        if manifest['week'] != week:
            raise ValueError('不同窗口')
        if 'schema' in manifest and manifest['schema'] != 1:
            raise ValueError('不兼容的 manifest')
        if 'schema' not in manifest or not isinstance(manifest.get('sources'),dict):
            return damaged_pack(out, 'manifest.json', manifest, redacted)
        previous = manifest['sources']
        if manifest.get('recovery') != 'pack.json':
            try:
                raw = load_finite_json((out/'pack.json').read_bytes())
                if not isinstance(raw,dict):
                    raise ValueError('无来源映射')
            except (ValueError,OSError):
                return damaged_pack(out, 'pack.json', manifest, redacted)
    elif any((out/name).exists() for name in ('pack.json', 'pack-redacted.json', 'gaps.md')):
        return damaged_pack(out, 'manifest.json', {}, redacted)
    share = out/'pack-redacted.json'
    redacted = redacted or share.exists() or manifest.get('redaction') in ('scanned', 'failed', 'pending')
    share.unlink(missing_ok=True)
    entries, queue = {}, []
    for source in plan:
        old = previous.get(source.key, {})
        meta = dict(endpoint=(BASE + source.endpoint if source.endpoint in ('/range','/channels','/advisor') else source.endpoint),
                    parameters=source.params, window=source.window, required=source.required, impact=source.impact)
        meta['method'] = 'cat' if source.endpoint == SWITCHES else 'POST' if source.key == 'maintenance_effects' else 'GET'
        if (not source.unavailable and isinstance(old, dict) and source.key in raw
                and all(old.get(k) == v for k,v in meta.items()) and old.get('sha256') == digest(raw[source.key])):
            # A matching content hash alone cannot upgrade an earlier coverage contract.
            try:
                gap = coverage(source, raw[source.key])
                if not gap and old.get('status') == 'ok':
                    entries[source.key] = old
                    continue
                if (not gap and source.key == 'profit_week' and old.get('status') == 'gap'
                        and old.get('http_status') == 200 and old.get('read_at')):
                    entries[source.key] = dict(old, status='ok', coverage=source.window)
                    queue.append(source)
                    continue
                if gap.startswith(PARTIAL_EVIDENCE):
                    entries[source.key] = dict(old, status='gap', coverage=gap)
                    queue.append(source)
                    continue
            except (ValueError, TypeError, AttributeError, KeyError, IndexError):
                pass  # Re-read this source through its normal contract.
        raw.pop(source.key, None)
        entries[source.key] = dict(meta, http_status=None, revision=None, snapshot_id=None, read_at=None,
                                   sha256=None, status='gap', coverage=source.unavailable or '尚未读取')
        if not source.unavailable:
            queue.append(source)
    raw = {key: value for key,value in raw.items() if key in entries}

    redaction = 'pending' if redacted else 'not_requested'

    def checkpoint():
        missing = [k for k,e in entries.items() if e['status'] != 'ok']
        partial = any(entries[k]['required'] for k in missing)
        status = 'partial' if partial else 'complete_with_gaps' if missing else 'complete'
        gaps = ['# 数据缺口', '']
        for k in missing:
            entry = entries[k]
            bounds = ' 至 '.join(entry['window'].values())
            gaps.append(f"- {k}（{bounds}） {entry['coverage']}。影响{entry['impact']}。")
        if redaction in ('failed','pending'):
            status = 'partial'
            gaps.append('- 去标识版扫描失败，未生成可交付文件。' if redaction == 'failed' else '- 去标识版等待扫描。')
        notes = list(coverage_notes(raw, entries))
        if notes:
            gaps.extend(['', '## 已核数据的适用范围', '', *notes])
        if not manifest_path.exists():
            review.save(manifest_path, dict(schema=1, timezone='Asia/Shanghai', week=week, status='partial',
                                            redaction=redaction, sources=entries))
        review.save(out/'pack.json', raw)
        write_gaps(out, gaps)
        review.save(manifest_path, dict(schema=1, timezone='Asia/Shanghai', week=week, status=status,
                                        redaction=redaction, sources=entries))

    checkpoint()
    due = {s.key: 0.0 for s in queue}
    deadlines, retried = {}, set()
    denied = False
    while queue:
        source = min(queue, key=lambda s: due[s.key])
        entry = entries[source.key]
        delay = due[source.key] - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        started = time.monotonic()
        deadline = deadlines.get(source.key)
        remaining = deadline - started if deadline is not None else 135
        timed_out = remaining < .001
        if timed_out:
            code, body, error = entry.get('last_attempt', entry)['http_status'], None, '等待超过 20 分钟'
        else:
            code, body, error = attempt(source, remaining)
            if deadline is not None and time.monotonic() >= deadline and code not in (401,403):
                timed_out = True
                body, error = None, '等待超过 20 分钟'
        if error == 'pending':
            now = time.monotonic()
            end_poll = deadlines.setdefault(source.key, started + 1200)
            pending = dict(http_status=code, read_at=datetime.now(review.TZ).isoformat(), coverage='等待原参数续查')
            if source.key in raw:
                entry['last_attempt'] = pending
            else:
                entry.update(pending)
            due[source.key] = min(now + 60, end_poll)
            continue
        elif code in (401,403):
            denied = True
        elif error and not timed_out and source.key not in retried:
            if error.startswith(PARTIAL_EVIDENCE):
                record_response(entry, raw, source, code, body, error)
                checkpoint()
            retried.add(source.key)
            continue
        queue.remove(source)
        if error and source.key in raw and not error.startswith(PARTIAL_EVIDENCE):
            # The new request supplied no verified replacement. Keep the prior
            # response, its hash and read time, separately from this attempt.
            if entry['status'] != 'ok':
                old_gap = coverage(source, raw[source.key])
                entry['coverage'] = (old_gap + '；本次续查 ' + error) if not denied else error
            entry['last_attempt'] = dict(http_status=code, read_at=datetime.now(review.TZ).isoformat(), error=error)
        else:
            record_response(entry, raw, source, code, body, error)
        checkpoint()
        if denied:
            for remaining in queue:
                if entries[remaining.key]['status'] != 'ok':
                    entries[remaining.key]['coverage'] = f'{source.key} 授权失败，已停止后续读取'
            checkpoint()
            break
    if redacted:
        try:
            sanitized = scanned_export(raw, {s.key:s for s in plan}, entries)
        except (ValueError, KeyError, TypeError, AttributeError):
            redaction = 'failed'
        else:
            review.save(share, sanitized)
            redaction = 'scanned'
        checkpoint()
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    checksum = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    print(f"{manifest['status']} {manifest_path} sha256={checksum}")
    return int(denied or manifest['status'] == 'partial')


def record_response(entry, raw, source, code, body, error):
    entry.pop('last_attempt', None)
    entry.update(http_status=code, read_at=datetime.now(review.TZ).isoformat(),
                 status='gap' if error else 'ok', coverage=error or source.window)
    if isinstance(body, dict):
        raw[source.key] = body
        history = body.get('history')
        admin = (body.get('profile') or {}).get('supplement', {}) if isinstance(body.get('profile'),dict) else {}
        entry.update(sha256=digest(body), revision=body.get('revision') or (admin.get('data_revision') if isinstance(admin,dict) else None),
                     snapshot_id=body.get('snapshot_id') or (history.get('snapshotId') if isinstance(history,dict) else None))
        # Coupon/code breakdowns cover the full cohort; order detail is first-page only.
        if not error and source.params.get('mode') in ('coupon','code'):
            entry['coverage'] = dict(window=source.window, dimensions='券/码对应全部筛选订单',
                                     detail_page=body.get('page'), detail_pages=body.get('pages'),
                                     detail_total=body.get('total'))


if __name__ == '__main__':
    sys.exit(main())
