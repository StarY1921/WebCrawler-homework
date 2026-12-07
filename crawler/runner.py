"""一次抓取的用例：命令行和界面共用这一份编排。

以前 ``cli.py`` 和 ``ui/panels/crawl.py`` 各自组装 Pipeline、失败清单、
Fetcher、Downloader 和 Spider。两边只要有一处加了快照、告警或质量报告，
另一处就容易漏。这里把组装、关闭顺序和运行期覆盖收成一个对象。

覆盖值（页数、间隔、抖动、临时 sitemap / 正文提取）写在 ``CrawlRequest`` 上，
只作用到本次使用的配置副本，不写回调用方手里的 ``SiteConfig``。
界面切站点、简单模式重跑时，读到的仍是配置文件里的默认值。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .config import ExtractRule, SiteConfig, SitemapRule
from .download import Downloader
from .failures import FailureStore, failure_path
from .fetcher import Fetcher
from .http_cache import cache_path_for
from .pipeline import Pipeline
from .snapshot import ChangeReport, compare_and_save
from .spider import Spider, Stats, StopCrawl


# 准备登录态：返回 (主登录态, 备用登录态)。命令行的账号保底走这个回调，
# 这样账号登录失败时，已经打开的输出文件仍会按原顺序关掉。
PrepareStorageState = Callable[[], tuple[Optional[str], List[str]]]


@dataclass
class CrawlRequest:
    """一次抓取的输入。``site`` 只读；本次覆盖放在其余字段上。"""

    site: SiteConfig
    output: str | Path
    formats: List[str]
    limit: Optional[int] = None
    keyword: str = ""
    variables: Dict[str, str] = field(default_factory=dict)
    concurrency: int = 1
    storage_state: Optional[str] = None
    fallback_states: List[str] = field(default_factory=list)
    use_cache: bool = True
    cache_path: Optional[Path] = None
    dry_run: bool = False
    respect_robots: Optional[bool] = None
    user_agent: Optional[str] = None
    user_agents: Optional[List[str]] = None
    proxies: Optional[List[str]] = None
    proxy: Optional[str] = None
    cookie: Optional[str] = None
    mysql: Optional[Dict[str, Any]] = None
    download_base_dir: Optional[Path] = None
    # None 表示沿用站点配置；0 或负数的 limit 表示不限条数。
    max_pages: Optional[int] = None
    delay: Optional[float] = None
    jitter: Optional[float] = None
    sitemap: Optional[SitemapRule] = None
    extract: Optional[ExtractRule] = None
    prepare_storage_state: Optional[PrepareStorageState] = None


@dataclass
class RunEvents:
    """进度怎么展示由调用方决定。没传的回调就跳过。

    ``on_item(item, accepted, count)``：``accepted`` 为这条是否写入，
    ``count`` 是本轮已写入条数（重复条不增加）。
    ``on_page_error`` 在失败清单记下之后调用，签名与 Spider 相同。
    """

    on_item: Optional[Callable[[Dict[str, Any], bool, int], None]] = None
    on_progress: Optional[Callable[[Stats, str, str], None]] = None
    on_page_error: Optional[Callable[..., None]] = None
    should_stop: Optional[Callable[[], bool]] = None
    should_pause: Optional[Callable[[], bool]] = None


@dataclass
class RunResult:
    """一次抓取的结果。``pipeline`` 已经关闭，只用于打印累计条数和质量报告。"""

    stats: Stats
    pending_failures: int
    cache_hits: int
    risk: Optional[Dict[str, Any]]
    snapshot: Optional[Dict[str, Dict[str, Any]]]
    output_paths: List[Path]
    change: Optional[ChangeReport] = None
    pipeline: Optional[Pipeline] = None


def _site_for_run(site: SiteConfig, request: CrawlRequest) -> SiteConfig:
    """把本次覆盖应用到副本上。没有任何覆盖时直接用原对象。"""
    changes: Dict[str, Any] = {}
    if request.max_pages is not None:
        changes["max_pages"] = request.max_pages
    if request.delay is not None:
        changes["delay"] = request.delay
    if request.jitter is not None:
        changes["jitter"] = request.jitter
    if request.sitemap is not None:
        changes["sitemap"] = request.sitemap
    if request.extract is not None:
        changes["extract"] = request.extract
    if not changes:
        return site
    return replace(site, **changes)


class CrawlRunner:
    """按 ``CrawlRequest`` 跑完一轮，并按固定顺序关闭失败清单和输出。"""

    def __init__(
        self,
        request: CrawlRequest,
        *,
        logger: Optional[logging.Logger] = None,
        events: Optional[RunEvents] = None,
        fetcher_logger: Optional[logging.Logger] = None,
    ) -> None:
        self.request = request
        self.logger = logger or logging.getLogger("crawler")
        self.events = events or RunEvents()
        # 界面把日志打到名为 crawler 的记录器上；命令行沿用 Fetcher 自己的记录器。
        self.fetcher_logger = fetcher_logger

    def run(self) -> RunResult:
        request = self.request
        events = self.events
        logger = self.logger
        run_site = _site_for_run(request.site, request)
        item_limit = request.limit if request.limit and request.limit > 0 else None

        pipeline: Optional[Pipeline] = None
        failure_store: Optional[FailureStore] = None
        if not request.dry_run:
            pipeline = Pipeline(
                request.output,
                request.formats,
                run_site.field_names,
                run_site.unique_by,
                logger=logger,
                site_key=run_site.key,
                mysql=request.mysql,
            )
            failure_store = FailureStore(
                failure_path(request.output), site=run_site.key, logger=logger
            )

        accepted = 0
        spider: Optional[Spider] = None
        stats: Optional[Stats] = None
        cache_hits = 0
        risk: Optional[Dict[str, Any]] = None
        pending = 0

        def on_page_error(
            stage: str,
            url: str,
            reason: str,
            item: Optional[Dict[str, Any]] = None,
        ) -> None:
            if failure_store is not None:
                failure_store.record(stage, url, reason, item=item)
            if events.on_page_error is not None:
                events.on_page_error(stage, url, reason, item)

        def on_item(item: Dict[str, Any]) -> bool:
            nonlocal accepted
            if events.should_stop is not None and events.should_stop():
                raise StopCrawl()
            if item_limit is not None and accepted >= item_limit:
                raise StopCrawl()
            ok = True if pipeline is None else pipeline.add(item)
            if ok:
                accepted += 1
            if events.on_item is not None:
                events.on_item(item, ok, accepted)
            return ok

        try:
            if request.prepare_storage_state is not None:
                state, fallback = request.prepare_storage_state()
            else:
                state = request.storage_state
                fallback = list(request.fallback_states)
            cache_path = request.cache_path
            if cache_path is None and request.use_cache:
                cache_path = cache_path_for(request.output)
            with Fetcher(
                run_site,
                respect_robots=request.respect_robots,
                user_agent=request.user_agent,
                user_agents=request.user_agents,
                proxies=request.proxies,
                proxy=request.proxy,
                cookie=request.cookie,
                storage_state=state,
                fallback_states=fallback,
                use_cache=request.use_cache,
                cache_path=cache_path,
                logger=self.fetcher_logger,
            ) as fetcher:
                downloader = None
                if run_site.download is not None and not request.dry_run:
                    downloader = Downloader(
                        run_site.download,
                        fetcher,
                        logger=logger,
                        base_dir=request.download_base_dir,
                    )
                spider = Spider(
                    run_site,
                    fetcher,
                    on_item,
                    logger,
                    keyword=request.keyword,
                    variables=request.variables,
                    max_items=item_limit,
                    should_skip=pipeline.contains if pipeline is not None else None,
                    on_page_error=on_page_error,
                    on_progress=events.on_progress,
                    should_stop=events.should_stop,
                    should_pause=events.should_pause,
                    concurrency=request.concurrency,
                    downloader=downloader,
                )
                stats = spider.run()
                cache_hits = fetcher.cache_hits
                risk = fetcher.risk_summary()
                if failure_store is not None:
                    pending = failure_store.count_pending()
        finally:
            # 先关失败清单，再关输出。和原来的命令行顺序一致。
            if failure_store is not None:
                failure_store.close()
            if pipeline is not None:
                pipeline.close()

        change = None
        if (
            spider is not None
            and stats is not None
            and stats.errors == 0
            and spider.snapshot
        ):
            change = compare_and_save(
                request.output,
                spider.snapshot,
                site_key=run_site.key,
                field_names=run_site.field_names,
                save=not request.dry_run,
            )
            stats.added = change.added
            stats.changed = change.changed

        if stats is None:
            # Fetcher 在交出 stats 之前失败时，异常已经从 try 里抛出。
            raise RuntimeError("抓取没有产生统计")

        return RunResult(
            stats=stats,
            pending_failures=pending,
            cache_hits=cache_hits,
            risk=risk,
            snapshot=dict(spider.snapshot) if spider is not None else None,
            output_paths=list(pipeline.paths) if pipeline is not None else [],
            change=change,
            pipeline=pipeline,
        )
