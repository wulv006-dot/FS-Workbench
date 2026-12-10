"""Publish and read only the completed G0-2 homepage projections."""
from contextlib import closing
from datetime import date, datetime, timedelta
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sqlite3
from time import monotonic

from home_closed import PERIODS, PROFILES, build_cells, dates
from home_snapshot import BJ, SCOPE, WITHDRAWN, read as read_legacy, signature

# Keep the existing worker, its native input revision and its open-period publications intact.
def projection_revision(native_revision):
    sha = hashlib.sha256(native_revision.encode())
    for name in ('home_closed.py', 'home_closed_store.py'):
        sha.update(Path(__file__).with_name(name).read_bytes())
    return sha.hexdigest()


def location(root, profile, period, part):
    return root / 'fc-home' / 'closed' / (profile + '.' + period + '.' + part + '.json')


def source_receipts(root, revision):
    """Read source withdrawals and recoveries across Beijing dates, independently of closed packets."""
    directory = root / 'fc-home'
    file = directory / 'closed' / 'source-receipts.json'
    saved = snapshot_file(file) or {}
    receipts = dict(saved.get('sources', {})) if saved.get('revision') == revision else {}
    db_file = directory / 'published.sqlite3'
    if db_file.is_file():
        with closing(sqlite3.connect(db_file.resolve().as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
            for key, published, failure in db.execute(
                    'SELECT selector,published,failure FROM snapshots WHERE published IS NOT NULL OR failure IN (?,?)',
                    WITHDRAWN):
                selection = json.loads(key)
                part = selection['part']
                # The native worker atomically withdraws every period for this source.
                # Only the same witness that confirms recovery can establish its next
                # source-wide withdrawal. A failed sibling keeps its old denial label.
                if (selection.get('scope') != SCOPE or selection.get('revision') != revision
                        or selection.get('period') != {'main':'yesterday','detail':'today','goal':'month'}.get(part)):
                    continue
                denied = failure if failure in WITHDRAWN else None
                old = receipts.get(part, {})
                # One witness row per source and Beijing date. Its current state reflects
                # the last denial/publish on that key, even when ordinary failures touch it.
                if selection['end'] >= old.get('end',''):
                    receipts[part] = dict(end=selection['end'], at=published if not denied else None, denied=denied)
    return file, saved, dict(revision=revision, sources=receipts)


def detail_preference(new, old, bounds):
    """Compare actual native observation times on every subinterval of the selected period."""
    start, end = bounds[0]+' 00:00', (date.fromisoformat(bounds[1])+timedelta(days=1)).isoformat()+' 00:00'
    def vector(data):
        cursor = start
        rows = []
        for row in data['all'].get('inputCoverage', []):
            if row['start'] != cursor or row['end'] <= cursor:
                return []
            rows.append((row['end'],datetime.fromisoformat(row['readAt'])))
            cursor = row['end']
        return rows if cursor == end else []
    candidate, baseline = vector(new), vector(old)
    if not candidate or not baseline:
        return None
    i = j = 0
    newer = older = False
    while i < len(candidate) and j < len(baseline):
        new_end, new_read = candidate[i]
        old_end, old_read = baseline[j]
        newer |= new_read > old_read
        older |= new_read < old_read
        if new_end <= old_end:
            i += 1
        if old_end <= new_end:
            j += 1
    if newer and older:
        return None
    return 'new' if newer else 'baseline'


def snapshot_file(path):
    try:
        packet = json.loads(path.read_bytes())
        return packet if isinstance(packet, dict) else None
    except (FileNotFoundError, ValueError):
        return None


def ranked_main(packet):
    """The published native packet must account for its own all-site Admin totals."""
    data = packet['data']
    version = packet.get('sourceVersion')
    if packet.get('failure') or not version or data.get('sourceArchive', {}).get('version') != version:
        return False
    admin = data['profile']['supplement']
    games = admin.get('dimensions', {}).get('games')
    metrics = admin.get('metrics', {})
    sales = metrics.get('revenueUsd', {}).get('value')
    orders = metrics.get('orders', {}).get('value')
    if not isinstance(games, list) or type(sales) not in (int, float) or type(orders) is not int:
        return False
    row_sales = Decimal(0)
    row_orders = 0
    for row in games:
        if (not isinstance(row, dict) or row.get('adminGameId') is None or
                type(row.get('orders')) is not int or type(row.get('revenueUsd')) not in (int, float)):
            return False
        value = Decimal(str(row['revenueUsd']))
        if not value.is_finite():
            return False
        row_sales += value
        row_orders += row['orders']
    return row_sales == Decimal(str(sales)) and row_orders == orders


def publish(root, definitions, config, archive, at, log, guard):
    from fc_detail import atomic
    revision = signature(config)
    version = projection_revision(revision)
    anchor = at.astimezone(BJ).date()
    guard()
    file, saved, receipts = source_receipts(root, revision)
    if receipts['sources'] and receipts != saved:
        atomic(file, receipts)
    for (profile, period, part), data, failure in build_cells(root, archive, definitions, config, revision, anchor):
        guard()
        key = dict(profile=profile, period=period, part=part)
        destination = location(root, profile, period, part)
        current = snapshot_file(destination)
        if failure:
            if current and current.get('revision') == version and current.get('failure') != failure:
                atomic(destination, {**current, 'failure':failure})
            log('closed_waiting', **key, reason=failure)
            continue
        identity = data['all']['snapshot_id'] if part == 'detail' else data['sourceArchive']['version']
        if (current and current.get('revision') == version and current.get('sourceVersion') == identity
                and current.get('anchor') == anchor.isoformat() and not current.get('failure')):
            continue
        now = datetime.now(BJ)
        packet = dict(**key, revision=version, anchor=anchor.isoformat(), sourceVersion=identity,
                      publishedAt=now.isoformat(), data=data, failure=None)
        atomic(destination, packet)
        log('closed_published', **key, sourceVersion=identity, publishedAt=now.isoformat())


def read(root, params, revision, at=None, denied_detail=None):
    at = at or datetime.now(BJ)
    legacy = root / 'fc-home'
    if set(params) != {'mode','profile','home','anchor','part'} or any(len(v) != 1 for v in params.values()):
        raise ValueError('invalid_home_selection')
    profile, period, part = (params[k][0] for k in ('profile','home','part'))
    if period not in PERIODS:
        return read_legacy(legacy, params, revision, at)
    if (params['mode'] != ['fc-detail'] or part not in ('detail','main','summary')
            or profile != 'FC27' and part in ('detail','main')
            or part == 'summary' and profile not in PROFILES[1:]):
        raise ValueError('invalid_home_selection')
    anchor = at.astimezone(BJ).date()
    if params['anchor'] != [anchor.isoformat()]:
        return 409, {'status':'date_changed'}
    profile = 'MMOEXP' if part == 'main' else profile
    original = (part == 'main' and period in ('yesterday','week')) or (part == 'detail' and period == 'week')
    baseline = read_legacy(legacy, params, revision, at) if original else None
    if baseline and baseline[0] == 403:
        return baseline
    missing = (200, dict(status='not_ready', period=period, part=part))
    requested = dates(period, anchor)
    if requested is None:
        return missing
    source = 'detail' if part == 'detail' else 'goal' if profile == 'FC27' else 'main'
    reason = source_receipts(root, revision)[2]['sources'].get(source, {}).get('denied')
    if reason:
        return 403, {'status':'denied', 'reason':reason}
    if part == 'detail' and denied_detail and denied_detail(*requested):
        return 403, {'status':'denied'}
    packet = snapshot_file(location(root, profile, period, part))
    if not packet or packet.get('revision') != projection_revision(revision):
        return baseline or missing
    emitted = date.fromisoformat(packet['anchor'])
    if (emitted > anchor or (packet.get('profile'), packet.get('period'), packet.get('part')) != (profile, period, part)
            or anchor-emitted > timedelta(days=9)
            or period == 'month-closed' and emitted.replace(day=1) != anchor.replace(day=1)):
        return baseline or missing
    data = packet['data']
    if baseline and baseline[1]['status'] == 'available':
        if emitted != anchor:
            return baseline
        prior = baseline[1]['data']
        if part == 'detail':
            preferred = detail_preference(data, prior, requested)
            if preferred == 'baseline':
                return baseline
            if preferred is None:
                return 200, {**missing[1], 'failure':'home_detail_source_revision_conflict'}
        # Yesterday/week main can select the complete native archive, including its
        # original capture times. Never attach ranking rows to a different denominator.
        elif not ranked_main(packet) and any(datetime.fromisoformat(data['profile'][s]['capturedAt']) <
                                             datetime.fromisoformat(prior['profile'][s]['capturedAt'])
                                             for s in ('supplement','primary')):
            return baseline
    actual = dates(period, emitted)
    if part == 'detail' and emitted != anchor and denied_detail and denied_detail(*actual):
        return 403, {'status':'denied'}
    _, end = actual
    stop = (date.fromisoformat(end) + timedelta(days=1)).isoformat() + ' 00:00'
    age = (at - datetime.fromisoformat(packet['publishedAt'])).total_seconds()
    return 200, dict(status='available', part=part, period=period, data=data, publishedAt=packet['publishedAt'],
                     ageSeconds=max(0,int(age)), sourceCutoff=stop, sourceVersion=packet['sourceVersion'],
                     sourceAgeSeconds=max(0,int((at-datetime.strptime(stop,'%Y-%m-%d %H:%M').replace(tzinfo=BJ)).total_seconds())),
                     stale=bool(packet.get('failure')) or emitted < anchor or age >= (48 if part == 'detail' else 13)*3600,
                     retained=emitted < anchor, sourceAnchor=emitted.isoformat(), failure=packet.get('failure'))


def main():
    import fcntl
    from collector import PROFILES as DEFINITIONS
    from daily_archive import Archive
    from cache_retention import maintenance_reader
    from home_runtime import Timings, YieldSlot, admit, priority_watch

    timing = Timings()
    root = Path('/var/lib/fs-business-ranges')
    start = monotonic()
    at = datetime.now(BJ)
    outcome = 'completed'
    try:
        admit()
        with (root / 'fc-home' / 'worker.lock').open('a+b') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with maintenance_reader(create=False), priority_watch():
                config = json.loads(Path(__file__).with_name('fc_detail_config.json').read_bytes())
                if not config['enabled']:
                    raise YieldSlot('source_disabled')
                publish(root, {row[0]:row for row in DEFINITIONS}, config, Archive(), at, timing.log, admit)
    except (YieldSlot, BlockingIOError) as exc:
        outcome = str(exc) if isinstance(exc,YieldSlot) else 'busy'
    except Exception as exc:
        outcome = 'failed_' + type(exc).__name__
        raise
    finally:
        timing.log('closed_cycle', outcome=outcome, upstreamRequests=0, seconds=round(monotonic()-start,3))


if __name__ == '__main__':
    main()
