"""解析层：把 HTML 变成 dict 列表。

只做三件事，保持职责单一：

1. 找到"一条数据"的容器（list.container）；
2. 在容器内按字段规则取值、清洗；
3. 找到下一页链接。

字段规则里 attr 的取值：
    text          —— 取文本（默认，自动压缩空白）
    html          —— 取内部 HTML
    href / src 等 —— 取属性，并自动转成绝对 URL（相对链接是最常见的坑）
    其它属性名     —— 原样取属性值，例如 title、data-id

注意：这里不做去重、不做落盘、不发请求，纯函数式，方便单测。
"""

from __future__ import annotations

import html
import json
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin

from bs4 import BeautifulSoup, FeatureNotFound
from bs4.element import Tag
from lxml import etree
from lxml import html as lxml_html

from .config import FieldRule, NextRule, SiteConfig

# 这些属性取出来后要做 urljoin；其它属性（如 data-id）原样返回。
_URL_ATTRS = {"href", "src", "data-src", "data-original", "poster", "action"}

# 明显不是有效链接的值，统一当成空
_INVALID_URLS = {"", "#", "javascript:;", "javascript:void(0)", "javascript:void(0);"}

# BeautifulSoup 的解析器：优先 lxml（快、容错好），没装则退回标准库
_SOUP_PARSER: Optional[str] = None


def make_soup(html: str) -> BeautifulSoup:
    """创建解析器。只在首次调用时探测可用解析器，避免重复 import 开销。"""
    global _SOUP_PARSER
    if _SOUP_PARSER is None:
        for name in ("lxml", "html.parser"):
            try:
                BeautifulSoup("<html><body></body></html>", name)
            except FeatureNotFound:
                continue
            _SOUP_PARSER = name
            break
        else:
            _SOUP_PARSER = "html.parser"
    return BeautifulSoup(html, _SOUP_PARSER)


def _is_xpath(selector: str) -> bool:
    return str(selector).strip().lower().startswith("xpath:")


def _xpath_expr(selector: str) -> str:
    return str(selector).strip()[len("xpath:"):].strip()


# 结构化数据源（实验功能，1.38.0）：jsonld: / meta: / microdata:
# 它们不是 CSS 选择器，而是从整页里读 JSON-LD、<meta> 与 schema.org 微数据。
_STRUCTURED_PREFIXES = ("jsonld:", "meta:", "microdata:")


def _is_structured(selector: str) -> bool:
    return str(selector).strip().lower().startswith(_STRUCTURED_PREFIXES)


def _structured_expr(selector: str, prefix: str) -> str:
    return str(selector).strip()[len(prefix):].strip()


def _document(scope: Any, page: Any = None) -> Any:
    """结构化数据永远按整页找：容器里的字段也能读到页面级 JSON-LD / meta。"""
    if page is not None:
        return page
    if isinstance(scope, BeautifulSoup):
        return scope
    find_parent = getattr(scope, "find_parent", None)
    if callable(find_parent):
        return find_parent(["html", "body"]) or scope
    return scope


def _jsonld_blocks(doc: Any) -> List[Any]:
    """读出页面里所有 JSON-LD 块，坏 JSON 直接跳过。"""
    script_re = re.compile(r"ld\+json", re.I)
    blocks: List[Any] = []
    for script in doc.find_all("script"):
        script_type = str(script.get("type", "") or "")
        if not script_type or not script_re.search(script_type):
            continue
        raw = script.string or script.get_text("", strip=True)
        if not raw:
            continue
        try:
            blocks.append(json.loads(raw))
        except ValueError:
            continue
    return blocks


def _jsonld_walk(value: Any, parts: List[str]) -> List[Any]:
    """按点路径取值；数字段表示列表下标，列表里没有下标则逐项递归。"""
    if not parts:
        return [value]
    head, rest = parts[0], parts[1:]
    if isinstance(value, dict):
        return _jsonld_walk(value[head], rest) if head in value else []
    if isinstance(value, list):
        if head.isdigit():
            index = int(head)
            return _jsonld_walk(value[index], rest) if 0 <= index < len(value) else []
        found: List[Any] = []
        for item in value:
            found.extend(_jsonld_walk(item, parts))
        return found
    return []


