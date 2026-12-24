# Issue 013: Trainer 密码框仍触发 Safari 保存密码/强密码提示——type=text + CSS 遮罩根治

- 状态: fixed（2026-12-10）
- 记录日期: 2026-12-10
- 页面: Trainer（训练器）→ 训练主机配置表单（局域网主机/本机/云端共用 `RemoteConfigForm`）
- 类型: bug / UI（Safari 密码管理器启发式）

## 现象

输入密码时 Safari 仍弹「存储密码」/强密码提示。#161（2cf892d0）的 `autocomplete=new-password` + 1Password/LastPass 忽略属性未根治——2026.8.22 工程日志自述「Safari/iOS 按用户名+密码登录启发式必然弹保存提示，强密码建议也可能出现（new-password 语义 + 附近有用户名框）」。dd-deploy 曾部署 `type=text` + CSS 遮罩方案（`Tony-issue219-trainer-ssh-credentials` 分支）验证有效，但未合入 Tony；车端 dist 直至本次修复前仍是真实 `type=password` 版本（`TrainerPage-*.js` 含 `new-password`）。

## 根因

真实 `type="password"` 输入框与邻近用户名文本框构成 Safari 登录表单启发式，Safari 无视 autocomplete 提示，必然弹保存/强密码提示。

## 修复

`RemoteConfigForm.tsx`：密码框恒为 `type="text"`；隐藏态挂 Tailwind 任意属性类 `[-webkit-text-security:disc]` 遮罩（Safari/Chromium 支持，符合 UI_DESIGN 第 4 条不引入新字体）；`CSS.supports('-webkit-text-security', 'disc')` 不支持的浏览器（Firefox 等）回退 `type=password` 保隐私；`autocomplete` 改 `off`，保留 `data-1p-ignore`/`data-lpignore`/`data-form-type="other"` 与眼睛显隐切换，不新增依赖。测试改为两条：遮罩路径（type=text + 遮罩类）与回退路径（type=password）。

## 相关

- GitHub: [#682](https://github.com/DonkeyDrift/DonkeyDrift/issues/682)
