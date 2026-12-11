"""商品图水印：给拉取下来的商品图叠上 MMOEXP 标识。

为什么需要
----------
后台的商品图要带 MMOEXP 的标识。手工一张张 P 不现实 —— 一次采集动辄上百张，
重新采集一次又全换了，所以做成按钮，和「一键修复图片」并排放在 ④ 上架 里。

水印样式从哪来
--------------
不是拍脑袋定的，是**对用户给的 MMOEXP 官方参考图实测**出来的：

拿 ``assets/watermark_mmoexp.png`` 在参考图上做多尺度模板匹配
（``TM_CCORR_NORMED`` + alpha 掩膜，最佳相似度 0.893），参考图 821×1155 上
水印落在 200×37、左上角 (525, 682)，换算成相对量就是下面那三个比例。

不透明度用两种互相独立的方法各测一遍，都落在 0.52：

① inpaint 反推被水印盖住的底色，再按 ``O = a·C + (1-a)·B`` 解 → 0.523
② 直接扫 alpha，取重建误差最小 → 0.52（0.46~0.58 是平台区，出了这个区间误差陡增）

只依赖 Pillow（与 ``iconfix`` 一致），不引入 numpy / OpenCV。

为什么默认还要描一圈深色边
--------------------------
参考图里水印压在**红色球衣**上，白字很跳。但本工具的商品图是 futbin 拉的
SBC 图标，**四周是透明底**（上架后显示在白底上）。

而"MMOEXP"这几个字是**纯白**的，白色叠在白色上，不管 alpha 调到多少
结果都还是纯白 —— 实测过：照参考图参数直接叠，浅色区域整组字**完全看不见**
（只有那个彩色图形和蓝底小标签还看得见）。

所以默认沿水印的 alpha 描一圈很细的深色边（见 OUTLINE_*），让白字在任何底色
上都读得出来。尺寸、位置、不透明度仍然严格照参考图实测值 —— 描边只解决
"看得见"，不改水印本身。不想要就 ``outline=False``。

⚠️ 2026-10-10 线上事故：描边曾经把水印糊成一块方形底衬
--------------------------------------------------
用户反馈「水印有白色底边」。实测下来不是白色、是**半透明深色方块**：
合成时直接拿"膨胀后的 alpha"当描边，而这份素材是**紧裁**的（内容顶到四边，
logo 与 MMOEXP 之间只有 24px 空档），膨胀半径一开大，整张 476×88 就被铺满 ——
成品贴片的 bbox 里 99.9% 的像素都带 alpha，就是一块方块。

SBC 球员卡的图标**四周是透明底**（实测 Akliouche 300×419，四角 alpha=0，
底部 15% 的不透明率只有 0.111），方块压在透明区上、在后台白底页面里看
就是一块灰白矩形 —— 用户说的"白色底边"是这么来的。

修法：描边只取「向外长出来的那一圈」（膨胀后的 alpha **减掉**原 alpha），
并把半径收到空档的一半以下。详见 :func:`_compose_mark` 与 ``OUTLINE_RATIO``。

按类目分位置
------------
2026-10-10 用户指定「packs 的放这，sbc 的放这」（两张参考截图上画的红框），
所以位置**按类目区分**：SBC 一张口径、Packs 一张口径（见 :class:`Style`）。
两张参考图的大小不一样，所以落位用**中心点**而不是左上角 —— 高矮不同的图
落点才是稳的。

幂等性 —— 调用方必须自己保证
----------------------------
``watermark_file()`` 是「读一张、写一张」，对同一张图**重复调用会叠两次水印**。
所以源图必须是**没加过水印的原始图** —— 本工具里就是 ``cache/icons_raw``，
和「一键修复图片」共用同一套幂等基础（见 ``uploader.Uploader._publish_icon``）。

命令行
------
    python watermark.py cache/icons --out cache/icons
    python watermark.py 某张图.png --out 输出目录
"""

from __future__ import annotations

