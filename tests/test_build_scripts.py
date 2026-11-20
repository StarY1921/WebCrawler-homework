"""构建脚本编码（1.38.3）。

Windows PowerShell 5.1 读脚本时：有 BOM 才按 UTF-8 解码，否则按系统 ANSI 代码页。
`build_exe.ps1` 里有中文提示，UTF-8 字节里的 `0x93 / 0x94` 在英文系统（cp1252）会被
解成智能引号 `“ ”`，脚本随即解析失败——GitHub Actions 的 Release 构建就是这么挂的。
本地是 cp936（GBK），双字节字符会把这两个字节吃掉，所以一直没暴露。

约束：仓库里所有含非 ASCII 的 `.ps1` 必须存成 **UTF-8 with BOM**。
"""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOM = b"\xef\xbb\xbf"


class PowerShellScriptEncodingTest(unittest.TestCase):
    def test_non_ascii_scripts_have_bom(self):
        scripts = sorted(ROOT.glob("*.ps1")) + sorted(ROOT.glob("tools/*.ps1"))
        self.assertTrue(scripts, "仓库里没有找到 .ps1 脚本")
        for path in scripts:
            data = path.read_bytes()
            body = data[len(BOM):] if data.startswith(BOM) else data
            if not any(byte > 0x7F for byte in body):
                continue
            with self.subTest(script=str(path.relative_to(ROOT))):
                self.assertTrue(
                    data.startswith(BOM),
                    f"{path.name} 含非 ASCII 字符，必须存成 UTF-8 with BOM，"
                    f"否则 PowerShell 5.1 在英文系统上会解析失败",
                )


if __name__ == "__main__":
    unittest.main()
