"""Normal FC homepage reads over published snapshots, refresh, rollover and scoped retries."""
from datetime import timedelta
from tempfile import TemporaryDirectory
import unittest
from playwright.sync_api import expect, sync_playwright
from home_source_recovery import Fixture
from home_snapshot import selector


class PlatformReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw=sync_playwright().start()
        cls.browser=cls.pw.chromium.launch(channel='chrome',headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.f=Fixture(self.browser,folder.name)
        self.page=self.f.page
        self.addCleanup(self.page.close)
        self.f.publish('month','goal')
        self.f.visit()
        expect(self.page.locator('[data-chart-status]')).to_contain_text('快照尚未生成')

    def tearDown(self):
        self.assertEqual(self.f.forbidden,[])

    def refresh(self):
        self.page.evaluate('refreshHome()')

    def row(self,key):
        return self.page.locator('.platform-row').filter(has=self.page.get_by_role('button',name=key,exact=False))

    def test_cold_and_repeated_reads_do_not_enqueue_then_scoped_retry_shows_zero_and_null(self):
        chart=self.page.locator('[data-chart-status]')
        expect(chart).to_contain_text('快照尚未生成')
        self.page.clock.fast_forward(940000)
        self.assertEqual(self.f.requests.count(('today','detail')),1)
        self.f.publish('today','detail',{'all':100,'PS':None,'XBOX':0,'PC':100})
        self.f.requests.clear()
        self.page.locator('[data-retry-fc]').click()
        expect(self.page.locator('[data-platform-status]')).to_contain_text('平台毛利有值 2/3')
        expect(self.row('PS').locator('strong')).to_have_attribute('aria-label','—')
        expect(self.row('XBOX').locator('strong')).to_have_attribute('aria-label','¥0.00')
        self.assertEqual(self.f.requests,[('today','detail')])

    def test_recheck_uses_latest_valid_with_cutoff_and_clears_on_denial(self):
        self.f.publish('today','detail')
        self.refresh()
        expect(self.row('PC').locator('strong')).to_have_attribute('aria-label','¥300.00')
        key=selector('today','detail',self.f.at,'fixture')
        self.f.store.failed(key,'source_failed',self.f.at)
        self.refresh()
        expect(self.page.locator('[data-chart-status]')).to_contain_text('已过期')
        expect(self.page.locator('[data-chart-period]')).to_contain_text('23:58')
        expect(self.row('PC').locator('strong')).to_have_attribute('aria-label','¥300.00')
        self.f.store.failed(key,'denied',self.f.at)
        self.refresh()
        expect(self.page.locator('[data-chart-status]')).to_contain_text('权限')
        expect(self.page.locator('.platform-row:visible')).to_have_count(0)
        expect(self.page.locator('[data-retry-fc]')).to_be_hidden()

    def test_platform_retry_rereads_one_publication_and_authenticated_session_cleanup(self):
        self.f.publish('today','detail',missing='PC')
        self.refresh()
        retry=self.page.locator('[data-retry-platform]')
        expect(retry).to_be_visible()
        self.f.publish('today','detail',version='newer')
        self.f.requests.clear()
        retry.click()
        expect(self.row('PC').locator('strong')).to_have_attribute('aria-label','¥300.00')
        expect(self.row('PC').locator('.detail-text')).to_contain_text('占全站 FC27 发货毛利 待核')
        self.assertEqual(self.f.requests,[('today','detail')])
        self.page.evaluate('session.abort()')
        expect(self.page.locator('.platform-row')).to_have_count(0)

    def test_week_month_and_today_never_reuse_previous_dates(self):
        for name in ('week','month','today'):
            self.f.publish(name,'detail')
            if name!='today': self.f.publish(name,'main')
            self.page.locator('[data-range="'+name+'"]').click()
            expect(self.page.locator('[data-platform-status]')).to_contain_text('平台毛利有值 3/3')
        self.f.at+=timedelta(minutes=5)
        self.page.clock.set_fixed_time(self.f.at)
        for name in ('today','week','month'):
            self.page.locator('[data-range="'+name+'"]').click()
            self.refresh()
            expect(self.page.locator('[data-chart-status]')).to_contain_text('尚未生成')
            expect(self.page.locator('.platform-row:visible')).to_have_count(0)
            expect(self.page.locator('[data-goal-actual]')).to_have_attribute('aria-label','—')


if __name__=='__main__':
    unittest.main(verbosity=2)
