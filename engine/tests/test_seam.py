# -*- coding: utf-8 -*-
"""多轮接缝去重。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server as s  # noqa: E402


class SeamDedupeTest(unittest.TestCase):
    def test_exact_last_line_stripped(self):
        prev = "前面剧情。\n「今晚大家睡得早的话……你要不要来找我说说话？」"
        piece = ("「今晚大家睡得早的话……你要不要来找我说说话？」\n\n"
                 "这句话落下之后，她并没有等你回答，便自顾自地拿起一块西瓜。")
        out = s._strip_seam_repeat(prev, piece)
        self.assertNotIn("今晚大家睡得早", out)
        self.assertIn("这句话落下之后", out)

    def test_quote_at_end_of_long_line_stripped(self):
        prev = ("她没有立刻再做小动作，只是安静地吃着西瓜。过了半晌，她才状似不经意地问了一句："
                "「今晚大家睡得早的话……你要不要来找我说说话？」")
        piece = ("「今晚大家睡得早的话……你要不要来找我说说话？」\n\n"
                 "这句话落下之后，她并没有等你回答，便自顾自地拿起一块西瓜咬了一口。")
        out = s._strip_seam_repeat(prev, piece)
        self.assertNotIn("今晚大家睡得早", out)
        self.assertIn("这句话落下之后", out)

    def test_different_opening_kept(self):
        prev = "前面剧情。\n「今晚大家睡得早的话……你要不要来找我说说话？」"
        piece = "拉链齿一路滑到底，发出轻微的金属摩擦声。"
        self.assertEqual(s._strip_seam_repeat(prev, piece), piece)

    def test_short_repeat_not_stripped(self):
        prev = "嗯。"
        piece = "嗯。她抬起头。"
        self.assertEqual(s._strip_seam_repeat(prev, piece), piece)


if __name__ == "__main__":
    unittest.main()
