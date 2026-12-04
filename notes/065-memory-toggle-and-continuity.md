# 065 · 长期记忆开关 + 上下文遗忘/格式异常修复

日期：2026-12-03
分支：`fix/memory-toggle-continuity`
触发：用户反馈手机端最近一次卡片对话（card 2522404「不穿内裤对你张开大腿的黑丝表妹苏浅」）
上下文遗忘、正文格式异常（复读、突然重新开始、整句拒答），并要求给长期记忆加开关，
用真实额度跑多轮验证。

## 1. 现场证据（服务器 `/opt/lan`）

最近会话（`out/sessions.json`）：

| 卡 | session | 账号 | 最后活动 |
|---|---|---|---|
| 2522404 苏浅 | `66a8684d-2267-4014-a8e8-1c40e2bf5d0c` | d136 | 1796232539 |
| 2522404 苏浅 | `5720456c-dd76-49b8-9e16-6f892eb06026` | d137 | 1796232782 |
| 1418558 | `c051f7f7-…` | d141 | 1796239228（最近） |

拉取 `chat.getMessages`（25 条）后看到三类问题：

1. **引擎块回灌**：每条 user 消息都是
   `【长期设定…】1) … 2) … 【执行要求】… 【前情摘要】…` + 用户正文 + `【称呼】` + `【格式要求】`。
   记忆块被上游当成用户发言存进存档，下一轮又整段发回去；25 条里 12 条 user 消息各带
   500~3100 字引擎块，模型每轮看到十几份重复的最高优先级设定。
2. **叙事台词被抽成锚点**（`out/memory/2522404/66a…json`）：

   ```
   （主角的视角永远称呼为我）来我帮你洗干净
   （苏浅的视角不要称呼为我）继续
   （苏浅的视角不要称呼为“我”）你被别的男人操的时候就是这样说的吧
   ```

   这些是剧情台词，被 `永远/称呼` 命中后当成永久设定，每轮注入，和手写的
   「全程只用角色第一人称」互相冲突 → 视角漂移、格式错乱。
3. **拒答/复读当正文**：assistant [8]/[12]/[16]/[18]/[20]/[22] 全是同一句
   「这部分我没法继续讲下去哦，我们换个话题接着聊吧～」；[10] 把 [6] 的 863 字
   原文整段复读后再续写。引擎把 200 + 这句当成功，存进上游存档并回灌，
   下一轮「继续」继续拒答。

`last_content.txt` 也证实：记忆为空时 user content 仍带 `【称呼】/【格式要求】`
后缀；有记忆时整段前缀被拼进当前消息。

## 2. 根因

- `build_body()` 把记忆前缀拼进 `content` 是「上游只认 content」的必要设计，
  但 `/site/history` 回读时原样返回，客户端恢复后再次作为 history 发回，形成回灌。
  notes/055 只过滤了「引擎块被抽成锚点」，没有清洗回灌路径。
- `extract_pins()` 对 `（…）台词` 只按关键词判断，没有区分「括号里的指令」和
  「括号后的叙事」。
- `run_site_chat()` 只判空正文（free 模型），不识别拒答/整段复读；
  `ensure_scene()` 取最后一条 assistant，会把拒答当成当前场景写进摘要。

### 2.1 真实测试暴露的付费/免费串线（已修）

第一次线上跑多轮时，付费模型 `x-apex-flux-0217-16k` 的请求打出了
「零扣费失效：d140 credit 4.9 → 2.85」。定位到 `run_site_chat()` 里：

```python
used = accounts_used_by_card(card_id)
free = [c for c in cands if c[1] not in used]   # ← 覆盖了上面的 free 布尔值
```

新会话（有 sessionId、尚未绑定账号）会走这个分支，`free` 从布尔变成非空 list，
后续所有 `if free:` 都成立：付费请求被当成免费模型处理——不扣站内积分、
写 `free_watch` 基线、误报零扣费失效、还走 `_strip_sug()` 把建议块剥掉。
重命名为 `unused` 后恢复正确分支。

## 3. 改动

