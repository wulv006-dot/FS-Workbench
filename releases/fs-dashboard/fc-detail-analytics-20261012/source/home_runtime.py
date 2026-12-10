"""187 adapters for the homepage timer. All upstream work is serial."""
from collections import defaultdict
from contextlib import closing, contextmanager, redirect_stdout
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import signal
import sqlite3
import sys
import time
from urllib.error import HTTPError
from urllib.request import urlopen

from home_snapshot import BJ, ORDER_LOGIN_LOST

WEB = Path('/var/www/dashboard/fs-home/transactions')
PRICING_DB = Path('/var/lib/fc27-cloud/v3/control.sqlite3')
OPEN_MINUTE, CLOSE_MINUTE = 26, 50


class YieldSlot(BaseException):
    """Stop even inside a native reader's partial-coverage exception handler."""


@contextmanager
def order_authorization():
    try:
        yield
    except (ValueError, PermissionError) as exc:
        cause = exc.__cause__
        if cause is not None:
            from order_http import OrderReadError
            if isinstance(cause, OrderReadError) and str(cause) == 'login_lost':
                raise PermissionError(ORDER_LOGIN_LOST) from exc
            if isinstance(cause, HTTPError) and cause.code in (401,403):
                raise PermissionError('home_order_denied') from exc
        raise


def admit(at=None, ledger=PRICING_DB):
    from fc_pricing_v3.ledger import fully_owned_plans
    started = time.monotonic()
    at = at or datetime.now(BJ)
    if not OPEN_MINUTE <= at.minute < CLOSE_MINUTE:
        raise YieldSlot('outside_window')
    try:
        with closing(sqlite3.connect(ledger.as_uri()+'?mode=ro', uri=True, timeout=0)) as db:
            db.execute('BEGIN')
            due = (at.astimezone(timezone.utc) + timedelta(minutes=3)).isoformat()
            active = db.execute("SELECT 1 FROM durable_jobs WHERE state='running' OR "
                                "(state='queued' AND due_at<=?) LIMIT 1", (due,)).fetchone()
            if active or db.execute('SELECT 1 FROM resource_leases LIMIT 1').fetchone():
                raise YieldSlot('pricing_occupied')
            # The scheduler can enqueue a late :15 even when the queue was empty at :26.
            # Use the scheduler's full resource-set ownership test in this same ledger view.
            slot = at.replace(minute=15,second=0,microsecond=0)
            for plan in fully_owned_plans(db):
                if plan['state'] != 'ACTIVE':
                    continue
                ident = 'cycle:%s:%d:r%d' % (plan['plan_id'],slot.timestamp(),plan.get('resume_count',0))
                row = db.execute("SELECT body FROM durable_jobs WHERE id=? AND kind='cycle' AND state='done'",
                                 (ident,)).fetchone()
                body = json.loads(row[0]) if row else {}
                result = body.get('result') or {}
                complete = (result.get('status') in ('confirmed','no_price_change','NO_CHANGE')
                            or result.get('status') in ('NO_PRICE_CHANGE','PROOF_INCOMPLETE')
                            and result.get('write_performed') is False)
                if (body.get('plan_id') != plan['plan_id']
                        or body.get('revision') != plan['revision'] or body.get('manual_requested')
                        or body.get('manual_preview_id') or not body.get('scheduled_at')
                        or datetime.fromisoformat(body['scheduled_at']) != slot
                        or not body.get('completed_at') or not slot <= datetime.fromisoformat(body['completed_at']) <= at
                        or not complete):
                    raise YieldSlot('pricing_cycle_unconfirmed')
            # These original operations are eligible for scheduler reconciliation before a job exists.
            if db.execute("SELECT 1 FROM operations WHERE status IN ('DISPATCHED','UNKNOWN','PARTIALLY_APPLIED',"
                          "'BACKEND_CONFIRMED','CACHE_CONFIRMED','PUBLIC_PENDING','KNOWN_PARTIAL_PUBLIC_PENDING') "
                          "OR status IS NULL LIMIT 1").fetchone():
                raise YieldSlot('pricing_occupied')
    except (sqlite3.Error, KeyError, TypeError, ValueError):
        raise YieldSlot('pricing_state_unavailable') from None
    return started + (at.replace(minute=CLOSE_MINUTE,second=0,microsecond=0)-at).total_seconds()


def range_idle():
    try:
        with urlopen('http://127.0.0.1:8931/health',timeout=0.5) as response:
            health = json.load(response)
    except (ValueError, OSError):
        raise YieldSlot('range_state_unavailable') from None
    if health.get('ok') is not True or health.get('homeLegacyPending') is not False:
        raise YieldSlot('legacy_range_busy')


@contextmanager
def priority_watch():
    """Interrupt this single-threaded Linux worker's blocked I/O when its slot closes."""
    def check(*_):
        deadline = admit()
        range_idle()
        remaining = deadline-time.monotonic()
        if remaining <= 0:
            raise YieldSlot('outside_window')
        signal.setitimer(signal.ITIMER_REAL, min(1,remaining))
    previous = signal.signal(signal.SIGALRM, check)
    try:
        check()
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def guard_transport(pool):
    # requests follows redirects and the native clients retry. Check at each actual send.
    send = pool.send
    def send_in_slot(*args, **kwargs):
        admit()
        return send(*args, **kwargs)
    pool.send = send_in_slot


@contextmanager
def order_slot():
    import fcntl
    admit()
    with (WEB/'collector.lock').open('rb') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise YieldSlot('collector_busy') from None
        yield


