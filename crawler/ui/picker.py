"""页面点选选择器：打开真实浏览器，点哪个元素就生成对应的 CSS 选择器。

为什么不用「抓 HTML 再在本地猜」：点选要求页面按真实样式渲染、点击能被拦截、
生成的选择器还要能在原页面上验证唯一性，浏览器 DevTools 协议一次把这些都解决了。
浏览器优先用系统已装的 Edge，不必再下载 Chromium。

线程模型：浏览器会话整个跑在后台线程，主线程只通过 queue 收结果——和抓取线程
的约定一致。
"""

from __future__ import annotations

import json
import queue
import threading
import time
import tkinter as tk
from dataclasses import dataclass
from tkinter import messagebox
from typing import Callable

from ..cdp import BrowserError, BrowserTimeout, CDPBrowser
from .theme import (
    ACCENT,
    BG,
    BORDER_SOFT,
    CARD,
    DIALOG_X,
    DIALOG_Y,
    FAINT,
    FAMILY,
    FONT_MONO,
    FONT_SMALL,
    GAP,
    MONO,
    MUTED,
    TEXT,
    style_window,
)
from .widgets import card, primary_button, secondary_button, section_label
from .motion import animate_window

DEFAULT_TIMEOUT = 900.0  # 点选窗口最长挂 15 分钟，避免忘关后浏览器一直占着

def _rgba(color: str, alpha: float) -> str:
    raw = color.lstrip("#")
    red, green, blue = (int(raw[index:index + 2], 16) for index in (0, 2, 4))
    return "rgba(%d,%d,%d,%s)" % (red, green, blue, alpha)


def _themed_picker_js(source: str) -> str:
    """把点选脚本里的主题占位符换成当前进程的色值与字体。"""
    return (
        source.replace("__THEME_BG__", BG)
        .replace("__THEME_TEXT__", TEXT)
        .replace("__THEME_ACCENT__", ACCENT)
        .replace("__THEME_ACCENT_SOFT__", _rgba(ACCENT, 0.12))
        .replace("__THEME_CARD__", CARD)
        .replace("__THEME_BORDER__", BORDER_SOFT)
        .replace("__THEME_FAMILY__", FAMILY)
        .replace("__THEME_MONO__", MONO)
    )



