# Issue 012: 局域网主机一键获取把主机名重名后缀数字当用户名——密码正确误报验证失败

- 状态: fixed（2026-12-10）
- 记录日期: 2026-12-10
- 页面: Trainer（训练器）→ 局域网主机 → 一键获取
- 类型: bug（用户名候选推导）

## 现象

一键获取填了正确密码后提示「用该密码未能通过任何候选用户名的验证——请确认密码正确后重试」（`trainer.autoFillAuthFailed`，对应后端 `ssh='auth_failed'`）。实测正确账号 `lyt` + 该密码 SSH 登录 Mac 成功。

## 根因

`web_ui/backend/routers/trainer.py` 的 `_guess_username`/`_username_candidates` 从 mDNS 反解出的服务名推导候选用户名。Mac 因与其它设备重名，mDNS 服务名被系统追加后缀为 `MacBook Pro (2)`：词元 `[macbook, pro, 2]` 中 `macbook`/`pro` 是 `_DEVICE_WORDS` 设备词被跳过，纯数字词元 `2` 成为唯一候选 → `_verify_username_via_ssh` 用用户名 `2` + 密码登录必然 AuthenticationException → 全部候选失败返回 `auth_failed`，前端弹红字，用户误以为密码错误。

复现：`_username_candidates('MacBook Pro (2)') == ['2']`；paramiko 以 `lyt` + 密码登录 127.0.0.1 成功、以 `2` 登录必然失败。

## 修复

候选推导跳过纯数字词元（`token.isdigit()`）；候选为空时不发起 SSH 验证（`ssh` 返回空串），前端走既有的「无法自动获取用户名」琥珀色引导（`trainer.autoFillNoUser`），用户手填用户名后由 known-hosts 连接记忆接管。新增 3 个回归测试（重名后缀无候选 / 字母+数字混合保留字母候选 / 无候选不发起 SSH 验证）。

## 相关

- GitHub: [#681](https://github.com/DonkeyDrift/DonkeyDrift/issues/681)
