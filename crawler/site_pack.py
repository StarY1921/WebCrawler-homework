"""可分享的离线站点包：一个 zip 里装站点配置、样本页面和一段说明。

同学拿到 zip 后导入，站点写进 ``sites.yaml``，HTML / JSON 样本写进
``data/fixtures/<站点>/``。起始地址改成 ``http://pack.invalid/...``，
抓取时按路径读这些文件，不再访问原网站。

包本身是模板市场的一种搬运方式：``site.yaml`` 用模板文档（``id`` / ``name`` /
``site``），也可以是只含一个站点的 ``sites.yaml``。不下载远端代码、不执行
包里的脚本、不做签名或商店。
"""

from __future__ import annotations

import os
import stat
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Dict, Iterable, List, Sequence, Tuple
from urllib.parse import unquote, urlparse

import yaml

from .login import state_base_dir

PACK_HOST = "pack.invalid"
PACK_ORIGIN = f"http://{PACK_HOST}"
SITE_MEMBERS = ("site.yaml", "site.yml")
README_MEMBER = "README.md"
FIXTURES_PREFIX = "fixtures/"
FIXTURE_SUFFIXES = {".html", ".htm", ".json", ".xml", ".txt"}
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_PACK_BYTES = 32 * 1024 * 1024
MAX_FILES = 400


class SitePackError(ValueError):
    """站点包缺失、路径不安全，或里面的站点配置校验失败。"""


@dataclass
class PackPayload:
    """从 zip 读出的三块内容：模板文档、说明、样本文件（相对路径 + 字节）。"""

    document: dict
    readme: str
    files: List[Tuple[str, bytes]]


def project_dir(config_path: str | Path) -> Path:
    """配置所在的项目目录。``config/sites.yaml`` 时取上一级，与登录态一致。"""
    return state_base_dir(Path(config_path))


def resolve_fixtures_spec(spec: str, config_path: str | Path | None = None) -> str:
    """把样本目录解析成绝对路径。已经是绝对路径时原样规范化。"""
    text = str(spec or "").strip()
    if not text:
        return ""
    path = Path(text).expanduser()
    if path.is_absolute():
        return str(path.resolve())
    if config_path is not None:
        return str((project_dir(config_path) / path).resolve())
    for base in (Path.cwd(),):
        candidate = (base / path).resolve()
        if candidate.is_dir():
            return str(candidate)
    return str((Path.cwd() / path).resolve())


def pack_url(relative: str) -> str:
    """样本相对路径 → 只在本地解析的起始地址。"""
    rel = relative.replace("\\", "/").lstrip("/")
    return f"{PACK_ORIGIN}/{rel}"


def installed_fixtures_rel(site_key: str) -> str:
    return f"data/fixtures/{site_key}"


def locate_fixture(root: str | Path, url: str) -> Path:
    """把请求 URL 的路径映射到样本文件。越界或缺失时抛 :class:`SitePackError`。"""
    base = Path(root).resolve()
    relative = _url_relative(url)
    candidate = (base / Path(*PurePosixPath(relative).parts)).resolve()
    if candidate != base and base not in candidate.parents:
        raise SitePackError(f"样本路径越界：{url}")
    if not candidate.is_file():
        raise SitePackError(f"离线样本里没有 {relative}（目录 {base}）")
    return candidate


def collect_fixture_files(directory: str | Path) -> List[Path]:
    """样本目录下可打包的 HTML / JSON 等文件，相对路径保持原样。"""
    root = Path(directory).expanduser()
    if not root.is_dir():
        raise SitePackError(f"样本目录不存在：{root}")
    files: List[Path] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.name.startswith("."):
            continue
        if path.suffix.lower() not in FIXTURE_SUFFIXES:
            continue
        relative = path.relative_to(root).as_posix()
        if ".." in PurePosixPath(relative).parts:
            continue
        files.append(path)
    if not files:
        raise SitePackError(
            f"没有可打包的样本。请用 --fixtures 指定放有 HTML / JSON 的目录（当前：{root}）"
        )
    return files


