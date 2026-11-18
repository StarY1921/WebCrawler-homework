"""本地 API：令牌鉴权、站点 / 任务 / 任务提交与统计解析。"""

from __future__ import annotations

import json
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import yaml

from crawler.api import ApiServer, load_or_create_token, parse_stats, token_path

TOKEN = "test-token-123"


def _config(root: Path) -> Path:
    path = root / "config" / "sites.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(
            {
                "defaults": {"delay": 0.0},
                "sites": {
                    "demo": {
                        "name": "演示",
                        "start_urls": ["https://example.com/list"],
                        "list": {"container": "div.item", "fields": {"t": "h2"}},
                    },
                    "kw": {
                        "name": "关键词站",
                        "start_urls": ["https://example.com/s?q={keyword}"],
                        "list": {"container": "div.item", "fields": {"t": "h2"}},
                    },
                },
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return path


class ApiTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.config = _config(self.root)
        self.jobs = []

    def fake_executor(self, server, job):
        job.update(status="done", items=3, errors=0, exit_code=0, finished_at="now")
        self.jobs.append(job["id"])

    def start_server(self, **kwargs):
        server = ApiServer(
            self.root,
            self.config,
            port=0,
            token=TOKEN,
            executor=kwargs.pop("executor", self.fake_executor),
            **kwargs,
        )
        server.start()
        self.addCleanup(server.stop)
        return server

    def request(self, server, method, path, body=None, token=TOKEN):
        url = server.url + path
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        if data:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8") or "{}")


class ApiHttpTest(ApiTestBase):
    def test_token_required(self):
        server = self.start_server()
        status, payload = self.request(server, "GET", "/health", token="")
        self.assertEqual(status, 401)
        self.assertIn("令牌", payload["error"])
        status, _payload = self.request(server, "GET", "/health", token="wrong")
        self.assertEqual(status, 401)

    def test_health_and_sites(self):
        server = self.start_server()
        status, payload = self.request(server, "GET", "/health")
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertIn("version", payload)

        status, payload = self.request(server, "GET", "/sites")
        self.assertEqual(status, 200)
        keys = {item["key"] for item in payload["sites"]}
        self.assertEqual(keys, {"demo", "kw"})
        kw = [item for item in payload["sites"] if item["key"] == "kw"][0]
        self.assertTrue(kw["needs_keyword"])

    def test_tasks_endpoint(self):
        (self.root / "settings.json").write_text(
            json.dumps(
                {
                    "scheduled_tasks": [
                        {
                            "name": "日报",
                            "task_name": "WebCrawler_t1",
                            "site": "demo",
                            "kind": "crawl",
                            "frequency": "daily",
                            "time": "09:00",
                        }
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        server = self.start_server()
        status, payload = self.request(server, "GET", "/tasks")
        self.assertEqual(status, 200)
        self.assertEqual(payload["tasks"][0]["status"], "never")
        self.assertEqual(payload["tasks"][0]["name"], "日报")

    def test_run_creates_job(self):
        server = self.start_server()
        status, payload = self.request(
            server, "POST", "/run", {"site": "demo", "limit": 5}
        )
        self.assertEqual(status, 202)
        job = payload["job"]
        self.assertEqual(job["site"], "demo")
        self.assertIn(job["status"], ("running", "done"))

        deadline = time.time() + 5
        while time.time() < deadline:
            status, payload = self.request(server, "GET", f"/jobs/{job['id']}")
            if payload["job"]["status"] != "running":
                break
            time.sleep(0.05)
        self.assertEqual(payload["job"]["status"], "done")
        self.assertEqual(payload["job"]["items"], 3)

    def test_run_validation(self):
        server = self.start_server()
        status, payload = self.request(server, "POST", "/run", {"site": "nope"})
        self.assertEqual(status, 400)
        status, payload = self.request(server, "POST", "/run", {"site": ""})
        self.assertEqual(status, 400)
        status, payload = self.request(server, "POST", "/run", {"site": "kw"})
        self.assertEqual(status, 400)
        self.assertIn("keyword", payload["error"])
        status, payload = self.request(
            server, "POST", "/run", {"site": "demo", "format": "pdf"}
        )
        self.assertEqual(status, 400)

    def test_jobs_and_history(self):
        server = self.start_server()
        self.request(server, "POST", "/run", {"site": "demo"})
        time.sleep(0.15)
        status, payload = self.request(server, "GET", "/jobs")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["jobs"]), 1)
        status, payload = self.request(server, "GET", "/jobs/missing")
        self.assertEqual(status, 404)
        status, payload = self.request(server, "GET", "/history")
        self.assertEqual(status, 200)
        self.assertEqual(payload["runs"], [])

    def test_unknown_path(self):
        server = self.start_server()
        status, _payload = self.request(server, "GET", "/nope")
        self.assertEqual(status, 404)

    def test_dashboard_requires_token_query(self):
        server = self.start_server()

        def raw(path):
            try:
                with urllib.request.urlopen(server.url + path, timeout=10) as resp:
                    return resp.status, resp.read().decode("utf-8")
            except urllib.error.HTTPError as exc:
                return exc.code, exc.read().decode("utf-8")

        status, body = raw(f"/dashboard?token={TOKEN}")
        self.assertEqual(status, 200)
        self.assertIn("WebCrawler 监控", body)
        self.assertEqual(raw("/dashboard")[0], 401)
        self.assertEqual(raw("/dashboard?token=wrong")[0], 401)


class DashboardHtmlTest(unittest.TestCase):
    def test_dashboard_contains_token_and_sections(self):
        from crawler.api import dashboard_html

        html = dashboard_html("abc123")
        self.assertIn("WebCrawler 监控", html)
        self.assertIn('const TOKEN = "abc123"', html)
        self.assertIn("/tasks", html)
        self.assertIn("/history", html)


class ApiUnitTest(unittest.TestCase):
    def test_parse_stats(self):
        text = """站点         : demo（演示）
列表页       : 4
写入条目     : 12
失败次数     : 2
"""
        self.assertEqual(parse_stats(text), {"items": 12, "errors": 2, "pages": 4})
        self.assertEqual(parse_stats(""), {"items": 0, "errors": 0, "pages": 0})

    def test_token_created_and_stable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first = load_or_create_token(root)
            self.assertEqual(len(first), 32)
            self.assertTrue(token_path(root).is_file())
            self.assertEqual(load_or_create_token(root), first)

    def test_command_contains_run_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = _config(root)
            server = ApiServer(root, config, token="x", executor=lambda *_: None)
            command = server._command("demo", "猫", 2, 5, "jsonl")
            self.assertIn("--run-source", command)
            self.assertIn("api", command)
            self.assertIn("--keyword", command)
            self.assertIn("--max-pages", command)
            self.assertIn("--limit", command)


if __name__ == "__main__":
    unittest.main()
