"""端到端测试：起一个本地 HTTP 服务，完整走一遍
配置加载 → 抓取 → 翻页 → 详情页 → 去重 → 落盘。

不依赖外网，所以任何机器上都能稳定跑。
"""

import http.server
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

import yaml

from crawler.config import load_config
from crawler.fetcher import Fetcher
from crawler.pipeline import Pipeline
from crawler.spider import Spider

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class _Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(FIXTURES), **kwargs)

    def log_message(self, *args):
        pass   # 测试里不需要访问日志


class SpiderE2ETest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

        self.config_path = self.root / "sites.yaml"
        self.config_path.write_text(
            yaml.safe_dump(self._config(), allow_unicode=True), encoding="utf-8"
        )
        self.site = load_config(self.config_path).get("demo")

    def _config(self, max_pages=5):
        return {
            "defaults": {
                "delay": 0,
                "jitter": 0,
                "timeout": 5,
                "retries": 0,
                "respect_robots": False,   # 本地 http.server 没有 robots.txt
            },
            "sites": {
                "demo": {
                    "start_urls": [f"{self.base}/quotes_page1.html"],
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
                    "max_pages": max_pages,
                    "detail": {
                        "url_from": "link",
                        "fields": {"born": "span.author-born-date"},
                    },
                    "unique_by": ["text"],
                    "output": str(self.root / "data" / "demo"),
                }
            },
        }

    def _load_site(self, site_block, name="site"):
        data = self._config()
        data["sites"] = {name: site_block}
        path = self.root / f"{name}.yaml"
        path.write_text(
            yaml.safe_dump(data, allow_unicode=True), encoding="utf-8"
        )
        return load_config(path).get(name)

    def _run_site(self, site):
        pipeline = Pipeline(
            site.output,
            ["jsonl"],
            site.field_names,
            site.unique_by,
        )
        fetcher = Fetcher(site)
        try:
            stats = Spider(site, fetcher, pipeline.add).run()
        finally:
            fetcher.close()
            pipeline.close()
        return stats, pipeline

    def _run(self):
        return self._run_site(self.site)

    # ------------------------------------------------------------------

    def test_json_source_crawl(self):
        site = self._load_site(
            {
                "source": "json",
                "start_urls": [f"{self.base}/ranking.json"],
                "list": {
                    "container": "data.list",
                    "fields": {
                        "bvid": "bvid",
                        "title": "title",
                        "author": "owner.name",
                        "play": "stat.view",
                    },
                },
                "max_pages": 1,
                "unique_by": ["bvid"],
                "output": str(self.root / "data" / "api"),
            },
            name="api",
        )
        stats, pipeline = self._run_site(site)

        self.assertEqual(stats.pages, 1)
        self.assertEqual(stats.items, 2)
        self.assertEqual(stats.duplicates, 0)
        self.assertEqual(stats.detail_pages, 0)
        self.assertEqual(stats.errors, 0)

        items = [
            json.loads(line)
            for line in pipeline.paths[0].read_text(encoding="utf-8").splitlines()
        ]
        self.assertEqual(items[0]["author"], "UP-A")
        self.assertEqual(items[0]["play"], "12345")

    def test_json_parse_failure_is_diagnosed(self):
        site = self._load_site(
            {
                "source": "json",
                "start_urls": [f"{self.base}/quotes_page1.html"],
                "list": {"container": "data.list", "fields": {"title": "title"}},
                "output": str(self.root / "data" / "bad"),
            },
            name="bad",
        )
        stages = []
        pipeline = Pipeline(
            site.output, ["jsonl"], site.field_names, site.unique_by
        )
        fetcher = Fetcher(site)
        try:
            stats = Spider(
                site,
                fetcher,
                pipeline.add,
                on_page_error=lambda stage, url, reason: stages.append(stage),
            ).run()
        finally:
            fetcher.close()
            pipeline.close()

        self.assertEqual(stats.errors, 1)
        self.assertEqual(stats.items, 0)
        self.assertEqual(stages, ["list"])

    def test_json_business_error_is_diagnosed(self):
        site = self._load_site(
            {
                "source": "json",
                "start_urls": [f"{self.base}/reply_error.json"],
                "list": {
                    "container": "data.replies",
                    "fields": {"user": "member.uname"},
                },
                "output": str(self.root / "data" / "risk"),
            },
            name="risk",
        )
        reasons = []
        pipeline = Pipeline(
            site.output, ["jsonl"], site.field_names, site.unique_by
        )
        fetcher = Fetcher(site)
        try:
            stats = Spider(
                site,
                fetcher,
                pipeline.add,
                on_page_error=lambda stage, url, reason: reasons.append(reason),
            ).run()
        finally:
            fetcher.close()
            pipeline.close()

        self.assertEqual(stats.pages, 1)
        self.assertEqual(stats.errors, 1)
        self.assertEqual(stats.items, 0)
        self.assertEqual(len(reasons), 1)
        self.assertIn("code=-352", reasons[0])
        self.assertIn("风控校验失败", reasons[0])

    def test_json_empty_success_is_not_error(self):
        site = self._load_site(
            {
                "source": "json",
                "start_urls": [f"{self.base}/reply_empty.json"],
                "list": {
                    "container": "data.replies",
                    "fields": {"user": "member.uname"},
                },
                "output": str(self.root / "data" / "empty"),
            },
            name="empty",
        )
        stats, _ = self._run_site(site)

        self.assertEqual(stats.pages, 1)
        self.assertEqual(stats.errors, 0)
        self.assertEqual(stats.items, 0)

    def test_full_crawl_dedupes_and_fetches_detail(self):
        stats, pipeline = self._run()

        self.assertEqual(stats.pages, 2)        # 两页都翻到了
        self.assertEqual(stats.items, 3)        # 4 条里 1 条重复
        self.assertEqual(stats.duplicates, 1)
        self.assertEqual(stats.detail_pages, 3) # 3 个不同详情页（重复条目命中缓存）
        self.assertEqual(stats.errors, 0)

        lines = pipeline.paths[0].read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 3)

        items = [json.loads(line) for line in lines]
        einstein = next(item for item in items if item["author"] == "Albert Einstein")
        self.assertEqual(einstein["born"], "March 14, 1879")
        self.assertTrue(einstein["link"].endswith("detail_einstein.html"))
        self.assertEqual(einstein["tags"], ["change", "deep-thoughts"])

        rowling = next(item for item in items if item["author"] == "J.K. Rowling")
        self.assertEqual(rowling["born"], "July 31, 1965")

    def test_precheck_skips_detail_pages_for_existing_keys(self):
        """跨次重复条目在抓详情前就跳过，第二次运行详情页应为 0。"""

        def run_once():
            pipeline = Pipeline(
                self.site.output,
                ["sqlite"],
                self.site.field_names,
                self.site.unique_by,
            )
            fetcher = Fetcher(self.site)
            try:
                return Spider(
                    self.site,
                    fetcher,
                    pipeline.add,
                    should_skip=pipeline.contains,
                ).run()
            finally:
                fetcher.close()
                pipeline.close()

        first = run_once()
        second = run_once()

        self.assertEqual(first.items, 3)
        self.assertEqual(first.detail_pages, 3)
        self.assertEqual(first.skipped_details, 1)   # 本次内的重复条目

        self.assertEqual(second.items, 0)
        self.assertEqual(second.detail_pages, 0)     # 省掉全部详情请求
        self.assertEqual(second.skipped_details, 4)
        self.assertEqual(second.duplicates, 4)

    def test_precheck_does_not_skip_when_key_comes_from_detail(self):
        """唯一键包含详情字段时不能预判，否则详情补值会改变去重结果。"""
        site = self._load_site(
            {
                "start_urls": [f"{self.base}/quotes_page1.html"],
                "list": {
                    "container": "div.quote",
                    "fields": {
                        "text": "span.text",
                        "link": {"selector": "a.detail", "attr": "href"},
                    },
                },
                "max_pages": 1,
                "detail": {
                    "url_from": "link",
                    "fields": {"born": "span.author-born-date"},
                },
                "unique_by": ["born"],
                "output": str(self.root / "data" / "detailkey"),
            },
            name="detailkey",
        )
        pipeline = Pipeline(
            site.output, ["sqlite"], site.field_names, site.unique_by
        )
        fetcher = Fetcher(site)
        try:
            stats = Spider(
                site, fetcher, pipeline.add, should_skip=pipeline.contains
            ).run()
        finally:
            fetcher.close()
            pipeline.close()

        self.assertEqual(stats.skipped_details, 0)
        self.assertEqual(stats.detail_pages, 2)

    def test_max_pages_limits_pagination(self):
        self.site.max_pages = 1
        stats, _ = self._run()

        self.assertEqual(stats.pages, 1)
        self.assertEqual(stats.items, 2)
        self.assertEqual(stats.duplicates, 0)

    def test_limit_stops_crawl(self):
        pipeline = Pipeline(
            self.root / "limited",
            ["jsonl"],
            self.site.field_names,
            self.site.unique_by,
        )
        fetcher = Fetcher(self.site)

        accepted = 0

        def on_item(item):
            nonlocal accepted
            if accepted >= 2:
                from crawler.spider import StopCrawl
                raise StopCrawl()
            if pipeline.add(item):
                accepted += 1
                return True
            return False

        try:
            stats = Spider(self.site, fetcher, on_item).run()
        finally:
            fetcher.close()
            pipeline.close()

        self.assertEqual(stats.items, 2)
        self.assertEqual(pipeline.count, 2)

    def test_max_items_stops_before_extra_detail_fetch(self):
        """--limit 应在抓下一条详情页之前停下，不浪费一次请求。"""
        pipeline = Pipeline(
            self.root / "max-items",
            ["jsonl"],
            self.site.field_names,
            self.site.unique_by,
        )
        fetcher = Fetcher(self.site)
        try:
            stats = Spider(
                self.site, fetcher, pipeline.add, max_items=1
            ).run()
        finally:
            fetcher.close()
            pipeline.close()

        self.assertEqual(stats.items, 1)
        self.assertEqual(stats.detail_pages, 1)

    def test_should_stop_halts_after_current_item(self):
        """GUI 的停止按钮依赖 should_stop：处理完当前条目就退出，不抓下一页。"""
        pipeline = Pipeline(
            self.root / "stopped",
            ["jsonl"],
            self.site.field_names,
            self.site.unique_by,
        )
        fetcher = Fetcher(self.site)
        flag = {"stop": False}

        def on_item(item):
            result = pipeline.add(item)
            flag["stop"] = True   # 第一条之后立刻要求停止
            return result

        try:
            stats = Spider(
                self.site, fetcher, on_item, should_stop=lambda: flag["stop"]
            ).run()
        finally:
            fetcher.close()
            pipeline.close()

        self.assertEqual(stats.items, 1)
        self.assertEqual(stats.pages, 1)

    def test_pause_waits_until_cleared(self):
        """GUI 的暂停按钮依赖 should_pause：暂停期间在边界等待，不继续请求。"""
        pipeline = Pipeline(
            self.root / "paused",
            ["jsonl"],
            self.site.field_names,
            self.site.unique_by,
        )
        fetcher = Fetcher(self.site)
        pause = threading.Event()
        pause.set()
        timer = threading.Timer(0.25, pause.clear)
        timer.start()

        try:
            stats = Spider(
                self.site, fetcher, pipeline.add, should_pause=pause.is_set
            ).run()
        finally:
            timer.cancel()
            fetcher.close()
            pipeline.close()

        self.assertGreaterEqual(stats.elapsed, 0.2)
        self.assertGreaterEqual(stats.pages, 1)


    def test_keyword_and_page_template(self):
        """{keyword} / {page}：换关键词不改配置，JSON 接口也能按页码翻页。"""
        site = self._load_site(
            {
                "source": "json",
                "start_urls": [
                    f"{self.base}/search_page{{page}}.json?keyword={{keyword}}"
                ],
                "list": {
                    "container": "data.result",
                    "fields": {
                        "bvid": "bvid",
                        "title": {
                            "path": "title",
                            "replace": [
                                ['<em class="keyword">', ""],
                                ["</em>", ""],
                            ],
                        },
                        "author": "author",
                        "url": {
                            "template": "https://www.bilibili.com/video/{bvid}"
                        },
                    },
                },
                "unique_by": ["bvid"],
                "max_pages": 2,
                "output": str(self.root / "data" / "search"),
            },
            name="search",
        )
        collected: list[dict] = []

        def collect(item):
            collected.append(item)
            return True

        fetcher = Fetcher(site)
        try:
            spider = Spider(site, fetcher, collect, keyword="猫 狗")
            stats = spider.run()
        finally:
            fetcher.close()

        self.assertEqual(stats.pages, 2)
        self.assertEqual(stats.items, 4)
        self.assertEqual(stats.errors, 0)
        self.assertEqual(
            [item["bvid"] for item in collected],
            ["BV1xx411c7mD", "BV1yy411c7mE", "BV1zz411c7mF", "BV1ww411c7mG"],
        )
        self.assertEqual(
            collected[0]["url"],
            "https://www.bilibili.com/video/BV1xx411c7mD",
        )
        # 关键词里的空格编码成 +，标题里的实体和 <em> 都被清理
        self.assertEqual(spider._fill_keyword(site.start_urls[0]).split("keyword=")[1],
                         "%E7%8C%AB+%E7%8B%97")
        self.assertEqual(collected[0]["title"], "猫 '第一页'")

    def test_site_variables_replace_in_url(self):
        """{oid} 这类站点变量：界面 / --var 覆盖默认值，空值回退配置。"""
        site = self._load_site(
            {
                "source": "json",
                "variables": {"oid": "117528072358675"},
                "start_urls": [
                    f"{self.base}/ranking.json?oid={{oid}}&keyword={{keyword}}"
                ],
                "list": {"container": "data.list", "fields": {"name": "name"}},
                "max_pages": 1,
                "output": str(self.root / "data" / "vars"),
            },
            name="vars",
        )

        class _Capture:
            def __init__(self) -> None:
                self.urls: list[str] = []

            def get(self, url):
                self.urls.append(url)
                return SimpleNamespace(
                    text='{"code": 0, "data": {"list": []}}', url=url, status=200
                )

        first = _Capture()
        Spider(site, first, lambda item: True, keyword="猫", variables={"oid": "999"}).run()
        self.assertIn("oid=999", first.urls[0])
        self.assertIn("keyword=%E7%8C%AB", first.urls[0])

        second = _Capture()
        Spider(site, second, lambda item: True, keyword="猫", variables={"oid": ""}).run()
        self.assertIn("oid=117528072358675", second.urls[0])

    def test_keyword_site_requires_keyword(self):
        site = self._load_site(
            {
                "source": "json",
                "start_urls": [f"{self.base}/ranking.json?keyword={{keyword}}"],
                "list": {"container": "data.list", "fields": {"name": "name"}},
                "max_pages": 1,
                "output": str(self.root / "data" / "kw"),
            },
            name="kw",
        )
        fetcher = Fetcher(site)
        try:
            with self.assertRaises(ValueError):
                Spider(site, fetcher, lambda item: True).run()
        finally:
            fetcher.close()


if __name__ == "__main__":
    unittest.main()
