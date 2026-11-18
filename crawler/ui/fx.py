"""界面动效：全部基于 Tkinter 的 ``after`` 定时器，不引入额外依赖。

明日方舟式的界面靠「克制的动效」建立质感：运行中的呼吸指示灯、
流动并逐格闪亮的分段进度条、悬停时伸长的角标、迷你耗时曲线，
以及卡片逐个「画」出角标的启动效果。
这些都不改变布局，只改变颜色与少量几何，所以不会拖慢抓取线程。
"""

from __future__ import annotations

import math
import tkinter as tk
from typing import Callable, Optional, Sequence

from .theme import (
    ACCENT,
    ACCENT_SOFT,
    ACCENT_SOFT_2,
    BORDER_STRONG,
    CARD,
    FONT_DATA,
    FONT_SMALL,
    LIGHT_BG,
    LIGHT_INK,
    LIGHT_LINE,
    LIGHT_MUTED,
    PAPER_BAR,
    TEXT,
)
from .motion import REDUCED_MOTION, color as lerp_color


def is_descendant(widget: tk.Misc, ancestor: tk.Misc) -> bool:
    """判断控件是否在某个容器内部（悬停时区分「移到子控件」和「真的离开」）。"""
    node: Optional[tk.Misc] = widget
    while node is not None:
        if node is ancestor:
            return True
        node = node.master
    return False


def bind_hover(
    widget: tk.Misc,
    on_enter: Callable[[], None],
    on_leave: Callable[[], None],
) -> None:
    """给容器及其所有子控件绑定悬停回调，移动经过子控件时不会误触离开。"""

    def enter(_event: tk.Event) -> None:
        on_enter()

    def leave(event: tk.Event) -> None:
        x, y = widget.winfo_pointerxy()
        under = widget.winfo_containing(x, y)
        if under is not None and is_descendant(under, widget):
            return
        on_leave()

    def walk(node: tk.Misc) -> None:
        node.bind("<Enter>", enter, add="+")
        node.bind("<Leave>", leave, add="+")
        for child in node.winfo_children():
            walk(child)

    walk(widget)


class SegmentedBar(tk.Canvas):
    """平面分段进度条：确定进度时平滑填充，不确定时高亮段来回流动。

    接口刻意兼容 ttk.Progressbar 的几个调用（configure / cget / start / stop），
    这样 app 里的进度逻辑不用改写。
    """

    def __init__(
        self,
        master: tk.Misc,
        width: int = 110,
        height: int = 8,
        segments: int = 12,
        bg: str = CARD,
        color: str = ACCENT,
        **kwargs: object,
    ) -> None:
        super().__init__(
            master,
            width=width,
            height=height,
            bg=bg,
            highlightthickness=0,
            bd=0,
            **kwargs,
        )
        self._segments = max(4, segments)
        self._mode = "indeterminate"
        self._maximum = 100.0
        self._target = 0.0
        self._shown = 0.0
        self._phase = 0
        self._job: Optional[str] = None
        self._color = color
        # 段位点亮的瞬间闪一下，所有段填满时整条闪一下
        self._last_filled = 0
        self._flash_seg = -1
        self._flash_left = 0
        self._flash_all = 0
        # 被收起 / 隐藏时不空转；重新出现再续上
        self.bind("<Map>", lambda _e: self._ensure_running())
        self._draw()

    # ----- 兼容 Progressbar 的接口 -----

    def configure(self, cnf: Optional[dict] = None, **kwargs: object) -> None:
        mode = kwargs.pop("mode", None)
        maximum = kwargs.pop("maximum", None)
        value = kwargs.pop("value", None)
        if mode is not None:
            self._mode = str(mode)
        if maximum is not None:
            self._maximum = max(1.0, float(maximum))
        if value is not None:
            self._target = max(0.0, min(1.0, float(value) / self._maximum))
            if float(value) == 0.0:
                self._shown = 0.0
                self._last_filled = 0
                self._flash_seg = -1
                self._flash_left = 0
                self._flash_all = 0
            elif REDUCED_MOTION:
                self._shown = self._target
        if cnf or kwargs:
            super().configure(cnf, **kwargs)
        self._draw()
        self._ensure_running()

    config = configure  # noqa: N815 - 与 Tk 的别名保持一致

    def cget(self, key: str) -> object:
        if key == "mode":
            return self._mode
        if key == "value":
            return self._target * self._maximum
        if key == "maximum":
            return self._maximum
        return super().cget(key)

    def start(self, interval: int = 40) -> None:
        """不确定模式：让高亮段一直流动。interval 仅为兼容旧调用。"""
        self._mode = "indeterminate"
        self._ensure_running()

    def stop(self) -> None:
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None

    # ----- 动画 -----

    def _ensure_running(self) -> None:
        if self._job is None and self.winfo_exists() and self.winfo_ismapped():
            self._job = self.after(40, self._step)

    def _step(self) -> None:
        self._job = None
        if not self.winfo_exists() or not self.winfo_ismapped():
            return
        if REDUCED_MOTION:
            self._shown = self._target
            self._last_filled = int(self._target * self._segments)
            self._draw()
            return
        if self._mode == "determinate":
            delta = self._target - self._shown
            if abs(delta) < 0.002:
                if self._shown < 0.999 <= self._target:
                    self._flash_all = 6
                self._shown = self._target
                self._draw()
                return
            self._shown += delta * 0.22
            # 每填满一格闪一次，让进度推进有「咔哒」的读数感
            filled = int(self._shown * self._segments + 1e-6)
            if filled > self._last_filled:
                self._flash_seg = filled - 1
                self._flash_left = 5
            self._last_filled = filled
        else:
            self._phase += 1
        self._draw()
        if self._flash_left > 0:
            self._flash_left -= 1
        if self._flash_all > 0:
            self._flash_all -= 1
        self._ensure_running()

    def _draw(self) -> None:
        if not self.winfo_exists():
            return
        width = max(1, int(self["width"]))
        height = max(1, int(self["height"]))
        self.delete("all")
        slot = width / self._segments
        gap = 3
        bar = max(2.0, slot - gap)
        for index in range(self._segments):
            x = index * slot
            if self._mode == "determinate":
                fill = max(0.0, min(1.0, self._shown * self._segments - index))
                if fill > 0:
                    color = self._color
                    if self._flash_all > 0:
                        color = lerp_color(self._color, TEXT, 0.55)
                    elif self._flash_left > 0 and index == self._flash_seg:
                        color = lerp_color(
                            self._color, TEXT, 0.25 + 0.5 * self._flash_left / 5
                        )
                    self.create_rectangle(
                        x, 0, x + bar * fill, height,
                        fill=color, outline="",
                    )
                if fill < 1.0:
                    self.create_rectangle(
                        x, 0, x + bar, height,
                        fill=BORDER_STRONG, outline="",
                    )
            else:
                head = self._phase % (self._segments + 3)
                if head - 2 <= index <= head:
                    color = self._color
                elif index == head - 3:
                    color = ACCENT_SOFT_2
                else:
                    color = ACCENT_SOFT
                self.create_rectangle(x, 0, x + bar, height, fill=color, outline="")


