"""极简 XLSX 写出器：只用标准库，不引入 openpyxl / pandas。

只要能被 Excel / WPS / LibreOffice 正常打开即可：单工作表、表头加粗、
首行冻结、自动筛选、列宽按内容估算。数字写成数字，其余写成内联字符串，
避免 ID、BV 号之类被 Excel 自动转科学计数法。
"""

from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import Any, Iterable, List, Sequence, Tuple
from xml.etree import ElementTree
from xml.sax.saxutils import escape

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


def write_workbook(
    path: str | Path,
    columns: Sequence[str],
    rows: Iterable[Sequence[Any]],
    *,
    sheet_name: str = "Sheet1",
) -> int:
    """把二维数据写成 xlsx；返回数据行数（不含表头）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = [str(name) for name in columns]
    total_rows = 0
    widths = [max(8, min(60, _display_width(name) + 2)) for name in columns]

    # 列宽需要先扫一遍；数据量按抓取结果量级，内存里只多一份宽度
    materialized = []
    for row in rows:
        values = list(row)
        materialized.append(values)
        total_rows += 1
        for index, value in enumerate(values):
            if index < len(widths):
                widths[index] = max(
                    widths[index], min(60, _display_width(value) + 2)
                )

    sheet_views = (
        '<sheetViews><sheetView tabSelected="1" workbookViewId="0">'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        "</sheetView></sheetViews>"
    )
    cols = "<cols>" + "".join(
        f'<col min="{index + 1}" max="{index + 1}" width="{width}" customWidth="1"/>'
        for index, width in enumerate(widths)
    ) + "</cols>"
    last_col = _column_name(max(0, len(columns) - 1))
    dimension = f"A1:{last_col}{max(1, total_rows + 1)}"
    auto_filter = (
        f'<autoFilter ref="{dimension}"/>' if columns and total_rows else ""
    )

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _CONTENT_TYPES)
        archive.writestr("_rels/.rels", _ROOT_RELS)
        archive.writestr("xl/_rels/workbook.xml.rels", _WORKBOOK_RELS)
        archive.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f'<sheets><sheet name="{escape(_sheet_name(sheet_name))}" sheetId="1" r:id="rId1"/></sheets>'
            "</workbook>",
        )
        archive.writestr("xl/styles.xml", _STYLES)

        with archive.open("xl/worksheets/sheet1.xml", "w") as sheet:
            sheet.write(
                (
                    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    f"<dimension ref=\"{dimension}\"/>"
                    f"{sheet_views}{cols}"
                    '<sheetData>'
                ).encode("utf-8")
            )
            header_cells = "".join(
                _cell_xml(f"{_column_name(index)}1", name, style=1)
                for index, name in enumerate(columns)
            )
            sheet.write(f'<row r="1">{header_cells}</row>'.encode("utf-8"))
            for row_index, values in enumerate(materialized, start=2):
                cells = "".join(
                    _cell_xml(
                        f"{_column_name(index)}{row_index}",
                        value if index < len(columns) else "",
                    )
                    for index, value in enumerate(values[: len(columns)])
                )
                sheet.write(f'<row r="{row_index}">{cells}</row>'.encode("utf-8"))
            sheet.write(b"</sheetData>" + auto_filter.encode("utf-8") + b"</worksheet>")

    return total_rows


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
