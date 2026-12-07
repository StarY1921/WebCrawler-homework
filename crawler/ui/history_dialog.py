"""运行历史窗口：data/run-history.jsonl 的全部记录。

和「最近运行」卡片（只留本机 12 条设置快照）不同，这里读的是运行历史文件，
包含命令行、界面、计划任务和 API 触发的每一轮，并给出近 7 天汇总。
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Any, Dict, List

from ..history import read_history, summarize_history
from .theme import (
    BG,
    CARD,
    CARD_X,
    CARD_Y,
    FAINT,
    FONT_SMALL,
    MUTED,
    WARN,
    DIALOG_X,
    DIALOG_Y,
    style_window,
)
from .widgets import card, ghost_button, link_button, scrollbar, section_label

_SOURCE_LABELS = {
    "cli": "命令行",
    "gui": "界面",
    "scheduled": "计划任务",
    "api": "API",
}
_KIND_LABELS = {"run": "抓取", "retry": "补跑", "refresh": "保活"}


class HistoryDialog(tk.Toplevel):
    """只读：运行历史表 + 近 7 天汇总，可按当前站点过滤。"""

    def __init__(
        self,
        master: tk.Misc,
        base_dir: str | Path,
        *,
        site: str = "",
    ) -> None:
        super().__init__(master)
        self._base_dir = Path(base_dir)
        self._site = str(site or "")
        self._rows: List[Dict[str, Any]] = []

        self.title("运行历史")
        self.configure(bg=BG)
        self.geometry("940x560")
        self.minsize(780, 440)
        self.transient(master.winfo_toplevel())
        self.grab_set()
        style_window(self)

        outer = tk.Frame(self, bg=BG, padx=DIALOG_X, pady=DIALOG_Y)
        outer.pack(fill="both", expand=True)
        wrap = card(outer)
        wrap.pack(fill="both", expand=True)
        shell = tk.Frame(wrap, bg=CARD)
        shell.pack(fill="both", expand=True, padx=CARD_X, pady=CARD_Y)

        head = tk.Frame(shell, bg=CARD)
        head.pack(fill="x")
        section_label(head, "运行历史", "HISTORY").pack(side="left")
        link_button(head, "刷新", self._refresh).pack(side="right")

        self._filter_var = tk.BooleanVar(value=bool(self._site))
        filter_row = tk.Frame(shell, bg=CARD)
        filter_row.pack(fill="x", pady=(6, 0))
        self._filter_box = tk.Checkbutton(
            filter_row,
            text=f"只看当前站点：{self._site or '（未选站点）'}",
            variable=self._filter_var,
            command=self._refresh,
        )
        self._filter_box.pack(side="left")
        if not self._site:
            self._filter_box.configure(state="disabled")

        self._summary_var = tk.StringVar(value="")
        tk.Label(
            shell,
            textvariable=self._summary_var,
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            anchor="w",
        ).pack(fill="x", pady=(8, 8))

        table = tk.Frame(shell, bg=CARD)
        table.pack(fill="both", expand=True)
        columns = ("at", "source", "kind", "site", "items", "errors", "elapsed")
        self._tree = ttk.Treeview(
            table, columns=columns, show="headings", style="Preview.Treeview", height=14
        )
        for key, title, width in (
            ("at", "时间", 150),
            ("source", "来源", 90),
            ("kind", "类型", 80),
            ("site", "站点", 160),
            ("items", "条数", 70),
            ("errors", "失败", 60),
            ("elapsed", "耗时", 80),
        ):
            self._tree.heading(key, text=title)
            self._tree.column(key, width=width, minwidth=50, stretch=True)
        bar = scrollbar(table, self._tree.yview)
        self._tree.configure(yscrollcommand=bar.set)
        self._tree.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        self._tree.tag_configure("fail", foreground=WARN)

        tk.Label(
            shell,
            text="记录文件：data/run-history.jsonl（最多保留 500 条；"
            "计划任务、界面、命令行与 API 的每轮运行都会写一条）",
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
            anchor="w",
            justify="left",
            wraplength=800,
        ).pack(fill="x", pady=(8, 0))

        footer = tk.Frame(shell, bg=CARD)
        footer.pack(fill="x", pady=(10, 0))
        ghost_button(footer, "关闭", self.destroy).pack(side="right")
        self.bind("<Escape>", lambda _e: self.destroy())
        self._refresh()

    # ------------------------------------------------------------------

    def _refresh(self) -> None:
        site = self._site if self._filter_var.get() else ""
        rows = read_history(self._base_dir, limit=200, site=site)
        self._rows = rows
        for item in self._tree.get_children():
            self._tree.delete(item)
        for record in rows:
            errors = int(record.get("errors", 0) or 0)
            ok = bool(record.get("ok", False))
            tag = "" if ok else "fail"
            self._tree.insert(
                "",
                "end",
                values=(
                    str(record.get("at", "")),
                    _SOURCE_LABELS.get(str(record.get("source", "")), "—"),
                    _KIND_LABELS.get(str(record.get("kind", "")), "—"),
                    str(record.get("site", "")),
                    record.get("items", 0),
                    errors,
                    f"{float(record.get('elapsed', 0) or 0):.1f}s",
                ),
                tags=(tag,) if tag else (),
            )
        summary = summarize_history(self._base_dir, days=7, site=site)
        scope = f"当前站点 {site}" if site else "全部站点"
        if summary["runs"]:
            self._summary_var.set(
                f"近 7 天（{scope}）：{summary['runs']} 轮 · "
                f"{summary['items']} 条 · 失败 {summary['errors']} · "
                f"异常轮次 {summary['failed']}"
            )
        else:
            self._summary_var.set(f"近 7 天（{scope}）还没有运行记录。")


def format_recent(summary: Dict[str, Any], days: int = 7) -> str:
    """给「最近运行」卡片的一行摘要。"""
    if not summary or not summary.get("runs"):
        return f"近 {days} 天还没有运行记录"
    text = (
        f"近 {days} 天：{summary['runs']} 轮 · {summary['items']} 条"
    )
    if summary.get("errors"):
        text += f" · 失败 {summary['errors']}"
    return text
