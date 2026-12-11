"""OpenAI 兼容的 LLM 客户端：同步核心 + 异步门面。

只依赖已有的 ``requests``，不引入 openai / httpx：

* 同步路径用 ``requests.Session``，每个线程一个会话；
* 异步路径用 ``asyncio.to_thread`` + 客户端自身的并发/限流，不阻塞事件循环；
* 重试、指数退避、429 Retry-After、熔断、每日 token 预算都在这一层；
* 结构化输出优先 JSON mode，失败时可用 function calling；
* 解析失败先尝试截取 JSON，再补一次"只输出 JSON"的修复请求，最后抛错让调用方降级。

所有方法都不打印 URL 之外的请求内容；Key 只在 Authorization 头里出现一次。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import random
import threading
import time
from collections import deque
from typing import Any, Dict, List, Mapping, Optional, Sequence

import requests

from .cache import LlmCache
from .config import LlmConfig
from .metrics import LlmMetrics, LlmStats
from .prompts import PROMPT_VERSION
from .schemas import ChatResult, ChatUsage


class LlmError(RuntimeError):
    """LLM 不可用、返回不可用或解析失败；调用方负责回退规则。"""


class LlmUnavailable(LlmError):
    """网络 / 服务 / 熔断导致本轮不可用。"""


class LlmBudgetExceeded(LlmError):
    """达到每日 token 预算；本轮不再调用。"""


class LlmParseError(LlmError):
    """模型返回的内容不是可用 JSON；带 usage 时表示这次请求已经产生 token。"""

    def __init__(self, message: str, usage: Optional[ChatUsage] = None) -> None:
        super().__init__(message)
        self.usage = usage


class LlmHttpError(LlmError):
    """带 HTTP 状态码的错误，方便调用方判断是否值得换一种请求格式。"""

    def __init__(self, message: str, status: int, body: str = "") -> None:
        super().__init__(message)
        self.status = int(status)
        self.body = body


_RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}


class _RateLimiter:
    """简单的 60 秒滑动窗口限流；RPM 很小时也不会忙等。"""

    def __init__(self, rpm: int) -> None:
        self.rpm = max(1, int(rpm or 1))
        self._times: deque[float] = deque()
        self._lock = threading.Lock()

    def acquire(self) -> None:
        while True:
            with self._lock:
                now = time.monotonic()
                while self._times and now - self._times[0] >= 60.0:
                    self._times.popleft()
                if len(self._times) < self.rpm:
                    self._times.append(now)
                    return
                wait = 60.0 - (now - self._times[0]) + 0.05
            time.sleep(max(0.05, wait))


def _endpoint(base_url: str) -> str:
    value = (base_url or "").strip().rstrip("/")
    if value.endswith("/chat/completions"):
        return value
    return value + "/chat/completions"


def _error_message(status: int, body: str) -> str:
    message = ""
    try:
        data = json.loads(body or "")
        if isinstance(data, dict):
            error = data.get("error")
            if isinstance(error, dict):
                message = str(error.get("message", "") or "")
            elif error:
                message = str(error)
    except ValueError:
        message = (body or "").strip()[:160]
    if status == 401:
        return "API Key 无效或未授权"
    if status == 402:
        return "账户余额不足"
    if status == 403:
        return "没有权限调用该模型"
    if status == 404:
        return "接口地址或模型不存在"
    if status == 429:
        return "请求太频繁或额度用尽"
    if status >= 500:
        return f"模型服务暂时不可用（HTTP {status}）"
    detail = f"：{message}" if message else ""
    return f"请求失败（HTTP {status}）{detail}"


def _parse_json_content(content: str) -> Any:
    """先直接解析，再截取第一个 { 或 [ 到最后一个 } 或 ]，兼容代码块。"""
    text = str(content or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    starts = [index for index in (text.find("{"), text.find("[")) if index >= 0]
    if not starts:
        raise LlmParseError("模型没有返回 JSON")
    start = min(starts)
    end = max(text.rfind("}"), text.rfind("]"))
    if end <= start:
        raise LlmParseError("模型返回的 JSON 不完整")
    try:
        return json.loads(text[start:end + 1])
    except ValueError as exc:
        raise LlmParseError("模型返回的 JSON 无法解析") from exc


def _content_from_message(message: Mapping[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, dict):
                parts.append(str(item.get("text", "") or ""))
            else:
                parts.append(str(item))
        return "".join(parts)
    tool_calls = message.get("tool_calls")
    if isinstance(tool_calls, list) and tool_calls:
        function = tool_calls[0].get("function") if isinstance(tool_calls[0], dict) else None
        if isinstance(function, dict):
            return str(function.get("arguments", "") or "")
    return ""


class LlmClient:
    """一个进程内共享的客户端；线程安全，可并发调用。"""

    def __init__(
        self,
        config: LlmConfig,
        *,
        metrics: Optional[LlmMetrics] = None,
        cache: Optional[LlmCache] = None,
        logger: Optional[logging.Logger] = None,
        session_factory: Optional[Any] = None,
    ) -> None:
        self.config = config
        self.logger = logger or logging.getLogger("crawler.llm")
        self.metrics = metrics or LlmMetrics(
            usage_path=config.usage_path if config.log_usage else None,
            logger=self.logger,
        )
        if cache is not None:
            self.cache = cache
        elif config.cache == "off":
            self.cache = None
        elif config.cache == "memory" or not config.cache_path:
            self.cache = LlmCache(None, ttl=config.cache_ttl)
        else:
            self.cache = LlmCache(config.cache_path, ttl=config.cache_ttl)

        self._session_factory = session_factory or requests.Session
        self._sessions: List[Any] = []
        self._sessions_lock = threading.Lock()
        self._local = threading.local()
        self._limiter = _RateLimiter(config.rpm)
        self._semaphore = threading.BoundedSemaphore(max(1, config.concurrency))
        self._state_lock = threading.Lock()
        self._consecutive_failures = 0
        self._open_until = 0.0
        self._closed = False
        self._usage_day = time.strftime("%Y-%m-%d")
        self._memory_tokens = 0

    # ------------------------------------------------------------------
    # 公开接口
    # ------------------------------------------------------------------

    @property
    def available(self) -> bool:
        return bool(self.config.enabled) and not self._closed and not self._circuit_open()

    @property
    def stats(self) -> LlmStats:
        return self.metrics.snapshot()

    def chat(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        response_format: Optional[Mapping[str, Any]] = None,
        tools: Optional[Sequence[Mapping[str, Any]]] = None,
        tool_choice: Optional[Any] = None,
        use_cache: bool = True,
    ) -> ChatResult:
        """一次对话调用；HTTP 层重试完仍失败时抛 LlmHttpError 或 LlmUnavailable。"""
        self._ensure_ready()

        payload: Dict[str, Any] = {
            "model": (model or self.config.model).strip(),
            "messages": [dict(item) for item in messages],
            "temperature": self.config.temperature if temperature is None else float(temperature),
            "max_tokens": int(max_tokens or self.config.max_tokens),
        }
        if response_format is not None:
            payload["response_format"] = dict(response_format)
        if tools:
            payload["tools"] = list(tools)
            if tool_choice is not None:
                payload["tool_choice"] = tool_choice

        cache_key = self._cache_key(payload)
        if use_cache and self.cache is not None:
            cached = self.cache.get(cache_key)
            if cached is not None:
                result = ChatResult.from_cache(cached)
                if result is not None:
                    self.metrics.record_success(result.usage)
                    self.logger.debug("LLM 缓存命中：%s", payload["model"])
                    return result

        # 缓存命中不花钱，预算用尽也允许返回；只有真正要发请求时才检查预算。
        self._check_budget()
        started = time.monotonic()
        attempts = 0
        last_error: Optional[Exception] = None
        for attempt in range(self.config.max_retries + 1):
            attempts += 1
            # 先排队等限流，再占用并发槽；重试退避在槽外进行，
            # 避免一个慢请求把其他线程的并发槽一起占住。
            self._limiter.acquire()
            try:
                with self._semaphore:
                    response = self._post(payload)
            except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
                last_error = exc
                if attempt < self.config.max_retries:
                    self.metrics.record_retry()
                    self._sleep_backoff(attempt)
                    continue
                break
            except requests.exceptions.RequestException as exc:
                last_error = exc
                break

            status = int(response.status_code)
            if status == 200:
                try:
                    result = self._parse_response(response, payload["model"])
                except LlmParseError as exc:
                    self._note_failure()
                    self.metrics.record_failure(
                        exc.usage
                        or ChatUsage(latency=time.monotonic() - started, attempts=attempts)
                    )
                    if exc.usage is not None:
                        self._add_tokens(exc.usage.total_tokens)
                    raise
                result.usage.attempts = attempts
                result.usage.latency = time.monotonic() - started
                self.metrics.record_success(result.usage)
                self._add_tokens(result.usage.total_tokens)
                self._reset_failures()
                if use_cache and self.cache is not None:
                    self.cache.set(cache_key, result.to_cache())
                self.logger.debug(
                    "LLM 调用成功：%s，%d tokens，%.2fs",
                    payload["model"],
                    result.usage.total_tokens,
                    result.usage.latency,
                )
                return result

            body = response.text
            if status in _RETRYABLE_STATUS and attempt < self.config.max_retries:
                self.metrics.record_retry()
                self._sleep_backoff(attempt, response.headers.get("Retry-After"))
                last_error = LlmHttpError(_error_message(status, body), status, body)
                continue

            error = LlmHttpError(_error_message(status, body), status, body)
            # 400 多为请求格式 / 模型能力问题，不值得熔断；401/402/403 反复
            # 重试也不会成功，交给熔断器快速失败。
            if status != 400:
                self._note_failure()
            self.metrics.record_failure(
                ChatUsage(latency=time.monotonic() - started, attempts=attempts)
            )
            raise error

        usage = ChatUsage(latency=time.monotonic() - started, attempts=attempts)
        self._note_failure()
        self.metrics.record_failure(usage)
        detail = f"：{last_error}" if last_error else ""
        raise LlmUnavailable(f"LLM 调用失败{detail}")

    def structured(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        schema_name: str,
        schema: Mapping[str, Any],
        mode: Optional[str] = None,
        **kwargs: Any,
    ) -> Any:
        """要求模型返回符合 schema 的 JSON；解析失败补一次修复请求。"""
        selected = str(mode or self.config.structured_mode or "json").strip().lower()
        request_messages = list(messages)
        extra: Dict[str, Any] = {}
        if selected == "tool":
            extra["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": schema_name,
                        "description": f"返回 {schema_name} 的结构化结果",
                        "parameters": dict(schema),
                    },
                }
            ]
            extra["tool_choice"] = {
                "type": "function",
                "function": {"name": schema_name},
            }
        else:
            extra["response_format"] = {"type": "json_object"}
            schema_message = {
                "role": "system",
                "content": "输出必须是一个 JSON 对象，符合以下 JSON Schema：\n"
                + json.dumps(schema, ensure_ascii=False),
            }
            # system 指令放在最前面（紧跟原有 system），保持 user 消息在最后，
            # 兼容那些对消息顺序敏感的本地 OpenAI 实现。
            if request_messages and request_messages[0].get("role") == "system":
                request_messages.insert(1, schema_message)
            else:
                request_messages.insert(0, schema_message)

        try:
            result = self.chat(request_messages, **extra, **kwargs)
        except LlmHttpError as exc:
            if selected != "tool" and exc.status == 400:
                # 部分本地 OpenAI 兼容实现不认识 response_format，退化成纯提示
                self.logger.debug("模型不支持 response_format，改用纯提示 JSON")
                extra.pop("response_format", None)
                result = self.chat(request_messages, **extra, **kwargs)
            else:
                raise
        try:
            return _parse_json_content(result.content)
        except LlmParseError:
            repaired = self._repair_json(request_messages, extra, result.content, kwargs)
            return _parse_json_content(repaired.content)

    def chat_json(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        schema_name: str = "result",
        schema: Optional[Mapping[str, Any]] = None,
        **kwargs: Any,
    ) -> Any:
        return self.structured(
            messages,
            schema_name=schema_name,
            schema=schema or {"type": "object"},
            mode="json",
            **kwargs,
        )

    def close(self) -> None:
        self._closed = True
        with self._sessions_lock:
            for session in self._sessions:
                try:
                    session.close()
                except Exception:  # noqa: BLE001 - 关闭会话失败不影响结果
                    pass
            self._sessions.clear()
        if self.cache is not None:
            self.cache.close()
        self.metrics.log_summary()

    def __enter__(self) -> "LlmClient":
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self.close()

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------

    def _ensure_ready(self) -> None:
        if self._closed:
            raise LlmUnavailable("LLM 客户端已关闭")
        if not self.config.enabled:
            raise LlmUnavailable("LLM 未启用")
        if self._circuit_open():
            raise LlmUnavailable("LLM 连续失败，已暂时熔断")

    def _session(self) -> Any:
        session = getattr(self._local, "session", None)
        if session is None:
            session = self._session_factory()
            self._local.session = session
            with self._sessions_lock:
                self._sessions.append(session)
        return session

    def _post(self, payload: Mapping[str, Any]) -> Any:
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        return self._session().post(
            _endpoint(self.config.base_url),
            headers=headers,
            json=payload,
            timeout=self.config.timeout,
        )

    def _parse_response(self, response: Any, model: str) -> ChatResult:
        try:
            data = response.json()
        except ValueError as exc:
            raise LlmParseError("模型返回的不是 JSON 响应") from exc
        usage_raw = (
            data.get("usage")
            if isinstance(data, dict) and isinstance(data.get("usage"), dict)
            else {}
        )
        usage = ChatUsage(
            prompt_tokens=_int(usage_raw.get("prompt_tokens")),
            completion_tokens=_int(usage_raw.get("completion_tokens")),
            total_tokens=_int(usage_raw.get("total_tokens")),
        )
        if not usage.total_tokens:
            usage.total_tokens = usage.prompt_tokens + usage.completion_tokens
        choices = data.get("choices") if isinstance(data, dict) else None
        if not choices:
            raise LlmParseError("模型返回缺少 choices", usage=usage)
        choice = choices[0] if isinstance(choices[0], dict) else {}
        message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
        content = _content_from_message(message).strip()
        if not content:
            raise LlmParseError("模型返回空内容", usage=usage)
        return ChatResult(
            content=content,
            usage=usage,
            model=str(data.get("model", "") or model),
            finish_reason=str(choice.get("finish_reason", "") or ""),
        )

    def _repair_json(
        self,
        messages: Sequence[Mapping[str, Any]],
        extra: Mapping[str, Any],
        bad_content: str,
        kwargs: Mapping[str, Any],
    ) -> ChatResult:
        self.logger.debug("LLM 返回内容不是合法 JSON，尝试修复一次")
        repair_messages = list(messages) + [
            {"role": "assistant", "content": bad_content[:4000]},
            {
                "role": "user",
                "content": "上面的输出不是合法 JSON。请只输出一个合法 JSON 对象，不要解释、不要 Markdown。",
            },
        ]
        return self.chat(repair_messages, **dict(extra), **dict(kwargs))

    def _cache_key(self, payload: Mapping[str, Any]) -> str:
        material = {
            "version": self.config.prompt_version or PROMPT_VERSION,
            "payload": payload,
        }
        raw = json.dumps(material, ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _sleep_backoff(self, attempt: int, retry_after: Optional[str] = None) -> None:
        delay = min(
            self.config.backoff_max,
            self.config.backoff_base * (2 ** max(0, attempt)),
        )
        if retry_after:
            try:
                delay = max(delay, float(retry_after))
            except (TypeError, ValueError):
                pass
        delay *= random.uniform(0.8, 1.2)
        delay = min(delay, self.config.backoff_max)
        self.logger.debug("LLM 重试等待 %.1fs", delay)
        time.sleep(delay)

    def _circuit_open(self) -> bool:
        with self._state_lock:
            return time.monotonic() < self._open_until

    def _note_failure(self) -> None:
        with self._state_lock:
            self._consecutive_failures += 1
            if self._consecutive_failures >= self.config.circuit_threshold:
                self._open_until = time.monotonic() + self.config.circuit_cooldown
                self._consecutive_failures = 0
                self.logger.warning(
                    "LLM 连续失败 %d 次，暂停调用 %.0f 秒",
                    self.config.circuit_threshold,
                    self.config.circuit_cooldown,
                )

    def _reset_failures(self) -> None:
        with self._state_lock:
            self._consecutive_failures = 0

    def _today(self) -> str:
        return time.strftime("%Y-%m-%d")

    def _check_budget(self) -> None:
        if self.config.daily_token_budget <= 0:
            return
        today = self._today()
        used = self._budget_used(today)
        if used >= self.config.daily_token_budget:
            raise LlmBudgetExceeded(
                f"今日 LLM token 预算已用完（{used}/{self.config.daily_token_budget}）"
            )

    def _budget_used(self, today: str) -> int:
        if self.cache is not None and self.cache.persistent:
            return self.cache.daily_tokens(today)
        with self._state_lock:
            if today != self._usage_day:
                self._usage_day = today
                self._memory_tokens = 0
            return self._memory_tokens

    def _add_tokens(self, tokens: int) -> None:
        if tokens <= 0:
            return
        today = self._today()
        with self._state_lock:
            if today != self._usage_day:
                self._usage_day = today
                self._memory_tokens = 0
            self._memory_tokens += int(tokens)
        if self.cache is not None and self.cache.persistent:
            self.cache.add_tokens(today, int(tokens))


class AsyncLlmClient:
    """异步门面：把同步调用放到线程里，避免阻塞事件循环。

    没有引入 httpx / aiohttp：爬虫本身是线程模型，LLM 的瓶颈在服务端延迟，
    线程池足够；接口保留成 async，后续要换真异步实现不影响调用方。
    """

    def __init__(self, client: LlmClient) -> None:
        self.client = client

    @property
    def available(self) -> bool:
        return self.client.available

    async def chat(self, messages: Sequence[Mapping[str, Any]], **kwargs: Any) -> ChatResult:
        return await asyncio.to_thread(self.client.chat, messages, **kwargs)

    async def structured(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        schema_name: str,
        schema: Mapping[str, Any],
        mode: Optional[str] = None,
        **kwargs: Any,
    ) -> Any:
        return await asyncio.to_thread(
            self.client.structured,
            messages,
            schema_name=schema_name,
            schema=schema,
            mode=mode,
            **kwargs,
        )

    async def chat_json(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        schema_name: str = "result",
        schema: Optional[Mapping[str, Any]] = None,
        **kwargs: Any,
    ) -> Any:
        return await self.structured(
            messages,
            schema_name=schema_name,
            schema=schema or {"type": "object"},
            mode="json",
            **kwargs,
        )

    async def gather(
        self,
        calls: Sequence[Sequence[Mapping[str, Any]]],
        *,
        schema_name: str,
        schema: Mapping[str, Any],
        mode: Optional[str] = None,
    ) -> List[Any]:
        """并发跑多组 messages；结果顺序与输入一致。"""
        tasks = [
            self.structured(
                messages, schema_name=schema_name, schema=schema, mode=mode
            )
            for messages in calls
        ]
        return list(await asyncio.gather(*tasks))

    def close(self) -> None:
        self.client.close()


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
