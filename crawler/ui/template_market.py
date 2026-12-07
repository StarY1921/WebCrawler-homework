"""站点模板市场：浏览内置 / 用户模板，一键加到 sites.yaml。

模板只含站点配置（选择器、翻页、请求方式等），不含账号、登录态和抓取结果；
添加前会完整校验，坏模板不会写进配置。用户导入的模板存
``data/templates``，同名 id 覆盖内置模板。

离线站点包是带样本页面的 zip（站点配置 + HTML/JSON + 说明）。导入后站点和
样本一起装好，抓取读本地文件，不访问原网站。
"""

from __future__ import annotations

import os
import subprocess
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog
from typing import Callable, List, Optional

from ..config import ConfigError, load_config
from ..site_pack import SitePackError, export_site_pack, import_site_pack
from ..templates import (
    Template,
    TemplateError,
    categories,
    filter_templates,
    import_template_source,
    install_template,
    load_templates,
    template_to_yaml,
    user_dir,
)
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
    section_label,
)


class TemplateMarketDialog(tk.Toplevel):
    """左侧模板列表，右侧详情与 YAML 预览；添加后回调通知主界面刷新站点。"""

    def __init__(
        self,
        master: tk.Misc,
        base_dir: str | Path,
        config_path: str | Path,
        *,
        on_added: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__(master)
        self._base_dir = Path(base_dir)
        self._config_path = Path(config_path)
        self._on_added = on_added
        self._templates: List[Template] = []
        self._shown: List[Template] = []

        self.title("站点模板市场")
        self.configure(bg=BG)
        self.geometry("960x620")
        self.minsize(820, 480)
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
        section_label(head, "站点模板市场", "TEMPLATES").pack(side="left")
        self._count_var = tk.StringVar(value="")
        tk.Label(
            head,
            textvariable=self._count_var,
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
        ).pack(side="right")

        filter_row = tk.Frame(shell, bg=CARD)
        filter_row.pack(fill="x", pady=(8, 6))
        tk.Label(
            filter_row, text="搜索", font=FONT_SMALL, fg=MUTED, bg=CARD
        ).pack(side="left")
        self._query_var = tk.StringVar()
        entry = tk.Entry(
            filter_row,
            textvariable=self._query_var,
            font=FONT_SMALL,
            bg=INPUT_BG,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        entry.pack(side="left", fill="x", expand=True, padx=(6, 10))
        entry.bind("<KeyRelease>", lambda _e: self._refresh_list())
        tk.Label(
            filter_row, text="分类", font=FONT_SMALL, fg=MUTED, bg=CARD
        ).pack(side="left")
        self._category_var = tk.StringVar(value="全部")
        self._category_box = tk.OptionMenu(
            filter_row, self._category_var, "全部"
        )
        self._category_box.configure(
            font=FONT_SMALL, bg=INPUT_BG, fg=TEXT, relief="flat",
            highlightthickness=0, activebackground=CARD,
        )
        self._category_box.pack(side="left", padx=(6, 0))

        body = tk.Frame(shell, bg=CARD)
        body.pack(fill="both", expand=True, pady=(4, 8))

        left = tk.Frame(body, bg=CARD, width=260)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        list_wrap = tk.Frame(left, bg=CARD)
        list_wrap.pack(fill="both", expand=True)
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
        )
        bar = scrollbar(list_wrap, self._listbox.yview)
        self._listbox.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self._listbox.pack(side="left", fill="both", expand=True)
        self._listbox.bind("<<ListboxSelect>>", self._on_select)

        right = tk.Frame(body, bg=CARD)
        right.pack(side="left", fill="both", expand=True, padx=(14, 0))
        self._title_var = tk.StringVar(value="选择一个模板查看详情")
        tk.Label(
            right,
            textvariable=self._title_var,
            font=("Microsoft YaHei UI", 12, "bold"),
            fg=TEXT,
            bg=CARD,
            anchor="w",
        ).pack(fill="x")
        self._meta_var = tk.StringVar(value="")
        tk.Label(
            right,
            textvariable=self._meta_var,
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            anchor="w",
            justify="left",
        ).pack(fill="x", pady=(4, 2))
        self._desc_var = tk.StringVar(value="")
        tk.Label(
            right,
            textvariable=self._desc_var,
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
            anchor="w",
            justify="left",
            wraplength=600,
        ).pack(fill="x", pady=(0, 6))

        yaml_wrap = tk.Frame(
            right, bg=INPUT_BG, highlightbackground=BORDER, highlightthickness=1
        )
        yaml_wrap.pack(fill="both", expand=True)
        self._yaml_text = tk.Text(
            yaml_wrap,
            height=14,
            wrap="none",
            font=FONT_CODE,
            bg=INPUT_BG,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            bd=0,
            padx=8,
            pady=6,
        )
        ybar = scrollbar(yaml_wrap, self._yaml_text.yview)
        self._yaml_text.configure(yscrollcommand=ybar.set)
        ybar.pack(side="right", fill="y")
        self._yaml_text.pack(side="left", fill="both", expand=True)

        self._status_var = tk.StringVar(value="")
        tk.Label(
            shell,
            textvariable=self._status_var,
            font=FONT_SMALL,
            fg=WARN,
            bg=CARD,
            anchor="w",
        ).pack(fill="x")

        footer = tk.Frame(shell, bg=CARD)
        footer.pack(fill="x", pady=(8, 0))
        primary_button(footer, "添加到站点", self._add_selected).pack(side="left")
        ghost_button(footer, "导入模板文件…", self._import_file).pack(
            side="left", padx=(10, 0)
        )
        ghost_button(footer, "打开模板目录", self._open_user_dir).pack(
            side="left", padx=(10, 0)
        )
        ghost_button(footer, "关闭", self.destroy).pack(side="right")

        pack_row = tk.Frame(shell, bg=CARD)
        pack_row.pack(fill="x", pady=(8, 0))
        ghost_button(pack_row, "导入站点包…", self._import_pack).pack(side="left")
        ghost_button(pack_row, "导出站点包…", self._export_pack).pack(
            side="left", padx=(10, 0)
        )
        tk.Label(
            pack_row,
            text="zip：站点配置 + 样本页面，导入后可离线抓取",
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
        ).pack(side="left", padx=(12, 0))

        self.bind("<Escape>", lambda _e: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self._reload()

    # ------------------------------------------------------------------

    def _reload(self) -> None:
        templates, errors = load_templates(self._base_dir)
        self._templates = templates
        cats = ["全部", *categories(templates)]
        menu = self._category_box["menu"]
        menu.delete(0, "end")
        for name in cats:
            menu.add_command(
                label=name, command=lambda value=name: self._set_category(value)
            )
        self._count_var.set(f"{len(templates)} 个模板 · 用户模板在 data/templates")
        if errors:
            self._status_var.set(f"有 {len(errors)} 个模板被跳过：{errors[0]}")
        self._refresh_list()

    def _set_category(self, value: str) -> None:
        self._category_var.set(value)
        self._refresh_list()

    def _refresh_list(self) -> None:
        query = self._query_var.get()
        category = self._category_var.get()
        rows = filter_templates(
            self._templates,
            query=query,
            category="" if category == "全部" else category,
        )
        self._shown = rows
        self._listbox.delete(0, "end")
        for item in rows:
            self._listbox.insert("end", f"{item.name}  ·  {item.category}")
        if rows:
            self._listbox.selection_set(0)
            self._on_select()
        else:
            self._title_var.set("没有匹配的模板")
            self._meta_var.set("")
            self._desc_var.set("")
            self._yaml_text.delete("1.0", "end")

    def _on_select(self, _event=None) -> None:
        selection = self._listbox.curselection()
        if not selection:
            return
        template = self._shown[int(selection[0])]
        self._title_var.set(f"{template.name}（{template.id}）")
        requires = "、".join(template.requires) or "无"
        self._meta_var.set(
            f"分类：{template.category} · 需要：{requires} · "
            f"来源：{template.source}"
        )
        self._desc_var.set(template.description or "（没有说明）")
        self._yaml_text.delete("1.0", "end")
        self._yaml_text.insert("1.0", template_to_yaml(template))

    def _selected(self) -> Optional[Template]:
        selection = self._listbox.curselection()
        if not selection:
            self._status_var.set("先在左边选一个模板。")
            return None
        return self._shown[int(selection[0])]

    def _add_selected(self) -> None:
        template = self._selected()
        if template is None:
            return
        key = simpledialog.askstring(
            "添加到站点",
            f"站点 key（字母 / 数字 / 下划线）：\n模板：{template.name}",
            initialvalue=template.id,
            parent=self,
        )
        if not key:
            return
        try:
            summary = install_template(self._config_path, template, key=key.strip())
        except (TemplateError, OSError, ValueError) as exc:
            messagebox.showerror("添加失败", str(exc), parent=self)
            return
        if summary["skipped"]:
            self._status_var.set(f"站点 {summary['key']} 已存在，未覆盖。")
            return
        self._status_var.set(f"已添加站点 {summary['key']}。")
        self._toast_ok(summary["key"])
        if self._on_added is not None:
            self._on_added(summary["key"])

    def _toast_ok(self, key: str) -> None:
        messagebox.showinfo(
            "已添加",
            f"站点 {key} 已写入 sites.yaml。\n\n"
            f"下一步：关掉窗口后选中它，点「开始抓取」；\n"
            f"需要关键词的模板会显示关键词输入行。",
            parent=self,
        )

    def _import_file(self) -> None:
        path = filedialog.askopenfilename(
            parent=self,
            title="导入站点模板",
            filetypes=[("模板 YAML", "*.yaml *.yml"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            saved = import_template_source(self._base_dir, path)
        except (TemplateError, OSError, ValueError) as exc:
            messagebox.showerror("导入失败", str(exc), parent=self)
            return
        self._status_var.set(f"模板已导入：{saved}")
        self._reload()

    def _import_pack(self) -> None:
        path = filedialog.askopenfilename(
            parent=self,
            title="导入离线站点包",
            filetypes=[("站点包", "*.zip"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            summary = import_site_pack(
                self._config_path, path, base_dir=self._base_dir
            )
        except (SitePackError, OSError, ValueError) as exc:
            messagebox.showerror("导入失败", str(exc), parent=self)
            return
        if summary["skipped"]:
            self._status_var.set(f"站点 {summary['key']} 已存在，未覆盖。")
            return
        self._status_var.set(
            f"已导入站点包 {summary['key']}（样本 {summary['files']} 个）。"
        )
        self._reload()
        messagebox.showinfo(
            "已导入",
            f"站点 {summary['key']} 已写入，样本在 {summary['fixtures']}。\n\n"
            "关掉窗口后选中它，点「开始抓取」。这一轮不会访问原网站。",
            parent=self,
        )
        if self._on_added is not None and (summary["added"] or summary["updated"]):
            self._on_added(str(summary["key"]))

    def _export_pack(self) -> None:
        try:
            loaded = load_config(self._config_path)
        except ConfigError as exc:
            messagebox.showerror("导出失败", str(exc), parent=self)
            return
        keys = sorted(loaded.sites)
        if not keys:
            messagebox.showerror("导出失败", "配置里还没有站点。", parent=self)
            return
        shown = "、".join(keys[:12])
        key = simpledialog.askstring(
            "导出站点包",
            f"要打包的站点 key（字母 / 数字 / 下划线）：\n{shown}",
            initialvalue=keys[0],
            parent=self,
        )
        if not key or not str(key).strip():
            return
        key = str(key).strip()
        if key not in loaded.sites:
            messagebox.showerror("导出失败", f"未找到站点 {key!r}。", parent=self)
            return
        dest = filedialog.asksaveasfilename(
            parent=self,
            title="导出离线站点包",
            defaultextension=".zip",
            filetypes=[("站点包", "*.zip"), ("所有文件", "*.*")],
            initialfile=f"{key}.zip",
        )
        if not dest:
            return
        try:
            saved = self._export_pack_to(key, dest, fixtures=None)
        except (SitePackError, OSError, ValueError) as exc:
            messagebox.showerror("导出失败", str(exc), parent=self)
            return
        if saved is None:
            return
        self._status_var.set(f"站点包已导出：{saved}")
        messagebox.showinfo(
            "已导出",
            f"站点包已写入：\n{saved}\n\n把这个 zip 发给同学，对方导入后即可离线抓取。",
            parent=self,
        )

    def _export_pack_to(self, key: str, dest: str, fixtures: str | None) -> str | None:
        try:
            path = export_site_pack(
                self._config_path, key, dest, fixtures=fixtures or None
            )
        except SitePackError as exc:
            if fixtures or "没有可打包的样本" not in str(exc):
                raise
            folder = filedialog.askdirectory(
                parent=self, title="选择 HTML / JSON 样本目录"
            )
            if not folder:
                return None
            path = export_site_pack(
                self._config_path, key, dest, fixtures=folder
            )
        return str(path)

    def _open_user_dir(self) -> None:
        target = user_dir(self._base_dir)
        try:
            target.mkdir(parents=True, exist_ok=True)
            if sys.platform == "win32":
                os.startfile(str(target))  # noqa: S606
            else:
                subprocess.Popen(["xdg-open", str(target)])
        except OSError as exc:
            messagebox.showerror("打开目录失败", str(exc), parent=self)
