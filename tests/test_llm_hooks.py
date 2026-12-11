"""LLM 钩子测试：页面批量、条目补字段、过滤与降级，全部离线。"""

import json
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import mock

from crawler.config import load_config
from crawler.llm_client import (
    FieldSpec,
    ItemEnricher,
    LlmConfig,
    LlmError,
    apply_field_override,
    build_enricher,
)
from crawler.spider import Spider

SITE_YAML = """
sites:
  demo:
    start_urls: ["http://example.test/"]
    output: "data/demo"
    unique_by: ["title"]
    list:
      container: "li"
      fields:
        title: "h2"
    llm:
      allow_content: true
      extract:
        fields:
          company: 公司名称
      classify:
        field: category
        labels: [招聘, 新闻]
        target: 招聘
      score:
        field: relevance
        query: java
        threshold: 0.5
        drop_below: true
"""


def _blocks(messages):
    """从批量提示词里还原 {id: 文本}，方便假客户端按内容回答。"""
    content = messages[1]["content"]
    result = {}
    for block in re.split(r"\n\n(?=\[)", content):
        match = re.match(r"\[([^\]]+)\]", block)
        if match:
            result[match.group(1)] = block[match.end():]
    return result


class FakeMetrics:
    def __init__(self):
        self.degraded = 0

    def record_degraded(self):
        self.degraded += 1

    def summary_line(self):
        return ""


class FakeClient:
    def __init__(self, fail=False):
        self.config = LlmConfig(
            enabled=True,
            cache="off",
            allow_content=True,
            max_input_chars=2000,
            batch_size=5,
            max_batch_chars=6000,
        )
        self.available = True
        self.metrics = FakeMetrics()
        self.fail = fail
        self.calls = []

    def structured(self, messages, *, schema_name, schema, **kwargs):
        self.calls.append((schema_name, messages))
        if self.fail:
            raise LlmError("down")
        blocks = _blocks(messages)
        if schema_name == "classify_items":
            return {
                "results": [
                    {
                        "id": key,
                        "label": "新闻" if "新闻" in text else "招聘",
                        "confidence": 0.9,
                    }
                    for key, text in blocks.items()
                ]
            }
        if schema_name == "score_relevance_batch":
            return {
                "results": [
                    {
                        "id": key,
                        "score": 0.2 if "新闻" in text else 0.9,
                        "reason": "test",
                    }
                    for key, text in blocks.items()
                ]
            }
        if schema_name == "extract_fields_batch":
            return {
                "results": [
                    {"id": key, "fields": {"company": f"公司-{key}"}}
                    for key in blocks
                ]
            }
        if schema_name == "extract_fields":
            return {"company": "公司-single"}
        return {}


