"""Frozen Reino read model. All ranking calculations run in the nightly publisher."""
import datetime as dt
import json
from collections import defaultdict, deque
from itertools import groupby
from functools import lru_cache
from statistics import median

from .contracts import normalize_keyword as normalize
from .rules import rank_alert, rank_changes
from .store import encode

KINDS=('rank-overview','rank-matrix','rank-keywords','competitors','rank-trends','alerts','reino-health','action-effects')
CURVE=(0,.28,.15,.11,.08,.06,.05,.04,.03,.025,.02)


@lru_cache(maxsize=2048)
def shift(day,n): return (dt.date.fromisoformat(day)+dt.timedelta(days=n)).isoformat()


def ctr(rank): return 0 if rank is None or rank>20 else CURVE[rank] if rank<=10 else .01


def median_bounds(rows):
    if not rows: return None,None
    lower=median(r['rank'] or r['effective_depth']+1 for r in rows)
    upper=median(r['rank'] or float('inf') for r in rows)
    return lower,upper if upper!=float('inf') else None


def aggregate(rows):
    valid=[r for r in rows if r['state']=='valid']; weight=sum(r['weight'] for r in valid)
    points=defaultdict(float); points['MMOEXP']=0
    for r in valid:
        points['MMOEXP']+=ctr(r['rank'])*r['weight']
        for c in r['competitors']: points[c['brand']]+=ctr(c['rank'])*r['weight']
    return dict(monitored=len(rows),valid=len(valid),failed=sum(r['state']=='failed' for r in rows),
                best_rank=min((r['rank'] for r in valid if r['rank']),default=None),
                visibility=round(100*points['MMOEXP']/weight,5) if weight else None,
                **{'top'+str(n):sum(0<(r['rank'] or 0)<=n for r in valid) for n in (3,10,20)}),points


def top10_hit(row):
    if row['state']!='valid': return None
    if row['rank'] is not None: return int(row['rank']<=10)
    return 0 if row['effective_depth']>=10 else None


def cutoff_shares(batch, cutoff):
    scores=defaultdict(float)
    for r in batch:
        if r['state']!='valid': continue
        for brand,rank in [('MMOEXP',r['rank'])]+[(c['brand'],c['rank']) for c in r['competitors']]:
            if rank and rank<=cutoff: scores[brand]+=ctr(rank)*r['weight']
    total=sum(scores.values())
    return {k:round(100*v/total,5) for k,v in scores.items()} if total else {}


def freeze(db,today,enabled):
    db.execute('CREATE TABLE rank_views(kind TEXT,day TEXT,country TEXT,grp TEXT,device TEXT,keyword TEXT,row_key TEXT,payload TEXT, PRIMARY KEY(kind,day,country,grp,device,keyword,row_key))')
    if not enabled: return
    db.execute('SAVEPOINT rank_projection')
    try:
        _freeze(db,today)
    except Exception:
        # Isolate the optional projection, including SQLite constraint errors. If the
        # database itself is unusable, rollback/fallback still raises rather than publishing it.
        db.execute('ROLLBACK TO rank_projection')
        error='REINO_INVALID_FROZEN_SCHEMA'
        db.execute('INSERT OR REPLACE INTO coverage VALUES (?,?,?,?,?,?,?,?)',('reino','FC27',today,'Asia/Shanghai','failed',None,'{}',error))
        health=dict(source_date=today,status='failed',error=error)
        db.execute('INSERT INTO rank_views VALUES (?,?,?,?,?,?,?,?)',('reino-health',today,'','','','','',encode(health)))
    finally:
        db.execute('RELEASE rank_projection')


