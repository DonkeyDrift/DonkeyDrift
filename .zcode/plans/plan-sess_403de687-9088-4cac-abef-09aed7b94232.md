# 方向盘模拟器输入源 — 实现方案

## Context（背景与目标）

DonkeyDrift Web 驾驶台目前支持 虚拟摇杆/键盘/手柄/陀螺仪/ESP32 五种输入源，其中手柄源（Gamepad API）只有「转向+油门」两轴，无刹车、无按钮。用户有一个方向盘模拟器（方向盘+油门/刹车踏板+功能按钮），可被浏览器直接识别为 HID 游戏手柄（无需 WheelLink）。目标：在虚拟摇杆窗口的输入源下拉中新增「方向盘模拟器」选项，完整支持其方向盘转向、油门踏板、刹车踏板与 4 个功能按钮，并提供完整可视化面板。

已确认的产品决策：
- **4 个功能按钮** → 驾驶台固定动作：B1 录制开关 / B2 复位小车 / B3 切换驾驶模式 / B4 急停（锁存后油门强制归零 + 刹车踩满，再按解除）
- **刹车踏板** → 独立 brake 通道：协议新增 `brake` 字段，经车端接到 DonkeyGymEnv 现成闲置的 brake 输入（模拟器 hand brake）
- **UI** → 完整可视化：方向盘盘面随输入旋转 + 油门/刹车双踏板条 + 4 按钮点亮 + 轴/按钮校准配置

## 数据流（设计概要）

```
方向盘模拟器 (HID gamepad)
  │ Gamepad API：轴[转向,油门,刹车] + 按钮[B1-B4]
  ▼
useWheelSimDrive.ts (rAF 轮询, 60Hz 心跳上报)
  │ {angle, throttle, brake, buttons[4]} + onButtonPress 边沿事件
  ▼
DrivePage mux（lastInputType='wheel-sim'，新鲜度检查）
  │ B1→录制 B2→复位 B3→模式 B4→急停锁存（本地动作/REST/WS）
  ▼ 60Hz 控制帧 {angle, throttle, brake, drive_mode}
WS /api/drive/ws → drive.py 白名单 +仲裁 → drive_api_bridge.py
  │ user/steering, user/throttle, user/brake(新)
  ▼
complete.py → DonkeyGymEnv(inputs=[steering, throttle, user/brake, ...])
  │ env.step([steering, throttle, brake])
  ▼
gym_donkeycar donkey_sim.take_action → send_control(steer, throttle, brake) ← 需补一行修复
```

关键可复用件：`gamepadMapping.ts` 的 `AxisMapping/mapAxis/applyDeadzone`（支持 center=-1 的踏板重映射）、`useGamepadDrive.ts` 的连接检测/断连清零/心跳模式（#508 语义）、`GamepadConfigPanel` 的校准 UI 模式、`toggleRecording/handleResetCar/cycleMode` 现成动作、`freshControl` 新鲜度检查。

## 实现任务

### 0. 分支
- DonkeyDrift（本仓，当前 `main` 干净）：建 `feature/wheel-simulator`
- GymDonkeyCar（配套一行修复）：建 `fix/forward-brake-in-take-action`

### 1. 前端 — 输入模型与 Hook（新建）
- `web_ui/frontend/src/lib/wheelSimMapping.ts`：`WheelSimConfig`（steering/throttle/brake 三个 `AxisMapping` + `buttons: [number,number,number,number]` 按钮索引，-1=未绑定）+ `DEFAULT_WHEEL_SIM_CONFIG`（轴 0/1/2，按钮 0-3）+ `mergeWheelSimConfig`。复用 `gamepadMapping.ts` 的 `AxisMapping/mapAxis/applyDeadzone/clampUnit`。
- `web_ui/frontend/src/store/useWheelSimStore.ts`：zustand persist（localStorage `donkey-wheel-sim-config`），`setAxis/setButton/setPadId/reset`。
- `web_ui/frontend/src/hooks/useWheelSimDrive.ts`：仿 `useGamepadDrive.ts`——连接检测常驻（gamepadconnected/断连 + 轮询兜底，macOS Safari 用户手势后暴露）；启用时 rAF 轮询 `navigator.getGamepads()`（优先匹配 config.padId，否则取第一个）；输出 `{connected, padId, axes, buttons, angle, throttle, brake, angleRaw...}` 快照（20Hz 节流，同 GamepadConfigPanel 模式）；`onButtonPress(index)` 按钮 false→true 边沿回调；每帧上报心跳（值不变也报，配合 `LOCAL_INPUT_STALE_MS`）；断连清零并上报一次 0（#508 语义）。

### 2. 前端 — 组件（新建 + 修改）
- 新建 `components/drive/WheelSimPanel.tsx`（完整可视化）：
  - 方向盘盘面：圆形+辐条 SVG/div，`transform: rotate(angle×135deg)` 平滑过渡
  - 油门/刹车双踏板条（绿/红，0..1）
  - B1-B4 按钮点亮状态（按下高亮 + 边沿闪烁）+ 各自动作徽标（录制/复位/模式/急停）
  - 急停锁存徽标（红色，锁存期间显示）
  - 校准区：转向/油门/刹车轴下拉 + 反向/死区/上限滑块 + B1-B4「捕获索引」按钮（按下后按物理按键即绑定）+ 设备名/连接点。样式遵循 `UI_DESIGN.md` 与 `GamepadConfigPanel.tsx` 现有 zinc/cyan 令牌。
