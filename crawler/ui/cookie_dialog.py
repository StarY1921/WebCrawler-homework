"""登录态明细窗口：查看全部 Cookie（默认打码），可复制 Cookie 头。"""

from __future__ import annotations

import tkinter as tk
import time
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any, Dict, List

from ..config import SiteConfig
from .theme import (
    BG,
    CARD,
    CARD_X,
    CARD_Y,
    FAINT,
    FONT_CODE,
    FONT_SMALL,
    MUTED,
    WARN,
    DIALOG_X,
    DIALOG_Y,
    style_window,
)
from .widgets import card, ghost_button, scrollbar, section_label


def _mask(value: Any) -> str:
    text = str(value or "")
    if not text:
        return ""
    if len(text) <= 4:
        return "***"
    return "***" + text[-4:]


def _expiry(value: Any) -> str:
    try:
        if value in (None, "", -1, 0):
            return "会话"
        stamp = float(value)
        if stamp <= 0:
            return "会话"
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(stamp))
    except (TypeError, ValueError, OSError):
        return str(value)


def _flags(cookie: Dict[str, Any]) -> str:
    items = []
    if cookie.get("httpOnly"):
        items.append("HttpOnly")
    if cookie.get("secure"):
        items.append("Secure")
    same_site = str(cookie.get("sameSite") or "")
    if same_site:
        items.append(same_site)
    return ",".join(items)


class CookieDialog(tk.Toplevel):
    """只读查看器：值默认打码，点「显示值」才展开。"""

    def __init__(
        self,
        master: tk.Misc,
        site: SiteConfig,
        path: Path,
        cookies: List[Dict[str, Any]],
        origins: List[Dict[str, Any]],
        *,
        encrypted: bool,
    ) -> None:
        super().__init__(master)
        self.title("登录态明细")
        self.configure(bg=BG)
        self.geometry("880x580")
        self.minsize(760, 480)
        self.transient(master.winfo_toplevel())
        self.grab_set()
        style_window(self)
        self._site = site
        self._path = Path(path)
        self._cookies = list(cookies)
        self._origins = list(origins)
        self._encrypted = bool(encrypted)
        self._show_values = False
        self._status_var = tk.StringVar(value="")

        outer = tk.Frame(self, bg=BG, padx=DIALOG_X, pady=DIALOG_Y)
        outer.pack(fill="both", expand=True)
        wrap = card(outer)
        wrap.pack(fill="both", expand=True)
        shell = tk.Frame(wrap, bg=CARD)
        shell.pack(fill="both", expand=True, padx=CARD_X, pady=CARD_Y)

        head = tk.Frame(shell, bg=CARD)
        head.pack(fill="x")
        section_label(head, "登录态明细", "AUTH COOKIES").pack(side="left")
        tk.Label(
            head, text=f"{site.key} · {'已加密' if encrypted else '明文'}",
            font=FONT_SMALL, fg=FAINT, bg=CARD,
        ).pack(side="right")

        tk.Label(
            shell, text=str(self._path), font=FONT_CODE, fg=MUTED, bg=CARD,
            anchor="w",
        ).pack(fill="x", pady=(4, 2))
        tk.Label(
            shell,
            text=(
                f"共 {len(cookies)} 条 Cookie；"
                f"localStorage：{len(origins)} 个 origin。"
                "值默认打码，确认环境安全后再显示。"
            ),
            font=FONT_SMALL, fg=MUTED, bg=CARD, anchor="w",
        ).pack(fill="x", pady=(0, 8))

        table = tk.Frame(shell, bg=CARD)
        table.pack(fill="both", expand=True)
        columns = ("name", "value", "domain", "path", "expires", "flags")
        self._tree = ttk.Treeview(
            table,
            columns=columns,
            show="headings",
            style="Preview.Treeview",
            height=14,
        )
        headings = {
            "name": ("名称", 130),
            "value": ("值", 220),
            "domain": ("域", 190),
            "path": ("路径", 70),
            "expires": ("过期", 150),
            "flags": ("属性", 110),
        }
        for name, (title, width) in headings.items():
            self._tree.heading(name, text=title)
            self._tree.column(name, width=width, minwidth=50, stretch=True)
        bar = scrollbar(table, self._tree.yview)
        self._tree.configure(yscrollcommand=bar.set)
        self._tree.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")

        if self._origins:
            origin_text = "；".join(
                f"{item.get('origin', '')}（{len(item.get('localStorage') or [])} 项）"
                for item in self._origins
            )
            tk.Label(
                shell, text=f"localStorage：{origin_text}",
                font=FONT_SMALL, fg=FAINT, bg=CARD, anchor="w",
                wraplength=780, justify="left",
            ).pack(fill="x", pady=(6, 0))

        footer = tk.Frame(shell, bg=CARD)
        footer.pack(fill="x", pady=(10, 0))
        self._show_btn = ghost_button(
            footer,
            "显示值",
            self._toggle_values,
        )
        self._show_btn.pack(side="left")
        ghost_button(footer, "复制 Cookie 头", self._copy_header).pack(
            side="left", padx=(10, 0)
        )
        ghost_button(footer, "关闭", self.destroy).pack(side="right")
        tk.Label(
            footer, textvariable=self._status_var, font=FONT_SMALL, fg=WARN,
            bg=CARD, anchor="w",
        ).pack(side="left", padx=(12, 8), fill="x", expand=True)

        self._populate()

        self.bind("<Escape>", lambda _event: self.destroy())

    def _populate(self) -> None:
        for item in self._tree.get_children():
            self._tree.delete(item)
        for cookie in self._cookies:
            value = str(cookie.get("value", ""))
            self._tree.insert(
                "",
                "end",
                values=(
                    str(cookie.get("name", "")),
                    value if self._show_values else _mask(value),
                    str(cookie.get("domain", "")),
                    str(cookie.get("path", "")),
                    _expiry(cookie.get("expires")),
                    _flags(cookie),
                ),
            )
        self._show_btn.configure(text="隐藏值" if self._show_values else "显示值")

    def _toggle_values(self) -> None:
        self._show_values = not self._show_values
        self._populate()
        self._status_var.set(
            "已显示明文，注意屏幕截图 / 共享" if self._show_values else ""
        )

    def _copy_header(self) -> None:
        header = "; ".join(
            f"{cookie.get('name')}={cookie.get('value', '')}"
            for cookie in self._cookies
            if cookie.get("name")
        )
        if not header:
            messagebox.showinfo("没有 Cookie", "当前登录态没有可复制的 Cookie。", parent=self)
            return
        self.clipboard_clear()
        self.clipboard_append(header)
        self._status_var.set("已复制 Cookie 头（含明文，勿外发）")
