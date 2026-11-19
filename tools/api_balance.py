"""查询 DeepSeek API 余额（1.38.1）。

用法：

    python tools\\api_balance.py               # 表格输出
    python tools\\api_balance.py --json        # 给脚本 / 定时任务用
    python tools\\api_balance.py --key sk-...  # 显式指定 Key
    python tools\\api_balance.py --proxy http://127.0.0.1:7897

Key 的查找顺序（找到就用，不再往下找）：

1. `--key` 参数；
2. 环境变量 `DEEPSEEK_API_KEY`；
3. DSH 凭据文件 `%USERPROFILE%\\.dsh\\.credentials.yaml` 里的 `refs.DEEPSEEK_API_KEY`；
4. 项目自己的 `settings.json` → `llm_api_key`（DPAPI 加密时自动解密）。

只调用官方只读接口 `GET /user/balance`，没有写操作；输出里的 Key 只露前 6 位与后 4 位。

退出码：0 查询成功；1 请求失败（网络 / HTTP 错误）；2 没找到 Key 或参数不合法。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
BALANCE_URL = "https://api.deepseek.com/user/balance"
USER_AGENT = "WebCrawler-api-balance/1.0"
TIMEOUT = 20.0


def mask_key(key: str) -> str:
    """只露头尾，避免日志 / 截图里泄露完整 Key。"""
    text = str(key or "").strip()
    if len(text) <= 12:
        return "***" if text else ""
    return f"{text[:6]}…{text[-4:]}"


def _from_credentials(home: Path) -> str:
    path = home / ".dsh" / ".credentials.yaml"
    if not path.is_file():
        return ""
    try:
        import yaml
    except ImportError:
        return ""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return ""
    refs = data.get("refs") if isinstance(data, dict) else None
    if not isinstance(refs, dict):
        return ""
    return str(refs.get("DEEPSEEK_API_KEY") or "").strip()


def _from_settings(root: Path) -> str:
    """项目里的 LLM 兜底 Key；DPAPI 加密过就解密，失败则按原样尝试。"""
    for name in ("settings.json", "WebCrawler/settings.json"):
        path = root / name
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        key = str(data.get("llm_api_key") or "").strip()
        if not key:
            continue
        try:
            from crawler.secret_store import unprotect

            return unprotect(key).strip()
        except Exception:  # noqa: BLE001 - 解密失败就按明文试一次
            return key
    return ""


def find_key(root: Path, explicit: str = "") -> Tuple[str, str]:
    """返回 (Key, 来源说明)；找不到时返回 ("", "")。"""
    if str(explicit or "").strip():
        return str(explicit).strip(), "--key 参数"
    env = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if env:
        return env, "环境变量 DEEPSEEK_API_KEY"
    key = _from_credentials(Path.home())
    if key:
        return key, "DSH 凭据 refs.DEEPSEEK_API_KEY"
    key = _from_settings(root)
    if key:
        return key, "项目 settings.json llm_api_key"
    return "", ""


def fetch_balance(key: str, proxy: str = "") -> Dict[str, Any]:
    request = urllib.request.Request(
        BALANCE_URL,
        headers={"Authorization": f"Bearer {key}", "User-Agent": USER_AGENT},
    )
    opener = urllib.request.build_opener()
    if proxy:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy, "https": proxy})
        )
    with opener.open(request, timeout=TIMEOUT) as response:
        return json.loads(response.read().decode("utf-8"))


def summarize(info: Dict[str, Any]) -> List[str]:
    """把接口返回整理成一行一条，方便终端阅读。"""
    lines: List[str] = []
    lines.append(f"可用状态：{'可用' if info.get('is_available') else '不可用'}")
    balances = info.get("balance_infos") or []
    if not balances:
        lines.append("余额：接口没有返回 balance_infos")
    for item in balances:
        if not isinstance(item, dict):
            continue
        currency = item.get("currency") or "?"
        total = item.get("total_balance") or "0"
        topped = item.get("topped_up_balance") or "0"
        granted = item.get("granted_balance") or "0"
        lines.append(f"余额：{currency} {total}（充值 {topped} / 赠送 {granted}）")
    return lines


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="查询 DeepSeek API 余额（只读）")
    parser.add_argument("--key", default="", help="显式指定 API Key（默认按优先级自动查找）")
    parser.add_argument("--proxy", default="", help="HTTP 代理，如 http://127.0.0.1:7897")
    parser.add_argument("--json", action="store_true", help="输出 JSON，便于脚本处理")
    parser.add_argument("--timeout", type=float, default=TIMEOUT, help="超时秒数（默认 20）")
    args = parser.parse_args(argv)

    key, source = find_key(ROOT, args.key)
    if not key:
        message = (
            "没有找到 DeepSeek API Key：可以用 --key 指定，或设置环境变量 "
            "DEEPSEEK_API_KEY，或在设置面板填写项目内的 LLM Key"
        )
        if args.json:
            print(json.dumps({"ok": False, "error": message}, ensure_ascii=False))
        else:
            print(message, file=sys.stderr)
        return 2

    try:
        info = fetch_balance(key, args.proxy)
    except urllib.error.HTTPError as exc:
        detail = f"HTTP {exc.code}"
        if exc.code == 401:
            detail += "（Key 无效或已被吊销）"
        elif exc.code == 429:
            detail += "（请求太频繁，稍后再试）"
        elif exc.code >= 500:
            detail += "（服务端错误，稍后再试）"
        message = f"查询余额失败：{detail}"
        if args.json:
            print(json.dumps({"ok": False, "error": message}, ensure_ascii=False))
        else:
            print(message, file=sys.stderr)
        return 1
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        message = f"查询余额失败（网络）：{exc}"
        if args.json:
            print(json.dumps({"ok": False, "error": message}, ensure_ascii=False))
        else:
            print(message, file=sys.stderr)
        return 1
    except ValueError as exc:
        message = f"余额接口返回的不是 JSON：{exc}"
        if args.json:
            print(json.dumps({"ok": False, "error": message}, ensure_ascii=False))
        else:
            print(message, file=sys.stderr)
        return 1

    lines = summarize(info)
    if args.json:
        payload = dict(info)
        payload.update({
            "ok": True,
            "key_masked": mask_key(key),
            "key_source": source,
            "summary": lines,
        })
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print("DeepSeek API 余额")
    print(f"  Key    {mask_key(key)}（{source}）")
    for line in lines:
        print(f"  {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
