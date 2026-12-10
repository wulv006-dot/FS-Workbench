"""Chromium regression replay for scoped FC retries and same-snapshot rechecks."""
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
import unittest
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright


UI = Path(__file__).resolve().parents[1]
NATIVE = UI / "modules/native"
AMOUNTS = {"all": 600, "PS": 100, "XBOX": 200, "PC": 300}


class PlatformReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(channel="chrome", headless=True)
        expect.set_options(timeout=2500)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()

    def setUp(self):
        self.page = self.browser.new_page()
        self.page.set_default_timeout(2500)
        self.addCleanup(self.page.close)
        self.requests = []
        self.outcomes = {}
        self.overrides = {}
        self.snapshot = "snapshot-a"
        self.day = "2026-12-31"
        self.cutoff = "23:59"
        self.page.route("**/*", self.serve)
        self.page.clock.install(time="2026-12-31T15:59:00Z")
        self.page.goto("http://home.test/")
        shell = (NATIVE / "shell.js").read_text("utf-8")
        self.page.add_script_tag(content=shell.split("import {lifecycle", 1)[0])
        for file in (UI / "components/fs-motion.js", NATIVE / "home-motion-chart.js",
                     NATIVE / "home-motion-platforms.js", NATIVE / "home-motion.js"):
            self.page.add_script_tag(content=file.read_text("utf-8"))
        self.page.evaluate("""() => {
          document.documentElement.dataset.fsMotion='off';
          window.fsMetricText=()=> '—';
          window.session=new AbortController();
          window.refreshHome=mountMotionHome({signal:session.signal,policy:fsPeriodPolicy(),LiveSummary,halt:()=>session.abort()});
          refreshHome();
        }""")
        self.status = self.page.locator("[data-platform-status]")
        self.retry = self.page.locator("[data-retry-platform]")
        expect(self.status).to_contain_text("平台毛利有值 3/3")

    def serve(self, route):
        url = urlsplit(route.request.url)
        if url.path == "/":
            return route.fulfill(content_type="text/html", body=(NATIVE / "home-motion.html").read_text("utf-8"))
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if q.get("mode") != "fc-detail":
            return route.fulfill(status=503, json={})
        key = q["platform"]
        self.requests.append(q)
        outcome = self.outcomes.get(key, 200)
        if outcome != 200:
            return route.fulfill(status=outcome, json={"retryAfter": 2})
        override = self.overrides.get(key, {})
        last = q["end"][:10]
        cutoff = last+" "+override.get("cutoff", self.cutoff)
        if q["grain"] == "day" and last < self.day:
            cutoff = (date.fromisoformat(last)+timedelta(days=1)).isoformat()+" 00:00"
        period = {"start": q["start"][:10]+" 00:00", "end": cutoff}
        return route.fulfill(json={
            "query": q, "contractId": "fc27-detail-analytics-v1",
            "snapshot_id": override.get("snapshot", self.snapshot), "source_period": period,
            "fc_dashboard": {"contractId": "fc-dashboard-category-v1-20261106", "coverage": {"status": "available"},
                             "platform_shipping": {"total_rows": 6, "unassigned_rows": 0,
                                                   "assigned_gross_profit_cny": override.get("value", AMOUNTS[key])},
                             "totals": {"gross_profit_cny": override.get("value", AMOUNTS[key])},
                             "trend": [{"date": q["end"], "gross_profit_cny": 600}]}})

    def refresh(self):
        self.page.evaluate("refreshHome()")

    def row(self, key):
        return self.page.locator(".platform-row").filter(has=self.page.get_by_role("button", name=key, exact=False))

    def amounts(self):
        return [self.row(k).locator("strong").get_attribute("aria-label") for k in ("PS", "XBOX", "PC")]

    def partial(self):
        self.outcomes.update(PS=202, PC=503)
        self.refresh()
        expect(self.status).to_contain_text("读取失败：PC")

    def test_retry_during_sibling_pending(self):
        self.partial()
        expect(self.retry).to_be_visible()
        self.requests.clear()
        self.outcomes["PC"] = 202
        self.retry.evaluate("button=>{button.click();button.click()}")
        expect(self.retry).to_be_hidden()
        self.page.wait_for_timeout(100)
        self.assertEqual([q["platform"] for q in self.requests], ["PC"])
        self.outcomes.update(PS=200, PC=200)
        self.page.clock.fast_forward(3000)
        expect(self.status).not_to_contain_text("正在")
        self.assertEqual(Counter(q["platform"] for q in self.requests), Counter(PS=1, PC=2))

    def test_recheck_preserves_confirmed_money_until_explicit_null(self):
        self.partial()
        self.assertEqual(self.amounts(), ["¥100.00", "¥200.00", "¥300.00"])
        expect(self.status).to_contain_text("平台毛利有值 3/3")
        expect(self.row("PS")).to_contain_text("复核中")
        expect(self.row("PC")).to_contain_text("复核失败")
        self.outcomes["PC"] = 200
        self.overrides["PC"] = {"value": None}
        self.retry.click()
        expect(self.row("PC").locator("strong")).to_have_attribute("aria-label", "—")
        expect(self.status).to_contain_text("平台毛利有值 2/3")
        self.outcomes["PS"] = 200
        self.page.clock.fast_forward(3000)
        expect(self.status).not_to_contain_text("正在")
        self.outcomes["PC"] = 503
        self.refresh()
        expect(self.status).to_contain_text("读取失败：PC")
        self.assertEqual(self.amounts(), ["¥100.00", "¥200.00", "—"])

    def test_new_snapshot_or_cutoff_discards_old_money(self):
        for field, value in (("snapshot","snapshot-b"), ("cutoff","23:58")):
            with self.subTest(field=field):
                setattr(self, field, value)
                self.partial()
                self.assertEqual(self.amounts(), ["—","¥200.00","—"])
                self.outcomes.clear()
                self.retry.click()
                self.page.clock.fast_forward(3100)
                expect(self.status).to_contain_text("平台毛利有值 3/3")

    def test_unpaired_row_cannot_supply_a_retained_value_or_share(self):
        self.overrides={"PS":{"snapshot":"elsewhere"}, "PC":{"cutoff":"22:00"}}
        self.refresh()
        expect(self.row("PS")).to_contain_text("占全站 FC27 发货毛利 待核")
        expect(self.row("PC")).to_contain_text("占全站 FC27 发货毛利 待核")
        self.outcomes["all"] = 202
        self.refresh()
        expect(self.status).to_contain_text("正在复核本区间")
        self.assertEqual(self.amounts(), ["—","¥200.00","—"])
        self.outcomes.update(all=200, PS=202, PC=503)
        self.page.clock.fast_forward(3100)
        expect(self.status).to_contain_text("读取失败：PC")
        self.assertEqual(self.amounts(), ["—","¥200.00","—"])

    def test_old_response_completing_after_rollover_is_ignored(self):
        self.partial()
        # Hold an already returned December response during JSON parsing, past cancellation.
        self.page.evaluate("""() => {
          const original=window.fetch;
          window.fetch=async(...args)=>{
            const response=await original(...args);
            if (new URL(args[0],location.href).searchParams.get('platform')==='PS' && response.status===200) {
              window.fetch=original;
              const parse=response.json.bind(response);
              response.json=async()=>{
                const data=await parse();
                await new Promise(done=>{window.releaseOldJson=done;});
                return data;
              };
            }
            return response;
          };
        }""")
        self.overrides["PS"]={"value":999}
        self.outcomes["PS"]=200
        self.page.clock.fast_forward(3100)
        self.page.wait_for_function("typeof releaseOldJson==='function'")
        self.rollover()
        self.outcomes.clear()
        self.overrides.clear()
        self.retry.click()
        expect(self.page.locator("[data-platform-period]")).to_contain_text("2027-01-01")
        self.page.evaluate("releaseOldJson()")
        expect(self.status).to_contain_text("平台毛利有值 3/3")
        self.assertEqual(self.amounts(), ["¥100.00","¥200.00","¥300.00"])

    def test_denial_and_unmount_clear_retained_rows(self):
        self.partial()
        self.outcomes["PC"] = 403
        self.retry.click()
        expect(self.page.locator("[data-chart-status]")).to_contain_text("权限")
        self.assertEqual(self.page.locator(".platform-row:visible").count(), 0)
        self.outcomes.clear()
        self.refresh()
        expect(self.status).to_contain_text("平台毛利有值 3/3")
        self.partial()
        self.page.evaluate("session.abort()")
        self.assertEqual(self.page.locator(".platform-row").count(), 0)

    def rollover(self):
        self.day, self.cutoff = "2027-01-01", "00:01"
        self.page.clock.set_fixed_time("2026-12-31T16:01:05Z")

    def midnight(self, preset, start, end):
        self.outcomes["PC"] = 503
        if preset=="today":
            self.refresh()
        else:
            self.page.locator(f'[data-range="{preset}"]').click()
        expect(self.status).to_contain_text("读取失败：PC")
        self.requests.clear()
        self.rollover()
        self.outcomes.clear()
        self.retry.click()
        expect(self.status).to_contain_text("平台毛利有值 3/3")
        self.page.wait_for_function("document.querySelector('[data-retry-platform]').hidden")
        self.assertEqual([(q["platform"],q["start"],q["end"]) for q in self.requests],
                         [(k,start,end) for k in AMOUNTS])
        cutoff = "2027-01-01 00:00" if preset=="week" else "2027-01-01 00:01"
        expect(self.page.locator("[data-platform-period]")).to_contain_text(cutoff)

    def test_midnight_today(self):
        self.midnight("today", "2027-01-01 00:00", "2027-01-01 00:00")

    def test_midnight_week(self):
        self.midnight("week", "2026-12-25", "2026-12-31")

    def test_midnight_month(self):
        self.midnight("month", "2027-01-01", "2027-01-01")


if __name__ == "__main__":
    unittest.main(verbosity=2)
