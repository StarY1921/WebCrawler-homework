# -*- coding: utf-8 -*-
"""Selector assistant: one-page fetch + hit stats + sample preview.

Shared by CLI ``check`` and the GUI \"试选/校验选择器\" button so both paths
give the same numbers.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import quote_plus


from .config import SiteConfig
from .fetcher import FetchError, Fetcher
from .parser import extract_items, extract_items_json, find_next_url, json_status, make_soup
from .sitemap import collect_rule


@dataclass
class FieldStat:
    name: str
    filled: int
    empty: int

    @property
    def total(self) -> int:
        return self.filled + self.empty

    @property
    def fill_rate(self) -> float:
        return (self.filled / self.total) if self.total else 0.0


@dataclass
class SelectorReport:
    url: str
    final_url: str
    status: int
    encoding: Optional[str]
    page_chars: int
    container: str
    hits: int
    source: str = "html"          # html / json，决定报告里叫「选择器」还是「点路径」
    fields: List[FieldStat] = field(default_factory=list)
    samples: List[Dict[str, Any]] = field(default_factory=list)
    next_url: Optional[str] = None
    hints: List[str] = field(default_factory=list)
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.hits > 0


def _container_label(site: SiteConfig) -> str:
    return " / ".join(site.list_rule.all_containers)


def _is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, dict)):
        return len(value) == 0
    return False


def _field_stats(items: Sequence[Dict[str, Any]], names: Sequence[str]) -> List[FieldStat]:
    stats: List[FieldStat] = []
    for name in names:
        filled = 0
        empty = 0
        for item in items:
            if _is_empty(item.get(name)):
                empty += 1
            else:
                filled += 1
        stats.append(FieldStat(name=name, filled=filled, empty=empty))
    return stats


def _build_hints(
    site: SiteConfig,
    *,
    hits: int,
    fields: Sequence[FieldStat],
    next_url: Optional[str],
    status: int,
) -> List[str]:
    hints: List[str] = []
    if status >= 400:
        hints.append(f"HTTP {status}：页面可能需要登录、Cookie 或更完整的请求头。")
    if hits == 0:
        if site.source == "json":
            hints.extend(
                [
                    "接口里没取到数组。可按下面顺序排查：",
                    "1) container 是否为取数组的点路径（如 data.list），大小写敏感。",
                    "2) 接口是否要求 Referer / Cookie？先确认直接访问能拿到完整 JSON。",
                    "3) 响应里是否带错误码（如 code/message）？错误响应不会有数据数组。",
                ]
            )
            return hints
        hints.extend(
            [
                "容器选择器未命中任何条目。可按下面顺序排查：",
                "1) 页面是否 JS 渲染？可在站点配置里开 render: true，或先找 XHR/JSON 接口。",
                "2) 选择器是否写错？浏览器 Elements 里右键目标 → Copy → Copy selector 对照。",
                "3) 内容是否在 iframe 里？requests 只能拿到外层 HTML。",
                "4) 是否被风控？看状态码和页面标题，必要时补 Header/降低频率。",
            ]
        )
        return hints

    weak = [f for f in fields if f.total and f.fill_rate < 0.5]
    empty_all = [f for f in fields if f.total and f.filled == 0]
    if empty_all:
        names = ", ".join(f.name for f in empty_all)
        hints.append(
            f"字段全部为空：{names}。多半是选择器/属性写错，或值在详情页（需配 detail）。"
        )
    elif weak:
        names = ", ".join(f"{f.name}({f.fill_rate:.0%})" for f in weak)
        hints.append(
            f"字段填充率偏低：{names}。可能是部分条目结构不同，或选到了可选节点。"
        )

    if site.max_pages > 1 and site.next_rule is not None and not next_url:
        hints.append(
            "配置了翻页但未解析到下一页链接：检查 next.selector / attr，或确认已是最后一页。"
        )

    if site.detail is not None:
        link_field = site.detail.url_from
        link_stat = next((f for f in fields if f.name == link_field), None)
        if link_stat is not None and link_stat.filled == 0:
            hints.append(
                f"详情页 url_from={link_field!r} 在列表里全空，进入详情前请先修好该链接字段。"
            )

    if not hints:
        hints.append("选择器看起来正常。可用「开始抓取」小范围试跑，或调大 show 看更多样例。")
    return hints


def analyze_page(site: SiteConfig, text: str, base_url: str, *, show: int = 3) -> SelectorReport:
    """纯分析（不发请求）：HTML 走选择器，JSON 源走点路径。

    测试可以直接喂 fixture 文本，不必起服务。
    """
    if site.source == "json":
        return _analyze_json(site, text, base_url, show=show)

    soup = make_soup(text)
    items = extract_items(soup, site, base_url)
    hits = len(items)
    # Only list fields for fill-rate (detail needs extra requests)
    list_names = list(site.list_rule.fields)
    fields = _field_stats(items, list_names)
    show_n = max(0, int(show))
    samples = items[:show_n]
    next_url = find_next_url(soup, base_url, site.next_rule)
    hints = _build_hints(
        site, hits=hits, fields=fields, next_url=next_url, status=200
    )
    containers = " / ".join(site.list_rule.all_containers)
    return SelectorReport(
        url=base_url,
        final_url=base_url,
        status=200,
        encoding=None,
        page_chars=len(text),
        container=containers,
        hits=hits,
        source=site.source,
        fields=fields,
        samples=samples,
        next_url=next_url,
        hints=hints,
    )


def _analyze_json(site: SiteConfig, text: str, base_url: str, *, show: int) -> SelectorReport:
    try:
        payload = json.loads(text)
    except ValueError as exc:
        return SelectorReport(
            url=base_url,
            final_url=base_url,
            status=200,
            encoding=None,
            page_chars=len(text),
            container=_container_label(site),
            hits=0,
            source=site.source,
            error=f"响应不是合法 JSON：{exc}",
            hints=["接口返回的不是 JSON：确认 URL 指向 API 而不是网页，必要时补请求头。"],
        )

    items = extract_items_json(payload, site)
    hits = len(items)
    list_names = list(site.list_rule.fields)
    fields = _field_stats(items, list_names)
    samples = items[: max(0, int(show))]
    hints = _build_hints(site, hits=hits, fields=fields, next_url=None, status=200)
    error = None
    if hits == 0:
        status = json_status(payload)
        if status is not None and status[0] not in (0, 200):
            code, message = status
            error = f"接口返回业务错误：code={code}"
            if message:
                error += f"，message={message}"
            hints = [
                error,
                "这不是选择器问题：先处理接口风控 / 参数 / 登录，再重新检查。",
            ]
    return SelectorReport(
        url=base_url,
        final_url=base_url,
        status=200,
        encoding=None,
        page_chars=len(text),
        container=_container_label(site),
        hits=hits,
        source=site.source,
        fields=fields,
        samples=samples,
        next_url=None,
        error=error,
        hints=hints,
    )


def fill_check_url(
    site: SiteConfig,
    url: Optional[str] = None,
    keyword: str = "",
    variables: Optional[Dict[str, str]] = None,
) -> str:
    """检查只抓第一页：{keyword} 用用户输入，{page} 固定为 1，其余变量按站点配置填。"""
    from .urlfill import fill_url, merge_variables

    target = (url or site.entry_url).strip()
    merged = merge_variables(site.variables, variables)
    target = fill_url(target, keyword=keyword or "", variables=merged, page=1)
    if site.cursor is not None:
        target = target.replace("{cursor}", quote_plus(site.cursor.start))
    return target


def _request_kwargs(
    site: SiteConfig,
    *,
    keyword: str = "",
    variables: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """检查首屏时按站点配置生成 POST 请求体（页码 1 / 游标起点）。"""
    from .urlfill import fill_object, fill_text, merge_variables

    rule = site.request
    if rule is None or not rule.is_post:
        return {}
    values = dict(
        keyword=keyword or "",
        variables=merge_variables(site.variables, variables),
        page=1,
        cursor=site.cursor.start if site.cursor is not None else None,
    )
    if rule.json is not None:
        return {"method": "POST", "json_body": fill_object(rule.json, **values)}
    form = {
        key: fill_text(value, **values)
        for key, value in (rule.form or {}).items()
    }
    return {"method": "POST", "form": form}


def run_selector_check(
    site: SiteConfig,
    *,
    url: Optional[str] = None,
    keyword: str = "",
    variables: Optional[Dict[str, str]] = None,
    storage_state: Optional[str] = None,
    show: int = 3,
    respect_robots: Optional[bool] = None,
    user_agent: Optional[str] = None,
    proxy: Optional[str] = None,
    user_agents: Optional[Sequence[str]] = None,
    proxies: Optional[Sequence[str]] = None,
    cookie: Optional[str] = None,
) -> SelectorReport:
    """Fetch one page and return a structured selector report."""
    sitemap = site.sitemap if not url and not site.start_urls else None
    target = sitemap.url if sitemap is not None else fill_check_url(site, url, keyword, variables)
    try:
        with Fetcher(
            site,
            respect_robots=respect_robots,
            user_agent=user_agent,
            proxy=proxy,
            user_agents=list(user_agents) if user_agents else None,
            proxies=list(proxies) if proxies else None,
            cookie=cookie,
            storage_state=storage_state,
        ) as fetcher:
            if sitemap is not None:
                pages = collect_rule(fetcher.get_bytes, sitemap, max_urls=1, logger=fetcher.logger)
                if not pages:
                    raise FetchError("sitemap 没有可用页面，请检查索引、过滤条件或用 --url 指定样例页面")
                target = pages[0]
            resp = fetcher.request(
                target,
                **_request_kwargs(site, keyword=keyword, variables=variables),
            )
    except FetchError as exc:
        return SelectorReport(
            url=target,
            final_url=target,
            status=0,
            encoding=None,
            page_chars=0,
            container=_container_label(site),
            hits=0,
            error=str(exc),
            hints=[
                f"抓取失败：{exc}",
                "可检查网络、URL、robots.txt，或临时使用 --no-robots（仅在有权抓取时）。",
            ],
        )

    report = analyze_page(site, resp.text, resp.url, show=show)
    report.url = target
    report.final_url = resp.url
    report.status = resp.status
    report.encoding = resp.encoding
    report.page_chars = len(resp.text)
    if not report.error:
        report.hints = _build_hints(
            site,
            hits=report.hits,
            fields=report.fields,
            next_url=report.next_url,
            status=resp.status,
        )
    return report


def format_report_text(report: SelectorReport, *, width: int = 68) -> str:
    """Human-readable multi-line text for CLI / log panel."""
    lines: List[str] = []
    bar = "=" * width
    lines.append(bar)
    if report.error:
        lines.append("结果         : 失败")
        lines.append(f"URL          : {report.url}")
        lines.append(f"错误         : {report.error}")
        lines.append(bar)
        for hint in report.hints:
            lines.append(f"  · {hint}")
        return "\n".join(lines)

    lines.append(f"URL          : {report.final_url}")
    if report.final_url != report.url:
        lines.append(f"请求地址     : {report.url}")
    lines.append(f"状态码       : {report.status}")
    lines.append(f"编码         : {report.encoding or '（未知）'}")
    lines.append(f"页面大小     : {report.page_chars:,} 字符")
    container_label = "容器点路径" if report.source == "json" else "容器选择器"
    lines.append(f"{container_label}   : {report.container}")
    lines.append(f"命中条数     : {report.hits}")
    lines.append(bar)

    if report.fields:
        lines.append("字段填充率   :")
        name_w = max(len(f.name) for f in report.fields)
        for fs in report.fields:
            rate = f"{fs.fill_rate:6.1%}"
            lines.append(
                f"  {fs.name:<{name_w}}  {rate}  "
                f"（非空 {fs.filled} / 空 {fs.empty}）"
            )
        lines.append(bar)

    if report.samples:
        import json

        for index, item in enumerate(report.samples, start=1):
            lines.append(f"样例 {index}：")
            lines.append(json.dumps(item, ensure_ascii=False, indent=2))
        lines.append(bar)

    lines.append(
        f"下一页       : {report.next_url or '（无；可能只有一页，或 next 选择器未命中）'}"
    )
    if report.hints:
        lines.append("提示：")
        for hint in report.hints:
            lines.append(f"  · {hint}")
    return "\n".join(lines)
