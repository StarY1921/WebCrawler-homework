"""设置持久化面板：收集界面状态、打开设置 / 定时任务对话框。

从 `app.py` 拆出的 mixin，只组合进 `CrawlerApp`，不属于公开接口。
"""

from __future__ import annotations

import sys
import threading
import tkinter as tk

from ... import __version__
from ...update import describe_manifest, fetch_manifest
from ..common import to_float as _to_float, to_int as _to_int
from ..schedule_dialog import SchedulerDialog
from ..settings import Settings, save_settings, settings_path
from ..settings_dialog import SettingsDialog
from ..theme import ERROR, OK


class SettingsPanelMixin:
    """把界面上的选择收敛成 Settings 并落盘。"""

    # 设置持久化
    # ------------------------------------------------------------------

    def _restore_params(self) -> None:
        """恢复上次的站点参数；没有设置文件或站点对不上就保持配置默认值。"""
        if self.settings is None:
            return
        if not self.settings.site or self.settings.site != self._selected_key():
            return
        site = self._current_site()
        if self.settings.max_pages > 0 and site is not None and site.sitemap is None:
            self.max_pages_var.set(str(self.settings.max_pages))
        self.limit_var.set(str(self.settings.limit))
        self.delay_var.set(f"{self.settings.delay:g}")
        self.concurrency_var.set(str(self.settings.concurrency))
        self.format_var.set(self.settings.format)

    def _collect_settings(self) -> Settings:
        previous = self.settings or Settings()
        try:
            state = self.root.state()
        except tk.TclError:
            state = "normal"

        geometry = previous.geometry
        zoomed = previous.zoomed
        if state == "zoomed":
            zoomed = True
        elif state == "normal":
            zoomed = False
            geometry = self.root.geometry()

        return Settings(
            site=self._selected_key() or previous.site,
            max_pages=_to_int(self.max_pages_var.get(), previous.max_pages),
            limit=_to_int(self.limit_var.get(), previous.limit),
            delay=_to_float(self.delay_var.get(), previous.delay),
            concurrency=max(
                1, min(4, _to_int(self.concurrency_var.get(), previous.concurrency))
            ),
            format=self.format_var.get() or previous.format,
            geometry=geometry,
            zoomed=zoomed,
            seen_guide=bool(getattr(self, "_guide_collapsed", False)),
            simple_mode=self._simple_mode,
            auto_dedupe=previous.auto_dedupe,
            log_height=self._log_height,
            preview_widths=self.preview.widths if hasattr(self, "preview") else {},
            theme=previous.theme,
            motion=previous.motion,
            effects=previous.effects,
            background=previous.background,
            ui_scale=previous.ui_scale,
            font_weight=previous.font_weight,
            proxy=previous.proxy,
            proxies=list(previous.proxies),
            user_agents=list(previous.user_agents),
            cookie=previous.cookie,
            update_url=previous.update_url,
            mysql_host=previous.mysql_host,
            mysql_port=previous.mysql_port,
            mysql_user=previous.mysql_user,
            mysql_password=previous.mysql_password,
            mysql_database=previous.mysql_database,
            mysql_table=previous.mysql_table,
            scheduled_tasks=[dict(item) for item in previous.scheduled_tasks],
            default_webhook=previous.default_webhook,
            llm_enabled=previous.llm_enabled,
            llm_consent=previous.llm_consent,
            llm_api_key=previous.llm_api_key,
            llm_base_url=previous.llm_base_url,
            llm_model=previous.llm_model,
            history=list(self._history),
            pipeline_layout={
                key: list(values)
                for key, values in getattr(self, "_pipe_layouts", {}).items()
            },
        )

    def _save_settings(self) -> bool:
        try:
            settings = self._collect_settings()
        except tk.TclError:
            return False
        self.settings = settings
        return save_settings(settings_path(self.base_dir), settings)

    def _network_overrides(self) -> dict:
        """把设置面板里的网络覆盖交给 Fetcher；空值表示沿用站点配置。"""
        settings = self.settings
        if settings is None:
            return {}
        values = {
            "proxy": settings.proxy or None,
            "proxies": list(settings.proxies) or None,
            "user_agents": list(settings.user_agents) or None,
            "cookie": settings.cookie or None,
        }
        return {key: value for key, value in values.items() if value}

    def _mysql_options(self) -> dict:
        """把设置里的 MySQL 连接信息交给 Pipeline；没有设置文件时用默认值。"""
        settings = self.settings or Settings()
        return {
            "host": settings.mysql_host,
            "port": settings.mysql_port,
            "user": settings.mysql_user,
            "password": settings.mysql_password,
            "database": settings.mysql_database,
            "table": settings.mysql_table,
            "create_database": True,
        }

    def _open_settings(self, section=None) -> None:
        dialog = SettingsDialog(
            self.root,
            self.settings,
            self._apply_settings,
            base_dir=self.base_dir,
            config_path=self.config_path,
            on_config_changed=lambda: self._reload_sites(None),
        )
        if section:
            dialog._select_section(section)

    def _start_embedded_api(self) -> None:
        """按设置启动内嵌 API；端口占用时只写日志与运行记录。"""
        from ..api import embedded_api, start_embedded_api

        if embedded_api() is not None:
            return
        settings = self.settings
        if settings is None or not settings.api_enabled:
            return
        server = start_embedded_api(
            self.base_dir, self.config_path, port=settings.api_port
        )
        if server is not None:
            self._append(
                f"本地 API 已启动：{server.url}（令牌见 data/api-token.txt）"
            )

    def _open_scheduler(self) -> None:
        settings = self.settings or Settings()
        SchedulerDialog(
            self.root,
            self.config.sites,
            settings.scheduled_tasks,
            self._apply_scheduled_tasks,
            executable=sys.executable,
            frozen=bool(getattr(sys, "frozen", False)),
            working_dir=str(self.base_dir),
            default_webhook=settings.default_webhook,
            on_run_now=self._run_task_now,
            task_extras=self._task_extras,
        )

    def _apply_scheduled_tasks(self, tasks: list[dict]) -> bool:
        settings = self.settings or Settings()
        settings.scheduled_tasks = list(tasks)
        self.settings = settings
        return self._save_settings()

    def _auto_check_update(self) -> None:
        url = self.settings.update_url if self.settings else ""
        if not url:
            return
        threading.Thread(
            target=self._update_worker, args=(url,), daemon=True
        ).start()

    def _update_worker(self, url: str) -> None:
        """启动后静默检查版本；网络错误不打扰用户。"""
        try:
            manifest = fetch_manifest(url)
            newer, message = describe_manifest(manifest, __version__)
        except Exception:  # noqa: BLE001 - 更新检查失败不应影响使用
            return
        if newer:
            self.ui_queue.put(("update", message))

    def _apply_settings(self, settings: Settings) -> None:
        self.settings = settings
        if settings.simple_mode != self._simple_mode:
            # 设置面板里也可能改模式；立即生效，不用重启
            self._simple_mode = settings.simple_mode
            self._apply_ui_mode()
        self._apply_look_preferences(settings)
        if self._save_settings():
            self._append(
                "设置已保存：动效强度、背景与网络覆盖立即生效；主题、字号、字重、系统动画下次启动生效。"
            )
            self._toast(
                "设置已保存 · 动效与背景已套用，主题与字号下次启动生效", OK, duration=2800
            )
        else:
            self._append("设置保存失败：无法写入 settings.json，请检查目录权限。")
            self._toast("设置保存失败 · 无法写入 settings.json", ERROR, duration=3200)

    # ------------------------------------------------------------------
