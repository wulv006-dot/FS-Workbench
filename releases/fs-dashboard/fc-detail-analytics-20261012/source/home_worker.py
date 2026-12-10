"""The timer is the only writer of private FC homepage snapshots."""
from contextlib import closing
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import sqlite3
import tempfile

from home_snapshot import BJ, DETAIL_FILTERS, ORDER_LOGIN_LOST, WITHDRAWN, periods, selector, signature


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
                               'previous TEXT, previous_at REAL, failure TEXT, touched REAL NOT NULL, inputs TEXT)')
                os.replace(name, self.path)
            finally:
                if os.path.exists(name):
                    os.unlink(name)
        with closing(sqlite3.connect(self.path)) as db, db:
            if 'inputs' not in {row[1] for row in db.execute('PRAGMA table_info(snapshots)')}:
                db.execute('ALTER TABLE snapshots ADD COLUMN inputs TEXT')

    def publish(self, key, data, at, *, inputs=None):
        stamp = at.timestamp()
        payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT OR IGNORE INTO snapshots(selector,touched) VALUES(?,?)', (key, stamp))
            db.execute('UPDATE snapshots SET previous=payload,previous_at=published,payload=?,published=?,'
                       'touched=?,failure=NULL,inputs=? WHERE selector=?', (payload, stamp, stamp, inputs, key))
            db.execute('DELETE FROM snapshots WHERE touched < ?', (stamp - 9 * 86400,))

    def failed(self, key, code, at):
        if code in WITHDRAWN:
            self.deny([key],at,code)
            return
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT OR IGNORE INTO snapshots(selector,touched) VALUES(?,?)', (key, at.timestamp()))
            db.execute("UPDATE snapshots SET failure=CASE WHEN failure IN (?,?) THEN failure ELSE ? END,"
                       "touched=? WHERE selector=?", (*WITHDRAWN, code, at.timestamp(), key))

    def deny(self, keys, at, reason='denied'):
        # REPLACE drops both stored versions and commits the affected selectors together.
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany("INSERT OR REPLACE INTO snapshots(selector,touched,failure) VALUES(?,?,?)",
                           ((key,at.timestamp(),reason) for key in keys))

    def current(self, key, at, max_age):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute('SELECT published,failure FROM snapshots WHERE selector=?', (key,)).fetchone()
            return bool(row and row[0] and not row[1] and 0 <= at.timestamp()-row[0] < max_age)

    def detail_state(self, key):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute('SELECT inputs,failure FROM snapshots WHERE selector=?', (key,)).fetchone()


def date_range(start, end):
    day, last = date.fromisoformat(start), date.fromisoformat(end)
    while day <= last:
        yield day.isoformat()
        day += timedelta(days=1)


