"""账号保底：按主账号 → 备用账号 → 匿名 的顺序准备登录态。

每一轮抓取开始前调用这里：

1. 先看账号的登录态文件是否存在、是否快过期；
2. 快过期 / 不存在时，如果账号有密码且站点配置了 ``login``，尝试自动登录；
3. 自动登录遇到验证码 / 2FA 就跳过这个账号（不绕过），继续下一个；
4. 全部账号都不可用时返回空列表，由调用方决定匿名抓取还是报错。

中途不换号：一轮抓取里换账号会让「分页 + 去重」的语义变复杂；账号失效时
下一轮自然会走到备用账号，日志里也会标出本轮用的是谁。
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence

from .account_login import AccountLoginError, LoginNeedsHuman, auto_login
from .accounts import (
    account_state_paths,
    legacy_state_path,
    list_accounts,
    load_account,
    ordered_accounts,
    state_path,
)
from .config import SiteConfig
from .login import state_summary

# 登录态剩余有效期低于这个值就提前续期，避免抓一半过期
EXPIRY_MARGIN = 120.0


@dataclass
class AccountAttempt:
    name: str
    state: str = ""
    auto_logged: bool = False
    error: str = ""
    skipped: bool = False


def resolve_account_names(
    base_dir: Path,
    site_key: str,
    requested: Optional[Sequence[str]] = None,
    *,
    include_legacy: bool = True,
) -> List[str]:
    """命令行 / 任务指定的账号优先；否则主账号 + 索引顺序。"""
    names = [str(item).strip() for item in (requested or []) if str(item).strip()]
    if names:
        return list(dict.fromkeys(names))
    names = ordered_accounts(base_dir, site_key)
    if names:
        return names
    if include_legacy and legacy_state_path(base_dir, site_key):
        return ["默认"]
    return []


def prepare_account_states(
    base_dir: Path,
    site: SiteConfig,
    *,
    requested: Optional[Sequence[str]] = None,
    auto_login_enabled: bool = True,
    logger: Optional[logging.Logger] = None,
    timeout: float = 60.0,
) -> tuple[List[str], List[AccountAttempt]]:
    """返回 (可用登录态路径, 每个账号的尝试记录)。"""
    log = logger or logging.getLogger(__name__)
    names = resolve_account_names(base_dir, site.key, requested)
    states: List[str] = []
    attempts: List[AccountAttempt] = []
    if not names:
        return states, attempts

    for name in names:
        attempt = AccountAttempt(name=name)
        if name == "默认":
            legacy = legacy_state_path(base_dir, site.key)
            if legacy:
                attempt.state = legacy
                states.append(legacy)
                log.info("账号保底：使用旧版默认登录态 %s", Path(legacy).name)
            else:
                attempt.error = "默认登录态不存在"
                attempt.skipped = True
            attempts.append(attempt)
            continue

        try:
            account = load_account(base_dir, site.key, name)
        except ValueError as exc:
            attempt.error = str(exc)
            attempt.skipped = True
            attempts.append(attempt)
            log.warning("账号 %s 读取失败：%s", name, exc)
            continue

        state_file = state_path(base_dir, site.key, name)
        summary = state_summary(state_file)
        expires_in = summary.get("expires_in")
        usable = (
            state_file.is_file()
            and not summary.get("error")
            and (not isinstance(expires_in, (int, float)) or expires_in > EXPIRY_MARGIN)
        )
        if usable:
            attempt.state = str(state_file)
            states.append(str(state_file))
            attempts.append(attempt)
            continue

        username = str((account or {}).get("username") or "")
        password = str((account or {}).get("password") or "")
        if auto_login_enabled and username and password and site.login is not None:
            try:
                log.info("账号 %s 登录态不可用，尝试自动登录…", name)
                result = auto_login(
                    site,
                    username=username,
                    password=password,
                    state_file=state_file,
                    logger=log,
                    timeout=timeout,
                )
                attempt.state = str(result["path"])
                attempt.auto_logged = True
                states.append(str(result["path"]))
            except LoginNeedsHuman as exc:
                attempt.error = f"需要人工验证：{exc}"
                attempt.skipped = True
                log.warning("账号 %s 需要人工验证，跳过", name)
            except (AccountLoginError, OSError) as exc:
                attempt.error = str(exc)
                attempt.skipped = True
                log.warning("账号 %s 自动登录失败：%s", name, exc)
        else:
            attempt.error = summary.get("error") or "登录态不存在或已过期"
            attempt.skipped = True
            log.warning("账号 %s 不可用：%s", name, attempt.error)
        attempts.append(attempt)

    return states, attempts


def account_rows(base_dir: Path, site_key: str) -> List[dict]:
    """给界面用的账号摘要；不含密码。"""
    rows = []
    for info in list_accounts(base_dir, site_key):
        rows.append(
            {
                "name": info.name,
                "username": info.username,
                "has_password": info.has_password,
                "primary": info.primary,
                "cookies": info.cookies,
                "state": "可用" if info.state_exists and not info.state.get("error") else "未登录",
                "error": info.state.get("error") or info.last_error,
                "expires_in": info.expires_in,
            }
        )
    return rows


def can_auto_login(site: SiteConfig) -> bool:
    return site.login is not None


def account_state_exists(base_dir: Path, site_key: str, name: str) -> bool:
    return state_path(base_dir, site_key, name).is_file()


def account_names(base_dir: Path, site_key: str) -> List[str]:
    return ordered_accounts(base_dir, site_key)


def states_for_names(base_dir: Path, site_key: str, names: Iterable[str]) -> List[str]:
    """只取已存在的登录态（不触发登录），用于补跑 / 检查。"""
    return account_state_paths(base_dir, site_key, names)


def now_text() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")
