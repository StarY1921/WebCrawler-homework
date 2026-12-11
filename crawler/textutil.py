"""文本归一化与轻量分词：去重与本地搜索共用。

不引入 jieba / 外部分词器：中文按 bigram 切分，英文按词切分，足够支撑
相似度预筛和 SQLite FTS5 索引，也不会给打包体积增加依赖。
"""

from __future__ import annotations

import re
from typing import List, Set

# 归一化只保留"有信息量"的字符：CJK、字母、数字。
_PUNCT = re.compile(r"[^0-9a-z\u4e00-\u9fff]+")
# 按原文顺序切分英文词 / 中文连续段；顺序对短语检索很重要。
_RUN = re.compile(r"[0-9a-z]+|[\u4e00-\u9fff]+")


def normalize_text(text: str) -> str:
    """去掉标点 / 空白并转小写；用于完全相同判断与分词。"""
    return _PUNCT.sub("", str(text or "").lower())


def token_list(text: str) -> List[str]:
    """按出现顺序返回 token：英文词 + 中文 bigram（单字保留单字）。

    注意要在原文上切分：``normalize_text`` 会连空格一起删掉，
    英文整句会粘成一个 token，检索与相似度都会失效。
    """
    result: List[str] = []
    for match in _RUN.finditer(str(text or "").lower()):
        run = match.group(0)
        if run[0].isascii():
            result.append(run)
        elif len(run) == 1:
            result.append(run)
        else:
            result.extend(run[index:index + 2] for index in range(len(run) - 1))
    return result


def tokens(text: str) -> Set[str]:
    """token 集合；用于 Jaccard 相似度。"""
    return set(token_list(text))
