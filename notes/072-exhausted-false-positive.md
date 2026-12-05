# 072 · 付费档「所有账号都没能完成这次生成」= 整池被误标 exhausted

日期：2026-12-05
分支：`fix/exhausted-false-positive`

## 现象

前台选任意付费模型（Surge / Pulse / Flux / XL / Medium / Max / Dash）发消息，
固定报：

```
所有账号都没能完成这次生成
```

零扣费（∞ 无限）档不受影响。

## 线上证据（43.135.10.175）

1. `GET /site/pool`：`usable: 0`，`count: 202`，但大量号余额正常：
   `d012..d098 credit=100.0`、`d001 80.81`、`d003 79.77` —— 全部 `usable:false`。
2. `out/webstate.json`：149 个 d 号 `exhausted: true`，`last_error` 为空，
   `credit` 未变（不是余额不足）。
3. 引擎日志（01:12–01:17）：一次付费/16K 请求按 1 号/秒连续换号建会话，
   每号只留下 `site: ... account=dNNN chat=...` + `prompt 组装`，随后无正文、
   无 warn，直接换下一个号；最后 01:17:30 的 128K 请求停下。
4. `journalctl` 里没有任何 401/余额不足告警 —— 说明不是 cookie 失效，也不是真欠费。
5. 直接拿 d001 调 `generate(..., 'x-apex-surge-0505')` 与 `x-apex-pulse-0731-128k`
   均正常出正文、余额 86.24/87.78 正常。上游侧没有封号。

结论：账号是**活的**，是本地状态文件被一批「非余额类错误」打脏。
逐个建会话的高频请求触发了上游限流（429）与卡片级错误，旧代码把这些
一律当「真正的账号/卡片问题」写成 `exhausted=true`，且不回滚。

## 根因（engine/server.py）

三处把「临时错误」当「账号死亡」：

1. `run_site_chat` 建会话失败分支：只要不是闸门/网络/会话占用，就
   `a["exhausted"] = True`。`HTTP 429`、`HTTP 5xx`、批量建卡被限流全部命中。
2. `res["status"] == "exhausted"` 分支：只有 `upgradeReason != credit` 才放行；
   上游返回 `upgrade_needed` 但**不带 upgradeReason**（或其它 classification）
   时依然标 exhausted。notes/057 只修了 trial/vip 两个值。
3. 生成阶段错误分支没有 429 分支，会继续拿下一个号硬打，放大限流。

## 修复

`engine/server.py`：

- 新增 `is_rate_limited()`：`429` / `rate limit` / `too many requests` 一律按
  瞬时限流处理（退避 0.8–1.2s，换号但不写状态）。
- 新增 `is_auth_dead()`：只有 `401` / `not logged in` / `UNAUTHORIZED` 才允许判死。
- 新增 `should_mark_exhausted()`：只有
  `status=exhausted + reason=upgrade_needed + upgradeReason=credit` 才标 exhausted。
  trial/vip/无 reason/其它 classification 只换号并记 `last_error`。
- 建会话失败分支改为：限流→退避；401→标脏；其它错误先 `get_me` 验余额，
  余额 ≥ `MIN_PREPAY` 就只换号、不打脏。
- 新增 `recover_exhausted_accounts()`：付费候选为空时，抽查最多 12 个
  `exhausted` 号（按记录余额降序，0.4s 间隔），`getMe` 仍有余额就自动恢复，
  避免历史脏状态必须手工 `/refresh`。

单测：`engine/tests/test_exhausted.py`（分类函数 + 有界恢复）。

## 现场恢复（已执行）

```bash
curl -s --noproxy '*' -X POST http://127.0.0.1:8787/refresh \
  -H 'content-type: application/json' -d '{}'
```

`/refresh` 逐个 `getMe` 并按 `credit < 3.4` 重写 `exhausted`。结果：
`usable: 143 / count: 202`，总余额 11719.51。

## 验收

1. `GET /site/pool` → `usable > 0`。
2. 付费模型冒烟：`POST /site/chat`
   `{"cardId":2522404,"prompt":"测试一句话","model":"x-apex-pulse-0731-128k","memory":false,"rounds":1,"history":[]}`
   → 出现 `event: complete` + 正文 + `account`（实测通过）。
3. 单测 `python -m pytest engine/tests` 161 项全过。
4. 打脏自愈：把某号 `exhausted` 手动置 true 后发付费请求，
   应看到 `已自动恢复 1 个被误标的账号` 并正常出正文。

## 回滚

- 代码：`git revert <sha> --no-edit`（本分支只动 `engine/server.py` + 新增测试/本页）。
- 状态：无需回滚；旧状态由 `/refresh` 生成，可在 `/opt/lan/backup-*` 找到部署前备份。
- 服务：`sudo systemctl restart lan-engine` 前后均可重复执行。
