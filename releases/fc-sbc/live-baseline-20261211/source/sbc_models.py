# -*- coding: utf-8 -*-
"""SBC 模型身份匹配及换期回执。"""
from __future__ import annotations

import json
import os
import tempfile
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Mapping

from admin_client import AdminClient
from repricer import Settings
from uploader import SBC_LISTING_CIDS, normalize_title, sbc_listing_title_key
from workbook import SbcRow, sbc_set_id


def read_model(client, mid):
    row = AdminClient.model_row(client.get_model(mid))
    if not isinstance(row, Mapping) or not isinstance(row.get("more"), Mapping):
        raise ValueError(f"模型 {mid} 缺少详情扩展属性，无法确认期次")
    return row


def _extend(row):
    value = row["more"].get("extend")
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError("模型扩展属性格式无效")
    return value


def _is_set_id(entry):
    return isinstance(entry, Mapping) and str(entry.get("key", "")).strip().casefold() == "set_id"


def model_set_id(row):
    ids = [str(entry.get("value") or "").strip() for entry in _extend(row) if _is_set_id(entry)]
    if not ids:
        return None
    if len(ids) != 1 or not ids[0].isascii() or not ids[0].isdigit():
        raise ValueError("模型 set_id 无效或重复")
    return ids[0]


def is_combo(model):
    return str(model.get("title") or "").startswith("[SBC + ") and "K Coins] " in model["title"]


def expiry_key(model):
    """组合只使用独立期次和截止时间，避免被普通 SBC 改价与换期匹配。"""
    if not is_combo(model):
        return model_set_id(model), None
    pairs = {r["key"]: str(r["value"]) for r in _extend(model)}
    sid = pairs.get("combo_issue", "")
    from sbc_db import parse_time
    if not sid.isdigit() or not parse_time(pairs.get("combo_until")) or model_set_id(model):
        raise ValueError("组合缺少有效期次或截止时间")
    return sid, pairs["combo_until"]


@dataclass
class Match:
    mid: int | None
    message: str
    change_from: str | None = None
    change: bool = False
    reopen: bool = False


MANUAL_OFF = {"3": "Intro to Upgrade SBCs", "10": "League & Nation Advanced",
              "153": "Gallery Milestone SBC"}


def manual_off(sid, title):
    return sid in MANUAL_OFF or normalize_title(title) in {normalize_title(t) for t in MANUAL_OFF.values()}


MARQUEE = normalize_title("Marquee Matchups")


def check_marquee(catalog, old_id, new_id):
    from sbc_db import parse_time, BEIJING
    from datetime import timedelta
    old, new = catalog.deadline(old_id), catalog.deadline(new_id)
    current = catalog.items.get(new_id, {})
    updated = parse_time(current.get("updated_at"), default_zone=BEIJING)
    if (not old or not new or not old <= catalog.now < new or int(old_id) >= int(new_id)
            or not updated or catalog.now - updated > timedelta(hours=catalog.max_age_hours)
            or normalize_title(catalog.items[old_id]["name"]) != MARQUEE
            or normalize_title(current["name"]) != MARQUEE):
        raise ValueError("Marquee Matchups 新旧期次或截止时间未确认，保留停售")


def match_listings(client, models, rows):
    """先确认全类目精确匹配，再为唯一的同名在售模型规划换期。"""
    by_id = defaultdict(list)
    by_name = defaultdict(list)
    by_listing_name = defaultdict(list)
    current_ids = {sbc_set_id(row) for row in rows} - {None}
    selected_names = Counter(normalize_title(row.title) for row in rows if row.selected)
    for model in models:
        if is_combo(model):
            continue
        mid = int(model.get("id") or 0)
        if not mid:
            continue
        more = model.get("more")
        detail = model if isinstance(more, Mapping) and "extend" in more else read_model(client, mid)
        set_id = model_set_id(detail)
        title = str(model.get("title") or "")
        info = (mid, set_id, str(model.get("status")) == "1")
        if set_id:
            by_id[set_id].append(info)
        by_name[normalize_title(title)].append(info)
        by_listing_name[sbc_listing_title_key(title)].append(info)

    matches = {}
    for row in rows:
        new_id = sbc_set_id(row)
        exact = by_id.get(new_id, [])
        name = normalize_title(row.title)
        candidates = by_name.get(name, [])
        if manual_off(new_id, name):
            matches[id(row)] = Match(exact[0][0] if len(exact) == 1 else None, "手动停售，禁止自动创建或恢复")
            continue
        if exact:
            matches[id(row)] = (Match(exact[0][0], "后台已有该 set_id，沿用原模型")
                                if len(exact) == 1 else Match(None, "后台该 set_id 对应多个模型，跳过"))
            continue
        if (name == MARQUEE and len(candidates) == 1 and len(by_listing_name[sbc_listing_title_key(row.title)]) == 1
                and selected_names[name] == 1 and row.selected and row.coins and new_id):
            mid, old_id, online = candidates[0]
            if not online and old_id and old_id not in current_ids and int(new_id) > int(old_id):
                matches[id(row)] = Match(mid, "核对截止后换期并恢复上架", old_id, True, True)
                continue
        live = [model for model in candidates if model[2]]
        candidates = live or [model for model in candidates if model[1] is None]
        if len(candidates) == 1:
            mid, old_id, is_live = candidates[0]
            can_reuse = (old_id is None or (is_live and new_id and old_id not in current_ids
                                            and int(new_id) > int(old_id)))
            if can_reuse and selected_names[name] == 1:
                change = bool(new_id and row.selected and (old_id is None or row.coins))
                message = "沿用原模型并更新期次" if change else "沿用同名模型"
                matches[id(row)] = Match(mid, message, old_id, change)
                continue
        if by_listing_name.get(sbc_listing_title_key(row.title)):
            matches[id(row)] = Match(None, "已存在同名 SBC，无法唯一确认换期，跳过")
    return matches


