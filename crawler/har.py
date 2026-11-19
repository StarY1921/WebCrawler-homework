"""接口识别：把浏览器里看到的 JSON 请求变成站点配置。

两种输入：

* **HAR 文件**：浏览器 F12 → Network → 右键「Save all as HAR with content」，
  里面带着每个请求的 URL、请求头、POST 体和响应正文。这是登录态站点最省事
  的方式——你已经在浏览器里登录、点过页面，导出来就能复现那次请求。
* **probe 捕获**：`crawler probe <url>` 用系统 Edge / Chrome 打开页面，
  直接抓页面自己发出的 XHR / fetch JSON 响应，不用手动导 HAR。

分析逻辑（两种输入共用）：

1. 在响应 JSON 里找"条目数组"：优先找对象数组，取元素最多、字段最全的那个；
   找不到数组时，把根对象（或某个只有一条数据的对象）当成单条；
2. 从第一条数据推断字段：标量字段直接取，嵌套对象展开成 ``a.b`` 点路径；
3. 识别分页参数（``page`` / ``pn`` / ``pageNum`` 等）并换成 ``{page}`` 占位符；
4. 保留必要的请求头（``x-*`` 签名头、``accept`` / ``referer`` / ``origin`` 等），
   Cookie / Authorization 默认不写进配置，需要时加 ``--secrets``；
5. 生成的站点配置先过一遍 ``load_config`` 校验，再合并进 ``sites.yaml``。

边界：不是逆向签名工具。带签名（WBI 等）的接口仍然抓不动，这里只负责把
浏览器已经成功发出的请求如实复现成配置。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

# 常见分页参数名：命中且值是数字时替换成 {page}
PAGE_PARAMS = (
    "page",
    "pn",
    "pageno",
    "page_no",
    "pagenum",
    "pageindex",
    "page_index",
    "current",
    "curpage",
)
# 默认保留的请求头；x-* 一律保留（很多站点的签名头就是这个前缀）
SAFE_HEADERS = {
    "accept",
    "accept-language",
    "content-type",
    "origin",
    "referer",
    "user-agent",
    "x-requested-with",
}
# 永远不写进配置的请求头（浏览器自动生成 / 会随连接变化）
SKIP_HEADERS = {
    "host",
    "content-length",
    "connection",
    "accept-encoding",
    "cookie",
    "authorization",
}
SECRET_HEADERS = {"cookie", "authorization"}
MAX_FIELDS = 15
MAX_CANDIDATES = 20
MAX_BODY_CHARS = 8_000_000


@dataclass
class ApiCandidate:
    """一个可用的 JSON 接口候选。"""

    url: str
    method: str = "GET"
    status: int = 200
    container: str = "$"
    fields: List[str] = field(default_factory=list)
    item_count: int = 0
    request_json: Optional[Dict[str, Any]] = None
    request_form: Optional[Dict[str, str]] = None
    headers: Dict[str, str] = field(default_factory=dict)
    extra_headers: Dict[str, str] = field(default_factory=dict)
    sample: Dict[str, Any] = field(default_factory=dict)
    origin: str = ""

    @property
    def score(self) -> float:
        """候选排序：条目多、字段全、看起来像接口的优先。"""
        return float(self.item_count) * (1.0 + min(len(self.fields), 12) / 6.0)


class HarError(ValueError):
    """HAR 文件格式不对或里面没有可分析的 JSON 响应。"""


# ---------------------------------------------------------------------------
# JSON 结构分析
# ---------------------------------------------------------------------------

def _scalar(value: Any) -> bool:
    return not isinstance(value, (dict, list))


def _flatten_fields(row: Dict[str, Any]) -> List[str]:
    """把一条数据摊平成点路径字段：标量直接取，嵌套对象展开一层。"""
    names: List[str] = []
    for key, value in row.items():
        if not isinstance(key, str) or not key:
            continue
        if _scalar(value):
            names.append(key)
        elif isinstance(value, dict):
            for sub_key, sub_value in value.items():
                if not isinstance(sub_key, str) or not sub_key:
                    continue
                if _scalar(sub_value):
                    names.append(f"{key}.{sub_key}")
                if len(names) >= MAX_FIELDS:
                    break
        if len(names) >= MAX_FIELDS:
            break
    return names[:MAX_FIELDS]


def _walk(node: Any, path: str = "") -> Iterable[Tuple[str, Any]]:
    """深度优先遍历，产出 (点路径, 值)。"""
    yield path, node
    if isinstance(node, dict):
        for key, value in node.items():
            child = f"{path}.{key}" if path else str(key)
            yield from _walk(value, child)
    elif isinstance(node, list):
        for index, value in enumerate(node[:5]):
            child = f"{path}.{index}" if path else str(index)
            yield from _walk(value, child)


def find_items(payload: Any) -> Optional[Tuple[str, List[Dict[str, Any]]]]:
    """在 JSON 里找最适合当列表的那一组对象。

    返回 (点路径, 对象列表)；``$`` 表示根就是数组 / 对象。
    优先元素多、标量字段多的数组；没有数组时退回根对象（单条接口）。
    """
    best: Optional[Tuple[str, List[Dict[str, Any]]]] = None
    best_score = -1.0
    for path, node in _walk(payload):
        if isinstance(node, list) and node:
            rows = [item for item in node if isinstance(item, dict)]
            if len(rows) < max(1, len(node) // 2):
                continue  # 大半不是对象，不像条目数组
            fields = _flatten_fields(rows[0])
            if not fields:
                continue
            score = float(len(rows)) * (1.0 + min(len(fields), 10) / 5.0)
            if score > best_score:
                best = (path or "$", rows)
                best_score = score
    if best is not None:
        return best

    if isinstance(payload, dict):
        fields = _flatten_fields(payload)
        if len(fields) >= 2:
            return "$", [payload]
    return None


# ---------------------------------------------------------------------------
# URL / 请求头处理
# ---------------------------------------------------------------------------

def _templatize_url(url: str) -> Tuple[str, bool]:
    """把页码类查询参数换成 {page}；返回 (新地址, 是否带占位符)。"""
    parsed = urlparse(str(url or ""))
    if not parsed.query:
        return url, False
    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    changed = False
    output: List[Tuple[str, str]] = []
    for name, value in pairs:
        if name.lower() in PAGE_PARAMS and value.isdigit():
            output.append((name, "{page}"))
            changed = True
        else:
            output.append((name, value))
    if not changed:
        return url, False
    query = urlencode(output, safe="{page}")
    return urlunparse(parsed._replace(query=query)), True


def clean_headers(
    headers: Any, *, secrets: bool = False
) -> Tuple[Dict[str, str], Dict[str, str]]:
    """拆分请求头：返回 (写进配置的头, 敏感头)。

    兼容两种输入：HAR 的 ``[{name, value}]`` 列表，以及 CDP 的 dict。
    """
    public: Dict[str, str] = {}
    hidden: Dict[str, str] = {}
    items: Dict[str, Any] = {}
    if isinstance(headers, dict):
        items = headers
    elif isinstance(headers, list):
        for entry in headers:
            if isinstance(entry, dict) and entry.get("name"):
                items[str(entry["name"])] = entry.get("value", "")
    for raw_name, raw_value in items.items():
        name = str(raw_name or "").strip()
        if not name or name.startswith(":"):
            continue
        lower = name.lower()
        if lower in SKIP_HEADERS:
            if lower in SECRET_HEADERS and secrets:
                hidden[lower] = str(raw_value)
            continue
        if lower.startswith("x-") or lower in SAFE_HEADERS:
            public[name] = str(raw_value)
        elif lower in SECRET_HEADERS:
            hidden[lower] = str(raw_value)
    return public, hidden


def _parse_request_body(
    mime: str, text: Any
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, str]]]:
    body = str(text or "").strip()
    if not body:
        return None, None
    lower = str(mime or "").lower()
    if "json" in lower or body.startswith(("{", "[")):
        try:
            parsed = json.loads(body)
        except ValueError:
            return None, None
        if isinstance(parsed, dict):
            return parsed, None
        return None, None
    if "form" in lower:
        pairs = parse_qsl(body, keep_blank_values=True)
        if pairs:
            return None, dict(pairs)
    return None, None


# ---------------------------------------------------------------------------
# 单个响应的分析
# ---------------------------------------------------------------------------

def analyze_response(
    url: str,
    payload: Any,
    *,
    method: str = "GET",
    status: int = 200,
    headers: Optional[Dict[str, str]] = None,
    body_mime: str = "",
    body_text: str = "",
    secrets: bool = False,
    origin: str = "",
) -> Optional[ApiCandidate]:
    found = find_items(payload)
    if found is None:
        return None
    container, rows = found
    fields = _flatten_fields(rows[0])
    if not fields:
        return None
    public, hidden = clean_headers(headers, secrets=secrets)
    request_json, request_form = _parse_request_body(body_mime, body_text)
    extra = dict(hidden) if secrets else {}
    return ApiCandidate(
        url=str(url),
        method=str(method or "GET").upper(),
        status=int(status or 200),
        container=container,
        fields=fields,
        item_count=len(rows),
        request_json=request_json,
        request_form=request_form,
        headers=public,
        extra_headers=extra,
        sample=rows[0],
        origin=origin,
    )


# ---------------------------------------------------------------------------
# HAR 读取
# ---------------------------------------------------------------------------

def _har_content(entry: Dict[str, Any]) -> Optional[Any]:
    content = entry.get("response", {}).get("content") or {}
    text = content.get("text")
    if not text:
        return None
    if isinstance(text, str) and len(text) > MAX_BODY_CHARS:
        return None
    if content.get("encoding") == "base64":
        return None  # 压缩/二进制响应不分析
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


def load_har(path: str | Path, *, secrets: bool = False) -> List[ApiCandidate]:
    """读取 HAR，返回按得分排序的接口候选。"""
    source = Path(path)
    try:
        raw = json.loads(source.read_text(encoding="utf-8"))
    except OSError as exc:
        raise HarError(f"读取 HAR 失败：{exc}") from exc
    except ValueError as exc:
        raise HarError(f"HAR 不是合法 JSON：{exc}") from exc
    log = raw.get("log") if isinstance(raw, dict) else None
    entries = log.get("entries") if isinstance(log, dict) else None
    if not isinstance(entries, list):
        raise HarError("HAR 缺少 log.entries，可能不是浏览器导出的 HAR")

    candidates: List[ApiCandidate] = []
    seen: set[Tuple[str, str]] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        request = entry.get("request") or {}
        response = entry.get("response") or {}
        url = str(request.get("url") or "")
        method = str(request.get("method") or "GET").upper()
        if not url.startswith(("http://", "https://")):
            continue
        marker = (method, url)
        if marker in seen:
            continue
        seen.add(marker)
        content = response.get("content") or {}
        mime = str(content.get("mimeType") or "")
        payload = _har_content(entry)
        if payload is None:
            continue
        post = request.get("postData") or {}
        candidate = analyze_response(
            url,
            payload,
            method=method,
            status=int(response.get("status") or 200),
            headers=request.get("headers") or {},
            body_mime=str(post.get("mimeType") or ""),
            body_text=str(post.get("text") or ""),
            secrets=secrets,
            origin=f"HAR · {mime}",
        )
        if candidate is not None:
            candidates.append(candidate)
    candidates.sort(key=lambda item: item.score, reverse=True)
    return candidates[:MAX_CANDIDATES]


# ---------------------------------------------------------------------------
# 生成站点配置
# ---------------------------------------------------------------------------

def _slug(url: str) -> str:
    parsed = urlparse(str(url or ""))
    host = re.sub(r"[^a-z0-9]+", "_", parsed.netloc.lower()).strip("_")
    path = PurePosixPath(parsed.path or "/").name
    tail = re.sub(r"[^a-z0-9]+", "_", path.lower()).strip("_")
    text = f"{host}_{tail}" if tail else host
    text = re.sub(r"_+", "_", text).strip("_")
    return (text or "site")[:40]


def _templatize_body(
    body: Optional[Dict[str, Any]]
) -> Optional[Dict[str, Any]]:
    """请求体里的页码类字段也换成 {page}，让 POST 翻页与 URL 翻页一致。"""
    if not isinstance(body, dict):
        return body
    changed = False
    output: Dict[str, Any] = {}
    for key, value in body.items():
        if (
            str(key).lower() in PAGE_PARAMS
            and isinstance(value, (int, str))
            and str(value).isdigit()
        ):
            output[key] = "{page}"
            changed = True
        else:
            output[key] = value
    return output if changed else body


def build_site_dict(
    candidate: ApiCandidate,
    key: str,
    *,
    name: str = "",
    pages: int = 1,
    secrets: bool = False,
) -> Dict[str, Any]:
    """把一个候选转成 ``sites.newkey`` 的映射。"""
    url = str(candidate.url)
    templated_url, has_page = _templatize_url(url)
    max_pages = max(1, int(pages or 1)) if has_page else 1
    site: Dict[str, Any] = {
        "name": name or f"接口 {key}",
        "start_urls": [templated_url],
        "source": "json",
        "max_pages": max_pages,
        "list": {"container": candidate.container, "fields": {
            field_name: field_name for field_name in candidate.fields
        }},
        "output": f"data/{key}",
    }
    headers = dict(candidate.headers)
    if secrets:
        headers.update(candidate.extra_headers)
    if headers:
        site["headers"] = headers
    if candidate.method.upper() == "POST":
        request: Dict[str, Any] = {"method": "POST"}
        if candidate.request_json is not None:
            request["json"] = _templatize_body(candidate.request_json)
        elif candidate.request_form is not None:
            request["form"] = _templatize_body(candidate.request_form)
        site["request"] = request
    return site


def _validate_key(key: str) -> str:
    text = str(key or "").strip()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", text):
        raise HarError(f"站点 key 不合法：{key!r}（字母或下划线开头，只含字母数字下划线）")
    return text


def write_site(
    config_path: str | Path,
    key: str,
    site: Dict[str, Any],
    *,
    keep_existing: bool = False,
) -> Dict[str, int]:
    """把生成的站点合并进 sites.yaml（写前会完整校验）。"""
    import tempfile

    import yaml

    from .config_io import import_config

    clean_key = _validate_key(key)
    fd, temp_name = tempfile.mkstemp(suffix=".yaml", prefix="crawler-site-")
    try:
        with open(fd, "w", encoding="utf-8", closefd=True) as handle:
            yaml.safe_dump(
                {"sites": {clean_key: site}}, handle, allow_unicode=True, sort_keys=False
            )
        return import_config(
            config_path, temp_name, keep_existing=keep_existing
        )
    finally:
        try:
            Path(temp_name).unlink(missing_ok=True)
        except OSError:
            pass


def default_key(candidate: ApiCandidate) -> str:
    return _slug(candidate.url)


def format_candidates(candidates: Sequence[ApiCandidate]) -> str:
    """终端里的一张小表：序号 / 方法 / 状态 / 条数 / 字段 / 地址。"""
    if not candidates:
        return "没有找到可用的 JSON 接口；确认页面需要点一下/等一下才发请求，或改用 HAR 导入。"
    lines = [
        f"{'#':<3} {'方法':<5} {'状态':<5} {'条数':<5} {'字段':<4} 地址"
    ]
    lines.append("-" * 100)
    for index, item in enumerate(candidates, start=1):
        url = item.url if len(item.url) <= 62 else item.url[:61] + "…"
        fields = ",".join(item.fields[:4])
        if len(item.fields) > 4:
            fields += "…"
        lines.append(
            f"{index:<3} {item.method:<5} {item.status:<5} "
            f"{item.item_count:<5} {len(item.fields):<4} {url}"
        )
        lines.append(f"    容器 {item.container} · 字段 {fields}")
    return "\n".join(lines)
