"""一句话建任务的确认卡：把解析结果预填成一条计划任务，用户确认后创建。"""

from __future__ import annotations

import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Callable, Dict, Optional, Sequence, Tuple

from .. import scheduler as sched
from ..config import SiteConfig
from ..task_intent import TaskIntent, task_name_for
from .motion import animate_window
from .theme import (
    ACCENT,
    ACCENT_SOFT,
    BG,
    CARD,
    CARD_X,
    CARD_Y,
    FAINT,
    FONT_CODE,
    FONT_SMALL,
    MUTED,
    TEXT,
    DIALOG_X,
    DIALOG_Y,
    style_window,
)
from .widgets import (
    card,
    hairline,
    primary_button,
    secondary_button,
    section_label,
)

_FREQ_OPTIONS = (
    ("每天", "daily"),
    ("每周", "weekly"),
    ("每月", "monthly"),
    ("每小时", "hourly"),
)
_INTERVAL_OPTIONS = tuple((f"{item} 小时", str(item)) for item in range(1, 24))
_ALERT_OPTIONS = (
    ("失败或没有新数据", "fail"),
    ("仅错误", "error"),
    ("没有新数据", "empty"),
    ("有新增或变化", "changed"),
    ("每次", "always"),
    ("从不", "never"),
)


def _label_of(options: Sequence[tuple[str, str]], value: str) -> str:
    for text, raw in options:
        if raw == value:
            return text
    return options[0][0]


def _value_of(options: Sequence[tuple[str, str]], label: str) -> str:
    for text, raw in options:
        if text == label:
            return raw
    return options[0][1]


