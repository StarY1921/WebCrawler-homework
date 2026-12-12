"""采集助手：描述、核对、有界试跑，最后只填表。"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import font as tkfont, messagebox, ttk
from urllib.parse import urlsplit

from ..collection_plan import make_plan, model_query, preview_plan
from ..url_plan import discover, split_request
from ..offline_demo import DEMO_KEY, DEMO_JSON_KEY
from .ai_tools import create_client
from .common import LLM_MAX_CALLS_PER_SESSION
from .preview import column_width, format_cell
from .theme import (
    ACCENT, BG, CARD, CARD_X, ERROR, FONT, FONT_BOLD, FONT_CODE, FONT_PAGE_TITLE,
    FONT_SMALL, GAP, INPUT_BG, MUTED, TEXT, style_window,
)
from .widgets import card, link_button, primary_button, scrollbar, section_label, soft_button


class AssistantDialog(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("采集助手")
        self.configure(bg=BG)
        self.geometry(f"948x{min(762, self.winfo_screenheight() - 85)}")
        self.minsize(770, 570)
        self.transient(app.root)
        style_window(self)
        self.plan = self.job = None
        self.cancel = threading.Event()
        self.responses = queue.Queue()
        self.address = tk.StringVar()
        self.render = tk.BooleanVar(value=False)
        self.prompt = tk.StringVar(value=app.smart_var.get())
        self._build()
        for value in (self.prompt, self.address, self.render):
            value.trace_add("write", self._reset)
        self._reset()
        if self.prompt.get() and not self._url_mode():
            self.generate()
        self.bind("<Configure>", self._fit, add="+")
        self.bind("<Escape>", lambda _: self.destroy())
        self.bind("<Destroy>", self._cleanup, add="+")
        self.grab_set()
        (self.entry if self.prompt.get() else self.url_entry).focus_set()

    def _build(self):
        body = tk.Frame(self, bg=BG, padx=22, pady=18)
        body.pack(fill="both", expand=True)
        top = tk.Frame(body, bg=BG)
        self._top, self._body = top, body
        top.pack(fill="x", pady=(0, GAP))
        tk.Label(top, text="采集助手", bg=BG, fg=TEXT, font=FONT_PAGE_TITLE).pack(side="left")
        tk.Label(top, text="输入网址与需求    /    识别规则    /    预览样本", bg=BG, fg=MUTED,
                 font=FONT_SMALL).pack(side="left", padx=18)
        link_button(top, "关闭", self.destroy).pack(side="right")
        footer = tk.Frame(body, bg=BG)
        footer.pack(side="bottom", fill="x", pady=(12, 0))
        self.apply = primary_button(footer, "填入采集页", self._apply)
        self.apply.pack(side="right")
        self.run = soft_button(footer, "试跑 3 条", self.preview)
        self.run.pack(side="right", padx=10)
        self.note = tk.Label(footer, bg=BG, font=FONT_SMALL, fg=MUTED, wraplength=455,
                             anchor="w", justify="left")
        self.note.pack(side="left", fill="x", expand=True)
        source = card(body)
        source.pack(fill="x")
        target = tk.Frame(source, bg=CARD)
        target.pack(fill="x", padx=CARD_X, pady=(12, 0))
        tk.Label(target, text="列表网址", font=FONT_SMALL, bg=CARD, fg=MUTED).pack(side="left", padx=(0, 12))
        self.browser = ttk.Checkbutton(target, text="浏览器渲染", variable=self.render)
        self.browser.pack(side="right", padx=(16, 0))
        self.url_entry = ttk.Entry(target, textvariable=self.address, font=FONT_SMALL, style="Search.TEntry")
        self.url_entry.pack(fill="x", expand=True, ipady=2)
        self.url_entry.bind("<Return>", lambda _: self.entry.focus_set())
        row = tk.Frame(source, bg=CARD)
        row.pack(fill="x", padx=CARD_X, pady=(6, 4))
        tk.Label(row, text="采集需求", font=FONT_SMALL, bg=CARD, fg=MUTED).pack(side="left", padx=(0, 12))
        self.local = primary_button(row, "生成方案", self.generate)
        self.local.pack(side="right")
        self.ai = soft_button(row, "AI 理解", lambda: self.generate(ai=True))
        self.ai.pack(side="right", padx=10)
        self.entry = ttk.Entry(row, textvariable=self.prompt, font=FONT, style="Search.TEntry")
        self.entry.pack(fill="x", expand=True, ipady=3)
        self.entry.bind("<Return>", lambda _: self.generate())
        examples = tk.Frame(source, bg=CARD)
        self._examples = examples
        examples.pack(fill="x", padx=CARD_X, pady=(0, 8))
        tk.Label(examples, text="试一试", font=FONT_SMALL, bg=CARD, fg=MUTED).pack(side="left")
        link_button(examples, "网址示例", self.url_demo).pack(side="left", padx=(10, 0))
        link_button(examples, "离线名言", self.demo).pack(side="left", padx=10)
        link_button(examples, "离线 JSON", lambda: self.demo(True)).pack(side="left")
        site = self.app._current_site()
        if site:
            link_button(examples, "当前站点", lambda: self.example(site.key + (
                " 搜 Python" if site.needs_keyword else "") + "，最多 10 条，导出为 Excel")
                        ).pack(side="left", padx=10)

        overview = card(body)
        self._source, self._overview = source, overview
        overview.pack(fill="x", pady=GAP)
        self.values = []
        stats = tk.Frame(overview, bg=CARD)
        stats.pack(fill="x", padx=CARD_X, pady=(14, 10))
        self.labels = []
        for col, title in enumerate(("采集站点", "关键词", "采集上限", "正式输出")):
            stats.columnconfigure(col, weight=1, uniform="value")
            box = tk.Frame(stats, bg=CARD)
            box.grid(row=0, column=col, sticky="ew")
            caption = tk.Label(box, bg=CARD, fg=MUTED, text=title, font=FONT_SMALL)
            caption.pack(anchor="w")
            self.labels.append(caption)
            value = tk.Label(box, bg=CARD, fg=ACCENT if not col else TEXT, font=FONT_BOLD,
                             width=1, anchor="w")
            value.pack(fill="x", pady=(6, 0))
            self.values.append(value)

        self.meta = tk.Label(overview, bg=CARD, fg=MUTED, font=FONT_SMALL, anchor="w")
        self.meta.pack(fill="x", padx=CARD_X, pady=10)
        samples = card(body)
        samples.pack(fill="both", expand=True)
        head = tk.Frame(samples, bg=CARD)
        head.pack(fill="x", padx=CARD_X, pady=(10, 8))
        section_label(head, "试跑样本", "PREVIEW").pack(side="left")
        self.rules_button = link_button(head, "查看规则", self._toggle_rules)
        self.summary = tk.Label(head, bg=CARD, fg=MUTED, font=FONT_CODE)
        self.summary.pack(side="right")
        wrap = tk.Frame(samples, bg=INPUT_BG)
        wrap.pack(fill="both", expand=True, padx=CARD_X, pady=(0, 12))
        self.table = ttk.Treeview(wrap, height=3, show="headings", style="Preview.Treeview")
        bar = scrollbar(wrap, self.table.xview, "horizontal")
        bar.pack(side="bottom", fill="x")
        vertical = scrollbar(wrap, self.table.yview, "vertical")
        vertical.pack(side="right", fill="y")
        self.table.configure(xscrollcommand=bar.set, yscrollcommand=vertical.set)
        self.table.pack(fill="both", expand=True)
        self.empty = tk.Label(wrap, bg=INPUT_BG, fg=MUTED, font=FONT_SMALL)

    def _fit(self, event):
        if event.widget is not self:
            return
        compact = event.height < 702
        if getattr(self, "_compact", None) == compact:
            return
        self._compact = compact
        self._body.configure(pady=9 if compact else 18)
        self._overview.pack_configure(pady=8 if compact else GAP)
        if compact:
            self._top.pack_forget()
            self._examples.pack_forget()
        else:
            self._top.pack(fill="x", pady=(0, GAP), before=self._source)
            self._examples.pack(fill="x", padx=CARD_X, pady=(0, 8))

    def _url_mode(self):
        return bool(self.address.get().strip() or "://" in self.prompt.get())

    def _reset(self, *_):
        self.plan = self.draft = None
        self.show_rules = False
        self.rules_button.pack_forget()
        self.rules_button.configure(text="查看规则")
        self.labels[1].configure(text="列表容器" if self._url_mode() else "关键词")
        self.run.configure(text="试跑 3 条")
        self.table.delete(*self.table.get_children())
        self.table.configure(columns=())
        self.empty.configure(text="生成方案后可试跑，样本仅在此窗口显示")
        self.empty.place(relx=.5, rely=.5, anchor="center")
        for label in self.values:
            label.configure(text="—")
        self.summary.configure(text="首个入口   /   最多 3 条")
        self.local.configure(text="生成并试跑" if self._url_mode() else "生成方案")
        self.ai.configure(text="AI 识别" if self._url_mode() else "AI 理解")
        self.apply.configure(text="填入采集页")
        self.meta.configure(text="例如　提取标题、作者和链接，最多 20 条，导出为 Excel")
        self.note.configure(text="不填网址时可按站点名搜索，例如「在 GitHub 搜 Python」。", fg=MUTED)
        if self._url_mode():
            self.empty.configure(text="生成规则后，这里会显示从该网页提取的真实样本")
            self.note.configure(text="将访问指定页面并在首屏试跑。需求留空时自动识别字段。")
        self._controls(False)

    def _controls(self, busy):
        self.browser.configure(state="disabled" if busy or not self._url_mode() else "normal")
        for button in (self.local, self.ai, self.entry, self.url_entry):
            button.configure(state="disabled" if busy else "normal")
        for button in (self.run, self.apply):
            button.configure(state="disabled" if busy or not self.plan else "normal")

    def url_demo(self):
        if self.job:
            return
        if not self.app._ensure_demo_site():
            self.note.configure(text="离线示例无法启动，请查看日志。", fg=ERROR)
            return
        self.render.set(False)
        self.address.set(self.app._demo_server.url)
        self.prompt.set("提取名言、作者和标签，最多 3 条，导出为 Excel")
        self.generate()

    def demo(self, json_mode=False):
        if self.job:
            return
        self.example(("离线 JSON" if json_mode else "离线名言") + "，前 1 页，最多 3 条，导出为 Excel")

    def example(self, text):
        if not self.job:
            self.address.set("")
            self.prompt.set(text)
            self.generate()

    def generate(self, ai=False):
        if self.job:
            return
        text = self.prompt.get().strip()
        self._reset()
        try:
            url, text = split_request(self.address.get(), text)
        except ValueError as exc:
            self.note.configure(text=str(exc), fg=ERROR)
            return
        if url:
            self._discover(url, text, ai)
            return
        if "离线名言" in text or "离线 JSON" in text:
            if not self.app._ensure_demo_site():
                self.note.configure(text="本地示例启动失败，请查看运行日志。", fg=ERROR)
                return
        sites = dict(self.app.config.sites)
        for name, key in (("离线名言", DEMO_KEY), ("离线 JSON", DEMO_JSON_KEY)):
            if name in text and key in sites:
                text = text.replace(name, key)
        if ai:
            if self.app._llm_calls >= LLM_MAX_CALLS_PER_SESSION:
                self.note.configure(text="已达到本次启动的模型调用上限。", fg=ERROR)
                return
            if not messagebox.askokcancel("用 AI 理解需求",
                    "将需求文字、站点标识、名称、别名和搜索能力发送给配置的模型。"
                    "请勿输入密钥或私人信息。模型只能建议已有站点和关键词。", parent=self):
                return
            self.app._llm_calls += 1
            settings, base = self.app.settings, self.app.base_dir

            def resolve():
                with create_client(settings, base_dir=base) as client:
                    return make_plan(text, sites, resolve=lambda q, options: model_query(client, q, options))
            self._start(resolve, self._show, "正在请求模型建议…")
            return
        try:
            self._show(make_plan(text, sites))
        except ValueError as exc:
            self.note.configure(text=str(exc), fg=ERROR)

    def _discover(self, url, text, ai):
        if ai:
            if self.app._llm_calls >= LLM_MAX_CALLS_PER_SESSION:
                self.note.configure(text="已达到本次启动的模型调用上限。", fg=ERROR)
                return
            if not messagebox.askokcancel(
                "用 AI 识别字段",
                "将访问该网址，并向设置中的模型发送需求文本与首屏的标签、类名结构。"
                "不发送页面正文、网址或 Cookie。请勿在需求中输入私人信息。", parent=self,
            ):
                return
            self.app._llm_calls += 1
        settings, base = self.app.settings, self.app.base_dir
        options = dict(render=self.render.get(), stop=self.cancel.is_set)
        keys = set(self.app.config.sites)

        def work():
            if ai:
                with create_client(settings, base_dir=base) as client:
                    return discover(url, text, keys, client=client, **options)
            return discover(url, text, keys, **options)

        self.empty.configure(text="正在识别列表，校验字段并试跑…")
        self._start(work, self._show_draft, "正在读取首屏并生成临时规则…")

    def _show_draft(self, draft):
        self.draft = draft
        self._show(draft.plan)
        self.values[1].configure(text=draft.plan.site.list_rule.container)
        self.apply.configure(text="使用临时站点")
        self.run.configure(text="重新试跑")
        self.rules_button.pack(side="left", padx=14)
        self._samples(draft.sample)
        self.summary.configure(text=f"{draft.origin}识别    /    命中 {draft.hits} 条    /    预览 {len(draft.sample.rows)} 条")
        self.note.configure(text=draft.warning or "试跑完成。规则仅本次会话有效，未修改站点文件。",
                            fg=ERROR if draft.warning else ACCENT)

    def _toggle_rules(self):
        if self.job or not self.draft:
            return
        self.show_rules = not self.show_rules
        self.table.delete(*self.table.get_children())
        self.rules_button.configure(text="返回样本" if self.show_rules else "查看规则")
        if not self.show_rules:
            self._show_draft(self.draft)
            return
        self.table.configure(columns=("field", "selector", "attr", "fill"))
        for col, title, width in zip(self.table["columns"], ("字段", "选择器", "取值", "首屏填充"),
                                     (120, 360, 95, 100)):
            self.table.heading(col, text=title)
            self.table.column(col, width=width, minwidth=80)
        site = self.plan.site
        for name, rule in site.list_rule.fields.items():
            self.table.insert("", "end", values=(name, rule.selector, rule.attr or "text",
                                                  f"{self.draft.fill[name]} / {self.draft.hits}"))
        if site.next_rule:
            self.table.insert("", "end", values=("下一页", site.next_rule.selector, "href", "已识别"))
        self.note.configure(text="核对字段和样本后可使用临时站点，正式采集需另行启动。", fg=MUTED)

    def _show(self, plan):
        self.plan = plan
        site = plan.site
        scope = f"{plan.pages} {'网址' if site.sitemap else '页'}"
        fmt = self.app._format_label(plan.fmt, site)
        for label, text in zip(self.values, (site.key, plan.keyword or "无需关键词",
                               f"{scope} · {plan.limit or '不限'} 条", fmt)):
            label.configure(text=text)
        host = "本地样本" if site.fixtures else urlsplit(site.entry_url).hostname
        self.meta.configure(text=f"{host}    /    {site.source.upper()}    /    "
                            f"{len(site.field_names)} 个字段    ·    " + "    ".join(site.field_names))
        self.empty.configure(text="请核对站点与关键词，点击下方试跑查看真实样本")
        self.note.configure(text="试跑只取首个入口的 1 页，跳过 AI 增强、跨次去重和文件下载。", fg=MUTED)
        self.run.configure(text=f"试跑 {min(plan.limit or 3, 3)} 条")
        self._controls(False)

    def preview(self):
        if not self.plan or self.job:
            return
        if self.draft:
            self.generate(ai=self.draft.origin == "AI")
            return
        plan = self.plan
        server = self.app._demo_server
        is_demo = server and plan.site.entry_url in (server.url, server.json_url)
        if not plan.site.fixtures and not is_demo:
            if not messagebox.askokcancel("试跑站点",
                    f"将按照站点配置访问 {urlsplit(plan.site.entry_url).hostname}，可能包含详情请求。"
                    "试跑不使用全局网络覆盖，不写入采集结果。", parent=self):
                return
        app = self.app
        variables = (app._variable_values() if app._selected_key() == plan.site.key else
                     dict(app._var_memory.get(plan.site.key, {})))
        self.table.delete(*self.table.get_children())
        self.empty.configure(text="正在提取样本…")
        self.empty.place(relx=.5, rely=.5, anchor="center")
        self.summary.configure(text="试跑中")
        self._start(lambda: preview_plan(plan, self.cancel.is_set, variables), self._samples, "正在试跑…")

    def _samples(self, sample):
        columns = self.plan.site.field_names
        self.table.configure(columns=list(range(len(columns))))
        font = tkfont.Font(root=self, font=FONT_SMALL)
        for i, name in enumerate(columns):
            self.table.heading(i, text=name)
            values = [name, *(format_cell(row.get(name)) for row in sample.rows)]
            minimum = min(285, max(88, max(map(font.measure, values)) + 24))
            self.table.column(i, width=max(minimum, column_width(name)), minwidth=minimum)
        for row in sample.rows:
            self.table.insert("", "end", values=[format_cell(row.get(name)) for name in columns])
        if sample.rows:
            self.empty.place_forget()
        else:
            self.empty.configure(text="没有提取到样本，请检查站点规则与关键词")
        self.summary.configure(text=f"{len(sample.rows)} 条样本   /   {sample.errors} 个错误")
        self.note.configure(text=sample.issue[:92] or "试跑结束。填入后仍需在采集页点击「开始抓取」。",
                            fg=ERROR if sample.errors else ACCENT)

    def _apply(self):
        if self.plan and not self.job:
            try:
                self.app._apply_collection_plan(self.plan, temporary=self.draft is not None)
            except ValueError as exc:
                self.note.configure(text=str(exc), fg=ERROR)
            else:
                self.destroy()

    def _start(self, task, callback, status):
        self._controls(True)
        self.note.configure(text=status, fg=MUTED)

        def work():
            try:
                self.responses.put((task(), ""))
            except Exception as exc:
                self.responses.put((None, str(exc)[:110] or "操作失败"))

        def poll():
            try:
                result, error = self.responses.get_nowait()
            except queue.Empty:
                self.job = self.after(60, poll)
                return
            self.job = None
            if error:
                self.summary.configure(text="未完成")
                self.empty.configure(text="请检查参数后重试")
                self.note.configure(text=error, fg=ERROR)
            else:
                callback(result)
            self._controls(False)

        threading.Thread(target=work, daemon=True).start()
        self.job = self.after(60, poll)

    def _cleanup(self, event):
        if event.widget is self:
            self.cancel.set()
            if self.job:
                self.after_cancel(self.job)
