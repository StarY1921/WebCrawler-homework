"""采集概览：三张大号状态卡 + 一条整宽的运行趋势。

参考 Resend 的指标页：留白多、层级少，数字说话。读数全部来自已有的
``metric_vars`` / 派生指标和运行历史 ``self._history``，不新增任何内核接口。
从 `app.py` 拆出的 mixin，只组合进 `CrawlerApp`，不属于公开接口。
"""

from __future__ import annotations

import tkinter as tk
from typing import Optional

from ..theme import (
    ACCENT,
    BG,
    BORDER,
    CARD,
    CARD_2,
    CARD_X,
    DIVIDER,
    ERROR,
    FAINT,
    FONT_CAPTION,
    FONT_CODE,
    FONT_DATA,
    FONT_KICKER,
    FONT_METRIC,
    FONT_SECTION,
    FONT_SMALL,
    GAP,
    MUTED,
    OK,
    TEXT,
    TREND_FILL,
    tracked,
)
from .. import effects
from ..backdrop import BackdropCanvas
from ..effects import NumberTicker
from ..motion import Tween, ease_out_expo
from ..widgets import card, link_button

# (指标键, 中文标题, 拉丁标识, 两行明细：(标签, 变量名或指标键))
_MONITOR_CARDS = (
    (
        "items", "已写入", "WRITTEN",
        (("列表页", "pages"), ("详情页", "details")),
    ),
    (
        "errors", "失败", "FAILED",
        (("错误率", "error_rate_var"), ("吞吐", "throughput_var")),
    ),
    (
        "dups", "去重", "DEDUPED",
        (("输出体积", "output_size_var"), ("库内累计", "db_total_var")),
    ),
)

_TREND_MODES = (("items", "条数"), ("elapsed", "耗时"))


