"""附件下载：把条目里的文件地址存到本地目录。

特性：
* 命名模板（字段 + ``{index}``），留空用 URL 文件名；
* 大小上下限、同名去重、``overwrite`` 开关；
* 断点续传：写入 ``.part`` 中转文件，中断后下次按 HTTP Range 续传；
* 并发：``download.concurrency`` 1–4，写盘与统计加锁，不会互相覆盖；
* 走与抓取相同的登录态 / 代理 / UA / 限速，并遵守 robots。

统计（saved / failed / skipped / bytes / resumed）由 Spider 在收尾时读取。
"""

from __future__ import annotations

import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional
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
    """按 DownloadRule 下载附件；线程安全，支持并发与断点续传。"""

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
        self.concurrency = max(1, min(4, int(rule.concurrency or 1)))
        self.saved = 0
        self.failed = 0
        self.skipped = 0
        self.resumed = 0
        self.bytes = 0
        self._lock = threading.Lock()
        self._seen: set[str] = set()
        self._reserved: set[str] = set()
        self._index = 0
        self._futures: List[Any] = []
        self._executor: Optional[ThreadPoolExecutor] = (
            ThreadPoolExecutor(max_workers=self.concurrency, thread_name_prefix="dl")
            if self.concurrency > 1
            else None
        )

    # ------------------------------------------------------------------

    def handle(self, item: Dict[str, Any]) -> Optional[Path]:
        """下载一条数据对应的附件；没有地址或重复时返回 None。

        并发模式下立即返回 None，真正的结果在 ``close()`` 后统计。
        """
        url = str(item.get(self.rule.url_from) or "").strip()
        if not url.startswith(("http://", "https://")):
            self._bump("skipped")
            return None
        with self._lock:
            if url in self._seen:
                self.skipped += 1
                return None
            self._seen.add(url)
            self._index += 1
            index = self._index
        if self._executor is None:
            return self._download(item, url, index)
        self._futures.append(self._executor.submit(self._download, item, url, index))
        return None

    def close(self) -> "Downloader":
        """等待并发任务收尾；调用方随后读取统计。"""
        for future in self._futures:
            try:
                future.result()
            except Exception:  # noqa: BLE001 - 单条失败已在 _download 里计数
                self.logger.debug("附件下载任务异常", exc_info=True)
        self._futures.clear()
        if self._executor is not None:
            self._executor.shutdown(wait=True)
            self._executor = None
        return self

    def _bump(self, field: str, amount: int = 1) -> None:
        with self._lock:
            setattr(self, field, getattr(self, field) + amount)

    def _download(
        self, item: Dict[str, Any], url: str, index: int
    ) -> Optional[Path]:
        name = self._name_for(item, url, "", "", index)
        ext = self._ext_for(url, "", "")
        path = self._reserve_path(name, ext, index)
        try:
            info = self.fetcher.download_to(
                url,
                path,
                max_size=self.rule.max_size,
                resume=True,
            )
        except (FetchError, OSError) as exc:
            self._release_path(path)
            self._bump("failed")
            self.logger.warning("附件下载失败：%s", exc)
            return None

        size = int(info.get("size", 0) or 0)
        if size < self.rule.min_size:
            self._release_path(path)
            self._bump("skipped")
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            self.logger.debug("附件太小（%d 字节），跳过：%s", size, url)
            return None

        path = self._maybe_fix_ext(path, ext, str(info.get("content_type", "")), index)
        with self._lock:
            self.saved += 1
            self.bytes += size
            if info.get("resumed"):
                self.resumed += 1
        self.logger.info("附件已保存：%s（%s）", path.name, format_size(size))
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
        self,
        item: Dict[str, Any],
        url: str,
        content_type: str,
        disposition: str,
        index: int,
    ) -> str:
        template = self.rule.name
        if template:
            values = {key: str(value) for key, value in item.items()}
            values["index"] = str(index)

            def replace(match: "re.Match[str]") -> str:
                return values.get(match.group(1), "")

            name = re.sub(r"\{([^{}]+)\}", replace, template)
            return sanitize_filename(name, fallback=f"file_{index}")
        from_disposition = _filename_from_disposition(disposition)
        if from_disposition:
            return sanitize_filename(
                Path(from_disposition).stem, fallback=f"file_{index}"
            )
        stem = Path(unquote(urlparse(url).path or "")).stem
        return sanitize_filename(stem, fallback=f"file_{index}")

    def _reserve_path(self, name: str, ext: str, index: int) -> Path:
        """在锁里选一个不冲突的路径并占位，避免并发同名互相覆盖。"""
        with self._lock:
            base = self.directory / f"{name}{ext}"
            candidate = base
            if not self.rule.overwrite:
                counter = 1
                while (
                    candidate.exists()
                    or str(candidate) in self._reserved
                    or candidate.with_name(candidate.name + ".part").exists()
                ):
                    counter += 1
                    if counter > 1000:
                        candidate = self.directory / f"{name}_{index}{ext}"
                        break
                    candidate = self.directory / f"{name}_{counter}{ext}"
            self._reserved.add(str(candidate))
        return candidate

    def _release_path(self, path: Path) -> None:
        with self._lock:
            self._reserved.discard(str(path))

    def _maybe_fix_ext(
        self, path: Path, ext: str, content_type: str, index: int
    ) -> Path:
        """URL 推断不出扩展名时，下载后用 Content-Type 补一个。"""
        if self.rule.ext or ext != ".bin":
            return path
        ctype = str(content_type or "").split(";", 1)[0].strip().lower()
        actual = _CONTENT_EXT.get(ctype)
        if not actual:
            return path
        with self._lock:
            target = path.with_suffix(actual)
            counter = 1
            while (
                target.exists()
                or str(target) in self._reserved
            ) and not self.rule.overwrite:
                counter += 1
                target = path.with_name(f"{path.stem}_{counter}{actual}")
            self._reserved.add(str(target))
            self._reserved.discard(str(path))
        try:
            path.replace(target)
            return target
        except OSError:
            return path

    def summary(self) -> str:
        parts = [f"下载附件 {self.saved} 个"]
        if self.bytes:
            parts.append(f"共 {format_size(self.bytes)}")
        if self.resumed:
            parts.append(f"续传 {self.resumed}")
        if self.failed:
            parts.append(f"失败 {self.failed}")
        if self.skipped:
            parts.append(f"跳过 {self.skipped}")
        return " · ".join(parts)
