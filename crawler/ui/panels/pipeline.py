"""流水线画布：处理流程和规则布局。规则视图包含四张浮动卡（站点 → 列表 → 详情 → 落盘）+ 右侧抽屉。

参考 Railway 的项目画布：卡片之间用带箭头的直角折线相连，点卡片打开该环节的
编辑器，运行中卡片实时显示阶段状态和计数，连向当前阶段的那条线会流动。
卡片可以轻拖，位置按站点记在界面本地设置里（不进 sites.yaml）；不做无限缩放，
也不是节点编辑器。画布下方有一条本次运行读数带，抽屉收纳日志、本次明细与活动。
从 `app.py` 拆出的 mixin，只组合进 `CrawlerApp`，不属于公开接口。
"""

from __future__ import annotations

import time
import tkinter as tk
import tkinter.font as tkfont
from typing import Optional
from urllib.parse import urlparse

from .. import effects
from ..backdrop import PITCH, brackets, dotted_rows, horizon, orbit_rings, stars
from ..motion import color as mix_color, wave
from ..theme import (
    ACCENT,
    ACCENT_DIM,
    ACCENT_SOFT,
    ACCENT_SOFT_2,
    BG,
    BORDER,
    BORDER_STRONG,
    CARD,
    CARD_2,
    DIVIDER,
    ERROR,
    ERROR_BG,
    FAINT,
    FLOW_DOT,
    FONT_CAPTION,
    FONT_CODE,
    FONT_KICKER,
    FONT_METRIC,
    FONT_SECTION,
    FONT_SMALL,
    MUTED,
    OK,
    RADIUS,
    TEXT,
    WARN,
    tracked,
)
from ..process_map import ProcessMap
from ..widgets import (
    Choice,
    ghost_button,
    hairline,
    link_button,
    primary_button,
    rounded_rect,
    secondary_button,
)

# (标题, 拉丁标识, 编辑器里对应的分区标题)
_PIPE_STAGES = (
    ("站点", "SOURCE", "基本信息"),
    ("列表", "LIST", "列表页"),
    ("详情", "DETAIL", "详情页（可选）"),
    ("落盘", "OUTPUT", "去重与高级"),
)
# 每张卡的实时计数读哪个指标
_PIPE_COUNTERS = ("elapsed", "pages", "details", "items")
_PIPE_UNITS = ("s", "页", "页", "条")
# 画布下方读数带：(标签, 指标键, 单位)
_PIPE_BAND = (
    ("列表页", "pages", ""),
    ("详情页", "details", ""),
    ("已写入", "items", ""),
    ("失败", "errors", ""),
    ("耗时", "elapsed", "s"),
)
_DRAWER_TABS = (("log", "日志"), ("run", "本次"), ("activity", "活动"))
DRAWER_MIN, DRAWER_MAX = 380, 440
_DOT_STEP = 22
_FLOW_PERIOD = 12


