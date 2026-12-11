"""多容器列表与 POST 请求测试：配置解析 + 本地 HTTP 端到端。"""

from __future__ import annotations

import http.server
import json
import tempfile
import threading
import unittest
from pathlib import Path

import yaml

from crawler.config import ConfigError, load_config
from crawler.fetcher import Fetcher
from crawler.spider import Spider


class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, body: bytes, *, status: int = 200, ctype: str = "text/html"):
        self.send_response(status)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, status: int):
        self.send_response(status)
        self.send_header("Location", "/echo")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        if self.path.startswith("/multi"):
            self._send(
                b"<html><body>"
                b"<div class='pinned'><span>pin</span></div>"
                b"<div class='item'><span>a</span></div>"
                b"<div class='item'><span>b</span></div>"
                b"</body></html>"
            )
            return
        if self.path.startswith("/redir302"):
            self._redirect(302)
            return
        if self.path.startswith("/redir307"):
            self._redirect(307)
            return
        if self.path.startswith("/echo"):
            self._send(
                json.dumps({"method": "GET", "query": self.path}).encode(),
                ctype="application/json",
            )
            return
        self._send(b"<html><body>none</body></html>")

    def do_POST(self):
        # Windows can reset the socket when a handler closes with an unread request body.
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        if self.path.startswith("/redir302"):
            self._redirect(302)
            return
        if self.path.startswith("/redir307"):
            self._redirect(307)
            return
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            payload = {}
        if self.path.startswith("/echo"):
            self._send(
                json.dumps({"method": "POST", "payload": payload}).encode(),
                ctype="application/json",
            )
            return
        if self.path.startswith("/post_cursor"):
            cursor = str(payload.get("cursor", "0"))
            pages = {"0": ("1", "n1"), "n1": ("2", "n2"), "n2": ("3", "")}
            item_id, nxt = pages.get(cursor, ("", ""))
            body = {
                "data": {
                    "items": ([{"id": item_id}] if item_id else []),
                    "next": nxt,
                    "end": not nxt,
                }
            }
            self._send(json.dumps(body).encode(), ctype="application/json")
            return
        page = payload.get("page")
        item = {"id": str(page), "q": payload.get("q", "")}
        self._send(
            json.dumps({"data": {"list": [item]}}).encode(),
            ctype="application/json",
        )


class _ServerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _load(self, site: dict, name: str = "demo"):
        config = self.root / f"{name}.yaml"
        config.write_text(
            yaml.safe_dump(
                {
                    "defaults": {
                        "delay": 0,
                        "jitter": 0,
                        "timeout": 5,
                        "retries": 0,
                        "respect_robots": False,
                    },
                    "sites": {name: site},
                },
                allow_unicode=True,
            ),
            encoding="utf-8",
        )
        return load_config(config).get(name)

    def _crawl(self, site):
        rows = []
        with Fetcher(site) as fetcher:
            stats = Spider(site, fetcher, lambda item: rows.append(item) or True).run()
        return rows, stats


class MultiContainerTest(_ServerCase):
    def test_html_containers_merge_in_order(self):
        site = self._load(
            {
                "start_urls": [f"{self.base}/multi"],
                "list": {
                    "containers": ["div.item", "div.pinned"],
                    "fields": {"text": "span"},
                },
                "output": "unused",
            }
        )
        self.assertEqual(
            site.list_rule.all_containers, ["div.item", "div.pinned"]
        )
        rows, stats = self._crawl(site)
        self.assertEqual([row["text"] for row in rows], ["a", "b", "pin"])
        self.assertEqual(stats.pages, 1)

    def test_json_containers_dedupe(self):
        site = self._load(
            {
                "source": "json",
                "start_urls": [f"{self.base}/json"],
                "list": {
                    "containers": ["data.list", "data.extra"],
                    "fields": {"id": "id"},
                },
                "output": "unused",
            },
            "json_demo",
        )
        from crawler.parser import extract_items_json

        payload = {
            "data": {
                "list": [{"id": "1"}, {"id": "2"}],
                "extra": [{"id": "2"}, {"id": "3"}],
            }
        }
        rows = extract_items_json(payload, site)
        self.assertEqual([row["id"] for row in rows], ["1", "2", "3"])

    def test_config_rejects_both_container_forms(self):
        with self.assertRaises(ConfigError):
            self._load(
                {
                    "start_urls": [f"{self.base}/multi"],
                    "list": {
                        "container": "div.item",
                        "containers": ["div.pinned"],
                        "fields": {"text": "text"},
                    },
                    "output": "unused",
                },
                "bad",
            )


