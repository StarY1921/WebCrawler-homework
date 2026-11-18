"""变更差异窗口：读取 <输出前缀>.changes.json，列出新增与字段变化。"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk

from ..config import SiteConfig
from ..snapshot import changes_path, load_changes
from .theme import (
    BG,
    CARD,
    CARD_X,
    CARD_Y,
    FAINT,
    FONT_CODE,
    FONT_SMALL,
    MUTED,
    OK,
    WARN,
)
from .widgets import card, ghost_button, scrollbar, section_label


class ChangeDialog(tk.Toplevel):
    """只读：最近一次运行的变更明细。"""

    def __init__(self, master: tk.Misc, site: SiteConfig, base_path: str | Path) -> None:
        super().__init__(master)
        self._site = site
        self._base = Path(base_path)
        self._payload = load_changes(self._base) or {}

        self.title(f"变更 · {site.key}")
        self.configure(bg=BG)
        self.geometry("880x560")
        self.minsize(720, 440)
        self.transient(master.winfo_toplevel())
        self.grab_set()

        outer = tk.Frame(self, bg=BG, padx=16, pady=14)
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

        added = int(self._payload.get("added") or 0)
        changed = int(self._payload.get("changed") or 0)
        total = int(self._payload.get("total") or 0)
        baseline = bool(self._payload.get("baseline"))
        generated = str(self._payload.get("generated_at") or "—")
        if baseline:
            summary = f"基线已建立（{total} 条）；下次运行开始比较"
            color = MUTED
        else:
            summary = f"新增 {added} 条 · 字段变化 {changed} 条 · 本轮共 {total} 条"
            color = OK if (added or changed) else MUTED
        tk.Label(
            shell,
            text=summary,
            font=FONT_SMALL,
            fg=color,
            bg=CARD,
            anchor="w",
        ).pack(fill="x", pady=(6, 2))
        tk.Label(
            shell,
            text=f"生成时间 {generated}（只报新增/变化，不报消失）",
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
            anchor="w",
        ).pack(fill="x", pady=(0, 8))

        table = tk.Frame(shell, bg=CARD)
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
            ("field", "字段", 130),
            ("before", "旧值", 260),
            ("after", "新值", 260),
        ):
            self._tree.heading(name, text=title)
            self._tree.column(name, width=width, minwidth=60, stretch=True)
        bar = scrollbar(table, self._tree.yview)
        self._tree.configure(yscrollcommand=bar.set)
        self._tree.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")

        self._populate()

        footer = tk.Frame(shell, bg=CARD)
        footer.pack(fill="x", pady=(10, 0))
        tk.Label(
            footer,
            text="完整记录见 .changes.json；点「打开输出目录」可直接查看文件。",
            font=FONT_SMALL,
            fg=WARN,
            bg=CARD,
            anchor="w",
        ).pack(side="left", fill="x", expand=True)
        ghost_button(footer, "打开输出目录", self._open_folder).pack(side="right")
        ghost_button(footer, "关闭", self.destroy).pack(side="right", padx=(0, 10))
        self.bind("<Escape>", lambda _e: self.destroy())

    def _populate(self) -> None:
        for item in self._tree.get_children():
            self._tree.delete(item)
        for key in self._payload.get("added_keys") or []:
            self._tree.insert("", "end", values=(key, "（新增）", "", ""))
        for item in self._payload.get("changed_items") or []:
            key = str(item.get("key") or "")
            fields = item.get("fields") or {}
            if not fields:
                self._tree.insert("", "end", values=(key, "（内容变化）", "", ""))
                continue
            for name, values in fields.items():
                before, after = (values + ["", ""])[:2]
                self._tree.insert(
                    "", "end", values=(key, name, before, after)
                )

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
