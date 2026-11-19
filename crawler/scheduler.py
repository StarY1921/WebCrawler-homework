"""Windows 计划任务：把一条抓取任务注册到系统任务计划程序。

选择 PowerShell 的 ScheduledTasks 模块而不是 schtasks.exe，是为了能设置
WorkingDirectory。否则定时任务会从 system32 启动，相对路径的数据文件会写错地方。
脚本用 UTF-16LE + Base64 传给 -EncodedCommand，中文关键词和路径都不需要转义文件。
"""

from __future__ import annotations

import base64
import re
import subprocess
import sys
from typing import Any, Dict, List, Sequence, Tuple

from .alerts import ALERT_MODES
from .pipeline import SUPPORTED_FORMATS, FORMAT_ALIASES

TASK_PREFIX = "WebCrawler_"
_TASK_NAME_RE = re.compile(r"^[A-Za-z0-9_\\-]{1,80}$")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

# 频率：每天 / 每周（选星期）/ 每月（选几号）/ 每 N 小时
FREQUENCIES = ("daily", "weekly", "monthly", "hourly")
FREQUENCY_LABELS = {
    "daily": "每天",
    "weekly": "每周",
    "monthly": "每月",
    "hourly": "每小时",
}

# 任务类型：抓取 / 只用登录态保活 / 补跑失败清单 / 任务健康巡检
TASK_KINDS = ("crawl", "refresh", "retry", "health")
TASK_KIND_LABELS = {
    "crawl": "抓取",
    "refresh": "保活登录态",
    "retry": "补跑失败项",
    "health": "任务巡检",
}
MIN_INTERVAL_HOURS = 1
MAX_INTERVAL_HOURS = 23
# 巡检任务用任务健康自己的告警条件（any/fail/stale/missing/never）
HEALTH_ALERT_MODES = ("any", "fail", "stale", "missing", "never")
# 每小时任务的重复时长：Task Scheduler 不接受无限时长，给 10 年
HOURLY_REPEAT_DAYS = 3650

_WEEKDAY_TO_PS = {
    "MON": "Monday",
    "TUE": "Tuesday",
    "WED": "Wednesday",
    "THU": "Thursday",
    "FRI": "Friday",
    "SAT": "Saturday",
    "SUN": "Sunday",
}
WEEKDAY_KEYS = tuple(_WEEKDAY_TO_PS)
WEEKDAY_LABELS = {
    "MON": "一",
    "TUE": "二",
    "WED": "三",
    "THU": "四",
    "FRI": "五",
    "SAT": "六",
    "SUN": "日",
}


def _ps_quote(value: str) -> str:
    """PowerShell 单引号字符串：内部的单引号写两次。"""
    return "'" + str(value).replace("'", "''") + "'"


def _format_values() -> set[str]:
    values = set(SUPPORTED_FORMATS) | set(FORMAT_ALIASES)
    return values


def normalize_days_of_month(value: Any) -> List[int]:
    """把 1,15 / ["1","15"] / [1, 15] 统一成去重、升序的 [1, 15]。"""
    if value is None:
        return []
    if isinstance(value, (str, int)):
        raw_items: Sequence[Any] = re.split(r"[,，、\s]+", str(value).strip())
    elif isinstance(value, (list, tuple, set)):
        raw_items = list(value)
    else:
        return []

    days: List[int] = []
    for item in raw_items:
        text = str(item).strip()
        if not text:
            continue
        try:
            day = int(text)
        except (TypeError, ValueError):
            continue
        if 1 <= day <= 31 and day not in days:
            days.append(day)
    return sorted(days)


def normalize_interval_hours(value: Any) -> int:
    try:
        hours = int(str(value).strip())
    except (TypeError, ValueError):
        return 1
    return max(MIN_INTERVAL_HOURS, min(MAX_INTERVAL_HOURS, hours))