def _jsonld_strings(value: Any) -> List[str]:
    """把 JSON-LD 值拍平成字符串列表（支持 name / @value / url 这类常见包装）。"""
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (int, float)):
        return [str(value)]
    if isinstance(value, dict):
        for key in ("name", "@value", "text", "value", "url", "content"):
            if key in value:
                return _jsonld_strings(value[key])
        return []
    if isinstance(value, list):
        strings: List[str] = []
        for item in value:
            strings.extend(_jsonld_strings(item))
        return strings
    return []


def _jsonld_values(doc: Any, expr: str, rule: FieldRule, base_url: str) -> List[str]:
    path = expr[2:] if expr.startswith("$.") else expr
    parts = [part for part in path.split(".") if part]
    if not parts:
        return []
    values: List[str] = []
    for block in _jsonld_blocks(doc):
        for found in _jsonld_walk(block, parts):
            values.extend(
                _finalize(_absolute(text, base_url), rule)
                for text in _jsonld_strings(found)
            )
    return values


def _meta_values(doc: Any, key: str, rule: FieldRule, base_url: str) -> List[str]:
    values: List[str] = []
    for attr in ("property", "name", "itemprop"):
        for tag in doc.find_all("meta", attrs={attr: key}):
            content = str(tag.get("content") or tag.get("value") or "").strip()
            if content:
                values.append(_finalize(_absolute(content, base_url), rule))
    return values


def _microdata_values(doc: Any, prop: str, rule: FieldRule, base_url: str) -> List[str]:
    pattern = re.compile(r"(^|\s)" + re.escape(prop) + r"(\s|$)")
    values: List[str] = []
    for tag in doc.find_all(attrs={"itemprop": pattern}):
        value = str(
            tag.get("content")
            or tag.get("datetime")
            or tag.get("href")
            or tag.get("src")
            or ""
        ).strip()
        if not value:
            value = " ".join(tag.get_text(" ", strip=True).split())
        if value:
            values.append(_finalize(_absolute(value, base_url), rule))
    return values


def _absolute(value: str, base_url: str) -> str:
    """meta / microdata 里的相对地址补成绝对地址；普通文本原样返回。"""
    if not base_url or not value:
        return value
    if value.startswith("/") or value.startswith("./") or value.startswith("../"):
        return urljoin(base_url, value)
    return value


def _parse_lxml(scope: Any):
    try:
        return lxml_html.fromstring(str(scope))
    except (etree.ParserError, etree.XMLSyntaxError, ValueError):
        return lxml_html.fromstring("<html><body></body></html>")


def extract_items(soup: BeautifulSoup, site: SiteConfig, base_url: str) -> List[Dict[str, Any]]:
    """按站点配置抽取一页里的所有条目。

    多容器时按配置顺序合并；同一个节点命中多个容器只算一条，
    避免 ``div.item`` 与 ``div.item.pinned`` 这类重叠选择器重复输出。
    容器选择器以 ``xpath:`` 开头时按 XPath 取节点。
    """
    seen_nodes: set[Any] = set()
    items: List[Dict[str, Any]] = []
    tree = None
    for selector in site.list_rule.all_containers:
        if _is_xpath(selector):
            if tree is None:
                tree = _parse_lxml(soup)
            try:
                nodes = tree.xpath(_xpath_expr(selector))
            except etree.XPathError:
                nodes = []
            for node in nodes:
                marker = id(node)
                if marker in seen_nodes:
                    continue
                seen_nodes.add(marker)
                html = etree.tostring(node, encoding="unicode", method="html")
                items.append(
                    extract(make_soup(html), site.list_rule.fields, base_url,
                            page=soup)
                )
            continue
        for node in soup.select(selector):
            marker = id(node)
            if marker in seen_nodes:
                continue
            seen_nodes.add(marker)
            items.append(extract(node, site.list_rule.fields, base_url, page=soup))
    return items


def extract_items_json(payload: Any, site: SiteConfig) -> List[Dict[str, Any]]:
    """JSON 接口源：按点路径取数组，再逐条按点路径取字段。

    多容器时把各路径取到的数组按顺序拼起来，并按"提取后的整行内容"去重；
    置顶项同时出现在两个数组里时不会重复写入。
    点路径指向单个对象时（例如视频详情 `/x/web-interface/view` 的 `data`），
    也当成"只有一条"，方便把单个接口直接当站点用。
    """
    items: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for path in site.list_rule.all_containers:
        rows = json_path(payload, path)
        if isinstance(rows, dict):
            rows = [rows]
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            item = _json_item(row, site.list_rule.fields)
            marker = json.dumps(item, ensure_ascii=False, sort_keys=True, default=str)
            if marker in seen:
                continue
            seen.add(marker)
            items.append(item)
    return items


