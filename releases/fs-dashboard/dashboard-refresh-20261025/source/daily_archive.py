"""Private, dated source replies; callers retain their existing authorization."""
from calendar import monthrange
from collections import OrderedDict
from contextlib import closing, nullcontext
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import gzip
import hashlib
import json
import math
import os
import re
import sqlite3
import tempfile
import zlib
from copy import deepcopy
from decimal import Decimal
from functools import lru_cache
from threading import Lock

ROOT = Path('/var/lib/fs-data-archive')
TZ = timezone(timedelta(hours=8))
FAMILIES = {'summary', 'native', 'marketing', 'paid-detail', 'native-statistics'}
LIMIT = 64 * 1024 * 1024
PAYLOAD_CACHE_ENTRIES = 512
PAYLOAD_CACHE_BYTES = 32 * 1024 * 1024
_payload_cache = OrderedDict()
_payload_cache_bytes = 0
_payload_lock = Lock()
_catalog_lock = Lock()
_initialized_catalogs = {}


@lru_cache(maxsize=512)
def query_digest(raw):
    return hashlib.sha256(raw).hexdigest()


def payload_identity(info):
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size


def load_payload(path, key, version):
    global _payload_cache_bytes
    identity = payload_identity(path.stat())
    if identity[-1] > LIMIT: return None
    cache_key = (path, key, version, identity)
    with _payload_lock:
        entry = _payload_cache.get(cache_key)
        if entry is not None:
            _payload_cache.move_to_end(cache_key)
            return entry[0]
    with gzip.open(path, 'rb') as stream:
        raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT or hashlib.sha256(raw).hexdigest() != version: return None
    result = json.loads(raw)
    if len(raw) <= PAYLOAD_CACHE_BYTES and payload_identity(path.stat()) == identity:
        with _payload_lock:
            previous = _payload_cache.pop(cache_key, None)
            if previous is not None: _payload_cache_bytes -= previous[1]
            _payload_cache[cache_key] = (result, len(raw))
            _payload_cache_bytes += len(raw)
            while len(_payload_cache) > PAYLOAD_CACHE_ENTRIES or _payload_cache_bytes > PAYLOAD_CACHE_BYTES:
                _, (_, size) = _payload_cache.popitem(last=False)
                _payload_cache_bytes -= size
    return result


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def cutoff(today=None, months=3):
    today = today or datetime.now(TZ).date()
    year, month = divmod(today.year * 12 + today.month - months - 1, 12)
    month += 1
    return date(year, month, min(today.day, monthrange(year, month)[1]))


def retention_cutoff(today=None):
    return cutoff(today, months=12)


def closed(query, today=None):
    today = today or datetime.now(TZ).date()
    try:
        lo, hi = (date.fromisoformat(query[k]) for k in ('start', 'end'))
        return lo <= hi < today and (hi-lo).days <= 365 and query.get('grain', 'day') == 'day'
    except (ValueError, KeyError, TypeError):
        return False


def full_period(query, period):
    # Only whole-day queries can be published to the daily archive.
    if query.get('grain', 'day') != 'day': return False
    return period == {'start': query['start'] + ' 00:00',
                      'end': (date.fromisoformat(query['end']) + timedelta(days=1)).isoformat() + ' 00:00'}


# The default MMOEXP summary deliberately has no explicit Admin site or profit basis.
# Its three source scopes are different parts of the same published contract.
ARCHIVE_ACTOR = 'wulv'
SCHEDULER_SCOPE = 'actor:' + hashlib.sha256(ARCHIVE_ACTOR.encode()).hexdigest()
SUMMARY_WRITER = 'service:nightly-summary'
WHOLE_SITE = dict(profile='MMOEXP', grain='day', contractId='admin-paid-order-labelled-supplement-v3-scope-repeat',
                  profit_source='order-shipping-v1', profit_site='main', profit_category='-1')


def whole_site_key(day, scope=SUMMARY_WRITER):
    return dict(WHOLE_SITE, start=day, end=day, authorization_scope=scope)


def whole_site_reader(selector):
    scope = selector.get('authorization_scope', '')
    return (isinstance(scope, str) and re.fullmatch(r'actor:[0-9a-f]{64}', scope) is not None
            and selector == whole_site_key(selector.get('start'), scope))


def capture_time(raw):
    if not isinstance(raw,str): raise ValueError('summary_capture_missing')
    stamp = datetime.fromisoformat(raw.replace('Z','+00:00'))
    if stamp.tzinfo is None:
        raise ValueError('summary_capture_timezone')
    return stamp.astimezone(timezone.utc)


def fresh_after_denial(value, observed):
    if not isinstance(value,dict) or value.get('origin')!='live-cache' or not complete_summary(value):
        return False
    try:
        return all(capture_time(value['sources'][name]['capturedAt'])>observed for name in ('Admin','Order','Shipping'))
    except (KeyError,TypeError,ValueError):
        return False


def required_metric(record, name, unit, *, empty=False):
    metric = (record.get('metrics') or {}).get(name) or {}
    value = metric.get('value')
    if metric.get('unit') == unit:
        if metric.get('status') == 'available' and type(value) in (int,float) and math.isfinite(value):
            return value
        if empty and metric.get('status') in ('not_applicable','not_provided') and value is None:
            return None
    raise ValueError('summary_metric_' + name)


