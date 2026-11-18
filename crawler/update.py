"""版本清单检查：设置面板与启动自动检查共用。

清单格式（自己放在任意静态地址即可）：

```json
{
  "version": "1.7.0",
  "url": "https://example.com/WebCrawler-setup-1.7.0.exe",
  "notes": "修复了……"
}
```
"""

from __future__ import annotations

import json
import re
from typing import Dict
from urllib.request import Request, urlopen

from . import __version__


def version_key(text: str) -> tuple[int, ...]:
    """把 1.7.0 / v1.7.0-beta 之类的版本号变成可比较的整数元组。"""
    parts = [int(part) for part in re.findall(r"\d+", text)[:4]]
    return tuple(parts) if parts else (0,)


def fetch_manifest(url: str, *, timeout: float = 8.0) -> Dict[str, str]:
    """读取版本清单；网络或 JSON 错误直接抛出，由调用方决定是否提示。"""
    request = Request(url, headers={"User-Agent": f"WebCrawler/{__version__}"})
    with urlopen(request, timeout=timeout) as response:
        raw = json.loads(response.read().decode("utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("版本清单应为 JSON 对象")
    latest = str(raw.get("version", "") or "").strip()
    if not latest:
        raise ValueError("清单里缺少 version 字段")
    return {
        "version": latest,
        "url": str(raw.get("url", "") or "").strip(),
        "notes": str(raw.get("notes", "") or "").strip(),
    }


def describe_manifest(manifest: Dict[str, str], current: str = __version__) -> tuple[bool, str]:
    """返回 (是否有新版本, 可直接显示的一句话)。"""
    latest = manifest["version"]
    newer = version_key(latest) > version_key(current)
    if not newer:
        return False, f"已是最新版本（{current}）"
    message = f"发现新版本 {latest}（当前 {current}）"
    if manifest.get("notes"):
        message += f"\n{manifest['notes']}"
    if manifest.get("url"):
        message += f"\n下载：{manifest['url']}"
    return True, message
