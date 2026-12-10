"""Local Chromium review. HOME_CANDIDATE may point to the full HTML from prepare_home_motion.py.

Only loopback is served. The view is an in-memory management collector replay, with a
synthetic role and navigation registry. HOME_EVIDENCE optionally retains measurements.
"""
from datetime import date, datetime, timedelta
from copy import deepcopy
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
from threading import Thread
from urllib.parse import urlsplit
import unittest

from playwright.sync_api import expect, sync_playwright

UI = Path(__file__).resolve().parents[1]
NATIVE = UI / 'modules/native'
MANAGEMENT = UI.parent / 'releases/fs-dashboard/management-november-20261103'
sys.path.insert(0, str(MANAGEMENT / 'tests'))
import test_management_facts as samples

VIEW = '/dashboard/management/config/api/view'
METRICS = '.metrics article strong'


def bundle(end):
    data = samples.collect(end)
    config = {'period':'2026-12', 'overview':{'games':[]}, 'models':{}}
    for p in data['projects']:
        config['overview']['games'].append(dict(profile=p['profile'], name=p['name'], grp=p['group'], owner=p['owner']))
        config['models'][p['profile']] = dict(l1=[dict(id='prof', val=100)], l2=[], weeks=[])
    assert data['targetVersion'] == samples.facts.fingerprint(config)
    return dict(config=config, facts=data)


def fixture_page():
    if os.environ.get('HOME_CANDIDATE'):
        return Path(os.environ['HOME_CANDIDATE']).read_bytes()
    css = '\n'.join(p.read_text('utf-8') for p in
                    (UI/'components/fs-motion.css', NATIVE/'home-multigame.css', NATIVE/'home-management.css'))
    js = '\n'.join(p.read_text('utf-8') for p in
                   (UI/'components/fs-motion.js', NATIVE/'home-motion-games.js', NATIVE/'home-motion-chart.js', NATIVE/'home-multigame.js'))
    policy = (NATIVE/'shell.js').read_text('utf-8').split('class LiveSummary')[0]
    return (f'<!doctype html><meta charset="utf-8"><style>{css}</style>' + (NATIVE/'home-multigame.html').read_text('utf-8') +
            '<button id="refresh"></button><script type="module">' + policy + js +
            'const check=mountMotionHome({signal:new AbortController().signal,policy:fsPeriodPolicy()});'
            'document.querySelector("#refresh").onclick=check;check()</script>').encode()


