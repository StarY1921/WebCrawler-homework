"""站点模板市场：内置模板 + 用户模板，一键加到 sites.yaml。

模板就是一个 YAML 文件，前半部分是元信息（id / 名称 / 分类 / 标签 / 需要哪些
变量），``site:`` 下面就是原样的站点配置。好处：

* 内置模板跟着程序走（``assets/templates``），打包版也能用；
* 用户导入的模板放 ``data/templates``，同名 id 覆盖内置；
* 添加前会完整跑一遍 ``load_config`` 校验，坏模板不会写进站点配置；
* 从现有站点反向导出模板，方便自己攒模板库或分享。

只搬运配置，不下载远端代码、不执行模板里的任何脚本。
"""

from __future__ import annotations

import copy
import json
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import yaml

from .config import ConfigError, load_config
from .paths import app_base_dir, bundled_root

TEMPLATE_SUFFIXES = (".yaml", ".yml")
KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
DEFAULT_CATEGORY = "其他"


class TemplateError(ValueError):
    """模板文件格式不对或站点配置校验失败。"""


@dataclass
class Template:
    id: str
    name: str
    site: Dict[str, Any]
    category: str = DEFAULT_CATEGORY
    description: str = ""
    tags: List[str] = field(default_factory=list)
    requires: List[str] = field(default_factory=list)
    source: str = ""
    path: Optional[Path] = None

    @property
    def summary(self) -> str:
        bits = [self.category]
        if self.requires:
            bits.append("需要：" + " / ".join(self.requires))
        bits.append(f"{len(self.site.get('list', {}).get('fields', {}))} 个字段")
        return " · ".join(bits)


def builtin_dirs() -> List[Path]:
    """内置模板目录候选：exe 旁 assets → 打包临时目录 → 源码目录。"""
    candidates = [
        app_base_dir() / "assets" / "templates",
        (bundled_root() or Path()) / "assets" / "templates"
        if bundled_root() is not None
        else None,
        Path(__file__).resolve().parent.parent / "assets" / "templates",
    ]
    seen: List[Path] = []
    for path in candidates:
        if path is not None and path.is_dir() and path not in seen:
            seen.append(path)
    return seen


def user_dir(base_dir: str | Path | None) -> Path:
    return Path(base_dir or app_base_dir()) / "data" / "templates"


def _validate_site(site: Any, template_id: str) -> Dict[str, Any]:
    if not isinstance(site, dict) or not site:
        raise TemplateError(f"模板 {template_id}：site 段为空或不是映射")
    path = None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sites.yaml"
            path.write_text(
                yaml.safe_dump(
                    {"sites": {template_id: site}}, allow_unicode=True, sort_keys=False
                ),
                encoding="utf-8",
            )
            load_config(path)
    except ConfigError as exc:
        raise TemplateError(f"模板 {template_id} 的站点配置不合法：{exc}") from exc
    except OSError as exc:  # pragma: no cover - 临时目录都写不了时给出可读信息
        raise TemplateError(f"模板 {template_id} 校验失败：{exc}") from exc
    return site


def load_template_file(path: str | Path, *, source: str = "") -> Template:
    file_path = Path(path)
    try:
        raw = yaml.safe_load(file_path.read_text(encoding="utf-8")) or {}
    except OSError as exc:
        raise TemplateError(f"读取模板失败：{file_path}（{exc}）") from exc
    except yaml.YAMLError as exc:
        raise TemplateError(f"模板 YAML 格式不对：{file_path}（{exc}）") from exc
    if not isinstance(raw, dict):
        raise TemplateError(f"模板顶层应为映射：{file_path}")
    template_id = str(raw.get("id") or "").strip()
    if not KEY_RE.match(template_id):
        raise TemplateError(
            f"模板 id 不合法：{template_id!r}（字母或下划线开头，只含字母数字下划线）"
        )
    name = str(raw.get("name") or template_id).strip()
    site = _validate_site(raw.get("site"), template_id)
    tags = [str(item).strip() for item in (raw.get("tags") or []) if str(item).strip()]
    requires = [
        str(item).strip() for item in (raw.get("requires") or []) if str(item).strip()
    ]
    return Template(
        id=template_id,
        name=name,
        site=copy.deepcopy(site),
        category=str(raw.get("category") or DEFAULT_CATEGORY).strip() or DEFAULT_CATEGORY,
        description=str(raw.get("description") or "").strip(),
        tags=tags,
        requires=requires,
        source=source or file_path.name,
        path=file_path,
    )


