"""Daily evidence rules over frozen facts, independently of AI."""
import datetime as dt
from decimal import Decimal
from .metrics import number


def evaluate(history):
    usable = [r for r in history if r['metrics'].get('gsc') is not None][-14:]
    if len(usable) < 14 or any((dt.date.fromisoformat(b['source_date'])-dt.date.fromisoformat(a['source_date'])).days != 1 for a,b in zip(usable,usable[1:])):
        return [dict(kind='insufficient_comparable_history', message='暂缺连续14个完整GSC源日，不判断搜索下跌。')]
    previous = sum((number(r['metrics']['gsc']['clicks']) for r in usable[:7]), Decimal(0))
    current = sum((number(r['metrics']['gsc']['clicks']) for r in usable[7:]), Decimal(0))
    if previous >= 100 and previous-current >= 30 and (current-previous)/previous <= Decimal('-.2'):
        return [dict(kind='click_decline', message='最近7个可比源日的搜索点击下降，建议优先检查主要页面。',
                     previous_clicks=str(previous), current_clicks=str(current), change=str((current-previous)/previous),
                     evidence_start=usable[0]['source_date'], evidence_end=usable[-1]['source_date'])]
    return []


def rank_alert(rule, row, dates, before, after):
    return dict(rule=rule, country=row.get('country'), group=row.get('group'), keyword=row.get('keyword'),
                keyword_id=row.get('keyword_id'), device=row.get('device'), evidence_dates=dates,
                before=before, after=after, owner='SEO 负责人')


def rank_changes(row, history, previous, current):
    """Only act on today's valid result. A shallow miss cannot establish a Top10 exit."""
    from collections import Counter
    from urllib.parse import urlsplit
    if row['state']!='valid' or row.get('keyword_archived'): return []
    today=dt.date.fromisoformat(row['source_date'])
    def recent(n): return [r for r in history if (today-dt.date.fromisoformat(r['source_date'])).days<n and r['state']=='valid']
    week=recent(7); alerts=[]
    hits=[r for r in week[:-2] if r['rank'] and r['rank']<=10]
    if (row['group'] in ('coins-core','coins-buy') and hits and len(week)>=3 and
        all(r['rank']>10 if r['rank'] else r['effective_depth']>=10 for r in week[-2:])):
        alerts.append(rank_alert('R1', row,[hits[-1]['source_date']]+[r['source_date'] for r in week[-2:]],hits[-1]['rank'],row['rank']))
    in_twenty=bool(row['rank'] and row['rank']<=20)
    just_out=bool((not row['rank'] and row['effective_depth']>=20 or (row['rank'] or 0)>20) and len(week)>=2 and 0<(week[-2]['rank'] or 0)<=20)
    if row['median_change_lower'] is not None and row['median_change_lower']>=3 and (in_twenty or just_out):
        after=row['median_7d'] if row['median_7d'] is not None else '≥'+str(row['median_7d_lower'])
        alerts.append(rank_alert('R2',row,[r['source_date'] for r in previous+current],row['previous_median'],after))
    valid=recent(14)
    if row['device']=='desktop' and len(valid)>=3 and all(r['url_kind']=='exact' for r in valid[-2:]):
        cutoff=dt.date.fromisoformat(valid[-2]['source_date'])-dt.timedelta(days=7)
        paths=Counter(urlsplit(r['url']).path for r in valid[:-2] if r['url_kind']=='exact' and r['source_date']>=cutoff.isoformat())
        top=paths.most_common(2); recent_paths=[urlsplit(r['url']).path for r in valid[-2:]]
        if top and (len(top)==1 or top[0][1]>top[1][1]) and top[0][0] not in recent_paths:
            dates=[r['source_date'] for r in valid[:-2] if r['source_date']>=cutoff.isoformat() and r['url_kind']=='exact' and urlsplit(r['url']).path==top[0][0]]
            alerts.append(rank_alert('R3',row,dates+[r['source_date'] for r in valid[-2:]],top[0][0],recent_paths))
    return alerts
