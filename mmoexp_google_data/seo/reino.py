"""Nightly read-only Reino adapter. Never persist a provider response or auth material."""
from pathlib import Path
import datetime as dt
import http.client
import json
import os
import re
import time
from queue import Empty, Queue
from threading import Thread
from functools import lru_cache
from itertools import groupby
from urllib.parse import urlencode, urlsplit, urlunsplit

from .contracts import BUSINESS_TZ, collection_deadline
from .store import encode


@lru_cache(maxsize=1)
def _psl():
    # Fixed PSL input belongs to the immutable release, never fetched by the batch.
    return frozenset(json.loads(Path(__file__).with_name('public_suffix_rules.json').read_text(encoding='utf-8'))['rules'])


@lru_cache(maxsize=4096)
def registered(domain):
    labels=domain.encode('idna').decode('ascii').split('.')
    rules=_psl()
    for i in range(len(labels)-1):
        suffix='.'.join(labels[i:])
        if '!'+suffix in rules: return suffix
        if suffix in rules or '*.'+'.'.join(labels[i+1:]) in rules:
            return '.'.join(labels[max(0,i-1):])
    return '.'.join(labels[-2:])


def belongs(host, domain):
    return host == domain or host.endswith('.'+domain)


def hit_url(raw):
    if not raw:
        return None, 'none'
    parts = urlsplit(raw)
    host=parts.hostname or ''
    if parts.scheme not in ('https','http') or not belongs(host,'mmoexp.com') or parts.username or parts.password:
        return None, 'breadcrumb'
    # Only the path is used for landing-page analysis; never store query credentials.
    url = urlunsplit((parts.scheme, host, parts.path, '', ''))
    invalid = re.search(r'[\s<>"{}|\\^`\x00-\x1f\x7f]|%(?![\da-fA-F]{2})', parts.path)
    return url, ('breadcrumb' if invalid else 'root_only' if parts.path in ('','/') else 'exact')


def observation(raw, device, brands):
    prefix = 'mobile_' if device == 'mobile' else ''
    state = raw[prefix+'state']
    items = raw[prefix+'serp_items'] or []
    if not isinstance(items,list) or state not in ('valid','failed',None):
        raise ValueError('REINO_SCHEMA')
    result = dict(state=state, rank=None, rank_abs=None, url=None, url_kind='none', effective_depth=len(items), competitors=[])
    if state != 'valid':
        return result
    seen = set()
    for item in sorted(items,key=lambda r:r['rankGroup']):
        rank, absolute = item['rankGroup'], item['rank']
        if not all(type(v) is int and v > 0 for v in (rank, absolute)):
            raise ValueError('REINO_RANK')
        domain = item['domain'].lower().rstrip('.')
        if not re.fullmatch(r'[\w.-]+',domain):
            raise ValueError('REINO_DOMAIN')
        if belongs(domain, 'mmoexp.com'):
            if result['rank'] is None:
                url, kind = hit_url(item.get('url'))
                result.update(rank=rank,rank_abs=absolute,url=url,url_kind=kind)
            continue
        brand = next((k for k, domains in brands.items() if any(belongs(domain,d) for d in domains)), None)
        known = brand is not None
        brand = brand or registered(domain)
        if brand not in seen:
            seen.add(brand)
            result['competitors'].append(dict(brand=brand,domain=registered(domain),rank=rank,rank_abs=absolute,known=known))
    return result


FIELDS = dict(profiles='sync_last_run_at,crawl_depth', projects='id,name', project_countries='id,code',
              keyword_groups='id,name', keywords='id,text,language,country_id,group_id,enabled,archived_at',
              rank_observations='keyword_id,report_date,state,serp_items,mobile_state,mobile_serp_items,sampled_at')


class ReinoHTTPError(ValueError):
    def __init__(self, status):
        super().__init__('REINO_HTTP')
        self.status = status


class ReinoAdmissionDeferred(RuntimeError):
    """Host admission may recover while the same batch is still open."""