class HomeManagement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        page = fixture_page()
        runtime = (UI.parent/'releases/fs-dashboard/actual-profit-20261024/tests/fixtures/runtime.js').read_bytes()
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                path = urlsplit(self.path).path
                cls.requests.append(self.path)
                status, kind, body = 200, 'text/javascript', b''
                if path == '/dashboard/fs-home/':
                    kind, body = 'text/html', page
                elif path == VIEW:
                    status, kind = cls.code, 'application/json'
                    body = json.dumps(cls.view, ensure_ascii=False, separators=(',',':')).encode()
                elif path.endswith('/runtime.js'):
                    body = runtime
                elif path.endswith('/navigation.json'):
                    kind, body = 'application/json', b'{"schemaVersion":1,"tools":[],"sections":[]}'
                elif path.endswith('.css'):
                    kind, body = 'text/css', (UI/'tokens/fs-tokens.css').read_bytes()
                elif path.endswith('/range.json'):
                    status = 500
                self.send_response(status)
                self.send_header('Content-Type', kind + '; charset=utf-8')
                if os.environ.get('HOME_HTTP_ENCODING') == 'gzip' and 'gzip' in self.headers.get('Accept-Encoding',''):
                    body = gzip.compress(body)
                    self.send_header('Content-Encoding','gzip')
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'public, max-age=3600' if path.endswith(('.js','.css')) else 'no-store')
                if path == '/__auth/verify':
                    self.send_header('X-Auth-User','fixture')
                    self.send_header('X-Auth-Groups','dashboard')
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *args):
                pass
        cls.server = ThreadingHTTPServer(('127.0.0.1',0), Handler)
        Thread(target=cls.server.serve_forever,daemon=True).start()
        cls.url = f'http://127.0.0.1:{cls.server.server_port}/dashboard/fs-home/'
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(channel='chrome', headless=True)
        cls.metrics = []

    @classmethod
    def tearDownClass(cls):
        if os.environ.get('HOME_EVIDENCE'):
            (Path(os.environ['HOME_EVIDENCE'])/'timings.json').write_text(
                json.dumps(dict(browser=cls.browser.version, samples=cls.metrics), indent=2), encoding='utf-8')
        cls.browser.close()
        cls.pw.stop()
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        cls = type(self)
        cls.requests, cls.code, cls.view = [], 200, bundle('2026-12-09')
        self.context = self.browser.new_context(viewport=dict(width=1440,height=960))
        self.page = self.context.new_page()
        self.errors = []
        self.page.on('pageerror', lambda e:self.errors.append(str(e)))
        self.page.clock.set_fixed_time(datetime(2026,12,10,12,tzinfo=samples.facts.SH))

    def tearDown(self):
        self.context.close()
        self.assertEqual(self.errors, [])
        self.assertFalse(any('range.json' in path for path in self.requests))

    def test_selections(self):
        for n in (3,5,9):
            end = date(2026,12,n)
            type(self).view = bundle(end.isoformat())
            self.page.goto(self.url)
            for profile in samples.PROFILES:
                key = 'ALL' if profile == 'MMOEXP' else profile
                self.page.locator(f'[data-game-seg] [data-range="{key}"]').click()
                for name, first in [('yesterday',end), ('week',end-timedelta(days=6)), ('month',end.replace(day=1))]:
                    self.page.locator(f'[data-range-seg] [data-range="{name}"]').click()
                    rev, orders, profit, margin = samples.amounts(profile,first.isoformat(),end.isoformat())
                    money = lambda v: ('-' if v<0 else '') + f'${abs(v):,.2f}'
                    expected = (money(rev), f'{orders:,}', money(profit), f'{margin:.2f}%')
                    for i, value in enumerate(expected):
                        expect(self.page.locator(METRICS).nth(i)).to_have_attribute('aria-label',value)
                    if name == 'month' and key != 'ALL':
                        expect(self.page.locator('[data-goal-actual]')).to_have_attribute('aria-label',money(profit))
                    if key == 'ALL':
                        expect(self.page.locator('[data-refund]')).to_have_text('全站退款 '+money(orders/4))
                        subtotal = sum(samples.amounts(k,end.replace(day=1).isoformat(),end.isoformat())[2] for k in samples.HOT)
                        expect(self.page.locator('[data-goal-actual]')).to_have_attribute('aria-label',money(subtotal))
                    else:
                        expect(self.page.locator('[data-refund]')).to_be_hidden()
                    daily = samples.amounts(profile,end.isoformat(),end.isoformat())[2]
                    expect(self.page.locator('[data-read-value]')).to_have_attribute('aria-label',money(daily))
            self.assertEqual(sum(p.startswith(VIEW+'?period=2026-12') for p in self.requests), (3,5,9).index(n)+1)

    def test_cutoffs_denial_and_failure(self):
        type(self).view = bundle('2026-12-05')
        self.page.goto(self.url+'?game=AION2&range=month')
        expect(self.page.locator('[data-capsule-text]')).to_have_text('数据截至 12-05')
        for code, message in [(403,'需要经营管理台查看权限'), (503,'读取失败（HTTP 503）')]:
            type(self).code = code
            self.page.locator('[data-refresh]').click()
            expect(self.page.locator('[data-capsule-text]')).to_have_text(message)
            expect(self.page.locator(METRICS).first).to_have_attribute('aria-label','—')
            expect(self.page.locator('[data-goal-actual]')).to_have_attribute('aria-label','—')
        type(self).code, type(self).view = 200, bundle('2026-11-30')
        self.page.clock.set_fixed_time(datetime(2026,12,1,12,tzinfo=samples.facts.SH))
        self.requests.clear()
        self.page.goto(self.url+'?game=FC27&range=month')
        expect(self.page.locator('.metric small').first).to_have_text('本月刚开始，昨天属于上月')
        expect(self.page.locator('[data-goal-prev]')).to_have_attribute('href',
            '/dashboard/analytics/?mode=business&b_profile=FC27&b_range=custom&b_start=2026-11-01&b_end=2026-11-30')
        expect(self.page.locator('[data-fc-detail]')).to_be_visible()
        self.page.locator('[data-range-seg] [data-range="yesterday"]').click()
        for key, profit in [('FC27','$20.50'), ('ALL','$518.00')]:
            self.page.locator(f'[data-game-seg] [data-range="{key}"]').click()
            expect(self.page.locator('[data-read-date]')).to_have_text('2026-11-30')
            expect(self.page.locator('[data-read-value]')).to_have_attribute('aria-label',profit)
            expect(self.page.locator('[data-chart-status]')).to_be_empty()
        self.assertEqual([p for p in self.requests if p.startswith(VIEW)], [VIEW+'?period=2026-12'])

    def test_navigation_timing(self):
        # One fresh browser cache per pair. Mark a painted, nonempty four-card group.
        data = self.view['facts']
        for i in range(17):
            project = deepcopy(data['projects'][0])
            project.update(profile=f'FIXTURE_{i:02}', name=f'Synthetic game {i+1}')
            data['projects'].append(project)
            self.view['config']['overview']['games'].append(dict(profile=project['profile'],name=project['name'],grp='test',owner='test'))
            self.view['config']['models'][project['profile']] = self.view['config']['models']['FC27']
        data['targetVersion'] = samples.facts.fingerprint(self.view['config'])
        self.context.close()
        self.context = self.browser.new_context(viewport=dict(width=1440,height=960))
        self.page = self.context.new_page()
        self.page.add_init_script("Date.now = () => Date.parse('2026-12-10T12:00:00+08:00')")
        probe = """new MutationObserver((_, observer)=>{
          const cards=[...document.querySelectorAll('.metrics article strong')];
          if(cards.length===4 && cards.every(c=>c.getAttribute('aria-label') && c.getAttribute('aria-label')!=='—')){
            observer.disconnect(); requestAnimationFrame(()=>requestAnimationFrame(()=>{
              window.dataPaint=performance.mark('home-visible-data').startTime;
            }));
          }
        }).observe(document,{subtree:true,attributes:true,childList:true});"""
        self.page.add_init_script(probe)
        for device in ('desktop','mobile-4G'):
            if device == 'mobile-4G':
                self.context.close()
                self.context = self.browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
                self.page = self.context.new_page()
                self.page.add_init_script(probe)
                self.page.add_init_script("Date.now = () => Date.parse('2026-12-10T12:00:00+08:00')")
                cdp = self.context.new_cdp_session(self.page)
                cdp.send('Network.enable')
                cdp.send('Network.emulateNetworkConditions',dict(offline=False,latency=40,
                    downloadThroughput=4_000_000/8, uploadThroughput=2_000_000/8))
            for cache in ('cold','warm'):
                type(self).requests=[]
                self.page.goto(self.url)
                self.page.wait_for_function('Number.isFinite(window.dataPaint)')
                ms = round(self.page.evaluate('window.dataPaint'), 1)
                self.assertGreater(ms, 0)
                reads = sum(p.startswith(VIEW+'?') for p in self.requests)
                self.assertEqual(reads,1)
                result = dict(device=device,cache=cache,ms=ms,view=reads,totalHTTP=len(self.requests),
                              encoding=os.environ.get('HOME_HTTP_ENCODING','identity'), projects=len(data['projects']),
                              payloadBytes=len(json.dumps(self.view,ensure_ascii=False,separators=(',',':')).encode()))
                self.metrics.append(result)
                print(json.dumps(result))
                if os.environ.get('HOME_EVIDENCE') and cache == 'warm':
                    self.page.screenshot(path=str(Path(os.environ['HOME_EVIDENCE'])/(device+'.png')))
        for result in self.metrics:
            with self.subTest(result=result):
                self.assertLessEqual(result['ms'],1500 if result['cache']=='cold' else 500)


if __name__ == '__main__':
    unittest.main(verbosity=2)
