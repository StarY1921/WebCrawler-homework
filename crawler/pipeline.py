"""落盘层：固定字段顺序、按唯一键去重、边抓边写。

为什么边抓边写？
一次跑上千条时，如果攒到最后统一写盘，中间任何一次断网/异常都会让已抓的数据全部丢失。
代价是每条一次 flush 的少量 IO，换来的是"随时可以按 Ctrl+C 而不丢数据"。

为什么同时支持 CSV、JSONL、Excel、SQLite 和 MySQL？
* CSV   —— 给 Excel / 数据分析用，列表字段拼成字符串；
* JSONL —— 一条一行 JSON，保留列表结构，方便程序二次处理（流式读取也友好）；
* SQLite —— 给"长期跑同一个站点"用：唯一键跨次去重，第二次跑自动跳过已抓过的行；
* MySQL —— 给"多人共享、已有数据库"用：表结构固定，整条数据存 JSON，同样跨次去重。
"""

from __future__ import annotations

import csv
import json
import logging
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .quality import QualityTracker, write_report
from .storage import SqliteStore
from .xlsx import XlsxWriter

# CSV 里列表值的分隔符：选一个正文中极少出现的符号
LIST_SEPARATOR = " | "

# 命令行 / GUI 里的格式简写
FORMAT_ALIASES = {
    "both": ("csv", "jsonl"),
    "all": ("csv", "jsonl", "sqlite", "xlsx"),
}
SUPPORTED_FORMATS = ("csv", "jsonl", "sqlite", "mysql", "xlsx")


def expand_formats(formats: Iterable[str]) -> List[str]:
    """把 both / all 展开成具体格式，并保持顺序、去掉重复。"""
    result: List[str] = []
    for raw in formats:
        name = str(raw).strip().lower()
        for token in FORMAT_ALIASES.get(name, (name,)):
            if token not in SUPPORTED_FORMATS:
                raise ValueError(f"不支持的输出格式：{raw}")
            if token not in result:
                result.append(token)
    if not result:
        raise ValueError("至少要指定一种输出格式")
    return result


def with_auto_dedupe(
    formats: Iterable[str], unique_by: Sequence[str], enabled: bool = True
) -> List[str]:
    """开启自动去重时，给 CSV / JSONL 额外加一份 SQLite 去重索引。

    只有配置了 unique_by 才有意义；已经选了 sqlite / mysql / all 时不重复添加。
    """
    result = [str(item).strip().lower() for item in formats]
    if not enabled or not unique_by:
        return result
    if {"sqlite", "mysql", "all"} & set(result):
        return result
    result.append("sqlite")
    return result


