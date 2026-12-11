"""模型探活（只读 /models）的离线测试：用本地 HTTP 模拟 OpenAI 兼容服务。"""

from __future__ import annotations

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from crawler.llm_client import LlmConfig
from crawler.llm_client.probe import probe_endpoint


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        if self.path == "/v1/models":
            body = json.dumps(
                {"data": [{"id": "demo-model"}, {"id": "other-model"}]}
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/bad/v1/models":
            self.send_response(500)
            self.end_headers()
            return
        self.send_response(404)
        self.end_headers()

    def log_message(self, *args):
        pass


class ProbeEndpointTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def _config(self, **changes) -> LlmConfig:
        values = {
            "enabled": True,
            "profile": "local",
            "base_url": f"{self.base}/v1",
            "model": "demo-model",
        }
        values.update(changes)
        return LlmConfig(**values)

    def test_success_reports_profile_and_model(self):
        ok, message = probe_endpoint(self._config())
        self.assertTrue(ok)
        self.assertIn("连接成功", message)
        self.assertIn("demo-model", message)

    def test_model_not_in_list_is_still_reachable(self):
        ok, message = probe_endpoint(self._config(model="missing-model"))
        self.assertTrue(ok)
        self.assertIn("不在列表", message)
        self.assertIn("demo-model", message)

    def test_http_error_is_reported(self):
        ok, message = probe_endpoint(
            self._config(base_url=f"{self.base}/bad/v1")
        )
        self.assertFalse(ok)
        self.assertIn("HTTP 500", message)

    def test_cloud_without_key_is_rejected_before_request(self):
        ok, message = probe_endpoint(
            self._config(profile="cloud", api_key="", base_url="http://127.0.0.1:1")
        )
        self.assertFalse(ok)
        self.assertIn("API Key", message)

    def test_disabled_config_is_rejected(self):
        ok, message = probe_endpoint(self._config(enabled=False))
        self.assertFalse(ok)
        self.assertIn("未启用", message)


if __name__ == "__main__":
    unittest.main()
