"""The timer is the only writer of private FC homepage snapshots."""
from contextlib import closing
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import sqlite3
import tempfile

from home_snapshot import BJ, DETAIL_FILTERS, periods, selector, signature


class Publications:
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = directory / 'published.sqlite3'
        # The single timer owns initialization. Readers see a complete schema from first open.
        if not self.path.exists():
            fd, name = tempfile.mkstemp(dir=directory)
            os.close(fd)
            try:
                with closing(sqlite3.connect(name)) as db, db:
                    db.execute('CREATE TABLE snapshots(selector TEXT PRIMARY KEY, payload TEXT, published REAL, '
                               'previous TEXT, previous_at REAL, failure TEXT, touched REAL NOT NULL)')
                os.replace(name, self.path)
            finally:
                if os.path.exists(name):
                    os.unlink(name)

    def publish(self, key, data, at):
        stamp = at.timestamp()
        payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT OR IGNORE INTO snapshots(selector,touched) VALUES(?,?)', (key, stamp))
            db.execute('UPDATE snapshots SET previous=payload,previous_at=published,payload=?,published=?,'
                       'touched=?,failure=NULL WHERE selector=?', (payload, stamp, stamp, key))
            db.execute('DELETE FROM snapshots WHERE touched < ?', (stamp - 9 * 86400,))

    def failed(self, key, code, at):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT OR IGNORE INTO snapshots(selector,touched) VALUES(?,?)', (key, at.timestamp()))
            db.execute("UPDATE snapshots SET failure=CASE WHEN failure='denied' THEN failure ELSE ? END,"
                       "touched=? WHERE selector=?", (code, at.timestamp(), key))

    def current(self, key, at, max_age):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute('SELECT published,failure FROM snapshots WHERE selector=?', (key,)).fetchone()
            return bool(row and row[0] and not row[1] and 0 <= at.timestamp()-row[0] < max_age)


def date_range(start, end):
    day, last = date.fromisoformat(start), date.fromisoformat(end)
    while day <= last:
        yield day.isoformat()
        day += timedelta(days=1)


