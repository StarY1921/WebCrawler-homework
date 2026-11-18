"""DeepSeek 兜底解析测试：本地 mock 服务，不联网、不产生真实费用。"""

import http.server
import json
import threading
import unittest
from types import SimpleNamespace

from crawler.llm import LlmError, parse_smart_query_llm, redact_pii

SITES = {
    "bili": SimpleNamespace(
        key="bili", name="B站搜索", aliases=["b站", "bilibili"], needs_keyword=True
    ),
    "quotes": SimpleNamespace(
        key="quotes", name="名言", aliases=["名言"], needs_keyword=False
    ),
}


class _Handler(http.server.BaseHTTPRequestHandler):
    posts = []
    response = {"site_key": "bili", "keyword": "猫"}
    raw_content = None
    status = 200

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = {}
        type(self).posts.append(
            {
                "path": self.path,
                "auth": self.headers.get("Authorization"),
                "payload": payload,
            }
        )
        status = type(self).status
        if "fail" in self.path:
            status = 401
            body = {"error": {"message": "invalid key"}}
        else:
            content = type(self).raw_content or json.dumps(
                type(self).response, ensure_ascii=False
            )
            body = {"choices": [{"message": {"content": content}}]}
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class LlmTest(unittest.TestCase):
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
        _Handler.posts = []
        _Handler.response = {"site_key": "bili", "keyword": "猫"}
        _Handler.raw_content = None
        _Handler.status = 200

    def test_valid_json_maps_to_smart_query(self):
        query = parse_smart_query_llm(
            "帮我在B站搜一下猫的视频",
            SITES,
            api_key="test-key",
            base_url=self.base,
        )
        self.assertEqual(query.site_key, "bili")
        self.assertEqual(query.keyword, "猫")
        self.assertEqual(query.alias, "deepseek")

    def test_request_is_minimal_and_authorized(self):
        parse_smart_query_llm(
            "B站 猫", SITES, api_key="test-key", base_url=self.base + "/"
        )
        post = _Handler.posts[0]
        self.assertEqual(post["auth"], "Bearer test-key")
        self.assertTrue(post["path"].endswith("/chat/completions"))
        messages = post["payload"]["messages"]
        self.assertEqual(messages[1]["content"], "B站 猫")
        # 只带站点 key / 名称 / 别名与是否需要关键词，不带 URL 或网页内容
        system = messages[0]["content"]
        self.assertIn("key=bili", system)
        self.assertIn("需要关键词=是", system)
        self.assertNotIn("api.bilibili.com", system)
        self.assertEqual(post["payload"]["temperature"], 0)
        self.assertEqual(post["payload"]["response_format"], {"type": "json_object"})

    def test_phone_and_email_are_redacted_before_sending(self):
        parse_smart_query_llm(
            "帮我搜 13800138000 和 a@b.com",
            SITES,
            api_key="test-key",
            base_url=self.base,
        )
        sent = _Handler.posts[0]["payload"]["messages"][1]["content"]
        self.assertNotIn("13800138000", sent)
        self.assertNotIn("a@b.com", sent)
        self.assertIn("【手机号】", sent)
        self.assertIn("【邮箱】", sent)

    def test_site_without_keyword_ignores_returned_keyword(self):
        _Handler.response = {"site_key": "quotes", "keyword": "多余"}
        query = parse_smart_query_llm(
            "抓点名言语录", SITES, api_key="test-key", base_url=self.base
        )
        self.assertEqual(query.site_key, "quotes")
        self.assertEqual(query.keyword, "")

    def test_unknown_site_is_rejected(self):
        _Handler.response = {"site_key": "nope", "keyword": "猫"}
        with self.assertRaises(LlmError):
            parse_smart_query_llm(
                "猫", SITES, api_key="test-key", base_url=self.base
            )

    def test_empty_result_is_rejected(self):
        _Handler.response = {"site_key": "", "keyword": ""}
        with self.assertRaises(LlmError):
            parse_smart_query_llm(
                "随便看看", SITES, api_key="test-key", base_url=self.base
            )

    def test_http_401_is_readable(self):
        with self.assertRaises(LlmError) as ctx:
            parse_smart_query_llm(
                "猫", SITES, api_key="bad", base_url=self.base + "/fail"
            )
        self.assertIn("API Key 无效", str(ctx.exception))

    def test_markdown_fenced_json_is_accepted(self):
        _Handler.raw_content = '```json\n{"site_key": "bili", "keyword": "猫"}\n```'
        query = parse_smart_query_llm(
            "B站 猫", SITES, api_key="test-key", base_url=self.base
        )
        self.assertEqual(query.keyword, "猫")

    def test_redact_pii_helper(self):
        text = redact_pii("电话 13800138000 邮箱 a@b.com 证件 110101199001011234")
        self.assertNotIn("13800138000", text)
        self.assertNotIn("a@b.com", text)
        self.assertNotIn("110101199001011234", text)

    def test_missing_key_fails_fast(self):
        with self.assertRaises(LlmError):
            parse_smart_query_llm(
                "B站 猫", SITES, api_key="", base_url=self.base
            )
        self.assertEqual(_Handler.posts, [])


if __name__ == "__main__":
    unittest.main()
