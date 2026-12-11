"""界面侧的 AI 配置与客户端小工具。

三件事：

* 把「设置面板 + .env」合并成一份 ``LlmConfig``，界面里看到的连接方式
  与实际调用保持一致；
* 按界面设置创建客户端、按需拉起本地模型；
* 给「测试连接」提供一个只读探活入口。

真正的业务逻辑（抽取、去重、规则建议）仍在内核模块里，界面不拼提示词、
不解析模型输出。
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..llm_client import (
    DEFAULT_BASE_URL,
    DEFAULT_LOCAL_BASE_URL,
    DEFAULT_LOCAL_MODEL,
    DEFAULT_MODEL,
    LlmClient,
    LlmConfig,
    QueryRewriteRequest,
    get_local_server,
    probe_endpoint,
    rewrite_query,
)
from ..paths import app_base_dir

# 连接方式：空值表示跟随 .env / 环境变量；cloud / local 表示界面显式指定
PROFILE_AUTO = ""
PROFILE_CLOUD = "cloud"
PROFILE_LOCAL = "local"


def dotenv_path(base_dir: Optional[Path] = None) -> Optional[Path]:
    """找到当前生效的 .env；找不到返回 None（用于界面上显示配置来源）。"""
    candidates = []
    if base_dir is not None:
        candidates.append(Path(base_dir) / ".env")
    candidates.append(Path.cwd() / ".env")
    candidates.append(app_base_dir() / ".env")
    for path in candidates:
        if path.is_file():
            return path
    return None


def config_from_settings(
    settings: Any = None,
    *,
    base_dir: Optional[Path] = None,
    enable: bool = False,
    profile: Optional[str] = None,
    dotenv_path: Optional[Path] = None,
) -> LlmConfig:
    """按界面设置生成配置；只有显式选过连接方式时才覆盖 .env。

    ``profile`` 为空（或 auto）时行为与以前一致：.env / 环境变量优先，
    settings.json 只做兜底。显式选 cloud / local 时，连接地址、模型、
    启用与正文授权都以界面为准，避免"改了设置却不生效"。
    """
    overrides: Dict[str, str] = {}
    chosen = str(profile if profile is not None else getattr(settings, "llm_profile", "") or "")
    chosen = chosen.strip().lower()
    if chosen in (PROFILE_CLOUD, PROFILE_LOCAL):
        overrides["LLM_PROFILE"] = chosen
        overrides["LLM_ENABLED"] = "1" if getattr(settings, "llm_enabled", False) else "0"
        overrides["LLM_ALLOW_CONTENT"] = (
            "1" if getattr(settings, "llm_allow_content", False) else "0"
        )
        if chosen == PROFILE_LOCAL:
            base = str(getattr(settings, "llm_local_base_url", "") or "").strip()
            model = str(getattr(settings, "llm_local_model", "") or "").strip()
            # 必须同时覆盖 LLM_BASE_URL / LLM_MODEL：.env 里一旦写了这两个键，
            # 它们会盖过 profile 的本地预设。
            overrides["LLM_BASE_URL"] = base or DEFAULT_LOCAL_BASE_URL
            overrides["LLM_MODEL"] = model or DEFAULT_LOCAL_MODEL
        else:
            base = str(getattr(settings, "llm_base_url", "") or "").strip()
            model = str(getattr(settings, "llm_model", "") or "").strip()
            key = str(getattr(settings, "llm_api_key", "") or "").strip()
            overrides["LLM_BASE_URL"] = base or DEFAULT_BASE_URL
            overrides["LLM_MODEL"] = model or DEFAULT_MODEL
            if key:
                overrides["LLM_API_KEY"] = key
    if enable:
        overrides["LLM_ENABLED"] = "1"
    return LlmConfig.from_env(
        overrides=overrides,
        settings=settings,
        base_dir=base_dir,
        dotenv_path=dotenv_path,
    )


def settings_for_llm(settings: Any, **changes: Any) -> Any:
    """复制一份设置并替换 AI 字段，供「测试连接」在不保存时试跑。"""
    if settings is None:
        return None
    return replace(settings, **changes)


def ai_status(
    settings: Any = None, *, base_dir: Optional[Path] = None
) -> Dict[str, Any]:
    """当前生效的 AI 配置摘要，供 AI 窗口与设置面板显示。"""
    try:
        config = config_from_settings(settings, base_dir=base_dir)
    except Exception as exc:  # noqa: BLE001 - 配置坏了也要能显示原因
        return {
            "enabled": False,
            "profile": "-",
            "model": "-",
            "base_url": "-",
            "allow_content": False,
            "source": f"配置有误：{exc}",
        }
    env_path = dotenv_path(base_dir)
    if str(getattr(settings, "llm_profile", "") or "").strip() in (
        PROFILE_CLOUD,
        PROFILE_LOCAL,
    ):
        source = "设置面板"
    elif env_path is not None:
        source = str(env_path)
    elif getattr(settings, "llm_enabled", False):
        source = "settings.json"
    else:
        source = "默认值（未启用）"
    return {
        "enabled": bool(config.enabled),
        "profile": config.profile,
        "model": config.model,
        "base_url": config.base_url,
        "allow_content": bool(config.allow_content),
        "source": source,
    }


def create_client(
    settings: Any = None,
    *,
    base_dir: Optional[Path] = None,
    profile: Optional[str] = None,
) -> LlmClient:
    """创建一个启用的客户端；配置不完整时抛 RuntimeError，由对话框提示。"""
    config = config_from_settings(
        settings, base_dir=base_dir, enable=True, profile=profile
    )
    if config.profile == "cloud" and not config.api_key:
        raise RuntimeError("未配置 API Key：请在设置里填写云端 Key，或切到本地模型。")
    if config.autostart:
        get_local_server(config).ensure_started()
    return LlmClient(config)


def probe_llm(settings: Any = None, *, base_dir: Optional[Path] = None) -> tuple:
    """界面「测试连接」：必要时拉起本地模型，再只读探活一次。"""
    try:
        config = config_from_settings(settings, base_dir=base_dir, enable=True)
    except Exception as exc:  # noqa: BLE001 - 探活失败要给可读提示
        return False, f"配置不完整：{exc}"
    if config.profile == "cloud" and not config.api_key:
        return False, "未配置 API Key：请填写云端 Key，或把连接方式切换为本地模型"
    if config.autostart and config.profile == "local":
        try:
            get_local_server(config).ensure_started()
        except Exception as exc:  # noqa: BLE001 - 本地服务起不来就提示
            return False, f"本地模型启动失败：{exc}"
    return probe_endpoint(config)


def expand_queries(
    client: LlmClient,
    site: Any,
    keyword: str,
    max_queries: int = 3,
) -> List[str]:
    """把关键词扩展成多个查询；原词始终第一，失败由调用方回退。"""
    base = str(keyword or "").strip()
    limit = max(1, int(max_queries or 1))
    if not base or limit == 1:
        return [base]
    result = rewrite_query(
        client,
        QueryRewriteRequest(
            query=base,
            context=f"{getattr(site, 'name', '')}（{getattr(site, 'key', '')}）",
            max_queries=limit,
        ),
    )
    if result is None:
        return [base]
    ordered = [base]
    seen = {base.lower()}
    for item in result.queries:
        text = " ".join(str(item or "").split())
        if not text or len(text) > 60:
            continue
        lowered = text.lower()
        if lowered in seen:
            continue
        seen.add(lowered)
        ordered.append(text)
        if len(ordered) >= limit:
            break
    return ordered
