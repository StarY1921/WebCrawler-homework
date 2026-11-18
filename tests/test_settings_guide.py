# -*- coding: utf-8 -*-
import tempfile
import unittest
from pathlib import Path

from crawler.ui.settings import Settings, load_settings, save_settings


class SeenGuideTest(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            self.assertTrue(
                save_settings(path, Settings(seen_guide=True, site="quotes"))
            )
            loaded = load_settings(path)
            self.assertIsNotNone(loaded)
            self.assertTrue(loaded.seen_guide)
            self.assertEqual(loaded.site, "quotes")


if __name__ == "__main__":
    unittest.main()
