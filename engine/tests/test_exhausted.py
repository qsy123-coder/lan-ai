# -*- coding: utf-8 -*-
"""账号打脏防护：429 / 无 reason 的档位限制不能把整池标成 exhausted。

2026-12-05 线上事故（notes/072）：批量建会话被上游 429 限流，旧逻辑把
「HTTP 429」当账号问题，149 个 80+ 余额的农场号全被打脏，付费档全部报
「所有账号都没能完成这次生成」。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server as s  # noqa: E402


class MarkExhaustedTest(unittest.TestCase):
    def test_credit_is_real_exhaustion(self):
        self.assertTrue(s.should_mark_exhausted(
            {"status": "exhausted", "reason": "upgrade_needed",
             "upgradeReason": "credit"}))

    def test_trial_is_not_exhaustion(self):
        self.assertFalse(s.should_mark_exhausted(
            {"status": "exhausted", "reason": "upgrade_needed",
             "upgradeReason": "trial"}))

    def test_missing_upgrade_reason_is_not_exhaustion(self):
        # 上游只给 classification、不给 upgradeReason 时不能判死账号
        self.assertFalse(s.should_mark_exhausted(
            {"status": "exhausted", "reason": "upgrade_needed"}))

    def test_other_classification_is_not_exhaustion(self):
        self.assertFalse(s.should_mark_exhausted(
            {"status": "exhausted", "reason": "limit_reached",
             "upgradeReason": "credit"}))

    def test_ok_status_never_exhausts(self):
        self.assertFalse(s.should_mark_exhausted({"status": "ok"}))


class ErrorClassifyTest(unittest.TestCase):
    def test_rate_limited(self):
        self.assertTrue(s.is_rate_limited("HTTP 429 {\"error\":\"too many requests\"}"))
        self.assertTrue(s.is_rate_limited("rate limit exceeded"))
        self.assertFalse(s.is_rate_limited("HTTP 403 Forbidden"))

    def test_auth_dead(self):
        self.assertTrue(s.is_auth_dead("HTTP 401"))
        self.assertTrue(s.is_auth_dead("not logged in"))
        self.assertTrue(s.is_auth_dead("UNAUTHORIZED"))
        self.assertFalse(s.is_auth_dead("HTTP 429"))
        self.assertFalse(s.is_auth_dead("HTTP 403"))


class RecoverTest(unittest.TestCase):
    def setUp(self):
        self.old_get_me = s.get_me
        self.old_save = s.save_state
        self.old_sleep = s.time.sleep
        s.save_state = lambda st: None
        s.time.sleep = lambda *a, **k: None

    def tearDown(self):
        s.get_me = self.old_get_me
        s.save_state = self.old_save
        s.time.sleep = self.old_sleep

    def test_recovers_healthy_and_keeps_broke(self):
        st = {"accounts": {
            "a": {"credit": 50.0, "exhausted": True},
            "b": {"credit": 1.0, "exhausted": True},
            "c": {"credit": 80.0, "exhausted": False},
        }}
        pool = {
            "a": {"cookie": "ca"},
            "b": {"cookie": "cb"},
            "c": {"cookie": "cc"},
        }
        seen = []

        def fake_me(cookie):
            seen.append(cookie)
            if cookie == "ca":
                return True, 50.0, "u", ""
            if cookie == "cb":
                return True, 1.0, "u", ""
            return True, 80.0, "u", ""

        s.get_me = fake_me
        fixed = s.recover_exhausted_accounts(pool, st)
        self.assertEqual([n for _c, n in fixed], ["a"])
        self.assertFalse(st["accounts"]["a"]["exhausted"])
        self.assertTrue(st["accounts"]["b"]["exhausted"])
        self.assertEqual(st["accounts"]["a"]["credit"], 50.0)
        # 健康的号不抽查
        self.assertNotIn("cc", seen)

    def test_limit_bounds_probes(self):
        st = {"accounts": {}}
        pool = {}
        for i in range(30):
            name = "x%02d" % i
            st["accounts"][name] = {"credit": 10.0, "exhausted": True}
            pool[name] = {"cookie": name}
        calls = []

        def fake_me(cookie):
            calls.append(cookie)
            return True, 10.0, "u", ""

        s.get_me = fake_me
        s.recover_exhausted_accounts(pool, st, limit=5)
        self.assertEqual(len(calls), 5)


if __name__ == "__main__":
    unittest.main()
