"""轻量浏览器驱动：直接用本机 Edge / Chrome 的 DevTools 协议。

为什么不用 Playwright：Playwright 自带 node.exe（约 90 MB），会让成品目录从
20 MB 涨到 130 MB。Windows 11 自带 Edge，Chrome 也支持同一套 CDP 协议，
所以这里只用 websocket-client 连本机调试端口，省掉整个浏览器运行时。

约束：
* 一个浏览器实例只开一个页面，会话不是线程安全的；Fetcher 的渲染路径已串行，
  点选窗口也只在后台线程里用一个实例。
* 只支持 Edge / Chrome / Chromium；找不到浏览器时给出明确提示。
"""

from __future__ import annotations

import base64
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

import websocket

from .actions import KEYS as KEY_CODES
from .actions import PageAction, run_actions


class BrowserError(RuntimeError):
    """浏览器起不来、页面打不开或调试连接断开。"""


class BrowserTimeout(BrowserError):
    """等待页面加载 / 元素出现超时。"""


@dataclass
class PageResult:
    url: str
    status: int
    html: str


_FLATTEN_TEMPLATE = """
(() => {
  try {
    if (!document.body) return false;
    const host = document.createElement('div');
    host.id = '__webcrawler_flattened__';
    host.style.display = 'none';
    document.body.appendChild(host);
    const seen = new Set();
    function collectShadow(root) {
      let nodes;
      try { nodes = root.querySelectorAll('*'); } catch (e) { return; }
      for (const el of nodes) {
        if (el.shadowRoot && !seen.has(el)) {
          seen.add(el);
          const box = document.createElement('div');
          box.className = '__shadow__';
          box.setAttribute('data-host', (el.tagName || '').toLowerCase());
          box.innerHTML = el.shadowRoot.innerHTML;
          host.appendChild(box);
          collectShadow(el.shadowRoot);
        }
      }
    }
    if (__SHADOW__) collectShadow(document);
    if (__FRAMES__) {
      for (const frame of document.querySelectorAll('iframe')) {
        try {
          const doc = frame.contentDocument;
          if (!doc || !doc.body) continue;
          const box = document.createElement('div');
          box.className = '__frame__';
          box.innerHTML = doc.body.innerHTML;
          host.appendChild(box);
        } catch (e) { /* 跨域 iframe 拿不到内容，跳过 */ }
      }
    }
    return true;
  } catch (e) {
    return false;
  }
})()
"""


def _flatten_js(*, include_frames: bool, include_shadow: bool) -> str:
    """把同源 iframe / Shadow DOM 内容拼进主文档，让 CSS 选择器能直接命中。

    内容包在 ``div.__frame__`` / ``div.__shadow__`` 里，原有 class 选择器不受影响；
    跨域 iframe 拿不到 contentDocument，自动跳过。
    """
    return (
        _FLATTEN_TEMPLATE.replace("__FRAMES__", "true" if include_frames else "false")
        .replace("__SHADOW__", "true" if include_shadow else "false")
    )


def find_browser() -> tuple[str, str]:
    """按 Edge → Chrome → Chromium 的顺序找可执行文件。

    也支持用环境变量 ``WEBCRAWLER_BROWSER`` 指定路径，方便装了非默认位置
    浏览器的用户，或企业环境里统一指定版本。
    """
    override = os.environ.get("WEBCRAWLER_BROWSER", "").strip().strip('"')
    if override:
        path = Path(override).expanduser()
        if path.is_file():
            return str(path), path.name
        raise BrowserError(
            f"环境变量 WEBCRAWLER_BROWSER 指向的浏览器不存在：{override}"
        )

    if sys.platform == "win32":
        roots = [
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("LOCALAPPDATA", ""),
        ]
        candidates = [
            ("Microsoft Edge", os.path.join(root, r"Microsoft\Edge\Application\msedge.exe"))
            for root in roots if root
        ] + [
            ("Google Chrome", os.path.join(root, r"Google\Chrome\Application\chrome.exe"))
            for root in roots if root
        ]
        for name, value in candidates:
            if os.path.isfile(value):
                return value, name
    else:
        for command, name in (
            ("microsoft-edge", "Microsoft Edge"),
            ("google-chrome", "Google Chrome"),
            ("chromium", "Chromium"),
        ):
            found = shutil.which(command)
            if found:
                return found, name

    for command, name in (
        ("msedge", "Microsoft Edge"),
        ("chrome", "Google Chrome"),
        ("chromium", "Chromium"),
    ):
        found = shutil.which(command)
        if found:
            return found, name

    raise BrowserError(
        "没有找到可用的浏览器。JS 渲染和点选需要系统安装 Microsoft Edge "
        "或 Google Chrome；Windows 11 自带 Edge。也可以通过环境变量 "
        "WEBCRAWLER_BROWSER 指定浏览器可执行文件路径。"
    )