def load_templates(
    base_dir: str | Path | None = None,
    *,
    extra_dirs: Sequence[str | Path] = (),
) -> Tuple[List[Template], List[str]]:
    """加载内置 + 用户 + 额外目录的模板；返回 (模板列表, 错误说明)。

    同名 id 后者覆盖前者（用户模板覆盖内置模板），错误只记录不中断。
    """
    directories: List[Tuple[Path, str]] = []
    for path in builtin_dirs():
        directories.append((path, "builtin"))
    for raw in extra_dirs:
        path = Path(raw)
        if path.is_dir():
            directories.append((path, "extra"))
    directories.append((user_dir(base_dir), "user"))

    templates: Dict[str, Template] = {}
    errors: List[str] = []
    for directory, source in directories:
        if not directory.is_dir():
            continue
        for file_path in sorted(directory.iterdir()):
            if file_path.suffix.lower() not in TEMPLATE_SUFFIXES:
                continue
            try:
                template = load_template_file(file_path, source=source)
            except TemplateError as exc:
                errors.append(str(exc))
                continue
            templates[template.id] = template
    ordered = sorted(
        templates.values(),
        key=lambda item: (item.category, item.name.lower(), item.id),
    )
    return ordered, errors


def categories(templates: Sequence[Template]) -> List[str]:
    seen: List[str] = []
    for item in templates:
        if item.category not in seen:
            seen.append(item.category)
    return seen


def filter_templates(
    templates: Sequence[Template], query: str = "", category: str = ""
) -> List[Template]:
    text = str(query or "").strip().lower()
    cat = str(category or "").strip()
    result = []
    for item in templates:
        if cat and item.category != cat:
            continue
        if text:
            haystack = " ".join(
                [item.id, item.name, item.category, item.description, *item.tags]
            ).lower()
            if text not in haystack:
                continue
        result.append(item)
    return result


def target_site(
    template: Template, key: str, *, overwrite_output: bool = True
) -> Dict[str, Any]:
    """生成要写入 sites.yaml 的站点映射：默认把输出前缀改成 data/<key>。"""
    clean = str(key or "").strip()
    if not KEY_RE.match(clean):
        raise TemplateError(
            f"站点 key 不合法：{clean!r}（字母或下划线开头，只含字母数字下划线）"
        )
    site = copy.deepcopy(template.site)
    output = str(site.get("output") or "")
    if overwrite_output and (not output or output.startswith("data/")):
        site["output"] = f"data/{clean}"
    if not site.get("name"):
        site["name"] = template.name
    return site


def install_template(
    config_path: str | Path,
    template: Template,
    *,
    key: str = "",
    keep_existing: bool = False,
) -> Dict[str, Any]:
    """把模板写进 sites.yaml；返回 {"key", "added", "updated", "skipped", "total"}。"""
    from .config_io import import_config

    site_key = str(key or template.id).strip()
    site = target_site(template, site_key)
    fd, temp_name = tempfile.mkstemp(suffix=".yaml", prefix="crawler-template-")
    try:
        with open(fd, "w", encoding="utf-8", closefd=True) as handle:
            yaml.safe_dump(
                {"sites": {site_key: site}},
                handle,
                allow_unicode=True,
                sort_keys=False,
            )
        summary = import_config(
            config_path, temp_name, keep_existing=keep_existing
        )
    finally:
        try:
            Path(temp_name).unlink(missing_ok=True)
        except OSError:
            pass
    return {"key": site_key, **summary}


