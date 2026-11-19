"""正文提取与 Markdown 转换（实验功能，1.38.0）。

参考 trafilatura / readability 的思路，但不引入新依赖：

1. 复制一份 DOM，去掉脚本、导航、页脚、侧栏、分享条等噪声；
2. 在 ``article`` / ``main`` / 常见正文 class 里按「文本量 + 标点密度 - 链接密度」打分，
   选得分最高的容器当正文；
3. 输出两种形态：纯文本（``_text``）与 Markdown（``_markdown``），适合喂给大模型或做摘要。

只处理静态 HTML（``render: true`` 的站点拿到的是渲染后的 HTML，同样适用）。
"""

from __future__ import annotations

import re
from typing import Any, Iterable, List, Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from bs4.element import NavigableString, Tag

# 结构性噪声：整块丢掉
NOISE_TAGS = (
    "script", "style", "noscript", "nav", "footer", "aside", "form", "header",
    "svg", "iframe", "button", "select", "textarea", "template", "dialog",
)
NOISE_ROLES = {"navigation", "banner", "contentinfo", "complementary", "search", "menu"}

# class / id 里出现这些词，通常不是正文
NEGATIVE_HINT = re.compile(
    r"(comment|sidebar|footer|header|nav|menu|share|related|recommend|advert|promo|"
    r"banner|cookie|subscribe|toolbar|breadcrumb|pagination|pager|login|popup|modal)",
    re.I,
)
POSITIVE_HINT = re.compile(r"(article|content|post|entry|main|body|text|detail|正文)", re.I)

CANDIDATE_SELECTORS = (
    "article",
    "main",
    "[itemprop='articleBody']",
    "[role='main']",
    ".article",
    ".article-content",
    ".article-body",
    ".post",
    ".post-content",
    ".entry-content",
    ".content",
    "#content",
    "#article",
)

PUNCTUATION = re.compile(r"[，。！？；：,.!?;:]")

# 单条内容的上限：避免整站文章把 CSV / JSONL 撑爆
MAX_TEXT_CHARS = 20_000
MAX_MARKDOWN_CHARS = 40_000


class ContentError(ValueError):
    """正文提取失败（空文档等）。"""


def _soup_of(html: Any) -> BeautifulSoup:
    if isinstance(html, BeautifulSoup):
        return html
    if isinstance(html, Tag):
        return BeautifulSoup(str(html), "html.parser")
    return BeautifulSoup(str(html or ""), "html.parser")


def _clean_copy(soup: BeautifulSoup) -> BeautifulSoup:
    clone = BeautifulSoup(str(soup), "html.parser")
    for tag in clone.find_all(list(NOISE_TAGS)):
        tag.decompose()
    for tag in clone.find_all(attrs={"role": True}):
        role = str(tag.get("role", "")).lower()
        if role in NOISE_ROLES:
            tag.decompose()
    for tag in clone.find_all(True):
        marker = f"{tag.get('class', '')} {tag.get('id', '')}".strip()
        if marker and NEGATIVE_HINT.search(marker) and not POSITIVE_HINT.search(marker):
            tag.decompose()
    return clone


def _visible_text(tag: Tag) -> str:
    return " ".join(tag.get_text(" ", strip=True).split())


def _score(tag: Tag) -> float:
    text = _visible_text(tag)
    if len(text) < 40:
        return 0.0
    link_chars = sum(len(_visible_text(link)) for link in tag.find_all("a"))
    punctuation = len(PUNCTUATION.findall(text))
    # 文本量为主，标点密度加分（正文句子多），链接密度扣分（导航 / 列表页）
    return len(text) + punctuation * 10 - link_chars * 1.4


def _best_container(soup: BeautifulSoup) -> Tag:
    candidates: List[Tag] = [soup.body or soup]
    for selector in CANDIDATE_SELECTORS:
        candidates.extend(soup.select(selector))
    scored = [(score, tag) for tag in candidates if (score := _score(tag)) > 0]
    if not scored:
        return soup.body or soup
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return scored[0][1]


def extract_text(html: Any, *, min_chars: int = 200) -> str:
    """抽取正文纯文本；正文过短时退回整页文本。"""
    soup = _soup_of(html)
    cleaned = _clean_copy(soup)
    container = _best_container(cleaned)
    text = _blocks_to_text(container)
    if len(text) < min_chars:
        fallback = _blocks_to_text(cleaned.body or cleaned)
        if len(fallback) > len(text):
            text = fallback
    return text[:MAX_TEXT_CHARS].strip()


def _blocks_to_text(container: Tag) -> str:
    raw = container.get_text("\n", strip=True)
    lines = [" ".join(line.split()) for line in raw.splitlines() if line.strip()]
    return "\n".join(lines)


def _url(base_url: str, value: Optional[str]) -> str:
    if not value:
        return ""
    return urljoin(base_url, value) if base_url else value


