"""Local-only fixture for the Playwright check. No provider, FS session or real data."""
import datetime as dt
import json
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from mmoexp_google_data.seo import snapshot, web
from mmoexp_google_data.seo.contracts import make_daily_context
from mmoexp_google_data.seo.store import Store


def seed(root):
    store=Store(root); ctx=make_daily_context(dt.datetime.fromisoformat('2026-11-30T03:20:00+08:00'))
    with store.db() as db:
        def fact(source,day,key,payload):
            db.execute('INSERT INTO facts VALUES (?,?,?,?,?)',(source,'FC27',day,key,json.dumps(payload)))
        for i in range(18):
            day=(dt.date(2026,11,13)+dt.timedelta(days=i)).isoformat()
            if i==10: continue
            for country in ('de','gb','it'):
                for g,base in [('coins-core',3),('coins-buy',6),('coins-platform',12),('coins-cheap',15),('points-items',17)]:
                    if country=='gb' and g=='points-items':
                        continue
                    word=country+' fixture '+g; rank=base+i%3
                    competitors=[dict(brand='Fixture A',domain='a.example',rank=1,rank_abs=1,known=True),dict(brand='Fixture B',domain='b.example',rank=5,rank_abs=5,known=True)]
                    if i==17: competitors.append(dict(brand='new.example',domain='new.example',rank=8,rank_abs=8,known=False))
                    m=dict(state='valid',rank=rank,rank_abs=rank+1,effective_depth=20,url='https://www.mmoexp.com',url_kind='root_only',competitors=competitors)
                    d=dict(m,rank=rank+1,url='https://www.mmoexp.com/Fc-27/Coins.html',url_kind='exact')
                    if i==17 and country=='de' and base==12: m=dict(state='failed',rank=None,rank_abs=None,effective_depth=0,competitors=[],url=None,url_kind='none')
                    fact('reino',day,word,dict(country=country,group=g,keyword=word,keyword_archived=False,mobile=m,desktop=d))
                fact('gsc_country',day,country,dict(country=country,metrics=dict(clicks=5+i%4,impressions=200+i*8)))
            fact('gsc',day,'all',dict(metrics=dict(clicks=32+i,impressions=500+8*i,position=8)))
            fact('ga4',day,'all',dict(metrics=dict(sessions=24+i,engagedSessions=18,ecommercePurchases=3)))
            if day<ctx.report_date:
                fact('admin',day,'all',dict(metrics=dict(admin_customer_price_usd='20')))
        fact('calendar','2026-11-28','event',dict(title='夹具活动日',event_date='2026-11-24'))
    from mmoexp_google_data.seo.rank_actions import ActionStore
    from mmoexp_google_data.seo.ai_policy import Actor
    ActionStore(root/'control').append(dict(country='de',date='2026-11-16',group='coins-buy',keyword='',page='/fixture',owner='SEO',action_type='夹具',note=''),0,Actor('fixture',('FC27',),True))
    candidate,manifest=snapshot.build(store,ctx,['gsc','ga4','admin','calendar','reino'],control_root=root/'control')
    snapshot.publish_once(store.root,candidate,manifest)


if __name__=='__main__':
    # Node owns the temporary directory and removes it after the child has exited.
    root=Path(sys.argv[1]); seed(root)
    def authenticate(cookie,method,path):
        if cookie=='fixture=editor' or (cookie=='fixture=viewer' and method=='GET'): return 200,'fixture'
        return 403,None
    with ThreadingHTTPServer(('127.0.0.1',0),web.Handler) as server:
        server.application=web.Application(root,root/'control',authenticate)
        print(server.server_port,flush=True);server.serve_forever()
