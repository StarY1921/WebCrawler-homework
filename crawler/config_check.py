"""配置静态体检：不联网，只检查容易踩坑的配置组合。

与 ``check`` 的区别：``check`` 会真的抓一页，验证选择器；
``check-config`` 只看 YAML 与本地文件，适合放进 CI 或定时任务，
在整轮抓取开始前发现"登录态文件不在、POST 忘了关 robots、输出撞车"这类问题。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from .config import AppConfig, SiteConfig


@dataclass
class ConfigIssue:
    site: str
    level: str          # warning / error
    message: str


@dataclass
class ConfigReport:
    sites: int = 0
    issues: List[ConfigIssue] = field(default_factory=list)

    @property
    def errors(self) -> List[ConfigIssue]:
        return [item for item in self.issues if item.level == "error"]

    @property
    def warnings(self) -> List[ConfigIssue]:
        return [item for item in self.issues if item.level == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors


def _normalize_output(value: str) -> str:
    return str(value or "").replace("\\", "/").rstrip("/").lower()


def _storage_state_path(site: SiteConfig, base_dir: Path) -> Optional[Path]:
    raw = str(site.storage_state or "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = (base_dir / path).resolve()
    return path


def inspect_config(config: AppConfig, *, base_dir: Optional[Path] = None) -> ConfigReport:
    """逐站点检查；返回结构化报告，调用方决定是否让警告影响退出码。"""
    root = Path(base_dir) if base_dir is not None else Path(config.path).resolve().parent
    report = ConfigReport(sites=len(config.sites))

    outputs: Dict[str, str] = {}
    for key, site in config.sites.items():
        if site.unique_by:
            pass
        else:
            report.issues.append(
                ConfigIssue(
                    key,
                    "warning",
                    "没有配置 unique_by：跨次去重、失败重跑回写都用不了",
                )
            )

        state = _storage_state_path(site, root)
        if state is not None and not state.is_file():
            report.issues.append(
                ConfigIssue(
                    key,
                    "warning",
                    f"storage_state 文件不存在：{state}（先运行 login，或改用绝对路径）",
                )
            )

        if site.request is not None and site.request.is_post and site.respect_robots:
            report.issues.append(
                ConfigIssue(
                    key,
                    "warning",
                    "POST 接口通常被 robots.txt 整体禁止；确认授权后可设 respect_robots: false",
                )
            )

        if site.cursor is not None and not site.cursor.end_path:
            report.issues.append(
                ConfigIssue(
                    key,
                    "warning",
                    "cursor 没有配置 end_path：只能靠空数据 / 游标不前进 / max_pages 停止",
                )
            )

        containers = site.list_rule.all_containers
        if len(set(containers)) != len(containers):
            report.issues.append(
                ConfigIssue(key, "warning", "list 容器有重复选择器，会白跑一遍")
            )
        if len(containers) > 1:
            # 多容器本身不是问题；提醒主容器是第一个即可
            report.issues.append(
                ConfigIssue(
                    key,
                    "info",
                    f"多容器 {len(containers)} 个：{', '.join(containers)}",
                )
            )

        normalized = _normalize_output(site.output)
        if normalized in outputs:
            report.issues.append(
                ConfigIssue(
                    key,
                    "warning",
                    f"输出路径与站点 {outputs[normalized]} 相同：{site.output}",
                )
            )
        else:
            outputs[normalized] = key

        if site.render and site.request is not None and site.request.is_post:
            report.issues.append(
                ConfigIssue(key, "error", "POST 请求不能与 render: true 同时使用")
            )

    return report


def format_report_text(report: ConfigReport) -> str:
    lines = ["=" * 68, f"配置体检     : {report.sites} 个站点"]
    if not report.issues:
        lines.append("结果         : 全部通过（没有警告）")
    else:
        lines.append(
            f"结果         : {len(report.errors)} 个错误 / "
            f"{len(report.warnings)} 个警告"
        )
    lines.append("=" * 68)
    for item in report.issues:
        if item.level == "info":
            continue
        icon = "✗" if item.level == "error" else "!"
        lines.append(f"  {icon} {item.site}: {item.message}")
    if report.ok and not report.warnings:
        pass
    elif report.ok:
        lines.append("-" * 68)
        lines.append("提示         : 警告不影响退出码；加 --strict 可让警告也失败")
    return "\n".join(lines)


def report_json(report: ConfigReport) -> str:
    payload = {
        "sites": report.sites,
        "errors": len(report.errors),
        "warnings": len(report.warnings),
        "issues": [
            {"site": item.site, "level": item.level, "message": item.message}
            for item in report.issues
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)