import argparse
import sys
from functools import lru_cache
from pathlib import Path
from typing import Callable, Iterable, NamedTuple, Optional

from PIL import Image, ImageChops, ImageFilter

# 水印素材。跟着代码走，不依赖用户本机的路径。
ASSET = Path(__file__).resolve().parent / "assets" / "watermark_mmoexp.png"

# ---- 实测几何（相对量，换任何尺寸的图画出来比例都一样） ----
WIDTH_RATIO = 0.2436      # 水印宽 ÷ 图宽
LEFT_RATIO = 0.6395       # 水印左边缘 x ÷ 图宽
TOP_RATIO = 0.5905        # 水印上边缘 y ÷ 图高
# ⚠️ 0.52 是对官方参考图实测出来的（见文件头）。2026-10-10 用户嫌暗，
# 要「再亮一点」—— 同时那块方形底衬也去掉了（底衬一去，整体还会更亮一截），
# 所以这里一次提到 0.72，别再往下调回 0.5x。
OPACITY = 0.72

# ---- 描边（见文件头"为什么默认还要描一圈深色边"） ----
# ⚠️ 这两个值是**实测**标定的，不是手感。两条互相打架的约束：
#   ① 描边必须真的看得见 —— 白底上"MMOEXP"全靠它才读得出来；
#   ② 描边**不能糊成一块实心方块** —— 2026-10-10 的线上事故，见文件头。
# 素材 476px 宽、要缩到 60~97px（约 0.13~0.2x），描边在缩放里会被稀释掉大半；
# 但它是**紧裁**的（内容顶到四边，logo 与 MMOEXP 之间只有 24px 空档），
# 所以半径必须小于空档的一半，否则整块画布被铺满：
#   ratio 0.030（= 14px）→ 贴片 bbox 里 99.9% 的像素都带 alpha（= 一块方块）
#   ratio 0.0084（=  4px）→ 空档、字母内部空隙都还是透明的，白字照样读得出
# 改之前请先跑 联调/test_watermark.py 第 4 节（那节同时钉了"看得见"和"不成块"）。
OUTLINE = True
OUTLINE_RATIO = 0.0084        # 描边粗细 = **素材宽** × 这个值，在素材原始分辨率上算
OUTLINE_OPACITY = 1.00        # 描边的 alpha（会再乘上整体不透明度）
OUTLINE_COLOR = (10, 16, 32)  # 近黑偏冷，比纯黑柔和一点

# 水印宽小于这个像素就没意义了 —— 与其糊一团不如不加，日志里说明。
MIN_LOGO_WIDTH = 16

# ---- 不许切边（2026-10-10 第二个反馈）----
# 「图」和「画面」是两回事：SBC 球员卡是**盾形**，四周一圈透明 ——
# 实测 Intro 那张 1254×1254，画面只占 x152~1102（图宽 76%）。
# 只在**画布**里夹位置是不够的：水印画到 1153，右边 51px 就压在透明区上，
# 后台白底页面里看就是「水印被卡片轮廓切掉一截」。
# 所以落位要再往**内容区**（alpha 有值的那块）里收，并且留一点安全边。
CONTENT_ALPHA_MIN = 24        # alpha 大于这个才算"有画面"（滤掉抗锯齿的半透明边）
EDGE_MARGIN_RATIO = 0.012     # 安全边 = min(图宽, 图高) × 这个
MIN_EDGE_MARGIN = 2


class Style(NamedTuple):
    """一种落位口径：宽占图宽的比 + **中心点**占图宽 / 图高的比。

    为什么用中心点而不是左上角：同一次采集里 300×419、252×366、1254×1254 的图
    都有，按左上角定的话，高矮不同的图水印落点会飘；按中心定，落点是稳的。
    """

    label: str
    width_ratio: float
    center_x: float
    center_y: float


