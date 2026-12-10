"""Read current FC27 Game Coins procurement records over Order HTTP."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from order_http import DELIVERY, OrderHTTP, OrderReadError, is_timeout, remaining_time, table_rows

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from http.client import HTTPException
from itertools import islice
from hashlib import sha256
import json
import os
import re
import traceback
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

PLATFORMS = ("PS", "XBOX", "PC")
SHANGHAI = ZoneInfo("Asia/Shanghai")
CONSOLE_COST_CONTRACT = 'ps_latest_six_valid_order_delivery_max_v1'


def cost_query(page: int, window=None) -> dict:
    today = datetime.now(SHANGHAI).date()
    query = {"gid": "1322", "aid": "0", "cid": "1",
             "start": str(today - timedelta(days=7)) + " 00:00",
             "end": str(today + timedelta(days=1)) + " 00:00",
             "show_ccy": "-1", "genre": "1", "status": "-1", "op_id": "0",
             "is_stock": "", "keyword": "", "sn": "", "page": str(page)}
    if window is not None:
        query.update(aid=window.get('area', '21942'), start=window['start'].strftime('%Y-%m-%d %H:%M:%S'),
                     end=window['end'].strftime('%Y-%m-%d %H:%M:%S'))
    return query


def broker_failure(reason):
    prefix, _, category = reason.partition(':')
    if prefix != 'global_order_unavailable':
        return None
    if category.startswith('transport:') or category in {
            'TimeoutError', 'OSError', 'ConnectionError', 'ConnectionRefusedError',
            'ConnectionResetError', 'BrokenPipeError', 'FileNotFoundError', 'no_socket',
            'order_probe_unavailable', 'order_probe_transport_unavailable',
            'order_probe_wait_timeout', 'order_login_transport_unavailable', 'order_login_deadline'}:
        return 'global_order_transport_unavailable'
    return 'global_order_session_unavailable'


def read_detail(reader, order_id, timeout_ms):
    result = reader.order_detail(order_id, timeout=timeout_ms / 1000)
    if result.status == 'timeout':
        return {'timed_out': True}
    if result.status == 'login_lost':
        raise ValueError('login_expired')
    if reason := broker_failure(result.reason):
        raise ValueError(reason)
    if result.status != 'found':
        return None
    return dict(goods=list(result.goods), deliveries=list(result.deliveries), complete=result.complete)


def read_detail_pair(reader, order_ids):
    def read(order_id):
        result = read_detail(reader, order_id, 8000)
        if result is not None and result.get('timed_out'):
            return read_detail(reader, order_id, 16000)
        return result

    with ThreadPoolExecutor(max_workers=len(order_ids)) as executor:
        futures = [executor.submit(read, order_id) for order_id in order_ids]
    for future in futures:
        if future.exception():
            raise future.exception()
        result = future.result()
        if result is None or result.get('timed_out'):
            break
    return [future.result() if future.exception() is None else None for future in futures]


ORDER_DELIVERY = "\u8ba2\u5355\u53d1\u8d27"
NON_COST_TYPES = {"\u91c7\u8d2d\u6253\u6b3e", "\u9500\u552e\u8865\u53d1", "\u9500\u552e\u8d60\u9001"}


def valid_record(raw: dict):
    if raw.get("platform") not in PLATFORMS:
        return None
    delivery_type = raw.get("delivery_type")
    if delivery_type in NON_COST_TYPES:
        return None
    if delivery_type != ORDER_DELIVERY:
        # Missing or unknown type cannot fall back to an older cost or be retried as a timeout.
        raise ValueError("cost_delivery_type_unverified")
    record_id = str(raw.get("record_id") or "")
    if not re.fullmatch(r"\d+", record_id):
        return None
    try:
        cost = Decimal(str(raw.get("cny_per_1k")))
        trade_text = str(raw.get("trade_at")).strip()
        if re.fullmatch(r"\d{2}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", trade_text):
            traded = datetime.strptime(trade_text, "%y-%m-%d %H:%M:%S")
        else:
            traded = datetime.fromisoformat(trade_text.replace("/", "-"))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not cost.is_finite() or cost <= 0 or traded.tzinfo is not None:
        return None
    trade_time = traded.replace(tzinfo=SHANGHAI)
    now = datetime.now(timezone.utc)
    if trade_time > now + timedelta(minutes=5) or trade_time < now - timedelta(days=8):
        return None
    return trade_time, {"game": "FC27", "product": "Game Coins",
                        "platform": raw["platform"], "record_id": record_id,
                        "traded_at": raw["trade_at"], "trade_at": raw["trade_at"],
                        "cny_per_k": str(cost), "cny_per_1k": str(cost),
                        "unit": "CNY/K", "status": "valid",
                        "delivery_type": ORDER_DELIVERY, "genre": "1",
                        "order_delivery": {key: raw.get(key) for key in ('order_id', 'quantity', 'gift', 'cost_total')}}


def shipment_number(value):
    try:
        number = Decimal(str(value).replace(',', ''))
    except InvalidOperation:
        return None
    return number if number.is_finite() and number >= 0 else None


def delivery_order_id(record):
    order_id = record['order_delivery']['order_id']
    return order_id if isinstance(order_id, str) and re.fullmatch(r'\d+', order_id) else None


def verified_delivery_cost(reader, record, order_cache, *, retry_timeout_ms=8000):
    native = record['order_delivery']
    order_id = delivery_order_id(record)
    if order_id is None:
        return None
    if order_id not in order_cache:
        for timeout_ms in (8000, retry_timeout_ms):
            detail = read_detail(reader, order_id, timeout_ms)
            if detail is None:
                raise ValueError('cost_order_detail_unavailable')
            if detail.get('timed_out') is not True:
                order_cache[order_id] = detail
                break
        else:
            raise ValueError('cost_order_detail_timeout')
    detail = order_cache[order_id]
    deliveries = detail['deliveries']
    matches = [delivery for delivery in deliveries if str(delivery['id']) == record['record_id']]
    if len(matches) != 1:
        return None
    delivery = matches[0]
    goods = [row for row in detail['goods'] if row['pid'] == delivery['pid']]
    if len(goods) != 1 or (goods[0]['gid'], goods[0]['cid'], goods[0]['unit']) != ('1322', '1', 'K'):
        return None
    quantity, gift, total = (shipment_number(native[key]) for key in ('quantity', 'gift', 'cost_total'))
    unit_cost = Decimal(record['cny_per_1k'])
    if (None in (quantity, gift, total) or (quantity, gift, total, unit_cost) !=
            tuple(shipment_number(delivery[key]) for key in ('qty', 'gift', 'total', 'price'))):
        return None
    purchased = shipment_number(goods[0]['qty'])
    delivered = quantity + gift
    if not purchased or not delivered or not total or abs(delivered * unit_cost - total) > Decimal('.01'):
        return None

    item_amounts = [(shipment_number(row['qty']), shipment_number(row['gift']))
                    for row in deliveries if row['pid'] == delivery['pid']]
    # A balancing shipment can hide a million-unit entry without adding real procurement.
    if len(item_amounts) > 1 and any(None not in pair and sum(pair) * 1000 == purchased
                                     for pair in item_amounts):
        return None
    scale = Decimal(1)
    if delivered * 1000 <= purchased:
        used = shipment_number(goods[0]['used'])
        # Order may correct the goods total before it corrects the underlying shipment.
        if (delivered * 1000 == purchased and detail['complete'] is True
                and used in (delivered, purchased) and len(item_amounts) == 1):
            scale = Decimal(1000)
        elif (used != purchased or any(None in pair for pair in item_amounts)
              or sum(sum(pair) for pair in item_amounts) != purchased):
            return None
    result = {key: value for key, value in record.items() if key != 'order_delivery'}
    result.update(cny_per_1k=str(unit_cost / scale), cny_per_k=str(unit_cost / scale),
                  quantity_evidence=dict(delivered_k=str(delivered * scale), ordered_k=str(purchased),
                                         native_quantity=str(delivered), native_unit='M' if scale == 1000 else 'K',
                                         total_cny=str(total)))
    if quantity * scale != purchased or len(item_amounts) > 1:
        result['quantity_evidence']['split_shipment_purchase_k'] = str(quantity * scale)
    return result


class CostPageError(ValueError):
    def __init__(self, reason, diagnostic):
        super().__init__(reason)
        self.diagnostic = diagnostic


class V6CostOrderHTTP(OrderHTTP):
    def _document(self, path, timeout):
        root, raw, url = super()._document(path, timeout)
        route = urlsplit(path)
        if route.path == DELIVERY:
            requested = parse_qs(route.query)['page'][0]
            pagers = list(root.find('ul', 'pagination'))
            active = {item.text().strip() for pager in pagers for item in pager.find('li', 'active')}
            # The native single-page response has an empty pagination list.
            single = (requested == '1' and len(pagers) == 1 and pagers[0].closed
                      and not pagers[0].direct('li') and not pagers[0].text().strip())
            if active != {requested} and not single:
                table = next(root.find('table', 'table-list'), None)
                # Order can serve the legitimate empty tail without any pager.
                if table is not None and table_rows(table)[1]:
                    raise OrderReadError('delivery_page_unverified')
        return root, raw, url


def fetch_cost_page(reader, query, deadline, diagnostic):
    if deadline is None:
        return reader.delivery_page(query, timeout=35)
    timeout = min(35, remaining_time(deadline))
    try:
        return reader.delivery_page(query, timeout=timeout)
    except OSError as exc:
        if isinstance(exc, HTTPError) or not is_timeout(exc):
            raise
    # Count collector reads. The shared transport can reconnect an idle connection.
    timeout = min(35, remaining_time(deadline))
    diagnostic['attempts'] = 2
    return reader.delivery_page(query, timeout=timeout)


def read_page(reader, number, observations=None, window=None):
    diagnostic = {"requested_page": number, "http_status": None,
                  "checked_at": datetime.now(timezone.utc).isoformat()}
    if window is not None:
        diagnostic['ps_window'] = {key: window[key].isoformat() for key in ('start', 'end')}
    try:
        deadline = window.get('list_deadline') if window else None
        page = fetch_cost_page(reader, cost_query(number, window), deadline, diagnostic)
    except (OSError, HTTPException) as exc:
        if isinstance(exc, HTTPError):
            diagnostic['http_status'] = exc.code
            if exc.fp is not None:
                exc.close()
            raise CostPageError(f'order_page_http_error:{number}:{exc.code}', diagnostic) from None
        reason = 'order_page_navigation_timeout' if is_timeout(exc) else 'order_page_transport_error'
        raise CostPageError(f'{reason}:{number}', diagnostic) from None
    except OrderReadError as exc:
        reason = ('login_expired' if str(exc) == 'login_lost'
                  else broker_failure(str(exc)) or f'filter_or_rows_unverified:{number}')
        raise CostPageError(reason, diagnostic) from exc
    diagnostic['http_status'] = 200
    fields = page.filters
    game, area, product, genre = (fields.get('lot-' + name) for name in ('game', 'area', 'type', 'genre'))
    start, end = fields.get('lot-start'), fields.get('lot-end')
    headers = page.headers
    type_header = headers[2] if len(headers) > 2 else None
    observed = diagnostic['observed'] = dict(
        login=False, ready='complete', page=str(number), game=game, area=area,
        start=start, end=end, product=product, genre=genre, typeHeader=type_header,
        table=True, hasDataRows=bool(page.rows),
        empty=page.explicit_empty or (window is not None and not page.rows), deliveryRowCount=len(page.rows))
    if (game, product, genre, type_header) != ('1322', '1', '1', '交货类型') or len(headers) < 11:
        raise CostPageError(f'filter_or_rows_unverified:{number}', diagnostic)
    if not observed['hasDataRows'] and not observed['empty']:
        raise CostPageError(f'filter_or_rows_unverified:{number}', diagnostic)
    # These are the column positions verified by the former Order DOM reader.
    # The known Order headers anchor the layout before those fields are consumed.
    if headers[4] != '商户订单号' or any(
            not headers[index] for index in (1, 5, 6, 7, 8, 9, 10)):
        raise CostPageError(f'filter_or_rows_unverified:{number}', diagnostic)
    rows = []
    for row, order_id in zip(page.rows, page.order_ids):
        match = re.fullmatch(r'FC\s*27\s*▶\s*(PS|XBOX|PC)', row[headers[6]], re.I)
        if match:
            rows.append(dict(platform=match[1].upper(), record_id=row[headers[1]],
                             delivery_type=row[type_header], trade_at=row[headers[5]],
                             cny_per_1k=row[headers[9]], order_id=order_id,
                             quantity=row[headers[7]], gift=row[headers[8]], cost_total=row[headers[10]]))
            if window and window.get('check_supplier') and len(headers) > 13 and headers[13] == '出货商':
                rows[-1]['supplier'] = row.get('出货商')
    data = dict(rows=rows, **{key: observed[key] for key in ('hasDataRows', 'empty', 'deliveryRowCount')})
    if window is not None and (
            area != window.get('area', '21942')
            or start != window['start'].strftime('%Y-%m-%d %H:%M')
            or end != window['end'].strftime('%Y-%m-%d %H:%M')
            or len(page.rows) != len(rows)
            or any((area == '21942' and row['platform'] != 'PS')
                   or row['delivery_type'] != ORDER_DELIVERY for row in rows)):
        raise CostPageError('cost_ps_filter_unverified', diagnostic)
    if window and (policy := window.get('weekly_membership_policy')):
        observed['weekly_supply_policy_revision'] = policy.revision
        observed['weekly_supply_members'] = [
            dict(record_id=row['record_id'], platform=row['platform'], trade_at=row['trade_at'],
                 supply_kind=policy.identity(row.get('supplier'))[0]) for row in rows]
    if observations is not None:
        observations.append(diagnostic)
    return data


def remember(records, valid):
    if valid is None:
        return
    traded, record = valid
    key = int(record['record_id'])
    if key in records and records[key] != (traded, record):
        raise ValueError('cost_duplicate_record_conflict')
    records[key] = (traded, record)


def latest_ps(records, limit=6):
    return sorted((value for value in records.values() if value[1]['platform'] == 'PS'),
                  key=lambda value: (value[0], int(value[1]['record_id'])), reverse=True)[:limit]


def shared_console_cost(records, checked_at, boundary):
    samples = latest_ps(records)
    if len(samples) != 6:
        raise ValueError('ps_valid_delivery_sample_incomplete')
    if boundary.get('complete') is not True:
        raise ValueError('ps_valid_delivery_sample_boundary_unverified')
    observations = [{**row, 'checked_at': checked_at} for _, row in samples]
    selected = max(observations, key=lambda row: Decimal(row['cny_per_1k']))
    return dict(selected, source_platform='PS', sample_contract=CONSOLE_COST_CONTRACT,
                sample_complete=True, sample_records=observations, sample_boundary=boundary)


def collect_ps_cost(reader, observations, order_cache):
    end = datetime.now(SHANGHAI).replace(microsecond=0)
    for hours in (1, 2, 4, 8, 16, 32, 64, 128, 192):
        window = dict(start=end-timedelta(hours=hours), end=end)
        deliveries = {}
        complete = False
        for number in range(1, 16):
            data = read_page(reader, number, observations, window=window)
            for raw in data['rows']:
                valid = valid_record(raw)
                if valid and not window['start'] <= valid[0] <= window['end']:
                    raise ValueError('cost_time_window_filter_unverified')
                remember(deliveries, valid)
            if data['deliveryRowCount'] == 0:
                complete = True
                break
        if not complete:
            raise ValueError('ps_valid_delivery_sample_page_limit')
        verified = {}
        for traded, record in latest_ps(deliveries, limit=None):
            normal = verified_delivery_cost(reader, record, order_cache)
            if normal is not None:
                remember(verified, (traded, normal))
            if len(verified) == 6:
                break
        if len(verified) == 6:
            boundary = dict(complete=True, **{key: value.isoformat() for key, value in window.items()})
            return shared_console_cost(verified, datetime.now(timezone.utc).isoformat(), boundary)
    raise ValueError('ps_valid_delivery_sample_incomplete')


def positive_reference(value):
    try:
        reference = Decimal(str(value))
    except InvalidOperation:
        return None
    return reference if reference.is_finite() and reference > 0 else None


def list_verified_cost(record, reference, repeated_orders):
    # The list proves only visible shipments. A split outside the scanned window
    # or a tiny, still-open shipment can pass without order-level evidence.
    order_id = delivery_order_id(record)
    if reference is None or order_id is None or order_id in repeated_orders:
        return None
    price = Decimal(record['cny_per_1k'])
    if not reference * Decimal('.7') <= price <= reference * Decimal('1.3'):
        return None
    native = record['order_delivery']
    quantity, gift, total = (shipment_number(native[key]) for key in ('quantity', 'gift', 'cost_total'))
    if None in (quantity, gift, total):
        return None
    # Current list quantities include gifts. Older list evidence may itemize
    # them separately, so reconcile the amount before accepting either total.
    delivered = quantity
    if abs(price * delivered - total) > Decimal('.01'):
        delivered += gift
    if not delivered or not total or abs(price * delivered - total) > Decimal('.01'):
        return None
    result = {key: value for key, value in record.items() if key != 'order_delivery'}
    return dict(result, verification='list_fast_path',
                quantity_evidence=dict(delivered_k=str(delivered), ordered_k=None,
                                       listed_shipment_k=str(quantity),
                                       native_quantity=str(delivered), native_unit='K',
                                       total_cny=str(total)))


class SupplierFilter:
    def __init__(self, config):
        if not isinstance(config, dict):
            raise ValueError('cost_supplier_config_invalid')
        accounts = config.get('own_supply_qq', [])
        if not isinstance(accounts, list) or any(
                not isinstance(qq, str) or not qq.strip() or qq != qq.strip() for qq in accounts):
            raise ValueError('cost_supplier_config_invalid')
        self.accounts = set(accounts)
        self.supplier_id = config.get('own_supply_supplier_id')
        self.excluded = {}
        self.revision = sha256(json.dumps([self.supplier_id,sorted(self.accounts)],separators=(',', ':')).encode()).hexdigest()

    def identity(self, label):
        """Use the existing list-column supplier rule for both cost filtering and its receipt."""
        label = label or ''
        match = re.fullmatch(r'.+?\s*\(([^()]+)\)', label.strip())
        if not match or not match[1].strip():
            return 'unknown', None
        return ('own' if match[1] in self.accounts else 'external'), match[1]

    def accepts(self, record):
        kind, qq = self.identity(record['order_delivery'].get('supplier'))
        if kind == 'external':
            return True
        reason = 'own_supply' if kind == 'own' else 'cost_supplier_identity_unverified'
        self.excluded[record['record_id']] = dict(
            record_id=record['record_id'], platform=record['platform'], listed_cny_per_1k=record['cny_per_1k'],
            qq=qq, reason=reason)
        return False


def verified_v6_deliveries(reader, deliveries, order_cache, timed_out, list_verified, supplier_filter=None):
    if supplier_filter:
        deliveries = [item for item in deliveries if supplier_filter.accepts(item[1])]
    order_platforms = {}
    for _, record in deliveries:
        if record['record_id'] in list_verified:
            continue
        order_id = delivery_order_id(record)
        if order_id is not None:
            order_platforms.setdefault(order_id, set()).add(record['platform'])
    pending = (order_id for order_id, platforms in order_platforms.items()
               if order_id not in order_cache and not platforms <= timed_out)
    prefetched = {}
    for _, record in deliveries:
        if record['platform'] in timed_out:
            continue
        if record['record_id'] in list_verified:
            yield record, list_verified[record['record_id']]
            continue
        order_id = delivery_order_id(record)
        if order_id is not None and order_id not in order_cache:
            if order_id not in prefetched:
                pair = [order_id]
                mate = next((candidate for candidate in pending
                             if candidate != order_id and candidate not in prefetched), None)
                if mate is not None:
                    pair.append(mate)
                details = read_detail_pair(reader, pair)
                if not isinstance(details, list) or len(details) != len(pair):
                    raise ValueError('cost_order_detail_response_unverified')
                prefetched.update(zip(pair, details))
            detail = prefetched.pop(order_id)
            if detail is None:
                raise ValueError('cost_order_detail_unavailable')
            if not isinstance(detail, dict):
                raise ValueError('cost_order_detail_response_unverified')
            if detail.get('timed_out') is not True and (
                    type(detail.get('complete')) is not bool or not isinstance(detail.get('goods'), list)
                    or not isinstance(detail.get('deliveries'), list)):
                raise ValueError('cost_order_detail_response_unverified')
            order_cache[order_id] = detail
        # Validate in source order before staging a subsequent pair.
        if order_cache.get(order_id, {}).get('timed_out') is True:
            timed_out.update(order_platforms[order_id])
            continue
        normal = verified_delivery_cost(reader, record, order_cache, retry_timeout_ms=16000)
        yield record, dict(normal, verification='order_detail') if normal is not None else None


def zero_purchase_shipment(row):
    quantity = row.get('quantity_evidence') or {}
    return shipment_number(quantity.get('split_shipment_purchase_k', quantity.get('listed_shipment_k'))) == 0


def delivery_sample_band(row):
    quantity = row.get('quantity_evidence') or {}
    purchase = shipment_number(quantity.get('ordered_k') or quantity.get('listed_shipment_k'))
    if not purchase or zero_purchase_shipment(row):
        return None
    return 'small' if purchase < 1000 else 'large'


def fill_delivery_history(reader, platform, records, candidates, order_cache, list_verified, bounds,
                          timed_out, *, fill_bands=False, supplier_filter=None):
    """Read the few older candidates needed to fill the combined or band samples."""
    lower, upper = bounds
    counts = dict(small=0, large=0)
    qualified = 0

    def count(row):
        nonlocal qualified
        if not zero_purchase_shipment(row) and lower <= Decimal(row['cny_per_1k']) <= upper:
            qualified += 1
            band = delivery_sample_band(row)
            if band is not None:
                counts[band] += 1

    for row in records:
        count(row)

    def needs_bands():
        return sum(counts.values()) > 0 and min(counts.values()) < 6

    def eligible():
        for item in candidates:
            normal = list_verified.get(item[1]['record_id'])
            band = delivery_sample_band(normal) if normal is not None else None
            if not fill_bands or band is None or counts[band] < 6:
                yield item

    pending = eligible()
    inspected = 0
    history_gap = None
    while needs_bands() if fill_bands else qualified < 6:
        missing = sum(max(0, 6 - count) for count in counts.values()) if fill_bands else 6 - qualified
        batch = list(islice(pending, min(2, missing)))
        if not batch:
            break
        inspected += len(batch)
        older_timeouts = set()
        try:
            for _, normal in verified_v6_deliveries(reader, batch, order_cache, older_timeouts, list_verified, supplier_filter):
                if normal is not None:
                    band = delivery_sample_band(normal)
                    if not fill_bands or band is None or counts[band] < 6:
                        records.append(normal)
                        count(normal)
        except (ValueError, OSError) as error:
            if not fill_bands:
                raise
            history_gap = str(error)
            break
        if older_timeouts:
            if fill_bands:
                history_gap = 'cost_order_detail_timeout'
            else:
                timed_out.add(platform)
            break
    return inspected, qualified, needs_bands(), history_gap


def collect_v6_delivery_samples(reader, observations, order_cache, confirmed_costs=None, supplier_filter=None):
    """Verify three hours of deliveries and fill recent sample gaps by quantity band."""
    end = datetime.now(SHANGHAI).replace(microsecond=0)
    launcher_deadline = os.environ.get('FC_V6_COST_DEADLINE')
    deadline = float(launcher_deadline) if launcher_deadline is not None else None
    recent_start = end - timedelta(hours=3)
    result = {p: dict(records=[], window_complete=False, history_complete=False) for p in PLATFORMS}
    reference_inputs = confirmed_costs or {}
    references = {p: positive_reference(reference_inputs.get(p)) for p in PLATFORMS}
    bounds = {p: (ref / 2, ref * 2) if ref is not None else (Decimal('.05'), Decimal('5'))
              for p, ref in references.items()}
    previous = None
    first_delivery_by_order = {}
    repeated_orders = set()
    timed_out = set()
    combined_ready = False
    needs_more = set(PLATFORMS)
    for hours in (3, 6, 12, 24, 48, 96, 192):
        start = end - timedelta(hours=hours)
        window = dict(start=start, end=end, area='0', list_deadline=deadline)
        if supplier_filter:
            window['check_supplier'] = True
            if hours == 3:
                window['weekly_membership_policy'] = supplier_filter
        deliveries = {}
        orders_in_window = set()
        list_complete = False
        for page in range(1, 16):
            try:
                data = read_page(reader, page, observations, window=window)
            except CostPageError as error:
                if not combined_ready:
                    raise
                for platform in needs_more:
                    result[platform]['segment_history_gap'] = str(error)
                break
            for raw in data['rows']:
                # Widening the window rereads earlier rows. Count new deliveries
                # across windows and repeated appearances within a single scan.
                order_id = raw.get('order_id')
                if order_id is not None:
                    first_delivery = first_delivery_by_order.setdefault(order_id, raw['record_id'])
                    if order_id in orders_in_window or raw['record_id'] != first_delivery:
                        repeated_orders.add(order_id)
                    orders_in_window.add(order_id)
                valid = valid_record(raw)
                if valid and not start <= valid[0] <= end:
                    raise ValueError('cost_time_window_filter_unverified')
                if valid and supplier_filter:
                    valid[1]['order_delivery']['supplier'] = raw.get('supplier')
                remember(deliveries, valid)
            if data['deliveryRowCount'] == 0:
                list_complete = True
                break
        if not list_complete:
            break

        # Full windows still catch late inserts, removals and changes. Refresh any
        # same-round detail whose listing changed or whose order gained a row.
        if previous is not None:
            for key in previous.keys() | deliveries.keys():
                before, after = previous.get(key), deliveries.get(key)
                if before != after:
                    for value in (before, after):
                        if value is not None:
                            order_cache.pop(delivery_order_id(value[1]), None)
        previous = deliveries

        if supplier_filter:
            supplier_filter.excluded.clear()
        list_verified = {}
        for _, record in deliveries.values():
            normal = list_verified_cost(record, references[record['platform']], repeated_orders)
            if normal is not None:
                list_verified[record['record_id']] = normal
        ordered = sorted(deliveries.values(), key=lambda item: item[0], reverse=True)
        recent = [item for item in ordered if item[0] >= recent_start]
        older = {p: [] for p in PLATFORMS}
        for item in ordered[len(recent):]:
            older[item[1]['platform']].append(item)
        verified = {p: [] for p in PLATFORMS}
        recent_timeouts = timed_out.copy()
        try:
            for record, normal in verified_v6_deliveries(
                    reader, recent, order_cache, recent_timeouts, list_verified, supplier_filter):
                if normal is not None:
                    verified[record['platform']].append(normal)
            if combined_ready and recent_timeouts - timed_out:
                raise ValueError('cost_order_detail_timeout')
        except (ValueError, OSError) as error:
            if not combined_ready:
                raise
            for platform in needs_more:
                result[platform]['segment_history_gap'] = str(error)
            break
        timed_out = recent_timeouts

        history = {}
        for platform, records in verified.items():
            if platform in timed_out:
                continue
            ordered_older = sorted(older[platform], key=lambda item: (item[0], item[1]['record_id']), reverse=True)
            older[platform] = ordered_older
            history[platform] = fill_delivery_history(reader, platform, records, ordered_older, order_cache,
                                                       list_verified, bounds[platform], timed_out, supplier_filter=supplier_filter)

        combined_ready = all(qualified >= 6 for p, (_, qualified, _, _) in history.items()
                             if p not in timed_out)
        needs_more = set()
        for platform, (inspected, qualified, band_gap, _) in history.items():
            if platform in timed_out:
                continue
            records = verified[platform]
            remaining = older[platform][inspected:]
            history_gap = None
            if band_gap and (combined_ready or hours == 192):
                extra, _, band_gap, history_gap = fill_delivery_history(
                    reader, platform, records, remaining, order_cache, list_verified, bounds[platform],
                    timed_out, fill_bands=True, supplier_filter=supplier_filter)
                inspected += extra
            unchecked = len(older[platform]) - inspected
            scope = dict(list_start=start.isoformat(), list_end=end.isoformat(),
                         full_detail_start=recent_start.isoformat(), older_detail_rows_checked=inspected,
                         older_detail_rows_not_checked=unchecked)
            if unchecked:
                # Keep the CLI's original JSON scalar type for usable references.
                scope['qualification_reference_cny_per_k'] = (
                    reference_inputs[platform] if references[platform] is not None else None)
            result[platform] = dict(records=records, window_complete=True,
                                    history_complete=hours == 192 and not unchecked and not history_gap,
                                    detail_scope=scope)
            if supplier_filter:
                excluded = [r for r in supplier_filter.excluded.values() if r['platform'] == platform]
                result[platform].update(excluded_supplier_records=excluded,
                                        own_supply_supplier_id=supplier_filter.supplier_id)
                if not records and any(r['reason'] == 'cost_supplier_identity_unverified' for r in excluded):
                    result[platform]['reason'] = 'cost_supplier_identity_unverified'
            if history_gap:
                result[platform]['segment_history_gap'] = history_gap
            if qualified < 6 or (band_gap and not history_gap):
                needs_more.add(platform)
        if not needs_more:
            break
    for platform in timed_out:
        result[platform] = dict(records=[], window_complete=False, history_complete=False,
                                reason='cost_order_detail_timeout')
        if supplier_filter:
            result[platform].update(own_supply_supplier_id=supplier_filter.supplier_id, excluded_supplier_records=[
                row for row in supplier_filter.excluded.values() if row['platform'] == platform])
    return result


def collect(*, curve_v6=False, confirmed_costs=None, supplier_policy=None):
    supplier_filter = SupplierFilter(supplier_policy) if curve_v6 and supplier_policy is not None else None
    if supplier_filter and not supplier_filter.accounts:
        supplier_filter = None
    reader = V6CostOrderHTTP() if curve_v6 else OrderHTTP()
    if curve_v6:
        observations = []
        samples = collect_v6_delivery_samples(reader, observations, {}, confirmed_costs, supplier_filter)
        checked_at = datetime.now(timezone.utc).isoformat()
        records = []
        for platform in PLATFORMS:
            rows = samples[platform]['records']
            record = dict(rows[0] if rows else {}, platform=platform, checked_at=checked_at,
                          v6_delivery_samples=samples[platform])
            if not rows:
                record.update(status='missing', reason=samples[platform].get(
                    'reason', 'ordinary_delivery_cost_sample_missing'))
            records.append(record)
        return dict(status='valid', cost_protocol='fc27_curve_v6', checked_at=checked_at,
                    costs=records, page_observations=observations)
    # Preserve the existing PC rule and original page limit.
    candidates = {'XBOX': {}, 'PC': {}}
    observations = []
    for number in range(1, 16):
        data = read_page(reader, number, observations)
        for raw in data["rows"]:
            valid = valid_record(raw)
            if not valid:
                continue
            traded, record = valid
            platform = record["platform"]
            if platform in candidates:
                remember(candidates[platform], valid)
        if not data["hasDataRows"] or data["empty"]:
            break
    order_cache = {}
    console = collect_ps_cost(reader, observations, order_cache)
    found = {}
    for platform, deliveries in candidates.items():
        for _, candidate in sorted(deliveries.values(), key=lambda value: value[0], reverse=True):
            normal = verified_delivery_cost(reader, candidate, order_cache)
            if normal is not None:
                found[platform] = normal
                break
    checked_at = datetime.now(timezone.utc).isoformat()
    records = []
    for platform in PLATFORMS:
        if platform in ('PS', 'XBOX'):
            record = dict(console, platform=platform)
            if platform == 'XBOX' and platform in found:
                record['observed_cost'] = {**found[platform], 'checked_at': checked_at}
            records.append(record)
        elif platform in found:
            records.append({**found[platform], "checked_at": checked_at})
        else:
            records.append({"platform": platform, "status": "missing",
                            "reason": "no_valid_recent_record"})
    return {"status": "valid" if all(r["status"] == "valid" for r in records) else "incomplete",
            "checked_at": checked_at, "costs": records, "page_observations": observations}


def failure_result(exc):
    reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
    if isinstance(exc, RuntimeError):
        reason = broker_failure(str(exc)) or reason
    result = {"status": "missing", "reason": reason[:120], "diagnostic": {
        "exception_type": type(exc).__name__,
        "stack": [{"file": os.path.basename(frame.filename), "function": frame.name,
                   "line": frame.lineno} for frame in traceback.extract_tb(exc.__traceback__)[-8:]]}}
    if isinstance(exc, CostPageError):
        result["diagnostic"].update(exc.diagnostic)
    return result


if __name__ == "__main__":
    try:
        references = os.environ.get('FC_V6_COST_REFERENCES')
        policy = json.loads(os.environ.get('FC_V6_SUPPLIER_POLICY', '{}'))
        if not isinstance(policy, dict):
            raise ValueError('cost_supplier_config_invalid')
        result = collect(curve_v6=references is not None,
                         confirmed_costs=json.loads(references) if references is not None else None,
                         supplier_policy=policy)
        print(json.dumps(result))
        raise SystemExit(0 if result["status"] == "valid" else 1)
    except Exception as exc:
        print(json.dumps(failure_result(exc)))
        raise SystemExit(1)
