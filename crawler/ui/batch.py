"""批量队列：一次勾选多个站点，按顺序依次抓取。"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox
from typing import Callable, List, Sequence, Tuple

from .motion import animate_window
from .theme import (
    ACCENT,
    BG,
    BORDER,
    CARD,
    CARD_X,
    CARD_Y,
    FAINT,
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
    hairline,
    link_button,
    primary_button,
    scrollbar,
    section_label,
    secondary_button,
)


class BatchQueueDialog(tk.Toplevel):
    """站点勾选列表；确认后把选中的 key 交给调用方依次执行。"""

    def __init__(
        self,
        master: tk.Misc,
        sites: Sequence[Tuple[str, str]],
        on_start: Callable[[List[str]], None],
    ) -> None:
        super().__init__(master)
        self.title("批量队列")
        self.configure(bg=BG)
        self.geometry("480x560")
        self.minsize(420, 420)
        self.transient(master.winfo_toplevel())
        style_window(self)
        self._on_start = on_start
        self._vars: dict[str, tk.BooleanVar] = {}

        outer = tk.Frame(self, bg=BG, padx=DIALOG_X, pady=DIALOG_Y)
        outer.pack(fill="both", expand=True)
        wrap = card(outer)
        wrap.pack(fill="both", expand=True)
        inner = tk.Frame(wrap, bg=CARD)
        inner.pack(fill="both", expand=True, padx=CARD_X, pady=CARD_Y)

        head = tk.Frame(inner, bg=CARD)
        head.pack(fill="x")
        section_label(head, "批量队列", "QUEUE").pack(side="left")
        link_button(head, "全选", self._select_all).pack(side="right")
        link_button(head, "清空", self._select_none).pack(side="right", padx=(0, 14))

        tk.Label(
            inner,
            text="按勾选顺序依次抓取；每个站点使用自己的配置默认值。",
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            anchor="w",
        ).pack(fill="x", pady=(8, 8))
        hairline(inner).pack(fill="x")

        body = tk.Frame(inner, bg=CARD)
        body.pack(fill="both", expand=True, pady=(8, 12))
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)

        self._canvas = tk.Canvas(
            body, bg=INPUT_BG, highlightthickness=1,
            highlightbackground=BORDER, bd=0,
        )
        self._canvas.grid(row=0, column=0, sticky="nsew")
        bar = scrollbar(body, self._canvas.yview, "vertical")
        bar.grid(row=0, column=1, sticky="ns")
        self._canvas.configure(yscrollcommand=bar.set)

        self._list = tk.Frame(self._canvas, bg=INPUT_BG)
        self._window = self._canvas.create_window((0, 0), window=self._list, anchor="nw")
        self._list.bind(
            "<Configure>",
            lambda _e: self._canvas.configure(scrollregion=self._canvas.bbox("all")),
        )
        self._canvas.bind(
            "<Configure>",
            lambda e: self._canvas.itemconfigure(self._window, width=e.width),
        )
        self._canvas.bind("<Enter>", self._bind_wheel)
        self._canvas.bind("<Leave>", self._unbind_wheel)

        if not sites:
            tk.Label(
                self._list, text="配置里还没有站点。", font=FONT_SMALL,
                fg=FAINT, bg=INPUT_BG, anchor="w",
            ).pack(fill="x", padx=12, pady=12)
        for key, name in sites:
            var = tk.BooleanVar(value=True)
            self._vars[key] = var
            tk.Checkbutton(
                self._list,
                text=f"{key} — {name}",
                variable=var,
                bg=INPUT_BG,
                fg=TEXT,
                activebackground=INPUT_BG,
                activeforeground=ACCENT,
                selectcolor=BG,
                highlightthickness=0,
                bd=0,
                anchor="w",
                font=FONT_SMALL,
                padx=6,
                pady=3,
            ).pack(fill="x", padx=8, pady=2, anchor="w")

        footer = tk.Frame(inner, bg=CARD)
        footer.pack(fill="x")
        primary_button(footer, "开始队列", self._start).pack(side="right")
        secondary_button(footer, "取消", lambda: self.destroy()).pack(
            side="right", padx=(0, 10)
        )

        self.protocol("WM_DELETE_WINDOW", lambda: self.destroy())
        self.bind("<Escape>", lambda _e: self.destroy())
        animate_window(self)

    def _bind_wheel(self, _event=None) -> None:
        self._canvas.bind_all("<MouseWheel>", self._on_wheel)

    def _unbind_wheel(self, _event=None) -> None:
        self._canvas.unbind_all("<MouseWheel>")

    def _on_wheel(self, event) -> None:
        try:
            self._canvas.yview_scroll(int(-event.delta / 120), "units")
        except tk.TclError:
            pass

    def _select_all(self) -> None:
        for var in self._vars.values():
            var.set(True)

    def _select_none(self) -> None:
        for var in self._vars.values():
            var.set(False)

    def _start(self) -> None:
        keys = [key for key, var in self._vars.items() if var.get()]
        if not keys:
            messagebox.showinfo("提示", "至少勾选一个站点。", parent=self)
            return
        self._unbind_wheel()
        self.destroy()
        self._on_start(keys)
