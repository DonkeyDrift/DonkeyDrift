# Web 驾驶控制台 - 用户使用文档

## 概述

Web 驾驶控制台是 Donkeycar 新一代统一 Web UI 的核心模块，将原有的 Tornado 独立驾驶页面整合到 FastAPI + React 架构中。你可以在同一个网页上完成**数据录制 → 模型训练 → 实车驾驶 → 参数校准**全流程操作，不再需要切换端口和页面。

## 快速开始

### 1. 一键启动（本机场景，推荐）

`donkey drive` 一条命令同时拉起 Web UI 前后端与本机 `manage.py drive`，并自动注入 `DRIVE_API_SERVER_URL`，车端 `DriveApiBridge` 以 `role=car` 连回 `ws://127.0.0.1:8000/api/drive/ws`：

```bash
donkey createcar --path ~/mycar --template complete    # 首次创建车目录
cd ~/mycar
donkey drive --path /home/user/projects/DonkeyDrift/web_ui --car ~/mycar
```

可选参数：`--model ./models/mypilot.h5`（指定推理模型）、`--type linear`、`--js`（物理摇杆）、`--open`（自动打开浏览器）、`--backend-port`/`--frontend-port`（端口）。

启动后浏览器访问 `http://localhost:5188/#/drive`（dev 模式由 Vite 在 5188 提供 SPA；Ctrl+C 同时停止前端、后端与车辆进程）。

### 2. 单独启动 Web UI 与车端

若需分开运行（例如调试）：

```bash
# 终端 1：Web UI（后端 8000 + 前端 5188）
donkey web --path /home/user/projects/DonkeyDrift/web_ui

# 终端 2：车端（自动连本机 8000）
cd ~/mycar
python manage.py drive
```

模板默认 `DRIVE_API_SERVER_URL` 为 `ws://127.0.0.1:8000/api/drive/ws`，无需手动配置。

### 3. 远程场景（车与 Web UI 不同机）

车端在 `myconfig.py` 中显式指向 Web UI 主机：

```python
DRIVE_API_SERVER_URL = "ws://192.168.1.100:8000/api/drive/ws"
```

或通过环境变量 `DRIVE_API_SERVER_URL=... python manage.py drive` 注入。Web UI 后端需监听 `0.0.0.0`（默认）并放行 8000 端口。

### 视频配置（可选）

Drive 页面视频配置在 `myconfig.py` 中调整。60FPS 验收路径使用 WebRTC，MJPEG 仅作为降级：

```python
DRIVE_VIDEO_TRANSPORT = "webrtc"
DRIVE_VIDEO_WIDTH = 320
DRIVE_VIDEO_HEIGHT = 240
DRIVE_VIDEO_FPS = 60
DRIVE_WEBRTC_ENABLED = True
```

---

## 页面导航

顶部导航栏包含以下主要入口：

| 入口 | 功能 |
|------|------|
| **Tub Manager** | Tub 数据浏览、编辑、删除 |
| **Trainer** | 模型训练（本地/在线）、模型管理 |
| **Drive** | 实车驾驶控制台 |

---

## 驾驶控制台功能详解

### 页面布局

```
┌────────────────────────────────────────────────────────────────┐
│  输入源切换 │ 驾驶模式 │ 当前模型 │ 录制按钮 │ 已录制条数       │
├──────────────────────────┬─────────────────────────────────────┤
│                          │  虚拟摇杆                           │
│  摄像头实时画面           │  转向/油门指示条                    │
│  (WebRTC 优先，MJPEG 降级)│  可编程按钮 (W1-W5)                 │
│                          │  控制参数折叠面板                    │
├──────────────────────────┴─────────────────────────────────────┤
└────────────────────────────────────────────────────────────────┘
```

### 控制方式

通过顶部「输入源切换」按钮选择，同一时刻只有一种输入源生效：