class Timings:
    def __init__(self):
        self.seconds = defaultdict(float)
        self.started = time.monotonic()
        self.failures = 0

    @contextmanager
    def timed(self, stage):
        start = time.monotonic()
        try:
            yield
        finally:
            self.seconds[stage] += time.monotonic() - start

    def log(self, event, **fields):
        if event == 'unavailable':
            self.failures += 1
        print(json.dumps(dict(event=event, **fields)), flush=True)


class Sources:
    def __init__(self, config, timing):
        for directory in ('/opt/fs-transaction-snapshot','/opt/sales-dashboard/collector','/opt/fs-order-session'):
            if directory not in sys.path:
                sys.path.append(directory)
        from collector import PROFILES, dimensions
        from summary_bridge import build
        from p2pah_auth import Session
        self.config, self.timing = config, timing
        self.session = Session()
        guard_transport(self.session.admin)
        guard_transport(self.session.order)
        self.profiles = {p[0]:p for p in PROFILES if p[0] in ('FC27', 'MMOEXP')}
        self.summary_readers = build(self.profiles, self.order_call, dimensions, WEB)

    def close(self):
        self.session.close()
        self.summary_readers.close()

    def order_call(self, container, script, requests, timeout):
        from order_http import OrderHTTP
        from range_primary_reader import collect
        admit()
        reader = OrderHTTP.from_order_session(self.session.order)
        with order_authorization():
            return collect(requests, reader)

    @priority_watch()
    def capture(self, period):
        from fc_dashboard import collect_shipping
        from fc_detail_reader import collect
        timing = self.timing
        enriching = False
        before = timing.seconds.copy()
        timing.log('input_started', period=period)

        def admin(path):
            admit()
            stage = 'attribution' if enriching else 'admin'
            # The native token rotation message includes the full attribution query.
            with timing.timed(stage), redirect_stdout(None):
                status, result = self.session.get_admin(path)
            return status, json.dumps(result).encode()

        class Shipping:
            order = self.session.order

            def get_order(inner, path, **params):
                admit()
                with timing.timed('native_summary'):
                    return self.session.get_order(path, **params)

        def shipping(span):
            nonlocal enriching
            with order_slot():
                since = time.monotonic()
                pending_page = 1
                pages = None
                def record(number,total,outcome):
                    elapsed = time.monotonic() - since
                    timing.seconds['order_pages'] += elapsed
                    timing.log('order_page', page=number, pages=total, outcome=outcome, seconds=round(elapsed,3))
                def page(number, total):
                    nonlocal since, pending_page, pages
                    record(number,total,'completed')
                    pending_page = None
                    admit()
                    pages = total
                    if number < total:
                        pending_page = number + 1
                    since = time.monotonic()
                try:
                    with order_authorization():
                        result = collect_shipping(Shipping(), span, progress=page)
                except (Exception, YieldSlot) as exc:
                    if pending_page is not None:
                        outcome = 'yielded' if isinstance(exc,YieldSlot) else 'denied' if isinstance(exc,PermissionError) else 'failed'
                        record(pending_page,pages,outcome)
                    raise
                enriching = True
                return result
        try:
            return collect(admin, {'period':period}, self.config, shipping_reader=shipping, include_current_backlog=False)
        finally:
            timing.log('input_timing', period=period, seconds={
                s:round(timing.seconds[s]-before.get(s,0),3)
                for s in ('admin','order_pages','native_summary','attribution')})

    @priority_watch()
    def summary(self, profile, dates, at):
        from live_summary import query
        params = {'mode':['summary'], 'profile':[profile], 'start':[dates[0]], 'end':[dates[1]], 'grain':['day']}
        q = query(params, self.profiles, at)
        sources = {}
        for name in ('Admin','Order'):
            admit()
            with self.timing.timed('admin' if name == 'Admin' else 'native_summary'):
                try:
                    source = self.summary_readers.readers[name](q)
                except BlockingIOError:
                    raise YieldSlot('collector_busy') from None
            if source.get('status') != 'available' or source.get('period') != q['period']:
                raise ValueError('home_summary_source_period')
            sources[name] = source
        return summary_projection(q, sources['Admin'], sources['Order'])


def summary_projection(q, admin, order):
    """Only aggregate fields used by the authenticated homepage; actor-scoped repeat data stays in its route."""
    def slim(src):
        result = {k:src.get(k) for k in ('status','period','normalisedScope','currency','capturedAt','sourceDataAsOf')}
        result['metrics'] = {k:src['metrics'][k] for k in ('orders','revenueUsd','profitMarginPct') if k in src['metrics']}
        return result
    a, o = slim(admin), slim(order)
    a['filters'] = {k:admin.get('filters',{}).get(k) for k in ('site','date','pay_status','game','order_status')}
    rows = admin.get('dimensions',{}).get('channels', [])
    # Keep channel count semantics, including the native empty-channel/zero-sales case.
    a['dimensions'] = {'channels':[{k:r.get(k) for k in ('code','name','orders','revenueUsd')} for r in rows]}
    return dict(status='available', scopeContractId=q['contractId'], query=q, generatedAt=a['capturedAt'],
                profile=dict(key=q['profile'], period=q['period'], supplement=a, primary=o),
                sources={n:{k:s.get(k) for k in ('status','capturedAt','sourceDataAsOf')} for n,s in
                         [('Admin',a),('Order',o)]})