class EnricherTest(unittest.TestCase):
    def test_offline_fixture_site_does_not_create_model_client(self):
        site = self._site()
        site.fixtures = "data/fixtures/offline"
        config = LlmConfig(enabled=True, allow_content=True, profile="local")
        with mock.patch("crawler.llm_client.hooks.LlmClient") as client:
            self.assertIsNone(build_enricher(site, config))
        client.assert_not_called()

    def _site(self, yaml=SITE_YAML):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "sites.yaml"
            path.write_text(yaml, encoding="utf-8")
            return load_config(path).get("demo")

    def test_page_enrichment_filters_and_fills(self):
        site = self._site()
        client = FakeClient()
        enricher = ItemEnricher(site, client.config, client)
        rows = [
            {"title": "招聘 Java", "_llm_text": "Java 招聘"},
            {"title": "今日新闻", "_llm_text": "新闻正文"},
        ]
        result = enricher.enrich_page(rows)
        self.assertEqual(len(result), 1)
        row = result[0]
        self.assertEqual(row["category"], "招聘")
        self.assertEqual(row["relevance"], 0.9)
        self.assertTrue(row["company"].startswith("公司-"))

        # 已经被分类判掉的行，不应该再送去打分 / 抽取
        score_messages = [m for name, m in client.calls if name == "score_relevance_batch"]
        extract_messages = [m for name, m in client.calls if name == "extract_fields_batch"]
        self.assertTrue(score_messages)
        self.assertTrue(extract_messages)
        self.assertNotIn("新闻正文", json.dumps(score_messages, ensure_ascii=False))
        self.assertNotIn("新闻正文", json.dumps(extract_messages, ensure_ascii=False))

    def test_all_rows_filtered_skips_score_and_extract(self):
        site = self._site()
        client = FakeClient()
        enricher = ItemEnricher(site, client.config, client)
        rows = [{"title": "今日新闻", "_llm_text": "新闻正文"}]
        result = enricher.enrich_page(rows)
        self.assertEqual(result, [])
        names = [name for name, _ in client.calls]
        self.assertNotIn("score_relevance_batch", names)
        self.assertNotIn("extract_fields_batch", names)
        self.assertEqual(client.metrics.degraded, 0)

    def test_batch_prompt_is_stable_across_runs(self):
        site = self._site()
        client = FakeClient()
        enricher = ItemEnricher(site, client.config, client)

        def rows():
            return [
                {"title": "招聘 A", "_llm_text": "A 正文"},
                {"title": "招聘 B", "_llm_text": "B 正文"},
            ]

        enricher.enrich_page(rows())
        first = [m for name, m in client.calls if name == "extract_fields_batch"][-1]
        enricher.enrich_page(rows())
        second = [m for name, m in client.calls if name == "extract_fields_batch"][-1]
        self.assertEqual(first, second)

    def test_page_skips_extract_when_all_fields_filled(self):
        site = self._site()
        client = FakeClient()
        enricher = ItemEnricher(site, client.config, client)
        rows = [
            {"title": "招聘 Java", "_llm_text": "正文", "company": "已有"},
            {"title": "招聘 Python", "_llm_text": "正文2", "company": "已有2"},
        ]
        result = enricher.enrich_page(rows)
        self.assertEqual(len(result), 2)
        names = [name for name, _ in client.calls]
        self.assertNotIn("extract_fields_batch", names)

    def test_page_only_extracts_rows_with_missing_fields(self):
        site = self._site()
        client = FakeClient()
        enricher = ItemEnricher(site, client.config, client)
        rows = [
            {"title": "招聘 A", "_llm_text": "A 正文", "company": "已有A"},
            {"title": "招聘 B", "_llm_text": "B 正文", "company": ""},
        ]
        result = enricher.enrich_page(rows)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["company"], "已有A")
        self.assertTrue(result[1]["company"].startswith("公司-"))
        extract_messages = [
            m for name, m in client.calls if name == "extract_fields_batch"
        ]
        self.assertTrue(extract_messages)
        dumped = json.dumps(extract_messages, ensure_ascii=False)
        self.assertIn("B 正文", dumped)
        self.assertNotIn("A 正文", dumped)

    def test_item_enrichment_fills_missing_and_pops_text(self):
        site = self._site()
        client = FakeClient()
        enricher = ItemEnricher(site, client.config, client)
        item = {"title": "招聘", "_llm_text": "正文", "company": ""}
        result = enricher.enrich_item(item)
        self.assertEqual(result["company"], "公司-single")
        self.assertNotIn("_llm_text", result)

    def test_item_enrichment_keeps_existing_values(self):
        site = self._site()
        client = FakeClient()
        enricher = ItemEnricher(site, client.config, client)
        item = {"title": "招聘", "_llm_text": "正文", "company": "旧公司"}
        result = enricher.enrich_item(item)
        self.assertEqual(result["company"], "旧公司")

    def test_failure_returns_original_rows(self):
        site = self._site()
        client = FakeClient(fail=True)
        enricher = ItemEnricher(site, client.config, client)
        rows = [{"title": "招聘", "_llm_text": "正文"}]
        result = enricher.enrich_page(rows)
        self.assertEqual(result, rows)
        self.assertGreaterEqual(client.metrics.degraded, 1)

    def test_item_failure_returns_original(self):
        site = self._site()
        client = FakeClient(fail=True)
        enricher = ItemEnricher(site, client.config, client)
        item = {"title": "招聘", "_llm_text": "正文", "company": ""}
        result = enricher.enrich_item(item)
        self.assertEqual(result["company"], "")
        self.assertNotIn("_llm_text", result)

    def test_unique_field_is_never_overwritten(self):
        site = self._site()
        client = FakeClient()
        enricher = ItemEnricher(site, client.config, client)
        item = {"title": "招聘", "company": ""}
        enricher._safe_set(item, "title", "LLM 标题")
        self.assertEqual(item["title"], "招聘")

    def test_build_enricher_requires_content_permission(self):
        yaml = SITE_YAML.replace("allow_content: true", "allow_content: false")
        site = self._site(yaml)
        config = LlmConfig(enabled=True, cache="off", allow_content=False)
        self.assertIsNone(build_enricher(site, config))

    def test_field_override_updates_output_columns(self):
        yaml = SITE_YAML.split("    llm:")[0]
        site = self._site(yaml)
        apply_field_override(site, "company:公司,salary:薪资")
        self.assertEqual(site.llm.extract.fields[0].name, "company")
        self.assertIn("company", site.field_names)
        self.assertIn("salary", site.field_names)
        self.assertIsInstance(site.llm.extract.fields[0], FieldSpec)

    def test_spider_page_hook_end_to_end(self):
        html = "<html><body><ul><li><h2>招聘 Java</h2></li></ul></body></html>"

        class FakeFetcher:
            cache_hits = 0

            def get(self, url):
                return SimpleNamespace(text=html, url=url)

        site = self._site()
        client = FakeClient()
        enricher = ItemEnricher(site, client.config, client)
        collected = []

        def on_item(item):
            collected.append(enricher.enrich_item(item))
            return True

        spider = Spider(
            site,
            FakeFetcher(),
            on_item,
            on_rows=enricher.enrich_page,
            llm_text=enricher.needs_text,
        )
        stats = spider.run()
        self.assertEqual(stats.items, 1)
        self.assertEqual(len(collected), 1)
        self.assertTrue(collected[0]["company"].startswith("公司-"))
        self.assertNotIn("_llm_text", collected[0])
        self.assertIn("company", site.field_names)


if __name__ == "__main__":
    unittest.main()
