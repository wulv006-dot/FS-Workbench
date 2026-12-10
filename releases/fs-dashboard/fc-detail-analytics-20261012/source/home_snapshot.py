"""Read the fixed, authenticated homepage projections. This module has no upstream client."""
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

BJ = timezone(timedelta(hours=8))
SCOPE = 'authenticated-range/home-aggregate-v1'
DETAIL_FILTERS = dict(site_group='all', customer='all', product='all', bucket='all', pool='paid')
TTL = 75 * 60
ORDER_LOGIN_LOST = 'order_login_lost'
WITHDRAWN = ('denied', ORDER_LOGIN_LOST)


def legacy_pending(details, summary):
    """Local health readback includes both queued and already-reading legacy sources."""
    with details.lock:
        if any(job['state'] == 'pending' for job in details.jobs.values()):
            return True
    with summary.lock:
        return any(slot['state'] == 'pending' for entry in summary.entries.values() for slot in entry.values())


def periods(at):
    day = at.astimezone(BJ).date()
    yesterday = day - timedelta(days=1)
    return {name: (start.isoformat(), end.isoformat()) for name, start, end in (
        ('today', day, day), ('week', day - timedelta(days=7), yesterday),
        ('month', day.replace(day=1), day), ('yesterday', yesterday, yesterday))}


def signature(config):
    # Include installed sources: a mapping, normalization or scope change cannot reuse an old projection.
    files = ('fc_detail_reader.py', 'fc_detail_model.py', 'fc_dashboard.py', 'home_source.py',
             'home_snapshot.py', 'home_worker.py', 'home_runtime.py', 'live_summary.py', 'summary_bridge.py', 'admin_summary.py',
             'range_primary_reader.py')
    sig = hashlib.sha256(json.dumps(config, sort_keys=True).encode())
    paths = [Path(__file__).with_name(name) for name in files]
    paths.extend((Path('/opt/fs-hermes-fc/channel_cost_source.py'),
                  Path('/opt/fs-transaction-snapshot/collector.py'), Path('/opt/fs-transaction-snapshot/primary_fields.py'),
                  Path(__file__).with_name('supplement_fields.py')))
    for path in paths:
        if path.is_file():
            sig.update(path.name.encode())
            sig.update(path.read_bytes())
    return sig.hexdigest()


def selector(period, part, at, revision):
    start, end = periods(at)[period]
    return json.dumps(dict(scope=SCOPE, profile='FC27', period=period, part=part, start=start, end=end,
                           sourceProfile='MMOEXP' if part == 'main' else 'FC27',
                           grain='hour' if period == 'today' and part == 'detail' else 'day',
                           platforms=['all','PS','XBOX','PC'], filters=DETAIL_FILTERS, revision=revision),
                      sort_keys=True, separators=(',', ':'))


def read(directory, params, revision, at=None):
    at = at or datetime.now(BJ)
    if (set(params) != {'mode','profile','home','anchor','part'} or any(len(v) != 1 for v in params.values())
            or params['mode'] != ['fc-detail'] or params['profile'] != ['FC27']):
        raise ValueError('invalid_home_selection')
    period, part = params['home'][0], params['part'][0]
    allowed = {'detail': ('today','week','month'), 'main': ('week','month','yesterday'), 'goal': ('month',)}
    if period not in allowed.get(part, ()):
        raise ValueError('invalid_home_selection')
    if params['anchor'] != [at.astimezone(BJ).date().isoformat()]:
        return 409, {'status':'date_changed'}
    key = selector(period, part, at, revision)
    cold = {'status':'not_ready','period':period,'part':part}
    db_path = Path(directory) / 'published.sqlite3'
    if not db_path.is_file():
        return 200, cold
    db = sqlite3.connect(db_path.resolve().as_uri() + '?mode=ro', uri=True, timeout=1)
    try:
        row = db.execute('SELECT payload,published,failure,previous,previous_at FROM snapshots WHERE selector=?',
                         (key,)).fetchone()
    finally:
        db.close()
    if row and row[2] in WITHDRAWN:
        reason = {'reason':ORDER_LOGIN_LOST} if row[2] == ORDER_LOGIN_LOST else {}
        return 403, {'status':'denied', **reason}
    if not row or row[0] is None:
        return 200, {**cold, 'failure': row[2] if row else None}
    failure = row[2]
    for encoded, stamp in ((row[0],row[1]),(row[3],row[4])):
        if encoded is None:
            continue
        try:
            data = json.loads(encoded)
        except ValueError:
            failure = 'invalid_publication'
            continue
        age = max(0, at.timestamp() - stamp)
        span = data.get('all',{}).get('source_period',{}) if part == 'detail' else data.get('query',{}).get('period',{})
        cutoff = span.get('end')
        source_age = None
        if cutoff:
            source_age = max(0, at.timestamp()-datetime.strptime(cutoff,'%Y-%m-%d %H:%M').replace(tzinfo=BJ).timestamp())
        # Closed ranges are revisited for late source revisions. Their end is fixed at midnight.
        closed = period in ('week','yesterday')
        ttl = (48*3600 if part == 'detail' else 13*3600) if closed else TTL
        if period == 'today' and part == 'detail' and source_age is not None:
            stale = bool(failure) or source_age > 90*60
        else:
            stale = bool(failure) or age >= ttl or (not closed and source_age is not None and source_age >= ttl)
        return 200, dict(status='available', data=data, ageSeconds=round(age), sourceCutoff=cutoff,
                         sourceAgeSeconds=int(source_age) if source_age is not None else None,
                         stale=stale, failure=failure,
                         publishedAt=datetime.fromtimestamp(stamp, BJ).isoformat(), period=period, part=part)
    return 200, {**cold, 'failure':failure}
