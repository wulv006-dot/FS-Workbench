"""futbin FC27 SBC 采集（含 packs 预留位）。

数据来源：https://www.futbin.com/27/squad-building-challenges
- 列表页为服务端渲染，可直接 HTTP 抓取；每页 15 条，带分页。
- 金币价格（Total set prices）在详情页 /27/squad-building-challenge/<id> 上。

筛选规则（按需求）：
- **只要多挑战 SBC**（默认开启）：卡片上「Expires / Repeatable」后面那一栏有两种互斥形态 ——
  带 `Completed`（如 `0 / 4`）的是多挑战，只有 `Item Score`（如 `20000`）的是单挑战。
  **只保留 Completed 的**，Item Score 的一律不要。（实测 2026-09-24：12 张卡片里 6:6）
- 只保留"能用金币在市场上买齐"的 SBC：即 futbin 给出 Total set prices（可用金币组成）
  且不是纯奖励/纯商店型 SBC。没有金币价的直接排除。
- 金币价格必须 > 10,000（阈值可调）。
- ~~可选"只导出新上架"~~：**2026-09-29 已从界面移除**（用户要求）。实测它是挡住
  Item Score 的主因 —— 12 张卡只有 1 张带 New 徽标，其余 11 张被**静默**丢弃。
  后端的 ``only_new`` 参数保留（脚本/回归用），默认 ``False``（不筛）。
- 采集完会**和 futbin 当前列表对齐**（``sync_with_live``）：已下架的行删掉、
  还在架的行刷新价格，见该函数。

packs 部分：网址待用户提供。fetch_packs() 已预留同一套流程
（列表 -> 详情取价 -> 生成同一张 Excel -> 同一个上架工具）。
"""

from __future__ import annotations

import html
import json
import re
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Mapping, Optional

from workbook import History, SbcRow, append_rows, read_rows, save_rows, write_template

SBC_LIST_URL = "https://www.futbin.com/27/squad-building-challenges"
SBC_DETAIL_URL = "https://www.futbin.com/27/squad-building-challenge/{sbc_id}"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# ---- packs 预留位：用户后续提供 packs 网址后填在这里 ----
# 后台侧查实：Packs 类目 cid = 9629。
# ⚠️ 2026-09-24 查的时候它**本身就是叶子**；2026-10-13 起它底下挂了叶子
#    **10255 In-Game Packs**，所以「列表查询/改价收口」不能再只认 9629（见 README「类目收口」）。
#    这里填的 9629 只用于**新增模型**（新增这一侧暂时仍走 9629），别混。
PACKS_URL = ""          # 例：https://www.futbin.com/27/packs
PACKS_CID = 9629        # 后台「Packs」类目 ID（新增模型用；拉取/改价请认 repricer.PACKS_CIDS）
MIN_COINS_DEFAULT = 10_000
CARD_MARKER = '<div class="og-card-wrapper border-box s-column standard-padding m-border-radius slim-font sbc-card-wrapper "'


class FetchError(RuntimeError):
    pass


@dataclass
class SbcInfo:
    sbc_id: str
    name: str
    detail_url: str = ""
    description: str = ""
    reward: str = ""
    expires: str = ""
    is_new: bool = False
    icon_url: str = ""
    coins: Optional[int] = None
    coins_pc: Optional[int] = None
    platform: str = "PS/Xbox"
    requirements: str = ""
    # 卡片上「Expires / Repeatable」后面那一栏，两种形态**互斥**（实测每张卡必有其一）：
    #   有 completed（如 "0 / 4"）→ 多挑战 SBC
    #   只有 item_score（如 20000）→ 单挑战 SBC，显示最低阵容 item score 要求
    completed: str = ""
    item_score: Optional[int] = None
    raw_extra: dict = field(default_factory=dict)

    @property
    def kind(self) -> str:
        """卡片类型：completed / item score。用于筛选与溯源。"""

        return "completed" if self.completed else "item score"


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #

def http_get(url: str, *, timeout: float = 30.0, retries: int = 2) -> str:
    last: Optional[Exception] = None
    for attempt in range(retries + 1):
        if attempt:
            time.sleep(1.5 * attempt)
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = exc
    raise FetchError(f"抓取失败：{url}（{last}）")


def http_download(url: str, target: Path, *, timeout: float = 60.0) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "image/*,*/*"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read()
    if not data:
        raise FetchError(f"图片为空：{url}")
    target.write_bytes(data)
    return target


