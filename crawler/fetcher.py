"""抓取层：负责"把网页拿回来"，并处理所有和网络相关的脏活。

这里集中解决四类问题，让上层（spider/parser）完全不用关心网络细节：

1. 重试：连接抖动、429、5xx 自动退避重试；
2. 限速：同一域名两次请求之间强制间隔 + 随机抖动，既礼貌又不容易被判定为机器；
3. robots.txt：默认遵守，抓到不允许的路径直接抛错而不是偷偷绕过；
4. 编码：中文站常见的 GBK/GB18030 自动探测，避免整页乱码。

JS 渲染走系统 Edge / Chrome 的 DevTools 协议（见 cdp.py）：只有站点配置了
render: true 才会启动浏览器，缺少浏览器时给出明确提示，而不是抓取中途崩溃。
"""

from __future__ import annotations

import logging
import random
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Tuple, Union
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from requests.adapters import HTTPAdapter

from .config import DEFAULT_USER_AGENTS, HEADER_PRESETS, SiteConfig
from .http_cache import HttpCache, cache_path_for
from .site_pack import MAX_FILE_BYTES, SitePackError, locate_fixture, resolve_fixtures_spec
from .cdp import BrowserError, BrowserTimeout, CDPBrowser
from .login import (
    cookie_dict_from_data,
    read_state_data,
    save_storage_state,
)
from . import bilibili

# UA 池轮换时顺带变化的常用请求头取值；只做常见浏览器的正常取值，不伪造 TLS 指纹
_ACCEPT_LANGUAGES = (
    "zh-CN,zh;q=0.9,en;q=0.8",
    "zh-CN,zh;q=0.9",
    "en-US,en;q=0.9,zh-CN;q=0.8",
)

# 重试策略：429 与常见 5xx 按指数退避，优先遵守 Retry-After
_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
_RETRY_BACKOFF = 0.8
_RETRY_AFTER_LIMIT = 60.0


class FetchError(RuntimeError):
    """抓取失败（网络错误、HTTP 4xx/5xx、robots 禁止、渲染失败）。"""


@dataclass
class Response:
    """对 requests.Response 的最小封装，只保留上层真正需要的字段。"""

    url: str
    status: int
    text: str
    encoding: Optional[str] = None


def _fixture_content_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".json":
        return "application/json; charset=utf-8"
    if suffix in {".html", ".htm"}:
        return "text/html; charset=utf-8"
    if suffix == ".xml":
        return "application/xml; charset=utf-8"
    return "text/plain; charset=utf-8"


