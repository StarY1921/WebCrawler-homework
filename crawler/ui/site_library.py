"""站点库：用资源卡片快速切换站点，不再依赖下拉框逐个找。

视觉参照「资源库」的思路：每张卡片是一块独立面板，先给出站点标识和名称，
再摊开字段数、页数、间隔和最近一次运行结果；整卡可点，点完即切换。
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from urllib.parse import urlsplit
from typing import Callable, Optional, Sequence

from ..config import SiteConfig
from .motion import animate_window
from .theme import (
    ACCENT,
    BG,
    BORDER,
    CARD,
    CARD_X,
    CARD_Y,
    FAINT,
    FONT_BOLD,
    FONT_CODE,
    FONT_SMALL,
    INPUT_BG,
    CARD_2,
    TEXT,
    MUTED,
    DIALOG_X,
    DIALOG_Y,
    style_window,
)
from .fx import bind_hover
from .widgets import (
    Choice,
    bind_click,
    card,
    hairline,
    link_button,
    scrollbar,
    section_label,
    secondary_button,
)


class SiteLibraryDialog(tk.Toplevel):
    """卡片网格；点击任意卡片把站点 key 交回调用方并关闭。"""

    def __init__(
        self,
        master: tk.Misc,
        sites: Sequence[SiteConfig],
        current: Optional[str],
        history: Sequence[dict],
        on_pick: Callable[[str], None],
        on_open_templates: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(master)
        self.title("站点库")
        self.configure(bg=BG)
        rows = max(1, (len(sites) + 1) // 2)
        height = min(700, max(460, 240 + rows * 210))
        self.geometry(f"880x{height}")
        self.minsize(680, 430)
        self.transient(master.winfo_toplevel())
        style_window(self)
        self._on_pick = on_pick
        self._on_open_templates = on_open_templates
        self._current = current
        self._latest = {
            entry.get("site"): entry
            for entry in (history or [])
            if entry.get("site")
        }

        outer = tk.Frame(self, bg=BG, padx=DIALOG_X, pady=DIALOG_Y)
        outer.pack(fill="both", expand=True)
        wrap = card(outer)
        wrap.pack(fill="both", expand=True)
        inner = tk.Frame(wrap, bg=CARD)
        inner.pack(fill="both", expand=True, padx=CARD_X, pady=CARD_Y)

        head = tk.Frame(inner, bg=CARD)
        head.pack(fill="x")
        section_label(head, "站点库", "LIBRARY").pack(side="left")
        self._count = tk.StringVar(value="0 个站点")
        tk.Label(
            head,
            textvariable=self._count,
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
        ).pack(side="left", padx=(10, 0))
        if self._on_open_templates is not None:
            link_button(head, "模板市场", self._open_templates).pack(
                side="right", padx=(0, 14)
            )
        hairline(inner).pack(fill="x", pady=(10, 10))

        self._sites = sorted(sites, key=lambda site: site.key != current)
        self._query = tk.StringVar()
        self._scope = "全部"
        self._choices = {}
        tools = tk.Frame(inner, bg=CARD)
        tools.pack(fill="x", pady=(0, 12))
        for scope in ("全部", "可搜索", "JSON", "离线包"):
            option = Choice(tools, scope, lambda key=scope: self._filter(key))
            option.pack(side="left", padx=(0, 3))
            self._choices[scope] = option
        tk.Label(tools, text="搜索站点", bg=CARD, fg=MUTED, font=FONT_SMALL).pack(side="left", padx=(14, 8))
        search = ttk.Entry(tools, textvariable=self._query, font=FONT_SMALL, style="Search.TEntry")
        search.pack(side="left", fill="x", expand=True)
        search.bind("<Return>", lambda _: self._pick(self._matches()[0].key) if self._matches() else None)
        search.focus_set()
        body = tk.Frame(inner, bg=CARD)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)

        self._canvas = tk.Canvas(
            body, bg=INPUT_BG, highlightthickness=1,
            highlightbackground=BORDER, bd=0, height=160,
        )
        self._canvas.grid(row=0, column=0, sticky="nsew")
        bar = scrollbar(body, self._canvas.yview, "vertical")
        bar.grid(row=0, column=1, sticky="ns")
        self._canvas.configure(yscrollcommand=bar.set)

        self._grid = tk.Frame(self._canvas, bg=INPUT_BG)
        self._window = self._canvas.create_window((0, 0), window=self._grid, anchor="nw")
        self._grid.columnconfigure(0, weight=1, uniform="site-column")
        self._grid.columnconfigure(1, weight=1, uniform="site-column")
        self._grid.bind(
            "<Configure>",
            lambda _e: self._canvas.configure(scrollregion=self._canvas.bbox("all")),
        )
        self._canvas.bind(
            "<Configure>",
            lambda e: self._canvas.itemconfigure(self._window, width=e.width),
        )
        self.bind("<MouseWheel>", self._on_wheel)
        self._query.trace_add("write", lambda *_: self._filter(self._scope))
        self._filter("全部")
        if not sites:
            body.pack_forget()
            self._empty(inner)

        footer = tk.Frame(inner, bg=CARD)
        footer.pack(fill="x", pady=(10, 0))
        tk.Label(
            footer,
            text="可按站点名称、别名或域名搜索，按回车切换到首个匹配站点。",
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
            anchor="w",
        ).pack(side="left")
        secondary_button(footer, "关闭", self._close).pack(side="right")

        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", lambda _e: self._close())
        animate_window(self)

    # ------------------------------------------------------------------

    def _matches(self):
        term = self._query.get().strip().casefold()
        return [site for site in self._sites
                if (self._scope == "全部" or (self._scope == "可搜索" and site.needs_keyword)
                    or (self._scope == "JSON" and site.source == "json")
                    or (self._scope == "离线包" and site.fixtures))
                and term in " ".join([site.key, site.name, *site.aliases,
                                     urlsplit(site.entry_url).hostname or ""]).casefold()]

    def _filter(self, scope):
        self._scope = scope
        for name, option in self._choices.items():
            option.select(name == scope)
        for child in self._grid.winfo_children():
            child.destroy()
        matches = self._matches()
        self._count.set(f"{len(matches)} / {len(self._sites)} 个站点")
        for index, site in enumerate(matches):
            self._add_card(site, index // 2, index % 2)
        if not matches:
            tk.Label(self._grid, text="没有匹配的站点，试试其他名称或分类", font=FONT_SMALL,
                     bg=INPUT_BG, fg=MUTED).grid(row=0, column=0, columnspan=2, pady=48)
        self._canvas.yview_moveto(0)

    def _add_card(self, site: SiteConfig, row: int, column: int) -> None:
        index = row * 2 + column + 1
        current = site.key == self._current
        frame = tk.Frame(
            self._grid, bg=CARD_2, highlightbackground=BORDER,
            highlightthickness=1, bd=0,
        )
        frame.grid(
            row=row, column=column, sticky="nsew",
            padx=(8, 4) if column == 0 else (4, 8),
            pady=(8, 8),
        )
        frame.configure(takefocus=1)
        tk.Frame(
            frame, bg=ACCENT if current else BORDER, height=1
        ).pack(fill="x")

        body = tk.Frame(frame, bg=CARD_2)
        body.pack(fill="both", expand=True, padx=14, pady=(12, 12))

        head = tk.Frame(body, bg=CARD_2)
        head.pack(fill="x")
        tk.Label(
            head, text=f"{site.source.upper()}    /    {index:02d}", font=FONT_CODE, fg=MUTED,
            bg=CARD_2, anchor="w",
        ).pack(side="left")
        if current:
            tk.Label(
                head, text="当前", font=FONT_CODE, fg=ACCENT, bg=INPUT_BG,
                padx=6, pady=1,
            ).pack(side="right")

        tk.Label(
            body,
            text=site.name, wraplength=310, justify="left",
            font=(FONT_BOLD[0], 15, "bold"),
            fg=TEXT,
            bg=CARD_2,
            anchor="w",
        ).pack(fill="x", pady=(6, 0))
        tk.Label(
            body,
            text=site.key,
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD_2,
            anchor="w",
            justify="left",
            wraplength=330,
        ).pack(fill="x", pady=(2, 4))

        url = site.sitemap.url if site.sitemap is not None else site.entry_url
        tk.Label(
            body,
            text="离线样本" if site.fixtures else _clip(urlsplit(url).hostname or site.key, 45),
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD_2,
            anchor="w",
        ).pack(fill="x")

        tk.Frame(body, bg=BORDER, height=1).pack(fill="x", pady=(10, 8))

        meta = tk.Frame(body, bg=CARD_2)
        meta.pack(fill="x")
        stats = (
            ("字段", str(len(site.field_names))),
            ("网址" if site.sitemap else "页数", str(site.page_limit)),
            ("间隔", f"{site.delay:g}s"),
            ("详情", "开" if site.detail else "关"),
        )
        for label, value in stats:
            cell = tk.Frame(meta, bg=CARD_2)
            cell.pack(side="left", padx=(0, 16))
            tk.Label(
                cell, text=label, font=FONT_CODE, fg=MUTED,
                bg=CARD_2, anchor="w",
            ).pack(anchor="w")
            tk.Label(
                cell, text=value, font=FONT_SMALL, fg=TEXT,
                bg=CARD_2, anchor="w",
            ).pack(anchor="w", pady=(2, 0))

        latest = self._latest.get(site.key)
        if latest:
            note = f"最近 {latest.get('time', '—')} · {latest.get('items', 0)} 条"
            if latest.get("errors"):
                note += f" · 失败 {latest.get('errors')}"
        else:
            note = "还没有运行记录"
        footer = tk.Frame(body, bg=CARD_2)
        footer.pack(fill="x", pady=(8, 0))
        tk.Label(
            footer, text=note, font=FONT_SMALL, fg=MUTED,
            bg=CARD_2, anchor="w",
        ).pack(side="left")
        tk.Label(
            footer, text="已选中" if current else "点击切换 →",
            font=FONT_CODE, fg=MUTED, bg=CARD_2,
        ).pack(side="right")

        bind_click(frame, lambda key=site.key: self._pick(key))
        frame.bind("<ButtonPress-1>", lambda _e: frame.focus_set(), add="+")
        frame.bind(
            "<FocusIn>",
            lambda _e: frame.configure(highlightbackground=ACCENT),
            add="+",
        )
        frame.bind(
            "<FocusOut>",
            lambda _e: frame.configure(highlightbackground=BORDER),
            add="+",
        )
        bind_hover(
            frame,
            lambda: frame.configure(highlightbackground=TEXT),
            lambda: frame.configure(highlightbackground=BORDER),
        )
        frame.bind("<Return>", lambda _e: self._pick(site.key), add="+")
        frame.bind("<space>", lambda _e: self._pick(site.key), add="+")

    def _empty(self, parent: tk.Frame) -> None:
        box = tk.Frame(parent, bg=INPUT_BG, highlightbackground=BORDER, highlightthickness=1)
        box.pack(fill="both", expand=True)
        tk.Label(
            box,
            text="暂无站点",
            font=FONT_BOLD,
            fg=MUTED,
            bg=INPUT_BG,
        ).pack(pady=(54, 4))
        tk.Label(
            box,
            text="先在任务卡里点「新建站点」，保存后就会出现在这里。",
            font=FONT_SMALL,
            fg=FAINT,
            bg=INPUT_BG,
        ).pack()
        tk.Label(
            box,
            text="·  ·  ·",
            font=FONT_CODE,
            fg=ACCENT,
            bg=INPUT_BG,
        ).pack(pady=(14, 54))

    # ------------------------------------------------------------------

    def _close(self) -> None:
        self.destroy()

    def _pick(self, key: str) -> None:
        self._close()
        self._on_pick(key)

    def _open_templates(self) -> None:
        if self._on_open_templates is not None:
            self._on_open_templates()

    def _on_wheel(self, event) -> None:
        try:
            self._canvas.yview_scroll(int(-event.delta / 120), "units")
        except tk.TclError:
            pass


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"