# --------------------------------------------------------------------------- #
# HTML 解析
# --------------------------------------------------------------------------- #

_TAG = re.compile(r"<[^>]+>")


def _clean(text: str) -> str:
    return html.unescape(_TAG.sub("", text)).strip()


# futbin 的「New」徽标换过好几次 class 名，历史上出现过：
#   sbc-badge positive xxs-font uppercase   （2026-09 之前，页面级 <div>New</div>）
#   2026-09-27 实测：整页 sbc-badge 出现 0 次，徽标已从 SBC 卡片里彻底去掉，
#                   只剩站内导航菜单上的 custom-tag-navbar（My Club / Gallery 那种），
#                   那不是 SBC 的 New 标记，误判会把所有卡片都当成 New。
# 这里只在「卡片块内」找，且要求确实是个短标签，避免把导航文案算进来。
_NEW_BADGE_PATTERNS = (
    re.compile(r'sbc-badge[^>]*>\s*New\s*<', re.I),
    re.compile(r'sbc-new-badge[^>]*>\s*New\s*<', re.I),
    re.compile(r'class="[^"]*\bbadge\b[^"]*"[^>]*>\s*New\s*<', re.I),
)


def is_new_badge(block: str) -> bool:
    """卡片块里是否带 futbin 的「New」徽标。

    futbin 改版会把徽标整块删掉。那种情况下这里返回 False —— **这是有意的降级**：
    宁可不显示 New，也不能把全部卡片误判成新。真正的增量去重靠 `output/sbc_history.json`
    （``History.seen``），徽标只是给「只看新上架」多加的一道保险。
    """

    return any(pattern.search(block) for pattern in _NEW_BADGE_PATTERNS)


def list_has_new_badge(html_text: str) -> bool:
    """整页是否还提供 New 徽标。

    用来判断"徽标被 fatbin 拿掉了"这种降级状态：如果整页一个都没有，
    说明 ``is_new`` 已失去信号，``only_new`` 就该自动让路，否则会一条都采不到。
    """

    return any(pattern.search(html_text) for pattern in _NEW_BADGE_PATTERNS)


def _strip_img(text: str) -> str:
    return re.sub(r"<img[^>]*>", "", text)


def parse_list(html_text: str) -> list[SbcInfo]:
    """解析 SBC 列表页，返回当前页的所有 SBC。"""

    parts = html_text.split(CARD_MARKER)[1:]
    cards: list[SbcInfo] = []
    for chunk in parts:
        # 只取本卡片范围：到下一个卡片或分页为止
        block = chunk.split(CARD_MARKER)[0]
        block = re.split(r'<div class="pagination', block)[0]

        id_match = re.search(r'href="/27/squad-building-challenge/(\d+)"', block)
        if not id_match:
            continue
        sbc_id = id_match.group(1)

        name_match = re.search(r'<div class="text-ellipsis">([^<]+)</div>', block)
        name = _clean(name_match.group(1)) if name_match else ""

        icon_match = re.search(r'<img[^>]*class="sbc-set sbc-set-image"[^>]*>', block)
        if not icon_match:
            icon_match = re.search(r'<img[^>]*sbc-set-image[^>]*>', block)
        icon_url = ""
        if icon_match:
            src = re.search(r'src="([^"]+)"', icon_match.group(0))
            if src:
                icon_url = html.unescape(src.group(1))

        desc_match = re.search(r'<p class="no-margin xxs-font slim-font">(.*?)</p>', block, re.S)
        description = _clean(desc_match.group(1)) if desc_match else ""

        reward = ""
        reward_match = re.search(r'<div class="xxs-font slim-font text-ellipsis-2">(.*?)</div>', block, re.S)
        if reward_match:
            reward = _clean(reward_match.group(1))

        expires_match = re.search(r'uppercase">Expires</div>\s*<div class="bold">([^<]*)</div>', block)
        expires = _clean(expires_match.group(1)) if expires_match else ""

        # 「Completed 0 / 4」——多挑战 SBC 才有的进度栏
        completed_match = re.search(r'uppercase">Completed</div>\s*<div[^>]*>([^<]*)</div>', block)
        completed = _clean(completed_match.group(1)) if completed_match else ""

        # 「Item Score 20000」——单挑战 SBC 的最低阵容分数。
        # 注意：值里嵌了一个 <img>（itemScoreIcon.png），所以不能像 Completed 那样
        # 用 ([^<]*) 直接取，得单独抓数字。
        item_score: Optional[int] = None
        item_match = re.search(r'uppercase">Item Score</div>\s*<div[^>]*>(\d+)', block)
        if item_match:
            try:
                item_score = int(item_match.group(1))
            except ValueError:
                item_score = None

        cards.append(SbcInfo(
            sbc_id=sbc_id,
            name=name,
            detail_url=SBC_DETAIL_URL.format(sbc_id=sbc_id),
            description=description,
            reward=reward,
            expires=expires,
            is_new=is_new_badge(block),
            icon_url=icon_url,
            completed=completed,
            item_score=item_score,
        ))
    return cards


