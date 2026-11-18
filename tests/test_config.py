"""配置解析的单元测试：重点验证"错误配置要在加载时就报错"。"""

import tempfile
import unittest
from pathlib import Path

import yaml

from crawler.config import ConfigError, load_config


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

        self.data = {
            "defaults": {"delay": 2.5, "max_pages": 2},
            "sites": {
                "demo": {
                    "name": "演示",
                    "start_urls": "https://example.com/list",   # 允许写成单个字符串
                    "list": {
                        "container": "div.item",
                        "fields": {
                            "title": "h2",                       # 字符串简写
                            "link": {"selector": "a", "attr": "href"},
                        },
                    },
                    "next": {"selector": "a.next", "attr": "href"},
                }
            },
        }

    def write(self, data):
        path = self.root / "sites.yaml"
        # sort_keys=False：YAML 的键顺序就是字段输出顺序，测试里也要保持
        path.write_text(
            yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        return path

    def load(self, data=None):
        return load_config(self.write(data if data is not None else self.data))

    # ------------------------------------------------------------------

    def test_site_variables_are_parsed(self):
        data = {
            "sites": {
                "demo": {
                    "name": "演示",
                    "variables": {"oid": "123", "root": "456"},
                    "start_urls": "https://example.com/list?oid={oid}&root={root}",
                    "list": {"container": "div.item", "fields": {"title": "h2"}},
                }
            }
        }
        site = self.load(data).get("demo")
        self.assertEqual(site.variables, {"oid": "123", "root": "456"})

    def test_unknown_placeholder_is_rejected(self):
        data = {
            "sites": {
                "demo": {
                    "start_urls": "https://example.com/list?oid={oid}",
                    "list": {"container": "div.item", "fields": {"title": "h2"}},
                }
            }
        }
        with self.assertRaises(ConfigError) as ctx:
            self.load(data)
        self.assertIn("oid", str(ctx.exception))

    def test_reserved_variable_name_is_rejected(self):
        data = {
            "sites": {
                "demo": {
                    "variables": {"keyword": "x"},
                    "start_urls": "https://example.com/",
                    "list": {"container": "div.item", "fields": {"title": "h2"}},
                }
            }
        }
        with self.assertRaises(ConfigError) as ctx:
            self.load(data)
        self.assertIn("保留", str(ctx.exception))

    def test_invalid_variable_name_is_rejected(self):
        data = {
            "sites": {
                "demo": {
                    "variables": {"1bad": "x"},
                    "start_urls": "https://example.com/",
                    "list": {"container": "div.item", "fields": {"title": "h2"}},
                }
            }
        }
        with self.assertRaises(ConfigError):
            self.load(data)

    def test_bilibili_cursor_preset(self):
        root = Path(__file__).resolve().parents[1]
        config = load_config(root / "config" / "sites.yaml")
        site = config.get("bilibili_reply_main")
        self.assertEqual(site.cursor.path, "data.cursor.next")
        self.assertEqual(site.cursor.start, "0")
        self.assertEqual(site.cursor.end_path, "data.cursor.is_end")
        self.assertEqual(site.max_pages, 5)
        self.assertTrue(any("{cursor}" in url for url in site.start_urls))
        self.assertEqual(site.unique_by, ["rpid"])
        self.assertEqual(
            site.list_rule.all_containers, ["data.replies", "data.top_replies"]
        )

    def test_cursor_rule_is_parsed(self):
        data = {
            "sites": {
                "demo": {
                    "source": "json",
                    "start_urls": "https://api.example.com/items?next={cursor}",
                    "cursor": {
                        "path": "data.cursor",
                        "start": "0",
                        "end_path": "data.is_end",
                    },
                    "list": {"container": "data.items", "fields": {"id": "id"}},
                    "max_pages": 5,
                }
            }
        }
        site = self.load(data).get("demo")
        self.assertEqual(site.cursor.path, "data.cursor")
        self.assertEqual(site.cursor.start, "0")
        self.assertEqual(site.cursor.end_path, "data.is_end")
        self.assertTrue(site.paged_by_cursor)

    def test_cursor_requires_placeholder(self):
        data = {
            "sites": {
                "demo": {
                    "source": "json",
                    "start_urls": "https://api.example.com/items",
                    "cursor": {"path": "data.cursor"},
                    "list": {"container": "data.items", "fields": {"id": "id"}},
                }
            }
        }
        with self.assertRaises(ConfigError) as ctx:
            self.load(data)
        self.assertIn("{cursor}", str(ctx.exception))

    def test_cursor_rejected_for_html(self):
        data = {
            "sites": {
                "demo": {
                    "source": "html",
                    "start_urls": "https://example.com/?next={cursor}",
                    "cursor": {"path": "data.cursor"},
                    "list": {"container": "div.item", "fields": {"title": "h2"}},
                }
            }
        }
        with self.assertRaises(ConfigError) as ctx:
            self.load(data)
        self.assertIn("JSON", str(ctx.exception))

    def test_cursor_conflicts_with_page(self):
        data = {
            "sites": {
                "demo": {
                    "source": "json",
                    "start_urls": "https://api.example.com/items?p={page}&next={cursor}",
                    "cursor": {"path": "data.cursor"},
                    "list": {"container": "data.items", "fields": {"id": "id"}},
                }
            }
        }
        with self.assertRaises(ConfigError) as ctx:
            self.load(data)
        self.assertIn("不能同时", str(ctx.exception))

    def test_defaults_are_merged(self):
        site = self.load().get("demo")
        self.assertEqual(site.delay, 2.5)
        self.assertEqual(site.max_pages, 2)
        self.assertEqual(site.timeout, 20.0)
        self.assertTrue(site.respect_robots)

    def test_string_field_shorthand(self):
        site = self.load().get("demo")
        self.assertEqual(site.list_rule.fields["title"].selector, "h2")
        self.assertEqual(site.list_rule.fields["title"].attr, "text")

    def test_field_alternates_are_parsed(self):
        data = {
            "sites": {
                "demo": {
                    "start_urls": "https://example.com/list",
                    "list": {
                        "container": "div.item",
                        "fields": {
                            "title": {
                                "selector": "h2",
                                "alternates": ["h3", ".title"],
                            }
                        },
                    },
                }
            }
        }
        site = self.load(data).get("demo")
        self.assertEqual(
            site.list_rule.fields["title"].alternates, ["h3", ".title"]
        )

    def test_json_source_uses_dot_paths(self):
        data = {
            "sites": {
                "api": {
                    "name": "接口",
                    "source": "json",
                    "start_urls": "https://example.com/api",
                    "list": {
                        "container": "data.list",
                        "fields": {
                            "title": "title",
                            "author": "owner.name",
                            "play": {"path": "stat.view", "default": 0},
                        },
                    },
                }
            }
        }
        site = self.load(data).get("api")
        self.assertEqual(site.source, "json")
        self.assertEqual(site.list_rule.container, "data.list")
        self.assertEqual(site.list_rule.fields["author"].selector, "owner.name")
        self.assertEqual(site.list_rule.fields["play"].default, "0")
        self.assertIsNone(site.next_rule)

    def test_json_field_regex_must_compile(self):
        data = {
            "sites": {
                "api": {
                    "source": "json",
                    "start_urls": "https://example.com/api",
                    "list": {
                        "container": "data.list",
                        "fields": {"title": {"path": "title", "regex": "("}},
                    },
                }
            }
        }
        with self.assertRaises(ConfigError):
            self.load(data)

    def test_json_source_cannot_page(self):
        data = {
            "sites": {
                "api": {
                    "source": "json",
                    "start_urls": "https://example.com/api",
                    "max_pages": 2,
                    "list": {"container": "data.list", "fields": {"title": "title"}},
                }
            }
        }
        with self.assertRaises(ConfigError):
            self.load(data)

    def test_html_replace_pairs_are_normalized(self):
        data = {
            "sites": {
                "shop": {
                    "start_urls": "https://example.com/",
                    "list": {
                        "container": "div.item",
                        "fields": {
                            "price": {
                                "selector": "p.price",
                                "replace": [["￥", ""], ["元", ""]],
                            }
                        },
                    },
                }
            }
        }
        site = self.load(data).get("shop")
        self.assertEqual(
            site.list_rule.fields["price"].replace,
            [("￥", ""), ("元", "")],
        )

    def test_replace_rejects_empty_old_value(self):
        data = {
            "sites": {
                "shop": {
                    "start_urls": "https://example.com/",
                    "list": {
                        "container": "div.item",
                        "fields": {"price": {"selector": "p", "replace": [["", "x"]]}},
                    },
                }
            }
        }
        with self.assertRaises(ConfigError):
            self.load(data)

    def test_json_replace_is_supported(self):
        data = {
            "sites": {
                "api": {
                    "source": "json",
                    "start_urls": "https://example.com/api",
                    "list": {
                        "container": "data.list",
                        "fields": {
                            "price": {"path": "price", "replace": {"￥": ""}}
                        },
                    },
                }
            }
        }
        site = self.load(data).get("api")
        self.assertEqual(site.list_rule.fields["price"].replace, [("￥", "")])

    def test_json_source_rejects_next(self):
        data = {
            "sites": {
                "api": {
                    "source": "json",
                    "start_urls": "https://example.com/api",
                    "list": {"container": "data.list", "fields": {"title": "title"}},
                    "next": {"selector": "a.next", "attr": "href"},
                }
            }
        }
        with self.assertRaises(ConfigError):
            self.load(data)

    def test_start_urls_may_be_string(self):
        self.assertEqual(self.load().get("demo").start_urls, ["https://example.com/list"])

    def test_output_defaults_to_data_dir(self):
        self.assertEqual(self.load().get("demo").output, "data/demo")

    def test_field_names_include_detail_fields(self):
        self.data["sites"]["demo"]["detail"] = {
            "url_from": "link",
            "fields": {"author": "span.author"},
        }
        self.assertEqual(
            self.load().get("demo").field_names, ["title", "link", "author"]
        )

    def test_headers_are_merged(self):
        self.data["sites"]["demo"]["headers"] = {"X-Test": "1"}
        headers = self.load().get("demo").headers
        self.assertEqual(headers["X-Test"], "1")
        self.assertIn("Accept-Language", headers)

    def test_unknown_site_key_rejected(self):
        self.data["sites"]["demo"]["contanier"] = "div.item"   # 故意拼错
        with self.assertRaises(ConfigError) as ctx:
            self.load()
        self.assertIn("contanier", str(ctx.exception))

    def test_unknown_field_option_rejected(self):
        self.data["sites"]["demo"]["list"]["fields"]["title"] = {
            "selector": "h2",
            "multipl": True,   # 故意拼错
        }
        with self.assertRaises(ConfigError) as ctx:
            self.load()
        self.assertIn("multipl", str(ctx.exception))

    def test_unknown_unique_by_rejected(self):
        self.data["sites"]["demo"]["unique_by"] = ["titel"]   # 字段名拼错
        with self.assertRaises(ConfigError):
            self.load()

    def test_detail_url_from_must_exist(self):
        self.data["sites"]["demo"]["detail"] = {
            "url_from": "url",   # 列表字段里没有 url
            "fields": {"x": "p"},
        }
        with self.assertRaises(ConfigError):
            self.load()


    def test_max_pages_without_next_rejected(self):
        del self.data["sites"]["demo"]["next"]
        with self.assertRaises(ConfigError):
            self.load()

    def test_missing_sites_rejected(self):
        with self.assertRaises(ConfigError):
            self.load({"defaults": {}})

    def test_unknown_site_lists_available_keys(self):
        with self.assertRaises(ConfigError) as ctx:
            self.load().get("nope")
        self.assertIn("demo", str(ctx.exception))


    def test_start_urls_string_must_be_http(self):
        self.data["sites"]["demo"]["start_urls"] = "ftp://example.com/list"
        with self.assertRaises(ConfigError) as ctx:
            self.load()
        self.assertIn("start_urls", str(ctx.exception))

    def test_start_urls_list_rejects_blank(self):
        self.data["sites"]["demo"]["start_urls"] = [
            "https://ok.example/",
            "not-a-url",
        ]
        with self.assertRaises(ConfigError):
            self.load()

    def test_invalid_container_selector_rejected(self):
        self.data["sites"]["demo"]["list"]["container"] = "div["
        with self.assertRaises(ConfigError) as ctx:
            self.load()
        self.assertIn("container", str(ctx.exception))

    def test_invalid_field_selector_rejected(self):
        self.data["sites"]["demo"]["list"]["fields"]["title"] = "h2["
        with self.assertRaises(ConfigError) as ctx:
            self.load()
        self.assertIn("title", str(ctx.exception))

    def test_invalid_next_selector_rejected(self):
        self.data["sites"]["demo"]["next"] = {"selector": "a[", "attr": "href"}
        with self.assertRaises(ConfigError) as ctx:
            self.load()
        self.assertIn("next", str(ctx.exception))

    def test_invalid_wait_until_rejected(self):
        self.data["sites"]["demo"]["wait_until"] = "networkidle2"
        with self.assertRaises(ConfigError) as ctx:
            self.load()
        self.assertIn("wait_until", str(ctx.exception))


class BuiltinPresetTest(unittest.TestCase):
    """内置热门站点预设至少要在加载期通过校验。"""

    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        cls.config = load_config(root / "config" / "sites.yaml")

    def test_popular_presets_exist(self):
        for key in ("bilibili_ranking", "github_search", "stackoverflow_search"):
            self.assertIn(key, self.config.sites)

    def test_keyword_flags(self):
        self.assertFalse(self.config.get("bilibili_ranking").needs_keyword)
        self.assertTrue(self.config.get("github_search").needs_keyword)
        self.assertTrue(self.config.get("stackoverflow_search").needs_keyword)

    def test_aliases_are_configured(self):
        self.assertIn("b站热门", self.config.get("bilibili_ranking").aliases)
        self.assertIn("github", self.config.get("github_search").aliases)
        self.assertIn(
            "stackoverflow", self.config.get("stackoverflow_search").aliases
        )

    def test_json_containers(self):
        self.assertEqual(
            self.config.get("github_search").list_rule.container, "items"
        )
        self.assertEqual(
            self.config.get("stackoverflow_search").list_rule.container, "items"
        )
        self.assertEqual(
            self.config.get("bilibili_ranking").list_rule.container, "data.list"
        )


if __name__ == "__main__":
    unittest.main()
