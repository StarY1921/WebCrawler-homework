"""页面底板装饰：把「纯色底」换成低对比的点阵 / HUD 刻度 / 星轨。

Tk 的 Frame 不能透明，所以做法是把几层容器（窗口底板、主区、标题带、工作区）
换成同色的 Canvas：Canvas 自己画装饰，子控件照常 grid / pack 在它上面。卡片和
面板仍是实底，装饰只出现在卡片之间、页边距和标题带里，不会压到正文。

所有装饰都画成带 ``bd`` 标签的图元，切换样式时整体删掉重画；点阵用「虚线」
一行一个图元，几十个图元就能铺满整个窗口。点阵相对顶层窗口对齐，不同层的
Canvas 画出来是同一张网格。
"""

from __future__ import annotations

import random
import tkinter as tk
import weakref
from typing import Optional

from . import effects
from .theme import (
    ACCENT,
    ACCENT_DIM,
    BACKDROP_DOT,
    BACKDROP_GLOW,
    BACKDROP_LINE,
    BACKDROP_STAR,
    BG,
    BORDER,
    BORDER_STRONG,
)
from .motion import color

PITCH = 24
_REGISTRY: list["weakref.ref[BackdropCanvas]"] = []


def dotted_rows(
    canvas: tk.Canvas,
    width: int,
    height: int,
    origin: tuple[int, int],
    fill: str,
    tags: str | tuple = "bd",
    pitch: int = PITCH,
) -> None:
    """铺点阵：每行一条 1px 虚线（1 实 + pitch-1 空），按全局坐标对齐。"""
    x0 = (-origin[0]) % pitch
    y0 = (-origin[1]) % pitch
    for y in range(y0, height, pitch):
        canvas.create_line(
            x0, y, width, y, fill=fill, dash=(1, pitch - 1), tags=tags,
        )


def brackets(
    canvas: tk.Canvas,
    x1: float, y1: float, x2: float, y2: float,
    arm: int = 14,
    fill: str = BORDER_STRONG,
    tags: str | tuple = "bd",
) -> None:
    """四角的 L 形 HUD 角标。"""
    for cx, cy, sx, sy in (
        (x1, y1, 1, 1), (x2, y1, -1, 1), (x2, y2, -1, -1), (x1, y2, 1, -1),
    ):
        canvas.create_line(
            cx, cy + sy * arm, cx, cy, cx + sx * arm, cy, fill=fill, tags=tags,
        )


def stars(
    canvas: tk.Canvas, width: int, height: int, seed: int, tags: str | tuple = "bd",
) -> None:
    """稀疏星点：种子固定，重画时位置不跳。"""
    rng = random.Random(seed)
    count = max(6, int(width * height / 9000))
    for _ in range(count):
        x, y = rng.randrange(width), rng.randrange(height)
        tone = BACKDROP_STAR if rng.random() < 0.28 else BACKDROP_DOT
        canvas.create_rectangle(x, y, x + 1, y + 1, fill=tone, outline="", tags=tags)


def orbit_rings(
    canvas: tk.Canvas,
    cx: float,
    cy: float,
    radii: tuple[int, ...],
    fill: str = BACKDROP_LINE,
    tags: str | tuple = "bd",
) -> None:
    for index, radius in enumerate(radii):
        canvas.create_oval(
            cx - radius, cy - radius, cx + radius, cy + radius,
            outline=fill, dash=() if index % 2 == 0 else (2, 6), tags=tags,
        )


def glow(
    canvas: tk.Canvas, cx: float, cy: float, rx: float, ry: float, steps: int = 12,
    tags: str | tuple = "bd",
) -> None:
    """径向光晕：同心实心椭圆，颜色逐级靠近光晕色（实底，不是透明度）。

    ``ry`` 不要超过画布高度的一半，否则上下会被裁成一道平边。
    """
    for index in range(steps):
        t = (index + 1) / steps
        k = 1 - index / steps
        canvas.create_oval(
            cx - rx * k, cy - ry * k, cx + rx * k, cy + ry * k,
            fill=color(BG, BACKDROP_GLOW, 0.9 * t), outline="", tags=tags,
        )


