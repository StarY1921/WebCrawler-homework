"""结果预览：抓取过程中把写入的条目实时显示成表格。

为什么值得单独做：选择器写错时，日志只会说「命中 12 条」，
但数据到底长什么样、字段有没有串位，只有看到表格才一眼能发现。
完整数据仍然落在 CSV / JSONL / SQLite 里，这里只保留最近的若干条。

1.6.0 起支持：点表头排序、按关键字过滤、双击看单条详情、右键复制、导出当前视图。
"""

from __future__ import annotations

import csv
import json
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable, Dict, List, Optional, Sequence

from ..pipeline import LIST_SEPARATOR
from ..quality import is_empty
from ..xlsx import write_workbook
from .theme import (
    BG,
    BORDER,
    CARD,
    CARD_X,
    CARD_Y,
    FAINT,
    FONT_MONO,
    FONT_SECTION,
    FONT_SMALL,
    FONT_SUBTITLE,
    INPUT_BG,
    PREVIEW_FLASH,
    PREVIEW_ODD,
    TEXT,
    DIALOG_X,
    DIALOG_Y,
    style_window,
)
from .widgets import (
    bind_row_feedback,
    card,
    ghost_button,
    link_button,
    scrollbar,
    secondary_button,
    soft_button,
    section_label,
)
from .motion import animate_window

MAX_ROWS = 500          # 预览最多保留多少行，避免长任务把内存吃光
MAX_CELL_CHARS = 300    # 单元格截断长度，完整内容在输出文件里

# 按字段名猜一个合理的列宽：长文本宽一点，链接/日期窄一点
WIDE_FIELDS = {
    "text", "title", "content", "description", "summary", "quote",
    "body", "name", "author",
}
NARROW_FIELDS = {
    "link", "url", "href", "image", "img", "src", "date", "born",
    "price", "rating", "tags", "category", "id",
}
NUMERIC_FIELDS = {
    "id", "index", "price", "rating", "score", "count", "pages", "items",
    "elapsed", "year", "quantity", "number", "stock", "views", "likes",
}


def column_anchor(name: str) -> str:
    """数值列右对齐，文本列左对齐，方便纵向比较大小。"""
    lowered = name.lower()
    return "e" if lowered in NUMERIC_FIELDS else "w"


def format_cell(value: Any, limit: int = MAX_CELL_CHARS) -> str:
    """把任意字段值变成单行、可读的表格文本。"""
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        text = LIST_SEPARATOR.join(str(part) for part in value)
    elif isinstance(value, dict):
        text = json.dumps(value, ensure_ascii=False)
    else:
        text = str(value)

    # Treeview 不支持多行单元格，换行折叠成可见符号
    text = " ⏎ ".join(part.strip() for part in text.splitlines() if part.strip())
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return text


def column_width(name: str) -> int:
    lowered = name.lower()
    if lowered in WIDE_FIELDS:
        return 300
    if lowered in NARROW_FIELDS:
        return 130
    return 180


def sort_key(value: Any) -> tuple:
    """数字按大小排，其余按不区分大小写的文本排。"""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return (0, float(value), "")
    text = format_cell(value)
    try:
        return (0, float(text.replace(",", "").strip()), "")
    except (TypeError, ValueError):
        return (1, 0.0, text.casefold())


def row_matches(item: Dict[str, Any], query: str) -> bool:
    """关键字过滤：任意字段的展示文本包含关键字即命中。"""
    needle = query.strip().casefold()
    if not needle:
        return True
    for value in item.values():
        if needle in format_cell(value).casefold():
            return True
    return False


def export_csv(path: str, columns: Sequence[str], rows: Sequence[Dict[str, Any]]) -> int:
    """把当前视图导出成 CSV（带 BOM，Excel 直接打开），返回行数。"""
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(list(columns))
        count = 0
        for item in rows:
            writer.writerow([format_cell(item.get(name, "")) for name in columns])
            count += 1
    return count


