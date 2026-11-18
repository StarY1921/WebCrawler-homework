"""B 站公开接口的匿名访问支持：自动获取 buvid Cookie、识别风控返回。

只做三件不涉及登录态的事：

1. **匿名 Cookie**：调 `/x/frontend/finger/spi` 拿 `buvid3` / `buvid4`，
   写进请求的 Cookie 头。没有它，评论等接口会返回 `code=-352`。
   以前是把某一次的 Cookie 硬编码在 `sites.yaml` 里，过期后整站抓不到；
   现在每次运行自动获取，用户自己的 Cookie 仍然优先保留。
2. **风控识别**：B 站被限流时可能返回 HTTP 412，也可能 HTTP 200 但 body 里
   是 `code=-352/-412/-403/-799`，甚至只给一个 `v_voucher` 校验占位。
   这里把这些情况统一识别出来，交给 Fetcher 决定刷新 Cookie 重试还是直接报错。
3. **可执行的提示**：错误信息里写清「该调大 delay」「该换不需要签名的接口」，
   避免用户只看到 `-352` 不知道为什么。

不做的事：不登录、不绕验证码、不生成 WBI 签名。需要签名的接口直接提示改用
公开的无签名接口（例如搜索用 `/x/web-interface/search/type`）。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Callable, Dict, Optional
from urllib.parse import urlparse

logger = logging.getLogger("crawler")

SPI_URL = "https://api.bilibili.com/x/frontend/finger/spi"

# B 站表示「风控 / 权限」的业务码；HTTP 状态码 412 也按风控处理
RISK_CODES = frozenset({-352, -412, -403, -799})
RISK_STATUS = 412
VOUCHER_KEY = "v_voucher"

# 需要 Cookie 才有数据的接口；识别到这些接口的返回里有 v_voucher 就说明缺签名
_NO_VOUCHER_DATA_KEYS = ("result", "list", "replies", "cursor", "archives")


def is_bilibili_url(url: str) -> bool:
    """是否 B 站域名（含 api / www / 子域）。"""
    host = (urlparse(str(url or "")).hostname or "").lower()
    return host == "bilibili.com" or host.endswith(".bilibili.com")


@dataclass(frozen=True)
class RiskInfo:
    """一次风控响应的描述；retryable 表示刷新 Cookie / 等待后重试有意义。"""

    code: Optional[int]
    message: str
    hint: str
    retryable: bool = True


def _hint_for(code: Optional[int]) -> str:
    if code == -352:
        return "缺少或失效的 buvid Cookie；已尝试自动获取，仍失败请稍后再试"
    if code in (-412, -403, -799):
        return "请求过快触发风控；请调大 delay、减少页数，稍后再试"
    if code is None:
        return "接口要求 WBI 签名；请改用 /x/web-interface/search/type 这类无需签名的公开接口"
    return "请调大 delay、减少页数，稍后再试"


def detect_risk(status: int, body: str) -> Optional[RiskInfo]:
    """识别 B 站风控响应；普通响应返回 None。"""
    if status == RISK_STATUS:
        return RiskInfo(
            code=RISK_STATUS,
            message="HTTP 412 风控拦截",
            hint=_hint_for(-412),
        )
    if status != 200 or not body:
        return None

    text = body.lstrip()
    if not text.startswith("{"):
        return None
    try:
        payload = json.loads(text)
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None

    code = payload.get("code")
    if isinstance(code, int) and code in RISK_CODES:
        message = str(payload.get("message") or payload.get("msg") or "").strip()
        detail = f"接口返回风控 code={code}"
        if message:
            detail += f"（{message}）"
        return RiskInfo(code=code, message=detail, hint=_hint_for(code))

    data = payload.get("data")
    if isinstance(data, dict) and VOUCHER_KEY in data:
        # 只给 v_voucher、没有任何业务数据：典型的「需要签名」占位
        if not any(key in data for key in _NO_VOUCHER_DATA_KEYS):
            return RiskInfo(
                code=None,
                message="接口只返回 v_voucher 校验，未返回数据",
                hint=_hint_for(None),
                retryable=False,
            )
    return None


def fetch_anonymous_cookies(
    get: Callable[..., object], timeout: float = 10.0
) -> Dict[str, str]:
    """调 finger/spi 拿匿名 buvid；失败返回空字典，不影响正常抓取。"""
    try:
        resp = get(SPI_URL, timeout=timeout)
        payload = resp.json()  # type: ignore[attr-defined]
    except Exception as exc:  # noqa: BLE001 - 拿不到 Cookie 时降级为普通请求
        logger.warning("B站匿名 Cookie 获取失败：%s", exc)
        return {}

    if not isinstance(payload, dict) or payload.get("code") not in (0, None):
        logger.warning(
            "B站匿名 Cookie 接口返回异常：code=%s message=%s",
            payload.get("code") if isinstance(payload, dict) else "?",
            payload.get("message") if isinstance(payload, dict) else "",
        )
        return {}

    data = payload.get("data") or {}
    cookies: Dict[str, str] = {}
    if isinstance(data, dict):
        if data.get("b_3"):
            cookies["buvid3"] = str(data["b_3"])
        if data.get("b_4"):
            cookies["buvid4"] = str(data["b_4"])
    return cookies


def has_cookie(header: str, name: str) -> bool:
    """Cookie 头里是否已有某个同名项（用于跳过重复的 buvid 获取）。"""
    target = str(name).strip().lower() + "="
    return any(
        part.strip().lower().startswith(target)
        for part in str(header or "").split(";")
    )


def merge_cookie_header(header: str, cookies: Dict[str, str]) -> str:
    """把 Cookie 头补齐：已有同名项保持不变，缺的追加到末尾。"""
    parts = [item.strip() for item in str(header or "").split(";") if item.strip()]
    names = {item.split("=", 1)[0].strip().lower() for item in parts}
    for name, value in cookies.items():
        if name.lower() not in names:
            parts.append(f"{name}={value}")
    return "; ".join(parts)


def replace_cookie_values(header: str, cookies: Dict[str, str]) -> str:
    """用新值覆盖同名 Cookie（刷新 buvid 时用），其余项原样保留。"""
    parts = [item.strip() for item in str(header or "").split(";") if item.strip()]
    replaced: list[str] = []
    for item in parts:
        name = item.split("=", 1)[0].strip()
        if name in cookies:
            replaced.append(f"{name}={cookies[name]}")
        else:
            replaced.append(item)
    known = {item.split("=", 1)[0].strip() for item in parts}
    for name, value in cookies.items():
        if name not in known:
            replaced.append(f"{name}={value}")
    return "; ".join(replaced)


class SessionBootstrap:
    """按进程缓存匿名 Cookie，避免同一轮抓取里反复请求 finger/spi。"""

    def __init__(self, get: Callable[..., object], timeout: float = 10.0) -> None:
        self._get = get
        self._timeout = timeout
        self._cookies: Optional[Dict[str, str]] = None

    @property
    def cookies(self) -> Dict[str, str]:
        if self._cookies is None:
            self._cookies = fetch_anonymous_cookies(self._get, self._timeout)
        return dict(self._cookies)

    def refresh(self) -> Dict[str, str]:
        self._cookies = fetch_anonymous_cookies(self._get, self._timeout)
        return dict(self._cookies)
