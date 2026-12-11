"""命令行入口：run / list / check / retry。

四个命令各有明确用途：

    list   看看配了哪些站点
    check  抓起始页并打印命中条数 + 首条样例，用来验证选择器（最常用）
    run    正式抓取并落盘
    retry  只补跑失败清单里的详情页，按唯一键回写已有输出

把 check 单独做出来，是因为新手 80% 的时间耗在"为什么一条都没抓到"上。
先 check 再 run，比直接跑完看空 CSV 高效得多。
"""

from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import sqlite3
import sys
import threading
import time
import unicodedata
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import __version__
from .account_flow import prepare_account_states
from .account_login import AccountLoginError, LoginNeedsHuman, auto_login
from .accounts import (
    AccountError,
    delete_account,
    import_account,
    list_accounts,
    load_account,
    parse_accounts_file,
    read_import_file,
    set_primary,
    state_path,
)
from .config import AppConfig, ConfigError, ExtractRule, SiteConfig, SitemapRule, load_config
from .config_check import (
    format_report_text as format_config_report,
    inspect_config,
    report_json as config_report_json,
)
from .alerts import ALERT_MODES, AlertError, send_alert, should_alert
from .failures import FailureStore, failure_path
from .fetcher import Fetcher
from .history import record_run
from .login import login_site, login_state_path, state_base_dir, state_cookies, state_summary
from .paths import bundled_root, resolve_config
from .pipeline import Pipeline, with_auto_dedupe
from .quality import format_quality_line
from .retry import merge_outputs, retry_all_failures
from .llm_client import (
    LlmClient, LlmConfig, LlmConfigError, QueryRewriteRequest, apply_field_override,
    build_enricher, get_local_server, rewrite_query, stop_local_server,
)
from .crawl_diagnostics import CrawlDiagnosis
from .runner import CrawlRequest, CrawlRunner, RunEvents
from .selector_check import format_report_text, run_selector_check
from .snapshot import diff_lines
from .storage_mysql import MysqlError

logger = logging.getLogger("crawler")


# ---------------------------------------------------------------------------
# 参数
# ---------------------------------------------------------------------------

# 让 -c/-v 既能写在子命令前，也能写在子命令后。
# default=SUPPRESS 是关键：子命令里没写时不要覆盖顶层的值。
_COMMON_AFTER = dict(default=argparse.SUPPRESS, help=argparse.SUPPRESS)


def _env_int(name: str, default: int) -> int:
    """读取整数环境变量；值非法时回退默认值，不让命令直接崩掉。"""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _parse_vars(pairs: Optional[list[str]]) -> Dict[str, str]:
    """把 --var oid=123 解析成 {"oid": "123"}；格式错误抛 ValueError。"""
    result: Dict[str, str] = {}
    for item in pairs or []:
        name, sep, value = str(item).partition("=")
        name = name.strip()
        if not sep or not name:
            raise ValueError(f"变量格式应为 NAME=VALUE：{item!r}")
        result[name] = value.strip()
    return result


def _add_mysql_args(parser: argparse.ArgumentParser, title: str) -> None:
    """给 run / retry 共用一组 MySQL 连接参数，默认值读环境变量。"""
    group = parser.add_argument_group(title)
    group.add_argument(
        "--mysql-host", default=os.environ.get("CRAWLER_MYSQL_HOST", "127.0.0.1"),
        help="MySQL 地址（默认 127.0.0.1）",
    )
    group.add_argument(
        "--mysql-port", type=int, default=_env_int("CRAWLER_MYSQL_PORT", 3306),
        help="MySQL 端口（默认 3306）",
    )
    group.add_argument(
        "--mysql-user", default=os.environ.get("CRAWLER_MYSQL_USER", "root"),
        help="MySQL 用户名（默认 root）",
    )
    group.add_argument(
        "--mysql-password", default=os.environ.get("CRAWLER_MYSQL_PASSWORD", ""),
        help="MySQL 密码（也可用环境变量 CRAWLER_MYSQL_PASSWORD）",
    )
    group.add_argument(
        "--mysql-database", default=os.environ.get("CRAWLER_MYSQL_DATABASE", "webcrawler"),
        help="数据库名（默认 webcrawler）",
    )
    group.add_argument(
        "--mysql-table", default=os.environ.get("CRAWLER_MYSQL_TABLE", "crawler_items"),
        help="表名（默认 crawler_items）",
    )
    group.add_argument(
        "--mysql-no-create-db", action="store_true",
        help="不自动创建数据库（默认会自动建库）",
    )


def _add_account_args(parser: argparse.ArgumentParser) -> None:
    """run / check / retry / refresh 共用账号保底参数。"""
    parser.add_argument(
        "--account", action="append", metavar="NAME",
        help="指定账号，可重复；第一个是主账号，其余按顺序保底",
    )
    parser.add_argument(
        "--no-auto-login", action="store_true",
        help="登录态失效时不使用保存的账号密码自动登录",
    )
    parser.add_argument(
        "--no-accounts", action="store_true",
        help="忽略账号库，只用 --storage-state / 默认登录态",
    )


def _add_run_source_args(parser: argparse.ArgumentParser) -> None:
    """内部参数：谁触发了这次运行（运行历史 / 任务健康面板用）。"""
    parser.add_argument(
        "--run-source", choices=("cli", "gui", "scheduled", "api"), default="cli",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--task-name", default="", help=argparse.SUPPRESS,
    )


