"""采集诊断。用去重和模型处理前的首屏样本判断列表规则是否可能退化。"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import time
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping, Sequence

from .config import SiteConfig
from .quality import QualityTracker, quality_path

if TYPE_CHECKING:
    from .spider import Stats


logger = logging.getLogger("crawler")
MIN_FIELD_SAMPLE = 5
MAX_FIELD_SAMPLE = 200
MAX_PROFILES = 64
HEALTHY_FILL = 0.8
LOW_FILL = 0.4


@dataclass(frozen=True)
class CrawlDiagnosis:
    code: str
    title: str
    detail: str

    @property
    def check_selectors(self) -> bool:
        return self.code in {"container_drift", "field_drift"}


class CrawlDiagnostics:
    def __init__(self, site: SiteConfig, output: str | Path) -> None:
        self.site = site
        path = quality_path(output)
        self.path = path.with_name(path.name.removesuffix(".quality.json") + ".crawl-health.sqlite3")
        field_names = [
            name for name, rule in site.list_rule.fields.items()
            if rule.selector and not rule.default and not rule.template
        ]
        self.first_page = QualityTracker(field_names)
        self.first_page_count: int | None = None
        self.baseline: tuple[int, int, dict[str, float]] | None = None
        self.matched = 0
        self.list_errors = 0
        self.detail_errors = 0

    def observe(self, rows: Sequence[dict[str, Any]], *, primary: bool) -> None:
        self.matched += len(rows)
        # sitemap 的首个 URL 可能每轮变化，适合统计匹配数，但不适合当作同一首屏比较。
        if primary and self.first_page_count is None and self.site.sitemap is None:
            self.first_page_count = len(rows)
            for row in rows[:MAX_FIELD_SAMPLE]:
                self.first_page.observe(row)

    def page_error(self, stage: str) -> None:
        if stage == "list":
            self.list_errors += 1
        elif stage == "detail":
            self.detail_errors += 1

    def finish(
        self,
        stats: Stats,
        *,
        keyword: str,
        variables: Mapping[str, str],
        storage_state: str | None,
        stopped: bool,
        save: bool,
    ) -> CrawlDiagnosis:
        counts = f"匹配 {self.matched} 条 · 写入 {stats.items} 条 · 重复 {stats.duplicates} 条"
        if stopped:
            return CrawlDiagnosis("stopped", "运行已停止", counts)
        if self.list_errors or stats.errors > self.detail_errors or stats.aborted:
            return CrawlDiagnosis(
                "list_error", "列表读取或解析失败",
                f"列表失败 {self.list_errors} 处 · 详情失败 {self.detail_errors} 处 · {counts}",
            )
        if self.detail_errors:
            return CrawlDiagnosis("detail_error", "部分详情页读取失败", f"详情失败 {self.detail_errors} 处 · {counts}")

        if self.first_page_count is not None:
            profile = self._profile(keyword, variables, storage_state)
            baseline = self.baseline = self._load(profile) if profile else None
            if baseline and not self.first_page_count:
                return CrawlDiagnosis(
                    "container_drift", "首屏命中可能异常",
                    f"同一首屏之前命中 {baseline[0]} 条，本轮为 0。{counts}",
                )
            if baseline and min(baseline[1], self.first_page.items) >= MIN_FIELD_SAMPLE:
                drops = [
                    f"{name} {baseline[2][name]:.0%} → {current.rate:.0%}"
                    for name, current in self.first_page.fields.items()
                    if baseline[2].get(name, 0) >= HEALTHY_FILL and current.rate <= LOW_FILL
                ]
                if drops:
                    fields = "、".join(drops[:3])
                    if len(drops) > 3:
                        fields += f"等 {len(drops)} 个字段"
                    return CrawlDiagnosis("field_drift", "首屏字段填充率下降", f"{fields}。{counts}")
            if (
                profile and save and self.first_page_count
                and (baseline is None or self.first_page.items >= MIN_FIELD_SAMPLE)
            ):
                self._save(profile, self.first_page_count)

        if not self.matched:
            return CrawlDiagnosis("empty", "页面可读取，本轮没有匹配条目", counts)
        if not stats.items:
            return CrawlDiagnosis("unchanged", "页面有匹配，本轮没有新增记录", counts)
        return CrawlDiagnosis("healthy", "采集完成", counts)

    def _profile(self, keyword: str, variables: Mapping[str, str], storage_state: str | None) -> str:
        site = self.site
        # 只存比较标识和计数，查询词、样本正文、登录态路径都不写入诊断库。
        config = [
            1, site.key, site.source, site.start_urls, keyword, {**site.variables, **variables},
            site.fixtures, site.render, site.encoding, storage_state,
            asdict(site.list_rule), asdict(site.request) if site.request else None,
            asdict(site.cursor) if site.cursor else None,
            [asdict(action) for action in site.actions],
        ]
        try:
            encoded = json.dumps(config, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
        except (TypeError, ValueError, UnicodeError):
            logger.debug("无法生成采集诊断比较标识", exc_info=True)
            return ""
        return hashlib.sha256(encoded).hexdigest()

    def _load(self, profile: str) -> tuple[int, int, dict[str, float]] | None:
        if not self.path.is_file():
            return None
        try:
            with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.2)) as conn:
                row = conn.execute("SELECT hits, samples, rates FROM profiles WHERE id = ?", (profile,)).fetchone()
            if row:
                rates = json.loads(row[2])
                if isinstance(rates, dict) and all(isinstance(value, (int, float)) for value in rates.values()):
                    return int(row[0]), int(row[1]), rates
        except (OSError, sqlite3.Error, ValueError, TypeError):
            logger.debug("读取采集诊断基线失败", exc_info=True)
        return None

    def _save(self, profile: str, hits: int) -> None:
        rates = {name: stats.rate for name, stats in self.first_page.fields.items()}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(str(self.path), timeout=0.2)) as conn, conn:
                conn.execute(
                    "CREATE TABLE IF NOT EXISTS profiles "
                    "(id TEXT PRIMARY KEY, hits INTEGER, samples INTEGER, rates TEXT, updated INTEGER)"
                )
                conn.execute(
                    "INSERT OR REPLACE INTO profiles VALUES (?, ?, ?, ?, ?)",
                    (profile, hits, self.first_page.items, json.dumps(rates), time.time_ns()),
                )
                conn.execute(
                    "DELETE FROM profiles WHERE id IN "
                    "(SELECT id FROM profiles ORDER BY updated DESC, id LIMIT -1 OFFSET ?)",
                    (MAX_PROFILES,),
                )
        except (OSError, sqlite3.Error):
            logger.debug("保存采集诊断基线失败", exc_info=True)