class Sparkline(tk.Canvas):
    """低开销的柱状迷你曲线：显示最近 N 个采样值，用于吞吐/每页耗时。"""

    def __init__(
        self,
        master: tk.Misc,
        width: int = 220,
        height: int = 34,
        bg: str = CARD,
        color: str = ACCENT,
        limit: int = 40,
        **kwargs: object,
    ) -> None:
        super().__init__(
            master, width=width, height=height, bg=bg,
            highlightthickness=0, bd=0, **kwargs,
        )
        self._color = color
        self._limit = max(8, limit)
        self._values: list[float] = []
        self.bind("<Configure>", lambda _e: self._draw())

    def reset(self) -> None:
        self._values.clear()
        self._draw()

    def push(self, value: float) -> None:
        try:
            number = max(0.0, float(value))
        except (TypeError, ValueError):
            return
        self._values.append(number)
        if len(self._values) > self._limit:
            del self._values[: len(self._values) - self._limit]
        # 不可见时不重绘；重新显示时 <Configure> 会把最新数据补画出来
        if self.winfo_ismapped():
            self._draw()

    def stats(self) -> dict:
        if not self._values:
            return {"count": 0, "last": 0.0, "avg": 0.0, "max": 0.0}
        total = sum(self._values)
        return {
            "count": len(self._values),
            "last": self._values[-1],
            "avg": total / len(self._values),
            "max": max(self._values),
        }

    def _draw(self) -> None:
        if not self.winfo_exists():
            return
        width = max(1, self.winfo_width())
        height = max(1, self.winfo_height())
        self.delete("all")
        # 基线：让空状态也有仪表盘的刻度感
        self.create_line(0, height - 1, width, height - 1, fill=BORDER_STRONG)
        if not self._values:
            return
        top = max(self._values) or 1.0
        slot = width / self._limit
        bar = max(1.0, slot - 2)
        start = self._limit - len(self._values)
        for index, value in enumerate(self._values):
            x = (start + index) * slot
            bar_h = max(1.0, (height - 3) * value / top)
            color = self._color if index == len(self._values) - 1 else lerp_color(
                self._color, self["bg"], 0.55
            )
            self.create_rectangle(
                x, height - 1 - bar_h, x + bar, height - 1,
                fill=color, outline="",
            )


