"""187 adapters for the homepage timer. All upstream work is serial."""
from collections import defaultdict
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys
import time

from home_snapshot import BJ

WEB = Path('/var/www/dashboard/fs-home/transactions')
PRICING_DB = Path('/var/lib/fc27-cloud/v3/control.sqlite3')
OPEN_MINUTE, CLOSE_MINUTE = 26, 50


class YieldSlot(BaseException):
    """Stop even inside a native reader's partial-coverage exception handler."""


def admit(at=None, ledger=PRICING_DB):
    at = at or datetime.now(BJ)
    if not OPEN_MINUTE <= at.minute < CLOSE_MINUTE:
        raise YieldSlot('outside_window')
    try:
        with closing(sqlite3.connect(ledger.as_uri()+'?mode=ro', uri=True, timeout=0)) as db:
            due = (at.astimezone(timezone.utc) + timedelta(minutes=3)).isoformat()
            active = db.execute("SELECT 1 FROM durable_jobs WHERE state='running' OR "
                                "(state='queued' AND due_at<=?) LIMIT 1", (due,)).fetchone()
            if active or db.execute('SELECT 1 FROM resource_leases LIMIT 1').fetchone():
                raise YieldSlot('pricing_occupied')
    except sqlite3.Error:
        raise YieldSlot('pricing_state_unavailable') from None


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
        self.profiles = {p[0]:p for p in PROFILES if p[0] in ('FC27', 'MMOEXP')}
        self.summary_readers = build(self.profiles, self.order_call, dimensions, WEB)

    def close(self):
        self.session.close()
        self.summary_readers.close()

    @staticmethod
    def order_call(container, script, requests, timeout):
        from order_http import OrderHTTP
        from range_primary_reader import collect
        admit()
        reader = OrderHTTP()
        reader.acquire_session()
        return collect(requests, reader)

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
            with timing.timed(stage):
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
                def page(number, total):
                    nonlocal since
                    elapsed = time.monotonic() - since
                    timing.seconds['order_pages'] += elapsed
                    timing.log('order_page', page=number, pages=total, seconds=round(elapsed,3))
                    admit()
                    since = time.monotonic()
                result = collect_shipping(Shipping(), span, progress=page)
                enriching = True
                return result
        try:
            return collect(admin, {'period':period}, self.config, shipping_reader=shipping, include_current_backlog=False)
        finally:
            timing.log('input_timing', period=period, seconds={
                s:round(timing.seconds[s]-before.get(s,0),3)
                for s in ('admin','order_pages','native_summary','attribution')})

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
