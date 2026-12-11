"""调用统计：token、耗时、失败率、缓存命中、降级次数。

统计只做计数，不记录任何请求/响应正文。需要逐次排查时开 DEBUG 日志；
需要长期观察时把 ``log_usage`` 打开，每次调用追加一行 JSONL（只有数字）。
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from .schemas import ChatUsage


@dataclass
class LlmStats:
    calls: int = 0
    successes: int = 0
    failures: int = 0
    retries: int = 0
    cached: int = 0
    degraded: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency: float = 0.0

    @property
    def failure_rate(self) -> float:
        return (self.failures / self.calls) if self.calls else 0.0

    def as_dict(self) -> Dict[str, Any]:
        return {
            "calls": self.calls,
            "successes": self.successes,
            "failures": self.failures,
            "retries": self.retries,
            "cached": self.cached,
            "degraded": self.degraded,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "latency": round(self.latency, 3),
            "failure_rate": round(self.failure_rate, 4),
        }


class LlmMetrics:
    """线程安全计数器；客户端和爬虫钩子共用同一个实例。"""

    def __init__(self, usage_path: Optional[str | Path] = None, logger: Optional[logging.Logger] = None) -> None:
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._stats = LlmStats()
        self.usage_path = Path(usage_path) if usage_path else None
        self.logger = logger or logging.getLogger("crawler.llm")

    def record_success(self, usage: ChatUsage) -> None:
        with self._lock:
            self._stats.calls += 1
            self._stats.successes += 1
            self._stats.prompt_tokens += usage.prompt_tokens
            self._stats.completion_tokens += usage.completion_tokens
            self._stats.total_tokens += usage.total_tokens
            self._stats.latency += usage.latency
            if usage.cached:
                self._stats.cached += 1
        self._append_usage(usage, ok=True)

    def record_failure(self, usage: Optional[ChatUsage] = None) -> None:
        with self._lock:
            self._stats.calls += 1
            self._stats.failures += 1
            if usage is not None:
                self._stats.latency += usage.latency
                self._stats.prompt_tokens += usage.prompt_tokens
                self._stats.completion_tokens += usage.completion_tokens
                self._stats.total_tokens += usage.total_tokens
        self._append_usage(usage or ChatUsage(), ok=False)

    def record_retry(self) -> None:
        with self._lock:
            self._stats.retries += 1

    def record_degraded(self) -> None:
        """调用方放弃 LLM、回退规则时记一次。"""
        with self._lock:
            self._stats.degraded += 1

    def snapshot(self) -> LlmStats:
        with self._lock:
            current = self._stats
            return LlmStats(
                calls=current.calls,
                successes=current.successes,
                failures=current.failures,
                retries=current.retries,
                cached=current.cached,
                degraded=current.degraded,
                prompt_tokens=current.prompt_tokens,
                completion_tokens=current.completion_tokens,
                total_tokens=current.total_tokens,
                latency=current.latency,
            )

    def summary_line(self) -> str:
        stats = self.snapshot()
        if not stats.calls:
            return ""
        parts = [
            f"调用 {stats.calls}",
            f"成功 {stats.successes}",
            f"失败 {stats.failures}",
            f"缓存 {stats.cached}",
            f"token {stats.total_tokens}",
            f"耗时 {stats.latency:.1f}s",
        ]
        if stats.degraded:
            parts.append(f"降级 {stats.degraded}")
        return "LLM：" + " / ".join(parts)

    def log_summary(self) -> None:
        line = self.summary_line()
        if line:
            self.logger.info(line)

    def reset(self) -> None:
        with self._lock:
            self._stats = LlmStats()

    # ------------------------------------------------------------------

    def _append_usage(self, usage: ChatUsage, *, ok: bool) -> None:
        if self.usage_path is None:
            return
        payload = {
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "ok": ok,
            **usage.to_dict(),
        }
        try:
            self.usage_path.parent.mkdir(parents=True, exist_ok=True)
            with self._write_lock:
                with self.usage_path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
        except OSError:
            # 用量日志写不进去不能影响抓取
            self.logger.debug("LLM 用量日志写入失败", exc_info=True)