PICKER_JS = r"""
(function () {
  if (window.__crawlerPickerInstalled) { return; }
  window.__crawlerPickerInstalled = true;

  var CONTAINER = __CONTAINER__;
  var MODE = __MODE__;
  var STATE_CLASSES = ['active', 'selected', 'hover', 'focus', 'open', 'expanded',
                       'disabled', 'hidden', 'show', 'visible', 'current', 'checked',
                       'highlight', 'loaded', 'ready'];

  function stableClass(name) {
    if (!name || name.length > 40) { return false; }
    if (!/^[A-Za-z][\w-]*$/.test(name)) { return false; }
    if (/\d{3,}/.test(name)) { return false; }
    if (/^(css|sc|jsx|emotion|svelte|styled|ng|v)-/.test(name)) { return false; }
    if (name.charAt(0) === '_') { return false; }
    if (STATE_CLASSES.indexOf(name) >= 0) { return false; }
    return true;
  }

  function stableId(id) {
    return !!id && /^[A-Za-z][\w-]{0,39}$/.test(id) && !/\d{3,}/.test(id);
  }

  function segment(el) {
    var tag = el.tagName.toLowerCase();
    if (stableId(el.id)) { return tag + '#' + CSS.escape(el.id); }
    var classes = [];
    for (var i = 0; i < el.classList.length && classes.length < 2; i++) {
      if (stableClass(el.classList[i])) { classes.push(el.classList[i]); }
    }
    if (classes.length) {
      return tag + '.' + classes.map(function (c) { return CSS.escape(c); }).join('.');
    }
    return tag;
  }

  function countIn(sel, root) {
    try { return root.querySelectorAll(sel).length; } catch (e) { return -1; }
  }

  // 从 el 往上拼到 root（不含 root），同级同名元素多于一个时补 :nth-of-type
  function pathTo(el, root) {
    var parts = [];
    var node = el;
    while (node && node.nodeType === 1) {
      if (node === root) { break; }
      var seg = segment(node);
      var parent = node.parentElement;
      if (parent) {
        var same = [];
        for (var i = 0; i < parent.children.length; i++) {
          if (parent.children[i].tagName === node.tagName) { same.push(parent.children[i]); }
        }
        var hits = same.filter(function (x) {
          try { return x.matches(seg); } catch (e) { return false; }
        });
        if (hits.length > 1) {
          seg += ':nth-of-type(' + (same.indexOf(node) + 1) + ')';
        }
      }
      parts.unshift(seg);
      if (node === document.documentElement) { break; }
      node = parent;
    }
    // 只要还能保持唯一，就去掉多余的祖先：选择器越短越好维护
    while (parts.length > 1) {
      var shorter = parts.slice(1).join(' > ');
      if (countIn(shorter, root) === 1) { parts.shift(); } else { break; }
    }
    return parts.join(' > ');
  }

  function describe(el) {
    var absolute = pathTo(el, document);
    // 容器要的是「能匹配所有列表项」的写法：从点击处往上找最外层、重复出现的块，
    // 这样点列表里的文字也能拿到整行的选择器，而不是文字自己的选择器。
    var patternCount = 0;
    var patternFound = false;
    if (MODE === 'pattern') {
      var walk = el;
      for (var level = 0; level < 5 && walk && walk.nodeType === 1; level++) {
        if (walk === document.body || walk === document.documentElement) { break; }
        var candidate = segment(walk);
        var hits = countIn(candidate, document);
        if (hits >= 2) { absolute = candidate; patternCount = hits; patternFound = true; }
        walk = walk.parentElement;
      }
      // 点在空白处或只出现一次的元素上，不是列表容器，交给界面提示重新点
      if (!patternFound) {
        return {
          selector: '',
          warning: 'no_pattern',
          absolute: '',
          relative: '',
          count: 0,
          tag: el.tagName.toLowerCase(),
          sample: '',
          in_iframe: window.top !== window.self
        };
      }
    }
    var relative = '';
    var containers = [];
    if (CONTAINER) {
      var scope = null;
      try { scope = el.closest(CONTAINER); } catch (e) { scope = null; }
      if (scope && scope !== el) {
        var candidate = pathTo(el, scope);
        if (candidate && countIn(candidate, scope) === 1) {
          try { containers = document.querySelectorAll(CONTAINER); } catch (e) {}
          var ok = containers.length > 0;
          for (var i = 0; i < containers.length && i < 8 && ok; i++) {
            if (countIn(candidate, containers[i]) < 1) { ok = false; }
          }
          if (ok) { relative = candidate; }
        }
      }
    }
    var count = patternCount || countIn(absolute, document);
    if (relative && containers.length) {
      var total = 0;
      for (var j = 0; j < containers.length; j++) { total += countIn(relative, containers[j]); }
      if (total > 0) { count = total; }
    }
    var tag = el.tagName.toLowerCase();
    var text = '';
    if (tag === 'a') { text = el.getAttribute('href') || ''; }
    if (!text && (tag === 'img' || tag === 'source')) {
      text = el.getAttribute('src') || el.getAttribute('data-src') || '';
    }
    if (!text) { text = (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim(); }
    return {
      selector: relative || absolute,
      absolute: absolute,
      relative: relative,
      count: Math.max(count, 0),
      tag: tag,
      sample: text.slice(0, 80),
      in_iframe: window.top !== window.self
    };
  }

  var style = document.createElement('style');
  // 配色跟界面主题保持一致：石墨底、酸柠檬信息色；色值在注入前替换
  style.textContent = [
    '#__crawler_pick_bar{position:fixed;left:0;right:0;top:0;z-index:2147483647;',
    'background:__THEME_BG__;color:__THEME_TEXT__;font:13px/1.7 "__THEME_FAMILY__",system-ui,sans-serif;',
    'padding:7px 14px;border-bottom:1px solid __THEME_ACCENT__;pointer-events:none;}',
    '#__crawler_pick_bar b{color:__THEME_ACCENT__;margin-right:10px;letter-spacing:.08em;}',
    '#__crawler_pick_box{position:fixed;z-index:2147483646;border:1px solid __THEME_ACCENT__;',
    'background:__THEME_ACCENT_SOFT__;pointer-events:none;display:none;}',
    '#__crawler_pick_tip{position:fixed;z-index:2147483647;background:__THEME_CARD__;color:__THEME_TEXT__;',
    'border:1px solid __THEME_BORDER__;font:12px/1.5 "__THEME_MONO__",Consolas,monospace;padding:3px 8px;',
    'pointer-events:none;display:none;max-width:60vw;overflow:hidden;',
    'text-overflow:ellipsis;white-space:nowrap;}'
  ].join('');

  var bar = null;
  var box = null;
  var tip = null;

  function hide() {
    if (box) { box.style.display = 'none'; }
    if (tip) { tip.style.display = 'none'; }
  }

  function onMove(e) {
    var el = e.target;
    if (!box || !(el instanceof Element) || el.id === '__crawler_pick_bar') { hide(); return; }
    var r = el.getBoundingClientRect();
    box.style.display = 'block';
    box.style.left = r.left + 'px';
    box.style.top = r.top + 'px';
    box.style.width = r.width + 'px';
    box.style.height = r.height + 'px';
    tip.style.display = 'block';
    tip.textContent = segment(el);
    tip.style.left = Math.max(4, Math.min(r.left, window.innerWidth - 360)) + 'px';
    tip.style.top = (r.top > 26 ? r.top - 24 : r.bottom + 4) + 'px';
  }

  function onClick(e) {
    if (e.target && e.target.id === '__crawler_pick_bar') { return; }
    e.preventDefault();
    e.stopPropagation();
    if (e.stopImmediatePropagation) { e.stopImmediatePropagation(); }
    var el = e.target;
    if (!(el instanceof Element)) { return; }
    var payload;
    try { payload = describe(el); } catch (err) { return; }
    try { window.__crawlerPick(JSON.stringify(payload)); } catch (err) {}
  }

  function onKey(e) {
    if (e.key !== 'Escape') { return; }
    try { window.__crawlerPick(JSON.stringify({ cancelled: true })); } catch (err) {}
  }

  // 初始化脚本在文档刚创建时就执行，此时 documentElement 可能还不存在；
  // 直接 appendChild 会抛异常并让监听器全部失效，所以等 DOM 就绪再挂浮层。
  function boot() {
    if (window.__crawlerPickerMounted) { return; }
    if (!document.documentElement) { setTimeout(boot, 30); return; }
    // iframe 里的元素选择器在主页面不生效，不在这里挂浮层
    if (window.top !== window.self) { return; }
    window.__crawlerPickerMounted = true;

    document.documentElement.appendChild(style);

    bar = document.createElement('div');
    bar.id = '__crawler_pick_bar';
    bar.innerHTML = '<b>点选模式</b>点击页面元素生成选择器 · Esc 退出 · 可直接在地址栏换页';
    document.documentElement.appendChild(bar);

    box = document.createElement('div');
    box.id = '__crawler_pick_box';
    document.documentElement.appendChild(box);

    tip = document.createElement('div');
    tip.id = '__crawler_pick_tip';
    document.documentElement.appendChild(tip);

    document.addEventListener('mousemove', onMove, true);
    document.addEventListener('click', onClick, true);
    document.addEventListener('auxclick', onClick, true);
    document.addEventListener('keydown', onKey, true);
    window.addEventListener('scroll', hide, true);
  }

  boot();
})();
"""


