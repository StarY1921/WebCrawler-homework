"""从一个明确提供的网址生成临时列表规则，在同一份页面上试跑。"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Callable, Optional
from urllib.parse import urlsplit

from .autodetect import Candidate, detect, fetch_page
from .collection_plan import CollectionPlan, Sample, parse_options
from .config import ConfigError
from .parser import extract_items, find_next_url, make_soup
from .quality_review import structure_outline
from .quick_site import build_site_dict, make_quick_key, site_config_from_dict

_INLINE = re.compile(r"https?://[^\s，。；、<>「」“”]+", re.I)
_NAMES = {
    "title": "标题|名称|书名|商品名|品名|title|name",
    "link": "链接|网址|地址|详情页|link|url",
    "author": "作者|发布者|博主|author|byline",
    "date": "发布时间|日期|时间|date|time",
    "price": "价格|售价|单价|报价|金额|price",
    "image": "封面|图片|缩略图|image|photo",
    "tags": "标签|分类|栏目|tags|category",
    "summary": "摘要|简介|描述|summary|description",
    "text": "名言|引文|语录|正文|文本|text|quote",
    "rating": "评分|星级|rating|score",
    "views": "阅读次数|浏览量|播放量|阅读量|views",
    "source": "来源|出处|source",
    "stock": "库存|余量|stock|availability",
    "location": "地区|地点|所在地|城市|location|city",
    "sku": "货号|商品编号|sku",
}
_EXTRA = {
    "author": '[rel="author"], [itemprop="author"], [class*="author" i], .byline',
    "tags": '.tag, .tags, .category, [rel="tag"]',
    "summary": '.summary, .intro, .description, .excerpt, [itemprop="description"]',
    "text": '.text, blockquote, .content, .quote-text, p',
    "rating": '.rating, .score, [itemprop="ratingValue"]',
    "views": '.views, .view-count, .play-count, .reads',
    "source": '.source, .publisher, [itemprop="publisher"]',
    "stock": '.stock, .availability, [itemprop="availability"]',
    "location": '.location, .city, .region, [itemprop="location"]',
    "sku": '.sku, .product-id, [itemprop="sku"]',
}
_LABELS = {key: pattern.split("|")[0] for key, pattern in _NAMES.items()}


@dataclass
class Draft:
    plan: CollectionPlan
    sample: Sample
    hits: int
    missing: list[str]
    warning: str
    fill: dict[str, int]
    origin: str


def split_request(address: str, request: str) -> tuple[str, str]:
    """网址独立输入或粘到需求里。只对需求文字做后续规范化。"""
    address, request = address.strip(), request.strip()
    links = _INLINE.findall(request)
    if len(links) + bool(address) > 1:
        raise ValueError("一次只处理一个列表网址。")
    if links:
        address = links[0].rstrip(".,;")
        before, after = request.split(links[0], 1)
        request = " ".join((before.strip(" ,，。；、") + " " + after.strip(" ,，。；、")).split())
    if not address:
        if "://" in request:
            raise ValueError("仅支持 HTTP 或 HTTPS 列表页。")
        return "", request
    try:
        parts = urlsplit(address)
        valid = (parts.scheme in ("http", "https") and parts.hostname and parts.username is None
                 and parts.port != 0 and not re.search(r"[\s\\{}<>\x00-\x1f]", address))
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("请填写完整的 HTTP 或 HTTPS 网址，不要包含用户凭据或占位符。")
    return address, request


def requested_fields(text: str) -> list[str]:
    found = {}
    for name, pattern in _NAMES.items():
        match = re.search(pattern, text, re.I)
        if match:
            found[name] = match.start()
    return sorted(found, key=found.get)


def _ai_candidate(client, html, demand):
    from .llm_client.features import suggest_selectors

    data = suggest_selectors(client, structure_outline(html), context=demand)
    if not data:
        return None
    fields = {}
    for name, spec in data["fields"].items():
        if not re.fullmatch(r"[a-zA-Z\u4e00-\u9fff][\w]{0,39}", name):
            continue
        if spec["attr"] not in ("text", "href", "src", "data-src", "datetime", "alt", "title"):
            continue
        if len(spec["selector"]) > 180 or spec["selector"].startswith(("xpath:", "meta:", "jsonld:")):
            continue
        alias = next((k for k, p in _NAMES.items() if re.fullmatch(p, name, re.I)), name)
        fields[alias] = spec
        if len(fields) == 20:
            break
    if fields and len(data["container"]) <= 180 and not data["container"].startswith("xpath:"):
        return Candidate(data["container"], fields, 0)
    return None


def discover(address: str, demand: str, existing: set[str], *, client=None,
             stop: Optional[Callable[[], bool]] = None, render: bool = False) -> Draft:
    """只请求指定首屏。AI 仅提供候选字段，不能控制请求、翻页和文件路径。"""
    def check():
        if stop and stop():
            raise ValueError("试跑已取消。")

    url, demand = split_request(address, demand)
    if not url:
        raise ValueError("请填写列表网址。")
    prompt, limits, fmt = parse_options(demand or "自动识别")
    wanted = requested_fields(prompt)
    check()
    html, final_url = fetch_page(url, render=render)
    check()
    if len(html) > 2_000_000:
        raise ValueError("页面超过 200 万字符，请选用更小的列表页。")
    result = detect(html, final_url, max_candidates=10)
    soup = make_soup(html)
    host = urlsplit(url).hostname
    candidates = [(c, "本地") for c in result.candidates]
    if client is not None:
        check()
        ai = _ai_candidate(client, html, prompt)
        if ai:
            candidates.append((ai, "AI"))
    key = make_quick_key(host, existing)
    best = None
    for candidate, origin in candidates:
        check()
        raw = dict(candidate.fields)
        if origin == "本地":
            raw.update({k: value for k, value in _EXTRA.items() if k in wanted or not wanted})
            if "link" in raw and soup.select_one(candidate.container + " h2 a[href]"):
                raw["link"] = {"selector": "h2 a[href]", "attr": "href"}
        fields = {k: raw[k] for k in (wanted or raw) if k in raw}
        if not fields:
            continue
        pages = limits.get("页数", 1) if result.next_selector else 1
        rule = build_site_dict(key=key, url=url, title=result.page_title,
                               candidate=Candidate(candidate.container, fields, candidate.item_count),
                               next_selector=result.next_selector, pages=pages, render=render)
        try:
            site = site_config_from_dict(key, rule)
            rows = extract_items(soup, site, final_url)
        except (ConfigError, ValueError):
            continue
        counts = {name: sum(bool(row.get(name)) for row in rows) for name in fields}
        counts = {k: n for k, n in counts.items() if n}
        if not counts or not rows:
            continue
        score = (len(counts), sum(counts.values()) / len(rows), origin == "AI", candidate.score)
        if best is None or score > best[0]:
            best = score, rule, counts, origin
    if not best:
        raise ValueError("未找到符合需求的列表。请核对字段，或尝试浏览器渲染、AI 识别。")
    _, rule, fill, origin = best
    rule["list"]["fields"] = {k: rule["list"]["fields"][k] for k in fill}
    rule["unique_by"] = [name for name in ("link", "title") if name in fill][:1]
    # 同域不同页面、不同列不能跨会话混写同一个 CSV。
    identity = json.dumps([url, rule["list"]], ensure_ascii=False)
    suffix = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:10]
    rule["output"] = f"data/{key}_{suffix}"
    site = site_config_from_dict(key, rule)
    missing = [name for name in wanted if name not in fill]
    warnings = []
    if missing:
        warnings.append("未找到" + "、".join(_LABELS[k] for k in missing))
    if client and origin != "AI":
        warnings.append("采用本地规则")
    if not wanted and prompt and prompt != "自动识别" and origin == "本地":
        warnings.append("未识别字段要求，已自动选列")
    try:
        target = urlsplit(find_next_url(soup, final_url, site.next_rule) or "")
        base = urlsplit(final_url)
        same_origin = (base.scheme, base.netloc) == (target.scheme, target.netloc)
        can_page = same_origin and target._replace(fragment="") != base._replace(fragment="")
    except ValueError:
        can_page = False
    if not can_page:
        rule.pop("next", None)
        if limits.get("页数", 1) > 1:
            warnings.append("未确认同站下一页，上限改为 1 页")
        rule["max_pages"] = 1
        site = site_config_from_dict(key, rule)
    check()
    rows = extract_items(soup, site, final_url)
    nonempty = [row for row in rows if any(row.values())]
    if not nonempty:
        raise ValueError("首屏未提取到有效内容，请调整需求。")
    if len(nonempty) != len(rows):
        warnings.append(f"{len(rows) - len(nonempty)} 行全空")
    plan = CollectionPlan(site, "", site.page_limit, limits.get("条数", 0), fmt)
    sample = Sample(nonempty[:min(plan.limit or 3, 3)], 0, "")
    return Draft(plan, sample, len(rows), missing, "，".join(warnings), fill, origin)
