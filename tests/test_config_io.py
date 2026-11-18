"""配置导入导出：合并 / 覆盖 / 跳过、坏配置不落盘。"""

import tempfile
import unittest
from pathlib import Path

import yaml

from crawler.config import ConfigError
from crawler.config_io import export_config, import_config


def _doc(*keys):
    return {
        "defaults": {"delay": 1.0},
        "sites": {
            key: {
                "name": key,
                "start_urls": [f"https://example.com/{key}"],
                "list": {"container": "div.item", "fields": {"t": "h2"}},
            }
            for key in keys
        },
    }


class ConfigIoTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.config = self.root / "config" / "sites.yaml"
        self.config.parent.mkdir(parents=True)
        self._write(self.config, _doc("a", "b"))

    def _write(self, path: Path, doc):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8"
        )

    def test_export_roundtrip(self):
        dest = self.root / "backup.yaml"
        summary = export_config(self.config, dest)
        self.assertEqual(summary["sites"], 2)
        text = dest.read_text(encoding="utf-8")
        self.assertIn("WebCrawler 站点配置导出", text)
        loaded = yaml.safe_load(text)
        self.assertEqual(set(loaded["sites"]), {"a", "b"})

    def test_import_merges_and_overwrites(self):
        source = self.root / "in.yaml"
        doc = _doc("b", "c")
        doc["sites"]["b"]["name"] = "b-new"
        self._write(source, doc)
        summary = import_config(self.config, source)
        self.assertEqual(summary, {"added": 1, "updated": 1, "skipped": 0, "total": 3})
        merged = yaml.safe_load(self.config.read_text(encoding="utf-8"))
        self.assertEqual(merged["sites"]["b"]["name"], "b-new")
        self.assertIn("c", merged["sites"])

    def test_keep_existing(self):
        source = self.root / "in.yaml"
        self._write(source, _doc("b", "c"))
        summary = import_config(self.config, source, keep_existing=True)
        self.assertEqual(summary["skipped"], 1)
        self.assertEqual(summary["added"], 1)
        merged = yaml.safe_load(self.config.read_text(encoding="utf-8"))
        self.assertEqual(merged["sites"]["b"]["name"], "b")

    def test_replace(self):
        source = self.root / "in.yaml"
        self._write(source, _doc("x"))
        summary = import_config(self.config, source, replace=True)
        self.assertEqual(summary["total"], 1)
        merged = yaml.safe_load(self.config.read_text(encoding="utf-8"))
        self.assertEqual(set(merged["sites"]), {"x"})
        self.assertEqual(merged["defaults"], {"delay": 1.0})

    def test_replace_and_keep_conflict(self):
        source = self.root / "in.yaml"
        self._write(source, _doc("x"))
        with self.assertRaises(ConfigError):
            import_config(self.config, source, replace=True, keep_existing=True)

    def test_empty_source_rejected(self):
        source = self.root / "in.yaml"
        self._write(source, {"sites": {}})
        with self.assertRaises(ConfigError):
            import_config(self.config, source)

    def test_invalid_site_does_not_write(self):
        before = self.config.read_text(encoding="utf-8")
        source = self.root / "in.yaml"
        self._write(
            source,
            {
                "sites": {
                    "bad": {
                        "start_urls": ["https://example.com/bad"],
                        "list": {"container": "div.item", "fields": {"t": "h2"}},
                        "render": True,
                        "actions": ["dance .x"],
                    }
                }
            },
        )
        with self.assertRaises(ConfigError) as ctx:
            import_config(self.config, source)
        self.assertIn("不合法", str(ctx.exception))
        self.assertEqual(self.config.read_text(encoding="utf-8"), before)

    def test_missing_target_created(self):
        target = self.root / "new" / "sites.yaml"
        source = self.root / "in.yaml"
        self._write(source, _doc("only"))
        summary = import_config(target, source)
        self.assertEqual(summary["total"], 1)
        self.assertTrue(target.is_file())


if __name__ == "__main__":
    unittest.main()
