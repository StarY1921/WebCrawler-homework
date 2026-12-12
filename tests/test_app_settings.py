"""主界面设置保存的回归测试：定时任务与 LLM 配置不能被界面字段覆盖掉。"""

from __future__ import annotations

import json
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

from crawler.config import load_config
from crawler.login import login_state_path, save_storage_state
from crawler.ui import effects, motion
from crawler.ui.app import CrawlerApp
from crawler.ui.settings import Settings, load_settings, save_settings


def _destroy_root(root):
    """取消此测试创建的 Tk 解释器中待执行的回调，控件销毁时再释放命令。"""
    for job in root.tk.splitlist(root.tk.call("after", "info")):
        root.tk.call("after", "cancel", job)
    root.destroy()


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
    def test_sitemap_site_opens_and_starts_with_configured_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            config_path = base / "sites.yaml"
            sitemap = "https://example.com/sitemap.xml"
            config_path.write_text(
                "defaults: {}\nsites:\n  articles:\n"
                f"    sitemap: {{url: {sitemap}, max_urls: 12000}}\n"
                "    list: {container: article, fields: {title: h1}}\n"
                "    output: data/articles\n",
                encoding="utf-8",
            )
            root = tk.Tk()
            self.addCleanup(_destroy_root, root)
            root.withdraw()
            app = CrawlerApp(
                root, base, config_path, load_config(config_path),
                settings=Settings(site="articles", simple_mode=False, max_pages=5),
            )
            self.assertEqual(app.site_url_var.get(), sitemap)
            self.assertEqual(app.max_pages_var.get(), "12000")
            self.assertTrue(app.pages_spin.instate(["disabled"]))
            with mock.patch("crawler.ui.panels.crawl.threading.Thread") as thread:
                app._start()
                thread.return_value.start.assert_called_once_with()
            self.assertEqual(app.run_url_var.get(), sitemap)
            self.assertEqual(app._max_pages_run, 12000)

    def test_run_overrides_stay_on_the_request_not_the_site(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            config_path = base / "sites.yaml"
            config_path.write_text(
                "defaults: {delay: 1.5}\nsites:\n  quotes:\n"
                "    name: 名言\n"
                "    start_urls: [https://example.com/]\n"
                "    list: {container: div.quote, fields: {text: span.text}}\n"
                "    max_pages: 1\n"
                "    output: data/quotes\n",
                encoding="utf-8",
            )
            root = tk.Tk()
            self.addCleanup(_destroy_root, root)
            root.withdraw()
            app = CrawlerApp(
                root, base, config_path, load_config(config_path),
                settings=Settings(site="quotes", simple_mode=False, max_pages=0),
            )
            app.max_pages_var.set("4")
            app.delay_var.set("0.2")
            site = app.config.sites["quotes"]
            with mock.patch("crawler.ui.panels.crawl.threading.Thread") as thread:
                app._start()
            worker_args = thread.call_args.kwargs["args"]
            self.assertEqual(worker_args[9], 4)
            self.assertEqual(worker_args[10], float("0.2"))
            self.assertEqual(site.max_pages, 1)
            self.assertEqual(site.delay, 1.5)

            app.worker = None
            app._simple_mode = True
            with mock.patch("crawler.ui.panels.crawl.threading.Thread") as thread:
                app._start()
            worker_args = thread.call_args.kwargs["args"]
            self.assertEqual(worker_args[9], 1)
            self.assertEqual(worker_args[10], 1.5)
            self.assertEqual(site.max_pages, 1)
            self.assertEqual(site.delay, 1.5)

    def test_run_task_now_does_not_rewrite_site_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            config_path = base / "sites.yaml"
            config_path.write_text(
                "defaults: {}\nsites:\n  quotes:\n"
                "    name: 名言\n"
                "    start_urls: [https://example.com/]\n"
                "    list: {container: div.quote, fields: {text: span.text}}\n"
                "    max_pages: 1\n"
                "    output: data/quotes\n",
                encoding="utf-8",
            )
            root = tk.Tk()
            self.addCleanup(_destroy_root, root)
            root.withdraw()
            app = CrawlerApp(
                root, base, config_path, load_config(config_path),
                settings=Settings(site="quotes", simple_mode=True),
            )
            site = app.config.sites["quotes"]
            with mock.patch("crawler.ui.panels.crawl.threading.Thread") as thread:
                app._run_task_now({"site": "quotes", "max_pages": 4, "keyword": ""})
            self.assertEqual(site.max_pages, 1)
            self.assertEqual(thread.call_args.kwargs["args"][9], 4)
            self.assertIsNone(app._once_max_pages)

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
            _destroy_root(root)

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
            self.addCleanup(_destroy_root, root)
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
            self.addCleanup(_destroy_root, root)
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
            self.addCleanup(_destroy_root, root)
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
            self.addCleanup(_destroy_root, root)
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


_QUOTES_YAML = (
    "sites:\n  quotes:\n    name: 名言\n"
    "    start_urls: [https://example.com/]\n"
    "    list:\n      container: div.quote\n      fields:\n        text: span.text\n"
    "    unique_by: [text]\n"
    "    output: data/quotes\n"
)


@unittest.skipUnless(TK_OK, "没有图形环境")
class OverviewPipelineLayoutTest(unittest.TestCase):
    """概览（状态卡 + 趋势）与流水线画布 + 抽屉的布局回归。"""

    def _make_app(self, settings=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name) / "app"
        config_dir = base / "config"
        config_dir.mkdir(parents=True)
        config_path = config_dir / "sites.yaml"
        config_path.write_text(_QUOTES_YAML, encoding="utf-8")
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(_destroy_root, root)
        app = CrawlerApp(
            root, base, config_path, load_config(config_path),
            settings=settings
            or Settings(site="quotes", simple_mode=False, effects="off"),
        )
        return app

    def test_url_assistant_replays_and_applies_only_when_requested(self):
        from crawler.ui.assistant_dialog import AssistantDialog
        from crawler.offline_demo import DemoServer
        app = self._make_app()
        page = app.base_dir / "news.html"
        page.write_text("".join(f'<article><h2>标题 {i}</h2><a href="/{i}">查看</a></article>'
                                for i in range(5)), encoding="utf8")
        server = DemoServer(page)
        self.addCleanup(server.close)
        original = app.config_path.read_bytes()
        before = set(app.config.sites)
        dialog = AssistantDialog(app)
        dialog.address.set(server.url)
        dialog.prompt.set("标题和链接，抓 4 条")
        dialog.generate()
        end = time.monotonic() + 5
        while dialog.job and time.monotonic() < end:
            app.root.update()
            time.sleep(.01)
        self.assertEqual(len(dialog.table.get_children()), 3, dialog.note["text"])
        key = dialog.plan.site.key
        self.assertEqual(set(app.config.sites), before)
        with mock.patch.object(app, "_start") as start:
            dialog._apply()
            start.assert_not_called()
        self.assertEqual(app._selected_key(), key)
        self.assertEqual(app.limit_var.get(), "4")
        self.assertEqual(app.config_path.read_bytes(), original)

    def test_primary_action_sweep_respects_motion_and_stays_behind_text(self):
        from crawler.ui.widgets import FxButton
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(_destroy_root, root)
        btn = FxButton(root, "开始采集", variant="primary")
        with mock.patch.object(effects, "enabled", return_value=False):
            btn._animate_hover(1)
            btn._animate_press(1)
            btn._start_ripple()
            self.assertIsNone(btn._btn_hover_tween)
            self.assertIsNone(btn._press_tween)
            self.assertIsNone(btn._ripple_tween)
        btn._ripple = .5
        btn._paint()
        self.assertTrue(btn.find_withtag("sweep"))
        self.assertEqual(btn.type(btn.find_all()[-1]), "text")
        btn.configure(state="disabled")
        self.assertFalse(btn.find_withtag("sweep"))

    def test_startup_seek_reuses_geometry_and_clamps_readout(self):
        from crawler.ui.startup import StartupScreen
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(_destroy_root, root)
        splash = StartupScreen(root, Path.cwd(), None)
        self.addCleanup(splash.destroy)
        canvas = splash._canvas
        items = canvas.find_all()
        slices = canvas.find_withtag("scan")
        ridge = slices[len(slices) // 2]
        first = canvas.coords(ridge)
        splash._on_progress(.48)
        self.assertNotEqual(canvas.coords(ridge), first)
        splash._on_progress(1.1)
        self.assertEqual(canvas.itemcget("reading", "text"), "100%")
        splash._on_progress(-.2)
        self.assertEqual(canvas.itemcget("reading", "text"), "000%")
        self.assertEqual(canvas.coords(ridge), first)
        self.assertEqual(canvas.find_all(), items)

    def test_startup_scene_can_be_skipped_and_jobs_stop(self):
        from crawler.ui.startup import StartupScreen
        app = self._make_app()
        splash = StartupScreen(app.root, app.base_dir, None)
        splash.show()
        splash._on_progress(.55)
        self.assertTrue(splash._canvas.find_withtag("scan"))
        splash._finish()
        self.assertFalse(splash.winfo_exists())
        self.assertEqual(float(app.root.attributes("-alpha")), 1.0)
        splash._finish()

    def test_process_map_and_rules_are_switchable(self):
        app = self._make_app()
        app._switch_view("flow")
        graph = app._process_map
        self.assertEqual(len(graph.stages()), 6)
        self.assertIn("text", graph.stages()[4].detail)
        graph.select(4)
        self.assertIn("text", graph.detail.get())
        app._show_process(False)
        self.assertEqual(app._pipe_canvas.winfo_manager(), "grid")
        app._show_process(True)
        self.assertEqual(graph.winfo_manager(), "grid")
        self.assertEqual(app._pipe_canvas.winfo_manager(), "")

    def test_assistant_plan_is_explicit_and_never_starts_on_apply(self):
        from crawler.collection_plan import make_plan
        app = self._make_app(Settings(site="quotes", simple_mode=True, effects="off"))
        with mock.patch.object(app, "_start") as start:
            app._apply_collection_plan(make_plan("quotes 前 2 页 8 条 导出为 Excel", app.config.sites))
            self.assertFalse(app._simple_mode)
            self.assertEqual(app.max_pages_var.get(), "2")
            self.assertEqual(app.limit_var.get(), "8")
            self.assertEqual(app.format_var.get(), "xlsx")
            start.assert_not_called()

    def test_library_filter_and_settings_navigation(self):
        from crawler.ui.site_library import SiteLibraryDialog
        from crawler.ui.settings_dialog import SettingsDialog
        app = self._make_app()
        library = SiteLibraryDialog(app.root, list(app.config.sites.values()), None, [], lambda _: None)
        library._query.set("missing-site")
        self.assertEqual(len(library._matches()), 0)
        library._query.set("QUOTES")
        self.assertEqual(library._matches()[0].key, "quotes")
        library.destroy()
        prefs = SettingsDialog(app.root, None, lambda _: None, base_dir=app.base_dir)
        prefs._select_section("网络覆盖")
        self.assertEqual(prefs._sections["网络覆盖"].winfo_manager(), "pack")
        self.assertFalse(prefs._sections["外观与采集"].winfo_manager())
        prefs.destroy()

    def test_assistant_invalidates_results_and_cancel_does_not_apply(self):
        from crawler.ui.assistant_dialog import AssistantDialog
        app = self._make_app()
        old = app.format_var.get()
        window = AssistantDialog(app)
        window.example("quotes 前 2 页 导出为 Excel")
        self.assertEqual(window.plan.fmt, "xlsx")
        window.prompt.set("quotes 前 1 页")
        self.assertIsNone(window.plan)
        window._apply()
        self.assertEqual(app.format_var.get(), old)
        window.destroy()
        self.assertTrue(window.cancel.is_set())

    def test_log_level_shortcuts_show_counts_and_clear(self):
        app = self._make_app()
        app._clear_log()
        app._append_many(["INFO hello", "ERROR problem", "WARNING slow", "done"])
        app._filter_level("错误")
        self.assertEqual(app.log.get("1.0", "end-1c").strip(), "ERROR problem")
        self.assertIn("4", app._log_badges["全部"].cget("text"))
        app._clear_log()
        self.assertIn("0", app._log_badges["错误"].cget("text"))

    def test_views_place_single_log_card(self):
        app = self._make_app()
        self.assertEqual(app._view, "collect")
        self.assertEqual(app._monitor_view.winfo_manager(), "grid")
        self.assertEqual(app._task_card.winfo_manager(), "grid")
        self.assertEqual(app._pipeline_view.winfo_manager(), "")
        self.assertEqual(app._log_card.winfo_manager(), "")

        app._switch_view("flow")
        self.assertEqual(app._pipeline_view.winfo_manager(), "grid")
        self.assertEqual(app._monitor_view.winfo_manager(), "")
        self.assertIs(app._log_card.grid_info()["in"], app._drawer_panes["log"])
        self.assertEqual(app._page_title_var.get(), "流水线")

        app._switch_view("log")
        self.assertIs(app._log_card.grid_info()["in"], app.left)
        self.assertEqual(app._pipeline_view.winfo_manager(), "")

        # 结果视图：日志在上、预览在下、中间是可拖动的分隔条
        app._switch_view("result")
        self.assertIs(app._log_card.grid_info()["in"], app.left)
        self.assertEqual(app._preview_card.winfo_manager(), "grid")
        self.assertEqual(app._sash.winfo_manager(), "grid")
        app._switch_view("site")
        self.assertEqual(app._log_card.winfo_manager(), "")
        self.assertEqual(app._sash.winfo_manager(), "")

    def test_drawer_toggle_and_tabs(self):
        app = self._make_app()
        app._switch_view("flow")
        app._set_right_visible(True)
        self.assertEqual(app._drawer.winfo_manager(), "grid")
        app._toggle_right_panel()
        self.assertEqual(app._drawer.winfo_manager(), "")
        self.assertEqual(app._pipe_drawer_link._text, "展开抽屉")
        self.assertFalse(app._drawer_log_visible())
        app._toggle_right_panel()
        self.assertEqual(app._drawer.winfo_manager(), "grid")
        self.assertTrue(app._drawer_log_visible())

        app._set_drawer_tab("activity")
        self.assertEqual(app._drawer_panes["activity"].winfo_manager(), "pack")
        self.assertEqual(app._drawer_panes["log"].winfo_manager(), "")
        # 原右侧栏的最近运行 / 登录态都还在抽屉里
        self.assertTrue(app._recent_box.winfo_exists())
        self.assertTrue(app._login_status_var.get())

    def test_pipeline_cards_follow_stage_and_open_editor(self):
        from crawler.ui.theme import ACCENT, FAINT, OK

        app = self._make_app()
        self.assertEqual(app._pipe_state(0), ("待命", FAINT))
        self.assertEqual(app._pipe_details(1)[0], "div.quote")
        self.assertEqual(app._pipe_details(2)[0], "未启用")
        self.assertIn("去重 text", app._pipe_details(3)[2])
        self.assertIn("text", app._pipe_details(1)[2])
        self.assertEqual(app._pipe_title_var.get(), "名言")

        app._set_hero_flow(2, "running")
        self.assertEqual(app._pipe_state(1), ("完成", OK))
        self.assertEqual(app._pipe_state(2), ("进行中", ACCENT))
        self.assertEqual(app._pipe_state(3), ("等待", FAINT))
        app._reset_hero_flow()
        self.assertEqual(app._pipe_state(2), ("待命", FAINT))

        with mock.patch.object(app, "_open_editor") as editor:
            app._open_pipe_stage(1)
            editor.assert_called_once_with(focus="列表页")
        with mock.patch.object(app, "_open_editor") as editor:
            app._open_pipe_stage(3)
            editor.assert_called_once_with(focus="去重与高级")

    def test_pipeline_drag_does_not_open_editor(self):
        app = self._make_app()
        app._pipe_rects = {0: (10.0, 10.0, 200.0, 150.0)}
        event = mock.Mock(x=50, y=50)
        # 窗口是隐藏的，画布只有 1px；给一个确定的尺寸才能算比例
        width, height = 800, 500
        canvas = app._pipe_canvas
        with mock.patch.object(canvas, "winfo_width", return_value=width), \
                mock.patch.object(canvas, "winfo_height", return_value=height), \
                mock.patch.object(app, "_open_editor") as editor:
            app._pipe_press(event)
            app._pipe_motion(mock.Mock(x=90, y=80))
            app._pipe_release(mock.Mock(x=90, y=80))
            editor.assert_not_called()
        fx, fy = app._pipe_frac[0]
        self.assertAlmostEqual(fx * width, 40, delta=0.5)
        self.assertAlmostEqual(fy * height, 30, delta=0.5)
        app._pipe_frac.clear()
        app._pipe_rects = {0: (10.0, 10.0, 200.0, 150.0)}
        with mock.patch.object(app, "_open_editor") as editor:
            app._pipe_press(event)
            app._pipe_release(event)
            editor.assert_called_once_with(focus="基本信息")

    def test_pipeline_layout_persists_per_site_and_resets(self):
        from crawler.ui.settings import Settings as S

        app = self._make_app()
        app._pipe_rects = {0: (10.0, 10.0, 200.0, 150.0)}
        canvas = app._pipe_canvas
        with mock.patch.object(canvas, "winfo_width", return_value=800), \
                mock.patch.object(canvas, "winfo_height", return_value=500):
            app._pipe_press(mock.Mock(x=50, y=50))
            app._pipe_motion(mock.Mock(x=110, y=90))
            app._pipe_release(mock.Mock(x=110, y=90))
        self.assertIn("quotes", app._pipe_layouts)
        flat = app._pipe_layouts["quotes"]
        self.assertEqual(len(flat), 8)
        self.assertTrue(flat[0] > 0 and flat[1] > 0)
        # 随设置文件往返
        saved = app._collect_settings()
        again = S.from_dict(saved.to_dict())
        self.assertEqual(again.pipeline_layout["quotes"], flat)
        # 重新打开：同一站点恢复位置
        app._load_pipe_layout()
        self.assertAlmostEqual(app._pipe_frac[0][0], flat[0])
        # 复位：清掉内存与存档
        app._reset_pipe_layout()
        self.assertEqual(app._pipe_frac, {})
        self.assertNotIn("quotes", app._pipe_layouts)
        # 坏数据直接丢
        bad = S.from_dict({"pipeline_layout": {"a": [1, 2], "b": "x", "c": [0.1] * 8}})
        self.assertEqual(list(bad.pipeline_layout), ["c"])

    def test_pipeline_routes_are_orthogonal_with_arrows(self):
        app = self._make_app()
        a, b = (0.0, 0.0, 100.0, 80.0), (140.0, 30.0, 240.0, 110.0)
        points, end, direction = app._pipe_route(a, b)
        self.assertEqual(direction, (1, 0))
        self.assertEqual(end, (140.0, 70.0))
        # 每一段不是横线就是竖线
        for i in range(0, len(points) - 2, 2):
            self.assertTrue(
                points[i] == points[i + 2] or points[i + 1] == points[i + 3]
            )
        _pts, _end, direction = app._pipe_route(b, (0.0, 130.0, 100.0, 200.0))
        self.assertIn(direction, ((-1, 0), (0, 1)))
        # 重叠时退回直连，不画箭头
        self.assertEqual(app._pipe_route(a, a)[2], (0, 0))

    def test_log_header_compacts_inside_drawer(self):
        app = self._make_app()
        app._switch_view("flow")
        self.assertTrue(app._log_head_compact)
        self.assertEqual(app._log_filters.master, app._log_head)
        self.assertIs(app._log_filters.pack_info()["in"], app._log_head)
        app._switch_view("log")
        self.assertFalse(app._log_head_compact)
        self.assertIs(app._log_filters.pack_info()["in"], app._log_head_row1)

    def test_page_header_has_no_stray_numbering(self):
        app = self._make_app()
        for view in ("collect", "flow", "site", "log", "result"):
            app._switch_view(view)
            self.assertNotRegex(app.header._section_var.get(), r"\d")

    def test_overview_history_scope_and_site_switch(self):
        from dataclasses import replace
        from crawler.history import record_run

        app = self._make_app()
        app.config.sites["other"] = replace(app._current_site(), key="other", unique_by=[])
        record_run(app.base_dir, kind="run", site="quotes", items=42, ok=True)
        for i in range(24):
            record_run(app.base_dir, kind="run", site="other", items=i, ok=True)
        app._refresh_monitor()
        self.assertEqual([item["items"] for item in app._trend_series()], [42])
        app._set_trend_scope("all")
        self.assertEqual(len(app._trend_series()), 20)
        self.assertEqual(app._monitor_values["items"][0].get(), "42")
        app._set_trend_scope("site")
        app._set_metric("items", 100)
        app.output_size_var.set("10 KB")
        app._reload_sites(select="other")
        self.assertEqual(app._monitor_values["items"][0].get(), "23")
        self.assertEqual(app._trend_series()[0]["items"], 4)
        self.assertEqual(app.output_size_var.get(), "—")
        self.assertNotIn("items", app._metric_jobs)
        self.assertEqual(app._monitor_captions["dups"].get(), "未设去重键")

    def test_offline_shortcut_never_falls_back_to_online_site(self):
        app = self._make_app()
        with mock.patch.object(app, "_start") as start, mock.patch.object(app, "_toast") as toast:
            app._quick_demo()
        start.assert_not_called()
        toast.assert_called_once()
        self.assertEqual(app._selected_key(), "quotes")

    def test_offline_shortcut_limits_simple_mode_and_skips_network_settings(self):
        app = self._make_app(Settings(site="quotes", simple_mode=True, effects="off"))
        app.bundled_dir = Path(__file__).resolve().parents[1]
        self.addCleanup(app.shutdown)
        self.assertTrue(app._ensure_demo_site())
        with mock.patch.object(app, "_network_overrides") as overrides, \
                mock.patch("crawler.ui.panels.crawl.threading.Thread") as worker:
            app._quick_demo()
        worker.return_value.start.assert_called_once()
        self.assertEqual(app._limit_run, 3)
        overrides.assert_not_called()

    def test_quality_center_scopes_and_expired_review(self):
        from crawler.quality_review import QualityReview
        from crawler.ui.quality_dialog import QualityDialog

        app = self._make_app()
        review = QualityReview(app._current_site())
        review.capture('<div class="quote"><b>示例</b></div>', "", [{"text": ""}])
        app._set_quality_review(review)
        self.assertTrue(app._quality_strip.winfo_manager())
        dialog = QualityDialog(app.root, review, app.config_path, app.settings, app.base_dir, lambda: None)
        self.addCleanup(dialog.destroy)
        self.assertEqual(dialog.selected, "text")
        dialog._select_scope("output")
        self.assertEqual(dialog.scope, "output")
        dialog._select_scope("first")
        self.assertEqual(dialog.selector.get(), "span.text")
        dialog.selector.set("b")
        self.assertIsNone(dialog.plan)
        self.assertFalse(dialog.apply._enabled)
        dialog._responses.put(("b", mock.Mock(name="text", before=0, after=1, total=1, examples=["示例"]), ""))
        dialog._poll()
        self.assertTrue(dialog.apply._enabled)
        with mock.patch("crawler.ui.quality_dialog.messagebox.askyesno", return_value=False), \
                mock.patch.object(dialog, "_start") as start:
            dialog._confirm()
            start.assert_not_called()
        dialog.selector.set("span")
        self.assertFalse(dialog.apply._enabled)
        self.assertIsNone(dialog.plan)
        app._set_running(True)
        self.assertFalse(app._quality_strip.winfo_manager())
        self.assertIsNone(app._quality_review)

    def test_overview_shortcuts_and_run_controls(self):
        app = self._make_app(Settings(site="quotes", simple_mode=True, effects="off"))
        self.assertTrue(app._quick_card.winfo_manager())
        self.assertFalse(app.stop_btn.winfo_manager())
        self.assertFalse(app.pause_btn.winfo_manager())
        app._set_running(True)
        self.assertFalse(app._quick_card.winfo_manager())
        self.assertTrue(app.stop_btn.winfo_manager())
        self.assertTrue(app.pause_btn.winfo_manager())
        app._set_running(False)
        self.assertTrue(app._quick_card.winfo_manager())
        self.assertFalse(app.stop_btn.winfo_manager())
        app._toggle_ui_mode()
        self.assertFalse(app._quick_card.winfo_manager())
        self.assertTrue(app._options_row.winfo_manager())

    def test_overview_diagnosis_survives_view_change(self):
        from crawler.crawl_diagnostics import CrawlDiagnosis

        app = self._make_app()
        app._retry_ctx = {"site": "quotes"}
        diagnosis = CrawlDiagnosis("field_drift", "首屏字段填充率下降", "text 100% → 0%")
        app._show_selector_diagnosis(diagnosis)
        app._switch_view("log")
        app._switch_view("collect")
        self.assertTrue(app._overview_alert.winfo_manager())
        self.assertIn("100% → 0%", app._diag_detail_var.get())
        app._set_running(True)
        self.assertFalse(app._overview_alert.winfo_manager())

    def test_monitor_cards_fall_back_to_last_run(self):
        history = [
            {"time": "2026-11-28 21:05", "site": "quotes", "items": 42,
             "errors": 2, "elapsed": 6.5, "output": "data"},
            {"time": "2026-11-27 20:00", "site": "quotes", "items": 30,
             "errors": 0, "elapsed": 4.0, "output": "data"},
        ]
        app = self._make_app(
            Settings(site="quotes", simple_mode=False, history=history, effects="off")
        )
        value_var, _label = app._monitor_values["items"]
        self.assertEqual(value_var.get(), "42")
        self.assertIn("上一轮", app._monitor_captions["items"].get())
        self.assertEqual(app._monitor_values["errors"][0].get(), "2")
        # 去重数不在历史里：不编造，显示占位，说明里给出当前站点的去重键
        self.assertEqual(app._monitor_values["dups"][0].get(), "—")
        self.assertEqual(app._monitor_captions["dups"].get(), "去重键 text")

        app.metric_vars["items"].set("7")
        self.assertEqual(value_var.get(), "7")
        self.assertEqual(app._monitor_captions["items"].get(), "本次运行")

        series = app._trend_series()
        self.assertEqual([entry["items"] for entry in series], [30, 42])
        app._draw_trend()
        self.assertEqual(app._trend_total_var.get(), "近 2 轮 · 共 72 条")
        app._set_trend_mode("elapsed")
        self.assertEqual(app._trend_total_var.get(), "近 2 轮 · 平均 5.2s")

    def test_nice_ceiling(self):
        from crawler.ui.panels.monitor import _nice_ceiling

        self.assertEqual(_nice_ceiling(0), 1.0)
        self.assertEqual(_nice_ceiling(42), 50)
        self.assertEqual(_nice_ceiling(120), 200)
        self.assertEqual(_nice_ceiling(0.4), 0.5)


class TypographyTest(unittest.TestCase):
    """《流浪地球》式字体：随包 OFL 字体、标题黑体、读数加宽体，缺字可回退。"""

    def test_bundled_fonts_ship_with_license(self):
        from crawler.ui import theme

        root = Path(theme.__file__).resolve().parents[2] / "assets" / "fonts"
        for family, filename in theme.BUNDLED_FONTS.items():
            self.assertTrue((root / filename).is_file(), family)
        self.assertTrue((root / "NOTICE.md").is_file())
        licenses = list(root.glob("OFL-*.txt"))
        self.assertEqual(len(licenses), len(theme.BUNDLED_FONTS))
        for item in licenses:
            self.assertIn("SIL OPEN FONT LICENSE", item.read_text(encoding="utf-8").upper())

    def test_bundled_fonts_can_be_switched_off(self):
        from crawler.ui import theme

        with mock.patch.dict("os.environ", {"CRAWLER_BUNDLED_FONTS": "0"}):
            self.assertEqual(theme.load_bundled_fonts(), [])

    def test_roles_use_heiti_headings_and_wide_readouts(self):
        from crawler.ui import theme

        for font in (theme.FONT_PAGE_TITLE, theme.FONT_SECTION, theme.FONT_TITLE):
            self.assertEqual(font[0], theme.HEITI)
            self.assertIn("bold", font)
        for font in (theme.FONT_METRIC, theme.FONT_NUMBER, theme.FONT_KICKER):
            self.assertEqual(font[0], theme.TECH_WIDE)
        self.assertGreater(theme.FONT_METRIC[1], theme.FONT_NUMBER[1])

    def test_wide_face_rescales_when_michroma_is_missing(self):
        from crawler.ui import theme

        with mock.patch.object(theme, "TECH_WIDE", "Segoe UI"):
            self.assertEqual(theme._wide(10), ["Segoe UI", 13])
        with mock.patch.object(theme, "TECH_WIDE", "Michroma"):
            self.assertEqual(theme._wide(10), ["Michroma", 10])


class EffectsAndBackdropTest(unittest.TestCase):
    """动效强度与背景样式：可持久化、系统减少动画优先、纯色可回退。"""

    def tearDown(self):
        effects.configure("simple", "grid")

    def _make_app(self, **overrides):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name) / "app"
        config_dir = base / "config"
        config_dir.mkdir(parents=True)
        config_path = config_dir / "sites.yaml"
        config_path.write_text(_QUOTES_YAML, encoding="utf-8")
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(_destroy_root, root)
        settings = Settings(site="quotes", simple_mode=False, **overrides)
        return CrawlerApp(
            root, base, config_path, load_config(config_path), settings=settings
        )

    def test_defaults_roundtrip_and_bad_values(self):
        fresh = Settings()
        self.assertEqual((fresh.effects, fresh.background), ("simple", "grid"))
        data = Settings(effects="rich", background="orbit").to_dict()
        again = Settings.from_dict(data)
        self.assertEqual((again.effects, again.background), ("rich", "orbit"))
        broken = Settings.from_dict({"effects": "ultra", "background": 7})
        self.assertEqual((broken.effects, broken.background), ("simple", "grid"))
        # 旧版设置文件没有这两个字段：沿用默认
        old = Settings.from_dict({"site": "quotes"})
        self.assertEqual((old.effects, old.background), ("simple", "grid"))

    def test_preferences_persist_to_settings_json_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            self.assertTrue(save_settings(path, Settings(effects="off", background="plain")))
            loaded = load_settings(path)
            self.assertEqual((loaded.effects, loaded.background), ("off", "plain"))
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(raw["effects"], "off")

    def test_system_reduced_motion_overrides_every_level(self):
        effects.configure("rich", "orbit")
        self.assertEqual(effects.level(), "rich")
        self.assertTrue(effects.enabled("rich"))
        with mock.patch.object(motion, "REDUCED_MOTION", True):
            self.assertEqual(effects.level(), "off")
            self.assertFalse(effects.enabled("simple"))
            self.assertEqual(effects.preferred_level(), "rich")
        effects.configure("off", "grid")
        self.assertFalse(effects.enabled("simple"))
        effects.configure("simple", "grid")
        self.assertTrue(effects.enabled("simple"))
        self.assertFalse(effects.enabled("rich"))

    def test_reduced_motion_stops_loops_trend_and_flow(self):
        app = self._make_app(effects="rich", background="orbit")
        self.assertTrue(app._fx_should_run())
        with mock.patch.object(motion, "REDUCED_MOTION", True):
            self.assertFalse(app._fx_should_run())
            self.assertFalse(app._pipe_should_animate())
            app._start_trend_intro()
            self.assertEqual(app._trend_progress, 1.0)
            self.assertIsNone(app._trend_tween)
        app._stop_fx_loop()

    def test_number_ticker_counts_up_then_lands_exactly(self):
        app = self._make_app(effects="simple")
        var = tk.StringVar(master=app.root, value="—")
        ticker = effects.NumberTicker(app.root, var)
        ticker.set("25")
        self.assertNotEqual(var.get(), "25")  # 还在滚动途中
        current_tween = ticker._tween
        ticker.set("25")
        self.assertIs(ticker._tween, current_tween)
        # 不跑事件循环：把时钟拨快，直接驱动补间的最后一帧
        later = time.perf_counter() + 10
        with mock.patch.object(motion.time, "perf_counter", return_value=later):
            ticker._tween._tick()
        self.assertEqual(var.get(), "25")
        effects.configure("off", "grid")
        ticker.set("90")
        self.assertEqual(var.get(), "90")  # 关闭：立即写入
        ticker.set("12")
        self.assertEqual(var.get(), "12")
        ticker.set("n/a")
        self.assertEqual(var.get(), "n/a")

    def test_trend_draws_in_when_enabled(self):
        app = self._make_app(effects="simple")
        app._start_trend_intro()
        self.assertIsNotNone(app._trend_tween)
        app._trend_tween.cancel()
        effects.configure("off", "grid")
        app._start_trend_intro()
        self.assertEqual(app._trend_progress, 1.0)

    def test_background_styles_paint_and_plain_falls_back(self):
        app = self._make_app(effects="rich", background="orbit")
        head, main = app._head_canvas, app._main_canvas
        with mock.patch.object(head, "winfo_width", return_value=900), \
                mock.patch.object(head, "winfo_height", return_value=90), \
                mock.patch.object(main, "winfo_width", return_value=900), \
                mock.patch.object(main, "winfo_height", return_value=600):
            head.paint()
            self.assertGreater(len(head.find_withtag("bd")), 20)
            self.assertTrue(head.find_withtag("sat92"))
            effects.configure("rich", "grid")
            head.paint()
            main.paint()
            self.assertGreater(len(main.find_withtag("bd")), 5)
            self.assertFalse(head.find_withtag("sat92"))
            effects.configure("rich", "plain")
            head.paint()
            main.paint()
            self.assertEqual(len(head.find_withtag("bd")), 0)
            self.assertEqual(len(main.find_withtag("bd")), 0)
            # 纯色时环境动画循环也不再运行
            self.assertFalse(app._fx_should_run())

    def test_settings_dialog_saves_new_options(self):
        from crawler.ui.settings_dialog import SettingsDialog

        app = self._make_app()
        saved: list[Settings] = []
        dialog = SettingsDialog(app.root, app.settings, saved.append)
        self.addCleanup(lambda: dialog.winfo_exists() and dialog.destroy())
        self.assertEqual(dialog._effects_var.get(), "简洁（默认）")
        self.assertEqual(dialog._background_var.get(), "点阵（默认）")
        dialog._effects_var.set("丰富")
        dialog._background_var.set("星轨")
        with mock.patch.object(dialog, "_sync_api"):
            dialog._save()
        self.assertEqual((saved[0].effects, saved[0].background), ("rich", "orbit"))

    def test_apply_settings_applies_look_without_restart(self):
        app = self._make_app(effects="simple", background="grid")
        app._save_settings = lambda: True  # 不写真实文件
        app._apply_settings(
            Settings(site="quotes", simple_mode=False, effects="off", background="plain")
        )
        self.assertEqual(effects.preferred_level(), "off")
        self.assertEqual(effects.background(), "plain")
        self.assertFalse(app._fx_should_run())


class TweenSchedulingTest(unittest.TestCase):
    def test_custom_cadence_schedules_last_frame_at_duration(self):
        widget = mock.Mock()
        frames = []
        tween = motion.Tween(widget, 100, frames.append, motion.linear, frame_ms=30)
        with mock.patch.object(motion, "REDUCED_MOTION", False), \
                mock.patch.object(motion.time, "perf_counter", side_effect=(0, 0, 0.03, 0.06, 0.09, 0.1)):
            tween.start()
            for _ in range(4):
                widget.after.call_args.args[1]()

        self.assertEqual([call.args[0] for call in widget.after.call_args_list], [30, 30, 30, 10])
        self.assertEqual(frames, [0, 0.3, 0.6, 0.9, 1.0])


if __name__ == "__main__":
    unittest.main()