class PipelineMixin:
    """流水线视图与右侧抽屉。"""

    # ------------------------------------------------------------------
    # 构建
    # ------------------------------------------------------------------

    def _build_pipeline(self, parent: tk.Frame) -> None:
        frame = tk.Frame(parent, bg=BG)
        frame.grid(row=6, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        self._pipeline_view = frame

        stage = tk.Frame(
            frame, bg=BG, highlightbackground=BORDER, highlightthickness=1,
        )
        stage.grid(row=0, column=0, sticky="nsew")
        stage.columnconfigure(0, weight=1)
        stage.rowconfigure(2, weight=1)
        self._pipe_stage = stage
        self._build_pipe_toolbar(stage)
        hairline(stage, BORDER).grid(row=0, column=0, sticky="sew")

        canvas = tk.Canvas(stage, bg=BG, highlightthickness=0, bd=0)
        canvas.grid(row=2, column=0, sticky="nsew")
        self._pipe_canvas = canvas
        self._process_map = ProcessMap(stage, self)
        self._process_map.grid(row=2, column=0, sticky="nsew")
        tabs = tk.Frame(stage, bg=BG)
        tabs.grid(row=1, column=0, sticky="ew", padx=18, pady=(10, 0))
        self._map_tab = Choice(tabs, "处理流程", lambda: self._show_process(True))
        self._map_tab.pack(side="left")
        self._rule_tab = Choice(tabs, "规则布局", lambda: self._show_process(False))
        self._rule_tab.pack(side="left", padx=6)
        self._map_status = tk.Label(tabs, bg=BG, font=FONT_SMALL, fg=MUTED)
        self._map_status.pack(side="right")
        self._map_tab.select(True)
        canvas.grid_remove()
        # 卡片偏移按画布宽高取比例保存：窗口缩放后位置仍然合理
        self._pipe_frac: dict[int, tuple[float, float]] = {}
        self._pipe_rects: dict[int, tuple[float, float, float, float]] = {}
        self._pipe_drag: Optional[dict] = None
        self._pipe_hover: Optional[int] = None
        self._pipe_job: Optional[str] = None
        self._pipe_anim_job: Optional[str] = None
        self._pipe_dash = 0
        canvas.bind("<Configure>", lambda _e: self._draw_pipeline(grid=True))
        canvas.bind("<ButtonPress-1>", self._pipe_press)
        canvas.bind("<B1-Motion>", self._pipe_motion)
        canvas.bind("<ButtonRelease-1>", self._pipe_release)
        canvas.bind("<Motion>", self._pipe_hover_motion)
        canvas.bind("<Leave>", lambda _e: self._set_pipe_hover(None))
        canvas.bind("<Double-Button-1>", self._pipe_double)

        drawer = tk.Frame(frame, bg=CARD, width=DRAWER_MIN + 20)
        drawer.grid(row=0, column=1, sticky="nsew", padx=(14, 0))
        drawer.grid_propagate(False)
        drawer.pack_propagate(False)
        self._drawer = drawer
        self._drawer_w = DRAWER_MIN + 20
        self._build_drawer(drawer)

        for key in set(_PIPE_COUNTERS) | {"errors", "dups"}:
            self.metric_vars[key].trace_add(
                "write", lambda *_: self._schedule_pipeline()
            )

    def _show_process(self, enabled: bool):
        self._map_tab.select(enabled)
        self._rule_tab.select(not enabled)
        if enabled:
            self._reset_layout_btn.pack_forget()
        else:
            self._reset_layout_btn.pack(side="left", padx=(14, 0))
        if enabled:
            self._pipe_canvas.grid_remove()
            self._process_map.grid()
        else:
            self._process_map.grid_remove()
            self._pipe_canvas.grid()
        self._draw_pipeline(grid=True)

    def _build_pipe_toolbar(self, parent: tk.Frame) -> None:
        bar = tk.Frame(parent, bg=BG)
        bar.grid(row=0, column=0, sticky="ew")
        inner = tk.Frame(bar, bg=BG)
        inner.pack(fill="x", padx=18, pady=(12, 12))
        title = tk.Frame(inner, bg=BG)
        title.pack(side="left")
        tk.Label(
            title, text=tracked("SITE"), font=FONT_KICKER, fg=FAINT, bg=BG,
        ).pack(anchor="w")
        row = tk.Frame(title, bg=BG)
        row.pack(anchor="w", pady=(2, 0))
        self._pipe_title_var = tk.StringVar(value="未选择站点")
        tk.Label(
            row, textvariable=self._pipe_title_var, font=FONT_SECTION,
            fg=TEXT, bg=BG,
        ).pack(side="left")
        self._pipe_url_var = tk.StringVar(value="")
        tk.Label(
            row, textvariable=self._pipe_url_var, font=FONT_CODE,
            fg=FAINT, bg=BG,
        ).pack(side="left", padx=(12, 0), pady=(4, 0))

        actions = tk.Frame(inner, bg=BG)
        actions.pack(side="right")
        self._pipe_drawer_link = ghost_button(
            actions, "收起抽屉", self._toggle_right_panel
        )
        self._pipe_drawer_link.pack(side="right")
        self._pipe_stop_btn = secondary_button(actions, "停止", self._stop)
        self._pipe_stop_btn.configure(state="disabled")
        self._pipe_stop_btn.pack(side="right", padx=(0, 14))
        self._pipe_start_btn = primary_button(actions, "开始抓取", self._start)
        self._pipe_start_btn.pack(side="right", padx=(0, 8))
        links = tk.Frame(actions, bg=BG)
        links.pack(side="right", padx=(0, 20))
        link_button(links, "站点库", self._open_site_library).pack(side="left")
        self._reset_layout_btn = link_button(links, "复位布局", self._reset_pipe_layout)
        link_button(links, "打开输出", self._open_last_output).pack(
            side="left", padx=(14, 0)
        )

    def _build_drawer(self, drawer: tk.Frame) -> None:
        tk.Frame(drawer, bg=BORDER, width=1).pack(side="left", fill="y")
        body = tk.Frame(drawer, bg=CARD)
        body.pack(side="left", fill="both", expand=True)
        head = tk.Frame(body, bg=CARD)
        head.pack(fill="x", padx=16, pady=(14, 10))
        tk.Label(
            head, text=tracked("ACTIVITY"), font=FONT_KICKER, fg=FAINT, bg=CARD,
        ).pack(side="left")
        segment = tk.Frame(
            head, bg=BG, highlightbackground=BORDER, highlightthickness=1,
        )
        segment.pack(side="right")
        self._drawer_tab = "log"
        self._drawer_tabs: dict[str, tk.Label] = {}
        for key, label in _DRAWER_TABS:
            tab = tk.Label(
                segment, text=label, font=FONT_SMALL, padx=12, pady=3,
                cursor="hand2",
            )
            tab.pack(side="left")
            tab.bind("<Button-1>", lambda _e, k=key: self._set_drawer_tab(k))
            self._drawer_tabs[key] = tab
        tk.Frame(body, bg=DIVIDER, height=1).pack(fill="x")

        holder = tk.Frame(body, bg=CARD)
        holder.pack(fill="both", expand=True)
        self._drawer_holder = holder
        self._drawer_panes: dict[str, tk.Frame] = {}
        log_pane = tk.Frame(holder, bg=CARD)
        log_pane.columnconfigure(0, weight=1)
        log_pane.rowconfigure(0, weight=1)
        self._drawer_panes["log"] = log_pane
        run_pane = tk.Frame(holder, bg=CARD)
        self._drawer_panes["run"] = run_pane
        activity = tk.Frame(holder, bg=CARD)
        self._drawer_panes["activity"] = activity
        # 本次明细 / 最近运行 / 登录态：原右侧指标栏的三张卡原样搬进抽屉
        run_inner = tk.Frame(run_pane, bg=CARD)
        run_inner.pack(fill="both", expand=True, padx=12, pady=12)
        self._build_stats_card(run_inner)
        act_inner = tk.Frame(activity, bg=CARD)
        act_inner.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self._build_recent_card(act_inner)
        self._build_login_card(act_inner)
        self._set_drawer_tab("log")

    # ------------------------------------------------------------------
    # 抽屉
    # ------------------------------------------------------------------

    def _set_drawer_tab(self, key: str) -> None:
        self._drawer_tab = key
        for name, pane in self._drawer_panes.items():
            if name == key:
                if not pane.winfo_manager():
                    pane.pack(fill="both", expand=True)
            else:
                pane.pack_forget()
        for name, tab in self._drawer_tabs.items():
            active = name == key
            tab.configure(bg=CARD_2 if active else BG, fg=TEXT if active else FAINT)

    def _drawer_log_visible(self) -> bool:
        return (
            getattr(self, "_view", "") == "flow"
            and getattr(self, "_right_visible", False)
            and getattr(self, "_drawer_tab", "") == "log"
        )

    def _fit_drawer(self, window_width: int) -> None:
        """抽屉宽度随窗口走：宽屏多给一点，让日志搜索框有地方放。"""
        width = int(max(DRAWER_MIN, min(DRAWER_MAX, window_width * 0.29)))
        if width == getattr(self, "_drawer_w", width):
            return
        self._drawer_w = width
        try:
            self._drawer.configure(width=width)
        except tk.TclError:
            pass

    def _place_log_card(self, view: str) -> None:
        """日志卡只有一份：日志 / 结果视图里铺在工作区，流水线视图里收进抽屉。"""
        log_card = self._log_card
        if view == "flow":
            log_card.grid(
                in_=self._drawer_panes["log"], row=0, column=0,
                sticky="nsew", padx=0, pady=0,
            )
            # 日志卡建得比抽屉早，叠放顺序要抬上来，否则被抽屉底板盖住
            log_card.lift()
            self._set_log_compact(True)
        elif view in ("log", "result"):
            log_card.grid(
                in_=self.left, row=1, column=0, sticky="nsew", padx=0,
                pady=(0, 16),
            )
            self._set_log_compact(False)
        else:
            log_card.grid_remove()

    def _set_log_compact(self, compact: bool) -> None:
        """日志表头：抽屉里把「级别 + 搜索」换到第二行并撑满宽度。"""
        if compact == getattr(self, "_log_head_compact", None):
            return
        self._log_head_compact = compact
        filters, search = self._log_filters, self._log_search_entry
        head, row1, wrap = self._log_head, self._log_head_row1, self._log_wrap
        filters.pack_forget()
        search.pack_forget()
        if compact:
            self._log_title.pack_forget()
            self._log_activity.pack_forget()
            head.grid_configure(padx=14, pady=(12, 8))
            wrap.grid_configure(padx=14, pady=(0, 14))
            filters.pack(in_=head, side="top", fill="x", pady=(10, 0))
            search.pack(side="left", fill="x", expand=True)
        else:
            self._log_title.pack(side="left")
            self._log_activity.pack(side="left", padx=(10, 8))
            head.grid_configure(padx=20, pady=(18, 12))
            wrap.grid_configure(padx=20, pady=(0, 18))
            filters.pack(in_=row1, side="left", padx=(8, 0))
            search.pack(side="left")

    # ------------------------------------------------------------------
    # 画布布局
    # ------------------------------------------------------------------

    def _schedule_pipeline(self) -> None:
        if getattr(self, "_pipe_job", None) is not None:
            return
        try:
            self._pipe_job = self.root.after(60, self._run_pipeline_job)
        except tk.TclError:
            self._pipe_job = None

    def _run_pipeline_job(self) -> None:
        self._pipe_job = None
        self._draw_pipeline()

    def _pipe_layout(self, width: float, height: float) -> tuple[list, Optional[tuple]]:
        """四张卡的默认位置 + 读数带。居中构图：卡片一排，读数带在下方。"""
        pad, gap, band_h, band_gap = 32, 44, 62, 30
        avail = width - pad * 2
        one_row = (avail - gap * 3) / 4
        if one_row >= 160:
            card_w, card_h = min(248.0, one_row), 172.0
            total_w = card_w * 4 + gap * 3
            x0 = (width - total_w) / 2
            content_h = card_h + band_gap + band_h
            show_band = content_h + 72 <= height
            if not show_band:
                content_h = card_h
            y0 = max(28.0, (height - content_h) / 2 - 12)
            rects = [
                (x0 + i * (card_w + gap), y0, x0 + i * (card_w + gap) + card_w, y0 + card_h)
                for i in range(4)
            ]
            band = (x0, y0 + card_h + band_gap, x0 + total_w, y0 + card_h + band_gap + band_h)
            return rects, band if show_band else None
        card_w, card_h = max(160.0, min(264.0, (avail - gap) / 2)), 164.0
        total_w = card_w * 2 + gap
        x0 = (width - total_w) / 2
        grid_h = card_h * 2 + gap
        show_band = grid_h + band_gap + band_h + 72 <= height
        content_h = grid_h + (band_gap + band_h if show_band else 0)
        y0 = max(24.0, (height - content_h) / 2 - 8)
        rects = []
        for col, row in ((0, 0), (1, 0), (1, 1), (0, 1)):
            x = x0 + col * (card_w + gap)
            y = y0 + row * (card_h + gap)
            rects.append((x, y, x + card_w, y + card_h))
        band = (x0, y0 + grid_h + band_gap, x0 + total_w, y0 + grid_h + band_gap + band_h)
        return rects, band if show_band else None

    def _draw_pipeline(self, grid: bool = False) -> None:
        canvas = getattr(self, "_pipe_canvas", None)
        if canvas is None:
            return
        if self._map_tab.active:
            if getattr(self, "_view", "") == "flow":
                state = {"idle": "待命", "running": "采集中", "paused": "暂停", "error": "出错",
                         "stopped": "已停止", "stopping": "停止中", "done": "已结束"}.get(self._flow_state, "")
                self._map_status.configure(text=f"{state}    /    写入 {self.metric_vars['items'].get()} 条"
                                           f"    /    失败 {self.metric_vars['errors'].get()}")
                self._process_map.paint()
                self._ensure_pipe_anim()
            return
        self._map_status.configure(text="拖动卡片调整位置")
        try:
            width = canvas.winfo_width()
            height = canvas.winfo_height()
        except tk.TclError:
            return
        if width <= 40 or height <= 40:
            return
        bg_key = (width, height, effects.background())
        if grid or bg_key != getattr(self, "_pipe_bg_key", None):
            self._pipe_bg_key = bg_key
            canvas.delete("dots")
            self._paint_pipe_backdrop(canvas, width, height)
            canvas.delete("hint")
            canvas.create_text(
                18, height - 16, anchor="w",
                text="点卡片编辑对应环节 · 拖动可调整位置 · 双击空白处复位",
                font=FONT_CAPTION, fill=FAINT, tags="hint",
            )
        canvas.delete("pipe")
        canvas.delete("pipe_halo")
        base, band = self._pipe_layout(width, height)
        rects = []
        for index, (x1, y1, x2, y2) in enumerate(base):
            fx, fy = self._pipe_frac.get(index, (0.0, 0.0))
            dx, dy = fx * width, fy * height
            rects.append((x1 + dx, y1 + dy, x2 + dx, y2 + dy))
        self._pipe_rects = dict(enumerate(rects))
        for index in range(len(rects) - 1):
            self._draw_pipe_link(canvas, index, rects[index], rects[index + 1])
        for index, rect in enumerate(rects):
            self._draw_pipe_card(canvas, index, rect)
        if band is not None:
            self._draw_pipe_band(canvas, band)
        self._ensure_pipe_anim()

    # ------------------------------------------------------------------
    # 卡片内容
    # ------------------------------------------------------------------

    def _pipe_state(self, index: int) -> tuple[str, str]:
        """返回 (状态文案, 颜色)。语义与任务卡阶段轨、旧主视觉流程一致。"""
        stage = getattr(self, "_flow_stage", -1)
        state = getattr(self, "_flow_state", "idle")
        if state == "idle":
            return "待命", FAINT
        if state == "done" or index < stage:
            return "完成", OK
        if index == stage:
            return {
                "running": ("进行中", ACCENT),
                "paused": ("已暂停", WARN),
                "stopping": ("停止中", WARN),
                "stopped": ("已停止", WARN),
                "error": ("出错", ERROR),
            }.get(state, ("进行中", ACCENT))
        return "等待", FAINT

    def _pipe_details(self, index: int) -> tuple[str, str, str]:
        """每张卡三行说明：主信息 / 配置摘要 / 补充（字段名、限速、去重键）。"""
        site = self._current_site()
        if site is None:
            return ("还没有选择站点", "点此打开站点库", "")
        if index == 0:
            url = site.sitemap.url if site.sitemap is not None else site.entry_url
            host = urlparse(url).netloc or url
            extra = len(site.start_urls) - 1
            mode = site.source.upper()
            if site.render:
                mode += " · 浏览器渲染"
            if getattr(self, "_pipe_logged_in", False):
                mode += " · 已登录"
            return (
                host + (f"  +{extra}" if extra > 0 else ""),
                mode,
                f"间隔 {site.delay:g}s · robots {'开' if site.respect_robots else '关'}",
            )
        if index == 1:
            container = site.list_rule.container or "—"
            paging = (
                "Sitemap" if site.sitemap is not None
                else ("游标翻页" if site.cursor is not None
                      else ("下一页" if site.next_rule is not None else "单页"))
            )
            return (
                container,
                f"{paging} · 最多 {site.page_limit} 页",
                f"{len(site.list_rule.fields)} 字段 · " + " · ".join(site.list_rule.fields),
            )
        if index == 2:
            if site.detail is None:
                return ("未启用", "只抓列表字段", "点此配置详情页")
            return (
                f"从 {site.detail.url_from} 进入",
                f"{len(site.detail.fields)} 字段",
                " · ".join(site.detail.fields),
            )
        fmt = str(self.format_var.get())
        labels = {
            "both": "CSV + JSONL", "csv": "CSV", "jsonl": "JSONL",
            "sqlite": "SQLite", "mysql": "MySQL", "xlsx": "Excel", "all": "全部格式",
        }
        unique = (
            "去重 " + ", ".join(site.unique_by) if site.unique_by else "未设去重键"
        )
        return (site.output, labels.get(fmt, fmt), unique)

    def _draw_pipe_card(
        self, canvas: tk.Canvas, index: int, rect: tuple[float, float, float, float]
    ) -> None:
        x1, y1, x2, y2 = rect
        title, code, _section = _PIPE_STAGES[index]
        status, color = self._pipe_state(index)
        active = status in ("进行中", "出错", "已暂停", "停止中", "已停止")
        hovered = self._pipe_hover == index
        tags = ("pipe", "pipe_card", f"pipe_card_{index}")
        rect_tags = tags
        if color == ERROR and active:
            fill, outline = ERROR_BG, ERROR
        elif color == ACCENT and active:
            fill, outline = ACCENT_SOFT, ACCENT
            if status == "进行中" and effects.enabled("rich"):
                rect_tags = tags + ("pipe_pulse",)
        else:
            fill = CARD_2 if hovered else CARD
            outline = BORDER_STRONG if hovered else BORDER
            if hovered and effects.enabled("simple"):
                outline = ACCENT_DIM
        if hovered and effects.enabled("rich"):
            # 悬停抬起：卡片上移 2px，下面垫一圈暗柠檬光
            y1, y2 = y1 - 2, y2 - 2
            rounded_rect(
                canvas, x1 - 3, y1 - 3, x2 + 3, y2 + 7, RADIUS + 3,
                fill=ACCENT_SOFT, outline="", tags=("pipe", "pipe_halo"),
            )
        rounded_rect(
            canvas, x1, y1, x2, y2, RADIUS,
            fill=fill, outline=outline, width=1, tags=rect_tags,
        )
        pad = 16
        canvas.create_text(
            x1 + pad, y1 + 18, anchor="w",
            text=tracked(f"0{index + 1}  {code}"), font=FONT_KICKER,
            fill=FAINT, tags=tags,
        )
        canvas.create_oval(
            x2 - pad - 7, y1 + 15, x2 - pad, y1 + 22,
            fill=color, outline="", tags=tags,
        )
        canvas.create_text(
            x1 + pad, y1 + 46, anchor="w", text=title,
            font=FONT_SECTION, fill=TEXT, tags=tags,
        )
        primary, secondary, extra = self._pipe_details(index)
        room = x2 - x1 - pad * 2
        canvas.create_text(
            x1 + pad, y1 + 74, anchor="w", text=_fit_text(canvas, primary, FONT_CODE, room),
            font=FONT_CODE, fill=MUTED, tags=tags,
        )
        canvas.create_text(
            x1 + pad, y1 + 94, anchor="w", text=_fit_text(canvas, secondary, FONT_CAPTION, room),
            font=FONT_CAPTION, fill=FAINT, tags=tags,
        )
        if extra:
            canvas.create_text(
                x1 + pad, y1 + 114, anchor="w", text=_fit_text(canvas, extra, FONT_CAPTION, room),
                font=FONT_CAPTION, fill=FAINT, tags=tags,
            )
        canvas.create_line(
            x1 + 1, y2 - 34, x2 - 1, y2 - 34, fill=DIVIDER, tags=tags,
        )
        canvas.create_text(
            x1 + pad, y2 - 17, anchor="w", text=status,
            font=FONT_SMALL, fill=color if status != "等待" else FAINT, tags=tags,
        )
        counter = str(self.metric_vars[_PIPE_COUNTERS[index]].get())
        if counter not in ("—", ""):
            counter = f"{counter} {_PIPE_UNITS[index]}"
        canvas.create_text(
            x2 - pad, y2 - 17, anchor="e", text=counter,
            font=FONT_CODE, fill=TEXT if active else MUTED, tags=tags,
        )

    def _draw_pipe_band(self, canvas: tk.Canvas, band: tuple[float, float, float, float]) -> None:
        """画布下方的读数带：本次运行的五个读数，空闲时回退到上一轮。"""
        x1, y1, x2, y2 = band
        last = self._history[0] if getattr(self, "_history", None) else None
        live = any(
            str(self.metric_vars[key].get()) not in ("—", "")
            for _label, key, _unit in _PIPE_BAND
        )
        caption = "THIS RUN" if live else ("LAST RUN" if last else "THIS RUN")
        if not live and last:
            caption += f" · {str(last.get('time', ''))[5:]}"
        canvas.create_text(
            x1, y1 - 12, anchor="w", text=tracked(caption), font=FONT_KICKER,
            fill=FAINT, tags="pipe",
        )
        rounded_rect(
            canvas, x1, y1, x2, y2, RADIUS, fill=CARD, outline=BORDER,
            width=1, tags="pipe",
        )
        cell = (x2 - x1) / len(_PIPE_BAND)
        value_font = (FONT_METRIC[0], 12 if FONT_METRIC[0] == "Michroma" else 15)
        for index, (label, key, unit) in enumerate(_PIPE_BAND):
            cx = x1 + cell * index + cell / 2
            if index:
                canvas.create_line(
                    x1 + cell * index, y1 + 14, x1 + cell * index, y2 - 14,
                    fill=DIVIDER, tags="pipe",
                )
            value = str(self.metric_vars[key].get())
            if value in ("—", "") and not live and last and key in last:
                value = str(last.get(key, "—"))
                muted = True
            else:
                muted = value in ("—", "")
            if value not in ("—", "") and unit:
                value += unit
            erroring = key == "errors" and value not in ("—", "", "0")
            canvas.create_text(
                cx, y1 + 20, text=label, font=FONT_SMALL, fill=FAINT, tags="pipe",
            )
            canvas.create_text(
                cx, y1 + 43, text=value, font=value_font,
                fill=ERROR if erroring else (FAINT if muted else TEXT), tags="pipe",
            )

    # ------------------------------------------------------------------
    # 连线：直角折线 + 箭头；连向当前阶段的那条会流动
    # ------------------------------------------------------------------

    def _pipe_route(self, a: tuple, b: tuple) -> tuple[list[float], tuple[float, float], tuple[float, float]]:
        """返回 (折线点, 终点, 终点朝向)。"""
        ax, ay = (a[0] + a[2]) / 2, (a[1] + a[3]) / 2
        bx, by = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        if b[0] >= a[2] + 8:      # b 在右
            sx, ex = a[2], b[0]
            mid = (sx + ex) / 2
            pts = [sx, ay, mid, ay, mid, by, ex, by] if abs(ay - by) > 2 else [sx, ay, ex, ay]
            return pts, (ex, by if abs(ay - by) > 2 else ay), (1, 0)
        if b[2] <= a[0] - 8:      # b 在左
            sx, ex = a[0], b[2]
            mid = (sx + ex) / 2
            pts = [sx, ay, mid, ay, mid, by, ex, by] if abs(ay - by) > 2 else [sx, ay, ex, ay]
            return pts, (ex, by if abs(ay - by) > 2 else ay), (-1, 0)
        if b[1] >= a[3] + 8:      # b 在下
            sy, ey = a[3], b[1]
            mid = (sy + ey) / 2
            pts = [ax, sy, ax, mid, bx, mid, bx, ey] if abs(ax - bx) > 2 else [ax, sy, ax, ey]
            return pts, (bx if abs(ax - bx) > 2 else ax, ey), (0, 1)
        if b[3] <= a[1] - 8:      # b 在上
            sy, ey = a[1], b[3]
            mid = (sy + ey) / 2
            pts = [ax, sy, ax, mid, bx, mid, bx, ey] if abs(ax - bx) > 2 else [ax, sy, ax, ey]
            return pts, (bx if abs(ax - bx) > 2 else ax, ey), (0, -1)
        # 拖到互相重叠：直连两个中心，不再硬凑折线
        return [ax, ay, bx, by], (bx, by), (0, 0)

    def _draw_pipe_link(
        self,
        canvas: tk.Canvas,
        index: int,
        a: tuple[float, float, float, float],
        b: tuple[float, float, float, float],
    ) -> None:
        points, end, (dx, dy) = self._pipe_route(a, b)
        stage = getattr(self, "_flow_stage", -1)
        state = getattr(self, "_flow_state", "idle")
        passed = state == "done" or (state != "idle" and stage > index)
        live = state == "running" and stage == index + 1
        color = ACCENT if live else (MUTED if passed else BORDER_STRONG)
        kwargs: dict = {"fill": color, "width": 1.5, "tags": ("pipe", "pipe_link")}
        if live:
            kwargs["dash"] = (5, 7)
            kwargs["tags"] = ("pipe", "pipe_link", "pipe_live")
            kwargs["dashoffset"] = (-self._pipe_dash) % _FLOW_PERIOD
        canvas.create_line(*points, **kwargs)
        sx, sy = points[0], points[1]
        canvas.create_oval(
            sx - 3, sy - 3, sx + 3, sy + 3, fill=BG, outline=color, width=1.5,
            tags="pipe",
        )
        if dx or dy:
            ex, ey = end
            size = 5
            canvas.create_polygon(
                ex, ey,
                ex - dx * size * 1.6 + dy * size, ey - dy * size * 1.6 + dx * size,
                ex - dx * size * 1.6 - dy * size, ey - dy * size * 1.6 - dx * size,
                fill=color, outline="", tags="pipe",
            )

    def _ensure_pipe_anim(self) -> None:
        """运行中让连向当前阶段的线流动；减少动效、最小化或离开画布时不跑。"""
        if getattr(self, "_pipe_anim_job", None) is not None:
            return
        if not self._pipe_should_animate():
            return
        try:
            self._pipe_anim_job = self.root.after(90, self._pipe_anim_tick)
        except tk.TclError:
            self._pipe_anim_job = None

    def _paint_pipe_backdrop(self, canvas: tk.Canvas, width: int, height: int) -> None:
        """画布底纹：点阵（默认）/ 星轨 / 纯色；点阵与页面底板按全局坐标对齐。"""
        style = effects.background()
        canvas.delete("hud")
        if style == "plain":
            return
        try:
            top = canvas.winfo_toplevel()
            origin = (
                canvas.winfo_rootx() - top.winfo_rootx(),
                canvas.winfo_rooty() - top.winfo_rooty(),
            )
        except tk.TclError:
            origin = (0, 0)
        horizon(canvas, width, height, style)
        if style == "grid":
            dotted_rows(canvas, width, height, origin, FLOW_DOT, tags="dots", pitch=PITCH)
        else:
            stars(canvas, width, height, 91, tags="dots")
            orbit_rings(
                canvas, width / 2, height / 2,
                (150, 240, 340, 460, 600), fill=DIVIDER, tags="dots",
            )
        brackets(canvas, 10, 10, width - 11, height - 11, arm=14, fill=BORDER_STRONG, tags="hud")
        canvas.tag_lower("dots")
        canvas.tag_lower("hud")

    def _pipe_should_animate(self) -> bool:
        return (
            effects.enabled("simple")
            and not getattr(self, "_ambient_paused", False)
            and getattr(self, "_view", "") == "flow"
            and getattr(self, "_flow_state", "idle") == "running"
        )

    def _pipe_anim_tick(self) -> None:
        self._pipe_anim_job = None
        if not self._pipe_should_animate():
            return
        self._pipe_dash = (self._pipe_dash + 2) % _FLOW_PERIOD
        try:
            target = self._process_map.canvas if self._map_tab.active else self._pipe_canvas
            target.itemconfigure(
                "pipe_live", dashoffset=(-self._pipe_dash) % _FLOW_PERIOD
            )
            if effects.enabled("rich"):
                # 运行中的卡片轻轻呼吸：描边与底色在暗柠檬和柠檬之间走一个慢波
                phase = wave(time.perf_counter(), 2.0)
                self._pipe_canvas.itemconfigure(
                    "pipe_pulse",
                    outline=mix_color(ACCENT_DIM, ACCENT, phase),
                    fill=mix_color(ACCENT_SOFT, ACCENT_SOFT_2, phase * 0.7),
                )
        except tk.TclError:
            return
        self._ensure_pipe_anim()

    # ------------------------------------------------------------------
    # 交互：悬停 / 点击 / 轻拖 / 复位
    # ------------------------------------------------------------------

    def _pipe_hit(self, x: float, y: float) -> Optional[int]:
        for index in sorted(self._pipe_rects, reverse=True):
            x1, y1, x2, y2 = self._pipe_rects[index]
            if x1 <= x <= x2 and y1 <= y <= y2:
                return index
        return None

    def _set_pipe_hover(self, index: Optional[int]) -> None:
        if index == self._pipe_hover:
            return
        self._pipe_hover = index
        try:
            self._pipe_canvas.configure(cursor="hand2" if index is not None else "")
        except tk.TclError:
            pass
        self._draw_pipeline()

    def _pipe_hover_motion(self, event) -> None:
        if self._pipe_drag is None:
            self._set_pipe_hover(self._pipe_hit(event.x, event.y))

    def _pipe_press(self, event) -> None:
        index = self._pipe_hit(event.x, event.y)
        if index is None:
            self._pipe_drag = None
            return
        self._pipe_drag = {
            "index": index, "x": event.x, "y": event.y,
            "origin": self._pipe_frac.get(index, (0.0, 0.0)), "moved": False,
        }

    def _pipe_motion(self, event) -> None:
        drag = self._pipe_drag
        if drag is None:
            return
        dx, dy = event.x - drag["x"], event.y - drag["y"]
        if not drag["moved"] and abs(dx) + abs(dy) < 5:
            return
        drag["moved"] = True
        try:
            width = max(1, self._pipe_canvas.winfo_width())
            height = max(1, self._pipe_canvas.winfo_height())
        except tk.TclError:
            return
        ox, oy = drag["origin"]
        # 比例限制在 ±1 之内：卡片最多拖出一屏，存档值也永远合法
        self._pipe_frac[drag["index"]] = (
            max(-1.0, min(1.0, ox + dx / width)),
            max(-1.0, min(1.0, oy + dy / height)),
        )
        self._draw_pipeline()

    def _pipe_release(self, event) -> None:
        drag = self._pipe_drag
        self._pipe_drag = None
        if drag is None:
            return
        if drag["moved"]:
            self._store_pipe_layout()
            return
        if self._pipe_hit(event.x, event.y) == drag["index"]:
            self._open_pipe_stage(drag["index"])

    def _pipe_double(self, event) -> None:
        if self._pipe_hit(event.x, event.y) is None:
            self._reset_pipe_layout()

    def _pipe_layout_key(self) -> str:
        return self._selected_key() or ""

    def _store_pipe_layout(self) -> None:
        """把当前站点的卡片位置记进界面本地设置；全部回到原位就删掉这条。"""
        key = self._pipe_layout_key()
        if not key:
            return
        flat: list[float] = []
        for index in range(4):
            fx, fy = self._pipe_frac.get(index, (0.0, 0.0))
            flat.extend((round(fx, 4), round(fy, 4)))
        if any(flat):
            self._pipe_layouts[key] = flat
        else:
            self._pipe_layouts.pop(key, None)
        # 没有设置文件（首次运行 / 截图 / 测试）时留给退出时统一保存
        if self.settings is not None:
            self._save_settings()

    def _load_pipe_layout(self) -> None:
        flat = self._pipe_layouts.get(self._pipe_layout_key())
        self._pipe_frac = (
            {i: (flat[2 * i], flat[2 * i + 1]) for i in range(4)} if flat else {}
        )

    def _reset_pipe_layout(self) -> None:
        if not self._pipe_frac and self._pipe_layout_key() not in self._pipe_layouts:
            return
        self._pipe_frac = {}
        self._store_pipe_layout()
        self._draw_pipeline()

    def _open_pipe_stage(self, index: int) -> None:
        """点卡片：站点卡没选站点时开站点库，其余打开编辑器并滚到对应分区。"""
        if self._current_site() is None:
            self._open_site_library()
            return
        self._open_editor(focus=_PIPE_STAGES[index][2])

    def _sync_pipeline_site(self) -> None:
        site = self._current_site()
        if site is None:
            self._pipe_title_var.set("未选择站点")
            self._pipe_url_var.set("")
        else:
            self._pipe_title_var.set(site.name or site.key)
            url = site.sitemap.url if site.sitemap is not None else site.entry_url
            self._pipe_url_var.set(_clip(urlparse(url).hostname or site.key, 26))
        self._load_pipe_layout()
        self._sync_monitor()
        self._draw_pipeline()


def _clip(text: str, limit: int) -> str:
    text = str(text)
    return text if len(text) <= limit else text[: max(1, limit - 1)] + "…"


def _fit_text(widget: tk.Misc, text: str, font, room: float) -> str:
    """按实际像素宽度截断（中英文字宽不同，按字符数估会冲出卡片）。"""
    text = str(text)
    try:
        measure = tkfont.Font(widget, font=font).measure
    except tk.TclError:
        return _clip(text, max(10, int(room / 7.2)))
    if measure(text) <= room:
        return text
    while len(text) > 1 and measure(text + "…") > room:
        text = text[:-1]
    return text + "…"
