# -*- coding: utf-8 -*-
"""Tk dialog that shows a SelectorReport (used by main window + site editor)."""

from __future__ import annotations

import json
import tkinter as tk
from tkinter import ttk

from ..selector_check import SelectorReport
from .theme import (
    BG,
    BORDER,
    CARD,
    CARD_X,
    CARD_Y,
    ERROR,
    ERROR_BG,
    FONT,
    FONT_BOLD,
    FONT_MONO,
    FONT_SMALL,
    INPUT_BG,
    MUTED,
    OK,
    OK_BG,
    TEXT,
    WARN,
    WARN_BG,
    DIALOG_X,
    DIALOG_Y,
    style_window,
)
from .widgets import primary_button, scrollbar, section_label
from .motion import animate_window


class SelectorCheckDialog(tk.Toplevel):
    """Modal-ish result panel for selector validation."""

    def __init__(
        self,
        master: tk.Misc,
        report: SelectorReport,
        *,
        title: str = "选择器检查结果",
    ) -> None:
        super().__init__(master)
        self.title(title)
        self.configure(bg=BG)
        self.geometry("760x660")
        self.minsize(600, 500)
        self.transient(master.winfo_toplevel())
        style_window(self)

        outer = tk.Frame(self, bg=BG, padx=DIALOG_X, pady=DIALOG_Y)
        outer.pack(fill="both", expand=True)

        # 底部按钮先占位：样例文本再长，关闭按钮也不会被挤出窗口
        btns = tk.Frame(outer, bg=BG)
        btns.pack(side="bottom", fill="x", pady=(DIALOG_Y, 0))
        primary_button(btns, "关闭", lambda: self.destroy()).pack(side="right")

        summary = tk.Frame(
            outer, bg=CARD, highlightbackground=BORDER, highlightthickness=1
        )
        summary.pack(fill="x", pady=(0, 12))
        inner = tk.Frame(summary, bg=CARD, padx=CARD_X, pady=CARD_Y)
        inner.pack(fill="x")

        if report.error:
            status_text, color, tint = "抓取失败", ERROR, ERROR_BG
        elif report.hits == 0:
            status_text, color, tint = "未命中条目", WARN, WARN_BG
        else:
            status_text, color, tint = f"命中 {report.hits} 条", OK, OK_BG

        # 状态与元信息同一行：右半留白让给样例区
        top = tk.Frame(inner, bg=CARD)
        top.pack(fill="x")
        badge = tk.Frame(top, bg=tint)
        badge.pack(side="left")
        tk.Label(badge, text="●", font=(FONT[0], 7), fg=color, bg=tint).pack(
            side="left", padx=(10, 4), pady=5
        )
        tk.Label(
            badge, text=status_text, font=FONT_BOLD, fg=color, bg=tint
        ).pack(side="left", padx=(0, 10), pady=4)

        meta = (
            f"状态码 {report.status or '—'}  ·  "
            f"编码 {report.encoding or '—'}  ·  "
            f"页面 {report.page_chars:,} 字符  ·  "
            f"{'点路径' if report.source == 'json' else '容器'} {report.container}"
        )
        tk.Label(top, text=meta, font=FONT_SMALL, fg=TEXT, bg=CARD).pack(
            side="left", padx=(12, 0), pady=(4, 0)
        )

        tk.Label(
            inner,
            text=report.final_url or report.url,
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            wraplength=680,
            justify="left",
        ).pack(anchor="w", pady=(8, 0))

        # field stats table
        if report.fields:
            section_label(outer, "字段填充率", "FIELDS").pack(anchor="w", pady=(0, 6))
            tree_frame = tk.Frame(outer, bg=CARD)
            tree_frame.pack(fill="x", pady=(0, 12))
            cols = ("name", "rate", "filled", "empty")
            tree = ttk.Treeview(
                tree_frame,
                columns=cols,
                show="headings",
                style="Preview.Treeview",
                height=min(8, len(report.fields) + 1),
            )
            tree.heading("name", text="字段", anchor="w")
            tree.heading("rate", text="填充率", anchor="center")
            tree.heading("filled", text="非空", anchor="center")
            tree.heading("empty", text="空", anchor="center")
            tree.column("name", width=160, anchor="w", stretch=False)
            tree.column("rate", width=100, anchor="center")
            tree.column("filled", width=90, anchor="center")
            tree.column("empty", width=90, anchor="center")
            tree.pack(side="left", fill="x", expand=True)
            for fs in report.fields:
                tree.insert(
                    "",
                    "end",
                    values=(fs.name, f"{fs.fill_rate:.0%}", fs.filled, fs.empty),
                )

        # samples + hints in a text area
        section_label(outer, "样例与提示", "SAMPLE").pack(anchor="w", pady=(0, 6))
        text_wrap = tk.Frame(outer, bg=CARD)
        text_wrap.pack(fill="both", expand=True, pady=(0, 12))
        text_wrap.columnconfigure(0, weight=1)
        text_wrap.rowconfigure(0, weight=1)

        body = tk.Text(
            text_wrap,
            wrap="word",
            font=FONT_MONO,
            bg=INPUT_BG,
            fg=TEXT,
            relief="flat",
            bd=0,
            padx=14,
            pady=12,
            height=12,
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        body.grid(row=0, column=0, sticky="nsew")
        sb = scrollbar(text_wrap, body.yview, "vertical")
        sb.grid(row=0, column=1, sticky="ns")
        body.configure(yscrollcommand=sb.set)

        chunks = []
        if report.samples:
            for i, item in enumerate(report.samples, 1):
                chunks.append(f"—— 样例 {i} ——")
                chunks.append(json.dumps(item, ensure_ascii=False, indent=2))
                chunks.append("")
        else:
            chunks.append("（无样例）")
            chunks.append("")
        chunks.append(f"下一页: {report.next_url or '（无）'}")
        chunks.append("")
        if report.hints:
            chunks.append("提示:")
            for hint in report.hints:
                chunks.append(f" · {hint}")
        body.insert("1.0", "\n".join(chunks))
        body.configure(state="disabled")

        self.bind("<Escape>", lambda _e: self.destroy())
        self.after(30, self._center)
        animate_window(self)

    def _center(self) -> None:
        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"+{(sw - w) // 2}+{(sh - h) // 4}")