def parse_detail(html_text: str) -> dict:
    """解析 SBC 详情页：金币价（Total set prices）、到期、奖励、要求、图标兜底。"""

    result: dict = {}

    # 图标兜底：列表卡没有 set 图（玩家型 SBC）时，用详情页的 SBC 图片 / 球员图
    icon = ""
    for pattern in (
        r'<img[^>]*class="[^"]*sbc-set-image[^"]*"[^>]*>',
        r'<img[^>]*class="[^"]*sbc-set[^"]*"[^>]*>',
        r'<img[^>]*src="([^"]*/img/players/p[^"]+)"[^>]*>',
    ):
        found = re.search(pattern, html_text)
        if found:
            src = re.search(r'src="([^"]+)"', found.group(0))
            if src:
                icon = html.unescape(src.group(1))
                break
    result["icon_url"] = icon

    prices_html = ""
    marker = "Total set prices"
    position = html_text.find(marker)
    if position >= 0:
        prices_html = _strip_img(html_text[position:position + 2500])

    def _price(pattern: str) -> Optional[int]:
        match = re.search(pattern, prices_html, re.S)
        if not match:
            return None
        text = _clean(match.group(1))
        found = re.search(r"(\d+(?:[.,]\d+)?)\s*([KM])?", text.replace(",", ""), re.I)
        if not found:
            return None
        value = float(found.group(1))
        unit = (found.group(2) or "").upper()
        if unit == "K":
            value *= 1_000
        elif unit == "M":
            value *= 1_000_000
        return int(round(value))

    result["coins_ps"] = _price(r'hide-not-ps"[^>]*>(.*?)</div>')
    result["coins_pc"] = _price(r'hide-not-pc"[^>]*>(.*?)</div>')

    expires_match = re.search(r'uppercase">Expires</div>\s*([^<]{1,40})', html_text)
    result["expires"] = _clean(expires_match.group(1)) if expires_match else ""

    reward_match = re.search(r'Group Reward</div>(.*?)</div>\s*</div>\s*</div>', html_text, re.S)
    if reward_match:
        result["reward"] = _clean(reward_match.group(1))

    req_match = re.search(r'<div class="sbc-requirements[^"]*">(.*?)</div>\s*</div>', html_text, re.S)
    if req_match:
        text = _clean(req_match.group(1))
        result["requirements"] = re.sub(r"\s+", " ", text)[:400]

    return result


# --------------------------------------------------------------------------- #
# 采集主流程
# --------------------------------------------------------------------------- #

