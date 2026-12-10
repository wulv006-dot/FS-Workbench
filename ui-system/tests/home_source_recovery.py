"""Chromium replay through the real read-only snapshot store; optional staged full homepage."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys
import time
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

UI = Path(__file__).resolve().parents[1]
NATIVE = UI/'modules/native'
SOURCE = UI.parent/'releases/fs-dashboard/fc-detail-analytics-20261012/source'
sys.path.insert(0, str(SOURCE))
from fc_detail import FCDetails
from home_snapshot import BJ, DETAIL_FILTERS, periods, read, selector, signature
from home_worker import Publications
from home_runtime import summary_projection


class Fixture:
    def __init__(self, browser, directory, candidate=None):
        self.at = datetime(2026,12,31,23,58,tzinfo=BJ)
        self.root = Path(directory)/'fc-home'
        self.store = Publications(self.root)
        self.range = FCDetails(None,Path(directory)/'fc-detail')
        self.revision = signature(self.range.config)
        self.page = browser.new_page()
        self.requests, self.forbidden = [], []
        self.candidate = candidate
        self.page.clock.set_fixed_time(self.at)
        self.page.route('**/*', self.serve)

    def publish(self, name, part, values=None, version='v1', missing=None, platform_shipping=None):
        lo, hi = periods(self.at)[name]
        cutoff = (self.at-timedelta(minutes=15)).strftime('%Y-%m-%d %H:%M') if hi == self.at.date().isoformat() else (
            datetime.fromisoformat(hi)+timedelta(days=1)).strftime('%Y-%m-%d 00:00')
        span = dict(start=lo+' 00:00',end=cutoff)
        q = dict(start=lo,end=hi,profile='FC27' if part!='main' else 'MMOEXP',grain='day',
                 contractId='admin-paid-order-labelled-supplement-v3-scope-repeat',period=span)
        if part == 'detail':
            if name=='today':
                q.update(start=span['start'],end=cutoff[:13]+':00',grain='hour')
            data={}
            for k, value in (values or {'all':600,'PS':100,'XBOX':200,'PC':300}).items():
                if k==missing: continue
                subtotal = (platform_shipping or {}).get(k, dict(total_rows=3,unassigned_rows=0,
                    assigned_rows=3 if k=='all' else 1,assigned_gross_profit_cny=None if k=='all' else value,
                    reason='missing_shipping_money' if value is None else None))
                data[k]=dict(query=dict(q,platform=k,**DETAIL_FILTERS),snapshot_id=version,source_period=span,
                             contractId='fc27-detail-analytics-v1',coverage={'paid_complete':True},
                             fc_dashboard=dict(contractId='fc-dashboard-category-v1-20261106',
                                               coverage={'status':'available' if value is not None else 'partial'},
                                               platform_shipping=subtotal,
                                               totals={'gross_profit_cny':value},trend=[{'date':lo,'gross_profit_cny':600}]))
        else:
            def metric(v,u): return dict(value=v,unit=u,status='available')
            a=dict(status='available',period=span,currency='USD',normalisedScope='all-websites',
                   capturedAt=cutoff,filters={'site':'','pay_status':1},
                   metrics={'revenueUsd':metric(74550,'USD'),'orders':metric(1000,'orders')},
                   dimensions={'channels':[{'code':'www.mmoexp.com','orders':11,'revenueUsd':100.5}]})
            o=dict(status='available',period=span,currency='USD',normalisedScope='all-websites',
                   capturedAt=cutoff,metrics={'profitMarginPct':metric(19.99,'percent')})
            data=summary_projection(q,a,o)
        self.store.publish(selector(name,part,self.at,self.revision),data,self.at-timedelta(minutes=8))

    def serve(self, route):
        path=urlsplit(route.request.url)
        q=parse_qs(path.query)
        if path.path=='/dashboard/fs-home/':
            return route.fulfill(content_type='text/html',body=(self.candidate or NATIVE/'home-motion.html').read_text('utf-8'))
        if path.path.endswith('/range.json'):
            if 'home' not in q:
                self.forbidden.append(q)
                return route.fulfill(status=500,json={'error':'upstream_on_home_read'})
            self.requests.append((q['home'][0],q['part'][0]))
            # Freeze the Beijing clock, including rollovers, while retaining the service's router and contract digest.
            with patch('home_snapshot.read',side_effect=lambda path,params,rev:read(path,params,rev,self.at)):
                code,body=self.range.get(q)
            return route.fulfill(status=code,json=body)
        if path.path.endswith('/targets'):
            return route.fulfill(json={'period':q['period'][0],'models':{'FC27':{'l1':[{'id':'prof','val':99999}]}}})
        if path.path.endswith('/today.json'):
            lo=self.at.strftime('%Y-%m-%d'); span={'start':lo+' 00:00','end':lo+' 12:01'}
            src=dict(status='available',period=span,currency='USD',metrics={})
            src['dimensions']={'channels':[{'code':'www.mmoexp.com','orders':11,'revenueUsd':100.5}]}
            return route.fulfill(json=dict(date=lo,period=span,currency='USD',metricScope='ALL_WEBSITES',timezone='Asia/Shanghai',
                status='available',supplement=src,source={**src,'metrics':{'profitMarginPct':{'value':19.99,'status':'available'}}}))
        if path.path.endswith('/runtime.js'):
            return route.fulfill(content_type='text/javascript',body="""
