"""一句话建任务的本地解析测试（不联网、不开窗口）。"""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from crawler.task_intent import parse_task_intent, task_name_for

SITES = {
    "bilibili_search": SimpleNamespace(
        key="bilibili_search",
        name="B站搜索（关键词 → BV号）",
        aliases=["B站", "bilibili", "哔哩哔哩"],
    ),
    "github_search": SimpleNamespace(
        key="github_search",
        name="GitHub 搜索",
        aliases=["GitHub", "github"],
    ),
    "quotes": SimpleNamespace(
        key="quotes",
        name="名言",
        aliases=["名言", "quotes"],
    ),
}


class TaskIntentTest(unittest.TestCase):
    def test_daily_with_time_site_and_keyword(self):
        intent = parse_task_intent("每天9点抓B站猫的视频", SITES)

        self.assertTrue(intent.matched)
        self.assertEqual(intent.site_key, "bilibili_search")
        self.assertEqual(intent.keyword, "猫")
        self.assertEqual(intent.frequency, "daily")
        self.assertEqual(intent.time, "09:00")
        self.assertFalse(intent.wants_alert)
        self.assertEqual(intent.alert_on, "never")

    def test_morning_and_alert_without_webhook(self):
        intent = parse_task_intent("帮我每天早上8点抓B站猫，失败发飞书", SITES)

        self.assertTrue(intent.matched)
        self.assertEqual(intent.time, "08:00")
        self.assertTrue(intent.wants_alert)
        self.assertEqual(intent.alert_on, "fail")
        self.assertEqual(intent.webhook, "")
        self.assertEqual(intent.keyword, "猫")

    def test_weekly_multiple_days_and_webhook_url(self):
        intent = parse_task_intent(
            "每周一和周四晚上8点抓B站猫，抓完发飞书 "
            "https://open.feishu.cn/open-apis/bot/v2/hook/demo",
            SITES,
        )

        self.assertTrue(intent.matched)
        self.assertEqual(intent.frequency, "weekly")
        self.assertEqual(intent.weekdays, ("MON", "THU"))
        self.assertEqual(intent.time, "20:00")
        self.assertEqual(
            intent.webhook, "https://open.feishu.cn/open-apis/bot/v2/hook/demo"
        )

    def test_workday_and_colon_time(self):
        intent = parse_task_intent("每个工作日9:30抓GitHub python搜索", SITES)

        self.assertTrue(intent.matched)
        self.assertEqual(intent.frequency, "weekly")
        self.assertEqual(intent.weekdays, ("MON", "TUE", "WED", "THU", "FRI"))
        self.assertEqual(intent.time, "09:30")
        self.assertEqual(intent.site_key, "github_search")
        self.assertEqual(intent.keyword, "python")

    def test_monthly_single_day(self):
        intent = parse_task_intent("每月1号9点抓B站猫", SITES)

        self.assertTrue(intent.matched)
        self.assertEqual(intent.frequency, "monthly")
        self.assertEqual(intent.days_of_month, (1,))
        self.assertEqual(intent.time, "09:00")
        self.assertEqual(intent.keyword, "猫")

    def test_monthly_multiple_days(self):
        intent = parse_task_intent("每月1号和15号早上8点抓B站猫", SITES)

        self.assertTrue(intent.matched)
        self.assertEqual(intent.frequency, "monthly")
        self.assertEqual(intent.days_of_month, (1, 15))
        self.assertEqual(intent.time, "08:00")

    def test_monthly_without_day_defaults_to_first(self):
        intent = parse_task_intent("每月抓B站猫", SITES)
        self.assertEqual(intent.frequency, "monthly")
        self.assertEqual(intent.days_of_month, (1,))

    def test_hourly_default_interval(self):
        intent = parse_task_intent("每小时抓B站猫", SITES)

        self.assertTrue(intent.matched)
        self.assertEqual(intent.frequency, "hourly")
        self.assertEqual(intent.interval_hours, 1)
        self.assertEqual(intent.time, "09:00")

    def test_hourly_with_step(self):
        for text, step in (("每2小时抓B站猫", 2), ("每隔3小时抓B站猫", 3)):
            intent = parse_task_intent(text, SITES)
            self.assertEqual(intent.frequency, "hourly", text)
            self.assertEqual(intent.interval_hours, step, text)
            self.assertEqual(intent.keyword, "猫", text)

    def test_hourly_step_is_clamped(self):
        intent = parse_task_intent("每99小时抓B站猫", SITES)
        self.assertEqual(intent.interval_hours, 23)

    def test_every_night_defaults_to_21(self):
        intent = parse_task_intent("每晚抓B站猫", SITES)
        self.assertEqual(intent.time, "21:00")

    def test_every_morning_defaults_to_08(self):
        intent = parse_task_intent("每早抓B站猫", SITES)
        self.assertEqual(intent.time, "08:00")

    def test_alert_conditions(self):
        empty = parse_task_intent("每天9点抓B站猫，没有新数据通知我", SITES)
        self.assertEqual(empty.alert_on, "empty")

        always = parse_task_intent("每天9点抓B站猫，每次都发飞书", SITES)
        self.assertEqual(always.alert_on, "always")

        error = parse_task_intent("每天9点抓B站猫，只在出错时通知我", SITES)
        self.assertEqual(error.alert_on, "error")

    def test_normal_search_is_not_a_task(self):
        intent = parse_task_intent("随便搜一下B站猫", SITES)
        self.assertFalse(intent.matched)

    def test_url_port_does_not_change_time(self):
        intent = parse_task_intent(
            "每天抓B站猫 https://example.com:8080/list", SITES
        )
        self.assertTrue(intent.matched)
        self.assertEqual(intent.time, "09:00")
        self.assertEqual(intent.keyword, "猫")

    def test_task_name_is_bounded(self):
        name = task_name_for("bilibili_search", "猫" * 80, "daily", "09:00")
        self.assertLessEqual(len(name), 60)

    def test_task_name_uses_frequency_label(self):
        self.assertIn("每月", task_name_for("bilibili_search", "猫", "monthly", "09:00"))
        self.assertIn("每小时", task_name_for("bilibili_search", "猫", "hourly", "09:00"))


if __name__ == "__main__":
    unittest.main()
