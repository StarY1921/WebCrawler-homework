"""存档过滤使用空样本测试，不接触本机密钥。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.make_archive import collect_files


class ArchiveCollectionTest(unittest.TestCase):
    def test_share_excludes_dotenv_at_every_depth_and_keeps_example_pack(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name in (
                ".env", ".env.local", ".env.production", ".env.example",
                "WebCrawler/.env", "WebCrawler/.ENV.LOCAL", "WebCrawler/.env.example",
                "examples/packs/quotes-offline.zip", "WebCrawler/examples/packs/quotes-offline.zip",
                "backup.zip",
            ):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()

            def collected(full=False):
                return {
                    path.as_posix()
                    for path in collect_files(root, include_git=False, include_extras=False, full=full)
                }

            expected = {
                ".env.example", "WebCrawler/.env.example",
                "examples/packs/quotes-offline.zip", "WebCrawler/examples/packs/quotes-offline.zip",
            }
            self.assertEqual(collected(), expected)
            self.assertTrue(expected | {".env", "WebCrawler/.ENV.LOCAL"} <= collected(full=True))
            self.assertNotIn("backup.zip", collected(full=True))
