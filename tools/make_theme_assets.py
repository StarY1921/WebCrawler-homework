"""生成主题素材：标题区背景、圆形头像。

素材来自用户提供的 AI 生成立绘（design/source/theme-source.png）。
应用图标由 tools/make_icon.py 单独生成，避免被主题素材脚本覆盖。

仅用于本地界面主题，不随 MIT 代码授权；图中包含 DeepSeek 名称/商标元素，
本项目与 DeepSeek 官方无关。

执行：python tools/make_theme_assets.py（需要 Pillow）
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "design" / "source" / "theme-source.png"
OUT = ROOT / "assets" / "theme"

HERO_W, HERO_H = 1280, 210
NAVY_TOP = (6, 22, 42)
NAVY_BOTTOM = (12, 47, 82)
GOLD = (212, 175, 55)
GLOW = (30, 95, 168)

# 大脸：适合标题区；紧脸：适合圆形头像/图标
FACE_WIDE = (620, 0, 1024, 404)
FACE_TIGHT = (690, 10, 1020, 340)


def gradient(size: tuple[int, int], top: tuple, bottom: tuple) -> Image.Image:
    column = Image.new("RGB", (1, size[1]))
    px = column.load()
    for y in range(size[1]):
        t = y / max(1, size[1] - 1)
        px[0, y] = tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
    return column.resize(size)


def feather_mask(
    width: int, height: int, left: int = 0, right: int = 0, top: int = 0, bottom: int = 0
) -> Image.Image:
    """四边渐隐的 alpha 遮罩，让立绘边缘融进深色背景。"""
    mask = Image.new("L", (width, height), 0)
    px = mask.load()
    for x in range(width):
        ax = min(1.0, x / left) if left else 1.0
        if right:
            ax = min(ax, (width - 1 - x) / right)
        for y in range(height):
            ay = min(1.0, y / top) if top else 1.0
            if bottom:
                ay = min(ay, (height - 1 - y) / bottom)
            px[x, y] = int(255 * max(0.0, min(ax, ay)))
    return mask


def build_hero(source: Image.Image) -> Image.Image:
    base = gradient((HERO_W, HERO_H), NAVY_TOP, NAVY_BOTTOM).convert("RGBA")

    glow = Image.new("RGBA", (HERO_W, HERO_H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([930, -150, 1320, 310], fill=GLOW + (110,))
    glow = glow.filter(ImageFilter.GaussianBlur(60))
    base.alpha_composite(glow)

    face = source.crop(FACE_WIDE).resize((HERO_H, HERO_H), Image.LANCZOS).convert("RGBA")
    face.putalpha(feather_mask(HERO_H, HERO_H, left=70, right=36, top=22, bottom=22))
    base.alpha_composite(face, (HERO_W - HERO_H - 22, 0))

    # 左侧压暗，保证标题和说明可读
    shade = Image.new("RGBA", (HERO_W, HERO_H), (0, 0, 0, 0))
    px = shade.load()
    for x in range(HERO_W):
        alpha = int(230 * max(0.0, 1 - x / 960))
        for y in range(HERO_H):
            px[x, y] = (4, 13, 24, alpha)
    base.alpha_composite(shade)

    draw = ImageDraw.Draw(base)
    draw.rectangle([0, HERO_H - 3, HERO_W, HERO_H - 1], fill=GOLD)
    return base


def circular_face(source: Image.Image, size: int) -> Image.Image:
    face = source.crop(FACE_TIGHT).resize((size, size), Image.LANCZOS).convert("RGBA")
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, size - 1, size - 1], fill=255)
    face.putalpha(mask)
    return face


def main() -> None:
    if not SRC.is_file():
        raise SystemExit(f"缺少素材：{SRC}")
    OUT.mkdir(parents=True, exist_ok=True)

    source = Image.open(SRC).convert("RGB")
    print("source", source.size)

    hero = build_hero(source)
    hero.save(OUT / "hero.png")

    avatar = circular_face(source, 256)
    avatar.save(OUT / "avatar.png")

    icon_path = OUT / "app.png"
    if not icon_path.is_file():
        raise SystemExit("缺少主题图标，请先运行 tools/make_icon.py")
    icon = Image.open(icon_path).convert("RGBA")

    preview = Image.new("RGB", (1320, 380), (238, 243, 249))
    preview.paste(hero.convert("RGB"), (20, 20))
    x = 20
    for size in (32, 48, 64, 128, 200):
        badge = icon.resize((size, size), Image.LANCZOS)
        preview.paste(badge, (x, 250 + (200 - size) // 2), badge)
        x += size + 24
    avatar_preview = avatar.resize((120, 120), Image.LANCZOS)
    preview.paste(avatar_preview, (1120, 250), avatar_preview)
    preview.save(ROOT / "docs" / "theme-preview.png")

    print(f"hero:   {OUT / 'hero.png'}")
    print(f"avatar: {OUT / 'avatar.png'}")
    print(f"icon:   {OUT / 'app.ico'}")


if __name__ == "__main__":
    main()
