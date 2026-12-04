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


if __name__ == "__main__":
    unittest.main()
