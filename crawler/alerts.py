"""运行结束告警：按条件把结果发到 Webhook，供定时任务无人值守使用。

只发送统计信息（站点、条数、页数、失败数、耗时、输出路径），
不发送抓到的条目内容；Webhook 失败只记日志，不影响本次抓取的退出码。
"""

from __future__ import annotations

import logging
from typing import Any, Sequence
from urllib.parse import urlparse

import requests

ALERT_MODES = ("fail", "error", "empty", "changed", "always", "never")
DEFAULT_ALERT_MODE = "fail"

logger = logging.getLogger("crawler")


class AlertError(RuntimeError):
    """Webhook 发送失败；调用方通常只记警告。"""


def should_alert(mode: str, stats: Any) -> bool:
    """按告警条件判断是否发送；未知模式按默认「失败或没有新数据」。

    「没有新数据」会区分「全是重复」：自动去重开启时，重复条目不算失败，
    避免每天跑同一站点、全部已抓过时误报。
    """
    name = (mode or DEFAULT_ALERT_MODE).strip().lower()
    items = int(getattr(stats, "items", 0))
    errors = int(getattr(stats, "errors", 0))
    duplicates = int(getattr(stats, "duplicates", 0))
    added = int(getattr(stats, "added", 0))
    changed = int(getattr(stats, "changed", 0))
    empty = items == 0 and duplicates == 0
    if name == "never":
        return False
    if name == "always":
        return True
    if name == "empty":
        return empty
    if name == "error":
        return errors > 0
    if name == "changed":
        return added > 0 or changed > 0
    return errors > 0 or empty


def _status_text(stats: Any) -> str:
    if int(getattr(stats, "errors", 0)) > 0:
        return "有失败"
    if int(getattr(stats, "items", 0)) == 0:
        if int(getattr(stats, "duplicates", 0)) > 0:
            return "全部重复"
        return "没有新数据"
    return "完成"


def build_alert_message(
    site_name: str,
    stats: Any,
    outputs: Sequence[str] = (),
    note: str = "",
) -> str:
    """给 Feishu / 企业微信 / 自定义端点共用的纯文本摘要。"""
    lines = [
        f"网页爬虫：{site_name}",
        f"状态：{_status_text(stats)}",
        f"列表页 {getattr(stats, 'pages', 0)} / "
        f"写入 {getattr(stats, 'items', 0)} / "
        f"重复 {getattr(stats, 'duplicates', 0)} / "
        f"失败 {getattr(stats, 'errors', 0)}",
        f"耗时 {float(getattr(stats, 'elapsed', 0.0)):.1f}s",
    ]
    if getattr(stats, "skipped_details", 0):
        lines.append(f"跳过重复详情 {stats.skipped_details} 条")
    if getattr(stats, "added", 0) or getattr(stats, "changed", 0):
        lines.append(
            f"变更：新增 {int(getattr(stats, 'added', 0))} / "
            f"变化 {int(getattr(stats, 'changed', 0))}"
        )
    if outputs:
        lines.append("输出：" + "、".join(str(path) for path in outputs))
    if note:
        lines.append(note)
    return "\n".join(lines)


def _safe_host(url: str) -> str:
    try:
        return urlparse(url).netloc or "(未知地址)"
    except ValueError:
        return "(未知地址)"


def _payload_for(url: str, message: str, site_name: str, stats: Any,
                 outputs: Sequence[str]) -> dict:
    host = _safe_host(url).lower()
    if "feishu" in host or "larksuite" in host:
        return {"msg_type": "text", "content": {"text": message}}
    if "qyapi.weixin.qq.com" in host or "wecom" in host:
        return {"msgtype": "text", "text": {"content": message}}
    return {
        "text": message,
        "site": site_name,
        "status": _status_text(stats),
        "pages": int(getattr(stats, "pages", 0)),
        "items": int(getattr(stats, "items", 0)),
        "duplicates": int(getattr(stats, "duplicates", 0)),
        "errors": int(getattr(stats, "errors", 0)),
        "added": int(getattr(stats, "added", 0)),
        "changed": int(getattr(stats, "changed", 0)),
        "elapsed": round(float(getattr(stats, "elapsed", 0.0)), 2),
        "outputs": [str(path) for path in outputs],
    }


def _text_payload_for(url: str, text: str) -> dict:
    """纯文本告警：飞书 / 企业微信走各自的 text 结构，其余端点直接给 text。"""
    host = _safe_host(url).lower()
    if "feishu" in host or "larksuite" in host:
        return {"msg_type": "text", "content": {"text": text}}
    if "qyapi.weixin.qq.com" in host or "wecom" in host:
        return {"msgtype": "text", "text": {"content": text}}
    return {"text": text}


def send_text_alert(
    webhook: str,
    title: str,
    body: str,
    *,
    timeout: float = 10.0,
) -> None:
    """发一条纯文本告警（任务健康巡检用）；失败抛 AlertError，不记 Webhook 密钥。"""
    url = str(webhook or "").strip()
    if not url:
        raise AlertError("没有配置 Webhook 地址")
    message = f"{title}\n{body}".strip()
    payload = _text_payload_for(url, message)
    try:
        resp = requests.post(url, json=payload, timeout=timeout)
    except requests.exceptions.Timeout as exc:
        raise AlertError(f"告警超时（{timeout:.0f} 秒，{_safe_host(url)}）") from exc
    except requests.exceptions.RequestException as exc:
        raise AlertError(f"告警网络错误（{_safe_host(url)}）") from exc
    if resp.status_code >= 400:
        detail = (resp.text or "").strip()[:160]
        raise AlertError(f"告警发送失败（HTTP {resp.status_code}）：{detail}")
    logger.info("告警已发送：%s", _safe_host(url))


def send_alert(
    webhook: str,
    site_name: str,
    stats: Any,
    outputs: Sequence[str] = (),
    note: str = "",
    timeout: float = 10.0,
) -> None:
    """POST 一条告警；失败抛 AlertError，消息里不包含 Webhook 密钥。"""
    url = str(webhook or "").strip()
    if not url:
        raise AlertError("没有配置 Webhook 地址")
    message = build_alert_message(site_name, stats, outputs, note)
    payload = _payload_for(url, message, site_name, stats, outputs)
    try:
        resp = requests.post(url, json=payload, timeout=timeout)
    except requests.exceptions.Timeout as exc:
        raise AlertError(f"告警超时（{timeout:.0f} 秒，{_safe_host(url)}）") from exc
    except requests.exceptions.RequestException as exc:
        raise AlertError(f"告警网络错误（{_safe_host(url)}）") from exc
    if resp.status_code >= 400:
        detail = (resp.text or "").strip()[:160]
        raise AlertError(f"告警发送失败（HTTP {resp.status_code}）：{detail}")
    logger.info("告警已发送：%s", _safe_host(url))
