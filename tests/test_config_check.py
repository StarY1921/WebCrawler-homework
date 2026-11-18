# -*- coding: utf-8 -*-
"""静态配置体检 check-config 测试：不联网。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import yaml

from crawler import cli
from crawler.config import load_config
from crawler.config_check import inspect_config


def write_config(root: Path, sites: dict) -> Path:
    path = root / "config" / "sites.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(
            {
                "defaults": {"delay": 0, "respect_robots": False},
                "sites": sites,
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    return path


def site(**overrides) -> dict:
    base = {
        "start_urls": ["https://example.com/list"],
        "list": {"container": "div.item", "fields": {"title": "h3"}},
        "unique_by": ["title"],
        "output": "data/demo",
    }
    base.update(overrides)
    return base


class ConfigCheckTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_clean_config_has_no_issues(self):
        path = write_config(self.root, {"demo": site()})
        report = inspect_config(load_config(path))
        self.assertTrue(report.ok)
        self.assertEqual(report.warnings, [])

    def test_warns_for_missing_unique_by_and_state(self):
        path = write_config(
            self.root,
            {
                "demo": site(
                    unique_by=[],
                    storage_state="data/nope.storage.json",
                )
            },
        )
        report = inspect_config(load_config(path))
        messages = " ".join(item.message for item in report.warnings)
        self.assertIn("unique_by", messages)
        self.assertIn("storage_state", messages)

    def test_warns_for_post_with_robots(self):
        path = write_config(
            self.root,
            {
                "demo": site(
                    respect_robots=True,
                    request={"method": "POST", "json": {"q": "{keyword}"}},
                    start_urls=["https://example.com/api?q={keyword}"],
                )
            },
        )
        report = inspect_config(load_config(path))
        self.assertTrue(
            any("robots" in item.message for item in report.warnings)
        )

    def test_warns_for_duplicate_output(self):
        path = write_config(
            self.root,
            {
                "a": site(output="data/same"),
                "b": site(output="data/same"),
            },
        )
        report = inspect_config(load_config(path))
        self.assertTrue(
            any("输出路径" in item.message for item in report.warnings)
        )

    def test_cli_exit_codes_and_json(self):
        path = write_config(self.root, {"demo": site(unique_by=[])})
        self.assertEqual(
            cli.main(["check-config", "-c", str(path)]), 0
        )
        self.assertEqual(
            cli.main(["check-config", "-c", str(path), "--strict"]), 1
        )
        code = cli.main(["check-config", "-c", str(path), "--json"])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