class Fetcher:
    """按站点配置抓取 URL。详情页并发时会从多个线程调用，内部状态均已加锁。"""

    def __init__(
        self,
        site: SiteConfig,
        *,
        respect_robots: Optional[bool] = None,
        user_agent: Optional[str] = None,
        logger: Optional[logging.Logger] = None,
        proxy: Optional[str] = None,
        user_agents: Optional[list[str]] = None,
        proxies: Optional[list[str]] = None,
        cookie: Optional[str] = None,
        storage_state: Union[str, Path, None] = None,
        fallback_states: Optional[list[str]] = None,
        use_cache: bool = False,
        cache_path: Union[str, Path, None] = None,
    ) -> None:
        self.site = site
        self.logger = logger or logging.getLogger(__name__)

        # 命令行可以覆盖配置：--no-robots / --user-agent
        self.respect_robots = site.respect_robots if respect_robots is None else respect_robots
        if not self.respect_robots:
            self.logger.warning("robots.txt 检查已关闭，请确认有权抓取：%s", site.name)

        # 显式指定单个 UA 时保持固定；只配了 UA 池时按请求轮换。
        explicit_agent = user_agent or site.user_agent
        pool_agents = [
            item.strip()
            for item in (user_agents or site.user_agents or [])
            if item.strip()
        ]
        if explicit_agent:
            self._agent_pool = [explicit_agent]
            self._rotate_agents = False
            self.user_agent = explicit_agent
        else:
            self._agent_pool = pool_agents or list(DEFAULT_USER_AGENTS)
            self._rotate_agents = bool(pool_agents)
            self.user_agent = random.choice(self._agent_pool)

        # 代理池按请求轮换；只有一个代理时行为与原来的 proxy 参数一致。
        pool_proxies = [item.strip() for item in (proxies or []) if item.strip()]
        single_proxy = (proxy or "").strip()
        if single_proxy and single_proxy not in pool_proxies:
            pool_proxies.insert(0, single_proxy)
        self._proxies = pool_proxies
        self._proxy_index = 0
        self.proxy = self._proxies[0] if self._proxies else None
        if len(self._proxies) > 1:
            self.logger.info("代理池：%d 个，按请求轮换", len(self._proxies))
        if self._rotate_agents:
            self.logger.info("UA 池：%d 个，按请求轮换", len(self._agent_pool))

        # 主线程使用 session 本身；详情并发线程各自复制一份会话，
        # requests.Session 的 headers/cookies 不保证线程安全。
        self.session = requests.Session()
        if self.proxy:
            self.session.proxies.update({"http": self.proxy, "https": self.proxy})

        # 重试放在 _get_static 的循环里，让每次重试都经过限速并重新选代理；
        # adapter 自身不再自动重试，避免绕过 _throttle。
        adapter = HTTPAdapter(pool_connections=4, pool_maxsize=4)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)

        headers = dict(HEADER_PRESETS.get(self.site.header_preset, {}))
        headers.update(site.headers)
        headers["User-Agent"] = self.user_agent
        if cookie:
            headers["Cookie"] = cookie
        self._explicit_cookie = str(headers.get("Cookie", "") or "")

        # 登录态：crawler login 保存的 storage_state。普通 HTTP 请求只取 Cookie，
        # render 时整份交给 CDP（Cookie + localStorage 一起恢复）。
        state = storage_state or site.storage_state
        self._storage_state: Optional[str] = None
        self._storage_state_data: Optional[Dict] = None
        self._fallback_states = [str(item) for item in (fallback_states or []) if item]
        self._account_index = 0
        if state:
            state_path = Path(str(state)).expanduser()
            if state_path.is_file():
                host = urlparse(site.entry_url).hostname or ""
                try:
                    state_data = read_state_data(state_path)
                except ValueError as exc:
                    self.logger.warning("登录态读取失败：%s", exc)
                    state_data = None
                if state_data is not None:
                    self._storage_state_data = state_data
                    self._storage_state = str(state_path)
                    extra = cookie_dict_from_data(state_data, host)
                    if extra:
                        headers["Cookie"] = bilibili.merge_cookie_header(
                            headers.get("Cookie", ""), extra
                        )
                        self.logger.info(
                            "已加载登录态 %s（%d 条 Cookie）", state_path, len(extra)
                        )
            else:
                self.logger.warning(
                    "登录态文件不存在：%s；先运行 crawler login 或检查 storage_state",
                    state_path,
                )
        self._login_expired_noted = False
        # 登录态自动回写：站点在响应里刷新 Cookie 时，一轮结束后存回 state
        self._state_origins: list[dict] = []
        self._state_original: list[dict] = []
        self._state_persisted = False
        if self._storage_state_data is not None:
            self._state_origins = list(self._storage_state_data.get("origins") or [])
            self._state_original = list(self._storage_state_data.get("cookies") or [])

        self.session.headers.update(headers)

        self._base_headers = dict(self.session.headers)
        self._base_proxies = dict(self.session.proxies)
        self._sessions = [self.session]
        self._session_lock = threading.Lock()
        self._local = threading.local()
        self._local.session = self.session

        # 每个线程各自记录基础间隔；robots 的 Crawl-delay 则是全局限速，
        # 这样并发只重叠网络等待时间，不会突破站点明确要求的抓取频率。
        self._throttle_lock = threading.Lock()
        self._crawl_next: Dict[str, float] = {}   # host -> 下一次允许请求的 monotonic 时间
        # strict_delay：同域名全局排队，并发时也不会把 delay 拆成 N 份
        self._strict_last: Dict[str, float] = {}
        self._proxy_lock = threading.Lock()
        self._robots_lock = threading.RLock()
        self._cache_lock = threading.Lock()
        self._render_lock = threading.Lock()

        self._crawl_delay: Dict[str, float] = {}    # host -> robots 的 Crawl-delay
        self._robots: Dict[str, Optional[RobotFileParser]] = {}  # host -> 解析结果

        # B 站匿名 Cookie：首次访问 api.bilibili.com 前自动获取 buvid3/buvid4，
        # 避免依赖 sites.yaml 里写死的、会过期的 Cookie。
        self._bili_lock = threading.Lock()
        self._bili_ready = False
        # 风控观测：这一轮触发了几次、刷新了几次 Cookie
        self._risk_lock = threading.Lock()
        self.risk_hits = 0
        self.cookie_refreshes = 0
        self.risk_notes: list[str] = []

        # 304 缓存：命中时复用上次正文，只传验证器请求头，省流量也更快
        self.cache_hits = 0
        self._cache: Optional[HttpCache] = None
        if use_cache:
            self._cache = HttpCache(cache_path or cache_path_for(site.output))

        # 浏览器对象只有 render=True 时才会被创建
        self._browser: Optional[CDPBrowser] = None
        # 站点包：样本目录非空时，页面直接读本地文件，不发网络请求
        self._fixture_root = resolve_fixtures_spec(site.fixtures or "")
        self._fixture_noted = False

    # ------------------------------------------------------------------
    # 对外接口
    # ------------------------------------------------------------------

    def get(self, url: str) -> Response:
        """抓一个 URL。失败抛 FetchError，调用方决定是跳过还是终止。"""
        return self.request(url)

    def get_detail(self, url: str) -> Response:
        """抓详情页：渲染后执行 detail_actions，而不是列表页的 actions。"""
        return self.request(url, phase="detail")

    def download_to(
        self,
        url: str,
        target: Path,
        *,
        max_size: int = 20 * 1024 * 1024,
        resume: bool = True,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        """把 URL 下载到 target，支持断点续传（``.part`` + Range）。

        返回 {"size", "content_type", "disposition", "resumed"}；
        超过 ``max_size`` 抛 FetchError。写入用 ``target.part`` 中转，
        中途失败留下的 part 下次可以按 Range 续传。
        """
        fixture = self._read_fixture(url)
        if fixture is not None:
            data, content_type = fixture
            if max_size and len(data) > max_size:
                raise FetchError(f"文件超过 {max_size // 1024} KB 上限：{url}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            return {
                "size": len(data),
                "content_type": content_type,
                "disposition": "",
                "resumed": False,
            }
        if self.respect_robots and not self._allowed(url):
            raise FetchError(f"robots.txt 不允许下载：{url}")
        self._throttle(url)
        session = self._session_for_thread()
        part = target.with_name(target.name + ".part")
        offset = 0
        if resume and part.is_file():
            try:
                offset = part.stat().st_size
            except OSError:
                offset = 0
        headers = dict(self._request_headers() or {})
        if offset > 0:
            headers["Range"] = f"bytes={offset}-"
        timeout_value = max(5.0, float(timeout if timeout is not None else self.site.timeout))
        try:
            with session.get(
                url,
                timeout=timeout_value,
                stream=True,
                headers=headers or None,
                allow_redirects=True,
            ) as resp:
                if resp.status_code >= 400:
                    raise FetchError(f"下载失败 HTTP {resp.status_code}：{url}")
                resumed = offset > 0 and resp.status_code == 206
                mode = "ab" if resumed else "wb"
                if offset > 0 and not resumed:
                    offset = 0  # 服务器不支持 Range，从头写
                total = 0
                target.parent.mkdir(parents=True, exist_ok=True)
                with part.open(mode) as handle:
                    for chunk in resp.iter_content(chunk_size=64 * 1024):
                        if not chunk:
                            continue
                        total += len(chunk)
                        if max_size and total + offset > max_size:
                            raise FetchError(
                                f"文件超过 {max_size // 1024} KB 上限：{url}"
                            )
                        handle.write(chunk)
                part.replace(target)
                return {
                    "size": offset + total,
                    "content_type": str(resp.headers.get("Content-Type", "") or ""),
                    "disposition": str(
                        resp.headers.get("Content-Disposition", "") or ""
                    ),
                    "resumed": resumed,
                }
        except requests.exceptions.RequestException as exc:
            raise FetchError(f"下载失败 {url}：{exc}") from exc

    def get_bytes(
        self,
        url: str,
        *,
        max_size: int = 20 * 1024 * 1024,
        timeout: Optional[float] = None,
    ) -> Tuple[bytes, str, str]:
        """下载二进制内容（附件 / 图片），返回 (数据, Content-Type, Content-Disposition)。

        走与抓取相同的 UA / 代理 / 登录态与限速；超过 ``max_size`` 直接抛错，
        避免误下几百 MB 的视频。
        """
        fixture = self._read_fixture(url)
        if fixture is not None:
            data, content_type = fixture
            if max_size and len(data) > max_size:
                raise FetchError(f"文件超过 {max_size // 1024} KB 上限：{url}")
            return data, content_type, ""
        if self.respect_robots and not self._allowed(url):
            raise FetchError(f"robots.txt 不允许下载：{url}")
        self._throttle(url)
        session = self._session_for_thread()
        request_headers = self._request_headers() or None
        timeout_value = float(timeout if timeout is not None else self.site.timeout)
        try:
            with session.get(
                url,
                timeout=max(5.0, timeout_value),
                stream=True,
                headers=request_headers,
                allow_redirects=True,
            ) as resp:
                if resp.status_code >= 400:
                    raise FetchError(f"下载失败 HTTP {resp.status_code}：{url}")
                chunks: list[bytes] = []
                total = 0
                for chunk in resp.iter_content(chunk_size=64 * 1024):
                    if not chunk:
                        continue
                    total += len(chunk)
                    if max_size and total > max_size:
                        raise FetchError(
                            f"文件超过 {max_size // 1024} KB 上限：{url}"
                        )
                    chunks.append(chunk)
                return (
                    b"".join(chunks),
                    str(resp.headers.get("Content-Type", "") or ""),
                    str(resp.headers.get("Content-Disposition", "") or ""),
                )
        except requests.exceptions.RequestException as exc:
            raise FetchError(f"下载失败 {url}：{exc}") from exc

    def _read_fixture(self, url: str) -> Optional[Tuple[bytes, str]]:
        """配置了样本目录时读本地文件。未配置返回 None；缺文件抛 FetchError，不访问网络。"""
        root = self._fixture_root
        if not root:
            return None
        directory = Path(root)
        if not directory.is_dir():
            raise FetchError(f"离线样本目录不存在：{directory}")
        try:
            path = locate_fixture(directory, url)
            data = path.read_bytes()
        except SitePackError as exc:
            raise FetchError(str(exc)) from exc
        except OSError as exc:
            raise FetchError(f"读取离线样本失败：{exc}") from exc
        if len(data) > MAX_FILE_BYTES:
            raise FetchError(
                f"离线样本超过 {MAX_FILE_BYTES // (1024 * 1024)} MB：{path.name}"
            )
        if not self._fixture_noted:
            self.logger.info("离线样本：%s（不访问网络）", directory)
            self._fixture_noted = True
        return data, _fixture_content_type(path)

    def _response_from_fixture(self, url: str) -> Optional[Response]:
        fixture = self._read_fixture(url)
        if fixture is None:
            return None
        data, _content_type = fixture
        encoding = self.site.encoding or "utf-8"
        codec = "utf-8-sig" if encoding.lower().replace("_", "-") in {"utf-8", "utf8"} else encoding
        try:
            text = data.decode(codec)
        except UnicodeDecodeError as exc:
            raise FetchError(f"离线样本无法按 {encoding} 解码：{url}（{exc}）") from exc
        return Response(url=url, status=200, text=text, encoding=encoding)

    def request(
        self,
        url: str,
        *,
        method: str = "GET",
        json_body: Optional[Dict[str, Any]] = None,
        form: Optional[Dict[str, Any]] = None,
        phase: str = "list",
    ) -> Response:
        """按站点配置发请求；POST 支持 JSON 或表单请求体。

        浏览器渲染只对 GET 有意义；POST 与 render 同时出现时在加载配置阶段
        就会被拦下，这里再兜一层，避免调用方绕开配置直接调用。
        ``phase`` 决定渲染后跑哪组页面动作：列表页用 actions，详情页用
        detail_actions。
        """
        verb = str(method or "GET").strip().upper()
        if verb not in ("GET", "POST"):
            raise FetchError(f"不支持的请求方法：{verb}（只支持 GET / POST）")
        served = self._response_from_fixture(url)
        if served is not None:
            return served
        if self.site.render:
            if verb != "GET":
                raise FetchError("POST 请求不能与 render: true 同时使用")
            # 浏览器的一个页面同一时间只能处理一个导航；即使上层误传并发也只跑一个。
            with self._render_lock:
                if self.respect_robots and not self._allowed(url):
                    raise FetchError(f"robots.txt 不允许抓取：{url}")
                self._throttle(url)
                actions = (
                    self.site.detail_actions
                    if str(phase).lower() == "detail"
                    else self.site.actions
                )
                return self._get_rendered(url, actions=actions)
        return self._get_static(
            url, method=verb, json_body=json_body, form=form
        )

    def _session_for_thread(self) -> requests.Session:
        """每个线程一份 Session；主线程直接用构造时创建的那份。"""
        session = getattr(self._local, "session", None)
        if session is not None:
            return session
        session = requests.Session()
        session.headers.update(self._base_headers)
        session.proxies.update(self._base_proxies)
        session.max_redirects = self.session.max_redirects
        adapter = HTTPAdapter(pool_connections=4, pool_maxsize=4)
        session.mount("http://", adapter)
        session.mount("https://", adapter)
        self._local.session = session
        with self._session_lock:
            self._sessions.append(session)
        return session

    def _request_headers(self) -> Optional[Dict[str, str]]:
        """配了 UA 池时，每次请求换一个 UA 和常用语言头；否则沿用会话头。"""
        if not self._rotate_agents:
            return None
        headers = {"User-Agent": random.choice(self._agent_pool)}
        if not any(key.lower() == "accept-language" for key in self.site.headers):
            headers["Accept-Language"] = random.choice(_ACCEPT_LANGUAGES)
        return headers

    # ------------------------------------------------------------------
    # B 站匿名会话
    # ------------------------------------------------------------------

    def _is_bilibili(self, url: str) -> bool:
        return bilibili.is_bilibili_url(url)

    def _ensure_bilibili_session(self, url: str) -> None:
        """第一次访问 B 站时补上匿名 buvid Cookie；只做一次。"""
        if not self._is_bilibili(url) or self._bili_ready:
            return
        # 用户自己配了带 buvid3 的 Cookie：直接复用，省掉一次 finger/spi 请求
        if bilibili.has_cookie(self._base_headers.get("Cookie", ""), "buvid3"):
            self._bili_ready = True
            return
        with self._bili_lock:
            if self._bili_ready:
                return
            self._bili_ready = True
            cookies = bilibili.fetch_anonymous_cookies(
                self._session_for_thread().get,
                timeout=min(10.0, max(5.0, float(self.site.timeout))),
            )
            if cookies:
                merged = bilibili.merge_cookie_header(
                    self._base_headers.get("Cookie", ""), cookies
                )
                self._apply_cookie_header(merged)
                self.logger.info("B站：已自动获取匿名 Cookie（buvid3 / buvid4）")
            else:
                self.logger.warning(
                    "B站：匿名 Cookie 获取失败，接口可能返回 -352；可稍后重试"
                )

    def _refresh_bilibili_cookies(self) -> None:
        """风控后刷新 buvid；失败只告警，继续走重试流程。"""
        with self._bili_lock:
            cookies = bilibili.fetch_anonymous_cookies(
                self._session_for_thread().get,
                timeout=min(10.0, max(5.0, float(self.site.timeout))),
            )
            if not cookies:
                return
            refreshed = bilibili.replace_cookie_values(
                self._base_headers.get("Cookie", ""), cookies
            )
            self._apply_cookie_header(refreshed)
            with self._risk_lock:
                self.cookie_refreshes += 1

    def _apply_cookie_header(self, value: str) -> None:
        """把 Cookie 头同步到主会话和所有并发线程的会话。"""
        self._base_headers["Cookie"] = value
        with self._session_lock:
            sessions = list(self._sessions)
        for session in sessions:
            session.headers["Cookie"] = value

    def _activate_state(self, path: str) -> bool:
        """切换到另一个账号的登录态；成功返回 True。"""
        state_path = Path(path).expanduser()
        if not state_path.is_file():
            return False
        try:
            data = read_state_data(state_path)
        except ValueError as exc:
            self.logger.warning("备用账号登录态读取失败：%s", exc)
            return False
        host = urlparse(self.site.entry_url).hostname or ""
        extra = cookie_dict_from_data(data, host)
        header = bilibili.merge_cookie_header(self._explicit_cookie, extra)
        self._apply_cookie_header(header)
        self._storage_state = str(state_path)
        self._storage_state_data = data
        self._state_origins = list(data.get("origins") or [])
        self._state_original = list(data.get("cookies") or [])
        self._login_expired_noted = False
        self._state_persisted = False
        self.logger.info(
            "账号保底：切换到 %s（%d 条 Cookie）", state_path.name, len(extra)
        )
        return True

    def _try_next_account(self) -> bool:
        """当前账号失效时切到下一个备用登录态；没有可用的返回 False。"""
        while self._account_index < len(self._fallback_states):
            path = self._fallback_states[self._account_index]
            self._account_index += 1
            if self._activate_state(path):
                return True
        return False

    def risk_summary(self) -> Optional[Dict[str, object]]:
        """本轮风控统计；没触发过返回 None，方便调用方直接判断。"""
        with self._risk_lock:
            if not self.risk_hits:
                return None
            return {
                "hits": self.risk_hits,
                "refreshes": self.cookie_refreshes,
                "last": self.risk_notes[-1] if self.risk_notes else "",
            }

    def _next_proxy(self) -> Optional[Dict[str, str]]:
        """按请求轮换代理；没有配置代理池时交给会话默认设置。"""
        if not self._proxies:
            return None
        with self._proxy_lock:
            value = self._proxies[self._proxy_index]
            self._proxy_index = (self._proxy_index + 1) % len(self._proxies)
        return {"http": value, "https": value}

    def _get_static(
        self,
        url: str,
        *,
        method: str = "GET",
        json_body: Optional[Dict[str, Any]] = None,
        form: Optional[Dict[str, Any]] = None,
    ) -> Response:
        """静态请求；手动跟随重定向，确保每一跳都检查 robots 和限速。

        GET 才会用条件缓存；POST 不缓存，避免把"提交结果"当成页面正文。
        """
        session = self._session_for_thread()
        current = url
        current_method = method
        current_json = json_body
        current_form = form
        max_redirects = session.max_redirects
        rotation_attempted = False
        for _ in range(max_redirects + 1):
            if self.respect_robots and not self._allowed(current):
                raise FetchError(f"robots.txt 不允许抓取：{current}")
            # 上一次抓到的验证器：有就带上，服务器内容没变会回 304
            cached = (
                self._cache.get(current)
                if self._cache is not None and current_method == "GET"
                else None
            )
            self._ensure_bilibili_session(current)
            attempts = 0
            while True:
                self._throttle(current)
                headers = self._request_headers()
                if cached:
                    headers = dict(headers or {})
                    if cached.get("etag"):
                        headers["If-None-Match"] = cached["etag"]
                    if cached.get("last_modified"):
                        headers["If-Modified-Since"] = cached["last_modified"]
                try:
                    if current_method == "POST":
                        resp = session.post(
                            current,
                            json=current_json,
                            data=current_form,
                            timeout=self.site.timeout,
                            allow_redirects=False,
                            headers=headers,
                            proxies=self._next_proxy(),
                        )
                    else:
                        resp = session.get(
                            current,
                            timeout=self.site.timeout,
                            allow_redirects=False,
                            headers=headers,
                            proxies=self._next_proxy(),
                        )
                except requests.exceptions.SSLError as exc:
                    raise FetchError(
                        f"SSL certificate error {current}: {exc}; "
                        "check system certs / corporate proxy (do not disable verify globally)"
                    ) from exc
                except requests.exceptions.RequestException as exc:
                    if attempts >= self.site.retries:
                        if isinstance(exc, requests.exceptions.Timeout):
                            raise FetchError(
                                f"request timeout ({self.site.timeout}s) {current}: {exc}"
                            ) from exc
                        raise FetchError(f"请求失败 {current}：{exc}") from exc
                    attempts += 1
                    wait = self._retry_delay(None, attempts)
                    self.logger.warning(
                        "请求失败，第 %d/%d 次重试（等待 %.1fs）：%s",
                        attempts, self.site.retries, wait, current,
                    )
                    time.sleep(wait)
                    continue

                if resp.status_code in _RETRY_STATUSES and attempts < self.site.retries:
                    attempts += 1
                    wait = self._retry_delay(resp, attempts)
                    self.logger.warning(
                        "HTTP %s，第 %d/%d 次重试（等待 %.1fs）：%s",
                        resp.status_code, attempts, self.site.retries, wait, current,
                    )
                    time.sleep(wait)
                    continue

                # 账号保底：401/403 先切备用账号，比直接判失败更稳
                if resp.status_code in (401, 403) and not rotation_attempted:
                    rotation_attempted = True
                    if self._try_next_account():
                        attempts = 0
                        continue

                # B 站风控：HTTP 412 或 body 里的 -352 / -403 / -412 / -799。
                # 先尝试换账号，再刷新匿名 Cookie；仍失败就带上可执行提示直接报错。
                if self._is_bilibili(current):
                    risk = bilibili.detect_risk(resp.status_code, resp.text)
                    if risk is not None:
                        with self._risk_lock:
                            self.risk_hits += 1
                            self.risk_notes.append(risk.message)
                            del self.risk_notes[:-5]
                        if risk.retryable and not rotation_attempted:
                            rotation_attempted = True
                            if self._try_next_account():
                                attempts = 0
                                continue
                        if risk.retryable and attempts < max(1, self.site.retries):
                            attempts += 1
                            wait = min(5.0, 1.2 * attempts + random.random())
                            self.logger.warning(
                                "%s，刷新匿名 Cookie 后重试（等待 %.1fs）：%s",
                                risk.message, wait, current,
                            )
                            time.sleep(wait)
                            self._refresh_bilibili_cookies()
                            continue
                        raise FetchError(
                            f"{risk.message}：{current}；{risk.hint}"
                        )
                break

            # 304：正文没变，直接用上次存下来的，省掉整页下载
            if resp.status_code == 304:
                if cached is None:
                    raise FetchError(f"服务器返回 304，但本地没有缓存正文：{current}")
                with self._cache_lock:
                    self.cache_hits += 1
                self.logger.debug("304 复用本地缓存：%s", current)
                return Response(
                    url=resp.url or current,
                    status=200,
                    text=cached.get("body") or "",
                    encoding=cached.get("encoding"),
                )

            if resp.is_redirect:
                location = resp.headers.get("Location")
                if not location:
                    raise FetchError(f"重定向缺少 Location：{current}")
                next_url = urljoin(resp.url, location)
                if next_url == current:
                    raise FetchError(f"重定向循环：{current}")
                if not rotation_attempted and self._looks_like_login(next_url):
                    rotation_attempted = True
                    if self._try_next_account():
                        attempts = 0
                        continue
                self._note_login_expiry(resp.status_code, next_url)
                # 307/308 保留方法与请求体；301/302/303 按浏览器习惯退回 GET
                if resp.status_code not in (307, 308):
                    current_method = "GET"
                    current_json = None
                    current_form = None
                current = next_url
                continue

            if resp.status_code >= 400:
                self._note_login_expiry(resp.status_code, current)
                raise FetchError(f"HTTP {resp.status_code}：{current}")

            encoding = self._pick_encoding(resp)
            resp.encoding = encoding
            if self._cache is not None and current_method == "GET":
                # 只存 200 且带验证器的响应；下次同一 URL 先拿它做条件请求
                self._cache.put(
                    current,
                    etag=resp.headers.get("ETag"),
                    last_modified=resp.headers.get("Last-Modified"),
                    encoding=encoding,
                    body=resp.text,
                )
            return Response(
                url=resp.url, status=resp.status_code, text=resp.text, encoding=encoding
            )

        raise FetchError(f"重定向次数超过 {max_redirects} 次：{url}")

    def _looks_like_login(self, url: str) -> bool:
        path = urlparse(str(url or "")).path.lower()
        return any(
            word in path for word in ("login", "signin", "sign-in", "passport")
        )

    def _note_login_expiry(self, status: int, url: str) -> None:
        """登录态文件在用时，遇到 401/403 或跳登录页就提示重新登录。

        403 也可能是反爬而不是登录过期，所以措辞是“可能”；同一轮只提示一次。
        """
        if not self._storage_state or self._login_expired_noted:
            return
        path = urlparse(url).path.lower()
        looks_like_login = any(
            word in path for word in ("login", "signin", "sign-in", "passport")
        )
        if status in (401, 403) or looks_like_login:
            self._login_expired_noted = True
            self.logger.warning(
                "登录态可能已过期（HTTP %s，%s）；重新运行 crawler login %s 更新 Cookie",
                status,
                url,
                self.site.key,
            )

    def _persist_login_state(self) -> None:
        """把本轮浏览器 / 服务端刷新的 Cookie 合并回 storage_state。

        站点常用“访问即续期”的会话 Cookie：只要定时任务在跑，登录态就会
        自动往后延，不必频繁手动 login。同一轮只在 close 时写一次。
        """
        path = Path(self._storage_state or "")
        now = time.time()
        merged: Dict[tuple, dict] = {}
        for cookie in self._state_original:
            if not isinstance(cookie, dict) or not cookie.get("name"):
                continue
            key = (
                str(cookie.get("name")),
                str(cookie.get("domain") or ""),
                str(cookie.get("path") or "/"),
            )
            merged[key] = dict(cookie)

        for cookie in self.session.cookies:
            expires = cookie.expires
            if expires and float(expires) < now:
                continue
            domain = str(cookie.domain or "")
            cpath = str(cookie.path or "/")
            key = (cookie.name, domain, cpath)
            item = merged.get(key) or {
                "name": cookie.name,
                "domain": domain,
                "path": cpath,
            }
            item["value"] = cookie.value
            item["expires"] = float(expires) if expires else -1
            if cookie.secure:
                item["secure"] = True
            rest = getattr(cookie, "_rest", {}) or {}
            if any(str(name).lower() == "httponly" for name in rest):
                item["httpOnly"] = True
            same_site = next(
                (
                    str(value)
                    for name, value in rest.items()
                    if str(name).lower() == "samesite"
                ),
                "",
            )
            if same_site in ("Strict", "Lax", "None"):
                item["sameSite"] = same_site
            merged[key] = item

        cookies = [
            cookie
            for cookie in merged.values()
            if not (
                isinstance(cookie.get("expires"), (int, float))
                and float(cookie["expires"]) > 0
                and float(cookie["expires"]) < now
            )
        ]

        def signature(items: list[dict]) -> list[tuple]:
            return sorted(
                (
                    str(item.get("name", "")),
                    str(item.get("domain", "")),
                    str(item.get("path", "")),
                    str(item.get("value", "")),
                    str(item.get("expires", "")),
                )
                for item in items
                if isinstance(item, dict)
            )

        if signature(cookies) == signature(self._state_original):
            return
        try:
            count = save_storage_state(path, cookies, self._state_origins)
        except OSError as exc:
            self.logger.warning("登录态自动更新失败：%s（%s）", path, exc)
            return
        self._state_original = cookies
        self.logger.info("登录态已自动更新：%s（%d 条 Cookie）", path, count)

    def close(self) -> None:
        """释放连接池和浏览器资源。务必在抓取结束后调用（或用 with）。"""
        if self._storage_state and not self._state_persisted:
            self._state_persisted = True
            self._persist_login_state()
        with self._session_lock:
            sessions = list(self._sessions)
            self._sessions = []
        for session in sessions:
            try:
                session.close()
            except Exception:  # noqa: BLE001 - 关闭失败不应影响主流程
                pass
        if self._cache is not None:
            self._cache.close()
            self._cache = None
        if self._browser is not None:
            try:
                self._browser.close()
            except Exception:  # noqa: BLE001 - 关闭失败不应影响主流程
                pass
            self._browser = None

    def __enter__(self) -> "Fetcher":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    # ------------------------------------------------------------------
    # 限速
    # ------------------------------------------------------------------

    def _throttle(self, url: str) -> None:
        host = urlparse(url).netloc.lower()
        now = time.monotonic()

        # 基础间隔按线程各自计算：并发 N 时最多 N 路请求同时在途，
        # 每个线程仍按 delay 节流；不并发时与原来的串行行为一致。
        interval = max(0.0, self.site.delay)
        if self.site.jitter > 0:
            interval += random.uniform(0, self.site.jitter)

        if self.site.strict_delay:
            # 全局严格限速：同域名所有线程排队，按 delay 依次放行。
            with self._throttle_lock:
                last = self._strict_last.get(host)
                start_at = now if last is None else max(now, last + interval)
                crawl = self._crawl_delay.get(host, 0.0)
                if crawl > 0:
                    start_at = max(start_at, self._crawl_next.get(host, 0.0))
                    self._crawl_next[host] = start_at + crawl
                self._strict_last[host] = start_at
            wait = start_at - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            return

        last_store = self._thread_last_request()
        last = last_store.get(host)
        start_at = now if last is None else max(now, last + interval)

        # robots 的 Crawl-delay 是站点明确要求的硬下限，必须全局生效：
        # 用 _crawl_next 按 host 预约时间槽，多线程也不能突破。
        with self._throttle_lock:
            crawl = self._crawl_delay.get(host, 0.0)
            if crawl > 0:
                start_at = max(start_at, self._crawl_next.get(host, 0.0))
                self._crawl_next[host] = start_at + crawl

        wait = start_at - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        last_store[host] = time.monotonic()

    def _thread_last_request(self) -> Dict[str, float]:
        """每个线程记住自己上次请求的域名时间；主线程也走这条路径。"""
        store = getattr(self._local, "last_request", None)
        if store is None:
            store = {}
            self._local.last_request = store
        return store

    def _retry_delay(self, response: Optional[requests.Response], attempt: int) -> float:
        """优先尊重 Retry-After，其次按 0.8 × 2^(n-1) 退避；最长等 60 秒。"""
        if response is not None:
            header = response.headers.get("Retry-After", "").strip()
            if header:
                try:
                    return min(max(0.0, float(header)), _RETRY_AFTER_LIMIT)
                except ValueError:
                    pass
        return _RETRY_BACKOFF * (2 ** (attempt - 1))

    # ------------------------------------------------------------------
    # robots.txt
    # ------------------------------------------------------------------

    def _allowed(self, url: str) -> bool:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            return True

        parser = self._robots_for(f"{parsed.scheme}://{parsed.netloc}")
        if parser is None:
            # 取不到 robots.txt 时选择放行并告警：
            # 很多站点根本没有这个文件，直接中止会误伤正常抓取。
            return True

        host = parsed.netloc.lower()
        delay = parser.crawl_delay(self.user_agent)
        if delay is not None:
            with self._throttle_lock:
                self._crawl_delay[host] = max(
                    self._crawl_delay.get(host, 0.0), float(delay)
                )

        allowed = parser.can_fetch(self.user_agent, url)
        if not allowed:
            self.logger.warning("robots.txt 禁止抓取：%s", url)
        return allowed

    def _robots_for(self, root: str) -> Optional[RobotFileParser]:
        # 同一个 host 只抓一次 robots.txt；并发线程在这里排队，
        # 避免多个详情线程同时请求同一份 robots。
        with self._robots_lock:
            if root in self._robots:
                return self._robots[root]

            robots_url = f"{root}/robots.txt"
            parser: Optional[RobotFileParser]
            # Count robots.txt against per-host throttle (politeness)
            self._throttle(robots_url)
            try:
                resp = self._session_for_thread().get(
                    robots_url, timeout=self.site.timeout
                )
                if resp.status_code >= 400:
                    # 404/403 => treat as no rules
                    self.logger.debug(
                        "robots.txt unavailable (HTTP %s), allow by default: %s",
                        resp.status_code,
                        robots_url,
                    )
                    parser = None
                else:
                    parser = RobotFileParser()
                    parser.parse(resp.text.splitlines())
            except requests.RequestException as exc:
                self.logger.debug(
                    "robots.txt unavailable (%s), allow by default: %s", exc, robots_url
                )
                parser = None

            self._robots[root] = parser
            return parser

    # ------------------------------------------------------------------
    # 编码
    # ------------------------------------------------------------------

    def _pick_encoding(self, resp: requests.Response) -> str:
        # 配置里显式指定了编码就优先用它（有些老站响应头写错编码，只能手动纠正）
        if self.site.encoding:
            return self.site.encoding

        content_type = resp.headers.get("Content-Type", "").lower()
        if "charset=" in content_type and resp.encoding:
            return resp.encoding

        # requests 对 text/* 且未声明 charset 的响应会默认 ISO-8859-1，
        # 中文站这样处理几乎必然乱码，所以改用内容探测（chardet/charset_normalizer）。
        return resp.apparent_encoding or "utf-8"

    # ------------------------------------------------------------------
    # JS 渲染
    # ------------------------------------------------------------------

    def _ensure_page(self) -> None:
        if self._browser is not None:
            return

        # 与 requests 分支保持同样的请求身份：补上配置 headers，必要时加载登录态
        extra_headers = {
            key: value
            for key, value in self.site.headers.items()
            if key.lower() != "user-agent"
        }
        if not any(key.lower() == "cookie" for key in extra_headers):
            cookie = self.session.headers.get("Cookie")
            if cookie:
                extra_headers["Cookie"] = cookie

        user_agent = (
            random.choice(self._agent_pool)
            if self._rotate_agents
            else self.user_agent
        )
        self._browser = CDPBrowser(
            headless=True,
            width=1440,
            height=900,
            user_agent=user_agent,
            proxy=self.proxy,
            extra_headers=extra_headers,
            storage_state=self._storage_state,
            storage_state_data=self._storage_state_data,
            timeout=max(10.0, float(self.site.timeout)),
        )

    def _get_rendered(self, url: str, actions: Sequence[Any] = ()) -> Response:
        try:
            self._ensure_page()
        except BrowserError as exc:
            raise FetchError(str(exc)) from exc
        assert self._browser is not None

        try:
            result = self._browser.navigate(
                url,
                wait_until=self.site.wait_until,
                timeout=float(self.site.timeout),
                wait_selector=self.site.wait_selector or "",
                render_wait=self.site.render_wait,
                actions=actions,
                include_frames=self.site.include_frames,
                include_shadow=self.site.include_shadow,
            )
        except BrowserTimeout as exc:
            raise FetchError(f"浏览器渲染超时 {url}：{exc}") from exc
        except BrowserError as exc:
            raise FetchError(f"浏览器渲染失败 {url}：{exc}") from exc

        # 浏览器可能跟随重定向到另一个域名；至少拦下 robots 明确禁止的最终地址
        if (
            self.respect_robots
            and result.url != url
            and not self._allowed(result.url)
        ):
            raise FetchError(f"robots.txt 不允许抓取重定向后的地址：{result.url}")

        if result.status >= 400:
            raise FetchError(f"HTTP {result.status}：{url}")

        return Response(
            url=result.url, status=result.status, text=result.html, encoding="utf-8"
        )
