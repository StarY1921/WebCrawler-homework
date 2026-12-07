"""「原理 · 代码导读」窗口。

窗口只负责把 guide_content 里的章节摆出来：
左侧是章节索引，右侧是可滚动的讲解、代码块和注释。

设计上刻意不碰抓取流程，也不加载任何网络资源：
它是随 exe 一起打包的一份离线说明，打开就能看。
"""

from __future__ import annotations

import os
import sys
import tkinter as tk
from tkinter import font as tkfont, ttk
from typing import Callable, Optional

from ..paths import app_base_dir
from .fx import bind_hover
from .guide_content import CHAPTERS, Chapter
from .theme import (
    ACCENT,
    ACCENT_SOFT,
    ACTION_TEXT,
    BG,
    BORDER_SOFT,
    BORDER_STRONG,
    CARD,
    CARD_2,
    DIVIDER,
    FAINT,
    FAMILY,
    FONT,
    FONT_BOLD,
    FONT_CODE,
    FONT_MONO,
    FONT_SMALL,
    INPUT_BG,
    MUTED,
    TEXT,
    DIALOG_X,
    DIALOG_Y,
    style_window,
)
from .widgets import (
    card,
    ghost_button,
    hairline,
    scrollbar,
    secondary_button,
    section_label,
)

_TITLE_FONT = (FAMILY, 18, "bold")