#### 虚拟摇杆（默认）
- 点击/拖拽蓝色圆球控制转向和油门
- 横向：左负右正 → 转向
- 纵向：上正下负 → 油门（向前推加速）
- 松手自动回中归零

#### 键盘（IKJL）
- `I` 加速前进（按住加速，松开自动减速）
- `K` 刹车/倒车（按住减速/倒车，松开自动归零）
- `J` 左转（按住左转，松开自动回中）
- `L` 右转（按住右转，松开自动回中）

#### 游戏手柄
- 连接 USB/蓝牙手柄后自动检测，输入源按钮显示绿色小点
- 左摇杆横向 → 转向，纵向 → 油门
- 内置死区过滤，消除摇杆漂移

#### 方向盘模拟器
- 适用于「方向盘 + 油门/刹车踏板」模拟器设备（浏览器直接识别为 HID 游戏手柄）
- 方向盘转动 → 转向；油门踏板 → 加速；刹车踏板 → RC 扳机语义（从油门中扣除：踩下减速，踩住不放会倒车，与键盘 `K` 一致）
- 4 个功能按钮：B1 录制开关 / B2 复位小车 / B3 切换驾驶模式 / B4 急停（油门归零锁存，模拟器上另有手刹保持刹停，再按解除）
- 面板自带盘面/踏板实时显示与轴、按钮校准（按下方向盘按钮即可捕获绑定）

#### 设备陀螺仪
- 适用于带陀螺仪的手机/平板
- 横屏握持，左右倾斜控转向，前后俯仰控油门
- iOS 设备首次使用需授权运动权限

### 快捷键

| 按键 | 功能 |
|------|------|
| `I` | 加速前进 |
| `K` | 刹车/倒车 |
| `J` | 左转 |
| `L` | 右转 |
| `R` | 切换录制 |
| `M` | 循环切换驾驶模式 |
| `U` | 切换到人工模式 |
| `S` | 切换到 AI 转向模式 |
| `A` | 切换到全自动模式 |

### 驾驶模式

| 模式 | 说明 |
|------|------|
| **手动** | 完全由用户控制转向和油门 |
| **半自动** | AI 控制转向，用户控制油门 |
| **全自动** | AI 同时控制转向和油门 |

### 录制功能

- 点击顶部「录制」按钮或按 `R` 键切换录制状态
- 录制中按钮变红并显示实时时长（分:秒）
- 录制按钮右侧实时显示已录制条数

### 视频链路与 60FPS 状态

Drive 页面优先使用 WebRTC 点对点视频链路；FastAPI 后端只负责信令协调，媒体帧不经过后端转发。页面右上角会显示：

- `FPS`：浏览器实际展示帧率。
- `P95`：浏览器展示帧间隔 95 分位，越低越稳定。
- `源`：车端 `cam/image_array` 的真实新帧输入速率。
- `发`：车端 WebRTC track 输出新帧速率。

60FPS 验收建议在同一局域网、320×240 下连续运行 2 分钟：浏览器平均 FPS ≥ 58，P95 帧间隔 ≤ 25ms，断流恢复 ≤ 3 秒。若页面显示 `MJPEG 降级` 或 `非 60FPS 验收路径`，说明当前不在 WebRTC 60FPS 验收链路中。

### WebRTC TURN 配置

在 WSL、VPN、虚拟网卡或跨网段场景中，WebRTC host candidate 可能无法直连。此时可部署 Windows 原生 coturn 或等价 TURN 服务，并给前端和车端配置同一组 ICE servers。

前端配置（修改后需要重启 Vite dev server 或重新构建）：

```bash
export VITE_DRIVE_WEBRTC_ICE_SERVERS='[{"urls":["turn:192.168.3.96:3478?transport=udp"],"username":"donkey","credential":"donkey-turn-secret"}]'
```

车端配置（环境变量优先于 `myconfig.py`）：

```bash
export DRIVE_WEBRTC_ICE_SERVERS='[{"urls":["turn:192.168.3.96:3478?transport=udp"],"username":"donkey","credential":"donkey-turn-secret"}]'
```

