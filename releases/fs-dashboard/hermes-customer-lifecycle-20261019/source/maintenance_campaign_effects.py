"""Frozen FC27 campaign outcomes, same-order channel costs and GA4 session attribution."""
from datetime import timedelta
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlencode


UTM_PARAMS = {'utm_source': 'mamba', 'utm_medium': 'email'}
GA_METRICS = ('sessions', 'ecommercePurchases', 'purchaseRevenue')
GA_URL = 'https://analyticsdata.googleapis.com/v1beta/properties/541418940:batchRunReports'
GA_PYTHON = '/opt/mmoexp-marketing/venv-ssl/bin/python'


def utm_query(tag):
    return urlencode(dict(UTM_PARAMS, utm_campaign=tag))


def channel_costs(numbers):
    from channel_cache import apply_delivery_cache
    from channel_effects import delivery_index
    from channel_source import apply_cost_overrides, load_costs

    deliveries, source = load_costs()
    base = delivery_index(deliveries)
    rows = [dict(orderNo=number, costCny=base.get(number, {}).get('costCny')) for number in numbers]
    data = apply_cost_overrides(apply_delivery_cache(dict(orders=rows, sources=dict(cost=source))))
    return ({row['orderNo']: row['costCny'] for row in data['orders']},
            data['costOverrides'], data['testOrders'], data['sources']['cost'].get('generatedAt'))


def number(value):
    try:
        value = Decimal(str(value))
        return value if value.is_finite() else None
    except InvalidOperation:
        return None


def money(value):
    return None if value is None else f'{value:.2f}'


def measure_orders(order_rows, read_costs):
    from channel_effects import accounting_row, fraud
    from channel_effects import number as channel_money

    numbers = {row['order_no'] for row in order_rows}
    stamp, issue = None, None
    costs, overrides, test_orders = {}, {}, {}
    if numbers:
        try:
            costs, overrides, test_orders, stamp = read_costs(numbers)
        except (OSError, ValueError, KeyError, TypeError, ImportError):
            issue = 'channel_cost_unavailable'
    result = []
    for row in order_rows:
        key = row['order_no']
        raw = dict(orderNo=key, gid='1327', game='FC27', status=row.get('status_format') or '',
                   refunded=False, salesUsd=channel_money(number(row.get('amount_usd'))),
                   adminSaleCny=channel_money(number(row.get('amount_rmb'))), costCny=costs.get(key))
        assessed = accounting_row(raw, overrides, test_orders)
        if not row.get('test_order') and not assessed['testOrder'] and not fraud(assessed):
            result.append((row, number(assessed['profitCny'])))
    return result, stamp, issue


def order_metrics(measured):
    rows = list(measured)
    buyers = len({row['customer_id'] for row, _ in rows})
    usd = [number(row.get('amount_usd')) for row, _ in rows]
    coins = [number(row.get('purchase_k')) for row, _ in rows]
    gross = [value for _, value in rows]
    missing = gross.count(None)
    total = None if missing else sum(gross, Decimal(0))
    return dict(buyers=buyers, orders=len(rows), amount_usd=money(sum((v for v in usd if v is not None), Decimal(0)))
                if not rows or any(v is not None for v in usd) else None,
                unknown_amount_orders=usd.count(None), gross_cny=money(total), unknown_gross_orders=missing,
                coins_k=format(sum((v for v in coins if v is not None), Decimal(0)), 'f')
                if any(v is not None for v in coins) else None, unknown_coins_orders=coins.count(None))


