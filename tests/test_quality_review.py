"""首屏对照、写入质量与单条规则的离线回放。"""
from dataclasses import replace
from tempfile import TemporaryDirectory
from pathlib import Path
import unittest
from unittest.mock import Mock

from crawler.config import load_config
from crawler.quality_review import QualityReview, MAX_HTML, apply_repair, suggest_repair, verify_repair as replay
from crawler.runner import CrawlRequest, CrawlRunner

CONFIG = """# 保留说明
sites:
  demo:
    name: 示例
    start_urls: [http://pack.invalid/list.html]
    fixtures: .
    respect_robots: false
    list:
      container: article
      fields:
        title: h2
        author: {selector: '.old', attr: text, strip: true} # 保留
    unique_by: [title]
    output: data/quotes
"""


def page(cls="old"):
    return "".join(
        f'<article><h2>标题{i}</h2><b class="{cls}">姓名{i}</b></article>' for i in range(6)
    )


class QualityReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / "sites.yaml"
        self.config.write_bytes(CONFIG.replace("\n", "\r\n").encode("utf8"))
        self.site = load_config(self.config).get("demo")

    def crawl(self, html, **kwargs):
        (self.root / "list.html").write_text(html, encoding="utf8")
        request = CrawlRequest(
            self.site, self.root / "out", ["sqlite"], review_quality=True, **kwargs
        )
        return CrawlRunner(request).run()

    def test_two_scopes_preserve_missing_evidence_on_all_duplicates(self):
        first = self.crawl(page())
        self.assertEqual(first.review.output.items, 6)
        self.assertIs(first.review.output, first.pipeline.quality)
        self.assertNotIn("姓名", first.pipeline.quality_report_path().read_text(encoding="utf8"))
        result = self.crawl(page("byline"))
        self.assertEqual(result.review.output.items, 0)
        self.assertEqual(result.review.first.items, 6)
        self.assertEqual(result.review.baseline["author"], 1)
        self.assertEqual(result.review.first.fields["author"].empty, 6)
        self.assertIn("标题0", result.review.first.missing["author"][0])
        self.assertNotIn("姓名", repr(result.review))
        self.assertTrue(result.diagnosis.check_selectors)
        other = self.crawl(page("byline"), keyword="different")
        self.assertEqual(other.review.baseline, {})

    def test_first_page_and_output_are_independent_and_bounded(self):
        result = self.crawl(page("new"), limit=2)
        self.assertEqual(result.review.first.items, 6)
        self.assertEqual(result.review.output.items, 2)
        self.assertEqual(len(result.review.output.missing["author"]), 2)
        self.assertLessEqual(len(result.review.first.missing["author"]), 3)
        review = QualityReview(self.site)
        review.capture("a" * (MAX_HTML + 1), "", [])
        review.capture(page(), "", [])
        self.assertFalse(review.html)

    def test_ai_only_receives_structure_then_offline_replay(self):
        html = '<script>secret</script><a href="?token=private">user</a>' + page("byline")
        review = self.crawl(html).review
        client = Mock()
        client.structured.return_value = {
            "selector": "b.byline", "attr": "href", "container": "body"
        }
        selector = suggest_repair(review, "author", client)
        self.assertEqual(selector, "b.byline")
        request = str(client.structured.call_args)
        self.assertIn("byline", request)
        for value in ("secret", "姓名", "标题0", "token=private", "pack.invalid"):
            self.assertNotIn(value, request)
        proposal = replay(review, "author", selector)
        self.assertEqual((proposal.before, proposal.after), (0, 6))
        self.assertIn("姓名0", proposal.examples[0])
        self.assertEqual(self.site.list_rule.fields["author"].selector, ".old")
        before = self.config.read_bytes()
        apply_repair(self.config, proposal)
        self.assertEqual(self.config.read_bytes(), before.replace(b"'.old'", b'"b.byline"'))
        self.assertEqual(load_config(self.config).get("demo").list_rule.fields["author"].attr, "text")

    def test_protect_existing_values_and_reject_no_improvement(self):
        html = page("byline").replace('<b class="byline">姓名0', '<i class="old">原作者</i><b class="byline">姓名0')
        review = self.crawl(html).review
        for selector in ("b.byline", "i", ".not-found", "["):
            with self.subTest(selector=selector), self.assertRaises(ValueError):
                replay(review, "author", selector)

    def test_container_repair_requires_real_field_hits(self):
        review = self.crawl(page().replace("article", "section") + "<aside>广告</aside>").review
        with self.assertRaises(ValueError):
            replay(review, None, "aside")
        plan = replay(review, None, "section")
        self.assertEqual((plan.before, plan.after), (0, 6))
        apply_repair(self.config, plan)
        self.assertEqual(load_config(self.config).get("demo").list_rule.container, "section")

    def test_do_not_overwrite_changed_site_or_accept_unverified_edit(self):
        review = self.crawl(page("new")).review
        proposal = replay(review, "author", ".new")
        with self.assertRaises(ValueError):
            apply_repair(self.config, replace(proposal, selector="div"))
        self.config.write_text(CONFIG.replace("h2", "h3"), encoding="utf8")
        with self.assertRaises(ValueError):
            apply_repair(self.config, proposal)
        self.assertIn(".old", self.config.read_text(encoding="utf8"))

    def test_same_site_already_good_and_bad_ai_response(self):
        review = self.crawl(page("byline")).review
        client = Mock()
        with self.assertRaises(ValueError):
            suggest_repair(review, "title", client)
        client.structured.assert_not_called()
        for data in (None, [], {"selector": []}, {"selector": ""}):
            client.structured.return_value = data
            with self.assertRaises(ValueError):
                suggest_repair(review, "author", client)

    def test_preserve_unrelated_edits_and_verify_simple_field(self):
        self.config.write_text(CONFIG.replace("title: h2", "title: h3"), encoding="utf8")
        self.site = load_config(self.config).get("demo")
        review = self.crawl(page()).review
        proposal = replay(review, "title", "h2")
        with self.config.open("a", encoding="utf8") as stream:
            stream.write("# new comment\n")
        apply_repair(self.config, proposal)
        self.assertIn("# new comment", self.config.read_text(encoding="utf8"))
        self.assertEqual(load_config(self.config).get("demo").list_rule.fields["title"].selector, "h2")

    def test_no_sample_for_json_or_unrequested_review(self):
        self.site.source = "json"
        self.site.list_rule.container = "data"
        result = self.crawl('{"data":[{"h2":"x"}]}')
        self.assertEqual(result.review.first.items, 1)
        self.assertFalse(result.review.html)
        self.assertIsNone(CrawlRunner(CrawlRequest(self.site, self.root / "other", ["csv"])).run().review)
