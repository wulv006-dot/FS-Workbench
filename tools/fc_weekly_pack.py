"""Collect the FC27 weekly evidence pack on the manager's local machine."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import hashlib
import importlib.util
import json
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


class ReadError(Exception):
    """Only locally generated, non-sensitive diagnostics go into the manifest."""


def read(source):
    if source.endpoint == SWITCHES:
        command = ['cat', SWITCHES]
    else:
        url = BASE + source.endpoint + '?' + urlencode(source.params)
        command = ['curl', '-sS', '-m', '120', '-w', '\\n%{http_code}', '-H', 'X-Auth-User: wulv', url]
    result = subprocess.run(['ssh', '-T', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', 'fs-187',
                             shlex.join(command)], capture_output=True, timeout=135)
    if result.returncode:
        raise ReadError(f'SSH/远端读取失败（退出码 {result.returncode}）')
    if source.endpoint == SWITCHES:
        return None, result.stdout
    body, code = result.stdout.rsplit(b'\n', 1)
    status = int(code)
    return status, body


def attempt(source):
    code, body = None, None
    try:
        code, payload = read(source)
        if code in (401,403):
            return code, None, '授权失败'
        if code == 202:
            return code, None, 'pending'
        if code not in (None,200):
            return code, None, f'HTTP {code}'
        body = json.loads(payload)
        # json.loads also accepts NaN, Infinity and overflowing exponents.
        # Reject them here, before checkpointing any source.
        json.dumps(body, allow_nan=False)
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
        return '缺少指标 ' + ', '.join(absent) if absent else ''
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
            if (body.get('profile') != 'FC27' or body.get('scope') != 'all' or body.get('period') != window
                    or body.get('status') == 'unavailable' or not body['coverage'].get('adminComplete')
                    or body['totals'].get('grossCny') is None):
                return '同单视图的范围、收入或成本覆盖缺失'
            return day_coverage(body['daily'], 'date', window, lambda row: True)
        packet, = body['packets']
        if (packet.get('game') != 'FC27' or packet.get('scope') != 'all' or
                any(packet.get(k) != v for k,v in window.items())):
            return '复盘包游戏、站点或日期不符'
        missing = [k for k in ('salesUsd','orders','payingCustomers','newCustomers') if packet['kpi'].get(k) is None]
        orders = packet.get('ordersData', {})
        if not isinstance(orders.get('products'), list) or orders.get('status') == 'unavailable':
            missing.append('products')
        delivery = orders.get('delivery', {})
        if delivery.get('status') not in ('partial', 'complete') or any(delivery.get(k) != v for k,v in window.items()):
            missing.append('delivery')
        prices = packet.get('prices', {})
        if not prices.get('tiers') or any(prices.get(k) != v for k,v in window.items()):
            missing.append('prices')
        for field in ('totals', 'products', 'customerLifecycle'):
            item = orders.get('coverage', {}).get(field, {})
            if item.get('status') in ('partial', 'unavailable') and item.get('totalOrders') != 0:
                missing.append('ordersData.' + field)
        for k in ('countries', 'payments'):
            if not isinstance(packet.get('adminDimensions', {}).get(k), list):
                missing.append(k)
        if missing:
            return '缺少复盘子来源 ' + ', '.join(missing)
        return day_coverage(packet['daily'], 'date', window, lambda r: r.get('salesUsd') is not None and r.get('orders') is not None)
    if body.get('period') != window:
        return '返回日期与请求不符'
    if mode == 'profit':
        if (body.get('actualContract') != 'same-order-actual-profit-v1' or body.get('currency') != 'CNY'
                or body.get('costError') or body.get('stale')
                or body['sources']['orders'].get('status') != 'complete' or body['denominator'].get('profitCny') is None):
            return '同单利润合同或有效订单覆盖不足'
        return day_coverage(body['trend'], 'key', window, lambda r: r.get('profitCny') is not None)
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
DIMENSIONS = ('countries', 'payments', 'platforms', 'categories', 'customerLifecycle', 'categoryDaily', 'lifecycleDaily')
LABELS = set('date key code name label country payment platform category lifecycle status game website'.split())
IDENTIFIER = re.compile(r'[\w.%+\-]+@[\w.\-]+|\d{8,}|(?:\d{1,3}\.){3}\d{1,3}|(?:[0-9a-f]{0,4}:){2,}[0-9a-f:]+', re.I)


def aggregate(row, labels=()):
    allowed = LABELS.intersection(labels)
    return {k:v for k,v in row.items() if (k in MEASURES and (v is None or type(v) in (int,float))) or
            (k in allowed and isinstance(v,str))}


def aggregate_rows(rows):
    return [aggregate(row, LABELS) for row in rows if isinstance(row,dict)]


def dimensions(data):
    return {k:aggregate_rows(data[k]) for k in DIMENSIONS if isinstance(data.get(k),list)}


def anonymous(source, body):
    mode = source.params.get('mode')
    if mode == 'summary':
        admin = body['profile']['supplement']
        metrics = {k:v['value'] for k,v in admin['metrics'].items() if k in MEASURES and v.get('status') == 'available'}
        return dict(metrics=aggregate(metrics), dimensions=dimensions(admin.get('dimensions',{})))
    if mode == 'profit-history':
        return dict(currency='CNY', daily=aggregate_rows(body['history']['daily']))
    if mode == 'fc-project-review' and not source.params.get('view'):
        packet, = body['packets']
        return dict(kpi=aggregate(packet['kpi']), daily=aggregate_rows(packet['daily']),
                    adminDimensions=dimensions(packet.get('adminDimensions',{})), ordersData=dimensions(packet.get('ordersData',{})),
                    prices=aggregate_rows(packet.get('prices',{}).get('tiers',[])))
    if mode == 'fc-project-review':
        return dict(totals=aggregate(body['totals']), daily=aggregate_rows(body['daily']),
                    breakdown=aggregate_rows(body.get('breakdown',[])))
    if mode == 'profit':
        return dict(currency='CNY', denominator=aggregate(body['denominator']), trend=aggregate_rows(body['trend']))
    if mode in ('coupon','code'):
        return dict(summary=aggregate(body['summary']), breakdowns={k:aggregate_rows(body['breakdowns'][k])
                    for k in ('country','payment','status')})
    return {k:body[k] for k in ('PS','XBOX','PC')}


def scanned_export(raw, sources_by_key, entries):
    result = {}
    for key, source in sources_by_key.items():
        entry = entries[key]
        # A verified FC project packet can lack one subsource while still carrying
        # the period's customer and payment aggregates. Retain its gap alongside them.
        if entry['status'] == 'ok' or str(entry['coverage']).startswith('缺少复盘子来源'):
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


def collect(out, week, plan, redacted):
    manifest_path = out/'manifest.json'
    previous, raw, manifest = {}, {}, {}
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        if manifest.get('week') != week or manifest.get('schema') != 1:
            raise ValueError('不同窗口或不兼容的 manifest')
        previous = manifest['sources']
        if (out/'pack.json').exists():
            raw = json.loads((out/'pack.json').read_text(encoding='utf-8'))
    elif any((out/name).exists() for name in ('pack.json', 'pack-redacted.json', 'gaps.md')):
        raise ValueError('已有数据缺少 manifest')
    share = out/'pack-redacted.json'
    redacted = redacted or share.exists() or manifest.get('redaction') in ('scanned', 'failed', 'pending')
    share.unlink(missing_ok=True)
    entries, queue = {}, []
    for source in plan:
        old = previous.get(source.key, {})
        meta = dict(endpoint=(BASE + source.endpoint if source.endpoint in ('/range','/channels','/advisor') else source.endpoint),
                    parameters=source.params, window=source.window, required=source.required, impact=source.impact)
        meta['method'] = 'cat' if source.endpoint == SWITCHES else 'POST' if source.key == 'maintenance_effects' else 'GET'
        if (not source.unavailable and old.get('status') == 'ok' and source.key in raw
                and all(old.get(k) == v for k,v in meta.items()) and old.get('sha256') == digest(raw[source.key])):
            entries[source.key] = old
            continue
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
        if not manifest_path.exists():
            review.save(manifest_path, dict(schema=1, timezone='Asia/Shanghai', week=week, status='partial',
                                            redaction=redaction, sources=entries))
        review.save(out/'pack.json', raw)
        with tempfile.NamedTemporaryFile(mode='w', dir=out, delete=False, encoding='utf-8') as handle:
            handle.write('\n'.join(gaps) + '\n')
        os.replace(handle.name, out/'gaps.md')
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
        timed_out = source.key in deadlines and time.monotonic() > deadlines[source.key] + 1
        if timed_out:
            code, body, error = entry['http_status'], None, '等待超过 20 分钟'
        else:
            code, body, error = attempt(source)
        if error == 'pending':
            now = time.monotonic()
            end_poll = deadlines.setdefault(source.key, now + 1200)
            entry.update(http_status=code, read_at=datetime.now(review.TZ).isoformat(), coverage='等待原参数续查')
            if now + 60 <= end_poll + 1:
                due[source.key] = now + 60
                continue
            error = '等待超过 20 分钟'
        elif code in (401,403):
            denied = True
        elif error and not timed_out and source.key not in retried:
            retried.add(source.key)
            continue
        queue.remove(source)
        entry.update(http_status=code, read_at=datetime.now(review.TZ).isoformat(),
                     status='gap' if error else 'ok', coverage=error or source.window)
        if isinstance(body, dict):
            raw[source.key] = body
            history = body.get('history')
            admin = (body.get('profile') or {}).get('supplement', {}) if isinstance(body.get('profile'),dict) else {}
            entry.update(sha256=digest(body), revision=body.get('revision') or (admin.get('data_revision') if isinstance(admin,dict) else None),
                         snapshot_id=body.get('snapshot_id') or (history.get('snapshotId') if isinstance(history,dict) else None))
            # Coupon/code breakdowns cover the full filtered cohort. Order details
            # are incidental to these aggregate endpoints and remain first-page only.
            if not error and source.params.get('mode') in ('coupon','code'):
                entry['coverage'] = dict(window=source.window, dimensions='券/码对应全部筛选订单',
                                         detail_page=body.get('page'), detail_pages=body.get('pages'),
                                         detail_total=body.get('total'))
        checkpoint()
        if denied:
            for remaining in queue:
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


if __name__ == '__main__':
    sys.exit(main())
