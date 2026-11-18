"""计划任务核心测试：命令拼装、校验与 PowerShell 脚本，不真正注册系统任务。"""

import unittest
from types import SimpleNamespace
from unittest import mock

from crawler import scheduler


SITES = {
    "quotes": SimpleNamespace(
        key="quotes", name="名言", needs_keyword=False, max_pages=3
    ),
    "kw": SimpleNamespace(
        key="kw", name="关键词站", needs_keyword=True, max_pages=1
    ),
}

TASK = {
    "id": "quotes_20261106_090000",
    "name": "名言每天",
    "task_name": "WebCrawler_quotes_20261106_090000",
    "site": "quotes",
    "keyword": "",
    "max_pages": 3,
    "format": "both",
    "out": "",
    "auto_dedupe": True,
    "frequency": "daily",
    "time": "09:00",
    "weekdays": [],
    "webhook": "https://open.feishu.cn/open-apis/bot/v2/hook/demo",
    "alert_on": "fail",
}


class SchedulerTest(unittest.TestCase):
    def test_build_cli_arguments(self):
        args = scheduler.build_cli_arguments(TASK)
        self.assertEqual(args[0:2], ["run", "quotes"])
        self.assertIn("--max-pages", args)
        self.assertIn("--auto-dedupe", args)
        self.assertIn("--webhook", args)
        self.assertIn("--alert-on", args)

    def test_build_cli_arguments_without_webhook(self):
        task = dict(TASK, webhook="")
        args = scheduler.build_cli_arguments(task)
        self.assertNotIn("--webhook", args)
        self.assertNotIn("--alert-on", args)
        self.assertNotIn("--concurrency", args)

    def test_build_cli_arguments_includes_concurrency(self):
        args = scheduler.build_cli_arguments(dict(TASK, concurrency=3))
        self.assertIn("--concurrency", args)
        self.assertEqual(args[args.index("--concurrency") + 1], "3")

    def test_build_cli_arguments_includes_variables_and_state(self):
        task = dict(
            TASK,
            variables={"oid": "123", "root": "456"},
            storage_state="C:\\app\\data\\demo.storage.json",
        )
        args = scheduler.build_cli_arguments(task)
        values = [args[index + 1] for index, item in enumerate(args) if item == "--var"]
        self.assertEqual(values, ["oid=123", "root=456"])
        self.assertIn("--storage-state", args)
        self.assertEqual(
            args[args.index("--storage-state") + 1],
            "C:\\app\\data\\demo.storage.json",
        )

    def test_validate_variables_and_state(self):
        self.assertEqual(
            scheduler.validate_task(
                dict(TASK, variables={"oid": "123"}, storage_state="state.json"),
                SITES,
            ),
            [],
        )
        for variables in (
            "not-a-dict",
            {"keyword": "x"},
            {"1bad": "x"},
            {"oid": object()},
        ):
            errors = scheduler.validate_task(dict(TASK, variables=variables), SITES)
            self.assertTrue(errors, f"应拒绝 variables={variables!r}")
        errors = scheduler.validate_task(dict(TASK, storage_state=123), SITES)
        self.assertTrue(any("storage_state" in item for item in errors))

    def test_validate_concurrency_range(self):
        self.assertEqual(
            scheduler.validate_task(dict(TASK, concurrency=3), SITES), []
        )
        for value in (0, 5, "bad"):
            errors = scheduler.validate_task(
                dict(TASK, concurrency=value), SITES
            )
            self.assertTrue(any("并发" in item for item in errors))

    def test_build_launch_frozen_and_source(self):
        exe, argument = scheduler.build_launch(
            TASK, executable="C:\\App\\WebCrawler.exe", frozen=True
        )
        self.assertEqual(exe, "C:\\App\\WebCrawler.exe")
        self.assertTrue(argument.startswith("--cli run quotes"))

        exe2, argument2 = scheduler.build_launch(
            TASK, executable="C:\\Python\\python.exe", frozen=False
        )
        self.assertEqual(exe2, "C:\\Python\\python.exe")
        self.assertTrue(argument2.startswith("-m crawler run quotes"))

    def test_validate_task(self):
        self.assertEqual(scheduler.validate_task(TASK, SITES), [])

        bad = dict(TASK, site="nope", time="9:00")
        errors = scheduler.validate_task(bad, SITES)
        self.assertTrue(any("站点不存在" in item for item in errors))
        self.assertTrue(any("时间格式" in item for item in errors))

        weekly = dict(TASK, frequency="weekly", weekdays=[])
        self.assertTrue(any("一天" in item for item in scheduler.validate_task(weekly, SITES)))

    def test_validate_monthly(self):
        monthly = dict(TASK, frequency="monthly", days_of_month=[1, 15])
        self.assertEqual(scheduler.validate_task(monthly, SITES), [])

        for days in ([], [0], [32], ["abc"], "1,99"):
            errors = scheduler.validate_task(
                dict(TASK, frequency="monthly", days_of_month=days), SITES
            )
            self.assertTrue(
                any("每月" in item for item in errors), f"{days!r} -> {errors}"
            )

    def test_validate_hourly(self):
        hourly = dict(TASK, frequency="hourly", interval_hours=3)
        self.assertEqual(scheduler.validate_task(hourly, SITES), [])

        for value in (0, 24, "bad"):
            errors = scheduler.validate_task(
                dict(TASK, frequency="hourly", interval_hours=value), SITES
            )
            self.assertTrue(
                any("间隔小时" in item for item in errors), f"{value!r} -> {errors}"
            )

    def test_unknown_frequency_rejected(self):
        errors = scheduler.validate_task(dict(TASK, frequency="yearly"), SITES)
        self.assertTrue(any("每天、每周、每月或每小时" in item for item in errors))

    def test_normalize_days_of_month(self):
        self.assertEqual(scheduler.normalize_days_of_month("15, 1,1"), [1, 15])
        self.assertEqual(scheduler.normalize_days_of_month([3, "3", 0, 32]), [3])
        self.assertEqual(scheduler.normalize_days_of_month(None), [])

    def test_describe_frequency(self):
        self.assertEqual(
            scheduler.describe_frequency(
                {"frequency": "daily", "time": "09:00"}
            ),
            "每天 09:00",
        )
        self.assertEqual(
            scheduler.describe_frequency(
                {"frequency": "weekly", "weekdays": ["MON", "THU"], "time": "20:00"}
            ),
            "每周一、四 20:00",
        )
        self.assertEqual(
            scheduler.describe_frequency(
                {"frequency": "monthly", "days_of_month": [1, 15], "time": "08:30"}
            ),
            "每月 1、15 日 08:30",
        )
        self.assertEqual(
            scheduler.describe_frequency(
                {"frequency": "hourly", "interval_hours": 2, "time": "09:00"}
            ),
            "每 2 小时（09:00 起）",
        )

    def test_validate_keyword_and_webhook(self):
        bad = dict(TASK, site="kw", keyword="", webhook="ftp://x")
        errors = scheduler.validate_task(bad, SITES)
        self.assertTrue(any("需要关键词" in item for item in errors))
        self.assertTrue(any("Webhook" in item for item in errors))

    def test_build_script_daily_and_weekly(self):
        exe, argument = scheduler.build_launch(
            TASK, executable="C:\\App\\WebCrawler.exe", frozen=True
        )
        script = scheduler.build_script(
            TASK, executable=exe, argument=argument, working_dir="C:\\App"
        )
        self.assertIn("New-ScheduledTaskAction", script)
        self.assertIn("WorkingDirectory 'C:\\App'", script)
        self.assertIn("New-ScheduledTaskTrigger -Daily", script)
        self.assertIn("Register-ScheduledTask", script)

        weekly = dict(
            TASK, frequency="weekly", weekdays=["MON", "WED"]
        )
        script = scheduler.build_script(
            weekly, executable=exe, argument=argument, working_dir="C:\\App"
        )
        self.assertIn("-DaysOfWeek Monday,Wednesday", script)

    def test_build_script_monthly(self):
        exe, argument = scheduler.build_launch(
            TASK, executable="C:\\App\\WebCrawler.exe", frozen=True
        )
        monthly = dict(TASK, frequency="monthly", days_of_month=[1, 15])
        script = scheduler.build_script(
            monthly, executable=exe, argument=argument, working_dir="C:\\App"
        )
        self.assertIn("-Monthly -DaysOfMonth 1,15", script)
        self.assertIn("-At '09:00'", script)

    def test_build_script_hourly(self):
        exe, argument = scheduler.build_launch(
            TASK, executable="C:\\App\\WebCrawler.exe", frozen=True
        )
        hourly = dict(TASK, frequency="hourly", interval_hours=2, time="08:30")
        script = scheduler.build_script(
            hourly, executable=exe, argument=argument, working_dir="C:\\App"
        )
        self.assertIn("-Once -At $anchor", script)
        self.assertIn("-RepetitionInterval (New-TimeSpan -Hours 2)", script)
        self.assertIn("-RepetitionDuration (New-TimeSpan -Days 3650)", script)
        self.assertIn("AddHours(8).AddMinutes(30)", script)

    def test_powershell_quote_escapes_single_quote(self):
        self.assertEqual(scheduler._ps_quote("a'b"), "'a''b'")

    def test_create_task_delegates_to_powershell(self):
        with mock.patch(
            "crawler.scheduler._run_powershell", return_value=(True, "")
        ) as runner:
            ok, _message = scheduler.create_task(
                TASK,
                executable="C:\\App\\WebCrawler.exe",
                frozen=True,
                working_dir="C:\\App",
                sites=SITES,
            )
        self.assertTrue(ok)
        runner.assert_called_once()

    def test_create_task_rejects_validation_error(self):
        with mock.patch("crawler.scheduler._run_powershell") as runner:
            ok, message = scheduler.create_task(
                dict(TASK, site="nope"),
                executable="C:\\App\\WebCrawler.exe",
                frozen=True,
                working_dir="C:\\App",
                sites=SITES,
            )
        self.assertFalse(ok)
        self.assertIn("站点不存在", message)
        runner.assert_not_called()

    def test_delete_task_delegates(self):
        with mock.patch(
            "crawler.scheduler._run_powershell", return_value=(True, "")
        ) as runner:
            ok, _message = scheduler.delete_task("WebCrawler_demo")
        self.assertTrue(ok)
        runner.assert_called_once()

    def test_delete_tasks_batch(self):
        with mock.patch(
            "crawler.scheduler.delete_task", return_value=(True, "")
        ) as deleter:
            results = scheduler.delete_tasks(
                ["WebCrawler_a", "", "WebCrawler_b"]
            )
        self.assertEqual(
            results, [("WebCrawler_a", True, ""), ("WebCrawler_b", True, "")]
        )
        self.assertEqual(deleter.call_count, 2)

    def test_delete_tasks_keeps_going_after_failure(self):
        def fake(name):
            return (name != "bad", "" if name != "bad" else "拒绝访问")

        with mock.patch("crawler.scheduler.delete_task", side_effect=fake):
            results = scheduler.delete_tasks(["bad", "ok"])

        self.assertEqual(results[0], ("bad", False, "拒绝访问"))
        self.assertEqual(results[1], ("ok", True, ""))


if __name__ == "__main__":
    unittest.main()
