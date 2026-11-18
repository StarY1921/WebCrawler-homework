"""运行历史：每轮抓取 / 补跑 / 保活都记一条，任务健康面板和 API 都用它。

为什么不只靠日志文件：计划任务跑完窗口就关了，日志留在工作目录里也难以
按任务汇总。这里用一条 JSONL 记录「谁、什么时候、跑了几条、成没成」，
界面和 `crawler tasks` 都能直接读，不依赖 Windows 事件日志。

约束：
* 只追加，超过上限时整份重写保留最近 MAX_RECORDS 条；
* 写失败只影响历史，绝不能影响抓取本身（所有函数吞掉 OSError）；
* 不写 Cookie / 密码 / 响应正文，只留统计量和输出路径。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

HISTORY_NAME = "run-history.jsonl"
MAX_RECORDS = 500
TRIM_AT = 650
SUPPORTED_KINDS = ("run", "retry", "refresh")
SUPPORTED_SOURCES = ("cli", "gui", "scheduled", "api")


def history_path(base_dir: str | Path) -> Path:
    """历史文件位置：<程序目录>/data/run-history.jsonl。"""
    return Path(base_dir) / "data" / HISTORY_NAME


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def record_run(
    base_dir: str | Path,
    *,
    kind: str,
    site: str,
    ok: bool,
    items: int = 0,
    errors: int = 0,
    elapsed: float = 0.0,
    added: int = 0,
    changed: int = 0,
    output: str = "",
    source: str = "cli",
    task: str = "",
    keyword: str = "",
    note: str = "",
) -> Optional[Dict[str, Any]]:
    """追加一条运行记录；返回写入的记录，失败时返回 None。"""
    name = str(kind or "run").strip().lower()
    if name not in SUPPORTED_KINDS:
        name = "run"
    origin = str(source or "cli").strip().lower()
    if origin not in SUPPORTED_SOURCES:
        origin = "cli"
    record: Dict[str, Any] = {
        "at": _now(),
        "kind": name,
        "site": str(site or "").strip()[:60],
        "ok": bool(ok),
        "items": max(0, int(items or 0)),
        "errors": max(0, int(errors or 0)),
        "elapsed": round(max(0.0, float(elapsed or 0.0)), 2),
        "added": max(0, int(added or 0)),
        "changed": max(0, int(changed or 0)),
        "output": str(output or "")[:1000],
        "source": origin,
    }
    if task:
        record["task"] = str(task)[:80]
    if keyword:
        record["keyword"] = str(keyword)[:200]
    if note:
        record["note"] = str(note)[:300]

    path = history_path(base_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        _trim(path)
    except OSError:
        return None
    return record


def read_history(
    base_dir: str | Path,
    *,
    limit: int = 50,
    site: str = "",
    task: str = "",
) -> List[Dict[str, Any]]:
    """读取历史，最新的在前；坏行跳过。"""
    path = history_path(base_dir)
    records: List[Dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    for line in lines:
        text = line.strip()
        if not text:
            continue
        try:
            raw = json.loads(text)
        except ValueError:
            continue
        if not isinstance(raw, dict):
            continue
        raw.setdefault("kind", "run")
        raw.setdefault("ok", False)
        raw.setdefault("source", "cli")
        if site and str(raw.get("site", "")) != site:
            continue
        if task and str(raw.get("task", "")) != task:
            continue
        records.append(raw)
    records.reverse()
    if limit > 0:
        records = records[:limit]
    return records


def last_by_task(base_dir: str | Path) -> Dict[str, Dict[str, Any]]:
    """每个计划任务最近一条记录：task 名 -> 记录。"""
    result: Dict[str, Dict[str, Any]] = {}
    for record in read_history(base_dir, limit=MAX_RECORDS):
        name = str(record.get("task", "") or "")
        if name and name not in result:
            result[name] = record
    return result


def _trim(path: Path) -> None:
    """超过 TRIM_AT 行时重写保留最近 MAX_RECORDS 条，避免文件无限增长。"""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    if len(lines) <= TRIM_AT:
        return
    kept = lines[-MAX_RECORDS:]
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text("\n".join(kept) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
