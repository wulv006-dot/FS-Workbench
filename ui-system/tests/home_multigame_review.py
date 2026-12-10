"""Chromium review of the multi-game home (prepare_home_motion.py --multigame).

Snapshot reads go through #1544's real FCDetails router and read-only SQLite store; the
management view, the not-yet-published G0-2 parts and failures are routed fixtures.
Run directly: python ui-system/tests/home_multigame_review.py
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit
import json
import sys
import unittest

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from home_source_recovery import Fixture, NATIVE, UI  # noqa: E402  (also puts the snapshot sources on sys.path)
from home_runtime import summary_projection  # noqa: E402
from home_snapshot import periods  # noqa: E402

DAY = '2026-12-31'
# Adds up to the main snapshot's all-site total ($74,550.00) to the cent.
GAMES = [{'adminGameId': 1327, 'name': 'FC 27', 'orders': 400, 'revenueUsd': 30000.0},
         {'adminGameId': 456, 'name': 'Diablo 4', 'orders': 300, 'revenueUsd': 20000.0},
         {'adminGameId': 506, 'name': 'RS', 'orders': 50, 'revenueUsd': 24550.0},
         {'adminGameId': 777, 'name': 'Zero', 'orders': 0, 'revenueUsd': 0.0}]
# These regressions were written for the #1544 cells; the rest of the page then fell back to
# 接入中 or the management view. Tests open further cells with Multigame.ready; the shipped
# table is reviewed in home_ready_review.py.
LEGACY_CELLS = ['ALL|yesterday|cards', 'ALL|week|cards', 'ALL|yesterday|ranking', 'ALL|week|ranking',
                'FC27|week|trend', 'ALL|month|goal', 'ALL|month|board']


def management(end='2026-12-30'):
    models = {k: {'l1': [{'id': 'prof', 'val': v}]} for k, v in
              (('FC27', 235600), ('POE2', 165600), ('D4', 135000), ('AION2', 25000), ('WOW_FOREVER', 9000))}
    def project(profile, rev, mar, prof, target):
        return {'profile': profile, 'name': profile, 'group': 'g', 'targets': {'prof': target},
                'month': {'dataScope': 'all-websites-v1', 'values': {'rev': rev, 'mar': mar, 'ord': 10, 'prof': prof}}}
    facts = {'contract': 'fs-management-daily-v2', 'dataScope': 'all-websites-v1', 'targetPeriod': '2026-12',
             'period': {'start': '2026-12-01', 'end': end, 'active': True, 'observed': int(end[-2:]), 'month_days': 31},
             'projects': [project('FC27', 400000.0, 30.0, 120000.0, 235600), project('D4', 300000.0, 50.0, 150000.0, 135000),
                          project('AION2', 14828.3, -28.85, -4277.96, 25000), project('POE2', 2000.0, 50.0, 1000.0, 165600),
                          project('WOW_FOREVER', 7000.0, 30.0, 2100.0, 9000), project('ROB_RUN', None, None, None, 3500)]}
    config = {'period': '2026-12', 'models': models}
    facts['targetVersion'] = target_version(config)
    return {'revision': 1, 'config': config, 'facts': facts}


def target_version(config):
    # The management page's targetVersion: SHA-256 of the key-sorted compact JSON of the config.
    import hashlib
    return hashlib.sha256(json.dumps(config, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


class Multigame(Fixture):
    """The #1544 fixture with the multi-game page, the management view and G0-2 parts."""
    def __init__(self, browser, directory, context=None):
        self.context = context
        super().__init__(browser, directory)
        self.extra, self.fail, self.delay, self.snapshot_reads, self.once = {}, {}, {}, [], {}
        self.view_delay, self.errors, self.view = 0, [], management
        self.cells = LEGACY_CELLS
        self.page.on('pageerror', lambda e: self.errors.append(str(e)))

    def serve(self, route):
        url = urlsplit(route.request.url)
        q = parse_qs(url.query)
        if url.path == '/dashboard/fs-home/':
            return route.fulfill(content_type='text/html; charset=utf-8', body=(NATIVE / 'g1/home-multigame.html').read_text('utf-8'))
        if url.path.endswith('/management/config/api/view'):
            if self.view_delay:
                self.page.wait_for_timeout(self.view_delay)
            return route.fulfill(json=self.view())
        if url.path.endswith('/range.json') and 'home' in q:
            key = (q['home'][0], q['part'][0], q['profile'][0])
            self.snapshot_reads.append(key)
            if key in self.once:
                status, body = self.once.pop(key)
                return route.fulfill(status=status, json=body)
            if key in self.fail:
                status, body = self.fail[key]
                return route.fulfill(status=status, json=body)
            if key in self.delay:
                self.page.wait_for_timeout(self.delay[key])
            if key in self.extra:
                return route.fulfill(json=self.extra[key])
        return super().serve(route)

    def visit(self, query=''):
        self.page.goto('https://home.test/dashboard/fs-home/' + query)
        for css in (UI / 'tokens/fs-tokens.css', UI / 'components/fs-ui.css', UI / 'components/fs-motion.css', NATIVE / 'home-multigame.css'):
            if css.exists():
                self.page.add_style_tag(content=css.read_text('utf-8'))
        shell = (NATIVE / 'shell.js').read_text('utf-8')
        self.page.add_script_tag(content=shell[:shell.index('import {lifecycle')])
        self.page.add_script_tag(content=shell[shell.index('function fsMainSite('):shell.index('const $=id')])
        for path in (UI / 'components/fs-motion.js', NATIVE / 'g1/home-motion-games.js', NATIVE / 'g1/home-motion-chart.js',
                     NATIVE / 'home-motion-platforms.js', NATIVE / 'g1/home-multigame.js'):
            self.page.add_script_tag(content=path.read_text('utf-8'))
        if self.cells is not None:
            self.page.evaluate('cells => {HOME_READY.clear(); cells.forEach(c => HOME_READY.set(c, "ready"));}', self.cells)
        self.page.evaluate("""() => {
          document.documentElement.dataset.fsMotion='off';
          window.session=new AbortController();
          window.refreshHome=mountMotionHome({signal:session.signal,policy:fsPeriodPolicy(),mainSite:fsMainSite,halt:()=>session.abort()});
          refreshHome();
        }""")

    def publish_main(self, name, games=GAMES):
        self.publish(name, 'main')
        if games is None:
            return
        # Add the games dimension the contract asks G0-2 to keep in `main`.
        from home_snapshot import selector
        import sqlite3
        from contextlib import closing
        key = selector(name, 'main', self.at, self.revision)
        with closing(sqlite3.connect(self.store.path)) as db, db:
            data = json.loads(db.execute('SELECT payload FROM snapshots WHERE selector=?', (key,)).fetchone()[0])
            data['profile']['supplement']['dimensions']['games'] = games
            db.execute('UPDATE snapshots SET payload=? WHERE selector=?', (json.dumps(data), key))

    def edit_snapshot(self, name, part, change):
        # Rewrite one published payload in the real store (as a malformed source would).
        from home_snapshot import selector
        import sqlite3
        from contextlib import closing
        key = selector(name, part, self.at, self.revision)
        with closing(sqlite3.connect(self.store.path)) as db, db:
            data = json.loads(db.execute('SELECT payload FROM snapshots WHERE selector=?', (key,)).fetchone()[0])
            change(data)
            db.execute('UPDATE snapshots SET payload=? WHERE selector=?', (json.dumps(data), key))

    def fc_envelope(self, period, start, end, grain, source, scale=1):
        # A G0-2 FC detail envelope for another range, built from the published week bundle.
        from unittest.mock import patch
        from home_closed_store import read
        q = {'mode': ['fc-detail'], 'profile': ['FC27'], 'home': ['week'], 'part': ['detail'], 'anchor': [self.at.strftime('%Y-%m-%d')]}
        with patch('home_closed_store.read', side_effect=lambda path,params,rev,**kw:read(path,params,rev,self.at,**kw)):
            _, body = self.range.get(q)
        body = json.loads(json.dumps(body))
        body['period'] = period
        for d in body['data'].values():
            d['query'].update(start=start, end=end, grain=grain)
            d['source_period'] = dict(source)
            totals = d['fc_dashboard']['totals']
            if totals.get('gross_profit_cny') is not None:
                totals['gross_profit_cny'] *= scale
            shipping = d['fc_dashboard'].get('platform_shipping') or {}
            if shipping.get('assigned_gross_profit_cny') is not None:
                shipping['assigned_gross_profit_cny'] *= scale
        return body

    def summary(self, period, profile, start, end, sales, rate, cutoff, currency='USD', part='summary', route=None, channels=None):
        span = {'start': start + ' 00:00', 'end': cutoff}
        q = dict(start=start, end=end, profile=profile, grain='day', period=span,
                 contractId='admin-paid-order-labelled-supplement-v3-scope-repeat')
        metric = lambda v, u: dict(value=v, unit=u, status='available')
        a = dict(status='available', period=span, currency=currency, normalisedScope='all-websites', capturedAt=cutoff,
                 filters={'site': '', 'pay_status': 1}, metrics={'revenueUsd': metric(sales, currency), 'orders': metric(42, 'orders')},
                 dimensions={'channels': channels if channels is not None else [
                     {'code': 'www.mmoexp.com', 'name': 'MMOEXP', 'orders': 40, 'revenueUsd': sales - 10},
                     {'code': 'www.iggm.com', 'name': 'IGGM', 'orders': 2, 'revenueUsd': 10.0}]})
        o = dict(status='available', period=span, currency='USD', normalisedScope='all-websites', capturedAt=cutoff,
                 metrics={'profitMarginPct': metric(rate, 'percent')})
        self.extra[(period, part, route or profile)] = dict(status='available', period=period, part=part, stale=False,
                                                         ageSeconds=480, sourceAgeSeconds=900, data=summary_projection(q, a, o))

    def open_before_mount(self, *cells):
        # The same cells as ready(), set before the page mounts: no earlier read is in flight.
        self.cells = self.cells + self.keys(*cells)

    def ready(self, *cells):
        self.page.evaluate('cells => cells.forEach(c => HOME_READY.set(c, "ready"))', self.keys(*cells))

    @staticmethod
    def keys(*cells):
        # part|range|profile → the page modules that document feeds.
        keys = []
        for cell in cells:
            part, range_, profile = cell.split('|')
            game = 'ALL' if part == 'main' else profile
            modules = {'main': ['cards', 'ranking'], 'detail': ['trend'],
                       'summary': ['cards'] + (['sites'] if profile != 'FC27' else []) + (['goal'] if range_ == 'month' else [])}[part]
            keys += [game + '|' + range_ + '|' + m for m in modules]
        return keys

    def cards(self):
        return [c.get_attribute('aria-label') for c in self.page.locator('.metrics article strong').all()]


class MultigameReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(channel='chrome', headless=True)
        expect.set_options(timeout=4000)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def fixture(self, browser=None):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        f = Multigame(browser or self.browser, folder.name)
        self.addCleanup(f.page.close)
        f.publish_main('yesterday'); f.publish_main('week')
        f.publish('week', 'detail')
        return f

    def test_default_is_all_yesterday_from_the_closed_main_snapshot(self):
        f = self.fixture()
        f.visit()
        expect(f.page.locator('[data-range="yesterday"]')).to_have_attribute('aria-pressed', 'true')
        expect(f.page.locator('[data-range="today"]')).to_have_count(0)
        expect(f.page.locator('.metrics article strong').nth(2)).to_have_attribute('aria-label', '$14,902.54')
        self.assertEqual(f.cards(), ['$74,550.00', '1,000', '$14,902.54', '19.99%'])
        self.assertIn('game=ALL&range=yesterday', f.page.url)
        expect(f.page.locator('[data-capsule-text]')).to_have_text('收口至 12-30')
        # 全站 ring: management overview sum (known projects only), not recomputed.
        expect(f.page.locator('[data-goal-actual]')).to_have_attribute('aria-label', '$268,822.04')
        expect(f.page.locator('[data-goal-status]')).to_contain_text('实绩覆盖 5/6 款 · 数据截至 12-30')
        # Contribution by sales from the same Admin reply; the rest last, zero-sales game not counted.
        rows = f.page.locator('[data-rank-rows] .bar-row')
        expect(rows).to_have_count(6)
        expect(rows.nth(0)).to_contain_text('FC27')
        expect(rows.last).to_contain_text('其他游戏（1 款）')
        expect(rows.nth(0)).to_contain_text('$30,000.00 · 40.2%')
        self.assertFalse(any(k[0] == 'today' or k[0] == 'month' for k in f.snapshot_reads), f.snapshot_reads)
        assert not f.forbidden and not f.range.jobs

    def test_url_session_invalid_and_retired_today(self):
        f = self.fixture()
        f.visit('?game=D4')
        expect(f.page.locator('[data-game-seg] [data-range="D4"]')).to_have_attribute('aria-pressed', 'true')
        expect(f.page.locator('.metrics article small').first).to_contain_text('快照接入中')
        # Ring before G0-2: management value up to yesterday, labelled.
        expect(f.page.locator('[data-goal-actual]')).to_have_attribute('aria-label', '$150,000.00')
        expect(f.page.locator('[data-goal-sub]')).to_have_text('管理台口径，截至 12-30')
        f.visit()  # refresh in the same tab keeps D4
        expect(f.page.locator('[data-game-seg] [data-range="D4"]')).to_have_attribute('aria-pressed', 'true')
        f.visit('?game=NOPE&range=today')
        expect(f.page.locator('[data-game-seg] [data-range="ALL"]')).to_have_attribute('aria-pressed', 'true')
        expect(f.page.locator('[data-range="yesterday"]')).to_have_attribute('aria-pressed', 'true')
        expect(f.page.locator('[data-hint-text]')).to_contain_text('不在首页列表')
        # A new browser context (incognito) has no session memory: 全站 · 昨天.
        context = self.browser.new_context()
        self.addCleanup(context.close)
        g = self.fixture(context)
        g.visit()
        expect(g.page.locator('[data-game-seg] [data-range="ALL"]')).to_have_attribute('aria-pressed', 'true')

    def test_linked_non_hot_game_mounts_with_its_own_button(self):
        f = self.fixture()
        f.visit('?game=NFL27')
        expect(f.page.locator('[data-game-seg] [data-range="NFL27"]')).to_have_attribute('aria-pressed', 'true')
        expect(f.page.locator('.metrics article small').first).to_contain_text('快照接入中')
        f.visit()  # session restore of the same non-hot game
        expect(f.page.locator('[data-game-seg] [data-range="NFL27"]')).to_have_attribute('aria-pressed', 'true')
        # Another non-hot game from 更多游戏 replaces it in the single extra slot.
        f.page.locator('[data-more]').click()
        f.page.locator('[data-more-menu] button[data-game="CFB27"]').click()
        expect(f.page.locator('[data-game-seg] [data-range="CFB27"]')).to_have_attribute('aria-pressed', 'true')
        expect(f.page.locator('[data-game-seg] [data-range="NFL27"]')).to_have_count(0)
        self.assertIn('game=CFB27', f.page.url)
        f.page.locator('[data-game-seg] [data-range="ALL"]').click()
        expect(f.page.locator('.metrics article strong').nth(0)).to_have_attribute('aria-label', '$74,550.00')
        self.assertEqual(f.errors, [])

    def test_game_switch_during_a_pending_management_read_still_loads_the_new_ring(self):
        f = self.fixture()
        f.view_delay = 700
        f.visit()
        f.page.wait_for_timeout(100)
        f.page.locator('[data-game-seg] [data-range="D4"]').click()
        expect(f.page.locator('[data-goal-actual]')).to_have_attribute('aria-label', '$150,000.00')
        expect(f.page.locator('[data-goal-sub]')).to_have_text('管理台口径，截至 12-30')

    def test_switching_to_month_paints_the_management_ranking(self):
        f = self.fixture()
        f.visit()
        expect(f.page.locator('[data-goal-actual]')).to_have_attribute('aria-label', '$268,822.04')
        for _ in range(2):  # switching away and back renders it again
            f.page.locator('[data-range="month"]').click()
            expect(f.page.locator('[data-rank-status]')).to_contain_text('暂按经营管理台立项游戏计，截至 12-30')
            expect(f.page.locator('[data-rank-sub]')).to_contain_text('已知项目销售小计 $723,828.30（经营管理台 5/6 个立项游戏有值），不是全站销售额')
            expect(f.page.locator('[data-rank-rows] .bar-row').first).to_contain_text('FC27')
            f.page.locator('[data-range="week"]').click()
            expect(f.page.locator('[data-rank-status]')).not_to_contain_text('经营管理台')

    # ---------- 突击队队长首审七项的回归 ----------
    def wait_cards(self, f, sales='$74,550.00'):
        expect(f.page.locator('.metrics article strong').nth(0)).to_have_attribute('aria-label', sales)

    def test_r1_switch_and_withdrawal_clear_explanation_copy_and_every_kept_range(self):
        f = self.fixture()
        f.visit()
        self.wait_cards(f)
        expect(f.page.locator('[data-metrics-main]')).to_contain_text('其中 MMOEXP 主站')
        f.page.locator('[data-game-seg] [data-range="D4"]').click()
        expect(f.page.locator('.metrics article small').first).to_contain_text('快照接入中')
        self.assertEqual(f.page.locator('[data-metrics-main]').text_content(), '', 'the explanation keeps no 全站 amount')
        expect(f.page.locator('.copy')).to_be_disabled()
        # Withdrawal on 近 7 天 also drops the kept 昨天 version: a later 503 on 昨天 shows nothing.
        f.page.locator('[data-game-seg] [data-range="ALL"]').click()
        self.wait_cards(f)
        f.page.locator('[data-range="week"]').click()
        self.wait_cards(f)
        f.fail[('week', 'main', 'FC27')] = (403, {'status': 'denied', 'reason': 'order_login_lost'})
        f.page.locator('[data-refresh]').click()
        expect(f.page.locator('[data-capsule-text]')).to_have_text('需重新登录')
        self.assertEqual(f.cards(), ['—', '—', '—', '—'])
        self.assertEqual(f.page.locator('[data-metrics-main]').text_content(), '')
        expect(f.page.locator('[data-rank-rows] .bar-row')).to_have_count(0)
        f.fail = {('yesterday', 'main', 'FC27'): (503, {})}
        f.page.locator('[data-range="yesterday"]').click()
        expect(f.page.locator('.metrics article small').first).to_contain_text('暂无数据')
        self.assertEqual(f.cards(), ['—', '—', '—', '—'])

    def test_r2_range_switch_clears_amounts_and_a_kept_version_carries_its_own_dates(self):
        f = self.fixture()
        f.visit()
        self.wait_cards(f)
        f.delay[('week', 'main', 'FC27')] = 900
        f.page.locator('[data-range="week"]').click()
        f.page.wait_for_timeout(200)
        self.assertEqual(f.cards(), ['—', '—', '—', '—'], '近 7 天 selected: no 昨天 amount while waiting')
        self.assertEqual(f.page.locator('[data-metrics-main]').text_content(), '')
        expect(f.page.locator('.copy')).to_be_disabled()
        self.wait_cards(f)
        f.delay.clear()
        f.page.locator('[data-range="yesterday"]').click()
        self.wait_cards(f)
        # Beijing date moves on; the new 昨天 (12-31) is not closed yet (not_ready).
        from datetime import datetime
        from home_snapshot import BJ
        f.at = datetime(2027, 1, 1, 0, 5, tzinfo=BJ)
        f.page.clock.set_fixed_time(f.at)
        f.page.add_init_script("Object.defineProperty(navigator,'clipboard',{value:{writeText:async t=>{window.__copied=t;}}})")
        f.page.evaluate("Object.defineProperty(navigator,'clipboard',{value:{writeText:async t=>{window.__copied=t;}}})")
        f.page.evaluate('refreshHome()')
        expect(f.page.locator('[data-hint-text]')).to_contain_text('还在等待收口，先显示 2026-12-30（收口至 2026-12-30）的上一版')
        self.wait_cards(f)
        expect(f.page.locator('[data-rank-sub]')).to_contain_text('2026-12-30')
        self.assertNotIn('2026-12-31', f.page.locator('[data-rank-sub]').text_content())
        f.page.locator('.copy').click()
        f.page.wait_for_function('window.__copied')
        copied = f.page.evaluate('window.__copied')
        self.assertTrue(copied.startswith('全站 昨天（2026-12-30）'), copied)
        # An ordinary 503 for the new date does not reuse the 12-30 version.
        f.fail[('yesterday', 'main', 'FC27')] = (503, {})
        f.page.evaluate('refreshHome()')
        expect(f.page.locator('.metrics article small').first).to_contain_text('暂无数据')
        self.assertEqual(f.cards(), ['—', '—', '—', '—'])

    def test_cold_entry_uses_published_previous_closed_date_in_cards_ranking_and_copy(self):
        f = self.fixture()
        f.summary('yesterday','MMOEXP','2026-12-29','2026-12-29',100,10,'2026-12-30 00:00',part='main',route='FC27')
        f.extra[('yesterday','main','FC27')].update(retained=True, stale=True, sourceAnchor='2026-12-30',
                                                  sourceCutoff='2026-12-30 00:00')
        f.visit()
        expect(f.page.locator('.metrics article strong').first).to_have_attribute('aria-label','$100.00')
        expect(f.page.locator('[data-capsule-text]')).to_contain_text('已过期 · 收口至 12-29')
        expect(f.page.locator('[data-rank-sub]')).to_contain_text('2026-12-29')
        f.page.evaluate("Object.defineProperty(navigator, 'clipboard', {value:{writeText:t=>{window.__copied=t; return Promise.resolve();}}})")
        f.page.locator('.copy').click()
        f.page.wait_for_function('window.__copied')
        self.assertIn('昨天（2026-12-29）', f.page.evaluate('window.__copied'))

    def test_r3_mid_day_cutoff_and_non_usd_leave_dollar_figures_empty(self):
        f = self.fixture()
        f.summary('yesterday', 'MMOEXP', '2026-12-30', '2026-12-30', 1234.56, 25, '2026-12-30 13:00', part='main', route='FC27')
        f.visit()
        expect(f.page.locator('[data-hint-text]')).to_contain_text('来源截止不是收口时刻')
        self.assertEqual(f.cards(), ['—', '—', '—', '—'])
        expect(f.page.locator('.copy')).to_be_disabled()
        f.summary('yesterday', 'MMOEXP', '2026-12-30', '2026-12-30', 1234.56, 25, '2026-12-31 00:00', currency='CNY', part='main', route='FC27')
        f.page.evaluate('refreshHome()')
        expect(f.page.locator('[data-hint-text]')).to_contain_text('快照金额不是美元')
        expect(f.page.locator('.metrics article strong').nth(1)).to_have_attribute('aria-label', '42')
        self.assertEqual(f.cards()[0], '—')
        self.assertEqual(f.cards()[2], '—')
        self.assertEqual(f.page.locator('[data-metrics-main]').text_content(), '')

    def test_r4_incomplete_admin_rows_and_the_interim_denominator(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        f = Multigame(self.browser, folder.name)
        self.addCleanup(f.page.close)
        f.publish_main('yesterday', games=[{'adminGameId': 1327, 'name': 'FC 27', 'orders': 4, 'revenueUsd': 15.99}])
        f.visit()
        self.wait_cards(f)
        expect(f.page.locator('[data-rank-status]')).to_contain_text('分游戏明细不完整：明细合计 $15.99，占全站 0.0%')
        rows = f.page.locator('[data-rank-rows] .bar-row')
        expect(rows).to_have_count(6)
        expect(rows.nth(0)).to_contain_text('$15.99')
        for i in range(1, 5):
            expect(rows.nth(i).locator('.value')).to_have_text('—')
        expect(rows.last).to_contain_text('其他游戏（明细不完整）')
        expect(rows.last.locator('.value')).to_have_text('—')
        self.assertNotIn('销售额最高', f.page.locator('[data-rank-sub]').text_content())

    def test_r5_target_and_actual_pair_only_on_the_same_version(self):
        f = self.fixture()
        def edited():
            b = management()
            b['config']['models']['D4']['l1'][0]['val'] = 200000  # facts still carry the old version
            return b
        f.view = edited
        f.visit('?game=D4')
        expect(f.page.locator('[data-goal-target]')).to_have_text('目标与实绩的配置版本不一致，等待同版数据，暂不计算进度')
        expect(f.page.locator('[data-goal-actual]')).to_have_attribute('aria-label', '$150,000.00')
        self.assertNotIn('75.0%', f.page.locator('.goal').text_content())
        self.assertNotIn('$200,000', f.page.locator('.goal').text_content())

    def test_r6_fc_keeps_trend_and_platforms_through_a_same_key_503_and_clears_on_withdrawal(self):
        f = self.fixture()
        f.visit('?game=FC27&range=week')
        expect(f.page.locator('[data-platform-status]')).to_contain_text('平台毛利有值 3/3')
        f.fail[('week', 'detail', 'FC27')] = (503, {})
        f.page.evaluate('refreshHome()')
        expect(f.page.locator('[data-hint-text]')).to_contain_text('先显示同区间收口至 2026-12-30 的上一版（已过期）')
        expect(f.page.locator('[data-platform-status]')).to_contain_text('平台毛利有值 3/3')
        expect(f.page.locator('[data-platform-status]')).to_contain_text('区间快照已过期')
        expect(f.page.locator('[data-chart-status]')).to_contain_text('已过期，收口至 2026-12-30')
        values = f.page.locator('[data-platform-rows] .platform-row:not([hidden]) strong')
        expect(values).to_have_count(3)
        self.assertEqual([v.get_attribute('aria-label') for v in values.all()], ['¥100.00', '¥200.00', '¥300.00'])
        f.fail[('week', 'detail', 'FC27')] = (403, {'status': 'denied', 'reason': 'order_login_lost'})
        f.page.evaluate('refreshHome()')
        expect(f.page.locator('[data-chart-status]')).to_contain_text('Order 来源登录已失效')
        expect(f.page.locator('[data-platform-rows] .platform-row:not([hidden])')).to_have_count(0)
        # The kept version is gone: a later 503 shows nothing either.
        f.fail[('week', 'detail', 'FC27')] = (503, {})
        f.page.evaluate('refreshHome()')
        expect(f.page.locator('[data-chart-status]')).to_contain_text('HTTP 503')
        expect(f.page.locator('[data-platform-rows] .platform-row:not([hidden])')).to_have_count(0)

    def test_r7_date_change_waits_instead_of_re_reading_the_same_date(self):
        f = self.fixture()
        f.once[('yesterday', 'main', 'FC27')] = (409, {'status': 'date_changed'})
        f.visit()
        expect(f.page.locator('[data-hint-text]')).to_contain_text('北京日期刚变化')
        f.page.wait_for_timeout(2500)
        reads = [k for k in f.snapshot_reads if k == ('yesterday', 'main', 'FC27')]
        self.assertEqual(len(reads), 1, 'no immediate re-read of the same Beijing date')

    # ---------- 二审裁定：四组加三项的回归 ----------
    def test_s1_old_shell_withdrawal_reaches_the_visible_view(self):
        f = self.fixture()
        f.visit()
        self.wait_cards(f)
        f.page.locator('[data-range="week"]').click()
        self.wait_cards(f)
        # The shell's 昨天 reader (same `main` source) learns of the withdrawal first.
        f.fail[('yesterday', 'main', 'FC27')] = (403, {'status': 'denied', 'reason': 'order_login_lost'})
        f.page.evaluate("homeYesterdayResponse('2026-12-31', p => fetch(p), async () => {}).catch(() => {})")
        expect(f.page.locator('[data-capsule-text]')).to_have_text('需重新登录')
        self.assertEqual(f.cards(), ['—', '—', '—', '—'])
        self.assertEqual(f.page.locator('[data-metrics-main]').text_content(), '')
        expect(f.page.locator('.copy')).to_be_disabled()
        # Kept 近 7 天 values are gone too: a later 503 on 近 7 天 shows nothing.
        f.fail[('week', 'main', 'FC27')] = (503, {})
        f.page.evaluate('refreshHome()')
        expect(f.page.locator('.metrics article small').first).to_contain_text('暂无数据')
        self.assertEqual(f.cards(), ['—', '—', '—', '—'])

    def test_s3_fc_half_day_source_is_neither_shown_nor_kept(self):
        f = self.fixture()
        def half(data):
            for d in data.values():
                d['source_period']['end'] = '2026-12-30 13:00'
        f.edit_snapshot('week', 'detail', half)
        f.visit('?game=FC27&range=week')
        expect(f.page.locator('[data-chart-status]')).to_contain_text('不是收口时刻 2026-12-31 00:00')
        expect(f.page.locator('[data-platform-rows] .platform-row:not([hidden])')).to_have_count(0)
        self.assertNotIn('¥600', f.page.locator('.trend').text_content())
        f.fail[('week', 'detail', 'FC27')] = (503, {})
        f.page.evaluate('refreshHome()')
        expect(f.page.locator('[data-chart-status]')).to_contain_text('HTTP 503')
        expect(f.page.locator('[data-platform-rows] .platform-row:not([hidden])')).to_have_count(0)

    def test_s3_sites_refuse_a_half_day_snapshot(self):
        f = self.fixture()
        f.summary('yesterday', 'D4', '2026-12-30', '2026-12-30', 1234.56, 25, '2026-12-30 13:00')
        f.visit('?game=D4')
        f.ready('summary|yesterday|D4')
        f.page.evaluate('refreshHome()')
        expect(f.page.locator('[data-rank-status]')).to_contain_text('站点销售额不显示')
        expect(f.page.locator('[data-rank-rows] .bar-row')).to_have_count(0)
        self.assertEqual(f.cards(), ['—', '—', '—', '—'])

    def test_s4_site_share_uses_the_game_sales_not_the_known_subtotal(self):
        f = self.fixture()
        f.summary('yesterday', 'D4', '2026-12-30', '2026-12-30', 1234.56, 25, '2026-12-31 00:00',
                  channels=[{'code': 'www.mmoexp.com', 'name': 'MMOEXP', 'orders': 3, 'revenueUsd': None},
                            {'code': 'www.iggm.com', 'name': 'IGGM', 'orders': 2, 'revenueUsd': 10.0}])
        f.visit('?game=D4')
        f.ready('summary|yesterday|D4')
        f.page.evaluate('refreshHome()')
        expect(f.page.locator('[data-rank-sub]')).to_contain_text('IGGM 占该游戏销售额 0.8%（分母 $1,234.56）')
        self.assertNotIn('100.0%', f.page.locator('.rank').text_content())
        expect(f.page.locator('[data-rank-status]')).to_contain_text('站点明细合计 $10.00，占该游戏销售额 0.8%；1 个站点金额暂缺')

    def test_s4_month_ranking_uses_one_cutoff_and_the_known_project_subtotal(self):
        f = self.fixture()
        f.view = lambda: management(end='2026-12-27')
        f.visit('?range=month')
        expect(f.page.locator('[data-rank-sub]')).to_contain_text('12-01 至 12-27，占比 = 项目销售额 ÷ 已知项目销售小计 $723,828.30')
        expect(f.page.locator('[data-rank-status]')).to_contain_text('截至 12-27')
        self.assertNotIn('12-29', f.page.locator('[data-rank-sub]').text_content())
        explain = f.page.locator('[data-rank-explain]').text_content()
        self.assertIn('已知项目销售小计', explain)
        self.assertNotIn('同一次读取的全站销售额', explain)
        f.page.locator('[data-range="week"]').click()
        expect(f.page.locator('[data-rank-explain]')).to_contain_text('同一次读取的全站销售额')

    def test_s6_each_fc_range_keeps_its_own_version(self):
        f = self.fixture()
        f.extra[('yesterday', 'detail', 'FC27')] = f.fc_envelope('yesterday', '2026-12-30 00:00', '2026-12-30 23:00', 'hour',
            {'start': '2026-12-30 00:00', 'end': '2026-12-31 00:00'}, scale=2)
        f.visit('?game=FC27&range=week')
        f.ready('detail|yesterday|FC27')
        expect(f.page.locator('[data-platform-status]')).to_contain_text('平台毛利有值 3/3')
        f.page.locator('[data-range="yesterday"]').click()
        expect(f.page.locator('[data-chart-period]')).to_contain_text('按小时统计')
        expect(f.page.locator('[data-platform-status]')).to_contain_text('平台毛利有值 3/3')
        values = f.page.locator('[data-platform-rows] .platform-row:not([hidden]) strong')
        expect(values.first).to_have_attribute('aria-label', '¥200.00')
        # Back to 近 7 天 with a 503: the 近 7 天 version returns, not 昨天's.
        f.fail[('week', 'detail', 'FC27')] = (503, {})
        f.page.locator('[data-range="week"]').click()
        expect(f.page.locator('[data-chart-status]')).to_contain_text('已过期，收口至 2026-12-30')
        expect(f.page.locator('[data-chart-period]')).to_contain_text('2026-12-24 00:00 至 2026-12-31 00:00')
        expect(values).to_have_count(3)
        expect(values.first).to_have_attribute('aria-label', '¥100.00')
        self.assertEqual([v.get_attribute('aria-label') for v in values.all()], ['¥100.00', '¥200.00', '¥300.00'])

    def test_s7_fc_recovers_after_a_409_by_manual_refresh(self):
        f = self.fixture()
        f.once[('week', 'detail', 'FC27')] = (409, {'status': 'date_changed'})
        f.visit('?game=FC27&range=week')
        expect(f.page.locator('[data-chart-status]')).to_contain_text('北京日期刚变化')
        f.page.locator('[data-refresh]').click()
        expect(f.page.locator('[data-platform-status]')).to_contain_text('平台毛利有值 3/3')
        self.assertEqual(len([k for k in f.snapshot_reads if k == ('week', 'detail', 'FC27')]), 2)

    def test_s7_fc_recovers_after_a_409_by_the_bounded_wait(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        f = Multigame(self.browser, folder.name)
        self.addCleanup(f.page.close)
        from datetime import datetime
        from home_snapshot import BJ
        f.at = datetime(2026, 12, 31, 23, 59, 57, tzinfo=BJ)  # local midnight is 3 s away: a 5 s wait
        f.page.clock.set_fixed_time(f.at)
        f.publish_main('yesterday'); f.publish_main('week'); f.publish('week', 'detail')
        f.once[('week', 'detail', 'FC27')] = (409, {'status': 'date_changed'})
        f.visit('?game=FC27&range=week')
        expect(f.page.locator('[data-chart-status]')).to_contain_text('北京日期刚变化')
        f.page.wait_for_timeout(2000)
        self.assertEqual(len([k for k in f.snapshot_reads if k == ('week', 'detail', 'FC27')]), 1)
        expect(f.page.locator('[data-platform-status]')).to_contain_text('平台毛利有值 3/3', timeout=9000)

    def test_rapid_switching_drops_late_replies_and_copy_stays_with_the_current_game(self):
        f = self.fixture()
        # http://home.test is not a secure context; record what the page would copy.
        f.page.add_init_script("Object.defineProperty(navigator,'clipboard',{value:{writeText:async t=>{window.__copied=t;}}})")
        f.visit()
        expect(f.page.locator('.metrics article strong').nth(2)).to_have_attribute('aria-label', '$14,902.54')
        # A slow 近 7 天 reply for 全站 arrives after D4 was selected.
        f.delay[('week', 'main', 'FC27')] = 600
        f.page.locator('[data-range="week"]').click()
        f.page.locator('[data-game-seg] [data-range="D4"]').click()
        f.page.wait_for_timeout(900)
        self.assertEqual(f.cards(), ['—', '—', '—', '—'])
        expect(f.page.locator('.copy')).to_be_disabled()
        # Ten quick switches: one live generation, the last game on screen.
        keys = ['ALL', 'FC27', 'POE2', 'D4', 'AION2', 'WOW_FOREVER', 'ALL', 'FC27', 'D4', 'ALL']
        for key in keys:
            f.page.locator('[data-game-seg] [data-range="%s"]' % key).click()
        expect(f.page.locator('.metrics article strong').nth(0)).to_have_attribute('aria-label', '$74,550.00')
        self.assertIn('game=ALL&range=week', f.page.url)
        f.page.locator('.copy').click()
        f.page.wait_for_function('window.__copied')
        text = f.page.evaluate('window.__copied')
        self.assertTrue(text.startswith('全站 近 7 天'), text)
        # Copy on a game without closed cards is disabled instead of carrying 全站 figures.
        f.page.locator('[data-game-seg] [data-range="AION2"]').click()
        expect(f.page.locator('.copy')).to_be_disabled()

    def test_503_keeps_the_same_game_and_range_only(self):
        f = self.fixture()
        f.visit()
        expect(f.page.locator('.metrics article strong').nth(2)).to_have_attribute('aria-label', '$14,902.54')
        f.fail[('yesterday', 'main', 'FC27')] = (503, {})
        f.page.locator('[data-refresh]').click()
        expect(f.page.locator('[data-hint-text]')).to_contain_text('先显示 昨天 2026-12-30（收口至 2026-12-30）的上一版')
        self.assertEqual(f.cards(), ['$74,550.00', '1,000', '$14,902.54', '19.99%'])
        expect(f.page.locator('.metrics article small').first).to_contain_text('已过期')
        expect(f.page.locator('[data-capsule-text]')).to_contain_text('已过期')
        # D4's own snapshot fails with no previous D4 version: blank, never 全站's numbers.
        f.ready('summary|yesterday|D4')
        f.fail[('yesterday', 'summary', 'D4')] = (503, {})
        f.page.locator('[data-game-seg] [data-range="D4"]').click()
        expect(f.page.locator('.metrics article small').first).to_contain_text('暂无数据')
        self.assertEqual(f.cards(), ['—', '—', '—', '—'])
        # A plain timeout behaves like 503.
        f.page.locator('[data-game-seg] [data-range="ALL"]').click()
        expect(f.page.locator('.metrics article strong').nth(0)).to_have_attribute('aria-label', '$74,550.00')

    def test_order_login_lost_clears_and_asks_to_log_in_again(self):
        f = self.fixture()
        f.visit()
        expect(f.page.locator('.metrics article strong').nth(2)).to_have_attribute('aria-label', '$14,902.54')
        f.fail[('yesterday', 'main', 'FC27')] = (403, {'status': 'denied', 'reason': 'order_login_lost'})
        f.page.locator('[data-refresh]').click()
        expect(f.page.locator('[data-hint-text]')).to_contain_text('Order 来源登录已失效，需要重新登录')
        self.assertEqual(f.cards(), ['—', '—', '—', '—'])
        expect(f.page.locator('[data-capsule-text]')).to_have_text('需重新登录')
        # The cleared value is not resurrected by a later 503.
        f.fail[('yesterday', 'main', 'FC27')] = (503, {})
        f.page.locator('[data-refresh]').click()
        expect(f.page.locator('.metrics article small').first).to_contain_text('暂无数据')
        self.assertEqual(f.cards(), ['—', '—', '—', '—'])

    def test_fc27_closed_week_and_month_cards_equal_the_ring(self):
        f = self.fixture()
        f.visit('?game=FC27&range=week')
        expect(f.page.locator('[data-platform-status]')).to_contain_text('平台毛利有值')
        expect(f.page.locator('[data-chart-period]')).to_contain_text('按发货日统计')
        f.page.locator('[data-range="yesterday"]').click()
        expect(f.page.locator('[data-chart-status]')).to_contain_text('快照接入中')
        # Once the closed month summary is live, the cards and the ring read one document.
        lo, hi = '2026-12-01', '2026-12-30'
        f.summary('month-closed', 'FC27', lo, hi, 14828.30, -28.85, '2026-12-31 00:00')
        f.ready('summary|month|FC27')
        f.page.locator('[data-range="month"]').click()
        expect(f.page.locator('.metrics article strong').nth(2)).to_have_attribute('aria-label', '-$4,277.96')
        f.page.evaluate('refreshHome()')
        expect(f.page.locator('[data-goal-actual]')).to_have_attribute('aria-label', '-$4,277.96')
        self.assertEqual(f.page.locator('.metrics article strong').nth(2).get_attribute('aria-label'),
                         f.page.locator('[data-goal-actual]').get_attribute('aria-label'))
        expect(f.page.locator('[data-goal-sub]')).to_have_text('全部网站口径，截至昨天，北京时间')
        expect(f.page.locator('.rank')).to_be_hidden()  # FC27 shows platforms, not sites
        expect(f.page.locator('.platform')).to_be_visible()

    def test_non_fc_sites_and_curated_rate_note(self):
        f = self.fixture()
        f.summary('week', 'AION2', '2026-12-24', '2026-12-30', 12009.97, -39.62, '2026-12-31 00:00')
        f.visit('?game=AION2&range=week')
        f.ready('summary|week|AION2')
        f.page.evaluate('refreshHome()')
        expect(f.page.locator('[data-rank-rows] .bar-row')).to_have_count(2)
        expect(f.page.locator('[data-rank-rows] .bar-row').first).to_contain_text('MMOEXP')
        # The confirmed 12/05 note covers 12-01..12-30 (本月), not 12-24..12-30.
        f.page.locator('[data-range="month"]').click()
        expect(f.page.locator('[data-hint-text]')).to_contain_text('采购打款')

    def test_first_of_month_has_no_closed_month(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        f = Multigame(self.browser, folder.name)
        self.addCleanup(f.page.close)
        from datetime import datetime
        from home_snapshot import BJ
        f.at = datetime(2027, 1, 1, 9, 0, tzinfo=BJ)
        f.page.clock.set_fixed_time(f.at)
        f.visit('?range=month')
        expect(f.page.locator('.metrics article small').first).to_contain_text('本月刚开始，昨天属于上月')
        expect(f.page.locator('[data-goal-prev]')).to_be_visible()
        self.assertIn('b_start=2026-12-01&b_end=2026-12-31', f.page.locator('[data-goal-prev]').get_attribute('href'))

    def test_kept_month_cards_and_goal_share_amount_and_cutoff_until_withdrawal(self):
        from datetime import timedelta
        f = self.fixture()
        f.at = f.at.replace(day=28)
        f.page.clock.set_fixed_time(f.at)
        f.summary('month-closed','D4','2026-12-01','2026-12-27',90,30,'2026-12-28 00:00')
        f.open_before_mount('summary|month|D4')
        f.visit('?game=D4&range=month')
        f.page.evaluate('refreshHome()')
        profit = f.page.locator('.metrics article strong').nth(2)
        actual = f.page.locator('[data-goal-actual]')
        def both(amount):
            expect(profit).to_have_attribute('aria-label',amount)
            expect(actual).to_have_attribute('aria-label',amount)
        both('$27.00')
        key = ('month-closed','summary','D4')
        del f.extra[key]
        f.at += timedelta(days=1)
        f.page.clock.set_fixed_time(f.at)
        f.page.evaluate('refreshHome()')
        both('$27.00')
        expect(f.page.locator('[data-capsule-text]')).to_contain_text('收口至 12-27')
        expect(f.page.locator('[data-goal-status]')).to_contain_text('收口至 2026-12-27，已过期')
        f.fail[key] = (403,{'status':'denied','reason':'order_login_lost'})
        f.page.evaluate('refreshHome()')
        both('—')
        del f.fail[key]
        f.page.evaluate('refreshHome()')
        expect(f.page.locator('[data-capsule-text]')).to_have_text('等待收口')
        both('—')

    def test_fc27_month_never_keeps_an_earlier_version(self):
        # Same steps as above for FC27: after midnight the kept 12-27 month is not shown (吴律 12/10).
        from datetime import timedelta
        f = self.fixture()
        f.at = f.at.replace(day=28)
        f.page.clock.set_fixed_time(f.at)
        f.summary('month-closed','FC27','2026-12-01','2026-12-27',90,30,'2026-12-28 00:00')
        f.open_before_mount('summary|month|FC27')
        f.visit('?game=FC27&range=month')
        f.page.evaluate('refreshHome()')
        profit = f.page.locator('.metrics article strong').nth(2)
        expect(profit).to_have_attribute('aria-label','$27.00')
        del f.extra[('month-closed','summary','FC27')]
        f.at += timedelta(days=1)
        f.page.clock.set_fixed_time(f.at)
        f.page.evaluate('refreshHome()')
        expect(f.page.locator('[data-capsule-text]')).to_have_text('数据准备中')
        expect(profit).to_have_attribute('aria-label','—')
        expect(f.page.locator('[data-goal-actual]')).to_have_attribute('aria-label','—')
        expect(f.page.locator('[data-goal-status]')).to_contain_text('数据准备中')

    def test_month_retention_after_midnight_requires_the_same_calendar_month(self):
        from datetime import timedelta
        f = self.fixture()
        f.summary('month-closed','D4','2026-12-01','2026-12-30',14828.30,30,'2026-12-31 00:00')
        f.open_before_mount('summary|month|D4')
        f.visit('?game=D4&range=month')
        f.page.evaluate('refreshHome()')
        sale = f.page.locator('.metrics article strong').first
        expect(sale).to_have_attribute('aria-label','$14,828.30')
        def tomorrow():
            f.at += timedelta(days=1)
            f.page.clock.set_fixed_time(f.at)
            f.page.evaluate('refreshHome()')
        f.extra.clear()
        tomorrow()
        expect(f.page.locator('.metrics article small').first).to_contain_text('本月刚开始')
        tomorrow()
        expect(f.page.locator('[data-capsule-text]')).to_have_text('等待收口')
        self.assertNotIn('$14,828.30', f.cards())
        expect(f.page.locator('[data-goal-actual]')).to_have_attribute('aria-label','—')
        f.summary('month-closed','D4','2027-01-01','2027-01-01',90,30,'2027-01-02 00:00')
        f.page.evaluate('refreshHome()')
        expect(sale).to_have_attribute('aria-label','$90.00')
        f.extra.clear()
        tomorrow()
        expect(f.page.locator('[data-capsule-text]')).to_contain_text('已过期')
        expect(sale).to_have_attribute('aria-label','$90.00')

    def test_five_switches_have_no_long_task_and_leave_no_animation_running(self):
        f = self.fixture()
        f.page.add_init_script("""
          window.__long=[];new PerformanceObserver(l=>l.getEntries().forEach(e=>__long.push(e.duration))).observe({type:'longtask',buffered:true});
          const raf=window.requestAnimationFrame.bind(window), cancel=window.cancelAnimationFrame.bind(window);
          window.__frames=new Set();
          window.requestAnimationFrame=cb=>{const id=raf(t=>{__frames.delete(id);cb(t);});__frames.add(id);return id;};
          window.cancelAnimationFrame=id=>{__frames.delete(id);cancel(id);};""")
        f.page.clock.uninstall() if hasattr(f.page.clock, 'uninstall') else None
        f.visit()
        expect(f.page.locator('.metrics article strong').nth(2)).to_have_attribute('aria-label', '$14,902.54')
        f.page.evaluate('() => { document.documentElement.dataset.fsMotion = "on"; __long.length = 0; }')
        for key in ('FC27', 'POE2', 'D4', 'AION2', 'WOW_FOREVER'):
            f.page.locator('[data-game-seg] [data-range="%s"]' % key).click()
            f.page.wait_for_timeout(250)
        f.page.wait_for_timeout(1500)
        longest = f.page.evaluate('Math.max(0, ...__long)')
        pending = f.page.evaluate('__frames.size')
        print('five switches: longest task', longest, 'ms; pending animation frames when idle', pending)
        self.assertLess(longest, 50)
        self.assertEqual(pending, 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
