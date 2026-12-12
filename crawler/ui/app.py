"""图形界面：双击 exe 就能用，不用记命令行参数。

界面代码按职责拆在 `crawler/ui/` 里：

* ``theme.py``    配色、字体、ttk 样式、素材定位
* ``widgets.py``  卡片 / 按钮 / 小节标题 / 顶部标题区
* ``settings.py`` 窗口位置与运行参数的持久化
* ``preview.py``  结果预览表格
* ``palette.py``  Ctrl+K 命令面板
* ``common.py``   数字解析与「打开路径」等共用小工具
* ``panels/``     站点视图 / 运行历史 / 设置持久化 / 仪表盘（mixin）
* ``app.py``      窗口装配、抓取流程和线程通信（本文件）

两个关键设计：

1. **抓取跑在后台线程**，Tk 主线程只负责刷新界面，否则窗口会假死；
2. **线程之间只通过 queue.Queue 传消息**，主线程每 120ms 取一次。
   这是 Tkinter 多线程最容易踩的坑：在子线程里直接改控件会随机崩溃。
"""

from __future__ import annotations

import logging
import os
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
from collections import deque
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Optional
from urllib.parse import urlparse

from .. import __version__
from ..config import AppConfig, ConfigError, SiteConfig, load_config
from ..offline_demo import (
    DEMO_JSON_KEY,
    DEMO_KEY,
    DemoServer,
    make_demo_json_site,
    make_demo_site,
)
from ..paths import app_base_dir, bundled_root, resolve_config
from ..account_flow import resolve_account_names
from ..accounts import state_path
from ..llm_client import stop_local_server
from ..crawl_diagnostics import CrawlDiagnosis
from ..quality_review import QualityReview
from ..login import login_site, login_state_path, state_cookies, state_summary
from ..pipeline import with_auto_dedupe
from .batch import BatchQueueDialog
from .common import clip_url as _clip_url, open_path, to_float as _to_float
from .editor import upsert_site
from .quick_crawl import (
    QuickCrawlDialog,
    build_site_dict,
    make_quick_key,
    site_config_from_dict,
)
from .settings import (
    Settings,
    load_settings,
    settings_path,
)
from .site_library import SiteLibraryDialog
from .startup import StartupScreen
from .wizard import SiteEditor, SiteWizard
from .check_dialog import SelectorCheckDialog
from .account_dialog import AccountDialog
from .change_dialog import ChangeDialog
from .cookie_dialog import CookieDialog
from ..selector_check import format_report_text, run_selector_check
from . import effects
from .backdrop import BackdropCanvas, repaint_all
from .fx import CompositionChart, PulseDot, Sparkline, lerp_color
from .guide import GuideWindow
from .motion import DUR, REDUCED_MOTION, Tween
from .palette import Command, CommandPalette
from .panels import (
    CardsMixin,
    CrawlFlowMixin,
    DashboardMixin,
    HistoryMixin,
    MonitorMixin,
    PipelineMixin,
    SettingsPanelMixin,
    SiteViewMixin,
)
from .theme import (
    ACCENT,
    ACCENT_SOFT,
    ACTION,
    ACTION_DISABLED,
    BG,
    BORDER,
    BORDER_STRONG,
    CARD,
    CARD_2,
    CARD_X,
    CARD_Y,
    ERROR,
    ERROR_BG,
    FAINT,
    FAMILY,
    FONT,
    FONT_BOLD,
    FONT_CAPTION,
    FONT_CODE,
    FONT_DATA,
    FONT_KICKER,
    FONT_NUMBER,
    FONT_PAGE_TITLE,
    FONT_SECTION,
    FONT_SMALL,
    HEADER,
    IDLE,
    IDLE_BG,
    MUTED,
    OK,
    OK_BG,
    TEXT,
    WARN,
    WARN_BG,
    style_window,
    tracked,
    apply_theme,
    apply_ui_scale,
    asset_path,
    DIALOG_X,
    DIALOG_Y,
)
from .widgets import (
    AppHeader,
    NavRail,
    soft_button,
    card,
    hairline,
    link_button,
    section_label,
    shorten_path,
)

logger = logging.getLogger("crawler")

# 状态胶囊的底色 / 圆点色：让「空闲 / 运行 / 完成 / 失败」一眼能区分
_STATUS_COLORS = {
    IDLE: (IDLE_BG, IDLE),
    ACCENT: (ACCENT_SOFT, ACCENT),
    OK: (OK_BG, OK),
    WARN: (WARN_BG, WARN),
    ERROR: (ERROR_BG, ERROR),
}

# 输出格式的短标签：预算行和阶段轨都读这一份，避免两处写法不一致
_FORMAT_LABELS = {
    "both": "CSV+JSONL",
    "csv": "CSV",
    "jsonl": "JSONL",
    "sqlite": "SQLite",
    "mysql": "MySQL",
    "xlsx": "Excel",
    "all": "全部格式",
}

# 四步流程：任务卡阶段轨与流水线画布共用这份顺序
_HERO_FLOW_STEPS = ("站点", "列表", "详情", "落盘")

# 页面标题带：(拉丁标识, 衬线标题, 一行说明)
_PAGE_HEADS = {
    "collect": ("WORKSPACE", "采集工作台", ""),
    "flow": ("PIPELINE", "流水线", "选择节点查看配置与运行数据"),
    "site": ("SOURCE", "站点配置", "字段、去重与运行历史"),
    "log": ("LOG", "运行日志", "按级别筛选、搜索与失败诊断"),
    "result": ("RESULTS", "结果预览", "实时写入的条目与导出"),
}


class _QueueHandler(logging.Handler):
    """把日志记录塞进队列，由主线程取出后写进文本框。"""

    def __init__(self, sink: "queue.Queue[tuple]") -> None:
        super().__init__()
        self.sink = sink

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.sink.put(("log", self.format(record)))
        except Exception:  # noqa: BLE001 - 日志失败不能影响抓取
            pass