class CompositionChart(tk.Canvas):
    """纸面「运行构成」：列表页 / 详情页 / 写入 / 去重 四条横向刻度。

    读数单位不同，所以不做假漏斗；每一条都按当前最大值等比绘图，
    去重条用灰墨，表示「已提取但未写入」。
    """

    ROWS = ("列表页", "详情页", "写入", "去重")

    def __init__(
        self,
        master: tk.Misc,
        width: int = 220,
        height: int = 76,
        bg: str = LIGHT_BG,
        color: str = PAPER_BAR,
        **kwargs: object,
    ) -> None:
        super().__init__(
            master, width=width, height=height, bg=bg,
            highlightthickness=0, bd=0, **kwargs,
        )
        self._color = color
        self._values = (0, 0, 0, 0)
        self.bind("<Configure>", lambda _e: self._draw())

    def set_values(self, values: Sequence[int]) -> None:
        new_values = tuple(max(0, int(value or 0)) for value in values[:4])
        while len(new_values) < 4:
            new_values += (0,)
        if new_values == self._values:
            return
        self._values = new_values
        if self.winfo_ismapped():
            self._draw()

    def reset(self) -> None:
        self.set_values((0, 0, 0, 0))

    def _draw(self) -> None:
        if not self.winfo_exists():
            return
        width = max(1, self.winfo_width())
        height = max(1, self.winfo_height())
        self.delete("all")
        rows = self.ROWS
        row_h = height / len(rows)
        label_w = 50
        value_w = 30
        track_x0 = label_w + 8
        track_x1 = max(track_x0 + 10, width - value_w - 6)
        maximum = max(self._values) or 1
        for index, (label, value) in enumerate(zip(rows, self._values)):
            center = row_h * index + row_h / 2
            self.create_text(
                0, center, anchor="w", text=label,
                font=FONT_SMALL, fill=LIGHT_MUTED,
            )
            self.create_rectangle(
                track_x0, center - 1, track_x1, center + 1,
                fill=LIGHT_LINE, outline="",
            )
            if value > 0:
                bar_w = max(2, (track_x1 - track_x0) * value / maximum)
                color = LIGHT_MUTED if index == 3 else self._color
                self.create_rectangle(
                    track_x0, center - 3, track_x0 + bar_w, center + 3,
                    fill=color, outline="",
                )
            self.create_text(
                width, center, anchor="e", text=str(value),
                font=FONT_DATA, fill=LIGHT_INK if value else LIGHT_MUTED,
            )


class PulseDot:
    """状态圆点：运行中做平滑的呼吸闪烁，空闲时保持常亮。"""

    def __init__(
        self,
        label: tk.Label,
        color: str = ACCENT,
        dim: str = ACCENT_SOFT_2,
        interval: int = 55,
        frames: int = 34,
    ) -> None:
        self.label = label
        self._color = color
        self._dim = dim
        self._interval = interval
        self._frames = frames
        self._phase = 0
        self._job: Optional[str] = None

    def set_color(self, color: str, dim: str) -> None:
        self._color = color
        self._dim = dim
        if self._job is None:
            self._apply(color)

    def start(self) -> None:
        if REDUCED_MOTION:
            self._apply(self._color)
            return
        if self._job is None and self.label.winfo_exists():
            self._phase = 0
            self._job = self.label.after(self._interval, self._step)

    def stop(self) -> None:
        if self._job is not None:
            try:
                self.label.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None
        self._apply(self._color)

    def _step(self) -> None:
        self._job = None
        if not self.label.winfo_exists():
            return
        self._phase = (self._phase + 1) % self._frames
        wave = (1 - math.cos(2 * math.pi * self._phase / self._frames)) / 2
        self._apply(lerp_color(self._dim, self._color, 0.35 + 0.65 * wave))
        self._job = self.label.after(self._interval, self._step)

    def _apply(self, color: str) -> None:
        try:
            self.label.configure(fg=color)
        except tk.TclError:
            pass


class Typewriter:
    """逐字显示一段小字，用于启动时的副标题。"""

    def __init__(
        self,
        label: tk.Label,
        text: str,
        interval: int = 22,
        cursor: str = "▌",
    ) -> None:
        self.label = label
        self.text = text
        self.interval = interval
        self.cursor = cursor
        self._index = 0
        self._job: Optional[str] = None

    def start(self, delay: int = 120) -> None:
        if REDUCED_MOTION:
            self.label.configure(text=self.text)
            return
        if self._job is None:
            self._job = self.label.after(delay, self._step)

    def _step(self) -> None:
        self._job = None
        if not self.label.winfo_exists():
            return
        self._index += 1
        done = self._index >= len(self.text)
        shown = self.text[: self._index]
        self.label.configure(text=shown if done else shown + self.cursor)
        if not done:
            self._job = self.label.after(self.interval, self._step)
