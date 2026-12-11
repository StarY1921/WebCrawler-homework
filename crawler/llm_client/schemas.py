"""LLM 客户端的数据契约：输入输出一律用 dataclass 写清楚。

这样做的原因很简单：调用大模型最容易出的问题不是网络，而是"返回了一个
看起来像 JSON 的东西，但字段名 / 类型和下游对不上"。把契约放在这里，
客户端和爬虫钩子都按同一份定义校验，出错时能明确告诉调用方降级。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

# 允许抽取的字段类型；不在列表里的一律按 string 处理。
FIELD_TYPES = ("string", "number", "integer", "boolean", "array")


@dataclass(frozen=True)
class FieldSpec:
    """一个待抽取字段：名字 + 给模型看的说明 + 期望类型。"""

    name: str
    description: str = ""
    type: str = "string"

    @property
    def json_type(self) -> str:
        value = str(self.type or "string").strip().lower()
        return value if value in FIELD_TYPES else "string"


@dataclass(frozen=True)
class ExtractRequest:
    """把一段非结构化文本抽成字段。"""

    text: str
    fields: Sequence[FieldSpec]
    title: str = ""
    url: str = ""


@dataclass
class ExtractResult:
    values: Dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.0
    cached: bool = False

    def empty(self) -> bool:
        return not any(value not in (None, "", [], {}) for value in self.values.values())


@dataclass(frozen=True)
class ClassifyRequest:
    """判断一条数据属于哪个标签；target 由调用方比对。"""

    text: str
    labels: Sequence[str]
    title: str = ""


@dataclass
class ClassifyResult:
    label: str = ""
    confidence: float = 0.0
    reason: str = ""
    cached: bool = False


@dataclass(frozen=True)
class ScoreRequest:
    """按查询词给候选结果打相关性分（0–1）。"""

    query: str
    text: str
    title: str = ""


@dataclass
class ScoreResult:
    score: float = 0.0
    reason: str = ""
    cached: bool = False


@dataclass(frozen=True)
class BatchScoreItem:
    """批量打分里的一条候选；key 由调用方提供，用于把结果映射回原数据。"""

    key: str
    text: str
    title: str = ""


@dataclass(frozen=True)
class QueryRewriteRequest:
    """把一句搜索词改写成多条更适合目标站点检索的查询。"""

    query: str
    context: str = ""
    max_queries: int = 5


@dataclass
class QueryRewriteResult:
    queries: List[str] = field(default_factory=list)
    reason: str = ""
    cached: bool = False


@dataclass
class ChatUsage:
    """一次调用的用量；缓存命中时 token 记 0，但仍计入调用次数。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency: float = 0.0
    attempts: int = 1
    cached: bool = False

    def add(self, other: "ChatUsage") -> None:
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.total_tokens += other.total_tokens
        self.latency += other.latency
        self.attempts += other.attempts

    def to_dict(self) -> Dict[str, Any]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "latency": round(self.latency, 4),
            "attempts": self.attempts,
            "cached": self.cached,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> "ChatUsage":
        if not isinstance(raw, dict):
            return cls()
        return cls(
            prompt_tokens=_as_int(raw.get("prompt_tokens")),
            completion_tokens=_as_int(raw.get("completion_tokens")),
            total_tokens=_as_int(raw.get("total_tokens")),
            latency=_as_float(raw.get("latency")),
            attempts=max(1, _as_int(raw.get("attempts"), 1)),
            cached=bool(raw.get("cached", False)),
        )


