"""把 LLM 功能接到爬虫数据流上。

只做两件事：

* ``enrich_page``：一页的所有列表行进来，分类 / 打分 / 抽取后返回；
* ``enrich_item``：详情字段合并后，补齐列表阶段没拿到的字段。

两个方法都不抛异常：LLM 挂了、返回乱七八糟、预算用完，都返回原数据并记
一次降级。这样爬虫的抓取、去重、落盘逻辑完全不用改，最坏情况只是少几列。
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any, Dict, List, Optional, Sequence

from ..config import LlmExtractRule, LlmSiteRule, SiteConfig
from .client import LlmClient
from .config import LlmConfig
from .local_server import get_local_server
from .features import (
    classify_item,
    classify_items,
    extract_fields,
    extract_fields_batch,
    item_text,
    score_relevance,
    score_relevance_batch,
)
from .schemas import (
    BatchScoreItem,
    ClassifyRequest,
    ExtractRequest,
    FieldSpec,
    ScoreRequest,
)

logger = logging.getLogger("crawler.llm")


class ItemEnricher:
    """按站点 ``llm:`` 配置增补字段；共享一个客户端和缓存。"""

    def __init__(
        self,
        site: SiteConfig,
        config: LlmConfig,
        client: LlmClient,
        *,
        keyword: str = "",
        logger_: Optional[logging.Logger] = None,
    ) -> None:
        self.site = site
        self.rule: LlmSiteRule = site.llm  # type: ignore[assignment]
        self.config = config
        self.client = client
        self.keyword = str(keyword or "").strip()
        self.logger = logger_ or logger
        self._unique = set(site.unique_by)
        self._field_names = list(site.field_names)
        self._degraded = 0
        # 功能开关：LLM_FEATURES 里没开的，即使站点 YAML 配了也不调用。
        # 站点配置里是 crawler.config.LlmFieldSpec；功能层用 schemas.FieldSpec，
        # 这里做一次转换，避免两个模块互相 import 造成循环依赖。
        self._extract_fields: List[FieldSpec] = (
            [
                FieldSpec(
                    name=spec.name,
                    description=spec.description,
                    type=spec.type,
                )
                for spec in self.rule.extract.fields
            ]
            if self.rule.extract and config.feature_enabled("extract")
            else []
        )
        self._classify_enabled = bool(
            self.rule.classify is not None and config.feature_enabled("classify")
        )
        self._score_enabled = bool(
            self.rule.score is not None and config.feature_enabled("score")
        )

    @property
    def needs_text(self) -> bool:
        """是否需要在 Spider 里顺手挂一份 ``_llm_text``。"""
        return bool(self._extract_fields)

    @property
    def active(self) -> bool:
        return bool(
            self.config.enabled
            and self.rule.enabled
            and self.client.available
            and (self._extract_fields or self._classify_enabled or self._score_enabled)
        )

    def summary_line(self) -> str:
        return self.client.metrics.summary_line()

    def log_summary(self) -> None:
        self.client.metrics.log_summary()

    def close(self) -> None:
        self.client.close()

    # ------------------------------------------------------------------
    # 页面级：分类 / 打分 / 抽取
    # ------------------------------------------------------------------

    def enrich_page(self, rows: List[Dict[str, Any]], base_url: str = "") -> List[Dict[str, Any]]:
        """一页数据进来，按配置批量处理；返回过滤后的列表。"""
        if not rows or not self.active:
            return rows
        try:
            by_key = {str(index): row for index, row in enumerate(rows)}
            entries = self._entries(rows)
            if not entries:
                return rows

            if self._classify_enabled:
                self._apply_classify(by_key, entries)
                entries = self._kept_entries(by_key, entries)
            if self._score_enabled and entries:
                self._apply_score(by_key, entries)
                entries = self._kept_entries(by_key, entries)
            if self._extract_fields and entries:
                fields = self._missing_fields(by_key, entries)
                if fields:
                    extract_entries = self._entries_needing_fields(by_key, entries, fields)
                    if extract_entries:
                        self._apply_extract(by_key, extract_entries, fields)

            kept: List[Dict[str, Any]] = []
            dropped = 0
            for row in rows:
                if row.pop("_llm_drop", False):
                    dropped += 1
                else:
                    kept.append(row)
            if dropped:
                self.logger.info("LLM 过滤 %d 条（目标标签或分数不匹配）", dropped)
            return kept
        except Exception:  # noqa: BLE001 - 增强失败必须回到原数据
            self._degrade("页面级 LLM 处理异常")
            self.logger.debug("页面级 LLM 处理异常", exc_info=True)
            for row in rows:
                row.pop("_llm_drop", None)
            return rows

    # ------------------------------------------------------------------
    # 条目级：详情字段合并后补齐
    # ------------------------------------------------------------------

    def enrich_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        """补齐页面级没拿到的字段；不覆盖已有值，不碰 unique_by。"""
        if not self.active:
            item.pop("_llm_text", None)
            return item
        try:
            text = item_text(item, self._field_names, limit=self.config.max_input_chars)
            if self._extract_fields:
                missing = [spec for spec in self._extract_fields if _empty(item.get(spec.name))]
                if missing and text:
                    result = extract_fields(
                        self.client,
                        ExtractRequest(
                            text=text,
                            fields=missing,
                            title=_title_of(item),
                            url=_url_of(item),
                        ),
                        normalize=bool(self.rule.extract and self.rule.extract.normalize),
                    )
                    if result is not None:
                        for name, value in result.values.items():
                            self._safe_set(item, name, value)

            classify_rule = self.rule.classify if self._classify_enabled else None
            if classify_rule is not None and _empty(item.get(classify_rule.field)) and text:
                result = classify_item(
                    self.client,
                    ClassifyRequest(text=text, labels=classify_rule.labels, title=_title_of(item)),
                )
                if result is not None:
                    self._safe_set(item, classify_rule.field, result.label)

            score_rule = self.rule.score if self._score_enabled else None
            query = _score_query(score_rule, self.keyword) if score_rule is not None else ""
            if score_rule is not None and query and _empty(item.get(score_rule.field)) and text:
                result = score_relevance(
                    self.client,
                    ScoreRequest(query=query, text=text, title=_title_of(item)),
                )
                if result is not None:
                    self._safe_set(item, score_rule.field, round(result.score, 3))
        except Exception:  # noqa: BLE001 - 单条失败不影响整轮
            self._degrade("条目级 LLM 处理异常")
            self.logger.debug("条目级 LLM 处理异常", exc_info=True)
        finally:
            item.pop("_llm_text", None)
        return item

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------

    def _entries(self, rows: Sequence[Dict[str, Any]]) -> List[tuple[str, str, str]]:
        entries: List[tuple[str, str, str]] = []
        for index, row in enumerate(rows):
            text = item_text(row, self._field_names, limit=self.config.max_input_chars)
            if not text:
                continue
            # 用页内序号而不是 id(row)：跨进程稳定，批量提示词才能命中缓存
            entries.append((str(index), _title_of(row), text))
        return entries

    @staticmethod
    def _kept_entries(
        by_key: Dict[str, Dict[str, Any]], entries: Sequence[tuple[str, str, str]]
    ) -> List[tuple[str, str, str]]:
        """分类 / 打分已经判定要丢掉的行，不再送去打分或抽取，省 token。"""
        return [entry for entry in entries if not by_key[entry[0]].get("_llm_drop")]

    def _missing_fields(
        self, by_key: Dict[str, Dict[str, Any]], entries: Sequence[tuple[str, str, str]]
    ) -> List[FieldSpec]:
        """只把"至少有一行还空着"的字段送去抽取。"""
        rows = [by_key[key] for key, _, _ in entries]
        return [
            spec
            for spec in self._extract_fields
            if any(_empty(row.get(spec.name)) for row in rows)
        ]

    @staticmethod
    def _entries_needing_fields(
        by_key: Dict[str, Dict[str, Any]],
        entries: Sequence[tuple[str, str, str]],
        fields: Sequence[FieldSpec],
    ) -> List[tuple[str, str, str]]:
        """只把确实缺字段的行送去抽取，已经填好的行不再花 token。"""
        return [
            entry
            for entry in entries
            if any(_empty(by_key[entry[0]].get(spec.name)) for spec in fields)
        ]

    def _apply_classify(
        self, by_key: Dict[str, Dict[str, Any]], entries: Sequence[tuple[str, str, str]]
    ) -> None:
        rule = self.rule.classify
        if rule is None:
            return
        results = classify_items(self.client, entries, rule.labels)
        if not results:
            self._degrade("批量分类没有返回可用结果")
            return
        for key, result in results.items():
            row = by_key.get(key)
            if row is None:
                continue
            self._safe_set(row, rule.field, result.label)
            if rule.target and result.label != rule.target:
                row["_llm_drop"] = True

    def _apply_score(
        self, by_key: Dict[str, Dict[str, Any]], entries: Sequence[tuple[str, str, str]]
    ) -> None:
        rule = self.rule.score
        if rule is None:
            return
        query = _score_query(rule, self.keyword)
        if not query:
            return
        items = [BatchScoreItem(key=key, text=text, title=title) for key, title, text in entries]
        results = score_relevance_batch(self.client, query, items)
        if not results:
            self._degrade("批量打分没有返回可用结果")
            return
        for key, result in results.items():
            row = by_key.get(key)
            if row is None:
                continue
            self._safe_set(row, rule.field, round(result.score, 3))
            if rule.drop_below and result.score < rule.threshold:
                row["_llm_drop"] = True

    def _apply_extract(
        self,
        by_key: Dict[str, Dict[str, Any]],
        entries: Sequence[tuple[str, str, str]],
        fields: Sequence[FieldSpec],
    ) -> None:
        results = extract_fields_batch(
            self.client,
            entries,
            fields,
            normalize=bool(self.rule.extract and self.rule.extract.normalize),
        )
        if not results:
            self._degrade("批量抽取没有返回可用结果")
            return
        for key, values in results.items():
            row = by_key.get(key)
            if row is None:
                continue
            for name, value in values.items():
                self._safe_set(row, name, value)

    def _safe_set(self, item: Dict[str, Any], name: str, value: Any) -> None:
        if name in self._unique:
            return
        if not _empty(item.get(name)):
            return
        item[name] = value

    def _degrade(self, message: str) -> None:
        self._degraded += 1
        self.client.metrics.record_degraded()
        if self._degraded <= 3 or self._degraded % 20 == 0:
            self.logger.warning("%s（第 %d 次，已回退原规则）", message, self._degraded)


def build_enricher(
    site: SiteConfig,
    config: LlmConfig,
    *,
    keyword: str = "",
    logger_: Optional[logging.Logger] = None,
) -> Optional[ItemEnricher]:
    """按配置决定是否创建；返回 None 时调用方完全走原逻辑。"""
    if not config.enabled or site.fixtures:
        return None
    rule = site.llm
    if rule is None or not rule.enabled:
        return None
    has_work = bool(
        (rule.extract is not None and config.feature_enabled("extract"))
        or (rule.classify is not None and config.feature_enabled("classify"))
        or (rule.score is not None and config.feature_enabled("score"))
    )
    if not has_work:
        return None
    if not (config.allow_content or rule.allow_content):
        (logger_ or logger).warning(
            "站点 %s 配置了 llm，但未允许发送网页内容（LLM_ALLOW_CONTENT=1 "
            "或站点 llm.allow_content: true），本次跳过 LLM 增强",
            site.key,
        )
        return None
    if config.autostart:
        try:
            get_local_server(config, logger_=logger_).ensure_started()
        except Exception as exc:  # noqa: BLE001 - 本地模型起不来就回退规则
            (logger_ or logger).warning(
                "本地模型自动启动失败，本次跳过 LLM 增强：%s", exc
            )
            return None
    client = LlmClient(config, logger=logger_ or logger)
    (logger_ or logger).info("LLM 增强已开启：%s", config.describe())
    return ItemEnricher(site, config, client, keyword=keyword, logger_=logger_)


def apply_field_override(site: SiteConfig, expression: str) -> None:
    """CLI ``--llm-fields company:公司名称,salary`` 的落地。"""
    raw = str(expression or "").strip()
    if not raw:
        return
    specs: List[FieldSpec] = []
    for part in raw.split(","):
        name, _, description = part.strip().partition(":")
        name = name.strip()
        if not name:
            continue
        if not name.replace("_", "").isalnum():
            raise ValueError(f"字段名不合法：{name!r}")
        specs.append(FieldSpec(name=name, description=description.strip() or name))
    if not specs:
        return
    rule = site.llm or LlmSiteRule(enabled=True, allow_content=False)
    extraction = replace(rule.extract, fields=specs) if rule.extract is not None else LlmExtractRule(fields=specs)
    site.llm = replace(rule, extract=extraction)


def _score_query(rule: Any, keyword: str) -> str:
    query = str(getattr(rule, "query", "") or "").strip()
    if query:
        return query
    return str(keyword or "").strip()


def _title_of(item: Dict[str, Any]) -> str:
    for key in ("title", "name", "_title"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:200]
    return ""


def _url_of(item: Dict[str, Any]) -> str:
    for key in ("url", "link", "_url"):
        value = item.get(key)
        if isinstance(value, str) and value.startswith(("http://", "https://")):
            return value[:500]
    return ""


def _empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, dict)):
        return len(value) == 0
    return False
