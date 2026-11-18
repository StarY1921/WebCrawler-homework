"""页面动作：渲染之后、取值之前点一下 / 滚一下，把懒加载内容逼出来。

背景
----
有些站点列表不是一次渲染完的：要靠点「加载更多」、滚到底部、切一个 tab，
或者先在上面的搜索框里打字。只配选择器抓不到这些内容，所以给站点加一组
动作，让浏览器先动一遍。

写法
----
YAML 里 ``actions`` 和 ``detail_actions`` 都可以写：

.. code-block:: yaml

    render: true
    actions:
      - click .load-more x3 wait 1.2
      - scroll bottom
      - wait 1

也可以用映射写法：

.. code-block:: yaml

    actions:
      - {action: click, selector: ".load-more", repeat: 3, wait: 1.2}

每行一条动作，动作后面可以跟两个修饰符（顺序不限）：

* ``x3``：重复 3 次；
* ``wait 1.2``：每次之后等 1.2 秒。

支持的动作：

============================  ==============================================
``click <选择器>``            点一下元素；
``hover <选择器>``            鼠标移上去（展开的菜单 / 悬停提示）；
``type <选择器> <文字>``      往输入框里填字（触发 input / change 事件）；
``press <按键>``              在当前焦点按一下键，如 Enter、Escape、Tab；
``scroll [bottom|top|<像素>]``滚动到页面底部 / 顶部，或滚动指定像素；
``wait <秒>``                 单纯等待，给异步请求留时间。
============================  ==============================================

边界
----
* 只支持 ``render: true`` 的 HTML 站点；JSON 接口和 POST 请求没有页面可点。
* 找不到元素只记一条警告，不中断整次抓取（「加载更多」点到最后消失很正常）。
* 不做验证码 / 滑块之类的自动破解，也不执行任意 JS。
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from typing import Any, List, Optional, Sequence, Tuple

ACTIONS = ("click", "hover", "type", "press", "scroll", "wait", "waitfor")
MODIFIER_RE = re.compile(
    r"(?:^|\s)(?:x(\d+)|wait\s+([0-9]+(?:\.[0-9]+)?)"
    r"|timeout\s+([0-9]+(?:\.[0-9]+)?)|stable)\s*$",
    re.I,
)
NUMBER_RE = re.compile(r"^[0-9]+(?:\.[0-9]+)?$")

MAX_ACTIONS = 20          # 单页动作条数上限，防止把整份配置写成脚本
MAX_REPEAT = 20           # 单条动作最多重复 20 次
MAX_WAIT = 30.0           # 单次等待上限（秒）
MAX_TIMEOUT = 60.0        # waitfor 最长等待（秒）
DEFAULT_WAIT = 0.5        # 动作后的默认等待，给异步请求一点时间
DEFAULT_TIMEOUT = 10.0    # waitfor 没写 timeout 时的默认等待
ACTION_BUDGET = 90.0      # 一整组动作的时间预算（秒），超了就只警告

# 按键名 → CDP windowsVirtualKeyCode；只放开常用键，避免乱按
KEYS: dict[str, int] = {
    "Enter": 13,
    "Tab": 9,
    "Escape": 27,
    "Space": 32,
    "Backspace": 8,
    "ArrowUp": 38,
    "ArrowDown": 40,
    "ArrowLeft": 37,
    "ArrowRight": 39,
    "PageUp": 33,
    "PageDown": 34,
    "Home": 36,
    "End": 35,
}
KEY_ALIASES = {
    "return": "Enter",
    "esc": "Escape",
    "spacebar": "Space",
    "up": "ArrowUp",
    "down": "ArrowDown",
    "left": "ArrowLeft",
    "right": "ArrowRight",
}


class ActionError(ValueError):
    """动作写法不对（解析或校验失败）。"""


@dataclass
class PageAction:
    """一条页面动作。"""

    action: str
    selector: str = ""
    value: str = ""
    repeat: int = 1
    wait: float = DEFAULT_WAIT
    timeout: float = 0.0
    stable: bool = False

    def to_text(self) -> str:
        """转回一行 DSL，供界面回填和 YAML 保存。"""
        head = self.action
        if self.action in ("click", "hover", "waitfor"):
            head = f"{self.action} {_quote(self.selector)}"
        elif self.action == "type":
            head = f"{self.action} {_quote(self.selector)} {self.value}"
        elif self.action in ("press", "scroll", "wait"):
            head = f"{self.action} {self.value}".rstrip()
        if self.action == "scroll" and self.stable:
            head += " stable"
        if self.repeat > 1:
            head += f" x{self.repeat}"
        if self.action != "wait":
            head += f" wait {_number(self.wait)}"
        if self.action == "waitfor" and self.timeout:
            head += f" timeout {_number(self.timeout)}"
        return head

    def to_dict(self) -> dict:
        data: dict = {"action": self.action}
        if self.selector:
            data["selector"] = self.selector
        if self.value:
            data["value"] = self.value
        if self.repeat > 1:
            data["repeat"] = self.repeat
        if self.wait != DEFAULT_WAIT:
            data["wait"] = self.wait
        if self.timeout:
            data["timeout"] = self.timeout
        if self.stable:
            data["stable"] = True
        return data


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------

def _quote(selector: str) -> str:
    """选择器带空格时加引号，保证一行 DSL 能原样解析回来。"""
    text = str(selector or "").strip()
    if not text:
        return '""'
    if any(ch.isspace() for ch in text) or text[0] in "\"'":
        escaped = text.replace('"', '\\"')
        return f'"{escaped}"'
    return text


def _number(value: float) -> str:
    text = f"{float(value):.2f}".rstrip("0").rstrip(".")
    return text or "0"


def _split_head(rest: str, where: str) -> Tuple[str, str]:
    """从行首切出第一个词（选择器 / 按键），支持双引号或单引号包裹。"""
    text = rest.strip()
    if not text:
        return "", ""
    if text[0] in "\"'":
        quote = text[0]
        pieces: List[str] = []
        index = 1
        while index < len(text):
            ch = text[index]
            if ch == "\\" and index + 1 < len(text) and text[index + 1] == quote:
                pieces.append(quote)
                index += 2
                continue
            if ch == quote:
                head = "".join(pieces)
                return head, text[index + 1:].strip()
            pieces.append(ch)
            index += 1
        raise ActionError(f"{where}：引号没有闭合（{rest!r}）")
    parts = text.split(None, 1)
    head = parts[0]
    return head, parts[1].strip() if len(parts) > 1 else ""


def _strip_modifiers(rest: str) -> Tuple[str, int, float, float, bool]:
    """剥掉行尾修饰符，返回 (剩余内容, 次数, 等待秒数, 超时秒数, stable)。"""
    repeat = 1
    wait = DEFAULT_WAIT
    timeout = 0.0
    stable = False
    text = rest.strip()
    while True:
        match = MODIFIER_RE.search(text)
        if not match:
            break
        if match.group(1) is not None:
            repeat = int(match.group(1))
        elif match.group(2) is not None:
            wait = float(match.group(2))
        elif match.group(3) is not None:
            timeout = float(match.group(3))
        else:
            stable = True
        text = text[: match.start()].strip()
    return text, repeat, wait, timeout, stable


def parse_action_line(line: str, where: str = "动作") -> PageAction:
    """把 ``click .more x3 wait 1.2`` 解析成 PageAction。"""
    text = str(line or "").strip()
    if not text:
        raise ActionError(f"{where}：空动作")
    if text.startswith("#"):
        raise ActionError(f"{where}：注释不是动作（{line!r}）")

    head, rest = _split_head(text, where)
    action = head.lower()
    if action not in ACTIONS:
        raise ActionError(
            f"{where}：不认识的页面动作 {head!r}；可用：{' / '.join(ACTIONS)}"
        )

    if action == "wait":
        rest, repeat, _wait, _timeout, _stable = _strip_modifiers(rest)
        if not rest:
            raise ActionError(f"{where}：wait 后面要写秒数，如 wait 1.5")
        if not NUMBER_RE.match(rest):
            raise ActionError(f"{where}：wait 的秒数不合法（{rest!r}）")
        seconds = float(rest)
        return _build(
            action="wait", value=_number(seconds), repeat=repeat, wait=0.0, where=where
        )

    if action == "waitfor":
        rest, repeat, wait, timeout, _stable = _strip_modifiers(rest)
        if repeat != 1:
            raise ActionError(f"{where}：waitfor 不支持 x 重复，它本身就是轮询等待")
        selector, tail = _split_head(rest, where)
        if not selector:
            raise ActionError(f"{where}：waitfor 后面要写选择器")
        if tail:
            raise ActionError(
                f"{where}：waitfor 的选择器里带空格，请用双引号括起来（{rest!r}）"
            )
        return _build(
            action="waitfor",
            selector=selector,
            wait=wait,
            timeout=timeout or DEFAULT_TIMEOUT,
            where=where,
        )

    if action == "scroll":
        rest, repeat, wait, timeout, stable = _strip_modifiers(rest)
        if timeout:
            raise ActionError(f"{where}：scroll 不支持 timeout")
        target = rest.lower() or "bottom"
        if target in ("bottom", "top"):
            value = target
        elif NUMBER_RE.match(target):
            value = target
        else:
            raise ActionError(
                f"{where}：scroll 只支持 bottom / top / 像素值，当前是 {rest!r}"
            )
        return _build(
            action="scroll",
            value=value,
            repeat=repeat,
            wait=wait,
            stable=stable,
            where=where,
        )

    if action == "press":
        rest, repeat, wait, _timeout, _stable = _strip_modifiers(rest)
        key = _normalize_key(rest, where)
        return _build(action="press", value=key, repeat=repeat, wait=wait, where=where)

    if action in ("click", "hover"):
        rest, repeat, wait, _timeout, _stable = _strip_modifiers(rest)
        selector, tail = _split_head(rest, where)
        if not selector:
            raise ActionError(f"{where}：{action} 后面要写选择器")
        if tail:
            raise ActionError(
                f"{where}：{action} 的选择器里带空格，请用双引号括起来（{rest!r}）"
            )
        return _build(
            action=action, selector=selector, repeat=repeat, wait=wait, where=where
        )

    # type：选择器后面直到行尾的都是要填的文字
    rest, repeat, wait, _timeout, _stable = _strip_modifiers(rest)
    selector, value = _split_head(rest, where)
    if not selector:
        raise ActionError(f"{where}：type 后面要写选择器")
    if not value:
        raise ActionError(f"{where}：type 后面还要写要填的文字")
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return _build(
        action="type",
        selector=selector,
        value=value,
        repeat=repeat,
        wait=wait,
        where=where,
    )


def _normalize_key(raw: str, where: str) -> str:
    text = str(raw or "").strip()
    if not text:
        raise ActionError(f"{where}：press 后面要写按键，如 Enter")
    key = text[0].upper() + text[1:] if len(text) > 1 else text
    key = KEY_ALIASES.get(text.lower(), key)
    if key not in KEYS:
        raise ActionError(
            f"{where}：不支持的按键 {raw!r}；可用：{', '.join(sorted(KEYS))}"
        )
    return key


def _build(
    *,
    action: str,
    selector: str = "",
    value: str = "",
    repeat: int = 1,
    wait: float = DEFAULT_WAIT,
    timeout: float = 0.0,
    stable: bool = False,
    where: str = "动作",
) -> PageAction:
    if not 1 <= int(repeat) <= MAX_REPEAT:
        raise ActionError(f"{where}：重复次数要在 1~{MAX_REPEAT}，当前是 {repeat}")
    if wait < 0 or wait > MAX_WAIT:
        raise ActionError(f"{where}：等待秒数要在 0~{MAX_WAIT}，当前是 {wait}")
    if timeout < 0 or timeout > MAX_TIMEOUT:
        raise ActionError(f"{where}：超时要在 0~{MAX_TIMEOUT} 秒，当前是 {timeout}")
    if action == "wait":
        seconds = float(value)
        if seconds <= 0 or seconds > 60:
            raise ActionError(f"{where}：wait 秒数要在 0~60，当前是 {value}")
    if action == "waitfor" and not selector:
        raise ActionError(f"{where}：waitfor 需要 selector")
    return PageAction(
        action=action,
        selector=str(selector),
        value=str(value),
        repeat=int(repeat),
        wait=float(wait),
        timeout=float(timeout),
        stable=bool(stable),
    )


def parse_actions(raw: Any, where: str = "actions") -> List[PageAction]:
    """解析站点配置里的动作：支持多行字符串 / 字符串列表 / 映射列表。"""
    if raw in (None, ""):
        return []

    items: List[Any]
    if isinstance(raw, str):
        items = [line for line in raw.splitlines()]
    elif isinstance(raw, (list, tuple)):
        items = list(raw)
    else:
        raise ActionError(f"{where}：应为字符串或多行列表，当前是 {type(raw).__name__}")

    actions: List[PageAction] = []
    for index, item in enumerate(items):
        position = f"{where}[{index}]"
        if isinstance(item, str):
            text = item.strip()
            if not text or text.startswith("#"):
                continue
            actions.append(parse_action_line(text, position))
        elif isinstance(item, dict):
            actions.append(_action_from_dict(item, position))
        else:
            raise ActionError(f"{position}：动作应为字符串或映射，当前是 {item!r}")

    if len(actions) > MAX_ACTIONS:
        raise ActionError(f"{where}：最多 {MAX_ACTIONS} 条动作，当前有 {len(actions)} 条")
    return actions


def _action_from_dict(raw: dict, where: str) -> PageAction:
    unknown = set(raw) - {
        "action", "selector", "value", "repeat", "wait", "timeout", "stable",
    }
    if unknown:
        raise ActionError(f"{where}：不支持的键 {sorted(unknown)}")
    action = str(raw.get("action") or "").strip().lower()
    if action not in ACTIONS:
        raise ActionError(
            f"{where}：action 需要是 {' / '.join(ACTIONS)}，当前是 {raw.get('action')!r}"
        )
    selector = str(raw.get("selector") or "").strip()
    value = str(raw.get("value") or "").strip()
    repeat = raw.get("repeat", 1)
    wait = raw.get("wait", DEFAULT_WAIT if action != "wait" else 0.0)
    timeout = raw.get("timeout", 0.0)
    stable = bool(raw.get("stable", False))
    if isinstance(repeat, bool) or not isinstance(repeat, int):
        raise ActionError(f"{where}：repeat 需要整数")
    if isinstance(wait, bool) or not isinstance(wait, (int, float)):
        raise ActionError(f"{where}：wait 需要数字")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise ActionError(f"{where}：timeout 需要数字")

    if action in ("click", "hover", "type", "waitfor") and not selector:
        raise ActionError(f"{where}：{action} 需要 selector")
    if action == "type" and not value:
        raise ActionError(f"{where}：type 需要 value")
    if action == "press":
        value = _normalize_key(value, where)
    if action == "scroll":
        value = value.lower() or "bottom"
        if value not in ("bottom", "top") and not NUMBER_RE.match(value):
            raise ActionError(f"{where}：scroll 的 value 需要 bottom / top / 像素值")
    if action == "wait":
        if not NUMBER_RE.match(value):
            raise ActionError(f"{where}：wait 的 value 需要秒数")
        wait = 0.0
    if action == "waitfor":
        timeout = float(timeout or DEFAULT_TIMEOUT)
    return _build(
        action=action,
        selector=selector,
        value=value,
        repeat=repeat,
        wait=float(wait),
        timeout=float(timeout),
        stable=stable,
        where=where,
    )


def actions_to_text(actions: Sequence[PageAction]) -> str:
    """一组动作转成多行文本（界面「页面动作」输入框用）。"""
    return "\n".join(action.to_text() for action in actions)


# ---------------------------------------------------------------------------
# 执行
# ---------------------------------------------------------------------------

def _js(value: str) -> str:
    import json

    return json.dumps(str(value), ensure_ascii=False)


def click_js(selector: str) -> str:
    return (
        "(() => { const el = document.querySelector(" + _js(selector) + ");"
        " if (!el) return false; el.scrollIntoView({block: 'center'});"
        " el.click(); return true; })()"
    )


def hover_js(selector: str) -> str:
    return (
        "(() => { const el = document.querySelector(" + _js(selector) + ");"
        " if (!el) return false;"
        " el.scrollIntoView({block: 'center'});"
        " for (const type of ['mouseover', 'mouseenter', 'mousemove']) {"
        "   el.dispatchEvent(new MouseEvent(type, {bubbles: true, cancelable: true, view: window}));"
        " }"
        " return true; })()"
    )


def fill_js(selector: str, value: str) -> str:
    return (
        "(() => { const el = document.querySelector(" + _js(selector) + ");"
        " if (!el) return false; el.focus();"
        " const proto = el instanceof HTMLTextAreaElement"
        "   ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;"
        " const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;"
        " if (setter) setter.call(el, " + _js(value) + ");"
        " else el.value = " + _js(value) + ";"
        " el.dispatchEvent(new Event('input', {bubbles: true}));"
        " el.dispatchEvent(new Event('change', {bubbles: true}));"
        " return true; })()"
    )


def scroll_js(value: str) -> str:
    target = str(value or "bottom").strip().lower()
    if target == "bottom":
        return "(() => { window.scrollTo(0, document.body.scrollHeight); return true; })()"
    if target == "top":
        return "(() => { window.scrollTo(0, 0); return true; })()"
    return f"(() => {{ window.scrollBy(0, {float(target):g}); return true; }})()"


def exists_js(selector: str) -> str:
    return (
        "(() => { try { return !!document.querySelector("
        + _js(selector)
        + "); } catch (e) { return false; } })()"
    )


def _wait_for_selector(browser, action: PageAction) -> Tuple[bool, str]:
    """轮询直到元素出现或超时；wait 作为轮询间隔（默认 0.3 秒）。"""
    deadline = time.monotonic() + max(0.5, float(action.timeout or DEFAULT_TIMEOUT))
    interval = action.wait if action.wait > 0 else 0.3
    while True:
        if browser.evaluate(exists_js(action.selector)):
            return True, ""
        if time.monotonic() >= deadline:
            return False, f"等待元素超时：{action.selector}"
        time.sleep(min(interval, 0.5))


def _scroll_until_stable(browser, action: PageAction) -> Tuple[bool, str]:
    """反复滚到底，直到页面高度不再增加（懒加载无限流用）。"""
    rounds = max(1, action.repeat)
    for _index in range(rounds):
        try:
            before = browser.evaluate(
                "document.documentElement ? document.documentElement.scrollHeight : 0"
            )
        except Exception:  # noqa: BLE001 - 高度读不到就按普通滚动处理
            before = None
        browser.evaluate(scroll_js(action.value))
        if action.wait > 0:
            time.sleep(action.wait)
        if before is None:
            continue
        after = browser.evaluate(
            "document.documentElement ? document.documentElement.scrollHeight : 0"
        )
        try:
            if int(after or 0) <= int(before or 0):
                return True, ""
        except (TypeError, ValueError):
            return True, ""
    return True, ""


def _execute(browser, action: PageAction) -> Tuple[bool, str]:
    """执行一条动作；返回 (是否找到目标 / 完成, 提示)。"""
    kind = action.action
    if kind == "wait":
        time.sleep(float(action.value))
        return True, ""
    if kind == "press":
        browser.press_key(action.value)
        return True, ""
    if kind == "waitfor":
        return _wait_for_selector(browser, action)
    if kind == "scroll" and action.stable:
        return _scroll_until_stable(browser, action)
    if kind == "click":
        found = bool(browser.evaluate(click_js(action.selector)))
    elif kind == "hover":
        found = bool(browser.evaluate(hover_js(action.selector)))
    elif kind == "type":
        found = bool(browser.evaluate(fill_js(action.selector, action.value)))
    elif kind == "scroll":
        browser.evaluate(scroll_js(action.value))
        found = True
    else:  # pragma: no cover - parse_actions 已挡住未知动作
        raise ActionError(f"不认识的页面动作：{kind}")
    if not found:
        return False, f"找不到元素：{action.selector}"
    return True, ""


def run_actions(
    browser,
    actions: Sequence[PageAction],
    *,
    logger: Optional[logging.Logger] = None,
    budget: float = ACTION_BUDGET,
) -> List[str]:
    """在页面上按顺序执行动作，返回警告列表（不抛异常）。

    ``browser`` 需要提供 ``evaluate(js)`` 和 ``press_key(key)``。
    找不到元素或单条动作出错只记警告并跳过剩余重复，让抓取继续。
    """
    log = logger or logging.getLogger("crawler")
    warnings: List[str] = []
    if not actions:
        return warnings

    deadline = time.monotonic() + max(0.1, float(budget))
    for action in actions:
        if time.monotonic() >= deadline:
            message = "页面动作总耗时超过预算，剩余动作已跳过"
            warnings.append(message)
            log.warning(message)
            break
        # wait / waitfor / 稳定滚动自己控制次数，不再套外层重复
        internal = action.action in ("wait", "waitfor") or (
            action.action == "scroll" and action.stable
        )
        rounds = 1 if internal else max(1, action.repeat)
        for _index in range(rounds):
            if time.monotonic() >= deadline:
                break
            try:
                found, detail = _execute(browser, action)
            except Exception as exc:  # noqa: BLE001 - 单条动作失败不影响整页
                message = f"页面动作 {action.to_text()} 执行失败：{exc}"
                warnings.append(message)
                log.warning(message)
                break
            if not found:
                message = f"页面动作 {action.to_text()} 跳过：{detail}"
                warnings.append(message)
                log.warning(message)
                break
            if action.action != "wait" and action.wait > 0:
                time.sleep(action.wait)
    return warnings
