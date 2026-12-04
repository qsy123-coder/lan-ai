# -*- coding: utf-8 -*-
"""写坏的 sug 块清理（notes/065 §11）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server as s  # noqa: E402


class BadSugTest(unittest.TestCase):
    def test_quoted_closed_removed(self):
        raw = '正文到这里。\n"sug>她可能会用脚继续挑逗，然后停下。 </sug>"'
        self.assertEqual(s._strip_bad_sug(raw), "正文到这里。")

    def test_quoted_unclosed_removed(self):
        raw = '正文到这里。\n"sug>她可能会突然抽出脚，戳弄你的尿道口。"'
        self.assertEqual(s._strip_bad_sug(raw), "正文到这里。")

    def test_bare_removed(self):
        raw = "正文到这里。\nsug>她可能会继续。"
        self.assertEqual(s._strip_bad_sug(raw), "正文到这里。")

    def test_proper_block_kept(self):
        raw = "正文。<sug>建议一|建议二|建议三</sug>"
        self.assertEqual(s._strip_bad_sug(raw), raw)

    def test_strip_sug_removes_proper_for_history(self):
        raw = "正文。<sug>建议一|建议二|建议三</sug>"
        self.assertEqual(s._strip_sug(raw), "正文。")


class ArchiveCleanTest(unittest.TestCase):
    def test_drops_engine_continue_and_merges(self):
        cont = s.ARCHIVE_CONTINUE_PREFIX + "，不要重复。"
        msgs = [
            {"role": "assistant", "content": "开场"},
            {"role": "user", "content": "今天有点累"},
            {"role": "assistant", "content": "A"},
            {"role": "user", "content": cont},
            {"role": "assistant", "content": "B"},
            {"role": "user", "content": cont},
            {"role": "assistant", "content": "C"},
        ]
        out = s.clean_archive_messages(msgs)
        self.assertEqual([m["role"] for m in out],
                         ["assistant", "user", "assistant"])
        self.assertEqual(out[2]["content"], "A\n\nB\n\nC")

    def test_manual_continue_kept(self):
        msgs = [{"role": "user", "content": "继续"},
                {"role": "assistant", "content": "正文"}]
        out = s.clean_archive_messages(msgs)
        self.assertEqual(out[0]["content"], "继续")


if __name__ == "__main__":
    unittest.main()
