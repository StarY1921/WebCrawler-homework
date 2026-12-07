"""定时任务面板：保存任务描述并注册到 Windows 计划任务。

任务本身只存“抓什么、什么时候跑、失败发到哪”；真正的调度交给系统，
所以关闭程序后任务仍会按计划执行（默认要求当前用户已登录）。
"""

from __future__ import annotations

import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Callable, Dict, List, Optional, Sequence

from .. import scheduler as sched
from .motion import animate_window
from .settings import MAX_SCHEDULED_TASKS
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
    DIALOG_X,
    DIALOG_Y,
    style_window,
)
from .widgets import (
    card,
    hairline,
    link_button,
    primary_button,
    secondary_button,
    section_label,
)

_FORMAT_OPTIONS = (
    ("CSV+JSONL", "both"),
    ("CSV", "csv"),
    ("JSONL", "jsonl"),
    ("全部格式", "all"),
    ("SQLite", "sqlite"),
    ("Excel", "xlsx"),
)
_ALERT_OPTIONS = (
    ("失败或没有新数据", "fail"),
    ("仅错误", "error"),
    ("没有新数据", "empty"),
    ("有新增或变化", "changed"),
    ("每次", "always"),
    ("从不", "never"),
)
_KIND_OPTIONS = (
    ("抓取", "crawl"),
    ("保活登录态", "refresh"),
    ("补跑失败项", "retry"),
    ("任务巡检", "health"),
)
_FREQ_OPTIONS = (
    ("每天", "daily"),
    ("每周", "weekly"),
    ("每月", "monthly"),
    ("每小时", "hourly"),
)
_INTERVAL_OPTIONS = tuple((f"{item} 小时", str(item)) for item in range(1, 24))
_CONCURRENCY_OPTIONS = tuple((str(item), str(item)) for item in (1, 2, 3, 4))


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