def match_fixture(url: str, relatives: Iterable[str]) -> str:
    """起始地址对应哪一个样本相对路径。"""
    text = str(url or "").strip()
    if not text:
        raise SitePackError("起始地址为空")
    if "{" in text:
        raise SitePackError(f"起始地址含占位符，不能收成离线样本：{text}")
    parsed = urlparse(text)
    if parsed.scheme not in ("http", "https"):
        raise SitePackError(f"起始地址需要 http(s)：{text}")
    rels = {item.replace("\\", "/").lstrip("/") for item in relatives}
    relative = unquote(parsed.path or "").lstrip("/")
    if relative in rels:
        return relative
    name = PurePosixPath(relative).name if relative else ""
    matches = [item for item in sorted(rels) if PurePosixPath(item).name == name and name]
    if len(matches) == 1:
        return matches[0]
    hint = "、".join(sorted(rels)[:6]) or "（空）"
    raise SitePackError(
        f"起始地址在样本里没有对应文件：{text}（按路径 {relative or '/'} 查找；"
        f"已有 {hint}）"
    )


def export_site_pack(
    config_path: str | Path,
    site_key: str,
    dest: str | Path,
    *,
    fixtures: str | Path | None = None,
    name: str = "",
    description: str = "",
) -> Path:
    """把现有站点打成 zip。样本来自 ``fixtures`` 参数，或站点已配置的目录。"""
    from .templates import TemplateError, load_template_file, site_to_template

    config_file = Path(config_path)
    key = str(site_key or "").strip()
    sites = _read_sites(config_file)
    if key not in sites or not isinstance(sites[key], dict):
        available = "、".join(sorted(str(item) for item in sites)) or "（空）"
        raise SitePackError(f"未找到站点 {key!r}，可选：{available}")
    raw_site = sites[key]
    source_dir = _fixture_source(raw_site, config_file, fixtures)
    files = collect_fixture_files(source_dir)
    relatives = [path.relative_to(source_dir).as_posix() for path in files]
    site = _offline_site(raw_site, relatives)
    title = str(name or site.get("name") or key).strip() or key
    summary = str(description or "").strip() or (
        f"从站点 {key} 导出的离线样本包，导入后不访问原网站。"
    )
    doc = site_to_template(
        key,
        site,
        name=title,
        category="自定义",
        description=summary,
        tags=["离线"],
    )
    text = yaml.safe_dump(doc, allow_unicode=True, sort_keys=False)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            draft = Path(tmp) / "site.yaml"
            draft.write_text(text, encoding="utf-8")
            load_template_file(draft)
    except TemplateError as exc:
        raise SitePackError(str(exc)) from exc
    readme = render_readme(title, summary, key)
    target = Path(dest)
    if target.suffix.lower() != ".zip":
        target = target.with_suffix(".zip")
    _write_zip(target, text, readme, source_dir, files)
    return target


def import_site_pack(
    config_path: str | Path,
    source: str | Path,
    *,
    key: str = "",
    keep_existing: bool = False,
    base_dir: str | Path | None = None,
) -> Dict[str, object]:
    """导入 zip：安装站点、写入样本，并在模板目录留一份副本。"""
    from .config import ConfigError
    from .templates import (
        KEY_RE,
        TemplateError,
        export_template_file,
        install_template,
        load_template_file,
        save_user_template,
        site_to_template,
    )

    config_file = Path(config_path)
    project = Path(base_dir) if base_dir else project_dir(config_file)
    payload = read_pack(Path(source))
    try:
        loaded = _load_pack_document(payload)
    except TemplateError as exc:
        raise SitePackError(str(exc)) from exc
    site_key = str(key or loaded.id).strip()
    if not KEY_RE.match(site_key):
        raise SitePackError(
            f"站点 key 不合法：{site_key!r}（字母或下划线开头，只含字母数字下划线）"
        )
    existing = _existing_site_keys(config_file)
    if keep_existing and site_key in existing:
        return {
            "key": site_key,
            "added": 0,
            "updated": 0,
            "skipped": 1,
            "total": len(existing),
            "files": 0,
            "fixtures": "",
        }

    relatives = [rel for rel, _blob in payload.files]
    prepared = _offline_site(loaded.site, relatives)
    prepared["fixtures"] = installed_fixtures_rel(site_key)
    if not prepared.get("name"):
        prepared["name"] = loaded.name
    doc = site_to_template(
        site_key,
        prepared,
        name=loaded.name,
        category=loaded.category,
        description=loaded.description or readme_summary(payload.readme),
        tags=loaded.tags,
        requires=loaded.requires,
    )
    try:
        with tempfile.TemporaryDirectory() as tmp:
            draft = Path(tmp) / f"{site_key}.yaml"
            export_template_file(draft, doc)
            template = load_template_file(draft)
    except TemplateError as exc:
        raise SitePackError(str(exc)) from exc

    dest_root = project / "data" / "fixtures" / site_key
    staging = dest_root.with_name(dest_root.name + ".incoming")
    try:
        _write_fixture_tree(staging, payload.files)
        summary = install_template(
            config_file, template, key=site_key, keep_existing=keep_existing
        )
    except (TemplateError, ConfigError, OSError) as exc:
        _remove_tree(staging)
        if isinstance(exc, SitePackError):
            raise
        raise SitePackError(str(exc)) from exc
    _swap_fixture_tree(staging, dest_root)
    try:
        save_user_template(project, doc)
    except (TemplateError, OSError) as exc:
        raise SitePackError(str(exc)) from exc
    return {
        "key": site_key,
        "added": summary["added"],
        "updated": summary["updated"],
        "skipped": summary["skipped"],
        "total": summary["total"],
        "files": len(payload.files),
        "fixtures": installed_fixtures_rel(site_key),
    }


