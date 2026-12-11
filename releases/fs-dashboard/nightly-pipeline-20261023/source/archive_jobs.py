"""Bounded low-priority reads through existing routes, with durable read receipts."""
from datetime import date, datetime, timedelta, timezone
from contextlib import closing
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError, URLError
from http.client import IncompleteRead, BadStatusLine
import sqlite3
import argparse
import ast
import hashlib
import json
import os
import sys
import time

sys.path.append('/opt/fs-hermes-fc')

from daily_archive import Archive, ROOT, TZ, cutoff, encoded, complete_native, complete_summary, native_key, summary_key, whole_site_reader, whole_site_key, capture_time, fresh_after_denial, payload_identity, ARCHIVE_ACTOR



def profiles():
    tree=ast.parse(Path('/opt/fs-transaction-snapshot/collector.py').read_text())
    return {row[0]:row for node in tree.body if isinstance(node,ast.Assign)
        and any(isinstance(n,ast.Name) and n.id=='PROFILES' for n in node.targets) for row in ast.literal_eval(node.value)}


def import_existing(store):
    definitions=profiles();counts={'native':0,'native-statistics':0,'marketing':0,'references':0,'rejected':0}
    for path in Path('/var/lib/fs-business-ranges').glob('*.json'):
        try:
            value=json.loads(path.read_text());q=value['query'];profile=definitions[q['profile']]
            source=value.get('profile',{}).get('primary',{})
            if not complete_native(value) or str(source.get('filters',{}).get('gid'))!=str(profile[2]):continue
            if store.put('native',native_key(q,profile),value):counts['native']+=1
        except (ValueError,KeyError,TypeError,OSError):counts['rejected']+=1
    for path in Path('/var/lib/fs-hermes-fc/fs/source-snapshots').glob('*.data.json'):
        try:
            value=json.loads(path.read_text())
            if value.get('family')!='native-statistics':continue
            if hashlib.sha256(encoded(value)).hexdigest()!=path.name.split('.')[0]:raise ValueError('snapshot_checksum')
            from source_snapshots import native_cacheable
            if native_cacheable(value['value']) and store.put('native-statistics',value['query'],value['value'],value['saved_at']):counts['native-statistics']+=1
        except (ValueError,KeyError,TypeError,OSError):counts['rejected']+=1
    for path in Path('/opt/mmoexp-marketing/data/verified-readonly/traffic-ranges').glob('*.json'):
        try:
            value=json.loads(path.read_text());period=value['period']
            if value.get('status')!='available' or not period.get('game_projection_version'):continue
            q=dict(profile='MMOEXP',start=value['start'],end=value['end'],rule=period['rule_version'],projection=period['game_projection_version'])
            if store.put('marketing',q,value):counts['marketing']+=1
        except (ValueError,KeyError,TypeError,OSError):counts['rejected']+=1
    for folder,family in [('days','channel-orders'),('delivery-days','channel-deliveries')]:
        for path in (Path('/var/lib/fs-channel-effects')/folder).glob('*.json'):
            value=json.loads(path.read_text());p=value['period']
            complete=value.get('complete') is True if folder=='delivery-days' else all(value['sources'][k]['status']=='complete' for k in ('orders','coupons'))
            store.reference(family,'MMOEXP',p['start'],p['end'],path,complete);counts['references']+=1
    for path in Path('/var/lib/fc27-es-exports').glob('*.json'):
        try:
            value=json.loads(path.read_text());q=value['query']
            if not all(q.get(k) for k in ('start','end')):continue
            # Metadata reference only; the existing ES reader validates file sets on use.
            store.reference('es-export',q.get('profile','ALL'),q['start'],q['end'],path,False);counts['references']+=1
        except (ValueError,KeyError,TypeError,OSError):counts['rejected']+=1
    return counts


def atomic(path,value):
    from source_snapshots import atomic as publish
    publish(path,value)


class RouteBudgetExhausted(Exception):
    def __init__(self, request_started):
        super().__init__('budget_exhausted')
        self.request_started=request_started


