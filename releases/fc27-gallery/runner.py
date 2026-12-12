"""One cloud task with live Admin rates and protected Gallery writes."""
from datetime import datetime, timezone
from decimal import Decimal
from http.client import HTTPException
import json
from pathlib import Path
import sys
import time
from urllib.parse import urlencode
from domain import (AREAS, CATEGORIES, MODELS, PLATFORMS, PRODUCTS, STOREFRONT_PRODUCTS, TITLES, calculate, digest,
                    generated_keywords, make_payload, matches_identity, number, protected,
                    tier_prices, tier_totals, validate, validate_row, verify_saved)
from storage import ROOT, atomic, read, now
from storefront import collect_storefront

ADMIN_BASE = 'http://127.0.0.1:8911'
ADMIN_IDENTITY = 'chenchaoapi'
COIN_PRODUCTS = {'PS': 163329309, 'XBOX': 163329275, 'PC': 163329343}
COIN_MODEL = 41217957
COIN_CATEGORY = 9623
CACHE_PATH = '/admin/tools.Caches/clear?server=1'
CACHE_RETRY_DELAYS = (31, 60)

def api(manager, path, payload=None):
    status, raw = manager.request(path, data=payload, token=manager.token)
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError):
        raise ValueError('backend_response_invalid') from None
    if status != 200 or value.get('code') != 1:
        raise ValueError('backend_request_rejected')
    return value.get('data')

def collect_rates(manager):
    rates = {}
    for platform, product_id in COIN_PRODUCTS.items():
        try:
            row = admin_product(manager, product_id)
            expected = {'id': product_id, 'mid': COIN_MODEL, 'gid': 1327, 'cid': COIN_CATEGORY,
                        'site_id': 0, 'aid': AREAS[platform], 'title': 'coins'}
            if not matches_identity(row, expected):
                raise ValueError('identity_changed')
            unit_price = number(row.get('unit_price'), 'unit_price', Decimal('0.000001'), 100)
        except (KeyError, TypeError, ValueError, OSError) as error:
            reason = str(error) if isinstance(error, ValueError) else 'backend_read_failed'
            raise ValueError(f'coin_rate_{platform}:{reason}') from None
        rates[platform] = {'usd_per_k': str(unit_price), 'checked_at': now(), 'status': 'ok',
                           'product_id': product_id, 'site_id': 0, 'model_id': COIN_MODEL,
                           'field': 'unit_price', 'source': 'Admin FC27 Coins ALL'}
    return rates

def get_rows(manager):
    for package, model_id in MODELS.items():
        data = api(manager, '/admin/goods.GoodsMould/edit?' + urlencode({'id': model_id}))
        if not matches_identity(data.get('row'), {'id': model_id, 'gid': 1327, 'cid': CATEGORIES[package],
                                                  'title': TITLES[package]}):
            raise ValueError('gallery_model_scope_changed:' + package)
    return {(package, platform): read_row(manager, package, platform)
            for package in MODELS for platform in PLATFORMS}


def admin_product(manager, product_id):
    return api(manager, product_path(product_id))['row']


def product_path(product_id):
    return '/admin/goods.Goods/edit?' + urlencode({'id': product_id})

def read_row(manager, package, platform):
    row = admin_product(manager, PRODUCTS[package][platform])
    validate_row(row, package, platform)
    return row

def summary(rows):
    return [{'package':package, 'platform':platform, 'product_id':row['id'],
             'model_id':row['mid'], 'site_id':row['site_id'], 'title':row['title'],
             'levels':row['more']['lv'],'prices':row['more']['lv_price'],'hours':row['more']['hour']}
            for (package, platform), row in rows.items()]


def cache_result(manager):
    try:
        status, raw = manager.request(CACHE_PATH, data={'type': 'all', 'file': ''}, token=manager.token)
    except (OSError, HTTPException):
        return 'cache_transport_unavailable'
    if status == 429:
        return 'cache_rate_limited'
    if status in (401, 403):
        return 'cache_access_denied'
    try:
        response = json.loads(raw)
    except (ValueError, UnicodeError):
        return 'cache_response_invalid'
    if not isinstance(response, dict):
        return 'cache_response_invalid'
    code = response.get('code')
    if status == 200 and code == 1:
        return 'cleared'
    if status == 200 and code == 0 and '操作过于频繁' in str(response.get('msg') or ''):
        return 'cache_rate_limited'
    if code in (302, 401, 403):
        return 'cache_access_denied'
    return 'backend_request_rejected'