class ResultPreview(tk.Frame):
    """日志区下方的结果表格：实时追加 + 排序 / 过滤 / 详情 / 导出。"""

    def __init__(
        self,
        master: tk.Misc,
        on_clear: Optional[Any] = None,
        *,
        initial_widths: Optional[Dict[str, int]] = None,
        on_widths_changed: Optional[Callable[[Dict[str, int]], None]] = None,
        empty_hint: str = "还没有数据 · 点「开始抓取」或用「试跑示例」",
    ) -> None:
        super().__init__(master, bg=CARD)
        self._empty_hint = empty_hint
        self._columns: tuple[str, ...] = ()
        # 字段名 -> 用户拖动后的宽度；切换站点也复用同名字段的记忆
        self._widths: Dict[str, int] = dict(initial_widths or {})
        self._on_widths_changed = on_widths_changed
        self._width_job: Optional[str] = None
        self._resizing = False
        self._items: List[Dict[str, Any]] = []
        self._iid_to_item: Dict[str, Dict[str, Any]] = {}
        self._capped = False
        self._sort_column: Optional[str] = None
        self._sort_desc = False
        self._missing_only = False
        self._filter_var = tk.StringVar()
        self._render_job: Optional[str] = None
        self._default_name = "preview"
        self._on_clear = on_clear
        self._last_column: Optional[str] = None
        # 新行的高亮：只保留最近一条和它的落回定时器
        self._fresh_iid: Optional[str] = None
        self._fresh_base: Optional[str] = None
        self._fresh_job: Optional[str] = None
        self._follow = True     # 用户手动往上滚之前，新行一直跟着显示

        header = tk.Frame(self, bg=CARD)
        header.pack(fill="x", padx=CARD_X, pady=(14, 10))
        section_label(header, "结果预览", "PREVIEW").pack(side="left")

        self._note_var = tk.StringVar(value="")
        tk.Label(
            header, textvariable=self._note_var, font=FONT_SMALL, fg=FAINT, bg=CARD
        ).pack(side="left", padx=(10, 0))

        ghost_button(header, "清空", self._clear_clicked).pack(side="right")
        self._export_btn = link_button(header, "导出", self.export_view)
        self._export_btn.pack(side="right", padx=(0, 12))

        self._missing_btn = soft_button(header, "只看缺失", self._toggle_missing)
        self._missing_btn.pack(side="right", padx=(0, 16))
        self._filter_entry = ttk.Entry(
            header,
            textvariable=self._filter_var,
            width=18,
            font=FONT_SMALL,
            style="Search.TEntry",
        )
        self._filter_entry.pack(side="right", padx=(0, 10))
        self._filter_entry.bind("<Escape>", self._clear_filter)
        tk.Label(header, text="搜索", font=FONT_SMALL, fg=FAINT, bg=CARD).pack(
            side="right", padx=(0, 6)
        )
        self._filter_var.trace_add("write", lambda *_: self._schedule_render())

        body = tk.Frame(self, bg=CARD)
        body.pack(fill="both", expand=True, padx=CARD_X, pady=(0, CARD_Y))
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)

        self.tree = ttk.Treeview(
            body,
            columns=(),
            show="headings",
            style="Preview.Treeview",
            height=2,
            selectmode="browse",
            takefocus=True,
        )
        self.tree.grid(row=0, column=0, sticky="nsew")

        self._vsb = scrollbar(body, self._on_scroll, "vertical")
        self._vsb.grid(row=0, column=1, sticky="ns")
        self._hsb = scrollbar(body, self.tree.xview, "horizontal")
        self._hsb.grid(row=1, column=0, sticky="ew")

        self.tree.configure(
            yscrollcommand=self._vsb.set, xscrollcommand=self._sync_xscroll
        )
        self.tree.tag_configure("odd", background=PREVIEW_ODD)
        self.tree.tag_configure("even", background=CARD)
        self.tree.tag_configure("fresh", background=PREVIEW_FLASH)
        bind_row_feedback(self.tree)
        self.tree.bind("<MouseWheel>", lambda _e: self.after_idle(self._sync_follow), add="+")

        self.tree.bind("<Double-1>", self._open_detail)
        self.tree.bind("<Return>", self._open_detail)
        self.tree.bind("<Button-3>", self._show_menu)
        self.tree.bind("<Control-c>", lambda _e: self.copy_row())
        self.tree.bind("<Configure>", lambda _e: self._schedule_widths(), add="+")
        self.tree.bind("<ButtonPress-1>", self._start_resize, add="+")
        self.tree.bind("<ButtonRelease-1>", self._remember_widths, add="+")

        self._menu = tk.Menu(self, tearoff=False)
        self._menu.add_command(label="查看详情", command=self._open_detail)
        self._menu.add_command(label="复制整行", command=self.copy_row)
        self._menu.add_command(label="复制该单元格", command=self.copy_cell)

        # 空态：隐藏空表头，在预览卡中部放与右侧「等待第一轮运行」同级的文案。
        # 用 grid 居中，不用 place：父级尚未完成布局时，place 容易把内容裁成一条缝。
        self._empty = tk.Frame(body, bg=CARD)
        self._empty.columnconfigure(0, weight=1)
        self._empty.rowconfigure(0, weight=1)
        empty_inner = tk.Frame(self._empty, bg=CARD)
        empty_inner.grid(row=0, column=0)
        accent = tk.Frame(empty_inner, bg=BORDER, width=1)
        accent.grid(row=0, column=0, rowspan=2, sticky="ns", padx=(0, 14), pady=2)
        accent.grid_propagate(False)
        self._empty_accent = accent
        self._empty_title = tk.Label(
            empty_inner, text="", font=FONT_SECTION, fg=TEXT, bg=CARD,
            anchor="w", justify="left",
        )
        self._empty_title.grid(row=0, column=1, sticky="sw")
        self._empty_sub = tk.Label(
            empty_inner, text="", font=FONT_SUBTITLE, fg=FAINT, bg=CARD,
            anchor="w", justify="left", wraplength=560,
        )
        self._empty_sub.grid(row=1, column=1, sticky="nw", pady=(6, 0))
        # 兼容旧代码里对 _hint 的引用，实际文案走空态面板
        self._hint = self._empty_title
        self._sync_empty()

    def _hint_parts(self, text: str) -> tuple[str, str]:
        raw = (text or "").strip()
        if " · " in raw:
            title, sub = raw.split(" · ", 1)
            return title, sub
        return raw, ""

    def _show_table(self) -> None:
        self._empty.grid_remove()
        self.tree.grid(row=0, column=0, sticky="nsew")
        self._vsb.grid(row=0, column=1, sticky="ns")
        self._hsb.grid(row=1, column=0, sticky="ew")

    def _show_empty(self) -> None:
        # ttk.Treeview 是原生控件，不能用 Frame 叠上去，否则空态文字会被表头盖住。
        self.tree.grid_remove()
        self._vsb.grid_remove()
        self._hsb.grid_remove()
        self._empty.grid(row=0, column=0, sticky="nsew", columnspan=2)

    def _sync_empty(self, text: Optional[str] = None) -> None:
        """有数据时只显示表格；无数据时换成居中空态，不露出空表头。"""
        if not hasattr(self, "_empty"):
            return
        if self.tree.get_children():
            self._show_table()
            return
        title, sub = self._hint_parts(text or self._empty_hint)
        if self._filter_var.get().strip():
            title, sub = "没有匹配的记录", "换个关键字再试试"
        if self._missing_only:
            title, sub = "没有符合条件的缺失行", "点「显示全部」取消缺失筛选"
        self._empty_title.configure(text=title)
        self._empty_sub.configure(text=sub)
        if sub:
            self._empty_sub.grid()
        else:
            self._empty_sub.grid_remove()
        self._show_empty()

    # ------------------------------------------------------------------
    # 对外接口
    # ------------------------------------------------------------------

    @property
    def rows(self) -> int:
        """缓冲区的总条数（不受过滤影响）。"""
        return len(self._items)

    @property
    def widths(self) -> Dict[str, int]:
        """当前记住的列宽（用户拖动过的字段）。"""
        return dict(self._widths)

    @property
    def visible_rows(self) -> int:
        return len(self.tree.get_children())

    def set_default_name(self, name: str) -> None:
        """导出时的默认文件名，通常是站点 key。"""
        self._default_name = name or "preview"

    def set_columns(self, columns: Sequence[str]) -> None:
        """站点切换时重建表头；字段顺序沿用配置里声明的顺序。"""
        names = tuple(dict.fromkeys(str(name) for name in columns))
        if names == self._columns:
            return
        self._columns = names
        self._sort_column = None
        self._sort_desc = False
        self.tree.configure(columns=names, displaycolumns=names)
        for name in names:
            anchor = column_anchor(name)
            self.tree.heading(
                name, text=name, anchor=anchor,
                command=lambda c=name: self._toggle_sort(c),
            )
            self.tree.column(
                name,
                width=self._widths.get(name, column_width(name)),
                minwidth=64,
                stretch=False,
                anchor=anchor,
            )
        self._schedule_widths(immediate=True)
        self.clear()

    # ----- 列宽：按可用宽度铺满，拖动后记住 -----

    def _schedule_widths(self, immediate: bool = False) -> None:
        if not self._columns:
            return
        if self._width_job is not None:
            try:
                self.after_cancel(self._width_job)
            except tk.TclError:
                pass
            self._width_job = None
        if immediate:
            self.after_idle(self._fit_widths)
        else:
            self._width_job = self.after(140, self._fit_widths)

    def _fit_widths(self) -> None:
        """把列宽按可用宽度铺满；总宽超出时等比收缩，避免默认出现横滚动条。"""
        self._width_job = None
        if not self._columns or self._resizing or not self.tree.winfo_exists():
            return
        # 多留 12px：Treeview 的单元格内边距会把最后一列顶出可视区，
        # 只留 1~2px 时横向滚动条仍然会常驻。
        available = self.tree.winfo_width() - 12
        if available <= 20:
            return
        desired = [self._widths.get(name, column_width(name)) for name in self._columns]
        total = sum(desired)
        if total <= 0:
            return
        if total > available:
            scale = available / total
            widths = [max(64, round(width * scale)) for width in desired]
        else:
            extra = available - total
            widths = [round(width + extra * width / total) for width in desired]
        for name, width in zip(self._columns, widths):
            self.tree.column(name, width=width)

    def _sync_xscroll(self, first, last) -> None:
        """列宽装得下时把横向滚动条收起来，避免底部常驻一条空槽。"""
        self._hsb.set(first, last)
        try:
            full = float(first) <= 0.0 and float(last) >= 1.0
        except (TypeError, ValueError):
            return
        try:
            if full:
                self._hsb.grid_remove()
            elif not self._hsb.winfo_ismapped():
                self._hsb.grid()
        except tk.TclError:
            pass

    def _start_resize(self, event) -> None:
        try:
            region = self.tree.identify_region(event.x, event.y)
        except tk.TclError:
            return
        if region == "separator":
            self._resizing = True

    def _remember_widths(self, _event=None) -> None:
        """拖动表头分隔线后把实际宽度写回设置，下次打开保持。"""
        self._resizing = False
        if not self._columns:
            return
        changed = False
        for name in self._columns:
            try:
                width = int(self.tree.column(name, "width"))
            except (tk.TclError, TypeError, ValueError):
                continue
            if width > 20 and self._widths.get(name) != width:
                self._widths[name] = width
                changed = True
        if changed and self._on_widths_changed is not None:
            self._on_widths_changed(dict(self._widths))

    def clear(self, hint: Optional[str] = None) -> None:
        children = self.tree.get_children()
        if children:
            self.tree.delete(*children)
        if self._fresh_job is not None:
            try:
                self.after_cancel(self._fresh_job)
            except tk.TclError:
                pass
        self._fresh_job = None
        self._fresh_iid = None
        self._items.clear()
        self._missing_only = False
        self._missing_btn.configure(text="只看缺失")
        self._iid_to_item.clear()
        self._capped = False
        self._sort_column = None
        self._sort_desc = False
        self._filter_var.set("")
        self._update_note()
        # 没有指定文案时回到默认空状态，避免清空后残留上次的失败/抓取提示
        self._sync_empty(hint or self._empty_hint)
        self._refresh_headings()

    def add(self, item: dict) -> None:
        """追加一条；超过上限后只更新提示，不再插入。"""
        self.add_many([item])

    def add_many(self, items: Sequence[dict]) -> None:
        """批量追加：一次刷新提示、一次滚动，避免高速抓取时每行都重绘。

        没有排序 / 过滤时逐行插到末尾；只把最后一行点亮，维持「新数据在进来」
        的读数感，同时不堆积每行一个的定时器。
        """
        if not self._columns or not items:
            return
        flat = not self._missing_only and not self._filter_var.get().strip() and self._sort_column is None
        last_iid = None
        last_base = "even"
        first_row = len(self._items) == 0
        needs_render = False
        for item in items:
            if len(self._items) >= MAX_ROWS:
                if not self._capped:
                    self._capped = True
                break
            self._items.append(dict(item))
            if flat:
                position = len(self.tree.get_children())
                last_base = "odd" if position % 2 else "even"
                last_iid = self._insert_row(item, position)
            else:
                needs_render = True
        if needs_render:
            self._schedule_render(fast=True)
        if flat and last_iid is not None:
            self._mark_fresh(last_iid, last_base)
            if self._follow:
                self.tree.yview_moveto(1.0)
        if first_row and self._items:
            self._sync_empty()
        self._update_note()

    # ------------------------------------------------------------------
    # 排序 / 过滤
    # ------------------------------------------------------------------

    def _toggle_sort(self, column: str) -> None:
        if self._sort_column != column:
            self._sort_column = column
            self._sort_desc = False
        elif not self._sort_desc:
            self._sort_desc = True
        else:
            self._sort_column = None
            self._sort_desc = False
        self._render()

    def _clear_filter(self, _event=None) -> str:
        self._filter_var.set("")
        self._filter_entry.selection_clear()
        return "break"

    def _toggle_missing(self) -> None:
        self._missing_only = not self._missing_only
        self._missing_btn.configure(text="显示全部" if self._missing_only else "只看缺失")
        self._render()

    def _visible_items(self) -> List[Dict[str, Any]]:
        query = self._filter_var.get()
        items = [
            item for item in self._items if row_matches(item, query)
            and (not self._missing_only or any(is_empty(item.get(k)) for k in self._columns))
        ]
        if self._sort_column is not None:
            items.sort(
                key=lambda item: sort_key(item.get(self._sort_column, "")),
                reverse=self._sort_desc,
            )
        return items

    def _schedule_render(self, fast: bool = False) -> None:
        delay = 120 if fast else 180
        if self._render_job is not None:
            try:
                self.after_cancel(self._render_job)
            except tk.TclError:
                pass
        self._render_job = self.after(delay, self._render)

    def set_empty_hint(self, hint: str) -> None:
        """切换界面模式时更新「还没有数据」的默认提示。"""
        self._empty_hint = hint
        if not self.tree.get_children() and not self._filter_var.get():
            self._sync_empty(hint)

    def _render(self) -> None:
        self._render_job = None
        children = self.tree.get_children()
        if children:
            self.tree.delete(*children)
        self._iid_to_item.clear()

        for position, item in enumerate(self._visible_items()):
            self._insert_row(item, position)
        self._refresh_headings()
        self._update_note()

        if self.tree.get_children():
            self._sync_empty()
        else:
            self._sync_empty(
                "没有匹配的记录 · 换个关键字再试试"
                if self._filter_var.get()
                else self._empty_hint
            )

    def _on_scroll(self, *args) -> None:
        """滚动条：用户往上拖就暂停跟随，拖回底部再继续跟随。"""
        self.tree.yview(*args)
        self._sync_follow()

    def _sync_follow(self) -> None:
        self._follow = self.tree.yview()[1] >= 0.999

    def _insert_row(
        self, item: Dict[str, Any], position: int, fresh: bool = False
    ) -> str:
        values = [format_cell(item.get(name, "")) for name in self._columns]
        base = "odd" if position % 2 else "even"
        iid = self.tree.insert(
            "",
            "end",
            values=values,
            tags=("fresh",) if fresh else (base,),
        )
        self._iid_to_item[iid] = item
        if fresh:
            self._mark_fresh(iid, base)
        if len(self._items) == 1:
            self._sync_empty()
        if fresh and self._follow:
            self.tree.yview_moveto(1.0)
        return iid

    def _mark_fresh(self, iid: str, base: str) -> None:
        """新行先亮一下再落回斑马纹；只留一个定时器，上千行也不会堆积回调。"""
        prev = self._fresh_iid
        if prev is not None and prev != iid and self.tree.exists(prev):
            self.tree.item(prev, tags=(self._fresh_base or "even",))
        if self._fresh_job is not None:
            try:
                self.after_cancel(self._fresh_job)
            except tk.TclError:
                pass
        self._fresh_iid = iid
        self._fresh_base = base
        self._fresh_job = self.after(420, self._settle_fresh)

    def _settle_fresh(self) -> None:
        self._fresh_job = None
        iid = self._fresh_iid
        self._fresh_iid = None
        if iid is not None and self.tree.exists(iid):
            self.tree.item(iid, tags=(self._fresh_base or "even",))

    def _refresh_headings(self) -> None:
        for name in self._columns:
            arrow = ""
            if self._sort_column == name:
                arrow = " ▼" if self._sort_desc else " ▲"
            self.tree.heading(name, text=name + arrow)

    def _update_note(self) -> None:
        total = len(self._items)
        shown = len(self.tree.get_children())
        if total == 0:
            self._note_var.set("")
            return
        text = f"已预览 {total} 条"
        if shown != total:
            text += f"（筛选后 {shown} 条）"
        if self._capped:
            text += f" · 已达上限 {MAX_ROWS}"
        self._note_var.set(text)

    # ------------------------------------------------------------------
    # 详情 / 复制 / 导出
    # ------------------------------------------------------------------

    def _selected_item(self) -> Optional[Dict[str, Any]]:
        selection = self.tree.selection()
        if not selection:
            return None
        return self._iid_to_item.get(selection[0])

    def _open_detail(self, event=None) -> None:
        item = self._selected_item()
        if item is None and event is not None:
            iid = self.tree.identify_row(event.y)
            item = self._iid_to_item.get(iid)
        if item is None:
            return
        SourceDetailDialog(self.winfo_toplevel(), item, self._columns)

    def copy_row(self) -> None:
        item = self._selected_item()
        if item is not None:
            self._copy_text(self._row_text(item))

    def copy_cell(self) -> None:
        item = self._selected_item()
        column = self._last_column
        if item is None or column is None:
            return
        self._copy_text(format_cell(item.get(column, "")))

    def _show_menu(self, event) -> None:
        iid = self.tree.identify_row(event.y)
        column_id = self.tree.identify_column(event.x)
        self._last_column = None
        if column_id.startswith("#") and self._columns:
            index = int(column_id[1:]) - 1
            if 0 <= index < len(self._columns):
                self._last_column = self._columns[index]
        if iid:
            self.tree.selection_set(iid)
        try:
            self._menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._menu.grab_release()

    def export_view(self) -> None:
        rows = self._visible_items()
        if not rows:
            return
        path = filedialog.asksaveasfilename(
            parent=self.winfo_toplevel(),
            title="导出当前预览",
            defaultextension=".xlsx",
            initialfile=f"{self._default_name}-preview.xlsx",
            filetypes=[
                ("Excel 文件", "*.xlsx"),
                ("CSV 文件", "*.csv"),
                ("所有文件", "*.*"),
            ],
        )
        if not path:
            return
        try:
            if Path(path).suffix.lower() == ".xlsx":
                count = write_workbook(
                    path,
                    self._columns,
                    ([item.get(name, "") for name in self._columns] for item in rows),
                    sheet_name=self._default_name or "Sheet1",
                )
            else:
                count = export_csv(path, self._columns, rows)
        except (OSError, ValueError) as exc:
            messagebox.showerror("导出失败", str(exc), parent=self.winfo_toplevel())
            return
        self._note_var.set(f"已导出 {count} 条到 {path}")

    def _row_text(self, item: Dict[str, Any]) -> str:
        return "\n".join(
            f"{name}: {format_cell(item.get(name, ''))}" for name in self._columns
        )

    def _copy_text(self, text: str) -> None:
        self.clipboard_clear()
        self.clipboard_append(text)
        self._note_var.set("已复制到剪贴板")

    def _clear_clicked(self) -> None:
        self.clear()
        if self._on_clear is not None:
            self._on_clear()


