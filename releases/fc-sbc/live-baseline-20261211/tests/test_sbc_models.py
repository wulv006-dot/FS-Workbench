import json
import sys
import tempfile
import unittest
from decimal import Decimal
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import sbc_fakes

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "source"))
sbc_fakes.install()

import repricer
import sbc_db
import webapp
from workbook import SbcRow


def row(set_id, title="Marquee Matchups", coins=21000):
    return SbcRow(title=title, sbc_id=f"gg{set_id}", coins=coins, extend=f"set_id={set_id}",
                  icon_url="https://example.invalid/icon.png")


class FakeAdmin:
    def __init__(self):
        self.authenticated = True
        self.models = {}
        self.edits = []
        self.leave_unknown = False

    def model(self, mid, title, set_id=None, cid=9971):
        extend = [{"key": "tag", "value": "保留"}]
        if set_id:
            extend.append({"key": "set_id", "value": str(set_id)})
        self.models[mid] = {"id": mid, "title": title, "status": 1, "cid": cid,
                            "more": {"extend": extend}}

    def get_model(self, mid):
        return {"data": {"row": self.models[mid]}}

    def list_models(self, *, gid, cid, page, limit):
        rows = [{k: v for k, v in m.items() if k != "more"} for m in self.models.values()
                if cid == m["cid"] or (cid == 9625 and m["cid"] != 10255)]
        return SimpleNamespace(rows=rows, total=len(rows), top_cid=9625)

    def edit_model_more(self, mid, more):
        self.edits.append((mid, more))
        if not self.leave_unknown:
            self.models[mid]["more"] = more


