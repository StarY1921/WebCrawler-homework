"""设置持久化测试：坏文件不能拖垮启动，好文件要能原样读回。"""

import json
import tempfile
import unittest
from pathlib import Path

from crawler.ui.settings import (
    MAX_SCHEDULED_TASKS,
    Settings,
    load_settings,
    save_settings,
    settings_path,
)


class SettingsLoadTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def test_missing_file_returns_none(self):
        self.assertIsNone(load_settings(self.dir / "settings.json"))

    def test_corrupt_json_returns_none(self):
        path = self.dir / "settings.json"
        path.write_text("{ 这不是 JSON", encoding="utf-8")
        self.assertIsNone(load_settings(path))

    def test_defaults_for_missing_fields(self):
        path = self.dir / "settings.json"
        path.write_text(json.dumps({"site": "quotes"}), encoding="utf-8")

        settings = load_settings(path)

        self.assertIsNotNone(settings)
        self.assertEqual(settings.site, "quotes")
        self.assertEqual(settings.max_pages, 0)   # 0 = 跟随站点配置
        self.assertEqual(settings.limit, 0)
        self.assertEqual(settings.delay, 1.0)
        self.assertEqual(settings.format, "both")
        self.assertEqual(settings.geometry, "")
        self.assertTrue(settings.simple_mode)   # 缺字段时默认简单模式

    def test_simple_mode_round_trip(self):
        settings = Settings.from_dict({"simple_mode": False})

        self.assertFalse(settings.simple_mode)
        self.assertFalse(Settings.from_dict(settings.to_dict()).simple_mode)
        self.assertTrue(Settings().simple_mode)

    def test_auto_dedupe_defaults_on_and_round_trip(self):
        self.assertTrue(Settings().auto_dedupe)
        settings = Settings.from_dict({"auto_dedupe": False})

        self.assertFalse(settings.auto_dedupe)
        self.assertFalse(Settings.from_dict(settings.to_dict()).auto_dedupe)

    def test_concurrency_defaults_and_is_clamped(self):
        self.assertEqual(Settings().concurrency, 1)
        self.assertEqual(Settings.from_dict({"concurrency": 3}).concurrency, 3)
        self.assertEqual(Settings.from_dict({"concurrency": 9}).concurrency, 4)
        self.assertEqual(Settings.from_dict({"concurrency": "bad"}).concurrency, 1)
        settings = Settings(concurrency=2)
        self.assertEqual(Settings.from_dict(settings.to_dict()).concurrency, 2)

    def test_scheduled_tasks_round_trip_and_skip_bad(self):
        raw = {
            "scheduled_tasks": [
                {
                    "id": "quotes_1",
                    "name": "名言每天",
                    "task_name": "WebCrawler_quotes_1",
                    "site": "quotes",
                    "max_pages": 2,
                    "concurrency": 3,
                    "format": "both",
                    "frequency": "weekly",
                    "time": "09:00",
                    "weekdays": ["MON", "wed"],
                    "webhook": "https://example.com/hook",
                    "alert_on": "fail",
                },
                "bad",
                {"name": "没有站点"},
            ]
        }
        settings = Settings.from_dict(raw)

        self.assertEqual(len(settings.scheduled_tasks), 1)
        task = settings.scheduled_tasks[0]
        self.assertEqual(task["site"], "quotes")
        self.assertEqual(task["weekdays"], ["MON", "WED"])
        self.assertEqual(task["frequency"], "weekly")
        self.assertEqual(task["concurrency"], 3)
        self.assertEqual(
            Settings.from_dict(settings.to_dict()).scheduled_tasks[0]["name"],
            "名言每天",
        )

    def test_scheduled_tasks_are_capped(self):
        tasks = [
            {"site": "quotes", "name": f"任务 {index}", "time": "09:00"}
            for index in range(MAX_SCHEDULED_TASKS + 5)
        ]
        settings = Settings.from_dict({"scheduled_tasks": tasks})
        self.assertEqual(len(settings.scheduled_tasks), MAX_SCHEDULED_TASKS)

    def test_monthly_and_hourly_tasks_round_trip(self):
        raw = {
            "scheduled_tasks": [
                {
                    "site": "quotes",
                    "frequency": "monthly",
                    "days_of_month": "1,15",
                    "time": "08:30",
                },
                {
                    "site": "books",
                    "frequency": "hourly",
                    "interval_hours": 3,
                    "time": "09:00",
                },
            ]
        }
        settings = Settings.from_dict(raw)

        monthly, hourly = settings.scheduled_tasks
        self.assertEqual(monthly["frequency"], "monthly")
        self.assertEqual(monthly["days_of_month"], [1, 15])
        self.assertEqual(hourly["frequency"], "hourly")
        self.assertEqual(hourly["interval_hours"], 3)

        again = Settings.from_dict(settings.to_dict()).scheduled_tasks
        self.assertEqual(again[0]["days_of_month"], [1, 15])
        self.assertEqual(again[1]["interval_hours"], 3)

    def test_unknown_frequency_falls_back_to_daily(self):
        settings = Settings.from_dict(
            {"scheduled_tasks": [{"site": "quotes", "frequency": "yearly"}]}
        )
        self.assertEqual(settings.scheduled_tasks[0]["frequency"], "daily")

    def test_default_webhook_round_trip(self):
        self.assertEqual(Settings().default_webhook, "")
        settings = Settings.from_dict(
            {"default_webhook": " https://open.feishu.cn/open-apis/bot/v2/hook/x "}
        )
        self.assertEqual(
            settings.default_webhook, "https://open.feishu.cn/open-apis/bot/v2/hook/x"
        )
        self.assertEqual(
            Settings.from_dict(settings.to_dict()).default_webhook,
            settings.default_webhook,
        )
        # 非字符串按空值处理，不阻止启动
        self.assertEqual(Settings.from_dict({"default_webhook": 123}).default_webhook, "")

    def test_mysql_fields_round_trip(self):
        raw = {
            "mysql_host": "127.0.0.1",
            "mysql_port": "3307",
            "mysql_user": "crawler",
            "mysql_password": "p@ss word",
            "mysql_database": "webcrawler",
            "mysql_table": "items",
        }
        settings = Settings.from_dict(raw)

        self.assertEqual(settings.mysql_port, 3307)
        self.assertEqual(settings.mysql_user, "crawler")
        self.assertEqual(settings.mysql_password, "p@ss word")
        self.assertEqual(settings.to_dict()["mysql_table"], "items")

    def test_proxy_pool_round_trip(self):
        settings = Settings.from_dict(
            {
                "proxy": "http://a:1",
                "proxies": ["http://a:1", "socks5://b:2"],
            }
        )

        self.assertEqual(settings.proxies, ["http://a:1", "socks5://b:2"])
        self.assertEqual(settings.proxy, "http://a:1")
        self.assertEqual(settings.to_dict()["proxies"][1], "socks5://b:2")

    def test_llm_defaults_off(self):
        settings = Settings()

        self.assertFalse(settings.llm_enabled)
        self.assertFalse(settings.llm_consent)
        self.assertEqual(settings.llm_api_key, "")
        self.assertTrue(settings.llm_base_url.startswith("https://"))

    def test_llm_key_is_encrypted_on_disk(self):
        key = "sk-test-123456"
        settings = Settings(
            llm_enabled=True,
            llm_api_key=key,
            llm_model="deepseek-v4-flash",
        )
        path = self.dir / "settings.json"
        self.assertTrue(save_settings(path, settings))

        text = path.read_text(encoding="utf-8")
        self.assertNotIn(key, text)

        loaded = load_settings(path)
        self.assertIsNotNone(loaded)
        self.assertTrue(loaded.llm_enabled)
        self.assertEqual(loaded.llm_api_key, key)
        self.assertEqual(loaded.llm_model, "deepseek-v4-flash")

    def test_bad_proxy_pool_falls_back(self):
        settings = Settings.from_dict({"proxies": "http://a:1"})

        self.assertEqual(settings.proxies, [])

    def test_bad_types_fall_back(self):
        settings = Settings.from_dict(
            {
                "max_pages": "三页",   # 非法值 → 0，跟随站点配置
                "limit": None,
                "delay": "很快",
                "format": "xml",
                "geometry": "全屏谢谢",
                "zoomed": "yes",
            }
        )

        self.assertEqual(settings.max_pages, 0)
        self.assertEqual(settings.limit, 0)
        self.assertEqual(settings.delay, 1.0)
        self.assertEqual(settings.format, "both")
        self.assertEqual(settings.geometry, "")
        self.assertTrue(settings.zoomed)  # 非空字符串按真值处理，够用即可

    def test_values_are_clamped(self):
        settings = Settings.from_dict(
            {"max_pages": -5, "limit": -1, "delay": 99999.0}
        )

        self.assertEqual(settings.max_pages, 0)
        self.assertEqual(settings.limit, 0)
        self.assertEqual(settings.delay, 3600.0)

    def test_unknown_keys_are_ignored(self):
        settings = Settings.from_dict({"site": "books", "未来字段": 1})
        self.assertEqual(settings.site, "books")

    def test_not_a_dict(self):
        self.assertEqual(Settings.from_dict(["nope"]), Settings())

    def test_extended_preferences_round_trip(self):
        original = Settings(
            theme="steel",
            motion="off",
            ui_scale=1.25,
            font_weight="bold",
            log_height=260,
            preview_widths={"text": 420, "author": 180},
            proxy="http://127.0.0.1:7890",
            user_agents=["UA-A", "UA-B"],
            cookie="sid=abc",
            update_url="https://example.com/version.json",
            history=[
                {
                    "time": "2026-10-31 17:00",
                    "site": "quotes",
                    "items": 3,
                    "pages": 1,
                    "elapsed": 2.5,
                    "output": "d:/data",
                    "stopped": False,
                    "max_pages": 2,
                    "limit": 10,
                    "delay": 0.5,
                    "format": "csv",
                }
            ],
        )
        restored = Settings.from_dict(original.to_dict())
        self.assertEqual(restored.theme, "steel")
        self.assertEqual(restored.motion, "off")
        self.assertEqual(restored.ui_scale, 1.25)
        self.assertEqual(restored.font_weight, "bold")
        self.assertEqual(restored.log_height, 260)
        self.assertEqual(restored.preview_widths, {"text": 420, "author": 180})
        self.assertEqual(restored.proxy, "http://127.0.0.1:7890")
        self.assertEqual(restored.user_agents, ["UA-A", "UA-B"])
        self.assertEqual(restored.cookie, "sid=abc")
        self.assertEqual(restored.update_url, "https://example.com/version.json")
        self.assertEqual(restored.history[0]["max_pages"], 2)

    def test_bad_preferences_fall_back(self):
        settings = Settings.from_dict(
            {
                "theme": "sunset",
                "motion": "sometimes",
                "ui_scale": 3.0,
                "font_weight": "heavy",
                "log_height": "很高",
                "preview_widths": {"text": "wide", "author": 99999},
                "user_agents": "not-a-list",
                "history": [{"site": ""}, "nope"],
            }
        )
        self.assertEqual(settings.theme, "orbital")
        self.assertEqual(settings.motion, "auto")
        self.assertEqual(settings.ui_scale, 1.6)
        self.assertEqual(settings.log_height, 168)
        self.assertEqual(settings.preview_widths, {})
        self.assertEqual(settings.user_agents, [])
        self.assertEqual(settings.history, [])


class SettingsSaveTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name) / "app"
        self.path = settings_path(self.dir)

    def test_round_trip(self):
        original = Settings(
            site="quotes",
            max_pages=3,
            limit=50,
            delay=1.5,
            format="csv",
            geometry="1280x900+80+40",
            zoomed=False,
        )

        self.assertTrue(save_settings(self.path, original))
        self.assertEqual(load_settings(self.path), original)

    def test_creates_parent_directory(self):
        self.assertTrue(save_settings(self.path, Settings()))
        self.assertTrue(self.path.is_file())

    def test_leaves_no_tmp_file(self):
        save_settings(self.path, Settings(site="quotes"))
        leftovers = list(self.dir.glob("*.tmp"))
        self.assertEqual(leftovers, [])

    def test_unwritable_target_returns_false(self):
        # 目标是一个已存在的目录名，写入必然失败，但不能抛异常
        broken = self.dir / "settings.json"
        broken.mkdir(parents=True)
        self.assertFalse(save_settings(broken, Settings()))


if __name__ == "__main__":
    unittest.main()