class SourceDetailDialog(tk.Toplevel):
    """双击某一行时弹出的详情窗口：所有字段完整展示，可一键复制。"""

    def __init__(
        self,
        master: tk.Misc,
        item: Dict[str, Any],
        columns: Sequence[str],
    ) -> None:
        super().__init__(master)
        self.title("条目详情")
        self.configure(bg=BG)
        self.geometry("660x460")
        self.minsize(520, 360)
        self.transient(master)
        style_window(self)

        outer = tk.Frame(self, bg=BG, padx=DIALOG_X, pady=DIALOG_Y)
        outer.pack(fill="both", expand=True)
        wrap = card(outer)
        wrap.pack(fill="both", expand=True)

        header = tk.Frame(wrap, bg=CARD)
        header.pack(fill="x", padx=CARD_X, pady=(14, 10))
        section_label(header, "条目详情", "DETAIL").pack(side="left")
        copy_btn = link_button(header, "复制全部", lambda: self._copy())
        copy_btn.pack(side="right")

        body = tk.Text(
            wrap,
            wrap="word",
            relief="flat",
            bd=0,
            padx=14,
            pady=12,
            bg=INPUT_BG,
            fg=TEXT,
            font=FONT_MONO,
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        body.pack(fill="both", expand=True, padx=CARD_X, pady=(0, 12))

        footer = tk.Frame(wrap, bg=CARD)
        footer.pack(fill="x", padx=CARD_X, pady=(0, 14))
        secondary_button(footer, "关闭", lambda: self.destroy()).pack(side="right")

        lines = []
        for name in columns:
            lines.append(f"{name}:")
            value = item.get(name, "")
            if isinstance(value, (list, tuple)):
                value = "\n".join(f"  - {part}" for part in value)
            elif isinstance(value, dict):
                value = json.dumps(value, ensure_ascii=False, indent=2)
            lines.append(f"  {value}")
            lines.append("")
        body.insert("1.0", "\n".join(lines).rstrip())
        body.configure(state="disabled")
        self._text = "\n".join(
            f"{name}: {format_cell(item.get(name, ''))}" for name in columns
        )
        self.focus_set()
        self.bind("<Escape>", lambda _e: self.destroy())
        animate_window(self)

    def _copy(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self._text)