def read_route(params,port=8931,path='/range',timeout=10,*,deadline=None):
    def request_timeout(request_started=False):
        remaining=timeout if deadline is None else min(timeout,deadline-time.monotonic())
        if remaining<=0:
            raise RouteBudgetExhausted(request_started)
        return remaining

    request=Request('http://127.0.0.1:'+str(port)+path+'?'+urlencode(params),headers={'X-Auth-User':ARCHIVE_ACTOR})
    opener=build_opener(ProxyHandler({}))
    try:
        try:response=opener.open(request,timeout=request_timeout())
        except HTTPError as error:response=error
        with response:
            request_timeout(request_started=True)
            raw=response.read(16*1024*1024+1) or b''
            request_timeout(request_started=True)
            code=response.status
        if len(raw)>16*1024*1024:return code,dict(status='unavailable',reason='archive_route_size',retryable=False)
        try:value=json.loads(raw)
        except (ValueError,UnicodeError):value=None
        if not isinstance(value,dict):
            return code,dict(status='unavailable',reason='archive_response_schema_invalid',retryable=code>=500)
        return code,value
    except (URLError,TimeoutError,ConnectionError,IncompleteRead,BadStatusLine):
        request_timeout(request_started=True)
        return 503,{'status':'unavailable','reason':'local_route_temporarily_unavailable'}


def unavailable(code,value):
    reasons=[value.get(k) for k in ('reason','error','lastError')]
    sources=value.get('sources') or {}
    reasons += [s.get('error') for s in sources.values() if isinstance(s,dict)] if isinstance(sources,dict) else []
    if code in (401,403) or value.get('status')=='denied' or any(r in ('permission_denied','source_permission_denied') for r in reasons):
        return 'failed','permission_denied',False
    if code in (400,405,413,415,422):return 'failed','invalid_archive_arguments',False
    schema=('archive_route_size','archive_response_schema_invalid','source_period_or_status','source_period_mismatch','native_source_contract')
    if value.get('retryable') is False or any(isinstance(r,str) and (r.startswith(('invalid_','schema_')) or r in schema and not (r=='archive_response_schema_invalid' and value.get('retryable') is True)) for r in reasons):
        return 'failed',next((r for r in reasons if r in schema),'source_schema_invalid'),False
    if code==429 or (value.get('archive') or {}).get('refreshDeferred') or 'collector_busy' in reasons or value.get('status')=='busy':
        return 'busy','collector_busy' if 'collector_busy' in reasons else 'source_busy',True
    if code==409:return 'unavailable','catalog_changed',True
    if code in (500,502,503,504):
        return 'unavailable','local_route_temporarily_unavailable' if 'local_route_temporarily_unavailable' in reasons else 'source_http_'+str(code),True
    records=list(sources.values()) if isinstance(sources,dict) else []
    records += list((value.get('profile') or {}).get(k,{}) for k in ('primary','supplement'))
    if code==202 or value.get('status')=='pending' or any(isinstance(s,dict) and s.get('status') in ('pending','new') for s in records):
        return 'pending','source_pending',True
    if value.get('status') in ('unavailable','stale') or any(isinstance(s,dict) and s.get('status')=='unavailable' for s in records):
        return 'unavailable','source_read_failed',True
    return 'failed','source_schema_invalid',False


def retry_at(prior):
    due=prior.get('retryAfter',0)
    if prior.get('status')=='busy':
        try:observed=datetime.fromisoformat(prior.get('lastObservedAt') or prior.get('at') or '').timestamp()
        except (ValueError,TypeError):return 0
        # Old admission failures must not keep an otherwise ready query asleep for four hours.
        due=min(due,observed+300)
    return due


def observed_at(entry):
    for field in ('lastObservedAt','at'):
        value=entry.get(field)
        if not isinstance(value,str):continue
        try:observed=datetime.fromisoformat(value.replace('Z','+00:00'))
        except ValueError:continue
        return observed if observed.tzinfo is not None else observed.replace(tzinfo=TZ)
    return None


def summary_fresh(cached,summary_query,now):
    raw=cached.get('generatedAt') if isinstance(cached,dict) else None
    if not isinstance(raw,str):return False
    try:generated=datetime.fromisoformat(raw.replace('Z','+00:00'))
    except ValueError:return False
    if generated.tzinfo is None:return False
    age=(now.astimezone(timezone.utc)-generated.astimezone(timezone.utc)).total_seconds()
    ttl=summary_query.get('cacheSeconds',600)
    return 0<=age<ttl