class PostRequestTest(_ServerCase):
    def test_post_json_page_pagination(self):
        site = self._load(
            {
                "source": "json",
                "start_urls": [f"{self.base}/post"],
                "request": {
                    "method": "POST",
                    "json": {"page": "{page}", "q": "{keyword}"},
                },
                "list": {"container": "data.list", "fields": {"id": "id", "q": "q"}},
                "max_pages": 3,
                "output": "unused",
            },
            "post_demo",
        )
        rows = []
        with Fetcher(site) as fetcher:
            stats = Spider(
                site, fetcher, lambda item: rows.append(item) or True,
                keyword="猫",
            ).run()
        self.assertEqual(stats.pages, 3)
        self.assertEqual([row["id"] for row in rows], ["1", "2", "3"])
        self.assertTrue(all(row["q"] == "猫" for row in rows))

    def test_post_json_cursor_pagination(self):
        site = self._load(
            {
                "source": "json",
                "start_urls": [f"{self.base}/post_cursor"],
                "request": {
                    "method": "POST",
                    "json": {"cursor": "{cursor}"},
                },
                "cursor": {"path": "data.next", "end_path": "data.end", "start": "0"},
                "list": {"container": "data.items", "fields": {"id": "id"}},
                "max_pages": 5,
                "output": "unused",
            },
            "post_cursor_demo",
        )
        rows = []
        with Fetcher(site) as fetcher:
            stats = Spider(site, fetcher, lambda item: rows.append(item) or True).run()
        self.assertEqual([row["id"] for row in rows], ["1", "2", "3"])
        self.assertEqual(stats.pages, 3)

    def test_post_render_conflict(self):
        with self.assertRaises(ConfigError):
            self._load(
                {
                    "start_urls": [f"{self.base}/post"],
                    "render": True,
                    "request": {"method": "POST", "form": {"q": "x"}},
                    "list": {"container": "div.item", "fields": {"text": "text"}},
                    "output": "unused",
                },
                "bad_post",
            )

    def test_post_unknown_placeholder(self):
        with self.assertRaises(ConfigError):
            self._load(
                {
                    "start_urls": [f"{self.base}/post"],
                    "request": {"method": "POST", "json": {"x": "{missing}"}},
                    "list": {"container": "div.item", "fields": {"text": "text"}},
                    "output": "unused",
                },
                "bad_placeholder",
            )

    def test_fetcher_post_json_and_redirects(self):
        """Fetcher 直接 POST：302 退化为 GET，307 保留 POST 与请求体。"""
        site = self._load(
            {
                "start_urls": [f"{self.base}/multi"],
                "list": {"container": "div.item", "fields": {"text": "text"}},
                "output": "unused",
            },
            "fetch_demo",
        )
        with Fetcher(site) as fetcher:
            direct = fetcher.request(
                f"{self.base}/echo", method="POST", json_body={"hello": "世界"}
            )
            via302 = fetcher.request(
                f"{self.base}/redir302", method="POST", json_body={"x": 1}
            )
            via307 = fetcher.request(
                f"{self.base}/redir307", method="POST", json_body={"x": 2}
            )
        self.assertEqual(json.loads(direct.text)["method"], "POST")
        self.assertEqual(json.loads(direct.text)["payload"]["hello"], "世界")
        self.assertEqual(json.loads(via302.text)["method"], "GET")
        self.assertEqual(json.loads(via307.text)["method"], "POST")
        self.assertEqual(json.loads(via307.text)["payload"]["x"], 2)

    def test_fetcher_rejects_post_with_render(self):
        site = self._load(
            {
                "start_urls": [f"{self.base}/multi"],
                "render": True,
                "list": {"container": "div.item", "fields": {"text": "text"}},
                "output": "unused",
            },
            "render_demo",
        )
        with Fetcher(site) as fetcher:
            with self.assertRaises(Exception):
                fetcher.request(f"{self.base}/echo", method="POST", json_body={})


if __name__ == "__main__":
    unittest.main()
