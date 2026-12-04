# -*- coding: utf-8 -*-
"""分析 soak JSONL：单条回复内重复、跨轮重复、剧情割裂/场景跳变。

用法：
    python scripts/analyze_soak.py --file out/soak-diag-mt-xxxx.jsonl
    python scripts/analyze_soak.py --file ... --json-out out/report.json

判定口径：
- 单条回复内重复：段落（>=30 字）或句子（>=25 字）在同一轮出现两次；
- 跨轮重复：同一长句（>=30 字）出现在两条不同 assistant 回复里；
- 场景跳变：当前块场景是 A，回复只出现 B 场景词（A 完全不出现）；
- 回到卡片开场：出现「麻将/电视里的小品」；
- 衔接度：与上一轮回复没有共享任何实体词（软指标，单独列出）。
"""
import argparse
import json
import re
import sys

SCENES = {
    "浴室": ("浴室", "卫生间", "瓷砖", "花洒"),
    "客厅": ("客厅", "沙发", "茶几"),
    "卧室": ("卧室", "床"),
    "阳台": ("阳台", "栏杆"),
    "厨房": ("厨房", "灶"),
}
ITEMS = ("毛巾", "热茶", "茶", "红围巾", "围巾", "橘子", "汤")
ENTITIES = ("苏浅", "浅浅", "哥哥", "王先生", "阿伦", "你", "我", "她",
            "浴室", "客厅", "卧室", "阳台", "厨房") + ITEMS
CARD_RESET = ("麻将", "电视里的小品")
SENT_SPLIT = re.compile(r"[。！？!?…]+")
PARA_SPLIT = re.compile(r"\n{2,}")
SIM_STOP = ("我不知道该", "我不知道", "我看着", "我抬起", "我闭上", "我深吸",
            "我咬了", "我的身体", "我感觉", "我能感觉", "我的手指", "我的声音")


def clean(t):
    t = re.sub(r"<sug>[\s\S]*?</sug>", "", t or "", flags=re.I)
    t = re.sub(r"<StatusBlocks>[\s\S]*?</StatusBlocks>", "", t, flags=re.I)
    return t.strip()


def norm(t):
    return re.sub(r"[\s`＊*「」“”\"'…\-—]+", "", t or "")


def scenes_in(text):
    return [s for s, kws in SCENES.items() if any(k in text for k in kws)]


def dup_inside(text, min_para=30, min_sent=25):
    """返回 (重复段落, 重复句子)。

    段落的判定单位是「非空行」：模型输出通常一段一行，空行分隔。
    不能同时按空行块和单行统计，否则每一段都会被自己判重。
    """
    t = clean(text)
    lines = [ln.strip() for ln in t.splitlines() if norm(ln)]
    seen, dparas = {}, []
    for ln in lines:
        k = norm(ln)
        if len(k) < min_para:
            continue
        if k in seen:
            dparas.append(ln[:80])
        else:
            seen[k] = 1
    seen_s, dsents = {}, []
    for s in SENT_SPLIT.split(t):
        k = norm(s)
        if len(k) < min_sent:
            continue
        if k in seen_s:
            dsents.append(s.strip()[:80])
        else:
            seen_s[k] = 1
    return dparas, dsents


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--min-para", type=int, default=30)
    ap.add_argument("--min-sent", type=int, default=25)
    ap.add_argument("--json-out", default="")
    args = ap.parse_args()

    rows = []
    with open(args.file, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    rows.sort(key=lambda r: r.get("turn", 0))

    intra, cross_map, scene_jumps, resets, no_link, markup = [], {}, [], [], [], []
    prefix_map = {}
    expected = None
    prev_entities = set()
    for r in rows:
        turn, prompt, text = r.get("turn"), r.get("prompt") or "", clean(r.get("text"))
        # 场景切换只认布景轮：prompt 里出现地点词且是块首
        if any(k in prompt for k in ("我们现在在", "走到", "走进")):
            sc = scenes_in(prompt)
            if sc:
                expected = sc[-1]
        if "`" in text or "**" in text:
            markup.append({"turn": turn, "text": text[:100]})
        dparas, dsents = dup_inside(text, args.min_para, args.min_sent)
        if dparas or dsents:
            intra.append({"turn": turn, "paras": dparas[:3], "sents": dsents[:3]})
        for s in SENT_SPLIT.split(text):
            k = norm(s)
            if len(k) >= args.min_sent:
                cross_map.setdefault(k, []).append((turn, s.strip()[:100]))
            if len(k) >= 60:
                p = k[:20]
                if p and not any(p.startswith(x) for x in SIM_STOP):
                    prefix_map.setdefault(p, []).append((turn, s.strip()[:100]))
        found = scenes_in(text)
        if expected and found and expected not in found:
            scene_jumps.append({"turn": turn, "expected": expected, "found": found,
                                "text": text[:120]})
        if any(k in text for k in CARD_RESET):
            resets.append({"turn": turn, "text": text[:120]})
        ents = {e for e in ENTITIES if e in text}
        if prev_entities and turn > 1 and not (ents & prev_entities):
            no_link.append({"turn": turn, "entities": sorted(ents)[:8],
                            "prev": sorted(prev_entities)[:8]})
        prev_entities = ents

    cross = [{"sentence": v[0][1], "turns": [t for t, _ in v]}
             for k, v in cross_map.items() if len(v) > 1]
    # 同一句在同一轮出现两次也算跨轮表里的 1 次，这里只保留 >=2 个不同 turn
    cross = [c for c in cross if len(set(c["turns"])) > 1]
    sim = [{"prefix": k, "sample": v[0][1], "turns": sorted({t for t, _ in v})}
           for k, v in prefix_map.items() if len({t for t, _ in v}) > 1]

    print("file:", args.file)
    print("turns:", len(rows))
    print("markdown 残留（` / **）:", len(markup))
    for x in markup[:10]:
        print("  turn%-3s %s" % (x["turn"], x["text"]))
    print("单条回复内重复:", len(intra))
    for x in intra[:20]:
        print("  turn%-3s paras=%s sents=%s" % (x["turn"], x["paras"], x["sents"]))
    print("跨轮长句重复:", len(cross))
    for x in cross[:20]:
        print("  turns=%s %s" % (x["turns"], x["sentence"]))
    print("跨轮近似开头:", len(sim))
    for x in sim[:20]:
        print("  turns=%s prefix=%s | %s" % (x["turns"], x["prefix"], x["sample"]))
    print("场景跳变:", len(scene_jumps))
    for x in scene_jumps[:20]:
        print("  turn%-3s expected=%s found=%s | %s" % (
            x["turn"], x["expected"], x["found"], x["text"]))
    print("回到卡片开场:", len(resets))
    for x in resets[:10]:
        print("  turn%-3s %s" % (x["turn"], x["text"]))
    print("无实体衔接（软指标）:", len(no_link))
    for x in no_link[:10]:
        print("  turn%-3s now=%s prev=%s" % (x["turn"], x["entities"], x["prev"]))

    report = {"file": args.file, "turns": len(rows), "markup": markup,
              "intra": intra, "cross": cross, "similar_openings": sim,
              "scene_jumps": scene_jumps,
              "card_resets": resets, "no_link": no_link}
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
        print("report:", args.json_out)
    bad = len(markup) + len(intra) + len(cross) + len(sim) + len(scene_jumps) + len(resets)
    print("\nANALYZE:", "PASS" if bad == 0 else "FAIL(%d)" % bad)
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
