# -*- coding: utf-8 -*-
"""按期次读取数据站的 SBC、截止时间与分类。"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import sbc_index
import workbook
from fetch_sbc import SbcInfo


BEIJING = timezone(timedelta(hours=8))
DEFAULT_MAX_AGE_HOURS = 3


class CatalogUnavailable(ValueError):
    """数据站快照无法作为当轮依据。"""


def parse_time(value, *, default_zone=timezone.utc):
    """截止时间的无时区值是 UTC。采集更新时间由调用方指定北京时间。"""
    try:
        parsed = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=default_zone)


def _int(value):
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _category(item):
    name = item["name"].strip().casefold()
    version = str(item.get("reward_version") or "").casefold()
    reward_type = item.get("reward_type")
    if (name.startswith("intro to ") or name == "gallery milestone sbc"
            or re.search(r"\b(?:challenge|milestone)\b", name)):
        return workbook.DEFAULT_CID
    if re.search(r"\bicon\b", version) or re.search(r"\bicons?\b.*\bplayer pick\b", name):
        return workbook.CID_SBC_ICONS
    if reward_type == "player":
        return workbook.CID_SBC_PLAYERS
    if (reward_type == "pack"
            or re.search(r"\b(?:upgrade|player pick|marquee matchups)\b", name)):
        return workbook.DEFAULT_CID
    return None


class Catalog:
    @classmethod
    def fetch(cls, *, trigger, log, max_age_hours=DEFAULT_MAX_AGE_HOURS):
        try:
            items = sbc_index.fetch_items(trigger=trigger, log=log)
        except (OSError, ValueError) as exc:
            raise CatalogUnavailable(f"数据站不可用：{exc}") from exc
        return cls(items, now=datetime.now(timezone.utc), max_age_hours=max_age_hours)

    def __init__(self, items, *, now, max_age_hours):
        self.now = now
        self.max_age_hours = max_age_hours
        self.items = {}
        updates = []
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                continue
            set_id = _int(item.get("set_id"))
            if not set_id or set_id < 0 or not item["name"].strip():
                continue
            if str(set_id) in self.items:
                raise CatalogUnavailable(f"数据站重复期次 set_id={set_id}")
            self.items[str(set_id)] = item
            stamp = parse_time(item.get("updated_at"), default_zone=BEIJING)
            if stamp:
                updates.append(stamp)
        if not self.items:
            raise CatalogUnavailable("数据站返回空列表")
        if not updates or now - max(updates) > timedelta(hours=max_age_hours):
            raise CatalogUnavailable(f"数据站快照过旧（阈值 {max_age_hours} 小时）或缺采集时间")

    def deadline(self, set_id):
        item = self.items.get(str(set_id)) or {}
        return parse_time(item.get("time_left"))

    def collect(self, *, min_coins, existing_categories=None, identify=None, log=print, stats=None):
        existing_categories = existing_categories or {}
        counts = {"source": "db", "scanned": len(self.items), "expired": 0,
                  "no_deadline": 0, "no_price": 0, "min_coins": 0}
        rows = []
        for set_id, raw in self.items.items():
            end = self.deadline(set_id)
            coins = _int(raw.get("ps_price"))
            if not end:
                counts["no_deadline"] += 1
                continue
            if end <= self.now:
                counts["expired"] += 1
                continue
            if coins is None:
                counts["no_price"] += 1
                continue
            if coins <= min_coins:
                counts["min_coins"] += 1
                continue
            cid = existing_categories.get(set_id) or _category(raw)
            if cid is None:
                log(f"数据站：set_id={set_id} {raw['name']} 分类待确认，查备用源")
                cid = identify(set_id) if identify else None
                if cid is None:
                    raise CatalogUnavailable(f"备用源未能确认 set_id={set_id} 的分类")
            rows.append(SbcInfo(
                sbc_id=f"gg{set_id}", name=raw["name"].strip(),
                detail_url="",
                description=str(raw.get("description") or ""),
                reward=str(raw.get("reward_name") or ""),
                coins=coins, coins_pc=_int(raw.get("pc_price")), platform="PS/Xbox",
                expires=end.astimezone(BEIJING).isoformat(sep=" ", timespec="seconds"),
                raw_extra={"source": "db", "futbin_id": set_id, "cid": cid,
                           "end_time": end.isoformat(timespec="seconds")},
            ))
        if stats is not None:
            players = sum(row.raw_extra["cid"] == workbook.CID_SBC_PLAYERS for row in rows)
            stats.update(counts, passed=len(rows), players=players, upgrades=len(rows) - players)
        return sorted(rows, key=lambda row: row.coins, reverse=True)
