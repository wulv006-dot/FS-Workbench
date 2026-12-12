import json
import sys
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "source"))

import auto_flow


class ScheduleTest(unittest.TestCase):
    def test_combo_after_pipeline_once_per_hour_and_discover_every_four(self):
        class Clock(datetime):
            hour_now = 6
            @classmethod
            def now(cls):
                return cls(2026, 12, 11, cls.hour_now, 35)

        with tempfile.TemporaryDirectory() as tmp, patch.object(auto_flow, "datetime", Clock):
            path = Path(tmp) / "auto_settings.json"
            st = auto_flow.AutoSettings(path).load()
            st.update({"enabled":True, "delist_enabled":True})
            st.data["last_pipeline"] = dict(slot="2026-12-11T06:30", ok=True)
            st.data["last_delist"] = dict(slot="2026-12-11T06:30", ok=True)
            st.save()
            calls = []
            runner = auto_flow.Automation(path)
            runner.bind({"session": SimpleNamespace(lock=threading.Lock(), busy=False),
                         "log": lambda _: None, "combo":lambda discover: calls.append(discover) or
                         dict(ok=True, detail="verified")})
            def start(kind, job, trigger, slot):
                job(trigger=trigger, slot=slot)
            with patch.object(runner, "_start_job", side_effect=start):
                runner._tick()
                runner._tick()
                Clock.hour_now = 7
                runner._tick()
                runner._tick()
                self.assertEqual(calls, [True, False])
                self.assertTrue(runner.status()["last_combo"]["ok"])
                self.assertEqual(runner.status()["history"][0]["kind"], "combo")

    def test_四小时时段与下架窗口跨日仍按原时段去重(self):
        at = "02:30"
        day = datetime(2026, 12, 11)
        self.assertEqual(
            [auto_flow.slot_at(day.replace(hour=hour, minute=30), at, 4).hour
             for hour in (2, 6, 10, 14, 18, 22)],
            [2, 6, 10, 14, 18, 22],
        )
        midnight = datetime(2026, 12, 12, 0, 0)
        self.assertEqual(auto_flow.slot_at(midnight, at, 4), datetime(2026, 12, 11, 22, 30))
        self.assertEqual(auto_flow.next_run_text(midnight, at, 4), "12-12 02:30")
        self.assertTrue(auto_flow.is_due(midnight, at, 4, None, window_minutes=90))
        self.assertFalse(auto_flow.is_due(midnight.replace(minute=1), at, 4, None, window_minutes=90))
        self.assertFalse(auto_flow.is_due(midnight, at, 4, "2026-12-11T22:30"))
        self.assertTrue(auto_flow.is_due(midnight.replace(hour=2, minute=30), at, 4, "2026-12-11T22:30"))

    def test_旧文件保留开关参数和已完成记录(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "auto_settings.json"
            path.write_text(json.dumps({"enabled": True, "run_at": "02:25",
                                        "delist_enabled": True, "delist_at": "02:25", "markup": "1.2",
                                        "last_pipeline": {"date": "2026-12-11", "ok": True,
                                                          "started_at": "12-11 02:25:09"}}), encoding="utf-8")
            settings = auto_flow.AutoSettings(path).load().data
            self.assertEqual((settings["schedule_anchor"], settings["schedule_interval_hours"]), ("02:30", 4))
            self.assertEqual(settings["last_pipeline"]["slot"], "2026-12-11T02:30")
            self.assertEqual((settings["enabled"], settings["delist_enabled"], settings["markup"]), (True, True, "1.2"))
            self.assertEqual(settings["sbc_source"], "db")

    def test_自定义旧采集时间继承为共同锚点(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "auto_settings.json"
            path.write_text('{"run_at":"03:15","delist_at":"04:00"}', encoding="utf-8")
            settings = auto_flow.AutoSettings(path).load()
            self.assertEqual(settings.data["schedule_anchor"], "03:15")
            self.assertEqual(settings.data["schedule_interval_hours"], 4)
            self.assertNotIn("delist_at", settings.data)

    def test_unknown阻止后续步骤和同一时段下架(self):
        class Clock(datetime):
            @classmethod
            def now(cls):
                return cls(2026, 12, 11, 6, 31)

        with tempfile.TemporaryDirectory() as tmp, patch.object(auto_flow, "datetime", Clock):
            path = Path(tmp) / "auto_settings.json"
            settings = auto_flow.AutoSettings(path).load()
            settings.update({"enabled": True, "delist_enabled": True})
            settings.save()
            calls = []
            runner = auto_flow.Automation(path)
            runner.bind({
                "session": SimpleNamespace(lock=threading.Lock(), busy=False),
                "log": calls.append,
                "fetch_sbc": lambda: {"ok": True},
                "fetch_packs": lambda: {"ok": True},
                "execute": lambda: {"ok": False, "state": "unknown", "error": "原换期回执未确认"},
                "pull_goods": lambda: self.fail("换期未确认后继续执行了流水线"),
            })
            runner._pipeline_job(trigger="auto", slot="2026-12-11T06:30")
            record = runner.status()["last_pipeline"]
            self.assertFalse(record["ok"])
            self.assertEqual(len(record["steps"]), 3)
            with patch.object(runner, "run_delist") as delist:
                runner._tick()
                delist.assert_not_called()
                settings = auto_flow.AutoSettings(path).load()
                settings.data["last_pipeline"]["ok"] = True
                settings.save()
                runner._tick()
                delist.assert_called_once_with(trigger="auto", slot="2026-12-11T06:30")
