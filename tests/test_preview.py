"""结果预览测试：单元格格式化、排序/过滤/导出是纯函数，控件部分无图形环境时跳过。"""

import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

from crawler.ui import preview as preview_module
from crawler.ui.preview import (
    MAX_ROWS,
    ResultPreview,
    column_width,
    export_csv,
    format_cell,
    row_matches,
    sort_key,
)


def _tk_available() -> bool:
    try:
        root = tk.Tk()
    except tk.TclError:
        return False
    root.withdraw()
    root.destroy()
    return True


TK_OK = _tk_available()


class FormatCellTest(unittest.TestCase):
    def test_plain_value(self):
        self.assertEqual(format_cell("爱因斯坦"), "爱因斯坦")

    def test_none(self):
        self.assertEqual(format_cell(None), "")

    def test_list_joined(self):
        self.assertEqual(format_cell(["历史", "科学"]), "历史 | 科学")

    def test_dict_as_json(self):
        self.assertEqual(format_cell({"a": 1}), '{"a": 1}')

    def test_multiline_collapsed(self):
        self.assertEqual(format_cell("第一行\n第二行"), "第一行 ⏎ 第二行")

    def test_long_text_truncated(self):
        text = format_cell("字" * 500)
        self.assertTrue(text.endswith("…"))
        self.assertLessEqual(len(text), 300)


class ColumnWidthTest(unittest.TestCase):
    def test_wide_narrow_default(self):
        self.assertGreater(column_width("text"), column_width("link"))
        self.assertEqual(column_width("whatever"), 180)


class SortKeyTest(unittest.TestCase):
    def test_numbers_sort_before_text(self):
        values = ["10", "2", "abc"]
        self.assertEqual(sorted(values, key=sort_key), ["2", "10", "abc"])

    def test_numeric_field(self):
        self.assertLess(sort_key(2), sort_key(10))

    def test_case_insensitive_text(self):
        self.assertEqual(sort_key("Apple")[2], sort_key("apple")[2])


class RowMatchesTest(unittest.TestCase):
    def test_matches_any_field(self):
        item = {"text": "Hello World", "author": "Someone"}
        self.assertTrue(row_matches(item, "hello"))
        self.assertTrue(row_matches(item, "SOME"))
        self.assertFalse(row_matches(item, "missing"))

    def test_empty_query_matches_everything(self):
        self.assertTrue(row_matches({"a": ""}, "   "))

    def test_matches_list_values(self):
        self.assertTrue(row_matches({"tags": ["历史", "科学"]}, "科学"))


class ExportCsvTest(unittest.TestCase):
    def test_writes_header_and_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.csv"
            count = export_csv(
                str(path),
                ["title", "tags"],
                [{"title": "a", "tags": ["x", "y"]}, {"title": "b"}],
            )
            self.assertEqual(count, 2)
            text = path.read_text(encoding="utf-8-sig")
            lines = text.strip().splitlines()
            self.assertEqual(lines[0], "title,tags")
            self.assertEqual(lines[1], "a,x | y")
            self.assertEqual(lines[2], "b,")


