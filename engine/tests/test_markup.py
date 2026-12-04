# -*- coding: utf-8 -*-
"""notes/065：正文 markdown 清理。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server as s  # noqa: E402


class MarkupCleanTest(unittest.TestCase):
    def test_backticks_and_bold_removed(self):
        raw = "*足弓的挤压*：她`首先`将`注意力`集中在**足弓**，`一紧一松`。"
        out = s._clean_markup(raw)
        self.assertEqual(out, "*足弓的挤压*：她首先将注意力集中在足弓，一紧一松。")

    def test_single_star_kept(self):
        raw = "*她抬起头，看着你。*"
        self.assertEqual(s._clean_markup(raw), raw)

    def test_underscore_bold_removed(self):
        self.assertEqual(s._clean_markup("__重点__内容"), "重点内容")

    def test_bold_space_collapsed(self):
        self.assertEqual(s._clean_markup("**重点**  内容"), "重点 内容")

    def test_empty(self):
        self.assertEqual(s._clean_markup(""), "")


class StreamMarkupTest(unittest.TestCase):
    """流式逐 token 时 ** 被拆开也不能漏出（notes/070 §流式）。"""

    @staticmethod
    def _run(pieces):
        f = s.StreamTextFilter()
        return "".join(f.feed(p) for p in pieces) + f.flush()

    def test_bold_split_into_single_stars_removed(self):
        out = self._run(["**", "加粗", "**", "文字"])
        self.assertNotIn("*", out)
        self.assertEqual(out, "加粗文字")

    def test_bold_split_char_by_char_removed(self):
        pieces = list("**重点**内容")
        out = self._run(pieces)
        self.assertNotIn("**", out)
        self.assertEqual(out, "重点内容")

    def test_single_action_star_kept(self):
        out = self._run(list("*她笑了。*"))
        self.assertEqual(out, "*她笑了。*")

    def test_mixed_action_and_bold(self):
        out = self._run(list("*动作*：**重点**"))
        self.assertEqual(out, "*动作*：重点")

    def test_triple_star_separator_removed(self):
        self.assertEqual(self._run(list("***")), "")

    def test_meta_block_still_filtered(self):
        out = self._run(["正文<nsfw_sugar>", "- x", "</nsfw_sugar>尾"])
        self.assertEqual(out, "正文尾")


if __name__ == "__main__":
    unittest.main()
