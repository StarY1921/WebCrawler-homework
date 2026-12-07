# -*- coding: utf-8 -*-
"""Visual site config editor: create / edit sites.yaml entries via forms."""

from __future__ import annotations

import json
import re
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import Any, Callable, Dict, List, Optional

import yaml

from ..actions import ActionError, actions_to_text, parse_actions
from ..autodetect import Candidate, DetectionResult, detect_from_url
from ..config import ConfigError, load_config
from ..selector_check import run_selector_check
from .theme import (
    ACCENT,
    ACCENT_SOFT,
    BG,
    BORDER,
    CARD,
    CARD_X,
    CARD_Y,
    FAINT,
    FONT,
    FONT_BOLD,
    FONT_CODE,
    FONT_MONO,
    FONT_SMALL,
    GAP,
    INPUT_BG,
    MUTED,
    PAGE_X,
    PAGE_Y,
    TEXT,
    DIALOG_X,
    DIALOG_Y,
    style_window,
)
from .widgets import (
    card,
    ghost_button,
    hairline,
    link_button,
    primary_button,
    scrollbar,
    secondary_button,
    section_label,
    soft_button,
)
from .motion import animate_window
from .check_dialog import SelectorCheckDialog
from .picker import PickerDialog

_KEY_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{0,31}$")

_HEADER_PRESET_OPTIONS = (
    ("默认（无）", "none"),
    ("Chrome 浏览器", "chrome"),
    ("JSON 接口", "api"),
    ("移动端", "mobile"),
)


def _preset_label(value: str) -> str:
    for label, raw in _HEADER_PRESET_OPTIONS:
        if raw == value:
            return label
    return _HEADER_PRESET_OPTIONS[0][0]


def _preset_value(label: str) -> str:
    text = str(label or "").strip()
    for shown, raw in _HEADER_PRESET_OPTIONS:
        if shown == text:
            return raw
    return "none"


# ---------------------------------------------------------------------------
# YAML helpers (pure, testable)
# ---------------------------------------------------------------------------


def load_yaml_doc(config_path: Path) -> Dict[str, Any]:
    path = Path(config_path)
    if not path.is_file():
        return {"defaults": {}, "sites": {}}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError("配置文件顶层必须是映射")
    sites = data.get("sites")
    if sites is None:
        data["sites"] = {}
    elif not isinstance(sites, dict):
        raise ValueError("sites 必须是映射")
    if "defaults" not in data or data["defaults"] is None:
        data["defaults"] = {}
    return data