def _freeze(db,today):
    def put(kind,row,key='',country='',grp='',device='',keyword=''):
        db.execute('INSERT INTO rank_views VALUES (?,?,?,?,?,?,?,?)',(kind,row['source_date'],country,grp,device,keyword,key,encode(row)))
    def source(name):
        return db.execute('SELECT source_date,row_key,payload FROM facts WHERE source=? AND game=? ORDER BY source_date,row_key',(name,'FC27'))
    weights=defaultdict(list)
    for day,_,raw in source('gsc_query'):
        r=json.loads(raw);weights[r['country'],r['query']].append((day,float(r['metrics']['impressions'])))
    for day,_,raw in source('gsc_country'):
        r=json.loads(raw); put('gsc',dict(source_date=day,clicks=float(r['metrics']['clicks']),impressions=float(r['metrics']['impressions'])),country=r['country'])
    coverage=db.execute("SELECT status,quality,error FROM coverage WHERE source='reino' AND game='FC27' AND source_date=?",(today,)).fetchone()
    quality=json.loads(coverage[1]) if coverage else {}; status=coverage[0] if coverage else 'missing'
    if not quality.get('sync_last_run_at'):
        for raw, in db.execute("SELECT quality FROM coverage WHERE source='reino' AND game='FC27' AND source_date<? ORDER BY source_date DESC",(today,)):
            last=json.loads(raw)
            if last.get('sync_last_run_at'):
                quality.update(sync_last_run_at=last['sync_last_run_at'], configured_depth=last.get('configured_depth')); break
    latest=db.execute("SELECT MAX(source_date) FROM facts WHERE source='reino' AND game='FC27'").fetchone()[0]
    histories=defaultdict(deque); summaries={}; last_seen={}; alerts=[]; failures=[]; depths=[]; totals={}
    start=shift(today,-89)
    for day,items in groupby(source('reino'),lambda r:r[0]):
        # 14 prior days are sufficient for medians even at the left edge of the trend window.
        if day<shift(start,-14): continue
        buckets=defaultdict(list); last_week={}; comparison_day=shift(day,-7)
        records=[(key,json.loads(raw)) for _,key,raw in items]
        if day==today:
            present={key for key,_ in records}
            missing={r['key']:r for r in quality.get('missing',[]) if r['key'] not in present}
            quality['missing']=list(missing.values()); records.extend(missing.items())
        for key,r in records:
            country,grp,word=r['country'],r['group'],normalize(r['keyword'])
            weight=sum(v for d,v in weights.get((country,word),()) if shift(day,-27)<=d<=day) or 1
            for device in ('desktop','mobile'):
                obs=r.get(device,dict(state=None,rank=None,rank_abs=None,url=None,url_kind='none',effective_depth=0,competitors=[]))
                row=dict(obs,source_date=day,keyword_id=key,keyword=r['keyword'],country=country,group=grp,device=device,
                         keyword_archived=r['keyword_archived'],sampled_at=r.get('sampled_at'),language=r.get('language'),weight=weight)
                history=histories[key,device];history.append(row)
                while history[0]['source_date']<shift(day,-13): history.popleft()
                valid=[v for v in history if v['state']=='valid']; cut=shift(day,-6)
                prior=next((v for v in valid if v['source_date']==comparison_day),None)
                if prior is not None and top10_hit(prior) is not None: last_week[key,device]=prior
                previous=[v for v in valid if v['source_date']<cut]; current=[v for v in valid if v['source_date']>=cut]
                # Each valid miss is an interval [depth+1, infinity), not rank 0 or an omitted day.
                a,amax=median_bounds(previous); b,bmax=median_bounds(current)
                old=a if a==amax else None; new=b if b==bmax else None
                row.update(previous_median=old,median_7d=new,median_7d_lower=b,
                           median_change=new-old if old is not None and new is not None else None,
                           median_change_lower=b-amax if b is not None and amax is not None else None)
                if day==today: alerts.extend(rank_changes(row,history,previous,current))
                if day==latest:
                    put('rank-keywords',row,key,country,grp,device,word)
                    if row['state']=='failed': failures.append(dict(keyword_id=key,keyword=r['keyword'],country=country,device=device))
                    if row['state']=='valid': depths.append(row['effective_depth'])
                for c,g,q in (('','',''),(country,'',''),('',grp,''),(country,grp,''),('','',word),(country,'',word),(country,grp,word),('',grp,word)):
                    buckets[c,g,device,q].append(row)
        for (country,grp,device,word),batch in buckets.items():
            stats,points=aggregate(batch)
            dim=(country,grp,device,word)
            prev=summaries.get((shift(day,-7),dim))
            delta={k:(round(stats[k]-prev[k],5) if prev and prev[k] is not None and stats[k] is not None else None) for k in ('top3','top10','top20','visibility')}
            changes=[]
            for r in batch:
                other=last_week.get((r['keyword_id'],device)); hit=top10_hit(r)
                if (other is not None and hit is not None and (not country or other['country']==country)
                        and (not grp or other['group']==grp) and (not word or normalize(other['keyword'])==word)):
                    changes.append(hit-top10_hit(other))
            delta['top10']=sum(changes) if changes else None
            record=dict(stats,source_date=day,country=country or None,group=grp or None,device=device,keyword=word or None,
                        week_change=delta,week_comparable_top10=len(changes))
            if day>=start: put('rank-trends',record,'',country,grp,device,word)
            if not word:
                summaries[day,dim]=stats
                if day==latest:
                    if country: put('rank-matrix' if grp else 'rank-overview',record,'',country,grp,device)
                    if not country and not grp: totals[device]=stats
                if not grp:
                    total=sum(points.values())
                    if day==latest:
                        top3,top10=(cutoff_shares(batch,n) for n in (3,10))
                    known={c['brand']:c.get('known',True) for r in batch if r['state']=='valid' for c in r['competitors']}
                    for brand,score in sorted(points.items()):
                        k=country,device,brand
                        if day==latest:
                            put('competitors',dict(source_date=day,country=country or None,device=device,brand=brand,
                                share=round(100*score/total,5) if total else None,
                                share_top3=top3.get(brand,0) if top3 else None,
                                share_top10=top10.get(brand,0) if top10 else None,
                                emerging=brand!='MMOEXP' and not known.get(brand,True) and last_seen.get(k,'')<shift(day,-7)),brand,country,'',device)
                        last_seen[k]=day
        summaries={k:v for k,v in summaries.items() if k[0]>shift(day,-7)}
    valid=sum(v['valid'] for v in totals.values()); failed=len(failures); measured=valid+failed
    fresh=any(json.loads(raw).get(d,{}).get('state') in ('valid','failed') for raw, in
              db.execute("SELECT payload FROM facts WHERE source='reino' AND game='FC27' AND source_date=?",(today,)) for d in ('desktop','mobile'))
    if latest!=today or not fresh:
        alerts.append(rank_alert('R5',{},[today],latest,None))
    elif measured and failed/measured>.15:
        alerts.append(rank_alert('R4',{},[today],.15,round(failed/measured,5)))
    for a in alerts:
        put('alerts',dict(a,source_date=today),':'.join((a['rule'],a['keyword_id'] or '',a['device'] or '')))
    put('reino-health',dict(source_date=today,latest_observation=latest,status=status,error=coverage[2] if coverage else None,
        sync_last_run_at=quality.get('sync_last_run_at'),configured_depth=quality.get('configured_depth'),
        min_effective_depth=min(depths,default=None), max_effective_depth=max(depths,default=None),
        valid_rate=valid/measured if measured else None,failed_words=failures, missing_words=quality.get('missing',[])))