def describe_frequency(task: Dict[str, Any]) -> str:
    """给界面和列表用的一行频率描述，例如「每月 1、15 日 09:00」。"""
    frequency = str(task.get("frequency", "daily") or "daily").strip().lower()
    time_text = str(task.get("time", "") or "").strip() or "--:--"
    if frequency == "weekly":
        days = [str(item).upper() for item in task.get("weekdays") or []]
        labels = "、".join(
            WEEKDAY_LABELS.get(day, day) for day in days if day in WEEKDAY_LABELS
        )
        return f"每周{labels or '一'} {time_text}"
    if frequency == "monthly":
        days = normalize_days_of_month(task.get("days_of_month"))
        text = "、".join(str(day) for day in days) or "1"
        return f"每月 {text} 日 {time_text}"
    if frequency == "hourly":
        hours = normalize_interval_hours(task.get("interval_hours"))
        return f"每 {hours} 小时（{time_text} 起）"
    return f"每天 {time_text}"


def validate_task(task: Dict[str, Any], sites: Dict[str, Any]) -> List[str]:
    """返回错误列表；空列表表示可以创建计划任务。"""
    errors: List[str] = []
    kind = str(task.get("kind") or "crawl").strip().lower()
    if kind not in TASK_KINDS:
        errors.append(f"任务类型不支持：{kind}")
        kind = "crawl"
    name = str(task.get("name", "") or "").strip()
    if not name:
        errors.append("任务名称不能为空")
    if len(name) > 60:
        errors.append("任务名称不能超过 60 个字符")

    site_key = str(task.get("site", "") or "").strip()
    if kind == "health":
        # 巡检任务不绑定站点：只查运行历史和系统计划任务，结果走 Webhook
        if not str(task.get("webhook", "") or "").strip():
            errors.append("任务巡检需要 Webhook 地址，否则无人值守时看不到结果")
    else:
        site = sites.get(site_key)
        if site is None:
            errors.append(f"站点不存在：{site_key}")
        elif kind == "crawl":
            keyword = str(task.get("keyword", "") or "").strip()
            if bool(getattr(site, "needs_keyword", False)) and not keyword:
                errors.append(f"站点 {site_key} 需要关键词")
        elif kind == "refresh":
            if not str(task.get("storage_state", "") or "").strip() and not getattr(
                site, "storage_state", None
            ):
                errors.append(
                    "保活任务需要登录态：请在任务里选择登录态文件，或先在站点配置 storage_state"
                )
        elif kind == "retry":
            if not getattr(site, "unique_by", None):
                errors.append("补跑任务需要站点配置 unique_by，否则无法安全回写")

    if kind == "crawl":
        try:
            pages = int(str(task.get("max_pages", 0) or 0))
        except (TypeError, ValueError):
            pages = -1
        if pages < 0 or pages > 99999:
            errors.append("页数必须是 0 或正整数")

        try:
            concurrency = int(str(task.get("concurrency", 1)).strip())
        except (TypeError, ValueError):
            concurrency = -1
        if concurrency < 1 or concurrency > 4:
            errors.append("详情并发必须在 1–4 之间")

    fmt = str(task.get("format", "both") or "both").strip().lower()
    if fmt not in _format_values():
        errors.append(f"输出格式不支持：{fmt}")

    frequency = str(task.get("frequency", "daily") or "daily").strip().lower()
    if frequency not in FREQUENCIES:
        errors.append("频率只能是每天、每周、每月或每小时")
    if not _TIME_RE.match(str(task.get("time", "") or "").strip()):
        errors.append("时间格式应为 HH:MM，例如 09:00")
    if frequency == "weekly":
        days = [str(item).upper() for item in task.get("weekdays") or []]
        if not days:
            errors.append("每周任务至少要选一天")
        elif any(day not in _WEEKDAY_TO_PS for day in days):
            errors.append("星期取值不合法")
    elif frequency == "monthly":
        raw_days = task.get("days_of_month")
        days = normalize_days_of_month(raw_days)
        if not days:
            errors.append("每月任务至少要选 1 个日期（1–31）")
        elif _has_invalid_day(raw_days):
            errors.append("每月日期必须是 1–31 的整数")
    elif frequency == "hourly":
        raw_hours = task.get("interval_hours", 1)
        try:
            hours = int(str(raw_hours).strip())
        except (TypeError, ValueError):
            hours = -1
        if hours < MIN_INTERVAL_HOURS or hours > MAX_INTERVAL_HOURS:
            errors.append(f"间隔小时必须在 {MIN_INTERVAL_HOURS}–{MAX_INTERVAL_HOURS} 之间")

    webhook = str(task.get("webhook", "") or "").strip()
    if webhook and not webhook.lower().startswith(("http://", "https://")):
        errors.append("Webhook 必须以 http:// 或 https:// 开头")
    alert_on = str(task.get("alert_on", "fail") or "fail").strip().lower()
    allowed_modes = HEALTH_ALERT_MODES if kind == "health" else ALERT_MODES
    if alert_on not in allowed_modes:
        errors.append(f"告警条件不支持：{alert_on}")

    task_name = str(task.get("task_name", "") or "").strip()
    if not task_name:
        errors.append("缺少计划任务名称")
    elif not _TASK_NAME_RE.match(task_name):
        errors.append("计划任务名称只能包含字母、数字、下划线或连字符")

    variables = task.get("variables") or {}
    if not isinstance(variables, dict):
        errors.append("variables 应为映射")
    else:
        for name, value in variables.items():
            if not isinstance(name, str) or not re.fullmatch(
                r"[A-Za-z_][A-Za-z0-9_]*", name
            ):
                errors.append(f"变量名不合法：{name!r}")
            elif name in ("keyword", "page"):
                errors.append(f"变量名不能是保留字：{name}")
            if not isinstance(value, (str, int, float)):
                errors.append(f"变量 {name} 的值应为字符串")

    storage_state = task.get("storage_state")
    if storage_state is not None and not isinstance(storage_state, str):
        errors.append("storage_state 应为路径字符串")
    return errors