def read_pack(path: Path) -> PackPayload:
    """读取并检查 zip。路径越界、超限、缺文件都会拒绝，不会把内容写到包外。"""
    if not path.is_file():
        raise SitePackError(f"站点包不存在：{path}")
    if path.suffix.lower() != ".zip":
        raise SitePackError(f"站点包需要是 .zip 文件：{path}")
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise SitePackError(f"无法读取 zip：{exc}") from exc
    with archive:
        infos = _checked_infos(archive)
        site_name = _one_of(infos, SITE_MEMBERS, "site.yaml")
        if README_MEMBER not in infos:
            raise SitePackError("站点包缺少 README.md")
        fixture_names = _fixture_names(infos)
        if not fixture_names:
            raise SitePackError("站点包的 fixtures/ 里没有 HTML 或 JSON 样本")
        site_text = _read_text(archive, site_name)
        readme = _read_text(archive, README_MEMBER).strip()
        if not readme:
            raise SitePackError("README.md 是空的")
        try:
            document = yaml.safe_load(site_text) or {}
        except yaml.YAMLError as exc:
            raise SitePackError(f"site.yaml 格式不对：{exc}") from exc
        if not isinstance(document, dict):
            raise SitePackError("site.yaml 顶层应为映射")
        files = [(name[len(FIXTURES_PREFIX):], _read_bytes(archive, name)) for name in fixture_names]
    document = _as_template_document(document, readme)
    return PackPayload(document=document, readme=readme, files=files)


def render_readme(name: str, description: str, site_key: str) -> str:
    return (
        f"# {name}\n\n"
        f"{description}\n\n"
        "这个 zip 是一份离线站点包：里面有站点配置和样本页面，"
        "导入后可以不访问原网站就复现一次抓取。\n\n"
        "## 导入后怎么跑\n\n"
        "```text\n"
        "python -m crawler templates import-pack <本文件>\n"
        f"python -m crawler run {site_key}\n"
        "```\n\n"
        f"样本会装到 `data/fixtures/{site_key}/`。"
        f"起始地址使用 `http://{PACK_HOST}/...`，"
        "抓取时直接读这些文件，不会去连这个域名。\n"
    )


def readme_summary(text: str) -> str:
    """取说明的第一段，当作模板 description。"""
    paragraph: List[str] = []
    for line in str(text or "").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("```"):
            if paragraph:
                break
            continue
        paragraph.append(stripped)
    summary = " ".join(paragraph).strip()
    if len(summary) > 240:
        summary = summary[:239] + "…"
    return summary or "离线站点包"


# ---------------------------------------------------------------------------
# 内部
# ---------------------------------------------------------------------------


