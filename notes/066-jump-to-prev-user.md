# 066 · 聊天页「跳到我的上一条」导航

日期：2026-12-04
分支：`feat/jump-to-user`
触发：用户往上滑找之前的对话时，缺少快速定位到「最近一次用户输入」的导航。

## 1. 交互

- 聊天消息区离开底部超过 **240px**、且会话里有 user 消息时，右下角浮出
  `↑ 我的上一条` 按钮；
- 点击：滚动到**当前视口上方最近的一条用户消息**（视口顶部 60px 内也算），
  把它滚到消息区顶部下方 12px；
- 连续点击：每次再往上一条用户消息，支持逐条回溯；
- 没有用户消息、或已经在底部时按钮隐藏；
- 按钮绝对定位在 `.chat-main` **右上角**（`top: 68px; right: 16px`），不随消息滚动；
- 深色半透明毛玻璃：`rgba(20,24,24,0.38)` + `backdrop-filter: blur(16px) saturate(160%)`，
  白字、低透明度、轻微阴影，浅色/深色主题都可用。

## 2. 实现

`site/components/ChatClient.jsx`

- `showJump` 状态 + `onScroll`：`dist > 240 && msgs.some(user)`；
- `jumpToPrevUser()`：
  - `box.current.querySelectorAll('[data-role="user"]')`；
  - 找 `getBoundingClientRect().top <= 容器top + 60` 的最后一条；
  - 若它已经在容器顶部附近（-6 ~ +80），再往上一条；
  - `el.scrollTo({ top: el.scrollTop + delta - 12, behavior: "smooth" })`；
- 消息节点加 `data-role={m.role}`；
- `<main className="chat-main" style={{position:"relative"}}>`；
- `.msgs` 与 `.composer` 之间插入按钮，纯内联样式（CSS 文件是 GBK，避免改编码）。

## 3. 验证

- `pnpm run build` 通过；
- 构建 chunk 含 `我的上一条` 与 `data-role`；
- 页面 `/chat?card=2522404` 200；
- 交互逻辑：滚动距离 >240 显示；点击滚动到上一条 user；连续点击逐条回溯。

## 4. 回滚

```bash
git checkout -- site/components/ChatClient.jsx
cd /opt/lan/site && npm run build && sudo systemctl restart lan-site
```
