"""生成应用图标（PNG + 多尺寸 ICO）。

设计：石墨圆角方块 + 酸柠檬放大镜，镜片内是三条纸白/柠檬数据行。
放大镜表达「从网页里查找、提取结构化数据」，配色与主界面一致。
同时写入根目录 assets/ 与主题目录 assets/theme/，exe、任务栏、
标题栏和安装包共用同一枚图标。

只用 Pillow，不是运行时依赖；改了设计重新执行：
    python tools/make_icon.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
THEME = ASSETS / "theme"

S = 2048               # 超采样画布
K = S / 1024           # 以 1024 设计稿为基准的缩放系数

TOP = (27, 30, 23)        # 石墨渐变起点
BOTTOM = (7, 8, 6)        # 石墨渐变终点
BORDER = (58, 60, 52, 255)
LIME = (217, 242, 75, 255)
PAPER = (242, 243, 235, 255)
DARK = (10, 11, 8, 255)


def vertical_gradient(
    size: int, top: tuple[int, int, int], bottom: tuple[int, int, int]
) -> Image.Image:
    column = Image.new("RGB", (1, size))
    pixels = column.load()
    for y in range(size):
        t = y / max(1, size - 1)
        pixels[0, y] = tuple(
            round(top[i] + (bottom[i] - top[i]) * t) for i in range(3)
        )
    return column.resize((size, size))


def build_master() -> Image.Image:
    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # 圆角方块背景
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, S - 1, S - 1], radius=int(228 * K), fill=255
    )
    canvas.paste(vertical_gradient(S, TOP, BOTTOM).convert("RGBA"), (0, 0), mask)

    draw = ImageDraw.Draw(canvas)
    # 细边框：让深色图标在深色任务栏上仍有轮廓
    draw.rounded_rectangle(
        [int(4 * K), int(4 * K), int(1020 * K), int(1020 * K)],
        radius=int(224 * K),
        outline=BORDER,
        width=int(3 * K),
    )

    # 镜片内部：比背景稍暗，给数据行留出对比
    lens_cx, lens_cy, lens_r = 414 * K, 390 * K, 252 * K
    ring_w = int(68 * K)
    draw.ellipse(
        [
            lens_cx - (lens_r - ring_w / 2),
            lens_cy - (lens_r - ring_w / 2),
            lens_cx + (lens_r - ring_w / 2),
            lens_cy + (lens_r - ring_w / 2),
        ],
        fill=DARK,
    )

    # 放大镜手柄：先画，镜框会盖住接口
    handle_w = int(94 * K)
    start = (int(583 * K), int(559 * K))
    end = (int(812 * K), int(792 * K))
    draw.line([start, end], fill=LIME, width=handle_w)
    cap = handle_w / 2
    for x, y in (start, end):
        draw.ellipse([x - cap, y - cap, x + cap, y + cap], fill=LIME)

    # 镜片数据行：最后一条用柠檬色，强调「提取结果」
    bars = [
        (292, 318, 196, PAPER),
        (292, 394, 158, PAPER),
        (292, 470, 112, LIME),
    ]
    for x, y, width, color in bars:
        draw.rounded_rectangle(
            [x * K, y * K, (x + width) * K, (y + 28) * K],
            radius=14 * K,
            fill=color,
        )

    # 镜框压在数据行外侧，形成完整的放大镜轮廓
    draw.ellipse(
        [lens_cx - lens_r, lens_cy - lens_r, lens_cx + lens_r, lens_cy + lens_r],
        outline=LIME,
        width=ring_w,
    )

    return canvas.resize((1024, 1024), Image.LANCZOS)


def save_variants(master: Image.Image, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    master.resize((256, 256), Image.LANCZOS).save(folder / "app.png")
    master.resize((48, 48), Image.LANCZOS).save(folder / "app-48.png")
    master.save(
        folder / "app.ico",
        format="ICO",
        sizes=[
            (16, 16), (24, 24), (32, 32),
            (48, 48), (64, 64), (128, 128), (256, 256),
        ],
    )


def main() -> None:
    master = build_master()
    save_variants(master, ASSETS)
    save_variants(master, THEME)
    print(f"PNG: {ASSETS / 'app.png'}")
    print(f"ICO: {THEME / 'app.ico'}")


if __name__ == "__main__":
    main()