class Client:
    request_timeout = float('inf')

    def __init__(self, limits, admit, remaining):
        self.limits, self.admit, self.remaining, self.calls = limits, admit, remaining, 0
        self.origin = os.environ.get('REINO_SUPABASE_URL','')
        self.key = os.environ.get('REINO_PUBLISHABLE_KEY','')
        self.token = None

    def request(self, path, body=None):
        if body is not None:
            if path!='/auth/v1/token?grant_type=password' or set(body)!={'email','password'}: raise ValueError('REINO_READ_ONLY')
        elif path.partition('?')[0] not in {'/rest/v1/'+table for table in FIELDS}:
            raise ValueError('REINO_READ_ONLY')
        return self._send(path, body)

    def _send(self, path, body):
        if not self.admit():
            raise ReinoAdmissionDeferred('REINO_RESOURCE_DEFERRED')
        url = urlsplit(self.origin)
        if url.scheme != 'https' or not url.hostname or url.username or url.password or url.path.strip('/') or url.query or url.fragment:
            raise ValueError('REINO_ORIGIN')
        headers = {'apikey':self.key, 'Content-Type':'application/json'}
        if self.token: headers['Authorization'] = 'Bearer '+self.token
        expires = time.monotonic() + min(self.request_timeout, self.remaining())

        def remaining():
            seconds = min(expires - time.monotonic(), self.remaining())
            if seconds <= 0:
                raise TimeoutError('REINO_DEADLINE')
            return seconds

        result=Queue(1)
        def exchange():
            try: value=self._exchange(url,path,headers,body,remaining)
            except Exception as exc: result.put((False,exc))
            else: result.put((True,value))
        # A socket timeout bounds idle time, not DNS or a slowly streamed header.
        # The worker owns only this request; it cannot ingest rows or advance a cursor.
        self.calls+=1
        Thread(target=exchange,daemon=True).start()
        try: ok,value=result.get(timeout=remaining())
        except Empty: raise TimeoutError('REINO_DEADLINE') from None
        self.remaining()
        if not ok: raise value
        return value

    def _exchange(self,url,path,headers,body,remaining):
        connect=min(15,self.limits['connect_seconds'],remaining())
        idle=self._idle_timeout(connect)
        conn=http.client.HTTPSConnection(url.hostname,url.port,timeout=connect)
        try:
            conn.connect(); sock=conn.sock
            def io_timeout():
                timeout=min(idle,remaining())
                if sock.fileno()!=-1: sock.settimeout(timeout)
            io_timeout()
            conn.request('POST' if body else 'GET',path,body=json.dumps(body).encode() if body else None,headers=headers)
            io_timeout(); response=conn.getresponse()
            try:
                if response.status != 200:
                    raise PermissionError('REINO_AUTH') if response.status in (401,403) else ReinoHTTPError(response.status)
                data=bytearray()
                while True:
                    io_timeout(); chunk=response.read1(65536)
                    remaining()
                    if not chunk: break
                    data.extend(chunk)
                    if len(data)>self.limits['response_emergency_bytes']:
                        raise ValueError('REINO_RESPONSE_TOO_LARGE')
                    if not self.admit():
                        raise ReinoAdmissionDeferred('REINO_RESOURCE_DEFERRED')
                return json.loads(data)
            finally: response.close()
        finally:
            conn.close()

    def _idle_timeout(self, connect):
        return min(connect,self.limits.get('idle_seconds',connect))

    def login(self):
        email,password=(os.environ.get('REINO_'+key) for key in ('EMAIL','PASSWORD'))
        if not all((email,password,self.key,self.origin)): raise PermissionError('REINO_CREDENTIALS_MISSING')
        data=self.request('/auth/v1/token?grant_type=password',dict(email=email,password=password))
        self.token=data['access_token']
        self.user_id=data['user']['id']
        if not isinstance(self.token,str) or not self.token: raise ValueError('REINO_AUTH')

    def rows(self, table, **filters):
        if table=='profiles': filters['id']='eq.'+self.user_id
        offset=0
        while True:
            query=urlencode(dict(select=FIELDS[table],limit=1000,offset=offset,**filters))
            rows=self.request('/rest/v1/'+table+'?'+query)
            if not isinstance(rows,list): raise ValueError('REINO_SCHEMA')
            yield from rows
            if len(rows)<1000: return
            offset+=len(rows)


