"""任务健康面板：定时任务的上次运行、条数、失败与超期一览。

数据来源是 ``settings.json`` 里的任务描述 + ``data/run-history.jsonl`` 的运行
记录；打开时还会核对一次 Windows 计划任务是否存在（后台线程跑 PowerShell，
不阻塞窗口）。所有判断逻辑在 ``crawler/task_health.py``，和 CLI / API 共用。
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Any, Dict, List, Sequence

from ..task_health import load_scheduled_tasks, task_health
from .theme import (
    BG,
    CARD,
    CARD_X,
    CARD_Y,
    ERROR,
    FAINT,
    FONT_SMALL,
    MUTED,
    OK,
    WARN,
    DIALOG_X,
    DIALOG_Y,
    style_window,
)
from .widgets import card, ghost_button, link_button, scrollbar, section_label

_STATUS_COLORS = {
    "ok": OK,
    "warn": WARN,
    "stale": WARN,
    "fail": ERROR,
    "missing": ERROR,
    "never": MUTED,
}


class TaskHealthDialog(tk.Toplevel):
    """只读的健康表；刷新不重新打开窗口。"""

    def __init__(
        self,
        master: tk.Misc,
        base_dir: str | Path,
        tasks: Sequence[Dict[str, Any]],
    ) -> None:
        super().__init__(master)
        self._base_dir = Path(base_dir)
        self._tasks = [dict(item) for item in tasks]
        self._rows: List[Dict[str, Any]] = []
        self._checking = False
        self._queue: "queue.Queue[tuple]" = queue.Queue()

        self.title("任务健康")
        self.configure(bg=BG)
        self.geometry("900x520")
        self.minsize(760, 400)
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
        section_label(head, "任务健康", "HEALTH").pack(side="left")
        link_button(head, "刷新", self._refresh).pack(side="right")
        self._summary_var = tk.StringVar(value="正在检查…")
        tk.Label(
            shell,
            textvariable=self._summary_var,
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            anchor="w",
            justify="left",
        ).pack(fill="x", pady=(8, 8))

        table = tk.Frame(shell, bg=CARD)
        table.pack(fill="both", expand=True)
        columns = ("name", "kind", "schedule", "last", "items", "status")
        self._tree = ttk.Treeview(
            table, columns=columns, show="headings", style="Preview.Treeview", height=12
        )
        for key, title, width in (
            ("name", "任务", 190),
            ("kind", "类型", 90),
            ("schedule", "计划", 150),
            ("last", "上次运行", 180),
            ("items", "条数", 70),
            ("status", "状态", 120),
        ):
            self._tree.heading(key, text=title)
            self._tree.column(key, width=width, minwidth=50, stretch=True)
        bar = scrollbar(table, self._tree.yview)
        self._tree.configure(yscrollcommand=bar.set)
        self._tree.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        for status, color in _STATUS_COLORS.items():
            self._tree.tag_configure(status, foreground=color)

        tk.Label(
            shell,
            text="运行记录来自 data/run-history.jsonl；计划任务被删除时会标成「计划任务不存在」。"
            "超期判断按频率的 2.5 倍估算。",
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
            anchor="w",
            justify="left",
            wraplength=780,
        ).pack(fill="x", pady=(8, 0))

        footer = tk.Frame(shell, bg=CARD)
        footer.pack(fill="x", pady=(10, 0))
        tk.Label(
            footer,
            text=f"共 {len(self._tasks)} 个任务",
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            anchor="w",
        ).pack(side="left")
        ghost_button(footer, "关闭", self.destroy).pack(side="right")

        self.bind("<Escape>", lambda _e: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self._refresh()

    # ------------------------------------------------------------------

    def _refresh(self) -> None:
        if self._checking:
            return
        self._checking = True
        self._summary_var.set("正在检查系统计划任务…")

        def worker() -> None:
            try:
                from ..scheduler import list_task_names

                registered = list_task_names()
            except Exception:  # noqa: BLE001 - 查询失败按“不核对”处理
                registered = None
            try:
                tasks = self._tasks or load_scheduled_tasks(self._base_dir)
                rows = task_health(
                    self._base_dir, tasks=tasks, registered=registered
                )
                self._queue.put(("rows", rows))
            except Exception as exc:  # noqa: BLE001 - 面板不能把异常抛给 Tk
                self._queue.put(("error", f"检查失败：{exc}"))

        threading.Thread(target=worker, daemon=True).start()
        self.after(120, self._poll)

    def _poll(self) -> None:
        """主线程轮询后台结果；Tk 的 after 不能从工作线程直接调。"""
        if not self.winfo_exists():
            return
        try:
            kind, payload = self._queue.get_nowait()
        except queue.Empty:
            if self._checking:
                self.after(120, self._poll)
            return
        self._checking = False
        if kind == "rows":
            self._apply(payload)
        else:
            self._summary_var.set(str(payload))

    def _apply(self, rows: List[Dict[str, Any]]) -> None:
        self._checking = False
        self._rows = rows
        for item in self._tree.get_children():
            self._tree.delete(item)
        abnormal = 0
        for row in rows:
            last = row.get("last") or {}
            last_text = str(last.get("at") or "—")
            if last:
                last_text = last_text[5:]  # 只留 MM-DD HH:MM:SS
            items = str(last.get("items", "—")) if last else "—"
            status = str(row.get("status", ""))
            if status in ("fail", "warn", "stale", "missing"):
                abnormal += 1
            self._tree.insert(
                "",
                "end",
                values=(
                    row.get("name", ""),
                    row.get("kind_label", ""),
                    row.get("schedule", ""),
                    last_text,
                    items,
                    row.get("status_label", ""),
                ),
                tags=(status,) if status in _STATUS_COLORS else (),
            )
        if not rows:
            self._summary_var.set(
                "还没有定时任务：在「定时任务」面板里新建，或先保存一次任务。"
            )
            return
        healthy = len(rows) - abnormal
        self._summary_var.set(
            f"共 {len(rows)} 个任务：{healthy} 个正常，{abnormal} 个需要留意。"
        )
