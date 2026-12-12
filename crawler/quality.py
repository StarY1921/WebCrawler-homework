"""数据质量报告：每轮统计各字段的填充率，帮你发现"抓到了但内容是空的"。

只统计成功写入的条目，不算重复行；报告写到输出前缀旁
``data/site.quality.json``，命令行摘要里同时给出最低的几个字段。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Sequence


@dataclass
class FieldQuality:
    name: str
    filled: int = 0
    empty: int = 0

    @property
    def total(self) -> int:
        return self.filled + self.empty

    @property
    def rate(self) -> float:
        return (self.filled / self.total) if self.total else 0.0


@dataclass
class QualityTracker:
    field_names: Sequence[str]
    items: int = 0
    fields: Dict[str, FieldQuality] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.field_names = list(self.field_names)
        self.fields = {name: FieldQuality(name) for name in self.field_names}

    def observe(self, item: Dict[str, Any]) -> None:
        self.items += 1
        for name in self.field_names:
            stats = self.fields.setdefault(name, FieldQuality(name))
            if is_empty(item.get(name)):
                stats.empty += 1
            else:
                stats.filled += 1

    def report(self) -> Dict[str, Any]:
        return {
            "items": self.items,
            "fields": [
                {
                    "name": stats.name,
                    "filled": stats.filled,
                    "empty": stats.empty,
                    "rate": round(stats.rate, 4),
                }
                for stats in self.fields.values()
            ],
        }

    def weakest(self, limit: int = 3) -> List[FieldQuality]:
        """填充率最低的字段；只返回确实有过条目的字段。"""
        with_data = [stats for stats in self.fields.values() if stats.total]
        return sorted(with_data, key=lambda stats: stats.rate)[: max(0, limit)]


def is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, dict)):
        return len(value) == 0
    return False


def quality_path(base_path: str | Path) -> Path:
    base = Path(base_path)
    if base.suffix.lower() in (".csv", ".jsonl", ".sqlite3", ".db", ".xlsx"):
        base = base.with_suffix("")
    return base.with_name(f"{base.name}.quality.json")


def write_report(base_path: str | Path, tracker: QualityTracker) -> Path | None:
    """写质量报告；失败只返回 None，不影响抓取结果。"""
    if tracker.items <= 0:
        return None
    path = quality_path(base_path)
    payload = {
        "version": 1,
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "items": tracker.items,
        "fields": tracker.report()["fields"],
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError:
        return None
    return path


def format_quality_line(tracker: QualityTracker) -> str:
    """命令行一行摘要：items + 最低填充率字段。"""
    weak = tracker.weakest(3)
    if not weak:
        return ""
    parts = [f"{stats.name} {stats.rate:.0%}" for stats in weak]
    return f"字段质量     : {tracker.items} 条；最低 {' / '.join(parts)}"
