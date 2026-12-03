"""Excel 导出：xlsx 结构、Pipeline 输出与失败回写。"""

from __future__ import annotations

import gc
import tempfile
import unittest
import weakref
import zipfile
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

from crawler.pipeline import Pipeline, expand_formats
from crawler.retry import merge_outputs
from crawler.xlsx import write_workbook

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def sheet_rows(path: Path) -> list[list[str]]:
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("xl/worksheets/sheet1.xml")
    root = ElementTree.fromstring(xml)
    rows: list[list[str]] = []
    for row in root.findall(".//m:sheetData/m:row", NS):
        values: list[str] = []
        for cell in row.findall("m:c", NS):
            text = cell.find("m:is/m:t", NS)
            if text is not None:
                values.append(text.text or "")
            else:
                number = cell.find("m:v", NS)
                values.append(number.text if number is not None else "")
        rows.append(values)
    return rows


class XlsxWriterTest(unittest.TestCase):
    def test_write_and_read_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.xlsx"
            count = write_workbook(
                path,
                ["title", "price", "note"],
                [
                    ["A & B", 42, "中文"],
                    ["<tag>", 3.5, ["x", "y"]],
                ],
                sheet_name="demo",
            )
            self.assertEqual(count, 2)
            self.assertTrue(path.is_file())

            with zipfile.ZipFile(path) as archive:
                names = set(archive.namelist())
                sheet = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
            self.assertIn("xl/workbook.xml", names)
            self.assertIn("xl/styles.xml", names)
            self.assertIn('state="frozen"', sheet)
            self.assertIn("<autoFilter", sheet)

            rows = sheet_rows(path)
            self.assertEqual(rows[0], ["title", "price", "note"])
            self.assertEqual(rows[1][0], "A & B")
            self.assertEqual(rows[1][2], "中文")
            self.assertEqual(rows[2][0], "<tag>")
            self.assertEqual(rows[2][2], "x | y")

    def test_empty_book(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "empty.xlsx"
            self.assertEqual(write_workbook(path, ["a", "b"], []), 0)
            rows = sheet_rows(path)
            self.assertEqual(rows, [["a", "b"]])

    def test_failed_archive_write_keeps_previous_workbook(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "results.xlsx"
            write_workbook(path, ["title"], [["previous"]])
            previous = path.read_bytes()
            with patch.object(zipfile.ZipFile, "writestr", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    write_workbook(path, ["title"], [["replacement"]])
            self.assertEqual(path.read_bytes(), previous)
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_single_pass_rows_keep_dimensions_widths_and_cell_types(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mixed.xlsx"
            rows = iter([["短", True, 1], [], ["汉" * 40, False, 2.5, "extra"]])
            name = '产品 "A"'
            self.assertEqual(write_workbook(path, ["text", "flag", "num"], rows, sheet_name=name), 3)
            with zipfile.ZipFile(path) as archive:
                sheet = ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml"))
                workbook = ElementTree.fromstring(archive.read("xl/workbook.xml"))
            self.assertEqual(workbook.find("m:sheets/m:sheet", NS).get("name"), name)
            self.assertEqual(sheet.find("m:dimension", NS).get("ref"), "A1:C4")
            self.assertEqual(sheet.find("m:autoFilter", NS).get("ref"), "A1:C4")
            self.assertEqual(sheet.find("m:cols/m:col", NS).get("width"), "60")
            self.assertEqual(sheet.find('.//m:c[@r="B4"]', NS).get("t"), "b")
            self.assertEqual(sheet_rows(path)[1:], [["短", "1", "1"], [], ["汉" * 40, "0", "2.5"]])


class PipelineXlsxTest(unittest.TestCase):
    def test_pipeline_releases_cell_values_during_capture(self):
        class Text(str):
            pass

        with tempfile.TemporaryDirectory() as tmp:
            with Pipeline(Path(tmp) / "demo", ["xlsx"], ["body"]) as pipeline:
                body = Text("已保存的正文")
                reference = weakref.ref(body)
                pipeline.add({"body": body})
                del body
                gc.collect()
                self.assertIsNone(reference())
            self.assertEqual(sheet_rows(Path(tmp) / "demo.xlsx")[1], ["已保存的正文"])

    def test_initialization_failure_preserves_existing_workbook(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "demo.xlsx"
            write_workbook(path, ["title"], [["previous"]])
            with self.assertRaisesRegex(ValueError, "MySQL"):
                Pipeline(path, ["xlsx", "mysql"], ["title"])
            self.assertEqual(sheet_rows(path), [["title"], ["previous"]])
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_spool_failure_preserves_workbook_and_continues_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "demo.xlsx"
            write_workbook(path, ["title"], [["previous"]])
            with Pipeline(path, ["xlsx", "jsonl"], ["title"]) as pipeline:
                with patch("crawler.pipeline.XlsxWriter.append", side_effect=OSError("disk full")):
                    with self.assertLogs("crawler.pipeline", "WARNING"):
                        pipeline.add({"title": "A"})
                pipeline.add({"title": "B"})
            self.assertEqual(sheet_rows(path), [["title"], ["previous"]])
            lines = path.with_suffix(".jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines, ['{"title": "A"}', '{"title": "B"}'])

    def test_pipeline_writes_xlsx(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "data" / "demo"
            pipeline = Pipeline(
                base,
                ["xlsx"],
                ["title", "author"],
                ["title"],
                site_key="demo",
            )
            pipeline.add({"title": "A", "author": "某人"})
            pipeline.add({"title": "B", "author": "其他"})
            pipeline.close()

            path = base.with_suffix(".xlsx")
            self.assertTrue(path.is_file())
            rows = sheet_rows(path)
            self.assertEqual(rows[0], ["title", "author"])
            self.assertEqual(rows[1], ["A", "某人"])
            self.assertEqual(rows[2], ["B", "其他"])

    def test_all_includes_xlsx(self):
        self.assertIn("xlsx", expand_formats(["all"]))


class RetryXlsxTest(unittest.TestCase):
    def test_merge_rewrites_xlsx(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "demo"
            fields = ["title", "born"]
            pipeline = Pipeline(base, ["csv", "jsonl", "xlsx"], fields, ["title"])
            pipeline.add({"title": "A", "born": ""})
            pipeline.add({"title": "B", "born": ""})
            pipeline.close()

            merge_outputs(
                base,
                fields,
                ["title"],
                [{"title": "A", "born": "1879"}],
                site_key="demo",
            )

            rows = sheet_rows(base.with_suffix(".xlsx"))
            self.assertEqual(rows[1], ["A", "1879"])
            self.assertEqual(rows[2], ["B", ""])

    def test_merge_xlsx_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "demo"
            fields = ["title", "born"]
            pipeline = Pipeline(base, ["xlsx"], fields, ["title"])
            pipeline.add({"title": "A", "born": ""})
            pipeline.add({"title": "B", "born": ""})
            pipeline.close()

            merge_outputs(
                base,
                fields,
                ["title"],
                [{"title": "A", "born": "1879"}],
                site_key="demo",
            )

            rows = sheet_rows(base.with_suffix(".xlsx"))
            self.assertEqual(rows[1], ["A", "1879"])
            self.assertEqual(rows[2], ["B", ""])


if __name__ == "__main__":
    unittest.main()
