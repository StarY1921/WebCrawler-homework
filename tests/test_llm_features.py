"""LLM 功能函数测试：用假客户端验证解析、清洗和降级，不联网。"""

import json
import re
import unittest

from crawler.llm_client import (
    BatchScoreItem,
    ClassifyRequest,
    ExtractRequest,
    FieldSpec,
    LlmConfig,
    LlmError,
    QueryRewriteRequest,
    ScoreRequest,
    classify_item,
    classify_items,
    extract_fields,
    extract_fields_batch,
    rewrite_query,
    score_relevance,
    score_relevance_batch,
)


class FakeClient:
    """只实现 features 用到的那部分接口。"""

    def __init__(self, responses=None):
        self.config = LlmConfig(
            enabled=True,
            cache="off",
            max_input_chars=2000,
            batch_size=2,
            max_batch_chars=6000,
        )
        self.responses = responses or {}
        self.calls = []
        self.messages = []

    def structured(self, messages, *, schema_name, schema, **kwargs):
        self.calls.append(schema_name)
        self.messages.append(messages)
        value = self.responses.get(schema_name, {})
        if callable(value):
            return value(messages)
        if isinstance(value, Exception):
            raise value
        return value


class ExtractFeatureTest(unittest.TestCase):
    def test_extract_cleans_and_drops_unknown(self):
        client = FakeClient(
            {"extract_fields": {"company": " ACME ", "salary": "20k", "extra": "x"}}
        )
        result = extract_fields(
            client,
            ExtractRequest(
                text="ACME 招聘，薪资 20k",
                fields=[FieldSpec("company"), FieldSpec("salary")],
            ),
        )
        self.assertIsNotNone(result)
        self.assertEqual(result.values, {"company": "ACME", "salary": "20k"})

    def test_extract_drops_empty_markers(self):
        client = FakeClient({"extract_fields": {"company": "无", "salary": "null"}})
        result = extract_fields(
            client,
            ExtractRequest(
                text="x",
                fields=[FieldSpec("company"), FieldSpec("salary")],
            ),
        )
        self.assertEqual(result.values, {})

    def test_extract_batch_maps_ids(self):
        def reply(messages):
            keys = re.findall(r"^\[([^\]]+)\]", messages[1]["content"], re.MULTILINE)
            return {
                "results": [
                    {"id": key, "fields": {"company": f"公司-{key}"}} for key in keys
                ]
            }

        client = FakeClient({"extract_fields_batch": reply})
        result = extract_fields_batch(
            client,
            [("a", "t1", "text1"), ("b", "t2", "text2"), ("c", "t3", "text3")],
            [FieldSpec("company")],
        )
        self.assertEqual(result["a"], {"company": "公司-a"})
        self.assertEqual(result["b"], {"company": "公司-b"})
        self.assertEqual(result["c"], {"company": "公司-c"})
        self.assertEqual(len(client.calls), 2)  # batch_size=2

    def test_extract_failure_returns_none(self):
        client = FakeClient({"extract_fields": LlmError("down")})
        result = extract_fields(
            client, ExtractRequest(text="x", fields=[FieldSpec("company")])
        )
        self.assertIsNone(result)

    def test_pii_is_redacted_before_sending(self):
        client = FakeClient({"extract_fields": {"company": "ACME"}})
        extract_fields(
            client,
            ExtractRequest(
                text="电话 13800138000 邮箱 a@b.com",
                fields=[FieldSpec("company")],
            ),
        )
        sent = json.dumps(client.messages, ensure_ascii=False)
        self.assertNotIn("13800138000", sent)
        self.assertNotIn("a@b.com", sent)
        self.assertIn("【手机号】", sent)
        self.assertIn("【邮箱】", sent)


class ClassifyFeatureTest(unittest.TestCase):
    def test_classify_valid_label(self):
        client = FakeClient(
            {"classify_item": {"label": "招聘", "confidence": 1.4, "reason": "有薪资"}}
        )
        result = classify_item(
            client, ClassifyRequest(text="招聘 Java", labels=["招聘", "新闻"])
        )
        self.assertEqual(result.label, "招聘")
        self.assertEqual(result.confidence, 1.0)

    def test_classify_invalid_label_is_rejected(self):
        client = FakeClient({"classify_item": {"label": "广告", "confidence": 0.9}})
        result = classify_item(
            client, ClassifyRequest(text="x", labels=["招聘", "新闻"])
        )
        self.assertIsNone(result)

    def test_classify_batch(self):
        def reply(messages):
            keys = re.findall(r"^\[([^\]]+)\]", messages[1]["content"], re.MULTILINE)
            return {
                "results": [
                    {"id": key, "label": "招聘", "confidence": 0.8} for key in keys
                ]
            }

        client = FakeClient({"classify_items": reply})
        result = classify_items(
            client,
            [("a", "t1", "x"), ("b", "t2", "y")],
            ["招聘", "新闻"],
        )
        self.assertEqual(result["a"].label, "招聘")
        self.assertEqual(result["b"].label, "招聘")


class ScoreFeatureTest(unittest.TestCase):
    def test_score_is_clamped(self):
        client = FakeClient({"score_relevance": {"score": 1.5, "reason": "ok"}})
        result = score_relevance(client, ScoreRequest(query="java", text="java 招聘"))
        self.assertEqual(result.score, 1.0)

    def test_batch_score(self):
        def reply(messages):
            keys = re.findall(r"^\[([^\]]+)\]", messages[1]["content"], re.MULTILINE)
            return {
                "results": [
                    {"id": key, "score": 0.5, "reason": "half"} for key in keys
                ]
            }

        client = FakeClient({"score_relevance_batch": reply})
        result = score_relevance_batch(
            client,
            "java",
            [BatchScoreItem("a", "java"), BatchScoreItem("b", "python")],
        )
        self.assertEqual(result["a"].score, 0.5)
        self.assertEqual(result["b"].score, 0.5)

    def test_batch_failure_falls_back_to_single(self):
        client = FakeClient(
            {
                "score_relevance_batch": LlmError("batch down"),
                "score_relevance": {"score": 0.7},
            }
        )
        result = score_relevance_batch(
            client, "java", [BatchScoreItem("a", "java"), BatchScoreItem("b", "go")]
        )
        self.assertEqual(result["a"].score, 0.7)
        self.assertEqual(result["b"].score, 0.7)


class RewriteFeatureTest(unittest.TestCase):
    def test_original_is_first_and_deduped(self):
        client = FakeClient(
            {"rewrite_query": {"queries": ["Java 后端", "Java 开发", "Java 后端"]}}
        )
        result = rewrite_query(
            client, QueryRewriteRequest(query="Java 后端", max_queries=3)
        )
        self.assertEqual(result.queries, ["Java 后端", "Java 开发"])

    def test_rewrite_failure_returns_none(self):
        client = FakeClient({"rewrite_query": LlmError("down")})
        result = rewrite_query(client, QueryRewriteRequest(query="x"))
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