def run_task(job, manager, storefront_reader=collect_storefront):
    if job['kind'] not in ('apply', 'preview', 'reconcile'):
        raise ValueError('unsupported_gallery_task')
    settings = validate(job['settings']) if job['kind'] != 'reconcile' else None
    if not manager.ensure():
        raise ValueError('chenchao_admin_unavailable')
    identity = api(manager, '/admin/index/index')
    if identity.get('adminInfo', {}).get('username') != ADMIN_IDENTITY:
        raise ValueError('chenchao_identity_invalid')
    if job['kind'] == 'reconcile':
        reconcile(job, manager)
        return
    rates = collect_rates(manager)
    quote = calculate(settings, {p:rates[p]['usd_per_k'] for p in PLATFORMS})
    rows = get_rows(manager)
    plan = []
    for (package, platform), row in rows.items():
        before = row['more']['lv_price']
        target = quote['prices'][package][platform]
        plan.append({'package': package, 'platform': platform, 'product_id': row['id'],
                     'before': before, 'after': target, 'hours': row['more']['hour'],
                     'before_total': tier_totals(before), 'after_total': tier_totals(target),
                     'protected_hash': digest(protected(row)), 'keyword_before': row.get('keywords'),
                     'changed': tier_prices(before) != tier_prices(target)})
    view = {'checked_at':now(), 'rates':rates, 'quote':quote, 'targets':summary(rows),
            'plan':plan, 'scope':'full', 'revision':job['revision']}
    if job['kind'] == 'preview':
        try:
            view['storefront'] = read_storefront(storefront_reader, rows)
        except (ValueError, OSError, HTTPException):
            view['storefront'] = []
            view['storefront_status'] = 'unavailable'
        job['finished_at'] = now()
    job.update({'view':view,'steps':[],'status':'previewed' if job['kind']=='preview' else 'running'})
    persist(job)
    atomic(ROOT/'latest.json', view)
    if job['kind'] == 'preview':
        return
    # Re-read ALL affected rows before submitting the first write.
    for step in plan:
        key = step['package'], step['platform']
        current = read_row(manager, step['package'], step['platform'])
        if protected(current) != protected(rows[key]) or current.get('keywords')!=rows[key].get('keywords') or current['more']['lv_price'] != step['before']:
            raise ValueError('backend_changed_before_write')
    for step in plan:
        if not step['changed']:
            job['steps'].append({**step,'status':'unchanged'})
            persist(job)
            continue
        package, platform = step['package'], step['platform']
        row = rows[package, platform]
        current = read_row(manager, package, platform)
        if protected(current) != protected(row) or current.get('keywords')!=row.get('keywords') or current['more']['lv_price'] != step['before']:
            raise ValueError('backend_changed_during_write')
        # Reject quotes that aged while waiting/reading backend forms.
        oldest = min(datetime.fromisoformat(rate['checked_at']) for rate in rates.values())
        if (datetime.now(timezone.utc) - oldest).total_seconds() > 180:
            raise ValueError('coin_quote_expired')
        payload = make_payload(current, package, platform, step['after'])
        record = {**step,'status':'dispatching','started_at':now()}
        job['steps'].append(record)
        persist(job)  # Durable intent before POST: no blind retry after interruption.
        try:
            api(manager, product_path(step['product_id']), payload)
            target_prices = tier_prices(step['after'])
            for attempt in range(3):
                if attempt:
                    time.sleep(5)
                after = read_row(manager, package, platform)
                prices = after['more']['lv_price']
                if verify_saved(current, after, package, platform) and tier_prices(prices) == target_prices:
                    break
                record.setdefault('readback_mismatches', []).append({'checked_at': now(), 'prices': prices.split(',')})
                persist(job)
            else:
                raise ValueError('write_readback_mismatch')
        except Exception as error:
            record['status'] = 'uncertain'
            record['reason'] = str(error) if isinstance(error, ValueError) else 'backend_transport_unavailable'
            persist(job)
            raise ValueError('write_uncertain_do_not_replay') from None
        record['status'] = 'confirmed'
        if after.get('keywords') != current.get('keywords'):
            record['native_keyword_normalization'] = True
        record['checked_at'] = now()
        persist(job)
    final = get_rows(manager)
    for step in plan:
        package, platform = step['package'], step['platform']
        row = final[package, platform]
        if not verify_saved(rows[package, platform], row, package, platform) or tier_prices(row['more']['lv_price']) != tier_prices(step['after']):
            raise ValueError('final_verification_failed')
    applied_path = ROOT/'applied.json'
    previous_apply = read(applied_path, {})
    cache_pending = any(step['changed'] for step in plan) or previous_apply.get('cache_clear_pending', False)
    applied = {'business_hash': quote['business_hash'], 'rates': rates, 'job_id': job['id'], 'at': now(),
               'cache_cleared': False, 'cache_clear_pending': cache_pending}
    view['targets'] = summary(final)
    view['applied_at'] = now()
    atomic(ROOT/'latest.json',view)
    atomic(applied_path, applied)
    job.update(status='confirmed', finished_at=now())
    if cache_pending:
        job.update(cache_status='cache_clear_pending', cache_attempts=[])
    # Persist the Admin verdict before attempting the independent cache flush.
    persist(job)
    if cache_pending:
        for delay in (*CACHE_RETRY_DELAYS, None):
            result = cache_result(manager)
            job['cache_attempts'].append(result)
            if result == 'cleared':
                atomic(applied_path, {**applied, 'cache_cleared': True, 'cache_clear_pending': False})
                job['cache_status'] = 'cleared'
            persist(job)
            if result in ('cleared', 'cache_access_denied') or delay is None:
                break
            time.sleep(delay)