class ComboAutomationTest(unittest.TestCase):
    def setUp(self):
        import sbc_auto
        import sbc_trial
        from unittest.mock import Mock
        self.run_auto = sbc_auto.run
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app = self.app = Mock(OUTPUT_DIR=Path(tmp.name))
        app._auto_settings_load.return_value.data = {"sbc_db_max_age_hours":3}
        self.row = dict(mid=22, sid="55", cid=9971, title="Pick (1 of 2)(Repeatable:3;1-day Refresh)",
                        expires="2099-01-01T00:00:00+08:00", prices=dict(PS="1", XBOX="1", PC="1"),
                        issue="", image="https://b2c-static.p2pah.cn/images/pick.png")
        data = self.snapshot = dict(site=266, rows=[self.row], trials=[dict(mid=31, title="Pick")],
                                    tiers={p: {200: "7"} for p in sbc_trial.AREAS})
        snapshot = patch("sbc_combo.snapshot", return_value=data)
        snapshot.start()
        self.addCleanup(snapshot.stop)
        plan = self.plan = sbc_trial.offer(data, "55")
        self.row.update(combo_mid=31, trial_k=200, model_on=True,
                        ordinary_status=dict(PS=1, XBOX=1, PC=1))
        self.model = dict(id=31, title=plan["title"], status=1, cid=9971, gid=1327,
                          more={"extend": [dict(key="combo_issue", value="55"),
                                           dict(key="combo_until", value=plan["expires"])]})
        app._all_models.return_value = [self.model]
        self.goods = [dict(id=i, mid=31, gid=1327, cid=9971, site_id=266, title=plan["title"],
                           aid=aid, num=1, status=1, price=8, unit_price=8, discount=100)
                      for i, aid in enumerate(sbc_trial.AREAS.values(), 1)]
        app._paged_goods.return_value = self.goods
        self.receipt = app.OUTPUT_DIR / "sbc-combo-55.json"
        self.receipt.write_text(json.dumps(dict(plan=plan, mid=31, goods=dict(PS=1, XBOX=2, PC=3),
                                                events=[[0,"verified"]])), encoding="utf-8")
        c = self.c = app.SESSION.client
        c.get_goods.side_effect = lambda pid: dict(self.goods[pid - 1])
        c.get_model.return_value = {"code":1, "data":{"row":self.model}}
        def edit(pid, unit_price):
            self.goods[pid - 1].update(price=unit_price, unit_price=unit_price)
            return {"code":1}
        c.edit_goods_price.side_effect = edit

    def test_inactive_original_is_visible_without_repricing_the_combo(self):
        self.snapshot["rows"].clear()
        result = self.run_auto(self.app, discover=True)
        self.assertEqual(result["unmatched"], [31])
        self.assertEqual(result["checked"], 0)
        self.c.edit_goods_price.assert_not_called()

    def test_image_download_is_bounded_and_refuses_redirects(self):
        import sbc_auto
        from io import BytesIO
        with patch("sbc_auto.build_opener") as build:
            op = build.return_value
            op.open.return_value = BytesIO(b"image")
            self.assertEqual(sbc_auto.download(self.row["image"]), b"image")
            self.assertIsNone(build.call_args.args[0].redirect_request(None, None, 302, "", {}, "https://elsewhere"))
            with self.assertRaises(ValueError):
                sbc_auto.download("https://elsewhere/images/1.png")
            op.open.assert_called_once_with(self.row["image"], timeout=15)
            op.open.return_value = BytesIO(b"x" * (8 * 1024 * 1024 + 1))
            with self.assertRaisesRegex(ValueError, "8 MB"):
                sbc_auto.download(self.row["image"])

    def test_only_changed_platform_with_locked_quantity_and_readback(self):
        self.row["prices"]["PC"] = "4.125"
        self.assertEqual(self.run_auto(self.app, discover=False, dry_run=True)["changed"], 1)
        self.c.edit_goods_price.assert_not_called()
        result = self.run_auto(self.app, discover=False)
        self.assertTrue(result["ok"], result)
        self.c.edit_goods_price.assert_called_once_with(3, unit_price="11.13")
        self.assertGreaterEqual(self.c.get_goods.call_count, 2)
        self.assertEqual(self.run_auto(self.app, discover=False)["changed"], 0)

    def test_unknown_never_replayed_and_wrong_site_blocks(self):
        self.row["prices"]["PS"] = "1.2"
        self.goods[2]["site_id"] = 0
        self.assertFalse(self.run_auto(self.app, discover=True)["ok"])
        self.c.edit_goods_price.assert_not_called()
        self.goods[2]["site_id"] = 266
        self.c.edit_goods_price.side_effect = TimeoutError("unknown")
        self.assertFalse(self.run_auto(self.app, discover=False)["ok"])
        self.assertFalse(self.run_auto(self.app, discover=False)["ok"])
        self.c.edit_goods_price.assert_called_once()
        self.goods[0].update(price="8.20", unit_price="8.20")
        self.assertTrue(self.run_auto(self.app, discover=False)["ok"])

    def test_discovery_does_not_reopen_manual_stops_or_reuse_receipt(self):
        self.snapshot["trials"].clear()
        self.row.pop("combo_mid")
        self.row.pop("trial_k")
        self.model["status"] = 0
        with patch("sbc_auto.render") as render, patch("sbc_trial.publish") as publish:
            self.run_auto(self.app, discover=True)
            self.app._all_models.return_value = []
            self.run_auto(self.app, discover=True)
            self.receipt.unlink()
            self.run_auto(self.app, discover=False)
            publish.assert_not_called()
            render.side_effect = lambda url, path: path.write_bytes(b"rendered")
            result = self.run_auto(self.app, discover=True)
            self.assertTrue(result["ok"], result)
            publish.assert_called_once()
            self.assertFalse(publish.call_args.args[2].exists())

    def _ordinary(self):
        self.row.update(prices=dict(PS="0.99", XBOX="1", PC="1.50"), model_on=True,
                        ordinary_status=dict(PS=1, XBOX=1, PC=1), pids=dict(PS=11, XBOX=12, PC=13))
        source = dict(id=22, title=self.row["title"], status=1, cid=9971, gid=1327,
                      more={"extend":[dict(key="set_id", value="55")]})
        items = {g["id"]:g for g in self.goods}
        for p, pid in self.row["pids"].items():
            items[pid] = dict(self.goods[pid-11], id=pid, mid=22, title=source["title"],
                              price=self.row["prices"][p], unit_price=self.row["prices"][p])
        self.c.get_goods.side_effect = lambda pid: dict(items[pid])
        self.c.get_model.side_effect = lambda mid: {"code":1,"data":{"row":source if mid==22 else self.model}}
        def status(method, path, json_body):
            self.assertEqual((method, path), ("POST","/admin/goods.Goods/edit"))
            pid = json_body["id"]
            self.assertIn(pid, (11,12,13))
            items[pid]["status"] = json_body["status"]
            return {"code":1}
        self.c._json.side_effect = status
        return items

    def test_ps_controls_only_266_and_reopens_at_one(self):
        items = self._ordinary()
        result = self.run_auto(self.app, discover=False, dry_run=True)
        self.assertEqual(result["ordinary_off"], 3)
        self.c._json.assert_not_called()
        result = self.run_auto(self.app, discover=False)
        self.assertTrue(result["ok"], result)
        self.assertEqual([items[i]["status"] for i in (11,12,13)], [0,0,0])
        self.assertEqual(items[3]["price"], "8.50")
        self.c.edit_model_status.assert_not_called()
        self.row.update(ordinary_status=dict(PS=0, XBOX=0, PC=0))
        self.row["prices"]["PS"] = "1"
        items[11].update(price="1", unit_price="1")
        result = self.run_auto(self.app, discover=False)
        self.assertEqual(result["ordinary_on"], 3, result)
        self.assertEqual([items[i]["status"] for i in (11,12,13)], [1,1,1])
        items[11]["status"] = 0
        self.row["ordinary_status"].update(PS=0, XBOX=1, PC=1)
        self.assertFalse(self.run_auto(self.app, discover=False)["ok"])
        self.assertEqual(items[11]["status"], 0)

    def test_renewal_restores_only_confirmed_automated_stops_at_new_ps_price(self):
        import sbc_combo
        items = self._ordinary()
        self.assertEqual(self.run_auto(self.app, discover=False)["ordinary_off"],3)
        self.snapshot["trials"].clear()
        self.row.pop("combo_mid")
        self.row.pop("trial_k")
        self.row.update(sid="56", ordinary_status=dict(PS=0, XBOX=0, PC=0))
        self.row["prices"]["PS"] = "4.01"
        items[11].update(price="4.01",unit_price="4.01")
        self.c.get_model(22)["data"]["row"]["more"]["extend"][0]["value"] = "56"
        change = dict(mid=22,previous_set_id="55",set_id="56",state="unknown")
        path = self.app.OUTPUT_DIR / "sbc_set_id_receipts.json"
        path.write_text(json.dumps([change]))
        self.assertEqual(sbc_combo.renewed_stops(self.app.OUTPUT_DIR), {})
        path.write_text(json.dumps([dict(change,state="confirmed")]))
        stops = sbc_combo.renewed_stops(self.app.OUTPUT_DIR)
        self.assertEqual(set(stops[22,"56"]),{11,12,13})
        self.row["renewed"] = True
        result = self.run_auto(self.app,discover=True)
        self.assertEqual(result["ordinary_on"],3,result)
        self.assertEqual([items[i]["status"] for i in (11,12,13)], [1,1,1])
        self.assertEqual(sbc_combo.renewed_stops(self.app.OUTPUT_DIR), {})

    def test_never_hide_if_combo_off_and_never_replay_unknown_status(self):
        items = self._ordinary()
        items[1]["status"] = 0
        self.assertFalse(self.run_auto(self.app, discover=False)["ok"])
        self.c._json.assert_not_called()
        items[1]["status"] = 1
        self.c._json.side_effect = TimeoutError("unknown")
        self.assertFalse(self.run_auto(self.app, discover=False)["ok"])
        self.assertFalse(self.run_auto(self.app, discover=False)["ok"])
        self.c._json.assert_called_once()
        items[11]["status"] = 0
        self.row["ordinary_status"]["PS"] = 0
        self.c._json.side_effect = None
        self.assertEqual(self.run_auto(self.app, discover=False, dry_run=True)["ordinary_off"], 2)

    def test_regular_payload_preserves_pick_and_strips_schedule(self):
        import uploader
        body = uploader.build_add_payload(row(55, self.row["title"]), gid=1327, cid=9971,
                                          top_cid=2, price=Decimal("1"), icon_id=12, icon_url="")
        self.assertEqual(body["title"], "Pick (1 of 2)")


