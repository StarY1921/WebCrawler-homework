"""命令面板：Ctrl+K 打开，输入即筛选，Enter 执行。

设计上不另起一套视觉：仍然是石墨终端 + 纸白文字，
只有「当前选中」这一行使用酸柠作为信号，符合全界的颜色职责。
"""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from typing import Callable, Optional, Sequence

from .motion import animate_window
from .theme import (
    ACCENT,
    BG,
    BORDER,
    BORDER_STRONG,
    CARD,
    CARD_2,
    FAINT,
    FONT,
    FONT_BOLD,
    FONT_CODE,
    FONT_SMALL,
    INPUT_BG,
    MUTED,
    TEXT,
    style_window,
)


@dataclass
class Command:
    title: str
    detail: str
    callback: Callable[[], None]
    shortcut: str = ""
    keywords: str = ""

    def matches(self, query: str) -> bool:
        needle = query.casefold().strip()
        if not needle:
            return True
        haystack = " ".join(
            (self.title, self.detail, self.shortcut, self.keywords)
        ).casefold()
        return all(part in haystack for part in needle.split())


class CommandPalette(tk.Toplevel):
    """浮动命令面板；关闭时通过 ``on_close`` 通知调用方清理引用。"""

    WIDTH = 620
    ROW_H = 36
    MAX_ROWS = 18

    @classmethod
    def _window_height(cls, rows: int) -> int:
        # 每行还有上下各 1px 的间距，rows_frame 自身也有 4px 内边距
        return 42 + 44 + 8 + max(1, rows) * (cls.ROW_H + 2) + 38 + 10

    def __init__(
        self,
        master: tk.Misc,
        commands: Sequence[Command],
        *,
        on_close: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(master)
        self.withdraw()
        self.overrideredirect(True)
        self.configure(bg=BG)
        self.transient(master.winfo_toplevel())
        style_window(self)
        self._commands = list(commands)
        self._filtered: list[Command] = []
        self._selected = 0
        self._on_close = on_close
        self._closed = False
        self._rows: list[tk.Frame] = []

        shell = tk.Frame(
            self, bg=CARD, highlightbackground=BORDER_STRONG,
            highlightthickness=1, bd=0,
        )
        shell.pack(fill="both", expand=True)
        self._shell = shell

        top = tk.Frame(shell, bg=CARD)
        top.pack(fill="x", padx=12, pady=(10, 0))
        tk.Frame(top, bg=BORDER_STRONG, width=2, height=12).pack(
            side="left", padx=(0, 8)
        )
        tk.Label(
            top, text="命令面板", font=FONT_BOLD, fg=TEXT, bg=CARD
        ).pack(side="left")
        tk.Label(
            top, text="COMMAND", font=FONT_CODE, fg=FAINT, bg=CARD
        ).pack(side="left", padx=(8, 0), pady=(2, 0))
        tk.Label(
            top, text="Ctrl+K", font=FONT_CODE, fg=FAINT, bg=CARD
        ).pack(side="right")

        self._query_var = tk.StringVar()
        entry = tk.Entry(
            shell, textvariable=self._query_var, font=FONT,
            bg=INPUT_BG, fg=TEXT, insertbackground=ACCENT,
            relief="flat", bd=0, highlightthickness=1,
            highlightbackground=BORDER, highlightcolor=ACCENT,
        )
        entry.pack(fill="x", padx=12, pady=(8, 8), ipady=6)
        self._entry = entry
        entry.bind("<Down>", lambda _e: self._move(1))
        entry.bind("<Up>", lambda _e: self._move(-1))
        entry.bind("<Return>", lambda _e: self._execute(self._selected, True))
        entry.bind("<Escape>", lambda _e: self._close())
        entry.bind("<Home>", lambda _e: self._select(0))
        entry.bind("<End>", lambda _e: self._select(len(self._filtered) - 1))

        tk.Frame(shell, bg=BORDER, height=1).pack(fill="x", padx=12)

        self._rows_frame = tk.Frame(shell, bg=CARD)
        self._rows_frame.pack(fill="both", expand=True, padx=6, pady=4)

        footer = tk.Frame(shell, bg=CARD)
        footer.pack(fill="x", padx=12, pady=(0, 8))
        self._detail_var = tk.StringVar(value="")
        tk.Label(
            footer, textvariable=self._detail_var, font=FONT_SMALL,
            fg=MUTED, bg=CARD, anchor="w",
        ).pack(side="left", fill="x", expand=True)
        tk.Label(
            footer, text="↑↓ 选择 · Enter 执行 · Esc 关闭",
            font=FONT_CODE, fg=FAINT, bg=CARD,
        ).pack(side="right")

        self._query_var.trace_add("write", lambda *_: self._rebuild())
        self.bind("<Escape>", lambda _e: self._close())
        self._rebuild(initial=True)
        self._place(master)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.deiconify()
        self.update_idletasks()
        self._place(master)
        try:
            self.attributes("-topmost", True)
        except tk.TclError:
            pass
        self.lift()
        animate_window(self)
        self.after(30, self._focus_entry)
        try:
            self.grab_set()
        except tk.TclError:
            pass
        self._entry.bind("<Button-1>", lambda _e: self._entry.focus_set(), add="+")

    # ------------------------------------------------------------------

    def _place(self, master: tk.Misc) -> None:
        master.update_idletasks()
        rows = max(1, min(len(self._commands), self.MAX_ROWS))
        height = self._window_height(rows)
        x = master.winfo_rootx() + max(20, (master.winfo_width() - self.WIDTH) // 2)
        y = master.winfo_rooty() + max(40, (master.winfo_height() - height) // 4)
        self.geometry(f"{self.WIDTH}x{height}+{x}+{y}")

    def _focus_entry(self) -> None:
        try:
            self._entry.focus_force()
            self._entry.icursor("end")
        except tk.TclError:
            pass

    def _rebuild(self, *, initial: bool = False) -> None:
        query = self._query_var.get()
        filtered = [cmd for cmd in self._commands if cmd.matches(query)]
        self._filtered = filtered
        if initial or self._selected >= len(filtered):
            self._selected = 0

        for row in self._rows:
            row.destroy()
        self._rows = []

        if not filtered:
            empty = tk.Frame(self._rows_frame, bg=CARD, height=self.ROW_H)
            empty.pack(fill="x")
            empty.pack_propagate(False)
            tk.Label(
                empty, text="没有匹配的命令 · 换个关键词试试",
                font=FONT_SMALL, fg=FAINT, bg=CARD, anchor="w",
            ).pack(side="left", padx=12)
            self._detail_var.set("")
            self._resize_window(1)
            return

        for index, command in enumerate(filtered):
            self._rows.append(self._add_row(index, command))
        self._paint_rows()
        self._resize_window(len(filtered))
        self._update_footer()

    def _resize_window(self, visible_rows: int) -> None:
        rows = max(1, min(visible_rows, self.MAX_ROWS))
        height = self._window_height(rows)
        try:
            current = self.geometry().split("+")
            self.geometry(f"{self.WIDTH}x{height}+{current[1]}+{current[2]}")
        except (IndexError, tk.TclError):
            pass

    def _add_row(self, index: int, command: Command) -> tk.Frame:
        row = tk.Frame(self._rows_frame, bg=CARD, height=self.ROW_H)
        row.pack(fill="x", pady=1)
        row.pack_propagate(False)
        bar = tk.Frame(row, bg=CARD, width=2)
        bar.pack(side="left", fill="y")
        code = tk.Label(
            row, text=f"{index + 1:02d}", font=FONT_CODE, fg=FAINT,
            bg=CARD, width=3, anchor="w",
        )
        code.pack(side="left", padx=(10, 2))
        title = tk.Label(
            row, text=command.title, font=FONT_SMALL, fg=TEXT,
            bg=CARD, anchor="w",
        )
        title.pack(side="left")
        shortcut = tk.Label(
            row, text=command.shortcut, font=FONT_CODE, fg=FAINT,
            bg=CARD, padx=10,
        )
        if command.shortcut:
            shortcut.pack(side="right")
        detail = tk.Label(
            row, text=command.detail, font=FONT_CODE, fg=FAINT,
            bg=CARD, anchor="e",
        )
        detail.pack(side="right", padx=(8, 0))
        for widget in (row, bar, code, title, shortcut, detail):
            widget.bind("<Button-1>", lambda _e, i=index: self._execute(i, True))
            widget.bind("<Enter>", lambda _e, i=index: self._hover(i), add="+")
            widget.configure(cursor="hand2")
        row._palette_bar = bar  # type: ignore[attr-defined]
        row._palette_title = title  # type: ignore[attr-defined]
        row._palette_code = code  # type: ignore[attr-defined]
        row._palette_aux = (shortcut, detail)  # type: ignore[attr-defined]
        return row

    def _hover(self, index: int) -> None:
        if index != self._selected:
            self._select(index)

    def _select(self, index: int) -> None:
        if not self._filtered:
            return
        self._selected = max(0, min(len(self._filtered) - 1, index))
        self._paint_rows()
        self._update_footer()

    def _move(self, offset: int) -> str:
        if not self._filtered:
            return "break"
        self._select((self._selected + offset) % len(self._filtered))
        return "break"

    def _paint_rows(self) -> None:
        for index, row in enumerate(self._rows):
            selected = index == self._selected
            bg = CARD_2 if selected else CARD
            row.configure(bg=bg)
            for child in row.winfo_children():
                if child is row._palette_bar:
                    continue
                try:
                    child.configure(bg=bg)
                except tk.TclError:
                    pass
            row._palette_bar.configure(bg=ACCENT if selected else CARD)
            row._palette_title.configure(
                bg=bg, fg=TEXT if selected else MUTED
            )
            row._palette_code.configure(
                bg=bg, fg=ACCENT if selected else FAINT
            )
            for label in row._palette_aux:
                label.configure(fg=MUTED if selected else FAINT)

    def _update_footer(self) -> None:
        if not self._filtered:
            self._detail_var.set("")
            return
        command = self._filtered[self._selected]
        self._detail_var.set(command.detail)

    def _execute(self, index: int, _close: bool = True) -> None:
        if index < 0 or index >= len(self._filtered):
            return
        command = self._filtered[index]
        callback = command.callback
        self._close()
        try:
            self.after(0, callback)
        except tk.TclError:
            callback()

    def _close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.grab_release()
        except tk.TclError:
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass
        if self._on_close is not None:
            self._on_close()
