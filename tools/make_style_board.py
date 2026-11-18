"""生成主题方案对比图（仅用于选型预览，不参与打包）。

方案 A：原创鲸鱼女仆吉祥物 + 海军蓝/金配色
方案 B：社区「鲸鱼娘」立绘 + 海洋蓝配色（立绘仅本地预览，版权归原作者）

执行：python tools/make_style_board.py（需要 Pillow）
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "design" / "source" / "style-options.png"

BG = (238, 243, 249)
CARD = (255, 255, 255)
INK = (15, 37, 64)
MUTED = (91, 112, 137)
GREEN = (22, 163, 74)
AMBER = (180, 120, 10)
GOLD = (212, 175, 55)
LINE = (218, 228, 240)


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = [
        "C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
    ]
    for path in candidates:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


F_TITLE = font(27, True)
F_PANEL = font(16, True)
F_BODY = font(12)
F_SMALL = font(10)
F_HEX = font(9)
F_BADGE = font(10, True)
F_HEAD = font(23, True)
F_SUB = font(11)


def gradient(width: int, height: int, top: tuple, bottom: tuple) -> Image.Image:
    column = Image.new("RGB", (1, height))
    px = column.load()
    for y in range(height):
        t = y / max(1, height - 1)
        px[0, y] = tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
    return column.resize((width, height))


def rounded(img: Image.Image, radius: int) -> Image.Image:
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, img.width - 1, img.height - 1], radius=radius, fill=255
    )
    out = Image.new("RGBA", img.size, (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out


def cover(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    ratio = max(size[0] / img.width, size[1] / img.height)
    resized = img.resize(
        (max(size[0], round(img.width * ratio)), max(size[1], round(img.height * ratio))),
        Image.LANCZOS,
    )
    left = (resized.width - size[0]) // 2
    top = (resized.height - size[1]) // 2
    return resized.crop((left, top, left + size[0], top + size[1]))


def circular(img: Image.Image, size: int) -> Image.Image:
    square = cover(img, (size, size))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, size - 1, size - 1], fill=255)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.paste(square, (0, 0), mask)
    ImageDraw.Draw(out).ellipse(
        [1, 1, size - 2, size - 2], outline=(255, 255, 255, 230), width=4
    )
    return out


def centered_text(draw, box, text, fnt, fill):
    left, top, right, bottom = box
    bbox = draw.textbbox((0, 0), text, font=fnt)
    x = left + (right - left - (bbox[2] - bbox[0])) // 2
    y = top + (bottom - top - (bbox[3] - bbox[1])) // 2 - bbox[1]
    draw.text((x, y), text, font=fnt, fill=fill)


def pill(draw, x, y, text, fg, bg):
    fnt = F_BADGE
    bbox = draw.textbbox((0, 0), text, font=fnt)
    w = bbox[2] - bbox[0] + 22
    h = 22
    draw.rounded_rectangle([x, y, x + w, y + h], radius=11, fill=bg)
    draw.text((x + 11, y + 4), text, font=fnt, fill=fg)
    return w


def draw_panel(
    canvas: Image.Image,
    x: int,
    y: int,
    title: str,
    subtitle: str,
    badge: str,
    badge_fg: tuple,
    badge_bg: tuple,
    avatar: Image.Image,
    header_top: tuple,
    header_bottom: tuple,
    accent: tuple,
    chips: list[tuple[str, tuple]],
    note: str,
) -> None:
    draw = ImageDraw.Draw(canvas)
    w, h = 580, 372

    # 卡片阴影 + 白底
    draw.rounded_rectangle([x + 2, y + 4, x + w + 2, y + h + 4], radius=18, fill=(222, 231, 242))
    draw.rounded_rectangle([x, y, x + w, y + h], radius=18, fill=CARD)
    draw.rounded_rectangle([x, y, x + w, y + h], radius=18, outline=LINE, width=1)

    draw.text((x + 20, y + 16), title, font=F_PANEL, fill=INK)
    pill(draw, x + w - 20 - 64, y + 14, badge, badge_fg, badge_bg)
    draw.text((x + 20, y + 42), subtitle, font=F_BODY, fill=MUTED)

    # 标题区模拟
    hx, hy, hw, hh = x + 20, y + 66, w - 40, 128
    header = rounded(gradient(hw, hh, header_top, header_bottom).convert("RGBA"), 14)
    canvas.paste(header, (hx, hy), header)

    av = avatar.resize((68, 68), Image.LANCZOS)
    canvas.paste(av, (hx + 22, hy + 30), av)
    draw.text((hx + 106, hy + 28), "网页爬虫", font=F_HEAD, fill=(255, 255, 255))
    draw.text(
        (hx + 107, hy + 64),
        "鲸鱼女仆主题 · 配置化采集工具",
        font=F_SUB,
        fill=(170, 197, 224),
    )
    draw.text((hx + hw - 58, hy + 24), "v1.0.0", font=F_SMALL, fill=(140, 172, 202))

    # 金色收边线，模拟女仆装的刺绣镶边
    draw.rectangle([hx + 1, hy + hh - 4, hx + hw - 2, hy + hh - 2], fill=GOLD)

    # 配色
    cx = x + 22
    for label, color in chips:
        draw.rounded_rectangle([cx, y + 212, cx + 36, y + 248], radius=9, fill=color)
        draw.rectangle([cx, y + 212, cx + 36, y + 248], outline=LINE)
        draw.text((cx, y + 254), label, font=F_HEX, fill=MUTED)
        cx += 58

    # 按钮与状态
    by = y + 284
    draw.rounded_rectangle([x + 22, by, x + 22 + 124, by + 40], radius=10, fill=accent)
    centered_text(draw, (x + 22, by, x + 22 + 124, by + 40), "开始抓取", F_BODY, (255, 255, 255))

    draw.rounded_rectangle([x + 158, by, x + 158 + 82, by + 40], radius=10, fill=(231, 238, 249))
    centered_text(draw, (x + 158, by, x + 158 + 82, by + 40), "停止", F_BODY, (60, 78, 99))

    draw.ellipse([x + 266, by + 15, x + 276, by + 25], fill=GREEN)
    draw.text((x + 284, by + 12), "完成：3 条", font=F_BODY, fill=MUTED)

    draw.text((x + 20, y + h - 26), note, font=F_SMALL, fill=MUTED)


def main() -> None:
    mascot = Image.open(ROOT / "assets" / "mascot.png").convert("RGBA")
    portrait = Image.open(ROOT / "design" / "source" / "portrait.png").convert("RGBA")
    hero = Image.open(ROOT / "design" / "source" / "hero.png").convert("RGBA")
    costume = Image.open(ROOT / "design" / "source" / "costume.png").convert("RGBA")

    face = portrait.crop((280, 220, 700, 640))

    canvas = Image.new("RGB", (1240, 800), BG)
    draw = ImageDraw.Draw(canvas)

    draw.text((30, 24), "主题效果对比", font=F_TITLE, fill=INK)
    draw.text(
        (31, 60),
        "同一套界面，只更换标题区、头像与主色；下面是两种方案的模拟效果。",
        font=F_BODY,
        fill=MUTED,
    )

    draw_panel(
        canvas,
        30,
        96,
        "方案 A · 原创鲸鱼女仆",
        "自绘吉祥物：蓝鲸身体、女仆头饰、围裙与金铃，不涉及第三方素材",
        "可分发",
        (22, 120, 60),
        (224, 244, 232),
        circular(mascot, 136),
        (10, 30, 55),
        (22, 72, 118),
        (47, 111, 176),
        [
            ("#0B2545", (11, 37, 69)),
            ("#2F6FB0", (47, 111, 176)),
            ("#3B82F6", (59, 130, 246)),
            ("#F7FAFF", (247, 250, 255)),
            ("#D4AF37", GOLD),
        ],
        "适合：自己用、发给朋友、以后开源",
    )

    draw_panel(
        canvas,
        630,
        96,
        "方案 B · 社区鲸鱼娘立绘",
        "使用现成立绘做头像与标题区背景，效果最接近二次元女仆",
        "仅预览",
        AMBER,
        (253, 243, 224),
        circular(face, 136),
        (8, 26, 52),
        (18, 62, 104),
        (47, 127, 224),
        [
            ("#0A2E5C", (10, 46, 92)),
            ("#1E5FA8", (30, 95, 168)),
            ("#2F7FE0", (47, 127, 224)),
            ("#F5FAFF", (245, 250, 255)),
            ("#D4AF37", GOLD),
        ],
        "注意：立绘版权归原作者，正式使用需取得许可",
    )

    # 找到的素材缩略图
    draw.text(
        (30, 486),
        "找到的素材（版权归原作者，仅作选型参考）",
        font=font(14, True),
        fill=INK,
    )

    thumbs = [
        (portrait.crop((200, 140, 780, 900)), "角色立绘 · 女仆装"),
        (hero, "横版海报 · 蓝发/白鲸耳"),
        (costume, "服装分层设定"),
    ]
    tx = 30
    for img, label in thumbs:
        thumb = cover(img, (250, 150))
        box = rounded(thumb.convert("RGBA"), 10)
        canvas.paste(box, (tx, 516), box)
        draw.rectangle([tx, 516, tx + 250, 666], outline=LINE, width=1)
        draw.text((tx, 674), label, font=F_SMALL, fill=MUTED)
        tx += 270

    draw.text((30, 712), "授权要点：", font=font(12, True), fill=AMBER)
    draw.text(
        (98, 712),
        "仓库代码为 MIT、文档为 CC BY-NC-SA 4.0；第三方素材说明明确「图片不自动纳入上述许可，署名不等于获得复制/再分发授权」。",
        font=F_SMALL,
        fill=MUTED,
    )
    draw.text(
        (30, 736),
        "方案 B 仅建议在本地自用；若要打包分发或商用，需要联系原作者（B 站 ZipZipPipe / 上善无形）取得许可。",
        font=F_SMALL,
        fill=MUTED,
    )
    draw.text(
        (30, 760),
        "方案 A 的吉祥物由本项目自绘，可随代码一起按 MIT 分发。",
        font=F_SMALL,
        fill=MUTED,
    )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(OUT)
    print(f"saved: {OUT}")


if __name__ == "__main__":
    main()
