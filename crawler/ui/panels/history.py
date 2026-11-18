"""运行历史面板：最近 12 次运行、打开输出与重跑。

从 `app.py` 拆出的 mixin，只组合进 `CrawlerApp`，不属于公开接口。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from tkinter import messagebox
from typing import Optional

from ..common import open_path, to_float as _to_float


class HistoryMixin:
    """最近运行列表与重跑入口。"""

    # 运行历史
    # ------------------------------------------------------------------

    def _refresh_history(self) -> None:
        table = getattr(self, "history_table", None)
        if table is None:
            return
        for iid in table.get_children():
            table.delete(iid)
        self._history_map.clear()
        for entry in self._history:
            if entry.get("stopped"):
                state = "已停止"
            elif entry.get("errors"):
                state = "有失败"
            else:
                state = "完成"
            iid = table.insert(
                "",
                "end",
                values=(
                    entry.get("time", ""),
                    entry.get("site", ""),
                    entry.get("items", 0),
                    f"{float(entry.get('elapsed', 0)):.1f}s",
                    state,
                ),
            )
            self._history_map[iid] = entry
        if self._history:
            self.history_note_var.set(f"{len(self._history)} 条 · 双击打开输出")
        else:
            self.history_note_var.set("还没有运行记录")
            table.insert(
                "", "end", values=("暂无记录", "跑一次后会留在这里", "", "", ""),
                tags=("empty",),
            )
        self._refresh_stats_idle()

    def _record_history(self, stats, out_base: Path, *, stopped: bool) -> None:
        self._history.insert(
            0,
            {
                "time": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "site": self._selected_key() or "",
                "items": stats.items,
                "pages": stats.pages,
                "errors": stats.errors,
                "elapsed": round(stats.elapsed, 1),
                "output": str(out_base.parent),
                "stopped": stopped,
                "max_pages": self._max_pages_run,
                "limit": self._limit_run,
                "delay": _to_float(self.delay_var.get(), 1.0),
                "format": self.format_var.get(),
            },
        )
        del self._history[12:]
        # 同一轮也写进 data/run-history.jsonl，任务健康 / API / 运行历史窗口共用
        try:
            from ...history import record_run

            record_run(
                self.base_dir,
                kind="run",
                site=self._selected_key() or "",
                ok=stats.errors == 0,
                items=stats.items,
                errors=stats.errors,
                elapsed=stats.elapsed,
                added=stats.added,
                changed=stats.changed,
                output=str(out_base.parent),
                source="gui",
                note="已停止" if stopped else "",
            )
        except Exception:  # noqa: BLE001 - 运行历史是附加能力
            pass
        self._refresh_history_summary()
        self._refresh_history()
        self._refresh_recent()

    def _refresh_history_summary(self) -> None:
        """「最近运行」卡片上的一行近 7 天汇总。"""
        var = getattr(self, "_history_summary_var", None)
        if var is None:
            return
        try:
            from ...history import summarize_history
            from ..history_dialog import format_recent

            var.set(format_recent(summarize_history(self.base_dir, days=7)))
        except Exception:  # noqa: BLE001 - 摘要失败不影响界面
            var.set("运行历史读取失败")

    def _selected_history(self) -> Optional[dict]:
        table = getattr(self, "history_table", None)
        if table is None:
            return None
        selection = table.selection()
        if not selection:
            return None
        return self._history_map.get(selection[0])

    def _open_history_output(self) -> None:
        entry = self._selected_history()
        if entry is None:
            messagebox.showinfo("提示", "先在下面选一条运行记录。")
            return
        path = Path(entry.get("output", ""))
        if not path.is_dir():
            messagebox.showinfo("提示", f"目录不存在：{path}")
            return
        open_path(path)

    def _rerun_history(self) -> None:
        entry = self._selected_history()
        if entry is None:
            messagebox.showinfo("提示", "先在下面选一条运行记录。")
            return
        key = str(entry.get("site", ""))
        if key not in self.config.sites:
            messagebox.showwarning("站点不存在", f"配置里已经没有 {key}。")
            return
        self._reload_sites(select=key)
        self.max_pages_var.set(str(entry.get("max_pages", 1)))
        self.limit_var.set(str(entry.get("limit", 0)))
        self.delay_var.set(f"{float(entry.get('delay', 1.0)):g}")
        self.format_var.set(str(entry.get("format", "both")))
        self._start()

    # ------------------------------------------------------------------