- 修改 `components/drive/InputSourceSelector.tsx`：`InputSource` 增加 `'wheel-sim'`，SOURCES 增加条目（`drive.sourceWheelSim`，图标 lucide `Gauge`），未连接手柄时禁用（与 gamepad 同门控）。
- 修改 `pages/DrivePage.tsx`：
  - `wheelRef` + `lastInputType` 增加 `'wheel-sim'` 分支；`getCurrentControl` 返回值增加 `brake`（其它源恒 0）；wheel-sim 选中时经 `freshControl` 新鲜度检查（扩展支持 brake）
  - 装配 `useWheelSimDrive`（enabled: `inputSource==='wheel-sim'`），B1-B4 边沿 → `toggleRecording` / `handleResetCar` / `cycleMode` / 急停锁存开关（复用 800ms 防抖锁模式）
  - 急停锁存：`estop` 状态，锁存期间 `getCurrentControl` 强制 `throttle=0, brake=1`，再按 B4 解除，切走 wheel-sim 源时清除，面板+工具栏显示徽标
  - `inputSource==='wheel-sim'` 时用 `<WheelSimPanel>` 替换摇杆 grid 与 `GamepadConfigPanel`/`ProgrammableButtons`（保留 ParameterPanel、快捷键提示、模拟器复位按钮）
- 修改 `lib/inputFreshness.ts`：`InputControlValue`/`freshControl` 增加 `brake`（stale→0，缺省 0 兼容旧调用）
- 修改 `hooks/useDriveControlLoop.ts`：`DriveControlPayload` 增加 `brake: number`
- 修改 `i18n/messages/drive.ts`：中英双语 key（`drive.sourceWheelSim` 方向盘模拟器/Wheel Simulator、`drive.wheelSim*` 盘面/油门踏板/刹车踏板/功能按钮/捕获/急停已触发/校准等）

### 3. 后端 — 协议（修改）
- `web_ui/backend/routers/drive.py`：`control_fields` 白名单（≈L975）加入 `"brake"`；多客户端「主动驾驶意图」判据（≈L990-1029，非零 angle/throttle、模式/按钮/car_mode 变化）补「非零 brake」；其余原样转发。

### 4. 车端 — 桥与模板（修改）
- `donkeycar/parts/drive_api_bridge.py`：`_handle_message` 解析 `brake`（`msg.get("brake", 0.0)`，clamp 0..1，缺省归 0 防漂移 AUTO 期间残留）；`run_threaded` 元组增加 `user/brake` 输出（注意与 outputs 列表同步扩一元）。
- `donkeycar/templates/complete.py`：L873 桥 `outputs` 增加 `'user/brake'`；L956 模拟器 `inputs` 的 `'brake'` 改读 `'user/brake'`（位置序不变，`DonkeyGymEnv.run_threaded` 第 3 参即 brake；无写入时 None→0.0 已有兜底）。真车执行器路径不动（brake 仅作用于模拟器，符合需求范围）。
- `donkeycar/tests/test_drive_api_bridge.py`：适配元组长度 + brake 用例。

### 5. GymDonkeyCar 配套修复（一行）
- `gym_donkeycar/envs/donkey_sim.py` `take_action`（≈L585-588）：`self.send_control(action[0], action[1])` → 转发第 3 元素：`self.send_control(action[0], action[1], float(action[2]) if len(action) > 2 else 0.0)`（`send_control` 签名本就带 `brake=0.0`，只是此前被丢弃）。

### 6. 测试（Vitest + pytest）
- 新建 `lib/wheelSimMapping.test.ts`（踏板 center=-1 重映射、按钮索引、merge 兼容）
- 新建 `hooks/useWheelSimDrive.test.tsx`（enabled 门控、连接检测/断连清零、三轴映射、按钮边沿、padId 优先、每帧心跳）
- 新建 `components/drive/WheelSimPanel.test.tsx`（渲染、旋转绑定、踏板条、按钮捕获流、配置写回 store）
- 修改 `components/drive/InputSourceSelector.test.tsx`（wheel-sim 选项与禁用门控）
- 后端：`web_ui/backend/tests/test_drive.py` 增补 brake 转发/仲裁用例

## 验证

1. **前端单测**：`cd web_ui/frontend && npm test`（全绿，含新增用例）；`npm run build` 无类型错误。
2. **后端单测**：`python -m pytest web_ui/backend/tests/test_drive.py donkeycar/tests/test_drive_api_bridge.py`（全绿）。
3. **端到端（手动，模拟器）**：`donkey drive` 起模拟器+Web UI → 驾驶台打开虚拟摇杆窗口 → 输入源选「方向盘模拟器」→ 校准三轴与按钮：
   - 方向盘转动 → 盘面旋转 + 模拟器车辆转向；油门踏板 → 加速；刹车踏板 → 模拟器车辆刹停（hand brake，不再倒车）
   - B1 录制开/关、B2 就近复位、B3 手动/半自动/全自动循环、B4 急停（油门 0+刹车满锁存，再按解除）
   - 断开方向盘 → 输出归零（无冻结油门）；切回摇杆/键盘源功能不受影响（回归）
4. **注意**：若运行环境的 `gym_donkeycar` 来自 PyPI 而非本地检出，需 `pip install -e C:\Dev\DKC\GymDonkeyCar`（或等效）让 take_action 修复生效后再做步骤 3。
