# -*- coding: utf-8 -*-
"""只跑「记忆 OFF」的 50 轮 soak（notes/065）。

复用 test_memory_multiturn 的场景块与判定，只开一个会话：
- 每块 10 轮（1 布景 + 8 续写 + 1 抽查），默认 50 轮；
- 抽查只查地点/道具（不查称呼）；
- 结束断言 enabled=false、0 锚点、0 摘要；
- 逐轮落 out/soak-<sid>.jsonl。

用法：
    cd /opt/lan && /opt/lan/venv/bin/python -u scripts/test_memory_off_soak.py \
        --token lg-315340 --card 2522404 --model x-apex-flux-0217-16k \
        --turns 50 --max-tokens 300
"""
import argparse
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_memory_multiturn as t  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8787")
    ap.add_argument("--token", required=True)
    ap.add_argument("--card", type=int, default=2522404)
    ap.add_argument("--model", default="x-apex-flux-0217-16k")
    ap.add_argument("--turns", type=int, default=50)
    ap.add_argument("--max-tokens", type=int, default=300)
    ap.add_argument("--retries", type=int, default=1)
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()

    ts = str(int(time.time()))
    sid = "diag-off-%s" % ts
    root = os.environ.get("DZMM_ROOT", "/opt/lan")
    logp = os.path.join(root, "out", "soak-%s.jsonl" % sid)
    os.makedirs(os.path.join(root, "out"), exist_ok=True)
    script = t.build_soak(args.turns, check_name=False)

    try:
        print("[记忆 OFF] session=%s card=%s model=%s turns=%d max_tokens=%d" % (
            sid, args.card, args.model, len(script), args.max_tokens))
        replies, errors, transports, switches, history = t.run_session(
            args.base, args.token, args.card, sid, script,
            args.model, False, args.max_tokens, args.retries, logp)
        mem = t.memory(args.base, args.token, args.card, sid)
        pins = mem.get("pinned") or []
        summary = (mem.get("summary") or "").strip()
        print("memory enabled=%s pins=%d summary=%d字" % (
            mem.get("enabled"), len(pins), len(summary)))
        if mem.get("enabled") is not False:
            errors.append("记忆 OFF 会话的 enabled 不是 false")
        if pins:
            errors.append("记忆 OFF 仍抽取了锚点：%s" % pins[:2])
        if summary:
            errors.append("记忆 OFF 仍生成了摘要：%s" % summary[:80])
        if switches:
            print("账号/会话切换 %d 次：%s" % (len(switches), switches[-5:]))
    finally:
        if not args.keep:
            try:
                t.http_json(args.base, args.token, "/site/memory", {
                    "cardId": args.card, "sessionId": sid, "dropUpstream": True,
                }, method="POST")
            except Exception as e:
                print("cleanup dropUpstream:", e)
            p = os.path.join(root, "out", "memory", str(args.card), sid + ".json")
            try:
                if os.path.exists(p):
                    os.remove(p)
            except Exception as e:
                print("cleanup memory:", e)
            print("cleaned", sid)
        else:
            print("kept (--keep):", sid)

    print("\nSUMMARY: turns=%d errors=%d transport=%d switches=%d" % (
        len(script), len(errors), len(transports), len(switches)))
    if transports:
        print("TRANSPORT:")
        for x in transports[:10]:
            print(" -", x)
    if errors:
        print("\nRESULT: FAIL(%d)" % len(errors))
        for e in errors[:30]:
            print(" -", e)
        return 1
    print("\nRESULT: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