def summary_projection(selector, value):
    """Accept only the three aggregate readers used by the unfiltered closed-day route."""
    from live_summary import key_of
    from admin_scope import repeat_metrics
    from business_shipping import filters as shipping_filters
    q, profile, sources = value['query'], value['profile'], value['sources']
    if (set(value)-{'schemaVersion','status','query','rangeId','profile','timezone','currency','origin',
                    'stale','sources','generatedAt','refreshSeconds','cachePolicy','clientCheckSeconds',
                    'expiresInSeconds','consistentPeriod','scopeContractId','archive','archiveWriteStatus','refreshing'}
            or set(profile)-{'key','name','period','cachePolicy','primary','supplement','shipping','metrics','dimensions'}):
        raise ValueError('unknown_summary_projection')
    if (set(q)-set(selector)-{'site','timezone','cacheSeconds','cachePolicy','period','refresh'}
            or q.get('site') != 'www.mmoexp.com' or q.get('cachePolicy') != 'historical'
            or q.get('cacheSeconds') != 604800):
        raise ValueError('summary_query_contract')
    if (summary_key(q) != selector or q.get('timezone') != 'Asia/Shanghai'
            or value.get('scopeContractId') != WHOLE_SITE['contractId'] or value.get('consistentPeriod') is not True
            or profile.get('key') != 'MMOEXP' or not full_period(selector,q['period'])
            or not complete_summary(value) or set(sources) != {'Admin','Order','Shipping'}):
        raise ValueError('summary_contract_or_window')
    admin, order, shipping = (profile[k] for k in ('supplement','primary','shipping'))
    scope = dict(site='all',game='all',country_code='all',period=q['period'])
    if (admin.get('requested_scope') != scope or admin.get('effective_scope') != scope
            or admin.get('normalisedScope') != 'all-websites' or admin.get('endpoint') != '/admin/order.Order/orderStaticsDetailByEs'
            or admin['filters'] != dict(order_status='',pay_status=1,game='',site='',country_code='',client='',
                                        date=[q['period']['start'],q['period']['end']],pay_type='',time_unit=1,cid='',discount_code='',product_type='')
            or order.get('normalisedScope') != 'all-websites' or order.get('endpoint') != '/stats/admin_order/index.html'
            or order['filters'] != dict(status='',gid='0',tid='',start_paytime=q['period']['start'],end_paytime=q['period']['end'])
            or shipping.get('sourceContract') != 'order-shipping-v1' or shipping.get('normalisedScope') != 'www.mmoexp.com'
            or shipping.get('endpoint') != '/stats/admin_index/delivery.html' or shipping['filters'] != shipping_filters(q)):
        raise ValueError('summary_source_scope')
    if ((admin.get('system'),admin.get('currency')) != ('admin.p2pah.cn','USD')
            or (order.get('system'),order.get('currency')) != ('order.p2pah.cn','USD')
            or (shipping.get('system'),shipping.get('currency')) != ('order.p2pah.cn','CNY')):
        raise ValueError('summary_source_units')
    orders=required_metric(admin,'orders','orders')
    if type(orders) is not int or orders<0 or required_metric(admin,'revenueUsd','USD')<0:
        raise ValueError('summary_admin_orders_or_revenue')
    required_metric(order,'profitMarginPct','percent',empty=type(order.get('orders')) is int and order['orders']==0)
    for name in ('profitCny','shippingCostCny','shippingSalesCny'):
        required_metric(shipping,name,'CNY')
    stamps = []
    for name, record in (('Admin',admin),('Order',order),('Shipping',shipping)):
        if (record.get('period') != q['period'] or record.get('status') != 'available'
                or sources[name]['capturedAt'] != record['capturedAt']):
            raise ValueError('summary_source_capture')
        stamps.append(capture_time(record['capturedAt']))
    end=datetime.fromisoformat(q['period']['end']).replace(tzinfo=TZ)
    if min(stamps)<end or max(stamps)>datetime.now(timezone.utc)+timedelta(seconds=30):
        raise ValueError('summary_capture_outside_window')
    if capture_time(value['generatedAt']) != stamps[0]:
        raise ValueError('summary_admin_capture')
    placeholder=repeat_metrics({}, {})['local_repeat_rate']
    local=admin.get('local_repeat_rate')
    if local is not None and (not isinstance(local,dict) or {k:v for k,v in local.items() if k!='reason'} != placeholder):
        raise ValueError('summary_reader_projection_present')
    clean = deepcopy(value)
    for field in ('archive','archiveWriteStatus','refreshing'):
        clean.pop(field,None)
    clean['query'] = dict(q,authorization_scope=SUMMARY_WRITER)
    clean['query'].pop('refresh',None)
    clean['rangeId'] = key_of(clean['query'])
    clean['origin'] = 'live-cache'
    clean['expiresInSeconds'] = q['cacheSeconds']
    # Always regenerate the empty native placeholder. The HTTP reader attaches its own value.
    clean['profile']['supplement']['local_repeat_rate'] = placeholder
    return tuple(stamps), clean


def bind_summary(value, selector):
    from live_summary import key_of
    value['query']['authorization_scope'] = selector['authorization_scope']
    value['rangeId'] = key_of(value['query'])
    return value


def newer_summary(stamps, value):
    prior = tuple(capture_time(value['sources'][name]['capturedAt']) for name in ('Admin','Order','Shipping'))
    return stamps != prior and all(new >= old for new,old in zip(stamps,prior))


class RangeSummary:
    """Use the authenticated range cache's own readers, admission, pools and in-flight entries."""
    def __init__(self, native):
        self.native = native
        self.denials = {}
        for name, reader in native.readers.items():
            native.readers[name] = self._observe(name, reader)

    def __getattr__(self, name):
        return getattr(self.native, name)

    def _observe(self, name, reader):
        def read_source(q):
            if not self._shared(q):
                return reader(q)
            started = self.clock()
            try:
                record = reader(q)
            except PermissionError:
                with self.lock:
                    self.denials.setdefault(q['start'], {})[name] = self.clock()
                try:
                    Archive().record_native_denial(q['start'])
                except (OSError, sqlite3.Error):
                    pass  # The in-memory denial still takes precedence over stored data.
                raise
            with self.lock:
                failures = self.denials.get(q['start'], {})
                if name in failures and started >= failures[name] and self._fresh_record(record, q):
                    del failures[name]
                    if not failures:
                        del self.denials[q['start']]
            return record
        return read_source

    @staticmethod
    def _shared(q):
        return (q.get('profile') == 'MMOEXP' and q.get('cachePolicy') == 'historical'
                and whole_site_reader(summary_key(q)))

    @staticmethod
    def _fresh_record(record, q):
        from live_summary import CAPTURE_MAX_AGE
        if record.get('status') != 'available' or record.get('period') != q['period']:
            return False
        age = (datetime.now(timezone.utc) - capture_time(record['capturedAt'])).total_seconds()
        return -30 <= age <= CAPTURE_MAX_AGE

    def get(self, q):
        if not self._shared(q):
            return self.native.get(q)
        from live_summary import key_of
        selector = summary_key(q)
        denied_at = Archive().native_denial(q['start'], q['authorization_scope'])
        forbidden = (403, {'status':'denied','error':'source_permission_denied'})
        with self.lock:
            failures = self.denials.get(q['start'], {})
            if any(self.clock()-stamp < 30 for stamp in failures.values()):
                return forbidden
            entry = self.entries.get(key_of(q), {})
            for name, stamp in failures.items():
                if name in entry and entry[name]['state'] != 'pending':
                    entry[name].update(state='denied', value=None, at=stamp)

        archived = None
        if not q.get('refresh') and not failures and denied_at is None:
            archived = read_shared_summary(selector, include_refresh=True)
            if archived is not None:
                if 'archive' in archived:
                    archived['origin'] = 'dated-archive'
                archived['query'] = deepcopy(q)
                try: age = (datetime.now(timezone.utc)-capture_time(archived['generatedAt'])).total_seconds()
                except (KeyError,ValueError,TypeError): age = float('inf')
                if 0 <= age < q['cacheSeconds']:
                    archived.update(expiresInSeconds=q['cacheSeconds']-age,refreshSeconds=q['cacheSeconds'],stale=False)
                    with self.lock:
                        return forbidden if self.denials.get(q['start']) else (200, archived)
        code, value = self.get_live(q)
        with self.lock:
            denied = bool(self.denials.get(q['start']))
        if denied or denied_at and not fresh_after_denial(value,denied_at):
            if code in (202,429):return code,value
            if any(s.get('status')=='pending' for s in value.get('sources',{}).values()):
                return 202, {'status':'pending','retryAfter':2}
            return forbidden
        if code == 200 and complete_summary(value):
            try:
                with self.admission(): save('summary',selector,value)
            except BlockingIOError:
                value['archive']={**(value.get('archive') or {}),'refreshDeferred':True,'reason':'maintenance_in_progress'}
        elif code != 200 and archived is not None and code != 403:
            archived.update(stale=True,refreshing=code in (202,429),expiresInSeconds=0,refreshSeconds=q['cacheSeconds'])
            archived['sources']['Admin'].update(status='pending' if code in (202,429) else 'unavailable')
            return 200, archived
        return code, value