class ArchiveCoverage:
    """Reuse a verified payload while its catalog pointer, file and freshness still agree."""
    def __init__(self, store, cadence):
        self.path = ROOT / (cadence + '-coverage.json')
        self.pointers = {}
        self.indexed = False
        self.blocked_days = set()
        self.proofs = {}
        self.changed = False
        import daily_archive
        self.context = hashlib.sha256(Path(__file__).read_bytes() + Path(daily_archive.__file__).read_bytes()).hexdigest()
        try:
            saved = json.loads(self.path.read_bytes())
            if isinstance(saved, dict) and saved.get('context') == self.context and isinstance(saved.get('proofs'), dict):
                self.proofs = saved['proofs']
        except (OSError, ValueError):
            pass  # Only a successfully verified archive can create a new proof.
        if not (ROOT / 'catalog.sqlite3').is_file():
            return
        connection = store.database()
        if connection is None:
            return
        with closing(connection) as db:
            db.execute('BEGIN')
            self.pointers = {key: (version, path) for key, version, path in db.execute(
                """SELECT l.key,v.version,v.path FROM latest l LEFT JOIN versions v ON v.version=l.version
                   WHERE v.family IN ('summary','native') OR v.version IS NULL""")}
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if 'summary_native_denials' in tables:
                self.blocked_days.update(row[0] for row in db.execute('SELECT DISTINCT day FROM summary_native_denials'))
            if 'summary_cleanup' in tables:
                self.blocked_days.update(row[0] for row in db.execute('SELECT DISTINCT day FROM summary_cleanup WHERE removed=0'))
        self.indexed = True

    def identity(self, store, family, selector, key, shared):
        row = self.pointers.get(key)
        if not row or not row[0]:
            return None
        if shared:
            day = selector['start']
            canonical = self.pointers.get(store.identity('summary', whole_site_key(day)))
            if day in self.blocked_days or (canonical is not None and canonical != row):
                return None
        version, relative = row
        path = ROOT / family / selector['profile'] / (selector['start'] + '_' + selector['end']) / (version + '.json.gz')
        if Path(relative) != path.relative_to(ROOT) or any(p.is_symlink() for p in (path, *path.parents)):
            return None
        try:
            return [version, key, *payload_identity(path.stat())]
        except OSError:
            return None

    def matches(self, key, identity, query, now):
        proof = self.proofs.get(key)
        return (identity is not None and isinstance(proof, dict) and proof.get('identity') == identity
                and (query is None or summary_fresh(proof, query, now)))

    def remember(self, key, identity, cached):
        if identity is not None and (cached.get('archive') or {}).get('version') == identity[0]:
            proof = dict(identity=identity, generatedAt=cached.get('generatedAt'))
            if self.proofs.get(key) != proof:
                self.proofs[key] = proof
                self.changed = True

    def save(self, active_keys):
        for key in self.proofs.keys() - active_keys:
            del self.proofs[key]
            self.changed = True
        if self.changed:
            atomic(self.path, dict(context=self.context, proofs=self.proofs))


def candidates(today,definitions,daily):
    end=(today-timedelta(days=1)).isoformat()
    if daily:
        for offset in range(1,7):
            day=(today-timedelta(days=offset)).isoformat()
            yield dict(profile='marketing',start=day,end=day)
        for length in (7,30):
            yield dict(profile='marketing',start=(today-timedelta(days=length)).isoformat(),end=end)
        ordered=sorted(definitions,key=lambda key:(key not in ('MMOEXP','FC27'),list(definitions).index(key)))
        for profile in ordered:
            spans=[((today-timedelta(days=length)).isoformat(),end) for length in (1,7,30)]
            from nightly import closed_period
            spans += [closed_period(today,kind) for kind in ('management','weekly','monthly') if kind!='monthly' or today.day==1]
            for start,range_end in dict.fromkeys(spans):
                # Match page selectors exactly; legacy/default archives have different site keys.
                for selection in ([dict(rs_site='all',rs_server='all',rs_category='all')] if profile=='RS' else
                                  [dict(profit_site=site,profit_category='-1') for site in ('all','main')]):
                    yield dict(mode='summary',profile=profile,start=start,end=range_end,profit_basis='shipping',**selection)
                yield dict(mode='summary',profile=profile,start=start,end=range_end)
                yield dict(archiveFamily='native',profile=profile,start=start,end=range_end)
        return
    lo=max(date(2026,9,1),cutoff(today));day=today-timedelta(days=1)
    while day>=lo:
        for profile in definitions:
            yield dict(mode='summary',profile=profile,start=day.isoformat(),end=day.isoformat())
            yield dict(archiveFamily='native',profile=profile,start=day.isoformat(),end=day.isoformat())
        yield dict(profile='marketing',start=day.isoformat(),end=day.isoformat())
        day-=timedelta(days=1)


