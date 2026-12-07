"""启动动画：在 PyInstaller 静态启动画面之后接一段轻量的加载动效。

参考 Lottie 的 loading 动画做法：只动一个进度轨道和三个节奏点，
用缓入缓出曲线、短时长、低元素数量，不靠大面积扫光或复杂粒子。
静态 splash 先覆盖单文件解压阶段，Tk 启动屏再承接最后的界面装配，
随后与主窗口做一次很短的交叉淡入。
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from typing import Optional

from .motion import REDUCED_MOTION, Tween, ease_in_out
from .theme import (
    ACCENT,
    ACCENT_DIM,
    BG,
    BORDER_SOFT,
    DIVIDER,
    FAINT,
    FONT_CODE,
    FONT_TITLE,
    MUTED,
    TEXT,
    asset_path,
)

# 和 assets/theme/splash.png 保持一致，动画才有连续感
WIDTH = 620
HEIGHT = 360
_TRACK_X1 = 44
_TRACK_X2 = 500
_TRACK_Y = 187
_STAGES = (
    (0.00, "LOADING LOCAL NODE"),
    (0.34, "PREPARING COLLECTION PANEL"),
    (0.68, "CHECKING LOCAL ASSETS"),
    (0.92, "READY"),
)


class StartupScreen(tk.Toplevel):
    """无边框加载屏；动画结束后把主窗口淡入并自毁。"""

    def __init__(
        self,
        master: tk.Misc,
        base_dir: Path,
        bundled_dir: Optional[Path],
        duration: int = 620,
    ) -> None:
        super().__init__(master)
        self.withdraw()
        self.overrideredirect(True)
        self.configure(bg=BG)
        self.attributes("-topmost", True)
        self._duration = max(260, int(duration))
        self._progress_tween: Optional[Tween] = None
        self._fade_tween: Optional[Tween] = None
        self._blink_job: Optional[str] = None
        self._finish_job: Optional[str] = None
        self._dot_phase = 0
        self._stage = -1
        self._finished = False

        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        x = max(0, (screen_w - WIDTH) // 2)
        y = max(0, (screen_h - HEIGHT) // 2)
        self.geometry(f"{WIDTH}x{HEIGHT}+{x}+{y}")

        self._canvas = tk.Canvas(
            self, width=WIDTH, height=HEIGHT, bg=BG,
            highlightthickness=0, bd=0,
        )
        self._canvas.pack(fill="both", expand=True)
        photo = self._load_splash(base_dir, bundled_dir)
        if photo is not None:
            self._photo = photo
            self._canvas.create_image(0, 0, anchor="nw", image=photo)
        else:
            self._canvas.create_text(
                44, 88, anchor="w", text="网页爬虫",
                font=FONT_TITLE, fill=TEXT,
            )

        # 覆盖静态 splash 的进度线，改成一小段会移动的加载器
        self._track = self._canvas.create_rectangle(
            _TRACK_X1, _TRACK_Y - 2, _TRACK_X2, _TRACK_Y + 2,
            fill=DIVIDER, outline="",
        )
        self._trail = self._canvas.create_rectangle(
            _TRACK_X1, _TRACK_Y - 1, _TRACK_X1 + 1, _TRACK_Y + 1,
            fill=ACCENT_DIM, outline="",
        )
        self._fill = self._canvas.create_rectangle(
            _TRACK_X1, _TRACK_Y - 2, _TRACK_X1 + 1, _TRACK_Y + 2,
            fill=ACCENT, outline="",
        )
        self._cap = self._canvas.create_rectangle(
            _TRACK_X1, _TRACK_Y - 4, _TRACK_X1 + 4, _TRACK_Y + 4,
            fill=ACCENT, outline="",
        )
        self._status = self._canvas.create_text(
            44, 258, anchor="w", text=_STAGES[0][1],
            font=FONT_CODE, fill=MUTED,
        )
        self._dots = [
            self._canvas.create_rectangle(
                482 + index * 9, 256, 486 + index * 9, 260,
                fill=FAINT, outline="",
            )
            for index in range(3)
        ]

        self.bind("<Escape>", lambda _event: self._finish())
        self.bind("<Button-1>", lambda _event: self._finish())

    # ------------------------------------------------------------------

    def _load_splash(
        self, base_dir: Path, bundled_dir: Optional[Path]
    ) -> Optional[tk.PhotoImage]:
        path = asset_path(base_dir, bundled_dir, "theme/splash.png")
        if path is None:
            return None
        try:
            return tk.PhotoImage(file=str(path))
        except tk.TclError:
            return None

    def show(self) -> None:
        """由主入口在关闭 PyInstaller splash 前后调用。"""
        self.deiconify()
        self.lift()
        self.update_idletasks()
        self._blink()
        self._progress_tween = Tween(
            self, self._duration, self._on_progress,
            ease=ease_in_out, on_done=self._on_progress_done,
        )
        self._progress_tween.start()

    def _on_progress(self, t: float) -> None:
        x = _TRACK_X1 + (_TRACK_X2 - _TRACK_X1) * max(0.0, min(1.0, t))
        try:
            self._canvas.coords(
                self._fill, _TRACK_X1, _TRACK_Y - 2, x, _TRACK_Y + 2
            )
            self._canvas.coords(
                self._trail, max(_TRACK_X1, x - 22), _TRACK_Y - 1,
                max(_TRACK_X1 + 1, x), _TRACK_Y + 1,
            )
            self._canvas.coords(
                self._cap, min(x, _TRACK_X2 - 4), _TRACK_Y - 4,
                min(x + 4, _TRACK_X2), _TRACK_Y + 4,
            )
        except tk.TclError:
            return
        stage = max(index for index, item in enumerate(_STAGES) if t >= item[0])
        if stage != self._stage:
            self._stage = stage
            try:
                self._canvas.itemconfigure(
                    self._status, text=_STAGES[stage][1]
                )
            except tk.TclError:
                pass

    def _on_progress_done(self) -> None:
        self._on_progress(1.0)
        self._stop_blink()
        self._set_dots(True)
        try:
            self._canvas.itemconfigure(self._status, text="READY", fill=ACCENT)
        except tk.TclError:
            pass
        self._finish_job = self.after(90, self._fade_to_main)

    def _blink(self) -> None:
        if self._finished:
            return
        self._dot_phase = (self._dot_phase + 1) % 3
        self._set_dots(False)
        self._blink_job = self.after(90, self._blink)

    def _set_dots(self, all_on: bool) -> None:
        for index, dot in enumerate(self._dots):
            on = all_on or index <= self._dot_phase
            try:
                self._canvas.itemconfigure(
                    dot, fill=ACCENT if on else BORDER_SOFT
                )
            except tk.TclError:
                return

    def _stop_blink(self) -> None:
        if self._blink_job is not None:
            try:
                self.after_cancel(self._blink_job)
            except tk.TclError:
                pass
            self._blink_job = None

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
            self, 240, self._on_fade, ease=ease_in_out, on_done=self._finish,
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
        self._stop_blink()
        if self._finish_job is not None:
            try:
                self.after_cancel(self._finish_job)
            except tk.TclError:
                pass
            self._finish_job = None
        for tween in (self._progress_tween, self._fade_tween):
            if tween is not None:
                tween.cancel()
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
        self._stop_blink()
        super().destroy()