# 数值来自用户 2026-10-10 在两张参考截图上画的红框（见 README「水印位置」）：
#   Packs 参考图 254×364，红框 x141~234 y279~307 → 中心 (0.738, 0.805)，宽 0.366
#   SBC   参考图 259×338，红框 x169~238 y166~192 → 中心 (0.786, 0.530)，宽 0.266
# ⚠️ 改这三个数等于改"水印画在哪"，必须是有意的。
STYLE_SBC = Style("SBC", 0.266, 0.786, 0.530)
STYLE_PACKS = Style("Packs", 0.366, 0.738, 0.805)

SUPPORTED_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")


@lru_cache(maxsize=4)
def load_logo(path: Optional[str] = None) -> Image.Image:
    """读水印素材（RGBA）。带缓存 —— 批量处理上百张时只读一次盘。"""

    target = Path(path) if path else ASSET
    with Image.open(target) as raw:
        raw.load()
        logo = raw if raw.mode == "RGBA" else raw.convert("RGBA")
    return logo


def _with_opacity(logo: Image.Image, opacity: float) -> Image.Image:
    """整体调低 alpha。只动 alpha 通道，颜色不变 —— 这是"半透明水印"该有的做法。

    ⚠️ 不能改用 ``Image.blend`` 或往 RGB 里混白/混黑：那会把 logo 的颜色洗淡，
    看起来像褪色，而参考图里水印的颜色是**饱和**的，只是透过去能看到底图。
    """

    if opacity >= 1.0:
        return logo
    r, g, b, a = logo.split()
    a = a.point(lambda v: max(0, min(255, int(round(v * opacity)))))
    return Image.merge("RGBA", (r, g, b, a))


def logo_size(image_size: tuple[int, int], *,
              width_ratio: float = WIDTH_RATIO) -> tuple[int, int]:
    """这张图上水印应该多大（像素）。"""

    logo = load_logo()
    width = int(round(image_size[0] * width_ratio))
    width = min(width, image_size[0])
    height = max(1, int(round(width * logo.height / logo.width)))
    return width, height


def content_bbox(image: Image.Image) -> Optional[tuple[int, int, int, int]]:
    """图里**真的有画面**的那块（alpha > ``CONTENT_ALPHA_MIN``）。

    SBC 球员卡是盾形、四周一圈透明，这块会比画布小一圈；Packs 封面通常是满的。
    返回 ``None`` 表示"整幅都是画面"（没有 alpha 通道，或全不透明）。

    ⚠️ 用 ``point()`` 而不是 Python 循环 —— 1254×1254 逐像素扫会慢到几秒。
    """

    if "A" not in image.getbands():
        return None
    mask = image.getchannel("A").point(lambda v: 255 if v > CONTENT_ALPHA_MIN else 0)
    box = mask.getbbox()
    if not box:
        return None
    if box == (0, 0, image.width, image.height):
        return None          # 整幅都是画面，不用特殊处理
    return box


def _edge_margin(image_size: tuple[int, int]) -> int:
    return max(MIN_EDGE_MARGIN, int(round(min(image_size) * EDGE_MARGIN_RATIO)))


def _fit_inside(left: int, top: int, size: tuple[int, int],
                image_size: tuple[int, int],
                content: Optional[tuple[int, int, int, int]] = None) -> tuple[int, int]:
    """把左上角夹进"能画的地方" —— 既不越出画布，也不压到透明区。

    ``content`` 是 :func:`content_bbox` 的结果（画面那块）。给了就在它里面再收一圈
    安全边；如果画面那块比水印还小（迷你图），退回整幅画布，宁可贴边也不缩。
    """

    x0, y0, x1, y1 = 0, 0, image_size[0], image_size[1]
    if content is not None:
        x0, y0, x1, y1 = content
        if x1 - x0 < size[0] or y1 - y0 < size[1]:
            x0, y0, x1, y1 = 0, 0, image_size[0], image_size[1]
    m = _edge_margin(image_size)
    x0, y0, x1, y1 = x0 + m, y0 + m, x1 - m, y1 - m
    if x1 <= x0 or y1 <= y0:                      # 图太小，连安全边都留不出
        x0, y0, x1, y1 = 0, 0, image_size[0], image_size[1]
    left = max(x0, min(left, max(x0, x1 - size[0])))
    top = max(y0, min(top, max(y0, y1 - size[1])))
    return left, top


