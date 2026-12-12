from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from crawler.crawl_diagnostics import CrawlDiagnosis
from crawler.config import FieldRule, ListRule, SiteConfig
from crawler.runner import CrawlRequest, CrawlRunner
from crawler.ui.app import CrawlerApp


class CrawlDiagnosticsTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.page = self.root / "list.html"
        self.site = SiteConfig(
            key="offline", name="Offline",
            start_urls=["http://pack.invalid/list.html"],
            output=str(self.root / "result"),
            list_rule=ListRule("article", {"title": FieldRule("h2"), "author": FieldRule("span")}),
            unique_by=["title"], fixtures=str(self.root), respect_robots=False,
        )

    def run_site(self, html, **options):
        if html is None:
            self.page.unlink(missing_ok=True)
        else:
            self.page.write_text(html, encoding="utf-8")
        request = CrawlRequest(
            site=self.site, output=self.site.output, formats=["all"],
            use_cache=False, **options,
        )
        return CrawlRunner(request).run()

    def articles(self, author=True):
        return "".join(
            f"<article><h2>{i}</h2>{'<span>A</span>' if author else ''}</article>"
            for i in range(6)
        )

    def test_distinguishes_new_empty_page_from_subsequent_zero_hits(self):
        first = self.run_site("<p>no articles</p>")
        self.assertEqual(first.diagnosis.code, "empty")
        self.assertFalse(first.diagnosis.check_selectors)
        self.assertEqual(self.run_site(self.articles()).diagnosis.code, "healthy")
        for _ in range(2):
            drift = self.run_site("<p>no articles</p>")
            self.assertEqual(drift.diagnosis.code, "container_drift")
            self.assertTrue(drift.diagnosis.check_selectors)
            self.assertIn("6", drift.diagnosis.detail)
            self.assertEqual(drift.stats.errors, 0)

    def test_checks_raw_rows_even_when_all_records_are_duplicates(self):
        self.run_site(self.articles())
        clean = self.run_site(self.articles())
        self.assertEqual(clean.diagnosis.code, "unchanged")
        self.assertEqual(clean.stats.duplicates, 6)
        drift = self.run_site(self.articles(author=False))
        self.assertEqual(drift.stats.items, 0)
        self.assertEqual(drift.diagnosis.code, "field_drift")
        self.assertIn("author 100% → 0%", drift.diagnosis.detail)

    def test_failures_are_classified_and_preserve_baseline(self):
        self.run_site(self.articles())
        failed = self.run_site(None)
        self.assertEqual(failed.diagnosis.code, "list_error")
        self.assertFalse(failed.diagnosis.check_selectors)
        self.assertEqual(self.run_site("").diagnosis.code, "container_drift")

    def test_changed_selector_builds_its_own_baseline(self):
        self.run_site(self.articles())
        self.site.list_rule.fields["title"].selector = "h3"
        self.assertEqual(self.run_site("").diagnosis.code, "empty")

    def test_different_keyword_does_not_reuse_the_previous_baseline(self):
        self.run_site(self.articles(), keyword="alpha")
        self.assertEqual(self.run_site("", keyword="beta").diagnosis.code, "empty")
        self.assertEqual(self.run_site("", keyword="alpha").diagnosis.code, "container_drift")

    def test_dry_run_keeps_baseline_store_read_only(self):
        self.run_site(self.articles(), dry_run=True)
        self.assertEqual(list(self.root.glob("*.crawl-health.sqlite3")), [])
        self.run_site(self.articles())
        self.assertEqual(self.run_site("", dry_run=True).diagnosis.code, "container_drift")


    def test_json_path_uses_the_same_diagnostics(self):
        self.site.source = "json"
        self.site.list_rule = ListRule("items", {"title": FieldRule("title")})
        self.run_site('{"items": [{"title":"a"}]}')
        self.assertEqual(self.run_site('{"items": []}').diagnosis.code, "container_drift")

    def test_ui_selector_diagnosis_opens_selector_check_for_the_same_site(self):
        host = SimpleNamespace(
            _diag_bar=Mock(), _current_site=lambda: self.site,
            _retry_ctx={"site": self.site.key}, _diag_title_var=Mock(),
            _diag_detail_var=Mock(), _diag_open_btn=Mock(),
            _sync_diag_retry_btn=Mock(), _validate_selectors=Mock(), _show_overview_alert=Mock(),
        )
        diagnosis = CrawlDiagnosis("field_drift", "首屏字段填充率下降", "title 100% → 0%")
        CrawlerApp._show_selector_diagnosis(host, diagnosis)
        host._diag_open_btn.configure.assert_called_once_with(text="检查选择器", state="normal")
        host._diag_detail_var.set.assert_called_once_with(diagnosis.detail)
        CrawlerApp._open_diagnostic_url(host)
        host._validate_selectors.assert_called_once()
        host._retry_ctx["site"] = "another"
        CrawlerApp._open_diagnostic_url(host)
        host._validate_selectors.assert_called_once()
