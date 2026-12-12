# -*- coding: utf-8 -*-
"""⑥ 自动化：定时「采集 → 上架 → 拉现价 → 水印 → 取每金币价 → 用采集金币价 → 改价」
与「自动下架」。

## 与既有结构的关系

* **不做任何新的后台写法**：每一步都调用 webapp 里*用户手点的那条*链路
  （do_fetch / do_execute / do_goods_list / do_watermark_models / do_fetch_rates /
  do_reprice / do_delist），保证「自动化做的 = 用户手点的」。
* **锁**：全应用只有一把 ``SESSION.busy``。自动化是重任务，照 ``run(gate=True)``
  的语义占锁 —— 占不到（用户正在操作）就本轮跳过、下一轮重试，绝不抢。
* **设置落盘**：``output/auto_settings.json``，结构见 :class:`AutoSettings`。
* **触发时机**：每 20 秒醒一次。按北京时间的锚点与间隔判定当前时段。
  服务重启最多补跑当前时段，下架仍受原执行窗口约束。

## 顺序

用户口径（2026-10-15）：先采集 SBC（+Packs），上架，拉后台各区现价，一键添加水印，
按 MMOEXP 取回最新每金币价，用采集的金币价，最后改价。
自动下架默认同一时间，**排在整个链路之后**（要用本轮采集结果做比对）。
"""
from __future__ import annotations

import json
import threading
import traceback
from collections.abc import Mapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

# --------------------------------------------------------------------------- #
# 设置
# --------------------------------------------------------------------------- #

_DEFAULTS: dict[str, Any] = {
    # —— 自动维护 ——
    "enabled": False,
    "schedule_anchor": "02:30",    # 北京时间 HH:MM
    "schedule_interval_hours": 4,
    "sbc_source": "db",
    "sbc_db_max_age_hours": 3,
    "markup": "",                 # SBC 上架加成；空 = 用 pricing.DEFAULT_MARKUP
    "pack_markup": "",            # Pack 上架加成；空 = 用 pricing.DEFAULT_MARKUP
    "fee": "",                    # 上架计价手续费；空 = 用 pricing.BASE_FEE
    "min_coins": 10000,           # SBC 唯一闸门
    # —— 自动下架 ——
    "delist_enabled": False,
    # 永不自动下架的标题（每项一条；支持 * 通配，大小写不敏感）。
    # 采集表里没有 ≠ 过期 —— 手工建的商品（球员包 / 赛季通行证之类）不在采集表里，
    # 没有这张名单就会被误下架（2026-10-15 预览实测发现）。
    "delist_protect": [],
    # —— 运行状态（只读区，由 runner 维护） ——
    "last_pipeline": None,        # {date, started_at, finished_at, trigger, ok, steps:[…]}
    "last_delist": None,
    "running": None,              # 正在跑的步骤名（内存里有真值，落盘只为崩溃后留痕）
}

_TIME_FMT = "%H:%M"
settings_write_lock = threading.Lock()


def _valid_time(text: Any) -> str:
    text = str(text or "").strip()
    try:
        return datetime.strptime(text, _TIME_FMT).strftime(_TIME_FMT)
    except ValueError:
        raise ValueError(f"时间格式应为 HH:MM（如 01:00），收到 {text!r}") from None


