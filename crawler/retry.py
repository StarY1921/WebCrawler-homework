"""失败重跑：补抓失败清单里的详情页 / 列表页，并按唯一键更新已有输出。

和"整轮重跑"的区别：
* 详情页失败：只请求那一条详情页，补全后更新原记录；
* 列表页失败：只重新抓那一页，把新出现的条目补进输出（已有行不覆盖）；
* 回写按 `unique_by` 进行，CSV / JSONL 重写、SQLite upsert，避免重复行。

仍然不碰 MySQL（连接参数在设置里，重跑面板拿不到时不做猜测）。
"""

from __future__ import annotations

import csv
import json
import logging
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from .config import SiteConfig
from .failures import FailureStore
from .fetcher import FetchError, Fetcher
from .parser import extract, make_soup
from .pipeline import LIST_SEPARATOR
from .spider import Spider
from .storage import SqliteStore
from .xlsx import read_workbook, write_workbook

logger = logging.getLogger("crawler")


@dataclass
class RetryResult:
    """一次失败重跑的结果。"""

    pending: int = 0          # 开始时待重跑的条数
    attempted: int = 0
    ok: int = 0
    failed: int = 0
    remaining: int = 0
    updates: List[Dict[str, Any]] = field(default_factory=list)
    new_updates: List[Dict[str, Any]] = field(default_factory=list)
    files: List[str] = field(default_factory=list)
    sqlite_updated: int = 0


def _key(item: Dict[str, Any], unique_by: Sequence[str]) -> tuple[str, ...]:
    return tuple(str(item.get(name, "")).strip() for name in unique_by)


