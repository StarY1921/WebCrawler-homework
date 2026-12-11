"""语义去重：便宜规则先筛候选块，模型只复核候选块内部。

为什么不把整表丢给模型：

* 全表两两比较的 token 账单随条数平方增长，几百条就会超预算；
* 中文短标题用 bigram 的 Jaccard 相似度分块，准确率足够把疑似重复收进
  同一块，模型只需要回答"这块里哪些是同一条"，输出小、可缓存；
* 模型不可用时退化成"精确重复"（归一化后完全相同），不会产生新的误报。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..textutil import normalize_text, tokens
from .client import LlmClient, LlmError
from .prompts import dedupe_messages
from .schemas import dedupe_schema

logger = logging.getLogger("crawler.llm")

# 一个 token 出现在超过这么多条里，视为停用词，不参与候选对生成。
_MAX_POSTING = 400


@dataclass(frozen=True)
class DedupeItem:
    """去重比较的一条数据；``key`` 由调用方保证唯一。"""

    key: str
    text: str
    title: str = ""

    @property
    def haystack(self) -> str:
        return f"{self.title}\n{self.text}".strip()


@dataclass
class DedupeGroup:
    keys: List[str] = field(default_factory=list)
    method: str = "rule"          # rule=归一化相同 / llm=模型判定
    reason: str = ""
    similarity: float = 1.0


@dataclass
class DedupeResult:
    groups: List[DedupeGroup] = field(default_factory=list)
    exact: int = 0                # 精确重复组数
    blocks: int = 0               # 送给模型的候选块数
    failed: int = 0               # 模型失败被丢弃的块数
    checked: int = 0              # 参与比较的条数

    @property
    def duplicates(self) -> int:
        """可以删掉的条数（每组保留第一条）。"""
        return sum(max(0, len(group.keys) - 1) for group in self.groups)


def similarity(left: str, right: str) -> float:
    """两段文本的 Jaccard 相似度；用于规则预筛，不用于最终判定。"""
    return _jaccard(tokens(left), tokens(right))


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    union = len(left | right)
    return len(left & right) / union if union else 0.0


def exact_groups(items: Sequence[DedupeItem]) -> Tuple[List[DedupeGroup], List[DedupeItem]]:
    """按归一化文本分组；返回（精确重复组, 每组的第一条）。"""
    buckets: Dict[str, List[DedupeItem]] = {}
    representatives: List[DedupeItem] = []
    for item in items:
        norm = normalize_text(item.haystack)
        if not norm:
            continue
        bucket = buckets.get(norm)
        if bucket is None:
            buckets[norm] = [item]
            representatives.append(item)
        else:
            bucket.append(item)
    groups = [
        DedupeGroup(
            keys=[item.key for item in bucket],
            method="rule",
            reason="文本归一化后完全相同",
        )
        for bucket in buckets.values()
        if len(bucket) > 1
    ]
    return groups, representatives


def candidate_blocks(
    items: Sequence[DedupeItem],
    *,
    threshold: float = 0.45,
    max_block: int = 12,
) -> Tuple[List[DedupeGroup], List[List[DedupeItem]]]:
    """精确分组 + 相似度分块；块内还需要模型复核。

    先用倒排表统计 token 共现，只对共现够多的对算 Jaccard，避免 O(n²) 比较。
    """
    groups, representatives = exact_groups(items)
    count = len(representatives)
    if count < 2:
        return groups, []

    limit = min(max(float(threshold), 0.05), 1.0)
    token_sets = [tokens(item.haystack) for item in representatives]
    index: Dict[str, List[int]] = {}
    for position, token_set in enumerate(token_sets):
        for token in token_set:
            index.setdefault(token, []).append(position)

    shared_counts: Dict[Tuple[int, int], int] = {}
    for positions in index.values():
        if len(positions) < 2 or len(positions) > _MAX_POSTING:
            continue
        for left in range(len(positions)):
            for right in range(left + 1, len(positions)):
                pair = (positions[left], positions[right])
                shared_counts[pair] = shared_counts.get(pair, 0) + 1

    parent = list(range(count))

    def find(position: int) -> int:
        while parent[position] != position:
            parent[position] = parent[parent[position]]
            position = parent[position]
        return position

    def union(left: int, right: int) -> None:
        root_left, root_right = find(left), find(right)
        if root_left != root_right:
            parent[root_right] = root_left

    for (left, right), shared in shared_counts.items():
        smaller = min(len(token_sets[left]), len(token_sets[right]))
        if smaller == 0 or shared < limit * smaller:
            continue
        if _jaccard(token_sets[left], token_sets[right]) >= limit:
            union(left, right)

    merged: Dict[int, List[DedupeItem]] = {}
    for position in range(count):
        merged.setdefault(find(position), []).append(representatives[position])

    blocks: List[List[DedupeItem]] = []
    for block in merged.values():
        if len(block) < 2:
            continue
        size = max(2, int(max_block or 2))
        for start in range(0, len(block), size):
            chunk = block[start:start + size]
            if len(chunk) > 1:
                blocks.append(chunk)
    return groups, blocks


def confirm_block(
    client: LlmClient,
    block: Sequence[DedupeItem],
    *,
    model: Optional[str] = None,
) -> Optional[List[DedupeGroup]]:
    """让模型确认块内的重复组；调用失败返回 None（与"没有重复"区分）。"""
    if len(block) < 2:
        return []
    messages = dedupe_messages([(item.key, item.title, item.text) for item in block])
    try:
        data = client.structured(
            messages,
            schema_name="dedupe_items",
            schema=dedupe_schema(),
            model=model,
        )
    except LlmError as exc:
        logger.debug("语义去重失败：%s", exc)
        return None
    return _parse_groups(data, block)


def _parse_groups(data: Any, block: Sequence[DedupeItem]) -> List[DedupeGroup]:
    if not isinstance(data, dict) or not isinstance(data.get("groups"), list):
        return []
    by_key = {item.key: item for item in block}
    ordered = list(block)

    def resolve(value: Any) -> str:
        text = str(value).strip()
        if text in by_key:
            return text
        # 不少模型会把 [编号] 重新编号成 1、2、3；按 1 起算映射回原 key。
        if text.isdigit():
            number = int(text)
            if 1 <= number <= len(ordered):
                return ordered[number - 1].key
            if 0 <= number < len(ordered):
                return ordered[number].key
        return ""

    seen: set[str] = set()
    groups: List[DedupeGroup] = []
    for raw in data["groups"]:
        if not isinstance(raw, dict):
            continue
        ids = raw.get("ids")
        if not isinstance(ids, list):
            continue
        keys: List[str] = []
        for value in ids:
            key = resolve(value)
            if key and key not in seen and key not in keys:
                keys.append(key)
        if len(keys) < 2:
            continue
        seen.update(keys)
        groups.append(
            DedupeGroup(
                keys=keys,
                method="llm",
                reason=str(raw.get("reason") or "")[:200],
            )
        )
    return groups


def find_duplicate_groups(
    client: Optional[LlmClient],
    items: Sequence[DedupeItem],
    *,
    threshold: float = 0.45,
    max_block: int = 12,
    model: Optional[str] = None,
) -> DedupeResult:
    """规则预筛 + 模型复核；``client=None`` 时只做精确去重。"""
    groups, blocks = candidate_blocks(items, threshold=threshold, max_block=max_block)
    result = DedupeResult(
        groups=groups,
        exact=len(groups),
        blocks=len(blocks),
        checked=len(items),
    )
    if client is None or not blocks:
        return result
    for block in blocks:
        confirmed = confirm_block(client, block, model=model)
        if confirmed is None:
            # 模型不可用时只保留精确重复：宁可漏掉近重复，也不制造误删。
            result.failed += 1
            logger.debug("候选块复核失败，已跳过 %d 条", len(block))
            continue
        result.groups.extend(confirmed)
    return result