@dataclass
class ChatResult:
    """一次 chat 调用的最终结果。"""

    content: str
    usage: ChatUsage = field(default_factory=ChatUsage)
    model: str = ""
    finish_reason: str = ""

    def to_cache(self) -> Dict[str, Any]:
        return {
            "content": self.content,
            "usage": self.usage.to_dict(),
            "model": self.model,
            "finish_reason": self.finish_reason,
        }

    @classmethod
    def from_cache(cls, raw: Any) -> Optional["ChatResult"]:
        if not isinstance(raw, dict) or not isinstance(raw.get("content"), str):
            return None
        usage = ChatUsage.from_dict(raw.get("usage"))
        usage.cached = True
        # 缓存命中不消耗 token，避免把历史用量重复计入预算
        usage.prompt_tokens = 0
        usage.completion_tokens = 0
        usage.total_tokens = 0
        return cls(
            content=raw["content"],
            usage=usage,
            model=str(raw.get("model", "") or ""),
            finish_reason=str(raw.get("finish_reason", "") or ""),
        )


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def object_schema(
    properties: Dict[str, Any],
    *,
    required: Sequence[str] = (),
    additional_properties: bool = False,
) -> Dict[str, Any]:
    """拼一个最小的 JSON Schema；只用于提示模型，不做完整校验。"""
    schema: Dict[str, Any] = {
        "type": "object",
        "properties": dict(properties),
        "additionalProperties": additional_properties,
    }
    if required:
        schema["required"] = list(required)
    return schema


def extract_schema(fields: Sequence[FieldSpec]) -> Dict[str, Any]:
    """抽取结果的 schema：字段都可空，避免模型为了"填满"而编造。"""
    properties = {}
    for item in fields:
        kind = getattr(item, "json_type", None) or getattr(item, "type", "string")
        properties[item.name] = {
            "type": [kind, "null"],
            "description": getattr(item, "description", "") or item.name,
        }
    return object_schema(properties)


def extract_batch_schema(fields: Sequence[FieldSpec]) -> Dict[str, Any]:
    return object_schema(
        {
            "results": {
                "type": "array",
                "items": object_schema(
                    {
                        "id": {"type": "string"},
                        "fields": extract_schema(fields),
                    },
                    required=["id", "fields"],
                ),
            }
        },
        required=["results"],
    )


def classify_schema(labels: Sequence[str]) -> Dict[str, Any]:
    return object_schema(
        {
            "label": {"type": "string", "enum": list(labels)},
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            "reason": {"type": "string"},
        },
        required=["label"],
    )


def classify_batch_schema(labels: Sequence[str]) -> Dict[str, Any]:
    return object_schema(
        {
            "results": {
                "type": "array",
                "items": object_schema(
                    {
                        "id": {"type": "string"},
                        "label": {"type": "string", "enum": list(labels)},
                        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                        "reason": {"type": "string"},
                    },
                    required=["id", "label"],
                ),
            }
        },
        required=["results"],
    )


def score_schema() -> Dict[str, Any]:
    return object_schema(
        {
            "score": {"type": "number", "minimum": 0, "maximum": 1},
            "reason": {"type": "string"},
        },
        required=["score"],
    )


def batch_score_schema() -> Dict[str, Any]:
    return object_schema(
        {
            "results": {
                "type": "array",
                "items": object_schema(
                    {
                        "id": {"type": "integer"},
                        "score": {"type": "number", "minimum": 0, "maximum": 1},
                        "reason": {"type": "string"},
                    },
                    required=["id", "score"],
                ),
            }
        },
        required=["results"],
    )


def dedupe_schema() -> Dict[str, Any]:
    """语义去重：只返回重复组，没有重复就是空数组。"""
    return object_schema(
        {
            "groups": {
                "type": "array",
                "items": object_schema(
                    {
                        "ids": {"type": "array", "items": {"type": "string"}},
                        "reason": {"type": "string"},
                    },
                    required=["ids"],
                ),
            }
        },
        required=["groups"],
    )


def suggest_schema() -> Dict[str, Any]:
    """解析规则建议：容器 + 字段选择器 + 下一页选择器。"""
    field_schema = object_schema(
        {
            "selector": {"type": "string"},
            "attr": {"type": "string", "enum": ["text", "href", "src", "html"]},
        },
        required=["selector"],
    )
    return object_schema(
        {
            "container": {"type": "string"},
            "fields": {"type": "object", "additionalProperties": field_schema},
            "next": {"type": "string"},
            "notes": {"type": "string"},
        },
        required=["container", "fields"],
    )


def query_rewrite_schema() -> Dict[str, Any]:
    return object_schema(
        {
            "queries": {"type": "array", "items": {"type": "string"}},
            "reason": {"type": "string"},
        },
        required=["queries"],
    )
