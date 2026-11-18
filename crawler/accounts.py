"""多账号：每个站点一组账号，账号密码与 Cookie 分开加密保存。

设计边界
--------
* **只存登录所需的账号 / 密码 / 登录态**，不存支付、身份等其它信息；
* 账号文件整包 DPAPI 加密，文件名只保留账号别名，密码不出现在日志与命令行历史；
* 登录态复用现有的 ``<name>.storage.json`` 格式，仍由 ``login.save_storage_state``
  加密与收权限；账号文件只补 ``username / password / note`` 这些元数据；
* 自动登录只在没有验证码 / 2FA 时提交表单，检测到挑战就停止，交回人工登录。

目录：``data/accounts/<站点>/``

    index.json              主账号与排序（明文，不含密钥）
    <账号>.account.json     账号密码 / 备注（整包加密）
    <账号>.storage.json     登录态（复用 login 的加密格式）

旧版单账号 ``data/<站点>.storage.json`` 仍可用，视为"默认"账号。
"""

from __future__ import annotations

import csv
import io
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlparse

from .login import login_state_path, save_storage_state, state_summary
from .secret_store import protect, unprotect

INDEX_VERSION = 1
ACCOUNT_VERSION = 1
MAX_NAME_LEN = 40
_BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_STATE_SUFFIX = ".storage.json"


class AccountError(ValueError):
    """账号文件读写 / 导入失败。"""


def accounts_root(base_dir: Path, site_key: str) -> Path:
    return Path(base_dir) / "data" / "accounts" / str(site_key)


def sanitize_name(name: str) -> str:
    """账号别名会进文件名：去掉非法字符，保留中文与空格。"""
    text = _BAD_NAME.sub("_", str(name or "").strip())
    text = re.sub(r"\s+", " ", text).strip(" .")
    if not text:
        raise AccountError("账号名不能为空")
    if len(text) > MAX_NAME_LEN:
        text = text[:MAX_NAME_LEN].rstrip()
    return text


def account_path(base_dir: Path, site_key: str, name: str) -> Path:
    return accounts_root(base_dir, site_key) / f"{sanitize_name(name)}.account.json"


def state_path(base_dir: Path, site_key: str, name: str) -> Path:
    return accounts_root(base_dir, site_key) / f"{sanitize_name(name)}{_STATE_SUFFIX}"


def index_path(base_dir: Path, site_key: str) -> Path:
    return accounts_root(base_dir, site_key) / "index.json"


# ---------------------------------------------------------------------------
# 索引
# ---------------------------------------------------------------------------


def load_index(base_dir: Path, site_key: str) -> Dict[str, Any]:
    path = index_path(base_dir, site_key)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"version": INDEX_VERSION, "primary": "", "order": []}
    if not isinstance(raw, dict):
        return {"version": INDEX_VERSION, "primary": "", "order": []}
    order = [
        str(item)
        for item in raw.get("order") or []
        if isinstance(item, str) and item.strip()
    ]
    primary = str(raw.get("primary") or "").strip()
    return {
        "version": INDEX_VERSION,
        "primary": primary if primary in order else (order[0] if order else ""),
        "order": order,
    }


def save_index(
    base_dir: Path, site_key: str, *, primary: str = "", order: Optional[Iterable[str]] = None
) -> None:
    names = [sanitize_name(item) for item in (order or [])]
    names = list(dict.fromkeys(names))
    chosen = sanitize_name(primary) if primary else (names[0] if names else "")
    payload = {
        "version": INDEX_VERSION,
        "primary": chosen if chosen in names else (names[0] if names else ""),
        "order": names,
    }
    path = index_path(base_dir, site_key)
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, json.dumps(payload, ensure_ascii=False, indent=2))


def set_primary(base_dir: Path, site_key: str, name: str) -> None:
    index = load_index(base_dir, site_key)
    order = index["order"]
    clean = sanitize_name(name)
    if clean not in order:
        raise AccountError(f"账号不存在：{clean}")
    order.remove(clean)
    order.insert(0, clean)
    save_index(base_dir, site_key, primary=clean, order=order)


def ordered_accounts(base_dir: Path, site_key: str) -> List[str]:
    """主账号在前，其余按索引顺序；目录里有但索引没记的账号追加到末尾。"""
    index = load_index(base_dir, site_key)
    names = list(index["order"])
    for path in accounts_root(base_dir, site_key).glob("*.account.json"):
        name = path.name[: -len(".account.json")]
        if name not in names:
            names.append(name)
    return names


