"""DeepSeek 兜底解析：本地规则认不出时，把一句话拆成站点 + 关键词。

边界刻意画得很窄：
* 只发送用户输入的那句话和站点名称 / 别名，不上传网页、评论或抓取结果；
* 只接受 JSON 形式的 ``site_key`` / ``keyword``，站点必须真实存在；
* 超时、网络错误、额度不足、返回格式不对都抛 LlmError，由界面退回本地规则；
* 发送前对手机号、邮箱、身份证号做正则脱敏，并截断过长输入。
"""

from __future__ import annotations

import json
import logging
import re
from typing import Dict

import requests

from .smart_search import SmartQuery

logger = logging.getLogger("crawler")

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-v4-flash"
MAX_INPUT_CHARS = 500
MAX_KEYWORD_CHARS = 80

_PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_ID_RE = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")

_SYSTEM_PROMPT = """你是网页采集工具的意图解析器。根据用户的一句话，从候选站点中选出最合适的一个，并提取搜索关键词。

只输出 JSON，不要解释、不要 Markdown：
{"site_key": "候选站点 key，或空字符串", "keyword": "搜索关键词，或空字符串"}

规则：
1. site_key 必须是候选列表里的 key，不能编造；没有合适的就留空。
2. 只有「需要关键词=是」的站点才填 keyword；其他站点 keyword 留空。
3. 用户没有明确说搜什么时，keyword 留空，不要猜测。
4. 去掉「帮我、请、搜一下、的视频、的内容」这类口语，只保留真正要搜的词。
5. 关键词保持用户原意，不要翻译、不要扩写。

候选站点：
%s"""


class LlmError(RuntimeError):
    """大模型不可用或返回不可用时抛出，调用方负责回退。"""


def redact_pii(text: str) -> str:
    """发送前遮住常见个人信息；宁可少识别，也不把号码原样送出去。"""
    value = _PHONE_RE.sub("【手机号】", text)
    value = _EMAIL_RE.sub("【邮箱】", value)
    value = _ID_RE.sub("【证件号】", value)
    return value


def _candidate_lines(sites: Dict[str, object]) -> str:
    lines = []
    for key, site in sites.items():
        aliases = list(getattr(site, "aliases", None) or [])
        name = str(getattr(site, "name", "") or key)
        needs_keyword = bool(getattr(site, "needs_keyword", False))
        alias_text = " / ".join(aliases) if aliases else "（无）"
        lines.append(
            f"- key={key}；名称={name}；别名={alias_text}；"
            f"需要关键词={'是' if needs_keyword else '否'}"
        )
    return "\n".join(lines)


def _endpoint(base_url: str) -> str:
    value = (base_url or DEFAULT_BASE_URL).strip().rstrip("/")
    if value.endswith("/chat/completions"):
        return value
    return value + "/chat/completions"


def _extract_json(content: str) -> dict:
    text = (content or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
    try:
        payload = json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise LlmError("模型没有返回 JSON")
        try:
            payload = json.loads(text[start:end + 1])
        except ValueError as exc:
            raise LlmError("模型返回的 JSON 无法解析") from exc
    if not isinstance(payload, dict):
        raise LlmError("模型返回的不是对象")
    return payload


def _raise_for_status(status: int, body: str) -> None:
    message = ""
    try:
        data = json.loads(body)
        if isinstance(data, dict):
            error = data.get("error")
            if isinstance(error, dict):
                message = str(error.get("message", "") or "")
            elif error:
                message = str(error)
    except ValueError:
        message = (body or "").strip()[:160]
    if status == 401:
        raise LlmError("API Key 无效或未授权")
    if status == 402:
        raise LlmError("账户余额不足")
    if status == 429:
        raise LlmError("请求太频繁，请稍后再试")
    if status >= 500:
        raise LlmError(f"DeepSeek 服务暂时不可用（HTTP {status}）")
    detail = f"：{message}" if message else ""
    raise LlmError(f"请求失败（HTTP {status}）{detail}")


def parse_smart_query_llm(
    text: str,
    sites: Dict[str, object],
    *,
    api_key: str,
    base_url: str = DEFAULT_BASE_URL,
    model: str = DEFAULT_MODEL,
    timeout: float = 10.0,
) -> SmartQuery:
    """调用 DeepSeek 解析一句话；只返回经过校验的站点与关键词。"""
    raw = str(text or "").strip()
    if not raw:
        raise LlmError("输入为空")
    if not api_key:
        raise LlmError("未填写 API Key")

    prompt = redact_pii(raw[:MAX_INPUT_CHARS])
    payload = {
        "model": (model or DEFAULT_MODEL).strip(),
        "messages": [
            {"role": "system", "content": _SYSTEM_PROMPT % _candidate_lines(sites)},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0,
        "max_tokens": 200,
        "response_format": {"type": "json_object"},
    }
    try:
        response = requests.post(
            _endpoint(base_url),
            headers={
                "Authorization": f"Bearer {api_key.strip()}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=timeout,
        )
    except requests.exceptions.Timeout as exc:
        raise LlmError(f"请求超时（{timeout:.0f} 秒）") from exc
    except requests.exceptions.RequestException as exc:
        raise LlmError("网络不可用，无法连接 DeepSeek") from exc

    if response.status_code != 200:
        _raise_for_status(response.status_code, response.text)

    try:
        data = response.json()
        content = data["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise LlmError("模型返回结构不完整") from exc

    parsed = _extract_json(str(content or ""))
    site_key = str(parsed.get("site_key", "") or "").strip()
    keyword = str(parsed.get("keyword", "") or "").strip()

    if site_key and site_key not in sites:
        raise LlmError(f"模型给出了不存在的站点：{site_key}")
    if len(keyword) > MAX_KEYWORD_CHARS:
        keyword = keyword[:MAX_KEYWORD_CHARS]
    if not site_key and not keyword:
        raise LlmError("模型没有给出可用结果")

    site = sites.get(site_key) if site_key else None
    if site is not None and not bool(getattr(site, "needs_keyword", False)):
        keyword = ""
    logger.debug(
        "DeepSeek 解析完成：site=%s keyword=%s",
        site_key or "-", "有" if keyword else "无",
    )
    return SmartQuery(
        site_key=site_key or None,
        keyword=keyword,
        alias="deepseek",
        raw=raw,
    )
