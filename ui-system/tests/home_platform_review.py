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


    def test_platform_card_displays_only_the_published_assigned_subtotal(self):
        values={'all':200,'PS':999,'XBOX':999,'PC':999}
        amounts={'all':None,'PS':-5,'XBOX':0,'PC':80}
        cohort={k:dict(total_rows=20,unassigned_rows=1,assigned_gross_profit_cny=v,reason=None)
                for k,v in amounts.items()}
        self.f.publish('today','detail',values,platform_shipping=cohort)
        self.refresh()
        expect(self.page.locator('[data-platform-gap]')).to_contain_text('1 行发货未归属，约占 5%')
        expect(self.row('PS').locator('strong')).to_have_attribute('aria-label','¥-5.00')
        expect(self.row('XBOX').locator('strong')).to_have_attribute('aria-label','¥0.00')
        expect(self.row('PC').locator('strong')).to_have_attribute('aria-label','¥80.00')
        expect(self.row('PC').locator('.detail-text')).to_contain_text('占全站 FC27 发货毛利 40.0%')
        for row in cohort.values(): row.update(unassigned_rows=2,reason='unassigned_over_limit')
        self.f.publish('today','detail',values,version='above-limit',platform_shipping=cohort)
        self.refresh()
        expect(self.page.locator('[data-platform-gap]')).to_contain_text('约占 10%')
        expect(self.page.locator('[data-platform-status]')).to_contain_text('平台毛利有值 0/3')
        for platform in ('PS','XBOX','PC'):
            expect(self.row(platform).locator('strong')).to_have_attribute('aria-label','—')
        for row in cohort.values(): row.update(total_rows=None,unassigned_rows=None,reason='shipping_membership_unverified')
        self.f.publish('today','detail',values,version='old-source',platform_shipping=cohort)
        self.refresh()
        expect(self.page.locator('[data-platform-gap]')).to_be_hidden()
        expect(self.row('PC').locator('.detail-text')).to_contain_text('此快照缺少跨付款状态和日期的订单核验')

    def refresh(self):
        self.page.evaluate('refreshHome()')

    def row(self,key):
        return self.page.locator('.platform-row').filter(has=self.page.get_by_role('button',name=key,exact=False))

    def test_cold_and_repeated_reads_do_not_enqueue_then_scoped_retry_shows_zero_and_null(self):
        chart=self.page.locator('[data-chart-status]')
        expect(chart).to_contain_text('快照尚未生成')
        self.page.clock.fast_forward(60000)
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
        key=selector('today','detail',self.f.at,self.f.revision)
        self.f.store.failed(key,'source_failed',self.f.at)
        self.refresh()
        expect(self.page.locator('[data-chart-status]')).to_contain_text('已过期')
        expect(self.page.locator('[data-chart-period]')).to_contain_text('23:43')
        expect(self.page.locator('[data-chart-status]')).to_contain_text('距来源截止 15 分钟，快照发布于 8 分钟前')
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
        self.f.publish('today','detail',{'all':1200,'PS':200,'XBOX':400,'PC':600},version='newer')
        self.f.requests.clear()
        retry.click()
        expect(self.row('PC').locator('strong')).to_have_attribute('aria-label','¥600.00')
        expect(self.row('XBOX').locator('strong')).to_have_attribute('aria-label','¥400.00')
        expect(self.row('PC').locator('.detail-text')).to_contain_text('占全站 FC27 发货毛利 50.0%')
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

    def test_open_page_at_beijing_month_boundary_waits_for_first_same_day_version(self):
        self.page.clock.install(time=self.f.at-timedelta(minutes=1))
        self.page.clock.pause_at(self.f.at)
        self.f.publish('today','detail')
        self.refresh()
        expect(self.row('PC').locator('strong')).to_have_attribute('aria-label','¥300.00')
        self.f.at+=timedelta(minutes=2)
        self.page.clock.fast_forward(2*60000)
        expect(self.page.locator('[data-chart-status]')).to_contain_text('今日首份快照尚未生成')
        expect(self.page.locator('.platform-row:visible')).to_have_count(0)
        expect(self.page.locator('[data-goal-actual]')).to_have_attribute('aria-label','—')

    def test_old_week_response_cannot_overwrite_a_new_month_selection(self):
        for name in ('week','month'):
            self.f.publish(name,'detail',{'all':450,'PS':150,'XBOX':150,'PC':150} if name=='week' else None)
            self.f.publish(name,'main')
        self.page.evaluate("""() => {
          const fetchNow = window.fetch;
          window.fetch = async (...args) => {
            const r = await fetchNow(...args);
            if (String(args[0]).includes('home=week') && String(args[0]).includes('part=detail')) {
              await new Promise(resolve => { window.releaseWeek = resolve; });
            }
            return r;
          };
        }""")
        self.page.locator('[data-range="week"]').click()
        self.page.wait_for_function("typeof window.releaseWeek==='function'")
        self.page.locator('[data-range="month"]').click()
        self.f.ready('month')
        self.page.evaluate('window.releaseWeek()')
        self.page.evaluate('() => new Promise(requestAnimationFrame)')
        self.f.ready('month')
        expect(self.row('PC').locator('strong')).to_have_attribute('aria-label','¥300.00')

    def test_waiting_for_another_period_cannot_show_prior_period_cards(self):
        for name in ('today','week'):
            self.f.publish(name,'detail')
        self.f.publish('week','main')
        self.refresh()
        self.f.ready('today')
        self.page.evaluate("""() => {
          const fetchNow=window.fetch;
          window.fetch=async (...args) => {
            const r=await fetchNow(...args);
            if (String(args[0]).includes('home=week') && String(args[0]).includes('part=main'))
              await new Promise(resolve=>{window.releaseCards=resolve;});
            return r;
          };
        }""")
        self.page.locator('[data-range="week"]').click()
        self.page.wait_for_function("typeof window.releaseCards==='function'")
        self.assertEqual([row.get_attribute('aria-label') for row in self.page.locator('.metrics article strong').all()],
                         ['—']*4)
        self.page.evaluate('window.releaseCards()')
        self.f.ready('week')

    def test_same_day_old_source_warns_only_after_90_minutes_and_does_not_enqueue(self):
        self.f.at=self.f.at.replace(hour=12,minute=0)
        self.page.clock.install(time=self.f.at-timedelta(minutes=1))
        self.page.clock.pause_at(self.f.at)
        self.f.publish('today','detail')
        self.refresh()
        chart=self.page.locator('[data-chart-status]')
        expect(chart).to_contain_text('距来源截止 15 分钟')
        reads=len(self.f.requests)
        self.page.clock.fast_forward(75*60000)
        expect(chart).not_to_contain_text('数据较旧，正在更新')
        self.page.clock.fast_forward(1)
        expect(chart).to_contain_text('数据较旧，正在更新')
        self.assertEqual(len(self.f.requests),reads)


if __name__=='__main__':
    unittest.main(verbosity=2)