def read_storefront(reader, rows):
    result = reader(rows=rows)
    expected = {(package, platform, STOREFRONT_PRODUCTS[package][platform]) for package, platform in rows}
    if (len(result) != len(expected) or
            {(row['package'], row['platform'], row['product_id']) for row in result} != expected):
        raise ValueError('storefront_readback_incomplete')
    return result


def reconcile(job, manager):
    """Read interrupted tasks once; never resubmit an old plan or enable automation."""
    results = []
    for path in (ROOT/'jobs').glob('*.json'):
        prior = read(path)
        if prior['status'] != 'uncertain':
            continue
        if any(PRODUCTS.get(step['package'], {}).get(step['platform']) != step['product_id']
               for step in prior.get('view', {}).get('plan', [])):
            raise ValueError('legacy_gallery_operation_requires_original_readback')
        plan = prior.get('view', {}).get('plan', [])
        rows = get_rows(manager)
        if len(plan) != len(rows) or {(s['package'], s['platform']) for s in plan} != set(rows):
            raise ValueError('reconcile_plan_incomplete')
        states = []
        for step in plan:
            current = rows[step['package'], step['platform']]
            valid_hash = digest(protected(current)) == step['protected_hash']
            if 'keyword_before' not in step:
                # Read-only reconciliation for pre-release jobs whose checksum
                # included keywords. Prove the original hash, never discard it.
                baseline = protected(current)
                valid_hash = any(digest({**baseline,'keywords':word})==step['protected_hash'] for word in (None,current.get('keywords')))
            elif current.get('keywords') not in (step['keyword_before'],generated_keywords(step['package'],step['platform'])):
                raise ValueError('reconcile_keywords_changed')
            if not valid_hash:
                raise ValueError('reconcile_other_fields_changed')
            if tier_prices(current['more']['lv_price']) != tier_prices(step['after']):
                raise ValueError('reconcile_price_target_mismatch')
            states.append({'product_id':step['product_id'],'result':'target'})
        prior.update(status='confirmed',reconciled_at=now(),reconciliation=states)
        atomic(path, prior)
        results.append({'job_id':prior['id'],'products':states})
    job.update(status='confirmed_reconciled',reconciliation=results,finished_at=now())
    persist(job)

def persist(job):
    atomic(ROOT/'jobs'/(job['id']+'.json'), job)

def main():
    job = read(Path(sys.argv[1]))
    try:
        sys.path.insert(0, '/opt/fc27-cloud-browser')
        from fc_shared_admin import SessionManager

        run_task(job, SessionManager({'P2PAH_API_BASE': ADMIN_BASE}))
    except Exception as error:
        writes = [x for x in job.get('steps', []) if x['status'] != 'unchanged']
        job['status'] = 'uncertain' if writes else 'failed'
        # Never log raw network errors, backend descriptions, passwords or tokens.
        job['error'] = str(error) if isinstance(error, ValueError) else 'cloud_task_unavailable'
        job['finished_at'] = now()
        persist(job)
        print(json.dumps({'status':job['status'],'error':job['error']}))
        raise SystemExit(2)
    print(json.dumps({'status':job['status'],'id':job['id']}))

if __name__ == '__main__':
    main()