# ---------------------------------------------------------------------------
# 账号文件（整包加密）
# ---------------------------------------------------------------------------


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def save_account(
    base_dir: Path,
    site_key: str,
    name: str,
    *,
    username: str = "",
    password: str = "",
    note: str = "",
    last_login: str = "",
    last_error: str = "",
) -> Path:
    clean = sanitize_name(name)
    payload = {
        "version": ACCOUNT_VERSION,
        "site": str(site_key),
        "name": clean,
        "username": str(username or ""),
        "password": str(password or ""),
        "note": str(note or ""),
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "last_login": str(last_login or ""),
        "last_error": str(last_error or ""),
    }
    envelope = {
        "version": ACCOUNT_VERSION,
        "encrypted": protect(json.dumps(payload, ensure_ascii=False)),
    }
    path = account_path(base_dir, site_key, clean)
    _atomic_write(path, json.dumps(envelope, ensure_ascii=False, indent=2))
    _restrict(path)
    index = load_index(base_dir, site_key)
    if clean not in index["order"]:
        index["order"].append(clean)
    save_index(
        base_dir,
        site_key,
        primary=index["primary"] or clean,
        order=index["order"],
    )
    return path


def load_account(base_dir: Path, site_key: str, name: str) -> Optional[Dict[str, Any]]:
    path = account_path(base_dir, site_key, name)
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AccountError(f"账号文件读取失败：{path}（{exc}）") from exc
    encrypted = raw.get("encrypted") if isinstance(raw, dict) else None
    if not isinstance(encrypted, str) or not encrypted:
        raise AccountError(f"账号文件格式不对：{path}")
    payload = unprotect(encrypted)
    if not payload:
        raise AccountError(
            f"账号无法解密：{path}（可能换了 Windows 用户或机器）；请重新导入"
        )
    try:
        data = json.loads(payload)
    except ValueError as exc:
        raise AccountError(f"账号解密后格式不对：{path}（{exc}）") from exc
    if not isinstance(data, dict):
        raise AccountError(f"账号格式不对：{path}")
    return data


def delete_account(base_dir: Path, site_key: str, name: str) -> List[Path]:
    clean = sanitize_name(name)
    removed = []
    for path in (account_path(base_dir, site_key, clean), state_path(base_dir, site_key, clean)):
        if path.is_file():
            path.unlink()
            removed.append(path)
    index = load_index(base_dir, site_key)
    order = [item for item in index["order"] if item != clean]
    save_index(
        base_dir,
        site_key,
        primary="" if index["primary"] == clean else index["primary"],
        order=order,
    )
    return removed


@dataclass
class AccountInfo:
    name: str
    username: str = ""
    has_password: bool = False
    note: str = ""
    state: Dict[str, Any] = field(default_factory=dict)
    last_login: str = ""
    last_error: str = ""
    primary: bool = False

    @property
    def state_exists(self) -> bool:
        return bool(self.state.get("exists"))

    @property
    def cookies(self) -> int:
        return int(self.state.get("cookies") or 0)

    @property
    def expires_in(self) -> Optional[float]:
        value = self.state.get("expires_in")
        return float(value) if isinstance(value, (int, float)) else None


def list_accounts(
    base_dir: Path, site_key: str, *, include_legacy: bool = True
) -> List[AccountInfo]:
    index = load_index(base_dir, site_key)
    names = ordered_accounts(base_dir, site_key)
    result: List[AccountInfo] = []
    for name in names:
        try:
            data = load_account(base_dir, site_key, name) or {}
        except AccountError as exc:
            result.append(AccountInfo(name=name, last_error=str(exc)))
            continue
        state = state_summary(state_path(base_dir, site_key, name))
        result.append(
            AccountInfo(
                name=name,
                username=str(data.get("username") or ""),
                has_password=bool(data.get("password")),
                note=str(data.get("note") or ""),
                state=state,
                last_login=str(data.get("last_login") or ""),
                last_error=str(data.get("last_error") or ""),
                primary=name == index["primary"],
            )
        )
    if include_legacy and not result:
        legacy = login_state_path(base_dir, site_key)
        if legacy.is_file():
            result.append(
                AccountInfo(
                    name="默认",
                    state=state_summary(legacy),
                    primary=True,
                    note="旧版单账号登录态",
                )
            )
    return result


def account_state_paths(
    base_dir: Path, site_key: str, names: Iterable[str]
) -> List[str]:
    """按账号名列表返回存在的登录态文件；保留顺序、去掉重复。"""
    paths: List[str] = []
    for name in names:
        path = state_path(base_dir, site_key, name)
        if path.is_file() and str(path) not in paths:
            paths.append(str(path))
    return paths


def legacy_state_path(base_dir: Path, site_key: str) -> Optional[str]:
    path = login_state_path(base_dir, site_key)
    return str(path) if path.is_file() else None


# ---------------------------------------------------------------------------
# 导入
# ---------------------------------------------------------------------------


def parse_cookie_header(text: str) -> List[Dict[str, str]]:
    """把浏览器里的 "a=b; c=d" Cookie 头拆成 Cookie 列表（域名后补）。"""
    cookies: List[Dict[str, str]] = []
    for part in re.split(r";\s*", str(text or "").strip()):
        if not part or "=" not in part:
            continue
        name, value = part.split("=", 1)
        name = name.strip()
        if not name:
            continue
        cookies.append({"name": name, "value": value.strip(), "path": "/"})
    return cookies


