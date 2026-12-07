"""架构契约：核心模块不能反向依赖界面。

单独起子进程跑，因为 import-linter 会改写进程里已有的日志记录器，
留在测试进程里会把后面的告警断言弄丢。
"""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ImportContractTest(unittest.TestCase):
    def test_core_does_not_import_ui(self):
        probe = subprocess.run(
            [sys.executable, "-c", "import importlinter"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if probe.returncode != 0:
            self.skipTest("未安装 import-linter")
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "from importlinter.cli import lint_imports; "
                "raise SystemExit(lint_imports(no_cache=True, no_logo=True))",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(
            result.returncode,
            0,
            result.stdout + result.stderr,
        )
