"""站点模板市场：加载、过滤、添加、导出、导入与 CLI / GUI。"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import yaml

from crawler import cli
from crawler.config import load_config
from crawler.templates import (
    TemplateError,
    categories,
    export_template_file,
    filter_templates,
    format_template_table,
    import_template_source,
    install_template,
    load_template_file,
    load_templates,
    save_user_template,
    site_to_template,
    target_site,
    template_to_yaml,
    user_dir,
)


def _config(root: Path) -> Path:
    path = root / "config" / "sites.yaml"
    path.parent.mkdir(parents=True)
    path.write_text(
        yaml.safe_dump(
            {
                "sites": {
                    "keep": {
                        "name": "保留",
                        "start_urls": ["https://example.com/"],
                        "list": {"container": "div.item", "fields": {"t": "span"}},
                    }
                }
            },
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return path


def _template_doc(template_id: str = "mytpl", **extra) -> dict:
    doc = {
        "id": template_id,
        "name": "我的模板",
        "category": "练习",
        "description": "测试用模板",
        "tags": ["测试"],
        "requires": ["keyword"],
        "site": {
            "name": "示例",
            "start_urls": ["https://example.com/s?q={keyword}"],
            "list": {"container": "div.item", "fields": {"t": "span"}},
            "output": "data/mytpl",
        },
    }
    doc.update(extra)
    return doc


class LoadTemplatesTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_builtin_templates_are_valid(self):
        rows, errors = load_templates(self.root)
        self.assertEqual(errors, [])
        self.assertGreaterEqual(len(rows), 8)
        ids = {item.id for item in rows}
        self.assertIn("quotes", ids)
        self.assertIn("hn_algolia", ids)
        self.assertIn("quotes_xpath", ids)

    def test_user_template_overrides_builtin(self):
        doc = _template_doc("quotes", name="覆盖后的名言")
        save_user_template(self.root, doc)
        rows, errors = load_templates(self.root)
        self.assertEqual(errors, [])
        quotes = next(item for item in rows if item.id == "quotes")
        self.assertEqual(quotes.name, "覆盖后的名言")
        self.assertEqual(quotes.source, "user")

    def test_bad_templates_are_skipped(self):
        directory = self.root / "bag"
        directory.mkdir()
        (directory / "bad_id.yaml").write_text(
            yaml.safe_dump({"id": "bad id", "site": {"x": 1}}), encoding="utf-8"
        )
        (directory / "bad_site.yaml").write_text(
            yaml.safe_dump(
                {
                    "id": "bad_site",
                    "site": {"start_urls": ["https://e.com/"]},
                }
            ),
            encoding="utf-8",
        )
        rows, errors = load_templates(self.root, extra_dirs=[directory])
        self.assertGreaterEqual(len(errors), 2)
        self.assertNotIn("bad_id", {item.id for item in rows})

    def test_load_single_and_roundtrip_yaml(self):
        path = self.root / "one.yaml"
        path.write_text(yaml.safe_dump(_template_doc()), encoding="utf-8")
        template = load_template_file(path)
        self.assertEqual(template.id, "mytpl")
        self.assertIn("site:", template_to_yaml(template))
        self.assertIn("mytpl", template_to_yaml(template))

    def test_filters_and_categories(self):
        rows, _errors = load_templates(self.root)
        self.assertIn("练习", categories(rows))
        filtered = filter_templates(rows, query="B站")
        self.assertTrue(filtered)
        self.assertTrue(all("bilibili" in item.id or "B站" in item.name for item in filtered))
        by_cat = filter_templates(rows, category="视频")
        self.assertTrue(by_cat)
        self.assertTrue(all(item.category == "视频" for item in by_cat))

    def test_table_and_json(self):
        rows, _errors = load_templates(self.root)
        text = format_template_table(rows)
        self.assertIn("模板", text) if "模板" in text else self.assertIn("ID", text)
        self.assertIn("quotes", text)


class InstallTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.config = _config(self.root)
        rows, _errors = load_templates(self.root)
        self.quotes = next(item for item in rows if item.id == "quotes")

    def test_install_adds_site_and_sets_output(self):
        summary = install_template(self.config, self.quotes, key="my_quotes")
        self.assertEqual(summary["added"], 1)
        loaded = load_config(self.config)
        self.assertIn("my_quotes", loaded.sites)
        self.assertEqual(loaded.get("my_quotes").output, "data/my_quotes")

    def test_install_keep_existing_skips(self):
        install_template(self.config, self.quotes, key="quotes")
        summary = install_template(
            self.config, self.quotes, key="quotes", keep_existing=True
        )
        self.assertEqual(summary["skipped"], 1)
        self.assertEqual(summary["updated"], 0)

    def test_install_overwrites_by_default(self):
        install_template(self.config, self.quotes, key="quotes")
        summary = install_template(self.config, self.quotes, key="quotes")
        self.assertEqual(summary["updated"], 1)

    def test_invalid_key_rejected(self):
        with self.assertRaises(TemplateError):
            target_site(self.quotes, "bad key")


class ExportImportTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.config = _config(self.root)

    def test_export_site_as_template(self):
        raw = yaml.safe_load(self.config.read_text(encoding="utf-8"))["sites"]["keep"]
        doc = site_to_template("keep", raw, name="保留模板")
        target = self.root / "out" / "keep.yaml"
        path = export_template_file(target, doc)
        template = load_template_file(path)
        self.assertEqual(template.id, "keep")
        self.assertEqual(template.name, "保留模板")

    def test_import_local_file(self):
        source = self.root / "incoming.yaml"
        source.write_text(yaml.safe_dump(_template_doc("incoming")), encoding="utf-8")
        saved = import_template_source(self.root, str(source))
        self.assertTrue(saved.is_file())
        self.assertEqual(saved.parent, user_dir(self.root))

    def test_import_missing_file(self):
        with self.assertRaises(TemplateError):
            import_template_source(self.root, str(self.root / "nope.yaml"))


class TemplatesCliTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.config = _config(self.root)

    def _run(self, argv):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            code = cli.main(argv)
        return code, buffer.getvalue()

    def test_list_json(self):
        code, output = self._run(
            ["templates", "list", "--json", "-c", str(self.config)]
        )
        self.assertEqual(code, 0)
        payload = json.loads(output)
        ids = {item["id"] for item in payload["templates"]}
        self.assertIn("quotes", ids)

    def test_show(self):
        code, output = self._run(["templates", "show", "quotes", "-c", str(self.config)])
        self.assertEqual(code, 0)
        self.assertIn("quotes", output)
        self.assertIn("start_urls", output)

    def test_add_template(self):
        code, output = self._run(
            [
                "templates", "add", "quotes", "--key", "tpl_quotes",
                "-c", str(self.config),
            ]
        )
        self.assertEqual(code, 0)
        self.assertIn("tpl_quotes", output)
        loaded = load_config(self.config)
        self.assertIn("tpl_quotes", loaded.sites)

    def test_add_unknown(self):
        code, _output = self._run(
            ["templates", "add", "no_such", "-c", str(self.config)]
        )
        self.assertEqual(code, 1)

    def test_export_and_import(self):
        target = self.root / "exported.yaml"
        code, output = self._run(
            ["templates", "export", "keep", str(target), "-c", str(self.config)]
        )
        self.assertEqual(code, 0)
        self.assertTrue(target.is_file())
        self.assertIn("已导出", output)

        code, output = self._run(
            ["templates", "import", str(target), "-c", str(self.config)]
        )
        self.assertEqual(code, 0)
        self.assertTrue((user_dir(self.root) / "keep.yaml").is_file())


if __name__ == "__main__":
    unittest.main()
