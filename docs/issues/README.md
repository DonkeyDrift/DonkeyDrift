# Issues 索引

本目录存放问题的调研文档（现象、代码级根因分析、修复建议），并已全部同步为 GitHub Issues（2026-09-04）。正文以 GitHub Issue 为准，本目录保留调研细节备查。

| # | GitHub | 标题 | 类型 | 主要涉及位置 |
|---|--------|------|------|--------------|
| [001](001-loss-popover-overlaps-actions.md) | [#360](https://github.com/DonkeyDrift/DonkeyDrift/issues/360) | 模型 loss 曲线浮窗遮挡操作按钮 | bug / UI | `web_ui/frontend/src/components/trainer/ModelsList.tsx` |
| [002](002-tub-editor-drag-select.md) | [#361](https://github.com/DonkeyDrift/DonkeyDrift/issues/361) | Tub 编辑器无法直接在图表上框选一段数据 | enhancement | `web_ui/frontend/src/components/TubEditor.tsx` |
| [003](003-load-model-not-activating-autopilot.md) | [#362](https://github.com/DonkeyDrift/DonkeyDrift/issues/362) | 先切换全自动/半自动再选模型时自动驾驶不激活 | bug | `drive_api_bridge.py` / `drive.py` / `complete.py` |
| [004](004-simulator-reconnect-fails.md) | [#363](https://github.com/DonkeyDrift/DonkeyDrift/issues/363) | 模拟器断连后自动重连不成功 | bug | `dgym.py` / `simulator.py` / `gym_donkeycar` |
| [005](005-tub-plot-frame-range-slicing.md) | [#364](https://github.com/DonkeyDrift/DonkeyDrift/issues/364) | Tub 曲线图支持首尾帧切片分析 | enhancement | `PilotArenaPage.tsx` / `arena.py` |
| [006](006-trainer-naming-local-vs-car-computer.md) | [#365](https://github.com/DonkeyDrift/DonkeyDrift/issues/365) | Trainer「本机」与「车载电脑」命名颠倒 | bug / 文案 | `i18n/messages/trainer.ts` |
| [007](007-model-import-422-and-load-to-car-400.md) | - | 导入模型 422 + 加载到车端 400 | bug | `services/api.ts` / `ModelsList.tsx` |
| [008](008-drive-joystick-dock-right-anchor-scaling.md) | - | Drive 摇杆抽屉右缘常驻 + 连续缩放，窄屏不再折叠到视频下方 | enhancement | `pages/DrivePage.tsx` / `hooks/useElementWidth.ts` / `drive/VirtualJoystick.tsx` |
| [009](009-drive-webrtc-mid-session-freeze.md) | - | Drive 页 WebRTC 画面中途卡死后永不恢复（环境瞬断无恢复路径） | bug | `hooks/useDriveWebRtcVideo.ts` / `drive/VideoStream.tsx` / `drive_api_bridge.py` |
| [010](010-simulator-boot-crash.md) | - | 源码重编 DonkeySim 偶发启动/运行期崩溃（交接排查档案，待排查） | bug / 排查档案 | 外部 sdsandbox / Unity Player（DonkeySim） |
| [011](011-full-auto-constant-pilot-output.md) | - | drive 全自动 pilot 恒定输出、小车冲出赛道（排查档案+经验沉淀） | bug / 调研 | `parts/pilot_holder.py` / `tools/diagnose_pilot.py` / `routers/arena.py` |
| [012](012-mypc-autofill-numeric-candidate.md) | [#681](https://github.com/DonkeyDrift/DonkeyDrift/issues/681) | 一键获取把主机名重名后缀数字当用户名，密码正确却误报验证失败 | bug | `web_ui/backend/routers/trainer.py` |
| [013](013-trainer-password-save-prompt.md) | [#682](https://github.com/DonkeyDrift/DonkeyDrift/issues/682) | Trainer 密码框仍触发 Safari 保存/强密码提示 | bug / UI | `web_ui/frontend/src/components/trainer/RemoteConfigForm.tsx` |
| [014](014-mypc-autofill-username-verification.md) | [#688](https://github.com/DonkeyDrift/DonkeyDrift/issues/688) | 一键获取手填用户名验证并记住（主机名无用户名词元时的闭环） | enhancement / UX | `web_ui/backend/routers/trainer.py` / `RemoteConfigForm.tsx` |
