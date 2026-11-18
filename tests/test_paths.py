"""路径解析测试：模拟"exe 旁没有配置"时从打包资源复制一份出来。"""

import tempfile
import unittest
from pathlib import Path

from crawler.paths import resolve_config


class PathsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

        self.base = self.root / "app"          # 相当于 exe 所在目录
        self.base.mkdir()
        self.bundled = self.root / "bundle"    # 相当于 PyInstaller 的 _MEIPASS
        (self.bundled / "config").mkdir(parents=True)

    def test_uses_local_config_when_present(self):
        local = self.base / "config" / "sites.yaml"
        local.parent.mkdir()
        local.write_text("sites: {}", encoding="utf-8")

        self.assertEqual(resolve_config(self.base), local)

    def test_copies_bundled_config_on_first_run(self):
        source = self.bundled / "config" / "sites.yaml"
        source.write_text("sites: {}\n", encoding="utf-8")

        resolved = resolve_config(self.base, self.bundled)

        self.assertEqual(resolved, self.base / "config" / "sites.yaml")
        self.assertEqual(resolved.read_text(encoding="utf-8"), "sites: {}\n")

    def test_missing_everywhere_raises(self):
        with self.assertRaises(FileNotFoundError):
            resolve_config(self.base, self.bundled)


if __name__ == "__main__":
    unittest.main()