class PickerError(RuntimeError):
    """点选前置条件不满足（缺依赖 / 浏览器起不来），消息直接展示给用户。"""


@dataclass
class PickResult:
    selector: str = ""
    absolute: str = ""
    relative: str = ""
    count: int = 0
    tag: str = ""
    sample: str = ""
    in_iframe: bool = False


def _decode_binding(payload: str) -> dict:
    try:
        data = json.loads(payload)
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def run_picker(
    url: str,
    container: str,
    sink: "queue.Queue[tuple]",
    cancel: threading.Event,
    timeout: float = DEFAULT_TIMEOUT,
    mode: str = "unique",
) -> None:
    """在后台线程里跑完整的点选会话；结果通过 sink 队列交给界面线程。

    消息类型：
    * ``("ready", None)``      页面已打开
    * ``("pick", dict)``       点到了一个元素（可能多次）
    * ``("cancel_button", None)`` 页面里的 Esc
    * ``("closed", reason)``   浏览器被用户关掉
    * ``("timeout", None)``    超时
    * ``("error", message)``   启动 / 打开失败
    """
    browser = CDPBrowser(headless=False, width=1360, height=900, timeout=30.0)
    try:
        browser.start()
    except BrowserError as exc:
        raise PickerError(
            "没能启动浏览器。\n\n"
            "点选需要系统安装 Microsoft Edge 或 Google Chrome"
            "（Windows 11 自带 Edge），也可以用环境变量 "
            "WEBCRAWLER_BROWSER 指定浏览器路径。\n\n"
            f"详细原因：{exc}"
        ) from exc

    try:
        assert browser.session is not None

        def on_binding(params: dict) -> None:
            if params.get("name") != "__crawlerPick":
                return
            payload = _decode_binding(str(params.get("payload") or ""))
            if payload.get("cancelled"):
                sink.put(("cancel_button", None))
            elif payload:
                sink.put(("pick", payload))

        browser.session.on("Runtime.bindingCalled", on_binding)
        browser.add_binding("__crawlerPick")
        browser.add_init_script(
            _themed_picker_js(
                PICKER_JS.replace("__CONTAINER__", json.dumps(container or "")).replace(
                    "__MODE__", json.dumps(mode)
                )
            )
        )

        try:
            browser.navigate(url, wait_until="domcontentloaded", timeout=45.0)
        except BrowserTimeout:
            # 页面慢但结构已经能点了，不必因此中断
            pass
        except BrowserError as exc:
            sink.put(("error", f"打开页面失败：{exc}"))
            return

        sink.put(("ready", None))
        deadline = time.time() + timeout
        while not cancel.is_set() and time.time() < deadline:
            if not browser.is_alive():
                sink.put(("closed", "浏览器已关闭"))
                return
            try:
                browser.session.pump(0.2)
            except BrowserError:
                sink.put(("closed", "浏览器已关闭"))
                return
        if cancel.is_set():
            sink.put(("closed", ""))
        else:
            sink.put(("timeout", None))
    finally:
        browser.close()