class TaskConfirmDialog(tk.Toplevel):
    """只保留创建任务必需的字段；其余参数沿用站点配置。"""

    def __init__(
        self,
        master: tk.Misc,
        intent: TaskIntent,
        sites: Dict[str, SiteConfig],
        *,
        current_site: Optional[str] = None,
        current_keyword: str = "",
        default_webhook: str = "",
        on_create: Callable[[Dict[str, Any]], Tuple[bool, str]],
        on_run_now: Callable[[Dict[str, Any]], None],
        task_extras: Optional[Callable[[str], Dict[str, Any]]] = None,
    ) -> None:
        super().__init__(master)
        self._intent = intent
        self._sites = sites
        self._current_keyword = current_keyword
        self._on_create = on_create
        self._on_run_now = on_run_now
        self._task_extras = task_extras

        self.title("一句话建任务")
        self.configure(bg=BG)
        self.geometry("760x660")
        self.minsize(700, 600)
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
        section_label(head, "一句话定时任务", "NL TASK").pack(side="left")
        tk.Label(
            head,
            text="已识别",
            font=FONT_SMALL,
            fg=ACCENT,
            bg=ACCENT_SOFT,
            padx=8,
            pady=2,
        ).pack(side="left", padx=(10, 0))

        tk.Label(
            shell,
            text=f"「{intent.raw}」",
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            anchor="w",
            justify="left",
            wraplength=640,
        ).pack(fill="x", pady=(8, 4))

        self.summary_var = tk.StringVar(value="")
        tk.Label(
            shell,
            textvariable=self.summary_var,
            font=FONT_CODE,
            fg=TEXT,
            bg=CARD,
            anchor="w",
            justify="left",
            wraplength=640,
        ).pack(fill="x", pady=(0, 8))
        hairline(shell).pack(fill="x", pady=(0, 10))

        self.site_var = tk.StringVar()
        self.keyword_var = tk.StringVar()
        self.pages_var = tk.StringVar(value="1")
        self.freq_var = tk.StringVar()
        self.time_var = tk.StringVar(value=intent.time)
        self.monthday_var = tk.StringVar(
            value=",".join(str(day) for day in intent.days_of_month) or "1"
        )
        self.interval_var = tk.StringVar(
            value=f"{max(1, min(23, intent.interval_hours))} 小时"
        )
        default_hook = str(default_webhook or "").strip()
        self.webhook_var = tk.StringVar(value=intent.webhook or default_hook)
        self.alert_var = tk.StringVar()
        self.status_var = tk.StringVar(value="")

        self._site_row(shell)
        self._entry_row(shell, "关键词", self.keyword_var)
        self._pages_row(shell)
        self._freq_row = self._combo_row(shell, "频率", self.freq_var, _FREQ_OPTIONS)
        self._freq_extra = tk.Frame(shell, bg=CARD)
        self._freq_extra.pack(fill="x")
        self._weekday_row = self._build_weekday_row(self._freq_extra)
        self._monthday_row = self._build_monthday_row(self._freq_extra)
        self._interval_row = self._build_interval_row(self._freq_extra)
        self._entry_row(shell, "时间", self.time_var)

        if intent.wants_alert:
            tk.Label(
                shell,
                text=(
                    "识别到告警意图；Webhook 留空则创建后不会发送。"
                    if not default_hook
                    else "识别到告警意图；已预填设置里的默认 Webhook，可直接修改。"
                ),
                font=FONT_SMALL,
                fg=FAINT,
                bg=CARD,
                anchor="w",
            ).pack(fill="x", pady=(0, 2))
        self._entry_row(shell, "Webhook", self.webhook_var)
        self._combo_row(shell, "告警条件", self.alert_var, _ALERT_OPTIONS)

        tk.Label(
            shell,
            textvariable=self.status_var,
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            anchor="w",
            justify="left",
            wraplength=640,
        ).pack(fill="x", pady=(8, 0))

        footer = tk.Frame(shell, bg=CARD)
        footer.pack(fill="x", pady=(12, 0))
        primary_button(footer, "创建定时任务", self._create).pack(side="right")
        secondary_button(footer, "现在抓一次", self._run_now).pack(
            side="right", padx=(0, 10)
        )
        secondary_button(footer, "取消", self.destroy).pack(side="left")

        # 默认值：站点优先用一句话识别到的，其次当前站点
        default_key = intent.site_key if intent.site_key in sites else current_site
        if default_key not in sites:
            default_key = next(iter(sites), "")
        self._select_site(default_key)
        keyword = intent.keyword or (
            current_keyword if default_key == current_site else ""
        )
        self.keyword_var.set(keyword)
        self.freq_var.set(_label_of(_FREQ_OPTIONS, intent.frequency))
        self.alert_var.set(
            _label_of(_ALERT_OPTIONS, intent.alert_on if intent.wants_alert else "fail")
        )
        days = intent.weekdays or ("MON",)
        for key, var in self._weekday_vars.items():
            var.set(key in days)
        self._on_freq_change()

        for var in (
            self.site_var, self.keyword_var, self.pages_var,
            self.freq_var, self.time_var, self.webhook_var, self.alert_var,
        ):
            var.trace_add("write", lambda *_: self._refresh_summary())
        self.freq_var.trace_add("write", lambda *_: self._on_freq_change())
        self._refresh_summary()

        self.bind("<Escape>", lambda _e: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        animate_window(self)

    # ------------------------------------------------------------------
    # 表单
    # ------------------------------------------------------------------

    def _entry_row(
        self, parent: tk.Frame, label: str, var: tk.StringVar
    ) -> tk.Frame:
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=(0, 4))
        tk.Label(
            row, text=label, font=FONT_SMALL, fg=MUTED, bg=CARD, width=10,
            anchor="w",
        ).pack(side="left")
        ttk.Entry(row, textvariable=var, font=FONT_SMALL).pack(
            side="left", fill="x", expand=True
        )
        return row

    def _combo_row(
        self,
        parent: tk.Frame,
        label: str,
        var: tk.StringVar,
        options: Sequence[tuple[str, str]],
    ) -> tk.Frame:
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=(0, 4))
        tk.Label(
            row, text=label, font=FONT_SMALL, fg=MUTED, bg=CARD, width=10,
            anchor="w",
        ).pack(side="left")
        combo = ttk.Combobox(
            row, textvariable=var, values=[item[0] for item in options],
            state="readonly", font=FONT_SMALL,
        )
        combo.pack(side="left", fill="x", expand=True)
        return row

    def _pages_row(self, parent: tk.Frame) -> None:
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=(0, 4))
        tk.Label(
            row, text="最多页数", font=FONT_SMALL, fg=MUTED, bg=CARD, width=10,
            anchor="w",
        ).pack(side="left")
        ttk.Spinbox(
            row, from_=1, to=9999, width=6, textvariable=self.pages_var,
            font=FONT_SMALL,
        ).pack(side="left")
        tk.Label(
            row, text="沿用站点配置，按需调整", font=FONT_CODE, fg=FAINT, bg=CARD
        ).pack(side="left", padx=(8, 0))

    def _site_row(self, parent: tk.Frame) -> None:
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=(0, 4))
        tk.Label(
            row, text="站点", font=FONT_SMALL, fg=MUTED, bg=CARD, width=10,
            anchor="w",
        ).pack(side="left")
        values = [f"{key} — {site.name}" for key, site in self._sites.items()]
        combo = ttk.Combobox(
            row, textvariable=self.site_var, values=values,
            state="readonly", font=FONT_SMALL,
        )
        combo.pack(side="left", fill="x", expand=True)
        combo.bind("<<ComboboxSelected>>", lambda _e: self._on_site_change())

    def _build_weekday_row(self, parent: tk.Frame) -> tk.Frame:
        row = tk.Frame(parent, bg=CARD)
        tk.Label(
            row, text="星期", font=FONT_SMALL, fg=MUTED, bg=CARD, width=10,
            anchor="w",
        ).pack(side="left")
        self._weekday_vars: Dict[str, tk.BooleanVar] = {}
        for key in sched.WEEKDAY_KEYS:
            var = tk.BooleanVar(value=key in ("MON", "TUE", "WED", "THU", "FRI"))
            self._weekday_vars[key] = var
            tk.Checkbutton(
                row,
                text=sched.WEEKDAY_LABELS[key],
                variable=var,
                bg=CARD,
                fg=TEXT,
                activebackground=CARD,
                activeforeground=TEXT,
                selectcolor=BG,
                highlightthickness=0,
                bd=0,
                font=FONT_SMALL,
            ).pack(side="left", padx=(0, 2))
        return row

    def _build_monthday_row(self, parent: tk.Frame) -> tk.Frame:
        row = tk.Frame(parent, bg=CARD)
        tk.Label(
            row, text="每月几号", font=FONT_SMALL, fg=MUTED, bg=CARD, width=10,
            anchor="w",
        ).pack(side="left")
        ttk.Entry(row, textvariable=self.monthday_var, width=14, font=FONT_SMALL).pack(
            side="left"
        )
        tk.Label(
            row,
            text="1–31，多个用逗号分隔，如 1,15",
            font=FONT_CODE,
            fg=FAINT,
            bg=CARD,
        ).pack(side="left", padx=(8, 0))
        return row

    def _build_interval_row(self, parent: tk.Frame) -> tk.Frame:
        row = tk.Frame(parent, bg=CARD)
        tk.Label(
            row, text="间隔", font=FONT_SMALL, fg=MUTED, bg=CARD, width=10,
            anchor="w",
        ).pack(side="left")
        ttk.Combobox(
            row,
            textvariable=self.interval_var,
            values=[text for text, _value in _INTERVAL_OPTIONS],
            state="readonly",
            width=8,
            font=FONT_SMALL,
        ).pack(side="left")
        tk.Label(
            row,
            text="从上一次开始时间起按间隔重复",
            font=FONT_CODE,
            fg=FAINT,
            bg=CARD,
        ).pack(side="left", padx=(8, 0))
        return row

    def _select_site(self, key: str) -> None:
        site = self._sites.get(key)
        if site is None:
            return
        self.site_var.set(f"{key} — {site.name}")
        self.pages_var.set(str(site.page_limit))

    def _on_site_change(self) -> None:
        key = self._selected_site_key()
        site = self._sites.get(key)
        if site is not None:
            self.pages_var.set(str(site.page_limit))
            if site.needs_keyword and not self.keyword_var.get().strip():
                self.keyword_var.set(self._current_keyword)

    def _on_freq_change(self) -> None:
        frequency = _value_of(_FREQ_OPTIONS, self.freq_var.get())
        for frame in (self._weekday_row, self._monthday_row, self._interval_row):
            frame.pack_forget()
        if frequency == "weekly":
            self._weekday_row.pack(fill="x", pady=(0, 4))
        elif frequency == "monthly":
            self._monthday_row.pack(fill="x", pady=(0, 4))
        elif frequency == "hourly":
            self._interval_row.pack(fill="x", pady=(0, 4))
        self._refresh_summary()

    def _selected_site_key(self) -> str:
        text = self.site_var.get().strip()
        return text.split(" — ", 1)[0].strip() if " — " in text else text

    def _refresh_summary(self) -> None:
        site = self._sites.get(self._selected_site_key())
        freq = sched.describe_frequency(
            {
                "frequency": _value_of(_FREQ_OPTIONS, self.freq_var.get()),
                "time": self.time_var.get().strip() or "--:--",
                "weekdays": [
                    key for key, var in self._weekday_vars.items() if var.get()
                ],
                "days_of_month": sched.normalize_days_of_month(
                    self.monthday_var.get()
                ),
                "interval_hours": int(
                    _value_of(_INTERVAL_OPTIONS, self.interval_var.get()) or 1
                ),
            }
        )
        summary = (
            f"{freq} · "
            f"{site.name if site else '未选站点'} · "
            f"关键词「{self.keyword_var.get().strip() or '未填'}」"
        )
        if self.webhook_var.get().strip():
            summary += " · 告警"
        self.summary_var.set(summary)

    # ------------------------------------------------------------------
    # 动作
    # ------------------------------------------------------------------

    def _build_task(self) -> Optional[Dict[str, Any]]:
        site_key = self._selected_site_key()
        site = self._sites.get(site_key)
        if site is None:
            messagebox.showwarning("没有站点", "请先选择一个站点。", parent=self)
            return None
        try:
            pages = int(self.pages_var.get().strip() or site.page_limit)
        except ValueError:
            pages = site.page_limit
        keyword = self.keyword_var.get().strip()
        frequency = _value_of(_FREQ_OPTIONS, self.freq_var.get())
        time_text = self.time_var.get().strip()
        webhook = self.webhook_var.get().strip()
        alert_on = _value_of(_ALERT_OPTIONS, self.alert_var.get())
        if self._intent.wants_alert and not webhook and alert_on != "never":
            messagebox.showwarning(
                "缺少 Webhook",
                "这句话要求发送告警，请先粘贴 Webhook 地址；"
                "如果不需要告警，把告警条件改成「从不」。",
                parent=self,
            )
            return None
        task = {
            "id": f"{site_key}_{time.strftime('%Y%m%d_%H%M%S')}".replace("-", "_"),
            "name": task_name_for(site_key, keyword, frequency, time_text),
            "site": site_key,
            "keyword": keyword,
            "max_pages": max(1, pages),
            "concurrency": 1,
            "format": "both",
            "out": "",
            "auto_dedupe": True,
            "frequency": frequency,
            "time": time_text,
            "weekdays": [
                key for key, var in self._weekday_vars.items() if var.get()
            ],
            "days_of_month": sched.normalize_days_of_month(self.monthday_var.get()),
            "interval_hours": int(
                _value_of(_INTERVAL_OPTIONS, self.interval_var.get()) or 1
            ),
            "webhook": webhook,
            "alert_on": alert_on,
        }
        task["task_name"] = sched.TASK_PREFIX + task["id"]
        if self._task_extras is not None:
            extras = self._task_extras(site_key) or {}
            for key in ("variables", "storage_state"):
                if extras.get(key):
                    task[key] = extras[key]
        errors = sched.validate_task(task, self._sites)
        if errors:
            messagebox.showwarning("任务不完整", "；".join(errors), parent=self)
            return None
        return task

    def _create(self) -> None:
        task = self._build_task()
        if task is None:
            return
        self.status_var.set("正在创建计划任务…")
        self.update()
        ok, message = self._on_create(task)
        if ok:
            self.destroy()
            return
        self.status_var.set(f"创建失败：{message}")
        messagebox.showwarning("创建失败", message, parent=self)

    def _run_now(self) -> None:
        site_key = self._selected_site_key()
        site = self._sites.get(site_key)
        if site is None:
            messagebox.showwarning("没有站点", "请先选择一个站点。", parent=self)
            return
        keyword = self.keyword_var.get().strip()
        if site.needs_keyword and not keyword:
            messagebox.showwarning(
                "需要关键词", f"站点「{site.name}」需要关键词。", parent=self
            )
            return
        try:
            pages = int(self.pages_var.get().strip() or site.page_limit)
        except ValueError:
            pages = site.page_limit
        self._on_run_now(
            {"site": site_key, "keyword": keyword, "pages": max(1, pages)}
        )
        self.destroy()
