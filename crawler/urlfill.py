"""URL 占位符替换：{keyword} / {page} / 站点变量统一走这里。

以前 Spider、选择器检查、界面预览各自写了一遍 ``replace``，
编码方式（``quote_plus``）和替换顺序容易各改各的。集中到一处后：

* 顺序固定：先 keyword，再站点变量，最后 page；
* 值统一按查询参数规则编码，中文和空格不会拼出坏 URL；
* 不存在的占位符保持原样，由配置校验提前拦截。
"""

from __future__ import annotations

from typing import Dict, Mapping, Optional
from urllib.parse import quote_plus


def fill_url(
    url: str,
    *,
    keyword: Optional[str] = None,
    variables: Optional[Mapping[str, str]] = None,
    page: Optional[int] = None,
) -> str:
    """替换 URL 里的占位符；传 None 表示这一类不替换。"""
    result = str(url)
    if keyword is not None and "{keyword}" in result:
        result = result.replace("{keyword}", quote_plus(str(keyword).strip()))
    for name, value in (variables or {}).items():
        token = "{" + str(name) + "}"
        if token in result:
            result = result.replace(token, quote_plus(str(value)))
    if page is not None and "{page}" in result:
        result = result.replace("{page}", str(page))
    return result


def merge_variables(
    defaults: Optional[Mapping[str, str]] = None,
    overrides: Optional[Mapping[str, str]] = None,
) -> Dict[str, str]:
    """合并站点默认变量与界面 / 命令行覆盖值；空值不覆盖默认值。"""
    merged: Dict[str, str] = {
        str(name): str(value) for name, value in (defaults or {}).items()
    }
    for name, value in (overrides or {}).items():
        text = str(value or "").strip()
        if text:
            merged[str(name)] = text
    return merged


def fill_text(
    value: object,
    *,
    keyword: Optional[str] = None,
    variables: Optional[Mapping[str, str]] = None,
    page: Optional[int] = None,
    cursor: Optional[str] = None,
) -> str:
    """请求体 / 表单里的占位符替换：不做 URL 编码。

    网址要按查询参数规则编码，JSON 与表单值则是原样发送，
    两者混用会把中文变成 ``%E7%8C%AB`` 塞进 JSON，接口反而认不出。
    """
    result = str(value)
    if keyword is not None and "{keyword}" in result:
        result = result.replace("{keyword}", str(keyword).strip())
    for name, item in (variables or {}).items():
        token = "{" + str(name) + "}"
        if token in result:
            result = result.replace(token, str(item))
    if page is not None and "{page}" in result:
        result = result.replace("{page}", str(page))
    if cursor is not None and "{cursor}" in result:
        result = result.replace("{cursor}", str(cursor))
    return result


def fill_object(
    value: object,
    *,
    keyword: Optional[str] = None,
    variables: Optional[Mapping[str, str]] = None,
    page: Optional[int] = None,
    cursor: Optional[str] = None,
) -> object:
    """递归填充 JSON 请求体里的字符串，字典 / 列表保持原结构。"""
    if isinstance(value, str):
        return fill_text(
            value,
            keyword=keyword,
            variables=variables,
            page=page,
            cursor=cursor,
        )
    if isinstance(value, dict):
        return {
            key: fill_object(
                item,
                keyword=keyword,
                variables=variables,
                page=page,
                cursor=cursor,
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            fill_object(
                item,
                keyword=keyword,
                variables=variables,
                page=page,
                cursor=cursor,
            )
            for item in value
        ]
    return value
