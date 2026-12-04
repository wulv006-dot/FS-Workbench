"""One cloud task: fresh public quotes, scoped preview or verified P2PAH writes."""
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import sys
import tempfile
from urllib.parse import urlencode
sys.path.insert(0, '/usr/local/bin')
sys.path.insert(0, '/opt/fc27-cloud-browser')
from p2pah_session_service import SessionManager, read_private_config
from storefront_monitor import fetch, page_mapping, offer_from_response, PAGE_URL, GOODS_URL
from domain import *
from storage import ROOT, atomic, read, now

def api(manager, path, payload=None):
    status, raw = manager.request(path, data=payload, token=manager.token)
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError):
        raise ValueError('backend_response_invalid') from None
    if status != 200 or value.get('code') != 1:
        raise ValueError('backend_request_rejected')
    return value.get('data')

def collect_rates():
    rows = {}
    with tempfile.TemporaryDirectory(prefix='gallery-public-') as directory:
        jar = Path(directory) / 'cookies.txt'
        mapping = page_mapping(fetch(PAGE_URL, cookie_jar=jar))
        for code, platform in (('ps','PS'),('xbox','XBOX'),('pc','PC')):
            form = {'Game_id':'1327','top_cid':'1','aid':mapping['servers'][code],
                    'cid':mapping['cid'],'site_id':mapping['site_id']}
            offer = offer_from_response(json.loads(fetch(GOODS_URL, form, 100000, jar)))
            # User explicitly requires 100K pack price / 100, excluding bonus.
            rows[platform] = {**offer, 'usd_per_k':str(Decimal(offer['package_usd'])/100),
                              'checked_at':now(), 'source':PAGE_URL, 'status':'ok'}
    return rows

def get_rows(manager):
    rows = {}
    # Verify the category has precisely these models, then six fixed ALL rows.
    params = {'page':1,'limit':200}
    for i, (field, value) in enumerate((('gid',1327),('cid',10199))):
        params.update({f'search[{i}][field]':field,f'search[{i}][operator]':'=',f'search[{i}][val]':value})
    models = api(manager, '/admin/goods.GoodsMould/index?' + urlencode(params))
    if int(models.get('total', -1)) != 2 or {int(row['id']) for row in models.get('list', [])} != set(MODELS.values()):
        raise ValueError('gallery_models_changed')
    for package in MODELS:
        for platform in PLATFORMS:
            row = api(manager, '/admin/goods.Goods/edit?' + urlencode({'id':PRODUCTS[package][platform]}))['row']
            validate_row(row, package, platform)
            rows[package + ':' + platform] = row
    return rows

def read_row(manager, package, platform):
    row = api(manager, '/admin/goods.Goods/edit?' + urlencode({'id':PRODUCTS[package][platform]}))['row']
    validate_row(row, package, platform)
    return row

def summary(rows):
    return [{'package':key.split(':')[0], 'platform':key.split(':')[1], 'product_id':row['id'],
             'model_id':row['mid'], 'site_id':row['site_id'], 'title':row['title'],
             'levels':row['more']['lv'],'prices':row['more']['lv_price'],'hours':row['more']['hour']}
            for key,row in rows.items()]

