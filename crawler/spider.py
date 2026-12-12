"""调度层：控制"抓哪些页、按什么顺序抓、一条数据怎么组装"。

列表页始终单线程顺序翻页；详情页可以按需并发（默认 1）：

* 列表页顺序抓取天然礼貌，翻页逻辑也简单；
* 详情页往往是耗时大头，并发只重叠网络等待，输出顺序仍按列表顺序；
* robots 的 Crawl-delay 在 Fetcher 里全局生效，并发不会突破站点要求。

页面级失败（某一页 500、详情页超时）只记错误、继续抓下一页，
不因为一个页面失败就丢掉整轮任务——这是长期跑定时任务的基本要求。
"""

from __future__ import annotations

import json
import logging
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote_plus, urldefrag, urljoin

from .config import SiteConfig
from .fetcher import FetchError, Fetcher
from .parser import (
    extract,
    extract_items,
    extract_items_json,
    find_next_url,
    json_path,
    json_status,
    make_soup,
)
from .snapshot import item_key, item_values
from .urlfill import fill_object, fill_text, fill_url, merge_variables
from .readable import page_content
from .sitemap import collect_rule


class StopCrawl(Exception):
    """在 on_item 回调里抛出，用于提前结束整轮抓取（例如达到 --limit）。"""


class CrawlAborted(Exception):
    """连续失败达到上限时的熔断：停止整轮，避免持续空转或被站点封禁。"""


@dataclass
class Stats:
    """一轮抓取的统计。没有统计就没有优化依据。"""

    pages: int = 0          # 成功抓取的列表页数
    items: int = 0          # 实际写入/回调成功的条数
    duplicates: int = 0     # 被去重掉的条数
    errors: int = 0         # 页面级失败次数（列表页 + 详情页）
    detail_pages: int = 0   # 成功抓取的详情页数
    skipped_details: int = 0  # 因唯一键已存在而提前跳过的详情页
    elapsed: float = 0.0    # 总耗时（秒）
    added: int = 0          # 与上一轮快照比，新增的键数
    changed: int = 0        # 与上一轮快照比，内容变化的键数
    downloads: int = 0      # 成功下载的附件数
    download_errors: int = 0  # 附件下载失败数
    download_bytes: int = 0   # 附件总字节数
    download_resumed: int = 0  # 断点续传成功的附件数
    aborted: bool = False     # 是否因为连续失败被熔断
    abort_reason: str = ""

    def merge(self, other: "Stats") -> None:
        """把另一轮（例如另一个搜索词）的统计加进来，供多查询运行汇总。"""
        for name in (
            "pages", "items", "duplicates", "errors", "detail_pages",
            "skipped_details", "added", "changed", "downloads",
            "download_errors", "download_bytes", "download_resumed",
        ):
            setattr(self, name, getattr(self, name) + getattr(other, name))
        self.elapsed += other.elapsed
        if other.aborted:
            self.aborted = True
            self.abort_reason = other.abort_reason or self.abort_reason


