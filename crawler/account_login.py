"""账号密码自动登录：只在没有验证码 / 2FA 的普通表单上工作。

边界
----
* 不破解、不识别、不绕过验证码；检测到站点配置的验证码选择器或跳转地址里
  出现 captcha 时，立即停止并抛 ``LoginNeedsHuman``；
* 不把密码写进日志、异常信息或 URL；
* 成功只保存登录态 Cookie（DPAPI 加密），密码仍留在账号文件里。

调用方拿到 ``LoginNeedsHuman`` 后可以走两条路：

* ``takeover_login``：打开可见浏览器，由本人完成验证码 / 手机验证，完成后
  把这份账号的登录态存下来（界面「人工接管」和 CLI ``accounts login --takeover``）；
* 或者换下一个账号（``crawler/account_flow.py`` 的保底逻辑）。
"""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from .cdp import BrowserError, CDPBrowser
from .config import LoginRule, SiteConfig
from .login import origin_state, save_storage_state

DEFAULT_TIMEOUT = 60.0
TAKEOVER_TIMEOUT = 300.0


class AccountLoginError(RuntimeError):
    """自动登录失败（选择器、网络、账号错误等）。"""


class LoginNeedsHuman(AccountLoginError):
    """页面出现验证码 / 2FA，必须人工完成。"""


class LoginTakeoverCancelled(AccountLoginError):
    """人工接管登录被取消（用户点了取消 / 关掉了窗口）。"""


def _js_string(value: Any) -> str:
    return json.dumps(str(value if value is not None else ""), ensure_ascii=False)


def _fill_expression(selector: str, value: str) -> str:
    return f"""
(() => {{
  const el = document.querySelector({_js_string(selector)});
  if (!el) return false;
  el.focus();
  const proto = el instanceof HTMLTextAreaElement
    ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
  if (setter) setter.call(el, {_js_string(value)});
  else el.value = {_js_string(value)};
  el.dispatchEvent(new Event('input', {{ bubbles: true }}));
  el.dispatchEvent(new Event('change', {{ bubbles: true }}));
  return true;
}})()
"""


def _click_expression(selector: str) -> str:
    return f"""
(() => {{
  const el = document.querySelector({_js_string(selector)});
  if (!el) return false;
  el.click();
  return true;
}})()
"""


_SUBMIT_EXPRESSION = """
(() => {
  const form = document.querySelector('form');
  if (form && form.requestSubmit) { form.requestSubmit(); return true; }
  const button = document.querySelector(
    'button[type=submit], input[type=submit]'
  );
  if (button) { button.click(); return true; }
  return false;
})()
"""


def _exists_expression(selectors: list[str]) -> str:
    encoded = json.dumps(selectors, ensure_ascii=False)
    return f"""
(() => {{
  const list = {encoded};
  return list.some((selector) => {{
    try {{ return !!document.querySelector(selector); }}
    catch (err) {{ return false; }}
  }});
}})()
"""


def _body_expression() -> str:
    return "document.body ? document.body.innerText.slice(0, 4000) : ''"


def _captcha_present(browser: CDPBrowser, rule: LoginRule, url: str) -> bool:
    if "captcha" in str(url or "").lower():
        return True
    if not rule.captcha:
        return False
    try:
        return bool(browser.evaluate(_exists_expression(rule.captcha)))
    except BrowserError:
        return False


def _wait_for(
    browser: CDPBrowser,
    expression: str,
    *,
    timeout: float,
    interval: float = 0.4,
) -> bool:
    deadline = time.monotonic() + max(1.0, timeout)
    while time.monotonic() < deadline:
        try:
            if browser.evaluate(expression):
                return True
        except BrowserError:
            pass
        time.sleep(interval)
    return False


def _login_succeeded(browser: CDPBrowser, rule: LoginRule, login_url: str) -> bool:
    if rule.success:
        try:
            if browser.evaluate(_exists_expression([rule.success])):
                return True
        except BrowserError:
            pass
    current = browser.current_url()
    if not current:
        return False
    if current.split("#", 1)[0] == login_url.split("#", 1)[0]:
        return False
    # 登录页还在跳转时，等成功标记或离开登录页
    return "login" not in current.lower() or bool(rule.success)


def _error_text(browser: CDPBrowser) -> str:
    try:
        body = str(browser.evaluate(_body_expression()) or "")
    except BrowserError:
        return ""
    for marker in ("密码错误", "账号或密码", "用户名或密码", "incorrect", "invalid password"):
        if marker in body.lower():
            return "站点提示账号或密码不正确"
    return ""