def logo_origin(image_size: tuple[int, int], *, width_ratio: float = WIDTH_RATIO,
                left_ratio: float = LEFT_RATIO, top_ratio: float = TOP_RATIO,
                content: Optional[tuple[int, int, int, int]] = None) -> tuple[int, int]:
    """水印左上角应该落在哪（像素）。越界会被夹回"能画的地方"内。"""

    size = logo_size(image_size, width_ratio=width_ratio)
    left = int(round(image_size[0] * left_ratio))
    top = int(round(image_size[1] * top_ratio))
    return _fit_inside(left, top, size, image_size, content)


def style_origin(image_size: tuple[int, int], style: Style, *,
                 width_ratio: Optional[float] = None,
                 content: Optional[tuple[int, int, int, int]] = None) -> tuple[int, int]:
    """按 :class:`Style` 的**中心点**算左上角（像素）。越界会被夹回"能画的地方"内。"""

    size = logo_size(image_size,
                     width_ratio=style.width_ratio if width_ratio is None else width_ratio)
    left = int(round(image_size[0] * style.center_x - size[0] / 2))
    top = int(round(image_size[1] * style.center_y - size[1] / 2))
    return _fit_inside(left, top, size, image_size, content)


def watermark_box(image: Image.Image, *, style: Optional[Style] = None,
                  width_ratio: float = WIDTH_RATIO,
                  left_ratio: float = LEFT_RATIO, top_ratio: float = TOP_RATIO
                  ) -> tuple[int, int, int, int]:
    """这张图上水印最终落在哪 —— ``(left, top, right, bottom)``。

    **唯一真源**：``apply_watermark`` 和回归测试都走这里，免得"测出来的框"和
    "实际画的地方"对不上（e2e 第一版就是因为两处各算各的，框算错了）。
    """

    wr = style.width_ratio if style is not None else width_ratio
    width, height = logo_size(image.size, width_ratio=wr)
    content = content_bbox(image)
    if style is not None:
        left, top = style_origin(image.size, style, content=content)
    else:
        left, top = logo_origin(image.size, width_ratio=wr, left_ratio=left_ratio,
                                top_ratio=top_ratio, content=content)
    return (left, top, left + width, top + height)


def _compose_mark(mark: Image.Image, *, outline: bool = OUTLINE,
                  outline_ratio: float = OUTLINE_RATIO,
                  outline_opacity: float = OUTLINE_OPACITY,
                  outline_color: tuple[int, int, int] = OUTLINE_COLOR) -> Image.Image:
    """把描边和水印素材合成成一张「带边的水印」。

    ⚠️ 必须在**素材原始分辨率**上做膨胀，不能等缩放完再描边 ——
    缩到 97px 宽之后，"MMOEXP"每个笔画本身就只剩 1~2px，
    在那上面再做 ``MaxFilter`` 只会糊成一团灰雾（试过，白字照样看不见）。
    在 476px 上先描好边、再整体 Lanczos 缩小，边就跟着笔画一起变细，是清晰的。

    ⚠️ 描边只取**向外长出来的那一圈**：``膨胀后 - 原 alpha``。
    2026-10-10 之前的做法是拿"膨胀后的 alpha"直接当描边，那会把字与字之间、
    logo 与文字之间的空隙一起填满；再加上本素材是**紧裁**的（内容顶到四边，
    logo 与 MMOEXP 之间只有 24px 空档），半径一大整张画布就被铺满 ——
    成品就是**一块半透明方形底衬**（见文件头那个事故）。减掉原 alpha 之后，
    只有字形外侧那一圈会被染深色，空隙仍然是透明的。
    """

    if not outline:
        return mark

    grow = max(1, int(round(mark.width * outline_ratio)))
    alpha = mark.getchannel("A")
    ring = ImageChops.subtract(alpha.filter(ImageFilter.MaxFilter(2 * grow + 1)), alpha)
    if outline_opacity < 1.0:
        ring = ring.point(lambda v: max(0, min(255, int(round(v * outline_opacity)))))

    edge = Image.new("RGBA", mark.size, outline_color + (0,))
    edge.putalpha(ring)
    return Image.alpha_composite(edge, mark)


