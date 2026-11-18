"""本机密钥存储测试：只验证往返与损坏输入，不依赖真实 API。"""

import unittest

from crawler.secret_store import protect, unprotect


class SecretStoreTest(unittest.TestCase):
    def test_round_trip(self):
        key = "sk-test-中文-123"
        stored = protect(key)

        self.assertNotEqual(stored, key)
        self.assertEqual(unprotect(stored), key)

    def test_empty_value_stays_empty(self):
        self.assertEqual(protect(""), "")
        self.assertEqual(unprotect(""), "")

    def test_corrupt_value_returns_empty(self):
        self.assertEqual(unprotect("dpapi:not-base64!!"), "")
        self.assertEqual(unprotect("unknown-format"), "")

    def test_same_key_can_be_protected_twice(self):
        key = "sk-test-123"
        first = protect(key)
        second = protect(key)

        self.assertEqual(unprotect(first), key)
        self.assertEqual(unprotect(second), key)


if __name__ == "__main__":
    unittest.main()
