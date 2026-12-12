"""FC27 按区改价：读后台各区服现价 → 按金币价重算 → 写回。

## 业务口径

用户在界面上明确的两条口径：

1. **改价公式**：``单价 = (金币 × 每金币价) × 加成``
   （注意：与 SBC 采集工具有意**不同** —— 采集工具那条多一个 ``+0.24`` 固定手续费，
     本工具按用户最新给定口径计算，不加该常数。公式在 ``compute_target`` 里，
     想改口径只动这里。）

2. **改的是「每个价格」不是「单价」**（后台页面原文）：
   ``前台售价 = 每个价格 × 档位数量 × 折扣 ÷ 100``
   所以写入字段是 ``price``。

## 两个控制器，别搞混

| 用途 | 控制器 | 端 |
|---|---|---|
| 模型（SBC / Packs 的定义） | ``goods.GoodsMould`` | ``/admin/goods.GoodsMould/`` |
| 在售商品（每行 = 模型×站点×区服） | ``goods.Goods`` | ``/admin/goods.Goods/`` |

**按区改价走的是后者**（``goods.Goods/singleEdit``）。
证据：``refs/.../products-index-262ab941.js`` 里改价按钮的实现
``function p(a,o){ let s={[a]:o, id:t.getSelectionIds()}; POST W+"singleEdit" }``。

## 「提取显示后台不同区 fc27coins 价格」

后台在售行的 ``price`` 是「每份价格」，而每份的档位数量在 ``num`` 字段。
反推每金币价：``每金币价 = price / num / 金币数``
—— 这样就把后台现价还原成"每金币多少钱"，与 MMOEXP 的报价在同一量纲上，
可以直接对比、也可以作为改价基准。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from workbook import CID_SBC_ICONS

# 游戏区服（后台 all_aids 口径，与 pricing.py 一致）
AREA_AIDS: dict[int, str] = {
    21587: "PlayStation 5",
    21585: "Xbox Series X|S",
    21589: "PC Platform",
}
# 后台「站点」里用于比价/展示的默认真实站点
DEFAULT_SITE_ID = 266          # www.mmoexp.com

# 「0 ALL」模板站点。
# 后台在售表是**按站点铺开**的：一个模型 × 18 个站点 × 3 个区服 = 54 行，
# 同一产品的行只差 site_id，看起来像"大量重复"。
# 实际改价看的是 site_id=0 那 3 行（每个游戏区一行），与后台页面
# 「所属站点 = 0 ALL」的筛选一致。
SITE_ALL = 0

# 本次只处理这两个**父类目**（用户指定）
#   9625 = SBC（父节点；后端查询会带上子孙，所以叶子类目也会被包含）
#   9629 = Packs（父节点。⚠️ 2026-10-13 之前它自己就是叶子，所以老代码到处写死
#                  "9629 = Packs"；现在它底下挂了 10255，见下面的 PACKS_LEAF_CIDS）
# 用 cid 判定"这是 SBC 还是 Packs"，比此前按标题里有没有 pack 字样可靠得多。
CID_SBC = 9625
CID_PACKS = 9629
TARGET_CIDS: tuple[int, ...] = (CID_SBC, CID_PACKS)

CID_LABELS: dict[int, str] = {
    CID_SBC: "SBC",
    CID_PACKS: "Packs",
}

# SBC(9625) 底下的**叶子**类目。⚠️ 叶子**会变**，所以别只写一个：
#   2026-09-24 实测 9625 下只有 9971（Upgrade），工具就写死了这一个；
#   2026-10-06 再测，后台已经在 9625 下挂了**两个**叶子：
#       9971  Upgrade      （老的）
#       10203 SBC Players  （新的）
#   而列表返回的每一行带的是**叶子的 cid**，于是 10203 那 18 行（6 个产品 × 3 区服）
#   在 webapp._goods_audit 的收口里被静默丢掉 —— 用户看到的就是「后台有、工具里没有」。
#   现在的口径：**收口用 SBC_CIDS（父 + 所有已知叶子），叶子清单还会现问一次后台**
#   （webapp._sbc_leaf_cids_online），所以后台再加叶子也不会漏。
CID_SBC_LEAF_UPGRADE = 9971      # SBC > Upgrade     ← 新增模型/导入表用的就是它
CID_SBC_LEAF_PLAYERS = 10203     # SBC > SBC Players ← 只用于「拉取/改价」，不要拿它新增模型
SBC_LEAF_CIDS: tuple[int, ...] = (CID_SBC_LEAF_UPGRADE, CID_SBC_LEAF_PLAYERS, CID_SBC_ICONS)

# 兼容旧名：**新增模型 / 导入表**的叶子类目就是 9971。
# ⚠️ 别因为「SBC 的产品现在也有在 10203 的」就把它改成 10203 ——
#    那两件事口径不同：新增走 9971（历史一致），拉取/改价两个叶子都算 SBC。
CID_SBC_LEAF = CID_SBC_LEAF_UPGRADE

# 「算 SBC」的全部 cid：父类目 + 所有已知叶子。kind 判定 / 手续费判定都看它。
SBC_CIDS: frozenset[int] = frozenset({CID_SBC, *SBC_LEAF_CIDS})

# Packs(9629) 底下的**叶子**类目。⚠️ **同一个坑第二次踩**（第一次是 SBC 的 10203）：
#   2026-09-24 实测「9629 本身就是叶子」，于是工具把 "9629 = Packs" 写得到处都是；
#   2026-10-13 用户报「packs 拉取后台各区现价加上 10255 In-Game Packs 类目」，
#   一查类目树：9629 底下挂了 **10255 In-Game Packs**，9629 自己不再是叶子。
#   ⇒ `kind=packs` 查到的那批行带的是 cid=10255，收口只认 9629，于是被静默丢掉。
#   ⚠️ **教训升级版**：「父类目==叶子」也是一种会过期的假设，不是只有"叶子清单"会变。
CID_PACKS_LEAF_INGAME = 10255     # Packs > In-Game Packs ← 拉取/改价要算 Packs
PACKS_LEAF_CIDS: tuple[int, ...] = (CID_PACKS_LEAF_INGAME,)

# 「算 Packs」的全部 cid：父类目 + 所有已知叶子。
# ⚠️ Packs 不收手续费（FEE_KINDS 只有 "SBC"），所以这里漏掉一个叶子的后果**不是**
#    少收手续费，而是它被当成"类目未知"（kind=''）—— 界面显示空、日志报不出来、
#    将来任何按 kind 分叉的口径都会静默走错分支。
PACKS_CIDS: frozenset[int] = frozenset({CID_PACKS, *PACKS_LEAF_CIDS})

# ⚠️ **CID_PACKS(9629) 现在不再是叶子**，但「新增模型」那条路**暂时仍传 9629**
#    （workbook.CID_PACKS / fetch_sbc.PACKS_CID）。改不改那是另一件事，见 README
#    的待确认项 —— 别在"拉取收口"这个改动里顺手把它改掉。

# 类目显示名（**只给界面看**）。任何"是不是 SBC / 收不收手续费"的判断都别用它，
# 一律走 kind_of_cid()：这里给的是给人看的名字，改它不该改到定价。
CID_NAMES: dict[int, str] = {
    CID_SBC: "SBC",
    CID_SBC_LEAF_UPGRADE: "SBC · Upgrade",
    CID_SBC_LEAF_PLAYERS: "SBC · SBC Players",
    CID_SBC_ICONS: "SBC · Icons",
    CID_PACKS: "Packs",
    CID_PACKS_LEAF_INGAME: "Packs · In-Game Packs",
}

# 每份固定手续费。**只有 SBC 收**（口径：SBC 是 `(金币×每金币价 + 手续费) × 加成`，
# Packs 是 `(金币×每金币价) × 加成`，不收手续费）。
DEFAULT_FEE = Decimal("0.24")
FEE_KINDS: tuple[str, ...] = ("SBC",)

# 加成的默认值（全局那一层的兜底）。与 DEFAULT_FEE 一个道理：
# 它是"什么都没设"时的兜底，不是某个产品的定价。
DEFAULT_MARKUP = Decimal("1.1")


def fee_applies(kind: str) -> bool:
    """该类目是否收固定手续费。"""

    return kind in FEE_KINDS


def kind_of_cid(cid: Optional[int]) -> str:
    """由 cid 判断商品归属，返回 'SBC' / 'Packs' / ''。

    **注意这不是显示名**：SBC 父类目和它底下的每个叶子（9971 / 10203）都返回 'SBC'；
    Packs 父类目和它的叶子（2026-10-13 起有 10255 In-Game Packs）都返回 'Packs'。
    手续费、计价公式都是按这个值分叉的（`fee_applies(kind)`），所以叶子有事没事
    都不能在这里返回新字符串 —— 一旦返回了 "SBC Players" / "In-Game Packs" 这种，
    手续费会**静默变成 0**。给人看的名字请用 `cid_label()`。
    """

    if cid is None:
        return ""
    try:
        value = int(cid)
    except (TypeError, ValueError):
        return ""
    if value in SBC_CIDS:
        return "SBC"
    if value in PACKS_CIDS:
        return "Packs"
    return CID_LABELS.get(value, "")


def cid_label(cid: Optional[int]) -> str:
    """类目显示名，例如 ``SBC · SBC Players``。**只给界面看，不参与任何判断。**"""

    if cid is None:
        return ""
    try:
        return CID_NAMES.get(int(cid), "")
    except (TypeError, ValueError):
        return ""


def split_live(rows: Sequence) -> tuple[list, list]:
    """按「状态是否亮」把行分成 (亮的, 灭的)。

    用户要求**灭的行不显示**，所以列表只保留前者；
    后者仅用于日志里报告"隐藏了几条、是哪些产品"，方便核对。
    """

    live = [r for r in rows if r.live]
    dead = [r for r in rows if not r.live]
    return live, dead


def summarize_titles(rows: Sequence, limit: int = 6) -> str:
    """把若干行涉及的产品名去重后拼成一句，用于日志。"""

    names = sorted({str(getattr(r, "title", "") or "") for r in rows if getattr(r, "title", "")})
    if not names:
        return ""
    head = "、".join(names[:limit])
    return head + (f" 等 {len(names)} 个" if len(names) > limit else "")


# 状态字段：这两个开关都亮的行才允许改价（用户要求）
#   1 = 亮 / 开，0 = 灭 / 关
def is_row_live(row: Mapping[str, Any]) -> bool:
    """该行是否为「亮的」（可改价）。

    后台列表里有两个开关：``status``（上架状态）与 ``is_put``（已上架）。
    用户要求 **状态亮的才改**。这里把两个口径都收进来：只要有一处明确是 0/关，
    就判定为不可改，避免误改下架商品。
    """

    for key in ("status", "is_put"):
        if key in row:
            raw = row.get(key)
            if raw is None:
                continue
            try:
                if int(raw) != 1:
                    return False
            except (TypeError, ValueError):
                if str(raw).strip().lower() not in {"1", "true", "on"}:
                    return False
    return True


def _dec(value: Any) -> Optional[Decimal]:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except Exception:  # noqa: BLE001
        return None


def compute_target(
    coins: Optional[int],
    per_coin: Decimal,
    *,
    markup: Decimal = DEFAULT_MARKUP,
    fee: Optional[Decimal] = None,
    floor: Optional[Decimal] = None,
    precision: int = 2,
) -> Optional[Decimal]:
    """``单价 = (金币 × 每金币价 + 手续费) × 加成``。

    手续费**可以是 0/None**（Packs 就不收），也可以由调用方按类目给：
    ``fee`` 是「每份固定手续费」，加在乘法之后、加成之前。

    ``markup`` 由调用方给**这一行的生效值**（逐行覆盖优先，否则全局），
    本函数不认识"全局/逐行"的分层，见 ``GoodsRow.target``。

    ⚠️ 手续费在**加成之前**加 —— 是 ``(金币×单价 + 手续费) × 加成``，
    不是 ``金币×单价×加成 + 手续费``。两者结果不同，别写反。
    """

    if coins is None or per_coin is None:
        return None
    value = Decimal(str(coins)) * Decimal(str(per_coin))
    if fee is not None:
        value += Decimal(str(fee))
    value *= Decimal(str(markup))
    quant = Decimal(1).scaleb(-int(precision))
    value = value.quantize(quant, rounding=ROUND_HALF_UP)
    if floor is not None and value < floor:
        value = Decimal(str(floor)).quantize(quant, rounding=ROUND_HALF_UP)
    return value


def implied_per_coin(
    price: Optional[Decimal],
    num: Optional[int],
    coins: Optional[int],
) -> Optional[Decimal]:
    """由后台现价反推「每金币价」。

    ``price`` 是每个价格（每份价格），``num`` 是每份档位数量，
    ``coins`` 是该商品对应的游戏内金币数。
    则 ``每金币价 = price / num / coins``。

    ``num`` 缺省按 1 处理（截图里 XSX/PS5 行的 num 就是 1）。
    """

    p = _dec(price)
    if p is None:
        return None
    n = _dec(num) if num not in (None, "") else Decimal(1)
    if n is None or n == 0:
        n = Decimal(1)
    c = _dec(coins)
    if c is None or c == 0:
        return None
    value = p / n / c
    # 每金币价通常很小（1e-4 量级），保留 8 位小数够用
    return value.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)


# --------------------------------------------------------------------------- #
# 行视图
# --------------------------------------------------------------------------- #

@dataclass
class GoodsRow:
    """一条在售商品行（模型 × 站点 × 区服）。"""

    goods_id: int
    model_id: Optional[int]
    title: str
    site_id: Optional[int]
    aid: Optional[int]
    cid: Optional[int]
    price: Optional[Decimal]        # 每个价格（写入字段）
    num: Optional[int]              # 每份数量（档位）
    discount: Optional[int]
    min_qty: Optional[int]
    status: Optional[int]
    is_put: Optional[int]
    coins: Optional[int] = None     # 由 SBC 采集结果带出 / 手工填
    # 界面上填的「加成」——价格倍数。**这是已解析好的生效值**：
    # 逐产品覆盖（如果设了，见 markup_own）否则全局 Settings.markup。
    # SBC / Packs 都乘它，没有类目分叉（与 fee 不同）。
    markup: Decimal = DEFAULT_MARKUP
    # 这个加成是不是**逐产品单独设的**（而不是沿用全局 Settings.markup）。
    #
    # 和 fee_own / rate_own 同一个用途：改「全局加成」时只该刷新那些没被单独设过的行，
    # 单独设过的行不能被顺手改掉。前端还有个会话级标记 markup_edited，两者取或。
    markup_own: bool = False
    # 改价基准「每金币价」：来自 MMOEXP（按区服）或手工填，**必须由外部给出**。
    # 千万不要用 self.per_coin 来当它 —— per_coin 是拿 coins 反推出来的，
    # 用它算 target 会让 coins 在公式里被约掉，等于「现价 × 加成」。
    rate: Optional[Decimal] = None
    # 这个 rate 是不是**用户逐产品手填**的（而不是「按 MMOEXP 带出」写进去的区服默认值）。
    # 用来决定「重新带出每金币价」时要不要覆盖这一行：
    #   手改过 -> 不许覆盖；只是区服默认值 -> 该被新行情刷新。
    # 前端还有个同名的会话级标记 rate_edited，两者取或。
    rate_own: bool = False
    # 这个逐产品值**看起来就是自动带出的**（值恰好等于某个区服的默认价）。
    #
    # 用于**诊断/提示**，不参与计算。为什么需要它：老版本的「保存」会把表格里
    # 自动带出的区服默认值一起写进 by_model / by_title，于是这些产品从此被
    # 判成「手改过」，点「带出 / 强制刷新」一律跳过 —— 用户看到的就是
    # 「PC 的价明明取回了 0.141，表格里一动不动」。
    # 光看 rate_own 分不出「真手填」和「被保存冻结的自动值」，这个字段给出线索，
    # 前端据此把弹窗措辞说清楚（"基本可以确定是自动带出后被存下来的"），
    # 让用户敢下决心点覆盖。**判据只是"相等"，所以从不用它自动改数据。**
    rate_auto: bool = False
    # 界面上填的「手续费」。**是否真的加，由类目决定**（只有 SBC 加），见 fee_applied。
    #
    # 这个值是**已解析好的生效值**：逐产品覆盖（如果设了）否则全局 Settings.fee。
    # 想区分「这行是不是被单独设过」，看 fee_own。
    fee: Optional[Decimal] = None
    # 这个手续费是不是**逐产品单独设的**（而不是沿用全局 Settings.fee）。
    #
    # 和 rate_own 同一个用途：改「全局手续费」时只该刷新那些没被单独设过的行，
    # 单独设过的行不能被顺手改掉。前端还有个会话级标记 fee_edited，两者取或。
    fee_own: bool = False
    # 强制指定的类目（'SBC' / 'Packs'）。非 None 时**盖过** cid 推导出来的类目。
    #
    # 只为一个场景存在：后台在 SBC(9625) 底下新加了个叶子类目（如 2026-10-06 的
    # 10203 SBC Players），那个 cid 不在写死的常量里。工具的叶子清单是**现问后台**的，
    # 问出来在 SBC 底下 -> 这些行就按 SBC 计价（**手续费照收**）。
    # 没有这一层的话，新叶子的行会被收进来却按"类目未知"算 —— 手续费静默变 0，
    # 少收 0.24×加成，比丢掉还糟（丢掉了至少看得见，这个是悄悄定低价）。
    kind_override: Optional[str] = None
    raw: Mapping[str, Any] = field(default_factory=dict)

    @property
    def area(self) -> str:
        return AREA_AIDS.get(self.aid or -1, f"aid={self.aid}")

    @property
    def kind(self) -> str:
        """由 cid 判定的类目：'SBC' / 'Packs' / ''。

        注意这里是**定价口径**（决定计价公式与手续费），不是显示名 ——
        SBC 父类目和它底下的所有叶子（9971 / 10203 / 以后新增的）都返回 'SBC'。
        """

        return self.kind_override or kind_of_cid(self.cid)

    @property
    def live(self) -> bool:
        return is_row_live(self.raw)

    @property
    def per_coin(self) -> Optional[Decimal]:
        """由后台现价反推的每金币价（= 现价 ÷ num ÷ 金币数）。

        ⚠️ **仅供对比展示**，例如「后台现在合多少每金币 vs MMOEXP 报多少」。
        它不是计价输入 —— 依赖 `coins`，拿它算 target 会把 coins 约掉。
        """

        return implied_per_coin(self.price, self.num, self.coins)

    @property
    def fee_applied(self) -> Decimal:
        """本行**实际**用到的固定手续费。

        SBC      -> 用这一行的手续费（逐产品覆盖值，没设过就是全局值；两者都没有才 0.24）
        Packs    -> 0（口径明确不收）
        类目未知  -> 0（不确定就不加，宁可少收也不多加）
        """

        if not fee_applies(self.kind):
            return Decimal("0")
        value = _dec(self.fee)
        return value if value is not None else DEFAULT_FEE

    @property
    def target(self) -> Optional[Decimal]:
        """按公式算出的目标价。

        SBC   : ``(金币数 × 每金币价 + 手续费) × 加成``
        Packs : ``(金币数 × 每金币价) × 加成``  —— 手续费恒为 0

        两个乘/加项都**逐行可覆盖**：``fee`` 只有 SBC 会用（``fee_applied``），
        ``markup`` 两类都用（没有类目分叉）。传进来的已是生效值，
        是不是"单独设过"看 ``*_own``，只用于界面提示，不影响这里算数。

        金币数与每金币价必须**各自独立**给到，缺一不可（这正是之前的 bug：
        拿 per_coin 当输入 → 金币数失效 / 全新状态下整列算不出来）。
        """

        if self.coins is None or self.rate is None:
            return None
        return compute_target(self.coins, self.rate, markup=self.markup,
                              fee=self.fee_applied)

    def to_dict(self) -> dict:
        return {
            "goods_id": self.goods_id,
            "model_id": self.model_id,
            "title": self.title,
            "site_id": self.site_id,
            "aid": self.aid,
            "area": self.area,
            "cid": self.cid,
            "kind": self.kind,
            # 给人看的类目名（'SBC · SBC Players' / 'SBC · Upgrade' / 'Packs' / ''）。
            # 界面上「类目」列除了 kind 还会显示它 —— 因为 kind 恒为 'SBC' 时，
            # 光看 cid 数字分不出这行是 Upgrade 还是 SBC Players。
            "cid_name": cid_label(self.cid),
            "price": str(self.price) if self.price is not None else "",
            "unit_price": str(self.raw.get("unit_price") if self.raw.get("unit_price") is not None else ""),
            "num": self.num,
            "discount": self.discount,
            "min_qty": self.min_qty,
            "status": self.status,
            "is_put": self.is_put,
            "live": self.live,
            "coins": self.coins,
            "markup": str(self.markup),
            "markup_own": bool(self.markup_own),
            "rate": str(self.rate) if self.rate is not None else "",
            "rate_own": bool(self.rate_own),
            "rate_auto": bool(self.rate_auto),
            "fee": str(self.fee) if self.fee is not None else "",
            "fee_own": bool(self.fee_own),
            "fee_applied": str(self.fee_applied),
            "per_coin": str(self.per_coin) if self.per_coin is not None else "",
            "target": str(self.target) if self.target is not None else "",
        }


def row_from_api(raw: Mapping[str, Any], *, coins: Optional[int] = None,
                 rate: Optional[Decimal] = None,
                 rate_own: bool = False,
                 rate_auto: bool = False,
                 fee: Optional[Decimal] = None,
                 fee_own: bool = False,
                 kind: Optional[str] = None,
                 markup: Decimal = DEFAULT_MARKUP,
                 markup_own: bool = False) -> GoodsRow:
    """把后台一行 JSON 变成 GoodsRow。

    ``kind`` 一般不用传（由 cid 推）。只有「后台现问出来的新叶子类目」需要显式指定，
    见 GoodsRow.kind_override。
    """

    def _int(key: str) -> Optional[int]:
        v = raw.get(key)
        if v in (None, ""):
            return None
        try:
            return int(v)
        except (TypeError, ValueError):
            return None

    return GoodsRow(
        goods_id=int(raw.get("id") or 0),
        model_id=_int("mid"),
        title=str(raw.get("title") or ""),
        site_id=_int("site_id"),
        aid=_int("aid"),
        cid=_int("cid"),
        price=_dec(raw.get("price")),
        num=_int("num"),
        discount=_int("discount"),
        min_qty=_int("min_qty"),
        status=_int("status"),
        is_put=_int("is_put"),
        coins=coins,
        markup=markup,
        markup_own=bool(markup_own),
        rate=_dec(rate),
        rate_own=bool(rate_own),
        rate_auto=bool(rate_auto),
        fee=_dec(fee),
        fee_own=bool(fee_own),
        kind_override=kind,
        raw=raw,
    )


# --------------------------------------------------------------------------- #
# 金币数与加成 的本地保存
# --------------------------------------------------------------------------- #

class Settings:
    """保存「金币数」「每金币价」「加成」等用户输入。

    结构::

        {
          "markup": "1.1",
          "fee": "0.24",                                      # SBC 的**全局**每份固定手续费
          "by_aid":   {"21587": {"rate": "0.00012949"}},      # 按区服的默认每金币价
          "by_model": {"43238675": {"coins": 20000, "rate": "0.00012949"}},
          "by_title": {"Marquee Matchups": {"coins": 20000, "rate": "0.00012949"}}
        }

    取值优先级：**模型 ID → 标题 → 区服默认**。
    模型 ID 优先于标题匹配（标题会改，ID 不会）；
    区服默认（by_aid）是「按 MMOEXP 带出」批量写入的兜底值，逐产品手改会覆盖它。

    ``fee`` 有两层（2026-09-29 新增逐产品覆盖）：

    1. 顶层 ``fee``        —— **全局**手续费，所有没被单独设过的 SBC 都用它；
    2. ``by_model`` / ``by_title`` 槽位里的 ``fee``
                           —— **逐产品覆盖**，优先级高于全局，只有 SBC 会真的加。

    优先级：**模型 ID 的 fee → 标题的 fee → 全局 fee**（再往下才是 DEFAULT_FEE）。
    这和 ``rate`` 的三级链同构，只是少了 by_aid 那一级（手续费不该按区服分叉）。

    ``markup`` 同样是两层（2026-10-06 新增逐产品覆盖），口径与 ``fee`` 完全一致：

    1. 顶层 ``markup``     —— SBC 默认加成；Packs 用 pack_markup；
    2. ``by_model`` / ``by_title`` 槽位里的 ``markup``
                           —— **逐产品覆盖**，优先级高于全局。

    优先级：**模型 ID → 标题 → 全局**（再往下才是 DEFAULT_MARKUP）。
    ⚠️ 与 fee 唯一的差别：加成**不分类目**（Packs 也乘加成），
       而 fee 只有 SBC 才真的加。别因为"都挂在同一批槽位上"就把这层忘了。
    """

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.markup: Decimal = DEFAULT_MARKUP
        self.pack_markup: Decimal = DEFAULT_MARKUP
        self.fee: Decimal = DEFAULT_FEE
        self.by_model: dict[str, dict] = {}
        self.by_title: dict[str, dict] = {}
        self.by_aid: dict[str, dict] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if not isinstance(data, Mapping):
            return
        m = _dec(data.get("markup"))
        if m is not None and m.is_finite() and m > 0:
            self.markup = m
        pack = _dec(data.get("pack_markup"))
        self.pack_markup = pack if pack is not None and pack.is_finite() and pack > 0 else self.markup
        f = _dec(data.get("fee"))
        if f is not None and f >= 0:
            self.fee = f
        for key in ("by_model", "by_title", "by_aid"):
            raw = data.get(key)
            if isinstance(raw, Mapping):
                setattr(self, key, {str(k): dict(v) for k, v in raw.items() if isinstance(v, Mapping)})

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "markup": str(self.markup),
            "pack_markup": str(self.pack_markup),
            "fee": str(self.fee),
            "by_aid": self.by_aid,
            "by_model": self.by_model,
            "by_title": self.by_title,
        }
        self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- 读 ----
    def markup_for(self, kind: str) -> Decimal:
        return self.pack_markup if kind == "Packs" else self.markup


    def _slot_value(self, store: Mapping[str, dict], key: str, field: str):
        entry = store.get(key)
        if not isinstance(entry, Mapping):
            return None
        value = entry.get(field)
        if value in (None, ""):
            return None
        return value

    def coins_for(self, *, model_id: Optional[int], title: str) -> Optional[int]:
        for store, key in ((self.by_model, str(int(model_id)) if model_id is not None else None),
                           (self.by_title, str(title) if title else None)):
            if key is None:
                continue
            value = self._slot_value(store, key, "coins")
            if value is not None:
                try:
                    return int(value)
                except (TypeError, ValueError):
                    continue
        return None

    def rate_for(self, *, model_id: Optional[int] = None, title: str = "",
                 aid: Optional[int] = None) -> Optional[Decimal]:
        """取该行应使用的每金币价：模型 ID → 标题 → 区服默认。"""

        for store, key in ((self.by_model, str(int(model_id)) if model_id is not None else None),
                           (self.by_title, str(title) if title else None),
                           (self.by_aid, str(int(aid)) if aid is not None else None)):
            if key is None:
                continue
            value = self._slot_value(store, key, "rate")
            if value is not None:
                parsed = _dec(value)
                if parsed is not None and parsed > 0:
                    return parsed
        return None

    def own_rate(self, *, model_id: Optional[int] = None,
                 title: str = "") -> Optional[Decimal]:
        """只看**逐产品手改过**的每金币价（不含按区服的默认值）。

        用来判断「这行是用户自己填的，还是 MMOEXP 批量带出的」 ——
        批量带出时不该把用户手填的值覆盖掉。
        """

        for store, key in ((self.by_model, str(int(model_id)) if model_id is not None else None),
                           (self.by_title, str(title) if title else None)):
            if key is None:
                continue
            value = self._slot_value(store, key, "rate")
            parsed = _dec(value)
            if parsed is not None and parsed > 0:
                return parsed
        return None

    def row_fee(self, *, model_id: Optional[int] = None,
                title: str = "") -> Optional[Decimal]:
        """取该产品的**逐行手续费覆盖值**。

        返回 ``None`` 表示「这行没被单独设过」—— 调用方应回落到全局 ``self.fee``。
        ⚠️ **不要**把 None 当成 0：0 是一个合法值（= 这一行不收手续费），
        而 None 是「没设过」。两者差别就在 ``fee_applied`` 回落的那个数上。

        优先级：**模型 ID → 标题**（与 rate 同构，只是没有按区服那一级）。
        """

        for store, key in ((self.by_model, str(int(model_id)) if model_id is not None else None),
                           (self.by_title, str(title) if title else None)):
            if key is None:
                continue
            value = self._slot_value(store, key, "fee")
            if value is None:
                continue
            parsed = _dec(value)
            # 0 是合法值（这一行不收手续费），只有负数/脏值才当没设
            if parsed is not None and parsed >= 0:
                return parsed
        return None

    def row_markup(self, *, model_id: Optional[int] = None,
                   title: str = "") -> Optional[Decimal]:
        """取该产品的**逐行加成覆盖值**。

        返回 ``None`` 表示「这行没被单独设过」—— 调用方应回落到全局 ``self.markup``。
        ⚠️ **不要**把 None 当成 0：0 会让目标价直接变 0（白送），
        而 None 是「没设过」。这也是 ``set_row_markup`` 拒绝 0 的原因。

        优先级：**模型 ID → 标题**（与 row_fee 同构，同样没有按区服那一级，
        理由一样：加成也不该按区服分叉）。
        """

        for store, key in ((self.by_model, str(int(model_id)) if model_id is not None else None),
                           (self.by_title, str(title) if title else None)):
            if key is None:
                continue
            value = self._slot_value(store, key, "markup")
            if value is None:
                continue
            parsed = _dec(value)
            # 加成必须 > 0：0 会让整行目标价变 0（等于白送），脏值也当没设
            if parsed is not None and parsed > 0:
                return parsed
        return None

    def aid_rates(self) -> dict[int, Decimal]:
        """已保存的按区服默认每金币价，供界面回显。"""

        out: dict[int, Decimal] = {}
        for key, entry in self.by_aid.items():
            value = self._slot_value({key: entry}, key, "rate")
            parsed = _dec(value)
            if parsed is not None and parsed > 0:
                try:
                    out[int(key)] = parsed
                except (TypeError, ValueError):
                    continue
        return out

    # ---- 写 ----

    @staticmethod
    def _put(store: dict[str, dict], key: str, field: str, value) -> None:
        if not key:
            return
        slot = store.setdefault(str(key), {})
        if value is None:
            slot.pop(field, None)
        else:
            slot[field] = value
        if not slot:
            store.pop(str(key), None)

    def set_coins(self, *, model_id: Optional[int], title: str, coins: Optional[int]) -> None:
        cooked = None if coins is None else int(coins)
        if model_id is not None:
            self._put(self.by_model, str(int(model_id)), "coins", cooked)
        self._put(self.by_title, str(title or ""), "coins", cooked)

    def set_rate(self, *, model_id: Optional[int], title: str, rate: Optional[Decimal]) -> None:
        """逐产品保存每金币价（手改走这里，优先级最高的那两级）。"""

        cooked = None if rate is None else str(Decimal(str(rate)))
        if model_id is not None:
            self._put(self.by_model, str(int(model_id)), "rate", cooked)
        self._put(self.by_title, str(title or ""), "rate", cooked)

    def set_aid_rate(self, aid: int, rate: Optional[Decimal]) -> None:
        """保存按区服的默认每金币价（「按 MMOEXP 带出」走这里）。"""

        cooked = None if rate is None else str(Decimal(str(rate)))
        self._put(self.by_aid, str(int(aid)), "rate", cooked)

    def set_row_fee(self, *, model_id: Optional[int], title: str,
                    fee: Optional[Decimal]) -> None:
        """逐产品保存手续费（表格里手改走这里，优先级最高的那两级）。

        ``fee=None`` = **清掉覆盖**，该产品回落到全局 ``self.fee``；
        ``fee=0``   = 显式「这一行不收手续费」，**不会**回落全局。
        这两个必须分得清清楚楚 —— 混了就会把「取消单独设置」和
        「设成 0」当成同一件事，而它们的定价结果正好差一个手续费。
        """

        if fee is not None:
            value = Decimal(str(fee))
            if value < 0:
                raise ValueError("手续费不能为负")
            cooked: Optional[str] = str(value)
        else:
            cooked = None
        if model_id is not None:
            self._put(self.by_model, str(int(model_id)), "fee", cooked)
        self._put(self.by_title, str(title or ""), "fee", cooked)

    def set_row_markup(self, *, model_id: Optional[int], title: str,
                       markup: Optional[Decimal]) -> None:
        """逐产品保存加成（表格里「加成」列手改走这里）。

        ``markup=None`` = **清掉覆盖**，该产品回落到全局 ``self.markup``；
        合法值必须 ``> 0``。

        ⚠️ 和 ``set_row_fee`` 不同的地方：手续费允许 0（= 这一行不收手续费，
        是个有意义的定价），但**加成 0 会让整行目标价变成 0** —— 那是白送，
        不可能是谁的本意，多半是手滑或脏数据。所以这里**拒绝 0 和负数**，
        而不是像 fee 那样放行 0。要"不加成"就填 1。
        """

        if markup is not None:
            value = Decimal(str(markup))
            if value <= 0:
                raise ValueError("加成必须大于 0（不加成请填 1）")
            cooked: Optional[str] = str(value)
        else:
            cooked = None
        if model_id is not None:
            self._put(self.by_model, str(int(model_id)), "markup", cooked)
        self._put(self.by_title, str(title or ""), "markup", cooked)

    def set_markup(self, markup: Decimal) -> None:
        """设置**全局**加成。

        ⚠️ 这是「全局」值，只对**没被单独设过**的行生效。
        要针对某一个产品单独改，用 ``set_row_markup()``。
        """

        value = Decimal(str(markup))
        if value <= 0:
            raise ValueError("加成必须大于 0")
        self.markup = value

    def set_fee(self, fee: Decimal) -> None:
        """设置 SBC 的**全局**每份固定手续费。允许 0（= 不加手续费）。

        ⚠️ 这是「全局」值，只对**没被单独设过**的 SBC 生效。
        要针对某一个产品单独改，用 ``set_row_fee()``。
        """

        value = Decimal(str(fee))
        if value < 0:
            raise ValueError("手续费不能为负")
        self.fee = value


def clear_own_rates(settings: "Settings", rows: Sequence[GoodsRow]) -> list[str]:
    """把 `rows` 里**逐产品单独设过**的每金币价清掉，让它们回到「按区服默认值」。

    为什么需要这个（2026-09-29 用户报「点了强制刷新最新价，PC 价是 141
    但表格里不变」）：

    老版本的「保存」会把表格里**自动带出来的区服默认价**一起写进
    ``by_model`` / ``by_title``，而这两级的优先级**高于** ``by_aid``。
    于是这些产品从此被判成"手改过"：行情刷新时那个
    ``if own_rate(...) is not None: continue`` 全命中，怎么点都盖不上去。
    服务端日志的表现是「已带出 3 个区服的每金币价…其中 0 行用上了默认值」。

    这个函数就是那条"解冻"路径 —— 由 ``/api/rates`` 在
    ``overwrite_own=true``（用户在前端弹窗里点了「确定」）时调用。
    **必须先于刷新循环执行**：循环靠 ``own_rate()`` 判断要不要跳过，
    不清掉的话循环照样跳过，用户会觉得"点了确定还是没反应"。

    ⚠️ 只清 rate，不碰 ``coins`` / ``fee`` —— 那些是用户别的意图。
    ⚠️ 判断依据是"服务端记着这行手改过"（``own_rate() is not None``），
       不是「值看起来像默认价」。真正像不像默认价那是 ``GoodsRow.rate_auto``，
       只用于把弹窗措辞说清楚，不参与这里的判断。

    返回去重后的产品标题列表（供日志/回执说明清了哪几个），保持 rows 的顺序。
    """

    seen: set[str] = set()
    cleared: list[str] = []
    for row in rows:
        if settings.own_rate(model_id=row.model_id, title=row.title) is None:
            continue
        settings.set_rate(model_id=row.model_id, title=row.title, rate=None)
        if row.title and row.title not in seen:
            seen.add(row.title)
            cleared.append(row.title)
    return cleared
