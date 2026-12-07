"""网址一键抓：粘贴列表页地址 → 自动识别候选 → 选一个直接抓或保存为站点。

只解决最高频的“我没有站点配置，但想马上抓一页”场景：
不需要填表、不需要记选择器，识别结果来自 `crawler/autodetect.py`。
"""

from __future__ import annotations

import queue
import re
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any, Callable, Dict, Optional, Sequence
from urllib.parse import urlparse

from ..autodetect import Candidate, DetectionResult, detect_from_url
from ..config import SiteConfig, load_config
from .editor import AutoDetectDialog, write_yaml_doc
from .motion import animate_window
from .theme import (
    ACCENT,
    BG,
    CARD,
    CARD_X,
    CARD_Y,
    ERROR,
    FAINT,
    FONT,
    FONT_SMALL,
    MUTED,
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

_KEY_RE = re.compile(r"[^a-z0-9]+")


def normalize_url(raw: str) -> str:
    """只接受 http/https；返回去空白后的地址，空串表示不合法。"""
    text = str(raw or "").strip()
    if not text.lower().startswith(("http://", "https://")):
        return ""
    return text


def make_quick_key(host: str, existing: Sequence[str]) -> str:
    """由域名生成合法站点 key，冲突时追加序号；总长不超过 32。"""
    raw = str(host or "").strip().lower()
    host_part = _KEY_RE.sub("_", raw).strip("_")
    base = ("quick_" + host_part).rstrip("_") if host_part else "quick_site"
    base = base[:32]
    used = set(existing)
    if base not in used:
        return base
    index = 2
    while True:
        suffix = f"_{index}"
        candidate = base[: 32 - len(suffix)].rstrip("_") + suffix
        if candidate not in used:
            return candidate
        index += 1


def build_site_dict(
    *,
    key: str,
    url: str,
    title: str,
    candidate: Candidate,
    next_selector: Optional[str],
    pages: int,
    render: bool,
) -> Dict[str, Any]:
    """把识别候选变成可直接加载的站点字典。"""
    fields = dict(candidate.fields or {})
    unique_by: list[str] = []
    if "link" in fields:
        unique_by = ["link"]
    elif "title" in fields:
        unique_by = ["title"]

    site: Dict[str, Any] = {
        "name": (str(title or "").strip() or urlparse(url).netloc or key)[:60],
        "start_urls": [url],
        "list": {"container": candidate.container, "fields": fields},
        "max_pages": max(1, int(pages or 1)),
        "delay": 1.0,
        "jitter": 0.3,
        "timeout": 20,
        "retries": 2,
        "respect_robots": True,
        "output": f"data/{key}",
    }
    if unique_by:
        site["unique_by"] = unique_by
    if next_selector:
        site["next"] = {"selector": next_selector, "attr": "href"}
    if render:
        site["render"] = True
    return site


def site_config_from_dict(
    key: str,
    site: Dict[str, Any],
    defaults: Optional[Dict[str, Any]] = None,
) -> SiteConfig:
    """通过一份临时 YAML 走正式校验，返回内存里的 SiteConfig。"""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "sites.yaml"
        write_yaml_doc(path, {"defaults": defaults or {}, "sites": {key: site}})
        return load_config(path).get(key)


class QuickCrawlDialog(tk.Toplevel):
    """极简 URL 输入；识别完成后复用 AutoDetectDialog 选候选。"""

    def __init__(
        self,
        master: tk.Misc,
        on_ready: Callable[[Dict[str, Any]], None],
    ) -> None:
        super().__init__(master)
        self._on_ready = on_ready
        self._result: Optional[DetectionResult] = None
        self._pages = 1
        self._save = False
        self._render = False
        self._detecting = False
        self._detect_queue: queue.Queue = queue.Queue()

        self.title("网址一键抓")
        self.configure(bg=BG)
        self.geometry("720x420")
        self.minsize(640, 380)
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
        section_label(head, "网址一键抓", "QUICK").pack(side="left")
        tk.Label(
            head,
            text="不用先建站点",
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
        ).pack(side="left", padx=(10, 0))

        tk.Label(
            shell,
            text="粘贴一个列表页地址，程序只读取这一次页面并识别列表结构；"
            "选中候选后直接开始抓取。",
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            anchor="w",
            justify="left",
            wraplength=620,
        ).pack(fill="x", pady=(6, 10))

        self.url_var = tk.StringVar()
        entry = ttk.Entry(shell, textvariable=self.url_var, font=FONT)
        entry.pack(fill="x", ipady=2)
        entry.bind("<Return>", lambda _e: self._detect())
        self.after(80, entry.focus_set)

        options = tk.Frame(shell, bg=CARD)
        options.pack(fill="x", pady=(10, 0))
        tk.Label(
            options, text="最多页数", font=FONT_SMALL, fg=MUTED, bg=CARD
        ).pack(side="left")
        self.pages_var = tk.StringVar(value="1")
        ttk.Spinbox(
            options, from_=1, to=9999, width=5, textvariable=self.pages_var,
            font=FONT,
        ).pack(side="left", padx=(6, 18))

        self.save_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            options, text="保存为站点（下次可直接选）", variable=self.save_var
        ).pack(side="left", padx=(0, 16))

        self.render_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            options, text="页面由 JS 渲染（较慢）", variable=self.render_var
        ).pack(side="left")

        self.status_var = tk.StringVar(value="")
        self.status_label = tk.Label(
            shell,
            textvariable=self.status_var,
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            anchor="w",
            justify="left",
            wraplength=620,
        )
        self.status_label.pack(fill="x", pady=(12, 0))

        hairline(shell).pack(fill="x", pady=(12, 10))

        tips = tk.Frame(shell, bg=CARD)
        tips.pack(fill="x")
        tk.Label(
            tips,
            text="识别是启发式的：先看样例和命中条数，确认是要的那一组再抓。"
            "页面没有重复结构时，可勾选「JS 渲染」后重试。",
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
            anchor="w",
            justify="left",
            wraplength=620,
        ).pack(fill="x")

        footer = tk.Frame(shell, bg=CARD)
        footer.pack(fill="x", pady=(14, 0))
        self._detect_btn = primary_button(footer, "识别并选择", self._detect)
        self._detect_btn.pack(side="right")
        secondary_button(footer, "取消", self.destroy).pack(
            side="right", padx=(0, 10)
        )

        self.bind("<Escape>", lambda _e: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        animate_window(self)

    # ------------------------------------------------------------------
    # 识别
    # ------------------------------------------------------------------

    def _set_status(self, text: str, *, color: str = MUTED) -> None:
        self.status_var.set(text)
        self.status_label.configure(fg=color)

    def _detect(self) -> None:
        url = normalize_url(self.url_var.get())
        if not url:
            messagebox.showinfo(
                "先填网址",
                "请粘贴一个以 http:// 或 https:// 开头的列表页地址。",
                parent=self,
            )
            self.url_var.set(str(self.url_var.get()).strip())
            return

        try:
            pages = int(self.pages_var.get().strip() or 1)
        except ValueError:
            pages = 1
        pages = max(1, min(9999, pages))
        self._pages = pages
        self._save = bool(self.save_var.get())
        self._render = bool(self.render_var.get())
        if self._detecting:
            return
        self._detecting = True
        self._detect_btn.configure(state="disabled")
        self._set_status("正在读取页面并识别列表结构…（界面可继续操作）", color=ACCENT)
        self.configure(cursor="watch")

        render = self._render

        def work() -> None:
            try:
                result = detect_from_url(
                    url,
                    respect_robots=True,
                    timeout=20.0,
                    delay=1.0,
                    render=render,
                )
                self._detect_queue.put(("ok", result))
            except Exception as exc:  # noqa: BLE001 - FetchError 已带可读信息
                self._detect_queue.put(("error", str(exc)))

        threading.Thread(target=work, name="quick-detect", daemon=True).start()
        self.after(100, self._poll_detection)

    def _poll_detection(self) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        try:
            status, payload = self._detect_queue.get_nowait()
        except queue.Empty:
            if self._detecting:
                self.after(100, self._poll_detection)
            return

        self._detecting = False
        self.configure(cursor="")
        self._detect_btn.configure(state="normal")
        if status == "error":
            self._set_status(f"识别失败：{payload}", color=ERROR)
            messagebox.showerror("识别失败", str(payload), parent=self)
            return
        self._handle_result(payload)

    def _handle_result(self, result: DetectionResult) -> None:
        if not result.candidates:
            self._set_status("没有识别到重复的列表结构。", color=MUTED)
            messagebox.showinfo(
                "没识别到列表",
                "页面里没有明显的重复结构。\n\n"
                "常见原因：\n"
                "· 列表由 JS 渲染，静态 HTML 里没有数据\n"
                "· 每条数据没有统一的外层标签\n\n"
                "可以勾选「页面由 JS 渲染」后再试。",
                parent=self,
            )
            return

        self._result = result
        self._set_status(
            f"识别到 {len(result.candidates)} 个候选，请选择要抓的那一组。",
            color=ACCENT,
        )
        AutoDetectDialog(
            self,
            result,
            self._picked,
            heading="选择列表结构",
            hint="选中一个候选后，会直接用它的容器与字段开始抓取；样例来自当前页面。",
            primary_label="用这个结构抓取",
        )

    def _picked(self, candidate: Candidate, next_selector: Optional[str]) -> None:
        if self._result is None:
            return
        payload = {
            "url": self._result.final_url or self._result.url or normalize_url(self.url_var.get()),
            "title": self._result.page_title,
            "candidate": candidate,
            "next_selector": next_selector,
            "pages": self._pages,
            "save": self._save,
            "render": self._render,
        }
        # 等 AutoDetectDialog 自己关闭后再回调，避免先销毁父窗口
        self.after(40, lambda: self._finish(payload))

    def _finish(self, payload: Dict[str, Any]) -> None:
        self.destroy()
        self._on_ready(payload)