export const lifecycle=()=>({}), moduleAvailable=async()=>true;
export const sessionIdentity=async()=>({name:'fixture',groups:[],role:'member'});
export const protectedRead=(uri,opts)=>fetch(uri,opts);
""")
        if path.path.endswith('/navigation.json'):
            return route.fulfill(json={'schemaVersion':1,'tools':[],'sections':[]})
        if path.path.endswith('/metrics.js'):
            return route.fulfill(content_type='text/javascript',body="window.FSHomeMetrics={beijingDate:()=>new Date(Date.now()+28800000).toISOString().slice(0,10)}")
        return route.fulfill(content_type='text/javascript' if path.path.endswith('.js') else 'text/css', body='')

    def visit(self):
        self.page.goto('http://home.test/dashboard/fs-home/')
        if self.candidate:
            return
        shell=(NATIVE/'shell.js').read_text('utf-8')
        self.page.add_script_tag(content=shell[:shell.index('import {lifecycle')])
        self.page.add_script_tag(content=shell[shell.index('function fsMainSite('):shell.index('const $=id')])
        for path in (UI/'components/fs-motion.js',NATIVE/'home-motion-chart.js',NATIVE/'home-motion-platforms.js',NATIVE/'home-motion.js'):
            self.page.add_script_tag(content=path.read_text('utf-8'))
        self.page.evaluate("""() => {
          window.session=new AbortController();
          window.refreshHome=mountMotionHome({signal:session.signal,policy:fsPeriodPolicy(),mainSite:fsMainSite,halt:()=>session.abort()});
          refreshHome();
        }""")

    def ready(self, preset):
        lo,hi = periods(self.at)[preset]
        cutoff = (self.at-timedelta(minutes=15)).strftime('%Y-%m-%d %H:%M') if hi==self.at.date().isoformat() else (
            datetime.fromisoformat(hi)+timedelta(days=1)).strftime('%Y-%m-%d 00:00')
        expect(self.page.locator('[data-chart-period]')).to_contain_text(lo+' 00:00 至 '+cutoff)
        expect(self.page.locator('[data-platform-period]')).to_contain_text(lo+' 00:00 至 '+cutoff)
        expect(self.page.locator('[data-period]')).to_have_attribute('data-period',lo if lo==hi else lo+' 至 '+hi)
        expect(self.page.locator('[data-platform-status]')).to_contain_text('平台毛利有值')
        expect(self.page.locator('[data-goal-actual]')).to_have_attribute('aria-label','$14,902.54')
        expect(self.page.locator('[data-goal-status]')).to_contain_text('距来源截止 15 分钟，快照发布于 8 分钟前')
        cards=self.page.locator('.metrics article strong')
        assert [c.get_attribute('aria-label') for c in cards.all()]==['$20.09','$100.50','19.99%','11']
        assert not self.forbidden, self.forbidden
        assert not self.range.jobs


def measure(candidate=None):
    with TemporaryDirectory() as directory,sync_playwright() as pw:
        browser=pw.chromium.launch(channel='chrome',headless=True)
        f=Fixture(browser,directory,candidate)
        for preset in ('today','week','month'): f.publish(preset,'detail')
        for preset in ('week','month','yesterday'): f.publish(preset,'main')
        f.publish('month','goal')
        elapsed = {preset:[] for preset in ('today','week','month')}
        for i in range(5):
            f.requests.clear()
            for preset,times in elapsed.items():
                start=time.perf_counter()
                if preset=='today': f.visit()
                else: f.page.locator('[data-range="'+preset+'"]').click()
                f.ready(preset)
                times.append(round(time.perf_counter()-start,3))
                assert f.requests.count((preset,'detail'))==1, f.requests
        for preset,times in elapsed.items():
            print(preset,times,'seconds; snapshot age 480 s')
        browser.close()


if __name__=='__main__':
    measure(Path(sys.argv[1]) if len(sys.argv)>1 else None)
