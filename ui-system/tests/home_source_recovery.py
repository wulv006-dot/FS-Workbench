"""Chromium replay through the real read-only snapshot store; optional staged full homepage."""
from datetime import datetime, timedelta
from contextlib import nullcontext
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys
import time
from urllib.parse import parse_qs, urlsplit
from unittest.mock import Mock, patch

from playwright.sync_api import expect, sync_playwright

UI = Path(__file__).resolve().parents[1]
NATIVE = UI/'modules/native'
SOURCE = UI.parent/'releases/fs-dashboard/fc-detail-analytics-20261012/source'
sys.path.insert(0, str(SOURCE))
from fc_detail import FCDetails
from home_snapshot import BJ, DETAIL_FILTERS, periods, selector, signature
from home_closed_store import read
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
            with patch('home_closed_store.read', side_effect=lambda path,params,rev,**kw:read(path,params,rev,self.at,**kw)):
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
            runtime=UI.parent/'releases/fs-dashboard/actual-profit-20261024/tests/fixtures/runtime.js'
            data=runtime.read_bytes().replace(b'\r\n',b'\n')
            assert hashlib.sha256(data).hexdigest() in path.path
            return route.fulfill(content_type='text/javascript',body=data)
        if path.path=='/__auth/verify':
            return route.fulfill(status=200,headers={'X-Auth-User':'fixture','X-Auth-Groups':'dashboard'})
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
        for path in (UI/'components/fs-motion.js',NATIVE/'g1/home-motion-chart.js',NATIVE/'home-motion-platforms.js',NATIVE/'home-motion.js'):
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


def check_order_recovery(browser, candidate):
    from home_runtime import Sources, Timings, YieldSlot
    from home_worker import run
    repo = UI.parent
    for path in (SOURCE.parent/'tests',repo/'order_global_session_20261021',repo/'fs_transaction_snapshot_20260930',
                 repo/'releases/fs-dashboard/shipping-profit-20261024/source',
                 repo/'releases/fs-dashboard/dashboard-refresh-20261025/source'):
        sys.path.insert(0,str(path))
    from order_http import OrderHTTP
    from test_home_snapshot import offline_order_response
    for case in ('login_redirect_302','login_redirect_307','login_form',403,503,'timeout'):
        with TemporaryDirectory() as directory:
            f=Fixture(browser,directory,candidate)
            for period in ('today','week','month'): f.publish(period,'detail')
            for period in ('week','month','yesterday'): f.publish(period,'main')
            f.publish('month','goal')
            f.visit()
            f.page.locator('[data-range="month"]').click()
            f.ready('month')
            expect(f.page.locator('#orders')).to_have_text('11')
            # Pass the response through Order -> native reader -> worker -> SQLite -> actual page refresh.
            reader=offline_order_response(case)
            native=Sources.__new__(Sources)
            native.session=Mock()
            native.timing=Timings()
            native.config=f.range.config
            def summary(profile,dates,when):
                return native.order_call('','',[dict(key='range',gid='1322',start=dates[0]+' 00:00',
                                                      end=dates[1]+' 12:26')],210)
            source=Mock()
            source.summary.side_effect=summary
            source.capture.side_effect=native.capture if case=='login_form' else YieldSlot('end_of_summary_fixture')
            def shipping_only(admin,q,config,*,shipping_reader,**kwargs):
                return shipping_reader(q['period'])
            with patch('home_runtime.admit',return_value=float('inf')),patch('home_runtime.range_idle'), \
                 patch('home_runtime.signal'),patch('home_runtime.order_slot',nullcontext), \
                 patch('fc_detail_reader.collect',shipping_only),patch.dict(sys.modules,fs_order_client=Mock()), \
                 patch.object(OrderHTTP,'from_order_session',return_value=reader):
                try: run(f.root,f.range.config,source,Mock(),f.at,lambda:None)
                except YieldSlot as exc: assert str(exc)=='end_of_summary_fixture'
            f.page.locator('#refresh').click()
            cards=f.page.locator('.metrics article strong')
            if case in (503,'timeout'):
                expect(f.page.locator('[data-period]')).to_contain_text('已过期')
                expect(f.page.locator('[data-goal-status]')).to_contain_text('过期快照')
                for field in ('[data-period]','[data-goal-status]'):
                    expect(f.page.locator(field)).to_contain_text('2026-12-31 23:43')
                expect(f.page.locator('[data-goal-actual]')).to_have_attribute('aria-label','$14,902.54')
                assert [c.get_attribute('aria-label') for c in cards.all()]==['$20.09','$100.50','19.99%','11']
                expect(f.page.locator('#orders')).to_have_text('11')
            else:
                message='当前账号无此来源权限' if case==403 else 'Order 来源登录已失效，需要重新登录'
                for field in ('#status','[data-period]','[data-goal-status]'):
                    expect(f.page.locator(field)).to_contain_text(message)
                for field in ('#orders','#revenueUsd','#newCustomers'):
                    expect(f.page.locator(field)).to_have_text('—')
                for field in [*cards.all(),f.page.locator('[data-goal-actual]')]:
                    expect(field).to_have_attribute('aria-label','—')
                    expect(field).to_have_text('—')
            if case=='login_form':
                for field in ('[data-platform-status]','[data-chart-status]'):
                    expect(f.page.locator(field)).to_contain_text(message)
                expect(f.page.locator('[data-platform-rows] .platform-row:visible')).to_have_count(0)
                expect(f.page.locator('[data-retry-fc]')).to_be_hidden()
            else:
                expect(f.page.locator('[data-platform-status]')).to_contain_text('平台毛利有值')
            assert not f.forbidden and not f.range.jobs
            print(case, f.page.locator('[data-period]').inner_text(), f.page.locator('#status').inner_text())
            if case=='login_redirect_307':
                # A dashboard access denial still takes the shell's original account/session path.
                f.page.route('**/range.json?**',lambda route:route.fulfill(status=403,body='Forbidden'))
                f.page.locator('#refresh').click()
                expect(f.page.locator('#status')).to_contain_text('当前账号未获授权')
                expect(f.page.locator('#status a')).to_have_text('重新登录')
            f.page.close()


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
        if candidate:
            check_order_recovery(browser,candidate)
        browser.close()


if __name__=='__main__':
    measure(Path(sys.argv[1]) if len(sys.argv)>1 else None)
