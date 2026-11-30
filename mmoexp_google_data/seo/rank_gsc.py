"""Optional FC27 breakdowns, using the base GSC final-day/late-revision contracts."""
import datetime as dt
import json
import re
from urllib.parse import quote

from .contracts import make_daily_context, normalize_keyword as normalize, source_day_ended
from .metrics import number
from .sources import path_expression
from .store import encode

# ISO 3166-1 alpha-3 from GSC -> Reino's alpha-2. Keep untracked markets, never pool them as 'other'.
COUNTRIES=dict(zip('gbr usa ita jpn deu esp fra bra mex nld aus pol prt rou sau kor can aut che bel irl nzl'.split(),
                   'gb us it jp de es fr br mx nl au pl pt ro sa kr ca at ch be ie nz'.split()))


def patterns(terms, maximum=3900):
    parts=[]; size=0
    for term in sorted(terms):
        part=r'\s+'.join(re.escape(word) for word in term.split())
        if len(part)>maximum: raise ValueError('GSC_QUERY_TOO_LONG')
        if size+len(part)+1>maximum and parts:
            yield r'(?i)^\s*(?:'+'|'.join(parts)+r')\s*$'; parts=[]; size=0
        parts.append(part); size+=len(part)+1
    if parts: yield r'(?i)^\s*(?:'+'|'.join(parts)+r')\s*$'


class DimensionSource:
    def __init__(self, name, request, config, clock=lambda:dt.datetime.now(dt.timezone.utc)):
        self.name,self.request,self.clock=name,request,clock
        self.timezone=config['timezone']; self.page_size=config.get('page_size',1000)
        self.url='https://www.googleapis.com/webmasters/v3/sites/'+quote(config['resource'],safe='')+'/searchAnalytics/query'

    def read_day(self, day, monitored, admit):
        dimensions={'gsc_country':['country'],'gsc_device':['device'],'gsc_query':['query','country']}[self.name]
        result={}
        for pattern in patterns({q for c,q in monitored}) if 'query' in dimensions else [None]:
            filters=[dict(dimension='page',operator='includingRegex',expression=path_expression('FC27'))]
            if pattern: filters.append(dict(dimension='query',operator='includingRegex',expression=pattern))
            offset=0
            while admit():
                body=dict(startDate=day,endDate=day,type='web',dataState='final',aggregationType='byPage',
                          dimensions=['date']+dimensions,rowLimit=self.page_size,startRow=offset,
                          dimensionFilterGroups=[dict(groupType='and',filters=filters)])
                rows=self.request('gsc',self.url,body).get('rows',[])
                for row in rows:
                    keys=row['keys']; values=dict(zip(dimensions,keys[1:]))
                    if keys[0]!=day or len(keys)!=1+len(dimensions): raise ValueError('GSC_DIMENSIONS')
                    if 'country' in values:
                        c=values['country'].lower(); values['country']=COUNTRIES.get(c,c)
                    if 'device' in values: values['device']=values['device'].lower()
                    if 'query' in values:
                        values['query']=normalize(values['query'])
                        if (values['country'],values['query']) not in monitored: continue
                    key=encode(values); clicks,impressions,position=(number(row[n]) for n in ('clicks','impressions','position'))
                    if key in result:
                        old=result[key]['metrics']; total=impressions+number(old['impressions'])
                        position=(position*impressions+number(old['position'])*number(old['impressions']))/total if total else 0
                        clicks+=number(old['clicks']); impressions=total
                    result[key]=dict(key=key,**values,metrics=dict(clicks=str(clicks),impressions=str(impressions),position=str(position)))
                if len(rows)<self.page_size: break
                offset+=len(rows)
            else: raise RuntimeError('GSC_BUDGET')
        return list(result.values())

    def collect(self, store, today, admit, *, deadline=None):
        context=make_daily_context(self.clock()); monitored=set()
        if self.name=='gsc_query':
            with store.db() as db:
                row=db.execute("SELECT value FROM settings WHERE key='reino_keywords'").fetchone()
            if row:
                monitored={(v['country'],normalize(v['keyword'])) for v in json.loads(row[0]).values() if not v['keyword_archived'] and v['enabled']}
            if not monitored:
                store.mark(self.name,'FC27',context.report_date,self.timezone,'partial',self.clock().isoformat(),'MONITORED_WORDS_UNAVAILABLE'); return
        for day,_ in store.slices(self.name,'FC27',context):
            if not admit(): break
            if not source_day_ended(day,self.timezone,self.clock()): continue
            try:
                rows=self.read_day(day,monitored,admit)
                store.ingest_page(self.name,'FC27',day,dict(rows=rows,next_cursor=None,source_timezone=self.timezone,
                    status='available' if rows else 'no_rows',quality={'data_state':'final'}),self.clock().isoformat())
            except Exception as exc:
                store.mark(self.name,'FC27',day,self.timezone,'failed',self.clock().isoformat(),'GSC_DIMENSION_UNAVAILABLE')
                if isinstance(exc,(OSError,RuntimeError)): break