class PickerDialog(tk.Toplevel):
    """点选会话的浮窗：说明操作、实时显示选择器，关掉它即结束浏览器会话。"""

    def __init__(
        self,
        master: tk.Misc,
        *,
        url: str,
        container: str,
        on_pick: Callable[[PickResult], None],
        title: str = "点选选择器",
        note: str = "",
        mode: str = "unique",
    ) -> None:
        super().__init__(master)
        self.on_pick = on_pick
        self.url = url
        self.container = container
        self.note = note
        self.mode = mode
        self.queue: "queue.Queue[tuple]" = queue.Queue()
        self.cancel_event = threading.Event()
        self._closed = False

        self.title(title)
        self.configure(bg=BG)
        self.geometry("520x248")
        self.resizable(False, False)
        self.transient(master.winfo_toplevel())
        self.grab_set()
        style_window(self)

        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="both", expand=True, padx=DIALOG_X, pady=DIALOG_Y)

        wrap = card(outer)
        wrap.pack(fill="both", expand=True)
        inner = tk.Frame(wrap, bg=CARD)
        inner.pack(fill="both", expand=True, padx=16, pady=14)

        section_label(inner, "在浏览器里点选", "PICKER").pack(anchor="w")
        tk.Label(
            inner,
            text="把鼠标移到要抓的元素上，点击就生成 CSS 选择器并填回表单。",
            font=FONT_SMALL,
            fg=TEXT,
            bg=CARD,
            anchor="w",
            wraplength=440,
            justify="left",
        ).pack(fill="x", pady=(8, 2))
        tk.Label(
            inner,
            text=(
                self.note
                or (
                    "容器请点列表里任意一条：会保留所有条目共有的写法。"
                    if mode == "pattern"
                    else (
                        "列表字段会生成相对容器的短选择器；也可以继续点别的元素换一个。"
                        if container
                        else "当前没有容器选择器，这次生成的是全页选择器。"
                    )
                )
            ),
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
            anchor="w",
            wraplength=440,
            justify="left",
        ).pack(fill="x")

        self.status_var = tk.StringVar(value="正在启动浏览器…")
        tk.Label(
            inner,
            textvariable=self.status_var,
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            anchor="w",
            wraplength=440,
            justify="left",
        ).pack(fill="x", pady=(10, 0))

        self.result_var = tk.StringVar(value="")
        tk.Label(
            inner,
            textvariable=self.result_var,
            font=FONT_MONO,
            fg=TEXT,
            bg=CARD,
            anchor="w",
            wraplength=440,
            justify="left",
        ).pack(fill="x", pady=(6, 0))

        buttons = tk.Frame(outer, bg=BG)
        buttons.pack(fill="x", pady=(GAP, 0))
        primary_button(buttons, "完成", self._finish).pack(side="right")
        secondary_button(buttons, "取消", self._finish).pack(side="right", padx=(0, 8))

        self.protocol("WM_DELETE_WINDOW", self._finish)
        self.bind("<Escape>", lambda _e: self._finish())
        self.after(30, self._center)
        animate_window(self)
        self.after(120, self._poll)

        threading.Thread(target=self._worker, daemon=True).start()

    # ----- 后台线程 -----

    def _worker(self) -> None:
        try:
            run_picker(
                self.url,
                self.container,
                self.queue,
                self.cancel_event,
                mode=self.mode,
            )
        except PickerError as exc:
            self.queue.put(("error", str(exc)))
        except Exception as exc:  # noqa: BLE001 - 未预期错误也要显示出来
            self.queue.put(("error", f"点选出错：{exc}"))

    # ----- 界面线程 -----

    def _poll(self) -> None:
        if self._closed:
            return
        try:
            kind, payload = self.queue.get_nowait()
        except queue.Empty:
            self.after(120, self._poll)
            return

        if kind == "ready":
            self.status_var.set("浏览器已打开，点击页面上的元素即可")
        elif kind == "pick":
            self._apply(payload)
        elif kind == "cancel_button":
            self._finish()
            return
        elif kind == "closed":
            self._finish()
            return
        elif kind == "timeout":
            self.status_var.set("点选超时，已关闭浏览器")
            self.after(900, self._finish)
            return
        elif kind == "error":
            messagebox.showerror("无法点选", str(payload), parent=self)
            self._finish()
            return

        self.after(120, self._poll)

    def _apply(self, payload: dict) -> None:
        if not isinstance(payload, dict):
            return
        if payload.get("in_iframe"):
            self.status_var.set("iframe 里的元素暂不支持，请在主页面点选")
            return
        if payload.get("warning") == "no_pattern":
            self.status_var.set("没找到重复结构：点列表里的整条数据，别点空白处")
            return
        selector = str(payload.get("selector") or "").strip()
        if not selector:
            self.status_var.set("没识别出选择器，换个元素再试")
            return
        result = PickResult(
            selector=selector,
            absolute=str(payload.get("absolute") or ""),
            relative=str(payload.get("relative") or ""),
            count=int(payload.get("count") or 0),
            tag=str(payload.get("tag") or ""),
            sample=str(payload.get("sample") or ""),
        )
        self.on_pick(result)
        self.result_var.set(result.selector)
        parts = [f"命中 {result.count} 处"]
        if result.sample:
            parts.append(f"样例：{result.sample}")
        if result.absolute and result.absolute != result.selector:
            parts.append(f"全页写法：{result.absolute}")
        self.status_var.set("已填回表单 · " + " · ".join(parts))

    def _finish(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.cancel_event.set()
        try:
            self.grab_release()
        except tk.TclError:
            pass
        self.destroy()

    def _center(self) -> None:
        try:
            self.update_idletasks()
            w, h = self.winfo_width(), self.winfo_height()
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            self.geometry(f"+{(sw - w) // 2}+{(sh - h) // 3}")
        except tk.TclError:
            pass
