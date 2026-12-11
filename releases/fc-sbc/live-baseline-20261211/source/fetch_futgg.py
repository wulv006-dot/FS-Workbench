# -*- coding: utf-8 -*-
"""FUT.GG / FUTGenie 采集源（2026-10-15 起替代 futbin，成为 ① 采集的正式来源）。

两个来源、两种取数方式（都实测过，见 output/_probe/ 留存的样本）：

1. **SBC → fut.gg 的 JSON API**（列表页的金币价是客户端渲染的骨架屏，抓 HTML 拿不到，
   但站内 API 直接给全量数据，一次请求 24 个 SBC 全带）：
       GET https://www.fut.gg/api/fut/sbc/27/?noPagination=true
   每条含 eaId（→ 我们的后台 sbc_id）、name、imagePath（→ game-assets 图片）、
   cost（金币价）/ costPc（PC 金币价）、endTime（到期）、url（/sbc/<类目>/…，
   **FUTGenie Icons 分组归 10931，其他按 Players / Upgrade 原口径**）。

2. **Packs → FUTGenie 的服务端渲染页面**（列表页 + 详情页都在原始 HTML 里）：
       列表 https://www.futgenie.gg/packs
       只收卡片**右上角有倒计时**（<time class="cat-time cat-time">1d 9h 57m</time>）
       的 pack —— 没有时间位的（如 "Not opened yet"）一律跳过（用户口径）。
       详情 https://www.futgenie.gg/packs/<id> 拿全名（h1）与精确金币价（列表页是 25k 缩写）。

两条链路产出的都是 workbook.SbcRow，与 futbin 旧链路同构 —— ② 上架 / ⑤ 改价 /
水印全部原样复用，不感知采集源换了。SBC 与 Packs **共用同一张导入表**，靠
``sbc_id`` 前缀区分来源：``gg<eaId>`` = fut.gg 的 SBC，``fg<id>`` = FUTGenie 的 pack。
"""
from __future__ import annotations

import html
import json
import re
import shutil
import time
import unicodedata
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Mapping, Optional

import fetch_sbc
import sbc_index
from fetch_sbc import SbcInfo, USER_AGENT
import workbook
from workbook import (
    History,
    SbcRow,
    append_rows,
    read_rows,
    save_rows,
    write_template,
)

# --------------------------------------------------------------------------- #
# 常量
# --------------------------------------------------------------------------- #

FUTGG_BASE = "https://www.fut.gg"
# 实测：noPagination=true 一次拿全（24 条）；不带时分页且 pageSize 会被服务端钳制
FUTGG_SBC_API = FUTGG_BASE + "/api/fut/sbc/27/?noPagination=true"
FUTGG_ASSETS = "https://game-assets.fut.gg"

# 后台类目：FUTGenie Icons 优先归 10931，其他保持 Players / Upgrade 原口径
CID_SBC_DEFAULT = 9971          # SBC > Upgrade（叶子，新增模型用）
CID_SBC_PLAYERS = 10203         # SBC > SBC Players（叶子）
CID_PACKS_LEAF = 10255          # Packs > In-Game Packs（叶子；新增模型必须用叶子）

FUTGENIE_PACKS_URL = "https://www.futgenie.gg/packs"
FUTGENIE_BASE = "https://www.futgenie.gg"

SBC_PREFIX = "gg"               # fut.gg 的 SBC sbc_id 前缀（与旧 futbin 数字 id 区分）
PACKS_PREFIX = "fg"             # FUTGenie 的 pack sbc_id 前缀

MIN_COINS_DEFAULT = 10_000      # 用户口径：唯一闸门 = 金币价 > 10000


class FetchError(RuntimeError):
    pass


# --------------------------------------------------------------------------- #
# HTTP（JSON / HTML / 图片）
# --------------------------------------------------------------------------- #

def _get(url: str, *, timeout: float = 40.0, retries: int = 2) -> str:
    """带 Accept: application/json 的 GET（fut.gg 的 API 对 UA/Accept 都不挑，但明确写上最稳）。"""
    last: Optional[Exception] = None
    for attempt in range(retries + 1):
        if attempt:
            time.sleep(1.5 * attempt)
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json,text/html;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:  # noqa: BLE001
            last = exc
    raise FetchError(f"抓取失败：{url}（{last}）")


def http_download(url: str, target: Path, *, timeout: float = 60.0) -> Path:
    """图片下载，直接复用 futbin 模块的同名实现（同一个 UA / 重试口径）。"""
    return fetch_sbc.http_download(url, target, timeout=timeout)


# --------------------------------------------------------------------------- #
# 小工具
# --------------------------------------------------------------------------- #

