"""启动入口测试：偏好写入 + 图形 / 命令行分流。"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import launcher_gui


class LauncherPreferencesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def _write(self, data):
        (self.dir / "settings.json").write_text(
            json.dumps(data), encoding="utf-8"
        )

    def test_motion_off_sets_reduced_motion(self):
        self._write({"motion": "off", "theme": "steel"})
        with mock.patch.dict(os.environ, {}, clear=True):
            launcher_gui._apply_saved_preferences(self.dir)
            self.assertEqual(os.environ["CRAWLER_REDUCED_MOTION"], "1")
            self.assertEqual(os.environ["CRAWLER_THEME"], "steel")

    def test_motion_on_sets_force_motion(self):
        self._write({"motion": "on"})
        with mock.patch.dict(os.environ, {}, clear=True):
            launcher_gui._apply_saved_preferences(self.dir)
            self.assertEqual(os.environ["CRAWLER_FORCE_MOTION"], "1")

    def test_auto_leaves_env_untouched(self):
        self._write({"motion": "auto", "theme": "orbital"})
        with mock.patch.dict(os.environ, {}, clear=True):
            launcher_gui._apply_saved_preferences(self.dir)
            self.assertNotIn("CRAWLER_REDUCED_MOTION", os.environ)
            self.assertNotIn("CRAWLER_FORCE_MOTION", os.environ)

    def test_bad_file_is_ignored(self):
        (self.dir / "settings.json").write_text("{ nope", encoding="utf-8")
        with mock.patch.dict(os.environ, {}, clear=True):
            launcher_gui._apply_saved_preferences(self.dir)
            self.assertNotIn("CRAWLER_THEME", os.environ)


class LauncherCliTest(unittest.TestCase):
    def test_config_argument_detection(self):
        self.assertTrue(launcher_gui._has_config_arg(["-c", "x.yaml"]))
        self.assertTrue(launcher_gui._has_config_arg(["--config", "x.yaml"]))
        self.assertTrue(launcher_gui._has_config_arg(["--config=x.yaml"]))
        self.assertFalse(launcher_gui._has_config_arg(["run", "quotes"]))

    def test_cli_injects_bundled_config(self):
        base = Path("C:/app")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            launcher_gui.Path, "cwd", return_value=Path(tmp)
        ), mock.patch.object(launcher_gui, "_show_console"), \
                mock.patch.object(launcher_gui, "_close_splash"), \
                mock.patch("crawler.cli.main", return_value=0) as cli_main:
            launcher_gui._cli_main(base, ["list"])
        argv = cli_main.call_args[0][0]
        self.assertEqual(
            argv, ["--config", str(base / "config" / "sites.yaml"), "list"]
        )

    def test_cli_prefers_cwd_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            config = cwd / "config" / "sites.yaml"
            config.parent.mkdir(parents=True)
            config.write_text("sites: []\n", encoding="utf-8")
            with mock.patch.object(
                launcher_gui.Path, "cwd", return_value=cwd
            ), mock.patch.object(launcher_gui, "_show_console"), \
                    mock.patch.object(launcher_gui, "_close_splash"), \
                    mock.patch("crawler.cli.main", return_value=0) as cli_main:
                launcher_gui._cli_main(Path("C:/app"), ["list"])
        self.assertEqual(
            cli_main.call_args[0][0], ["--config", str(config), "list"]
        )

    def test_cli_keeps_explicit_config(self):
        base = Path("C:/app")
        with mock.patch.object(launcher_gui, "_show_console"), \
                mock.patch.object(launcher_gui, "_close_splash"), \
                mock.patch("crawler.cli.main", return_value=0) as cli_main:
            launcher_gui._cli_main(base, ["--config", "mine.yaml", "list"])
        self.assertEqual(
            cli_main.call_args[0][0], ["--config", "mine.yaml", "list"]
        )

    def test_main_dispatches_cli_mode(self):
        base = Path("C:/app")
        argv = ["WebCrawler.exe", "--cli", "list"]
        with mock.patch.object(sys, "argv", argv), \
                mock.patch.object(launcher_gui, "_resolve_base_dir", return_value=base), \
                mock.patch.object(launcher_gui, "_cli_main", return_value=7) as cli:
            self.assertEqual(launcher_gui.main(), 7)
        cli.assert_called_once_with(base, ["list"])


if __name__ == "__main__":
    unittest.main()
