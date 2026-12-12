import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import sbc_fakes

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "source"))
sbc_fakes.install()


class FixedTime(datetime):
    @classmethod
    def now(cls, tz=None):
        fixed = cls(2026, 12, 11, 8, 10, tzinfo=timezone.utc)
        return fixed.astimezone(tz) if tz else fixed.replace(tzinfo=None)


def db_row(set_id, **overrides):
    data = {"set_id": set_id, "name": "Marquee Matchups", "reward_type": "pack",
            "ps_price": 12000, "pc_price": 12000, "img": "数据库图片",
            "updated_at": "2026-12-11 16:08:53", "time_left": "2026-12-11 12:00:02"}
    return dict(data, **overrides)


def db_http(rows):
    def request(url, *, method="GET", **kwargs):
        if method == "POST" and url.endswith("/api/sbc/crawl"):
            return b'{"status":"started"}'
        if method == "GET" and url.endswith("/api/sbc"):
            if rows is None:
                raise OSError("离线模拟：数据站不可用")
            return json.dumps({"items": rows, "total": len(rows)}).encode("utf-8")
        raise AssertionError(f"出现非预期的数据站请求 {method} {url}")

    return request


class SbcSourceTest(unittest.TestCase):
    def test_采集保留同名两期与既有分类并按门槛和截止过滤(self):
        from sbc_db import Catalog

        now = datetime(2026, 12, 11, 8, 10, tzinfo=timezone.utc)
        template = {"name": "Marquee Matchups", "reward_type": "pack",
                    "ps_price": 11000, "pc_price": 12100, "img": "数据库图片",
                    "updated_at": "2026-12-11 16:08:53", "time_left": "2026-12-11 12:00:02"}
        catalog = Catalog([
            dict(template, set_id=41, time_left="2026-12-11 08:10:00"),
            dict(template, set_id=42, ps_price=10000),
            dict(template, set_id=43),
            dict(template, set_id=44, ps_price=12000),
            dict(template, set_id=45, time_left=None),
        ], now=now, max_age_hours=3)
        first, second = catalog.collect(min_coins=10000, existing_categories={"44": 10931})
        self.assertEqual((first.sbc_id, first.raw_extra["cid"]), ("gg44", 10931))
        self.assertEqual((second.sbc_id, second.raw_extra["cid"]), ("gg43", 9971))
        self.assertEqual((second.coins, second.coins_pc, second.platform), (11000, 12100, "PS/Xbox"))
        self.assertEqual(second.expires, "2026-12-11 20:00:02+08:00")
        self.assertEqual(second.icon_url, "")

    def test_显式并跑只用旧源写入工作簿且按期报告(self):
        import fetch_futgg
        import sbc_db
        import workbook
        from fetch_sbc import SbcInfo

        legacy = SbcInfo(sbc_id="gg44", name="Marquee Matchups", detail_url="",
                         coins=13200, coins_pc=14400, raw_extra={"end_time": "2026-12-11T12:00:02Z"})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rows.xlsx"
            report = Path(tmp) / "sbc_source_shadow.jsonl"
            with patch.object(fetch_futgg, "collect_sbc_futgg", return_value=[legacy]), \
                    patch.object(fetch_futgg.sbc_index, "_request", side_effect=db_http([db_row(44), db_row(45)])) as request, \
                    patch.object(fetch_futgg.time, "sleep"), patch.object(sbc_db, "datetime", FixedTime), \
                    patch.object(fetch_futgg, "_futgenie_sbc_image_map", side_effect=AssertionError("并跑不取图")):
                fetch_futgg.run_fetch_sbc(path, history_path=Path(tmp) / "history.json", sbc_source="legacy")
            self.assertEqual([call.kwargs.get("method", "GET") for call in request.call_args_list], ["POST", "GET"])
            self.assertEqual([(r.sbc_id, r.coins) for r in workbook.read_rows(path)], [("gg44", 13200)])
            record, db_only = [json.loads(line) for line in report.read_text(encoding="utf-8").splitlines()]
            self.assertEqual((record["set_id"], record["legacy"]["coins"], record["db"]["coins"]), ("44", 13200, 12000))
            self.assertEqual(record["legacy_over_db"], {"coins": 1.1, "coins_pc": 1.2})
            self.assertEqual(record["legacy"]["deadline_utc"], record["db"]["deadline_utc"])
            self.assertEqual((db_only["set_id"], db_only["presence"], db_only["legacy"]), ("45", "db_only", None))
            self.assertEqual({p.name for p in path.parent.iterdir()}, {"rows.xlsx", "history.json", report.name})

    def test_数据站空不可用和过旧时沿用旧源工作簿(self):
        import fetch_futgg
        import sbc_db
        import workbook
        from fetch_sbc import SbcInfo

        legacy = SbcInfo(sbc_id="gg44", name="Marquee Matchups", detail_url="", coins=13200)
        for data in ([], None, [db_row(44, updated_at="2026-12-11 12:08:53")]):
            with self.subTest(data=data), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "rows.xlsx"
                log = []
                with patch.object(fetch_futgg, "collect_sbc_futgg", return_value=[legacy]) as fallback, \
                        patch.object(fetch_futgg.sbc_index, "_request", side_effect=db_http(data)), \
                        patch.object(fetch_futgg.time, "sleep"), patch.object(sbc_db, "datetime", FixedTime):
                    fetch_futgg.run_fetch_sbc(path, history_path=Path(tmp) / "history.json",
                                             sbc_source="db", log=log.append)
                fallback.assert_called_once()
                self.assertEqual(workbook.read_rows(path)[0].coins, 13200)
                self.assertTrue(any("回退 legacy" in line for line in log))

    def test_数据站主源写入同名两期并继续使用现有图片来源(self):
        import fetch_futgg
        import sbc_db
        import workbook

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rows.xlsx"
            workbook.write_template(path, [
                workbook.SbcRow("Marquee Matchups", sbc_id="gg44", cid=10931, extend="set_id=44"),
                workbook.SbcRow("Pack", sbc_id="fg1", cid=10255, coins=20000),
            ])
            data = [db_row(44), db_row(45, pc_price=13000), db_row(46, reward_type="none", name="Unclear")]
            with patch.object(fetch_futgg.sbc_index, "_request", side_effect=db_http(data)), \
                    patch.object(fetch_futgg.time, "sleep"), patch.object(sbc_db, "datetime", FixedTime), \
                    patch.object(fetch_futgg, "_futgenie_sbc_image_map",
                                 return_value={"44": "https://example.invalid/44", "45": "https://example.invalid/45"}), \
                    patch.object(fetch_futgg.sbc_index, "probe_image", return_value=False), \
                    patch.object(fetch_futgg, "_get", return_value=(
                        '<a href="/sbc?cat=Icons">Icons</a> {"fallbackSrc":"https://example.invalid/fallback"}')):
                fetch_futgg.run_fetch_sbc(path, history_path=Path(tmp) / "history.json")
            rows = {r.sbc_id: r for r in workbook.read_rows(path)}
            self.assertEqual(set(rows), {"fg1", "gg44", "gg45", "gg46"})
            self.assertEqual((rows["gg44"].cid, rows["gg45"].cid, rows["gg46"].cid), (10931, 9971, 10931))
            self.assertEqual(rows["gg45"].coins_pc, 13000)
            self.assertEqual(rows["gg45"].icon_url, "https://example.invalid/fallback")
            self.assertEqual(rows["fg1"].coins, 20000)

    def test_27期新记录分类与现役导入表一致(self):
        from sbc_db import Catalog

        fixture = json.loads((HERE / "sbc_categories.json").read_text(encoding="utf-8"))
        now = datetime(2026, 12, 11, 8, 10, tzinfo=timezone.utc)
        catalog = Catalog(fixture["items"], now=now, max_age_hours=3)
        items = catalog.collect(min_coins=0)
        self.assertEqual(len(items), 27)
        self.assertEqual(
            {item.sbc_id[2:]: item.raw_extra["cid"] for item in items},
            fixture["expected_cid"],
        )