class SchedulerDialog(tk.Toplevel):
    """左侧任务列表，右侧编辑表单；保存时可选择立即注册计划任务。"""

    def __init__(
        self,
        master: tk.Misc,
        sites: Dict[str, Any],
        tasks: Sequence[Dict[str, Any]],
        on_save: Callable[[List[Dict[str, Any]]], bool],
        *,
        executable: str,
        frozen: bool,
        working_dir: str,
        default_webhook: str = "",
        on_run_now: Optional[Callable[[Dict[str, Any]], None]] = None,
        task_extras: Optional[Callable[[str], Dict[str, Any]]] = None,
    ) -> None:
        super().__init__(master)
        self.title("定时任务")
        self.configure(bg=BG)
        self.geometry("840x840")
        self.minsize(780, 760)
        self.transient(master.winfo_toplevel())
        style_window(self)
        self._sites = sites
        self._tasks: List[Dict[str, Any]] = [dict(item) for item in tasks]
        self._on_save = on_save
        self._executable = executable
        self._frozen = frozen
        self._working_dir = working_dir
        self._default_webhook = str(default_webhook or "").strip()
        self._on_run_now = on_run_now
        self._task_extras = task_extras
        self._current: Optional[int] = None

        outer = tk.Frame(self, bg=BG, padx=DIALOG_X, pady=DIALOG_Y)
        outer.pack(fill="both", expand=True)
        wrap = card(outer)
        wrap.pack(fill="both", expand=True)
        shell = tk.Frame(wrap, bg=CARD)
        shell.pack(fill="both", expand=True, padx=CARD_X, pady=CARD_Y)

        head = tk.Frame(shell, bg=CARD)
        head.pack(fill="x")
        section_label(head, "定时任务", "SCHEDULE").pack(side="left")
        link_button(head, "新建", self._new_task).pack(side="right")
        link_button(head, "删除选中", self._delete_selected).pack(
            side="right", padx=(0, 14)
        )
        link_button(head, "任务健康", self._open_health).pack(
            side="right", padx=(0, 14)
        )

        tk.Label(
            shell,
            text="由 Windows 计划任务执行；关闭程序后仍会运行（默认要求当前用户已登录）。"
            "Webhook 留空则不发告警。按住 Ctrl 可多选任务批量删除。",
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            anchor="w",
            justify="left",
            wraplength=720,
        ).pack(fill="x", pady=(6, 8))
        hairline(shell).pack(fill="x", pady=(0, 10))

        body = tk.Frame(shell, bg=CARD)
        body.pack(fill="both", expand=True)

        left = tk.Frame(body, bg=CARD, width=230)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        tk.Label(
            left, text="任务列表", font=FONT_CODE, fg=FAINT, bg=CARD, anchor="w"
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
            selectmode="extended",
        )
        bar = tk.Scrollbar(list_wrap, command=self._listbox.yview)
        self._listbox.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self._listbox.pack(side="left", fill="both", expand=True)
        self._listbox.bind("<<ListboxSelect>>", self._on_select)
        self._listbox.bind("<Delete>", lambda _e: self._delete_selected())

        right = tk.Frame(body, bg=CARD)
        right.pack(side="left", fill="both", expand=True, padx=(18, 0))

        self._name_var = tk.StringVar()
        self._site_var = tk.StringVar()
        self._kind_var = tk.StringVar(value="抓取")
        self._keyword_var = tk.StringVar()
        self._pages_var = tk.StringVar(value="1")
        self._concurrency_var = tk.StringVar(value="1")
        self._out_var = tk.StringVar()
        self._format_var = tk.StringVar(value="CSV+JSONL")
        self._auto_dedupe_var = tk.BooleanVar(value=True)
        self._freq_var = tk.StringVar(value="每天")
        self._time_var = tk.StringVar(value="09:00")
        self._monthday_var = tk.StringVar(value="1")
        self._interval_var = tk.StringVar(value="1")
        self._webhook_var = tk.StringVar()
        self._alert_var = tk.StringVar(value="失败或没有新数据")
        self._status_var = tk.StringVar(value="")

        self._entry_row(right, "任务名称", self._name_var)
        self._site_row(right)
        self._combo_row(right, "任务类型", self._kind_var, _KIND_OPTIONS)
        self._entry_row(right, "关键词", self._keyword_var)
        self._entry_row(right, "页数", self._pages_var)
        self._combo_row(right, "详情并发", self._concurrency_var, _CONCURRENCY_OPTIONS)
        self._entry_row(right, "输出前缀", self._out_var)
        self._combo_row(right, "输出格式", self._format_var, _FORMAT_OPTIONS)

        ttk.Checkbutton(
            right,
            text="自动去重（有 unique_by 的站点额外写 SQLite）",
            variable=self._auto_dedupe_var,
        ).pack(anchor="w", pady=(2, 6))

        self._freq_combo = self._combo_row(
            right, "频率", self._freq_var, _FREQ_OPTIONS
        )
        self._freq_combo.bind(
            "<<ComboboxSelected>>", lambda _e: self._sync_freq_rows()
        )
        self._entry_row(right, "时间", self._time_var)

        # 频率相关行放在同一个容器里，切频率时按需显示，避免行序错乱
        self._freq_extra = tk.Frame(right, bg=CARD)
        self._freq_extra.pack(fill="x")
        self._weekday_row = self._build_weekday_row(self._freq_extra)
        self._monthday_row = self._build_monthday_row(self._freq_extra)
        self._interval_row = self._build_interval_row(self._freq_extra)

        self._entry_row(right, "Webhook", self._webhook_var)
        self._combo_row(right, "告警条件", self._alert_var, _ALERT_OPTIONS)

        tk.Label(
            right,
            textvariable=self._status_var,
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            anchor="w",
            justify="left",
            wraplength=480,
        ).pack(fill="x", pady=(8, 0))

        footer = tk.Frame(shell, bg=CARD)
        footer.pack(fill="x", pady=(8, 0))
        primary_button(footer, "保存并创建计划任务", self._save_and_create).pack(
            side="right"
        )
        secondary_button(footer, "仅保存", self._save_only).pack(
            side="right", padx=(0, 10)
        )
        secondary_button(footer, "关闭", lambda: self.destroy()).pack(side="left")
        if self._on_run_now is not None:
            secondary_button(footer, "立即运行", self._run_now).pack(
                side="left", padx=(10, 0)
            )

        self.protocol("WM_DELETE_WINDOW", lambda: self.destroy())
        self.bind("<Escape>", lambda _e: self.destroy())
        self._refresh_list()
        if self._tasks:
            self._listbox.selection_set(0)
            self._load_index(0)
        else:
            self._new_task()
        animate_window(self)

    # ------------------------------------------------------------------
    # 表单
    # ------------------------------------------------------------------

    def _entry_row(
        self, parent: tk.Frame, label: str, var: tk.StringVar
    ) -> None:
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=(0, 3))
        tk.Label(
            row, text=label, font=FONT_SMALL, fg=MUTED, bg=CARD, width=10,
            anchor="w",
        ).pack(side="left")
        ttk.Entry(row, textvariable=var, font=FONT_SMALL).pack(
            side="left", fill="x", expand=True
        )

    def _combo_row(
        self,
        parent: tk.Frame,
        label: str,
        var: tk.StringVar,
        options: Sequence[tuple[str, str]],
    ) -> ttk.Combobox:
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=(0, 3))
        tk.Label(
            row, text=label, font=FONT_SMALL, fg=MUTED, bg=CARD, width=10,
            anchor="w",
        ).pack(side="left")
        combo = ttk.Combobox(
            row, textvariable=var, values=[item[0] for item in options],
            state="readonly", font=FONT_SMALL,
        )
        combo.pack(side="left", fill="x", expand=True)
        return combo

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
        ttk.Entry(row, textvariable=self._monthday_var, width=14, font=FONT_SMALL).pack(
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
            textvariable=self._interval_var,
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

    def _sync_freq_rows(self) -> None:
        frequency = _value_of(_FREQ_OPTIONS, self._freq_var.get())
        for frame in (self._weekday_row, self._monthday_row, self._interval_row):
            frame.pack_forget()
        if frequency == "weekly":
            self._weekday_row.pack(fill="x", pady=(0, 4))
        elif frequency == "monthly":
            self._monthday_row.pack(fill="x", pady=(0, 4))
        elif frequency == "hourly":
            self._interval_row.pack(fill="x", pady=(0, 4))

    def _site_row(self, parent: tk.Frame) -> None:
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=(0, 5))
        tk.Label(
            row, text="站点", font=FONT_SMALL, fg=MUTED, bg=CARD, width=10,
            anchor="w",
        ).pack(side="left")
        values = [f"{key} — {site.name}" for key, site in self._sites.items()]
        combo = ttk.Combobox(
            row, textvariable=self._site_var, values=values,
            state="readonly", font=FONT_SMALL,
        )
        combo.pack(side="left", fill="x", expand=True)
        combo.bind("<<ComboboxSelected>>", lambda _e: self._on_site_change())

    # ------------------------------------------------------------------
    # 列表
    # ------------------------------------------------------------------

    def _open_health(self) -> None:
        """打开任务健康面板：上次运行、条数、失败与超期。"""
        from .health_dialog import TaskHealthDialog

        TaskHealthDialog(self, self._working_dir, self._tasks)

    def _refresh_list(self, select: Optional[int] = None) -> None:
        self._listbox.delete(0, "end")
        for task in self._tasks:
            kind = sched.TASK_KIND_LABELS.get(
                str(task.get("kind", "crawl") or "crawl"), "抓取"
            )
            text = (
                f"{task.get('name', task.get('site', ''))} · {kind} · "
                f"{sched.describe_frequency(task)}"
            )
            self._listbox.insert("end", text)
        if select is not None and 0 <= select < len(self._tasks):
            self._listbox.selection_clear(0, "end")
            self._listbox.selection_set(select)

    def _on_select(self, _event=None) -> None:
        selection = self._listbox.curselection()
        # 多选时不切换表单，避免刚选中的任务被别的任务覆盖
        if len(selection) == 1:
            self._load_index(int(selection[0]))

    def _load_index(self, index: int) -> None:
        if not (0 <= index < len(self._tasks)):
            return
        task = self._tasks[index]
        self._current = index
        self._name_var.set(str(task.get("name", "")))
        site_key = str(task.get("site", ""))
        for key, site in self._sites.items():
            if key == site_key:
                self._site_var.set(f"{key} — {site.name}")
                break
        else:
            self._site_var.set("")
        self._keyword_var.set(str(task.get("keyword", "")))
        self._pages_var.set(str(task.get("max_pages", 0)))
        self._concurrency_var.set(str(task.get("concurrency", 1) or 1))
        self._out_var.set(str(task.get("out", "")))
        self._format_var.set(
            _label_of(_FORMAT_OPTIONS, str(task.get("format", "both")))
        )
        self._auto_dedupe_var.set(bool(task.get("auto_dedupe", True)))
        self._freq_var.set(
            _label_of(_FREQ_OPTIONS, str(task.get("frequency", "daily")))
        )
        self._time_var.set(str(task.get("time", "09:00")))
        self._monthday_var.set(
            ",".join(str(day) for day in sched.normalize_days_of_month(
                task.get("days_of_month")
            )) or "1"
        )
        days = {str(item).upper() for item in task.get("weekdays") or []}
        for key, var in self._weekday_vars.items():
            var.set(key in days)
        self._interval_var.set(
            f"{sched.normalize_interval_hours(task.get('interval_hours'))} 小时"
        )
        self._webhook_var.set(str(task.get("webhook", "")))
        self._kind_var.set(
            _label_of(_KIND_OPTIONS, str(task.get("kind", "crawl") or "crawl"))
        )
        self._alert_var.set(
            _label_of(_ALERT_OPTIONS, str(task.get("alert_on", "fail")))
        )
        self._status_var.set("")
        self._sync_freq_rows()

    def _on_site_change(self) -> None:
        site_key = self._selected_site_key()
        site = self._sites.get(site_key)
        if site is None:
            return
        if not self._pages_var.get().strip():
            self._pages_var.set(str(site.page_limit))
        self._name_var.set(f"{site_key} 定时任务")

    def _selected_site_key(self) -> str:
        text = self._site_var.get().strip()
        return text.split(" — ", 1)[0].strip() if " — " in text else text

    def _new_task(self) -> None:
        self._current = None
        self._listbox.selection_clear(0, "end")
        self._name_var.set("")
        default_key = next(iter(self._sites), "")
        site = self._sites.get(default_key)
        self._site_var.set(f"{default_key} — {site.name}" if site else "")
        self._kind_var.set("抓取")
        self._keyword_var.set("")
        self._pages_var.set(str(site.page_limit) if site else "1")
        self._concurrency_var.set("1")
        self._out_var.set("")
        self._format_var.set("CSV+JSONL")
        self._auto_dedupe_var.set(True)
        self._freq_var.set("每天")
        self._time_var.set("09:00")
        self._monthday_var.set("1")
        self._interval_var.set("1 小时")
        for key, var in self._weekday_vars.items():
            var.set(key in ("MON", "TUE", "WED", "THU", "FRI"))
        self._webhook_var.set(self._default_webhook)
        self._alert_var.set("失败或没有新数据")
        self._status_var.set("")
        self._sync_freq_rows()

    # ------------------------------------------------------------------
    # 保存 / 删除
    # ------------------------------------------------------------------

    def _build_task(self) -> Optional[Dict[str, Any]]:
        kind = _value_of(_KIND_OPTIONS, self._kind_var.get())
        site_key = "" if kind == "health" else self._selected_site_key()
        default_name = "任务巡检" if kind == "health" else f"{site_key} 定时任务"
        name = self._name_var.get().strip() or default_name
        try:
            pages = int(self._pages_var.get().strip() or 0)
        except ValueError:
            messagebox.showwarning("页数不合法", "页数应为 0 或正整数。", parent=self)
            return None
        task = {
            "name": name,
            "site": site_key,
            "kind": kind,
            "keyword": self._keyword_var.get().strip(),
            "max_pages": max(0, pages),
            "concurrency": int(self._concurrency_var.get() or 1),
            "format": _value_of(_FORMAT_OPTIONS, self._format_var.get()),
            "out": self._out_var.get().strip(),
            "auto_dedupe": bool(self._auto_dedupe_var.get()),
            "frequency": _value_of(_FREQ_OPTIONS, self._freq_var.get()),
            "time": self._time_var.get().strip(),
            "weekdays": [
                key for key, var in self._weekday_vars.items() if var.get()
            ],
            "days_of_month": sched.normalize_days_of_month(
                self._monthday_var.get()
            ),
            "interval_hours": int(
                _value_of(_INTERVAL_OPTIONS, self._interval_var.get()) or 1
            ),
            "webhook": self._webhook_var.get().strip(),
            "alert_on": _value_of(_ALERT_OPTIONS, self._alert_var.get()),
        }
        if self._current is not None:
            old = self._tasks[self._current]
            task["id"] = old.get("id", "")
            task["task_name"] = old.get("task_name", "")
        else:
            prefix = "health" if kind == "health" else site_key
            task["id"] = (f"{prefix}_{time.strftime('%Y%m%d_%H%M%S')}").replace(
                "-", "_"
            )
            task["task_name"] = sched.TASK_PREFIX + task["id"]

        # 变量 / 登录态：新任务取当前界面值；编辑同一站点时保留任务里已存的值。
        # 巡检任务不绑定站点，不需要这些附加参数。
        if kind != "health" and site_key and self._task_extras is not None:
            extras = dict(self._task_extras(site_key) or {})
            if self._current is not None:
                old = self._tasks[self._current]
                if str(old.get("site", "")) == site_key:
                    for key in ("variables", "storage_state"):
                        if old.get(key):
                            extras[key] = old[key]
            for key in ("variables", "storage_state"):
                if extras.get(key):
                    task[key] = extras[key]
        return task

    def _save_and_create(self) -> None:
        self._save(create=True)

    def _run_now(self) -> None:
        """不注册计划任务，先用当前参数跑一次，方便验证站点/关键词。"""
        if self._on_run_now is None:
            return
        task = self._build_task()
        if task is None:
            return
        errors = sched.validate_task(task, self._sites)
        if errors:
            messagebox.showwarning("任务不完整", "；".join(errors), parent=self)
            return
        self._on_run_now(task)
        self._status_var.set(f"已开始运行「{task['name']}」，可在主窗口查看进度。")

    def _save_only(self) -> None:
        self._save(create=False)

    def _save(self, *, create: bool) -> None:
        task = self._build_task()
        if task is None:
            return
        errors = sched.validate_task(task, self._sites)
        if errors:
            messagebox.showwarning("任务不完整", "；".join(errors), parent=self)
            return

        if self._current is None and len(self._tasks) >= MAX_SCHEDULED_TASKS:
            messagebox.showwarning(
                "任务数量已满",
                f"最多保存 {MAX_SCHEDULED_TASKS} 条定时任务；请先在左侧删除一条，再新建。",
                parent=self,
            )
            return

        if create:
            self._status_var.set("正在创建计划任务…")
            self.update_idletasks()
            ok, message = sched.create_task(
                task,
                executable=self._executable,
                frozen=self._frozen,
                working_dir=self._working_dir,
                sites=self._sites,
            )
            if ok:
                self._status_var.set("计划任务已创建 / 更新")
            else:
                self._status_var.set(f"计划任务创建失败：{message}")
                messagebox.showwarning(
                    "计划任务创建失败",
                    f"{message}\n\n任务已保存，可修正后重新创建。",
                    parent=self,
                )

        index = self._current
        if index is None:
            self._tasks.append(task)
            index = len(self._tasks) - 1
        else:
            self._tasks[index] = task
        if not self._on_save(list(self._tasks)):
            messagebox.showwarning(
                "保存失败", "无法写入 settings.json，请检查目录权限。", parent=self
            )
            return
        self._current = index
        self._refresh_list(select=index)
        self._status_var.set(
            ("计划任务已创建 · " if create else "已保存 · ")
            + f"{task['name']}（{task['time']}）"
        )

    def _delete_task(self) -> None:
        self._delete_selected()

    def _delete_selected(self) -> None:
        """按列表选中项删除：单选或多选（Ctrl / Shift）都走同一条路径。"""
        selection = sorted(self._listbox.curselection())
        if not selection:
            messagebox.showinfo(
                "提示", "请先在左侧选择任务；按住 Ctrl 可以多选。", parent=self
            )
            return

        names = [
            str(self._tasks[index].get("name", "")).strip() or "未命名任务"
            for index in selection
        ]
        preview = "、".join(names[:3]) + (" 等" if len(names) > 3 else "")
        if not messagebox.askyesno(
            "删除定时任务",
            f"删除 {len(names)} 条任务（{preview}）并注销对应的 Windows 计划任务？",
            parent=self,
        ):
            return

        task_names = [
            str(self._tasks[index].get("task_name", "")).strip()
            for index in selection
        ]
        results = sched.delete_tasks([name for name in task_names if name])
        failures = [
            (name, message) for name, ok, message in results if not ok
        ]

        for index in reversed(selection):
            del self._tasks[index]
        self._current = None
        saved = self._on_save(list(self._tasks))
        if not saved:
            messagebox.showwarning(
                "保存失败", "无法写入 settings.json，请检查目录权限。", parent=self
            )
        self._refresh_list()
        self._new_task()

        deleted = len(selection)
        if failures:
            name, message = failures[0]
            more = f"；另有 {len(failures) - 1} 条失败" if len(failures) > 1 else ""
            self._status_var.set(
                f"已删除 {deleted} 条记录，{len(failures)} 条计划任务注销失败"
            )
            messagebox.showwarning(
                "注销计划任务失败",
                f"{name}：{message}{more}\n\n任务记录已删除，"
                "可稍后在系统任务计划里手动清理。",
                parent=self,
            )
        else:
            self._status_var.set(
                f"已删除 {deleted} 条任务，并注销对应的计划任务"
            )