class Pipeline:
    """把条目写入 CSV / JSONL / Excel / SQLite，并维护去重集合。"""

    def __init__(
        self,
        base_path: str | Path,
        formats: Iterable[str],
        field_names: Sequence[str],
        unique_by: Sequence[str] = (),
        logger: Optional[logging.Logger] = None,
        site_key: str = "",
        mysql: Optional[Dict[str, Any]] = None,
        quality: Optional[QualityTracker] = None,
    ) -> None:
        self.base = Path(base_path)
        self.field_names = list(field_names)
        self.unique_by = list(unique_by)
        self.logger = logger or logging.getLogger(__name__)
        self.site_key = str(site_key or "")
        self.count = 0

        self.formats = expand_formats(formats)

        self.base.parent.mkdir(parents=True, exist_ok=True)
        self._seen: set[tuple[str, ...]] = set()

        self._csv_file = None
        self._csv_writer = None
        self._jsonl_file = None
        self._xlsx: Optional[XlsxWriter] = None
        self._store: Optional[SqliteStore] = None
        self._mysql: Optional[Any] = None
        self._mysql_target: Optional[str] = None
        self._last_total: Optional[int] = None
        self._quality_path: Optional[Path] = None
        self.quality = quality if quality is not None else QualityTracker(self.field_names)

        try:
            if "csv" in self.formats:
                # utf-8-sig 带 BOM，Excel 直接双击打开不会乱码
                csv_path = self._path_for("csv")
                self._csv_file = csv_path.open("w", encoding="utf-8-sig", newline="")
                self._csv_writer = csv.DictWriter(
                    self._csv_file,
                    fieldnames=self.field_names,
                    restval="",
                    extrasaction="ignore",
                )
                self._csv_writer.writeheader()
                self._csv_file.flush()

            if "jsonl" in self.formats:
                jsonl_path = self._path_for("jsonl")
                self._jsonl_file = jsonl_path.open("w", encoding="utf-8")

            if "sqlite" in self.formats:
                self._store = SqliteStore(
                    self._path_for("sqlite"),
                    site=self.site_key,
                    unique_by=self.unique_by,
                    logger=self.logger,
                )
                if self.unique_by:
                    self.logger.info(
                        "SQLite 已启用跨次去重：唯一键 %s",
                        ", ".join(self.unique_by),
                    )
                else:
                    self.logger.warning(
                        "SQLite 已启用，但站点没有配置 unique_by，无法跨次去重"
                    )

            if "mysql" in self.formats:
                if not mysql:
                    raise ValueError("MySQL 输出缺少连接配置")
                from .storage_mysql import MysqlStore

                self._mysql = MysqlStore(
                    site=self.site_key,
                    unique_by=self.unique_by,
                    logger=self.logger,
                    **mysql,
                )
                self._mysql_target = self._mysql.describe()
                self.logger.info("MySQL 输出：%s", self._mysql_target)

            if "xlsx" in self.formats:
                self._xlsx = XlsxWriter(self._path_for("xlsx"), self.field_names, self.site_key or "Sheet1")
                self.logger.info("Excel 输出：%s", self._xlsx.path)
        except Exception:
            # 某个格式打开失败时，把已经打开的句柄关掉，避免文件被占用
            self.close()
            raise

    # ------------------------------------------------------------------

    def add(self, item: Dict[str, Any]) -> bool:
        """写入一条数据；返回 False 表示被判为重复、没有写入。"""
        if self._mysql is not None:
            # MySQL / SQLite 自己维护跨次 + 本次的唯一索引，以库里的结果为准
            if not self._mysql.add(item):
                return False
        elif self._store is not None:
            if not self._store.add(item):
                return False
        else:
            key = self._key(item)
            if key is not None:
                if key in self._seen:
                    return False
                self._seen.add(key)

        if self._csv_writer is not None or self._xlsx is not None:
            row = self._row(item)
            if self._csv_writer is not None:
                self._csv_writer.writerow(row)
                self._csv_file.flush()
            if self._xlsx is not None:
                try:
                    self._xlsx.append(row.values())
                except Exception as exc:  # 单个格式失败时，其他输出继续收集
                    self.logger.warning("Excel 写入失败：%s（%s）", self._xlsx.path, exc)
                    self._xlsx.close()
                    self._xlsx = None

        if self._jsonl_file is not None:
            self._jsonl_file.write(json.dumps(item, ensure_ascii=False, default=str) + "\n")
            self._jsonl_file.flush()

        self.quality.observe(item)
        self.count += 1
        return True

    def contains(self, item: Dict[str, Any]) -> bool:
        """只读检查：这条数据是否已在本次或历史运行里出现过。

        用于抓详情页之前提前跳过重复条目。只有 unique_by 字段全部出现在
        当前行且值非空时才判断，避免把"详情页才补齐的字段"误判成空值。
        查询失败时返回 False，让正常写入流程去报告真正的错误。
        """
        if not self.unique_by:
            return False
        if any(
            item.get(name) in (None, "", [])
            for name in self.unique_by
        ):
            return False
        try:
            if self._mysql is not None:
                return self._mysql.exists(item)
            if self._store is not None:
                return self._store.exists(self._store.key_for(item) or "")
            key = self._key(item)
            return key in self._seen if key is not None else False
        except Exception:  # noqa: BLE001 - 预检查失败不应中断抓取
            self.logger.debug("重复预检查失败，继续正常写入", exc_info=True)
            return False

    def close(self) -> None:
        for handle in (self._csv_file, self._jsonl_file):
            if handle is not None and not handle.closed:
                handle.close()

        if self._xlsx is not None:
            try:
                self._xlsx.save()
            except Exception as exc:  # noqa: BLE001 - Excel 写失败不应掩盖抓取结果
                self.logger.warning("Excel 写入失败：%s（%s）", self._xlsx.path, exc)
            finally:
                self._xlsx.close()
                self._xlsx = None

        if self._store is not None:
            # 记住累计条数，close 之后 CLI 还能打印；读失败不影响关闭
            try:
                self._last_total = self._store.count()
            except Exception:  # noqa: BLE001 - 关库失败不应覆盖真正的抓取结果
                self.logger.debug("读取 SQLite 累计条数失败", exc_info=True)
            self._store.close()
            self._store = None

        if self._mysql is not None:
            try:
                self._last_total = self._mysql.count()
            except Exception:  # noqa: BLE001 - 连接已断时仍要正常退出
                self.logger.debug("读取 MySQL 累计条数失败", exc_info=True)
            self._mysql.close()
            self._mysql = None

        if self._quality_path is None:
            self._quality_path = write_report(self.base, self.quality)

    def total(self) -> Optional[int]:
        """数据库里当前站点累计多少条；没开 sqlite / mysql 时返回 None。"""
        if self._mysql is not None:
            return self._mysql.count()
        if self._store is not None:
            return self._store.count()
        return self._last_total

    def mysql_target(self) -> Optional[str]:
        """MySQL 输出位置，方便命令行与界面显示；没开时返回 None。"""
        return self._mysql_target

    def quality_report_path(self) -> Optional[Path]:
        """字段质量报告路径；没有写入时返回 None。"""
        return self._quality_path

    @property
    def paths(self) -> List[Path]:
        return [self._path_for(fmt) for fmt in self.formats if fmt != "mysql"]

    def __enter__(self) -> "Pipeline":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------

    def _path_for(self, fmt: str) -> Path:
        base = self.base
        suffix = fmt if fmt != "sqlite" else "sqlite3"
        if base.suffix.lower() in (".csv", ".jsonl", ".sqlite3", ".db", ".xlsx"):
            base = base.with_suffix("")
        return base.with_name(f"{base.name}.{suffix}")

    def _key(self, item: Dict[str, Any]) -> Optional[tuple[str, ...]]:
        if not self.unique_by:
            return None
        return tuple(str(item.get(name, "")).strip() for name in self.unique_by)

    def _row(self, item: Dict[str, Any]) -> Dict[str, Any]:
        """CSV 行：把列表/字典序列化成可读字符串，并固定列顺序。"""
        row: Dict[str, Any] = {}
        for name in self.field_names:
            value = item.get(name, "")
            if isinstance(value, (list, tuple)):
                value = LIST_SEPARATOR.join(str(part) for part in value)
            elif isinstance(value, dict):
                value = json.dumps(value, ensure_ascii=False)
            row[name] = value
        return row
