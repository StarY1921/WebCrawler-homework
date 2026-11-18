"""离线示例站点：在本机起一个只读小服务，演示整条抓取链路。

用途只有一个：第一次打开界面时，点「试跑示例」就能看到真实抓取、解析、
预览与落盘，不需要联网，也不需要先配置站点。

服务只监听 127.0.0.1、只响应 GET 的示例页与 robots.txt（返回 404），
进程退出或调用 ``close()`` 即停止。
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .config import FieldRule, ListRule, SiteConfig

DEMO_KEY = "demo_local"
DEMO_PATH = "/demo.html"
DEMO_JSON_KEY = "demo_json"
DEMO_JSON_PATH = "/api/list"

_JSON_ITEMS = [
    {"id": "1", "title": "离线示例一", "owner": {"name": "UP-A"}, "stat": {"view": 1200}},
    {"id": "2", "title": "离线示例二", "owner": {"name": "UP-B"}, "stat": {"view": 860}},
    {"id": "3", "title": "离线示例三", "owner": {"name": "UP-C"}, "stat": {"view": 430}},
    {"id": "4", "title": "离线示例四", "owner": {"name": "UP-D"}, "stat": {"view": 210}},
]


def make_demo_site(url: str) -> SiteConfig:
    """把离线示例包装成普通站点配置，走和正式站点完全一样的抓取链路。"""
    return SiteConfig(
        key=DEMO_KEY,
        name="本地示例（离线）",
        start_urls=[url],
        list_rule=ListRule(
            container="div.quote",
            fields={
                "text": FieldRule("span.text"),
                "author": FieldRule("small.author"),
                "tags": FieldRule("div.tags a.tag", multiple=True),
            },
        ),
        output="data/demo_local",
        unique_by=["text"],
        max_pages=1,
        delay=0.0,
        jitter=0.0,
        timeout=5.0,
        retries=0,
    )


def make_demo_json_site(url: str) -> SiteConfig:
    """同一台本机服务上的 JSON 接口示例，用来演示 source: json。"""
    return SiteConfig(
        key=DEMO_JSON_KEY,
        name="本地示例（JSON 接口）",
        start_urls=[url],
        list_rule=ListRule(
            container="data.list",
            fields={
                "id": FieldRule("id"),
                "title": FieldRule("title"),
                "author": FieldRule("owner.name"),
                "play": FieldRule("stat.view"),
            },
        ),
        source="json",
        output="data/demo_json",
        unique_by=["id"],
        max_pages=1,
        delay=0.0,
        jitter=0.0,
        timeout=5.0,
        retries=0,
    )


class DemoServer:
    """单文件本地服务；端口由系统分配，避免和用户已有服务冲突。"""

    def __init__(self, html_path: Path) -> None:
        html = Path(html_path).read_bytes()
        json_body = json.dumps(
            {"code": 0, "data": {"list": _JSON_ITEMS}}, ensure_ascii=False
        ).encode("utf-8")

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
                if self.path in ("/", DEMO_PATH):
                    body = html
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if self.path == DEMO_JSON_PATH:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(json_body)))
                    self.end_headers()
                    self.wfile.write(json_body)
                    return
                # 不提供目录列表；robots.txt 返回 404，抓取端按「无规则」放行
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *args) -> None:  # noqa: D401 - 静默访问日志
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(
            target=self._server.serve_forever, daemon=True
        )
        self._thread.start()

    @property
    def url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}{DEMO_PATH}"

    @property
    def json_url(self) -> str:
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}{DEMO_JSON_PATH}"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)

    def __enter__(self) -> "DemoServer":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()