def read(db,meta,kind,scope,cursor,limit,filters):
    allowed={'rank-keywords':('country','group','device','keyword'), 'rank-overview':('country','device'),
             'rank-matrix':('country','group','device'), 'competitors':('country','device'),
             'rank-trends':('country','group','device','keyword','window')}.get(kind,())
    if set(filters)-set(allowed): raise ValueError('INVALID_RANK_FILTER')
    f={k:str(v) for k,v in filters.items()}
    if any(not v or len(v)>160 for v in f.values()) or ('device' in f and f['device'] not in ('desktop','mobile')): raise ValueError('INVALID_RANK_FILTER')
    if scope!='FC27' or not db.execute("SELECT 1 FROM sqlite_master WHERE name='rank_views'").fetchone(): return []
    if kind=='rank-trends':
        n=int(f.get('window',30)); end=meta['publication_date']; country=f.get('country','').lower()
        if n not in (30,90): raise ValueError('INVALID_RANK_WINDOW')
        start=shift(end,1-n)
        dims=(country,f.get('group',''),f.get('device','mobile'),normalize(f.get('keyword','')))
        records={d:json.loads(v) for d,v in db.execute('SELECT day,payload FROM rank_views WHERE kind=? AND day>=? AND country=? AND grp=? AND device=? AND keyword=?',(kind,start,*dims))}
        traffic={d:json.loads(v) for d,v in db.execute("SELECT day,payload FROM rank_views WHERE kind='gsc' AND day>=? AND country=?",(start,country))}
        rows=[]
        for i in range(cursor,min(cursor+limit+1,n)):
            day=shift(start,i); g=traffic.get(day,{})
            rows.append(dict(records.get(day,dict(source_date=day,visibility=None)),clicks=g.get('clicks'),impressions=g.get('impressions')))
        return rows
    clauses=['kind=?']; args=[kind]
    if kind=='competitors' and 'country' not in f: f['country']=''
    for k,v in f.items():
        if k=='keyword': clauses.append('instr(keyword,?)>0'); args.append(normalize(v))
        else:
            col='grp' if k=='group' else k; clauses.append(col+'=?'); args.append(v.lower() if k=='country' else v)
    # Stable pagination without relying on SQLite JSON1 on 187.
    order='row_key' if kind=='alerts' else 'country,grp,device,keyword,row_key'
    rows=db.execute('SELECT payload FROM rank_views WHERE '+' AND '.join(clauses)+' ORDER BY '+order+' LIMIT ? OFFSET ?',(*args,limit+1,cursor))
    return [json.loads(r[0]) for r in rows]
