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
