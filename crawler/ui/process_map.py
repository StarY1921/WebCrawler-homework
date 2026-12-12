"""同一采集任务的处理步骤与配置入口，节点描述数据路径，计数来自运行快照。"""
from __future__ import annotations

from dataclasses import dataclass
import tkinter as tk
from tkinter import font as tkfont
from urllib.parse import urlsplit

from .theme import (
    ACCENT, ACCENT_SOFT, BG, BORDER_STRONG, CARD, CARD_2, ERROR, FAINT,
    FONT_BOLD, FONT_CODE, FONT_SMALL, INPUT_BG, MUTED, OK, TEXT,
)
from .widgets import rounded_rect, soft_button


@dataclass(frozen=True)
class Stage:
    title: str
    value: str
    note: str
    detail: str
    action: str
    optional: bool = False


class ProcessMap(tk.Frame):
    def __init__(self, master, app):
        super().__init__(master, bg=BG)
        self.app = app
        self.index = 0
        self.detail = tk.StringVar()
        footer = tk.Frame(self, bg=CARD, padx=18, pady=12)
        footer.pack(side="bottom", fill="x")
        self.action = soft_button(footer, "查看", self._open)
        self.action.pack(side="right", padx=(14, 0))
        self.name = tk.Label(footer, bg=CARD, fg=ACCENT, font=FONT_BOLD, anchor="w")
        self.name.pack(fill="x")
        tk.Label(footer, textvariable=self.detail, bg=CARD, fg=MUTED,
                 font=FONT_SMALL, anchor="w", width=1).pack(fill="x", pady=(5, 0))
        self.canvas = tk.Canvas(self, bg=BG, bd=0, highlightthickness=1, takefocus=True,
                                highlightbackground=BG, highlightcolor=BORDER_STRONG, width=1, height=1)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _: self.paint())
        self.canvas.bind("<Map>", lambda _: self.paint())
        self.canvas.bind("<Return>", lambda _: self._open())
        for key, step in (("Right", 1), ("Left", -1), ("Up", -1), ("Down", 1)):
            self.canvas.bind(f"<{key}>", lambda _, step=step: self.select((self.index + step) % 6))
        self.fonts = {id(f): tkfont.Font(root=self, font=f) for f in (FONT_SMALL, FONT_BOLD, FONT_CODE)}
        for i in range(6):
            tag = f"node{i}"
            self.canvas.tag_bind(tag, "<Button-1>", lambda _, n=i: self.select(n))
            self.canvas.tag_bind(tag, "<Enter>", lambda _: self.canvas.configure(cursor="hand2"))
            self.canvas.tag_bind(tag, "<Leave>", lambda _: self.canvas.configure(cursor=""))

    def stages(self) -> list[Stage]:
        app = self.app
        site = app._current_site()
        if site is None:
            return []
        metrics = {key: var.get() for key, var in app.metric_vars.items()}
        fields = dict(site.list_rule.fields)
        if site.detail:
            fields.update(site.detail.fields)
        clean = [name for name, rule in fields.items() if rule.regex or rule.replace]
        trim = sum(rule.strip for rule in fields.values())
        host = urlsplit(site.entry_url).hostname or site.key
        ai = site.llm and site.llm.enabled
        keys = " · ".join(site.unique_by)
        fmt = "both" if app._simple_mode else app.format_var.get()
        mode = "离线包" if site.fixtures else "浏览器" if site.render else site.source.upper()
        pages = site.page_limit if app._simple_mode or site.sitemap else app.max_pages_var.get()
        return [
            Stage("请求页面", host, f"{mode}    ·    {metrics['pages']} 列表页",
                  f"上限 {pages} {'个网址' if site.sitemap else '页'}    ·    "
                  f"{metrics['details']} 详情页    ·    {metrics['errors']} 个错误", "打开站点库"),
            Stage("解析字段", site.list_rule.container or "正文提取",
                  f"{len(fields)} 个字段    ·    " + ("含详情" if site.detail else "列表"),
                  "    ·    ".join(fields) or "按正文提取配置处理", "编辑解析"),
            Stage("清洗数据", f"{len(clean)} 个规则字段" if clean else f"{trim} 个字段整理空白",
                  "正则 / 替换" if clean else "按字段规则处理",
                  f"{trim} 个字段整理空白    ·    正则或替换    {'、'.join(clean) or '未配置'}",
                  "编辑字段", not (clean or trim)),
            Stage("AI 增强", "已配置" if ai else "未启用", "按站点规则执行" if ai else "直接传递原始值",
                  "输出字段    " + " · ".join(site.llm_output_fields) if ai else
                  "此站点没有启用 AI 规则。可先在设置中配置模型服务。", "模型设置", not ai),
            Stage("去重检查", keys or "无唯一键", f"重复 {metrics['dups']} 条",
                  f"去重键    {keys or '未配置'}    ·    列表命中已有记录时可提前跳过详情",
                  "编辑去重", not keys),
            Stage("输出结果", app._format_label(fmt, site), f"已写入 {metrics['items']} 条",
                  f"{site.output}    ·    {len(site.field_names)} 个输出字段", "查看结果"),
        ]

    def _open(self):
        app = self.app
        if app._current_site() is None:
            app._open_site_library()
        elif self.index == 3:
            app._open_settings("AI 服务")
        elif self.index == 5:
            app._switch_view("result")
        elif self.index == 0:
            app._open_site_library()
        else:
            app._open_pipe_stage(3 if self.index == 4 else 1)

    def select(self, index):
        self.index = index
        self.canvas.focus_set()
        self.paint()

    def _fit(self, value, font, room):
        measure = self.fonts[id(font)].measure
        if measure(value) <= room:
            return value
        lo, hi = 0, len(value)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if measure(value[:mid] + "…") <= room:
                lo = mid
            else:
                hi = mid - 1
        return value[:lo] + "…"

    def paint(self):
        canvas = self.canvas
        w, h = canvas.winfo_width(), canvas.winfo_height()
        canvas.delete("stage")
        if (w, h, self.app.settings.background if self.app.settings else "") != getattr(self, "_surface", None):
            self._surface = (w, h, self.app.settings.background if self.app.settings else "")
            canvas.delete("all")
            if w > 100 and h > 80:
                self.app._paint_pipe_backdrop(canvas, w, h)
        nodes = self.stages()
        if not nodes:
            self.name.configure(text="从站点库选择一个站点")
            self.detail.set("")
            self.action.configure(text="打开站点库")
            return
        item = nodes[self.index]
        self.name.configure(text=f"0{self.index + 1}    {item.title}")
        self.detail.set(item.detail)
        if getattr(self, "_action_label", None) != item.action:
            self._action_label = item.action
            self.action.configure(text=item.action)
        if w < 100 or h < 80:
            return
        # 上排向右，下排向左。窄窗口优先保留标题与关键值。
        gap = min(62, max(26, w // 20))
        pad = min(54, max(14, w // 27))
        width = (w - pad * 2 - gap * 2) / 3
        space = min(60, h // 8)
        height = min(164, (h - space - 24) / 2)
        top = (h - height * 2 - space) / 2
        boxes = []
        for i in range(6):
            x = pad + (i if i < 3 else 5 - i) * (width + gap)
            y = top if i < 3 else top + height + space
            boxes.append((x, y))
        state = self.app._flow_state
        current = {0: 0, 1: 1, 2: 1, 3: 5}.get(self.app._flow_stage)
        for i, ((x, y), (u, v)) in enumerate(zip(boxes, boxes[1:])):
            if i == 2:
                points = (x + width / 2, y + height, u + width / 2, v - 2)
            else:
                points = (x + width if i < 2 else x, y + height / 2,
                          u - 2 if i < 2 else u + width + 2, v + height / 2)
            live = current == i + 1 and state == "running"
            canvas.create_line(*points, fill=ACCENT if live else OK if state == "done" else MUTED,
                               width=2, arrow="last", arrowshape=(8, 9, 4),
                               dash=(7, 5) if live else (), tags=("stage", "pipe_live") if live else "stage")
        for i, (x, y) in enumerate(boxes):
            node = nodes[i]
            selected = i == self.index
            active = current == i and state not in ("done", "idle")
            tone = ERROR if active and state == "error" else ACCENT if active or selected else BORDER_STRONG
            tag = ("stage", f"node{i}")
            rounded_rect(canvas, x, y, x + width, y + height, 14, tags=tag,
                         fill=ACCENT_SOFT if selected else CARD, outline=tone, width=2 if selected else 1)
            inset = min(20, width // 12)
            left = x + inset
            cy = y + min(34, height * .26)
            color = ACCENT if selected or active else MUTED
            if width > 148 and height > 78:
                rounded_rect(canvas, left, cy - 14, left + 30, cy + 14, 8,
                             fill=CARD_2 if not selected else INPUT_BG, outline="", tags=tag)
                canvas.create_text(left + 15, cy, text=f"0{i+1}", font=FONT_CODE, fill=color, tags=tag)
                left += 40
            canvas.create_text(left, cy, anchor="w", text=node.title, font=FONT_BOLD,
                               fill=TEXT if not node.optional or selected else MUTED, tags=tag)
            if width > 190:
                dot = x + width - inset - 4
                canvas.create_oval(dot - 4, cy - 4, dot + 4, cy + 4, tags=tag, outline="",
                                   fill=tone if active else FAINT if node.optional else OK if state == "done" else color)
            if height > 55:
                canvas.create_text(x + inset, y + height * (.59 if height > 99 else .72),
                                   text=self._fit(node.value, FONT_SMALL, width - 2 * inset),
                                   font=FONT_SMALL, fill=TEXT, anchor="w", tags=tag)
            if height > 99:
                canvas.create_text(x + inset, y + height * .8, anchor="w", tags=tag,
                                   text=self._fit(node.note, FONT_SMALL, width - 2 * inset),
                                   fill=MUTED, font=FONT_SMALL)
