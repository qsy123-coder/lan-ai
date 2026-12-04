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


class MetaLeakTest(unittest.TestCase):
    """元信息块泄漏（notes/070）。"""

    def test_nsfw_sugar_block_removed(self):
        raw = ("<nsfw_sugar>\n- 展现她善于用迂回方式表达真实想法的特点\n"
               "- 通过环境噪音营造安全感，降低她的警惕性\n</nsfw_sugar>\n\n她抬眼看你。")
        self.assertEqual(s._strip_meta_blocks(raw), "她抬眼看你。")

    def test_unclosed_meta_block_truncated(self):
        raw = "她抬眼看你。\n<nsfw_sugar>\n- 增加更多细节来暗示她的身体反应"
        self.assertEqual(s._strip_meta_blocks(raw), "她抬眼看你。")

    def test_labeled_suggestions_extracted(self):
        raw = ("她抬眼看你。\n建议一：延续当前的暧昧氛围\n"
               "建议二：引入新的话题转移她的注意力\n"
               "建议三：创造一个让她不得不放松警惕的机会")
        body, items = s._extract_labeled_sug(raw)
        self.assertEqual(body, "她抬眼看你。")
        self.assertEqual(items, ["延续当前的暧昧氛围",
                                 "引入新的话题转移她的注意力",
                                 "创造一个让她不得不放松警惕的机会"])

    def test_sup_tagged_suggestions_extracted(self):
        raw = "她抬眼看你。\n<sup>建议一：A|建议二：B|建议三：C</sup>"
        body, items = s._extract_labeled_sug(raw)
        self.assertEqual(body, "她抬眼看你。")
        self.assertEqual(items, ["A", "B", "C"])

    def test_markdown_mid_message_block_removed_keeps_body(self):
        raw = ("她把脚探过来。\n\n**建议一**: 延续氛围\n\n"
               "**建议二**: 推进亲密\n\n**建议三**: 转移话题\n\n她收回脚，轻轻踩住你。")
        body, items = s._extract_labeled_sug(raw)
        self.assertEqual(items, ["延续氛围", "推进亲密", "转移话题"])
        self.assertEqual(body, "她把脚探过来。\n\n她收回脚，轻轻踩住你。")

    def test_native_sug_block_not_treated_as_labeled(self):
        raw = "正文。<sug>甲|乙|丙</sug>"
        body, items = s._extract_labeled_sug(raw)
        self.assertEqual(body, raw)
        self.assertEqual(items, [])

    def test_strip_sug_removes_meta_and_labeled(self):
        raw = ("正文。\n建议一：A\n建议二：B\n建议三：C\n"
               "<nsfw_sugar>\n- x\n</nsfw_sugar>")
        self.assertEqual(s._strip_sug(raw), "正文。")

    def test_snapshot_messages_sanitized(self):
        msgs = [
            {"role": "user", "content": "【长期设定·最高优先级】规则\n\n继续"},
            {"role": "assistant",
             "content": "<nsfw_sugar>\n- x\n</nsfw_sugar>\n正文。\n"
                        "建议一：A\n建议二：B\n建议三：C"},
            {"role": "assistant", "content": "<nsfw_sugar>\n- 只有元信息\n</nsfw_sugar>"},
        ]
        out = s.sanitize_snapshot_messages(msgs)
        self.assertEqual([m["role"] for m in out], ["user", "assistant"])
        self.assertEqual(out[0]["content"], "继续")
        self.assertEqual(out[1]["content"], "正文。")


class StreamFilterTest(unittest.TestCase):
    """流式阶段压住元信息块（notes/070 §流式）。"""

    @staticmethod
    def _run(pieces):
        f = s.MetaStreamFilter()
        return "".join(f.feed(p) for p in pieces) + f.flush()

    def test_block_split_across_pieces_never_emitted(self):
        out = self._run(["她把脚", "探过来", "。\n<nsfw", "_sugar>\n- 展现",
                         "她善于…", "\n</nsfw_sugar>", "\n\n她收回脚。"])
        self.assertNotIn("nsfw", out)
        self.assertTrue(out.startswith("她把脚探过来。"))
        self.assertTrue(out.endswith("她收回脚。"))

    def test_unclosed_block_dropped_at_flush(self):
        out = self._run(["正文<nsfw_sugar>", "- 只有元信息"])
        self.assertEqual(out, "正文")

    def test_plain_less_than_kept(self):
        self.assertEqual(self._run(["1 < 2"]), "1 < 2")

    def test_sug_block_passes_through(self):
        raw = "正文。<sug>a|b|c</sug>"
        self.assertEqual(self._run([raw]), raw)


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
