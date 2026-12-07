"""Sitemap 解析（实验功能，1.38.0）。

支持标准 ``<urlset>`` 与 ``<sitemapindex>``（可递归跟随子 sitemap）、``.xml.gz``
以及常见的 GBK 页面；只做解析，抓取与递归由调用方（``Spider``）负责，便于复用
现有的限速、robots 与登录态。

写法参考 Scrapy 的 ``SitemapSpider``：先取 loc 列表，再按 include / exclude
过滤，最后按 ``max_urls`` 截断。
"""

from __future__ import annotations

import gzip
import xml.etree.ElementTree as ET
from typing import List, Optional, Tuple

from .config import SitemapRule

MAX_SITEMAP_BYTES = 8 * 1024 * 1024


class SitemapError(ValueError):
    """sitemap 无法解析（不是 XML、根节点不认识等）。"""


def decode(data: bytes) -> str:
    """处理 gzip 与常见编码；解不开时用替换字符兜底，避免整轮失败。"""
    if data[:2] == b"\x1f\x8b":
        try:
            data = gzip.decompress(data)
        except OSError as exc:  # 截断的 gz：按原样解码，交给 XML 解析器报错
            raise SitemapError(f"sitemap 是 gzip 但解压失败：{exc}") from exc
    for encoding in ("utf-8", "gbk", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child_text(element: ET.Element, name: str) -> str:
    for child in element:
        if _local(child.tag) == name:
            return (child.text or "").strip()
    return ""


def parse(text: str) -> Tuple[List[Tuple[str, str]], List[str]]:
    """返回 ``(页面 [(loc, lastmod)], 子 sitemap [loc])``。

    ``lastmod`` 可能为空字符串；调用方自行决定要不要用。
    """
    stripped = text.lstrip()
    if not stripped:
        raise SitemapError("sitemap 内容为空")
    try:
        root = ET.fromstring(stripped)
    except ET.ParseError as exc:
        raise SitemapError(f"sitemap 不是合法 XML：{exc}") from exc

    kind = _local(root.tag)
    if kind not in ("urlset", "sitemapindex"):
        raise SitemapError(f"不认识的 sitemap 根节点：{kind or root.tag!r}")

    pages: List[Tuple[str, str]] = []
    children: List[str] = []
    for element in root:
        child_kind = _local(element.tag)
        if child_kind not in ("url", "sitemap"):
            continue
        loc = _child_text(element, "loc")
        if not loc:
            continue
        if child_kind == "sitemap":
            children.append(loc)
        else:
            pages.append((loc, _child_text(element, "lastmod")))
    return pages, children


def matches(loc: str, include: str = "", exclude: str = "") -> bool:
    """include / exclude 都是子串匹配，exclude 优先。"""
    if exclude and exclude in loc:
        return False
    if include and include not in loc:
        return False
    return True


def _normalize(loc: str) -> str:
    return loc.split("#", 1)[0].strip()


def collect(
    fetch,
    url: str,
    *,
    follow_index: bool = True,
    max_urls: int = 200,
    include: str = "",
    exclude: str = "",
    max_sitemaps: int = 20,
    logger=None,
) -> List[str]:
    """抓取并展开 sitemap，返回去重后的页面 URL 列表。

    ``fetch(url) -> bytes`` 由调用方提供（复用抓取器的限速 / robots / 登录态），
    这样本模块保持纯粹、便于单测。
    """
    if not url:
        return []
    queue: List[str] = [url]
    seen_sitemaps: set[str] = set()
    seen_pages: set[str] = set()
    pages: List[str] = []

    while queue and len(seen_sitemaps) < max_sitemaps and len(pages) < max_urls:
        current = queue.pop(0)
        if current in seen_sitemaps:
            continue
        seen_sitemaps.add(current)
        try:
            data = fetch(current)
        except Exception as exc:  # noqa: BLE001 - 单个 sitemap 失败不影响其它
            if logger is not None:
                logger.warning("sitemap 抓取失败 %s：%s", current, exc)
            continue
        if isinstance(data, str):
            data = data.encode("utf-8")
        elif isinstance(data, tuple):
            # Fetcher.get_bytes 返回正文及响应头，解析只需要正文。
            data = data[0] if isinstance(data[0], bytes) else str(data[0]).encode("utf-8")
        if len(data) > MAX_SITEMAP_BYTES:
            if logger is not None:
                logger.warning("sitemap 太大（%d 字节），已跳过：%s", len(data), current)
            continue
        try:
            entries, children = parse(decode(data))
        except SitemapError as exc:
            if logger is not None:
                logger.warning("%s：%s", exc, current)
            continue

        for loc, _lastmod in entries:
            normalized = _normalize(loc)
            if not normalized or normalized in seen_pages:
                continue
            if not matches(normalized, include, exclude):
                continue
            seen_pages.add(normalized)
            pages.append(normalized)
            if len(pages) >= max_urls:
                break

        if follow_index:
            for child in children:
                if child not in seen_sitemaps:
                    queue.append(child)

    return pages


def collect_rule(get_bytes, rule: SitemapRule, *, max_urls: Optional[int] = None, logger=None) -> List[str]:
    """按站点规则展开 sitemap，可用更小的上限取样。"""
    return collect(
        lambda url: get_bytes(url, max_size=MAX_SITEMAP_BYTES),
        rule.url,
        follow_index=rule.follow_index,
        max_urls=rule.max_urls if max_urls is None else min(max_urls, rule.max_urls),
        include=rule.include,
        exclude=rule.exclude,
        logger=logger,
    )


def summarize(pages: List[str], sitemap_url: str = "") -> str:
    """一行日志用摘要。"""
    head = f"sitemap {sitemap_url}：" if sitemap_url else "sitemap："
    return f"{head}共 {len(pages)} 个页面"


def first_loc(text: str) -> Optional[str]:
    """测试与排错用：取第一个页面 loc。"""
    pages, _children = parse(text)
    return pages[0][0] if pages else None
