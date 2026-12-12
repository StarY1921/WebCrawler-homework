"""抓取流程：参数校验、智能搜索、启动 / 暂停 / 停止与工作线程。

从 `app.py` 拆出的 mixin，只组合进 `CrawlerApp`，不属于公开接口。
"""

from __future__ import annotations

import logging
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox
from typing import Optional
from urllib.parse import quote_plus

from ... import scheduler as sched
from ...config import SiteConfig
from ...failures import FailureStore, failure_path
from ...fetcher import Fetcher
from ...llm import parse_smart_query_llm
from ...retry import merge_outputs, retry_all_failures
from ...llm_client import build_enricher
from ...runner import CrawlRequest, CrawlRunner, RunEvents
from ...smart_search import available_names, parse_smart_query
from ...task_intent import parse_task_intent
from ...urlfill import fill_url
from ..common import LLM_MAX_CALLS_PER_SESSION, clip_url as _clip_url
from ..settings import MAX_SCHEDULED_TASKS, Settings
from ..task_confirm import TaskConfirmDialog
from ..theme import ACCENT, ERROR, MUTED, OK, WARN

from ..ai_tools import config_from_settings, create_client, expand_queries

logger = logging.getLogger("crawler")


class CrawlFlowMixin:
    """把界面参数变成一次抓取，并把进度送回主线程。"""

    # 抓取流程
    # ------------------------------------------------------------------

    def _validate_params(
        self, quiet: bool = False
    ) -> Optional[tuple[int, int, float, int]]:
        """就地校验页数 / 条数 / 间隔 / 并发，不弹模态框。

        失焦时 ``quiet=True``：只标红并给出说明，不抢焦点。
        点「开始抓取」时把焦点放到第一个出错的输入框。
        """
        fields = (
            (self.pages_spin, self.max_pages_var, "页数上限", int, 1, 9999, "1–9999"),
            (self.limit_spin, self.limit_var, "条数上限", int, 0, 9999999, "0–9999999"),
            (self.delay_spin, self.delay_var, "间隔", float, 0, 120, "0–120 秒"),
            (self.concurrency_spin, self.concurrency_var, "并发", int, 1, 4, "1–4"),
        )
        values: dict[str, float] = {}
        site = self._current_site()
        if site is not None and site.sitemap is not None:
            self.pages_spin.configure(style="TSpinbox")
            values["页数上限"] = site.page_limit
            fields = fields[1:]
        problems: list[str] = []
        first_bad = None
        for spin, var, label, caster, low, high, span in fields:
            raw = var.get().strip()
            if not raw:
                problems.append(f"{label}不能为空（应在 {span}）")
                spin.configure(style="Error.TSpinbox")
                first_bad = first_bad or spin
                continue
            try:
                value = caster(raw)
            except ValueError:
                kind = "整数" if caster is int else "数字"
                problems.append(f"{label}必须是{kind}（应在 {span}）")
                spin.configure(style="Error.TSpinbox")
                first_bad = first_bad or spin
                continue
            if value < low or value > high:
                problems.append(f"{label}需在 {span} 之间")
                spin.configure(style="Error.TSpinbox")
                first_bad = first_bad or spin
                continue
            spin.configure(style="TSpinbox")
            values[label] = value

        if problems:
            self.param_error_var.set(" · ".join(problems))
            self._param_error.pack(
                fill="x", pady=(8, 0), before=self._param_hairline
            )
            if not quiet and first_bad is not None:
                first_bad.focus_set()
            return None

        self.param_error_var.set("")
        self._param_error.pack_forget()
        return (
            int(values["页数上限"]),
            int(values["条数上限"]),
            float(values["间隔"]),
            int(values["并发"]),
        )

    def _rule_query_is_confident(self, query) -> bool:
        """本地规则是否已经足够：有站点且关键词满足，或当前站点能直接用。"""
        site = self.config.sites.get(query.site_key) if query.site_key else None
        if site is not None:
            return not site.needs_keyword or bool(query.keyword)
        current = self._current_site()
        return bool(
            current is not None and current.needs_keyword and query.keyword
        )

    def _apply_smart_query(self, query, text: str, source: str) -> bool:
        """把解析结果落到界面上；返回是否真的能开始抓取。"""
        site = self.config.sites.get(query.site_key) if query.site_key else None
        if site is not None and site.key in self.site_keys:
            self.site_combo.current(self.site_keys.index(site.key))
            self._on_site_selected()
            # 一句话里没带关键词就清空，避免沿用上一轮残留的关键词
            self.keyword_var.set(query.keyword)
            self._append(
                f"{source}：{text} → 站点 {site.key}，"
                f"关键词「{query.keyword or '未填'}」"
            )
            self._start()
            return True

        current = self._current_site()
        if current is not None and current.needs_keyword and query.keyword:
            self.keyword_var.set(query.keyword)
            self._append(
                f"{source}：未识别到站点，沿用 {current.key}，"
                f"关键词「{query.keyword}」"
            )
            self._start()
            return True
        return False

    def _show_smart_help(self, text: str) -> None:
        names = "、".join(available_names(self.config.sites, limit=6))
        messagebox.showinfo(
            "没识别到站点",
            f"没认出「{text}」要抓哪个站点。\n"
            f"可以带上站点名，例如：{names}。",
        )
        self.smart_entry.focus_set()

    def _smart_consent(self, text: str) -> bool:
        """首次真正调用大模型前，把「发什么、发给谁」说清楚。"""
        settings = self.settings or Settings()
        if settings.llm_consent:
            return True
        ok = messagebox.askokcancel(
            "使用 DeepSeek 理解这句话？",
            "本地规则没认出站点或关键词，将把下面这句话发给 DeepSeek：\n\n"
            f"「{text}」\n\n"
            "同时发送站点名称与别名；不会发送网页内容、评论或抓取结果。\n"
            "API Key 仅保存在本机（Windows DPAPI 加密）。\n\n"
            "是否继续？",
        )
        if not ok:
            return False
        settings.llm_consent = True
        self.settings = settings
        self._save_settings()
        return True

    def _start_llm_query(self, text: str) -> bool:
        """满足条件时发起后台解析；返回 False 表示继续用本地规则。"""
        settings = self.settings
        if settings is None or not settings.llm_enabled:
            return False
        if not settings.llm_api_key.strip():
            self._append("DeepSeek 已启用但未填写 API Key，已改用本地规则。")
            return False
        if self._llm_calls >= LLM_MAX_CALLS_PER_SESSION:
            self._append(
                f"DeepSeek 本次启动已调用 {self._llm_calls} 次，达到上限；"
                "改用本地规则。"
            )
            return False
        if not self._smart_consent(text):
            return False

        self._llm_calls += 1
        self._smart_token += 1
        token = self._smart_token
        self._smart_busy = True
        self.smart_entry.configure(state="disabled")
        self._append("本地规则没把握，正在用 DeepSeek 理解…")
        threading.Thread(
            target=self._llm_worker,
            args=(
                token,
                text,
                settings.llm_api_key,
                settings.llm_base_url,
                settings.llm_model,
            ),
            daemon=True,
        ).start()
        return True

    def _llm_worker(
        self, token: int, text: str, api_key: str, base_url: str, model: str
    ) -> None:
        try:
            query = parse_smart_query_llm(
                text,
                self.config.sites,
                api_key=api_key,
                base_url=base_url,
                model=model,
            )
            self.ui_queue.put(("smart_llm", token, query, None, text))
        except Exception as exc:  # noqa: BLE001 - 错误原因交给主线程展示
            self.ui_queue.put(("smart_llm", token, None, str(exc), text))

    def _on_smart_llm(self, token: int, query, error, text: str) -> None:
        if token != self._smart_token:
            return
        self._smart_busy = False
        try:
            self.smart_entry.configure(state="normal")
        except tk.TclError:
            return

        if query is not None and self._apply_smart_query(query, text, "DeepSeek"):
            return

        if error:
            self._append(f"DeepSeek 解析不可用：{error}；已退回本地规则。")
        else:
            self._append("DeepSeek 的结果无法直接使用，已退回本地规则。")
        rule = parse_smart_query(text, self.config.sites)
        if self._apply_smart_query(rule, text, "本地规则"):
            return
        self._show_smart_help(text)

    def _smart_search(self) -> None:
        """简单模式的一句话入口：规则优先，必要时用 DeepSeek 兜底。"""
        if self.worker is not None and self.worker.is_alive():
            return
        text = self.smart_var.get().strip()
        if not text:
            self.smart_entry.focus_set()
            self._toast("输入一句话，例如「B站 猫」", MUTED)
            return
        if self._smart_busy:
            self._toast("正在理解上一句，请稍候", MUTED)
            return

        intent = parse_task_intent(text, self.config.sites)
        if intent.matched:
            self._open_task_intent(intent)
            return

        query = parse_smart_query(text, self.config.sites)
        if self._rule_query_is_confident(query):
            self._apply_smart_query(query, text, "智能搜索")
            return
        if self._start_llm_query(text):
            return
        if self._apply_smart_query(query, text, "智能搜索"):
            return
        self._show_smart_help(text)

    def _open_task_intent(self, intent) -> None:
        """一句话里带频率时，先弹确认卡，不直接开始抓取。"""
        current = self._selected_key()
        TaskConfirmDialog(
            self.root,
            intent,
            self.config.sites,
            current_site=current,
            current_keyword=self.keyword_var.get().strip(),
            default_webhook=(self.settings.default_webhook if self.settings else ""),
            on_create=self._create_task_from_intent,
            on_run_now=self._run_task_now,
            task_extras=self._task_extras,
        )

    def _create_task_from_intent(self, task: dict) -> tuple[bool, str]:
        if str(task.get("site", "")) not in self.config.sites:
            return False, f"站点不存在：{task.get('site', '')}"
        settings = self.settings or Settings()
        if len(settings.scheduled_tasks) >= MAX_SCHEDULED_TASKS:
            return (
                False,
                f"最多保存 {MAX_SCHEDULED_TASKS} 条定时任务；"
                "请先在「定时任务」面板删除一条。",
            )
        ok, message = sched.create_task(
            task,
            executable=sys.executable,
            frozen=bool(getattr(sys, "frozen", False)),
            working_dir=str(self.base_dir),
            sites=self.config.sites,
        )
        if not ok:
            return False, message

        settings = self.settings or Settings()
        tasks = list(settings.scheduled_tasks)
        tasks.append(task)
        if not self._apply_scheduled_tasks(tasks):
            # 设置没写进去时把刚注册的系统任务撤掉，避免留下看不见的孤儿任务
            sched.delete_task(str(task.get("task_name", "")))
            return False, "计划任务已创建，但 settings.json 保存失败；已尝试撤销。"
        freq = "每周" if task.get("frequency") == "weekly" else "每天"
        self._append(
            f"已创建定时任务：{task.get('name', '')}（{freq} {task.get('time', '')}）"
        )
        self._toast("一句话任务已创建", OK)
        return True, ""

    def _run_task_now(self, spec: dict) -> None:
        key = str(spec.get("site", ""))
        site = self.config.sites.get(key)
        if site is None or key not in self.site_keys:
            messagebox.showwarning("站点不存在", f"配置里已经没有 {key}。")
            return
        self.site_combo.current(self.site_keys.index(key))
        self._on_site_selected()
        self.keyword_var.set(str(spec.get("keyword", "")))
        variables = spec.get("variables") or {}
        for name, var in getattr(self, "_var_vars", {}).items():
            if name in variables:
                var.set(str(variables[name]))
        self._forced_state = str(spec.get("storage_state") or "") or None
        pages = site.page_limit
        if site.sitemap is None:
            pages = max(1, int(spec.get("max_pages") or spec.get("pages") or pages))
            # 只覆盖这一轮。简单模式不读输入框，所以记在一次性字段上。
            self._once_max_pages = pages
            self.max_pages_var.set(str(pages))
        self._append(f"一句话任务：现在抓一次（{key}，{pages} 页）")
        self._start()

    def _start(self, from_queue: bool = False, *, demo: bool = False) -> None:
        # 一句话任务的页数只生效一次；没跑成也不能留到下一轮简单模式。
        once_pages = getattr(self, "_once_max_pages", None)
        self._once_max_pages = None
        if self.worker is not None and self.worker.is_alive():
            return
        if self._check_running:
            messagebox.showinfo("提示", "选择器检查进行中，请稍候再开始抓取。")
            return
        if not from_queue and self._queue_active:
            self._queue_keys.clear()
            self._queue_active = False
            self._append("已手动开始新任务，批量队列中的剩余站点被取消。")

        site = self._current_site()
        if site is None:
            messagebox.showwarning("没有站点", "配置里还没有可用站点，请先编辑配置文件。")
            return

        if self._simple_mode:
            # 简单模式不读隐藏的参数框：直接用站点配置里的页数 / 间隔，
            # 条数不限、详情顺序抓取，输出 CSV+JSONL，开启自动去重时再加 SQLite。
            max_pages = site.page_limit if once_pages is None else int(once_pages)
            limit = 3 if demo else 0
            delay = site.delay
            concurrency = 1
        else:
            params = self._validate_params()
            if params is None:
                self._toast("参数不合法 · 看输入框下的提示", ERROR)
                return
            max_pages, limit, delay, concurrency = params

        keyword = self.keyword_var.get().strip()
        if site.needs_keyword and not keyword:
            if from_queue:
                self._append(f"跳过需要关键词的站点：{site.key}")
                self.root.after(20, self._start_next_queue)
                return
            messagebox.showwarning(
                "需要关键词",
                f"站点「{site.name}」的网址里有 {{keyword}}，请先输入关键词。",
            )
            self.keyword_entry.focus_set()
            return
        variables = self._variable_values()
        if site.sitemap is not None:
            preview_url = site.sitemap.url
        else:
            preview_url = fill_url(
                site.entry_url,
                keyword=keyword or "",
                variables={**dict(site.variables), **variables},
                page=1,
            )
            if site.cursor is not None:
                preview_url = preview_url.replace("{cursor}", quote_plus(site.cursor.start))

        formats = self._effective_formats(
            site, ["both"] if self._simple_mode else [self.format_var.get()]
        )

        # 配置里的 output 是相对路径；GUI 统一相对 exe（或项目根目录）解析，
        # 这样无论从哪里启动，数据都落在程序旁边。
        out_base = Path(site.output)
        if not out_base.is_absolute():
            out_base = self.base_dir / out_base

        self._save_settings()
        self.stop_event.clear()
        self.pause_event.clear()
        self._page_errors.clear()
        self._hide_diagnostics()
        for var in self.metric_vars.values():
            var.set("0")
        self._reset_dashboard()
        self.output_var.set("抓取中…")
        self.open_dir_link.configure(state="disabled")
        self.preview.set_columns(site.field_names)
        self.preview.clear("抓取中 · 结果会一条条出现")
        self.activity_var.set(f"准备请求 {_clip_url(preview_url)}")
        self._crawl_started_at = time.monotonic()
        self._last_page_at = self._crawl_started_at
        self._max_pages_run = max_pages
        self._limit_run = limit
        self._current_stage = 0
        # 失败重跑要用：记住这一轮的站点和输出前缀
        self._retry_ctx = {"site": site.key, "out_base": str(out_base)}
        self._failure_count = 0
        self.run_site_var.set(f"{site.key} · {site.name}")
        self.run_state_var.set("运行中")
        self._run_state_label.configure(fg=ACCENT)
        self.run_meta_var.set(
            f"页数 {max_pages} · 条数 {limit or '不限'} · 间隔 {delay:g}s"
            + (f" · 并发 {concurrency}" if concurrency > 1 else "")
        )
        self.run_url_var.set(_clip_url(preview_url, 72))
        self.phase_rail.reset(
            site=site.key, notes=self._phase_notes("running")
        )
        self.phase_rail.set_state(
            stage=0, state="running", notes=self._phase_notes("running")
        )
        self._set_hero_flow(0, "running")
        self._set_running(True)
        self._set_status("运行中…", ACCENT)
        prefix = "队列任务" if from_queue else "开始抓取"
        self._append("=" * 64)
        self._append(
            f"{prefix}：{site.describe()}｜页数 {max_pages}｜"
            f"条数 {limit or '不限'}｜间隔 {delay:g}s｜"
            f"并发 {concurrency}｜格式 {formats[0]}"
        )
        if "mysql" in formats:
            options = self._mysql_options()
            self._append(
                "输出库：MySQL "
                f"{options['user']}@{options['host']}:{options['port']}/"
                f"{options['database']}.{options['table']}"
            )
        else:
            self._append(f"输出前缀：{out_base}")
        server = self._demo_server
        local_demo = demo or (server is not None and site.entry_url in (server.url, server.json_url))
        overrides = {} if local_demo else self._network_overrides()
        proxies = overrides.get("proxies") or ([overrides["proxy"]] if overrides.get("proxy") else [])
        if len(proxies) > 1:
            self._append(f"网络：代理池 {len(proxies)} 个，按请求轮换")
        elif proxies:
            self._append(f"网络：使用代理 {proxies[0]}")
        agents = overrides.get("user_agents") or []
        if len(agents) > 1:
            self._append(f"网络：UA 池 {len(agents)} 个，按请求随机切换")

        if site.needs_keyword:
            self._append(f"关键词：{keyword}（网址里的 {{keyword}} 已替换）")
        storage_state = None if local_demo else self._forced_state or self._login_state_for(site)
        self._forced_state = None
        expand_var = getattr(self, "expand_var", None)
        expand = bool(expand_var and expand_var.get() and site.needs_keyword and not site.fixtures)
        self.worker = threading.Thread(
            target=self._crawl_worker,
            args=(
                site, out_base, formats, limit, overrides, keyword,
                variables, concurrency, storage_state, max_pages, delay, expand,
            ),
            daemon=True,
        )
        self.worker.start()

    def _crawl_worker(
        self,
        site: SiteConfig,
        out_base: Path,
        formats: list[str],
        limit: int,
        overrides: Optional[dict] = None,
        keyword: str = "",
        variables: Optional[dict] = None,
        concurrency: int = 1,
        storage_state: Optional[str] = None,
        max_pages: int = 1,
        delay: float = 1.0,
        expand: bool = False,
    ) -> None:
        overrides = overrides or {}
        settings = getattr(self, "settings", None)
        queries = [keyword]
        if expand and keyword and site.needs_keyword and not site.fixtures:
            client = None
            try:
                client = create_client(settings, base_dir=self.base_dir)
                queries = expand_queries(client, site, keyword, 3)
            except Exception as exc:  # 扩展不可用时继续用原词抓取
                logger.warning("关键词扩展失败，只跑原词：%s", exc)
            finally:
                if client is not None:
                    client.close()

        enricher = None
        try:
            enricher = build_enricher(
                site, config_from_settings(settings, base_dir=self.base_dir),
                keyword=keyword, logger_=logger,
            )
        except Exception as exc:  # 模型初始化失败时继续用选择器抓取
            logger.warning("LLM 初始化失败，本次只用规则：%s", exc)

        def on_query(index: int, total: int, query: str) -> None:
            if total > 1:
                self.ui_queue.put(("log", f"查询 {index}/{total}：{query}"))

        def on_item(item, accepted: bool, count: int) -> None:
            if accepted:
                self.ui_queue.put(("progress", count))
                self.ui_queue.put(("item", item))
            else:
                self.ui_queue.put(("dup", 1))

        def on_progress(stats, phase: str, url: str) -> None:
            self.ui_queue.put(
                (
                    "live",
                    {
                        "pages": stats.pages,
                        "items": stats.items,
                        "dups": stats.duplicates,
                        "errors": stats.errors,
                        "details": stats.detail_pages,
                        "phase": phase,
                        "url": url,
                    },
                )
            )

        def on_page_error(
            stage: str, url: str, reason: str, _item: Optional[dict] = None
        ) -> None:
            self.ui_queue.put(
                (
                    "page_error",
                    {"stage": stage, "url": url, "reason": reason},
                )
            )

        try:
            # 页数和间隔只放进这一轮的请求，不改站点对象本身。
            request = CrawlRequest(
                review_quality=True,
                site=site,
                output=out_base,
                formats=formats,
                limit=limit or None,
                keyword=keyword,
                queries=queries,
                variables=dict(variables or {}),
                concurrency=concurrency,
                storage_state=storage_state,
                use_cache=True,
                user_agents=overrides.get("user_agents"),
                proxies=overrides.get("proxies"),
                proxy=overrides.get("proxy"),
                cookie=overrides.get("cookie"),
                mysql=self._mysql_options() if "mysql" in formats else None,
                download_base_dir=self.base_dir,
                max_pages=None if site.sitemap is not None else max_pages,
                delay=delay,
            )
            result = CrawlRunner(
                request,
                logger=logger,
                enricher=enricher,
                events=RunEvents(
                    on_item=on_item,
                    on_query=on_query,
                    on_progress=on_progress,
                    on_page_error=on_page_error,
                    should_stop=self.stop_event.is_set,
                    should_pause=self.pause_event.is_set,
                ),
                fetcher_logger=logger,
            ).run()
            change = result.change
            if change is not None:
                if change.baseline:
                    logger.info("变更检测：已建立快照基线")
                elif change.has_change:
                    logger.info(
                        "变更检测：新增 %d 条 / 变化 %d 条",
                        change.added,
                        change.changed,
                    )
            if result.cache_hits:
                logger.info(
                    "缓存命中 %d 页（304，未重新下载正文）", result.cache_hits
                )
            risk = result.risk
            if risk:
                logger.info(
                    "本轮风控 %d 次（刷新 Cookie %d 次）：%s",
                    risk["hits"], risk["refreshes"], risk.get("last", ""),
                )
                self.ui_queue.put(("risk", risk))
            self.ui_queue.put(("failures", result.pending_failures))
            stored_total = result.pipeline.total() if result.pipeline is not None else None
            mysql_target = (
                result.pipeline.mysql_target() if result.pipeline is not None else None
            )
            self.ui_queue.put(
                (
                    "done",
                    result.stats,
                    [str(path) for path in result.output_paths],
                    out_base,
                    stored_total,
                    mysql_target,
                    result.diagnosis,
                    result.review,
                )
            )
        except Exception as exc:  # noqa: BLE001 - 任何异常都要反馈到界面
            logger.exception("抓取过程出错")
            self.ui_queue.put(("error", str(exc)))
        finally:
            if enricher is not None:
                enricher.close()

    # ------------------------------------------------------------------
    # 失败重跑
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # 登录态刷新
    # ------------------------------------------------------------------

    def _refresh_login_state(self) -> None:
        """用已有登录态访问一次站点，触发 Cookie 续期并回写。"""
        if self.worker is not None and self.worker.is_alive():
            messagebox.showinfo("提示", "抓取进行中，请先停止再刷新登录态。")
            return
        if self._login_thread is not None and self._login_thread.is_alive():
            messagebox.showinfo("提示", "登录窗口已经打开了，请先完成或关闭它。")
            return
        if (
            self._login_refresh_thread is not None
            and self._login_refresh_thread.is_alive()
        ):
            return
        site = self._current_site()
        if site is None:
            messagebox.showwarning("没有站点", "请先选择一个站点。")
            return
        state = self._login_state_for(site)
        if not state:
            messagebox.showinfo("没有登录态", "当前站点还没有登录态，请先点「登录」。")
            return

        self._login_refresh_thread = threading.Thread(
            target=self._refresh_login_worker,
            args=(site, state),
            daemon=True,
        )
        self._login_refresh_thread.start()
        self._append(f"刷新登录态：{site.key}")
        self._set_status("刷新登录态…", ACCENT)

    def _refresh_login_worker(self, site: SiteConfig, state: str) -> None:
        try:
            target = fill_url(
                site.entry_url,
                keyword="",
                variables=site.variables,
                page=1,
            )
            if site.cursor is not None:
                target = target.replace(
                    "{cursor}", quote_plus(site.cursor.start)
                )
            with Fetcher(
                site,
                logger=logger,
                storage_state=state,
                **self._network_overrides(),
            ) as fetcher:
                resp = fetcher.get(target)
        except Exception as exc:  # noqa: BLE001 - 任何异常都反馈到界面
            logger.exception("刷新登录态失败")
            self.ui_queue.put(("login_refresh_error", str(exc)))
            return
        self.ui_queue.put(("login_refreshed", resp.status))

    def _retry_failures(self) -> None:
        """只补跑失败清单里的详情页，补全后按唯一键回写已有输出。"""
        if self.worker is not None and self.worker.is_alive():
            messagebox.showinfo("提示", "抓取进行中，请先停止再重跑失败项。")
            return
        if self._retry_thread is not None and self._retry_thread.is_alive():
            return
        ctx = self._retry_ctx
        if not ctx:
            messagebox.showinfo("没有可重跑的任务", "先完整跑一次抓取。")
            return
        site = self.config.sites.get(str(ctx.get("site", "")))
        if site is None:
            messagebox.showwarning("站点不存在", "配置里已经没有这个站点。")
            return
        if not site.unique_by:
            messagebox.showinfo(
                "无法回写", "站点没有配置 unique_by，补跑后无法安全更新已有输出。"
            )
            return
        if self._failure_count <= 0:
            messagebox.showinfo("没有待重跑项", "失败清单是空的。")
            return

        out_base = Path(str(ctx.get("out_base", "")))
        self._hide_diagnostics()
        self._append("=" * 64)
        self._append(f"重跑失败项：{self._failure_count} 条（{site.key}）")
        self._set_status("重跑失败项…", ACCENT)
        self._retry_thread = threading.Thread(
            target=self._retry_failures_worker,
            args=(site, out_base),
            daemon=True,
        )
        self._retry_thread.start()

    def _retry_failures_worker(self, site: SiteConfig, out_base: Path) -> None:
        try:
            store = FailureStore(failure_path(out_base), site=site.key, logger=logger)
            try:
                with Fetcher(
                    site,
                    logger=logger,
                    storage_state=self._login_state_for(site),
                    **self._network_overrides(),
                ) as fetcher:
                    result = retry_all_failures(
                        site,
                        fetcher,
                        store,
                        logger_=logger,
                        should_stop=self.stop_event.is_set,
                    )
            finally:
                store.close()
            files = merge_outputs(
                out_base,
                site.field_names,
                site.unique_by,
                result.updates,
                site_key=site.key,
                logger_=logger,
            )
            files += merge_outputs(
                out_base,
                site.field_names,
                site.unique_by,
                result.new_updates,
                site_key=site.key,
                only_new=True,
                logger_=logger,
            )
        except Exception as exc:  # noqa: BLE001 - 任何异常都要反馈到界面
            logger.exception("失败重跑出错")
            self.ui_queue.put(("retry_error", str(exc)))
            return
        self.ui_queue.put(("retry_done", result, files))

    def _stop(self) -> None:
        if self._check_running:
            self._cancel_check()
            return
        if self.worker is not None and self.worker.is_alive():
            if self._queue_keys:
                remaining = len(self._queue_keys)
                self._queue_keys.clear()
                self._queue_active = False
                self._append(f"已取消队列中剩余的 {remaining} 个站点。")
            self.pause_event.clear()
            self.stop_event.set()
            self.stop_btn.configure(state="disabled")
            self.pause_btn.configure(state="disabled", text="暂停")
            self.run_state_var.set("正在停止")
            self._run_state_label.configure(fg=WARN)
            self.phase_rail.set_state(state="stopping")
            self._set_hero_flow(self._current_stage, "stopping")
            self._set_status("正在停止…", WARN)
            self._append("收到停止指令：当前条目处理完就停…")
            self._toast("正在停止 · 当前条目处理完即结束", WARN)

    def _toggle_pause(self) -> None:
        if self.worker is None or not self.worker.is_alive():
            return
        if self.pause_event.is_set():
            self.pause_event.clear()
            self.pause_btn.configure(text="暂停")
            self.run_state_var.set("运行中")
            self._run_state_label.configure(fg=ACCENT)
            self.phase_rail.set_state(state="running")
            self._set_hero_flow(self._current_stage, "running")
            self._set_status("运行中 · 已继续", ACCENT)
            self._append("已继续抓取。")
        else:
            self.pause_event.set()
            self.pause_btn.configure(text="继续")
            self.run_state_var.set("已暂停")
            self._run_state_label.configure(fg=WARN)
            self.phase_rail.set_state(state="paused")
            self._set_hero_flow(self._current_stage, "paused")
            self._set_status("已暂停", WARN)
            self._append("已暂停：当前请求处理完会停在页面/条目边界。")

    # ------------------------------------------------------------------