def human_expires(end_time: str, *, now: Optional[datetime] = None) -> str:
    """把 fut.gg 的 ISO endTime 转成给人看的「还剩多久」（futbin 时代的风格：2 days）。"""
    if not end_time:
        return ""
    try:
        end = datetime.fromisoformat(str(end_time).replace("Z", "+00:00"))
    except ValueError:
        return ""
    now = now or datetime.now(timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    seconds = (end - now).total_seconds()
    if seconds <= 0:
        return "已过期"
    days = int(seconds // 86400)
    hours = int(seconds % 86400 // 3600)
    minutes = int(seconds % 3600 // 60)
    if days >= 1:
        return f"{days} day" if days == 1 else f"{days} days"
    if hours >= 1:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def _parse_int_text(text: str) -> Optional[int]:
    """'25,000' / '133,850' → 25133850 那种整数；解析不了返回 None。"""
    clean = (text or "").replace(",", "").strip()
    if not clean:
        return None
    try:
        return int(float(clean))
    except ValueError:
        return None


# --------------------------------------------------------------------------- #
# futbin set_id（用户 2026-10-15 口径：上架时模型的「更多扩展属性」要带
# 键名 set_id、键值 = futbin 详情页后缀数字，如 https://www.futbin.com/27/
# squad-building-challenge/1000026 里的 1000026）
# --------------------------------------------------------------------------- #

def _norm_name(text: str) -> str:
    """名字归一化：去重音（Espí→Espi）、大小写折叠、**去掉所有非字母数字**
    （fut.gg 写 ``LALIGA POTM September``、futbin 写 ``La Liga POTM September``，
    空格差异必须吃掉）。"""
    cleaned = unicodedata.normalize("NFKD", text or "")
    cleaned = "".join(ch for ch in cleaned if not unicodedata.combining(ch))
    return "".join(ch for ch in cleaned.casefold() if ch.isalnum())


def _match_set_id(
    name: str,
    mapping: dict[str, str],
    tokens: dict[str, dict[str, str]],
    *,
    log: Callable[[str], None] = print,
) -> tuple[Optional[str], str]:
    """把 fut.gg/futgenie 的 SBC 名对上 futbin 的 set_id。

    两级（**宁可给不出，也不给错** —— set_id 会写进后台模型，给错比没有更糟）：

    1. **精确**：去重音、去所有非字母数字后完全相等；
    2. **保守模糊**：前两个词相同 + 词集重合率 ≥ 50%（futbin 常把 SBC 名写成
       球员名：``Serie A POTM September`` ↔ ``Serie A POTM Malen``、
       ``Süper Lig Future Stars Pick`` ↔ ``Super Lig Player Pick``）。
       命中会**在日志里把配对原样打出来**，方便人工核对。
    """
    key = _norm_name(name)
    if key in mapping:
        return mapping[key], "exact"

    parts = [p for p in re.split(r"[^0-9a-z]+", _ascii_fold(name).casefold()) if p]
    if len(parts) < 2:
        return None, ""
    prefix = tuple(parts[:2])
    best_id: Optional[str] = None
    best_name = ""
    best_score = 0.0
    want = set(parts)
    for cand_key, cand_id in mapping.items():
        entry = tokens.get(cand_key) or {}
        cand_parts = entry.get("parts")
        if not cand_parts:
            continue
        if tuple(cand_parts[:2]) != prefix:
            continue
        have = set(cand_parts)
        score = len(want & have) / max(1, len(want | have))
        if score > best_score:
            best_score, best_id, best_name = score, cand_id, entry.get("name", cand_key)
    if best_id and best_score >= 0.5:
        log(f"  set_id 模糊配对：{name!r} ↔ futbin {best_name!r}（{best_id}，相似度 {best_score:.0%}）")
        return best_id, "fuzzy"
    return None, ""


def _ascii_fold(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", text or "")
                   if not unicodedata.combining(ch))


def futbin_set_id_map(
    *,
    max_pages: int = 5,
    cache_path: Optional[Path] = None,
    log: Callable[[str], None] = print,
) -> tuple[dict[str, str], dict[str, dict[str, str]]]:
    """futbin 列表页 → （归一化名字→set_id 映射, 词表缓存）。

    * set_id = futbin 详情页 URL 最后那串数字（如
      ``https://www.futbin.com/27/squad-building-challenge/1000026`` → 1000026），
      列表页卡片的链接里带着同一个数字，所以只抓列表（每页一次请求，不进详情页）；
    * **futbin 挂 Cloudflare、封数据中心 IP**（play187 实测 403）—— 云端取不到时
      **退回上次成功的缓存**（本地采集跑一次就会刷新它）。
    """
    cached_map: dict[str, str] = {}
    cached_tokens: dict[str, dict[str, str]] = {}
    cache_file = Path(cache_path) if cache_path else None
    if cache_file and cache_file.is_file():
        try:
            loaded = json.loads(cache_file.read_text(encoding="utf-8"))
            # scheme 2 = 去非字母数字的键（scheme 1 是旧的空格分词，直接弃用）
            if isinstance(loaded, dict) and loaded.get("scheme") == 2:
                cached_map = {str(k): str(v) for k, v in (loaded.get("map") or {}).items()}
                for k, entry in (loaded.get("tokens") or {}).items():
                    parts = entry.get("parts") if isinstance(entry, Mapping) else None
                    if isinstance(parts, list) and all(isinstance(part, str) for part in parts):
                        cached_tokens[str(k)] = dict(entry)
        except (OSError, ValueError, AttributeError, TypeError):
            cached_map, cached_tokens = {}, {}

    mapping: dict[str, str] = {}
    tokens: dict[str, dict[str, str]] = {}
    for page in range(1, max_pages + 1):
        url = fetch_sbc.SBC_LIST_URL if page == 1 else f"{fetch_sbc.SBC_LIST_URL}?page={page}"
        try:
            cards = fetch_sbc.parse_list(fetch_sbc.http_get(url))
        except Exception as exc:  # This lookup only supplies optional set_id values.
            log(f"futbin 列表第 {page} 页抓取失败：{type(exc).__name__}；继续采集 SBC")
            break
        for card in cards:
            if not card.name or not card.sbc_id:
                continue
            key = _norm_name(card.name)
            mapping.setdefault(key, str(card.sbc_id))
            parts = [p for p in re.split(r"[^0-9a-z]+", _ascii_fold(card.name).casefold()) if p]
            tokens.setdefault(key, {"name": card.name, "parts": parts})
        if not cards:
            break

    if mapping:
        if cache_file:
            try:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps(
                    {"scheme": 2, "map": mapping, "tokens": tokens},
                    ensure_ascii=False, indent=1), encoding="utf-8")
            except OSError:
                pass
        return mapping, tokens

    if cached_map:
        log(f"⚠️ futbin 取不到（大概率 Cloudflare 封 IP），退回上次缓存的名字对照表"
            f"（{len(cached_map)} 条；新增 SBC 会暂时缺 set_id，等下次能连上 futbin 刷新）")
    else:
        log("⚠️ futbin 取不到且没有缓存 —— 本次采集的 SBC 先不带 set_id")
    return cached_map, cached_tokens


# --------------------------------------------------------------------------- #
# SBC（fut.gg API）
# --------------------------------------------------------------------------- #

def parse_sbc_json(payload: Mapping) -> list[SbcInfo]:
    """把 fut.gg 的 SBC 列表 JSON 转成 SbcInfo（不做任何筛选 —— 筛选在 collect 里做）。"""
    items: list[SbcInfo] = []
    for raw in payload.get("data") or []:
        ea_id = raw.get("eaId")
        name = str(raw.get("name") or "").strip()
        if not ea_id or not name:
            continue
        url_path = str(raw.get("url") or "").strip()
        detail_url = FUTGG_BASE + url_path if url_path.startswith("/") else url_path
        image_path = str(raw.get("imagePath") or "").strip()
        items.append(SbcInfo(
            sbc_id=f"{SBC_PREFIX}{ea_id}",
            name=name,
            detail_url=detail_url,
            description=str(raw.get("description") or "").strip(),
            reward=_reward_text(raw),
            expires=human_expires(str(raw.get("endTime") or "")),
            is_new=bool(raw.get("isNew")),
            icon_url=f"{FUTGG_ASSETS}/{image_path}" if image_path else "",
            coins=int(raw["cost"]) if raw.get("cost") is not None else None,
            coins_pc=int(raw["costPc"]) if raw.get("costPc") is not None else None,
            platform="PS/Xbox",
            raw_extra={
                "category": _category_of(url_path),
                "end_time": str(raw.get("endTime") or ""),
                "players": _is_players_url(url_path),
            },
        ))
    return items


def _is_players_url(url_path: str) -> bool:
    """用户口径：**详情链接里有 players 的归 10203 SBC Players，其余归 9971 Upgrade。"""
    return "/sbc/players/" in (url_path or "")


def _category_of(url_path: str) -> str:
    parts = [p for p in (url_path or "").split("/") if p]
    return parts[1] if len(parts) >= 2 else ""


def _reward_text(raw: Mapping) -> str:
    awards = raw.get("awards") or []
    names = [str(a.get("pack") or a.get("player") or "") for a in awards]
    return "、".join(x for x in names if x)


def _futgenie_sbc_image_map(
    *,
    wanted: Optional[Iterable[str]] = None,
    icons: Optional[set[str]] = None,
    log: Callable[[str], None] = print,
) -> dict[str, str]:
    """从 FUTGenie 取「SBC id → 卡面图」映射（**用户口径：图统一用 futgenie 的**）。

    两种卡面：球员 SBC = /api/card-images/{pid}（球员卡渲染图）、
    升级/挑战类 = EA 的 sets 图（futgenie 页面上展示的那张）。
    列表页拿不到的 id（不在列表里/没倒计时）会**再进一次详情页**补图。
    全都抓不到的 id 不进映射 —— 调用方退回 fut.gg 自带的图，绝不因为图失败丢数据。
    """
    try:
        # require_time=False：取图不管过不过期，覆盖面越大越好
        page = _get(_FUTGENIE_SBC_URL)
        tiles = parse_sbc_futgenie_list(page, require_time=False)
        if icons is not None:
            icons.update(_futgenie_icon_sbc_ids(page))
    except FetchError as exc:
        log(f"⚠️ futgenie 卡面图映射取不到（{str(exc)[:60]}），本次退回 fut.gg 自带图")
        return {}
    mapping: dict[str, str] = {}
    for tile in tiles:
        img = tile.get("img") or ""
        if not img:
            continue
        mapping[tile["id"]] = FUTGENIE_BASE + img if img.startswith("/") else img

    # 列表页没有的 id（如刚上架、futgenie 还没收录的）→ 进详情页补
    missing = [str(i) for i in (wanted or []) if str(i) not in mapping]
    for ea_id in missing:
        try:
            detail = parse_sbc_futgenie_detail(_get(f"{FUTGENIE_BASE}/sbc/{ea_id}"))
        except FetchError as exc:
            log(f"  futgenie 详情取图失败（SBC {ea_id}）：{str(exc)[:50]}")
            continue
        if icons is not None and str(detail.get("category") or "").casefold() == "icons":
            icons.add(ea_id)
        img = detail.get("img") or ""
        if img:
            mapping[ea_id] = FUTGENIE_BASE + img if img.startswith("/") else img
    log(f"FUTGenie 卡面图：拿到 {len(mapping)} 张"
        + (f"（列表 {len(tiles)} + 详情补 {len(missing)}）" if missing else ""))
    return mapping


def collect_sbc_futgg(
    *,
    min_coins: int = MIN_COINS_DEFAULT,
    log: Callable[[str], None] = print,
    stats: Optional[dict] = None,
    complete: Optional[list[bool]] = None,
    futbin_cache_path: Optional[Path] = None,
    index_cache_path: Optional[Path] = None,
) -> list[SbcInfo]:
    """抓全量 SBC。**唯一的闸门是金币价 > min_coins**（用户 2026-10-15 口径，
    futbin 时代的 Completed / Item Score / 只看新上架那些闸全部不再存在）。

    ⚠️ 图标**统一用 FUTGenie 的**（用户 2026-10-15 二次定调：SBC/Packs 的图都用
    futgenie，不用 fut.gg 自带的）—— 从 futgenie 列表页取一次「id → 卡面图」映射
    覆盖默认值；映射里没有的（或 futgenie 抓失败）才退回 fut.gg 自带图。

    ⚠️ 主源 = fut.gg 的 JSON API。**fut.gg 挂在 Cloudflare 后面，会按 IP 段封
    数据中心**（阿里云 play187 实测：urllib 403、真浏览器过验证也 403）；
    封禁时自动**回退到 FUTGenie 的 SBC 数据**（同一套 id、同一口径，
    见 :func:`collect_sbc_futgenie`）—— 本地/家宽环境永远走主源，感知不到回退。
    """
    st = stats if stats is not None else {}
    st.setdefault("scanned", 0)
    st.setdefault("no_price", 0)
    st.setdefault("min_coins", 0)
    st.setdefault("passed", 0)
    st.setdefault("players", 0)
    st.setdefault("upgrades", 0)

    try:
        payload = json.loads(_get(FUTGG_SBC_API))
    except (FetchError, ValueError) as exc:
        # 403 / Cloudflare 挑战页（json 解析失败）→ 回退源
        log(f"⚠️ fut.gg 直连失败（{str(exc)[:80]}）—— 自动回退到 FUTGenie 的 SBC 数据"
            f"（同一套 id 与口径；本机/家宽环境不会走到这里）")
        st["source"] = "futgenie"
        return collect_sbc_futgenie(min_coins=min_coins, log=log, stats=st,
                                    complete=complete,
                                    futbin_cache_path=futbin_cache_path,
                                    index_cache_path=index_cache_path)

    items = parse_sbc_json(payload)
    st["scanned"] = len(items)
    st.setdefault("source", "futgg")
    # 「列表抓完整」的判据：API 请求成功且 data 非空。空列表视为抓取异常，
    # 调用方不得据此删任何行（与 futbin 时代「抓不完整不删行」同一铁律）。
    if complete is not None:
        complete.append(bool(items))

    # 图标统一换 FUTGenie 的（用户口径）。futgenie 没有的 id 保留 fut.gg 自带图。
    wanted = [i.sbc_id[len(SBC_PREFIX):] for i in items
              if i.sbc_id.startswith(SBC_PREFIX)]
    icon_ids: set[str] = set()
    img_map = _futgenie_sbc_image_map(wanted=wanted, icons=icon_ids, log=log)
    replaced = 0
    for item in items:
        ea_id = item.sbc_id[len(SBC_PREFIX):] if item.sbc_id.startswith(SBC_PREFIX) else ""
        if ea_id in icon_ids:
            item.raw_extra["futgenie_icons"] = True
        futgenie_img = img_map.get(ea_id or "∉")
        if futgenie_img and item.icon_url != futgenie_img:
            item.icon_url = futgenie_img
            replaced += 1
    if items:
        log(f"图标已统一为 FUTGenie 卡面图：{replaced}/{len(items)} 个"
            f"（其余保留 fut.gg 自带图）")

    # set_id（futbin 详情页 URL 末尾的数字，用户口径）：上架时写进模型的更多扩展属性
    id_map, token_index = futbin_set_id_map(cache_path=futbin_cache_path, log=log)
    with_id = fuzzy = 0
    missing: list[str] = []
    for item in items:
        futbin_id, how = _match_set_id(item.name, id_map, token_index, log=log)
        item.raw_extra["futbin_id"] = futbin_id
        if futbin_id:
            with_id += 1
            fuzzy += how == "fuzzy"
        else:
            missing.append(item.name)
    log(f"set_id（futbin）：{with_id}/{len(items)} 个匹配到"
        f"（其中模糊配对 {fuzzy} 个）"
        + (f"；没匹配到的（先不带 set_id）：{'、'.join(missing[:6])}" if missing else ""))

    kept: list[SbcInfo] = []
    for item in items:
        if item.coins is None:
            st["no_price"] += 1
            continue
        if item.coins <= min_coins:
            st["min_coins"] += 1
            continue
        kept.append(item)
        if item.raw_extra.get("players"):
            st["players"] += 1
        else:
            st["upgrades"] += 1

    st["passed"] = len(kept)
    log(f"FUT.GG：当前共 {st['scanned']} 个 SBC，"
        f"金币价 > {min_coins} 的 {st['passed']} 个"
        f"（Players {st['players']} / 其余 {st['upgrades']}）；"
        f"被闸掉：无金币价 {st['no_price']}、金币价不足 {st['min_coins']}")
    return sorted(kept, key=lambda x: (x.coins or 0), reverse=True)


def build_rows_futgg(
    items: Iterable[SbcInfo],
    *,
    fill_text: bool = False,
) -> list[SbcRow]:
    """SbcInfo → 导入表行。FUTGenie Icons 归 10931，其余保持原分类。

    extend 用户口径（2026-10-15）：上架时模型「更多扩展属性」要带
    ``set_id`` = futbin 详情页后缀数字 —— 采到就写进行的扩展属性列
    （逗号分隔的 k=v 对），上架时由 build_add_payload 转成结构化列表。
    """
    rows: list[SbcRow] = []
    for item in items:
        if fill_text:
            summary = item.reward or item.description
            description = item.description
        else:
            summary, description = "", ""
        remark = " · ".join(x for x in [
            "New" if item.is_new else "",
            f"FUT.GG {item.raw_extra.get('category', '')}".strip(),
        ] if x)
        # 扩展属性（用户口径 2026-10-15）：**只写 set_id**（futbin 详情页后缀数字），
        # 不再写内部的 sbc_id；futbin 上没有对应项时留空（上架时就不带扩展属性）。
        futbin_id = item.raw_extra.get("futbin_id")
        extend = f"set_id={futbin_id}" if futbin_id else ""
        rows.append(SbcRow(
            title=item.name,
            icon_url=item.icon_url,
            summary=summary[:200],
            description=description[:1000],
            extend=extend,
            cid=(workbook.CID_SBC_ICONS if item.raw_extra.get("futgenie_icons") else
                 CID_SBC_PLAYERS if item.raw_extra.get("players") else CID_SBC_DEFAULT),
            sbc_id=item.sbc_id,
            coins=item.coins,
            platform=item.platform,
            expires=item.expires,
            futbin_url=item.detail_url,
            remark=remark,
        ))
    return rows


# --------------------------------------------------------------------------- #
# SBC 回退源（FUTGenie）—— 云端被 fut.gg 的 Cloudflare 按 IP 封禁时自动启用
# --------------------------------------------------------------------------- #

_FUTGENIE_SBC_URL = FUTGENIE_BASE + "/sbc"
_TILE2_SPLIT = re.compile(r'(?=<a class="cat-tile")')
_TILE2_HREF = re.compile(r'href="/sbc/(\d+)"')
_TILE2_TITLE = re.compile(r'<a class="cat-tile" title="([^"]*)" href="/sbc/\d+"')
_TILE2_TIME = re.compile(r'<time[^>]*class="[^"]*cat-time[^"]*"[^>]*>([^<]+)</time>')
_TILE2_COINS = re.compile(r'cat-valuechip--coins[^>]*>.*?cat-value">([\d.,kKmM]+)</span>', re.S)
# 卡内第一张图 = 卡面图：球员 SBC 是 /api/card-images/{pid}，
# 升级/挑战类是 EA 的 sets 图（https://www.ea.com/…/sbc/companion/sets/images/…png）。
# 不能只匹配 card-images，否则升级/挑战类的图标地址会是空的。
_TILE2_IMG = re.compile(r'<img src="((?:https?://[^"\s]+|/(?!coin\.png|fc-points\.png|icons/)[^"\s]+))"')

_DETAIL2_NAME = re.compile(r'cat-heading-gold">([^<]+)</span>')
_DETAIL2_CAT = re.compile(r'href="/sbc\?cat=([A-Za-z]+)"')
_DETAIL2_COST_ANCHOR = '>Cost</dt>'
_DETAIL2_VALUE = re.compile(r'cat-value">([\d,]+)</span>')
_DETAIL2_TIME = re.compile(r'<time[^>]*dateTime="([^"]+)"[^>]*>([^<]+)</time>')
# 详情页卡面图：球员 SBC 是 /api/card-images/{pid}，升级/挑战类是 EA 的 sets 图
#: 详情页里的 ``fallbackSrc`` = futgenie 自己的**占位图**（EA CDN 上的通用 SBC 图）。
#: 卡面图还没生成时（如 Johan Manzambi），前端就用这张顶上 —— 用户口径 2026-10-17
#: 「futgenie 没图就用他的占位样式」，所以我们也照它的来，而不是拿别站的图。
#: 原始 HTML 里是**转义过的** JSON（``\"fallbackSrc\":\"https://…\"``），所以反斜杠要可选。
_DETAIL2_FALLBACK = re.compile(r'\\?"fallbackSrc\\?"\s*:\s*\\?"([^"\\]+)')
_DETAIL2_IMG = re.compile(
    r'<img src="(/api/card-images/\d+|https://www\.ea\.com/[^"\s]+)"')


def _abbr_to_int(text: str) -> Optional[int]:
    """'42.7k' / '148k' / '1.2m' → 整数；'42,700' 这类逗号形式也兼容。"""
    clean = (text or "").strip().lower().replace(",", "")
    if not clean:
        return None
    mult = 1
    if clean.endswith("k"):
        mult, clean = 1000, clean[:-1]
    elif clean.endswith("m"):
        mult, clean = 1_000_000, clean[:-1]
    try:
        return int(float(clean) * mult)
    except ValueError:
        return None


def parse_sbc_futgenie_list(html_text: str, *, require_time: bool = True) -> list[dict]:
    """futgenie 的 SBC 列表页 → [{id, title, coins(近似), expires_text, img}]。

    ``require_time=True``（默认）：只收卡片**右上角有倒计时**的（还在架上架中的；
    过期的卡片没有时间位 —— 与 packs 一个口径：futgenie 列表上没有的 = 已过期，
    正好做「和列表对齐」）。``False`` 用于**取卡面图映射**——图不管过期不过期。
    """
    out: list[dict] = []
    for block in _TILE2_SPLIT.split(html_text)[1:]:
        if require_time and "cat-time" not in block:   # 任何变体都算有倒计时（见 parse_packs_list）
            continue
        href = _TILE2_HREF.search(block)
        if not href:
            continue
        title_m = _TILE2_TITLE.search(block[:block.find(">") + 200] if ">" in block else block)
        time_m = _TILE2_TIME.search(block)
        coins_m = _TILE2_COINS.search(block)
        img_m = _TILE2_IMG.search(block)
        out.append({
            "id": href.group(1),
            # ⚠️ HTML 属性里的文本是转义过的（&amp; → &)，必须 unescape ——
            #    否则标题会存成「League &amp; Nation Advanced」（2026-10-15 云端实测踩到）
            "title": html.unescape(title_m.group(1) if title_m else "").strip(),
            "coins": _abbr_to_int(coins_m.group(1)) if coins_m else None,
            "expires_text": time_m.group(1).strip() if time_m else "",
            "img": (img_m.group(1) if img_m else ""),
        })
    return out


def _futgenie_icon_sbc_ids(page: str) -> set[str]:
    """Read the IDs from FUTGenie's Icons section, independently of the names."""
    for section in re.finditer(r"<section\b[^>]*>(.*?)</section\s*>", page, re.I | re.S):
        block = section.group(1)
        if re.search(r"<h2\b[^>]*>\s*Icons\s*</h2\s*>", block, re.I):
            return {tile["id"] for tile in parse_sbc_futgenie_list(block, require_time=False)}
    return set()


def parse_sbc_futgenie_detail(html_text: str) -> dict:
    """futgenie 的 SBC 详情页 → {name, coins(精确), players, expires_text, end_time}。

    分类的判据 = 面包屑 ``href="/sbc?cat=Players"``（用户口径「players 的在 10203」
    在 futgenie 上的等价物；Upgrades 同理）。
    """
    name_m = _DETAIL2_NAME.search(html_text)
    coins: Optional[int] = None
    anchor = html_text.find(_DETAIL2_COST_ANCHOR)
    if anchor < 0:
        anchor = html_text.find("cat-valuechip--coins")
    if anchor >= 0:
        value = _DETAIL2_VALUE.search(html_text[anchor:anchor + 700])
        if value:
            coins = _parse_int_text(value.group(1))
    cat_m = _DETAIL2_CAT.search(html_text)
    time_m = _DETAIL2_TIME.search(html_text)
    img_m = _DETAIL2_IMG.search(html_text)
    fb_m = _DETAIL2_FALLBACK.search(html_text)
    return {
        "name": html.unescape(name_m.group(1).strip() if name_m else ""),
        "coins": coins,
        "players": bool(cat_m and cat_m.group(1).lower() == "players"),
        "category": (cat_m.group(1) if cat_m else ""),
        "expires_text": (time_m.group(2).strip() if time_m else ""),
        "end_time": (time_m.group(1) if time_m else ""),
        "img": (img_m.group(1) if img_m else ""),
        "fallback_img": (html.unescape(fb_m.group(1)) if fb_m else ""),
    }


def _read_sbc_set_id_index(*, trigger: bool, cache_path: Optional[Path],
                           log: Callable[[str], None]) -> dict[str, dict[str, str]]:
    """Degrade to no IDs if the optional data source fails or returns invalid data."""
    try:
        data = sbc_index.fetch_index(trigger=trigger, log=log, cache_path=cache_path)
        return {key: row for key, row in data.items() if isinstance(row, dict)}
    except Exception as exc:  # An optional-ID source cannot abort SBC collection.
        log(f"数据站 set_id 暂不可用（{type(exc).__name__}），继续采集 SBC")
        return {}


def collect_sbc_futgenie(
    *,
    min_coins: int = MIN_COINS_DEFAULT,
    log: Callable[[str], None] = print,
    stats: Optional[dict] = None,
    complete: Optional[list[bool]] = None,
    futbin_cache_path: Optional[Path] = None,
    index_cache_path: Optional[Path] = None,
) -> list[SbcInfo]:
    """FUTGenie 的 SBC（回退源）：列表页过闸（近似价）→ 详情页拿全名/精确价/分类。

    id 与 fut.gg **同一套**（都是 EA 的 SBC id），所以两条源采出的行在导入表里
    可以互相刷新（sbc_id 前缀同为 ``gg``）。
    """
    st = stats if stats is not None else {}
    st.setdefault("scanned", 0)
    st.setdefault("no_price", 0)
    st.setdefault("min_coins", 0)
    st.setdefault("passed", 0)
    st.setdefault("players", 0)
    st.setdefault("upgrades", 0)
    st.setdefault("detail_error", 0)
    st["source"] = "futgenie"

    # set_id（用户口径 2026-10-17）：**从数据站取**（云端访问 futbin 网页被 Cloudflare 挡）。
    # 数据站不是实时更新 ⇒ 先点一下它的「采集 SBC」（POST /api/sbc/crawl）。
    # futbin 对照表保留为**兜底**（数据站挂了/没有这条时还能给）。
    index = _read_sbc_set_id_index(trigger=True, cache_path=index_cache_path, log=log)
    futbin_map, futbin_tokens = futbin_set_id_map(cache_path=futbin_cache_path, log=log)

    html_text = _get(_FUTGENIE_SBC_URL)
    icon_ids = _futgenie_icon_sbc_ids(html_text)
    # ⚠️ **不要求倒计时**（2026-10-15 修正）：fut.gg 主源不看有效期，但回退源一开始
    #    沿用了 packs 那条「只收右上角有倒计时」的口径 —— 结果**无限重复类**的 SBC
    #    （如 Marquee Matchups，futgenie 标 Repeatable: Unlimited、没有倒计时）
    #    被整条丢掉 ⇒ 云端采集里没有它 ⇒ 自动下架把在架的商品当"过期"想灭掉（误伤）。
    #    SBC 的"在不在架"就以**列表里有没有**为准（与主源一致）。
    tiles = parse_sbc_futgenie_list(html_text, require_time=False)
    st["scanned"] = len(tiles)
    if complete is not None:
        complete.append(bool(tiles))

    kept: list[SbcInfo] = []
    for tile in tiles:
        approx = tile.get("coins")
        # 第一道闸用列表近似价粗筛（少抓一些详情页）；边界值宁可多进详情
        if approx is not None and approx <= min_coins:
            st["min_coins"] += 1
            continue
        detail_url = f"{FUTGENIE_BASE}/sbc/{tile['id']}"
        try:
            detail = parse_sbc_futgenie_detail(_get(detail_url))
        except FetchError as exc:
            st["detail_error"] += 1
            log(f"  SBC {tile['id']} 详情抓取失败：{exc}")
            continue
        name = detail.get("name") or tile.get("title") or ""
        coins = detail.get("coins")
        if not name or coins is None:
            st["no_price"] += 1
            continue
        if coins <= min_coins:
            st["min_coins"] += 1
            continue
        players = detail.get("players")
        # 卡面图两种形态：相对路径（/api/card-images/…，拼域名）与 EA 绝对地址（原样用）
        img = tile.get("img") or ""
        icon_url = FUTGENIE_BASE + img if img.startswith("/") else img
        # 卡面图 404 时用数据站的图兜底（用户口径 2026-10-17）：新上架的 SBC，
        # futgenie 的 /api/card-images/<id> 常常还没生成（Johan Manzambi 实测 404，
        # 详情页用的也是同一个地址）。这里**每轮都重新判断** ⇒ futgenie 出图后自动换回来。
        if icon_url and not sbc_index.probe_image(icon_url):
            # 用 **futgenie 自己的占位图**（页面里的 fallbackSrc，EA CDN 上的通用 SBC 图）——
            # 用户口径 2026-10-17「futgenie 没图就用他的占位样式」。
            # 每轮都重新判断 ⇒ futgenie 一生成出真图，下一轮自动换回来。
            fallback_img = detail.get("fallback_img") or ""
            if fallback_img:
                log(f"  {name}：futgenie 卡面图暂缺 → 先用它的占位图")
                icon_url = fallback_img
            else:
                log(f"  {name}：futgenie 卡面图暂缺，且页面里没有 fallbackSrc → 这张会没图")
        kept.append(SbcInfo(
            sbc_id=f"{SBC_PREFIX}{tile['id']}",
            name=name,
            detail_url=detail_url,
            expires=detail.get("expires_text") or tile.get("expires_text", ""),
            icon_url=icon_url,
            coins=coins,
            platform="PS/Xbox",
            raw_extra={
                "source": "futgenie",
                "players": players,
                "futgenie_icons": (tile["id"] in icon_ids
                                   or str(detail.get("category") or "").casefold() == "icons"),
                "category": detail.get("category", ""),
                "end_time": detail.get("end_time", ""),
                "futbin_id": (sbc_index.set_id_of(index, name)
                              or _match_set_id(name, futbin_map, futbin_tokens, log=log)[0]),
            },
        ))
        if players:
            st["players"] += 1
        else:
            st["upgrades"] += 1

    # Detail collection gives the asynchronous index crawl more time to finish.
    missing_ids = [item for item in kept if not item.raw_extra.get("futbin_id")]
    if missing_ids:
        latest = _read_sbc_set_id_index(trigger=False, cache_path=index_cache_path, log=log)
        recovered = 0
        for item in missing_ids:
            set_id = sbc_index.set_id_of(latest, item.name)
            if set_id:
                item.raw_extra["futbin_id"] = set_id
                recovered += 1
        log(f"数据站复查 set_id：补回 {recovered} 条，仍缺 {len(missing_ids) - recovered} 条")

    st["passed"] = len(kept)
    log(f"FUTGenie（SBC 回退源）：列表 {st['scanned']} 个在架 SBC，"
        f"金币价 > {min_coins} 的 {st['passed']} 个"
        f"（Players {st['players']} / 其余 {st['upgrades']}）；"
        f"被闸掉：金币价不足 {st['min_coins']}、无价/无名 {st['no_price']}、"
        f"详情失败 {st['detail_error']}")
    return sorted(kept, key=lambda x: (x.coins or 0), reverse=True)


# --------------------------------------------------------------------------- #
# Packs（FUTGenie 页面）
# --------------------------------------------------------------------------- #

_TILE_SPLIT = re.compile(r'(?=<a class="cat-tile)')
_TILE_HREF = re.compile(r'href="/packs/(\d+)"')
_TILE_TIME = re.compile(r'<time[^>]*class="[^"]*cat-time[^"]*"[^>]*>([^<]+)</time>')
_TILE_NAME = re.compile(r'<h3 class="truncate[^"]*"[^>]*title="([^"]*)"')

_DETAIL_NAME = re.compile(r'cat-heading-gold">([^<]+)</span>')
_DETAIL_COINS_ANCHOR = 'cat-label">Coins</span>'
_DETAIL_VALUE = re.compile(r'cat-value">([^<]+)</span>')
_DETAIL_EXPIRES = re.compile(
    r'cat-kv__label">Expires</dt>.*?<time[^>]*dateTime="([^"]+)"[^>]*>([^<]+)</time>', re.S)
_DETAIL_IMAGE = re.compile(r'<img src="(https://www\.ea\.com/[^"]+)"')


def parse_packs_list(html_text: str) -> list[dict]:
    """列表页 → [{id, expires_text, name(列表缩写名)}]，**只留右上角有倒计时的卡片**。

    ⚠️ 判据是「块里有 ``cat-time``（**任何变体**）+ 文本能解析成倒计时」。
    2026-10-16 踩过：futgenie 把类名从 ``cat-time`` 改成 ``cat-time--soon``，
    死认 ``--active`` 的结果是**一个 pack 都采不到**（页面里 --active 出现 0 次），
    采集表里没有它们 ⇒ 自动下架把**还在倒计时**的 pack 全当过期灭掉了。
    所以：只认前缀 ``cat-time``，后面跟什么态都不管。
    """
    packs: list[dict] = []
    for block in _TILE_SPLIT.split(html_text)[1:]:
        if "cat-time" not in block:
            continue
        href = _TILE_HREF.search(block)
        time_match = _TILE_TIME.search(block)
        if not href or not time_match:
            continue
        name_match = _TILE_NAME.search(block)
        packs.append({
            "id": href.group(1),
            "expires_text": time_match.group(1).strip(),
            "list_name": (name_match.group(1) if name_match else "").strip(),
        })
    return packs


def parse_pack_detail(html_text: str) -> dict:
    """详情页 → {name, coins, expires_text, end_time, icon_url}。"""
    name_match = _DETAIL_NAME.search(html_text)
    coins: Optional[int] = None
    anchor = html_text.find(_DETAIL_COINS_ANCHOR)
    if anchor >= 0:
        window = html_text[anchor:anchor + 600]
        value = _DETAIL_VALUE.search(window)
        if value:
            coins = _parse_int_text(value.group(1))
    expires_match = _DETAIL_EXPIRES.search(html_text)
    image_match = _DETAIL_IMAGE.search(html_text)
    return {
        # ⚠️ HTML 文本必须 unescape（&amp; → &），否则标题带实体存库
        "name": html.unescape(name_match.group(1).strip() if name_match else ""),
        "coins": coins,
        "expires_text": (expires_match.group(2).strip() if expires_match else ""),
        "end_time": (expires_match.group(1) if expires_match else ""),
        "icon_url": (image_match.group(1) if image_match else ""),
    }


def collect_packs_futgenie(
    *,
    log: Callable[[str], None] = print,
    stats: Optional[dict] = None,
    complete: Optional[list[bool]] = None,
) -> list[SbcInfo]:
    """FUTGenie packs：只收**右上角有倒计时**的，进详情页拿全名 + 精确金币价。"""
    st = stats if stats is not None else {}
    st.setdefault("scanned", 0)
    st.setdefault("no_time", 0)
    st.setdefault("no_price", 0)
    st.setdefault("detail_error", 0)
    st.setdefault("passed", 0)

    html_text = _get(FUTGENIE_PACKS_URL)
    tiles = parse_packs_list(html_text)
    st["scanned"] = len(tiles)
    st["no_time"] = html_text.count('class="cat-tile') - len(tiles)
    if complete is not None:
        complete.append(bool(html_text.strip()) and "cat-tile" in html_text)

    kept: list[SbcInfo] = []
    for tile in tiles:
        detail_url = f"{FUTGENIE_BASE}/packs/{tile['id']}"
        try:
            detail = parse_pack_detail(_get(detail_url))
        except FetchError as exc:
            st["detail_error"] += 1
            log(f"  pack {tile['id']} 详情抓取失败：{exc}")
            continue
        name = detail.get("name") or tile.get("list_name") or ""
        if not name:
            st["detail_error"] += 1
            log(f"  pack {tile['id']} 详情里拿不到全名，跳过")
            continue
        if detail.get("coins") is None:
            st["no_price"] += 1
            log(f"  {name}：详情里拿不到金币价，跳过")
            continue
        kept.append(SbcInfo(
            sbc_id=f"{PACKS_PREFIX}{tile['id']}",
            name=name,
            detail_url=detail_url,
            expires=detail.get("expires_text") or tile.get("expires_text", ""),
            icon_url=detail.get("icon_url", ""),
            coins=detail.get("coins"),
            platform="全平台",
            raw_extra={"source": "futgenie", "end_time": detail.get("end_time", "")},
        ))

    st["passed"] = len(kept)
    log(f"FUTGenie：列表 {st['scanned'] + st['no_time']} 个 pack，右上角有倒计时的 "
        f"{st['scanned']} 个，采到金币价的 {st['passed']} 个；"
        f"跳过：无倒计时 {st['no_time']}、无金币价 {st['no_price']}、详情失败 {st['detail_error']}")
    return sorted(kept, key=lambda x: (x.coins or 0), reverse=True)


def build_rows_packs(items: Iterable[SbcInfo], *, fill_text: bool = False) -> list[SbcRow]:
    """packs → 导入表行。cid = 10255（In-Game Packs 叶子；9629 已不是叶子，新增必须走叶子）。"""
    rows: list[SbcRow] = []
    for item in items:
        rows.append(SbcRow(
            title=item.name,
            icon_url=item.icon_url,
            # Pack 的更多扩展属性使用 FUTGenie 金币面值。
            extend=("zh_title=" + workbook.pack_coin_title(item.coins)) if workbook.pack_coin_title(item.coins) else "",
            cid=CID_PACKS_LEAF,
            sbc_id=item.sbc_id,
            coins=item.coins,
            platform=item.platform,
            expires=item.expires,
            futbin_url=item.detail_url,
            remark="FUTGenie",
        ))
    return rows


# --------------------------------------------------------------------------- #
# 与列表对齐（sync）—— SBC 与 Packs 各管各的行，互不越界
# --------------------------------------------------------------------------- #

# 只刷 SBC 参考列 —— 绝不动用户可能改过的业务列（名称/单价/折扣/摘要/描述/扩展属性）
_REFRESH_FIELDS = ("coins", "expires", "platform", "futbin_url", "remark")

# 图标地址单独对待（2026-10-15，用户口径：**表里的采集行一律用采集站的图**）——
# 「图标地址」是业务列，平时绝不动；但收编/刷新时无条件跟随新源：
# futbin 的旧图是带签名的小图（会过期 → 界面「无图」），留着没有意义。
# 行内 icon_path（用户自己上传的本地图）优先级更高，不受这里影响。
_REFRESH_FIELDS = ("coins", "expires", "platform", "futbin_url", "remark")


_ENTITY_RE = re.compile(r"&(amp|lt|gt|quot|#39|#x27|nbsp);")


def _has_entity(text: str) -> bool:
    """标题里是否还残留 HTML 实体（历史版本把 futgenie 的属性文本原样入库的痕迹）。"""
    return bool(_ENTITY_RE.search(text or ""))


def _scoped_sync(
    path: str | Path,
    fresh_rows: list[SbcRow],
    *,
    in_scope: Callable[[SbcRow], bool],
    adopt_by_title: bool,
    allow_drop: bool,
    source_label: str,
    log: Callable[[str], None],
) -> dict:
    """通用「和当前列表对齐」：删已下架的、刷在架的、（可选）按标题收编旧行。

    只处理 ``in_scope(row)`` 为真的行；不在 scope 内的行一律**原样保留**
    （SBC 同步不碰 packs 行，packs 同步不碰 SBC 行 —— 两边共用一张表，必须各管各的）。

    ``adopt_by_title=True``（SBC 首次换源用）：旧行（futbin 时代的数字 sbc_id）
    按**标题**对上本轮采到的新行就收编 —— sbc_id 换成新前缀 id 并刷新参考列、
    cid 按新口径改；对不上的按已下架处理（删除）。
    """
    fresh_by_id = {r.sbc_id: r for r in fresh_rows if r.sbc_id}
    fresh_by_title = {r.title.strip().lower(): r for r in fresh_rows if r.title}

    target = Path(path)
    rows = read_rows(target)

    keep: list[SbcRow] = []
    dropped: list[SbcRow] = []
    refreshed: list[tuple[SbcRow, list[str]]] = []
    adopted: list[str] = []
    kept_blind = 0

    for row in rows:
        if not in_scope(row):
            keep.append(row)
            continue

        sid = str(row.sbc_id or "").strip()
        new = fresh_by_id.get(sid)
        if new is None and adopt_by_title:
            legacy = fresh_by_title.get((row.title or "").strip().lower())
            if legacy is not None and sid and not sid.startswith((SBC_PREFIX, PACKS_PREFIX)):
                # 旧源（futbin 数字 id）的行按标题收编：换 id / 刷参考列 / cid 按新口径 /
                # 图标地址无条件换新源的（用户口径：采集行一律用采集站的图）
                row.sbc_id = legacy.sbc_id
                if row.icon_url != legacy.icon_url and legacy.icon_url:
                    row.icon_url = legacy.icon_url
                    changed = ["sbc_id", "icon_url"]
                else:
                    changed = ["sbc_id"]
                for field in _REFRESH_FIELDS:
                    if getattr(row, field) != getattr(legacy, field):
                        changed.append(field)
                    setattr(row, field, getattr(legacy, field))
                if row.cid != legacy.cid:
                    row.cid = legacy.cid
                    changed.append("cid")
                adopted.append(row.title)
                refreshed.append((row, changed))
                keep.append(row)
                continue

        if new is None:
            if allow_drop:
                dropped.append(row)
                continue
            kept_blind += 1
            keep.append(row)
            continue

        changed = [f for f in _REFRESH_FIELDS if getattr(row, f) != getattr(new, f)]
        for field in changed:
            setattr(row, field, getattr(new, field))
        # 标题自愈：历史版本曾把 futgenie 属性文本原样入库（"League &amp; Nation Advanced"，
        # 2026-10-15 云端实测）——采集名是权威来源，含 HTML 实体的标题一律按本轮采集名修正；
        # 用户自己改过的正常标题（不含实体）不受影响。
        if new.title and row.title != new.title and _has_entity(row.title):
            row.title = new.title
            changed.append("title")
        if row.cid != new.cid and sid.startswith(SBC_PREFIX):
            # 跟随采集来源的分类更新导入表；已有后台模型由上架去重识别。
            row.cid = new.cid
            changed.append("cid")
        # 扩展属性规范化（用户口径：**只要 set_id**，不要内部的 sbc_id）：
        # 旧 futbin 行的 "sbc_id=1000013"（纯数字 = 当年 futbin 后缀）镜像成 set_id；
        # 换源后新追加行的 set_id 在本轮采集的新行里；都没有就清空（不留 sbc_id）。
        fresh_set = re.search(r"(?:^|,)set_id=(\d+)(?:,|$)", new.extend or "")
        legacy_digit = re.search(r"(?:^|,)sbc_id=(\d+)(?:,|$)", row.extend or "")
        set_id_value = (fresh_set.group(1) if fresh_set
                        else (legacy_digit.group(1) if legacy_digit else ""))
        desired_extend = f"set_id={set_id_value}" if set_id_value else ""
        if sid.startswith(PACKS_PREFIX):
            # 保留其他扩展属性，仅更新 Pack 的 zh_title。
            parts = [p.strip() for p in str(row.extend or "").replace("，", ",").split(",")
                     if p.strip() and p.partition("=")[0].strip() != "zh_title"]
            coin_title = workbook.pack_coin_title(new.coins)
            if coin_title:
                parts.append("zh_title=" + coin_title)
            desired_extend = ", ".join(parts)
        if (row.extend or "").strip() != desired_extend:
            row.extend = desired_extend
            changed.append("extend")
        # 图标地址无条件跟随新源（用户口径：采集行一律用采集站的图）。
        # 行内 icon_path（用户自己上传的本地图）优先级更高，不受这里影响。
        if row.icon_url != new.icon_url and new.icon_url:
            row.icon_url = new.icon_url
            changed.append("icon_url")
        if changed:
            refreshed.append((row, changed))
        keep.append(row)

    wrote = False
    backup: Optional[Path] = None
    if dropped or refreshed:
        _, backup = save_rows(target, keep)
        wrote = True
        if dropped:
            log(f"同步（{source_label}）：删掉 {len(dropped)} 行已下架的行 —— "
                + "、".join(r.title or str(r.sbc_id) for r in dropped)
                + (f"（备份：{backup.name}）" if backup else ""))
        if adopted:
            log(f"同步（{source_label}）：按标题收编了 {len(adopted)} 行旧源数据 —— "
                + "、".join(adopted[:6]) + (f" 等 {len(adopted)} 行" if len(adopted) > 6 else ""))
        if refreshed:
            names = "、".join(f"{r.title}({'/'.join(f)})" for r, f in refreshed[:6])
            more = f" 等 {len(refreshed)} 行" if len(refreshed) > 6 else ""
            log(f"同步（{source_label}）：刷新了 {len(refreshed)} 行 —— {names}{more}")
    else:
        log(f"同步（{source_label}）：导入表与当前列表一致，无需改动")

    if kept_blind:
        log(f"⚠️ {source_label} 列表没抓完整，{kept_blind} 行「不在列表里」的一律**保留**"
            f"（不靠一次不完整的抓取判下架）")

    return {
        "dropped": [r.title or str(r.sbc_id) for r in dropped],
        "refreshed": [(r.title, fields) for r, fields in refreshed],
        "adopted": adopted,
        "kept_blind": kept_blind,
        "wrote": wrote,
    }


def sync_futgg_live(
    path: str | Path,
    fresh_rows: list[SbcRow],
    *,
    allow_drop: bool = True,
    log: Callable[[str], None] = print,
) -> dict:
    """SBC 侧同步：只动 fut.gg（``gg`` 前缀）与旧 futbin 数字 id 的行；packs 行不碰。"""
    return _scoped_sync(
        path, fresh_rows,
        in_scope=lambda r: not str(r.sbc_id or "").startswith(PACKS_PREFIX),
        adopt_by_title=True,
        allow_drop=allow_drop,
        source_label="FUT.GG",
        log=log,
    )


def sync_packs_live(
    path: str | Path,
    fresh_rows: list[SbcRow],
    *,
    allow_drop: bool = True,
    log: Callable[[str], None] = print,
) -> dict:
    """Packs 侧同步：只动 FUTGenie（``fg`` 前缀）的行；SBC 行不碰。"""
    return _scoped_sync(
        path, fresh_rows,
        in_scope=lambda r: str(r.sbc_id or "").startswith(PACKS_PREFIX),
        adopt_by_title=False,
        allow_drop=allow_drop,
        source_label="FUTGenie",
        log=log,
    )


# --------------------------------------------------------------------------- #
# 顶层入口（形状与 fetch_sbc.run_fetch 一致，webapp 侧可原位换）
# --------------------------------------------------------------------------- #

def _run_fetch_common(
    items: list[SbcInfo],
    rows: list[SbcRow],
    *,
    output_path: str | Path,
    history_path: str | Path,
    append: bool,
    sync_result: dict | None,
    sync_fn,
    allow_drop: bool,
    log: Callable[[str], None],
) -> tuple[Path, int]:
    history = History(history_path)
    target = Path(output_path)
    if append and target.is_file() and sync_fn is not None:
        result = sync_fn(target, rows, allow_drop=allow_drop, log=log)
        if sync_result is not None:
            sync_result.update(result)
    if append and target.is_file():
        target, added, skipped = append_rows(target, rows)
        log(f"追加完成：新增 {added} 行，已存在跳过 {skipped} 行")
    else:
        if target.is_file():
            backup = target.with_name(
                f"{target.stem}.{time.strftime('%Y%m%d-%H%M%S')}.bak{target.suffix}")
            try:
                shutil.copy2(target, backup)
                log(f"覆盖前已备份旧表：{backup.name}")
            except OSError as exc:
                log(f"⚠️ 旧表备份失败（仍会继续覆盖）：{exc}")
        write_template(target, rows)
        added = len(rows)
        log(f"已生成新表：{added} 行")
    for item in items:
        history.mark(item.sbc_id, item.name, {"coins": item.coins})
    history.save()
    return target, added


def run_fetch_sbc(
    output_path: str | Path,
    *,
    history_path: str | Path,
    min_coins: int = MIN_COINS_DEFAULT,
    fill_text: bool = False,
    append: bool = True,
    sync_live: bool = True,
    futbin_map_path: Optional[Path] = None,
    index_map_path: Optional[Path] = None,
    log: Callable[[str], None] = print,
    stats: Optional[dict] = None,
    sync_out: Optional[dict] = None,
) -> tuple[Path, int]:
    """抓 FUT.GG 全量 SBC（唯一闸门：金币价 > min_coins）→ 追加进导入表。"""
    complete: list[bool] = []
    items = collect_sbc_futgg(min_coins=min_coins, log=log, stats=stats,
                              complete=complete, futbin_cache_path=futbin_map_path,
                              index_cache_path=index_map_path)
    rows = build_rows_futgg(items, fill_text=fill_text)
    return _run_fetch_common(
        items, rows,
        output_path=output_path, history_path=history_path,
        append=append,
        sync_result=sync_out,
        sync_fn=sync_futgg_live if (append and sync_live) else None,
        allow_drop=bool(complete and complete[0]),
        log=log,
    )


def run_fetch_packs(
    output_path: str | Path,
    *,
    history_path: str | Path,
    fill_text: bool = False,
    append: bool = True,
    sync_live: bool = True,
    log: Callable[[str], None] = print,
    stats: Optional[dict] = None,
    sync_out: Optional[dict] = None,
) -> tuple[Path, int]:
    """抓 FUTGenie packs（只收有倒计时的）→ 追加进同一张导入表。"""
    complete: list[bool] = []
    items = collect_packs_futgenie(log=log, stats=stats, complete=complete)
    rows = build_rows_packs(items, fill_text=fill_text)
    return _run_fetch_common(
        items, rows,
        output_path=output_path, history_path=history_path,
        append=append,
        sync_result=sync_out,
        sync_fn=sync_packs_live if (append and sync_live) else None,
        allow_drop=bool(complete and complete[0]),
        log=log,
    )