class Archive:
    def __init__(self, root=None, today=None):
        self.root, self.today = Path(ROOT if root is None else root), today or (lambda: datetime.now(TZ).date())

    def safe(self, create=False):
        if any(p.is_symlink() for p in (self.root, *self.root.parents)):
            raise ValueError('archive_symlink')
        if create: self.root.mkdir(parents=True, mode=0o700, exist_ok=True)
        if self.root.exists() and os.name == 'posix':
            info = self.root.stat()
            if info.st_uid != os.geteuid() or info.st_mode & 0o077:
                raise ValueError('archive_permissions')

    def identity(self, family, query):
        if family not in FAMILIES or not isinstance(query, dict): raise ValueError('archive_family')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,40}', query.get('profile', '')): raise ValueError('archive_profile')
        raw = encoded({'family': family, 'query': query, 'contract': 1})
        if len(raw) > 65536: raise ValueError('archive_query_size')
        return query_digest(raw)

    def retention_basis(self):
        self.safe()
        return 'business_date'

    def database(self, create=False):
        self.safe(create)
        path = self.root / 'catalog.sqlite3'
        if path.is_symlink(): raise ValueError('archive_catalog_symlink')
        if not create:
            if not path.exists(): return None
            db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=3)
        else:
            path = path.resolve()
            with _catalog_lock:
                if not path.exists(): _initialized_catalogs.pop(path, None)
                db = sqlite3.connect(str(path), timeout=3)
                try:
                    info = path.stat()
                    identity = (info.st_dev, info.st_ino)
                    if _initialized_catalogs.get(path) != identity:
                        os.chmod(path, 0o600)
                        db.executescript('''CREATE TABLE IF NOT EXISTS versions(
                            version TEXT PRIMARY KEY, key TEXT NOT NULL, family TEXT NOT NULL, profile TEXT NOT NULL,
                            start TEXT NOT NULL, end TEXT NOT NULL, saved TEXT NOT NULL, path TEXT NOT NULL UNIQUE, bytes INTEGER NOT NULL, source_at TEXT NOT NULL);
                            CREATE INDEX IF NOT EXISTS dated ON versions(family,profile,start,end);
                            CREATE TABLE IF NOT EXISTS latest(key TEXT PRIMARY KEY, version TEXT NOT NULL);
                            CREATE TABLE IF NOT EXISTS references_index(family TEXT,profile TEXT,start TEXT,end TEXT,path TEXT PRIMARY KEY,
                                sha256 TEXT,bytes INTEGER,complete INTEGER);''')
                        _initialized_catalogs[path] = identity
                except BaseException:
                    db.close()
                    raise
        db.row_factory = sqlite3.Row
        return db

    def put(self, family, query, value, source_at=None):
        if family == 'summary' and query.get('authorization_scope') == SUMMARY_WRITER:
            raise ValueError('dedicated_summary_writer_required')
        return self._put(family, query, value, source_at)

    def _put(self, family, query, value, source_at=None, transaction=None):
        key = self.identity(family, query)
        if not closed(query, self.today()): return None
        if self.retention_basis()=='business_date' and date.fromisoformat(query['start'])<retention_cutoff(self.today()):return None
        saved = datetime.now(timezone.utc).isoformat()
        source_at = source_at or value.get('generatedAt') or value.get('captured_at') or saved
        source_at = datetime.fromisoformat(source_at.replace('Z', '+00:00')).astimezone(timezone.utc).isoformat()
        value = {k:v for k,v in value.items() if k not in ('archive','archiveWriteStatus')}
        raw = encoded({'family': family, 'query': query, 'sourceAt': source_at, 'value': value})
        if len(raw) > LIMIT: raise ValueError('archive_body_size')
        version = hashlib.sha256(raw).hexdigest()
        relative = Path(family) / query['profile'] / (query['start'] + '_' + query['end']) / (version + '.json.gz')
        self.safe(True)
        path = self.root / relative
        if any(p.is_symlink() for p in (path, *path.parents)): raise ValueError('archive_object_symlink')
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        packed = gzip.compress(raw, compresslevel=6, mtime=0)
        fd, temp = tempfile.mkstemp(prefix='.archive-', dir=path.parent)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(packed); stream.flush(); os.fsync(stream.fileno())
            os.replace(temp, path)
        finally:
            if os.path.exists(temp): os.unlink(temp)
        with (nullcontext(transaction) if transaction is not None else closing(self.database(True))) as db, (nullcontext() if transaction is not None else db):
            db.execute('INSERT OR IGNORE INTO versions VALUES(?,?,?,?,?,?,?,?,?,?)',
                       (version, key, family, query['profile'], query['start'], query['end'], saved, str(relative), len(packed), source_at))
            previous = db.execute('SELECT source_at FROM versions WHERE version=(SELECT version FROM latest WHERE key=?)', (key,)).fetchone()
            if previous is None or previous['source_at'] <= source_at:
                db.execute('INSERT OR REPLACE INTO latest VALUES(?,?)', (key, version))
        return version

    def _native_denial(self, db, day, scope=None):
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='summary_native_denials'").fetchone():
            row=db.execute('SELECT max(observed) FROM summary_native_denials WHERE day=? AND scope IN (?,?)',(day,'upstream',scope)).fetchone()
            if row[0]: return capture_time(row[0])
        return None

    def native_denial(self, day,scope=None):
        db=self.database()
        if db is None:return None
        with closing(db):return self._native_denial(db,day,scope)

    def record_native_denial(self, day, *, scope='upstream', observed=None):
        if not closed(whole_site_key(day),self.today()):return
        with closing(self.database(True)) as db,db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS summary_native_denials(day TEXT,scope TEXT,observed TEXT NOT NULL,PRIMARY KEY(day,scope))')
            stamp=(observed or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat()
            db.execute('INSERT OR IGNORE INTO summary_native_denials VALUES(?,?,?)',(day,scope,stamp))
            db.execute('UPDATE summary_native_denials SET observed=? WHERE day=? AND scope=? AND observed<?',(stamp,day,scope,stamp))
            if self._has_refresh_table(db):
                db.execute('DELETE FROM summary_refresh WHERE day=?',(day,))

    @staticmethod
    def _has_refresh_table(db):
        return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='summary_refresh'").fetchone() is not None

    def _pending_refresh(self, db, day):
        if not self._has_refresh_table(db):return None
        row=db.execute('SELECT digest,body FROM summary_refresh WHERE day=? AND conflict IS NULL',(day,)).fetchone()
        if not row or hashlib.sha256(row['body']).hexdigest()!=row['digest']:return None
        try:return summary_projection(whole_site_key(day),json.loads(row['body']))
        except (ValueError,TypeError,KeyError,AttributeError):return None

    def stage_refresh(self, selector, value):
        """Hand off a verified native correction. HTTP cannot update archive versions or pointers."""
        day=selector['start']
        canonical=whole_site_key(day)
        current=self.get('summary',canonical)
        if current is None or value.get('origin')!='live-cache':return
        try:
            stamps,clean=summary_projection(selector,value)
        except (ValueError,TypeError,KeyError,AttributeError):
            return
        if not newer_summary(stamps,current):return
        body=encoded(clean)
        if len(body)>LIMIT:return
        digest=hashlib.sha256(body).hexdigest()
        with closing(self.database(True)) as db,db:
            db.execute('BEGIN IMMEDIATE')
            if self._native_denial(db,day,selector['authorization_scope']) or self._native_denial(db,day,SCHEDULER_SCOPE):return
            db.execute('CREATE TABLE IF NOT EXISTS summary_refresh(day TEXT PRIMARY KEY,digest TEXT NOT NULL,body BLOB NOT NULL,conflict TEXT)')
            row=db.execute('SELECT conflict,digest FROM summary_refresh WHERE day=?',(day,)).fetchone()
            if row:
                if row['conflict']:
                    prior=tuple(map(capture_time,json.loads(row['conflict'])))
                else:
                    pending=self._pending_refresh(db,day)
                    prior=pending[0] if pending else ()
                if prior:
                    pairs=list(zip(stamps,prior))
                    if all(a<=b for a,b in pairs) and (stamps!=prior or digest==row['digest'] or row['conflict']):return
                    if stamps==prior or any(a<b for a,b in pairs):
                        # Neither capture proves a unique latest correction. Wait for a newer native result.
                        maxima=json.dumps([max(a,b).isoformat() for a,b in pairs])
                        db.execute('UPDATE summary_refresh SET conflict=? WHERE day=?',(maxima,day))
                        return
            db.execute('INSERT OR REPLACE INTO summary_refresh VALUES(?,?,?,NULL)',(day,digest,body))

    def refreshed_summary(self, selector, current):
        day=selector['start']
        db=self.database()
        if db is None:return None
        with closing(db):
            db.execute('BEGIN')
            if self._native_denial(db,day,selector['authorization_scope']):return None
            # Publishing consumes the handoff and advances latest in one transaction.
            # If it committed after the gzip read, compare against that new pointer.
            canonical_key=self.identity('summary',whole_site_key(day))
            row=db.execute('SELECT version FROM latest WHERE key=?',(canonical_key,)).fetchone()
            if row and row['version']!=current['archive']['version']:
                current=self.get_summary(selector)
                if current is None:return None
            pending=self._pending_refresh(db,day)
        if pending:
            stamps,refresh=pending
            if newer_summary(stamps,current): return bind_summary(refresh,selector)
        return current

    def publish_refreshes(self, deadline, denied_days):
        """Only the scheduled writer drains the single pending capture per day, without a source call."""
        import time
        db=self.database()
        if db is None:return
        with closing(db):
            if not self._has_refresh_table(db):return
            days=[r[0] for r in db.execute('SELECT day FROM summary_refresh ORDER BY day')]
        failure=None
        for day in days:
            if time.monotonic()>=deadline:break
            if day in denied_days:continue
            try:self._publish_refresh(day)
            except (OSError,sqlite3.Error,ValueError) as error:
                failure=error
        if failure:raise failure

    def _publish_refresh(self, day):
        with closing(self.database(True)) as db,db:
            db.execute('BEGIN IMMEDIATE')
            if day<retention_cutoff(self.today()).isoformat():
                db.execute('DELETE FROM summary_refresh WHERE day=?',(day,))
                return
            pending=self._pending_refresh(db,day)
            if not pending or self._native_denial(db,day,SCHEDULER_SCOPE):return
            canonical=whole_site_key(day)
            current=self.get('summary',canonical)
            if current is None:return
            stamps,clean=pending
            if newer_summary(stamps,current):
                _,previous=self._publish_summary(db,canonical,stamps,clean)
                if previous:self._queue_summary_cleanup(db,day,previous)
            elif any(stamp>capture_time(current['sources'][name]['capturedAt'])
                     for stamp,name in zip(stamps,('Admin','Order','Shipping'))):return
            db.execute('DELETE FROM summary_refresh WHERE day=?',(day,))
        self._finish_summary_cleanup(day)

    def publish_summary(self, selector, value):
        if (not whole_site_reader(selector) or selector['authorization_scope']!=SCHEDULER_SCOPE
                or not closed(selector,self.today()) or selector['start'] < retention_cutoff(self.today()).isoformat()):
            raise ValueError('whole_site_closed_day_required')
        # An observed denial is not eligible for publication.
        stamps, clean = summary_projection(selector,value)
        canonical = whole_site_key(selector['start'])
        with closing(self.database(True)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            denial=self._native_denial(db,selector['start'],SCHEDULER_SCOPE)
            if denial:
                if not fresh_after_denial(value,denial):raise ValueError('native_summary_recovery_required')
                db.execute('DELETE FROM summary_native_denials WHERE day=?',(selector['start'],))
            pointer=db.execute('SELECT version FROM latest WHERE key=?',(self.identity('summary',canonical),)).fetchone()
            if pointer is None and db.execute("SELECT 1 FROM versions WHERE family='summary' AND profile='MMOEXP' AND start=? AND end=?",
                                              (selector['start'],selector['end'])).fetchone():
                plan=self.reconcile_summary(selector['start'],_transaction=db)
                if any(item.get('reason')=='invalid_current_pointer' and item.get('key')==self.identity('summary',selector)
                       for item in plan['blocked']):
                    raise ValueError('summary_legacy_head_unconfirmed')
                if plan['verified'] or plan['blocked']:
                    # Existing actor data stays in its original layout until the explicit day cutover.
                    return self._put('summary',selector,bind_summary(clean,selector),transaction=db)
            version,previous=self._publish_summary(db,canonical,stamps,clean,native=value.get('origin')=='live-cache')
            # Preserve this authenticated scheduler's exact-day coverage for existing range derivation.
            db.execute('INSERT OR REPLACE INTO latest VALUES(?,?)',(self.identity('summary',selector),version))
            if previous:
                self._queue_summary_cleanup(db,selector['start'],previous)
        self._finish_summary_cleanup(selector['start'])
        return version

    def _publish_summary(self, db, canonical, stamps, clean, *, native=False):
        key = self.identity('summary',canonical)
        current = db.execute('SELECT v.* FROM latest l LEFT JOIN versions v ON v.version=l.version WHERE l.key=?',(key,)).fetchone()
        if current is not None and current['version'] is None: raise ValueError('current_summary_pointer_missing')
        previous=None
        if current is not None:
            payload = self._object(current)
            if payload is None:
                if not native or min(stamps) <= max(capture_time(current[k]) for k in ('saved','source_at')):
                    raise ValueError('current_summary_unreadable')
            else:
                if payload['query']!=canonical or payload['family']!='summary':raise ValueError('archive_identity')
                prior, prior_value = summary_projection(canonical,payload['value'])
                if stamps == prior and clean != prior_value:
                    raise ValueError('summary_equal_capture_conflict')
                if all(a <= b for a,b in zip(stamps,prior)):
                    return current['version'], None
                if any(a < b for a,b in zip(stamps,prior)):
                    raise ValueError('summary_source_time_conflict')
                previous=current['version']
        version = self._put('summary',canonical,clean,transaction=db)
        if current is not None:
            db.execute('UPDATE latest SET version=? WHERE version=?',(version,current['version']))
        return version, previous

    def reconcile_summary(self, day, *, publish=False, clean=None, _transaction=None):
        """One closed day. Preview is read-only; deletion requires its published version."""
        canonical = whole_site_key(day)
        if not closed(canonical,self.today()) or date.fromisoformat(day).isoformat()!=day or day < retention_cutoff(self.today()).isoformat():
            raise ValueError('summary_day_outside_retention')
        if clean is not None and (publish or not re.fullmatch('[a-f0-9]{64}',clean)):
            raise ValueError('invalid_summary_cleanup_version')
        report = dict(day=day,candidate=None,canonical=None,verified=[],cleanable=[],blocked=[])
        db = _transaction or self.database(create=publish or clean is not None)
        if db is None: return report
        with (nullcontext() if _transaction else closing(db)), (nullcontext() if _transaction else db):
            if _transaction is None:db.execute('BEGIN IMMEDIATE' if publish or clean is not None else 'BEGIN')
            if self._native_denial(db,day):
                report['blocked'].append(dict(reason='native_permission_denied'))
                return report
            rows = db.execute("""SELECT v.*, EXISTS(SELECT 1 FROM latest WHERE key=v.key AND version=v.version) active
                                 FROM versions v WHERE family='summary' AND profile='MMOEXP' AND start=? AND end=?""",
                              (day,day)).fetchall()
            candidates, covered, readers = [], [], {}
            uncertain, excluded, revisions = [], set(), {}
            canonical_key = self.identity('summary',canonical)
            for row in rows:
                try:
                    data = self._object(row)
                    if data is None: raise ValueError('corrupt_object')
                    selector = data['query']
                    if selector != canonical and not whole_site_reader(selector):
                        excluded.add(row['key'])
                        continue
                    if selector['start'] != day or data['family'] != 'summary': raise ValueError('archive_identity')
                    stamps, value = summary_projection(selector,data['value'])
                    if capture_time(row['source_at']) != stamps[0] or capture_time(data['sourceAt']) != stamps[0]:
                        raise ValueError('summary_capture_mismatch')
                    if row['path'] != str(Path('summary')/'MMOEXP'/(day+'_'+day)/(row['version']+'.json.gz')):
                        raise ValueError('summary_path_mismatch')
                except (ValueError,TypeError,KeyError,AttributeError,OSError) as error:
                    if row['active']:
                        uncertain.append(dict(key=row['key'],version=row['version'],reason=str(error)))
                    continue
                if selector != canonical: readers[row['key']] = selector
                digest=hashlib.sha256(encoded(value)).digest()
                if revisions.setdefault(stamps,digest)!=digest:
                    report['blocked'].append(dict(version=row['version'],reason='same_capture_different_content'))
                if row['active']:
                    candidates.append((stamps,row['key']==canonical_key,row['version'],value))
                    if row['key']==canonical_key: report['canonical']=row['version']
                covered.append((stamps,row))
                report['verified'].append(dict(version=row['version'],key=row['key'],bytes=row['bytes'],
                                               sourceAt=row['source_at'],originalHead=bool(row['active'])))
            report['blocked'].extend(issue for issue in uncertain if issue['key'] not in excluded)
            for key in (*readers,canonical_key):
                pointer=db.execute('SELECT l.version,v.key FROM latest l LEFT JOIN versions v ON l.version=v.version WHERE l.key=?',(key,)).fetchone()
                if pointer and pointer['key'] not in (key,canonical_key):
                    report['blocked'].append(dict(key=key,reason='invalid_current_pointer'))
            if not candidates or report['blocked']: return report
            # A later Admin capture may include an older Order or Shipping capture.
            # Same-time revisions must agree after removing reader/cache metadata.
            winner=max(candidates,key=lambda item:(item[0],item[1],item[2]))
            times,is_canonical,version,value=winner
            if any(any(a>b for a,b in zip(stamps,times)) for stamps,_ in covered) or any(
                    stamps==times and candidate!=value for stamps,_,_,candidate in candidates):
                report['blocked'].append(dict(reason='incomparable_summary_captures'))
                return report
            report['candidate']=version
            if publish:
                report['canonical'],_=self._publish_summary(db,canonical,times,value)
                for key in readers:
                    # Do not resurrect a removed/absent original pointer.
                    db.execute('UPDATE latest SET version=? WHERE key=?',(report['canonical'],key))
                return report
            if not is_canonical: return report
            for key,reader in readers.items():
                pointer = db.execute('SELECT version FROM latest WHERE key=?',(key,)).fetchone()
                if not pointer or pointer['version']!=version:
                    report['blocked'].append(dict(key=key,reason='reader_pointer_unconfirmed'))
                    return report
                rebound=self.get('summary',reader)
                if not rebound or rebound['archive']['version']!=version or summary_key(rebound['query'])!=reader:
                    report['blocked'].append(dict(key=key,reason='reader_replay_unconfirmed'))
                    return report
            report['cleanable']=[row['version'] for _,row in covered if row['version']!=version]
            if clean is not None:
                if clean!=version: raise ValueError('summary_preview_changed')
                self._retire_summaries(db,day,report['cleanable'])
        if clean is not None: self._finish_summary_cleanup(day)
        return report

    def _queue_summary_cleanup(self,db,day,version):
        db.execute("""CREATE TABLE IF NOT EXISTS summary_cleanup(
            version TEXT PRIMARY KEY, day TEXT NOT NULL, removed INTEGER NOT NULL DEFAULT 0)""")
        db.execute('INSERT OR IGNORE INTO summary_cleanup(version,day) VALUES(?,?)',(version,day))

    def _retire_summaries(self,db,day,versions):
        for version in versions:
            if db.execute('SELECT 1 FROM latest WHERE version=?',(version,)).fetchone():
                raise ValueError('summary_still_referenced')
            self._queue_summary_cleanup(db,day,version)
            db.execute('DELETE FROM versions WHERE version=?',(version,))

    def _finish_summary_cleanup(self,day):
        with closing(self.database(True)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='summary_cleanup'").fetchone():
                return
            pending=db.execute('SELECT version FROM summary_cleanup WHERE day=? AND removed=0',(day,)).fetchall()
            if not pending or self._native_denial(db,day,SCHEDULER_SCOPE):return
            current=self.get('summary',whole_site_key(day))
            replay=self.get_summary(whole_site_key(day,SCHEDULER_SCOPE))
            if not current or not replay or replay['archive']['version']!=current['archive']['version']:return
            for row in pending:
                version=row['version']
                if db.execute('SELECT 1 FROM latest WHERE version=?',(version,)).fetchone():
                    continue
                row=db.execute('SELECT key FROM versions WHERE version=?',(version,)).fetchone()
                if row and row['key']!=self.identity('summary',whole_site_key(day)):
                    raise ValueError('summary_cleanup_republished')
                db.execute('DELETE FROM versions WHERE version=?',(version,))
                path=self.root/'summary'/'MMOEXP'/(day+'_'+day)/(version+'.json.gz')
                if not re.fullmatch('[a-f0-9]{64}',version) or any(p.is_symlink() for p in (path,*path.parents)):
                    raise ValueError('archive_cleanup_boundary')
                path.unlink(missing_ok=True)
                db.execute('UPDATE summary_cleanup SET removed=1 WHERE version=?',(version,))

    def prepare_summary(self,selector):
        """Only the scheduler may bind its exact key to an explicitly published day."""
        if not whole_site_reader(selector) or selector['authorization_scope']!=SCHEDULER_SCOPE:
            raise ValueError('scheduler_selector_required')
        canonical=self.identity('summary',whole_site_key(selector['start']))
        actor_key=self.identity('summary',selector)
        db=self.database()
        if db is None:return None
        with closing(db):
            row=db.execute('SELECT version FROM latest WHERE key=?',(canonical,)).fetchone()
            linked=db.execute('SELECT version FROM latest WHERE key=?',(actor_key,)).fetchone()
            queued=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='summary_cleanup'").fetchone()
            pending=queued and db.execute('SELECT 1 FROM summary_cleanup WHERE day=? AND removed=0',(selector['start'],)).fetchone()
        if row and not linked and self.get_summary(selector) is not None:
            with closing(self.database(True)) as db, db:
                db.execute('BEGIN IMMEDIATE')
                db.execute('INSERT OR IGNORE INTO latest SELECT ?,version FROM latest WHERE key=?',(actor_key,canonical))
        if pending:self._finish_summary_cleanup(selector['start'])
        return self.get_summary(selector)

    def get_summary(self, selector):
        return self.get('summary', selector, prefer_shared=True)

    def get(self, family, query, *, prefer_shared=False):
        key = self.identity(family, query)
        if not closed(query, self.today()): return None
        basis=self.retention_basis()
        if basis=='business_date' and date.fromisoformat(query['start'])<retention_cutoff(self.today()):return None
        db = self.database()
        if db is None: return None
        keys = [key]
        target = family == 'summary' and whole_site_reader(query)
        if prefer_shared and target: keys.insert(0,self.identity('summary',whole_site_key(query['start'])))
        def pointer():
            for lookup in keys:
                found=db.execute('SELECT v.* FROM latest l LEFT JOIN versions v ON l.version=v.version WHERE l.key=?',(lookup,)).fetchone()
                if found is not None: return found
        with closing(db):
            if target and self._native_denial(db,query['start'],query['authorization_scope']):return None
            row=pointer()
            if row is None or row['version'] is None: return None
            result=self._object(row)
            if result is None and target:
                # A committed correction can retire the old gzip between lookup and open.
                db.execute('BEGIN')
                current=pointer()
                if current is not None and current['version'] and current['version']!=row['version']:
                    row=current
                    result=self._object(row)
        if result is None: return None
        shared = family == 'summary' and whole_site_reader(query) and result['query'] == whole_site_key(query['start'])
        if result['family'] != family or not shared and result['query'] != query: raise ValueError('archive_identity')
        value = deepcopy(result['value'])
        if shared:
            bind_summary(value,query)
        value['archive'] = {'version': row['version'], 'savedAt': row['saved'], 'start': row['start'], 'end': row['end'],
                            'sourceCapturedAt': row['source_at'], 'read': 'exact_complete_archive', 'sourceTimesUnchanged': True, 'retentionMonths': 12}
        return value

    def _object(self, row):
        path = self.root / row['path']
        if not path.resolve().is_relative_to(self.root.resolve()) or any(p.is_symlink() for p in (path, *path.parents)):
            raise ValueError('archive_object_boundary')
        try:
            result = load_payload(path, row['key'], row['version'])
        except (OSError, ValueError, EOFError, zlib.error): return None
        if result is None: return None
        if self.identity(result['family'],result['query']) != row['key']: raise ValueError('archive_identity')
        return result

    def catalog(self):
        db = self.database()
        if db is None: return []
        with closing(db):
            return [dict(r) for r in db.execute('''SELECT family,profile,complete,min(start) firstDay,max(end) lastDay,count(*) ranges,sum(bytes) bytes
                FROM (SELECT family,profile,start,end,bytes,1 complete FROM versions WHERE version IN(SELECT version FROM latest)
                UNION ALL SELECT family,profile,start,end,bytes,complete FROM references_index)
                GROUP BY family,profile,complete''')]

    def reference(self, family, profile, start, end, path, complete):
        roots = (Path('/var/lib/fs-channel-effects'),Path('/var/lib/fc27-es-exports'))
        path = Path(path)
        if not any(path.resolve().is_relative_to(root) for root in roots) or any(p.is_symlink() for p in (path,*path.parents)):
            raise ValueError('archive_reference_boundary')
        date.fromisoformat(start); date.fromisoformat(end)
        with closing(self.database(True)) as db, db:
            db.execute('INSERT OR REPLACE INTO references_index VALUES(?,?,?,?,?,?,?,?)',
                (family,profile,start,end,str(path),hashlib.sha256(path.read_bytes()).hexdigest(),path.stat().st_size,int(complete)))

    def prune(self, dry_run=True):
        basis=self.retention_basis()
        db = self.database()
        if db is None: return {'objects': 0, 'bytes': 0, 'dryRun': dry_run}
        threshold=retention_cutoff(self.today()).isoformat()
        with closing(db): rows = db.execute('SELECT * FROM versions WHERE start<?', (threshold,)).fetchall()
        total = sum(row['bytes'] for row in rows)
        if not dry_run:
            with closing(self.database(True)) as db, db:
                for row in rows:
                    path = self.root / row['path']
                    if not path.resolve().is_relative_to(self.root.resolve()) or any(p.is_symlink() for p in (path, *path.parents)):
                        raise ValueError('archive_cleanup_boundary')
                    if path.name != row['version'] + '.json.gz': raise ValueError('archive_cleanup_identity')
                    db.execute('DELETE FROM latest WHERE version=?', (row['version'],))
                    db.execute('DELETE FROM versions WHERE version=?', (row['version'],))
                    path.unlink(missing_ok=True)
        result={'objects': len(rows), 'bytes': total, 'dryRun': dry_run, 'cutoff': retention_cutoff(self.today()).isoformat(),'basis':basis}
        if not dry_run:
            receipts=self.root/'cleanup-receipts';receipts.mkdir(mode=0o700,exist_ok=True)
            path=receipts/(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
            fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'wb') as out:
                out.write(encoded(dict(result,versions=[r['version'] for r in rows])));out.flush();os.fsync(out.fileno())
        return result


def summary_key(query):
    return {k: query[k] for k in ('profile', 'start', 'end', 'grain', 'contractId', 'rs_site', 'rs_server', 'rs_category', 'rs_profit_source', 'profit_site', 'profit_category', 'profit_source','profit_basis','admin_site','country_code','admin_only','authorization_scope','channel','customer_type','payment','device','platform','product','unsupported_filters') if k in query}


def native_key(query, definition=None):
    result = {k: query[k] for k in ('profile', 'start', 'end', 'grain', 'analysis') if k in query}
    result['contract'] = 'native-closed-v2'
    if definition is not None and len(definition)>4 and definition[4]=='rpg' and not query.get('analysis'):
        if 'period' in query and query.get('adminCohort')!='paid-all-status-v2':raise ValueError('native_paid_cohort_unverified')
        result['adminCohort']='paid-all-status-v2'
    if definition is not None: result['profileDefinition'] = hashlib.sha256(encoded(definition)).hexdigest()
    return result


def complete_summary(value):
    if value.get('query',{}).get('admin_only'):
        return (value.get('status')=='available' and value.get('stale') is False
                and value.get('profile',{}).get('supplement',{}).get('status')=='available'
                and value.get('sources',{}).get('Admin',{}).get('status')=='available'
                and full_period(value['query'],value['profile']['period']))
    if value.get('query',{}).get('profit_basis')=='actual':
        q=value['query'];required={'Admin'} if q['profile']=='RS' else {'Admin','Order'}
        sources=value.get('sources',{})
        return (value.get('status')=='available' and value.get('stale') is False
                and value.get('profile',{}).get('supplement',{}).get('status')=='available'
                and required <= set(sources)
                and all(sources[n].get('status')=='available' and sources[n].get('stale') is False for n in required)
                and all(s.get('status')=='not_requested' for n,s in sources.items() if n not in required)
                and full_period(q,value['profile']['period']))
    return (value.get('status') == 'available' and value.get('stale') is False
            and all(value.get('profile', {}).get(k, {}).get('status') == 'available' for k in ('primary', 'supplement'))
            and bool(value.get('sources')) and all(s.get('status') == 'available' and s.get('stale') is False for s in value['sources'].values())
            and full_period(value['query'], value['profile']['period']))


def complete_native(value):
    if value.get('status') != 'available' or not full_period(value['query'], value['query']['period']): return False
    if value['query'].get('analysis'):
        extension = value.get('fc27ProductRankings') or value.get('fc27Analytics') or {}
        return extension.get('status') in ('available', 'empty') and extension.get('coverage', {}).get('complete') is True
    if value.get('scopeContractId') != 'all-websites-order-primary-admin-supplement-v1': return False
    # Retain old completed-only evidence without seeding it under a current paid-cohort key.
    if str(value.get('profile',{}).get('supplement',{}).get('filters',{}).get('order_status',''))=='101':return False
    if value['query'].get('adminCohort')=='paid-all-status-v2':
        filters=value.get('profile',{}).get('supplement',{}).get('filters',{})
        if filters.get('order_status')!='' or str(filters.get('pay_status'))!='1':return False
    return all(value.get('profile', {}).get(k, {}).get('status') == 'available' for k in ('primary', 'supplement'))


def derive_summary(query):
    """Only same-contract additive facts; unique customers and native rates stay unknown."""
    if query.get('admin_only'):return None # No additive fallback with unmatched Order scope.
    if not closed(query): return None
    lo, hi = (date.fromisoformat(query[k]) for k in ('start','end'))
    values = []
    for i in range((hi-lo).days+1):
        day = (lo+timedelta(days=i)).isoformat()
        day_key = dict(query,start=day,end=day)
        value = read_shared_summary(day_key) if whole_site_reader(day_key) else read('summary',day_key)
        if value is None or not complete_summary(value): return None
        values.append(value)
    if len(values) < 2: return None
    result = deepcopy(values[-1])
    result['profile'].pop('shipping',None)
    if 'Shipping' in result.get('sources',{}):result['sources']['Shipping'].update(status='not_derived',stale=True)
    result['query'] = dict(query,period={'start':query['start']+' 00:00','end':(hi+timedelta(days=1)).isoformat()+' 00:00'})
    result['profile']['period'] = result['query']['period']
    sums = {'orders','revenueUsd','pureSalesUsd','deductedAmountUsd','refundAmountUsd','refundOrders','newCustomerRevenueUsd','receiptsCny','goodsPaymentCny'}
    total = lambda numbers: float(sum((Decimal(str(n)) for n in numbers),Decimal(0))) if all(isinstance(n,(float,int)) and not isinstance(n,bool) for n in numbers) else None
    scalar = lambda source,key: source.get(key,source.get('metrics',{}).get(key,{}).get('value'))
    for name in ('primary','supplement'):
        if name=='primary' and query.get('profit_basis')=='actual' and query['profile']=='RS':
            result['profile']['primary']['period']=result['query']['period'];continue
        sources = [v['profile'][name] for v in values]
        first = sources[0]
        if any(any(s.get(k)!=first.get(k) for k in ('system','currency','normalisedScope','endpoint')) for s in sources):return None
        source = result['profile'][name]
        source.update(period=result['query']['period'],capturedAt=min(s['capturedAt'] for s in sources),sourceDataAsOf=None)
        for key in ('orders','revenueUsd'):source[key]=total([scalar(s,key) for s in sources])
        source['newCustomers']=None
        # Do not carry a single day's new D1 native/local percentage into a period sum.
        for field in ('admin_repeat_rate_raw','native_repeat_rate','local_repeat_rate','requested_scope','effective_scope','coverage','actual_cutoff'):
            source.pop(field,None)
        source['reconciliation_status']='not_aligned'
        source['dimensions']={'period':source['period'],'source':'daily-archive-derived'}
        source['charts'],source['rows'],source['nativeSeries']=[],[],[]
        for key,metric in source.get('metrics',{}).items():
            numbers=[s.get('metrics',{}).get(key,{}).get('value') for s in sources]
            derived=total(numbers) if key in sums else None
            if key in ('minOrderAmountUsd','maxOrderAmountUsd'):
                numbers=[n for n,s in zip(numbers,sources) if scalar(s,'orders') and isinstance(n,(int,float))]
                if numbers:derived=(min if key.startswith('min') else max)(numbers)
            metric.update(value=derived,status='available' if derived is not None else 'not_derived',raw=None,
                          definition='同口径完整日归档合计/边界；不可加和人数与原生百分比待整段读取',derived=True)
        result['sources'][('Order' if name=='primary' else 'Admin')].update(capturedAt=source['capturedAt'],stale=True)
    result['profile']['metrics']=deepcopy(result['profile']['primary'].get('metrics',{}))
    for key in ('orders','revenueUsd'):
        result['profile']['metrics'][key]={'value':result['profile']['primary'][key],'source':'primary','derived':True}
    result.update(status='stale',stale=True,origin='daily-archive-derived',generatedAt=min(v['generatedAt'] for v in values))
    result['archive']={'read':'derived_daily_financials','start':query['start'],'end':query['end'],
                       'versions':[v['archive']['version'] for v in values], 'days':len(values),
                       'requiresNative':['unique_customers','native_percentages','whole_range_dimensions'],'sourceTimesUnchanged':True}
    return result


def rebind_native(value, query):
    value['archive']['sourceRangeId'] = value.get('rangeId')
    value['archive']['sourceBaseSnapshotId'] = value.get('baseSnapshotId')
    value['archive']['sourceResultSha256'] = value.pop('resultSha256', None)
    value['query'], value['baseSnapshotId'] = query, query['baseSnapshotId']
    value['rangeId'] = hashlib.sha256(encoded(query)).hexdigest()
    value['resultSha256'] = hashlib.sha256(encoded(value)).hexdigest()
    return value


def read(family, query):
    try: return Archive().get(family, query)
    except (OSError, sqlite3.Error): return None


def read_shared_summary(selector, *, include_refresh=False):
    try:
        store=Archive()
        current=store.get_summary(selector)
        if current and include_refresh:
            return store.refreshed_summary(selector,current)
        return current
    except (OSError, sqlite3.Error): return None


def save(family, query, value, source_at=None):
    try:
        if family == 'summary' and whole_site_reader(query): return Archive().stage_refresh(query,value)
        return Archive().put(family, query, value, source_at)
    except (OSError, sqlite3.Error):
        value['archiveWriteStatus'] = 'failed_source_result_retained'
        return None