def collect_sbc(
    *,
    max_pages: int = 5,
    min_coins: int = MIN_COINS_DEFAULT,
    only_new: bool = False,
    require_completed: bool = True,
    history: Optional[History] = None,
    fetch_price: bool = True,
    log: Callable[[str], None] = print,
    progress: Optional[Callable[[int, int], None]] = None,
    item_score_ids: Optional[set[str]] = None,
    stats: Optional[dict] = None,
    live_ids: Optional[set[str]] = None,
    live_complete: Optional[list[bool]] = None,
) -> list[SbcInfo]:
    """抓取 SBC 列表并逐条补全金币价，返回通过筛选的 SBC。

    ``require_completed``：只保留卡片上带「Completed」的多挑战 SBC，
    排除只有「Item Score」的单挑战 SBC（两者互斥，见 SbcInfo.kind）。

    ``item_score_ids``：传入一个 set 时，会把**本次列表页上所有 Item Score 卡片**
    的 sbc_id 填进去。用途是让调用方顺手清理导入表里的历史残留
    （筛选只作用于新增，不会自动删旧行）—— 见 ``prune_item_score_rows``。

    ``stats``：可选。传一个 dict 进来，会往里写每一道闸各挡掉了多少个
    （``new`` / ``kind`` / ``min_coins`` / ``no_price`` / ``detail_error``）
    以及 ``passed``。2026-09-29 加的：

    ⚠️ **为什么非有不可**：筛选是**串联**的几道闸，而原来只有「按类型排除 N 个」
    这一句会打印，被「只看新上架」挡掉的**一个字都不报**。用户取消了
    「只要多挑战」却发现 Item Score 还是采不到 —— 因为「只看新上架」还勾着，
    而界面上完全看不出来（实测：12 张卡里只有 1 张带 New 徽标，其余 11 张全被静默丢弃）。
    **每一道闸都必须报数**，否则用户没法自己诊断。

    ``live_ids``：传入一个 set 时，会把**本次列表页上所有 SBC 的 sbc_id** 填进去
    （不管它有没有通过筛选）。用途是让调用方把导入表和 futbin 当前状态对齐 ——
    「futbin 上已经没有了」的行要清掉，见 ``sync_with_live``。

    ⚠️ **必须用「列表页全部卡片」而不是「通过筛选的卡片」**：
    某行可能因为闸（只看新上架 / 只要多挑战 / 金币下限）被挡，
    但它**明明还在 futbin 上**。拿通过名单去删，会把用户表里还在架的
    Item Score 行一起误删（比如 Antonio Nusa 在取消勾选前是采不到的）。

    ``live_complete``：传入一个 list（当出参用），第 0 位写 bool ——
    「列表页是否**完整**抓完」（正常翻到空页=完整；中途抓取失败=不完整）。
    ⚠️ **只有 complete 才允许按 live_ids 删行**：否则 futbin 抖一下、
    第 2 页抓失败，用户半个表就被当成"已下架"清掉了。
    """

    def bump(key: str, n: int = 1) -> None:
        if stats is not None:
            stats[key] = int(stats.get(key) or 0) + n

    found: list[SbcInfo] = []
    seen: set[str] = set()
    badge_available = False          # futbin 是否还在页面里提供 New 徽标
    complete = False                 # 是否正常翻到空页（完整抓到列表末尾）
    for page in range(1, max_pages + 1):
        url = SBC_LIST_URL if page == 1 else f"{SBC_LIST_URL}?page={page}"
        log(f"抓取列表第 {page} 页：{url}")
        try:
            text = http_get(url)
        except FetchError as exc:
            log(f"列表第 {page} 页抓取失败：{exc}")
            break
        if list_has_new_badge(text):
            badge_available = True
        cards = parse_list(text)
        fresh = [c for c in cards if c.sbc_id not in seen]
        for card in fresh:
            seen.add(card.sbc_id)
        found.extend(fresh)
        if not cards:
            complete = True          # 翻到了空页 —— 列表至此抓完
            break

    if live_complete is not None:
        live_complete.clear()
        live_complete.append(complete)
    if live_ids is not None:
        live_ids.update(c.sbc_id for c in found)

    log(f"列表共解析到 {len(found)} 个 SBC")
    if found:
        n_comp = sum(1 for c in found if c.completed)
        log(f"  其中多挑战（有 Completed）：{n_comp} 个；"
            f"单挑战（只有 Item Score）：{len(found) - n_comp} 个")
    if item_score_ids is not None:
        item_score_ids.update(c.sbc_id for c in found if not c.completed)

    # 徽标没了 = is_new 失去信号。这时候若还坚持 only_new，会把每一个卡片都挡掉
    # （历史上就是这么"采集不到"的），所以自动降级成"只按历史记录去重"。
    if only_new and found and not badge_available:
        log("  注意：futbin 页面已不再提供 New 徽标，"
            "「只看新上架」自动降级为「只看历史未采集」（改用加粗的历史记录判断）")
        only_new = False

    candidates: list[SbcInfo] = []
    for card in found:
        if only_new:
            if history is not None and history.seen(card.sbc_id):
                bump("seen_before")
                continue
            if not card.is_new:
                bump("new")
                continue
        # 徽标不可用时，靠 history 做增量：已采过的直接跳过
        elif history is not None and history.seen(card.sbc_id) and not badge_available:
            bump("seen_before")
            continue
        # 类型筛选放在取价之前 —— 省掉一批详情页请求
        if require_completed and not card.completed:
            bump("kind")
            continue
        candidates.append(card)

    if stats is not None:
        stats["scanned"] = len(found)
    # ⚠️ 每一道闸都要报数：只报「类型」那道的话，用户会以为取消类型筛选就够了
    #    （实测「只看新上架」才是真正挡住 Item Score 的那道）。
    parts = []
    if stats and stats.get("new"):
        parts.append(f"非新上架 {stats['new']} 个")
    if stats and stats.get("seen_before"):
        parts.append(f"历史已采过 {stats['seen_before']} 个")
    if stats and stats.get("kind"):
        parts.append(f"只有 Item Score {stats['kind']} 个")
    if parts:
        log("筛选排除：" + "；".join(parts)
            + "（这几道闸是**串联**的，取消其中一道别的还在生效）")
    log(f"进入价格采集：{len(candidates)} 个")

    passed: list[SbcInfo] = []
    for index, card in enumerate(candidates, start=1):
        if progress:
            progress(index, len(candidates))
        # fetch_price=False 时既不抓详情页，也不做金币价筛选
        # （否则 coins 恒为 None，会被下面的"无金币价"全部滤掉，等于这个开关没法用）
        if fetch_price:
            try:
                detail_html = http_get(card.detail_url)
                info = parse_detail(detail_html)
                card.coins = info.get("coins_ps") or info.get("coins_pc")
                card.coins_pc = info.get("coins_pc")
                card.expires = card.expires or info.get("expires", "")
                card.reward = card.reward or info.get("reward", "")
                card.requirements = info.get("requirements", "")
                if not card.icon_url:
                    card.icon_url = info.get("icon_url", "")
                card.platform = "PS/Xbox" if info.get("coins_ps") else "PC"
            except FetchError as exc:
                log(f"  [{card.sbc_id}] {card.name}：详情抓取失败，跳过（{exc}）")
                card.raw_extra["error"] = str(exc)
                bump("detail_error")
                continue
            if card.coins is None:
                log(f"  [{card.sbc_id}] {card.name}：无金币价（非金币可组），排除")
                bump("no_price")
                continue
            if card.coins <= min_coins:
                log(f"  [{card.sbc_id}] {card.name}：金币价 {card.coins:,} ≤ {min_coins:,}，排除")
                bump("min_coins")
                continue
            log(f"  [{card.sbc_id}] {card.name}：金币价 {card.coins:,}，通过"
                f"（{card.kind}{' ' + card.completed if card.completed else ''}）")
            time.sleep(0.4)
        passed.append(card)

    passed.sort(key=lambda c: -(c.coins or 0))
    if stats is not None:
        stats["passed"] = len(passed)
        if stats.get("min_coins"):
            log(f"其中金币价 ≤ 下限({min_coins:,}) 被排除 {stats['min_coins']} 个"
                f"（「金币价下限」保留的是**比它贵**的，想收便宜的把它调小）")
    return passed


