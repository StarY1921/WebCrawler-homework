"""离线站点包：导出、导入、再离线跑通，不访问网络。"""

from __future__ import annotations

import contextlib
import io
import json
import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import yaml

from crawler import cli
from crawler.config import ConfigError, load_config
from crawler.fetcher import Fetcher
from crawler.site_pack import (
    PACK_HOST,
    SitePackError,
    export_site_pack,
    import_site_pack,
    read_pack,
)
from crawler.ui.editor import form_values_from_site, site_dict_from_form

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_DIR = ROOT / "examples" / "packs" / "quotes-offline"
EXAMPLE_ZIP = ROOT / "examples" / "packs" / "quotes-offline.zip"
FIXTURES = ROOT / "tests" / "fixtures"


def _sites_file(root: Path, sites: dict, defaults: dict | None = None) -> Path:
    path = root / "config" / "sites.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(
            {"defaults": defaults or {}, "sites": sites},
            allow_unicode=True,
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return path


def _html_site(url: str) -> dict:
    return {
        "name": "本地离线示例",
        "start_urls": [url],
        "list": {
            "container": "div.quote",
            "fields": {
                "text": "span.text",
                "author": "small.author",
                "tags": {"selector": "div.tags a.tag", "multiple": True},
                "link": {"selector": "a.detail", "attr": "href"},
            },
        },
        "next": {"selector": "li.next a", "attr": "href"},
        "max_pages": 5,
        "detail": {"url_from": "link", "fields": {"born": "span.author-born-date"}},
        "unique_by": ["text"],
        "output": "data/demo",
        "delay": 1,
        "jitter": 0.2,
        "retries": 2,
        "respect_robots": True,
    }


def _keep_site() -> dict:
    return {
        "name": "保留",
        "start_urls": ["https://example.com/"],
        "list": {"container": "div.item", "fields": {"t": "span"}},
    }


def _run_cli(argv: list[str]) -> tuple[int, str]:
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
        code = cli.main(argv)
    return code, buffer.getvalue()


def _items(prefix: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in prefix.with_suffix(".jsonl").read_text(encoding="utf-8").splitlines()
    ]


class PackRoundTripTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_example_directory_matches_zip(self):
        self.assertTrue(EXAMPLE_ZIP.is_file())
        packed = set(zipfile.ZipFile(EXAMPLE_ZIP).namelist())
        on_disk = {
            path.relative_to(EXAMPLE_DIR).as_posix()
            for path in EXAMPLE_DIR.rglob("*")
            if path.is_file()
        }
        self.assertEqual(packed, on_disk)
        payload = read_pack(EXAMPLE_ZIP)
        self.assertEqual(payload.document["id"], "quotes_offline")
        self.assertIn("离线", payload.readme)
        names = {name for name, _blob in payload.files}
        self.assertIn("quotes_page1.html", names)
        self.assertIn("detail_einstein.html", names)

    def test_export_import_and_offline_run(self):
        source = _sites_file(
            self.root / "src",
            {"demo": _html_site("http://127.0.0.1:8000/quotes_page1.html")},
        )
        exported = self.root / "demo.zip"
        code, output = _run_cli(
            [
                "templates", "export-pack", "demo", str(exported),
                "--fixtures", str(EXAMPLE_DIR / "fixtures"),
                "-c", str(source),
            ]
        )
        self.assertEqual(code, 0, output)
        self.assertIn(PACK_HOST, zipfile.ZipFile(exported).read("site.yaml").decode("utf-8"))

        dest_root = self.root / "dst"
        dest = _sites_file(dest_root, {"keep": _keep_site()})
        code, output = _run_cli(
            ["templates", "import-pack", str(exported), "-c", str(dest)]
        )
        self.assertEqual(code, 0, output)
        loaded = load_config(dest)
        self.assertIn("demo", loaded.sites)
        self.assertIn("keep", loaded.sites)
        site = loaded.get("demo")
        self.assertTrue(site.start_urls[0].startswith(f"http://{PACK_HOST}/"))
        self.assertTrue(Path(site.fixtures).is_dir())
        self.assertEqual(site.respect_robots, False)
        self.assertEqual(site.delay, 0.0)

        out = dest_root / "out"
        with mock.patch("requests.Session.get", side_effect=AssertionError("network")), \
                mock.patch("requests.Session.post", side_effect=AssertionError("network")):
            code, output = _run_cli(
                [
                    "run", "demo", "-c", str(dest),
                    "-o", str(out), "-f", "jsonl", "--no-cache",
                ]
            )
        self.assertEqual(code, 0, output)
        items = _items(out)
        self.assertEqual(len(items), 3)
        einstein = next(item for item in items if item["author"] == "Albert Einstein")
        self.assertEqual(einstein["born"], "March 14, 1879")
        self.assertTrue(str(einstein["link"]).endswith("detail_einstein.html"))

    def test_example_pack_runs_offline(self):
        dest = _sites_file(self.root, {"keep": _keep_site()})
        summary = import_site_pack(dest, EXAMPLE_ZIP)
        self.assertEqual(summary["key"], "quotes_offline")
        self.assertEqual(summary["files"], 5)
        self.assertTrue(
            (self.root / "data" / "fixtures" / "quotes_offline" / "quotes_page1.html").is_file()
        )
        self.assertTrue((self.root / "data" / "templates" / "quotes_offline.yaml").is_file())

        out = self.root / "result"
        with mock.patch("requests.Session.get", side_effect=AssertionError("network")), \
                mock.patch("requests.Session.post", side_effect=AssertionError("network")):
            code, output = _run_cli(
                [
                    "run", "quotes_offline", "-c", str(dest),
                    "-o", str(out), "-f", "jsonl", "--no-cache",
                ]
            )
        self.assertEqual(code, 0, output)
        items = _items(out)
        self.assertEqual(len(items), 3)
        rowling = next(item for item in items if item["author"] == "J.K. Rowling")
        self.assertEqual(rowling["born"], "July 31, 1965")

    def test_reexport_uses_installed_fixtures(self):
        dest = _sites_file(self.root, {"keep": _keep_site()})
        import_site_pack(dest, EXAMPLE_ZIP)
        again = export_site_pack(dest, "quotes_offline", self.root / "again.zip")
        other = _sites_file(self.root / "other", {"keep": _keep_site()})
        import_site_pack(other, again)
        site = load_config(other).get("quotes_offline")
        fetcher = Fetcher(site)
        try:
            with mock.patch("requests.Session.get", side_effect=AssertionError("network")):
                body = fetcher.get(site.start_urls[0]).text
        finally:
            fetcher.close()
        self.assertIn("Albert Einstein", body)

    def test_json_pack_roundtrip(self):
        samples = self.root / "samples"
        samples.mkdir()
        (samples / "list.json").write_text(
            json.dumps(
                {"data": {"list": [{"id": "1", "title": "离线标题"}]}},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        source = _sites_file(
            self.root / "src",
            {
                "js": {
                    "name": "JSON 样本",
                    "source": "json",
                    "start_urls": ["http://127.0.0.1:9/list.json"],
                    "list": {
                        "container": "data.list",
                        "fields": {"id": "id", "title": "title"},
                    },
                    "unique_by": ["id"],
                    "max_pages": 1,
                    "output": "data/js",
                }
            },
        )
        exported = export_site_pack(source, "js", self.root / "js.zip", fixtures=samples)
        dest = _sites_file(self.root / "dst", {"keep": _keep_site()})
        import_site_pack(dest, exported)
        out = self.root / "js-out"
        with mock.patch("requests.Session.get", side_effect=AssertionError("network")):
            code, output = _run_cli(
                ["run", "js", "-c", str(dest), "-o", str(out), "-f", "jsonl", "--no-cache"]
            )
        self.assertEqual(code, 0, output)
        item = json.loads(out.with_suffix(".jsonl").read_text(encoding="utf-8"))
        self.assertEqual(item["title"], "离线标题")

    def test_failed_import_keeps_existing_samples(self):
        dest = _sites_file(self.root, {"keep": _keep_site()})
        sample = self.root / "data" / "fixtures" / "quotes_offline"
        sample.mkdir(parents=True)
        (sample / "keep.html").write_text("stay", encoding="utf-8")
        with mock.patch(
            "crawler.templates.install_template",
            side_effect=ConfigError("导入后的配置不合法"),
        ):
            with self.assertRaises(SitePackError):
                import_site_pack(dest, EXAMPLE_ZIP)
        self.assertEqual((sample / "keep.html").read_text(encoding="utf-8"), "stay")
        self.assertFalse(sample.with_name("quotes_offline.incoming").exists())

    def test_keep_existing_does_not_replace(self):
        dest = _sites_file(
            self.root,
            {
                "quotes_offline": {
                    "name": "原来的",
                    "start_urls": ["https://example.com/"],
                    "list": {"container": "div.item", "fields": {"t": "span"}},
                }
            },
        )
        summary = import_site_pack(dest, EXAMPLE_ZIP, keep_existing=True)
        self.assertEqual(summary["skipped"], 1)
        self.assertEqual(load_config(dest).get("quotes_offline").name, "原来的")
        self.assertFalse((self.root / "data" / "fixtures" / "quotes_offline").exists())

    def test_missing_fixtures_and_unsafe_zip_are_rejected(self):
        source = _sites_file(
            self.root / "src", {"demo": _html_site("http://127.0.0.1:8000/a.html")}
        )
        with self.assertRaises(SitePackError) as caught:
            export_site_pack(source, "demo", self.root / "no.zip")
        self.assertIn("没有可打包的样本", str(caught.exception))

        slipped = self.root / "slip.zip"
        with zipfile.ZipFile(slipped, "w") as archive:
            archive.writestr("../evil.html", "<html></html>")
            archive.writestr("site.yaml", "id: x\n")
            archive.writestr("README.md", "说明")
            archive.writestr("fixtures/a.html", "<html></html>")
        with self.assertRaises(SitePackError):
            read_pack(slipped)

        linked = self.root / "link.zip"
        info = zipfile.ZipInfo("fixtures/link.html")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        with zipfile.ZipFile(linked, "w") as archive:
            archive.writestr("README.md", "说明")
            archive.writestr(
                "site.yaml",
                yaml.safe_dump(
                    {
                        "id": "linked",
                        "name": "链接",
                        "site": _html_site(f"http://{PACK_HOST}/link.html"),
                    },
                    allow_unicode=True,
                ),
            )
            archive.writestr(info, "quotes_page1.html")
        with self.assertRaises(SitePackError) as caught:
            read_pack(linked)
        self.assertIn("符号链接", str(caught.exception))

    def test_single_site_yaml_pack_is_accepted(self):
        blob = io.BytesIO()
        site = _html_site(f"http://{PACK_HOST}/quotes_page1.html")
        site["delay"] = 0
        site["jitter"] = 0
        site["retries"] = 0
        site["respect_robots"] = False
        with zipfile.ZipFile(blob, "w") as archive:
            archive.writestr(
                "site.yaml",
                yaml.safe_dump({"sites": {"plain": site}}, allow_unicode=True),
            )
            archive.writestr("README.md", "一个普通站点配置加样本。")
            for name in (
                "quotes_page1.html",
                "quotes_page2.html",
                "detail_einstein.html",
                "detail_rowling.html",
                "detail_twain.html",
            ):
                archive.write(FIXTURES / name, f"fixtures/{name}")
        pack = self.root / "plain.zip"
        pack.write_bytes(blob.getvalue())
        dest = _sites_file(self.root / "dst", {"keep": _keep_site()})
        summary = import_site_pack(dest, pack)
        self.assertEqual(summary["key"], "plain")
        self.assertEqual(load_config(dest).get("plain").name, "本地离线示例")

    def test_fixtures_path_rules_and_editor_keeps_it(self):
        path = _sites_file(self.root, {"demo": _html_site("https://example.com/quotes")})
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        raw["sites"]["demo"]["fixtures"] = "../secret"
        path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
        with self.assertRaises(ConfigError):
            load_config(path)

        raw["sites"]["demo"]["fixtures"] = "data/fixtures/demo"
        path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
        loaded = load_config(path).get("demo")
        self.assertEqual(
            Path(loaded.fixtures),
            (self.root / "data" / "fixtures" / "demo").resolve(),
        )

        site_raw = yaml.safe_load(path.read_text(encoding="utf-8"))["sites"]["demo"]
        values = form_values_from_site("demo", site_raw)
        values["name"] = "改名"
        saved = site_dict_from_form(values, site_raw)
        self.assertEqual(saved["fixtures"], "data/fixtures/demo")
        self.assertEqual(saved["name"], "改名")

    def test_missing_sample_does_not_touch_the_network(self):
        path = _sites_file(
            self.root, {"demo": _html_site(f"http://{PACK_HOST}/missing.html")}
        )
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        raw["sites"]["demo"]["fixtures"] = "data/fixtures/demo"
        raw["sites"]["demo"]["respect_robots"] = True
        path.write_text(yaml.safe_dump(raw, allow_unicode=True), encoding="utf-8")
        sample_dir = self.root / "data" / "fixtures" / "demo"
        sample_dir.mkdir(parents=True)
        (sample_dir / "only.html").write_text("<html>only</html>", encoding="utf-8")
        site = load_config(path).get("demo")
        fetcher = Fetcher(site)
        try:
            with mock.patch("requests.Session.get", side_effect=AssertionError("network")):
                with self.assertRaises(Exception) as escaped:
                    fetcher.get(f"http://{PACK_HOST}/../only.html")
                self.assertIn("越界", str(escaped.exception))
                with self.assertRaises(Exception) as missing:
                    fetcher.get(f"http://{PACK_HOST}/missing.html")
                self.assertIn("没有", str(missing.exception))
                text = fetcher.get(f"http://{PACK_HOST}/only.html").text
        finally:
            fetcher.close()
        self.assertIn("only", text)


class PackGuiTest(unittest.TestCase):
    def test_template_market_imports_example_pack(self):
        try:
            import tkinter as tk
        except ImportError:
            self.skipTest("没有 tkinter")
        try:
            window = tk.Tk()
        except tk.TclError:
            self.skipTest("没有图形环境")
        window.withdraw()
        self.addCleanup(window.destroy)

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        config = _sites_file(base, {"keep": _keep_site()})

        from crawler.ui.template_market import TemplateMarketDialog

        dialog = TemplateMarketDialog(window, base, config)
        self.addCleanup(dialog.destroy)
        with mock.patch(
            "crawler.ui.template_market.filedialog.askopenfilename",
            return_value=str(EXAMPLE_ZIP),
        ), mock.patch("crawler.ui.template_market.messagebox.showinfo"), \
                mock.patch("crawler.ui.template_market.messagebox.showerror") as error:
            dialog._import_pack()
        self.assertFalse(error.called)
        self.assertIn("quotes_offline", load_config(config).sites)
        self.assertIn("已导入", dialog._status_var.get())