class CrawlerApp(
    CardsMixin,
    SiteViewMixin,
    HistoryMixin,
    SettingsPanelMixin,
    DashboardMixin,
    CrawlFlowMixin,
    MonitorMixin,
    PipelineMixin,
):
    def __init__(
        self,
        root: tk.Tk,
        base_dir: Path,
        config_path: Path,
        config: AppConfig,
        bundled_dir: Optional[Path] = None,
        settings: Optional[Settings] = None,
    ) -> None:
        self.root = root
        self.base_dir = Path(base_dir)
        self.config_path = Path(config_path)
        self.config = config
        self.bundled_dir = Path(bundled_dir) if bundled_dir is not None else None
        self.settings = settings
        # 本地 API：设置里勾了「随程序启动」就等界面就绪后在后台拉起
        if settings is not None and settings.api_enabled:
            self.root.after(800, self._start_embedded_api)
        # 界面模式：简单模式隐藏高级参数，只保留站点 + 关键词 + 开始
        self._simple_mode = settings.simple_mode if settings is not None else True

        self.site_keys: list[str] = []
        self.ui_queue: "queue.Queue[tuple]" = queue.Queue()
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()   # set = 已暂停
        self.worker: Optional[threading.Thread] = None
        self.last_output_dir: Optional[Path] = None
        self._window_icon: Optional[tk.PhotoImage] = None
        # DeepSeek 兜底解析：token 丢弃过期结果，计数限制单次启动的调用量
        self._llm_calls = 0
        self._smart_token = 0
        self._smart_busy = False
        # 离线示例的本机服务：只在第一次点「试跑示例」时启动
        self._demo_server: Optional[DemoServer] = None

        # 选择器检查在后台线程跑；token 用来丢弃已取消/过期的结果
        self._check_thread: Optional[threading.Thread] = None
        self._check_token = 0
        self._check_running = False
        self._last_check_key = ""
        self._last_check_report = None
        # 批量队列 / 运行历史
        self._queue_keys: list[str] = []
        self._queue_active = False
        self._history: list[dict] = list(settings.history) if settings else []
        # 日志缓冲区 + 用户选择的高度
        self._log_records: "deque[tuple[str, str]]" = deque(maxlen=4000)
        self._log_height = settings.log_height if settings else 168
        self._log_follow = True
        self._log_search_job: Optional[str] = None
        # 窗口最小化时暂停呼吸灯 / 进度动画
        self._ambient_paused = False
        # 动效强度 / 背景样式：界面本地偏好，先于任何控件定稿
        effects.configure(
            settings.effects if settings else "simple",
            settings.background if settings else "grid",
        )
        self._fx_job: Optional[str] = None
        self._intro_tweens: list = []
        # 流水线画布：每个站点拖动过的卡片位置（界面本地状态，随 settings.json 保存）
        self._pipe_layouts: dict[str, list[float]] = {
            key: list(values)
            for key, values in (settings.pipeline_layout if settings else {}).items()
        }
        self._status_tween: Optional[Tween] = None
        self._status_bg = IDLE_BG
        self._status_dot = IDLE

        # 站点变量 / 失败重跑的状态：必须在 _build_ui 之前初始化，
        # 因为首次选择站点时就会回调 _on_site_selected。
        self._var_memory: dict[str, dict[str, str]] = {}
        self._vars_site: Optional[str] = None
        self._retry_ctx: Optional[dict] = None
        self._failure_count: int = 0
        self._retry_thread: Optional[threading.Thread] = None
        # 浏览器登录：后台线程开窗，主线程弹提示，用户点确定后继续导出 Cookie
        self._login_thread: Optional[threading.Thread] = None
        self._login_event = threading.Event()
        self._login_refresh_thread: Optional[threading.Thread] = None
        # 定时任务“立即运行”时，临时指定登录态文件
        self._forced_state: Optional[str] = None

        self._setup_logging()
        apply_ui_scale(self.root, self.settings.ui_scale if settings else 1.0)
        apply_theme(self.root)
        self._build_ui()
        # 上次停在离线示例上：先把本机服务拉起来，选择才能命中
        if self.settings is not None and self.settings.site in (
            DEMO_KEY, DEMO_JSON_KEY
        ):
            self._ensure_demo_site()
        self._reload_sites(select=self.settings.site if self.settings else None)
        self._restore_params()
        self._apply_ui_mode()
        self._refresh_history()
        self._refresh_recent()
        # 首次运行（或没有记住窗口位置）时直接最大化：
        # 日志 + 预览两栏在小窗口里容易挤，最大化后左右两栏都能舒展。
        if (
            self.settings is None
            or not self.settings.geometry
            or self.settings.zoomed
        ):
            try:
                self.root.state("zoomed")
            except tk.TclError:
                pass

        self._crawl_started_at: float = 0.0
        self._max_pages_run: int = 1
        self._limit_run: int = 0
        self._current_stage: int = 0
        self._page_errors: list[dict] = []
        self._palette: Optional[CommandPalette] = None
        if self._simple_mode:
            self._append("准备就绪。选一个站点，点「开始抓取」即可。")
            self._append("也可以直接在「智能搜索」里写一句话，例如「B站 猫」，回车开始。")
        else:
            self._append("准备就绪。想先看看效果，点上方「试跑示例」即可。")
            self._append("抓自己的网站：新建站点 → 填网址 →「从网址自动识别列表」。")

        self.root.after(120, self._drain_queue)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        # 最小化 / 还原：暂停或恢复环境动效，避免后台空转
        self.root.bind("<Unmap>", self._on_window_unmap, add="+")
        self.root.bind("<Map>", self._on_window_map, add="+")
        if self.settings is not None and self.settings.update_url:
            self.root.after(5000, self._auto_check_update)

    # ------------------------------------------------------------------
    # 初始化
    # ------------------------------------------------------------------

    def _setup_logging(self) -> None:
        # 只保留一个发往界面的 handler，避免重复启动窗口后日志翻倍
        logger.setLevel(logging.INFO)
        logger.propagate = False
        handler = _QueueHandler(self.ui_queue)
        handler.setFormatter(logging.Formatter("%(levelname)-5s %(message)s"))
        logger.handlers[:] = [handler]

    def _build_ui(self) -> None:
        self.root.title("网页爬虫 · 配置化采集")
        width, height = self._initial_size()
        self.root.geometry(f"{width}x{height}")
        self.root.minsize(1040, 820)
        self.root.configure(bg=BG)
        if self.settings is not None and self.settings.geometry:
            self.root.geometry(self.settings.geometry)
        self._set_window_icon()

        self._init_metrics()
        self.activity_var = tk.StringVar(value="空闲")

        self.header = AppHeader(
            self.root, self.base_dir, self.bundled_dir, __version__,
        )
        self.header.pack(fill="x")

        self._build_system_bar()
        self._build_toast()

        # 底板、主区、标题带、工作区都是同色 Canvas：装饰画在卡片缝隙和页边距里，
        # 卡片与面板仍是实底；背景选「纯色」时它们和原来的 Frame 没有区别
        shell = BackdropCanvas(self.root, "shell")
        shell.pack(fill="both", expand=True)

        self.rail = NavRail(shell, on_select=self._on_rail)
        self.rail.pack(side="left", fill="y")

        main = BackdropCanvas(shell, "main")
        main.pack(side="left", fill="both", expand=True, padx=(24, 24), pady=(16, 14))
        main.columnconfigure(0, weight=1)
        main.rowconfigure(1, weight=1)
        shell.target = main
        main.bind("<Configure>", lambda _e: shell.schedule(), add="+")
        self._shell_canvas, self._main_canvas = shell, main

        head = self._build_page_head(main)
        head.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        main.rule_after = head
        head.bind("<Configure>", lambda _e: main.schedule(), add="+")

        content = BackdropCanvas(main, "content")
        content.grid(row=1, column=0, sticky="nsew")
        self._content = content
        content.columnconfigure(0, weight=1)
        content.rowconfigure(0, weight=1)

        # 单栏工作区：概览 / 流水线 / 站点 / 日志 / 结果按视图切换行。
        # 原右侧指标栏（本次运行 / 最近运行 / 登录态）收进流水线右侧抽屉。
        self.left = BackdropCanvas(content, "content")
        self.left.grid(row=0, column=0, sticky="nsew")
        self.left.columnconfigure(0, weight=1)
        self._right_visible = True
        self._panel_auto = True

        self._build_task_card(self.left)
        self._build_log_card(self.left)
        self._build_sash(self.left)
        self._build_preview_card(self.left)
        self._build_site_panel(self.left)
        self._build_monitor(self.left)
        self._build_pipeline(self.left)
        self._right_panel = self._drawer
        self._build_shortcuts()
        # 日志区默认高度来自上次拖动；预览区吃掉剩余空间
        self._log_row_min = 0
        self.left.rowconfigure(1, minsize=max(80, self._log_height))

        self._set_status("空闲", IDLE)
        self._switch_view("collect")
        self.root.bind("<Configure>", self._on_root_resize)
        self.root.after_idle(lambda: self._apply_responsive(self.root.winfo_width()))
        self.root.after_idle(self._fit_vertical)
        self.root.after_idle(self._ensure_fx_loop)

    def _initial_size(self) -> tuple[int, int]:
        """默认 1280x940；小屏上收窄到最低可用尺寸，避免一打开就超出屏幕。"""
        width, height = 1280, 940
        try:
            screen_w = self.root.winfo_screenwidth()
            screen_h = self.root.winfo_screenheight()
        except tk.TclError:
            return width, height
        width = max(1040, min(width, screen_w - 40))
        height = max(820, min(height, screen_h - 80))
        return width, height

    def _init_metrics(self) -> None:
        self.metric_vars: dict[str, tk.StringVar] = {}
        self.metric_labels: dict[str, tk.Label] = {}
        self._metric_jobs: dict[str, str] = {}
        self._metric_values: dict[str, int] = {}
        self._hero_job: Optional[str] = None
        for key in ("items", "pages", "details", "dups", "errors", "elapsed"):
            # 未跑过之前读数显示「—」，比一排 0 更诚实
            self.metric_vars[key] = tk.StringVar(value="—")
        self.fields_var = tk.StringVar(value="—")
        self.unique_var = tk.StringVar(value="—")
        self.detail_var = tk.StringVar(value="—")
        # 仪表盘：吞吐、错误率、输出体积、SQLite 累计
        self.throughput_var = tk.StringVar(value="—")
        self.error_rate_var = tk.StringVar(value="—")
        self.output_size_var = tk.StringVar(value="—")
        self.db_total_var = tk.StringVar(value="—")
        self._last_page_at = 0.0

    def _build_page_head(self, parent: tk.Frame) -> tk.Frame:
        """页面标题带：拉丁标识 + 衬线标题 + 一行说明，右侧是状态胶囊。

        取代旧的主视觉底图：纯色底、无装饰，层级只剩「标题 / 状态」两级，
        读数交给概览页的大号状态卡，四步流程交给流水线画布。
        """
        head = BackdropCanvas(parent, "head")
        self._head_canvas = head
        head.columnconfigure(0, weight=1)
        titles = tk.Frame(head, bg=BG)
        titles.grid(row=0, column=0, sticky="w")
        self._page_kicker_var = tk.StringVar(value="")
        self._page_title_var = tk.StringVar(value="")
        self._page_sub_var = tk.StringVar(value="")
        title_row = tk.Frame(titles, bg=BG)
        title_row.pack(side="left")
        self._page_kicker_label = tk.Label(
            title_row, textvariable=self._page_kicker_var, font=FONT_KICKER,
            fg=FAINT, bg=BG, anchor="w",
        )
        self._page_title_label = tk.Label(
            title_row, textvariable=self._page_title_var, font=FONT_PAGE_TITLE,
            fg=TEXT, bg=BG, anchor="w",
        )
        self._page_title_label.pack(side="left")
        self._page_sub_label = tk.Label(
            title_row, textvariable=self._page_sub_var, font=FONT_SMALL,
            fg=MUTED, bg=BG, anchor="w",
        )
        self._page_kicker_label.pack(side="left", padx=(14, 0), pady=(8, 0))
        self._page_sub_label.pack(side="left", padx=(16, 0), pady=(10, 0))

        self.status_var = tk.StringVar(value="空闲")
        self.hero_context_var = tk.StringVar(value="选择站点后开始")
        self.status_box = tk.Frame(
            head, bg=IDLE_BG,
            highlightbackground=BORDER_STRONG, highlightthickness=1,
        )
        self._quality_review = None
        self._quality_strip = soft_button(head, "数据质量", self._open_quality_review)
        self.status_box.grid(row=0, column=2, sticky="e")
        self.status_pill = tk.Frame(self.status_box, bg=IDLE_BG)
        self.status_pill.pack(side="left")
        self.status_dot = tk.Label(
            self.status_pill, text="●", font=(FAMILY, 7), fg=IDLE, bg=IDLE_BG
        )
        self.status_dot.pack(side="left", padx=(12, 6), pady=6)
        self.status_label = tk.Label(
            self.status_pill,
            textvariable=self.status_var,
            font=FONT_SMALL,
            fg=TEXT,
            bg=IDLE_BG,
            anchor="w",
        )
        self.status_label.pack(side="left", padx=(0, 10), pady=5)
        self.hero_context_label = tk.Label(
            self.status_box,
            textvariable=self.hero_context_var,
            font=FONT_CAPTION,
            fg=MUTED,
            bg=IDLE_BG,
            anchor="w",
        )
        self.hero_context_label.pack(side="left", padx=(0, 14), pady=5)

        self._flow_stage = -1
        self._flow_state = "idle"
        self.status_pulse = PulseDot(self.status_dot, ACCENT, ACCENT_SOFT)
        return head

    def _set_page_head(self, key: str) -> None:
        kicker, title, sub = _PAGE_HEADS.get(key, _PAGE_HEADS["collect"])
        self._page_kicker_var.set(tracked(kicker))
        self._page_title_var.set(title)
        self._page_sub_var.set(sub)
        self._sync_quality_strip()

    def _sync_quality_strip(self) -> None:
        if self._quality_review and self._view in ("collect", "result"):
            self._quality_strip.grid(row=0, column=1, sticky="e", padx=(0, 16))
        else:
            self._quality_strip.grid_remove()

    def _set_quality_review(self, review: Optional[QualityReview]) -> None:
        self._quality_review = review
        if review is not None:
            rate = review.first.coverage if review.hits is not None else review.output.coverage
            label = "首屏" if review.hits is not None else "写入"
            summary = f"{label}填充 {rate:.1%}" if rate is not None else f"{label}无样本"
            self._quality_strip.configure(text=f"数据质量    ·    {summary}   ›")
        self._sync_quality_strip()

    def _open_quality_review(self) -> None:
        from .quality_dialog import QualityDialog

        review = self._quality_review
        if review is None or review.site.key != self._selected_key():
            return
        if self._queue_active and self._queue_keys:
            self._toast("批量队列仍在运行，结束后再查看本轮质量", WARN)
            return

        def saved():
            self._set_quality_review(None)
            self._hide_diagnostics()
            self._reload_after_editor(review.site.key, created=False)
            self._toast("选择器已保存，重新采集后查看最新质量", OK)

        QualityDialog(self.root, review, self.config_path, self.settings, self.base_dir, saved)

    def _draw_hero_flow(self) -> None:
        """四步流程的状态改由流水线画布呈现（旧主视觉流程条已移除）。"""
        self._schedule_pipeline()

    def _set_hero_flow(self, stage: int, state: str = "running") -> None:
        self._flow_stage = max(-1, min(len(_HERO_FLOW_STEPS) - 1, int(stage)))
        self._flow_state = state
        self._draw_hero_flow()

    def _reset_hero_flow(self) -> None:
        self._flow_stage = -1
        self._flow_state = "idle"
        self._draw_hero_flow()

    def _on_window_unmap(self, _event=None) -> None:
        """窗口最小化时暂停呼吸灯和进度动画，降低后台占用。"""
        try:
            if self.root.state() != "iconic":
                return
        except tk.TclError:
            return
        self._ambient_paused = True
        self._stop_fx_loop()
        self.status_pulse.stop()
        try:
            self.progress.stop()
        except tk.TclError:
            pass

    def _on_window_map(self, _event=None) -> None:
        try:
            if self.root.state() == "iconic":
                return
        except tk.TclError:
            return
        # 还原 / 最大化后系统可能重置标题栏，再刷一次深色
        style_window(self.root)
        if not self._ambient_paused:
            return
        self._ambient_paused = False
        self._ensure_fx_loop()
        if self.worker is not None and self.worker.is_alive():
            self.status_pulse.start()
            try:
                if self.progress.cget("mode") == "indeterminate":
                    self.progress.start(12)
            except tk.TclError:
                pass

    def _build_system_bar(self) -> None:
        bar = tk.Frame(self.root, bg=HEADER, height=34)
        bar.pack(side="bottom", fill="x")
        bar.pack_propagate(False)
        hairline(bar, BORDER).pack(side="top", fill="x")

        inner = tk.Frame(bar, bg=HEADER)
        inner.pack(fill="both", expand=True, padx=(24, 24))
        tk.Label(
            inner, text="LOCAL NODE", font=FONT_KICKER, fg=FAINT, bg=HEADER
        ).pack(side="left", pady=9)
        self.footer_site_var = tk.StringVar(value="站点 —")
        self.footer_output_var = tk.StringVar(value="输出 尚未生成")
        tk.Label(
            inner, textvariable=self.footer_site_var, font=FONT_CAPTION,
            fg=MUTED, bg=HEADER,
        ).pack(side="left", padx=(18, 0))
        tk.Label(
            inner, textvariable=self.footer_output_var, font=FONT_CAPTION,
            fg=MUTED, bg=HEADER,
        ).pack(side="left", padx=(18, 0))
        tk.Label(
            inner, text="F5 开始 · Esc 停止 · Ctrl+K 命令 · ? 帮助",
            font=FONT_CAPTION, fg=FAINT, bg=HEADER,
        ).pack(side="right")
        tk.Label(
            inner, text=f"v{__version__}", font=FONT_KICKER, fg=FAINT, bg=HEADER
        ).pack(side="right", padx=(0, 18))
        self.panel_link = link_button(
            inner, "隐藏抽屉", self._toggle_right_panel
        )
        self.panel_link.pack(side="right", padx=(0, 18))

    def _build_toast(self) -> None:
        self._toast_frame = tk.Frame(
            self.root, bg=CARD, highlightbackground=OK, highlightthickness=2,
        )
        self._toast_bar = tk.Frame(self._toast_frame, bg=OK, width=3)
        self._toast_bar.pack(side="left", fill="y")
        self._toast_label = tk.Label(
            self._toast_frame, text="", font=FONT_SMALL, fg=TEXT, bg=CARD,
            padx=14, pady=10, wraplength=360, justify="left", anchor="w",
        )
        self._toast_label.pack(side="left", fill="both", expand=True)
        self._toast_job: Optional[str] = None
        self._toast_tween: Optional[Tween] = None

    def _toast(self, message: str, color: str = OK, duration: int = 2000) -> None:
        """右下角轻提示：滑入 1.5s 后自动滑出，不抢焦点、不打断操作。"""
        if not message:
            return
        if self._toast_job is not None:
            try:
                self.root.after_cancel(self._toast_job)
            except tk.TclError:
                pass
            self._toast_job = None
        if self._toast_tween is not None:
            self._toast_tween.cancel()
            self._toast_tween = None
        self._toast_label.configure(text=message)
        self._toast_bar.configure(bg=color)
        self._toast_frame.configure(highlightbackground=color)
        self._toast_frame.place(relx=1.0, rely=1.0, x=24, y=-52, anchor="se")
        self._toast_frame.lift()

        start = {"x": 24}

        def slide_in(t: float) -> None:
            start["x"] = 24 - 48 * t
            try:
                self._toast_frame.place_configure(x=round(start["x"]))
            except tk.TclError:
                pass

        self._toast_tween = Tween(self.root, DUR["hover"], slide_in)
        self._toast_tween.start()
        self._toast_job = self.root.after(duration, self._hide_toast)

    def _hide_toast(self) -> None:
        self._toast_job = None
        if not self._toast_frame.winfo_ismapped():
            return
        if self._toast_tween is not None:
            self._toast_tween.cancel()
            self._toast_tween = None

        def slide_out(t: float) -> None:
            try:
                self._toast_frame.place_configure(x=round(-24 + 48 * t))
            except tk.TclError:
                pass

        def done() -> None:
            try:
                self._toast_frame.place_forget()
            except tk.TclError:
                pass

        self._toast_tween = Tween(
            self.root, DUR["icon"], slide_out, on_done=done
        )
        self._toast_tween.start()

    def _switch_view(self, key: str) -> None:
        if key not in ("collect", "flow", "site", "log", "result"):
            return
        if key == getattr(self, "_view", None):
            self.header.set_active(key)
            self.rail.set_active(key)
            return

        self._view = key
        self.header.set_active(key)
        self.rail.set_active(key)
        self._set_page_head(key)
        # 直接切换 + 卡片快速入场，不再有覆盖全屏的擦拭/扫描动画
        self._apply_view(key)
        self._reveal_cards(key)
        self._play_page_intro()

    def _apply_view(self, key: str) -> None:
        panels = {
            "task": self._task_card,
            "sash": self._sash,
            "preview": self._preview_card,
            "site": self._site_card_view,
            "monitor": self._monitor_view,
            "flow": self._pipeline_view,
        }
        visible = {
            # 概览：任务卡（主操作）+ 三张状态卡 + 趋势；日志与结果各有独立视图
            "collect": ("task", "monitor"),
            "flow": ("flow",),
            "site": ("site",),
            "log": (),
            # 结果视图：日志在上、预览在下、中间一条可拖动的分隔条（原采集页的老布局）
            "result": ("sash", "preview"),
        }[key]
        weights = {
            "collect": {5: 1},
            "flow": {6: 1},
            "site": {4: 1},
            "log": {1: 1},
            "result": {1: 1, 3: 2},
        }[key]
        for row in range(7):
            self.left.rowconfigure(row, weight=0)
        for row, weight in weights.items():
            self.left.rowconfigure(row, weight=weight)
        self.left.rowconfigure(3, minsize=160 if key == "result" else 0)
        # 行 1 的 minsize 会一直占位：日志隐藏时必须清零，否则其它视图顶部留一条大黑缝
        if key in ("collect", "log", "result"):
            self.root.after_idle(self._fit_vertical)
        if key not in ("log", "result"):
            self._log_row_min = 0
            self.left.rowconfigure(1, minsize=0)
        for name, widget in panels.items():
            if name in visible:
                widget.grid()
            else:
                widget.grid_remove()
        self._place_log_card(key)
        if key == "flow":
            self.root.after_idle(self._draw_pipeline)
        elif key == "collect":
            self.root.after_idle(self._start_trend_intro)

    def _reveal_cards(self, key: str) -> None:
        """切换后让可见卡片快速依次入场。"""
        if REDUCED_MOTION:
            return
        panels = {
            "task": self._task_card,
            "log": self._log_card,
            "preview": self._preview_card,
            "site": self._site_card_view,
        }
        for index, widget in enumerate(getattr(self, "_monitor_cards", [])):
            panels[f"monitor{index}"] = widget
        visible = {
            "collect": ("task", "monitor0", "monitor1", "monitor2", "monitor3"),
            "site": ("site",),
            "log": ("log",),
            "result": ("log", "preview"),
        }.get(key, ())
        for index, name in enumerate(visible):
            widget = panels.get(name)
            reveal = getattr(widget, "reveal", None)
            if reveal is not None:
                self.root.after(index * 50, reveal)

    def _on_rail(self, key: str) -> None:
        if key == "settings":
            self._open_settings()
            return
        if key == "guide":
            self._open_guide()
            return
        self._switch_view(key)

    def _open_guide(self) -> None:
        """原理导读：独立窗口，不打断当前抓取和视图。"""
        win = getattr(self, "_guide_win", None)
        if win is not None:
            try:
                if win.winfo_exists():
                    win.lift()
                    win.focus_force()
                    return
            except tk.TclError:
                pass
        self._guide_win = GuideWindow(self.root, on_try=self._guide_run_demo)

    def _guide_run_demo(self) -> None:
        """导读里的「跑一遍」：关掉窗口，用现有离线示例跑 3 条。"""
        win = getattr(self, "_guide_win", None)
        if win is not None:
            try:
                win.destroy()
            except tk.TclError:
                pass
            self._guide_win = None
        self._switch_view("collect")
        self._quick_demo()

    # ------------------------------------------------------------------
    # 响应式：窄屏收起右侧指标栏，把宽度让给日志与预览
    # ------------------------------------------------------------------

    def _on_root_resize(self, event) -> None:
        if event.widget is not self.root:
            return
        self._apply_responsive(event.width)
        self._fit_drawer(event.width)
        # 等这一轮布局结束再算高度：拖动窗口时 winfo_height 还是旧值，
        # 直接算会把上一次的日志高度当成这一次的。
        self.root.after_idle(self._fit_vertical)

    def _fit_vertical(self) -> None:
        """小窗口下压日志高度，优先保证结果预览不被挤没。"""
        view = getattr(self, "_view", "")
        if view not in ("collect", "log", "result"):
            return
        try:
            root_h = self.root.winfo_height()
        except tk.TclError:
            return
        # 顶栏 + 标题带 + 外边距的固定高度；用根窗口高度推算工作区，
        # 避免拖动窗口时 left.winfo_height() 还停留在上一帧的值。
        total = max(0, root_h - 240)
        if total <= 1:
            return
        # 矮窗口优先保住概览的趋势图：收起任务卡的阶段轨（流水线画布已有四步状态）。
        compact = self.root.winfo_height() < 900
        phase = getattr(self, "_phase_box", None)
        # 简单模式本来就不显示阶段轨，自动布局不要把它重新放出来
        if phase is not None and not self._simple_mode:
            if compact and phase.winfo_manager():
                phase.pack_forget()
            elif not compact and not phase.winfo_manager():
                phase.pack(fill="x", pady=(6, 0))
        if compact != getattr(self, "_log_compact", None):
            self._log_compact = compact
            try:
                self.log.configure(height=2 if compact else 3)
            except tk.TclError:
                pass
        if view == "collect":
            self._fit_key = None
            return
        preview_floor = 0
        if view == "log":
            # 日志视图里日志卡独占剩余高度，这里只给一个保底值
            target = max(80, min(self._log_height, max(80, total - 16)))
        else:
            # 结果视图：预览空态需要标题 + 说明的完整高度，默认保底 160，
            # 窗口不够时降到 110；日志高度先让位。
            sash = 16
            preview_floor = 160
            limit = total - preview_floor - sash
            if limit < 80:
                preview_floor = max(110, preview_floor - (80 - max(limit, 0)))
                limit = total - preview_floor - sash
            target = max(80, min(self._log_height, max(80, limit)))
        key = (view, target, preview_floor)
        if key == getattr(self, "_fit_key", None):
            return
        self._fit_key = key
        self._log_row_min = target
        try:
            self.left.rowconfigure(1, minsize=target)
            if view == "result":
                self.left.rowconfigure(3, minsize=preview_floor)
        except tk.TclError:
            pass

    def _apply_responsive(self, width: Optional[int] = None) -> None:
        if not getattr(self, "_panel_auto", False):
            return
        try:
            width = int(width or self.root.winfo_width())
        except (tk.TclError, TypeError, ValueError):
            return
        if width < 600:
            # 最小化 / 刚启动时的临时 1px 尺寸，不据此收起面板
            return
        self._set_right_visible(width >= 1240, auto=True)

    # ------------------------------------------------------------------
    # 动效强度 / 背景样式（界面本地偏好）
    # ------------------------------------------------------------------

    def _play_page_intro(self) -> None:
        """切页：标题与说明淡入；rich 再加页标识解码和一道扫线。"""
        for tween in self._intro_tweens:
            tween.cancel()
        self._intro_tweens = []
        if not effects.enabled("simple"):
            return
        for label, target in (
            (self._page_title_label, TEXT),
            (self._page_sub_label, MUTED),
        ):
            tween = effects.fade_label(label, BG, target, 260)
            if tween is not None:
                self._intro_tweens.append(tween)
        if effects.enabled("rich"):
            kicker = self._page_kicker_var.get()
            tween = effects.scramble(
                self._page_kicker_label, self._page_kicker_var.set, kicker, 420
            )
            if tween is not None:
                self._intro_tweens.append(tween)
            self._main_canvas.streak(560)

    def _slide_drawer_in(self) -> None:
        """rich：抽屉展开时宽度从窄到宽滑入；其余强度直接显示。"""
        if not effects.enabled("rich") or getattr(self, "_view", "") != "flow":
            return
        target = int(getattr(self, "_drawer_w", 0) or 0)
        if target < 120:
            return
        start = 40

        def frame(t: float) -> None:
            try:
                self._drawer.configure(width=int(start + (target - start) * t))
            except tk.TclError:
                pass

        from .motion import ease_out_expo

        Tween(self.root, 280, frame, ease_out_expo, frame_ms=34).start()

    def _apply_look_preferences(self, settings: Optional[Settings] = None) -> None:
        """设置保存后立即套用动效强度与背景样式，不用重启。"""
        source = settings or self.settings
        if source is not None:
            effects.configure(source.effects, source.background)
        repaint_all()
        try:
            self._draw_pipeline(grid=True)
        except tk.TclError:
            pass
        self._start_trend_intro()
        self._stop_fx_loop()
        self._ensure_fx_loop()

    def _fx_should_run(self) -> bool:
        return (
            effects.enabled("rich")
            and effects.background() != "plain"
            and not self._ambient_paused
        )

    def _ensure_fx_loop(self) -> None:
        """rich 的环境动画（卫星、扫光）：约 10fps 的一个小定时器，最小化时停掉。"""
        if self._fx_job is not None or not self._fx_should_run():
            return
        try:
            self._fx_job = self.root.after(100, self._fx_tick)
        except tk.TclError:
            self._fx_job = None

    def _stop_fx_loop(self) -> None:
        if self._fx_job is not None:
            try:
                self.root.after_cancel(self._fx_job)
            except tk.TclError:
                pass
            self._fx_job = None
        try:
            self._main_canvas.delete("sweep")
        except (tk.TclError, AttributeError):
            pass

    def _fx_tick(self) -> None:
        self._fx_job = None
        if not self._fx_should_run():
            self._stop_fx_loop()
            return
        now = time.perf_counter()
        running = getattr(self, "_flow_state", "idle") == "running"
        try:
            self._head_canvas.step(now, running)
            self._main_canvas.step(now, running)
        except tk.TclError:
            return
        self._ensure_fx_loop()

    def _toggle_right_panel(self) -> None:
        self._set_right_visible(not self._right_visible)

    def _set_right_visible(self, visible: bool, *, auto: bool = False) -> None:
        """流水线右侧抽屉（日志 / 本次 / 活动）的展开与收起。"""
        visible = bool(visible)
        if not auto:
            self._panel_auto = False
        if visible != getattr(self, "_right_visible", True):
            self._right_visible = visible
            if visible:
                self._drawer.grid()
                self._slide_drawer_in()
            else:
                self._drawer.grid_remove()
            self.root.after_idle(lambda: self._draw_pipeline(grid=True))
        text = "收起抽屉" if visible else "展开抽屉"
        self.panel_link.configure(text="隐藏抽屉" if visible else "显示抽屉")
        link = getattr(self, "_pipe_drawer_link", None)
        if link is not None:
            link.configure(text=text)

    def _toggle_ui_mode(self) -> None:
        """在「简单自动」和「详细」之间切换，并记住选择。"""
        self._simple_mode = not self._simple_mode
        self._apply_ui_mode()
        self._save_settings()
        if self._simple_mode:
            self._toast("简单模式 · 选站点，点开始就行", ACCENT, duration=2400)
        else:
            self._toast("详细模式 · 可调页数、条数、间隔与格式", ACCENT, duration=2400)

    def _apply_ui_mode(self) -> None:
        """简单模式只留站点 + 关键词 + 开始，其余高级入口全部收起。"""
        simple = self._simple_mode
        self._mode_btn.configure(text="详细模式" if simple else "简单模式")
        if simple:
            self._show_quick_card(True)
            for widget in (
                self._site_chips, self._task_links, self._hint_links,
                self._options_row, self._phase_box,
                self._demo_btn, self._batch_btn, self._schedule_btn,
            ):
                widget.pack_forget()
            # 简单模式没有高级参数，分隔线也一起收起，给日志和预览让高度
            self._param_hairline.pack_forget()
            if not self._smart_row.winfo_manager():
                self._smart_row.pack(fill="x", pady=(4, 2), after=self.site_combo)
            if self._current_site() is None:
                self.hero_context_var.set("选站点 → 点开始抓取")
        else:
            self._show_quick_card(False)
            self._smart_row.pack_forget()
            self._site_chips.pack(side="left", padx=(14, 0))
            self._task_links.pack(side="right")
            self._hint_links.pack(side="right")
            if not self._param_hairline.winfo_manager():
                self._param_hairline.pack(fill="x", pady=(8, 8))
            self._options_row.pack(
                fill="x", pady=(6, 0), before=self._param_hairline
            )
            self._phase_box.pack(fill="x", pady=(6, 0))
            self._demo_btn.pack(side="left", padx=(12, 0))
            self._batch_btn.pack(side="left", padx=(10, 0))
            self._schedule_btn.pack(side="left", padx=(10, 0))
            if self._current_site() is None:
                self.hero_context_var.set("选择站点后开始")
        self._update_budget()
        if hasattr(self, "preview"):
            self.preview.set_empty_hint(
                "还没有数据 · 点「开始抓取」后，写入的条目会实时出现在这里"
                if simple
                else "还没有数据 · 点「开始抓取」或「试跑示例」，写入的条目会实时出现在这里"
            )
        if not self._history and hasattr(self, "_idle_step_labels"):
            self._apply_idle_copy()
        self._fit_vertical()

    # ------------------------------------------------------------------
    # 右侧：运行概览、主题、快捷键
    # ------------------------------------------------------------------

    def _on_check_click(self, _button=None) -> None:
        if self._check_running:
            self._cancel_check()
        else:
            self._validate_selectors()

    def _validate_selectors(self) -> None:
        """后台线程抓起始页；界面保持可操作，期间按钮变成「取消检查」。"""
        if self.worker is not None and self.worker.is_alive():
            messagebox.showinfo("提示", "抓取进行中，请先停止再校验选择器。")
            return
        if self._check_running:
            return
        site = self._current_site()
        if site is None:
            messagebox.showwarning("没有站点", "请先选择一个站点。")
            return
        keyword = self.keyword_var.get().strip()
        if site.needs_keyword and not keyword:
            messagebox.showwarning("需要关键词", "请先填写关键词，再检查选择器。")
            return

        self._check_token += 1
        token = self._check_token
        self._check_running = True
        self._set_check_buttons(cancel=True)
        self._append(f"检查选择器：{site.describe()} → {site.entry_url}")
        self._set_status("检查选择器…", ACCENT)
        if not self._ambient_paused:
            self.status_pulse.start()
        overrides = self._network_overrides()
        variables = self._variable_values()
        self._check_thread = threading.Thread(
            target=self._check_worker,
            args=(token, site, overrides, keyword, variables),
            daemon=True,
        )
        self._check_thread.start()

    def _check_worker(
        self,
        token: int,
        site: SiteConfig,
        overrides: dict,
        keyword: str,
        variables: Optional[dict] = None,
    ) -> None:
        try:
            report = run_selector_check(
                site,
                keyword=keyword,
                variables=variables,
                storage_state=self._login_state_for(site),
                show=3,
                respect_robots=site.respect_robots,
                proxy=overrides.get("proxy"),
                user_agents=overrides.get("user_agents"),
                proxies=overrides.get("proxies"),
                cookie=overrides.get("cookie"),
            )
        except Exception as exc:  # noqa: BLE001 - 网络/解析异常都要反馈到界面
            self.ui_queue.put(("check_error", token, str(exc)))
            return
        self.ui_queue.put(("check_ok", token, site.key, report))

    def _cancel_check(self) -> None:
        if not self._check_running:
            return
        self._check_token += 1
        self._check_running = False
        self._set_check_buttons(cancel=False)
        if self.worker is None or not self.worker.is_alive():
            self.status_pulse.stop()
        self._set_status("已取消检查", WARN)
        self._append("选择器检查已取消（后台请求会在超时后自行结束）")
        self._toast("选择器检查已取消", WARN)

    def _finish_check(self) -> None:
        self._check_running = False
        self._set_check_buttons(cancel=False)
        if self.worker is None or not self.worker.is_alive():
            self.status_pulse.stop()

    def _set_check_buttons(self, *, cancel: bool) -> None:
        for button in (self._task_check_btn, self._site_check_btn):
            try:
                button.configure(text="取消检查" if cancel else "检查选择器")
            except tk.TclError:
                pass

    def _on_check_ok(self, token: int, key: str, report) -> None:
        if token != self._check_token:
            return
        self._finish_check()
        self._last_check_key = key
        self._last_check_report = report
        if report.error:
            self._set_status("检查失败", ERROR)
        elif report.hits == 0:
            self._set_status("未命中条目", WARN)
        else:
            self._set_status(f"检查完成 · 命中 {report.hits} 条", OK)
        self._append(format_report_text(report))
        self._refresh_site_table(self._current_site())
        SelectorCheckDialog(self.root, report)

    def _on_check_error(self, token: int, message: str) -> None:
        if token != self._check_token:
            return
        self._finish_check()
        self._set_status("检查失败", ERROR)
        self._append(f"ERROR   检查失败：{message}")
        messagebox.showerror("检查失败", message)

    # ------------------------------------------------------------------
    # 批量队列
    # ------------------------------------------------------------------

    def _open_batch(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            messagebox.showinfo("提示", "抓取进行中，请先停止再启动队列。")
            return
        if self._check_running:
            messagebox.showinfo("提示", "选择器检查进行中，请稍候。")
            return
        sites = [(key, site.name) for key, site in self.config.sites.items()]
        if not sites:
            messagebox.showwarning("没有站点", "配置里还没有可用站点。")
            return
        BatchQueueDialog(self.root, sites, self._start_queue)

    def _start_queue(self, keys: list[str]) -> None:
        self._queue_keys = list(keys)
        self._queue_active = True
        self._append(f"批量队列：共 {len(keys)} 个站点，按顺序执行。")
        self._start_next_queue()

    def _start_next_queue(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            return
        if not self._queue_keys:
            if self._queue_active:
                self._queue_active = False
                self._set_status("队列完成", OK)
                self._append("批量队列已全部完成。")
                self._toast("批量队列已全部完成", OK)
            return
        key = self._queue_keys.pop(0)
        if key not in self.config.sites:
            self._append(f"WARNING 跳过不存在的站点：{key}")
            self.root.after(10, self._start_next_queue)
            return
        self._reload_sites(select=key)
        self._append(
            f"队列执行：{key}（剩余 {len(self._queue_keys)} 个）"
        )
        self._start(from_queue=True)

    def _reload_after_editor(self, key: str, *, created: bool) -> None:
        try:
            self.config = load_config(self.config_path)
        except (ConfigError, OSError) as exc:
            messagebox.showerror("配置错误", str(exc))
            return
        self._reload_sites(select=key)
        action = "新建" if created else "更新"
        self._append(f"已{action}站点并选用：{key}")

    def _open_quick_crawl(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            self._toast("抓取进行中 · 请先停止再换网址", WARN)
            return
        if self._check_running:
            self._toast("选择器检查进行中 · 请稍候", WARN)
            return
        QuickCrawlDialog(self.root, self._run_quick_site)

    def _run_quick_site(self, payload: dict) -> None:
        url = str(payload.get("url") or "").strip()
        candidate = payload.get("candidate")
        if not url or candidate is None:
            return

        key = make_quick_key(urlparse(url).netloc, set(self.config.sites))
        try:
            site_dict = build_site_dict(
                key=key,
                url=url,
                title=str(payload.get("title") or ""),
                candidate=candidate,
                next_selector=payload.get("next_selector"),
                pages=int(payload.get("pages") or 1),
                render=bool(payload.get("render")),
            )
        except (TypeError, ValueError) as exc:
            messagebox.showerror("无法创建站点", str(exc))
            return

        if bool(payload.get("save")):
            try:
                upsert_site(self.config_path, key, site_dict, replace=False)
            except Exception as exc:  # noqa: BLE001 - 保存失败要反馈到界面
                messagebox.showerror("无法保存站点", str(exc))
                return

        try:
            site = site_config_from_dict(key, site_dict, self.config.defaults)
        except (ConfigError, ValueError, OSError) as exc:
            messagebox.showerror("配置不合法", str(exc))
            return

        self.config.sites[key] = site
        self._reload_sites(select=key)
        if bool(payload.get("save")):
            self._append(f"已保存并选用站点：{key}")
        else:
            self._append(
                f"临时站点 {key} · 本次会话有效；勾选「保存为站点」可长期使用"
            )

        # 一键抓用识别时填的页数与默认顺序并发，不沿用上一次详细模式参数
        self.max_pages_var.set(str(site.page_limit))
        self.limit_var.set("0")
        self.delay_var.set(f"{site.delay:g}")
        self.concurrency_var.set("1")
        self.format_var.set("both")
        self._toast(f"网址一键抓 · {key}", ACCENT)
        self._start()

    def _open_wizard(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            messagebox.showinfo("提示", "抓取进行中，请先停止再新建站点。")
            return
        SiteWizard(
            self.root,
            self.config_path,
            lambda key: self._reload_after_editor(key, created=True),
            open_yaml=self._open_config,
        )

    def _open_editor(self, focus: Optional[str] = None) -> None:
        if self.worker is not None and self.worker.is_alive():
            messagebox.showinfo("提示", "抓取进行中，请先停止再编辑站点。")
            return
        key = self._selected_key()
        if not key:
            messagebox.showwarning("没有站点", "请先选择一个站点，或点「新建站点」。")
            return
        if key in (DEMO_KEY, DEMO_JSON_KEY):
            self._toast("内置示例站点不能编辑，请新建自己的站点", WARN)
            return

        SiteEditor(
            self.root,
            self.config_path,
            lambda k: self._reload_after_editor(k, created=False),
            edit_key=key,
            open_yaml=self._open_config,
            focus=focus,
        )

    def _quick_demo(self) -> None:
        """一键试跑：HTML 离线示例，最多 3 条、只跑 1 页。"""
        self._run_demo_site(DEMO_KEY, "本地离线示例")

    def _quick_json_demo(self) -> None:
        """一键试跑：JSON 接口示例，用来演示 source: json。"""
        self._run_demo_site(DEMO_JSON_KEY, "本地 JSON 接口")

    def _run_demo_site(self, key: str, label: str) -> None:
        if self.worker is not None and self.worker.is_alive():
            messagebox.showinfo("提示", "抓取进行中，请先停止。")
            return
        if not self._ensure_demo_site():
            self._toast("离线示例无法启动，请查看运行日志", WARN)
            return
        self._reload_sites(select=key)
        self.limit_var.set("3")
        self.max_pages_var.set("1")
        try:
            delay = float(self.delay_var.get().strip() or "1")
        except ValueError:
            delay = 1.0
        if delay > 1.5:
            self.delay_var.set("1.0")
        self.format_var.set("both")
        self._append(f"试跑示例：{label}，最多 3 条，1 页。")
        self._start(demo=True)

    def _ensure_demo_site(self) -> bool:
        """启动（或复用）本机示例服务，并把 HTML / JSON 示例挂到当前配置里。"""
        server = self._demo_server
        if server is None:
            html = self._asset_path("demo/quotes.html")
            if html is None:
                self._append("离线示例素材缺失，请检查 assets/demo/quotes.html。")
                return False
            try:
                server = DemoServer(html)
            except Exception as exc:  # noqa: BLE001 - 端口/权限问题不应阻断试跑
                self._append(f"离线示例服务启动失败：{exc}")
                return False
            self._demo_server = server
        self.config.sites[DEMO_KEY] = make_demo_site(server.url)
        self.config.sites[DEMO_JSON_KEY] = make_demo_json_site(server.json_url)
        return True

    def shutdown(self) -> None:
        """关闭本机示例服务；启动失败或从未使用时什么也不做。"""
        server = getattr(self, "_demo_server", None)
        if server is None:
            return
        try:
            server.close()
        except Exception:  # noqa: BLE001 - 退出阶段不因清理失败报错
            pass
        self._demo_server = None

    def _update_progress_bar(self) -> None:
        """按页数和条数上限综合估算进度；两者都没有用不定进度动画。"""
        fractions = []
        if self._max_pages_run > 1:
            pages = self._metric_value("pages")
            fractions.append(pages / max(1, self._max_pages_run))
        if self._limit_run > 0:
            items = self._metric_value("items")
            fractions.append(items / max(1, self._limit_run))
        if not fractions:
            return
        pct = min(100, int(100 * max(fractions)))
        self.progress.configure(mode="determinate", maximum=100, value=pct)

    def _estimate_remaining(self, pages: int, elapsed: float) -> Optional[float]:
        """按「每页平均耗时」粗估剩余秒数；只有已知页数上限时才有意义。"""
        if self._max_pages_run <= 1 or pages <= 0 or elapsed <= 0:
            return None
        per_page = elapsed / pages
        return max(0.0, per_page * (self._max_pages_run - pages))

    def _build_login_card(self, parent: tk.Frame) -> None:
        """登录态看板：状态、有效期与登录 / 刷新 / 清除入口。"""
        card_frame = tk.Frame(
            parent, bg=CARD, highlightbackground=BORDER,
            highlightthickness=1, bd=0,
        )
        card_frame.pack(fill="x", pady=(8, 0))
        inner = tk.Frame(card_frame, bg=CARD)
        inner.pack(fill="x", padx=CARD_X, pady=6)
        section_label(inner, "登录态", "AUTH").pack(anchor="w")

        self._login_status_var = tk.StringVar(value="未登录")
        tk.Label(
            inner, textvariable=self._login_status_var,
            font=FONT_BOLD, fg=TEXT, bg=CARD, anchor="w",
        ).pack(fill="x", pady=(3, 0))
        self._login_detail_var = tk.StringVar(value="")
        tk.Label(
            inner, textvariable=self._login_detail_var,
            font=FONT_SMALL, fg=MUTED, bg=CARD, anchor="w",
            justify="left", wraplength=280,
        ).pack(fill="x", pady=(1, 2))

        links = tk.Frame(inner, bg=CARD)
        links.pack(fill="x")
        link_button(links, "账号", self._show_accounts).pack(side="left")
        link_button(links, "明细", self._show_login_details).pack(
            side="left", padx=(16, 0)
        )
        link_button(links, "登录", self._browser_login).pack(
            side="left", padx=(16, 0)
        )
        link_button(links, "刷新", self._refresh_login_state).pack(
            side="left", padx=(16, 0)
        )
        link_button(links, "清除", self._clear_login_state).pack(
            side="left", padx=(16, 0)
        )
        self._refresh_login_card()

    def _refresh_login_card(self) -> None:
        status = getattr(self, "_login_status_var", None)
        if status is None:
            return
        site = self._current_site()
        self._pipe_logged_in = False
        if site is None:
            status.set("未登录")
            self._login_detail_var.set("先选择一个站点")
            return
        state = self._login_state_for(site)
        self._pipe_logged_in = bool(state)
        if not state:
            status.set("未登录")
            self._login_detail_var.set("需登录的站点点「登录」")
            return
        summary = state_summary(Path(state))
        if summary.get("error"):
            status.set("登录态不可用")
            self._login_detail_var.set(str(summary["error"])[:90])
            return
        cookies = int(summary.get("cookies") or 0)
        if cookies == 0:
            status.set("登录态为空")
            self._login_detail_var.set("文件存在，但没有可用 Cookie；请重新登录")
            return
        status.set(f"已登录 · {cookies} 条 Cookie")
        parts = ["已加密"] if summary.get("encrypted") else ["明文（下次写入会加密）"]
        expires_in = summary.get("expires_in")
        if expires_in is None:
            parts.append("会话 Cookie")
        elif expires_in <= 0:
            parts.append("已过期，请重新登录")
        elif expires_in < 3600:
            parts.append(f"最早 {int(expires_in // 60)} 分钟后过期")
        elif expires_in < 86400:
            parts.append(f"最早 {expires_in / 3600:.1f} 小时后过期")
        else:
            parts.append(f"最早 {expires_in / 86400:.1f} 天后过期")
        if expires_in is not None and 0 < expires_in < 3 * 86400:
            # 三天内到期：在明细里提前提醒，避免定时任务某天突然全失败
            parts.insert(0, "⚠ 即将过期（3 天内）")
        self._login_detail_var.set(" · ".join(parts))

    def _show_history(self) -> None:
        """打开完整运行历史（含命令行 / 计划任务 / API 触发的轮次）。"""
        from .history_dialog import HistoryDialog

        HistoryDialog(self.root, self.base_dir, site=self._selected_key() or "")

    def _show_changes(self) -> None:
        site = self._current_site()
        if site is None:
            return
        from ..snapshot import changes_path

        path = changes_path(site.output)
        if not path.is_file():
            messagebox.showinfo(
                "没有变更记录",
                "当前站点还没有快照；先运行一轮，下一轮开始记录变更。",
            )
            return
        ChangeDialog(self.root, site, site.output)

    def _show_accounts(self) -> None:
        site = self._current_site()
        if site is None:
            return
        AccountDialog(
            self.root,
            site,
            self.base_dir,
            on_changed=self._refresh_login_card,
        )

    def _show_login_details(self) -> None:
        site = self._current_site()
        if site is None:
            return
        state = self._login_state_for(site)
        if not state:
            messagebox.showinfo("没有登录态", "当前站点还没有保存登录态。")
            return
        try:
            cookies, origins = state_cookies(Path(state))
            summary = state_summary(Path(state))
        except ValueError as exc:
            messagebox.showerror("读取失败", str(exc))
            return
        CookieDialog(
            self.root,
            site,
            Path(state),
            cookies,
            origins,
            encrypted=bool(summary.get("encrypted")),
        )

    def _clear_login_state(self) -> None:
        site = self._current_site()
        if site is None:
            return
        if site.storage_state:
            messagebox.showinfo(
                "登录态由配置指定",
                "该站点的 storage_state 写在 sites.yaml 里；\n"
                "请先改配置或手动删除对应文件。",
            )
            return
        names = resolve_account_names(self.base_dir, site.key)
        if names and names[0] != "默认":
            messagebox.showinfo(
                "账号库登录态",
                "当前使用「账号」窗口里的账号登录态；\n"
                "请在那里删除账号或切换主账号。",
            )
            return
        state = self._login_state_for(site)
        if not state or not Path(state).is_file():
            messagebox.showinfo("没有登录态", "当前站点还没有保存登录态。")
            return
        if not messagebox.askyesno(
            "清除登录态",
            f"删除 {state}？\n之后需要重新登录才能访问该站点。",
        ):
            return
        try:
            Path(state).unlink()
        except OSError as exc:
            messagebox.showerror("删除失败", str(exc))
            return
        self._append(f"已清除登录态：{state}")
        self._toast("登录态已清除", OK)
        self._refresh_login_card()

    def _build_recent_card(self, parent: tk.Frame) -> None:
        """最近三轮：填上右侧空白，也给一个直接打开输出的入口。"""
        card_frame = tk.Frame(
            parent, bg=CARD, highlightbackground=BORDER,
            highlightthickness=1, bd=0,
        )
        card_frame.pack(fill="x", pady=(12, 0))
        inner = tk.Frame(card_frame, bg=CARD)
        inner.pack(fill="x", padx=CARD_X, pady=CARD_Y)
        header_row = tk.Frame(inner, bg=CARD)
        header_row.pack(fill="x")
        section_label(header_row, "最近运行", "RUNS").pack(side="left")
        link_button(header_row, "全部", self._show_history).pack(
            side="right", padx=(0, 12)
        )
        link_button(header_row, "变更", self._show_changes).pack(side="right")
        self._history_summary_var = tk.StringVar(value="")
        tk.Label(
            inner,
            textvariable=self._history_summary_var,
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            anchor="w",
        ).pack(fill="x", pady=(6, 0))
        self._recent_box = tk.Frame(inner, bg=CARD)
        self._recent_box.pack(fill="x", pady=(8, 0))
        self._refresh_history_summary()
        self._refresh_recent()

    def _refresh_recent(self) -> None:
        box = getattr(self, "_recent_box", None)
        if box is None:
            return
        for child in box.winfo_children():
            child.destroy()
        entries = list(getattr(self, "_history", []))[:3]
        if not entries:
            tk.Label(
                box, text="还没有运行记录", font=FONT_SMALL, fg=FAINT, bg=CARD,
                anchor="w",
            ).pack(fill="x")
            return
        for entry in entries:
            row = tk.Frame(box, bg=CARD_2)
            row.pack(fill="x", pady=(0, 5))
            time_text = str(entry.get("time", ""))[5:]
            tk.Label(
                row, text=time_text, font=FONT_CODE, fg=FAINT, bg=CARD_2
            ).pack(side="left", padx=(8, 8), pady=5)
            site = str(entry.get("site", "")) or "—"
            items = entry.get("items", 0)
            elapsed = entry.get("elapsed", 0)
            tk.Label(
                row,
                text=f"{site} · {items} 条 · {float(elapsed):.0f}s",
                font=FONT_SMALL, fg=TEXT, bg=CARD_2, anchor="w",
            ).pack(side="left", fill="x", expand=True)
            link_button(
                row, "打开", lambda e=entry: self._open_recent_output(e)
            ).pack(side="right", padx=(0, 6))

    def _open_recent_output(self, entry: dict) -> None:
        path = Path(str(entry.get("output", "")))
        if path.exists():
            open_path(path)
        else:
            self._toast("输出目录不存在", WARN)

    def _build_stats_card(self, parent: tk.Frame) -> None:
        """本次运行面板：与其它卡片同一块石墨底，读数用纸白。"""
        card_frame = tk.Frame(
            parent, bg=CARD, highlightbackground=BORDER,
            highlightthickness=1, bd=0,
        )
        card_frame.pack(fill="x")
        # 顶部细线只在运行中换成酸柠：这张卡记录的是「正在跑的这一轮」
        self._stats_edge = tk.Frame(card_frame, bg=BORDER_STRONG, height=3)
        self._stats_edge.pack(fill="x")
        cut = tk.Canvas(
            card_frame, width=18, height=18, bg=CARD,
            highlightthickness=0, bd=0,
        )
        cut.place(relx=1.0, y=3, anchor="ne")
        cut.create_polygon(0, 0, 18, 0, 18, 18, fill=CARD, outline="")
        cut.create_line(0, 0, 18, 18, fill=BORDER)

        inner = tk.Frame(card_frame, bg=CARD)
        inner.pack(fill="x", padx=CARD_X, pady=12)

        head = tk.Frame(inner, bg=CARD)
        head.pack(fill="x")
        tk.Label(
            head, text="本次运行", font=FONT_SECTION, fg=TEXT, bg=CARD
        ).pack(side="left")
        tk.Label(
            head, text="METRICS 01", font=FONT_KICKER, fg=FAINT, bg=CARD
        ).pack(side="left", padx=(10, 0), pady=(3, 0))

        hero_box = tk.Frame(head, bg=CARD)
        hero_box.pack(side="right")
        hero_label = tk.Label(
            hero_box,
            textvariable=self.metric_vars["items"],
            font=FONT_NUMBER,
            fg=TEXT,
            bg=CARD,
        )
        hero_label.pack(side="left")
        self.metric_labels["items"] = hero_label
        # 单位「条」等第一次有数据再出现，空闲时不留「— 条」这种读法
        self._hero_unit = tk.Label(
            hero_box, text="条", font=FONT_SMALL, fg=MUTED, bg=CARD
        )

        tk.Frame(inner, bg=BORDER, height=1).pack(fill="x", pady=(8, 12))

        # 运行明细：第一次运行前收起，换成下面的空闲引导，避免一排零占满侧栏
        self._stats_body = tk.Frame(inner, bg=CARD)
        self._stats_body.pack(fill="x")

        grid = tk.Frame(self._stats_body, bg=CARD)
        grid.pack(fill="x")
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)

        # 页数 / 用时放在主视觉做快速总览，这里只留需要拆开看的明细
        metrics = [
            ("details", "详情页"),
            ("dups", "重复"),
            ("errors", "失败"),
            ("throughput", "吞吐"),
        ]
        for index, (key, label) in enumerate(metrics):
            cell = tk.Frame(grid, bg=CARD)
            cell.grid(row=index // 2, column=index % 2, sticky="ew", pady=(0, 6))
            var = (
                self.throughput_var
                if key == "throughput"
                else self.metric_vars[key]
            )
            tk.Label(
                cell, text=label, font=FONT_SMALL, fg=MUTED, bg=CARD
            ).pack(side="left")
            value_label = tk.Label(
                cell,
                textvariable=var,
                font=FONT_DATA,
                fg=TEXT,
                bg=CARD,
            )
            value_label.pack(side="right")
            self.metric_labels[key] = value_label

        spark_row = tk.Frame(self._stats_body, bg=CARD)
        spark_row.pack(fill="x", pady=(0, 6))
        spark_head = tk.Frame(spark_row, bg=CARD)
        spark_head.pack(fill="x")
        tk.Label(
            spark_head, text="页面耗时", font=FONT_SMALL,
            fg=MUTED, bg=CARD,
        ).pack(side="left")
        self.page_spark_note_var = tk.StringVar(value="—")
        tk.Label(
            spark_head, textvariable=self.page_spark_note_var,
            font=FONT_CODE, fg=MUTED, bg=CARD,
        ).pack(side="right")
        self.page_spark = Sparkline(
            spark_row, width=220, height=28, bg=CARD, color=MUTED
        )
        self.page_spark.pack(fill="x", pady=(2, 0))

        comp_head = tk.Frame(self._stats_body, bg=CARD)
        comp_head.pack(fill="x")
        tk.Label(
            comp_head, text="运行构成", font=FONT_SMALL,
            fg=MUTED, bg=CARD,
        ).pack(side="left")
        tk.Label(
            comp_head, text="FLOW", font=FONT_KICKER,
            fg=MUTED, bg=CARD,
        ).pack(side="left", padx=(6, 0), pady=(1, 0))
        self.composition = CompositionChart(
            self._stats_body, width=220, height=68, bg=CARD, color=MUTED
        )
        self.composition.pack(fill="x", pady=(2, 6))

        info = tk.Frame(self._stats_body, bg=CARD)
        info.pack(fill="x")
        info.columnconfigure(1, weight=1)
        info.columnconfigure(3, weight=1)
        for index, (label, var) in enumerate(
            (
                ("错误率", self.error_rate_var),
                ("输出体积", self.output_size_var),
                ("库内累计", self.db_total_var),
            )
        ):
            cell = tk.Frame(info, bg=CARD)
            cell.grid(
                row=index // 2, column=(index % 2) * 2,
                sticky="ew", pady=(0, 4),
            )
            tk.Label(
                cell, text=label, font=FONT_SMALL, fg=MUTED, bg=CARD
            ).pack(side="left")
            tk.Label(
                cell, textvariable=var, font=FONT_DATA, fg=TEXT, bg=CARD
            ).pack(side="right", padx=(8, 12))

        tk.Frame(self._stats_body, bg=BORDER, height=1).pack(fill="x", pady=(0, 8))

        out_row = tk.Frame(self._stats_body, bg=CARD)
        out_row.pack(fill="x")
        tk.Label(
            out_row, text="输出目录", font=FONT_SMALL, fg=MUTED, bg=CARD
        ).pack(side="left")
        self.open_dir_link = link_button(out_row, "打开", self._open_output)
        self.open_dir_link.configure(state="disabled")
        self.open_dir_link.pack(side="right")

        self.output_var = tk.StringVar(value="尚未生成 · 先试跑一次")
        tk.Label(
            self._stats_body,
            textvariable=self.output_var,
            font=FONT_SMALL,
            fg=TEXT,
            bg=CARD,
            wraplength=258,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(4, 0))

        # 空闲态：第一次运行前不铺一排零值，直接给下一步和上一轮摘要
        self._stats_idle = tk.Frame(inner, bg=CARD)
        self._stats_idle.pack(fill="x", pady=(2, 0))
        tk.Label(
            self._stats_idle, text="READY", font=FONT_KICKER,
            fg=FAINT, bg=CARD, anchor="w",
        ).pack(fill="x", pady=(0, 4))
        self.idle_title_var = tk.StringVar(value="等待第一轮运行")
        tk.Label(
            self._stats_idle, textvariable=self.idle_title_var,
            font=FONT_SECTION, fg=TEXT, bg=CARD, anchor="w",
        ).pack(fill="x")
        summary, note, step_texts = self._idle_copy()
        self.idle_summary_var = tk.StringVar(value=summary)
        tk.Label(
            self._stats_idle, textvariable=self.idle_summary_var,
            font=FONT_SMALL, fg=TEXT, bg=CARD, anchor="w",
            wraplength=258, justify="left",
        ).pack(fill="x", pady=(6, 0))
        self.idle_note_var = tk.StringVar(value=note)
        tk.Label(
            self._stats_idle, textvariable=self.idle_note_var,
            font=FONT_SMALL, fg=MUTED, bg=CARD, anchor="w",
            wraplength=258, justify="left",
        ).pack(fill="x", pady=(4, 0))
        steps = tk.Frame(self._stats_idle, bg=CARD)
        steps.pack(fill="x", pady=(10, 0))
        self._idle_step_labels: list[tk.Label] = []
        for index, text in enumerate(step_texts):
            row = tk.Frame(steps, bg=CARD)
            row.pack(fill="x", pady=(0, 4))
            tk.Label(
                row, text=f"{index + 1:02d}", font=FONT_KICKER, fg=FAINT,
                bg=CARD, width=3, anchor="w",
            ).pack(side="left")
            label = tk.Label(
                row, text=text, font=FONT_SMALL, fg=MUTED, bg=CARD,
                anchor="w",
            )
            label.pack(side="left")
            self._idle_step_labels.append(label)
        self._idle_actions = tk.Frame(self._stats_idle, bg=CARD)
        link_button(
            self._idle_actions, "载入上次", self._load_last_run
        ).pack(side="left")
        link_button(
            self._idle_actions, "打开输出", self._open_last_output
        ).pack(side="left", padx=(14, 0))
        self._show_stats_idle()

    def _show_stats_idle(self) -> None:
        body = getattr(self, "_stats_body", None)
        idle = getattr(self, "_stats_idle", None)
        if body is None or idle is None:
            return
        if body.winfo_manager():
            body.pack_forget()
        if not idle.winfo_manager():
            idle.pack(fill="x", pady=(2, 0))

    def _show_stats_body(self) -> None:
        body = getattr(self, "_stats_body", None)
        idle = getattr(self, "_stats_idle", None)
        if body is None or idle is None:
            return
        if idle.winfo_manager():
            idle.pack_forget()
        if not body.winfo_manager():
            body.pack(fill="x")

    def _idle_copy(self) -> tuple[str, str, tuple[str, str, str]]:
        """空闲态文案：简单模式不提隐藏的参数框和试跑入口。"""
        if self._simple_mode:
            return (
                "选好站点，点「开始抓取」。",
                "需要关键词的站点，填好关键词再开始。",
                ("选一个站点", "填关键词（需要时）", "点「开始抓取」"),
            )
        return (
            "选好站点，点「开始抓取」。",
            "想先看效果，用任务卡里的「试跑示例（3 条）」。",
            ("选一个站点", "确认页数 / 条数 / 格式", "点「开始抓取」或先试跑"),
        )

    def _apply_idle_copy(self) -> None:
        summary, note, step_texts = self._idle_copy()
        self.idle_summary_var.set(summary)
        self.idle_note_var.set(note)
        for label, text in zip(self._idle_step_labels, step_texts):
            label.configure(text=text)

    def _refresh_stats_idle(self) -> None:
        """侧栏空闲摘要：有历史就讲上一轮，没有就给下一步。"""
        title = getattr(self, "idle_title_var", None)
        if title is None:
            return
        if not self._history:
            title.set("等待第一轮运行")
            self._apply_idle_copy()
            self._idle_actions.pack_forget()
            return
        entry = self._history[0]
        state = (
            "已停止" if entry.get("stopped")
            else ("有失败" if entry.get("errors") else "完成")
        )
        title.set("上一轮运行")
        self.idle_summary_var.set(
            f"{entry.get('site', '')} · {entry.get('items', 0)} 条 · "
            f"{float(entry.get('elapsed', 0)):.1f}s"
        )
        self.idle_note_var.set(
            f"{entry.get('time', '')} · {state} · "
            f"{entry.get('pages', 0)} 页 · 输出 {Path(str(entry.get('output', ''))).name}"
        )
        self._idle_actions.pack(fill="x", pady=(8, 0))

    def _load_last_run(self, entry: Optional[dict] = None) -> None:
        if self.worker is not None and self.worker.is_alive():
            self._toast("请先停止当前任务再载入参数", WARN)
            return
        if entry is None:
            if not self._history:
                return
            entry = self._history[0]
        key = str(entry.get("site", ""))
        if key in (DEMO_KEY, DEMO_JSON_KEY) and not self._ensure_demo_site():
            self._toast("离线示例无法启动，请查看运行日志", WARN)
            return
        if key not in self.config.sites:
            self._toast(f"配置里已经没有站点 {key}", WARN)
            return
        self._reload_sites(select=key)
        site = self._current_site()
        if entry.get("max_pages") and site is not None and site.sitemap is None:
            self.max_pages_var.set(str(entry["max_pages"]))
        if entry.get("limit") is not None:
            self.limit_var.set(str(entry["limit"]))
        if entry.get("delay") is not None:
            self.delay_var.set(f"{float(entry['delay']):g}")
        if entry.get("format"):
            self.format_var.set(str(entry["format"]))
        if not self._simple_mode:
            self._validate_params(quiet=True)
        self._update_budget()
        self._append(f"已载入上一轮参数：{key}")
        self._toast(f"已载入 {key} 的上一轮参数", OK)

    def _open_last_output(self, entry: Optional[dict] = None) -> None:
        if entry is None:
            if not self._history:
                return
            entry = self._history[0]
        if not entry.get("output"):
            self._toast("本轮未记录输出目录", WARN)
            return
        path = Path(str(entry["output"]))
        if not path.is_dir():
            self._toast(f"输出目录不存在：{path.name}", WARN)
            return
        open_path(path)

    def _build_shortcuts(self) -> None:
        self.root.bind("<F5>", lambda _event: self._start())
        self.root.bind("<Escape>", self._handle_escape)
        self.root.bind("<Control-k>", self._toggle_palette)
        self.root.bind(
            "<Control-f>",
            lambda _event: (self._focus_log_search(), "break")[1],
        )
        self.root.bind(
            "<Control-o>",
            lambda _event: (self._open_output(), "break")[1],
        )
        self.root.bind(
            "<Control-comma>",
            lambda _event: (self._open_settings(), "break")[1],
        )
        # 问号键。Windows 的 Tk 认 "<?>"；部分 Linux Tk 只认 keysym question。
        try:
            self.root.bind("<?>", self._handle_help_key)
        except tk.TclError:
            self.root.bind("<question>", self._handle_help_key)
        # Ctrl+1–4 保持原来的四个视图，流水线是新增的 Ctrl+5
        for index, key in enumerate(
            ("collect", "site", "log", "result", "flow"), start=1
        ):
            self.root.bind(
                f"<Control-Key-{index}>",
                lambda _event, k=key: (self._switch_view(k), "break")[1],
            )

    def _text_focused(self) -> bool:
        try:
            focus = self.root.focus_get()
        except (tk.TclError, AttributeError):
            return False
        return isinstance(
            focus,
            (tk.Entry, ttk.Entry, tk.Text, ttk.Combobox, ttk.Spinbox),
        )

    def _handle_escape(self, _event=None) -> Optional[str]:
        """输入框里的 Esc 只处理输入（清空搜索），不触发停止。"""
        if self._text_focused():
            return None
        self._stop()
        return "break"

    def _handle_help_key(self, _event=None) -> Optional[str]:
        if self._text_focused():
            return None
        self._open_shortcuts()
        return "break"

    def _focus_log_search(self) -> None:
        if getattr(self, "_view", "") not in ("log", "result") and not self._drawer_log_visible():
            self._switch_view("log")
        entry = getattr(self, "_log_search_entry", None)
        if entry is not None:
            entry.focus_set()
            entry.icursor("end")

    def _open_shortcuts(self) -> None:
        """一次性列出常用按键，避免快捷键只存在于文档里。"""
        win = getattr(self, "_shortcut_win", None)
        if win is not None:
            try:
                if win.winfo_exists():
                    win.lift()
                    win.focus_force()
                    return
            except tk.TclError:
                pass
        win = tk.Toplevel(self.root)
        self._shortcut_win = win
        win.title("快捷键")
        win.configure(bg=BG)
        win.transient(self.root)
        win.resizable(False, False)
        width, height = 470, 470
        x = self.root.winfo_rootx() + max(
            0, (self.root.winfo_width() - width) // 2
        )
        y = self.root.winfo_rooty() + max(
            0, (self.root.winfo_height() - height) // 3
        )
        win.geometry(f"{width}x{height}+{x}+{y}")
        style_window(win)

        def close() -> None:
            self._shortcut_win = None
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", close)
        win.bind("<Escape>", lambda _e: close())

        outer = tk.Frame(win, bg=BG, padx=DIALOG_X, pady=DIALOG_Y)
        outer.pack(fill="both", expand=True)
        panel = card(outer)
        panel.pack(fill="both", expand=True)
        inner = tk.Frame(panel, bg=CARD)
        inner.pack(fill="both", expand=True, padx=CARD_X, pady=CARD_Y)
        section_label(inner, "快捷键", "KEYS").pack(anchor="w")
        tk.Label(
            inner, text="不离开键盘也能完成大部分操作。",
            font=FONT_SMALL, fg=MUTED, bg=CARD, anchor="w",
        ).pack(fill="x", pady=(8, 10))
        rows = (
            ("F5", "开始抓取"),
            ("Esc", "停止抓取（输入框内只清空输入）"),
            ("Ctrl+K", "命令面板"),
            ("Ctrl+1–4", "切换采集 / 站点 / 日志 / 结果"),
            ("Ctrl+5", "打开流水线画布"),
            ("Ctrl+F", "聚焦日志搜索"),
            ("Ctrl+O", "打开输出目录"),
            ("Ctrl+,", "打开设置"),
            ("?", "打开这份快捷键帮助"),
        )
        grid = tk.Frame(inner, bg=CARD)
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)
        for row, (key, desc) in enumerate(rows):
            tk.Label(
                grid, text=key, font=FONT_CODE, fg=TEXT, bg=CARD_2,
                padx=8, pady=3,
                highlightbackground=BORDER, highlightthickness=1,
            ).grid(row=row, column=0, sticky="w", pady=(0, 6))
            tk.Label(
                grid, text=desc, font=FONT_SMALL, fg=MUTED, bg=CARD,
                anchor="w",
            ).grid(row=row, column=1, sticky="w", padx=(12, 0), pady=(0, 6))
        hairline(inner).pack(fill="x", pady=(6, 8))
        tk.Label(
            inner,
            text="输入框内的 Esc 只清空输入，不会触发停止。",
            font=FONT_SMALL, fg=FAINT, bg=CARD, anchor="w",
            wraplength=400, justify="left",
        ).pack(fill="x")
        tk.Label(
            inner,
            text="左侧索引栏的「原理」可查看代码导读。",
            font=FONT_SMALL, fg=FAINT, bg=CARD, anchor="w",
            wraplength=400, justify="left",
        ).pack(fill="x", pady=(6, 0))
        win.grab_set()
        win.after_idle(win.focus_force)

    def _toggle_palette(self, _event=None) -> str:
        if self._palette is not None:
            try:
                self._palette._close()
            except tk.TclError:
                pass
            return "break"
        self._open_palette()
        return "break"

    def _open_palette(self) -> None:
        """Ctrl+K：把高频操作集中到一个不离开键盘的入口。"""
        if self._palette is not None:
            return
        commands = [
            Command("采集助手", "描述需求，预览方案和样本", self._open_assistant),
            Command("开始抓取", "使用当前站点与参数启动", self._start, "F5"),
            Command("停止抓取", "停止当前任务，已写入的数据保留", self._stop, "Esc"),
            Command("暂停 / 继续", "在页面或条目边界暂停", self._toggle_pause),
            Command(
                "检查选择器", "抓起始页并核对字段命中",
                lambda: self._on_check_click(self._task_check_btn),
            ),
            Command(
                "浏览器登录当前站点",
                "打开浏览器手动登录 / 过验证码，保存 Cookie 供抓取复用",
                self._browser_login,
            ),
            Command(
                "刷新当前站点登录态",
                "用已有登录态访问一次站点，触发 Cookie 续期",
                self._refresh_login_state,
            ),
            Command(
                "查看登录态 Cookie",
                "打开明细窗口，查看全部 Cookie（默认打码）",
                self._show_login_details,
            ),
            Command(
                "清除当前站点登录态",
                "删除已经保存的登录态文件",
                self._clear_login_state,
            ),
            Command("切换站点", "打开资源卡片式站点库", self._open_site_library),
            Command("新建站点", "从网址自动识别列表", self._open_wizard),
            Command(
                "网址一键抓",
                "粘贴列表页地址，识别后直接抓或保存为站点",
                self._open_quick_crawl,
            ),
            Command("编辑站点", "修改选择器、详情页与去重字段", self._open_editor),
            Command("打开输出目录", "打开最近一次运行的数据目录", self._open_output),
            Command("载入上次运行", "恢复上一轮的站点与参数", self._load_last_run),
            Command(
                "定时任务", "按每天 / 每周计划运行，并在失败时发告警",
                self._open_scheduler,
            ),
            Command("试跑示例", "挑示例站点跑 1 页、最多 3 条", self._quick_demo),
            Command(
                "试跑 JSON 示例",
                "用本地接口演示 source: json 的点路径",
                self._quick_json_demo,
            ),
            Command(
                "显示 / 隐藏抽屉",
                "收起或展开流水线右侧的日志、本次明细与活动",
                self._toggle_right_panel,
            ),
            Command("快捷键帮助", "查看 F5 / Ctrl+K 等按键说明", self._open_shortcuts, "?"),
            Command("原理导读", "看一次抓取在代码里怎么走", self._open_guide),
            Command("打开配置文件", "用系统默认程序编辑 sites.yaml", self._open_config),
            Command("打开最近失败页", "在浏览器中查看诊断条里的 URL", self._open_diagnostic_url),
            Command("清空日志", "清空运行日志缓冲区", self._clear_log),
            Command("复制日志", "把当前日志复制到剪贴板", self._copy_log),
            Command("设置", "网络、主题、动效与更新检查", self._open_settings),
            Command("采集视图", "回到任务与运行概览", lambda: self._switch_view("collect"), "Ctrl+1"),
            Command("站点视图", "查看当前站点配置表与历史", lambda: self._switch_view("site"), "Ctrl+2"),
            Command("日志视图", "全屏查看运行日志", lambda: self._switch_view("log"), "Ctrl+3"),
            Command("结果视图", "实时结果表格，上方带日志与可拖动分隔条", lambda: self._switch_view("result"), "Ctrl+4"),
            Command("流水线视图", "查看数据处理步骤，编辑站点规则", lambda: self._switch_view("flow"), "Ctrl+5"),
        ]
        self._palette = CommandPalette(
            self.root, commands, on_close=self._on_palette_closed
        )

    def _on_palette_closed(self) -> None:
        self._palette = None

    # ------------------------------------------------------------------
    # 图标
    # ------------------------------------------------------------------

    def _asset_path(self, name: str) -> Optional[Path]:
        return asset_path(self.base_dir, self.bundled_dir, name)

    def _set_window_icon(self) -> None:
        path = self._asset_path("theme/app.png") or self._asset_path("app.png")
        if path is None:
            return
        try:
            self._window_icon = tk.PhotoImage(file=str(path))
            self.root.iconphoto(True, self._window_icon)
        except tk.TclError:
            self._window_icon = None

    def _clear_log(self) -> None:
        self._log_records.clear()
        self._log_counts = dict.fromkeys(self._log_counts, 0)
        self._sync_log_badges()
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def _copy_log(self) -> None:
        text = self.log.get("1.0", "end-1c")
        if not text.strip():
            self._toast("日志为空 · 没有可复制内容", WARN)
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self._set_status("日志已复制", OK)
        self._toast("日志已复制到剪贴板", OK)

    def _toggle_follow(self) -> None:
        self._log_follow = not self._log_follow
        self._follow_btn.configure(text="跟随中" if self._log_follow else "已暂停")
        if self._log_follow:
            self.log.see("end")

    def _schedule_log_rebuild(self) -> None:
        if self._log_search_job is not None:
            try:
                self.root.after_cancel(self._log_search_job)
            except tk.TclError:
                pass
        self._log_search_job = self.root.after(140, self._rebuild_log)

    def _log_matches(self, level: str, text: str) -> bool:
        wanted = {
            "全部": "",
            "信息": "INFO",
            "警告": "WARNING",
            "错误": "ERROR",
        }.get(self._log_level_var.get(), "")
        if wanted and level != wanted:
            return False
        query = self._log_search_var.get().strip().casefold()
        return not query or query in text.casefold()

    def _insert_log_record(self, level: str, text: str) -> None:
        tag = {"INFO": "info", "WARNING": "warn", "ERROR": "error"}.get(level, "")
        if tag:
            head, rest = text.split(" ", 1) if " " in text else (text, "")
            self.log.insert("end", head, tag)
            self.log.insert("end", (" " + rest if rest else "") + "\n")
        else:
            self.log.insert("end", text + "\n")

    def _rebuild_log(self) -> None:
        self._sync_log_badges()
        self._log_search_job = None
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        for level, text in self._log_records:
            if self._log_matches(level, text):
                self._insert_log_record(level, text)
        self.log.configure(state="disabled")
        if self._log_follow:
            self.log.see("end")

    def _export_log(self) -> None:
        rows = [
            text
            for level, text in self._log_records
            if self._log_matches(level, text)
        ]
        if not rows:
            self._toast("当前筛选结果为空 · 没有可导出的日志", WARN)
            return
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="导出日志",
            defaultextension=".log",
            initialfile="crawler-log.log",
            filetypes=[("日志文件", "*.log"), ("文本文件", "*.txt"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            Path(path).write_text("\n".join(rows) + "\n", encoding="utf-8")
        except OSError as exc:
            messagebox.showerror("导出失败", str(exc))
            return
        self._set_status(f"日志已导出 · {len(rows)} 行", OK)
        self._toast(f"日志已导出 · {len(rows)} 行", OK)

    # ------------------------------------------------------------------
    # 配置 / 站点
    # ------------------------------------------------------------------

    def _reload_sites(self, select: Optional[str]) -> None:
        keys = list(self.config.sites)
        self.site_keys = keys
        self.site_combo["values"] = [
            f"{key} — {self.config.sites[key].name}" for key in keys
        ]
        if not keys:
            self.site_var.set("")
            self._overview_site = None
            self._set_quality_review(None)
            self._hide_diagnostics()
            self._reset_site_metrics()
            self._refresh_monitor()
            return

        if select in keys:
            self.site_combo.current(keys.index(select))
        elif self.site_combo.current() < 0:
            self.site_combo.current(0)
        self._on_site_selected()

    def _selected_key(self) -> Optional[str]:
        index = self.site_combo.current()
        if 0 <= index < len(self.site_keys):
            return self.site_keys[index]
        return None

    def _current_site(self) -> Optional[SiteConfig]:
        key = self._selected_key()
        return self.config.sites.get(key) if key else None

    def _auto_dedupe_enabled(self) -> bool:
        """设置里没有文件时默认开启；显式关闭才不做跨次去重。"""
        return True if self.settings is None else bool(self.settings.auto_dedupe)

    def _effective_formats(self, site: SiteConfig, base: list[str]) -> list[str]:
        return with_auto_dedupe(base, site.unique_by, self._auto_dedupe_enabled())

    def _format_label(self, base: str, site: Optional[SiteConfig]) -> str:
        text = _FORMAT_LABELS.get(base, base or "—")
        if (
            site is not None
            and site.unique_by
            and self._auto_dedupe_enabled()
            and base not in ("all", "sqlite", "mysql")
        ):
            text += "+SQLite 去重"
        return text

    def _format_text(self) -> str:
        value = self.format_var.get()
        return self._format_label(value, self._current_site())

    def _update_budget(self) -> None:
        """按钮行右侧的本轮预算：参数一变就同步，开始前先看一眼。"""
        var = getattr(self, "budget_var", None)
        if var is None:
            return
        site = self._current_site()
        if self._simple_mode and site is not None:
            pages = site.max_pages
            limit = 0
            delay_text = f"{site.delay:g}s"
            concurrency_text = ""
            format_text = self._format_label("both", site)
        else:
            try:
                pages = int(self.max_pages_var.get())
            except ValueError:
                pages = 0
            try:
                limit = int(self.limit_var.get())
            except ValueError:
                limit = 0
            try:
                delay = float(self.delay_var.get())
                delay_text = f"{delay:g}s"
            except ValueError:
                delay_text = "间隔待填"
            try:
                concurrency = int(self.concurrency_var.get())
            except ValueError:
                concurrency = 1
            concurrency_text = f" · 并发 {concurrency}" if concurrency > 1 else ""
            format_text = self._format_text()
        if site is not None and site.sitemap is not None:
            pages = site.page_limit
        pages_text = f"{pages} 页" if pages > 0 else "页数待填"
        limit_text = "不限条" if limit <= 0 else f"{limit} 条"
        var.set(
            f"预算 {pages_text} · {limit_text} · {delay_text}{concurrency_text} · {format_text}"
        )

    def _phase_notes(
        self, mode: str, info: Optional[dict] = None
    ) -> list[str]:
        """阶段轨的第三行：空闲讲配置，运行讲进度，结束讲结果。"""
        site = self._current_site()
        if self._simple_mode and site is not None:
            cap = site.max_pages
            format_text = self._format_label("both", site)
        else:
            try:
                cap = int(self.max_pages_var.get())
            except ValueError:
                cap = 0
            format_text = self._format_text()
        if site is not None and site.sitemap is not None:
            cap = site.page_limit
        notes = [
            f"{len(site.field_names)} 字段" if site else "未选择",
            f"上限 {cap} 页" if cap > 0 else "页数待填",
            "详情 开" if site and site.detail else "详情 关",
            format_text,
            "待开始",
        ]
        data = info or {}
        if mode in ("running", "stopped"):
            pages = int(data.get("pages", 0) or 0)
            notes[1] = f"第 {pages}/{cap} 页" if cap > 0 else f"已走 {pages} 页"
            notes[4] = "计时中" if mode == "running" else "已停止"
        elif mode == "done":
            pages = int(data.get("pages", 0) or 0)
            notes[1] = f"{pages} 页"
            notes[4] = f"{data.get('errors', 0)} 失败" if data.get("errors") else "已完成"
        elif mode == "error":
            notes[4] = "有失败页"
        return notes

    def _rebuild_vars(self, site: SiteConfig) -> None:
        """按当前站点的 variables 重建输入行；没有变量时整行隐藏。"""
        frame = getattr(self, "_vars_frame", None)
        if frame is None:
            return
        # 切走之前把用户填过的值记到内存里，切回来时恢复
        previous = getattr(self, "_vars_site", None)
        if previous and self._var_vars:
            self._var_memory[previous] = {
                name: var.get() for name, var in self._var_vars.items()
            }

        for child in frame.winfo_children():
            child.destroy()
        self._var_vars.clear()

        variables = getattr(site, "variables", {}) or {}
        remembered = self._var_memory.get(site.key, {})
        for name, default in variables.items():
            row = tk.Frame(frame, bg=CARD)
            row.pack(fill="x", pady=(0, 4))
            tk.Label(
                row, text=f"变量 {name}", font=FONT_SMALL, fg=MUTED, bg=CARD
            ).pack(side="left")
            var = tk.StringVar(value=str(remembered.get(name, default)))
            self._var_vars[name] = var
            ttk.Entry(row, textvariable=var, font=FONT).pack(
                side="left", fill="x", expand=True, padx=(8, 8)
            )
            tk.Label(
                row, text=f"替换网址里的 {{{name}}}", font=FONT_CODE,
                fg=FAINT, bg=CARD,
            ).pack(side="left")

        self._vars_site = site.key
        if variables:
            if not frame.winfo_manager():
                frame.pack(fill="x", pady=(0, 4), before=self._hint_row)
        else:
            frame.pack_forget()

    def _variable_values(self) -> dict[str, str]:
        """读取当前界面上的变量输入；空值交给 Spider 用配置默认值。"""
        return {
            name: var.get().strip()
            for name, var in getattr(self, "_var_vars", {}).items()
            if var.get().strip()
        }

    def _login_state_for(self, site: SiteConfig) -> Optional[str]:
        """登录态：站点配置 > 主账号/备用账号 > data/<站点>.storage.json。"""
        if site.storage_state:
            return str(site.storage_state)
        names = resolve_account_names(self.base_dir, site.key)
        for name in names:
            if name == "默认":
                legacy = login_state_path(self.base_dir, site.key)
                if legacy.is_file():
                    return str(legacy)
                continue
            candidate = state_path(self.base_dir, site.key, name)
            if candidate.is_file():
                summary = state_summary(candidate)
                if not summary.get("error"):
                    return str(candidate)
        path = login_state_path(self.base_dir, site.key)
        return str(path) if path.is_file() else None

    def _task_extras(self, site_key: str) -> dict:
        """给定时任务附加当前站点的变量与登录态，避免计划任务丢参数。"""
        site = self.config.sites.get(site_key)
        if site is None:
            return {}
        variables = dict(site.variables or {})
        variables.update(self._var_memory.get(site_key, {}))
        if site_key == self._selected_key():
            variables.update(self._variable_values())
        extras: dict = {}
        if variables:
            extras["variables"] = variables
        state = self._login_state_for(site)
        if state:
            extras["storage_state"] = state
        return extras

    def _browser_login(self) -> None:
        """打开可见浏览器，让用户手动登录 / 过验证码，再保存 Cookie。"""
        if self.worker is not None and self.worker.is_alive():
            messagebox.showinfo("提示", "抓取进行中，请先停止再登录。")
            return
        if self._check_running:
            messagebox.showinfo("提示", "选择器检查进行中，请稍后再登录。")
            return
        if self._login_thread is not None and self._login_thread.is_alive():
            messagebox.showinfo("提示", "登录窗口已经打开了，请先完成或关闭它。")
            return
        site = self._current_site()
        if site is None:
            messagebox.showwarning("没有站点", "请先选择一个站点。")
            return

        self._login_event.clear()
        self._login_thread = threading.Thread(
            target=self._login_worker, args=(site,), daemon=True
        )
        self._login_thread.start()
        self._append("=" * 64)
        self._append(f"打开浏览器登录：{site.key}")
        self._set_status("等待浏览器登录…", ACCENT)
        self._toast("在浏览器里完成登录，完成后点「确定」", WARN, duration=4000)

    def _login_worker(self, site: SiteConfig) -> None:
        path = login_state_path(self.base_dir, site.key)
        try:
            result = login_site(
                site,
                path,
                wait_for_user=self._wait_for_login,
                logger=logger,
            )
        except Exception as exc:  # noqa: BLE001 - 浏览器异常要反馈到界面
            logger.exception("浏览器登录失败")
            self.ui_queue.put(("login_error", str(exc)))
            return
        self.ui_queue.put(("login_done", result["path"], result["cookies"]))

    def _wait_for_login(self) -> None:
        self.ui_queue.put(("login_ready",))
        self._login_event.wait(timeout=600)

    def _on_site_selected(self) -> None:
        site = self._current_site()
        if site is None:
            return
        if self._quality_review and self._quality_review.site != site:
            self._set_quality_review(None)
            self._hide_diagnostics()
        if site.key != getattr(self, "_overview_site", None):
            self._overview_site = site.key
            self._hide_diagnostics()
            self._reset_site_metrics()
            self._refresh_monitor()
        # 切站点时把参数重置为配置里的默认值，避免沿用上一个站点的设置
        self.pages_spin.configure(state="disabled" if site.sitemap is not None else "normal")
        self.max_pages_var.set(str(site.page_limit))
        self.delay_var.set(f"{site.delay:g}")
        self.site_url_var.set(site.sitemap.url if site.sitemap is not None else site.entry_url)
        if site.needs_keyword:
            # 需要关键词的站点（搜索类）：显示输入框，并提示占位符会被替换
            if not self._keyword_row.winfo_manager():
                self._keyword_row.pack(fill="x", pady=(0, 4), before=self._hint_row)
            self.keyword_entry.configure(state="normal")
        else:
            self._keyword_row.pack_forget()
        self._rebuild_vars(site)
        self._refresh_login_card()
        self.site_out_var.set(site.output)
        page_limit = f"Sitemap 最多 {site.page_limit} 页" if site.sitemap is not None else f"最多 {site.page_limit} 页"
        self.site_limits_var.set(
            f"{page_limit} · 间隔 {site.delay:g}s · "
            f"抖动 {site.jitter:g}s · robots {'开' if site.respect_robots else '关'}"
        )
        self.footer_site_var.set(f"站点 {site.key}")
        self.fields_var.set(" · ".join(site.field_names) or "（未配置字段）")
        if site.unique_by:
            self.unique_var.set(", ".join(site.unique_by))
        else:
            self.unique_var.set("未配置，同一条可能重复写入")
        if site.detail:
            self.detail_var.set(f"已开启 · 从 {site.detail.url_from} 进入")
        else:
            self.detail_var.set("关闭，只抓列表字段")
        short_key = site.key if len(site.key) <= 14 else site.key[:13] + "…"
        self.hero_context_var.set(
            f"{short_key} · {len(site.field_names)} 字段 · "
            f"详情{'开' if site.detail else '关'}"
        )
        self.chip_fields_var.set(f"{len(site.field_names)} 字段")
        self.chip_unique_var.set(
            f"去重 {len(site.unique_by)} 键" if site.unique_by else "不去重"
        )
        self.chip_detail_var.set("详情 开" if site.detail else "详情 关")
        self._view_results_btn.pack_forget()
        self.preview.set_columns(site.field_names)
        self.preview.set_default_name(site.key)
        self.preview.clear(
            "还没有数据 · 点「开始抓取」"
            if self._simple_mode
            else "还没有数据 · 点「开始抓取」或用「试跑示例」"
        )
        self._refresh_site_table(site)
        self.phase_rail.reset(site=site.key, notes=self._phase_notes("idle"))
        self._reset_hero_flow()
        self._sync_pipeline_site()
        if not self._simple_mode:
            # 简单模式参数框是隐藏的，不去校验旧值，避免凭空冒出红字
            self._validate_params(quiet=True)
        self._update_budget()

    def _open_site_library(self) -> None:
        """打开资源卡片式站点库；抓取/检查期间不允许切换站点。"""
        if self.worker is not None and self.worker.is_alive():
            self._toast("抓取进行中 · 停止后再打开站点库", WARN)
            return
        if self._check_running:
            self._toast("选择器检查中 · 稍候再切换站点", WARN)
            return
        SiteLibraryDialog(
            self.root,
            list(self.config.sites.values()),
            self._selected_key(),
            self._history,
            self._use_site_from_library,
            on_open_templates=self._open_template_market,
        )

    def _open_template_market(self) -> None:
        """站点模板市场：浏览内置 / 用户模板并一键添加。"""
        from .template_market import TemplateMarketDialog

        TemplateMarketDialog(
            self.root,
            self.base_dir,
            self.config_path,
            on_added=self._on_template_added,
        )

    def _on_template_added(self, key: str) -> None:
        try:
            self.config = load_config(self.config_path)
        except ConfigError as exc:
            self._append(f"模板已写入但配置加载失败：{exc}")
            self._toast("模板已写入 · 配置加载失败，请检查 sites.yaml", ERROR)
            return
        self._reload_sites(select=key)
        self._append(f"已从模板市场添加站点：{key}")
        self._toast(f"已添加站点 {key} · 可以开始抓取了", OK)

    def _use_site_from_library(self, key: str) -> None:
        if self.worker is not None and self.worker.is_alive():
            self._toast("抓取进行中 · 无法切换站点", WARN)
            return
        if key not in self.config.sites:
            self._toast(f"站点 {key} 已不在配置里", ERROR)
            return
        self._reload_sites(select=key)
        self._append(f"从站点库切换：{key}")
        self._toast(f"已切换到 {key}", OK)

    # ------------------------------------------------------------------
    # 队列轮询（主线程）
    # ------------------------------------------------------------------

    def _drain_queue(self) -> None:
        """把这一帧收到的消息合并处理：日志、表格成批写，读数只刷最后一次。"""
        logs: list[str] = []
        preview_items: list[dict] = []
        dups = 0
        live_info = None
        progress_items = None
        page_errors: list[dict] = []
        check_ok = None
        check_error = None
        smart_llm = None
        update_note = None
        done_payload = None
        error_payload = None
        risk_info = None
        failure_count = None
        retry_payload = None
        retry_error = None
        login_ready = False
        login_done = None
        login_error = None
        login_refreshed = None
        login_refresh_error = None

        while True:
            try:
                message = self.ui_queue.get_nowait()
            except queue.Empty:
                break

            kind = message[0]
            if kind == "log":
                logs.append(message[1])
            elif kind == "progress":
                progress_items = message[1]
            elif kind == "live":
                live_info = message[1]
            elif kind == "item":
                preview_items.append(message[1])
            elif kind == "dup":
                dups += int(message[1])
            elif kind == "page_error":
                page_errors.append(message[1])
            elif kind == "risk":
                risk_info = message[1]
            elif kind == "failures":
                failure_count = int(message[1])
            elif kind == "retry_done":
                retry_payload = message[1:]
            elif kind == "retry_error":
                retry_error = message[1]
            elif kind == "login_ready":
                login_ready = True
            elif kind == "login_done":
                login_done = message[1:]
            elif kind == "login_error":
                login_error = message[1]
            elif kind == "login_refreshed":
                login_refreshed = message[1]
            elif kind == "login_refresh_error":
                login_refresh_error = message[1]
            elif kind == "check_ok":
                check_ok = message[1:]
            elif kind == "check_error":
                check_error = message[1]
            elif kind == "smart_llm":
                smart_llm = message[1:]
            elif kind == "update":
                update_note = message[1]
            elif kind == "done":
                done_payload = message[1:]
            elif kind == "error":
                error_payload = message[1]

        if logs:
            self._append_many(logs)
        if preview_items:
            self.preview.add_many(preview_items)
        if dups:
            self._set_metric("dups", self._metric_value("dups") + dups)
        if page_errors:
            self._page_errors.extend(page_errors)
            del self._page_errors[:-20]
        if risk_info is not None:
            self._append(
                "INFO    本轮风控 %d 次（刷新 Cookie %d 次）%s"
                % (
                    risk_info.get("hits", 0),
                    risk_info.get("refreshes", 0),
                    f"：{risk_info['last']}" if risk_info.get("last") else "",
                )
            )
            self._toast(
                f"触发风控 {risk_info.get('hits', 0)} 次 · 已自动刷新 Cookie",
                WARN,
                duration=2600,
            )
        if failure_count is not None:
            self._failure_count = failure_count
            self._sync_diag_retry_btn()
        if retry_payload is not None:
            result, files = retry_payload[0], retry_payload[1]
            self._failure_count = result.remaining
            self._sync_diag_retry_btn()
            self._append("-" * 64)
            self._append(
                "重跑完成：成功 %d 条｜仍失败 %d 条｜剩余待重跑 %d 条"
                % (result.ok, result.failed, result.remaining)
            )
            for path in files:
                self._append(f"已更新：{path}")
            if result.remaining == 0:
                self._hide_diagnostics()
            self._set_status(
                f"重跑完成 · 补全 {result.ok} 条",
                OK if result.remaining == 0 else WARN,
            )
            self._toast(f"失败重跑完成 · 补全 {result.ok} 条", OK, duration=2600)
        if retry_error is not None:
            self._append(f"错误：失败重跑出错：{retry_error}")
            self._set_status("失败重跑出错", ERROR)
            self._toast("失败重跑出错 · 详见日志", ERROR, duration=3200)
        if login_ready:
            messagebox.showinfo(
                "浏览器登录",
                "请在打开的浏览器窗口里完成登录 / 验证码，\n"
                "完成后回到这里点「确定」，程序会保存 Cookie。",
            )
            self._append("登录操作结束，正在导出 Cookie…")
            self._login_event.set()
        if login_done is not None:
            path, count = login_done[0], int(login_done[1])
            self._append(f"登录态已保存：{path}（{count} 条 Cookie，已加密）")
            self._append("之后的 run / check 会自动复用；过期后重新登录。")
            self._set_status("登录态已保存", OK)
            self._toast(f"登录态已保存 · {count} 条 Cookie", OK, duration=3200)
            self._refresh_login_card()
        if login_error is not None:
            self._append(f"错误：浏览器登录失败：{login_error}")
            self._set_status("浏览器登录失败", ERROR)
            self._toast("浏览器登录失败 · 详见日志", ERROR, duration=3200)
            self._refresh_login_card()
        if login_refreshed is not None:
            self._append(f"登录态刷新完成（HTTP {login_refreshed}，已回写加密文件）")
            self._set_status("登录态已刷新", OK)
            self._toast("登录态已刷新", OK, duration=2600)
            self._refresh_login_card()
        if login_refresh_error is not None:
            self._append(f"错误：登录态刷新失败：{login_refresh_error}")
            self._set_status("登录态刷新失败", ERROR)
            self._toast("登录态刷新失败 · 详见日志", ERROR, duration=3200)
        if check_ok is not None:
            self._on_check_ok(*check_ok)
        if check_error is not None:
            self._on_check_error(check_error)
        if smart_llm is not None:
            self._on_smart_llm(*smart_llm)
        if update_note is not None:
            self._append(f"INFO    {update_note}")
            if self.worker is None or not self.worker.is_alive():
                self._set_status("发现新版本", WARN)

        # 只应用最后一份运行快照；结束 / 失败时交给对应处理，避免状态被覆盖
        snapshot_applied = False
        if done_payload is None and error_payload is None:
            if live_info is not None:
                self._apply_live_snapshot(live_info)
                snapshot_applied = True
            elif progress_items is not None:
                self._apply_progress_snapshot(progress_items)
                snapshot_applied = True
        # 只来了条目 / 去重消息的帧：派生指标仍要刷一次
        if (preview_items or dups) and not snapshot_applied:
            if done_payload is None and error_payload is None:
                self._update_derived()

        if done_payload is not None:
            self._on_done(*done_payload)
        elif error_payload is not None:
            self._on_error(error_payload)

        try:
            self.root.after(60, self._drain_queue)
        except tk.TclError:  # 窗口已经销毁，别再排下一轮
            pass

    def _apply_progress_snapshot(self, items: int) -> None:
        """进度快照：只读当前值，不关心这一帧里跳过了多少中间状态。"""
        self._set_metric("items", items)
        elapsed = max(0.0, time.monotonic() - self._crawl_started_at)
        self._set_metric("elapsed", f"{elapsed:.1f}")
        self.phase_rail.set_state(
            stage=self._current_stage,
            counts={"items": items, "elapsed": elapsed},
            notes=self._phase_notes(
                "running", {"pages": self._metric_value("pages")}
            ),
        )
        self._set_status(f"运行中 · {items} 条", ACCENT)
        self._update_progress_bar()
        self._update_derived()

    def _apply_live_snapshot(self, info: dict) -> None:
        """页面 / 阶段快照：一帧内多条时只刷最后一次，避免重复重绘。"""
        previous_pages = self._metric_value("pages")
        for key in ("pages", "items", "dups", "errors", "details"):
            self._set_metric(key, info[key])
        elapsed = max(0.0, time.monotonic() - self._crawl_started_at)
        self._set_metric("elapsed", f"{elapsed:.1f}")
        if info["pages"] > previous_pages:
            now = time.monotonic()
            self.page_spark.push(max(0.0, now - self._last_page_at))
            self._last_page_at = now
        eta = self._estimate_remaining(info["pages"], elapsed)
        eta_text = f" · 约剩 {eta:.0f}s" if eta is not None and eta >= 1 else ""
        phase = "列表页" if info["phase"] == "list" else "详情页"
        self.activity_var.set(f"{phase} · {_clip_url(info['url'])}{eta_text}")
        self._current_stage = 1 if info["phase"] == "list" else 2
        self._set_hero_flow(self._current_stage, "running")
        self.phase_rail.set_state(
            stage=self._current_stage,
            state="running",
            counts={
                "pages": info["pages"],
                "details": info["details"],
                "items": info["items"],
                "elapsed": elapsed,
            },
            notes=self._phase_notes("running", info),
        )
        self.run_state_var.set("运行中")
        self._run_state_label.configure(fg=ACCENT)
        meta = f"{info['pages']} 页 · {info['items']} 条 · {elapsed:.1f}s"
        if info["errors"]:
            meta += f" · 失败 {info['errors']}"
        self.run_meta_var.set(meta)
        self.run_url_var.set(_clip_url(info["url"], 72))
        self._set_status(
            f"运行中 · {info['items']} 条 / {info['pages']} 页",
            ACCENT,
        )
        self._update_progress_bar()
        self._update_derived()

    def _on_done(
        self,
        stats,
        paths: list[str],
        out_base: Path,
        db_total: Optional[int] = None,
        db_target: Optional[str] = None,
        diagnosis: Optional[CrawlDiagnosis] = None,
        review: Optional[QualityReview] = None,
    ) -> None:
        self._set_running(False)
        if review is not None and review.site.key == self._selected_key():
            self._set_quality_review(review)
        stopped = self.stop_event.is_set()
        title = "已停止" if stopped else "完成"
        check_selectors = diagnosis is not None and diagnosis.check_selectors
        attention = stopped or stats.errors or check_selectors

        status = f"{title}：{stats.items} 条"
        if stats.errors:
            status += f" · 失败 {stats.errors}"
        if check_selectors:
            status += " · 检查选择器"
        self._set_status(status, WARN if attention else OK)
        self.hero_context_var.set(
            f"{stats.pages} 页 · 重复 {stats.duplicates} · "
            f"失败 {stats.errors} · {stats.elapsed:.1f}s"
        )
        if stats.errors and not stopped:
            self._stats_edge.configure(bg=ERROR)
        elif stopped:
            self._stats_edge.configure(bg=WARN)
        else:
            self._stats_edge.configure(bg=OK)
        self._append("-" * 64)
        self._append(
            f"{title}：写入 {stats.items} 条｜列表页 {stats.pages}｜"
            f"重复跳过 {stats.duplicates}｜详情页 {stats.detail_pages}｜"
            f"失败 {stats.errors}｜用时 {stats.elapsed:.1f}s"
        )
        if diagnosis is not None:
            self._append(f"采集诊断：{diagnosis.title} · {diagnosis.detail}")
        if db_target:
            self._append(f"输出：MySQL {db_target}")
        for path in paths:
            self._append(f"输出：{path}")
        if db_total is not None:
            label = "MySQL" if db_target else "SQLite"
            self._append(f"{label} 库内累计：{db_total} 条（跨次去重后）")
        if stats.errors:
            self._append(
                "提示：存在失败请求，通常是个别详情页超时或被限流，可调大间隔后重跑。"
            )
        if getattr(stats, "aborted", False):
            self._append(
                "ERROR   熔断：" + str(getattr(stats, "abort_reason", "") or "")
            )
            self._toast(
                "连续失败已熔断 · 检查站点或调大 max_consecutive_errors",
                WARN,
                duration=3400,
            )
        downloads = int(getattr(stats, "downloads", 0) or 0)
        download_errors = int(getattr(stats, "download_errors", 0) or 0)
        if downloads or download_errors:
            size = int(getattr(stats, "download_bytes", 0) or 0)
            note = f"附件下载：{downloads} 个"
            if size:
                note += f"（{size / (1024 * 1024):.2f} MB）"
            if download_errors:
                note += f"｜失败 {download_errors}"
            self._append(note)
        if self.preview.rows == 0:
            self.preview.clear(
                "本轮没有写入数据 · 看日志"
                + ("" if self._simple_mode else "或点「检查选择器」找原因")
            )

        self.last_output_dir = out_base.parent
        self._set_metric("items", stats.items)
        self._set_metric("pages", stats.pages)
        self._set_metric("dups", stats.duplicates)
        self._set_metric("errors", stats.errors)
        self._set_metric("details", stats.detail_pages)
        self._set_metric("elapsed", f"{stats.elapsed:.1f}")
        self.phase_rail.set_state(
            stage=4,
            state="stopped" if stopped or stats.errors else "done",
            counts={
                "pages": stats.pages,
                "details": stats.detail_pages,
                "items": stats.items,
                "elapsed": stats.elapsed,
            },
            notes=self._phase_notes(
                "stopped" if stopped else ("done" if not stats.errors else "error"),
                {"pages": stats.pages, "errors": stats.errors},
            ),
        )
        self._set_hero_flow(
            3, "stopped" if stopped or stats.errors else "done"
        )
        if stats.errors:
            self._show_diagnostics()
        elif check_selectors:
            self._show_selector_diagnosis(diagnosis)
        self.activity_var.set(
            ("已停止" if stopped else "已完成")
            + f" · {stats.items} 条 · {stats.elapsed:.1f}s"
        )
        if db_target:
            self.output_var.set(shorten_path(db_target, 38))
            self.footer_output_var.set("输出 MySQL")
        else:
            self.output_var.set(shorten_path(str(out_base.parent), 38))
            if paths:
                self.footer_output_var.set(f"输出 {Path(paths[0]).name}")
            else:
                self.footer_output_var.set("输出 无")
        self.open_dir_link.configure(state="normal")
        if not stopped:
            try:
                if self.progress.cget("mode") == "determinate":
                    self.progress.configure(value=100)
            except tk.TclError:
                pass
        if db_total is None:
            self.db_total_var.set("未启用")
        else:
            self.db_total_var.set(f"{db_total} 条")
        size = sum(Path(path).stat().st_size for path in paths if Path(path).is_file())
        self.output_size_var.set(self._format_size(size))
        self._update_derived(final=True)
        self.header.set_telemetry(
            False, False, self._metric_value("pages"), self._metric_value("items")
        )
        self._record_history(stats, out_base, stopped=stopped)
        if stats.items:
            self._view_results_btn.pack(side="left", after=self.start_btn, padx=(12, 0))
        self._refresh_monitor()
        self._save_settings()
        toast = f"{title} · 写入 {stats.items} 条 · {stats.elapsed:.1f}s"
        if stats.errors:
            toast += f" · 失败 {stats.errors}"
        if check_selectors:
            toast = f"{diagnosis.title} · 可检查选择器"
        self._toast(
            toast,
            WARN if attention else OK,
            duration=2600,
        )

        if self._queue_keys and not stopped:
            self._append(f"队列继续：剩余 {len(self._queue_keys)} 个站点。")
            self.root.after(900, self._start_next_queue)
        elif self._queue_active and not self._queue_keys:
            self._queue_active = False
            self._append("批量队列已全部完成。")
            self._set_status("队列完成", OK)
            self._toast("批量队列已全部完成", OK)

    def _on_error(self, message: str) -> None:
        self._set_running(False)
        self._stats_edge.configure(bg=ERROR)
        self._set_status("运行失败", ERROR)
        self._set_metric("errors", "!")
        self.output_var.set("生成失败，详见日志")
        self.preview.clear("运行失败 · 详见日志")
        self.activity_var.set("出错，详见日志")
        self._append(f"错误：{message}")
        self.header.set_telemetry(
            False, True, self._metric_value("pages"), self._metric_value("items")
        )
        if self._queue_keys or self._queue_active:
            self._append(f"队列中止：剩余 {len(self._queue_keys)} 个站点未执行。")
            self._queue_keys.clear()
            self._queue_active = False
        site = self._current_site()
        url = site.entry_url if site is not None else ""
        self._page_errors.insert(
            0, {"stage": "run", "url": url, "reason": message}
        )
        del self._page_errors[20:]
        self.phase_rail.set_state(
            state="error",
            error_stage=self._current_stage,
            counts={
                "items": self._metric_value("items"),
                "pages": self._metric_value("pages"),
                "elapsed": _to_float(self.metric_vars["elapsed"].get(), 0.0),
            },
            notes=self._phase_notes(
                "error", {"pages": self._metric_value("pages")}
            ),
        )
        self._set_hero_flow(self._current_stage, "error")
        self._show_diagnostics()
        self._toast("运行失败 · 诊断条已展开", ERROR, duration=3200)

    def _show_diagnostics(self) -> None:
        """展开最近一处失败：阶段、URL、原因，动作放在条内而不是模态框。"""
        bar = getattr(self, "_diag_bar", None)
        if bar is None:
            return
        if not self._page_errors:
            self._hide_diagnostics()
            return
        self._diag_selector_check = False
        self._diag_open_btn.configure(text="打开失败页")
        first = self._page_errors[0]
        stage = {"list": "列表页", "detail": "详情页", "run": "运行"}.get(
            str(first.get("stage", "")), "页面"
        )
        count = len(self._page_errors)
        title = f"诊断 · {stage}失败"
        if count > 1:
            title += f" · 共 {count} 处"
        url = str(first.get("url") or "")
        reason = str(first.get("reason") or "")
        if len(reason) > 48:
            reason = reason[:47] + "…"
        self._diag_title_var.set(title)
        self._diag_url = url
        detail = (_clip_url(url, 64) if url else "（没有可打开的 URL）") + " · " + reason
        self._diag_detail_var.set(detail)
        self._diag_open_btn.configure(state="normal" if url else "disabled")
        self._sync_diag_retry_btn()
        bar.place(x=0, y=0, relwidth=1.0, height=64)
        bar.lift()
        self._show_overview_alert()

    def _show_selector_diagnosis(self, diagnosis: CrawlDiagnosis) -> None:
        bar = getattr(self, "_diag_bar", None)
        if bar is None:
            return
        site = self._current_site()
        if site is None or site.key != self._retry_ctx.get("site"):
            return
        self._diag_selector_check = True
        self._diag_url = ""
        self._diag_title_var.set(diagnosis.title)
        self._diag_detail_var.set(diagnosis.detail)
        self._diag_open_btn.configure(text="检查选择器", state="normal")
        self._sync_diag_retry_btn()
        bar.place(x=0, y=0, relwidth=1.0, height=64)
        bar.lift()
        self._show_overview_alert()

    def _sync_diag_retry_btn(self) -> None:
        """诊断条上的「重跑失败项」按待重跑条数显示与启停。"""
        button = getattr(self, "_diag_retry_btn", None)
        if button is None:
            return
        count = int(getattr(self, "_failure_count", 0) or 0)
        selector_check = getattr(self, "_diag_selector_check", False)
        button.configure(
            text=f"重跑失败项（{count}）" if count else "重跑失败项",
            state="normal" if count and not selector_check else "disabled",
        )

    def _hide_diagnostics(self) -> None:
        self._overview_alert.grid_remove()
        bar = getattr(self, "_diag_bar", None)
        if bar is not None:
            try:
                bar.place_forget()
            except tk.TclError:
                pass
        self._diag_url = ""
        self._diag_selector_check = False

    def _open_diagnostic_url(self) -> None:
        if getattr(self, "_diag_selector_check", False):
            site = self._current_site()
            if site is not None and site.key == self._retry_ctx.get("site"):
                self._validate_selectors()
            return
        if not self._diag_url:
            self._toast("这条失败没有可打开的 URL", WARN)
            return
        try:
            webbrowser.open(self._diag_url)
        except Exception as exc:  # noqa: BLE001 - 打不开浏览器只提示，不影响抓取
            self._toast(f"无法打开：{exc}", ERROR)
            return
        self._toast("已在浏览器打开失败页", MUTED)

    def _rerun_from_diagnostics(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            self._toast("抓取仍在进行 · 先停止再重跑", WARN)
            return
        self._hide_diagnostics()
        self._start()

    def _set_running(self, running: bool) -> None:
        if running:
            self._set_quality_review(None)
            self._hide_diagnostics()
            self._show_quick_card(False)
            self._schedule_btn.pack_forget()
            self._view_results_btn.pack_forget()
            self._history_tools.pack_forget()
            self._set_metric_details(True)
            self.stop_btn.pack(side="left")
            self.pause_btn.pack(side="left", padx=(10, 0))
            self.start_btn.configure(state="disabled", bg=ACTION_DISABLED)
            self.stop_btn.configure(state="normal")
            self.pause_btn.configure(state="normal", text="暂停")
            self.site_combo.configure(state="disabled")
            self.reload_btn.configure(state="disabled")
            self._mode_btn.configure(state="disabled")
            self._stats_edge.configure(bg=ACCENT)
            self._pipe_start_btn.configure(state="disabled", bg=ACTION_DISABLED)
            self._pipe_stop_btn.configure(state="normal")
            self._show_stats_body()
            self.status_pulse.start()
            # 参数区收起，换成一到两行的运行状态；空间让给日志和结果
            self._task_form.pack_forget()
            self._task_links.pack_forget()
            self.start_btn.pack_forget()
            self._demo_btn.pack_forget()
            self._batch_btn.pack_forget()
            self._run_band.pack(fill="x", before=self._task_actions)
            self.progress.pack(side="right")
            if self._max_pages_run > 1 or self._limit_run > 0:
                self.progress.configure(mode="determinate", maximum=100, value=0)
            else:
                self.progress.configure(mode="indeterminate")
                self.progress.start(12)
            self.header.set_telemetry(True, False, 0, 0)
        else:
            self.start_btn.configure(state="normal", bg=ACTION)
            self.stop_btn.configure(state="disabled")
            self.pause_btn.configure(state="disabled", text="暂停")
            self.site_combo.configure(state="readonly")
            self.reload_btn.configure(state="normal")
            self._mode_btn.configure(state="normal")
            self._stats_edge.configure(bg=BORDER_STRONG)
            self._pipe_start_btn.configure(state="normal", bg=ACTION)
            self._pipe_stop_btn.configure(state="disabled")
            self.status_pulse.stop()
            self._run_band.pack_forget()
            self._task_form.pack(fill="x", before=self._task_actions)
            self.stop_btn.pack_forget()
            self.pause_btn.pack_forget()
            self.start_btn.pack(side="left")
            # 按当前模式恢复可见控件：简单模式不重新显示高级入口
            self._apply_ui_mode()
            try:
                self.progress.stop()
            except tk.TclError:
                pass
            self.progress.pack_forget()

    def _set_status(self, text: str, color: str) -> None:
        """状态切换时底色和圆点颜色平滑过渡，而不是硬切。"""
        self.status_var.set(text)
        background, dot = _STATUS_COLORS.get(color, (IDLE_BG, IDLE))
        if self._status_tween is not None:
            self._status_tween.cancel()
            self._status_tween = None
        start_bg, start_dot = self._status_bg, self._status_dot
        self._status_bg, self._status_dot = background, dot

        def apply(bg_color: str, dot_color: str) -> None:
            for widget in (
                self.status_box,
                self.status_pill,
                self.status_dot,
                self.status_label,
                self.hero_context_label,
            ):
                try:
                    widget.configure(bg=bg_color)
                except tk.TclError:
                    return
            try:
                self.status_dot.configure(fg=dot_color)
            except tk.TclError:
                pass

        if REDUCED_MOTION:
            apply(background, dot)
        else:
            def frame(t: float) -> None:
                apply(
                    lerp_color(start_bg, background, t),
                    lerp_color(start_dot, dot, t),
                )

            self._status_tween = Tween(self.root, DUR["icon"], frame)
            self._status_tween.start()

        # 静止时保持常亮；运行中由 PulseDot 在两种亮度之间呼吸
        self.status_pulse.set_color(dot, lerp_color(dot, background, 0.62))

    # ------------------------------------------------------------------
    # 杂项操作
    # ------------------------------------------------------------------

    def _append(self, text: str) -> None:
        self._append_many([text])

    def _append_many(self, texts: list[str]) -> None:
        """批量写日志：一次开关文本控件、一次滚到底，高速抓取时不再逐行重绘。"""
        matched: list[tuple[str, str]] = []
        for text in texts:
            level = ""
            if text.startswith("ERROR"):
                level = "ERROR"
            elif text.startswith("WARNING"):
                level = "WARNING"
            elif text.startswith("INFO"):
                level = "INFO"
            if len(self._log_records) == self._log_records.maxlen:
                self._log_counts[self._log_records[0][0]] -= 1
            self._log_counts[level] += 1
            self._log_records.append((level, text))
            if self._log_matches(level, text):
                matched.append((level, text))
        self._sync_log_badges()
        if not matched:
            return

        self.log.configure(state="normal")
        for level, text in matched:
            self._insert_log_record(level, text)
        if self._log_follow:
            self.log.see("end")
        self.log.configure(state="disabled")

    def _open_config(self) -> None:
        if self.config_path.exists():
            open_path(self.config_path)
        else:
            messagebox.showerror("找不到配置", str(self.config_path))

    def _reload_config(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            messagebox.showinfo("提示", "抓取进行中，请先停止或等待完成。")
            return
        try:
            config = load_config(self.config_path)
        except (ConfigError, OSError) as exc:
            messagebox.showerror("配置错误", str(exc))
            return

        self.config = config
        self._reload_sites(select=self._selected_key())
        self._append(f"已重新加载配置：{self.config_path}")
        self._toast("配置已重新加载", OK)

    def _open_output(self) -> None:
        if self.last_output_dir is None:
            messagebox.showinfo("提示", "还没有输出目录，先跑一次抓取吧。")
            return
        if not self.last_output_dir.exists():
            messagebox.showinfo("提示", f"目录不存在：{self.last_output_dir}")
            return
        open_path(self.last_output_dir)

    def _on_close(self) -> None:
        self._check_token += 1
        self._check_running = False
        self._queue_keys.clear()
        self._queue_active = False
        if self.worker is not None and self.worker.is_alive():
            if not messagebox.askyesno(
                "确认退出",
                "抓取仍在进行。确定退出吗？\n已抓到的数据已逐条写入磁盘。",
            ):
                return
            self.stop_event.set()
        self._save_settings()
        stop_local_server()
        self.root.destroy()


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------


def _close_splash() -> None:
    """PyInstaller 单文件启动画面：主窗口就绪后关掉。

    构建时如果没带启动图（CI 上没有主题素材会跳过 ``--splash``），
    ``pyi_splash`` 在 import 阶段会往 stderr 打报错；先看环境变量再导入。
    """
    if not os.environ.get("_PYI_SPLASH_IPC"):
        return
    try:
        import pyi_splash  # type: ignore

        pyi_splash.close()
    except Exception:  # noqa: BLE001 - 源码运行时没有这个模块
        pass


def _enable_dpi_awareness() -> None:
    """让高分屏下的字体不发虚（Windows 10+），同时把计时器精度提到 1ms。

    动效按 120fps 排帧；Windows 默认 15.6ms 的计时粒度会把 after(8)
    拉成 ~64fps，所以这里一并申请高精度计时器（进程退出自动释放）。
    """
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001 - 老系统没有这个 API，忽略即可
            pass
        try:
            import ctypes

            ctypes.windll.winmm.timeBeginPeriod(1)
        except Exception:  # noqa: BLE001 - 计时器精度申请失败时退回系统默认
            pass


def main(
    base_dir: Optional[Path] = None,
    bundled_dir: Optional[Path] = None,
    smoke: bool = False,
) -> int:
    """启动 GUI。smoke=True 时自检后自动退出，用于验证打包结果。"""
    base = Path(base_dir) if base_dir is not None else app_base_dir()
    bundled = Path(bundled_dir) if bundled_dir is not None else bundled_root()

    try:
        config_path = resolve_config(base, bundled)
        config = load_config(config_path)
    except (FileNotFoundError, ConfigError) as exc:
        # 启动阶段就失败时给一个对话框，避免双击后"什么都没发生"
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("启动失败", str(exc))
        root.destroy()
        return 2

    _enable_dpi_awareness()
    root = tk.Tk()
    root.withdraw()
    style_window(root)
    try:
        root.attributes("-alpha", 0.0)
    except tk.TclError:
        pass
    app = CrawlerApp(  # noqa: F841 - 保持引用，防止被回收
        root,
        base,
        config_path,
        config,
        bundled_dir=bundled,
        settings=load_settings(settings_path(base)),
    )

    if smoke:
        _close_splash()
        root.withdraw()
        root.after(500, root.destroy)
    elif REDUCED_MOTION or not effects.enabled("simple"):
        _close_splash()
        try:
            root.attributes("-alpha", 1.0)
        except tk.TclError:
            pass
        root.deiconify()
    else:
        startup = None
        try:
            startup = StartupScreen(root, base, bundled)
            startup.show()
            _close_splash()
        except Exception:  # noqa: BLE001 - 启动动画失败不能挡住主窗口
            _close_splash()
            try:
                root.attributes("-alpha", 1.0)
            except tk.TclError:
                pass
            root.deiconify()
            if startup is not None:
                startup.destroy()

    root.mainloop()
    app.shutdown()
    return 0
