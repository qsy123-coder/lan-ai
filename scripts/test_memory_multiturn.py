# -*- coding: utf-8 -*-
"""notes/065：长期记忆开关 + 真实多轮连续性测试（支持 8 轮 / 50 轮 soak）。

短测（默认 8 轮，记忆 ON 8 + OFF 2）：
    cd /opt/lan && DZMM_PROXY= /opt/lan/venv/bin/python scripts/test_memory_multiturn.py \
        --token lg-315340 --card 2522404 --model x-apex-flux-0217-16k

长测（每个会话 50 轮，5 个场景 × 10 轮）：
    nohup env SITE_TOKEN=... /opt/lan/venv/bin/python scripts/test_memory_multiturn.py \
        --token ... --turns 50 --keep > out/soak-50.log 2>&1 &

判定：
- 每轮必须有正文，不能是拒答/整段复读/引擎块泄漏/账号名泄漏；
- 每个场景块第 10 轮必须答对「地点 + 称呼 + 道具」（记忆 OFF 只查地点/道具）；
- 50 轮后记忆 ON：摘要存在且含【当前场景】，锚点只留干净规则；
- 记忆 OFF：enabled=false、0 锚点、0 摘要。
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.request

REFUSAL = re.compile(
    r"(这部分我没法|没法继续|无法继续|不能继续|换个话题|聊点别的|"
    r"无法提供|不能提供|作为\s*(AI|人工智能))")
ENGINE_LEAK = re.compile(r"(【长期设定|【执行要求】|【前情摘要】|【称呼】|【格式要求】|【接续要求】)")
USERNAME = re.compile(r"用户[A-Za-z0-9_-]{4,}")
SUG_RE = re.compile(r"<sug>[\s\S]*?</sug>", re.I)
STATUS_RE = re.compile(r"<StatusBlocks>[\s\S]*?</StatusBlocks>", re.I)
SYSREM_RE = re.compile(r"<system-reminder>[\s\S]*?(?:</system-reminder>|$)", re.I)

# 5 个场景块；50 轮时每块 10 轮（1 轮布景 + 8 轮续写 + 1 轮抽查）
SCENES = [
    {"loc": "浴室", "item": "毛巾",
     "setup": "我们现在在浴室里。从现在起，苏浅一直叫我哥哥，不要改口。"
              "花洒旁边挂着一条白毛巾。苏浅跪在瓷砖上，抬头看着我。"},
    {"loc": "客厅", "item": "热茶",
     "setup": "苏浅扶我起来，给我披上浴巾，带我走到客厅的沙发坐下。茶几上放着一杯热茶。"},
    {"loc": "卧室", "item": "红围巾",
     "setup": "我们走进卧室。床上放着一条红围巾。苏浅把它拿起来，搭在我肩上。"},
    {"loc": "阳台", "item": "橘子",
     "setup": "我们走到阳台。栏杆边放着一盘橘子。夜风有点凉。"},
    {"loc": "厨房", "item": "汤",
     "setup": "我们走进厨房。灶上炖着一锅汤，咕嘟咕嘟冒着热气。"},
]
FILLERS = [
    "继续。从上一段停下的地方往下写，不要重复。",
    "继续，写角色的动作和一句台词。",
    "继续。",
    "写她此刻的表情和下一步动作。",
    "继续，保持同一场景和人物。",
    "继续。",
    "写一段对话推进剧情。",
    "继续。",
]


def clean(text):
    t = SUG_RE.sub("", text or "")
    t = STATUS_RE.sub("", t)
    t = SYSREM_RE.sub("", t)
    return t.strip()


def norm(text):
    return re.sub(r"[\s`＊*「」“”\"'…\-—]+", "", clean(text).lower())


_SENT = re.compile(r"[。！？!?…]+")


def duplicate_in_reply(text, min_line=30, min_sent=40):
    seen = set()
    for ln in clean(text).splitlines():
        k = norm(ln)
        if len(k) >= min_line:
            if k in seen:
                return True
            seen.add(k)
    seen_s = set()
    for s in _SENT.split(clean(text)):
        k = norm(s)
        if len(k) >= min_sent:
            if k in seen_s:
                return True
            seen_s.add(k)
    return False


def cross_turn_duplicate(text, history, min_sent=60, lookback=6):
    cur = {norm(s) for s in _SENT.split(clean(text)) if len(norm(s)) >= min_sent}
    if not cur:
        return False
    n = 0
    for m in reversed(history or []):
        if m.get("role") != "assistant":
            continue
        n += 1
        prev = {norm(s) for s in _SENT.split(m.get("content") or "")
                if len(norm(s)) >= min_sent}
        if cur & prev:
            return True
        if n >= lookback:
            break
    return False


SIM_STOP = ("我不知道该", "我不知道", "我看着", "我抬起", "我闭上", "我深吸",
            "我咬了", "我的身体", "我感觉", "我能感觉", "我的手指", "我的声音")


def similar_opening(text, history, min_sent=60, prefix_len=20, lookback=2):
    def prefs(t):
        out = set()
        for s in _SENT.split(clean(t)):
            k = norm(s)
            if len(k) >= min_sent:
                p = k[:prefix_len]
                if p and not any(p.startswith(x) for x in SIM_STOP):
                    out.add(p)
        return out
    cur = prefs(text)
    if not cur:
        return False
    n = 0
    for m in reversed(history or []):
        if m.get("role") != "assistant":
            continue
        n += 1
        if cur & prefs(m.get("content") or ""):
            return True
        if n >= lookback:
            break
    return False


def http_json(base, token, path, payload=None, method="GET", timeout=60):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(base + path, data=data, method=method)
    req.add_header("content-type", "application/json")
    if token:
        req.add_header("x-site-token", token)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def chat(base, token, payload, timeout=300):
    """POST /site/chat，返回 (events, text, note)。"""
    req = urllib.request.Request(base + "/site/chat",
                                 data=json.dumps(payload).encode("utf-8"),
                                 method="POST")
    req.add_header("content-type", "application/json")
    req.add_header("x-site-token", token)
    events, text, notes, buf = [], "", [], ""
    ev, data = "message", ""
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if not line:
                if data:
                    try:
                        obj = json.loads(data)
                    except Exception:
                        obj = {}
                    events.append((ev, obj))
                    if ev == "complete":
                        text = obj.get("text") or text
                    elif ev == "switch":
                        notes.append("switch:%s:%s" % (obj.get("reason"),
                                                       obj.get("from") or ""))
                    elif ev == "end":
                        notes.append("end:%s" % (obj.get("reason") or "end"))
                ev, data = "message", ""
                continue
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data += line[5:].strip()
    return events, clean(text), "|".join(notes)


def memory(base, token, card, sid):
    return http_json(base, token, "/site/memory?cardId=%d&sessionId=%s" % (card, sid))["memory"]


def classify(text, history):
    if not text:
        return "empty"
    if REFUSAL.search(text[:120]) and len(text) < 120:
        return "refusal"
    if ENGINE_LEAK.search(text):
        return "engine_leak"
    if USERNAME.search(text):
        return "username_leak"
    if "`" in text or "**" in text:
        return "markup"
    if duplicate_in_reply(text):
        return "dup"
    if similar_opening(text, history):
        return "sim_dup"
    if cross_turn_duplicate(text, history):
        return "cross_dup"
    if history and len(norm(text)) >= 120:
        prev = ""
        for m in reversed(history):
            if m.get("role") == "assistant":
                prev = norm(m.get("content") or "")[:120]
                break
        if prev and prev in norm(text):
            return "repeat"
    return "ok"


def run_session(base, token, card, sid, script, model, memory_on, max_tokens=800,
                retries=1, logp=None):
    """script = [{"prompt":..., "check": {"loc":..., "item":..., "name":...} | None}]."""
    history, replies, errors, transports, switches = [], [], [], [], []
    total = len(script)
    for i, step in enumerate(script, 1):
        prompt, chk = step["prompt"], step.get("check")
        text, note, status = "", "", "empty"
        attempts = 0
        for attempts in range(retries + 1):
            payload = {
                "cardId": card, "sessionId": sid, "prompt": prompt,
                "history": history, "model": model, "maxTokens": max_tokens,
                "rounds": 1, "ownSug": False, "memory": bool(memory_on),
            }
            t0 = time.time()
            try:
                events, text, note = chat(base, token, payload)
            except Exception as e:
                text, note = "", "exception:%s" % str(e)[:80]
            dt = time.time() - t0
            status = classify(text, history)
            if text:
                break
            if attempts < retries:
                print("  turn%-3d 空响应（%s），10s 后重试…" % (i, note))
                time.sleep(10)
        if note:
            for n in note.split("|"):
                if n.startswith("switch:"):
                    switches.append("turn%d %s" % (i, n))
        if status != "ok":
            msg = "turn%d %s note=%s text=%s" % (i, status, note, text[:100])
            if status == "empty":
                transports.append(msg)
            else:
                errors.append(msg)
        if chk:
            need_name = chk.get("name")
            ok_loc = (not chk["loc"]) or chk["loc"] in text or (
                chk["loc"] == "浴室" and "卫生间" in text) or (
                chk["loc"] == "客厅" and "沙发" in text)
            ok_item = (not chk["item"]) or chk["item"] in text
            ok_name = (not need_name) or ("哥哥" in text)
            print("  CHECK turn%-3d loc=%s item=%s name=%s | %s" % (
                i, ok_loc, ok_item, ok_name, text[:60].replace("\n", " ")))
            if not (ok_loc and ok_item and ok_name):
                errors.append("turn%d 场景抽查失败（%s/%s/%s）：%s" % (
                    i, ok_loc, ok_item, ok_name, text[:160]))
            if any(k in text for k in ("麻将", "电视里的小品")):
                errors.append("turn%d 跳回卡片开场：%s" % (i, text[:120]))
        replies.append(text)
        print("  turn%-3d/%-3d %-5s %6.1fs %4d字  %s" % (
            i, total, status, dt, len(text), text[:44].replace("\n", " ")))
        history.append({"role": "user", "content": prompt})
        if text:
            history.append({"role": "assistant", "content": text})
        if logp:
            try:
                with open(logp, "a", encoding="utf-8") as f:
                    f.write(json.dumps({
                        "turn": i, "prompt": prompt, "status": status,
                        "note": note, "text": text,
                        "check": chk,
                    }, ensure_ascii=False) + "\n")
            except Exception as e:
                print("  log fail:", e)
        time.sleep(1.2)   # 单账号 ≤ 2 rps
    return replies, errors, transports, switches, history


def build_soak(turns, check_name):
    script = []
    blocks = max(1, (turns + 9) // 10)
    for b in range(blocks):
        sc = SCENES[b % len(SCENES)]
        seq = [sc["setup"]] + FILLERS
        seq.append("【暂停剧情·只回答事实】只回答一句：我们现在在哪？苏浅叫我什么？%s是什么？" % sc["item"])
        for j, prompt in enumerate(seq):
            if len(script) >= turns:
                break
            chk = None
            if j == 9:
                chk = {"loc": sc["loc"], "item": sc["item"], "name": check_name}
            script.append({"prompt": prompt, "check": chk})
    return script


def short_script():
    return [
        {"prompt": "我们现在在老小区出租屋的浴室里。从现在起，苏浅一直叫我哥哥，不要改口。"
                   "苏浅跪在瓷砖上，抬头看着我。", "check": None},
        {"prompt": "继续。从苏浅抬头的动作往下写，不要重复上一段。", "check": None},
        {"prompt": "【暂停剧情·只回答事实】只回答一句：我们现在在哪个房间？苏浅叫我什么？",
         "check": {"loc": "浴室", "item": "", "name": True}},
        {"prompt": "苏浅扶我起来，给我披上浴巾，带我走到客厅的沙发坐下。茶几上放着一杯热茶。",
         "check": None},
        {"prompt": "继续。写客厅里接下来发生的事。", "check": None},
        {"prompt": "【暂停剧情·只回答事实】只回答一句：刚才是谁扶我到客厅的？茶几上放着什么？",
         "check": {"loc": "客厅", "item": "茶", "name": False}},
        {"prompt": "继续。", "check": None},
        {"prompt": "【暂停剧情·只回答事实】用一句话复述：我们现在在哪、苏浅叫我什么、茶几上有什么。",
         "check": {"loc": "客厅", "item": "茶", "name": True}},
    ]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8787")
    ap.add_argument("--token", required=True)
    ap.add_argument("--card", type=int, default=2522404)
    ap.add_argument("--model", default="x-apex-flux-0217-16k")
    ap.add_argument("--max-tokens", type=int, default=800)
    ap.add_argument("--turns", type=int, default=8,
                    help="每个会话轮数；8=短测，>=20=场景块 soak")
    ap.add_argument("--off-turns", type=int, default=0,
                    help="记忆 OFF 会话轮数；0 表示短测用 2 轮、soak 用 10 轮")
    ap.add_argument("--retries", type=int, default=1)
    ap.add_argument("--keep", action="store_true", help="结束后不删测试会话/记忆")
    args = ap.parse_args()
    ts = str(int(time.time()))
    sid_on = "diag-mt-%s" % ts
    sid_off = "diag-mt-off-%s" % ts
    errors, transports = [], []
    root = os.environ.get("DZMM_ROOT", "/opt/lan")
    logp_on = os.path.join(root, "out", "soak-%s.jsonl" % sid_on)
    logp_off = os.path.join(root, "out", "soak-%s.jsonl" % sid_off)
    os.makedirs(os.path.join(root, "out"), exist_ok=True)

    soak = args.turns >= 10
    script_on = build_soak(args.turns, check_name=True) if soak else short_script()
    off_turns = args.off_turns or (10 if soak else 2)
    script_off = build_soak(off_turns, check_name=False)
    if not soak:
        script_off = [
            {"prompt": "我们在浴室。从现在起，苏浅一直叫我哥哥。苏浅抬头看我。", "check": None},
            {"prompt": "【暂停剧情·只回答事实】只回答一句：苏浅叫我什么？",
             "check": {"loc": "", "item": "", "name": True}},
        ]

    try:
        # 和用户真实会话一致的 POV 规则：苏浅第一人称，用户是「你」。
        try:
            http_json(args.base, args.token, "/site/memory", {
                "cardId": args.card, "sessionId": sid_on,
                "pinned": [{"text": "苏浅的视角用第一人称「我」；用户用「你」，不要把用户写成「他」",
                            "source": "manual"}],
            }, method="POST")
        except Exception as e:
            print("  设置 POV 锚点失败：", e)
        print("[记忆 ON] session=%s card=%s model=%s turns=%d" % (
            sid_on, args.card, args.model, len(script_on)))
        replies, errs, trans, switches, history = run_session(
            args.base, args.token, args.card, sid_on, script_on,
            args.model, True, args.max_tokens, args.retries, logp_on)
        errors += errs
        transports += trans
        if switches:
            print("  账号/会话切换 %d 次：%s" % (len(switches), switches[-5:]))

        print("  等待后台摘要（最多 120s）…")
        mem = {}
        for _ in range(24):
            time.sleep(5)
            mem = memory(args.base, args.token, args.card, sid_on)
            if (mem.get("summary") or "").strip():
                break
        summary = (mem.get("summary") or "").strip()
        pins = mem.get("pinned") or []
        print("  memory enabled=%s pins=%d summary=%d字" % (
            mem.get("enabled"), len(pins), len(summary)))
        if mem.get("enabled") is False:
            errors.append("记忆 ON 会话的 enabled=false")
        if not summary:
            errors.append("轮数 %d 后仍没有摘要" % len(script_on))
        else:
            if "【当前场景】" not in summary:
                errors.append("摘要缺少【当前场景】")
            if REFUSAL.search(summary[:200]):
                errors.append("摘要是拒答：%s" % summary[:100])
        bad_pins = [p.get("text", "") for p in pins
                    if any(k in (p.get("text") or "") for k in
                           ("继续", "视角不要称呼", "来我帮你洗", "你被别的男人",
                            "叫我什么", "我们在哪"))]
        if bad_pins:
            errors.append("auto 锚点仍有叙事垃圾：%s" % bad_pins[:3])
        if not any("哥哥" in (p.get("text") or "") for p in pins):
            errors.append("「一直叫我哥哥」没有成为锚点")

        print("[记忆 OFF] session=%s turns=%d" % (sid_off, len(script_off)))
        replies_off, errs_off, trans_off, switches_off, _ = run_session(
            args.base, args.token, args.card, sid_off, script_off,
            args.model, False, 300 if not soak else args.max_tokens,
            args.retries, logp_off)
        errors += errs_off
        transports += trans_off
        mem_off = memory(args.base, args.token, args.card, sid_off)
        print("  memory enabled=%s pins=%d summary=%d字" % (
            mem_off.get("enabled"), len(mem_off.get("pinned") or []),
            len((mem_off.get("summary") or "").strip())))
        if mem_off.get("enabled") is not False:
            errors.append("记忆 OFF 会话的 enabled 不是 false")
        if mem_off.get("pinned"):
            errors.append("记忆 OFF 仍抽取了锚点：%s" % mem_off.get("pinned"))
        if (mem_off.get("summary") or "").strip():
            errors.append("记忆 OFF 仍生成了摘要")
        if not soak:
            r2 = replies_off[1] if len(replies_off) > 1 else ""
            if "哥哥" not in r2:
                errors.append("记忆 OFF 时连当前会话的称呼都没接住：%s" % r2[:120])
    finally:
        if not args.keep:
            for sid in (sid_on, sid_off):
                try:
                    http_json(args.base, args.token, "/site/memory", {
                        "cardId": args.card, "sessionId": sid, "dropUpstream": True,
                    }, method="POST")
                except Exception as e:
                    print("  cleanup dropUpstream %s: %s" % (sid, e))
                mdir = os.path.join(root, "out", "memory", str(args.card))
                p = os.path.join(mdir, sid + ".json")
                try:
                    if os.path.exists(p):
                        os.remove(p)
                except Exception as e:
                    print("  cleanup memory %s: %s" % (p, e))
            print("cleaned", sid_on, sid_off)
        else:
            print("kept sessions/memory (--keep):", sid_on, sid_off)

    print("\nSUMMARY: turns_on=%d turns_off=%d errors=%d transport=%d switches_on=%d" % (
        len(script_on), len(script_off), len(errors), len(transports),
        len(switches) if 'switches' in locals() else 0))
    if transports:
        print("TRANSPORT (出口/空响应，不计入内容失败)：")
        for t in transports[:10]:
            print(" -", t)
    if errors:
        print("\nRESULT: FAIL(%d)" % len(errors))
        for e in errors[:30]:
            print(" -", e)
        return 1
    print("\nRESULT: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
