"""原创「鲸鱼女仆」吉祥物，用于图标与界面头像。

设计只借鉴公开的"鲸鱼 + 女仆"概念，不复制任何第三方立绘：
圆润的小鲸鱼、白鲸色女仆头饰、蓝白围裙、金色小铃铛、喷水小水花。

输出：
    assets/mascot.png      1024 透明底
    assets/mascot-48.png   48px（标题栏用）

改了配色或造型后执行：python tools/make_mascot.py（需要 Pillow）
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"

S = 2048
K = S / 1024

BODY = (47, 111, 176, 255)
BODY_DARK = (33, 82, 138, 255)
BODY_LIGHT = (86, 156, 220, 255)
WHITE = (250, 253, 255, 255)
WHITE_SHADE = (219, 233, 247, 255)
BOW = (47, 127, 224, 255)
GOLD = (212, 175, 55, 255)
GOLD_DARK = (166, 132, 24, 255)
EYE = (18, 38, 61, 255)
BLUSH = (242, 154, 176, 110)
SPOUT = (150, 210, 250, 230)


def scaled(points):
    return [(x * K, y * K) for x, y in points]


def ellipse(draw: ImageDraw.ImageDraw, box, fill, width=0, outline=None):
    draw.ellipse([box[0] * K, box[1] * K, box[2] * K, box[3] * K],
                 fill=fill, width=int(width * K), outline=outline)


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # ---- 侧鳍（在身体后面）----
    fins = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fins)
    fd.ellipse([150 * K, 610 * K, 340 * K, 740 * K], fill=BODY_DARK)
    fins = fins.rotate(-28, resample=Image.BICUBIC, center=(245 * K, 675 * K))
    canvas.alpha_composite(fins)

    fins_r = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    fr = ImageDraw.Draw(fins_r)
    fr.ellipse([684 * K, 610 * K, 874 * K, 740 * K], fill=BODY_DARK)
    fins_r = fins_r.rotate(28, resample=Image.BICUBIC, center=(779 * K, 675 * K))
    canvas.alpha_composite(fins_r)

    # ---- 身体 ----
    body = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    bd = ImageDraw.Draw(body)
    ellipse(bd, (220, 300, 804, 890), BODY)

    # 底部阴影：模糊后叠加，避免生硬的分界线
    shade = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shade)
    ellipse(sd, (240, 640, 784, 880), BODY_DARK[:3] + (150,))
    shade = shade.filter(ImageFilter.GaussianBlur(50 * K))
    shade.putalpha(shade.getchannel("A").point(lambda a: a * 0.55))
    body.alpha_composite(shade)

    # 左上高光
    gloss = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    gd = ImageDraw.Draw(gloss)
    ellipse(gd, (270, 350, 560, 620), BODY_LIGHT[:3] + (110,))
    gloss = gloss.filter(ImageFilter.GaussianBlur(55 * K))
    body.alpha_composite(gloss)

    # 把阴影/高光裁回身体轮廓内，避免身体外出现一圈灰色光晕
    body_mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(body_mask).ellipse(
        [220 * K, 300 * K, 804 * K, 890 * K], fill=255
    )
    body.putalpha(
        Image.composite(body.getchannel("A"), Image.new("L", (S, S), 0), body_mask)
    )
    canvas.alpha_composite(body)

    draw = ImageDraw.Draw(canvas)

    # ---- 女仆围裙 ----
    draw.polygon(
        scaled([(404, 726), (620, 726), (668, 842), (356, 842)]),
        fill=WHITE,
    )
    # 围裙上沿：一条浅蓝色滚边，和嘴巴拉开距离，避免看起来像白胡子
    draw.rounded_rectangle(
        [398 * K, 716 * K, 626 * K, 736 * K], radius=10 * K, fill=WHITE_SHADE
    )
    # 下摆荷叶边
    for x in range(368, 662, 36):
        ellipse(draw, (x - 21, 818, x + 21, 864), WHITE)
    # 围裙阴影，增加层次
    draw.polygon(
        scaled([(566, 732), (620, 726), (668, 842), (596, 842)]),
        fill=WHITE_SHADE,
    )
    draw.polygon(
        scaled([(404, 726), (620, 726), (660, 828), (364, 828)]),
        fill=WHITE,
    )
    for x in range(368, 662, 36):
        ellipse(draw, (x - 21, 816, x + 21, 862), WHITE)

    # 围裙上的小鲸鱼尾巴刺绣
    draw.arc(
        [470 * K, 756 * K, 528 * K, 806 * K],
        start=200, end=340, fill=BOW, width=int(7 * K),
    )
    draw.arc(
        [486 * K, 742 * K, 544 * K, 792 * K],
        start=200, end=340, fill=BOW, width=int(7 * K),
    )

    # ---- 脸 ----
    for cx in (410, 614):
        ellipse(draw, (cx - 33, 576, cx + 33, 664), EYE)
        ellipse(draw, (cx - 17, 588, cx + 3, 616), WHITE)
        ellipse(draw, (cx + 10, 632, cx + 24, 648), (255, 255, 255, 190))

    for cx in (332, 692):
        ellipse(draw, (cx - 38, 676, cx + 38, 712), BLUSH)

    # 微笑
    draw.arc(
        [486 * K, 652 * K, 538 * K, 686 * K],
        start=15, end=165, fill=EYE, width=int(8 * K),
    )

    # ---- 女仆头饰 ----
    draw.arc(
        [250 * K, 330 * K, 774 * K, 800 * K],
        start=198, end=342, fill=WHITE, width=int(66 * K),
    )

    # 荷叶边：沿头饰外沿一圈小圆
    import math

    for deg in range(200, 341, 9):
        theta = math.radians(deg)
        x = 512 + 262 * math.cos(theta)
        y = 565 + 235 * math.sin(theta)
        ellipse(draw, (x - 23, y - 23, x + 23, y + 23), WHITE)

    # 两侧蝴蝶结
    for cx, sign in ((222, -1), (802, 1)):
        cy = 470
        ellipse(draw, (cx - 66, cy - 40, cx - 6, cy + 40), BOW)
        ellipse(draw, (cx + 6, cy - 40, cx + 66, cy + 40), BOW)
        ellipse(draw, (cx - 24, cy - 24, cx + 24, cy + 24), BOW)
        ellipse(draw, (cx - 12, cy - 12, cx + 12, cy + 12), GOLD)
        # 蝴蝶结的小飘带
        draw.polygon(
            scaled([(cx - 18, cy + 18), (cx + 6, cy + 18), (cx - 6, cy + 78)]),
            fill=BOW,
        )
        draw.polygon(
            scaled([(cx + 8, cy + 18), (cx + 32, cy + 18), (cx + 22, cy + 70)]),
            fill=BOW,
        )

    # 头饰中央的小金铃
    ellipse(draw, (494, 322, 530, 358), GOLD)
    ellipse(draw, (500, 328, 510, 338), (255, 246, 210, 255))
    ellipse(draw, (516, 340, 524, 348), GOLD_DARK)

    # ---- 喷水 ----
    for x, y, r in ((512, 238, 17), (484, 208, 11), (540, 202, 13), (512, 178, 7)):
        ellipse(draw, (x - r, y - r, x + r, y + r), SPOUT)

    # 去掉四周空白并补成正方形，图标里角色才会够大
    bbox = canvas.getbbox()
    if bbox:
        content = canvas.crop(bbox)
        side = int(max(content.size) * 1.10)
        square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        square.alpha_composite(
            content, ((side - content.width) // 2, (side - content.height) // 2)
        )
        canvas = square

    master = canvas.resize((1024, 1024), Image.LANCZOS)
    master.save(ASSETS / "mascot.png")
    master.resize((48, 48), Image.LANCZOS).save(ASSETS / "mascot-48.png")

    # 标题栏用 48px，圆角裁切，带浅色描边
    avatar = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
    avatar.alpha_composite(master.resize((96, 96), Image.LANCZOS))

    preview = Image.new("RGB", (900, 260), (238, 243, 249))
    x = 20
    for size in (32, 48, 64, 96, 160):
        img = master.resize((size, size), Image.LANCZOS)
        preview.paste(img, (x, 40 + (160 - size) // 2), img)
        x += size + 24
    preview.save(ROOT / "docs" / "mascot-preview.png")

    print(f"mascot: {ASSETS / 'mascot.png'}")
    print(f"preview: {ROOT / 'docs' / 'mascot-preview.png'}")


if __name__ == "__main__":
    main()
