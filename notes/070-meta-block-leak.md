# 070 · 正文泄漏元信息块与「建议一/二/三」行

## 现象（2026-12-04，card 2522404，会话 s=5a115eac…）

助手正文里出现：

```
<nsfw_sugar>
- 展现她善于用迂回方式表达真实想法的特点
- 通过环境噪音营造安全感，降低她的警惕性
- 增加更多细节来暗示她的身体反应，而不直接描写
</nsfw_sugar>

建议一: 延续当前的暧昧氛围，可以通过她主动提出具体建议来推进亲密接触
建议二: 引入新的话题转移她的注意力，比如聊起过去的回忆或共同经历
建议三: 创造一个让她不得不放松警惕的机会，比如有人来找她借东西
```

三块内容全部按字面进了聊天正文，既不是剧情，也没有变成底部建议胶囊。

## 根因

1. **格式提示里的 `<sug>` 标签被上游吃掉**。`out/_diag_2522404.json`（12-03 上游存档）
   里 user 消息末尾是「【格式要求】正文结束后另起一行输出 ：三条建议用竖线分隔，不加引号、
   不加其它标签。」——`<sug>建议一|建议二|建议三</sug>` 整段消失。引擎发的是完整标签，
   说明上游对消息内容做了标签清洗。
2. 模型拿到一句没有格式说明的「输出 ：」，只能自己发挥：
   - 用错标签：存档里出现过 `<sup>建议一：…|建议二：…|建议三：…</sup>`；
   - 直接写成正文行：「建议一：…」；
   - 把上游系统提示/自己的规划原样吐出来：`<nsfw_sugar>…</nsfw_sugar>`。
3. 引擎只认 `<sug>…</sug>` 与写坏的 `sug>`；`<nsfw_sugar>`、`<sup>`、裸「建议一：」都不在
   清洗范围内 → 原样 complete、原样入本地历史、下一轮回灌给模型，模型继续照抄，越滚越多。

## 修复（notes/070）

### 引擎 `engine/server.py`

- 新增 `META_BLOCK_TAGS` / `META_BLOCK_RE` / `META_OPEN_RE` / `META_TAG_RE` 与
  `_strip_meta_blocks()`：剥 `<nsfw_sugar>`、`<sup>`、`<plan>`、`<thought>` 等元信息块；
  只剩开标签（被 maxTokens 截断）时从开标签砍到结尾。
- 新增 `_extract_labeled_sug()`：把「建议一：…/建议二：…/建议三：…」抠成建议项。
  兼容 `<sup>` 包裹、竖线分隔、逐行、以及 markdown 包裹（`**建议一**:`）。
  实测线上是**中段**插入（写一段 → 三行加粗建议 → 再写一段），所以只删「连续建议行」
  本身，前后正文都保留，不截断。
- `generate()`：文本收尾时先抠建议（放进返回值 `plain_sug`），再剥元信息块；
  `generate_long()` 汇总各轮 `plain_sug`。
- `run_site_chat()`：`plain_sug` 非空且非免费档 → `_append_sug()` 转成 `<sug>` 块，
  前端照常渲染胶囊；免费档只剥不补。
- `_strip_sug()`（历史回灌 / 摘要 / 建议兜底输入）同步剥元信息块与「建议一」行，
  模型不再从历史里学到这些格式。
- `suggest_followup()` 兼容 `plain_sug` 与纯三行输出。
- `SUG_FORMAT_HINT` 改成**不含尖括号**的协议：
  `建议一：……` / `建议二：……` / `建议三：……` 三行，并声明旧格式作废。
  这样即使上游继续清洗标签，模型拿到的仍是完整指令。

### 流式阶段（`MetaStreamFilter`）

`splitSug` 只在整段文本上清洗，流式是逐 token 显示：模型先吐 `<nsfw_sugar>`，
前端在 complete 之前就已经把它画出来了，看起来像“输出时还在、完成后才消失”。

- 引擎新增 `MetaStreamFilter`：`feed(piece)` 把未闭合的元信息块整段压住，
  闭合后丢弃，块之后的正文继续 `emit("delta")`；`flush()` 在流结束时丢弃未闭合块。
- 标签会被拆在多个 token 里（`<nsfw` + `_sugar>`），所以过滤器对末尾的 `<…` 碎片
  先缓存不发送，等下一片补全再判定。
- 前端 `stripMetaBlocks` 允许流式截断到只有一个 `<` 的瞬间。

### 快照回放（`/site/history`）

- `sanitize_snapshot_messages()`：读/写快照时先清洗——user 消息走
  `memlib.strip_engine_prefix`，assistant 消息走扩展后的 `_strip_sug`；清洗后为空的
  消息直接丢弃。GET 命中快照时也会清洗（旧快照不用重新上传）。实测该会话的 GET
  快照里还留着「建议一」，修复后 `bad_msgs 0`。

### 前端 `site/components/ChatClient.jsx`

