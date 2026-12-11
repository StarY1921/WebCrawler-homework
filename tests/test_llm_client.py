"""LLM 客户端离线测试：本地 mock HTTP，不联网、不产生真实费用。"""

import asyncio
import http.server
import json
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from crawler.llm_client import (
    AsyncLlmClient,
    LlmBudgetExceeded,
    LlmClient,
    LlmConfig,
    LlmHttpError,
    LlmParseError,
    LlmUnavailable,
    read_dotenv,
)


class _Handler(http.server.BaseHTTPRequestHandler):
    mode = "ok"
    calls = []
    content = '{"ok": true}'
    status = 200
    usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    active = 0
    max_active = 0
    lock = threading.Lock()

    @classmethod
    def _enter(cls):
        with cls.lock:
            cls.active += 1
            cls.max_active = max(cls.max_active, cls.active)

    @classmethod
    def _leave(cls):
        with cls.lock:
            cls.active -= 1

    def do_POST(self):
        type(self)._enter()
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(length)
            try:
                payload = json.loads(raw)
            except ValueError:
                payload = {}
            type(self).calls.append(
                {
                    "path": self.path,
                    "auth": self.headers.get("Authorization"),
                    "payload": payload,
                }
            )
            mode = type(self).mode
            if mode == "slow":
                time.sleep(0.30)
                status, content = 200, '{"ok": true}'
            elif mode == "retry_once" and len(type(self).calls) == 1:
                status, content = 500, "temporary"
            elif mode == "repair" and len(type(self).calls) == 1:
                status, content = 200, "这不是 JSON"
            elif mode == "fail":
                status, content = 500, "down"
            else:
                status, content = type(self).status, type(self).content
            body = {
                "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
                "usage": type(self).usage,
                "model": payload.get("model", "test-model"),
            }
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        finally:
            type(self)._leave()

    def log_message(self, *args):
        pass


class _ServerMixin:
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
        _Handler.calls = []
        _Handler.mode = "ok"
        _Handler.content = '{"ok": true}'
        _Handler.status = 200
        _Handler.usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
        _Handler.active = 0
        _Handler.max_active = 0


def _config(base: str, **overrides) -> LlmConfig:
    values = dict(
        enabled=True,
        base_url=base,
        api_key="test-key",
        model="test-model",
        timeout=5.0,
        max_retries=2,
        backoff_base=0.01,
        backoff_max=0.05,
        concurrency=2,
        rpm=1000,
        daily_token_budget=0,
        circuit_threshold=3,
        circuit_cooldown=0.1,
        cache="memory",
        cache_ttl=60,
        temperature=0.0,
        max_tokens=200,
    )
    values.update(overrides)
    return LlmConfig(**values)


