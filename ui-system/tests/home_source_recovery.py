"""Offline Chromium replay of the homepage's FC source states. Run directly with Playwright."""
from collections import Counter
from pathlib import Path
import json
import time
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright

UI = Path(__file__).resolve().parents[1]
NATIVE = UI / "modules/native"
DAY = "2026-12-10"
PERIOD = {"start": DAY + " 00:00", "end": DAY + " 11:13"}


def run():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page()
        counts = Counter()
        state = {"mode": "cold", "xbox": "pending", "pc": "error", "estimate_pending": True}

        def serve(route):
            request = urlsplit(route.request.url)
            q = {k: v[0] for k, v in parse_qs(request.query).items()}
            if request.path == "/":
                return route.fulfill(content_type="text/html", body=(NATIVE / "home-motion.html").read_text("utf-8"))
            key = q.get("platform") or q.get("profile") or request.path.split("/")[-1]
            counts[key] += 1
            http = 200
            if key == "today.json":
                body = dict(date=DAY, currency="USD", metricScope="ALL_WEBSITES", timezone="Asia/Shanghai",
                            period=PERIOD, supplement={"period": PERIOD}, source={"period": PERIOD}, status="available")
            elif key == "targets":
                body = {"period": DAY[:7], "models": {"FC27": {"l1": [{"id": "prof", "val": 99999}]}}}
                if state.get("target_pending"):
                    http, body = 202, {"retryAfter": 2}
            elif key == "FC27":
                period = {"start": DAY[:7] + "-01 00:00", "end": PERIOD["end"]}
                body = {"status": "available", "scopeContractId": "admin-paid-order-labelled-supplement-v3-scope-repeat",
                        "query": q, "profile": {"key": "FC27", "period": period,
                        "supplement": {"filters": {"pay_status": 1}, "metrics": {"revenueUsd": {"unit": "USD"}}},
                        "primary": {"normalisedScope": "all-websites", "metrics": {"profitMarginPct": {"unit": "percent"}}}}}
                if state["estimate_pending"]:
                    http, body = 202, {"retryAfter": 2}
            else:
                outcome = state.get(key.lower(), "ok") if key != "all" else state["mode"]
                if outcome in ("cold", "pending"):
                    http, body = 202, {"data_status": "pending", "retryAfter": 2}
                elif outcome in ("error", "denied"):
                    http, body = (503 if outcome == "error" else 403), {}
                else:
                    partial = key == "PS"
                    coverage = {"status": "partial" if partial else "available",
                                "financial_basis": "classified_order_join", "unmatched_shipping_rows": int(partial)}
                    gap = state.get("gap", 1)
                    subtotal = {"total_rows": 20, "unassigned_rows": gap,
                                "reason": "unassigned_over_limit" if gap > 1 and key != "PC" else "no_assigned_rows" if partial else None,
                                "assigned_gross_profit_cny": None if gap > 1 and key != "PC" else
                                {"PS": None, "XBOX": 0, "PC": -12, "all": None}[key]}
                    if state.get("old_cache"):
                        subtotal = dict(total_rows=None, unassigned_rows=None, assigned_gross_profit_cny=None,
                                        reason="shipping_membership_unverified")
                    body = {"query": q, "snapshot_id": "fixture-b" if key == "PC" else "fixture-a",
                            "source_period": PERIOD, "contractId": "fc27-detail-analytics-v1",
                            "coverage": {"paid_complete": True}, "fc_dashboard": {
                                "contractId": "fc-dashboard-category-v1-20261106", "coverage": coverage, "platform_shipping": subtotal,
                                "totals": {"gross_profit_cny": {"PS": None, "XBOX": 0, "PC": 80, "all": 200}[key]},
                                "trend": [{"date": DAY, "gross_profit_cny": 200}]}}
            route.fulfill(status=http, content_type="application/json", body=json.dumps(body))

        page.route("**/*", serve)
        page.goto("http://home.test/")
        for src in (UI / "components/fs-motion.js", NATIVE / "home-motion-chart.js",
                    NATIVE / "home-motion-platforms.js", NATIVE / "home-motion.js"):
            page.add_script_tag(content=src.read_text("utf-8"))
        page.clock.install(time="2026-12-10T03:13:00Z")
        mounted = time.monotonic()
        page.evaluate("""() => {
          document.documentElement.dataset.fsMotion='off';
          const metrics=Object.fromEntries(['orders','revenueUsd','estimatedProfitUsd','profitMarginPct'].map(k=>[k,{value:5}]));
          window.refreshHome=mountMotionHome({signal:new AbortController().signal,policy:{day:()=>'2026-12-10'},
              mainSite:profile=>({metrics,period:profile.period}),halt:()=>{}});
          refreshHome();
        }""")
        def wait(js):
            page.wait_for_function(js, polling=20, timeout=2500)

        def text(selector):
            return page.locator(selector).inner_text()

        def tick(ms):
            page.clock.fast_forward(ms)
            page.wait_for_timeout(75)

        wait("!document.querySelector('.copy').disabled")
        wait("document.querySelector('[data-goal-target]').textContent.includes('99,999.00')")
        assert page.locator("[data-goal-actual]").get_attribute("aria-label") == "—"
        state["estimate_pending"] = False
        assert counts["all"] == 1 and counts["PS"] == 0
        assert "全站" in text("[data-chart-status]") and "平台" in text("[data-platform-status]"), "ambiguous pending states"
        print(f"Local mount to main cards and configured target: {(time.monotonic()-mounted)*1000:.0f} ms; FC still pending.")
        for delay in (3000, 6000, 12000):
            tick(delay)
        assert counts["all"] == 4, counts
        # A natural refresh on the same selection must not start a second cold FC read.
        page.evaluate("refreshHome()")
        page.wait_for_timeout(80)
        assert counts["all"] == 4, counts
        state["mode"] = "ok"
        tick(24000)
        wait("document.querySelector('[data-chart-status]').textContent.includes('1/1')")
        wait("document.querySelector('[data-platform-status]').textContent.includes('读取失败：PC')")
        assert counts["PS"] == counts["XBOX"] == counts["PC"] == 1, counts
        assert "归属" in text("[data-platform-status]")
        state["xbox"] = "ok"
        tick(3000)
        retry = page.locator("[data-retry-platform]")
        retry.wait_for(state="visible")
        before = counts.copy()
        state["pc"] = "ok"
        retry.click()
        wait("document.querySelector('[data-retry-platform]').hidden")
        assert counts - before == Counter(PC=1), (counts, before)
        def amount(key):
            return page.locator(".platform-row").filter(has=page.get_by_role("button", name=key, exact=False)).locator("strong").get_attribute("aria-label")
        assert [amount(k) for k in ("PS", "XBOX", "PC")] == ["—", "¥0.00", "¥-12.00"]
        gap = page.locator("[data-platform-gap]")
        assert gap.inner_text() == "另有 1 行发货未归属，约占 5%"
        assert "占全站 FC27 发货毛利 待核" in page.locator(".platform-row").last.text_content()
        for missing, expected in ((2, "—"), (0, "¥-12.00")):
            state["gap"] = missing
            page.evaluate("refreshHome()")
            wait("document.querySelector('[data-platform-status]').textContent.startsWith('平台毛利有值')")
            assert amount("PC") == expected
            if missing:
                assert "超过 5%" in text("[data-platform-status]")
            else:
                assert gap.is_hidden()
        state["old_cache"] = True
        page.evaluate("refreshHome()")
        wait("document.querySelector('[data-platform-status]').textContent.startsWith('平台毛利有值 0/3')")
        assert "此快照缺少跨付款状态和日期的订单核验" in text("[data-platform-status]")
        assert gap.is_hidden() and all(amount(k) == "—" for k in ("PS","XBOX","PC"))
        state["old_cache"] = False
        state["gap"] = 1
        state["mode"] = "error"
        page.evaluate("refreshHome()")
        page.locator("[data-retry-fc]").wait_for(state="visible")
        saved=counts.copy()
        state.update(mode="ok", xbox="denied")
        page.locator("[data-retry-fc]").click()
        wait("document.querySelector('[data-chart-status]').textContent.includes('权限')")
        assert counts["PC"] == saved["PC"] and counts["today.json"] == saved["today.json"]
        assert page.locator(".platform-row:visible").count() == 0
        assert gap.is_hidden()
        assert page.locator("[data-read-value]").get_attribute("aria-label") == "—"
        assert page.locator("[data-retry-fc]").is_hidden()
        assert not page.locator(".copy").is_disabled()
        # Full cold timeout, accelerated locally. A 403 from a prior selection has no cached fallback.
        state.update(mode="cold", xbox="ok", target_pending=True)
        saved=counts.copy()
        page.evaluate("refreshHome()")
        wait("document.querySelector('[data-goal-actual]').getAttribute('aria-label')==='$0.25'")
        assert "正在读取" in text("[data-goal-target]")
        state["target_pending"]=False
        # Advance often enough to observe the actual exponential schedule and the last deadline check.
        for seconds in [3]*6+[6,12,24]+[30]*29:
            tick(1000*seconds)
        retry_fc=page.locator("[data-retry-fc]")
        retry_fc.wait_for(state="visible")
        assert "超时" in text("[data-chart-status]")
        attempts=counts["all"]-saved["all"]
        assert 36 <= attempts <= 40 and counts["PS"] == saved["PS"], counts
        state["mode"]="ok"
        retry_fc.click()
        wait("document.querySelector('[data-platform-status]').textContent.includes('平台毛利有值 2/3')")
        print("920 s poll-start budget, continuing 202 responses:", attempts, "all-platform requests, zero filter reads before base.")
        print("Passed cold polling, independent render, partial/zero/mixed snapshot, scoped retries and denial.")
        browser.close()


if __name__ == "__main__":
    run()