def run(directory, config, source, timing, at, guard):
    from home_source import Inputs, project
    revision = signature(config)
    store = Publications(directory)
    inputs = Inputs(directory, revision)
    ranges = periods(at)
    today = ranges['today'][0]
    cutoff = at.strftime('%Y-%m-%d %H:%M')
    def key(period, part):
        return selector(period, part, at, revision)
    def publish(period,part,payload,source_cutoff):
        ended = datetime.now(BJ)
        store.publish(key(period,part),payload,ended)
        timing.log('published', period=period, part=part, sourceCutoff=source_cutoff,
                   publishedAt=ended.isoformat(), cycleStartedAt=at.isoformat())
    def mark(period, part, exc):
        code = ('denied' if isinstance(exc, PermissionError) else 'collector_busy' if isinstance(exc, BlockingIOError)
                else str(exc) if isinstance(exc, ValueError) and str(exc).startswith('home_') else 'source_failed')
        store.failed(key(period,part),code,at)
        timing.log('unavailable', period=period, part=part, reason=code)

    # These are native whole-period inputs. Averaging daily margin or summing daily buyer counts is invalid.
    denied_parts = set()
    for period, part in (('month','goal'),('week','main'),('month','main'),('yesterday','main')):
        if part in denied_parts:
            continue
        if period != 'month' and store.current(key(period,part), at, 12*3600):
            continue
        try:
            guard()
            payload = source.summary('FC27' if part == 'goal' else 'MMOEXP',ranges[period],at)
            publish(period,part,payload,payload['query']['period']['end'])
        except (ValueError, OSError, RuntimeError) as exc:
            if isinstance(exc,PermissionError):
                denied_parts.add(part)
                for affected in (('week','month','yesterday') if part=='main' else (period,)):
                    mark(affected,part,exc)
            else:
                mark(period,part,exc)

    needed = list(date_range(min(ranges['week'][0],ranges['month'][0]),today))
    watermarks = inputs.watermarks()
    incomplete = [day for day in reversed(needed[:-1]) if day not in watermarks or watermarks[day][0][:10] == day]
    # Make progress across limited slots. One oldest closed input per pass revisits late trades and revisions.
    closed = [d for d in needed[:-1] if d not in incomplete]
    revisit = min(closed, key=lambda d:watermarks[d][1]) if closed else None
    work = [today,*incomplete]
    if revisit and at.timestamp()-watermarks[revisit][1] >= 24*3600:
        work.append(revisit)
    dirty = set()
    failed = set()
    published = set()
    def publish_ready():
        latest = inputs.watermarks()
        for period in ('today','week','month'):
            start,end = ranges[period]
            days = set(date_range(start,end))
            if not days.intersection(dirty) or days.intersection(failed):
                continue
            stop = cutoff if end == today else (date.fromisoformat(end)+timedelta(days=1)).isoformat()+' 00:00'
            if any(d not in latest or latest[d][0] != (cutoff if d == today else
                   (date.fromisoformat(d)+timedelta(days=1)).isoformat()+' 00:00') for d in days):
                continue
            q = dict(mode='fc-detail', profile='FC27', start=start, end=end, grain='day', **DETAIL_FILTERS,
                     period={'start':start+' 00:00','end':stop})
            if period == 'today':
                q.update(start=start+' 00:00', end=cutoff[:13]+':00', grain='hour')
            try:
                try:
                    value = project(inputs.pieces(start,end),q,config)
                except ValueError as exc:
                    if str(exc) not in ('home_delivery_revision_conflict','home_paid_revision_conflict',
                                        'home_membership_revision_conflict'):
                        raise
                    guard()
                    timing.log('native_period_recheck', period=period, reason=str(exc))
                    value = project([source.capture(q['period'])],q,config)
                publish(period,'detail',value,stop)
                published.add(period)
            except (ValueError, OSError, RuntimeError) as exc:
                if isinstance(exc,PermissionError):
                    raise
                mark(period,'detail',exc)
        dirty.clear()
    for day in work:
        guard()
        stop = cutoff if day == today else (date.fromisoformat(day)+timedelta(days=1)).isoformat()+' 00:00'
        try:
            changes = inputs.update(day,stop,at,source.capture)
            dirty.add(day)
            timing.log('input_ready', day=day, **changes)
            publish_ready()
        except (ValueError, OSError, RuntimeError) as exc:
            if isinstance(exc,PermissionError):
                for p in ('today','week','month'):
                    mark(p,'detail',exc)
                break
            failed.add(day)
            for p in ('today','week','month'):
                if ranges[p][0] <= day <= ranges[p][1]:
                    mark(p,'detail',exc)
    return sorted(published)


def main():
    import fcntl
    from cache_retention import maintenance_reader
    from home_runtime import Sources, Timings, YieldSlot, admit, order_slot
    from time import monotonic
    at = datetime.now(BJ)
    timing = Timings()
    timing.seconds['queue'] = max(0,(at-at.replace(minute=26, second=0, microsecond=0)).total_seconds())
    directory = Path('/var/lib/fs-business-ranges/fc-home')
    directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    state = 'completed'
    try:
        with (directory/'worker.lock').open('a+b') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with order_slot():
                pass  # Skip the slot before any Admin work if the shared collector already owns Order.
            config = json.loads(Path(__file__).with_name('fc_detail_config.json').read_text('utf-8'))
            if not config['enabled']:
                raise YieldSlot('source_disabled')
            with maintenance_reader(create=False):
                source = Sources(config,timing)
                try:
                    run(directory,config,source,timing,at,admit)
                    if timing.failures:
                        state = 'partial'
                finally:
                    source.close()
    except (YieldSlot, BlockingIOError) as exc:
        state = str(exc) if isinstance(exc,YieldSlot) else 'busy'
    except Exception as exc:
        # A native failure can contain an upstream URL or row. Log only its type outside the reader.
        state = 'failed_'+type(exc).__name__
        raise SystemExit(1) from None
    finally:
        timing.log('home_cycle', outcome=state, startedAt=at.isoformat(),
                   elapsedSeconds=round(monotonic()-timing.started,3),
                   seconds={s:round(timing.seconds[s],3) for s in
                            ('queue','admin','order_pages','native_summary','attribution')})


if __name__ == '__main__':
    main()
