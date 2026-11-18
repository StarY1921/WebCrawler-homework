# -*- coding: utf-8 -*-
"""Tests for the site wizard YAML helpers (no Tk required)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import yaml

from crawler.ui.wizard import append_site_to_yaml, build_list_site


class WizardHelperTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.path = self.root / "sites.yaml"
        self.path.write_text(
            yaml.safe_dump(
                {
                    "defaults": {"delay": 1.0},
                    "sites": {
                        "demo": {
                            "name": "Demo",
                            "start_urls": ["https://example.com/"],
                            "list": {
                                "container": "div.item",
                                "fields": {"title": "h2"},
                            },
                        }
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )

    def test_build_list_site_requires_next_when_multipage(self):
        with self.assertRaises(ValueError):
            build_list_site(
                name="x",
                start_url="https://example.com/",
                container="div.x",
                field_name="title",
                field_selector="h1",
                max_pages=3,
            )

    def test_append_site_and_reject_duplicate(self):
        site = build_list_site(
            name="News",
            start_url="https://example.com/news",
            container="article",
            field_name="title",
            field_selector="h2",
            link_selector="a",
            max_pages=1,
        )
        site["output"] = "data/news"
        append_site_to_yaml(self.path, "news", site)
        data = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        self.assertIn("news", data["sites"])
        title = data["sites"]["news"]["list"]["fields"]["title"]
        if isinstance(title, dict):
            self.assertEqual(title["selector"], "h2")
        else:
            self.assertEqual(title, "h2")
        self.assertIn("link", data["sites"]["news"]["list"]["fields"])
        with self.assertRaises(ValueError):
            append_site_to_yaml(self.path, "news", site)

    def test_reject_bad_key(self):
        site = build_list_site(
            name="x",
            start_url="https://example.com/",
            container="div",
            field_name="t",
            field_selector="span",
        )
        with self.assertRaises(ValueError):
            append_site_to_yaml(self.path, "1bad", site)


if __name__ == "__main__":
    unittest.main()
