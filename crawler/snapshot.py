"""变更检测：保存「上一轮看到了什么」，下一轮比较新增与字段变化。

快照不仅存指纹，还存字段值，所以界面/告警能直接显示「哪个字段从什么变成
什么」。值会截断到 300 字符，避免长正文把快照撑爆；只比较新增和变化，
不追踪消失（增量翻页看不到全量，报删除会天天误报）。

文件：
    <输出前缀>.snapshot.json   上一轮基线
    <输出前缀>.changes.json    最近一次比较结果（供界面 / 告警读取）
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SNAPSHOT_VERSION = 2
MAX_ENTRIES = 200_000
MAX_VALUE_CHARS = 300
MAX_REPORT_ITEMS = 200
# 变更历史：每次比较追加一行，超过上限裁剪，界面「历史」列表用
MAX_HISTORY = 100
TRIM_HISTORY_AT = 150
HISTORY_ITEMS = 20


@dataclass
class ChangeItem:
    key: str
    fields: Dict[str, List[str]] = field(default_factory=dict)  # 字段 -> [旧, 新]


@dataclass
class ChangeReport:
    """一轮比较结果；baseline=True 表示第一次运行，只建基线不报变更。"""

    added: int = 0
    changed: int = 0
    baseline: bool = False
    total: int = 0
    added_keys: List[str] = field(default_factory=list)
    changed_items: List[ChangeItem] = field(default_factory=list)

    @property
    def has_change(self) -> bool:
        return self.added > 0 or self.changed > 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "added": self.added,
            "changed": self.changed,
            "baseline": self.baseline,
            "total": self.total,
            "added_keys": list(self.added_keys),
            "changed_items": [
                {"key": item.key, "fields": item.fields}
                for item in self.changed_items
            ],
        }


def snapshot_path(base_path: str | Path) -> Path:
    base = Path(base_path)
    if base.suffix.lower() in (".csv", ".jsonl", ".sqlite3", ".db", ".xlsx"):
        base = base.with_suffix("")
    return base.with_name(f"{base.name}.snapshot.json")


def changes_path(base_path: str | Path) -> Path:
    base = Path(base_path)
    if base.suffix.lower() in (".csv", ".jsonl", ".sqlite3", ".db", ".xlsx"):
        base = base.with_suffix("")
    return base.with_name(f"{base.name}.changes.json")


def history_path(base_path: str | Path) -> Path:
    """变更历史：`<前缀>.changes.history.jsonl`，一行一轮，最新的在最后。"""
    base = Path(base_path)
    if base.suffix.lower() in (".csv", ".jsonl", ".sqlite3", ".db", ".xlsx"):
        base = base.with_suffix("")
    return base.with_name(f"{base.name}.changes.history.jsonl")


def read_change_history(base_path: str | Path, limit: int = 50) -> List[Dict[str, Any]]:
    """读取变更历史，最新的在前；坏行跳过。limit<=0 表示全部。"""
    path = history_path(base_path)
    entries: List[Dict[str, Any]] = []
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
        if isinstance(raw, dict):
            entries.append(raw)
    entries.reverse()
    if limit > 0:
        entries = entries[:limit]
    return entries


def _append_history(
    base_path: str | Path, report: ChangeReport, site_key: str
) -> None:
    """把本轮摘要追加到历史文件；列表字段各截断到 HISTORY_ITEMS 条。"""
    entry = {
        "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "site": site_key,
        "total": report.total,
        "added": report.added,
        "changed": report.changed,
        "baseline": report.baseline,
        "added_keys": list(report.added_keys[:HISTORY_ITEMS]),
        "changed_items": [
            {"key": item.key, "fields": dict(list(item.fields.items())[:5])}
            for item in report.changed_items[:HISTORY_ITEMS]
        ],
    }
    path = history_path(base_path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        _trim_history(path)
    except OSError:
        pass


def _trim_history(path: Path) -> None:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    if len(lines) <= TRIM_HISTORY_AT:
        return
    try:
        path.write_text("\n".join(lines[-MAX_HISTORY:]) + "\n", encoding="utf-8")
    except OSError:
        pass


def item_key(
    item: Dict[str, Any], unique_by: Sequence[str], field_names: Sequence[str]
) -> str:
    """键优先用 unique_by；没配就退回全部字段，保证同一行算同一个键。"""
    names = list(unique_by) or list(field_names)
    return "\u0001".join(str(item.get(name, "")).strip() for name in names)


def _normalize(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        text = " | ".join(str(part) for part in value)
    elif isinstance(value, dict):
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    else:
        text = str(value)
    text = text.replace("\r\n", "\n")
    if len(text) > MAX_VALUE_CHARS:
        text = text[:MAX_VALUE_CHARS] + "…"
    return text


def item_values(item: Dict[str, Any], field_names: Sequence[str]) -> Dict[str, str]:
    return {name: _normalize(item.get(name, "")) for name in field_names}


def item_digest(values: Dict[str, str], field_names: Sequence[str]) -> str:
    payload = json.dumps(
        {name: values.get(name, "") for name in field_names},
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def _load(path: Path) -> Dict[str, Dict[str, Any]]:
    """兼容 v1（纯指纹字符串）与 v2（指纹 + 字段值）。"""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    items = raw.get("items") if isinstance(raw, dict) else None
    if not isinstance(items, dict):
        return {}
    result: Dict[str, Dict[str, Any]] = {}
    for key, value in items.items():
        if not isinstance(key, str):
            continue
        if isinstance(value, str):
            result[key] = {"digest": value, "values": {}}
        elif isinstance(value, dict):
            result[key] = {
                "digest": str(value.get("digest") or ""),
                "values": {
                    str(name): str(raw_value)
                    for name, raw_value in (value.get("values") or {}).items()
                },
            }
    return result


def compare_and_save(
    base_path: str | Path,
    entries: Dict[str, Dict[str, Any]],
    *,
    site_key: str = "",
    field_names: Sequence[str] = (),
    save: bool = True,
) -> ChangeReport:
    """entries: 键 -> 字段值字典；返回新增/变化摘要，并写 changes.json。"""
    path = snapshot_path(base_path)
    previous = _load(path)
    baseline = not previous
    report = ChangeReport(baseline=baseline, total=len(entries))
    names = list(field_names) or sorted(
        {name for values in entries.values() for name in values}
    )
    if baseline:
        if save and entries:
            prepared = {
                key: {
                    "digest": item_digest(values, names),
                    "values": values,
                }
                for key, values in entries.items()
            }
            _write_snapshot(path, prepared, site_key)
        if save:
            _write_report(base_path, report, site_key)
        return report

    current: Dict[str, Dict[str, Any]] = {}
    for key, values in entries.items():
        digest = item_digest(values, names)
        current[key] = {"digest": digest, "values": values}
        old = previous.get(key)
        if old is None:
            continue
        old_digest = old.get("digest") or item_digest(
            old.get("values") or {}, names
        )
        if old_digest == digest:
            continue
        old_values = old.get("values") or {}
        diff: Dict[str, List[str]] = {}
        for name in names:
            before = str(old_values.get(name, ""))
            after = str(values.get(name, ""))
            if before != after:
                diff[name] = [before, after]
        if diff:
            report.changed += 1
            if len(report.changed_items) < MAX_REPORT_ITEMS:
                report.changed_items.append(ChangeItem(key=key, fields=diff))

    report.added = sum(1 for key in entries if key not in previous)
    report.added_keys = [key for key in entries if key not in previous][
        :MAX_REPORT_ITEMS
    ]

    if save and entries:
        merged = dict(previous)
        merged.update(current)
        if len(merged) > MAX_ENTRIES:
            merged = dict(current)
        _write_snapshot(path, merged, site_key)
    if save:
        _write_report(base_path, report, site_key)
    return report


def _write_snapshot(path: Path, entries: Dict[str, Any], site_key: str) -> None:
    payload = {
        "version": SNAPSHOT_VERSION,
        "site": site_key,
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "items": entries,
    }
    _atomic_json(path, payload)


def _write_report(base_path: str | Path, report: ChangeReport, site_key: str) -> None:
    payload = {
        "version": SNAPSHOT_VERSION,
        "site": site_key,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        **report.to_dict(),
    }
    _atomic_json(changes_path(base_path), payload)
    _append_history(base_path, report, site_key)


def _atomic_json(path: Path, payload: Dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=0), encoding="utf-8"
        )
        tmp.replace(path)
    except OSError:
        # 快照失败不能影响抓取结果
        pass


def load_changes(base_path: str | Path) -> Optional[Dict[str, Any]]:
    path = changes_path(base_path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return raw if isinstance(raw, dict) else None


def diff_lines(report: ChangeReport, limit: int = 3) -> List[str]:
    """给告警 / 日志用的简短差异行。"""
    lines = []
    for item in report.changed_items[:limit]:
        for name, (before, after) in list(item.fields.items())[:2]:
            lines.append(f"{name}: {before[:40]} → {after[:40]}")
    return lines