也可以写入 `myconfig.py`：

```python
DRIVE_WEBRTC_ICE_SERVERS = [
    {
        "urls": ["turn:192.168.3.96:3478?transport=udp"],
        "username": "donkey",
        "credential": "donkey-turn-secret",
    }
]
```

Windows 防火墙至少需要放行：

| 端口 | 协议 | 用途 |
|------|------|------|
| 3478 | UDP/TCP | TURN 控制 |
| 49160-49200 | UDP | TURN relay 媒体转发 |

配置成功后，`/api/drive/webrtc/stats` 中 `ice_connection_state` 应变为 `connected` 或 `completed`，且 `sent_fps`、`browser_fps` 应大于 0。若 TURN 不可达，页面会继续使用 MJPEG 降级画面。

### 控制链路

Drive 页面在 WebSocket 已连接时会以 60Hz 持续发送完整控制状态，包括转向、油门、驾驶模式和录制状态。即使转向和油门为 0，也会持续发送当前控制状态，避免视频链路重连时影响控制输出。

### 可编程按钮

5 个按钮（W1-W5）目前仅作展示，暂不下发控制指令。

### 控制参数面板

点击右侧「控制参数」折叠面板展开，包含两组参数：

**PID 平滑参数**（影响键盘输入手感）

| 参数 | 范围 | 默认值 | 说明 |
|------|------|--------|------|
| 比例系数 Kp | 0 - 3 | 0.8 | 响应强度 |
| 积分系数 Ki | 0 - 1 | 0.0 | 累积误差修正 |
| 微分系数 Kd | 0 - 0.1 | 0.05 | 抑制振荡 |

**响应速率参数**

| 参数 | 范围 | 默认值 | 说明 |
|------|------|--------|------|
| 回中速度 | 0 - 2 | 0.35 | 松开按键后自动回正的速度 |
| 转向角速度 | 0 - 3 | 1.2 | 按住转向键时每秒增长的角度量 |
| 加速度变化率 | 0 - 3 | 1.0 | 油门上升斜率 |
| 刹车变化率 | 0 - 3 | 1.2 | 油门下降斜率 |

**参数管理**
- 参数变更后 500ms 自动保存到本地和服务器
- 点击「重置默认」恢复出厂值
- 点击「导出」下载为 JSON 文件
- 点击「导入」从 JSON 文件加载参数

---

## 校准

Web UI 已不再提供校准页面；舵机与电调 PWM 校准统一在 ESP32 的 Drifter Console（Web Console）中完成，单针 PWM 标定也可使用 `donkey calibrate --channel <通道>` CLI。

---

## 模型管理联动

在 Trainer 页面的 Trained Models 列表中，每个模型行右侧有以下操作按钮：

| 按钮 | 功能 |
|------|------|
| ⬇ 下载 | 将 .tflite 模型文件下载到本地 |
| ➤ 加载到车 | 选定该模型并请车端运行期热加载（无需重启，加载完切全自动即可推理） |
| 📋 复制路径 | 复制模型文件绝对路径到剪贴板 |
| 🗑 删除 | 删除模型及其关联的预览图和元数据 |

点击「加载到车」后，前端把模型路径发给后端，后端经 WebSocket 通知车端**运行期热加载**——车端常驻的 `PilotHolder` 会原子替换推理模型，**无需重启车端进程**。加载期间模型选择框禁用并显示「正在加载模型…」，完成后显示「模型已热加载」，切换到 AI 转向或全自动模式即可推理。模型选择同时会持久化（车端工作目录下的 `selected_model.json`，如 `~/mycar/`）；车端离线或旧版车端不支持热加载时，回退提示「模型已记录，需重启车端后生效」。

---

## 局域网主机训练（Lan Host）

