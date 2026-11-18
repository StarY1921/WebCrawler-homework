"""版本清单比较测试：只做纯函数，不依赖网络。"""

import unittest

from crawler.update import describe_manifest, version_key


class VersionKeyTest(unittest.TestCase):
    def test_numeric_order(self):
        self.assertGreater(version_key("1.10.0"), version_key("1.9.9"))
        self.assertEqual(version_key("v1.6.0"), (1, 6, 0))

    def test_non_numeric_falls_back(self):
        self.assertEqual(version_key("dev"), (0,))


class DescribeManifestTest(unittest.TestCase):
    def test_newer(self):
        newer, message = describe_manifest(
            {"version": "1.7.0", "url": "https://example.com/app.exe", "notes": "修复"},
            current="1.6.0",
        )
        self.assertTrue(newer)
        self.assertIn("1.7.0", message)
        self.assertIn("https://example.com/app.exe", message)

    def test_same_or_older(self):
        newer, message = describe_manifest({"version": "1.6.0"}, current="1.6.0")
        self.assertFalse(newer)
        self.assertIn("最新", message)


if __name__ == "__main__":
    unittest.main()