def sync_with_live(
    path: str | Path,
    live_ids: "set[str] | Iterable[str]",
    fresh: "Mapping[str, SbcRow]",
    *,
    allow_drop: bool = True,
    log: Callable[[str], None] = print,
) -> dict:
    """把导入表和 futbin **当前在架**的 SBC 对齐。会改写表（有改动才写，先自动备份）。

    三类处理：

      · ``sbc_id`` 为**空** → 不动。这不是采集来的行（可能是手工填的），
        没有凭据就不该替用户做决定。
      · ``sbc_id`` **在** futbin 当前列表里 → 保留；本次采到新数据就刷新
        SBC 参考列（金币价 / 到期 / 平台 / 链接 / 备注）。
      · ``sbc_id`` 非空但**不在**列表里 → 删除。它已下架/过期，
        金币价永远不会再更新；而且删掉之后，**同名的新一期 SBC**
        （Marquee Matchups 16 → 19 那种）才能顺利补进来 ——
        否则会被 ``append_rows`` 的「按产品名称去重」一直挡住。

    ``allow_drop=False``：列表页没抓完整时用。**只刷新、不删任何行** ——
    宁可留几行旧的，也不能因为 futbin 抖一下就把用户半个表清掉。

    ``fresh``：``{sbc_id: 本次采到的新 SbcRow}``，只含**通过了筛选**的行。
    被闸挡掉的行不会在这里，所以那些行的价格保持原样（这是对的：
    我们手上并没有它的新数据）。

    返回 ``{"dropped": [标题…], "refreshed": [(标题, [改了哪些字段])…],
    "kept_blind": N, "wrote": bool}``，供界面弹窗展示。
    """

    live = {str(x).strip() for x in live_ids}
    live.discard("")

    target = Path(path)
    rows = read_rows(target)

    # 只刷 SBC 参考列 —— **绝不动**用户可能改过的业务列
    # （产品名称 / 图标地址 / 单价 / 折扣 / 摘要 / 描述 / 扩展属性 / cid）
    REFRESH_FIELDS = ("coins", "expires", "platform", "futbin_url", "remark")

    keep: list[SbcRow] = []
    dropped: list[SbcRow] = []
    refreshed: list[tuple[SbcRow, list[str]]] = []
    kept_blind = 0

    for row in rows:
        sid = str(row.sbc_id or "").strip()
        if not sid:
            keep.append(row)                      # 手工行，不碰
            continue

        if sid not in live:
            if allow_drop:
                dropped.append(row)
                continue
            kept_blind += 1
            keep.append(row)                      # 抓取不完整，保守保留
            continue

        new = fresh.get(sid)
        if new is not None:
            changed = [f for f in REFRESH_FIELDS if getattr(row, f) != getattr(new, f)]
            for field in changed:
                setattr(row, field, getattr(new, field))
            if changed:
                refreshed.append((row, changed))
        keep.append(row)

    wrote = False
    if dropped or refreshed:
        _, backup = save_rows(target, keep)
        wrote = True
        if dropped:
            log(f"同步：删掉 {len(dropped)} 行已从 futbin 下架的行 —— "
                + "、".join(r.title or r.sbc_id for r in dropped)
                + (f"（备份：{backup.name}）" if backup else ""))
        if refreshed:
            names = "、".join(f"{r.title}({'/'.join(f)})" for r, f in refreshed[:6])
            more = f" 等 {len(refreshed)} 行" if len(refreshed) > 6 else ""
            log(f"同步：刷新了 {len(refreshed)} 行的 SBC 数据 —— {names}{more}")
    else:
        log("同步：导入表与 futbin 当前列表一致，无需改动")

    if kept_blind:
        log(f"⚠️ futbin 列表没抓完整，{kept_blind} 行「不在列表里」的一律**保留**"
            f"（不靠一次不完整的抓取判下架）—— 想清理请等下次抓完整再跑")

    return {
        "dropped": [r.title or str(r.sbc_id) for r in dropped],
        "refreshed": [(r.title, fields) for r, fields in refreshed],
        "kept_blind": kept_blind,
        "wrote": wrote,
    }


