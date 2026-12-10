"""Publish and read only the completed G0-2 homepage projections."""
from datetime import date, datetime, timedelta
import hashlib
import json
from pathlib import Path
from time import monotonic

from home_closed import PERIODS, PROFILES, build_cells, dates
from home_snapshot import BJ, read as read_legacy, signature

# Keep the existing worker, its native input revision and its open-period publications intact.
def projection_revision(native_revision):
    sha = hashlib.sha256(native_revision.encode())
    for name in ('home_closed.py', 'home_closed_store.py'):
        sha.update(Path(__file__).with_name(name).read_bytes())
    return sha.hexdigest()


def location(root, profile, period, part):
    return root / 'fc-home' / 'closed' / (profile + '.' + period + '.' + part + '.json')


def source_reference(root, part, profile, anchor, revision, at):
    # Native home aggregates share the authenticated range scope. Carry the existing
    # source withdrawal through to the new cells, even if their files still exist.
    reference_part = 'detail' if part == 'detail' else 'goal' if profile == 'FC27' else 'main'
    reference_period = {'detail':'today', 'goal':'month', 'main':'yesterday'}[reference_part]
    return read_legacy(root / 'fc-home', dict(mode=['fc-detail'], profile=['FC27'], home=[reference_period],
                       anchor=[anchor.isoformat()], part=[reference_part]), revision, at)


def snapshot_file(path):
    try:
        packet = json.loads(path.read_bytes())
        return packet if isinstance(packet, dict) else None
    except (FileNotFoundError, ValueError):
        return None


def publish(root, definitions, config, archive, at, log, guard):
    from fc_detail import atomic
    revision = signature(config)
    version = projection_revision(revision)
    anchor = at.astimezone(BJ).date()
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
    if dates(period, anchor) is None:
        return missing
    code, value = source_reference(root, part, profile, anchor, revision, at)
    if code == 403:
        return code, value
    packet = snapshot_file(location(root, profile, period, part))
    if not packet or packet.get('revision') != projection_revision(revision):
        return baseline or missing
    emitted = date.fromisoformat(packet['anchor'])
    if (emitted > anchor or (packet.get('profile'), packet.get('period'), packet.get('part')) != (profile, period, part)
            or anchor-emitted > timedelta(days=9)
            or period == 'month-closed' and emitted.replace(day=1) != anchor.replace(day=1)):
        return baseline or missing
    # Check the selected day and, for an older retained version, its original source scope.
    for offset in range(1, (anchor-emitted).days + 1):
        day = anchor - timedelta(days=offset)
        code, value = source_reference(root, part, profile, day, revision, at - timedelta(days=offset))
        if code == 403:
            return code, value
    data = packet['data']
    if part == 'detail' and denied_detail and denied_detail(*dates(period, emitted)):
        return 403, {'status':'denied'}
    if baseline and baseline[1]['status'] == 'available':
        if part == 'detail' or emitted != anchor:
            return baseline
        old = baseline[1]['data']['profile']
        new = data['profile']
        # Never splice ranking rows from an earlier Admin capture into a later card.
        if any(datetime.fromisoformat(new[s]['capturedAt']) < datetime.fromisoformat(old[s]['capturedAt'])
               for s in ('supplement','primary')):
            return baseline
    _, end = dates(period, emitted)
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