def _has_invalid_day(value: Any) -> bool:
    """检查原始输入里有没有 0、32、abc 这类非法值（normalize 会静默跳过它们）。"""
    if value is None:
        return False
    if isinstance(value, (str, int)):
        items: Sequence[Any] = re.split(r"[,，、\s]+", str(value).strip())
    elif isinstance(value, (list, tuple, set)):
        items = list(value)
    else:
        return True
    for item in items:
        text = str(item).strip()
        if not text:
            continue
        try:
            day = int(text)
        except (TypeError, ValueError):
            return True
        if day < 1 or day > 31:
            return True
    return False


def build_cli_arguments(task: Dict[str, Any]) -> List[str]:
    """把任务字段拼成 CLI 参数（不含 --cli / -m crawler）。

    抓取任务用 ``run``；保活任务只访问一次站点续期登录态；补跑任务读失败清单。
    后两种不带关键词 / 页数 / Webhook，避免生成无意义参数。
    """
    kind = str(task.get("kind") or "crawl").strip().lower()
    if kind not in TASK_KINDS:
        kind = "crawl"
    site_key = str(task.get("site", "")).strip()
    storage_state = str(task.get("storage_state", "") or "").strip()
    out = str(task.get("out", "") or "").strip()
    fmt = str(task.get("format", "both") or "both").strip().lower()

    def with_source(items: List[str]) -> List[str]:
        """带上来源与任务名：运行历史和任务健康面板靠它按任务汇总。"""
        items = list(items) + ["--run-source", "scheduled"]
        name = str(task.get("task_name", "") or "").strip()
        if name:
            items.extend(["--task-name", name])
        return items

    if kind == "health":
        args: List[str] = ["tasks", "--check-system"]
        webhook = str(task.get("webhook", "") or "").strip()
        if webhook:
            args.extend([
                "--webhook", webhook,
                "--alert-on", str(task.get("alert_on", "any") or "any"),
            ])
        return args
    if kind == "refresh":
        args: List[str] = ["refresh", site_key]
        if storage_state:
            args.extend(["--storage-state", storage_state])
        return with_source(args)
    if kind == "retry":
        args = ["retry", site_key]
        if storage_state:
            args.extend(["--storage-state", storage_state])
        if out:
            args.extend(["-o", out])
        if fmt == "mysql":
            args.append("--mysql")
        return with_source(args)

    args = ["run", site_key]
    keyword = str(task.get("keyword", "") or "").strip()
    if keyword:
        args.extend(["--keyword", keyword])
    variables = task.get("variables") or {}
    if isinstance(variables, dict):
        for name, value in variables.items():
            text = str(value or "").strip()
            if text:
                args.extend(["--var", f"{name}={text}"])
    if storage_state:
        args.extend(["--storage-state", storage_state])
    try:
        pages = int(str(task.get("max_pages", 0) or 0))
    except (TypeError, ValueError):
        pages = 0
    if pages > 0:
        args.extend(["--max-pages", str(pages)])
    try:
        concurrency = int(str(task.get("concurrency", 1)).strip())
    except (TypeError, ValueError):
        concurrency = 1
    if concurrency > 1:
        args.extend(["--concurrency", str(min(concurrency, 4))])
    if fmt:
        args.extend(["-f", fmt])
    if out:
        args.extend(["-o", out])
    if bool(task.get("auto_dedupe", True)):
        args.append("--auto-dedupe")
    webhook = str(task.get("webhook", "") or "").strip()
    if webhook:
        args.extend([
            "--webhook", webhook,
            "--alert-on", str(task.get("alert_on", "fail") or "fail"),
        ])
    return with_source(args)