def fetch_sbc_types(
    *,
    max_pages: int = 5,
    log: Callable[[str], None] = print,
) -> dict[str, str]:
    """只抓列表页（不取详情页价格），返回 ``{sbc_id: "completed" | "item score"}``。

    给「清理导入表」用：不需要取价，所以很快（每页一次请求）。
    """

    kinds: dict[str, str] = {}
    for page in range(1, max_pages + 1):
        url = SBC_LIST_URL if page == 1 else f"{SBC_LIST_URL}?page={page}"
        try:
            cards = parse_list(http_get(url))
        except FetchError as exc:
            log(f"列表第 {page} 页抓取失败：{exc}")
            break
        for card in cards:
            kinds.setdefault(card.sbc_id, card.kind)
        if not cards:
            break

    n_item = sum(1 for v in kinds.values() if v == "item score")
    log(f"当前列表共 {len(kinds)} 个 SBC，其中「只有 Item Score」的 {n_item} 个")
    return kinds


def fetch_item_score_ids(
    *,
    max_pages: int = 5,
    log: Callable[[str], None] = print,
) -> set[str]:
    """返回当前所有「只有 Item Score」的 sbc_id（``fetch_sbc_types`` 的便捷封装）。"""

    kinds = fetch_sbc_types(max_pages=max_pages, log=log)
    return {sid for sid, kind in kinds.items() if kind == "item score"}