class AutoSettings:
    """output/auto_settings.json 的读写。只存数据，不存逻辑。"""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.data: dict[str, Any] = dict(_DEFAULTS)

    # -- 读写 --
    def load(self) -> "AutoSettings":
        merged = dict(_DEFAULTS)
        if self.path.is_file():
            try:
                stored = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(stored, dict):
                    merged.update(stored)
                    if "pack_markup" not in stored:
                        merged["pack_markup"] = merged["markup"]
                    old_anchor = stored.get("run_at") or stored.get("delist_at")
                    if "schedule_anchor" not in stored and old_anchor not in (None, "01:00", "02:25"):
                        merged["schedule_anchor"] = _valid_time(old_anchor)
                    for key, old_key in (("last_pipeline", "run_at"), ("last_delist", "delist_at")):
                        old_at = merged.pop(old_key, None)
                        record = merged.get(key)
                        if old_at and record and not record.get("slot"):
                            merged[key] = _migrate_record(record, old_at, merged)
            except (OSError, ValueError):
                # 坏文件当默认值（这是设置文件，不是用户数据，无需 raise）
                pass
        self.data = merged
        return self

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        pending = self.path.with_suffix(".tmp")
        pending.touch(mode=0o600)
        pending.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
        pending.replace(self.path)

    # -- 便捷字段 --
    @property
    def enabled(self) -> bool:
        return bool(self.data.get("enabled"))

    @property
    def delist_enabled(self) -> bool:
        return bool(self.data.get("delist_enabled"))

    def update(self, body: dict) -> dict:
        """应用界面提交的设置；返回「改了哪些字段」。非法值抛 ValueError。"""
        changed: list[str] = []
        if "enabled" in body:
            value = bool(body["enabled"])
            if value != self.data["enabled"]:
                changed.append("enabled")
            self.data["enabled"] = value
        if "delist_enabled" in body:
            value = bool(body["delist_enabled"])
            if value != self.data["delist_enabled"]:
                changed.append("delist_enabled")
            self.data["delist_enabled"] = value
        for key in ("schedule_anchor", "schedule_interval_hours", "sbc_source", "sbc_db_max_age_hours"):
            if key not in body:
                continue
            value = body[key]
            if key == "schedule_anchor":
                value = _valid_time(value)
            elif key == "sbc_source":
                if value not in ("legacy", "db"):
                    raise ValueError("SBC 来源应为 legacy 或 db")
            else:
                try:
                    value = int(str(value))
                except (ValueError, TypeError):
                    raise ValueError(f"{key} 应为 1 到 24 的整数") from None
                if not 1 <= value <= 24:
                    raise ValueError(f"{key} 应为 1 到 24 的整数")
            if self.data[key] != value:
                changed.append(key)
            self.data[key] = value
        pricing_labels = {"markup": "SBC 加成", "pack_markup": "Pack 加成", "fee": "手续费"}
        for key, label in pricing_labels.items():
            if key in body:
                raw = body[key]
                text = "" if raw is None else str(raw).strip()
                if text:
                    from decimal import Decimal, InvalidOperation
                    try:
                        value = Decimal(text)
                    except InvalidOperation:
                        raise ValueError(f"{label}应为数字，收到 {raw!r}") from None
                    if key == "fee" and (not value.is_finite() or value < 0):
                        raise ValueError("SBC 固定费用须为非负数字")
                    if key != "fee" and (not value.is_finite() or value <= 0):
                        raise ValueError(f"{label}必须大于 0")
                if text != self.data[key]:
                    changed.append(key)
                self.data[key] = text
        if "delist_protect" in body:
            raw = body.get("delist_protect")
            if isinstance(raw, str):
                entries = [line.strip() for line in raw.splitlines()]
            elif isinstance(raw, (list, tuple)):
                entries = [str(x).strip() for x in raw]
            else:
                raise ValueError(f"delist_protect 应为列表或按行文本，收到 {type(raw).__name__}")
            entries = [e for e in entries if e]
            if entries != self.data["delist_protect"]:
                changed.append("delist_protect")
            self.data["delist_protect"] = entries
        if "min_coins" in body:
            try:
                value = int(body.get("min_coins") or 10000)
            except (TypeError, ValueError):
                raise ValueError(f"min_coins 应为整数，收到 {body.get('min_coins')!r}") from None
            if value != self.data["min_coins"]:
                changed.append("min_coins")
            self.data["min_coins"] = value
        return {"changed": changed}


# --------------------------------------------------------------------------- #
# 到期判断
# --------------------------------------------------------------------------- #

def _parse_at(text: str) -> tuple[int, int]:
    hh, mm = _valid_time(text).split(":")
    return int(hh), int(mm)


def _anchor_today(now: datetime, anchor: str) -> datetime:
    hours, minutes = _parse_at(anchor)
    return now.replace(hour=hours, minute=minutes, second=0, microsecond=0)