`engine/memory.py`
- `strip_engine_prefix()` / `strip_engine_blocks()`：按 `【称呼】/【格式要求】`
  后缀与 `【接续要求】/【前情摘要】/【执行要求】` 前缀切掉引擎块，只留用户正文；
  assistant 的拒答空壳一并剔除。
- `is_stub_reply()`：识别「这部分我没法继续 / 换个话题 / 作为 AI / 无法提供」，
  不再把拒答当正文；角色台词里的「对不起」不误杀。
- `is_verbatim_repeat()`：本轮正文若包含上一条 assistant 的前 200 字 → 判复读。
- `looks_like_directive()` + `clean_pins()`：auto 锚点必须是短指令；带引号台词、
  星号动作、括号后接叙事的一律丢弃；manual 锚点永远保留。
  读取旧记忆时会自动清掉上述三条垃圾锚点。
- `extract_pins()`：仍保留弱触发（称呼/叫我 + 指令词），但必须过指令闸。
- `ensure_scene()`：跳过拒答/空壳 assistant，避免摘要场景被污染。
- `content_prefix()` / `memory_block()`：执行要求改成短句，减少上游审核误判。
- 记忆文件新增 `enabled` 字段（默认 true）。

`engine/server.py`
- `/site/history` / `fetch_chat_messages()`：返回前清洗引擎块与拒答。
- `build_body()`：有历史时追加【接续铁律】（禁止复述/重新开始/拒答），
  首轮追加【正文格式】。
- `run_site_chat()`：
  - `memory` 参数（缺省读记忆文件 `enabled`）：关闭时不注入、不抽取锚点、
    不生成摘要，只保留当前上游会话内历史；
  - 成功回复先判 `stub`/`repeat`，命中则删除被污染的上游会话，
    用 fresh chat + 摘要 + 最近原文重试（最多 2 次），不再把拒答发给用户；
  - 建议补全移到异常判断之后，避免拿拒答去调两次额外模型。
- `POST /site/memory`：支持 `enabled` 持久化；`clear` 保留开关状态。
- 修复 `run_site_chat()` 里 `free` 变量被「未占用账号列表」覆盖的 bug（§2.1）。

`site/components/ChatClient.jsx`
- 右栏「长期记忆」加开关（`lg.memory.on`，默认开）；关闭时提示
  「已关闭：不注入、不自动抽取、不生成摘要」。
- `/api/chat` 请求体带 `memory: !!memoryOn`。
- `complete` 兜底：拒答/空正文不写入本机历史。

## 4. 验证

- `python -m py_compile engine/server.py engine/memory.py scripts/test_memory_multiturn.py` 通过。
- `python -m unittest discover -s engine/tests -q` → **101 tests OK**
  （新增 `engine/tests/test_memory_continuity.py` 11 例）。
- `pnpm run build`（site）通过。
- 真实多轮：`scripts/test_memory_multiturn.py`（见 §5）。

## 5. 真实测试记录（2026-12-03 22:54，服务器）

`x-apex-flux-0217-16k`，card 2522404，出口 `KR-N-1`：

```
turn1  ok  2786字  浴室开局，接受「一直叫我哥哥」
turn2  ok  1396字  续写（阿伦来电）
turn3  ok    10字  我们在浴室里，哥哥。          ← 场景/称呼正确
turn4  ok  1566字  扶起→客厅→热茶
turn5  ok  2219字  客厅续写
turn6  ok    20字  是我扶哥哥到客厅的。茶几上放着一杯热茶。 ← 人物/道具正确
turn7  ok  1968字  续写
turn8  ok    30字  我们现在在客厅的沙发上，我叫你哥哥，茶几上放着一杯凉掉的茶。
memory enabled=True pins=2 summary=215字（含【当前场景】）
[记忆 OFF]  enabled=False pins=0 summary=0；第 2 轮仍答「哥哥呀。」
RESULT: PASS
```

期间修复了两个真实 bug：`free` 变量覆盖（§2.1）与摘要窗口漏算当前
user/assistant（补齐后 8 轮即触发）。出口曾有一批 `TW-N-住宅-4..10`
SSL 直接断连，切换 `KR-N-1` 后稳定；这不是代码问题。

## 5.1 复跑命令

