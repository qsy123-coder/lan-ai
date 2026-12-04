# -*- coding: utf-8 -*-
"""多轮续写里的用户输入优先（notes/070 §多轮）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server as s  # noqa: E402

MODEL = "x-apex-surge-0505"
HIST = [{"role": "assistant", "content": "卡片开场：她把脚探过来。"}]


def body_text(prompt, user_intent):
    body = s.build_body("chat-1", 2522404, MODEL, 2000, prompt,
                        history=HIST, user_intent=user_intent)
    return body["prompts"][-1]["content"]


class UserIntentTest(unittest.TestCase):
    def test_rule_added_with_excerpt(self):
        c = body_text("今天有点累，陪我待一会儿。", True)
        self.assertIn("【用户输入优先·本轮第一件事】", c)
        self.assertIn("今天有点累，陪我待一会儿。", c)

    def test_rule_absent_on_continuation_round(self):
        c = body_text(s.CONTINUE_PROMPT, False)
        self.assertNotIn("【用户输入优先", c)

    def test_excerpt_squashes_newlines(self):
        self.assertEqual(s._intent_excerpt("  第一行\n第二行  "), "第一行 第二行")

    def test_anchor_keeps_continue_prefix(self):
        pr = s.CONTINUE_PROMPT + (s.INTENT_ANCHOR % s._intent_excerpt("内射苏浅"))
        self.assertTrue(pr.startswith(s.ARCHIVE_CONTINUE_PREFIX))
        self.assertIn("内射苏浅", pr)
        self.assertIn("【续写锚点】", pr)

    def test_fact_answer_rule_still_last_word(self):
        c = body_text("只回答：我们在哪？", True)
        # 事实问答必须压过用户输入优先
        self.assertTrue(c.rindex("【事实问答") > c.rindex("【用户输入优先"))


if __name__ == "__main__":
    unittest.main()
