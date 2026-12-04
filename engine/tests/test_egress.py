# -*- coding: utf-8 -*-
"""出口健康检查：rotate_egress 不能切到 SSL 死节点。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server as s  # noqa: E402


class _Resp:
    def __init__(self, obj):
        self._obj = obj
        self.status_code = 200

    def json(self):
        return self._obj


class EgressRotateTest(unittest.TestCase):
    def setUp(self):
        self.old_api = s.MIHOMO_API
        self.old_pref = s.EGRESS_PREFERRED
        self.old_bad = s.EGRESS_BAD
        self.old_override = s.PROXY_OVERRIDE[0]
        self.old_get = s.creq.get
        self.old_put = s.creq.put
        self.old_health = s._egress_health
        s.MIHOMO_API = "http://127.0.0.1:9090"
        s.EGRESS_PREFERRED = []
        s.EGRESS_BAD = {}
        s.PROXY_OVERRIDE[0] = None
        self.puts = []

    def tearDown(self):
        s.MIHOMO_API = self.old_api
        s.EGRESS_PREFERRED = self.old_pref
        s.EGRESS_BAD = self.old_bad
        s.PROXY_OVERRIDE[0] = self.old_override
        s.creq.get = self.old_get
        s.creq.put = self.old_put
        s._egress_health = self.old_health

    def _mihomo(self, alln, now="A"):
        s.creq.get = lambda url, **kw: _Resp({"now": now, "all": alln})
        s.creq.put = lambda url, **kw: self.puts.append(kw["json"]["name"])

    def test_skips_dead_node(self):
        self._mihomo(["A", "B", "C", "DIRECT"], now="A")
        health = [False, True]
        s._egress_health = lambda: health.pop(0)
        self.assertEqual(s.rotate_egress(), "C")
        self.assertEqual(self.puts[:2], ["B", "C"])

    def test_direct_fallback_when_all_dead(self):
        self._mihomo(["A", "B", "DIRECT"], now="A")
        health = [False, True]
        s._egress_health = lambda: health.pop(0)
        self.assertEqual(s.rotate_egress(), "DIRECT")
        self.assertIn("DIRECT", self.puts)

    def test_api_down_direct_health(self):
        def boom(url, **kw):
            raise RuntimeError("mihomo down")
        s.creq.get = boom
        s.creq.put = lambda url, **kw: None
        s._egress_health = lambda: True
        self.assertEqual(s.rotate_egress(), "DIRECT")
        self.assertEqual(s.PROXY_OVERRIDE[0], "")


if __name__ == "__main__":
    unittest.main()