def run_task(job, manager, rate_collector=collect_rates):
    settings = validate(job['settings'])
    if not manager.ensure():
        raise ValueError('chenchao_session_unavailable')
    identity = api(manager, '/admin/index/index')
    if identity.get('adminInfo', {}).get('username') != 'chenchao':
        raise ValueError('chenchao_identity_invalid')
    if job['kind'] == 'reconcile':
        reconcile(job, manager)
        return
    rates = rate_collector()  # A failed platform aborts the whole task, never fallback.
    quote = calculate(settings, {p:rates[p]['usd_per_k'] for p in PLATFORMS})
    rows = get_rows(manager)
    applied = read(ROOT/'applied.json', {})
    full = job.get('scope') == 'full' or applied.get('business_hash') != quote['business_hash']
    packages = ('your','provided') if full else ('provided',)
    plan = []
    for package in packages:
        for platform in PLATFORMS:
            row = rows[package+':'+platform]
            target = quote['prices'][package][platform]
            plan.append({'package':package, 'platform':platform,'product_id':row['id'],
                         'before':row['more']['lv_price'], 'after':target,'hours':row['more']['hour'],
                         'protected_hash':digest(protected(row)), 'keyword_before':row.get('keywords'),
                         'changed':[Decimal(x) for x in row['more']['lv_price'].split(',')] != [Decimal(x) for x in target.split(',')]})
    view = {'checked_at':now(), 'rates':rates, 'quote':quote, 'targets':summary(rows),
            'plan':plan, 'scope':'full' if full else 'coins', 'revision':job['revision']}
    job.update({'view':view,'steps':[],'status':'previewed' if job['kind']=='preview' else 'running'})
    persist(job)
    atomic(ROOT/'latest.json', view)
    if job['kind'] == 'preview':
        return
    # Re-read ALL affected rows before submitting the first write.
    for step in plan:
        key = step['package']+':'+step['platform']
        current = read_row(manager, step['package'], step['platform'])
        if protected(current) != protected(rows[key]) or current.get('keywords')!=rows[key].get('keywords') or current['more']['lv_price'] != step['before']:
            raise ValueError('backend_changed_before_write')
    for step in plan:
        if not step['changed']:
            job['steps'].append({**step,'status':'unchanged'})
            persist(job)
            continue
        package, platform = step['package'], step['platform']
        row = rows[package+':'+platform]
        current = read_row(manager, package, platform)
        if protected(current) != protected(row) or current.get('keywords')!=row.get('keywords') or current['more']['lv_price'] != step['before']:
            raise ValueError('backend_changed_during_write')
        # Reject quotes that aged while waiting/reading backend forms.
        stamp = datetime.fromisoformat(rates[platform]['checked_at'])
        if (datetime.now(timezone.utc)-stamp).total_seconds() > 180:
            raise ValueError('coin_quote_expired')
        record = {**step,'status':'dispatching','started_at':now()}
        job['steps'].append(record)
        persist(job)  # Durable intent before POST: no blind retry after interruption.
        payload = make_payload(current, package, platform, step['after'])
        try:
            api(manager, '/admin/goods.Goods/edit?' + urlencode({'id':step['product_id']}), payload)
            after = read_row(manager, package, platform)
            if not verify_saved(current,after,package,platform) or [Decimal(x) for x in after['more']['lv_price'].split(',')] != [Decimal(x) for x in step['after'].split(',')]:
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
        row = final[step['package']+':'+step['platform']]
        if not verify_saved(rows[step['package']+':'+step['platform']],row,step['package'],step['platform']) or [Decimal(x) for x in row['more']['lv_price'].split(',')] != [Decimal(x) for x in step['after'].split(',')]:
            raise ValueError('final_verification_failed')
    if any(step['changed'] for step in plan) or not applied.get('cache_cleared'):
        job['cache_status']='dispatching'
        persist(job)
        api(manager,'/admin/tools.Caches/clear?server=1',{'type':'all','file':''})
        job['cache_status']='cleared'
    job['status'] = 'confirmed'
    job['finished_at'] = now()
    view['targets'] = summary(final)
    view['applied_at'] = now()
    atomic(ROOT/'latest.json',view)
    atomic(ROOT/'applied.json', {'business_hash':quote['business_hash'],'rates':rates,'job_id':job['id'],'at':now(),'cache_cleared':True})
    persist(job)

def reconcile(job, manager):
    """Read interrupted tasks once; never resubmit an old plan or enable automation."""
    results = []
    for path in (ROOT/'jobs').glob('*.json'):
        prior = read(path)
        if prior['status'] != 'uncertain':
            continue
        states = []
        for step in prior.get('view', {}).get('plan', []):
            current = read_row(manager, step['package'], step['platform'])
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
            actual = [Decimal(x) for x in current['more']['lv_price'].split(',')]
            before = [Decimal(x) for x in step['before'].split(',')]
            after = [Decimal(x) for x in step['after'].split(',')]
            if actual not in (before, after):
                raise ValueError('reconcile_price_outside_plan')
            states.append({'product_id':step['product_id'],'result':'target' if actual==after else 'before'})
        prior.update(status='reconciled',reconciled_at=now(),reconciliation=states)
        atomic(path, prior)
        results.append({'job_id':prior['id'],'products':states})
    job.update(status='confirmed_reconciled',reconciliation=results,finished_at=now())
    persist(job)

def persist(job):
    atomic(ROOT/'jobs'/(job['id']+'.json'), job)

def main():
    job = read(Path(sys.argv[1]))
    try:
        run_task(job, SessionManager(read_private_config()))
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
