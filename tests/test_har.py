"""接口识别：HAR 分析、字段推断、站点生成与 CLI。"""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from crawler import cli
from crawler.config import load_config
from crawler.har import (
    HarError,
    analyze_response,
    build_site_dict,
    clean_headers,
    find_items,
    format_candidates,
    load_har,
    write_site,
)

NESTED = {
    "code": 0,
    "data": {
        "list": [
            {"id": 1, "title": "a", "owner": {"name": "u1"}, "stat": {"view": 10}},
            {"id": 2, "title": "b", "owner": {"name": "u2"}, "stat": {"view": 20}},
        ],
        "has_more": True,
    },
}

ROOT_ARRAY = [{"a": 1, "b": "x"}, {"a": 2, "b": "y"}]


def _write_config(root: Path) -> Path:
    config = root / "config" / "sites.yaml"
    config.parent.mkdir(parents=True)
    config.write_text(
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
    return config


def _write_har(root: Path) -> Path:
    har = {
        "log": {
            "entries": [
                {
                    "request": {
                        "url": "https://api.example.com/list?page=2",
                        "method": "POST",
                        "headers": [
                            {"name": "Content-Type", "value": "application/json"},
                            {"name": "X-Token", "value": "t"},
                            {"name": "Cookie", "value": "sid=1"},
                        ],
                        "postData": {
                            "mimeType": "application/json",
                            "text": '{"page": 2, "size": 20}',
                        },
                    },
                    "response": {
                        "status": 200,
                        "content": {
                            "mimeType": "application/json",
                            "text": json.dumps(NESTED),
                        },
                    },
                },
                {
                    "request": {
                        "url": "https://example.com/page",
                        "method": "GET",
                        "headers": [],
                    },
                    "response": {
                        "status": 200,
                        "content": {"mimeType": "text/html", "text": "<html></html>"},
                    },
                },
            ]
        }
    }
    path = root / "demo.har"
    path.write_text(json.dumps(har), encoding="utf-8")
    return path


class FindItemsTest(unittest.TestCase):
    def test_nested_array(self):
        path, rows = find_items(NESTED)
        self.assertEqual(path, "data.list")
        self.assertEqual(len(rows), 2)

    def test_root_array(self):
        path, rows = find_items(ROOT_ARRAY)
        self.assertEqual(path, "$")
        self.assertEqual(len(rows), 2)

    def test_single_object(self):
        path, rows = find_items({"data": {"id": 1, "title": "x", "view": 2}})
        self.assertEqual(path, "$")
        self.assertEqual(len(rows), 1)

    def test_no_items(self):
        self.assertIsNone(find_items({"code": 0}))
        self.assertIsNone(find_items("text"))
        self.assertIsNone(find_items([1, 2, 3]))


class AnalyzeTest(unittest.TestCase):
    def test_fields_and_headers(self):
        candidate = analyze_response(
            "https://api.example.com/list?page=2&size=20",
            NESTED,
            headers={
                "cookie": "sid=1",
                "x-sign": "abc",
                "accept": "application/json",
                "host": "api.example.com",
            },
        )
        self.assertEqual(candidate.container, "data.list")
        self.assertEqual(
            candidate.fields, ["id", "title", "owner.name", "stat.view"]
        )
        self.assertEqual(candidate.headers["x-sign"], "abc")
        self.assertEqual(candidate.headers["accept"], "application/json")
        self.assertNotIn("cookie", candidate.headers)
        self.assertNotIn("host", candidate.headers)
        self.assertEqual(candidate.headers["x-sign"], "abc")

    def test_secrets_kept_only_when_requested(self):
        headers = [{"name": "Cookie", "value": "sid=1"}, {"name": "X-A", "value": "b"}]
        public, hidden = clean_headers(headers)
        self.assertEqual(public, {"X-A": "b"})
        self.assertEqual(hidden, {})
        public, hidden = clean_headers(headers, secrets=True)
        self.assertEqual(hidden, {"cookie": "sid=1"})

    def test_request_body_parsed(self):
        candidate = analyze_response(
            "https://api.example.com/list",
            NESTED,
            method="POST",
            body_mime="application/json",
            body_text='{"page": 2, "size": 20}',
        )
        self.assertEqual(candidate.request_json, {"page": 2, "size": 20})
        self.assertIsNone(candidate.request_form)

    def test_form_body(self):
        candidate = analyze_response(
            "https://api.example.com/list",
            NESTED,
            method="POST",
            body_mime="application/x-www-form-urlencoded",
            body_text="page=2&size=20",
        )
        self.assertEqual(candidate.request_form, {"page": "2", "size": "20"})


class BuildSiteTest(unittest.TestCase):
    def setUp(self):
        self.candidate = analyze_response(
            "https://api.example.com/list?page=2&size=20",
            NESTED,
            method="POST",
            headers={"x-sign": "abc"},
            body_mime="application/json",
            body_text='{"page": 2, "size": 20}',
        )

    def test_site_dict(self):
        site = build_site_dict(self.candidate, "demo_api", pages=3)
        self.assertEqual(site["source"], "json")
        self.assertEqual(site["max_pages"], 3)
        self.assertIn("{page}", site["start_urls"][0])
        self.assertEqual(site["request"]["method"], "POST")
        self.assertEqual(site["request"]["json"], {"page": "{page}", "size": 20})
        self.assertEqual(site["headers"], {"x-sign": "abc"})
        self.assertEqual(
            list(site["list"]["fields"]), ["id", "title", "owner.name", "stat.view"]
        )

    def test_no_page_placeholder_means_one_page(self):
        candidate = analyze_response("https://api.example.com/list", NESTED)
        site = build_site_dict(candidate, "demo", pages=5)
        self.assertEqual(site["max_pages"], 1)


class HarFileTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_load_har(self):
        rows = load_har(_write_har(self.root))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].container, "data.list")
        self.assertEqual(rows[0].method, "POST")
        self.assertNotIn("cookie", rows[0].headers)

    def test_load_har_with_secrets(self):
        rows = load_har(_write_har(self.root), secrets=True)
        self.assertEqual(rows[0].extra_headers.get("cookie"), "sid=1")

    def test_bad_har(self):
        path = self.root / "bad.har"
        path.write_text("{not json", encoding="utf-8")
        with self.assertRaises(HarError):
            load_har(path)
        path.write_text('{"log": {}}', encoding="utf-8")
        with self.assertRaises(HarError):
            load_har(path)

    def test_har_without_json(self):
        path = self.root / "html.har"
        path.write_text(
            json.dumps(
                {
                    "log": {
                        "entries": [
                            {
                                "request": {
                                    "url": "https://e.com/",
                                    "method": "GET",
                                    "headers": [],
                                },
                                "response": {
                                    "status": 200,
                                    "content": {
                                        "mimeType": "text/html",
                                        "text": "<html></html>",
                                    },
                                },
                            }
                        ]
                    }
                }
            ),
            encoding="utf-8",
        )
        self.assertEqual(load_har(path), [])

    def test_write_site(self):
        config = _write_config(self.root)
        rows = load_har(_write_har(self.root))
        site = build_site_dict(rows[0], "demo_api", pages=2)
        summary = write_site(config, "demo_api", site)
        self.assertEqual(summary["added"], 1)
        loaded = load_config(config)
        self.assertEqual(sorted(loaded.sites), ["demo_api", "keep"])
        self.assertEqual(loaded.get("demo_api").max_pages, 2)
        self.assertEqual(len(loaded.get("demo_api").field_names), 4)

    def test_write_site_bad_key(self):
        config = _write_config(self.root)
        rows = load_har(_write_har(self.root))
        site = build_site_dict(rows[0], "demo_api")
        with self.assertRaises(HarError):
            write_site(config, "bad key", site)

    def test_format_candidates(self):
        rows = load_har(_write_har(self.root))
        text = format_candidates(rows)
        self.assertIn("data.list", text)
        self.assertIn("api.example.com", text)


class HarCliTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.config = _write_config(self.root)
        self.har = _write_har(self.root)

    def _run(self, argv):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            code = cli.main(argv)
        return code, buffer.getvalue()

    def test_har_json(self):
        code, output = self._run(["har", str(self.har), "--json", "-c", str(self.config)])
        self.assertEqual(code, 0)
        payload = json.loads(output)
        self.assertEqual(payload["candidates"][0]["container"], "data.list")

    def test_har_write(self):
        code, output = self._run(
            [
                "har", str(self.har), "--write", "from_har", "--pages", "3",
                "-c", str(self.config),
            ]
        )
        self.assertEqual(code, 0)
        self.assertIn("已写入站点 from_har", output)
        loaded = load_config(self.config)
        self.assertIn("from_har", loaded.sites)
        self.assertEqual(loaded.get("from_har").max_pages, 3)

    def test_har_out_file(self):
        target = self.root / "out" / "site.yaml"
        code, _output = self._run(
            ["har", str(self.har), "--out", str(target), "-c", str(self.config)]
        )
        self.assertEqual(code, 0)
        data = yaml.safe_load(target.read_text(encoding="utf-8"))
        self.assertEqual(list(data["sites"]), ["api_example_com_list"])

    def test_har_filter_no_match(self):
        code, _output = self._run(
            ["har", str(self.har), "--filter", "nomatch", "-c", str(self.config)]
        )
        self.assertEqual(code, 1)


class ProbeCliTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.config = _write_config(self.root)

    def test_probe_writes_site(self):
        class FakeBrowser:
            def __init__(self, **kwargs):
                self.kwargs = kwargs

            def navigate(self, url, **kwargs):
                return None

            def captured_json(self):
                return [
                    {
                        "url": "https://api.example.com/list?page=1",
                        "method": "GET",
                        "status": 200,
                        "mime": "application/json",
                        "headers": {"content-type": "application/json"},
                        "post_data": "",
                        "payload": NESTED,
                    }
                ]

            def close(self):
                pass

        with mock.patch("crawler.cdp.CDPBrowser", FakeBrowser):
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
                code = cli.main(
                    [
                        "probe", "https://example.com/list",
                        "--write", "probed", "-c", str(self.config),
                    ]
                )
        self.assertEqual(code, 0)
        loaded = load_config(self.config)
        self.assertIn("probed", loaded.sites)
        self.assertEqual(len(loaded.get("probed").field_names), 4)

    def test_probe_rejects_non_http(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
            code = cli.main(["probe", "example.com", "-c", str(self.config)])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
