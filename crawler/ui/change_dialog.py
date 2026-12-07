"""变更差异窗口：本轮差异 + 历史时间线。

左侧列表是最近若干轮的变更摘要（每轮一行），选中后右侧表格展示那一轮的
新增键与字段级旧值 / 新值；「本轮」永远排在最上面。
数据来自 `<输出前缀>.changes.json`（本轮）与 `.changes.history.jsonl`（历史）。
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Any, Dict, List

from ..config import SiteConfig
from ..snapshot import changes_path, load_changes, read_change_history
from .theme import (
    BG,
    BORDER,
    CARD,
    CARD_X,
    CARD_Y,
    FAINT,
    FONT_CODE,
    FONT_SMALL,
    INPUT_BG,
    MUTED,
    TEXT,
    WARN,
    DIALOG_X,
    DIALOG_Y,
    style_window,
)
from .widgets import card, ghost_button, scrollbar, section_label


class ChangeDialog(tk.Toplevel):
    """只读：本轮与历史变更明细。"""

    def __init__(self, master: tk.Misc, site: SiteConfig, base_path: str | Path) -> None:
        super().__init__(master)
        self._site = site
        self._base = Path(base_path)
        self._payload = load_changes(self._base) or {}
        self._history = read_change_history(self._base, limit=50)
        self._entries: List[Dict[str, Any]] = []
        if self._payload:
            self._entries.append({"label": "本轮", "payload": self._payload})
        self._entries.extend(
            {
                "label": _history_label(entry),
                "payload": entry,
            }
            for entry in self._history
        )

        self.title(f"变更 · {site.key}")
        self.configure(bg=BG)
        self.geometry("980x600")
        self.minsize(800, 460)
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
        section_label(head, "变更明细", "CHANGES").pack(side="left")
        tk.Label(
            head,
            text=changes_path(self._base).name,
            font=FONT_CODE,
            fg=FAINT,
            bg=CARD,
        ).pack(side="right")

        self._summary_var = tk.StringVar(value="")
        tk.Label(
            shell,
            textvariable=self._summary_var,
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            anchor="w",
            justify="left",
        ).pack(fill="x", pady=(6, 2))
        self._note_var = tk.StringVar(value="")
        tk.Label(
            shell,
            textvariable=self._note_var,
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
            anchor="w",
            justify="left",
        ).pack(fill="x", pady=(0, 8))

        body = tk.Frame(shell, bg=CARD)
        body.pack(fill="both", expand=True)

        left = tk.Frame(body, bg=CARD, width=220)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        tk.Label(
            left, text="时间线", font=FONT_CODE, fg=FAINT, bg=CARD, anchor="w"
        ).pack(fill="x")
        list_wrap = tk.Frame(left, bg=CARD)
        list_wrap.pack(fill="both", expand=True, pady=(6, 0))
        self._listbox = tk.Listbox(
            list_wrap,
            bg=INPUT_BG,
            fg=TEXT,
            selectbackground=INPUT_BG,
            selectforeground=TEXT,
            highlightthickness=1,
            highlightbackground=BORDER,
            bd=0,
            font=FONT_SMALL,
            activestyle="none",
        )
        bar = scrollbar(list_wrap, self._listbox.yview)
        self._listbox.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self._listbox.pack(side="left", fill="both", expand=True)
        self._listbox.bind("<<ListboxSelect>>", self._on_select)

        right = tk.Frame(body, bg=CARD)
        right.pack(side="left", fill="both", expand=True, padx=(14, 0))
        table = tk.Frame(right, bg=CARD)
        table.pack(fill="both", expand=True)
        columns = ("key", "field", "before", "after")
        self._tree = ttk.Treeview(
            table,
            columns=columns,
            show="headings",
            style="Preview.Treeview",
            height=14,
        )
        for name, title, width in (
            ("key", "条目键", 190),
            ("field", "字段", 120),
            ("before", "旧值", 300),
            ("after", "新值", 300),
        ):
            self._tree.heading(name, text=title)
            self._tree.column(name, width=width, minwidth=60, stretch=True)
        bar = scrollbar(table, self._tree.yview)
        self._tree.configure(yscrollcommand=bar.set)
        self._tree.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")

        footer = tk.Frame(shell, bg=CARD)
        footer.pack(fill="x", pady=(10, 0))
        tk.Label(
            footer,
            text="只报新增 / 变化，不报消失；历史保留最近 100 轮。",
            font=FONT_SMALL,
            fg=WARN,
            bg=CARD,
            anchor="w",
        ).pack(side="left", fill="x", expand=True)
        ghost_button(footer, "打开输出目录", self._open_folder).pack(side="right")
        ghost_button(footer, "关闭", self.destroy).pack(side="right", padx=(0, 10))
        self.bind("<Escape>", lambda _e: self.destroy())

        for entry in self._entries:
            self._listbox.insert("end", entry["label"])
        if self._entries:
            self._listbox.selection_set(0)
            self._render(self._entries[0]["payload"])

    # ------------------------------------------------------------------

    def _on_select(self, _event=None) -> None:
        selection = self._listbox.curselection()
        if not selection:
            return
        index = int(selection[0])
        if 0 <= index < len(self._entries):
            self._render(self._entries[index]["payload"])

    def _render(self, payload: Dict[str, Any]) -> None:
        for item in self._tree.get_children():
            self._tree.delete(item)
        added = int(payload.get("added") or 0)
        changed = int(payload.get("changed") or 0)
        total = int(payload.get("total") or 0)
        baseline = bool(payload.get("baseline"))
        generated = str(payload.get("generated_at") or payload.get("at") or "—")
        if baseline:
            self._summary_var.set(f"基线（{total} 条）；这一轮不比较变更")
            self._note_var.set(f"生成时间 {generated}")
        else:
            self._summary_var.set(
                f"新增 {added} 条 · 字段变化 {changed} 条 · 本轮共 {total} 条"
            )
            self._note_var.set(f"生成时间 {generated}（只报新增/变化，不报消失）")

        for key in payload.get("added_keys") or []:
            self._tree.insert("", "end", values=(key, "（新增）", "", ""))
        for item in payload.get("changed_items") or []:
            key = str(item.get("key") or "")
            fields = item.get("fields") or {}
            if not fields:
                self._tree.insert("", "end", values=(key, "（内容变化）", "", ""))
                continue
            for name, values in fields.items():
                before, after = (list(values) + ["", ""])[:2]
                self._tree.insert("", "end", values=(key, name, before, after))

    def _open_folder(self) -> None:
        import os
        import subprocess
        import sys

        folder = self._base.parent if self._base.parent.exists() else Path.cwd()
        try:
            if sys.platform == "win32":
                os.startfile(str(folder))  # noqa: S606
            else:
                subprocess.Popen(["xdg-open", str(folder)])
        except OSError:
            pass


def _history_label(entry: Dict[str, Any]) -> str:
    when = str(entry.get("at") or "")
    when = when[5:] if len(when) >= 16 else when or "—"
    if entry.get("baseline"):
        return f"{when} · 基线"
    return f"{when} · +{int(entry.get('added') or 0)} ~{int(entry.get('changed') or 0)}"