def horizon(
    canvas: tk.Canvas, width: int, height: int, style: str, tags: str | tuple = "dots",
) -> None:
    """画布底部的「地平线」：点阵样式是一段向上渐亮的光带，星轨样式是一弯行星弧。"""
    if style == "grid":
        band = 64
        for index in range(band // 4):
            y1 = height - band + index * 4
            canvas.create_rectangle(
                0, y1, width, y1 + 4,
                fill=color(BG, BACKDROP_GLOW, 0.55 * (index + 1) / (band // 4)),
                outline="", tags=tags,
            )
        return
    radius = max(width * 0.9, 600)
    cx, cy = width / 2, height - 54 + radius
    for index in range(10):
        r = radius + (10 - index) * 5
        canvas.create_oval(
            cx - r, cy - r, cx + r, cy + r,
            fill=color(BG, BACKDROP_GLOW, 0.8 * (index + 1) / 10), outline="",
            tags=tags,
        )
    canvas.create_oval(
        cx - radius, cy - radius, cx + radius, cy + radius,
        fill=color(BG, "#000000", 0.6), outline=BACKDROP_STAR, tags=tags,
    )


class BackdropCanvas(tk.Canvas):
    """同色底板 Canvas；``role`` 决定画什么：shell / main / head / content。"""

    def __init__(
        self,
        master: tk.Misc,
        role: str,
        *,
        target: Optional[tk.Misc] = None,
        rule_after: Optional[tk.Misc] = None,
        **kw,
    ) -> None:
        kw.setdefault("bg", BG)
        kw.setdefault("width", 1)
        kw.setdefault("height", 1)
        kw.setdefault("highlightthickness", 0)
        kw.setdefault("bd", 0)
        super().__init__(master, **kw)
        self.role = role
        self.target = target          # shell：要围住的主区
        self.rule_after = rule_after  # main：在这个控件下面画一条分隔线
        self._job: Optional[str] = None
        self._rule_y = 0
        self._size = (0, 0)
        self.bind("<Configure>", self._on_configure)
        _REGISTRY.append(weakref.ref(self))

    # -- 重画调度 ---------------------------------------------------------

    def _on_configure(self, _event=None) -> None:
        size = (self.winfo_width(), self.winfo_height())
        if size == self._size and self.find_withtag("bd"):
            return
        self.schedule()

    def schedule(self) -> None:
        if self._job is None:
            try:
                self._job = self.after(60, self.paint)
            except tk.TclError:
                self._job = None

    def _origin(self) -> tuple[int, int]:
        try:
            top = self.winfo_toplevel()
            return (
                self.winfo_rootx() - top.winfo_rootx(),
                self.winfo_rooty() - top.winfo_rooty(),
            )
        except tk.TclError:
            return (0, 0)

    # -- 绘制 -------------------------------------------------------------

    def paint(self) -> None:
        self._job = None
        try:
            self.delete("bd")
            self.delete("sweep")
            width, height = self.winfo_width(), self.winfo_height()
        except tk.TclError:
            return
        self._size = (width, height)
        style = effects.background()
        if style == "plain" or width < 24 or height < 4:
            return
        origin = self._origin()
        seed = {"shell": 11, "main": 23, "head": 37, "content": 53}.get(self.role, 7)
        if self.role in ("shell", "main", "content"):
            if style == "grid":
                dotted_rows(self, width, height, origin, BACKDROP_DOT)
            else:
                stars(self, width, height, seed)
        if self.role == "shell":
            self._paint_shell(width, height, style)
        elif self.role == "main":
            self._paint_rule(width, style)
        elif self.role == "head":
            self._paint_head(width, height, origin, style)
        self.tag_lower("bd")

    def _paint_shell(self, width: int, height: int, style: str) -> None:
        """窗口底板：页边距里的刻度尺与围住主区的 HUD 角标。"""
        target = self.target
        if target is None:
            return
        try:
            tx, ty = target.winfo_x(), target.winfo_y()
            tw, th = target.winfo_width(), target.winfo_height()
        except tk.TclError:
            return
        if tw < 40 or th < 40:
            return
        origin_x = self._origin()[0]
        # 刻度尺：每 8px 一格，每 64px 一根长刻度，沿主区上下边
        for x in range(tx, tx + tw + 1, 8):
            major = ((x + origin_x - tx) % 64) == 0
            for y0, y1 in ((2, 7 if major else 5), (height - 3, height - (8 if major else 6))):
                self.create_line(
                    x, y0, x, y1, fill=BORDER if major else BACKDROP_LINE, tags="bd",
                )
        brackets(
            self, tx - 8, ty - 7, tx + tw + 8, ty + th + 6,
            arm=16, fill=BORDER_STRONG,
        )

    def _paint_rule(self, width: int, style: str) -> None:
        """标题带与工作区之间的分隔线，两端各一根刻度；运行时扫光走这条线。"""
        anchor = self.rule_after
        if anchor is None:
            return
        try:
            y = anchor.winfo_y() + anchor.winfo_height() + 7
        except tk.TclError:
            return
        self._rule_y = y
        self.create_line(0, y, width, y, fill=BORDER, tags="bd")
        for x in (0, width - 1):
            self.create_line(x, y - 4, x, y + 5, fill=BORDER_STRONG, tags="bd")
        for x in range(0, width, 64):
            self.create_line(x, y - 2, x, y + 3, fill=BORDER, tags="bd")

    def _paint_head(self, width: int, height: int, origin, style: str) -> None:
        """标题带：右侧一团暖色光晕，叠星轨环；点阵样式只铺点阵。"""
        if style == "grid":
            dotted_rows(self, width, height, origin, BACKDROP_DOT)
            glow(self, width * 0.72, height * 0.5, width * 0.2, height * 0.5, steps=10)
            return
        stars(self, width, height, 37)
        cx, cy = width * 0.66, height * 0.5
        glow(self, cx, cy, width * 0.24, height * 0.5)
        orbit_rings(self, cx, cy, (46, 92, 150, 226, 330))
        self.create_oval(
            cx - 4, cy - 4, cx + 4, cy + 4, fill=ACCENT_DIM, outline="", tags="bd",
        )
        self._orbit = (cx, cy, 92, 226)
        for ring, angle in ((92, 0.9), (226, 3.6)):
            self._place_satellite(ring, angle)

    def _place_satellite(self, ring: int, angle: float) -> None:
        import math

        cx, cy = self._orbit[0], self._orbit[1]
        x, y = cx + ring * math.cos(angle), cy + ring * math.sin(angle) * 0.9
        self.create_oval(
            x - 2, y - 2, x + 2, y + 2, fill=ACCENT, outline="",
            tags=("bd", f"sat{ring}"),
        )

    # -- 动态 -------------------------------------------------------------

    def step(self, seconds: float, running: bool) -> None:
        """rich 模式的轻量动画：卫星沿轨道走；运行中扫光沿分隔线走。"""
        import math

        orbit = getattr(self, "_orbit", None)
        if self.role == "head" and orbit and effects.background() == "orbit":
            cx, cy = orbit[0], orbit[1]
            for ring, period, phase in ((92, 40.0, 0.9), (226, 95.0, 3.6)):
                angle = phase + seconds / period * 2 * math.pi
                x, y = cx + ring * math.cos(angle), cy + ring * math.sin(angle) * 0.9
                try:
                    self.coords(f"sat{ring}", x - 2, y - 2, x + 2, y + 2)
                except tk.TclError:
                    return
        if self.role == "main" and self._rule_y:
            self._draw_sweep(seconds if running else None)

    def _draw_sweep(self, seconds: Optional[float], period: float = 2.6) -> None:
        self.delete("sweep")
        if seconds is None or effects.background() == "plain":
            return
        width = self.winfo_width()
        head = ((seconds % period) / period) * (width + 240) - 120
        for offset, shade, span in ((0, ACCENT, 28), (28, ACCENT_DIM, 40), (68, BORDER_STRONG, 52)):
            x2 = head - offset
            x1 = x2 - span
            if x2 < 0 or x1 > width:
                continue
            self.create_line(
                max(0, x1), self._rule_y, min(width, x2), self._rule_y,
                fill=shade, width=2 if offset == 0 else 1, tags="sweep",
            )

    def streak(self, duration: int = 520) -> None:
        """切换页面时从左到右划过一道亮线（rich）。"""
        if not effects.enabled("rich") or not self._rule_y:
            return
        from .motion import Tween, ease_in_out

        def frame(t: float) -> None:
            if t >= 1.0:
                self.delete("sweep")
                return
            self._draw_sweep(t * 2.6)

        Tween(self, duration, frame, ease_in_out, frame_ms=33).start()


def repaint_all() -> None:
    """设置里改了背景样式：所有底板重画。"""
    alive = []
    for ref in _REGISTRY:
        canvas = ref()
        if canvas is None:
            continue
        try:
            if not canvas.winfo_exists():
                continue
        except tk.TclError:
            continue
        alive.append(ref)
        canvas.schedule()
    _REGISTRY[:] = alive