def run(directory, config, source, timing, at, guard, *, on_repaired=None):
    from home_closed import DayRepair, closed_detail, dates
    from home_source import Inputs, project
    revision = signature(config)
    store = Publications(directory)
    inputs = Inputs(directory, revision)
    ranges = periods(at)
    today = ranges['today'][0]
    cutoff = at.strftime('%Y-%m-%d %H:%M')
    def key(period, part):
        return selector(period, part, at, revision)
    def publish(period,part,payload,source_cutoff,inputs=None):
        ended = datetime.now(BJ)
        store.publish(key(period,part),payload,ended,inputs=inputs)
        timing.log('published', period=period, part=part, sourceCutoff=source_cutoff,
                   publishedAt=ended.isoformat(), cycleStartedAt=at.isoformat())
    def mark(period, part, exc):
        code = ('collector_busy' if isinstance(exc, BlockingIOError)
                else str(exc) if isinstance(exc, ValueError) and str(exc).startswith('home_') else 'source_failed')
        store.failed(key(period,part),code,at)
        timing.log('unavailable', period=period, part=part, reason=code)
    def deny(periods,part,error):
        reason = ORDER_LOGIN_LOST if error.args == (ORDER_LOGIN_LOST,) else 'denied'
        store.deny([key(period,part) for period in periods],at,reason)
        for period in periods:
            timing.log('unavailable',period=period,part=part,reason=reason)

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
                deny(('week','month','yesterday') if part=='main' else (period,),part,exc)
            else:
                mark(period,part,exc)

    needed = list(date_range(min(ranges['week'][0],ranges['month'][0]),today))
    watermarks = inputs.watermarks()
    incomplete = [day for day in reversed(needed[:-1]) if day not in watermarks or watermarks[day][0][:10] == day]
    # Make progress across limited slots. One oldest closed input per pass revisits late trades and revisions.
    closed = [d for d in needed[:-1] if d not in incomplete]
    revisit = min(closed, key=lambda d:watermarks[d][1]) if closed else None
    work = [today,*incomplete]
    if (revisit and at.timestamp()-watermarks[revisit][1] >= 24*3600
            and not any(watermarks[d][1] == at.timestamp() for d in closed)):
        work.append(revisit)
    remaining = set(work)
    failed = set()
    published = set()
    attempted = {}
    repair = DayRepair(inputs, at, source.capture, guard, on_repaired)
    month_checked = False
    def check_closed_month():
        nonlocal month_checked
        bounds = dates('month-closed', at.date())
        if not bounds or month_checked or any(bounds[0] <= d <= bounds[1] for d in remaining | failed):
            return
        month_checked = True
        try:
            closed_detail(directory.parent, 'month-closed', *bounds, config, revision, repair=repair, check_only=True)
        except PermissionError:
            raise
        except (ValueError, OSError, RuntimeError, KeyError, TypeError, sqlite3.Error) as exc:
            timing.log('closed_waiting', period='month-closed', part='detail',
                       reason=str(exc) if str(exc).startswith('home_') else 'source_failed')
            if on_repaired:
                on_repaired()
        else:
            if on_repaired and not repair.attempted and any(bounds[0] <= d <= bounds[1] for d in work):
                on_repaired()

    def native_recheck(period, q, reason):
        guard()
        timing.log('native_period_recheck', period=period, reason=reason)
        native = source.capture(q['period'])
        if period == 'week':
            try:
                return closed_detail(directory.parent,period,q['start'],q['end'],config,revision,native_recovery=native)
            except (KeyError, TypeError, sqlite3.Error) as exc:
                raise ValueError('home_closed_input_invalid') from exc
        return project([native], q, config)

    def publish_ready():
        latest = inputs.watermarks()
        for period in ('today','week','month'):
            if period == 'week':
                check_closed_month()
                latest = inputs.watermarks()
            start,end = ranges[period]
            days = list(date_range(start,end))
            if not failed.isdisjoint(days) or not remaining.isdisjoint(days):
                continue
            stop = cutoff if end == today else (date.fromisoformat(end)+timedelta(days=1)).isoformat()+' 00:00'
            if any(d not in latest or latest[d][0] != (cutoff if d == today else
                   (date.fromisoformat(d)+timedelta(days=1)).isoformat()+' 00:00') for d in days):
                continue
            # A partition commit survives an interrupted projection. Record its watermark vector
            # with the publication so the next timer can finish it without recapturing the days.
            version = json.dumps([latest[d] for d in days],separators=(',', ':'))
            state = store.detail_state(key(period,'detail'))
            if attempted.get(period) == version or period != 'week' and state == (version,None):
                continue
            attempted[period] = version
            q = dict(mode='fc-detail', profile='FC27', start=start, end=end, grain='day', **DETAIL_FILTERS,
                     period={'start':start+' 00:00','end':stop})
            if period == 'today':
                q.update(start=start+' 00:00', end=cutoff[:13]+':00', grain='hour')
            withdrawn = state and state[1] in WITHDRAWN
            try:
                if period == 'week':
                    # A change outside the week can move a known identity into it,
                    # even when the seven local watermarks still match the old publication.
                    try:
                        value = closed_detail(directory.parent,period,start,end,config,revision,
                                              repair=repair,check_only=bool(withdrawn))
                    except (KeyError, TypeError, sqlite3.Error) as exc:
                        raise ValueError('home_closed_input_invalid') from exc
                    latest = inputs.watermarks()
                    version = json.dumps([latest[d] for d in days],separators=(',', ':'))
                    if state == (version,None):
                        continue
                if withdrawn:
                    value = native_recheck(period,q,'home_recheck_authorization')
                elif period != 'week':
                    try:
                        value = project(inputs.pieces(start,end),q,config)
                    except ValueError as exc:
                        if str(exc) not in ('home_delivery_revision_conflict','home_paid_revision_conflict',
                                            'home_membership_revision_conflict'):
                            raise
                        value = native_recheck(period,q,str(exc))
                publish(period,'detail',value,stop,version)
                published.add(period)
            except (ValueError, OSError, RuntimeError) as exc:
                if isinstance(exc,PermissionError):
                    raise
                mark(period,'detail',exc)
    for day in work:
        guard()
        remaining.remove(day)
        stop = cutoff if day == today else (date.fromisoformat(day)+timedelta(days=1)).isoformat()+' 00:00'
        try:
            try:
                changes = inputs.update(day,stop,at,source.capture)
                timing.log('input_ready', day=day, **changes)
            except PermissionError:
                raise
            except (ValueError, OSError, RuntimeError) as exc:
                failed.add(day)
                for p in ('today','week','month'):
                    if ranges[p][0] <= day <= ranges[p][1]:
                        mark(p,'detail',exc)
            publish_ready()
        except PermissionError as exc:
            deny(('today','week','month'),'detail',exc)
            break
    return sorted(published)


def main():
    import fcntl
    from home_closed_store import publish as publish_closed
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
                    run(directory,config,source,timing,at,admit,on_repaired=lambda:
                        publish_closed(directory.parent,None,config,None,at,timing.log,admit))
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
