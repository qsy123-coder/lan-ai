# -*- coding: utf-8 -*-
"""多轮续写：第二轮失败/409 时不能只吐一轮。"""
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server as s  # noqa: E402


class GenerateLongTest(unittest.TestCase):
    def setUp(self):
        self.old_generate = s.generate
        self.old_sleep = s.time.sleep
        s.time.sleep = lambda *a, **k: None

    def tearDown(self):
        s.generate = self.old_generate
        s.time.sleep = self.old_sleep

    def test_second_round_credit_returns_partial(self):
        calls = []

        def fake(*a, **k):
            calls.append(k.get("history"))
            if len(calls) == 1:
                return {"status": "ok", "text": "第一段正文"}
            return {"status": "exhausted", "reason": "credit"}

        s.generate = fake
        out = s.generate_long("c", "chat", 1, "x-apex-pulse-0731-128k", 1000,
                              "开场", lambda *a, **k: None, rounds=2,
                              stop_event=threading.Event())
        self.assertEqual(out["status"], "ok")
        self.assertIn("第一段正文", out["text"])
        self.assertTrue(out["partial"])
        self.assertEqual(out.get("stopped_by"), "exhausted")

    def test_credit_falls_back_to_cheaper_model(self):
        calls = []

        def fake(*a, **k):
            calls.append(a[3])
            if a[3] == "x-apex-pulse-0731-128k":
                return {"status": "exhausted", "reason": "upgrade_needed",
                        "upgradeReason": "credit"}
            return {"status": "ok", "text": "降级补完的正文"}

        s.generate = fake
        out = s.generate_long("c", "chat", 1, "x-apex-pulse-0731-128k", 1000,
                              "开场", lambda *a, **k: None, rounds=1,
                              stop_event=threading.Event())
        self.assertEqual(out["status"], "ok")
        self.assertIn("降级补完", out["text"])
        self.assertEqual(out.get("fallback_model"), s.MULTI_FALLBACK_MODEL)
        self.assertIn(s.MULTI_FALLBACK_MODEL, calls)

    def test_409_retried_and_both_rounds_kept(self):
        calls = []

        def fake(*a, **k):
            calls.append(1)
            if len(calls) == 1:
                return {"status": "ok", "text": "第一段正文"}
            if len(calls) == 2:
                return {"status": "error", "error": "HTTP 409 该对话正在生成中"}
            return {"status": "ok", "text": "第二段正文"}

        s.generate = fake
        out = s.generate_long("c", "chat", 1, "x-apex-pulse-0731-128k", 1000,
                              "开场", lambda *a, **k: None, rounds=2,
                              stop_event=threading.Event())
        self.assertEqual(out["status"], "ok")
        self.assertIn("第一段正文", out["text"])
        self.assertIn("第二段正文", out["text"])
        self.assertFalse(out.get("partial"))
        self.assertEqual(len(calls), 3)


if __name__ == "__main__":
    unittest.main()
