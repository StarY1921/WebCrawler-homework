"""账号管理窗口：导入 Cookie / 账号密码，设为主账号，立即自动登录。

密码只写进加密账号文件，不回显、不写日志；自动登录遇到验证码会提示
去用浏览器登录助手完成。
"""

from __future__ import annotations

import logging
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any, Callable, Dict, Optional

from ..account_login import AccountLoginError, LoginNeedsHuman, auto_login
from ..accounts import (
    AccountError,
    delete_account,
    import_account,
    list_accounts,
    load_account,
    set_primary,
    state_path,
)
from ..config import SiteConfig
from .login_takeover import LoginTakeoverDialog
from .theme import (
    BG,
    CARD,
    CARD_2,
    CARD_X,
    CARD_Y,
    ERROR,
    FAINT,
    FONT,
    FONT_SMALL,
    MUTED,
    OK,
    TEXT,
    WARN,
    DIALOG_X,
    DIALOG_Y,
    style_window,
)
from .widgets import (
    card,
    ghost_button,
    primary_button,
    scrollbar,
    secondary_button,
    section_label,
)


class AccountDialog(tk.Toplevel):
    """一个站点一张账号表；所有写操作立即落盘。"""

    def __init__(
        self,
        master: tk.Misc,
        site: SiteConfig,
        base_dir: Path,
        on_changed: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(master)
        self._site = site
        self._base_dir = Path(base_dir)
        self._on_changed = on_changed
        self._logger = logging.getLogger("crawler")
        self._busy = False

        self.title(f"账号 · {site.key}")
        self.configure(bg=BG)
        self.geometry("900x640")
        self.minsize(780, 520)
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
        section_label(head, "站点账号", "ACCOUNTS").pack(side="left")
        tk.Label(
            head,
            text=f"{site.key} · 密码与 Cookie 均用本机 DPAPI 加密",
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
        ).pack(side="right")

        table = tk.Frame(shell, bg=CARD)
        table.pack(fill="both", expand=True, pady=(8, 8))
        columns = ("primary", "name", "user", "password", "cookies")
        self._tree = ttk.Treeview(
            table,
            columns=columns,
            show="headings",
            style="Preview.Treeview",
            height=7,
        )
        headings = {
            "primary": ("主", 42),
            "name": ("账号", 170),
            "user": ("用户名", 180),
            "password": ("密码", 70),
            "cookies": ("Cookie", 180),
        }
        for key, (title, width) in headings.items():
            self._tree.heading(key, text=title)
            self._tree.column(key, width=width, minwidth=40, stretch=True)
        bar = scrollbar(table, self._tree.yview)
        self._tree.configure(yscrollcommand=bar.set)
        self._tree.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")

        form = tk.Frame(shell, bg=CARD)
        form.pack(fill="x", pady=(4, 0))
        self._name_var = tk.StringVar()
        self._user_var = tk.StringVar()
        self._pass_var = tk.StringVar()
        self._note_var = tk.StringVar()
        self._form_row(form, "账号名", self._name_var)
        self._form_row(form, "用户名", self._user_var)
        self._form_row(form, "密码", self._pass_var, show="*")
        self._form_row(form, "备注", self._note_var)

        tk.Label(
            form,
            text="Cookie（可选）：粘贴浏览器里的 Cookie 头或 storage_state JSON",
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            anchor="w",
        ).pack(fill="x", pady=(6, 2))
        self._cookie_text = tk.Text(
            form,
            height=3,
            font=FONT_SMALL,
            bg=CARD_2,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=CARD_2,
            wrap="word",
        )
        self._cookie_text.pack(fill="x")

        footer = tk.Frame(shell, bg=CARD)
        footer.pack(fill="x", pady=(10, 0))
        primary_button(footer, "导入 / 保存", self._import).pack(side="left")
        secondary_button(footer, "自动登录", self._auto_login).pack(
            side="left", padx=(8, 0)
        )
        secondary_button(footer, "人工接管", self._takeover_clicked).pack(
            side="left", padx=(8, 0)
        )
        ghost_button(footer, "设为主账号", self._make_primary).pack(
            side="left", padx=(14, 0)
        )
        ghost_button(footer, "删除", self._delete).pack(side="left", padx=(10, 0))
        ghost_button(footer, "关闭", self.destroy).pack(side="right")

        self._status_var = tk.StringVar(value="")
        tk.Label(
            shell,
            textvariable=self._status_var,
            font=FONT_SMALL,
            fg=WARN,
            bg=CARD,
            anchor="w",
            justify="left",
        ).pack(fill="x", pady=(8, 0))

        self._refresh()
        self.bind("<Escape>", lambda _e: self.destroy())

    # ----- 表单 -----

    def _form_row(
        self,
        parent: tk.Frame,
        label: str,
        var: tk.StringVar,
        *,
        show: str = "",
    ) -> None:
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", pady=2)
        tk.Label(
            row, text=label, font=FONT_SMALL, fg=MUTED, bg=CARD, width=8,
            anchor="w",
        ).pack(side="left")
        ttk.Entry(
            row, textvariable=var, font=FONT, show=show,
        ).pack(side="left", fill="x", expand=True)

    # ----- 数据 -----

    def _refresh(self) -> None:
        for item in self._tree.get_children():
            self._tree.delete(item)
        for info in list_accounts(self._base_dir, self._site.key):
            state = "可用" if info.state_exists and not info.state.get("error") else "未登录"
            if info.state.get("error"):
                state = "损坏"
            cookies = f"{info.cookies} 条 · {state}"
            self._tree.insert(
                "",
                "end",
                values=(
                    "*" if info.primary else "",
                    info.name,
                    info.username,
                    "已保存" if info.has_password else "—",
                    cookies,
                ),
            )
        if not self._tree.get_children():
            self._status_var.set("还没有账号：填账号名 + Cookie 或用户名/密码后点「导入 / 保存」。")

    def _selected_name(self) -> str:
        selection = self._tree.selection()
        if not selection:
            return ""
        values = self._tree.item(selection[0], "values")
        return str(values[1]) if len(values) > 1 else ""

    def _set_status(self, text: str, color: str = WARN) -> None:
        self._status_var.set(text)

    def _notify(self) -> None:
        if self._on_changed is not None:
            self._on_changed()

    # ----- 操作 -----

    def _import(self) -> None:
        name = self._name_var.get().strip()
        if not name:
            self._set_status("先填账号名。")
            return
        cookie_text = self._cookie_text.get("1.0", "end").strip()
        username = self._user_var.get().strip()
        password = self._pass_var.get()
        if not cookie_text and not (username and password):
            self._set_status("至少填 Cookie，或用户名 + 密码。")
            return
        try:
            summary = import_account(
                self._base_dir,
                self._site.key,
                name,
                username=username,
                password=password,
                note=self._note_var.get().strip(),
                url=self._site.entry_url,
                cookie_text=cookie_text,
                make_primary=not bool(self._tree.get_children()),
            )
        except AccountError as exc:
            self._set_status(f"导入失败：{exc}")
            return
        self._cookie_text.delete("1.0", "end")
        self._pass_var.set("")
        self._refresh()
        self._notify()
        self._set_status(
            f"已保存 {summary['name']}：Cookie {summary['cookies']} 条"
            + ("，密码已加密保存" if summary["has_password"] else "")
        )

    def _account(self, name: str) -> Optional[Dict[str, Any]]:
        if not name:
            self._set_status("先在列表里选一个账号。")
            return None
        try:
            account = load_account(self._base_dir, self._site.key, name)
        except AccountError as exc:
            self._set_status(str(exc))
            return None
        if account is None:
            self._set_status(f"账号不存在：{name}")
        return account

    def _auto_login(self) -> None:
        name = self._selected_name() or self._name_var.get().strip()
        account = self._account(name)
        if account is None:
            return
        username = str(account.get("username") or "")
        password = str(account.get("password") or "")
        if not username or not password:
            self._set_status("这个账号没有保存密码，无法自动登录；请重新导入。")
            return
        if self._site.login is None:
            self._set_status(
                "站点没有配置 login 规则（url / username / password 选择器）。"
            )
            return
        self._set_status("正在自动登录…（遇到验证码会停下）")
        self._busy = True
        self._pending_name = name
        result: Dict[str, Any] = {}

        def worker() -> None:
            try:
                result["ok"] = auto_login(
                    self._site,
                    username=username,
                    password=password,
                    state_file=state_path(self._base_dir, self._site.key, name),
                    logger=self._logger,
                )
            except LoginNeedsHuman as exc:
                result["need_human"] = str(exc)
            except (AccountLoginError, OSError) as exc:
                result["error"] = str(exc)
            finally:
                result["done"] = True

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        self.after(300, lambda: self._poll_login(thread, result))

    def _poll_login(self, thread: threading.Thread, result: Dict[str, Any]) -> None:
        if thread.is_alive():
            self.after(300, lambda: self._poll_login(thread, result))
            return
        self._busy = False
        name = getattr(self, "_pending_name", "") or self._selected_name()
        if result.get("ok"):
            self._refresh()
            self._notify()
            self._set_status(
                f"登录成功：{result['ok']['cookies']} 条 Cookie，已加密保存。",
                OK,
            )
        elif result.get("need_human"):
            message = str(result["need_human"])
            self._set_status(f"需要人工验证：{message}", WARN)
            if messagebox.askyesno(
                "需要人工完成验证",
                f"{message}\n\n现在打开浏览器人工接管吗？"
                "在浏览器里完成验证码 / 手机验证后，程序会把这份账号的 Cookie 存下来。",
                parent=self,
            ):
                self._takeover(name)
        else:
            self._set_status(f"自动登录失败：{result.get('error', '未知错误')}", ERROR)

    # ----- 人工接管 -----

    def _takeover_clicked(self) -> None:
        name = self._selected_name() or self._name_var.get().strip()
        if name and self._account(name) is not None:
            self._takeover(name)

    def _takeover(self, name: str) -> None:
        if self._site.login is None:
            self._set_status(
                "站点没有配置 login 规则；可以先用 crawler login 登录，再导入 Cookie。"
            )
            return
        self._set_status("已打开浏览器窗口，请在窗口里完成登录 / 验证码…", WARN)
        LoginTakeoverDialog(
            self,
            self._site,
            state_path(self._base_dir, self._site.key, name),
            url=self._site.login.url,
            on_success=lambda info: self._after_takeover(name, info),
            on_close=self._regain_grab,
        )

    def _after_takeover(self, name: str, info: Dict[str, Any]) -> None:
        self._refresh()
        self._notify()
        self._set_status(
            f"{name} 登录成功：{info['cookies']} 条 Cookie，已加密保存到账号。", OK
        )

    def _regain_grab(self) -> None:
        try:
            self.grab_set()
        except tk.TclError:
            pass

    def _make_primary(self) -> None:
        name = self._selected_name()
        if not name:
            self._set_status("先在列表里选一个账号。")
            return
        try:
            set_primary(self._base_dir, self._site.key, name)
        except AccountError as exc:
            self._set_status(str(exc))
            return
        self._refresh()
        self._notify()
        self._set_status(f"已把 {name} 设为主账号。")

    def _delete(self) -> None:
        name = self._selected_name()
        if not name:
            self._set_status("先在列表里选一个账号。")
            return
        if not messagebox.askyesno(
            "删除账号", f"删除账号「{name}」及其登录态文件？", parent=self
        ):
            return
        delete_account(self._base_dir, self._site.key, name)
        self._refresh()
        self._notify()
        self._set_status(f"已删除 {name}。")
