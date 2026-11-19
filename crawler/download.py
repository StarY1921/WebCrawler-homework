"""附件下载：把条目里的文件地址存到本地目录。

只做"下载 + 落盘 + 去重"，不做断点续传（文件一般不大，失败重跑即可）。
命名优先用配置里的模板（支持条目字段与 ``{index}``），留空则用 URL 文件名；
同名文件默认加 ``_2`` 后缀，``overwrite: true`` 才直接覆盖。
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import unquote, urlparse

from .config import DownloadRule
from .fetcher import FetchError, Fetcher

_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_CONTENT_EXT = {
    "application/pdf": ".pdf",
    "application/json": ".json",
    "application/zip": ".zip",
    "application/x-zip-compressed": ".zip",
    "application/msword": ".doc",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.ms-excel": ".xls",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.ms-powerpoint": ".ppt",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
    "audio/mpeg": ".mp3",
    "video/mp4": ".mp4",
    "text/plain": ".txt",
    "text/csv": ".csv",
}
_KNOWN_SUFFIX = {
    ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".zip",
    ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".csv",
    ".json", ".mp3", ".mp4", ".wav", ".epub",
}


def sanitize_filename(text: str, fallback: str = "file", limit: int = 120) -> str:
    """去掉 Windows 非法字符与控制字符，限制长度，空值给个兜底名。"""
    name = _UNSAFE.sub("_", str(text or "")).strip(" .")
    name = re.sub(r"\s+", " ", name)
    if not name:
        name = fallback
    return name[:limit]


def _ext_from_url(url: str) -> str:
    suffix = Path(unquote(urlparse(url).path or "")).suffix.lower()
    return suffix if suffix in _KNOWN_SUFFIX else ""


def _filename_from_disposition(header: str) -> str:
    if not header:
        return ""
    match = re.search(r"filename\*\s*=\s*([^;]+)", header, re.I)
    if match:
        text = match.group(1).strip().strip('"')
        if "''" in text:
            text = text.split("''", 1)[1]
        return unquote(text)
    match = re.search(r'filename\s*=\s*"?([^";]+)"?', header, re.I)
    return match.group(1).strip() if match else ""


def format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.2f} MB"


class Downloader:
    """按 DownloadRule 下载附件；统计成功 / 失败 / 字节数。"""

    def __init__(
        self,
        rule: DownloadRule,
        fetcher: Fetcher,
        *,
        logger: Optional[logging.Logger] = None,
        base_dir: Optional[Path] = None,
    ) -> None:
        self.rule = rule
        self.fetcher = fetcher
        self.logger = logger or logging.getLogger(__name__)
        root = Path(rule.directory).expanduser()
        if not root.is_absolute():
            root = Path(base_dir or Path.cwd()) / root
        self.directory = root
        self.saved = 0
        self.failed = 0
        self.skipped = 0
        self.bytes = 0
        self._seen: set[str] = set()
        self._index = 0

    # ------------------------------------------------------------------

    def handle(self, item: Dict[str, Any]) -> Optional[Path]:
        """下载一条数据对应的附件；没有地址或重复时返回 None。"""
        url = str(item.get(self.rule.url_from) or "").strip()
        if not url.startswith(("http://", "https://")):
            self.skipped += 1
            return None
        if url in self._seen:
            self.skipped += 1
            return None
        self._seen.add(url)
        self._index += 1

        try:
            data, content_type, disposition = self.fetcher.get_bytes(
                url, max_size=self.rule.max_size
            )
        except (FetchError, OSError) as exc:
            self.failed += 1
            self.logger.warning("附件下载失败：%s", exc)
            return None
        if len(data) < self.rule.min_size:
            self.skipped += 1
            self.logger.debug(
                "附件太小（%d 字节 < %d），跳过：%s",
                len(data),
                self.rule.min_size,
                url,
            )
            return None

        name = self._name_for(item, url, content_type, disposition)
        ext = self._ext_for(url, content_type, disposition)
        path = self._unique_path(name, ext)
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        except OSError as exc:
            self.failed += 1
            self.logger.warning("附件保存失败 %s：%s", path, exc)
            return None
        self.saved += 1
        self.bytes += len(data)
        self.logger.info("附件已保存：%s（%s）", path.name, format_size(len(data)))
        return path

    # ------------------------------------------------------------------

    def _ext_for(self, url: str, content_type: str, disposition: str) -> str:
        if self.rule.ext:
            return self.rule.ext
        from_disposition = _filename_from_disposition(disposition)
        if from_disposition:
            suffix = Path(from_disposition).suffix.lower()
            if suffix in _KNOWN_SUFFIX:
                return suffix
        ctype = str(content_type or "").split(";", 1)[0].strip().lower()
        if ctype in _CONTENT_EXT:
            return _CONTENT_EXT[ctype]
        return _ext_from_url(url) or ".bin"

    def _name_for(
        self, item: Dict[str, Any], url: str, content_type: str, disposition: str
    ) -> str:
        template = self.rule.name
        if template:
            values = {key: str(value) for key, value in item.items()}
            values["index"] = str(self._index)

            def replace(match: "re.Match[str]") -> str:
                return values.get(match.group(1), "")

            name = re.sub(r"\{([^{}]+)\}", replace, template)
            return sanitize_filename(name, fallback=f"file_{self._index}")
        from_disposition = _filename_from_disposition(disposition)
        if from_disposition:
            return sanitize_filename(
                Path(from_disposition).stem, fallback=f"file_{self._index}"
            )
        stem = Path(unquote(urlparse(url).path or "")).stem
        return sanitize_filename(stem, fallback=f"file_{self._index}")

    def _unique_path(self, name: str, ext: str) -> Path:
        path = self.directory / f"{name}{ext}"
        if self.rule.overwrite or not path.exists():
            return path
        for index in range(2, 1000):
            candidate = self.directory / f"{name}_{index}{ext}"
            if not candidate.exists():
                return candidate
        return self.directory / f"{name}_{self._index}{ext}"

    def summary(self) -> str:
        parts = [f"下载附件 {self.saved} 个"]
        if self.bytes:
            parts.append(f"共 {format_size(self.bytes)}")
        if self.failed:
            parts.append(f"失败 {self.failed}")
        if self.skipped:
            parts.append(f"跳过 {self.skipped}")
        return " · ".join(parts)
