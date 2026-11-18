"""主界面设置保存的回归测试：定时任务与 LLM 配置不能被界面字段覆盖掉。"""

from __future__ import annotations

import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from crawler.config import load_config
from crawler.login import login_state_path, save_storage_state
from crawler.ui.app import CrawlerApp
from crawler.ui.settings import Settings


def _tk_available() -> bool:
    try:
        root = tk.Tk()
    except tk.TclError:
        return False
    root.withdraw()
    root.destroy()
    return True


TK_OK = _tk_available()


@unittest.skipUnless(TK_OK, "没有图形环境")
class AppSettingsPersistenceTest(unittest.TestCase):
    def test_save_keeps_scheduled_tasks_and_llm_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "app"
            config_dir = base / "config"
            config_dir.mkdir(parents=True)
            config_path = config_dir / "sites.yaml"
            config_path.write_text(
                "defaults:\n  delay: 0.2\nsites:\n  quotes:\n    name: 名言\n"
                "    start_urls: [https://example.com/]\n"
                "    list:\n      container: div.quote\n      fields:\n        text: span.text\n"
                "    output: data/quotes\n",
                encoding="utf-8",
            )

            task = {
                "id": "quotes_1",
                "name": "名言每月",
                "task_name": "WebCrawler_quotes_1",
                "site": "quotes",
                "keyword": "",
                "max_pages": 1,
                "concurrency": 1,
                "format": "both",
                "out": "",
                "auto_dedupe": True,
                "frequency": "monthly",
                "time": "09:00",
                "weekdays": [],
                "days_of_month": [1, 15],
                "interval_hours": 1,
                "webhook": "https://open.feishu.cn/open-apis/bot/v2/hook/demo",
                "alert_on": "fail",
            }
            settings = Settings(
                simple_mode=True,
                auto_dedupe=False,
                scheduled_tasks=[task],
                default_webhook="https://open.feishu.cn/open-apis/bot/v2/hook/demo",
                llm_enabled=True,
                llm_consent=True,
                llm_model="deepseek-chat",
            )

            root = tk.Tk()
            root.withdraw()
            app = CrawlerApp(
                root, base, config_path, load_config(config_path), settings=settings
            )
            self.assertTrue(app._save_settings())
            saved = json.loads((base / "settings.json").read_text(encoding="utf-8"))

            self.assertEqual(
                [item["task_name"] for item in saved["scheduled_tasks"]],
                ["WebCrawler_quotes_1"],
            )
            self.assertEqual(saved["scheduled_tasks"][0]["frequency"], "monthly")
            self.assertEqual(saved["scheduled_tasks"][0]["days_of_month"], [1, 15])
            self.assertEqual(
                saved["default_webhook"],
                "https://open.feishu.cn/open-apis/bot/v2/hook/demo",
            )
            self.assertTrue(saved["llm_enabled"])
            self.assertTrue(saved["llm_consent"])
            self.assertEqual(saved["llm_model"], "deepseek-chat")
            self.assertFalse(saved["auto_dedupe"])
            root.destroy()

    def test_variable_inputs_are_remembered_per_site(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "app"
            config_dir = base / "config"
            config_dir.mkdir(parents=True)
            config_path = config_dir / "sites.yaml"
            config_path.write_text(
                "sites:\n"
                "  vars:\n"
                "    name: 变量站\n"
                "    variables:\n"
                "      oid: '111'\n"
                "    start_urls: ['https://example.com/list?oid={oid}']\n"
                "    list:\n"
                "      container: div.item\n"
                "      fields:\n"
                "        text: span.text\n"
                "  plain:\n"
                "    name: 普通站\n"
                "    start_urls: [https://example.com/]\n"
                "    list:\n"
                "      container: div.item\n"
                "      fields:\n"
                "        text: span.text\n",
                encoding="utf-8",
            )
            root = tk.Tk()
            root.withdraw()
            self.addCleanup(root.destroy)
            app = CrawlerApp(
                root, base, config_path, load_config(config_path), settings=None
            )

            keys = list(app.config.sites)
            app.site_combo.current(keys.index("vars"))
            app._on_site_selected()
            self.assertEqual(app._var_vars["oid"].get(), "111")

            app._var_vars["oid"].set("999")
            app.site_combo.current(keys.index("plain"))
            app._on_site_selected()
            self.assertEqual(app._var_vars, {})

            app.site_combo.current(keys.index("vars"))
            app._on_site_selected()
            self.assertEqual(app._var_vars["oid"].get(), "999")

    def test_task_extras_capture_variables_and_login_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "app"
            config_dir = base / "config"
            config_dir.mkdir(parents=True)
            config_path = config_dir / "sites.yaml"
            config_path.write_text(
                "sites:\n"
                "  vars:\n"
                "    name: 变量站\n"
                "    variables:\n"
                "      oid: '111'\n"
                "    start_urls: ['https://example.com/list?oid={oid}']\n"
                "    list:\n"
                "      container: div.item\n"
                "      fields:\n"
                "        text: span.text\n",
                encoding="utf-8",
            )
            state = login_state_path(base, "vars")
            save_storage_state(
                state,
                [{"name": "sid", "value": "x", "domain": ".example.com"}],
            )
            root = tk.Tk()
            root.withdraw()
            self.addCleanup(root.destroy)
            app = CrawlerApp(
                root, base, config_path, load_config(config_path), settings=None
            )
            keys = list(app.config.sites)
            app.site_combo.current(keys.index("vars"))
            app._on_site_selected()
            app._var_vars["oid"].set("999")

            extras = app._task_extras("vars")
            self.assertEqual(extras["variables"]["oid"], "999")
            self.assertEqual(extras["storage_state"], str(state))

    def test_login_card_shows_encrypted_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "app"
            config_dir = base / "config"
            config_dir.mkdir(parents=True)
            config_path = config_dir / "sites.yaml"
            config_path.write_text(
                "sites:\n  quotes:\n    name: 名言\n"
                "    start_urls: [https://example.com/]\n"
                "    list:\n      container: div.quote\n      fields:\n        text: span.text\n"
                "    output: data/quotes\n",
                encoding="utf-8",
            )
            save_storage_state(
                login_state_path(base, "quotes"),
                [
                    {
                        "name": "sid",
                        "value": "abc",
                        "domain": ".example.com",
                        "path": "/",
                    }
                ],
            )
            root = tk.Tk()
            root.withdraw()
            self.addCleanup(root.destroy)
            app = CrawlerApp(
                root, base, config_path, load_config(config_path), settings=None
            )
            keys = list(app.config.sites)
            app.site_combo.current(keys.index("quotes"))
            app._on_site_selected()
            app._refresh_login_card()
            self.assertIn("已登录", app._login_status_var.get())
            self.assertIn("已加密", app._login_detail_var.get())

    def test_recent_runs_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "app"
            config_dir = base / "config"
            config_dir.mkdir(parents=True)
            config_path = config_dir / "sites.yaml"
            config_path.write_text(
                "sites:\n  quotes:\n    name: 名言\n"
                "    start_urls: [https://example.com/]\n"
                "    list:\n      container: div.quote\n      fields:\n        text: span.text\n"
                "    output: data/quotes\n",
                encoding="utf-8",
            )
            root = tk.Tk()
            root.withdraw()
            self.addCleanup(root.destroy)
            app = CrawlerApp(
                root, base, config_path, load_config(config_path), settings=None
            )

            labels = [
                child.cget("text")
                for child in app._recent_box.winfo_children()
                if isinstance(child, tk.Label)
            ]
            self.assertIn("还没有运行记录", labels)

            app._history = [
                {
                    "time": "2026-11-09 23:40",
                    "site": "quotes",
                    "items": 10,
                    "elapsed": 3.4,
                    "output": str(base / "data"),
                }
            ]
            app._refresh_recent()
            rows = app._recent_box.winfo_children()
            self.assertEqual(len(rows), 1)
            texts = [
                str(child.cget("text"))
                for child in rows[0].winfo_children()
                if isinstance(child, tk.Label)
            ]
            self.assertIn("quotes · 10 条 · 3s", texts)


if __name__ == "__main__":
    unittest.main()
