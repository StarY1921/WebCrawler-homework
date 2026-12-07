"""动效强度与背景样式：界面本地偏好，只影响观感，不影响抓取。

两个偏好都存在 ``settings.json``（不碰 ``sites.yaml``）：

* **动效强度**：``off`` 关闭下面所有「新增」动效；``simple`` 是默认，只做低成本的
  数字滚动、趋势图画入、卡片悬停、页面标题淡入、连线流动；``rich`` 在此之上加
  运行中卡片呼吸、标题带扫光、轨道卫星、抽屉滑入、页标识解码。
* **背景样式**：``plain`` 纯色；``grid`` 点阵 + HUD 角标与刻度；``orbit`` 星点 +
  轨道环与暖色光晕。装饰只画在页面底板与标题带上，卡片仍是实底，不压正文对比度。

系统「减少动画」（以及设置里的「动效：关闭」）永远优先：``level()`` 在
``motion.REDUCED_MOTION`` 为真时一律返回 ``off``。
"""

from __future__ import annotations

import random
import re
import tkinter as tk
from typing import Callable, Optional

from . import motion
from .settings import BACKGROUND_STYLES, EFFECT_LEVELS

_ORDER = {name: index for index, name in enumerate(EFFECT_LEVELS)}
_state = {"level": "simple", "background": "grid"}

_INT_RE = re.compile(r"^\d{1,9}$")
_GLYPHS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


def configure(level: str, background: str) -> None:
    """载入偏好；不认识的取值退回默认，不抛错。"""
    _state["level"] = level if level in EFFECT_LEVELS else "simple"
    _state["background"] = background if background in BACKGROUND_STYLES else "grid"


def preferred_level() -> str:
    """用户在设置里选的强度（不考虑系统减少动画）。"""
    return _state["level"]


def level() -> str:
    """实际生效的强度：系统减少动画时一律是 off。"""
    return "off" if motion.REDUCED_MOTION else _state["level"]


def enabled(minimum: str = "simple") -> bool:
    return _ORDER[level()] >= _ORDER.get(minimum, 1)


def background() -> str:
    return _state["background"]


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------


def parse_int(text: object) -> Optional[int]:
    value = str(text).strip()
    return int(value) if _INT_RE.match(value) else None


class NumberTicker:
    """读数变化时滚动到新值；强度为 off、不是整数或没有旧值时直接写入。"""

    def __init__(self, widget: tk.Misc, var: tk.StringVar) -> None:
        self.widget = widget
        self.var = var
        self._tween: Optional[motion.Tween] = None
        self._target: Optional[str] = None

    def set(self, text: str) -> None:
        animate = enabled("simple")
        if self._tween is not None:
            if animate and text == self._target:
                return
            self._tween.cancel()
            self._tween = None
        current = self.var.get()
        if current == text:
            return
        target = parse_int(text)
        start = parse_int(current)
        if (
            not animate
            or target is None
            or start == target
            or (start is None and current not in ("—", ""))
        ):
            self.var.set(text)
            return
        start = start or 0
        duration = 560 if enabled("rich") else 380

        def frame(t: float) -> None:
            nonlocal current
            value = text if t >= 1.0 else str(round(start + (target - start) * t))
            if value != current:
                self.var.set(value)
                current = value

        def done() -> None:
            self._tween = None

        self._target = text
        self._tween = motion.Tween(
            self.widget, duration, frame, motion.ease_out_expo, done, frame_ms=30,
        )
        self._tween.start()


def fade_label(
    label: tk.Misc, start: str, end: str, duration: int = 240,
) -> Optional[motion.Tween]:
    """文字淡入：前景色从背景色补到目标色（Tk 没有透明度，这是唯一的办法）。"""
    if not enabled("simple"):
        return None

    def frame(t: float) -> None:
        label.configure(fg=motion.color(start, end, t))

    tween = motion.Tween(label, duration, frame, motion.ease_out, frame_ms=30)
    tween.start()
    return tween


def scramble(
    widget: tk.Misc,
    setter: Callable[[str], None],
    final: str,
    duration: int = 360,
) -> Optional[motion.Tween]:
    """拉丁标识「解码」：乱码从左到右逐个落成目标字符。只在 rich 时用。"""
    if not enabled("rich") or not final.strip():
        setter(final)
        return None
    rng = random.Random(len(final))
    positions = [i for i, ch in enumerate(final) if ch.isascii() and ch.isalnum()]

    def frame(t: float) -> None:
        settled = t * len(positions) * 1.35
        chars = list(final)
        for rank, index in enumerate(positions):
            if rank >= settled:
                chars[index] = rng.choice(_GLYPHS)
        setter("".join(chars) if t < 1.0 else final)

    tween = motion.Tween(widget, duration, frame, motion.linear, frame_ms=45)
    tween.start()
    return tween


def bind_card_glow(card: tk.Misc) -> None:
    """卡片悬停描边：simple 提亮一档，rich 补成柠檬色并带渐变。"""
    from .fx import bind_hover
    from .theme import ACCENT_DIM, BORDER, BORDER_STRONG

    setter = getattr(card, "set_border", None)
    if setter is None:
        return
    state: dict = {"tween": None}

    def run(start: str, end: str) -> None:
        if state["tween"] is not None:
            state["tween"].cancel()
            state["tween"] = None
        if not enabled("simple"):
            return
        if not enabled("rich"):
            setter(end)
            return

        def frame(t: float) -> None:
            setter(motion.color(start, end, t))

        state["tween"] = motion.Tween(card, motion.DUR["hover"], frame, frame_ms=30)
        state["tween"].start()

    def enter() -> None:
        run(BORDER, ACCENT_DIM if enabled("rich") else BORDER_STRONG)

    def leave() -> None:
        run(ACCENT_DIM if enabled("rich") else BORDER_STRONG, BORDER)

    bind_hover(card, enter, leave)