def collected_coins(client, rows, goods_rows, log):
    """按模型身份为本轮在售商品绑定金币数。"""
    by_id = defaultdict(list)
    sbc_by_title = defaultdict(list)
    legacy_by_title = {}
    for row in rows:
        if not row.title or not row.coins:
            continue
        title = normalize_title(row.title)
        legacy_by_title.setdefault(title, row.coins)
        if row.cid in SBC_LISTING_CIDS:
            set_id = sbc_set_id(row)
            if set_id:
                by_id[set_id].append(row.coins)
            sbc_by_title[title].append(row.coins)

    matches = []
    seen_sbc = set()
    for goods in goods_rows:
        mid = goods.model_id
        if not mid:
            continue
        title = normalize_title(goods.title or "")
        if goods.kind != "SBC":
            coins = legacy_by_title.get(title)
            if coins:
                matches.append({"model_id": mid, "title": goods.title, "coins": coins})
            continue
        if mid in seen_sbc:
            continue
        seen_sbc.add(mid)
        try:
            set_id = model_set_id(read_model(client, mid))
        except Exception as exc:
            log(f"SBC 模型 {mid} 无法确认 set_id，本轮跳过填金币：{exc}")
            continue
        candidates = by_id[set_id] if set_id else sbc_by_title[title]
        if len(candidates) == 1:
            # SBC 金币按模型保存，避免同名两期互相覆盖标题槽。
            matches.append({"model_id": mid, "coins": candidates[0]})
        elif len(candidates) > 1:
            log(f"SBC 模型 {mid} 对应多个导入行，本轮跳过填金币")
    return matches


def write_receipts(path, receipts):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.stem}-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(receipts, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        if os.name == "posix":
            directory = os.open(str(path.parent), os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


class SetIdWrites:
    """先记原操作，只有模型和金币数读回一致时才确认。"""
    def __init__(self, client, settings, path, log):
        self.client = client
        self.settings = settings
        self.path = path
        self.log = log
        self.receipts = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        if not isinstance(self.receipts, list) or any(
                not isinstance(row, dict) or row.get("state") not in ("unknown", "confirmed")
                for row in self.receipts):
            raise ValueError("SBC 换期回执格式无效")

    def _confirm(self, receipt):
        mid = receipt["mid"]
        model = read_model(self.client, mid)
        if model_set_id(model) != receipt["set_id"]:
            raise ValueError("模型 set_id 读回不一致")
        if receipt.get("reopen") and str(model.get("status")) != "1":
            raise ValueError("新期次尚未恢复在售，需核对原操作")
        if receipt["coins"] is not None:
            self.settings.set_coins(model_id=mid, title="", coins=receipt["coins"])
            self.settings.save()
            if Settings(self.settings.path).coins_for(model_id=mid, title="") != receipt["coins"]:
                raise ValueError("模型金币数读回不一致")
        receipt["state"] = "confirmed"
        write_receipts(self.path, self.receipts)
        self.log(f"SBC 模型 {mid} set_id={receipt['set_id']} 已读回确认（操作 {receipt['operation_id']}）")

    def reconcile(self):
        for receipt in self.receipts:
            if receipt["state"] == "unknown":
                self._read_back(receipt)

    def _unknown(self, receipt, exc):
        return RuntimeError(f"unknown：模型 {receipt['mid']} 操作 {receipt['operation_id']} "
                            f"未确认，已停止后续写入（{exc}）")

    def _read_back(self, receipt):
        try:
            self._confirm(receipt)
        except Exception as exc:
            raise self._unknown(receipt, exc) from exc

    def apply(self, row: SbcRow, match: Match, catalog=None):
        mid = match.mid
        new_id = sbc_set_id(row)
        model = read_model(self.client, mid)
        if match.reopen:
            if (normalize_title(row.title) != MARQUEE or str(model.get("gid")) != "1327"
                    or str(model.get("cid")) != "9971" or str(model.get("is_put")) != "1"
                    or str(model.get("id")) != str(mid)):
                raise ValueError("Marquee Matchups 停售模型身份变化")
            check_marquee(catalog, match.change_from, new_id)
        if (model_set_id(model) != match.change_from
                or (match.change_from and str(model.get("status")) != ("0" if match.reopen else "1"))
                or normalize_title(model.get("title") or "") != normalize_title(row.title)):
            raise ValueError(f"模型 {mid} 的期次、在售状态或标题已变化，停止写入")
        more = dict(model["more"])
        more["extend"] = [entry for entry in _extend(model) if not _is_set_id(entry)]
        more["extend"].append({"key": "set_id", "value": new_id})
        receipt = {"mid": mid, "set_id": new_id, "previous_set_id": match.change_from,
                   "coins": row.coins, "state": "unknown", "operation_id": str(time.time_ns())}
        if match.reopen:
            receipt["reopen"] = True
        self.receipts.append(receipt)
        write_receipts(self.path, self.receipts)
        try:
            self.client.edit_model_more(mid, more)
            if match.reopen:
                after = read_model(self.client, mid)
                if (model_set_id(after) != new_id or str(after.get("status")) != "0"
                        or normalize_title(after.get("title", "")) != MARQUEE
                        or str(after.get("id")) != str(mid) or str(after.get("cid")) != "9971"
                        or str(after.get("gid")) != "1327" or str(after.get("is_put")) != "1"):
                    raise ValueError("换期后模型读回异常，未重新上架")
                self.client.edit_model_status(mid, 1)
        except Exception as exc:
            raise self._unknown(receipt, exc) from exc
        self._read_back(receipt)
