"""LLM 连接配置：.env / 环境变量 / settings.json 三层合并。

优先级（高 → 低）：

1. 命令行显式覆盖（``overrides``）
2. 进程环境变量（含 shell 里 export 的值）
3. 项目根目录的 ``.env``
4. ``settings.json`` 里的 ``llm_*``（GUI 旧配置，保持兼容）
5. 内置默认值

切本地模型只改 ``LLM_PROFILE=local``，或把 ``LLM_BASE_URL`` 指向
Ollama / llama.cpp 的 OpenAI 兼容地址；代码里不硬编码端口和模型名。
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping, Optional, Tuple

from ..paths import app_base_dir

DEFAULT_BASE_URL = "https://api.deepseek.com/v1"
DEFAULT_MODEL = "deepseek-chat"
DEFAULT_LOCAL_BASE_URL = "http://127.0.0.1:11434/v1"
DEFAULT_LOCAL_MODEL = "qwen2.5:7b-instruct"
DEFAULT_LOCAL_KEY = "ollama"

DEFAULT_FEATURES: Tuple[str, ...] = ("extract", "classify", "score", "query")
VALID_PROFILES = ("cloud", "local")
VALID_CACHE_MODES = ("sqlite", "memory", "off")
VALID_STRUCTURED_MODES = ("json", "tool")

_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class LlmConfigError(ValueError):
    """配置值不合法；调用方应打印可读提示并退出，而不是带着坏配置运行。"""


def read_dotenv(path: str | Path) -> Dict[str, str]:
    """读取一个极简 ``.env``：KEY=VALUE、# 注释、可选 export 前缀。

    不引入 python-dotenv：规则少，出错时反而更容易解释。
    不覆盖已经存在的进程环境变量——shell 里临时改的值优先。
    """
    file_path = Path(path)
    if not file_path.is_file():
        return {}
    values: Dict[str, str] = {}
    try:
        lines = file_path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return {}
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        name, sep, value = line.partition("=")
        name = name.strip()
        if not sep or not _KEY_RE.match(name):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        else:
            # 行尾注释：只在空格 + # 之后截断，避免把 URL 里的 # 当成注释
            value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
        values[name] = value
    return values


def _dotenv_path(base_dir: Path, explicit: Optional[str | Path]) -> Optional[Path]:
    if explicit:
        return Path(explicit)
    candidates = [
        Path(base_dir) / ".env",
        Path.cwd() / ".env",
        app_base_dir() / ".env",
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off", ""):
        return False
    return default


def _as_int(value: Any, default: int, *, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    if minimum is not None:
        number = max(minimum, number)
    if maximum is not None:
        number = min(maximum, number)
    return number


def _as_float(value: Any, default: float, *, minimum: Optional[float] = None) -> float:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return default
    if number != number:  # NaN
        return default
    if minimum is not None:
        number = max(minimum, number)
    return number


def _setting(settings: Any, name: str, default: Any = None) -> Any:
    """settings 既可能是 dict，也可能是 GUI 的 Settings dataclass。"""
    if settings is None:
        return default
    if isinstance(settings, Mapping):
        return settings.get(name, default)
    return getattr(settings, name, default)


def _first(*values: Any) -> Any:
    for value in values:
        if value is not None and str(value).strip() != "":
            return value
    return None


def _parse_features(value: Any) -> Tuple[str, ...]:
    if isinstance(value, (list, tuple, set)):
        items = [str(item).strip().lower() for item in value]
    else:
        items = [part.strip().lower() for part in str(value or "").split(",")]
    result: list[str] = []
    for item in items:
        if item and item not in result:
            result.append(item)
    return tuple(result) or DEFAULT_FEATURES


def _parse_server_args(value: Any) -> Tuple[str, ...]:
    """服务参数优先用 JSON 数组，避免 Windows 路径 / 引号被拆错。

    示例：``["-m","D:\\\\models\\\\x.gguf","--port","8080"]``
    没写 JSON 时退回按空白拆分，去掉成对引号，方便手写短命令。
    """
    if isinstance(value, (list, tuple)):
        return tuple(str(item) for item in value)
    text = str(value or "").strip()
    if not text:
        return ()
    if text.startswith("["):
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if isinstance(data, list):
            return tuple(str(item) for item in data)
    tokens = re.findall(r'"[^"]*"|\'[^\']*\'|\S+', text)
    result: list[str] = []
    for token in tokens:
        if len(token) >= 2 and token[0] == token[-1] and token[0] in ("'", '"'):
            token = token[1:-1]
        result.append(token)
    return tuple(result)


def _resolve_path(value: str, base_dir: Path) -> str:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = Path(base_dir) / path
    return str(path)


@dataclass(frozen=True)
class LlmConfig:
    """一次运行使用的 LLM 配置；不可变，避免运行中被意外改写。"""

    enabled: bool = False
    profile: str = "cloud"
    base_url: str = DEFAULT_BASE_URL
    api_key: str = ""
    model: str = DEFAULT_MODEL
    local_base_url: str = DEFAULT_LOCAL_BASE_URL
    local_model: str = DEFAULT_LOCAL_MODEL
    local_api_key: str = DEFAULT_LOCAL_KEY
    timeout: float = 30.0
    max_retries: int = 2
    backoff_base: float = 1.0
    backoff_max: float = 20.0
    concurrency: int = 4
    rpm: int = 60
    daily_token_budget: int = 200_000
    circuit_threshold: int = 5
    circuit_cooldown: float = 60.0
    cache: str = "sqlite"
    cache_ttl: int = 86_400
    cache_path: str = ""
    usage_path: str = ""
    allow_content: bool = False
    features: Tuple[str, ...] = DEFAULT_FEATURES
    max_input_chars: int = 6000
    batch_size: int = 12
    max_batch_chars: int = 12_000
    temperature: float = 0.0
    max_tokens: int = 1200
    structured_mode: str = "json"
    log_usage: bool = True
    prompt_version: str = ""
    # 本地模型进程管理：autostart 只对回环地址生效，且只停自己拉起的进程
    autostart: bool = False
    autostop: bool = True
    server_cmd: str = ""
    server_args: Tuple[str, ...] = ()
    server_cwd: str = ""
    server_start_timeout: float = 120.0
    server_stop_timeout: float = 10.0

    def feature_enabled(self, name: str) -> bool:
        return str(name).strip().lower() in self.features

    def with_profile(self, profile: str) -> "LlmConfig":
        """切换 cloud / local；base_url / model / key 跟着预设走。"""
        name = str(profile or "").strip().lower()
        if name not in VALID_PROFILES:
            raise LlmConfigError(f"LLM profile 只能是 {' / '.join(VALID_PROFILES)}，当前是 {profile!r}")
        if name == self.profile:
            return self
        if name == "local":
            return replace(
                self,
                profile=name,
                base_url=self.local_base_url,
                model=self.local_model,
                api_key=self.local_api_key,
            )
        return replace(
            self,
            profile=name,
            base_url=DEFAULT_BASE_URL,
            model=DEFAULT_MODEL,
            api_key="",
        )

    def describe(self) -> str:
        """日志用：只显示地址 / 模型，不显示 Key。"""
        return f"{self.profile} · {self.model} @ {self.base_url}"

    @classmethod
    def from_env(
        cls,
        *,
        settings: Any = None,
        overrides: Optional[Mapping[str, Any]] = None,
        base_dir: Optional[str | Path] = None,
        environ: Optional[Mapping[str, str]] = None,
        dotenv_path: Optional[str | Path] = None,
    ) -> "LlmConfig":
        """合并配置；任何非法值都回退默认，不让爬虫因为 .env 写错而启动失败。"""
        base = Path(base_dir) if base_dir else app_base_dir()
        env = dict(os.environ if environ is None else environ)
        dotenv = read_dotenv(_dotenv_path(base, dotenv_path) or Path("__missing__.env"))
        override = dict(overrides or {})

        def pick(name: str, fallback: Any = None) -> Any:
            if name in override:
                return override[name]
            if name in env and str(env[name]).strip() != "":
                return env[name]
            if name in dotenv and str(dotenv[name]).strip() != "":
                return dotenv[name]
            return fallback

        profile = str(pick("LLM_PROFILE", "cloud") or "cloud").strip().lower()
        if profile not in VALID_PROFILES:
            profile = "cloud"

        # profile 只提供默认值；显式写了 LLM_BASE_URL / LLM_MODEL 时以显式值为准。
        local_base = str(pick("LLM_LOCAL_BASE_URL", DEFAULT_LOCAL_BASE_URL)).strip()
        local_model = str(pick("LLM_LOCAL_MODEL", DEFAULT_LOCAL_MODEL)).strip()
        local_key = str(pick("LLM_LOCAL_API_KEY", DEFAULT_LOCAL_KEY)).strip()
        default_base = local_base if profile == "local" else DEFAULT_BASE_URL
        default_model = local_model if profile == "local" else DEFAULT_MODEL
        default_key = local_key if profile == "local" else ""

        enabled_raw = pick("LLM_ENABLED", _setting(settings, "llm_enabled", False))
        allow_raw = pick("LLM_ALLOW_CONTENT", _setting(settings, "llm_allow_content", False))

        cache_mode = str(pick("LLM_CACHE", "sqlite") or "sqlite").strip().lower()
        if cache_mode not in VALID_CACHE_MODES:
            cache_mode = "sqlite"

        structured_mode = str(pick("LLM_STRUCTURED_MODE", "json") or "json").strip().lower()
        if structured_mode not in VALID_STRUCTURED_MODES:
            structured_mode = "json"

        server_cmd = str(pick("LLM_SERVER_CMD", "") or "").strip()
        server_args = _parse_server_args(pick("LLM_SERVER_ARGS", ""))
        server_cwd_raw = str(pick("LLM_SERVER_CWD", "") or "").strip()
        server_cwd = _resolve_path(server_cwd_raw, base) if server_cwd_raw else ""
        autostart = _as_bool(pick("LLM_AUTOSTART", False), False)
        autostop = _as_bool(pick("LLM_AUTOSTOP", True), True)

        cache_default = str(base / "data" / "llm-cache.sqlite")
        usage_default = str(base / "data" / "llm-usage.jsonl")

        return cls(
            enabled=_as_bool(enabled_raw, False),
            profile=profile,
            base_url=str(
                _first(
                    override.get("LLM_BASE_URL"),
                    env.get("LLM_BASE_URL"),
                    dotenv.get("LLM_BASE_URL"),
                    _setting(settings, "llm_base_url", ""),
                    default_base,
                )
            ).strip(),
            api_key=str(
                _first(
                    override.get("LLM_API_KEY"),
                    env.get("LLM_API_KEY"),
                    dotenv.get("LLM_API_KEY"),
                    _setting(settings, "llm_api_key", ""),
                    default_key,
                )
                or ""
            ).strip(),
            model=str(
                _first(
                    override.get("LLM_MODEL"),
                    env.get("LLM_MODEL"),
                    dotenv.get("LLM_MODEL"),
                    _setting(settings, "llm_model", ""),
                    default_model,
                )
            ).strip(),
            local_base_url=local_base,
            local_model=local_model,
            local_api_key=local_key,
            timeout=_as_float(pick("LLM_TIMEOUT", 30.0), 30.0, minimum=1.0),
            max_retries=_as_int(pick("LLM_MAX_RETRIES", 2), 2, minimum=0, maximum=10),
            backoff_base=_as_float(pick("LLM_BACKOFF_BASE", 1.0), 1.0, minimum=0.1),
            backoff_max=_as_float(pick("LLM_BACKOFF_MAX", 20.0), 20.0, minimum=0.5),
            concurrency=_as_int(pick("LLM_CONCURRENCY", 4), 4, minimum=1, maximum=32),
            rpm=_as_int(pick("LLM_RPM", 60), 60, minimum=1, maximum=6000),
            daily_token_budget=_as_int(
                pick("LLM_DAILY_TOKEN_BUDGET", 200_000), 200_000, minimum=0
            ),
            circuit_threshold=_as_int(pick("LLM_CIRCUIT_THRESHOLD", 5), 5, minimum=1),
            circuit_cooldown=_as_float(
                pick("LLM_CIRCUIT_COOLDOWN", 60.0), 60.0, minimum=1.0
            ),
            cache=cache_mode,
            cache_ttl=_as_int(pick("LLM_CACHE_TTL", 86_400), 86_400, minimum=0),
            cache_path=_resolve_path(
                str(pick("LLM_CACHE_PATH", cache_default) or cache_default), base
            ),
            usage_path=_resolve_path(
                str(pick("LLM_USAGE_PATH", usage_default) or usage_default), base
            ),
            allow_content=_as_bool(allow_raw, False),
            features=_parse_features(pick("LLM_FEATURES", DEFAULT_FEATURES)),
            max_input_chars=_as_int(
                pick("LLM_MAX_INPUT_CHARS", 6000), 6000, minimum=200, maximum=100_000
            ),
            batch_size=_as_int(pick("LLM_BATCH_SIZE", 12), 12, minimum=1, maximum=50),
            max_batch_chars=_as_int(
                pick("LLM_MAX_BATCH_CHARS", 12_000), 12_000, minimum=500, maximum=200_000
            ),
            temperature=_as_float(pick("LLM_TEMPERATURE", 0.0), 0.0, minimum=0.0),
            max_tokens=_as_int(pick("LLM_MAX_TOKENS", 1200), 1200, minimum=1),
            structured_mode=structured_mode,
            log_usage=_as_bool(pick("LLM_LOG_USAGE", True), True),
            prompt_version=str(pick("LLM_PROMPT_VERSION", "") or "").strip(),
            autostart=autostart,
            autostop=autostop,
            server_cmd=server_cmd,
            server_args=server_args,
            server_cwd=server_cwd,
            server_start_timeout=_as_float(
                pick("LLM_SERVER_START_TIMEOUT", 120.0), 120.0, minimum=1.0
            ),
            server_stop_timeout=_as_float(
                pick("LLM_SERVER_STOP_TIMEOUT", 10.0), 10.0, minimum=1.0
            ),
        )


def parse_features(values: Iterable[str]) -> Tuple[str, ...]:
    """给 CLI / 测试复用：把多个 --llm-feature 归一成元组。"""
    return _parse_features(list(values))
