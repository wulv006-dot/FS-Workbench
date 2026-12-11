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
        with_session = patch.multiple(webapp, SESSION=session, AUTO_SETTINGS=self.root / "auto.json",
                                      DELIST_RECEIPTS=self.root / "delist.json")
        with_session.start()
        self.addCleanup(with_session.stop)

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

    def test_回读不一致停止后续步骤并仅核对原操作(self):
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