def _http_json(port: int, path: str, *, method: str = "GET", timeout: float = 2.0) -> Any:
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", method=method
    )
    with urllib.request.urlopen(request, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


class CDPSession:
    """一个页面目标的调试会话；命令按顺序发送，事件按方法名分发。"""

    def __init__(self, ws_url: str, timeout: float = 30.0) -> None:
        try:
            self._ws = websocket.create_connection(
                ws_url,
                timeout=timeout,
                suppress_origin=True,
            )
        except Exception as exc:  # noqa: BLE001 - 连接失败原因较多，统一转换
            raise BrowserError(f"连接浏览器调试端口失败：{exc}") from exc
        self._timeout = timeout
        self._next_id = 0
        self._events: dict[str, deque] = defaultdict(lambda: deque(maxlen=300))
        self._handlers: dict[str, list[Callable[[dict], None]]] = defaultdict(list)
        self._closed = False

    # ----- 事件 -----

    def on(self, method: str, callback: Callable[[dict], None]) -> None:
        self._handlers[method].append(callback)

    def _dispatch(self, message: dict) -> None:
        method = message.get("method")
        if not method:
            return
        params = message.get("params") or {}
        self._events[method].append(params)
        for callback in self._handlers.get(method, ()):
            try:
                callback(params)
            except Exception:  # noqa: BLE001 - 单个回调失败不影响后续事件
                pass

    def drain_events(self) -> None:
        """清空上一次导航留下的事件，避免把旧 load 事件当成这次的。"""
        self._events.clear()

    def pump(self, timeout: float) -> list[dict]:
        """读取一条消息；超时返回空列表。事件已同步分发，返回值仅供调试。"""
        if self._closed:
            raise BrowserError("浏览器连接已关闭")
        self._ws.settimeout(max(0.01, timeout))
        try:
            raw = self._ws.recv()
        except websocket.WebSocketTimeoutException:
            return []
        except Exception as exc:  # noqa: BLE001 - 连接断开 / 协议错误
            raise BrowserError(f"浏览器连接已断开：{exc}") from exc
        finally:
            self._ws.settimeout(self._timeout)

        try:
            message = json.loads(raw)
        except ValueError:
            return []
        if "method" in message:
            self._dispatch(message)
            return [message]
        return []

    def wait_event(
        self,
        method: str,
        *,
        timeout: float,
        predicate: Optional[Callable[[dict], bool]] = None,
    ) -> dict:
        deadline = time.monotonic() + max(0.1, timeout)
        while True:
            queue = self._events.get(method)
            if queue:
                for params in list(queue):
                    if predicate is None or predicate(params):
                        queue.remove(params)
                        return params
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise BrowserTimeout(f"等待 {method} 超时")
            self.pump(min(0.2, remaining))

    # ----- 命令 -----

    def call(self, method: str, params: Optional[dict] = None, *, timeout: float = 30.0) -> dict:
        if self._closed:
            raise BrowserError("浏览器连接已关闭")
        self._next_id += 1
        message_id = self._next_id
        payload = {"id": message_id, "method": method, "params": params or {}}
        try:
            self._ws.send(json.dumps(payload, ensure_ascii=False))
        except Exception as exc:  # noqa: BLE001
            raise BrowserError(f"发送浏览器命令失败：{exc}") from exc

        deadline = time.monotonic() + max(0.1, timeout)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise BrowserTimeout(f"浏览器命令超时：{method}")
            self._ws.settimeout(min(1.0, remaining))
            try:
                raw = self._ws.recv()
            except websocket.WebSocketTimeoutException:
                continue
            except Exception as exc:  # noqa: BLE001
                raise BrowserError(f"浏览器连接已断开：{exc}") from exc
            finally:
                self._ws.settimeout(self._timeout)

            try:
                message = json.loads(raw)
            except ValueError:
                continue
            if message.get("id") == message_id:
                error = message.get("error")
                if error:
                    text = error.get("message") or error.get("data") or error
                    raise BrowserError(f"{method} 失败：{text}")
                return message.get("result") or {}
            if "method" in message:
                self._dispatch(message)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._ws.close()
        except Exception:  # noqa: BLE001 - 关闭失败不影响清理
            pass


class CDPBrowser:
    """启动一个 Edge / Chrome 进程，并在它的页面上执行导航与取值。"""

    def __init__(
        self,
        *,
        headless: bool = True,
        width: int = 1440,
        height: int = 900,
        user_agent: Optional[str] = None,
        proxy: Optional[str] = None,
        extra_headers: Optional[dict[str, str]] = None,
        storage_state: Optional[str] = None,
        storage_state_data: Optional[dict] = None,
        timeout: float = 30.0,
    ) -> None:
        self.headless = headless
        self.width = width
        self.height = height
        self.user_agent = user_agent
        self.proxy = proxy
        self.extra_headers = dict(extra_headers or {})
        self.storage_state = storage_state
        self.storage_state_data = storage_state_data
        self.timeout = max(5.0, timeout)

        self._proc: Optional[subprocess.Popen] = None
        self._profile: Optional[str] = None
        self._port: Optional[int] = None
        self.session: Optional[CDPSession] = None
        self._frame_id = ""
        self._status: Optional[int] = None
        self._final_url = ""
        self._inflight: set[str] = set()
        self._started = False
        # 接口捕获：navigate(capture=True) 时记录 XHR / fetch 的 JSON 响应
        self._capture = False
        self._requests: dict[str, dict] = {}
        self._json_responses: list[dict] = []
        self._captured: list[dict] = []

    # ----- 生命周期 -----

    def _launch_args(self, exe: str) -> list[str]:
        args = [
            exe,
            "--remote-debugging-port=0",
            f"--user-data-dir={self._profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=Translate,TranslateUI",
            "--disable-background-networking",
            "--disable-sync",
            "--disable-extensions",
            "--disable-component-update",
            "--disable-default-apps",
            "--mute-audio",
            "--lang=zh-CN",
            f"--window-size={self.width},{self.height}",
            "--window-position=40,40",
        ]
        if self.headless:
            args.append("--headless=new")
        if self.proxy:
            # Playwright 的 proxy.server 也是同样的 host:port / scheme://host:port；
            # 带账号密码时由浏览器自己弹认证，不再额外注入。
            args.append(f"--proxy-server={self.proxy}")
        args.append("about:blank")
        return args

    def _wait_port(self, deadline: float) -> int:
        assert self._profile is not None
        port_file = Path(self._profile) / "DevToolsActivePort"
        while time.monotonic() < deadline:
            if self._proc is not None and self._proc.poll() is not None:
                raise BrowserError(
                    f"浏览器启动后立即退出（退出码 {self._proc.returncode}）。"
                    "请确认 Edge / Chrome 可以正常打开，或检查企业安全策略是否禁用调试端口。"
                )
            if port_file.is_file():
                try:
                    lines = port_file.read_text(encoding="utf-8").splitlines()
                    return int(lines[0])
                except (OSError, ValueError, IndexError):
                    pass
            time.sleep(0.1)
        raise BrowserError(
            "浏览器没有开放调试端口。请确认 Edge / Chrome 可以正常打开，"
            "并检查安全软件或企业策略是否禁用了远程调试。"
        )

    def _page_target(self, port: int) -> dict:
        deadline = time.monotonic() + 8.0
        last_error: Optional[Exception] = None
        while time.monotonic() < deadline:
            try:
                targets = _http_json(port, "/json/list")
                for target in targets:
                    if target.get("type") == "page" and target.get("webSocketDebuggerUrl"):
                        return target
                # 没现成页面时新建一个（新版 Chrome 要求 PUT）
                return _http_json(port, "/json/new?about:blank", method="PUT")
            except Exception as exc:  # noqa: BLE001 - 浏览器刚起时端口可能还没就绪
                last_error = exc
                time.sleep(0.1)
        raise BrowserError(f"读取浏览器页面列表失败：{last_error}")

    def start(self) -> None:
        if self._started:
            return
        exe, _name = find_browser()
        self._profile = tempfile.mkdtemp(prefix="webcrawler-cdp-")
        self._proc = subprocess.Popen(
            self._launch_args(exe),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=0x08000000 if sys.platform == "win32" else 0,  # CREATE_NO_WINDOW
        )
        try:
            port = self._wait_port(time.monotonic() + 15.0)
            self._port = port
            target = self._page_target(port)
            self.session = CDPSession(
                target["webSocketDebuggerUrl"], timeout=self.timeout
            )
            self._prepare_page()
            self._started = True
        except Exception:
            self.close()
            raise

    def _prepare_page(self) -> None:
        assert self.session is not None
        for domain in ("Page", "Runtime", "Network"):
            self.session.call(f"{domain}.enable", timeout=self.timeout)

        try:
            frame_tree = self.session.call("Page.getFrameTree", timeout=self.timeout)
            self._frame_id = (
                frame_tree.get("frameTree", {}).get("frame", {}).get("id", "")
            )
        except BrowserError:
            self._frame_id = ""

        self.session.on("Network.responseReceived", self._on_response)
        self.session.on("Network.requestWillBeSent", self._on_request)
        self.session.on("Network.loadingFinished", self._on_loading_done)
        self.session.on("Network.loadingFailed", self._on_loading_done)

        if self.user_agent:
            try:
                self.session.call(
                    "Network.setUserAgentOverride",
                    {
                        "userAgent": self.user_agent,
                        "acceptLanguage": "zh-CN,zh;q=0.9,en;q=0.8",
                        "platform": "Win32",
                    },
                    timeout=self.timeout,
                )
            except BrowserError:
                pass

        if self.extra_headers:
            try:
                self.session.call(
                    "Network.setExtraHTTPHeaders",
                    {"headers": self.extra_headers},
                    timeout=self.timeout,
                )
            except BrowserError:
                pass

        if self.storage_state_data:
            self._apply_state(self.storage_state_data)
        elif self.storage_state:
            self._apply_storage_state(Path(self.storage_state).expanduser())

    def _apply_storage_state(self, path: Path) -> None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise BrowserError(f"读取登录态文件失败：{path}（{exc}）") from exc
        if not isinstance(data, dict):
            raise BrowserError(f"登录态文件格式不对：{path}")
        self._apply_state(data)

    def _apply_state(self, data: dict) -> None:
        assert self.session is not None
        for cookie in data.get("cookies") or []:
            if not isinstance(cookie, dict) or not cookie.get("name"):
                continue
            params: dict[str, Any] = {
                "name": str(cookie["name"]),
                "value": str(cookie.get("value", "")),
                "path": str(cookie.get("path") or "/"),
            }
            domain = str(cookie.get("domain") or "")
            if domain:
                params["domain"] = domain
            else:
                continue
            if cookie.get("expires") not in (None, "", -1, 0):
                try:
                    params["expires"] = float(cookie["expires"])
                except (TypeError, ValueError):
                    pass
            if cookie.get("httpOnly"):
                params["httpOnly"] = True
            if cookie.get("secure"):
                params["secure"] = True
            same_site = str(cookie.get("sameSite") or "")
            if same_site in ("Strict", "Lax", "None"):
                params["sameSite"] = same_site
            try:
                self.session.call("Network.setCookie", params, timeout=self.timeout)
            except BrowserError:
                continue

        # localStorage 必须在页面脚本执行前写入，所以用初始化脚本按 origin 判断
        scripts = []
        for origin in data.get("origins") or []:
            if not isinstance(origin, dict):
                continue
            origin_url = str(origin.get("origin") or "")
            entries = origin.get("localStorage") or []
            if not origin_url or not isinstance(entries, list):
                continue
            lines = [
                "try {",
                f"  if (location.origin === {json.dumps(origin_url)}) {{",
            ]
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                name = str(entry.get("name") or "")
                value = str(entry.get("value") or "")
                if name:
                    lines.append(
                        f"    localStorage.setItem({json.dumps(name)}, {json.dumps(value)});"
                    )
            lines += ["  }", "} catch (e) {}"]
            scripts.append("\n".join(lines))
        for source in scripts:
            try:
                self.session.call(
                    "Page.addScriptToEvaluateOnNewDocument",
                    {"source": source},
                    timeout=self.timeout,
                )
            except BrowserError:
                continue

    # ----- 事件处理 -----

    def _on_response(self, params: dict) -> None:
        if params.get("type") == "Document":
            frame_id = params.get("frameId") or ""
            if self._frame_id and frame_id and frame_id != self._frame_id:
                return
            response = params.get("response") or {}
            status = response.get("status")
            if isinstance(status, int):
                self._status = status
            if response.get("url"):
                self._final_url = str(response["url"])
            if not self._capture:
                return
        if not self._capture:
            return

        # 接口捕获：XHR / fetch（以及直接打开 JSON 地址时的 Document）都记下来，
        # 页面稳定后再按 requestId 取响应正文。
        response = params.get("response") or {}
        mime = str(response.get("mimeType") or "").lower()
        url = str(response.get("url") or "")
        if "json" not in mime and not url.split("?")[0].lower().endswith(".json"):
            return
        request_id = str(params.get("requestId") or "")
        if not request_id:
            return
        self._json_responses.append(
            {
                "request_id": request_id,
                "url": url,
                "status": int(response.get("status") or 200),
                "mime": mime,
            }
        )
        if len(self._json_responses) > 200:
            del self._json_responses[:-100]

    def _on_request(self, params: dict) -> None:
        request_id = params.get("requestId")
        if not request_id:
            return
        self._inflight.add(str(request_id))
        if not self._capture:
            return
        request = params.get("request") or {}
        self._requests[str(request_id)] = {
            "method": str(request.get("method") or "GET").upper(),
            "headers": request.get("headers") or {},
            "post_data": request.get("postData") or "",
        }
        if len(self._requests) > 400:
            for old_key in list(self._requests)[:200]:
                self._requests.pop(old_key, None)

    def _on_loading_done(self, params: dict) -> None:
        request_id = params.get("requestId")
        if request_id:
            self._inflight.discard(str(request_id))

    # ----- 导航 -----

    def add_init_script(self, source: str) -> None:
        assert self.session is not None
        self.session.call(
            "Page.addScriptToEvaluateOnNewDocument",
            {"source": source},
            timeout=self.timeout,
        )

    def add_binding(self, name: str) -> None:
        assert self.session is not None
        self.session.call("Runtime.addBinding", {"name": name}, timeout=self.timeout)

    def _wait_selector(self, selector: str, deadline: float) -> None:
        expression = (
            "(() => { try { return !!document.querySelector("
            + json.dumps(selector)
            + "); } catch (e) { return false; } })()"
        )
        while True:
            value = self._evaluate(expression)
            if value is True:
                return
            if time.monotonic() >= deadline:
                raise BrowserTimeout(f"等待元素出现超时：{selector}")
            time.sleep(0.1)

    def _wait_network_idle(self, deadline: float, idle_window: float = 0.5) -> None:
        assert self.session is not None
        idle_since: Optional[float] = None
        while True:
            now = time.monotonic()
            if self._inflight:
                idle_since = None
            elif idle_since is None:
                idle_since = now
            elif now - idle_since >= idle_window:
                return
            if now >= deadline:
                try:
                    self._final_url = (
                        self._final_url or self._evaluate("location.href") or ""
                    )
                except BrowserError:
                    pass
                return
            self.session.pump(min(0.2, max(0.01, deadline - now)))

    def _evaluate(self, expression: str) -> Any:
        assert self.session is not None
        result = self.session.call(
            "Runtime.evaluate",
            {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
            },
            timeout=self.timeout,
        )
        if result.get("exceptionDetails"):
            text = (
                result["exceptionDetails"].get("exception", {}).get("description")
                or result["exceptionDetails"].get("text")
                or "页面脚本执行失败"
            )
            raise BrowserError(str(text))
        return result.get("result", {}).get("value")

    def navigate(
        self,
        url: str,
        *,
        wait_until: str = "domcontentloaded",
        timeout: Optional[float] = None,
        wait_selector: str = "",
        render_wait: int = 0,
        actions: Sequence[PageAction] = (),
        capture: bool = False,
        include_frames: bool = False,
        include_shadow: bool = False,
    ) -> PageResult:
        self.start()
        assert self.session is not None
        total_timeout = max(5.0, timeout if timeout is not None else self.timeout)

        self._capture = bool(capture)
        self._requests = {}
        self._json_responses = []
        self._captured = []

        self._status = None
        self._final_url = url
        self._inflight.clear()
        self.session.drain_events()

        result = self.session.call(
            "Page.navigate",
            {"url": url},
            timeout=min(20.0, total_timeout),
        )
        error_text = result.get("errorText")
        if error_text:
            raise BrowserError(f"打开页面失败 {url}：{error_text}")

        deadline = time.monotonic() + total_timeout
        if wait_until == "commit":
            time.sleep(0.15)
            self.session.pump(0.2)
        elif wait_until == "load":
            self.session.wait_event(
                "Page.loadEventFired", timeout=max(0.1, deadline - time.monotonic())
            )
        elif wait_until == "networkidle":
            try:
                self.session.wait_event(
                    "Page.loadEventFired",
                    timeout=max(0.1, deadline - time.monotonic()),
                )
            except BrowserTimeout:
                pass
            self._wait_network_idle(deadline)
        else:  # domcontentloaded
            self.session.wait_event(
                "Page.domContentEventFired",
                timeout=max(0.1, deadline - time.monotonic()),
            )

        if wait_selector:
            self._wait_selector(wait_selector, deadline)

        if render_wait:
            time.sleep(max(0, render_wait) / 1000.0)

        # 页面动作：点「加载更多」/ 滚动 / 填搜索框，让懒加载内容先出来再取 HTML
        if actions:
            run_actions(
                self,
                actions,
                logger=logging.getLogger("crawler"),
                budget=max(30.0, total_timeout),
            )

        if include_frames or include_shadow:
            try:
                self._evaluate(
                    _flatten_js(
                        include_frames=include_frames, include_shadow=include_shadow
                    )
                )
            except BrowserError:
                pass

        try:
            final_url = str(self._evaluate("location.href") or self._final_url or url)
        except BrowserError:
            final_url = self._final_url or url
        html = self._evaluate("document.documentElement.outerHTML") or ""
        if self._capture:
            self._captured = self._collect_json_bodies()
        return PageResult(url=final_url, status=self._status or 200, html=str(html))

    def _collect_json_bodies(self) -> list[dict]:
        """把捕获到的 JSON 响应正文取回来；单条失败只跳过。"""
        assert self.session is not None
        results: list[dict] = []
        for item in self._json_responses[-40:]:
            try:
                data = self.session.call(
                    "Network.getResponseBody",
                    {"requestId": item["request_id"]},
                    timeout=min(10.0, self.timeout),
                )
            except BrowserError:
                continue
            body = data.get("body") or ""
            if data.get("base64Encoded"):
                try:
                    body = base64.b64decode(body).decode("utf-8", "replace")
                except (ValueError, TypeError):
                    continue
            try:
                payload = json.loads(body)
            except (TypeError, ValueError):
                continue
            request = self._requests.get(item["request_id"], {})
            results.append(
                {
                    **item,
                    "method": str(request.get("method") or "GET"),
                    "headers": request.get("headers") or {},
                    "post_data": str(request.get("post_data") or ""),
                    "payload": payload,
                }
            )
        return results

    def captured_json(self) -> list[dict]:
        """最近一次 navigate(capture=True) 捕获到的 JSON 响应。"""
        return list(self._captured)

    # ----- 登录态 -----

    def cookies(self) -> list[dict]:
        """读取浏览器里的全部 Cookie（登录助手用）。"""
        self.start()
        assert self.session is not None
        try:
            data = self.session.call("Network.getAllCookies", timeout=self.timeout)
        except BrowserError:
            data = self.session.call("Storage.getCookies", timeout=self.timeout)
        cookies = data.get("cookies") if isinstance(data, dict) else None
        return [item for item in cookies or [] if isinstance(item, dict)]

    def current_url(self) -> str:
        try:
            return str(self._evaluate("location.href") or "")
        except BrowserError:
            return ""

    def evaluate(self, expression: str) -> Any:
        """在页面里执行一段 JS（账号自动登录用；不要拿它做验证码绕过）。"""
        self.start()
        return self._evaluate(expression)

    def press_key(self, key: str) -> None:
        """在当前焦点按一下键（页面动作 press 用，走 CDP 输入事件）。"""
        self.start()
        assert self.session is not None
        name = str(key or "").strip()
        code = KEY_CODES.get(name)
        if code is None:
            raise BrowserError(f"不支持的按键：{key!r}")
        params: dict[str, Any] = {
            "key": name,
            "code": name,
            "windowsVirtualKeyCode": code,
            "nativeVirtualKeyCode": code,
        }
        text = {"Enter": "\r", "Space": " "}.get(name, "")
        # 用 keyDown（而不是 rawKeyDown）：Chrome 会额外合成 char 事件，
        # Enter 才能真的提交表单 / 触发按钮默认行为。
        down = dict(params, type="keyDown")
        if text:
            down["text"] = text
        self.session.call("Input.dispatchKeyEvent", down, timeout=self.timeout)
        self.session.call(
            "Input.dispatchKeyEvent", dict(params, type="keyUp"), timeout=self.timeout
        )

    def local_storage(self) -> dict[str, str]:
        """当前页面的 localStorage；读不到时返回空字典。"""
        try:
            raw = self._evaluate(
                "JSON.stringify(Object.fromEntries(Object.entries(localStorage)))"
            )
            data = json.loads(raw) if raw else {}
        except (BrowserError, ValueError, TypeError):
            return {}
        if not isinstance(data, dict):
            return {}
        return {str(key): str(value) for key, value in data.items()}

    # ----- 清理 -----

    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def close(self) -> None:
        if self.session is not None:
            self.session.close()
            self.session = None
        if self._proc is not None:
            try:
                if sys.platform == "win32":
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(self._proc.pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=8,
                        check=False,
                    )
                else:
                    self._proc.terminate()
                self._proc.wait(timeout=5)
            except Exception:  # noqa: BLE001 - 进程可能已经自己退出
                try:
                    self._proc.kill()
                except Exception:  # noqa: BLE001
                    pass
            self._proc = None
        if self._profile:
            for _ in range(3):
                try:
                    shutil.rmtree(self._profile)
                    break
                except OSError:
                    time.sleep(0.2)
            self._profile = None
        self._started = False

    def __enter__(self) -> "CDPBrowser":
        self.start()
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()