def cookies_for_host(cookies: List[Dict[str, str]], url: str) -> List[Dict[str, Any]]:
    """给 Cookie 补 domain / secure，便于 storage_state 按域名过滤。"""
    parsed = urlparse(str(url or ""))
    host = parsed.hostname or ""
    secure = parsed.scheme == "https"
    output: List[Dict[str, Any]] = []
    for cookie in cookies:
        item = dict(cookie)
        item.setdefault("domain", host)
        item["path"] = str(item.get("path") or "/")
        item["expires"] = item.get("expires", -1)
        if secure:
            item["secure"] = True
        output.append(item)
    return output


def parse_netscape_cookies(text: str) -> List[Dict[str, Any]]:
    """解析浏览器扩展导出的 cookies.txt（制表符分隔）。"""
    cookies: List[Dict[str, Any]] = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 7:
            continue
        domain, _flag, path, secure, expires, name, value = parts[:7]
        try:
            expiry = float(expires)
        except ValueError:
            expiry = -1
        cookies.append(
            {
                "name": name,
                "value": value,
                "domain": domain,
                "path": path or "/",
                "expires": expiry,
                "secure": secure.upper() == "TRUE",
            }
        )
    return cookies


def parse_storage_state(text: str) -> Optional[Dict[str, Any]]:
    """识别 Playwright storage_state JSON；不是则返回 None。"""
    try:
        data = json.loads(str(text or ""))
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    cookies = data.get("cookies")
    if not isinstance(cookies, list):
        return None
    return {
        "cookies": [item for item in cookies if isinstance(item, dict)],
        "origins": [item for item in data.get("origins") or [] if isinstance(item, dict)],
    }


def read_import_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise AccountError(f"读取导入文件失败：{path}（{exc}）") from exc


@dataclass
class ImportedAccount:
    name: str
    username: str = ""
    password: str = ""
    note: str = ""
    cookie_text: str = ""
    state_text: str = ""


def parse_accounts_file(text: str) -> List[ImportedAccount]:
    """批量导入：JSON 数组或 CSV（表头 name,username,password,cookie,note）。"""
    raw = str(text or "").strip()
    if not raw:
        return []
    if raw.startswith(("[", "{")):
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise AccountError(f"账号 JSON 解析失败：{exc}") from exc
        rows = data if isinstance(data, list) else [data]
        result = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            result.append(
                ImportedAccount(
                    name=str(row.get("name") or row.get("account") or ""),
                    username=str(row.get("username") or row.get("user") or ""),
                    password=str(row.get("password") or row.get("pass") or ""),
                    note=str(row.get("note") or ""),
                    cookie_text=str(row.get("cookie") or ""),
                    state_text=str(row.get("state") or ""),
                )
            )
        return [item for item in result if item.name]

    reader = csv.DictReader(io.StringIO(raw))
    if not reader.fieldnames:
        return []
    result = []
    for row in reader:
        name = (row.get("name") or row.get("账号") or "").strip()
        if not name:
            continue
        result.append(
            ImportedAccount(
                name=name,
                username=(row.get("username") or row.get("用户名") or "").strip(),
                password=row.get("password") or row.get("密码") or "",
                note=(row.get("note") or row.get("备注") or "").strip(),
                cookie_text=(row.get("cookie") or row.get("Cookie") or "").strip(),
                state_text=(row.get("state") or "").strip(),
            )
        )
    return result


def import_account(
    base_dir: Path,
    site_key: str,
    name: str,
    *,
    username: str = "",
    password: str = "",
    note: str = "",
    url: str = "",
    cookie_text: str = "",
    state_text: str = "",
    make_primary: bool = False,
) -> Dict[str, Any]:
    """导入一个账号；有 Cookie / state 时同时写登录态。返回摘要。"""
    clean = sanitize_name(name)
    state_file = state_path(base_dir, site_key, clean)
    cookies: List[Dict[str, Any]] = []
    origins: List[Dict[str, Any]] = []

    if state_text:
        parsed = parse_storage_state(state_text)
        if parsed is None:
            raise AccountError("state 内容不是合法的 storage_state JSON（缺少 cookies 数组）")
        cookies, origins = parsed["cookies"], parsed["origins"]
    elif cookie_text:
        if "\t" in cookie_text and parse_netscape_cookies(cookie_text):
            cookies = parse_netscape_cookies(cookie_text)
        else:
            header_cookies = parse_cookie_header(cookie_text)
            if not header_cookies:
                raise AccountError("Cookie 内容为空或格式不对（应为 a=b; c=d）")
            cookies = cookies_for_host(header_cookies, url)

    if cookies:
        save_storage_state(state_file, cookies, origins)

    save_account(
        base_dir,
        site_key,
        clean,
        username=username,
        password=password,
        note=note,
    )
    if make_primary:
        set_primary(base_dir, site_key, clean)
    return {
        "name": clean,
        "cookies": len(cookies),
        "has_password": bool(password),
        "state": str(state_file) if state_file.is_file() else "",
    }


def _restrict(path: Path) -> None:
    from .login import _restrict_permissions

    _restrict_permissions(path)
