"""把立绘裁成主视觉黑条的虚化底图。

用法（项目根目录）::

    python tools/make_hero_backdrop.py
    python tools/make_hero_backdrop.py --source design/source/hero-source.png

生成 ``assets/theme/hero-blur.png``（1280×156）。图片由 ``crawler/ui/app.py``
贴在主视觉画布最底层，铺满整条黑带：半透明、上下柔化，左侧略淡保证标题可读，
发梢留一道很淡的酸柠边光。原图放在 ``design/source/``（不进仓库）。
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageEnhance, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SOURCE = ROOT / "design" / "source" / "hero-source.png"
DEFAULT_OUT = ROOT / "assets" / "theme" / "hero-blur.png"

WIDTH, HEIGHT = 1280, 156
BG = (11, 13, 9)            # 与主视觉画布底色一致，贴上去看不出接缝
ACCENT = (217, 242, 75)     # 酸柠，只用在发梢边光

FACE_SRC = (672, 300)       # 原图里双眼中心
EYE_Y = 62                  # 成图里眼睛落在的高度
BLUR = 5
EXPOSURE = 0.82
RIM = 0.55


def alpha_at(x: int) -> float:
    """整条铺满，但左侧压淡、脸附近最实、右端略收，文字区才不会被抢。"""
    if x < 260:
        return 0.13 + x / 260 * 0.09
    if x < 760:
        return 0.22 + (x - 260) / 500 * 0.12
    if x < 1040:
        return 0.34
    if x < 1120:
        return 0.34 - (x - 1040) / 80 * 0.08
    return 0.26 - (x - 1120) / 160 * 0.26      # 右端收干净，宽屏不露接缝


def left_shade(band: Image.Image) -> Image.Image:
    """左侧加一层石墨渐隐罩：标题与读数压在最亮处时也能读清。"""
    shade = Image.new("L", (WIDTH, HEIGHT), 0)
    px = shade.load()
    for x in range(440):
        value = int(96 * (1 - x / 440))
        for y in range(HEIGHT):
            px[x, y] = value
    dark = Image.new("RGB", (WIDTH, HEIGHT), BG)
    return Image.composite(dark, band, shade)


def build(source: Path) -> Image.Image:
    src = Image.open(source).convert("RGB")
    scale = WIDTH / src.width
    big = src.resize(
        (WIDTH, int(src.height * scale)), Image.LANCZOS
    )
    top = max(0, int(FACE_SRC[1] * scale) - EYE_Y)
    top = min(top, big.height - HEIGHT)
    sharp = big.crop((0, top, WIDTH, top + HEIGHT))

    band = sharp.filter(ImageFilter.GaussianBlur(BLUR))
    band = ImageEnhance.Color(band).enhance(0.32)
    band = ImageEnhance.Brightness(band).enhance(EXPOSURE)

    arr = np.asarray(band).astype(np.float32)
    yy, xx = np.mgrid[0:HEIGHT, 0:WIDTH]
    cx = int(FACE_SRC[0] * scale)

    # 发梢边光：给暗发做一圈外扩光晕，只留脸右边飘起来的发丝
    hair = sharp.convert("L").point(lambda v: 255 if v < 118 else 0)
    hair = hair.filter(ImageFilter.GaussianBlur(1))
    bloom = hair.filter(ImageFilter.GaussianBlur(7))
    ring = ImageChops.subtract(bloom, hair).filter(ImageFilter.GaussianBlur(2))
    ring = np.asarray(ring).astype(np.float32) / 255.0
    side = np.clip((xx - (cx + 20)) / 240.0, 0, 1)
    arr = arr + np.array(ACCENT, np.float32) * (ring * side * RIM)[..., None]

    band = Image.fromarray(arr.clip(0, 255).astype(np.uint8))

    # 冷调：和石墨底同一色系
    r, g, b = band.split()
    band = Image.merge(
        "RGB",
        (r.point(lambda v: int(v * 0.96)),
         g,
         b.point(lambda v: min(255, int(v * 1.06))),
        ),
    )
    band = left_shade(band)

    # 半透明遮罩：横向按位置给浓度，上下柔化让底图融进黑带
    mask = Image.new("L", (WIDTH, HEIGHT), 0)
    px = mask.load()
    for y in range(HEIGHT):
        if y < 12:
            vfade = y / 12
        elif y > HEIGHT - 24:
            vfade = (HEIGHT - y) / 24
        else:
            vfade = 1.0
        for x in range(WIDTH):
            px[x, y] = int(255 * alpha_at(x) * vfade)

    photo = band.convert("RGBA")
    photo.putalpha(mask)

    panel = Image.new("RGBA", (WIDTH, HEIGHT), BG + (255,))
    return Image.alpha_composite(panel, photo).convert("RGB")


def main() -> None:
    parser = argparse.ArgumentParser(description="生成主视觉虚化底图")
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    if not args.source.is_file():
        raise SystemExit(f"找不到原图：{args.source}")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    image = build(args.source)
    image.save(args.out, optimize=True)
    print(f"{args.out}  {image.width}x{image.height}")


if __name__ == "__main__":
    main()