def timestamp(value):
    if value is None: return None
    # PostgREST can omit trailing fractional zeros. Python 3.9 accepts
    # only three or six fractional digits in fromisoformat().
    value = value.replace('Z', '+00:00')
    value = re.sub(r'(\.[0-9]{1,5})(?=[+-][0-9]{2}:[0-9]{2}$)',
                   lambda match: match[1].ljust(7, '0'), value)
    parsed = dt.datetime.fromisoformat(value)
    if parsed.tzinfo is None: raise ValueError('REINO_TIMESTAMP')
    return parsed


def save_day(store,day,facts,expected,quality,collected_at,*,error=None):
    """Facts, coverage and recovery checkpoint commit together; a short read is not a deletion."""
    key=('reino','FC27',day)
    with store.db() as db:
        prior=db.execute('SELECT quality FROM coverage WHERE source=? AND game=? AND source_date=?',key).fetchone()
        previously_missing={r['key']:r for r in json.loads(prior[0]).get('missing',[])} if prior else {}
        planned={**previously_missing,**expected}
        existing={r[0]:json.loads(r[1]) for r in db.execute('SELECT row_key,payload FROM facts WHERE source=? AND game=? AND source_date=?',key)}
        stored=set(existing)
        def stale(row): return any(row.get(d,{}).get('state')=='stale' for d in ('desktop','mobile'))
        # A replayed sample never replaces a fresh fact already saved for the same word and report date.
        keep={k for k,v in facts.items() if stale(v) and k in existing and not stale(existing[k])}
        writes={k:v for k,v in facts.items() if k not in keep}
        missing=(stored | planned.keys())-facts.keys()
        quality=dict(quality,missing=[dict(planned[k],key=k) for k in sorted((missing-stored) & planned.keys())],
                     retained_keywords=sorted(missing & stored))
        partial=bool(error or missing or quality.get('stale_keywords'))
        db.executemany('INSERT OR REPLACE INTO facts VALUES (?,?,?,?,?)',((*key,k,encode(v)) for k,v in writes.items()))
        db.execute('INSERT OR REPLACE INTO coverage VALUES (?,?,?,?,?,?,?,?)',
                   (*key,'Asia/Shanghai','partial' if partial else 'available',collected_at,encode(quality),error))
        if partial:
            db.execute('INSERT OR REPLACE INTO cursors VALUES (?,?,?,0)',key)
            return
        db.execute('DELETE FROM cursors WHERE source=? AND game=? AND source_date=?',key)
        if not db.execute('SELECT 1 FROM cursors WHERE source=? AND game=? AND source_date<? LIMIT 1',key).fetchone():
            db.execute("INSERT OR IGNORE INTO settings VALUES ('reino_complete_through',?)",(day,))
            db.execute("UPDATE settings SET value=? WHERE key='reino_complete_through' AND value<?",(day,day))