@unittest.skipUnless(TK_OK, "没有可用的图形环境")
class ResultPreviewWidgetTest(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.preview = ResultPreview(self.root)
        self.preview.pack()

    def test_columns_and_rows(self):
        self.preview.set_columns(["text", "author"])
        self.preview.add({"text": "名言", "author": "某人"})
        self.preview.add({"text": "第二条", "author": "另一个人"})

        self.assertEqual(self.preview.rows, 2)
        self.assertEqual(len(self.preview.tree.get_children()), 2)
        self.assertEqual(
            self.preview.tree.item(self.preview.tree.get_children()[0], "values"),
            ("名言", "某人"),
        )

    def test_missing_and_extra_fields(self):
        self.preview.set_columns(["text"])
        self.preview.add({"text": "有值", "extra": "忽略"})

        values = self.preview.tree.item(self.preview.tree.get_children()[0], "values")
        self.assertEqual(values, ("有值",))

        self.preview.add({})
        values = self.preview.tree.item(self.preview.tree.get_children()[1], "values")
        self.assertEqual(values, ("",))

    def test_clear(self):
        self.preview.set_columns(["text"])
        self.preview.add({"text": "一条"})
        self.preview.clear()

        self.assertEqual(self.preview.rows, 0)
        self.assertEqual(len(self.preview.tree.get_children()), 0)

    def test_row_cap(self):
        with mock.patch.object(preview_module, "MAX_ROWS", 2):
            self.preview.set_columns(["text"])
            for index in range(5):
                self.preview.add({"text": f"第 {index} 条"})

        self.assertEqual(self.preview.rows, 2)
        self.assertEqual(len(self.preview.tree.get_children()), 2)

    def test_add_before_columns_is_ignored(self):
        self.preview.add({"text": "无处安放"})
        self.assertEqual(self.preview.rows, 0)

    def test_default_cap_constant_is_sane(self):
        self.assertGreaterEqual(MAX_ROWS, 100)

    # ------------------------------------------------------------------
    # 排序 / 过滤 / 清空
    # ------------------------------------------------------------------

    def _values(self):
        return [
            self.preview.tree.item(iid, "values")
            for iid in self.preview.tree.get_children()
        ]

    def test_sort_cycles_asc_desc_none(self):
        self.preview.set_columns(["text"])
        for text in ("b", "a", "c"):
            self.preview.add({"text": text})

        self.preview._toggle_sort("text")
        self.assertEqual(self._values(), [("a",), ("b",), ("c",)])
        self.assertIn("▲", self.preview.tree.heading("text")["text"])

        self.preview._toggle_sort("text")
        self.assertEqual(self._values(), [("c",), ("b",), ("a",)])

        self.preview._toggle_sort("text")
        self.assertEqual(self._values(), [("b",), ("a",), ("c",)])

    def test_sort_numeric_column(self):
        self.preview.set_columns(["price"])
        for price in ("10", "2", "1"):
            self.preview.add({"price": price})
        self.preview._toggle_sort("price")
        self.assertEqual(self._values(), [("1",), ("2",), ("10",)])

    def test_missing_filter_respects_columns_search_sort_and_clear(self):
        preview = self.preview
        preview.set_columns(["title", "votes"])
        preview.add_many([{"title": "abc", "votes": 0}, {"title": "aardvark", "votes": " "},
                          {"title": "apple"}, {"title": "other", "votes": []}])
        preview._toggle_missing()
        self.assertEqual(preview.visible_rows, 3)
        preview._filter_var.set("a")
        preview._toggle_sort("title")
        self.assertEqual([i["title"] for i in preview._visible_items()], ["aardvark", "apple"])
        preview.add({"title": "additional", "votes": 42})
        preview._render()
        self.assertEqual(preview.visible_rows, 2)
        preview.clear()
        preview.add({"title": "new", "votes": 0})
        self.assertEqual(preview.visible_rows, 1)
        self.assertFalse(preview._missing_only)

    def test_filter_narrows_view(self):
        self.preview.set_columns(["text"])
        self.preview.add({"text": "apple pie"})
        self.preview.add({"text": "banana"})
        self.preview.add({"text": "apple tart"})

        self.preview._filter_var.set("apple")
        self.preview._render()

        self.assertEqual(self.preview.visible_rows, 2)
        self.assertEqual(self.preview.rows, 3)
        self.assertIn("筛选后 2", self.preview._note_var.get())

    def test_filter_no_match_shows_hint(self):
        self.preview.set_columns(["text"])
        self.preview.add({"text": "apple"})
        self.preview._filter_var.set("zzz")
        self.preview._render()
        self.assertEqual(self.preview.visible_rows, 0)

    def test_clear_resets_sort_and_filter(self):
        self.preview.set_columns(["text"])
        self.preview.add({"text": "b"})
        self.preview.add({"text": "a"})
        self.preview._toggle_sort("text")
        self.preview._filter_var.set("a")

        self.preview.clear()

        self.assertIsNone(self.preview._sort_column)
        self.assertEqual(self.preview._filter_var.get(), "")
        self.assertEqual(self.preview.visible_rows, 0)

    def test_add_while_filtered_updates_view(self):
        self.preview.set_columns(["text"])
        self.preview._filter_var.set("hit")
        self.preview.add({"text": "hit one"})
        self.preview._render()
        self.assertEqual(self.preview.visible_rows, 1)

        self.preview.add({"text": "other"})
        self.preview._render()
        self.assertEqual(self.preview.rows, 2)
        self.assertEqual(self.preview.visible_rows, 1)


if __name__ == "__main__":
    unittest.main()