def json_status(payload: Any) -> Optional[Tuple[Any, str]]:
    """读接口的业务状态，返回 (code, message)；没有 code 字段时返回 None。

    很多接口出错时 HTTP 仍是 200，只在 body 里给 code（如 B 站的 -352）。
    只有取不到条目时才用这个判断，正常有数据时不做额外约束。
    """
    if not isinstance(payload, dict) or "code" not in payload:
        return None
    message = payload.get("message") or payload.get("msg") or ""
    return payload.get("code"), str(message)


def json_path(data: Any, path: str) -> Any:
    """按 a.b.c 的点路径取值；``$`` 表示根节点（根数组 / 根对象直接当容器）。"""
    current = data
    text = str(path or "").strip()
    if text in ("$", ""):
        return current
    for part in text.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def _json_item(row: Dict[str, Any], fields: Dict[str, FieldRule]) -> Dict[str, Any]:
    item: Dict[str, Any] = {}
    for name, rule in fields.items():
        if rule.template:
            continue  # 派生字段等其他字段都取完再拼
        value = None
        for path in [rule.selector, *rule.alternates]:
            if not path:
                continue
            value = json_path(row, path)
            if value not in (None, ""):
                break
        if value is None:
            text = rule.default
        elif isinstance(value, (dict, list)):
            text = json.dumps(value, ensure_ascii=False)
        elif isinstance(value, bool):
            text = "true" if value else "false"
        else:
            text = str(value)
        for old, new in rule.replace:
            text = text.replace(old, new)
        if rule.regex:
            match = re.search(rule.regex, text)
            text = ""
            if match:
                text = match.group(1) if match.groups() else match.group(0)
        text = html.unescape(text)  # 接口里的 &#x27; / &amp; 还原成正常字符
        item[name] = text.strip() if rule.strip else text
    return _apply_templates(item, fields)


def _apply_templates(
    item: Dict[str, Any], fields: Dict[str, FieldRule]
) -> Dict[str, Any]:
    """用一条数据里已有的字段拼出新字段，例如标准视频网址。"""
    for name, rule in fields.items():
        if not rule.template:
            continue

        def replace(match: "re.Match[str]") -> str:
            return str(item.get(match.group(1), "") or "")

        item[name] = re.sub(r"\{([^{}]+)\}", replace, rule.template).strip()
    return item


def extract(scope: Any, fields: Dict[str, FieldRule], base_url: str, page: Any = None) -> Dict[str, Any]:
    """在给定范围（整页 soup 或某个容器 Tag）内抽取一组字段。

    单值字段取第一个匹配，多值字段按 multiple/join 的约定返回列表或字符串。
    字段选择器以 ``xpath:`` 开头时按 XPath 取值（同一范围只解析一次 lxml 树）。
    """
    item: Dict[str, Any] = {}
    tree_holder: Dict[str, Any] = {}

    def scope_tree():
        if "tree" not in tree_holder:
            tree_holder["tree"] = _parse_lxml(scope)
        return tree_holder["tree"]

    for name, rule in fields.items():
        if rule.template:
            continue  # 派生字段最后统一拼，不参与选择器取值
        selectors = [item for item in [rule.selector, *rule.alternates] if item]
        if rule.multiple:
            # 多值：主选择器有值就用它；没有再试备用选择器
            values: List[str] = []
            for selector in selectors:
                values = _values(scope, selector, rule, base_url, scope_tree, page)
                values = [value for value in values if value != ""]
                if values:
                    break
            item[name] = rule.join.join(values) if rule.join is not None else values
            continue

        # 单值：按候选顺序找第一个非空的；主选择器失败时自动用备用选择器
        value = ""
        for selector in selectors:
            for candidate in _values(scope, selector, rule, base_url, scope_tree, page):
                if candidate != "":
                    value = candidate
                    break
            if value != "":
                break
        item[name] = value if value != "" else rule.default

    return _apply_templates(item, fields)