def _offline_site(raw_site: dict, relatives: Sequence[str]) -> dict:
    """复制站点配置，把起始地址改到包内样本，并关掉会去访问网络的开关。"""
    import copy

    if not isinstance(raw_site, dict):
        raise SitePackError("站点配置应为映射")
    site = copy.deepcopy(raw_site)
    urls = site.get("start_urls") or []
    if isinstance(urls, str):
        urls = [urls]
    if not isinstance(urls, list) or not urls:
        raise SitePackError("这个站点没有 start_urls，站点包需要至少一个起始页样本")
    site["start_urls"] = [pack_url(match_fixture(str(url), relatives)) for url in urls]
    site.pop("fixtures", None)
    site["respect_robots"] = False
    site["delay"] = 0
    site["jitter"] = 0
    site["retries"] = 0
    return site


def _fixture_source(raw_site: dict, config_path: Path, explicit: str | Path | None) -> Path:
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_absolute():
            path = (Path.cwd() / path).resolve()
        return path
    raw = raw_site.get("fixtures")
    if isinstance(raw, str) and raw.strip():
        return Path(resolve_fixtures_spec(raw.strip(), config_path))
    raise SitePackError("没有可打包的样本。请用 --fixtures 指定放有 HTML / JSON 的目录")


def _as_template_document(raw: dict, readme: str) -> dict:
    """模板文档原样通过；单个站点的 sites.yaml 包一层模板元信息。"""
    if "site" in raw and "id" in raw:
        doc = dict(raw)
        if not str(doc.get("description") or "").strip():
            doc["description"] = readme_summary(readme)
        return doc
    sites = raw.get("sites")
    if isinstance(sites, dict) and len(sites) == 1:
        key, site = next(iter(sites.items()))
        if not isinstance(site, dict):
            raise SitePackError("sites 里的站点配置应为映射")
        return {
            "id": str(key),
            "name": str(site.get("name") or key),
            "category": "自定义",
            "description": readme_summary(readme),
            "tags": ["离线"],
            "requires": [],
            "site": site,
        }
    raise SitePackError(
        "site.yaml 需要是模板（id + site），或只含一个站点的配置（sites 下只有一项）"
    )


def _load_pack_document(payload: PackPayload):
    from .templates import load_template_file

    text = yaml.safe_dump(payload.document, allow_unicode=True, sort_keys=False)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "site.yaml"
        path.write_text(text, encoding="utf-8")
        return load_template_file(path)