> **术语约定（以车上操作视角为准，2026-09-04 定稿）**：Trainer 页面三档训练目标中，「本机」（Local Host）指手边这台运行 Web UI 的车端电脑；「局域网主机」（Lan Host）指通过 SSH 连接的远程开发电脑；「云端」（Cloud）指云服务器。内部枚举与 API 路径沿用 `local` / `mypc` / `online`，仅显示名称按上述约定。

Trainer 页面的「局域网主机」模式把另一台通过 SSH 连接的开发电脑当作训练机：后端通过 SSH 回连到这台电脑，上传 tub 数据、执行训练、再下载回模型。首次使用前需要做一次准备，页面上的「环境检测」按钮会帮你一键诊断。

### 首次使用准备

1. 在目标电脑上安装并启动 SSH 服务，并确认防火墙放行 22 端口。
   - **macOS**：系统设置 → 通用 → 共享 → 远程登录
   - **Linux**：安装并启动 `openssh-server`
   - **Windows**：设置 → 应用 → 可选功能 → 安装「OpenSSH 服务器」
2. 在目标电脑上安装 Python 3 与 donkeycar 训练环境（`pip install donkeycar`）。
3. 在 Trainer 页面填写该电脑的 `host / user / password`，点击「检测环境」。

检测项包括 SSH 连通性、操作系统、Python 解释器、`donkeycar` 包与 `donkey` 命令。任何一项失败，页面都会给出对应的修复提示；检测到的 Python 路径可一键回填到表单。

### 平台说明

| 平台 | 支持方式 | 说明 |
|------|---------|------|
| **Linux** | 原生 SSH | 开箱即用 |
| **macOS** | 原生 SSH | 自动探测 Python，常见路径如 `/opt/homebrew/bin/python3`、`/usr/local/bin/python3` |
| **Windows** | 推荐 WSL | 训练管线使用 POSIX 命令（`tar` / `cd` / bash），原生 cmd 下不兼容；请在 WSL 内安装 donkeycar 并开启 WSL 的 SSH |

`python_path` 留空时，「环境检测」会按 `python3`、`python`、`~/miniconda3/envs/donkey/bin/python`、`/opt/homebrew/bin/python3` 等常见顺序自动探测；也可以手动填写绝对路径。

### 连接失败 / 缺依赖时

不要只看训练 job 失败——先点「环境检测」拿到可操作的提示。最常见的两类问题是：

- **SSH 连不上**：目标电脑 SSH 未开启、端口被防火墙拦截，或 `host/user/password` 填错。
- **Python 可用但缺 donkeycar**：在目标电脑执行 `pip install donkeycar` 后重试。

---

## API 接口一览

所有驾驶相关接口挂载在 `/api/drive` 前缀下：

| 方法 | 路径 | 说明 |
|------|------|------|
| `WS` | `/ws?role=car` | 车端 WebSocket 连接 |
| `WS` | `/ws?role=client` | 浏览器 WebSocket 连接 |
| `POST` | `/webrtc/session` | 创建 WebRTC 视频会话 |
| `POST` | `/webrtc/offer` | 浏览器 offer 转发给车端 |
| `POST` | `/webrtc/answer` | 车端 answer 转发给浏览器 |
| `POST` | `/webrtc/ice` | WebRTC ICE candidate 双向转发 |
| `GET` | `/webrtc/stats` | WebRTC 视频链路统计 |
| `GET` | `/video` | MJPEG 降级视频流 |
| `GET` | `/params` | 加载驾驶参数 |
| `POST` | `/params` | 保存驾驶参数 |
| `POST` | `/load_model` | 下发模型加载指令 |

### WebSocket 消息协议

**浏览器 → 服务端（控制指令）**

```json
{ "angle": 0.5, "throttle": 0.3 }
{ "drive_mode": "local_angle" }
{ "recording": true }
{ "buttons": { "w1": true } }
```

**服务端 → 浏览器（状态推送）**

```json
{ "type": "car_connection", "online": true }
{ "type": "car_state", "drive_mode": "user", "recording": false, "num_records": 0 }
```

