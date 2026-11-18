"""原理导读的结构与「代码同步」检查（不打开窗口，不需要显示器）。"""

import unittest
from pathlib import Path

from crawler.ui.guide_content import CHAPTERS

ROOT = Path(__file__).resolve().parent.parent


class GuideContentTest(unittest.TestCase):
    def test_chapters_are_complete(self):
        self.assertGreaterEqual(len(CHAPTERS), 2)
        keys = [chapter.key for chapter in CHAPTERS]
        self.assertEqual(len(keys), len(set(keys)), "章节 key 不能重复")

        for chapter in CHAPTERS:
            with self.subTest(chapter=chapter.key):
                self.assertTrue(
                    " / " in chapter.kicker, "kicker 应带编号，例如 01 / ..."
                )
                self.assertTrue(chapter.title.strip())
                self.assertTrue(chapter.summary.strip())
                self.assertTrue(chapter.paragraphs)
                self.assertTrue(chapter.code)
                self.assertTrue(chapter.notes)
                self.assertTrue(chapter.try_label.strip())
                # 200px 索引栏里最多放约 10 个汉字，超出会折成两行挤在一起
                label = chapter.nav_title or chapter.title
                self.assertLessEqual(len(label), 10, "左侧索引短标题过长")

    def test_code_blocks_match_source(self):
        """讲解里的签名和关键行必须还能在真实源码里找到。"""
        for chapter in CHAPTERS:
            for block in chapter.code:
                if not block.source_file:
                    continue
                with self.subTest(chapter=chapter.key, caption=block.caption):
                    path = ROOT / block.source_file
                    self.assertTrue(path.is_file(), f"源码不存在：{path}")
                    source = path.read_text(encoding="utf-8")
                    if block.symbol:
                        self.assertIn(block.symbol, source, "章节里引用的符号已改名")
                    if block.anchor:
                        self.assertIn(block.anchor, source, "章节里引用的代码行已改动")


if __name__ == "__main__":
    unittest.main()
