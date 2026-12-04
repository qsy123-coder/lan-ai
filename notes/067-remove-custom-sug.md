# 067 · 删除底部自定义建议卡片

日期：2026-12-04
分支：`chore/remove-custom-sug`
触发：用户要求把底部「+ 自定义 / 自定义建议 chip」相关全部删掉，包括它背后的背景。

## 1. 删除内容（`site/components/ChatClient.jsx`）

- `CKEY` / `CUSTOM_MAX` 常量；
- `customSug` / `customInput` / `showCustomAdd` state；
- 按卡加载/持久化自定义建议的两个 `useEffect`；
- `addCustom()` / `delCustom()`；
- `.custom-sug` 整段 JSX（chip 列表、+ 自定义、输入框、添加/取消）；
- 该行原来的 `background: var(--ch-bg)`、`margin`、`padding` 随 JSX 一起消失。

`.msgs` 现在直接接 `.composer`，底部不再有自定义建议行/背景。

## 2. 保留

- `globals.css` 里的 `.custom-sug` / `.csug-*` 规则未删（文件是 GBK 编码；
  当前无引用、不影响渲染）。如需彻底清 CSS，单独用能保留编码的工具改。
- localStorage 里旧的 `lg.custom.sug.v1.<cardId>` 数据未主动删除；
  不再读取，可手动清理。

## 3. 验证

- `pnpm run build` 通过；
- 页面 `/chat?card=2522404` 200；
- 无头 Chrome 截图：底部只剩输入框，无「+ 自定义」行、无白色/灰色卡片背景；
- 导航「上一条/下一条」与渐隐逻辑不受影响。

## 4. 回滚

```bash
git revert <sha>
cd /opt/lan/site && npm run build && sudo systemctl restart lan-site
```
