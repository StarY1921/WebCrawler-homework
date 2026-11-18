"""任务健康：把「计划任务配置」和「运行历史」拼成一张表。

界面任务面板、CLI ``tasks`` 和本地 API ``/tasks`` 共用这个模块，避免三处
各写一套判断逻辑。它不导入 tkinter（API 进程也会用到），读 ``settings.json``
时只取 ``scheduled_tasks`` 这一段。

状态判断顺序：
1. 系统里没有这个计划任务 → ``missing``（计划任务被删了但配置还在）；
2. 没有运行记录 → ``never``；
3. 最近一次失败 → ``fail``；
4. 最近一次有条目错误 → ``warn``；
5. 超过计划间隔 2.5 倍还没跑 → ``stale``；
6. 其余 → ``ok``。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from .history import last_by_task
from .scheduler import TASK_KIND_LABELS, describe_frequency

STATUS_LABELS = {
    "ok": "正常",
    "warn": "有错误",
    "fail": "上次失败",
    "stale": "超期未运行",
    "never": "未运行",
    "missing": "计划任务不存在",
}

# 计划间隔（秒）：判断“该跑没跑”的基准；小时任务按实际间隔算
_INTERVAL_SECONDS = {
    "daily": 86400.0,
    "weekly": 7 * 86400.0,
    "monthly": 30 * 86400.0,
}
STALE_FACTOR = 2.5
MIN_STALE_SECONDS = 6 * 3600.0
MAX_TASKS = 20

# 任务健康告警：any=任一异常，fail=失败/缺失，stale=超期，never=只在“计划任务不存在”时
TASK_ALERT_MODES = ("any", "fail", "stale", "missing", "never")
ABNORMAL_STATUSES = ("fail", "warn", "stale", "missing")


def settings_path(base_dir: str | Path) -> Path:
    return Path(base_dir) / "settings.json"


def load_scheduled_tasks(base_dir: str | Path) -> List[Dict[str, Any]]:
    """从 settings.json 读计划任务描述；文件坏了就当没有任务。"""
    try:
        raw = json.loads(settings_path(base_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(raw, dict):
        return []
    items = raw.get("scheduled_tasks")
    if not isinstance(items, list):
        return []
    tasks: List[Dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        site = str(item.get("site", "") or "").strip()
        if not site:
            continue
        task = dict(item)
        task["site"] = site
        task["name"] = str(item.get("name") or site)[:60]
        task["task_name"] = str(item.get("task_name") or "")[:80]
        tasks.append(task)
        if len(tasks) >= MAX_TASKS:
            break
    return tasks


def _parse_time(text: str) -> Optional[float]:
    try:
        return time.mktime(time.strptime(str(text or ""), "%Y-%m-%d %H:%M:%S"))
    except (TypeError, ValueError, OverflowError):
        return None


def _expected_interval(task: Dict[str, Any]) -> float:
    frequency = str(task.get("frequency", "daily") or "daily").strip().lower()
    if frequency == "hourly":
        try:
            hours = float(task.get("interval_hours", 1) or 1)
        except (TypeError, ValueError):
            hours = 1.0
        return max(3600.0, hours * 3600.0)
    return _INTERVAL_SECONDS.get(frequency, 86400.0)


def task_health(
    base_dir: str | Path,
    *,
    tasks: Optional[Sequence[Dict[str, Any]]] = None,
    registered: Optional[Sequence[str]] = None,
    now: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """返回每个任务一行健康信息，顺序与配置一致。

    ``registered`` 传 None 表示不检查系统计划任务（CLI/API 可传
    ``scheduler.list_task_names()`` 的结果）；传空列表表示明确知道系统里没有。
    """
    task_list = list(tasks) if tasks is not None else load_scheduled_tasks(base_dir)
    registered_names = set(registered) if registered is not None else None
    last_seen = last_by_task(base_dir)
    current = time.time() if now is None else float(now)

    rows: List[Dict[str, Any]] = []
    for task in task_list:
        task_name = str(task.get("task_name", "") or "")
        site = str(task.get("site", "") or "")
        kind = str(task.get("kind") or "crawl").strip().lower()
        last = last_seen.get(task_name) if task_name else None
        if last is None and site:
            # 手动在命令行跑过的记录没有 task 名，用同站点最近一条兜底显示
            last = _latest_for_site(base_dir, site)
        stale = False
        age_hours: Optional[float] = None
        if last is not None:
            at = _parse_time(str(last.get("at", "")))
            if at is not None:
                age = max(0.0, current - at)
                age_hours = round(age / 3600.0, 1)
                stale = age > max(
                    MIN_STALE_SECONDS, _expected_interval(task) * STALE_FACTOR
                )

        if registered_names is not None and task_name not in registered_names:
            status = "missing"
        elif last is None:
            status = "never"
        elif not last.get("ok", False):
            status = "fail"
        elif int(last.get("errors", 0) or 0) > 0:
            status = "warn"
        elif stale:
            status = "stale"
        else:
            status = "ok"

        rows.append(
            {
                "name": str(task.get("name") or site),
                "task_name": task_name,
                "kind": kind,
                "kind_label": TASK_KIND_LABELS.get(kind, "抓取"),
                "site": site,
                "schedule": describe_frequency(task),
                "registered": (
                    None if registered_names is None else task_name in registered_names
                ),
                "status": status,
                "status_label": STATUS_LABELS.get(status, status),
                "stale": stale,
                "age_hours": age_hours,
                "last": _public_record(last) if last is not None else None,
            }
        )
    return rows


def _latest_for_site(base_dir: str | Path, site: str) -> Optional[Dict[str, Any]]:
    from .history import read_history

    records = read_history(base_dir, limit=200, site=site)
    return records[0] if records else None


def _public_record(record: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "at": str(record.get("at", "")),
        "ok": bool(record.get("ok", False)),
        "items": int(record.get("items", 0) or 0),
        "errors": int(record.get("errors", 0) or 0),
        "added": int(record.get("added", 0) or 0),
        "changed": int(record.get("changed", 0) or 0),
        "elapsed": float(record.get("elapsed", 0.0) or 0.0),
        "source": str(record.get("source", "") or ""),
        "kind": str(record.get("kind", "") or ""),
    }


def abnormal_rows(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """需要留意的任务：失败 / 有错误 / 超期 / 计划任务缺失。"""
    return [row for row in rows if row.get("status") in ABNORMAL_STATUSES]


def should_alert_tasks(rows: Sequence[Dict[str, Any]], mode: str = "any") -> bool:
    """按告警条件判断要不要发通知；``never`` 永远不发。"""
    name = str(mode or "any").strip().lower()
    if name == "never":
        return False
    if name == "fail":
        return any(row.get("status") in ("fail", "missing") for row in rows)
    if name == "stale":
        return any(row.get("status") == "stale" for row in rows)
    if name == "missing":
        return any(row.get("status") == "missing" for row in rows)
    return bool(abnormal_rows(rows))


def build_task_alert(rows: Sequence[Dict[str, Any]], limit: int = 10) -> str:
    """任务健康告警正文：先给总数，再列最多 limit 条异常明细。"""
    bad = abnormal_rows(rows)
    lines = [f"任务健康：{len(rows)} 个任务，{len(bad)} 个需要留意"]
    for row in bad[:limit]:
        last = row.get("last") or {}
        when = str(last.get("at") or "未运行")
        detail = f"{row.get('name')}（{row.get('site')}）· {row.get('status_label')}"
        detail += f" · 上次 {when}"
        if last:
            detail += f" · {last.get('items', 0)} 条"
        lines.append(detail)
    if len(bad) > limit:
        lines.append(f"……另有 {len(bad) - limit} 个异常任务")
    return "\n".join(lines)


def format_task_table(rows: Sequence[Dict[str, Any]]) -> str:
    """CLI 用的一张三列表，列宽按内容自适应。"""
    if not rows:
        return "还没有定时任务：在界面的「定时任务」面板里创建，或运行 crawler tasks --help"
    headers = ("任务", "类型", "计划", "上次运行", "状态")
    lines = []
    for row in rows:
        last = row.get("last") or {}
        last_text = str(last.get("at") or "—")
        if last:
            last_text += f" · {last.get('items', 0)} 条"
        lines.append(
            (
                f"{row['name']}（{row['site']}）",
                str(row.get("kind_label", "")),
                str(row.get("schedule", "")),
                last_text,
                str(row.get("status_label", "")),
            )
        )
    widths = [
        max(len(str(item[0])) for item in lines),
        max(len(str(item[1])) for item in lines),
        max(len(str(item[2])) for item in lines),
        max(len(str(item[3])) for item in lines),
    ]
    out = []
    header = (
        f"{headers[0]:<{widths[0]}}  {headers[1]:<{widths[1]}}  "
        f"{headers[2]:<{widths[2]}}  {headers[3]:<{widths[3]}}  {headers[4]}"
    )
    out.append(header)
    out.append("-" * (len(header) + 4))
    for values in lines:
        out.append(
            f"{str(values[0]):<{widths[0]}}  {str(values[1]):<{widths[1]}}  "
            f"{str(values[2]):<{widths[2]}}  {str(values[3]):<{widths[3]}}  "
            f"{values[4]}"
        )
    return "\n".join(out)
