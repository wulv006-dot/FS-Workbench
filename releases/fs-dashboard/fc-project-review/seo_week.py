"""End-of-week evidence from one immutable FC27 SEO API snapshot, never from Reino."""
from datetime import date, timedelta
import http.client
import json
from urllib.parse import urlencode


class SnapshotError(ValueError):
    pass


def published_reader(cookie):
    """Same request session; fixed loopback SEO web service rechecks its own ACL on each GET."""
    if cookie:
        try:
            from admin_live_session import session_cookie  # existing FS session allowlist on the range host
            cookie = session_cookie(cookie)
        except ImportError:
            cookie = None

    def get(ident, kind, query):
        if not cookie:
            raise SnapshotError('no_session')
        path = '/dashboard/analytics/seo/api/v1/snapshots/' + ident + '/' + kind
        conn = http.client.HTTPConnection('127.0.0.1', 8957, timeout=5)
        try:
            conn.request('GET', path + ('?' + urlencode(query) if query else ''), headers={'Cookie': cookie})
            resp = conn.getresponse()
            if resp.status != 200:
                raise SnapshotError('http_' + str(resp.status))
            return json.load(resp)
        finally:
            conn.close()
    return get


def rows(get, meta, kind, **filters):
    result, cursor = [], 0
    while True:
        page = get(meta['snapshot_id'], kind, dict(game='FC27', cursor=cursor, limit=100, **filters))
        if (page['snapshot_id'] != meta['snapshot_id'] or page['facts_hash'] != meta['facts_hash'] or
                page['game'] != 'FC27' or not isinstance(page['rows'], list)):
            raise SnapshotError('page_mismatch')
        result.extend(page['rows'])
        after = page['next_cursor']
        if after is None:
            return result
        if not page['rows'] or after != len(result):
            raise SnapshotError('incomplete_page')
        cursor = after


def weekly_ranks(end, get):
    prior = (date.fromisoformat(end) - timedelta(days=7)).isoformat()
    ident = 'seo-' + end
    current = dict(date=end, snapshot_id=ident, facts_hash=None, stale=None, failure_rate=None)
    result = dict(status='unavailable', source='FS SEO · Reino', owner='SEO 负责人',
                  coverage=dict(current=current, previous=dict(date=prior)), visibility=None,
                  top10_changes=None, uncompared_keywords=None, competitors={}, keyword_medians=[],
                  competitor_samples={}, matrix=[])
    try:
        meta = get(ident, 'manifest', {})
    except (SnapshotError, OSError) as exc:
        current['error'] = str(exc) if isinstance(exc, SnapshotError) else type(exc).__name__
        return result
    if meta['snapshot_id'] != ident or meta['publication_date'] != end or 'FC27' not in meta['games']:
        raise SnapshotError('manifest_mismatch')
    current.update(facts_hash=meta['facts_hash'], snapshot_status=meta['data_status'])
    health_rows = rows(get, meta, 'reino-health')
    if not health_rows:
        current['error'] = 'missing_reino_health'
        return result
    health, = health_rows
    if health['source_date'] != end:
        raise SnapshotError('health_date_mismatch')
    last, rate = health.get('latest_observation'), health.get('valid_rate')
    stale = (last != end or rate is None) if 'latest_observation' in health else None
    current.update(reino_status=health['status'], latest_observation=last, stale=stale,
                   failure_rate=round(1-rate, 8) if stale is False else None)
    if stale is not False or health['status'] not in ('available', 'partial', 'provisional'):
        result['status'] = 'partial' if stale else 'unavailable'
        return result

    def today(kind):
        records = rows(get, meta, kind)
        if any(r['source_date'] != end for r in records):
            raise SnapshotError('observation_date_mismatch')
        for row in records:
            if kind != 'competitors' and (not isinstance(row['country'], str) or not row['country']):
                raise SnapshotError('invalid_country')
            if row['device'] not in ('mobile', 'desktop'):
                raise SnapshotError('invalid_device')
        return records

    def endpoints(**dimensions):
        history = {r['source_date']:r for r in rows(get, meta, 'rank-trends', window=90, **dimensions)}
        return history.get(prior, {}), history.get(end, {})

    visibility = []
    for row in today('rank-overview'):
        dims = dict(country=row['country'], device=row['device'])
        old, _ = endpoints(**dims)
        visibility.append(dict(**dims, previous=old.get('visibility'), current=row['visibility'],
                               change=row['week_change']['visibility'], previous_valid=old.get('valid'),
                               current_valid=row['valid'], comparable=row['week_comparable_top10']))
    result['visibility'] = visibility or None
    matrix = today('rank-matrix')
    result['matrix'] = [dict(country=r['country'], group=r['group'], device=r['device'],
                             week_change=r['week_change']) for r in matrix]

    moves, compared = [], 0
    changed_samples = set()
    keywords = today('rank-keywords')
    for row in keywords:
        rank = row['rank']
        if rank is not None and (type(rank) is not int or rank < 1):
            raise SnapshotError('invalid_keyword_rank')
        dims = {key:row[key] for key in ('country', 'group', 'device', 'keyword')}
        result['keyword_medians'].append(dict(**dims, previous_median=row['previous_median'],
                                              median_7d=row['median_7d']))
        if row['state'] != 'valid' or (rank is None and row['effective_depth'] < 10):
            continue
        old, new = endpoints(country=row['country'], device=row['device'], keyword=row['keyword'])
        if new.get('valid') and not old.get('valid'):
            changed_samples.add((row['country'], row['device']))
        if old.get('monitored', 0) > 1 or new.get('monitored', 0) > 1:
            old, new = endpoints(**dims)
        # The publisher pairs IDs. A keyword filter alone can aggregate duplicate IDs.
        if (old.get('monitored') != 1 or new.get('monitored') != 1 or
                new.get('week_comparable_top10') != 1):
            continue
        delta = new['week_change']['top10']
        if delta is None:
            continue
        compared += 1
        if delta:
            moves.append(dict(**dims, movement='entered' if delta > 0 else 'left',
                              current=rank, previous=old['best_rank'], previous_depth=None,
                              current_depth=row['effective_depth'], page=row.get('url') if
                              delta > 0 and row['device']=='desktop' and row.get('url_kind')=='exact' else None))
    for row in visibility:
        row['different_words'] = (row['country'], row['device']) in changed_samples
    result.update(top10_changes=moves if compared else None, uncompared_keywords=len(keywords)-compared)

    shares = today('competitors')
    for device in ('mobile', 'desktop'):
        old, new = endpoints(device=device)
        result['competitor_samples'][device] = dict(previous_valid=old.get('valid'), current_valid=new.get('valid'),
                                                     comparable=new.get('week_comparable_top10'),
                                                     different_words=any(d == device for _, d in changed_samples))
        result['competitors'][device] = [
            dict(brand=r['brand'], current=r['share'], previous=None, change_pp=None)
            for r in shares if r['device']==device and not r['country'] and r['brand']!='MMOEXP']
    # The published competitors view contains only the latest observation.
    result['status'] = 'partial'
    return result
