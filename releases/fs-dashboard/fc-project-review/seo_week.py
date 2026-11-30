"""End-of-week evidence from two immutable FC27 SEO API snapshots, never from Reino."""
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


def rows(get, meta, kind):
    result, cursor = [], 0
    while True:
        page = get(meta['snapshot_id'], kind, dict(game='FC27', cursor=cursor, limit=100))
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


READ_ERRORS = (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, UnicodeError)


def read_day(day, get):
    ident = 'seo-' + day
    proof = dict(date=day, snapshot_id=ident, facts_hash=None, snapshot_status=None, reino_status=None,
                 stale=None, failure_rate=None, issues={})
    data = {}
    try:
        meta = get(ident, 'manifest', {})
        if meta['snapshot_id'] != ident or meta['publication_date'] != day or 'FC27' not in meta['games']:
            raise SnapshotError('manifest_mismatch')
        proof.update(snapshot_status=meta['data_status'], facts_hash=meta['facts_hash'])
        health, = rows(get, meta, 'reino-health')
        if health['source_date'] != day:
            raise SnapshotError('health_date_mismatch')
        last, rate = health.get('latest_observation'), health.get('valid_rate')
        # As in the publisher's R5, a measured absence is stale. A failed projection
        # omits latest_observation altogether; freshness then remains unknown.
        stale = (last != day or rate is None) if 'latest_observation' in health else None
        proof.update(reino_status=health['status'], latest_observation=last, stale=stale,
                     failure_rate=round(1-rate, 8) if stale is False and rate is not None else None)
        if stale is not False or health['status'] not in ('available', 'partial', 'provisional'):
            return data, proof
    except READ_ERRORS as exc:
        proof['issues']['snapshot'] = str(exc) if isinstance(exc, SnapshotError) else type(exc).__name__
        return data, proof
    for kind in ('rank-overview', 'rank-keywords', 'competitors'):
        try:
            records = rows(get, meta, kind)
            if any(r['source_date'] != day for r in records):
                raise SnapshotError('observation_date_mismatch')
            data[kind] = records
        except READ_ERRORS as exc:
            proof['issues'][kind] = str(exc) if isinstance(exc, SnapshotError) else type(exc).__name__
    return data, proof


def index(rows, fields):
    return {tuple(r[k] for k in fields): r for r in rows}


def change(now, then):
    return round(now-then, 5) if now is not None and then is not None else None


def in_top_ten(row):
    if not row or row['state'] != 'valid':
        return None
    if row['rank'] is not None:
        return row['rank'] <= 10
    return False if row['effective_depth'] >= 10 else None


def top_ten(now, then):
    if not now or not then:
        return None, None
    a, b = (index(rows, ('country', 'device', 'keyword_id')) for rows in (now, then))
    moves, compared = [], 0
    for key in sorted(a.keys() & b.keys()):
        cur, prev = a[key], b[key]
        inside, before = in_top_ten(cur), in_top_ten(prev)
        if inside is None or before is None:
            continue
        compared += 1
        if inside != before:
            hit = cur if inside else prev
            moves.append(dict(country=key[0], device=key[1], keyword=cur['keyword'], group=cur['group'],
                              current=cur['rank'], previous=prev['rank'], current_depth=cur['effective_depth'],
                              previous_depth=prev['effective_depth'], movement='entered' if inside else 'left',
                              page=hit.get('url') if key[1]=='desktop' and hit.get('url_kind')=='exact' else None))
    return moves if compared else None, len(a.keys() | b.keys())-compared


def complete(proof):
    return (proof['snapshot_status'] == proof['reino_status'] == 'available' and
            proof['stale'] is False and not proof['issues'])


def brand_shares(data, proof, device):
    # The unfiltered API yields all-country shares, already normalized by brand.
    shares = {r['brand']:r['share'] for r in data.get('competitors', [])
              if r['device'] == device and not r['country']}
    coverage = [r for r in data.get('rank-overview', []) if r['device'] == device]
    measured = (complete(proof) and coverage and all(r['valid'] == r['monitored'] for r in coverage)
                and any(v is not None for v in shares.values()))
    return shares, 0 if measured else None


def top_brands(now, then, current, previous, device):
    a, missing_a = brand_shares(now, current, device)
    b, missing_b = brand_shares(then, previous, device)
    if not a or not b:
        return None
    changes = []
    for brand in (a.keys() | b.keys()) - {'MMOEXP'}:
        cur, prev = a.get(brand, missing_a), b.get(brand, missing_b)
        delta = change(cur, prev)
        if delta is not None:
            changes.append(dict(brand=brand, current=cur, previous=prev, change_pp=delta))
    return sorted(changes, key=lambda r:(-abs(r['change_pp']), r['brand']))[:3] if changes else None


def weekly_ranks(end, get):
    prior = (date.fromisoformat(end)-timedelta(days=7)).isoformat()
    now, current = read_day(end, get)
    then, previous = read_day(prior, get)
    visibility = []
    a, b = (index(d.get('rank-overview', []), ('country', 'device')) for d in (now, then))
    for key in sorted(a.keys() | b.keys()):
        cur, prev = a.get(key, {}).get('visibility'), b.get(key, {}).get('visibility')
        visibility.append(dict(country=key[0], device=key[1], current=cur, previous=prev, change=change(cur, prev)))
    moves, skipped = top_ten(now.get('rank-keywords'), then.get('rank-keywords'))
    brands = {device:top_brands(now, then, current, previous, device) for device in ('mobile', 'desktop')}
    comparable = (visibility and all(r['change'] is not None for r in visibility) and moves is not None
                  and not skipped and all(v is not None for v in brands.values()))
    status = ('complete' if comparable and complete(current) and complete(previous) else
              'partial' if current['facts_hash'] or previous['facts_hash'] else 'unavailable')
    return dict(status=status, source='FS SEO · Reino', coverage=dict(current=current, previous=previous),
                visibility=visibility or None, top10_changes=moves, uncompared_keywords=skipped,
                competitors=brands, owner='SEO 负责人')
