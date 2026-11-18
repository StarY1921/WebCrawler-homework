"""一句话建任务：从「每天 9 点抓 B站猫，失败发飞书」里解析出定时任务参数。

纯本地规则，不调用大模型：
* 识别每天 / 每周 / 工作日 / 周末与具体时间；
* 复用 `smart_search` 识别站点和关键词；
* 识别告警意图与 Webhook 地址；
* 解析结果只用于预填确认卡，真正创建前仍由用户确认。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .smart_search import parse_smart_query

_WEEKDAY_MAP = {
    "一": "MON",
    "二": "TUE",
    "三": "WED",
    "四": "THU",
    "五": "FRI",
    "六": "SAT",
    "日": "SUN",
    "天": "SUN",
}

_URL_RE = re.compile(r"https?://[^\s，,。；;、）)】]+", re.IGNORECASE)
_TIME_RE = re.compile(
    r"(?P<period>凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜里)?\s*"
    r"(?P<hour>\d{1,2})\s*(?P<sep>点|时|:|：)\s*"
    r"(?P<minute>\d{1,2})?\s*(?P<half>半)?"
)
_FREQ_RE = re.compile(
    r"(?:每周末|每个工作日|每工作日|工作日|"
    r"周[一二三四五六日天]到周[一二三四五六日天]|"
    r"每(?:周|星期)(?:[一二三四五六日天](?:[、,和与及]*(?:周|星期)?[一二三四五六日天])*)?|"
    r"每(?:天|日)|天天|每晚|每早)"
)
# 每月 1 号 / 每月 1、15 日：日期列表跟着「每月」一起算频率短语
_MONTHLY_RE = re.compile(
    r"每(?:个)?月(?:的)?\s*"
    r"(?P<days>(?:\d{1,2}\s*[号日]\s*(?:[、,和与及]\s*)?)*)"
)
# 每小时 / 每 2 小时 / 每隔 3 小时
_HOURLY_RE = re.compile(r"每\s*(?:隔\s*)?(?P<step>\d{1,2})?\s*(?:个)?\s*小时")
_WEEKDAY_TOKEN_RE = re.compile(r"(?:周|星期)([一二三四五六日天])")
_ALERT_WORDS = (
    "飞书", "企业微信", "企微", "钉钉", "通知我", "发我", "告警", "提醒", "推送", "webhook",
)
_ALERT_CLAUSE_RE = re.compile(
    "失败|出错|错误|没有新数据|没新数据|没有更新|每次|通知|告警|提醒|推送|webhook|"
    "飞书|企业微信|企微|钉钉|发我|发送",
    re.IGNORECASE,
)
_TASK_NOISE_RE = re.compile(
    r"抓一次|跑一次|抓取一次|执行一次|自动抓取|自动运行|定时运行|定时抓取|"
    r"定时任务|定时|自动|任务|帮我|帮忙|麻烦|请问"
)


@dataclass(frozen=True)
class TaskIntent:
    """一句话解析出的定时任务意图；matched=False 表示只是普通搜索。"""

    matched: bool
    site_key: Optional[str] = None
    keyword: str = ""
    frequency: str = "daily"
    time: str = "09:00"
    weekdays: Tuple[str, ...] = ()
    days_of_month: Tuple[int, ...] = ()
    interval_hours: int = 1
    webhook: str = ""
    wants_alert: bool = False
    alert_on: str = "never"
    clean_text: str = ""
    raw: str = ""


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).strip()


def _is_webhook_url(url: str) -> bool:
    lowered = url.lower()
    return any(
        token in lowered
        for token in ("feishu", "larksuite", "qyapi.weixin.qq.com", "wecom", "dingtalk")
    )


def _period_hour(period: Optional[str], hour: int) -> int:
    if period in ("下午", "傍晚", "晚上", "夜里"):
        if hour == 12:
            return 0
        if hour < 12:
            return hour + 12
        return hour
    if period == "中午":
        return hour + 12 if 1 <= hour <= 6 else hour
    if period == "凌晨":
        return 0 if hour == 12 else hour
    return hour


def _parse_time(text: str) -> Optional[Tuple[int, int, Tuple[int, int]]]:
    """返回 (时, 分, 匹配区间)；没有时间返回 None。"""
    for match in _TIME_RE.finditer(text):
        hour = int(match.group("hour"))
        minute_text = match.group("minute")
        minute = int(minute_text) if minute_text else (30 if match.group("half") else 0)
        hour = _period_hour(match.group("period"), hour)
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute, match.span()
    return None


def _parse_weekdays(text: str) -> Tuple[str, ...]:
    if "工作日" in text or "周一到周五" in text or "周一至周五" in text:
        return ("MON", "TUE", "WED", "THU", "FRI")
    if "周末" in text:
        return ("SAT", "SUN")
    days: List[str] = []
    for char in _WEEKDAY_TOKEN_RE.findall(text):
        key = _WEEKDAY_MAP.get(char)
        if key and key not in days:
            days.append(key)
    return tuple(days)


def _parse_alert_on(text: str) -> str:
    if any(word in text for word in ("没有新数据", "没新数据", "没有更新", "没更新")):
        return "empty"
    if any(word in text for word in ("仅错误", "只要错误", "只在出错", "只在错误")):
        return "error"
    if "每次都" in text or "每次" in text:
        return "always"
    return "fail"


def _clean_for_search(text: str) -> str:
    """去掉时间 / 频率 / 告警从句，只留下站点与关键词。"""
    working = _HOURLY_RE.sub(" ", text)
    working = _MONTHLY_RE.sub(" ", working)
    working = _FREQ_RE.sub(" ", working)
    match = _TIME_RE.search(working)
    if match:
        working = working[: match.start()] + " " + working[match.end():]
    clauses = re.split(r"[，,。；;\n]", working)
    kept = [clause for clause in clauses if not _ALERT_CLAUSE_RE.search(clause)]
    working = " ".join(kept)
    working = _TASK_NOISE_RE.sub(" ", working)
    working = re.sub(r"(?:的)?(?:搜索|查找|看一下|搜一下)$", "", working)
    return re.sub(r"\s+", " ", working).strip(" 　\t,，.。:：;；!！?？、/\\|()（）[]【】<>《》\"'“”‘’")


def _parse_days_of_month(monthly_match: "re.Match[str]") -> Tuple[int, ...]:
    """从「每月 1、15 号」里取出日期；没写日期时按 1 号处理。"""
    days: List[int] = []
    for text in re.findall(r"\d{1,2}", monthly_match.group("days") or ""):
        day = int(text)
        if 1 <= day <= 31 and day not in days:
            days.append(day)
    return tuple(sorted(days)) or (1,)


def parse_task_intent(text: str, sites: Dict[str, object]) -> TaskIntent:
    """解析一句话；没有频率词时 matched=False。"""
    raw = _normalize(text)
    if not raw:
        return TaskIntent(matched=False, raw=raw)

    # URL 里的端口/路径可能含数字，先换成空格再做时间判断
    text_no_urls = _URL_RE.sub(" ", raw)

    hourly_match = _HOURLY_RE.search(text_no_urls)
    monthly_match = _MONTHLY_RE.search(text_no_urls)
    weekly_match = _FREQ_RE.search(text_no_urls)
    if not (hourly_match or monthly_match or weekly_match):
        return TaskIntent(matched=False, raw=raw)

    # 频率优先级：每小时 > 每月 > 每周 / 每天
    frequency = "daily"
    weekdays: Tuple[str, ...] = ()
    days_of_month: Tuple[int, ...] = ()
    interval_hours = 1
    if hourly_match is not None:
        frequency = "hourly"
        step = hourly_match.group("step")
        interval_hours = int(step) if step else 1
        interval_hours = max(1, min(23, interval_hours))
    elif monthly_match is not None:
        frequency = "monthly"
        days_of_month = _parse_days_of_month(monthly_match)
    elif weekly_match is not None and any(
        token in weekly_match.group(0)
        for token in ("周", "星期", "工作日", "周末")
    ):
        frequency = "weekly"
        weekdays = _parse_weekdays(text_no_urls) or ("MON",)

    # 「每 2 小时」里的「2 时」会被时间解析误读，先摘掉频率短语再解析时间
    time_text_source = text_no_urls
    for match in (hourly_match, monthly_match):
        if match is not None:
            time_text_source = (
                time_text_source[: match.start()]
                + " "
                + time_text_source[match.end():]
            )

    time_result = _parse_time(time_text_source)
    if time_result is None:
        if weekly_match is not None and "每晚" in weekly_match.group(0):
            hour, minute = 21, 0
        elif weekly_match is not None and "每早" in weekly_match.group(0):
            hour, minute = 8, 0
        else:
            hour, minute = 9, 0
    else:
        hour, minute, _span = time_result
    time_text = f"{hour:02d}:{minute:02d}"

    urls = _URL_RE.findall(raw)
    webhook = ""
    for url in urls:
        if _is_webhook_url(url):
            webhook = url.rstrip("，,。；;")
            break

    wants_alert = bool(webhook) or any(word in raw for word in _ALERT_WORDS)
    alert_on = _parse_alert_on(raw) if wants_alert else "never"

    # URL 不参与站点匹配：一键抓负责裸地址，定时任务需要可识别的站点。
    clean_text = _clean_for_search(text_no_urls)
    query = parse_smart_query(clean_text, sites)

    return TaskIntent(
        matched=True,
        site_key=query.site_key,
        keyword=query.keyword,
        frequency=frequency,
        time=time_text,
        weekdays=weekdays,
        days_of_month=days_of_month,
        interval_hours=interval_hours,
        webhook=webhook,
        wants_alert=wants_alert,
        alert_on=alert_on,
        clean_text=clean_text,
        raw=raw,
    )


def task_name_for(site_key: str, keyword: str, frequency: str, time_text: str) -> str:
    """生成可读的任务名；过长时截断，保证 scheduler 的 60 字符限制。"""
    freq = {
        "weekly": "每周",
        "monthly": "每月",
        "hourly": "每小时",
    }.get(str(frequency or "").lower(), "每天")
    parts = [site_key, keyword, freq, time_text]
    name = " ".join(part for part in parts if part).strip()
    return name[:60]
