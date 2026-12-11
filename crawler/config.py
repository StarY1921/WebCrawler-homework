"""配置层：把 YAML 站点配置解析成强类型对象。

设计思路
--------
爬虫之间的差异几乎都在"页面长什么样"，而不在"怎么发请求"。
所以把站点差异全部收敛到 YAML，代码只认四个概念：

    list   —— 列表页里"一条数据"的容器，以及容器内各字段怎么取
    next   —— 下一页链接在哪里（没有就只抓一页）
    detail —— （可选）进入详情页补充字段
    settings —— 限速、超时、重试、渲染等站点级参数

为什么要在加载阶段就严格校验？
因为爬虫最典型的失败不是报错，而是"静默地抓到 0 条"：
选择器写错、字段名拼错、unique_by 引用了不存在的字段……
这些如果等到跑完才发现，时间就白花了。所以宁可启动即失败。
"""

from __future__ import annotations

import dataclasses
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import soupsieve
import yaml
from lxml import etree

from .actions import ActionError, PageAction, parse_actions


class ConfigError(ValueError):
    """配置格式或取值错误。错误信息里带 YAML 路径（如 sites.quotes.list.fields.text）。"""


# ---------------------------------------------------------------------------
# 默认值
# ---------------------------------------------------------------------------

DEFAULT_HEADERS: Dict[str, str] = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

# 内置几个常见 UA，站点配置里不写就随机挑一个。
# 注意：轮换 UA 只是降低"一眼假"的概率，不是反反爬的银弹。
DEFAULT_USER_AGENTS: List[str] = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:144.0) Gecko/20100101 Firefox/144.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.6 Safari/605.1.15",
]

# 常见请求头预设：只覆盖固定的浏览器声明头，UA 仍走 user_agent / UA 池。
# 只影响请求长相，不伪造 TLS 指纹，也不带任何站点凭证。
HEADER_PRESETS: Dict[str, Dict[str, str]] = {
    "none": {},
    "chrome": {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Sec-Ch-Ua": '"Chromium";v="141", "Not?A_Brand";v="24"',
        "Sec-Ch-Ua-Mobile": "?0",
        "Sec-Ch-Ua-Platform": '"Windows"',
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-User": "?1",
        "Upgrade-Insecure-Requests": "1",
    },
    "api": {
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-origin",
        "X-Requested-With": "XMLHttpRequest",
    },
    "mobile": {
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Sec-Ch-Ua-Mobile": "?1",
        "Sec-Ch-Ua-Platform": '"Android"',
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-User": "?1",
        "Upgrade-Insecure-Requests": "1",
    },
}
HEADER_PRESET_NAMES = tuple(HEADER_PRESETS)


# 站点/默认配置里允许出现的"参数类"键。新增参数时改这里即可。
DEFAULT_SETTINGS: Dict[str, Any] = {
    "delay": 1.0,           # 同一域名两次请求之间的最小间隔（秒）
    "jitter": 0.3,          # 在 delay 之上叠加的随机抖动，避免固定节奏
    "timeout": 20.0,        # 单次请求超时（秒）
    "retries": 2,           # 失败重试次数（连接错误 + 429/5xx）
    "respect_robots": True, # 是否遵守 robots.txt
    "max_pages": 1,         # 翻页上限；默认 1，防止误跑整站
    "render": False,        # 是否用系统 Edge / Chrome 渲染 JS 页面
    "render_wait": 0,       # 渲染后额外等待的毫秒数，给异步请求留时间
    "wait_selector": None,  # 渲染时等待某个元素出现再取 HTML
    "wait_until": "domcontentloaded",  # 导航等待策略
    "storage_state": None,  # 登录态文件（Playwright 格式的 cookies / localStorage）
    "encoding": None,       # 强制响应编码（如 gbk）；留空则自动探测
    "headers": {},          # 额外请求头，与 DEFAULT_HEADERS 合并
    "user_agent": None,     # 指定单个 UA（优先级最高）
    "user_agents": [],      # 指定 UA 池，随机挑选
    # 以下为 1.35.0 新增的抓取加固项
    "include_frames": False,   # 渲染时把同源 iframe 内容拼回主文档
    "include_shadow": False,   # 渲染时把 Shadow DOM 内容拼回主文档
    "max_consecutive_errors": 8,  # 连续页面失败达到该值就熔断，避免空转
    "header_preset": "none",   # 请求头预设：none / chrome / api / mobile
    "strict_delay": False,     # true = 同域名全局排队（并发也不会叠加速率）
}

# 字段规则的合法选项。写错选项直接报错，比默默忽略更省时间。
_FIELD_KEYS = {
    "selector", "attr", "multiple", "join", "regex", "default", "strip", "replace",
    "template", "alternates",
}

_SITE_KEYS = set(DEFAULT_SETTINGS) | {
    "name", "start_urls", "output", "unique_by", "list", "next", "detail",
    "source", "aliases", "variables", "cursor", "request", "login",
    "actions", "detail_actions", "download", "sitemap", "extract", "llm",
    # 离线站点包：样本目录。抓取时按 URL 路径读这里的 HTML / JSON，不访问网络。
    "fixtures",
}

# start_urls / 请求体里允许出现的占位符：固定的 keyword / page，加上站点自定义变量
_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
_RESERVED_VARS = {"keyword", "page", "cursor"}


def _iter_strings(value: Any):
    """递归遍历 JSON 结构里的字符串，用于检查请求体占位符。"""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _iter_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _iter_strings(item)


# ---------------------------------------------------------------------------
# 小工具：带位置的类型转换
# ---------------------------------------------------------------------------