def detail_is_item_score(sbc_id: str, *, log: Callable[[str], None] = print) -> Optional[bool]:
    """查详情页判断类型，用于**已从列表下架**的 SBC。

    依据：多挑战 SBC 的详情页不会出现 ``itemScoreIcon.png``；
    只有单挑战（Item Score）的详情页才有 ``Required Score: 20000`` +
    ``<img alt="Item Score">``（实测 2026-09-26：1000004/1000005 有，29 没有）。

    返回 True / False；抓取失败返回 None（调用方保留该行，不猜）。
    """

    try:
        page = http_get(SBC_DETAIL_URL.format(sbc_id=sbc_id))
    except FetchError as exc:
        log(f"  [{sbc_id}] 详情页抓取失败，保留该行：{exc}")
        return None

    hit = bool(re.search(r'itemScoreIcon\.png', page)) or 'alt="Item Score"' in page
    log(f"  [{sbc_id}] 详情页判定：{'Item Score' if hit else 'Completed'}")
    return hit


def prune_item_score_rows(
    path: str | Path,
    kinds: "dict[str, str] | Iterable[str]",
    *,
    log: Callable[[str], None] = print,
    verify_missing: bool = False,
) -> list[SbcRow]:
    """删掉导入表里属于 Item Score 的行（改写前自动备份），返回被删的行。

    ``kinds``：``fetch_sbc_types()`` 的结果；也可以直接传一个 id 集合
    （视为「这些 id 都是 Item Score」）。

    ``verify_missing``：对**当前列表里已经不存在的** sbc_id（通常是已过期下架），
    再查一次详情页确认。默认关 —— 需要联网，所以由调用方显式打开。
    查不到的（网络失败）一律保留，不靠猜。
    """

    if isinstance(kinds, dict):
        table = {str(k).strip(): str(v) for k, v in kinds.items()}
    else:
        table = {str(x).strip(): "item score" for x in kinds}
    table.pop("", None)
    if not table and not verify_missing:
        return []

    target = Path(path)
    rows = read_rows(target)
    keep, removed = [], []
    checked: dict[str, Optional[bool]] = {}

    for row in rows:
        sid = str(row.sbc_id or "").strip()
        kind = table.get(sid)

        if kind is None and sid and verify_missing:
            if sid not in checked:
                checked[sid] = detail_is_item_score(sid, log=log)
            if checked[sid]:
                kind = "item score"

        if kind == "item score":
            removed.append(row)
        else:
            keep.append(row)

    if not removed:
        log("导入表里没有对得上号的 Item Score 行，无需清理")
        return []

    _, backup = save_rows(target, keep)
    log(f"已从导入表删除 {len(removed)} 条 Item Score 行："
        f"{'、'.join(r.title or r.sbc_id for r in removed)}"
        + (f"（备份：{backup.name}）" if backup else ""))
    return removed


def build_rows(
    items: Iterable[SbcInfo],
    *,
    price_rate: float = 0.0,
    markup: float = 1.1,
    fill_text: bool = False,
) -> list[SbcRow]:
    """把 SbcInfo 转成导入表的行。price_rate 为 0 时单价留空，由工具按汇率换算。

    fill_text=False（默认）：产品摘要 / 产品描述**留空**，由用户自行填写；
    fill_text=True：沿用旧行为（摘要取奖励，描述取说明+要求）。
    """

    rows: list[SbcRow] = []
    for item in items:
        if fill_text:
            summary = item.reward or item.description
            description = " | ".join(x for x in [item.description, f"Requirements: {item.requirements}" if item.requirements else ""] if x)
        else:
            summary, description = "", ""
        # 备注里带上卡片类型，方便人工一眼看出这条是 Completed 还是 Item Score
        kind_text = f"Completed {item.completed}" if item.completed else (
            f"Item Score {item.item_score}" if item.item_score else "")
        remark = " · ".join(x for x in ["New" if item.is_new else "", kind_text] if x)
        rows.append(SbcRow(
            title=item.name,
            icon_url=item.icon_url,
            summary=summary[:200],
            description=description[:1000],
            extend=f"sbc_id={item.sbc_id}",
            sbc_id=item.sbc_id,
            coins=item.coins,
            platform=item.platform,
            expires=item.expires,
            futbin_url=item.detail_url,
            remark=remark,
        ))
    return rows


