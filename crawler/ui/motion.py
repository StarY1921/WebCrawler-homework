"""全局动效规范：统一时长、曲线与「减少动态效果」开关。

所有动画都从这里取参数，避免按钮 120ms、弹窗 500ms 这种节奏不一致。
时长以毫秒计，数值取自设计规范：

| 类型       | 时长      |
| 按钮反馈   | 100–180   |
| 图标反馈   | 150–220   |
| 悬停过渡   | 180–250   |
| 卡片展开   | 250–350   |
| 弹窗展开   | 280–420   |
| 页面切换   | 300–450   |
| 大型转场   | 400–600   |
"""

from __future__ import annotations

import math
import os
import time
import tkinter as tk
from typing import Callable, Optional

# 统一时长（毫秒）
DUR = {
    "press": 90,
    "icon": 140,
    "hover": 150,
    "card": 190,
    "dialog": 250,
    "page": 240,
    "module": 330,
}

# 帧间隔：120fps。Windows 默认计时器精度约 15.6ms，主窗口启动时会
# 调 timeBeginPeriod(1) 把精度提到 1ms，否则 after(8) 实际只能跑到 ~64fps。
FRAME_MS = 8


def _system_animation_enabled() -> bool:
    """读取 Windows「显示动画」系统设置（SPI_GETANIMATION）。"""
    try:
        import ctypes

        enabled = ctypes.c_int(1)
        ctypes.windll.user32.SystemParametersInfoW(
            72, 0, ctypes.byref(enabled), 0  # SPI_GETANIMATION
        )
        return bool(enabled.value)
    except Exception:  # noqa: BLE001 - 非 Windows 或调用失败时按「允许动画」
        return True


def _reduced_by_env() -> bool:
    flag = os.environ.get("CRAWLER_REDUCED_MOTION", "").strip().lower()
    return flag in ("1", "true", "yes", "on")


def _forced_motion() -> bool:
    """设置面板里选「始终开启动效」时，即使系统关闭动画也照常播放。"""
    flag = os.environ.get("CRAWLER_FORCE_MOTION", "").strip().lower()
    return flag in ("1", "true", "yes", "on")


# 全局开关：系统关闭动画或设置了环境变量时，所有动效退化为瞬时完成。
# 「始终开启」优先于 Windows 的减少动画设置，但尊重显式的减少动画变量。
REDUCED_MOTION = _reduced_by_env() or (
    not _forced_motion() and not _system_animation_enabled()
)


# ---------------------------------------------------------------------------
# 曲线
# ---------------------------------------------------------------------------


def linear(t: float) -> float:
    return t


def ease_out(t: float) -> float:
    """三次缓出：起步快、收尾稳，界面动效的默认选择。"""
    return 1 - (1 - t) ** 3


def ease_in_out(t: float) -> float:
    """S 形曲线，用于转场这类需要两端都柔和的过程。"""
    return 3 * t * t - 2 * t * t * t


def ease_out_back(t: float, tension: float = 0.9) -> float:
    """轻微回弹，只用于按钮释放这类很短的动作。"""
    c = 1 + tension
    return 1 + c * (t - 1) ** 3 + tension * (t - 1) ** 2


def ease_out_quad(t: float) -> float:
    return 1 - (1 - t) ** 2


def ease_out_expo(t: float) -> float:
    """更利落的收尾，适合光线扫过、描边生长这类短动作。"""
    if t >= 1.0:
        return 1.0
    return 1 - pow(2, -10 * t)


# ---------------------------------------------------------------------------
# 补间
# ---------------------------------------------------------------------------


def color(start: str, end: str, t: float) -> str:
    """两个 ``#RRGGBB`` 之间的颜色插值。"""
    t = max(0.0, min(1.0, t))
    a = tuple(int(start[i : i + 2], 16) for i in (1, 3, 5))
    b = tuple(int(end[i : i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


class Tween:
    """基于 ``after`` 的补间句柄：可取消、可重复启动。"""

    def __init__(
        self,
        widget: tk.Misc,
        duration: int,
        on_frame: Callable[[float], None],
        ease: Callable[[float], float] = ease_out,
        on_done: Optional[Callable[[], None]] = None,
        *,
        frame_ms: int = FRAME_MS,
    ) -> None:
        self.widget = widget
        self.duration = max(0, int(duration))
        self.frame_ms = max(1, int(frame_ms))
        self.on_frame = on_frame
        self.ease = ease
        self.on_done = on_done
        self._job: Optional[str] = None
        self._start_at = 0.0

    def start(self) -> None:
        self.cancel()
        if REDUCED_MOTION or self.duration <= 0:
            try:
                self.on_frame(1.0)
            except tk.TclError:
                return
            if self.on_done is not None:
                self.on_done()
            return
        self._start_at = time.perf_counter()
        self._tick()

    def cancel(self) -> None:
        if self._job is not None:
            try:
                self.widget.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None

    def _tick(self) -> None:
        self._job = None
        try:
            if not self.widget.winfo_exists():
                return
        except tk.TclError:
            return
        elapsed = (time.perf_counter() - self._start_at) * 1000
        raw = clamp(elapsed / self.duration)
        try:
            self.on_frame(self.ease(raw))
        except tk.TclError:
            return
        if raw >= 1.0:
            if self.on_done is not None:
                self.on_done()
            return
        remaining = math.ceil(self.duration - elapsed)
        try:
            self._job = self.widget.after(min(self.frame_ms, remaining), self._tick)
        except tk.TclError:
            self._job = None


def animate(
    widget: tk.Misc,
    duration: int,
    on_frame: Callable[[float], None],
    ease: Callable[[float], float] = ease_out,
    on_done: Optional[Callable[[], None]] = None,
) -> Tween:
    tween = Tween(widget, duration, on_frame, ease, on_done)
    tween.start()
    return tween


def wave(seconds: float, period: float, low: float = 0.0, high: float = 1.0) -> float:
    """缓慢的余弦波，用于呼吸灯 / 环境光这类低频率动效。"""
    phase = (seconds / period) % 1.0
    return low + (high - low) * (0.5 - 0.5 * math.cos(2 * math.pi * phase))


def animate_window(win: tk.Misc) -> None:
    """Toplevel 的淡入淡出：打开时轻微提亮，关闭时先淡出再销毁。

    通过替换实例上的 ``destroy``，让对话框里原有的 ``self.destroy()``
    自动走平滑关闭，不用逐个改调用点。
    """
    if REDUCED_MOTION:
        return
    try:
        win.attributes("-alpha", 0.86)
    except tk.TclError:
        return

    def fade_in(t: float) -> None:
        try:
            win.attributes("-alpha", 0.86 + 0.14 * t)
        except tk.TclError:
            pass

    Tween(win, DUR["dialog"], fade_in).start()

    original = win.destroy
    state = {"closing": False}

    def closing() -> None:
        if state["closing"]:
            return
        state["closing"] = True

        def frame(t: float) -> None:
            try:
                win.attributes("-alpha", 1.0 - 0.18 * t)
            except tk.TclError:
                pass

        def done() -> None:
            try:
                original()
            except tk.TclError:
                pass

        Tween(win, 120, frame, on_done=done).start()

    win.destroy = closing  # type: ignore[assignment]
    try:
        win.protocol("WM_DELETE_WINDOW", closing)
    except tk.TclError:
        pass
