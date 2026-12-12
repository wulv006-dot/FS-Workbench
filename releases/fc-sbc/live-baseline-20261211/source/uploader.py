"""SBC 上架编排：新增产品模型 -> 回读模型 ID -> 批量上架（站点/服务区全选）。

安全设计（与 FC27 球员维护工具一致）：
- 默认"预览（dry-run）"，不动后台；
- 真正执行前由调用方做一次人工确认；
- 逐步回读：新增模型后用标题回查拿到真实模型 ID，拿不到就停止；
- 任何写操作失败即停止，并把进度写入 run_journal.json，重跑时可跳过已完成的模型；
- 账号密码 token 不落盘。
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Callable, Iterable, Mapping, Optional, Sequence

from admin_client import CID_SBC_ADD, GID_FC27, AdminClient, AdminError
from fetch_sbc import http_download
from iconfix import SUPPORTED_EXT, TARGET_EDGE, fix_icon
from workbook import (BASE_FEE, DEFAULT_MARKUP, NON_REPEATABLE_SUFFIX, PRICE_FLOOR,
                      SbcRow, effective_title, PACKS_PRICE_CIDS, pack_coin_title, sbc_set_id,
                      DEFAULT_CID, CID_SBC_PLAYERS, CID_SBC_ICONS)

JPEG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif")


#: 尾部「重复规则」括号后缀：``(Non-repeatable)`` / ``(Repeatable:1;3-day Refresh)`` /
#: ``（Repeatable: Unlimited）`` 都算。**只认括号里有 repeat 的**（2026-10-21 用户口径），
#: 名字里别的括号（如 ``(Player Pick)``）不动 —— 宁可少合并，不可错合并。
_TRAILING_REPEAT_SUFFIX = re.compile(
    r"\s*[（(][^（()）]*repeat[^（()）]*[)）]\s*$", re.IGNORECASE)


def strip_repeat_suffix(title: str) -> str:
    """反复剥掉结尾的「重复规则」括号后缀（可能叠了多层）。"""
    text = str(title or "").strip()
    for _ in range(5):                     # 叠多层也够用；加次数上限防死循环
        trimmed = _TRAILING_REPEAT_SUFFIX.sub("", text).strip()
        if trimmed == text:
            break
        text = trimmed
    return text


def normalize_title(title: str) -> str:
    """标题归一化：**去掉尾部「重复规则」括号后缀** + 大小写折叠 + 压缩空白。

    用户口径：
    * 2026-10-15（选 B 跨类目去重）：同一个 SBC 后台可能叫 ``X`` 或 ``X(Non-repeatable)``，
      也可能躺在 9971 / 10203 两个类目的任一个里 —— 判"是不是同一个"时都算同一个；
    * 2026-10-21：**不止 ``(Non-repeatable)``** —— ``(Repeatable:1;3-day Refresh)``、
      ``（Repeatable: Unlimited）`` 这类也一样剥，否则上架会重复建模型、自动下架会误杀。
    """
    return " ".join(strip_repeat_suffix(title).casefold().split())


SBC_LISTING_CIDS = frozenset({DEFAULT_CID, CID_SBC_PLAYERS, CID_SBC_ICONS})


def sbc_listing_title_key(title: str) -> str:
    """Ignore trailing parenthesized qualifiers for SBC listing deduplication."""
    original = str(title or "").strip()
    text = original
    while text.endswith((")", "）")):
        depth = 0
        for idx in range(len(text) - 1, -1, -1):
            char = text[idx]
            if char in ")）":
                depth += 1
            elif char in "(（":
                depth -= 1
                if depth == 0:
                    text = text[:idx].rstrip()
                    break
        else:
            break
    return " ".join((text or original).casefold().split())


def build_title_index(client: AdminClient, cids: Iterable[int], *, gid: int = GID_FC27,
                      log: Callable[[str], None] = print) -> dict[str, Mapping]:
    """跨类目建「归一化标题 → 后台模型行」索引（跨类目去重用）。

    上架器天然是按类目工作的（`fetch_existing` 只拉自己那个 cid），
    所以"后台 9971 里已有 X(Non-repeatable)、而本次要建的 X 归 10203"这种
    跨类目同名，光靠它认不出来 —— 这里补一张全局表。
    """
    index: dict[str, Mapping] = {}
    for cid in cids:
        page = 1
        scanned = 0
        title_key = sbc_listing_title_key if int(cid) in SBC_LISTING_CIDS else normalize_title
        while True:
            page_data = client.list_models(gid=gid, cid=int(cid), page=page, limit=200)
            for row in page_data.rows:
                title = str(row.get("title") or "").strip()
                if title:
                    index.setdefault(title_key(title), row)
            scanned += len(page_data.rows)
            if not page_data.rows or page >= 200 or scanned >= (page_data.total or 0):
                break
            page += 1
    log(f"跨类目同名索引：{len(index)} 个模型（类目 {'+'.join(str(c) for c in cids)}）")
    return index


@dataclass
class Plan:
    ready: list[SbcRow] = field(default_factory=list)      # 可新增
    duplicates: list[SbcRow] = field(default_factory=list)  # 后台已存在同名模型
    invalid: list[SbcRow] = field(default_factory=list)     # 缺标题/图标等

    @property
    def total(self) -> int:
        return len(self.ready) + len(self.duplicates) + len(self.invalid)


def build_extend_list(row: SbcRow) -> list[dict]:
    """把导入表「扩展属性」列（``k=v, k=v`` 文本）转成后台 more.extend 的结构化列表。

    元素形状 = ``{"key": ..., "value": ...}``（值是**字符串**，与球员维护工具
    实测的 more.extend 结构一致）。

    用户口径（2026-10-15）：**SBC 只带 ``set_id``**（= futbin 详情页后缀数字），
    **不要带 ``sbc_id``** —— 那是我们内部的溯源键，后台不需要。
    所以这里：``sbc_id`` 一律丢弃；旧 futbin 行的 ``sbc_id=1000022``（纯数字 =
    当年 futbin 后缀）**镜像**成 set_id 保留下来。
    """
    pairs: list[tuple[str, str]] = []
    for part in str(row.extend or "").replace("，", ",").split(","):
        part = part.strip()
        if not part or "=" not in part:
            continue
        key, _, value = part.partition("=")
        key = key.strip()
        value = value.strip()
        if key and value:
            pairs.append((key, value))

    if not any(k == "set_id" for k, _ in pairs):
        set_id = sbc_set_id(row) if row.cid in SBC_LISTING_CIDS else next(
            (value for key, value in pairs if key == "sbc_id" and value.isdigit()), None)
        if set_id:
            pairs.append(("set_id", set_id))

    seen: set[str] = set()
    out: list[dict] = []
    for key, value in pairs:
        if key == "sbc_id":
            continue          # 用户口径：不要 sbc_id
        if key in seen:
            continue          # 同名键只保留第一条（后台 UI 也不允许重复键名）
        seen.add(key)
        out.append({"key": key, "value": value})
    # 兼容已采集的旧 Pack 行：不要求用户删行重采，新增模型时仍带上金币面值。
    if row.cid in PACKS_PRICE_CIDS and str(row.sbc_id or "").startswith("fg"):
        coin_title = pack_coin_title(row.coins)
        if coin_title:
            out = [item for item in out if item["key"].strip().lower() != "zh_title"]
            out.append({"key": "zh_title", "value": coin_title})
    return out


def build_add_payload(row: SbcRow, *, gid: int, cid: int, top_cid: int, price: Decimal, icon_id: int, icon_url: str) -> dict:
    """按后台"添加"表单的 defaultItems 结构组装新增模型的请求体。

    字段与默认值取自线上 ``index-9bfb3db5.js``（GoodsMould 页面配置）里那段
    ``defaultItems``，逐字对齐，不额外臆造字段；``onSubmit`` 对新增
    （``top_cid`` 非 1/4 且无 ``id``）会把 ``more.baseprop`` 规范化为
    ``{id, base, price, monodromy, custom}``，未选任何属性时发出去的就是
    ``[{id:0, base:"", price:"", monodromy:"", custom:""}]``。

    2026-09-24 已用真实账号实测：cid 传叶子类目 ``9971`` 时后端返回
    ``{"code":1,"msg":"保存成功"}``，回读模型与已有产品的字段结构一致；
    cid 传父级 ``9625`` 会被拒绝（"必须为最后一级类目！"）。
    """

    return {
        "gid": int(gid),
        "sid": "",
        "aid": "",
        "cid": int(cid),
        "top_cid": int(top_cid),
        "tid": "0",
        # Use the supplied title for creation; legacy suffix matching stays in plan().
        "title": (row.title or "").strip(),
        "icon": int(icon_id),
        "pic": "",
        "partner": "",
        "summary": row.summary or "",
        "desc": row.description or "",
        "sort": 1000,
        "lv": 0,
        "time": "",
        "shelf_time": "0",
        "duration": "0",
        "min_qty": int(row.min_qty or 1),
        "discount": int(row.discount or 100),
        "price": float(price),
        "buy_price": 0,
        "buy_price_cny": 0,
        "is_hot": str(row.is_hot or "0"),
        "is_rec": "1",      # 用户口径 2026-10-17：新上架的 SBC 打开「推荐」
        "is_code": "0",
        "is_put": "0",
        "auto_off": "0",
        "status": str(row.enabled if row.enabled is not None else 1),
        "buy_status": "0",
        "attr_switch": "0",
        "sku_switch": "0",
        "ranked_ready": "0",
        "skin_count": 0,
        "more": {
            "baseprop": [{"id": 0, "base": "", "price": "", "monodromy": "", "custom": ""}],
            "saleprop": [],
            "skuTableSet": [],
            "gold": [],
            "discount": [],
            "price": [],
            "give": [],
            "hot": [],
            "delivery_time": [],
            "lv": "",
            "lv_price": "",
            "hour": "",
            "lv_title": "",
            # 扩展属性（更多扩展属性）： [{"key":"set_id","value":"1000026"}, …]
            # 用户口径（2026-10-15）：SBC 模型要带 set_id = futbin 详情页后缀数字
            "extend": build_extend_list(row),
        },
        "_format": {"icon_format": icon_url or "", "pic_format": []},
        "_extend": {"site_ids": [], "aids": [], "duration": "0"},
    }


def safe_filename(value: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "_", value).strip() or "icon"


def icon_stem(row: SbcRow) -> str:
    """一条 SBC 的图标文件名主干 —— 必须**稳定**，换标题也不能变。

    优先级：SBC ID → FUTBIN 链接的哈希。这样用户在界面上改了产品名称，
    之前上传/下载好的图标仍然能被找回（否则改个名图就丢了）。
    """

    if row.sbc_id:
        return safe_filename(str(row.sbc_id))
    basis = row.futbin_url or row.title or "icon"
    return hashlib.sha1(basis.encode("utf-8")).hexdigest()[:16]


def icon_extensions() -> tuple[str, ...]:
    return JPEG_EXT


class Uploader:
    def __init__(
        self,
        client: AdminClient,
        *,
        cache_dir: Path,
        log: Callable[[str], None] = print,
        cid: int = CID_SBC_ADD,
        gid: int = GID_FC27,
        auto_fix: bool = True,
        target_edge: int = TARGET_EDGE,
        title_index: Optional[Mapping[str, Mapping]] = None,
    ) -> None:
        self.client = client
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        # icons/     = 成品图，真正上传到后台的就是这些
        # icons_raw/ = futbin 原始下载（只读）。修复始终从原始图算起，
        #              所以重复点"一键修复"不会修一次糊一次。
        self.icon_dir = self.cache_dir / "icons"
        self.raw_dir = self.cache_dir / "icons_raw"
        self.icon_dir.mkdir(parents=True, exist_ok=True)
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.journal_path = self.cache_dir / "run_journal.json"
        self.log = log
        self.cid = cid
        self.gid = gid
        # 跨类目同名索引（归一化标题 → 后台模型行）。用户口径「选 B」：
        # 后台**任何 SBC 类目**里已有同名（含带 (Non-repeatable) 后缀的旧版）就不再新建，
        # 直接把那一行收下复用（回填 model_id）。
        self.title_index: Mapping[str, Mapping] = title_index or {}
        self.top_cid = 0
        self.auto_fix = auto_fix
        self.target_edge = target_edge

    # ---------------- 后台现状 ----------------
    def fetch_existing(self) -> dict[str, Mapping]:
        """拉取本类目下全部模型，返回 {标题: 行}。"""

        result: dict[str, Mapping] = {}
        page = 1
        while True:
            page_data = self.client.list_models(gid=self.gid, cid=self.cid, page=page, limit=200)
            self.top_cid = page_data.top_cid or self.top_cid
            for row in page_data.rows:
                title = str(row.get("title") or "").strip()
                if title:
                    result.setdefault(title, row)
            if len(page_data.rows) == 0 or len(result) >= page_data.total:
                break
            page += 1
            if page > 200:
                break
        self.log(f"后台 {self.cid} 类目现有模型：{len(result)} 个")
        return result

    def describe_scope(self) -> str:
        page_data = self.client.list_models(gid=self.gid, cid=self.cid, page=1, limit=1)
        self.top_cid = page_data.top_cid or self.top_cid
        sites = page_data.all_site_ids
        areas = page_data.all_aids
        names = {str(x.get("id")): str(x.get("full_title") or x.get("title") or "") for x in page_data.site_config}
        area_names = {str(x.get("id")): str(x.get("title") or "") for x in page_data.game_area_config}
        site_text = ", ".join(f"{i}({names.get(str(i), '')})" for i in sites) or "未返回"
        area_text = ", ".join(f"{i}({area_names.get(str(i), '')})" for i in areas) or "未返回"
        return f"站点 {len(sites)} 个：{site_text}\n游戏服务区 {len(areas)} 个：{area_text}"

    # ---------------- 计划 ----------------
    def plan(
        self,
        rows: Iterable[SbcRow],
        *,
        per_coin: Decimal,
        markup: Decimal = DEFAULT_MARKUP,
        base_fee: Decimal = BASE_FEE,
        skip_existing: bool = True,
        planned_sbc_titles: Optional[set[str]] = None,
        pc: bool = False,
    ) -> Plan:
        """per_coin 是「每 1 枚金币的美元价」，由 pricing.fetch_coin_prices() 提供。"""

        is_sbc = self.cid in SBC_LISTING_CIDS
        existing = self.fetch_existing() if skip_existing or is_sbc else {}
        existing_sbc_titles = {}
        if is_sbc:
            for title, model in existing.items():
                existing_sbc_titles.setdefault(sbc_listing_title_key(title), model)
        planned_titles = planned_sbc_titles if planned_sbc_titles is not None else set()
        plan = Plan()
        for row in rows:
            row.status = "待处理"
            row.include = True
            price = row.effective_price(per_coin, markup, base_fee, pc=pc)
            if not row.title:
                row.status = "无效：缺少产品名称"
                row.include = False
                plan.invalid.append(row)
                continue
            if not row.icon_url and not (row.icon_path and row.icon_path.is_file()):
                row.status = "无效：缺少图标（图标地址为空且本地没有图片）"
                row.include = False
                plan.invalid.append(row)
                continue
            if price is None:
                row.status = "无效：无法计算单价（缺金币价或单价）"
                row.include = False
                plan.invalid.append(row)
                continue
            if price < PRICE_FLOOR:
                row.status = f"无效：单价低于 ${PRICE_FLOOR}"
                row.include = False
                plan.invalid.append(row)
                continue
            row.price_usd = price
            submitted_title = effective_title(row)
            same_cat = existing.get(submitted_title) or existing.get(row.title)
            if is_sbc:
                listing_key = sbc_listing_title_key(row.title)
                same_cat = same_cat or existing_sbc_titles.get(listing_key)
                hit = same_cat or self.title_index.get(listing_key)
            else:
                hit = (same_cat or self.title_index.get(normalize_title(submitted_title))
                       or self.title_index.get(normalize_title(row.title)))
            if hit is not None:
                same_place = same_cat is not None
                if same_place:
                    row.status = "后台已存在同名模型，跳过"
                else:
                    # 跨类目复用：把对方的状态一起说出来 —— 旧模型很可能是「灭」的，
                    # 那样这个 SBC 其实不在售，别让人以为万事大吉。
                    hit_status = str(hit.get("status") or "?")
                    row.status = ("后台已有同名模型（在另一个 SBC 类目，当前"
                                  + ("在售" if hit_status == "1" else f"状态={hit_status}（未在售）")
                                  + "），复用不新建")
                row.model_id = int(hit.get("id") or 0) or None
                row.include = False
                plan.duplicates.append(row)
                continue
            if is_sbc and listing_key in planned_titles:
                row.status = "本轮已有同名 SBC 排队上架，跳过"
                row.include = False
                row.model_id = None
                plan.duplicates.append(row)
                continue
            if is_sbc and row.selected:
                planned_titles.add(listing_key)
            row.status = "准备新增"
            plan.ready.append(row)
        return plan

    # ---------------- 图标 ----------------
    def find_local_icon(self, row: SbcRow) -> Optional[Path]:
        """按稳定的文件名主干在 cache/icons 里找这张图（不管它是下载的还是用户传的）。"""

        stem = icon_stem(row)
        for ext in JPEG_EXT:
            candidate = self.icon_dir / f"{stem}{ext}"
            if candidate.is_file() and candidate.stat().st_size > 0:
                return candidate
        return None

    def _publish_icon(self, raw: Path, stem: str) -> Path:
        """把原始图修复成成品图并返回成品路径。

        这里是「原始图 → 成品图」的**唯一漏斗**：采集下载、现场补修复、
        「一键修复图片」全部经过它，所以修复口径只有一处、不会漂。

        ⚠️ 这里**不管水印**。给商品图加水印是 ⑤ 按区改价里的事，
           而且加的是**已经挂在后台的那张图**（抓下来 → 加印 → 写回产品模型），
           跟这条"本地待上架的图"完全不是一条路 —— 见 webapp.do_watermark_models。

        修复失败不该让整批上架停摆 —— 退回直接用原图，同时把原因说清楚。
        """

        product = self.icon_dir / f"{stem}.png"
        try:
            if self.auto_fix:
                fix_icon(raw, product, target=self.target_edge)
            elif raw.resolve() != product.resolve():
                shutil.copyfile(raw, product)
        except Exception as exc:  # Pillow 打不开 / 坏图 等等
            self.log(f"  图标修复失败，改用原图（{raw.name}）：{exc}")
            try:
                shutil.copyfile(raw, product)
            except OSError:
                return raw
        return product

    def _publish_from_raw(self, row: SbcRow) -> Optional[Path]:
        """有原始图但没有成品图时，现场补一次修复。"""

        stem = icon_stem(row)
        for ext in JPEG_EXT:
            raw = self.raw_dir / f"{stem}{ext}"
            if raw.is_file() and raw.stat().st_size > 0:
                return self._publish_icon(raw, stem)
        return None

    def attach_local_icons(self, rows: Iterable[SbcRow]) -> int:
        """把本地已有的图片挂回行上。返回命中条数。

        用在"重新载入导入表"之后：表里只存图标地址，本地图要靠文件名主干找回。
        """

        found = 0
        for row in rows:
            if row.icon_path and row.icon_path.is_file():
                continue
            hit = self.find_local_icon(row) or self._publish_from_raw(row)
            if hit:
                row.icon_path = hit
                found += 1
        return found

    def fix_all_icons(self, *, overwrite: bool = False) -> dict[str, Path]:
        """把 ``icons_raw`` 里的原始图全部重做一遍（裁边 → 放大 → 锐化）。

        「一键修复图片」走这里。可以放心连点 —— 源图永远是 ``icons_raw`` 里的
        **原始图**，不会在已修过的成品图上再叠一次，所以天然幂等。

        ⚠️ 这里**不碰水印**。水印的入口在 ⑤ 按区改价（``webapp.do_watermark_models``）：
        它处理的是**已经挂在后台的在架商品图**（抓下来 → 加印 → 写回产品模型），
        和这条"本地待上架图"的漏斗完全是两码事。2026-10-10 之前这里有过一个
        ``watermark`` 开关，随 ④ 的入口一起撤掉了 —— 别再拿它当水印的入口。
        """

        self.raw_dir.mkdir(parents=True, exist_ok=True)
        done: dict[str, Path] = {}
        for src in sorted(self.raw_dir.iterdir()):
            if not src.is_file() or src.suffix.lower() not in SUPPORTED_EXT:
                continue
            dst = self.icon_dir / f"{src.stem}.png"
            if not overwrite and dst.is_file() and dst.stat().st_mtime >= src.stat().st_mtime:
                done[src.stem] = dst
                self.log(f"  {src.name}：已处理过，跳过")
                continue
            try:
                done[src.stem] = self._publish_icon(src, src.stem)
            except Exception as exc:  # noqa: BLE001 —— 一张坏图不该中断整批
                self.log(f"  {src.name}：处理失败（{exc}）")
        return done

    def download_icons(self, rows: Sequence[SbcRow], *, overwrite: bool = False) -> None:
        for row in rows:
            # ① 用户在界面上自己传过图 —— 原样保留，不下载也不覆盖
            if row.icon_path and row.icon_path.is_file() and not overwrite:
                continue
            # ② 本地已有缓存（下载过的或传过的）
            cached = self.find_local_icon(row)
            if cached and not overwrite:
                row.icon_path = cached
                continue
            if not row.icon_url:
                continue

            suffix = ".png"
            path_part = row.icon_url.split("?")[0]
            for ext in JPEG_EXT:
                if path_part.lower().endswith(ext):
                    suffix = ext
                    break
            stem = icon_stem(row)
            raw = self.raw_dir / f"{stem}{suffix}"
            try:
                http_download(row.icon_url, raw)
            except Exception as exc:  # 网络问题不应中断整批
                row.icon_path = None
                # 404 大多不是"地址采错"，而是**图源还没出图**（刚上架的 SBC 常见：
                # futgenie 的卡面图要过一阵才生成；2026-10-17 Johan Manzambi 实测）。
                # 地址不会变 ⇒ 下一轮会自动重试成功，所以这里要把话说明白。
                hint = ""
                if "404" in str(exc):
                    hint = (" —— 图源那边暂时还没有这张图（404）。地址没采错，"
                            "多半是刚上架的 SBC 卡面图还没生成；"
                            "地址不会变，**下一轮采集/上架会自动重试成功**"
                            "（想立刻上架可以在 ③ 里先手工换一张图）。")
                self.log(f"  图标下载失败（{row.title}）：{exc}{hint}")
                continue
            row.icon_path = self._publish_icon(raw, stem)
            self.log(f"  图标已就绪：{row.icon_path.name}")

    # ---------------- 写入 ----------------
    def create_models(self, rows: Sequence[SbcRow], *, dry_run: bool = True) -> None:
        for row in rows:
            if row.model_id:
                continue
            if dry_run:
                row.status = f"预览：将新增模型（单价 ${row.price_usd}）"
                continue
            if row.icon_path is None or not row.icon_path.is_file():
                row.icon_path = self.find_local_icon(row)
            if row.icon_path is None:
                row.status = "跳过：图标未就绪（下一轮会自动重试）"
                self.log(f"[{row.title}] 图标未就绪，跳过 —— 这一行**没有上架**；"
                         f"等图源出图后（或在 ③ 里手工换一张图）再跑一次即可。")
                continue
            try:
                info = self.client.upload_image(row.icon_path)
                row.icon_attachment_id = int(info.get("id")) if info.get("id") is not None else None
                if not row.icon_attachment_id:
                    raise AdminError("上传返回中没有附件 id")
                payload = build_add_payload(
                    row, gid=self.gid, cid=self.cid, top_cid=self.top_cid,
                    price=Decimal(row.price_usd or 0),
                    icon_id=row.icon_attachment_id,
                    icon_url=str(info.get("url") or info.get("full_url") or row.icon_url),
                )
                self.client.add_model(payload)
            except Exception as exc:
                row.status = f"新增失败：{exc}"
                self.log(f"[{row.title}] 新增失败：{exc}")
                self._save_journal(rows)
                raise
            # Look up the exact title submitted to the backend.
            model_id = self._lookup_model_id(payload["title"])
            if not model_id:
                row.status = "新增已提交但回读不到模型 ID，请人工核对"
                self.log(f"[{row.title}] 回读不到模型 ID，停止后续写入")
                self._save_journal(rows)
                raise AdminError(f"模型 {row.title} 回读失败，为避免重复提交已停止")
            row.model_id = model_id
            row.status = f"已新增（模型 ID {model_id}）"
            self.log(f"[{row.title}] 已新增模型 ID {model_id}")
            self._save_journal(rows)

    def _lookup_model_id(self, title: str) -> Optional[int]:
        best: Optional[int] = None
        page = self.client.list_models(gid=self.gid, cid=self.cid, page=1, limit=200, title_like=title)
        for row in page.rows:
            if str(row.get("title") or "").strip() != title:
                continue
            try:
                candidate = int(row.get("id"))
            except (TypeError, ValueError):
                continue
            if best is None or candidate > best:
                best = candidate
        return best

    def shelf_models(
        self,
        model_ids: Sequence[int],
        *,
        num: int = 1,
        stock: int = 0,
        duration: int = 0,
        open_watermark: int = 0,
        dry_run: bool = True,
    ) -> Mapping:
        ids = [int(i) for i in model_ids if i]
        if not ids:
            return {}
        page_data = self.client.list_models(gid=self.gid, cid=self.cid, page=1, limit=1)
        sites = list(page_data.all_site_ids)
        areas = list(page_data.all_aids)
        if not sites or not areas:
            raise AdminError("后台没有返回可上架的站点/服务区，已停止（未做任何写入）")
        if dry_run:
            self.log(f"预览：将对 {len(ids)} 个模型执行上架，站点 {sites}，服务区 {areas}")
            return {"dry_run": True, "model_ids": ids, "site_ids": sites, "aids": areas}
        result = self.client.shelves(
            model_ids=ids, site_ids=sites, aids=areas,
            num=num, stock=stock, duration=duration, open_watermark=open_watermark,
        )
        return dict(result)

    # ---------------- 日志 ----------------
    def _save_journal(self, rows: Sequence[SbcRow]) -> None:
        payload = {
            "updated": datetime.now().isoformat(timespec="seconds"),
            "cid": self.cid,
            "items": [
                {
                    "title": r.title,
                    "sbc_id": r.sbc_id,
                    "status": r.status,
                    "model_id": r.model_id,
                    "icon_id": r.icon_attachment_id,
                }
                for r in rows
            ],
        }
        try:
            self.journal_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
