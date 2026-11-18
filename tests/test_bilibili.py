"""B 站辅助模块测试：风控识别、Cookie 头合并与匿名 Cookie 获取（不联网）。"""

from __future__ import annotations

import unittest
from unittest import mock

from crawler.bilibili import (
    RiskInfo,
    detect_risk,
    fetch_anonymous_cookies,
    has_cookie,
    is_bilibili_url,
    merge_cookie_header,
    replace_cookie_values,
)


class BilibiliUrlTest(unittest.TestCase):
    def test_hosts(self):
        self.assertTrue(is_bilibili_url("https://api.bilibili.com/x/web"))
        self.assertTrue(is_bilibili_url("https://www.bilibili.com/video/BV1"))
        self.assertTrue(is_bilibili_url("https://bilibili.com/"))
        self.assertFalse(is_bilibili_url("https://github.com/"))
        self.assertFalse(is_bilibili_url("https://notbilibili.com.example.com/"))
        self.assertFalse(is_bilibili_url(""))


class DetectRiskTest(unittest.TestCase):
    def test_http_412(self):
        risk = detect_risk(412, "<html>blocked</html>")
        self.assertIsInstance(risk, RiskInfo)
        self.assertEqual(risk.code, 412)
        self.assertTrue(risk.retryable)
        self.assertIn("412", risk.message)

    def test_business_codes(self):
        for code in (-352, -412, -403, -799):
            risk = detect_risk(200, f'{{"code": {code}, "message": "风控"}}')
            self.assertIsNotNone(risk, code)
            self.assertEqual(risk.code, code)
            self.assertTrue(risk.retryable)

    def test_voucher_placeholder(self):
        risk = detect_risk(200, '{"code":0,"data":{"v_voucher":"abc"}}')
        self.assertIsNotNone(risk)
        self.assertIsNone(risk.code)
        self.assertFalse(risk.retryable)
        self.assertIn("WBI", risk.hint)

    def test_voucher_with_data_is_not_risk(self):
        risk = detect_risk(
            200, '{"code":0,"data":{"v_voucher":"abc","result":[{"bvid":"BV1"}]}}'
        )
        self.assertIsNone(risk)

    def test_normal_responses(self):
        self.assertIsNone(detect_risk(200, '{"code":0,"data":{"result":[]}}'))
        self.assertIsNone(detect_risk(200, "<html>ok</html>"))
        self.assertIsNone(detect_risk(404, '{"code":-404}'))
        self.assertIsNone(detect_risk(200, "not json"))
        self.assertIsNone(detect_risk(200, ""))


class CookieHeaderTest(unittest.TestCase):
    def test_has_cookie(self):
        self.assertTrue(has_cookie("a=1; buvid3=xx", "buvid3"))
        self.assertTrue(has_cookie("BUVID3=xx", "buvid3"))
        self.assertFalse(has_cookie("a=1; buvid4=xx", "buvid3"))
        self.assertFalse(has_cookie("", "buvid3"))

    def test_merge_keeps_existing(self):
        header = "buvid3=old; foo=1"
        merged = merge_cookie_header(header, {"buvid3": "new", "buvid4": "v4"})
        self.assertIn("buvid3=old", merged)
        self.assertIn("foo=1", merged)
        self.assertIn("buvid4=v4", merged)
        self.assertEqual(merged.count("buvid3="), 1)

    def test_merge_empty_header(self):
        self.assertEqual(merge_cookie_header("", {"buvid3": "x"}), "buvid3=x")

    def test_replace_values(self):
        header = "buvid3=old; foo=1"
        replaced = replace_cookie_values(header, {"buvid3": "new", "buvid4": "v4"})
        self.assertIn("buvid3=new", replaced)
        self.assertIn("foo=1", replaced)
        self.assertIn("buvid4=v4", replaced)
        self.assertNotIn("buvid3=old", replaced)


def _resp(payload, status=200):
    response = mock.Mock()
    response.status_code = status
    response.json.return_value = payload
    return response


class FetchAnonymousCookiesTest(unittest.TestCase):
    def test_success(self):
        get = mock.Mock(
            return_value=_resp({"code": 0, "data": {"b_3": "b3", "b_4": "b4"}})
        )
        cookies = fetch_anonymous_cookies(get, timeout=3)
        self.assertEqual(cookies, {"buvid3": "b3", "buvid4": "b4"})
        get.assert_called_once()

    def test_business_error(self):
        get = mock.Mock(return_value=_resp({"code": -412, "message": "风控"}))
        self.assertEqual(fetch_anonymous_cookies(get), {})

    def test_network_error(self):
        get = mock.Mock(side_effect=OSError("boom"))
        self.assertEqual(fetch_anonymous_cookies(get), {})

    def test_partial_data(self):
        get = mock.Mock(return_value=_resp({"code": 0, "data": {"b_3": "b3"}}))
        self.assertEqual(fetch_anonymous_cookies(get), {"buvid3": "b3"})


if __name__ == "__main__":
    unittest.main()