def _as_bool(value: Any, where: str) -> bool:
    """YAML 里 true/false 是布尔，但手写时可能写成字符串，这里统一接受。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"true", "yes", "1"}:
            return True
        if text in {"false", "no", "0"}:
            return False
    raise ConfigError(f"{where}：需要布尔值（true/false），当前是 {value!r}")


def _as_int(value: Any, where: str, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{where}：需要整数，当前是 {value!r}")
    if value < minimum:
        raise ConfigError(f"{where}：不能小于 {minimum}，当前是 {value}")
    return value


def _as_float(value: Any, where: str, minimum: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{where}：需要数字，当前是 {value!r}")
    if float(value) < minimum:
        raise ConfigError(f"{where}：不能小于 {minimum}，当前是 {value}")
    return float(value)


def _as_str(value: Any, where: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise ConfigError(f"{where}：需要字符串，当前是 {value!r}")
    if not allow_empty and not value.strip():
        raise ConfigError(f"{where}：不能为空")
    return value.strip()


def _validate_selector(selector: str, where: str) -> str:
    """在加载配置时就编译选择器，避免跑到一半才抛语法错误。

    选择器以 ``xpath:`` 开头时按 XPath 校验（用 lxml 编译），否则按 CSS 校验。
    """
    text = str(selector).strip()
    lowered = text.lower()
    if lowered.startswith(("jsonld:", "meta:", "microdata:")):
        prefix, _, expr = text.partition(":")
        expr = expr.strip()
        if not expr:
            raise ConfigError(f"{where}：{prefix}: 后面不能为空")
        if prefix.lower() in ("meta", "microdata") and "," in expr:
            raise ConfigError(f"{where}：{prefix}: 一次只能写一个键，多个值请用 multiple")
        return f"{prefix}:{expr}"
    if lowered.startswith("xpath:"):
        expr = text[len("xpath:"):].strip()
        if not expr:
            raise ConfigError(f"{where}：xpath 选择器不能为空")
        try:
            etree.XPath(expr)
        except etree.XPathSyntaxError as exc:
            raise ConfigError(f"{where}：XPath 非法（{text!r}）：{exc}") from exc
        return f"xpath:{expr}"
    try:
        soupsieve.compile(text)
    except soupsieve.SelectorSyntaxError as exc:
        raise ConfigError(f"{where}：CSS 选择器非法（{selector!r}）：{exc}") from exc
    return text


def _as_replace(value: Any, where: str) -> List[Tuple[str, str]]:
    """把 replace 统一成有序的 (旧值, 新值) 列表。

    YAML 支持两种写法：``replace: [["￥", ""], ["元", ""]]``
    或 ``replace: {"￥": "", "元": ""}``（映射按书写顺序执行）。
    """
    if value is None:
        return []
    if isinstance(value, dict):
        pairs = list(value.items())
    elif isinstance(value, list):
        pairs = []
        for index, item in enumerate(value):
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                raise ConfigError(
                    f"{where}[{index}]：需要 [旧值, 新值] 两项，当前是 {item!r}"
                )
            pairs.append((item[0], item[1]))
    else:
        raise ConfigError(f"{where}：需要列表或映射，当前是 {type(value).__name__}")

    result: List[Tuple[str, str]] = []
    for old, new in pairs:
        if not isinstance(old, str) or not isinstance(new, str):
            raise ConfigError(f"{where}：替换的旧值和新值都必须是字符串")
        if old == "":
            raise ConfigError(f"{where}：被替换的旧值不能为空")
        result.append((old, new))
    return result


# ---------------------------------------------------------------------------
# 字段规则
# ---------------------------------------------------------------------------

@dataclass
class FieldRule:
    """单个字段怎么从 HTML 里取。

    attr 的取值：
        text（默认）—— 取文本，自动压缩连续空白
        html        —— 取内部 HTML
        href/src/data-src 等 —— 取属性，并自动转成绝对 URL
        其它属性名   —— 原样取属性值
    """

    selector: str
    attr: str = "text"
    multiple: bool = False          # True 时返回列表（或按 join 拼接）
    join: Optional[str] = None      # multiple=True 时用来拼接的分隔符
    regex: Optional[str] = None     # 取值后再做一次正则清洗，有分组取第 1 组
    default: str = ""               # 没匹配到时的兜底值
    strip: bool = True              # 是否去掉首尾空白 / 压缩空白
    replace: List[Tuple[str, str]] = field(default_factory=list)
    template: str = ""             # 用其它字段拼出新值，如 "https://.../video/{bvid}"
    alternates: List[str] = field(default_factory=list)  # 选择器改版时的备用选择器/路径

    @classmethod
    def parse(cls, raw: Any, where: str) -> "FieldRule":
        # 简写：author: "small.author"
        if isinstance(raw, str):
            if not raw.strip():
                raise ConfigError(f"{where}：选择器不能为空")
            selector = _validate_selector(raw.strip(), where)
            return cls(selector=selector)

        if not isinstance(raw, dict):
            raise ConfigError(
                f"{where}：字段配置应为字符串或映射，当前是 {type(raw).__name__}"
            )

        unknown = set(raw) - _FIELD_KEYS
        if unknown:
            raise ConfigError(
                f"{where}：不支持的字段选项 {sorted(unknown)}，可用：{sorted(_FIELD_KEYS)}"
            )

        template = str(raw.get("template", "")).strip()
        selector = raw.get("selector")
        if not isinstance(selector, str) or not selector.strip():
            if not template:
                raise ConfigError(f"{where}：缺少 selector")
            selector = ""
        else:
            selector = _validate_selector(selector.strip(), f"{where}.selector")

        regex = raw.get("regex")
        if regex is not None:
            try:
                re.compile(str(regex))
            except re.error as exc:
                raise ConfigError(f"{where}.regex 不是合法正则：{exc}") from exc

        join = raw.get("join")
        if join is not None and not isinstance(join, str):
            raise ConfigError(f"{where}.join：需要字符串")

        alternates_raw = raw.get("alternates") or []
        if not isinstance(alternates_raw, list) or not all(
            isinstance(item, str) and item.strip() for item in alternates_raw
        ):
            raise ConfigError(f"{where}.alternates：应为非空选择器字符串列表")
        if len(alternates_raw) > 6:
            raise ConfigError(f"{where}.alternates：最多 6 个备用选择器")
        alternates = [
            _validate_selector(item.strip(), f"{where}.alternates")
            for item in alternates_raw
        ]

        return cls(
            selector=selector,
            attr=str(raw.get("attr", "text")).strip() or "text",
            multiple=_as_bool(raw.get("multiple", False), f"{where}.multiple"),
            join=join,
            regex=None if regex is None else str(regex),
            default=str(raw.get("default", "")),
            strip=_as_bool(raw.get("strip", True), f"{where}.strip"),
            replace=_as_replace(raw.get("replace"), f"{where}.replace"),
            template=template,
            alternates=alternates,
        )


# ---------------------------------------------------------------------------
# 列表页 / 翻页 / 详情页规则
# ---------------------------------------------------------------------------

@dataclass
class ListRule:
    """列表页规则：哪些元素是"一条数据"，以及每条数据里怎么取字段。

    ``container`` 是主容器；``containers`` 存放额外容器（多区域合并）。
    多容器常用于"主列表 + 置顶/推荐位"，两段结构相同、只是选择器不同。
    """

    container: str
    fields: Dict[str, FieldRule]
    containers: List[str] = field(default_factory=list)

    @property
    def all_containers(self) -> List[str]:
        return [self.container, *self.containers]

    @staticmethod
    def _selectors(raw: Dict[str, Any], where: str) -> List[str]:
        """解析 container / containers；只允许二选一。"""
        single = raw.get("container")
        many = raw.get("containers")
        if single is not None and many is not None:
            raise ConfigError(f"{where}：container 与 containers 只能写一个")
        if many is not None:
            if not isinstance(many, list) or not many:
                raise ConfigError(
                    f"{where}.containers：应为非空列表，如 [\"div.item\", \"div.pinned\"]"
                )
            if len(many) > 8:
                raise ConfigError(f"{where}.containers：最多支持 8 个容器")
            if not all(isinstance(item, str) and item.strip() for item in many):
                raise ConfigError(f"{where}.containers：每一项都应为非空字符串")
            return [item.strip() for item in many]
        if not isinstance(single, str) or not single.strip():
            raise ConfigError(
                f"{where}：缺少 container（列表项选择器），或用 containers 写多个"
            )
        return [single.strip()]

    @classmethod
    def parse(cls, raw: Any, where: str) -> "ListRule":
        if not isinstance(raw, dict):
            raise ConfigError(f"{where}：应为映射，包含 container 和 fields")

        unknown = set(raw) - {"container", "containers", "fields"}
        if unknown:
            raise ConfigError(f"{where}：不支持的配置项 {sorted(unknown)}")

        selectors = [
            _validate_selector(item, f"{where}.container")
            for item in cls._selectors(raw, where)
        ]

        fields_raw = raw.get("fields")
        if not isinstance(fields_raw, dict) or not fields_raw:
            raise ConfigError(f"{where}：缺少 fields，且至少定义一个字段")

        fields = {
            str(name): FieldRule.parse(value, f"{where}.fields.{name}")
            for name, value in fields_raw.items()
        }
        return cls(
            container=selectors[0], fields=fields, containers=selectors[1:]
        )

    @classmethod
    def parse_json(cls, raw: Any, where: str) -> "ListRule":
        """JSON 接口源：container 是取数组的点路径，字段也是点路径。

        例：container: data.list；字段 owner.name / stat.view。
        """
        if not isinstance(raw, dict):
            raise ConfigError(f"{where}：应为映射，包含 container 和 fields")

        unknown = set(raw) - {"container", "containers", "fields"}
        if unknown:
            raise ConfigError(f"{where}：不支持的配置项 {sorted(unknown)}")

        selectors = cls._selectors(raw, where)

        fields_raw = raw.get("fields")
        if not isinstance(fields_raw, dict) or not fields_raw:
            raise ConfigError(f"{where}：缺少 fields，且至少定义一个字段")

        fields: Dict[str, FieldRule] = {}
        for name, value in fields_raw.items():
            if isinstance(value, str):
                path = value.strip()
                if not path:
                    raise ConfigError(f"{where}.fields.{name}：路径不能为空")
                fields[str(name)] = FieldRule(selector=path)
                continue
            if not isinstance(value, dict):
                raise ConfigError(f"{where}.fields.{name}：应为路径字符串或映射")
            unknown_field = set(value) - {
                "path", "selector", "regex", "default", "replace", "template",
                "alternates",
            }
            if unknown_field:
                raise ConfigError(
                    f"{where}.fields.{name}：不支持的配置项 {sorted(unknown_field)}"
                )
            path = value.get("path", value.get("selector"))
            template = str(value.get("template", "")).strip()
            if not isinstance(path, str) or not path.strip():
                if not template:
                    raise ConfigError(f"{where}.fields.{name}：缺少 path")
                path = ""
            alternates_raw = value.get("alternates") or []
            if not isinstance(alternates_raw, list) or not all(
                isinstance(item, str) and item.strip() for item in alternates_raw
            ):
                raise ConfigError(
                    f"{where}.fields.{name}.alternates：应为非空路径字符串列表"
                )
            alternates = [item.strip() for item in alternates_raw]
            regex = value.get("regex")
            if regex is not None:
                try:
                    re.compile(str(regex))
                except re.error as exc:
                    raise ConfigError(
                        f"{where}.fields.{name}.regex 不是合法正则：{exc}"
                    ) from exc
            default_raw = value.get("default")
            fields[str(name)] = FieldRule(
                selector=path.strip(),
                regex=None if regex is None else str(regex),
                # 0 / False 这类默认值不能用 `or ""`，否则会被当成没填
                default="" if default_raw is None else str(default_raw),
                replace=_as_replace(value.get("replace"), f"{where}.fields.{name}.replace"),
                template=template,
                alternates=alternates,
            )
        return cls(container=selectors[0], fields=fields, containers=selectors[1:])


@dataclass
class NextRule:
    """翻页规则：下一页链接放在哪个元素的哪个属性里。"""

    selector: str
    attr: str = "href"

    @classmethod
    def parse(cls, raw: Any, where: str) -> "NextRule":
        if not isinstance(raw, dict):
            raise ConfigError(f"{where}：应为映射，包含 selector（可选 attr）")

        unknown = set(raw) - {"selector", "attr"}
        if unknown:
            raise ConfigError(f"{where}：不支持的配置项 {sorted(unknown)}")

        selector = raw.get("selector")
        if not isinstance(selector, str) or not selector.strip():
            raise ConfigError(f"{where}：缺少 selector")
        selector = _validate_selector(selector.strip(), f"{where}.selector")

        attr = raw.get("attr", "href")
        if not isinstance(attr, str) or not attr.strip():
            raise ConfigError(f"{where}.attr：需要非空字符串")

        return cls(selector=selector, attr=attr.strip())


@dataclass
class CursorRule:
    """JSON 游标翻页：从响应里取下一页游标，填回 URL 的 {cursor}。"""

    path: str
    start: str = "0"
    end_path: str = ""

    @classmethod
    def parse(cls, raw: Any, where: str) -> "CursorRule":
        if not isinstance(raw, dict):
            raise ConfigError(
                f"{where}：应为映射，包含 path（可选 start / end_path）"
            )
        unknown = set(raw) - {"path", "start", "end_path"}
        if unknown:
            raise ConfigError(f"{where}：不支持的配置项 {sorted(unknown)}")

        path = raw.get("path")
        if not isinstance(path, str) or not path.strip():
            raise ConfigError(f"{where}：缺少 path（响应里游标的点路径）")
        path = path.strip()

        start = raw.get("start", "0")
        if isinstance(start, (str, int)) and str(start).strip():
            start = str(start).strip()
        else:
            raise ConfigError(f"{where}.start：需要非空字符串或数字")

        end_path = raw.get("end_path", "")
        if end_path in (None, ""):
            end_path = ""
        elif not isinstance(end_path, str) or not end_path.strip():
            raise ConfigError(f"{where}.end_path：需要非空字符串")
        else:
            end_path = end_path.strip()
        return cls(path=path, start=start, end_path=end_path)


@dataclass
class RequestRule:
    """请求方式：默认 GET；POST 时可带 JSON 或表单请求体。

    请求体里的字符串支持 ``{keyword}`` / ``{page}`` / ``{cursor}`` 与站点变量，
    翻页参数既可以放在网址里，也可以放在请求体里（二选一即可）。
    """

    method: str = "GET"
    json: Optional[Dict[str, Any]] = None
    form: Optional[Dict[str, Any]] = None

    @property
    def is_post(self) -> bool:
        return self.method == "POST"

    def has_placeholder(self, name: str) -> bool:
        token = "{" + str(name) + "}"
        if self.json is not None:
            return any(token in text for text in _iter_strings(self.json))
        return any(token in text for text in _iter_strings(self.form or {}))

    def placeholders(self) -> set[str]:
        found: set[str] = set()
        for text in _iter_strings(self.json if self.json is not None else self.form or {}):
            found.update(_PLACEHOLDER_RE.findall(text))
        return found

    @classmethod
    def parse(cls, raw: Any, where: str) -> "RequestRule":
        if not isinstance(raw, dict):
            raise ConfigError(
                f"{where}：应为映射，包含 method（可选 json / form）"
            )
        unknown = set(raw) - {"method", "json", "form"}
        if unknown:
            raise ConfigError(f"{where}：不支持的配置项 {sorted(unknown)}")

        method = str(raw.get("method") or "GET").strip().upper()
        if method not in ("GET", "POST"):
            raise ConfigError(f"{where}.method：目前只支持 GET 或 POST")

        json_body = raw.get("json")
        form_body = raw.get("form")
        if json_body is not None and form_body is not None:
            raise ConfigError(f"{where}：json 与 form 只能选一个")
        if method == "GET" and (json_body is not None or form_body is not None):
            raise ConfigError(f"{where}：请求体只支持 POST")

        if json_body is not None:
            if not isinstance(json_body, dict) or not json_body:
                raise ConfigError(f"{where}.json：应为非空映射")
            try:
                json.dumps(json_body, ensure_ascii=False)
            except (TypeError, ValueError) as exc:
                raise ConfigError(f"{where}.json：无法序列化为 JSON（{exc}）") from exc
            if not all(isinstance(key, str) for key in json_body):
                raise ConfigError(f"{where}.json：键必须是字符串")
        if form_body is not None:
            if not isinstance(form_body, dict) or not form_body:
                raise ConfigError(f"{where}.form：应为非空映射")
            for key, value in form_body.items():
                if not isinstance(key, str) or not key:
                    raise ConfigError(f"{where}.form：键必须是非空字符串")
                if isinstance(value, (dict, list)):
                    raise ConfigError(
                        f"{where}.form.{key}：表单值只能是字符串 / 数字 / 布尔"
                    )
        return cls(
            method=method,
            json=dict(json_body) if json_body is not None else None,
            form=dict(form_body) if form_body is not None else None,
        )


@dataclass
class DetailRule:
    """详情页规则：先靠列表页拿到 URL，再进详情页补字段。"""

    url_from: str
    fields: Dict[str, FieldRule]

    @classmethod
    def parse(cls, raw: Any, where: str) -> "DetailRule":
        if not isinstance(raw, dict):
            raise ConfigError(f"{where}：应为映射，包含 url_from 和 fields")

        unknown = set(raw) - {"url_from", "fields"}
        if unknown:
            raise ConfigError(f"{where}：不支持的配置项 {sorted(unknown)}")

        url_from = raw.get("url_from")
        if not isinstance(url_from, str) or not url_from.strip():
            raise ConfigError(f"{where}：缺少 url_from（列表页里存详情页链接的字段名）")

        fields_raw = raw.get("fields")
        if not isinstance(fields_raw, dict) or not fields_raw:
            raise ConfigError(f"{where}：缺少 fields，且至少定义一个字段")

        fields = {
            str(name): FieldRule.parse(value, f"{where}.fields.{name}")
            for name, value in fields_raw.items()
        }
        return cls(url_from=url_from.strip(), fields=fields)


@dataclass
class DownloadRule:
    """附件下载规则：把某字段里的文件地址下载到本地目录。

    命名模板支持用条目字段拼名，例如 ``{title}_{id}``；留空时用 URL 里的文件名。
    ``ext`` 留空则按响应 Content-Type / URL 后缀推断。
    """

    url_from: str
    directory: str = "data/files"
    name: str = ""
    ext: str = ""
    max_size: int = 20 * 1024 * 1024
    min_size: int = 0
    overwrite: bool = False
    concurrency: int = 1

    @classmethod
    def parse(cls, raw: Any, where: str) -> "DownloadRule":
        if not isinstance(raw, dict):
            raise ConfigError(f"{where}：应为映射，包含 url_from 和 dir")
        unknown = set(raw) - {
            "url_from", "dir", "directory", "name", "ext",
            "max_size", "min_size", "overwrite", "concurrency", "resume",
        }
        if unknown:
            raise ConfigError(f"{where}：不支持的配置项 {sorted(unknown)}")
        url_from = raw.get("url_from")
        if not isinstance(url_from, str) or not url_from.strip():
            raise ConfigError(f"{where}：缺少 url_from（哪个字段里存文件地址）")
        directory = raw.get("dir") or raw.get("directory") or "data/files"
        if not isinstance(directory, str) or not directory.strip():
            raise ConfigError(f"{where}.dir：需要非空目录路径")
        name = raw.get("name") or ""
        if not isinstance(name, str):
            raise ConfigError(f"{where}.name：需要字符串模板")
        ext = raw.get("ext") or ""
        if not isinstance(ext, str):
            raise ConfigError(f"{where}.ext：需要字符串，如 .pdf")
        ext = ext.strip()
        if ext and not ext.startswith("."):
            ext = "." + ext

        def _size(value: Any, default: int, label: str) -> int:
            if value is None:
                return default
            try:
                number = int(value)
            except (TypeError, ValueError):
                raise ConfigError(f"{where}.{label}：需要整数字节数") from None
            if number < 0 or number > 1024 * 1024 * 1024:
                raise ConfigError(f"{where}.{label}：需要在 0 ~ 1GB 之间")
            return number

        max_size = _size(raw.get("max_size"), 20 * 1024 * 1024, "max_size")
        min_size = _size(raw.get("min_size"), 0, "min_size")
        if max_size and min_size and min_size > max_size:
            raise ConfigError(f"{where}：min_size 不能大于 max_size")
        try:
            concurrency = int(raw.get("concurrency", 1) or 1)
        except (TypeError, ValueError):
            raise ConfigError(f"{where}.concurrency：需要 1–4 的整数") from None
        if concurrency < 1 or concurrency > 4:
            raise ConfigError(f"{where}.concurrency：需要在 1–4 之间")
        return cls(
            url_from=url_from.strip(),
            directory=directory.strip(),
            name=name.strip(),
            ext=ext,
            max_size=max_size,
            min_size=min_size,
            overwrite=_as_bool(raw.get("overwrite", False), f"{where}.overwrite"),
            concurrency=concurrency,
        )


# ---------------------------------------------------------------------------
# 实验功能（1.38.0）：sitemap 源与正文提取
# ---------------------------------------------------------------------------

@dataclass
class SitemapRule:
    """把 sitemap 当成页面列表：逐个 URL 当一页抽取，不再翻页。

    ``include`` / ``exclude`` 是子串过滤；``max_urls`` 防止误抓整站。
    """

    url: str
    follow_index: bool = True
    max_urls: int = 200
    include: str = ""
    exclude: str = ""

    @classmethod
    def parse(cls, raw: Any, where: str) -> "SitemapRule":
        if isinstance(raw, str):
            raw = {"url": raw}
        if not isinstance(raw, dict):
            raise ConfigError(f"{where}：应为映射（含 url）或直接写 sitemap 地址")
        unknown = set(raw) - {"url", "follow_index", "max_urls", "include", "exclude"}
        if unknown:
            raise ConfigError(f"{where}：不支持的配置项 {sorted(unknown)}")
        url = raw.get("url")
        if not isinstance(url, str) or not url.strip():
            raise ConfigError(f"{where}：缺少 url（sitemap.xml 地址）")
        url = url.strip()
        if not url.lower().startswith(("http://", "https://")):
            raise ConfigError(f"{where}.url：需要 http(s) 地址，当前是 {url!r}")
        try:
            max_urls = int(raw.get("max_urls", 200) or 200)
        except (TypeError, ValueError):
            raise ConfigError(f"{where}.max_urls：需要整数") from None
        if max_urls < 1 or max_urls > 20000:
            raise ConfigError(f"{where}.max_urls：需要在 1–20000 之间")
        include = raw.get("include", "")
        exclude = raw.get("exclude", "")
        if not isinstance(include, str) or not isinstance(exclude, str):
            raise ConfigError(f"{where}：include / exclude 需要字符串子串")
        return cls(
            url=url,
            follow_index=_as_bool(raw.get("follow_index", True), f"{where}.follow_index"),
            max_urls=max_urls,
            include=include.strip(),
            exclude=exclude.strip(),
        )


@dataclass
class ExtractRule:
    """正文提取：给每条数据多带两列 ``_text``（纯文本）与 ``_markdown``。

    详情页抓到时从详情页取；没有详情页时从当前列表页取（适合「每页一篇」的
    sitemap 站点）。``min_chars`` 太短的页面不写这两列，避免导航页污染数据。
    """

    main: bool = True
    markdown: bool = True
    min_chars: int = 200

    @classmethod
    def parse(cls, raw: Any, where: str) -> "ExtractRule":
        if raw is True or raw is None:
            raw = {}
        if not isinstance(raw, dict):
            raise ConfigError(f"{where}：应为映射（main / markdown / min_chars）")
        unknown = set(raw) - {"main", "markdown", "min_chars"}
        if unknown:
            raise ConfigError(f"{where}：不支持的配置项 {sorted(unknown)}")
        try:
            min_chars = int(raw.get("min_chars", 200) or 200)
        except (TypeError, ValueError):
            raise ConfigError(f"{where}.min_chars：需要整数") from None
        if min_chars < 0 or min_chars > 100000:
            raise ConfigError(f"{where}.min_chars：需要在 0–100000 之间")
        return cls(
            main=_as_bool(raw.get("main", True), f"{where}.main"),
            markdown=_as_bool(raw.get("markdown", True), f"{where}.markdown"),
            min_chars=min_chars,
        )


# ---------------------------------------------------------------------------
# 账号自动登录规则
# ---------------------------------------------------------------------------

@dataclass
class LoginRule:
    """账号密码自动登录：填表 → 提交 → 等成功标记。

    只做普通表单登录，不处理验证码 / 2FA；检测到挑战标记就停下，
    由人工用 ``login`` 命令完成。选择器写法与 list.fields 一致。
    """

    url: str
    username: str
    password: str
    submit: str = ""
    success: str = ""
    captcha: List[str] = field(default_factory=list)

    @classmethod
    def parse(cls, raw: Any, where: str) -> "LoginRule":
        if not isinstance(raw, dict):
            raise ConfigError(
                f"{where}：应为映射，包含 url / username / password"
            )
        unknown = set(raw) - {
            "url", "username", "password", "submit", "success", "captcha",
        }
        if unknown:
            raise ConfigError(f"{where}：不支持的配置项 {sorted(unknown)}")

        url = raw.get("url")
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            raise ConfigError(f"{where}.url：需要 http(s) 地址")

        selectors: Dict[str, str] = {}
        for key in ("username", "password"):
            value = raw.get(key)
            if not isinstance(value, str) or not value.strip():
                raise ConfigError(f"{where}.{key}：需要非空 CSS 选择器")
            selectors[key] = _validate_selector(value.strip(), f"{where}.{key}")

        for key in ("submit", "success"):
            value = raw.get(key)
            if value in (None, ""):
                selectors[key] = ""
            elif not isinstance(value, str) or not value.strip():
                raise ConfigError(f"{where}.{key}：需要非空 CSS 选择器")
            else:
                selectors[key] = _validate_selector(value.strip(), f"{where}.{key}")

        captcha_raw = raw.get("captcha") or []
        if not isinstance(captcha_raw, list) or not all(
            isinstance(item, str) and item.strip() for item in captcha_raw
        ):
            raise ConfigError(f"{where}.captcha：应为 CSS 选择器字符串列表")
        captcha = [
            _validate_selector(item.strip(), f"{where}.captcha")
            for item in captcha_raw
        ]

        return cls(
            url=url.strip(),
            username=selectors["username"],
            password=selectors["password"],
            submit=selectors["submit"],
            success=selectors["success"],
            captcha=captcha,
        )


# ---------------------------------------------------------------------------
# LLM 增强规则（可选）
# ---------------------------------------------------------------------------

LLM_FIELD_TYPES = ("string", "number", "integer", "boolean", "array")
_LLM_KEYS = {"enabled", "allow_content", "extract", "classify", "score"}
_LLM_EXTRACT_KEYS = {"fields", "normalize"}
_LLM_CLASSIFY_KEYS = {"field", "labels", "target"}
_LLM_SCORE_KEYS = {"field", "query", "threshold", "drop_below"}


@dataclass
class LlmFieldSpec:
    """一个待抽取字段；``name`` 会直接成为输出列名。"""

    name: str
    description: str = ""
    type: str = "string"


@dataclass
class LlmExtractRule:
    fields: List[LlmFieldSpec] = field(default_factory=list)
    normalize: bool = True


@dataclass
class LlmClassifyRule:
    field: str = "llm_category"
    labels: List[str] = dataclasses.field(default_factory=list)
    target: str = ""


@dataclass
class LlmScoreRule:
    field: str = "llm_score"
    query: str = ""
    threshold: float = 0.5
    drop_below: bool = False


@dataclass
class LlmSiteRule:
    """站点级 LLM 配置；连接信息仍走 .env，这里只描述"要做什么"。"""

    enabled: bool = True
    allow_content: bool = False
    extract: Optional[LlmExtractRule] = None
    classify: Optional[LlmClassifyRule] = None
    score: Optional[LlmScoreRule] = None

    @property
    def output_fields(self) -> List[str]:
        names: List[str] = []
        if self.extract is not None:
            for spec in self.extract.fields:
                if spec.name not in names:
                    names.append(spec.name)
        if self.classify is not None and self.classify.field not in names:
            names.append(self.classify.field)
        if self.score is not None and self.score.field not in names:
            names.append(self.score.field)
        return names


def _check_field_name(name: str, where: str) -> str:
    text = str(name or "").strip()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", text):
        raise ConfigError(f"{where}：字段名 {name!r} 不合法，只能字母 / 数字 / 下划线")
    if text in {"_text", "_markdown", "_llm_text", "_llm_drop"}:
        raise ConfigError(f"{where}：{text!r} 是内部字段，不能用作 LLM 输出字段")
    return text


def _parse_llm_fields(raw: Any, where: str) -> List[LlmFieldSpec]:
    specs: List[LlmFieldSpec] = []
    seen: set[str] = set()

    def add(name: Any, description: Any = "", type_: Any = "string") -> None:
        field_name = _check_field_name(name, where)
        if field_name in seen:
            raise ConfigError(f"{where}：字段 {field_name!r} 重复")
        seen.add(field_name)
        field_type = str(type_ or "string").strip().lower()
        if field_type not in LLM_FIELD_TYPES:
            raise ConfigError(
                f"{where}：字段 {field_name!r} 的 type 需要 "
                f"{' / '.join(LLM_FIELD_TYPES)}，当前是 {type_!r}"
            )
        specs.append(
            LlmFieldSpec(
                name=field_name,
                description=str(description or field_name).strip(),
                type=field_type,
            )
        )

    if isinstance(raw, dict):
        for name, value in raw.items():
            if isinstance(value, dict):
                unknown = set(value) - {"description", "type"}
                if unknown:
                    raise ConfigError(
                        f"{where}[{name}]：不支持的配置项 {sorted(unknown)}"
                    )
                add(
                    name,
                    value.get("description", name),
                    value.get("type", "string"),
                )
            else:
                add(name, value if value is not None else name)
    elif isinstance(raw, list):
        for index, item in enumerate(raw):
            if isinstance(item, str):
                add(item)
            elif isinstance(item, dict):
                unknown = set(item) - {"name", "description", "type"}
                if unknown:
                    raise ConfigError(
                        f"{where}[{index}]：不支持的配置项 {sorted(unknown)}"
                    )
                add(
                    item.get("name"),
                    item.get("description", item.get("name")),
                    item.get("type", "string"),
                )
            else:
                raise ConfigError(f"{where}[{index}]：应为字段名或映射")
    else:
        raise ConfigError(f"{where}：fields 应为映射或列表")
    if not specs:
        raise ConfigError(f"{where}：至少配置一个字段")
    return specs


def _parse_llm(raw: Any, where: str) -> LlmSiteRule:
    if raw is True:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}：应为映射（enabled / extract / classify / score）")
    unknown = set(raw) - _LLM_KEYS
    if unknown:
        raise ConfigError(f"{where}：不支持的配置项 {sorted(unknown)}")

    extract_rule = None
    if raw.get("extract") is not None:
        extract_raw = raw["extract"]
        if not isinstance(extract_raw, dict):
            raise ConfigError(f"{where}.extract：应为映射（fields / normalize）")
        unknown = set(extract_raw) - _LLM_EXTRACT_KEYS
        if unknown:
            raise ConfigError(f"{where}.extract：不支持的配置项 {sorted(unknown)}")
        extract_rule = LlmExtractRule(
            fields=_parse_llm_fields(extract_raw.get("fields"), f"{where}.extract.fields"),
            normalize=_as_bool(
                extract_raw.get("normalize", True), f"{where}.extract.normalize"
            ),
        )

    classify_rule = None
    if raw.get("classify") is not None:
        classify_raw = raw["classify"]
        if not isinstance(classify_raw, dict):
            raise ConfigError(f"{where}.classify：应为映射（field / labels / target）")
        unknown = set(classify_raw) - _LLM_CLASSIFY_KEYS
        if unknown:
            raise ConfigError(f"{where}.classify：不支持的配置项 {sorted(unknown)}")
        labels_raw = classify_raw.get("labels")
        if not isinstance(labels_raw, list) or not labels_raw:
            raise ConfigError(f"{where}.classify.labels：应为非空字符串列表")
        labels: List[str] = []
        for item in labels_raw:
            text = str(item or "").strip()
            if text and text not in labels:
                labels.append(text)
        if not labels:
            raise ConfigError(f"{where}.classify.labels：至少一个非空标签")
        target = str(classify_raw.get("target", "") or "").strip()
        if target and target not in labels:
            raise ConfigError(
                f"{where}.classify.target={target!r} 不在 labels 里：{labels}"
            )
        classify_rule = LlmClassifyRule(
            field=_check_field_name(
                classify_raw.get("field", "llm_category"), f"{where}.classify.field"
            ),
            labels=labels,
            target=target,
        )

    score_rule = None
    if raw.get("score") is not None:
        score_raw = raw["score"]
        if not isinstance(score_raw, dict):
            raise ConfigError(f"{where}.score：应为映射（field / query / threshold）")
        unknown = set(score_raw) - _LLM_SCORE_KEYS
        if unknown:
            raise ConfigError(f"{where}.score：不支持的配置项 {sorted(unknown)}")
        threshold_raw = score_raw.get("threshold", 0.5)
        try:
            threshold = float(threshold_raw)
        except (TypeError, ValueError):
            raise ConfigError(f"{where}.score.threshold：需要 0–1 的数字") from None
        if not 0.0 <= threshold <= 1.0:
            raise ConfigError(f"{where}.score.threshold：需要在 0–1 之间")
        score_rule = LlmScoreRule(
            field=_check_field_name(
                score_raw.get("field", "llm_score"), f"{where}.score.field"
            ),
            query=str(score_raw.get("query", "") or "").strip(),
            threshold=threshold,
            drop_below=_as_bool(
                score_raw.get("drop_below", False), f"{where}.score.drop_below"
            ),
        )

    if extract_rule is None and classify_rule is None and score_rule is None:
        enabled = _as_bool(raw.get("enabled", True), f"{where}.enabled")
        if enabled:
            raise ConfigError(f"{where}：至少配置 extract / classify / score 之一")

    # 三个能力写出的列不能重名，否则后写的会覆盖先写的
    output_names: List[str] = []
    if extract_rule is not None:
        output_names.extend(spec.name for spec in extract_rule.fields)
    for label, rule in (("classify", classify_rule), ("score", score_rule)):
        if rule is None:
            continue
        if rule.field in output_names:
            raise ConfigError(
                f"{where}.{label}.field={rule.field!r} 与前面的输出字段重名"
            )
        output_names.append(rule.field)

    return LlmSiteRule(
        enabled=_as_bool(raw.get("enabled", True), f"{where}.enabled"),
        allow_content=_as_bool(
            raw.get("allow_content", False), f"{where}.allow_content"
        ),
        extract=extract_rule,
        classify=classify_rule,
        score=score_rule,
    )


# ---------------------------------------------------------------------------
# 站点配置
# ---------------------------------------------------------------------------

@dataclass
class SiteConfig:
    key: str
    name: str
    start_urls: List[str]
    list_rule: ListRule
    output: str
    source: str = "html"
    next_rule: Optional[NextRule] = None
    detail: Optional[DetailRule] = None
    unique_by: List[str] = field(default_factory=list)
    max_pages: int = 1
    delay: float = 1.0
    jitter: float = 0.3
    timeout: float = 20.0
    retries: int = 2
    respect_robots: bool = True
    render: bool = False
    render_wait: int = 0
    wait_selector: Optional[str] = None
    wait_until: str = "domcontentloaded"
    storage_state: Optional[str] = None
    encoding: Optional[str] = None
    headers: Dict[str, str] = field(default_factory=dict)
    user_agent: Optional[str] = None
    user_agents: List[str] = field(default_factory=list)
    aliases: List[str] = field(default_factory=list)   # 一句话搜索时能认出的叫法
    # 自定义占位符：start_urls 里写 {oid}，值来自这里（界面 / --var 可覆盖）
    variables: Dict[str, str] = field(default_factory=dict)
    cursor: Optional[CursorRule] = None
    request: Optional[RequestRule] = None
    login: Optional[LoginRule] = None
    # 页面动作：渲染后先点 / 滚 / 填，再取值（需要 render: true）
    actions: List[PageAction] = field(default_factory=list)
    detail_actions: List[PageAction] = field(default_factory=list)
    # 抓取加固（1.35.0）
    include_frames: bool = False      # 渲染时把同源 iframe 内容拼回主文档
    include_shadow: bool = False      # 渲染时把 Shadow DOM 内容拼回主文档
    max_consecutive_errors: int = 8   # 连续失败达到该值就熔断
    header_preset: str = "none"       # 请求头预设：none / chrome / api / mobile
    strict_delay: bool = False        # 同域名全局排队（并发不叠加速率）
    # 附件下载（1.35.0）
    download: Optional[DownloadRule] = None
    # 实验功能（1.38.0）：sitemap 页面列表 / 正文与 Markdown 提取
    sitemap: Optional[SitemapRule] = None
    extract: Optional[ExtractRule] = None
    # LLM 增强（可选）：抽取字段 / 分类 / 相关性打分
    llm: Optional[LlmSiteRule] = None
    # 离线站点包安装后的样本目录。内存里会解析成相对配置项目的绝对路径；
    # 写回 YAML 时用文件里的原始相对路径，不要把这个字段再序列化回去。
    fixtures: str = ""

    @property
    def entry_url(self) -> str:
        """取首个起始网址；仅配置 sitemap 时，使用其地址作为站点入口。"""
        if self.start_urls:
            return self.start_urls[0]
        return self.sitemap.url if self.sitemap is not None else ""

    @property
    def page_limit(self) -> int:
        """当前抓取模式的配置页数上限。"""
        return self.sitemap.max_urls if self.sitemap is not None else self.max_pages

    @property
    def llm_output_fields(self) -> List[str]:
        """LLM 会写入的列名；这些列不能出现在 unique_by 里。"""
        return self.llm.output_fields if self.llm is not None else []

    @property
    def field_names(self) -> List[str]:
        """输出列的固定顺序：列表字段在前，详情字段在后。

        固定顺序很重要：CSV 表头一旦确定，后续每条数据按同一顺序写，
        避免不同记录字段顺序不一致导致列错位。
        """
        names = list(self.list_rule.fields)
        if self.detail:
            for name in self.detail.fields:
                if name not in names:
                    names.append(name)
        if self.extract is not None:
            if self.extract.main:
                names.append("_text")
            if self.extract.markdown:
                names.append("_markdown")
        for name in self.llm_output_fields:
            if name not in names:
                names.append(name)
        return names

    @property
    def needs_keyword(self) -> bool:
        """start_urls 里有 {keyword} 时，启动前必须提供关键词。"""
        return any("{keyword}" in url for url in self.start_urls)

    @property
    def paged_by_template(self) -> bool:
        """网址或请求体里有 {page} 时，靠页码模板翻页。"""
        if any("{page}" in url for url in self.start_urls):
            return True
        return self.request is not None and self.request.has_placeholder("page")

    @property
    def paged_by_cursor(self) -> bool:
        """JSON 源配置了 cursor 时，靠响应游标翻页。"""
        return self.cursor is not None

    def describe(self) -> str:
        return f"{self.key}（{self.name}）"


@dataclass
class AppConfig:
    path: Path
    defaults: Dict[str, Any]
    sites: Dict[str, SiteConfig]

    def get(self, key: str) -> SiteConfig:
        if key not in self.sites:
            available = "、".join(sorted(self.sites)) or "（空）"
            raise ConfigError(f"未找到站点 {key!r}，可选：{available}")
        return self.sites[key]


# ---------------------------------------------------------------------------
# 站点解析
# ---------------------------------------------------------------------------

def _parse_site(key: str, raw: Any, defaults: Dict[str, Any]) -> SiteConfig:
    """把单个站点的原始 YAML 映射解析成 SiteConfig。"""
    where = f"sites.{key}"

    if not isinstance(raw, dict):
        raise ConfigError(f"{where}：站点配置应为映射")

    unknown = set(raw) - _SITE_KEYS
    if unknown:
        raise ConfigError(f"{where}：不支持的配置项 {sorted(unknown)}")

    # start_urls: allow str or list; always validate http(s)
    start_urls_raw = raw.get("start_urls")
    if isinstance(start_urls_raw, str):
        start_urls_raw = [start_urls_raw]
    if isinstance(start_urls_raw, list) and start_urls_raw:
        start_urls = []
        for url in start_urls_raw:
            if not isinstance(url, str) or not url.startswith(("http://", "https://")):
                raise ConfigError(f"{where}.start_urls：{url!r} 不是 http(s) 地址")
            start_urls.append(url)
    elif raw.get("sitemap") is not None:
        # sitemap 模式不需要 start_urls：页面列表直接来自 sitemap
        start_urls = []
    else:
        raise ConfigError(f"{where}：缺少 start_urls（字符串或列表，至少一个 http(s) 地址）")

    source = str(raw.get("source") or "html").strip().lower()
    if source not in ("html", "json"):
        raise ConfigError(f"{where}.source：需要 html 或 json，当前是 {source!r}")

    if source == "json":
        list_rule = ListRule.parse_json(raw.get("list"), f"{where}.list")
        if raw.get("next") is not None:
            raise ConfigError(f"{where}.next：JSON 源暂不支持翻页")
        if raw.get("detail") is not None:
            raise ConfigError(f"{where}.detail：JSON 源暂不支持详情页")
    else:
        list_rule = ListRule.parse(raw.get("list"), f"{where}.list")

    next_rule = None
    if raw.get("next") is not None:
        next_rule = NextRule.parse(raw["next"], f"{where}.next")

    detail = None
    if raw.get("detail") is not None:
        detail = DetailRule.parse(raw["detail"], f"{where}.detail")
        if detail.url_from not in list_rule.fields:
            raise ConfigError(
                f"{where}.detail.url_from={detail.url_from!r} 不在 list.fields 里；"
                f"请先在列表字段中把详情页链接取出来，可选：{list(list_rule.fields)}"
            )

    # 站点级参数覆盖 defaults；headers 特殊处理：默认头 → defaults 头 → 站点头
    merged = dict(defaults)
    merged.update({name: raw[name] for name in DEFAULT_SETTINGS if name in raw})

    headers = dict(DEFAULT_HEADERS)
    headers.update(defaults.get("headers") or {})
    headers.update(raw.get("headers") or {})
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in headers.items()):
        raise ConfigError(f"{where}.headers：键和值都必须是字符串")

    user_agents_raw = merged.get("user_agents") or []
    if not isinstance(user_agents_raw, list) or not all(isinstance(u, str) for u in user_agents_raw):
        raise ConfigError(f"{where}.user_agents：应为字符串列表")

    user_agent = merged.get("user_agent")
    if user_agent is not None and not isinstance(user_agent, str):
        raise ConfigError(f"{where}.user_agent：需要字符串")

    encoding = merged.get("encoding")
    if encoding is not None and not isinstance(encoding, str):
        raise ConfigError(f"{where}.encoding：需要字符串，如 gbk")

    wait_selector = merged.get("wait_selector")
    if wait_selector is not None and not isinstance(wait_selector, str):
        raise ConfigError(f"{where}.wait_selector：需要字符串")

    wait_until = merged.get("wait_until", "domcontentloaded")
    if not isinstance(wait_until, str) or wait_until not in {
        "commit", "domcontentloaded", "load", "networkidle"
    }:
        raise ConfigError(
            f"{where}.wait_until：需要 commit / domcontentloaded / load / networkidle"
        )

    storage_state = merged.get("storage_state")
    if storage_state is not None:
        if not isinstance(storage_state, str) or not storage_state.strip():
            raise ConfigError(f"{where}.storage_state：需要非空路径字符串")
        storage_state = storage_state.strip()

    unique_by = raw.get("unique_by") or []
    if not isinstance(unique_by, list) or not all(isinstance(name, str) for name in unique_by):
        raise ConfigError(f"{where}.unique_by：应为字段名字符串列表")

    aliases_raw = raw.get("aliases") or []
    if not isinstance(aliases_raw, list) or not all(isinstance(a, str) for a in aliases_raw):
        raise ConfigError(f"{where}.aliases：应为字符串列表，如 [\"b站\", \"bilibili\"]")
    aliases = [name.strip() for name in aliases_raw if name.strip()]

    variables_raw = raw.get("variables") or {}
    if not isinstance(variables_raw, dict):
        raise ConfigError(f"{where}.variables：应为映射，如 {{oid: \"123\"}}")
    variables: Dict[str, str] = {}
    for name, value in variables_raw.items():
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ConfigError(
                f"{where}.variables：变量名 {name!r} 不合法，只能字母 / 数字 / 下划线"
            )
        if name in _RESERVED_VARS:
            raise ConfigError(
                f"{where}.variables：{name!r} 是保留占位符，请换一个变量名"
            )
        variables[name] = str(value)

    cursor = None
    if raw.get("cursor") is not None:
        if source != "json":
            raise ConfigError(f"{where}.cursor：只支持 JSON 接口源（source: json）")
        cursor = CursorRule.parse(raw["cursor"], f"{where}.cursor")

    request = None
    if raw.get("request") is not None:
        request = RequestRule.parse(raw["request"], f"{where}.request")
        if request.is_post and _as_bool(merged.get("render"), f"{where}.render"):
            raise ConfigError(
                f"{where}：POST 请求不支持 render: true（浏览器只用于 GET 渲染）"
            )

    login_rule = None
    if raw.get("login") is not None:
        login_rule = LoginRule.parse(raw["login"], f"{where}.login")

    try:
        actions = parse_actions(raw.get("actions"), f"{where}.actions")
        detail_actions = parse_actions(
            raw.get("detail_actions"), f"{where}.detail_actions"
        )
    except ActionError as exc:
        raise ConfigError(str(exc)) from exc

    if actions or detail_actions:
        if source == "json":
            raise ConfigError(
                f"{where}：JSON 接口源没有页面可点，不能配置 actions / detail_actions"
            )
        if not _as_bool(merged.get("render"), f"{where}.render"):
            raise ConfigError(
                f"{where}：配置了页面动作（actions / detail_actions），"
                f"需要同时打开 render: true"
            )
        if detail_actions and detail is None:
            raise ConfigError(
                f"{where}.detail_actions：还没有配置 detail，详情页动作不会生效"
            )

    header_preset = str(merged.get("header_preset", "none") or "none").strip().lower()
    if header_preset not in HEADER_PRESETS:
        raise ConfigError(
            f"{where}.header_preset：需要 {' / '.join(HEADER_PRESET_NAMES)}，"
            f"当前是 {header_preset!r}"
        )

    download_rule = None
    if raw.get("download") is not None:
        download_rule = DownloadRule.parse(raw["download"], f"{where}.download")
        known_fields = set(list_rule.fields) | set(detail.fields if detail else {})
        if download_rule.url_from not in known_fields:
            raise ConfigError(
                f"{where}.download.url_from={download_rule.url_from!r} 不在字段里；"
                f"可用：{sorted(known_fields)}"
            )

    sitemap_rule = None
    if raw.get("sitemap") is not None:
        sitemap_rule = SitemapRule.parse(raw["sitemap"], f"{where}.sitemap")
        if source == "json":
            raise ConfigError(f"{where}：sitemap 只适用于 HTML 源（source: json 不能配）")

    extract_rule = None
    if raw.get("extract") is not None:
        extract_rule = ExtractRule.parse(raw["extract"], f"{where}.extract")
        if source == "json":
            raise ConfigError(f"{where}：extract 只适用于 HTML 源（source: json 不能配）")

    llm_rule = None
    if raw.get("llm") is not None:
        llm_rule = _parse_llm(raw["llm"], f"{where}.llm")
    fixtures = _parse_fixtures_path(raw.get("fixtures"), f"{where}.fixtures")

    if cursor is not None:
        if any("{page}" in url for url in start_urls) or (
            request is not None and request.has_placeholder("page")
        ):
            raise ConfigError(f"{where}：cursor 与 {{page}} 不能同时使用，二选一")
        if not any("{cursor}" in url for url in start_urls) and not (
            request is not None and request.has_placeholder("cursor")
        ):
            raise ConfigError(
                f"{where}：配置了 cursor，但网址和请求体里都没有 {{cursor}} 占位符"
            )

    # 占位符拼错时尽早报错，而不是把 {oid} 原样发给服务器
    known_placeholders = {"keyword", "page"} | set(variables)
    if cursor is not None:
        known_placeholders.add("cursor")
    for url in start_urls:
        for name in _PLACEHOLDER_RE.findall(url):
            if name not in known_placeholders:
                hint = "（{cursor} 需要先配置 cursor 规则）" if name == "cursor" else ""
                raise ConfigError(
                    f"{where}.start_urls：占位符 {{{name}}} 没有定义{hint}；"
                    f"可用：{sorted(known_placeholders)}（自定义值写在 variables 里）"
                )
    for name in request.placeholders() if request is not None else ():
        if name not in known_placeholders:
            hint = "（{cursor} 需要先配置 cursor 规则）" if name == "cursor" else ""
            raise ConfigError(
                f"{where}.request：占位符 {{{name}}} 没有定义{hint}；"
                f"可用：{sorted(known_placeholders)}（自定义值写在 variables 里）"
            )

    site = SiteConfig(
        key=key,
        name=str(raw.get("name") or key),
        start_urls=start_urls,
        list_rule=list_rule,
        source=source,
        output=str(raw.get("output") or f"data/{key}"),
        next_rule=next_rule,
        detail=detail,
        unique_by=unique_by,
        max_pages=_as_int(merged.get("max_pages"), f"{where}.max_pages", minimum=1),
        delay=_as_float(merged.get("delay"), f"{where}.delay"),
        jitter=_as_float(merged.get("jitter"), f"{where}.jitter"),
        timeout=_as_float(merged.get("timeout"), f"{where}.timeout", minimum=1.0),
        retries=_as_int(merged.get("retries", 2), f"{where}.retries"),
        respect_robots=_as_bool(merged.get("respect_robots"), f"{where}.respect_robots"),
        render=_as_bool(merged.get("render"), f"{where}.render"),
        render_wait=_as_int(merged.get("render_wait", 0), f"{where}.render_wait"),
        wait_selector=wait_selector,
        wait_until=wait_until,
        storage_state=storage_state,
        encoding=encoding,
        headers=headers,
        user_agent=user_agent,
        user_agents=user_agents_raw,
        aliases=aliases,
        variables=variables,
        cursor=cursor,
        request=request,
        login=login_rule,
        actions=actions,
        detail_actions=detail_actions,
        include_frames=_as_bool(merged.get("include_frames", False), f"{where}.include_frames"),
        include_shadow=_as_bool(merged.get("include_shadow", False), f"{where}.include_shadow"),
        max_consecutive_errors=_as_int(
            merged.get("max_consecutive_errors", 8),
            f"{where}.max_consecutive_errors",
            minimum=1,
        ),
        header_preset=header_preset,
        strict_delay=_as_bool(merged.get("strict_delay", False), f"{where}.strict_delay"),
        download=download_rule,
        sitemap=sitemap_rule,
        extract=extract_rule,
        llm=llm_rule,
        fixtures=fixtures,
    )

    # unique_by 引用不存在的字段，通常是拼写错误，直接拦下来
    known = set(site.field_names)
    missing = [name for name in unique_by if name not in known]
    if missing:
        raise ConfigError(
            f"{where}.unique_by：字段 {missing} 不存在，可用字段：{sorted(known)}"
        )

    # LLM 字段是在抓取过程中才填的；放进 unique_by 会让去重永远拿到空值
    llm_conflict = [name for name in unique_by if name in set(site.llm_output_fields)]
    if llm_conflict:
        raise ConfigError(
            f"{where}.unique_by：LLM 输出字段 {llm_conflict} 不能用于去重；"
            f"请改用列表 / 详情页里本来就有的字段"
        )

    # max_pages > 1 但既没 next、也没 {page} / cursor，永远翻不了页
    if (
        site.max_pages > 1
        and site.next_rule is None
        and not site.paged_by_template
        and not site.paged_by_cursor
    ):
        if site.source == "json":
            raise ConfigError(
                f"{where}：JSON 接口源要翻页，请在 start_urls 里使用 {{page}} "
                f"占位符，或配置 cursor 游标规则"
            )
        raise ConfigError(
            f"{where}：max_pages={site.max_pages} 但未配置 next，无法翻页；"
            f"请补充 next 规则，或把 max_pages 设为 1"
        )

    return site


def _parse_fixtures_path(raw: Any, where: str) -> str:
    """``fixtures`` 是本地样本目录，不是网址。空字符串表示不启用。"""
    if raw in (None, ""):
        return ""
    if not isinstance(raw, str):
        raise ConfigError(f"{where}：需要本地目录路径")
    text = raw.strip()
    if not text:
        return ""
    if text.startswith(("http://", "https://", "file:")):
        raise ConfigError(f"{where}：要填样本目录，不是网址")
    parts = [
        part
        for part in text.replace("\\", "/").split("/")
        if part not in ("", ".")
    ]
    if any(part == ".." or "\x00" in part for part in parts):
        raise ConfigError(f"{where}：路径不能包含 ..")
    return text


def _bind_fixtures(spec: str, config_path: Path) -> str:
    """把相对样本目录绑到配置所在的项目目录上。空配置保持空字符串。"""
    if not spec:
        return ""
    from .site_pack import resolve_fixtures_spec

    return resolve_fixtures_spec(spec, config_path)


def load_config(path: str | Path) -> AppConfig:
    """读取并校验 YAML 配置。任何问题都抛 ConfigError，信息里带 YAML 路径。"""
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f"配置文件不存在：{path}")

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML 解析失败：{exc}") from exc

    if not isinstance(data, dict):
        raise ConfigError("配置文件顶层必须是映射（包含 defaults 和 sites）")

    unknown = set(data) - {"defaults", "sites"}
    if unknown:
        raise ConfigError(f"配置文件顶层不支持的键 {sorted(unknown)}，只允许 defaults 和 sites")

    defaults_raw = data.get("defaults") or {}
    if not isinstance(defaults_raw, dict):
        raise ConfigError("defaults：应为映射")

    unknown_defaults = set(defaults_raw) - set(DEFAULT_SETTINGS)
    if unknown_defaults:
        raise ConfigError(
            f"defaults：不支持的配置项 {sorted(unknown_defaults)}，"
            f"可用：{sorted(DEFAULT_SETTINGS)}"
        )

    settings = dict(DEFAULT_SETTINGS)
    settings.update(defaults_raw)

    sites_raw = data.get("sites")
    if not isinstance(sites_raw, dict) or not sites_raw:
        raise ConfigError("缺少 sites（至少配置一个站点）")

    sites = {}
    for key, value in sites_raw.items():
        site = _parse_site(str(key), value, settings)
        site.fixtures = _bind_fixtures(site.fixtures, path)
        sites[str(key)] = site
    return AppConfig(path=path, defaults=settings, sites=sites)