**服务端 ↔ 车端/浏览器（WebRTC 信令）**

```json
{ "type": "webrtc_signal", "signal_type": "offer", "session_id": "...", "sdp": "..." }
{ "type": "webrtc_signal", "signal_type": "answer", "session_id": "...", "sdp": "..." }
{ "type": "webrtc_signal", "signal_type": "ice", "session_id": "...", "candidate": { "candidate": "..." } }
```

**车端 → 服务端（MJPEG 降级帧推送）**

```json
{ "type": "frame", "data": "<base64 jpeg>" }
```

---

## 常见问题

### Q: 页面显示「车端离线」？
1. 确认 Web UI 后端正在运行（`donkey web` 或 `donkey drive`）
2. 确认车端 `DRIVE_API_SERVER_URL` 指向正确的 Web UI 主机和端口（本机默认 `ws://127.0.0.1:8000/api/drive/ws`）
3. 远程场景确认车端和电脑在同一局域网，防火墙未屏蔽 8000 端口

### Q: 摄像头画面不显示？
1. 确认车端 Part 正确传入 `cam/image_array`
2. 确认车端 `DriveApiBridge` 已以 `role=car` 连上后端 WebSocket
3. 检查浏览器控制台是否有 WebSocket 连接错误
4. 若 WebRTC 无法建立，页面会降级到 MJPEG；此时不应作为 60FPS 验收结果

### Q: FPS 达不到 60？
1. 先看页面中的 `源` FPS；如果源 FPS 低于 58，说明 Vehicle 主循环或摄像头没有提供足够新帧
2. 如果源 FPS 正常但浏览器 FPS 低，检查网络、浏览器解码和 WebRTC 连接状态
3. 确认分辨率为 320×240，且车端、后端、浏览器在同一局域网
4. 确认页面没有显示 `MJPEG 降级` 或 `非 60FPS 验收路径`

### Q: 控制无响应？
1. 检查输入源是否选中了正确的模式（如手柄未连接时选了手柄）
2. 确认车端在线（驾驶模式/当前模型等控件未置灰）
3. 键盘控制只在页面获得焦点时生效，点击页面任意位置获取焦点

### Q: 如何回退到原有 Tornado 控制台？
旧版 `LocalWebController`（Tornado，端口 8887）已移除，不再支持回退。驾驶控制统一走新 Web UI。如需独立标定单针 PWM，使用 `donkey calibrate --channel <通道>` CLI。

---

## 文件结构

```
web_ui/
├── backend/
│   └── routers/
│       └── drive.py          # 驾驶 API（WebSocket/MJPEG/参数）
└── frontend/
    └── src/
        ├── pages/
        │   └── DrivePage.tsx      # 驾驶控制台页面
        ├── components/drive/
        │   ├── VideoStream.tsx      # MJPEG 视频流
        │   ├── VirtualJoystick.tsx  # 虚拟摇杆
        │   ├── ControlBars.tsx      # 转向/油门指示条
        │   ├── DriveModeSelector.tsx # 驾驶模式切换
        │   ├── InputSourceSelector.tsx # 输入源切换
        │   ├── ModelSelector.tsx    # 当前模型选择
        │   ├── ProgrammableButtons.tsx # 可编程按钮（展示用）
        │   └── ParameterPanel.tsx    # 控制参数面板
        ├── hooks/
        │   ├── useDriveWebsocket.ts  # WebSocket 连接管理
        │   ├── useKeyboardDrive.ts   # 键盘输入
        │   ├── useGamepadDrive.ts    # 手柄输入
        │   ├── useGyroDrive.ts       # 陀螺仪输入
        │   └── useDriveHotkeys.ts    # 驾驶快捷键
        └── store/
            └── useDriveStore.ts      # 驾驶参数状态管理

donkeycar/parts/
└── drive_api_bridge.py       # 车端 WebSocket 桥接 Part
```
