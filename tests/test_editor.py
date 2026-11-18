# -*- coding: utf-8 -*-
"""Tests for visual site editor YAML helpers."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import yaml

from crawler.config import load_config
from crawler.ui.editor import (
    fields_from_yaml,
    fields_to_yaml,
    form_values_from_site,
    json_fields_to_yaml,
    site_dict_from_form,
    upsert_site,
)


class EditorHelperTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "sites.yaml"
        self.path.write_text(
            yaml.safe_dump(
                {
                    "defaults": {"delay": 1.0, "respect_robots": True},
                    "sites": {
                        "demo": {
                            "name": "Demo",
                            "start_urls": ["https://example.com/"],
                            "list": {
                                "container": "div.item",
                                "fields": {
                                    "title": "h2",
                                    "link": {"selector": "a", "attr": "href"},
                                },
                            },
                            "max_pages": 1,
                            "output": "data/demo",
                        }
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )

    def test_fields_round_trip_shorthand(self):
        rows = fields_from_yaml({"title": "h2", "link": {"selector": "a", "attr": "href"}})
        back = fields_to_yaml(rows)
        self.assertEqual(back["title"], "h2")
        self.assertEqual(back["link"]["attr"], "href")

    def test_upsert_edit_preserves_other_sites(self):
        site = site_dict_from_form(
            {
                "key": "demo",
                "name": "Demo2",
                "start_urls": "https://example.com/list",
                "container": "div.item",
                "list_fields": [
                    {"name": "title", "selector": "h1", "attr": "text",
                     "multiple": "0", "join": "", "regex": "", "default": ""}
                ],
                "next_selector": "",
                "next_attr": "href",
                "detail_url_from": "",
                "detail_fields": [],
                "unique_by": "title",
                "max_pages": 1,
                "delay": 1.5,
                "jitter": 0.2,
                "timeout": 15,
                "retries": 1,
                "respect_robots": True,
                "output": "data/demo",
                "encoding": "",
                "render": False,
                "wait_selector": "",
                "render_wait": 0,
            }
        )
        upsert_site(self.path, "demo", site, replace=True)
        cfg = load_config(self.path)
        self.assertEqual(cfg.get("demo").name, "Demo2")
        self.assertEqual(cfg.get("demo").list_rule.fields["title"].selector, "h1")
        self.assertEqual(cfg.get("demo").delay, 1.5)
        self.assertEqual(cfg.get("demo").unique_by, ["title"])

    def test_upsert_new_with_detail_and_next(self):
        site = site_dict_from_form(
            {
                "key": "news",
                "name": "News",
                "start_urls": "https://example.com/news\nhttps://example.com/news?p=2",
                "container": "article",
                "list_fields": [
                    {"name": "title", "selector": "h2", "attr": "text",
                     "multiple": "0", "join": "", "regex": "", "default": ""},
                    {"name": "link", "selector": "a", "attr": "href",
                     "multiple": "0", "join": "", "regex": "", "default": ""},
                ],
                "next_selector": "a.next",
                "next_attr": "href",
                "detail_url_from": "link",
                "detail_fields": [
                    {"name": "body", "selector": "div.content", "attr": "text",
                     "multiple": "0", "join": "", "regex": "", "default": ""},
                ],
                "unique_by": "title",
                "max_pages": 3,
                "delay": 1.0,
                "jitter": 0.1,
                "timeout": 20,
                "retries": 2,
                "respect_robots": False,
                "output": "data/news",
                "encoding": "",
                "render": False,
                "wait_selector": "",
                "render_wait": 0,
            }
        )
        upsert_site(self.path, "news", site, replace=False)
        cfg = load_config(self.path)
        self.assertIn("demo", cfg.sites)
        self.assertIn("news", cfg.sites)
        self.assertEqual(cfg.get("news").max_pages, 3)
        self.assertIsNotNone(cfg.get("news").next_rule)
        self.assertIsNotNone(cfg.get("news").detail)
        self.assertEqual(cfg.get("news").detail.url_from, "link")

    def test_edit_preserves_advanced_keys(self):
        """表单没有的高级键不能在「打开编辑器再保存」时被丢掉。"""
        raw = yaml.safe_load(self.path.read_text(encoding="utf-8"))["sites"]["demo"]
        raw["headers"] = {"Referer": "https://example.com/"}
        raw["user_agent"] = "MyBot/1.0"
        raw["render"] = True
        raw["wait_until"] = "networkidle"
        raw["storage_state"] = "state/demo.json"

        values = form_values_from_site("demo", raw)
        values["name"] = "Demo2"
        site = site_dict_from_form(values, raw)
        upsert_site(self.path, "demo", site, replace=True)

        cfg = load_config(self.path).get("demo")
        self.assertEqual(cfg.name, "Demo2")
        self.assertEqual(cfg.headers.get("Referer"), "https://example.com/")
        self.assertEqual(cfg.user_agent, "MyBot/1.0")
        self.assertEqual(cfg.wait_until, "networkidle")
        self.assertEqual(cfg.storage_state, "state/demo.json")

    def test_multi_container_and_request_round_trip(self):
        raw = yaml.safe_load(self.path.read_text(encoding="utf-8"))["sites"]["demo"]
        raw["list"] = {
            "containers": ["div.item", "div.pinned"],
            "fields": {"title": "h2"},
        }
        raw["request"] = {"method": "POST", "json": {"q": "{keyword}"}}
        raw["start_urls"] = ["https://example.com/search?q={keyword}"]
        raw.pop("next", None)

        values = form_values_from_site("demo", raw)
        self.assertEqual(values["container"], "div.item")
        self.assertEqual(values["containers"], "div.pinned")
        site = site_dict_from_form(values, raw)
        self.assertEqual(
            site["list"]["containers"], ["div.item", "div.pinned"]
        )
        self.assertEqual(site["request"], raw["request"])

        upsert_site(self.path, "demo", site, replace=True)
        cfg = load_config(self.path).get("demo")
        self.assertEqual(
            cfg.list_rule.all_containers, ["div.item", "div.pinned"]
        )
        self.assertEqual(cfg.request.method, "POST")

    def test_form_values_from_existing(self):
        raw = yaml.safe_load(self.path.read_text(encoding="utf-8"))["sites"]["demo"]
        values = form_values_from_site("demo", raw)
        self.assertEqual(values["container"], "div.item")
        self.assertEqual(values["source"], "html")
        self.assertTrue(any(r["name"] == "title" for r in values["list_fields"]))

    def test_json_fields_round_trip(self):
        rows = fields_from_yaml(
            {"title": {"path": "title", "default": "无", "replace": {"￥": ""}}}
        )
        self.assertEqual(rows[0]["selector"], "title")
        self.assertEqual(rows[0]["replace"], [["￥", ""]])
        back = json_fields_to_yaml(rows)
        self.assertEqual(back["title"]["path"], "title")
        self.assertEqual(back["title"]["default"], "无")
        self.assertEqual(back["title"]["replace"], [["￥", ""]])

        zero = fields_from_yaml({"play": {"path": "stat.view", "default": 0}})
        self.assertEqual(zero[0]["default"], "0")
        self.assertEqual(json_fields_to_yaml(zero)["play"]["default"], "0")

    def _json_values(self, max_pages: int = 1) -> dict:
        return {
            "key": "api",
            "name": "API",
            "source": "json",
            "start_urls": "https://example.com/api",
            "container": "data.list",
            "list_fields": [
                {
                    "name": "title",
                    "selector": "title",
                    "attr": "text",
                    "multiple": "0",
                    "join": "",
                    "regex": "",
                    "default": "",
                    "replace": [["【", "["], ["】", "]"]],
                }
            ],
            "next_selector": "",
            "next_attr": "href",
            "detail_url_from": "",
            "detail_fields": [],
            "unique_by": "title",
            "max_pages": max_pages,
            "delay": 0.0,
            "jitter": 0.0,
            "timeout": 10,
            "retries": 0,
            "respect_robots": True,
            "output": "data/api",
            "encoding": "",
            "render": False,
            "wait_selector": "",
            "render_wait": 0,
        }

    def test_json_site_form_roundtrip(self):
        site = site_dict_from_form(self._json_values())
        self.assertEqual(site["source"], "json")
        self.assertEqual(site["max_pages"], 1)
        self.assertNotIn("next", site)
        self.assertNotIn("detail", site)
        self.assertEqual(site["list"]["fields"]["title"]["path"], "title")
        self.assertEqual(
            site["list"]["fields"]["title"]["replace"],
            [["【", "["], ["】", "]"]],
        )

        upsert_site(self.path, "api", site, replace=False)
        cfg = load_config(self.path).get("api")
        self.assertEqual(cfg.source, "json")
        self.assertEqual(cfg.list_rule.fields["title"].selector, "title")
        self.assertEqual(cfg.list_rule.fields["title"].replace, [("【", "["), ("】", "]")])
        self.assertIsNone(cfg.next_rule)
        self.assertIsNone(cfg.detail)

    def test_json_site_rejects_multipage(self):
        with self.assertRaises(ValueError):
            site_dict_from_form(self._json_values(max_pages=2))

    def test_json_site_allows_page_template(self):
        values = self._json_values(max_pages=3)
        values["start_urls"] = "https://example.com/api?page={page}"
        site = site_dict_from_form(values)
        self.assertEqual(site["source"], "json")
        self.assertEqual(site["max_pages"], 3)

    def test_json_site_preserves_cursor_on_edit(self):
        values = self._json_values(max_pages=4)
        values["start_urls"] = "https://example.com/api?next={cursor}"
        base = {
            "cursor": {"path": "data.cursor", "start": "0", "end_path": "data.is_end"},
            "variables": {"oid": "1"},
        }
        site = site_dict_from_form(values, base)
        self.assertEqual(site["cursor"]["path"], "data.cursor")
        self.assertEqual(site["max_pages"], 4)

    def test_switching_json_to_html_drops_cursor(self):
        values = self._json_values(max_pages=1)
        values["source"] = "html"
        values["container"] = "div.item"
        base = {"cursor": {"path": "data.cursor"}}
        site = site_dict_from_form(values, base)
        self.assertNotIn("cursor", site)

    def test_reject_multipage_without_next(self):
        with self.assertRaises(ValueError):
            site_dict_from_form(
                {
                    "key": "x",
                    "name": "x",
                    "start_urls": "https://example.com/",
                    "container": "div",
                    "list_fields": [
                        {"name": "t", "selector": "span", "attr": "text",
                         "multiple": "0", "join": "", "regex": "", "default": ""}
                    ],
                    "next_selector": "",
                    "next_attr": "href",
                    "detail_url_from": "",
                    "detail_fields": [],
                    "unique_by": "",
                    "max_pages": 5,
                    "delay": 1,
                    "jitter": 0,
                    "timeout": 10,
                    "retries": 0,
                    "respect_robots": True,
                    "output": "data/x",
                    "encoding": "",
                    "render": False,
                    "wait_selector": "",
                    "render_wait": 0,
                }
            )


if __name__ == "__main__":
    unittest.main()
