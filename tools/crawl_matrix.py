"""实测当前预设能爬哪些站点：逐个小样本跑一遍并汇总。

不修改默认输出：全部写到 .tmp/matrix/<key>。
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
OUT = BASE / ".tmp" / "matrix"
PY = str(BASE / ".venv" / "Scripts" / "python.exe")

CASES = [
    ("quotes", ["run", "quotes", "--limit", "3", "--max-pages", "1", "--delay", "0.5"]),
    ("books", ["run", "books", "--limit", "3", "--max-pages", "2", "--delay", "0.5"]),
    ("github_search", ["run", "github_search", "--keyword", "python", "--limit", "2", "--delay", "1.0"]),
    ("stackoverflow_search", ["run", "stackoverflow_search", "--keyword", "python", "--limit", "2", "--delay", "1.0"]),
    ("bilibili_search", ["run", "bilibili_search", "--keyword", "猫", "--limit", "2", "--max-pages", "1", "--delay", "1.2"]),
    ("bilibili_ranking", ["run", "bilibili_ranking", "--limit", "2", "--delay", "1.2"]),
    ("bilibili_popular", ["run", "bilibili_popular", "--limit", "2", "--max-pages", "1", "--delay", "1.2"]),
    ("bilibili_video", ["run", "bilibili_video", "--keyword", "BV1GJ411x7h7", "--limit", "1", "--delay", "1.2"]),
    ("bilibili_related", ["run", "bilibili_related", "--keyword", "BV1GJ411x7h7", "--limit", "2", "--delay", "1.2"]),
    ("bilibili_comments", ["run", "bilibili_comments", "--keyword", "BV1GJ411x7h7", "--limit", "2", "--max-pages", "1", "--delay", "1.2"]),
    ("bilibili_comment_replies", ["run", "bilibili_comment_replies", "--keyword", "318675704769", "--var", "oid=117528072358675", "--limit", "2", "--max-pages", "1", "--delay", "1.2"]),
]


def parse(text: str) -> dict:
    result = {}
    for line in text.splitlines():
        for key, label in (
            ("pages", "列表页"),
            ("items", "写入条目"),
            ("dups", "重复跳过"),
            ("errors", "失败次数"),
        ):
            if label in line and ":" in line:
                try:
                    result[key] = int(line.split(":", 1)[1].strip())
                except ValueError:
                    pass
    return result


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    rows = []
    for key, args in CASES:
        out_base = OUT / key
        cmd = [PY, "-m", "crawler", *args, "-o", str(out_base), "-f", "jsonl"]
        started = time.monotonic()
        proc = subprocess.run(
            cmd, cwd=BASE, capture_output=True, text=True,
            encoding="utf-8", errors="replace", env=env, timeout=180,
        )
        elapsed = time.monotonic() - started
        stats = parse(proc.stdout + proc.stderr)
        sample = ""
        path = out_base.with_suffix(".jsonl")
        if path.is_file() and path.stat().st_size:
            first = path.read_text(encoding="utf-8").splitlines()[0]
            item = json.loads(first)
            sample = " | ".join(
                f"{k}={str(v)[:28]}" for k, v in list(item.items())[:3]
            )
        rows.append(
            {
                "key": key,
                "exit": proc.returncode,
                "elapsed": round(elapsed, 1),
                **stats,
                "sample": sample,
            }
        )
        print(
            f"{key:26} exit={proc.returncode} "
            f"pages={stats.get('pages', '?')} items={stats.get('items', '?')} "
            f"errors={stats.get('errors', '?')} {elapsed:.1f}s"
        )
        if not sample:
            tail = (proc.stderr or proc.stdout).strip().splitlines()[-1:]
            if tail:
                print("   ", tail[0][:160])

    (OUT / "summary.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("\nsummary:", OUT / "summary.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