def _read_sites(config_path: Path) -> dict:
    try:
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    except OSError as exc:
        raise SitePackError(f"读取配置失败：{config_path}（{exc}）") from exc
    except yaml.YAMLError as exc:
        raise SitePackError(f"配置 YAML 格式不对：{exc}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("sites"), dict):
        raise SitePackError(f"配置里没有 sites：{config_path}")
    return raw["sites"]


def _existing_site_keys(config_path: Path) -> set:
    if not config_path.is_file():
        return set()
    try:
        return set(_read_sites(config_path))
    except SitePackError:
        return set()


def _write_zip(
    dest: Path,
    site_text: str,
    readme: str,
    source_dir: Path,
    files: Sequence[Path],
) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    temporary = dest.with_name(dest.name + ".tmp")
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(SITE_MEMBERS[0], site_text)
            archive.writestr(README_MEMBER, readme)
            for path in files:
                relative = path.relative_to(source_dir).as_posix()
                archive.write(path, FIXTURES_PREFIX + relative)
        os.replace(temporary, dest)
    except Exception:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _write_fixture_tree(dest_root: Path, files: Sequence[Tuple[str, bytes]]) -> None:
    _remove_tree(dest_root)
    dest_root.mkdir(parents=True, exist_ok=True)
    root = dest_root.resolve()
    for relative, blob in files:
        target = (dest_root / Path(*PurePosixPath(relative).parts)).resolve()
        if target != root and root not in target.parents:
            raise SitePackError(f"样本路径越界：{relative}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob)


def _swap_fixture_tree(staging: Path, dest_root: Path) -> None:
    """安装成功后再替换旧样本，校验失败时留下原来的目录。"""
    backup = dest_root.with_name(dest_root.name + ".bak")
    _remove_tree(backup)
    if dest_root.exists():
        dest_root.rename(backup)
    try:
        staging.rename(dest_root)
    except OSError:
        if backup.exists() and not dest_root.exists():
            backup.rename(dest_root)
        _remove_tree(staging)
        raise
    _remove_tree(backup)


def _remove_tree(path: Path) -> None:
    import shutil

    if path.exists():
        shutil.rmtree(path, ignore_errors=True)


def _checked_infos(archive: zipfile.ZipFile) -> Dict[str, zipfile.ZipInfo]:
    infos = [info for info in archive.infolist() if not info.is_dir()]
    if len(infos) > MAX_FILES:
        raise SitePackError(f"站点包文件超过 {MAX_FILES} 个，已拒绝")
    found: Dict[str, zipfile.ZipInfo] = {}
    total = 0
    for info in infos:
        name = _safe_name(info)
        if name in found:
            raise SitePackError(f"站点包里有重复文件：{name}")
        if info.file_size > MAX_FILE_BYTES:
            raise SitePackError(f"样本文件超过 {MAX_FILE_BYTES // (1024 * 1024)} MB：{name}")
        total += max(0, info.file_size)
        if total > MAX_PACK_BYTES:
            raise SitePackError(
                f"站点包超过 {MAX_PACK_BYTES // (1024 * 1024)} MB，已拒绝"
            )
        found[name] = info
    return found


def _safe_name(info: zipfile.ZipInfo) -> str:
    name = str(info.filename or "").replace("\\", "/")
    if not name or name.endswith("/"):
        raise SitePackError(f"站点包路径不合法：{info.filename!r}")
    if "\x00" in name or name.startswith("/") or ":" in PurePosixPath(name).parts[0]:
        raise SitePackError(f"站点包路径不合法：{info.filename!r}")
    parts = PurePosixPath(name).parts
    if ".." in parts or any(part in ("", ".") for part in parts):
        raise SitePackError(f"站点包路径越界：{info.filename!r}")
    mode = info.external_attr >> 16
    if stat.S_ISLNK(mode):
        raise SitePackError(f"站点包不接受符号链接：{name}")
    return name


def _one_of(infos: Dict[str, zipfile.ZipInfo], choices: Sequence[str], label: str) -> str:
    found = [name for name in choices if name in infos]
    if len(found) != 1:
        raise SitePackError(f"站点包需要正好一个 {label}")
    return found[0]


def _fixture_names(infos: Dict[str, zipfile.ZipInfo]) -> List[str]:
    names: List[str] = []
    allowed = set(SITE_MEMBERS) | {README_MEMBER}
    for name in infos:
        if name in allowed:
            continue
        if not name.startswith(FIXTURES_PREFIX) or name == FIXTURES_PREFIX:
            raise SitePackError(f"站点包里有预料之外的文件：{name}")
        relative = name[len(FIXTURES_PREFIX):]
        suffix = PurePosixPath(relative).suffix.lower()
        if suffix not in FIXTURE_SUFFIXES:
            raise SitePackError(f"样本只接受 HTML / JSON 等文本：{name}")
        names.append(name)
    return sorted(names)


def _read_bytes(archive: zipfile.ZipFile, name: str) -> bytes:
    with archive.open(name, "r") as handle:
        blob = handle.read(MAX_FILE_BYTES + 1)
    if len(blob) > MAX_FILE_BYTES:
        raise SitePackError(f"样本文件超过 {MAX_FILE_BYTES // (1024 * 1024)} MB：{name}")
    return blob


def _read_text(archive: zipfile.ZipFile, name: str) -> str:
    blob = _read_bytes(archive, name)
    try:
        return blob.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SitePackError(f"{name} 不是 UTF-8 文本") from exc


def _url_relative(url: str) -> str:
    parsed = urlparse(str(url or "").strip())
    if parsed.scheme not in ("http", "https"):
        raise SitePackError(f"离线样本只接受 http(s) 地址：{url}")
    relative = unquote(parsed.path or "").lstrip("/")
    if not relative or relative.endswith("/"):
        raise SitePackError(f"离线样本里没有这个地址：{url}")
    parts = PurePosixPath(relative).parts
    if ".." in parts or any(part in ("", ".") for part in parts):
        raise SitePackError(f"样本路径越界：{url}")
    return relative
