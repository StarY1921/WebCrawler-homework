"""登录态：把浏览器里手动登录后的 Cookie 保存下来，抓取时复用。

验证码不绕过：打开真实浏览器窗口，由人完成登录 / 验证码，再把会话 Cookie
导出成 Playwright 的 storage_state JSON。之后：

* 普通 HTTP 抓取：读出 Cookie 拼成 Cookie 头；
* render: true：把 storage_state 交给 CDP，连 localStorage 一起恢复。

这样“登录一次、后续复用”，过期后重新登录即可。
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlparse

from .cdp import CDPBrowser, BrowserError
from .config import SiteConfig
from .secret_store import protect, unprotect


def login_state_path(base_dir: Path, site_key: str) -> Path:
    """默认登录态路径：<程序目录>/data/<站点>.storage.json。"""
    return Path(base_dir) / "data" / f"{site_key}.storage.json"


def state_base_dir(config_path: Path) -> Path:
    """从配置文件位置推断程序目录：config/sites.yaml → 上一级。

    这样命令行、计划任务和界面都落在同一个 data/ 目录，不会因为 cwd
    不同而找不到登录态。
    """
    config_path = Path(config_path).expanduser()
    parent = config_path.parent
    return parent.parent if parent.name.lower() == "config" else parent


def _read_state(path: Path) -> Dict[str, Any]:
    """读登录态：兼容旧明文，也支持 DPAPI 加密后的 envelope。"""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"读取登录态失败：{path}（{exc}）") from exc
    if not isinstance(raw, dict):
        raise ValueError(f"登录态格式不对（应为 JSON 对象）：{path}")

    encrypted = raw.get("encrypted")
    if isinstance(encrypted, str) and encrypted:
        payload = unprotect(encrypted)
        if not payload:
            raise ValueError(
                f"登录态无法解密：{path}（可能换了 Windows 用户或机器）；请重新 login"
            )
        try:
            data = json.loads(payload)
        except ValueError as exc:
            raise ValueError(f"登录态解密后格式不对：{path}（{exc}）") from exc
        if not isinstance(data, dict):
            raise ValueError(f"登录态格式不对：{path}")
        return data
    return raw


def read_state_data(path: Path) -> Dict[str, Any]:
    """公开的登录态读取入口；返回 cookies / origins 结构。"""
    return _read_state(Path(path).expanduser())


def state_cookies(path: Path) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """读出全部 Cookie 与 origins，供看板 / CLI 明细使用。"""
    data = _read_state(Path(path).expanduser())
    cookies = [
        dict(item)
        for item in data.get("cookies") or []
        if isinstance(item, dict) and item.get("name")
    ]
    origins = [
        dict(item) for item in data.get("origins") or [] if isinstance(item, dict)
    ]
    cookies.sort(
        key=lambda item: (
            str(item.get("domain", "")),
            str(item.get("name", "")),
        )
    )
    return cookies, origins


def state_summary(path: Path) -> Dict[str, Any]:
    """登录态看板用的摘要：Cookie 数、最早过期时间、是否加密。"""
    path = Path(path).expanduser()
    summary: Dict[str, Any] = {
        "exists": path.is_file(),
        "encrypted": False,
        "cookies": 0,
        "expires_at": None,
        "error": "",
    }
    if not path.is_file():
        return summary
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        summary["encrypted"] = isinstance(raw, dict) and bool(raw.get("encrypted"))
    except (OSError, ValueError):
        pass
    try:
        data = _read_state(path)
    except ValueError as exc:
        summary["error"] = str(exc)
        return summary

    now = time.time()
    expiries: List[float] = []
    for cookie in data.get("cookies") or []:
        if not isinstance(cookie, dict) or not cookie.get("name"):
            continue
        summary["cookies"] += 1
        expires = cookie.get("expires")
        try:
            value = float(expires) if expires not in (None, "", -1, 0) else 0.0
        except (TypeError, ValueError):
            value = 0.0
        if value > 0:
            expiries.append(value)
    if expiries:
        summary["expires_at"] = min(expiries)
        summary["expires_in"] = max(0.0, min(expiries) - now)
    return summary


def _domain_matches(domain: str, host: str) -> bool:
    domain = str(domain or "").lstrip(".").lower()
    host = str(host or "").lower()
    if not domain or not host:
        return False
    return host == domain or host.endswith("." + domain)


def cookie_dict_from_data(
    data: Dict[str, Any], host: str = ""
) -> Dict[str, str]:
    """从已解密的登录态数据里取未过期 Cookie。"""
    now = time.time()
    result: Dict[str, str] = {}
    for cookie in data.get("cookies") or []:
        if not isinstance(cookie, dict) or not cookie.get("name"):
            continue
        if host and not _domain_matches(str(cookie.get("domain", "")), host):
            continue
        expires = cookie.get("expires")
        try:
            expires_at = float(expires) if expires not in (None, "", -1, 0) else 0.0
        except (TypeError, ValueError):
            expires_at = 0.0
        if expires_at and expires_at < now:
            continue
        result[str(cookie["name"])] = str(cookie.get("value", ""))
    return result


def cookie_dict_from_state(path: Path, host: str = "") -> Dict[str, str]:
    """从 storage_state 取未过期 Cookie 的 name → value；文件不存在返回空。"""
    path = Path(path).expanduser()
    if not path.is_file():
        return {}
    return cookie_dict_from_data(_read_state(path), host)


def cookie_header_from_state(path: Path, host: str = "") -> str:
    """从 storage_state 里取未过期 Cookie，拼成请求头。

    给了 host 时只保留当前站点及其父域名的 Cookie，避免把无关站点的
    Cookie 带给别的请求。
    """
    cookies = cookie_dict_from_state(path, host)
    return "; ".join(f"{name}={value}" for name, value in cookies.items())


def _restrict_permissions(path: Path) -> None:
    """Windows 上把登录态文件收成仅当前用户可读写（尽力而为）。"""
    if sys.platform != "win32":
        return
    user = os.environ.get("USERNAME", "").strip()
    if not user:
        return
    domain = os.environ.get("USERDOMAIN", "").strip()
    principal = f"{domain}\\{user}" if domain else user
    try:
        subprocess.run(
            [
                "icacls",
                str(path),
                "/inheritance:r",
                "/grant:r",
                f"{principal}:F",
            ],
            capture_output=True,
            timeout=10,
            creationflags=0x08000000,  # CREATE_NO_WINDOW
        )
    except (OSError, subprocess.SubprocessError):
        pass


def save_storage_state(
    path: Path,
    cookies: Iterable[Dict[str, Any]],
    origins: Optional[Iterable[Dict[str, Any]]] = None,
) -> int:
    """把浏览器 Cookie 加密后写成 storage_state（DPAPI，当前用户可解）。"""
    cleaned: List[Dict[str, Any]] = []
    for cookie in cookies or []:
        if not isinstance(cookie, dict) or not cookie.get("name"):
            continue
        item: Dict[str, Any] = {
            "name": str(cookie["name"]),
            "value": str(cookie.get("value", "")),
            "domain": str(cookie.get("domain", "")),
            "path": str(cookie.get("path") or "/"),
        }
        expires = cookie.get("expires")
        if isinstance(expires, (int, float)) and expires > 0:
            item["expires"] = float(expires)
        else:
            item["expires"] = -1
        if cookie.get("httpOnly"):
            item["httpOnly"] = True
        if cookie.get("secure"):
            item["secure"] = True
        same_site = str(cookie.get("sameSite") or "")
        if same_site in ("Strict", "Lax", "None"):
            item["sameSite"] = same_site
        cleaned.append(item)

    payload = json.dumps(
        {"cookies": cleaned, "origins": list(origins or [])},
        ensure_ascii=False,
    )
    envelope = {
        "version": 1,
        "saved_at": int(time.time()),
        "encrypted": protect(payload),
    }
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(envelope, ensure_ascii=False, indent=2), encoding="utf-8")
    _restrict_permissions(path)
    return len(cleaned)


def origin_state(url: str, local_storage: Optional[Dict[str, str]]) -> List[Dict[str, Any]]:
    """把当前页面的 localStorage 包成 storage_state 的 origins 段。"""
    parsed = urlparse(str(url or ""))
    if not parsed.scheme or not parsed.netloc:
        return []
    items = [
        {"name": str(name), "value": str(value)}
        for name, value in (local_storage or {}).items()
    ]
    if not items:
        return []
    return [{"origin": f"{parsed.scheme}://{parsed.netloc}", "localStorage": items}]


def login_site(
    site: SiteConfig,
    path: Path,
    *,
    url: str = "",
    wait_for_user,
    timeout: float = 600.0,
    logger: Optional[logging.Logger] = None,
) -> Dict[str, Any]:
    """打开可见浏览器，等用户登录 / 过验证码后保存 storage_state。

    返回 {"path", "cookies", "origin"}；用户中途取消也会尽量保存已有 Cookie。
    """
    logger = logger or logging.getLogger(__name__)
    target = (url or site.start_urls[0]).replace("{page}", "1")
    for name, value in (site.variables or {}).items():
        target = target.replace("{" + name + "}", str(value))
    target = target.replace("{keyword}", "")

    browser = CDPBrowser(headless=False, timeout=30.0)
    cookies: List[Dict[str, Any]] = []
    local_storage: Dict[str, str] = {}
    final_url = target
    try:
        browser.start()
        browser.navigate(target, wait_until="domcontentloaded", timeout=30.0)
        wait_for_user()
        cookies = browser.cookies()
        final_url = browser.current_url() or target
        local_storage = browser.local_storage()
    except BrowserError as exc:
        logger.warning("登录窗口异常：%s", exc)
        raise
    finally:
        try:
            browser.close()
        except Exception:  # noqa: BLE001 - 关窗失败不影响已拿到的 Cookie
            pass

    origins = origin_state(final_url, local_storage)
    count = save_storage_state(path, cookies, origins)
    logger.info("登录态已保存：%s（%d 条 Cookie）", path, count)
    return {"path": str(path), "cookies": count, "origin": origins}
