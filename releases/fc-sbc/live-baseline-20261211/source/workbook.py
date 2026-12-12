"""SBC 导入表的读写与校验。

表格沿用《MLB新卡自动上架_AI复用说明_v2.md》里那套 16 列商品模板表头
（游戏 / 服务区 / 产品分类 / 产品名称 / 图标地址 / 单价 / 折扣 / 最小购买量 /
收货价格(¥) / 是否推荐 / 是否热门 / 是否启用 / 产品摘要 / 产品描述 / 扩展属性 /
分类ID（勿改）），后面追加 6 列仅供参考/去重的 SBC 参考字段，不会被工具写进后台。
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill

# 计价口径由 pricing 统一维护：
#   单价 = (游戏内所需金币 × 每金币价格 + 0.24) × 加成
# 「每金币价格」来自 MMOEXP 的 FC27 Coins 页（见 pricing.py）。
from pricing import BASE_FEE, DEFAULT_MARKUP, PRICE_FLOOR  # noqa: F401

GAME_LABEL = "FC 27"
CATEGORY_LABEL = "SBC"

BASE_HEADERS = [
    "游戏", "服务区", "产品分类", "产品名称", "图标地址", "单价", "折扣", "最小购买量",
    "收货价格(¥)", "是否推荐", "是否热门", "是否启用", "产品摘要", "产品描述", "扩展属性",
    "分类ID（勿改）",
]
REF_HEADERS = ["SBC ID", "金币价格", "平台", "到期", "FUTBIN 链接", "备注", "PC 金币价格"]
HEADERS = BASE_HEADERS + REF_HEADERS

# 判定目标工作表时至少要能认出的表头
KEY_HEADERS = ("产品名称", "图标地址", "单价")

SHEET_NAME = "SBC"
# 类目：实测 9625 是「SBC」父节点，后端新增时会报“必须为最后一级类目！”
# 真正可新增的叶子是 9971（SBC > Upgrades），已有 SBC 产品也都在 9971。
DEFAULT_CID = 9971
CID_SBC_PARENT = 9625       # 父节点，仅用于列表查询
CID_PACKS = 9629            # ⚠️ 2026-10-13 起不再是叶子（底下挂了 10255）；仅历史行还在用
CID_SBC_PLAYERS = 10203     # SBC > SBC Players（叶子）—— 采集链接带 players 的归这里
CID_SBC_ICONS = 10931       # SBC > Icons
CID_PACKS_LEAF = 10255      # Packs > In-Game Packs（叶子）—— FUTGenie 采的 packs 新增归这里
# 这些类目的行**上架计价不收手续费**（Packs 口径；与 ⑤ 改价面板 FEE_KINDS 对齐）
PACKS_PRICE_CIDS = frozenset({CID_PACKS, CID_PACKS_LEAF})


def pack_coin_title(coins: Optional[int]) -> str:
    """FUTGenie 包金币面值，如 250000 → 250k；无有效金币数时不生成。"""
    if coins is None:
        return ""
    try:
        value = Decimal(str(coins))
    except Exception:
        return ""
    if not value.is_finite() or value <= 0 or value != value.to_integral_value():
        return ""
    if value < 1000:
        return str(int(value))
    text = format(value / Decimal(1000), "f")
    return (text.rstrip("0").rstrip(".") if "." in text else text) + "k"

# 非 Players 的 SBC **标题后缀**（2026-10-15 用户口径）：
# 上架时除 Players（cid 10203）外，标题后面加 "(Non-repeatable)" ——
# 后台现有的非可重复 SBC 就是这么命名的（如 "Marquee Matchups(Non-repeatable)"）。
NON_REPEATABLE_SUFFIX = "(Non-repeatable)"


def effective_title(row: "SbcRow") -> str:
    """上架时真正发给后台的标题。

    * **SBC 里除 Players 类目（cid 10203）外** → 加 ``(Non-repeatable)`` 后缀；
    * Players 的 SBC、Packs、手工行（无 sbc_id）→ 原样。

    ⚠️ 去重（plan）、自动下架的保护名单都必须用这个「生效标题」，
    否则后台里的 ``X(Non-repeatable)`` 与表里的 ``X`` 会被当成两个东西 ——
    上架会重复建同名模型、下架会把刚建的自己点灭。
    """
    title = (row.title or "").strip()
    if not title:
        return title
    if row.sbc_id and int(row.cid or 0) == DEFAULT_CID:   # 9971 = SBC 非 Players 那一桶
        return title + NON_REPEATABLE_SUFFIX
    return title
DEFAULT_DISCOUNT = 100
DEFAULT_MIN_QTY = 1


class WorkbookError(ValueError):
    """导入表结构或内容不合法。"""


@dataclass
class SbcRow:
    """一行待上架的 SBC。"""

    title: str                                  # 产品名称（后台模型标题）
    icon_url: str = ""                          # 图标地址（futbin 图片链接）
    price_usd: Optional[Decimal] = None         # 单价 USD（留空则按金币价换算）
    summary: str = ""                           # 产品摘要
    description: str = ""                       # 产品描述
    extend: str = ""                            # 扩展属性
    cid: int = DEFAULT_CID
    game: str = GAME_LABEL
    service_area: str = ""
    discount: int = DEFAULT_DISCOUNT
    min_qty: int = DEFAULT_MIN_QTY
    receiving_price: Any = None
    is_rec: str = "0"
    is_hot: str = "0"
    enabled: int = 1

    sbc_id: str = ""
    coins: Optional[int] = None
    platform: str = ""
    expires: str = ""
    futbin_url: str = ""
    remark: str = ""
    coins_pc: Optional[int] = None

    include: bool = True
    status: str = "待处理"
    icon_path: Optional[Path] = None            # 本地已缓存的图片
    icon_attachment_id: Optional[int] = None
    model_id: Optional[int] = None
    raw_row: Optional[int] = None

    # ---- 界面/会话态（不写进导入表）----
    # selected：界面里那条勾选框。plan() 每轮都会重写 include，所以勾选态必须单独存，
    # 否则「预览」一次就把用户的勾选覆盖掉了。
    selected: bool = True
    # explicit_price：导入表里**明确写死**的单价。plan() 会把 price_usd 覆盖成算出来的
    # 值，保存回表时要用这个还原来路，避免把浮动价冻死在表里。
    explicit_price: Optional[Decimal] = None

    # ---- 派生 ----
    def effective_price(
        self,
        per_coin: Decimal,
        markup: Decimal = DEFAULT_MARKUP,
        base_fee: Decimal = BASE_FEE,
        *, pc: bool = False,
    ) -> Optional[Decimal]:
        """优先使用表内单价；否则按 (金币 × 每金币价格 + 0.24) × 加成 计算。

        ``per_coin`` 是「每 1 枚金币的美元价」，来自 pricing.fetch_coin_prices()。
        例如 MMOEXP 每 1K 报价 0.12949 → per_coin = 0.00012949。

        ⚠️ **Packs 不收手续费**（与 ⑤ 改价面板的 FEE_KINDS 同一口径，用户定的）：
        cid 落在 Packs 类目（10255 In-Game Packs 叶子；9629 是它改名前的老位置）
        的行，手续费恒按 0 算 —— ``(金币 × 每金币价) × 加成``。
        判据用 cid 而不是内存标记，因为 cid 写在表里、reload 之后还在。
        """

        if self.price_usd is not None:
            return Decimal(self.price_usd).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        coins = self.coins_pc if pc and self.cid not in PACKS_PRICE_CIDS else self.coins
        if coins is None or (pc and self.cid not in PACKS_PRICE_CIDS and coins <= 0):
            return None
        fee = Decimal("0") if self.cid in PACKS_PRICE_CIDS else Decimal(str(base_fee))
        value = (
            Decimal(str(coins)) * Decimal(str(per_coin)) + fee
        ) * Decimal(str(markup))
        value = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if value < PRICE_FLOOR:
            return PRICE_FLOOR
        return value


# --------------------------------------------------------------------------- #
# 读取
# --------------------------------------------------------------------------- #

def _as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _as_decimal(value: Any) -> Optional[Decimal]:
    text = _as_text(value).replace(",", "").replace("$", "").replace("USD", "").strip()
    if not text:
        return None
    try:
        return Decimal(text)
    except Exception:
        return None


def _as_int(value: Any) -> Optional[int]:
    text = _as_text(value).replace(",", "")
    if not text:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        return int(float(match.group(0)))
    except ValueError:
        return None


def _to_coins(value: Any) -> Optional[int]:
    """把 futbin 的 '2K' / '2.05K' / '12,500' 之类文本转成金币数。"""

    text = _as_text(value).upper().replace(",", "")
    if not text or text in {"-", "--"}:
        return None
    match = re.search(r"(\d+(?:\.\d+)?)\s*([KM])?", text)
    if not match:
        return None
    number = float(match.group(1))
    unit = match.group(2)
    if unit == "K":
        number *= 1_000
    elif unit == "M":
        number *= 1_000_000
    return int(round(number))


def read_rows(path: str | Path) -> list[SbcRow]:
    """读取导入表；自动在所有工作表中寻找符合表头的那一张。"""

    source = Path(path)
    if not source.is_file():
        raise WorkbookError(f"文件不存在：{source}")
    if source.suffix.lower() not in {".xlsx", ".xlsm"}:
        raise WorkbookError("导入表必须是 .xlsx 或 .xlsm")

    workbook = load_workbook(source, read_only=True, data_only=True)
    try:
        sheet = None
        for candidate in workbook.worksheets:
            header = [_as_text(candidate.cell(1, c).value) for c in range(1, len(HEADERS) + 1)]
            if all(key in header for key in KEY_HEADERS):
                sheet = candidate
                break
        if sheet is None:
            raise WorkbookError(
                "未找到目标工作表：第 1 行必须包含表头 " + "、".join(KEY_HEADERS)
            )

        header = [_as_text(sheet.cell(1, c).value) for c in range(1, len(HEADERS) + 1)]
        index = {name: i for i, name in enumerate(header) if name}

        def cell(row: int, name: str) -> Any:
            position = index.get(name)
            if position is None:
                return None
            return sheet.cell(row, position + 1).value

        rows: list[SbcRow] = []
        for row_number in range(2, sheet.max_row + 1):
            title = _as_text(cell(row_number, "产品名称"))
            if not title:
                continue
            price_in_file = _as_decimal(cell(row_number, "单价"))
            row = SbcRow(
                title=title,
                icon_url=_as_text(cell(row_number, "图标地址")),
                price_usd=price_in_file,
                explicit_price=price_in_file,
                summary=_as_text(cell(row_number, "产品摘要")),
                description=_as_text(cell(row_number, "产品描述")),
                extend=_as_text(cell(row_number, "扩展属性")),
                cid=_as_int(cell(row_number, "分类ID（勿改）")) or DEFAULT_CID,
                game=_as_text(cell(row_number, "游戏")) or GAME_LABEL,
                service_area=_as_text(cell(row_number, "服务区")),
                discount=_as_int(cell(row_number, "折扣")) or DEFAULT_DISCOUNT,
                min_qty=_as_int(cell(row_number, "最小购买量")) or DEFAULT_MIN_QTY,
                receiving_price=cell(row_number, "收货价格(¥)"),
                is_rec=_as_text(cell(row_number, "是否推荐")) or "0",
                is_hot=_as_text(cell(row_number, "是否热门")) or "0",
                enabled=_as_int(cell(row_number, "是否启用")) if _as_int(cell(row_number, "是否启用")) is not None else 1,
                sbc_id=_as_text(cell(row_number, "SBC ID")),
                coins=_to_coins(cell(row_number, "金币价格")),
                platform=_as_text(cell(row_number, "平台")),
                expires=_as_text(cell(row_number, "到期")),
                futbin_url=_as_text(cell(row_number, "FUTBIN 链接")),
                remark=_as_text(cell(row_number, "备注")),
                coins_pc=_to_coins(cell(row_number, "PC 金币价格")),
                raw_row=row_number,
            )
            rows.append(row)
        return rows
    finally:
        workbook.close()


# --------------------------------------------------------------------------- #
# 写入
# --------------------------------------------------------------------------- #

_HEADER_FILL = PatternFill("solid", fgColor="243B53")
_HEADER_FONT = Font(color="FFFFFF", bold=True)
_WARN_FILL = PatternFill("solid", fgColor="FFF4CE")


def _row_values(row: SbcRow, price: Optional[Decimal]) -> list:
    """一行 SbcRow -> 导入表的一行单元格（列序必须与 HEADERS 一致）。"""

    return [
        row.game, row.service_area, CATEGORY_LABEL, row.title, row.icon_url,
        float(price) if price is not None else None,
        row.discount, row.min_qty, row.receiving_price, row.is_rec, row.is_hot,
        row.enabled, row.summary, row.description, row.extend, row.cid,
        row.sbc_id, row.coins, row.platform, row.expires, row.futbin_url, row.remark, row.coins_pc,
    ]


_COLUMN_WIDTHS = [10, 10, 10, 34, 60, 10, 8, 12, 14, 10, 10, 10, 40, 50, 26, 14, 12, 12, 12, 25, 52, 24, 16]


def write_template(
    path: str | Path,
    rows: Sequence[SbcRow],
    *,
    sheet_title: str = SHEET_NAME,
    price_of: Optional[Callable[[SbcRow], Optional[Decimal]]] = None,
) -> Path:
    """生成全新的 SBC 导入表。

    ``price_of`` 决定「单价」列取哪个值：默认取 ``row.price_usd``（抓取时的约定），
    界面保存时传 ``lambda r: r.explicit_price``，把 plan() 算出来的浮动价还原掉。
    """

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    get_price = price_of or (lambda r: r.price_usd)

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = sheet_title

    sheet.append(HEADERS)
    for column in range(1, len(HEADERS) + 1):
        cell = sheet.cell(1, column)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for row in rows:
        sheet.append(_row_values(row, get_price(row)))

    for i, width in enumerate(_COLUMN_WIDTHS, start=1):
        sheet.column_dimensions[sheet.cell(1, i).column_letter].width = width
    sheet.freeze_panes = "A2"
    workbook.save(target)
    workbook.close()
    return target


def save_rows(path: str | Path, rows: Sequence[SbcRow], *, backup: bool = True) -> tuple[Path, Optional[Path]]:
    """把当前列表（含界面上的改标题/改图/删行）写回导入表，返回 (路径, 备份路径)。

    覆盖前先复制一份带时间戳的备份，避免误删/误改无法回退。
    """

    target = Path(path)
    backup_path: Optional[Path] = None
    if backup and target.is_file():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_path = target.with_name(f"{target.stem}.{stamp}.bak{target.suffix}")
        try:
            shutil.copy2(target, backup_path)
        except OSError:
            backup_path = None

    write_template(target, rows, price_of=lambda r: r.explicit_price)
    return target, backup_path


def sbc_set_id(row: SbcRow) -> Optional[str]:
    """取显式 set_id，兼容旧表的扩展属性和采集编号。"""
    pairs = {}
    for part in str(row.extend or "").replace("，", ",").split(","):
        key, _, value = part.partition("=")
        pairs[key.strip()] = value.strip()
    for key in ("set_id", "sbc_id"):
        value = pairs.get(key, "")
        if value.isascii() and value.isdigit():
            return value
    sid = str(row.sbc_id or "")
    if sid.startswith("gg") and sid[2:].isascii() and sid[2:].isdigit():
        return sid[2:]
    return None


def append_rows(path: str | Path, rows: Sequence[SbcRow]) -> tuple[Path, int, int]:
    """把新行追加到已有导入表，SBC 采集行按期次去重。"""

    target = Path(path)
    if not target.is_file():
        write_template(target, rows)
        return target, len(rows), 0

    workbook = load_workbook(target)
    sheet = workbook.active
    for candidate in workbook.worksheets:
        header = [_as_text(candidate.cell(1, c).value) for c in range(1, len(HEADERS) + 1)]
        if all(key in header for key in KEY_HEADERS):
            sheet = candidate
            break

    existing = {
        _as_text(sheet.cell(r, 4).value)
        for r in range(2, sheet.max_row + 1)
        if _as_text(sheet.cell(r, 4).value)
    }
    headers = {cell.value: cell.column for cell in sheet[1] if cell.value}
    id_column = headers.get("SBC ID")
    existing_ids = {
        _as_text(sheet.cell(r, id_column).value)
        for r in range(2, sheet.max_row + 1)
    } if id_column else set()
    pc_column = headers.get("PC 金币价格")
    if not pc_column and any(row.coins_pc is not None for row in rows):
        pc_column = len(HEADERS)
        sheet.cell(1, pc_column, "PC 金币价格")
    added = skipped = 0
    for row in rows:
        is_sbc = str(row.sbc_id or "").startswith("gg")
        duplicate = row.sbc_id in existing_ids if is_sbc else row.title in existing
        if duplicate:
            skipped += 1
            continue
        sheet.append(_row_values(row, row.price_usd)[:-1])
        if pc_column and row.coins_pc is not None:
            sheet.cell(sheet.max_row, pc_column, row.coins_pc)
        for column in range(1, len(HEADERS) + 1):
            sheet.cell(sheet.max_row, column).alignment = Alignment(vertical="center", wrap_text=column in (13, 14))
        existing.add(row.title)
        existing_ids.add(row.sbc_id)
        added += 1
    workbook.save(target)
    workbook.close()
    return target, added, skipped


# --------------------------------------------------------------------------- #
# 本地已导出记录（用于"只导出新上架 SBC"）
# --------------------------------------------------------------------------- #

class History:
    """记录已导出过的 SBC，实现增量抓取。"""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.items: dict[str, dict] = {}
        if self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("items"), dict):
                    self.items = data["items"]
            except (OSError, json.JSONDecodeError):
                self.items = {}

    def seen(self, sbc_id: str) -> bool:
        return str(sbc_id) in self.items

    def mark(self, sbc_id: str, title: str, extra: Optional[dict] = None) -> None:
        entry = {"title": title, "at": datetime.now().isoformat(timespec="seconds")}
        if extra:
            entry.update(extra)
        self.items[str(sbc_id)] = entry

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"updated": datetime.now().isoformat(timespec="seconds"), "items": self.items}
        self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