def slot_at(now: datetime, anchor: str, interval_hours: int) -> datetime:
    """返回本时段的北京时间起点，每日从锚点重新排时刻。"""
    start = _anchor_today(now, anchor)
    if now < start:
        start -= timedelta(days=1)
    interval = timedelta(hours=interval_hours)
    return start + ((now - start) // interval) * interval


def _slot_key(slot: datetime) -> str:
    return slot.isoformat(timespec="minutes")


def _migrate_record(record: dict, old_at: str, settings: dict) -> dict:
    try:
        date = datetime.fromisoformat(record["date"])
        time = str(record.get("started_at") or "").partition(" ")[2] or old_at
        hours, minutes = _parse_at(time[:5])
        started = date.replace(hour=hours, minute=minutes)
        anchor = settings["schedule_anchor"]
        # 现役 02:25 和原默认 01:00 的定时回执继承到该自然日首轮。
        if old_at in ("02:25", "01:00") and record.get("trigger", "auto") == "auto":
            started = max(started, _anchor_today(started, anchor))
        slot = slot_at(started, anchor, settings["schedule_interval_hours"])
        return {**record, "slot": _slot_key(slot)}
    except (KeyError, TypeError, ValueError):
        return record


def is_due(now: datetime, anchor: str, interval_hours: int, done_slot: Optional[str],
           *, window_minutes: Optional[int] = None) -> bool:
    """当前时段未执行，且仍在指定窗口内。"""
    slot = slot_at(now, anchor, interval_hours)
    return done_slot != _slot_key(slot) and (
        window_minutes is None or now - slot <= timedelta(minutes=window_minutes))


DELIST_WINDOW_MINUTES = 90


def next_run_text(now: datetime, anchor: str, interval_hours: int) -> str:
    today = _anchor_today(now, anchor)
    next_anchor = today if now < today else today + timedelta(days=1)
    next_slot = slot_at(now, anchor, interval_hours) + timedelta(hours=interval_hours)
    return min(next_slot, next_anchor).strftime("%m-%d %H:%M")


# --------------------------------------------------------------------------- #
# 自动化引擎
# --------------------------------------------------------------------------- #

def _host_get(host: Any, key: str) -> Any:
    """取 host 上的能力。**兼容 dict 与对象两种形态**。

    ⚠️ 2026-10-15 踩过：webapp 用 ``bind({...})``（dict）传进来，而这里写的是
    ``host.session``（属性访问）—— 任务线程第一行就 ``AttributeError``，
    而且抛在 try 之外 ⇒ 状态永远卡在 running、日志空白、没有留痕。
    dict / 对象两种都支持，谁都别再踩。
    """
    if isinstance(host, Mapping):
        return host[key]
    return getattr(host, key)


class Automation:
    """绑定 webapp 的步骤函数后，负责定时触发与逐步执行。

    webapp 在 main() 里 ``Automation.start(host)``；host 是一个带以下键的对象：
    fetch_sbc / fetch_packs / execute / pull_goods / watermark / fetch_rates /
    fill_coins / reprice / delist / reload_rows / log / settings(全局 repricer.Settings)
    """

    TICK_SECONDS = 20

    def __init__(self, settings_path: str | Path):
        self.settings_path = Path(settings_path)
        self._host: Optional[Any] = None
        self._thread: Optional[threading.Thread] = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        # 与 SESSION.busy 分开的「自动化正在跑」标记：调度线程与手动触发都要抢它，
        # 防止同一个链路被并发拉起两份（SESSION.busy 只是 HTTP 侧的闸）。
        self._job_lock = threading.Lock()
        self._job_running: Optional[str] = None

    # -- 生命周期 --
    def bind(self, host: Any) -> None:
        self._host = host

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="fc27-auto", daemon=True)
        self._thread.start()
        # 启动就报一行（用户要能在日志里看到"定时器活着"），顺带把当前设置摊开
        if self._host is not None:
            try:
                st = AutoSettings(self.settings_path).load()
                _host_get(self._host, "log")(
                    "⑥ 自动化调度已启动："
                    + (f"自动维护 {st.data['schedule_anchor']} 起每 {st.data['schedule_interval_hours']} 小时；" if st.enabled
                       else "自动维护 已停用；")
                    + ("自动下架同一时段，在流水线之后（每 20 秒检查一次）"
                       if st.delist_enabled else "自动下架 已停用（每 20 秒检查一次）"))
            except Exception:  # noqa: BLE001 —— 启动日志失败不影响调度
                pass

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def status(self) -> dict:
        st = AutoSettings(self.settings_path).load()
        next_slot = next_run_text(datetime.now(), st.data["schedule_anchor"], st.data["schedule_interval_hours"])
        return {
            "settings": {k: st.data.get(k) for k in (
                "enabled", "schedule_anchor", "schedule_interval_hours", "markup", "pack_markup", "fee",
                "min_coins", "delist_enabled", "delist_protect", "sbc_source", "sbc_db_max_age_hours")},
            "running": self._job_running,
            "next_pipeline": next_slot if st.enabled else None,
            "next_delist": next_slot if st.delist_enabled else None,
            "next_combo": next_run_text(datetime.now(), st.data["schedule_anchor"], 1) if st.enabled else None,
            "last_combo": st.data.get("last_combo"),
            "last_pipeline": st.data.get("last_pipeline"),
            "last_delist": st.data.get("last_delist"),
            # 最近几轮执行历史（页面日志只留 600 行，回看靠它）
            "history": read_history(self.settings_path, limit=10),
        }

    # -- 调度 --
    def _loop(self) -> None:
        while not self._stop.wait(self.TICK_SECONDS):
            try:
                self._tick()
            except Exception:  # noqa: BLE001 —— 调度线程绝不能死
                try:
                    self._log("⚠️ 自动化调度异常：" + traceback.format_exc(limit=3))
                except Exception:  # noqa: BLE001
                    pass

    def _tick(self) -> None:
        if self._host is None or self._job_running:
            return
        st = AutoSettings(self.settings_path).load()
        now = datetime.now()
        anchor, interval = st.data["schedule_anchor"], st.data["schedule_interval_hours"]
        slot = _slot_key(slot_at(now, anchor, interval))
        last_pipeline = st.data.get("last_pipeline") or {}
        last_delist = st.data.get("last_delist") or {}
        if st.enabled and is_due(now, anchor, interval, last_pipeline.get("slot")):
            self.run_pipeline(trigger="auto", slot=slot)
            return
        if not st.delist_enabled or last_delist.get("slot") == slot:
            if (st.enabled and last_pipeline.get("slot") == slot and last_pipeline.get("ok")
                    and (not st.delist_enabled or last_delist.get("ok"))):
                hour = _slot_key(slot_at(now, anchor, 1))
                if (st.data.get("last_combo") or {}).get("slot") != hour:
                    self._start_job("combo", self._combo_job, "auto", hour)
            return
        if not is_due(now, anchor, interval, last_delist.get("slot"), window_minutes=DELIST_WINDOW_MINUTES):
            note = f"自动下架：已过 {slot} 的 {DELIST_WINDOW_MINUTES} 分钟执行窗口，本时段不补跑"
        elif st.enabled and (last_pipeline.get("slot") != slot or not last_pipeline.get("ok")):
            note = f"自动下架：{slot} 流水线未成功，本时段暂停下架"
        else:
            self.run_delist(trigger="auto", slot=slot)
            return
        if getattr(self, "_delist_window_note", "") != slot:
            self._delist_window_note = slot
            self._log(note)

    # -- 手动触发（界面按钮 / 测试） --
    def _start_job(self, kind: str, job, trigger: str, slot: Optional[str]) -> dict:
        if not self._job_lock.acquire(blocking=False):
            return {"ok": False, "error": "已有一轮自动化在跑"}
        try:
            if self._job_running:
                return {"ok": False, "error": "已有一轮自动化在跑"}
            if slot is None:
                st = AutoSettings(self.settings_path).load()
                slot = _slot_key(slot_at(datetime.now(), st.data["schedule_anchor"], st.data["schedule_interval_hours"]))
            self._job_running = kind
        finally:
            self._job_lock.release()
        thread = threading.Thread(target=job, kwargs={"trigger": trigger, "slot": slot},
                                  name=f"fc27-auto-{kind}", daemon=True)
        thread.start()
        return {"ok": True, "started": kind}

    def run_pipeline(self, *, trigger: str = "manual", slot: Optional[str] = None) -> dict:
        return self._start_job("pipeline", self._pipeline_job, trigger, slot)

    def run_delist(self, *, trigger: str = "manual", slot: Optional[str] = None) -> dict:
        return self._start_job("delist", self._delist_job, trigger, slot)

    # -- 执行体 --
    def _acquire_busy(self) -> bool:
        """占全局锁；占不到说明用户正在操作，本轮放弃（调度会重试）。"""
        session = _host_get(self._host, "session")
        with session.lock:
            if session.busy:
                return False
            session.busy = True
        return True

    def _release_busy(self) -> None:
        session = _host_get(self._host, "session")
        with session.lock:
            session.busy = False

    def _log(self, text: str) -> None:
        """往界面日志打一行（失败也不能影响任务本身）。"""
        try:
            _host_get(self._host, "log")(text)
        except Exception:  # noqa: BLE001
            pass

    _PIPELINE_STEPS = (
        ("① 采集 SBC", "fetch_sbc"),
        ("② 采集 Packs（FUTGenie）", "fetch_packs"),
        ("③ 上架（含补 set_id）", "execute"),
        ("④ 拉取后台各区现价", "pull_goods"),
        ("⑤ 一键添加水印", "watermark"),
        ("⑥ 按 MMOEXP 取回最新每金币价", "fetch_rates"),
        ("⑦ 用采集的金币价", "fill_coins"),
        ("⑧ Packs 改价", "reprice"),
        ("⑨ SBC 价格监控", "monitor"),
    )

    @staticmethod
    def _record(trigger: str, slot: str) -> dict:
        return {
            "date": datetime.now().strftime("%Y-%m-%d"),
            "started_at": datetime.now().strftime("%m-%d %H:%M:%S"),
            "trigger": trigger, "slot": slot, "ok": False, "steps": [],
        }

    def _pipeline_job(self, *, trigger: str, slot: str) -> None:
        record = self._record(trigger, slot)
        got = False
        postponed = False
        try:
            got = self._acquire_busy()
            if not got:
                # 推迟**不算"今天已跑"**（不落痕）—— 下个 tick 会再试
                postponed = True
                self._log("自动化：用户正在操作（忙），本轮自动维护推迟（稍后自动重试）")
                return
            self._log(f"自动化：开始执行整条链（触发={'定时' if trigger == 'auto' else '手动'}）")
            steps: list[dict] = record["steps"]
            for name, key in self._PIPELINE_STEPS:
                if self._stop.is_set():
                    break
                self._job_running = name
                entry = {"name": name, "ok": False, "detail": ""}
                try:
                    result = _host_get(self._host, key)()
                    if isinstance(result, dict) and result.get("warning"):
                        entry["warning"] = True
                    entry["ok"] = bool(result.get("ok", True)) if isinstance(result, dict) else True
                    entry["detail"] = (_summarize(name, result) if entry["ok"] else
                                       str(result.get("error") or result.get("message") or "步骤失败"))
                except Exception as exc:  # noqa: BLE001 —— 单步失败要留下原因
                    entry["detail"] = f"{type(exc).__name__}: {exc}"
                    steps.append(entry)
                    self._log(f"自动化｜{name} 失败：{exc}")
                    break
                steps.append(entry)
                if not entry["ok"]:
                    self._log(f"自动化｜{name} 失败：{entry['detail']}")
                    break
                self._log(f"自动化｜{name} 完成：{entry['detail']}")
            else:
                record["ok"] = True
        except Exception as exc:  # noqa: BLE001 —— 兜底：任何意外都必须留痕 + 复位状态
            # ⚠️ 2026-10-15 事故：host 能力取不到时抛在 try 之外，线程静默死掉
            #    ⇒ 状态卡在 running、日志空白、没有留痕。这条兜底就是防它再来。
            record["steps"].append({"name": "内部错误", "ok": False,
                                    "detail": f"{type(exc).__name__}: {exc}"})
            self._log(f"自动化｜内部错误（已中止本轮）：{type(exc).__name__}: {exc}")
            traceback.print_exc()
        finally:
            # ⚠️ 先落痕再清"正在跑"：轮询方看到 running=None 时，记录必须已经可读，
            #    否则会读到"跑完了但 last_pipeline 还是上一轮/没有"的中间态。
            if not postponed:
                record["finished_at"] = datetime.now().strftime("%m-%d %H:%M:%S")
                _save_record(self.settings_path, "last_pipeline", record)
            self._job_running = None
            if got:
                self._release_busy()

    def _delist_job(self, *, trigger: str, slot: str) -> None:
        self._single_step("delist", "自动下架", trigger, slot)

    def _combo_job(self, *, trigger: str, slot: str) -> None:
        self._single_step("combo", "金币组合", trigger, slot)

    def _single_step(self, kind, label, trigger, slot):
        record = self._record(trigger, slot)
        got = False
        postponed = False
        try:
            got = self._acquire_busy()
            if not got:
                postponed = True
                self._log(f"自动化：用户正在操作（忙），本轮{label}推迟（稍后自动重试）")
                return
            self._job_running = kind
            entry = {"name": label, "ok": False, "detail": ""}
            try:
                action = _host_get(self._host, kind)
                if kind == "combo":
                    st = AutoSettings(self.settings_path).load()
                    when = datetime.fromisoformat(slot)
                    discover = _slot_key(slot_at(when, st.data["schedule_anchor"], 4)) == slot
                    result = action(discover)
                else:
                    result = action()
                entry["ok"] = bool(result.get("ok", True)) if isinstance(result, dict) else True
                entry["detail"] = _summarize(label, result)
                record["ok"] = entry["ok"]
            except Exception as exc:  # noqa: BLE001
                entry["detail"] = f"{type(exc).__name__}: {exc}"
                self._log(f"自动化｜{label}失败：{exc}")
            record["steps"].append(entry)
            self._log(f"自动化｜{label}完成：{entry['detail']}")
        except Exception as exc:  # noqa: BLE001
            record["steps"].append({"name": "内部错误", "ok": False,
                                    "detail": f"{type(exc).__name__}: {exc}"})
            self._log(f"自动化｜{label}内部错误：{type(exc).__name__}: {exc}")
            traceback.print_exc()
        finally:
            # 与流水线同口径：先落痕再清"正在跑"
            if not postponed:
                record["finished_at"] = datetime.now().strftime("%m-%d %H:%M:%S")
                _save_record(self.settings_path, "last_" + kind, record)
            self._job_running = None
            if got:
                self._release_busy()