def _add_llm_args(parser: argparse.ArgumentParser) -> None:
    """run 的 LLM 增强参数；连接信息仍走 .env / 环境变量。"""
    group = parser.add_argument_group("LLM 增强（可选，默认关闭）")
    group.add_argument(
        "--llm", action="store_true",
        help="启用站点 YAML 里 llm: 配置的抽取 / 分类 / 打分",
    )
    group.add_argument(
        "--no-llm", action="store_true",
        help="强制关闭 LLM 增强（优先于 --llm 和 .env）",
    )
    group.add_argument(
        "--llm-profile", choices=("cloud", "local"),
        help="切换云端 / 本地模型预设（本地默认 Ollama 11434）",
    )
    group.add_argument(
        "--llm-fields", metavar="NAME[:说明],...",
        help="临时覆盖站点抽取字段，例如 company:公司,salary:薪资",
    )
    group.add_argument(
        "--llm-allow-content", action="store_true",
        help="允许把网页正文发给模型；不写则看 LLM_ALLOW_CONTENT / 站点 llm.allow_content",
    )
    group.add_argument(
        "--llm-expand", action="store_true",
        help="用模型把关键词扩展成多个查询，逐个抓取并合并结果与统计",
    )
    group.add_argument(
        "--llm-expand-max", type=int, default=3, metavar="N",
        help="扩展后最多跑几个查询（含原词，默认 3）",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="crawler",
        description="配置化网页爬虫：YAML 描述站点，支持翻页、详情页、去重、CSV/JSONL 输出。",
    )
    parser.add_argument(
        "-c", "--config", default=None,
        help="站点配置文件（默认 exe 旁的 config/sites.yaml；缺失时自动复制内置配置）",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="输出调试日志")
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )

    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="按站点配置执行一次抓取")
    run.add_argument("site", help="站点 key（sites 下的名字）")
    run.add_argument("-o", "--out", help="输出路径前缀，默认取站点配置里的 output")
    run.add_argument(
        "-f", "--format", choices=("csv", "jsonl", "sqlite", "mysql", "xlsx", "both", "all"),
        default="both",
        help="输出格式（both=csv+jsonl，all=再加 sqlite/xlsx；sqlite / mysql 支持跨次去重）",
    )
    run.add_argument("--max-pages", type=int, help="覆盖站点的 max_pages")
    run.add_argument("--limit", type=int, help="最多写入多少条，到量即停")
    run.add_argument("--keyword", help="关键词，替换 start_urls 里的 {keyword} 占位符")
    run.add_argument(
        "--var", action="append", metavar="NAME=VALUE",
        help="覆盖站点自定义变量，如 --var oid=123（可重复）",
    )
    run.add_argument(
        "--no-cache", action="store_true",
        help="关闭 304 本地缓存（默认开启：重复抓取只传验证器，内容没变就不重下正文）",
    )
    run.add_argument(
        "--auto-dedupe", action="store_true",
        help="有 unique_by 的站点额外写一份 SQLite，跨次运行跳过已抓条目",
    )
    run.add_argument(
        "--sitemap", metavar="URL",
        help="实验：临时改用 sitemap 模式，把它列出的每个网址当一页抽取",
    )
    run.add_argument(
        "--extract", action="store_true",
        help="实验：给每条数据补 _text（正文）与 _markdown 两列，适合喂给大模型",
    )
    run.add_argument("--webhook", help="运行结束发送告警的 Webhook 地址")
    run.add_argument(
        "--alert-on", choices=ALERT_MODES, default="fail",
        help="告警条件：fail=失败或没有新数据，error=有错误，empty=没有新数据，"
        "changed=有新增或内容变化，always=每次，never=从不",
    )
    run.add_argument("--delay", type=float, help="覆盖请求间隔（秒）")
    run.add_argument(
        "--concurrency", type=int, metavar="N",
        help="详情页并发数 1–4（默认 1；列表页始终顺序翻页）",
    )
    run.add_argument("--jitter", type=float, help="覆盖随机抖动上限（秒）")
    run.add_argument(
        "--no-robots", action="store_true",
        help="忽略 robots.txt（仅在你确认有权抓取时使用）",
    )
    run.add_argument("--user-agent", help="覆盖 User-Agent")
    run.add_argument(
        "--storage-state",
        help="登录态 JSON（crawler login 生成）；默认自动使用 data/<站点>.storage.json",
    )
    _add_account_args(run)
    _add_run_source_args(run)
    _add_llm_args(run)
    run.add_argument(
        "--ua-pool", action="append", metavar="UA",
        help="UA 池，可重复；按请求随机切换（与 --user-agent 同时给出时以单个 UA 为准）",
    )
    run.add_argument(
        "--proxy-pool", action="append", metavar="URL",
        help="代理池，可重复；按请求轮换，例如 http://127.0.0.1:7890",
    )

    _add_mysql_args(run, "MySQL 输出（-f mysql 时使用）")

    run.add_argument(
        "--dry-run", action="store_true",
        help="只打印结果、不写文件，用来快速验证选择器（建议配合 --limit）",
    )
    run.add_argument("-c", "--config", **_COMMON_AFTER)
    run.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS)

    listing = sub.add_parser("list", help="列出所有已配置站点")
    listing.add_argument("-c", "--config", **_COMMON_AFTER)
    listing.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS)

    config_check = sub.add_parser(
        "check-config", help="静态体检：不联网检查站点配置与本地文件"
    )
    config_check.add_argument(
        "--strict", action="store_true", help="有警告也返回非零退出码（适合 CI）"
    )
    config_check.add_argument("--json", action="store_true", help="以 JSON 输出")
    config_check.add_argument("-c", "--config", **_COMMON_AFTER)
    config_check.add_argument(
        "-v", "--verbose", action="store_true", default=argparse.SUPPRESS
    )

    check = sub.add_parser("check", help="抓起始页并检查选择器命中情况")
    check.add_argument("site", help="站点 key")
    check.add_argument("--show", type=int, default=3, help="展示前几条样例（默认 3）")
    check.add_argument("--url", help="指定样例页面；仅配置 sitemap 时默认取其中第一个匹配页面")
    check.add_argument("--keyword", help="关键词，替换 start_urls 里的 {keyword}")
    check.add_argument(
        "--var", action="append", metavar="NAME=VALUE",
        help="覆盖站点自定义变量，如 --var oid=123（可重复）",
    )
    check.add_argument("--no-robots", action="store_true", help="忽略 robots.txt")
    check.add_argument("--user-agent", help="覆盖 User-Agent")
    check.add_argument(
        "--storage-state",
        help="登录态 JSON（crawler login 生成）；默认自动使用 data/<站点>.storage.json",
    )
    _add_account_args(check)
    check.add_argument(
        "--ua-pool", action="append", metavar="UA",
        help="UA 池，可重复；按请求随机切换",
    )
    check.add_argument(
        "--proxy-pool", action="append", metavar="URL",
        help="代理池，可重复；按请求轮换",
    )
    check.add_argument("-c", "--config", **_COMMON_AFTER)
    check.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS)

    retry = sub.add_parser("retry", help="只补跑失败清单里的详情页 / 列表页")
    retry.add_argument("site", help="站点 key")
    retry.add_argument("-o", "--out", help="输出路径前缀；默认与上次相同")
    retry.add_argument("--limit", type=int, help="本次最多补跑多少条")
    retry.add_argument("--delay", type=float, help="覆盖请求间隔（秒）")
    retry.add_argument("--no-robots", action="store_true", help="忽略 robots.txt")
    retry.add_argument("--user-agent", help="覆盖 User-Agent")
    retry.add_argument(
        "--storage-state",
        help="登录态 JSON；不填时自动使用 data/<站点>.storage.json",
    )
    _add_account_args(retry)
    _add_run_source_args(retry)
    retry.add_argument(
        "--mysql", action="store_true",
        help="同时把补跑结果写回 MySQL（-f mysql 的任务用）",
    )
    _add_mysql_args(retry, "MySQL 回写（--mysql 时使用）")
    retry.add_argument("-c", "--config", **_COMMON_AFTER)
    retry.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS)

    login = sub.add_parser("login", help="打开浏览器手动登录，保存 Cookie 供后续抓取使用")
    login.add_argument("site", help="站点 key")
    login.add_argument("--url", help="要打开的登录页；默认取首个起始网址或 sitemap 地址")
    login.add_argument(
        "-o", "--out",
        help="登录态保存路径；默认 data/<站点>.storage.json",
    )
    login.add_argument("--timeout", type=float, default=600.0, help="等待登录的最长秒数（默认 600）")
    login.add_argument("-c", "--config", **_COMMON_AFTER)
    login.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS)

    refresh = sub.add_parser("refresh", help="用登录态访问一次站点，刷新 Cookie 并回写")
    refresh.add_argument("site", help="站点 key")
    refresh.add_argument("--url", help="用于保活的地址；默认取首个起始网址或 sitemap 地址")
    refresh.add_argument("--delay", type=float, help="覆盖请求间隔（秒）")
    refresh.add_argument("--no-robots", action="store_true", help="忽略 robots.txt")
    refresh.add_argument("--user-agent", help="覆盖 User-Agent")
    refresh.add_argument(
        "--storage-state",
        help="登录态 JSON；不填时自动使用 data/<站点>.storage.json",
    )
    _add_account_args(refresh)
    _add_run_source_args(refresh)
    refresh.add_argument("-c", "--config", **_COMMON_AFTER)
    refresh.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS)

    cookies = sub.add_parser("cookies", help="查看登录态里的全部 Cookie（默认打码）")
    cookies.add_argument("site", help="站点 key")
    cookies.add_argument(
        "--show-values", action="store_true",
        help="显示明文 Cookie 值（会出现在终端历史里，谨慎使用）",
    )
    cookies.add_argument("--json", action="store_true", help="以 JSON 输出")
    cookies.add_argument(
        "--storage-state",
        help="指定登录态 JSON；默认自动使用 data/<站点>.storage.json",
    )
    cookies.add_argument("-c", "--config", **_COMMON_AFTER)
    cookies.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS)

    accounts = sub.add_parser(
        "accounts", help="账号库：导入 Cookie / 账号密码、设置主账号、自动登录"
    )
    accounts.add_argument(
        "action",
        choices=("list", "import", "remove", "use", "login"),
        help="list=列表，import=导入，remove=删除，use=设为主账号，"
        "login=立即自动登录（遇到验证码可加 --takeover 人工完成）",
    )
    accounts.add_argument("site", help="站点 key")
    accounts.add_argument("name", nargs="?", help="账号名（也可用 --name）")
    accounts.add_argument("--name", dest="name_option", help="账号名")
    accounts.add_argument("--username", help="账号用户名（导入时使用）")
    accounts.add_argument(
        "--password", help="账号密码（不推荐：会进终端历史；建议改用 --password-stdin）"
    )
    accounts.add_argument(
        "--password-stdin", action="store_true", help="从标准输入读一行密码"
    )
    accounts.add_argument(
        "--cookie", help='浏览器里的 Cookie 头，如 "SESSDATA=...; bili_jct=..."'
    )
    accounts.add_argument("--cookie-file", help="从文件读 Cookie 头或 cookies.txt")
    accounts.add_argument(
        "--state-file", help="导入已有的 Playwright storage_state JSON"
    )
    accounts.add_argument("--file", help="批量导入 JSON / CSV（name,username,password,cookie,note）")
    accounts.add_argument("--note", help="备注")
    accounts.add_argument(
        "--primary", action="store_true", help="导入后设为主账号"
    )
    accounts.add_argument(
        "--takeover", action="store_true",
        help="自动登录遇到验证码时打开可见浏览器，由你完成登录后保存登录态",
    )
    accounts.add_argument(
        "--timeout", type=float, default=300.0,
        help="人工接管等待登录的最长秒数（默认 300）",
    )
    accounts.add_argument("-c", "--config", **_COMMON_AFTER)
    accounts.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS)

    tasks = sub.add_parser(
        "tasks", help="定时任务健康：上次运行、条数、失败与是否超期"
    )
    tasks.add_argument("--json", action="store_true", help="以 JSON 输出")
    tasks.add_argument(
        "--check-system", action="store_true",
        help="同时核对 Windows 计划任务是否存在（会调一次 PowerShell）",
    )
    tasks.add_argument("--webhook", help="有异常任务时发一条告警到这个地址")
    tasks.add_argument(
        "--alert-on", default="any",
        choices=("any", "fail", "stale", "missing", "never"),
        help="告警条件：any=任一异常（默认），fail=失败或任务缺失，"
        "stale=超期未运行，missing=计划任务不存在，never=不发",
    )
    tasks.add_argument(
        "--create-task", action="store_true",
        help="把这次巡检注册成每日 Windows 计划任务（需要同时给 --webhook）",
    )
    tasks.add_argument(
        "--task-time", default="09:00", help="巡检任务每天运行时间（默认 09:00）"
    )
    tasks.add_argument(
        "--task-title", default="任务巡检", help="巡检任务显示名称（默认「任务巡检」）"
    )
    tasks.add_argument("-c", "--config", **_COMMON_AFTER)
    tasks.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS)

    api = sub.add_parser(
        "api", help="启动本地 HTTP API（只监听本机，Bearer 令牌鉴权）"
    )
    api.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    api.add_argument("--port", type=int, default=8799, help="监听端口（默认 8799）")
    api.add_argument("--token", default="", help="指定令牌；留空则读取/生成本机令牌文件")
    api.add_argument(
        "--print-token", action="store_true", help="只打印地址与令牌后退出"
    )
    api.add_argument("-c", "--config", **_COMMON_AFTER)
    api.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS)

    config_cmd = sub.add_parser("config", help="站点配置导入 / 导出")
    config_cmd.add_argument(
        "action", choices=("export", "import"), help="export=导出，import=导入"
    )
    config_cmd.add_argument("path", nargs="?", help="导出目标或导入来源（YAML）")
    config_cmd.add_argument(
        "--replace", action="store_true", help="导入时整体替换，而不是按 key 合并"
    )
    config_cmd.add_argument(
        "--keep-existing", action="store_true", help="导入时保留同名站点，只添加新站点"
    )
    config_cmd.add_argument("-c", "--config", **_COMMON_AFTER)
    config_cmd.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS)

    har = sub.add_parser("har", help="从浏览器导出的 HAR 文件生成站点配置（JSON 接口）")
    har.add_argument("file", help="HAR 文件路径（Network 面板右键 Save all as HAR with content）")
    har.add_argument(
        "--filter", default="", help="只保留地址包含该子串的请求，如 api.example.com/list"
    )
    har.add_argument("--limit", type=int, default=10, help="最多列出几个候选（默认 10）")
    har.add_argument("--json", action="store_true", help="以 JSON 输出候选")
    har.add_argument("--write", metavar="KEY", help="把候选写成站点并合并进 sites.yaml")
    har.add_argument("--out", metavar="FILE", help="把候选写成独立的 YAML 站点文件")
    har.add_argument("--index", type=int, default=1, help="选第几个候选（从 1 开始，默认 1）")
    har.add_argument("--pages", type=int, default=1, help="地址带 {page} 时的页数上限")
    har.add_argument(
        "--secrets", action="store_true", help="保留 Cookie / Authorization 请求头"
    )
    har.add_argument("--name", help="站点显示名称")
    har.add_argument("-c", "--config", **_COMMON_AFTER)
    har.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS)

    probe = sub.add_parser(
        "probe", help="用系统浏览器打开页面，捕获 XHR / JSON 接口并生成站点配置"
    )
    probe.add_argument("url", help="要打开的页面地址")
    probe.add_argument(
        "--wait", type=float, default=2.0, help="页面加载后额外等待秒数（默认 2）"
    )
    probe.add_argument(
        "--filter", default="", help="只保留地址包含该子串的请求"
    )
    probe.add_argument("--limit", type=int, default=10, help="最多列出几个候选（默认 10）")
    probe.add_argument("--json", action="store_true", help="以 JSON 输出候选")
    probe.add_argument("--write", metavar="KEY", help="把候选写成站点并合并进 sites.yaml")
    probe.add_argument("--out", metavar="FILE", help="把候选写成独立的 YAML 站点文件")
    probe.add_argument("--index", type=int, default=1, help="选第几个候选（从 1 开始）")
    probe.add_argument("--pages", type=int, default=1, help="地址带 {page} 时的页数上限")
    probe.add_argument(
        "--secrets", action="store_true", help="保留 Cookie / Authorization 请求头"
    )
    probe.add_argument("--name", help="站点显示名称")
    probe.add_argument("-c", "--config", **_COMMON_AFTER)
    probe.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS)

    templates = sub.add_parser(
        "templates",
        help="站点模板市场：列出 / 预览 / 添加 / 导入 / 导出模板，以及离线站点包",
    )
    templates.add_argument(
        "action",
        choices=("list", "show", "add", "import", "export", "import-pack", "export-pack"),
        help="list=列模板，show=看 YAML，add=添加到站点，"
        "import=导入模板文件/URL，export=把现有站点导出成模板，"
        "import-pack=导入离线站点包 zip，export-pack=把站点打成离线站点包",
    )
    templates.add_argument(
        "id", nargs="?",
        help="list=搜索词（可空），show/add=模板 id，import=文件路径或 URL，"
        "export / export-pack=站点 key，import-pack=zip 路径",
    )
    templates.add_argument(
        "path", nargs="?", help="export 的输出文件，或 export-pack 的 zip"
    )
    templates.add_argument("--category", default="", help="按分类过滤（list）")
    templates.add_argument("--json", action="store_true", help="以 JSON 输出（list）")
    templates.add_argument("--key", help="add 时的站点 key，默认用模板 id")
    templates.add_argument(
        "--keep-existing", action="store_true", help="add 时同名站点不覆盖"
    )
    templates.add_argument("--name", help="export / export-pack 时的显示名称")
    templates.add_argument(
        "--fixtures",
        default="",
        help="export-pack 时的样本目录（HTML / JSON）；站点已配置 fixtures 时可省略",
    )
    templates.add_argument("-c", "--config", **_COMMON_AFTER)
    templates.add_argument("-v", "--verbose", action="store_true", default=argparse.SUPPRESS)

    return parser


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def _force_utf8_streams() -> None:
    """把被重定向的 stdout / stderr 切到 UTF-8。

    Windows 下管道 / 重定向时的默认编码是系统代码页（英文系统是 cp1252），
    打印中文或 emoji 会抛 UnicodeEncodeError（GitHub Actions 的 windows runner
    就是这样挂的）。真实控制台在 Python 3.6+ 本来就是 UTF-8（PEP 528），
    所以这里主要影响管道、日志与重定向到文件的场景。
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if not callable(reconfigure):
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            continue


def main(argv: Optional[list[str]] = None) -> int:
    _force_utf8_streams()
    args = build_parser().parse_args(argv)
    verbose = bool(getattr(args, "verbose", False))
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s  %(levelname)-5s  %(message)s",
        datefmt="%H:%M:%S",
    )

    try:
        if args.config:
            config_path = Path(args.config).expanduser()
        else:
            # 打包版首次运行：exe 旁没有 config 时，从内置资源复制一份出来
            base_dir = (
                Path(sys.executable).resolve().parent
                if getattr(sys, "frozen", False)
                else Path.cwd()
            )
            config_path = resolve_config(base_dir, bundled_root())
            print(f"已准备配置文件：{config_path}", file=sys.stderr)
        args.config = str(config_path)
        config = load_config(config_path)
    except FileNotFoundError as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 2
    except ConfigError as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 2

    if args.command == "list":
        return _cmd_list(config)
    if args.command == "check-config":
        return _cmd_check_config(config, args)
    if args.command == "tasks":
        return _cmd_tasks(args)
    if args.command == "api":
        return _cmd_api(args)
    if args.command == "config":
        return _cmd_config(args)
    if args.command == "har":
        return _cmd_har(args)
    if args.command == "probe":
        return _cmd_probe(args)
    if args.command == "templates":
        return _cmd_templates(config, args)

    try:
        site = config.get(args.site)
    except ConfigError as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 2

    try:
        if args.command == "check":
            return _cmd_check(site, args)
        if args.command == "login":
            return _cmd_login(site, args)
        if args.command == "refresh":
            return _cmd_refresh(site, args)
        if args.command == "cookies":
            return _cmd_cookies(site, args)
        if args.command == "accounts":
            return _cmd_accounts(site, args)
        if args.command == "retry":
            return _cmd_retry(site, args)
        return _cmd_run(site, args)
    except KeyboardInterrupt:
        # Pipeline 的每条 flush 保证 Ctrl+C 时已抓数据不会丢
        print("\n已中断：已抓到的数据已经写入磁盘", file=sys.stderr)
        return 130
    except MysqlError as exc:
        print(f"MySQL 写入失败：{exc}", file=sys.stderr)
        print("已抓到的数据仍保存在 CSV / JSONL 中（如果同时启用了这些格式）", file=sys.stderr)
        return 1
    except sqlite3.Error as exc:
        # 锁库 / 磁盘满等写库错误不再伪装成"重复"，直接给出可读提示
        print(f"SQLite 写入失败：{exc}", file=sys.stderr)
        print("已抓到的数据仍保存在 CSV / JSONL 中（如果同时启用了这些格式）", file=sys.stderr)
        return 1


# ---------------------------------------------------------------------------
# list
# ---------------------------------------------------------------------------

def _width(text: str) -> int:
    """终端显示宽度：中文按 2 列算，避免列表表格错位。"""
    return sum(
        2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        for ch in text
    )


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _width(text))


def _cmd_tasks(args: argparse.Namespace) -> int:
    """定时任务健康：配置 + 运行历史，可选核对系统任务与发告警。"""
    from .alerts import AlertError, send_text_alert
    from .scheduler import list_task_names
    from .task_health import (
        build_task_alert,
        format_task_table,
        load_scheduled_tasks,
        should_alert_tasks,
        task_health,
    )

    base_dir = state_base_dir(Path(str(args.config)))
    tasks = load_scheduled_tasks(base_dir)
    webhook = str(getattr(args, "webhook", "") or "").strip()
    mode = str(getattr(args, "alert_on", "any") or "any")

    if getattr(args, "create_task", False):
        if not webhook:
            print(
                "--create-task 需要同时给 --webhook，否则无人值守时看不到巡检结果",
                file=sys.stderr,
            )
            return 2
        from .scheduler import TASK_PREFIX, create_task

        title = str(getattr(args, "task_title", "") or "任务巡检").strip()[:60]
        task_time = str(getattr(args, "task_time", "09:00") or "09:00").strip()
        task = {
            "name": title,
            "site": "",
            "kind": "health",
            "format": "both",
            "frequency": "daily",
            "time": task_time,
            "webhook": webhook,
            "alert_on": mode,
            "task_name": TASK_PREFIX + "health_patrol",
        }
        ok, message = create_task(
            task,
            executable=sys.executable,
            frozen=bool(getattr(sys, "frozen", False)),
            working_dir=str(base_dir),
            sites={},
        )
        if not ok:
            print(f"创建巡检任务失败：{message}", file=sys.stderr)
            return 1
        print(
            f"已创建每日巡检任务：{title}（每天 {task_time}，"
            f"Webhook 告警条件 {mode}）"
        )

    registered = list_task_names() if (
        getattr(args, "check_system", False) or webhook
    ) else None
    rows = task_health(base_dir, tasks=tasks, registered=registered)
    if getattr(args, "json", False):
        print(
            json.dumps(
                {"tasks": rows, "history_file": str(base_dir / "data" / "run-history.jsonl")},
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(format_task_table(rows))
        print()
        print(f"运行历史：{base_dir / 'data' / 'run-history.jsonl'}")
        if registered is None:
            print("提示：加 --check-system 可核对 Windows 计划任务是否还在。")
    if not webhook:
        return 0
    if not should_alert_tasks(rows, mode):
        print("任务健康正常，未发送告警。")
        return 0
    try:
        send_text_alert(
            webhook, "网页爬虫 · 任务健康巡检", build_task_alert(rows)
        )
    except AlertError as exc:
        print(f"告警发送失败：{exc}", file=sys.stderr)
        return 1
    print("已发送任务健康告警。")
    return 0


def _cmd_api(args: argparse.Namespace) -> int:
    """启动本地 HTTP API（前台阻塞，Ctrl+C 停止）。"""
    from .api import ApiServer, load_or_create_token

    base_dir = state_base_dir(Path(str(args.config)))
    token = str(getattr(args, "token", "") or "").strip() or load_or_create_token(
        base_dir
    )
    host = str(getattr(args, "host", "127.0.0.1") or "127.0.0.1")
    port = int(getattr(args, "port", 8799) or 8799)
    if getattr(args, "print_token", False):
        print(f"地址：http://{host}:{port}")
        print(f"令牌：{token}")
        return 0
    if host not in ("127.0.0.1", "localhost", "::1"):
        print(
            f"警告：API 监听 {host}，同一网络的其他设备也能访问；"
            "请确认令牌没有泄露，并只在可信网络使用。",
            file=sys.stderr,
        )
    server = ApiServer(base_dir, Path(str(args.config)), host=host, port=port, token=token)
    print(f"本地 API 已启动：http://{host}:{port}")
    print(f"令牌：{token}")
    print("端点：/health /sites /tasks /history /run /jobs；Ctrl+C 停止。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止本地 API。")
    return 0


def _cmd_config(args: argparse.Namespace) -> int:
    from .config_io import export_config, import_config

    target = str(getattr(args, "path", "") or "").strip()
    if not target:
        print(
            "用法：crawler config export <文件> / crawler config import <文件>",
            file=sys.stderr,
        )
        return 2
    config_path = Path(str(args.config))
    try:
        if args.action == "export":
            summary = export_config(config_path, Path(target))
            print(f"已导出 {summary['sites']} 个站点到：{Path(target)}")
        else:
            summary = import_config(
                config_path,
                Path(target),
                replace=bool(getattr(args, "replace", False)),
                keep_existing=bool(getattr(args, "keep_existing", False)),
            )
            print(
                f"导入完成：新增 {summary['added']}，覆盖 {summary['updated']}，"
                f"跳过 {summary['skipped']}；当前共 {summary['total']} 个站点"
            )
        return 0
    except ConfigError as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"读写失败：{exc}", file=sys.stderr)
        return 1


def _candidates_json(candidates: List[Any]) -> List[Dict[str, Any]]:
    return [
        {
            "url": item.url,
            "method": item.method,
            "status": item.status,
            "container": item.container,
            "fields": list(item.fields),
            "items": item.item_count,
            "request_body": (
                "json"
                if item.request_json is not None
                else ("form" if item.request_form is not None else "")
            ),
        }
        for item in candidates
    ]


def _emit_candidates(candidates: List[Any], args: argparse.Namespace) -> int:
    """打印接口候选；带 --write / --out 时把选中的一条写成站点配置。"""
    from .har import (
        HarError,
        build_site_dict,
        default_key,
        format_candidates,
        write_site,
    )

    needle = str(getattr(args, "filter", "") or "").strip().lower()
    if needle:
        candidates = [item for item in candidates if needle in item.url.lower()]
    limit = max(1, int(getattr(args, "limit", 10) or 10))
    candidates = candidates[:limit]

    if getattr(args, "json", False):
        print(
            json.dumps(
                {"candidates": _candidates_json(candidates)},
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(format_candidates(candidates))

    dest_key = str(getattr(args, "write", "") or "").strip()
    out_path = str(getattr(args, "out", "") or "").strip()
    if not dest_key and not out_path:
        return 0 if candidates else 1
    if not candidates:
        print("没有候选可写，未生成配置。", file=sys.stderr)
        return 1

    index = max(1, min(int(getattr(args, "index", 1) or 1), len(candidates)))
    chosen = candidates[index - 1]
    key = dest_key or default_key(chosen)
    try:
        site = build_site_dict(
            chosen,
            key,
            name=str(getattr(args, "name", "") or ""),
            pages=int(getattr(args, "pages", 1) or 1),
            secrets=bool(getattr(args, "secrets", False)),
        )
        if out_path:
            import yaml

            target = Path(out_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                yaml.safe_dump(
                    {"sites": {key: site}}, allow_unicode=True, sort_keys=False
                ),
                encoding="utf-8",
            )
            print(f"已写入 {target}（站点 {key}）；确认后可用 crawler config import 合并")
        else:
            summary = write_site(Path(str(args.config)), key, site)
            print(
                f"已写入站点 {key}：新增 {summary['added']} / 覆盖 "
                f"{summary['updated']}；当前共 {summary['total']} 个站点"
            )
    except (HarError, ConfigError, OSError) as exc:
        print(f"生成配置失败：{exc}", file=sys.stderr)
        return 1
    return 0


def _cmd_har(args: argparse.Namespace) -> int:
    from .har import HarError, load_har

    try:
        candidates = load_har(
            Path(str(args.file)), secrets=bool(getattr(args, "secrets", False))
        )
    except HarError as exc:
        print(f"HAR 读取失败：{exc}", file=sys.stderr)
        return 1
    if not candidates:
        print(
            "HAR 里没有可用的 JSON 响应：确认导出时勾了「with content」，"
            "且页面确实调用了 JSON 接口。",
            file=sys.stderr,
        )
        return 1
    return _emit_candidates(candidates, args)


def _cmd_probe(args: argparse.Namespace) -> int:
    from .cdp import BrowserError, CDPBrowser
    from .har import analyze_response

    url = str(getattr(args, "url", "") or "").strip()
    if not url.startswith(("http://", "https://")):
        print("probe 需要一个 http(s) 地址", file=sys.stderr)
        return 2
    wait_ms = max(0, int(float(getattr(args, "wait", 2.0) or 0) * 1000))
    try:
        browser = CDPBrowser(headless=True, timeout=30)
        try:
            browser.navigate(
                url,
                wait_until="domcontentloaded",
                timeout=30,
                render_wait=wait_ms,
                capture=True,
            )
            captured = browser.captured_json()
        finally:
            browser.close()
    except BrowserError as exc:
        print(f"打开页面失败：{exc}", file=sys.stderr)
        return 1

    candidates = []
    for item in captured:
        headers = item.get("headers") or {}
        mime = ""
        for name, value in headers.items():
            if str(name).lower() == "content-type":
                mime = str(value)
                break
        candidate = analyze_response(
            str(item.get("url", "")),
            item.get("payload"),
            method=str(item.get("method") or "GET"),
            status=int(item.get("status") or 200),
            headers=headers,
            body_mime=mime,
            body_text=str(item.get("post_data") or ""),
            secrets=bool(getattr(args, "secrets", False)),
            origin="probe",
        )
        if candidate is not None:
            candidates.append(candidate)
    seen: set[tuple[str, str]] = set()
    unique = []
    for item in sorted(candidates, key=lambda row: row.score, reverse=True):
        marker = (item.method, item.url)
        if marker in seen:
            continue
        seen.add(marker)
        unique.append(item)
    if not unique:
        print(
            "没有捕获到 JSON 接口。页面可能还没发请求：试 `--wait 5`；"
            "需要点一下才加载的页面，先用 `har` 导入更稳。",
            file=sys.stderr,
        )
        return 1
    return _emit_candidates(unique, args)


def _cmd_templates(config: AppConfig, args: argparse.Namespace) -> int:
    """站点模板市场：list / show / add / import / export，以及离线站点包。"""
    import yaml

    from .site_pack import SitePackError, export_site_pack, import_site_pack
    from .templates import (
        TemplateError,
        describe_templates_json,
        export_template_file,
        filter_templates,
        format_template_table,
        import_template_source,
        install_template,
        load_templates,
        site_to_template,
        template_to_yaml,
    )

    base_dir = state_base_dir(Path(str(args.config)))
    action = str(args.action)

    if action == "import-pack":
        source = str(args.id or "").strip()
        if not source:
            print("用法：crawler templates import-pack <站点包.zip>", file=sys.stderr)
            return 2
        try:
            summary = import_site_pack(
                Path(str(args.config)),
                source,
                key=str(args.key or ""),
                keep_existing=bool(getattr(args, "keep_existing", False)),
                base_dir=base_dir,
            )
        except SitePackError as exc:
            print(f"导入失败：{exc}", file=sys.stderr)
            return 1
        if summary["skipped"]:
            print(f"站点 {summary['key']} 已存在，未覆盖。")
            return 0
        print(
            f"站点包已导入：{summary['key']}（样本 {summary['files']} 个，"
            f"目录 {summary['fixtures']}）"
        )
        print(f"离线抓取：crawler run {summary['key']}")
        return 0

    if action == "export-pack":
        site_key = str(args.id or "").strip()
        if not site_key:
            print(
                "用法：crawler templates export-pack <站点key> <输出.zip> [--fixtures 目录]",
                file=sys.stderr,
            )
            return 2
        target = Path(str(args.path or f"{site_key}.zip"))
        try:
            path = export_site_pack(
                Path(str(args.config)),
                site_key,
                target,
                fixtures=str(args.fixtures or "") or None,
                name=str(args.name or ""),
            )
        except SitePackError as exc:
            print(f"导出失败：{exc}", file=sys.stderr)
            return 1
        print(f"站点包已导出：{path}")
        print("同学导入：crawler templates import-pack <这个 zip>")
        return 0

    if action == "import":
        source = str(args.id or "").strip()
        if not source:
            print(
                "用法：crawler templates import <模板文件|URL>", file=sys.stderr
            )
            return 2
        try:
            path = import_template_source(base_dir, source)
        except TemplateError as exc:
            print(f"导入失败：{exc}", file=sys.stderr)
            return 1
        print(f"模板已导入：{path}")
        print("查看：crawler templates show <id>；添加：crawler templates add <id>")
        return 0

    if action == "export":
        site_key = str(args.id or "").strip()
        if not site_key:
            print(
                "用法：crawler templates export <站点key> <输出文件>", file=sys.stderr
            )
            return 2
        try:
            config.get(site_key)
        except ConfigError as exc:
            print(f"配置错误：{exc}", file=sys.stderr)
            return 2
        try:
            raw_doc = yaml.safe_load(
                Path(str(args.config)).read_text(encoding="utf-8")
            ) or {}
            raw_site = (raw_doc.get("sites") or {}).get(site_key) or {}
        except (OSError, yaml.YAMLError) as exc:
            print(f"读取配置失败：{exc}", file=sys.stderr)
            return 1
        doc = site_to_template(site_key, raw_site, name=str(args.name or ""))
        target = Path(str(args.path or f"{site_key}.template.yaml"))
        try:
            path = export_template_file(target, doc)
        except (TemplateError, OSError) as exc:
            print(f"导出失败：{exc}", file=sys.stderr)
            return 1
        print(f"模板已导出：{path}")
        return 0

    templates, errors = load_templates(base_dir)
    for message in errors:
        print(f"跳过模板：{message}", file=sys.stderr)

    if action == "list":
        rows = filter_templates(
            templates, query=str(args.id or ""), category=str(args.category or "")
        )
        if args.json:
            print(describe_templates_json(rows))
        else:
            print(format_template_table(rows))
            print()
            print(f"共 {len(rows)} 个模板；添加：crawler templates add <id>")
        return 0

    template_id = str(args.id or "").strip()
    template = next((item for item in templates if item.id == template_id), None)
    if template is None:
        print(
            f"未找到模板 {template_id!r}；运行 crawler templates list 查看可用模板",
            file=sys.stderr,
        )
        return 1

    if action == "show":
        print(f"{template.name}（{template.id}）")
        if template.description:
            print(template.description)
        print(
            f"分类：{template.category} · 需要："
            f"{'、'.join(template.requires) or '无'} · 来源：{template.source}"
        )
        print()
        print(template_to_yaml(template))
        return 0

    # add
    try:
        summary = install_template(
            Path(str(args.config)),
            template,
            key=str(args.key or ""),
            keep_existing=bool(args.keep_existing),
        )
    except (TemplateError, ConfigError, OSError) as exc:
        print(f"添加失败：{exc}", file=sys.stderr)
        return 1
    if summary["skipped"]:
        print(
            f"站点 {summary['key']} 已存在，未覆盖（去掉 --keep-existing 可覆盖）"
        )
        return 0
    print(f"已添加模板 {template.id} → 站点 {summary['key']}")
    hint = " --keyword ..." if template.requires else ""
    print(f"运行：WebCrawler.exe --cli run {summary['key']}{hint}")
    return 0


def _cmd_list(config: AppConfig) -> int:
    print(f"配置文件：{config.path}")
    print(f"共 {len(config.sites)} 个站点\n")

    print(_pad("KEY", 22) + _pad("名称", 38) + _pad("页数", 6) + "起始 URL")
    print("-" * 100)
    for key, site in config.sites.items():
        if site.sitemap is not None:
            urls = site.sitemap.url
        else:
            urls = "、".join(site.start_urls[:2])
            if len(site.start_urls) > 2:
                urls += " …"
        name = site.name + (" · 关键词" if site.needs_keyword else "")
        print(
            _pad(key, 22)
            + _pad(name, 38)
            + _pad(str(site.page_limit), 6)
            + urls
        )

    name = "WebCrawler.exe --cli" if getattr(sys, "frozen", False) else "python -m crawler"
    print(f"\n用法：{name} check <KEY>   # 先验证选择器")
    print(f"      {name} run <KEY>     # 再正式抓取")
    return 0


# ---------------------------------------------------------------------------
# check-config
# ---------------------------------------------------------------------------

def _cmd_check_config(config: AppConfig, args: argparse.Namespace) -> int:
    """静态体检：不联网，检查 YAML 配置组合与登录态文件。"""
    report = inspect_config(
        config, base_dir=state_base_dir(Path(str(config.path)))
    )
    if getattr(args, "json", False):
        print(config_report_json(report))
    else:
        print(format_config_report(report))
    if report.errors:
        return 1
    if getattr(args, "strict", False) and report.warnings:
        return 1
    return 0


# ---------------------------------------------------------------------------
# check
# ---------------------------------------------------------------------------

def _resolve_storage_state(
    site: SiteConfig, args: argparse.Namespace
) -> Optional[str]:
    """登录态优先级：命令行 > 站点配置 > 默认 data/<key>.storage.json。"""
    explicit = getattr(args, "storage_state", None)
    if explicit:
        return str(explicit)
    if site.storage_state:
        return str(site.storage_state)
    config_path = Path(str(getattr(args, "config", "config/sites.yaml")))
    default = login_state_path(state_base_dir(config_path), site.key)
    if default.is_file():
        return str(default)
    return None


def _prepare_run_state(
    site: SiteConfig, args: argparse.Namespace, logger: logging.Logger
) -> tuple[Optional[str], List[str]]:
    """运行前的登录态保底：显式 > 站点配置 > 主账号/备用账号 > 默认 > 匿名。"""
    explicit = getattr(args, "storage_state", None)
    if explicit:
        return str(explicit), []
    if site.storage_state:
        return str(site.storage_state), []
    if getattr(args, "no_accounts", False):
        return _resolve_storage_state(site, args), []

    base_dir = state_base_dir(Path(str(getattr(args, "config", "config/sites.yaml"))))
    requested = getattr(args, "account", None) or []
    states, attempts = prepare_account_states(
        base_dir,
        site,
        requested=requested,
        auto_login_enabled=not getattr(args, "no_auto_login", False),
        logger=logger,
    )
    if states:
        chosen = next(
            (item for item in attempts if item.state == states[0]), None
        )
        if chosen is not None:
            mode = "自动登录" if chosen.auto_logged else "复用登录态"
            logger.info("账号保底：使用 %s（%s）", chosen.name, mode)
        if len(states) > 1:
            logger.info("账号保底：另有 %d 个备用账号可用", len(states) - 1)
        return states[0], states[1:]

    legacy = _resolve_storage_state(site, args)
    if legacy:
        logger.info("账号保底：没有可用账号，使用默认登录态")
        return legacy, []
    if attempts:
        logger.warning("账号保底：所有账号都不可用，按匿名请求继续")
    return None, []


def _cmd_check(site: SiteConfig, args: argparse.Namespace) -> int:
    keyword = str(getattr(args, "keyword", "") or "").strip()
    if site.needs_keyword and not keyword:
        print(
            f"站点 {site.key} 需要关键词：请加 --keyword，例如 --keyword 猫",
            file=sys.stderr,
        )
        return 2
    try:
        variables = _parse_vars(getattr(args, "var", None))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    for name in variables:
        if name not in site.variables:
            print(
                f"提示：站点 {site.key} 没有变量 {name}，--var 不会生效",
                file=sys.stderr,
            )
    logger = logging.getLogger("crawler")
    state, _fallback = _prepare_run_state(site, args, logger)
    report = run_selector_check(
        site,
        url=getattr(args, "url", None),
        keyword=keyword,
        variables=variables,
        storage_state=state,
        show=max(0, int(args.show)),
        respect_robots=False if args.no_robots else None,
        user_agent=args.user_agent,
        user_agents=getattr(args, "ua_pool", None),
        proxies=getattr(args, "proxy_pool", None),
    )
    print(format_report_text(report))
    if report.error:
        return 1
    # 命中 0 条视为失败，方便脚本/CI 判断选择器是否真的可用
    return 0 if report.hits > 0 else 1


# ---------------------------------------------------------------------------
# accounts
# ---------------------------------------------------------------------------

def _read_imported_text(args: argparse.Namespace) -> tuple[str, str]:
    """返回 (cookie_text, state_text)；--cookie-file 自动区分 JSON 与 cookies.txt。"""
    from .accounts import parse_storage_state

    state_text = ""
    cookie_text = str(getattr(args, "cookie", "") or "")
    if getattr(args, "state_file", None):
        state_text = read_import_file(Path(str(args.state_file)))
    if getattr(args, "cookie_file", None):
        text = read_import_file(Path(str(args.cookie_file)))
        if parse_storage_state(text) is not None:
            state_text = state_text or text
        else:
            # cookies.txt 与 Cookie 头都交给解析器自动识别
            cookie_text = cookie_text or text
    return cookie_text, state_text


def _takeover_cli_login(
    site: SiteConfig, args: argparse.Namespace, name: str, base_dir: Path
) -> Dict[str, Any]:
    """CLI 版人工接管：开可见浏览器，回终端按 Enter 表示登录完成。"""
    from .account_login import takeover_login

    rule = site.login
    target = (rule.url if rule is not None else "") or site.entry_url
    print("需要你在浏览器里完成验证码 / 手机验证。")
    print(f"正在打开浏览器窗口：{target}")
    print("完成后回到终端按 Enter；也可以直接按 Ctrl+C 取消。")

    done = threading.Event()
    cancel = threading.Event()

    def ask() -> None:
        try:
            input("登录完成后按 Enter…")
            done.set()
        except EOFError:  # 没有可交互终端（计划任务 / 管道）
            cancel.set()

    threading.Thread(target=ask, daemon=True).start()
    timeout = float(getattr(args, "timeout", 300.0) or 300.0)
    return takeover_login(
        site,
        state_file=state_path(base_dir, site.key, name),
        done_event=done,
        cancel_event=cancel,
        timeout=timeout,
        logger=logging.getLogger("crawler"),
    )


def _cmd_accounts(site: SiteConfig, args: argparse.Namespace) -> int:
    base_dir = state_base_dir(Path(str(args.config)))
    action = str(args.action)

    if action == "list":
        rows = list_accounts(base_dir, site.key)
        if not rows:
            print(f"站点 {site.key} 还没有账号；用 accounts import 导入 Cookie 或账号密码。")
            return 0
        print(f"站点：{site.key}（{site.name}）  账号目录：{base_dir / 'data' / 'accounts' / site.key}")
        print()
        print(f"{'主':<2} {'账号':<18} {'用户名':<20} {'密码':<4} {'Cookie':<6} {'状态'}")
        print("-" * 82)
        for item in rows:
            state = "可用" if item.state_exists and not item.state.get("error") else "未登录"
            if item.state.get("error"):
                state = "损坏"
            print(
                f"{'*' if item.primary else '':<2} {item.name[:18]:<18} "
                f"{item.username[:20]:<20} {'已存' if item.has_password else '-':<4} "
                f"{item.cookies:<6} {state}"
            )
            if item.last_error:
                print(f"   ! {item.last_error[:90]}")
        return 0

    if action == "remove":
        name = str(args.name or args.name_option or "").strip()
        if not name:
            print("需要账号名：accounts remove <站点> <账号名>", file=sys.stderr)
            return 2
        removed = delete_account(base_dir, site.key, name)
        print(f"已删除 {len(removed)} 个文件。" if removed else "账号不存在。")
        return 0 if removed else 1

    if action == "use":
        name = str(args.name or args.name_option or "").strip()
        if not name:
            print("需要账号名：accounts use <站点> <账号名>", file=sys.stderr)
            return 2
        try:
            set_primary(base_dir, site.key, name)
        except AccountError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(f"已把 {name} 设为主账号；run / check / retry 会优先使用。")
        return 0

    if action == "login":
        name = str(args.name or args.name_option or "").strip()
        if not name:
            print("需要账号名：accounts login <站点> <账号名>", file=sys.stderr)
            return 2
        account = load_account(base_dir, site.key, name)
        if account is None:
            print(f"账号不存在：{name}", file=sys.stderr)
            return 1
        username = str(account.get("username") or "")
        password = str(account.get("password") or "")
        if not username or not password:
            print("账号没有保存用户名或密码，无法自动登录；请重新导入。", file=sys.stderr)
            return 2
        if site.login is None:
            print(
                f"站点 {site.key} 没有配置 login 规则；请在 sites.yaml 增加 "
                "login.url / username / password 选择器。",
                file=sys.stderr,
            )
            return 2
        try:
            result = auto_login(
                site,
                username=username,
                password=password,
                state_file=state_path(base_dir, site.key, name),
                logger=logging.getLogger("crawler"),
            )
        except LoginNeedsHuman as exc:
            print(f"需要人工完成验证：{exc}", file=sys.stderr)
            if not getattr(args, "takeover", False):
                print(
                    f"可以加 --takeover 打开浏览器人工完成，"
                    f"或运行：crawler login {site.key}",
                    file=sys.stderr,
                )
                return 1
            try:
                result = _takeover_cli_login(site, args, name, base_dir)
            except (AccountLoginError, OSError) as take_exc:
                print(f"人工接管登录失败：{take_exc}", file=sys.stderr)
                return 1
            print(
                f"登录成功：{result['path']}（{result['cookies']} 条 Cookie，"
                f"已加密保存到账号 {name}）"
            )
            return 0
        except (AccountLoginError, OSError) as exc:
            print(f"自动登录失败：{exc}", file=sys.stderr)
            return 1
        print(f"登录成功：{result['path']}（{result['cookies']} 条 Cookie）")
        return 0

    # import
    if getattr(args, "file", None):
        try:
            text = read_import_file(Path(str(args.file)))
            items = parse_accounts_file(text)
        except AccountError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        if not items:
            print("批量文件里没有可用账号（需要 name/username/password/cookie 列）", file=sys.stderr)
            return 2
        count = 0
        for index, item in enumerate(items):
            try:
                summary = import_account(
                    base_dir,
                    site.key,
                    item.name,
                    username=item.username,
                    password=item.password,
                    note=item.note,
                    url=site.entry_url,
                    cookie_text=item.cookie_text,
                    state_text=item.state_text,
                    make_primary=bool(args.primary and index == 0),
                )
            except AccountError as exc:
                print(f"跳过 {item.name}：{exc}", file=sys.stderr)
                continue
            count += 1
            print(
                f"已导入 {summary['name']}：Cookie {summary['cookies']} 条"
                f"{'，已保存密码' if summary['has_password'] else ''}"
            )
        return 0 if count else 1

    name = str(args.name or args.name_option or "").strip()
    if not name:
        print("需要账号名：accounts import <站点> --name 名字 ...", file=sys.stderr)
        return 2
    cookie_text, state_text = _read_imported_text(args)
    username = str(args.username or "").strip()
    password = str(args.password or "")
    if getattr(args, "password_stdin", False):
        password = sys.stdin.readline().rstrip("\r\n")
    elif username and not password and not cookie_text and not state_text:
        try:
            password = getpass.getpass("密码（输入不回显）：")
        except (EOFError, KeyboardInterrupt):
            password = ""
    if not cookie_text and not state_text and not (username and password):
        print(
            "没有可导入的内容：至少给 --cookie / --state-file，或 --username + 密码",
            file=sys.stderr,
        )
        return 2

    try:
        summary = import_account(
            base_dir,
            site.key,
            name,
            username=username,
            password=password,
            note=str(args.note or ""),
            url=site.entry_url,
            cookie_text=cookie_text,
            state_text=state_text,
            make_primary=bool(args.primary),
        )
    except AccountError as exc:
        print(f"导入失败：{exc}", file=sys.stderr)
        return 2
    print(
        f"已导入账号 {summary['name']}：Cookie {summary['cookies']} 条"
        f"{'，已保存密码' if summary['has_password'] else ''}"
    )
    if summary["cookies"] == 0:
        print("提示：还没有登录态；请运行 accounts login 自动登录，或 crawler login 人工登录。")
    return 0


def _cmd_login(site: SiteConfig, args: argparse.Namespace) -> int:
    """打开可见浏览器，等用户手动登录 / 过验证码后保存 Cookie。"""
    path = (
        Path(str(args.out)).expanduser()
        if getattr(args, "out", None)
        else login_state_path(
            state_base_dir(Path(str(getattr(args, "config", "config/sites.yaml")))),
            site.key,
        )
    )
    target = getattr(args, "url", "") or site.entry_url
    print(f"登录态保存到：{path}")
    print(f"即将打开浏览器：{target}")
    print("请在浏览器窗口里完成登录 / 验证码；完成后回到这里按 Enter。")

    timeout = float(getattr(args, "timeout", 600.0))

    def wait_for_user() -> None:
        holder: Dict[str, Any] = {}

        def ask() -> None:
            try:
                input("登录完成后按 Enter…")
                holder["done"] = True
            except EOFError as exc:  # 没有交互终端
                holder["error"] = exc

        worker = threading.Thread(target=ask, daemon=True)
        worker.start()
        worker.join(max(1.0, timeout))
        if worker.is_alive():
            raise RuntimeError(f"等待登录超过 {timeout:.0f} 秒")
        if holder.get("error") is not None:
            raise RuntimeError("没有可交互的终端，无法等待登录完成")

    try:
        result = login_site(
            site,
            path,
            url=getattr(args, "url", "") or "",
            wait_for_user=wait_for_user,
            timeout=timeout,
            logger=logger,
        )
    except Exception as exc:  # noqa: BLE001 - 浏览器/文件异常都要给出可读提示
        print(f"登录失败：{exc}", file=sys.stderr)
        return 1

    print(f"已保存 {result['cookies']} 条 Cookie。")
    print("之后 run / check 会自动使用这份登录态；过期后重跑 login。")
    return 0


def _cmd_refresh(site: SiteConfig, args: argparse.Namespace) -> int:
    """访问一次站点，把 Set-Cookie 合并回登录态；适合计划任务保活。"""
    logger = logging.getLogger("crawler")
    state, _fallback = _prepare_run_state(site, args, logger)
    if not state:
        print(
            f"站点 {site.key} 没有登录态；先运行 crawler login {site.key}",
            file=sys.stderr,
        )
        return 2
    if args.delay is not None:
        if args.delay < 0:
            print("--delay 不能为负数", file=sys.stderr)
            return 2
        site.delay = args.delay

    target = getattr(args, "url", "") or site.entry_url
    target = target.replace("{keyword}", "").replace("{page}", "1")
    for name, value in (site.variables or {}).items():
        target = target.replace("{" + name + "}", str(value))

    try:
        with Fetcher(
            site,
            respect_robots=False if args.no_robots else None,
            user_agent=args.user_agent,
            storage_state=state,
        ) as fetcher:
            resp = fetcher.get(target)
    except Exception as exc:  # noqa: BLE001 - 网络异常要给出可读提示
        print(f"刷新失败：{exc}", file=sys.stderr)
        return 1

    print(f"刷新完成：HTTP {resp.status}；登录态：{state}")
    _record_history(site, args, kind="refresh", ok=True, note="登录态保活")
    return 0


def _mask_cookie_value(value: Any) -> str:
    text = str(value or "")
    if not text:
        return ""
    if len(text) <= 4:
        return "***"
    return "***" + text[-4:]


def _cookie_expiry_text(value: Any) -> str:
    try:
        if value in (None, "", -1, 0):
            return "会话"
        stamp = float(value)
        if stamp <= 0:
            return "会话"
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(stamp))
    except (TypeError, ValueError, OSError):
        return str(value)


def _cookie_flags(cookie: Dict[str, Any]) -> str:
    flags = []
    if cookie.get("httpOnly"):
        flags.append("HttpOnly")
    if cookie.get("secure"):
        flags.append("Secure")
    same_site = str(cookie.get("sameSite") or "")
    if same_site:
        flags.append(same_site)
    return ",".join(flags)


def _mask_origins(origins: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """localStorage 里常放 token，默认输出也要打码。"""
    masked: List[Dict[str, Any]] = []
    for item in origins:
        entry = dict(item)
        storage = entry.get("localStorage")
        if isinstance(storage, list):
            entry["localStorage"] = [
                {**kv, "value": _mask_cookie_value(kv.get("value"))}
                if isinstance(kv, dict)
                else kv
                for kv in storage
            ]
        masked.append(entry)
    return masked


def _cmd_cookies(site: SiteConfig, args: argparse.Namespace) -> int:
    """读取并打印登录态里的全部 Cookie；默认打码。"""
    state = _resolve_storage_state(site, args)
    if not state:
        print(
            f"站点 {site.key} 没有登录态；先运行 crawler login {site.key}",
            file=sys.stderr,
        )
        return 2
    path = Path(state)
    try:
        cookies, origins = state_cookies(path)
        summary = state_summary(path)
    except ValueError as exc:
        print(f"读取登录态失败：{exc}", file=sys.stderr)
        return 1

    show_values = bool(getattr(args, "show_values", False))
    if show_values:
        print(
            "警告：下面会显示明文 Cookie，注意终端历史和截图泄露",
            file=sys.stderr,
        )

    if getattr(args, "json", False):
        payload = {
            "site": site.key,
            "path": str(path),
            "encrypted": bool(summary.get("encrypted")),
            "cookies": [
                {
                    **cookie,
                    "value": cookie.get("value", "")
                    if show_values
                    else _mask_cookie_value(cookie.get("value", "")),
                }
                for cookie in cookies
            ],
            "origins": origins if show_values else _mask_origins(origins),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"站点      : {site.key}（{site.name}）")
    print(f"登录态    : {path}（{'已加密' if summary.get('encrypted') else '明文'}）")
    print(f"Cookie    : {len(cookies)} 条；localStorage: {len(origins)} 个 origin")
    if not cookies:
        return 0
    header = (
        f"{'#':>3}  {'名称':<22} {'值':<28} {'域':<24} "
        f"{'路径':<8} {'过期':<18} 属性"
    )
    print()
    print(header)
    print("-" * 118)
    for index, cookie in enumerate(cookies, start=1):
        name = str(cookie.get("name", ""))[:22]
        value = (
            str(cookie.get("value", ""))
            if show_values
            else _mask_cookie_value(cookie.get("value", ""))
        )
        print(
            f"{index:>3}  {name:<22} {value[:28]:<28} "
            f"{str(cookie.get('domain', ''))[:24]:<24} "
            f"{str(cookie.get('path', ''))[:8]:<8} "
            f"{_cookie_expiry_text(cookie.get('expires')):<18} "
            f"{_cookie_flags(cookie)}"
        )
    return 0


def _record_history(
    site: SiteConfig,
    args: argparse.Namespace,
    *,
    kind: str,
    ok: bool,
    items: int = 0,
    errors: int = 0,
    elapsed: float = 0.0,
    added: int = 0,
    changed: int = 0,
    note: str = "",
) -> None:
    """写一条运行历史；任何异常都不能影响抓取结果。"""
    try:
        base_dir = state_base_dir(
            Path(str(getattr(args, "config", "config/sites.yaml")))
        )
        record_run(
            base_dir,
            kind=kind,
            site=site.key,
            ok=ok,
            items=items,
            errors=errors,
            elapsed=elapsed,
            added=added,
            changed=changed,
            output=str(getattr(args, "out", "") or site.output),
            source=str(getattr(args, "run_source", "cli") or "cli"),
            task=str(getattr(args, "task_name", "") or ""),
            keyword=str(getattr(args, "keyword", "") or ""),
            note=note,
        )
    except Exception:  # noqa: BLE001 - 历史是附加能力
        logger.debug("写入运行历史失败", exc_info=True)


def _expand_queries(
    config: LlmConfig,
    site: SiteConfig,
    keyword: str,
    max_queries: int,
    *,
    skip: bool = False,
) -> List[str]:
    """把关键词扩展成多个查询；任何失败都退回只用原词。

    这里不负责停本地模型：服务由调用链末尾统一停，方便随后的增强复用。
    """
    base = str(keyword or "").strip()
    limit = max(1, int(max_queries or 1))
    if not base or limit == 1 or skip:
        return [base]
    if config.profile == "cloud" and not config.api_key:
        logger.warning("未配置 LLM_API_KEY，搜索词扩展跳过，只跑原词")
        return [base]
    client: Optional[LlmClient] = None
    try:
        if config.autostart:
            get_local_server(config).ensure_started()
        client = LlmClient(config)
        result = rewrite_query(
            client,
            QueryRewriteRequest(
                query=base,
                context=f"{site.name}（{site.key}）",
                max_queries=limit,
            ),
        )
    except Exception as exc:  # noqa: BLE001 - 扩展失败不能阻止抓取
        logger.warning("搜索词扩展失败，只跑原词：%s", exc)
        return [base]
    finally:
        if client is not None:
            client.close()

    ordered: List[str] = [base]
    seen = {base.lower()}
    for item in (result.queries if result is not None else []):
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
    if len(ordered) > 1:
        logger.info("搜索词扩展：%s", " / ".join(ordered))
    return ordered


def _cmd_run(site: SiteConfig, args: argparse.Namespace) -> int:
    keyword = str(getattr(args, "keyword", "") or "").strip()
    if site.needs_keyword and not keyword:
        print(
            f"站点 {site.key} 需要关键词：请加 --keyword，例如 --keyword 猫",
            file=sys.stderr,
        )
        return 2
    if keyword and not site.needs_keyword:
        print(
            f"提示：站点 {site.key} 的 start_urls 没有 {{keyword}}，--keyword 不会生效",
            file=sys.stderr,
        )
    try:
        variables = _parse_vars(getattr(args, "var", None))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    for name in variables:
        if name not in site.variables:
            print(
                f"提示：站点 {site.key} 没有变量 {name}，--var 不会生效",
                file=sys.stderr,
            )

    # 命令行参数只覆盖这一轮，不写回内存里的站点配置。
    if args.max_pages is not None:
        if args.max_pages < 1:
            print("--max-pages 必须 >= 1", file=sys.stderr)
            return 2

    if args.delay is not None:
        if args.delay < 0:
            print("--delay 不能为负数", file=sys.stderr)
            return 2

    if args.jitter is not None:
        if args.jitter < 0:
            print("--jitter 不能为负数", file=sys.stderr)
            return 2

    if args.limit is not None and args.limit < 1:
        print("--limit 必须 >= 1", file=sys.stderr)
        return 2

    concurrency = args.concurrency or 1
    if concurrency < 1 or concurrency > 4:
        print("--concurrency 必须在 1–4 之间", file=sys.stderr)
        return 2

    if args.no_robots:
        logger.warning("已关闭 robots.txt 检查，请确认你有权抓取该站点")

    # 实验功能（1.38.0）：命令行临时开 sitemap / 正文提取，不用改 YAML
    sitemap_rule = None
    sitemap_url = str(getattr(args, "sitemap", "") or "").strip()
    if sitemap_url:
        try:
            sitemap_rule = SitemapRule.parse(sitemap_url, f"站点 {site.key}.sitemap")
        except ConfigError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        logger.info(
            "sitemap 模式：%s（最多 %d 页，max_pages 在此模式下不生效）",
            sitemap_url, sitemap_rule.max_urls,
        )
    extract_rule = None
    if getattr(args, "extract", False):
        extract_rule = ExtractRule()
        logger.info("正文提取已开启：输出会多出 _text 与 _markdown 两列")

    formats = with_auto_dedupe(
        [args.format], site.unique_by, bool(args.auto_dedupe)
    )
    mysql_options = None
    if "mysql" in formats:
        mysql_options = {
            "host": args.mysql_host,
            "port": args.mysql_port,
            "user": args.mysql_user,
            "password": args.mysql_password,
            "database": args.mysql_database,
            "table": args.mysql_table,
            "create_database": not args.mysql_no_create_db,
        }

    output = args.out or site.output

    def on_item(item: Dict[str, Any], accepted: bool, count: int) -> None:
        if accepted and (count <= 3 or count % 20 == 0):
            logger.info("第 %d 条：%s", count, _preview(item))

    base_dir = state_base_dir(Path(str(args.config)))
    if getattr(args, "llm_fields", ""):
        try:
            site = replace(site)
            apply_field_override(site, args.llm_fields)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
    llm_overrides: Dict[str, str] = {}
    if getattr(args, "no_llm", False):
        llm_overrides["LLM_ENABLED"] = "0"
    elif getattr(args, "llm", False) or getattr(args, "llm_expand", False):
        llm_overrides["LLM_ENABLED"] = "1"
    if getattr(args, "llm_profile", None):
        llm_overrides["LLM_PROFILE"] = str(args.llm_profile)
    if getattr(args, "llm_allow_content", False):
        llm_overrides["LLM_ALLOW_CONTENT"] = "1"
    try:
        llm_config = LlmConfig.from_env(overrides=llm_overrides, base_dir=base_dir)
    except LlmConfigError as exc:
        logger.warning("LLM 配置不可用，本次只用规则：%s", exc)
        llm_config = LlmConfig()

    # 搜索词扩展先于增强器：扩展失败只跑原词，不影响后面的抓取与落盘
    queries = [keyword]
    if getattr(args, "llm_expand", False):
        if getattr(args, "no_llm", False):
            logger.warning("--no-llm 优先，本次忽略 --llm-expand，只跑原词")
        elif site.fixtures:
            logger.warning("离线样本不调用模型，本次只跑原词")
        elif not keyword:
            logger.warning("--llm-expand 需要 --keyword，本次忽略")
        elif not site.needs_keyword:
            logger.warning("站点 %s 的 start_urls 没有 {keyword}，--llm-expand 不会生效", site.key)
        else:
            queries = _expand_queries(
                llm_config,
                site,
                keyword,
                int(getattr(args, "llm_expand_max", 3) or 3),
                skip=not llm_config.enabled,
            )

    try:
        enricher = build_enricher(site, llm_config, keyword=keyword, logger_=logger)
    except Exception as exc:  # noqa: BLE001 - LLM 初始化失败不能阻止抓取
        logger.warning("LLM 初始化失败，本次只用规则：%s", exc)
        enricher = None
    if getattr(args, "llm", False) and enricher is None:
        logger.info(
            "LLM 已请求启用，但站点没有可执行的 llm 配置，或未允许发送网页内容"
        )

    try:
        result = CrawlRunner(
            CrawlRequest(
                site=site,
                output=output,
                formats=formats,
                limit=args.limit,
                keyword=keyword,
                queries=queries,
                variables=variables,
                concurrency=concurrency,
                use_cache=not args.no_cache,
                dry_run=bool(args.dry_run),
                respect_robots=False if args.no_robots else None,
                user_agent=args.user_agent,
                user_agents=args.ua_pool,
                proxies=args.proxy_pool,
                mysql=mysql_options,
                download_base_dir=base_dir,
                max_pages=args.max_pages,
                delay=args.delay,
                jitter=args.jitter,
                sitemap=sitemap_rule,
                extract=extract_rule,
                prepare_storage_state=lambda: _prepare_run_state(site, args, logger),
            ),
            logger=logger,
            events=RunEvents(on_item=on_item),
            enricher=enricher,
        ).run()
    finally:
        if enricher is not None:
            enricher.close()
        stop_local_server()
    stats = result.stats
    pipeline = result.pipeline
    cache_hits = result.cache_hits
    risk = result.risk
    pending_failures = result.pending_failures
    change = result.change

    _print_summary(
        site, stats, pipeline, args,
        cache_hits=cache_hits, risk=risk, pending_failures=pending_failures,
        change=change,
        llm_line=enricher.summary_line() if enricher is not None else "",
        query_count=len(result.queries),
        diagnosis=result.diagnosis,
    )
    if args.webhook and should_alert(args.alert_on, stats):
        outputs = [str(path) for path in pipeline.paths] if pipeline else []
        try:
            note = ""
            if change is not None and not change.baseline and change.has_change:
                detail = diff_lines(change, limit=2)
                if detail:
                    note = "变更明细：\n" + "\n".join(detail)
            send_alert(
                args.webhook, f"{site.key}（{site.name}）", stats, outputs, note=note
            )
        except AlertError as exc:
            logger.warning("告警未发送：%s", exc)
    # Non-zero when nothing was written and at least one page-level error occurred
    if getattr(stats, "aborted", False):
        print(f"警告：{stats.abort_reason}", file=sys.stderr)
    exit_code = 1 if (
        getattr(stats, "aborted", False)
        or (stats.items == 0 and stats.errors > 0)
    ) else 0
    _record_history(
        site,
        args,
        kind="run",
        ok=exit_code == 0,
        items=stats.items,
        errors=stats.errors,
        elapsed=stats.elapsed,
        added=stats.added,
        changed=stats.changed,
        note=(
            "dry-run" if args.dry_run
            else (str(getattr(stats, "abort_reason", ""))[:200] if exit_code else "")
        ),
    )
    return exit_code


def _cmd_retry(site: SiteConfig, args: argparse.Namespace) -> int:
    """补跑失败清单里的详情页与列表页，并按唯一键回写已有输出。"""
    if not site.unique_by:
        print(
            "站点没有配置 unique_by，补跑后无法安全回写；请先在 sites.yaml 里配置",
            file=sys.stderr,
        )
        return 2
    if args.delay is not None:
        if args.delay < 0:
            print("--delay 不能为负数", file=sys.stderr)
            return 2
        site.delay = args.delay

    out = args.out or site.output
    path = failure_path(out)
    print(f"失败清单：{path}")

    store = FailureStore(path, site=site.key, logger=logger)
    try:
        pending = store.count_pending()
        detail_pending = len(store.pending("detail"))
        list_pending = len(store.pending("list"))
        print(
            f"待重跑  ：{detail_pending} 条详情页 + {list_pending} 条列表页"
            f"（清单共 {pending} 条）"
        )
        if pending == 0:
            return 0
        state, fallback_states = _prepare_run_state(site, args, logger)
        with Fetcher(
            site,
            respect_robots=False if args.no_robots else None,
            user_agent=args.user_agent,
            storage_state=state,
            fallback_states=fallback_states,
        ) as fetcher:
            result = retry_all_failures(
                site, fetcher, store, limit=args.limit, logger_=logger
            )
    finally:
        store.close()

    mysql_options = None
    if getattr(args, "mysql", False):
        mysql_options = {
            "host": args.mysql_host,
            "port": args.mysql_port,
            "user": args.mysql_user,
            "password": args.mysql_password,
            "database": args.mysql_database,
            "table": args.mysql_table,
            "create_database": not args.mysql_no_create_db,
        }

    files = merge_outputs(
        out,
        site.field_names,
        site.unique_by,
        result.updates,
        site_key=site.key,
        logger_=logger,
        mysql=mysql_options,
    )
    files += merge_outputs(
        out,
        site.field_names,
        site.unique_by,
        result.new_updates,
        site_key=site.key,
        only_new=True,
        logger_=logger,
        mysql=mysql_options,
    )

    print()
    print("=" * 68)
    print(f"尝试补跑 : {result.attempted}")
    print(f"成功补全 : {result.ok}")
    print(f"新增条目 : {len(result.new_updates)}")
    print(f"仍然失败 : {result.failed}")
    print(f"剩余待跑 : {result.remaining}")
    if files:
        print("更新文件 :")
        for item in files:
            print(f"  - {item}")
    print("=" * 68)
    exit_code = 0 if result.remaining == 0 else 1
    _record_history(
        site,
        args,
        kind="retry",
        ok=exit_code == 0,
        items=result.ok + len(result.new_updates),
        errors=result.failed,
        note=f"剩余 {result.remaining}",
    )
    return exit_code


def _print_summary(
    site: SiteConfig,
    stats: Any,
    pipeline: Optional[Pipeline],
    args: argparse.Namespace,
    cache_hits: int = 0,
    risk: Optional[dict] = None,
    pending_failures: int = 0,
    change: Optional[Any] = None,
    llm_line: str = "",
    query_count: int = 1,
    diagnosis: Optional[CrawlDiagnosis] = None,
) -> None:
    print()
    print("=" * 68)
    print(f"站点         : {site.describe()}")
    if query_count > 1:
        print(f"搜索查询     : {query_count} 个")
    if llm_line:
        print(llm_line)
    print(f"列表页       : {stats.pages}")
    print(f"写入条目     : {stats.items}" + ("（dry-run，未写文件）" if args.dry_run else ""))
    print(f"重复跳过     : {stats.duplicates}")
    print(f"详情页       : {stats.detail_pages}")
    concurrency = int(getattr(args, "concurrency", 0) or 0)
    if concurrency > 1:
        print(f"详情并发     : {concurrency}（列表页仍顺序翻页）")
    print(f"失败次数     : {stats.errors}")
    if diagnosis is not None:
        print(f"采集诊断     : {diagnosis.title} · {diagnosis.detail}")
        if diagnosis.check_selectors:
            print(f"检查规则     : crawler check {site.key}（沿用本轮关键词与变量）")
    print(f"耗时         : {stats.elapsed:.1f}s")
    if stats.skipped_details:
        print(
            f"跳过详情     : {stats.skipped_details} 条"
            "（唯一键已存在，未重复请求）"
        )
    if cache_hits:
        print(f"缓存命中     : {cache_hits} 页（304，未重新下载正文）")
    if risk:
        print(
            f"风控         : {risk['hits']} 次"
            f"（刷新 Cookie {risk['refreshes']} 次）"
            + (f"；最近：{risk['last']}" if risk.get("last") else "")
        )
    if pending_failures:
        name = "WebCrawler.exe --cli" if getattr(sys, "frozen", False) else "python -m crawler"
        print(
            f"失败清单     : {pending_failures} 条待重跑"
            f"（{name} retry {site.key}）"
        )
    downloads = int(getattr(stats, "downloads", 0) or 0)
    download_errors = int(getattr(stats, "download_errors", 0) or 0)
    if downloads or download_errors:
        size = int(getattr(stats, "download_bytes", 0) or 0)
        line = f"附件下载     : {downloads} 个"
        if size:
            line += f"（{size / (1024 * 1024):.2f} MB）"
        if download_errors:
            line += f" · 失败 {download_errors}"
        print(line)
    if getattr(stats, "aborted", False):
        print(f"熔断         : {stats.abort_reason}")
    if change is not None:
        if change.baseline:
            print("变更         : 已建立快照基线（下次运行开始比较）")
        else:
            print(f"变更         : 新增 {change.added} / 变化 {change.changed}")
            for line in diff_lines(change, limit=3):
                print(f"  · {line}")
    if pipeline is not None:
        quality_line = format_quality_line(pipeline.quality)
        if quality_line:
            print(quality_line)
        quality_path = pipeline.quality_report_path()
        if quality_path is not None:
            print(f"质量报告     : {quality_path}")

    if pipeline is not None:
        target = pipeline.mysql_target()
        if target:
            print(f"输出库       : MySQL {target}")
        if pipeline.paths:
            print("输出文件     :")
            for path in pipeline.paths:
                size = path.stat().st_size if path.exists() else 0
                print(f"  - {path}（{size:,} 字节）")
        total = pipeline.total()
        if total is not None:
            print(f"库内累计     : {total} 条（跨次去重后）")
    print("=" * 68)


def _preview(item: Dict[str, Any], width: int = 100) -> str:
    """日志里的单行预览，太长就截断，避免刷屏。"""
    text = json.dumps(item, ensure_ascii=False)
    return text if len(text) <= width else text[:width] + "…"
