"""Excel 导出：xlsx 结构、Pipeline 输出与失败回写。"""

from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path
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


class PipelineXlsxTest(unittest.TestCase):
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