```bash
cd /opt/lan && DZMM_PROXY= /opt/lan/venv/bin/python scripts/test_memory_multiturn.py \
  --token "$SITE_TOKEN" --card 2522404 --model x-apex-flux-0217-16k
```

判定：
- 8 轮全部有正文，无 stub/repeat/engine_leak/username_leak；
- 第 3 轮答出「浴室 + 哥哥」；第 6 轮答出「茶」；第 8 轮仍在「客厅/沙发 + 茶」，
  不跳回卡片开场的「亲戚/麻将/电视小品」；
- 记忆 ON：摘要含【当前场景】、锚点只留「一直叫我哥哥」这类干净规则；
- 记忆 OFF：`enabled=false`、0 锚点、0 摘要，但同一上游会话内的称呼仍接得住。

## 6. 正文 markdown 清理（2026-12-04）

实测输出仍大量出现 `` `词` `` 和 `**加粗**`，前端按纯文本渲染会原样露出。
新增 `_clean_markup()`（引擎）与 `splitSug` 内的同步清理：

- 去掉所有反引号与成对 `**` / `__`；
- 保留单个 `*动作*`（剧本格式）；
- 去掉后残留的双空格收敛为单空格；
- 流式 `delta`、`complete` 正文、旧存档渲染三层都清洗；
- 提示词增加「不要使用反引号、不要用 ** 加粗或 markdown 标记」。

自检：`test_markup` 4 例；`unittest 112 tests OK`；`pnpm build` 通过。

## 7. 出口健康检查（2026-12-04）

症状：线上频繁 `上游连接失败（出口节点异常），请稍后再试。账号额度未受影响。`

根因：`rotate_egress()` 只按 mihomo GLOBAL 列表切「下一个」，不检查节点是否
真的能建 TLS，经常切到 `TW-N-住宅-4..10` / `KR-N-1` 这类 SSL 直接断连的死节点；
切一次失败就 `emit end network`。

本次实测：`自动选择 / 主代理 / KR-N-1 / US-N-1 / SG-N-1 / JP-N-1 / HK-N-1`
健康检查全部失败，`DIRECT` 可用。

修复：

- 切完候选节点先打一发 `https://www.dzmm.ai/` 做健康检查（4s 超时），失败跳过；
- 优先 `自动选择 / 主代理 / KR / US / SG / JP / HK`，坏节点冷却 10 分钟；
- 全部失败走 `GLOBAL=DIRECT`；mihomo API 本身不可达时临时绕过代理直连；
- 网络错误最多换 2 次出口，换不出来再等 1.5s 重试同号一次；
- 已在 DIRECT 且直连健康时快速返回，不重复试坏节点。

验证：

- `rotate_egress` 实测返回 `DIRECT`，无死节点重试；
- 单轮真实生成 PASS：`transport=0 switches=0`，71s / 1881 字；
- `unittest 115 tests OK`（新增 `test_egress` 3 例）。

## 8. Pulse 多轮续写只出一轮（2026-12-04）

现象：Pulse 128K 选「续写 2 轮」，只写完一轮，光标停在末尾。

三个原因：

1. 选号只要求 `credit >= MIN_PREPAY`（3.2），第二轮预扣不够就
   `upgrade_needed/credit`，`generate_long` 带着第一轮正文返回；
2. 第一轮结束立刻发第二轮，上游偶发 `409 该对话正在生成中`；
3. `run_site_chat` 对**两轮拼接后的整段**做 `duplicate_in_reply`，
   轮间正常承接被判成复读，触发 reset，两轮一起丢掉。

修复：

- 多轮按 `MIN_PREPAY × rounds` 预留余额，优先选够 2 轮的号；
- 轮间 `sleep 1.2s`，409/网络错误隔 2s 重试一次；
- `generate_long` 返回 `last_text`，多轮只对最后一轮做重复/拒答检查；
- `complete` 带 `rounds/partial/stoppedBy`，前端显示「续写 1/2」，
  未完成时提示原因。

验证：

- `unittest 117 tests OK`（新增 `test_generate_long` 2 例）；
- 真实 2 轮 Pulse 探针：`round` 事件 2 次、无 `站点回复异常`、无 reset，
  最终正文 1165 字（两轮拼接）。