def ga4_reports(reader, tag, start, ends):
    # The GA4 property uses whole Beijing dates. The FS order windows keep the exact send time.
    fields = dict(sessionManualMedium=UTM_PARAMS['utm_medium'], sessionManualCampaignName=tag)
    filters = [dict(filter=dict(fieldName='sessionManualSource',
                                inListFilter=dict(values=[UTM_PARAMS['utm_source'], 'mambasend'], caseSensitive=False)))]
    filters.extend(dict(filter=dict(fieldName=field,
                                    stringFilter=dict(matchType='EXACT', value=value, caseSensitive=True)))
                   for field, value in fields.items())
    ranges = {days: (start.date().isoformat(), (end - timedelta(microseconds=1)).date().isoformat())
              for days, end in ends.items()}
    requests = [dict(dateRanges=[dict(startDate=first, endDate=last)],
                     metrics=[dict(name=key) for key in GA_METRICS], currencyCode='USD',
                     dimensionFilter=dict(andGroup=dict(expressions=filters)))
                for first, last in ranges.values()]
    response = reader.request('ga4', GA_URL, dict(requests=requests))
    reports = response.get('reports') if isinstance(response, dict) else None
    if not isinstance(reports, list) or len(reports) != len(ranges):
        raise ValueError('GA4_INVALID_RESPONSE')
    results = {}
    for (days, (first, last)), report in zip(ranges.items(), reports):
        meta = report.get('metadata') if isinstance(report, dict) else None
        timezone = meta.get('timeZone') if isinstance(meta, dict) else None
        result = dict(from_date=first, through_date=last, timezone=timezone)
        results[days] = dict(result, state='unavailable', reason='GA4_INVALID_RESPONSE')
        if not isinstance(meta, dict):
            continue
        rows = report.get('rows', [])
        row_count = report.get('rowCount', 0)
        headers = report.get('metricHeaders', [])
        restrictions = meta.get('schemaRestrictionResponse', {})
        if (not isinstance(rows, list) or type(row_count) is not int or len(rows) != row_count
                or len(rows) > 1 or not isinstance(headers, list) or not isinstance(restrictions, dict)):
            continue
        if (meta.get('subjectToThresholding') or meta.get('dataLossFromOtherRow') or meta.get('samplingMetadatas')
                or restrictions.get('activeMetricRestrictions')):
            results[days] = dict(result, state='unavailable', reason='GA4_INCOMPLETE_REPORT')
            continue
        if timezone != 'Asia/Shanghai' or meta.get('currencyCode') != 'USD':
            continue
        # GA4 can omit metric headers when the report contains no rows.
        if (rows or 'metricHeaders' in report) and (
                any(not isinstance(item, dict) for item in headers)
                or tuple(item.get('name') for item in headers) != GA_METRICS):
            continue
        if not rows:
            results[days] = dict(result, state='no_rows', sessions=0, purchases=0, revenue_usd='0.00')
            continue
        values = rows[0].get('metricValues') if isinstance(rows[0], dict) else None
        if (not isinstance(values, list) or len(values) != len(GA_METRICS)
                or any(not isinstance(item, dict) or not isinstance(item.get('value'), str) for item in values)):
            continue
        sessions, purchases, revenue = (number(item['value']) for item in values)
        if (sessions is None or purchases is None or revenue is None or sessions < 0 or purchases < 0
                or sessions != int(sessions) or purchases != int(purchases)):
            continue
        results[days] = dict(result, state='ready', sessions=int(sessions), purchases=int(purchases),
                             revenue_usd=money(revenue))
    return results


def read_ga4(tag, start, ends):
    # Use the installed marketing Python environment and its existing read-only Reader.
    if not Path(GA_PYTHON).is_file():
        return {days: dict(state='unavailable', reason='GA4_READER_NOT_INSTALLED') for days in ends}
    request = json.dumps(dict(tag=tag, start=start.isoformat(),
                              ends={days: end.isoformat() for days, end in ends.items()}))
    try:
        result = subprocess.run([GA_PYTHON, '-B', __file__],
                                input=request, capture_output=True, text=True, timeout=55, check=True)
        return {int(days): value for days, value in json.loads(result.stdout).items()}
    except FileNotFoundError:
        reason = 'GA4_READER_NOT_INSTALLED'
    except subprocess.TimeoutExpired:
        reason = 'GA4_READER_TIMEOUT'
    except (OSError, ValueError, subprocess.SubprocessError):
        reason = 'GA4_READER_UNAVAILABLE'
    return {days: dict(state='unavailable', reason=reason) for days in ends}


def _main():
    from datetime import datetime

    arguments = json.load(sys.stdin)
    ends = {int(days): datetime.fromisoformat(end) for days, end in arguments['ends'].items()}
    sys.path.insert(0, '/opt/mmoexp-marketing/details')
    try:
        from collect_details import Reader
        reader = Reader()
        try:
            return ga4_reports(reader, arguments['tag'], datetime.fromisoformat(arguments['start']), ends)
        finally:
            reader.close()
    except ImportError:
        reason = 'GA4_READER_NOT_INSTALLED'
    except (OSError, ValueError, KeyError, TypeError) as error:
        detail = str(error)
        reason = detail if re.fullmatch(
            r'HTTP_\d{3}|CONTROLLED_CREDENTIAL_REQUIRED|SERVICE_ACCOUNT_IDENTITY_REQUIRED|GA4_INVALID_RESPONSE',
            detail) else 'GA4_READER_UNAVAILABLE'
    return {days: dict(state='unavailable', reason=reason) for days in ends}


if __name__ == '__main__':
    print(json.dumps(_main(), allow_nan=False))