def write_yaml_doc(config_path: Path, data: Dict[str, Any]) -> None:
    path = Path(config_path)
    out: Dict[str, Any] = {
        "defaults": data.get("defaults") or {},
        "sites": data.get("sites") or {},
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(out, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def validate_site_dict(key: str, site: Dict[str, Any], defaults: Optional[Dict[str, Any]] = None) -> None:
    """Validate one site by writing a temp config and calling load_config."""
    doc = {"defaults": defaults or {}, "sites": {key: site}}
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "sites.yaml"
        write_yaml_doc(path, doc)
        load_config(path)  # raises ConfigError


def upsert_site(
    config_path: Path,
    key: str,
    site: Dict[str, Any],
    *,
    replace: bool = False,
) -> None:
    """Insert or replace a site, validating against the project schema first."""
    if not _KEY_RE.match(key):
        raise ValueError("站点 key 必须以字母开头，只含字母/数字/下划线，最长 32 位")

    data = load_yaml_doc(config_path)
    sites: Dict[str, Any] = data["sites"]
    if key in sites and not replace:
        raise ValueError(f"站点 key 已存在：{key}")
    if key not in sites and replace:
        # allow replace=True for upsert-from-editor when creating
        pass

    validate_site_dict(key, site, data.get("defaults") or {})
    sites[key] = site
    write_yaml_doc(config_path, data)


def append_site_to_yaml(config_path: Path, key: str, site: Dict[str, Any]) -> None:
    """Backward-compatible create-only helper."""
    upsert_site(config_path, key, site, replace=False)


def _replace_from_yaml(raw: Any) -> List[List[str]]:
    """Normalize replace pairs from YAML into editor rows."""
    if isinstance(raw, dict):
        return [[str(old), str(new)] for old, new in raw.items()]
    if isinstance(raw, list):
        pairs: List[List[str]] = []
        for item in raw:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                pairs.append([str(item[0]), str(item[1])])
        return pairs
    return []


def fields_from_yaml(raw: Any) -> List[Dict[str, Any]]:
    """Normalize list/detail fields mapping into editor rows."""
    if not isinstance(raw, dict):
        return []
    rows: List[Dict[str, Any]] = []
    for name, value in raw.items():
        row: Dict[str, Any] = {
            "name": str(name),
            "selector": "",
            "attr": "text",
            "multiple": "0",
            "join": "",
            "regex": "",
            "default": "",
            "replace": [],
        }
        if isinstance(value, str):
            row["selector"] = value
        elif isinstance(value, dict):
            row["selector"] = str(
                value.get("path") or value.get("selector") or ""
            )
            row["attr"] = str(value.get("attr") or "text")
            row["multiple"] = "1" if value.get("multiple") else "0"
            row["join"] = "" if value.get("join") is None else str(value.get("join"))
            row["regex"] = "" if value.get("regex") is None else str(value.get("regex"))
            default_raw = value.get("default")
            row["default"] = "" if default_raw is None else str(default_raw)
            row["replace"] = _replace_from_yaml(value.get("replace"))
        rows.append(row)
    return rows


def fields_to_yaml(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Convert HTML editor rows back to YAML fields mapping."""
    out: Dict[str, Any] = {}
    for row in rows:
        name = (row.get("name") or "").strip()
        selector = (row.get("selector") or "").strip()
        if not name or not selector:
            continue
        attr = (row.get("attr") or "text").strip() or "text"
        multiple = row.get("multiple") in ("1", "true", "True", True)
        join = row.get("join")
        regex = (row.get("regex") or "").strip()
        default = row.get("default") or ""
        replace = [
            [str(pair[0]), str(pair[1])]
            for pair in (row.get("replace") or [])
            if isinstance(pair, (list, tuple)) and len(pair) == 2
        ]

        simple = (
            attr == "text"
            and not multiple
            and not regex
            and default == ""
            and not replace
            and (join is None or join == "")
        )
        if simple:
            out[name] = selector
            continue

        item: Dict[str, Any] = {"selector": selector}
        if attr != "text":
            item["attr"] = attr
        if multiple:
            item["multiple"] = True
            if join not in (None, ""):
                item["join"] = join
        if regex:
            item["regex"] = regex
        if default != "":
            item["default"] = default
        if replace:
            item["replace"] = replace
        out[name] = item
    return out


def json_fields_to_yaml(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Convert editor rows to JSON-source fields (path/regex/default/replace)."""
    out: Dict[str, Any] = {}
    for row in rows:
        name = (row.get("name") or "").strip()
        path = (row.get("selector") or "").strip()
        if not name or not path:
            continue
        regex = (row.get("regex") or "").strip()
        default = row.get("default") or ""
        replace = [
            [str(pair[0]), str(pair[1])]
            for pair in (row.get("replace") or [])
            if isinstance(pair, (list, tuple)) and len(pair) == 2
        ]
        if not regex and default == "" and not replace:
            out[name] = path
            continue
        item: Dict[str, Any] = {"path": path}
        if regex:
            item["regex"] = regex
        if default != "":
            item["default"] = default
        if replace:
            item["replace"] = replace
        out[name] = item
    return out


_FORM_OWNED_KEYS = frozenset(
    {
        "name",
        "start_urls",
        "list",
        "next",
        "detail",
        "unique_by",
        "max_pages",
        "delay",
        "jitter",
        "timeout",
        "retries",
        "respect_robots",
        "output",
        "encoding",
        "render",
        "wait_selector",
        "render_wait",
        "actions",
        "detail_actions",
        "header_preset",
        "strict_delay",
        "include_frames",
        "include_shadow",
        "max_consecutive_errors",
        "download",
    }
)


def _advanced_site_dict(values: Dict[str, Any]) -> Dict[str, Any]:
    """表单里的 1.35.0 高级项（请求头预设 / 熔断 / iframe / 附件下载）。"""
    out: Dict[str, Any] = {}
    preset = str(values.get("header_preset") or "none").strip().lower()
    if preset and preset != "none":
        out["header_preset"] = preset
    if values.get("strict_delay"):
        out["strict_delay"] = True
    if values.get("include_frames"):
        out["include_frames"] = True
    if values.get("include_shadow"):
        out["include_shadow"] = True
    try:
        limit = int(values.get("max_consecutive_errors") or 8)
    except (TypeError, ValueError):
        limit = 8
    if limit != 8:
        out["max_consecutive_errors"] = max(1, limit)

    url_from = str(values.get("download_url_from") or "").strip()
    if url_from:
        download: Dict[str, Any] = {"url_from": url_from}
        directory = str(values.get("download_dir") or "").strip()
        if directory:
            download["dir"] = directory
        name = str(values.get("download_name") or "").strip()
        if name:
            download["name"] = name
        ext = str(values.get("download_ext") or "").strip()
        if ext:
            download["ext"] = ext
        try:
            kb = int(values.get("download_max_kb") or 0)
        except (TypeError, ValueError):
            kb = 0
        if kb > 0:
            download["max_size"] = kb * 1024
        try:
            workers = int(values.get("download_concurrency") or 1)
        except (TypeError, ValueError):
            workers = 1
        if 1 < workers <= 4:
            download["concurrency"] = workers
        out["download"] = download
    return out


def site_dict_from_form(
    values: Dict[str, Any], base: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """Build a sites.<key> mapping from flat form values + field row lists.

    base 是编辑前的原始站点字典：表单没有覆盖的高级键（headers、user_agent、
    wait_until、storage_state 等）会原样保留，避免「打开编辑器再保存」把
    手工配置悄悄丢掉。
    """
    source = str(values.get("source") or "html").strip().lower()
    if source not in ("html", "json"):
        raise ValueError(f"数据源只能是 html 或 json，当前是 {source!r}")

    start_urls_raw = values.get("start_urls") or ""
    if isinstance(start_urls_raw, str):
        urls = [u.strip() for u in re.split(r"[\n,]+", start_urls_raw) if u.strip()]
    else:
        urls = list(start_urls_raw)

    if source == "json":
        list_fields = json_fields_to_yaml(values.get("list_fields") or [])
    else:
        list_fields = fields_to_yaml(values.get("list_fields") or [])
    if not list_fields:
        raise ValueError("至少需要一个列表字段")

    container = (values.get("container") or "").strip()
    extra_raw = str(values.get("containers") or "").strip()
    max_pages = int(values.get("max_pages") or 1)
    if not container:
        raise ValueError(
            "数组点路径不能为空" if source == "json" else "列表容器选择器不能为空"
        )
    if not urls and not (base and base.get("sitemap")):
        raise ValueError("至少填写一个起始 URL")

    extra_containers = [
        part.strip()
        for part in re.split(r"[,，\n]+", extra_raw)
        if part.strip()
    ]
    if len(extra_containers) > 7:
        raise ValueError("额外容器最多 7 个（总容器上限 8 个）")
    if extra_containers:
        list_rule: Dict[str, Any] = {
            "containers": [container, *extra_containers],
            "fields": list_fields,
        }
    else:
        list_rule = {"container": container, "fields": list_fields}

    site: Dict[str, Any] = {
        "name": values.get("name") or values.get("key"),
        "start_urls": urls,
        "list": list_rule,
        "max_pages": max_pages,
        "delay": float(values.get("delay") or 1.0),
        "jitter": float(values.get("jitter") or 0.0),
        "timeout": float(values.get("timeout") or 20.0),
        "retries": int(values.get("retries") or 0),
        "respect_robots": bool(values.get("respect_robots", True)),
        "output": (values.get("output") or f"data/{values.get('key')}").strip(),
    }

    unique_raw = (values.get("unique_by") or "").strip()
    if unique_raw:
        site["unique_by"] = [
            p.strip() for p in re.split(r"[,，\s]+", unique_raw) if p.strip()
        ]

    encoding = (values.get("encoding") or "").strip()
    if encoding:
        site["encoding"] = encoding

    if source == "json":
        uses_template = any("{page}" in url for url in urls) or (
            bool(base)
            and "{page}" in json.dumps(
                base.get("request") or {}, ensure_ascii=False
            )
        )
        has_cursor = bool(base and isinstance(base.get("cursor"), dict))
        actions_text = str(values.get("actions") or "").strip()
        detail_actions_text = str(values.get("detail_actions") or "").strip()
        if actions_text or detail_actions_text:
            raise ValueError("JSON 接口源没有页面可点，不能配置页面动作")
        if max_pages > 1 and not (uses_template or has_cursor):
            raise ValueError(
                "JSON 接口源要翻多页，请在网址里使用 {page}，"
                "或先在 YAML 里配置 cursor 游标"
            )
        site["source"] = "json"
        site["max_pages"] = max_pages
        site.update(_advanced_site_dict(values))
        # JSON 源没有 next / detail / 浏览器渲染；cursor 属于高级键，保留
        if base:
            for raw_key, raw_value in base.items():
                if raw_key not in _FORM_OWNED_KEYS and raw_key not in (
                    "source", "next", "detail", "render", "wait_selector", "render_wait"
                ):
                    site[raw_key] = raw_value
        return site

    next_sel = (values.get("next_selector") or "").strip()
    next_attr = (values.get("next_attr") or "href").strip() or "href"
    if max_pages > 1:
        if not next_sel:
            raise ValueError("页数上限 > 1 时必须填写「下一页」选择器")
        site["next"] = {"selector": next_sel, "attr": next_attr}
    elif next_sel:
        site["next"] = {"selector": next_sel, "attr": next_attr}

    detail_fields = fields_to_yaml(values.get("detail_fields") or [])
    url_from = (values.get("detail_url_from") or "").strip()
    if detail_fields or url_from:
        if not url_from:
            raise ValueError("配置了详情字段时必须填写 url_from（列表里的链接字段名）")
        if not detail_fields:
            raise ValueError("填写了 url_from 时至少需要一个详情字段")
        site["detail"] = {"url_from": url_from, "fields": detail_fields}

    if values.get("render"):
        site["render"] = True
        wait_sel = (values.get("wait_selector") or "").strip()
        if wait_sel:
            site["wait_selector"] = wait_sel
        render_wait = int(values.get("render_wait") or 0)
        if render_wait:
            site["render_wait"] = render_wait

    actions_text = str(values.get("actions") or "").strip()
    detail_actions_text = str(values.get("detail_actions") or "").strip()
    if actions_text or detail_actions_text:
        # 页面动作靠浏览器执行，勾不勾「JS 渲染」都按需要打开
        site["render"] = True
        if actions_text:
            site["actions"] = [
                line.strip() for line in actions_text.splitlines() if line.strip()
            ]
        if detail_actions_text:
            site["detail_actions"] = [
                line.strip() for line in detail_actions_text.splitlines() if line.strip()
            ]

    site.update(_advanced_site_dict(values))

    if base:
        for raw_key, raw_value in base.items():
            if raw_key not in _FORM_OWNED_KEYS and raw_key != "cursor":
                site[raw_key] = raw_value

    return site


def form_values_from_site(key: str, raw: Dict[str, Any]) -> Dict[str, Any]:
    """Load YAML site mapping into form-friendly values."""
    start = raw.get("start_urls") or []
    if isinstance(start, str):
        start_text = start
    else:
        start_text = "\n".join(str(u) for u in start)

    list_rule = raw.get("list") or {}
    next_rule = raw.get("next") or {}
    detail = raw.get("detail") or {}
    unique = raw.get("unique_by") or []

    raw_containers = [
        str(item)
        for item in (
            (list_rule.get("containers") if isinstance(list_rule, dict) else None)
            or []
        )
    ]
    primary_container = str(
        (list_rule.get("container") if isinstance(list_rule, dict) else "") or ""
    )
    if not primary_container and raw_containers:
        primary_container = raw_containers[0]
        raw_containers = raw_containers[1:]

    return {
        "key": key,
        "name": str(raw.get("name") or key),
        "source": str(raw.get("source") or "html").strip().lower(),
        "start_urls": start_text,
        "container": primary_container,
        "containers": ", ".join(raw_containers),
        "list_fields": fields_from_yaml(
            list_rule.get("fields") if isinstance(list_rule, dict) else {}
        ),
        "next_selector": str((next_rule.get("selector") if isinstance(next_rule, dict) else "") or ""),
        "next_attr": str((next_rule.get("attr") if isinstance(next_rule, dict) else "") or "href"),
        "detail_url_from": str((detail.get("url_from") if isinstance(detail, dict) else "") or ""),
        "detail_fields": fields_from_yaml(
            detail.get("fields") if isinstance(detail, dict) else {}
        ),
        "unique_by": ", ".join(str(x) for x in unique) if isinstance(unique, list) else str(unique or ""),
        "max_pages": str(raw.get("max_pages", 1)),
        "delay": str(raw.get("delay", 1.0)),
        "jitter": str(raw.get("jitter", 0.3)),
        "timeout": str(raw.get("timeout", 20)),
        "retries": str(raw.get("retries", 2)),
        "respect_robots": bool(raw.get("respect_robots", True)),
        "output": str(raw.get("output") or f"data/{key}"),
        "encoding": str(raw.get("encoding") or ""),
        "render": bool(raw.get("render", False)),
        "wait_selector": str(raw.get("wait_selector") or ""),
        "render_wait": str(raw.get("render_wait", 0)),
        "actions": _actions_text(raw.get("actions")),
        "detail_actions": _actions_text(raw.get("detail_actions")),
        "header_preset": str(raw.get("header_preset") or "none"),
        "strict_delay": bool(raw.get("strict_delay", False)),
        "include_frames": bool(raw.get("include_frames", False)),
        "include_shadow": bool(raw.get("include_shadow", False)),
        "max_consecutive_errors": str(raw.get("max_consecutive_errors", 8)),
        "download_url_from": str(
            (raw.get("download") or {}).get("url_from") or ""
        )
        if isinstance(raw.get("download"), dict)
        else "",
        "download_dir": str(
            (raw.get("download") or {}).get("dir") or "data/files"
        )
        if isinstance(raw.get("download"), dict)
        else "data/files",
        "download_name": str(
            (raw.get("download") or {}).get("name") or ""
        )
        if isinstance(raw.get("download"), dict)
        else "",
        "download_ext": str(
            (raw.get("download") or {}).get("ext") or ""
        )
        if isinstance(raw.get("download"), dict)
        else "",
        "download_max_kb": str(
            int((raw.get("download") or {}).get("max_size") or 20 * 1024 * 1024) // 1024
        )
        if isinstance(raw.get("download"), dict)
        else "20480",
        "download_concurrency": str(
            (raw.get("download") or {}).get("concurrency") or 1
        )
        if isinstance(raw.get("download"), dict)
        else "1",
    }


def _actions_text(raw: Any) -> str:
    """把 YAML 里的动作（字符串或映射）统一转成多行文本，供表单回填。"""
    if not raw:
        return ""
    try:
        return actions_to_text(parse_actions(raw))
    except ActionError:
        # 写错的动作原样显示，保存时由 config 再做校验并报错
        if isinstance(raw, str):
            return raw
        return "\n".join(str(item) for item in raw if str(item).strip())


def build_list_site(
    *,
    name: str,
    start_url: str,
    container: str,
    field_name: str,
    field_selector: str,
    link_selector: str = "",
    next_selector: str = "",
    max_pages: int = 1,
) -> Dict[str, Any]:
    """Minimal helper kept for older tests / quick create."""
    list_fields = [{"name": field_name, "selector": field_selector, "attr": "text",
                    "multiple": "0", "join": "", "regex": "", "default": ""}]
    if link_selector.strip():
        list_fields.append(
            {
                "name": "link",
                "selector": link_selector.strip(),
                "attr": "href",
                "multiple": "0",
                "join": "",
                "regex": "",
                "default": "",
            }
        )
    return site_dict_from_form(
        {
            "key": "tmp",
            "name": name,
            "start_urls": start_url,
            "container": container,
            "list_fields": list_fields,
            "next_selector": next_selector,
            "next_attr": "href",
            "max_pages": max_pages,
            "delay": 1.0,
            "jitter": 0.3,
            "timeout": 20,
            "retries": 2,
            "respect_robots": True,
            "output": f"data/{name}",
        }
    )


# ---------------------------------------------------------------------------
# Autodetect result dialog
# ---------------------------------------------------------------------------


class AutoDetectDialog(tk.Toplevel):
    """Show detected list candidates and apply the chosen one to the form."""

    def __init__(
        self,
        master: tk.Misc,
        result: DetectionResult,
        on_pick: Callable[[Candidate, Optional[str]], None],
        *,
        heading: str = "自动识别结果",
        hint: str = "识别是启发式的：套用后点「检查选择器」确认命中条数，再按需微调。",
        primary_label: str = "套用所选",
    ) -> None:
        super().__init__(master)
        self.result = result
        self.on_pick = on_pick
        self.var = tk.IntVar(value=0)

        self.title(heading)
        self.configure(bg=BG)
        self.geometry("760x640")
        self.minsize(640, 500)
        self.transient(master.winfo_toplevel())
        self.grab_set()
        style_window(self)

        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="both", expand=True, padx=DIALOG_X, pady=DIALOG_Y)

        # 摘要卡：页面信息 + 使用提示
        head = card(outer)
        head.pack(fill="x")
        head_inner = tk.Frame(head, bg=CARD)
        head_inner.pack(fill="x", padx=CARD_X, pady=CARD_Y)

        title_row = tk.Frame(head_inner, bg=CARD)
        title_row.pack(fill="x")
        section_label(title_row, heading, "DETECT").pack(side="left")
        tk.Label(
            title_row,
            text=f"{len(result.candidates)} 个候选",
            font=FONT_SMALL,
            fg=ACCENT,
            bg=ACCENT_SOFT,
            padx=8,
            pady=2,
        ).pack(side="left", padx=(10, 0))

        page = result.page_title or "（无标题）"
        tk.Label(
            head_inner,
            text=page,
            font=FONT_BOLD,
            fg=TEXT,
            bg=CARD,
            anchor="w",
            wraplength=660,
            justify="left",
        ).pack(fill="x", pady=(10, 2))
        tk.Label(
            head_inner,
            text=result.final_url or result.url,
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
            anchor="w",
            wraplength=660,
            justify="left",
        ).pack(fill="x")
        tk.Label(
            head_inner,
            text=hint,
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            anchor="w",
            wraplength=660,
            justify="left",
        ).pack(fill="x", pady=(8, 0))
        if result.next_selector:
            tk.Label(
                head_inner,
                text=f"检测到下一页：{result.next_selector} · 套用时一并填入",
                font=FONT_MONO,
                fg=ACCENT,
                bg=CARD,
                anchor="w",
                wraplength=660,
                justify="left",
            ).pack(fill="x", pady=(4, 0))

        btns = tk.Frame(outer, bg=BG)
        btns.pack(fill="x", side="bottom", pady=(12, 0))
        primary_button(btns, primary_label, self._apply).pack(side="right")
        secondary_button(btns, "取消", lambda: self.destroy()).pack(side="right", padx=(0, 8))

        # 候选列表：数量不定，放进可滚动区域，避免长选择器撑破窗口
        body = tk.Frame(outer, bg=BG)
        body.pack(fill="both", expand=True, pady=(10, 0))
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)

        canvas = tk.Canvas(body, bg=BG, highlightthickness=0)
        vsb = scrollbar(body, canvas.yview)
        canvas.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns", padx=(6, 0))
        canvas.configure(yscrollcommand=vsb.set)

        listing = tk.Frame(canvas, bg=BG)
        win = canvas.create_window((0, 0), window=listing, anchor="nw")

        def _fit(_event=None) -> None:
            canvas.configure(scrollregion=canvas.bbox("all"))
            canvas.itemconfigure(win, width=canvas.winfo_width())

        listing.bind("<Configure>", _fit)
        canvas.bind("<Configure>", _fit)

        def _wheel(event: tk.Event) -> None:
            if canvas.yview() != (0.0, 1.0):
                canvas.yview_scroll(int(-event.delta / 120), "units")

        canvas.bind("<MouseWheel>", _wheel)
        listing.bind("<MouseWheel>", _wheel)

        for index, cand in enumerate(result.candidates):
            self._build_candidate(listing, index, cand)

        self.bind("<Escape>", lambda _e: self.destroy())
        self.after(40, self._center)
        animate_window(self)

    def _build_candidate(self, parent: tk.Misc, index: int, cand: Candidate) -> None:
        wrap = card(parent)
        wrap.pack(fill="x", pady=(0, 8))
        inner = tk.Frame(wrap, bg=CARD)
        inner.pack(fill="x", padx=14, pady=12)

        top = tk.Frame(inner, bg=CARD)
        top.pack(fill="x")

        tk.Radiobutton(
            top,
            text="",
            variable=self.var,
            value=index,
            bg=CARD,
            activebackground=CARD,
            selectcolor=CARD,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        ).pack(side="left", anchor="n", pady=(2, 0))

        texts = tk.Frame(top, bg=CARD)
        texts.pack(side="left", fill="x", expand=True, padx=(8, 0))

        container_row = tk.Frame(texts, bg=CARD)
        container_row.pack(fill="x")
        tk.Label(
            container_row,
            text=cand.container,
            font=FONT_MONO,
            fg=TEXT,
            bg=CARD,
            anchor="w",
            wraplength=540,
            justify="left",
        ).pack(side="left")
        tk.Label(
            container_row,
            text=f"命中 {cand.item_count} 条",
            font=FONT_SMALL,
            fg=MUTED,
            bg=BG,
            padx=6,
            pady=1,
        ).pack(side="left", padx=(10, 0))

        tk.Label(
            texts,
            text="字段：" + "、".join(cand.field_names),
            font=FONT_SMALL,
            fg=TEXT,
            bg=CARD,
            anchor="w",
            wraplength=600,
            justify="left",
        ).pack(fill="x", pady=(4, 0))

        for sample in cand.samples[:1]:
            preview = " ｜ ".join(f"{k}: {v}" for k, v in sample.items() if v)
            tk.Label(
                texts,
                text="样例：" + (preview[:160] or "（空）"),
                font=FONT_SMALL,
                fg=FAINT,
                bg=CARD,
                anchor="w",
                wraplength=600,
                justify="left",
            ).pack(fill="x", pady=(2, 0))

    def _apply(self) -> None:
        index = self.var.get()
        if 0 <= index < len(self.result.candidates):
            self.on_pick(self.result.candidates[index], self.result.next_selector)
        self.destroy()

    def _center(self) -> None:
        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"+{(sw - w) // 2}+{(sh - h) // 4}")


# ---------------------------------------------------------------------------
# Field rows widget
# ---------------------------------------------------------------------------


class _FieldTable(tk.Frame):
    """Editable field rows: name / selector-or-path / attr / multiple / clean."""

    def __init__(
        self,
        master: tk.Misc,
        title: str,
        on_pick: Optional[Callable[[tk.StringVar], None]] = None,
    ) -> None:
        super().__init__(master, bg=CARD)
        self._rows: List[Dict[str, Any]] = []
        self._next_row = 1
        self._mode = "html"
        self._header_widgets: List[tk.Widget] = []
        self.on_pick = on_pick

        head = tk.Frame(self, bg=CARD)
        head.pack(fill="x")
        tk.Label(head, text=title, font=FONT_BOLD, fg=MUTED, bg=CARD).pack(side="left")
        link_button(head, "＋ 添加字段", self.add_row).pack(side="right")

        self.body = tk.Frame(self, bg=CARD)
        self.body.pack(fill="x", pady=(6, 0))
        self.body.columnconfigure(1, weight=1)
        self._build_header()

    def _headers(self) -> tuple[str, ...]:
        if self._mode == "json":
            return ("字段名", "点路径", "", "", "清洗")
        return ("字段名", "选择器", "属性", "多值", "清洗")

    def _build_header(self) -> None:
        for widget in self._header_widgets:
            widget.destroy()
        self._header_widgets = []
        for column, text in enumerate(self._headers()):
            label = tk.Label(
                self.body, text=text, font=FONT_SMALL, fg=FAINT, bg=CARD, anchor="w"
            )
            label.grid(row=0, column=column, sticky="w", padx=(0, 8), pady=(0, 4))
            self._header_widgets.append(label)

    def set_mode(self, mode: str) -> None:
        mode = "json" if mode == "json" else "html"
        if mode == self._mode:
            return
        rows = self.get_rows()
        self.clear()
        self._mode = mode
        self._build_header()
        for row in rows:
            self.add_row(row)

    def add_row(self, data: Optional[Dict[str, Any]] = None) -> None:
        data = data or {
            "name": "",
            "selector": "",
            "attr": "text",
            "multiple": "0",
            "join": "",
            "regex": "",
            "default": "",
            "replace": [],
        }

        name_v = tk.StringVar(value=data.get("name", ""))
        sel_v = tk.StringVar(value=data.get("selector", ""))
        attr_v = tk.StringVar(value=data.get("attr", "text") or "text")
        mult_v = tk.BooleanVar(value=data.get("multiple") in ("1", "true", "True", True))
        replace_pairs = [
            [str(pair[0]), str(pair[1])]
            for pair in (data.get("replace") or [])
            if isinstance(pair, (list, tuple)) and len(pair) == 2
        ]

        row = self._next_row
        self._next_row += 1

        name_entry = ttk.Entry(self.body, textvariable=name_v, width=14)
        name_entry.grid(row=row, column=0, sticky="ew", padx=(0, 8), pady=3)
        sel_entry = ttk.Entry(self.body, textvariable=sel_v)
        sel_entry.grid(row=row, column=1, sticky="ew", padx=(0, 8), pady=3)
        attr_combo = ttk.Combobox(
            self.body,
            textvariable=attr_v,
            values=("text", "href", "src", "data-src", "title", "html", "class"),
            width=9,
            font=FONT_SMALL,
        )
        attr_combo.grid(row=row, column=2, sticky="w", padx=(0, 8), pady=3)
        mult_check = ttk.Checkbutton(self.body, variable=mult_v)
        mult_check.grid(row=row, column=3, sticky="w", padx=(0, 4), pady=3)

        record: Dict[str, Any] = {
            "name": name_v,
            "selector": sel_v,
            "attr": attr_v,
            "multiple": mult_v,
            "join": tk.StringVar(value=data.get("join", "")),
            "regex": tk.StringVar(value=data.get("regex", "")),
            "default": tk.StringVar(value=data.get("default", "")),
            "replace": replace_pairs,
            "widgets": [],
        }
        clean_btn = link_button(
            self.body, "清洗", lambda rec=record: self._open_clean(rec)
        )
        clean_btn.grid(row=row, column=4, sticky="w", padx=(0, 6), pady=3)
        record["clean_btn"] = clean_btn

        widgets: List[tk.Widget] = [
            name_entry, sel_entry, attr_combo, mult_check, clean_btn
        ]
        if self.on_pick is not None and self._mode == "html":
            pick_btn = link_button(self.body, "点选", lambda: self.on_pick(sel_v))
            pick_btn.grid(row=row, column=5, sticky="e", padx=(0, 6), pady=3)
            widgets.append(pick_btn)

        remove_btn = ghost_button(self.body, "移除", lambda rec=record: self._remove(rec))
        remove_btn.grid(
            row=row, column=5 if self._mode == "json" else 6,
            sticky="e", pady=3,
        )
        widgets.append(remove_btn)
        record["widgets"] = tuple(widgets)

        if self._mode == "json":
            attr_combo.configure(state="disabled")
            mult_check.configure(state="disabled")
            # JSON 没有属性/多值概念，直接收起这两列控件，避免误读
            attr_combo.grid_remove()
            mult_check.grid_remove()
        self._rows.append(record)
        self._paint_clean(record)

    def _open_clean(self, record: Dict[str, Any]) -> None:
        _FieldCleanDialog(
            self,
            field_name=record["name"].get() or "未命名字段",
            regex=record["regex"].get(),
            default=record["default"].get(),
            replace=list(record["replace"]),
            on_apply=lambda regex, default, pairs: self._apply_clean(
                record, regex, default, pairs
            ),
        )

    def _apply_clean(
        self,
        record: Dict[str, Any],
        regex: str,
        default: str,
        pairs: List[List[str]],
    ) -> None:
        record["regex"].set(regex)
        record["default"].set(default)
        record["replace"] = pairs
        self._paint_clean(record)

    def _paint_clean(self, record: Dict[str, Any]) -> None:
        count = 0
        if record["regex"].get().strip():
            count += 1
        if record["default"].get().strip():
            count += 1
        count += len(record["replace"])
        record["clean_btn"].configure(text=f"清洗 {count}" if count else "清洗")

    def _remove(self, record: Dict[str, Any]) -> None:
        if record not in self._rows:
            return
        for widget in record.get("widgets", ()):
            widget.destroy()
        self._rows.remove(record)

    def clear(self) -> None:
        """清空所有行，但不自动补一行（详情字段默认就是空的）。"""
        for record in list(self._rows):
            self._remove(record)
        self._next_row = 1

    def set_rows(self, rows: List[Dict[str, Any]]) -> None:
        self.clear()
        if not rows:
            self.add_row()
        else:
            for row in rows:
                self.add_row(row)

    def get_rows(self) -> List[Dict[str, Any]]:
        result: List[Dict[str, Any]] = []
        for row in self._rows:
            result.append(
                {
                    "name": row["name"].get(),
                    "selector": row["selector"].get(),
                    "attr": row["attr"].get(),
                    "multiple": "1" if row["multiple"].get() else "0",
                    "join": row["join"].get(),
                    "regex": row["regex"].get(),
                    "default": row["default"].get(),
                    "replace": [
                        [str(pair[0]), str(pair[1])]
                        for pair in row.get("replace", [])
                    ],
                }
            )
        return result


class _FieldCleanDialog(tk.Toplevel):
    """单个字段的清洗规则：正则、默认值、按顺序替换。"""

    def __init__(
        self,
        master: tk.Misc,
        *,
        field_name: str,
        regex: str,
        default: str,
        replace: List[List[str]],
        on_apply: Callable[[str, str, List[List[str]]], None],
    ) -> None:
        super().__init__(master)
        self.title(f"字段清洗 · {field_name}")
        self.configure(bg=BG)
        self.geometry("560x480")
        self.minsize(520, 420)
        self.transient(master.winfo_toplevel())
        self.grab_set()
        style_window(self)
        self._on_apply = on_apply
        self._pairs: List[tuple[tk.StringVar, tk.StringVar, tk.Frame]] = []

        outer = tk.Frame(self, bg=BG, padx=DIALOG_X, pady=DIALOG_Y)
        outer.pack(fill="both", expand=True)
        wrap = card(outer)
        wrap.pack(fill="both", expand=True)
        inner = tk.Frame(wrap, bg=CARD)
        inner.pack(fill="both", expand=True, padx=CARD_X, pady=CARD_Y)
        section_label(inner, "字段清洗", "CLEAN").pack(anchor="w")
        tk.Label(
            inner,
            text="按「压缩空白 → 顺序替换 → 正则提取 → 默认值」执行。",
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            anchor="w",
        ).pack(fill="x", pady=(6, 10))

        self.regex_v = tk.StringVar(value=regex)
        self.default_v = tk.StringVar(value=default)
        for label, var, hint in (
            ("正则提取", self.regex_v, "有捕获组取第 1 组；留空表示不提取"),
            ("默认值", self.default_v, "没匹配到 / 为空时使用"),
        ):
            box = tk.Frame(inner, bg=CARD)
            box.pack(fill="x", pady=(0, 8))
            box.columnconfigure(1, weight=1)
            tk.Label(
                box, text=label, font=FONT_SMALL, fg=MUTED, bg=CARD,
                width=8, anchor="w",
            ).grid(row=0, column=0, sticky="w", padx=(0, 8))
            ttk.Entry(box, textvariable=var, font=FONT).grid(
                row=0, column=1, sticky="ew"
            )
            tk.Label(
                box, text=hint, font=FONT_SMALL, fg=FAINT, bg=CARD,
                anchor="w",
            ).grid(row=1, column=1, sticky="w", pady=(4, 0))

        head = tk.Frame(inner, bg=CARD)
        head.pack(fill="x", pady=(6, 4))
        tk.Label(
            head, text="顺序替换", font=FONT_SMALL, fg=MUTED, bg=CARD
        ).pack(side="left")
        link_button(head, "＋ 添加", self._add_pair).pack(side="right")

        self.pairs_box = tk.Frame(inner, bg=CARD)
        self.pairs_box.pack(fill="both", expand=True)
        if replace:
            for pair in replace:
                self._add_pair(pair)
        else:
            self._add_pair()

        footer = tk.Frame(inner, bg=CARD)
        footer.pack(side="bottom", fill="x", pady=(10, 0))
        primary_button(footer, "应用", self._apply).pack(side="right")
        secondary_button(footer, "取消", self.destroy).pack(
            side="right", padx=(0, 10)
        )
        self.bind("<Escape>", lambda _e: self.destroy())
        self.after(40, self._center)

    def _add_pair(self, pair: Optional[List[str]] = None) -> None:
        pair = pair or ["", ""]
        frame = tk.Frame(self.pairs_box, bg=CARD)
        frame.pack(fill="x", pady=(0, 4))
        old_v = tk.StringVar(value=pair[0])
        new_v = tk.StringVar(value=pair[1])
        ttk.Entry(frame, textvariable=old_v).pack(
            side="left", fill="x", expand=True
        )
        tk.Label(
            frame, text="→", font=FONT_CODE, fg=FAINT, bg=CARD
        ).pack(side="left", padx=6)
        ttk.Entry(frame, textvariable=new_v).pack(
            side="left", fill="x", expand=True
        )
        remove = ghost_button(
            frame, "移除", lambda f=frame, o=old_v, n=new_v: self._remove_pair(f, o, n)
        )
        remove.pack(side="left", padx=(8, 0))
        self._pairs.append((old_v, new_v, frame))

    def _remove_pair(
        self, frame: tk.Frame, old_v: tk.StringVar, new_v: tk.StringVar
    ) -> None:
        frame.destroy()
        self._pairs = [
            item for item in self._pairs if item[0] is not old_v
        ]

    def _apply(self) -> None:
        regex = self.regex_v.get().strip()
        if regex:
            try:
                re.compile(regex)
            except re.error as exc:
                messagebox.showerror("正则错误", str(exc), parent=self)
                return
        pairs: List[List[str]] = []
        for old_v, new_v, _frame in self._pairs:
            old = old_v.get().strip()
            if not old:
                continue
            pairs.append([old, new_v.get()])
        self._on_apply(regex, self.default_v.get(), pairs)
        self.destroy()

    def _center(self) -> None:
        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"+{(sw - w) // 2}+{(sh - h) // 3}")