def run_once(daily=False,budget=480):
    now=datetime.now(TZ);store=Archive();store.safe(True)
    state_path=ROOT/'scheduler-state.json'
    state=json.loads(state_path.read_text()) if state_path.is_file() else {}
    completed=0;reused=0;begin=time.monotonic();definition=profiles();deferred={};catalog_reply=None;limited_ports=set()
    deadline=begin+budget
    denied_days=set()
    for receipt in state.values():
        if isinstance(receipt,dict) and (receipt.get('summaryDeniedAt') or receipt.get('reason')=='permission_denied'):
            q=receipt.get('query') or {}
            day=q.get('start')
            if q==dict(mode='summary',profile='MMOEXP',start=day,end=day):denied_days.add(day)
    refresh_error=None
    try:store.publish_refreshes(deadline,denied_days)
    except (OSError,sqlite3.Error,ValueError) as error:refresh_error=str(error) if isinstance(error,ValueError) else type(error).__name__
    next_admission=0
    cadence='daily' if daily else 'history'
    coverage = None
    try:
        coverage = ArchiveCoverage(store, cadence)
    except (OSError, sqlite3.Error, ValueError):
        pass  # Run the original per-item coverage and failure classification.
    authorization_scope='actor:'+hashlib.sha256(ARCHIVE_ACTOR.encode()).hexdigest()
    work=[(hashlib.sha256(encoded({'cadence':cadence,'query':args})).hexdigest(),args) for args in candidates(now.date(),definition,daily)]
    def oldest(item):
        prior=state.get(item[0],{})
        try:stamp=datetime.fromisoformat(prior.get('lastObservedAt') or prior.get('at') or '').timestamp()
        except (ValueError,TypeError):stamp=0
        rank=0 if not prior else 3 if prior.get('status')=='complete' else 2 if retry_at(prior)>time.time() or prior.get('retryable') is False else 1
        return rank,stamp
    # The same state rotates due work; a slow first marketing item cannot starve business profiles.
    work.sort(key=oldest)
    for key,args in work:
        if time.monotonic()>=deadline:break
        marketing=args['profile']=='marketing';native=args.get('archiveFamily')=='native'
        family='marketing' if marketing else 'native' if native else 'summary'
        port=8935 if marketing else 8931
        prior=state.get(key,{})
        if not daily and marketing and prior.get('status')=='complete':
            observed=observed_at(prior)
            if observed is not None and timedelta(0)<=now-observed<timedelta(days=1):
                reused+=1;continue
        if port in limited_ports and prior.get('status')!='pending':continue
        prior_at=prior.get('at')
        prior_day=prior.get('correctionDay') or (prior_at[:10] if isinstance(prior_at,str) else '')
        correction_day=prior_day
        corrected = daily and prior.get('status')=='complete' and correction_day==now.date().isoformat()
        if corrected and marketing:continue
        if prior.get('status')=='failed' and prior.get('retryable') is False and prior.get('reason')=='invalid_archive_arguments':continue
        requested=prior.get('requestedAt') or datetime.now(timezone.utc).isoformat()
        base=dict(prior,query=args,cadence=cadence,family=family,requestedAt=requested)
        shared_summary=False
        repair=False
        denied_at=None
        if not marketing:
            from live_summary import query
            summary_q=None
            try:
                if native:selector=native_key(dict(args,grain='day'),definition[args['profile']])
                else:
                    summary_q=query({k:[v] for k,v in args.items()},definition,now=now,authorization_scope=authorization_scope)
                    selector=summary_key(summary_q)
            except (ValueError,KeyError,TypeError):
                state[key]=dict(base,status='failed',reason='invalid_archive_arguments',retryable=False,failures=prior.get('failures',0)+1,retryAfter=0,at=now.isoformat(),lastObservedAt=datetime.now(timezone.utc).isoformat())
                atomic(state_path,state);deferred[port]='failed';continue
            try:
                shared_summary=not native and whole_site_reader(selector)
                if shared_summary:
                    repair=prior.get('summaryRepair') or prior.get('reason') in ('current_summary_unreadable','native_summary_recovery_required')
                    if prior.get('summaryDeniedAt'):
                        denied_at=capture_time(prior['summaryDeniedAt'])
                    elif prior.get('reason')=='permission_denied':
                        denied_at=observed_at(prior) or now
                lookup = store.identity(family, selector) if coverage and coverage.indexed else None
                identity = coverage.identity(store, family, selector, lookup, shared_summary) if lookup and not (repair or denied_at) else None
                if lookup and lookup not in coverage.pointers and not shared_summary and retry_at(prior)>time.time():
                    continue  # Keep the gap visible. A committed pointer wins even before retryAfter.
                # A successful daily route may have no local payload. Its dated receipt
                # stands until a local pointer appears. A previously verified file must exist.
                if (corrected and coverage and lookup not in coverage.pointers and key not in coverage.proofs
                        and prior.get('reason') == 'complete' and not (repair or denied_at or shared_summary)):
                    continue
                if (coverage and prior.get('status') == 'complete' and (not daily or corrected)
                        and coverage.matches(key, identity, summary_q, now)):
                    reused += int(not corrected)
                    continue
                if denied_at:
                    cached=store.get_summary(selector)
                    if cached and any(capture_time(cached['sources'][n]['capturedAt'])<=denied_at for n in ('Admin','Order','Shipping')):
                        cached=None
                else:
                    cached=store.prepare_summary(selector) if shared_summary else store.get(family,selector)
                cached_complete=cached is not None and (complete_native(cached) if native else (complete_summary(cached) and summary_fresh(cached,summary_q,now)))
            except (OSError,sqlite3.Error) as error:
                state[key]=dict(base,status='unavailable',reason='summary_archive_io:'+type(error).__name__,retryable=True,
                                failures=prior.get('failures',0)+1,retryAfter=time.time()+300,at=now.isoformat())
                atomic(state_path,state);deferred[port]='unavailable';continue
            except (ValueError,KeyError,TypeError):
                if prior.get('status')=='failed' and prior.get('retryable') is False:continue
                state[key]=dict(base,status='failed',reason='invalid_archived_source',retryable=False,failures=prior.get('failures',0)+1,retryAfter=0,at=now.isoformat(),lastObservedAt=datetime.now(timezone.utc).isoformat())
                atomic(state_path,state);deferred[port]='failed';continue
            if cached_complete:
                if coverage:
                    coverage.remember(key, identity, cached)
                if prior.get('status')!='complete' or (daily and correction_day!=now.date().isoformat()):
                    updated=dict(base,status='complete',reason='existing_complete_archive',retryable=False,failures=0,retryAfter=0,at=now.isoformat(),lastObservedAt=datetime.now(timezone.utc).isoformat())
                    updated.pop('summaryDeniedAt',None)
                    updated.pop('summaryRepair',None)
                    if daily:updated['correctionDay']=now.date().isoformat()
                    state[key]=updated
                    atomic(state_path,state)
                reused+=int(not corrected);continue
        if port in limited_ports:continue
        if not denied_at and not repair and prior.get('retryable') is False and prior.get('status')=='failed':continue
        if retry_at(prior)>time.time():continue
        if denied_at and prior.get('status')!='pending' and time.time()<denied_at.timestamp()+300:continue
        # Pace new 8931 admissions, while pending observations and archived reads stay immediate.
        if port==8931 and prior.get('status')!='pending':
            now_monotonic=time.monotonic()
            remaining=deadline-now_monotonic
            if remaining<=0:break
            delay=max(0,next_admission-now_monotonic)
            if delay>=remaining:continue
            if delay:time.sleep(delay)
            if time.monotonic()>=deadline:break
        params={k:v for k,v in args.items() if k!='archiveFamily' and (not marketing or k!='profile')}
        if denied_at:
            base['summaryDeniedAt']=denied_at.isoformat()
            store.record_native_denial(args['start'],scope=authorization_scope,observed=denied_at)
            if prior.get('status')!='pending':params['refresh']='true'
        if repair:
            base['summaryRepair']=True
            if prior.get('status')!='pending':params['refresh']='true'
        catalog_failed=None
        if native:
            if catalog_reply is None:
                try:catalog_reply=read_route({'mode':'catalog'},deadline=deadline)
                except RouteBudgetExhausted:break
            code,catalog=catalog_reply
            if code!=200:catalog_failed=(code,catalog)
            elif not isinstance(catalog.get('catalogId'),str):catalog_failed=(200,dict(status='unavailable',retryable=False))
            else:params['snapshotId']=catalog['catalogId']
        continuation=prior.get('status') in ('pending','busy') or daily and marketing and correction_day==now.date().isoformat()
        attempt_at=prior.get('attemptStartedAt',requested) if continuation else datetime.now(timezone.utc).isoformat()
        # One refresh per daily correction; a lost reply still resumes the existing job/cache.
        if daily and marketing and prior.get('status')!='pending' and correction_day!=now.date().isoformat():
            params['refresh']='true';correction_day=now.date().isoformat();attempt_at=datetime.now(timezone.utc).isoformat()
        elif daily and marketing and prior.get('refreshPending') is True:params['refresh']='true'
        if time.monotonic()>=deadline:break
        had_prior=key in state
        pending=dict(base,status='pending',reason='source_pending',retryable=True,retryAfter=0,correctionDay=correction_day,refreshPending=False,attemptStartedAt=attempt_at,failures=prior.get('failures',0))
        # A due observation of the same durable intent needs only the reply write.
        already_pending = 'refresh' not in params and dict(prior, retryAfter=0, correctionDay=prior_day) == pending
        state[key]=pending
        if not already_pending:
            atomic(state_path,state)
        try:
            code,value=catalog_failed if catalog_failed is not None else read_route(params,port,deadline=deadline)
        except RouteBudgetExhausted as error:
            if not error.request_started:
                # The pending receipt must not suppress a refresh that never started.
                if had_prior:state[key]=prior
                else:del state[key]
                if not already_pending:
                    atomic(state_path,state)
            break
        if port==8931 and prior.get('status')!='pending' and code==202:next_admission=time.monotonic()+10
        if code==429:limited_ports.add(port)
        try:
            valid=code==200 and value.get('status')=='available' if marketing else code==200 and (complete_native(value) if native else complete_summary(value))
            deferred_refresh=(value.get('archive') or {}).get('refreshDeferred') is True
            if daily and marketing and (deferred_refresh or code==429):state[key]['refreshPending']=True
            if deferred_refresh:valid=False
            if valid and denied_at and not fresh_after_denial(value,denied_at):
                valid=False
                code,value=503,{'status':'unavailable','error':'native_recovery_pending'}
            if valid and shared_summary:
                store.publish_summary(selector,value)
            capture=(value.get('archive') or {}).get('sourceCapturedAt') or value.get('generatedAt') or ''
            fresh=False
            try:fresh=datetime.fromisoformat(capture.replace('Z','+00:00'))>=datetime.fromisoformat(attempt_at)-timedelta(seconds=60)
            except (ValueError,TypeError):pass
            outcome,reason,retryable=('complete','complete',False) if valid and (not (daily and marketing) or fresh) else ('pending','correction_pending',True) if valid else unavailable(code,value)
        except (OSError,sqlite3.Error) as error:
            outcome,reason,retryable='unavailable','summary_archive_io:'+type(error).__name__,True
        except (ValueError,KeyError,TypeError) as error:
            outcome,reason,retryable='failed',str(error) if shared_summary else 'source_schema_invalid',False
            if shared_summary and reason in ('current_summary_unreadable','native_summary_recovery_required'):
                state[key]['summaryRepair']=True
                outcome,retryable='unavailable',True
        if shared_summary and reason=='permission_denied':
            observed=datetime.now(timezone.utc)
            store.record_native_denial(args['start'],scope=authorization_scope,observed=observed)
            state[key]['summaryDeniedAt']=observed.isoformat()
            outcome,retryable='unavailable',True
        if outcome=='complete':
            state[key].pop('summaryDeniedAt',None)
            state[key].pop('summaryRepair',None)
        failures=0 if outcome=='complete' else prior.get('failures',0)+(outcome not in ('pending','busy'))
        retry=0 if not retryable else 2 if outcome=='pending' else 300 if outcome=='busy' else min(14400,300*2**min(failures-1,6))
        state[key].update(status=outcome,reason=reason,retryable=retryable,httpStatus=code,failures=failures,at=datetime.now(TZ).isoformat(),lastObservedAt=datetime.now(timezone.utc).isoformat(),retryAfter=time.time()+retry if retry else 0)
        if daily and not marketing and outcome=='complete':state[key]['correctionDay']=now.date().isoformat()
        atomic(state_path,state)
        if outcome=='complete':completed+=1
        else:deferred[port]=outcome
    active_keys={key for key,_ in work}
    expired=[]
    for key,entry in state.items():
        if not isinstance(entry,dict):continue
        if 'cadence' not in entry:
            expired.append(key)
        elif entry['cadence']==cadence and key not in active_keys:
            observed=observed_at(entry)
            retention=timedelta(days=14 if entry.get('status')=='complete' else 30)
            if observed is not None and now-observed>retention:expired.append(key)
    if expired:
        for key in expired:del state[key]
        atomic(state_path,state)
    coverage_error = None
    if coverage:
        try:
            coverage.save(active_keys)
        except OSError as error:
            coverage_error = type(error).__name__
    finished=time.monotonic()
    budget_exhausted=finished>=deadline
    missing=[{k:state[key].get(k) for k in ('query','family','status','reason','retryable','failures','retryAfter')} for key,args in work if key in state and state[key].get('status')!='complete']
    unobserved=sum(key not in state for key,args in work)
    result=dict(status='deferred' if missing or unobserved or budget_exhausted else 'budget_finished',completed=completed,reused=reused,seconds=round(finished-begin,3),missingCount=len(missing),unobservedCount=unobserved,terminalCount=sum(v.get('retryable') is False for v in missing),repeatedFailureCount=sum(v.get('failures',0)>=3 for v in missing),missing=missing[:64],stateFile=str(state_path))
    if deferred:result.update(reason=next(iter(deferred.values())),deferredSources=deferred)
    if refresh_error:result['summaryRefreshError']=refresh_error
    if coverage_error:result['coverageCacheError']=coverage_error
    if budget_exhausted:result['reason']='budget_exhausted'
    return result


