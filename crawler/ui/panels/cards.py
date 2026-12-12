"""卡片构建：任务卡 / 日志 / 结果预览 / 站点配置 / 历史。

从 `app.py` 拆出的 mixin，只组合进 `CrawlerApp`，不属于公开接口。
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Optional

from ..fx import SegmentedBar
from ..preview import ResultPreview
from ..theme import (
    ACCENT,
    BG,
    BORDER,
    BORDER_STRONG,
    CARD,
    CARD_2,
    CARD_X,
    CARD_Y,
    DIVIDER,
    ERROR,
    ERROR_BG,
    FAINT,
    FONT,
    FONT_BOLD,
    FONT_CODE,
    FONT_MONO,
    FONT_SECTION,
    FONT_SMALL,
    GAP,
    INPUT_BG,
    LIGHT_BG,
    LIGHT_INK,
    LIGHT_LINE,
    LIGHT_MUTED,
    LOG_BG,
    LOG_FG,
    LOG_INFO,
    MUTED,
    PAPER_HOVER,
    PAPER_PRESS,
    PREVIEW_SELECT,
    TEXT,
    WARN,
)
from ..widgets import (
    Choice,
    PhaseRail,
    bind_row_feedback,
    card,
    ghost_button,
    hairline,
    ink_button,
    link_button,
    paper_panel,
    paper_scrollbar,
    primary_button,
    scrollbar,
    secondary_button,
    section_label,
    soft_button,
)


class CardsMixin:
    """主界面各个卡片的装配代码。"""

    # 卡片：任务 / 日志 / 预览 / 站点详情
    # ------------------------------------------------------------------

    def _build_task_card(self, parent: tk.Frame) -> None:
        self._task_card = tk.Frame(parent, bg=BG)
        self._task_card.grid(row=0, column=0, sticky="ew", pady=(0, GAP))
        self._task_card.columnconfigure(0, weight=1)
        self._source_card = frame = card(self._task_card)
        frame.grid(row=0, column=0, sticky="nsew")
        self._build_quick_card()

        self.chip_fields_var = tk.StringVar(value="字段 —")
        self.chip_unique_var = tk.StringVar(value="去重 —")
        self.chip_detail_var = tk.StringVar(value="详情 —")

        inner = tk.Frame(frame, bg=CARD)
        inner.pack(fill="x", padx=CARD_X, pady=(12, 12))

        head = tk.Frame(inner, bg=CARD)
        head.pack(fill="x")
        section_label(head, "采集任务", "SOURCE").pack(side="left")
        # 站点摘要从右侧栏移到这里：切换站点时不用横向来回看
        self._site_chips = tk.Frame(head, bg=CARD)
        self._site_chips.pack(side="left", padx=(14, 0))
        for var in (
            self.chip_fields_var, self.chip_unique_var, self.chip_detail_var
        ):
            tk.Label(
                self._site_chips, textvariable=var,
                font=FONT_CODE, fg=MUTED, bg=CARD_2,
                padx=7, pady=2,
                highlightbackground=BORDER, highlightthickness=1,
            ).pack(side="left", padx=(0, 6))
        # 模式切换常驻：简单模式只留站点 + 关键词 + 开始
        self._mode_btn = soft_button(
            head, "详细模式", self._toggle_ui_mode
        )
        self._mode_btn.pack(side="right")
        link_button(head, "采集助手", self._open_assistant).pack(side="right", padx=(8, 12))
        # 运行中整组链接收起，任务卡只留下状态带与停止/暂停
        self._task_links = tk.Frame(head, bg=CARD)
        self._task_links.pack(side="right")
        self._task_check_btn = link_button(
            self._task_links, "检查选择器",
            lambda: self._on_check_click(self._task_check_btn),
        )
        self._task_check_btn.pack(side="right")
        link_button(self._task_links, "登录", self._browser_login).pack(
            side="right", padx=(0, 16)
        )
        link_button(self._task_links, "新建站点", self._open_wizard).pack(
            side="right", padx=(16, 0)
        )
        link_button(self._task_links, "编辑站点", self._open_editor).pack(
            side="right", padx=(16, 0)
        )

        # 参数表单：运行中折叠，结束/停止后恢复
        self._task_form = tk.Frame(inner, bg=CARD)
        self._task_form.pack(fill="x")

        self.site_var = tk.StringVar()
        self.site_url_var = tk.StringVar(value="")
        self.site_combo = ttk.Combobox(
            self._task_form, textvariable=self.site_var,
            state="readonly", font=FONT,
        )
        self.site_combo.pack(fill="x", pady=(8, 6))
        self.site_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_site_selected())

        # 关键词：只有 start_urls 里带 {keyword} 的站点才显示这一行
        self.keyword_var = tk.StringVar()
        self._keyword_row = tk.Frame(self._task_form, bg=CARD)
        tk.Label(
            self._keyword_row, text="关键词", font=FONT_SMALL, fg=MUTED, bg=CARD
        ).pack(side="left")
        self.keyword_entry = ttk.Entry(
            self._keyword_row, textvariable=self.keyword_var, font=FONT
        )
        self.keyword_entry.pack(side="left", fill="x", expand=True, padx=(8, 8))
        self.expand_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            self._keyword_row, text="AI 扩展", variable=self.expand_var
        ).pack(side="left")

        # 站点变量：如 B 站评论的 oid，按站点动态生成一行一个输入框
        self._vars_frame = tk.Frame(self._task_form, bg=CARD)
        self._var_vars: dict[str, tk.StringVar] = {}

        # 智能搜索：一句话「B站 猫」自动选站点、填关键词并开始（仅简单模式显示）
        self.smart_var = tk.StringVar()
        self._smart_row = tk.Frame(self._task_form, bg=CARD)
        # 示例仅在空白且未聚焦时显示，不写入用户输入。
        smart_field = tk.Frame(self._smart_row, bg=CARD)
        smart_field.pack(fill="x", pady=(0, 0))
        tk.Label(
            smart_field, text="智能搜索", font=FONT_SMALL, fg=TEXT, bg=CARD
        ).pack(side="left", padx=(0, 10))
        self.smart_entry = ttk.Entry(
            smart_field, textvariable=self.smart_var, font=FONT,
            style="Search.TEntry",
        )
        self.smart_entry.pack(side="left", fill="x", expand=True, ipady=2)
        soft_button(
            smart_field, "搜索并抓取", self._smart_search
        ).pack(side="right", padx=(12, 0))
        self.smart_entry.bind("<Return>", lambda _e: self._smart_search())

        hint_row = tk.Frame(self._task_form, bg=CARD)
        hint_row.pack(fill="x", pady=(6, 0))
        self._hint_row = hint_row
        example = tk.Label(
            self.smart_entry, text="例如  B站 猫", bg=INPUT_BG, fg=MUTED, font=FONT_SMALL, cursor="xterm",
        )

        def update_example(*_):
            if self.smart_var.get() or self.smart_entry.focus_get() == self.smart_entry:
                example.place_forget()
            else:
                example.place(x=10, rely=0.5, anchor="w")

        example.bind("<Button-1>", lambda _e: self.smart_entry.focus_set())
        self.smart_entry.bind("<FocusIn>", update_example, add="+")
        self.smart_entry.bind("<FocusOut>", update_example, add="+")
        self.smart_var.trace_add("write", update_example)
        update_example()
        self.site_hint = tk.Label(
            hint_row,
            textvariable=self.site_url_var,
            font=FONT_CODE,
            fg=MUTED, width=1,
            bg=CARD,
            anchor="w",
        )
        self.site_hint.pack(side="left", fill="x", expand=True)
        self._hint_links = tk.Frame(hint_row, bg=CARD)
        self._hint_links.pack(side="right")
        self.reload_btn = link_button(
            self._hint_links, "重载配置", self._reload_config
        )
        self.reload_btn.pack(side="right")
        link_button(self._hint_links, "编辑配置", self._open_config).pack(
            side="right", padx=(0, 14)
        )
        link_button(self._hint_links, "站点库", self._open_site_library).pack(
            side="right", padx=(0, 14)
        )
        link_button(self._hint_links, "JSON 示例", self._quick_json_demo).pack(
            side="right", padx=(0, 14)
        )
        link_button(self._hint_links, "网址一键抓", self._open_quick_crawl).pack(
            side="right", padx=(0, 14)
        )

        options = tk.Frame(self._task_form, bg=CARD)
        self._options_row = options
        options.pack(fill="x", pady=(6, 0))

        self.max_pages_var = tk.StringVar(value="1")
        self.limit_var = tk.StringVar(value="0")
        self.delay_var = tk.StringVar(value="1.0")
        self.concurrency_var = tk.StringVar(value="1")
        self.format_var = tk.StringVar(value="both")

        def option_cell(column: int, label: str) -> tk.Frame:
            """一行式参数：编号 + 标签 + 输入框并排，压缩任务卡高度。"""
            cell = tk.Frame(options, bg=CARD)
            cell.grid(row=0, column=column, sticky="w", padx=(0, 18))
            tk.Label(
                cell, text=f"{column + 1:02d}", font=FONT_CODE, fg=FAINT, bg=CARD
            ).pack(side="left", padx=(0, 4))
            tk.Label(
                cell, text=label, font=FONT_SMALL, fg=MUTED, bg=CARD
            ).pack(side="left", padx=(0, 6))
            return cell

        pages_box = option_cell(0, "页数")
        self.pages_spin = ttk.Spinbox(
            pages_box, from_=1, to=9999, width=5,
            textvariable=self.max_pages_var, font=FONT,
        )
        self.pages_spin.pack(side="left")

        limit_box = option_cell(1, "条数")
        self.limit_spin = ttk.Spinbox(
            limit_box, from_=0, to=9999999, width=6,
            textvariable=self.limit_var, font=FONT,
        )
        self.limit_spin.pack(side="left")
        tk.Label(
            limit_box, text="0 不限", font=FONT_CODE, fg=FAINT, bg=CARD
        ).pack(side="left", padx=(4, 0))

        delay_box = option_cell(2, "间隔")
        self.delay_spin = ttk.Spinbox(
            delay_box, from_=0, to=120, increment=0.5, width=5,
            textvariable=self.delay_var, font=FONT,
        )
        self.delay_spin.pack(side="left")
        tk.Label(
            delay_box, text="s", font=FONT_CODE, fg=FAINT, bg=CARD
        ).pack(side="left", padx=(4, 0))

        concurrency_box = option_cell(3, "并发")
        self.concurrency_spin = ttk.Spinbox(
            concurrency_box, from_=1, to=4, width=3,
            textvariable=self.concurrency_var, font=FONT,
        )
        self.concurrency_spin.pack(side="left")
        tk.Label(
            concurrency_box, text="详情", font=FONT_CODE, fg=FAINT, bg=CARD
        ).pack(side="left", padx=(4, 0))

        format_box = option_cell(4, "格式")
        ttk.Combobox(
            format_box,
            values=("both", "csv", "jsonl", "sqlite", "xlsx", "mysql", "all"),
            state="readonly",
            width=8,
            textvariable=self.format_var,
            font=FONT,
        ).pack(side="left")

        for spin in (
            self.pages_spin, self.limit_spin, self.delay_spin,
            self.concurrency_spin,
        ):
            spin.bind("<FocusOut>", lambda _e: self._validate_params(quiet=True))
        for var in (
            self.max_pages_var, self.limit_var, self.delay_var,
            self.concurrency_var, self.format_var,
        ):
            var.trace_add("write", lambda *_: self._update_budget())
        self._update_budget()

        self.param_error_var = tk.StringVar(value="")
        self._param_error = tk.Label(
            self._task_form, textvariable=self.param_error_var, font=FONT_SMALL,
            fg=ERROR, bg=CARD, anchor="w", justify="left",
        )
        self._param_hairline = hairline(self._task_form)
        self._param_hairline.pack(fill="x", pady=(8, 8))

        # 运行中的紧凑状态带：与参数表单互斥
        self._run_band = tk.Frame(inner, bg=CARD)
        top = tk.Frame(self._run_band, bg=CARD)
        top.pack(fill="x", pady=(10, 0))
        self.run_state_var = tk.StringVar(value="运行中")
        self._run_state_label = tk.Label(
            top, textvariable=self.run_state_var, font=FONT_CODE,
            fg=ACCENT, bg=CARD,
        )
        self._run_state_label.pack(side="left", padx=(0, 10))
        self.run_site_var = tk.StringVar(value="")
        tk.Label(
            top, textvariable=self.run_site_var, font=FONT_BOLD,
            fg=TEXT, bg=CARD, anchor="w",
        ).pack(side="left")
        self.run_meta_var = tk.StringVar(value="")
        tk.Label(
            top, textvariable=self.run_meta_var, font=FONT_SMALL,
            fg=MUTED, bg=CARD, anchor="e",
        ).pack(side="right")
        self.run_url_var = tk.StringVar(value="")
        tk.Label(
            self._run_band, textvariable=self.run_url_var, font=FONT_SMALL,
            fg=FAINT, bg=CARD, anchor="w",
        ).pack(fill="x", pady=(4, 0))

        self._task_actions = tk.Frame(inner, bg=CARD)
        self._task_actions.pack(fill="x", pady=(10, 0))

        self.start_btn = primary_button(self._task_actions, "开始抓取", self._start)
        self.start_btn.pack(side="left")

        self._view_results_btn = soft_button(
            self._task_actions, "查看结果", lambda: self._switch_view("result")
        )
        self.stop_btn = secondary_button(self._task_actions, "停止", self._stop)
        self.stop_btn.configure(state="disabled")

        self.pause_btn = secondary_button(
            self._task_actions, "暂停", self._toggle_pause
        )
        self.pause_btn.configure(state="disabled")

        self._demo_btn = soft_button(
            self._task_actions, "试跑示例（3 条）", self._quick_demo
        )
        self._demo_btn.pack(side="left", padx=(12, 0))
        self._batch_btn = soft_button(
            self._task_actions, "批量队列", self._open_batch
        )
        self._batch_btn.pack(side="left", padx=(10, 0))
        self._schedule_btn = soft_button(
            self._task_actions, "定时任务", self._open_scheduler
        )
        self._schedule_btn.pack(side="left", padx=(10, 0))

        # 右侧预算：按下开始前先确认这一轮要跑成什么样
        self.budget_var = tk.StringVar(value="")
        tk.Label(
            self._task_actions, textvariable=self.budget_var,
            font=FONT_SMALL, fg=MUTED, bg=CARD, anchor="e",
        ).pack(side="right")
        self._update_budget()

        self.progress = SegmentedBar(
            self._task_actions, width=110, height=8, bg=CARD
        )

        phase_box = tk.Frame(inner, bg=CARD)
        self._phase_box = phase_box
        phase_box.pack(fill="x", pady=(6, 0))
        hairline(phase_box).pack(fill="x", pady=(0, 4))
        self.phase_rail = PhaseRail(phase_box, bg=CARD, height=64)
        self.phase_rail.pack(fill="x")

    def _show_quick_card(self, show: bool) -> None:
        """简单模式两列与下方指标卡对齐，详细模式和运行时释放整行。"""
        self._source_card.grid_configure(padx=(0, GAP // 3 if show else 0))
        if show:
            self._task_card.columnconfigure(0, weight=2, uniform="task")
            self._task_card.columnconfigure(1, weight=1, uniform="task")
            self._quick_card.grid(row=0, column=1, sticky="nsew", padx=(GAP - GAP // 3, 0))
        else:
            self._quick_card.grid_remove()
            self._task_card.columnconfigure(0, weight=1, uniform="")
            self._task_card.columnconfigure(1, weight=0, uniform="")

    def _build_quick_card(self) -> None:
        """简单模式的独立入口。每行是一个可用键盘操作的完整点击区。"""
        self._quick_card = card(self._task_card)
        body = tk.Frame(self._quick_card, bg=CARD)
        body.pack(fill="both", expand=True, padx=CARD_X, pady=12)
        section_label(body, "快捷开始", "QUICK START").pack(anchor="w", pady=(0, 6))
        for index, (title, hint, action) in enumerate((
            ("粘贴网址", "自动识别页面结构", self._open_quick_crawl),
            ("站点库", "浏览已配置的站点", self._open_site_library),
            ("离线试跑", "用本机示例试抓 3 条", self._quick_demo),
        )):
            if index:
                hairline(body).pack(fill="x")
            self._quick_action(body, index, title, hint, action)

    @staticmethod
    def _quick_action(parent, index, title, hint, action) -> None:
        row = tk.Canvas(
            parent, bg=CARD, width=220, height=54, highlightthickness=1,
            highlightbackground=CARD, highlightcolor=ACCENT, bd=0,
            cursor="hand2", takefocus=True,
        )
        row.pack(fill="both", expand=True)
        circle = row.create_oval(2, 7, 36, 41, fill=CARD_2, outline=BORDER)
        if index == 0:
            row.create_oval(11, 16, 27, 32, outline=MUTED)
            row.create_oval(16, 16, 22, 32, outline=MUTED)
            row.create_line(11, 24, 27, 24, fill=MUTED)
        elif index == 1:
            for x in (11, 20):
                for y in (16, 25):
                    row.create_rectangle(x, y, x + 6, y + 6, outline=MUTED)
        else:
            row.create_polygon(14, 16, 26, 24, 14, 32, fill="", outline=MUTED, width=2)
        row.create_text(52, 13, text=title, font=FONT_BOLD, anchor="w", fill=TEXT)
        row.create_text(52, 36, text=hint, font=FONT_SMALL, anchor="w", fill=MUTED)
        arrow = row.create_line(0, 0, 1, 1, fill=MUTED, width=2)

        def align(event):
            row.move("all", 0, event.height // 2 - row.coords(circle)[1] - 17)
            x, y = event.width - 12, event.height // 2
            row.coords(arrow, x - 4, y - 5, x + 1, y, x - 4, y + 5)

        def highlight(active):
            row.configure(bg=CARD_2 if active else CARD)
            row.itemconfigure(arrow, fill=ACCENT if active else MUTED)

        row.bind("<Configure>", align)
        row.bind("<Enter>", lambda _e: highlight(True))
        row.bind("<Leave>", lambda _e: highlight(False))
        def activate(event):
            if event.type != tk.EventType.ButtonRelease or (
                0 <= event.x < row.winfo_width() and 0 <= event.y < row.winfo_height()
            ):
                action()
            return "break"

        for event in ("<ButtonRelease-1>", "<Return>", "<space>"):
            row.bind(event, activate)

    def _build_overview_alert(self) -> None:
        alert = self._overview_alert = tk.Frame(self._task_card, bg=ERROR_BG)
        tk.Frame(alert, width=3, bg=ERROR).pack(side="left", fill="y")
        tk.Label(
            alert, textvariable=self._diag_title_var, font=FONT_BOLD, fg=ERROR, bg=ERROR_BG,
        ).pack(side="left", padx=12, pady=8)
        link_button(alert, "查看日志", lambda: self._switch_view("log")).pack(side="right", padx=12)
        self._overview_check = link_button(alert, "检查选择器", self._open_diagnostic_url)
        self._overview_repair = soft_button(alert, "查看质量", self._open_quality_review)
        tk.Label(
            alert, textvariable=self._diag_detail_var, font=FONT_SMALL,
            fg=TEXT, bg=ERROR_BG, anchor="w", width=1,
        ).pack(side="left", fill="x", expand=True)

    def _show_overview_alert(self) -> None:
        if self._diag_selector_check:
            self._overview_check.pack(side="right", padx=6)
        else:
            self._overview_check.pack_forget()
        if self._diag_selector_check and self._quality_review:
            self._overview_repair.pack(side="right", padx=(6, 12))
        else:
            self._overview_repair.pack_forget()
        self._overview_alert.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(10, 0))

    def _open_assistant(self):
        from ..assistant_dialog import AssistantDialog

        if self._assistant_busy():
            self._toast("请等当前任务结束后使用采集助手", WARN)
            return
        AssistantDialog(self)

    def _assistant_busy(self):
        return (self._check_running or self._smart_busy or self._queue_active
                or (self.worker is not None and self.worker.is_alive()))

    def _apply_collection_plan(self, plan, *, temporary=False):
        current = self.config.sites.get(plan.site.key)
        if self._assistant_busy() or (current is not None if temporary else current != plan.site):
            raise ValueError("任务状态或站点配置已变化，请重新生成方案。")
        if temporary:
            self.config.sites[plan.site.key] = plan.site
            self._append(f"临时站点 {plan.site.key} · 仅本次会话有效，规则来自助手首屏试跑。")
        self._switch_view("collect")
        self._reload_sites(select=plan.site.key)
        self._simple_mode = False
        self._apply_ui_mode()
        self.keyword_var.set(plan.keyword)
        self.max_pages_var.set(str(plan.pages))
        self.limit_var.set(str(plan.limit))
        self.format_var.set(plan.fmt)
        for name in ("expand_var", "video_download_var"):
            if hasattr(self, name):
                getattr(self, name).set(False)
        self._update_budget()
        self._toast("方案已填入详细模式 · 核对后可开始抓取", ACCENT)

    def _filter_level(self, name):
        self._log_level_var.set(name)
        self._rebuild_log()

    def _sync_log_badges(self):
        for name, level in (("全部", ""), ("信息", "INFO"), ("警告", "WARNING"), ("错误", "ERROR")):
            count = self._log_counts[level] if level else len(self._log_records)
            badge = self._log_badges[name]
            badge.configure(text=f"{name}   {count}")
            badge.select(self._log_level_var.get() == name)

    def _build_log_card(self, parent: tk.Frame) -> None:
        # 日志卡改成和其它区块一致的白色/石墨面板，只让正文区保持深色控制台
        frame = card(parent)
        frame.grid(row=1, column=0, sticky="nsew", pady=(0, GAP))
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)
        self._log_card = frame

        # 表头分两层：row1 = 标题 + 操作按钮；filters = 级别 + 搜索。
        # 日志视图里 filters 并进 row1；流水线抽屉里窄，filters 换到第二行并撑满宽度。
        head = tk.Frame(frame, bg=CARD)
        head.grid(row=0, column=0, sticky="ew", padx=CARD_X, pady=(CARD_Y, 12))
        self._log_head = head
        row1 = tk.Frame(head, bg=CARD)
        row1.pack(fill="x")
        self._log_head_row1 = row1
        self._log_title = section_label(row1, "运行日志", "LOG")
        self._log_title.pack(side="left")
        self._log_activity = tk.Label(
            row1,
            textvariable=self.activity_var,
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
            anchor="w",
        )
        self._log_activity.pack(side="left", padx=(10, 8))

        self._log_level_var = tk.StringVar(value="全部")
        self._log_search_var = tk.StringVar()
        filters = tk.Frame(head, bg=CARD)
        self._log_filters = filters
        self._log_counts = dict.fromkeys(("", "INFO", "WARNING", "ERROR"), 0)
        self._log_badges = {}
        self._log_levels = tk.Frame(head, bg=CARD)
        self._log_levels.pack(fill="x", pady=(10, 0))
        for name in ("全部", "信息", "警告", "错误"):
            badge = Choice(self._log_levels, name, lambda key=name: self._filter_level(key))
            badge.pack(side="left", padx=(0, 6))
            self._log_badges[name] = badge
        self._sync_log_badges()
        tk.Label(
            filters, text="搜索", font=FONT_SMALL, fg=FAINT, bg=CARD,
        ).pack(side="left", padx=(10, 6))
        search = ttk.Entry(
            filters,
            textvariable=self._log_search_var,
            width=16,
            font=FONT_SMALL,
            style="Search.TEntry",
        )
        search.pack(side="left")
        search.bind("<Escape>", lambda _e: self._log_search_var.set(""))
        self._log_search_entry = search
        ghost_button(row1, "清空", self._clear_log).pack(side="right")
        ghost_button(row1, "复制", self._copy_log).pack(side="right", padx=(0, 4))
        self._follow_btn = ghost_button(row1, "跟随中", self._toggle_follow)
        self._follow_btn.pack(side="right", padx=(0, 4))
        link_button(row1, "导出", self._export_log).pack(
            side="right", padx=(0, 4)
        )
        filters.pack(in_=row1, side="left", padx=(8, 0))
        self._log_head_compact = False
        self._log_search_var.trace_add("write", lambda *_: self._schedule_log_rebuild())

        log_wrap = tk.Frame(
            frame, bg=LOG_BG,
            highlightbackground=DIVIDER, highlightthickness=1, bd=0,
        )
        self._log_wrap = log_wrap
        log_wrap.grid(row=1, column=0, sticky="nsew", padx=CARD_X, pady=(0, CARD_Y))
        log_wrap.columnconfigure(0, weight=1)
        log_wrap.rowconfigure(0, weight=1)

        # 失败诊断条：浮在日志上方，不参与布局，避免把预览区挤没
        self._diag_bar = tk.Frame(
            log_wrap, bg=ERROR_BG, highlightbackground=ERROR,
            highlightthickness=1, bd=0,
        )
        self._diag_bar.place(x=0, y=0, relwidth=1.0, height=64)
        tk.Frame(self._diag_bar, bg=ERROR, width=3).pack(side="left", fill="y")
        diag_body = tk.Frame(self._diag_bar, bg=ERROR_BG)
        diag_body.pack(side="left", fill="both", expand=True, padx=10, pady=6)
        diag_head = tk.Frame(diag_body, bg=ERROR_BG)
        diag_head.pack(fill="x")
        self._diag_title_var = tk.StringVar(value="")
        tk.Label(
            diag_head, textvariable=self._diag_title_var, font=FONT_BOLD,
            fg=ERROR, bg=ERROR_BG, anchor="w",
        ).pack(side="left")
        self._diag_close_btn = ghost_button(
            diag_head, "收起", self._hide_diagnostics
        )
        self._diag_close_btn.pack(side="right")
        self._diag_rerun_btn = ghost_button(
            diag_head, "重跑本轮", self._rerun_from_diagnostics
        )
        self._diag_rerun_btn.pack(side="right", padx=(0, 10))
        self._diag_retry_btn = ghost_button(
            diag_head, "重跑失败项", self._retry_failures
        )
        self._diag_retry_btn.pack(side="right", padx=(0, 10))
        self._diag_open_btn = ghost_button(
            diag_head, "打开失败页", self._open_diagnostic_url
        )
        self._diag_open_btn.pack(side="right", padx=(0, 10))
        self._diag_detail_var = tk.StringVar(value="")
        tk.Label(
            diag_body, textvariable=self._diag_detail_var, font=FONT_MONO,
            fg=TEXT, bg=ERROR_BG, anchor="w", justify="left",
            wraplength=600,
        ).pack(fill="x", pady=(3, 0))
        self._build_overview_alert()
        self._diag_bar.place_forget()
        self._diag_url = ""

        self.log = tk.Text(
            log_wrap,
            bg=LOG_BG,
            fg=LOG_FG,
            insertbackground=LOG_FG,
            selectbackground=PREVIEW_SELECT,
            selectforeground=TEXT,
            relief="flat",
            bd=0,
            padx=18,
            pady=12,
            wrap="word",
            font=FONT_MONO,
            state="disabled",
            highlightthickness=0,
            height=3,
        )
        self.log.grid(row=0, column=0, sticky="nsew")
        self.log.tag_configure("info", foreground=LOG_INFO)
        self.log.tag_configure("warn", foreground=WARN)
        self.log.tag_configure("error", foreground=ERROR)

        self.log_scroll = scrollbar(log_wrap, self.log.yview, "vertical")
        self.log_scroll.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=self.log_scroll.set)

    def _build_preview_card(self, parent: tk.Frame) -> None:
        # 结果预览与日志同一套卡片壳，空态用居中文案，不再露出空表头
        frame = card(parent)
        frame.grid(row=3, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        self._preview_card = frame

        self.preview = ResultPreview(
            frame,
            initial_widths=self.settings.preview_widths if self.settings else None,
            empty_hint=(
                "还没有数据 · 点「开始抓取」后，写入的条目会实时出现在这里"
                if self._simple_mode
                else "还没有数据 · 点「开始抓取」或「试跑示例」，写入的条目会实时出现在这里"
            ),
        )
        self.preview.grid(row=0, column=0, sticky="nsew")

    def _build_sash(self, parent: tk.Frame) -> None:
        """日志与预览之间的可拖动分隔条：上下拖改变日志区高度。"""
        holder = tk.Frame(parent, bg=BG, height=10, cursor="sb_v_double_arrow")
        holder.grid(row=2, column=0, sticky="ew", pady=(0, GAP))
        holder.pack_propagate(False)
        grip = tk.Frame(holder, bg=BORDER_STRONG, width=36, height=3)
        grip.place(relx=0.5, rely=0.5, anchor="center")
        grip.configure(cursor="sb_v_double_arrow")
        self._sash = holder
        self._sash_grip = grip
        self._sash_drag: Optional[tuple[int, int, int]] = None
        for target in (holder, grip):
            target.bind("<ButtonPress-1>", self._sash_press)
            target.bind("<B1-Motion>", self._sash_motion)
            target.bind("<ButtonRelease-1>", self._sash_release)

    def _sash_press(self, event) -> None:
        try:
            current = int(self.left.grid_rowconfigure(1)["minsize"])
        except (tk.TclError, TypeError, ValueError):
            current = self._log_height
        self._sash_drag = (event.y_root, current, self.left.winfo_height())

    def _sash_motion(self, event) -> None:
        if self._sash_drag is None:
            return
        start_y, start_h, total = self._sash_drag
        height = start_h + (event.y_root - start_y)
        try:
            in_collect = getattr(self, "_view", "") == "collect"
            task_h = self._task_card.winfo_height() if in_collect else 0
        except tk.TclError:
            task_h = 230
        # 至少给任务卡 + 预览区留出空间，拖到底也不会把预览压没
        limit = max(100, total - task_h - 140)
        self._log_height = max(80, min(limit, height))
        try:
            self.left.rowconfigure(1, minsize=self._log_height)
        except tk.TclError:
            pass

    def _sash_release(self, _event) -> None:
        self._sash_drag = None

    def _build_site_panel(self, parent: tk.Frame) -> None:
        container = tk.Frame(parent, bg=BG)
        container.grid(row=4, column=0, sticky="nsew")
        container.columnconfigure(0, weight=1)
        container.rowconfigure(0, weight=1)
        container.rowconfigure(1, weight=0)
        self._site_card_view = container
        self._build_site_config_area(container)

    def _build_site_config_area(self, parent: tk.Frame) -> None:
        frame = paper_panel(parent)
        frame.grid(row=0, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(2, weight=1)
        self._site_config_card = frame

        inner = tk.Frame(frame, bg=LIGHT_BG)
        inner.pack(fill="both", expand=True, padx=CARD_X, pady=CARD_Y)

        head = tk.Frame(inner, bg=LIGHT_BG)
        head.pack(fill="x")
        tk.Frame(head, bg=LIGHT_INK, width=2, height=12).pack(
            side="left", padx=(0, 8)
        )
        tk.Label(
            head, text="站点配置", font=FONT_SECTION, fg=LIGHT_INK, bg=LIGHT_BG
        ).pack(side="left")
        tk.Label(
            head, text="SITE CONFIG", font=FONT_CODE, fg=LIGHT_MUTED, bg=LIGHT_BG
        ).pack(side="left", padx=(8, 0), pady=(2, 0))
        ink_button(head, "打开配置", self._open_config).pack(side="right")
        ink_button(head, "编辑站点", self._open_editor).pack(
            side="right", padx=(0, 16)
        )
        self._site_check_btn = ink_button(
            head, "检查选择器", lambda: self._on_check_click(self._site_check_btn)
        )
        self._site_check_btn.pack(side="right", padx=(0, 16))

        self.site_out_var = tk.StringVar(value="—")
        self.site_limits_var = tk.StringVar(value="—")

        summary = tk.Frame(inner, bg=LIGHT_BG)
        summary.pack(fill="x", pady=(8, 8))
        summary.columnconfigure(1, weight=1)
        summary.columnconfigure(3, weight=1)
        rows = (
            ("起始 URL", self.site_url_var),
            ("输出前缀", self.site_out_var),
            ("去重字段", self.unique_var),
            ("详情页", self.detail_var),
            ("限制", self.site_limits_var),
        )
        for index, (label, var) in enumerate(rows):
            cell = tk.Frame(summary, bg=LIGHT_BG)
            cell.grid(
                row=index // 2, column=(index % 2) * 2,
                sticky="ew", pady=(0, 8), padx=(0, 16),
            )
            tk.Label(
                cell, text=label, font=FONT_CODE, fg=LIGHT_MUTED, bg=LIGHT_BG,
                anchor="w", width=8,
            ).pack(side="left")
            tk.Label(
                cell, textvariable=var, font=FONT_SMALL, fg=LIGHT_INK, bg=LIGHT_BG,
                anchor="w", justify="left", wraplength=260,
            ).pack(side="left", fill="x", expand=True)

        hairline(inner, LIGHT_LINE).pack(fill="x", pady=(0, 8))

        table_wrap = tk.Frame(inner, bg=LIGHT_BG)
        table_wrap.pack(fill="both", expand=True)
        table_wrap.columnconfigure(0, weight=1)
        table_wrap.rowconfigure(0, weight=1)
        self.site_table = ttk.Treeview(
            table_wrap,
            columns=("scope", "name", "selector", "attr", "multiple", "hit"),
            show="headings",
            style="Paper.Treeview",
            height=6,
            selectmode="browse",
        )
        headings = (
            ("scope", "范围", 70, "w"),
            ("name", "字段", 100, "w"),
            ("selector", "选择器", 240, "w"),
            ("attr", "属性", 70, "w"),
            ("multiple", "多值", 50, "center"),
            ("hit", "命中", 110, "e"),
        )
        for key, text, width, anchor in headings:
            self.site_table.heading(key, text=text, anchor=anchor)
            self.site_table.column(
                key, width=width, minwidth=44, stretch=True, anchor=anchor
            )
        self.site_table.grid(row=0, column=0, sticky="nsew")
        table_bar = paper_scrollbar(table_wrap, self.site_table.yview, "vertical")
        table_bar.grid(row=0, column=1, sticky="ns")
        self.site_table.configure(yscrollcommand=table_bar.set, takefocus=True)
        bind_row_feedback(
            self.site_table, hover_bg=PAPER_HOVER, press_bg=PAPER_PRESS
        )
        self.site_table.bind("<Double-1>", self._pick_site_row)
        self.site_table.bind("<Return>", self._pick_site_row)
        self.site_table.tag_configure("empty", foreground=LIGHT_MUTED)
        self._site_row_map: dict[str, tuple[str, str]] = {}

        tk.Label(
            inner,
            text="双击任意行 → 在浏览器里点选该字段的新选择器；改完会自动写回配置。",
            font=FONT_SMALL,
            fg=LIGHT_MUTED,
            bg=LIGHT_BG,
            anchor="w",
        ).pack(fill="x", pady=(8, 0))

        self._build_history_card(parent)

    def _build_history_card(self, parent: tk.Frame) -> None:
        frame = paper_panel(parent)
        frame.grid(row=1, column=0, sticky="ew", pady=(GAP, 0))
        inner = tk.Frame(frame, bg=LIGHT_BG)
        inner.pack(fill="x", padx=CARD_X, pady=(8, 12))

        head = tk.Frame(inner, bg=LIGHT_BG)
        head.pack(fill="x")
        tk.Frame(head, bg=LIGHT_INK, width=2, height=12).pack(
            side="left", padx=(0, 8)
        )
        tk.Label(
            head, text="最近运行", font=FONT_SECTION, fg=LIGHT_INK, bg=LIGHT_BG
        ).pack(side="left")
        tk.Label(
            head, text="HISTORY", font=FONT_CODE, fg=LIGHT_MUTED, bg=LIGHT_BG
        ).pack(side="left", padx=(8, 0), pady=(2, 0))
        self.history_note_var = tk.StringVar(value="")
        tk.Label(
            head, textvariable=self.history_note_var, font=FONT_SMALL,
            fg=LIGHT_MUTED, bg=LIGHT_BG,
        ).pack(side="left", padx=(10, 0))
        ink_button(head, "重跑", self._rerun_history).pack(side="right")
        ink_button(head, "打开输出", self._open_history_output).pack(
            side="right", padx=(0, 14)
        )

        body = tk.Frame(inner, bg=LIGHT_BG)
        body.pack(fill="x", pady=(8, 0))
        body.columnconfigure(0, weight=1)
        self.history_table = ttk.Treeview(
            body,
            columns=("time", "site", "items", "elapsed", "state"),
            show="headings",
            style="Paper.Treeview",
            height=4,
            selectmode="browse",
            takefocus=True,
        )
        for key, text, width, anchor in (
            ("time", "时间", 110, "w"),
            ("site", "站点", 150, "w"),
            ("items", "写入", 90, "e"),
            ("elapsed", "耗时", 80, "e"),
            ("state", "状态", 80, "w"),
        ):
            self.history_table.heading(key, text=text, anchor=anchor)
            self.history_table.column(
                key, width=width, minwidth=60, stretch=True, anchor=anchor
            )
        self.history_table.grid(row=0, column=0, sticky="ew")
        bind_row_feedback(
            self.history_table, hover_bg=PAPER_HOVER, press_bg=PAPER_PRESS
        )
        self.history_table.bind("<Double-1>", lambda _e: self._open_history_output())
        self.history_table.bind("<Return>", lambda _e: self._open_history_output())
        self.history_table.tag_configure("empty", foreground=LIGHT_MUTED)
        self._history_map: dict[str, dict] = {}

    # ------------------------------------------------------------------