class ComboTest(unittest.TestCase):
    def test_rollout_uses_source_category_and_short_names_without_losing_pick_count(self):
        import sbc_trial
        raw = dict(mid=222, cid=10203, sid="257", title="Pick (1 of 2)(Repeatable:3;1-day Refresh)",
                   issue="", image="https://img/test", expires="2027-01-01T00:00:00+08:00",
                   prices=dict(PS="1", XBOX="1.9", PC="1.99999"))
        data = dict(site=266, rows=[raw], tiers={p: {200:"7.50",100:"4.01"} for p in sbc_trial.AREAS})
        plan = sbc_trial.offer(data, "257")
        self.assertEqual(plan["title"], "[SBC + 200K Coins] Pick (1 of 2)")
        self.assertIn("<strong", plan["description"])
        self.assertIn("200,000", plan["description"])
        self.assertIn("color:", plan["description"])
        self.assertEqual(plan["prices"]["PC"], "9.50")
        self.assertEqual(sbc_trial.payload(plan, 910, "picture")["cid"], 10203)
        raw["prices"]["PC"] = "5"
        self.assertEqual(sbc_trial.offer(data, "257")["k"], 200)
        raw["prices"]["PS"] = "2"
        self.assertEqual(sbc_trial.offer(data, "257")["k"], 100)
        raw["prices"]["PS"] = "4"
        self.assertIsNone(sbc_trial.offer(data, "257"))
        raw.update(trial_k=100, title="Matchups(Non-repeatable)")
        self.assertEqual(sbc_trial.offer(data, "257")["title"], "[SBC + 100K Coins] Matchups")
        raw["issue"] = "同一期次重复"
        with self.assertRaises(ValueError):
            sbc_trial.offer(data, "257")


    def test_two_phase_listing_checks_prices_before_enable_and_never_replays(self):
        import sbc_trial
        import hashlib
        from unittest.mock import Mock
        now = datetime.now(timezone.utc)
        data = dict(site=266, rows=[dict(mid=45296325, cid=9971, sid="253",
                    title="Marquee Matchups(Non-repeatable)", expires=now.isoformat(),
                    prices=dict(PS="2.8", XBOX="2.8", PC="3.4567"), issue="")],
                    tiers={p: {100: v} for p, v in zip(sbc_trial.AREAS, ["3.98", "4.26", "4.45"])})
        expected = {"PS": "6.78", "XBOX": "7.06", "PC": "7.91"}
        for fail in (False, True, "resume", "other_writer"):
            app = Mock()
            client = app.SESSION.client
            models, goods = [], []
            app._all_models.side_effect = lambda cid: models
            app._paged_goods.side_effect = lambda **kw: goods
            app._auto_settings_load.return_value.data = {"sbc_db_max_age_hours": 3}
            client.upload_image.return_value = {"id": 22}
            client.add_model.side_effect = lambda m: models.append(dict(m, id=95)) or {"code": 1}
            client.get_model.side_effect = lambda mid: {"data": {"row": models[0]}}

            def shelves(**opts):
                self.assertEqual(opts["site_ids"], [266])
                self.assertEqual(opts["model_ids"], [95])
                for i, aid in enumerate(opts["aids"], 1):
                    goods.append(dict(models[0], id=i, mid=95, aid=aid, site_id=266, num=1,
                                      unit_price=models[0]["price"]))
                return {"code": 1}

            def reprice(gid, unit_price):
                self.assertEqual(int(models[0]["status"]), 0)
                goods[gid - 1].update(price=unit_price, unit_price=unit_price)
                if fail is True:
                    raise TimeoutError()
                return {"code": 1}

            def enable(mid, status):
                self.assertEqual(mid, 95)
                self.assertEqual([str(g["price"]) for g in goods], list(expected.values()))
                for item in models + goods:
                    item["status"] = status
                return {"code": 1}

            client.shelves.side_effect = shelves
            client.edit_goods_price.side_effect = reprice
            client.edit_model_status.side_effect = enable
            with tempfile.TemporaryDirectory() as tmp, patch("sbc_combo.snapshot", return_value=data):
                app.OUTPUT_DIR = Path(tmp)
                path = Path(tmp) / "card.png"
                path.write_bytes(b"test")
                def run(**opts):
                    plan = dict(sbc_trial.offer(data, "253"), prices=expected)
                    return sbc_trial.publish(app, "253", path, plan,
                                             image_sha=hashlib.sha256(b"test").hexdigest(), **opts)

                if fail == "other_writer":
                    (Path(tmp) / "sbc-combo-253.pricing").touch()
                    with self.assertRaises(FileExistsError):
                        run()
                    client.edit_goods_price.assert_not_called()
                    client.edit_model_status.assert_not_called()
                elif fail == "resume":
                    original = app._paged_goods.side_effect
                    def partial(**kw):
                        return goods[:1] if goods else []
                    app._paged_goods.side_effect = partial
                    with patch("time.sleep"), self.assertRaises(ValueError):
                        run()
                    app._paged_goods.side_effect = original
                    data["rows"][0]["prices"]["PS"] = "2.7"
                    with self.assertRaises(ValueError):
                        run(resume_mid=95)
                    expected["PS"] = "6.68"
                    result = run(resume_mid=95)
                    self.assertEqual(result["events"][-1][-1], "verified")
                    self.assertEqual(result["initial_prices"]["PS"], "6.78")
                    self.assertEqual(result["plan"]["prices"]["PS"], "6.68")
                    with self.assertRaises(ValueError):
                        run(resume_mid=95)
                elif fail:
                    with self.assertRaises(TimeoutError):
                        run()
                    client.edit_model_status.assert_not_called()
                else:
                    result = run()
                    self.assertEqual(result["events"][-1][-1], "verified")
                with self.assertRaises(ValueError):
                    run()
                client.add_model.assert_called_once()
                client.shelves.assert_called_once()


    def test_relisting_cannot_bypass_same_issue_with_a_shorter_or_different_title(self):
        import sbc_trial
        model = dict(id=955, status=0, title="[SBC + 200K Coins] Matchups(Non-repeatable)",
                     more={"extend": [{"key": "combo_issue", "value": "55"},
                                      {"key": "combo_until", "value": "2027-01-01T05:12:00+08:00"}]})
        self.assertEqual(sbc_trial.existing(None, [model], dict(sid="55", title="[SBC + 100K Coins] Matchups")), [955])
        self.assertEqual(sbc_trial.existing(None, [model], dict(sid="66", title="[SBC + 200K Coins] Matchups")), [955])
        model["more"]["extend"][1]["value"] = "2020-01-01T00:00:00+08:00"
        new = dict(sid="66", title="[SBC + 200K Coins] Matchups", expires="2099-01-01T00:00:00+08:00")
        self.assertEqual(sbc_trial.existing(None, [model], new), [])
        self.assertEqual(sbc_trial.existing(None, [model], dict(new, sid="55")), [955])
        self.assertEqual(sbc_trial.existing(None, [dict(model, status=1)], new), [955])

    def test_combo_is_separate_and_expires_with_source(self):
        import sbc_combo
        from sbc_trial import offer, payload, verify_goods
        data = dict(site=266, rows=[dict(mid=46029677, cid=9971, sid="245", title="3x 80+ Upgrade",
                    expires="2026-12-15T02:00:03+08:00", prices=dict(PS=".40914", XBOX=".40768", PC=".42474"),
                    issue="")], tiers={p: {200: v} for p, v in zip(sbc_combo.AREAS, ["7.96", "8.52", "8.9"])})
        plan = offer(data, "245")
        self.assertEqual(plan["prices"], {"PS": "8.37", "XBOX": "8.93", "PC": "9.32"})
        self.assertEqual(plan["title"], "[SBC + 200K Coins] 3x 80+ Upgrade")
        model = dict(payload(plan, 34, "image"), id=57)
        self.assertEqual(int(model["status"]), 0)
        self.assertIsNone(webapp.sbc_models.model_set_id(model))
        self.assertEqual(webapp.sbc_models.expiry_key(model), ("245", data["rows"][0]["expires"]))
        self.assertEqual(sbc_combo.catalog_rows([dict(model, status=1)], [], None), [])
        goods = [dict(id=i, site_id=266, mid=57, gid=1327, cid=9971, title=plan["title"],
                      aid=aid, num=1, discount=100, price=plan["prices"][p],
                      unit_price=plan["prices"][p], status=1) for i, (p, aid) in enumerate(sbc_combo.AREAS.items(), 1)]
        self.assertEqual(len(verify_goods(goods, 57, plan)), 3)
        templates = [dict(g, id=100 + g["id"], site_id=0) for g in goods]
        self.assertEqual([g["id"] for g in verify_goods(templates + goods, 57, plan).values()], [1, 2, 3])
        with self.assertRaises(ValueError):
            verify_goods(templates + goods[:2], 57, plan)
        with self.assertRaises(ValueError):
            verify_goods(templates + goods + [dict(goods[0], site_id=38)], 57, plan)
        for bad in [goods[:2], goods + [dict(goods[0], site_id=1)], [dict(goods[0], price="1")] + goods[1:]]:
            with self.assertRaises(ValueError):
                verify_goods(bad, 57, plan)
        data["rows"][0]["sid"] = "777"
        with self.assertRaises(ValueError):
            offer(data, "245")


    def test_preview_admin_get_only_and_no_collection(self):
        import sbc_combo
        handler = object.__new__(webapp.Handler)
        handler.headers = {"X-SBC-User": "test", "X-SBC-Role": "readonly"}
        handler.path = webapp.BASE_PREFIX + "/api/sbc-combo-preview"
        handler._json = lambda obj, code=200: (obj, code)
        with patch.object(handler, "_json") as denied:
            handler.do_GET()
            self.assertEqual(denied.call_args.args[1], 403)
        handler.headers["X-SBC-Role"] = "admin"
        session = webapp.Session()
        session.client = FakeAdmin()
        products = {key: (i, aid) for i, (key, aid) in enumerate(sbc_combo.AREAS.items(), 1)}
        calls = []

        def read(method, path, params):
            calls.append((method, path))
            pid = params["id"]
            data = {"id": pid, "site_id": 266, "aid": list(sbc_combo.AREAS.values())[pid - 1],
                    "gid": 1327, "cid": 9623, "mid": 41217957, "unit": "K", "status": 1,
                    "more": {"gold": [100], "price": [4], "give": [0]}}
            return {"code": 1, "data": {"row": data}}

        session.client._json = read
        with patch.object(webapp, "SESSION", session), patch.object(webapp, "_all_models", return_value=[]), \
                patch.object(webapp, "_paged_goods", return_value=[]) as goods, \
                patch.object(webapp, "_auto_settings_load", return_value=SimpleNamespace(
                    data={"sbc_db_max_age_hours": 3})), \
                patch.dict(sys.modules, fc_purchase_rate=SimpleNamespace(PRODUCTS=products)), \
                patch.object(sbc_db.Catalog, "fetch", return_value=SimpleNamespace(
                    now=datetime.now(timezone.utc))) as catalog:
            result, code = handler.do_GET()
            self.assertEqual(code, 200)
            self.assertTrue(result["ok"])
            goods.assert_called_once_with(cid=9625, site_id=266)
            self.assertIs(catalog.call_args.kwargs["trigger"], False)
            self.assertEqual(calls, [("GET", "/admin/goods.Goods/edit")] * 3)

    def test_combo_report_uses_original_paid_quantity_and_deduplicated_shipping(self):
        import sbc_combo
        now = datetime(2026, 12, 12, 4, tzinfo=timezone.utc)
        paid = {"site": 266, "order": "A", "paid_at": now, "usd": "23.82",
                "items": [{"k": 100, "quantity": 3}]}
        shipped = {"site": 266, "order": "A", "id": 1, "traded_at": now,
                   "sales_cny": "60.45", "cost_cny": "50"}
        self.assertIsNone(sbc_combo.report(now)["今日"]["usd"])
        yesterday = dict(paid, order="B", paid_at=datetime(2026, 12, 11, 15, tzinfo=timezone.utc))
        res = sbc_combo.report(now, [paid, paid, yesterday, dict(paid, site=1)],
                               [shipped, shipped, dict(shipped, id=2)])
        self.assertEqual(res["今日"], dict(orders=1, usd="23.82", average="23.82",
                                          coins=300, gross="20.90", gaps=0))
        self.assertEqual(res["昨日"]["orders"], 1)
        self.assertEqual(res["近 7 天"]["orders"], 2)
        gaps = sbc_combo.report(now, [paid], [dict(shipped, cost_cny=None)])["今日"]
        self.assertEqual(gaps["gaps"], 1)
        self.assertIsNone(gaps["gross"])
        with self.assertRaises(ValueError):
            sbc_combo.report(now, [paid, dict(paid, usd="40")], [])

    def test_combos_take_the_exact_paid_tier_only(self):
        import sbc_combo
        row = {"id": 33, "site_id": 266, "aid": 21587, "gid": 1327, "cid": 9623,
               "mid": 41217957, "unit": "K", "status": 1,
               "more": {"gold": [100, 200, 300], "give": [0, 0, 10], "price": [4, 7.91, 12]}}
        prices = sbc_combo.paid_prices(row, 33, 21587)
        self.assertEqual(prices, {100: "4", 200: "7.91"})
        for field in ("gid", "mid", "id", "status", "aid", "site_id", "cid", "unit"):
            with self.assertRaises(ValueError):
                sbc_combo.paid_prices(dict(row, **{field: 0}), 33, 21587)
        row["more"]["gold"][2] = 200
        with self.assertRaises(ValueError):
            sbc_combo.paid_prices(row, 33, 21587)


    def test_preview_matches_unique_live_main_site_rows_and_current_set(self):
        import sbc_combo
        now = datetime(2026, 12, 12, tzinfo=timezone.utc)
        catalog = sbc_db.Catalog([dict(set_id=17, name="Pick", updated_at=now.isoformat(),
                                      time_left="2026-12-15 01:00:00")], now=now, max_age_hours=3)
        model = dict(id=91, title="Pick(Repeatable:3)", status=1, cid=9971,
                     more={"extend": [{"key": "set_id", "value": "17"}]},
                     full_url="https://b2c-static.p2pah.cn/images/pic.png")
        goods = [dict(id=aid, mid=91, gid=1327, cid=9971, site_id=266, status=1,
                      aid=aid, num=1, price=price)
                 for aid, price in [(21587, "1.90"), (21585, "1.85"), (21589, "2.05")]]
        def check(rows, models=None):
            return sbc_combo.catalog_rows(models or [model], rows, catalog)
        self.assertEqual(check(goods)[0]["prices"]["PC"], "2.05")
        client = FakeAdmin()
        client.models[91] = model
        for more in (None, {}):
            found = sbc_combo.catalog_rows([dict(model, more=more)], goods, catalog, client=client)
            self.assertEqual(found[0]["sid"], "17")
        self.assertFalse(check(goods)[0]["issue"])
        for rows in (goods[:2], goods + [dict(goods[0], id=93)],
                     goods[:2] + [dict(goods[2], site_id=0)], goods[:2] + [dict(goods[2], price=0)]):
            self.assertTrue(check(rows)[0]["issue"])
        self.assertTrue(all(r["issue"] for r in check(goods, [model, dict(model, id=92)])))
        self.assertEqual(check([], [dict(model, status=0)]), [])
        stopped = [dict(g, status=0, title=model["title"], unit_price=g["price"], discount=100) for g in goods]
        self.assertEqual(check(stopped, [dict(model, status=0)]), [])
        def retained(source, rows, sid="17"):
            return sbc_combo.catalog_rows([source], rows, catalog, live_issues={sid})
        self.assertFalse(retained(dict(model, status=0), stopped)[0]["issue"])
        self.assertEqual(retained(dict(model, status=0), stopped, "18"), [])
        self.assertEqual(retained(model, stopped)[0]["ordinary_status"], dict(PS=0, XBOX=0, PC=0))
        new = sbc_combo.catalog_rows([model], stopped, catalog, renewed={(91,"17"):{21587,21585,21589}})
        self.assertTrue(new[0]["renewed"])
        self.assertFalse(new[0]["issue"])
        manual = sbc_combo.catalog_rows([model], stopped, catalog, renewed={(91,"17"):{21587,21585}})
        self.assertTrue(manual[0]["issue"])
        self.assertTrue(retained(model, [*stopped, goods[0]])[0]["issue"])
        self.assertTrue(retained(model, [*stopped[:2],dict(stopped[2],price=0)])[0]["issue"])
        self.assertTrue(retained(model, [*stopped[:2],dict(stopped[2],site_id=0)])[0]["issue"])
        catalog.now = datetime(2026, 12, 16, tzinfo=timezone.utc)
        self.assertTrue(check(goods)[0]["issue"])


class ModelTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.admin = FakeAdmin()
        session = webapp.Session()
        session.client = self.admin
        session.reprice_settings = repricer.Settings(self.root / "pricing.json")
        self.session = session
        bundle_config = self.root / "bundle-config.json"
        bundle_config.write_text('{"bundles":[]}')
        binding = patch.object(webapp, "BUNDLE_CONFIG", bundle_config)
        binding.start()
        self.addCleanup(binding.stop)
        with_session = patch.multiple(webapp, SESSION=session, AUTO_SETTINGS=self.root / "auto.json",
                                      DELIST_RECEIPTS=self.root / "delist.json")
        with_session.start()
        self.addCleanup(with_session.stop)

    def test_marquee_does_not_reopen_from_ambiguous_or_unexpired_data(self):
        from datetime import timedelta
        from sbc_models import check_marquee, match_listings
        self.admin.model(80, "Marquee Matchups", 41)
        self.admin.models[80].update(status=0, is_put=1, gid=1327)
        choices = [row(44), row(45)]
        matches = match_listings(self.admin, self.admin.models.values(), choices)
        self.assertFalse(any(m.change for m in matches.values()))
        now = datetime.now(timezone.utc)
        for days, age in [(1, 0), (-1, 5)]:
            catalog = sbc_db.Catalog([
                dict(set_id=41, name="Marquee Matchups", updated_at=now.isoformat(),
                     time_left=(now + timedelta(days=days)).isoformat()),
                dict(set_id=44, name="Marquee Matchups", updated_at=(now - timedelta(hours=age)).isoformat(),
                     time_left=(now + timedelta(days=7)).isoformat())], now=now, max_age_hours=3)
            with self.assertRaises(ValueError):
                check_marquee(catalog, "41", "44")
        for sid, name in [(3, "Intro to Upgrade SBCs"), (10, "League &amp; Nation Advanced"),
                          (153, "Gallery Milestone SBC")]:
            candidate = row(sid, name)
            hold = match_listings(self.admin, [], [candidate])[id(candidate)]
            self.assertFalse(hold.change)
            self.assertIn("停售", hold.message)

    def test_overview_only_hides_missing_prices_for_a_complete_live_combo(self):
        from sbc_board import overview
        now = datetime.now(timezone.utc)
        cat = sbc_db.Catalog([dict(set_id=44, name="New", updated_at=now.isoformat(),
                                   time_left="2099-10-04 00:00:00", ps_price=33000)], now=now, max_age_hours=3)
        self.admin.model(81, "New", 44)
        self.admin.model(82, "[SBC + 200K Coins] New")
        self.admin.models[82]["more"]["extend"] = [dict(key="combo_issue",value="44"),
                                                    dict(key="combo_until",value="2099-10-04T00:00:00Z")]
        goods = [repricer.row_from_api(dict(id=mid+aid, mid=mid, site_id=266, aid=aid, price="0.92",
                                             status=int(mid==82))) for mid in (81,82) for aid in (21585,21587,21589)]
        args = (self.admin,cat,list(self.admin.models.values()),goods,{"min_coins":10000,"delist_protect":[]},
                self.root / "monitor.json")
        report = overview(*args)
        self.assertEqual(report["alerts"],0)
        self.assertIn("仅售组合", report["rows"][0]["reason"])
        goods.pop()
        self.assertEqual(overview(*args)["alerts"],1)

    def test_overview_read_only_distinguishes_missing_set_from_bad_price(self):
        from sbc_board import overview
        now = datetime.now(timezone.utc)
        cat = sbc_db.Catalog([dict(set_id=44, name="New", updated_at=now.isoformat(),
                                    time_left="2099-10-04 00:00:00", ps_price=33000)],
                             now=now, max_age_hours=3)
        self.admin.model(81, "Protected")
        goods = [repricer.row_from_api(dict(id=aid, mid=81, site_id=266, aid=aid, price="2.25"))
                 for aid in (21585, 21587, 21589)]
        path = self.root / "monitor.json"
        args = (self.admin, cat, list(self.admin.models.values()), goods,
                {"min_coins": 10000, "delist_protect": ["Pro*"]}, path)
        report = overview(*args)
        self.assertFalse(path.exists())
        self.assertEqual((report["gaps"], report["alerts"], report["monitored"]), (1, 0, 1))
        self.assertIn("下架保护", report["rows"][-1]["reason"])
        self.assertEqual(report["rows"][0]["state"], "new")
        goods.pop()
        self.assertEqual(overview(*args, record=True)["alerts"], 1)
        self.assertTrue(path.exists())
        self.assertFalse(self.admin.edits)

    def test_new_listing_defaults_match_schedule_without_changing_pack_repricing(self):
        settings = webapp._auto_settings_load()
        settings.update({"markup": "1.2", "pack_markup": "1", "fee": "0.18"})
        settings.save()
        self.session.reprice_settings.pack_markup = Decimal("1.09")
        self.assertEqual(webapp.listing_defaults(), {"markup": "1.2", "pack_markup": "1", "base_fee": "0.18"})
        self.session.rows = [row(41, "SBC", 20000), SbcRow(title="Pack", cid=10255,
                             sbc_id="fg999", coins=20000, icon_url="https://example.invalid/pack.png")]
        with patch.object(webapp, "_price_inputs", return_value=(None, Decimal(".001"))), \
                patch.object(webapp.sbc_art, "prepare"):
            webapp._plan_now({})
            self.assertEqual([r.price_usd for r in self.session.rows], [Decimal("24.22"), Decimal("20")])
        self.assertEqual(self.session.reprice_settings.pack_markup, Decimal("1.09"))

    def test_monitor_reuses_report_until_scheduled_or_explicit_refresh(self):
        with patch.object(webapp, "OUTPUT_DIR", self.root), patch.object(webapp.sbc_db.Catalog, "fetch"), \
                patch.object(webapp, "_all_models"), patch.object(webapp, "_paged_goods"), \
                patch.object(webapp.sbc_board, "overview", return_value={"ok": True, "rows": []}) as scan:
            webapp.maintenance_overview()
            webapp.maintenance_overview()
            self.assertEqual(scan.call_count, 1)
            webapp.maintenance_overview(record=True)
            webapp.maintenance_overview()
            self.assertEqual(scan.call_count, 2)
            webapp.maintenance_overview(refresh=True)
            self.assertEqual(scan.call_count, 3)

    def test_pc_listing_no_console_substitution(self):
        card = row(45, "Test SBC")
        self.assertIsNone(card.effective_price(Decimal(".001"), pc=True))
        card.coins_pc = 30000
        self.assertEqual(card.effective_price(Decimal(".001"), Decimal(1), Decimal(0), pc=True),
                         Decimal("30.00"))

    def test_art_priority_matches_manual_upload_then_verified_card_then_original(self):
        import sbc_art
        candidate = row(44, "New")
        candidate.icon_path = self.root / "manual.png"
        candidate.icon_path.write_bytes(b"manual")
        entry = dict(name="New", reward_type="player", reward_rating=86, reward_version="Showdown",
                     reward_img="https://cdn3.futbin.com/content/fifa27/img/players/p123.png")
        source = dict(resource_id=123, playerid=1, futbin_id=22, rating=86, rare_type_name="Showdown")
        with patch.object(sbc_art.Catalog, "fetch", return_value=SimpleNamespace(items={"44": entry})), \
                patch.object(sbc_art, "player_rows", return_value=[source]), \
                patch.object(sbc_art, "render", return_value=(b"verified", (440, 540), "card")) as render:
            def prepare():
                sbc_art.prepare([candidate], self.root, self.root / "raw", 3, lambda msg: None)
            prepare()
            self.assertEqual(candidate.icon_path.read_bytes(), b"manual")
            render.assert_not_called()
            candidate.icon_path = None
            prepare()
            self.assertEqual(candidate.icon_path.read_bytes(), b"verified")
            render.side_effect = ValueError("no art")
            candidate.icon_path = None
            prepare()
            self.assertIsNone(candidate.icon_path)
            self.assertEqual(candidate.icon_url, "https://example.invalid/icon.png")

    def test_art_requires_unique_reward_card(self):
        from sbc_art import reward_card
        item = {"reward_type": "player", "reward_rating": 86, "reward_version": "Seriea Potm",
                "reward_img": "https://cdn3.futbin.com/content/fifa27/img/players/p50567.png?w=485"}
        player = {"resource_id": 50567, "playerid": 321, "rating": 86, "rare_type_name": "Serie A POTM",
                  "futbin_id": 243}
        self.assertEqual(reward_card(item, [player]), player)
        for candidates in ([player, player], [dict(player, rating=81)],
                           [dict(player, rare_type_name="Rare")], [dict(player, resource_id=123)]):
            self.assertIsNone(reward_card(item, candidates))

    def test_platform_monitor_never_borrows_console_cost(self):
        from sbc_board import prices
        goods = [repricer.row_from_api({"aid": aid, "price": "3.61"}, rate=Decimal("0.00004"))
                 for aid in (21589, 21585, 21587)]
        baseline = {}
        first = prices(goods, {"ps_price": 17000}, "44", {}, baseline, 100)
        self.assertEqual([entry["coins"] for entry in first], [17000, 17000, None])
        self.assertIn("缺挑战成本", first[-1]["issue"])
        second = prices(goods, {"ps_price": 21000, "pc_price": 100000}, "44", baseline, {}, 15000)
        self.assertEqual(second[-1]["coins"], 100000)
        self.assertIn("低于", second[-1]["issue"])
        self.assertIn("未变", second[0]["issue"])
        self.assertNotIn("未变", prices(goods, {"ps_price": 21000}, "45", baseline, {}, 15000)[0]["issue"])

    def test_bundle_removal_requires_confirmed_off_sale_bindings(self):
        retired = {"id": "old", "title": "Old", "products": {"ps": 101, "pc": 102}}
        other = {"id": "keep", "title": "Keep", "products": {"ps": 103},
                 "players": [{"futbin_id": 3, "position": ""}, {"futbin_id": 4, "position": "ST"}]}
        cfg = {"revision": 12, "settings": {"private": "not for export"}, "bundles": [retired, other]}
        webapp.BUNDLE_CONFIG.write_text(json.dumps(cfg))
        raw = [{"id": pid, "gid": 1327, "mid": 7, "title": "Old", "aid": aid, "cid": 10255,
                "site_id": 0, "status": 0} for pid, aid in [(101, 21587), (102, 21589)]]
        with patch.object(webapp, "_paged_goods", return_value=raw):
            view = webapp.bundle_inventory()
            self.assertEqual(view["removable"], ["old"])
            self.assertNotIn("remaining", view)
            plan = webapp.bundle_inventory("old")
            self.assertEqual(plan["revision"], 12)
            self.assertEqual(plan["remaining"], [other])
            self.assertNotIn("settings", plan)
            self.assertEqual(json.loads(webapp.BUNDLE_CONFIG.read_text()), cfg)
            for mismatch in ({"status": 1}, {"status": None}, {"status": 2}, {"aid": 21585},
                             {"title": "Another"}, {"site_id": 266}, {"gid": 1}, {"cid": 9971}):
                with self.subTest(mismatch=mismatch), patch.dict(raw[1], mismatch):
                    self.assertNotIn("remaining", webapp.bundle_inventory("old"))
            raw.pop()
            self.assertNotIn("remaining", webapp.bundle_inventory("old"))
            self.assertNotIn("remaining", webapp.bundle_inventory("unknown"))

    def test_bundle_inventory_does_not_replace_pack_editing_scope(self):
        raw = [{"id": i, "mid": i, "aid": 21587, "cid": 10255, "status": 1,
                "site_id": site, "price": "2.19"} for i, site in [(100, 0), (101, 0), (102, 266)]]
        previous = self.session.goods_rows
        webapp.BUNDLE_CONFIG.write_text('{"bundles":[{"id":"a","title":"A","products":{"ps":101,"pc":102}}]}')
        with patch.object(webapp, "_paged_goods", return_value=raw):
            inventory = webapp.bundle_inventory()
        self.assertEqual(set(inventory["products"]), {101})
        self.assertEqual(inventory["products"][101]["price"], "2.19")
        self.assertIs(previous, self.session.goods_rows)

    def test_bundle_exclusion_tracks_product_ids_and_rechecks_at_write(self):
        config = self.root / "bundles.json"
        self.session.goods_rows = [repricer.row_from_api(
            {"id": i, "mid": i, "cid": 10255, "title": "Same name", "status": 1, "price": 1})
            for i in (101, 102)]
        calls = []
        self.admin.edit_goods_price = lambda gid, **kw: calls.append(gid) or {"code": 1}
        with patch.object(webapp, "BUNDLE_CONFIG", config):
            config.write_text('{"bundles":[{"products":{"ps":101}}]}')
            self.assertEqual([r["bundle"] for r in webapp.goods_view(self.session.goods_rows)], [True, False])
            with patch.object(webapp, "do_reprice", return_value={"ok": True}) as write:
                webapp._step_reprice()
                write.assert_called_once_with({"items": [{"goods_id": 102}]})
            config.write_text('{"bundles":[{"products":{"pc":102}}]}')
            result = webapp.do_reprice({"items": [{"goods_id": 102, "price": "3.00"}]})
            self.assertFalse(result["ok"])
            self.assertIn("Bundle", result["error"])
            self.assertFalse(calls)
            config.write_text('{}')
            with self.assertRaises(ValueError):
                webapp.bundle_ids()

    def test_only_packs_can_write_even_with_explicit_target(self):
        self.session.goods_rows = [repricer.row_from_api(
            {"id": cid, "mid": cid, "cid": cid, "status": 1, "price": 1, "discount": 80})
            for cid in (9971, 10203, 10931, 0, 10255)]
        calls = []
        self.admin.edit_goods_price = lambda gid, **kw: calls.append((gid, kw)) or {"code": 1}
        result = webapp.do_reprice({"items": [{"goods_id": r.goods_id, "price": "3.00"}
                                              for r in self.session.goods_rows]})
        self.assertEqual(calls, [(10255, {"unit_price": "3.00", "discount": None})])
        self.assertEqual(result["changed"], 1)
        self.assertFalse(webapp.do_reprice({"items": [{"goods_id": 10931, "price": "1.00"}]})["ok"])
        self.assertEqual(len(calls), 1)
        with patch.object(webapp, "do_reprice", return_value={"ok": True}) as write:
            webapp._step_reprice()
            write.assert_called_once_with({"items": [{"goods_id": 10255}]})

    def test_在售的同名新一期沿用原模型并保存金币数(self):
        self.admin.model(80, "Marquee Matchups(Non-repeatable)", 41)
        self.session.rows = [row(44)]
        with patch.object(webapp, "_price_inputs", return_value=(None, Decimal("0.001"))), \
                patch.object(webapp, "OUTPUT_DIR", self.root):
            outcome = webapp.do_execute({})
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["created"], 0)
        self.assertEqual(self.admin.edits, [(80, {"extend": [
            {"key": "tag", "value": "保留"}, {"key": "set_id", "value": "44"}]})])
        self.assertEqual(self.session.rows[0].model_id, 80)
        persisted = repricer.Settings(self.root / "pricing.json")
        self.assertEqual(persisted.coins_for(model_id=80, title=""), 21000)

    def test_填金币优先使用期次且仅为无期次的模型回退标题(self):
        self.admin.model(80, "Marquee Matchups", 44)
        self.admin.model(81, "Marquee Matchups", 43)
        self.admin.model(82, "One title", 55)
        self.admin.model(83, "One title(Non-repeatable)")
        self.session.rows = [row(43, coins=17000), row(44, coins=23000), row(54, "One title", 26000)]
        self.session.goods_rows = [
            repricer.row_from_api({"id": mid, "mid": mid, "title": model["title"], "cid": 9971})
            for mid, model in self.admin.models.items()]
        result = webapp._step_fill_coins()
        self.assertEqual(result["filled"], 3)
        settings = repricer.Settings(self.root / "pricing.json")
        self.assertEqual([settings.coins_for(model_id=mid, title="") for mid in (80, 81, 82, 83)],
                         [23000, 17000, None, 26000])

    @patch.object(webapp.sbc_art, "prepare")
    def test_回读不一致停止后续步骤并仅核对原操作(self, prepare):
        self.admin.model(80, "Marquee Matchups", 41)
        self.session.rows = [row(44), row(45, "Another SBC")]
        with patch.object(webapp, "_price_inputs", return_value=(None, Decimal("0.001"))), \
                patch.object(webapp, "OUTPUT_DIR", self.root):
            self.admin.leave_unknown = True
            first = webapp.do_execute({})
            self.assertFalse(first["ok"])
            self.assertEqual(first["state"], "unknown")
            second = webapp.do_execute({})
            self.assertEqual(second["state"], "unknown")
            self.assertEqual(len(self.admin.edits), 1)
            receipts = self.root / "sbc_set_id_receipts.json"
            operation = json.loads(receipts.read_text(encoding="utf-8"))[0]["operation_id"]

            mid, more = self.admin.edits[0]
            self.admin.models[mid]["more"] = more
            self.session.rows = [row(44)]
            self.assertTrue(webapp.do_execute({})["ok"])
            confirmed = json.loads(receipts.read_text(encoding="utf-8"))
            self.assertEqual([(r["operation_id"], r["state"]) for r in confirmed], [(operation, "confirmed")])
            self.assertEqual(len(self.admin.edits), 1)

    def test_combo_not_delisted_by_title_or_missing_source(self):
        self.session.rows = [row(44)]
        for mid, year in [(74, "2020"), (75, "2099")]:
            self.admin.model(mid, "[SBC + 100K Coins] Marquee Matchups")
            self.admin.models[mid]["more"]["extend"] = [
                {"key": "combo_issue", "value": str(mid)},
                {"key": "combo_until", "value": year + "-01-01T00:00:00+08:00"}]
        with patch.object(sbc_db.Catalog, "fetch", side_effect=sbc_db.CatalogUnavailable("offline")):
            result = webapp.do_delist({"dry_run": True})
        self.assertEqual((result["delisted"], result["kept"]), (1, 1))
        self.assertEqual(result["details"][0]["mid"], 74)
        self.admin.model(76, "Ordinary product")
        with patch.object(sbc_db.Catalog, "fetch", side_effect=sbc_db.CatalogUnavailable("offline")):
            expiry = webapp.do_delist({"dry_run": True}, combos_only=True)
        self.assertEqual([r["mid"] for r in expiry["details"]], [74])

    def test_精确下架区分同名两期并保留保护名单与未知截止(self):
        for mid, name, set_id in [(80, "Marquee Matchups", 43), (81, "Marquee Matchups", 44),
                                  (82, "Protected", 45), (83, "Unmatched", 46),
                                  (84, "Legacy without set_id", None)]:
            self.admin.model(mid, name, set_id)
        self.session.rows = [row(44)]
        webapp.auto_flow.AutoSettings(self.root / "auto.json").load().save()
        settings = webapp.auto_flow.AutoSettings(self.root / "auto.json").load()
        settings.update({"delist_protect": ["Pro*"]})
        settings.save()
        fixed_now = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)
        items = [
            {"set_id": set_id, "name": "SBC", "updated_at": "2026-12-11 19:59:00", "time_left": deadline}
            for set_id, deadline in [(43, "2026-12-11 12:00:00"), (44, "2026-12-11 12:00:01"),
                                     (45, "2026-12-11 11:59:59")]
        ]
        catalog = sbc_db.Catalog(items, now=fixed_now, max_age_hours=3)
        with patch.object(sbc_db.Catalog, "fetch", return_value=catalog):
            result = webapp.do_delist({"dry_run": True})
        self.assertTrue(result["ok"])
        self.assertEqual((result["delisted"], result["kept"]), (2, 3))
        self.assertEqual({entry["mid"] for entry in result["details"] if entry.get("will_delist")}, {80, 84})
        self.assertIn("20:00:00+08:00", next(entry for entry in result["details"] if entry["mid"] == 80)["detail"])

    def test_reopen_only_proven_new_marquee_once(self):
        self.admin.model(80, "Marquee Matchups(Non-repeatable)", 41)
        self.admin.models[80].update(status=0, is_put=1, gid=1327)
        self.admin.model(81, "Intro to Upgrade SBCs", 3)
        self.admin.models[81]["status"] = 0
        self.session.rows = [row(44), row(3, "Intro to Upgrade SBCs")]
        statuses = []
        def edit(mid, status):
            self.assertEqual(self.admin.models[mid]["more"]["extend"][-1]["value"], "44")
            self.admin.models[mid]["status"] = status
            statuses.append((mid, status))
        self.admin.edit_model_status = edit
        now = datetime.now(timezone.utc)
        from datetime import timedelta
        catalog = sbc_db.Catalog([dict(set_id=k, name="Marquee Matchups", updated_at=now.isoformat(),
                                       time_left=(now+timedelta(days=d)).isoformat(), ps_price=21000)
                                  for k,d in [(41,-1),(44,3)]], now=now, max_age_hours=3)
        with patch.object(webapp, "_price_inputs", return_value=(None, Decimal("0.001"))), patch.object(
                webapp,"OUTPUT_DIR",self.root), patch.object(sbc_db.Catalog,"fetch",return_value=catalog):
            self.assertTrue(webapp.do_execute({})["ok"])
            self.assertTrue(webapp.do_execute({})["ok"])
        self.assertEqual(statuses, [(80, 1)])
        self.assertEqual(self.admin.models[81]["status"], 0)
