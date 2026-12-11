"""SBC 图标自动修复：把 futbin 抓下来的小图/糊图规整成能直接上架的商品图。

为什么需要
----------
futbin 的图片 CDN 地址**带签名**，``?w=`` 参数改不了（改了就 403），所以：

- SBC set 图最大只有 **138px**；
- 没有独立封面的 SBC 会退化成**球员头像图**，而球员图只有 **60~75px**；
- 更糟的是这些图四周留了大片透明边 —— 实测 ``10.png`` 有效内容只有 86x129，
  ``1000004.png`` 只有 **33x63**（60x83 的画布里真正画了东西的只有这么点）。

后台商品图缩略图按 150~250px 展示，原图直接上架必然发虚。

这个模块做三件事，全部离线、只依赖 Pillow：

1. **裁掉透明边** —— 让有限的像素全部用在主体上（这一步收益最大）；
2. **放大到统一长边**（默认 400px），Lanczos 重采样；
3. **去噪 + 反锐化掩模** —— 压掉放大带出来的模糊与振铃。

最后把主体居中放到正方形透明画布上，让同一批商品图在列表里视觉大小一致。

不改变画面内容与配色，透明背景保持透明。

两层能力
--------
``fix_icon()``
    纯本地，随工具自动跑，默认开启。下载完图标就修复，无需任何外部服务。

AI 精修
    需要 WorkBuddy 会话里的图像能力，见 ``联调/ai_enhance_icons.py``。
    正确顺序是**先跑本地修复、再让 AI 做细节重建**（AI 增强保持分辨率不变，
    所以要先把尺寸放到位）。

命令行
------
    python iconfix.py --raw cache/icons_raw --out cache/icons
    python iconfix.py 某张图.png --out 输出目录
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Callable, Iterable, Optional

from PIL import Image, ImageChops, ImageFilter, ImageStat

# 目标长边。前台缩略图按 150~250px 展示，400px 留了 2 倍余量（高分屏也够清晰），
# 又不至于让 138px 的源图放大到失真。
TARGET_EDGE = 400

# 放大倍数上限。超过这个倍数纯属插值脑补，画质只会更假，不如老实停在原地。
MAX_UPSCALE = 6.0

# 主体四周留白比例（相对画布边长）。太小会贴边，太大主体显小。
MARGIN_RATIO = 0.05

SUPPORTED_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif")


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
def _to_rgba(im: Image.Image) -> Image.Image:
    """统一成 RGBA。``P`` 模式带 tRNS 透明度也能正确转过来。"""

    return im if im.mode == "RGBA" else im.convert("RGBA")


def _fill_transparent(im: Image.Image) -> Image.Image:
    """把**全透明**像素的 RGB 填成主体的平均色。

    为什么要这一步：透明区的 RGB 通常是 0（黑）。放大时 Lanczos 会把邻近的
    黑色混进边缘，主体四周就会出现一圈脏黑边。先把透明区刷成主体平均色，
    再放大，边缘就干净了 —— 比"预乘 alpha 再反预乘"简单得多，纯 PIL 能做。
    """

    alpha = im.getchannel("A")
    lo, _ = alpha.getextrema()
    if lo > 0:
        return im  # 没有全透明像素，不用管

    rgb = im.convert("RGB")
    try:
        avg = tuple(int(round(v)) for v in ImageStat.Stat(rgb, alpha).mean)
    except ZeroDivisionError:  # 整张全透明，没什么好修的
        return im

    solid = Image.new("RGB", im.size, avg)
    opaque = alpha.point(lambda v: 255 if v > 0 else 0)
    filled = Image.composite(rgb, solid, opaque)
    out = filled.convert("RGBA")
    out.putalpha(alpha)
    return out


def _trim(im: Image.Image, pad: int = 2) -> Image.Image:
    """按 alpha 的有效范围裁掉四周透明边，保留 ``pad`` 像素呼吸空间。"""

    box = im.getchannel("A").getbbox()
    if not box:
        return im  # 全透明，原样返回
    left, top, right, bottom = box
    left = max(0, left - pad)
    top = max(0, top - pad)
    right = min(im.width, right + pad)
    bottom = min(im.height, bottom + pad)
    if (left, top, right, bottom) == (0, 0, im.width, im.height):
        return im
    return im.crop((left, top, right, bottom))


def _denoise(im: Image.Image) -> Image.Image:
    """对 RGB 做轻中值滤波，压掉放大后放大的压缩噪点。alpha 不动，避免边缘发毛。"""

    r, g, b, a = im.split()
    rgb = Image.merge("RGB", (r, g, b)).filter(ImageFilter.MedianFilter(size=3))
    r, g, b = rgb.split()
    return Image.merge("RGBA", (r, g, b, a))


def _sharpen(im: Image.Image, *, radius: float = 2.0, percent: int = 135, threshold: int = 2) -> Image.Image:
    """反锐化掩模。同样只作用于 RGB —— 连 alpha 一起锐化会在边缘产生白边/黑边。"""

    r, g, b, a = im.split()
    rgb = Image.merge("RGB", (r, g, b)).filter(
        ImageFilter.UnsharpMask(radius=radius, percent=percent, threshold=threshold)
    )
    r, g, b = rgb.split()
    return Image.merge("RGBA", (r, g, b, a))


def _inner_edge(size: int, margin: float) -> int:
    """画布去掉四周留白之后，主体能占的边长。"""

    return max(1, int(round(size * (1 - 2 * margin))))


def _center_on_canvas(im: Image.Image, size: int) -> Image.Image:
    """把图居中放到 ``size x size`` 的透明画布上。

    只负责摆位置，**不再缩放** —— 缩放比例已经在 ``fix_icon`` 里按
    ``max_upscale`` 定好了，这里再缩一次会把上限架空。
    """

    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.alpha_composite(im, ((size - im.width) // 2, (size - im.height) // 2))
    return canvas


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def fix_icon(
    src: Path,
    dst: Optional[Path] = None,
    *,
    target: int = TARGET_EDGE,
    max_upscale: float = MAX_UPSCALE,
    margin: float = MARGIN_RATIO,
    square: bool = True,
    denoise: bool = True,
    sharpen: bool = True,
    log: Callable[[str], None] = print,
) -> Path:
    """修复一张图标并写到 ``dst``（默认覆盖 ``src``），返回落盘路径。

    幂等：``uploader`` 那边原始下载图单独存在 ``icons_raw``，重复调用始终从
    原始图开始算，不会"修一次糊一次"。
    """

    src = Path(src)
    dst = Path(dst) if dst is not None else src

    with Image.open(src) as raw:
        raw.load()
        im = _to_rgba(raw)

    before = im.size
    im = _trim(im, pad=2)
    trimmed = im.size

    # 目标：让主体长边正好占满画布的有效区（画布边长 - 两侧留白）。
    # 缩小不限（大图该缩就缩），放大封顶在 max_upscale —— 再往上纯属插值脑补。
    inner = _inner_edge(target, margin)
    long_edge = max(im.size)
    factor = inner / long_edge if long_edge else 1.0
    scale = factor if factor <= 1.0 else min(factor, max_upscale)

    note = ""
    if abs(scale - 1.0) > 0.02:
        new_size = (max(1, int(round(im.width * scale))), max(1, int(round(im.height * scale))))
        if scale > 1.0:
            im = _fill_transparent(im)     # 先刷掉透明区的黑，再放大，免得出黑边
        im = im.resize(new_size, Image.LANCZOS)
        if scale > 1.0 and denoise:
            im = _denoise(im)
        note = f"{'放大' if scale > 1.0 else '缩小'} {scale:.2f}x"
    elif factor > max_upscale:
        note = f"源图太小，放大已封顶 {max_upscale:g}x"

    if sharpen:
        im = _sharpen(im)

    im = _center_on_canvas(im, target) if square else im

    dst.parent.mkdir(parents=True, exist_ok=True)
    im.save(dst, format="PNG", optimize=True)

    log(
        f"  {src.name}：{before[0]}x{before[1]} → 裁边后 {trimmed[0]}x{trimmed[1]}"
        f" → {im.width}x{im.height}"
        + (f"（{note}）" if note else "")
    )
    return dst


def fix_all(
    raw_dir: Path,
    out_dir: Path,
    *,
    target: int = TARGET_EDGE,
    overwrite: bool = False,
    log: Callable[[str], None] = print,
) -> dict[str, Path]:
    """把 ``raw_dir`` 里的原始图标全部修复到 ``out_dir``。返回 ``{主干: 成品路径}``。

    默认跳过"已经修过且比原始图新"的文件（按 mtime 判断），重复点按钮不会白干。
    """

    raw_dir = Path(raw_dir)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    done: dict[str, Path] = {}
    for src in sorted(raw_dir.iterdir()):
        if not src.is_file() or src.suffix.lower() not in SUPPORTED_EXT:
            continue
        dst = out_dir / f"{src.stem}.png"
        if not overwrite and dst.is_file() and dst.stat().st_mtime >= src.stat().st_mtime:
            done[src.stem] = dst
            log(f"  {src.name}：已修复过，跳过")
            continue
        try:
            done[src.stem] = fix_icon(src, dst, target=target, log=log)
        except Exception as exc:  # 一张坏图不该中断整批
            log(f"  {src.name}：修复失败（{exc}）")
    return done


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="SBC 图标自动修复（离线，基于 Pillow）")
    parser.add_argument("paths", nargs="*", help="要修复的图片；目录会被展开")
    parser.add_argument("--raw", help="原始图标目录（批量模式）")
    parser.add_argument("--out", help="输出目录；单文件模式默认覆盖原文件")
    parser.add_argument("--target", type=int, default=TARGET_EDGE, help=f"目标长边，默认 {TARGET_EDGE}")
    parser.add_argument("--overwrite", action="store_true", help="批量模式下连已修复过的也重做")
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.raw:
        out = Path(args.out) if args.out else Path(args.raw).parent / "icons"
        print(f"批量修复：{args.raw} → {out}")
        done = fix_all(Path(args.raw), out, target=args.target, overwrite=args.overwrite)
        print(f"完成：{len(done)} 张")
        return 0

    if not args.paths:
        parser.print_help()
        return 2

    files: list[Path] = []
    for item in args.paths:
        p = Path(item)
        if p.is_dir():
            files += [q for q in sorted(p.iterdir()) if q.suffix.lower() in SUPPORTED_EXT]
        else:
            files.append(p)

    for f in files:
        dst = None
        if args.out:
            dst = Path(args.out) / f"{f.stem}.png"
        fix_icon(f, dst, target=args.target)
    print(f"完成：{len(files)} 张")
    return 0


if __name__ == "__main__":
    sys.exit(main())
