"""Nightly read-only Reino adapter. Never persist a provider response or auth material."""
from pathlib import Path
import datetime as dt
import http.client
import json
import os
import re
import time
from functools import lru_cache
from itertools import groupby
from urllib.parse import urlencode, urlsplit, urlunsplit

from .contracts import BUSINESS_TZ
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


class Client:
    def __init__(self, limits, admit):
        self.limits, self.admit, self.calls = limits, admit, 0
        self.origin = os.environ.get('REINO_SUPABASE_URL','')
        self.key = os.environ.get('REINO_PUBLISHABLE_KEY','')
        self.token = None

    def request(self, path, body=None):
        if body is not None:
            if path!='/auth/v1/token?grant_type=password' or set(body)!={'email','password'}: raise ValueError('REINO_READ_ONLY')
        elif path.partition('?')[0] not in {'/rest/v1/'+table for table in FIELDS}:
            raise ValueError('REINO_READ_ONLY')
        if not self.admit():
            raise RuntimeError('REINO_BUDGET')
        url = urlsplit(self.origin)
        if url.scheme != 'https' or not url.hostname or url.username or url.password or url.path.strip('/') or url.query or url.fragment:
            raise ValueError('REINO_ORIGIN')
        headers = {'apikey':self.key, 'Content-Type':'application/json'}
        if self.token: headers['Authorization'] = 'Bearer '+self.token
        conn = http.client.HTTPSConnection(url.hostname, url.port, timeout=min(15,self.limits['connect_seconds']))
        try:
            self.calls += 1
            conn.request('POST' if body else 'GET',path,body=json.dumps(body).encode() if body else None,headers=headers)
            response=conn.getresponse()
            if response.status != 200:
                raise PermissionError('REINO_AUTH') if response.status in (401,403) else ValueError('REINO_HTTP')
            data=bytearray()
            while True:
                chunk=response.read1(65536)
                if not chunk: break
                data.extend(chunk)
                if len(data)>self.limits['response_emergency_bytes'] or not self.admit(): raise ValueError('REINO_BUDGET')
            return json.loads(data)
        finally:
            conn.close()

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
    parsed=dt.datetime.fromisoformat(value.replace('Z','+00:00'))
    if parsed.tzinfo is None: raise ValueError('REINO_TIMESTAMP')
    return parsed


class ReinoSource:
    name='reino'
    def __init__(self, config, limits, *, clock, sleep=time.sleep, client=None):
        self.config,self.limits,self.clock,self.sleep,self.client=config,limits,clock,sleep,client
        self.calls=0

    def collect(self, store, today, admit):
        client=self.client or Client(self.limits, admit)
        def checked():
            if not admit(): raise RuntimeError('REINO_BUDGET')
        try:
            checked(); client.login()
            self._collect(store,today,client,checked)
        except Exception as error:
            # Optional provider boundary: even schema drift and unexpected HTTP exceptions are isolated.
            # Never serialize the exception text, the provider response or its headers.
            store.mark('reino','FC27',today,'Asia/Shanghai','failed',self.clock().isoformat(),
                       'REINO_AUTH' if isinstance(error,PermissionError) else 'REINO_UNAVAILABLE')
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
            self.sleep(min(120,remaining))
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
            last=db.execute("SELECT MAX(source_date) FROM facts WHERE source='reino' AND game='FC27'").fetchone()[0]
        first=cfg['history_start']
        if last: first=max(first,(dt.date.fromisoformat(last)-dt.timedelta(days=cfg['revisit_days'])).isoformat())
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
                facts[key]=dict(key=key,**labels[key],sampled_at=sampled.isoformat() if sampled else None,
                                **{dev:observation(r,dev,cfg['brands']) for dev in ('desktop','mobile')})
            missing=sorted(active-facts.keys()) if day==today else []
            store.ingest_page('reino','FC27',day,dict(rows=list(facts.values()),next_cursor=None,source_timezone='Asia/Shanghai',
                status='partial' if missing else 'available', quality=dict(quality,missing=[dict(key=k,**labels[k]) for k in missing])),self.clock().isoformat())
            seen_today |= day==today
        if not seen_today:
            with store.db() as db:
                db.execute('INSERT OR REPLACE INTO coverage VALUES (?,?,?,?,?,?,?,?)',('reino','FC27',today,'Asia/Shanghai','partial',
                    self.clock().isoformat(),encode(dict(quality,missing=[dict(key=k,**labels[k]) for k in sorted(active)])),'REINO_NOT_READY' if not ready else 'REINO_NO_OBSERVATIONS'))
