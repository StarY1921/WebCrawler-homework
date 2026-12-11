"""模型连接探活：只读一次 ``/models``，不发送任何提示词。

界面的「测试连接」和设置面板共用这里；不创建 LlmClient，也不写缓存，
所以点一次不会消耗 token，也不会影响指标。
"""

from __future__ import annotations

from typing import List, Tuple

import requests

from .config import LlmConfig

DEFAULT_TIMEOUT = 5.0


def probe_endpoint(
    config: LlmConfig, *, timeout: float = DEFAULT_TIMEOUT
) -> Tuple[bool, str]:
    """检查 OpenAI 兼容接口是否可达；返回 (是否成功, 给界面看的说明)。"""
    if not config.enabled:
        return False, "AI 未启用：先在设置里勾选启用，或配置 .env"
    if config.profile == "cloud" and not config.api_key:
        return False, "未配置 API Key：填云端 Key，或把连接方式切换为本地模型"

    url = f"{config.base_url.rstrip('/')}/models"
    headers = {"Accept": "application/json"}
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"
    try:
        response = requests.get(url, headers=headers, timeout=timeout)
    except requests.RequestException as exc:
        return False, f"连接失败：{exc}"
    if response.status_code >= 400:
        return False, f"连接失败：HTTP {response.status_code}"

    models = _model_names(response)
    if models and config.model not in models:
        shown = "、".join(models[:3])
        return True, f"接口可用，但模型 {config.model} 不在列表里（看到：{shown}）"
    return True, f"连接成功：{config.profile} · {config.model} @ {config.base_url}"


def _model_names(response: requests.Response) -> List[str]:
    """从 ``/models`` 的返回里取模型名；格式不对就当没有，不影响连通性判断。"""
    try:
        data = response.json()
    except ValueError:
        return []
    items = data.get("data") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    names: List[str] = []
    for item in items:
        if isinstance(item, dict) and item.get("id"):
            names.append(str(item["id"]))
    return names