def main():
    import fcntl
    parser=argparse.ArgumentParser()
    actions=parser.add_mutually_exclusive_group()
    for flag in ('--seed','--daily','--scheduled'): actions.add_argument(flag,action='store_true')
    actions.add_argument('--summary-day',metavar='YYYY-MM-DD')
    stage=parser.add_mutually_exclusive_group()
    stage.add_argument('--publish-summary',action='store_true')
    stage.add_argument('--clean-summary',metavar='CANONICAL_SHA256')
    args=parser.parse_args()
    if (args.publish_summary or args.clean_summary) and not args.summary_day: parser.error('expected --summary-day')
    if args.summary_day:
        result=Archive().reconcile_summary(args.summary_day,publish=args.publish_summary,clean=args.clean_summary)
        print(json.dumps(result))
        return
    store=Archive();store.safe(True)
    with (ROOT/'scheduler.lock').open('a+b') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:print('{"status":"deferred","reason":"archive_job_running"}');return
        if args.seed:result=import_existing(store)
        elif args.scheduled:
            now=datetime.now(TZ)
            if now.hour==0:result={'daily':run_once(True,480)}
            else:result={'daily':run_once(True,120),'history':run_once(False,360)}
            result['cleanup']=store.prune(False)
        else:result=run_once(args.daily)
        atomic(ROOT/'job-status.json',dict(result,at=datetime.now(TZ).isoformat()))
        print(json.dumps(result))


if __name__=='__main__':main()
