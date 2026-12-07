"""窗口设置持久化：下次打开还是上次的站点、参数和窗口位置。

设计原则：
* 设置文件坏了、缺字段、类型不对，都只回退到默认值，绝不阻止程序启动；
* 写入用「临时文件 + 原子替换」，避免写到一半断电留下半个 JSON；
* 文件不存在时返回 None，让界面保持「按配置默认值」的原始行为。
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..llm import DEFAULT_BASE_URL, DEFAULT_MODEL
from ..secret_store import protect, unprotect

logger = logging.getLogger("crawler")

SETTINGS_NAME = "settings.json"
FORMATS = ("both", "csv", "jsonl", "sqlite", "mysql", "xlsx", "all")
MAX_SCHEDULED_TASKS = 20
SCHEDULE_FREQUENCIES = ("daily", "weekly", "monthly", "hourly")
THEMES = ("orbital", "steel")
MOTIONS = ("auto", "on", "off")
# 新增动效的强度与页面底板样式（界面本地偏好，改完立即生效）
EFFECT_LEVELS = ("off", "simple", "rich")
BACKGROUND_STYLES = ("plain", "grid", "orbit")

# 只接受 "1280x900" 或 "1280x900+120+60"，防止把任意字符串塞进 Tk 的 geometry
GEOMETRY_RE = re.compile(r"^\d{2,5}x\d{2,5}(?:[+-]\d{1,5}[+-]\d{1,5})?$")


def settings_path(base_dir: Path) -> Path:
    return Path(base_dir) / SETTINGS_NAME


@dataclass
class Settings:
    """一次会话中需要记住的界面状态。"""

    site: str = ""
    # 0 表示「跟随站点配置」；旧设置文件里的明确页数仍然生效
    max_pages: int = 0
    limit: int = 0
    delay: float = 1.0
    # 详情页并发；1 = 顺序抓取，列表页始终顺序翻页
    concurrency: int = 1
    format: str = "both"
    geometry: str = ""
    zoomed: bool = False
    seen_guide: bool = False
    # 界面模式：简单模式只留站点 + 关键词 + 开始；详细模式显示全部参数
    simple_mode: bool = True
    # 自动去重：有 unique_by 的站点额外保存 SQLite，跨次跳过已抓条目
    auto_dedupe: bool = True
    # 日志与预览之间的分隔条高度（像素）
    log_height: int = 168
    # 预览列宽：字段名 -> 像素；用户拖动过表头后记住
    preview_widths: Dict[str, int] = field(default_factory=dict)
    # 界面偏好：下次启动生效
    theme: str = "orbital"
    motion: str = "auto"
    effects: str = "simple"
    background: str = "grid"
    ui_scale: float = 1.0
    font_weight: str = "normal"
    # 网络覆盖：只影响抓取，不改写 sites.yaml
    proxy: str = ""
    proxies: List[str] = field(default_factory=list)
    user_agents: List[str] = field(default_factory=list)
    cookie: str = ""
    update_url: str = ""
    # MySQL 输出：格式选 mysql 时使用
    mysql_host: str = "127.0.0.1"
    mysql_port: int = 3306
    mysql_user: str = "root"
    mysql_password: str = ""
    mysql_database: str = "webcrawler"
    mysql_table: str = "crawler_items"
    # DeepSeek 兜底解析：默认关闭；Key 在落盘时用 DPAPI 加密
    llm_enabled: bool = False
    llm_consent: bool = False
    llm_api_key: str = ""
    llm_base_url: str = DEFAULT_BASE_URL
    llm_model: str = DEFAULT_MODEL
    # 定时任务（Windows 计划任务）；只存任务描述，注册状态由系统管理
    scheduled_tasks: List[Dict[str, Any]] = field(default_factory=list)
    # 默认 Webhook：新建定时任务时预填，减少每次粘贴
    default_webhook: str = ""
    # 最近运行记录（最多 12 条）
    history: List[Dict[str, Any]] = field(default_factory=list)
    # 本地 HTTP API：随程序启动、只监听 127.0.0.1
    api_enabled: bool = False
    api_port: int = 8799
    # 流水线画布：每个站点拖动过的卡片位置，站点键 -> 四张卡的 (dx, dy)，
    # 按画布宽高取比例，窗口缩放后位置仍然合理。只属于界面，不进 sites.yaml。
    pipeline_layout: Dict[str, List[float]] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "site": self.site,
            "max_pages": self.max_pages,
            "limit": self.limit,
            "delay": self.delay,
            "concurrency": self.concurrency,
            "format": self.format,
            "geometry": self.geometry,
            "zoomed": self.zoomed,
            "seen_guide": self.seen_guide,
            "simple_mode": self.simple_mode,
            "auto_dedupe": self.auto_dedupe,
            "log_height": self.log_height,
            "preview_widths": dict(self.preview_widths),
            "theme": self.theme,
            "motion": self.motion,
            "effects": self.effects,
            "background": self.background,
            "ui_scale": self.ui_scale,
            "font_weight": self.font_weight,
            "proxy": self.proxy,
            "proxies": list(self.proxies),
            "user_agents": list(self.user_agents),
            "cookie": self.cookie,
            "update_url": self.update_url,
            "mysql_host": self.mysql_host,
            "mysql_port": self.mysql_port,
            "mysql_user": self.mysql_user,
            "mysql_password": self.mysql_password,
            "mysql_database": self.mysql_database,
            "mysql_table": self.mysql_table,
            "llm_enabled": self.llm_enabled,
            "llm_consent": self.llm_consent,
            "llm_api_key": protect(self.llm_api_key) if self.llm_api_key else "",
            "llm_base_url": self.llm_base_url,
            "llm_model": self.llm_model,
            "scheduled_tasks": [dict(item) for item in self.scheduled_tasks],
            "default_webhook": self.default_webhook,
            "history": list(self.history),
            "api_enabled": self.api_enabled,
            "api_port": self.api_port,
            "pipeline_layout": {
                key: list(values) for key, values in self.pipeline_layout.items()
            },
        }

    @classmethod
    def from_dict(cls, raw: Any) -> "Settings":
        if not isinstance(raw, dict):
            return cls()

        fmt = str(raw.get("format", "") or "")
        geometry = str(raw.get("geometry", "") or "")
        theme = str(raw.get("theme", "") or "")
        motion = str(raw.get("motion", "") or "")
        effects = str(raw.get("effects", "") or "")
        background = str(raw.get("background", "") or "")

        return cls(
            site=str(raw.get("site", "") or ""),
            max_pages=_clamp_int(raw.get("max_pages"), default=0, low=0, high=99999),
            limit=_clamp_int(raw.get("limit"), default=0, low=0, high=9999999),
            delay=_clamp_float(raw.get("delay"), default=1.0, low=0.0, high=3600.0),
            concurrency=_clamp_int(raw.get("concurrency"), default=1, low=1, high=4),
            format=fmt if fmt in FORMATS else "both",
            geometry=geometry if GEOMETRY_RE.match(geometry) else "",
            zoomed=bool(raw.get("zoomed", False)),
            seen_guide=bool(raw.get("seen_guide", False)),
            simple_mode=bool(raw.get("simple_mode", True)),
            auto_dedupe=bool(raw.get("auto_dedupe", True)),
            log_height=_clamp_int(raw.get("log_height"), default=168, low=80, high=1200),
            preview_widths=_clean_widths(raw.get("preview_widths")),
            theme=theme if theme in THEMES else "orbital",
            motion=motion if motion in MOTIONS else "auto",
            effects=effects if effects in EFFECT_LEVELS else "simple",
            background=background if background in BACKGROUND_STYLES else "grid",
            ui_scale=_clamp_float(raw.get("ui_scale"), default=1.0, low=0.8, high=1.6),
            font_weight=(
                "bold" if str(raw.get("font_weight", "") or "").lower() == "bold"
                else "normal"
            ),
            proxy=_clean_text(raw.get("proxy")),
            proxies=_clean_proxies(raw.get("proxies")),
            user_agents=_clean_agents(raw.get("user_agents")),
            cookie=_clean_text(raw.get("cookie")),
            update_url=_clean_text(raw.get("update_url")),
            mysql_host=_clean_text(raw.get("mysql_host"), 200) or "127.0.0.1",
            mysql_port=_clamp_int(raw.get("mysql_port"), default=3306, low=1, high=65535),
            mysql_user=_clean_text(raw.get("mysql_user"), 100) or "root",
            mysql_password=str(raw.get("mysql_password", "") or "")[:200],
            mysql_database=_clean_text(raw.get("mysql_database"), 64) or "webcrawler",
            mysql_table=_clean_text(raw.get("mysql_table"), 64) or "crawler_items",
            llm_enabled=bool(raw.get("llm_enabled", False)),
            llm_consent=bool(raw.get("llm_consent", False)),
            llm_api_key=unprotect(str(raw.get("llm_api_key", "") or "")),
            llm_base_url=_clean_text(raw.get("llm_base_url"), 300) or DEFAULT_BASE_URL,
            llm_model=_clean_text(raw.get("llm_model"), 80) or DEFAULT_MODEL,
            scheduled_tasks=_clean_scheduled_tasks(raw.get("scheduled_tasks")),
            default_webhook=_clean_text(raw.get("default_webhook"), 1000),
            history=_clean_history(raw.get("history")),
            api_enabled=bool(raw.get("api_enabled", False)),
            api_port=_clamp_int(raw.get("api_port"), default=8799, low=1024, high=65535),
            pipeline_layout=_clean_layout(raw.get("pipeline_layout")),
        )


def load_settings(path: Path) -> Optional[Settings]:
    """读取设置；文件不存在或内容不可用时返回 None（而不是抛异常）。"""
    path = Path(path)
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("设置文件读取失败，使用默认值：%s", exc)
        return None
    return Settings.from_dict(raw)


def save_settings(path: Path, settings: Settings) -> bool:
    """原子写入；返回是否成功。写失败只记日志，不影响正在退出的程序。"""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(
            json.dumps(settings.to_dict(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, path)
        return True
    except OSError as exc:
        logger.warning("设置保存失败：%s", exc)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


# ---------------------------------------------------------------------------
# 内部工具
# ---------------------------------------------------------------------------


def _clamp_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _clamp_float(value: Any, default: float, low: float, high: float) -> float:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return default
    if number != number:  # NaN
        return default
    return max(low, min(high, number))


def _clean_text(value: Any, limit: int = 4000) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip()[:limit]


def _clean_layout(value: Any) -> Dict[str, List[float]]:
    """流水线卡片位置：站点键 -> 8 个比例值（四张卡的 dx, dy），坏数据直接丢。"""
    if not isinstance(value, dict):
        return {}
    cleaned: Dict[str, List[float]] = {}
    for key, raw in value.items():
        if not isinstance(key, str) or not key or len(cleaned) >= 200:
            continue
        if not isinstance(raw, list) or len(raw) != 8:
            continue
        numbers: List[float] = []
        for item in raw:
            try:
                number = float(item)
            except (TypeError, ValueError):
                break
            if number != number:
                break
            numbers.append(max(-1.0, min(1.0, round(number, 4))))
        if len(numbers) == 8 and any(numbers):
            cleaned[key[:80]] = numbers
    return cleaned


def _clean_agents(value: Any) -> List[str]:
    if not isinstance(value, list):
        return []
    agents: List[str] = []
    for item in value:
        if isinstance(item, str) and item.strip():
            agents.append(item.strip()[:300])
        if len(agents) >= 10:
            break
    return agents


def _clean_proxies(value: Any) -> List[str]:
    if not isinstance(value, list):
        return []
    proxies: List[str] = []
    for item in value:
        if isinstance(item, str) and item.strip():
            proxies.append(item.strip()[:300])
        if len(proxies) >= 10:
            break
    return proxies


def _clean_scheduled_tasks(value: Any) -> List[Dict[str, Any]]:
    """只保留任务描述字段；坏条目跳过，绝不让设置文件拖垮启动。"""
    if not isinstance(value, list):
        return []
    tasks: List[Dict[str, Any]] = []
    for raw in value:
        if not isinstance(raw, dict):
            continue
        site = _clean_text(raw.get("site"), 40)
        if not site:
            continue
        tasks.append(
            {
                "id": _clean_text(raw.get("id"), 60),
                "name": _clean_text(raw.get("name"), 60) or site,
                "task_name": _clean_text(raw.get("task_name"), 80),
                "site": site,
                "keyword": _clean_text(raw.get("keyword"), 200),
                "max_pages": _clamp_int(
                    raw.get("max_pages"), default=0, low=0, high=99999
                ),
                "concurrency": _clamp_int(
                    raw.get("concurrency"), default=1, low=1, high=4
                ),
                "format": _clean_text(raw.get("format"), 20) or "both",
                "out": _clean_text(raw.get("out"), 1000),
                "auto_dedupe": bool(raw.get("auto_dedupe", True)),
                "frequency": _clean_frequency(raw.get("frequency")),
                "time": _clean_text(raw.get("time"), 5) or "09:00",
                "weekdays": [
                    str(item).upper()[:3]
                    for item in (raw.get("weekdays") or [])
                    if isinstance(item, str)
                ][:7],
                "days_of_month": _clean_days_of_month(raw.get("days_of_month")),
                "interval_hours": _clamp_int(
                    raw.get("interval_hours"), default=1, low=1, high=23
                ),
                "webhook": _clean_text(raw.get("webhook"), 1000),
                "alert_on": _clean_text(raw.get("alert_on"), 20) or "fail",
            }
        )
        if len(tasks) >= MAX_SCHEDULED_TASKS:
            break
    return tasks


def _clean_frequency(value: Any) -> str:
    """只接受四种频率；旧设置文件里的未知值按每天处理。"""
    frequency = str(value or "").strip().lower()
    return frequency if frequency in SCHEDULE_FREQUENCIES else "daily"


def _clean_days_of_month(value: Any) -> List[int]:
    """每月日期：兼容 "1,15" 与 [1, 15] 两种写法，只留 1–31 的整数。"""
    if value is None:
        return []
    if isinstance(value, (str, int)):
        items = re.split(r"[,，、\s]+", str(value).strip())
    elif isinstance(value, (list, tuple, set)):
        items = list(value)
    else:
        return []
    days: List[int] = []
    for item in items:
        try:
            day = int(str(item).strip())
        except (TypeError, ValueError):
            continue
        if 1 <= day <= 31 and day not in days:
            days.append(day)
    return sorted(days)


def _clean_widths(value: Any) -> Dict[str, int]:
    if not isinstance(value, dict):
        return {}
    widths: Dict[str, int] = {}
    for name, raw in value.items():
        if not isinstance(name, str) or not name.strip():
            continue
        try:
            width = int(str(raw).strip())
        except (TypeError, ValueError):
            continue
        if 60 <= width <= 1200:
            widths[name.strip()[:60]] = width
        if len(widths) >= 40:
            break
    return widths


def _clean_history(value: Any) -> List[Dict[str, Any]]:
    if not isinstance(value, list):
        return []
    entries: List[Dict[str, Any]] = []
    for raw in value:
        if not isinstance(raw, dict):
            continue
        site = raw.get("site")
        if not isinstance(site, str) or not site.strip():
            continue
        entries.append(
            {
                "time": str(raw.get("time", "") or "")[:19],
                "site": site.strip()[:40],
                "items": _clamp_int(raw.get("items"), default=0, low=0, high=9999999),
                "pages": _clamp_int(raw.get("pages"), default=0, low=0, high=999999),
                "errors": _clamp_int(raw.get("errors"), default=0, low=0, high=999999),
                "elapsed": _clamp_float(
                    raw.get("elapsed"), default=0.0, low=0.0, high=1e6
                ),
                "output": _clean_text(raw.get("output"), 1000),
                "stopped": bool(raw.get("stopped", False)),
                "max_pages": _clamp_int(
                    raw.get("max_pages"), default=1, low=1, high=99999
                ),
                "limit": _clamp_int(raw.get("limit"), default=0, low=0, high=9999999),
                "delay": _clamp_float(
                    raw.get("delay"), default=1.0, low=0.0, high=3600.0
                ),
                "format": (
                    str(raw.get("format", "") or "")
                    if str(raw.get("format", "") or "") in FORMATS
                    else "both"
                ),
            }
        )
        if len(entries) >= 12:
            break
    return entries