def _values(
    scope: Any,
    selector: str,
    rule: FieldRule,
    base_url: str,
    scope_tree,
    page: Any = None,
) -> List[str]:
    """按 CSS / XPath / 结构化数据源取一个字段的所有候选值。"""
    text = str(selector).strip()
    lowered = text.lower()
    if lowered.startswith("jsonld:"):
        return _jsonld_values(
            _document(scope, page), _structured_expr(text, "jsonld:"), rule, base_url
        )
    if lowered.startswith("meta:"):
        return _meta_values(
            _document(scope, page), _structured_expr(text, "meta:"), rule, base_url
        )
    if lowered.startswith("microdata:"):
        return _microdata_values(
            _document(scope, page), _structured_expr(text, "microdata:"), rule, base_url
        )
    if _is_xpath(selector):
        try:
            nodes = scope_tree().xpath(_xpath_expr(selector))
        except etree.XPathError:
            return []
        return [_xpath_value(node, rule, base_url) for node in nodes]
    return [_value(node, rule, base_url) for node in scope.select(selector)]


def _xpath_value(node: Any, rule: FieldRule, base_url: str) -> str:
    """XPath 结果可能是字符串（text()/属性）或元素，两种都按 attr 规则取值。"""
    attr = (rule.attr or "text").lower()

    def as_text(value: Any) -> str:
        if isinstance(value, str):
            return value
        if hasattr(value, "itertext"):
            return " ".join(str(part) for part in value.itertext())
        return str(value)

    if attr == "text":
        raw: Any = as_text(node)
    elif attr == "html":
        if isinstance(node, str):
            raw = node
        else:
            raw = "".join(
                etree.tostring(child, encoding="unicode", method="html")
                for child in node
            )
    elif attr in _URL_ATTRS:
        raw = node if isinstance(node, str) else (node.get(rule.attr) or "")
        if rule.strip:
            raw = str(raw).strip()
        if str(raw).lower() in _INVALID_URLS:
            return ""
        raw = urljoin(base_url, str(raw))
    else:
        raw = node if isinstance(node, str) else (node.get(rule.attr) or "")
        if rule.strip:
            raw = str(raw).strip()

    return _finalize(raw, rule)


def find_next_url(soup: BeautifulSoup, base_url: str, rule: Optional[NextRule]) -> Optional[str]:
    """找到下一页的绝对 URL；没有规则或没有下一页时返回 None。"""
    if rule is None:
        return None

    if _is_xpath(rule.selector):
        try:
            nodes = _parse_lxml(soup).xpath(_xpath_expr(rule.selector))
        except etree.XPathError:
            return None
        node: Any = nodes[0] if nodes else None
        if node is None or rule.attr == "text":
            return None
        raw = node if isinstance(node, str) else node.get(rule.attr)
    else:
        node = soup.select_one(rule.selector)
        if node is None:
            return None
        if rule.attr == "text":
            return None
        raw = node.get(rule.attr)

    if not raw or not str(raw).strip():
        return None

    raw = str(raw).strip()
    if raw.lower() in _INVALID_URLS:
        return None
    return urljoin(base_url, raw)


# ---------------------------------------------------------------------------
# 单个节点取值
# ---------------------------------------------------------------------------

def _value(node: Tag, rule: FieldRule, base_url: str) -> str:
    attr = (rule.attr or "text").lower()

    if attr == "text":
        # get_text(" ") 会把所有文本节点用空格连起来，再压缩连续空白，
        # 这样 "价格\n   ￥99" 会变成 "价格 ￥99"，避免把换行带进 CSV。
        raw = node.get_text(" ", strip=True) if rule.strip else node.get_text()
    elif attr == "html":
        raw = node.decode_contents()
    elif attr in _URL_ATTRS:
        raw = node.get(rule.attr) or ""
        if rule.strip:
            raw = str(raw).strip()
        if raw.lower() in _INVALID_URLS:
            return ""
        raw = urljoin(base_url, str(raw))
    else:
        raw = node.get(rule.attr) or ""
        if rule.strip:
            raw = str(raw).strip()

    return _finalize(raw, rule)


def _finalize(raw: Any, rule: FieldRule) -> str:
    """所有取值方式共用的后处理：压空白 → replace → regex。"""
    if rule.strip:
        # 压缩空白放在正则之前：很多站点的文本里夹着大量换行/缩进
        raw = re.sub(r"\s+", " ", str(raw)).strip()

    for old, new in rule.replace:
        raw = raw.replace(old, new)

    if rule.regex and raw:
        match = re.search(rule.regex, raw)
        if match is None:
            raw = ""
        else:
            # 有捕获组就取第 1 组，否则取整个匹配
            raw = match.group(1) if match.groups() else match.group(0)

    return raw