class LlmClientTest(_ServerMixin, unittest.TestCase):
    def test_basic_chat_and_auth(self):
        client = LlmClient(_config(self.base))
        try:
            result = client.chat([{"role": "user", "content": "hi"}])
        finally:
            client.close()
        self.assertEqual(result.content, '{"ok": true}')
        self.assertEqual(result.usage.total_tokens, 15)
        self.assertEqual(_Handler.calls[0]["auth"], "Bearer test-key")
        self.assertTrue(_Handler.calls[0]["path"].endswith("/chat/completions"))

    def test_cache_hit_does_not_call_twice(self):
        client = LlmClient(_config(self.base))
        try:
            first = client.chat([{"role": "user", "content": "same"}])
            second = client.chat([{"role": "user", "content": "same"}])
        finally:
            client.close()
        self.assertFalse(first.usage.cached)
        self.assertTrue(second.usage.cached)
        self.assertEqual(len(_Handler.calls), 1)
        self.assertEqual(client.stats.cached, 1)

    def test_retry_then_success(self):
        _Handler.mode = "retry_once"
        client = LlmClient(_config(self.base))
        try:
            result = client.chat([{"role": "user", "content": "retry"}])
        finally:
            client.close()
        self.assertEqual(result.content, '{"ok": true}')
        self.assertEqual(len(_Handler.calls), 2)
        self.assertEqual(client.stats.retries, 1)

    def test_concurrency_is_capped(self):
        _Handler.mode = "slow"
        _Handler.active = 0
        _Handler.max_active = 0
        client = LlmClient(_config(self.base, concurrency=2, cache="off"))
        try:
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(
                    pool.map(
                        lambda index: client.chat(
                            [{"role": "user", "content": str(index)}]
                        ),
                        range(4),
                    )
                )
        finally:
            client.close()
        self.assertEqual(len(results), 4)
        # 机器负载低时 4 个任务可能没真正重叠；这里只验证“不超过并发上限”，
        # 上限本身由客户端信号量保证。
        self.assertLessEqual(_Handler.max_active, 2)

    def test_parse_failure_still_counts_tokens(self):
        _Handler.content = ""
        client = LlmClient(_config(self.base, cache="off"))
        try:
            with self.assertRaises(LlmParseError):
                client.chat([{"role": "user", "content": "empty"}])
        finally:
            client.close()
        stats = client.stats
        self.assertEqual(stats.failures, 1)
        self.assertEqual(stats.total_tokens, 15)

    def test_http_error_is_readable(self):
        _Handler.status = 401
        _Handler.content = '{"error": {"message": "bad key"}}'
        client = LlmClient(_config(self.base, cache="off"))
        try:
            with self.assertRaises(LlmHttpError) as ctx:
                client.chat([{"role": "user", "content": "x"}])
        finally:
            client.close()
        self.assertEqual(ctx.exception.status, 401)
        self.assertIn("API Key", str(ctx.exception))

    def test_structured_repairs_invalid_json(self):
        _Handler.mode = "repair"
        client = LlmClient(_config(self.base, cache="off"))
        try:
            data = client.structured(
                [{"role": "user", "content": "give json"}],
                schema_name="demo",
                schema={"type": "object"},
            )
        finally:
            client.close()
        self.assertEqual(data, {"ok": True})
        self.assertEqual(len(_Handler.calls), 2)

    def test_budget_exceeded(self):
        client = LlmClient(_config(self.base, daily_token_budget=10, cache="off"))
        try:
            client.chat([{"role": "user", "content": "one"}])
            with self.assertRaises(LlmBudgetExceeded):
                client.chat([{"role": "user", "content": "two"}])
        finally:
            client.close()

    def test_circuit_opens_after_failures(self):
        _Handler.mode = "fail"
        client = LlmClient(
            _config(self.base, cache="off", max_retries=0, circuit_threshold=2)
        )
        try:
            for _ in range(2):
                with self.assertRaises(LlmHttpError):
                    client.chat([{"role": "user", "content": "x"}])
            with self.assertRaises(LlmUnavailable):
                client.chat([{"role": "user", "content": "x"}])
        finally:
            client.close()

    def test_async_client(self):
        client = LlmClient(_config(self.base))
        try:
            result = asyncio.run(
                AsyncLlmClient(client).chat([{"role": "user", "content": "async"}])
            )
        finally:
            client.close()
        self.assertEqual(result.content, '{"ok": true}')

    def test_disabled_client_refuses(self):
        client = LlmClient(_config(self.base, enabled=False))
        try:
            with self.assertRaises(LlmUnavailable):
                client.chat([{"role": "user", "content": "x"}])
        finally:
            client.close()


class LlmConfigTest(unittest.TestCase):
    def test_dotenv_and_profile(self):
        with TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text(
                "LLM_ENABLED=1\n"
                "LLM_PROFILE=local\n"
                "LLM_API_KEY=dotenv-key\n"
                "LLM_MODEL=qwen-test\n",
                encoding="utf-8",
            )
            config = LlmConfig.from_env(
                base_dir=tmp, environ={}, dotenv_path=env_path
            )
        self.assertTrue(config.enabled)
        self.assertEqual(config.profile, "local")
        self.assertEqual(config.api_key, "dotenv-key")
        self.assertEqual(config.model, "qwen-test")
        self.assertTrue(config.base_url.startswith("http://127.0.0.1:11434"))

    def test_local_profile_reads_local_env(self):
        with TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text(
                "LLM_PROFILE=local\n"
                "LLM_LOCAL_BASE_URL=http://127.0.0.1:9999/v1\n"
                "LLM_LOCAL_MODEL=local-model\n"
                "LLM_LOCAL_API_KEY=local-key\n",
                encoding="utf-8",
            )
            config = LlmConfig.from_env(
                base_dir=tmp, environ={}, dotenv_path=env_path
            )
        self.assertEqual(config.base_url, "http://127.0.0.1:9999/v1")
        self.assertEqual(config.model, "local-model")
        self.assertEqual(config.api_key, "local-key")

    def test_environment_wins_over_dotenv(self):
        with TemporaryDirectory() as tmp:
            env_path = Path(tmp) / ".env"
            env_path.write_text("LLM_MODEL=dotenv-model\n", encoding="utf-8")
            config = LlmConfig.from_env(
                base_dir=tmp,
                environ={"LLM_MODEL": "env-model"},
                dotenv_path=env_path,
            )
        self.assertEqual(config.model, "env-model")

    def test_cli_override_wins(self):
        config = LlmConfig.from_env(
            environ={"LLM_MODEL": "env-model"},
            overrides={"LLM_MODEL": "cli-model"},
            dotenv_path=Path("__missing__.env"),
        )
        self.assertEqual(config.model, "cli-model")

    def test_read_dotenv_ignores_comments_and_quotes(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text(
                "# comment\n"
                "export LLM_MODEL='quoted value'\n"
                "LLM_API_KEY=abc # tail comment\n"
                "bad line\n",
                encoding="utf-8",
            )
            values = read_dotenv(path)
        self.assertEqual(values["LLM_MODEL"], "quoted value")
        self.assertEqual(values["LLM_API_KEY"], "abc")
        self.assertNotIn("bad line", values)


if __name__ == "__main__":
    unittest.main()