### 8.1 接缝去重（2026-12-04）

Pulse 多轮会在第 2 轮开头原样复述第 1 轮最后一句。实测 `a7e7dd17`：
第 2 轮开头重复了
`「今晚大家睡得早的话……你要不要来找我说说话？」`。

`_strip_seam_repeat(prev_text, piece)`：

- 取上一轮正文的**任意后缀**与新一轮的**前缀**做最长完全匹配
  （归一化后比较，去掉引号、星号、省略号、空白）；
- 匹配长度 ≥16 字才剥；剥完剩余 ≥20 字才生效，否则保持原样；
- 覆盖「重复句在上一轮长行末尾（前面还有‘她问了一句：’）」的情况，
  实测 a7 接缝剥掉 26 字；
- 流式 token 仍会先显示重复句，`complete` 的最终正文是去重后的版本。

自检：`test_seam` 4 例；`unittest 121 tests OK`。

## 9. 正文写完但输入框一直「生成中」（2026-12-04）

现象：主正文已经流式显示完，光标停在末尾，输入框仍 disabled 很久。

根因：`run_site_chat` 的顺序是
`主正文 → suggest_followup（建议兜底）→ suggest_own_api → get_me → complete`。
实测 Pulse 128K 的建议兜底耗时 **27–82 秒**，complete 一直不发，前端
`busy` 只能等流结束才清。

修复：

- 引擎先结算（`get_me`/站内扣费）并 **立即 emit complete**，只带主正文；
- 建议生成移到 complete 之后，完成后 emit `suggestion`（带完整最终正文）；
- `complete` 带 `suggestPending`，前端提示「建议生成中…」；
- 前端 `complete` 立即 `busy=false`、解锁输入框并聚焦；
  `suggestion` 按 assistant 消息 id 回填，并保存；
- `finally` 只在 `abort.current === ctl` 时收尾，避免旧请求的建议收尾
  停掉新请求的逐字动画/抢焦点；建议超时没回来时清掉「建议生成中…」。

验证（真实 Pulse 2 轮，`ownSug=true`）：

```
COMPLETE   t=10.0s  len=1086  rounds=2  suggestPending=True
SUGGESTION t=40.5s  len=1250
```

即输入框在 10s 就解锁，建议 30s 后补上；旧逻辑要等 40s 才 complete。

## 10. 续写 8 段在第 4/8 轮停止（2026-12-04）

现象：选「续写 8 段」后没有跑满，`a7e7dd17` 在 14:06 的日志：

```
多轮续写 8 轮：筛选余额 ≥ 26.1 的号 125 个
site: ... account=d113 chat=7d8c895f
round 4 停止：status=exhausted reason=credit
```

根因：

1. 选号公式只按 `MIN_PREPAY × rounds`（3.2×8=25.6）预留，d113 余额约 26
   刚好过线，但 **Pulse 128K 实际每轮约 10–12 分**，第 4 轮就不够；
2. 会话绑定 d113 时优先用原号，没有强制换到高余额号；
3. 某一轮 credit 不足时直接 partial 返回，不会用别的档位补完。

修复：

- 多轮预留改为每轮 **5 分** + maxTokens 估算，8 轮需要 ≥45 分；
- 候选按余额**降序**，8 轮优先用 90/95 分号（实测 d003 90 分跑满 8 轮）；
- 某轮仍 `upgrade_needed/credit` 时，**这一轮自动降级到
  `x-apex-surge-0505`（32K）**补完，`complete` 带 `fallbackModel`，
  前端提示「余额不足，后段改用 …」；
- `complete` 增加 `stoppedReason`，partial 时前端显示具体原因（credit/trial）。

验证（新会话，Pulse 8 轮，maxTokens 500，ownSug=false）：

```
ROUND 1..8 全部出现
COMPLETE t=49.1s len=6220 rounds=8 partial=False stoppedBy=None
日志：多轮续写 8 轮：筛选余额 ≥ 45.0 的号 123 个，用最高 d003(90.0)
```