def run_fetch(
    output_path: str | Path,
    *,
    history_path: str | Path,
    min_coins: int = MIN_COINS_DEFAULT,
    # 2026-09-29：默认改成 False（原来是 True）。界面上的「只看新上架」开关已按用户要求
    # 移除 —— 它是实测里挡住 Item Score 的**主因**（12 张卡只有 1 张带 New 徽标）。
    # 参数本身保留（脚本 / 回归还用），要筛就显式传 True。
    only_new: bool = False,
    require_completed: bool = True,
    fill_text: bool = False,
    prune_item_score: bool = True,
    max_pages: int = 5,
    append: bool = True,
    sync_live: bool = True,
    log: Callable[[str], None] = print,
    progress: Optional[Callable[[int, int], None]] = None,
    stats: Optional[dict] = None,
    sync_out: Optional[dict] = None,
) -> tuple[Path, int]:
    """抓取 -> 生成/追加 Excel。返回 (文件路径, 新增行数)。

    ``prune_item_score``：采集时顺手清掉导入表里**仍然是 Item Score** 的历史行。
    筛选只管新增、不管旧行，所以老的 Item Score 条目会一直赖在表里；
    本次已经解析出完整列表，用它清理不额外花请求。

    ``sync_live``：采集时把导入表和 futbin **当前在架**的 SBC 对齐 ——
    已下架的行清掉、还在架的行刷新价格（见 ``sync_with_live``）。
    ⚠️ 只在 ``append`` 模式下做：新建表模式整表都是本轮的，没什么可对齐的。

    ``stats``：可选 dict，由 ``collect_sbc`` 填「每道闸各挡掉多少」，
    调用方拿去显示给用户（筛选是串联的，不报数用户没法自己诊断）。

    ``sync_out``：可选 dict，把 ``sync_with_live`` 的结果回传给调用方
    （删了哪些行 / 刷了哪些行 / 有没有因为抓取不完整而保守保留）。
    """

    history = History(history_path)
    item_score_ids: set[str] = set()
    live_ids: set[str] = set()
    live_complete: list[bool] = []
    items = collect_sbc(
        max_pages=max_pages,
        min_coins=min_coins,
        only_new=only_new,
        require_completed=require_completed,
        history=history,
        log=log,
        progress=progress,
        item_score_ids=item_score_ids if (require_completed and prune_item_score) else None,
        stats=stats,
        live_ids=live_ids if (sync_live and append) else None,
        live_complete=live_complete if (sync_live and append) else None,
    )
    rows = build_rows(items, fill_text=fill_text)
    target = Path(output_path)
    if append and sync_live and live_ids and target.is_file():
        result = sync_with_live(
            target, live_ids, {r.sbc_id: r for r in rows if r.sbc_id},
            allow_drop=bool(live_complete and live_complete[0]),
            log=log,
        )
        if sync_out is not None:
            sync_out.update(result)
    if append and prune_item_score and item_score_ids and target.is_file():
        prune_item_score_rows(target, item_score_ids, log=log)
    if append and target.is_file():
        target, added, skipped = append_rows(target, rows)
        log(f"追加完成：新增 {added} 行，已存在跳过 {skipped} 行")
    else:
        # ⚠️ 「新建表」会**整份覆盖**同名的旧表（append=False 或表不存在时走这里）。
        #    2026-09-29 我自己在联调时就是这么把用户的导入表冲掉的 ——
        #    所以覆盖前一律先留一份备份，别让一次误操作变成不可逆。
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


# --------------------------------------------------------------------------- #
# packs 预留模块
# --------------------------------------------------------------------------- #

def fetch_packs(*_args, **_kwargs):
    """packs 采集入口（预留）。

    用户后续提供 packs 网址后，只需要：
    1. 把网址填到本文件顶部的 ``PACKS_URL``；
    2. 参照 collect_sbc / build_rows 写一个 parse_packs，
       产出同样结构的 SbcRow（title / icon_url / coins ...）；
    3. 复用 workbook.write_template 与 uploader.Uploader，
       上架步骤与 SBC 完全一致。

    类目 cid 查实（2026-09-24，gid=1327）：Packs cid = **9629**，新增时可直接用。
    ⚠️ 当时它**本身就是叶子**；2026-10-13 起它底下挂了叶子 **10255 In-Game Packs**。
    拉取 / 改价那一侧要认 `repricer.PACKS_CIDS`（9629 + 叶子），不能再只认 9629。
    用 Uploader(client, cache_dir=..., cid=9629) 即可，其余代码不用改。
    """

    raise NotImplementedError(
        "packs 网址尚未提供。" + ("当前 PACKS_URL 为空。" if not PACKS_URL else f"当前 PACKS_URL={PACKS_URL}")
        + " 已查实 Packs 类目 cid=9629（新增模型用）。"
    )
