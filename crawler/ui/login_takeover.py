"""人工接管登录窗口：验证码 / 手机验证时，把浏览器交给本人完成，再存会话。

为什么单独做一个窗口
--------------------
自动登录能处理普通表单，但验证码、短信验证、扫码这些必须人来。这里不碰
验证码本身，只做三件事：打开可见浏览器、告诉你「登录好了点这里」、把
完成后的 Cookie + localStorage 存进当前账号。

用法（账号窗口点「人工接管」或自动登录提示需要验证时自动弹出）::

    LoginTakeoverDialog(self, site, state_path(base_dir, key, name),
                        on_success=self._on_takeover_done)
"""

from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from ..account_login import (
    AccountLoginError,
    LoginTakeoverCancelled,
    takeover_login,
)
from ..config import SiteConfig
from .theme import (
    BG,
    CARD,
    CARD_X,
    CARD_Y,
    FAINT,
    FONT_SMALL,
    MUTED,
    TEXT,
    WARN,
    DIALOG_X,
    DIALOG_Y,
    style_window,
)
from .widgets import card, ghost_button, primary_button


class LoginTakeoverDialog(tk.Toplevel):
    """打开可见浏览器，等本人完成登录；点「我已完成登录」立即保存。"""

    def __init__(
        self,
        master: tk.Misc,
        site: SiteConfig,
        state_file: Path,
        *,
        url: str = "",
        timeout: float = 300.0,
        on_success: Optional[Callable[[Dict[str, Any]], None]] = None,
        on_close: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(master)
        self._site = site
        self._state_file = Path(state_file)
        self._url = url
        self._timeout = max(30.0, float(timeout))
        self._on_success = on_success
        self._on_close = on_close
        self._done_event = threading.Event()
        self._cancel_event = threading.Event()
        self._result: Dict[str, Any] = {}

        self.title(f"人工接管登录 · {site.key}")
        self.configure(bg=BG)
        self.geometry("560x300")
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        style_window(self)
        self.protocol("WM_DELETE_WINDOW", self._cancel)

        outer = tk.Frame(self, bg=BG, padx=DIALOG_X, pady=DIALOG_Y)
        outer.pack(fill="both", expand=True)
        wrap = card(outer)
        wrap.pack(fill="both", expand=True)
        shell = tk.Frame(wrap, bg=CARD)
        shell.pack(fill="both", expand=True, padx=CARD_X, pady=CARD_Y)

        tk.Label(
            shell,
            text="浏览器已经打开，请在里面完成登录",
            font=("Microsoft YaHei UI", 12, "bold"),
            fg=TEXT,
            bg=CARD,
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            shell,
            text=(
                "验证码 / 短信 / 扫码都在那个浏览器窗口里完成，程序不读取、不识别。\n"
                "登录成功后会自动保存这份账号的 Cookie；如果页面没跳转，"
                "完成后点下面的「我已完成登录」。"
            ),
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            anchor="w",
            justify="left",
        ).pack(fill="x", pady=(8, 0))

        self._status_var = tk.StringVar(value="正在打开浏览器…")
        tk.Label(
            shell,
            textvariable=self._status_var,
            font=FONT_SMALL,
            fg=WARN,
            bg=CARD,
            anchor="w",
            justify="left",
            wraplength=460,
        ).pack(fill="x", pady=(14, 0))

        footer = tk.Frame(shell, bg=CARD)
        footer.pack(fill="x", side="bottom", pady=(14, 0))
        self._done_btn = primary_button(footer, "我已完成登录", self._mark_done)
        self._done_btn.pack(side="left")
        self._cancel_btn = ghost_button(footer, "取消", self._cancel)
        self._cancel_btn.pack(side="left", padx=(10, 0))
        tk.Label(
            footer,
            text=f"最多等 {self._timeout:.0f} 秒",
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
        ).pack(side="right")

        self.grab_set()
        threading.Thread(target=self._worker, daemon=True).start()
        self.after(400, self._poll)

    # ----- 后台线程 -----

    def _worker(self) -> None:
        try:
            self._result["ok"] = takeover_login(
                self._site,
                state_file=self._state_file,
                url=self._url,
                timeout=self._timeout,
                done_event=self._done_event,
                cancel_event=self._cancel_event,
            )
        except LoginTakeoverCancelled as exc:
            self._result["cancelled"] = str(exc)
        except (AccountLoginError, OSError) as exc:
            self._result["error"] = str(exc)
        finally:
            self._result["done"] = True

    def _poll(self) -> None:
        if not self._result.get("done"):
            self.after(400, self._poll)
            return
        if self._result.get("ok"):
            info = self._result["ok"]
            self._status_var.set(
                f"登录成功：已保存 {info['cookies']} 条 Cookie（DPAPI 加密）。"
            )
            self._set_buttons("disabled")
            if self._on_success is not None:
                self._on_success(info)
            self.after(900, self._finish)
            return
        if self._result.get("cancelled"):
            self._status_var.set("已取消，账号没有更新。")
            self.after(400, self._finish)
            return
        self._status_var.set(f"登录失败：{self._result.get('error', '未知错误')}")
        self._set_buttons("normal")

    # ----- 按钮 -----

    def _set_buttons(self, state: str) -> None:
        for button in (self._done_btn, self._cancel_btn):
            try:
                button.configure(state=state)
            except tk.TclError:
                pass

    def _mark_done(self) -> None:
        self._done_event.set()
        self._status_var.set("正在保存登录态…")

    def _cancel(self) -> None:
        self._cancel_event.set()
        self._status_var.set("正在取消…")

    def _finish(self) -> None:
        try:
            self.destroy()
        except tk.TclError:
            pass
        if self._on_close is not None:
            self._on_close()