def build_launch(
    task: Dict[str, Any],
    *,
    executable: str,
    frozen: bool,
) -> Tuple[str, str]:
    """返回计划任务要执行的 (程序, 参数字符串)。"""
    args = build_cli_arguments(task)
    if frozen:
        args = ["--cli", *args]
    else:
        args = ["-m", "crawler", *args]
    return str(executable), subprocess.list2cmdline(args)


def _trigger_script(task: Dict[str, Any]) -> str:
    time_text = str(task.get("time", "09:00") or "09:00").strip()
    frequency = str(task.get("frequency", "daily") or "daily").strip().lower()

    if frequency == "weekly":
        days = ",".join(
            _WEEKDAY_TO_PS[str(item).upper()]
            for item in task.get("weekdays") or []
            if str(item).upper() in _WEEKDAY_TO_PS
        )
        return (
            f"$trigger = New-ScheduledTaskTrigger -Weekly "
            f"-DaysOfWeek {days} -At {_ps_quote(time_text)}"
        )

    if frequency == "monthly":
        days = ",".join(
            str(day) for day in normalize_days_of_month(task.get("days_of_month"))
        )
        return (
            f"$trigger = New-ScheduledTaskTrigger -Monthly "
            f"-DaysOfMonth {days} -At {_ps_quote(time_text)}"
        )

    if frequency == "hourly":
        hours = normalize_interval_hours(task.get("interval_hours"))
        hour, minute = (int(part) for part in time_text.split(":"))
        # 先算出今天的时间点；已经过了就按间隔往后续，保证下一次落在间隔边界上
        return (
            f"$anchor = (Get-Date).Date.AddHours({hour}).AddMinutes({minute})\n"
            f"while ($anchor -le (Get-Date)) {{ $anchor = $anchor.AddHours({hours}) }}\n"
            f"$trigger = New-ScheduledTaskTrigger -Once -At $anchor "
            f"-RepetitionInterval (New-TimeSpan -Hours {hours}) "
            f"-RepetitionDuration (New-TimeSpan -Days {HOURLY_REPEAT_DAYS})"
        )

    return f"$trigger = New-ScheduledTaskTrigger -Daily -At {_ps_quote(time_text)}"


