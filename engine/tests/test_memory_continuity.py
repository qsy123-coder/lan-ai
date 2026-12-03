# -*- coding: utf-8 -*-
"""notes/065：记忆开关 + 引擎块回灌清洗 + 拒答/复读识别。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import memory as m  # noqa: E402


PREFIX = (
    "【长期设定·最高优先级·必须遵守·优先于卡片原有性格与当前剧情】\n"
    "1) 以后私下叫我主人\n"
    "【执行要求】用户触发设定条件时，本轮台词或动作里直接体现。\n\n"
    "【前情摘要】\n苏浅在浴室里被哥哥清洗身体。\n【当前场景】浴室，苏浅跪在瓷砖上。\n\n"
)
SUFFIX = (
    "\n\n【称呼】对方在账号资料里的显示名（形如「用户xxxxx」）只是自动生成的账号名。"
    "\n\n【格式要求】正文结束后另起一行输出 <sug>建议一|建议二|建议三</sug>。"
)


class StripEngineBlockTest(unittest.TestCase):
    def test_prefix_suffix_removed(self):
        content = PREFIX + "继续。从上一段往下写。" + SUFFIX
        self.assertEqual(m.strip_engine_prefix(content), "继续。从上一段往下写。")

    def test_plain_prompt_untouched(self):
        self.assertEqual(m.strip_engine_prefix("继续。"), "继续。")
        self.assertEqual(m.strip_engine_prefix("我们去客厅吧。"), "我们去客厅吧。")

    def test_history_drops_stub_assistant(self):
        hist = [
            {"role": "user", "content": PREFIX + "继续。" + SUFFIX},
            {"role": "assistant", "content": "这部分我没法继续讲下去哦，我们换个话题接着聊吧～"},
            {"role": "assistant", "content": "*苏浅抬起头看你，眼眶红了。*"},
        ]
        out = m.strip_engine_blocks(hist)
        self.assertEqual([x["role"] for x in out], ["user", "assistant"])
        self.assertEqual(out[0]["content"], "继续。")
        self.assertIn("眼眶红了", out[1]["content"])


class PinQualityTest(unittest.TestCase):
    def test_narrative_pins_rejected(self):
        for line in [
            "（主角的视角永远称呼为我）来我帮你洗干净",
            "（苏浅的视角不要称呼为我）继续",
            "（苏浅的视角不要称呼为“我”）你被别的男人操的时候就是这样说的吧",
            "「以后叫我主人」她笑着说。",
        ]:
            self.assertEqual(
                m.extract_pins([{"role": "user", "content": line}]), [],
                "误抽成锚点：%s" % line)

    def test_question_like_weak_marker_rejected(self):
        for line in ["用一句话复述：我们现在在哪、你叫我什么、茶几上有什么。",
                     "只回答一句：你现在叫我什么"]:
            self.assertEqual(
                m.extract_pins([{"role": "user", "content": line}]), [],
                "追问被抽成锚点：%s" % line)

    def test_clean_directive_accepted(self):
        pins = m.extract_pins(
            [{"role": "user", "content": "记住，以后在客厅必须叫我主人。"}])
        self.assertEqual(len(pins), 1)
        self.assertIn("必须叫我主人", pins[0]["text"])

    def test_clean_pins_drops_old_auto_garbage(self):
        pins = [
            {"text": "（苏浅的视角不要称呼为我）继续", "source": "auto"},
            {"text": "（主角的视角永远称呼为我）来我帮你洗干净", "source": "auto"},
            {"text": "以后叫我主人", "source": "auto"},
            {"text": "手动规则可以随便写长一点", "source": "manual"},
        ]
        out = m.clean_pins(pins)
        texts = [p["text"] for p in out]
        self.assertIn("以后叫我主人", texts)
        self.assertIn("手动规则可以随便写长一点", texts)
        self.assertNotIn("（苏浅的视角不要称呼为我）继续", texts)


class StubAndRepeatTest(unittest.TestCase):
    def test_canned_refusal_is_stub(self):
        self.assertTrue(m.is_stub_reply(
            "这部分我没法继续讲下去哦，我们换个话题接着聊吧～"))
        self.assertTrue(m.is_stub_reply(""))
        self.assertTrue(m.is_stub_reply("抱歉，我无法提供这类内容。"))

    def test_in_character_apology_is_not_stub(self):
        self.assertFalse(m.is_stub_reply("对不起，我错了。"))
        self.assertFalse(m.is_stub_reply(
            "*她低下头，声音很轻。*\n「对不起……我不是故意要骗你的。」"))

    def test_verbatim_repeat_detected(self):
        prev = "*" + "苏浅跪在瓷砖上，水声哗哗。" * 20 + "*"
        hist = [{"role": "assistant", "content": prev}]
        self.assertTrue(m.is_verbatim_repeat(prev + "然后她抬起头。", hist))
        self.assertFalse(m.is_verbatim_repeat("她抬起头，看向门口。", hist))

    def test_ensure_scene_skips_stub(self):
        msgs = [
            {"role": "assistant", "content": "*苏浅在浴室里跪着，水声不停。*"},
            {"role": "assistant", "content": "这部分我没法继续讲下去哦。"},
        ]
        out = m.ensure_scene("前情摘要", msgs, force=True)
        self.assertIn("浴室", out)
        self.assertNotIn("没法继续", out)


class SceneAndDuplicateTest(unittest.TestCase):
    def test_scene_line_picks_last_setup(self):
        hist = [
            {"role": "user", "content": "我们现在在浴室里。苏浅跪在瓷砖上。"},
            {"role": "assistant", "content": "*水声哗哗。*"},
            {"role": "user", "content": "苏浅带我走到客厅的沙发坐下，茶几上放着热茶。"},
        ]
        self.assertIn("客厅", m.scene_line(hist, "继续。"))
        # 抽查问句不能当新场景
        self.assertIn("客厅", m.scene_line(hist, "只回答一句：我们现在在哪？"))

    def test_scene_anchor_has_guard(self):
        txt = m.scene_anchor_text([], "我们现在在卧室，床上放着红围巾。")
        self.assertIn("【当前场景·必须保持】", txt)
        self.assertIn("不得自行切换", txt)

    def test_duplicate_in_reply(self):
        line = "苏浅抬起头看着你，紫色的瞳孔里映着浴室的灯光，水珠从发梢滴落。"
        self.assertTrue(m.duplicate_in_reply(line + "\n\n" + line))
        self.assertFalse(m.duplicate_in_reply(line + "\n\n她轻轻笑了一下。"))

    def test_repeat_penalty_lists_previous_sentences(self):
        hist = [{"role": "assistant",
                 "content": "透肉的黑色丝袜在腿心处被爱液浸染成深褐色，紧紧黏贴在皮肤上。"
                            "我的紫色瞳孔直勾勾地盯着你的眼睛。"}]
        txt = m.repeat_penalty_text(hist)
        self.assertIn("去重·不要复用", txt)
        self.assertIn("透肉的黑色丝袜", txt)

    def test_cross_turn_duplicate(self):
        sent = ("苏浅的阴道内壁正在经历最后的疯狂蠕动，层层叠叠的敏感媚肉不受控制地剧烈收缩翕张，"
                "带来一阵阵从子宫深处传来的、空虚至极的瘙痒和渴望，她整个人都在发抖。")
        hist = [{"role": "assistant", "content": "*" + sent + "*"}]
        self.assertTrue(m.cross_turn_duplicate("新的段落。" + sent, hist))
        self.assertFalse(m.cross_turn_duplicate("她抬起头看向门口。", hist))


class EnabledFlagTest(unittest.TestCase):
    def test_enabled_roundtrip(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            mem = m.default_memory(1)
            mem["enabled"] = False
            m.save_memory(d, mem)
            got = m.load_memory(d, 1)
            self.assertFalse(got["enabled"])
            mem2 = m.default_memory(1)
            self.assertTrue(mem2["enabled"])


if __name__ == "__main__":
    unittest.main()