def _cell(value: Any) -> Any:
    if isinstance(value, (list, tuple)):
        return LIST_SEPARATOR.join(str(part) for part in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return value


def _load_jsonl(path: Path) -> Optional[List[Dict[str, Any]]]:
    if not path.is_file():
        return None
    rows: List[Dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def _write_jsonl(path: Path, rows: Sequence[Dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def _write_csv(path: Path, rows: Sequence[Dict[str, Any]], fieldnames: Sequence[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fieldnames), restval="")
        writer.writeheader()
        for row in rows:
            writer.writerow({name: _cell(row.get(name, "")) for name in fieldnames})


def _read_csv(path: Path) -> tuple[List[Dict[str, Any]], List[str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = [dict(row) for row in reader]
        return rows, list(reader.fieldnames or [])


def merge_outputs(
    base_path: str | Path,
    field_names: Sequence[str],
    unique_by: Sequence[str],
    updates: Sequence[Dict[str, Any]],
    *,
    site_key: str = "",
    only_new: bool = False,
    logger_: Optional[logging.Logger] = None,
    mysql: Optional[Dict[str, Any]] = None,
) -> List[str]:
    """把补全后的记录按唯一键写回已有输出；返回实际更新的文件路径。

    only_new=True 时只追加不存在的键，用于列表页补抓：已有行可能包含
    详情字段，不能被只有列表字段的重复行覆盖。mysql 传入连接参数时，
    同时把记录 upsert 进 MySQL（此前 MySQL 不参与回写）。
    """
    log = logger_ or logger
    if not updates:
        return []
    if not unique_by:
        log.warning("站点没有配置 unique_by，失败重跑无法安全回写，已跳过文件更新")
        return []

    base = Path(base_path)
    if base.suffix.lower() in (".csv", ".jsonl", ".sqlite3", ".db", ".xlsx"):
        base = base.with_suffix("")

    updated_files: List[str] = []
    jsonl_path = base.with_name(f"{base.name}.jsonl")
    csv_path = base.with_name(f"{base.name}.csv")
    sqlite_path = base.with_name(f"{base.name}.sqlite3")
    xlsx_path = base.with_name(f"{base.name}.xlsx")

    jsonl_rows = _load_jsonl(jsonl_path)
    if jsonl_rows is not None:
        index = {_key(row, unique_by): position for position, row in enumerate(jsonl_rows)}
        for item in updates:
            key = _key(item, unique_by)
            position = index.get(key)
            if position is None:
                index[key] = len(jsonl_rows)
                jsonl_rows.append(dict(item))
            elif only_new:
                continue
            else:
                merged = dict(jsonl_rows[position])
                merged.update(
                    {
                        name: value
                        for name, value in item.items()
                        if value not in (None, "", [])
                    }
                )
                jsonl_rows[position] = merged
        _write_jsonl(jsonl_path, jsonl_rows)
        updated_files.append(str(jsonl_path))

    if csv_path.is_file():
        if jsonl_rows is not None:
            names = list(field_names) or sorted({key for row in jsonl_rows for key in row})
            _write_csv(csv_path, jsonl_rows, names)
        else:
            rows, names = _read_csv(csv_path)
            index = {_key(row, unique_by): position for position, row in enumerate(rows)}
            for item in updates:
                key = _key(item, unique_by)
                position = index.get(key)
                if position is None:
                    index[key] = len(rows)
                    rows.append({name: _cell(item.get(name, "")) for name in names})
                elif only_new:
                    continue
                else:
                    merged = dict(rows[position])
                    merged.update(
                        {
                            name: _cell(item[name])
                            for name in names
                            if name in item and item[name] not in (None, "", [])
                        }
                    )
                    rows[position] = merged
            _write_csv(csv_path, rows, names or field_names)
        updated_files.append(str(csv_path))

    if sqlite_path.is_file():
        try:
            store = SqliteStore(
                sqlite_path,
                site=site_key,
                unique_by=unique_by,
                logger=log,
            )
            try:
                for item in updates:
                    if only_new:
                        key = store.key_for(item)
                        if key and store.exists(key):
                            continue
                    store.upsert(item)
            finally:
                store.close()
            updated_files.append(str(sqlite_path))
        except Exception as exc:  # noqa: BLE001 - 回写失败不能掩盖重跑结果
            log.warning("SQLite 回写失败：%s", exc)

    if mysql:
        try:
            from .storage_mysql import MysqlStore

            store = MysqlStore(
                site=site_key,
                unique_by=unique_by,
                logger=log,
                **mysql,
            )
            target = store.describe()
            try:
                for item in updates:
                    if only_new and store.exists(item):
                        continue
                    store.upsert(item)
            finally:
                store.close()
            updated_files.append(f"MySQL {target}")
        except Exception as exc:  # noqa: BLE001 - 回写失败不能掩盖重跑结果
            log.warning("MySQL 回写失败：%s", exc)

    if xlsx_path.is_file():
        try:
            if jsonl_rows:
                xlsx_dicts = jsonl_rows
                xlsx_names = list(field_names) or sorted(
                    {name for row in xlsx_dicts for name in row}
                )
            elif csv_path.is_file():
                xlsx_dicts, xlsx_names = _read_csv(csv_path)
            else:
                # 只有 Excel 输出时，直接读回工作簿再套用同样的更新规则
                xlsx_names, raw_rows = read_workbook(xlsx_path)
                xlsx_dicts = [
                    dict(zip(xlsx_names, row)) for row in raw_rows
                ]
                xlsx_index = {
                    _key(row, unique_by): position
                    for position, row in enumerate(xlsx_dicts)
                }
                for item in updates:
                    key = _key(item, unique_by)
                    position = xlsx_index.get(key)
                    if position is None:
                        xlsx_index[key] = len(xlsx_dicts)
                        xlsx_dicts.append(dict(item))
                    elif only_new:
                        continue
                    else:
                        merged = dict(xlsx_dicts[position])
                        merged.update(
                            {
                                name: value
                                for name, value in item.items()
                                if value not in (None, "", [])
                            }
                        )
                        xlsx_dicts[position] = merged
            write_workbook(
                xlsx_path,
                xlsx_names,
                [
                    [row.get(name, "") for name in xlsx_names]
                    for row in xlsx_dicts
                ],
                sheet_name=site_key or "Sheet1",
            )
            updated_files.append(str(xlsx_path))
        except Exception as exc:  # noqa: BLE001 - 回写失败不能掩盖重跑结果
            log.warning("Excel 回写失败：%s", exc)

    return updated_files


def retry_detail_failures(
    site: SiteConfig,
    fetcher: Fetcher,
    store: FailureStore,
    *,
    limit: Optional[int] = None,
    should_stop: Optional[Callable[[], bool]] = None,
    logger_: Optional[logging.Logger] = None,
) -> RetryResult:
    """补跑失败清单里的详情页；成功即从清单里标记为已解决。"""
    log = logger_ or logger
    result = RetryResult()
    if site.detail is None:
        result.pending = store.count_pending()
        log.warning("站点没有配置 detail，无法补跑详情页")
        return result

    entries = store.pending("detail")
    result.pending = store.count_pending()
    stop = should_stop or (lambda: False)

    for entry in entries:
        if limit is not None and result.attempted >= limit:
            break
        if stop():
            break
        url = str(entry.get("url") or "")
        item = entry.get("item")
        if not url or not isinstance(item, dict):
            continue

        result.attempted += 1
        try:
            resp = fetcher.get(url)
            soup = make_soup(resp.text)
            data = extract(soup, site.detail.fields, resp.url)
        except FetchError as exc:
            result.failed += 1
            store.record("detail", url, str(exc), item=item)
            log.warning("重跑仍失败：%s（%s）", url, exc)
            continue

        merged = dict(item)
        merged.update(
            {key: value for key, value in data.items() if value not in (None, "", [])}
        )
        result.updates.append(merged)
        result.ok += 1
        store.resolve("detail", url)

    result.remaining = store.count_pending()
    return result


def retry_list_failures(
    site: SiteConfig,
    fetcher: Fetcher,
    store: FailureStore,
    *,
    limit: Optional[int] = None,
    should_stop: Optional[Callable[[], bool]] = None,
    logger_: Optional[logging.Logger] = None,
) -> RetryResult:
    """补抓失败清单里的列表页；只把新出现的条目写回，不覆盖已有行。"""
    log = logger_ or logger
    result = RetryResult()
    entries = store.pending("list")
    result.pending = store.count_pending()
    stop = should_stop or (lambda: False)

    for entry in entries:
        if limit is not None and result.attempted >= limit:
            break
        if stop():
            break
        url = str(entry.get("url") or "")
        if not url:
            continue

        result.attempted += 1
        list_failed = False
        collected: List[Dict[str, Any]] = []

        def on_page_error(
            stage: str, failed_url: str, reason: str, item: Optional[dict] = None
        ) -> None:
            nonlocal list_failed
            if stage == "list":
                list_failed = True
            store.record(stage, failed_url, reason, item=item)

        def on_item(item: Dict[str, Any]) -> bool:
            if any(_key(item, site.unique_by)):
                collected.append(dict(item))
            return True

        # 根 sitemap 失败时重读索引，其余记录只重跑对应的内容页。
        page_site = site
        if site.sitemap is None or url != site.sitemap.url:
            page_site = replace(site, start_urls=[url], next_rule=None, max_pages=1, sitemap=None)
        try:
            Spider(
                page_site,
                fetcher,
                on_item,
                log,
                should_stop=stop,
                on_page_error=on_page_error,
            ).run()
        except Exception as exc:  # noqa: BLE001 - 单页失败不应中断其余重跑
            list_failed = True
            store.record("list", url, str(exc))
            log.warning("列表页重跑仍失败：%s（%s）", url, exc)
            result.failed += 1
            continue

        if list_failed:
            result.failed += 1
            continue
        store.resolve("list", url)
        result.ok += 1
        result.new_updates.extend(collected)

    result.remaining = store.count_pending()
    return result


def retry_all_failures(
    site: SiteConfig,
    fetcher: Fetcher,
    store: FailureStore,
    *,
    limit: Optional[int] = None,
    should_stop: Optional[Callable[[], bool]] = None,
    logger_: Optional[logging.Logger] = None,
) -> RetryResult:
    """先补详情页，再补列表页，返回合并后的统计。"""
    detail = retry_detail_failures(
        site,
        fetcher,
        store,
        limit=limit,
        should_stop=should_stop,
        logger_=logger_,
    )
    lists = retry_list_failures(
        site,
        fetcher,
        store,
        limit=limit,
        should_stop=should_stop,
        logger_=logger_,
    )
    return RetryResult(
        pending=detail.pending,
        attempted=detail.attempted + lists.attempted,
        ok=detail.ok + lists.ok,
        failed=detail.failed + lists.failed,
        remaining=store.count_pending(),
        updates=detail.updates,
        new_updates=lists.new_updates,
    )
