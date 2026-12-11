"""LLM 功能函数：每个能力一个纯函数，输入输出都是 schemas 里的 dataclass。

这一层不碰爬虫、不写文件、不读配置以外的状态；调用方（hooks / CLI / GUI）
负责把结果合并回数据流。任何 LLM 失败都返回 ``None``，由调用方决定降级到
哪条规则，而不是在功能层里偷偷猜一个默认值。
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlsplit, urlunsplit

from ..llm import redact_pii
from .client import LlmClient, LlmError
from .prompts import (
    classify_batch_messages,
    classify_messages,
    extract_batch_messages,
    extract_messages,
    rewrite_messages,
    score_batch_messages,
    score_messages,
    suggest_messages,
)
from .schemas import (
    BatchScoreItem,
    ClassifyRequest,
    ClassifyResult,
    ExtractRequest,
    ExtractResult,
    FieldSpec,
    QueryRewriteRequest,
    QueryRewriteResult,
    ScoreRequest,
    ScoreResult,
    batch_score_schema,
    classify_batch_schema,
    classify_schema,
    extract_batch_schema,
    extract_schema,
    query_rewrite_schema,
    score_schema,
    suggest_schema,
)

logger = logging.getLogger("crawler.llm")

_EMPTY_MARKERS = {"", "null", "none", "n/a", "na", "未知", "暂无", "无", "-"}


# ---------------------------------------------------------------------------
# 抽取
# ---------------------------------------------------------------------------


def extract_fields(
    client: LlmClient,
    request: ExtractRequest,
    *,
    normalize: bool = True,
    model: Optional[str] = None,
) -> Optional[ExtractResult]:
    """从一段文本抽字段；失败返回 None，调用方保留原值。"""
    if not request.text.strip() or not request.fields:
        return None
    safe_request = ExtractRequest(
        text=_redact(request.text),
        fields=request.fields,
        title=_redact(request.title),
        url=_safe_url(request.url),
    )
    messages = extract_messages(
        safe_request, max_chars=client.config.max_input_chars, normalize=normalize
    )
    try:
        data = client.structured(
            messages,
            schema_name="extract_fields",
            schema=extract_schema(request.fields),
            model=model,
        )
    except LlmError as exc:
        logger.debug("字段抽取失败：%s", exc)
        return None
    values = _clean_values(data, request.fields)
    return ExtractResult(values=values)


def extract_fields_batch(
    client: LlmClient,
    items: Sequence[Tuple[str, str, str]],
    fields: Sequence[FieldSpec],
    *,
    normalize: bool = True,
    model: Optional[str] = None,
    fallback: bool = True,
) -> Dict[str, Dict[str, Any]]:
    """一次抽多条；返回 ``{key: {字段: 值}}``。

    items 是 ``(key, title, text)``。批量解析失败时，按配置逐条重试，
    这样单条坏数据不会拖垮整页。
    """
    if not items or not fields:
        return {}
    batch_size = max(1, client.config.batch_size)
    result: Dict[str, Dict[str, Any]] = {}
    for start in range(0, len(items), batch_size):
        chunk = list(items[start:start + batch_size])
        safe_chunk = [
            (key, _redact(title), _redact(text)) for key, title, text in chunk
        ]
        messages = extract_batch_messages(
            safe_chunk,
            fields,
            max_batch_chars=client.config.max_batch_chars,
            normalize=normalize,
        )
        try:
            data = client.structured(
                messages,
                schema_name="extract_fields_batch",
                schema=extract_batch_schema(fields),
                model=model,
            )
            result.update(_parse_batch_extract(data, fields))
        except LlmError as exc:
            logger.debug("批量字段抽取失败：%s", exc)
        if not fallback:
            continue
        missing = [item for item in chunk if item[0] not in result]
        for key, title, text in missing:
            single = extract_fields(
                client,
                ExtractRequest(text=text, fields=fields, title=title),
                normalize=normalize,
                model=model,
            )
            if single is not None:
                result[key] = single.values
    return result


# ---------------------------------------------------------------------------
# 分类 / 目标判定
# ---------------------------------------------------------------------------


def classify_item(
    client: LlmClient, request: ClassifyRequest, *, model: Optional[str] = None
) -> Optional[ClassifyResult]:
    if not request.text.strip() or not request.labels:
        return None
    safe_request = ClassifyRequest(
        text=_redact(request.text),
        labels=request.labels,
        title=_redact(request.title),
    )
    messages = classify_messages(safe_request, max_chars=client.config.max_input_chars)
    try:
        data = client.structured(
            messages,
            schema_name="classify_item",
            schema=classify_schema(request.labels),
            model=model,
        )
    except LlmError as exc:
        logger.debug("分类失败：%s", exc)
        return None
    return _clean_classify(data, request.labels)


def classify_items(
    client: LlmClient,
    items: Sequence[Tuple[str, str, str]],
    labels: Sequence[str],
    *,
    model: Optional[str] = None,
    fallback: bool = True,
) -> Dict[str, ClassifyResult]:
    """批量分类；返回 ``{key: ClassifyResult}``。"""
    if not items or not labels:
        return {}
    batch_size = max(1, client.config.batch_size)
    result: Dict[str, ClassifyResult] = {}
    for start in range(0, len(items), batch_size):
        chunk = list(items[start:start + batch_size])
        safe_chunk = [
            (key, _redact(title), _redact(text)) for key, title, text in chunk
        ]
        messages = classify_batch_messages(
            safe_chunk, labels, max_batch_chars=client.config.max_batch_chars
        )
        try:
            data = client.structured(
                messages,
                schema_name="classify_items",
                schema=classify_batch_schema(labels),
                model=model,
            )
            result.update(_parse_batch_classify(data, labels))
        except LlmError as exc:
            logger.debug("批量分类失败：%s", exc)
        if not fallback:
            continue
        for key, title, text in chunk:
            if key in result:
                continue
            single = classify_item(
                client,
                ClassifyRequest(text=text, labels=labels, title=title),
                model=model,
            )
            if single is not None:
                result[key] = single
    return result


# ---------------------------------------------------------------------------
# 相关性打分
# ---------------------------------------------------------------------------


def score_relevance(
    client: LlmClient, request: ScoreRequest, *, model: Optional[str] = None
) -> Optional[ScoreResult]:
    if not request.query.strip() or not request.text.strip():
        return None
    safe_request = ScoreRequest(
        query=_redact(request.query),
        text=_redact(request.text),
        title=_redact(request.title),
    )
    messages = score_messages(safe_request, max_chars=client.config.max_input_chars)
    try:
        data = client.structured(
            messages,
            schema_name="score_relevance",
            schema=score_schema(),
            model=model,
        )
    except LlmError as exc:
        logger.debug("相关性打分失败：%s", exc)
        return None
    return _clean_score(data)


def score_relevance_batch(
    client: LlmClient,
    query: str,
    items: Sequence[BatchScoreItem],
    *,
    model: Optional[str] = None,
    fallback: bool = True,
) -> Dict[str, ScoreResult]:
    """批量打分；返回 ``{key: ScoreResult}``。"""
    if not query.strip() or not items:
        return {}
    batch_size = max(1, client.config.batch_size)
    result: Dict[str, ScoreResult] = {}
    safe_query = _redact(query)
    for start in range(0, len(items), batch_size):
        chunk = list(items[start:start + batch_size])
        safe_chunk = [
            BatchScoreItem(key=item.key, text=_redact(item.text), title=_redact(item.title))
            for item in chunk
        ]
        messages = score_batch_messages(
            safe_query, safe_chunk, max_batch_chars=client.config.max_batch_chars
        )
        try:
            data = client.structured(
                messages,
                schema_name="score_relevance_batch",
                schema=batch_score_schema(),
                model=model,
            )
            result.update(_parse_batch_score(data))
        except LlmError as exc:
            logger.debug("批量打分失败：%s", exc)
        if not fallback:
            continue
        for item in chunk:
            if item.key in result:
                continue
            single = score_relevance(
                client,
                ScoreRequest(query=query, text=item.text, title=item.title),
                model=model,
            )
            if single is not None:
                result[item.key] = single
    return result


# ---------------------------------------------------------------------------
# 搜索词改写
# ---------------------------------------------------------------------------


def rewrite_query(
    client: LlmClient, request: QueryRewriteRequest, *, model: Optional[str] = None
) -> Optional[QueryRewriteResult]:
    if not request.query.strip():
        return None
    safe_request = QueryRewriteRequest(
        query=_redact(request.query),
        context=_redact(request.context),
        max_queries=request.max_queries,
    )
    messages = rewrite_messages(safe_request)
    try:
        data = client.structured(
            messages,
            schema_name="rewrite_query",
            schema=query_rewrite_schema(),
            model=model,
        )
    except LlmError as exc:
        logger.debug("搜索词改写失败：%s", exc)
        return None
    return _clean_queries(data, request)


# ---------------------------------------------------------------------------
# 解析规则建议
# ---------------------------------------------------------------------------


def suggest_selectors(
    client: LlmClient, outline: str, *, context: str = "", model: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """根据 HTML 骨架建议列表页选择器；失败返回 None。

    这里只负责"让模型给出候选"，不校验选择器是否命中——校验必须拿真实
    页面做（见 ``crawler/rule_suggest.py``），否则模型编造的 class 会被当成
    可用规则。
    """
    if not outline.strip():
        return None
    messages = suggest_messages(outline, context=_redact(context))
    try:
        data = client.structured(
            messages,
            schema_name="suggest_selectors",
            schema=suggest_schema(),
            model=model,
        )
    except LlmError as exc:
        logger.debug("解析规则建议失败：%s", exc)
        return None
    return _clean_suggestion(data)


# ---------------------------------------------------------------------------
# 清洗 / 解析辅助
# ---------------------------------------------------------------------------


def _clean_suggestion(data: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(data, dict):
        return None
    container = str(data.get("container") or "").strip()
    if not container:
        return None
    fields: Dict[str, Dict[str, str]] = {}
    raw_fields = data.get("fields")
    if isinstance(raw_fields, dict):
        for name, spec in raw_fields.items():
            field_name = str(name or "").strip()
            if not field_name:
                continue
            if isinstance(spec, dict):
                selector = str(spec.get("selector") or "").strip()
                attr = str(spec.get("attr") or "text").strip() or "text"
            else:
                selector = str(spec or "").strip()
                attr = "text"
            if not selector:
                continue
            fields[field_name] = {"selector": selector, "attr": attr}
    if not fields:
        return None
    return {
        "container": container,
        "fields": fields,
        "next": str(data.get("next") or "").strip(),
        "notes": str(data.get("notes") or "")[:300],
    }


def _clean_values(data: Any, fields: Sequence[FieldSpec]) -> Dict[str, Any]:
    if not isinstance(data, dict):
        return {}
    if isinstance(data.get("fields"), dict):
        data = data["fields"]
    values: Dict[str, Any] = {}
    for spec in fields:
        if spec.name not in data:
            continue
        cleaned = _clean_value(data.get(spec.name), spec)
        if cleaned is not None:
            values[spec.name] = cleaned
    return values


def _clean_value(value: Any, spec: FieldSpec) -> Any:
    if value is None:
        return None
    kind = getattr(spec, "json_type", None) or getattr(spec, "type", "string")
    if kind in ("number", "integer"):
        try:
            number = float(str(value).replace(",", "").strip())
        except (TypeError, ValueError):
            return None
        return int(number) if kind == "integer" else number
    if kind == "boolean":
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in ("true", "1", "是", "yes"):
            return True
        if text in ("false", "0", "否", "no"):
            return False
        return None
    if kind == "array":
        if isinstance(value, (list, tuple)):
            items = [str(item).strip() for item in value if str(item).strip()]
            return items or None
        text = str(value).strip()
        return [text] if text else None
    text = str(value).strip()
    if text.lower() in _EMPTY_MARKERS:
        return None
    return text


def _clean_classify(data: Any, labels: Sequence[str]) -> Optional[ClassifyResult]:
    if not isinstance(data, dict):
        return None
    label = str(data.get("label", "") or "").strip()
    if label not in labels:
        return None
    return ClassifyResult(
        label=label,
        confidence=_clamp01(data.get("confidence")),
        reason=str(data.get("reason", "") or "")[:200],
    )


def _clean_score(data: Any) -> Optional[ScoreResult]:
    if not isinstance(data, dict) or "score" not in data:
        return None
    return ScoreResult(
        score=_clamp01(data.get("score")),
        reason=str(data.get("reason", "") or "")[:200],
    )


def _parse_batch_extract(
    data: Any, fields: Sequence[FieldSpec]
) -> Dict[str, Dict[str, Any]]:
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        return {}
    result: Dict[str, Dict[str, Any]] = {}
    for row in data["results"]:
        if not isinstance(row, dict):
            continue
        key = str(row.get("id", "") or "").strip()
        if not key:
            continue
        values = _clean_values(row.get("fields"), fields)
        result[key] = values
    return result


def _parse_batch_classify(data: Any, labels: Sequence[str]) -> Dict[str, ClassifyResult]:
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        return {}
    result: Dict[str, ClassifyResult] = {}
    for row in data["results"]:
        if not isinstance(row, dict):
            continue
        key = str(row.get("id", "") or "").strip()
        label = str(row.get("label", "") or "").strip()
        if not key or label not in labels:
            continue
        result[key] = ClassifyResult(
            label=label,
            confidence=_clamp01(row.get("confidence")),
            reason=str(row.get("reason", "") or "")[:200],
        )
    return result


def _parse_batch_score(data: Any) -> Dict[str, ScoreResult]:
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        return {}
    result: Dict[str, ScoreResult] = {}
    for row in data["results"]:
        if not isinstance(row, dict):
            continue
        key = str(row.get("id", "") or "").strip()
        if not key or "score" not in row:
            continue
        result[key] = ScoreResult(
            score=_clamp01(row.get("score")),
            reason=str(row.get("reason", "") or "")[:200],
        )
    return result


def _clean_queries(data: Any, request: QueryRewriteRequest) -> Optional[QueryRewriteResult]:
    if not isinstance(data, dict) or not isinstance(data.get("queries"), list):
        return None
    raw = [str(item).strip() for item in data["queries"] if str(item).strip()]
    seen: List[str] = []
    for item in raw:
        if item not in seen:
            seen.append(item)
    original = request.query.strip()
    if original and original not in seen:
        seen.insert(0, original)
    limit = max(1, int(request.max_queries or 5))
    queries = seen[:limit]
    if not queries:
        return None
    return QueryRewriteResult(
        queries=queries,
        reason=str(data.get("reason", "") or "")[:200],
    )


def _clamp01(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number != number:
        return 0.0
    return max(0.0, min(1.0, number))


def _redact(value: Any) -> str:
    """发送前遮住手机号 / 邮箱 / 证件号；对已经遮过的文本是幂等的。"""
    return redact_pii(str(value or ""))


def _safe_url(value: Any) -> str:
    """只保留协议 / 域名 / 路径，去掉可能带 token 的查询串和锚点。"""
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        parts = urlsplit(text)
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https"):
        return ""
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def item_text(item: Dict[str, Any], field_names: Iterable[str], *, limit: int = 1500) -> str:
    """从一条数据里拼出给 LLM 的短文本：优先正文，其次短字段。"""
    for key in ("_text", "_llm_text", "_markdown"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:limit]
    parts: List[str] = []
    used = 0
    for name in field_names:
        value = item.get(name)
        if isinstance(value, (list, tuple)):
            value = " ".join(str(part) for part in value)
        if not isinstance(value, str) or not value.strip():
            continue
        if value.startswith(("http://", "https://")):
            continue
        part = f"{name}：{value.strip()}"
        parts.append(part)
        used += len(part)
        if used >= limit:
            break
    return "\n".join(parts)[:limit]
