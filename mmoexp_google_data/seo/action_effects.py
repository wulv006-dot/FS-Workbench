"""Nightly action milestones, matched within country and device. No live provider access."""
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from statistics import median

from .contracts import normalize_keyword
from .rank_actions import ActionStore, action_day
from .rank_snapshot import median_bounds, shift
from .store import encode


def previous_results(root):
    from .snapshot import current, open_snapshot
    meta = current(root)
    if not meta:
        return {}
    db, _ = open_snapshot(root, meta['snapshot_id'])
    with closing(db):
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='rank_views'").fetchone():
            return {}
        return {key:json.loads(raw) for key,raw in db.execute("SELECT row_key,payload FROM rank_views WHERE kind='action-effects'")}


def word_changes(records, action, actions, device, end):
    # Match each word to itself; missing/censored medians cannot establish a numerical change.
    day=action['date']; start=shift(day,-7); follow=shift(end,-7)
    groups=defaultdict(set); pairs=defaultdict(lambda: [{},{}])
    for observed,key,row in records:
        if observed<start or observed>=end: continue
        groups[key].add(row['group'])
        slot=0 if observed<day else 1 if observed>=follow else None
        obs=row.get(device) or {}
        if slot is not None and obs.get('state')=='valid': pairs[key][slot][observed]=obs
    touched_groups={a['group'] for a in actions if a['group']}
    touched_words={a['keyword'] for a in actions if a['keyword']}
    changes={'treated':[],'control':[]}
    dates={cohort:[set(),set()] for cohort in changes}
    for word,(before,after) in pairs.items():
        if action['keyword']==word or action['group'] in groups[word]: cohort='treated'
        elif word not in touched_words and not groups[word]&touched_groups: cohort='control'
        else: continue
        dates[cohort][0].update(before); dates[cohort][1].update(after)
        if min(len(before),len(after))<3: continue
        b,upper=median_bounds(before.values()); e,top=median_bounds(after.values())
        if b is not None and b==upper and e is not None and e==top: changes[cohort].append(e-b)
    return changes['treated'],changes['control'],{k:list(map(len,windows)) for k,windows in dates.items()}


def calculate(db,today,actions,old):
    facts=defaultdict(list); actions_by_country=defaultdict(list); clicks=defaultdict(dict)
    partial=False
    def unavailable(a):
        put(db,a['id']+':unavailable',dict(action_id=a['id'],status='unavailable',source_date=today,
            country=a.get('country') if isinstance(a.get('country'),str) else '',days=None,device='',verdict=None))
    for a in actions:
        try:
            action_day(a['date'])
            if not all(isinstance(a[k],str) for k in ('country','group','keyword')): raise ValueError('INVALID_ACTION')
            actions_by_country[a['country']].append(a)
        except (KeyError,ValueError,TypeError,OverflowError):
            partial=True; unavailable(a)
    for day,raw in db.execute("SELECT source_date,payload FROM facts WHERE game='FC27' AND source='reino' ORDER BY source_date"):
        r=json.loads(raw)
        if r['country'] in actions_by_country: facts[r['country']].append((day,normalize_keyword(r['keyword']),r))
    for country,day,raw in db.execute("SELECT country,day,payload FROM rank_views WHERE kind='gsc'"):
        clicks[country][day]=json.loads(raw)['clicks']
    for country,peers in actions_by_country.items():
        for a in peers:
            try:
                results=list(milestones(today,a,peers,facts[country],clicks[country],old))
            except (KeyError,TypeError,ValueError,AttributeError,OverflowError):
                partial=True; unavailable(a); continue
            for key,row in results: put(db,key,row)
    return 'partial' if partial else 'available'


def milestones(today,a,peers,records,traffic,old):
    country,day=a['country'],a['date']
    def week(end):
        samples=[traffic.get(shift(end,-i)) for i in range(1,8)]
        return sum(samples) if None not in samples else None
    for days in (14,28):
        end=shift(day,days)
        if end>today: continue
        for device in ('mobile','desktop'):
            key=f"{a['id']}:{days}:{device}"; prior=old.get(key,{})
            baseline=week(day)
            if baseline is None: baseline=old.get(f"{a['id']}:14:{device}",{}).get('clicks_before')
            after=week(end)
            if after is None: after=prior.get('clicks_after')
            row=dict(prior)
            if prior.get('verdict') is None or 'valid_days' not in prior:
                treated,control,valid_days=word_changes(records,a,peers,device,end)
                t=median(treated) if treated else None; c=median(control) if control else None
                diff=t-c if t is not None and c is not None else None
                row.update(action_id=a['id'],source_date=end,days=days,device=device,country=country,
                           status='insufficient_data' if diff is None else 'available',valid_days=valid_days,
                           treated_count=len(treated),control_count=len(control),treated_change=t,control_change=c,difference=diff,
                           verdict=None if diff is None else '有效' if diff<=-2 else '变差' if diff>=2 else '无明显变化')
            row.update(clicks_before=baseline,clicks_after=after,click_change=after-baseline if after is not None and baseline is not None else None)
            yield key,row


def put(db,key,row):
    db.execute('INSERT INTO rank_views VALUES (?,?,?,?,?,?,?,?)',
               ('action-effects',row['source_date'],row['country'],'',row['device'],'',key,encode(row)))


def freeze(db,root,control_root,today):
    if not control_root: return 'not_configured'
    db.execute('SAVEPOINT action_projection')
    old={}
    try:
        old=previous_results(root)
        actions=ActionStore(control_root).rows(for_evaluation=True)
        if old and not actions: raise ValueError('ACTION_LEDGER_MISSING')
        return calculate(db,today,actions,old) if actions else 'available'
    except (OSError,sqlite3.Error,KeyError,ValueError,TypeError,AttributeError,OverflowError):
        db.execute('ROLLBACK TO action_projection')
        for key,row in old.items(): put(db,key,row)
        return 'unavailable'
    finally:
        db.execute('RELEASE action_projection')
