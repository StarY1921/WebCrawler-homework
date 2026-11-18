"""CLI 管理命令：运行历史、任务健康、配置导入导出、API 令牌。"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import yaml

from crawler import cli
from crawler.config import ListRule, SiteConfig
from crawler.history import read_history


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
                    }
                },
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return path


def _site() -> SiteConfig:
    return SiteConfig(
        key="demo",
        name="演示",
        start_urls=["https://example.com/list"],
        list_rule=ListRule(container="div.item", fields={"t": "h2"}),
        output="data/demo",
    )


class CliAdminTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.config = _config(self.root)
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

    def _run(self, argv):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            code = cli.main(argv)
        return code, buffer.getvalue()

    def test_record_history_helper(self):
        args = argparse.Namespace(config=str(self.config), out="", run_source="gui", task_name="T9")
        cli._record_history(
            _site(), args, kind="run", ok=True, items=2, elapsed=1.0, changed=1
        )
        rows = read_history(self.root)
        self.assertEqual(rows[0]["source"], "gui")
        self.assertEqual(rows[0]["task"], "T9")
        self.assertEqual(rows[0]["items"], 2)

    def test_tasks_json(self):
        args = argparse.Namespace(config=str(self.config), out="", run_source="cli")
        cli._record_history(_site(), args, kind="run", ok=True, items=4)
        code, output = self._run(["tasks", "--json", "-c", str(self.config)])
        self.assertEqual(code, 0)
        payload = json.loads(output)
        self.assertEqual(payload["tasks"][0]["site"], "demo")
        self.assertEqual(payload["tasks"][0]["last"]["items"], 4)

    def test_tasks_text(self):
        code, output = self._run(["tasks", "-c", str(self.config)])
        self.assertEqual(code, 0)
        self.assertIn("日报", output)
        self.assertIn("运行历史", output)

    def test_tasks_webhook_alerts_on_failure(self):
        from unittest import mock

        args = argparse.Namespace(config=str(self.config), out="", run_source="scheduled")
        cli._record_history(_site(), args, kind="run", ok=False, errors=2)
        with mock.patch("crawler.alerts.send_text_alert") as sender:
            code, output = self._run(
                [
                    "tasks", "-c", str(self.config),
                    "--webhook", "https://example.com/hook",
                ]
            )
        self.assertEqual(code, 0)
        sender.assert_called_once()
        self.assertIn("任务健康巡检", sender.call_args.args[1])
        self.assertIn("已发送任务健康告警", output)

    def test_tasks_webhook_quiet_when_healthy(self):
        from unittest import mock

        args = argparse.Namespace(config=str(self.config), out="", run_source="scheduled")
        cli._record_history(_site(), args, kind="run", ok=True, items=3)
        with mock.patch("crawler.alerts.send_text_alert") as sender:
            code, output = self._run(
                [
                    "tasks", "-c", str(self.config),
                    "--webhook", "https://example.com/hook", "--alert-on", "never",
                ]
            )
        self.assertEqual(code, 0)
        sender.assert_not_called()
        self.assertIn("未发送告警", output)

    def test_config_export_and_import(self):
        dest = self.root / "out" / "backup.yaml"
        code, output = self._run(["config", "export", str(dest), "-c", str(self.config)])
        self.assertEqual(code, 0)
        self.assertIn("已导出", output)
        self.assertTrue(dest.is_file())

        source = self.root / "more.yaml"
        source.write_text(
            yaml.safe_dump(
                {
                    "sites": {
                        "extra": {
                            "name": "额外",
                            "start_urls": ["https://example.com/extra"],
                            "list": {"container": "div.item", "fields": {"t": "h2"}},
                        }
                    }
                },
                allow_unicode=True,
            ),
            encoding="utf-8",
        )
        code, output = self._run(["config", "import", str(source), "-c", str(self.config)])
        self.assertEqual(code, 0)
        self.assertIn("新增 1", output)
        merged = yaml.safe_load(self.config.read_text(encoding="utf-8"))
        self.assertEqual(set(merged["sites"]), {"demo", "extra"})

    def test_config_import_bad_file(self):
        source = self.root / "bad.yaml"
        source.write_text("sites:\n  x:\n    name: 坏\n", encoding="utf-8")
        code, output = self._run(["config", "import", str(source), "-c", str(self.config)])
        self.assertEqual(code, 1)
        self.assertIn("配置错误", output)

    def test_api_print_token(self):
        code, output = self._run(["api", "--print-token", "-c", str(self.config)])
        self.assertEqual(code, 0)
        self.assertIn("令牌", output)
        token_file = self.root / "data" / "api-token.txt"
        self.assertTrue(token_file.is_file())


if __name__ == "__main__":
    unittest.main()