class MonitorMixin:
    """采集首页的监控区：状态卡与趋势图。"""

    # ------------------------------------------------------------------
    # 构建
    # ------------------------------------------------------------------

    def _build_monitor(self, parent: tk.Frame) -> None:
        frame = BackdropCanvas(parent, "content")
        frame.grid(row=5, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)
        self._monitor_view = frame

        cards = BackdropCanvas(frame, "content")
        cards.grid(row=0, column=0, sticky="ew", pady=(0, GAP))
        self._monitor_cards: list[tk.Frame] = []
        self._monitor_tickers: dict[str, NumberTicker] = {}
        self._trend_progress = 1.0
        self._trend_tween: Optional[Tween] = None
        self._monitor_values: dict[str, tuple[tk.StringVar, tk.Label]] = {}
        self._monitor_captions: dict[str, tk.StringVar] = {}
        self._monitor_dots: dict[str, tk.Canvas] = {}
        for index, (key, title, code, rows) in enumerate(_MONITOR_CARDS):
            cards.columnconfigure(index, weight=1, uniform="monitor")
            self._build_monitor_card(cards, index, key, title, code, rows)

        self._build_trend_card(frame)
        for wrap in self._monitor_cards:
            effects.bind_card_glow(wrap)
        for key in ("items", "errors", "dups"):
            self.metric_vars[key].trace_add(
                "write", lambda *_: self._sync_monitor()
            )
        self._sync_monitor()

    def _build_monitor_card(
        self,
        parent: tk.Frame,
        index: int,
        key: str,
        title: str,
        code: str,
        rows: tuple,
    ) -> None:
        wrap = card(parent)
        wrap.grid(
            row=0, column=index, sticky="nsew",
            padx=(0 if index == 0 else GAP // 2, 0 if index == 2 else GAP // 2),
        )
        self._monitor_cards.append(wrap)
        inner = tk.Frame(wrap, bg=CARD)
        inner.pack(fill="both", expand=True, padx=CARD_X + 4, pady=(12, 8))

        head = tk.Frame(inner, bg=CARD)
        head.pack(fill="x")
        dot = tk.Canvas(head, width=8, height=8, bg=CARD, highlightthickness=0, bd=0)
        dot.pack(side="left", pady=(2, 0))
        dot.create_oval(1, 1, 7, 7, fill=FAINT, outline="", tags="dot")
        self._monitor_dots[key] = dot
        tk.Label(
            head, text=tracked(code), font=FONT_KICKER, fg=MUTED, bg=CARD,
        ).pack(side="left", padx=(8, 0))
        tk.Label(
            head, text=title, font=FONT_SMALL, fg=FAINT, bg=CARD,
        ).pack(side="right")

        # 大号读数与说明同一行：数字靠左，说明贴底线右对齐，省一整行高度
        value_row = tk.Frame(inner, bg=CARD)
        value_row.pack(fill="x", pady=(2, 4))
        value_var = tk.StringVar(value="—")
        value = tk.Label(
            value_row, textvariable=value_var, font=FONT_METRIC, fg=TEXT,
            bg=CARD, anchor="w",
        )
        value.pack(side="left")
        self._monitor_values[key] = (value_var, value)
        self._monitor_tickers[key] = NumberTicker(value, value_var)
        caption = tk.StringVar(value="")
        tk.Label(
            value_row, textvariable=caption, font=FONT_CAPTION, fg=FAINT,
            bg=CARD, anchor="e",
        ).pack(side="right", anchor="s", pady=(0, 8))
        self._monitor_captions[key] = caption

        tk.Frame(inner, bg=DIVIDER, height=1).pack(fill="x")
        row = tk.Frame(inner, bg=CARD)
        row.pack(fill="x")
        row.columnconfigure(1, weight=1)
        row.columnconfigure(4, weight=1)
        for index, (label, source) in enumerate(rows):
            var = (
                self.metric_vars[source]
                if source in self.metric_vars
                else getattr(self, source)
            )
            column = index * 3
            tk.Label(
                row, text=label, font=FONT_SMALL, fg=MUTED, bg=CARD,
            ).grid(row=0, column=column, sticky="w", pady=(6, 0))
            tk.Label(
                row, textvariable=var, font=FONT_DATA, fg=TEXT, bg=CARD,
            ).grid(row=0, column=column + 1, sticky="w", padx=(8, 0), pady=(6, 0))
            if index == 0:
                tk.Frame(row, bg=DIVIDER, width=1).grid(
                    row=0, column=2, sticky="ns", padx=12, pady=(6, 0)
                )

    def _build_trend_card(self, parent: tk.Frame) -> None:
        wrap = card(parent)
        wrap.grid(row=1, column=0, sticky="nsew")
        self._monitor_cards.append(wrap)
        self._trend_card = wrap
        inner = tk.Frame(wrap, bg=CARD)
        inner.pack(fill="both", expand=True, padx=CARD_X + 4, pady=(14, 10))

        head = tk.Frame(inner, bg=CARD)
        head.pack(fill="x")
        # 标题只占一行：衬线标题 + 拉丁标识 + 汇总，把高度留给折线
        title_row = tk.Frame(head, bg=CARD)
        title_row.pack(side="left")
        tk.Label(
            title_row, text="运行趋势", font=FONT_SECTION, fg=TEXT, bg=CARD,
        ).pack(side="left")
        tk.Label(
            title_row, text=tracked("RECENT RUNS"), font=FONT_KICKER,
            fg=FAINT, bg=CARD,
        ).pack(side="left", padx=(10, 0), pady=(4, 0))
        self._trend_total_var = tk.StringVar(value="")
        tk.Label(
            title_row, textvariable=self._trend_total_var, font=FONT_SMALL,
            fg=MUTED, bg=CARD,
        ).pack(side="left", padx=(16, 0), pady=(3, 0))

        tools = tk.Frame(head, bg=CARD)
        tools.pack(side="right")
        link_button(tools, "全部历史", self._show_history).pack(side="right")
        link_button(tools, "打开输出", self._open_last_output).pack(
            side="right", padx=(0, 16)
        )
        link_button(tools, "载入上次", self._load_last_run).pack(
            side="right", padx=(0, 16)
        )
        segment = tk.Frame(
            tools, bg=BG, highlightbackground=BORDER, highlightthickness=1,
        )
        segment.pack(side="right", padx=(0, 22))
        self._trend_mode = "items"
        self._trend_tabs: dict[str, tk.Label] = {}
        for mode, label in _TREND_MODES:
            tab = tk.Label(
                segment, text=label, font=FONT_SMALL, padx=12, pady=3,
                cursor="hand2",
            )
            tab.pack(side="left")
            tab.bind("<Button-1>", lambda _e, m=mode: self._set_trend_mode(m))
            self._trend_tabs[mode] = tab
        self._paint_trend_tabs()

        self._trend_canvas = tk.Canvas(
            inner, bg=CARD, highlightthickness=0, bd=0, height=96,
        )
        self._trend_canvas.pack(fill="both", expand=True, pady=(8, 0))
        self._trend_hover: Optional[int] = None
        self._trend_points: list[tuple[float, float, dict]] = []
        self._trend_canvas.bind("<Configure>", lambda _e: self._draw_trend())
        self._trend_canvas.bind("<Motion>", self._trend_motion)
        self._trend_canvas.bind("<Leave>", lambda _e: self._trend_motion(None))

    # ------------------------------------------------------------------
    # 状态卡
    # ------------------------------------------------------------------

    def _sync_monitor(self) -> None:
        values = getattr(self, "_monitor_values", None)
        if not values:
            return
        series = self._trend_series()
        last = series[-1] if series else None
        for key, (var, label) in values.items():
            live = str(self.metric_vars[key].get())
            caption = self._monitor_captions[key]
            dot_color = FAINT
            if live not in ("—", ""):
                self._monitor_tickers[key].set(live)
                label.configure(fg=TEXT)
                running = self.worker is not None and self.worker.is_alive()
                caption.set("本次运行 · 实时" if running else "本次运行")
                number = _as_int(live)
                if key == "errors" and number:
                    dot_color = ERROR
                elif key == "items":
                    dot_color = ACCENT if running else (OK if number else FAINT)
            elif last is not None and key in last:
                self._monitor_tickers[key].set(str(last.get(key, 0)))
                label.configure(fg=MUTED)
                caption.set(f"上一轮 · {str(last.get('time', ''))[5:]}")
                if key == "errors" and last.get("errors"):
                    dot_color = ERROR
            else:
                var.set("—")
                label.configure(fg=FAINT)
                caption.set(self._monitor_empty_caption(key, last))
            dot = self._monitor_dots.get(key)
            if dot is not None:
                dot.itemconfigure("dot", fill=dot_color)

    def _monitor_empty_caption(self, key: str, last: Optional[dict]) -> str:
        """没有读数时的说明：去重数给出当前站点的去重键，别只丢一个破折号。"""
        if key == "dups":
            site = self._current_site()
            if site is not None and site.unique_by:
                text = "、".join(site.unique_by)
                return f"去重键 {text}" if len(text) <= 22 else f"去重键 {len(site.unique_by)} 个"
            if site is not None:
                return "未设去重键"
        return "跑一轮后显示" if last is None else "本轮开始后统计"

    # ------------------------------------------------------------------
    # 趋势图
    # ------------------------------------------------------------------

    def _set_trend_mode(self, mode: str) -> None:
        if mode == self._trend_mode:
            return
        self._trend_mode = mode
        self._paint_trend_tabs()
        self._start_trend_intro()

    def _paint_trend_tabs(self) -> None:
        for mode, tab in self._trend_tabs.items():
            active = mode == self._trend_mode
            tab.configure(
                bg=CARD_2 if active else BG,
                fg=TEXT if active else FAINT,
            )

    def _refresh_monitor(self) -> None:
        """历史变化后：重读运行历史，状态卡的「上一轮」与趋势图一起刷新。"""
        self._trend_cache = self._load_run_series()
        self._sync_monitor()
        self._start_trend_intro()

    def _start_trend_intro(self) -> None:
        """趋势线从左到右画入；强度为 off 或系统减少动画时直接画完。"""
        if self._trend_tween is not None:
            self._trend_tween.cancel()
            self._trend_tween = None
        canvas = getattr(self, "_trend_canvas", None)
        visible = getattr(self, "_view", "collect") == "collect"
        if canvas is None or not visible or not effects.enabled("simple"):
            self._trend_progress = 1.0
            self._draw_trend()
            return
        self._trend_progress = 0.0

        def frame(t: float) -> None:
            self._trend_progress = t
            self._draw_trend()

        duration = 820 if effects.enabled("rich") else 560
        self._trend_tween = Tween(canvas, duration, frame, ease_out_expo, frame_ms=26)
        self._trend_tween.start()

    def _load_run_series(self) -> list[dict]:
        """近 20 轮，旧 → 新。

        优先读内核的 data/run-history.jsonl（界面 / 命令行 / 计划任务 / API
        都会写），读不到再退回界面自己记的最近 12 轮。只读，不改记录格式。
        """
        records: list[dict] = []
        try:
            from ...history import read_history

            for raw in read_history(self.base_dir, limit=40):
                if str(raw.get("kind", "run")) != "run":
                    continue
                records.append(
                    {
                        "time": str(raw.get("at", ""))[:16],
                        "site": raw.get("site", ""),
                        "items": raw.get("items", 0),
                        "errors": raw.get("errors", 0),
                        "elapsed": raw.get("elapsed", 0),
                        "source": raw.get("source", ""),
                    }
                )
                if len(records) >= 20:
                    break
        except Exception:  # noqa: BLE001 - 历史只是附加读数
            records = []
        if not records:
            records = list(getattr(self, "_history", []))[:12]
        return list(reversed(records))

    def _trend_series(self) -> list[dict]:
        cache = getattr(self, "_trend_cache", None)
        if cache is None:
            cache = self._trend_cache = self._load_run_series()
        return cache

    def _draw_trend(self) -> None:
        canvas = getattr(self, "_trend_canvas", None)
        if canvas is None:
            return
        try:
            width = canvas.winfo_width()
            height = canvas.winfo_height()
        except tk.TclError:
            return
        canvas.delete("all")
        self._trend_points = []
        series = self._trend_series()
        mode = self._trend_mode
        unit = "条" if mode == "items" else "s"
        total = sum(_as_float(entry.get(mode)) for entry in series)
        if series:
            self._trend_total_var.set(
                f"近 {len(series)} 轮 · 共 {total:.0f} 条"
                if mode == "items"
                else f"近 {len(series)} 轮 · 平均 {total / len(series):.1f}s"
            )
        else:
            self._trend_total_var.set("")
        if width <= 40 or height <= 40:
            return

        left, right, top, bottom = 4, 52, 14, 28
        plot_w = width - left - right
        plot_h = height - top - bottom
        if not series:
            for step in range(3):
                y = top + plot_h * step / 2
                canvas.create_line(
                    left, y, left + plot_w, y, fill=DIVIDER, dash=(2, 4),
                )
            canvas.create_text(
                left + plot_w / 2, top + plot_h / 2 - 10,
                text="还没有运行记录", font=FONT_SECTION, fill=MUTED,
            )
            canvas.create_text(
                left + plot_w / 2, top + plot_h / 2 + 18,
                text="跑完一轮，这里会画出每轮写入条数与耗时的走势",
                font=FONT_SMALL, fill=FAINT,
            )
            return

        values = [_as_float(entry.get(mode)) for entry in series]
        peak = max(values) if values else 0.0
        ceiling = _nice_ceiling(peak)
        # 三条刻度：上限 / 一半 / 零，读起来干净
        for step in range(3):
            ratio = step / 2
            y = top + plot_h * ratio
            canvas.create_line(left, y, left + plot_w, y, fill=DIVIDER)
            label = ceiling * (1 - ratio)
            canvas.create_text(
                width - 4, y, anchor="e",
                text=_axis_label(label, unit), font=FONT_CODE, fill=FAINT,
            )

        count = len(values)
        points: list[tuple[float, float]] = []
        for index, value in enumerate(values):
            x = left + (plot_w * index / (count - 1) if count > 1 else plot_w / 2)
            y = top + plot_h * (1 - (value / ceiling if ceiling else 0))
            points.append((x, y))
            self._trend_points.append((x, y, series[index]))

        base = top + plot_h
        progress = max(0.0, min(1.0, getattr(self, "_trend_progress", 1.0)))
        shown = _clip_progress(points, left + plot_w * progress) if progress < 1.0 else points
        if count > 1 and len(shown) > 1:
            area = [shown[0][0], base]
            for x, y in shown:
                area.extend((x, y))
            area.extend((shown[-1][0], base))
            canvas.create_polygon(area, fill=TREND_FILL, outline="")
            flat = [coord for point in shown for coord in point]
            canvas.create_line(flat, fill=MUTED, width=2)
        reach = left + plot_w * progress
        for index, (x, y) in enumerate(points):
            if x > reach + 0.5:
                break
            entry = series[index]
            latest = index == count - 1
            outline = ERROR if entry.get("errors") else (ACCENT if latest else MUTED)
            radius = 4 if latest else 3
            canvas.create_oval(
                x - radius, y - radius, x + radius, y + radius,
                fill=ACCENT if latest else CARD, outline=outline, width=1.5,
            )

        if progress < 1.0:
            return
        # 横轴只标首尾和最新一轮，避免挤成一排日期
        marks = {0, count - 1}
        for index in sorted(marks):
            x = points[index][0]
            anchor = "w" if index == 0 and count > 1 else ("e" if count > 1 else "center")
            canvas.create_text(
                x, base + 14, anchor=anchor,
                text=str(series[index].get("time", ""))[5:],
                font=FONT_CODE, fill=FAINT,
            )
        if self._trend_hover is not None and self._trend_hover < count:
            self._draw_trend_hover(self._trend_hover, top, base, unit)

    def _draw_trend_hover(self, index: int, top: float, base: float, unit: str) -> None:
        canvas = self._trend_canvas
        x, y, entry = self._trend_points[index]
        canvas.create_line(x, top, x, base, fill=BORDER, tags="hover")
        mode = self._trend_mode
        value = _as_float(entry.get(mode))
        text = (
            f"{entry.get('site', '') or '—'}  ·  "
            + (f"{value:.0f} 条" if mode == "items" else f"{value:.1f}s")
            + f"  ·  {str(entry.get('time', ''))[5:]}"
        )
        item = canvas.create_text(
            0, 0, anchor="nw", text=text, font=FONT_SMALL, fill=TEXT, tags="hover",
        )
        x1, y1, x2, y2 = canvas.bbox(item)
        box_w, box_h = x2 - x1 + 20, y2 - y1 + 12
        width = canvas.winfo_width()
        bx = min(max(4, x - box_w / 2), width - box_w - 56)
        by = max(2, y - box_h - 12)
        canvas.coords(item, bx + 10, by + 6)
        rect = canvas.create_rectangle(
            bx, by, bx + box_w, by + box_h, fill=CARD_2, outline=BORDER,
            tags="hover",
        )
        canvas.tag_lower(rect, item)

    def _trend_motion(self, event) -> None:
        points = getattr(self, "_trend_points", [])
        index: Optional[int] = None
        if event is not None and points:
            index = min(
                range(len(points)), key=lambda i: abs(points[i][0] - event.x)
            )
            if abs(points[index][0] - event.x) > 48:
                index = None
        if index != self._trend_hover:
            self._trend_hover = index
            self._draw_trend()


def _as_float(value: object) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


def _as_int(value: object) -> int:
    try:
        return int(float(str(value)))
    except (TypeError, ValueError):
        return 0


def _nice_ceiling(value: float) -> float:
    """纵轴上限取 1 / 2 / 5 × 10ⁿ，刻度读起来是整数。"""
    if value <= 0:
        return 1.0
    magnitude = 1.0
    while magnitude * 10 <= value:
        magnitude *= 10
    while magnitude > value:
        magnitude /= 10
    for factor in (1, 2, 5, 10):
        if magnitude * factor >= value:
            return magnitude * factor
    return magnitude * 10


def _axis_label(value: float, unit: str) -> str:
    suffix = "s" if unit == "s" else ""
    if value >= 1000:
        return f"{value / 1000:g}k{suffix}"
    if value == int(value):
        return f"{int(value)}{suffix}"
    return f"{value:.1f}{suffix}"


def _clip_progress(
    points: list[tuple[float, float]], limit_x: float
) -> list[tuple[float, float]]:
    """折线只取 x 不超过 limit_x 的部分；最后一段按比例插值，画入时线头平滑。"""
    shown: list[tuple[float, float]] = []
    for index, (x, y) in enumerate(points):
        if x <= limit_x:
            shown.append((x, y))
            continue
        if shown:
            px, py = points[index - 1]
            span = x - px
            if span > 0:
                ratio = (limit_x - px) / span
                shown.append((limit_x, py + (y - py) * ratio))
        break
    return shown
