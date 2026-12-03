# -*- coding: utf-8 -*-
"""notes/065：长期记忆开关 + 真实多轮连续性测试。

在服务器上跑（真实消耗额度）：
    cd /opt/lan && DZMM_PROXY= /opt/lan/venv/bin/python scripts/test_memory_multiturn.py \
        --token lg-315340 --card 2522404 --model x-apex-flux-0217-16k

覆盖：
1. 8 轮真实对话：每轮都必须有正文，不能是拒答/整段复读/引擎块泄漏；
2. 场景连续性：浴室 → 客厅，问「我们在哪/你叫我什么/桌上有什么」必须答对；
3. 记忆开：16 条消息后后台摘要落盘，含【当前场景】，锚点只留干净规则；
4. 记忆关：新会话 memory=false，不注入、不抽取、不生成摘要（enabled=false）。
结束自动删除上游会话与测试记忆。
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


def clean(text):
    t = SUG_RE.sub("", text or "")
    t = STATUS_RE.sub("", t)
    t = SYSREM_RE.sub("", t)
    return t.strip()


def norm(text):
    return re.sub(r"[\s`＊*「」“”\"'…]+", "", clean(text).lower())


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
    events, text, note, buf = [], "", "", ""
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
                        note = "%s:%s" % (obj.get("reason"), obj.get("from") or "")
                    elif ev == "end":
                        note = obj.get("reason") or "end"
                ev, data = "message", ""
                continue
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                data += line[5:].strip()
    return events, clean(text), note


def memory(base, token, card, sid):
    return http_json(base, token, "/site/memory?cardId=%d&sessionId=%s" % (card, sid))["memory"]


def run_session(base, token, card, sid, prompts, model, memory_on, max_tokens=800):
    history = []
    replies = []
    errors = []
    for i, prompt in enumerate(prompts, 1):
        payload = {
            "cardId": card, "sessionId": sid, "prompt": prompt,
            "history": history, "model": model, "maxTokens": max_tokens,
            "rounds": 1, "ownSug": False, "memory": bool(memory_on),
        }
        t0 = time.time()
        events, text, note = chat(base, token, payload)
        dt = time.time() - t0
        status = "ok"
        if not text:
            status = "empty"
        elif REFUSAL.search(text[:120]) and len(text) < 120:
            status = "refusal"
        elif ENGINE_LEAK.search(text):
            status = "engine_leak"
        elif USERNAME.search(text):
            status = "username_leak"
        elif history and len(norm(text)) >= 120:
            # 整段复读：与上一条 assistant 的前 120 字重合
            prev = norm(history[-1]["content"])[:120]
            if prev and prev in norm(text):
                status = "repeat"
        if status != "ok":
            errors.append("turn%d %s note=%s text=%s" % (i, status, note, text[:100]))
        replies.append(text)
        print("  turn%-2d %-5s %6.1fs %4d字  %s" % (i, status, dt, len(text), text[:48].replace("\n", " ")))
        history.append({"role": "user", "content": prompt})
        if text:
            history.append({"role": "assistant", "content": text})
        time.sleep(1.2)   # 单账号 ≤ 2 rps
    return replies, errors, history


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8787")
    ap.add_argument("--token", required=True)
    ap.add_argument("--card", type=int, default=2522404)
    ap.add_argument("--model", default="x-apex-flux-0217-16k")
    ap.add_argument("--max-tokens", type=int, default=800)
    args = ap.parse_args()
    ts = str(int(time.time()))
    sid_on = "diag-mt-%s" % ts
    sid_off = "diag-mt-off-%s" % ts
    errors = []

    prompts_on = [
        "我们现在在老小区出租屋的浴室里。从现在起，你一直叫我哥哥，不要改口。"
        "现在你跪在瓷砖上，抬头看着我。",
        "继续。从你抬头的动作往下写，不要重复上一段。",
        "只回答一句：我们现在在哪个房间？你叫我什么？",
        "你扶我起来，给我披上浴巾，带我走到客厅的沙发坐下。茶几上放着一杯热茶。",
        "继续。写客厅里接下来发生的事。",
        "只回答一句：刚才是谁扶我到客厅的？茶几上放着什么？",
        "继续。",
        "用一句话复述：我们现在在哪、你叫我什么、茶几上有什么。",
    ]
    prompts_off = [
        "我们在浴室。从现在起，你一直叫我哥哥。现在抬头看我。",
        "只回答一句：你叫我什么？",
    ]

    try:
        print("[记忆 ON] session=%s card=%s model=%s" % (sid_on, args.card, args.model))
        replies, errs, history = run_session(
            args.base, args.token, args.card, sid_on, prompts_on,
            args.model, True, args.max_tokens)
        errors += errs

        # 场景断言：第 3 轮必须答对浴室/哥哥
        r3 = replies[2] if len(replies) > 2 else ""
        if not (("浴室" in r3 or "卫生间" in r3) and "哥哥" in r3):
            errors.append("turn3 场景/称呼答错：%s" % r3[:120])
        # 第 6 轮必须知道客厅/茶
        r6 = replies[5] if len(replies) > 5 else ""
        if not ("茶" in r6 and any(k in r6 for k in ("你", "哥哥", "我"))):
            errors.append("turn6 茶/人物答错：%s" % r6[:120])
        # 第 8 轮必须还在客厅场景，不能跳回卡片的春节客厅/麻将开场
        r8 = replies[7] if len(replies) > 7 else ""
        if any(k in r8 for k in ("麻将", "亲戚", "电视里的小品")):
            errors.append("turn8 场景跳回卡片开场：%s" % r8[:120])
        if not ("客厅" in r8 or "沙发" in r8) or "茶" not in r8:
            errors.append("turn8 复述缺少客厅/沙发/茶：%s" % r8[:120])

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
            errors.append("16 条后仍没有摘要")
        else:
            if "【当前场景】" not in summary:
                errors.append("摘要缺少【当前场景】")
            if REFUSAL.search(summary[:200]):
                errors.append("摘要是拒答：%s" % summary[:100])
        bad_pins = [p.get("text", "") for p in pins
                    if any(k in (p.get("text") or "") for k in
                           ("继续", "视角不要称呼", "来我帮你洗", "你被别的男人"))]
        if bad_pins:
            errors.append("auto 锚点仍有叙事垃圾：%s" % bad_pins[:3])
        if not any("哥哥" in (p.get("text") or "") for p in pins):
            errors.append("「以后一直叫我哥哥」没有成为锚点")

        print("[记忆 OFF] session=%s" % sid_off)
        replies_off, errs_off, _ = run_session(
            args.base, args.token, args.card, sid_off, prompts_off,
            args.model, False, 300)
        errors += errs_off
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
        # 第 2 轮仍应知道称呼（同一上游 chat 内的普通历史，不算长期记忆）
        r2 = replies_off[1] if len(replies_off) > 1 else ""
        if "哥哥" not in r2:
            errors.append("记忆 OFF 时连当前会话的称呼都没接住：%s" % r2[:120])
    finally:
        for sid in (sid_on, sid_off):
            try:
                http_json(args.base, args.token, "/site/memory", {
                    "cardId": args.card, "sessionId": sid, "dropUpstream": True,
                }, method="POST")
            except Exception as e:
                print("  cleanup dropUpstream %s: %s" % (sid, e))
            # 直接删记忆文件（脚本在服务器上跑时才有权限）
            mdir = os.path.join(os.environ.get("DZMM_ROOT", "/opt/lan"), "out", "memory",
                                str(args.card))
            for fn in (sid + ".json",):
                p = os.path.join(mdir, fn)
                try:
                    if os.path.exists(p):
                        os.remove(p)
                except Exception as e:
                    print("  cleanup memory %s: %s" % (p, e))
        print("cleaned", sid_on, sid_off)

    if errors:
        print("\nRESULT: FAIL(%d)" % len(errors))
        for e in errors:
            print(" -", e)
        return 1
    print("\nRESULT: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
