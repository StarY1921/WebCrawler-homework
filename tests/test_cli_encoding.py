"""命令行输出的编码兜底（1.38.2）。

GitHub Actions 的 windows runner 是英文系统，stdout 被重定向时默认编码是 cp1252；
打印中文 / emoji 会抛 UnicodeEncodeError，CI 因此在 671 个测试里挂了 2 个。
这里复现那个场景：把 stdout 换成严格的 cp1252 流，确认 CLI 仍能正常输出。
"""

from __future__ import annotations

import io
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

from crawler import cli

SITE = {
    "demo": {
        "name": "演示站点",
        "start_urls": ["https://example.com/"],
        "output": "data/demo",
        "list": {"container": "div.item", "fields": {"title": "span"}},
    }
}


class CliEncodingTest(unittest.TestCase):
    def test_chinese_output_on_cp1252_stream(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sites.yaml"
            path.write_text(
                yaml.safe_dump({"defaults": {"delay": 0}, "sites": SITE},
                               allow_unicode=True),
                encoding="utf-8",
            )
            buffer = io.BytesIO()
            stream = io.TextIOWrapper(buffer, encoding="cp1252", errors="strict")
            original_out, original_err = sys.stdout, sys.stderr
            sys.stdout, sys.stderr = stream, stream
            try:
                code = cli.main(["check-config", "-c", str(path)])
                stream.flush()
            finally:
                sys.stdout, sys.stderr = original_out, original_err
            output = buffer.getvalue().decode("utf-8", "replace")

        self.assertEqual(code, 0)
        self.assertIn("配置体检", output)


if __name__ == "__main__":
    unittest.main()