# ---------------------------------------------------------------------------
# Main dialog
# ---------------------------------------------------------------------------


class ApiPickDialog(tk.Toplevel):
    """从页面捕获到的 JSON 接口里挑一个，回填成 json 站点表单。"""

    def __init__(self, master: tk.Misc, candidates: List[Any], on_pick: Callable[[Any], None]) -> None:
        super().__init__(master)
        self._candidates = list(candidates)
        self._on_pick = on_pick
        self.title("识别接口")
        self.configure(bg=BG)
        self.geometry("820x460")
        self.minsize(720, 380)
        self.transient(master.winfo_toplevel())
        self.grab_set()
        style_window(self)

        outer = tk.Frame(self, bg=BG, padx=DIALOG_X, pady=DIALOG_Y)
        outer.pack(fill="both", expand=True)
        wrap = card(outer)
        wrap.pack(fill="both", expand=True)
        shell = tk.Frame(wrap, bg=CARD)
        shell.pack(fill="both", expand=True, padx=CARD_X, pady=CARD_Y)

        head = tk.Frame(shell, bg=CARD)
        head.pack(fill="x")
        section_label(head, "页面里的 JSON 接口", "XHR").pack(side="left")
        tk.Label(
            head,
            text=f"共 {len(self._candidates)} 个候选",
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
        ).pack(side="right")

        list_wrap = tk.Frame(shell, bg=CARD)
        list_wrap.pack(fill="both", expand=True, pady=(8, 8))
        self._listbox = tk.Listbox(
            list_wrap,
            bg=INPUT_BG,
            fg=TEXT,
            selectbackground=INPUT_BG,
            selectforeground=TEXT,
            highlightthickness=1,
            highlightbackground=BORDER,
            bd=0,
            font=FONT_SMALL,
            activestyle="none",
            height=8,
        )
        bar = scrollbar(list_wrap, self._listbox.yview)
        self._listbox.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self._listbox.pack(side="left", fill="both", expand=True)
        for index, item in enumerate(self._candidates, start=1):
            self._listbox.insert(
                "end",
                f"{index}. {item.method} · {item.item_count} 条 · "
                f"{item.container} · {item.url[:90]}",
            )
        self._listbox.bind("<<ListboxSelect>>", self._on_select)

        self._detail_var = tk.StringVar(value="选中一个候选看字段明细")
        tk.Label(
            shell,
            textvariable=self._detail_var,
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            anchor="w",
            justify="left",
            wraplength=740,
        ).pack(fill="x", pady=(0, 8))

        footer = tk.Frame(shell, bg=CARD)
        footer.pack(fill="x")
        primary_button(footer, "使用选中接口", self._pick).pack(side="left")
        ghost_button(footer, "取消", self.destroy).pack(side="left", padx=(10, 0))
        self.bind("<Escape>", lambda _e: self.destroy())
        if self._candidates:
            self._listbox.selection_set(0)
            self._on_select()

    def _on_select(self, _event=None) -> None:
        selection = self._listbox.curselection()
        if not selection:
            return
        item = self._candidates[int(selection[0])]
        request = "POST" if item.method == "POST" else "GET"
        self._detail_var.set(
            f"{request} {item.url}\n容器 {item.container} · "
            f"字段 {', '.join(item.fields[:8])}"
            + ("…" if len(item.fields) > 8 else "")
        )

    def _pick(self) -> None:
        selection = self._listbox.curselection()
        if not selection:
            return
        item = self._candidates[int(selection[0])]
        self.destroy()
        self._on_pick(item)