def build_script(
    task: Dict[str, Any],
    *,
    executable: str,
    argument: str,
    working_dir: str,
) -> str:
    """生成创建计划任务的 PowerShell 脚本；测试里可直接检查内容。"""
    task_name = _ps_quote(str(task.get("task_name", "")).strip())
    kind = str(task.get("kind") or "crawl").strip().lower()
    kind_label = TASK_KIND_LABELS.get(kind, "抓取")
    description = _ps_quote(
        f"网页爬虫定时任务：{task.get('name', '')}"
        f"（{task.get('site', '')}·{kind_label}）"
    )
    return f"""$ProgressPreference = 'SilentlyContinue'
$ErrorActionPreference = 'Stop'
$action = New-ScheduledTaskAction -Execute {_ps_quote(executable)} -Argument {_ps_quote(argument)} -WorkingDirectory {_ps_quote(working_dir)}
{_trigger_script(task)}
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName {task_name} -Action $action -Trigger $trigger -Settings $settings -Description {description} -Force | Out-Null
"""


def _run_powershell(script: str, timeout: float = 60.0) -> Tuple[bool, str]:
    if sys.platform != "win32":
        return False, "计划任务只支持 Windows"
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            [
                "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-OutputFormat", "Text",
                "-EncodedCommand", encoded,
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=flags,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"无法调用 PowerShell：{exc}"
    output = (proc.stderr or proc.stdout or "").strip()
    if proc.returncode != 0:
        return False, output[-400:] or f"PowerShell 退出码 {proc.returncode}"
    return True, ""


def create_task(
    task: Dict[str, Any],
    *,
    executable: str,
    frozen: bool,
    working_dir: str,
    sites: Dict[str, Any],
) -> Tuple[bool, str]:
    errors = validate_task(task, sites)
    if errors:
        return False, "；".join(errors)
    exe, argument = build_launch(task, executable=executable, frozen=frozen)
    script = build_script(
        task, executable=exe, argument=argument, working_dir=working_dir
    )
    return _run_powershell(script)


def delete_task(task_name: str) -> Tuple[bool, str]:
    name = _ps_quote(str(task_name or "").strip())
    script = f"""$ProgressPreference = 'SilentlyContinue'
$task = Get-ScheduledTask -TaskName {name} -ErrorAction SilentlyContinue
if ($task) {{ Unregister-ScheduledTask -TaskName {name} -Confirm:$false }}
"""
    return _run_powershell(script)


def delete_tasks(task_names: Sequence[str]) -> List[Tuple[str, bool, str]]:
    """批量注销：返回 [(任务名, 是否成功, 错误信息)]；单个失败不影响后面的。"""
    results: List[Tuple[str, bool, str]] = []
    for raw in task_names:
        name = str(raw or "").strip()
        if not name:
            continue
        ok, message = delete_task(name)
        results.append((name, ok, message))
    return results


def task_exists(task_name: str, timeout: float = 20.0) -> bool:
    if sys.platform != "win32":
        return False
    name = _ps_quote(str(task_name or "").strip())
    script = f"""$ProgressPreference = 'SilentlyContinue'
$task = Get-ScheduledTask -TaskName {name} -ErrorAction SilentlyContinue
if ($task) {{ exit 0 }} else {{ exit 1 }}
"""
    ok, _message = _run_powershell(script, timeout=timeout)
    return ok


def list_task_names(timeout: float = 20.0) -> List[str]:
    """列出所有 WebCrawler_ 开头的计划任务名；失败返回空列表。

    只调一次 PowerShell（而不是每个任务查一次），任务健康面板用。
    """
    if sys.platform != "win32":
        return []
    script = f"""$ProgressPreference = 'SilentlyContinue'
Get-ScheduledTask -TaskName '{TASK_PREFIX}*' -ErrorAction SilentlyContinue |
  Select-Object -ExpandProperty TaskName
"""
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            [
                "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                "-OutputFormat", "Text", "-EncodedCommand", encoded,
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=flags,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if proc.returncode != 0:
        return []
    names: List[str] = []
    for line in (proc.stdout or "").splitlines():
        name = line.strip()
        if name.startswith(TASK_PREFIX) and name not in names:
            names.append(name)
    return names
