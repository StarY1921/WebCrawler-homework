"""统一 LLM 客户端层：OpenAI 兼容接口 + 结构化输出 + 缓存 + 降级。

对外入口：

* ``LlmConfig.from_env(...)``      合并 .env / 环境变量 / settings.json
* ``LlmClient``                    同步调用、重试、限流、熔断、指标
* ``AsyncLlmClient``               异步门面（线程池实现，不阻塞事件循环）
* ``extract_fields`` 等            每个能力一个函数
* ``build_enricher``               把能力接到爬虫的页面 / 条目钩子
"""

from .cache import LlmCache
from .client import (
    AsyncLlmClient,
    LlmBudgetExceeded,
    LlmClient,
    LlmError,
    LlmHttpError,
    LlmParseError,
    LlmUnavailable,
)
from .config import (
    DEFAULT_BASE_URL,
    DEFAULT_FEATURES,
    DEFAULT_LOCAL_BASE_URL,
    DEFAULT_LOCAL_MODEL,
    DEFAULT_MODEL,
    LlmConfig,
    LlmConfigError,
    read_dotenv,
)
from .features import (
    classify_item,
    classify_items,
    extract_fields,
    extract_fields_batch,
    item_text,
    rewrite_query,
    score_relevance,
    score_relevance_batch,
    suggest_selectors,
)
from .dedupe import (
    DedupeGroup,
    DedupeItem,
    DedupeResult,
    exact_groups,
    find_duplicate_groups,
    similarity,
)
from .hooks import ItemEnricher, apply_field_override, build_enricher
from .local_server import LocalModelManager, get_local_server, stop_local_server
from .metrics import LlmMetrics, LlmStats
from .probe import probe_endpoint
from .schemas import (
    BatchScoreItem,
    ChatResult,
    ChatUsage,
    ClassifyRequest,
    ClassifyResult,
    ExtractRequest,
    ExtractResult,
    FieldSpec,
    QueryRewriteRequest,
    QueryRewriteResult,
    ScoreRequest,
    ScoreResult,
)

__all__ = [
    "AsyncLlmClient",
    "BatchScoreItem",
    "ChatResult",
    "ChatUsage",
    "ClassifyRequest",
    "ClassifyResult",
    "DEFAULT_BASE_URL",
    "DEFAULT_FEATURES",
    "DEFAULT_LOCAL_BASE_URL",
    "DEFAULT_LOCAL_MODEL",
    "DEFAULT_MODEL",
    "DedupeGroup",
    "DedupeItem",
    "DedupeResult",
    "ExtractRequest",
    "ExtractResult",
    "FieldSpec",
    "ItemEnricher",
    "LlmBudgetExceeded",
    "LlmCache",
    "LlmClient",
    "LlmConfig",
    "LlmConfigError",
    "LlmError",
    "LlmHttpError",
    "LlmMetrics",
    "LlmParseError",
    "LlmStats",
    "LlmUnavailable",
    "LocalModelManager",
    "QueryRewriteRequest",
    "QueryRewriteResult",
    "ScoreRequest",
    "ScoreResult",
    "apply_field_override",
    "build_enricher",
    "classify_item",
    "classify_items",
    "exact_groups",
    "extract_fields",
    "extract_fields_batch",
    "find_duplicate_groups",
    "get_local_server",
    "item_text",
    "probe_endpoint",
    "read_dotenv",
    "rewrite_query",
    "score_relevance",
    "score_relevance_batch",
    "similarity",
    "stop_local_server",
    "suggest_selectors",
]