- `stripMetaBlocks()`：与引擎同规则的元信息块剥离（含流式截断的半截标签）。
- `extractLabeledSug()`：从历史/存档文本里抠「建议一/二/三」行，转成建议胶囊。
- `splitSug()` 顺序：写坏的 `sug>` → 「建议一」行 → `<sug>` 块 → 状态面 → system-reminder
  → 元信息块 → `<lug>` → 未闭合 `<sug>` 尾部 → 裸标签。
  流式揭示每帧都走 `splitSug`，所以生成过程中也不会再显示 `<nsfw_sugar>`。

## 自检

- `python -m unittest discover -s engine/tests`：135 项全过（新增 `MetaLeakTest` 6 项）。
- 用用户报告的原文跑 `out/_leak_check.py`：
  body = 「她的指尖在毯子下轻轻碰了碰你的手背，像试探，又像邀请。」，
  items = 三条建议，`_strip_sug` 同样只剩正文。
- `cd site && npm run build` 通过。

## 回滚

- 引擎/前端均为单文件改动：`git revert <sha>` 后重新构建部署。
- 服务端部署前已备份到 `/opt/lan/backup-<时间戳>/`。

---

# 070 §多轮：续写 3 轮时用户输入被无视

## 现象（2026-12-04，同一会话）

- 用户「今天有点累，陪我待一会儿。」→ 7043 字，全是足部挑逗动作，没有回应“累/陪我”；
- 用户「内射苏浅」→ 4732 字，只写“她察觉到了…腿没有动”，指令没有发生。
- 与 notes/069 同一问题；`USER_INTENT_RULE` 于 15:43 被整体回退（f811233）。

## 根因

1. 只有「接续铁律」（禁止复述、从上一段往下写），没有「先回应用户本轮输入」；
2. 多轮续写时第 1 轮带用户输入，第 2、3 轮全是 `CONTINUE_PROMPT`（“继续。从上一段
   最后一个字往下写”），把“继续演上一段”推到最大，用户的话被彻底淹没。

## 修复

- `USER_INTENT_RULE` 恢复但**只作用于带用户消息的那一轮**（`build_body(user_intent=True)`）：
  在消息末尾重复用户本轮输入（截断 100 字），要求先执行/回应（动作要求本段真正发生、
  指令照做、问题正面答、情绪回应情绪），再延续场景。
- 续写轮（`generate_long` i≥1）不重复该规则，改为在 `CONTINUE_PROMPT` 后追加
  `INTENT_ANCHOR`：带上用户本轮要求，只许沿它推进，不许另起剧情/换场景。
- `generate()`/`generate_long()` 加 `user_intent` 参数；单轮路径传 True，摘要/建议等
  内部调用保持 False，不被规则污染。

## 自检

- `python -m unittest discover -s engine/tests`：146 项全过（新增 `test_user_intent.py` 5 项：
  规则命中/续写轮不重复/锚点保留 CONTINUE 前缀/事实问答优先级最高）。
- 线上验证方式：同会话发一句短输入（如「今天有点累」），看首段是否先回应；
  再发一句动作指令（如「内射苏浅」），看该动作是否在本轮发生。

## 回滚

```bash
git revert <sha> --no-edit
scp engine/server.py ubuntu@43.135.10.175:/opt/lan/engine/server.py
ssh ubuntu@43.135.10.175 'sudo systemctl restart lan-engine'
```

---

# 070 §流式星号：生成时满屏 `**`

## 现象（2026-12-04，会话 b42be9ca）

生成过程中正文出现大量 `**`；complete 后存档里只剩一个 `***` 分隔符（引擎整段
`_clean_markup` 已去掉），即**流式阶段**漏出来的。

## 根因

`_clean_markup` 按整段文本去掉 `**+`，但流式是逐 token：
上游把 `**加粗**` 拆成 `*` `*` `加粗` `*` `*` 时，每个 delta 只有单个 `*`，
单片清洗会把它当动作标记保留，前端就画出 `**`。与 `<nsfw_sugar>` 的
「生成时可见、完成后消失」是同一类时序问题。

## 修复

- 新增 `StreamTextFilter`（组合 `MetaStreamFilter`）：
  - 末尾连续的 `*` 先压住，凑够 2 个整段丢弃（加粗标记）；
  - 只剩 1 个才在下一片/流结束时作为动作标记放行（保留 `*动作*`）；
  - `generate()` 的 delta 统一走它，flush 同样经过清洗。
- 建议项也清 markdown：`_extract_labeled_sug` / `_append_sug` / `_merge_sug` /
  `suggest_followup` / `suggest_own_api` 一律 `_clean_markup`；前端建议胶囊同样去 `**`/反引号。

## 边界

- 单个 `*动作*` 仍保留（notes/065 §6 的剧本格式），只去成对的 `**`。
- 线上复测发现剩下的 `**` 只出现在**两轮接缝**：上一轮结尾的动作 `*` 与下一轮
  开头的动作 `*` 在流里直接相邻。`generate_long` 第 2 轮起先 emit 一条 `"\n\n"`
  delta（与最终文本的轮间分隔一致），接缝不再拼出 `**`。

## 自检

- `python -m unittest discover -s engine/tests`：152 项全过（新增 `StreamMarkupTest` 6 项：
  逐字符拆分的 `**`、单星保留、混合、`***` 分隔符、元信息块共存）。
- 线上用临时会话抓 SSE，断言所有 `delta.text` 都不含 `**`。