class ReinoSource:
    name='reino'
    def __init__(self, config, limits, *, clock, sleep=time.sleep, client=None):
        self.config,self.limits,self.clock,self.sleep,self.client=config,limits,clock,sleep,client
        self.calls=0

    def collect(self, store, today, admit, *, deadline=None):
        cutoff=deadline or collection_deadline(today)
        def remaining():
            seconds=(cutoff-self.clock()).total_seconds()
            if seconds<=0: raise TimeoutError('REINO_DEADLINE')
            return seconds
        client=self.client or Client(self.limits, admit, remaining)
        def checked():
            if not admit():
                raise ReinoAdmissionDeferred('REINO_RESOURCE_DEFERRED')
            return remaining()
        authenticated = False
        retry_until = None
        try:
            while True:
                try:
                    checked()
                    if not authenticated:
                        client.login()
                        authenticated = True
                    self._collect(store,today,client,checked)
                    return
                except ReinoAdmissionDeferred:
                    now = self.clock()
                    if retry_until is None:
                        retry_until = min(cutoff, now + dt.timedelta(minutes=10))
                    seconds = (retry_until-now).total_seconds()
                    if seconds <= 0:
                        raise
                    self.sleep(min(30, seconds))
                    if self.clock() >= retry_until:
                        raise
        except Exception as error:
            # Optional provider boundary: even schema drift and unexpected HTTP exceptions are isolated.
            # Never serialize the exception text, the provider response or its headers.
            if isinstance(error, ReinoAdmissionDeferred):
                reason = 'REINO_RESOURCE_DEFERRED'
            elif isinstance(error, PermissionError):
                reason = 'REINO_AUTH'
            else:
                reason = 'REINO_UNAVAILABLE'
            store.mark('reino','FC27',today,'Asia/Shanghai','failed',self.clock().isoformat(),reason)
        finally:
            self.calls=getattr(client,'calls',0) if not self.client else 0
            if isinstance(client,Client): client.token=None

    def _collect(self, store,today,client,checked):
        cfg=self.config
        if cfg['game']!='FC27': raise ValueError('REINO_SCOPE')
        start=dt.datetime.combine(dt.date.fromisoformat(today),dt.time(3),BUSINESS_TZ)
        deadline=start.replace(hour=3,minute=45)
        deadline=min(deadline,dt.datetime.combine(start.date(),dt.time.fromisoformat(cfg['ready_deadline']),BUSINESS_TZ))
        while True:
            checked(); profile,=client.rows('profiles'); sync=timestamp(profile['sync_last_run_at'])
            ready=bool(sync and start<=sync<=self.clock()); remaining=(deadline-self.clock()).total_seconds()
            if ready or remaining<=0: break
            self.sleep(min(120,remaining,checked()))
        ids=[]
        for name in cfg['projects']:
            project,=client.rows('projects',name='eq.'+name)
            ids.append(project['id'])
        project_filter='in.('+','.join(ids)+')'
        def catalog(table): return {row['id']:row for row in client.rows(table,project_id=project_filter,order='id')}
        countries,groups,keywords=map(catalog,('project_countries','keyword_groups','keywords'))
        labels={key:dict(keyword=row['text'],language=row['language'],group=groups[row['group_id']]['name'],
                         country=countries[row['country_id']]['code'].lower(),keyword_archived=bool(row['archived_at']),
                         enabled=row['enabled']) for key,row in keywords.items()}
        for key, label in labels.items():
            if (not all(isinstance(v,str) and v.strip() for v in (key,label['keyword'],label['group'],label['country'])) or
                    type(label['enabled']) is not bool or (label['language'] is not None and not isinstance(label['language'],str))):
                raise ValueError('REINO_KEYWORD_SCHEMA')
        active={k for k,v in labels.items() if v['enabled'] and not v['keyword_archived']}
        with store.db() as db:
            db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',('reino_keywords',encode(labels)))
            last=db.execute("SELECT value FROM settings WHERE key='reino_complete_through'").fetchone()
            retry=db.execute("SELECT MIN(source_date) FROM cursors WHERE source='reino' AND game='FC27'").fetchone()[0]
        first=cfg['history_start']
        if last:
            revisit=(dt.date.fromisoformat(last[0])-dt.timedelta(days=cfg['revisit_days'])).isoformat()
            first=max(first,min(revisit,retry or revisit))
        end=today if ready else (start.date()-dt.timedelta(days=1)).isoformat()
        quality=dict(sync_last_run_at=sync.isoformat() if sync else None,configured_depth=int(profile['crawl_depth']))
        rows=client.rows('rank_observations',project_id=project_filter,report_date='gte.'+first,
                         **{'and':'(report_date.lte.'+end+')','order':'report_date.asc,keyword_id.asc'})
        seen_today=False
        for day,group in groupby(rows,lambda r:r['report_date']):
            checked()
            if not first<=dt.date.fromisoformat(day).isoformat()<=end: continue
            facts={}
            for r in group:
                key=r['keyword_id']; sampled=timestamp(r['sampled_at'])
                devices={dev:observation(r,dev,cfg['brands']) for dev in ('desktop','mobile')}
                for obs in devices.values():
                    if (sampled and sampled.astimezone(BUSINESS_TZ).date().isoformat()!=day) or (not sampled and obs['state']=='valid'):
                        obs.update(source_state=obs['state'],state='stale')
                facts[key]=dict(key=key,**labels[key],sampled_at=sampled.isoformat() if sampled else None,**devices)
            expected={k:labels[k] for k in active} if day==today else {}
            stale=sorted(k for k,r in facts.items() if any(r[d]['state']=='stale' for d in ('desktop','mobile')))
            save_day(store,day,facts,expected,dict(quality,stale_keywords=stale),self.clock().isoformat())
            seen_today |= day==today
        if not seen_today:
            save_day(store,today,{}, {k:labels[k] for k in active},quality,self.clock().isoformat(),
                     error='REINO_NOT_READY' if not ready else 'REINO_NO_OBSERVATIONS')