class GuideWindow(tk.Toplevel):
    """非模态的代码导读窗口：开着它也能继续操作主界面。"""

    WIDTH = 940
    HEIGHT = 680

    def __init__(
        self,
        master: tk.Misc,
        on_try: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(master)
        self._on_try = on_try
        self._chapter_key = CHAPTERS[0].key if CHAPTERS else ""
        self._nav_hover = ""
        self._nav_rows: dict[str, tuple[tk.Frame, ...]] = {}
        self._wrap_labels: list[tk.Label] = []
        self._code_views: list[tuple[tk.Text, ttk.Scrollbar, list[str]]] = []
        self._mono = tkfont.Font(self, font=FONT_MONO)
        self._canvas: Optional[tk.Canvas] = None
        self._content: Optional[tk.Frame] = None
        self._content_id: Optional[int] = None
        self._status: Optional[tk.Label] = None
        self._status_job: Optional[str] = None
        self._sync_job: Optional[str] = None

        self.title("原理 · 代码导读")
        self.configure(bg=BG)
        self.transient(master)
        self.resizable(True, True)
        self.minsize(780, 560)
        self._center()
        style_window(self)
        self.bind("<Escape>", lambda _event: self.destroy())
        self.bind("<MouseWheel>", self._on_wheel)
        self.bind("<Control-Up>", lambda _event: self._show_relative(-1))
        self.bind("<Control-Down>", lambda _event: self._show_relative(1))

        outer = tk.Frame(self, bg=BG, padx=DIALOG_X, pady=DIALOG_Y)
        outer.pack(fill="both", expand=True)
        panel = card(outer)
        panel.pack(fill="both", expand=True)

        body = tk.Frame(panel, bg=CARD)
        body.pack(fill="both", expand=True, padx=16, pady=16)

        nav = tk.Frame(body, bg=CARD, width=200)
        nav.pack(side="left", fill="y")
        nav.pack_propagate(False)
        self._build_nav(nav)

        tk.Frame(body, bg=DIVIDER, width=1).pack(side="left", fill="y", padx=(6, 16))

        right = tk.Frame(body, bg=CARD)
        right.pack(side="left", fill="both", expand=True)
        self._build_content_area(right)

        self._show_chapter(self._chapter_key)
        self.after_idle(self.focus_set)

    # ------------------------------------------------------------------
    # 布局
    # ------------------------------------------------------------------

    def _center(self) -> None:
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        width = min(self.WIDTH, max(780, screen_w - 80))
        height = min(self.HEIGHT, max(560, screen_h - 120))
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 3)
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _build_nav(self, parent: tk.Frame) -> None:
        section_label(parent, "原理", "GUIDE").pack(anchor="w", pady=(0, 10))
        tk.Label(
            parent,
            text="从最基础的代码\n看到完整链路",
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, 14))

        for index, chapter in enumerate(CHAPTERS, start=1):
            row = tk.Frame(parent, bg=CARD, height=50, cursor="hand2")
            row.pack(fill="x", pady=(0, 4))
            row.pack_propagate(False)
            accent = tk.Frame(row, bg=CARD, width=3)
            accent.pack(side="left", fill="y")
            number = tk.Label(
                row, text=f"{index:02d}", font=FONT_CODE, fg=FAINT, bg=CARD
            )
            number.pack(side="left", padx=(8, 6))
            title = tk.Label(
                row,
                text=chapter.nav_title or chapter.title,
                font=FONT_SMALL,
                fg=MUTED,
                bg=CARD,
                anchor="w",
                justify="left",
                wraplength=160,
            )
            title.pack(side="left", fill="both", expand=True, padx=(0, 4))
            for widget in (row, accent, number, title):
                widget.bind(
                    "<Button-1>",
                    lambda _event, key=chapter.key: self._show_chapter(key),
                )
            bind_hover(
                row,
                lambda key=chapter.key: self._nav_hover_item(key, True),
                lambda key=chapter.key: self._nav_hover_item(key, False),
            )
            self._nav_rows[chapter.key] = (row, accent, number, title)

    def _build_content_area(self, parent: tk.Frame) -> None:
        footer = tk.Frame(parent, bg=CARD)
        footer.pack(side="bottom", fill="x", pady=(8, 0))
        self._status = tk.Label(
            footer, text="", font=FONT_SMALL, fg=FAINT, bg=CARD, anchor="w"
        )
        self._status.pack(fill="x")

        holder = tk.Frame(parent, bg=CARD)
        holder.pack(side="top", fill="both", expand=True)

        canvas = tk.Canvas(holder, bg=CARD, highlightthickness=0, bd=0)
        bar = scrollbar(holder, canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        self._canvas = canvas

        content = tk.Frame(canvas, bg=CARD)
        self._content = content
        self._content_id = canvas.create_window(
            (0, 0), window=content, anchor="nw"
        )
        content.bind("<Configure>", self._on_content_configure)
        canvas.bind("<Configure>", self._on_canvas_configure)

    # ------------------------------------------------------------------
    # 章节切换
    # ------------------------------------------------------------------

    def _show_chapter(self, key: str) -> None:
        chapter = next((item for item in CHAPTERS if item.key == key), None)
        if chapter is None or self._content is None:
            return
        self._chapter_key = key
        self._nav_hover = ""
        self._paint_nav()

        for child in self._content.winfo_children():
            child.destroy()
        self._wrap_labels = []
        self._code_views = []
        if self._canvas is not None:
            self._canvas.yview_moveto(0)

        self._render_chapter(chapter)
        self._content.update_idletasks()
        if self._canvas is not None:
            self._apply_wrap(self._canvas.winfo_width())
        self._on_content_configure()
        self._reset_status()

    def _render_chapter(self, chapter: Chapter) -> None:
        assert self._content is not None
        parent = self._content

        tk.Label(
            parent, text=chapter.kicker, font=FONT_CODE, fg=ACCENT, bg=CARD, anchor="w"
        ).pack(fill="x")

        title = tk.Label(
            parent,
            text=chapter.title,
            font=_TITLE_FONT,
            fg=TEXT,
            bg=CARD,
            anchor="w",
            justify="left",
        )
        title.pack(fill="x", pady=(4, 6))
        self._wrap_labels.append(title)

        summary = tk.Label(
            parent,
            text=chapter.summary,
            font=FONT,
            fg=MUTED,
            bg=CARD,
            anchor="w",
            justify="left",
        )
        summary.pack(fill="x")
        self._wrap_labels.append(summary)

        hairline(parent).pack(fill="x", pady=(12, 12))

        for paragraph in chapter.paragraphs:
            label = tk.Label(
                parent,
                text=paragraph,
                font=FONT,
                fg=TEXT,
                bg=CARD,
                anchor="w",
                justify="left",
            )
            label.pack(fill="x", pady=(0, 8))
            self._wrap_labels.append(label)

        for block in chapter.code:
            head = tk.Frame(parent, bg=CARD)
            head.pack(fill="x", pady=(10, 4))
            tk.Label(
                head,
                text=block.caption,
                font=FONT_CODE,
                fg=FAINT,
                bg=CARD,
                anchor="w",
            ).pack(side="left")
            copy_btn = ghost_button(
                head,
                "复制",
                lambda text=block.text: self._copy_code(text, copy_btn),
            )
            copy_btn.pack(side="right")
            self._build_code(parent, block.text)

        section_label(parent, "看懂这几行", "NOTES").pack(
            anchor="w", pady=(18, 8)
        )
        for note in chapter.notes:
            row = tk.Frame(parent, bg=CARD)
            row.pack(fill="x", pady=(0, 6))
            tk.Label(
                row, text="·", font=FONT_BOLD, fg=ACCENT, bg=CARD
            ).pack(side="left", anchor="n", padx=(0, 6))
            label = tk.Label(
                row,
                text=note,
                font=FONT_SMALL,
                fg=MUTED,
                bg=CARD,
                anchor="w",
                justify="left",
            )
            label.pack(side="left", fill="x", expand=True)
            self._wrap_labels.append(label)

        actions = tk.Frame(parent, bg=CARD)
        actions.pack(fill="x", pady=(16, 4))
        secondary_button(actions, chapter.try_label, self._try_demo).pack(
            side="left"
        )
        if chapter.source_file:
            ghost_button(
                actions,
                "打开源码",
                lambda path=chapter.source_file: self._open_source(path),
            ).pack(side="left", padx=(10, 0))

        index = next(
            (i for i, item in enumerate(CHAPTERS) if item.key == chapter.key), 0
        )
        if index < len(CHAPTERS) - 1:
            ghost_button(
                actions, "下一章 →", lambda: self._show_relative(1)
            ).pack(side="right")
        if index > 0:
            ghost_button(
                actions, "← 上一章", lambda: self._show_relative(-1)
            ).pack(side="right", padx=(0, 8))

        tk.Label(
            parent,
            text="提示：Ctrl+↑ / Ctrl+↓ 切换章节；代码块可选中复制；Esc 关闭本窗口。",
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
            anchor="w",
        ).pack(fill="x", pady=(10, 0))

    def _build_code(self, parent: tk.Frame, text: str) -> None:
        lines = text.rstrip("\n").split("\n")
        holder = tk.Frame(parent, bg=CARD)
        holder.pack(fill="x", pady=(0, 4))

        widget = tk.Text(
            holder,
            height=max(3, len(lines)),
            width=1,
            wrap="none",
            font=FONT_MONO,
            bg=INPUT_BG,
            fg=TEXT,
            insertbackground=TEXT,
            selectbackground=ACCENT_SOFT,
            selectforeground=TEXT,
            relief="flat",
            bd=0,
            padx=12,
            pady=10,
            highlightthickness=1,
            highlightbackground=BORDER_SOFT,
        )
        bar = scrollbar(holder, widget.xview, orient="horizontal")
        widget.configure(xscrollcommand=bar.set)
        widget.pack(side="top", fill="x")
        bar.pack(side="bottom", fill="x")
        widget.insert("1.0", text.rstrip("\n"))
        widget.tag_configure("comment", foreground=FAINT)
        for index, line in enumerate(lines, start=1):
            pos = line.find("#")
            if pos >= 0:
                widget.tag_add("comment", f"{index}.{pos}", f"{index}.end")
        widget.configure(state="disabled", cursor="xterm")
        widget.bind("<MouseWheel>", self._on_code_wheel)
        widget.bind(
            "<Configure>", lambda _event: self._queue_code_bar_sync(), add="+"
        )
        self._code_views.append((widget, bar, lines))

    # ------------------------------------------------------------------
    # 导航状态与滚动
    # ------------------------------------------------------------------

    def _nav_hover_item(self, key: str, entering: bool) -> None:
        if key == self._chapter_key:
            return
        if entering:
            self._nav_hover = key
        elif self._nav_hover == key:
            self._nav_hover = ""
        self._paint_nav()

    def _paint_nav(self) -> None:
        for key, (row, accent, number, title) in self._nav_rows.items():
            active = key == self._chapter_key
            hovered = key == self._nav_hover and not active
            bg = TEXT if active else (CARD_2 if hovered else CARD)
            row.configure(bg=bg)
            accent.configure(
                bg=ACCENT if active else (BORDER_STRONG if hovered else CARD)
            )
            number.configure(
                bg=bg,
                fg=ACTION_TEXT if active else FAINT,
            )
            title.configure(
                bg=bg,
                fg=ACTION_TEXT if active else (TEXT if hovered else MUTED),
            )

    def _on_content_configure(self, _event: Optional[tk.Event] = None) -> None:
        if self._canvas is None or self._content is None:
            return
        self._canvas.configure(scrollregion=self._canvas.bbox("all"))

    def _on_canvas_configure(self, event: tk.Event) -> None:
        if self._canvas is None or self._content_id is None:
            return
        self._canvas.itemconfigure(self._content_id, width=event.width)
        self._apply_wrap(event.width)

    def _apply_wrap(self, width: int) -> None:
        """窗口宽度变化或切换章节后，重新计算说明文字的换行宽度。"""
        if width <= 1:
            return
        wrap = max(280, width - 8)
        for label in self._wrap_labels:
            try:
                if label.winfo_exists():
                    label.configure(wraplength=wrap)
            except tk.TclError:
                pass
        self._queue_code_bar_sync()

    def _queue_code_bar_sync(self) -> None:
        """等布局稳定后再判断宽度，避免在 Configure 事件里读到旧尺寸。"""
        if self._sync_job is not None:
            return
        self._sync_job = self.after_idle(self._run_code_bar_sync)

    def _run_code_bar_sync(self) -> None:
        self._sync_job = None
        self._sync_code_bars()

    def _sync_code_bars(self) -> None:
        """只有代码真的超宽时才显示横向滚动条，避免每条下面都挂一根装饰线。"""
        for widget, bar, lines in self._code_views:
            try:
                if not widget.winfo_exists():
                    continue
                available = widget.winfo_width()
                if available <= 1 and self._canvas is not None:
                    available = self._canvas.winfo_width()
                longest = max(
                    (self._mono.measure(line) for line in lines), default=0
                ) + 26
                needed = longest > available
                mapped = bool(bar.winfo_ismapped())
                if needed and not mapped:
                    bar.pack(side="bottom", fill="x")
                elif not needed and mapped:
                    bar.pack_forget()
            except tk.TclError:
                pass

    def _on_wheel(self, event: tk.Event) -> str:
        if self._canvas is not None:
            try:
                self._canvas.yview_scroll(int(-event.delta / 120), "units")
            except tk.TclError:
                pass
        return "break"

    def _on_code_wheel(self, event: tk.Event) -> str:
        """代码块里的滚轮也滚动整页，而不是在只读文本里空转。"""
        return self._on_wheel(event)

    # ------------------------------------------------------------------
    # 操作
    # ------------------------------------------------------------------

    def _show_relative(self, delta: int) -> str:
        index = next(
            (
                position
                for position, item in enumerate(CHAPTERS)
                if item.key == self._chapter_key
            ),
            0,
        )
        target = max(0, min(len(CHAPTERS) - 1, index + delta))
        if target != index:
            self._show_chapter(CHAPTERS[target].key)
        return "break"

    def _copy_code(self, text: str, button: tk.Misc) -> None:
        """复制一段代码，并在状态栏和按钮上短暂给出反馈。"""
        try:
            self.clipboard_clear()
            self.clipboard_append(text.rstrip("\n"))
        except tk.TclError:
            # 剪贴板可能被其它程序占用，当时拿不到锁
            self._set_status("剪贴板被其它程序占用，请稍后再试。", timeout=2500)
            return

        self._set_status("已复制这段代码到剪贴板。", timeout=2500)
        try:
            button.configure(text="已复制")
            self.after(1500, lambda: self._restore_copy_label(button))
        except tk.TclError:
            pass

    def _restore_copy_label(self, button: tk.Misc) -> None:
        """按钮可能随章节切换被销毁，恢复前先确认它还在。"""
        try:
            if button.winfo_exists():
                button.configure(text="复制")
        except tk.TclError:
            pass

    def _try_demo(self) -> None:
        if self._on_try is None:
            self._set_status("当前环境没有可用的示例服务。")
            return
        self._on_try()

    def _open_source(self, relative: str) -> None:
        if getattr(sys, "frozen", False):
            self._set_status(
                "打包版没有 .py 源码；可在交付包或源码目录的 crawler/ 下查看。"
            )
            return
        path = app_base_dir() / relative
        if not path.is_file():
            self._set_status(f"找不到源码文件：{relative}")
            return
        try:
            if hasattr(os, "startfile"):
                os.startfile(str(path))  # type: ignore[attr-defined]
            else:
                self._set_status(f"源码位置：{path}")
        except OSError as exc:
            self._set_status(f"打开失败：{exc}")

    def _set_status(self, text: str, timeout: int = 0) -> None:
        """状态栏始终显示「第几章」，临时提示过几秒后自动退回章节信息。"""
        if self._status is None or not self._status.winfo_exists():
            return
        if self._status_job is not None:
            try:
                self.after_cancel(self._status_job)
            except tk.TclError:
                pass
            self._status_job = None
        self._status.configure(text=text)
        if timeout > 0:
            self._status_job = self.after(timeout, self._reset_status)

    def _reset_status(self) -> None:
        """恢复默认状态：当前章节在全书中的位置。"""
        self._status_job = None
        chapter = next(
            (item for item in CHAPTERS if item.key == self._chapter_key), None
        )
        if chapter is None:
            return
        index = next(
            (
                position
                for position, item in enumerate(CHAPTERS)
                if item.key == self._chapter_key
            ),
            0,
        )
        self._set_status(f"第 {index + 1} / {len(CHAPTERS)} 章 · {chapter.title}")
