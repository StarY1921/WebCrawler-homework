"""站点视图面板：结构化字段表 + 双击点选回写。

从 `app.py` 拆出的 mixin，只组合进 `CrawlerApp`，不属于公开接口。
"""

from __future__ import annotations

from tkinter import messagebox, simpledialog
from typing import Optional

from ...config import ConfigError, SiteConfig, load_config
from ..theme import WARN


class SiteViewMixin:
    """站点字段表：展示字段与命中情况，双击一行即可点选新选择器。"""

    # 站点视图：结构化字段表 + 双击点选
    # ------------------------------------------------------------------

    def _refresh_site_table(self, site: Optional[SiteConfig]) -> None:
        table = getattr(self, "site_table", None)
        if table is None:
            return
        for iid in table.get_children():
            table.delete(iid)
        self._site_row_map.clear()
        if site is None:
            table.insert("", "end", values=("暂无站点", "", "", "", "", ""), tags=("empty",))
            return

        json_source = site.source == "json"
        table.heading("selector", text="点路径" if json_source else "选择器")
        table.heading("attr", text="兜底" if json_source else "属性")
        table.heading("multiple", text="" if json_source else "多值")

        report = (
            self._last_check_report
            if self._last_check_key == site.key
            else None
        )
        container_hit = f"命中 {report.hits} 条" if report else "未检查"
        self._add_site_row(
            "数组" if json_source else "容器",
            "", site.list_rule.container, "", "", container_hit,
            scope="container",
        )
        for name, rule in site.list_rule.fields.items():
            stat = next((item for item in report.fields if item.name == name), None) if report else None
            if stat is None:
                hit = "未检查" if report is None else "不在列表"
            else:
                hit = f"{stat.fill_rate:.0%} ({stat.filled}/{stat.total})"
            if json_source:
                self._add_site_row(
                    "列表字段", name, rule.selector,
                    rule.default if rule.default else "", "", hit,
                    scope="list",
                )
            else:
                self._add_site_row(
                    "列表字段", name, rule.selector, rule.attr,
                    "是" if rule.multiple else "", hit, scope="list",
                )
        if site.next_rule is not None:
            if report is None:
                next_hit = "未检查"
            else:
                next_hit = "已识别" if report.next_url else "未命中"
            self._add_site_row(
                "翻页", "", site.next_rule.selector, site.next_rule.attr,
                "", next_hit, scope="next",
            )
        if site.detail is not None:
            self._add_site_row(
                "详情入口", site.detail.url_from, "", "", "", "",
                scope="info",
            )
            for name, rule in site.detail.fields.items():
                self._add_site_row(
                    "详情字段", name, rule.selector, rule.attr,
                    "是" if rule.multiple else "", "需详情页",
                    scope="detail",
                )

    def _add_site_row(
        self,
        scope_label: str,
        name: str,
        selector: str,
        attr: str,
        multiple: str,
        hit: str,
        *,
        scope: str,
    ) -> None:
        iid = self.site_table.insert(
            "",
            "end",
            values=(scope_label, name, selector, attr, multiple, hit),
        )
        self._site_row_map[iid] = (scope, name)

    def _pick_site_row(self, event=None) -> None:
        table = self.site_table
        if event is not None:
            iid = table.identify_row(event.y)
            if iid:
                table.selection_set(iid)
        selection = table.selection()
        if not selection or selection[0] not in self._site_row_map:
            return
        scope, name = self._site_row_map[selection[0]]
        site = self._current_site()
        if site is None or scope == "info":
            return
        if site.source == "json":
            self._toast("JSON 接口源不支持点选，请直接写点路径", WARN)
            return
        if self.worker is not None and self.worker.is_alive():
            messagebox.showinfo("提示", "抓取进行中，请先停止再点选。")
            return

        from ..picker import PickerDialog

        if scope == "container":
            mode, container, note = "pattern", "", "点列表里任意一整条数据。"
        elif scope == "list":
            mode, container, note = "unique", site.list_rule.container, ""
        elif scope == "detail":
            mode, container = "unique", site.list_rule.container
            note = "详情字段在详情页生效：可在浏览器里先打开一条详情页再点选。"
        else:
            mode, container, note = "unique", site.list_rule.container, ""
        url = site.entry_url
        if not site.start_urls and site.sitemap is not None:
            report = self._last_check_report if self._last_check_key == site.key else None
            if report is not None and report.status:
                url = report.final_url
            else:
                url = (simpledialog.askstring(
                    "样例页面", "请输入 Sitemap 中用于点选的页面网址。", parent=self.root,
                ) or "").strip()
                if not url:
                    return
                if not url.startswith(("http://", "https://")):
                    self._toast("请输入以 http:// 或 https:// 开头的页面网址", WARN)
                    return
        PickerDialog(
            self.root,
            url=url,
            container=container,
            note=note,
            mode=mode,
            on_pick=lambda result: self._apply_site_selector(
                site.key, scope, name, result.selector
            ),
        )

    def _apply_site_selector(self, key: str, scope: str, name: str, selector: str) -> None:
        """把点选结果写回 sites.yaml，并重载界面。"""
        from ..editor import load_yaml_doc, validate_site_dict, write_yaml_doc

        try:
            data = load_yaml_doc(self.config_path)
            sites = data.get("sites") or {}
            raw = sites.get(key)
            if not isinstance(raw, dict):
                raise ValueError(f"配置里找不到站点 {key}")
            if scope == "container":
                raw.setdefault("list", {})["container"] = selector
            elif scope == "next":
                raw.setdefault("next", {})["selector"] = selector
            elif scope == "list":
                fields = raw.setdefault("list", {}).setdefault("fields", {})
                field = fields.get(name)
                if isinstance(field, dict):
                    field["selector"] = selector
                else:
                    fields[name] = selector
            elif scope == "detail":
                detail = raw.get("detail")
                if not isinstance(detail, dict):
                    raise ValueError("这个站点没有配置详情页规则")
                fields = detail.setdefault("fields", {})
                field = fields.get(name)
                if isinstance(field, dict):
                    field["selector"] = selector
                else:
                    fields[name] = selector
            else:
                return
            validate_site_dict(key, raw, data.get("defaults") or {})
            write_yaml_doc(self.config_path, data)
        except (ValueError, ConfigError, OSError) as exc:
            messagebox.showerror("无法写入配置", str(exc))
            return

        self._last_check_key = ""
        self._last_check_report = None
        try:
            self.config = load_config(self.config_path)
        except (ConfigError, OSError) as exc:
            messagebox.showerror("配置错误", str(exc))
            return
        self._reload_sites(select=key)
        self._append(f"已点选 {scope}/{name or '容器'} → {selector}")

    # ------------------------------------------------------------------