def apply_watermark(
    image: Image.Image,
    *,
    logo: Optional[Image.Image] = None,
    style: Optional[Style] = None,
    opacity: float = OPACITY,
    width_ratio: float = WIDTH_RATIO,
    left_ratio: float = LEFT_RATIO,
    top_ratio: float = TOP_RATIO,
    outline: bool = OUTLINE,
    outline_opacity: float = OUTLINE_OPACITY,
    outline_ratio: float = OUTLINE_RATIO,
    outline_color: tuple[int, int, int] = OUTLINE_COLOR,
    log: Optional[Callable[[str], None]] = None,
) -> Image.Image:
    """在 ``image`` 上叠好水印，返回**新图**（原图不动）。

    ``style`` 给了就按它落位（居中口径，见 :class:`Style`）；没给就按
    ``width_ratio / left_ratio / top_ratio``（左上角口径，官方参考图实测值）。

    纯函数，不碰磁盘 —— 方便单测直接喂内存图。
    """

    base = image if image.mode == "RGBA" else image.convert("RGBA")
    mark = _compose_mark(logo if logo is not None else load_logo(),
                         outline=outline, outline_ratio=outline_ratio,
                         outline_opacity=outline_opacity, outline_color=outline_color)

    wr = style.width_ratio if style is not None else width_ratio
    width, height = logo_size(base.size, width_ratio=wr)
    if width < MIN_LOGO_WIDTH:
        if log:
            log(f"  图太小（{base.width}×{base.height}），水印宽只剩 {width}px，跳过")
        return base.copy()

    # 落位走 watermark_box 这一个真源 —— 它会把水印收进"画面那块"里，
    # 不会压到 SBC 卡四周那圈透明区（压上去看着就像水印被切掉一截）。
    left, top, _, _ = watermark_box(
        base, style=style, width_ratio=width_ratio,
        left_ratio=left_ratio, top_ratio=top_ratio)
    scaled = _with_opacity(mark.resize((width, height), Image.LANCZOS), opacity)

    # 用整幅透明画布承接再整体合成：
    # ⚠️ 这里**不能**把 ``scaled`` 同时当 paste 的掩膜用 —— PIL 的 paste 是按掩膜
    # 做线性混合，alpha 通道会被自己再乘一遍（实测 alpha 128 → 64），等于把
    # 不透明度**平方**了：名义 0.52 实际只有 0.27，水印一直比设计值暗一截
    # （2026-10-10 用户说「再亮一点」的真正根源之一）。不带掩膜整块替换，
    # alpha 原样带过去，再交给 alpha_composite 做正规的 over 合成。
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    layer.paste(scaled, (left, top))
    out = Image.alpha_composite(base, layer)

    if log:
        where = f"（{style.label} 口径）" if style is not None else ""
        log(f"  水印 {width}×{height} @ ({left}, {top}){where}，不透明度 {opacity:.2f}"
            + ("，带描边" if outline else ""))
    return out


def watermark_file(
    src: Path,
    dst: Optional[Path] = None,
    *,
    logo: Optional[Image.Image] = None,
    style: Optional[Style] = None,
    opacity: float = OPACITY,
    width_ratio: float = WIDTH_RATIO,
    left_ratio: float = LEFT_RATIO,
    top_ratio: float = TOP_RATIO,
    outline: bool = OUTLINE,
    log: Optional[Callable[[str], None]] = None,
) -> Path:
    """给一张图片加水印并落盘（``dst`` 默认覆盖 ``src``），返回落盘路径。

    ⚠️ 幂等靠调用方：这里不认识"这图是不是已经加过水印"。
    """

    src = Path(src)
    dst = Path(dst) if dst is not None else src

    with Image.open(src) as raw:
        raw.load()
        source = raw if raw.mode == "RGBA" else raw.convert("RGBA")

    marked = apply_watermark(source, logo=logo, style=style, opacity=opacity,
                             width_ratio=width_ratio, left_ratio=left_ratio,
                             top_ratio=top_ratio, outline=outline, log=log)

    dst.parent.mkdir(parents=True, exist_ok=True)
    marked.save(dst, format="PNG", optimize=True)
    return dst