`unittest 122 tests OK`（新增 fallback 1 例）。

## 11. 写坏的 `"sug>` 元建议块泄漏（2026-12-04）

会话 `7fd5a9a7` 的 9 条 assistant 回复末尾全部带：

```
"sug>她现在应该开始觉得脚底出汗了…… </sug>"
```

问题：

- 开头是 `"sug>`（少 `<`、多引号），最后一条甚至没有 `</sug>`；
- 内容是 200–400 字的「她可能会…」剧情规划，不是三条建议；
- 引擎 `SUG_BLOCK_RE = <sug>…</sug>` 和前端 `SUG_RE_G` 都只认合法标签，
  所以完全没剥掉；
- 这些块被存进上游存档、又回灌给模型，模型照着自己的规划演，
  形成「写规划→执行规划→再写规划」的循环，9 轮足部挑逗原地踏步。

修复：

- 引擎新增 `BAD_SUG_RE` / `_strip_bad_sug`：
  匹配 `"sug>` / `'sug>` / 裸 `sug>`，闭合或未闭合都剥，尾引号一起剥；
  不碰合法 `<sug>`；
- `generate` 的 complete 正文先 `_strip_bad_sug`，保留合法 `<sug>` 给前端；
- `/site/history` 的 `fetch_chat_messages` 改用 `_strip_sug`（合法+写坏都删）；
- 前端 `splitSug` 新增 `stripBadSug`，同步处理 `"sug>`/裸 `sug>`；
- 合法 `<sug>` 块若没有 `|` 且超过 80 字，视为剧情规划，不生成建议卡片。

验证：

- 真实会话：`/site/history` 从 55,646 字节降到 51,493，`grep 'sug>'` = 0；
- 逐条：msg 2 剥 179 字、msg 4 剥 166 字、msg 18 剥 158 字，正文保留；
- 前端正则测试：带引号闭合/未闭合都删，合法 `<sug>建议一|建议二|建议三</sug>` 保留；
- `unittest 127 tests OK`（新增 `test_sug` 5 例）。

## 12. 前端出现引擎续写指令（2026-12-04）

现象：会话 `7fd5a9a7` 的前端把
`继续。从上一段的最后一个字直接往下写，不要重复已有内容……`
当成用户消息显示出来，出现多次。

根因：

- 多轮续写每一轮都会向同一个上游 chat 发一次 `/api/chat`，第二轮起
  `content` 的用户正文就是 `CONTINUE_PROMPT`；
- 上游存档按「每轮一对 user/assistant」保存；
- `/site/history` 只剥了记忆前缀/格式后缀，**没删**这条正文就是
  `CONTINUE_PROMPT` 的内部 user 消息；
- 前端把它当普通用户消息渲染，还写进 localStorage。

修复：

- 引擎 `clean_archive_messages()`：回读存档时删掉 user 内容以
  `继续。从上一段的最后一个字直接往下写` 开头的内部消息；删完留下连续
  assistant，合并回一条完整回复；
- 前端 `isEngineContinue()` / `cleanHistoryList()`：
  - 加载本地 localStorage、`/api/history`、seeds 时都过滤并合并；
  - 加载时若条数变化，回写 localStorage；
  - 发送历史、上传会话前再过滤一次。

验证（7fd5a9a7）：

```
/site/history → 5 条消息
continue_hits = 0
roles = 5
字节 51,493 → 49,784
```

结构变成：

```
assistant 开场
user      今天有点累，陪我待一会儿。
assistant 第 1–4 轮合并
user      继续            ← 用户手动发的，保留
assistant 第 5–9 轮合并
```

`unittest 129 tests OK`（新增 archive clean 2 例）。

## 13. 回滚

```bash
cp /opt/lan/backup-memory-toggle-<ts>/server.py /opt/lan/engine/server.py
cp /opt/lan/backup-memory-toggle-<ts>/memory.py /opt/lan/engine/memory.py
cp /opt/lan/backup-memory-toggle-<ts>/ChatClient.jsx /opt/lan/site/components/ChatClient.jsx
sudo systemctl restart lan-engine
cd /opt/lan/site && npm run build && sudo systemctl restart lan-site
```