def template_to_yaml(template: Template) -> str:
    """完整模板的 YAML 文本（界面预览 / CLI show 用）。"""
    doc = {
        "id": template.id,
        "name": template.name,
        "category": template.category,
        "description": template.description,
        "tags": template.tags,
        "requires": template.requires,
        "site": template.site,
    }
    return yaml.safe_dump(doc, allow_unicode=True, sort_keys=False)


def site_to_template(
    site_key: str,
    raw_site: Dict[str, Any],
    *,
    name: str = "",
    category: str = "自定义",
    description: str = "",
    tags: Iterable[str] = (),
    requires: Iterable[str] = (),
) -> Dict[str, Any]:
    """把现有站点配置反向导出成模板文档。"""
    if not isinstance(raw_site, dict):
        raise TemplateError("站点配置应为映射")
    site = copy.deepcopy(raw_site)
    return {
        "id": site_key,
        "name": name or str(site.get("name") or site_key),
        "category": category or "自定义",
        "description": description or f"从站点 {site_key} 导出的模板",
        "tags": [str(item) for item in tags if str(item).strip()],
        "requires": [str(item) for item in requires if str(item).strip()],
        "site": site,
    }


def export_template_file(path: str | Path, doc: Dict[str, Any]) -> Path:
    """写一个模板文件并校验；返回写入路径。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    _validate_site(doc.get("site"), str(doc.get("id") or "template"))
    target.write_text(
        yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    load_template_file(target)  # 再读一遍，保证元信息也合法
    return target


def save_user_template(base_dir: str | Path | None, doc: Dict[str, Any]) -> Path:
    """保存到 data/templates/<id>.yaml，供模板市场下次加载。"""
    clean_id = str(doc.get("id") or "").strip()
    if not KEY_RE.match(clean_id):
        raise TemplateError(f"模板 id 不合法：{clean_id!r}")
    return export_template_file(user_dir(base_dir) / f"{clean_id}.yaml", doc)


def import_template_source(
    base_dir: str | Path | None, source: str, *, timeout: float = 15.0
) -> Path:
    """从本地文件或 http(s) 地址导入一个模板到 data/templates。"""
    text = str(source or "").strip()
    if not text:
        raise TemplateError("需要模板文件路径或 URL")
    if text.startswith(("http://", "https://")):
        import requests

        try:
            resp = requests.get(text, timeout=timeout)
        except requests.exceptions.RequestException as exc:
            raise TemplateError(f"下载模板失败：{exc}") from exc
        if resp.status_code >= 400:
            raise TemplateError(f"下载模板失败：HTTP {resp.status_code}")
        if len(resp.content) > 512 * 1024:
            raise TemplateError("模板文件超过 512 KB，已拒绝")
        raw_text = resp.text
    else:
        path = Path(text).expanduser()
        if not path.is_file():
            raise TemplateError(f"模板文件不存在：{path}")
        raw_text = path.read_text(encoding="utf-8")
    try:
        doc = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        raise TemplateError(f"模板 YAML 格式不对：{exc}") from exc
    if not isinstance(doc, dict):
        raise TemplateError("模板顶层应为映射")
    return save_user_template(base_dir, doc)


def format_template_table(templates: Sequence[Template]) -> str:
    """CLI 模板列表：id / 分类 / 名称 / 需求 / 说明。"""
    if not templates:
        return "没有匹配的模板。"
    lines = [f"{'ID':<22} {'分类':<6} {'名称':<26} 需要 / 说明"]
    lines.append("-" * 96)
    for item in templates:
        needs = "、".join(item.requires) or "—"
        desc = item.description
        if len(desc) > 44:
            desc = desc[:43] + "…"
        lines.append(
            f"{item.id:<22} {item.category:<6} {item.name[:24]:<26} {needs} · {desc}"
        )
    return "\n".join(lines)


def describe_templates_json(templates: Sequence[Template]) -> str:
    payload = [
        {
            "id": item.id,
            "name": item.name,
            "category": item.category,
            "description": item.description,
            "tags": list(item.tags),
            "requires": list(item.requires),
            "source": item.source,
            "fields": list((item.site.get("list") or {}).get("fields") or {}),
        }
        for item in templates
    ]
    return json.dumps({"templates": payload}, ensure_ascii=False, indent=2)
