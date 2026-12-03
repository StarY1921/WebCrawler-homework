"""极简 XLSX 写出器：只用标准库，不引入 openpyxl / pandas。

只要能被 Excel / WPS / LibreOffice 正常打开即可：单工作表、表头加粗、
首行冻结、自动筛选、列宽按内容估算。数字写成数字，其余写成内联字符串，
避免 ID、BV 号之类被 Excel 自动转科学计数法。
"""

from __future__ import annotations

import re
import shutil
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path
from typing import Any, Iterable, List, Sequence, Tuple
from xml.etree import ElementTree
from xml.sax.saxutils import escape, quoteattr

# XML 1.0 不允许的控制字符（抓取内容里偶尔会有）
_BAD_XML = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F]")
_INVALID_SHEET = re.compile(r"[\[\]:*?/\\]")

_CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
</Types>"""

_ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>"""

_WORKBOOK_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>"""

_STYLES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <fonts count="2">
    <font><sz val="11"/><name val="Calibri"/></font>
    <font><b/><sz val="11"/><color rgb="FF1F2418"/><name val="Calibri"/></font>
  </fonts>
  <fills count="3">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFE4E7D8"/><bgColor indexed="64"/></patternFill></fill>
  </fills>
  <borders count="2">
    <border><left/><right/><top/><bottom/><diagonal/></border>
    <border><left/><right/><top/><bottom style="thin"><color rgb="FFB8BCA8"/></bottom><diagonal/></border>
  </borders>
  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
  <cellXfs count="2">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1">
      <alignment vertical="center" wrapText="0"/>
    </xf>
    <xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1">
      <alignment vertical="center"/>
    </xf>
  </cellXfs>
  <cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""


def _clean(value: Any) -> str:
    text = "" if value is None else str(value)
    return _BAD_XML.sub("", text)


def _column_name(index: int) -> str:
    """0 → A，25 → Z，26 → AA。"""
    name = ""
    number = index + 1
    while number:
        number, remainder = divmod(number - 1, 26)
        name = chr(65 + remainder) + name
    return name


def _display_width(value: Any) -> int:
    text = _clean(value)
    width = 0
    for char in text:
        width += 2 if ord(char) > 0x2E80 else 1
    return width


def _cell_xml(ref: str, value: Any, style: int = 0) -> str:
    style_attr = f' s="{style}"' if style else ""
    if value is None or value == "":
        return f'<c r="{ref}"{style_attr}/>'
    if isinstance(value, bool):
        return f'<c r="{ref}" t="b"{style_attr}><v>{1 if value else 0}</v></c>'
    if isinstance(value, (int, float)):
        return f'<c r="{ref}"{style_attr}><v>{value}</v></c>'
    if isinstance(value, (list, tuple)):
        text = " | ".join(_clean(part) for part in value)
    elif isinstance(value, dict):
        import json

        text = json.dumps(value, ensure_ascii=False, default=str)
    else:
        text = _clean(value)
    text = escape(text)
    preserve = ' xml:space="preserve"' if text != text.strip() else ""
    return (
        f'<c r="{ref}" t="inlineStr"{style_attr}><is><t{preserve}>{text}</t></is></c>'
    )


def _sheet_name(name: str) -> str:
    cleaned = _INVALID_SHEET.sub("_", str(name or "").strip()) or "Sheet1"
    return cleaned[:31]


class XlsxWriter:
    """逐行暂存工作表，保存时把最终列宽和筛选范围写在行数据之前。"""

    def __init__(self, path: str | Path, columns: Sequence[str], sheet_name: str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.sheet_name = _sheet_name(sheet_name)
        self.columns = [str(name) for name in columns]
        self._letters = [_column_name(i) for i in range(len(self.columns))]
        self._widths = [max(8, min(60, _display_width(name) + 2)) for name in self.columns]
        self.count = 0
        # 小表留在内存，大表自动转为磁盘临时文件。
        self._rows = tempfile.SpooledTemporaryFile(max_size=256 * 1024, dir=self.path.parent)

    def append(self, values: Iterable[Any]) -> None:
        row_number = self.count + 2
        cells = []
        for index, (letter, value) in enumerate(zip(self._letters, values)):
            if self._widths[index] < 60:
                width = min(60, _display_width(value) + 2)
                self._widths[index] = max(self._widths[index], width)
            cells.append(_cell_xml(f"{letter}{row_number}", value))
        self._rows.write(f'<row r="{row_number}">{"".join(cells)}</row>'.encode("utf-8"))
        self.count += 1

    def save(self) -> int:
        # 与目标放在同一目录，ZIP 完整关闭后才替换旧工作簿。
        staging = tempfile.NamedTemporaryFile(dir=self.path.parent, suffix=".tmp", delete=False)
        staged_path = Path(staging.name)
        try:
            with staging, zipfile.ZipFile(staging, "w", zipfile.ZIP_DEFLATED) as archive:
                self._write_archive(archive)
            staged_path.replace(self.path)
        finally:
            staged_path.unlink(missing_ok=True)
        return self.count

    def close(self) -> None:
        self._rows.close()

    def _write_archive(self, archive: zipfile.ZipFile) -> None:
        archive.writestr("[Content_Types].xml", _CONTENT_TYPES)
        archive.writestr("_rels/.rels", _ROOT_RELS)
        archive.writestr("xl/_rels/workbook.xml.rels", _WORKBOOK_RELS)
        archive.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f'<sheets><sheet name={quoteattr(self.sheet_name)} sheetId="1" r:id="rId1"/></sheets>'
            "</workbook>",
        )
        archive.writestr("xl/styles.xml", _STYLES)

        last_col = self._letters[-1] if self._letters else "A"
        dimension = f"A1:{last_col}{self.count + 1}"
        cols = "".join(
            f'<col min="{i}" max="{i}" width="{width}" customWidth="1"/>'
            for i, width in enumerate(self._widths, start=1)
        )
        header_cells = "".join(
            _cell_xml(f"{letter}1", name, style=1)
            for letter, name in zip(self._letters, self.columns)
        )
        prefix = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f'<dimension ref="{dimension}"/>'
            '<sheetViews><sheetView tabSelected="1" workbookViewId="0">'
            '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
            f'</sheetView></sheetViews><cols>{cols}</cols><sheetData><row r="1">{header_cells}</row>'
        ).encode("utf-8")
        auto_filter = f'<autoFilter ref="{dimension}"/>' if self.columns and self.count else ""
        suffix = f"</sheetData>{auto_filter}</worksheet>".encode("utf-8")
        member = zipfile.ZipInfo("xl/worksheets/sheet1.xml")
        member.compress_type = archive.compression
        member.file_size = len(prefix) + self._rows.tell() + len(suffix)
        with archive.open(member, "w") as sheet:
            sheet.write(prefix)
            self._rows.seek(0)
            shutil.copyfileobj(self._rows, sheet, length=64 * 1024)
            sheet.write(suffix)


def write_workbook(
    path: str | Path,
    columns: Sequence[str],
    rows: Iterable[Sequence[Any]],
    *,
    sheet_name: str = "Sheet1",
) -> int:
    """把二维数据写成 xlsx；返回数据行数（不含表头）。"""
    with closing(XlsxWriter(path, columns, sheet_name)) as writer:
        for row in rows:
            writer.append(row)
        return writer.save()


def read_workbook(path: str | Path) -> Tuple[List[str], List[List[Any]]]:
    """读回本工具写出的 xlsx（内联字符串），返回 (表头, 数据行)。

    只用于失败重跑时回写 Excel；外部复杂工作簿（共享字符串、多工作表）
    不在支持范围内。
    """
    namespace = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(path) as archive:
        xml = archive.read("xl/worksheets/sheet1.xml")
    root = ElementTree.fromstring(xml)
    rows: List[List[Any]] = []
    for row in root.findall(".//m:sheetData/m:row", namespace):
        values: List[Any] = []
        for cell in row.findall("m:c", namespace):
            text = cell.find("m:is/m:t", namespace)
            if text is not None:
                values.append(text.text or "")
                continue
            number = cell.find("m:v", namespace)
            if number is None or number.text is None:
                values.append("")
                continue
            raw = number.text
            try:
                values.append(int(raw))
            except ValueError:
                try:
                    values.append(float(raw))
                except ValueError:
                    values.append(raw)
        rows.append(values)
    if not rows:
        return [], []
    header = [str(value) for value in rows[0]]
    data = [
        list(row) + [""] * (len(header) - len(row))
        for row in rows[1:]
    ]
    return header, data
