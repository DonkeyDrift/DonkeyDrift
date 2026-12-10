# Issue 014: 一键获取手填用户名验证并记住——主机名无用户名词元时的闭环

- 状态: fixed（2026-12-10）
- 记录日期: 2026-12-10
- 页面: Trainer（训练器）→ 局域网主机 → 一键获取
- 类型: enhancement / UX

## 现象

#681 修复后，主机名不含用户名词元（如 `MacBook Pro (2)`）时一键获取不再误报密码错误，但流程终止于「无法自动获取用户名」提示：手填用户名后再点一键获取既不验证也不记住，每次都要手填。

## 根因

`POST /api/trainer/mypc/client-info` 只接受 `password`，候选用户名仅来自主机名推导；前端一键获取不把已填写的用户名传给后端。known-hosts 连接记忆只在探测/训练成功时写入（`save_known_host`），一键获取成功不写。

## 修复

- 后端 `trainer.py`：请求体新增可选 `username`；提供时直接用该用户名 + 密码 SSH 验证（不再做主机名推导），成功返回远程 `whoami` 并 `save_known_host` 写入连接记忆（绝不存密码）。任何验证成功（含主机名推导命中）都会记住这台电脑，之后一键获取直接命中连接记忆。
- 前端 `RemoteConfigForm.tsx` / `services/api.ts`：一键获取把当前用户名框的值传给后端；`ssh='auth_failed'` 时按「是否手填过用户名」区分文案——新增 `trainer.autoFillAuthFailedUser`（该用户名和密码未能通过验证）；`trainer.autoFillNoUser` 提示补充「手动填好用户名再点一次一键获取即可验证并记住」。
- 测试：后端新增 2 例（手填用户名验证成功并写入记忆 / 验证失败不写入）；前端新增 2 例（验证成功填入 whoami 并提示 / 验证失败专用文案）。

## 实测

车端以 `lyt` + 正确密码 SSH 登录该 Mac（192.168.3.41 与 192.168.3.33）均成功，whoami=lyt。

## 相关

- GitHub: [#688](https://github.com/DonkeyDrift/DonkeyDrift/issues/688)
