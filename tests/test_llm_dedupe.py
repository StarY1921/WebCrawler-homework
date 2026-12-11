"""语义去重测试：规则预筛、模型复核、失败降级与 CLI，全部离线。"""

from __future__ import annotations

import unittest

from crawler.llm_client import (
    DedupeItem,
    LlmConfig,
    LlmError,
    exact_groups,
    find_duplicate_groups,
    similarity,
)
from crawler.llm_client.dedupe import candidate_blocks


class FakeClient:
    def __init__(self, response=None):
        self.config = LlmConfig(enabled=True, cache="off")
        self.response = {"groups": []} if response is None else response
        self.calls = 0

    def structured(self, messages, *, schema_name, schema, **kwargs):
        self.calls += 1
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def item(key: str, title: str, text: str = "") -> DedupeItem:
    return DedupeItem(key=key, title=title, text=text or title)


class ExactGroupTest(unittest.TestCase):
    def test_punctuation_and_case_are_ignored(self):
        items = [item("a", "Python 招聘 · 北京"), item("b", "python招聘北京")]
        groups, representatives = exact_groups(items)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0].keys, ["a", "b"])
        self.assertEqual(len(representatives), 1)

    def test_empty_text_is_skipped(self):
        groups, representatives = exact_groups([item("a", ""), item("b", "  ")])
        self.assertEqual(groups, [])
        self.assertEqual(representatives, [])

    def test_similarity_is_symmetric(self):
        left = "高级 Python 工程师 北京"
        right = "高级 Python 工程师 上海"
        self.assertGreater(similarity(left, right), 0.4)
        self.assertAlmostEqual(similarity(left, right), similarity(right, left))
        self.assertEqual(similarity(left, left), 1.0)


class CandidateBlockTest(unittest.TestCase):
    def test_near_duplicates_share_a_block(self):
        items = [
            item("a", "高级 Python 工程师 北京 30k"),
            item("b", "高级 Python 工程师 北京 35k"),
            item("c", "食堂厨师 上海 包吃住"),
        ]
        groups, blocks = candidate_blocks(items, threshold=0.3)
        self.assertEqual(groups, [])
        self.assertEqual(len(blocks), 1)
        self.assertEqual({entry.key for entry in blocks[0]}, {"a", "b"})

    def test_unrelated_items_are_not_sent_to_model(self):
        items = [item("a", "Python 招聘"), item("b", "完全无关的内容")]
        _, blocks = candidate_blocks(items)
        self.assertEqual(blocks, [])


class FindGroupsTest(unittest.TestCase):
    def test_llm_confirms_duplicate_group(self):
        items = [
            item("a", "高级 Python 工程师 北京 30k"),
            item("b", "高级 Python 工程师 北京 35k"),
        ]
        client = FakeClient(
            {"groups": [{"ids": ["a", "b"], "reason": "同一职位"}]}
        )
        result = find_duplicate_groups(client, items, threshold=0.3)
        self.assertEqual(len(result.groups), 1)
        self.assertEqual(result.groups[0].keys, ["a", "b"])
        self.assertEqual(result.groups[0].method, "llm")
        self.assertEqual(result.duplicates, 1)
        self.assertEqual(client.calls, 1)

    def test_unknown_ids_are_dropped(self):
        items = [
            item("a", "高级 Python 工程师 北京 30k"),
            item("b", "高级 Python 工程师 北京 35k"),
        ]
        client = FakeClient({"groups": [{"ids": ["a", "x"], "reason": ""}]})
        result = find_duplicate_groups(client, items, threshold=0.3)
        self.assertEqual(result.groups, [])

    def test_numeric_ids_are_mapped_back_to_keys(self):
        items = [
            item("https://x/1", "高级 Python 工程师 北京 30k"),
            item("https://x/2", "高级 Python 工程师 北京 35k"),
        ]
        client = FakeClient({"groups": [{"ids": ["1", "2"], "reason": "同一职位"}]})
        result = find_duplicate_groups(client, items, threshold=0.3)
        self.assertEqual(len(result.groups), 1)
        self.assertEqual(result.groups[0].keys, ["https://x/1", "https://x/2"])

    def test_llm_failure_keeps_exact_duplicates_only(self):
        items = [
            item("a", "高级 Python 工程师 北京 30k"),
            item("b", "高级 Python 工程师 北京 35k"),
            item("c", "C++ 工程师 上海"),
            item("d", "c++工程师上海"),
        ]
        client = FakeClient(LlmError("down"))
        result = find_duplicate_groups(client, items, threshold=0.3)
        self.assertEqual(result.failed, 1)
        self.assertEqual(len(result.groups), 1)
        self.assertEqual(result.groups[0].keys, ["c", "d"])
        self.assertEqual(result.groups[0].method, "rule")

    def test_no_client_returns_exact_only(self):
        items = [item("a", "同一行"), item("b", "同一行")]
        result = find_duplicate_groups(None, items)
        self.assertEqual(len(result.groups), 1)
        self.assertEqual(result.blocks, 0)



if __name__ == "__main__":
    unittest.main()