class Spider:
    """按站点配置遍历列表页、可选进入详情页，把每条数据交给 on_item。

    on_item 返回 True 表示"这条要"，False 表示"重复/丢弃"，
    Spider 据此统计 items / duplicates。是否真正写文件由调用方决定。
    """

    def __init__(
        self,
        site: SiteConfig,
        fetcher: Fetcher,
        on_item: Callable[[Dict[str, Any]], bool],
        logger: Optional[logging.Logger] = None,
        should_stop: Optional[Callable[[], bool]] = None,
        on_progress: Optional[Callable[[Stats, str, str], None]] = None,
        should_pause: Optional[Callable[[], bool]] = None,
        on_page_error: Optional[Callable[..., None]] = None,
        should_skip: Optional[Callable[[Dict[str, Any]], bool]] = None,
        keyword: str = "",
        variables: Optional[Dict[str, str]] = None,
        max_items: Optional[int] = None,
        concurrency: int = 1,
        downloader: Optional[Any] = None,
        on_rows: Optional[Callable[[List[Dict[str, Any]], str], List[Dict[str, Any]]]] = None,
        llm_text: bool = False,
        observe_rows: Optional[Callable[[List[Dict[str, Any]]], None]] = None,
        on_first_page: Optional[Callable[[str, str, List[Dict[str, Any]]], None]] = None,
    ) -> None:
        self.site = site
        self.fetcher = fetcher
        self.on_item = on_item
        # 页面级 LLM 钩子：一页的所有列表行先过一遍，再逐条写盘。
        # 返回 None 表示"没处理"，保持原列表。
        self.on_rows = on_rows
        self.observe_rows = observe_rows
        self.on_first_page = on_first_page
        # 站点配了 llm.extract 但没有 extract: 时，顺手抽一份 _llm_text 供 LLM 用；
        # 用完由钩子 pop 掉，不写进 CSV / JSONL。
        self.llm_text = bool(llm_text)
        self.keyword = str(keyword or "").strip()
        # 自定义占位符：站点配置给默认值，界面 / --var 给覆盖值（空值不覆盖）
        self.variables: Dict[str, str] = merge_variables(
            site.variables, variables
        )
        # 条目上限：在抓详情页之前就停，避免 --limit 触发时多抓一条详情
        self.max_items = max_items if max_items and max_items > 0 else None
        self.logger = logger or logging.getLogger(__name__)
        # 详情页并发：只对详情页生效，列表页始终顺序翻页。
        # render: true 用一个浏览器页面串行导航，无法并发，强制回到 1。
        requested = max(1, int(concurrency or 1))
        if site.detail is None:
            requested = 1
        elif site.render and requested > 1:
            self.logger.info(
                "站点启用了 render: true，详情页保持串行抓取（浏览器上下文不支持并发）"
            )
            requested = 1
        self.concurrency = min(requested, 4)
        if self.concurrency > 1:
            self.logger.info(
                "详情页并发 %d：每个并发线程仍按间隔请求，robots Crawl-delay 全局生效",
                self.concurrency,
            )
        self._executor: Optional[ThreadPoolExecutor] = None
        # 抓详情前预检查：唯一键已存在就跳过，省掉整次详情请求。
        # 唯一键若包含详情页字段，详情可能改值，这时不做预检查。
        self.should_skip = should_skip
        self._precheck_ok = bool(
            site.unique_by
            and should_skip is not None
            and (
                site.detail is None
                or not set(site.unique_by) & set(site.detail.fields)
            )
        )
        # GUI 的"停止"按钮通过这个回调生效；命令行不传就永不停止
        self.should_stop = should_stop or (lambda: False)
        # GUI 的"暂停"按钮：在页面/条目边界停下来等待，不会中断正在进行的请求
        self.should_pause = should_pause or (lambda: False)
        # on_progress(stats, phase, url): phase is "list" or "detail"
        self.on_progress = on_progress
        # on_page_error(stage, url, reason[, item])：界面用它展开失败诊断，
        # 失败清单用它保存列表行快照（详情页失败时可据此补全）；命令行可忽略。
        self.on_page_error = on_page_error
        self.stats = Stats()
        self._detail_cache: Dict[str, Dict[str, Any]] = {}
        # 本轮"看到"的条目：唯一键 → 字段值，用于变更告警与差异页。
        # LLM 输出列不参与快照：模型输出即使 temperature=0 也可能轻微波动，
        # 放进快照会让「内容变化」告警每轮误报。
        llm_fields = set(site.llm_output_fields)
        self._snapshot_fields = [
            name for name in site.field_names if name not in llm_fields
        ]
        self.snapshot: Dict[str, Dict[str, Any]] = {}
        # 附件下载器：配置了 download 时由调用方传入
        self.downloader = downloader
        # 连续失败熔断：连续 N 次页面失败就停，避免无意义地空转
        self._consecutive_errors = 0
        self._abort_reason = ""
        self._limit = max(1, int(site.max_consecutive_errors or 8))

    def _wait_if_paused(self) -> None:
        """暂停时以 100ms 粒度等待；停止指令优先于暂停。"""
        while self.should_pause() and not self.should_stop():
            time.sleep(0.1)

    def _report_page_error(
        self,
        stage: str,
        url: str,
        reason: str,
        item: Optional[Dict[str, Any]] = None,
    ) -> None:
        """把页面级失败交给界面 / 失败清单；回调本身出错不能打断抓取。

        同时累计"连续失败"：达到站点配置的 max_consecutive_errors 就熔断，
        避免站点整体不可用时一直重试、白白消耗请求。
        详情页失败时多传一个列表行快照，供失败重跑补全记录；旧的三参数回调
        仍然兼容（先按四个参数调用，TypeError 再退回三个）。
        """
        self._consecutive_errors += 1
        if self._consecutive_errors >= self._limit and not self._abort_reason:
            self._abort_reason = (
                f"连续 {self._consecutive_errors} 次页面失败（最近：{reason}），"
                "已停止本轮；可在站点配置里调大 max_consecutive_errors"
            )
            self.logger.error("熔断：%s", self._abort_reason)
        if self.on_page_error is None:
            return
        try:
            if item is None:
                self.on_page_error(stage, url, reason)
            else:
                try:
                    self.on_page_error(stage, url, reason, item)
                except TypeError:
                    self.on_page_error(stage, url, reason)
        except Exception:  # noqa: BLE001 - 诊断回调不应影响主流程
            self.logger.debug("page error callback failed", exc_info=True)

    def run(self) -> Stats:
        started = time.monotonic()
        if self.site.needs_keyword and not self.keyword:
            raise ValueError("该站点需要关键词：请在启动前输入关键词")
        executor: Optional[ThreadPoolExecutor] = None
        if self.concurrency > 1:
            executor = ThreadPoolExecutor(
                max_workers=self.concurrency, thread_name_prefix="detail"
            )
        self._executor = executor
        try:
            try:
                if self.site.sitemap is not None:
                    # sitemap 模式：页面列表来自 sitemap，不需要 start_urls
                    if self.should_stop():
                        raise StopCrawl()
                    self._crawl_sitemap()
                else:
                    for start_url in self.site.start_urls:
                        if self.should_stop():
                            raise StopCrawl()
                        self._crawl(self._fill_vars(self._fill_keyword(start_url)))
            except StopCrawl:
                self.logger.info("提前结束（达到上限或收到停止指令）")
            except CrawlAborted as exc:
                self.stats.aborted = True
                self.stats.abort_reason = str(exc)
                self.logger.error("熔断结束：%s", exc)
        finally:
            self._executor = None
            if executor is not None:
                # 已提交的详情请求可能还在路上；等它们收尾再让调用方关闭 Fetcher。
                executor.shutdown(wait=True)
            if self.downloader is not None:
                try:
                    self.downloader.close()
                except Exception:  # noqa: BLE001 - 下载收尾失败不影响已抓数据
                    self.logger.debug("关闭下载器失败", exc_info=True)
        if self.downloader is not None:
            self.stats.downloads = int(getattr(self.downloader, "saved", 0))
            self.stats.download_errors = int(getattr(self.downloader, "failed", 0))
            self.stats.download_bytes = int(getattr(self.downloader, "bytes", 0))
            self.stats.download_resumed = int(getattr(self.downloader, "resumed", 0))
        if self.stats.skipped_details:
            self.logger.info(
                "跳过 %d 条已存在的详情页（唯一键命中，未重复请求）",
                self.stats.skipped_details,
            )
        self.stats.elapsed = time.monotonic() - started
        return self.stats

    # ------------------------------------------------------------------
    # URL 模板：{keyword} / {page}
    # ------------------------------------------------------------------

    def _fill_keyword(self, url: str) -> str:
        """把 {keyword} 换成用户输入，按 URL 查询参数规则编码。"""
        return fill_url(url, keyword=self.keyword)

    def _fill_page(self, url: str, page: int) -> str:
        """把 {page} 换成页码；留空时返回原地址。"""
        return fill_url(url, page=page)

    def _fill_cursor(self, url: str, cursor: str) -> str:
        """把 {cursor} 换成当前游标；游标按查询参数规则编码。"""
        return url.replace("{cursor}", quote_plus(str(cursor)))

    def _fill_vars(self, url: str) -> str:
        """把 {oid} 这类站点变量换成实际值；值按查询参数规则编码。"""
        return fill_url(url, variables=self.variables)

    # ------------------------------------------------------------------
    # 请求方式与请求体
    # ------------------------------------------------------------------

    def _request_body(
        self, *, page: Optional[int], cursor: Optional[str]
    ) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        """按配置生成 POST 的 JSON / 表单请求体；GET 返回 (None, None)。"""
        rule = self.site.request
        if rule is None or not rule.is_post:
            return None, None
        if rule.json is not None:
            body = fill_object(
                rule.json,
                keyword=self.keyword,
                variables=self.variables,
                page=page,
                cursor=cursor,
            )
            return body, None  # type: ignore[return-value]
        form = {
            key: fill_text(
                value,
                keyword=self.keyword,
                variables=self.variables,
                page=page,
                cursor=cursor,
            )
            for key, value in (rule.form or {}).items()
        }
        return None, form

    def _send(
        self,
        url: str,
        *,
        page: Optional[int] = None,
        cursor: Optional[str] = None,
    ) -> Any:
        """按站点配置发请求；POST 时把本页的页码 / 游标填进请求体。"""
        rule = self.site.request
        method = rule.method if rule is not None else "GET"
        request = getattr(self.fetcher, "request", None)
        if request is None:  # 测试替身只实现了 get
            return self.fetcher.get(url)
        json_body, form = self._request_body(page=page, cursor=cursor)
        return request(url, method=method, json_body=json_body, form=form)

    def _remember_snapshot(self, item: Dict[str, Any]) -> None:
        """记录本条字段值；失败不影响抓取。"""
        try:
            key = item_key(item, self.site.unique_by, self._snapshot_fields)
            self.snapshot[key] = item_values(item, self._snapshot_fields)
        except Exception:  # noqa: BLE001 - 快照是附加能力
            self.logger.debug("记录快照失败", exc_info=True)

    # ------------------------------------------------------------------
    # 列表页翻页
    # ------------------------------------------------------------------

    def _crawl(self, start_url: str) -> None:
        if self.site.sitemap is not None:
            self._crawl_sitemap()
            return
        rule = self.site.request
        body_paged = rule is not None and rule.has_placeholder("page")
        body_cursor = rule is not None and rule.has_placeholder("cursor")
        # {page} 模板：网址或请求体里有页码就按页续抓
        paged = "{page}" in start_url or body_paged
        cursor_rule = self.site.cursor
        cursor_value = cursor_rule.start if cursor_rule is not None else ""
        if cursor_rule is not None:
            url: Optional[str] = self._fill_cursor(start_url, cursor_value)
        elif paged:
            url = self._fill_page(start_url, 1)
        else:
            url = start_url
        visited: set[str] = set()
        pages = 0
        # 页码 / 游标放在请求体里时，每页网址都一样，不能再用网址判"抓过"
        track_url = not (body_paged or body_cursor)

        # visited 防止"下一页指回自己"造成死循环；
        # Compare without #fragment so a#x and a#y are the same page
        # pages/max_pages 是硬上限，防止配置写错把整站爬完。
        while (
            url
            and pages < self.site.max_pages
            and (not track_url or urldefrag(url)[0] not in visited)
            and not self.should_stop()
        ):
            if track_url:
                visited.add(urldefrag(url)[0])
            if self._abort_reason:
                raise CrawlAborted(self._abort_reason)
            self._wait_if_paused()

            page_no = pages + 1
            try:
                resp = self._send(
                    url,
                    page=page_no if paged else None,
                    cursor=cursor_value if cursor_rule is not None else None,
                )
            except FetchError as exc:
                self.stats.errors += 1
                self.logger.error("列表页抓取失败：%s", exc)
                self._report_page_error("list", url, str(exc))
                break

            pages += 1
            self._consecutive_errors = 0
            self.stats.pages += 1
            self.logger.info("列表页 %d/%d：%s", pages, self.site.max_pages, resp.url)
            if self.on_progress is not None:
                self.on_progress(self.stats, "list", resp.url)

            if self.site.source == "json":
                # JSON 接口源：响应体就是结构化数据，不需要 BeautifulSoup
                try:
                    payload = json.loads(resp.text)
                except ValueError as exc:
                    self.stats.errors += 1
                    self.logger.error("JSON 解析失败：%s", exc)
                    self._report_page_error("list", resp.url, f"JSON 解析失败：{exc}")
                    break
                rows = extract_items_json(payload, self.site)
                next_url = None
                if cursor_rule is not None:
                    ended = bool(
                        cursor_rule.end_path
                        and json_path(payload, cursor_rule.end_path)
                    )
                    next_value = json_path(payload, cursor_rule.path)
                    if ended:
                        self.logger.info("游标翻页结束（%s）", cursor_rule.end_path)
                    elif (
                        rows
                        and pages < self.site.max_pages
                        and next_value not in (None, "", 0, "0", False)
                    ):
                        text = str(next_value)
                        if text == str(cursor_value):
                            self.logger.info("游标没有前进，停止翻页")
                        else:
                            cursor_value = text
                            next_url = self._fill_cursor(start_url, text)
                elif paged and rows and pages < self.site.max_pages:
                    # {page} 模板按页码续抓；没有模板时 JSON 源只抓 1 页
                    next_url = self._fill_page(start_url, pages + 1)
                if not rows:
                    status = json_status(payload)
                    if status is not None and status[0] not in (0, 200):
                        code, message = status
                        reason = f"接口返回业务错误：code={code}"
                        if message:
                            reason += f"，message={message}"
                        self.stats.errors += 1
                        self.logger.error("%s", reason)
                        self._report_page_error("list", resp.url, reason)
                        url = None
                        break
            else:
                soup = make_soup(resp.text)
                rows = extract_items(soup, self.site, resp.url)
                if self.site.detail is None and (
                    self.site.extract is not None
                    or (self.llm_text and len(rows) == 1)
                ):
                    # 没有详情页时，正文从当前列表页取：
                    # * 配了 extract：沿用原行为，适合「每页一篇」；
                    # * 只为 LLM 抽正文：只在单条页面挂 _llm_text，多条的列表页
                    #   改用行内字段拼文本，避免每行都拿到整页正文。
                    for row in rows:
                        self._attach_content(row, soup, resp.url)
                if paged:
                    # 搜索类页面常用 ?page=N；按钮型“下一页”取不到 href 时也能翻
                    next_url = (
                        self._fill_page(start_url, pages + 1)
                        if rows and pages < self.site.max_pages
                        else None
                    )
                else:
                    next_url = find_next_url(soup, resp.url, self.site.next_rule)

            if not rows:
                # 静默 0 条是最难排查的故障，这里显式告警并给出排查命令
                containers = " / ".join(self.site.list_rule.all_containers)
                if self.site.source == "json":
                    self.logger.warning(
                        "接口未命中任何条目（container=%r），请运行 check 命令核对点路径",
                        containers,
                    )
                else:
                    self.logger.warning(
                        "列表选择器未命中任何条目（container=%r），请运行 check 命令核对选择器",
                        containers,
                    )

            if self.on_first_page is not None:
                self.on_first_page(resp.text, resp.url, rows)
                self.on_first_page = None
            if self.observe_rows is not None:
                self.observe_rows(rows)
            rows = self._apply_row_hook(rows, resp.url)
            self._handle_rows(rows, resp.url)

            url = next_url
            if track_url and url and urldefrag(url)[0] in visited:
                self.logger.info("下一页指回已抓过的页面，停止翻页")
                url = None

        if url and pages >= self.site.max_pages:
            self.logger.info("达到 max_pages=%d，停止翻页", self.site.max_pages)

    # ------------------------------------------------------------------
    # sitemap 模式与正文提取（实验功能，1.38.0）
    # ------------------------------------------------------------------

    def _crawl_sitemap(self) -> None:
        """sitemap 模式：把它列出的每个网址当一页抽条目，不走翻页。

        适合「一篇一个 URL」的站点（博客、文档、新闻）。页数上限看
        ``sitemap.max_urls``，``max_pages`` 在这种模式下不参与。
        """
        rule = self.site.sitemap
        if rule is None:
            return
        fetch_bytes = getattr(self.fetcher, "get_bytes", None)
        if fetch_bytes is None:
            self.logger.warning("抓取器不支持 get_bytes，sitemap 模式跳过")
            return

        urls = collect_rule(fetch_bytes, rule, logger=self.logger)
        if not urls:
            self.logger.warning("sitemap 没有可用页面：%s", rule.url)
            self._report_page_error("list", rule.url, "sitemap 没有可用页面")
            return
        self.logger.info("sitemap 共 %d 个页面，开始逐一抽取", len(urls))

        pages = 0
        for url in urls:
            if self.should_stop():
                raise StopCrawl()
            if self._abort_reason:
                raise CrawlAborted(self._abort_reason)
            self._wait_if_paused()
            try:
                resp = self._send(url)
            except FetchError as exc:
                self.stats.errors += 1
                self.logger.error("sitemap 页面抓取失败：%s", exc)
                self._report_page_error("list", url, str(exc))
                continue

            pages += 1
            self.stats.pages += 1
            self._consecutive_errors = 0
            self.logger.info("sitemap 页面 %d/%d：%s", pages, len(urls), resp.url)
            if self.on_progress is not None:
                self.on_progress(self.stats, "list", resp.url)

            soup = make_soup(resp.text)
            rows = extract_items(soup, self.site, resp.url)
            if not rows:
                self.logger.warning("sitemap 页面未命中条目：%s", resp.url)
            elif self.site.detail is None and (
                self.site.extract is not None
                or (self.llm_text and len(rows) == 1)
            ):
                for row in rows:
                    self._attach_content(row, soup, resp.url)
            if self.observe_rows is not None:
                self.observe_rows(rows)
            rows = self._apply_row_hook(rows, resp.url)
            self._handle_rows(rows, resp.url)

        self.logger.info("sitemap 抓取结束：%d 个页面", pages)

    def _attach_content(self, item: Dict[str, Any], soup: Any, base_url: str) -> None:
        """给条目补 ``_text`` / ``_markdown``；提取失败不影响这条数据。

        站点没配 ``extract`` 但配了 ``llm.extract`` 时，只抽一份 ``_llm_text``
        给 LLM 用；钩子用完会删掉，不进入输出文件。
        """
        rule = self.site.extract
        if rule is None:
            if not self.llm_text:
                return
            try:
                text, _ = page_content(
                    soup, base_url=base_url, min_chars=0, markdown=False
                )
            except Exception:  # noqa: BLE001 - 正文提取是附加能力
                self.logger.debug("LLM 正文提取失败", exc_info=True)
                return
            if text:
                item["_llm_text"] = text
            return
        try:
            text, markdown = page_content(
                soup,
                base_url=base_url,
                min_chars=rule.min_chars,
                markdown=rule.markdown,
            )
        except Exception:  # noqa: BLE001 - 正文提取是附加能力
            self.logger.debug("正文提取失败", exc_info=True)
            return
        if rule.main and text:
            item["_text"] = text
        if rule.markdown and markdown:
            item["_markdown"] = markdown

    # ------------------------------------------------------------------
    # 单条数据：列表字段 + 可选详情字段
    # ------------------------------------------------------------------

    def _raise_if_limited(self) -> None:
        """停止指令、条数上限或熔断：在提交详情请求之前先检查，避免多抓。"""
        if self._abort_reason:
            raise CrawlAborted(self._abort_reason)
        if self.should_stop() or (
            self.max_items is not None and self.stats.items >= self.max_items
        ):
            raise StopCrawl()

    def _download_attachment(self, item: Dict[str, Any]) -> None:
        """条目写入成功后下载附件；失败只记统计，不影响这一条数据。"""
        if self.downloader is None:
            return
        try:
            path = self.downloader.handle(item)
        except Exception as exc:  # noqa: BLE001 - 下载是附加能力
            self.stats.download_errors += 1
            self.logger.warning("附件下载异常：%s", exc)
            return
        if path is not None:
            self.stats.downloads += 1
            try:
                self.stats.download_bytes += path.stat().st_size
            except OSError:
                pass

    def _apply_row_hook(
        self, rows: List[Dict[str, Any]], base_url: str
    ) -> List[Dict[str, Any]]:
        """页面级增强钩子；返回 None / 非列表时保留原数据。"""
        if self.on_rows is None or not rows:
            return rows
        try:
            enriched = self.on_rows(rows, base_url)
        except Exception:  # noqa: BLE001 - 钩子失败不能影响抓取
            self.logger.debug("页面级钩子失败，保留原数据", exc_info=True)
            return rows
        return enriched if isinstance(enriched, list) else rows

    def _handle_rows(self, rows: List[Dict[str, Any]], base_url: str) -> None:
        if self.concurrency <= 1:
            for row in rows:
                self._raise_if_limited()
                self._wait_if_paused()
                self._handle_item(row, base_url)
            return

        # 按并发数分批：每批最多 N 条同时抓详情，再按列表顺序合并，
        # 这样输出顺序不变，也不会一次提交整页导致内存和请求突增。
        step = self.concurrency
        for start in range(0, len(rows), step):
            self._raise_if_limited()
            self._wait_if_paused()
            self._handle_chunk(rows[start:start + step], base_url)

    def _handle_chunk(self, rows: List[Dict[str, Any]], base_url: str) -> None:
        """一批内并发抓详情，再按列表顺序逐条合并与写盘。"""
        prepared: List[Tuple[Dict[str, Any], Optional[str], Optional[Future]]] = []
        futures: Dict[str, Future] = {}

        for row in rows:
            item = dict(row)
            self._remember_snapshot(item)
            if self._precheck_ok and self.should_skip is not None:
                try:
                    if self.should_skip(item):
                        self.stats.skipped_details += 1
                        self.stats.duplicates += 1
                        self.logger.debug("唯一键已存在，跳过详情页")
                        continue
                except Exception:  # noqa: BLE001 - 预检查失败时继续正常抓取
                    self.logger.debug("跳过预检查失败", exc_info=True)

            detail_url: Optional[str] = None
            future: Optional[Future] = None
            if self.site.detail:
                raw_url = str(item.get(self.site.detail.url_from) or "").strip()
                if raw_url:
                    detail_url = urljoin(base_url, raw_url)
                    cached = self._detail_cache.get(detail_url)
                    if cached is not None:
                        # 本轮已抓过同一个详情地址，直接复用，不再请求
                        item.update(cached)
                        detail_url = None
                    else:
                        # 同一批里出现重复地址时只提交一次，共用同一个 future
                        future = futures.get(detail_url)
                        if future is None:
                            if self._executor is None:
                                raise RuntimeError("详情并发未初始化")
                            future = self._executor.submit(
                                self._fetch_detail_data, detail_url
                            )
                            futures[detail_url] = future
            prepared.append((item, detail_url, future))

        seen_details: set[str] = set()
        for item, detail_url, future in prepared:
            self._wait_if_paused()
            if future is not None and detail_url is not None:
                try:
                    data = future.result()
                except FetchError as exc:
                    # 详情页失败不丢整条数据：列表字段通常已经够用了
                    self.stats.errors += 1
                    self.logger.warning("详情页抓取失败，保留列表字段：%s", exc)
                    self._report_page_error("detail", detail_url, str(exc), item=dict(item))
                else:
                    if detail_url not in seen_details:
                        seen_details.add(detail_url)
                        self.stats.detail_pages += 1
                        self._consecutive_errors = 0
                        if self.on_progress is not None:
                            self.on_progress(self.stats, "detail", detail_url)
                        self._remember_detail(detail_url, data)
                    item.update(data)

            self._remember_snapshot(item)
            self._raise_if_limited()
            if self.on_item(item):
                self.stats.items += 1
                self._download_attachment(item)
            else:
                self.stats.duplicates += 1

    def _handle_item(self, row: Dict[str, Any], base_url: str) -> None:
        item = dict(row)
        self._remember_snapshot(item)

        if self._precheck_ok and self.should_skip is not None:
            try:
                if self.should_skip(item):
                    self.stats.skipped_details += 1
                    self.stats.duplicates += 1
                    self.logger.debug("唯一键已存在，跳过详情页")
                    return
            except Exception:  # noqa: BLE001 - 预检查失败时继续正常抓取
                self.logger.debug("跳过预检查失败", exc_info=True)

        if self.site.detail:
            raw_url = str(item.get(self.site.detail.url_from) or "").strip()
            if raw_url:
                detail_url = urljoin(base_url, raw_url)
                try:
                    item.update(self._fetch_detail(detail_url))
                except FetchError as exc:
                    # 详情页失败不丢整条数据：列表字段通常已经够用了
                    self.stats.errors += 1
                    self.logger.warning("详情页抓取失败，保留列表字段：%s", exc)
                    self._report_page_error("detail", detail_url, str(exc), item=dict(item))

        self._remember_snapshot(item)
        if self.on_item(item):
            self.stats.items += 1
            self._download_attachment(item)
        else:
            self.stats.duplicates += 1

    # Cap detail-page cache so huge sites cannot blow memory
    _DETAIL_CACHE_MAX = 10_000

    def _fetch_detail(self, url: str) -> Dict[str, Any]:
        """串行路径：抓详情页并抽取字段；同一 URL 只抓一次。"""
        if url in self._detail_cache:
            return self._detail_cache[url]

        data = self._fetch_detail_data(url)
        self._consecutive_errors = 0
        self.stats.detail_pages += 1
        if self.on_progress is not None:
            self.on_progress(self.stats, "detail", url)
        self._remember_detail(url, data)
        return data

    def _fetch_detail_data(self, url: str) -> Dict[str, Any]:
        """只做请求与解析，可在工作线程执行；统计必须回主线程更新。"""
        # Fetcher 支持 get_detail（详情页用 detail_actions）；测试替身只有 get
        fetch_detail = getattr(self.fetcher, "get_detail", None)
        resp = fetch_detail(url) if fetch_detail is not None else self.fetcher.get(url)
        soup = make_soup(resp.text)
        data = extract(soup, self.site.detail.fields, resp.url)
        if self.site.extract is not None or self.llm_text:
            # 正文 / Markdown 从详情页取，和详情字段一起写进这一条
            self._attach_content(data, soup, resp.url)

        # 空值不要覆盖列表页已有的同名字段
        return {
            key: value for key, value in data.items() if value not in (None, "", [])
        }

    def _remember_detail(self, url: str, data: Dict[str, Any]) -> None:
        if len(self._detail_cache) >= self._DETAIL_CACHE_MAX:
            drop = self._DETAIL_CACHE_MAX // 2
            for old_key in list(self._detail_cache)[:drop]:
                del self._detail_cache[old_key]
            self.logger.debug("detail cache full, dropped %d oldest entries", drop)
        self._detail_cache[url] = data
