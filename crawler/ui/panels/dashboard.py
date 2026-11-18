"""运行仪表盘：吞吐 / 错误率 / 输出体积与读数动画。

从 `app.py` 拆出的 mixin，只组合进 `CrawlerApp`，不属于公开接口。
"""

from __future__ import annotations

import time
import tkinter as tk

from ..common import to_float as _to_float
from ..fx import lerp_color
from ..theme import ACCENT, ERROR, TEXT


class DashboardMixin:
    """运行结束后的派生指标与主视觉读数。"""

    # 仪表盘：吞吐 / 错误率 / 输出体积
    # ------------------------------------------------------------------

    def _reset_dashboard(self) -> None:
        self.throughput_var.set("—")
        self.error_rate_var.set("—")
        self.output_size_var.set("—")
        self.db_total_var.set("—")
        spark = getattr(self, "page_spark", None)
        if spark is not None:
            spark.reset()
        note = getattr(self, "page_spark_note_var", None)
        if note is not None:
            note.set("—")
        composition = getattr(self, "composition", None)
        if composition is not None:
            composition.reset()
        errors_label = self.metric_labels.get("errors")
        if errors_label is not None:
            errors_label.configure(fg=TEXT)

    def _update_derived(self, final: bool = False) -> None:
        if not hasattr(self, "throughput_var"):
            return
        items = self._metric_value("items")
        pages = self._metric_value("pages")
        details = self._metric_value("details")
        dups = self._metric_value("dups")
        errors = self._metric_value("errors")
        composition = getattr(self, "composition", None)
        if composition is not None:
            composition.set_values((pages, details, items, dups))
        spark = getattr(self, "page_spark", None)
        note = getattr(self, "page_spark_note_var", None)
        if spark is not None and note is not None:
            stats = spark.stats()
            if stats["count"]:
                note.set(
                    f"末 {stats['last']:.1f}s · 均 {stats['avg']:.1f}s"
                )
            else:
                note.set("—")
        errors_label = self.metric_labels.get("errors")
        if errors_label is not None:
            errors_label.configure(fg=ERROR if errors else TEXT)
        elapsed = _to_float(self.metric_vars["elapsed"].get(), 0.0)
        if self._crawl_started_at > 0:
            # 指标里的耗时保留 1 位小数，短任务会显示 0.0；用原始时间算吞吐更稳
            elapsed = max(elapsed, time.monotonic() - self._crawl_started_at)
        if items > 0 and elapsed > 0:
            self.throughput_var.set(f"{items / elapsed:.2f} 条/s")
        elif final:
            self.throughput_var.set("0.00 条/s")
        requests = pages + details + errors
        if requests > 0:
            self.error_rate_var.set(f"{errors / requests:.1%}")
        elif final:
            self.error_rate_var.set("0.0%")
        running = self.worker is not None and self.worker.is_alive()
        try:
            self.header.set_telemetry(
                running, not running and errors > 0, pages, items
            )
        except tk.TclError:
            pass

    @staticmethod
    def _format_size(size: int) -> str:
        if size < 1024:
            return f"{size} B"
        if size < 1024 * 1024:
            return f"{size / 1024:.1f} KB"
        return f"{size / (1024 * 1024):.2f} MB"

    # ------------------------------------------------------------------
    # 仪表读数：小幅变化直接跳，大幅变化滚动到位，主数字再闪一下
    # ------------------------------------------------------------------

    def _metric_value(self, key: str) -> int:
        return self._metric_values.get(key, 0)

    def _set_metric(self, key: str, value: object) -> None:
        var = self.metric_vars[key]
        text = str(value)
        try:
            target = int(text)
        except ValueError:
            # 小数秒、失败占位符「!」这类非整数读数直接显示
            var.set(text)
            return

        job = self._metric_jobs.pop(key, None)
        if job is not None:
            try:
                self.root.after_cancel(job)
            except tk.TclError:
                pass

        start = self._metric_values.get(key, 0)
        self._metric_values[key] = target
        if target == start:
            var.set(str(target))
        elif abs(target - start) >= 6:
            steps = 10

            def step(index: int) -> None:
                var.set(str(start + round((target - start) * index / steps)))
                if index < steps:
                    self._metric_jobs[key] = self.root.after(
                        30, lambda: step(index + 1)
                    )
                else:
                    self._metric_jobs.pop(key, None)

            step(0)
        else:
            var.set(str(target))

        if key == "items":
            if not self._hero_unit.winfo_ismapped():
                self._hero_unit.pack(side="left", padx=(4, 0), pady=(8, 0))
            self._flash_hero()

    def _flash_hero(self) -> None:
        """主数字每写入一批就提亮一下，像仪表读数在刷新。"""
        label = self.metric_labels.get("items")
        if label is None:
            return
        if self._hero_job is not None:
            try:
                self.root.after_cancel(self._hero_job)
            except tk.TclError:
                pass
            self._hero_job = None
        frames = 3

        def step(index: int) -> None:
            if not label.winfo_exists():
                return
            if index >= frames:
                label.configure(fg=TEXT)
                self._hero_job = None
                return
            label.configure(
                fg=lerp_color(ACCENT, TEXT, index / frames)
            )
            self._hero_job = self.root.after(45, lambda: step(index + 1))

        step(0)

    # ------------------------------------------------------------------
