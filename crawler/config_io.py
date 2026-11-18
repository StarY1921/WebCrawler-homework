"""站点配置导入 / 导出：一个 YAML 文件，备份、换机、分享都靠它。

只处理 ``sites.yaml`` 里的 ``defaults`` 与 ``sites`` 两段，不碰账号、登录态和
抓取结果——那些文件含本机加密数据或抓取内容，不适合随配置迁移。

导入策略：
* 默认按站点 key 合并，同名站点用导入文件覆盖；
* ``--keep-existing`` 只添加新站点，同名跳过；
* ``--replace`` 整体替换 ``sites`` 段（``defaults`` 仍用本机现有的）。

写回前先在临时目录跑一次 ``load_config``，坏配置直接报错、不落盘。
"""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path
from typing import Any, Dict

import yaml

from .config import ConfigError, load_config

EXPORT_HEADER = """# WebCrawler 站点配置导出
# 导出时间：{stamp}
# 用法：crawler config import <本文件> [--keep-existing | --replace]
# 只包含 defaults 与 sites；账号、登录态、抓取结果不在这里。
"""


def _load_doc(path: Path) -> Dict[str, Any]:
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except OSError as exc:
        raise ConfigError(f"读取配置失败：{path}（{exc}）") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML 格式不对：{path}（{exc}）") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"配置文件顶层应为映射：{path}")
    sites = raw.get("sites")
    if sites is None:
        raw["sites"] = {}
    elif not isinstance(sites, dict):
        raise ConfigError(f"sites 应为映射：{path}")
    defaults = raw.get("defaults")
    if defaults is None:
        raw["defaults"] = {}
    elif not isinstance(defaults, dict):
        raise ConfigError(f"defaults 应为映射：{path}")
    return raw


def _dump_doc(doc: Dict[str, Any]) -> str:
    out = {
        "defaults": doc.get("defaults") or {},
        "sites": doc.get("sites") or {},
    }
    return yaml.safe_dump(out, allow_unicode=True, sort_keys=False)


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def export_config(config_path: str | Path, dest: str | Path) -> Dict[str, int]:
    """把当前配置导出到 dest；返回 {"sites": 导出站点数}。"""
    source = Path(config_path)
    doc = _load_doc(source)
    sites = doc.get("sites") or {}
    text = EXPORT_HEADER.format(stamp=time.strftime("%Y-%m-%d %H:%M")) + _dump_doc(doc)
    _atomic_write(Path(dest), text)
    return {"sites": len(sites)}


def import_config(
    config_path: str | Path,
    source: str | Path,
    *,
    replace: bool = False,
    keep_existing: bool = False,
) -> Dict[str, int]:
    """把 source 里的站点合并进 config_path；返回新增 / 覆盖 / 跳过 / 总数。"""
    if replace and keep_existing:
        raise ConfigError("--replace 与 --keep-existing 不能同时使用")
    target_path = Path(config_path)
    target = _load_doc(target_path) if target_path.is_file() else {
        "defaults": {},
        "sites": {},
    }
    incoming = _load_doc(Path(source)).get("sites") or {}
    if not incoming:
        raise ConfigError(f"导入文件里没有 sites：{source}")
    bad_keys = [key for key in incoming if not isinstance(key, str) or not key.strip()]
    if bad_keys:
        raise ConfigError(f"站点 key 不合法：{bad_keys[:3]}")

    existing = dict(target.get("sites") or {})
    added = updated = skipped = 0
    if replace:
        merged = dict(incoming)
        added = len(incoming)
    else:
        merged = dict(existing)
        for key, site in incoming.items():
            if key in merged:
                if keep_existing:
                    skipped += 1
                    continue
                updated += 1
            else:
                added += 1
            merged[key] = site

    candidate = {"defaults": target.get("defaults") or {}, "sites": merged}
    _validate(candidate)
    _atomic_write(target_path, _dump_doc(candidate))
    return {
        "added": added,
        "updated": updated,
        "skipped": skipped,
        "total": len(merged),
    }


def _validate(doc: Dict[str, Any]) -> None:
    """写回前先完整解析一遍，保证坏配置不落盘。"""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "sites.yaml"
        path.write_text(_dump_doc(doc), encoding="utf-8")
        try:
            load_config(path)
        except ConfigError as exc:
            raise ConfigError(f"导入后的配置不合法：{exc}") from exc
