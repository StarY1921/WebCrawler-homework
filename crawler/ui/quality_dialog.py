"""本轮质量中心。Tk 只展示质量快照和提交用户确认的修改。"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import messagebox

from ..quality_review import QualityReview, apply_repair, suggest_repair, verify_repair
from .ai_tools import create_client
from .theme import (
    ACCENT, ACCENT_SOFT, ACCENT_SOFT_2, BG, BORDER, CARD, CARD_X, ERROR,
    FONT, FONT_BOLD, FONT_CODE, FONT_KICKER, FONT_NUMBER, FONT_PAGE_TITLE,
    FONT_SECTION, FONT_SMALL, GAP, INPUT_BG, MUTED, OK, TEXT, style_window,
)
from .widgets import card, link_button, primary_button, scrollbar, soft_button


def _label(parent, text="", font=FONT_SMALL, color=MUTED, **kwargs):
    return tk.Label(parent, text=text, font=font, fg=color, bg=parent["bg"], anchor="w", **kwargs)


def _describe(sample):
    return "—" if sample.coverage is None else f"{sample.coverage:.1%}"


class QualityDialog(tk.Toplevel):
    def __init__(self, master, review: QualityReview, path, settings, base_dir, on_saved):
        super().__init__(master)
        self.title("数据质量中心")
        style_window(self)
        self.transient(master)
        self.minsize(900, 630)
        width, height = 1050, 714
        x = max(0, master.winfo_rootx() + (master.winfo_width() - width) // 2)
        y = max(0, master.winfo_rooty() + (master.winfo_height() - height) // 2)
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.review = review
        self.path, self.settings, self.base_dir = path, settings, base_dir
        self.on_saved = on_saved
        self.selector = tk.StringVar(self)
        self.plan = None
        self.busy = ""
        self._job = None
        self._responses = queue.Queue()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", lambda _e: self._close())
        self.bind("<Destroy>", self._destroyed, add="+")
        self._build()
        self.bind("<Configure>", self._fit_height, add="+")
        self.selector.trace_add("write", self._invalidate)
        self._select_scope("first" if review.hits is not None else "output")
        self.grab_set()

    def _fit_height(self, event):
        if event.widget is not self:
            return
        # 小窗口优先保留回放结果和保存入口，折叠多余样本。
        visible = 1 if event.height < 696 else 3
        for i, label in enumerate(self.example_labels):
            if i >= visible:
                label.pack_forget()
            else:
                label.pack(fill="x", padx=12, pady=(8 if not i else 1, 8 if i == visible - 1 else 1))

    def _build(self):
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=24, pady=(17, 12))
        _label(top, "数据质量", FONT_PAGE_TITLE, TEXT).pack(side="left")
        _label(top, "QUALITY", FONT_KICKER).pack(side="left", padx=(12, 0), pady=(10, 0))
        _label(top, self.review.site.key[:32], FONT_CODE).pack(side="left", padx=16, pady=(10, 0))
        self.tabs = {}
        for key, title in (("output", "最终写入"), ("first", "首屏匹配")):
            tab = tk.Button(
                top, text=title, command=lambda k=key: self._select_scope(k), font=FONT_BOLD,
                relief="flat", bd=0, padx=20, pady=7, activebackground=ACCENT_SOFT_2,
                activeforeground=ACCENT, highlightthickness=0, cursor="hand2",
            )
            tab.pack(side="right")
            self.tabs[key] = tab

        summary = card(self)
        summary.pack(fill="x", padx=24)
        self.ring = tk.Canvas(summary, width=76, height=76, bg=CARD, bd=0, highlightthickness=0)
        self.ring.pack(side="left", padx=(20, 10), pady=14)
        self.metrics = []
        for i in range(4):
            if i:
                tk.Frame(summary, width=1, bg=BORDER).pack(side="left", fill="y", pady=20)
            cell = tk.Frame(summary, bg=CARD)
            cell.pack(side="left", expand=True, fill="x", padx=(8 if not i else 24, 8))
            title = _label(cell)
            title.pack(anchor="w")
            value = _label(cell, font=FONT_NUMBER, color=TEXT)
            value.pack(anchor="w", pady=(4, 0))
            self.metrics.append((title, value))

        footer = tk.Frame(self, bg=BG)
        footer.pack(side="bottom", fill="x", padx=24, pady=(6, 10))
        link_button(footer, "关闭", self._close).pack(side="right")
        self.note = _label(footer)
        self.note.pack(side="left", fill="x", expand=True)

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=24, pady=(GAP, 0))
        body.columnconfigure(0, weight=9, uniform="body")
        body.columnconfigure(1, weight=11, uniform="body")
        body.rowconfigure(0, weight=1)
        left = card(body)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, GAP // 2))
        head = tk.Frame(left, bg=CARD)
        head.pack(fill="x", padx=CARD_X, pady=(16, 10))
        _label(head, "字段填充率", FONT_SECTION, TEXT).pack(side="left")
        _label(head, "缺失优先").pack(side="right")
        self.listing = tk.Canvas(left, bg=CARD, bd=0, highlightthickness=0, width=1, height=1)
        bar = scrollbar(left, self.listing.yview, "vertical")
        bar.pack(side="right", fill="y", pady=(0, 14), padx=(0, 4))
        self.listing.pack(expand=True, fill="both", padx=(12, 2), pady=(0, 14))
        self.listing.configure(yscrollcommand=bar.set)
        self.rows = tk.Frame(self.listing, bg=CARD)
        window = self.listing.create_window(0, 0, window=self.rows, anchor="nw")
        self.listing.bind("<Configure>", lambda e: self.listing.itemconfigure(window, width=e.width))
        self.rows.bind("<Configure>", lambda _e: self.listing.configure(scrollregion=self.listing.bbox("all")))
        self.bind("<MouseWheel>", self._wheel, add="+")

        right = card(body)
        right.grid(row=0, column=1, sticky="nsew", padx=(GAP // 2, 0))
        detail = tk.Frame(right, bg=CARD)
        detail.pack(fill="both", expand=True, padx=CARD_X, pady=16)
        self.title_line = _label(detail, font=FONT_SECTION, color=TEXT)
        self.title_line.pack(fill="x")
        self.stats = _label(detail)
        self.stats.pack(fill="x", pady=(4, 10))
        self.samples = tk.Frame(detail, bg=INPUT_BG)
        self.samples.pack(fill="x")
        self.example_labels = []
        for i in range(3):
            row = _label(self.samples, color=TEXT)
            row.pack(fill="x", padx=12, pady=(8 if not i else 1, 8 if i == 2 else 1))
            self.example_labels.append(row)
        tk.Frame(detail, height=1, bg=BORDER).pack(fill="x", pady=(16, 12))
        self.rule_title = _label(detail, font=FONT_BOLD, color=TEXT)
        self.rule_title.pack(fill="x")
        self.original = _label(detail, font=FONT_CODE)
        self.original.pack(fill="x", pady=(4, 8))
        edit = self.edit = tk.Frame(detail, bg=CARD)
        self.ai = soft_button(edit, "AI 建议", lambda: self._start("ai"))
        self.ai.pack(side="right", padx=(10, 0))
        self.entry = tk.Entry(
            edit, font=FONT, relief="flat", highlightthickness=1, bg=INPUT_BG, fg=TEXT,
            insertbackground=ACCENT, highlightbackground=BORDER, highlightcolor=ACCENT,
            textvariable=self.selector, disabledbackground=INPUT_BG, disabledforeground=MUTED,
        )
        self.entry.pack(side="left", fill="x", expand=True, ipady=6)
        self.entry.bind("<Return>", lambda _e: self._start("verify"))
        self.actions = tk.Frame(detail, bg=CARD)
        self.verify = soft_button(self.actions, "离线回放", lambda: self._start("verify"))
        self.verify.pack(side="left")
        self.apply = primary_button(self.actions, "确认应用", self._confirm)
        self.apply.pack(side="right")
        self.feedback = _label(detail, justify="left", wraplength=420)
        self.feedback.pack(fill="x", pady=(10, 0))
        detail.bind("<Configure>", lambda e: self.feedback.configure(wraplength=max(100, e.width - 4)))

    def _wheel(self, event):
        if self.rows.winfo_reqheight() > self.listing.winfo_height():
            self.listing.yview_scroll(-1 if event.delta > 0 else 1, "units")

    def _select_scope(self, scope):
        if self.busy:
            return
        self.scope = scope
        self.sample = sample = getattr(self.review, scope)
        first = scope == "first"
        for key, tab in self.tabs.items():
            tab.configure(bg=ACCENT_SOFT_2 if key == scope else CARD, fg=ACCENT if key == scope else MUTED)
        self.note.configure(text=(
            "原始查询的首屏，最多统计 200 条。历史基线来自相同入口、规则和查询。"
            if first else "统计本轮实际写入的全部记录，含详情字段，排除重复项。"
        ))
        self.ring.delete("all")
        self.ring.create_oval(7, 7, 69, 69, outline=BORDER, width=7)
        if sample.coverage:
            self.ring.create_arc(7, 7, 69, 69, start=90, extent=-359.99 * sample.coverage,
                                 outline=ACCENT, width=7, style="arc")
        self.ring.create_text(38, 38, text="首屏" if first else "写入", font=FONT_SMALL, fill=TEXT)
        missing = sum(bool(f.empty) for f in sample.fields.values())
        numbers = (
            ("整体填充率", _describe(sample)), ("样本行数", str(sample.items)),
            ("字段总数", str(len(sample.fields))), ("有缺失的字段", str(missing) if sample.items else "—"),
        )
        for (title, value), (label, number) in zip(self.metrics, numbers):
            title.configure(text=label)
            value.configure(text=number)
        for child in self.rows.winfo_children():
            child.destroy()
        self.buttons = {}
        if first and self.review.hits == 0:
            self._add_field(None, "列表容器", "0 条", 0)
        elif sample.items:
            for f in sample.weakest(len(sample.fields)):
                self._add_field(f.name, f.name, f"{f.rate:.1%}", f.rate)
        else:
            _label(self.rows, "没有首屏样本" if first else "本轮没有写入记录", FONT_BOLD).pack(pady=30)
        self.listing.yview_moveto(0)
        self._select_field(next(iter(self.buttons), None))

    def _add_field(self, key, name, value, rate):
        row = tk.Frame(self.rows, bg=CARD, takefocus=True, cursor="hand2",
                       highlightthickness=1, highlightcolor=ACCENT, highlightbackground=CARD)
        row.pack(fill="x", pady=2)
        content = tk.Frame(row, bg=CARD)
        content.pack(fill="x", padx=12, pady=(7, 3))
        percent = _label(content, value, FONT_BOLD, TEXT if rate == 1 else ERROR)
        percent.pack(side="right")
        title = _label(content, name, FONT_BOLD, TEXT)
        title.pack(side="left", fill="x", expand=True)
        line = tk.Frame(row, height=5, bg=BORDER)
        line.pack(fill="x", padx=14, pady=(2, 10))
        filled = tk.Frame(line, bg=OK if rate == 1 else ERROR)
        if rate:
            filled.place(relwidth=rate, relheight=1)
        self.buttons[key] = (row, content, title, percent)
        for target in (*self.buttons[key], line, filled):
            target.bind("<Button-1>", lambda _e: self._select_field(key))
        row.bind("<Return>", lambda _e: self._select_field(key))
        row.bind("<space>", lambda _e: self._select_field(key))

    def _select_field(self, name):
        if self.busy:
            return
        self.selected = name
        for key, widgets in self.buttons.items():
            color = ACCENT_SOFT if key == name else CARD
            for widget in widgets:
                widget.configure(bg=color)
            widgets[0].configure(highlightbackground=ACCENT_SOFT_2 if key == name else CARD)
        first = self.scope == "first"
        review = self.review
        examples = []
        if not self.buttons:
            label, stats = "暂无样本", "没有可统计的样本，填充率留空。"
        elif name is None:
            label, stats = "列表容器", "本轮首屏未命中"
            if review.previous_hits is not None:
                stats += f"    ·    历史基线 {review.previous_hits} 条"
        else:
            f = self.sample.fields[name]
            label = f"{name}    ·    " + ("缺失样本" if f.empty else "取值示例")
            stats = f"已填 {f.filled} / {f.total}    ·    缺失 {f.empty}"
            if first and name in review.baseline:
                stats += f"    ·    基线 {review.baseline[name]:.1%} → {f.rate:.1%}"
            examples = (self.sample.missing if f.empty else self.sample.examples)[name]
        self.title_line.configure(text=label)
        self.stats.configure(text=stats)
        for i, widget in enumerate(self.example_labels):
            widget.configure(text=examples[i] if i < len(examples) else "")
        self.edit.pack_forget()
        self.actions.pack_forget()
        self.selector.set("")
        if first and not self.buttons:
            self.rule_title.configure(text="首屏匹配")
            self.original.configure(text="")
            self.feedback.configure(text="本轮没有可对照的列表首屏，请查看最终写入或运行日志。", fg=MUTED)
            return
        if not first:
            self.rule_title.configure(text="最终写入")
            self.original.configure(text="")
            self.feedback.configure(text="切换到「首屏匹配」可查看列表字段基线并回放规则。", fg=MUTED)
            return
        rule = review.site.list_rule
        self.current = rule.container if name is None else rule.fields[name].selector
        self.rule_title.configure(text="选择器修复")
        self.original.configure(text=f"原规则   {self.current or '—'}")
        reason = review.disabled_reason(name)
        if reason:
            self.feedback.configure(text=reason, fg=MUTED)
            return
        self.edit.pack(fill="x", before=self.feedback)
        self.actions.pack(side="bottom", fill="x", before=self.feedback, pady=(4, 0))
        self.selector.set(self.current)

    def _invalidate(self, *_):
        self.plan = None
        self.apply.configure(state="disabled")
        self.feedback.configure(text="修改候选后离线回放，或用 AI 生成候选并自动回放。", fg=MUTED)

    def _confirm(self):
        if self.busy or not self.plan:
            return
        if messagebox.askyesno(
            "应用已验证的选择器",
            f"只更新 {self.review.site.key} 的 {self.selected or '列表容器'}。\n\n"
            f"{self.current}\n→ {self.plan.selector}\n\n"
            "请确认样本含义正确。此操作将写入站点配置，已有数据不会改写。",
            parent=self,
        ):
            self._start("save")

    def _start(self, task):
        if self.busy:
            return
        if task == "ai" and not messagebox.askokcancel(
            "请求 AI 规则建议",
            "向设置中的模型发送首屏标签、类名与目标字段名。不会发送正文、网址和样本值。\n"
            "生成后仅在本地回放。是否继续？", parent=self,
        ):
            return
        name, selector, plan = self.selected, self.selector.get(), self.plan
        if task == "save" and not plan:
            return
        self.busy = task
        self._invalidate()
        self.ai.configure(state="disabled")
        self.entry.configure(state="disabled")
        self.verify.configure(state="disabled")
        self.feedback.configure(text={
            "ai": "正在生成并回放候选…", "verify": "正在回放首屏…", "save": "正在验证配置并保存…",
        }[task])

        def work():
            candidate = selector
            try:
                if task == "save":
                    apply_repair(self.path, plan)
                    result = None
                else:
                    if task == "ai":
                        with create_client(self.settings, base_dir=self.base_dir) as client:
                            candidate = suggest_repair(self.review, name, client)
                    result = verify_repair(self.review, name, candidate)
            except Exception as exc:  # noqa: BLE001 - 仅通过队列通知主线程
                self._responses.put((candidate, None, str(exc)[:160] or "操作失败"))
            else:
                self._responses.put((candidate, result, ""))

        threading.Thread(target=work, daemon=True).start()
        self._job = self.after(80, self._poll)

    def _poll(self):
        try:
            candidate, plan, error = self._responses.get_nowait()
        except queue.Empty:
            self._job = self.after(80, self._poll)
            return
        self._job = None
        self.busy = ""
        self.ai.configure(state="normal")
        self.entry.configure(state="normal")
        self.verify.configure(state="normal")
        self.selector.set(candidate)
        if error:
            self.feedback.configure(text=error, fg=ERROR)
        elif plan is None:
            self.destroy()
            self.on_saved()
        else:
            self.plan = plan
            unit = "容器命中" if plan.name is None else "字段填充"
            self.feedback.configure(
                text=f"{unit}    {plan.before} → {plan.after} 条    /    首屏 {plan.total} 条\n"
                     + "新增样本    " + "  ·  ".join(v[:26] for v in plan.examples[:2]), fg=OK,
            )
            self.apply.configure(state="normal")

    def _close(self):
        if self.busy != "save":
            self.destroy()

    def _destroyed(self, event):
        if event.widget is self and self._job is not None:
            self.after_cancel(self._job)
