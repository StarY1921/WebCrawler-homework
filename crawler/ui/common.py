"""界面共用小工具：数字解析与「用系统程序打开路径」。

从 `app.py` 提取，供 app 与 `ui/panels/*` 共用，避免面板反向依赖 app。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def to_int(text: str, default: int) -> int:
    try:
        return int(str(text).strip())
    except (TypeError, ValueError):
        return default


def to_float(text: str, default: float) -> float:
    try:
        return float(str(text).strip())
    except (TypeError, ValueError):
        return default


def open_path(path: Path) -> None:
    """用系统默认方式打开文件或目录。"""
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


# DeepSeek 兜底解析：单次启动最多调用多少次，避免异常情况反复烧 token
LLM_MAX_CALLS_PER_SESSION = 200


def clip_url(url: str, limit: int = 44) -> str:
    """日志标题行只留最关键的 URL 片段，超长时中间省略。"""
    text = str(url or "")
    if len(text) <= limit:
        return text
    half = limit // 2
    return text[:half] + "…" + text[-(limit - half - 1):]

