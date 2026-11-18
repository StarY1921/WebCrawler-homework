"""详情页并发：用本地假 Fetcher，不联网。

重点验证：
* 多批详情确实同时在途；
* 输出顺序仍按列表顺序；
* 同一详情地址只请求一次；
* 条数上限、详情失败与并发参数夹取不出错。
"""

from __future__ import annotations

import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import urlparse

import yaml

from crawler.config import load_config
from crawler.fetcher import FetchError, Response
from crawler.spider import Spider

BASE = "http://fake.test"


def _list_html(count: int, duplicate: bool = False) -> str:
    rows = []
    for index in range(1, count + 1):
        target = 1 if duplicate and index in (1, 2) else index
        rows.append(
            f'<div class="quote"><span class="text">Q{index}</span>'
            f'<a class="detail" href="/d/{target}">detail</a></div>'
        )
    return "<html><body>" + "".join(rows) + "</body></html>"


def _detail_html(index: int) -> str:
    return (
        f"<html><body><span class=\"author-born\">B{index}</span></body></html>"
    )


class _SlowFetcher:
    """只实现 Spider 用到的 get()；记录同时在途的请求数。"""

    def __init__(
        self,
        *,
        count: int = 8,
        sleep: float = 0.08,
        duplicate: bool = False,
        fail_ids: tuple[int, ...] = (),
    ) -> None:
        self.count = count
        self.sleep = sleep
        self.duplicate = duplicate
        self.fail_ids = fail_ids
        self.active = 0
        self.max_active = 0
        self.paths: list[str] = []
        self._lock = threading.Lock()

    def get(self, url: str) -> Response:
        path = urlparse(url).path
        with self._lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            self.paths.append(path)
        try:
            time.sleep(self.sleep)
            if path == "/list":
                return Response(url=url, status=200, text=_list_html(self.count, self.duplicate))
            index = int(path.rsplit("/", 1)[-1])
            if index in self.fail_ids:
                raise FetchError(f"HTTP 500：{url}")
            return Response(url=url, status=200, text=_detail_html(index))
        finally:
            with self._lock:
                self.active -= 1


class SpiderConcurrencyTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _site(self, *, render: bool = False):
        data = {
            "defaults": {
                "delay": 0,
                "jitter": 0,
                "timeout": 5,
                "retries": 0,
                "respect_robots": False,
            },
            "sites": {
                "demo": {
                    "start_urls": [f"{BASE}/list"],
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
                        "fields": {"born": "span.author-born"},
                    },
                    "render": render,
                    "output": str(self.root / "data" / "demo"),
                }
            },
        }
        path = self.root / "sites.yaml"
        path.write_text(
            yaml.safe_dump(data, allow_unicode=True), encoding="utf-8"
        )
        return load_config(path).get("demo")

    def _run(self, fetcher: _SlowFetcher, **kwargs):
        site = self._site()
        items: list[dict] = []

        def collect(item: dict) -> bool:
            items.append(item)
            return True

        stats = Spider(site, fetcher, collect, **kwargs).run()
        return stats, items

    def test_details_run_in_parallel_and_keep_list_order(self):
        fetcher = _SlowFetcher(count=8, sleep=0.08)
        stats, items = self._run(fetcher, concurrency=3)

        self.assertGreaterEqual(fetcher.max_active, 2, "详情请求没有真正并发")
        self.assertEqual(stats.items, 8)
        self.assertEqual(stats.detail_pages, 8)
        self.assertEqual(stats.errors, 0)
        self.assertEqual([item["text"] for item in items], [f"Q{i}" for i in range(1, 9)])
        self.assertEqual([item["born"] for item in items], [f"B{i}" for i in range(1, 9)])

    def test_duplicate_detail_url_is_fetched_once(self):
        fetcher = _SlowFetcher(count=6, sleep=0.03, duplicate=True)
        stats, items = self._run(fetcher, concurrency=3)

        self.assertEqual(stats.items, 6)
        self.assertEqual(stats.detail_pages, 5)
        self.assertEqual(fetcher.paths.count("/d/1"), 1)
        self.assertEqual([item["born"] for item in items[:2]], ["B1", "B1"])

    def test_limit_stops_after_bounded_extra_details(self):
        fetcher = _SlowFetcher(count=8, sleep=0.03)
        stats, items = self._run(fetcher, concurrency=3, max_items=2)

        self.assertEqual(stats.items, 2)
        self.assertEqual(len(items), 2)
        self.assertLessEqual(
            sum(1 for path in fetcher.paths if path.startswith("/d/")), 3
        )

    def test_detail_failure_keeps_list_fields(self):
        fetcher = _SlowFetcher(count=6, sleep=0.03, fail_ids=(3,))
        stats, items = self._run(fetcher, concurrency=3)

        self.assertEqual(stats.items, 6)
        self.assertEqual(stats.errors, 1)
        self.assertEqual(items[2]["text"], "Q3")
        self.assertNotIn("born", items[2])
        self.assertIn("born", items[0])

    def test_serial_path_still_works(self):
        fetcher = _SlowFetcher(count=4, sleep=0.02)
        stats, items = self._run(fetcher, concurrency=1)

        self.assertEqual(stats.items, 4)
        self.assertEqual(stats.detail_pages, 4)
        self.assertEqual([item["text"] for item in items], [f"Q{i}" for i in range(1, 5)])

    def test_concurrency_is_clamped_and_render_is_serial(self):
        site = self._site()
        self.assertEqual(Spider(site, _SlowFetcher(), lambda _item: True, concurrency=9).concurrency, 4)

        render_site = self._site(render=True)
        spider = Spider(render_site, _SlowFetcher(), lambda _item: True, concurrency=4)
        self.assertEqual(spider.concurrency, 1)


if __name__ == "__main__":
    unittest.main()