class SiteEditor(tk.Toplevel):
    """Create or edit a full site entry in sites.yaml."""

    def __init__(
        self,
        master: tk.Misc,
        config_path: Path,
        on_saved: Callable[[str], None],
        *,
        edit_key: Optional[str] = None,
        open_yaml: Optional[Callable[[], None]] = None,
        focus: Optional[str] = None,
    ) -> None:
        super().__init__(master)
        self.config_path = Path(config_path)
        self.on_saved = on_saved
        # 流水线画布点哪张卡，就把表单滚到对应分区（标题与 _card 一致）
        self._focus_section = focus
        self._section_cards: Dict[str, tk.Frame] = {}
        self.open_yaml = open_yaml
        self.edit_key = edit_key
        self.is_edit = edit_key is not None
        self._base_site: Optional[Dict[str, Any]] = None

        self.title("编辑站点" if self.is_edit else "新建站点")
        self.configure(bg=BG)
        self.geometry("760x720")
        self.minsize(680, 560)
        self.transient(master.winfo_toplevel())
        self.grab_set()
        style_window(self)

        initial: Dict[str, Any]
        if self.is_edit:
            data = load_yaml_doc(self.config_path)
            raw = data["sites"].get(edit_key)
            if not isinstance(raw, dict):
                messagebox.showerror("错误", f"找不到站点：{edit_key}", parent=self)
                self.destroy()
                return
            initial = form_values_from_site(edit_key, raw)
            self._base_site = raw
        else:
            initial = {
                "key": "mysite",
                "name": "我的站点",
                "source": "html",
                "start_urls": "https://",
                "container": "div.item",
                "containers": "",
                "list_fields": [
                    {
                        "name": "title",
                        "selector": "h2",
                        "attr": "text",
                        "multiple": "0",
                        "join": "",
                        "regex": "",
                        "default": "",
                    }
                ],
                "next_selector": "",
                "next_attr": "href",
                "detail_url_from": "",
                "detail_fields": [],
                "unique_by": "",
                "max_pages": "1",
                "delay": "1.0",
                "jitter": "0.3",
                "timeout": "20",
                "retries": "2",
                "respect_robots": True,
                "output": "data/mysite",
                "encoding": "",
                "render": False,
                "wait_selector": "",
                "render_wait": "0",
                "actions": "",
                "detail_actions": "",
                "header_preset": "none",
                "strict_delay": False,
                "include_frames": False,
                "include_shadow": False,
                "max_consecutive_errors": "8",
                "download_url_from": "",
                "download_dir": "data/files",
                "download_name": "",
                "download_ext": "",
                "download_max_kb": "20480",
                "download_concurrency": "1",
            }

        # 底部操作栏先占位：表单再长，保存按钮也不会被滚出视野
        footer = tk.Frame(self, bg=BG)
        footer.pack(side="bottom", fill="x")
        hairline(footer).pack(fill="x")
        footer_inner = tk.Frame(footer, bg=BG)
        footer_inner.pack(fill="x", padx=DIALOG_X, pady=12)
        if self.open_yaml is not None:
            ghost_button(footer_inner, "打开 YAML", self._open_yaml_file).pack(side="left")
        primary_button(footer_inner, "保存并选用", self._save).pack(side="right")
        secondary_button(footer_inner, "检查选择器", self._validate_selectors).pack(
            side="right", padx=(0, 8)
        )
        ghost_button(footer_inner, "取消", lambda: self.destroy()).pack(side="right", padx=(0, 14))

        # 可滚动的表单主体
        canvas = tk.Canvas(self, bg=BG, highlightthickness=0)
        scroll = scrollbar(self, canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        body = tk.Frame(canvas, bg=BG)
        win = canvas.create_window((0, 0), window=body, anchor="nw")
        self._form_canvas = canvas
        self._form_body = body

        def _on_configure(_event=None) -> None:
            canvas.configure(scrollregion=canvas.bbox("all"))
            canvas.itemconfigure(win, width=canvas.winfo_width())

        body.bind("<Configure>", _on_configure)
        canvas.bind("<Configure>", _on_configure)

        def _on_wheel(event: tk.Event) -> None:
            if canvas.yview() != (0.0, 1.0):
                canvas.yview_scroll(int(-event.delta / 120), "units")

        self.bind("<MouseWheel>", _on_wheel)

        pad = tk.Frame(body, bg=BG)
        pad.pack(fill="both", expand=True, padx=PAGE_X, pady=(PAGE_Y, 24))

        intro = tk.Frame(pad, bg=BG)
        intro.pack(fill="x")
        section_label(
            intro,
            "编辑站点配置" if self.is_edit else "新建站点",
            "SITE CONFIG" if self.is_edit else "NEW SITE",
        ).pack(side="left")
        tk.Label(
            intro,
            text="保存前会自动校验",
            font=FONT_SMALL,
            fg=FAINT,
            bg=BG,
        ).pack(side="left", padx=(10, 0))
        tk.Label(
            pad,
            text=(
                "列表 / 详情 / 翻页 / 限速都能在这里改；更冷门的选项可点「打开 YAML」细调。"
                if self.open_yaml is not None
                else "列表 / 详情 / 翻页 / 限速都能在这里改。"
            ),
            font=FONT_SMALL,
            fg=MUTED,
            bg=BG,
            anchor="w",
            wraplength=660,
            justify="left",
        ).pack(fill="x", pady=(6, 14))

        self.vars: Dict[str, tk.Variable] = {}
        basic = self._card(pad, "基本信息")
        self._entry(
            basic,
            "key",
            "站点 key",
            initial["key"],
            readonly=self.is_edit,
            hint="字母开头，保存后作为 sites 下的名字",
        )
        self._entry(basic, "name", "显示名称", initial["name"])
        self._text(
            basic,
            "start_urls",
            "起始 URL",
            initial["start_urls"],
            hint="每行一个，或逗号分隔",
        )

        detect_row = tk.Frame(basic, bg=CARD)
        detect_row.pack(fill="x", pady=(0, 10))
        self._detect_btn = soft_button(
            detect_row, "从网址自动识别列表", self._autodetect
        )
        self._detect_btn.pack(side="left")
        self._api_btn = soft_button(
            detect_row, "识别接口（XHR）", self._probe_api
        )
        self._api_btn.pack(side="left", padx=(10, 0))
        self._detect_hint = tk.Label(
            detect_row,
            text="抓一次页面，自动猜容器和字段",
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
        )
        self._detect_hint.pack(side="left", padx=(10, 0))

        self._entry(
            basic,
            "output",
            "输出前缀",
            initial["output"],
            hint="如 data/quotes → quotes.csv / .jsonl",
        )

        run = self._card(pad, "运行参数")
        self._run_entries: Dict[str, ttk.Entry] = {}
        row = tk.Frame(run, bg=CARD)
        row.pack(fill="x")
        for key, label, width in (
            ("max_pages", "页数上限", 8),
            ("delay", "间隔（秒）", 8),
            ("jitter", "抖动（秒）", 8),
            ("timeout", "超时（秒）", 8),
            ("retries", "重试次数", 8),
        ):
            cell = tk.Frame(row, bg=CARD)
            cell.pack(side="left", padx=(0, 12))
            tk.Label(
                cell, text=label, font=FONT_SMALL, fg=MUTED, bg=CARD
            ).pack(anchor="w", pady=(0, 4))
            var = tk.StringVar(value=str(initial[key]))
            self.vars[key] = var
            entry = ttk.Entry(cell, textvariable=var, width=width)
            entry.pack(anchor="w")
            self._run_entries[key] = entry

        robots = tk.BooleanVar(value=bool(initial["respect_robots"]))
        self.vars["respect_robots"] = robots
        hairline(run).pack(fill="x", pady=(14, 10))
        ttk.Checkbutton(run, text="遵守 robots.txt", variable=robots).pack(anchor="w")

        listing = self._card(pad, "列表页")
        self._source_mode = "json" if initial.get("source") == "json" else "html"
        source_row = tk.Frame(listing, bg=CARD)
        source_row.pack(fill="x", pady=(0, 10))
        tk.Label(
            source_row, text="数据源", font=FONT_SMALL, fg=MUTED, bg=CARD,
            width=15, anchor="w",
        ).pack(side="left")
        self._source_var = tk.StringVar(
            value="JSON 接口" if self._source_mode == "json" else "HTML 页面"
        )
        self._source_combo = ttk.Combobox(
            source_row,
            textvariable=self._source_var,
            values=("HTML 页面", "JSON 接口"),
            state="readonly",
            width=12,
            font=FONT,
        )
        self._source_combo.pack(side="left")
        self._source_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_source_change())
        tk.Label(
            source_row,
            text="HTML 用 CSS 选择器；JSON 用 data.list 这样的点路径",
            font=FONT_SMALL,
            fg=FAINT,
            bg=CARD,
        ).pack(side="left", padx=(10, 0))

        container_label = (
            "数组点路径" if self._source_mode == "json" else "容器选择器"
        )
        container_hint = (
            "取数组的点路径，如 data.list"
            if self._source_mode == "json"
            else "一条数据对应的 CSS，如 div.quote"
        )
        self._container_row = self._entry(
            listing,
            "container",
            container_label,
            initial["container"],
            hint=container_hint,
            picker="container",
        )
        self._containers_row = self._entry(
            listing,
            "containers",
            "额外容器",
            initial["containers"],
            hint="逗号分隔；主列表之外的置顶 / 推荐位（可选）",
        )
        self.list_fields = _FieldTable(
            listing, "列表字段", on_pick=lambda var: self._pick_for(var, "list")
        )
        self.list_fields.pack(fill="x", pady=(10, 0))
        self.list_fields.set_rows(initial["list_fields"] or [])
        self.list_fields.set_mode(self._source_mode)

        self._optional = tk.Frame(pad, bg=BG)
        self._optional.pack(fill="x")

        paging = self._card(self._optional, "翻页（可选）")
        self._entry(
            paging,
            "next_selector",
            "下一页选择器",
            initial["next_selector"],
            hint="如 li.next a；页数上限大于 1 时必填",
            picker="page",
        )
        self._entry(paging, "next_attr", "下一页属性", initial["next_attr"] or "href")

        detail = self._card(self._optional, "详情页（可选）")
        self._entry(
            detail,
            "detail_url_from",
            "链接字段 url_from",
            initial["detail_url_from"],
            hint="必须是上面列表字段之一，如 link",
        )
        self.detail_fields = _FieldTable(
            detail, "详情字段", on_pick=lambda var: self._pick_for(var, "detail")
        )
        self.detail_fields.pack(fill="x", pady=(10, 0))
        self.detail_fields.set_rows(initial["detail_fields"] or [])
        if not initial["detail_fields"]:
            self.detail_fields.clear()

        extra = self._card(pad, "去重与高级")
        self._extra_wrap = extra.master
        self._entry(
            extra,
            "unique_by",
            "去重字段",
            initial["unique_by"],
            hint="逗号分隔，如 text, author",
        )
        self._entry(
            extra,
            "encoding",
            "强制编码",
            initial["encoding"],
            hint="如 gbk；留空自动探测",
        )

        render = tk.BooleanVar(value=bool(initial["render"]))
        self.vars["render"] = render
        self._render_var = render
        hairline(extra).pack(fill="x", pady=(14, 10))
        self._render_check = ttk.Checkbutton(
            extra,
            text="用系统 Edge / Chrome 渲染 JS（不额外下载浏览器）",
            variable=render,
        )
        self._render_check.pack(anchor="w")
        self._wait_row = self._entry(
            extra, "wait_selector", "渲染等待选择器", initial["wait_selector"],
            picker="page",
        )
        self._render_wait_row = self._entry(
            extra, "render_wait", "渲染额外等待（ms）", initial["render_wait"]
        )
        hairline(extra).pack(fill="x", pady=(14, 10))
        self._actions_row = self._text(
            extra,
            "actions",
            "页面动作",
            initial["actions"],
            hint="每行一条，如 click .load-more x3 / scroll bottom / wait 1；"
            "找不到元素只记警告",
            height=3,
        )
        self._detail_actions_row = self._text(
            extra,
            "detail_actions",
            "详情页动作",
            initial["detail_actions"],
            hint="进入详情页渲染后执行，写法与页面动作相同（可选）",
            height=2,
        )
        hairline(extra).pack(fill="x", pady=(14, 10))
        preset_row = tk.Frame(extra, bg=CARD)
        preset_row.pack(fill="x", pady=(0, 8))
        tk.Label(
            preset_row,
            text="请求头预设",
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            width=15,
            anchor="w",
        ).pack(side="left")
        self._preset_var = tk.StringVar(
            value=_preset_label(str(initial.get("header_preset") or "none"))
        )
        self.vars["header_preset"] = self._preset_var
        ttk.Combobox(
            preset_row,
            textvariable=self._preset_var,
            values=[label for label, _raw in _HEADER_PRESET_OPTIONS],
            state="readonly",
            font=FONT_SMALL,
            width=16,
        ).pack(side="left")
        self.vars["strict_delay"] = tk.BooleanVar(
            value=bool(initial.get("strict_delay", False))
        )
        ttk.Checkbutton(
            extra,
            text="严格限速：同域名全局排队（并发不叠加速率）",
            variable=self.vars["strict_delay"],
        ).pack(anchor="w", pady=(2, 2))
        self.vars["include_frames"] = tk.BooleanVar(
            value=bool(initial.get("include_frames", False))
        )
        ttk.Checkbutton(
            extra,
            text="渲染时合并同源 iframe 内容",
            variable=self.vars["include_frames"],
        ).pack(anchor="w", pady=(2, 2))
        self.vars["include_shadow"] = tk.BooleanVar(
            value=bool(initial.get("include_shadow", False))
        )
        ttk.Checkbutton(
            extra,
            text="渲染时合并 Shadow DOM 内容",
            variable=self.vars["include_shadow"],
        ).pack(anchor="w", pady=(2, 2))
        self._entry(
            extra,
            "max_consecutive_errors",
            "连续失败熔断",
            initial["max_consecutive_errors"],
            hint="连续 N 次页面失败就停止本轮（默认 8）",
        )
        hairline(extra).pack(fill="x", pady=(14, 10))
        tk.Label(
            extra, text="附件下载（可选）", font=FONT_CODE, fg=FAINT, bg=CARD
        ).pack(anchor="w")
        self._download_fields = {}
        for key, label, value, hint in (
            (
                "download_url_from",
                "文件地址字段",
                initial["download_url_from"],
                "字段里的 PDF / 图片地址；留空表示不下载",
            ),
            (
                "download_dir",
                "保存目录",
                initial["download_dir"],
                "相对程序目录，如 data/files",
            ),
            (
                "download_name",
                "命名模板",
                initial["download_name"],
                "如 {title}_{id}，可用 {index}",
            ),
            (
                "download_ext",
                "扩展名",
                initial["download_ext"],
                "留空按 URL / Content-Type 推断",
            ),
            (
                "download_max_kb",
                "最大 KB",
                initial["download_max_kb"],
                "单个文件上限，默认 20480 KB",
            ),
            (
                "download_concurrency",
                "下载并发",
                initial["download_concurrency"],
                "1–4，默认 1；失败重跑会按 Range 续传",
            ),
        ):
            self._entry(extra, key, label, value, hint=hint)

        self._on_source_change()
        self.bind("<Escape>", lambda _e: self.destroy())
        self.protocol("WM_DELETE_WINDOW", lambda: self.destroy())
        self.after(40, self._center)
        animate_window(self)
        if self._focus_section:
            self.after(120, self._scroll_to_section)

    def _scroll_to_section(self) -> None:
        """把表单滚到 focus 指定的分区；分区不存在或被收起时停在顶部。"""
        wrap = self._section_cards.get(self._focus_section or "")
        if wrap is None:
            return
        try:
            self.update_idletasks()
            if not wrap.winfo_ismapped():
                return
            total = max(1, self._form_body.winfo_height())
            offset = wrap.winfo_rooty() - self._form_body.winfo_rooty()
            self._form_canvas.yview_moveto(max(0.0, (offset - 12) / total))
        except tk.TclError:
            pass

    def _on_source_change(self) -> None:
        """切换 HTML / JSON 时调整标签、可选卡片和点选入口。"""
        mode = "json" if self._source_var.get() == "JSON 接口" else "html"
        self._source_mode = mode
        self.list_fields.set_mode(mode)
        if mode == "json":
            self._container_row["label"].configure(text="数组点路径")
            self._containers_row["label"].configure(text="额外数组点路径")
            hint = self._container_row.get("hint")
            if hint is not None:
                hint.configure(text="取数组的点路径，如 data.list")
            picker = self._container_row.get("picker")
            if picker is not None:
                picker.grid_remove()
            self._detect_btn.configure(state="disabled")
            if getattr(self, "_api_btn", None) is not None:
                self._api_btn.configure(state="disabled")
            self._detect_hint.configure(text="JSON 源用点路径，不做页面识别")
            if self._optional.winfo_manager():
                self._optional.pack_forget()
            self._render_var.set(False)
            self._render_check.configure(state="disabled")
            for row in (
                self._wait_row,
                self._render_wait_row,
                self._actions_row,
                self._detail_actions_row,
            ):
                self._set_row_state(row, "disabled")
            entry = self._run_entries["max_pages"]
            entry.delete(0, "end")
            entry.insert(0, "1")
            entry.configure(state="disabled")
        else:
            self._container_row["label"].configure(text="容器选择器")
            self._containers_row["label"].configure(text="额外容器")
            hint = self._container_row.get("hint")
            if hint is not None:
                hint.configure(text="一条数据对应的 CSS，如 div.quote")
            picker = self._container_row.get("picker")
            if picker is not None:
                picker.grid()
            self._detect_btn.configure(state="normal")
            if getattr(self, "_api_btn", None) is not None:
                self._api_btn.configure(state="normal")
            self._detect_hint.configure(text="抓一次页面，自动猜容器和字段")
            if not self._optional.winfo_manager():
                self._optional.pack(fill="x", before=self._extra_wrap)
            self._render_check.configure(state="normal")
            for row in (
                self._wait_row,
                self._render_wait_row,
                self._actions_row,
                self._detail_actions_row,
            ):
                self._set_row_state(row, "normal")
            self._run_entries["max_pages"].configure(state="normal")

    # ----- UI helpers -----

    def _card(self, parent: tk.Misc, title: str) -> tk.Frame:
        wrap = card(parent)
        wrap.pack(fill="x", pady=(0, GAP))
        self._section_cards[title] = wrap
        inner = tk.Frame(wrap, bg=CARD)
        inner.pack(fill="x", padx=CARD_X, pady=CARD_Y)
        section_label(inner, title).pack(anchor="w", pady=(0, 12))
        return inner

    def _entry(
        self,
        parent: tk.Misc,
        key: str,
        label: str,
        value: str,
        *,
        readonly: bool = False,
        hint: str = "",
        picker: Optional[str] = None,
    ) -> Dict[str, Optional[tk.Widget]]:
        box = tk.Frame(parent, bg=CARD)
        box.pack(fill="x", pady=(0, 8))
        box.columnconfigure(1, weight=1)
        label_widget = tk.Label(
            box,
            text=label,
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            width=15,
            anchor="w",
        )
        label_widget.grid(row=0, column=0, sticky="w", padx=(0, 10))
        var = tk.StringVar(value=value)
        self.vars[key] = var
        state = "readonly" if readonly else "normal"
        entry_widget = ttk.Entry(box, textvariable=var, state=state, font=FONT)
        entry_widget.grid(row=0, column=1, sticky="ew")
        picker_widget: Optional[tk.Widget] = None
        if picker:
            picker_widget = link_button(box, "点选", lambda: self._pick_for(var, picker))
            picker_widget.grid(row=0, column=2, sticky="w", padx=(8, 0))
        hint_widget: Optional[tk.Widget] = None
        if hint:
            hint_widget = tk.Label(
                box,
                text=hint,
                font=FONT_SMALL,
                fg=FAINT,
                bg=CARD,
                anchor="w",
            )
            hint_widget.grid(row=1, column=1, sticky="w", pady=(4, 0))
        return {
            "label": label_widget,
            "entry": entry_widget,
            "picker": picker_widget,
            "hint": hint_widget,
        }

    def _text(
        self,
        parent: tk.Misc,
        key: str,
        label: str,
        value: str,
        hint: str = "",
        height: int = 3,
    ) -> Dict[str, Optional[tk.Widget]]:
        box = tk.Frame(parent, bg=CARD)
        box.pack(fill="x", pady=(0, 8))
        box.columnconfigure(1, weight=1)
        label_widget = tk.Label(
            box,
            text=label,
            font=FONT_SMALL,
            fg=MUTED,
            bg=CARD,
            width=15,
            anchor="nw",
        )
        label_widget.grid(row=0, column=0, sticky="nw", padx=(0, 10))
        holder = tk.Frame(
            box, bg=INPUT_BG, highlightbackground=BORDER, highlightthickness=1
        )
        holder.grid(row=0, column=1, sticky="ew")
        txt = tk.Text(
            holder,
            height=height,
            font=FONT,
            wrap="word",
            bg=INPUT_BG,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            bd=0,
            padx=8,
            pady=6,
            highlightthickness=0,
        )
        txt.insert("1.0", value)
        txt.pack(fill="both", expand=True)
        self.vars[key] = txt  # type: ignore[assignment]
        hint_widget: Optional[tk.Widget] = None
        if hint:
            hint_widget = tk.Label(
                box,
                text=hint,
                font=FONT_SMALL,
                fg=FAINT,
                bg=CARD,
                anchor="w",
            )
            hint_widget.grid(row=1, column=1, sticky="w", pady=(4, 0))
        return {"label": label_widget, "holder": holder, "text": txt, "hint": hint_widget}

    def _set_row_state(
        self, row: Dict[str, Optional[tk.Widget]], state: str
    ) -> None:
        """统一启用/禁用一行控件（Entry、点选按钮、多行文本）。"""
        for key in ("entry", "picker", "text"):
            widget = row.get(key)
            if widget is not None:
                widget.configure(state=state)

    def _center(self) -> None:
        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"+{(sw - w) // 2}+{(sh - h) // 4}")

    def _open_yaml_file(self) -> None:
        if self.open_yaml:
            self.open_yaml()

    def _collect(self) -> tuple[str, Dict[str, Any]]:
        def val(key: str) -> Any:
            var = self.vars[key]
            if isinstance(var, tk.Text):
                return var.get("1.0", "end").strip()
            if isinstance(var, tk.BooleanVar):
                return bool(var.get())
            return var.get()

        key = str(val("key")).strip()
        values = {
            "key": key,
            "name": str(val("name")).strip() or key,
            "source": self._source_mode,
            "start_urls": val("start_urls"),
            "container": val("container"),
            "containers": val("containers"),
            "list_fields": self.list_fields.get_rows(),
            "next_selector": val("next_selector"),
            "next_attr": val("next_attr"),
            "detail_url_from": val("detail_url_from"),
            "detail_fields": self.detail_fields.get_rows(),
            "unique_by": val("unique_by"),
            "max_pages": val("max_pages"),
            "delay": val("delay"),
            "jitter": val("jitter"),
            "timeout": val("timeout"),
            "retries": val("retries"),
            "respect_robots": val("respect_robots"),
            "output": val("output"),
            "encoding": val("encoding"),
            "render": val("render"),
            "wait_selector": val("wait_selector"),
            "render_wait": val("render_wait"),
            "actions": val("actions"),
            "detail_actions": val("detail_actions"),
            "header_preset": _preset_value(val("header_preset")),
            "strict_delay": val("strict_delay"),
            "include_frames": val("include_frames"),
            "include_shadow": val("include_shadow"),
            "max_consecutive_errors": val("max_consecutive_errors"),
            "download_url_from": val("download_url_from"),
            "download_dir": val("download_dir"),
            "download_name": val("download_name"),
            "download_ext": val("download_ext"),
            "download_max_kb": val("download_max_kb"),
            "download_concurrency": val("download_concurrency"),
        }
        site = site_dict_from_form(values, self._base_site)
        return key, site


    # ----- 自动识别 / 点选 -----

    def _first_start_url(self) -> str:
        var = self.vars["start_urls"]
        raw = var.get("1.0", "end") if isinstance(var, tk.Text) else var.get()
        urls = [u.strip() for u in re.split(r"[\n,]+", raw) if u.strip()]
        return urls[0] if urls else ""

    def _pick_for(self, target: tk.StringVar, scope: str) -> None:
        """打开浏览器点选元素，把生成的选择器写回 target。"""
        url = self._first_start_url()
        if not url.lower().startswith(("http://", "https://")):
            messagebox.showinfo(
                "先填网址",
                "先在「起始 URL」里填一个列表页地址（http/https），再点「点选」。",
                parent=self,
            )
            return

        container = ""
        note = ""
        mode = "unique"
        if scope == "container":
            mode = "pattern"
        elif scope == "list":
            container = (self.vars["container"].get() or "").strip()
            if not container:
                note = "还没填容器选择器，这次生成的是全页选择器；建议先点选容器。"
        elif scope == "detail":
            note = "详情字段在详情页生效：可以在浏览器地址栏打开一条详情页再点选。"

        PickerDialog(
            self,
            url=url,
            container=container,
            note=note,
            mode=mode,
            on_pick=lambda result: target.set(result.selector),
        )

    def _autodetect(self) -> None:
        raw = self.vars["start_urls"].get()
        urls = [u.strip() for u in re.split(r"[\n,]+", raw) if u.strip()]
        if not urls:
            messagebox.showinfo(
                "先填网址",
                "在上面「起始 URL」里填一个列表页地址，再点自动识别。",
                parent=self,
            )
            return

        try:
            timeout = float(self.vars["timeout"].get() or 20)
            delay = float(self.vars["delay"].get() or 1.0)
        except (TypeError, ValueError):
            timeout, delay = 20.0, 1.0
        if delay > 1.5:
            # 只抓一页做识别，不必按正式抓取的间隔等
            delay = 1.0

        self.configure(cursor="watch")
        self.update_idletasks()
        try:
            result = detect_from_url(
                urls[0],
                respect_robots=bool(self.vars["respect_robots"].get()),
                timeout=timeout,
                delay=delay,
                render=bool(self.vars["render"].get()),
            )
        except Exception as exc:  # noqa: BLE001 - FetchError 已带可读信息
            messagebox.showerror("识别失败", str(exc), parent=self)
            return
        finally:
            self.configure(cursor="")

        if not result.candidates:
            messagebox.showinfo(
                "没识别到列表",
                "页面里没有明显的重复结构。\n\n"
                "常见原因：\n"
                "· 列表由 JS 渲染，静态 HTML 里没有数据\n"
                "· 每条数据没有统一的外层标签\n\n"
                "可以勾选「JS 渲染」后再试，或手动填写容器选择器。",
                parent=self,
            )
            return

        AutoDetectDialog(self, result, self._apply_detected)

    def _apply_detected(self, candidate: Candidate, next_selector: Optional[str]) -> None:
        self.vars["container"].set(candidate.container)
        self.list_fields.set_rows(fields_from_yaml(candidate.fields))
        if next_selector:
            self.vars["next_selector"].set(next_selector)
            self.vars["next_attr"].set("href")

    # ----- 接口识别（XHR） -----

    def _probe_api(self) -> None:
        """打开页面，捕获它自己发出的 JSON 请求；选中后回填成 json 站点。"""
        raw = self.vars["start_urls"].get()
        urls = [u.strip() for u in re.split(r"[\n,]+", raw) if u.strip()]
        if not urls or not urls[0].startswith(("http://", "https://")):
            messagebox.showinfo(
                "先填网址",
                "先在「起始 URL」里填一个页面地址（http/https），再点「识别接口」。",
                parent=self,
            )
            return
        if getattr(self, "_api_busy", False):
            return
        url = urls[0]
        self._api_busy = True
        self._api_result: Dict[str, Any] = {}
        self._detect_hint.configure(text="正在打开页面，捕获 JSON 接口…")

        def worker() -> None:
            from ..cdp import BrowserError, CDPBrowser
            from ..har import analyze_response

            try:
                browser = CDPBrowser(headless=True, timeout=30)
                try:
                    browser.navigate(
                        url,
                        wait_until="domcontentloaded",
                        timeout=30,
                        render_wait=2500,
                        capture=True,
                    )
                    captured = browser.captured_json()
                finally:
                    browser.close()
            except BrowserError as exc:
                self._api_result["error"] = str(exc)
                return
            except Exception as exc:  # noqa: BLE001 - 界面里给出可读信息
                self._api_result["error"] = f"捕获失败：{exc}"
                return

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
                    origin="probe",
                )
                if candidate is not None:
                    candidates.append(candidate)
            seen: set[tuple[str, str]] = set()
            unique = []
            for candidate in sorted(candidates, key=lambda row: row.score, reverse=True):
                marker = (candidate.method, candidate.url)
                if marker in seen:
                    continue
                seen.add(marker)
                unique.append(candidate)
            self._api_result["candidates"] = unique

        threading.Thread(target=worker, daemon=True).start()
        self.after(250, self._poll_api)

    def _poll_api(self) -> None:
        if not self.winfo_exists():
            return
        if self._api_result.get("error"):
            self._api_busy = False
            self._detect_hint.configure(text="抓一次页面，自动猜容器和字段")
            messagebox.showerror("识别接口失败", str(self._api_result["error"]), parent=self)
            return
        candidates = self._api_result.get("candidates")
        if candidates is None:
            self.after(250, self._poll_api)
            return
        self._api_busy = False
        self._detect_hint.configure(
            text=f"捕获到 {len(candidates)} 个 JSON 接口" if candidates
            else "没捕获到 JSON 接口"
        )
        if not candidates:
            messagebox.showinfo(
                "没发现接口",
                "页面没有发出 JSON 请求。\n\n"
                "需要点击「加载更多」或登录后才发请求的页面，建议：\n"
                "· 浏览器 F12 → Network 里操作一遍，导出 HAR，用命令 crawler har 导入；\n"
                "· 或在站点配置里用 render + actions 先点再抓。",
                parent=self,
            )
            return
        if len(candidates) == 1:
            self._apply_api_candidate(candidates[0])
            return
        ApiPickDialog(self, candidates, self._apply_api_candidate)

    def _apply_api_candidate(self, candidate: Any) -> None:
        """把选中的接口填进表单；request / headers 这类表单没有的键留在 base 里。"""
        from ..har import build_site_dict, default_key

        key = (self.vars["key"].get() or "").strip() or default_key(candidate)
        name = (self.vars["name"].get() or "").strip()
        site = build_site_dict(candidate, key, name=name, pages=1)
        values = form_values_from_site(key, site)
        self._source_var.set("JSON 接口")
        self._on_source_change()
        text = self.vars["start_urls"]
        text.delete("1.0", "end")
        text.insert("1.0", values["start_urls"])
        self.vars["container"].set(values["container"])
        self.list_fields.set_rows(values["list_fields"])
        self.vars["output"].set(values["output"])
        if not name:
            self.vars["name"].set(key)
        merged = dict(self._base_site or {})
        merged.update(site)
        self._base_site = merged
        self._detect_hint.configure(
            text=f"已填入 {candidate.container} · {len(candidate.fields)} 个字段"
        )
        messagebox.showinfo(
            "已填入接口",
            "接口已填进表单；保存前建议点「检查选择器」验证条数。\n"
            "请求头 / POST 体会在保存时一并写入。",
            parent=self,
        )

    def _validate_selectors(self) -> None:
        """Build a temporary SiteConfig from the form and run a one-page check."""
        import tempfile
        from pathlib import Path as _Path

        try:
            key, site_dict = self._collect()
        except (ValueError, ConfigError) as exc:
            messagebox.showerror("表单不完整", str(exc), parent=self)
            return

        try:
            with tempfile.TemporaryDirectory() as tmp:
                path = _Path(tmp) / "sites.yaml"
                write_yaml_doc(path, {"defaults": {}, "sites": {key: site_dict}})
                site = load_config(path).get(key)
        except (ConfigError, OSError, ValueError) as exc:
            messagebox.showerror("无法检查", str(exc), parent=self)
            return

        # polite small delay for manual checks
        if site.delay > 1.5:
            site.delay = 1.0

        self.configure(cursor="watch")
        self.update_idletasks()
        try:
            report = run_selector_check(site, show=3, respect_robots=site.respect_robots)
        finally:
            self.configure(cursor="")

        SelectorCheckDialog(
            self,
            report,
            title=(
                f"字段检查 · {key}" if site.source == "json"
                else f"选择器检查 · {key}"
            ),
        )

    def _save(self) -> None:
        try:
            key, site = self._collect()
            existing = key in load_yaml_doc(self.config_path).get("sites", {})
            if existing and not self.is_edit:
                raise ValueError(f"站点 key 已存在：{key}")
            upsert_site(self.config_path, key, site, replace=True)
        except (ValueError, ConfigError, OSError, yaml.YAMLError) as exc:
            messagebox.showerror("无法保存", str(exc), parent=self)
            return

        messagebox.showinfo(
            "已保存",
            f"站点 {key} 已写入\n{self.config_path}",
            parent=self,
        )
        self.on_saved(key)
        self.destroy()


class SiteWizard(SiteEditor):
    """Backward-compatible alias: always opens in create mode."""

    def __init__(
        self,
        master: tk.Misc,
        config_path: Path,
        on_saved: Callable[[str], None],
        open_yaml: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(
            master, config_path, on_saved, edit_key=None, open_yaml=open_yaml
        )
