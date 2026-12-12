"""网址一键抓与采集助手共用的临时站点构造逻辑。"""
from __future__ import annotations

import re
from typing import Any, Dict, Optional, Sequence
from urllib.parse import urlparse

from .autodetect import Candidate
from .config import ConfigError, DEFAULT_SETTINGS, SiteConfig, _parse_site

_KEY_RE = re.compile(r"[^a-z0-9]+")


def make_quick_key(host: str, existing: Sequence[str]) -> str:
    """由域名生成合法站点 key，冲突时追加序号；总长不超过 32。"""
    raw = str(host or "").strip().lower()
    host_part = _KEY_RE.sub("_", raw).strip("_")
    base = ("quick_" + host_part).rstrip("_") if host_part else "quick_site"
    base = base[:32]
    used = set(existing)
    if base not in used:
        return base
    index = 2
    while True:
        suffix = f"_{index}"
        candidate = base[: 32 - len(suffix)].rstrip("_") + suffix
        if candidate not in used:
            return candidate
        index += 1


def build_site_dict(
    *,
    key: str,
    url: str,
    title: str,
    candidate: Candidate,
    next_selector: Optional[str],
    pages: int,
    render: bool,
) -> Dict[str, Any]:
    """把识别候选变成可直接加载的站点字典。"""
    fields = dict(candidate.fields or {})
    unique_by: list[str] = []
    if "link" in fields:
        unique_by = ["link"]
    elif "title" in fields:
        unique_by = ["title"]

    site: Dict[str, Any] = {
        "name": (str(title or "").strip() or urlparse(url).netloc or key)[:60],
        "start_urls": [url],
        "list": {"container": candidate.container, "fields": fields},
        "max_pages": max(1, int(pages or 1)),
        "delay": 1.0,
        "jitter": 0.3,
        "timeout": 20,
        "retries": 2,
        "respect_robots": True,
        "output": f"data/{key}",
    }
    if unique_by:
        site["unique_by"] = unique_by
    if next_selector:
        site["next"] = {"selector": next_selector, "attr": "href"}
    if render:
        site["render"] = True
    return site


def site_config_from_dict(
    key: str,
    site: Dict[str, Any],
    defaults: Optional[Dict[str, Any]] = None,
) -> SiteConfig:
    """复用正式站点校验，不生成临时文件。"""
    defaults = defaults or {}
    unknown = set(defaults) - set(DEFAULT_SETTINGS)
    if unknown:
        raise ConfigError(f"defaults：不支持的配置项 {sorted(unknown)}")
    return _parse_site(key, site, {**DEFAULT_SETTINGS, **defaults})