def auto_login(
    site: SiteConfig,
    *,
    username: str,
    password: str,
    state_file: Path,
    logger: Optional[logging.Logger] = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> Dict[str, Any]:
    """用账号密码登录并保存 storage_state；遇到验证码抛 LoginNeedsHuman。"""
    log = logger or logging.getLogger(__name__)
    rule = site.login
    if rule is None:
        raise AccountLoginError(
            f"站点 {site.key} 没有配置 login 规则（url / username / password 选择器）"
        )
    if not str(username or "").strip() or not str(password or ""):
        raise AccountLoginError("账号或密码为空")

    browser = CDPBrowser(headless=True, timeout=30.0)
    try:
        try:
            browser.start()
            browser.navigate(rule.url, wait_until="domcontentloaded", timeout=30.0)
        except BrowserError as exc:
            raise AccountLoginError(f"打开登录页失败：{exc}") from exc

        if _captcha_present(browser, rule, browser.current_url()):
            raise LoginNeedsHuman("登录页需要验证码，请用 crawler login 人工完成")

        if not _wait_for(
            browser,
            _exists_expression([rule.username, rule.password]),
            timeout=min(20.0, timeout),
        ):
            raise AccountLoginError("登录表单没有出现：检查 login.username / password 选择器")

        if not browser.evaluate(_fill_expression(rule.username, str(username))):
            raise AccountLoginError("找不到用户名输入框")
        if not browser.evaluate(_fill_expression(rule.password, str(password))):
            raise AccountLoginError("找不到密码输入框")

        clicked = (
            browser.evaluate(_click_expression(rule.submit))
            if rule.submit
            else False
        )
        if not clicked and not browser.evaluate(_SUBMIT_EXPRESSION):
            raise AccountLoginError("没有找到登录按钮，也没有可提交的表单")

        deadline = time.monotonic() + max(10.0, timeout)
        while time.monotonic() < deadline:
            if _captcha_present(browser, rule, browser.current_url()):
                raise LoginNeedsHuman("登录后出现验证码 / 2FA，请用 crawler login 人工完成")
            if _login_succeeded(browser, rule, rule.url):
                break
            error = _error_text(browser)
            if error:
                raise AccountLoginError(error)
            time.sleep(0.5)
        else:
            error = _error_text(browser) or "登录超时，未检测到成功标记"
            raise AccountLoginError(error)

        cookies = browser.cookies()
        if not cookies:
            raise AccountLoginError("登录后没有拿到 Cookie，可能未真正登录")
        final_url = browser.current_url() or rule.url
        origins = origin_state(final_url, browser.local_storage())
        count = save_storage_state(Path(state_file), cookies, origins)
        log.info(
            "账号自动登录成功：%s（%d 条 Cookie，已加密保存）",
            Path(state_file).name,
            count,
        )
        return {
            "path": str(state_file),
            "cookies": count,
            "origin": origins,
            "url": final_url,
        }
    finally:
        try:
            browser.close()
        except Exception:  # noqa: BLE001 - 关窗失败不影响结果
            pass


# ---------------------------------------------------------------------------
# 人工接管：验证码 / 2FA 时开可见浏览器，让人自己登录，再保存这份账号的会话
# ---------------------------------------------------------------------------

def _cookie_names(browser: CDPBrowser) -> set[str]:
    try:
        return {
            str(cookie.get("name") or "")
            for cookie in browser.cookies()
            if isinstance(cookie, dict)
        }
    except BrowserError:
        return set()


def _takeover_succeeded(
    browser: CDPBrowser,
    rule: Optional[LoginRule],
    login_url: str,
    baseline: set[str],
) -> bool:
    """判断人工登录是否已经完成：成功标记出现，或离开登录页且多了新 Cookie。"""
    if rule is not None and rule.success:
        try:
            if browser.evaluate(_exists_expression([rule.success])):
                return True
        except BrowserError:
            pass

    current = browser.current_url()
    if not current or not login_url:
        return False
    current_key = current.split("#", 1)[0].rstrip("/")
    login_key = login_url.split("#", 1)[0].rstrip("/")
    if current_key == login_key:
        return False
    if "login" in current_key.lower():
        return False
    return bool(_cookie_names(browser) - baseline)


def takeover_login(
    site: SiteConfig,
    *,
    state_file: Path,
    url: str = "",
    timeout: float = TAKEOVER_TIMEOUT,
    done_event: Optional[threading.Event] = None,
    cancel_event: Optional[threading.Event] = None,
    logger: Optional[logging.Logger] = None,
    browser_factory: Any = CDPBrowser,
    poll: float = 0.6,
) -> Dict[str, Any]:
    """打开可见浏览器，等本人完成登录 / 验证码，然后把会话存进账号。

    ``done_event`` / ``cancel_event`` 由界面或 CLI 控制：点「已完成」让
    ``done_event`` 置位，点「取消」让 ``cancel_event`` 置位。没有回调时
    靠自动判断（成功标记出现 / 离开登录页且多了 Cookie）和超时兜底。

    不做验证码识别，也不读密码：这里只负责开窗、等、存 Cookie。
    """
    log = logger or logging.getLogger(__name__)
    rule = site.login
    target = str(url or (rule.url if rule is not None else "") or "").strip()
    if not target:
        target = site.start_urls[0] if site.start_urls else ""
    if not target.startswith(("http://", "https://")):
        raise AccountLoginError(f"站点 {site.key} 没有可打开的登录页")

    browser = browser_factory(headless=False, timeout=30.0)
    try:
        try:
            browser.start()
            browser.navigate(target, wait_until="domcontentloaded", timeout=30.0)
        except BrowserError as exc:
            raise AccountLoginError(f"打开登录页失败：{exc}") from exc

        baseline = _cookie_names(browser)
        deadline = time.monotonic() + max(30.0, float(timeout))
        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise LoginTakeoverCancelled("已取消人工登录，账号没有更新")
            if done_event is not None and done_event.is_set():
                break
            if _takeover_succeeded(browser, rule, target, baseline):
                break
            if time.monotonic() >= deadline:
                raise AccountLoginError(
                    f"等待人工登录超过 {float(timeout):.0f} 秒，账号没有更新"
                )
            time.sleep(max(0.1, poll))

        cookies = browser.cookies()
        if not cookies:
            raise AccountLoginError("登录后没有拿到 Cookie，可能还没有真正登录")
        final_url = browser.current_url() or target
        origins = origin_state(final_url, browser.local_storage())
        count = save_storage_state(Path(state_file), cookies, origins)
        log.info(
            "人工接管登录完成：%s（%d 条 Cookie，已加密保存）",
            Path(state_file).name,
            count,
        )
        return {
            "path": str(state_file),
            "cookies": count,
            "origin": origins,
            "url": final_url,
        }
    finally:
        try:
            browser.close()
        except Exception:  # noqa: BLE001 - 关窗失败不影响结果
            pass