def watermark_all(
    src_dir: Path,
    out_dir: Path,
    *,
    overwrite: bool = True,
    log: Callable[[str], None] = print,
    **options,
) -> dict[str, Path]:
    """把 ``src_dir`` 里的图全部加上水印写到 ``out_dir``。返回 ``{主干: 成品路径}``。

    与 ``iconfix.fix_all`` 一样按 mtime 判断是否需要重做，一张坏图不中断整批。
    """

    src_dir = Path(src_dir)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    logo = load_logo()
    done: dict[str, Path] = {}
    for src in sorted(src_dir.iterdir()):
        if not src.is_file() or src.suffix.lower() not in SUPPORTED_EXT:
            continue
        dst = out_dir / f"{src.stem}.png"
        if not overwrite and dst.is_file() and dst.stat().st_mtime >= src.stat().st_mtime:
            done[src.stem] = dst
            log(f"  {src.name}：已处理过，跳过")
            continue
        try:
            done[src.stem] = watermark_file(src, dst, logo=logo, log=log, **options)
        except Exception as exc:  # noqa: BLE001 —— 一张坏图不该中断整批
            log(f"  {src.name}：加水印失败（{exc}）")
    return done


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="给商品图加 MMOEXP 水印（离线，基于 Pillow）")
    parser.add_argument("paths", nargs="*", help="要处理的图片；目录会被展开")
    parser.add_argument("--out", help="输出目录；单文件模式默认覆盖原文件")
    parser.add_argument("--logo", help=f"水印素材，默认 {ASSET.name}")
    parser.add_argument("--opacity", type=float, default=OPACITY, help=f"不透明度，默认 {OPACITY}")
    parser.add_argument("--width-ratio", type=float, default=WIDTH_RATIO,
                        help=f"水印宽占图宽的比例，默认 {WIDTH_RATIO}")
    parser.add_argument("--left-ratio", type=float, default=LEFT_RATIO,
                        help=f"水印左边距占比，默认 {LEFT_RATIO}")
    parser.add_argument("--top-ratio", type=float, default=TOP_RATIO,
                        help=f"水印上边距占比，默认 {TOP_RATIO}")
    parser.add_argument("--no-outline", action="store_true",
                        help="不要描边（严格照参考图平贴；浅底上白字会完全看不见）")
    parser.add_argument("--style", choices=("sbc", "packs"),
                        help="按类目落位（见 Style）；不给就用左上角那套实测比例")
    args = parser.parse_args(list(argv) if argv is not None else None)

    logo = load_logo(args.logo) if args.logo else None
    style = {"sbc": STYLE_SBC, "packs": STYLE_PACKS}.get(args.style)
    opts = dict(logo=logo, style=style, opacity=args.opacity, width_ratio=args.width_ratio,
                left_ratio=args.left_ratio, top_ratio=args.top_ratio,
                outline=not args.no_outline)

    files: list[Path] = []
    for item in args.paths:
        p = Path(item)
        if p.is_dir():
            files += [q for q in sorted(p.iterdir()) if q.suffix.lower() in SUPPORTED_EXT]
        else:
            files.append(p)

    if not files:
        parser.print_help()
        return 2

    out_dir = Path(args.out) if args.out else None
    for f in files:
        dst = (out_dir / f"{f.stem}.png") if out_dir else None
        watermark_file(f, dst, log=print, **opts)
    print(f"完成：{len(files)} 张")
    return 0


if __name__ == "__main__":
    sys.exit(main())
