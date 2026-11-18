"""告警模块测试：触发条件、消息内容与 Webhook 载荷，不联网。"""

import http.server
import json
import threading
import unittest
from types import SimpleNamespace

from crawler.alerts import (
    AlertError,
    _payload_for,
    build_alert_message,
    send_alert,
    should_alert,
)


class _Handler(http.server.BaseHTTPRequestHandler):
    posts = []
    status = 200

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = {}
        type(self).posts.append(payload)
        data = b"{}"
        self.send_response(type(self).status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def _stats(items=3, errors=0, pages=1, duplicates=0, elapsed=1.5):
    return SimpleNamespace(
        items=items,
        errors=errors,
        pages=pages,
        duplicates=duplicates,
        elapsed=elapsed,
        skipped_details=0,
    )


class _AlertServerTest(unittest.TestCase):
    """公共部分：起一个本地 Webhook 端点，测试里不联网。"""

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
        _Handler.status = 200


class AlertTest(_AlertServerTest):

    def test_should_alert_modes(self):
        self.assertTrue(should_alert("fail", _stats(errors=1)))
        self.assertTrue(should_alert("fail", _stats(items=0)))
        self.assertFalse(should_alert("fail", _stats()))
        self.assertTrue(should_alert("error", _stats(errors=1)))
        self.assertFalse(should_alert("error", _stats(items=0)))
        self.assertTrue(should_alert("empty", _stats(items=0)))
        self.assertTrue(should_alert("always", _stats()))
        self.assertFalse(should_alert("never", _stats(errors=1)))

    def test_all_duplicates_is_not_a_failure(self):
        stats = _stats(items=0, duplicates=4)
        self.assertFalse(should_alert("fail", stats))
        self.assertFalse(should_alert("empty", stats))
        self.assertIn("全部重复", build_alert_message("quotes", stats))

    def test_changed_mode(self):
        quiet = SimpleNamespace(
            items=2, errors=0, pages=1, duplicates=0, elapsed=1.0,
            skipped_details=0, added=0, changed=0,
        )
        changed = SimpleNamespace(
            items=2, errors=0, pages=1, duplicates=0, elapsed=1.0,
            skipped_details=0, added=1, changed=2,
        )
        self.assertFalse(should_alert("changed", quiet))
        self.assertTrue(should_alert("changed", changed))
        self.assertIn("变更：新增 1 / 变化 2", build_alert_message("quotes", changed))
        payload = _payload_for("https://example.com/hook", "hi", "quotes", changed, [])
        self.assertEqual(payload["added"], 1)
        self.assertEqual(payload["changed"], 2)

    def test_message_has_stats_and_outputs(self):
        message = build_alert_message(
            "quotes（名言）", _stats(errors=1), ["data/quotes.csv"]
        )
        self.assertIn("quotes", message)
        self.assertIn("状态：有失败", message)
        self.assertIn("写入 3", message)
        self.assertIn("data/quotes.csv", message)

    def test_payload_for_feishu_and_wecom(self):
        stats = _stats(errors=1)
        feishu = _payload_for(
            "https://open.feishu.cn/open-apis/bot/v2/hook/x", "hi", "quotes", stats, []
        )
        wecom = _payload_for(
            "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=x",
            "hi", "quotes", stats, [],
        )
        generic = _payload_for("https://example.com/hook", "hi", "quotes", stats, [])

        self.assertEqual(feishu["msg_type"], "text")
        self.assertEqual(feishu["content"]["text"], "hi")
        self.assertEqual(wecom["msgtype"], "text")
        self.assertEqual(wecom["text"]["content"], "hi")
        self.assertEqual(generic["text"], "hi")
        self.assertEqual(generic["site"], "quotes")
        self.assertEqual(generic["errors"], 1)

    def test_send_alert_posts_json(self):
        send_alert(
            self.base,
            "quotes", _stats(errors=1), ["data/quotes.csv"],
        )
        self.assertEqual(len(_Handler.posts), 1)
        payload = _Handler.posts[0]
        self.assertIn("quotes", payload["text"])
        self.assertEqual(payload["status"], "有失败")

    def test_http_error_raises_alert_error(self):
        _Handler.status = 500
        with self.assertRaises(AlertError):
            send_alert(self.base, "quotes", _stats(errors=1))

    def test_empty_webhook_raises(self):
        with self.assertRaises(AlertError):
            send_alert("", "quotes", _stats())


class TextAlertTest(_AlertServerTest):
    """任务健康巡检用的纯文本告警：复用同一个本地 Webhook。"""

    def test_send_text_alert_posts_text(self):
        from crawler.alerts import send_text_alert

        send_text_alert(self.base, "网页爬虫 · 任务健康巡检", "2 个任务需要留意")
        self.assertEqual(len(_Handler.posts), 1)
        payload = _Handler.posts[0]
        self.assertIn("任务健康巡检", payload["text"])
        self.assertIn("2 个任务需要留意", payload["text"])

    def test_text_payload_feishu(self):
        from crawler.alerts import _text_payload_for

        payload = _text_payload_for(
            "https://open.feishu.cn/open-apis/bot/v2/hook/x", "hi"
        )
        self.assertEqual(payload, {"msg_type": "text", "content": {"text": "hi"}})

    def test_send_text_alert_http_error(self):
        from crawler.alerts import send_text_alert

        _Handler.status = 500
        with self.assertRaises(AlertError):
            send_text_alert(self.base, "title", "body")

    def test_send_text_alert_empty_webhook(self):
        from crawler.alerts import send_text_alert

        with self.assertRaises(AlertError):
            send_text_alert("", "title", "body")


if __name__ == "__main__":
    unittest.main()
