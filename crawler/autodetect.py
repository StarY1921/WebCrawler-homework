# -*- coding: utf-8 -*-
"""页面结构自动识别：给一个列表页，猜出容器和常用字段。

不追求 100% 准确，目标是让"新增站点"从填十几个选择器变成点一下确认：

1. 找出页面上重复出现、且结构一致的元素组，作为候选列表容器；
2. 在每个候选容器里推断 title / link / image / date / price；
3. 顺便找"下一页"链接。

识别是启发式的，结果仍要通过 check / 预览确认，导出的配置随时可手改。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

import soupsieve
from bs4 import BeautifulSoup
from bs4.element import Tag

from .config import ListRule, SiteConfig
from .fetcher import Fetcher
from .parser import make_soup

logger = logging.getLogger(__name__)

# 至少重复这么多次才算"列表"
MIN_ITEMS = 3

# 生成容器选择器时向上找多少层父节点
_MAX_PARENT_LEVELS = 3

# 没有 class 时也允许作为重复项的结构性标签
_BARE_TAGS = {"li", "tr", "article"}

# 明显是页面框架、不可能是内容列表的祖先标签
_CHROME_TAGS = {"nav", "header", "footer", "aside"}

# 这些标签自身重复出现通常只是图标/按钮/文字片段，不作为列表项
_NOISE_TAGS = {
    "a",
    "span",
    "img",
    "button",
    "input",
    "option",
    "label",
    "br",
    "hr",
    "script",
    "style",
    "meta",
    "link",
}

_NEXT_LABELS = {
    "next",
    "next page",
    "next ›",
    "next »",
    "next >",
    "›",
    "»",
    ">",
    "下一页",
    "下页",
    "后一页",
    "下一頁",
}


@dataclass
class Candidate:
    """一个候选列表结构。"""

    container: str
    fields: Dict[str, Any]
    item_count: int
    samples: List[Dict[str, str]] = field(default_factory=list)
    score: float = 0.0

    @property
    def field_names(self) -> List[str]:
        return list(self.fields)


@dataclass
class DetectionResult:
    url: str = ""
    final_url: str = ""
    page_title: str = ""
    next_selector: Optional[str] = None
    candidates: List[Candidate] = field(default_factory=list)


# ---------------------------------------------------------------------------
# CSS 选择器小工具
# ---------------------------------------------------------------------------


def _ident(value: str) -> str:
    """转义 CSS 标识符（class/id 里可能有冒号、点号等）。"""
    return soupsieve.escape(value)


def _classes(node: Tag) -> List[str]:
    return [str(c) for c in (node.get("class") or [])]


def _own_selector(node: Tag, *, use_id: bool = False) -> Optional[str]:
    """节点自身的简单选择器：`#id` 或 `tag.class1.class2`。"""
    if use_id and node.get("id"):
        return "#" + _ident(str(node["id"]))
    classes = _classes(node)
    if not classes:
        return None
    return node.name + "".join("." + _ident(c) for c in classes)


def _parent_selector(node: Tag) -> Optional[str]:
    """向上构造父节点路径，最多 _MAX_PARENT_LEVELS 层。"""
    parts: List[str] = []
    current: Optional[Tag] = node if isinstance(node, Tag) else None
    for _ in range(_MAX_PARENT_LEVELS):
        if current is None or current.name in ("html", "body", "[document]"):
            break
        simple = _own_selector(current, use_id=True)
        if simple is None:
            simple = current.name
            parts.append(simple)
            break
        parts.append(simple)
        if simple.startswith("#"):
            break
        current = current.parent if isinstance(current.parent, Tag) else None
    if not parts:
        return None
    return " > ".join(reversed(parts))


def _select_count(soup: BeautifulSoup, selector: str) -> int:
    try:
        return len(soup.select(selector))
    except Exception:  # noqa: BLE001 - 非法选择器直接当不可用
        return 0


def _selects_node(soup: BeautifulSoup, selector: str, node: Tag) -> bool:
    try:
        return soup.select_one(selector) is node
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------------------
# 元素分组
# ---------------------------------------------------------------------------


def _signature(node: Tag) -> Optional[Tuple[str, Tuple[str, ...]]]:
    """把"结构一致"的子元素归为一类。"""
    if node.name in _NOISE_TAGS and not node.get("class"):
        return None
    classes = tuple(sorted(_classes(node)))
    if classes:
        return node.name, classes
    if node.name in _BARE_TAGS:
        return node.name, ()
    return None


def _in_chrome(node: Tag) -> bool:
    current = node.parent
    while isinstance(current, Tag):
        if current.name in _CHROME_TAGS:
            return True
        if current.name in ("html", "body"):
            break
        current = current.parent
    return False


def _repeating_groups(soup: BeautifulSoup) -> Iterator[Tuple[Tuple[str, Tuple[str, ...]], List[Tag]]]:
    for parent in soup.find_all(True):
        if parent.name in ("html", "head", "select"):
            continue
        buckets: Dict[Tuple[str, Tuple[str, ...]], List[Tag]] = {}
        for child in parent.find_all(recursive=False):
            sig = _signature(child)
            if sig is None or _in_chrome(child):
                continue
            buckets.setdefault(sig, []).append(child)
        for sig, nodes in buckets.items():
            if len(nodes) >= MIN_ITEMS:
                yield sig, nodes


# ---------------------------------------------------------------------------
# 字段推断
# ---------------------------------------------------------------------------


def _read(node: Tag, attr: str) -> str:
    if attr == "text":
        return node.get_text(" ", strip=True)
    value = node.get(attr)
    if isinstance(value, list):
        value = " ".join(str(v) for v in value)
    return str(value or "").strip()


def _fill_rate(nodes: Sequence[Tag], selector: str, attr: str) -> float:
    if not nodes:
        return 0.0
    filled = 0
    for node in nodes:
        try:
            target = node.select_one(selector)
        except Exception:  # noqa: BLE001
            return 0.0
        if target is not None and _read(target, attr):
            filled += 1
    return filled / len(nodes)


def _avg_text_len(nodes: Sequence[Tag], selector: str) -> float:
    values = []
    for node in nodes:
        try:
            target = node.select_one(selector)
        except Exception:  # noqa: BLE001
            continue
        if target is not None:
            values.append(len(_read(target, "text")))
    return sum(values) / len(values) if values else 0.0


def _field_value(selector: str, attr: str) -> Any:
    """转成 YAML 里的字段写法：文本用字符串简写，其余用映射。"""
    if attr == "text":
        return selector
    return {"selector": selector, "attr": attr}


def _longest_text_selector(nodes: Sequence[Tag]) -> Optional[str]:
    """在列表项的直接子元素里，找文本最长且稳定的那个，作为标题兜底。"""
    if not nodes:
        return None
    best_selector: Optional[str] = None
    best_len = 0.0
    for child in nodes[0].find_all(recursive=False):
        if child.name in ("script", "style", "img", "br", "hr"):
            continue
        selector = _own_selector(child)
        if selector is None:
            continue
        if _fill_rate(nodes, selector, "text") < 0.5:
            continue
        avg_len = _avg_text_len(nodes, selector)
        if avg_len > best_len:
            best_selector, best_len = selector, avg_len
    return best_selector if best_len >= 4 else None


def _detect_fields(nodes: Sequence[Tag]) -> Dict[str, Any]:
    fields: Dict[str, Any] = {}
    used: set = set()

    def take(name: str, selector: str, attr: str, min_rate: float) -> bool:
        if (selector, attr) in used:
            return False
        if _fill_rate(nodes, selector, attr) < min_rate:
            return False
        if name == "title" and _avg_text_len(nodes, selector) < 2:
            # 单个字符的"标题"多半是图标或导航编号
            return False
        fields[name] = _field_value(selector, attr)
        used.add((selector, attr))
        return True

    # title：标题标签 → 常见 class → 文本最长的子元素 → 首个链接文本
    for selector in (
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        '[class*="title"]',
        '[class*="name"]',
    ):
        if take("title", selector, "text", 0.5):
            break
    else:
        fallback = _longest_text_selector(nodes)
        if fallback is not None:
            take("title", fallback, "text", 0.5)
        else:
            take("title", "a", "text", 0.5)

    take("link", "a[href]", "href", 0.5)

    # image：优先懒加载的 data-src，其次 src
    for attr in ("data-src", "src"):
        if take("image", "img", attr, 0.5):
            break

    for selector in ("time", '[class*="date"]', '[class*="publish"]'):
        if take("date", selector, "text", 0.6):
            break

    for selector in ('[class*="price"]', '[class*="amount"]'):
        if take("price", selector, "text", 0.6):
            break

    return fields


def _samples(nodes: Sequence[Tag], fields: Dict[str, Any]) -> List[Dict[str, str]]:
    samples: List[Dict[str, str]] = []
    for node in nodes[:2]:
        row: Dict[str, str] = {}
        for name, rule in fields.items():
            selector = rule if isinstance(rule, str) else rule["selector"]
            attr = "text" if isinstance(rule, str) else rule.get("attr", "text")
            try:
                target = node.select_one(selector)
            except Exception:  # noqa: BLE001
                target = None
            value = _read(target, attr) if target is not None else ""
            row[name] = value[:80]
        samples.append(row)
    return samples


# ---------------------------------------------------------------------------
# 容器选择器
# ---------------------------------------------------------------------------


def _container_selector(node: Tag, soup: BeautifulSoup, expected: int) -> Optional[str]:
    own = _own_selector(node)
    candidates: List[str] = []
    if own:
        candidates.append(own)
    parent = _parent_selector(node.parent) if isinstance(node.parent, Tag) else None
    if parent:
        if own:
            candidates.append(f"{parent} > {own}")
        candidates.append(f"{parent} > {node.name}")
    if not own:
        candidates.append(node.name)

    for selector in candidates:
        if _select_count(soup, selector) == expected:
            return selector
    # 数量对不上时退一步：至少能覆盖这一组
    for selector in candidates:
        if _select_count(soup, selector) >= expected:
            return selector
    return None


# ---------------------------------------------------------------------------
# 下一页
# ---------------------------------------------------------------------------


def _is_next_link(anchor: Tag) -> bool:
    rel = [str(v).lower() for v in (anchor.get("rel") or [])]
    if "next" in rel:
        return True
    classes = " ".join(str(c).lower() for c in (anchor.get("class") or []))
    if "next" in classes:
        return True
    label = " ".join(
        str(anchor.get(attr) or "")
        for attr in ("aria-label", "title")
    )
    text = f"{anchor.get_text(' ', strip=True)} {label}".strip().lower()
    return text in _NEXT_LABELS or text.startswith("next ")


def _anchor_selector(anchor: Tag, soup: BeautifulSoup) -> Optional[str]:
    rel = [str(v).lower() for v in (anchor.get("rel") or [])]
    candidates: List[str] = []
    if "next" in rel:
        candidates.append(f'{anchor.name}[rel="next"]')
    own = _own_selector(anchor)
    if own:
        candidates.append(own)
    # 先试最近的父节点（最短、最稳），再向上扩展
    parent = anchor.parent if isinstance(anchor.parent, Tag) else None
    immediate = _own_selector(parent, use_id=True) if parent is not None else None
    if immediate:
        if own:
            candidates.append(f"{immediate} > {own}")
        candidates.append(f"{immediate} > {anchor.name}")
    deep = _parent_selector(parent) if parent is not None else None
    if deep:
        if own:
            candidates.append(f"{deep} > {own}")
        candidates.append(f"{deep} > {anchor.name}")
    for selector in candidates:
        if _selects_node(soup, selector, anchor):
            return selector
    return None


def _detect_next(soup: BeautifulSoup) -> Optional[str]:
    for anchor in soup.find_all("a", href=True):
        if _is_next_link(anchor):
            selector = _anchor_selector(anchor, soup)
            if selector:
                return selector
    return None


# ---------------------------------------------------------------------------
# 打分与入口
# ---------------------------------------------------------------------------


def _score(nodes: Sequence[Tag], fields: Dict[str, Any]) -> float:
    count = len(nodes)
    avg_text = sum(len(n.get_text(" ", strip=True)) for n in nodes) / count
    if avg_text < 2:
        return 0.0
    score = min(count, 40) ** 0.6 * (0.6 + min(avg_text, 120.0) / 120.0)
    if "link" in fields:
        score += 6
    if "title" in fields:
        score += 3
    if "image" in fields:
        score += 2
    if "date" in fields or "price" in fields:
        score += 1
    return score


def detect(html: str, base_url: str = "", *, max_candidates: int = 5) -> DetectionResult:
    """从 HTML 里识别候选列表结构（纯函数，方便单测）。"""
    soup = make_soup(html)
    best: Dict[Tuple[str, Tuple[str, ...]], Candidate] = {}

    for sig, nodes in _repeating_groups(soup):
        fields = _detect_fields(nodes)
        if not fields:
            continue
        score = _score(nodes, fields)
        if score <= 0:
            continue
        container = _container_selector(nodes[0], soup, len(nodes))
        if not container:
            continue
        candidate = Candidate(
            container=container,
            fields=fields,
            item_count=len(nodes),
            samples=_samples(nodes, fields),
            score=score,
        )
        current = best.get(sig)
        if current is None or (score, -len(container)) > (current.score, -len(current.container)):
            best[sig] = candidate

    ordered = sorted(
        best.values(), key=lambda c: (c.score, -len(c.container)), reverse=True
    )[:max_candidates]

    title = soup.title.get_text(strip=True) if soup.title is not None else ""
    return DetectionResult(
        url=base_url,
        final_url=base_url,
        page_title=title,
        next_selector=_detect_next(soup),
        candidates=ordered,
    )


def fetch_page(
    url: str,
    *,
    respect_robots: bool = True,
    user_agent: Optional[str] = None,
    timeout: float = 20.0,
    delay: float = 1.0,
    headers: Optional[Dict[str, str]] = None,
    render: bool = False,
) -> tuple[str, str]:
    """抓取列表首屏，返回正文与最终网址。失败抛 FetchError。"""
    site = SiteConfig(
        key="autodetect",
        name="autodetect",
        start_urls=[url],
        list_rule=ListRule(container="body", fields={}),
        output="data/autodetect",
        respect_robots=respect_robots,
        timeout=timeout,
        delay=delay,
        headers=dict(headers or {}),
        render=render,
    )
    with Fetcher(site, use_cache=False, respect_robots=respect_robots, user_agent=user_agent) as fetcher:
        response = fetcher.get(url)
    return response.text, response.url


def detect_from_url(
    url: str,
    *,
    respect_robots: bool = True,
    user_agent: Optional[str] = None,
    timeout: float = 20.0,
    delay: float = 1.0,
    headers: Optional[Dict[str, str]] = None,
    render: bool = False,
) -> DetectionResult:
    """抓一次列表页并识别结构。失败抛 FetchError。"""
    text, final_url = fetch_page(url, respect_robots=respect_robots, user_agent=user_agent, timeout=timeout,
                                 delay=delay, headers=headers, render=render)
    logger.info("自动识别：%s → %s（%s 字符）", url, final_url, f"{len(text):,}")
    result = detect(text, final_url)
    result.url = url
    result.final_url = final_url
    return result
