"""一句话智能搜索：把「帮我在 B 站搜一下猫的视频」拆成站点 + 关键词。

刻意不依赖大模型：
* 纯本地规则、零延迟、离线可用，也不会把用户输入发到任何地方；
* 只做两件事——认出站点别名、把关键词周围的口语剥掉；
* 认不出站点时仍然保留关键词，界面可以让用户沿用当前站点。

站点别名写在 sites.yaml 的 aliases 里；没有写也会自动用站点 key 和 name。
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

# 口语前缀：从关键词左侧剥掉。长的放前面，避免「搜一下」被「搜」先吃掉。
_PREFIXES: Tuple[str, ...] = (
    "能不能帮我", "可不可以", "能不能", "帮我", "帮忙", "麻烦", "请问", "请",
    "我想", "我要", "想", "要", "给我", "在", "用", "去", "上",
    "搜索一下", "搜一下", "查一下", "找一下", "爬一下", "抓一下",
    "搜索", "搜", "查找", "查", "找", "爬取", "爬", "抓取", "抓",
    "看看", "看一下", "看",
)

# 口语后缀：从关键词右侧剥掉，顺序同样从长到短。
_SUFFIXES: Tuple[str, ...] = (
    "的视频", "视频", "的内容", "内容", "的搜索结果", "搜索结果",
    "的结果", "结果", "的数据", "数据", "相关的", "相关",
    "的所有", "所有", "的全部", "全部", "一下", "网页", "页面",
    "谢谢", "吧", "啊", "呢", "吗", "呀", "呗", "的",
)

# 分隔用的标点，出现在关键词两侧时直接去掉
_TRIM_CHARS = " 　\t,，.。:：;；!！?？、/\\|()（）[]【】<>《》\"'“”‘’"


@dataclass(frozen=True)
class SmartQuery:
    """一句话的解析结果；site_key 为空表示没认出站点。"""

    site_key: Optional[str]
    keyword: str = ""
    alias: str = ""
    raw: str = ""


def _normalize(text: str) -> str:
    """全角转半角、去首尾空白，保证「Ｂ站」和「B站」等价。"""
    return unicodedata.normalize("NFKC", str(text or "")).strip()


def _strip_affixes(text: str) -> str:
    """反复剥掉口语前缀 / 后缀，直到不再变化。"""
    value = _normalize(text).strip(_TRIM_CHARS)
    changed = True
    while changed and value:
        changed = False
        for prefix in _PREFIXES:
            if value.startswith(prefix):
                value = value[len(prefix):].lstrip(_TRIM_CHARS)
                changed = True
                break
        for suffix in _SUFFIXES:
            if value.endswith(suffix):
                value = value[: -len(suffix)].rstrip(_TRIM_CHARS)
                changed = True
                break
    return value.strip(_TRIM_CHARS)


def _candidates(sites: Dict[str, object]) -> List[Tuple[str, str]]:
    """收集 (别名, 站点 key)，按别名长度降序，保证「B站评论」先于「B站」。"""
    items: List[Tuple[str, str]] = []
    for key, site in sites.items():
        aliases = list(getattr(site, "aliases", None) or [])
        name = str(getattr(site, "name", "") or "")
        # 带括号的展示名（如「B站搜索（关键词 → BV号）」）不适合当别名
        if name and not any(char in name for char in "（(【["):
            aliases.append(name)
        aliases.extend([str(key)])
        for alias in aliases:
            cleaned = _normalize(alias)
            if cleaned:
                items.append((cleaned, key))
    items.sort(key=lambda pair: (-len(pair[0]), pair[1]))
    return items


def parse_smart_query(
    text: str, sites: Dict[str, object]
) -> SmartQuery:
    """解析一句话；不做网络请求，也不修改站点配置。"""
    raw = _normalize(text)
    if not raw:
        return SmartQuery(None, raw=raw)

    lowered = raw.casefold()
    for alias, key in _candidates(sites):
        index = lowered.find(alias.casefold())
        if index < 0:
            continue
        before = _strip_affixes(raw[:index])
        after = _strip_affixes(raw[index + len(alias):])
        keyword = " ".join(part for part in (before, after) if part)
        return SmartQuery(site_key=key, keyword=keyword, alias=alias, raw=raw)

    # 没认出站点：只把口语剥掉，让「猫」这类输入至少能填进关键词
    return SmartQuery(site_key=None, keyword=_strip_affixes(raw), raw=raw)


def available_names(sites: Dict[str, object], limit: int = 8) -> List[str]:
    """界面提示用：每个站点挑一个最常用的叫法（配置里的第一个别名）。"""
    names: List[str] = []
    for key, site in sites.items():
        aliases = list(getattr(site, "aliases", None) or [])
        names.append(_normalize(aliases[0]) if aliases else str(key))
        if len(names) >= limit:
            break
    return names