def _summarize(step: str, result: Any) -> str:
    """把每步的返回压成一行人话（存进设置文件、显示在时间线上）。"""
    if not isinstance(result, dict):
        return "完成"
    parts: list[str] = []
    for key, label in (
        ("checked", "核价组合"), ("held", "保持停售"), ("added", "新增"), ("created", "上架"), ("count", "行数"),
        ("changed", "改价"), ("delisted", "下架"), ("kept", "保留"),
        ("skipped", "跳过"), ("watermarked", "水印"), ("filled", "填金币"),
    ):
        value = result.get(key)
        if isinstance(value, int):
            parts.append(f"{label}{value}")
    if result.get("set_id", {}).get("fixed"):
        parts.append(f"更新期次{result['set_id']['fixed']}，恢复上架{result['set_id']['reopened']}")
    message = result.get("error") or result.get("message") or result.get("summary")
    if message:
        parts.append(str(message)[:80])
    return "，".join(parts) if parts else "完成"


#: 运行历史最多保留多少条（一轮一条：采集改价 / 自动下架各算一轮）。
HISTORY_KEEP = 200


def _history_path(settings_path: Path) -> Path:
    return settings_path.parent / "auto_history.jsonl"


def _append_history(settings_path: Path, key: str, record: dict) -> None:
    """把本轮结果追加到 ``auto_history.jsonl``。

    为什么要有它（2026-10-21 用户问「昨天定时下架成功了吗」）：
    ① 页面日志是内存里的滚动缓冲（只留 600 行，约半天就被挤掉）；
    ② `auto_settings.json` 里的 ``last_delist`` / ``last_pipeline`` **只存最后一次**。
    两个凑一起，用户想回看几天前的执行结果就没有任何途径了 —— 所以单独留一份历史。
    """
    path = _history_path(settings_path)
    row = {
        "date": record.get("date"),
        "slot": record.get("slot"),
        "kind": key.removeprefix("last_"),
        "started_at": record.get("started_at"),
        "finished_at": record.get("finished_at"),
        "ok": record.get("ok"),
        "trigger": record.get("trigger"),
        "steps": [
            {"name": s.get("name"), "ok": s.get("ok"), "detail": s.get("detail")}
            for s in (record.get("steps") or [])
        ],
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
        lines.append(json.dumps(row, ensure_ascii=False))
        if len(lines) > HISTORY_KEEP:
            lines = lines[-HISTORY_KEEP:]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


def read_history(settings_path: Path, *, limit: int = 8) -> list[dict]:
    """读最近几条运行历史（新的在后）。文件坏了就当没有，绝不让界面挂掉。"""
    path = _history_path(settings_path)
    if not path.is_file():
        return []
    try:
        rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    except (OSError, json.JSONDecodeError):
        return []
    return rows[-limit:]


def _save_record(settings_path: Path, key: str, record: dict) -> None:
    with settings_write_lock:
        st = AutoSettings(settings_path).load()
        st.data[key] = record
        try:
            st.save()
        except OSError:
            pass
    _append_history(settings_path, key, record)