def _inline_text(node: Any, base_url: str = "") -> str:
    """把行内节点转成 Markdown 片段（链接、图片、加粗、行内代码）。"""
    if isinstance(node, NavigableString):
        return re.sub(r"\s+", " ", str(node))
    if not isinstance(node, Tag):
        return ""
    name = node.name
    if name == "br":
        return "\n"
    if name == "a":
        text = _inline_children(node, base_url).strip()
        href = _url(base_url, node.get("href"))
        return f"[{text}]({href})" if href and text else text
    if name == "img":
        src = _url(base_url, node.get("src") or node.get("data-src"))
        if not src:
            return ""
        return f"![{node.get('alt', '').strip()}]({src})"
    if name == "code":
        return f"`{node.get_text('', strip=True)}`"
    if name in ("strong", "b"):
        text = _inline_children(node, base_url).strip()
        return f"**{text}**" if text else ""
    if name in ("em", "i"):
        text = _inline_children(node, base_url).strip()
        return f"*{text}*" if text else ""
    return _inline_children(node, base_url)


def _inline_children(node: Tag, base_url: str = "") -> str:
    return "".join(_inline_text(child, base_url) for child in node.children)


def _block(node: Tag, base_url: str) -> List[str]:
    """把块级节点转换成若干 Markdown 行。"""
    name = node.name
    if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
        text = _inline_children(node, base_url).strip()
        return [f"{'#' * int(name[1])} {text}"] if text else []
    if name in ("p", "figcaption", "dt", "dd", "address"):
        text = _inline_children(node, base_url).strip()
        return [text] if text else []
    if name == "pre":
        code = node.get_text("", strip=False).strip("\n")
        return [f"```\n{code}\n```"] if code else []
    if name == "blockquote":
        text = " ".join(_inline_children(node, base_url).split())
        return [f"> {text}"] if text else []
    if name in ("ul", "ol"):
        return _list_block(node, base_url, ordered=name == "ol")
    if name == "table":
        return _table_block(node, base_url)
    if name == "hr":
        return ["---"]
    if name == "a" or name == "img":
        inline = _inline_text(node, base_url).strip()
        return [inline] if inline else []
    if name in ("div", "section", "article", "main", "header", "footer", "li", "td", "figure"):
        # 容器：继续往下拆；纯文本节点归成一段
        if not node.find(True):
            text = _inline_children(node, base_url).strip()
            return [text] if text else []
        lines: List[str] = []
        for child in node.children:
            if isinstance(child, NavigableString):
                text = re.sub(r"\s+", " ", str(child)).strip()
                if text:
                    lines.append(text)
            elif isinstance(child, Tag):
                lines.extend(_block(child, base_url))
        return lines
    text = _inline_children(node, base_url).strip()
    return [text] if text else []


def _list_block(node: Tag, base_url: str, *, ordered: bool) -> List[str]:
    lines: List[str] = []
    for index, item in enumerate(node.find_all("li", recursive=False), start=1):
        text = " ".join(_inline_children(item, base_url).split())
        if not text:
            continue
        lines.append(f"{index}. {text}" if ordered else f"- {text}")
    return lines


def _table_block(node: Tag, base_url: str) -> List[str]:
    rows: List[List[str]] = []
    for row in node.find_all("tr"):
        cells = [_inline_children(cell, base_url).strip().replace("|", "\\|")
                 for cell in row.find_all(["th", "td"])]
        if cells:
            rows.append(cells)
    if not rows:
        return []
    width = max(len(row) for row in rows)
    lines = ["| " + " | ".join(row + [""] * (width - len(row))) + " |" for row in rows]
    lines.insert(1, "| " + " | ".join(["---"] * width) + " |")
    return lines


def to_markdown(html: Any, base_url: str = "") -> str:
    """把正文容器转成 Markdown（标题 / 段落 / 列表 / 链接 / 图片 / 代码 / 表格）。"""
    soup = _soup_of(html)
    container = _best_container(_clean_copy(soup))
    lines: List[str] = []
    for child in container.children:
        if isinstance(child, NavigableString):
            text = re.sub(r"\s+", " ", str(child)).strip()
            if text:
                lines.append(text)
        elif isinstance(child, Tag):
            lines.extend(_block(child, base_url))
    markdown = "\n\n".join(line for line in lines if line.strip())
    markdown = re.sub(r"\n{3,}", "\n\n", markdown)
    return markdown[:MAX_MARKDOWN_CHARS].strip()


def page_content(
    html: Any,
    *,
    base_url: str = "",
    min_chars: int = 200,
    markdown: bool = True,
) -> tuple[str, str]:
    """一次拿到 (纯文本, Markdown)；不需要 Markdown 时省掉这步转换。"""
    text = extract_text(html, min_chars=min_chars)
    return text, (to_markdown(html, base_url) if markdown else "")


def iter_paragraphs(text: str) -> Iterable[str]:
    """按空行切段，方便调用方二次处理。"""
    for block in re.split(r"\n\s*\n", text):
        cleaned = block.strip()
        if cleaned:
            yield cleaned
