#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""SBC 数据站（FUTBIN 数据的 HTTP API）—— set_id 与「没图时」的兜底图。

## 用户口径（2026-10-17）

* **set_id 去这个站取**：`GET /api/sbc` 的 ``set_id`` 字段就是它（例：Johan Manzambi = 1000028）；
  不再依赖 futbin 网页（云端访问 futbin 被 Cloudflare 挡，永远取不到）。
* 这个站**不是实时更新** ⇒ 采集时先 ``POST /api/sbc/crawl``（等价于点页面上的「采集 SBC」）。
* futgenie 的卡面图还没有时（例：Johan Manzambi 的 `/api/card-images/1032177` 是 404），
  **先用这站的图**（优先 ``reward_img`` = 球员卡，其次 ``img`` = SBC 图）；
  等 futgenie 出图后，下一轮采集会自动换回 futgenie 的图（用户要的"自动替换"）。

## 接口（来自 http://139.28.18.234:8001/docs）

* ``POST /api/sbc/crawl``  手动触发采集（后台线程）
* ``GET  /api/sbc``        ``{"total": N, "items": [{set_id, name, img, reward_img, ...}]}``
* ``GET  /api/status``     采集状态
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

BASE = os.environ.get("FC27_SBC_INDEX_BASE", "http://139.28.18.234:8001").rstrip("/")
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")


def normalize_name(name: str) -> str:
    """名字归一化：小写 + 去掉所有非字母数字（'Süper Lig' → 'superlig'）。

    和 ``fetch_futgg._norm_name`` 保持同一口径：数据站与 futgenie 的写法常有
    重音/空格/标点差异（Süper vs Super），不归一化就匹配不上。
    """
    return "".join(ch for ch in str(name or "").lower() if ch.isalnum())


def _request(url: str, *, method: str = "GET", timeout: float = 25.0) -> bytes:
    req = urllib.request.Request(url, method=method, headers={
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _prefer(new: Mapping[str, str], old: Mapping[str, str]) -> bool:
    """同名两条时选哪条：还在架的优先；都/都不在架，就取 set_id 大的（更新的一期）。"""
    def live(x):
        return "过期" not in str(x.get("days_left") or "")

    if live(new) != live(old):
        return live(new)
    try:
        return int(new.get("set_id") or 0) > int(old.get("set_id") or 0)
    except (TypeError, ValueError):
        return False


def trigger_crawl(log: Callable[[str], None] = print) -> bool:
    """点一下数据站的「采集 SBC」（``POST /api/sbc/crawl``）。

    ⚠️ 这个站**不是实时更新**的 —— 不触发的话，刚上架的 SBC 里面没有（也就没有 set_id）。
    它自己的采集是后台线程。触发成功后由 fetch_index 短暂等待再读列表。
    触发失败只记一行，不影响读取已有数据。
    """
    try:
        raw = _request(f"{BASE}/api/sbc/crawl", method="POST", timeout=30)
        try:
            payload = json.loads(raw.decode("utf-8", "replace"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        note = payload.get("message") or payload.get("msg") or payload.get("status") or "已触发"
        log(f"数据站：已点「采集 SBC」（{str(note)[:60]}）")
        return True
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        log(f"⚠️ 数据站触发采集失败（不影响 set_id 读取）：{exc}")
        return False


def fetch_items(*, trigger: bool, log: Callable[[str], None]) -> list[dict]:
    """读取完整列表，保留同名的不同 set_id。"""
    if trigger and trigger_crawl(log=log):
        # 数据站异步采集，沿用原有等待时间。
        time.sleep(5)
    payload = json.loads(_request(f"{BASE}/api/sbc").decode("utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise ValueError("SBC 数据站响应缺少 items 列表")
    if "total" in payload and payload["total"] != len(payload["items"]):
        raise ValueError("SBC 数据站列表未返回完整")
    return payload["items"]


def fetch_index(*, trigger: bool = True, log: Callable[[str], None] = print,
                cache_path: Optional[Path] = None,
                ) -> dict[str, dict[str, str]]:
    """拉「归一化名字 → {set_id, img, reward_img}」。

    读不到时退回本机缓存（``cache_path``），再不行返回空字典（调用方自己兜底：
    futbin 对照表 / 不带 set_id）。**绝不猜**：名字对不上就是没有。
    """
    try:
        items = fetch_items(trigger=trigger, log=log)
        # ⚠️ 同名不唯一（例：数据站里 `Marquee Matchups` 有两条）。随便取一条会**给错 set_id**，
        # 而 set_id 是直接写进后台模型的 —— 所以按"优先还在架的、其次 id 更大的（= 更新的一期）"取舍。
        index: dict[str, dict[str, str]] = {}
        for item in items:
            name = str(item.get("name") or "").strip()
            key = normalize_name(name)
            set_id = item.get("set_id")
            if not key or set_id in (None, "", 0):
                continue
            cand = {
                "name": name,
                "set_id": str(set_id),
                "img": str(item.get("img") or ""),
                "reward_img": str(item.get("reward_img") or ""),
                "days_left": str(item.get("days_left") or ""),
            }
            prev = index.get(key)
            if prev is None or _prefer(cand, prev):
                index[key] = cand
        log(f"数据站：拿到 {len(index)} 个 SBC 的 set_id（共 {len(items)} 条）")
        if cache_path is not None:
            try:
                Path(cache_path).parent.mkdir(parents=True, exist_ok=True)
                Path(cache_path).write_text(json.dumps(
                    {"fetched_at": time.time(), "index": index},
                    ensure_ascii=False, indent=1), encoding="utf-8")
            except OSError:
                pass
        return index
    except (OSError, ValueError) as exc:
        log(f"⚠️ 数据站取 set_id 失败：{exc}；改用上次缓存")
        return load_cached(cache_path, log=log)


def load_cached(cache_path: Optional[Path],
                log: Callable[[str], None] = print) -> dict[str, dict[str, str]]:
    if not cache_path or not Path(cache_path).is_file():
        return {}
    try:
        data = json.loads(Path(cache_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    index = data.get("index") or {}
    if index:
        age_min = int((time.time() - float(data.get("fetched_at") or 0)) / 60)
        log(f"数据站缓存：{len(index)} 条（{age_min} 分钟前取的）")
    return index


def set_id_of(index: Mapping[str, Mapping[str, Any]], name: str) -> str:
    hit = index.get(normalize_name(name)) or {}
    return str(hit.get("set_id") or "")


def fallback_icon_of(index: Mapping[str, Mapping[str, Any]], name: str) -> str:
    """数据站给的图（优先球员卡 reward_img，其次 SBC 图 img）。

    ⚠️ **当前不再用于图标兜底**：用户 2026-10-17 改口径为「futgenie 没图就用它自己的
    占位图」（页面里的 ``fallbackSrc``，见 ``fetch_futgg._DETAIL2_FALLBACK``）——
    futgenie 的占位样式跟它前台一致，比拿别站的球员卡更协调。
    这里保留给"将来想用数据站图"的场景（也有单测覆盖）。
    """
    hit = index.get(normalize_name(name)) or {}
    return str(hit.get("reward_img") or hit.get("img") or "")


def probe_image(url: str, *, timeout: float = 15.0) -> bool:
    """这张图能下吗（不读正文，只看状态码）。"""
    if not url:
        return False
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            return 200 <= resp.status < 300 and (not ctype or "image" in ctype)
    except urllib.error.HTTPError as exc:
        if exc.code in (405, 501):      # 不支持 HEAD → 当作能用，交给下载那步判断
            return True
        return False
    except (urllib.error.URLError, TimeoutError, OSError):
        return False
