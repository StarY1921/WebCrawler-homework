"""原生启动场景。构建时的首帧和 Tk 动效共享同一套坐标与字形。"""
from __future__ import annotations

import math
import tkinter as tk
from pathlib import Path
from typing import Optional

from .motion import REDUCED_MOTION, Tween, clamp, color, ease_in_out

WIDTH, HEIGHT = 760, 412
# 固定品牌色，与解压阶段的静态首帧保持一致，不受界面字号缩放影响。
_INK = "#101213"
_PANEL = "#191c1e"
_LINE = "#393e40"
_WHITE = "#f1f2ed"
_LIME = "#e2fc45"
_LIGHT = "#a4acaf"
_MONO = ("Consolas", -12)
_DISPLAY = ("Arial Black", -55)
_STEPS = ("启动采集工作台", "准备界面", "即将就绪", "工作台已就绪")


def _terrain() -> list[list[float]]:
    """等距投影采样。相邻行的峰线来自同一高度场，近处遮住远处。"""
    lines = []
    for row in range(49):
        v = row / 48
        line = []
        for col in range(73):
            u = col / 72
            # 三个峰以低幅起伏相连，边缘逐渐归零。
            z = (117 * math.exp(-((u - .54) ** 2 * 26 + (v - .44) ** 2 * 19))
                 + 65 * math.exp(-((u - .21) ** 2 * 55 + (v - .7) ** 2 * 43))
                 + 80 * math.exp(-((u - .86) ** 2 * 51 + (v - .22) ** 2 * 34)))
            z += (math.sin(22 * u + 11 * v) * 8 + math.cos(36 * u - 14 * v) * 5
                  + math.sin(55 * u + 26 * v) * 2) * math.sin(math.pi * v) * math.sin(math.pi * u)
            line.extend((544 + (u - v) * 178, 154 + (u + v) * 81 - z))
        lines.append(line)
    return lines


