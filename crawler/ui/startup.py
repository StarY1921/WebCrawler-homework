"""原生启动场景。构建时的首帧和 Tk 动效共享同一套坐标与字形。"""
from __future__ import annotations

import math
import tkinter as tk
from pathlib import Path
from typing import Optional

from .motion import REDUCED_MOTION, Tween, clamp, color, ease_in_out

WIDTH, HEIGHT = 760, 412
# 固定品牌色，与解压阶段的静态首帧保持一致，不受界面字号缩放影响。
_INK = "#191a1b"
_WHITE = "#f2f2ef"
_SIGNAL = "#fffa00"
_MONO = ("Consolas", -12)
_DISPLAY = ("Arial Black", -55)
_STEPS = ("启动采集工作台", "准备界面", "即将就绪", "工作台已就绪")


def _terrain() -> list[list[tuple[float, float, float]]]:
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
            line.append((544 + (u - v) * 178, 154 + (u + v) * 81, z))
        lines.append(line)
    return lines


class StartupScreen(tk.Toplevel):
    """进度只表示过渡动画。点击或 Esc 可立即进入已装配的主窗口。"""

    def __init__(self, master: tk.Misc, base_dir: Path, bundled_dir: Optional[Path],
                 duration: int = 850) -> None:
        super().__init__(master)
        self.withdraw()
        self.overrideredirect(True)
        self.configure(bg=_WHITE)
        self.attributes("-topmost", True)
        self._duration = max(0, duration)
        self._progress_tween = self._fade_tween = self._finish_job = None
        self._finished = False
        x = max(0, (self.winfo_screenwidth() - WIDTH) // 2)
        y = max(0, (self.winfo_screenheight() - HEIGHT) // 2)
        self.geometry(f"{WIDTH}x{HEIGHT}+{x}+{y}")
        self._canvas = tk.Canvas(self, width=WIDTH, height=HEIGHT, bg=_WHITE, highlightthickness=0, bd=0)
        self._canvas.pack(fill="both", expand=True)
        self._draw()
        self._on_progress(0)
        self.bind("<Escape>", lambda _: self._finish())
        self.bind("<Button-1>", lambda _: self._finish())

    def _draw(self):
        c = self._canvas

        def label(x, y, text, fill=_INK, font=_MONO, anchor="w"):
            return c.create_text(x, y, text=text, fill=fill, font=font, anchor=anchor)

        # 图版底层。斜切色带穿过整张图，地形和标尺压在它上面。
        c.create_polygon(546, 0, 680, 0, 505, 348, 371, 348, fill=_SIGNAL)
        c.create_polygon(686, 0, 692, 0, 517, 348, 511, 348, fill=_SIGNAL)
        self._glints = [
            c.create_polygon(0, 0, 1, 1, 1, 0, fill=fill)
            for fill in ("#fffca0", _WHITE)
        ]
        for x in range(366, 724, 16):
            for y in range(24, 331, 16):
                if not 545 < x + y * .503 < 692:
                    c.create_line(x, y, x + 1, y, fill="#babbb8")
        for x, y in ((366, 40), (718, 40), (366, 320), (718, 320)):
            c.create_line(x - 5, y, x + 5, y, fill=_INK)
            c.create_line(x, y - 5, x, y + 5, fill=_INK)
        for i in range(31):
            y = 60 + i * 8
            c.create_line(727 if i % 5 else 721, y, 731, y, fill="#949492")

        # 左侧字标、索引与套印线。
        for i in range(3):
            x = 33 + i * 10
            c.create_polygon(x, 45, x + 8, 27, x + 15, 27, x + 7, 45, fill=_INK)
        label(81, 36, "DATA COLLECTION", font=("Consolas", -14, "bold"))
        c.create_line(32, 61, 325, 61, fill="#b7b8b5")
        label(325, 36, "[ 01 ]", anchor="e")
        label(27, 121, "WEB", font=_DISPLAY)
        label(27, 179, "CRAWLER", font=_DISPLAY)
        c.create_rectangle(33, 230, 40, 250, fill=_INK, outline="")
        label(53, 239, "网页采集工作台", font=("Microsoft YaHei UI", -19, "bold"))
        for i in range(16):
            x = 33 + i * 5
            c.create_line(x, 321, x + 5, 312, fill=_INK, width=2)
        label(129, 316, "LOCAL  /  WORKSTATION", "#60615e")

        # 两层投影底座，斜向扫线沿数据切片行进。前侧切片自然遮挡后侧。
        for d in (15, 8):
            c.create_line(366, 235 + d, 544, 316 + d, 722, 235 + d, fill="#777872")
        c.create_polygon(366, 235, 544, 154, 722, 235, 544, 316, fill=_INK)
        self._slices = []
        terrain = _terrain()
        for i, line in enumerate(terrain):
            shade = color("#454648", "#141516", i / 48)
            edge = color("#626367", "#d7d7d4", math.sin(i / 48 * math.pi))
            face = c.create_polygon(0, 0, 0, 0, 0, 0, fill=shade, outline="")
            ridge = c.create_line(0, 0, 0, 0, fill=edge, tags="scan")
            self._slices.append((line, face, ridge, edge))
        c.create_line(366, 235, 544, 316, 722, 235, fill=_INK, width=2)
        for x, y in ((366, 235), (544, 316), (722, 235)):
            c.create_rectangle(x - 3, y - 3, x + 3, y + 3, fill=_INK, outline="")
        self._hot = set()
        self._height = None
        self._peak = max((p for line in terrain for p in line), key=lambda p: p[2] - p[1])
        self._mast = c.create_line(0, 0, 1, 1, fill=_INK, dash=(3, 2))
        self._flag = c.create_polygon(0, 0, 1, 1, 1, 0, fill=_INK)
        self._node = label(0, 0, "S_01", _WHITE, ("Consolas", -12, "bold"))
        self._ping = c.create_oval(0, 0, 1, 1, outline=_INK)
        self._target = c.create_polygon(0, 0, 1, 1, 1, 0, fill=_SIGNAL, outline=_INK, width=2)

        # 读数是启动过渡时间，和采集任务的实际进度分开。
        c.create_rectangle(0, 348, WIDTH, HEIGHT, fill=_INK, outline="")
        self._status = label(33, 379, _STEPS[0], _WHITE, ("Microsoft YaHei UI", -14, "bold"))
        for x in range(176, 637, 10):
            c.create_line(x, 389, x, 394 if (x - 176) % 50 == 0 else 391, fill="#777878")
        c.create_rectangle(176, 377, 636, 381, fill="#4a4b4b", outline="")
        self._bar = c.create_rectangle(0, 0, 1, 1, fill=_SIGNAL, outline="")
        self._cursor = c.create_polygon(0, 0, 1, 1, 1, 0, fill=_SIGNAL)
        self._reading = label(728, 379, "000%", _SIGNAL, ("Consolas", -24, "bold"), "e")
        c.addtag_withtag("reading", self._reading)
        c.create_rectangle(0, 0, WIDTH - 1, HEIGHT - 1, outline=_INK)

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
        # 两道反光沿斜带上行，放在山体后方，不扫过字标。
        for item, offset, width in zip(self._glints, (0, 36), (28, 4)):
            y = 350 + offset - 425 * t
            x = 546 - 175 * y / 348
            dx = 175 * width / 348
            c.coords(item, x, y, x + 134, y, x + 134 - dx, y + width, x - dx, y + width)
        # 先抬升地形，再锁定峰顶。按绝对时间重算，跳帧和倒放都能复现。
        height = .68 + .32 * ease_in_out(min(1, t / .61))
        cut = round(6 + 42 * min(1, t / .85))
        hot = set(range(cut - 5, min(cut + 2, len(self._slices))))
        if self._height != height:
            for line, face, ridge, _ in self._slices:
                coords = [v for x, y, z in line for v in (x, y - z * height)]
                c.coords(face, *coords, 544, 316, 366, 235)
                c.coords(ridge, *coords)
            self._height = height
        for i in self._hot | hot:
            _, _, item, edge = self._slices[i]
            intensity = (1 - abs(cut - i) / 6) * clamp((1 - t) / .15) if i in hot else 0
            c.itemconfigure(item, fill=color(edge, _SIGNAL, intensity), width=2 if intensity > .9 else 1)
        self._hot = hot
        x, base, z = self._peak
        y = base - z * height
        c.coords(self._mast, x, y - 4, x, y - 46)
        c.coords(self._flag, x, y - 46, x + 53, y - 46, x + 43, y - 26, x, y - 26)
        c.coords(self._node, x + 8, y - 36)
        pulse = clamp((t - .27) / .58)
        radius = 7 + pulse * 49
        c.coords(self._ping, x - radius, y - radius * .47, x + radius, y + radius * .47)
        c.itemconfigure(self._ping, state="normal" if 0 < pulse < 1 else "hidden",
                        outline=color(_INK, _SIGNAL, pulse))
        d = 6 + 4 * math.sin(math.pi * pulse)
        c.coords(self._target, x, y - d, x + d, y, x, y + d, x - d, y)
        pos = 176 + round(460 * t)
        c.coords(self._bar, 176, 377, pos, 381)
        c.coords(self._cursor, pos - 4, 366, pos + 4, 366, pos, 372)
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