class StartupScreen(tk.Toplevel):
    """进度只表示过渡动画。点击或 Esc 可立即进入已装配的主窗口。"""

    def __init__(self, master: tk.Misc, base_dir: Path, bundled_dir: Optional[Path],
                 duration: int = 850) -> None:
        super().__init__(master)
        self.withdraw()
        self.overrideredirect(True)
        self.configure(bg=_INK)
        self.attributes("-topmost", True)
        self._duration = max(0, duration)
        self._progress_tween = self._fade_tween = self._finish_job = None
        self._finished = False
        x = max(0, (self.winfo_screenwidth() - WIDTH) // 2)
        y = max(0, (self.winfo_screenheight() - HEIGHT) // 2)
        self.geometry(f"{WIDTH}x{HEIGHT}+{x}+{y}")
        self._canvas = tk.Canvas(self, width=WIDTH, height=HEIGHT, bg=_INK, highlightthickness=0, bd=0)
        self._canvas.pack(fill="both", expand=True)
        self._draw()
        self._on_progress(0)
        self.bind("<Escape>", lambda _: self._finish())
        self.bind("<Button-1>", lambda _: self._finish())

    def _draw(self):
        c = self._canvas

        def label(x, y, text, fill=_LIGHT, font=_MONO, anchor="w"):
            return c.create_text(x, y, text=text, fill=fill, font=font, anchor=anchor)

        # 台标、坐标线和标尺。
        for i in range(3):
            x = 33 + i * 10
            c.create_polygon(x, 44, x + 8, 26, x + 15, 26, x + 7, 44, fill=_LIME)
        label(82, 35, "DATA COLLECTION", _WHITE, ("Consolas", -14, "bold"))
        c.create_line(219, 35, 570, 35, fill=_LINE)
        label(728, 35, "LOCAL   /   NODE 01", _WHITE, anchor="e")
        for x in range(367, 731, 22):
            for y in range(64, 330, 22):
                c.create_line(x, y, x + 1, y, fill="#44494a")
        for x, y in ((368, 64), (720, 64), (368, 328), (720, 328)):
            c.create_line(x - 5, y, x + 5, y, fill=_LIGHT)
            c.create_line(x, y - 5, x, y + 5, fill=_LIGHT)
        for i in range(15):
            x = 34 + i * 5
            c.create_line(x, 91, x + 4, 84, fill=_LINE, width=2)
        label(30, 130, "WEB", _WHITE, _DISPLAY)
        label(30, 192, "CRAWLER", _WHITE, _DISPLAY)
        c.create_rectangle(35, 242, 40, 264, fill=_LIME, outline="")
        label(54, 253, "网页采集工作台", _WHITE, ("Microsoft YaHei UI", -19, "bold"))
        label(34, 319, "WC    /    COLLECTION SYSTEM", _LIGHT)
        # 将地形轮廓保留在画布上。每帧只更新扫过的切片。
        terrain = _terrain()
        for offset in (15, 8):
            c.create_line(366, 235 + offset, 544, 316 + offset, 722, 235 + offset,
                          fill=_LINE if offset == 15 else "#545a58")
        c.create_polygon(366, 235, 544, 154, 722, 235, 544, 316, fill="#282b2d")
        self._slices = []
        for i, line in enumerate(terrain):
            shade = color("#2a2e2f", _INK, i / 48)
            edge = color("#505956", "#98a09c", math.sin(i / 48 * math.pi))
            c.create_polygon(*line, 544, 316, 366, 235, fill=shade, outline="")
            item = c.create_line(*line, fill=edge, tags="scan")
            self._slices.append((item, edge))
        c.create_line(366, 235, 544, 316, 722, 235, fill="#838d88")
        for x, y in ((366, 235), (544, 316), (722, 235)):
            c.create_rectangle(x - 2, y - 2, x + 2, y + 2, fill=_LIME, outline="")
        self._hot = set()
        pos = min((y, x) for line in terrain for x, y in zip(line[::2], line[1::2]))
        self._peak = (pos[1], pos[0])
        x, y = self._peak
        c.create_line(x, y - 28, x, y - 4, fill=_LIME, dash=(2, 3))
        c.create_line(x + 8, y - 30, x + 41, y - 30, fill=_LIME)
        label(x + 48, y - 30, "S_01", _LIME)
        c.create_polygon(x, y - 38, x + 8, y - 30, x, y - 22, x - 8, y - 30, fill=_LIME)
        self._ping = c.create_oval(0, 0, 1, 1, outline=_LIME)
        c.create_oval(x - 3, y - 3, x + 3, y + 3, fill=_LIME, outline="")
        # 底栏的刻度对应动效时间，避免伪造实际网络或采集进度。
        c.create_rectangle(0, 350, WIDTH, HEIGHT, fill=_PANEL, outline="")
        c.create_line(0, 350, WIDTH, 350, fill=_LINE)
        self._status = label(34, 380, _STEPS[0], _WHITE, ("Microsoft YaHei UI", -14))
        self._ticks = []
        for i in range(66):
            x = 178 + 7 * i
            self._ticks.append(c.create_rectangle(x, 374, x + 4, 387, fill=_LINE, outline=""))
        self._reading = label(726, 381, "000", _LIME, ("Consolas", -23, "bold"), "e")
        c.create_rectangle(0, 0, WIDTH - 1, HEIGHT - 1, outline=_LINE)
        self._level = 0

    def show(self) -> None:
        self.deiconify()
        self.lift()
        self.update_idletasks()
        self.focus_set()
        self._progress_tween = Tween(self, self._duration, self._on_progress,
                                     ease=ease_in_out, on_done=self._on_progress_done, frame_ms=15)
        self._progress_tween.start()

    def _on_progress(self, t: float) -> None:
        if self._finished:
            return
        t = clamp(t)
        c = self._canvas
        cut = round(14 + t * 31)
        hot = set(range(cut - 4, cut + 3))
        for i in self._hot | hot:
            item, edge = self._slices[i]
            intensity = 1 - abs(cut - i) / 5 if i in hot else 0
            c.itemconfigure(item, fill=color(edge, _LIME, intensity), width=2 if i == cut else 1)
        self._hot = hot
        x, y = self._peak
        pulse = (t * 2) % 1
        radius = 8 + pulse * 40
        c.coords(self._ping, x - radius, y - radius * .45, x + radius, y + radius * .45)
        c.itemconfigure(self._ping, outline=color(_LIME, _INK, pulse))
        count = round(t * len(self._ticks))
        for i in range(min(count, self._level), max(count, self._level)):
            c.itemconfigure(self._ticks[i], fill=_LIME if i < count else _LINE)
        self._level = count
        c.itemconfigure(self._reading, text=f"{round(t * 100):03}%")
        c.itemconfigure(self._status, text=_STEPS[min(3, int(t * 3.15))])

    def _on_progress_done(self) -> None:
        self._finish_job = self.after(45, self._fade_to_main)

    def _fade_to_main(self) -> None:
        self._finish_job = None
        master = self.master
        if REDUCED_MOTION:
            self._finish()
            return

        alpha_ok = True
        try:
            master.attributes("-alpha", 0.0)
            master.deiconify()
            master.update_idletasks()
        except tk.TclError:
            alpha_ok = False

        if not alpha_ok:
            self._finish()
            return
        self._fade_tween = Tween(
            self, 180, self._on_fade, ease=ease_in_out, on_done=self._finish,
        )
        self._fade_tween.start()

    def _on_fade(self, t: float) -> None:
        master = self.master
        try:
            self.attributes("-alpha", max(0.0, 1.0 - t))
            master.attributes("-alpha", max(0.0, min(1.0, t)))
        except tk.TclError:
            pass

    def _finish(self) -> None:
        if self._finished:
            return
        self._finished = True
        master = self.master
        try:
            master.deiconify()
            master.attributes("-alpha", 1.0)
            master.lift()
        except tk.TclError:
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass

    def destroy(self) -> None:
        self._finished = True
        if self._finish_job is not None:
            try:
                self.after_cancel(self._finish_job)
            except tk.TclError:
                pass
            self._finish_job = None
        for tween in (self._progress_tween, self._fade_tween):
            if tween is not None:
                tween.cancel()
        super().destroy()
