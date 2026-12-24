## 2026-12-24 (361)

- fix(controller,script): 修复 pygame PS4 方向键索引错位/丢失与 `convert_to_tflite.py` docopt 短选项 `KeyError`（Issue #766）
  - `scripts/convert_to_tflite.py`：`args['-o'] or args['--overwrite']` 中 `args['-o']` 在 docopt 里不是合法键（配对 `-o --overwrite` 只以长名 `'--overwrite'` 为键），导致每次运行必抛 `KeyError: '-o'`：改为 `overwrite = args['--overwrite']`。测试用真实 `runpy` + `docopt` 覆盖默认跳过已存在 `.tflite`、`-o`/`--overwrite` 均执行转换。
  - `donkeycar/parts/controller.py`：`PyGameJoystick.poll` 方向键槽位从 `get_numbuttons()` 起算，但 `PyGamePS4Joystick.button_names` 把方向键写死 `14..17`，且未识别索引时 `continue` 跳过了循环末尾的 `iBtn += 1` 导致同一索引反复检查（实测 `numbuttons=16` 按 LEFT 报 `dpad_down`、UP/DOWN 丢失；`numbuttons=18` 四向全丢）。改为 `enumerate` 计算 `iBtn = hat_base + offset` 消除 `continue` 跳增量问题；`PyGamePS4Joystick.button_names` 移除写死 `14..17` 键，改为按实际 `get_numbuttons()`/`get_numhats()` 把首帽 4 个虚拟槽位映射到 `dpad_left/right/down/up`（键名不变，`button_states` 长度 `numbuttons + numhats*4` 恰好覆盖）。参数化测试覆盖 `numbuttons ∈ {14,16,18}` 的按下/松开/换向以及不与物理按钮槽位冲突。
  - 仅改 `donkeycar/parts/controller.py`、`scripts/convert_to_tflite.py`、测试与本文件，不涉及 `web_ui/` 或浏览器可见后端，无需部署 Web 实例。

## 2026-12-24 (360)

- fix(cli,templates,datastore): 修复 tubhist 缺 `--config`、basic RC 误用 `RCReceiver`、TubHandler 缺目录守卫与 square 循环参数（Issue #761）
  - `base.py` `ShowHistogram.parse_args` 补 `--config`（默认 `./config.py`，与其他命令一致）：此前 `donkey tubhist` 在 `run` 中访问未注册的 `args.config` 必抛 `AttributeError`（已实测复现）。补回归测试覆盖默认/指定配置、有效配置进入 `show_histogram`、缺配置优雅返回。
  - `basic.py` `USE_RC` 与 `calibrate` 迁移到当前 `RCReceiver(cfg)`（`run(mode, recording)` 返回 `(steering, throttle, mode, is_action)`）：原先 6 处误传引脚号及不存在的 `invert/jitter/no_action` 参数并按 2 键 `outputs` 拆分 4 元组（把 `signals[1]` 错写到 `*_on`）；现改为单个 `RCReceiver(cfg)` 正确 4 输出接 `user/angle`/`user/throttle`/`user/mode`/`recording`，`drive` 中注册在 web `ctr` 之后避免被覆盖，并给 `tub_wiper` 加 `tub_writer` 存在保护；`cfg_basic.py` 补齐所需 6 个 `PIGPIO_*` 默认值。测试以假 `RCReceiver` 跑通 `basic.drive(USE_RC=True)` 与 `basic.calibrate`。
  - `datastore.py` `TubHandler.get_tub_list` 在目录不存在时返回 `[]`（原 `next(os.walk(path))` 抛裸 `StopIteration` 使 `new_tub_writer` 无法为全新 `DATA_PATH` 建 tub）；补不存在目录 `get_tub_list`/`next_tub_number`/`create_tub_path`/`new_tub_writer` 实测测试。
  - `square.py` `V.start` 改为 `rate_hz=getattr(cfg, 'DRIVE_LOOP_HZ', 50)`、`max_loop_count=getattr(cfg, 'MAX_LOOPS', None)`：原硬编码 `50`/`10000` 忽略 `cfg`，行驶 200 秒即强制停车。测试验证传入 `cfg` 指定值及 `MAX_LOOPS=None` 不被改写。
  - 验证：本机串行目标回归全过（本批与 #760 合并后实测）；仅改 `donkeycar/` 与测试，不涉及 Web 前端或浏览器可见后端，无需部署 Web 实例。

## 2026-12-24 (359)

- fix(core,templates): 修复训练器异常掩盖、路径/编码器构造、mock/ServoBlaster/Arduino 链路与增强预览（Issue #753、#755、#759）
  - `train_online.py` `OnlineTrainer.run` 异常分支 `RuntimeError(reason)` 使用未定义变量（ruff F821），改抛 `NameError` 掩盖原始错误：改为 `raise RuntimeError(str(e)) from e`，保留原始异常与 `__cause__`。
  - `path.py` `RosPath.__init__` `super().__init__(self, min_dist)` 多传参数导致实例化必 `TypeError`：改为 `super().__init__(min_dist)`，`save`/`load` 用 `with` 管理文件句柄。
  - `encoder.py` `AStarSpeed` 调用无参 `TeensyRCin(0)` 必 `TypeError`：改为 `TeensyRCin()`；并修复 `teensy.py` `TeensyRCin.__init__` 直接访问未导入的 `dk.parts.actuator`（Issue #759，全新进程单独使用必 `AttributeError`）改为局部显式 `from donkeycar.parts.actuator import Teensy`。
  - `path_follow.py` `Sombrero` 导入从不存在的 `donkeydrifter.utils` 改为 `donkeydrifter.parts.sombrero`。
  - `CONTROLLER_TYPE == 'mock'` 链路：`parts/controller.py` 新增用户输入 `MockController`（固定 `steering`/`throttle`，`run_threaded`/`run` 输出 `(steering, throttle, mode or 'user', bool(recording))`，含空 `update`/`shutdown`，不继承 `JoystickController`）；`complete.py` 外层控制器条件纳入 `CONTROLLER_TYPE == 'mock'`，`MOCK_JOYSTICK_*` 用 `getattr` 兜底，`frame_buffer` 访问加 `hasattr` 保护；`cfg_complete.py` 补 `MOCK_JOYSTICK_STEERING`/`MOCK_JOYSTICK_THROTTLE` 默认值与 `mock` 注释。
  - `SERVO_HBRIDGE_PWM` 分支移除对已删 `Mini_HBridge_DC_Motor_PWM` 的引用，电机改用 `L298N_HBridge_2pin(pins.pwm_pin_by_id(...))`（int 引脚按 `RPI_GPIO.BOARD.<n>` 解析并兼容字符串 pin id）；`cfg_complete.py` 该段独立为 `SERVO_HBRIDGE_PWM` dict（ServoBlaster 引脚 `STEERING_PIN=12`、100~200 量程脉宽 200/100），不再覆盖全局 `STEERING_CHANNEL` 的 1，代码对旧平铺键保留 `getattr` 回退。
  - `arduino_drive` / `calibrate --arduino` 迁移到 ESP32 串口 `Arduino(cfg)` 链路：`Arduino` 新增 `set_pulse(channel, pulse)`（0 转向/1 油门，钳制 [-100,100]，在 `ard_lock` 下按固件 `throttle:steering\n` 格式写串口）；`calibrate --arduino` 先校验 `--channel` 再加载配置/开串口，循环调用 `set_pulse`，退出（`q`/Ctrl+C/异常）`finally` 写中性 `0:0\n` 并关闭本次串口；`arduino_drive.py` 改用 `get_js_controller` + `Arduino`/`ArdPWMSteering`/`ArdPWMThrottle` + ×100 缩放与 `complete.py` 一致的 `V.add` 接线，`cfg_arduino_drive.py` 同步串口与 `-100..100` 量程默认键。
  - `scripts/preview_augumentations.py` 移除已删 `Augmentations.crop/trapezoidal_mask` 引用，按当前 `ImageAugmentation`（`BRIGHTNESS`/`BLUR`）重写，模块 import 无副作用，支持 `--config`/`--camera`/`--image`，资源释放放入 `finally`。
  - 测试：更新 `tests/test_template_management_audit.py` 旧 Arduino 断言为新契约；新增 `donkeycar/tests/test_encoder.py`、`tests/test_template_runtime_fixes.py`，扩充 `test_actuator.py`、`test_controller.py`、`test_path.py`、`test_online_trainer_training_exit.py`。相关目标集 99 passed / 2 skipped 与 5 passed / 1 skipped 全部通过；修改文件 ruff F821 全过（本批代码仅改 `donkeycar/`、`scripts/` 与测试，不涉及 Web 前端/浏览器可见后端，无需重启 Web 实例）。

## 2026-12-24 (358)

- fix(deps): `setup.cfg` 为 `aiortc` 增加版本范围 `>=1.15,<1.17`，解锁被上游 1.18.0 破坏的 CI（Issue #762）
  - 起因：`aiortc 1.18.0`（2026-12-21 发布）改变 `Vp8Encoder._packetize` 签名并移除 `target_bitrate` setter；`setup.cfg` 裸写 `aiortc`，CI `pip install ".[dev]"` 新装 1.18.0 后全量 pytest 固定出现 4 个 `test_webrtc_encoder*` 失败（`test_webrtc_encoder.py` 3 个 `TypeError` + `test_webrtc_encoder_upstream_contract.py` 1 个契约断言失败），所有 PR 的 `linux-validation` 被卡红。
  - 修复：`install_requires` 改为 `aiortc>=1.15,<1.17`，同时覆盖 `requirements-lock.txt` 锁定的 `1.15.0` 与本地 `.venv` 实测全过的 `1.16.0`，无需重生成 lock；CI 先装 `.[dev]` 再装后端未锁版本 `aiortc` 的 requirements（无 `--upgrade`，已满足不改写），无需改 `web_ui/`。
  - 测试：`test_project_metadata.py` 新增 `test_aiortc_requirement_pins_upper_bound_compatible_with_lock`；本地 `aiortc 1.16.0` 下 `test_webrtc_encoder.py`、`test_webrtc_encoder_upstream_contract.py`、`test_project_metadata.py` 全部通过。仅改依赖声明与元数据测试，无需 Web 部署。

## 2026-12-14 (357)

- fix(trainer): 悬停 loss 曲线 fixed 预览 Portal 到 body，修正被 section 包含块整体偏移 (+92, +93) 的问题（Issue #749）
  - #748 部署后车端 8005 真实 hover 复测：`style.left/top` 算得正确（456/453 = 卡片左缘 728 − 272 / 卡片顶），但 `getBoundingClientRect` 是 (548, 546)，预览右缘压进卡片约 80px。
  - 根因：FlowPage 每个 `<section>` 带内联 `content-visibility: auto`（省渲染），它施加 layout containment，**成为 `position: fixed` 后代的包含块**；预览 DOM 在卡片子树内，`left/top` 被解释成相对 section 原点 (92, 93)。扫描 transform/filter/contain/will-change 都查不到，`offsetParent` 指向该 section 才定位到。
  - 修正：fixed 预览改用 `createPortal(…, document.body)` 渲染，脱离 section；inline 回退保持原位。
  - 测试：`ModelsList.test.tsx` 新增 1 例（伪造成宽屏几何 → fixed 预览的 `parentElement === document.body`、不在卡片内、left/top 数值正确）；前端全量 67 文件 563 例、`tsc` 与生产构建通过；车端 8005 真实 hover 复测 `style.left === rect.left`、`style.top === rect.top`。

## 2026-12-14 (356)

- fix(trainer): 悬停 loss 曲线落位修正——左栏障碍按内容底边判定，inline 回退改到列表下方消除闪烁死循环（Issue #746）
  - #747 部署后真机（Chrome 1440×900）复测发现预览根本不出现：在页面里直接调用行的 `onMouseEnter` 并用 MutationObserver 记录，看到「预览插入 → 6ms 后移除 → 再触发 mouseenter」每 317ms 一次的循环。
  - 根因 1：左栏是 grid item，`align-items: stretch` 把容器盒拉到与右栏同高（bottom 664），但其内容（高级选项折叠面板）只到 302；原实现拿容器盒底边当障碍物，永远判成「左侧被占满」，全部退回 inline。
  - 根因 2：inline 预览放在列表**上方**，插入后列表整体下移，行离开光标触发 `onMouseLeave` → 预览移除 → 行回到光标下再触发 `onMouseEnter` → 死循环闪烁。
  - 修正：新增 `leftColumnObstacleBottom()` 取左栏子元素的最低底边（无子元素才回退容器盒）；inline 预览改渲染在列表**下方**（行位置不变，卡片向下长高，不遮挡）。
  - 测试：`ModelsList.test.tsx` 新增 2 例（拉伸容器但内容只到上方 → 仍钉左侧；inline 预览在列表之后的文档顺序），场景 2 改为通过子元素表达左栏展开；前端全量 67 文件 562 例、`tsc` 与生产构建通过；车端 8005 真实 hover 复测见下。

## 2026-12-14 (355)

- fix(trainer): 已训练模型悬停 loss 曲线不再跟随光标飘动，钉在卡片左侧空白处（Issue #746）
  - 起因：悬停预览用 `onMouseMove` 把坐标实时更新为「光标 + 偏移」，飘来飘去并遮挡下方行与相邻区域。
  - `ModelsList.tsx`：删除跟随逻辑，悬停 300ms 后只按卡片几何算一次位置（`computeHoverPlacement`）：优先钉在「已训练模型」卡片左侧（`卡片左缘 - 260 - 12`），训练页左栏（`[data-trainer-grid]` 首子元素）在该纵向范围有内容时下移到其底部以下；左侧空间不足（窄屏单列）、左栏展开占满或卡片太矮时，退回卡片内、列表上方渲染（推开列表，不遮挡）。页面滚动 / 窗口尺寸变化即隐藏。`TrainerPage.tsx` 两栏 grid 加 `data-trainer-grid`。点击 loss 徽章打开全屏 modal 的行为不变。
  - 测试：`ModelsList.test.tsx` 新增 4 例（宽屏钉左侧 / 左栏侵入时下移 / 两种退回 inline 场景 / 滚动即隐藏）并在原悬停用例中断言「移动光标位置不变」；前端全量 67 文件 560 例、`tsc -b --noEmit` 与生产构建通过。

## 2026-12-14 (354)

- fix(trainer): 已训练模型 / 竞技场模型列表按修改时间倒序，新训练的模型排最上（Issue #744）
  - 起因：12-13 22:33 车端训练出的 `pilot_1797167842841.tflite` 在「已训练模型」里"找不到"。模型实际已保存到 `/home/dkc/projects/mycar/models/`，接口也能返回，只是列表按文件名字母序（`sorted(os.listdir)`）把 `pilot_…` 排在第 4 行，用户截图里列表在可视区底边被截断，只露出 3 个旧模型。
  - `routers/trainer.py list_models` 与 `routers/arena.py list_models`（竞技场「扫描模型」）：返回前按 `modified` 倒序，覆盖文件、`.savedmodel` 目录与子目录 `.aidem` 三类条目；前端不二次排序，Drive 页模型选择器同步受益。
  - 测试：`test_trainer_models.py` 新增 1 例（三类条目字母序与时间序相反时按时间倒序）、`test_arena.py` 新增 1 例；后端全量 834 passed / 5 skipped。

## 2026-12-14 (353)

- fix(trainer): 训练进度条不准确——已完成仍停在 22%、刚开始就走一截、验证行回退、torch epoch 不识别（Issue #740）
  - 根因（两条解析路径 `trainer_engine._parse_line`（车端）与 `web_online_trainer._parse_training_output_web`（本机/云端）同病）：(a) 成功收尾只改 status 不改进度，终态 `status` SSE 不带 progress → 「已完成 22%」；(b) 无步数的行用残留 step 重算百分比，`val_loss:` 被 `loss:` 正则命中当作训练 loss；(c) 每个 epoch 末尾的验证进度条（带 val_loss）步数是验证集比例，用它重算会让进度条从 50% 回退到 25%、步数从 437/437 跳回 1/50；(d) torch 回退打印小写 `epoch 1/100` 不被 `Epoch (\d+)` 识别，百分比永远 0%。
  - 解析器统一规则：epoch 正则 `(?i)\bepoch` 大小写不敏感；只有**训练**进度条行（带步数、不带 val_loss）按 `(ce-1)/te + (cs/ts)/te` 推进百分比并更新步数；验证行只刷 loss；无步数行不重算；torch 行按已完成 epoch 数估算。loss 只取独立 `loss:` 键（`(?<![a-z_])` 排除 `val_loss`）。
  - 收尾归位：`run_local` / `_pump_thread_queue` 成功时 `global_percent=100`、当前轮步数归位（保留真实 `current_epoch` 不伪造早停轮数），终态 `status` 消息附带最终 `progress`；`web_online_trainer` 检测到 `Finished training` 补发 100% 事件；loss-only 进度事件沿用上次步数与 loss，不再把前端打回「正在初始化」。
  - 前端：`useTrainingJob` 终态 `completed` 强制 100%（后端附带 / 旧后端兜底），`progress` 事件 `loss:null` 沿用上次值；`ProgressPanel` completed 显示 100%，去掉 2% 最小宽度（0% 时条宽 0，避免「刚开始就走了一截」）。
  - 全系统盘点：`SimCollectCard`（step/total 真实计数）与 `NpuConvertModal`（`[k/5]` 阶段进度）准确无需改；`FlowPage`/`TubEditor` 的 progress 是滚动指示器。
  - 测试：后端新增 `test_trainer_progress.py` 13 例、`test_web_online_trainer_progress.py` 补 6 例；前端 `ProgressPanel.test.tsx` 补 3 例、`useTrainingJob.test.ts` 补 4 例；后端全量 832 passed、前端全量 67 文件 553 例、tsc 与生产构建通过。

- fix(webui): 全站鼠标点击按钮后残留蓝色外圈焦点框（Issue #741）
  - 根因：`index.css` 全局 `:focus-visible { outline: 2px solid var(--accent) }`；Safari/WebKit 下鼠标点击 `<button>` 同样匹配 `:focus-visible`，点完「开始训练」外圈蓝框一直残留。
  - 保留键盘焦点环（`UI_DESIGN.md` §7），只隐藏鼠标/触控来源的：新增 `:focus:not(:focus-visible) { outline: none }`（Chrome/Firefox 兜底）+ `html[data-input-modality='pointer'] :focus-visible:not(input/textarea/select/[contenteditable]) { outline: none }`（覆盖 Safari）；`lib/inputModality.ts` 在 `pointerdown` 打 pointer 标记、无修饰键 `keydown` 切回 keyboard，`main.tsx` 安装。文本输入框不受影响（光标位置需要焦点指示）。
  - 实测（内置浏览器，计算样式）：Tab 到按钮 `outline: solid 2px rgb(41,151,255)`；鼠标点按钮 `focusVisible=true` 但 `outline: none`；Tab 切回环恢复；鼠标点输入框仍有环。
  - 测试：`inputModality.test.ts` 6 例、`focusRing.test.ts` CSS 契约 3 例。

## 2026-12-14 (352)

- feat(trainer): 默认模型名改为「日期.时间-来源」格式（Issue #739）
  - 例：`2026.12.14-18:09:32-Mac`。`TrainerPage.tsx` 新增 `defaultModelName`/`resolveModelName`：本地时间 `YYYY.MM.DD-HH:mm:ss-来源`，来源按模式——本机=Mac、车端=Car、云端=Cloud。
  - 三处接入：车端启动（原 `pilot_<毫秒时间戳>`）、本机与云端启动（原 conf 默认 `model`）；用户在高级选手填模型名优先；断点续训沿用历史名不受影响。
  - 测试：TrainerPage 新增 3 例（车端默认/手填优先、本机默认）；前端全量 65 文件 540 例全过、tsc 通过。

## 2026-12-13 (351)

- fix(webui): 移除 DonkeyDrifter 顶栏与手机菜单中的 Find-DKC 入口与弹窗（Issue #736）
  - 起因：顶栏 `Find-DKC` 弹窗挂在带 `backdrop-blur-xl` 的 `<header>` 内被裁切且点击页面空白处无法关闭；独立找车网页 `https://lyt259.github.io/find-donkeycar/` 已上线，用户确认直接删除页内 Find-DKC 入口。
  - `web_ui/frontend/src/components/Layout.tsx`、`EnterButtons.tsx`：移除桌面顶栏与手机菜单中的 `<FindCarEntryLink />`（内嵌 `/console` Drifter Console 共享顶栏同步移除），清理未用导入。
  - 删除 `web_ui/frontend/src/components/FindCarModal.tsx` 与 `FindCarModal.test.tsx`（共享 `Modal.tsx` 保留）；`services/api.ts` 移除仅被其调用的 `getConnectorLocalIps`（保留 `discoverConnectorConsoles` 与后端 `/api/connector/local_ips`）；`i18n/messages/common.ts` 移除对应中英各 7 条词条。
  - 保留独立找车网页及后台主机心跳/中继；车端独立 Drifter Console 已核实无 Find-DKC 界面入口，无需改动固件。
  - 测试：`EnterButtons.test.tsx` 改验 `DonkeyEntryLink` / `DrifterConsoleEntryLink` 弱化样式，`Layout.test.tsx` 新增桌面顶栏与手机菜单无 `Find-DKC` 断言；前端全量 65 文件 537 例通过、`tsc -b --noEmit` 与生产构建通过。

## 2026-12-13 (350)

- feat(trainer): 车端/本机并行训练 + 开始训练不自动展开高级选项 + 下拉箭头位置（Issue #735）
  - **并行训练**：`useTrainingJob` 重构为 per-mode jobs——local / mypc / online 各自独立 job 与 SSE，可同时训练、各自停止、各自进度日志；`start*` 只拦截同模式重复启动（跨模式互不影响），保留在途防抖、卸载清理与 rehydrate 竞态守卫；刷新恢复仍基于 activeTraining（最后启动的任务），最近操作的 job 镜像到 store.trainingJob 保持向后兼容。
  - **不自动展开**：移除 local 与 mypc 两处 `externalOpen={job?.status === 'running'}`——训练中高级选项不再强制弹出，完全由用户手动开合。
  - **下拉箭头**：全局 `select`（非 multiple/size）改 `appearance:none` + 自定义 chevron 背景（`right 0.65rem`、预留 `pr`），箭头离右边缘更远；`select[class]` 特异性覆盖组件 px-* 工具类。
  - 测试：TrainerPage 新增并行切换/不自动展开 2 例；useTrainingJob 竞态用例按 per-mode 架构重写 1 例；前端全量 66 文件 543 例全过、tsc 通过。

## 2026-12-13 (349)

- feat(findcar): 主机心跳迁移到 GitHub Pages 配套 Cloudflare Pages Functions API（Issue #725）
  - `donkeycar/findcar.py`：新增当前 API 地址与旧 Pages 地址映射；launcher 每次读取旧配置都会自动迁到 `https://find-dkc-eok.pages.dev`，保留 enabled 与心跳间隔，无需用户手动改配置。
  - `web_ui/backend/findcar.py`：Pydantic 配置读写同步旧地址迁移，POST 返回与落盘均使用新地址；现有 `/api/findcar/config` 契约保持不变。
  - 保留 DNS 快重试、DoH + SNI 兜底、动态端口和下线标记；更新 launcher / 配置模块中的托管说明。
  - `donkeycar/launcher/server.py`：新增 `POST /api/findcar/relay/report`，接收 ≤4 KiB 的 ESP32 JSON 并校验设备字段；`findcar.forward_report` 复用同一 HTTPS 转发与 DNS 韧性，车辆不再承担 TLS/HTTP 内存峰值（Issue #734）。
  - 后端选型实测：Netlify 在电脑端可用，但 boardB v1.10.43 上报返回 -1 并触发 TASK_WDT，已回滚；API 统一改为固件历史已验证的 Cloudflare Pages Functions + KV（Issue #274）。
  - 测试：核心与 launcher 43 例、Web 配置接口 10 例通过；旧地址迁移、中继保真/非法输入/超大 body 用例在修复前失败。Linux staged 验证 32 failed / 1441 passed / 18 skipped，失败 ID 集合与 origin/Tony 基线逐项一致（Keras 3 / gym / tubplot 环境项），零新增。部署实测在合并前补齐。

## 2026-12-12 (348)

- fix(webui): ESP32 离线时 Find-DKC 仍显示 DD 主机入口（Issue #732）
  - 根因：空态条件只检查 `esp32Ips.length === 0`，即使本机 DD 地址已返回也直接隐藏整个结果区。
  - `FindCarModal.tsx`：仅在 DD 与 ESP32 都为空时显示整体 not-found；ESP32 为空但 DD 在线时保留唯一主入口与 ESP32 区域。
  - 测试：新增“ESP32 为空仍显示 DD 链接”用例，修复前失败、修复后通过；既有三网卡单主入口与全空态测试保持通过；前端全量测试与生产构建通过。

## 2026-12-12 (347)

- fix(webui): Find-DKC 同一主机只显示主用局域网入口——修复多网卡被画成三个 Donkey Drift（Issue #717）
  - 根因：TONY007 同时有有线 `192.168.3.53`、Wi-Fi `192.168.3.62` 与 Tailscale `100.75.173.57`，`FindCarModal` 把 `/connector/local_ips` 返回的每条地址都作为一项显示。
  - `web_ui/frontend/src/components/FindCarModal.tsx`：排除 Tailscale / ZeroTier / WireGuard / macOS 虚拟网卡，只展示首个普通局域网地址；后端完整网卡列表与其他调用方不受影响。
  - 测试：新增三网卡真实数据回归用例，修复前因仍显示 Wi-Fi 地址而失败，修复后通过；前端全量测试、`tsc --noEmit` 与生产构建通过。
## 2026-12-12 (346)

- fix(trainer): probe 开发目录 venv 扫描去掉 -type f——venv 的 bin/python 是符号链接（uv/系统 venv 皆然），-type f 匹配不到，Mac 项目 venv 仍扫不出；去掉后按路径匹配（Issue #724 补充 2）
  - 实测链：depth 5→8 后 Mac probe 仍回退系统 Python，查证 .venv/bin/python 为 symlink。

## 2026-12-12 (345)

- fix(trainer): probe 开发目录 venv 扫描深度 5→8——Mac 项目 venv（~/Projects/Donkey/Car/DonkeyDrift/.venv，路径深度 7）此前扫不到，实测修正后可按解释器择优自动选中带依赖的项目 venv（Issue #724 补充）
  - TONY007 实测：Mac（192.168.3.41）probe 原回退到无依赖的 /usr/local/bin/python3（donkeycar fail）；修复后应命中项目 .venv 并 ok。

## 2026-12-12 (344)

- fix(trainer): 车载电脑训练 Keras 3 fit() 不接受 workers 参数（第三弹，Issue #727）
  - `donkeycar/parts/keras.py`：fit 调用去掉 `workers=1, use_multiprocessing=False`（Keras 3 已移除这两个参数；Keras 2 中它们本就是默认值，行为不变）。
  - 实测链：.keras 后缀修复后训练进入 fit() 再崩 `TypeError: unexpected keyword argument 'workers'`，本次修复后应进入训练循环。
  - 测试：本机 Keras 2 下 test_keras + keras 后缀 12 例全过；TONY007 部署后实测。
## 2026-12-12 (343)

- fix(trainer): 车载电脑训练 Keras 3 ModelCheckpoint .keras 后缀崩溃（Issue #723）
  - `donkeycar/pipeline/training.py`：新增 `_ensure_keras_suffix`，训练模型路径统一补 `.keras` 后缀（Keras 2/3 双兼容），保存/转换/读取全程同路径；TensorRT 分支对 `.keras` 同样先转 savedmodel。
  - 实测根因：Keras 3 的 ModelCheckpoint 要求 filepath 以 `.keras` 结尾，否则 ValueError 退出码 1。

- feat(trainer): 局域网主机训练环境自动修复（自愈）（Issue #724）
  - **解释器择优增强**：`mypc_probe._discover_env_pythons` 新增开发目录项目 venv 扫描（~/Projects、~/projects、~/code 等 maxdepth 5 的 `*/.venv/bin/python`），探测时自动选中能 `import donkeycar` 的解释器并写回（此前 Mac 项目 .venv 不在候选，回退到无依赖的系统 Python）。
  - **自动安装**：新增 `web_ui/backend/trainer_self_install.py` 与 `/api/trainer/mypc/self-install`——在目标电脑共享路径（remote_dir_base/DonkeyDrift/.venv）创建 venv 并 `pip install donkeydrifter[pc]`（PyPI 包，无需源码 checkout），幂等、失败回显明确原因。
  - **前端闭环**：TrainerPage 环境检测失败且失败项为 python/donkeycar 类时，自动触发 self-install（按钮显示「环境自动修复中…」）→ 完成后自动重测 → 通过即开始训练（开始/续训共用 `ensureMyPcEnvReady`）；非环境类失败维持原行为。
  - **失败原因可见性**：`trainer_engine` 失败原因并入最近日志尾部（run_local/run_aimo/online/mypc 全链路），UI 不再只显示「Exit code: 1」。
  - 测试：新增 self_install 4 例、error_tail 3 例、probe venv 扫描 1 例、keras 后缀 3 例；TrainerPage 自愈 2 例；更新 installer 既有断言（前缀匹配）。后端 814 过、前端 539 过、tsc 通过。

## 2026-12-12 (342)

- fix(tub): TM 播放器区再精简——纯画面 + 播放控制移至编辑器时间轴下方（Issue #721）
  - 用户反馈：库区「第 1 / 9733 帧」与编辑器「本录制 9733 帧」重复；转向/油门数值块删除；首条/末条/播放等控制挪到下方时间轴下面。
  - `web_ui/frontend/src/store/useStore.ts`：新增 `tubPlaybackPlaying` 与 setter（TM 回放专用，区别于 Pilot Arena 的 isPlaying，不持久化）；**附带竞态修复**——`setTub` 仅在换 tub 时清空 activeSession（同 tub 刷新保留挂接）：启动自动恢复加载时库的会话挂接可能先于 setTub 完成，旧逻辑后到的 setTub 无差别清空会让编辑器掉回全局视图、播放行误禁用。
  - `web_ui/frontend/src/components/TubLibrary.tsx`：删除 RecordStats 数值块、帧号标签、播放按钮行与 jumpToFrame/statValue/formatStatValue（含相关图标导入），库区只剩纯视频；回放标志改订阅 store（空格键语义不变）；列表高度与视频区同高。
  - `web_ui/frontend/src/components/TubEditor.tsx`：新增 `TubPlaybackControls`（首/上一帧/播放/下一帧/尾），置于时间轴下方；按钮只读写 store（currentIndex 点击时按需读取、不订阅，避免回放期 ~30fps 全局帧同步触发重渲染）；可播放条件 = 已挂接会话且有帧。
  - 测试：`TubLibrary.test.tsx` 播放相关用例改经 store 驱动与断言（墙钟组桩 `performance.now` 接入虚拟时间轴，解决帧同步 30ms 节流导致的断言失灵）。
  - 验证：vitest（store/TubLibrary/TubEditor/playhead）68 passed；tsc + `npm run build` 通过。Playwright 实测：库区无数值块/帧号/播放按钮、播放行位于时间轴下方、Play→Stop 画面推进、停止冻结、首帧跳回、单屏装下无横向滚动；编辑器徽章恢复会话作用域（竞态修复生效）。

## 2026-12-12 (341)

- feat(trainer): 车载 Linux 电脑会话筛选/数据范围/训练日志折叠进独立高级选项区域（Issue #715）
  - 车载电脑可见区域只剩 Tub 选择器与工作目录提示；模型配置/超参数、会话筛选、范围摘要、训练日志全部移入与局域网主机同款的独立 `AdvancedOptions` 折叠区（默认收起，训练中 externalOpen 自动展开）。
  - `web_ui/frontend/src/components/trainer/LocalAdvancedFields.tsx`（新）：模型配置 + 超参数从 LocalConfigForm 卡片内折叠行迁出；`LocalConfigForm.tsx` 只剩 Tub 选择器。
  - `web_ui/frontend/src/components/trainer/AdvancedOptions.tsx`：新增 `onToggle` 回调；`TrainerPage.tsx` local 分支接入——展开 = advancedEnabled（高级覆盖生效、写 myconfig.py），折叠 = 不生效（语义不变）；local 日志从外侧移入折叠区，online 保持外显。
  - 测试：LocalConfigForm 测试重写（只剩 Tub）、LocalAdvancedFields 新增 3 例、TrainerPage local 测试先展开高级选项并新增独立折叠区 2 例、AdvancedOptions onToggle 1 例；前端全量 68 文件 542 例全过、tsc 通过。
## 2026-12-12 (340)

- fix(tub): TM 面板去重与排版精简——统一 AI 清理入口、行内操作悬停显示（Issue #714）
  - 用户反馈可点击控件太多、两个 AI 入口（库「AI 一键清理」与编辑器「AI 一键筛选」）作用重复。
  - 统一 AI 清理：保留库头部「AI 清理」（AiCleanModal，多 tub 批量清理，#373）作为唯一入口；移除编辑器「AI 一键筛选」按钮及其扫描/确认/高亮流程（#402）——`TubEditor.tsx` 删除 handleAiCleanScan/Confirm/Close、aiClean* 状态与图表高亮，删除 `TubEditorAiCleanModal.tsx` 与 `TubEditor.aiclean.test.tsx`/`TubEditorAiCleanModal.test.tsx`；`TubEditor.test.tsx` 跨 tub 只读断言改验撤销按钮禁用（AI 清理删除的软删帧仍可在编辑器按范围恢复）。
  - `TubLibrary.tsx`：录制行内操作图标（未置顶行的置顶/下载/删除）与未勾选行的多选框 ≥lg 悬停或聚焦行才显示（group-hover/group-focus-within），已勾选与已置顶状态常显；移动端保持常显。
  - 验证：vitest（TubLibrary/TubEditor/playhead）56 passed；tsc + `npm run build` 通过。Playwright 实测：TM 区 AI 按钮仅 1 个（AI Clean）、编辑器工具行无 AI Filter、行内图标默认 opacity 0 悬停后 1、单屏布局保持（1440×900 视频 268 + 图表 220、无横向滚动）。

## 2026-12-12 (339)

- refactor(webui): 顶栏删除「⋯」溢出菜单，Find-DKC 直接进主导航（布局调整，直接处理）
  - `web_ui/frontend/src/components/Layout.tsx`：桌面导航移除 MoreHorizontal「⋯」菜单与 `moreMenuOpen` 状态；`FindCarEntryLink` 直接放入导航行（样式与流程锚点一致）。
  - `web_ui/frontend/src/components/EnterButtons.tsx`：`FindCarEntryLink` 新增可选 `className`（默认仍为面板样式，导航行传行内样式）。
  - `web_ui/frontend/src/i18n/messages/common.ts`：删除不再使用的 `common.nav.more`。
  - 注意：lg 档（1024–1279px）原本收在「⋯」里的 Donkey / Drifter Console 入口随之消失（≥1280px 仍在导航行，手机端汉堡菜单不受影响）。
  - 验证：前端全量 538 passed；`tsc --noEmit` 通过。

## 2026-12-12 (338)

- refactor(webui): 驾驶目标切换保存后自动重启驾驶——移除「已保存，需重启驾驶生效」与手动重启按钮（交互重构，直接处理）
  - `web_ui/frontend/src/components/drive/DriveTargetCard.tsx`：保存成功（目标切换 / 点选模拟器 IP / 手动输入 / 改预览模式）后经 600ms 防抖自动调用 `restartDriving()`（连续保存合并为一次重启），无需手动点「重启驾驶生效」；重启中显示「正在重启驾驶…」，成功后显示「驾驶进程已重启，等待车端上线…」，失败仍给 /donkey 降级链接。
  - `web_ui/frontend/src/i18n/messages/drive.ts`：新增 `drive.targetAutoRestarting`；删除 `drive.targetSavedNeedRestart` 与 `drive.targetRestartButton`。
  - 测试：`DriveTargetCard.test.tsx` 断言改为「保存后自动调用 restartDriving、无手动重启按钮」。
  - 验证：前端全量 538 passed；`tsc --noEmit` 通过。

## 2026-12-11 (337)

- feat(webui): 驾驶目标选择器新增第三项「第三视角漂移」——选中显示漂移卡
  - `web_ui/frontend/src/components/drive/DriveTargetCard.tsx`：分段选择器由「真车 | 模拟器」扩为「真车 | 模拟器 | 第三视角漂移」；新增 `backendTarget` prop 区分后端实际目标与 drift 视图。已是真车目标时选漂移仅切换 UI 显示漂移卡（不改配置、无需重启）；模拟器目标下选漂移按真车保存（DONKEY_GYM=false）并待重启。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：`manualTarget` 支持 `drift`；漂移卡改为仅 drift 选项显示（此前真车目标下常显）；撤销 #332 的并排布局，恢复目标工具条整行 + 卡片整行的上下结构。
  - `web_ui/frontend/src/i18n/messages/drive.ts`：新增 `drive.targetDrift`（第三视角漂移 / Overhead Drift）；副标题改为「真车 / 模拟器 / 第三视角漂移」。
  - 测试：`DriveTargetCard.test.tsx` 新增 3 例（三项渲染 / 真车下选漂移不保存不重启 / 模拟器下选漂移按真车保存待重启）。
  - 验证：前端全量 536 passed；`tsc --noEmit` 通过；GitHub CI 全绿；Linux 验证（--commit）34 failed 均为既有失败（Keras 3 / gym is_connected / tubplot 环境项），零新增。

## 2026-12-11 (336)

- fix(webui): Drive 页摄像头区域适配屏幕高度——画面高度随视口走、最多占屏高 70%（Issue #708）
  - `web_ui/frontend/src/components/drive/VideoStream.tsx`：非全屏 `maxHeight: 70vh`——画面高度不再随列宽无限放大（此前 906 宽 → 680 高超屏）；高度受限时 DrivePage 改传 `objectFit: contain`，内容完整显示、不裁切不变形；全屏分支不变。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：VideoStream objectFit 非全屏 contain、全屏 cover。
  - `web_ui/frontend/src/components/drive/VideoStream.test.tsx`：新增 70vh 钳制断言。
  - 验证：前端 67 files / 534 tests 全绿；tsc 与生产构建通过；浏览器实测（1200×756 视口）画面高 529px = 屏高 70%、objectFit contain、曲线浮层仍叠加画面内。

## 2026-12-11 (335)

- feat(trainer): 局域网主机用户名输入框改为条件显示——一键获取「无法自动获取用户名」时才出现（Issue #707）
  - `web_ui/frontend/src/components/trainer/RemoteConfigForm.tsx`：minimal 卡片默认仍只显示「密码 + 一键获取 + 目标摘要」；新增 `showUserInput` 状态，一键获取走「无法自动获取用户名」分支时显示用户名输入框（手填后可再点一键获取验证，或直接开始训练经环境检测记住）；每次一键获取开头重置为隐藏。
  - `web_ui/frontend/src/i18n/messages/trainer.ts`：`autoFillNoUser` 文案衔接输入框（「请在下方用户名框手填……」）。
  - 测试：`RemoteConfigForm.test.tsx` 默认无用户名框断言 + 「获取失败出现输入框可编辑」+「命中连接记忆不出现」3 例重写；前端全量 67 文件 534 例全过。

## 2026-12-11 (335)

- fix(webui): Drive 页画面左右拉满与下方区域对齐 + 曲线保持叠加画面上（Issue #703）
  - `web_ui/frontend/src/components/drive/VideoStream.tsx`：再次去掉 640 宽度上限（宽度随容器拉伸，fullscreen 分支撑满调用方容器不变）；比例跟随流固有宽高比。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：画面包装层去掉 `max-w-[640px]` 恢复 `w-full`，曲线浮层随画面铺满视频列；曲线恒叠加（#690 行为）保持不变。
  - `web_ui/frontend/src/components/drive/VideoStream.test.tsx`：宽度断言改为随容器拉伸。
  - 验证：前端 67 files / 533 tests 全绿；tsc 与生产构建通过；浏览器实测（1200px 视口）画面 906px 铺满视频列、左缘与 Tub Manager 对齐，曲线浮层 882px 叠加在画面内、无下置面板。

## 2026-12-11 (337)

- fix(tub): TM 融合面板精简与视频加高——去重复控件、摄像头画面按视口比例加高（Issue #709）
  - `web_ui/frontend/src/components/TubLibrary.tsx`：删除播放器帧拖动条（与 Tub 编辑器时间轴重复，编辑器时间轴双向联动可拖帧）；删除播放行 Refresh 图标（与库头部 Refresh 重复）与 Delete 按钮（与列表行删除图标重复），播放行只剩 首/上一帧/播放/下一帧/尾 五键；视频区 ≥lg 由弹性改为固定视口比例高度 `clamp(200px,30vh,400px)`（用户反馈画面太矮），编辑器图表吃剩余高度；库头部/内容 padding 收敛为 p-4；列表高度与视频区同高。
  - `web_ui/frontend/src/components/TubEditor.tsx`：工具行与内容 padding 收敛（px-4/pt-3、CardContent p-4），让出高度给图表。
  - 验证：vitest 5 件套 61 passed；tsc + `npm run build` 通过。Playwright（系统 Chrome + 演示数据 3 场×150 帧）：1440×900 视频 268px + 图表 220px（原 215/166），1366×768 视频 228px + 图表 128px（原 149/76），两档单屏装下、无横向滚动；库区 range 控件为 0、播放行 5 键；编辑器时间轴拖到 80 帧 → 库联动到 Frame 81。

## 2026-12-11 (336)

- fix(tub): TM 录制库与 Tub 编辑器上下融合为同一面板、高度随视口自适应——单屏完整可见（Issue #678）
  - 用户反馈：上一版（PR #683）左右分栏不符合需求（要上下排列），且只部署了 Mac 本机、漏了车端入口；本版改为上下融合并两端部署。
  - `web_ui/frontend/src/pages/TubManagerPage.tsx`：两张卡片合并为一个共享 `Card`，≥lg 高度 `calc(100vh-11rem)`——上为录制库（列表+播放器）、下为 Tub 编辑器，两区弹性分配、内部滚动；<lg 自然高度堆叠。
  - `web_ui/frontend/src/components/TubLibrary.tsx`：去掉独立 Card 外壳融入共享面板；视频区 ≥lg 吃剩余高度、按帧比例反推宽度；统计/进度/播放控制 ≥lg 合并为一行（统计块 60→44px）；列表高度由面板分配、内部滚动。
  - `web_ui/frontend/src/components/TubEditor.tsx`：去掉独立 Card 外壳；标题与工具合并为一行（与录制库以分隔线相隔）；图表 ≥lg `min-h-0` 弹性、<lg 保持 40vh。
  - 验证：vitest 5 件套 61 passed；tsc + `npm run build` 通过。Playwright（系统 Chrome + 演示数据 3 场×150 帧）实测：1440×900 / 1366×768 / 1280×800 下 TM 整段底部 ≤ 视口、上下排列、无横向滚动、视频帧与曲线正常渲染；390px 手机端无横向溢出。

## 2026-12-11 (334)

- feat(trainer): 局域网主机可见卡片加回用户名输入框——自动获取失败时可直接手填（Issue #701）
  - 背景：设备名推导不出用户名（如 Mac 改名成「MacBook Pro (2)」）时一键获取无法验证，用户手填用户名却要展开「高级选项」很不顺。
  - `web_ui/frontend/src/components/trainer/RemoteConfigForm.tsx`：minimal 形态（局域网主机可见卡片）在目标摘要下方渲染用户名输入框（始终可编辑）；主机 IP 仍为只读摘要。自动获取/连接记忆命中时仍自动填入用户名，失败时用户直接在卡片上手填，随后「开始训练」经环境检测验证并记住（#692 含密码与设备身份）。
  - 测试：`RemoteConfigForm.test.tsx` 更新 minimal 断言（1 个文本输入 = 用户名）并新增「编辑触发 onUserChange」用例；前端全量 67 文件 533 例全过、tsc 通过。

## 2026-12-10 (333)

- fix(trainer): 车载电脑训练「Exit code: 1」——训练子进程被 editable 劫持加载旧代码 + Keras 3 无 `input_names` 崩溃（Issue #696）
  - **根因①（editable 劫持）**：8000 后端跑在 `hostip-wifi-deploy` worktree，但 `run_local` 起的子进程 `import donkeycar` 被 `.venv` 的 editable install 解析到 TONY007 **主 checkout**（实测 `donkeycar.__file__` 即主 checkout，旧代码且带他人未提交改动）。
  - **根因②（Keras 3 不兼容）**：TONY007 venv 是 Keras 3，`Functional` 无 `input_names`——实测 `KerasLinear()` 构造即抛 `AttributeError`，训练子进程 exit 1。
  - **修复①**：`web_ui/backend/trainer_engine.py` 新增 `_training_subprocess_env()`——训练/转换子进程显式把后端代码树的 repo 根前置到 `PYTHONPATH`（与 Linux 验证门禁同款口径），`run_local` / `run_aimo_convert` 两处 `create_subprocess_exec` 均传入；后端与子进程从此跑同一份代码。
  - **修复②**：`donkeycar/parts/interpreter.py` 新增 `_model_input_names` / `_model_output_names`（Keras 2 用 `input_names`/`output_names`，Keras 3 回退 `inputs`/`outputs` 的 KerasTensor `.name`，无名用序号兜底），`KerasInterpreter.set_model` 与 TensorRT 加载路径改走兼容 helper。
  - 测试：新增 `donkeycar/tests/test_interpreter_keras3_compat.py`（6 例，fake Keras 3/2 模型两种形态）与 `web_ui/backend/tests/test_trainer_subprocess_env.py`（3 例）；后端全量 806 passed / 5 skipped；本机 Keras 2 下 test_keras 9 例回归全过；Linux 验证 staged 结果见下。

## 2026-12-10 (332)

- feat(trainer): 局域网主机连接记录保存密码，目标电脑换 IP 后仍自动填充（Issue #692）
  - `web_ui/backend/mypc_history.py`：历史记录新增 `password` 与 `identity`（mDNS 反解主机名）字段，save/load 均保留；upsert 先按 host 键匹配，host 未命中时按 identity 匹配旧记录原地更新（换 IP 后密码/python_path/remote_dir_base 随身份迁移），空密码/空身份保留旧值；`mypc_known_hosts.json` 在 .gitignore 中、属凭据例外不跨机复制。
  - `web_ui/backend/routers/trainer.py`：三个保存点（probe SSH 成功 / client-info 用户名验证通过 / 开始与续训 `_remember_mypc_host`）均带 password 与 identity 入库；`_remember_mypc_host` 转 async，反解走 `asyncio.to_thread` 不阻塞事件循环。
  - 前端：`RemoteConfigForm` 一键获取匹配优先级改为「设备身份（主机名）> IP 精确 > 22 端口可达」，命中记录连密码一起填，含密码时显示新文案 `autoFillFromHistoryWithPassword`（旧记录无密码仍提示手填）；`TrainerPage` 打开页面时若 client-info 主机名命中记录身份，同样连密码自动填充（回环访问跳过身份匹配，回退可达记录）。
  - 测试：`test_trainer_mypc_history.py` 将「绝不存密码」红线改写为「保存/加载密码 + 身份迁移保留密码 + 空密码保留旧值」4 例，endpoint/route 断言同步更新；`test_trainer_mypc_clientinfo.py` 更新 remember 调用断言；前端 `RemoteConfigForm.test.tsx` +2 例、`TrainerPage.test.tsx` +3 例。后端 803 过、前端 532 过；Linux 验证（staged）失败集与基线一致（零新增）。

- refactor(webui): 第三视角漂移卡移到真车/模拟器选择框右边——宽屏并排（布局调整，直接处理）
  - `web_ui/frontend/src/pages/DrivePage.tsx`：`DriveTargetCard` 与 `DriftCard` 由上下堆叠改为宽屏（xl）2:3 分栏并排（漂移卡在右、留宽给相机接入表单），窄屏保持堆叠；模拟器目标不显示漂移卡时工具条独占整行；手柄桥卡仍为下方整行。
  - 验证：`DriftCard`/`DriveTargetCard` 测试 35 passed；`tsc --noEmit` 通过。

- fix(webui): Drive 页回退曲线叠加布局——画面恢复 640 钳制、曲线恒叠加画面上（Issue #690）
  - `web_ui/frontend/src/components/drive/VideoStream.tsx`：回退 #675——恢复 `DRIVE_VIDEO_MAX_WIDTH_PX` 与「按流原生像素」宽度上限（实车 320 源显示 640，不再铺满视频列）。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：曲线恒叠加在画面上（删除宽屏下置面板分支与 `CURVE_OVERLAY_MAX_W`）；曲线浮层与全屏按钮重新锚定 640 画面包装层（`max-w-[640px] mx-auto`），不再伸进两侧黑边；图例保持视频下方。
  - `web_ui/frontend/src/components/drive/VideoStream.test.tsx`：恢复宽度钳制断言（320~640 / 原生像素 1280）。
- fix(webui): Trainer 本机标签全角括号改半角「本机 (Mac)」（Issue #691）
  - `web_ui/frontend/src/i18n/messages/trainer.ts` / `ModeTabs.tsx`：`本机（{os}）` → `本机 ({os})`，注释与测试断言同步。
- 验证：前端 67 files / 527 tests 全绿；tsc 与生产构建通过；浏览器实测（1200px 视口）画面 640×480 居中、曲线浮层 616px 锚定画面内、标签显示「This PC (Mac)」。

## 2026-12-10 (330)

- fix(web): 移除 DD 顶栏与 Donkey 菜单的 AI 工具入口——Kimi Code Web / ZCode / DeepSeek Harness（Issue #668）
  - `web_ui/frontend/src/components/Layout.tsx`：桌面顶栏「⋯」溢出菜单与手机汉堡菜单移除 KimiCodeWebEntryLink / ZCodeEntryLink / DshEntryLink，仅保留 Donkey / Drifter Console / FindCar 入口；相关注释同步更新。
  - `web_ui/frontend/src/components/EnterButtons.tsx`：删除三个入口组件、ZCode 远控链接逻辑（localStorage 凭证读写、链接归一化、行内录入表单、点击去抖）与 launcher 启动 hook；`web_ui/frontend/src/services/api.ts` 删除仅这三入口使用的 launchKimiCodeWeb / launchDsh / launchZcode / launchZcodeRemote / fetchZcodeRemoteLink 与相关类型；`i18n/messages/common.ts` 对应文案一并清理。
  - `donkeycar/launcher/server.py`：Donkey 菜单（:8090）删除 11 号 Kimi Code Web 与 12 号 DeepSeek Harness 整项——menuItems、ddHidden 渲染守卫、selectItem 接线、页面内 launchKimiCodeWeb/launchDshWeb JS、overlay 文案与「数字键 1-12」帮助说明全部移除（编号 1-10 不递补）；6/7 号 DD 内嵌占位行逻辑保留；后端 launch 端点（/api/launch/kimi-code-web、/api/launch/dsh 等）保留不受影响。
  - 验证：前端 66 files / 512 passed + 生产构建通过；launcher 相关 pytest 215 passed。

## 2026-12-10 (331)

- refactor(webui): 精简 DD / Drive / DC 页面冗余文案——长说明压成单句（文案类重构，直接处理）
  - `web_ui/frontend/src/i18n/messages/drive.ts`：`drive.simModeHint` 删除画质/帧率档解释、实测数字与 NN 输入说明，仅保留「改选即保存，重启驾驶后生效。」；`drive.virtualJoystickSubtitle`（驾驶控制：… → 摇杆 / 键盘 / 手柄 / 陀螺仪）、`drive.simCollectHint`、`drive.bridgeConfirmToBridgeBody` 同步精简。
  - `web_ui/frontend/src/i18n/messages/{console,driveviz,trainer,tublibrary,tubeditor,harness,aiconfig}.ts`：DEV 模式弹窗说明、SSH 环境修复指引（一键获取/终端命令）、NPU 转换提示、录制库刷新 tooltip、AI 筛选说明、Harness 更新确认、AI 配置副标题等长文案精简为短句，zh/en 同步。
  - 测试：`VideoStream.test.tsx` / `TubLibrary.test.tsx` 两处文案断言随新文案更新。
  - 验证：前端 67 files / 527 passed；`tsc --noEmit` 通过。
  - DC（Drifter Console，Firmware 仓库）同批精简并升 v1.10.41。

## 2026-12-10 (327)

- fix(webui): Drive 页摄像头画面与遥测曲线拉伸铺满、与下方 Tub Manager 左右对齐（Issue #675）
  - `web_ui/frontend/src/components/drive/VideoStream.tsx`：删除 `DRIVE_VIDEO_MAX_WIDTH_PX` 与「按流原生像素」的宽度上限——画面随视频列拉伸铺满（保留 4:3/固有比例与 320px 下限），全屏仍由 fullscreen 分支撑满调用方容器。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：遥测曲线面板去掉 `max-w-[640px]` 与视频列同宽；`CURVE_OVERLAY_MAX_W` 仅作叠加/下置布局切换点（注释同步）。
  - `web_ui/frontend/src/components/drive/VideoStream.test.tsx`：两处宽度断言改为「无上限、随容器拉伸」，比例跟随流断言保留。
  - 实测（1280 视口 / 1024 容器）：画面与曲线由 640px 居中（两侧黑边）变为 906px 铺满视频列，左缘与 Tub Manager 齐平；右侧摇杆把手为功能控件保持原状。

- fix(webui): 左侧 Loaders 抽屉收起时移除左缘 1px 白线（Issue #676）
  - `web_ui/frontend/src/components/SidePanel.tsx`：面板内容 div 的 `border-r` 与 `shadow-float` 改为仅展开时渲染——收起（w-0）时不再由 0 宽元素画出贯穿抽屉高度的 1px 竖线（深色主题 rgba(255,255,255,0.07)、浅色主题 line-soft），只保留文件夹触发按钮。

- fix(webui): Trainer 目标标签改名——车载 Linux 电脑 / 本机（OS 动态显示）（Issue #677）
  - `web_ui/frontend/src/i18n/messages/trainer.ts`：`trainer.tabLocal` 车载电脑 → 车载 Linux 电脑（en: Car Linux Computer）；`trainer.tabMyPc` 局域网主机 → 本机（{os}）/ This PC ({os})，按浏览器所在系统动态显示 Mac/Windows/Linux；新增无法识别系统时的回退键 `tabMyPcNoOs`（本机 / This PC）。
  - `web_ui/frontend/src/components/trainer/ModeTabs.tsx`：mypc 标签按本机系统插值渲染；新增 `web_ui/frontend/src/lib/os.ts` 的 `detectLocalOs()`（platform/userAgent/userAgentData 三源探测）。
  - `ModeTabs.test.tsx`：断言更新 + 新增 MacIntel 平台用例。
  - 验证：前端 66 files / 537 passed；tsc 与生产构建通过；浏览器实测（Mac）mypc 标签显示「This PC (Mac)」、深/浅主题收起态均无残留竖线。

## 2026-12-10 (328)

- fix(tub): TM 录制库与 Tub 编辑器并排融合——单屏完整可见、免纵向滚动（Issue #678）
  - 现象：录制库（列表+播放器+播放控制）与编辑器（数据曲线图）上下堆叠合计约 1100px，笔记本屏（≤900px 视口）必须上下滚动才能完成「看视频 → 图上框选/删除」连续操作。
  - `web_ui/frontend/src/pages/TubManagerPage.tsx`：`space-y-6` 纵向堆叠改为 `grid grid-cols-1 xl:grid-cols-[minmax(0,11fr)_minmax(0,9fr)]`——宽屏（≥1280px）录制库在左、编辑器在右并排；窄屏保持堆叠与各自内部滚动。
  - `web_ui/frontend/src/components/TubLibrary.tsx`：录制列表高度上限由固定 `max-h-[520px]` 改为 `xl:max-h-[min(520px,44vh)]`——并排布局下随视口收束。
  - `web_ui/frontend/src/components/TubEditor.tsx`：图表卡片最小高度 `clamp(20rem,48vh,34rem)` → `clamp(16rem,59vh,34rem)`——单屏内图表尽量高（1440×900 实测约 299px，保留框选操作空间）又不溢出视口。
  - 验证：TubLibrary/TubEditor/playhead/aiclean/AiCleanModal 5 件套 61 passed；`npm run build`（tsc + vite）通过。浏览器实测（演示数据 3 场 ×150 帧）：1440×900 / 1366×768 / 1280×800 下 TM 整段底部 ≤ 视口、无横向滚动；1024 宽正常降为堆叠。

## 2026-12-10 (326)

- fix(auth): DC → DD 跳转被 401 拦截——跨端口 Referer 判跨站 + 副网卡 IP 不被认作本机（Issue #669）
  - 症状：DC 页（Drifter Console）点「DonkeyDrifter」→ launcher `/launch/drive` 跳转页 → `http://<host>:8000/?token=…#/drive` 302 种 Cookie 后，浏览器跟随 302 到 `/#/drive` 被 401「需要访问令牌」页拦截；DC 内嵌终端（:8090）正常。
  - 根因一：`_origin_clean()` 比较 netloc 时带端口——launcher 跳转页（:8090）与 DD（:8000）同主机不同端口，浏览器顶级导航/302 跟随携带 `Referer: http://<host>:8090/` 被判跨站，仅凭 Cookie 的通行路径被拒。
  - 根因二：`_local_ips()` 只枚举到主网卡 IP（detect_lan_ip/gethostbyname/UDP 各自只返回一个 IP）——Tony 双网卡（有线 192.168.3.53 + WiFi 192.168.3.62）实测仅返回 `.53`；mDNS `tony007.local` 同时广播两个 IP，浏览器解析到 `.62` 时 `_host_is_self` 误判外站（防 DNS rebinding 的 Host 钳制误杀本机 IP）。
  - `web_ui/backend/auth.py` / `donkeycar/launcher/auth.py`（同款策略）：新增 `_strip_netloc_port()`（含 `[v6]:port`）——`_origin_clean` 改按主机名判同源、端口不敏感；新增 `_interface_ips()` 用 `psutil.net_if_addrs()`（setup.cfg 既有依赖）枚举全部 IPv4 网卡地址，`_local_ips()` 优先并入、旧三种探测兜底。
  - `donkeycar/launcher/server.py`：`LAUNCH_DRIVE_HTML` 加 `<meta name="referrer" content="no-referrer">`——跳转握手不再携带跨端口 Referer（与源判定放宽互为纵深防御）。
  - 测试：`web_ui/backend/tests/test_api_auth.py` 新增 `TestOriginPortInsensitivity`（同主机跨端口判干净 / IPv6 剥端口 / 跨端口 Referer 凭 Cookie 放行 / 异主机同端口仍拒）与 `TestLocalIps`（多网卡全量枚举、副网卡 IP 进缓存）；`tests/test_launcher_auth.py` 新增镜像用例；`tests/test_launcher_drive_launch.py` 新增 `TestLaunchDriveHtml`（no-referrer 声明与 localhost 换 hostname 契约）。
  - 验证：auth 相关三件套 105 passed；`test_tui_drive` + `test_drive_api_bridge_token` + `test_launcher_language_autodetect` + `test_launcher_terminal` 47 passed。实车 E2E（Tony 部署 + 浏览器全链路）见当天工程日志。

## 2026-12-10 (325)

- fix(tests): 测试套件环境隔离——本机存在 drive_api.token 或无裸 python 时不再挂（Issue #661/#662）
  - `donkeycar/tests/test_tui_drive.py`：`test_drive_command_reusing_live_instance_opens_browser` 与 `test_drive_command_uses_lan_ip_for_remote_terminal` 两个"无令牌"用例显式 monkeypatch `tui._drive_api_token` 返回空——此前任何真实跑过 drive 的开发机（`~/.donkeycar/drive_api.token` 存在）都会在 URL 里拼出 `?token=` 导致断言失败（CI 干净机器碰巧通过）；新增 `test_drive_command_appends_token_before_hash` 正向锁定 `?token=` 放 `#` 之前的行为。
  - `donkeycar/tests/test_scripts.py`：`test_drivesim` 的 drive 子进程命令从裸 `python` 改为 `sys.executable`——macOS 默认 PATH 无 `python`，此前 FileNotFoundError。
  - 验证：`test_tui_drive.py` 29 passed（含新正向用例）；`test_drivesim` 1 passed（真实拉起 drive 子进程，18.5s）。

## 2026-12-10 (324)

- fix(controller): PS4Joystick 按键表 0x13a/0x13b 重复定义——L3/R3 改映射 0x13d/0x13e（Issue #636）
  - `donkeycar/parts/controller.py`：`PS4Joystick.button_names` 曾把 0x13a/0x13b 同时给 L3/R3 与 share/options，字典后写覆盖前写使 L3/R3 永远取不到；按 Linux input event codes 修正：share=0x13a(BTN_SELECT)、options=0x13b(BTN_START)、L3=0x13d(BTN_THUMBL)、R3=0x13e(BTN_THUMBR)，删除误绑 0x13d 的 'pad'（无消费方）。
  - `donkeycar/tests/test_controller.py`：新增回归测试 `test_ps4_joystick_button_map_no_duplicates`（断言按键码无重复且 L3/R3/share/options 映射正确）。
  - 验证：`pytest donkeycar/tests/test_controller.py` 3 passed。
  - 同轮排查的 #637–#643 核实已在 Tony 既有提交修复（#513、#586、核心包/脚本批量审计），本轮关闭；#644–#646 位于未合并分支 `feat/rl-m4` 的 RL 代码，待该分支合入或用户指定修复位置后再修。

## 2026-12-06 (323)

- fix(webrtc): 模拟器 Drive 预览解除画质/帧率人为上限——显示达到源分辨率与源帧率（Issue #631）
  - `donkeycar/parts/webrtc_encoder.py`：`TunedVp8Encoder` 覆写 `target_bitrate` 属性，解除上游 aiortc [250kbps, 1.5Mbps] 硬钳——**配置码率即上限**，REMB 估算只允许在 [`DRIVE_WEBRTC_BITRATE_FLOOR`, 配置码率] 内下调（实测 aiortc 回环探针在 120fps 下 REMB 虚高到 50M+，不收缩上限会把码率顶满并拖慢帧率），`DRIVE_WEBRTC_MAX_BITRATE`（默认 50Mbps）仅作配置护栏；速度/质量档 `cpu-used` 可配（`DRIVE_WEBRTC_VP8_CPU_USED`，默认 15 保持实车行为）；新增 `tuned_encoder_stats()` 供 stats 上报实际码率与速度档。
  - `donkeycar/parts/drive_api_bridge.py`：预览编码分辨率上限默认 640×480 → 1920×1440（实车 320×240 恒低于上限不受影响）；构造参数新增 `webrtc_vp8_cpu_used/max_bitrate/bitrate_floor`；`DRIVE_GIL_SWITCH_MS` 构造期补读（模板 import 之后注入也生效）；stats 增报 `frame_width/frame_height/declared_fps/encoder`；新增诊断开关 `DRIVE_PREVIEW_DUMP=<png路径>`（每秒落盘一帧「缩放前」预览帧，定位画质损失在哪一段）。
  - `donkeycar/templates/cfg_simulator.py` / `simulator.py` / `myconfig.py`：新增 `SIM_FPS`（默认 120，单一来源驱动 `DRIVE_LOOP_HZ`/`DRIVE_VIDEO_FPS`/`GYM_CONF["fps"]`）与 `SIM_PREVIEW_W/H`（默认 1280×960，4:3 与 NN 输入同比例不变形）；`DRIVE_WEBRTC_PREVIEW_MAX_*` 默认 1920×1440、`DRIVE_WEBRTC_VIDEO_BITRATE` 16Mbps、`DRIVE_WEBRTC_VP8_CPU_USED` "8"；`dgym.py` 过时注释（缺省 1080p）修正为 640×480。 `simulator.py` 模板在构造桥接前默认注入 `DRIVE_GIL_SWITCH_MS=1`（用户显式设置时不覆盖），降低 120fps 下事件循环被车辆循环/采集线程饿死的调度时延。
  - `web_ui/backend/routers/config.py`：`save_simulator` 支持画质/帧率档位键与 `GYM_CONF` 字典键（fps/render_img_w/h）按行改写，供已有车目录一键应用档位。
  - `web_ui/backend/routers/drive.py`：webrtc_stats 白名单与响应新增 `frame_width/frame_height/declared_fps/encoder`。
  - `web_ui/frontend/src/components/drive/VideoStream.tsx` / `pages/DrivePage.tsx`：显示宽度上限改为 `max(640, videoWidth/devicePixelRatio)`（HiDPI 屏按原生像素 1:1 呈现，不再 2 倍放大）、画面比例跟随视频固有宽高比（未知前回退 4:3）、全屏铺满；FPS 徽标在内容帧率与呈现帧率不一致时加 C 标记并在悬停提示中给出内容帧率（区分补帧重复帧）。
  - `web_ui/frontend/src/components/drive/DriveTargetCard.tsx`：模拟器目标下新增「预览模式」下拉选择框——**画质优先**（1920×1440，帧率随机器能力，本机实测约 85fps）/ **帧率优先**（1280×960@120，本机实测 119fps），改选即写入 myconfig 并提示重启生效。
  - `scripts/e2e_video_test.py` / `scripts/synthetic_car_video.py`：新增 `pipeline-960p120` / `pipeline-1440p120` 闭环场景（场景自带档位环境变量；门禁 fps 110 / 80、e2e p95 ≤60ms；印章缺失门限按场景可配）；合成源帧生成改 uint8 环绕运算 + 坐标平面缓存，1440p 生成从 ~15ms/帧 降到 ~2ms，120fps 场景能真实喂帧。
  - 验证：车端目标组单测 **95 passed**、全量 pytest **1363 passed**（另 3 个失败为既有环境依赖，与本改动无关，见工程日志）；后端 config **7 passed**；前端 **66 files / 536 passed** + 生产构建通过；e2e 合成源闭环（本机回环、安静机器）：320p60 60.05fps/p95 5.01ms ✓、480p60 60.05fps/p95 4.39ms ✓、**960p120 119.24fps/p95 12.99ms ✓**、**1440p120 85.7fps/p95 29.28ms ✓**。实车 320×240@60 路径行为不变（默认码率/速度档/轨道节拍保持原值）。
  - 模拟器侧配套修复已完成（sdsandbox 崩溃/画质/后台渲染 + gym-donkeycar 动作契约/JSON 分帧吞吐，用户 2026-12-06 授权）：sdsandbox PR #1 与 gym-donkeycar PR #1、#2 均已合并；本机 1280×960@120 实测 **stamp_fps 110.2 / link_fps 113.0 / e2e p95 10.7ms**（此前 0.14fps），1920×1440 实测 **stamp_fps 76.6 / e2e p95 23.0ms**（帧率受模拟器渲染上限约束）；已有 mycar 目录经 Drive 页档位选择器或手动改 myconfig 应用。

## 2026-12-04 (322)

- fix(tub): 修复 #627 后旧模拟器录制从视频库消失（Issue #629）
  - `web_ui/frontend/src/components/TubLibrary.tsx`：`configPath` 存在时仍查询项目 `data`；缺失时同时查询当前 Tub 家族与项目 `data`，按复合键去重，多响应时按时间排序，单个响应保持后端顺序；单路径失败不影响其余路径，全部失败才报错。
  - `web_ui/frontend/src/components/TubLibrary.test.tsx`：新增旧路径合并项目数据、单路径失败降级、同会话去重三条回归；修复前旧 `data_sim_tune_c` 不可见/请求重复，修复后通过。
  - 验证：前端 **66 files / 529 passed**，TypeScript 与生产构建通过。

## 2026-12-04 (321)

- fix(tub): 视频库按项目 `data` 发现新录制，旧 Tub 路径不再遮蔽滚动子 Tub（Issue #627）
  - `web_ui/frontend/src/components/TubLibrary.tsx`：会话发现从当前工作 Tub 的家族扩展为 `configPath` 对应项目的 `data`，保留既有会话选择、播放、编辑和训练路径；未配置项目时维持原路径回退。
  - `web_ui/frontend/src/components/TubLibrary.test.tsx`：新增恢复旧 `data_sim_tune_c` 后发现 `data/tub_2_26-12-04` 的回归；修复前请求旧路径失败，修复后新录制可见。
  - 验证：前端 **66 files / 526 passed**，TypeScript 与生产构建通过；在 8023 隔离预览中模拟旧 `tubPath`，`tub_1`/`tub_2` 与旧录制同时显示，Refresh 后仍正常。

## 2026-12-04 (320)

- feat(launcher): HOSTIP over WiFi——通过局域网扫描发现 ESP32 并上报本机当前 IP（Issue #625）
  - `donkeycar/launcher/server.py`：新增 WiFi HOSTIP 上报链路——`_scan_for_esp32()` 先做 80 端口快速探测、再对开放主机请求 `/api/status`，以 `mdns_host="tony-esp"`（或 MUS4 固件状态特征）识别本车 ESP32；`_report_hostip_over_wifi()` POST `http://<esp32>/api/hostip?ip=<本机IP>&key=donkey-hostip`；结果缓存 5 分钟，ESP32 IP 变化时清缓存重扫。串口 `HOSTIP|` 上报保留为兜底（无网络/老固件）。
  - `donkeycar/tests/test_launcher_hostip.py`：新增环境变量覆盖、POST URL/请求头、失败清缓存、WiFi 成功跳过串口、WiFi 失败回退串口、局域网扫描命中、缓存优先等 7 项回归；串口单测隔离 WiFi 路径。
  - 背景：用户不再接 Serial2/USB；ESP32 通过 WiFi 获知主机当前 IP，DC 的 DonkeyDrifter 按钮在主机 DHCP 地址变化后 30 秒内自动跟随。

## 2026-12-03 (319)

- fix(mypc): 局域网主机训练支持 Windows 原生 SSH，全链路在 GitHub Windows runner 实测（Issue #375）
  - `donkeycar/management/train_online.py` / `web_ui/backend/web_online_trainer.py`：连接后探测远端 shell，Windows 远端（cmd）自动改用 PowerShell 执行命令——`~` 展开走 `$HOME`、目录检查 `Test-Path`、列目录 `Get-ChildItem`、建车 `python -m donkeycar.management.base`、tar 解包与 `cd` 分号串接、资源检查 `Get-PSDrive`/`Win32_OperatingSystem`、清理 `Remove-Item`、停止训练按命令行过滤终止 python 进程。
  - `web_ui/backend/mypc_probe.py`：Windows 提示更新为原生支持（PowerShell 可用性检查）；donkey CLI 探测改模块入口，规避 conda/venv Scripts 布局差异。
  - `setup.cfg`：`[pc]` extra 按平台拆分——Linux 保持 TF 2.19 + [and-cuda]，macOS 裸 TF 2.19；Windows 锁 tensorflow==2.10.1（TF ≥2.11 无 Windows 原生轮）+ 不加 tf-keras、pandas<3（numpy<2 兼容）。
  - 新增 `.github/workflows/mypc-windows-e2e.yml` 与 `web_ui/backend/tests/test_mypc_windows_e2e.py`：windows-latest 开本机 OpenSSH Server，用真实后端代码对 127.0.0.1 跑探测 → 连接 → tub 上传 → 远程训练 → 模型回收。
  - 验证：mypc 相关单测 141 passed；Windows 全链路由新增 workflow 实测。

## 2026-11-30 (317)

- safety(updater): 安装器必须匹配组件身份与摘要（Issue #612）
  - `web_ui/backend/routers/harness_updater.py`：下载时为组件写入本地元数据（component id、文件名、来源 URL、SHA-256）；安装时优先校验元数据与摘要，旧文件仅接受唯一名称匹配，歧义或无法证明身份时拒绝执行。
  - `web_ui/backend/tests/test_harness_updater.py`：新增无关最新安装器、同组件多版本歧义、元数据摘要防篡改三类回归；修复前失败，修复后通过。
  - 验证：Harness 更新器 **37 passed**。

- fix(arena): 过期模型加载不再覆盖新选择（Issue #611）
  - `web_ui/frontend/src/pages/PilotArenaPage.tsx`：每个 viewer 增加加载 generation；模型路径/类型变化或移除 viewer 立即使旧加载失效并解除 loading，旧成功响应会卸载过期 pilot，旧失败响应不再写错误。
  - `web_ui/frontend/src/pages/PilotArenaPage.test.tsx`：新增加载 A 期间切换 B 的乱序回归；修复前选择回退到 A，修复后保留 B 并释放 A。
  - 验证：竞技场页面 **7 passed**，TypeScript 检查通过。

- fix(config): 过期自动加载不再覆盖手动选择的新配置（Issue #610）
  - `web_ui/frontend/src/hooks/useConfigAutoLoad.ts`：配置加载增加 request generation 与当前 configPath/config 身份校验；旧响应不能 setConfig、加载 tub、写 error 或结束新任务的 loading。
  - `web_ui/frontend/src/hooks/useConfigAutoLoad.test.tsx`：新增自动加载 A 未返回时手动选择 B 的乱序回归；修复前 A 覆盖 B，修复后通过。
  - 验证：配置自动加载 **18 passed**，TypeScript 检查通过。

- fix(sim-collect): 启动/轮询串行化并保持终态单调（Issue #609）
  - `web_ui/frontend/src/hooks/useSimCollectJob.ts`：启动增加同步锁与 generation；轮询同一时间只允许一个在途请求，订阅清理使旧响应失效；按 job id 过滤更新，终态不再被旧 running/409 回退。
  - `web_ui/frontend/src/hooks/useSimCollectJob.test.ts`：新增双击启动、旧轮询覆盖终态、终态后 409、轮询叠加四类回归；修复前 4 failed，修复后通过。
  - 验证：模拟采集 Hook **4 passed**，TypeScript 检查通过。

- fix(trainer): 训练启动互斥，旧恢复/SSE 不再覆盖新任务（Issue #608）
  - `web_ui/frontend/src/hooks/useTrainingJob.ts`：启动流程增加同步锁与 generation；rehydrate 应用前校验 active id、当前 job 与挂载状态；SSE 消息按 job id 过滤，停止响应也只结束原任务。
  - `web_ui/frontend/src/hooks/useTrainingJob.test.ts`：新增双击启动、乱序 rehydrate、旧 SSE 消息三类回归；修复前 3 failed，修复后通过。
  - 验证：训练 Hook **9 passed**。
- safety(drive): 键盘驾驶禁用或卸载时立即回零（Issue #607）
  - `web_ui/frontend/src/hooks/useKeyboardDrive.ts`：effect cleanup 取消 RAF、清除四键与舵角/油门引用，并发送一次 `(0, 0)`；重新启用从零开始，不再残留旧油门。
  - `web_ui/frontend/src/hooks/useKeyboardDrive.test.tsx`：新增加用中禁用、卸载两条回归；修复前均保留非零油门，修复后通过。
  - 验证：键盘驾驶 **8 passed**。
- fix(connector): 远程车辆默认家目录正确展开，启动失败不再伪装成功（Issue #605）
  - `web_ui/backend/remote_car_client.py`：远端 shell 路径引用将 `~`/`~/...` 展开为 `"$HOME"`；启动命令改为 `cd ... || exit 1`，避免 `cd` 失败被 `&& ... &` 后台化后仍写入并回显 PID；启动、停止与目录列表统一使用安全路径引用。
  - `web_ui/backend/remote_car_client.py`：选择 pilot 后因已进入车辆目录，改用相对路径 `./models/<name>`，不再依赖远端对带引号的 `~` 路径二次展开。
  - `web_ui/backend/tests/test_connector.py`：新增默认家目录展开与 `cd` 失败不被背景化回归，更新启动/停止路径断言；修复前 3 failed，修复后通过。
  - 验证：连接器 **37 passed**。

## 2026-11-30 (316)

- safety(deploy): 停止登记 Web 前核验 PID 所属 checkout 与进程身份（Issue #603）
  - `scripts/deploy_tony.py`：新增 `_registered_web_matches()`，用 psutil 校验 cwd 为目标 `web_ui/backend` 且命令行属于 Web 入口；`_stop_registered_web(port, repo)` 身份不符时拒绝终止且不清除他人登记。
  - `tests/test_deploy_tony.py`：新增无关 PID/cwd 拒绝停止与身份匹配回归；修复前登记路径无身份校验，修复后通过。
  - 验证：部署脚本 **26 passed**。

## 2026-11-30 (315)

- safety(process): Windows 进程探活改用 psutil，避免 `os.kill(pid, 0)` 终止目标（Issue #601）
  - `donkeycar/webui_instance.py`：Windows 分支使用 `psutil.pid_exists()`，POSIX 保留 signal 0 与无权限视为存活语义。
  - `tests/test_webui_instance.py`：新增 Windows 不调用 os.kill、POSIX 仍调用 signal 0 回归；修复前 Windows 用例失败，修复后通过。
  - 验证：实例复用/车辆进程守护 **41 passed, 2 skipped**。

## 2026-11-30 (314)

- security(connector): 校验 SSH 用户/主机并隔离目标参数，阻止本地选项注入（Issue #599）
  - `web_ui/backend/remote_car_client.py`：新增严格 user/host 格式校验，`ConnectorConfig` 构造即验证；ssh 使用 `-l <user> -- <host>`，rsync 仍使用已验证的 `user@host`。
  - `web_ui/backend/routers/connector.py`：配置保存与连接转换均执行校验，非法输入返回 400。
  - `web_ui/backend/tests/test_connector.py`：新增恶意 user/host、配置 400 与参数隔离回归；修复前 3 failed，修复后通过。
  - 验证：连接器 **36 passed**。

## 2026-11-30 (313)

- fix(deploy): 非 Git 目录不再继承父仓库的落后提交告警（Issue #597）
  - `donkeycar/deployment.py`：`_behind_count()` 先检查指定根目录自身 Git 元数据，无 `.git` 直接返回 None，避免 `git -C` 向上发现父仓库。
  - `tests/test_deployment.py`：既有非 Git 目录回归由失败转为通过；普通仓库、linked worktree、packed/detached ref 行为不变。
  - 验证：部署诊断 **18 passed**。

## 2026-11-30 (312)

- fix(drive): 参数加载与保存增加 revision/串行队列，避免竞态回退（Issue #595）
  - `web_ui/frontend/src/store/useDriveStore.ts`：本地修改递增 revision，加载期间发生修改则丢弃过期 GET；保存按调用顺序串行，旧慢请求不能后到覆盖新参数。
  - `web_ui/frontend/src/store/useDriveStore.test.ts`：新增加载期间改参、保存响应乱序两类回归；修复前分别会被旧 GET 覆盖、第二个 POST 过早并发，修复后通过。
  - 验证：前端全量 **514 passed / 65 files**，TypeScript 检查与生产构建通过。

## 2026-11-30 (311)

- fix(drive): 车端离线时停用驾驶快捷键，避免模式/录制假状态（Issue #593）
  - `web_ui/frontend/src/pages/DrivePage.tsx`：快捷键启用条件改为 `active && carState.online`，与模式/录制按钮的禁用条件一致。
  - `web_ui/frontend/src/hooks/useDriveHotkeys.test.ts`：新增 `enabled=false` 时 R/M/U/S/A 全部不触发回归。
  - 验证：前端全量 **512 passed / 64 files**，生产构建通过；8023 预览已启动，但本会话 Browser 面板未打开，`NATIVE_BROWSER_VIEWPORT_UNAVAILABLE`，浏览器按键实测未完成。

## 2026-11-30 (310)

- fix(trainer): 远程训练停止改为本作业 PID 精确终止，移除全局 pkill（Issue #590）
  - `web_ui/backend/web_online_trainer.py`：普通训练/续训启动时写唯一 `.dd_train_<uuid>.pid`；停止时读取该文件、校验 `/proc/<pid>/cmdline` 包含本作业脚本后 `kill -TERM`，不再按命令全局匹配。正常/异常 cleanup 删除 PID 文件。
  - `web_ui/backend/tests/test_trainer_mypc_resume.py`：续训命令必须记录 PID；停止命令不得含 pkill，必须包含本作业 PID 文件与 `kill -TERM`。修复前 2 failed，修复后通过。
  - 验证：PID/停止后端回归 **26 passed**；OnlineTrainer 工作区/退出码 **13 passed**。

## 2026-11-30 (309)

- fix(trainer): pending 任务可停止，构造窗口不再 resurrect 远程训练（Issue #589）
  - `web_ui/backend/trainer_engine.py`：`stop_job()` 接受 pending/running；local/online/mypc/resume/install 启动前检查 stopped；online 与 resume worker 在构造完成后、run 前检查 stop_event。
  - `web_ui/backend/tests/test_trainer_mypc.py`：新增 pending 停止与阻塞构造器期间停止回归；修复前 pending 被忽略且构造后仍 run，修复后通过。
  - 验证：mypc/resume/install 相关 **85 passed**。

## 2026-11-29 (308)

- safety(actuator): PWMThrottle 恢复标准 `[-1,1]` 控制量纲（Issue #587）
  - `donkeycar/parts/actuator.py`：`MIN_THROTTLE/MAX_THROTTLE` 从 ±100 改为 ±1，满量程正确映射到标定 max/min pulse，越界仍钳制。
  - `donkeycar/tests/test_actuator.py`：新增满量程、半量程、越界与 shutdown 回中回归；修复前 `run(1)` 仅输出 371，修复后输出 500。
  - 验证：执行器 **30 passed, 2 skipped**（非 Raspberry Pi 硬件用例）。

## 2026-11-26 (310)

- fix(drive): 刹车踏板在模拟器上倒不了车——RC 扳机语义统一到模拟器分支 + B4 急停独立 `estop` 字段
  - **现象**：方向盘模拟器踩刹车仍不能倒车。**根因**：模拟器分支把 brake 接到 gym hand brake
    通道（hand brake 只把车按在原地，永不倒车），而方向盘没有负油门输入——模拟器上没有任何
    倒车手段。真车分支的 t-b 合成（负油门=刹车/倒车）此前只在真车注册。
  - **修复**：`ThrottleBrakeMerge`（brake 从 throttle 扣除后覆盖 'throttle'，RC 扳机语义，
    与键盘 K 一致）改为**模拟器/真车统一注册**：同时把 'brake' 归零，gym hand brake 只保留给
    急停用——否则踏板刹车与负油门倒车力互相拉扯（hand brake 把车按在原地，倒不了车）。
    现在踩刹车（无油门）→ 合成 -b → 模拟器/真车都倒车。
  - **协议新增 `estop` 字段**（B4 急停锁存与踏板刹车分离）：合并件 estop 覆盖在最前——油门
    归零 + brake=1（模拟器 hand brake 刹停保持；真车无独立刹车通道，仅切断动力）。没有这个
    字段，急停帧 (throttle=0, brake=1) 会被 t-b 合成成**锁存满油门倒车**（安全隐患，正是本
    修复若不带 estop 就会引入的回归）。桥 9→10 元组（estop 追加末位，前 8 位语义不变）；
    estop 与 brake「缺失即释放」相反——**显式字段才更新**（漂移 AUTO/按钮帧不解除锁存，
    fail-safe），estop=true 即使全零值也算主动驾驶意图（后台页签可抢占驾驶权急停）。
  - ⚠️ **已有车端项目升级必读**（对照 `donkeycar/templates/complete.py` 手动同步 3 处 + 重启；
    **本条取代 (308) 升级清单第 ④ 步**——ThrottleBrakeMerge 位置已变）：
    ① `DriveApiBridge` outputs 末位补 `'user/estop'`（10 元组）；② `ThrottleBrakeMerge.run`
    改签名 `(self, throttle, brake, estop=None)` 返回二元组（estop 时 `(0.0, 1.0)`，否则
    `(clamp(t-b), 0.0)`）；③ `V.add(ThrottleBrakeMerge(), inputs=['throttle','brake','user/estop'],
    outputs=['throttle','brake'])` 从 `add_drivetrain` 真车分支**移到 `drive()` 油门平滑之后
    无条件注册**。`simulator.py` 模板同款接线（basic.py/square.py 无刹车管线，暂不在范围内）。
  - **验证**：模板守护断言重写（merge 无条件注册先于真车分支守卫 + estop 输入/输出对齐 +
    10 元组 outputs 字符串）；桥新增 estop 锁存用例（sticky / 显式解除 / fail-safe 真值）；
    后端新增 estop 转发用例；mycar 车端同步打补丁并实测链路数学。

## 2026-11-26 (309)

- feat(drive): 方向盘力反馈（MOZA R3 串口振动）+ wheel profile 服务端持久化
  - **车端 FFB**：新增 `donkeycar/parts/moza_serial.py`（rs21 帧构造 + 设备写入层，WheelLink
    `Rs21Frame.cs`/`Rs21SerialFfbDevice.cs` 生产实现的字节级移植）与 `donkeycar/parts/wheel_ffb.py`
    （`WheelFfb` Part：gym 遥测速度/碰撞 → 路面纹理颤动 + 碰撞猛震脉冲，30Hz 图案流/停止流
    语义逐条对齐 C# 版）。效果参数（载波 22–40Hz、脉冲 220ms/400ms 冷却）为初值，实机手感
    待标定，增益在 profile ffb 段微调。
  - **安全/降级语义**：停止帧字节 6=01（关效果立即断力；全零帧会被基座忽略、衰减 0.5~1s，
    2026-11-17 抓包实锤）；串口被 MOZA Pit House/MOZADeviceService 独占时自动降级 + 5s 重试，
    FFB 不可用绝不影响控制回路；裸打开端口不调 SetCommState/termios（Windows 裸 CreateFileW /
    POSIX os.open，协议文档 §1「复放时不要动配置」）。
  - **wheel profile（schema v2）**：轴映射/按钮/死区/FFB 增益统一到 `<car>/wheel_profile.json`
    （`docs/spec/wheel-profile.schema.json` 为三端共享契约：Web 校准向导 / 车端 WheelFfb /
    后续 WheelLink）。Web 端 `useWheelProfileSync`：configPath 就绪即 hydrate（服务端为权威，
    localStorage 降为离线缓存），修改防抖 800ms 写回；后端 `GET/POST /api/config/wheel_profile`
    规范化（缺省/钳制/未知键丢弃）后落盘。WheelSimPanel 新增「力反馈」配置区（开关/串口/
    总增益/分效果增益）。按钮部分数组按位解析（缺位/非法=-1 未绑定），双实现语义已对齐。
  - **接线**：`complete.py` 的 `add_simulator`（gym 分支）注册 `WheelFfb`（threaded，**无
    inputs/outputs——不参与 Memory 元组契约**，存量 manage.py 无需 8→9 元组类同步）；cfg
    新增 `WHEEL_PROFILE_PATH`（默认 wheel_profile.json，Part 热更新免重启）。
  - ⚠️ **已有车端项目升级（可选，仅需要力反馈的车）**：对照 `donkeycar/templates/complete.py`
    手动补两处：① `add_simulator` 内 `V.add(SimConnectionState(gym)...)` 之后加 WheelFfb 注册块；
    ② config.py/myconfig.py 加 `WHEEL_PROFILE_PATH = "wheel_profile.json"`。不补不影响现有功能
    （方向盘输入源不受影响）。
  - **验证**：`test_moza_serial.py` 25 例（golden 帧/节流/停止流/脉冲覆盖/关闭收尾）+
    `test_wheel_ffb.py` 27 例（效果映射/冷却/降级重试/热更新/生命周期）+
    `test_template_wheel_ffb_wiring.py` 3 例（AST 守护断言）+ 后端 `test_config.py` 新增 3 例；
    前端 wheelSimMapping/useWheelProfileSync/WheelSimPanel 新增 13 例，全绿。
  - 注：`simulator.py` 独立模板与真车分支暂未接 FFB（真车待 MUS4 遥测适配器）；方向盘
    回正力/路感需先逆向 R3 转向扭矩命令族（WheelLink 协议文档 §5.3 未解问题），本条目仅
    覆盖振动类效果。

## 2026-11-25 (308)

- feat(drive): 方向盘模拟器输入源——方向盘转向/油门/刹车踏板 + 4 功能按钮 + 交互式校准向导
  - 虚拟摇杆窗口输入源新增「方向盘模拟器」（浏览器按 HID 游戏手柄识别，Gamepad API 读取）；
    WheelSimPanel 完整可视化（盘面旋转/双踏板条/按钮点亮/轴与按钮校准）；B1 录制 / B2 复位 /
    B3 切换模式 / B4 急停锁存（油门归零+刹车踩满，再按解除）。
  - 交互式校准向导（仿手柄向导）：识别转向轴 → 确认方向 → 识别油门/刹车踏板（自动记录
    松开中位与踩下方向）→ 顺序绑定 B1-B4（按下即捕获，可跳过）→ 静置采样死区；首次连接
    未校准设备自动弹出。
  - **协议新增 `brake` 字段**（WS 白名单/驾驶仲裁 → `drive_api_bridge` 9 元组 `user/brake` →
    `DriveMode` 输出 `brake`）：模拟器分支直连 DonkeyGymEnv 的 hand brake 通道；真车分支经
    新增 `ThrottleBrakeMerge` 从 throttle 扣除（RC 扳机语义，负油门=刹车/倒车，与键盘 K 一致）。
    `gym_donkeycar` 配套修复 `take_action` 转发 action[2]（此前 brake 被静默丢弃）。
  - ⚠️ **已有车端项目升级必读**：`createcar` 复制的 manage.py 不随包升级更新，需手动同步
    4 处（对照 `donkeycar/templates/complete.py`）：① `DriveApiBridge` 的 `outputs` 末位补
    `'user/brake'`（9 元组）；② `DriveMode.run` 增 `user_brake/pilot_brake` 参数并输出三元组
    `('steering','throttle','brake')`，`V.add` inputs 补 `'user/brake','pilot/brake'`；③ 新增
    `ThrottleBrakeMerge` 类；④ `add_drivetrain` 真车分支开头 `V.add(ThrottleBrakeMerge(),
    inputs=['throttle','brake'], outputs=['throttle'])`。不同步则踩刹车无反应（brake 在
    位置配对处被静默截断）。
  - **验证**：前端 582 测试全绿（新增 wheel-sim/向导/面板约 40 项）；车端模板契约测试
    27 项全绿（含新增 ThrottleBrakeMerge 守护断言）；gym wiring 位置对齐测试通过。


## 2026-11-29 (307) — v0.1.3

- feat(web): 上位机一键自动更新（Issue #562）——后台查 GitHub Releases 新版本并自动 `git fetch` 暂存，顶栏版本徽章升级为更新胶囊，用户点一下「重启安装」才 `git checkout` + 重建前端 + 重启后端；直接重启设备时下次启动自动应用 pending 更新；设置面板可选 Stable / Beta 来源
  - **后端（`web_ui/backend/routers/harness_updater.py` + `main.py`）**：Stable 取 `releases/latest`，Beta 取 semver 最新 prerelease（规避 GitHub created_at 乱序）；项目状态持久化于 `~/.donkeycar/harness_updater.json` 的 `project_update`（idle/checking/available/fetching/staged/installing/restarting/error）。发现新版本自动 `git fetch --tags origin`，只暂存 tag、不改工作树；安装前强制工作树干净，拒绝覆盖未提交改动；checkout 后 `npm run build`，通过 `os.execv` 重启当前 uvicorn 进程并保留实际 host/port。启动 lifespan 检查 pending 状态，自动完成断电重启后的安装。
  - **API**：`GET /api/harness/status` 增加 `project_update`；新增 `POST /api/harness/project/channel`（stable/beta，持久化并立即触发后台查新）；既有 `POST /api/harness/install-update` 的 `kind=project` 从 manual 提示替换为真实安装。
  - **前端**：`VersionBadge` 增加 1s/5s 自适应状态轮询；fetching 显示不确定进度（git fetch 无精确字节百分比），staged 显示「重启安装 vX.Y.Z」并弹确认框；`HarnessPanel` 增加 Stable/Beta 分段切换与状态提示；zh/en 文案齐全。
  - **发布约定**：tag 与 `donkeycar/_version.py` 一致；`publish-pypi.yml` 构建 wheel/sdist 后自动创建 GitHub Release——tag 提交仅在 Tony 时为 prerelease，已进入 main 时为 stable/latest；PyPI 发布保持原逻辑。
  - **验证**：后端 `test_harness_updater.py` 34 项；前端 `VersionBadge` 6 项 + `HarnessPanel` 渠道切换；TypeScript check 通过；三棵测试树与 Linux 隔离验证按仓库流程执行。
## 2026-11-29 (306)

- fix(donkeycar): 工具层遗留审计 2 处——run_shell_command 管道死锁与 stderr 类型不一致；legacy Tub 重开索引跳号（Issue #564）
  - **`utils.run_shell_command`**：先 `proc.wait()` 后读双管道——子进程写满 64KB 后写阻塞、父进程 wait 超时；`kill` 后直接 readlines 可能卡死。改两路 pipe 各自后台 drain、主线程 wait(timeout)，超时 kill 后 wait；stderr 与 stdout 统一 decode str。行为验证：子进程双路各写 200KB，函数正常返回 200001 字符/行。
  - **`parts/datastore.py legacy Tub.put_record`**：`__init__` 将 `current_ix` 设为「下一条记录索引」，`put_record` 每次先 `+=1` 且返回推进后的索引，而 `make_file_name()` 默认使用 `current_ix`——重开后 JSON 写 N、图片写 N+1，下一记录跳 N+2。改 `record_ix = current_ix`，写完推进并返回本次索引。行为验证：新 tub 返回 0、重开返回 1，record_0/1 与图片 0/1 对应连续。
  - **验证**：双管道 200KB + legacy Tub 重开行为实测通过；`py_compile`；相关测试随 PR 跑全量。

## 2026-11-29 (304)

- fix(launcher,platform): Issue #578 平台与进程审计一批——Kimi pid 探活与启动锁、就绪进程优先、损坏模型隔离、PTY 短写、跨平台发现与浏览器失败反馈
  - **Kimi Windows探活**：复用共享 `_pid_alive`（Windows OpenProcess/GetExitCodeProcess），绝不在 Windows 调 `os.kill(pid,0)`（该信号会 terminate）。启动复用检查→spawn→登记统一 `_LAUNCH_LOCK` 串行化。
  - **就绪判定**：Kimi/DSH 捕获 URL 前先 `proc.poll()`；进程已退出即失败，不再把残余 banner 里的 URL 登记为存活实例。
  - **损坏模型**：已有本地模型先校验，坏件隔离为 `.bad` 后重新下载；下载后仍坏则隔离并抛 `RuntimeError`，不继续训练流程。
  - **跨平台发现**：`dc_discovery._local_lan_ip()` 优先 `detect_lan_ip()`，再 UDP route/Powershell，不再依赖 Linux-only `hostname -I`。
  - **PTY 短写**：`TerminalSession.on_input` 循环写尽，处理 EINTR/EAGAIN/短写，粘贴数据不再静默截断。
  - **浏览器失败反馈**：`webbrowser.open()` 返回 False 时打印手动 URL，不再误报已打开。
  - **验证**：Issue #578 平台/进程目标套件 **202 passed**；全量相关 Kimi/DSH/Terminal/发现/模型套件随 PR CI。

## 2026-11-29 (303)

- safety(launcher,tui): 审计修复 6 处——备份失败仍删数据、tar 链接越界、Origin null 信任、DSH 临时凭据、模型名覆盖、备份重复递归（Issue #573）
  - **Clear Data 备份失败中止**（`management/tui.py`）：用户请求备份后 `make_archive`/备份目录创建失败仍继续移动/删除 data；现失败立即记录并返回，原数据不动。launcher `_clear_data(backup=True)` 原本已正确中止，保持。
  - **tar 恢复链接/特殊成员拒绝 + staging**（`launcher/server.py` + `management/tui.py`）：原 launcher 只查绝对路径/`..`，`tar.extract` 可跟随 `pivot -> /tmp` + `pivot/file` 越界；TUI 虽拒链接但直接解压到 data，失败回滚会把旧目录嵌进新目录。两边统一仅允许普通文件/目录、校验 resolved 路径，在独立 staging 解压/校验/迁移成功后替换 data；失败只删 staging，原数据不变。
  - **`Origin: null` 免令牌信任**（`launcher/auth.py`）：sandboxed iframe/file-origin 可带 `Origin: null` 跨源调用本机有状态接口；现 null 视为敌对，仅显式有效 token 放行，Cookie 不免 token。
  - **DSH 临时补丁/凭据私有化**（`launcher/dsh_web.py`）：共享 `/tmp` 固定补丁文件可被预建 symlink 重定向，token 入口 `.tmp` 未强制 0600；改每用户 `~/.donkeycar/dsh_web` 0700 + `mkstemp`/0600/原子替换，兼容读取旧入口登记，Windows 不用 `fchmod`。
  - **自动模型分配识别所有产物**（`launcher/server.py` + `management/tui.py`）：原只认 `pilot_N`（TUI 另认 .h5），.keras/.ckpt/.onnx 不计数导致覆盖旧模型族；统一按 `pilot_N.*`/目录 stem 取 max+1。
  - **备份递归重复归档**（`launcher/server.py` + `management/tui.py`）：`os.walk` 内 `tar.add(dir)` 默认 recursive=True，随后又遍历子目录/文件重复添加；改目录 `recursive=False`，文件逐项添加。
  - **验证**：相关 launcher/TUI **207 passed**；根 `tests/` **621 passed, 2 skipped**（3 个 gym 环境收集错误为既有基线）；`web_ui/backend/tests` **769 passed, 3 skipped**；`donkeycar/tests` **715 passed**，9 个失败均为既有 terminal/console-script/tui 环境基线 + 1 个 gym 收集错误。新增 Origin null、DSH 0600/0700 与 symlink、tar 越界/原数据不变、备份成员唯一、Clear Data 备份失败保留数据、模型扩展名/目录递增等回归。

## 2026-11-29 (305)

- fix(template,cli): 模板/管理审计 7 处——Arduino 单位、square 模式名、远程训练参数、缺 tub/channel/config 守卫、makemovie salient 无模型
  - `arduino_drive.py`：标准 `-1..1` steering/throttle 缩放为 ArdPWM 的 `-100..100`（新增 Lambda + 输入名 `arduino/angle/throttle`），主模板已有同款 ScaleToArdPwm，不再回放不同单位。
  - `square.py`：`pilot_angle` 模式名改为完整模板统一的 `local_angle`。
  - `train_online.py`：远程训练模板参数改 `--tubs ./data`，与实际 `train.py` docopt 一致。
  - `base.py`：tubplot/histogram/evaluate/train 缺 `--tub` 时直接拒绝并提示，避免 join/解引用 None；calibrate 的 Arduino/PCA9685 均校验 `--channel`，无效值直接退出。
  - `makemovie.py`：`--salient` 缺 `--model` 时立即打印帮助并 return，不再继续生成普通视频。
  - `load_config()` 缺文件/解析异常返回 None 的命令已补守卫，拒绝继续解引用。
  - 新增源码契约测试：12 passed（模板缩放/模式/远程参数/缺参守卫/salient/config）。

## 2026-11-29 (302)

- fix(tub): 异步写满队只丢记录，换 tub 控制命令不再被后续记录顶掉（Issue #575）
  - `donkeycar/parts/tub_v2.py`：满队时在 Queue 锁内检查队首；仅 `record` 出队并计数，队首为控制命令时等待队列腾空以保持顺序。普通记录积压仍非阻塞丢旧。
  - `donkeycar/tests/test_tub_writer_async.py`：新增 `queue_size=1` + 阻塞首写 + `run/new_tub/run` 确定性回归；修复前新 tub 不存在，修复后控制命令保留且后续记录写入新 tub。
  - 验证：异步 writer、同步 writer、rotator 与 v2 存储相关 **14 passed**。

## 2026-11-29 (301)

- safety(actuator): ArdPWMThrottle 关闭时写标定零油门停车帧（Issue #572）
  - `donkeycar/parts/actuator.py`：shutdown 先切 user 停更新，同步 `throttle_val/controller.throttleCmd=zero_pulse`，在 `Arduino.ard_lock` 内写 `zero_pulse:当前 steeringCmd`；串口失败 best-effort 告警，不掩盖关闭流程。
  - `donkeycar/tests/test_actuator.py`：新增非零油门关闭后最后帧必须为标定 `7:30` 的回归；修复前仍为 `62:30`，修复后通过。
  - 验证：执行器测试 **29 passed, 2 skipped**（非 Raspberry Pi 硬件用例）。

## 2026-11-29 (300)

- safety(drive): 车端控制值校验有限性与量纲，非法消息整条归零（Issue #570）
  - `donkeycar/parts/drive_api_bridge.py`：angle/throttle 必须为 `[-1,1]` 内有限数，两个字段解析成功后一次性提交；类型错误、NaN/Inf、越界均拒绝并清零，避免满油门与旧值残留。
  - `donkeycar/tests/test_drive_api_bridge.py`：将原“畸形字段保留旧值”断言改为安全归零，覆盖字符串/对象/None/NaN/±Inf/越界/半更新/合法边界恢复；修复前失败，修复后通过。
  - 验证：Drive API 控制、遥测与令牌相关 **89 passed**。

## 2026-11-29 (299)

- fix(train): 远程训练读取 SSH 退出码，非零退出禁止继续下载模型（Issue #568）
  - `donkeycar/management/train_online.py`：训练通道结束后调用 `recv_exit_status()`；非零退出记录含退出码与末尾错误信息的日志并抛 `RuntimeError`，阻止 `run()` 继续下载。退出码为 0 时保留原文本判断行为。
  - `tests/test_online_trainer_training_exit.py`：新增非零退出抛错且确实读取退出码、零退出保持原行为两类桩通道回归；修复前非零用例不抛异常，修复后通过。
  - 验证：远程训练退出码与工作区测试 **13 passed**。

## 2026-11-29 (298)

- fix(tui): Drive 监控结束后幂等停止本次启动的车辆进程（Issue #566）
  - `donkeycar/management/tui.py`：`execute()` 的 `finally` 统一调用 `stop_processes(processes)`，覆盖 Web 正常退出/崩溃、ESC 与异常路径；复用已有 Web 时只停止本次车辆进程，重复调用保持幂等。
  - `donkeycar/tests/test_tui_drive.py`：新增 Web 正常退出而车辆仍运行时，车辆必须收到停止信号的回归；修复前 `terminated=False`，修复后通过。
  - 验证：新增回归通过；TUI Drive + 备份恢复共 **32 passed**，另 2 项 Drive URL 测试因当前鉴权 token 环境前置与既有基线一致失败，与本次进程清理 diff 无关。

## 2026-11-29 (297)

- safety(drift): 自动接管中停止相机先交还人工，退出 AUTO 并下发零油门（Issue #553）
  - `web_ui/backend/drift_engine.py`：`stop_camera_loop()` 在停线程/释放相机前，若 AUTO 活跃则触发看门狗，复用既有 IDLE 迁移与 `car_mode=0/throttle=0` 安全下发；非 AUTO 预览停止不碰车。
  - `web_ui/backend/tests/test_drift_engine_watchdog.py`：新增 AUTO_ENGAGED 停止循环后状态必须为 IDLE、安全消息必须送达的回归；修复前停留 AUTO_ENGAGED 且无消息，修复后通过。
  - 验证：漂移引擎/看门狗/路由/控制仲裁相关 **65 passed**。
## 2026-11-29 (296)

- fix(donkeycar): 遗留审计项 4 处——keras 优化器 Keras 新 API 崩溃、ZMQ/CSI 关闭路径失效、FrequencyLogger 计数丢失与无界增长（Issue #560）
  - **`parts/keras.py set_optimizer`**：`decay=` 在本仓锁定 TF 2.15/Keras 2.15 的新优化器上直接 `ValueError`（训练前设置优化器即崩，本地实测复现）、`lr=` 弃用告警——改 `learning_rate=rate`；`decay != 0` 显式告警并忽略，签名保持向后兼容。
  - **`parts/network.py ZMQValuePub.shutdown`**：原实现新建无关 context 并 destroy，自身 PUB socket 从未关闭（fd 泄漏）；`__init__` 保存 context，shutdown 改 `close(linger=0)` + `term()` 自己的 context。本地无 pyzmq，仅编译级验证。
  - **`parts/camera.py CSICamera.shutdown`**：`del self.camera` 只解除引用不释放设备（GStreamer 管道滞留）；改 `release()` 后置 None。
  - **`parts/fps.py FrequencyLogger`**：窗口滚动时当前调用未计数（每窗口丢 1 帧），改先计数再滚动；`fps_list` 无界增长改 `deque(maxlen=3600)`（保留最近 1 小时）。行为实测：25 帧 @20Hz → fps=20、列表有界。
  - **验证**：根 `tests/` + `donkeycar/tests` 全量跑，失败集与既有环境基线一致（console-script ×4 / tui_drive ×2 / launcher_terminal ×2），无新增回归。

## 2026-11-29 (295)

- fix(donkeycar): 核心包审计修复 ~40 处——控制/外围部件失效路径、数据处理、四元数数学、nmcli 注入等
  - **控制与执行器**：`StepSpeedController.run` 增速分支为死代码（`elif speed > target_speed` 复制粘贴，低于目标速度永不加速）；`RCReceiver.shutdown` 用 `Channel` 对象当 `cbs` 下标（必 TypeError，pigpio 回调每跑一次泄漏一批）；`RC3ChanJoystickController.on_steering/on_throttle` 判内建 `reversed` 而非参数 `reverse`（False 仍反向）；`PWMSteering.shutdown` 注释「回中」实际发 0 脉宽（丢信号，车轮停在偏转位），改为中位脉宽；`PWMSteering/PWMThrottle.update` 热循环无延时（threaded 常驻线程满速重写 I²C/PWM 总线），补 10ms 节拍；`ServoBlaster` 构造器缺 `min/max` 参数（存了内建函数，shutdown 必 TypeError）；`RoboHATDriver.shutdown` 关 `self.serial`（属性是 `self.pwm`，串口句柄泄漏）。
  - **传感与遥测**：`GpsPosition` 缺 `self.` + 错属性名（部件完全不可用）；`RPLidar2.__init__` 引用未定义 `args`（构造即 NameError）、`run_threaded` 返回 `np.argsort` 的索引排列而非距离值；`RealSense435i` `(height != height)` 恒 False（请求非默认高度时 resize 永不触发，下游形状错）；`MqttTelemetry` 用 numpy 2.x 已移除的 `np.asscalar`（异常被吞，numpy 遥测全部静默丢失），改 `.item()`；`ArduinoEncoder` 用 `__init__` 局部导入的 `OdomDist`（update 线程即死）、`AStarSpeed` 对可为 None 的正则组取 len；`OakD` 自测实例化不存在的 `OakDLite`；`Serial2Test.scan_ports` 的 RTT 恒等于 `timeout*1000`（写帧前记 t0 实测）。
  - **图像与显示**：`ImgCrop.run` 把 `(H, W)` 当 `(W, H)`，非方图裁错轴；`CvCam.poll` 同类转置（正确尺寸帧也触发逐帧 resize）；`Graph.run` 空载荷 `x` 未定义（车辆循环即崩），预置 `x = self.prev`；`OLEDPart.update` 全帧 I²C 刷新无节拍，补 0.5s；`load_pil_image/load_image_sized` 在异常处理器里用 Python 3 不存在的 `e.message`（损坏图片令处理器自身 AttributeError）。
  - **数据与生命周期**：`Manifest` 的 `atexit` 钩子强引用闭包且 `close()` 不注销——每个 tub 存活到进程退出、未关闭句柄滞留，并触发误导性「Unexpected closing manifest」错误日志；改为保留 `_exit_hook` 引用并在 `close()` 中 `atexit.unregister`（未关闭 tub 的退出自动保存语义保留）。`TubDataset` 只读打开仍创建 `images/` 目录（只读挂载即 PermissionError）；`delete_last_n_records(0)` 因 `[-0:]` 语义删光整表；`TubTimeStacker.get_record` 吞掉加载失败后仍解引用 `json_data`（UnboundLocalError）；`train_test_split` 直接 `pop` 调用方列表（训练管线缓存的 records 被清空），改复制后操作；`donkey plot` 的 `plot_predictions` 从不 `close()` dataset；`ImageTransformations` 用 `+=` 原地改写 config 共享列表（重复构造 transformer 翻倍）；`load_img_transform_json` `except e:` 触发 NameError 掩盖真实错误。
  - **数学与协议**：`la.Quat` 三连——`conjugate` 复制粘贴（-y 两次、z 未负）、`inverse` 是整体取负（同一旋转而非逆，改共轭）、`multiply` 乘序颠倒（算成 q2⊗q1，改标准 Hamilton q1⊗q2）；`PIDController` 积分项量纲错误（`Ki·dt·Σe`，改 `Ki·Σ(e·dt)`，现有 PID 整定值如沿用需按新口径复核增益）；`Vehicle.remove` 对 entry-dict 列表直接 `remove(part)` 必 ValueError；`LineFollower.run` None 图分支返回 4 值与正常 3 值不一致（Memory 按位置映射会把 False 写进图像槽）。
  - **安全**：`provisioning.WifiManager.connect` 把串口来的 SSID/密码字符串插值进 `shell=True` 的 nmcli 命令（合法密码含 `'`/`$()` 即破坏命令或任意执行，进程通常 root）——改 argv 列表 `shell=False`。
  - **兼容**：`utils.scale` 用 Pillow 10 已移除的 `Image.ANTIALIAS`（repo 锁 pillow 13.0.0，现调用即崩），改 `Image.Resampling.LANCZOS`；`FastAIInterpreter.predict` 多输入路径丢 batch 维；`TensorRT.predict_from_dict` 对 dict 输出取 `.numpy()`（键是字符串）改 `.values()`；`utils.my_ip` 泄漏 socket；`utils.most_recent_file` 用 `min(getctime)` 返回最旧文件；`Memory.__setitem__` 多键赋值时 `value = tuple(key)` 覆盖真值。
  - 审计记录（本批未修，需另行设计/评估）：`keras.py set_optimizer` 传 Keras 3 已移除的 `lr=/decay=` 参数；`run_shell_command` 返回 bytes err 且可能管道死锁；legacy `Tub.put_record` 重载后索引双跳；`ZMQValuePub.shutdown` 销毁新建 context（无效）；`FrequencyLogger` 每秒丢一次计数且 fps_list 无界；`CSICamera.shutdown` `del` 而非 `release()`。
  - **测试可靠性（`tests/test_drive_api_bridge.py`）**：时钟同步测试的 RTT 断言容差 1.5ms 在共享 CI runner 上被事件循环调度噪声反复击穿（实测差值 47–58ms，macos 跑道三连挂、本地/ ubuntu 恒绿），已三度阻塞无关合并；样本间距放宽至 ≥40ms、容差放宽到 25ms——错选 min-RTT 样本的误差 ≥40ms，回归检出力不变。
  - **验证**：根 `tests/` 606 passed（3 个 gym 收集 error 为既有环境基线）；`web_ui/backend/tests` 766 passed；`donkeycar/tests` 全绿（详见 PR）；全部改动文件 `py_compile` 通过。

## 2026-11-29 (293)

- fix(web): 后端审计修复 12 处——事件循环阻塞、停车指令 2s 死等、SSE 互偷、凭据落盘、SSH 线程自旋等
  - **停车指令 2s 死等（`routers/drift.py` + `drift_engine.py`）**：`POST /session/stop`（async handler）直接调 `drift_engine.stop()`，AUTO 态会同步走 `send_sink` → `run_coroutine_threadsafe`，而该调用正阻塞在同一事件循环里 `fut.result(2.0)`——协程永远排不上，必然空等 2s 超时：后端冻结 2s、停车指令（car_mode=0/零油门）延迟 2s 下发、且误计一次下发失败。改为 `await asyncio.to_thread(drift_engine.stop)`（与同文件 camera start/stop 的 #503 模式一致）。配套：`start()` 补 `_consecutive_send_failures` 复位——上一会话残留计数 + 新会话头几帧偶发失败会立刻凑满看门狗门限（3 次）造成假「连续失败交还人工」。
  - **事件循环阻塞四处（`routers/harness_updater.py` / `connector.py` / `ai_config.py`）**：`/harness/catalog`（3×15s CLI 版本探测子进程）、connector 的 `/status` `/remote/list` `/remote/tubs` `/remote/models`（SSH 子进程 8–15s）、ai_config 的 device-code/poll/test（urllib 8–30s）都在 async handler 内同步执行，慢主机/不可达目标会冻结全部 API/WS/控制转发；统一改 `await asyncio.to_thread(...)`（与 router 内其余端点既有模式一致）。
  - **SSE 互偷（`simcollect_engine.py` + `routers/simcollect.py`）**：全部订阅者共享单个 `asyncio.Queue`，多标签页/刷新竞态下事件被先到者偷走，丢失终态 `status` 的那条流永久 keep-alive 泄漏（#502 在 trainer/connector 修过同类，此处漏网）。改 per-subscriber 队列扇出（`subscribers` set + `_publish` 投递，断开 finally 退订）。
  - **凭据落盘（`frontend/src/store/useStore.ts`）**：`partialize` 把 `trainerOnlineConfig`/`trainerMyPcConfig`（含 SSH `password`）原样写入 localStorage，违反后端「密码只在会话内传递，不落盘」约定；持久化时剥掉 `password`，刷新后需重新输入。
  - **drive ws 非对象 JSON 崩连接（`routers/drive.py`）**：合法 JSON 但非对象（`[1]`/`"x"`/`null`）令 `msg.get` 抛 `AttributeError`，越过 `(WebSocketDisconnect, RuntimeError)` 清理逻辑，残留死 `client_ws`/`car_ws`；两处消息解析补 `isinstance(msg, dict)` 忽略。
  - **远程训练停止后线程自旋（`web_online_trainer.py`）**：`abort_remote()` 关闭 SSH 后 `_stream_remote_training` 的 `while not exit_status_ready()` 在已关闭通道上永假，10Hz 空转到底——每次停止泄漏一个自旋线程；循环内补 `_abort_requested / channel.closed` 检查并抛「训练已被用户停止」（与 pre-train 阶段同语义）。
  - **WebRTC 恢复流漏管（`drift_webrtc.py`）**：`disconnected` 即从 `_pcs` 丢弃（有意防泄漏，注释明示），但断连恢复（ICE 重启/瞬断恢复）后不再被跟踪，`close_all()` 关不到这条 60fps 采集流；补 `connected` 时重新 `add`。
  - **mDNS 白等 2.5s（`routers/trainer.py`）**：`browse_done` Event 从不被 set，`/mypc/client-info` 每次都白等满超时；首个服务发现后 0.5s（收突发窗口）即提前结束。
  - **tub 生命周期（`routers/tub.py`）**：`delete_session` / `ai_clean_execute` 直接覆盖全局 `current_tub`（旧实例从不 close，句柄泄漏）；且先 close 后构造，构造失败留下「已关闭的 current_tub」让后续 tub 操作全部 500。改为先构造成功再关旧换新，失败时旧 tub 保持有效。
  - **myconfig.py 键误伤（`routers/config.py`）**：`startswith(key)` 匹配会把 `LEARNING_RATE_DECAY` 当成 `LEARNING_RATE` 改写/删除；改键边界正则 `re.escape(key)\s*=`（update 两处 + 删除分支）。同文件 myconfig 读写补显式 `encoding="utf-8"`（同批：`drive.py` 的 `selected_model.json` 写入亦补，Windows 非 ASCII 模型名不再 `UnicodeEncodeError`）。
  - **snapshot TOCTOU（`drift_engine.py`）**：`self.recorder.frames_written if self.recorder` 检查与访问之间 recorder 可被 stop 线程置 None → AttributeError 500；改单次取局部。
  - **死代码层缺 import（`services/harness_updater.py`）**：`_component_or_404` 引用未导入的 `HTTPException`，首个消费者即 NameError；补导入。
  - 审计记录（本批未修，需另行设计）：①`routers/config.py` `/select_directory` 在 Starlette 线程池线程建 `tk.Tk()`（macOS 主线程约束，并发请求双 Tk 根已知崩溃源）；②`web_online_trainer.py` 各任务用 `os.chdir` 改进程级 CWD 且靠线程内恢复，双任务并发会互踩相对路径。
  - **验证**：全量 pytest **611 passed, 2 skipped**（+3 环境性 gym 收集错误为既有基线，与本次改动无关）；改动模块 `py_compile` 全过；前端 `npm run check` 本地 worktree 无 node_modules 未跑，改动为 6 行 TS 对象展开（`password: ''` 覆盖同型字段），构建验证随 CI。

## 2026-11-29 (294)

- fix(scripts): 相机后端平台自适应 + 延迟实测部分范围不再给端到端假判定
  - **CAP_DSHOW 平台修复（`calibrate_field_homography.py` / `calibrate_overhead_camera.py` / `measure_loop_latency.py`）**：三处 `cv2.VideoCapture(..., cv2.CAP_DSHOW)` 写死 Windows 专用后端，macOS/Linux 上 capture 直接打不开、脚本一律「无法打开相机」退出；改 `sys.platform == "win32" ? CAP_DSHOW : CAP_ANY`（Windows 现场行为零变化，非 Windows 恢复可用）。
  - **`measure_loop_latency.py` 判定口径（`verdict_for`）**：旧实现在只测部分段时（如仅 `--server`），未测段按 0ms 参与合计后照样打印「端到端 P95 估计 ≈ Xms（预算 ~100ms）✅ 预算内」——用残缺数据给完整回路的假判定（部分求和本身是 `summarize_total_p95` 的既定语义并有测试锁定，问题只在判定行）。抽出 `verdict_for`：三段齐备才给端到端判定与 ✅/❌；部分范围打印「部分范围 P95 估计」并明确列出缺口，退出码 0（测量成功）但不打预算通过标记；nan 段「无有效样本」语义不变。模块 docstring 同步。新增 5 项 `verdict_for` 测试（全范围通过/超标、两种部分范围无判定、nan 段）。
  - **验证**：`tests/test_measure_loop_latency.py` 16 passed；三个脚本 `py_compile` 通过。

## 2026-11-29 (292)

- security(web): 拒绝 `Origin: null` 免令牌访问，堵住沙箱页调用本机 API（Issue #551）
  - `web_ui/backend/auth.py`：仅 Origin/Referer 缺失保留兼容；显式 `null` 视为不干净，回环免令牌与 Cookie 路径均拒绝，显式有效令牌仍放行。
  - `web_ui/backend/tests/test_api_auth.py`：新增 null Origin 判定矩阵与真实 `POST /api/drift/session/stop` 回归；修复前无令牌返回 200，修复后返回 401。
  - 验证：Web 认证 **24 passed**，launcher 认证 **47 passed**。

## 2026-11-29 (291)

- fix(tub): legacy tub 转 v2 按 Manifest 契约传元数据字符串，修复任何标准 tub 都在转换前崩溃（Issue #549）
  - `scripts/convert_to_tub_v2.py`：把 `meta.items()` 元组转为 `["key:value", ...]`，保留 inputs/types/start 与用户元数据。
  - `tests/test_convert_to_tub_v2.py`：新增真实 legacy TubWriter 写盘 → v2 转换 → 元数据/记录数断言的端到端回归；修复前 `AttributeError: 'tuple' object has no attribute 'split'`，修复后通过。
  - 验证：新增回归 + v2 Tub/Manifest 相关测试 **11 passed**。

## 2026-11-29 (290)

- security(tui): tar 备份恢复拒绝链接与特殊成员，并在解包前校验最终路径 confinement（Issue #546）
  - `donkeycar/management/tui.py`：`_is_safe_member` 仅允许普通文件/目录，拒绝符号链接、硬链接、字符/块设备与 FIFO；传入恢复根目录时解析最终目标，阻止已有符号链接把文件写出根目录。恢复流程使用带根目录的校验后再解包。
  - `donkeycar/tests/test_tui_backup_restore.py`：新增链接/特殊成员拒绝、已有 symlink 逃逸拒绝回归；修复前 2 failed，修复后相关备份/恢复/清理 **13 passed**。
  - 全量 TUI 回归 **57 passed**；另 2 项 Drive 启动测试因本轮新建 8000 正式实例返回带 token 的 URL 而失败，属运行环境前置差异，与本次 tar 安全 diff 无关。

## 2026-11-29 (289)

- fix(drive): 驾驶快捷键过滤系统长按重复事件，避免模式连续切换与录制反复启停（Issue #545）
  - `web_ui/frontend/src/hooks/useDriveHotkeys.ts`：`keydown` 处理前忽略 `KeyboardEvent.repeat`，首次短按行为、输入框守卫与 `enabled=false` 停用语义不变。
  - `web_ui/frontend/src/hooks/useDriveHotkeys.test.ts`：新增 R/M/U/S/A 首次按下各触发一次、重复事件不再触发的回归测试。
  - 验证：修复前新增测试 1 failed；修复后前端全量 **507 passed / 64 files**，TypeScript 检查与生产构建通过；8023 隔离预览浏览器实测 M 短按只切换一次，连续 repeat 事件保持模式不变。

## 2026-11-29 (288)

- fix(scripts,ci): 批量修复工具脚本与 CI 配置缺陷——缺 import 即崩、退出码失真、HSV 红色采样遗漏、GBK 控制台 stderr 崩溃
  - **`hsv_picker.py`**：① 顶层补 `import sys`，原参数校验失败路径 `sys.exit(1)` 直接 `NameError`；② `help` 变量遮蔽内建，改名 `problems`；③ 区域采样改按「饱和度 > 0」排除消色差像素——原 `hue > 0` 会把全部红色像素（OpenCV H=0）当噪声排除，框选红色目标采不出范围；④ 界面/注释 BGR 误标 RGB 纠正。
  - **`remote_cam_view_tcp.py`**：补 `os`/`cv2` 导入——原 `--record` 模式首帧即 `NameError`（姊妹脚本 `remote_cam_view.py` 有导入，TCP 变体丢失）。
  - **`convert_to_tub_v2.py`**：`not previous_index` 把索引 0 当 falsy——索引 0 之后的记录间隙被静默当连续追加、后续索引整体错位；改 `is None` 判断。
  - **`migrate_model_names.py`**：目录不存在、重命名失败原本都以退出码 0 结束，自动化无法感知失败；增加失败计数、成功才计入 Processed，`sys.exit()` 返回真实退出码。
  - **GBK 控制台 stderr**：`safety_acceptance` / `measure_loop_latency` / `simulate_drift_controller` / `analyze_throttle_pulses` 原只重配置 stdout，中文 Windows 控制台下 `parser.error`/traceback 写 stderr 仍会 `UnicodeEncodeError`；改为 stdout/stderr 双流重配置（与 `one_click_deploy.py` 一致）。
  - **`deploy_tony.py`**：模块 docstring 与实现矛盾（写「移除 PYTHONPATH」，实现与部署计划输出均为「重置为目标仓库」），按实现修正文档。
  - **`profile.py`**：注释与代码矛盾（写 [0,1)，实际 0–255），并补 `dtype=np.uint8` 使性能画像输入贴近产线 uint8。
  - **CI**：`superlinter.yml` 的 `DEFAULT_BRANCH: master` 指向不存在的分支（默认分支为 main），改为 `main`。
  - **docs**：`docs/issues/README.md` 索引补漏掉的 010 DonkeySim 崩溃排查档案行。
  - **验证**：相关单测/集成 60 项通过；`migrate_model_names.py` 缺目录退出码实测为 1；`hsv_picker` 红色区域采样命中、灰色区域仍拒绝，行为实测符合预期；全部改动脚本 `py_compile` 通过。

## 2026-11-20 (287)

- feat(deploy): 增加 Tony 标准部署与 Drive 启动前版本守护——防止部署工作树、运行进程和车辆模板再次静默错配
  - 新增 `scripts/deploy_tony.py`：脏工作树保护 → fetch `origin/Tony` → ff-only → 前端构建 → `donkey update` 备份同步 → 目标端口 Web 重启 → 健康检查与模板逐字节验收；支持 `--dry-run`，将 `PYTHONPATH` 重置为目标仓库并统一部署解释器 PATH，日志权限 0600。
  - 新增 `donkeycar/deployment.py`：仅读取本地 Git 元数据，检查源码落后 `origin/Tony`、已登记 Web 进程启动提交与当前源码不一致、车辆 `manage.py` 与当前模板不一致；启动检查不访问网络、不自动改文件。
  - `webui.json` 新增可选 `source_head`；TUI/launcher 在 Drive 启动前显示上述警告，覆盖「源码已更新但 8000 旧进程未重启」场景。
  - **验证**：相关 Python 集成回归 132 项通过、1 项跳过；部署命令另覆盖其他端口实例保护、死登记清理、Conda PATH 隔离、失败即停和令牌脱敏。

## 2026-11-16 (286)

- fix(deploy): Windows 优先 pwsh 解释器——runner 三跑确认 powershell 5.1 模块加载问题非 PSModulePath 单因（Issue #531 续二）
  - **现象**：三跑（含 PSModulePath 剥离修复）仍在 prepare-tools 失败 `Set-ExecutionPolicy … CouldNotAutoloadMatchingModule`，环境变量假设不成立。
  - **修复**：`install_steps` 的 `_powershell_command/_windows_step/_build_install_steps/build_install_steps` 增加 `shell` 参数（默认 `powershell`，SSH 流程零变化）；本地运行器在 Windows 上检测到 pwsh 7 即优先使用（GH runner 必有 pwsh；stock Windows 无 pwsh 时仍走 powershell 5.1，真实用户行为不变），部署头部打印所选解释器。
  - workflow 增加环境诊断步骤（where powershell/pwsh + PSModulePath）。
  - **验证**：新增 shell 透传/检测/kwargs 3 项单测；一键部署+安装器 79 passed。

## 2026-11-16 (285)

- fix(deploy): Windows 子进程剥离 PSModulePath——GH Actions runner 上 powershell 5.1 加载 Security 模块失败（Issue #531 续）
  - **根因**：runner 的 pwsh 步骤环境携带 pwsh 7 的 `PSModulePath`，运行器派生的 `powershell.exe`(5.1) 按该路径加载 `Microsoft.PowerShell.Security`（版本不兼容）→ `Set-ExecutionPolicy` 报 `CouldNotAutoloadMatchingModule`，prepare-tools 即败。真实用户双击（cmd 环境）不携带该变量，不受影响。
  - **修复**：`one_click_deploy._step_env()` 在 Windows 上复制环境并剥离 `PSModulePath` 后再起子进程；新增 2 项单测（剥离/POSIX 返回 None）。
  - 顺带修正上一条 (284) 中测试数笔误（76→74）。

## 2026-11-16 (284)

- fix(deploy): Windows 控制台中文输出 UTF-8 化——GH Actions windows-latest 首跑抓出的必崩 bug（Issue #531）
  - **根因**：Windows 控制台默认代码页下 Python stdout 为 charmap 编码，运行器打印中文进度（"一键部署（平台: …）"）立即 `UnicodeEncodeError` 崩溃，首跑 2 秒即败。
  - **修复**：`one_click_deploy.py` 启动时把非 UTF-8 的 stdout/stderr `reconfigure(encoding='utf-8', errors='replace')`；`一键部署.bat` 加 `chcp 65001` + `PYTHONIOENCODING=utf-8` 双保险（不经过 bat 直接调 python 也安全）。
  - **验证**：新增 bat 内容与流重配置 3 项测试；一键部署+安装器 74 passed。

## 2026-11-16 (283)

- ci(deploy): GitHub Actions windows-latest 实测一键部署全流程（Issue #531）
  - 新增 `.github/workflows/one-click-deploy-windows.yml`：真实 Windows runner 上经仓库根 `一键部署.bat` 入口执行完整 9 步部署与验收（与 macOS 共用 install_steps 步骤生成器）；workflow_dispatch 手动触发 + main 上部署文件变更自动触发，90 分钟超时。
  - 补上 Windows 入口此前的"未实测"空白；首跑结果见 workflow 运行记录。

## 2026-11-16 (282)

- fix(deploy): 一键部署安装源失败自动回退官方 PyPI（Issue #528）
  - **背景**：安装步骤固定清华镜像（沿用 SSH 安装器）。实测两种真实故障让 `install-dependencies` 必败——镜像对短时多次全量解析的 IP 返 403 拦截页（curl 实测同 403）；用户开着系统代理时镜像拒绝代理出口 IP。官方 PyPI 走代理反而可用。
  - **改动**：`install_steps.py` 的 prelude 与 `_build_install_steps`/`build_install_steps` 增加 `index` 参数（默认仍 `UV_INDEX`，SSH 一键安装流程零变化），新增常量 `PYPI_FALLBACK_INDEX`；`scripts/one_click_deploy.py` 在 `install-dependencies` 失败时自动用官方 PyPI 重建该步骤重试一次（日志明示"回退官方 PyPI"），其余步骤不变。
  - **验证**：新增回退触发与 index 透传 2 项测试；一键部署+安装器测试 71 passed（零回归）；Linux 全量验证通过；真实裸机实测：清华 403 下自动回退官方源完成 9/9 步。

## 2026-11-16 (281)

- feat(deploy): 本地一键部署工具——免 SSH 在全新机器一键装好 DonkeyDrift 训练环境（Issue #526）
  - **背景**:原「环境一键部署」只存在于另一台机器的 DD 页面（Trainer「局域网主机」模式），经 SSH 到目标机执行 9 步安装；全新机器无法自我引导（本机无环境时没处点按钮）。
  - **共享步骤模块**:新增 `web_ui/backend/install_steps.py`——从 `mypc_installer.py` 原样抽出 9 步幂等安装命令生成器（macOS zsh / Windows PowerShell，仅 stdlib 依赖），SSH 一键安装与本地一键部署共用同一事实来源；`mypc_installer.py` 改为导入并 re-export 原接口，SSH 流程零行为变化。
  - **本地运行器**:新增 `scripts/one_click_deploy.py`（仅 stdlib）——平台检测、默认路径（仓库根 + 旁路 `gym-donkeycar`，缺则自动克隆）、逐步本地执行、`[n/9]` 进度日志、超时与南大镜像重试、失败后幂等续跑；仓库根新增双击入口 `一键部署.command`（macOS）与 `一键部署.bat`（Windows，本仓未实测）。
  - **修复共享验收脚本既有 bug**:`donkey --help` 的输出走 stderr（stdout 为 0 字节），原 `$(donkey --help)` 捕获为空导致 CLI 子命令检查必败——macOS 改 `2>&1` 捕获、Windows 捕获加 `$ErrorActionPreference` 守卫；本地执行步骤统一在用户主目录 cwd（对齐 SSH 语义，避免 `python -c` 把 cwd 泄漏进 `sys.path[0]` 导致 import 到错误 checkout）。
  - **验证**:macOS arm64 全新环境实测——首次部署 9/9 步通过，验收输出与远程安装完全一致（Python 3.11.18 / TF 2.15.1 + Metal GPU / numpy 1.26.4 / 11 个 gym 环境 / donkey CLI 子命令 / 钩子激活与离开停用）；幂等重跑全部走复用路径（uv/.venv/gym）；mypc 测试族 103 passed（含新增 `test_one_click_deploy.py` 10 项；`test_trainer_mypc_installer.py` 全部原样通过证明重构零行为变化）。
  - **测试环境注记**:部署的浮动依赖组合（starlette 1.10）TestClient 需 `httpx2`（不在 dev extras/lock 中），跑后端路由测试需另装。
  - **待办**:Linux（TONY007）在线后补 `linux_validation.py` 并走收尾 PR 合入 Tony；飞书部署文档待 Linux 在线核对；Windows 入口未实测。

## 2026-11-10 (280)

- feat(pilot): 「pilot 观测」周期日志改为配置开关，默认关闭
  - 新增配置键 `PILOT_OBSERVE_INTERVAL`（秒，模板 `cfg_complete.py` 默认 0=关闭；旧 mycar 无该键时同样默认关闭）。>0 时每 N 秒记一条「pilot 观测」（推理输入统计 + 输出 + 新帧数），排查全自动异常时在 myconfig 设 5 打开。
  - **帧冻结告警（输入 >2s 不更新）不受开关键影响，始终开启**——低噪声安全网；`DK_PILOT_DEBUG=1` 逐帧调试日志亦保持独立。
  - 新增 4 例单测（缺省/显式 0 不打日志、=5 打印、日志关闭时冻结告警仍生效），套件 15 项全过。

## 2026-11-10 (279)

- fix(tui,web): 启动 drive 后网页打不开/浏览器毫无反应——TUI 实车链路漏传对外监听 + 浏览器静默失败
  - **根因①（连不上）**：P0 安全补强（4cdcda3e）后 `donkey web` 默认仅回环（`resolve_backend_host`），launcher 实车链路显式传了 `--backend-host 0.0.0.0`，但 TUI `DriveCommand.get_command_line` 没传——后端绑 127.0.0.1，而 TUI 打印给用户的 Drive 页地址是局域网 IP（192.168.x.x），远程浏览器 connection refused。此前未被察觉是因为会话常复用 launcher 起的 0.0.0.0 后端。
  - **根因②（无反应）**：远程/无 DISPLAY 会话（SSH、ZCode 终端）里 `webbrowser.open` **静默返回 False**（`_tryorder=None`），`--open` 与 TUI 复用分支都不打印任何失败信息，桌面浏览器也拉不起来。
  - **修复①**：TUI Drive 命令显式传 `--backend-host`（默认 `0.0.0.0`，`DRIVE_WEB_HOST` 可覆盖回环），与 launcher 口径一致；非回环访问仍走 P0 令牌鉴权（URL 自动带 `?token=`）。
  - **修复②**：`webui_instance.open_url_best_effort()`（仅标准库，base/tui 共用）——webbrowser 失败且本机有桌面 X 会话（/tmp/.X11-unix/X0）时回退 `DISPLAY=:0 xdg-open`（同 launcher 拉桌面应用的口径）；`base.py --open` 与 TUI 复用分支改为打印「已在浏览器打开/请手动访问」结果，不再无声失败。
  - **验证**：`test_tui_drive.py` 更新 patch 层并新增 `--backend-host 0.0.0.0` 回归断言（复用分支 patch 移到 helper 层，顺带消除了真实 helper 在测试机上触发 xdg-open 的副作用）；与 `test_sweep_orphan_processes.py` 合跑 41 过；`get_command_line` 实测默认 0.0.0.0、`DRIVE_WEB_HOST=127.0.0.1` 可覆盖。

## 2026-11-10 (278)

- fix(drive): 全自动 pilot 恒定输出（小车冲出赛道）排查闭环 + 推理可观测性基建。完整调研见 `docs/issues/011-full-auto-constant-pilot-output.md`
  - **定论**：模型/解释器/预处理/标签/执行链逐项对拍全部正常（arena MAE 0.055/0.017、扰动探针极差 0.384、相机 22fps 100% 唯一帧）；新进程实车两模型均正常跑圈（观测日志：新帧 50~57fps、angle 随弯道 -0.69~+0.10、零冻结告警）。根因归为**旧车端进程运行时性态**（最大嫌疑帧输送停滞，旧进程 stdout=DEVNULL 无直接取证），冻结检测器盯防复发。
  - **可观测性**：`parts/pilot_holder.py` 每 5s 记 `pilot 观测`（输入 shape/dtype/mean + 输出 + 新帧数），输入帧 >2s 不变打 `疑似相机/管道冻结` 告警（对象 id + 1Hz 内容哈希兜底），`DK_PILOT_DEBUG=1` 逐帧；热加载单测 11 过 + 冻结检测冒烟验证。
  - **日志落盘**：`templates/complete.py`（及 mycar manage.py）加 RotatingFileHandler → `logs/drive.log`（2MB×2），launcher（DEVNULL）/终端起车均留档，排查不再依赖启动方式。
  - **诊断工具**：新增 `tools/diagnose_pilot.py`——Test A tub 对照(MAE) / Test B PilotHolder 路径对拍 / Test C 实时相机帧新鲜度 / Test C2 扰动敏感性探针；模型上车前先跑 Test A。
  - **arena 口径统一**：`routers/arena.py` `fit_model_input_shape` 由 cv2 拉伸改 `fit_image_array`，与训练管道/车端 PilotHolder 同口径（4:3 下数值等价，其他比例防口径分裂；仍严格输出模型尺寸，不破坏 XNNPack 约束）。
  - **车端调参（myconfig.py，车端目录不进本仓库）**：`AI_THROTTLE_MULT` 1.1→1.0——全自动油门=模型油门×该系数，模型预测(≈0.22)已接近手动记录(≈0.21)，×1.1 偏快导致弯道跑偏；弯道调参序 `0.9` → `STEERING_SMOOTHER_ALPHA=0.5` → 补录过弯数据重训。

## 2026-11-09 (277)

- fix(infer): 修复 `main → RealCar-1` 引入的「无 TensorFlow 车端 tflite 推理不可用」回归
  - **根因**：`utils.get_model_by_type` 在 RealCar-1 把模型输入尺寸来源从 `cfg.IMAGE_H/W` 改为 `TRAINING_IMAGE_SIZE`（默认 `160x120`）。旧 mycar 配置（main 时代创建）没有该键 → 回退 160x120，而车端真实模型是 `[1,240,320,3]`；无 TF 的 AidLux 车端走 `AidLiteTflite`，aidlite `set_model_properties` 必须先给形状 → 拿错误形状建解释器导致加载/推理失败。有 TF 的 `.venv` 走 `KerasLinear + TfLite`（形状取自模型自身）故本机复现不出。
  - **修复①**：`parts/npu_pilot.py` 新增 `read_tflite_input_shape()`（纯 `struct` 解析 `.tflite` FlatBuffer 的 `subgraphs[0].inputs[0]` 张量 shape，无需 TF/flatbuffers）；`AidLite.load()` 的 tflite 分支改为**模型声明形状优先、构造时配置值仅作解析失败回退**。`parts/npu_pilot.py` 里 `AidLiteTflite` 的 `in_shapes` 文档同步订正为「回退值，load 时以模型为准」。
  - **修复②**：`NpuLinearPilot.load()` 以 `interpreter.get_input_shape()` 覆盖构造尺寸；`run()` 补 `fit_image_array`（相机分辨率 ≠ 模型输入时等比缩放+白框，与 Keras/Torch 路径一致）。
  - **修复③**：`utils.get_model_by_type` 无 `TRAINING_IMAGE_SIZE` 键时回退 `cfg.IMAGE_H/W`（恢复 main 语义，兼容旧 mycar 配置）。
  - **验证**：新增 `tests/test_tflite_input_shape.py` 5 例（旧配置无 TF → `[[1,240,320,3]]`、显式 `160x120` → `[[1,120,160,3]]`、load 覆盖配置形状、与 `tf.lite` 形状对拍、坏文件返回 None）全过；相关套件 32 过；mycar 实模型 `pilot_1792809061430/pilot_1793348849607.tflite` 解析均为 `[1,240,320,3]`。

## 2026-10-24 (276)

- fix(training): 本地训练路径补 macOS Metal GPU 防护——web UI「本地训练」/`python -m donkeycar.management train` 训出的模型塌缩成恒定输出
  - **根因(主)**:Metal 防护(禁 GPU 回退 CPU float32)此前只存在于模板 `templates/train.py`(Darwin 分支)和 `train_online.py` 的远程 sed 补丁里;真正的本地训练入口(web UI 训练器 → `donkeycar.management train` → `pipeline/training.py`)完全没有防护。Metal + mixed FP16 数值不稳(keras-team/tf-keras#140)→ loss 尖峰(4.0/7.85)后塌缩,模型输出恒定(坏模型 pilot_1792739150191 angle 输出峰峰值仅 0.03)。
  - **修复**:`utils.py` 新增公共助手 `disable_metal_gpu_on_macos()`(非 darwin/无 GPU/无 TF 返回 False;TF 运行时已初始化则告警返回 False,不炸);`pipeline/training.py` 模块级调用,覆盖一切走该模块的本地训练;模板 `train.py` Darwin 分支改调公共助手(保留 `mixed_precision.set_global_policy(policy)` 文本——远程 sed 补丁 `_patch_remote_train_py_if_macos` 依赖它)。
  - **验证**:新增 `tests/test_disable_metal_gpu.py`(6 例,fake TF 覆盖 5 分支+pipeline 守卫断言)+ 更新 `test_train_template_fp16.py`,10 项全过;回归 `test_online_trainer_workspace.py`+`test_train.py` 44 passed(`test_train[data9]` 间歇性收敛断言失败为已知 flaky——测试自带注释,单独重跑 2/2 通过,与本改动无关)。mycar 实数据(7884 条,240x320)重训:守卫日志正常触发,loss 平滑无尖峰;30 epoch 模型 **angle 相关 0.959 / MSE 0.0102**(预测均值对照 0.1263),throttle 相关 0.867;keras 与 tflite 输出最大差 3.6e-7(转换无损)。
  - **次要发现(训练动力学,非代码 bug)**:CPU 下该漂移数据 val_loss 可能先在「预测均值」平台期停 5+ epoch——一次 10 epoch+patience 5 的试训在 ep8 早停于平台期,模型近恒定(pred_var=0.0000);同数据 30 epoch 关早停则顺利走出平台(val 0.207→0.028,结束时仍在降)。**若重训后模型仍恒定:加大 `EARLY_STOP_PATIENCE`(如 15)或 `MAX_EPOCHS`,确认 val_loss 走出平台期再停。**
  - 评测踩坑:`KerasPilot.run(img_arr)` 入参是 **uint8 [0,255]**(内部自行 `normalize_image`),喂 [0,1] 会因二次归一化得到假「恒定输出」;评测 tflite 用 `tf.lite.Interpreter` 直喂 float32/255 或与 keras 模型对拍。
  - mycar 里的坏模型 pilot_1792739150191 / pilot_1792764613701 应废弃,用修复后代码重训。

## 2026-10-13 (275)

- fix(webui): 连接器便签页「保存后重开显示未配置」——自动加载逻辑从「加载器」抽屉的 ConfigLoader 上移到 App 级 `useConfigAutoLoad`(随应用常驻):持久化 configPath 恢复 + 无路径时自动发现 mycar 不再依赖抽屉挂载(刷新后直接打开连接器时 ConfigLoader 未挂载,config 恒 null,表单显示未配置;实际保存一直成功,可抓帧验证)。ConfigLoader 移除重复逻辑,8 项回归测试迁移至 hook 测试(394 全过)。

## 2026-10-13 (274)

- perf(sim): sdsandbox 异步采集管线——AsyncGPUReadback 替 ReadPixels + 去冗余 `sensorCam.Render()` + stb 工作线程 JPEG + 自检仪表 + `--quality/--vsync/--telemetry_fps` 二分开关(分支 `feature/telemetry-fps-60`,已推送)。实测 **sim 主线程采包段 ~6-12ms→0.5ms,遥测 ceiling ~58.3Hz 消除**(baseline send_fps=60.0);全链路 live 门禁 **stamp_fps 59.77 / e2e p50 2.9 / p95 4.55ms** PASS
  - 二分数据(M4 原生 arm64,640×480):baseline 60.62 / quality0 59.98 / vsync0 60.74 / CLI fps30 30.53(sim 侧 send/render_fps 自检确认各自生效)——M4 上质量/同步开关已无关帧率(余量旋钮,留给弱机如 Windows 宿主/Linux 板);CLI 30fps 时 render 仍 60、发送精确 30。
  - 附带修复:Car.cs FixedUpdate 内加速度改用 `fixedDeltaTime`(原 `deltaTime` 帧率波动失真)。
  - 注意:2022.3 中 `AsyncGPUReadback(Request)` 位于 **`UnityEngine.Rendering`** 命名空间。

## 2026-10-13 (273)

- feat(sim): 方案 B 落地——sdsandbox 源码重编原生 arm64 DonkeySim,**替代 BepInEx 补丁**;实测 stamp_fps 59.0 / e2e p50 3.25 / p95 3.71ms(live 门禁 58/30ms 全 PASS,较方案 A 的 4.62ms 又降 ~1ms,且消灭 Rosetta 偶发 SIGSEGV)
  - sdsandbox 分支 `feature/telemetry-fps-60`(DonkeyDrift/sdsandbox,已推送):`cam_config` 可选 `fps` 键(默认 20 向后兼容),遥测发送节流从 FixedUpdate(50Hz 上限)挪到 Update(跟随渲染帧率);项目升级 Unity 2020.3.49f1→2022.3.49f1(编辑器原生 arm64);移除在 2022.3 下编译报错的 win/linux 交叉编译工具链包;`BuildCommand` 场景列表修全(只编 menu 会导致收不到遥测)。
  - 构建:`Unity -batchmode -projectPath sdsim -executeMethod BuildCommand.Build -buildTargetStandaloneOSX <out.app> -quit`(universal 二进制,M4 跑原生 arm64)。旧 BepInEx app 备份在 `donkey_sim.app.bepinex-backup`。
  - gym-donkeycar master:`fps` 键三处透传(已推送);mycar `GYM_CONF` 加 `"fps": 60`(旧模拟器忽略此键,Windows 装包后即生效)。

## 2026-10-13 (272)

- feat(webrtc): 模拟器源 60fps 真实采集 + 事件驱动直推——全链路实测 **stamp_fps 60.05、e2e p50 3.95 / p95 4.62ms**（此前 20fps / p95 44ms；目标 ≥60FPS、≤30ms 双双达成，live 门禁 `--gate-fps 58 --gate-latency-ms 30` 全 PASS）
  - **破 20fps 硬上限（方案 A：BepInEx 运行时补丁）**：sdsandbox 源码 `TcpCarHandler.limitFPS=20` 锁死遥测/JPEG 推流（游戏渲染本就 60fps，发送是现拍现编，提节流即真 60fps 内容、无插帧）。SimTelemetryFps 插件把 `limitFPS`→60、`Time.fixedDeltaTime`→1/60（发送在 FixedUpdate，不改只发 50Hz）、画质档 0 + 关 vsync；Mac 已装进 `donkey_sim.app`（启动 shim 注入，BepInEx 5 arm64 Mono 会崩预载器故走 x86_64 Rosetta），Windows 部署包另行分发。
  - **事件驱动直推**：`DonkeyGymEnv.set_frame_sink` 让模拟器帧在 `_set_frame` 里直推 `frame_buffer.update`，不再等车辆主循环轮询——循环负载高时轮询节拍跌破源帧率，60Hz 源被欠采样到 ~52Hz；直推后吃满源帧率且轮询等待归零。**顺序约束**：先换 `preview_frame` 再记到达时刻（`_arrive_and_push`），否则车辆循环读到「旧帧+新时刻」会去重竞态吞掉真实新帧。模板 `simulator.py` 与已有 `mycar/manage.py`（内联 drive）各自接线。
  - **gym_donkeycar fork 客户端**：`SO_RCVBUF` 8MB（默认缓冲只够几条 60KB 消息，消费抖动直接反压模拟器发送线程）、JPEG 解码 PIL→cv2（GIL 释放、逐字节一致）。
  - **观测性**：`/api/drive/webrtc/stats` 新增到达间隔 p50/p95/recent 采样、push 分段计数（total/dedup/appended/resize）、发送循环分段（编码 await/本体/发包/节拍）；`DRIVE_DGYM_TIMING=1` 打采集分段日志。
  - 排查链存档：源端 58.8Hz 独立验证 → 车辆循环欠采样（50.4）→ 直推接线在 mycar 未生效（sink_pushes=0 暴露模板≠实车 manage.py）→ 修复后 60.05 PASS。Rosetta 模拟器偶发 SIGSEGV（~15-30min）为已知残留，原生 arm64 需方案 B 源码重编。
  - 测试：相关 83 项全过；全量套件失败项经 stash 基线逐一确认为既有。文档：`docs/arch/webrtc-e2e-latency.md` 新增 2026-10-13 节。

## 2026-10-12 (271)

- feat(webrtc): 端到端图传闭环测试编排器 `scripts/e2e_video_test.py`——一条命令跑通「隔离后端→合成源→回环探针门禁→headless 真实浏览器实测」，历史落盘 + `--compare-last` 指标对比，把图传优化变成「改旋钮→重跑→看增减」的闭环
  - 场景矩阵：`pipeline-320p60`/`pipeline-480p60`（管线能力，fps≥58）、`simcadence-320p20`/`simcadence-480p20`（模拟器 20fps 节拍仿真，fps≥19）、`live`（直测在跑车端，须 `--backend`）；统一门禁 p95≤50ms + 印章覆盖 100%。
  - 浏览器支路（`--browser`）：自动探测 Chrome/Chromium/Edge，`--headless=new` 打开 Drive 页，页面自身完成 WebRTC 接入与像素印章采样并 POST 回后端，编排器轮询 `/api/drive/webrtc/stats` 取**含抖动缓冲与呈现的真实用户口径**（本机 Edge 实测：480p60 inbound 60fps / p50 28.9ms；20fps 节拍 p50 45.2ms——与有窗浏览器 44ms 互证）。
  - 隔离：默认自动起随机端口的独立后端实例，不干扰在跑正式实例；`live` 场景例外。全部子进程剥代理 env，失败时倒合成源日志尾部。
  - `--set K=V` 把任意 env（如 `DRIVE_WEBRTC_VIDEO_BITRATE`）注入合成源做 A/B；`--compare-last` 对历史 JSONL（`~/.donkeycar/video_pipeline_history.jsonl`）按场景对比 fps/p50/p95 增减；退出码可作 CI 门禁。
  - 实测：三场景 + live 全 PASS（pipeline-320p60 60.07fps/p95 4.6ms；480p60 60.07fps/5.45ms；simcadence 20.06fps/7.38ms；live 真实模拟器流 20.06fps/p95 24.3ms）。
  - 文档：新增 `docs/guide/e2e-video-pipeline-testing.md`（分段时延预算表、场景矩阵、优化闭环工作流、可 A/B 旋钮清单、判读规则与陷阱），`docs/arch/webrtc-e2e-latency.md` 复现方法节挂链接。


## 2026-10-12 (270)

- fix(webrtc): 模拟器链路「时延大、帧率低」三连根因修复——探针押帧假象 + 消费循环节拍 + 渲染分辨率错配；实测模拟器流 e2e p95 25.3ms、浏览器徽标 44ms E2E（目标 <50ms 达成；60FPS 对管线成立、模拟器源有 20fps 硬上限）
  - **先修测量**：`webrtc_loop_probe` 的 aiortc 接收端 `JitterBuffer` 靠「下一帧首包时间戳变化」判帧界、无视 marker 位，每个收齐的帧被押到下一帧首包到达才解码——探针读数系统性虚高一整个帧周期（20fps 源 +50ms、60fps 源 +16.7ms；20fps 模拟器流旧读数 p50 63.4ms，逐段插桩证明车端仅 ~12ms）。浏览器不受影响（Chrome `jitterBufferTarget=0`）。修复：探针进程内替换 `MarkerReleaseJitterBuffer`，按车端 VP8 打包器置位的 marker=1 立即出帧，与浏览器行为对齐。
  - **模拟器源 20fps 硬上限（闭源端行为，非本仓库可修）**：同一模拟器在 1920×1080/640×480/320×240 渲染下 gym step 均恒定 20.00fps（p50 ~50ms/步）；`cam_config` 协议无帧率键、客户端 `observe()` 1ms 自旋不限速。模拟器预览帧率预期上限 20fps；60FPS 门禁对合成源/真车相机成立。
  - **消费循环节拍**：本机 `mycar/config.py` `DRIVE_LOOP_HZ` 20→60（旧模板残留）——20Hz 轮询把「帧到达→被消费」平均拖 25ms 且漏帧（实测 source_fps 17.5 < 20）；改后 source/sent 满速率 20.0fps、0 丢帧。
  - **渲染分辨率对齐预览编码上限**：`dgym` 缺省渲染 1920×1080→640×480、`cfg_simulator` 模板同步（并更新 `test_dgym_preview`/`test_template_simulator_preview`/`test_resolution_consistency` 断言）——实测渲染分辨率不影响模拟器帧率，1080p 渲染只多烧模拟器 CPU（实测 71%）并放大每帧编解码与传输耗时，而 `DRIVE_WEBRTC_PREVIEW_MAX_*` 本就把预览编码限制在 640×480，高渲染像素全被丢弃。
  - 实测（25s 门禁，探针修正后）：模拟器真实流 `--gate-fps 19 --gate-latency-ms 50` → **stamp_fps 20.04、p50 15.15 / p95 25.29ms PASS**；合成源 60fps `--gate-fps 58` → **stamp_fps 60.04、p50 4.11 / p95 4.64ms PASS**；真实浏览器 Drive 页徽标 **「WebRTC 44ms E2E」**（inbound 20fps、Chrome 抖动缓冲 13.9ms、丢帧 0）。
  - 逐段插桩（真实 drive 进程）：到达→取帧 p50 9.8ms + 编码 1.4ms + 编码→发包 0.3ms ≈ 车端 12ms，与修正后探针读数吻合。
  - 文档：`docs/arch/webrtc-e2e-latency.md` 新增 2026-10-12 实测与三个新陷阱（押帧口径、遮挡窗口 rVFC 停摆、模拟器 20fps 上限），复现命令补模拟器门禁变体。
  - 本机非仓库文件：`mycar/config.py`（备份 `/tmp/mycar_config.py.bak`）；drive 进程以 `DRIVE_WEBRTC_FRAME_STAMP=1` 重启（徽标报真 E2E 依赖印章，日常可按 (269) 默认关闭）。


## 2026-10-12 (269)

- feat(webrtc): 帧时间戳印章默认关闭（用户报障「画面左上角黑白条纹闪动」）——画面纯净优先，`DRIVE_WEBRTC_FRAME_STAMP=1` 显式开启
  - 定性：左上角黑白方块条非故障，是 `video_timestamp` 印章每帧烧入微秒时间戳，比特逐帧变化即视觉上的「闪动」；浏览器「XXms E2E」真时延徽标与 `webrtc_loop_probe` 回环探针都靠它解码。
  - 默认翻转：`DriveAiortcVideoTrack` 的 env 缺省 `1` → `0`（`drive_api_bridge.py`），日常驾驶原帧直通不再烧入；`latency_probe` 显式探针恒开不受影响（探针口径见 `webrtc_loop_probe` 文档）；空串值视同关闭。开启时行为不变（帧副本上烧入、不污染自动驾驶管线输入）。
  - 前端零改动：`useDriveWebRtcVideo` 本就按「无印章 → 降级」设计，徽标自动退回帧间隔口径（参考值，非时延）；要报真 E2E 时车端开 env 重启即可。
  - 同步：`video_timestamp` 模块 docstring、`docs/arch/webrtc-e2e-latency.md` 两处口径、测试改写 `test_aiortc_video_track_stamp_default_off_env_can_enable`（默认关原帧直通 / env 开含副本与解码精度断言 / 探针恒开）。

## 2026-10-12 (268)

- fix(sim): 模拟器画面恒 160x120——全链路统一 320x240（模板默认 + 接线契约 + 本机 mycar）
  - 背景（用户报障「模拟器能启动了，但画面还是 160x120」），两处叠加：
    1. `mycar/config.py` 的 `IMAGE_W/H` 仍是 160/120——2026-10-09 (265) 那轮「`myconfig.py` 加 `IMAGE_W=320/IMAGE_H=240`」的覆盖随 myconfig 后续改写丢失（现只剩 SIM_HOST/DONKEY_GYM/DONKEY_SIM_PATH 三项），config.py 的默认值重新生效；
    2. 更隐蔽：`cfg_complete/cfg_basic/cfg_square/cfg_path_follow` 的 `GYM_CONF` 压根没有 `img_w/img_h` 键，`dgym` 缺省回退 160x120——只改 `IMAGE_W/H` 模拟器出图仍 160x120，且与 320x240 的模型/录制错位，autopilot 首帧形状不匹配会带停整个 drive 主循环（`vehicle.py` 对部件异常整体 stop）。
    实测日志：模拟器按 1920×1080 渲染（`done sending cam config. {'img_w': 1920, 'img_h': 1080}`），dgym 把它下采样成 160x120，再由 `DriveVideoFrameBuffer` 上采样成 320x240 的糊画。
  - 模板默认：`cfg_basic/cfg_complete/cfg_path_follow/cfg_simulator/cfg_square` 的 `IMAGE_W/H` 160/120 → 320/240（`cfg_cv_control` 本就 320x240），与 (265) 定下的「车端原生 320x240」口径对齐；`cfg_simulator` 中「img_w/img_h 仍为 160×120」注释同步。
  - 接线契约（`templates/{complete,basic,simulator}.py` 的 `add_simulator`）：构造 `sim_conf` 时强制 `img_w/img_h = IMAGE_W/H`——不是 `setdefault`，GYM_CONF 停留旧值同样会错位；渲染分辨率不受影响，仍由 `render_img_w/render_img_h` 独立控制（缺省 1920×1080），dgym 按渲染分辨率出图再下采样回 NN 分辨率。
  - 本机（非仓库文件）：`mycar/config.py` `IMAGE_W/H = 320/240`、`mycar/manage.py` 同步注入。
  - 可观测性：`dgym` 连接成功日志带上分辨率 `[DonkeyGymEnv] 已连接到模拟器 …（cam/image_array 320x240，渲染 1920x1080）`——「配置改了但出图还是旧分辨率」这类问题以后看日志即判。
  - 实测（重启车端后）：连接日志 `cam/image_array 320x240，渲染 1920x1080`；Playwright 打开 Drive 页读 `<video>` = **320×240**（`videoWidth/videoHeight`），源帧 native 等尺寸直通 `_resize`，不再有 160x120→320x240 上采样；source/sent ~17.6fps（`DRIVE_LOOP_HZ=20`），车端 20Hz 循环无异常。
  - 测试：新增 `donkeycar/tests/test_resolution_consistency.py` 3 项（模板默认分辨率 / 三个 drive 模板强制对齐 / cfg_simulator 的 GYM_CONF 引用 `IMAGE_W/H`），连同 `test_template_simulator_preview`、`test_dgym_preview` 全绿。
  - 影响面：既有 160x120 tub 可继续训练（加载时统一 resize 到 cfg 尺寸，混训正常）；旧 160x120 模型在 320x240 配置下热加载会被 PilotHolder 形状校验拒绝（预期行为，报错带两边分辨率与出路）；新采集帧为 320x240。
  - 回归：`donkeycar/tests`、`tests`、`web_ui/backend/tests` 三段分别跑通（backend **632 passed / 3 skipped**；`tests` **525 passed / 2 failed**；`donkeycar/tests` 全量跑完，13 failed 逐项复核均为既有问题，见下）。新增 `tests/conftest.py`：补 `frame_freshness` 侧信道重置（`donkeycar/tests/conftest.py` 同款 autouse 夹具）——此前 `test_dgym_rst_e2e` 留下的到达时刻会让 `DriveVideoFrameBuffer.update()` 在紧随其后的 `test_drive_webrtc_track` 里按陈旧侧信道去重、帧永不推进，`recv()` 无限等待把整个套件卡死；补上后该组合由挂死转 4 passed。
  - 既有失败（与本次改动无关，逐项定位）：`test_dgym_reconnect` 2 项看门狗用例（把 dgym 连接日志回退成旧 print 仍复现）；`test_launcher_terminal::test_enable_tcp_keepalive`（macOS 平台断言，单跑也挂）；`test_web_ui_branding`（index.html 标题已是 DonkeyDrifter，测试仍期望 DonkeyDrift Web UI）；`test_train` 4 项（注释自陈收敛断言 flaky）；`test_launcher_kimi_web::test_cwd_matching_instance_reused`、`test_webui_instance::test_kill_only_car_processes`（单跑同样失败）；`test_scripts` 4 项与 `test_template::test_drive` 属环境问题（`donkey` 不在 PATH、车端 drive 单实例锁挡住，补 PATH / 改 HOME 后分别 4 passed、5 passed）。
  - 已知卡点（`donkeycar/tests/test_tui_project_selection.py`：1 项 100% CPU 死循环 + 2 项 `OSError: reading from stdin`，上一轮用 `--ignore` 绕开）——本轮已修，根因三层：
    1. 死循环：未提交的「手动输入项目路径兜底」特性给 `DriveCommand.execute` 加了 `_prompt_project_path()` 回退、`_choose_project` 提示改名「请输入编号或项目路径」，而测试里的 `Prompt.ask` 替身恒回 `"n"`（既非 `"0"` 也非空）→ 产品侧重新提示环无限转，`_patch_no_sleep` 又把 `time.sleep` 置空 → 100% CPU；
    2. 断言过期：`test_open_project_command_prompts_when_multiple_projects` 仍断言旧文案「请输入编号」；
    3. `OSError`：10-08 `10f85fdd` 给 Drive 加的 WebRTC 探针用 `rich.prompt.Confirm.ask` 读真实 stdin，绕开只 mock 了 `tui.Prompt.ask` 的用例（pytest 捕获 stdin 下必抛）。
  - fix(tests)：只动测试、`tui.py` 一行未改（探针 Confirm 问法是既有产品惯例，`test_tui_drive.py` 已示范在测试侧关掉）——新增 `_patch_confirm_off`（Confirm 一律答否）与 `_drive_ask`（记录提示文本；编号/路径类回 `"0"` 取消、其余回 `"n"` 不执行，杜绝无效答案触发重新提示环）；断言对齐新流程：无项目 `["请输入项目路径", "请选择操作"]`、多项目 `["请输入编号或项目路径", "请输入项目路径", "请选择操作"]`、编号文案改 `startswith`。
  - 验证：`donkeycar/tests/test_tui_*.py` + `tests/test_tui_project_selection.py` 共 **64 passed**（1.3s）；全量 `donkeycar/tests` 不再需要 `--ignore`、无挂起，**13 failed / 660 passed / 29 skipped**（246s）——失败项与上文逐项定位的既有问题一致（`test_launcher_kimi_web`/`test_webui_instance` 两项本轮未复现），原 3 项 TUI 失败/挂起全部转绿。

## 2026-10-12 (267)

- security(P0.1): launcher :8090 与 Web 后端 token 鉴权 + 默认只绑 127.0.0.1——对外监听改显式 opt-in
  - 动机：此前 launcher（含 `/terminal` 浏览器 shell）与 Web 后端（含 `/api/drive/ws` 车控通道）对 LAN 裸奔无鉴权，任一局域网设备可开 shell/控车。P0 评估后按「本机免密、远程要令牌」收紧。
  - 鉴权策略（`donkeycar/launcher/auth.py` + `web_ui/backend/auth.py` 同构）：回环 TCP 客户端 + 自身 Host + 干净 Origin 自动放行（本机体验/代理/curl/TestClient 不受影响）；非回环客户端须带令牌（`?token=` / `Authorization: Bearer` / `X-Donkey-Token` / Cookie）。DNS-rebinding 防线=Host 钉死（仅回环字面量/主机名变体/本机 IP；缺 Host 一律拒）；Cookie 过门额外要求自身 Host + 干净 Origin（挡跨站导航自动带 Cookie 的 CSRF），显式令牌豁免 Origin 检查。令牌生命周期 env > `~/.donkeycar/{launcher,drive_api}.token`（0600 原子写）> 首次生成落盘，`hmac.compare_digest` 比较；`?token=` 首访页面 → Set-Cookie(HttpOnly) + 302 剥参（/api/* 与 WS 不重定向保 curl/桥接兼容）。总开关 `DONKEY_LAUNCHER_AUTH=off` / `DRIVE_API_AUTH=off`。
  - 默认绑定收紧：launcher 与 `donkey web/drive` 后端默认 `127.0.0.1`；实车远程显式 opt-in——systemd unit 传 `--host 0.0.0.0`、launcher 起 web 传 `--backend-host 0.0.0.0`（token 鉴权兜底）。launcher 跳转 URL 自动带 `?token=`（fragment 之前）过后端鉴权门，令牌由后端启动时生成落盘、launcher 只读防两进程竞态。
  - 车端桥接（`drive_api_bridge.py`）：WS URL 注入 `?token=`（quote 编码）+ HTTP 请求带 `X-Donkey-Token`，令牌取 env/文件只读不生成。
  - Starlette `@app.middleware("http")` 不覆盖 WebSocket——`drive_ws` 在 `accept()` 前独立鉴权门（真网络客户端才查，测试替身跳过）；OPTIONS 预检豁免保跨域开发链路。
  - 测试：新增 `tests/test_launcher_auth.py` 47 项（令牌生命周期/开关/回环矩阵/Host 钉死/CSRF/HTTP 门/cookie 流转）、`web_ui/backend/tests/test_api_auth.py`（判定矩阵 + HTTP 门 + drive_ws 门）、`donkeycar/tests/test_drive_api_bridge_token.py`（令牌加载/注入/URL 构造）；`test_launcher_drive_launch.py` 补令牌跳转 URL 与 0.0.0.0 opt-in 断言（autouse 桩隔离真实令牌文件）。既有 TestClient 用例经 testclient/testserver 标记与 None-client 容忍全数保持绿色。
- security(P0.2): 依赖锁定 + pip-audit CI 门禁
  - `requirements.in`（声明锁定范围：core + pc + fastapi-backend + dev，torch/pi/nano/macos 有意排除）→ `scripts/regenerate_lock.sh` 用 `uv pip compile` 生成 `requirements-lock.txt`（Linux x86_64 / Py3.11 全量 `==` 固定 + sha256 哈希，115 包；国内默认清华源，`LOCK_INDEX_URL` 可覆盖）。
  - `.github/workflows/dependency-audit.yml`：依赖文件变更推送/PR + 每周定时复扫，`pip-audit -r requirements-lock.txt --disable-pip --strict`，任何已知 CVE 即红。当前锁全量审计 **0 已知漏洞**。
- security(P0.3): Dockerfile 安全重写——旧镜像 python:3.6（EOL）+ 引用不存在的 `setup.py`/`[tf]`（根本构建不过）+ Jupyter 空密码空 token 绑 0.0.0.0（匿名 RCE）
  - 新镜像 python:3.11-slim、按 setup.cfg 真实 extras 安装（editable 保持代码即导入源）、非 root `donkey` 用户、`ENV DRIVE_WEB_HOST=0.0.0.0`（容器内端口映射语义，token 鉴权兜底）；Jupyter 必须持令牌启动（`JUPYTER_TOKEN` 缺省启动时随机生成打日志），绝不空密码/空 token。新增 `.dockerignore` 防 .venv/node_modules/模型数据混入构建上下文。本机无 Docker 未能 build 验证，CMD 语法已 `sh -n` 校验。
- feat(P1): 实车安全联锁验收 runbook + 可执行清单脚本
  - `docs/plan/overhead-drift-safety-acceptance.md`：把测试计划 §4.3/§5/§6 的安全链路核对固化为独立验收 runbook（三层兜底模型、R1~R8 清单、失败升级路径），两条「带回分析」决策点改为当场判定。
  - `scripts/safety_acceptance.py`：`radius-sign`（半径环符号三值判定：r≤-0.6 保持 -1 / r≥+0.6 置 +1 打热改载荷 / 其余停下修机理模型）；`beta-noise`（低速 β 序列上回放三种接管判据——现行 500ms 零次跌破 / 滑窗均值 / 超阈占比，与 `drift_session.py` 语义逐条对齐，输出噪声水位 + 接管延迟 + 判定建议）；`checklist`（R1~R8 交互或 `--answers` 驱动，`--server` 拉 `/api/drift/state` 取证含 `--token`，JSON 验收记录 + 终判）。判定逻辑 19 项单测 + CLI 冒烟（no_data / criterion_mismatch→window_mean / incomplete 终判）锁定。
  - 文档同步：README 增安全段（默认绑定/令牌/审计/镜像），`docs/guide/uv-venv-setup.md` 的 uv.lock 空壳说明指向新的 requirements-lock.txt。

## 2026-10-12 (266)

- refactor(management): 退役 Kivy 桌面 GUI——Web UI 功能对齐后整体移除，全平台安装瘦身
  - 删除 `donkeycar/management/ui/` 整包（car/tub/train/pilot 四屏 + 全部 .kv）与只服务于它的 `management/graph.py`；`base.py` 移除 `Gui` 命令与 `'ui'` 注册，`donkey ui` 不复存在。四大屏能力均已由 Web UI 覆盖（Tub Manager/Trainer/Drive/Pilot Arena，迁移记录见 `docs/plan/pilot-arena-web-ui-migration.md`）。
  - `rc_file_handler.py`（`~/.donkeyrc` 持久化，TUI 与 launcher server 共用）从 ui 包迁至 `management/` 包根，导入路径同步更新；`from kivy import Logger` 换标准库 logging。替换暴露一个边界：atexit 阶段（如 pytest 退出）logging 向已关闭的捕获流打错误报告（不抛异常但刷屏），新增 `log_safe()` 在调用期间临时关 `logging.raiseExceptions` 吞掉，rc 文件写入不再受日志影响。
  - setup.cfg 四个 extras（pc/macos/pi/nano）删去 `kivy` + `kivy-garden.matplotlib`；`package_data` 删 `*.kv`（全部 .kv 都在已删的 ui 包内）。Pi/Jetson 安装少编译一条 SDL2 重依赖链。pyproject/uv.lock 本就未含 kivy，无需重锁。
  - venv 卸载 Kivy 2.3.1 / Kivy-Garden / kivy_garden.matplotlib；`import kivy` 确认失败，rc_handler、base、tui、launcher 导入正常，`donkey` 命令表与 TUI 入口可用。
  - 文档同步：README extras 描述、`docs/arch/donkeydrifter-architecture.md` 命令表删 `ui` 行；docs/plan 两篇迁移文档与 CHANGELOG 历史条目按惯例保留原状。

## 2026-10-09 (265)

- fix(training): 训练 OOM 根治——TubRecord 无界图像缓存改为全局字节预算 LRU（新配置 `CACHE_MAX_BYTES`，默认 256MiB）+ 训练进程 glibc arena 封顶，板上 2 万帧训练峰值 RSS 从 3.4GB（死亡区）降到 ~1.2GB（安全区）
  - 背景：10-08/10-09 两次整机死机，内核日志为训练 python anon ~3.4GB、swap 耗尽触发 OOM 风暴误杀 dbus/journald。第一层根因在 `TubRecord._image`：`CACHE_POLICY=ARRAY`（默认）把每个加载过的 uint8 图像永驻 record（无上限不淘汰），`from_generator().repeat().batch()` 每 epoch 遍历全部 records → 一个 epoch 后整根 tub 常驻（2 万帧 320x240×3 ≈ 4.4GB 量级）。
  - 修复一（缓存层，`donkeycar/pipeline/image_cache.py` 新模块）：保留 NOCACHE/ARRAY/BINARY 三态语义，ARRAY/BINARY 的存储从"每 record 无界槽位"换成进程级 `BoundedImageCache`——以 tub 图像绝对路径为键的 LRU，总字节预算 `CACHE_MAX_BYTES` 超限按 LRU 淘汰（单条超预算时保留最新一条，退化为单条缓存而非死循环）。`TubRecord._image` 改为该缓存上的属性槽位，per-record 语义原样保留（含 test_train 依赖的"processor 结果驻留后、下次带不同 processor 的调用作用在缓存值上"）。未改默认策略为 NOCACHE 的原因：`test_train.py::test_training_pipeline` 显式依赖默认回退 ARRAY 的缓存命中语义；且集中修复同时覆盖 training/benchmarks/web_ui/管理 UI/torch_data 等全部 `TubRecord.image()` 消费方。
  - 修复二（训练进程，`pipeline/training.py`）：TF import 前 `mallopt(M_ARENA_MAX=2)` + env setdefault——tf.data 的 float64 batch 高速流转（BATCH_SIZE×320×240×3×8B，BS=64 时 118MB/批）在默认 per-core arena 下留下 0.6~1GB"已释放未归还"堆驻留；进程内 mallopt 实测有效（env 变量在解释器启动时已被 glibc 读掉，运行中设 env 无效）。数值行为零变化（纯分配器调优）。
  - 数值行为红线验证：NOCACHE/有界缓存下喂给模型的数据与改动前逐位一致（增强仍按 batch 在线、归一化仍在 `get_x` 现场、只缓存 uint8 不缓存 float64 归一化结果）；"缓存命中值 == 磁盘重载值"、"槽位被淘汰后回退重读原图" 均有单测锁定。tf.data 管线、`TubDataset.get_records()`、Collator 接口未动；车上 .tflite 推理与 320x240 五链路不受影响。
  - 配置：`CACHE_MAX_BYTES` 进 cfg_complete/cfg_basic 模板与代码默认（256MiB ≈ 1194 帧 320x240x3）。权衡：小 tub（≲1200 帧）可全量热缓存（命中 0.001ms/帧 vs 未命中 0.55ms/帧）；大 tub 固定顺序循环访问下 LRU 命中率→0，预算纯属封顶，可调小（如 128MiB）给 tf.data/激活让内存。
  - 实测矩阵（本机 A1，合成 tub，`donkeycar/benchmarks/image_cache_bench.py`）：
    - 缓存基准（3000 帧/2400 训练帧）：改动前 ARRAY 一个 epoch RSS +608MB 且随帧数线性外推（1.6 万帧 ≈ 3.7GB+，与事故吻合）→ 改动后 ARRAY@256MiB 驻留钉死 268416000B（1165 帧）、峰值 328MB、连续 3 epoch 平稳（328→309→290MB）；NOCACHE 全程 +2MB；NOCACHE 解码开销 0.55ms/帧（2 万帧一个 epoch 仅 +11s，可接受）。
    - 2 万帧全量训练（linear，2 epochs）：BS=128+默认分配器（=改动前实况）峰值 3431MB、Epoch 2 被 memguard 按预案消灭（journal 留痕 avail=834MB→579MB、进程 3.35→3.44GB）——即缓存封顶后 BS=128 仍然致命，剩余大头是 tf.data/激活的分配器高水位（与 batch/预取无关：prefetch(1) 实验无改善）；+arena 封顶后分解实验 2830→2231（env）/1863（mallopt）；**BS=32 + CACHE 128MiB + mallopt：Epoch 1 稳态 ~1.0GB，全程峰值 1491.5MB（≤1.5GB 达标），loss 0.065→0.021 / val_loss 0.0039→0.0020 正常收敛，memguard 全程静默**（墙钟 1626s/2 epochs）。
    - 内存分相（BS=64）：import TF 490MB → 建 model+2 万 records +85MB → 纯 tf.data 50 批 +~550MB → fit 工作区 +~1.2GB；图像缓存钉在预算内（stats：entries=1165/268416000B/hits=0）。
  - 板上训练配置建议（数据支撑）：320x240 CPU 训练 BATCH_SIZE=128 物理不可行（激活+工作区 ~2GB 起，无论缓存/预取怎么调）；建议 `BATCH_SIZE ≤ 64`（余量紧）或 **32**（实测安全），大 tub 配 `CACHE_MAX_BYTES = 134217728`（128MiB）。`mycar/myconfig.py` 当前 BATCH_SIZE=128，板上自训请改为 32/64——本次未代改，属用户训练策略决策；远端 GPU 训练流不受影响。
  - 测试：新增 `donkeycar/tests/test_image_cache.py` 14 项（LRU 淘汰/预算不变量/get 刷新/缩预算/覆盖同键/槽位语义/命中==重载/多 epoch 平稳/__copy__ 共享/预算下放）；`test_pipeline`+`test_training_pipeline`×24+`test_drift_replay`×14+`test_image_cache` 全绿。工作区纪律：未 commit，模板 CRLF 行尾保持（cfg_basic 以二进制方式插入单行）。
  - 定位沉淀（2026-10-10）：实测证明板上训练内存贴红线且速度无收益，用户拍板 **A1 只做推理、训练走远端 GPU**；应急配方与完整实验矩阵/手法/教训见 `docs/arch/a1-board-train-vs-inference.md`。

## 2026-10-09 (264)

- feat(camera): 车端分辨率 160x120 → 320x240，全链路（WebRTC/采集/筛选/训练/推理）原生 320x240
  - 改动只有一处配置：`~/projects/mycar/myconfig.py` 增加 `IMAGE_W=320 / IMAGE_H=240`（此前 myconfig 未覆盖，config.py 默认 160x120 生效）。该值是五条链路的共同源头：相机采集（Webcam/pygame）、tub 记录、训练集加载 resize（`load_image_sized`）、模型输入 shape（`get_model_by_type`）、autopilot 输入帧。WebRTC 流尺寸 `DRIVE_VIDEO_WIDTH/HEIGHT` 本就是 320x240——升级前是 160x120 经 `DriveVideoFrameBuffer` cv2.resize 上采样的模糊画面，升级后 `_resize` 命中等尺寸直通分支，少一次 resize 且画面原生清晰。
  - 实测（犀牛派 A1，Ubi Camera v4 @pygame/RGB，`manage.py drive` 重启后）：
    - drive 主循环 58.7 Hz（`source_fps` 即 bridge `run_threaded` 节拍，与 160x120 时的 59.1 持平；4 倍像素几乎零成本，因为编码器此前就按 320x240@60 调优过——VP8 cpu-used/noise-sensitivity 那轮）；
    - WebRTC 会话 sent_fps 58.7、frames_dropped 0、jitter 4ms、degraded=false；浏览器探针（`e2e/webrtc-browser-probe.mjs`）pass=true；
    - TFLite 推理 p50 2.9ms(160x120 旧模型) → 13.7ms(320x240 新模型)，仍在 60Hz 预算 16.7ms 内；Keras float 路径 53.5ms 超预算——车端自动跑请选 `.tflite`（训练产物自动双份，UI 按扩展名下发类型）；
    - 采集：TubWriter 写入 320x240 jpg 实测 696 fps（60Hz 需求的 11 倍），单帧 45.5KB（160x120 的 ~4 倍），录制时磁盘写入 ~2.7MB/s；
    - 训练：本机 CPU linear 97~104s/epoch（651 records、BATCH_SIZE 64、与 drive 进程并行负载下），旧 160x120 tub 与新 320x240 tub 混训正常（加载时统一 resize 到 cfg 尺寸）；远端 GPU 训练流（train_online 打包上传）不受影响，分辨率随 cfg 打包带走；
    - 筛选：`/api/tub/load` + `/api/tub/image` 对 320x240 tub 端到端取图验证通过（端点只透传 jpg 字节 + ETag 缓存，分辨率无关）。
- fix(pilot_holder): 热加载新增模型输入形状校验——旧分辨率模型在加载期显式拒绝，不再等到 autopilot 首帧炸掉 drive 主循环
  - 背景：`PilotHolder.run()` 直接把相机帧喂给模型，vehicle 主循环对部件异常的策略是 traceback 后整体 stop（`vehicle.py` 只捕 KeyboardInterrupt）。分辨率提升后若误选旧 160x120 模型（web UI 模型列表仍可见），首次推理形状不匹配异常会带停整个循环。校验放在 `PilotHolder._build`：`get_input_shape('img_in')` 尾三维 ≠ `(IMAGE_H, IMAGE_W, IMAGE_DEPTH)` 时抛 ValueError，经桥接层回传 Web UI「车端热加载失败」，旧模型保持不变。注意 shape 元素可能是 np.int32，须先转 Python int 再比较（否则 `isinstance(d, int)` 判断静默放行——首版就栽在这）。
  - 实测：旧 `pilot_1791379009443.tflite` 加载被拒（报错含两边分辨率与两条出路：重训或改回配置）；新训 320x240 tflite 正常加载推理；`test_pilot_holder_hot_load` 等 77 项相关测试全过。
- fix(webui/e2e): 修复浏览器探针采样必挂——`page.evaluate` 传入函数不能引用模块闭包
  - 现象：探针每次都在采样期报 `Execution context was destroyed`，重试亦然；且无对应导航/请求失败日志，极具迷惑性。
  - 根因：`sampleInPage` 内引用了模块作用域的 `percentile`。Playwright evaluate 只序列化函数源码，闭包变量不会进页面 → 页内 rVFC 采样结束时 `percentile is not defined`（PAGEERROR 可见），promise 永不 resolve，挂起的 evaluate 被页面后续 react-router 懒加载 chunk 失败触发的整页 reload（react-vendor 内置 location.reload()）以 "Execution context was destroyed" 拒绝。
  - 修复：分位数计算内联为页内局部 `pctl`；等待/采样循环对 ctx-destroyed 容错并最多重试 3 次（首帧前后的首装 reload 同样容忍）。
  - 实测：修复前连续 6+ 次失败，修复后 pass=true（headless 渲染 45fps 为 SwiftShader 软渲染瓶颈；硬件加速真标签页 browser_fps 58.4）。
  - 边界与注意：旧 160x120 数据/模型仍可读可训（训练加载时放大插值，无新信息但流程兼容）；`models/pilot_1791379009443.*` 为旧分辨率模型，热加载会被新校验拦截；新采集请用 320x240，分辨率切换期不要混用不同分辨率模型。

## 2026-10-07 (260)

- tools(npu): 收入 NPU/参考对照的固定流程四件套 `scripts/npu_eval/`
  - 动机：每转一版模型都要回答"输出准不准、哪个头退化"，而临时脚本容易犯两个错——① 直接取 tub 前 N 张（实测 787 帧里仅 272 帧唯一，重复帧会让"连续帧输出相同"伪装成模型退化）；② 回归/标量输出上用余弦相似度（单元素向量符号翻转即误报 -1）。
  - 内容：`make_eval_set.py`（去重 + 有真值时按真值分层抽样 + 生成能推双侧的合成图）、`npu_eval.py`（aidlite/QNN240+DSP，默认 AIMO 的 `/255` 输入约定）、`ref_eval.py`（工程 TFLite 的 float32 参考，尺度按源模型走）、`cmp_eval.py`（逐头平均/最大 |Δ|、非零帧数、合成输入逐项对照）、README（尺度对照表 + 实测样例 + 注意事项）。
  - 实测（DKG-1，21 帧去重真实图）：混入合成图校准的 INT16 版 steering 平均|Δ| **0.0031**（非零 21/21）、throttle **0.0020**；仅 tub 校准的旧版 steering 非零 **0/21**。
- fix(npu): 修「AIMO 单侧校准把输出头截死」——新增 `--calib-mix-synth`（校准集混入合成图）
  - 现象：NPU 模型（INT8/INT16 均）在真实车帧上 steering **恒为 0**，而 float32 参考在同一批帧给出 −0.159~−0.338（21 帧去重抽样、21 个不同值）。先怀疑测试帧选取，遂去重（787 帧里仅 272 唯一）并按转角均匀抽样 —— **仍全 0**，排除。
  - 定位：用合成输入（黑/白/灰/左右分块/上下分块）探响应 → 发现**每个输出头只保留一侧符号**（steering 负→0、throttle 正→0）；再读**原始整型**张量确认值为 0 → 不是索引/读取问题，是量化范围问题。
  - 根因：AIMO 按**校准数据**的激活范围给每个张量定 min/max。tub 真实帧的参考输出恰好单侧（steering 全负、throttle 多为负）⇒ 输出张量被标成单侧范围 ⇒ 反号值被压到零点。
  - 修复：`donkeycar/tools/aimo_npu_convert.py` 新增 `--calib-mix-synth N`（建议 ≥30），在校准集里混入 black/white/gray/左右分块/上下分块/渐变/噪声合成图，与真实帧按 `N:(max−N)` 混合，把输出范围拉回双侧。
  - 实测（21 帧去重真实图 vs float32 参考）：steering 平均|Δ| **0.2307 → 0.0031**（最大 0.0058，非零 **21/21**）；throttle 平均|Δ| 0.0017 → 0.0020（非零 21/21）；推理 **0.84 ms/次**（50 次）。车端主用模型更新为 `DKG-1_qcs6490_w8a16_mixcal.qnn240.ctx.bin.aidem`（旧的取帧单侧校准版本移入 `models/_superseded/` 留档）。
  - 判据与复现：`docs/npu/AIMO量化校准-单侧校准陷阱.md`（含"读原始整型张量 → 合成图推双侧 → 换混合校准集"三步判据）。
- feat(npu): 收入 aidlite 的 C-ABI 外壳 + ctypes 门面 —— 工程 Python 版本直接跑 NPU（回到单环境）
  - 背景：本板镜像的官方 aidlite 绑定是 `soaidlitesdk.cpython-310-aarch64-linux-gnu.so`（pybind11 扩展模块，ABI 按 Python 版本锁死：3.12 实测 `ImportError: Python version mismatch ... compiled for Python 3.10 ... 3.12.14`），而工程 `python_requires >=3.11` 且 `donkeycar/__init__.py` 有 `minor < 11` 硬门槛 ⇒ 工程自己的解释器无法 `import aidlite`，NPU 只能依赖额外的 3.10 环境（而该环境装不进工程）。AidLux 亦不提供任何 py3.12 包。
  - 方案：镜像自带官方头文件 `/usr/local/include/aidlux/aidlite/aidlite.hpp`（726 行）与 `libaidlite.so`（与 Python 版本无关，任意解释器可 dlopen）→ 自建 `extern "C"` 外壳（151 行）+ ctypes 门面（375 行，API 形状对齐官方绑定：`Model/Config/InterpreterBuilder/Interpreter` + 各枚举）。`set_input_tensor/get_output_tensor` 一律 `is_native=false`，由 aidlite 按模型自带量化参数做量化/反量化。
  - 为什么 ctypes 可行：这是**运行期绑定**，不走 CPython C-API —— 外壳 `PyInit_*` 入口 0 个、引用的 Python C-API 符号 0 个（对比官方扩展模块：1 个入口 + 141 个 C-API 符号），因此**不锁 Python 版本、不需要 `python3-dev`**，只需 `g++`。
  - 落地：`scripts/aidlite_cabi/`（外壳 cpp + 门面包 + `rebuild.sh` + README + 换设备依赖清单）。`rebuild.sh` 是**探测式且幂等**的：目标解释器已能用官方绑定则直接跳过；缺头文件/库/g++ 给准确修复命令；重复运行=重编重装（升级 aidlite-sdk 后正是需要跑一次）。`libaidlite_cabi.so` 按本机头文件编出，**不入库**（`.gitignore` 已加）。
  - 实测（Python 3.12.14 + aidlite 2.5.1.304 + `DKG-1_qcs6490_w8a8.qnn240.ctx.bin.aidem`）：`Model.create_instance` ✅、`set_model_properties rc=0`、`init()=0`、`load_model()=0`、输出张量名 `['StatefulPartitionedCall_0','StatefulPartitionedCall_1']`；直调 aidlite **0.88 ms/次**（20 次），经工程 `NpuLinearPilot` **1.68 ms/次**（100 次，含 pilot 归一化）；与 3.10 官方绑定输出**逐位一致** `[0.0, -0.062795]`。授权不受影响（license 校验在 `libaidlite.so` 内）。
  - 边界：只实现车端 NPU 用到的子集（`Context/TensorInfo/DeviceInfo/缓冲区接口` 未实现）；aidlite 的 TFLite/CPU 后端经此门面 `init()` 返回 1（有 TF 的解释器走原生 TF 路径，本环境不用该路）；**aidlite-sdk 升级后需重跑 `rebuild.sh`**；官方若提供匹配 ABI 的绑定应改回官方。
- fix(npu): AIMO 转换修复「校准集被静默跳过」+ 源模型类型自动识别 + 精度/校准集可选
  - 现象：把 tub 真实车帧当校准集传入后，服务端仍报 `No quantization data uploaded`，一次任务白跑。
  - 根因①（关键）：`CalibrationDatasetType.Custom` 的枚举值是**空字符串 `''`**，而脚本传的是字面量 `"custom"` —— SDK 内部「`mode == Image` 且 `dataset == Custom` 才真正上传」的守卫条件不成立，**上传被静默跳过**，调用不报错，直到提交后服务端才暴露。（`mode="cv"` 恰好没事：`CalibrationDataMode.Image` 的值就是 `'cv'`，字符串相等成立。）
  - 根因②：源模型类型被写死 `SourceModelType.ONNX`，现成的 `.tflite` 必须先转 onnx 才能送 AIMO；而 onnx 与 TF 2.19 的 protobuf 依赖不可共存（onnx ≥1.23 需 protobuf ≥6.31，TF 2.19 需 <6），还会把 numpy 顶到 2.x（AidLite 要求 <2）。
  - 修复：
    1. 量化参数改传 **SDK 枚举成员**（`CalibrationDataMode.Image` / `CalibrationDatasetType.Custom` 或内置集成员），并新增**上传后自查**：`quantize_options.calibration_data_files` 为空时打印告警，不再静默。
    2. 新增 `resolve_source_type()`：按扩展名/目录自动识别 `.tflite / .onnx / .pb(frozen) / .pt,.pth / saved_model`，也可用 `source_type` 显式指定；`new_task` 改用 `getattr(SourceModelType, src_type)`。
    3. 新增 `--precision INT8|INT16|FP16`（`ModelDataPrecision` 的 `A8_W8 / A16_W8 / Afp16_Wfp16`），并**按精度组装参数**：`quantize_mode` 与 `enable_per_channel_quantize` 是 INT8/INT16 专用，与 FP16 混用会被服务端拒（`code=201 Transform Params Error : unsupported mix precision options`）。
    4. 新增 `--calib-dataset imagenet|coco|face|normal`（无校准 tub 时的内置校准集）。
    5. 校准图由**软链改为真实拷贝**（`shutil.copy2`）—— AIMO SDK 上传不跟随符号链接，软链等于没传。
  - 实测（`DKG-1.tflite` → QCS6490 / QNN 2.40，tub 真实车帧 100 张校准）：`[2.5/5] 校准集已上传: 100 张 -> 100 个 URL`，服务端 **30 s** 完成 int8 转换（`w8a8`）；`--precision INT16` 亦成功（`w8a16`）。两版产物的 **steering 输出头量化后恒 0**（读原始整数张量即为 0，与校准集无关），throttle 与 float32 参考吻合（INT16 Δ6.8e-4）——属量化精度问题，另开条目跟进。
  - 注：**不要把 `onnx` / `tf2onnx` 装进带 TF 的项目 venv**（`AttributeError: 'MessageFactory' object has no attribute 'GetPrototype'` 或 `VersionError: gencode 6.31.1 runtime 5.29.6`，两者不可共存）；确需 onnx 就在独立 venv 里转，只把产物交给 AIMO/设备。

## 2026-10-07 (261)

- feat(webui): Trainer 页模型列表新增「转 NPU」——图形化 AIMO 云转入口（.aidem 产出即列表可见）
  - 动机：`donkeycar/tools/aimo_npu_convert.py` 此前只能 SSH 上车敲 CLI（参数长、云端轮询动辄几十分钟、日志肉眼盯），想把训练完的 `.tflite`/saved_model 转成 QCS6490 NPU 模型在网页端一步完成。
  - 后端：完全复用训练 job 基础设施——`trainer_engine.py` 新增 `aimo` job 模式，以子进程跑 `python -m donkeycar.tools.aimo_npu_convert`（与 `run_local` 同管道：stdout/stderr 逐行泵进 SSE 日志流），解析 `[n/5]` 阶段行为粗粒度进度、`[5/5] 已下载到:` 为产物路径（`job.result_path`）；停止 = terminate 子进程。新端点：`POST /api/trainer/train/aimo`（状态/日志/停止复用 `/train/{job_id}/status|logs|stop`）、`GET /api/trainer/aimo/key-status`（`find_spec` 探测 aplux_aimo + 按工具同优先级判 API Key 是否已配置，只回布尔与来源不回 key；刻意不在后端进程 import donkeycar 避免连带加载 TF）。
  - 前端：`ModelsList` 头部「转 NPU」按钮（任意路径手填）+ 可转换类型行内 Cpu 按钮（`.tflite/.onnx/.pb/.pt/.pth/.savedmodel`，`.h5/.aidem/.ckpt` 不显示）；新组件 `NpuConvertModal`：源路径/输出目录/精度 INT8|INT16|FP16/校准 tub 下拉（来自 `/trainer/tubs`）/校准张数/合成图混入数——无 tub 时切换为内置校准集选择，单侧校准陷阱提示直接进表单；转换期弹窗内 SSE 实时日志 + 阶段进度条，终态后查 REST 补拿产物路径展示；运行中可关窗（后端继续跑），完成后回调刷新模型列表。未装 SDK/Key 时开弹窗即黄色警告，避免白跑。
  - 工具：`aimo_npu_convert.py` 的 `aplux_aimo` 导入失败改为友好报错（原样裸 traceback 会整屏进 Web 日志面板）。
  - 测试：后端新增 `test_trainer_aimo.py` 7 例（job 化与命令行组装/参数校验/key-status 不泄漏/key-status 未配置/result_path/阶段与产物路径解析），全套 582 passed；前端新增 15 例（isNpuConvertible/警告横幅/参数映射/SSE 驱动进度与终态产物路径/停止/行内按钮显隐/头部入口），全套 398 passed + `tsc` 与生产构建通过。
  - 实测（真机 Playwright + 临时 uvicorn 8027）：弹窗开合、SDK/Key 缺失警告横幅、提交后子进程日志回流（无 SDK 时友好报错行）、失败终态 + Exit code 展示均正常；AIMO 云端全链路（登录→提交→轮询→下载 .aidem）待板卡配置 `AIMO_API_KEY` 后按 CLI 同路径生效。

## 2026-10-07 (262)

- fix(npu): AIMO 产物为 zip 压缩包时自动解压进 Models——自包含子目录 + 列表透出 .ctx.bin.aidem
  - 现象：Web 端「转 NPU」完成后 models 目录里落的是一个 zip（`<模型名>_save_path.zip`），车端/列表都不能直接用，还要 SSH 上车手动解压摆位。
  - 根因：AIMO SDK 的 `task.download(OutputModel)` 下载的就是整包（内含 `*.ctx.bin.aidem`、x86 模拟器变体 `lib*.x86.so.aidem`、`qnn_model_info.json`、htp 配置等 7 个文件）。且 `npu_pilot.load()` 硬性要求 `qnn_model_info.json` 与 `.aidem` **同目录且文件名固定**（donkeycar/parts/npu_pilot.py:133）——多个 NPU 模型平铺在 models/ 会互相覆盖形状定义。
  - 修复（`donkeycar/tools/aimo_npu_convert.py` 新增 `_unpack_if_archive`）：下载后检测 zip → 安全解压（zip-slip 校验）到 `models/<zip 名>/` 自包含子目录 → 删除压缩包 → `[5/5] 已下载到:` 直接报车端模型路径（Web 端弹窗的产物路径随之正确）；优先取 `*.ctx.bin.aidem`，无 .aidem 时报目录。CLI 与 Web 共用此路径，均即时生效。
  - 配套：`/api/trainer/models` 扫描一级子目录，把其中的 `*.aidem` 以 `<目录>/<文件名>` 透出（跳过 x86 变体与 `.savedmodel`）；`load_model` 的相对路径校验本就允许 `models/<一级子目录>/<文件>`，前端 `./models/${name}` 拼接天然兼容，Drive 页「加载到车端」对解压产物直接可用。
  - 迁移与实测：已把本次转出的 `pilot_1791379009443_save_path.zip` 用新逻辑落成 `models/pilot_1791379009443_save_path/`（zip 清理）；重启 8001 实例后模型列表同时显示 `.tflite` 与 `<目录>/…ctx.bin.aidem`，key-status 正常。测试：新增 `donkeycar/tests/test_aimo_npu_convert.py` 5 例（ctx.bin 优先/回退、zip-slip 拒收、非 zip 原样、无 .aidem 落目录）+ `test_trainer_models.py` 2 例（子目录透出与 .savedmodel 不误扫），backend 全套 584 passed。

## 2026-10-07 (263)

- fix(npu): 修「切换 .aidem 失败 init rc=1」与「Arena 扫不到 aidlite_linear」——板卡缺 QNN240 后端 + Arena 列表不扫子目录
  - 现象①：Drive 页切换 .aidem 模型，车端报 `interpreter.init() 失败 rc=1`；现象②：Pilot Arena 模型列表过滤 aidlite_linear 后为空。
  - 根因①（环境）：aidlite 本体能 import，但 `_quiet_c()` 静默层下被吞的原生日志显示 `dlopen(/usr/local/lib/libaidlite_qnn240.so) failure → Backend retrieve failed (StatusCode[100061])`——**QNN240 后端插件未安装**（板上只有 qnn236；此前 3.12 实验时装过 2.5.1.304，环境还原回滚后被清掉）。AIMO 产物目标 runtime 是 QNN 2.40，缺它必然 init 失败。
  - 修复①：`sudo aid-pkg install aidlite-qnn240`（2.5.1.304）。注意 aid-pkg 安装器**需要 PTY**（无 TTY 时报 `Get terminal width failed! Not Supported`），脚本化用 `printf 'y\n' | script -qec "sudo aid-pkg install ..." /dev/null`。装回后 npu_pilot 加载+推理实测通过（steering 0.042 / throttle −0.028，双侧非零——混合校准版输出头未被截断）；后端插件是 init 时 dlopen，车端常驻进程**无需重启**即生效。
  - 根因②（代码）：与上一条目同款问题——`/api/arena/models` 只扫 models 顶层，AIMO 自包含子目录里的 `.ctx.bin.aidem` 不上列表。修复：同款一级子目录扫描（name 带 `<目录>/` 前缀，跳过 x86 变体与 .savedmodel，遵守 model_type 扩展名过滤）；`/pilots/load` 收列表返回的绝对路径，无需改动。
  - 实测：重启 8001 后 `/api/arena/models?model_type=aidlite_linear` 列出该模型；`POST /api/arena/pilots/load`（aidlite_linear）加载成功、随 unload 释放。测试：`test_arena.py` 新增 2 例（子目录透出+过滤），backend 全套 586 passed。
  - 注：`aidlite-qnn240` 是系统级包，不在 git 里——**换板/还原环境后需重装**（见环境备份记忆）。

# 变更日志

## 2026-11-02 (275)

- fix(layout): 顶栏 Donkey 与 Drifter Console 入口间距对齐其余导航项
  - 背景：两个入口包在 `display:contents` 包装层里，nav 的 `space-x-6` 只作用于直接子元素，包装层不产生盒模型，导致二者之间几乎无间距（截图逐列像素实测约 2px），其余导航项（Drive/Tub Manager/Trainer/Pilot Arena）间距均为 24px。
  - 修复：包装层补 `space-x-6`（display:contents 不影响其子元素 margin 在 nav flex 布局中生效）；Playwright 1440px 顶栏截图逐列像素实测 Donkey→Drifter Console 间距 24px，与其余导航项一致；`tsc -b --noEmit` 通过，vitest 61 文件 / 474 项全过。

## 2026-11-02 (274)

- feat(webui): 删除左侧「连接器」抽屉，模拟器选择并入 Drive「驾驶目标」卡片——切到模拟器目标后自动发现局域网模拟器，点选 IP 即自动保存
  - **背景**：模拟器选择原先藏在左缘「连接器(Connectors)」抽屉的 SimulatorConfig 卡（SIM_HOST 输入 +「启用模拟器模式」开关 +「自动发现模拟器」按钮 + IP 列表 +「保存配置」按钮），与 Drive 页「驾驶目标」卡的真车/模拟器切换功能重复且互不可见；按用户要求删除抽屉入口，只保留驾驶目标一处入口。
  - **删除**：`SidePanel.tsx` 连接器抽屉与触发按钮（Loaders 抽屉的 ConfigLoader 保留）；`SimulatorConfig.tsx` 组件删除；`useStore.ts` `activeDrawer` 类型收窄为 `'loaders' | null`；`tubnav.ts` 删除 SimulatorConfig 专用 22 个 i18n 键（`tub.notAvailable` 因 TubLibrary 在用以新注释保留）；`common.ts` 删 `common.sidePanel.connectors`；两个主题 css 删 `Toggle simulator mode` 死规则；App.tsx 注释同步。
  - **迁入**（`DriveTargetCard.tsx`）：`target === 'sim'` 时卡片内以 border-t 展开模拟器选择区——进入即自动扫描局域网（无「自动发现」按钮，同次停留不重扫、切走再切回重扫），IP 列表样式对齐原 SimulatorConfig（Wifi + `ip:port` + 延迟，当前 SIM_HOST 高亮）；点选 IP 立即自动保存 `{SIM_HOST, DONKEY_GYM: true}` 并进入既有「已保存待重启」+ 重启驾驶流程（无「保存配置」按钮，点当前已选 IP 不重复保存）；保留 SIM_HOST 手动输入兜底（失焦/回车自动保存）。「启用模拟器模式」开关由既有真车/模拟器分段切换替代。
  - **i18n**：`drive.ts` 新增 6 键（simScanning/simFoundTitle/simNotFoundHint/simHostLabel/simHostPlaceholder/simHostSelected，zh/en 成对）；`drive.targetSimNotFound` 文案去掉已删除的 Connectors 抽屉指引。
  - **测试**：`DriveTargetCard.test.tsx` +4（进入 sim 自动发现并渲染列表、点选自动保存+待重启、点当前已选不重复保存、未发现提示+手动输入自动保存）；`useStore.test.ts` 删 connectors 抽屉回归用例（loaders 姊妹用例覆盖）。前端 58 文件 398 测试全绿、tsc/eslint 通过。

## 2026-10-30 (273)

- fix(drive/camera): 审计批次 2 项修复——键盘驾驶输入框 keydown 误触（#512）+ Webcam 灰度分支双根因（#513）；另按标准 lint 验证清理 6 个既存未使用绑定/参数（无行为变化）
  - **#512 键盘驾驶输入框 keydown 误触**（`src/hooks/useKeyboardDrive.ts`）：keydown 此前不判断事件来源，在 Drive 页输入框（INPUT/TEXTAREA/contenteditable）中打字会误触 I/J/K/L 驾驶键，推动油门/转向。修复：按 `useDriveHotkeys` 同款 editable target 守卫在 keydown 一侧忽略；keyup 不做过滤、blur 全清（#508）保持不变——先按住驾驶键再聚焦输入框后松开仍能释放，不产生 #508 式油门残留。测试：`useKeyboardDrive.test.tsx` +2（输入框内 keydown 忽略回归、keyup 跨焦点释放）。
  - **#513 Webcam 灰度分支双根因**（`donkeycar/parts/camera.py` + `donkeycar/utils.py`）：其一是 `image_d=1` 分支调用 `rgb2gray(frame)` 而 `frame` 未定义，构造期 warmup 抓帧即抛 NameError 并被包装成 CameraError；其二是 `rgb2gray()` 的 uint8 回转用内置 `round(grey)` 对 ndarray 抛 TypeError。修复：改 `rgb2gray(self.frame)`（与 PiCamera.run() 既有写法一致）+ `np.round(grey).astype(np.uint8)`。测试：`test_webcam_framerate.py` 新增 mock pygame 用例——uint8 (160,120,3) 抓帧下断言 image_d=1 构造 warmup 与 run() 返回 (160,120) 单通道 uint8 灰度图，附 image_d=3 RGB 守护；未改动既有用例。
  - **lint 清理（无行为变化，不单独编号）**：标准 lint 验证要求 0 error，清理 6 个既存未使用绑定/参数——`HarnessPanel.tsx` HarnessGroup 未使用的 `t` 解构、`TubEditor.tsx` handleTouchEnd 未读取的 event 参数、测试 mock 未使用参数 4 处（TubEditorAiCleanModal 的 `t` 去 `_vars`、SimCollectCard 的 `start` 去 `_params`、ModelsList/apiFormData 的 mock 去 `..._args` 后以 vi.fn 显式泛型保持调用签名）；SimCollectCard 读取 mock.calls 处补 unknown[][] 断言语义不变。生产代码仅移除真正未使用的绑定/参数。
  - 最终验证（含合并最新 origin/Tony #514/#515 后复验）：Python 全量 **1033 过 16 跳**（558.93s）、后端全量 **614 过 1 跳**（14.87s）、前端 vitest **58 文件 395 全过**、`npm run check`（tsc -b --noEmit）通过、lint **0 error / 12 warning**（均为既有 react-refresh/exhaustive-deps 类）、build 通过（6.07s）。PR/部署/OTA 由收尾主流程执行，落盘时尚未完成，此处不作声明。

# 变更日志

## 2026-10-25 (272)

- fix(drive): 第五轮审计（驾驶控制安全链）4 项前端修复——本地输入源停摆/断连时旧控制值残留（#508；FW 侧 pilot 失效保护见 Firmware #185 / v1.10.15；CHANGELOG 编号让号：与 #509 并行撞号 (271)，后到者让号为 (272)）
  - **#508-Bug2（安全）手柄断连旧油门残留**（`src/hooks/useGamepadDrive.ts`）：pad 变 null 只 `setConnected(false)`、lastValueRef 不清零，电池耗尽/蓝牙断连瞬间油门非零时 60Hz 控制循环继续发送旧油门。修复：断连时清零 lastValueRef 并 `onChange(0,0)` 上报一次兜底。
  - **#508-Bug4（与 Bug2 同根，统一方案）本地输入源停摆 ref 冻结**：`getCurrentControl`（`src/pages/DrivePage.tsx`）对本地源无新鲜度检查——section 滚出视口后输入 hook 停摆（#178 停表机制），冻结的 ref 只要 WS 连着就继续发值。统一方案：新增 `src/lib/inputFreshness.ts`（`LOCAL_INPUT_STALE_MS=300` + `freshControl()`），四个本地源 ref（joystick/keyboard/gamepad/gyro）全部扩展 `updatedAt` 时间戳，mux 与 esp32 源（`ESP32_RC_STALE_MS`）同款过期检查，超时即输出 0。配套把各源改为「源活着就连续上报」：gamepad/gyro 去掉值变化门控改为每帧上报（keyboard 本就每帧），`VirtualJoystick` 拖拽期间新增 rAF 心跳重发当前值（指针静止不触发 pointermove，防稳持被 300ms 过期误杀）。
  - **#508-Bug3（安全）键盘无 blur 清零**（`src/hooks/useKeyboardDrive.ts`）：按住 I 时 alt-tab/点击其它窗口（分屏下页面仍可见）→ keyup 永不触发 → rAF 油门爬到 1.0 保持。修复：`window` blur 时四键全清，既有回中逻辑自动收回 0。
  - **#508-Bug5 useDriveWebsocket catch 重连不查卸载**（`src/hooks/useDriveWebsocket.ts`）：`new WebSocket(url)` 构造抛异常时 catch 直接 `setTimeout(connect)` 不查 `mountedRef`——卸载清理先跑、重连定时器后排时，已卸载组件会被无限拉起重连。修复：catch 分支加 `mountedRef.current` 检查（与 onclose/onerror 对齐）。
  - 测试：新增 `src/lib/inputFreshness.test.ts`（新鲜透传/过期发 0/压线/自定义阈值）、`src/hooks/useKeyboardDrive.test.tsx`（按住爬升+松开回中、blur 全清收回 0）、`src/components/drive/VirtualJoystick.test.tsx`（按下拖动上报、松开回中、稳持心跳持续重发）；`useGamepadDrive.test.tsx` +2（断连清零上报 0、值不变每帧连续上报）；`useDriveWebsocket.test.tsx` +1（构造抛异常：挂载中按间隔重连、卸载后不复活）。前端全量 **vitest 377 全绿**（56 文件）+ `tsc -b --noEmit` 通过。

# 变更日志

## 2026-10-25 (271)

- fix(bridge): 车端 WS 桥控制数值转换补防护——畸形 angle/throttle 不再断开车端连接（#509）
  - `donkeycar/parts/drive_api_bridge.py` `_handle_message` 的 `float(msg["angle"/"throttle"])` 裸奔：畸形值 ValueError 穿透 `async for`（只捕获 JSONDecodeError）→ `_connect_loop` except → 车端 WS 断开，一个重连周期（3s）内控制停更。后端 routers/drive.py 已于 #489 修过转发前过滤，本处补齐车端侧纵深防御（旧版后端/直连场景仍可触发）。
  - 修复：转换包 try/except (TypeError, ValueError)，畸形值忽略该字段并打 warning（与后端 #489 同款防护）。
  - 测试：`test_drive_api_bridge.py` +1 用例（字符串/嵌套对象/None 不抛异常、已生效控制值不被改动、后续合法消息正常生效），52 过。
  - 六轮审计区域①③④同步排查：pilot_holder/npu_pilot/throttle_filter/kinematics/keras、WebConsoleServer 全部端点（中央命令鉴权/STA 凭据脱敏/参数校验）、TubEditor/TubLibrary/TrainerPage/PilotArena/AiCleanModal（索引映射/删除确认/防重复/空值/清理）均无问题。

# 变更日志

## 2026-10-25 (270)

- fix(audit): 四轮审计 11 项修复（#498–#506，含三轮旧账清偿）——模拟器遥测/输入契约、AI 配置自愈、zcode 判定、SSE 多订阅 fan-out、相机路由阻塞、录制竞态、findcar 写盘反馈、probe 断连诊断
  - **#498 dgym 两项**：`delay_buffer` 只回放帧不回放 info——SIM_ARTIFICIAL_LATENCY>0 时 pos/speed/cte/gyro 全冻结（非延迟路径有 `self.info = current_info`，延迟路径漏了）；`_set_frame` 在 cv2 缺失/resize 异常时把渲染分辨率原始帧直接当 NN 输入放行。修复：回放帧同步恢复 info；fallback 改为 img_w×img_h 占位空帧（契约：NN 输入恒为 img_w×img_h）。
  - **#499 ai-config 自愈 + 原子写**：配置 JSON 损坏时 `_load_state` 抛 400 令全部端点瘫痪（只能手删文件）；`_save_state` 非原子写。修复：损坏回退默认态 + 告警；保存改 tmp+rename。
  - **#500 zcode-remote 两项**：`pgrep -f` 子串宽匹配把 tail/vim 误判为桌面端在跑（/link 空转 25s）→ 改 /proc cmdline 首参精确匹配（非 Linux 回退锚定 pgrep）；`_cdp_eval` recv 无超时（渲染进程冻结时按钮转 40s）→ eval 加 5s 超时走兜底。
  - **#501 ManifestIterator 关句柄**：迭代换 catalog/终止时不 close（每个 Catalog 持 2 组句柄，全 tub 迭代累计 2N 个靠 GC 兜底）→ 换 catalog 与 StopIteration 前显式 close。
  - **#502 SSE 单队列多订阅者互偷（trainer + connector 同款）**：`_sse_event_generator`/connector event_stream 直接消费共享 `job.log_queue`，两个页签同看一个任务各缺一半日志。修复：TrainingJob/ConnectorJob 增加 `subscribers + subscribe()/unsubscribe()/publish()` fan-out，两处 SSE 消费端改为独立订阅、连接断开自动退订；旧 `log_queue` 字段移除。
  - **#503 camera_start 阻塞事件循环**：`start_camera_loop`（重入守卫含两级 join 2s+close）直接在事件循环线程跑，相机重启时全 API/WS 卡最多 4s → 放 `asyncio.to_thread`（与 camera_stop 同款）。
  - **#504 停录制竞态**：`stop()` 先 close 再置 None，与相机线程 write_record 存在 check-then-use 窗口（close 后写入抛异常可杀相机循环）。修复：stop 先断生产者引用再关资源 + SyncRecorder 加 `_closed` 防护（close 后 on_camera_frame/on_telemetry no-op）。
  - **#505 findcar 写盘反馈**：写失败（磁盘满/权限）仍返回 200 伪装成功 → `save_config` 返回 bool、响应加 `saved` 字段，顺手改原子写（tmp+rename）。
  - **#506 mypc_probe 断连误判**：SSH 通道探测中途死掉时把"命令失败"判为 Windows 目标机给出错误建议 → uname 失败先复查 `transport.is_active()`，已死按"连接中断"上报。
  - 测试：dgym +2、ai_config +2、zcode +3、datastore +1（迭代器关闭 spy）、新增 test_job_event_fanout.py 3 例（publish fan-out / 双 SSE 流各收全量 / connector 同款）、drift_router +1（工作线程断言）、sync_recorder +1（closed 防护）、findcar +2、probe +1（FakeSsh 补活 transport）；后端全量 **609 过 1 跳**、donkeycar 核心 **608 过 16 跳**。

# 变更日志

## 2026-10-25 (269)

- fix(drift/arena/simcollect): 三轮审计 5 项修复——漂移安全双缺口（遥测缺失看门狗短路 + 下发失败不可见）+ Arena 缓存串台 + 采集任务 GC 卡死 + stop 竞态（#492–#496）
  - **#492（安全）drift_engine 遥测缺失看门狗**：`_check_engaged_watchdogs` 的 `is not None` 前置条件使"遥测从未到达"（车端 ws 从未连上）时停滞看门狗永不触发——ENGAGED 期 yaw_rate 恒 0 无陀螺负反馈、前馈直接 saturate 转向，三重看门狗全失效。修复：`_last_telemetry_t is None` 单列触发"遥测缺失"（比停滞更陈旧，更危险）；两个既有看门狗用例（检测丢失/下发失败）同步改为喂一次遥测构造，并新增"无遥测 ENGAGED 必须触发"用例。
  - **#493（安全）routers/drift 生产 send_sink**：fire-and-forget（run_coroutine_threadsafe 不取结果恒 None）使 `_SEND_FAILURE_LIMIT` 连续失败看门狗在生产接线是死代码，车端掉线时交还人工指令失败也不可见。修复：sink 内 `fut.result(timeout=2.0)` 回传布尔（异常/超时按 False），失败计数真正生效。
  - **#494 routers/arena 预测缓存串台**：缓存键只含 `(pilot_id, record_index, 图像参数)`，而 record_index 是全局 `current_records` 的位置下标——换 tub / 删记录重载后同一下标指向不同帧，直接命中旧 tub 缓存（user 取新记录、pilot 取旧图像，mae/rmse 全错）。修复：键加入 `current_tub_path` + 记录物理 `_index`。
  - **#495 routers/simcollect 任务 GC 卡死**：`asyncio.create_task` 返回值被丢弃（事件循环只持弱引用），任务被 GC 静默取消时 run() 从未执行、job 永远 pending，`get_running()` 把 pending 算占用 → 后续 /start 全部 409 直到重启。修复：`_spawn_run` 模块级集合持强引用 + done 回调释放，并对没走完 run() finally 的孤儿 job 兜底收尾（置 error、清 active_job_id）。
  - **#496 drift_engine.stop() 竞态**：读态→迁移两步不原子，相机线程看门狗在窗口内先迁走状态时 `stop_auto()` 抛 RuntimeError → 路由 409 无意义报错。修复：AUTO 分支捕获 RuntimeError 幂等返回（目标态本就是停止）。
  - 测试同步：watchdog +1 新用例（另 2 用例改构造方式）、test_drift_router +2（sink 离线 False/在线 True、stop 竞态复现不抛）、test_arena +2（换 tub/删记录重载均不命中旧缓存）、test_simcollect +2（强引用持有与释放、孤儿 job 兜底收尾）；后端全量 **596 过 1 跳**。

# 变更日志

## 2026-10-25 (268)

- fix(security): 全项目二轮审计 5 项修复——两处局域网可达的路径穿越/任意文件外传（#486/#487）+ WS 数值防护（#489）+ 训练进度回零（#490）+ SSE 连接泄漏（#488）
  - **#487 tub 图片接口路径穿越**：`routers/tub.py` 的 `get_image` 注释声称"ensure path doesn't go outside"但校验从未实现——`path=../../...` 经 OS 归一化逃出 tub 目录，无鉴权后端可被局域网任意调用者读出本机任意文件。修复：images/ 与 tub 根两个候选位置均 `realpath` 后限制在 tub 目录内（`_confined`），逃逸即 404；ETag/缓存沿用归一化路径。
  - **#486 harness OTA 任意路径外传**：`routers/harness_updater.py` 的 `ota_flash` 对请求体 `asset_path` 无限制，`path.read_bytes()` 后 multipart 上传到调用者指定的私网 IP——任意本地文件外泄通道。修复：`asset_path` 必须 resolve 后位于 `~/.donkeycar/downloads` 内否则拒绝；伴随修 `_filename_from_url` 文件名消毒（basename + 纯点号兜底），堵住恶意响应头穿越写出下载目录。
  - **#489 drive WS 数值防护**：`routers/drive.py` 客户端主路径 `float(msg["angle"])` 裸奔（挑战者判定同文件却有防护），畸形值抛 ValueError 穿透 except 导致连接清理被跳过（client_ws 残留、驾驶权靠 2s 超时兜底）。修复：try/except 忽略该条消息并打警告。
  - **#490 训练进度回零**：`web_online_trainer.py` 的 `_parse_training_output_web` 仅含 loss 的行走 elif 分支发 `percent=0`（注释却写 unchanged），前端进度条周期性闪零。修复：新增 `_last_global_percent`（__init__ 与每轮 `_stream_remote_training` 重置），loss-only 行沿用最近百分比。
  - **#488 SSE 连接泄漏**：`web_ui/frontend/src/hooks/useTrainingJob.ts` 的 EventSource 无卸载清理（同库 useSimCollectJob/useConnectorJob 均有），训练中离开 Trainer 页连接泄漏、remount 后 ref 与活跃连接失联。修复：补 `useEffect` 卸载关闭。
  - 测试同步：`test_harness_updater.py` +3（越界路径拒/目录内放行/文件名消毒）、`test_tub_sessions.py` +2（穿越拒/合法帧两形态不回归）、`test_drive_client_arbitration.py` +1（畸形值不断连且不穿透状态）、新增 `test_web_online_trainer_progress.py` 2 例（loss-only 保持百分比/新一轮重置归零）、`useTrainingJob.test.ts` +2（卸载关闭/无连接不误关）。

# 变更日志

## 2026-10-25 (267)

- fix(connector): 远程启动驾驶命令 nohup 环境变量前缀错误（#483）+ 品牌测试断言随 #476/#479 改名同步（#484）——2026-10-25 全项目审计 5 项修复之 DD 侧 2 项（Firmware 侧 3 项见 Firmware v1.10.13）
  - 背景：用户要求全面检查项目找出 bug 并全部修复。本会话审计（固件 371 + 后端 581 + 前端 365 + 主包 1026/1 共 4 套测试，外加双槽位切换新代码、漂移模块、launcher、find-car、连接器等约 20 个热点文件人工精读）共发现 5 项缺陷，按第 22 条流程先发 Issue（#483/#484/#181/#182/#183）、认领后修复。
  - fix #483（`web_ui/backend/remote_car_client.py`）：`build_remote_drive_start_command` 带 `bridge_server_url` 时生成的远端命令 `nohup DRIVE_API_SERVER_URL=... python manage.py drive` 中，POSIX shell 只把命令名**之前**的 `VAR=value` 词当环境赋值——写在 `nohup` 之后会被 nohup 当成要执行的程序名（本机实测 `nohup FOO=bar true` → exit 127），远程 drive 必然启动失败且 `.donkeycar_drive.pid` 登记的是已死进程。修复：改 `nohup env DRIVE_API_SERVER_URL=<url> python ...`（env 注入）。该接口当前无前端调用方（`startConnectorDrive` 已定义未接线），属潜伏 bug 主动修复。
  - fix #484（`donkeycar/tests/test_web_ui_branding.py`）：PR #476/#479（10-02）把 `index.html` 标题改为 `<title>DonkeyDrifter</title>` 但测试断言仍停留在旧文案 `<title>DonkeyDrift Web UI</title>`，主套件全量 1 failed（实测 1026 过 1 败 564s）；断言同步后转绿。#441→#444 同型教训（改被断言引用的内容必须同 commit 改断言）的再次重演。
  - 测试同步：`web_ui/backend/tests/test_connector.py::test_build_remote_drive_start_command_injects_bridge_url_safely` 强化——断言 `nohup env DRIVE_API_SERVER_URL=` 在位、裸 `nohup DRIVE_API_SERVER_URL=` 形式不得回归。
  - 验证：`test_web_ui_branding.py` 3 过、`test_connector.py` 33 过；主套件全量在会话 worktree 复跑全绿；前端无改动无需重建 dist；Firmware 无关。

## 2026-10-02 (266)

- feat(drive): 驾驶页新增「手柄桥模式」卡片——车固件 ↔ RC_BLE_Bridge 蓝牙手柄桥一键切换（配套 Firmware v1.10.12 双启动槽位）
  - 背景：HOT RC CT-8B 手柄要经 ESP32 BLE 桥接器（Firmware `examples/RC_BLE_Bridge`）连 Mac 操控 DD 页面里的模拟器；每次刷整固件太麻烦，方案二让车固件与桥固件分居 ESP32 两个 OTA 槽位（app0/app1），网页一键 10 秒互切。
  - 新增 `web_ui/frontend/src/components/drive/GamepadBridgeCard.tsx`：无 props，经 `useConsoleDevice()` 取车 IP，所有请求走 DD 后端 `/api/console/proxy` 同源代理（`consoleGetJson`/`consolePostText`，与顶栏 DEV 控件同款链路），**后端零改动**。状态机：`GET api/slot-info` 读槽位 → 车模式+`other_kind=bridge` 显示「手柄桥已就绪」+确认 Modal 后 `POST api/switch-slot`；桥运行中显示绿点状态+「切回真车」（切回成功后 `invalidateConsoleDeviceCache()`）；未装桥（`other_kind=empty/unknown`）按钮禁用并附补种指引（指向 Firmware RC_BLE_Bridge/README）；切换中琥珀徽章、2s 轮询至 `app` 翻转、40s 超时提示；读取失败按 ConsoleDevToggle 同款自愈 `refresh()` 重扫。样式复用 `Card/SectionCardTitle/Button/Modal` 与 DriveTargetCard 同款 zinc/cyan/emerald/amber 体系。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：`DriveTargetCard` 之后挂载，仅 `driveTarget === 'car'` 时显示（模拟器目标下不出现）。
  - `web_ui/frontend/src/i18n/messages/drive.ts`：zh/en 各新增 20 条 `drive.bridge*` 文案。
  - 固件契约：`GET /api/slot-info` 返回 `{"app":"car"|"bridge","running":"app0|app1","other":..., "other_kind":"car|bridge|unknown|empty"}`，`POST /api/switch-slot` 成功回 `ACK:SWITCHING` 后重启、对面空槽回 `400 NACK:NO_IMAGE`；车固件与桥固件接口对称，桥根页面含 "Drifter Console" 字样保证局域网发现在两种模式下均可用。
  - 测试同步：新增 `GamepadBridgeCard.test.tsx` 8 用例（mock 方式照 ConsoleControls.test.tsx）——桥就绪/确认弹窗与 POST 参数断言/未安装禁用/桥模式切回/车→桥轮询翻转全流程/桥→车 invalidate 调用/读取失败兜底+重扫/POST 失败不进入切换中。
  - 验证：worktree 内 `npx tsc --noEmit` 零错误、`npx vitest run` **53 文件 365 用例全绿**、`npm run build` 通过；Firmware 侧全链路已在实车实测（v1.10.12 切桥→BLE 广播「Gamepad MU02」→切回，见 Firmware CHANGELOG v1.10.12）。

## 2026-10-02 (265)

- fix(ui): 全站字体栈回最初版（更宽的首版栈）+ 品牌名去空格统一为「DonkeyDrifter」+ 找小车入口改名「Find-DKC」
  - 起因（用户报障）：用户确认 DD 与 DC 页面现字体都不是想要的「最开始那种」——最初版更宽、类似苹果自带/Safari 字体；并要求把「Donkey Drifter」中间的空格去掉、「找小车」入口改成「Find-DKC」。
  - 字体（回 fe144ad5 首版栈）：`web_ui/frontend/src/index.css` :root、`themes/theme-mus4.css` / `themes/theme-light.css` 的 .font-sans 重映射换回 `-apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans", Helvetica, Arial, sans-serif, "Apple Color Emoji", "Segoe UI Emoji"`（0784d454 的 system-ui 优先统一撤回；顶栏 DC 风格按钮本就锁该栈）；launcher 侧内嵌页同步——`donkeycar/launcher/server.py` 启动中转页与 D 菜单页 body、`terminal_static/terminal.html` toast/overlay。实测本机 Chrome + Playwright：system-ui 栈解析 Noto Sans CJK SC（标题 148.3px@20px/700），首版栈解析 Noto Sans（151.0px，更宽）；Apple 设备即 SF Pro。
  - 改名「DonkeyDrifter」（去空格，14 处）：前端 `index.html` 标题、`Layout.tsx` 品牌文字 + logo alt、`i18n/messages/common.ts` GitHub 链接中英两条、`launcher/server.py` 启动页标题、后端 `main.py` FastAPI title 与两条运行消息；测试同步 `GitHubLink.test.tsx`（3 处）、`test_branding.py`（2 处）、`test_launcher_menu_actions.py` 注释。
  - 找小车入口改名「Find-DKC」：`i18n/messages/common.ts` 按钮标签 `common.enterButtons.findCar` 与弹窗标题 `common.findCar.title` 中英四处（找小车/Find Car → Find-DKC）；`FindCarModal.tsx` 注释同步；测试断言走 i18n key 无需改。
  - 验证：vitest 52 文件 357 全绿、tsc -b --noEmit 通过、vite build 通过（dist 实测 `<title>DonkeyDrifter</title>`、5 处首版栈、无「Donkey Drifter」残留）；pytest 分两次跑（`tests/` 与 `web_ui/backend/tests/`，避开 test_findcar.py 同名收集冲突）全绿 + testpaths 全量绿。
  - Find Car（cloudflare/find-car，本地非 git）检查后本就是该首版栈，无需改动。

## 2026-10-02 (264)

- fix(drive): 模拟器预览全高清兜底——Drive 页面视频恒为 1920×1080，与 NN 处理分辨率彻底解耦
  - 背景（用户报障）：2026-09-07 (207) 已做「预览与 NN 输入解耦」（Issue #401/#405），但用户实测模拟器模式下 Drive 页视频仍是低清。根因：渲染分辨率完全取决于配置里的 `render_img_w/h` 键——用户实际跑模拟器的 `mycar/myconfig.py` 的 `GYM_CONF` 缺这两个键（连 `img_w/img_h` 也缺），dgym 回退按 NN 输入 160×120 渲染，预览帧=低清帧；且模板 `cfg_simulator.py` 默认渲染仅 640×480，即使生效也不是全高清。
  - `donkeycar/parts/dgym.py`：`render_img_w/render_img_h` 缺省回退由「NN 输入分辨率」改为 **1920×1080 全高清**——任何配置（含缺 render 键的旧配置）下 Drive 页预览都是最高画质；显式设置 render 键仍可覆盖；NN 输入（cam/image_array）始终为 img_w×img_h（dgym 内下采样），训练/推理不受影响。
  - `donkeycar/templates/cfg_simulator.py`：默认渲染分辨率 640×480 → 1920×1080（全高清），注释同步。
  - 用户本机配置（非仓库文件）：`mycar/myconfig.py` 的 `GYM_CONF` 显式补 `img_w/img_h`（160×120，与训练一致）与 `render_img_w/render_img_h`（1920×1080）。
  - 测试同步：`test_dgym_preview.py` 缺省用例重写为「无 render 键 → 请求 1920×1080 + cam_resolution=(1080,1920,3) + NN 帧下采样 120×160 + 预览帧 1080×1920」（新增 FakeFullHdEnv），模块 docstring 同步；`test_template_simulator_preview.py` 增补模板默认值 1920/1080 断言。实测 `pytest test_dgym_preview + test_template_simulator_preview + test_drive_api_bridge` **62 全过**。
  - 注：视频源在车端 `manage.py drive` 进程，需重启模拟器驾驶进程后生效；DD Web 后端/前端零改动，无需本机部署；Firmware 无改动、无需 OTA。

## 2026-10-02 (263)

- fix(ui): 驾驶目标选择栏浅色模式下不再是深色——theme-light 补 `bg-zinc-800/60` 映射
  - 现象（用户报障）：Drive 页「驾驶目标」分段选择栏（真车|模拟器）在浅色模式下轨道仍是深灰色，与白卡片格格不入。
  - 根因：`components/drive/DriveTargetCard.tsx` 选择栏容器用 `bg-zinc-800/60`，而 `themes/theme-light.css` 的浅色映射只覆盖 `bg-zinc-800`、`/50`、`/80` 三档，`/60` 漏映射——实测浅色下计算样式仍 `rgba(39,39,42,0.6)` 深底（边框 `border-zinc-700`→`--hairline` 早已正确映射）。
  - 修复（`themes/theme-light.css`）：新增 `html.theme-light .bg-zinc-800/60 { background-color: var(--surface2-a50) }`（`rgba(245,245,247,0.6)`，与 `/50` 同档浅灰底）；容器自带 hairline 边框已够描形，不再叠加 outline（避免边框+outline 双框）。全应用仅此一处使用非 hover 的 `bg-zinc-800/60`，其余 4 处均为 `hover:bg-zinc-800/60`（类名不同，不受影响）。
  - 验证：vitest 52 文件 **357 用例全绿**、`tsc --noEmit` 零错误、`npm run build` 通过；Playwright A/B 实测——修复前 `rgba(39,39,42,0.6)` 深底截图 vs 修复后 `rgba(245,245,247,0.6)` 浅灰截图（临时预览端口 8023，用后已回收）。
  - 注：合入后部署本机 8000；Firmware 无改动、无需 OTA。

## 2026-10-02 (262)

- feat(ui): Web UI 用户可见名称统一为「Donkey Drifter」
  - 背景：用户要求把 Donkey Drift Web UI 的名字改成「Donkey Drifter」。
  - `web_ui/frontend/index.html`：标签页标题 `DonkeyDrift Web UI` → `Donkey Drifter`；`components/Layout.tsx` 顶栏 logo 链接 `alt` 与可见文本 `DonkeyDrift` → `Donkey Drifter`（href `https://www.donkeydrift.com` 不动）；`i18n/messages/common.ts` `common.githubLink.label` 中英两条 → `Donkey Drifter GitHub 仓库` / `Donkey Drifter on GitHub`（i18n key 不动）。
  - `web_ui/backend/main.py`：`FastAPI(title)` → `Donkey Drifter Web API`（`/docs` Swagger 页标题）；根路径 JSON 提示 → `Donkey Drifter Web UI is running...`（前端未构建时浏览器可见）。
  - 不动：GitHub URL（github.com/DonkeyDrift/...）、donkeydrift.com 域名、i18n key、CSS 类名、data-testid、仓库/包名、已是 DonkeyDrifter 的位置（`common.findCar.ddLabel`、harness_updater 等）；`web_ui/design-proposals/*.html` 与 `joystick-scaling-demo.html` 属不进 dist、后端不托管的内部设计稿/演示页，不在本次范围。
  - 测试同步：`GitHubLink.test.tsx` 两处链接名断言；`web_ui/backend/tests/test_branding.py` 两用例（原名即 `*_uses_donkeydrifter_brand`，断言与命名意图对齐）。
  - 验证：vitest 52 文件 **357 用例全绿**、`tsc --noEmit` 零错误、`npm run build` 通过（dist `<title>` 已核实为 Donkey Drifter）、`pytest tests/test_branding.py` 2 过。
  - 注：合入后部署本机 8000；Firmware 无改动、无需 OTA（同批 Firmware 侧为 Tony-font-restore v1.10.8 字体恢复）。

## 2026-10-02 (261)

- feat(ui): DD 全站经典 Apple 风格彻底打磨——顶栏磨砂/按压回弹/对比度/触控目标/焦点环 + Menu/Modal 原语落地
  - 背景：v1.10.5 恢复第一轮 Apple 外观后，用户完整审查 DD/DC/Find Car 三页面，点名要求按**经典 Apple 风格（传统磨砂感，明确非 2025 Liquid Glass）**做彻底打磨。本轮为用户批准的完整打磨（P0–P2 共 40+ 处），聚焦执行层细节：材质、对比度、触控目标、可访问性、动效手感。
  - 顶栏传统磨砂（`components/Layout.tsx`）：实底 `bg-zinc-950` → `bg-zinc-950/80 backdrop-blur-xl backdrop-saturate-150 border-b border-zinc-800`（主题 `--canvas-a80` 映射早已预留，浅色自动适配）；移动端汉堡面板同款磨砂；顶栏 `px-3→px-4` 与正文左缘对齐；补 `pt-[env(safe-area-inset-top)]`；`--header-h` 改由 ResizeObserver 实测写入 `:root`（jsdom 有 guard）。
  - 新原语 `components/Menu.tsx`：click 触发（告别 hover 开菜单）、150ms `var(--ease-apple)` opacity+scale(.96→1) 入场、transform-origin 随弹出方向、Esc/外部 pointerdown 关闭、motion-reduce 退化纯淡入；`ModelSelector`/`InputSourceSelector`/Layout「⋯」三处菜单全部接管，浮动投影统一 `shadow-float`。
  - 新原语 `components/Modal.tsx`：遮罩 `bg-black/40 backdrop-blur-sm` 传统磨砂、Esc 关闭（stopPropagation 防多层串扰）、Tab 焦点圈定、打开初始焦点入内、关闭还原焦点、`role="dialog" aria-modal`；接管 `FindCarModal` 与 `ConsoleControls` 的 OTA 弹窗/DEV 确认框（上传途中仍 veto 关闭，语义不丢）。
  - 按压反馈修复（`index.css`）：弃 `transform:scale()` 改用独立 CSS `scale` 属性，基础规则常驻 `transition: scale 100ms var(--ease-apple), background-color/color/border-color/box-shadow 150ms ease-out`——按下与松手回弹都走 Apple 曲线（此前 transition 只写 `:active` 里，松手瞬间跳回，且 shorthand 顶掉 hover 颜色缓动的问题一并解决）；reduced-motion 降级保留。
  - 对比度（`theme-light.css`）：新增 `--ok-text:#248a3d`、`--warn-text:#c03400`（Apple accessibility variant，原填充色直当文字仅 ≈2.2:1），文字语义映射全部指向 text 变体、填充/wash 保持原值；`--ink3` alpha .48→.60、深色 `--ink3` →.55；`--ink4` 限定 placeholder/disabled 专用（`text-zinc-500` 正文映射改指 ink3，zinc/slate 同档不变量保持）。
  - 触控目标：新增 `.hit-44` 工具类（`::after inset:-8px` 扩热区至 ≥44px、视觉尺寸不变），顶栏 ThemeSwitcher/LanguageSwitcher/静音钮/CarConnectorButton/⋯/汉堡钮全部应用；Drive 工具栏分段与录制按钮 `max-lg:min-h-[40px]`；抽屉把手 `hit-44` + focus-visible 环。
  - Drive 页（`pages/DrivePage.tsx`）：parkLocked/simOffline/driverConflict/modelLoading/modelNotice 五枚状态徽标去按钮化（删 px-3 py-1.5 rounded-lg border 底，改「语义色文字+lucide 小图标」，与真按钮一眼分清）；录制时长/遥测读数全量 `tnum`（tabular-nums，`.tnum` 挪出 @layer 防 tree-shake）；`DriveTargetCard` simOffline 徽章对齐同款。
  - 原生对话框清零：`ParameterPanel` 导入成功/失败 `alert()` → 行内 notice（对齐 DriveTargetCard Notice 模式）；`EnterButtons` ZCode `window.prompt` → 自足行内表单（label 复用 `common.enterButtons.zcodePrompt`、受控 input + Enter/Escape、占位标签生命周期与原 prompt 路径完全对齐，并修掉重复打开遗留占位标签、卸载未清理两个边界）。
  - 细节打磨：新增 `--shadow-float` token（深 `0 8px 28px rgba(0,0,0,.55)` / 浅 `0 8px 24px rgba(0,0,0,.12)`）只给浮动层；`--w-black:600` 收口字重体系（FabActions `font-black`→`font-semibold`）；CarConnectorButton 激活态 `#5cc8ff` 硬编码→cyan 语义类（顶栏两种蓝合一）；safe-area 全链路（FAB `bottom-[max(18px,env(safe-area-inset-bottom))]`、帮助弹窗锚点同步）；全站 `:focus-visible` 焦点环；animate-pulse/跑马灯全部补 `motion-reduce:animate-none`；10/11px 微字 32 处提 `text-xs`；8px 半透明滚动条；主题切换 320ms 交叉淡化（`body.theme-switching` 临时 class，reduced-motion 跳过）；`Button` 新增可选 `loading` 属性；DEV 开关 `role="switch"`→普通 button+`aria-pressed`（主题选择器同步改）；`SimulatorConfig` UISwitch 补 `role="switch"`+`aria-checked`；`TubLibrary` 下载中 `animate-bounce`→Loader2 spin、内嵌列表圆角 18→10px；`-webkit-tap-highlight-color`/`touch-action:manipulation`；`SidePanel`/`EntryErrorBanner` 的 `lg:top-16` 魔法数→`var(--header-h)`；themes 死映射清理。
  - 测试同步：`ConsoleControls.test.tsx`（switch→button+aria-pressed 9 处）、`ModelSelector.test.tsx`/`InputSourceSelector.test.tsx`（mouseEnter→click，悬浮语义用例改写为 Esc/外部关闭）、`CarConnectorButton.test.tsx`（cyan 类断言）、`EnterButtons.test.tsx`（ZCode 块 10 用例改写为行内表单驱动）；**vitest 52 文件 357 用例全绿**，`tsc --noEmit` 零错误，`npm run build` 通过。
  - 注：纯前端改动，合入后部署本机 8000；Find Donkey Car 页面同款打磨在工作区 `cloudflare/find-car`（非本仓库）。

## 2026-10-01 (260)

- feat(ui): DD 全站视觉恢复 2026-09-11 第一轮 Apple 改版外观——按用户要求撤下后续两轮自行「深化」（e52eeec5 视觉审查 16 项、b979cc10 Apple 象限深化），覆盖全部页面
  - 背景：第一轮 Apple 改版（0784d454，09-11）后，AI 又连续做了多轮深化（灰阶分层 ink2/3/4 提亮、语义色双轨、3px focus 环、44pt 命中区、elevation 恢复、发丝线 6 档收敛为 2 档、ApiStatusBar 加载骨架/错误条等）；用户明确表示更喜欢第一轮修改之后的样子，要求全页面恢复。
  - 主题调色板（`web_ui/frontend/src/themes/theme-mus4.css` / `theme-light.css`）：`html.theme-*` 基块变量值逐项恢复为 0784d454 `ui-apple` 覆写块的值——深色 ink2/3/4 透明度回到 0.62/0.45/0.32（浅色 0.62/0.48/0.36）、发丝线恢复多档派生体系（hairline-a85 0.16 等）、`--shadow-lg/xl/2xl` 恢复 `none`（卡片回归 hairline-only 平直质感）、浅色 `--warn-text` 恢复 `#ff9500`；删除深化新增变量 `--separator`/`--ok-text`/`--bad-text`；删除 e52eeec5 新增的 `.bg-zinc-900\/40` 与 `.divide-zinc-800` 映射规则（这两个工具类在第一轮本就回落 Tailwind 默认色）。保留 b34ef4b4 的 Apple 唯一风格结构（不恢复座舱/切换器）与 8b6d00e3 用户点名的 mode-active 统一描边。
  - 深化层整体删除：`themes/apple-deep.css`（479 行规则体层）、`themes/appleTokens.test.ts`、`components/ApiStatusBar.tsx` 及其测试、`lib/apiHealth.ts`；`main.tsx` 移除 apple-deep.css 导入；`services/api.ts` 移除 `registerApiClient` 旁路观测接线（e52eeec5 的 discoverConnectorConsoles 9s 超时属功能修复，保留）。
  - `components/Layout.tsx`：移除 ApiStatusBar 接线与 b979cc10 的吸顶页头滚动 hairline（scrollY 监听/`is-scrolled`/`dd-header`），页头恢复第一轮写法；8b6d00e3 用户点名的顶栏原始排列（space-x-6、GitHub+版本号右簇）保留不动。
  - 组件视觉逐项回退（保留全部功能改动）：`TelemetryChart` 曲线/图例配色恢复第一轮固定色板（删 textVar 双轨与 lightColor 拆分）；`VideoStream`/`DrivePage`/`TubLibrary`/`PilotArenaPage` 摘除 dd-overlay/dd-media 钩子类；`ProgrammableButtons`/`ModelsList` 摘除 dd-hit-v 44pt 命中区类；`EnterButtons` 摘除 dd-nav-link；`SidePanel` 恢复移动端可见并摘除 dd-hit-h；`FabActions` 恢复 backdrop-blur（单击直达行为为用户 9-15 点名要求，保留）；`CarConnectorButton` 图标恢复 Settings 齿轮；`HarnessPanel` 六处文字色恢复 text-zinc-400（7c420596 CC-Switch 化结构保留）；`SimCollectCard`/`DriftCard` 网格布局恢复 e52eeec5 前写法；`ThemeSwitcher`/`LanguageSwitcher` 恢复第一轮硬编码中文标签。
  - 清理：`i18n/messages/common.ts` 删除恢复后不再被引用的 6 个键（dataState×2、themeSwitcher×2、languageSwitcher×2，zh/en 同步）；`services/apiFormData.test.ts` 删除对已删 apiHealth 模块的 vi.mock；`Input.tsx` 注释改实。
  - 用户点名的后续调整全部保留：8b6d00e3 顶栏排列/选中态统一/输入框边框、c2ec0561 悬停副标题、57a0d8b7 全文可选中、2864bb2c TE select-none，以及全部功能性 feature/fix。
  - 测试：vitest 52 文件 350 用例全绿；`tsc -b --noEmit` 零错误；`npm run build` 通过；Playwright 双主题截图核验 Drive/TM/Trainer/CC 页面，计算样式探针命中第一轮值（深色卡片 #1c1c1e 平直无投影、ink3 rgba(235,235,245,0.45)；浅色卡片 #fff、ink3 rgba(60,60,67,0.48)）。
  - 注：纯前端改动，合入后部署本机 8000；Firmware 无改动、无需 OTA。
## 2026-09-28 (259)

- feat(tublibrary): 录制视频库新增「刷新」按钮 + 30s 自动刷新——修复常驻挂载下新老录制数据混合
  - 现象（用户报障）：录制视频库里的录制内容残留旧缓存、不及时清理，新老数据混在一起；录了新场次后库里不出现或与旧数据混杂。
  - 根因：TM 并入统一流程大页面后四个 section 常驻挂载（#178），`TubLibrary` 的录制列表与选中录制的帧只在 `tubPath` 变化/整条删除/AI 清理后拉取——Drive 页录了新场次后 `tubPath` 不变，库里永远停留在旧快照；底部原有「刷新 Tub 记录」按钮走 `requestTubRefresh` 只重载全局 tub（编辑器视图），并不触发录制库的 session 列表与选中帧重拉，两个面板因此各拿一份新旧不一致的数据。次要路径：后端 `/tub/image` 带 `Cache-Control: max-age=86400`，同一 tub 路径重建后同名帧文件会命中浏览器 HTTP 旧图。
  - 修复（`web_ui/frontend/src/components/TubLibrary.tsx`）：
    1. **手动「刷新」按钮**（卡片头部，AI 清理按钮左侧）：停止回放 → 清空内存帧图片缓存 → 图片 URL 纪元 +1（追加 `&r=<epoch>` 绕过浏览器 HTTP 缓存）→ 重拉录制列表与当前选中录制的帧 → 重载全局 tub（`setTub` 后恢复 `activeSession`，编辑器联动不丢），与整条删除后的同步逻辑一致。
    2. **自动刷新**：TM section 激活期间每 30s 静默轮询录制列表；激活（滚回视口/切回标签页）时数据已过期（>30s 未刷新）立即补一次；选中录制 `record_count` 有新增且未在播放时一并静默重拉其帧并保持当前帧位置；播放中与浏览器后台标签页（`document.hidden`）暂停轮询。轮询只拉列表不换图片纪元，避免周期性全量重载。
  - 测试：`TubLibrary.test.tsx` 新增 5 项——点刷新后列表/选中帧/全局 tub 全部重拉且 activeSession 恢复、选中录制被删后刷新自动选中新的最新一条、激活期 30s 轮询拾取新录制（合计帧数更新且不重拉未变化的帧）、非激活不轮询、播放中暂停轮询且播放结束后的轮询静默重拉已增长的录制。`TubLibrary` 等前端 54 个测试文件 377 用例全绿，`tsc -b --noEmit` 与 `npm run build` 通过。
  - 注：纯前端改动；后端 `/tub/image` 对多余查询参数不感知，`&r=` 无需后端配合。

## 2026-09-26 (258)

- fix(telemetry): 修复 Drive 页 RC 油门/转向曲线无数据——complete 模板 `ctr_inputs` 漏接 `rc/*` 四键
  - 现象（真机排障）：串口遥测链路（probe 实测 ~127 行/秒 T..S../$IMU）与 Web 后端广播均正常，但 Drive 页默认开启的 RC 油门/转向曲线整组空白，无法通过曲线确认底盘数据被读取；后端 WS 抓包显示 telemetry 消息只有 `steering/throttle` 两个命令值字段，`rc_*`/`gz` 等全部缺失。
  - 根因：`donkeycar/templates/complete.py` 的 `ctr_inputs` 只有 14 个输入（到 `pilot/throttle` 为止），而 `DriveApiBridge.run_threaded` 签名在 `pilot_*` 之后还有 `rc_steering/rc_throttle/rc_mode/rc_park`——Vehicle 按位置解包，这四个参数恒为 None；`_maybe_send_telemetry` 对 None 字段整段跳过，`ArdRc` 写进 Memory 的 `rc/*` 永远上不了浏览器。接线随桥接签名扩展发生了漂移。
  - 修复：`ctr_inputs` 追加 `'rc/steering', 'rc/throttle', 'rc/mode', 'rc/park'`（位置与签名严格对齐）；新增回归测试 `test_complete_template_wires_rc_telemetry_into_bridge`（AST/正则断言 `pilot/throttle` 之后必须依次是这四键，且模板注册了 `ArdRc` 生产者），防止未来签名再扩展时再次漂移。
  - 附带确认：`HAVE_IMU=False` 时 gz/acc 五条曲线同样无数据（ArdImu 未挂载），属已知取舍——ARDUINO_CONTROLLER 车上启用 `HAVE_IMU=True` 会给新 tub 增加 6 列 IMU，与既有 tub 的 datastore_v2 schema 断言冲突，需先归档旧 tub，见 myconfig 注释。
  - 真机验证：重启 `manage.py drive` 后 WS 客户端 8 秒收到 472 条 telemetry，消息体含 `rc_steering=-0.01`（固件 T 帧实时抖动）、`rc_mode=0`、`rc_park=1`；Drive 页曲线恢复绘制，Park 锁定徽标正常。

## 2026-09-25 (257)

- fix(tubeditor): 修复 TM 页面上下两根播放进度条不同步——下方滑块不再因「持有焦点」而永久停摆
  - 现象（用户报障 + 8000 在线实例 Playwright 真机实测复现）：鼠标点一下 Tub 编辑器图表下方的滑块（焦点落到这个 range 上），再用空格起播——上方录制视频库的播放进度条一路前进（实测 5220→5340），下方滑块死死停在 5185；此后除非点到别处，下方进度条永久停摆，与上方彻底脱节。
  - 根因：`web_ui/frontend/src/components/TubEditor.tsx` 的 store 订阅里用 `document.activeElement !== slider` 决定要不要把全局播放位置写回下方滑块的 DOM 值。range 输入的焦点在点击后会一直保留，「让位给正在拖动的用户」因此被放大成「永久不再跟随」——回放、上方进度条、首/末帧按钮、键盘方向键写来的新位置全被这一条判断吞掉。
  - 修复（保持「零 re-render、直写 DOM」的既定 60fps 架构，不改组件树）：
    1. **焦点判断改为拖动判断**：新增 `sliderDraggingRef`，只在 `onPointerDown` 到 `pointerup`/`pointercancel`/`blur` 之间让位；抬起时立刻把 rAF 挂起的拖动值落库并重新校准，拖动结束即恢复跟随。
    2. **新增 `writeSliderValue()`**：写值前一律夹到当前量程（`records.length - 1`），避免越界值被浏览器静默截断、显示值与全局播放位置不一致。
    3. **新增量程重校 effect**（依赖 `records.length`）：切换录制、重载 tub、删除/恢复帧导致量程变化后重写 `max` 与 `value`，杜绝「上方早在第 1 帧、下方还停在末尾」。
  - 测试：`web_ui/frontend/src/components/TubEditor.playhead.test.tsx` 新增 3 项——滑块持有焦点时仍跟随全局播放位置、拖动期间不被外部播放位置拽走且抬起后立即重新对齐、记录集切换后重校量程与位置不残留越界旧值。`TubEditor`/`TubLibrary`/`App` 等 6 个相关测试文件 38 用例全绿，`tsc -b --noEmit` 与 `npm run build` 通过。
  - 验证：修复前在 8000 实测复现不同步（上方 5220→5340 / 下方冻在 5185）；修复后用本次分支构建起 8027 临时实例（用后已关）实测——点过下方滑块后空格起播，上下八次采样逐次相等；拖上方、首/末帧按钮、切录制后量程重校（10371 帧 → 20 帧）、播放中拖下方，五种操作全部同步。
  - 注：纯前端改动，合入后部署本机 8000；Firmware 无改动、无需 OTA。

## 2026-09-25 (256)

- feat(launcher): 终端标签页关闭立即杀掉 PTY 会话——pagehide sendBeacon + WS close 帧双通道，异常断线保留 15 分钟宽限期
  - 背景：DC（Drifter Console）终端标签页（或整个浏览器标签页）一关，上位机 launcher 里对应的 bash PTY 会话及其正在运行的进程要立即被杀掉；此前连接断开一律只 detach 进 15 分钟宽限期（issue #173 为网络闪断/手机锁屏设计），关掉标签页后进程仍空跑到宽限期耗尽才被清扫。
  - `donkeycar/launcher/terminal.py`：新增 `kill_session(sid)`（查 `_sessions` 命中即 `close()`，幂等，未命中/空 sid 返回 False）；`handle_terminal_ws` 收到 OP_CLOSE 回 close 帧后立即 `session.close()` 销毁会话、杀掉 bash（finally 的 detach 保留，对已销毁会话无害）；异常断线（协议错误/TCP keepalive 判死）路径不动，仍走宽限期可接回。模块与 TerminalSession 类 docstring 同步更新。
  - `donkeycar/launcher/server.py`：新增 `/terminal/kill?session=<sid>` 端点（POST 供终端页 sendBeacon、GET 供 curl 手工验证；命中 200 JSON、未命中/重复 404 JSON，幂等）。
  - `donkeycar/launcher/terminal_static/terminal.html`：新增 `pagehide` 监听——`event.persisted`（进 bfcache 未销毁）时跳过防浏览器前进/后退误杀；置 `intentionallyClosed` 标志抑制断线自动重连与重连 overlay；`navigator.sendBeacon('/terminal/kill?session='+encodeURIComponent(lastSid))` 通知服务端立即销毁（lastSid 为空不发）。iframe 被移除/整页关闭/刷新均触发 pagehide；WS close 帧路径是浏览器未发 beacon 时的兜底。
  - 测试：`donkeycar/tests/test_launcher_terminal.py` 新增 3 项（kill_session 销毁与幂等、close 帧→会话立即销毁且带旧 sid 重连接不回、kill 端点 GET/POST 命中 200/未命中 404）；`tests/test_launcher_terminal.py` 新增 pagehide/sendBeacon 静态断言并同步 onclose 重连抑制断言。终端两文件 32 项 + launcher 其余 263 项 pytest 全绿。
  - 注：launcher 后端改动，合入后需部署 deploy-8000 并重启 donkeydrifter-launcher 服务生效；Firmware 无改动、无需 OTA。

## 2026-09-25 (255)

- feat(ui): 顶栏恢复 Apple 改版前原始排列 + Drive 页选中态统一 Apple 蓝 + 输入框对比度修复
  - 背景：用户反馈 DD 页面顶部标签（Drive / Tub Manager / Trainer / Pilot Arena）排列太紧凑，要求改回原始样式。查明 Apple 改版首个提交（0784d454）把桌面导航从 `space-x-6` 收紧为 `space-x-4`，并把 GitHub 图标+版本号从右侧控制簇移到标题左侧。
  - `web_ui/frontend/src/components/Layout.tsx`：桌面 nav 恢复 `space-x-6`（24px 间距）；GitHubLink+VersionBadge 移回右侧控制簇（CarConnectorButton 之前，与 90413278 排列一致，簇 `gap-3`→`gap-4`）；标题旁的 GitHub+版本号容器改为 `lg:hidden`（手机端保持可见，桌面端不再挤占导航区）。Apple 色彩体系（dd-header/is-scrolled/dd-nav-link）、「⋯」溢出菜单与手机端三行结构零改动。
  - `web_ui/frontend/src/components/drive/DriveModeSelector.tsx`：手动/半自动/全自动三段选中态删掉逐模式三色（emerald/amber/cyan），统一为 accent 浅底+accent 文字（`bg-cyan-600/20 text-cyan-400`）；`src/themes/theme-light.css` 与 `src/themes/theme-mus4.css` 三条 `button.mode-active[data-mode=…]` 绿/琥珀/蓝描边合并为一条统一 `--accent-a55` 描边。评审采到的「自动漂移灰蓝/停止灰红」实为全站统一禁用降饱和语言（apple-deep.css §6，属 Apple 体系规范），启用态本就是 `--accent-fill`/`--bad-fill`，未动。
  - `web_ui/frontend/src/components/ui/Input.tsx`：输入框边框 `border-zinc-700`→`border-zinc-600`（映射发丝线强档 `--line-mid`，浅 rgba(60,60,67,.29)/深 rgba(255,255,255,.16)），解决 Drive 页表单输入框融进卡片底色、边框几乎看不见的问题；共享 Input 全站使用者同步生效，非法字段标红逻辑不受影响。
  - 小字审查：DrivePage 及 DriftCard/SimCollectCard 可见文案逐条过，剩余均为状态值/警告/可操作信息，无「没有任何作用」的废话，未删文案。
  - 测试：`DriveModeSelector/DriftCard/ModelSelector/SimCollectCard/appleTokens/App/VersionBadge/GitHubLink` 8 文件 59 用例全绿（`DriveModeSelector.test.tsx` 断言同步统一 accent 类）；`tsc -b --noEmit` 通过；`npm run build` 成功；Playwright 截图核验桌面顶栏间距与输入框边框。
  - 注：纯前端改动，合入后部署本机；Firmware 侧配套状态卡底色统一见 Firmware v1.10.4。

## 2026-09-25 (254)

- feat(drive): Drive 页新增「驾驶目标」卡片——真车/模拟器目标可见可切，保存后一键重启驾驶生效
  - 背景：落地页（FlowPage Drive section）首屏无条件并排渲染 DriftCard（真车专属）与 SimCollectCard（模拟器专属），页面没有任何真车/模拟器切换入口；旧路径（左缘 Connectors 抽屉 SimulatorConfig，`<lg` 断点隐藏、移动端不可达）保存 `DONKEY_GYM` 后必须重启 `manage.py drive` 才生效，但 UI 无任何提示，重启入口又藏在「≡ Donkey」内嵌 launcher 页里，完整切换链对用户不可见。
  - `web_ui/frontend/src/components/drive/DriveTargetCard.tsx`（新增）：状态行（当前目标 真车/模拟器/未知 + 车端在线状态点 + 模拟器离线重连中徽标）；「真车 | 模拟器」分段切换——调 `saveSimulatorConfig` 翻转 `DONKEY_GYM`（保留原 `SIM_HOST`，为空且目标是模拟器时先自动发现最佳 IP，发现失败提示先启动 DonkeySim，不保存；未加载配置目录时提示先去 Loaders 抽屉）；保存成功后显示琥珀「已保存，需重启驾驶生效」提示条与「重启驾驶生效」主按钮——调 `restartDriving()` 经后端转发 launcher 重启 `manage.py drive`（重读 myconfig），成功提示等待车端上线，失败给出 `/donkey` 菜单手动启动的降级指引。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：顶部挂载 DriveTargetCard；按遥测字段存在性派生驾驶目标（见过 `sim_connected` → 模拟器、见过 `rc_mode` → 真车，ref 守门一次性落 state 避免 100Hz 遥测引发重渲染；手动选择优先、静态配置 `DONKEY_GYM` 兜底、未加载为 unknown）；两张模式卡按目标条件渲染（真车只显示漂移卡、模拟器只显示采集卡、未知保持两张都显示）。
  - `web_ui/backend/routers/launch.py`：新增 `POST /api/launch/drive` 转发端点（仿既有 launch 转发先例复用 `_forward_launch`，透传 launcher JSON 与状态码，沿用 125s 长超时）。
  - `web_ui/frontend/src/services/api.ts`：新增 `restartDriving()` 包装与 `RestartDrivingResult` 类型。
  - i18n：`i18n/messages/drive.ts` 新增 17 个 `drive.target*` 键，zh/en 同步。
  - 测试：`DriveTargetCard.test.tsx` 新增 8 项（状态行渲染、保存参数正确且保留 SIM_HOST、重启按钮流转、配置目录未加载/模拟器未发现/重启失败降级路径）；`web_ui/backend/tests/test_launch.py` 新增 2 项 + 路由注册断言。前端 vitest 全量 360 用例全绿、`npm run build` 通过；后端 pytest 全量 577 项全绿。
  - 注：前端 + 后端改动，合入后部署本机 8000；Firmware 无改动、无需 OTA。
## 2026-09-25 (253)

- feat(car-connector): 设置页改版——AI 配置 CC-Switch 化（已配置徽标 + 填 Key 自动带出 Base URL/模型）、Harness 并发更新与按需更新按钮、ESP32 内嵌页整页滚动
  - AI 配置（整体参考 CC-Switch 的 UI 与做法）：
    - 供应商列表折叠态直接显示配置状态徽标（已配置＝祖母绿对勾 / 未配置＝灰），不展开即可看出哪个 AI 已配好；后端 `routers/ai_config.py` 的 `_provider_view()` 新增 `configured` 字段（任一账号有 api_key 或 OAuth token 即 true），前端优先取之、缺省从 accounts 推导。
    - 添加账号改为预设式：预设供应商默认只需粘贴 API Key（备注名可选），Base URL 与模型名称由预设自动带出展示（带「自动」徽章，不再是空输入框）；「高级设置」展开区内才可覆盖 base_url/models，未覆盖时不发送这两个字段（后端消费时回退预设默认值）；自定义供应商无预设仍手填。
    - 「当前使用中」切换改为开关式 toggle（role=switch），未配置的供应商禁用并提示先填 API Key；测试连接、Codex OAuth 设备码登录、多账号管理与自定义供应商增删保留不变。
  - Harness 下载 + 一键更新：
    - 后端 `routers/harness_updater.py`：`_catalog_status()` 合并最近一次更新检查的持久化结果（新增 `_persisted_update_index()`），每个组件附带 `latest_version` 与 `update_available`；无记录或状态文件损坏时降级为 null/false。
    - 前端 `HarnessPanel.tsx`：busy 从单字符串改为 Set——下载/安装/一键更新多个任务可并发进行，各自显示进行中，结果提示按任务 key 记录互不清空（此前点第二个更新会顶掉第一个的进度态，用户感知为「被停掉」）。
    - 组件行「更新」按钮改为按需显示：仅当 `update_available` 时才出现；版本行无更新保持绿色「已安装 x.y.z」，有更新改琥珀色「有新更新 已装 → 可更新」；从未检查过时按无更新处理（顶部「立即检查」按钮不受影响）。
  - ESP32 车辆设置（`CarSettingsPanel.tsx`）：板块移到页面最后（新顺序 AutoSync → Harness → AI 配置 → 车辆设置，AI 配置与 Harness 下载/一键更新相邻）；iframe 固定 80vh 改为跟随车端页面内容高度——监听 `dd-embed-height` postMessage（校验 origin 归属所选车辆 IP、height 限 200~10000），未收到消息前保持 min-h-[560px] 兜底；设置页一页滑到底，不再出现 iframe 内单独滚动条。高度上报需 Firmware v1.10.3 配套，旧固件不回发消息时自动落兜底高度、向后兼容。
  - 文件：`web_ui/backend/routers/ai_config.py`、`web_ui/backend/routers/harness_updater.py`、`web_ui/frontend/src/components/{AiSettingsPanel,HarnessPanel,CarSettingsPanel}.tsx`、`web_ui/frontend/src/pages/CarConnectorPage.tsx`、`web_ui/frontend/src/services/api.ts`（`AiConfigProvider.configured` / `HarnessComponent.latest_version`+`update_available` 类型字段）、`web_ui/frontend/src/i18n/messages/{aiconfig,harness}.ts`（zh/en 同步）。
  - 测试：后端 `test_ai_config.py` 13 项（新增 configured 标志与 OAuth 即配置断言）、`test_harness_updater.py` 22 项（新增目录合并持久化更新信息 3 项，含损坏状态容错）；前端 `AiSettingsPanel.test.tsx` 7 项（徽标/Key-only 保存/高级覆盖）、`HarnessPanel.test.tsx` 10 项（并发 busy 互不干扰、按需更新按钮、琥珀色新更新文案）、`CarSettingsPanel.test.tsx` 9 项（高度跟随、非法 origin/越界 height 忽略）；全量 vitest 53 文件 358 项、后端 pytest 579 项全绿，`tsc` + `vite build` 通过。

## 2026-09-25 (252)

- fix(tests,parts,launcher,utils): 根治三条同根因（nohup/后台启动继承 SIGINT=SIG_IGN）环境敏感故障——`test_drivesim` 与真实 8000 服务解耦 + `SquareBoxCamera` 帧 uint8 化（修 square 模板视频流真 Bug）；Web 终端 Ctrl-C 失效（产品 Bug，TerminalSession 子进程复位信号处置）；`run_shell_command` 超时杀进程升级 SIGKILL 兜底（否则后台启动下测试无限挂死）
  - `test_scripts.py::test_drivesim` 抖动根因有两层：①环境耦合——square 模板的 DriveApiBridge 默认连 `ws://127.0.0.1:8000`，测试结果取决于当时本机 8000 有没有真实 DD 实例（连上还会向真实实例推遥测）；②真 Bug——连上后 WebRTC 视频轨道把 `SquareBoxCamera` 的 float64 帧送进 `av.VideoFrame.from_ndarray`，后者断言 uint8 抛 `ValueError`，`is_error` 扫到 'Error' 即判失败。修复：测试用 `monkeypatch.setenv("DRIVE_API_SERVER_URL", "ws://127.0.0.1:9/...")` 指向必然无人监听的端口（hermetic，subprocess 继承环境变量）；`donkeycar/parts/simulation.py` 的 `SquareBoxCamera.run` 帧改 `np.zeros(..., dtype=np.uint8)`（与真实相机一致，视频编码与所有图像消费方都要求 uint8）。
  - `test_launcher_terminal.py::test_session_ctrl_c_interrupts_foreground_process` "全量套件才失败"根因（经 /proc 现场取证 + 逐用例 SIGINT 间谍插件定位）：pytest 进程以 `nohup … &`/非交互 shell 后台任务方式启动时，按 POSIX 规则 SIGINT/SIGQUIT 被设为 SIG_IGN，该忽略位跨 fork+exec 一路继承到 TerminalSession 的 bash 及其前台子进程（bash 启动时记住忽略态并传播给子进程，`exec sleep` 保留之），PTY 里补发再多 `\x03` 也无法打断 sleep——前台/交互式跑同一全量套件则一切正常。这是**产品级真 Bug**：`donkey web` 若被 nohup/systemd/非交互后台拉起（Web 服务常见姿势），所有 Web 终端会话的 Ctrl-C 全部失效。修复（`donkeycar/launcher/terminal.py` `_become_tty_leader`）：子进程 exec 前显式把 SIGINT/SIGQUIT/SIGHUP 复位为 SIG_DFL（终端会话是交互入口，不继承宿主的忽略处置）。测试侧加固：前台子进程自报启动（`sh -c 'echo started-42; exec sleep 30'`）消除固定 `sleep(0.5)` 的 tcsetpgrp 时序误报 + echo 先入队 + 每秒补发 `\x03` 最多 12 次覆盖 fork→tcsetpgrp 微秒竞态 + 失败时打印 `/proc` 信号掩码现场取证（本次定位即靠它）。
  - 同根因第三处（`donkeycar/utils.py::kill`）：`run_shell_command` 超时后只发一次 SIGINT；宿主进程带 SIGINT=SIG_IGN 时子进程（如 `manage.py drive`）无视信号不死，调用方随后的管道 `readlines()` 无限阻塞——nohup 后台跑全量时 `test_scripts.py::test_drivesim` 即此挂死（测试进程卡在 35%）。修复：SIGINT 后 3 秒未退升级 SIGKILL 兜底。
  - 新增回归测试 `donkeycar/tests/test_simulation.py`：断言 SquareBoxCamera 帧为 uint8（守护 av 编码契约）。
  - 测试：`test_launcher_terminal.py` 单文件 5 连过（3 前台 + 2 `nohup … &` 后台——修复前后台方式必挂 1 例，修复后全绿）；`test_scripts.py` 单文件 `nohup … &` 后台 4 项全过 39.6s（修复前同方式无限挂死）；`test_launcher_terminal.py + test_simulation.py + test_scripts.py` 三文件 28 项全过（56s）；全量套件（`nohup … &` 后台启动，最难模式）：1005 过 0 失败 16 跳过（558.7s）——修复前同方式 Ctrl-C 用例必挂、test_drivesim 无限挂死。
  - 注：`simulation.py` 为运行时代码改动，但仅 square 演示模板消费该相机（真实车用真实相机，本就 uint8）；`terminal.py`/`utils.py` 属防御性健壮性修复，不改变常规前台运行行为与 UI 可见效果；无需本机部署；Firmware 无改动、无需 OTA。

## 2026-09-25 (251)

- fix(tubeditor): TE 缩放/框选交互面补 `select-none`，手感对齐旧版（Harry）
  - 根因：今天全局 `user-select: text` 改动（页面文本可复制）后，TE 图表容器（拖拽框选/Ctrl+滚轮缩放/点击定位）、底部滑条容器、缩放倍率指示簇不在按钮类豁免名单内，拖拽会拖出文本选区，缩放手感与旧版（全局 `user-select:none`）不一致。注：两分支 TE 缩放算法代码逐字节相同（最后改动同出共同祖先 dacd98ad），行为差异全部来自这条 CSS 全局开关。
  - `web_ui/frontend/src/components/TubEditor.tsx`：图表容器（`tub-editor-chart`）、滑条容器（`sliderContainerRef`）、缩放倍率指示簇三处补 `select-none`；选区手柄此前已有。帧计数胶囊等纯展示文本保持可选中（维持 #249 可复制能力）。
  - 测试：`TubEditor.test.tsx` 新增 3 项（图表容器/滑条容器/缩放指示簇带 select-none）；该文件 10 项全绿，`tsc -b --noEmit` 通过，`npm run build` 通过。
  - 注：纯前端样式改动；合入后 Tony 部署源（deploy-8000）快进+重建 dist 备用，本机 8000 按用户当前指令保持 Harry-Stable-1 旧版运行；Firmware 无改动、无需 OTA。

## 2026-09-25 (250)

- feat(tui): Drive 一键接管——启动前全量杀掉其它车进程 + Drive 页面地址改用局域网 IP
  - 背景：用户在 DC（Drifter Console）远程终端里跑 `donkey` → 6（Drive）期望"杀掉其它 donkey 进程让自己正常运行、并自动打开 `http://<局域网IP>:8000/#/drive`"，但旧行为只按 PID 文件清理上一次车进程（其它链路启动的 drive 存活时会被单实例守护拒绝），且复用实例打开的 URL 是 `localhost`（远程浏览器打不开）。
  - `donkeycar/webui_instance.py`：新增 `find_car_processes()`（扫 `/proc` 按 cmdline 找所有 `manage.py drive`，支持 `exclude_pids` 与 `proc_dir` 注入）与 `takeover_car_processes()`（对全部在跑车进程先 SIGTERM、等 1s 后兜底 SIGKILL，供新 drive 接管；web 前后端与 launcher 不在清理之列）。
  - `donkeycar/management/tui.py`：DriveCommand 执行前在 `kill_previous_car_processes()` 之后追加 `takeover_car_processes()`；新增 `_lan_host()`（UDP connect 探测局域网 IP，失败回落 localhost）；复用实例的 Drive URL 与车进程 `DRIVE_WEB_CONSOLE_URL` 默认值均改用局域网 IP，新起实例时 TUI 也打印局域网 Drive 地址（新实例本机浏览器仍由 `donkey web --open` 打开）。
  - 测试：`tests/test_webui_instance.py` 新增 4 项（扫描过滤/exclude、proc 目录缺失容错、TERM→KILL 顺序、无目标不发信号）；`donkeycar/tests/test_tui_drive.py` 新增 2 项（局域网 IP 地址与车进程环境变量、接管调用发生），autouse 隔离夹具同步补 `takeover_car_processes` 与 `_lan_host` 桩；`test_webui_instance.py`+`test_tui_drive.py`+`test_launcher_drive_launch.py`+`test_web_command.py` 共 73 项全绿。
  - 注：纯 Python 侧改动，随 launcher/新 TUI 会话生效，合入后部署本机；Firmware 无改动、无需 OTA。

## 2026-09-25 (249)

- fix(tub): 统一 TM 页「录制视频库」与「Tub 编辑器」总帧数口径——以有效帧为准并显式标注物理/已删帧数
  - 根因（实测 `mycar/data` manifest + 运行实例 API）：视频库每条录制「N 帧」为有效帧（迭代跳过软删除，当前合计 10391）；Tub 编辑器全局视图横轴/底部滑条为物理帧号空间（`total_physical_records=42386`，含 31995 个已软删帧），用户把最右物理帧号 42385 当成总帧数，与视频库合计对不上账。
  - `web_ui/frontend/src/components/TubLibrary.tsx`：录制列表头由「共 N 条录制」改为「共 N 条录制 · M 帧」，M 为全部 `record_count` 合计（即有效帧总数，useMemo 计算）。
  - `web_ui/frontend/src/components/TubEditor.tsx`：头部（缩放控件旁）新增帧计数胶囊——会话视图「本录制 M 帧」（与视频库选中条目同源同值）；全局视图「有效 M / 物理 P 帧 · 已删 D」。横轴保留物理 `_index` 坐标（删除空洞可视化与按物理帧号恢复依赖它），仅统一文字口径。
  - i18n：`i18n/messages/tublibrary.ts`（`recordingsCount` 更名 `recordingsSummary`，全仓唯一引用点已同步）、`i18n/messages/tubeditor.ts`（新增 `framesSessionScope`/`framesGlobalScope`），zh/en 同步。
  - 测试：`TubLibrary.test.tsx` 新增合计帧数渲染用例、`TubEditor.test.tsx` 新增全局/会话两种口径标签用例（t mock 升级为支持插值）；两文件 19 用例全绿，`tsc -b --noEmit` 通过。
  - 注：纯前端改动，合入后部署本机 8000；Firmware 无改动、无需 OTA。

## 2026-09-25 (248)

- fix(drive): 修复多浏览器页签并存时键盘/摇杆输入被挂机页签覆盖——后端新增「驾驶客户端」仲裁
  - 根因（本机 ws 探针实测 + 代码定位）：后端把所有客户端的控制消息原样转发车端，无任何仲裁。挂机的后台页签（输入源默认摇杆、无人操作）持续以 60Hz 发 `{angle:0, throttle:0}`，把正在驾驶页签的键盘输入几乎全部覆盖——实测 60Hz 连发 `angle=0.4` 共 1.5s，车端遥测 138 帧里 0.4 仅存活个位数帧，车端表现为「输入有显示但车辆不动」（模拟器与实车同链路同病）。另有叠加因素：上轮重部署后旧 8000 后端优雅排空被旧 WS 连接卡住不死，新旧双后端并存、浏览器页签被拆到两个进程，落在无车端进程上的控制被静默丢弃（已清理僵尸进程 128189）。
  - `web_ui/backend/routers/drive.py`：新增驾驶客户端仲裁——同一时刻唯一 `driver_client_id` 的控制可下发车端；非 driver 须携带主动驾驶意图（非零角/油门或 drive_mode/recording 变化、buttons/car_mode 字段）才能抢占，纯空闲 0 流永远抢不走驾驶权；空闲流拒绝回执按 2s 限频回 `control_rejected(not_driver)`；driver 断开或停发超 2s（`DRIVER_RELEASE_TIMEOUT`）自动释放身份。
  - `web_ui/frontend/src/hooks/useDriveControlLoop.ts`：页面隐藏（`document.hidden`，后台页签）时暂停 60Hz 控制发送——挂机页签不再当「幽灵客户端」。
  - `web_ui/frontend/src/hooks/useDriveWebsocket.ts`：新增 `onControlRejected` 回调分发服务端仲裁拒绝。
  - `web_ui/frontend/src/pages/DrivePage.tsx` + `i18n/messages/drive.ts`：被仲裁拒绝时工具栏显示「另一个页面正在驾驶，本页输入被忽略」徽章（4s 无新拒绝自动消失，中英文案 `drive.driverConflict`）。
  - 测试：`web_ui/backend/tests/test_drive_client_arbitration.py` 新增 6 项（单客户端空闲流回归、幽灵页签不得覆盖、非零抢占、断开释放、超时释放、拒绝回执限频）；`useDriveControlLoop.test.tsx` 新增隐藏暂停 1 项；`useDriveWebsocket.test.tsx` 新增 control_rejected 分发 1 项。
  - 注：后端 + 前端运行时改动，合入后部署本机 8000；Firmware 无改动、无需 OTA。

## 2026-09-25 (247)

- feat(drive): 多车端进程双重防护——drive 启动单实例守护 + 车端槽位易主风暴页面告警
  - 背景：2026-09-25 排查「连接模拟器后 DD 页面无画面」时实测复现——本机误开两个 `manage.py drive` 互相抢占后端唯一 car 槽位，配合 bridge 无退避热重连形成每秒约 80 次的连接风暴（PR #454 已修退避），本条把"多开"本身拦住、并把风暴直接显示到页面上。
  - `donkeycar/webui_instance.py`：新增 drive 单实例守护——登记文件 `~/.donkeycar/drive_instance.json`（pid + `/proc` 启动时钟，防 PID 复用误判），`acquire_drive_instance_lock()` 发现存活实例抛 `DriveAlreadyRunning`（错误信息含旧 pid、kill 指引与陈旧登记清理指引）；同进程幂等、atexit 自动清理、陈旧/损坏登记自动接管；非 Linux 无 /proc 退化为仅 pid 存活判定。
  - `donkeycar/templates/complete.py`：`drive()` 开头接入守护，冲突时报错退出（终端直跑 / `donkey web` / launcher 全链路生效）。
  - `web_ui/backend/routers/drive.py`：车端槽位易主打点（`car_takeover_times`），`/api/drive/stats` 新增 `car_takeovers_10s` 与 `multi_car_warning`（10 秒内 ≥3 次易主判定为多车端互踢；单次重连只易主 1 次不误报）。
  - `web_ui/frontend/src/components/drive/VideoStream.tsx`：`/drive/stats` 轮询不再只在 MJPEG 降级时进行（WebRTC 正常时也需 carOnline/告警），`multi_car_warning` 为真时视频区底部渲染红色告警横幅（i18n 中英 `driveViz.multiCarWarning`）。
  - 测试：新增 `donkeycar/tests/test_webui_instance_drive_guard.py` 5 项（登记/幂等/存活拒绝/陈旧覆盖/只清自身）、`web_ui/backend/tests/test_drive.py` 新增风暴告警用例（4 连接 3 易主触发、单连接不误报）、`VideoStream.test.tsx` 新增告警横幅用例并为常驻轮询补默认 fetch 桩保持单测封闭；`test_drive.py`+`test_drive_telemetry_forward.py` 39 项、`test_webui_instance.py`+`test_template.py`+守护 40 项、`VideoStream.test.tsx` 9 项全绿，`npm run build` 通过。
  - 注：后端/前端改动随本机 8000 部署生效；drive 守护随下次 `manage.py drive` 重启生效；Firmware 无改动、无需 OTA。

## 2026-09-25 (246)
- feat(tub): 每次点击录制自动切换新 tub，样本计数从 0 开始，不再向旧 tub 追加
  - 根因：`AUTO_CREATE_NEW_TUB = False` 时 drive 启动把 `DATA_PATH`（`mycar/data`）整个目录当作一个大 tub 一次性打开，点「录制」只切换 `recording` run_condition，新帧继续追加进旧 tub，`tub/num_records`（= `manifest.current_index`）从旧计数继续累加。
  - `donkeycar/parts/tub_v2.py`：
    1. `TubWriter` 保存 `inputs/types/metadata/max_catalog_len`，新增 `new_tub(base_path)`——close 旧 tub（落盘 manifest）后按相同 schema 新建 `Tub`，计数自然归零；
    2. 新增 `TubRotator` part——检测 `recording` 上升沿（每次开始录制），当前 tub 已有记录（`current_index > 0`）时轮换到 `TubHandler(DATA_PATH).create_tub_path()` 新建的 `tub_N_YY-MM-DD/`；tub 为空（本次 drive 尚未录过）则复用，不留空目录。旧数据不迁移不删除。
  - `donkeycar/templates/complete.py`：`V.add(TubRotator(tub_writer, cfg.DATA_PATH), inputs=['recording'], outputs=[])` 注册在 `TubWriter` 之前，保证同一循环 tick 内先轮换再写首帧；`recording` key 由 DriveApiBridge / 摇杆统一写入，Web 按钮、手柄等录制入口一致生效。web_ui 前后端无需改动（`tub/num_records` 经既有 ws 链路自动归零显示）。
  - 测试：`donkeycar/tests/test_tubwriter.py` 新增 `TestTubRotator` 3 项——`new_tub()` 切换后写入落新目录且计数归零、旧 tub 不受影响；上升沿轮换 / 持续 True 与下降沿不轮换；tub 为空不轮换。`test_tubwriter.py` 4 项 + `test_tub_v2.py` 4 项 + `test_kinematics.py`（引用 complete 模板）19 项全绿。
  - 注：车端 Python 改动，随 `manage.py drive` 重启生效；本地 `mycar/manage.py` 副本已同步接线；Firmware 无改动、无需 OTA。
## 2026-09-25 (245)

- fix(drive): 修复 Mac 端 Drive 页录制"自动开始/闪烁/计时一直 0:00"——后端录制态 stale 缓存跨车端断连残留
  - 根因（本机 ws 探针实测 + 代码定位）：客户端发 `{recording:true}` 时无论车端是否在线都写入 `drive_state.recording`（车端闪断时转发悄悄失败，缓存卡在 true）；车端 ws 断开又不复位该缓存。浏览器每次重连，后端把残留的 `recording:true` 当初始 `car_state` 推给前端 → 页面"没点录制却自动开始录制"；车端重连后 1s 内上报真实 `recording:false` 又把状态翻回去，`recordStartTime` 反复置空 → 按钮闪烁、计时一直 0:00、tub 无数据。车端 ws 闪断（Wi-Fi 上的 Mac drive loop）让该循环反复出现。
  - `web_ui/backend/routers/drive.py` 三处修复：
    1. 车端断开即复位录制态并补播 `car_state(recording=false)`——脏缓存不再跨断连存活；
    2. 车端不在线（`car_ws is None`）时忽略客户端录制指令，不再让缓存领先于车端真值；
    3. 客户端控制消息触发的 `car_state` 回声广播改为仅三元组（drive_mode/recording/num_records）变化时发出——消除 60Hz 控制循环造成的 ~50Hz 洪泛（本机实测：120 条同值控制消息 0 次广播）。
  - `web_ui/frontend/src/hooks/useDriveWebsocket.ts`：`car_connection online=false` 与 ws `onclose`/停用时一并复位 `recording:false`——车端不在线绝不显示"录制中"，双保险防闪烁。
  - 测试：`web_ui/backend/tests/test_drive.py` 新增 3 项（车端断开复位广播、离线录制指令不写缓存、回声广播去重），并同步 `test_car_frame_message_updates_num_records_and_broadcasts_state` 断连复位断言——后端 568 项全绿；`useDriveWebsocket.test.tsx` 新增 2 项（car_connection 离线/onclose 复位录制态）——前端 341 项全绿；另起 8023 临时实例 ws 探针三场景实测通过。
  - 注：后端 + 前端运行时改动，合入后部署本机 8000；Firmware 无改动、无需 OTA。
- fix(web-ui): DD 页面全部文本可选中可复制——放开全局 `user-select:none`，仅交互控件保持不可选
  - 背景：`index.css` 对 `html/body/#root` 全局 `user-select:none`（App 化手感），导致页面标题、标签、数据等所有文字都无法选择复制；主题层 `apple-deep.css` §5 只放开了输入框/代码/等宽字体等窄白名单，标题与常规文案仍选不了。
  - `web_ui/frontend/src/index.css`：全局改为 `user-select:text`；`button/[role='button']/a/select/summary/[data-no-select]` 保持 `user-select:none`（+`-webkit-touch-callout:none`），防止点击/双击控件时误出选区；需要豁免的元素可用 `[data-no-select]`。
  - `web_ui/frontend/src/themes/apple-deep.css`：§5 注释更新（原「chrome 不可选、数据可选中」模型已被全局放开取代，规则保留作主题层兜底）。
  - `web_ui/frontend/src/components/TubEditor.tsx`：选区首尾三角手柄补 `select-none`，放开全局选择后拖手柄不会带出文字选区（虚拟摇杆本就自带 `select-none`，无需改）。
  - 测试：vitest 53 文件 341 项全过；`npm run build`（tsc -b + vite build）通过；部署 8000 后 Playwright 实测标题拖选出现原生选区、复制可用。
  - 注：影响本机可见效果，合入后部署 8000 在线实例；Firmware 无改动、无需 OTA。


## 2026-09-25 (244)

- fix(drive): 修复 macOS 浏览器手柄选项永远灰色不可选——手柄连接检测加「轮询 + 用户手势」兜底
  - 根因：`useGamepadDrive` 的连接检测只依赖 `gamepadconnected` 事件，从不主动轮询 `navigator.getGamepads()`。macOS Safari/Chrome 只有在**页面获得焦点时按过手柄任意按键**后才把手柄暴露给页面，且 Safari 的 `gamepadconnected` 事件触发不可靠（部分版本只在用户手势后触发、甚至不触发）；页面在手柄唤醒前加载或事件缺失时 `connected` 恒为 `false`，`InputSourceSelector` 手柄选项一直灰着（Windows Chrome 上按过按键事件正常触发，故可用）。
  - `web_ui/frontend/src/hooks/useGamepadDrive.ts`：常驻检测 effect 改为「事件 + 轮询 + 手势」三通道——保留 `gamepadconnected`/`gamepaddisconnected` 监听；新增 1000ms `setInterval` 轮询 `getGamepads()`（过滤 `connected !== false`）；`focus`/`pointerdown`/`keydown` 时立即检测一次（Safari 需用户手势后才暴露手柄）；挂载时即检测一次，清理时全部移除。
  - `web_ui/frontend/src/i18n/messages/drive.ts`：`drive.gamepadNotDetected` 中英文提示补「请按手柄任意按键」唤醒指引。
  - 测试：`useGamepadDrive.test.tsx` 新增 2 项——不派发事件仅靠轮询/手势也能检测到手柄并在移除后 1 秒内复位（fake timers）、`pointerdown`/`keydown` 立即检测插拔；`GamepadConfigPanel.test.tsx` 未检测提示断言同步新文案。vitest 全量 53 文件 341 项全过，`npm run build` 通过。
  - 注：前端可见效果改动，合入后部署本机 8000 在线实例；Firmware 无改动、无需 OTA。

## 2026-09-25 (243)

- fix(bridge): `DriveApiBridge` 被服务端正常关闭后也按 `reconnect_interval` 退避重连，根治多车端实例互踢时的连接风暴
  - 根因（线上复现）：本机误开两个 `manage.py drive` 实例时，后端唯一 car 槽位互相接管——新车端连接会 close 旧连接，旧桥的 `_connect_loop` 在**正常关闭**路径（`async for` 正常结束，无异常）下无任何退避立即热重连，形成每秒上百次的连接风暴（journal 实测 ~80 条/秒「已连接到 Web Console Drive 服务端」），car 槽位毫秒级易主、谁都来不及推帧，页面表现为占位帧/无画面。
  - `donkeycar/parts/drive_api_bridge.py`：退避 `asyncio.sleep(self.reconnect_interval)` 从 `except` 分支移到 `_connect_loop` 循环体末尾——异常断开与被服务端正常关闭（新车端接管）一律退避。
  - 测试：`donkeycar/tests/test_drive_api_bridge.py` 新增 `test_connect_loop_backs_off_after_clean_server_close`（第 3 次连接即置停的确定性终止设计，断言相邻重连间隔 ≥ 退避值；修复前无退避间隔趋近 0 稳定失败）——修复后通过；`test_drive_api_bridge.py` 51 项 + `test_drive_api_bridge_telemetry.py` 14 项全绿。
  - 注：车端 Part 改动，随下次 `manage.py drive` 重启生效；后端无需重启；Firmware 无改动、无需 OTA。
## 2026-09-25 (242)

- fix(launcher): 修复 DC 页面终端（上位机 Web 终端）无法选择文字并复制
  - 根因：终端页 `terminal.html` 的 xterm 选区画在自有层里（`.xterm` 为 `user-select:none`，无原生 DOM 选区），浏览器原生手段全部复制不到内容——Ctrl+C 被 xterm 当输入发送 SIGINT、Ctrl+Shift+C 无任何绑定、右键菜单「复制」复制到空串；触屏设备上 xterm 更是完全没有拖选能力（桌面拖选高亮本身正常，实测验证过）。
  - `donkeycar/launcher/terminal_static/terminal.html` 补齐三条复制通路：
    1. 快捷键：Ctrl+Shift+C / Ctrl+Insert（macOS 为 Cmd+Shift+C）复制选区；Ctrl/Cmd+C 在有选区时复制、无选区时保持原行为发送 SIGINT——捕获阶段拦截并 `stopPropagation`，防止复制键被 xterm 当输入透传给 shell；
    2. 右键：有选区时直接复制（与本地终端一致），无选区时保留浏览器默认菜单；
    3. 触屏长按 550ms：选中按压处整行（`term.select` 高亮）并复制，禁用 iOS 长按系统放大镜/呼出（`-webkit-touch-callout:none`），长按后吞掉合成点击避免误触 shell。
  - 剪贴板写入优先 `navigator.clipboard.writeText`，不可用时回退隐藏 textarea + `execCommand('copy')`——终端多经局域网 HTTP（非 secure context，`navigator.clipboard` 不存在）、且跨域 iframe 内 Clipboard API 受 Permissions Policy 默认封锁，execCommand 兜底两条场景都实测可用；复制结果以 toast 反馈（中英文案「已复制/Copied」「已复制整行/Line copied」）。
  - 测试：`donkeycar/tests/test_launcher_terminal.py` 新增 `test_terminal_page_copy_and_touch_select`（断言三条复制通路、clipboard 兜底、toast 文案齐备）；Playwright 端到端实测——拖选+Ctrl+C、Ctrl+Shift+C、右键复制、触屏长按复制（CDP 真实 touch 序列）、无选区 Ctrl+C 透传 SIGINT、DC 同款 iframe 嵌入（带/不带 `allow` 授权）全部通过；`test_launcher_terminal.py` 两处 28 项全绿。
  - 注：改动属 launcher 终端静态页，部署 8090 在线实例即生效；Firmware 无改动、无需 OTA。


## 2026-09-25 (241)

- fix(launcher): 修复 DC/DD 点击「DeepSeek Harness」后标签页停在 about:blank 长达 45 秒——并发启动竞态串行化
  - 根因（线上复现 + 本机复现）：launcher 是 ThreadingHTTPServer，`launch_dsh_web` 冷启动有 ~14 秒窗口（dsh 插件树加载完才监听固定端口 58641）。窗口期内的第二次点击（用户以为没反应再点一次、或在 DC 和 DD 各点一次）快路径探测不到即将就绪的实例，会再冷启动一个重复的 dsh 子进程——dsh 0.1.5-rc.3 实测遇 EADDRINUSE 只打印错误不退出（进程僵住），`_spawn_and_capture` 只能等满 `SPAWN_TIMEOUT_S`（45s）才杀掉走兜底复用，用户标签页全程停在 about:blank（2026-09-25 13:41-13:42 日志实证：13:41:16 冷启动、13:41:26 第二次点击、13:42:10 才兜底返回）。
  - `donkeycar/launcher/dsh_web.py`：新增 `_LAUNCH_LOCK` 模块级互斥锁，「复用快路径 → 冷启动 → 固定端口兜底」全流程持锁串行化；后来的并发调用等前一个完成，醒来即命中快路径复用刚登记的实例，毫秒级返回。cwd 校验仍在锁外（快速失败不变）。
  - 测试：`tests/test_launcher_dsh_web.py` 新增 `test_concurrent_launch_serialized_no_duplicate_spawn`（第二次调用被锁挡住不并发冷启动；前一个完成后直接复用带 token 入口、零子进程）；全文件 98 项 + `web_ui/backend/tests/test_launch.py`、`tests/test_launcher_menu_actions.py` 46 项全绿。
  - 注：launcher 运行时改动，合入后重启 `donkeydrifter-launcher.service` 生效；前端无改动、无需重建 dist；Firmware 无改动、无需 OTA。
## 2026-09-25 (240)

- fix(drive): 修复车端 WebSocket 断开回调竞态——旧连接断开无条件清空 `car_ws`，新连接在线时页面无画面
  - 根因（线上复现）：车端重连后新连接接管 `car_ws` 注册，旧连接（已被服务端 close 或延迟感知断开）的 `except` 分支仍会无条件 `drive_state.car_ws = None`，把新连接的注册清掉。此后 `send_to_car` 全部失败：WebRTC offer 无法转发到车端、协商永远完不成（`/api/drive/webrtc/stats` 表现为 `last_answer_at: null`、`car_ws_connected: false` 但帧仍在流入），DD 驾驶页表现为「车端在线却始终无画面」。
  - `web_ui/backend/routers/drive.py`：车端连接断开分支改为仅当 `drive_state.car_ws is websocket`（断开的仍是当前注册连接）时才清除注册并广播 `car_connection offline`；新连接已接管时不再误清、不再误广播离线。
  - 测试：`web_ui/backend/tests/test_drive.py` 新增 `test_stale_car_disconnect_keeps_new_registration`（新连接接管后主动断开旧连接，断言 `car_ws` 注册仍在且 `send_to_car` 成功）——修复前该用例稳定失败、修复后通过；`test_drive.py` 32 项与 `test_drive_telemetry_forward.py` 2 项全绿。
  - 注：后端运行时改动，已部署本机 8000 在线实例；Firmware 无改动、无需 OTA。

## 2026-09-25 (239)

- fix(tests): 修复 `PilotArenaPage.test.tsx` 一处 TS 类型错误导致的 `npm run build` 红灯
  - 根因：#437 一系合入 main 时带进的 `PilotArenaPage.test.tsx:314` 直接访问 `api.predictArenaPilot.mock.calls`——`api` 方法是真实类型签名（非 `vi.fn`），TS 报 `Property 'mock' does not exist`，`tsc -b` 阶段整体失败，阻塞前端构建/部署（vitest 运行不受影响，故测试全绿但 build 挂）。
  - 修复：改为 `vi.mocked(api.predictArenaPilot).mock.calls.length`，与文件内其余 9 处 `vi.mocked` 用法一致。
  - 测试：该文件 vitest 6 项全过；`npm run build`（tsc -b + vite build）恢复通过。
  - 注：仅测试文件一处类型修正，无运行时影响；无需单独本机部署（随下次 8000 部署一并生效），Firmware 无改动、无需 OTA。

## 2026-09-25 (238)

- feat(ui): 恢复 Drive 页标题悬停淡入灰色副标题机制，全站卡片标题统一接入
  - 背景：Apple 风格改版（#437 一系）中 `SectionCardTitle` 的悬停副标题机制被整体移除，用户发现「进入驾驶页后把光标放到卡片标题上不再弹出灰色介绍」。本条目恢复该机制并把各卡片副标题重新接回。
  - `web_ui/frontend/src/components/ui/SectionCardTitle.tsx`：恢复 0784d454^ 的悬停版本——容器 `group`，副标题 `max-w-0 opacity-0` + `group-hover` 淡入（`transition-all duration-300`，与 TubLibrary 基准实现一致）；新增 `subtitleMarquee` 变体，宽度受限处（虚拟摇杆）副标题以 `marquee-x` 跑马灯循环展示完整文案。
  - `web_ui/frontend/src/index.css`：补 `marquee-x` keyframes。
  - 接线：DrivePage 虚拟摇杆卡片 `drive.virtualJoystickSubtitle`（+跑马灯）、SimCollectCard `drive.simCollectHint`、DriftCard `drive.driftSubtitle`、TubLibrary `tubLibrary.subtitle`；`i18n/messages/drive.ts`、`i18n/messages/tublibrary.ts` 增补对应中英词条。
  - 测试：`npm ci` 后 vitest 全量 48 文件 305 项全过；`npm run build` 通过。
  - 注：影响本机可见效果，合入后按惯例部署 8000；Firmware 无改动、无需 OTA。

## 2026-09-25 (237)

- docs(readme): 对外材料刷新——README zsh 举例纠错、俯拍章节状态对齐交接文档
  - 背景：对外材料过时审查（GitHub README / hackster 宣传稿 / PyPI 元数据）。`setup.cfg` url 死链与配套断言已由 #441 / #444 修复，本条目收敛 README 内两处过时表述。
  - `README.md`：
    - zsh 引号说明举例 `pip install donkeycar[pc]` → `pip install donkeydrifter[pc]`——原举例与紧上方加粗警告「install `donkeydrifter`, never `donkeycar`」自相矛盾；
    - 俯拍漂移章节：模块地图测试计数 254 → 559（本分支实测 `web_ui/backend` 559 passed + 1 skipped）；状态行由 2026-08-30 对齐 `docs/guide/overhead-drift-handoff.md` 的 2026-09-01 口径（全量夜间审计补齐看门狗三链路/线程安全/NaN 防线加固待实车核对、M4 前遗留项清零；M1 人工漂移录制、M2 点动机理验证待实操不变）。
  - 测试：纯文档改动，无运行时代码影响；全量 pytest（本分支基线）除两条已被 #444 修复的既有失败（build_drift_clip 反斜杠路径、setup metadata url 断言）外全部通过，合并 origin/Tony 后在合并树上复跑 `tests/test_build_drift_clip.py` + `donkeycar/tests/test_project_metadata.py` 29 passed + 1 skipped；`web_ui/backend` 559 passed + 1 skipped。
  - 注：PyPI 项目页（0.1.0）首页仍展示旧仓名链接（301 跳转可用）——`setup.cfg` 已是正确值，下次发版自然更新；无需本机部署（纯文档），Firmware 无改动、无需 OTA。

## 2026-09-25 (236)

- fix(tests): `test_train` 收敛性测试固定随机种子，根治 `test_train[data9]` 偶发失败
  - 根因：`donkeycar/tests/test_train.py` 的训练收敛断言（`loss[-1] < loss[0] * convergence`，6 epoch）依赖三类未播种随机源——`train_test_split` 的 `random.randint` 划分洗牌、Keras 权重初始化、albumentations 增强（data9 = linear+aug 对增强随机性最敏感），全量套件高负载下间歇性红灯（首轮过、次轮败、单跑过）。
  - 修复：`tensorflow.keras.utils.set_random_seed(42)` 统一播种 python/numpy/tf 三路 RNG——`test_train` 每个用例开训前重播（权重初始化/划分/增强全部确定化），session 级 `car_dir` fixture 开头播种（合成 imu 数据逐运行一致，顺带消除 imu 用例隐患）。
  - 验证：`test_train.py` 整文件 34 过 1 跳（486s，11 个训练参数播种后全部收敛、无确定化反转）；`data9` 单独连跑 3 次全过（修复前约半数失败）；全量套件 968 过 2 失败——`test_launcher_terminal` Ctrl-C PTY 时序与 `test_scripts::test_drivesim` 子进程连本机 8000 两条均为高负载环境敏感型既有抖动，空闲单独复跑 17.8s 全过，与本改动无关（前两次全量这两条亦通过；`data9` 本轮已通过）。
  - 注：仅测试文件改动，无运行时代码影响；无需本机部署，Firmware 无改动、无需 OTA。

## 2026-09-25 (235)

- fix(tests): 修复 origin/Tony 两条既有测试失败，pytest 全量转绿——`build_drift_clip` 反斜杠路径默认命名 + setup metadata url 断言同步
  - `scripts/build_drift_clip.py`：默认输出名取 `Path(tp).name`，POSIX 下 `\` 不是分隔符，传入 Windows 风格 tub 路径（如 `C:\data\tubs\tub_a\`）时整条路径被当成文件名，默认输出退化为 `data/clips/C:\data\tubs\tub_a\_clip.json`（`test_build_drift_clip.py::test_backslash_tub_path_default_out_name` 长期红灯）。新增 `tub_dir_name()`（统一把 `\` 换 `/` 再分段取末级目录名，兼容两种分隔符与末尾分隔符），`main()` 的 sources 取名改用它；POSIX 路径行为不变。
  - `donkeycar/tests/test_project_metadata.py`：`test_setup_metadata_uses_donkeydrifter_identity` 的 url 断言仍期望 `…/DonkeyDrifter`，而 #441 已把 setup.cfg `url` 死链修为真实仓库地址 `…/DonkeyDrift`（改配置未同步测试），断言更新并加注释。
  - 测试：`test_build_drift_clip.py` 16 项 + `test_project_metadata.py` 13 项全过；pytest 全量两轮（969/970 项）覆盖验证——第二轮唯一失败 `test_train[data9]` 为随机收敛性用例（CI 本就 `GITHUB_ACTIONS` 禁用），单独复跑 90s 通过，首轮亦通过，与本次改动无关。
  - 注：仅 CLI 脚本与测试改动，`build_drift_clip` 运行时无引用（web 后端/前端/`drift_replay` 均不 import），不影响本机可见效果、无需部署；Firmware 无改动、无需 OTA。

## 2026-09-23 (234)

- fix(arena): 修复 Pilot Arena 加载 `.aidem` NPU 模型后推理帧率过低（实测仅 30 余 FPS、NPU 占用率低）
  - 根因（真机 QCS6490 实测拆解）：NPU invoke 本身 ~0.8-1.8ms（`run()` 全程 ~1.4ms，非瓶颈），单帧全链路本机回环 RTT ~8ms 中框架/HTTP 占 ~5ms；浏览器经网络访问 RTT 升至 20-30ms，而前端每 viewer 推理并发默认为 1——并发 1 时推理帧率被 `1/RTT` 硬封顶（RTT 30ms → 上限 33FPS），NPU 每 33ms 只忙 0.8ms，故占用率看起来很低
  - `routers/arena.py`：`load`/`predict`/`preview`/`predictions`/`unload` 五个端点 `async def` → 同步 `def`（Starlette 线程池执行，沿用 `routers/tub.py` 取图端点既定做法）。原先阻塞调用（NPU 解释器初始化、PIL 解码、cv 预处理、NPU invoke、PNG 编码、批量循环、解释器 destroy）全部压在 uvicorn 事件循环上，并发预测无法重叠（帧 N 的 Python 侧准备只能串行等帧 N-1 的 invoke），批量切片（数千帧、秒级）会冻结整个后端；同步 def 后 invoke 期间释放 GIL，多帧 CPU 准备与 NPU 执行真正流水线化
  - `routers/arena.py`：预测缓存（OrderedDict）读写加锁。同步端点引入线程池并发后，原单线程事件循环下不可能发生的 move_to_end/迭代竞态需显式防护（锁外执行 invoke，不损并行度）
  - `PilotArenaPage.tsx`：每 viewer 推理并发默认值 1 → 2（`ARENA_INFERENCE_CONCURRENCY_DEFAULT`，config 旋钮覆盖不变、上限 4），第 N+1 帧请求在第 N 帧 invoke 期间即可发出
  - 实测（本机 QCS6490，`.aidem` 模型 100 帧真实 HTTP 压测，多轮取区间）：并发 2 吞吐 187~311 req/s、RTT 均值 6.3~10.3ms（改造前 async 端点并发 2 仅 210 req/s 且无法真正并行；并发 1 各轮 80~123 req/s，经浏览器网络访问 RTT 增至 20-30ms 后即掉到 30-50FPS）；并发 2/4 下 ~200-300 req/s 的服务端容量已覆盖前端 60Hz 评估循环，浏览器侧重新成为上限
  - 验证：`pytest web_ui/backend/tests` 全绿；vitest `PilotArenaPage.test.tsx` 4/4 过



- feat(gamepad): 实现Web端手柄输入轴可配置化功能——自 A1-v1.0 分支提交 `adba4b5c` 移植合并到 main，解决「不同手柄轴向不一致（如某手柄转向在 axes[2]）导致切到手柄输入源后转向不生效或方向相反」
  - `lib/gamepadMapping.ts`（新）：标准化轴映射（去死区 → 中位校准 → 反向 → 限幅），内置 Xbox 标准 / Z 轴转向 / 方向盘三套预设
  - `store/useGamepadStore.ts`（新）：localStorage 持久化（键 `donkey-gamepad-config`），按手柄 id 记忆，避免跨设备配置串用
  - `components/drive/GamepadConfigPanel.tsx`（新）：虚拟摇杆抽屉内嵌「手柄设置」折叠卡（设计文档方案 A）——预设切换、转向/油门轴选择、反向勾选、死区与上限滑块、迷你轴监视；选中手柄输入源时自动展开
  - `components/drive/GamepadCalibrationWizard.tsx`（新）：4 步一键校准向导（方案 B 并入 A 的「一键校准」入口）——自动识别转向/油门轴并计算最优死区
  - `hooks/useGamepadDrive.ts` 重构：硬编码 `axes[0]/axes[1]` → 可配置映射 + 轴监视快照；连接检测常驻（不受 enabled 门控）
  - 设计文档：`docs/plan/gamepad-config-design.md` + 可交互原型 `docs/design/gamepad-config-mockup.html`
  - 行为变化：默认预设由左摇杆（axes[0]/[1]、死区 0.1）改为 Z 轴预设（转向 axes[2]、死区 0.08）——原设计即针对 Z 轴手柄，Xbox 标准手柄用户在面板一键切回或跑校准向导
  - 验证：`npm run check` 零错误、vitest 53 文件 / 337 全绿（含新增手柄相关 23 例）、`npm run build` 通过；cherry-pick 与原提交逐行一致（+2278/−46），无文本冲突

## 2026-09-23 (232)

- fix(web): web 后端（uvicorn）自动切换 NPU 环境——修「Arena 加载 .aidem 报 import aidlite 失败」。Arena 的 pilot 加载推理跑在 uvicorn 进程内（`routers/arena.py` → `get_model_by_type('aidlite_linear')` → `npu_pilot`），而 `_launch_web_ui` 固定用 `sys.executable` 拉后端：用户从 3.11 venv 启动 `donkey web`/`donkey drive` → 后端无 aidlite（车进程早已修过同类问题，后端漏了）。三处联动：
  - `webui_instance.py`：`select_car_python` 的路径逻辑抽为 `_venv_npu_python`/`_prefer_venv_npu` 共用；新增 `select_backend_python()`（`DONKEY_BACKEND_PYTHON` → `DONKEY_CAR_PYTHON` → `.venv-npu` → `sys.executable`），修正「web 端可以是任意 python」的过时假设。
  - `management/base.py`：`Web` 类新增 `_backend_python()`——候选非当前解释器时子进程探测四个后端依赖（fastapi/uvicorn/multipart/websockets），不齐全则打印告警并回退 `sys.executable`（此时仅 Arena 的 .aidem 推理不可用，其余功能不变）；`_launch_web_ui` 的 dev/生产两处 uvicorn 拉起均改用它。
  - 前端兜底（承接上条 231）：`PilotArenaPage` 模型类型下拉硬编码初始值补入 `aidlite_linear`（`/arena/model-types` 拉取前/失败时也可选 NPU 类型）。
  - 验证：`pytest tests/test_webui_instance.py + web_ui/backend/tests` 587 过/2 跳（新增 6 用例：backend env 覆盖/回落 CAR 覆盖/.venv-npu 优先/候选缺失回退/当前解释器跳探测/探测失败回退告警）；按生产路径端到端实跑——`_backend_python()` 选中 `.venv-npu`，uvicorn 起后 model-types 含 `aidlite_linear`、经 API 加载 Sim01 `.aidem` 成功、卸载释放解释器正常。

## 2026-09-23 (231)

- feat(arena): Pilot Arena 支持 `.aidem` NPU 模型的扫描与推理（AidLite/QNN240）
  - `routers/arena.py`：MODEL_TYPES 加 `aidlite_linear`——复用 `utils.get_model_by_type` 的 `aidlite_` 分支（`NpuLinearPilot`，`run(uint8 RGB)→(angle,throttle)` 与 Arena 的 `pilot.run(image)` 接口天然对齐，`cfg=None` 时用默认 IMAGE_* 且以模型 json 为准）；`_model_extensions` 加 aidlite→`{.aidem}`、默认集合补 `.aidem`，`/models` 扫描与按类型过滤即生效。前端零改动：模型类型下拉本就动态拉取 `/arena/model-types`，模型列表由后端按类型过滤。
  - `unload_pilot` 补解释器释放：此前只删字典，NPU 解释器持有 Hexagon 硬件上下文会泄漏；卸载时调用 `pilot.shutdown()`（有该方法才调，Keras 等类型不受影响），失败仅告警不阻断卸载。
  - 边界：Arena「导入模型」暂不收 `.aidem`——裸 `.aidem` 缺同目录 `qnn_model_info.json` 无法加载，单文件导入会产生坏模型；scp 把 `.aidem` + `qnn_model_info.json` 一起放到 `models/` 顶层即可被扫描到。
  - 运行前提：web 后端进程需能 `import aidlite`（本机以 `.venv-npu` 启动后端）；无 aidlite 的解释器下加载报 `npu_pilot` 的明确 RuntimeError（不再是无从下手的 500 堆栈）。
  - 验证：`pytest web_ui/backend/tests` 557 过/2 跳（3.11 venv，含新增 model-types 含 aidlite_linear、按类型过滤只返 `.aidem`、aidlite_linear 加载、卸载触发 shutdown 四个用例）；`.venv-npu` 实机冒烟——扫描到 Sim01 `.aidem`（format=aidem）、`load_pilot(cfg=None)` 真实加载 NPU、`run()` 输出与 `npu_pilot` 直连逐位一致（+0.265195/+0.347023）、卸载后二次加载推理正常。
  - 前端兜底：`PilotArenaPage` 模型类型下拉的硬编码初始值 `['tflite_linear','linear']` 补入 `aidlite_linear`（该数组是 `/arena/model-types` 拉取前/失败时的兜底）；vitest 4 过、`tsc -b` 零错误。

## 2026-09-22 (230)

- feat(drive): 虚拟摇杆抽屉右缘常驻 + 连续缩放——窄屏（<1024px）不再整体折叠到视频下方（docs/issues/008，交互原型经 demo 页 A/B 评估确认）
  - `DrivePage.tsx` 视频行容器去掉 `flex-col` 断点（任何屏宽左右并排 + `relative`）；抽屉 aside 以 `scale(clamp(0.62, (行宽−360)/422, 1))`、`transform-origin: top right` 连续缩放，贴地时负 margin-left 把缩放省出的占位还给视频列（负右边距不会使抽屉左移，实测踩坑），桌面 sticky 行为不变。
  - 视频列保不住 320px 底线时自动切「悬浮模式」：aside 绝对定位吸附右缘、面板整体 40% 半透明（评估确认值）+ 2px 背景模糊浮于视频之上，顶部实测工具栏高度让过（不遮录制按钮）；收起/展开按「展开态等效宽」判定阈值，模式不随收起跳变。
  - 新增 `hooks/useElementWidth.ts`（`useElementWidth`/`useElementHeight`，ResizeObserver）：行宽/抽屉自然宽（随语言横竖排把手 30↔60px 变化）/工具栏高全实测，替代常量；缩放分母保留设计常量稳定手感。
  - `VirtualJoystick.tsx` 新增 `scale` prop：指针位移按 1/scale 换算回元素坐标（s=0.62 拖 40px→摇杆头 64.5px，实测精确），任意缩放下行程映射一致；scale 变化重算中心。
  - 验证：tsc + vitest 316/316；Playwright 11 档宽度几何断言（≥1024 桌面原样、768–1023 贴地 0.891/视频 321px、≤767 悬浮视频全宽）+ 截图目检；评估原型存 `web_ui/joystick-scaling-demo.html`（可 A/B 对比旧版行为）。
- fix(trainer): 修复 Trainer「导入模型」422 与「加载到车端」400（docs/issues/007）
  - `services/api.ts`：axios 实例默认 `Content-Type: application/json` 对 FormData 请求会原样发出（经真实 axios + XHR 全链路复现；此前单测整体 mock 了 api 层故零覆盖）→ 后端按 JSON 解析 multipart 体报 422。FormData 请求统一显式 `Content-Type: null`——axios 序列化阶段丢弃该头，由浏览器生成带 boundary 的 multipart（不能手动设 multipart 值，会丢 boundary）。
  - `ModelsList.tsx`「加载到车端」改传相对路径 `` `./models/${m.name}` ``：`/drive/load_model` 的 `_validate_model_path`（#003 安全设计）只收 models/ 内相对路径，列表项 `m.path` 是绝对路径会 400。
  - 回归测试：新增 `services/apiFormData.test.ts`（2 项，断言 FormData 请求置空 Content-Type）与 `ModelsList.test.tsx` 用例（1 项，断言传 `./models/<name>`）；真实链路端到端复现修复前 422 → 修复后 200 入列表。全量 vitest 316 过、`tsc -b` 零错误、`npm run build` 通过，后端 45 过。

## 2026-09-22 (229)

- feat(drive): 接入 Qualcomm QCS6490 NPU 推理（AidLite/QNN240）——`aidlite_linear` 模型类型，AIMO 云转换产物（`*.ctx.bin.aidem` + 同目录 `qnn_model_info.json`）可直接经 Web 端热加载上车，invoke 实测 ~0.8ms（CPU TFLite 3.8ms，5×+）
  - 新增 `donkeycar/parts/npu_pilot.py`（不依赖 TensorFlow）：`AidLite` 解释器（TYPE_QNN240+TYPE_DSP，形状读 `qnn_model_info.json`，锁内 invoke/destroy 防热加载竞态，`_quiet_c` 吞插件 printf 噪声）+ `NpuLinearPilot`（run(uint8 RGB)→(angle,throttle)，`normalize_image` 与 KerasPilot 同源）；aidlite 在 `load()` 惰性导入，原 .venv（无 aidlite）仅构建不加载不报错。
  - `utils.get_model_by_type` 新增 `aidlite_` 前缀分支，在 `import keras` 之前早退返回（车端 python 无 TF 也能跑 NPU 路径）；`aidlite_` 仅支持 linear。
  - `complete.py`：`_full_model_exts` 加 `.aidem`；新增 `_model_type_for_model_file()`，`--model`/磁盘恢复（selected_model.json）且未显式 `--type` 时按扩展名推导解释器（`.tflite`→tflite_linear、`.trt`→tensorrt_linear、`.aidem`→aidlite_linear，与后端映射一致），TRAIN_LOCALIZER/BEHAVIORS 优先级不变；已同步 `~/projects/mycar/manage.py`。
  - 后端 `routers/drive.py _model_type_for_path` 加 `.aidem`→`aidlite_linear`，Web 选 NPU 模型热加载时下发正确 model_type；`routers/trainer.py list_models` 扩展名过滤加 `.aidem`（该接口被 Drive 页用作模型列表，且只扫 models/ 顶层）。
  - 运行环境：车端 NPU 模型必须跑在 `.venv-npu`（本仓库内，python3.12 + --system-site-packages：aidlite 来自系统 dist-packages，补装 prettytable/tornado/docopt/utm/paho-mqtt/simple_pid/pynmea2/gymnasium，`site-packages/donkeydrift-npu.pth` 指向仓库与 gym-donkeycar）。启动：`.venv-npu/bin/python manage.py drive`（cwd ~/projects/mycar）。aidlite 的 .so 是 cpython-312 专用，原 3.11 venv 无法支持。
  - 模型部署：`~/projects/mycar/models/` 顶层（`Sim01_qcs6490_w8a8.qnn240.ctx.bin.aidem` + `qnn_model_info.json`；Drive 页模型列表来自 trainer `/models` 接口，只认 models/ 顶层且按扩展名过滤，故必须平铺）。产物源包在 `~/projects/mycar/Sim01_qcs6490_npu/`（含 `npu_infer.py` 单图/视频/摄像头推理脚本）。
  - AidLux 官方监控固化：`sys-mon`（AidLux 桌面「资源监控」应用后端，Go 采集器含 NPU 占用，`/opt/aidlux/app/sys-mon/`）镜像自带但未注册 systemd。新增 `/etc/systemd/system/sys-mon.service`（修正 ExecStart 路径到 app 目录，Restart=always），`enable --now` 已跑通（127.0.0.1:59090，SPA 200、指标采集日志滚动中）；桌面入口 `http://<板子IP>:8000` → 资源监控。
  - 验证：PilotHolder 热加载链路实跑（加载 0.56s，angle/throttle 与独立脚本逐位一致，二次 load 热切换 + shutdown 正常，run() 含归一化 ~1.06ms）；venv 3.11 回归（模块导入与 pilot 构建不依赖 aidlite）通过。
- fix(drive): 车进程自动切换 NPU 环境 + 去 TF 运行时——修「热加载 aidlite 失败：No module named 'aidlite'」：`donkey drive` 拉起的车进程此前固定用 `sys.executable`（用户从 3.11 venv 启动 → 车进程无 aidlite）。三处联动：
  - `management/base.py` 新增 `_car_python()`：车进程解释器优先用仓库 `.venv-npu/bin/python`（aidlite 唯一所在），`DONKEY_CAR_PYTHON` 环境变量可覆盖，找不到则回退 `sys.executable` 保持原行为；`_build_car_command` 改用它。TUI/Web 等一切经 `donkey drive` 的启动路径均覆盖。
  - `parts/npu_pilot.py` 升级双后端：`AidLite` 基类按 mode 分派——`.aidem`→QNN240/DSP（NPU），新增 `AidLiteTflite`（`.tflite`→aidlite 内建 TFLite/CPU 后端，无需系统 TensorFlow，形状由构造方按 cfg.IMAGE_* 给定）；tflite 后端推理期也走 `_quiet_c` 吞插件噪声。
  - `utils.get_model_by_type` 新增 `_tf_available()` 探测（缓存）：无 TF 运行时下 `tflite_linear` 回退 `NpuLinearPilot + AidLiteTflite`（仍支持 linear），有 TF 时保持原生 `KerasLinear + TfLite` 不变——车进程 3.12 下启动即载 `Sim01.tflite`（selected_model.json）与热加载 `.aidem` 均无 TF 依赖。
  - 验证：venv-npu 下 `tflite_linear`→`AidLite[TFLite/CPU]`，加载 Sim01.tflite 推理正常（run() ~4.5ms，与 report.md CPU 口径一致），NPU 输出逐位不变；3.11 下 `tflite_linear`→`KerasLinear/TfLite` 原路径回归通过；`_car_python()` 默认选 `.venv-npu`、环境变量覆盖生效。

## 2026-09-21 (228)

- feat(arena,drive): 移植 beta 分支独有功能——Pilot Arena 贴合摘要与推理缓存、遥测 numpy 序列化防护（beta 废弃前的选择性集成）
  - 背景：`beta` 分支（2026-09-06 停更）曾与本线双轨合并同批功能的不同实现。经逐文件去重分析（124 个差异文件：52 个双方已一致、56 个大部分为重复实现/品牌分叉/隐私回灌、16 个新增文件），仅移植 Tony 真正缺失的以下内容，其余（品牌改名、副标题小字、旧实现、含真实路径的内容）一律不搬；移植完成后 beta 分支删除废弃。
  - 遥测防护（issue #003 崩溃半，beta `d64f7ece`）：`donkeycar/parts/drive_api_bridge.py` 新增 `_json_safe()` 递归转换 numpy 标量，`_send_json` 经它序列化，遥测发送 try/except 隔离——修全自动模式下 pilot 输出 np.float32 → json.dumps TypeError → 整车进程退出。测试：`test_drive_api_bridge_telemetry.py` +2 例（序列化不抛异常、发送失败不穿透）。
  - Pilot Arena（beta `999ebe6a`）：后端 `web_ui/backend/routers/arena.py` car config mtime 缓存（predict 热路径不再每帧重编译 config.py+myconfig.py，~75ms→~1.7ms）+ `compute_prediction_metrics`/`_series_summary`（MAE/RMSE/bias/max_abs，口径 pilot−user）+ predictions 响应 `summary` 字段；前端 `PilotArenaPage.tsx` 贴合摘要 UI（按 Tony 恒 Apple 现状改写）、`api.ts` Summary 类型、`i18n arena.ts` plotSummary/metric* 中英词条。
  - 测试与设施：`test_arena.py` +5 例、`PilotArenaPage.test.tsx` 新增 4 例（贴合摘要×2 + 帧区间切片×2，Tony 页已有切片功能直接通过）、`test_drift_vision.py` fixture 无 pupil_apriltags 环境修复、`TubEditor.test.tsx` 阈值锚点用例（挂载对齐 `<TubEditor active />`）、`web_ui/backend/tests/integration/`（真实模型集成测试，opt-in `ARENA_INTEGRATION=1`，无模型优雅 skip）、`e2e/pilot-arena.spec.ts` + `playwright.config.ts`（vitest 经 vite.config `exclude e2e/**` 不受影响）。
  - 文档：`docs/issues/001-006` + README、`docs/guide/pilot-arena-handoff.md`、pilot-arena-testing 计划（拷入前逐文件脱敏）；`web-drive-console-user-guide.md`「加载到车」行为描述与代码对齐（持久化 + 带模型重启）；`setup.cfg` url 死链修复（DonkeyDrifter→DonkeyDrift）。
  - 测试：vitest **48 文件 / 305 全绿**（净 +5）、tsc 零错误、build 通过；pytest 后端 **559 + 1 skip**、`tests/` 397（1 条 origin/Tony 既有失败）、telemetry 12 全过；真实模型集成测试本机实跑 1 passed。
  - 注：仅 DD 改动，Firmware 无改动、无需 OTA；合并后 ff deploy-8000 并重建前端部署。
- feat(drive): 选模型改为车端运行期**热加载**，无需重启车端进程（issues/003）——车端常驻 `PilotHolder`（新增 `donkeycar/parts/pilot_holder.py`）在运行期原子替换 KerasPilot；`DriveApiBridge` 消费 `load_model` 消息并回 `model_loaded` ACK；后端 `/drive/load_model` 经 WebSocket 下发并等待 ACK（`DRIVE_MODEL_HOT_LOAD_TIMEOUT` 默认 30s），车端离线/旧版超时回退为「模型已记录，需重启车端后生效」；前端选模型显示「正在加载模型…」→「模型已热加载，可直接推理」，不再走重启状态机。
  - 车端：`complete.py` 无 `--model` 时也注册空的 `PilotHolder` 并接线 `DriveApiBridge(model_loader=...)`；有 `--model` 时启动即载入并保留文件变更自动重载；legacy `.json`（结构+权重分离）与漂移回放仍走原静态路径、不支持热切换。
  - 测试：`donkeycar/tests/test_pilot_holder_hot_load.py` 9 例（原子替换/空容器/失败保留旧模型/ACK/兼容别名）；后端 `test_drive.py` load_model 改为离线回退 + ACK 热加载 + 超时回退三例；前端 `test_drive_page_layout.py` 改为热加载断言。后端 31 例、车端 9 例、前端 334 例全绿。

## 2026-09-20 (227)

- feat(ui)!: 移除座舱(cockpit)/Apple 双象限体系，Apple 成为唯一界面风格——与 find-car v1.6.0、Drifter Console v1.10.0 同款手术；页头「座舱 / Apple」切换器删除，`<html>` 不再挂载 `ui-apple` class，localStorage 键 `donkeydrifter.ui.style` 不再读取（老用户残留键被静默忽略、渲染恒为 Apple，无需任何操作）
  - CSS 拍平（apple 覆写值成为唯一取值）：
    - `web_ui/frontend/src/themes/theme-mus4.css` / `theme-light.css`：`html.theme-*.ui-apple` 变量覆写块的值并入基值定义、覆写块与 SkinSwitcher 样式段删除。
    - `web_ui/frontend/src/themes/apple-deep.css`：151 处 `.ui-apple` 作用域前缀精确去除（保留 `html.theme-*` 前缀维持特异度；加载顺序不变，同特异度后置胜出机制保持）。基础滑杆规则拍平后特异度 (0,3,2)→(0,2,2) 会输给 Tailwind `.space-y-*` 通用子选择器 (0,3,0)，用重复类技巧 `html.theme-mus4.theme-mus4 input[type='range']` 回到原特异度并注释说明（Playwright 前后对比当场抓到的回归，修复后归零）。
  - JS 机制删除：`src/lib/uistyle.ts`（UiStyle/useUiStyle/applyUiStyle/UI_STYLE_STORAGE_KEY 整文件）、`src/components/SkinSwitcher.tsx` 与其测试删除；`src/components/Layout.tsx` 两处切换器用法与 import 移除；`index.html` 启动脚本删 ui.style 分支（theme 分支原样）；`src/main.tsx` 注释同步。
  - 消费方恒 Apple 展开：`TelemetryChart.tsx`/`TubLibrary.tsx`/`CarSettingsPanel.tsx`/`TubEditor.tsx`/`PilotArenaPage.tsx`/`DrifterConsolePage.tsx` 的 useUiStyle 双配色分支删除、恒用 Apple 取值；`ApiStatusBar` 原仅 apple 象限渲染 → 恒渲染。
  - i18n：`src/i18n/messages/common.ts` 中英各删 3 条 uiStyle 文案。
  - 固件 iframe 参数 `&ui=apple` 保留硬编码（车端 v1.10.0 起忽略该参数，无害兼容）。
  - 测试同步：`appleTokens.test.ts` 重写为拍平后 token 断言（净 +1，含「旧键=cockpit 仍渲染 Apple」回归）；`DrifterConsolePage.test.tsx` 座舱用例改写；`SkinSwitcher.test.tsx` 删除（−6）→ **47 文件 / 300 测试全绿**（基线 48/305）；`npx tsc --noEmit` 零错误；`npm run build` 通过（bundle `index-ioH0aZAj.js`）。
  - 等价验证：Playwright 计算样式前后对比（冻结 Date.now + 禁动画）——基线（强制 ui-apple）vs 改后（无 class 机制）dark/light 各 16 元素 × 26 属性 + 40 CSS 变量**全部一致**；旧键=cockpit 场景浏览器级实测渲染恒 Apple（dark/light 均 0 差异）。

## 2026-09-20 (226)

- fix(security): 隐私泄露审计清理——测试真实 Wi-Fi 凭据占位化、私人路径/内网 IP 脱敏、TestSprite 产物取消跟踪
  - 背景：与 Firmware 同步做两仓库 .gitignore / 文档 / 私人文件全面审计（固件侧见 Firmware v1.9.4 条目），清理 DonkeyDrift 侧已入库的私人信息：测试用例里的真实家庭 Wi-Fi SSID/密码、systemd 模板与代码默认值里的本机绝对路径、前端 i18n 占位文案与多份文档中的用户名/内网 IP。
  - 凭据清理：`donkeycar/tests/test_provisioning.py` 的 `WIFI|newhome_iot|wxl922922` 解析用例改占位 `TestSSID`/`testpass123`（与第 20 条「测试一律用占位凭据」对齐）。
  - 代码与默认值脱敏：
    - `donkeycar/launcher/donkeydrifter-launcher.service` 改为 `<user>` 占位部署模板（本机实际 unit 在 `~/.config/systemd/user/`，不受影响）；
    - `donkeycar/launcher/server.py` mycar 回退搜索路径 `/home/dkc/projects/mycar` → `Path.home() / "projects" / "mycar"`（本机行为完全等价）；
    - `donkeycar/management/base.py` 三处 `--path` 死默认值（指向本机已不存在的 `/home/dkc/projects/donkeycar/web_ui`）→ `./web_ui`（与 README 用法一致）；
    - `web_ui/backend/simcollect_engine.py` 默认采集脚本路径 → `os.path.expanduser("~/projects/mycar/collect_sim_mac.sh")`；
    - `donkeycar/launcher/terminal.py`、`dc_discovery.py`、`kimi_web.py`、`donkeycar/parts/provisioning.py`、`donkeycar/templates/myconfig.py` 注释/docstring 中的用户名与内网 IP 示例中性化。
  - 前端：`web_ui/frontend/src/i18n/messages/common.ts`、`tubnav.ts` 共 4 条路径占位文案 `/home/dkc/projects/mycar` → `~/projects/mycar`；`web_ui/frontend/.gitignore` 补 `testsprite_tests/tmp/`。
  - 取消跟踪：`web_ui/frontend/testsprite_tests/tmp/` 下 6 个 TestSprite 运行产物（含本机路径的 config.json / raw_report.md / test_results.json 等）`git rm --cached`（本地保留）。
  - 文档脱敏：9 份 docs（arch/Rfc/guide/plan/superpowers/valid）中的 `/home/dkc` → `/home/user`、`C:/Users/cross` → `C:/Users/<user>`。
  - 测试同步：`tests/test_launcher_service_unit.py`（断言跟随模板占位）、`tests/test_launcher_dsh_web.py` 与 `tests/test_launcher_kimi_web.py`（fixture 路径 `/home/testuser/`，其中 `test_reuses_live_instance_without_spawning` 的 cwd 改用 `tmp_path`——原用例隐式依赖本机 `/home/dkc/projects` 真实存在）、`web_ui/backend/tests/test_simcollect.py`、`web_ui/frontend/src/components/drive/SimCollectCard.test.tsx`、`donkeycar/tests/test_dc_discovery.py`（fixture IP `192.168.3.123`）。pytest 全量 958 通过（`tests/test_build_drift_clip.py::test_backslash_tub_path_default_out_name` 为 origin/Tony 既有失败，与本改动无关——还原 base.py 后仍失败，反斜杠路径在 POSIX 下的 stem 提取问题）；web_ui 后端 554 项、SimCollectCard vitest 5 项通过。

## 2026-09-20 (225)

- fix(findcar): Find DKC 主机心跳加 DNS 抖动韧性——修复「主机在线、Find DKC 却搜不到」（根因：本机 DNS 解析连续故障时心跳全丢）
  - 背景：2026-09-20 19:34–19:56 本机 systemd-resolved 对 `find-dkc.pages.dev` 的解析连续失败约 25 分钟（`socket.gaierror: [Errno -3] Temporary failure in name resolution`，journal 实测 15 次失败），同期 ESP32 心跳正常（网络通、只有本机 DNS 坏）；心跳 150s 一跳全部落空、超过网页 5.5 分钟在线窗口，Find DKC 显示主机离线。旧代码 `report_once` 无重试无兜底，launcher 循环失败后照样睡满 150s，DNS 一抖就丢跳。
  - `donkeycar/findcar.py`：
    - `report_once` 在线心跳对 DNS 失败有韧性：系统 DNS 失败（`_is_dns_failure` 沿 `URLError.reason`/`__cause__`/`__context__` 链识别 `socket.gaierror`）→ 隔 `DNS_RETRY_DELAY_SECONDS`(3s) 快重试一次 → 仍失败走 **DoH 兜底**：`_resolve_via_doh` 按 IP 直连阿里公共 DNS（`223.5.5.5`/`223.6.6.6`，`/resolve` dns-json，证书含 IP SAN；Cloudflare 1.1.1.1/1.0.0.1 本机实测超时不可用）解析 A 记录 → `_PinnedHTTPSConnection`（`http.client.HTTPSConnection` 子类：TCP 拨 IP、TLS SNI 与 `Host` 头保持原域名，Cloudflare anycast 按 SNI 路由）直连完成 POST。下线标记（state=offline）保持尽力而为单发，不在退出路径上拖延关停。
    - 新增常量 `RETRY_INTERVAL_SECONDS`(30)、`USER_AGENT`（原内联 UA 提取共用）；全程纯标准库，兜底任何失败只记日志返回 False。
    - DoH + 直连路径已在真实网络端到端实测：DoH 解析出 `172.66.44.129`、直连 IP POST `/report` 成功、`/devices` 确认心跳落库。
  - `donkeycar/launcher/server.py`：`_findcar_report_once` 返回上报成败（未配置返回 None 不算失败）；`_findcar_reporter_loop` 上报失败时按 `min(RETRY_INTERVAL_SECONDS, 配置间隔)`（30s）快速补跳，恢复后回到正常间隔——故障恢复后半分钟内重新上线，不再干等 150s。
  - 测试同步：`tests/test_findcar.py` 净增 5 条（`_is_dns_failure` 链识别、快重试成功不走 DoH、DoH 兜底直连成功（断言 SNI/Host/IP/path）、全兜底失败返回 False 不抛异常、offline 单发不重试）；`tests/test_launcher_findcar.py` 净增 3 条（成败标志透传、失败 30s 补跳后恢复 300s、未配置 None 保持正常间隔）→ 两文件 38 全过；全量套件除 `test_build_drift_clip.py::test_backslash_tub_path_default_out_name`（origin/Tony 上既有失败，与本改动无关，已实测确认）外通过。
  - 注：仅 launcher 常驻服务（:8090）改动，无前端/Firmware 变更，无需 npm build、无需 OTA；合并后 ff `deploy-8000` 并重启 `donkeydrifter-launcher.service` 部署。

## 2026-09-18 (224)

- feat(web-ui): Apple 象限深化——灰阶分层、语义色双轨、聚焦环、44pt 命中区、降级媒体特性与最小可用加载/错误态
  - 背景：DD 的 Apple 象限此前只是 `html.theme-*.ui-apple` 的纯变量重映射 + 切换器少量规则，控件级可用性未收口。先做只读审计（89 张截图 + 31 条量化缺陷），再按工作区统一的《Apple 深化规格 v1》逐项落地。**座舱象限（不带 `ui-apple`）像素级冻结**：全部新增样式集中在 `src/themes/apple-deep.css`（71 条规则，除 @keyframes 百分位外每条都含 `.ui-apple`）+ 两个 theme 文件的 `ui-apple` token 块内，theme 共享规则体零改动（仅加一行说明注释）。
  - `src/themes/apple-deep.css`（新增，总入口，`main.tsx` 引入）：
    - **灰阶层级重映射**：`.text-zinc-500 → ink3`、`.text-zinc-600 → ink4` 只在 apple 作用域生效。ink3 深色 .45→**.62**（2.42 → 6.76:1）、浅色 .48→**.72**（1.93 → 4.53:1）；ink4 深 .32→**.52**（2.42 → 4.93）、浅 .36→**.62**（1.93 → 3.62）。全站可见文本对比度失败 **816/1482 → 130/1482（−84%）**，剩余 130 条为刻意保留的纯 meta（版本号、文件大小、时间戳，与 FDC/DC 同档）与「白字叠 Apple 系统红/蓝填充」的取舍。
    - **语义色双轨**：新增 `--ok-text/--warn-text/--bad-text`（深 `#30d158/#ff9f0a/#ff453a`、浅 `#1a7f37/#c93400/#d70015`）只用于文字，点/条/描边等填充继续用 `--ok/--warn/--bad`。`TelemetryChart.tsx` 新增 `textVar`：图例文字走 text 变体、曲线仍用填充色。实测角度读数 2.04→4.66、标定提示 2.20→5.28、图例 2.02/3.26→4.85/4.94。
    - **全局 `:focus-visible`**：原 9 种写法（含「与 hairline 同像素的 1px 环」「`outline:none`」「UA 默认 `rgb(16,16,16) auto 1px`」）统一为 `outline:3px solid var(--accent)`（浅 `#0066cc` 5.11:1 / 深 `#2997ff` 6.96:1），不透明的 3px 环，且不改元素填充色。
    - **材质与前景匹配**：新增 `dd-overlay`（浮层自建 `rgba(0,0,0,.45)+blur(12px)` 材质、层内文字用亮色 vibrancy，不再继承主题灰阶）与 `dd-media`（视频/图像井底）。修掉 `/drive` 浅色下遥测覆盖层标题 **1.25:1**（浅色 ink 叠在 canvas 自绘的固定深底上，实测文字与底只差 8/255）→ 12.6:1；FPS 徽标 1.09 → 12.6。
    - **可选取性**：`html,body,#root{user-select:none}` 下输入框三击无选区、IP/路径/报错全不可复制 → `input/textarea/[contenteditable]` 与 `.font-mono`、code/pre、日志、`[data-selectable]` 放开为 `text`（座舱保持 none）。
    - **命中区 ≥44×44**：`::after` 不可见命中区（另有 `dd-hit-v`/`dd-hit-h` 两个按轴扩展的辅助类），交叉验证用视口内 44 盒四角 `elementFromPoint`。静态度量 876 个交互元素：**832 → 140 不达标**；点名项时间轴 862×8→862×44、Tub 滑杆 1198×24→1198×44、「展开控制器参数」84×16→84×44、模型行图标 22×22→22×44、W1–W5 18×36→18×44、顶栏图标 32×32→32×44、导航链高 20→44。曲线勾选按「只在非冲突轴扩展」只做横向（图例是 flex-wrap 行，44 高会跨行吞点击，实测点 A 行触发 B 行）。
    - **降级媒体特性**：`prefers-reduced-transparency`（6 个 `backdrop-filter` 面 → 全部 `none` + 退实色）、`prefers-reduced-motion`（0.2/0.3s → 1e-05s、循环动画 iteration 1）、`prefers-contrast: more`（ink3 → .85、半透明面退实色）。原 CDP 实测这三个信号零变化。
    - **吸顶页头材质**（`Layout.tsx` 加 `dd-header` 类 + `is-scrolled`，`scrollY > 2` 才浮现 hairline）：深色 `rgba(28,28,30,.72)`、浅色 `rgba(245,245,247,.72)` + `saturate(180%) blur(20px)`，与 FDC `html[data-ui="apple"] .headerRow` 同一套语言（原 DD 页头是不透明 `bg-zinc-950`，三端页头材质不统一）。实测：apple 深色顶部底边 `rgba(0,0,0,0)` → 滚动后 `rgba(255,255,255,.16)`；座舱象限页头计算值逐值不变（`#101318`、无 blur）。
    - **其它**：浮层 elevation 恢复（`--shadow-lg/xl` 由 none → 浅 `0 8px 30px rgba(0,0,0,.12)` / 深 `…,.5`）；发丝线由 6 档收敛为 2 档（弱档 .10/.08、分隔线 .16/.29，`.divide-*` 走 separator）；`--ease-apple` 从「只被引用 1 次」到全站（`.32,.72,0,1`；过渡 100/200/300ms 三档，`transition:all` ×36 改显式属性表）；禁用态 `opacity:.5`（标签 1.46–1.94:1）→ `.85` + `saturate(.5)`（停止 1.77→2.90、OTA 1.94→3.43）；遮罩补 blur（深 .5 / 浅 .32）；CJK 行高触底（16px/16px）→ ≥1.3、12px 中文去掉 +0.6px 正字距、mono 栈统一 `ui-monospace…`、顶栏控件字体栈统一；FAB 去掉挂在实底上的 no-op `blur(4px)`；圆角/gap 离群值收敛（`0 6px 6px 0` → 10px、6px → 8px）；safe-area（`viewport-fit=cover` + `env(safe-area-inset-*)`）。
  - `src/lib/apiHealth.ts` + `src/components/ApiStatusBar.tsx`（新增，仅 apple 象限渲染）：给既有 axios 实例挂**旁路观测**拦截器（请求/响应原样透传、失败不回显后端原文），据此渲染统一加载骨架与可关闭可重试的错误条——补上「6 个数据端点全部失败时页面零提示、零加载态」的缺口。`retryApiRequests()` 只清标记并重载当前页，不重放请求、不臆造数据。
    - **误报防线**（本轮冒烟测试实测踩到后补）：只有「加载数据失败」才算失败——只认 **GET**（POST 等动作类请求的就地错误处理已存在，且「无相机/未配置」类 4xx 是预期状态：实测 `POST /api/drive/webrtc/session` 在无相机环境恒 400，若算失败会让正常使用中常挂一条红条），且只认**网络错误或 5xx**（GET 的 4xx 通常是「尚未配置」而非「服务不可用」）；任一请求成功即清掉标记（瞬时失败不长期挂红）。为此 `ApiStatusBar.test.tsx` 由 5 条扩到 8 条（POST 4xx 不触发 / GET 4xx 不触发而 5xx 触发 / 成功即清）。
  - `index.html`：`viewport-fit=cover`；首屏 `lang` 跟随存储/浏览器语言（原 zh 模式写死 `en`，读屏念错、CJK 字体回退选错）。
  - `i18n`：主题/语言切换钮的 `aria-label` 由中文写死改为词条；`ModelsList` 的模型行 4 个图标按钮补 `aria-label`。
  - 测试同步：`src/themes/appleTokens.test.ts`（新增 12 条：apple 象限 token 值与规格一致、语义色文字/填充两套值、座舱象限 token 未被改动——冻结守卫）+ `components/ApiStatusBar.test.tsx`（新增 8 条）→ **48 文件 / 305 测试全绿**（原 285）；`npx tsc -b --noEmit` 零错误；`npm run build` 通过。
  - 过程记录：第一版曾把 `zinc-500→ink3` 写进 theme 共享规则体，座舱实测被改（`107,125,144 → 143,161,181`），已回滚并只在 apple 作用域生效，另加守卫测试防回归。

## 2026-09-18 (223)

- fix(launcher): 打开 DSH 入口 token 复用校验 + 占位实例自愈——修复「点击打开 DSH 落 dsh web authentication required 401 页」
  - 背景：用户在 Donkey 菜单页点「DeepSeek Harness」后浏览器落到 dsh 的 401 文案页（`dsh web authentication required; reopen the URL printed by dsh web.`）。排查实证：launcher 返回的新鲜带 token 入口在本机 curl 全程 303→200 正常；dsh 的 launchToken 按进程生成、只出现在启动 banner，进程原地重启（插件安装会话自动升级 exec，pid 不变）后旧 token 即作废，而 launcher 两处复用路径分不出这种状态，会把失效 token URL 发给浏览器。
  - `donkeycar/launcher/dsh_web.py`：
    - `_live_spawned_url` 复用前校验 token：新增 `_validate_entry_url`（登记入口改写回环、`_probe_token_entry` 看首响应，200/303 才复用）；`_SPAWNED` 带 url 条目 token 失效时弃用登记继续走固定端口探测/冷启动，不再把失效 token 交给浏览器（`_probe_root` 的 401 存活判定分不出进程原地重启）。
    - 占位实例自愈：固定端口被 token 未知的存活 dsh 占用（自动升级后自我重启的新进程/旧 launcher 孤儿）时，原行为是冷启动永远 EADDRINUSE、只报「请手动关闭该实例」——新增 `_kill_dsh_port_squatter`（`ss -tlnp` 解析监听 pid → `/proc/<pid>/cmdline` 确认是 dsh 才 SIGTERM，非 dsh 进程一律不碰 → 轮询 ≤5s 等端口释放）+ 释放后重试一次冷启动拿全新 token；配套 `_dsh_port_listener_pid`/`_is_dsh_process` 两个判定与 `_register_spawn_success`（两处冷启动成功路径的登记/落盘/新会话标记统一收口）。
  - 测试同步：`tests/test_launcher_dsh_web.py` 81 全过（净增 9：登记 token 失效弃用转冷启动、复用前回环校验断言、占位杀后重试成功、ss 输出解析、cmdline 判定、非 dsh 不杀、端口不释放超时等；新增 autouse fixture 默认钉死 `_kill_dsh_port_squatter` 防测试误杀本机真实 dsh——首跑曾误杀一次，已补隔离）；launcher 相关 4 文件 122 全过。
  - 注：仅 launcher（:8090）改动，无前端/Firmware 变更，无需 npm build、无需 OTA；合并后 ff deploy-8000 并重启 `donkeydrifter-launcher.service` 部署。
- fix(launcher): 打开 DSH 入口 host 跟随客户端请求 Host——修复「笔记本点打开 DSH 仍落 dsh web authentication required 401 页」（第二轮，真根因：笔记本对 mDNS 名 `tony007.local` 的解析不到本机）
  - 背景：上一轮（token 复用校验 + 占位自愈，PR #435）部署后用户复测仍 401。决定性证据：journal 显示 launcher 两次正常返回有效 token URL（本机 curl 303→cookie→200 实测正常），但 `/proc/net/nf_conntrack` 里笔记本（192.168.3.14）→ dsh 端口 58641 的记录为零——笔记本浏览器从未把包发到本机 dsh：`tony007.local` 在笔记本上没解析到本机（hosts/代理/回环劫持所致），401 来自另一台 dsh（疑似笔记本自己回环上的实例）。笔记本访问 :8090 菜单页是通的，即「打开菜单页用的地址」已被证明可达——入口 host 跟随它即可根治。
  - `donkeycar/launcher/dsh_web.py`：新增 `_entry_url_for_client(url, host_header)` + `_strip_host_port`——Host 属于本机（局域网 IP / mDNS 主机名 / 回环，含 `[::1]` 方括号）时把入口 URL 的 netloc 换成该 host（端口/路径/`?token=` 全保留），不认识的 Host 原样返回（防 token 随改写泄给未知主机）；模块 docstring 补该机制说明。
  - `donkeycar/launcher/server.py`：新增 `_client_host_header(headers, client_address)`——DD 后端转发带的 `X-Forwarded-Host` 仅回环直连采信（远端客户端可伪造 XFH，采信会泄 token），其余用 Host 头；`_handle_launch_dsh` 成功时用它把返回 URL 改写成客户端可达入口。
  - `web_ui/backend/routers/launch.py`：`_forward_launch` 把客户端原始 Host 以 `X-Forwarded-Host` 传给 launcher（`_post_to_launcher` 新增 `forwarded_host` 参数）——否则经 DD 顶栏路径转发后 launcher 只看到回环 Host，会产出 127.0.0.1 入口害惨远端浏览器。
  - 测试同步：`tests/test_launcher_dsh_web.py` 97 全过（净增 16：`_entry_url_for_client` 各分支含 IPv6/无端口/未知域/未知 IP/缺省 Host、`_strip_host_port`、`_client_host_header` 三态、端点 Host 与 XFH 跟随、未知 Host 不改写；`_post` 支持自定义请求头；`test_endpoint_ok_with_cors_header` 期望值随新行为改为回环改写）；`web_ui/backend/tests/test_launch.py` 10 全过（净增 2：XFH 头断言、转发传递原始 Host；既有 mock 补 `forwarded_host` 参数）；launcher 全系列 152、后端 554 全过。
  - 注：仅 launcher + DD 后端转发层改动，无前端/Firmware 变更，无需 npm build、无需 OTA；合并后 ff deploy-8000 并重启 `donkeydrifter-launcher.service` 部署（DD web :8000 当前未运行，launch.py 改动随下次启动生效）。

## 2026-09-16 (222)

- chore(repo): 将 `docs/architecture-guide.html` 移出 git 跟踪（本机保留，不改写历史）
  - 背景：该 HTML 是写给本机看的架构科普页（配套 Firmware 侧同名文件），属本机资料，用户要求不再入库。
  - `git rm --cached docs/architecture-guide.html`：仅从索引移除，本地文件保留；`.gitignore` 新增 `docs/architecture-guide.html` 条目防再次误入库。历史提交中原样保留旧版本（不改写历史），此后该文件不再被跟踪。
  - Firmware 侧 `MUS4_FW/docs/architecture-guide.html` 同口径移除（见 Firmware 当日条目）。
  - 测试同步：纯仓库维护改动，无代码/测试变更，无需本机部署。

## 2026-09-15 (221)

- feat(web-ui): 三端「座舱 / Apple」切换器统一为同一规格；FAB 帮助改单击直达；全站视觉审查修复 16 项
  - 背景：用户反馈 DD/DC/FDC 三端的 UI 风格切换按键样式完全不一样，且 DD 右下角小圆点两级展开「点问号没反应」。本次定《统一切换器规格 v1》三端落地同一几何与象限配色（配套 Firmware v1.9.2、find-car v1.2.0 同口径）。
  - 切换器：`SkinSwitcher.tsx` + `themes/theme-mus4.css`/`theme-light.css`——几何统一 28px 轨道（2px padding/gap）/24px 段/12px·font-600/999px 圆角；座舱象限激活段 = accent 填充（bg-cyan-500 语义类吃主题 remap）；Apple 象限 = iOS 填充灰轨道 + 浮起滑块（新增 `--segment-track`/`--segment-thumb-shadow` 变量，dark 滑块 #636366）+ 非激活 hover 字色反馈（原 Apple 象限 hover 被覆写压制零反馈）+ focus-visible 2px 描边。Layout 顶栏与移动端菜单两实例同生效。
  - FAB 直达：`FabActions.tsx` 删两级展开（18px 小圆点、飞出 ? 球、document 点击收起监听全移除），改为单个 46px 圆形「?」按钮单击直接打开快捷键弹窗（语言入口早已迁顶栏，簇内只剩帮助一个动作）；弹窗补 Esc 关闭；组件注释注明与 ESP32 FAB 簇的刻意分歧。
  - 视觉审查修复（三端 playwright 截图走查发现，修后均截图复验）：
    - Drive 移动端响应式：`DriftCard` 相机表单窄屏单列堆叠 + 模式按钮行 flex-wrap；`SimCollectCard` 高级参数 `grid-cols-1 sm:2 lg:4`（原 390px 下标签逐字竖排、输入框压成 30px、按钮竖排药丸）。
    - `DrifterConsolePage`：Console 离线扫描加 9s 前端超时（`services/api.ts discoverConnectorConsoles`）+ 失败态引导手动输入 IP（新增 i18n `console.scanFailed` 中英）；「正在扫描局域网…」同屏三处重复去重为一处。
    - `ConsoleControls`：OTA 弹窗补 Esc 关闭（上传中拦截）；上传按钮 `disabled` 补 `!ip`——Console 离线时不再可点刷写。
    - `HarnessPanel` 浅色象限死深灰块与副标题对比度：次级文字 zinc-500→zinc-400（6 处）；主题 css 新增 `bg-zinc-900/40 → --surface-a35`、`divide-zinc-800 → --line-soft` remap（tub 列表浅色下发黑分隔线同愈）。
    - `SectionCardTitle` 副标题截断补 `title` 悬浮全文；`Layout` 版本号与 ≡Donkey 链接组加间距；`PilotArenaPage` 区间滑杆容器底色改吃主题 remap（浅色下起始帧/结束帧标签可读）、Import Model 按钮 nowrap 防英文折行、删「播放 17ms / 推理目标 250ms / 并发 1」性能小字（用户要求删无意义小字）；`CarConnectorButton` 齿轮图标改 Plug（原易被误认为设置）；`TubLibrary` 播放按钮加 max-w-[200px]（原独占整行失衡）；`SidePanel` 触发边条移动端隐藏（hidden lg:flex）。
  - 测试同步：vitest **285/285**（基线 282，净增 3：FAB 单击打开/无小圆点残留/Esc 关闭；CarConnectorButton 图标断言与 ConsoleControls Esc 用例同步）；`tsc -b --noEmit` 零错误；`npm run build` 通过。
  - 注：纯前端改动（无后端 Python 变更）；合并后按流程 ff deploy-8000 重建 dist 部署本机 8000 实例。

## 2026-09-13 (220)

- fix(findcar): 主机心跳从 DD Web 后端迁到常驻 launcher——修复「主机在线但 Find DKC 找不到」（DD Web 按需启动，不开网页主机就从找车页消失）
  - 根因：type=dd 上报挂在 `web_ui/backend` lifespan 上（:8000 起才上报）；开机后只有 launcher（:8090，systemd enabled 常驻）在跑时无任何心跳，KV 记录 15 分钟过期后主机整行消失。
  - 新增 `donkeycar/findcar.py`（纯标准库上报核心，供 launcher import）：`FindCarConfig` 改 dataclass（launcher 模块约定无第三方依赖）、`load_config()`（与 web 后端共用 `~/.donkeycar_findcar.json`，兼容旧 token 字段）、`build_payload(port, state)`（**端口改动态参数**，取代 `DRIVE_WEB_PORT` 环境变量）、`report_once()` / `report_offline()` 原样迁入（浏览器 UA 伪装、3s 短超时下线标记）。
  - `donkeycar/launcher/server.py`：新增 `_findcar_reporter_loop()` / `_start_findcar_reporter()`（照 `_start_hostip_reporter` daemon 线程模式，启动即报一次、随后按配置间隔周期上报，**每轮重读配置**——网页 `/api/findcar/config` 改开关/地址/间隔无需重启 launcher 即生效）；每跳端口动态取值——`find_live_instance()` 存活时报其 `backend_port`（点 IP 直达 DD 控制台），否则报 launcher 自身端口（点 IP 落到菜单页可一键打开 DD）；`run_server()` 接管 SIGTERM（systemd stop / 关机）转 KeyboardInterrupt 走统一退出路径，finally 补发 `state=offline`——语义升级为「主机关机即离线」。
  - 瘦身 `web_ui/backend`：`main.py` lifespan 摘掉 `findcar.start_heartbeat()`/`stop_heartbeat()`（web 后端不再上报，避免与 launcher 双写同一条 KV 记录）；`findcar.py` 只留配置读写（pydantic `FindCarConfig` + `load_config`/`save_config`，`/api/findcar/config` 接口行为不变）。
  - KV 写入量不变（dd 576/天 + esp32 288/天 ≈ 864 < 免费层 1000）；取舍：脱离 launcher 单独 `donkey web` 运行的场景不再上报主机（本机 launcher 为 systemd 常驻，无此场景）。
  - 测试同步：新增 `tests/test_findcar.py`（16 例：配置容错/token 兼容/payload 动态端口/report_once 请求契约含 UA/下线标记/型号与系统探测）与 `tests/test_launcher_findcar.py`（8 例：存活实例端口选取/回退 launcher 端口/未配置不上报/循环周期与容错/下线标记/SIGTERM 处理器/run_server 接线）；`web_ui/backend/tests/test_findcar.py` 收窄为配置 API 7 例（新增 lifespan 不再挂心跳的回归断言）。**后端 552 全过；tests/ 365 过、1 红为 origin/Tony 既有失败**（`test_build_drift_clip.py` Windows 反斜杠路径，stash 验证与本次无关，未动）。
  - 真机冒烟：worktree 代码直接调 `_findcar_report_once(8090)`，云端 `GET /devices` 实测出现 `TONY007`（type=dd / 192.168.3.62:8090 / ADL-N / Ubuntu 26.04 LTS / online=true）。
  - 注：仅 DD 改动，Firmware 无改动、无需 OTA；`cloudflare/find-car/README.md`（非 git）协议与心跳节奏段落同步为 launcher 口径。

## 2026-09-12 (219)

- feat(launcher): 上位机终端页支持 `?theme=&ui=` 四象限配色——跟随 DC 页面主题，缺省保持历史深色
  - 背景：DC（Drifter Console）Serial 终端 iframe 固定黑色，浅色/Apple 主题下突兀；配套 Firmware v1.9.1（DC 页 `terminalUrl()` 拼参，同日本仓库 CHANGELOG v1.9.1 条目）。
  - `donkeycar/launcher/terminal_static/terminal.html`：解析 `?theme=light|dark&ui=cockpit|apple`，四象限调色板驱动页面背景/遮罩/xterm 主题——cockpit-dark（缺省，`#101318`/`#e8edf2`/`#5cc8ff` 逐值保留）、cockpit-light（`#f4f7f5`/`#1a2330`/`#0c9bd6`）、apple-dark（`#000`/`#f5f5f7`/`#2997ff`）、apple-light（`#f5f5f7`/`#1d1d1f`/`#0066cc`）；launcher 菜单直开终端不带参数时外观完全不变。
  - 生效路径：launcher 每次请求实时读盘（`server.py`「便于前端迭代免重启」），deploy-8000 ff 后即生效，无需重启 launcher。
  - 测试同步：`donkeycar/tests/test_launcher_terminal.py` 新增 `test_terminal_page_supports_theme_params`（真实 ThreadingHTTPServer 拉 `/terminal`，断言四象限调色板、参数解析与历史默认逐值保留）；23 全过。

## 2026-09-12 (218)

- feat(drift): 俯拍漂移控制系统收尾合入 Tony——`feat/overhead-drift-control`（68 提交，含 `docs/rfc-overhead-drift-control` 全部 22 提交）集成合并
  - 功能内容（详见 (171)(172)(173) 历史条目）：AprilTag 顶视位姿检测 → β 估计 → 级联 PID + 油门脉冲 → ws 下发车控的漂移自动控制整链；漂移会话状态机、相机帧时戳同步录制、WebRTC/MJPEG 双链路相机、DriftCard 前端面板、`measure_loop_latency`/`analyze_throttle_pulses`/`calibrate_field_homography`/`build_drift_clip` 脚本链、RFC/实操/交接四份文档。人工控制始终走 RC 遥控器，笔记本只接管、随时可夺回。
  - 合并冲突解决（5 文件，基点为 Tony `fb853f13`）：
    - `web_ui/backend/main.py`：import 与路由注册取并集（Tony 的 findcar/ai-config/harness + feat 的 drift）；feat 的 `@app.on_event` 漂移钩子**改写进 lifespan**——Starlette 1.x 在自定义 lifespan 存在时 on_event 静默不触发（findcar 心跳同款教训，issue #404 注释已载），启动装 `install_drive_hooks()`、关停 `stop_camera_loop()` 释放 DirectShow 句柄，`atexit` 兜底保留。
    - `web_ui/frontend/src/components/TubEditor.tsx`：快捷键门控采用 feat 的 `active` prop 方案（#178 TM 已并入 Flow 大页面，section 在视口内才响应全局快捷键），取代 Tony 侧 #135 保活时代的 `pathname==='/'` 判断（ Flow 架构下 '/' 恒真已失效）；保留 Tony 的 `useUiStyle()` 图表配色订阅（#429 双风格）。
    - `web_ui/backend/requirements.txt`：保留 Tony 的 `httpx2`/`zeroconf`/`packaging`，新增 feat 的 `pupil-apriltags`；feat 侧的 `httpx` 未采纳（全库无 `import httpx`，且 `httpx2` 包不提供 `httpx` 模块、Tony 代码亦不引用）。
    - `.gitignore`：并集——Tony 防泄露凭据块 + feat 的 `latency_report.json`。
    - `CHANGELOG.md`：Tony 条目 (165)–(217) 在前，feat 三条 (171)(172)(173) 保留原编号接其后——与 Tony 既有 (171)(172)(173) 撞号属并行分支各自计数的文档痕迹，日期为权威顺序。
  - 架构对齐说明：Tony 已含 #178（TM 并入 Flow 大页面、App 路由 `*` → FlowPage），feat 在其上补了 `active` 逐级下传（FlowPage → TubManagerPage → TubLibrary/TubEditor），合并后 TM 段内快捷键按视口可见性门控；feat 的 FlowPage/TubManagerPage 改动与 Tony 同构、自动合并无冲突。
  - 验证：`python -c "import main"` 通过（123 路由，drift 链路 import 全通）；后端 `pytest tests/` **574 全过**；前端 vitest **46 文件 282 全过**（含 feat 带入的 `DriftCard.test.tsx` 16 例）、`tsc -b` 零错误、`npm run build` 通过；`pupil-apriltags` 已补装本机 donkey env（feat 新依赖，requirements.txt 已载）。
  - 顺带修复 Tony 既有红测试（#127 遗留，非本次合并引入）：`donkeycar/tests/test_web_command.py`（5 例）与 `test_drive_command.py`（2 例）自 #127/#135 后一直红——① 未 mock `find_live_instance`，本机常驻 8000 在线实例使 `Web.run` 走复用路径直接返回（DID NOT RAISE SystemExit），且 `write_instance` 有覆盖真实 `~/.donkeycar/webui.json` 风险；② `monkeypatch.setattr` 已删除的 `_DRIVE_PID_FILE` 直接 AttributeError；③ 全部用例按旧默认（dev 模式）编写，#135 默认改生产模式后前端不再起 Vite 进程。修复：两文件各加 autouse fixture 隔离实例登记与车进程 PID 记录（含 `_kill_previous_drive_processes`/`write_drive_pids`/`remove_drive_pid_file`，防误杀真实 `manage.py drive`），删除两处失效 `_DRIVE_PID_FILE` 引用，7 个用例显式加 `--dev` 恢复其编写时的执行环境，1 处等待断言随 #127「登记前先等后端就绪」更新为 `[8000, 5188]`。修复后 18 例全过、真实登记文件零改动。
  - 注：仅 DD 改动，Firmware 无改动、无需 OTA；合并后按流程部署本机 8000 实例。分支 `docs/rfc-overhead-drift-control` 全部提交已含于 feat 分支，随本次一并购入、无需单独 PR。

## 2026-09-11 (217)

- feat(web-ui): 全站新增「座舱 / Apple」双 UI 风格切换——Apple 风为新默认，座舱风逐值保留可随时切回；删除无意义说明小字
  - 背景：用户要求按 Apple 设计语言重设计 DD 界面（高级感），同时完整保留现有座舱风并提供切换入口；历史上曾有 `SkinSwitcher`（aa48b7ae）后被统一视觉移除，本次按新架构复活。
  - 主题地基（变量化）：`src/themes/theme-mus4.css`、`src/themes/theme-light.css` 从「逐类名覆盖 Tailwind 工具类 + 硬编码 hex」改造为「变量驱动」——顶部各定义 114/116 个语义变量（`--canvas/--surface/--ink/--hairline/--accent/--ok/--warn/--bad`、`--r-*`、`--w-*`、`--tracking-title` 等），全部覆盖规则改引 `var(--*)`；新增 `html.theme-mus4.ui-apple` / `html.theme-light.ui-apple` 纯变量覆写块（Apple token：accent `#2997ff`/`#0066cc`、canvas `#000`/`#f5f5f7`、surface `#1c1c1e`/`#fff`、iOS system 状态色、卡片去渐变去投影只留 hairline、圆角卡片 18/控件 10/胶囊 9999）。座舱象限（无 `ui-apple` class）计算样式经「变量递归解析回字面值逐条对比」脚本验证与旧版一致。
  - 风格机制：新建 `src/lib/uistyle.ts`（`<html>` `ui-apple` class + localStorage `donkeydrifter.ui.style`（默认 apple）+ `donkeydrifter:ui-style-changed` CustomEvent 广播，`useSyncExternalStore` 写法与 `lib/theme.ts` 一致）；`index.html` 防闪烁脚本同步解析 style；删除遗留死代码 `src/hooks/useTheme.ts`。
  - 切换器：新建 `src/components/SkinSwitcher.tsx`（座舱 / Apple 分段控件，i18n `common.uiStyle.*`，Apple 象限呈 iOS 分段观感），进 `Layout.tsx` 桌面顶栏右侧控制组与移动端折叠菜单。
  - 顶栏治理：`Layout.tsx` 高级工具入口（Kimi Code Web / ZCode / DeepSeek Harness / FindCar）收进「⋯」溢出菜单（点外/Esc/切路由收起），Donkey/DrifterConsole 入口在 lg 档（1024–1279px）也收进溢出菜单、≥xl 回到主导航；GitHub/版本号移到标题旁全宽度显示；间距收紧。顶栏 min-content 从 1554px 降到 ~1000px，1440/1280/1024 三档实测零横向溢出（旧版 1440 即溢出 114px）。
  - 组件与反馈：`EnterButtons.tsx` 3 处 `alert()` 改为页面内 inline 错误 banner（`role="alert"`、可关闭）；`Empty.tsx` 空状态重做（图标 + 标题 + 一句引导）；`SectionCardTitle.tsx` 副标题从 hover 展开改常驻 Footnote（13px `--ink2`，移动端可达），删除 marquee 动效与 `subtitleMarquee` prop；`FabActions.tsx` 等组件删除发光 glow 与 isLight 三元选色；域内 JS 硬编码色约 70 处清零（全部走语义变量）。
  - 页面清扫：8 个页面 + drive/、trainer/、TubEditor/TubLibrary 的 arbitrary-value 颜色、阴影三元全部语义化；canvas/图表配色（TelemetryChart、TubEditor、PilotArena、TubLibrary）订阅 `useUiStyle()`，风格切换时重取 CSS 变量配色；原生 select/input 视觉对齐 ui/Input 配方。
  - 内嵌契约对接固件 v1.9.0：`DrifterConsolePage` 与 `CarSettingsPanel` 的 iframe src 拼 `&ui=<cockpit|apple>`（key 含 uiStyle，切换即重载），与车端 DC 双风格联动。
  - 删小字（用户要求）：删除渲染点 + zh/en 词条——FlowPage section 描述（`flow.*.desc` ×4）、drive 虚拟摇杆副标题与鼠标触屏说明、SimCollect 说明段、ParameterPanel autoSaveNote、PilotArena 6 个 subtitle + plotRangeHint + pageDescription、TubEditor/TubLibrary subtitle、Trainer 7 个 subtitle 与 3 个 hint、TubLoader/SimulatorConfig subtitle、ConfigLoader description/apiLabel、Harness 后台检查说明、aiClean 机制解释句（保留软删除安全句）；功能性标签、安全警示、快捷键列表、错误信息全部保留。
  - `src/index.css`：全局 `:active scale(.97)` 按压反馈（排除拖拽控件，`data-no-press` 豁免口，`prefers-reduced-motion` 降级）、`--ease-apple` 标准缓动、`.tnum` 数字等宽工具类。
  - 测试同步：新增 `SkinSwitcher.test.tsx`（7 例）与 `DrifterConsolePage` `?ui=` 契约用例（2 例），EnterButtons/ConsoleControls/DriveModeSelector/SimCollectCard 等断言随 DOM/文案更新；**vitest 45 文件 264 例全过**，`tsc` 零错误，`npm run build` 通过。
  - 性能红线：FlowPage 的 content-visibility / scroll-spy / 滑动动画、100Hz 遥测旁路 store 全部未动；未新增大面积 backdrop-blur。

## 2026-09-10 (216)

- fix(findcar): 一键找车「离线仍显示在线」+「类型显示 DonkeyDrift」——下线即时标记、在线窗口收紧、上报本机型号与系统
  - 背景：用户反馈 find-dkc 网页（Find Donkey Car）两处问题：① DD 已经不在线，网页仍显示「在线」；② 「类型」列显示 DonkeyDrift，希望改成这台 Ubuntu 主机的型号或名称。根因：① 云端在线窗口与 KV 记录 TTL 同为 12 分钟，DD 停止心跳后要干等 12 分钟记录才过期、且到期即整行消失，期间一直显示「在线」，优雅退出也不发任何下线信号；② 上报字段只有 device_id/hostname/version，缺主机型号，网页只能按 `type` 显示软件名。
  - `web_ui/backend/findcar.py`：新增 `_os_name()`（读 os-release 的 PRETTY_NAME）、`_read_dmi()`/`_machine_model()`（DMI `product_name`，缺则 `board_name`；有厂商标识时补 `sys_vendor` 前缀），上报 body 新增 `model` / `os` / `state` 三个字段；新增 `report_offline()` 与 `stop_heartbeat()`——优雅退出（lifespan 关闭 / systemctl stop / Ctrl-C）补发一次 `state=offline`（3 秒超时、尽力而为），网页立即显示「离线」而不必等窗口走完；心跳默认间隔 300s → 150s（576 次写/天，与 ESP32 的约 288 次/天 合计仍在 Cloudflare KV 免费层 1000 写/天 之内），配合云端 dd 在线窗口 5.5 分钟可容忍漏跳一次。
  - `web_ui/backend/main.py`：lifespan 的 `finally` 中 `await findcar.stop_heartbeat()`（Starlette 1.x 下 `on_event` 不再触发，下线钩子必须挂在 lifespan）。
  - 测试同步：`web_ui/backend/tests/test_findcar.py` 新增 12 例（DMI 型号四态、os-release 读取与缺文件、离线标记的 state 与短超时、未配置不发请求、异常吞掉、stop_heartbeat 成功/异常路径、main.py 下线钩子必须留在 lifespan），默认间隔断言 300 → 150。backend 347 例全过。
  - 云端侧（`/home/dkc/projects/cloudflare/find-car/`，非 git 仓库，已 `wrangler pages deploy` 到 find-dkc）：`functions/report.js` 接收并存储 `model`/`os`/`state`，TTL 改 900s（离线标记 600s）；`functions/devices.js` 在线窗口按类型收紧（dd 5.5 分钟 / esp32 8 分钟）、`state=offline` 立即判离线、返回 model/os、在线设备排前；`public/index.html` 「类型」列 DD 行改显示主机型号（取不到退回主机名）、状态列加最近心跳「x 分钟前」、轮询 1s → 5s 且后台标签页暂停（1s 轮询每天 8.6 万次会打满 Cloudflare 免费额度）。
  - 配套（另一仓库，详见 Firmware CHANGELOG v1.8.78）：车在线却在网页上查不到 ESP32 的根因是 v1.8.77 在干净 worktree 里编译、gitignore 的 `WirelessSecrets.h` 缺失导致 `CLOUD_REPORT_URL` 未定义、整块云端上报被静默编译掉——已改为仓库内默认上报地址并 OTA 刷车。

## 2026-09-08 (215)

- fix(launcher): 局域网选模型报「settings are unavailable in this browser」——0.1.2-rc.1 镜像门锚点改版未命中，补丁升级支持两代锚点
  - 背景：接 214 的 405 修复后，下一层暴露：局域网浏览器选模型/设置页报"加载提供方目录失败: settings are unavailable in this browser"。根因：0.1.2-rc.1 里 `dsh-client-ui-settings` 的镜像门只剩一处且写法变了（`const persistence = ctx.remote.$host.isLoopback ? "host" : "memory";`），launcher 的 `_patch_settings_mirror_gate` 旧锚点（`connection.isLoopback ? "host" : "memory"`）未命中被跳过——局域网浏览器镜像落 "memory"、恒 unavailable；而该版服务端 settings/credentials RPC 对 trusted-host 实测已放行（PRIVILEGED_METHODS 栅栏重构移除），卡局域网的只剩这个前端门。
  - `donkeycar/launcher/dsh_web.py`：`_patch_settings_mirror_gate` 升级为两代锚点按序尝试（`_PATCH_GATE_GENERATIONS`：旧代两处三目 + rc.1 代单处 const），幂等检查认任一代标记（含手工热修同款文本）。
  - 测试同步：`tests/test_launcher_dsh_web.py` 新增 2 例（rc.1 代锚点命中并强制 host、rc.1 热修标记幂等互认）。实测本文件 73 例全绿、launcher 全家 216 例全绿。
  - 真机端到端验证（Playwright + 系统 Chrome，非回环域名 tony007.local）：模型选择器打开且提供方（DeepSeek）可见、设置页零报错；`/api/settings/describe` 与 `/api/credentials/describe` 局域网实测 200。残留 403 仅 web-all 家族自有桥接路由（`/api/dsh-web-ui-settings/*`、doctor/task-board/ssh，"回环或已配对"门），不影响核心提供方目录。

## 2026-09-08 (214)

- fix(launcher): 局域网浏览器全部 API 报 405——remote-web-ui 卸载后 web-all 聚合 client 仍自装 fetch 劫持
  - 背景：卸载 remote-web-ui（用户要求，配对窗口问题）后，编译进 web-all 聚合 client 的其通道逻辑仍在非回环页面激活：读 `/api/pair/status` 拿 404（插件已不在）即兜底假定"需要配对"，给页面装 fetch/WebSocket 劫持，把所有 `/api/*` 请求改写到已不存在的 `/remote/*` 通道——局域网浏览器每个 RPC 都报 `transport failure … HTTP 405`（实测 `/api/llm/listProviders` 直连 200、`/remote/api/` 前缀 405），模型选择/设置页全挂；服务端任何探测都 200，纯客户端行为。
  - `donkeycar/launcher/dsh_web.py`：新增 `_patch_remote_channel_client` 幂等自愈补丁——把聚合 client.js 的 `remoteChannelRequired` 强制恒 false（API 全部直连，安全边界回到 trusted-host 栅栏）；定位走 web profile（`~/.dsh/profiles/<DSH_PROFILE|web>/node_modules/@linxin666/dsh-web-all/lib/client.js`，非 dsh 安装树）；幂等标记与手工热修文本一致（已打过/升级未命中/包未安装均静默跳过）；`launch_dsh_web` 冷启动路径在其余三个补丁之后调用。
  - 测试同步：`tests/test_launcher_dsh_web.py` 新增 7 例（补丁生效、幂等、识别热修标记、升级未命中跳过、包未安装跳过、缺省 HOME 定位、launch 先打补丁再拉进程）。实测本文件 71 例全绿、launcher 全家 214 例全绿。
  - 真机端到端验证（Playwright + 系统 Chrome，非回环域名 tony007.local）：`/api/llm/listProviders` 网络层实测 200、零 `/remote/` 请求、`window.__DSH_TRANSPORT__` 未定义（无劫持）、模型选择器可正常打开、无任何"加载提供方目录失败"/405/配对弹窗。

## 2026-09-08 (213)

- fix(zcode-remote): 取链复用活动远控会话，不再误判 status 未运行而强制重启（根治「桌面端已离线」弹窗）
  - 背景：用户反馈远控页面偶尔弹「桌面端已离线」，必须手动点击重连。经 CDP 实测，桌面端 v3.8.1 的 `getWebRemoteControlStatus()` 返回 `status="active"`（含 `connectUrl`），而 `_cdp_remote_url()` 判断 `status != "running"` 即调 `startWebRemoteControl`——于是**每次取链（DC 点 ZCode / 调 `/api/zcode-remote/link`）都会重启远控会话**（桌面端日志 `web-remote-control stopped reason=restart`），relay 向已连接的手机/浏览器端广播 `desktop-disconnected`，页面即弹「桌面端已离线」；当日日志 2 次 restart 与 2 次 /link 调用时刻完全吻合。
  - `web_ui/backend/routers/zcode_remote.py`：`_cdp_remote_url()` 改为——status 返回带 `connectUrl` 即直接复用（仅刷新 `t`），不再依据 status 词表判定（active/running 皆复用），绝不动活动会话；仅当返回 dict 且无 `connectUrl`（远控确实未开启）才 `startWebRemoteControl`；status 为 null 的瞬态维持原兜底路径（不动会话、走凭证现拼）。
  - 测试同步：`web_ui/backend/tests/test_zcode_remote.py` 注入假 websockets 模块直测 `_cdp_remote_url` 决策，新增 4 例——active 带 connectUrl 复用且只发 1 条 CDP 查询（绝不 start）/ 旧词表 running 同样复用 / 无 connectUrl 才 start（2 条消息）/ status null 不 start 返回 None 走兜底；backend 334 例全过。
  - 真机端到端实测：部署 8000 后连续 4 次 /link 全部成功且 sid 不变，桌面端日志 restart 计数保持 2 不变（零新增），CDP 确认已连接的 Mac Safari 端全程 `mobileConnected=true` 未被踢。
  - 关联排查结论（不改动）：用户另报 Mac Safari 里「用 Z.AI 登录」不弹窗直接「登录失败」——该登录界面属远控页面自带账号登录（i18n `loginTitle`「登录后继续使用 Web 远程控制」），其按钮先 `await startOAuthWithPolling`（网络请求）再 `window.open`，Safari 会因瞬态激活丢失拦截此类弹窗；属 z.ai 页面侧问题，绕开方式：Safari 设置允许 zcode.z.ai 弹窗或改用 Chrome 打开远控页；本修复落地后用户不应再落到该登录界面。

## 2026-09-08 (212)

- fix(launcher): dsh 入口 URL 提取锚定 ``dsh web:`` banner 行——插件噪声行抢跑导致抓丢 token
  - 背景：装上 web-all 全家桶后其成员 `dsh-remote-web-ui` 在 dsh 就绪 banner 之前打印自己的 LAN 可达行（"reachable on LAN at http://…"，无 token），launcher 沿用 kimi_web 的通用提取（文本里第一个 URL 先到先得）抓到该噪声 URL：入口丢失 `?token=`（浏览器 401），落盘登记同样带不上 token；垂死进程打印任意 URL 还会被误判为启动成功（实测一次 duplicate-route 崩溃被当成功返回）。
  - `donkeycar/launcher/dsh_web.py`：新增 `_extract_dsh_web_url`——只认 ``dsh web:`` 开头的 banner 行、取该行第一个 URL（句读剥离与 kimi_web 同款）；找不到 banner 行返回 None（ready banner 未出现即未就绪，走超时/退出路径报现场），不再退回通用兜底；`_spawn_and_capture` 两处调用点切换到新提取器。
  - 测试同步：`tests/test_launcher_dsh_web.py` 新增 5 例（噪声先于 banner 仍取 banner token、旧版无 token banner、只有噪声无 banner 返回 None、空输出、带噪声输出端到端冷启动抓 token 并落盘登记）。实测本文件 64 例全绿、launcher 全家 207 例全绿。

## 2026-09-08 (211)

- fix(launcher): 「打开 dsh」about:blank——dsh 自动升级 0.1.2-rc.1 引入根页面 token 鉴权，打断 launcher 的复用/探测链路
  - 背景：dsh 被插件安装会话于 2026-09-08 20:16 自动升级到 0.1.2-rc.1，两层断裂：① 升级时仍在跑的旧 dsh web 进程用内存里的旧 manifest 组装器吐出无 `batches` 的 boot manifest，磁盘上的新前端解析器抛 "client-modules: boot manifest batches must be an array"（Failed to load plugins）；② 重启实例后新版对根页面启用 per-process token 鉴权——无 token `GET /` 一律 401，`_probe_root`/`_probe_dsh_fixed_port` 均判"实例不在"→ 每次点击「打开 dsh」都走冷启动 → 端口被存活实例占用 EADDRINUSE 退出（码 1）→ 浏览器 about:blank。
  - `donkeycar/launcher/dsh_web.py`：`_probe_root` 兼容 200/401 两时代（401 即新版 token 门在应答）；`_probe_dsh_fixed_port` 新增 token 时代判定——401 响应体须含 dsh 专属文案 `dsh web authentication required`（外部服务的 401 不认），且 `~/.donkeycar/dsh_web_entry.json` 登记的带 token 入口经 `_probe_token_entry` 验证有效（303/200）才复用（token query 保留、`_lan_url` 改写当前局域网入口）；新增 `_write_entry_state`/`_read_entry_state` 把 banner 抓到的带 token 入口原子落盘（跨 launcher 重启的复用通道）；`_probe_token_entry` 用 http.client 禁跳转取首响应（有效 token 回 303 铸会话 cookie，跟跳转会丢 cookie 二次 401 误判失效）；`_SPAWNED` 登记条目新增 `url` 字段（复用返回带 token 入口，旧式无 url 条目退回裸入口）；冷启动失败且固定端口被存活 dsh 占用但复用不了时，报"占用且 token 未知"的可行动提示而非裸退出码现场。
  - 测试同步：`tests/test_launcher_dsh_web.py` 新增 14 例（401 存活判定/500 判死、401+登记有效复用、无登记/坏 token/外部 401 文案/登记端口不符均不复用、launcher 重启后纯靠登记复用、内存登记带 token 复用、启动成功写登记、端口占用提示、`_probe_token_entry` 真实 HTTP 服务器验证禁跳转 303/无效 401/连接失败 None）；`test_dead_entry_removed` 断言改 proc/port 子集（登记条目新增 url 字段）；autouse fixture 把登记文件钉到 tmp_path 隔离真实 HOME。实测本文件 59 例全绿、launcher 全家 202 例全绿。
  - 真机端到端实测：冷启动 3.3s 抓到带 token 入口并落盘登记；二次调用 0.03s 复用同 token 入口（内存登记）；跨进程（模拟 launcher 重启、空内存登记）0.02s 纯靠登记文件复用成功；页面 200 且 boot manifest 含 batches（Failed to load plugins 消失）。

## 2026-09-08 (210)

- fix(cc): 静音键禁用态误报修复——发现中显示「连接中」，代理请求加兜底超时
  - 背景：用户反馈 DD 页面静音按键「点不了」。实测按钮是禁用态（title「Drifter Console 不在线」），根因是页面加载后局域网扫描发现车端需要数秒，这期间按钮禁用且误报「不在线」；另外前端代理 fetch 无超时，车端 IP 失效导致请求挂起时失败分支永不触发、按钮会永久卡死禁用态。
  - `web_ui/frontend/src/components/ConsoleControls.tsx`：静音键改用 `useConsoleDevice` 的 `resolving` 状态——扫描进行中 title 显示 `console.connecting`（连接中…），扫描失败/确不可达才显示不在线。
  - `web_ui/frontend/src/services/console.ts`：`consoleRequest` 在调用方未提供 signal 时附加 12s `AbortController` 兜底超时（后端代理自身 10s 超时留余量），挂起请求也能触发失败分支自愈（refresh 重扫换新 IP）。
  - 测试同步：`ConsoleControls.test.tsx` +1（resolving→连接中）；新增 `services/console.test.ts` 2 例（超时中止 / 显式 signal 透传）。实测 `vitest run` 254 例全绿、`npm run build` 通过。

## 2026-09-08 (209)

- fix(zcode): ZCode 远控点击卡死在「等待桌面端确认配对…」——取活链 CDP 端口改专用候选，避开被占用的 9222
  - 背景：DC「ZCode」点击后手机端一直停在「等待桌面端确认配对…/手机端已就绪，等待桌面端会话匹配当前连接。」。根因链：① 8000 曾被 8-23 旧构建（dd-deploy）占住，/api/zcode-remote/link 404（launcher systemd override 指向旧 worktree，已由入口治理修正，见当日另一条目）；② 端点硬编码 CDP :9222，而 9222 被本机 Chrome 调试会话占用——ZCode 带着被占端口拉起时 CDP 静默失效，取不到活链只能走本地凭证现拼兜底，手机端永远等不到桌面端会话匹配。
  - `web_ui/backend/routers/zcode_remote.py`：CDP 端口改候选 9333-9336 + 绑定探测选空闲 + 所有权校验（/json 目标须含 ZCode renderer/index.html 才认领，外部进程占用一律不认）；选中端口持久化 `~/.zcode/v2/dd-zcode-cdp.json`；`_cdp_remote_url` 按端口文件定位并兼容旧版 9222；`_launch_app` 带空闲端口拉起并写端口文件。
  - `donkeycar/launcher/server.py`：`_handle_launch_zcode_remote` 拉起桌面端同样带 `--no-sandbox` 与空闲 CDP 端口并写同一端口文件，保证 DD /link 端点能经 CDP 取活链/代开远控。
  - 测试同步：`web_ui/backend/tests/test_zcode_remote.py` +8（端口文件读写/损坏、所有权校验、9222 兼容回退、空闲端口选择、拉起参数与持久化）；`tests/test_launcher_zcode_remote.py` 更新拉起参数断言。实测 launcher 9 绿、backend 15 绿。
  - 端到端实测（本机 8023 临时实例 + 无头 Chrome 模拟手机端）：9222 被 Chrome 占用时，冷启动 /link 3.9s 返回活链；桌面端日志 external relay device state paired + workspace bridge active，手机端页面 2s 内显示「已连接到当前桌面窗口」并列出工作区。

## 2026-09-08 (208)

- fix(cc): CC 齿轮按钮样式对齐静音键——激活态整框蓝化（浅蓝底 + 蓝边框 + 蓝图标）
  - 背景：用户反馈顶栏右侧的齿轮按钮小框与旁边按键（静音/主题/语言）大小与 UI 设计不一致；进入设置（/connector）时只有齿轮图标变蓝、外框仍是灰色，与静音键激活态（整框蓝化）不对称。
  - `web_ui/frontend/src/components/CarConnectorButton.tsx`：类名与 `ConsoleMuteButton` 逐类对齐——基础 `w-8 h-8 rounded-full border transition-colors`；激活态（/connector）`bg-[#5cc8ff]/10 border-[#5cc8ff]/60 text-[#5cc8ff]`（浅蓝底 + 蓝边框 + 蓝图标）；非激活态 `bg-zinc-800 border-zinc-700 text-zinc-300 hover:text-zinc-100`；新增 `aria-current={active ? 'page' : undefined}` 作激活语义标记。
  - `web_ui/frontend/src/themes/theme-light.css`：`car-connector-btn` 加入顶栏按钮基础覆盖组（浅色底 `#f4f6f9`、边框 `#ccd5df`、inset 内圈 `#d5dce4`、字号 12px/600——此前齿轮缺这组覆盖，浅色主题下字号 16px 且无内圈，观感比邻居大、设计不一致）；补悬停 `:not([aria-current="page"]):hover` 与激活态 `[aria-current="page"]`（边框 + inset 内圈 `#5cc8ff`，镜像静音键 `[aria-pressed="true"]` 双层蓝框规则）。
  - 测试同步：`CarConnectorButton.test.tsx` 激活/非激活断言更新为整框蓝化类名 + `aria-current`。实测 `vitest run` 251 例全绿、`npm run build` 通过；部署后以系统 Chrome 实测两种主题下激活/非激活逐值一致（HashRouter 路由 `#/connector`）。

## 2026-09-07 (207)

- fix(drive): 模拟器预览画质与 NN 输入解耦——Drive 页面显示模拟器最高画质（Issue #401/#405）
  - 背景：DONKEY_GYM 连接模拟器时 Drive 页画质被锁在 NN 输入分辨率 160×120，经 320×240 上采样 + 有损压缩，与模拟器原生画面差距大；要求预览显示最高画质、处理分辨率不变。
  - `donkeycar/parts/dgym.py`：新增 render_img_w/render_img_h（缺省回退 img_w/img_h 向后兼容）；渲染帧下采样回 IMAGE_W×IMAGE_H 作为 cam/image_array，渲染原始帧作为 preview/image_array（output_preview）。
  - `donkeycar/parts/drive_api_bridge.py`：新增 jpeg_quality（默认 95）与 preserve_source_resolution；MJPEG 可配置质量编码；帧缓冲 upscale_only——预览源分辨率≥目标时不有损降采样。
  - `donkeycar/templates/simulator.py`：cam 输出双通道、DriveApiBridge 视频源换为 preview/image_array（签名零改动）；cfg_simulator.py 默认渲染 640×480 + DRIVE_VIDEO_JPEG_QUALITY=95；cfg_complete.py/complete.py 实车模板保持旧行为。
  - 测试同步：test_dgym_preview.py / test_template_simulator_preview.py 新增、test_drive_api_bridge.py 更新。实测相关单测 77+25 全过、后端 269 全过。
  - 已知限制：本机无真实 DonkeySim，E2E 画质对比未实测（单测以假 env 覆盖渲染→预览链路）。

## 2026-09-07 (206)

- feat(cc): CC 新增 Harness 下载板块与一键更新——CLI+桌面端联动下载、Harness/项目/组件/OTA 固件统一更新 + 定期自动检查（Issue #404）
  - 背景：对标 CC Switch：主流 Harness（Codex/Claude/DeepSeek Harness/Z-Code）选择下载（CLI 与桌面端联动），一键检查更新 Harness、DonkeyDrift 本体、donkeycar 组件与 OTA 固件；后台周期检查，下次打开即是最新。
  - 后端 `web_ui/backend/routers/harness_updater.py`（新增，`main.py` lifespan 注册 `/api/harness`）：目录 + 检测（PATH/安装目录/注册表）+ 下载安装（本地-only `~/.donkeycar/downloads`，npm/.deb 优先）+ 更新检查 + HTTP OTA 刷写复用（`:3232` 提示）+ asyncio 周期检查（默认首检 30s、间隔 24h，HARNESS_*_S 可覆盖）+ 状态持久化本地-only。
  - `web_ui/backend/main.py`：findcar 心跳由 `on_event` 并入 lifespan——Starlette 1.x 自定义 lifespan 下 on_event 不触发，否则 find-dkc 心跳静默停摆。
  - 前端 `web_ui/frontend/src/components/HarnessPanel.tsx`（新增）：目录列表（已装/未装/版本、CLI+桌面端分组）+ 一键更新区 + 周期检查状态；CarConnectorPage 挂载。
  - 测试同步：`test_harness_updater.py` 19 例；`HarnessPanel.test.tsx` 7 例。实测 pytest 19 全过、vitest 39 文件 238 例全绿、`npm run build` 通过。
  - 已知限制：macOS/Windows 安装器未实测；Firmware 仓库暂无 release 产物，OTA 下载走降级分支（待发布对齐）。

## 2026-09-07 (205)

- feat(cc): CC 新增「AI 配置」板块——多供应商 AI 模型配置（API Key + Codex OAuth 设备码登录）（Issue #403）
  - 背景：集中配置 AI 模型供应商供各 AI 功能统一调用（TE「AI 一键筛选」#402 是第一个消费方）；参考 CC Switch 设计（供应商预设 + 自定义 + 一键切换当前 + Codex ChatGPT 设备码登录）。
  - 后端 `web_ui/backend/routers/ai_config.py`（新增，`main.py` 注册 `/api/ai-config`）：预设供应商 zhipu/codex/anthropic/moonshot/qwen/deepseek + 自定义；凭据本地-only 持久化 `~/.donkeycar/ai_config.json`（绝不进仓库）；API Key/OAuth token 只返回掩码（sk-***last4）与「是否已配置」；CRUD + 切换当前 + 多账号 + Codex 设备码 OAuth（client_id 可覆盖）+ `/test` 连通测试；`resolve_active_credentials()` 供 #402 消费。
  - 前端 `web_ui/frontend/src/components/AiSettingsPanel.tsx`（新增）作为 Car Connector 第三块面板：供应商列表/编辑/切换/自定义增删/设备码 UI/连接测试；`services/api.ts` 新增 aiConfig 服务。
  - 测试同步：`test_ai_config.py` 12 例；`AiSettingsPanel.test.tsx` 3 例。实测 pytest 12 全过、vitest 39 文件 234 例全绿、`npm run build` 通过。
  - 已知限制：Codex 设备码端点无法用真实账号联调（client_id 按 cc-switch 实现，可环境变量覆盖）；`/test` 对 Codex OAuth 账号暂不支持。

## 2026-09-07 (204)

- feat(tub): TE 新增「AI 一键筛选」——识别碰撞后倒车片段、曲线高亮、确认删除可撤销（Issue #402）
  - 背景：用户要求提交训练的数据里不能有倒车；入弯前减速不能误删，复用 `CollisionReverseHeuristic` 智能识别（碰撞特征前置的连续负油门）。
  - 后端 `web_ui/backend/routers/tub.py`：`/ai_clean/scan` 可选 `session_id` 缩小到当前录制会话（向后兼容）。
  - 前端 `web_ui/frontend/src/components/TubEditor.tsx`：Sparkles「AI 一键筛选」按钮；识别片段在转向/油门曲线上琥珀色高亮（verticalLinePlugin 区间）；确认层 `TubEditorAiCleanModal.tsx`（新增）列片段+统计；删除复用 `runRecordAction`（manifest 级软删除，纳入撤销栈）。
  - 测试同步：`test_tub_ai_clean.py` +1；`TubEditor.aiclean.test.tsx`、`TubEditorAiCleanModal.test.tsx` 新增。实测 pytest 21 全过、vitest 40 文件 235 例全绿、`npm run build` 通过。

## 2026-09-07 (203)

- fix(trainer): 导入模型支持 loss 曲线与元数据——补传接口 + 列表悬停预览（Issue #407）
  - 背景：外部导入的模型没有训练产物，列表里没有 loss 徽章入口；用户期望悬停即可看到 model loss 图。
  - 后端 `web_ui/backend/routers/trainer.py`：`POST /models/import` 可选 `loss_image`（PNG/JPG，JPEG 自动转 PNG）与 `meta_json`（final_loss/best_loss），落盘 `<stem>.png`/`<stem>_meta.json` 让 list_models 自动关联；新增 `POST /models/{name}/loss` 补传接口（basename 防穿越、模型存在性校验）。
  - 前端 `web_ui/frontend/src/components/trainer/ModelsList.tsx`：有 loss 数据的模型悬停 300ms 浮层显示曲线（移出消失），保留点击绿色徽章弹窗；导入对话框支持附带 loss 图与 meta；无 loss 模型显示「补传 loss」入口；`services/api.ts` 新增 `uploadModelLoss`。
  - 测试同步：`test_trainer_models.py` +6；`ModelsList.test.tsx` 更新+新增。实测 pytest 15 全过、vitest 38 文件 233 例全绿、`npm run build` 通过。


## 2026-09-07 (202)

- fix(cc): CC 导航入口改造——删除「Car Connector」文字标题，小齿轮移入顶栏右侧控制区（Issue #406）
  - 背景：用户要求顶栏导航不再显示 CC 文字，把齿轮做成右侧控制区（语言/静音/深浅色）同款纯图标按钮。
  - `web_ui/frontend/src/components/Layout.tsx`：桌面导航行与手机汉堡菜单移除「齿轮 + 文字」条目；桌面右侧控制区（GitHubLink 后）与手机标题区第二行（静音前）挂载新按钮，位置逻辑一致。
  - `web_ui/frontend/src/components/CarConnectorButton.tsx`（新增）：w-8 h-8 圆形图标按钮，Link `/connector`，aria-label/title 复用 `common.nav.carConnector`；`/connector` 激活态 `text-cyan-400`。
  - 测试同步：新增 `CarConnectorButton.test.tsx` 4 例。实测 `vitest run` 39 文件 235 例全绿、`npm run build` 通过。

## 2026-09-07 (201)

- feat(findcar): 一键找车恢复云端上报并去 token——网站 `find-dkc.pages.dev` 打开即列，无需任何口令；措辞统一「Donkey Car」（ESP32）/「DonkeyDrift」（DD）
  - 背景：(200) 曾按「DD 网页局域网直连发现、去 token 去云端」落地，但用户实际想要的是**公网网站**（Cloudflare Pages 域名）里点一下就能查到局域网内小车/DD，且明确不要 token。公网网页扫不了局域网，只能靠车与 DD 上报到 Cloudflare KV、网页读 KV；去 token 即完全公开查询（用户已接受）。因此恢复云端上报，但删除共享口令，并把项目从 `find-car` 改为 `find-dkc`、把「小车」措辞改为「Donkey Car」。
  - 后端：新增 `web_ui/backend/findcar.py`（`FindCarConfig` 不再含 `token` 字段；`_is_configured` 只判 `enabled and url`；`_report_payload` 无 token；`load_config` 对旧配置 `data.pop("token", None)` 容错）；新增 `web_ui/backend/routers/findcar.py`（`FindCarConfigUpdate` 无 token；`GET/POST /api/findcar/config`）。
  - `web_ui/backend/main.py`：import `findcar` 与 `routers.findcar`、`include_router(..., prefix="/api/findcar")`、`@app.on_event("startup")` 启动 `findcar.start_heartbeat()`。
  - 测试同步：新增 `web_ui/backend/tests/test_findcar.py` 16 例（配置读写容错、去 token 断言、`_report_payload` 无 token、`report_once` 成功/失败/UA、`heartbeat_loop`、`start_heartbeat` 开关、路由契约）。实测后端 `pytest web_ui/backend/tests/` 285 全过。
  - Cloudflare 站点（非 git，目录 `cloudflare/find-car/`）：`public/index.html` 去 token 输入框、打开自动 `fetch('/devices')`、标题「Find Donkey Car」；`functions/devices.js` 去 token 校验、KV prefix `dev:`；`functions/report.js` 去 token 校验、KV 键 `dev:<device_id>`、TTL 720s；`wrangler.toml` name 改 `find-dkc`。已部署 `https://find-dkc.pages.dev/`，实测 `/devices` 返回 200。
  - Firmware 侧对应恢复云端上报并去 token（见 Firmware v1.8.75）。

## 2026-09-06 (200)

- feat(findcar): 一键找车——改为局域网直连发现（去 token、去云端），DD 网页一键扫描出本机 DD 与小车 ESP32 的 IP
  - 背景：用户希望在一个网页里点击一下就能搜索局域网内有没有小车，看到 ESP32 的 IP 或 DonkeyDrift 的 IP。最初方案 A 是车辆与 DD 后端周期上报到 Cloudflare Pages Functions + KV、网页输共享 token 查询；用户随后明确要求去掉 token、在 DD 网页里一键查询，故废弃云端方案，改为纯局域网直连发现——DD 后端复用既有 `discover_hosts(port=80)` + `_check_drifter_console` 扫描，前端新增「找小车」入口与结果弹窗，零 token、零云端依赖。Firmware 侧对应关闭云端上报（见 Firmware v1.8.74）。
  - 后端：删除 `web_ui/backend/findcar.py`、`web_ui/backend/routers/findcar.py`、`web_ui/backend/tests/test_findcar.py`；`web_ui/backend/main.py` 移除 findcar 路由/心跳/启动钩子（复用既有 `GET /api/connector/local_ips` 与 `POST /api/connector/discover_console` 即可，无需新端点）。
  - 前端：新增 `web_ui/frontend/src/components/FindCarModal.tsx`（打开时并行调用上述两端点，列出「本机 DD」`http://<ip>:8000` 与「小车 ESP32」`http://<ip>` 可点击链接，loading/notFound 状态）；`EnterButtons.tsx` 新增 `FindCarEntryLink` 入口；`Layout.tsx` 桌面/手机导航各挂载该入口；i18n 新增 `common.enterButtons.findCar*` 与 `common.findCar.*` 词条（zh/en）。
  - 测试同步：新增 `web_ui/frontend/src/components/FindCarModal.test.tsx`。实测后端 `pytest web_ui/backend/tests/` 269 全过；前端 `vitest run` 与 `npm run build` 通过。
  - 已知限制：今日两仓库 PR 数已达上限，本改动暂未合入 Tony；本机 8000 实例按本分支部署，明日（9-07）合并后 ff 对齐。

## 2026-09-06 (199)

- fix(trainer): Trainer 页「本机」标签改回「车载电脑」——仅改显示名，不动机器枚举与逻辑；「局域网主机」「云端」保持不变
  - 背景：用户要求把 DD 页面 Trainer 的「本机」（指运行 Web UI 的车端电脑，内部枚举 local）显示名改为「车载电脑」，「局域网主机」（mypc）维持现名不动。
  - `web_ui/frontend/src/i18n/messages/trainer.ts`：`trainer.tabLocal` zh「本机」→「车载电脑」、en「Local Host」→「Car Computer」；文件头命名约定注释（tabLocal = 车载电脑（Car Computer））同步。
  - 测试同步：`web_ui/frontend/src/components/trainer/ModeTabs.test.tsx` 断言「本机」→「车载电脑」。实测：`vitest run src/components/trainer` 6 文件 27 例全过、`src/pages/TrainerPage.test.tsx` 6 例全过；全量 `vitest run` 37 文件 226 例全绿。
  - 已知限制：今日两仓库 PR 数已达上限（DD #397–#400、FW #146–#148 共 7 个），本改动暂未合入 Tony；本机 8000 实例按 (197) 同款先例破例按本分支部署，明日（9-07）合并后 ff 对齐。

## 2026-09-06 (198)

- fix(console): DD 页面整页三步审查修复——console 代理 SSRF 防护兑现（拒绝公网 IP）+ OTA 期间 503 识别在线 + 静音键失败自愈 + DC/CC 内嵌页换 IP 自愈 + iframe 全屏修复 + OTA 弹窗不再中途消失
  - 背景：对 Drift Console（固件侧，见 Firmware v1.8.72）与 DD 页面整体做「边界情况 / 陌生 CodeReviewer 复审 / 上线严重 Bug 预演」三步审查，DD 侧发现 5 条实锤问题，本次全部修复。
  - `web_ui/backend/routers/console.py`：`_validate_ip` 补 `addr.is_private` 检查——docstring 一直宣称"仅允许局域网地址防 SSRF"但实现只查 IPv4 版本，`8.8.8.8` 等公网地址原样放行；现公网 400 拒绝，私网/回环/链路本地放行（docstring 写明语义）。
  - `web_ui/backend/routers/connector.py`：`_check_drifter_console` 新增 HTTPError 分支——固件 OTA 上传期间中间件对所有非 /update 请求回 `503 "OTA in progress"`（固件 `WebConsoleServer.cpp:1509-1515`），此前一律判离线，导致 OTA 进行中 DD 重扫把正在刷机的车误判消失；现"503 且 body 含 OTA 标记"判定为在线（OTA 忙），其余错误路径不变。
  - `web_ui/frontend/src/components/ConsoleControls.tsx`：① 静音状态 fetch 失败补调 `refresh()`（照抄 DEV 的"缓存 IP 失效→重扫"自愈模式）——此前 ESP32 换 IP 后静音键永久 502 只能刷新页面；② 静音未知态（`muted===null`）按钮显式禁用并提示 unreachable，与 DEV 侧"不伪装成关"语义对齐；③ OTA 弹窗渲染条件 `{open && ip && …}` → `{open && (ip || uploading) && …}`——上传期间 ip 被重扫暂时置 null 不再导致弹窗中途消失。
  - `web_ui/frontend/src/pages/DrifterConsolePage.tsx`、`web_ui/frontend/src/components/CarSettingsPanel.tsx`：① `selectedIp` 自愈——`prev || found[0].ip` 保留旧值导致车换 IP（DHCP/OTA 重启）后 iframe 永久指向死地址白屏；现发现结果非空且 prev 已不在列表中则切到 `found[0].ip`，found 为空保持 prev（注释说明手动 IP 会被切走的可接受语义）；② 两处 iframe 补 `allowFullScreen`——此前 DD 内嵌时车端图表/终端两个全屏键被浏览器拒绝（跨源 iframe 无该属性必败）。
  - 测试同步：`web_ui/backend/tests/test_console.py` +1（公网拒绝/私网回环链路本地放行矩阵）；`web_ui/backend/tests/test_connector.py` +2（503 带/不带 OTA 标记）；`ConsoleControls.test.tsx` +3（mute 失败调 refresh、未知态禁用、上传中 ip=null 弹窗仍在）；`DrifterConsolePage.test.tsx`/`CarSettingsPanel.test.tsx` 各 +3（换 IP 自愈切换、found 空保持、allowFullScreen 断言）。实测：后端 `pytest web_ui/backend/tests/` 269 全过、根 `pytest tests/` 288 全过；前端 `vitest run` 37 文件 226 例全绿、`tsc -b --noEmit` 与 `npm run build` 通过。

## 2026-09-06 (197)

- feat(nav): ZCode 远控点击即取活链、零弹框零粘贴——DD 后端新增 `/api/zcode-remote/link` 端点实时向桌面端取当前远控链接，单击直接打开，彻底告别「手机连接已失效」与粘贴弹框
  - 背景：(194)(195) 把链接保鲜做到了「存档凭证 + 本地刷新 t」，但仍要求用户先从桌面端「复制链接」手工录入一次；无存档或存档失效时仍弹 prompt。本次逆向了桌面端协议后彻底自动化：链接由 sid（中继注册下发，持久化于 `~/.zcode/v2/setting.json`）+ passHash（`credentials.json` 中 aes-256-gcm 加密存储，key 为本机派生）+ 新鲜 t 现拼而成，后端可实时取/现拼，前端点击即用。
  - `web_ui/backend/routers/zcode_remote.py`（新增）：POST `/api/zcode-remote/link`——优先走 CDP（`http://127.0.0.1:9222/json` 找渲染页 target，WS 发 `Runtime.evaluate` 调 preload 暴露的 `window.zcode.getWebRemoteControlStatus()`，非 running 则 `startWebRemoteControl({workspacePath})`）取桌面端实时 connectUrl；桌面端进程不在（扫 `/proc`）则 detached 拉起并最多等 25s；CDP 路径失败兜底 `_mint_link_from_store()`——读 `setting.json`/`credentials.json`/`telemetry-state.json`，本地解密 passHash 现拼 `?sid=…&hash=…&t=Date.now()&mid&name&app_version`（`_refresh_t()` 保证 t 新鲜）；凭证缺失 409、其它异常 500。数据目录 `_v2_dir()` 读 `ZCODE_DATA_BASE_DIR` env（缺省 home）便于测试隔离。
  - `web_ui/backend/main.py`：import + `include_router(zcode_remote.router, prefix="/api/zcode-remote")`。
  - `web_ui/frontend/src/services/api.ts`：新增 `fetchZcodeRemoteLink()`（POST `/zcode-remote/link`，30s 超时——覆盖桌面端冷启动，validateStatus 全放行自行判定）。
  - `web_ui/frontend/src/components/EnterButtons.tsx`：openRemote 改为先同步 `window.open('about:blank','_blank')` 占位标签（`opener=null`，保住用户手势链不被浏览器拦截）→ `fetchZcodeRemoteLink()` 取活链 → 成功则落 localStorage 存档 + 占位标签 `location.href` 导航（占位被拦则 `window.open` 直开）→ 失败回落存档归一化现拼，无存档才 prompt 录入（此时已脱离点击手势，录入后直接导航占位标签而非新开窗口，取消/无效输入关占位）。**与 (196) 审查补强融合**：回落读取走 `readStoredRemoteUrl()` 容错、prompt 保存 setItem try/catch、无双击手势路径仍走 `openFresh()`。正常点击全程零弹框。
  - 测试同步：新增 `web_ui/backend/tests/test_zcode_remote.py` 8 例（CDP 取链成功/非 running 先 start/进程不在拉起后取链/CDP 失败兜底本地现拼/凭证缺失 409/环境变量隔离等）；`EnterButtons.test.tsx` ZCode 块按新流程重写为 18 例（占位标签导航、占位被拦直开、取链失败回落存档、无档 prompt 后导航同一占位、活链落存档，含 (196) 的 setItem/getItem 抛错两例适配新流程）。实测：后端 `pytest web_ui/backend/tests/` 266 全过、根 `pytest tests/` 288 全过；前端 `vitest run` 37 文件 217 例全绿、`tsc -b --noEmit` 通过、`npm run build` 通过。端点真机实测 26ms 返回活链。
  - 注：安全红线不变——远控链接是凭证，仅经后端内存传递 + 浏览器 localStorage，代码与测试中仅占位示例；Firmware 侧 DC 顶栏 ZCode 按钮同款改造为 v1.8.71（POST 到 `http://<launcherIp>:8000/api/zcode-remote/link`）。
  - 已知限制：今日 PR 数已达上限，本改动暂未合入 Tony；本机 8000 实例破例按本分支部署（deploy-8000 detached 于本分支头），明日合并后 ff 对齐。

## 2026-09-06 (196)

- fix(nav): ZCode 远控入口审查补强——DD 侧 localStorage 读写容错（存储禁用/隐私模式下点击不再整个失效）、消除 prompt→open 递归；launcher /proc 扫描参数化可直测
  - 背景：(194)(195) 合并前对两仓库该功能做三步审查（边界情况+测试补充、陌生 CodeReviewer 复审、上线严重 Bug 预演）发现：DD 侧 `localStorage.getItem/setItem` 未 try/catch（固件侧 `zcodeRemoteGet`/`zcodeRemotePrompt` 已包）——浏览器存储被禁用/隐私模式时 `setItem` 抛 QuotaExceededError、`getItem` 抛 SecurityError，点击「ZCode」会以未捕获异常整个失效。
  - `web_ui/frontend/src/components/EnterButtons.tsx`：新增 `readStoredRemoteUrl()`（getItem 抛错按无存档处理走 prompt）；`promptForUrl` 的 setItem 包 try/catch（写入失败本次仍按手中链接打开，下次点击再 prompt）；抽出 `openFresh(url)`（复制+打开+唤醒三合一），`promptForUrl` 末尾由递归调 `openRemote()` 改为直接 `openFresh(url)`——消除递归路径，打开的链接与刚存入的值一致。
  - `donkeycar/launcher/server.py`：`_zcode_desktop_running(proc_root="/proc")` 参数化 proc 根目录（行为不变），/proc 扫描逻辑可直接单测。
  - 测试同步：`EnterButtons.test.tsx` ZCode 块 13 → 15 例（setItem 抛错仍打开+唤醒 / getItem 抛错按无存档走 prompt 且预填空串；prompt 取消用例补「不唤醒桌面端」断言）；`tests/test_launcher_zcode_remote.py` 5 → 9 例（假 /proc 检出运行中进程 / 无匹配 / proc 根不可读返回 False / 单进程 cmdline 读不出跳过不误判）。Firmware 侧同款审查补测：node 行为测试固化入库（`MUS4_FW/tests/zcode_remote_url.test.mjs` 23 例 + pytest 包装）。
  - 刻意不改（审查记录）：① DC 双击重录后不打开 vs DD 双击后立即打开——不一致自 v1.8.68/(193) 起即存在，非本功能引入，保持现状待用户拍板；② `remoteControlToken` 链接不刷 t 为有意设计（token 链接形态未经真机凭证验证——若 z.ai 对其同样校验 t 新鲜度，会复发「手机连接已失效」，预演头号嫌疑，记录在案）；③ `_launcherIp` 硬编码默认值系 Donkey/DonkeyDrifter 入口链接同款既有模式，本功能未引入、未扩大。

## 2026-09-06 (195)

- fix(nav): ZCode 远控链接宽容归一化——兼容桌面端「Copy link」参数在 `#` fragment 后的链接、remoteControlToken 链接原样通过、无效存档不再预填诱导回车（修复 (194) 粘贴桌面端链接被误判"链接无效"）
  - 背景：(194) 上线后用户反馈粘贴桌面端复制的链接被误判「链接无效」——根因一：桌面端链接的参数可能跟在 `#` fragment 后（形如 `https://zcode.z.ai/remote/v4#sid=…&hash=…`），而 (194) 的校验只认 query；根因二：prompt 会预填早期存的无效裸链接，诱导用户直接回车再次触发"无效"。本次把解析换成与固件侧同语义的宽容归一化函数。
  - `web_ui/frontend/src/components/EnterButtons.tsx`：`parseRemoteUrl()`/`buildFreshRemoteUrl()` 合并替换为 `normalizeRemoteUrl(raw)`——trim + 去首尾引号（含「」“”‘’）→ `new URL`，非 `https:` 返回 null → hash 长度 >1 时去掉 `#`（内部若还有 `?` 取其后半），含 `=` 则用 `URLSearchParams` 把参数归并进 query（query 已有同名参数不覆盖）并清空 hash → 含 `remoteControlToken` 参数原样返回 → 否则必须含 sid+hash 且把 `t` 刷成 `Date.now()`。单击逻辑：存档归一化有效就直接用、无效才 prompt；prompt 预填改为 `saved ? (normalizeRemoteUrl(saved) ?? '') : ''`（无效存档预填空串，不再诱导回车）；用户输入经归一化，null 则 alert 不保存，保存归一化后的值。
  - 测试同步：`EnterButtons.test.tsx` ZCode 块 10 例 → 13 例——3 处「存入值 === 原 URL」断言改为解析存入 URL 断言 sid/hash 保留、`t` 为全新毫秒戳（归一化会刷新 t）；新增 3 例（fragment 形式链接被接受且参数归并进 query、remoteControlToken 链接原样通过不刷 t、无效存档时 prompt 预填为 ''）。实测：`vitest run` 全量 37 文件 212 例全绿、`tsc --noEmit` 通过、`npm run build` 通过。
  - 注：与固件侧 DC 顶栏 ZCode 按钮的同款宽容归一化（`zcodeRemoteNormalize`）语义对齐；安全红线不变——真实远程链接是凭证，测试中仅出现占位示例。

## 2026-09-06 (194)

- feat(nav): 「ZCode」远控入口点击即新鲜、正常点击零弹框——单击用已存凭证现拼带全新时间戳的远控链接，复制到剪贴板后直接新标签打开，并后台唤醒 PC 上的 Z Code 桌面端
  - 背景：(193) 的远控链接入口是原样打开 localStorage 里保存的链接，但链接里的 `t` 生成时间戳会过期（z.ai 远控页明示"不要复用旧复制的链接"），旧链接打开即显示「手机连接已失效」；无存档时还会 prompt 弹框。远控链接形如 `https://zcode.z.ai/remote/v4?sid=<设备 sid>&hash=<配对 hash>&t=<生成毫秒戳>&mid=…&name=…&app_version=…`，其中 sid/hash 为持久化设备凭证，`t` 需保持新鲜。本次让每次点击都现拼带全新 `t` 的链接，只有点击后才向 Z Code 发请求，复制到剪贴板再打开，并新增 launcher 唤醒端点确保桌面端在线。
  - `web_ui/frontend/src/components/EnterButtons.tsx`：`ZCodeEntryLink` 改造——新增 `parseRemoteUrl()`（校验 `https://` 且必须含 `sid`/`hash` 参数，裸 `/remote/v4` 一律视为无效）、`buildFreshRemoteUrl()`（用已存链接现拼 `t=Date.now()` 的新鲜 URL，无存档/参数不全返回 null）、`copyRemoteUrl()`（clipboard API + textarea/execCommand 降级，失败不阻塞）；单击去抖后走「buildFreshRemoteUrl → 无则 prompt（预填当前存档）→ 复制 + `window.open(fresh,'_blank','noopener')` + fire-and-forget `launchZcodeRemote()` 唤醒桌面端」，正常点击零弹框；双击重新录入不变。保存成功的当次也按 fresh-t 重建后打开。
  - `web_ui/frontend/src/services/api.ts`：新增 `launchZcodeRemote()`（POST `/api/launch/zcode-remote`，validateStatus 全放行）。
  - `web_ui/backend/routers/launch.py`：新增 `/zcode-remote` 转发路由；`_post_to_launcher`/`_forward_launch` 增加 `timeout_s` 参数（缺省仍为 `FORWARD_TIMEOUT_S` 125s，zcode-remote 用 10s 短超时——唤醒是即时动作）。
  - `donkeycar/launcher/server.py`：新增 `_handle_launch_zcode_remote`（POST `/api/launch/zcode-remote`，带 CORS 头）——扫 `/proc` 判断 Z Code 桌面端进程（`.zcode-app/zcode`）在否；不在则 `subprocess.Popen(..., start_new_session=True)` detached 拉起 `Path.home()/".zcode-app/zcode"`（动态推导不硬编码，DISPLAY 环境兜底 `:0`），靠桌面端 App 启动自愈恢复上次开启的 Web 远控会话；二进制不存在 400、拉起 OSError 500；返回 `{"status":"ok","running":...,"started":...}`。
  - i18n `web_ui/frontend/src/i18n/messages/common.ts`：`zcodeTitle`/`zcodePrompt`/`zcodeInvalid` 中英词条更新（引导粘贴桌面端「Copy link」完整链接；无效文案明确须含 sid/hash）。
  - 测试同步：`EnterButtons.test.tsx` ZCode 块改写为 10 例（无存档 prompt+保存+打开 fresh-t 副本、有存档零弹框打开 fresh-t 重建链接、点击复制剪贴板、唤醒失败仍打开、双击重录且旧链接被去抖抑制、非 https 拒存、缺 sid/hash 裸链接拒存、存档缺参数回退 prompt、取消无动作、title 断言）；`web_ui/backend/tests/test_launch.py` 3 处 fake 签名同步 `timeout_s` + 新增 zcode-remote 短超时转发用例 + 路由注册断言；新增 `tests/test_launcher_zcode_remote.py` 5 例（已在运行不重复拉起/未运行 detached 拉起含 DISPLAY 兜底/二进制缺失 400/拉起 OSError 500/路径动态 home 栅栏）。实测：`pytest tests/ -k launcher` 184 passed、`pytest web_ui/backend/tests/` 258 passed、前端 `vitest run` 37 文件 209 例全绿、`tsc --noEmit` 通过、`npm run build` 通过。
  - 注：安全红线——真实远程链接是凭证，只存浏览器 localStorage，代码与测试中仅出现占位示例；Firmware 侧同款改造为 v1.8.69（DC 顶栏 ZCode 按钮）。
  - 已知限制：运行中的 8090 launcher 实例仍为他人 worktree 旧码，唤醒端点待合并 Tony 并重部署 launcher 后生效；前端对该端点失败静默，不影响跳转。

## 2026-09-06 (193)

- feat(nav): 导航区「ZCode」入口行为替换为远程控制链接跳转——不再新增独立入口，复用旧 ZCode 按钮（标签/图标/样式不变），单击打开 localStorage 链接、双击重录
  - 背景：(192) 以独立「ZCode 远程」按钮上线后，用户明确不要新增按钮，要求把旧「ZCode」入口（原 launcher 网页终端 `/terminal?cmd=zcode`）的行为直接替换为远程链接跳转。交互规格不变：单击读 localStorage `zcodeRemoteUrl`——有值 `window.open(url, '_blank', 'noopener')`，无值 `window.prompt` 录入（校验 `https://` 开头，非法输入 alert 且不保存）后打开；双击重新 prompt 更新；单击 300ms 去抖避免双击误开旧链接。
  - `web_ui/frontend/src/components/EnterButtons.tsx`：`ZCodeEntryLink` 由 `useLauncherEntry(launchZcode)` 改为本地 localStorage/prompt 逻辑（导出 `ZCODE_REMOTE_STORAGE_KEY`，Code2 图标与 `entryLinkCls` 不变）；删除 `launchZcode` 引用（`services/api.ts` 的封装保留未动，launcher 端点仍在）。
  - 删除 (192) 引入的独立组件：`ZcodeRemoteLink.tsx` / `ZcodeRemoteLink.test.tsx` 删除，`Layout.tsx` 两处引用与 import 撤除（Layout 恢复原状），i18n `common.zcodeRemote.*` 词条撤除。
  - i18n `web_ui/frontend/src/i18n/messages/common.ts`：`common.enterButtons.zcodeTitle` 改为「单击打开 ZCode 远程控制，双击更新链接」/英文对应文案；新增 `zcodePrompt`/`zcodeInvalid` 中英文案；移除不再使用的 `zcodeStarting`/`zcodeFailed`/`zcodeNetworkError`。
  - 测试同步：`EnterButtons.test.tsx` 的 `ZCodeEntryLink` 旧 launcher 行为 2 例替换为新行为 6 例（title 提示、无链接 prompt+保存+打开、有链接直接打开不 prompt、双击重录且旧链接被去抖抑制、非 https alert 不保存不打开、取消 prompt 无动作），并清理 mock 中的 `launchZcode`。实测：`npm run check`（tsc）通过、`vitest run` 全量 37 文件 205 例全绿、`npm run build` 通过。
  - 注：仅 DD 前端改动，无需 OTA；安全红线——真实远程链接是凭证，代码与测试中仅出现占位示例 `https://zcode.z.ai/remote/v4`。

## 2026-09-06 (192)

- feat(nav): 导航区新增「ZCode 远程」入口——单击新标签页打开 localStorage 中的 ZCode 远程控制链接，双击重新录入；与 Firmware Web Console 侧统一交互规格
  - 背景：ZCode 桌面端可生成「远程控制」链接（形如 `https://zcode.z.ai/remote/v4#配对凭证`，链接本身即凭证），用户希望在 DD 网页导航一键打开。链接只存浏览器 localStorage（键 `zcodeRemoteUrl`），绝不入库。
  - 前端 `web_ui/frontend/src/components/ZcodeRemoteLink.tsx`（新增）：复用 EnterButtons 的 `entryLinkCls` 弱化高级入口样式（Satellite 图标）；单击读 localStorage——有值 `window.open(url, '_blank', 'noopener')`，无值 `window.prompt` 录入（校验 `https://` 开头，非法输入 alert 且不保存）后打开；双击重新 prompt 更新；单击动作 300ms 去抖，避免双击更新时先误开旧链接，组件卸载清理定时器。
  - `web_ui/frontend/src/components/Layout.tsx`：桌面导航行与手机汉堡菜单的既有 ZCode（网页终端）入口之后各加一处。
  - i18n `web_ui/frontend/src/i18n/messages/common.ts`：新增 `common.zcodeRemote.*` 中英文案（label/title/prompt/invalid），title 写明「单击打开 ZCode 远程控制，双击更新链接」。
  - 测试同步：`web_ui/frontend/src/components/ZcodeRemoteLink.test.tsx`（新增 6 例：无链接 prompt+保存+打开、有链接直接打开不 prompt、双击重新录入且旧链接不被打开、非法输入 alert 不保存不打开、取消 prompt 无动作、弱化样式与 title 断言）。实测：`npm run check`（tsc）通过、`vitest run` 全量 38 文件 207 例全绿、`npm run build` 通过。
  - 注：仅 DD 前端改动，本仓库无固件内容、无需 OTA；安全红线——真实远程链接是凭证，代码与测试中仅出现占位示例 `https://zcode.z.ai/remote/v4`。

## 2026-09-06 (191)

- fix(launcher): DSH 局域网设置页/模型选择修复——新增设置镜像回环门自愈补丁，根治「加载提供方目录失败： settings are unavailable in this browser」（issue #164 后续）
  - 根因：8.18 的栅栏补丁只放宽了服务端（`dsh-client-connection/lib/index.js` 的 `PRIVILEGED_METHODS` 空信任表→trustedHosts），但 `dsh-client-ui-settings/lib/client.js` 前端还有一道门——共享设置镜像 `SettingsDescribeMirror` 与命名空间作用域 `SettingsScopeController` 按 `connection.isLoopback ? "host" : "memory"` 选持久化模式（上游假定 settings RPC 仅回环可达）；局域网浏览器落 `"memory"` 后镜像初始即 unavailable、`ensure()` 空转、永不发起 `settings.describe`，`dsh-client-ui-settings-models` 的 `load()` 在 `mirrored.view === void 0` 时抛出该报错。dsh 8.21 重装（0.1.1-rc.2）后栅栏补丁自愈重打仍正常（服务端 LAN Host curl `settings.describe`/`llm.providers` 实测 200），前端门从未被补过，本次复发即它所致。
  - `donkeycar/launcher/dsh_web.py`：新增 `_patch_settings_mirror_gate()`——把前端三目 `connection.isLoopback ? "host" : "memory"` 强制为 host（`(true) /* [donkey-launcher] ... */ ? "host" : "memory"`，内联注释作幂等标记），文件内镜像与作用域两处一次替换；配套 `_ui_settings_client_path()`（同 realpath 布局定位 `dsh-client-ui-settings/lib/client.js`）与 `_PATCH_GATE_OLD/_PATCH_GATE_NEW` 常量；在 `launch_dsh_web` 冷启动路径既有两个补丁后追加调用；幂等（已打跳过）、升级还原后自动重打（未命中仅告警）、失败只告警不抛。安全边界不扩大：非 trusted-host 仍被服务端栅栏 403，前端只是让 trusted-host 浏览器用上服务端本就放行的 RPC。模块 docstring 同步补第三条补丁说明。
  - 实机验证：本机已装 dsh 的 `dsh-client-ui-settings/lib/client.js` 按同款替换就地补丁（2 处，留 `.donkey-bak` 备份），运行中实例立即生效——served `/plugins/@deepseek-ai/dsh-client-ui-settings/client.js` 的 rev 自动更新（`5d1695c62b38`→`a47a350fa5f5`）、旧片段归零，浏览器硬刷新即可用，dsh web 无需重启。
  - 测试同步：`tests/test_launcher_dsh_web.py` 新增 `TestPatchSettingsMirrorGate` 5 例（两处一并替换/幂等/锚点未命中不动文件/缺包跳过/launch 冷启动调用时机）。实测：`pytest tests/test_launcher_dsh_web.py` 45 passed；`pytest tests/ -k launcher` 179 passed。
  - 注：仅 DD 改动（launcher 启动补丁），Firmware 无改动、无需 OTA；`dsh-client-ui-settings-general` 的 raw 文档编辑器与 `dsh-client-ui-deliverables` 的 `canOpenPath` 回环门为上游有意设计，保留不动。

## 2026-09-05 (190)

- feat(tub): TM 录制视频库新增「AI 清理」——启发式自动识别「碰撞后倒车」片段，扫描 → 清单确认 → 批量软删除 (fixes #373)
  - 背景：录制数据中「碰撞后倒车」片段对训练有害，此前只能在 Tub Editor 人工逐段框选删除，tub 一多批量清理成本高。
  - 后端 `web_ui/backend/ai_clean_engine.py`（新增）：识别器独立成模块（`CollisionReverseHeuristic` + `AiCleanConfig` 阈值 dataclass + `CleanSegment`），接口 `detect(records) -> List[CleanSegment]`，以后可直接换成模型实现。规则：连续 ≥3 帧 throttle ≤ -0.05 判倒车段；要求前置碰撞特征（急停后倒车：40 帧内有急停帧且急停前有正向行驶，锚点回溯到停稳区间首帧；或直接坠入倒车）；边界前后各扩 5 帧圈入碰撞瞬间与恢复起步；间隔 ≤10 帧相邻片段合并；按 `_session_id` 分段识别、跨会话不关联；油门取 `user/throttle`，缺失回退 `pilot/throttle`，再缺失不虚构。纯倒车、正常行驶、急停不倒车均不命中。
  - 后端 `web_ui/backend/routers/tub.py`：新增 `GET /api/tub/ai_clean/candidates`（列出当前及兄弟 tub 供勾选批量范围）、`POST /api/tub/ai_clean/scan`（批量扫描返回每 tub 待删片段：起止帧/帧数/原因，单 tub 失败不拖垮整批）、`POST /api/tub/ai_clean/execute`（复用 manifest 软删除 `Tub.delete_records`，与 TE 框选删除同一机制、可 restore；影响当前全局已加载 tub 时重载同步）。
  - 前端：`web_ui/frontend/src/services/api.ts` 新增三个接口封装；`web_ui/frontend/src/components/AiCleanModal.tsx`（新增）三步弹窗——勾选 tub 范围（默认当前 tub）→ 扫描 → 待删片段清单（每 tub 几段/几帧、每段起止帧+原因+碰撞帧，可按 tub 勾选）→ 确认批量删除 → 结果反馈；`web_ui/frontend/src/components/TubLibrary.tsx` 录制视频库卡片头部新增「AI 清理」入口（Sparkles 图标），执行成功后刷新列表与当前 tub；i18n `web_ui/frontend/src/i18n/messages/aiclean.ts`（新增，zh/en 全套）+ `messages/index.ts` 注册。
  - 测试同步：`web_ui/backend/tests/test_tub_ai_clean.py`（新增 20 例：碰撞后倒车/纯倒车/正常行驶/急停不倒车/短倒车误触/超时倒车不关联/双碰撞/合并/会话边界/pilot 回退/字段缺失/边界截断 + 7 项 API 测试含 manifest 一致性与全局 tub 同步）。实测：后端全量 `pytest web_ui/backend/tests/` 250 passed；前端 `npm run build` 通过、`vitest run TubLibrary/TubEditor*` 16 passed；真实数据冒烟（5353 存活帧识别出 1 段 119 帧急停后倒车，人工核对油门曲线判断正确，未触碰原始数据）。
  - 遗留：识别器默认阈值按实车 ~20Hz 标定（常量注释注明），模拟器 60Hz 数据可经 `AiCleanConfig` 调参，前端目前固定用默认阈值。
  - 注：仅 DD 改动，Firmware 无改动、无需 OTA。

## 2026-09-05 (189)

- fix(trainer): macOS 远端训练禁用 Metal GPU 回退 CPU float32——修 loss 曲线尖峰、val 卡退化水平不收敛 (fixes #370)
  - 根因：tensorflow-metal 插件在 Apple Silicon 上 float32 下亦有已知数值 bug（上游 keras-team/tf-keras#140 佐证）。证据链：① 9-4 异常模型（M6Q0/KZOG/8PS1）全部产自 Mac (mypc) 远端训练，8 月正常曲线全部产自本机训练；② 8PS1 的 val 卡死值 ~0.37 与本机 7051 条数据的"预测均值"退化水平 `var(angle)+var(throttle)=0.3842` 精确吻合——Mac 上模型几乎没学到东西；③ 同数据同代码在本机 CPU（TF 2.15.1）复跑 14 epoch，loss 0.276→0.048、val_loss 0.249→0.028 平滑单调下降——学习率、数据质量、loss 统计口径全部证伪；④ 远端 Mac 跑的 PyPI `donkeydrifter==0.1.0` 与 Tony 的训练行为逐行一致（唯一差异 fp16 门控已被既有远程补丁等价覆盖），排除旧代码嫌疑。
  - `donkeycar/templates/train.py`：darwin 且有 GPU 时 `tf.config.set_visible_devices([], 'GPU')`，隐藏 Metal GPU 回退 CPU float32（模型小、CPU 几分钟可训完，正确性优先）；对未来新装的远端 env 生效。
  - `donkeycar/management/train_online.py`：`_patch_remote_train_py_if_macos()` 的 sed 把启用 fp16 的 `mixed_precision.set_global_policy(...)` 行直接替换为 `tf.config.set_visible_devices([], "GPU")`——一次补丁同时拿掉 fp16 与 Metal GPU，存量远端 env 立即生效；旧模板的误导性 print 一并替换；续训路径（remote_resume_train.py import 同一 train.py）自动覆盖。已对旧（0.1.0）/新两版模板干跑 sed 验证（py_compile 通过），新模板被替换行位于 darwin 不会进入的分支，文本替换无害。
  - 测试同步：`tests/test_train_template_fp16.py` 补 macOS GPU 禁用断言；`tests/test_online_trainer_workspace.py` 断言 sed 含 `set_visible_devices`。实测：`pytest tests/test_train_template_fp16.py tests/test_online_trainer_workspace.py` 15 passed；`pytest web_ui/backend/tests/` 230 passed；`pytest tests/` 274 passed；本机 CPU 端到端完整训练复现健康收敛曲线。
  - 注：仅 macOS 远端训练路径受影响，本机 Web UI 无感知，无需本机部署；Firmware 无改动、无需 OTA。真闭环待用户 Mac 重训验证（sed 补丁随下次 createcar 自动打上）。

## 2026-09-05 (188)

- feat(models): 一键导入模型扩展至 .h5/.savedmodel 并新增 Pilot Arena 入口——外部模型导入后入模型列表，可用于 PA 推理与 Drive 自动驾驶选择 (fixes #374)
  - 背景：(185) 已提供 Trainer 模型卡片的 .tflite 导入按钮，但 issue #374 要求的 `.h5`/`.savedmodel` 与 Pilot Arena 入口缺失；且 Trainer `GET /models` 只列 `.tflite`（Drive 页模型选择复用该接口），PA `/arena/models` 只认文件——`.savedmodel` 实为目录形式（`saved_model.pb` + `variables/`），永远扫不到。
  - 后端 `web_ui/backend/routers/trainer.py`：`POST /api/trainer/models/import` 扩展为接受 `.tflite`/`.h5` 单文件与 `.zip`（SavedModel 打包）——zip 解压为 `models/<名>.savedmodel/` 目录，剥离单一顶层目录、强制校验含 `saved_model.pb`、zip-slip 防护、重名 409、失败不留残留目录；`GET /models` 新增列出 `.h5` 与 `.savedmodel` 目录（`type: file/dir` 区分，目录大小递归汇总）——导入后立即出现在 Trainer 列表，Drive 页自动能选；`download` 扩展到 `.h5`；`delete` 支持 `.h5` 与 `.savedmodel` 目录（`shutil.rmtree`），关联 `.png`/`_meta.json` 一并清理。
  - 后端 `web_ui/backend/routers/arena.py`：`/arena/models` 命中 `.savedmodel` 目录（在白名单内时）；`pilots/load` 允许目录路径（SavedModel 加载由 donkeycar `get_model_by_type` 原生支持）。
  - 前端 `web_ui/frontend/src/pages/PilotArenaPage.tsx`：「扫描模型」旁新增「导入模型」按钮 + 隐藏 file input（按 viewer 维度 ref），上传成功后 `refreshModels` 立即刷新该 viewer 的模型列表，错误走 `viewer.error` 展示；`web_ui/frontend/src/components/trainer/ModelsList.tsx`：文件选择 `accept` 放宽为 `.tflite,.h5,.zip`；i18n `web_ui/frontend/src/i18n/messages/arena.ts` 新增 `arena.importModel`/`arena.importing` 中英文案。
  - 测试同步：`tests/test_trainer_models.py` 原「拒绝 .h5」改为「拒绝 .txt」，新增 .h5 上传→列表出现、SavedModel zip→解压成目录且列表 `type=dir`、无 `saved_model.pb` 的 zip 400、zip-slip 400、SavedModel 重名 409；`tests/test_arena.py` 新增 SavedModel 目录出现在 arena 列表、`load_pilot` 接受目录。实测：后端 `pytest test_trainer_models.py test_arena.py` 24 passed；前端 `npm run build` 通过。
  - 已知边界：`.savedmodel` 目录暂不支持下载（400 提示）；zip=SavedModel 约定目前由后端报错文案传达。
  - 注：仅 DD 改动，Firmware 无改动、无需 OTA。

## 2026-09-05 (187)

- feat(drive): Drive 输入源新增「ESP32 手柄」——复用车端固件上行的 rc/steering、rc/throttle 通道，经与现有输入源完全相同的 60Hz 控制循环驱动车辆，录制链路行为一致 (fixes #371)
  - 背景：Drive 页输入源此前只有 joystick/keyboard/gamepad/gyro 四种，无法用车端 ESP32 上的实体手柄/遥控直接驾驶。固件本就上行 rc 通道：ESP32 串口 `T<t>S<s>` 帧 → 车端 `ArdRc` part 发布 `rc/steering`、`rc/throttle`（-1..1）→ `DriveApiBridge` 以 `rc_steering`/`rc_throttle` 随遥测上行 → 后端 `web_ui/backend/routers/drive.py:564` 原样广播 → 前端 `useDriveWebsocket` 的 `Telemetry` 接口本就有这两个字段。方案为纯前端透传：选中后把最新 rc 值送进同一条控制/录制链路，后端与 launcher 零改动。
  - `web_ui/frontend/src/components/drive/InputSourceSelector.tsx`：`InputSource` 联合类型新增 `'esp32'`，SOURCES 增加 Cpu 图标选项；不做禁用逻辑（与键盘一致），无数据时输出 0。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：新增 `esp32Ref`（缓存 rc 最新值 + `updatedAt`），`handleTelemetry` 收到 rc 字段即更新；`getCurrentControl()` 顶部新增 esp32 分支——选中后由 rc 通道唯一驱动（不与其它输入合并，避免切换瞬间残留旧油门）；断流安全：超过 `ESP32_RC_STALE_MS = 500`ms 无 rc 数据（车离线/固件未上行）输出 0/0，不沿用旧油门。UI 显示复用既有 50Hz 同步的 ControlBars/VerticalThrottleBar。
  - `web_ui/frontend/src/i18n/messages/drive.ts`：新增中文「ESP32 手柄」/ 英文「ESP32 Gamepad」。
  - 测试同步：`web_ui/frontend/src/components/drive/InputSourceSelector.test.tsx` 悬浮展开断言补 ESP32 选项 + 新增「可选择 ESP32 手柄输入源」用例；vitest 该文件 8/8 通过；`npm run build`（tsc -b && vite build）通过。无 Python 改动。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-09-05 (186)

- feat(models): 收录实车训练模型 DKG-1（TFLite）——仓库内归档分发，供 Pilot Arena opt-in 真实模型集成测试等环境取用
  - 背景：`DKG-1.tflite` 为 linear 双头 pilot（输入 120×160×3 RGB，两个 [1,1] 输出头分别给方向/油门，3,273,072 字节），此前仅存于本机 `mycar/models/`（非 git 管理）；main 分支 opt-in 集成测试 `web_ui/backend/tests/integration/test_arena_real_model.py` 依赖本机存在该模型，换机/新环境无从获取。应用户要求收录进仓库归档。
  - `models/DKG-1.tflite`（新建 `models/` 目录）：与本机 `mycar/models/DKG-1.tflite` 逐字节一致（md5 `39270f5baab386be59f51312f1e3277e`）。
  - 隐私自查：`strings` 扫描仅含 TFLite 元数据与层名（`TFL3`/`serving_default`/`img_in`/`n_outputs0`/`n_outputs1`、`min_runtime_version 2.15.1`），无 SSID/密码/内网 IP/本机绝对路径/真实邮箱。
  - 说明：该模型为外部提供的训练产物、不含训练 history，故无配套 loss 曲线图与 `_meta.json`；DD 训练页模型列表中不显示 loss 预览属预期（`trainer.py` 的 `list_models` 按同名 `.png`/`_meta.json` 关联）。
  - 测试同步：纯二进制归档、无代码改动，无需新增测试。
  - 注：仅 DD 仓库改动，Firmware 无改动、无需 OTA；不触及 web 前后端运行代码，无需本机部署。

## 2026-09-04 (185)

- feat(trainer): 「已训练模型」卡片新增「导入模型」按钮——上传本地 .tflite 模型到当前项目 models/ 目录，列表自动刷新后可下载 / 加载到车端
  - 背景：模型卡片已有「下载 / 加载到车端 / 复制路径 / 删除」，唯独缺「导入（上传）」，本地模型只能手工拷文件。
  - 后端 `web_ui/backend/routers/trainer.py`：新增 `POST /api/trainer/models/import`（`UploadFile` + `working_dir` Form），`os.path.basename` 去路径防目录穿越、仅允许 `.tflite`、自动创建 `models/`、同名返回 409 不静默覆盖、分块落盘，返回 `{status,name,path,size}`；`working_dir` 解析与 `list_models` 一致，保证上传位置 = 列表读取位置；fastapi import 增补 `UploadFile/File/Form`。
  - 前端 `web_ui/frontend/src/services/api.ts`：新增 `importModel(file, workingDir?)`，`FormData` 传 `file` + `working_dir`，不手动设 Content-Type（axios 对 FormData 在浏览器侧自动补 multipart boundary）。
  - 前端 `web_ui/frontend/src/components/trainer/ModelsList.tsx`：头部新增「导入模型」按钮（Upload 图标）+ 隐藏 `<input type="file" accept=".tflite">`，选择后调 `importModel` 并 `refresh`；导入中禁用按钮、失败 `alert` 后端 detail。
  - i18n `web_ui/frontend/src/i18n/messages/trainer.ts`：新增 `trainer.importModel` / `trainer.importing` / `trainer.importFailed` 中英文案。
  - 测试同步：后端新增 `web_ui/backend/tests/test_trainer_models.py`（4 例：成功落盘 / 拒绝非 .tflite / 重名 409 且原文件不覆盖 / 路径穿越文件名净化）。
  - 实测：后端 `pytest tests/test_trainer*.py tests/test_connector.py -q` 122 passed；前端 `npm run check`（tsc -b）无错、`npm run build` 通过。仅 DD 后端/前端改动，Firmware 无改动、无需 OTA。

## 2026-09-04 (184)

- fix(trainer): 远程训练补齐模型配置——「我这台电脑」(Mac/mypc) 模式恢复模型名称输入并新增模型类型选择，云端模式同步获得
  - 背景：用户反馈 Mac 上训练时没有选择模型配置的地方（输入模型名称、选择类型）。根因有二：① (171) myPC 体验包给 `RemoteConfigForm` 引入 `compact` 模式时把「模型名称」连同 remoteDirBase/pythonPath 一起藏进了 `!compact` 块，mypc 模式下模型名称无处可填；② 远程训练命令的模型类型一直硬编码 `--type linear`，前端没有任何远程模式可选类型。
  - `web_ui/frontend/src/components/trainer/modelTypes.ts`（新建）：抽出 `MODEL_TYPES` 共享常量（linear/categorical/rnn/imu/behavior/localizer/3d），`LocalConfigForm.tsx` 删除本地同名常量改为引用，杜绝两份列表漂移。
  - `web_ui/frontend/src/components/trainer/RemoteConfigForm.tsx`：「模型名称」输入框移出 `!compact` 块（compact 与完整模式都显示，带占位符），旁新增「模型类型」下拉（两列 grid）；新增必填 props `modelType`/`onModelTypeChange`；remoteDirBase/pythonPath 维持仅完整（云端）模式显示不变（mypc 由环境探测自动填 pythonPath）。i18n 复用既有 `trainer.modelName`/`trainer.modelType` 键，无新增文案。
  - `web_ui/frontend/src/store/useStore.ts`：`TrainerOnlineConfig`（`TrainerMyPcConfig` 继承之）新增 `modelType: string`，online/mypc 两处默认值 `'linear'`，随 persist 持久化。
  - `web_ui/frontend/src/pages/TrainerPage.tsx`：mypc 与 online 两个 `RemoteConfigForm` 实例接线 `modelType`；挂载加载 `getTrainerConfig` 回填 `model_type`（mypc 侧保留用户已改值）。
  - `web_ui/frontend/src/hooks/useTrainingJob.ts`：`startSshTraining` 持久化 conf 时带上 `model_type: cfg.modelType`；`services/api.ts` 的 `TrainerConfig` 接口同步可选 `model_type`。
  - `web_ui/backend/routers/trainer.py`：`TrainerConfig` 模型新增 `model_type: str = "linear"`；GET `/api/trainer/config` 返回 `model_type`（缺省 linear），POST 写入 `[Remote] model_type`。
  - `web_ui/backend/web_online_trainer.py`：`run_remote_training` 与 `run_resume` 的训练/续训命令 `--type` 改为读 conf 的 `model_type`（缺省 `linear`），替换两处硬编码；`remote_resume_train.py` 本就支持 `--type` 无需改。
  - `web_ui/backend/train_my_pc.conf.example`：`[Remote]` 增加 `model_type = linear` 示例行。
  - 兼容性：不配置时默认 `linear`，与既有命令逐字一致；旧 conf 无 `model_type` 键不受影响。
  - 测试同步：后端新建 `tests/test_trainer_model_type.py`（5 例：训练命令用配置类型 / 缺省 linear / 续训命令用配置类型且 `--transfer` 正确 / config 端点 model_type 读写回路 / 旧配置缺键回退 linear）；前端 `RemoteConfigForm.test.tsx` 补 compact 模式 3 例（模型名称输入联动 / 模型类型下拉选项与联动 / compact 不显示远程目录）。实测：后端 `pytest tests/ -q` 220 passed；前端 `vitest run` 32 文件 173 passed、`npm run build`（`tsc -b`）通过。仅 DD 改动，Firmware 无改动、无需 OTA。

## 2026-09-04 (183)

- perf(tub-library): 录制视频库回放第四轮冲刺 60 FPS——同页 TubEditor 播放期零 chart 重绘 + 零 re-render（播放竖线改 DOM 叠加层），预取图片 decode 预解码
  - 背景：回放帧率三轮优化（(121) 播放绕过 React 直画 canvas、(125) 去热路径多余 setState、(162) 墙钟调度 + 后端 /tub/image 线程池/缓存）后 FPS 角标仍远低于 60。本轮定位剩余瓶颈不在播放器本身，而在同页（TM 页）的 TubEditor 吃满主线程：① 组件级 `useStore(state => state.currentIndex)` 订阅播放位置（播放期 ~10Hz 写入）→ 整棵 1800 行编辑器树高频 re-render，且 `options`/`plugins` 引用随 render 变化连带 react-chartjs-2 chart.update；② 索引变化经 `markPlaybackActive` 续期让图表渲染循环 60Hz 持续 `chart.update('none')` 全量重绘（~1000+ 点 × 2 数据集全 layout）——合计每秒约 70 次图表重绘 + 10 次大组件 reconciliation，TubLibrary 播放 rAF 被饿死掉帧。
  - `web_ui/frontend/src/components/TubEditor.tsx`：
    - 播放竖线（红色虚线 playhead）由 chart.js afterDraw 插件 canvas 绘制改为 DOM 叠加层（`playheadRef`，2px 虚线 + 两端圆点、深浅主题配色与出视口隐藏语义均不变）：新增 `positionPlayhead()` 经 `chart.scales.x.getPixelForValue` 换算后直接写叠加层 style；索引变化在 store subscribe 回调里直写 DOM（零 chart.update、零 re-render）；chart 因数据/缩放/主题/resize 重绘后由插件 afterDraw 顺带 `positionPlayhead()` 对齐，无需逐一跟踪 layout 变化。
    - 删除组件级 `currentIndex` 订阅与 `markPlaybackActive`/`playbackActivityUntilRef` 机制：滑块位置同步并入 subscribe 回调（非受控滑块经 ref 直写 DOM）；视口自动跟随抽为 `followPlayheadViewport()`（subscribe 回调与缩放/滚动/数据 effect 两路驱动，语义不变），仅真正翻页才 `setScrollProgress` 触发 re-render；滑块 `defaultValue` 改读 `useStore.getState().currentIndex`。
    - 图表渲染循环仅保留选区跑马灯/悬停/数据变化路径，点击图表查看帧的悬停重绘不受影响。
  - `web_ui/frontend/src/components/TubLibrary.tsx`：预取 `img.onload` 后追加 `img.decode()` 预解码——帧到期时 drawImage 不再触发主线程同步 JPEG 解码；播放调度/预取窗口/FPS 角标语义不动。
  - 测试同步：新建 `web_ui/frontend/src/components/TubEditor.playhead.test.tsx` 3 例（与 (178) 拖拽框选的 `TubEditor.test.tsx` 并存，其假 chart 补 `getPixelForValue` 适配叠加层）（索引变化零 chart.update + 叠加层位置/显隐 + 滑块直写同步；点击图表仍恰好一次重绘）；`TubLibrary.test.tsx` 新增 1 例（预取 onload 后调用 decode 预解码）。前端 `vitest run` 31 文件 163 项、`tsc -b`、`npm run build` 全绿；后端无改动。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-09-04 (182)

- fix(trainer): 修复训练中刷新页面后看不到训练进度
  - 根因：训练任务状态（job_id/进度/日志）只存在前端 zustand 内存 `trainingJob`，`partialize` 只持久化配置、不含当前任务；刷新后 React 重新挂载，`trainingJob` 回到 null，前端既不知道有在跑任务、也不重连 SSE，`ProgressPanel` 显示「空闲」。后端 `job_manager` 是内存单例（页面刷新不影响）、`/trainer/train/{id}/status` 本就返回完整进度快照，故最小修复落在前端。
  - `web_ui/frontend/src/store/useStore.ts`：新增持久化字段 `activeTraining: { id: string; mode: TrainingJob['mode'] } | null` + `setActiveTraining`/`clearActiveTraining`；`finishTrainingJob` 同步清空 `activeTraining`；`partialize` 白名单加入 `activeTraining`（刷新后可读回正在训练的任务 id+模式）。
  - `web_ui/frontend/src/hooks/useTrainingJob.ts`：新增挂载恢复 effect（ref 防 StrictMode 双跑）——读 `activeTraining`，`getJobStatus` 拉进度快照重建 `TrainingJob`（logs 先置空），`status === 'running'` 时 `connectSSE` 重连继续收实时事件，否则清空 `activeTraining` 展示终态；请求失败则清掉失效 id 回到空闲态。`startLocal`/`startSshTraining` 拿到 `job_id` 后 `setActiveTraining` 记录，供下次刷新恢复。
  - 测试：`web_ui/frontend/src/store/useStore.test.ts` 新增 3 例（setActiveTraining / clearActiveTraining / finishTrainingJob 同步清空）；新建 `web_ui/frontend/src/hooks/useTrainingJob.test.ts` 4 例（running 恢复+重连 SSE / 终态展示并清空 / 失效清空 / 无 activeTraining 不请求）。
  - 实测：`tsc -b --noEmit` 无错、`vitest run` 34 文件 183 passed（含新增 7 例）。仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-09-04 (181)

- fix(tui): TUI Drive 复用已有 Web UI 实例时自动打开浏览器，并修正车进程提示 URL 端口
  - 背景：复用实例路径（issue #127）`web_cmd=None` 不经过 `donkey web --open`，TUI 自身也无任何 `webbrowser.open`，导致用户选 Drive 后浏览器不弹出（新起实例路径正常）。车进程 `manage.py drive` 打印的「请打开浏览器访问」提示又因 `DriveApiBridge.web_console_url()` 在未设 `DRIVE_WEB_CONSOLE_URL` 时硬编码回落 `:5188`，指向无人监听的端口（生产模式前端由后端托管，实际在 :8000）。
  - `donkeycar/management/tui.py`（`DriveCommand.execute`）：复用实例时由 TUI 直接 `webbrowser.open` 打开 `http://localhost:<frontend_port>/#/drive`（实例刚经 `find_live_instance()` 探测存活，端口必在监听，无需再等待）；新起实例路径保持不变（仍由 `donkey web --open` 打开，TUI 不重复打开）。车进程环境新增注入 `DRIVE_WEB_CONSOLE_URL=http://localhost:<frontend_port>`（复用路径取实例登记端口，新起路径生产模式取后端端口；用户已显式设置时不覆盖，`setdefault` 语义），使打印的提示与实际监听端口一致。
  - 测试同步（`donkeycar/tests/test_tui_drive.py`）：新增 autouse 隔离 fixture——本机可能有存活实例登记（`~/.donkeycar/webui.json`）与运行中车进程（`~/.donkeycar/drive.pid`），不隔离时测试会误杀真实车进程、误删 PID 记录，且「新起实例」断言会被复用路径顶掉；fixture 将 `find_live_instance` 默认置 None、`kill_previous_car_processes`/`write_drive_pids`/`remove_drive_pid_file` 置空，需要复用路径的用例自行覆盖。新增 3 例：复用实例打开正确 URL 且只起车进程、注入正确的 `DRIVE_WEB_CONSOLE_URL`；新起实例时 TUI 不开浏览器（留给 `--open`）且提示端口=后端端口；用户已设 `DRIVE_WEB_CONSOLE_URL` 不被覆盖。顺手修复 2 例既有失败：`9a630826`（#127）把 `execute()` 改为 `choose_available_backend_port(8000)` 带参调用后，既有 fake `lambda self: 8000` 签名未跟进而 TypeError，补齐形参。
  - 实测：`pytest donkeycar/tests/test_tui_drive.py donkeycar/tests/test_tui_web_command.py` 15 passed。`donkeycar/tests/test_web_command.py` 6 例失败为 Tony 既有问题（`#135` 生产构建路径改用 `subprocess.run` 而 fake 只实现 `Popen`，`FakeProcess` 不支持上下文管理器），在 origin/Tony 原样复现，与本次改动无关、未动。
  - 仅 TUI/CLI 侧改动，不影响 8000 在线实例页面，无需重建 dist；Firmware 无改动、无需 OTA。

## 2026-09-04 (180)

- fix(datastore, web_ui): 修复 tub sessions 列表只读打开 0 字节 rollover catalog 触发 `cannot mmap an empty file` 崩溃（main 侧登记的"待后续跟进"项，参考 main ac863a99 的修法移植到 Tony，非 cherry-pick）
  - 根因：录制在 catalog roll-over 后、第一条记录落盘前就停止（或崩溃）时，会留下已登记进 manifest 的 0 字节 `catalog_N.catalog`；`donkeycar/parts/datastore_v2.py` 的 `Seekable.__init__` 在只读模式下无条件 `mmap.mmap(fileno, length=0)`，空文件抛 `ValueError: cannot mmap an empty file`。`GET /api/tub/sessions`（`web_ui/backend/routers/tub.py` 以 `Tub(path, read_only=True)` 打开并迭代全部 catalog）因此整个接口 500。
  - 修复：`datastore_v2.py` `Seekable.__init__` 改为仅当 `os.path.getsize(file) > 0` 才做 mmap——Tony 侧全部只读打开路径（`Manifest.__init__` 打开最后 catalog、`ManifestIterator` 逐个打开 catalog、底层 `Catalog`/`CatalogMetadata`）都经 `Seekable` 这一个 mmap 点，一处修复即覆盖所有打开路径；空文件回退为普通文本文件读取，`_read_contents`/`readline` 对 0 行内容处理不变。
  - 测试同步（等价移植 main ac863a99 的两个回归测试，Tony 侧接口相同原样适用）：`web_ui/backend/tests/test_tub_sessions.py` 新增 `test_list_sessions_tolerates_empty_rollover_catalog`（写 3 条记录后 `_add_catalog()` 留下空 catalog 再关 tub，sessions 列表须 200 且返回 1 个会话、3 条记录）；`donkeycar/tests/test_datastore_v2.py` 新增 `test_read_only_manifest_with_empty_catalog`（read_only 打开含空 catalog 的 manifest 并迭代不崩溃、读出 3 条记录）。
  - 实测：修复前两个新测试均复现 `ValueError: cannot mmap an empty file`（sessions 端点 500）；修复后 `web_ui/backend` 全套 `pytest tests/ -q` 221 passed、`donkeycar/tests/test_datastore_v2.py + test_tub_v2.py` 9 passed、根 `tests/test_tub_image_cache.py + test_tub_manager_auto_refresh.py` 6 passed。仅 DD 改动，Firmware 无改动、无需 OTA。

## 2026-09-04 (179)

- fix(launcher): dsh/kimi-code-web 启动端点缺省 cwd 去硬编码本机路径——动态推导 `str(Path.home() / "projects")`，内嵌前端不再发送该路径（ZCode 入口 PR #359 收尾时登记的「待单修」项）
  - 根因：`donkeycar/launcher/server.py` 的 `_handle_launch_kimi_code_web` 与 `_handle_launch_dsh` 缺省 cwd 硬编码真实本机用户名绝对路径（公开仓库，入库即泄露）；MENU_HTML 内嵌 JS 的 `launchKimiCodeWeb()`/`launchDshWeb()` 请求体与 `currentProjectPath()` 兜底同样硬编码该串。
  - `donkeycar/launcher/server.py`：两处端点缺省 cwd 字面量 → `cwd = str(Path.home() / "projects")`（与同文件 `_handle_launch_zcode` 的 `Path.home()` 写法同款），两处 docstring/注释同步改写；cwd 不存在仍直接报错、绝不回退的语义不变，issue #168 空体 POST 缺省路径不变。
  - 同文件 MENU_HTML 内嵌 JS：两个启动请求体改为 `JSON.stringify({})`（不传 cwd，由后端动态缺省生效）；`currentProjectPath()` 兜底改为 `'.'`（终端会话当前目录，即 `terminal.py _default_cwd()` 的 `~/projects` 语义，不硬编码本机路径）。
  - 明确未改：`_find_mycar_project` 的 `known_path` mycar 已知搜索路径（属另一问题）与 `donkeycar/launcher/donkeydrifter-launcher.service`（部署模板）。
  - 测试同步：`tests/test_launcher_kimi_web.py`、`tests/test_launcher_dsh_web.py` 缺省 cwd 断言由硬编码串改为 `str(Path.home() / "projects")` 动态比对；新建 `tests/test_launcher_no_hardcoded_paths.py`——逐行扫描 `server.py`，除保留的 `projects/mycar` 已知路径外任何行出现 `/home/<用户>/` 形态本机路径即失败（防回归栅栏，含 MENU_HTML 内嵌 JS；栅栏自身用正则描述、不写入真实用户名）。
  - 实测：`pytest` launcher 相关 10 个测试文件 174 passed（151 + 23，含新增栅栏 1 例）；`python -m py_compile donkeycar/launcher/server.py` 通过。仅 DD 改动，Firmware 无改动、无需 OTA。

## 2026-09-04 (178)

- fix(workflow): 一次收尾修复 DonkeyDrift 侧剩余 6 个 open issue（#360–#365），全部合入 Tony、逐一关闭
  - **#360 ModelsList loss 浮窗→modal**：`web_ui/frontend/src/components/trainer/ModelsList.tsx` 把 loss 曲线从 hover 浮窗改为点击「查看损失曲线」徽章按钮触发的 modal（`data-testid="loss-chart-overlay"`）；`i18n/messages/trainer.ts` 加 `viewLossChart`/`close` 中英。新建 `ModelsList.test.tsx`（6 例全过）。
  - **#361 TubEditor 拖拽框选**：`web_ui/frontend/src/components/TubEditor.tsx` 新增 `DRAG_SELECTION_THRESHOLD_PX=5`、`MIN_SELECTION_DRAFT_WIDTH_PX=2`、`dragStartRef`/`isDragSelectingRef`；mousedown 记按下点、mousemove 超阈值进入拖拽、mouseup/mouseleave 提交、Escape 清理、草稿绘制最小宽；容器加 `data-testid="tub-editor-chart"`。新建 `TubEditor.test.tsx`（4 例全过，需 `useStore.setState({ totalRecords })` 否则 `setSelectionRange` 按默认 0 clamp）。
  - **#362 选模型后带模型重启**：`web_ui/backend/routers/drive.py` 拆出 `_get_config_dir/_get_params_path/_get_selected_model_path`，新增 `_validate_model_path`（拒绝绝对路径/`..`/非 `models/` 前缀），重写 `POST /load_model` 为「校验→写 `selected_model.json`→车端在线则 best-effort 下发 `restart_with_model`→返回 `restart_required`」；`donkeycar/parts/drive_api_bridge.py` 加 `restart_with_model` 分支（只 log 不自动重启）；`donkeycar/templates/complete.py` 加 `_selected_model_from_disk()`（读 `$DONKEY_CAR_DIR/selected_model.json` 或 `~/mycar/selected_model.json`），`drive()` 无 `--model` 时回退读取；前端 `DrivePage.tsx` 新增 `modelRestartRequired` 状态，选模型后显示「模型已记录，需重启车端后生效」琥珀徽章（`drive.modelRestartRequired` 中英）。后端 `test_drive.py` 新增 5 例（校验×3 + 持久化 + 在线通知），全套 30 例过。
  - **#363 DonkeySim 断连重连**：`donkeycar/templates/simulator.py` ctr outputs 从 5 键补齐为与 `DriveApiBridge.run_threaded` 7 元组一一对应（`web/buttons`、`reconnect_simulator`、`car/mode_cmd`），键名 `reconnect_simulator` 与 cam 输入对齐；新增 `SimConnectionState` part 发布 `sim/connected`，bridge inputs 加 `sim/connected`。`donkeycar/parts/dgym.py` 加看门狗（`_watchdog_sec` 默认 5s、`_last_frame_ts`，`run_threaded` 检测超时无新帧强制 `_close_env`）。`donkeycar/parts/drive_api_bridge.py` 遥测透传 `sim_connected` 字段；`useDriveWebsocket.ts` Telemetry 加 `sim_connected`，`DrivePage.tsx` 显示「模拟器离线，重连中…」琥珀徽章（`drive.simOfflineReconnecting` 中英）。重写 `test_template_simulator_recovery.py` 为 AST 级解析 inputs/outputs 配对（4 例），`test_dgym_reconnect.py` 加看门狗 2 例、`test_drive_api_bridge_telemetry.py` 加遥测 2 例。配套环境补丁（非本仓库）：editable 安装的 `gym_donkeycar` 1.3.1 中 `envs/donkey_sim.py` `observe()` 加超时（默认 2s，可经 GYM_CONF `observe_timeout_sec` 配置）、`core/client.py` 优雅关闭/`ConnectionAbortedError` 均置 `aborted=True`，使根因 A/B 真正闭环。
  - **#364 Pilot Arena 首尾帧双滑块**：`web_ui/frontend/src/pages/PilotArenaPage.tsx` 用 `plotStart`/`plotEnd` 状态替换单一 `plotLimit`，`loadPlot` 改发 `{ start: plotStart, limit: plotEnd - plotStart + 1 }`；UI 把单个帧数输入框换成两个原生 `input[type=range]` 双滑块 + 起止帧数值显示（`data-testid="plot-start-slider"/"plot-end-slider"`，`plotStart <= plotEnd` 约束），并加「按记录位置（0..max）选择切片」提示。`i18n/messages/arena.ts` 加 `plotStartFrame`/`plotEndFrame`/`plotRangeHint` 中英。后端 `PredictionsRequest` 已有 start/limit，未改契约。
  - **#365 Trainer 命名颠倒**：`i18n/messages/trainer.ts` `tabMyPc` 本机→局域网主机（This Computer→Lan Host）、`tabLocal` 车载电脑→本机（Car Computer→Local Host），并同步 `myPcTraining`/`myPcProbeReady`/`myPcTrainingSubtitle` 派生文案 + 文件头加 key↔显示语映射约定注释；`web_ui/backend/mypc_probe.py` 两处直出文案「本机训练」→「局域网主机训练」；同步 `ModeTabs.test.tsx`、`MyPcProbePanel.test.tsx`、`test_trainer_mypc.py`、`RemoteConfigForm.tsx` 注释与 `docs/guide/web-drive-console-user-guide.md`「本机训练（This Computer）」→「局域网主机训练（Lan Host）」。
  - 实测：前端 `vitest run` 35 文件 186 passed、`tsc -b --noEmit` 无错、`vite build` 通过；后端 `pytest tests/test_drive.py tests/test_arena.py tests/test_trainer_mypc.py` 51 passed、`pytest donkeycar/tests/test_template_simulator_recovery.py test_dgym_reconnect.py test_drive_api_bridge_telemetry.py` 20 passed。仅 DD 改动（gym_donkeycar 环境补丁为依赖侧），Firmware 无改动、无需 OTA。

## 2026-09-04 (177)

- fix(frontend): 修复老用户点击侧边「加载器」抽屉无反应——缺陷链同时吞掉配置自动加载，全新浏览器不触发故长期未察觉
  - 根因（在本机 8000 在线实例用 Playwright + 系统 Chrome 真实点击复现）：`useStore.setError` 无条件联动写 `activeDrawer`（`setError(null)` 也会强制关抽屉）；`ConfigLoader` 挂载 effect 在 `!config && configPath` 时先调 `setError(null)`；抽屉内容只在抽屉打开时渲染。老用户（persist 了 `configPath`、全局 `config` 为 null）每次点击「加载器」→ 抽屉开 → `ConfigLoader` 挂载 → `setError(null)` → 抽屉瞬间自闭 → 组件卸载并取消 500ms 自动加载定时器 → `config` 永远加载不上，无限循环。
  - `web_ui/frontend/src/store/useStore.ts`：`setError(null)` 只清 `error`、不再触碰 `activeDrawer`（非空错误的原有联动——含 not found/Failed 打开抽屉、其它错误关抽屉——逐字保留）；新增非持久化字段 `configAutoLoadTried`。
  - `web_ui/frontend/src/components/ConfigLoader.tsx`：自动加载 effect 增加「每页面生命周期一次」守卫（标记在定时器真正触发时落地，500ms 内关抽屉导致卸载不算已尝试）——失败后重开抽屉不再自动重试，避免再次被错误联动关上。
  - 测试：新建 `web_ui/frontend/src/store/useStore.test.ts`（4 例：setError(null) 不动 drawers 抽屉 / connectors 抽屉同样不动 / not found 与 Failed 打开 drawers / 其它非空错误保持既有关抽屉行为）；`ConfigLoader.test.tsx` 新增 2 回归例（remembered configPath 下挂载不关抽屉且自动加载正常发出 / 自动加载失败后重开抽屉不再自动重试且抽屉保持打开），beforeEach 重置 `activeDrawer` 与 `configAutoLoadTried`。
  - 实测：`vitest run` 33 文件 176 passed、`tsc -b` 无错、`npm run build` 通过；修复前 Playwright 老用户场景（seed localStorage `donkeycar-storage`）在线实例复现抽屉宽度恒 0，全新/手机视口场景正常。仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-09-04 (176)

- feat(TE): Tub 编辑器底部滑条新增选区首尾三角箭头手柄——点击/拖拽直接调整选区范围，方便 Mac 触控板操作
  - 背景：选区只能靠图表上「两次点击」框选，Mac 触控板操控不便；底部概览滑条上的绿色选区条两端原无任何可交互手柄（全部 `pointer-events-none`，唯一的原生 range input 只控制播放头）。
  - `web_ui/frontend/src/components/TubEditor.tsx`：
    - 新增 `handleDrag` state + `handleDragRef` + `sliderContainerRef`——拖拽中只更新预览（滑条绿条与手柄位置、图表选区矩形经 `visualSelectionRef` + `requestChartRender()` 实时跟随），松手才一次性 `setSelectionRange`（只产生一条撤销历史，避免逐帧刷 history）。
    - `sliderSelectionRange` useMemo 增加 `handleDrag` 优先分支；`sliderSelectionStyle` 重构为 `sliderSelectionPercents`（数值型 startPct/endPct）+ 薄样式包装，绿条与手柄定位共用同一换算、杜绝两套坐标漂移。
    - 新增 `indexFromSliderClientX`——滑条容器 x 坐标 → 数组下标，与绿条同一坐标系（会话视图=数组下标，全局视图=物理 `_index` 经既有 `physicalToArrayPos` 反算），clamp 到 `[0, records.length]`。
    - 新增 Pointer Events 拖拽回调（鼠标/触控板/触屏通吃）：pointerdown `stopPropagation` + `setPointerCapture` 并记录拖拽边；pointermove 按边更新，两端不可交叉、选区至少保留 1 条记录（endIndex 排他语义）；pointerup/pointercancel 提交一次 `setSelectionRange`。
    - 滑条 JSX：有选区时在绿条首尾渲染两个 z-30 手柄（左 `▶` / 右 `◀` CSS border 三角，emerald 配色与选区一致），24×24 透明命中区方便触控板点选，`cursor-ew-resize`、`touch-none`，拖拽中放大高亮；`role="slider"` + aria 属性。
  - i18n：`web_ui/frontend/src/i18n/messages/tubeditor.ts` 新增 `tubEditor.selectionStartHandleAria` / `tubEditor.selectionEndHandleAria` 中英文案。
  - 未改动：图表「两次点击」框选逻辑、播放头 range input 行为；无选区时不显示手柄。
  - 实测：`npm run build`（`tsc -b` + vite）通过、`vitest run` 32 文件 170 passed；eslint 仅一条 `handleTouchEnd` 未用参数报错，为 Tony 侧既有问题、与本次无关。仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-09-04 (171)

- feat(trainer): mypc 首用体验五连——tub 选择 / 探测门禁 / known-hosts 连接记忆 / client-info 一键获取 / trainerMode 上 store（2026-08-23 开发于 dd-deploy，本次由 wrap-mypc-ux 移植收尾合入，含两处安全设计偏差）
  - tub 选择：前端新建 `web_ui/frontend/src/components/trainer/TubSelector.tsx`（候选 tub 下拉 + 当前值不在候选时手动输入回退），`LocalConfigForm.tsx` 重构复用之；mypc 模式「高级选项」内新增「训练数据」卡（`SectionCardTitle` + TubSelector，`myPcTubEditedRef` 防自动回写）；后端 `donkeycar/management/train_online.py` 把 `package_data` 的硬编码 `./data` 改为 `OnlineTrainer.data_dir` 实例属性（子类/调用方可指定 tub 路径，tar arcname 仍根于 `data`，远程布局不变；Tony 版 macOS mixed_float16 远端补丁 `_patch_remote_train_py_if_macos` 完整保留）；`routers/trainer.py` `OnlineTrainRequest` 新增 `tub` 字段透传 engine（`run_online`/`run_mypc`/`run_mypc_resume` 的 `tub` 形参 Tony (167) 已具备）；`useStore.TrainerMyPcConfig` 新增 `tub` 字段，`useTrainingJob.startSshTraining` 透传。
  - 探测门禁：前端新建 `hooks/useMyPcProbe.ts`（封装 `probeMyPc` 调用与 result/loading/error 状态），探测状态由 `TrainerPage` 受控持有并与 `MyPcProbePanel` 共用同一份结果；mypc 模式「开始训练/继续」前若 `myPcEnvReady !== true` 先自动跑环境检测——通过才调 `startMyPc`/`resumeMyPc`（并采用检测到的 `python_path`），未就绪或请求失败则不开始（结果/错误显示在环境检测面板）；`MyPcProbePanel.tsx` 改为受控组件（`result/loading/error/onRunProbe` 由父组件传入，一键安装所需连接凭据仍走 props）；检测进行中主按钮禁用并显示 `trainer.myPcProbeRunning`。
  - known-hosts 连接记忆（**设计偏差①：永不存密码**——dd-deploy 原版历史记录带密码字段，本次移植改为只存连接元信息）：后端新建 `web_ui/backend/mypc_history.py`（`mypc_known_hosts.json`，只存 host/user/python_path/remote_dir_base/last_used_at——`save_known_host` 没有 password 形参，加载时丢弃旧版文件残留的 password 字段，重写时彻底清掉；原子写、上限 10 条、全部 I/O best-effort）；探测 SSH 通过 / mypc 开始训练 / 续训三处钩子自动记忆；新增 `GET /api/trainer/mypc/known-hosts`（并发 22 端口可达性探测标注 `reachable`，永不失败）；前端 `TrainerPage` 挂载时用「最近使用且当前在线」的记录自动填充 host/user/python_path/remote_dir_base（密码永远由用户手填），`myPcEditedRef` 保护用户手动输入不被覆盖；`.gitignore` 增加 `mypc_known_hosts.json`（含内网主机信息，本机私有）。
  - client-info 一键获取（**设计偏差②：改为 POST**——dd-deploy 原版为 GET 带 query，本次移植改为 `POST /api/trainer/mypc/client-info` 密码放 JSON body，绝不进访问日志）：后端按浏览器来源 IP（`x-forwarded-for` 优先）经 mDNS 浏览（zeroconf 懒加载，缺包可启动）→ avahi-resolve-address / getent 回退反解主机名，所有格词尾剥离猜登录用户名；给了密码且非环回时按候选名单逐个真实 SSH `whoami` 验证（`verified` 仅成功为真，`ssh` 报 ok/auth_failed/unreachable）；整体 6s/15s 超时封顶、任何错误降级为空串。`web_ui/backend/requirements.txt` 加 `zeroconf`；前端 `RemoteConfigForm.tsx` 新增 `compact` 模式（mypc 只留 IP/用户名/密码/私钥四框，remoteDirBase/modelName/pythonPath 收进高级选项/自动填充）、输入框占位符化、host 标签「主机」→「IP」、密码可见性切换、「一键获取」按钮（环回提示 / 无 SSH 时给出 macOS 开启远程登录命令并支持复制 / 认证失败 / 历史命中已填入 等全文案分支）。
  - trainerMode 上 store：`useStore` 新增 `trainerMode`/`setTrainerMode`（persist 持久化，TrainerPage 页内不再自持 mode state）；`FlowPage.tsx` trainer section 头挂 `ModeTabs`（与步骤标题同行）；主按钮三模式统一文案 `trainer.startTraining`（替换原 startMyPcTraining/startLocalTraining/startCloudTraining 三键，mypc 且 job stopped 时仍显示「继续」）。
  - 测试同步：后端新增 `tests/test_trainer_mypc_tub.py`（8 例：SystemExit/真实失败原因/路由 tub 透传/package_data 自定义 data_dir）、`tests/test_trainer_mypc_autopython.py`（6 例：`find_donkeycar_python` 配置优先/发现回退/全空 + `_ensure_remote_python` 纠正/未找到/异常吞噬）、`tests/test_trainer_mypc_history.py`（15 例：排序/upsert/封顶/原子写/损坏文件 + 端点可达性 + 三处保存钩子，含「写出的 JSON 永远不含 password」红线断言）、`tests/test_trainer_mypc_clientinfo.py`（7 例：环回跳过/mDNS 命中/avahi 回退/SSH 验证通过与失败/连接中止 + GET 必须 405 安全回归），`tests/conftest.py` 自动把 history 文件隔离进 tmp 目录；前端重写 `TrainerPage.test.tsx`（6 例：store 模式切换 / 探测门禁×3 / 续训门禁 / 折叠框默认收起展开）、新建 `useMyPcProbe.test.ts`（3 例）、`MyPcProbePanel.test.tsx` 适配受控接口（9 例，含点击检测按钮改调 onRunProbe 的契约锁定）。测试与代码内 IP 一律 192.0.2.x（TEST-NET-1）占位。
  - 实测：后端 `pytest tests/ -q` 214 passed；前端 `vitest run` 32 文件 168 passed、`tsc -b` 无错、`npm run build` 通过。
  - 移植说明：纠缠文件（`TrainerPage.tsx`/`useStore.ts`/`api.ts`/`trainer.py` 等）逐段手合未整盖，Tony 侧 cfg 传参风格与既有 (167)(168)(169) 结构完整保留；明确放弃 dd-deploy 的 EnvSetupCard/remote_env.py（已被 Tony (166) 一键安装取代）与 dd-text-mask（与 Tony (161) 冲突）。仅 DD 改动，Firmware 无改动、无需 OTA。

## 2026-09-04 (170)

- feat(launcher): DD Web UI 顶栏新增「ZCode」入口——一键在网页终端（xterm.js）打开 ZCode TUI coding agent（移植自 session-zcode/dd-deploy 旧工作树在制工作，本次收尾适配最新 Tony 合入）
  - 链路：顶栏 ZCode 按钮 → DD 后端 `POST /api/launch/zcode` → 转发 launcher（:8090）同名端点 → 返回 `http://<host>:8090/terminal?cmd=...&title=ZCode&icon=zcode.png` URL → 新标签打开 xterm.js 终端页自动执行 `cd <cwd> && zcode`。
  - `donkeycar/launcher/server.py`：新增 `POST /api/launch/zcode` 端点 `_handle_launch_zcode`——可选 JSON body `{"cwd": ...}`（非 JSON/非对象/cwd 非字符串均 400），cwd 不存在直接 400 报错绝不回退；命令经 `shlex.quote` 防注入，`quote()` 百分号编码进 URL；响应带 CORS 头（供 DC 页面跨域调用）；`_TERMINAL_STATIC_FILES` 白名单注册 `zcode.png`（image/png）。
  - **敏感修复**：旧在制代码缺省 cwd 硬编码本机用户名绝对路径（入库即泄露事故）——本次移植改为动态推导 `str(Path.home())`，并以测试钉死（见下）。
  - `donkeycar/launcher/terminal_static/terminal.html`：支持 `?title=&icon=` 参数自定义标签页标题与 favicon（默认 Terminal + 无图标），取自 dd-deploy 版。
  - `donkeycar/launcher/terminal_static/zcode.png`（新，64×64 图标，取自 dd-deploy）。
  - `web_ui/backend/routers/launch.py`：新增 `POST /launch/zcode`，与 dsh 同款 `_forward_launch` 转发模式。
  - 前端：`web_ui/frontend/src/services/api.ts` 新增 `launchZcode()`（zcode 端点不启动子进程、毫秒级响应，validateStatus 全放行）；`web_ui/frontend/src/components/EnterButtons.tsx` 新增 `ZCodeEntryLink`（Code2 图标，复用 `useLauncherEntry`，10s 超时）；`web_ui/frontend/src/components/Layout.tsx` 桌面导航与移动菜单两处挂载（位于 KCW 与 DSH 之间）；`web_ui/frontend/src/i18n/messages/common.ts` 新增 zcode 五条文案 zh/en。
  - 两源取舍：端点主体取 session-zcode 版（带 cwd 校验与 shlex.quote），`&title=ZCode&icon=zcode.png` 与 terminal.html 参数支持、zcode.png 取 dd-deploy 版；dd-deploy 版 api.ts 里无人调用的 `launchZcode` 死代码未移植（本版由 EnterButtons 真实调用）。
  - 测试同步：后端 `web_ui/backend/tests/test_launch.py` 新增 zcode 注册断言与转发用例；launcher 侧新建 `tests/test_launcher_zcode.py` 4 用例（happy path URL 形态含 shlex.quote 防注入 + CORS、cwd 不存在 400、缺省 cwd 动态 Path.home() 回归栅栏、非 JSON 400），IP 一律 RFC 5737 TEST-NET-1（192.0.2.x）占位；前端 `EnterButtons.test.tsx` 新增 `ZCodeEntryLink` 2 用例（成功开新标签/失败关标签告警），`App.test.tsx` 的 api mock 补 `launchZcode`（缺导出导致 App 渲染抛错 4 例失败，补齐后全绿）。
  - 实测：后端 `pytest tests/` 179 passed、仓库根 `pytest tests/` 272 passed、前端 `vitest run` 30 文件 159 passed、`tsc -b` 无错、`npm run build` 通过。仅 DD 改动，Firmware 无改动、无需 OTA。

## 2026-09-04 (176)

- fix(trainer): Trainer 三档训练目标命名第四次定稿——「本机」→「局域网主机」（Lan Host）、「车载电脑」→「本机」（Local Host），视角约定写死为「以车上操作视角为准」（docs/issues/006）
  - 背景：「本机 / 车载电脑」命名与实际含义颠倒——「本机」档实际要求填写 SSH 连接信息、指远程开发电脑，「车载电脑」档实际指运行 Web UI 的本机/车端。该命名此前已翻转三次（2026-08-18 (19)、(28) 等），本次为第四次并定稿：**以车上操作视角为准，「本机」= 手边这台跑 Web UI 的车端电脑**，约定已写入用户手册与 `trainer.ts` 文件头注释，避免再次翻转。
  - 改动范围（只动显示字符串，内部枚举 `mypc` / `local` / `online`、i18n key 名、API 路径 `/train/mypc` 等一律不变）：
    - `web_ui/frontend/src/i18n/messages/trainer.ts`：`tabMyPc` 本机→局域网主机、`tabLocal` 车载电脑→本机、`startMyPcTraining`→「在局域网主机上训练」、`startLocalTraining`→「在本机上训练」、`myPcTraining`→「局域网主机训练」、`myPcFirstUseHint` / `myPcProbeReady` / `myPcTrainingSubtitle` 等派生文案同步；en 同步 `Lan Host / Local Host / Train on Lan Host / Train on Local Host / Lan Host Training`。文件头新增命名约定注释（key 名与显示语方向相反属可接受的内部债务）。
    - `web_ui/backend/mypc_probe.py`：直出文案「环境就绪，可以开始本机训练。」→「…局域网主机训练。」、Windows WSL 建议文案同步；`routers/trainer.py` mypc 探测路由 docstring 术语同步。
    - 测试同步：`ModeTabs.test.tsx` 三档渲染与点击断言、`test_trainer_mypc.py` 探测建议断言。
    - 文档：`docs/guide/web-drive-console-user-guide.md`「本机训练（This Computer）」章节改为「局域网主机训练（Lan Host）」并在章首写入视角约定。
  - 注：语义独立的「本机」（`network_utils.py`、`routers/connector.py`、`drive.ts`、手册快速开始章节的「本机场景」）未动。Firmware 无改动，无需 OTA。

## 2026-09-04 (175)

- perf(frontend, backend) + feat(web-ui): Pilot Arena 推理链路优化（config 按 mtime 缓存 + 评估节流 250ms→逐帧）+ 批量预测新增「模型贴合摘要」
  - **背景（实测分解）**：DKG-1.tflite(120×160 float32) 裸 TFLite 推理 1.24ms(≈807FPS)、`pilot.run` 1.33ms(≈750FPS)，模型本身非瓶颈；真瓶颈是 ① `web_ui/backend/routers/arena.py` 每次 predict 重新 `load_config()` 编译执行 config.py+myconfig.py ≈**75~80ms/帧**（占 97%，且每帧刷两行 `INFO:donkeycar.config` 日志）② 前端 `PilotArenaPage.tsx` 评估节流硬下限 250ms → 观察到的"4~5FPS"。
  - **后端**：`arena.load_car_config` 按 (config.py, myconfig.py) mtime 缓存（线程锁 + 变化即重载；`arena.py` 模块级 `_car_config_cache`）。效果：单帧预测（缓存 config+磁盘读图+解码+TFLite）**79ms → 1.72ms（≈580FPS）**；config INFO 日志仅在首次/配置保存后出现一次。全部调用点（predict/preview/批量/load）共享缓存，无行为回归（mtime 变化即失效）。
  - **前端**：推理评估节流下限 250→**16ms**（与图像加载一致，评估节奏=逐帧播放 `DRIVE_LOOP_HZ`，60Hz 时每播放帧一次推理）；新增 config 旋钮 `ARENA_PREDICTION_INTERVAL_MS`（可调大限流）；`ARENA_INFERENCE_CONCURRENCY` 上限 2→4。inference 徽标预期从 ~4 提升到接近播放帧率（受 DRIVE_LOOP_HZ=60 约束 ≈60）。
  - **新功能（规划 §3.3「模型性能指标摘要」）**：`POST /api/arena/pilots/{id}/predictions` 响应新增 `summary`——角度/油门两序列各自的 MAE/RMSE/平均偏差(bias=pilot−user)/max|err|/count，非有限值所在帧自动剔除；纯函数 `compute_prediction_metrics`（arena.py）+ 前端 Tub Plot 图下「贴合摘要」展示区（i18n zh/en 各 10 词条）。批量 200 帧含摘要 330ms（≈606FPS 当量）；摘要计算 ~0.27µs/点（20 万点 53ms），开销可忽略；全缓存命中重跑 1.1ms。
  - **测试（本会话补齐分层体系，全部已提交分支 `test/pilot-arena-testing`）**：
    - 后端：修复 `test_drift_vision.py::TestAdaptiveDetection` 4 例（测试基建 bug——替身注入改 `raising=False` 并置位可用性守卫，本不需真库；根因是缺库时模块无 `_PupilDetector` 属性）；本机补装 `pupil-apriltags` 1.0.4 后全量 **351 passed + 1 skipped**（仅剩 opt-in 集成测试需 `ARENA_INTEGRATION=1`）。
    - 回归护栏：`test_arena.py` +4 例（config mtime 缓存语义 1 + 摘要 3，TDD 先红后绿）+ 预测逐帧不重编译 config 的 API 级护栏（计数断言 `load_config` 全程仅 1 次）。
    - 集成测试（opt-in）：`tests/integration/test_arena_real_model.py`——真实 DKG-1.tflite + mycar，`ARENA_INTEGRATION=1` 实测热缓存单帧 predict **4.23ms（≈236FPS 当量）**，预算 <30ms；caplog 断言 predict 期间 0 条 config 日志。
    - 前端：vitest **160 passed**（28 文件，新增 `PilotArenaPage.test.tsx` 摘要面板组件测试 2 例）；Playwright E2E **1 passed**（route-mocked 全流程：加载配置→加载 Tub→选模型→加载并预测→生成曲线→摘要面板；`playwright.config.ts` + `e2e/pilot-arena.spec.ts`，vitest 已 exclude `e2e/**`、`.gitignore` 增补 Playwright 产物）。
  - 注：仅 DD 改动，已全部提交于分支 `test/pilot-arena-testing`（自 345f6f7d 起，含用户 Nowhere_X 并行提交 5698f176，未推送）；浏览器端 FPS 徽标提升与真机多 viewer 并发负载仍待用户 Windows 机器人工确认。

## 2026-09-03 (174)

- chore(security): 隐私防漏加固与泄露清理——`.gitignore` 补全密钥/证书/agent 目录屏蔽规则；移除被旧分支合并复活的 `AGENTS.md`/`CLAUDE.md` 跟踪
  - 背景：两仓库安全审计（GitHub 均为公开）确认本仓库文件内容（含全历史）无密钥/邮箱实质泄露；但发现 main 尖端被旧分支（eed2e4d4 "init"/27dbd9e1 "Rename to DonkeyDrift" 经今日合并）复活了 `AGENTS.md`/`CLAUDE.md` 的跟踪——内容为旧版开发指南、无凭据，但按约定 agent 说明文件不入库，本次重新解除跟踪（本地文件保留，`.gitignore` 的 `/AGENTS.md`、`/CLAUDE.md` 规则本已存在、此前被跟踪导致无效）。**注意：旧基点分支合并进 main 会复活早已移除的文件，合并前务必检查 diff。**
  - `.gitignore` 新增：`.env`/`.env.*`、`*.pem`/`*.key`/`id_rsa*`/`known_hosts`/`*.ovpn`/`*.p12`/`*.keystore`/`credentials*`/`secrets*`、`*.log`、`.claude/`/`.agents/`。经 `git ls-files` 确认无被这些规则命中的其余已跟踪文件。
  - 无代码行为变化、无需本机部署（纯仓库卫生）；Tony 分支同等改动见 2026-09-03 (165)；Firmware 侧配套清理见 `Firmware/MUS4_FW/CHANGELOG.md` v1.8.66。

## 2026-09-03 (169)

- fix(trainer): mypc 环境发现稳健性重写 + 训练静默期进度/时长 UX 改进（2026-08-23 开发于 dd-deploy，本次由主会话移植收尾合入）
  - 背景一：mypc 训练启动时 `mypc_probe._discover_env_pythons` 第一层 `source ~/.zshrc; conda env list` 在用户 Mac 上 >15s 超时，`_run_remote` 抛异常导致整个发现链中断 → `_ensure_remote_python` 放弃纠正 → createcar 用错路径 `/Users/lyt/miniconda3/.../donkey`（Mac 实际装在 `/opt/miniconda3`）→ "创建远程目录失败"。
  - 修复一（`web_ui/backend/mypc_probe.py`，发现链整体重写）：`_run_remote` 改为永不抛异常（try/except 包住，超时/断连返回 `(1,"","")`，单条慢/挂命令不再中断整条发现链）；`_discover_env_pythons` 四层只读发现——① 三种 shell（zsh rc / bash login / zsh login）问 `conda env list`（短超时 6s，找不到快速落下层）；② 无 rc 暴露 conda 时 glob 定位 conda 二进制（`$HOME` 与 `/opt`、`/usr/local` 系统根，`sh` 包裹规避 zsh nomatch）再问它；③ glob 知名 conda 根（含系统级 `/opt`）；④ `command -v donkey` 反查同 bin 目录解释器。`find_donkeycar_python` 供训练主流程复用。
  - 修复一（`web_ui/backend/web_online_trainer.py`）：`connect_ssh` 成功后自动 `_ensure_remote_python`——复用发现链找一个能 import donkeycar 的解释器并纠正内存配置（不写 conf），find 前 `_emit("正在定位远程 Python 环境（可能需数十秒）...")` 让用户在 ~2 分钟静默期看到进度；任何失败只记 warning 不阻断训练。
  - 背景二：训练开始后进度一直 0%、时长偶尔卡住。SSE 诊断证实后端正常，但前端在静默期（find ~50s + createcar/上传/解压 + TF 初始化 ~30s + 第一 step）显示死 0% 条；头几步百分比极小（0.02%）`toFixed(1)` 显示 "0.0%"。
  - 修复二（`web_ui/frontend/src/components/trainer/ProgressPanel.tsx`）：`status==='running' && totalSteps===0` 时显示 `animate-pulse` 的「正在初始化训练环境…」提示 + 8% 宽脉冲进度条，不再显示死 0% 条；`totalSteps>0 && globalPercent<0.1` 时进度条至少 2% 宽、百分比用 `toFixed(2)`；running 时起 1s 定时器（useReducer + setInterval）强制重渲染，时长平滑走秒。
  - 测试：`ProgressPanel.test.tsx`（2 例：fake timers 验证 ticker 走秒；`totalSteps=0` 时显示初始化提示——移植时该文案从硬编码改为 i18n 键 `trainer.initializing`，断言同步为 en 文案）。`mypc_probe` 配套测试整体重写（`test_trainer_mypc_probe.py`，多层发现各层命中/回退/超时），移植时其 `_open_ssh` 替身补齐 Tony 侧新增的 `key_path` 参数。
  - 移植说明：本次由主会话从 dd-deploy 移植收尾，剔除其中未记录在案的在制特性（known-hosts 自动填充、EnvSetupCard 一键环境配置、TubSelector、useMyPcProbe 探测门禁等）后适配最新 Tony 合入；mypc 开始/续训**不**带 dd-deploy 的「先自动环境检测」门禁，探测仍为手动点击。

## 2026-09-03 (168)

- feat(trainer): mypc 本机模式新增「高级选项」折叠框——收起环境检测与训练日志（2026-08-23 开发于 dd-deploy，本次由主会话移植收尾合入）
  - 背景：本机训练页信息较多，把非首发的块收进一个默认收起的折叠框，让主流程（SSH 连接配置 + 训练状态/进度）更突出。
  - 实现：新建 `web_ui/frontend/src/components/trainer/AdvancedOptions.tsx`——受控折叠容器（`icon/title/defaultOpen=false/externalOpen/children`），`useState` 控展开，标题行 `button`+`aria-expanded`+`aria-controls`，右侧 `ChevronDown`/`ChevronUp`，内容区用 HTML `hidden` 属性 + Tailwind `hidden` class 双重隐藏（视觉与 `SectionCardTitle` 一致）；`externalOpen` 从 false 变 true 时自动展开（训练开始时用户能立即看到日志流，不因折叠误以为卡死）。`TrainerPage.tsx` mypc 分支把 `MyPcProbePanel` 与 `LogPanel` 包进 `<AdvancedOptions>`（`externalOpen={job?.status === 'running'}`），原共享位置的 `LogPanel` 改为 `{mode !== 'mypc' && <LogPanel/>}`，local/online 模式不受影响。i18n `trainer.advancedOptions` 中文案改为「高级选项」（en 沿用「Advanced」）。
  - 测试同步：新建 `AdvancedOptions.test.tsx`（2 例：默认收起 `aria-expanded=false` 且内容不可见、点击展开；`externalOpen` 上升沿自动展开）。dd-deploy 原 `TrainerPage.test.tsx` 强依赖被剔除的在制特性（store 化 mode、EnvSetupCard/TubSelector mock、探测门禁断言），未随附移植。
  - 移植说明：同 (169)——剔除未记录在制特性（dd-deploy 原版还把「训练数据」TubSelector 块与 EnvSetupCard 一并收进折叠框）后适配最新 Tony 合入。

## 2026-09-03 (167)

- feat(trainer): mypc 本机训练断点续训（权重续训）+ 修复 Keras 3 下进度恒 0% 与时长卡顿（2026-08-23 开发于 dd-deploy，本次由主会话移植收尾合入）
  - 背景一：用户 Mac（TF/Keras 3 新版）远程训练时进度条恒 0%、轮次/步数不动；且「训练状态」的时长会卡住再跳变。
  - 根因一：进度解析正则 `^\s*(\d+)/(\d+)\s+\[` 只认 Keras 2 的 `[===>]` 进度条，Keras 3 输出 `37/437 ━━━━…`（Unicode 粗线）永不命中 → total_steps 恒 0；且这类行不命中旧进度条过滤、会刷进日志面板。
  - 修复一：`web_ui/backend/web_online_trainer.py` `_parse_training_output_web` 与 `web_ui/backend/trainer_engine.py` `_parse_line` 的 step 正则改为 `[\[━]` 兼容两代 Keras；新增 `_is_progress_bar_line()`（`ETA:`/`━`/`[=]`），远程训练 stdout/stderr 两处过滤改调它；前端走秒定时器见 (169)。
  - 背景二：mypc 训练被停止后只能从头重练。远程训练时 `ModelCheckpoint(save_best_only=True)` 已持续把最优权重写到远程 `models/<模型名>`（SavedModel 目录），可复用已上传数据做权重续训。
  - 实现二（全部在 `web_ui/backend/`，不动 donkeycar 包）：
    - 新增 `trainer_session.py`：`save_session`/`load_session`，session 存 `<working_dir>/<conf主名>.session.json`（remote_work_dir/model_name/tub/host/updated_at）；`run_remote_training` 开头即存（中途被停也有记录）。
    - `web_online_trainer.py`：抽出 `_stream_remote_training(cmd)` 共用流式解析循环；新增 `run_resume(session)`——connect_ssh（含 python 路径自动纠正）→ 校验远程目录与 ./data → `ls -dt models/<模型名>*` 排除 .tflite/.png/_meta.json 取最新检查点 → 新唯一模型名 → SFTP 上传新脚本 `remote_resume_train.py` 到远程并执行 `--transfer <检查点>` → 下载新模型 → 更新 session 支持链式续训；异常一律转 RuntimeError（不 sys.exit），失败原因进状态卡片。
    - `remote_resume_train.py`（新，上传远程执行为 `_dd_resume_train.py`）：import 远程车目录的 train.py 复现 GPU 显存/混合精度前导配置，调 `donkeydrifter.pipeline.training.train(cfg, …, transfer, …)`；远程 donkeydrifter 过旧时中文报错退出。
    - `trainer_engine.py`：新增 `run_mypc_resume`——无 session 或 tub 已变化时投中文日志「没有可续训的历史训练（或训练数据已变化），改为全新训练」并回退 run_online；`run_online`/`run_mypc` 新增 `tub` 参数透传；SystemExit（非 Exception 子类）单独捕获，避免训练线程静默死掉任务被误标 completed；终态 status 消息携带 `error` 字段。
    - `routers/trainer.py`：新增 `POST /train/mypc/resume`（body 复用 MyPcTrainRequest，新增可选 `tub` 字段）。
    - 失败原因链：`web_online_trainer._log(success=False)` 记 `_last_error`，`run()` 把父类 SystemExit 转成带真实原因的 RuntimeError → engine 写进 status 消息 `error` 字段 → 前端 `useStore.TrainingJob.errorMessage`（`finishTrainingJob` 第二参数）→ `ProgressPanel` 失败时展示可复制的原因块（i18n `trainer.failureReason`）。
  - 前端：`api.ts` 加 `resumeMyPcTrain`（startOnlineTrain/startMyPcTrain 同步支持 `tub` 参数）；`useTrainingJob.ts` 重构 `startOnline`/`startMyPc` 为由调用方传 `cfg`（避免闭包读旧 store 值）并新增 `resumeMyPc`；`TrainerPage.tsx` 在 mypc 模式且 job stopped 时主按钮显示「继续」（i18n `trainer.resumeTraining`）并走续训接口，其它模式 stopped 仍为全新开始。
  - 停止杀远程（原 dd-deploy E2E 后补充修复）：点「停止」原先只断开监听，远程 `train.py` 变孤儿继续占算力（再点「继续」会双训练并发）。`web_online_trainer.py` 新增 `abort_remote()`——置中止标志 + 远程 `pkill` 训练进程 + 关闭 SSH（关闭 pty 让远程 sshd 发 SIGHUP，双保险），并在 `run_remote_training`/`run_resume` 执行训练命令前检查标志（覆盖打包/上传阶段被停的场景）；`trainer_engine.py` 训练线程启动后把 trainer 实例挂到 `job.trainer`，`stop_job` 对 mypc/online 模式调 `trainer.abort_remote()`。
  - 续训语义说明：加载上次最优权重接着练（权重续训），epoch 计数从 1 重新开始，early stopping 照常；非 epoch 计数续跑。
  - 测试同步：后端新增 `tests/test_trainer_mypc_resume.py` 14 项（session roundtrip、Keras 2/3 双格式解析×2、进度条行判定、FakeSSH 续训命中/无检查点/目录缺失、engine 回退、端点透传）；`test_trainer_mypc.py` 增补 `tub=None` 签名与 stop 调 abort_remote 用例。
  - 移植说明：同 (169)——剔除未记录在制特性后适配最新 Tony 合入；前端续训不带 dd-deploy 的「先自动环境检测」门禁（探测门禁属未记录在制特性 useMyPcProbe，未随附），直接走续训接口；dd-deploy 原 `TrainerPage.test.tsx` 未随附（见 (168)）。
  - 实测：后端 `pytest tests/` 178 passed、前端 `vitest run` 30 文件 157 passed、`tsc -b` 无错、`npm run build` 通过。仅 DD 改动，Firmware 无改动、无需 OTA。

## 2026-09-03 (166)

- feat(connector): Car Connector 三任务——局域网自动发现小车单测补齐、小车 Tub 数据自动同步到笔记本、笔记本一键安装训练依赖（2026-08-26 开发于 session-3task，本次收尾合入）
  - 自动发现（补单测）：`donkeycar/tests/test_dc_discovery.py` 新增 13 用例、`web_ui/backend/tests/test_network_utils.py` 新增 16 用例。
  - 自动同步：`web_ui/backend/remote_car_client.py`——`build_ssh_base` 加 `-o StrictHostKeyChecking=accept-new`（修新设备首连 host key 校验卡死）、`build_pull_tub_command` 加 `--update --stats`（增量同步+统计）、新增 `RsyncTransferStats`/`parse_rsync_stats()`（按 rsync 3.x 真实输出匹配，兼容老版措辞）；`web_ui/backend/connector_engine.py`——`ConnectorJob.transfer_stats`、`_run_rsync` 收集 stats 段、`has_active_pull_job()/try_begin_auto_sync()/end_auto_sync()` 防抖与 `run_auto_sync()` 入口；`web_ui/backend/routers/connector.py`——`ConnectorConfigPayload` 扩展 `auto_sync/auto_sync_tub/auto_sync_local_path/last_sync_at/last_sync_result`、`POST /status` 连接成功且开自动同步时自动入队、新增 `POST /auto_sync` 开关、`_record_last_sync()` 写回结果；前端新增 `web_ui/frontend/src/components/AutoSyncPanel.tsx`（开关 + 最近同步时间/结果，开启后 10s 轮询）挂载 `CarConnectorPage.tsx`。
  - 一键安装：`web_ui/backend/mypc_installer.py`（新建，paramiko SSH 流式执行 `pip install --upgrade "donkeydrifter[pc]"`，get_pty 逐行、ANSI 清洗、1h 超时、stop_event）；`web_ui/backend/mypc_probe.py`——`_open_ssh` 支持可选 `key_path`、无密码时回退默认密钥/agent，缺包提示修正为 `pip install "donkeydrifter[pc]"`；`web_ui/backend/trainer_engine.py` mypc_install job 模式 + `run_mypc_install()`；`web_ui/backend/routers/trainer.py` 新增 `POST /api/trainer/mypc/install`、probe/install 透传 `key_path`；前端 `MyPcProbePanel.tsx` 一键安装按钮 + SSE 实时日志尾部、`RemoteConfigForm.tsx` 新增 SSH 私钥输入框、`useTrainingJob.ts`/`useStore.ts`/`api.ts` 透传 `key_path` 与 auto_sync 字段；i18n `connector.ts` +5 条、`trainer.ts` +8 条中英文。
  - 测试同步：`test_connector.py` +9 用例（rsync 真实格式/防抖/自动触发/持久化）、`test_trainer_mypc.py`/`test_trainer_mypc_probe.py` mock 签名同步、新建 `test_trainer_mypc_installer.py`（13 用例）、`AutoSyncPanel.test.tsx`（4）、`MyPcProbePanel.test.tsx`（7）、`CarSettingsPanel.test.tsx` +2。实测：后端 `pytest tests/` 156 passed、`donkeycar/tests/test_dc_discovery.py` 13 passed、前端 `vitest run` 28 文件 153 passed、`tsc -b` 无错、`npm run build` 通过。端到端实测（2026-08-26 临时 8025 实例）：真机发现 2.6s 扫出真车、localhost 模拟车端验证自动同步增量 rsync 统计正确（重复触发 0 传输）、一键安装成功/失败两路径真实验证。
  - 注：仅 DD 改动，Firmware 无改动、无需 OTA。`[pc]` 全家桶未在本机完整安装（/tmp tmpfs 与根分区容量限制），属环境限制非代码问题。

## 2026-09-03 (165)

- chore(security): 隐私防漏加固——`.gitignore` 补全密钥/证书/agent 目录屏蔽规则（配合 Firmware 侧隐私泄露清理）
  - 背景：两仓库安全审计（GitHub 均为公开）确认本仓库当前树与文件内容无实质泄露——无 .env/私钥/token 被跟踪，文件内容（含全历史）从未出现用户邮箱；仅提交元数据含私人邮箱（git 固有，无法经删文件去除）与历史 agent 文档（已于 2026-08-02 f1c88aad 移出版本控制）。本次补上 `.gitignore` 缺口，防止未来误提交。
  - `.gitignore` 新增：`.env`/`.env.*`、`*.pem`/`*.key`/`id_rsa*`/`known_hosts`/`*.ovpn`/`*.p12`/`*.keystore`/`credentials*`/`secrets*`、`*.log`、`.claude/`/`.agents/`。经 `git ls-files` 确认当前无被这些规则命中的已跟踪文件。
  - 无代码行为变化、无需本机部署（纯仓库卫生）；Firmware 侧配套清理见 `Firmware/MUS4_FW/CHANGELOG.md` v1.8.66（解除真实 Wi-Fi 凭据与本机 agent 目录的跟踪）。

## 2026-09-01 (173)

- fix(drift): 俯拍系统全量夜间审计与加固——5 领域并行审计 40+ 发现，安全链路/线程安全/NaN 防线/WebRTC 协议/脚本可靠性全面修复，后端测试 257→345 全绿
  - **安全链路（最高优先）**：
    - 相机循环异常护栏（`drift_engine.py`）：核心链路（检测/解算/估计/控制/落盘）整体 try/except——异常即计数+日志+看门狗+干净退出（finally 停泵），此前任一异常杀线程且句柄泄漏、看门狗不触发。
    - 看门狗三链路补齐（RFC 第 9 节）：ENGAGED 期 检测丢失>0.2s（按相机时戳）/遥测停滞>0.5s/控制下发连续失败≥3 均触发交还人工；此前仅泵线程死亡一项落地，`Watchdog.expired()` 是无人调用的结构僵尸。`trigger_watchdog` 修正为仅 AUTO 期间才下发车控（非 AUTO 只记事件——预览毛刺不再误动车辆）。
    - NaN 全链路防线：估计器非有限输入按丢帧处理（`nan_dropped` 计数）；控制器非有限输入抛 ValueError 走护栏；`PoseSolver.push` 拒收非有限位姿（可返回 None，引擎按丢帧兜底）；单应 `from_file` 校验 shape/有限性/行列式，`_map` 除零显式报错。此前 `min/max` 顺序使单帧 NaN 退化为满舵+积分永久钉满幅、估计器不可恢复。
    - 引擎 stop 竞态：泵线程卡死（DSHOW 僵尸句柄）时跳过 `camera.close()`（并发 release 是 UB，泄漏给 OS 更安全）；`main.py` 加 shutdown 钩子+atexit 兜底释放相机；`/camera/start` 重入守卫（幂等停旧启新）+ 检测器构造失败关闭相机句柄。
  - **线程安全**：`TelemetryBuffer`/`ThrottlePulseAnalyzer` 加锁（push 在事件循环线程、interpolate/features 在相机线程，两段 insert 非原子可致 IndexError/错配）；遥测缓冲 30s 前缀裁剪（原 maxlen 是死代码，小时级会话可涨 150MB+）；`DriftSession` 状态迁移加锁 + `events` 有界（500）；`install_drive_hooks` 幂等。
  - **控制器**：delta 限幅 dt 化（新键 `max_steering_rate_per_s`，旧 per-tick 键 ×60 兼容映射，`effective_max_steering_rate_per_s` 统一口径）；脉冲 duty/amp/base 热更新生效（原仅频率每拍回写，面板改其余三参数无效）；半径环符号配置化 `radius_freq_sign`（默认 −1 按 RFC §7.3 机理负反馈：偏内→降频——原实现偏内增频按 RFC 机理是正反馈，M2 实证相反则置 +1）。
  - **估计器**：割线基线取点修正（取**最新**满足跨度的点，稳态跨度回到设计值 0.2s，此前取窗内最旧点使 0.5s 窗长成为实际基线）；dt=0 静止衰减冻结而非清零笔误修复；`anchor()` 补清 `_last_t`。
  - **WebRTC 两端**：前端 `DriftCard.tsx` 等 ICE gathering 完成再 POST 且用 `pc.localDescription`（原实现 POST 零候选的旧 offer.sdp，aiortc 无 trickle → 60fps 路径必败永远回退 MJPEG）；连接态监控+首轨 5s 超时回退。后端 `handle_offer` 协商失败清理 pc（原垃圾 SDP 每次泄漏一个 RTCPeerConnection）；节拍换 monotonic；黑帧缓存复用；disconnected 态清理。
  - **前端 DriftCard 重写**：cameraOn 以后端快照 `camera_running` 为权威（刷新/多标签不再脱钩）；i18n 全量（`drive.drift*` 38 词条 zh/en）；轮询改串行+3s 超时+连续失败离线徽标；「标定」按钮补齐、按钮 gating 对齐后端 `calibration_ready` 守卫；输入 Number.isFinite 校验+物理域 clamp；saveParams 竞态/lazy localStorage/MJPEG 走 API_URL。新增 `DriftCard.test.tsx` 16 例。
  - **脚本（明早验收链路）**：三脚本 `sys.stdout.reconfigure(utf-8)` 根治 GBK 控制台 ✅ 打印崩溃（原崩在写报告文件**之前**）；`measure_loop_latency.py` 排空 ws 初始推送（原首两个 RTT 样本是假的）+视觉段复用生产检测器配置（downscale=2/锐化 0.6/`--exposure`）+无有效样本不误报超预算+超预算退出码 1+报告先落盘后打印；`analyze_throttle_pulses.py` 参数/tub 路径中文错误提示；`calibrate_field_homography.py` ESC 随时可退+try/finally 释放相机+屏幕提示改英文（putText 不支持中文）；`build_drift_clip.py` 多 tub 独立段拼接（原单段早退致时戳可回退为负）+Windows 反斜杠路径文件名修复+speed 校验。
  - **测试**：新增 `test_drift_engine_watchdog.py`（6 例）/`test_drift_engine_integration.py`（8 例）/`test_measure_loop_latency.py`（12 例）/`test_analyze_throttle_pulses.py`（3 例）/`test_simulate_drift_controller.py`/`DriftCard.test.tsx`（16 例）；修复两处空洞断言（观察期零下发语义化、smoke EMA 恒真改 >0）。全部 TDD 先红后绿。
  - 验证：后端 pytest **345 全绿**；前端 vitest 156 全绿 + `tsc -b` + `npm run build` 通过；离线仿真 β=24.72°/极差 0.47° 收敛；脚本实跑退出码正确。仓库根 tests/ 的 4 收集错误（fcntl）+3 失败（SIGKILL/前端构建判定）为本机 Windows 平台既有问题，与本次无关。
  - 注：仅 DD 改动，Firmware 无改动、无需 OTA；未做 git 提交（工作区待用户 review）；全程纯本地。审计全量发现与遗留实车核对项见交接文档 §9。

## 2026-09-01 (172)

- fix(drift): 控制链路航迹角换 0.2s 割线基线（M4 前最后软件遗留项清零）+ FakeCamera 节拍根治测试抖动 + 交接文档状态核实
  - `web_ui/backend/state_estimator.py`：`BetaEstimator` 航迹角由逐帧差分+半步外推改为 **0.2s 割线基线 + 陀螺横摆率半程外推**（割线代表基线中点时刻方向，β̇≈0 假设下外推 span/2 消滞后）——低速段逐帧位移贴近 2cm 阈值被位姿噪声主导、方向随机（§4.4 实车 β 箭头乱指同款根因，显示链路此前已换 `trail_course_deg`，本次控制链路对齐）。新增构造参数 `course_baseline_s=0.2`/`pose_window_s=0.5`；位姿滑窗 deque 取代单点 `_prev`；`anchor()` 清窗。对外接口不变（`drift_engine.py` 调用点零改动）。
  - 测试（TDD 先红后绿）：`test_state_estimator.py` 新增 `TestSecantBaselineCourse` 2 例——低速噪声直行（0.5m/s@60fps + σ8mm 位姿噪声）β 均值收敛 25°±4° 且 std<8°（旧实现实测红：std 60°）；爬行 0.15m/s 航迹角正常解算（旧实现 course 恒 None、β 卡 0）。
  - `web_ui/backend/drift_vision.py`：`FakeCamera.read` 加 60fps 节拍 sleep，根治泵线程自由空转吃满单核致 `TestCameraLoopSmoke` 重载抖动（交接文档 §8.3 教训 3）；`test_drift_vision.py` 新增 `test_fake_camera_read_is_paced` 固化。
  - 交接文档 `docs/guide/overhead-drift-handoff.md`：§6「分支未合并 main」核实为**已合并**（tip 3bbc3d03 同为 `feat/overhead-drift-control` 与 `main` 分支头）并勾销；§6 course_deg 遗留项勾销（M4 前软件遗留清零，剩余全是实车核对项）；§7 代码地图与 §8.3 同步。
  - 验证：后端 pytest **257 项全绿**（254→257）；离线仿真 `simulate_drift_controller.py` 复跑 β=24.72°/极差 0.47° 仍收敛（β\*=25°）。仓库根 `tests/` 的 4 个收集错误（launcher 依赖 Unix `fcntl`）与 3 个失败（`signal.SIGKILL` Windows 不存在、前端构建新旧判定）为本机 Windows 平台既有问题，与本次改动无关（改动仅 5 文件：docs 1 + backend 4）。
  - 注：仅 DD 改动，Firmware 无改动、无需 OTA；全程纯本地，未碰 GitHub。

## 2026-08-30 (171)

- feat(drift): 俯拍漂移监控系统全量落地——方案 C 状态估计+反馈控制整链实现，M0 相机链路收官（60fps），分支 `feat/overhead-drift-control` 合并入 main
  - 背景与架构：笔记本（FastAPI :8000 + React 前端 + USB 俯拍相机）检测车顶 AprilTag（tag36h11 ID 0）→ 场地坐标位姿 → β 估计 → 级联 PID + 油门脉冲发生器 → ws 下发控制；车端 SBC 主动回连上报 rc/IMU 遥测；**人工控制始终走 RC 遥控器（ESP32 本地），笔记本只接管、随时可夺回**。里程碑 M0（相机链路）✅ 收官，M1（人工漂移录制）/M2（点动机理验证）待实车实操。
  - 设计与文档：`docs/Rfc/overhead-drift-control.md`（总设计 13 节）、`docs/plan/overhead-drift-control-implementation.md`（M0~M5 里程碑与验收门禁）、`docs/guide/overhead-drift-first-run.md`（实操手册）、`docs/guide/overhead-drift-handoff.md`（状态交接+踩坑记录）。
  - 后端模块（`web_ui/backend/`，全部 TDD 先红后绿）：
    - `drift_vision.py`：场地单应性/位姿解算（heading_offset_deg 贴标朝向补偿）；PoseSolver 跳变拒绝+持续离群（5 帧一致）恢复；USBCamera 手动曝光（DSHOW log2 秒语义，重构废弃错误的 exposure_us）；检测=半分辨率快速路径+decode 锐化 0.6+全分辨率自适应重试；叠加绘制=加粗绿框/车头红箭/2s 速度着色轨迹（绿→黄→红）/深蓝 β 航迹箭（0.2s 割线基线抗噪）。
    - `state_estimator.py`：β 估计 heading 域互补滤波（视觉割线+陀螺 gz 积分），静止 0.3s 时间常数衰减归零（消除残影与 AUTO 误触发）。
    - `drift_controller.py`：级联 PID + 油门脉冲发生器（频率/占空比/幅值）+ delta 限幅 + 看门狗（丢帧/断线零油门）。
    - `drift_session.py`：会话状态机（观察 → β 稳定 → 接管）。
    - `sync_recorder.py`：以相机帧时戳为基准对齐 ws 遥测流（rc 60Hz/imu 100Hz）线性插值，在线提取点动特征，tub v2 写入。
    - `throttle_analysis.py`：点动机理离线分析（相关性+低/中/高分档参数表）。
    - `drift_engine.py`：相机循环编排，分段计时诊断（read_ms/detect_ms/camera_fps），display_frame 逐帧透传+检测成功叠加，frames_total/tag_hits 命中率计数。
    - `routers/drive.py`：AUTO（观察/接管）期间浏览器控制字段服务端仲裁——一律丢弃并回发 `control_rejected`。
    - `drift_webrtc.py`：aiortc 60fps 推流（运动画面降 360p 编码），MJPEG 自动兜底。
  - 前端：`DriftCard.tsx`「第三视角漂移」卡片——WebRTC 预览/MJPEG 兜底/相机接入表单/模式控制/参数面板，启动参数 localStorage 持久化回填；朝向/β/速度实时数值格。
  - 脚本：`generate_apriltag.py`（tag36h11 打印件，螺旋位序，官方检测器 hamming=0 闭环验证）、`calibrate_field_homography.py`、`calibrate_overhead_camera.py`、`measure_loop_latency.py`、`analyze_throttle_pulses.py`、`simulate_drift_controller.py`（离线闭环仿真 β 收敛 25.00°/极差 0.01°）。
  - 实操验收（M0）：1.0×1.0m 场地四点单应性标定完成（仓库根 `field_homography.npz`）；处理循环 60fps 稳定（read≈16.7ms、detect≈8ms@360p）；运动丢检测四层排障闭环——显示帧逐帧透传/PoseSolver 跳变恢复/锐化+全分辨率重试/**相机曝光 1/400s 根治运动拖影**（物理层根因）。
  - README：新增「俯拍漂移监控系统 (Overhead Drift Control)」章节（架构链路/核心能力/模块地图/文档链接），Features 与 Documentation 列表同步补充。
  - 测试：`web_ui/backend` pytest **254 项全绿**（基线 199→254，+55）；前端 build 验证通过。
  - 注：仅 DD 改动；M0~M5 详细状态与运维纪律（Windows 僵尸进程清场、热重载不可信、五链路帧率定位法）见交接文档 §4。

## 2026-08-23 (164)

- feat(drive): Drive 页新增「模拟器采集」卡片——浏览器一键经后端 SSH 控制 Mac 上的 donkey_sim 跑采集，实时进度/cte/速度，完成后展示结果摘要
  - 背景：8-23 已把"Linux 经 SSH 控制 Mac 上的 DonkeySim 采集数据"跑通为命令行管线（`mycar/collect_sim_mac.sh` + `mycar/collect_sim_data.py` 远程模式，1500 帧实锤）。本次将其包成 DD Web UI 功能，用户在浏览器 Drive 页点「开始采集」即自动完成 SSH 启停 Mac sim + 采集 + 数据落盘，无需命令行。
  - 后端：
    - `web_ui/backend/simcollect_engine.py`（新增）：`SimCollectJob` + 单例 `SimCollectJobManager`，仿 `connector_engine`；以 `asyncio.create_subprocess_exec("bash", collect_sim_mac.sh, env, start_new_session=True)` 启动编排脚本，逐行解析 `[collect] step i: ... cte=.. speed=..` → progress、`RESULT steps=.. mean_cte=.. max_cte=.. crashed=.. out=..` → done 结果、`[mac-collect] 错误: ..`/非零退出 → error；stop 用 `os.killpg(SIGTERM→SIGKILL)` 终止整组（让脚本 EXIT trap 完成 Mac 侧 sim/隧道清理）；同时只允许一个 running job。解析函数抽为模块级纯函数（parse_step_line/parse_result_line/parse_error_line）便于单测。
    - `web_ui/backend/routers/simcollect.py`（新增）：`POST /api/simcollect/start`（steps/kp/kd/throttle/min_throttle/keep_sim，已有任务在跑 409）、`GET /api/simcollect/{job_id}/status`、`POST /api/simcollect/{job_id}/stop`、`GET /api/simcollect/{job_id}/events`（SSE，含 15s keep-alive 心跳）。
    - `web_ui/backend/main.py`：挂载 simcollect router（`/api/simcollect`）。
  - 前端：
    - `web_ui/frontend/src/services/api.ts`：新增 `SimCollectStartParams`/`SimCollectJobState`/`SimCollectResult`/`SimCollectStatus` 类型与 `startSimCollect`/`getSimCollectStatus`/`stopSimCollect`/`createSimCollectEventStream` 四函数。
    - `web_ui/frontend/src/hooks/useSimCollectJob.ts`（新增）：自包含 local state，SSE 优先推送 progress/log/status，SSE 断开且未到终态自动降级 2s 轮询 status 兜底；409 → 已有任务在跑提示。
    - `web_ui/frontend/src/components/drive/SimCollectCard.tsx`（新增）：卡片 UI——标题/说明、步数输入、可折叠高级参数（KP/KD/油门/最低油门）、开始/停止按钮、运行中进度条+实时 cte/速度、完成结果摘要（步数/mean|cte|/max|cte|/是否冲出/输出目录）、出错信息+可展开日志；全文案走 i18n。
    - `web_ui/frontend/src/pages/DrivePage.tsx`：根容器主 flex 行后插入 `<SimCollectCard />` 全宽卡片（最小侵入，未重排其它结构）。
    - `web_ui/frontend/src/i18n/messages/drive.ts`：新增 `drive.simCollect*` 词条 25 条（zh/en 双份）。
  - 测试同步：`web_ui/backend/tests/test_simcollect.py` 12 项（行解析纯函数 + start/status/stop/conflict 404/错误退出，子进程级 FakeProcess mock）；后端 `pytest tests/` 118 项全绿。前端 `SimCollectCard.test.tsx` 5 项（mock `useSimCollectJob` 控制 idle/running/done/error 状态断言文案与参数）；前端 `vitest run` 25 文件 138 项、`tsc -b`、`npm run build` 全绿。端到端实测：worktree 后端（8123）跑 `POST /simcollect/start {steps:20}` → SSH 启 Mac sim → 采 20 步 → status=done、result 正确解析、数据落 `mycar/sim_collect_20260823_141731`。
  - 注：仅 DD 改动，Firmware 无改动、无需 OTA。采集编排脚本与采集脚本（`mycar/collect_sim_mac.sh`、`mycar/collect_sim_data.py`）为本机工作目录文件、非 git 仓库，不在本次 commit 范围（已在前序 mycar 工作中就绪）。全程纯本地，未碰 GitHub。

## 2026-08-23 (163)

- fix(trainer): 修复 macOS 远端训练 loss 发散——createcar 模板 mixed_float16 加 macOS 门控 + createcar 成功后远程 sed 补丁立即生效；顺带修 train() comment 位置参数错落 bug
  - 背景（问题 8「训练 loss 上升」排查实锤）：同一批 12531 条数据、同一代码，本机（NVIDIA CUDA）训练收敛（val_loss→0.017），Mac（Apple Metal）3/3 发散（train loss 0.47→2.60、val 降）。createcar 生成的 `train.py` 无条件 `mixed_precision.set_global_policy('mixed_float16')`——CUDA 上正常，Metal/CPU 上数值不稳定导致发散。
  - `donkeycar/templates/train.py`：mixed_float16 由无条件启用改为「非 macOS 且有 GPU」才启用（`if gpus and sys.platform != 'darwin':`，否则打印跳过原因）；`/home/dkc/projects/mycar/train.py`（本机工作目录副本，非 git 文件）同步补 macOS 门控——原仅有 GPU 门控，而 Metal 会被 `list_physical_devices('GPU')` 识别为 GPU 从而误开 fp16。
  - `donkeycar/management/train_online.py`：`setup_remote_workspace()` 在 createcar 成功后调用新增 `_patch_remote_train_py_if_macos()`——远程 `uname -s` 检测为 Darwin 则对生成的 `train.py` 执行 `sed -i.bak 's/mixed_precision\.set_global_policy(policy)/pass …/'` 禁用混合精度（`-i.bak` 粘连形式 GNU/BSD sed 均兼容，已对旧/新两版模板干跑验证产出合法 Python；失败只记日志不阻断训练）。远程训练用的是远端 env 自带模板，模板修复要等远端更新 env 才生效，此补丁让修复立即到达 Mac；`WebOnlineTrainer` 经父类 `setup_remote_workspace` 覆盖，web 与 CLI 两路径全覆盖。
  - 顺带修（8.21 已发现的潜伏 bug，与 loss 发散无关）：模板与 mycar/train.py 的 `train(cfg, tubs, model, model_type, comment)` 位置传参会错落到 `train(cfg, tub_paths, model, model_type, transfer, comment)` 的 `transfer`（仅传 `--comment` 时触发），均改为 `comment=comment` 关键字传参。
  - 测试同步：`tests/test_online_trainer_workspace.py` 两个既有用例适配新增 uname 调用（createcar 断言改用 call_args_list），新增 2 用例（Darwin 远端收到指向 createcar 路径的 sed 补丁命令并记日志；sed 失败不阻断、仍返回工作目录）；新增 `tests/test_train_template_fp16.py` 3 项（darwin 门控存在、`set_global_policy(policy)` 仍保留、`comment=comment` 关键字传参）。另修复两个 Tony 上本就在失败的 stale 测试：`test_tub_image_cache.py`（(162) 把 `/tub/image` 改同步后遗留的 `asyncio.run` 调用）与 `test_tub_manager_auto_refresh.py`（#178 把自动刷新逻辑从 App.tsx 迁到 TubManagerPage.tsx 后未同步的断言目标）。`pytest tests/ web_ui/backend/tests` 374 项全绿。
  - 注：仅 DD 改动，Firmware 无改动、无需 OTA；改动作用于远程训练链路，不影响本机 8000/8001 可见页面，无需重建 dist。远程补丁覆盖此后每次新建工作区的训练（含续训 import 的同一 train.py）；存量旧工作区的续训（断点续训功能仍在 dd-deploy 在制、未入 Tony）不在本次范围。Mac 远端 env 仍建议日后用本地 Tony 源码重装以彻底对齐。全程纯本地，未碰 GitHub。

## 2026-08-23 (162)

- perf(tub-library): 录制视频库回放改墙钟调度冲刺 60 FPS——帧未加载完跳过不停摆、抖动后自动追帧、长停顿原地续播；后端 /tub/image 改线程池执行消除事件循环阻塞
  - 背景：回放帧率两轮优化（(121) 播放绕过 React 直画 canvas、(125) 去热路径多余 setState/去 backdrop-blur）后仍达不到 60 FPS。剩余瓶颈不在主线程开销，而在调度策略与逐帧取图：旧播放循环每 tick 最多推进 1 帧、下一帧图片未 ready 就整段停摆等它（且已消耗的墙钟时间永久丢失、不追帧），rAF 频率又恰好是 60Hz 零余量——任何网络/调度抖动都直接变成可见卡顿，FPS 角标（按实际换帧统计）随之跌落。
  - `web_ui/frontend/src/components/TubLibrary.tsx`：
    - 播放循环改为墙钟调度：目标帧 = 播放起点帧 + 经过时间 / 帧间隔（`playStartTimeRef`/`playStartFrameRef` 替代表述相位递增的 `lastFrameTimeRef`）；每个 rAF tick 在 `(当前帧, min(当前帧+MAX_CATCHUP_FRAMES=10, 目标帧)]` 窗口内画最后一个图片已 ready 的帧——中间未 ready/损坏的帧直接跳过（`img.complete && img.naturalWidth > 0` 判定，顺带消除旧逻辑对 404 破图 `drawImage` 抛异常中断播放的隐患），不再一帧未 ready 就停摆；网络恢复后按每 tick 最多 10 帧自动追平墙钟进度。
    - 落后墙钟超过 `MAX_RESUME_LAG_FRAMES=60` 帧（~1s，切后台/网络卡死）时从当前帧重新对表继续 1x 播放，不快进不追帧爆冲。
    - 预取与节流 UI 更新由「帧号取模」改为「越过 6 帧边界」判定（追帧跳号时不错过）；FPS 角标语义不变（每秒实际换帧数）。
  - `web_ui/backend/routers/tub.py`：`GET /tub/image` 由 `async def` 改为同步 `def`（Starlette 线程池执行）——此前缓存未命中时在事件循环里同步 `open().read()` 整文件，一次冷读卡住全部并发帧请求与遥测；图像 LRU 缓存 `_cache_get`/`_cache_put` 加 `_image_cache_lock`（threading.Lock）保证线程池并发安全。
  - 测试同步：`TubLibrary.test.tsx` 新增 2 项（手工泵 rAF + Mock Image 控制按 URL 就绪——缺帧跳过不停摆继续按墙钟推进；5s 突跳后原地续播不快进）；前端 `vitest run` 24 文件 133 项、`tsc -b`、`npm run build` 全绿；后端 `pytest` 106 项全绿。
  - 注：仅 DD 改动，Firmware 无改动、无需 OTA；收尾后部署本机 8000。全程纯本地，未碰 GitHub。

## 2026-08-23 (161)

- fix(trainer): 训练主机配置表单（本机/IP/密码）抑制苹果「存储密码？」与「强密码」建议——密码框声明 new-password + 密码管理器忽略属性，主机/用户名框 autocomplete=off
  - 背景：Trainer 页训练主机配置（`RemoteConfigForm`，本机/车载电脑/云端三档共用）里主机 IP、用户名、密码三个输入框全无 autocomplete 属性；Safari/iOS 把「用户名 + type=password」组合识别为登录表单，输入密码后弹系统级「是否存储此密码」，并可能给出「强密码」建议——这里是 SSH 训练主机凭据，不是网站账号，提示无意义且打扰。ESP32 侧 STA 配网同款问题已在固件 v1.8.59 修复，本次对齐 DD 侧。
  - `web_ui/frontend/src/components/trainer/RemoteConfigForm.tsx`：密码框加 `autoComplete="new-password"`（声明为设置新密码而非登录凭据，Safari/Chrome 不弹保存提示）+ `data-1p-ignore` / `data-lpignore` / `data-form-type="other"`（1Password/LastPass/Dashlane 等忽略）；主机 IP 与用户名框加 `autoComplete="off" autoCapitalize="none" spellCheck={false}`（破除登录表单启发式，顺带关闭 iOS 首字母大写与拼写检查）。纯属性改动，无逻辑变化。
  - 测试同步：新增 `web_ui/frontend/src/components/trainer/RemoteConfigForm.test.tsx`（2 项——密码框 new-password + 三个忽略属性；主机/用户名框 autocomplete=off/autocapitalize/spellcheck）。

## 2026-08-23 (160)

- fix(console): DD 顶栏 DEV 开关显示与车端实际状态不一致——缓存 IP 失效不自愈 + 未知态误显示为「关」
  - 背景：车端 Drifter Console 的 DEV 开关为开，但 DD 顶栏的 DEV 开关显示为关。实测车端 `/api/devmode` 直连、DD 后端 `/api/console/proxy` 代理、`/api/status` 的 `dev_mode=1` 三处均返回开——固件与后端代理链路无问题，根因在 DD 前端。
  - 根因一（IP 缓存失效）：`web_ui/frontend/src/hooks/useConsoleDevice.ts` 把车端 IP 缓存进 `sessionStorage`（`donkeydrifter.console.ip`），整个 tab 会话内不再重扫；车端换 IP（车 AP 192.168.4.1 ↔ 家里 Wi-Fi 192.168.3.x、DHCP 重租）后轮询经代理 10s 超时失败。
  - 根因二（未知态误显示）：`web_ui/frontend/src/components/ConsoleControls.tsx` 的 `ConsoleDevToggle` fetch 失败时 `setEnabled(null)`，而 `null` 与 `false` 走同一灰底「关」样式，且按钮可点但点击直接 return——用户无法区分「DEV 关」与「读不到状态」。
  - 修复：
    - `useConsoleDevice.ts`：新增导出 `invalidateConsoleDeviceCache()`（清 sessionStorage 与模块级缓存）与 hook 返回值 `refresh()`（失效缓存并重扫，`attempt` state 驱动 effect 重跑）；扫描不到车端时以 10s 慢速重试（`RETRY_SCAN_MS`），车重新上线自动恢复。顺带修掉一个随 refresh 暴露的潜伏 bug——`resolveConsoleIp` 里 `inFlight` 的清理原放在 IIFE 的 `finally` 中，同步完成路径（sessionStorage 命中、全程无 await）下 finally 先于 `inFlight = ...` 赋值执行，导致 inFlight 永久卡住为旧 promise、之后所有 resolve 都吃旧值；改为把清理回调挂在 promise 的 `.finally()` 上（微任务，时序安全）。
    - `ConsoleControls.tsx`（仅 `ConsoleDevToggle`）：`fetchDevMode` 的 catch 分支除 `setEnabled(null)` 外调用 `refresh()`——ip 更新后 `fetchDevMode` 随依赖重建，既有 effect 自动用新 IP 重取，一个轮询周期内自愈；渲染上 `enabled === null`（含初次加载中）按「未知/不可达」处理——按钮 disabled、去 hover 高亮、title 复用既有 `console.unreachable` 词条，不再伪装成「关」。`ConsoleMuteButton`/`ConsoleOtaButton` 本次不动。
  - 测试同步：`ConsoleControls.test.tsx` 三处 `useConsoleDevice` mock 补 `refresh` 字段，新增 2 用例（fetch 失败触发 refresh 重扫；未知态 disabled + unreachable title 而非「关」样式）；新增 `useConsoleDevice.test.ts` 4 用例（扫描缓存、sessionStorage 复用不重扫、refresh 失效旧 IP 重扫新 IP——覆盖 inFlight 修复、扫不到时慢速重试并自动恢复）。`npx tsc -b` 与 `vitest run`（23 文件 129 项）全绿。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；全程纯本地，未碰 GitHub。

## 2026-08-22 (159)

- fix(launcher): 启动中转页标签标题由 "Donkey" 改为 "Donkey Drifter"——新标签页一开即显示最终名称
  - 背景：Launcher 菜单 6 号「Donkey Drifter」点击后，新标签页先打开启动中转页 `LAUNCH_DRIVE_HTML`（转圈 + 轮询 + 跳转 DD），其 `<title>` 为 "Donkey"，跳转后才由 DD 前端 `DonkeyDrifter` 标题接管——标签页先显示 "Donkey" 过一会才变。
  - 修复（`donkeycar/launcher/server.py`，1 行）：`LAUNCH_DRIVE_HTML` 的 `<title>Donkey</title>` 改为 `<title>Donkey Drifter</title>`，与菜单项名称一致；`MENU_HTML`（Launcher 菜单页自身标题）不在诉求范围，未动。
  - 测试同步：`pytest tests/test_launcher_language_autodetect.py tests/test_launcher_menu_actions.py` 38 项全绿；无测试断言该 `<title>`，无需改测试。
  - 注：仅 Launcher 后端页面改动，Firmware 无改动、无需 OTA；全程纯本地，未碰 GitHub。

## 2026-08-22 (158)

- fix(tub-editor): 两次点击选择——锚点改模块级变量并在 mousedown 处理，修复选区恒为最左最右
  - 背景：两次点击选择功能在连续多轮反馈中始终表现为「不管怎么点，选中的永远是最左和最右两个点」（如点 A→B→C→D 选 [A,D] 而非 [C,D]）。
  - 根因：锚点存于组件内 `useRef`，且选择逻辑挂在 `onClick`——组件重挂载/事件时序问题导致锚点丢失或滞后，第二次以后的点击未按「上次点击点」为锚更新。
  - 修复（`web_ui/frontend/src/components/TubEditor.tsx`，9 增 31 删）：
    - 锚点从 `selectionAnchorIndexRef`（useRef）改为模块级变量 `globalSelectionAnchorIndex`，避免组件重新挂载时锚点被重置为 null；
    - 选择逻辑从 `handleClick`（onClick）移入 `handleMouseDown`（mousedown 立即处理，不依赖 click 事件合成时序），删除 `handleClick` 与其 JSX 绑定；
    - Escape 清锚点同步改用模块级变量。
  - 验证：`tsc --noEmit`、`vitest run`（22 文件 123 项）、`npm run build` 全部通过；并用 geckodriver + 无头 Firefox 对 8000 在线实例做真实鼠标点击测试：单击（20%）无选区 → 50% 得 [2336,6212] → 65% 得 [6212,8143] → 80% 得 [8143,10081] → 回跳 30% 得 [3623,10081]——每一步都是「最近两次点击」的区间，含向前回跳场景。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾合入本地 Tony（efe0e943）后重建 dist 部署 8000 并复测通过。全程纯本地，未碰 GitHub。
# 2026-08-22 (170)

- feat(connector): CC 页顶栏「重新扫描」右侧新增「手柄校准」按钮——点击经 postMessage 让内嵌车端视图打开校准弹窗
  - 背景：车端 v1.8.47 起漂移/Judge 设置在 CC 内嵌视图默认展开后，「调校」行只剩手柄校准一个按钮；用户要求把该按钮移到 CC 页顶部「重新扫描」右边，并删掉内嵌视图里的「车辆设置」标题与「调校」行框（车端 v1.8.49 已整行隐藏）。
  - 改动（`web_ui/frontend/src/components/CarSettingsPanel.tsx`）：工具行新增「手柄校准」Button（Gamepad2 图标，未选设备时禁用）；点击 `iframeRef.current?.contentWindow?.postMessage({type:'dd-open-joystick-cal'}, 'http://<selectedIp>')`——沿用 DrifterConsolePage 静音同步的同款 postMessage 通道，车端页面监听后调用 `openJoystickCalModal()`，弹窗在内嵌 iframe 可视区内居中打开。iframe 加 `ref`。
  - i18n：`web_ui/frontend/src/i18n/messages/connector.ts` 新增 `connector.joystickCal`（手柄校准 / Joystick Cal）与 `connector.joystickCalHint`（悬停提示，中英）两键。
  - 测试同步：新增 `CarSettingsPanel.test.tsx`——按钮位于重新扫描右侧、点击后对 iframe contentWindow postMessage `{type:'dd-open-joystick-cal'}` 与正确 targetOrigin、无设备时禁用；`vitest run` 23 文件 125 项全部通过。
  - 注：仅 DD 前端改动；按用户要求全流程纯本地（本地功能分支 commit，不合 Tony、不碰 GitHub）；cp 到 dd-deploy 重建 dist 部署 8000/8001。需配合车端固件 v1.8.49+（含 `dd-open-joystick-cal` 监听分支与 setTitle/setRow 隐藏）。

## 2026-08-22 (169)

- refactor(connector): CC 页删除「车辆设置」外层卡片框与标题——内容直接平铺，避免与内嵌车端视图的「车辆设置」标题重复
  - 背景：CC 页面精简后整页只剩车辆设置，外层 Card + 标题（扳手图标 +「车辆设置」+ 副标题）与内嵌 iframe 里车端的「车辆设置」标题重复，用户要求删掉外层标题和大框。
  - 改动（`web_ui/frontend/src/components/CarSettingsPanel.tsx`）：移除 `Card`/`CardHeader`/`CardContent`/`SectionCardTitle`/`Wrench` 包装，根节点改为普通 `div.space-y-3`；内容（车辆选择下拉 + 重新扫描按钮 + `?embedded=1&settings=1&wifi=1` 内嵌视图）不变。
  - 依赖说明：本次改动基于本会话早先的 wifi 配网板块版本（`Tony-issue234-wifi-panel` 分支 commit `ed8d77bb` 的 CarSettingsPanel.tsx 文件版本，经 `git checkout ed8d77bb -- <file>` 取入本分支），与线上 dd-deploy 部署的未提交版本对齐。
  - 测试同步：`npm run build`（tsc + vite）、`vitest run`（22 文件 123 项）全部通过。
  - 注：仅 DD 前端改动；按用户要求全流程纯本地（本地功能分支 commit，不合 Tony、不碰 GitHub）；cp 到 dd-deploy 重建 dist 部署 8000/8001。

## 2026-08-22 (168)

- refactor(connector): CC 页删除「连接配置」「推送 Pilots」板块——页面精简为纯车辆设置中心
  - 背景：与拉取 Tub 同批查证——连接器配置 `~/.donkeycar_web_connector.json` 从未创建（SSH 车端从未配置）；推送 Pilots 的源目录 `<backend cwd>/models` 在部署实例中不存在（真实模型在 `mycar/models`，均为模拟器产物）；整套 SSH 管线面向"车上跑 donkeycar 主机"架构，与当前 ESP32 真车 + 模拟器训练的实际工作流不符。用户决策：两个板块都删。
  - 改动（`web_ui/frontend/src/pages/CarConnectorPage.tsx`）：页面精简为仅渲染 `CarSettingsPanel`（车辆设置）；删除全部 SSH 管线代码——连接配置卡、推送 Pilots 卡、`getConnectorConfig`/`setConnectorConfig`/`checkConnectorStatus`/`pushConnectorPilots` 引用、`useConnectorJob` 调用、相关 state 与图标。后端 `/connector/*` 接口与 `useConnectorJob` hook 文件保留不动，仅前端入口移除。
  - 测试同步：`npm run build`（tsc + vite）、`vitest run`（22 文件 123 项）全部通过。
  - 注：仅 DD 前端改动；按用户要求全流程纯本地（本地功能分支 commit，不合 Tony、不碰 GitHub）；cp 到 dd-deploy 重建 dist 部署 8000/8001。

## 2026-08-22 (167)

- refactor(connector): CC 页删除「拉取 Tub」板块——实证从未使用（数据流全走模拟器）
  - 背景：用户要求评估拉取 Tub 是否用得上。查证：连接器配置 `~/.donkeycar_web_connector.json` 从未创建（SSH 车端从未配置，功能无从执行）；各部署 checkout 的后端 `./data` 落地目录全空（零拉取记录）；近期数据目录全为模拟器产物（`data_sim*`、`sim_collect_*`）。用户决策：只删拉取 Tub，保留连接配置与推送 Pilots。
  - 改动（`web_ui/frontend/src/pages/CarConnectorPage.tsx`）：删除拉取 Tub 整卡及连带代码——`tubs`/`selectedTub`/`createNewDir` state、`loadRemoteLists`（远端 tub 列表只服务于该板块）、`refreshLocalTub`/`handlePullTub`、`pullConnectorTub`/`listConnectorTubs`/`loadTub`/`useStore`/`Download` 图标引用。后端 `/connector/tubs/*` 接口保留不动，仅 CC 前端移除入口。
  - 测试同步：`npm run build`（tsc + vite）、`vitest run`（22 文件 123 项）全部通过。
  - 注：仅 DD 前端改动；按用户要求全流程纯本地（本地功能分支 commit，不合 Tony、不碰 GitHub）；cp 到 dd-deploy 重建 dist 部署 8000/8001。

## 2026-08-22 (166)

- refactor(connector): CC 页删除整个「远程驾驶」板块——DriveApiBridge 回连地址全自动配置，无需手动项
  - 背景：用户确认回连地址应自动配置（前端默认值本就取自浏览器访问地址、localhost 自动换本机网卡 IP），输入框无存在必要；删掉输入框后整个远程驾驶板块也随之删除。
  - 改动（`web_ui/frontend/src/pages/CarConnectorPage.tsx`）：删除远程驾驶整卡（bridge URL 输入框、车辆在线状态、PID 显示、启动/停止驾驶、打开驾驶控制台按钮）及连带代码——`startConnectorDrive`/`stopConnectorDrive`/`getConnectorDriveStatus`/`getDriveCarWebSocketUrl`/`getConnectorLocalIps` 引用、`useDriveWebsocket`、`useNavigate`、`bridgeServerUrl`/`drivePid` state、bridge URL 自动修正 effect、`refreshDriveStatus`；`useConnectorJob` 改为无参调用（拉取/推送任务仍在用）。后端 `/connector/drive/*` 接口与 donkeycar 侧 `DRIVE_API_SERVER_URL` 自动注入逻辑保留不动，仅 CC 前端不再提供入口。
  - 布局：右栏清空后移除两列 grid，剩余三卡（连接配置、拉取 Tub、推送 Pilots）整栏纵向堆叠，`CarSettingsPanel` 位置不变。
  - 测试同步：`npm run build`（tsc + vite）、`vitest run`（22 文件 123 项）全部通过。
  - 注：仅 DD 前端改动；按用户要求全流程纯本地（本地功能分支 commit，不合 Tony、不碰 GitHub）；cp 到 dd-deploy 重建 dist 部署 8000/8001。

## 2026-08-22 (165)

- refactor(connector): CC 页删除「任务进度与日志」板块与远程驾驶「模型类型/Pilot」下拉（与 Drive 页重复）
  - 背景：用户精简 Car Connector 页面——任务日志板块从来用不上；远程驾驶卡里的模型类型与 Pilot 两个下拉在 Drive 页面已有同等功能（`ModelSelector` 组件 + `loadModelToCar`），属重复入口。
  - 改动（`web_ui/frontend/src/pages/CarConnectorPage.tsx`）：
    - 删除「任务进度与日志」整卡（进度条、完成/失败提示、日志滚动区、取消按钮）；`useConnectorJob` hook 保留（拉取/推送/启停任务仍靠它执行），仅解构精简为 `isJobRunning`/`startJob`，删除 `ScrollText` 图标引用。
    - 删除远程驾驶卡「模型类型」「选择 Pilot」双下拉及连带死代码：`MODEL_TYPES` 常量、`modelType`/`selectedPilot`/`remoteModels` state、`listConnectorModels` 调用（`loadRemoteLists` 改为只拉 tub 列表）；`handleDriveStart` 简化为只发 `bridge_server_url`（后端 `startConnectorDrive` 的 `model_type`/`pilot` 本为可选参数，无后端改动）。
    - i18n 键（`connector.modelTypeLabel`/`selectPilotLabel`/`jobLog` 等）保留不删，避免影响其它引用与 i18n 测试。
  - 重复功能审查结论（其余板块均保留）：连接配置（车端 SSH host/user/port/car_dir/key，与 Trainer 页训练主机配置是另一用途）、拉取 Tub、推送 Pilots、远程驾驶启停 + bridge URL + 车辆设置（CarSettingsPanel）均为 CC 独有功能，其它页面无重复。
  - 测试同步：`npm run build`（tsc + vite）、`vitest run`（22 文件 123 项）全部通过。
  - 注：仅 DD 前端改动，Firmware 无改动；按用户要求全流程纯本地（本地功能分支 commit，不合 Tony、不碰 GitHub）；改动文件 cp 到 dd-deploy 部署 worktree 重建 dist 部署 8000/8001。
## 2026-08-21 (154)

- feat(tub-editor): 底部滑块改为帧位置滑块——始终激活、与录制库进度条同步、thumb 改椭圆白色
  - 背景：TubEditor 底部滑块此前是缩放滚动条（`scrollProgress` 0~1），仅在图表放大时可用，用户无法用它快速定位帧；且 thumb 是圆形青色，与 Drive 页的椭圆白色不一致。
  - 修复：
    - `web_ui/frontend/src/components/TubEditor.tsx`：底部滑块从 `scrollProgress`（缩放滚动）改为 `currentIndex`（全局帧位置），`min=0 max=records.length-1 value=currentIndex onChange=setCurrentIndex`，`disabled` 条件从「未缩放时禁用」改为「无记录时禁用」——始终激活，拖动即定位帧；自动滚动 effect 从 `!isPlaying` 条件移除——非播放时拖滑块也自动滚动图表保持当前帧可见。删除不再使用的 `handleScrollSliderChange`。
    - 同步：滑块拖动 → `setCurrentIndex` → TubEditor 竖线移动 + TubLibrary 订阅 store 反向同步 `frame` → 顶部进度条跟随。双向同步已有机制（TubLibrary L302 store→frame、L314 frame→store），无需新代码。
    - `web_ui/frontend/src/index.css`：thumb 从 `width:16px height:16px` 圆形青色改为 `width:24px height:16px` 椭圆白色，与 Drive 页 ParameterPanel 滑块一致。
    - `web_ui/frontend/src/themes/theme-mus4.css`、`theme-light.css`：删除主题级 thumb 覆盖（基础样式已统一为白色椭圆）。
  - 测试同步：`tsc -b --noEmit`、`vitest run`（22 文件 123 项）、`npm run build` 全部通过。TubEditor 无单测（canvas/chart.js 组件），纯交互+样式改动。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (153)

- fix(tub-library): 点击播放不走的根因修复——播放循环启动时加初始预取，解除死锁
  - 背景：用户在录制视频库点击播放按钮后，视频不播放、进度条不走。
  - 根因：播放循环的 `step()` 在推进帧时检查下一帧图片是否已加载（`imageCacheRef.current.get(url)?.complete`），未加载则 `requestAnimationFrame(step); return;` 不推进帧。但预取（`prefetchFromIndex`）只在帧成功推进后才调用（每 6 帧一次），导致帧 1 图片永远不会被加载——预取等帧推进、帧推进等预取，形成死锁。
  - 修复：`web_ui/frontend/src/components/TubLibrary.tsx` 播放循环启动 effect 中，在 RAF 循环开始前调用 `prefetchFromIndex(frameRef.current)` 做初始预取（60 帧窗口），让前 60 帧图片在播放循环需要它们之前就开始加载。
  - 测试同步：`tsc -b --noEmit`、`vitest run`（22 文件 123 项）、`npm run build` 全部通过。TubLibrary 测试不覆盖播放逻辑，本次为时序 bug 修复，无需新增测试。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (152)

- revert(tub-manager): 回退一屏并排布局改动（143/148/149），恢复原始纵向滚动布局
  - 背景：143/148/149 三版尝试把录制视频库与 Tub 编辑器压缩到一屏内，但视频被压得太小、编辑器底部被裁，用户要求回退。
  - 回退（7 处 CSS 恢复，3 个文件）：
    - `TubManagerPage.tsx`：`flex flex-col gap-4 h-[calc(100vh-180px)] min-h-0` → `space-y-6`。
    - `TubLibrary.tsx`：Card `shrink-0` 移除；会话列表 `max-h-[24vh]`→`max-h-[520px]`；视频容器 `max-h-[36vh]` 移除；`RecordStats` 恢复 `h-[60px] w-[88px]` + `text-xs` + `text-lg`。
    - `TubEditor.tsx`：`chartCardClassName` 恢复 `min-h-[clamp(20rem,48vh,34rem)]`；图表容器恢复 `min-h-[12rem]`。
  - 验证：`diff` 对照 0dd0696d（改动前基线）确认 TubManagerPage/TubEditor 完全一致，TubLibrary 仅差异来自并行会话的 PR #353（下载优化，非本次布局改动）。
  - 测试同步：`tsc -b --noEmit`、`vitest run`（22 文件 123 项）、`npm run build` 全部通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (151)

- feat(launcher): KCW/DSH 每次点击都开新会话，不再复用旧窗口的旧会话
  - 背景：用户要求"不管是 KCW 还是 DSH，点击之后，不是搜索现在已经有的窗口，而是直接重新开一个新的 Session"。此前复用路径返回裸入口 URL（不带会话 ID），浏览器会显示上次的旧会话；冷启动路径的 `Session:` banner 虽带新会话但仅首次可用。
  - KCW（`donkeycar/launcher/kimi_web.py`）：新增 `_create_session(port, token, cwd_str)`——通过 `POST /api/v1/sessions` REST API 在已运行的 kimi web 实例上创建新会话，返回 session ID；新增 `_ensure_session_url(url, cwd_str, create_session_fn)`——URL 路径已是 `/sessions/<id>` 的（冷启动 banner）直接返回，裸入口（`/`）的创建新会话并插入路径。`launch_kimi_code_web()` 在三条返回路径（复用/冷启动/兜底复用）上统一调用 `_ensure_session_url`，每次点击都返回新会话专属 URL。
  - DSH（`donkeycar/launcher/dsh_web.py`）：DSH 没有 REST API 创建会话，改在前端侧清除当前会话指针。新增 `_mark_new_session(url)`——给入口 URL 追加 `?dsh_new_session=1`；扩展 `_PATCH_UUID_NEW` 补丁（client.js）注入检测逻辑：URL 带 `?dsh_new_session=1` 时清除 `localStorage["dsh.sessions.current"]`，使 DSH 前端进入"New Session"空白视图。保留 `_PATCH_UUID_NEW_LEGACY`（旧版仅 UUID 补丁）做迁移检测，已打过旧版的文件自动升级。
  - `launch_dsh_web()` 在三条返回路径上统一调用 `_mark_new_session`。
  - 测试同步：`tests/test_launcher_kimi_web.py` 更新 5 项现有测试（增加 `create_session_fn` mock、预期 URL 含 `/sessions/<id>`），新增 4 项（`_ensure_session_url` 3 项 + `_create_session` API 调用验证 1 项）；`tests/test_launcher_dsh_web.py` 更新 7 项现有测试（预期 URL 含 `?dsh_new_session=1`），新增 2 项（`_mark_new_session` 幂等性 + `_PATCH_UUID_NEW` 含新会话标记验证）。全 launcher 169 项测试通过。
  - 注：仅 launcher Python 改动，Firmware 无改动、无需 OTA；收尾后部署 8000 + 重启 launcher 生效。

## 2026-08-21 (150)

- fix(drive): 摄像头未连接时去掉四角取景框，仅保留容器圆角
  - 背景：摄像头离线时 VideoStream 组件渲染 4 个 `span`（左上/右上/左下/右下角）拼出 L 形取景框，每角有一横一竖的 border 弧线，四个角出现黑色直角块，用户希望只保留容器本身的圆角。
  - 修复：删除 `VideoStream.tsx` 中 `{!webRtcVisible && status !== 'connected' && (<>…4 个 span…</>)}` 整块，替换为一行注释。容器圆角由 `DrivePage.tsx` 视频容器 `rounded-lg overflow-hidden` 提供，删后四角仅呈现干净的圆角。
  - `web_ui/frontend/src/components/drive/VideoStream.tsx`：删除四角取景框 span 块。
  - 测试同步：`npx vitest run`（22 文件 123 项全通过）、`npm run build` 通过。纯删除改动，无新增单测。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (149) bf88f76f (feat(launcher): KCW/DSH 每次点击开新会话)

## 2026-08-21 (148)

- fix(tub-manager): 修正一屏布局——视频画面放大、Tub 编辑器底部滑块不再被裁
  - 背景：上一版（143）把录制视频库与 Tub 编辑器改为一屏并排，但视频 `max-h-[22vh]` 压得太小看不清，图表容器 `min-h-[12rem]`（192px）占满空间把底部滚滑块+选区/删除指示条挤出 `overflow-hidden` 可见区域。
  - 修复：视频容器 `max-h-[22vh]`→`max-h-[30vh]`（1080p 下 237px→324px，画面明显更大）；图表容器 `min-h-[12rem]`→`min-h-[8rem]`（192px→128px，给底部滑块留足空间）。
  - `web_ui/frontend/src/components/TubLibrary.tsx`：视频容器 max-h 调大。
  - `web_ui/frontend/src/components/TubEditor.tsx`：图表容器 min-h 调小。
  - 测试同步：`tsc -b --noEmit`、`vitest run`（22 文件 123 项）、`npm run build` 全部通过。纯 CSS 改动。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

- fix(tub-library): 下载 tar.gz 改为 pipe+线程流式响应，Safari 立即弹出下载通知
  - 背景：此前 `download_session` 端点先把整个 tar.gz 构建到 `BytesIO` 内存缓冲（遍历所有 record、读所有 JPEG、gzip 压缩），完成后才 `StreamingResponse` 开始发送。浏览器要等好几秒才收到第一个字节，Safari 不会在等待期间弹出下载通知。
  - `web_ui/backend/routers/tub.py`：改用 `os.pipe()` + `threading.Thread`——后台线程把 tar.gz 写入管道写端，`StreamingResponse` 的生成器从管道读端 `read(65536)` 逐块 yield。浏览器在第一张图片压缩完成时（毫秒级）就收到数据，立即弹出下载通知并显示进度条。新增 `import threading`。
  - 测试同步：后端 `pytest -q` 106 项通过（无 download_session 专属测试，不涉及）。
  - 注：仅 DD 后端改动，Firmware 无改动、无需 OTA；收尾后重启 8000 后端部署。

## 2026-08-21 (147)

- fix(drive): 遥测图例「全选」框在全选状态下变蓝
  - 背景：上一轮 (142) 加的「全选」勾选框固定用 `accent-slate-400`（灰色），全选时没有「已全选」的视觉反馈；用户希望全选状态下勾选框被勾上且变蓝。
  - `web_ui/frontend/src/components/drive/TelemetryChart.tsx`：「全选」`input` 的 `className` 从固定 `accent-slate-400` 改为 `allSelected ? 'accent-blue-500' : 'accent-slate-400'`——全选时蓝色勾、半选/未选时灰色（半选仍显示 indeterminate 横杠）。
  - 验证：`npx vitest run src/components/drive/TelemetryChart.test.tsx` 11 项通过、`npm run build` 通过；临时预览端口实测两个「全选」框在全选态 `checked:true`、`accent-color: rgb(59,130,246)`（blue-500）。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (146)

- fix(frontend): 移除 DD 标签栏「C Code」入口按钮及其全部配套代码（后端路由 / launcher 端点 / 前端组件 / i18n / 测试），恢复为 Kimi Code Web + DeepSeek Harness 两个弱化入口
  - 背景：C Code 入口（条目 (137) / PR #337 引入）经实际使用后用户决定移除；Claude Code 无官方 web UI，复用 launcher 网页终端的方案体验不佳，遂删除。
  - `donkeycar/launcher/server.py`：删除 `POST /api/launch/claude-code` 端点分发与 `_handle_launch_claude_code()` 方法（返回网页终端 URL 的实现）；清理仅 claude-code 使用的 `import shlex`、`from urllib.parse import quote`、`from donkeycar.launcher.kimi_web import _entry_host`（`_KIMI_WEB_CORS_HEADERS` 保留——kimi/dsh 仍在用）。
  - `web_ui/backend/routers/launch.py`：删除 `POST /claude-code` 转发路由与 `launch_claude_code` 函数；docstring 改回只描述 kimi-code-web / dsh 两个端点。
  - `web_ui/frontend/src/services/api.ts`：删除 `launchClaudeCode` 函数。
  - `web_ui/frontend/src/components/EnterButtons.tsx`：删除 `CCodeEntryLink` 组件；lucide import 去掉 `Terminal`；api import 去掉 `launchClaudeCode`。
  - `web_ui/frontend/src/components/Layout.tsx`：桌面导航与移动菜单两处删除 `<CCodeEntryLink />` 及 import；注释去掉「C Code」。
  - `web_ui/frontend/src/i18n/messages/common.ts`：zh + en 各删除 `cCode` 5 键（`cCode` / `cCodeTitle` / `cCodeStarting` / `cCodeFailed` / `cCodeNetworkError`）。
  - `web_ui/frontend/src/components/EnterButtons.test.tsx`：删除 `describe('CCodeEntryLink')` 测试块及相关 mock（`launchClaudeCode` / `mockLaunchCCode`）；import 去掉 `CCodeEntryLink`。
  - 删除文件 `tests/test_launcher_claude_code.py`（claude-code 端点专属测试，端点已移除）。
  - `web_ui/backend/tests/test_launch.py`：保留文件（仍覆盖 kimi / dsh 转发），删除 claude-code 用例、路由注册断言改回两条（kimi-code-web / dsh）。
  - 测试同步：`pytest web_ui/backend/tests/test_launch.py tests/test_launcher_kimi_web.py tests/test_launcher_dsh_web.py -q` → 108 passed；`npx vitest run src/components/EnterButtons.test.tsx` → 8 passed；`npx tsc --noEmit` 通过。
  - 注：配套固件侧 DC 头部 C Code 按钮移除在 Firmware 仓库 v1.8.32；收尾后部署 DD 到 8000 + OTA 刷车验证。


## 2026-08-21 (145)

- fix(layout): DD 左上角 logo 与 Drifter Console 图标同尺寸（box-sizing 改 content-box，总 34px）
  - 背景：上一轮对齐了圆角与边框色，但 DD logo 仍比 DC 小一圈。根因：DC headerLogo 是 `width:32px` + `border:1px`（content-box，边框外凸，总 34px）；而 Tailwind preflight 把 `*` 默认设为 border-box，DD 的 `w-8 h-8`(32px) + 1px border 被算进 32px 内，图片只有 30px、整体 32px，比 DC 小 2px 且边框压在图内。
  - `web_ui/frontend/src/themes/theme-mus4.css` / `theme-light.css`：`.header-logo` 规则内新增 `box-sizing: content-box;`（与 DC 一致，32px 内容 + 1px 边框外凸 = 34px）；圆角 8px、边框色随主题不变。
  - `web_ui/frontend/src/components/Layout.tsx`：注释同步更新为「32px 内容 + 1px 边框外凸（content-box，总 34px）」。
  - 测试同步：`cd web_ui/frontend && npm run build`（tsc + vite）通过、`npx vitest run` → 22 文件 126 项全绿。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。


## 2026-08-21 (144)

- fix(tub-library): 下载改为浏览器原生 HTTP 下载，Safari 立即弹出下载通知+进度条
  - 背景：此前 `downloadTubSession` 用 axios `responseType:'blob'` 先把整个文件下载到内存，再用 blob URL 触发保存。Safari 不会在"内存下载"阶段显示下载通知，用户只看到图标弹跳却无下载进度条。
  - `web_ui/frontend/src/services/api.ts`：`downloadTubSession` 从 async axios blob 改为同步——直接构造 `<a href="服务器URL">` + `link.click()` 让浏览器原生发起 HTTP 下载。后端已设 `Content-Disposition: attachment`，浏览器立即显示原生下载通知与进度条。函数签名去掉 `start_time_ms`（文件名由后端 Content-Disposition 设置）。
  - `web_ui/frontend/src/components/TubLibrary.tsx`：`handleDownload` 改为同步调用，`downloadingId` 设 1 秒后自动清除作为点击视觉反馈，实际下载进度由浏览器原生 UI 显示。
  - 测试同步：`TubLibrary.test.tsx` 下载测试参数去掉 `start_time_ms`，断言改为同步调用；`npx vitest run --root . src/components/TubLibrary.test.tsx` 6 项通过，`npx tsc -b --noEmit`、`npm run build` 通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署到 8000。

## 2026-08-21 (143)

- feat(tub-manager): 录制视频库与 Tub 编辑器一屏并排显示，无需滚动切换
  - 背景：TubManagerPage 用 `space-y-6` 简单纵向堆叠，TubLibrary 的 `aspect-video` 播放器在宽屏上高度达 ~480px+、会话列表 `max-h-[520px]`，TubEditor 图表 `min-h-[clamp(20rem,48vh,34rem)]` 至少 320px，两者合计远超视口高度，用户必须上下滚动才能分别看到录制库和编辑器曲线。
  - 修复：TubManagerPage 容器改为 `flex flex-col gap-6 h-[calc(100vh-200px)] min-h-0`，视口高度约束的 flex 列；TubLibrary 加 `shrink-0` 不抢空间、会话列表 `max-h-[520px]`→`max-h-[30vh]`、播放器加 `max-h-[22vh]` 约束高度；TubEditor 图表卡片 `min-h-[clamp(20rem,48vh,34rem)]`→`min-h-0 flex-1`，撑满剩余空间。CardContent 已有 `flex-1 min-h-0`、图表容器已有 `flex-1 min-h-[12rem]`，无需再改内部。
  - `web_ui/frontend/src/pages/TubManagerPage.tsx`：容器 div 改 flex 列 + 视口高度约束。
  - `web_ui/frontend/src/components/TubLibrary.tsx`：Card 加 `shrink-0`；会话列表 `max-h` 改 `30vh`；播放器容器加 `max-h-[22vh]`。
  - `web_ui/frontend/src/components/TubEditor.tsx`：`chartCardClassName` 从 `min-h-[clamp(20rem,48vh,34rem)]` 改为 `min-h-0 flex-1`。
  - 测试同步：`tsc -b --noEmit`、`vitest run`（22 文件 125 项）、`npm run build` 全部通过。本次为纯 CSS 布局改动，未新增单测。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (142)

- feat(drive): 遥测曲线图例左侧加「全选」、全屏放大键挪到视频画面右下角
  - 背景：两个需求——① 两张遥测曲线底部勾选区各加一个「全选」：半选（部分勾选）时点击→全选，已全选时点击→全不选；② 全屏/放大键从原来避让遥测框的上方位置挪到整个视频画面的右下角。
  - `web_ui/frontend/src/components/drive/TelemetryChart.tsx`：`TelemetryLegend` 新增可选 `onToggleAll(select:boolean)`；左侧渲染「全选」勾选框——已全选时 `checked`、半选时用 ref 设 `indeterminate` 横杠、点击调 `onToggleAll(!allSelected)`（全选→全不选、半选/全不选→全选）。`TelemetryChart` 内部（非受控时）提供 `toggleAll` 给自身图例；受控时不渲染（由父组件处理）。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：新增 `setSteeringAll`/`setThrottleAll`（一次性把整组 key 设为显示或隐藏）传给两个 `TelemetryLegend`；全屏按钮位置由 `fullscreen ? 'bottom-60' : 'bottom-44'` 改为固定 `bottom-3`（与遥测浮层同 `right-3/bottom-3` inset，叠在曲线之上 z-30），即整个视频画面右下角。
  - i18n：`driveviz.ts` 新增 `driveViz.selectAll`（zh「全选」/en「Select All」）。
  - 测试同步：`TelemetryChart.test.tsx` group 模式勾选框计数 6→7（含「全选」）；新增回归「半选时点击→全选、已全选时点击→全不选」（覆盖 indeterminate）。`npx vitest run TelemetryChart` 11 项、`npx vitest run` 22 文件 126 项、`tsc -b --noEmit`、`npm run build` 全部通过。
  - 验证：临时预览端口实测——全屏按钮位于右下角（距视频右边/下边各 12px，与遥测浮层对齐）；两组图例各 1 个「全选」（共 2 个 + 12 条曲线勾选框 = 14 个）。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (141)

- fix(launcher): avahi AAAA 防护改用 0.8 正确键名 publish-aaaa-on-ipv4/use-ipv6（publish-aaaa-on-ipv6 不存在，误写会导致 avahi-daemon 拒绝启动、mDNS 全停）
  - 背景：条目 138 的入口 host IPv6/AAAA 防护（PR #340）在配置里写了 `publish-aaaa-on-ipv6`——avahi 0.8 的 `avahi-daemon.conf(5)` 没有这个键，重启时 avahi-daemon 报 `Invalid configuration key` 直接退出，mDNS 全停，tony007.local 反而彻底不可解析（用户实测报错更严重）。avahi 0.8 控制 AAAA 的正确键：`publish-aaaa-on-ipv4`（IPv4 mDNS 应答是否带 AAAA，默认 yes）、`use-ipv6`（IPv6 传输开关，默认 yes；IPv6 应答恒带 AAAA 无独立开关），两者都 no 才完全无 AAAA。
  - `donkeycar/launcher/kimi_web.py`：`_avahi_publishes_ipv6()` 改为解析 `publish-aaaa-on-ipv4` / `use-ipv6` / `publish-addresses` 三键（`publish-addresses=no` 视为安全；缺失/不可读/注释一律保守视为发布）。
  - 本机配置：`/etc/avahi/avahi-daemon.conf` 删除无效键，`[server] use-ipv6=no` + `[publish] publish-aaaa-on-ipv4=no`；重启后 daemon active，实测 `tony007.local` 只解析出 A（192.168.3.62）、AAAA 全无；launcher 入口恢复 `http://tony007.local:58640/`（A-only，无 IPv6 黑洞，origin 稳定）。
  - 测试同步：TestAvahiIpv6Entry 重写为双键语义（都关→False；只关其一→True；默认→True；注释忽略→True；`publish-addresses=no`→False；文件缺失→True）；kimi 测试文件 66 passed、launcher 回归 170 passed。
  - 注：仅 launcher 后端改动，Firmware 无改动、无需 OTA；已 ff 部署 worktree 并重启 donkeydrifter-launcher 生效。

## 2026-08-21 (140)

- fix(launcher): DeepSeek Harness 改用固定专属端口 58641 + 跨 launcher 重启复用，根治「置顶（手动排序）/当前会话/草稿丢失」
  - 背景：DSH 浏览器端的手动排序（localStorage `dsh.workspace.view.v5` 的 `sessionOrderByAccount`，即用户感知的「置顶」）、当前会话（`dsh.sessions.current`）、草稿（`dsh.conversation.chat`）均按 origin（协议+host+端口）隔离。host 维度此前已随 `_lan_url` mDNS 优先修复，但 DSH 冷启动用 `--port 0` 随机端口、复用登记 `_SPAWNED` 仅是 launcher 进程内存——launcher 一重启必冷启动新端口，origin 必变，localStorage 偏好全丢（launcher 日志实锤：14 天 8 次启动 8 个端口、零次复用）。与 Kimi Code Web 的 origin 漂移是同一个病的端口维度，KCW 已由固定端口 `KIMI_WEB_PORT = 58640` 根治，本次对齐。
  - `donkeycar/launcher/dsh_web.py`：新增 `DSH_WEB_PORT = 58641`，冷启动由 `--port 0` 改为固定端口；新增 `_probe_dsh_fixed_port()`——GET 回环固定端口根路径，200 且响应体含 DSH 特征标记 `__DSH_BOOT__` 才视为存活 dsh（防误复用占用该端口的外部服务）；`_live_spawned_url()` 在 `_SPAWNED` 无存活条目后兜底探测固定端口（launcher 重启后也能复用存活实例，端口不再变）；`_spawn_and_capture` 失败后再探一次固定端口兜底复用（对齐 `kimi_web.py` 冷启动失败语义）；模块与各函数 docstring/注释全量对齐新语义。`_PATCH_YAML` 端口表达式跟随 `--port`、`--trusted-host` 裸 host 匹配任意端口，均无需改动。
  - 测试同步：`tests/test_launcher_dsh_web.py` 既有用例由随机端口/`--port 0` 改为固定 58641；新增回归——冷启动与复用两条路径入口 URL mDNS 优先（`test_spawn_url_prefers_mdns_host`/`test_reuse_url_prefers_mdns_host`，此前 DSH 侧零直接断言）、`TestFixedPortReuse`（登记空+固定端口存活→跨重启直接复用；200 无标记→不复用走冷启动；spawn 失败→兜底探测复用）、`TestProbeDshFixedPort` helper 单测三项；新增 autouse fixture `_no_fixed_port_dsh` 防测试真实探测本机 58641。合并 origin/Tony（含 `_avahi_publishes_ipv6` 防护）后 mDNS 用例同步钉 `_avahi_publishes_ipv6=False`。
  - 验证：`pytest tests/test_launcher_dsh_web.py test_launcher_kimi_web.py test_launcher_claude_code.py test_launcher_menu_actions.py test_launcher_drive_launch.py test_launcher_service_unit.py -q` → 159 passed。
  - 注：仅 launcher 改动，Firmware 无改动、无需 OTA；前端无改动、无需重建 dist；收尾后需重启 8090 launcher 部署验证（首次点击 DSH 会在 58641 冷启动新实例，原随机端口实例需清理）。

## 2026-08-21 (139)

- fix(tub-editor): Tub 编辑器会话视图 x 轴改用「会话内数组下标」，与录制库「N 帧」对齐
  - 背景：上一版（122）已实现「只显示录制视频库当前浏览视频的遥测曲线」，但图表 x 轴仍用整个 tub 的全局物理帧号 `_index`（当前会话记录物理位置在 3832~16742），右端显示 ~16742，与录制库的「12531 帧」对不上，用户误以为遥测没按当前视频过滤。
  - 根因：编辑器里范围输入框、悬停提示本就用「会话内数组下标」（0~N-1），唯独图表 x 轴用全局物理 `_index`，两套坐标不一致。
  - 修复：会话视图下把 TubEditor 图表坐标统一为「会话内数组下标」(0..N-1)——数据点、x 轴 min/max、播放头、选区框、指针取帧、底部滑块（选区绿条/删除红条）全部按数组下标定位；删除段在数组里无占位，压缩为连续曲线（红条收敛为细条标记删除位置）。未选中会话的全局视图保持物理 `_index` 与删除空洞不变；删除/恢复后端调用仍用物理 `_index`（数据操作不受影响）。
  - `web_ui/frontend/src/components/TubEditor.tsx`：新增 `isSessionScoped` / `isSessionScopedRef`；图表数据点 x 会话视图用 `originalIndex` 并跳过 null 断点；x 轴 min/max 会话视图用 `visibleRange.startIndex/endIndex`；`getIndexFromPointerX` 会话视图直接取整；播放头/选区框用数组下标；滑块绿条会话视图按数组下标百分比定位、红条经 `physicalToArrayPos` 映射到数组插入位置。
  - 附带修复（顺手，规则 8）：`web_ui/frontend/src/App.test.tsx` 的 `services/api` mock 补上 `launchClaudeCode`——PR #337 引入 `CCodeEntryLink` 后该 mock 缺此导出导致 App.test.tsx 4 项报错。
  - 测试同步：`npx tsc -b --noEmit`、`npx vitest run`（22 文件 125 项）、`npm run build` 全部通过。TubEditor 为 canvas/chart.js 组件、本仓库无其单测，本次坐标改动为纯展示层、不改数据操作，未新增单测。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (138)

- fix(launcher): KCW 入口 host 防 IPv6/AAAA 黑洞——avahi 发布 AAAA 时入口回退局域网 IPv4 IP，浏览器不再因选中 IPv6 连接黑洞报「无法连接到 Kimi 服务器」
  - 背景：DC 点击进入 Kimi Code Web 偶发报「无法连接到 Kimi 服务器」（fetch AbortError，前端 30s 超时）。排查实锤：POST /sessions/*/prompts 超时期间服务器侧零痕迹（无事件/无 llm 日志），请求根本没到达 kimi web；入口 URL host 是 mDNS 主机名 `tony007.local`，而 avahi 默认给 mDNS 名发布 AAAA（IPv6 地址）记录、kimi web 只监听 IPv4（0.0.0.0）——浏览器解析入口选中 IPv6 时（部分浏览器优先 IPv6、或 mDNS 缓存残留已轮换的临时地址）TCP 连接黑洞不立即失败，直到前端 30s 超时；WS 连接状态「connected」是旧连接，新 fetch 走新解析。
  - `donkeycar/launcher/kimi_web.py`：新增 `_avahi_publishes_ipv6()`（读 `/etc/avahi/avahi-daemon.conf` 的 `publish-aaaa-on-ipv6`，默认 yes；缺失/不可读/未显式关闭一律按「发布」保守处理）；`_entry_host()` 改为——avahi 不发布 AAAA 时才用 mDNS 主机名（origin 稳定，置顶/收藏不随 DHCP 换 IP 丢失，issue #168 后续），发布 AAAA 时回退局域网 IPv4 IP（可达性优先）。模块 docstring 补充 IPv6/AAAA 防护说明。
  - 本机配套：avahi `publish-aaaa-on-ipv6=no`（需 sudo 改 /etc/avahi/avahi-daemon.conf 并重启 avahi-daemon），浏览器只拿到 A 记录，mDNS 入口彻底无 IPv6 黑洞。
  - 测试同步：`tests/test_launcher_kimi_web.py` 新增 `TestAvahiIpv6Entry` 7 项（配置解析 no/yes/缺省/注释/文件缺失 + 两条入口路径：发布 AAAA→局域网 IP、不发布→mDNS 名）+ TestLanUrl 2 项（发布 AAAA 时回环/局域网 host 均改写为 IP）；launcher 回归 `pytest -q -k launcher` 160 passed。
  - 注：仅 launcher（Python 后端）改动，Firmware 无改动、无需 OTA；已 ff 部署 worktree（dd-deploy）并重启 `donkeydrifter-launcher` 服务生效。
## 2026-08-21 (137)

- feat(launcher): 新增「C Code」入口——DD 标签栏与 DC 头部在 Kimi Code Web 与 DeepSeek Harness 之间加入 Claude Code 入口，点击在 launcher 网页终端新标签页里运行 `claude`
  - 背景：DD/DC 已有 Kimi Code Web、DeepSeek Harness 两个弱化入口按钮，用户要求在其间加入 C Code（Claude Code）。Claude Code 无官方 web UI，故复用 launcher 的 `/terminal?cmd=` 网页终端机制（菜单 8/9/10 同款：终端页面连上 WebSocket 后把 cmd 作为首行命令执行），入口即开即得、端点毫秒级返回。
  - `donkeycar/launcher/server.py`：新增 `POST /api/launch/claude-code` 端点（`_handle_launch_claude_code`），镜像 kimi/dsh 处理器的请求体校验（可选 JSON `{"cwd": ...}`，非法 JSON/非对象/cwd 非字符串 → 400，cwd 目录不存在 → 500 且不回退其它目录，缺省 `/home/dkc/projects`）；成功返回 `{"status":"ok","url": "http://<entry-host>:8090/terminal?cmd=<urlencoded 'cd <cwd> && claude'>"}`，entry-host 复用 `kimi_web._entry_host()`（mDNS 主机名优先、局域网 IP 兜底，origin 不随 DHCP 漂移）；所有响应带 `_KIMI_WEB_CORS_HEADERS`（DC 从 ESP32 origin 跨域调用），该常量注释由「仅该端点放行」更新为「仅 launch 类端点放行」。不启动任何子进程——claude 由浏览器终端会话执行。
  - `web_ui/backend/routers/launch.py`：新增 `@router.post("/claude-code")` 转发路由（镜像 dsh 路由），模块 docstring 更新为涵盖三个端点。
  - `web_ui/frontend/src/services/api.ts`：新增 `launchClaudeCode`（POST `/launch/claude-code`，`validateStatus: () => true`，返回复用 `LaunchKimiCodeWebResult`）。
  - `web_ui/frontend/src/components/EnterButtons.tsx`：`KimiCodeWebEntryLink` 与 `DshEntryLink` 之间新增 `CCodeEntryLink`——lucide-react `Terminal` 图标（`w-3.5 h-3.5`），复用 `useLauncherEntry` 与 `entryLinkCls` 弱化样式，timeoutMs 10000（端点即时返回）。
  - `web_ui/frontend/src/components/Layout.tsx`：桌面 nav 与移动端菜单两处均在 KCW 与 DSH 之间插入 `<CCodeEntryLink />`。
  - `web_ui/frontend/src/i18n/messages/common.ts`：zh/en 各新增 `common.enterButtons.cCode` 组 5 键（标签 "C Code"，title 说明在网页终端启动 Claude Code）。
  - 测试同步：新建 `tests/test_launcher_claude_code.py` 7 项（缺省/显式/含空格/不存在 cwd、非法 JSON、非对象体、CORS 头、URL 形态，`_entry_host` monkeypatch 钉住）；新建 `web_ui/backend/tests/test_launch.py` 6 项（三条 launch 路由注册、转发与 502 兜底）；`web_ui/frontend/src/components/EnterButtons.test.tsx` 新增 `describe('CCodeEntryLink')` 3 项（弱化样式/成功开窗/失败 alert，11 项全过），`tsc --noEmit` 通过。launcher 侧回归 `test_launcher_dsh_web.py`/`test_launcher_kimi_web.py` 84 项全过。
  - 注：Firmware 侧配套改动在同日条目 v1.8.30（DC 头部按钮 + openCCode() + i18n）；收尾后部署 8000（重建 dist）并 OTA 刷车。
## 2026-08-21 (136)

- feat(evaluate): `donkey evaluate` 不传 `--model` 时新增转向数据健康度告警，把「angle corr≈0」的根因固化进诊断输出
  - 背景：用新录制的 12531 条数据验证根因——旧数据（中间幅度 mid_ratio 仅 3.2%、左转 7.9%/右转 91.5%、直行 85%）训练后 angle corr≈0；重新采集均衡数据（mid_ratio 16.4%、左 37.3%/右 61.8%、直行 30.4%）后，纯 linear 基线 angle corr 即达 **0.9895**、throttle corr 0.8779。证明 angle corr≈0 不是训练不足，而是转向标签分布病态。
  - `donkeycar/management/base.py`：新增 `Evaluate._angle_health_warnings()`，对 `mid_ratio<5%`、`left_ratio<10%` 或 `right_ratio<10%`、`abs_lt_0.05_ratio>70%` 三类病态输出中文告警并给「重新采集平滑连续转向数据」建议；`run()` 不传 `--model` 分支打印告警，并在 `--out` JSON 里写 `warnings` 字段（健康时无该字段）。
  - 测试同步：`donkeycar/tests/test_evaluate_command.py` 新增 `test_angle_health_warnings_healthy` / `test_angle_health_warnings_unhealthy`，并给无模型路径加「健康数据无 warnings」断言；`pytest -q` 6 passed。
  - 注：仅 donkeycar CLI 统计字段改动，不影响本机 Web UI，无需部署/OTA。

## 2026-08-21 (135)

- fix(console): DD 内嵌 Drifter Console 扫描期间不再误显示「未发现设备」，改为显示「正在扫描局域网…」
  - 背景：进入 DD 的 Drifter Console 页后局域网扫描约需 2.5–3s，期间设备下拉与主区域一直显示「未发现设备」，扫描结束后才纠正——用户观感为「显示未发现设备、扫描很久、还是未发现设备」。另实测本轮用户侧扫不到设备的根因是 Clash VPN（系统代理/TUN）拦截了到本机后端与车端的局域网请求，关闭 VPN 后 `POST /api/connector/discover_console` 实测 ~2.5s 正常返回 `found:[192.168.3.46]`。
  - `web_ui/frontend/src/pages/DrifterConsolePage.tsx`：设备下拉的空占位 option 与主区域占位文案均由固定 `console.noDevice` 改为 `scanning ? console.scanning : console.noDevice`（扫描中与扫描结束无设备两种状态正确区分）。
  - 测试同步：新增 `web_ui/frontend/src/pages/DrifterConsolePage.test.tsx` 两项回归——① 扫描进行中显示 `console.scanning` 且不出现 `console.noDevice`、扫描结束无设备才显示 `console.noDevice`；② 扫描发现设备后自动选中第一台并加载内嵌 DC iframe（src 指向该车 IP）。`npx vitest run` → 22 文件 122 项全绿（App.test.tsx 的 TubManager keep-alive 用例在全量并发下偶发超时，单跑与全量复跑均通过，与本改动无关）；`npm run check`（tsc）、`npm run build` 通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (134)

- fix(layout): DD 左上角 logo 圆角对齐 Drifter Console headerLogo（8px，修正 12px）
  - 背景：logo 此前用 Tailwind `rounded-lg`，但主题 CSS（`theme-mus4.css` / `theme-light.css`）把 `.rounded-lg` 全局改写为 12px，导致 logo 实际圆角 12px；而 Drifter Console 的 headerLogo 是 `border-radius:8px`。用户反馈两者圆角不一样。
  - `web_ui/frontend/src/components/Layout.tsx`：logo `<img>` className 由 `w-8 h-8 rounded-lg border header-logo` 改为 `w-8 h-8 border header-logo`（去掉被主题改写的 rounded-lg）。
  - `web_ui/frontend/src/themes/theme-mus4.css` / `theme-light.css`：`.header-logo` 规则内新增 `border-radius: 8px;`（显式锁定，对齐 DC），边框色随主题（深色 #2b3441 / 浅色 #d5dce4）不变。
  - 测试同步：`cd web_ui/frontend && npm run build`（tsc + vite）通过、`npx vitest run` → 21 文件 118 项全绿。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (133)

- fix(drive): 视频画面恢复圆角、遥测曲线去掉横向网格线与左侧刻度数字、面板标题移到曲线下方
  - 背景：Drive 页用户反馈三处——① 摄像头画面四个角变成直角（之前是圆弧）；② 遥测曲线之间的横向网格线（1.0/0.5/-0.5/-1.0）与左侧刻度数字遮挡画面；③ 「转向 / 姿态」「油门 / 加速度」两个面板标题应移到各自曲线下方（左右位置不变、高度贴近原 -1.0 刻度下方）。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：视频容器（`videoContainerRef`）在非全屏时加 `rounded-lg overflow-hidden`，四角恢复圆角并把 object-cover 视频与底部遥测浮层裁进圆角；全屏时不加圆角（铺满屏幕）。
  - `web_ui/frontend/src/components/drive/TelemetryChart.tsx`：
    - `chartOptions.scales.y` 改为 `display: false`（删掉原 grid/ticks 配色），整体隐藏 y 轴——横向网格线与左侧刻度数字全去掉；`min: -1, max: 1` 保留仍决定量程，曲线铺满全宽（不再给左侧刻度留 gutter）。
    - 面板标题行从画布上方移到画布下方（`mb-2` 改 `mt-2`），overlay 与分栏两种模式都生效；左右对齐不变。
  - 测试同步：`web_ui/frontend/src/components/drive/TelemetryChart.test.tsx` 新增两项回归——「y 轴整体隐藏（display:false 且 min/max 仍为 -1/1）」「面板标题渲染在曲线画布下方（DOM 顺序 canvas 先于 title）」；`npx vitest run src/components/drive/TelemetryChart.test.tsx` 10 项通过、`npx vitest run` 21 文件 120 项通过、`npx tsc -b --noEmit`、`npm run build` 全部通过。
  - 验证：临时预览端口实测截图——视频四角恢复圆角（computed border-radius 12px）、两张遥测 canvas 非背景像素为 0（无横线无数字）、标题位于曲线下方。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (132)

- fix(tub-library): Safari 点击下载后始终不触发下载——blob URL 过早回收
  - 背景：`downloadTubSession` 在 `link.click()` 后立刻 `revokeObjectURL(url)`，Chrome 同步触发下载不受影响，但 Safari 下载是异步的——等 Safari 真正去取 blob 时 URL 已被回收，导致下载永远不开始（图标弹跳但无下载）。
  - `web_ui/frontend/src/services/api.ts`：`createObjectURL` 改为显式构造 `new Blob([...], { type: 'application/gzip' })` 确保 MIME 类型正确；`removeChild` + `revokeObjectURL` 延迟到 `setTimeout(..., 150)` 执行，给 Safari 足够时间启动异步下载。
  - 测试同步：`npx vitest run --root . src/components/TubLibrary.test.tsx` 6 项通过，`npx tsc -b --noEmit`、`npm run build` 通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署到 8000。

## 2026-08-21 (131)

- fix(launcher): DD 内嵌 Donkey 去掉「当前工作目录」上方的多余间距（隐藏空 headerRow + 去 body 上边距）
  - 背景：删掉「Donkey」标题并移走版本号后，内嵌视图里 `.headerRow` 变为空容器但仍保留 `margin:0 0 10px` 的下边距，叠加 `body` 的 `margin:12px` 上边距，导致「当前工作目录」行离 DD 标题栏间隔过大（约 22px）。
  - `donkeycar/launcher/server.py`：`isEmbedded` 清理逻辑中，隐藏选择器由 `.logoLink, .ghLink, .headerRow h1, .sectionTitle` 扩展为 `.logoLink, .ghLink, .headerRow, .sectionTitle`（隐藏整个 headerRow，连带去掉其 10px 下边距）；新增 `document.body.style.marginTop = '0'` 去掉 body 上边距，让「当前工作目录」贴近 DD 标题栏；单独打开 Donkey（:8090）时 headerRow 与 body 边距均保持不变。
  - 测试同步：`tests/test_launcher_menu_actions.py` 的 `test_embedded_hides_topbar_chrome` 断言同步更新（隐藏选择器含 `.headerRow`、新增 `document.body.style.marginTop = '0'` 断言）；`python -m pytest tests/test_launcher*.py -q` → 143 passed。
  - 注：仅 launcher 改动，Firmware 无改动、无需 OTA；前端无改动、无需重建 dist；收尾后需重启 8090 launcher 部署验证。

## 2026-08-21 (130)

- fix(connector): Car Connector「车辆设置」把连接与配网融合成一个板块——顶部设备发现/选择 + STA/AP 配网按钮合并，iframe 只保留车端 DC 的「调校」视图
  - 背景：上一版「车辆设置」顶部是设备发现/选择（连接），下方 iframe 里车端 DC 的 `?settings=1` 视图还带有「系统（OTA/开发模式）」与「Wi-Fi 配网」两行；用户反馈「系统」行太突兀应整行删除，「配网」与顶部「连接」功能重复，应融合成一个板块。
  - `web_ui/frontend/src/components/CarSettingsPanel.tsx`：
    - 顶部连接行新增「STA Wi-Fi 配置」「AP 名称配置」两个按钮（与设备选择、重新扫描并列，中间用竖线分隔），点按经 `iframeRef.contentWindow.postMessage({type:'dd-open-wifi-sta'|'dd-open-wifi-ap'})` 打开车端 DC 的配网弹窗；未选中设备时禁用配网按钮。
    - iframe 增加 `ref={iframeRef}`；组件头注释同步更新为「连接 + 配网融合、下方只呈现调校」。
  - `web_ui/frontend/src/i18n/messages/connector.ts`：新增 `connector.wifiStaButton` / `connector.wifiApButton`（zh/en），`connector.carSettingsSubtitle` 由「配网 / OTA / 开发模式 / 漂移设置等」改为「连接 / 配网 / 漂移设置 / Judge / 手柄校准」。
  - 测试同步：`cd web_ui/frontend && npm run build`（tsc + vite）通过，入口 `index-DYVHxIKZ.js`、CarConnectorPage chunk `CarConnectorPage-BegwM-jT.js`。
  - 注：本改动依赖 Firmware v1.8.30（车端 DC `?settings=1` 删掉系统/配网行并新增 `dd-open-wifi-*` postMessage 处理），Firmware 已同步 OTA。

## 2026-08-21 (137)

- refactor(tub-library): 下载按钮移入会话行 pin/trash 区域，与 Pin/Delete 并列
  - 背景：下载按钮此前在底部播放控制工具栏（Refresh 与 Delete 之间），与会话行内 Pin/Delete 按钮分离，操作入口不统一。
  - `web_ui/frontend/src/components/TubLibrary.tsx`：
    - `isDownloading` state 改为 `downloadingId: string | null`，按会话跟踪下载状态。
    - `handleDownload` 从使用 `selected` 改为接受 `session: TubSession` 参数，每行独立下载。
    - 会话行按钮组（`gap-1`）在 Pin 与 Trash2 之间插入 Download 按钮（span role="button"），逻辑顺序 Pin → Download → Delete（组织 → 导出 → 销毁），下载中图标弹跳动画。
    - 底部工具栏移除原 Download Button。
  - 测试同步：`TubLibrary.test.tsx` 下载测试改用 `findAllByRole` 断言每行一个下载按钮（2 个会话 = 2 个按钮）、点击首行按钮调用 `downloadTubSession` 传入正确参数；`npx vitest run --root . src/components/TubLibrary.test.tsx` 6 项通过，`npx tsc -b --noEmit`、`npm run build` 通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署到 8000。

## 2026-08-21 (128)

- fix(launcher): KCW 入口 origin 改用 mDNS 主机名优先，置顶/收藏/自主模式不再随 DHCP 换 IP 丢失
  - 背景：本机在家庭 Wi-Fi 走 DHCP，实测一天内 IP 连续变化（192.168.3.57 → .103 → .62）。KCW 前端的置顶 `kimi-web.pinned-sessions`、权限模式 `kimi-web.permission`、收藏模型 `kimi-web.starred-models` 等偏好都存浏览器 localStorage、按 origin（含 host）隔离。launcher 此前用局域网 IP 做入口 host，IP 每变一次 origin 就变、偏好被"清空"，用户反复表现为「置顶全没了、自主模式变逐条确认、收藏被取消」。
  - `donkeycar/launcher/kimi_web.py`：`_entry_host()` 由 `_lan_ip() or _mdns_hostname()` 改为 `_mdns_hostname() or _lan_ip()`（mDNS 主机名优先，IP 仅作兜底）；同步更新模块 docstring 与 `_mdns_hostname`/`_entry_host`/`_lan_url` 的 docstring。mDNS 名与局域网 IP 都已写进 `--allowed-host`，两种入口都能过 kimi 的 DNS-rebinding 栅栏（40301）。
  - 测试同步：`tests/test_launcher_kimi_web.py` 4 处断言从「IP 优先」改为「mDNS 优先」（`test_lan_ip_preferred_over_mdns_for_loopback`→`test_mdns_preferred_over_lan_ip_for_loopback`、`test_lan_ip_preferred_over_mdns_for_lan_host`→`test_mdns_preferred_over_lan_ip_for_lan_host`、`test_mdns_fallback_when_no_lan_ip`→`test_mdns_used_even_without_lan_ip`、`test_lan_ip_preferred_for_local_instance`→`test_mdns_preferred_for_local_instance`），并更新 fixture 注释；`tests/test_launcher_dsh_web.py` 的 `_fake_lan_ip` fixture 补 patch `kimi_web._mdns_hostname`（`_entry_host` 现 mDNS 优先，需同时钉住 kimi_web 命名空间的 mDNS 探测，避免 `_lan_url` 真去解析 mDNS 导致断言随网络漂移）。两文件 84 项单测全部通过。
  - 注：仅 launcher 改动，Firmware 无改动、无需 OTA；收尾后重启 launcher 服务部署并实测入口 URL 为 `tony007.local`。

## 2026-08-21 (127)

- fix(drive): 遥测曲线勾选框默认全部勾选
  - 背景：用户此前要求「默认每个选项都勾选上」，但 Drive 页遥测曲线图例仍有部分参数默认未勾选（只有 5 条 `defaultOn: true`、其余 7 条 `defaultOn: false`），打开页面时这些曲线不显示。
  - `web_ui/frontend/src/components/drive/TelemetryChart.tsx`：`CURVES` 数组里 7 条 `defaultOn: false` 全部改为 `defaultOn: true`，现在 12 条曲线全部默认勾选。`DrivePage.tsx` 与 `TelemetryChart.tsx` 的初始 `visibleKeys` 均用 `filter((c) => c.defaultOn)` 派生，无需改动初始化逻辑，全勾选即自动生效。
  - 测试同步：`web_ui/frontend/src/components/drive/TelemetryChart.test.tsx` 4 处更新——①「收到遥测后显示默认 5 条曲线」改为「收到遥测后默认显示全部曲线」，断言改为 `arrayContaining` 含全部 12 条 + `toHaveLength(12)`；② gyro/accel 缩放用例删除「勾选默认隐藏的 AccX 复选框」段，AccX 现在默认已显示，直接断言 `ax scale=1/9.8` 已写入；③「勾选隐藏的曲线后显示」改为「取消勾选默认显示的曲线后隐藏」，GyroX 默认已显示，点 checkbox 取消后应消失；④ 注释「三条默认曲线」改「全部默认曲线」。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (126)

- feat(tub-library): 录制视频库新增下载视频到浏览器功能，打包为 tar.gz
  - 背景：用户在 TubLibrary 浏览录制会话时，需要把整条录制的图片帧下载到本地浏览器，此前没有对应入口。
  - `web_ui/backend/routers/tub.py`：新增 `GET /tub/download_session` 端点——以 read_only 打开 tub，按 `sessionId` 过滤 records，从 `tub_path/images/` 读取每条 record 的 JPEG，用 `tarfile.open(fileobj=buf, mode='w:gz')` 内存打包，`StreamingResponse` 返回；文件名用 session 的 `start_time_ms` 格式化为 `recording_YYYY-MM-DD_HH_MM_SS.tar.gz`。
  - `web_ui/frontend/src/i18n/messages/tublibrary.ts`：zh/en 各新增 `download`/`downloadAria`/`downloading`/`downloadFailed` 四个键。
  - `web_ui/frontend/src/services/api.ts`：新增 `downloadTubSession` 函数——axios `responseType:'blob'` 请求端点，`createObjectURL` + `<a>` 标签触发浏览器下载，文件名在前端用 `start_time_ms` 格式化。
  - `web_ui/frontend/src/components/TubLibrary.tsx`：import `downloadTubSession` + `Download`（lucide-react）；新增 `isDownloading` state 与 `handleDownload` callback；在 Refresh 与 Delete 按钮之间加 Download 按钮（variant=secondary, size=sm, disabled=`!hasRecords || isDownloading`）。
  - 测试同步：`TubLibrary.test.tsx` mock 加 `downloadTubSession: vi.fn()`，新增 `describe('TubLibrary download button')` 两个测试（按钮存在且 enabled、点击调用 `downloadTubSession`）；`npx vitest run --root . src/components/TubLibrary.test.tsx` 6 项通过。
  - 注：仅 DD 改动（后端 + 前端），Firmware 无改动、无需 OTA；收尾后重建 dist 并部署到 8000。

## 2026-08-21 (125)

- fix(tub-library): 二轮帧率优化——移除播放热路径多余状态调用、节流预取、去掉 FPS 徽章 backdrop-blur
  - 背景：第一轮 (121) 做了直接 canvas 绘制 + 节流 `setFrame` 每 6 帧，但播放循环仍有三个性能瓶颈：① 每帧调 `setImageError(false)` / `setFrameAspect()` 产生无谓的 React 状态入队开销（即使值不变也会创建 update 对象、入队、处理队列）；② `prefetchFromIndex(next)` 每帧调用，遍历 60 个 URL + 对每个 cached entry 做 LRU touch（Map.delete + Map.set）；③ FPS 徽章 `backdrop-blur-md` 在 canvas 每帧更新时强制浏览器重新采样模糊背景，是 backdrop-filter 配合频繁变化背景的已知性能陷阱。
  - `web_ui/frontend/src/components/TubLibrary.tsx`：
    - 播放循环每帧不再调 `setImageError(false)` / `setFrameAspect()`——`setFrameAspect` 在 draw effect（非播放时）已处理，播放期间 aspect ratio 不变；`setImageError` 也无需每帧调，图片能画出说明没出错。
    - `prefetchFromIndex` 从每帧调用改为 `if (next % UI_UPDATE_EVERY_N_FRAMES === 0)` 每 6 帧一次，预取窗口 60 帧仍有 54 帧余量。
    - FPS 徽章去掉 `backdrop-blur-md`，改用不透明背景 `bg-zinc-900/80`，消除 backdrop-filter 每帧重采样开销。
  - 测试同步：`npx vitest run TubLibrary` 4 项通过；`npm run build`（tsc + vite）通过。
  - 注：仅 DD 前端改动，Firmware 无改动，无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (124)

- fix(tub): TM 报错 `len should return >= 0`——`Manifest.__len__()` 在删除全部记录后返回负数
  - 根因：`donkeycar/parts/datastore_v2.py:441` `Manifest.__len__()` 返回 `self.current_index - len(self.deleted_indexes)`，当 `deleted_indexes` 条目数超过 `current_index`（如 tub 中所有记录被删除）时返回负数，Python `len()` 内置函数抛出 `TypeError: 'len()' should return >= 0`。任何对 `Tub`、`Manifest`、`ManifestIterator` 调用 `len()` 的代码路径（makemovie、training pipeline、TM 等）均会触发。
  - 修复：`Manifest.__len__()` 改为 `return max(0, self.current_index - len(self.deleted_indexes))`，用 `max(0, ...)` 钳制为非负。不影响正常场景下的行为。
  - 测试同步：`donkeycar/tests/test_tub_v2.py` 新增 `test_delete_all_records_len`——删除全部记录后 `len(tub)` 应返回 0 而非抛出 `TypeError`；4 项测试全部通过。
  - 注：仅 donkeycar Python 库改动，DD 前端/Firmware 无改动、无需 OTA；无需本机部署。

## 2026-08-21 (123)

- fix(drive): Drive 遥测曲线不显示——移除数据集 `parsing:false` 导致的解析跳过（Issue #135 收尾回归）
  - 背景：上一轮 (118) 把遥测图改为原生 Chart.js 直改 dataset + `update('none')`，并在每个数据集里写了 `parsing:false`/`normalized:true`。Chart.js 的 `DatasetController.parse` 在 `parsing===false` 时把 `meta._parsed` 直接设为原始 number 数组、跳过 `number → {x,y}` 解析；而 `LineController.updateElements` 读 `parsed[vAxis]`（即 `number['y']`）得 `undefined`，于是每个点 `skip=true`，曲线完全不画。Playwright 实测运行实例两张遥测图 canvas `colored:0`（只有灰色网格、零彩色曲线像素），而数据已写入缓冲（`waitingData=false`）——正好吻合。
  - `web_ui/frontend/src/components/drive/TelemetryChart.tsx`：数据集配置删除 `parsing:false` 与 `normalized:true`（第 207 行 chartOptions 顶层的 `normalized:true` 属无效配置、无害，保留不动）。默认解析下 in-place 改数组 + `chart.update('none')` 会走 `_resyncElements → parse()` 重新解析，曲线正常重绘。
  - 测试同步：`web_ui/frontend/src/components/drive/TelemetryChart.test.tsx` 新增回归断言「数据集未禁用 parsing」，防止再引入 `parsing:false`；`npx vitest run src/components/drive/TelemetryChart.test.tsx` 8 项通过、`npm run build`（tsc + vite）通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (122)

- feat(tub-editor): Tub 编辑器只显示录制视频库当前浏览视频的遥测曲线
  - 背景：Tub Editor 的 Data Graph 此前始终绘制整个 tub 全部记录的 steering/throttle 曲线；用户在录制视频库（TubLibrary）浏览某条录制时，下方编辑器仍把所有录制混在一起，无法专注查看当前视频的遥测。
  - `web_ui/frontend/src/store/useStore.ts`：新增 `activeSessionId` / `activeSessionRecords` 状态与 `setActiveSession` action；`setTub` 时清空会话态；导出 `TubRecord` 类型供跨模块类型断言。
  - `web_ui/frontend/src/components/TubLibrary.tsx`：选中会话后把该会话 records 写入 store；`currentIndex` 联动语义从「物理 `_index`」统一为「当前会话帧下标」（正向写 `frame`、反向按帧下标跳帧），与编辑器自洽。
  - `web_ui/frontend/src/components/TubEditor.tsx`：派生 `records = activeSessionId != null ? activeSessionRecords : 全局 records`，图表/缩放/选区/删除恢复随当前会话切换；删除/恢复后刷新会话 records；底部滑块已删除红条与选区绿条在会话作用域下按会话物理 `_index` 跨度定位。
  - 测试同步：`TubLibrary.test.tsx` 新增「选中会话 records 写入 store」断言；`npx vitest run` 21 文件 115 项、`npx tsc -b --noEmit`、`npm run build` 全部通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (121)

- fix(tub-library): 录制视频库播放帧率过低——播放循环绕过 React 状态直接画 canvas，节流 UI 更新
  - 背景：TubLibrary 播放循环每帧调 `setFrame(next)`（60 次/秒），每次触发整个组件树 re-render + 3 个 useEffect（draw/prefetch/index sync），主线程开销 5-10ms/帧吃掉 16.7ms 帧预算，导致 rAF 回调延迟、大量掉帧，实际播放帧率远低于 60fps 目标。
  - `web_ui/frontend/src/components/TubLibrary.tsx`：
    - 新增 `UI_UPDATE_EVERY_N_FRAMES=6` 常量，播放时每 6 帧才 `setFrame()` 更新 React 状态（~10fps），帧计数器/进度条/统计/全局 index 联动均降频。
    - 新增 `imageUrlsRef` + 预计算 effect：`records` 变化时一次性算好所有帧的图片 URL 存入 ref，播放循环每帧不再重复调 `findImagePath` + `getImageUrl`。
    - 新增 `prefetchFromIndex` useCallback：把预取逻辑从独立 effect 移入播放循环内调用，去掉每帧 effect 开销。
    - 播放循环重写：每帧从 `imageUrlsRef` 取 URL → 查 `imageCacheRef` → 直接 `ctx.drawImage()` 画到 canvas，不触发 React re-render；播放结束/暂停时才 `setFrame(frameRef.current)` 同步 React 状态到实际显示帧。
    - draw effect 加 `isPlayingRef.current` 守卫，播放期间跳过该 effect（由播放循环直接画 canvas）。
    - 删除独立 prefetch effect（已被 `prefetchFromIndex` 替代）。
    - `isPlaying` effect 在 `!isPlaying` 时补 `setFrame(frameRef.current)`，让暂停/播放结束时进度条/统计对齐。
  - 测试同步：`npx vitest run TubLibrary` 3 项通过；`npm run build`（tsc + vite）通过。
  - 注：仅 DD 前端改动，Firmware 无改动，无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (120)

- fix(drive): 全屏/叠加态去掉白色边框与灰色蒙版，遥测曲线只保留纯线条与标题
  - 背景：整屏放大后，摄像头画面四角取景框与遥测曲线的 `border-white/10` 白框、`bg-slate-950/50 backdrop-blur-sm` 灰色蒙版显得杂乱；用户要求去掉白框、删掉蒙版。
  - `web_ui/frontend/src/components/drive/VideoStream.tsx`：四角取景框改为仅在摄像头未连接（`!webRtcVisible && status !== 'connected'`）时显示，连上/全屏时不再出现。
  - `web_ui/frontend/src/components/drive/TelemetryChart.tsx`：overlay 模式容器 className 由 `rounded-lg border border-white/10 bg-slate-950/50 backdrop-blur-sm p-2` 改为 `p-2`，去掉白框与灰色蒙版，只保留标题与曲线线条。
  - 测试同步：`cd web_ui/frontend && npm run build`（tsc + vite）通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (119)

- fix(drive): 车端离线时也回占位帧，修复 Drive 页反复「正在连接摄像头 → 摄像头未连接」
  - 背景：上一轮占位帧修复只在「车端在线但无首帧」时回占位帧，「车端离线」时仍保持静默（`sleep(0.1)` 不发任何字节）；浏览器 `<img src="/drive/video">` 收不到首帧，既不 `onLoad` 也不 `onError`，前端 `VideoStream` 会一直卡「正在连接摄像头」，长时间无数据甚至被浏览器判为加载失败（`onError`）显示「摄像头未连接」。本机存在「车端 WebSocket 连 8001、默认入口 8000」的端口分裂时，8000 后端恒判车端离线，必现该循环。
  - `web_ui/backend/routers/drive.py`：`_frame_generator` 去掉「车端离线静默」分支——只要没有真实帧可推（车端离线，或在线但尚未推首帧），都按 2fps 推占位帧，让 `<img>` 立即 `onLoad`；仅在占位帧生成失败（Pillow 不可用）时才静默。
  - 测试同步：`web_ui/backend/tests/test_drive.py` 的 `test_video_stream_stays_silent_when_offline` 改为 `test_video_stream_emits_placeholder_when_offline`，断言离线也立即返回有效 JPEG 占位帧；backend `pytest -q` 100 passed。
  - 注：仅 DD 后端改动，Firmware 无改动、无需 OTA；前端无改动、无需重建 dist；收尾后需重启后端部署验证。

## 2026-08-21 (118)

- fix(drive): 遥测曲线改用原生 Chart.js 直改 dataset + `update('none')`，消除切换标签页卡顿与点击无响应（Issue #135）
  - 背景：Drive 页两张实时遥测曲线用 react-chartjs-2 的 `<Line>`，每次数据变化都会重设 `chart.options`，触发 chart.js 的 `_configure` + Proxy 全量重解析（CPU profile 里 `ownKeys`/`configure`/`qs` 等占满主线程，100Hz 遥测下主线程占用约 87%、longtask 约 3 次/秒每次约 300ms），导致点 Donkey / Drift Console 要等数分钟甚至无响应，只有开新窗口才有反应。
  - `web_ui/frontend/src/components/drive/TelemetryChart.tsx`：弃用 react-chartjs-2 `<Line>`，改为 `<canvas>` + 原生 `Chart` 实例；重绘时直接改写 dataset 数据数组（`parsing:false`/`normalized:true`）并调用 `chart.update('none')`，跳过动画/布局/配置解析，每次重绘降至亚毫秒级；环形缓冲 256→128，重绘节流 ~5fps 保持不变；新增 `syncDisplay` 让勾选隐藏曲线后立刻带上已有历史。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：遥测继续走旁路 feed（100Hz 不落 state）；overlay 曲线默认显隐由「全部分组曲线」改为「仅 `defaultOn` 曲线」，把默认绘制曲线从 12 条降到 5 条。
  - `web_ui/frontend/src/store/useTelemetryStore.ts`（新增）：zustand 旁路遥测 store（`latest`/`push`/`reset`），遥测帧不触发 React 重渲染。
  - `web_ui/frontend/src/hooks/useDriveWebsocket.ts`：`car_connection`/`car_state` 值不变时 `return prev`，避免控制循环 60Hz 回广播造成 60Hz 重渲染。
  - `web_ui/frontend/src/hooks/useDriveWebRtcVideo.ts`：`setMetrics` 逐帧改 500ms 节流。
  - 测试同步：`TelemetryChart.test.tsx` 改为断言原生 chart 实例的 dataset 数据（mock `Chart` 构造器 + `canvas.getContext`）；`npm run check`（tsc）通过；`npx vitest run` 21 文件 114 项通过；`npm run build` 通过，入口 `index-CExCDR9k.js`、DrivePage chunk `DrivePage-CCOrU13W.js`。
  - 验证：Playwright + CDP CPU 4x 节流 + 假车 100Hz 遥测实测——longtask 由 24~25 次 / 约 7000ms 降到 0~2 次 / 约 0~119ms；点 Donkey 到内嵌 iframe 出现由 >10s 超时降到约 0.4~0.9s。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后需重建 dist 并部署到本机 8000。

## 2026-08-21 (117)

- fix(layout): DD 左上角 logo 边框改为随主题，对齐 Drifter Console headerLogo（浅色灰边）
  - 背景：上一轮把 logo 边框硬编码为 `border-[#2b3441]`，在浅色主题下显得是「黑边」；而 Drifter Console 的 headerLogo 边框是随主题的——深色 `#2b3441`、浅色 `#d5dce4`（灰）。用户看到 DC 浅色下的灰边、DD 却是深灰黑边。
  - `web_ui/frontend/src/components/Layout.tsx`：logo `<img>` className 由 `w-8 h-8 rounded-lg border border-[#2b3441]` 改为 `w-8 h-8 rounded-lg border header-logo`，边框色交由主题 CSS 决定。
  - `web_ui/frontend/src/themes/theme-mus4.css` / `theme-light.css`：末尾各新增 `html.theme-mus4 .header-logo { border-color:#2b3441 }` 与 `html.theme-light .header-logo { border-color:#d5dce4 }`，完全对齐 DC headerLogo 的深/浅边框值。
  - 测试同步：`cd web_ui/frontend && npm run build`（tsc + vite）通过、`npx vitest run` → 21 文件 114 项全绿。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (116)

- fix(drive): 摄像头画面去掉整框（边框+圆角矩形），改为四角圆弧取景框，避免无画面时四角出现黑角
  - 背景：视频流容器此前是 `bg-zinc-950 border border-zinc-800 rounded-lg` 的整块圆角矩形；摄像头未连接时，圆角矩形边框与圆角裁切在四角留下黑角，观感突兀。用户要求只显示四角圆弧、不显示整框。
  - `web_ui/frontend/src/components/drive/VideoStream.tsx`：根容器 className 去掉 `border border-zinc-800 rounded-lg`（保留 `bg-zinc-950 overflow-hidden`）；新增 4 个 `absolute` 角标 `<span>`（`top/left`、`top/right`、`bottom/left`、`bottom/right`，`h-6 w-6`、`border-2 border-zinc-700`、`rounded-*-lg`、`z-40 pointer-events-none`），只画圆角弧线、不画整框。
  - 测试同步：`cd web_ui/frontend && npm run build`（tsc + vite）通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (115)

- fix(launcher): DD 内嵌 Donkey 删除「Donkey」标题，版本号移到「当前工作目录」右侧
  - 背景：内嵌视图精简到只剩菜单后，页头还残留「Donkey」标题与版本号；用户要求删掉标题、把版本号挪到当前工作目录那一行右侧。
  - `donkeycar/launcher/server.py`：`isEmbedded` 清理逻辑中，隐藏选择器由 `.logoLink, .ghLink, .sectionTitle` 扩展为 `.logoLink, .ghLink, .headerRow h1, .sectionTitle`（删掉「Donkey」标题）；新增 `var badge = document.querySelector('.versionBadge')` 并 `cwdBar.appendChild(badge)`，把版本号移到 `.cwdBar` 末尾（label/路径右侧）；单独打开 Donkey（:8090）时标题与版本号位置均保持不变。
  - 测试同步：`tests/test_launcher_menu_actions.py` 的 `test_embedded_hides_topbar_chrome` 断言同步更新（隐藏选择器含 `.headerRow h1`、版本号移动 `cwdBar.appendChild`、`titleLink`/`versionBadge` 仍在 HTML）；`python -m pytest tests/test_launcher*.py -q` → 143 passed。
  - 注：仅 launcher 改动，Firmware 无改动、无需 OTA；前端无改动、无需重建 dist。

## 2026-08-21 (114)

- fix(connector): Car Connector「车辆设置」改为只嵌车端 DC 的设置视图（`?embedded=1&settings=1`），不再把整个 DC 主页（Mode/Park/Drift/电池等显示卡）塞进来
  - 背景：Car Connector 之前的「车辆设置」iframe 直接加载车端根路径 `?embedded=1`，把 DC 主页的状态显示卡（Mode RC、Park、Logged、Drift Off、电池电量等）也一并带进来；用户指出这些是「显示」而非「设置」，正确需求是只放设置类板块（Wi-Fi 配网、OTA、开发模式、漂移设置、Judge、摇杆校准）。
  - `web_ui/frontend/src/components/CarSettingsPanel.tsx`：iframe `src` 由 `http://${selectedIp}/?embedded=1` 改为 `http://${selectedIp}/?embedded=1&settings=1`，并同步更新组件头注释。车端配合 Firmware 侧新增 `?settings=1` 仅设置视图（见 Firmware `WebConsoleAssets.h`）。
  - 测试同步：`cd web_ui/frontend && npm run build`（tsc + vite）通过。
  - 注：本改动依赖 Firmware v1.8.28 的 `?settings=1` 视图；Firmware 已同步 OTA 至车辆（192.168.3.46，版本 v1.8.28）。

## 2026-08-21 (113)

- fix(drive): 整屏放大键改为原生全屏（`requestFullscreen`），与 Drifter Console 遥测曲线全屏一致
  - 背景：上一轮「整屏放大」用的是 CSS `fixed inset-0` 假全屏覆盖层，未真正进入浏览器全屏（浏览器地址栏/页面其它元素仍在）；用户要求参考 Drifter Console 遥测曲线右下角全屏按钮，做到真正全屏。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：新增 `videoContainerRef` 指向摄像头容器；`toggleFullscreen` 改为 `document.fullscreenElement === el ? document.exitFullscreen() : el.requestFullscreen()`；新增 `fullscreenchange` 监听同步 `fullscreen` 状态（含 ESC 退出），继续驱动曲线高度与图标；容器 className 去掉 `fixed inset-0 z-50 bg-black` 假全屏分支，改为恒定的 `relative flex-1 min-h-0 aspect-video lg:aspect-auto bg-black`。
  - 测试同步：`cd web_ui/frontend && npm run build`（tsc + vite）通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (112)

- fix(console): DD 顶栏 OTA/DEV 开关边框厚度与深浅/中英文切换按钮对齐为双层边框
  - 背景：Drifter Console（DC）顶栏的 OTA 与 DEV 按钮此前只吃到 `html.theme-* .bg-zinc-800` 的 `outline:1px` 描边（`outline-offset:-1px`），观感是单层 1px 边框；而旁边的深浅切换、中英文切换、静音按钮走 `border-color + box-shadow:inset 0 0 0 1px` 的双层边框，两者边框厚度/颜色明显不一致。
  - `web_ui/frontend/src/themes/theme-mus4.css`：把 `.console-ota-btn`、`.console-dev-toggle` 纳入与 `.theme-switcher-btn`/`.language-switcher-btn`/`.console-mute-btn` 同款基础覆盖（`outline:none; background:#111820; border-color:#344154; box-shadow:inset 0 0 0 1px #2b3441; color:#b9c5d3`），并新增 OTA/DEV hover（`#5cc8ff` 双层）、DEV `[aria-checked="true"]` 开启态（`rgba(92,200,255,.25)` 底 + `#5cc8ff` 双层）、OTA `:disabled` 置灰（`#8fa1b5`）。
  - `web_ui/frontend/src/themes/theme-light.css`：同步浅色皮肤（基础 `#f4f6f9/#ccd5df/#d5dce4/#3f4f63`、hover `#0c9bd6` 双层、DEV 开启 `#5cc8ff` 双层、OTA 禁用 `#5b6b7d`）。
  - 测试同步：`cd web_ui/frontend && npm run build`（tsc + vite）通过；`npx vitest run src/components/ConsoleControls.test.tsx` 12 passed。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (111)

- fix(launcher): DD 内嵌 Donkey 的「当前工作目录」只去框、保留文字（上一轮误删整块）
  - 背景：上一轮把 `.cwdBar` 与 `.panel` 一起去框时，误将 `.cwdBar` 放进 `display:none` 隐藏列表，导致「当前工作目录」文字与路径在内嵌视图里整块消失；用户要求只删框、不删文字。
  - `donkeycar/launcher/server.py`：`isEmbedded` 清理逻辑中，隐藏选择器由 `.logoLink, .ghLink, .cwdBar, .sectionTitle` 改为 `.logoLink, .ghLink, .sectionTitle`（`.cwdBar` 不再隐藏）；去框循环由单个 `.panel` 改为 `['panel', 'cwdBar']`，对两者只做 `background/border/padding` 清零，保留 `display:flex` 与文字内容（label「当前工作目录」+ 路径）。
  - 测试同步：`tests/test_launcher_menu_actions.py` 的 `test_embedded_hides_topbar_chrome` 断言同步更新——隐藏选择器不含 `.cwdBar`、去框选择器为 `['panel', 'cwdBar']`，并新增 `cwd-path` / `cwd.label` 仍在的断言；`python -m pytest tests/test_launcher*.py -q` → 143 passed。
  - 注：仅 launcher 改动，Firmware 无改动、无需 OTA；前端无改动、无需重建 dist。

## 2026-08-21 (110)

- fix(drive): 整屏放大键间距对齐——下边距与右边距一致（均 12px）
  - 背景：上一轮把放大键上移到 `bottom-48`/`bottom-64`，离油门/加速度曲线框太远显空；要求放大键右边到视频右边框、下边到曲线框上边框的距离一致。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：非全屏 `bottom-48` → `bottom-44`、全屏 `bottom-64` → `bottom-60`，使下边距与 `right-3`（12px）对齐。
  - 测试同步：`cd web_ui/frontend && npm run build`（tsc + vite）通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (109)

- fix(layout): DD 左上角 logo 对齐 Drifter Console 独立页图标（恢复 1px #2b3441 边框）
  - 背景：DC 独立页头图标为 32×32、`border-radius:8px`、`border:1px solid #2b3441` + `/favicon.png` 头盔图（与 DD `/logo.png` 为同一张图）；上一轮按「去掉黑边」去掉了边框，现按用户要求直接照搬 DC 图标，因此恢复该边框。
  - `web_ui/frontend/src/components/Layout.tsx`：标题左侧 logo 的 `img` className 由 `w-8 h-8 rounded-lg` 改为 `w-8 h-8 rounded-lg border border-[#2b3441]`，并同步注释为「与 Drifter Console headerLogo 完全一致」。
  - 测试同步：`cd web_ui/frontend && npm run build`（tsc + vite）通过、`npx vitest run` → 21 文件 114 项全绿。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (108)

- fix(drive): 整屏放大键再上移，避开下方油门/加速度曲线框
  - 背景：上一轮把放大键移到视频右下角 `bottom-36`/`bottom-[13rem]`，仍叠在油门/加速度曲线框顶部——overlay 曲线块除 h-28/h-44 曲线区外还含标题行与 p-2 内边距，实际整体更高。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：非全屏由 `bottom-36` 改为 `bottom-48`、全屏由 `bottom-[13rem]` 改为 `bottom-64`，使按钮底部落在曲线框顶部之上约 28px，不再遮挡。
  - 测试同步：`cd web_ui/frontend && npm run build`（tsc + vite）通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后重建 dist 并部署 8000。

## 2026-08-21 (107)

- fix(launcher): DD 内嵌 Donkey 隐藏与顶栏/标题重复的 chrome，单独 :8090 不受影响
  - 背景：DD 内嵌 Donkey（`?embedded=1`）时，页头仍显示 Donkey 图标、GitHub 图标、深浅色切换、中英文切换、当前工作目录框与「菜单」标题，且菜单外层有一圈 panel 框——这些与 DD 顶栏/标题重复，用户要求在内嵌视图中删掉、只留菜单内容。
  - `donkeycar/launcher/server.py`：`const isEmbedded = readEmbedded()` 后新增内嵌态 chrome 清理——`isEmbedded` 时对 `.logoLink`、`.ghLink`、`.cwdBar`、`.sectionTitle` 隐藏（`display:none`），对 `#themeBtn`、`#langBtn` 隐藏，并对 `.panel` 去框（`background/border/padding` 清零）以保留 `menu-grid` 菜单内容；单独打开 Donkey（:8090）时上述元素全部保留。
  - 测试同步：`tests/test_launcher_menu_actions.py` 新增 `test_embedded_hides_topbar_chrome`，断言内嵌隐藏逻辑（`if (isEmbedded)` / 选择器 / 去框样式）与单独打开时各元素仍在 HTML；`python -m pytest tests/test_launcher*.py -q` → 143 passed。
  - 注：仅 launcher 改动，Firmware 无改动、无需 OTA；前端无改动、无需重建 dist。

## 2026-08-21 (106)

- feat(donkeycar): `evaluate` 数据统计模式新增转向幅度三档占比 + 左右对称性指标
  - 背景：目标 4 定位到 angle corr≈0 的根因是转向数据本身——85% 直行、中间幅度（0.05<|angle|≤0.5）仅约 3.3%、且右转 91.5% vs 左转 7.9% 极度不对称；原 `evaluate` 只有 `abs_lt_0.05_ratio`，无法一眼看出「中间幅度缺失」与「左右不对称」这两个数据质量缺口。
  - `donkeycar/management/base.py`：`Evaluate.run()` 无 `--model` 分支的 `angle_stats` 新增 `mid_ratio`（0.05≤|angle|≤0.5）、`hard_ratio`（|angle|>0.5）、`left_ratio`（angle<0）、`right_ratio`（angle>0），保留 `abs_lt_0.05_ratio`（=直行占比）。三档占比相加为 1，左右占比 left+right+zero 相加为 1。
  - 测试同步：`donkeycar/tests/test_evaluate_command.py` 新增对 `mid_ratio`/`hard_ratio`/`left_ratio`/`right_ratio` 的断言，`pytest -q` 4 passed。
  - 注：仅新增 CLI 统计字段，不影响本机 Web UI，无需部署/OTA。

## 2026-08-21 (105)

- fix(layout): DonkeyDrifter 左上角 logo 去掉外边框（#2b3441），与 Donkey 图标视觉一致
  - `web_ui/frontend/src/components/Layout.tsx`：标题左侧 `<img>` 的 className 由 `w-8 h-8 rounded-lg border border-[#2b3441]` 改为 `w-8 h-8 rounded-lg`，去掉 1px 深色外边框；同步更新注释（「1px #2b3441 边框」→「无外边框」）。
  - 测试同步：`npm run build`（tsc + vite）通过；前端 vitest 21 文件 114 项全部通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-21 (104)

- fix(drive): 整屏放大键由视频右上角移到右下角（油门/加速度曲线框上方），避免与右上角帧率显示干涉
  - 背景：上一轮「整屏放大」功能把放大键放在了视频画面右上角，与同区域右上角的帧率（FPS）文字重叠干涉；用户要求挪到不干涉的位置——视频画面右下角、再往上一点，即油门/加速度曲线框的上方。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：放大按钮定位由右上角改为 `absolute right-3`，垂直位置非全屏 `bottom-36`（浮在右板块曲线 h-28 上方）、全屏 `bottom-[13rem]`（浮在 h-44 曲线上方）；其余整屏放大逻辑不变。
  - 测试同步：`cd web_ui/frontend && npm run build`（tsc + vite）通过，入口 `index-DSgVDX7x.js`、DrivePage chunk `DrivePage-CY-vFxm4.js`。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA；收尾后需重建 dist 并部署到本机 8000。

## 2026-08-21 (103)

- fix(drive): 车端在线但未推首帧时 MJPEG `/drive/video` 立即回占位帧，修复进入 Drive 页偶发一直卡「正在连接摄像头」、需很久才连上（Issue #221 补充修复）
  - 背景：后端 `_frame_generator` 在「无帧或车端离线」时只 `sleep(0.1)` 空转、不发送任何字节；浏览器 `<img src="/drive/video">` 收不到首帧，既不触发 `onLoad` 也不触发 `onError`，前端 `VideoStream` 的 `status` 永远停在 `loading`，于是「正在连接摄像头」长时间挂着；上一轮 5s 超时只能让它在「正在连接 / 未连接」之间空转，无法真正结束等待。
  - `web_ui/backend/routers/drive.py`：新增 `_make_placeholder_frame()`（Pillow 生成 640×360 深色「等待画面」占位 JPEG）+ 模块级 `_PLACEHOLDER_FRAME` 缓存 + `_multipart_part()` 分片构造辅助 + `PLACEHOLDER_FRAME_INTERVAL=0.5`；`_frame_generator` 改为「有真实帧且在线 → 推真实帧；离线 → 保持静默（前端走 /drive/stats 显示车端离线）；在线但无首帧 → 按 2fps 推占位帧让 `<img>` 立即 `onLoad`」。
  - 测试同步：`web_ui/backend/tests/test_drive.py` 新增 3 项（在线无帧推占位帧 / 在线有帧推真实帧 / 离线静默不推流），backend `pytest -q` 100 passed。
  - 注：仅 DD 后端改动，Firmware 无改动、无需 OTA；前端无改动、无需重建 dist。

## 2026-08-21 (102)

- fix(trainer): 训练收尾保存 loss 元数据报 `'dict' object has no attribute 'history'`，改为按 dict 直接取值
  - 根因：`donkeycar/parts/keras.py` 的 `train()` 返回 `history.history`（普通 dict），但 `pipeline/training.py` 保存 loss 元数据时仍按 `tf.keras.callbacks.History` 对象取 `history.history.get(...)`，触发 `AttributeError`；该段在 `try/except` 内仅打 error，模型训练本身与 `database.json`（直接存 dict）不受影响，只缺 `*_meta.json` 侧车文件。
  - `donkeycar/pipeline/training.py`：`history.history.get('loss'/'val_loss', [])` 改为 `history.get('loss'/'val_loss', [])`。
  - 验证：模块可正常导入，`dict.get` 逻辑输出正确（本机无 GPU，走 float32）。目标 2 的 41 轮训练已产出 `pilot_2`（best val_loss 0.1595）。
  - 注：仅 donkeycar 库训练路径改动，不影响本机 Web UI，无需部署/OTA；Firmware 无改动。

## 2026-08-20 (101)

- fix(donkeycar): KerasCategorical 运行时解码由 argmax 改为 softmax 期望值，避免恒输出直行/停车
  - 背景：categorical 模型输出 15（angle）/20（throttle）类 softmax 分布，但 `KerasCategorical.interpreter_to_output` 之前用 `linear_unbin`（内部 `np.argmax`）解码，把概率分布坍缩成单一分箱、输出跳变；在本机模拟器数据（85% 直行）下 angle 恒预测直行、throttle 恒预测多数类，corr≈0。
  - `donkeycar/utils.py`：新增 `linear_unbin_softmax(arr, N, offset, R)`——用概率加权平均求期望分箱索引再反缩放回连续值（one-hot 输入下与 `linear_unbin` 结果一致，向后兼容）。
  - `donkeycar/parts/keras.py`：`KerasCategorical.interpreter_to_output` 的 angle/throttle 解码改调 `linear_unbin_softmax`；类 docstring 同步更新。`KerasBehavioral` 继承同一 `interpreter_to_output`，一并受益。
  - 测试同步：`donkeycar/tests/test_util_data.py` 新增 `TestLinearUnbinSoftmax` 4 项（one-hot 等价 / 均匀分布取中心 / 偏斜分布加权平均 / throttle 期望值），`test_util_data.py` 23 passed；另以 `object.__new__` 轻量验证 `interpreter_to_output` 对 0.5/0.5 两分箱输出 0.0、均匀 throttle 输出 0.2375。
  - 注：仅 donkeycar 库改动，不影响本机 Web UI，无需部署/OTA。

## 2026-08-20 (100)

- fix(launcher): KCW 入口注入 `?kimi_origin=<origin>`，钉住前端 API 基地址，修复任务执行时 getSessionSnapshot 报 "TypeError: Load failed"
  - 背景：上一轮把入口 origin 回退为局域网 IP 优先（PR #266），但用户点 Kimi 后执行任务仍报「无法加载当前会话内容 / TypeError: Load failed」，请求打到 `http://tony007.local:58640`（mDNS 旧 origin）。根因：KCW 0.36.1 前端 API 基地址判定为 URL `?kimi_origin` → `sessionStorage["kimi-desktop-server-origin"]` → `window.location.origin`；launcher 未注入 `kimi_origin`，浏览器残留早期 mDNS 阶段写进 sessionStorage 的 `tony007.local` 仍把 API 指到连不上的 mDNS host。
  - `donkeycar/launcher/kimi_web.py`：新增 `_mark_origin()`（追加 `?kimi_origin=http://<entry_host>:<port>/`，同名参数先去重再追加），三处返回点由 `_mark_onboarded(_lan_url(url))` 改为 `_mark_origin(_mark_onboarded(_lan_url(url)))`；模块 docstring 增加第 4 条 issue #168 约束说明。
  - 测试同步：`tests/test_launcher_kimi_web.py` 新增 `TestMarkOrigin`（追加 / 覆盖旧 origin / 保留路径与其它 query 三例），`test_reuses_live_instance_without_spawning` / `test_spawn_success_captures_url_and_keeps_proc` / `test_spawn_failure_falls_back_to_reuse` 三处返回 URL 断言补 `kimi_origin`；`test_launcher_kimi_web.py` + `test_launcher_dsh_web.py` 共 84 passed。
  - 注：仅 launcher 改动，Firmware 无改动、无需 OTA；前端无改动、无需重建 dist。

## 2026-08-20 (99)

- feat(donkeycar): 新增 `evaluate` 命令，量化评估模型 angle/throttle 预测质量并检查数据分布
  - `donkeycar/management/base.py`：新增 `Evaluate(BaseCommand)`（`parse_args` / `_metrics` / `run`）并在 `commands` 注册 `'evaluate': Evaluate`。两种模式：传 `--model` 时用 `TubDataset` 读记录、`model.run(img)` 推理，对 angle/throttle 输出 `corr / mae / rmse / mean_err / count`；不传 `--model` 时输出 `user/angle`、`user/throttle` 的分布统计（mean/std/min/max，另给 angle 的 `abs_lt_0.05_ratio`）；`--out` 写 JSON。用于客观判断模型是否真正学到转向/油门信号（corr≈0 即退化为预测均值/多数类），并判断训练数据是否均衡。
  - `donkeycar/tests/test_evaluate_command.py`：新增 4 项测试（`parse_args` 参数解析、`_metrics` 完美预测与常量标签无相关、无模型模式经 mock 跑数据统计并写 JSON），`pytest -q` 4 passed。
  - 注：仅新增 CLI 命令，不影响本机 Web UI，无需部署/OTA。

## 2026-08-20 (98)

- feat(drive): Drive 遥测曲线左右分栏（转向/姿态 vs 油门/加速度）+ 整屏放大，移除暂停/清空按钮
  - `web_ui/frontend/src/components/drive/TelemetryChart.tsx`：`CurveConfig` 新增 `group` 字段并导出 `CurveGroup` 类型与 `curvesByGroup` 辅助；`TelemetryChart` 新增 `title`/`group`/`chartHeightClassName` 可选参数，`TelemetryLegend` 新增 `group` 参数（按分组只渲染该组曲线与复选框）；删除暂停/清空/全屏按钮及其状态逻辑（`paused`/`handlePauseToggle`/`handleClear`/`fullscreen`/`toggleFullscreen`），全屏改为由父组件统一管理整块画面。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：曲线显隐改为左右两组独立状态（`steeringVisibleKeys`/`throttleVisibleKeys` + 各自 toggle）；视频容器内渲染两个 `TelemetryChart` overlay 浮层（左=转向/姿态、右=油门/加速度），图例分左右两组放视频容器下方；新增整屏放大按钮（右上角），全屏时视频容器 `fixed inset-0 z-50 bg-black` 放大摄像头 + 遥测曲线，曲线高度 `h-44`。
  - `web_ui/frontend/src/i18n/messages/driveviz.ts`：新增 `chartTitleSteering`（转向 / 姿态）与 `chartTitleThrottle`（油门 / 加速度），删除不再使用的 `paused`/`pause`/`resume`/`clear`。
  - 测试同步：`TelemetryChart.test.tsx` 删除暂停/清空/全屏用例，新增「group 模式下只渲染该分组的曲线与图例」用例，7 项通过；前端 vitest 21 文件 116 项、`npm run build`（tsc + vite）通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。


## 2026-08-20 (97)

- fix(theme): Donkey 与 DonkeyDrifter 深浅色手动切换改为仅内存态、不写存储——修复「手动切换后刷新仍保持所选主题，无法重新跟随系统」的问题，使 D / DD / DC 三页一致：默认跟随系统、每次进入/刷新都重新按浏览器 prefers-color-scheme 解析
  - 背景：D（launcher 8090）与 DD（8000）此前把主题选择持久化到 localStorage/sessionStorage，手动点过太阳/月亮后刷新仍保持所选主题、不再跟随系统；本次与 DC（Firmware v1.8.27）对齐为不持久化。
  - `web_ui/frontend/src/lib/theme.ts`：删除 `THEME_STORAGE_KEY`，新增模块级内存态 `let currentThemeMode: ThemeMode = 'system'`；`readStoredTheme` 改为返回内存态；`setTheme` 改为只更新内存态并 `applyTheme`（不写 localStorage/sessionStorage）。
  - `web_ui/frontend/index.html`：首屏防闪烁脚本改为直接 `matchMedia('(prefers-color-scheme: dark)')` 解析，不读任何存储。
  - `web_ui/frontend/src/components/ThemeSwitcher.tsx`：删除 `THEME_STORAGE_KEY` 导出；注释更新为「仅内存、不持久化、每次进入/刷新重新跟随系统」。
  - `donkeycar/launcher/server.py`：删除 `THEME_STORAGE_KEY` 常量与 v3 迁移/localStorage 读取；首屏脚本改为直接按系统解析；`setTheme` 改为仅 `applyTheme`（删 localStorage.setItem）；`initTheme` 改为 `applyTheme('system')` + 系统监听（删 localStorage 读取）。
  - 测试同步：`web_ui/frontend/src/components/ThemeSwitcher.test.tsx` 重写为断言「setTheme 不写 localStorage/sessionStorage（`window.localStorage.length===0` 与 `window.sessionStorage.length===0`）」；`tests/test_launcher_theme_single_button.py` 更新首屏脚本断言、删除 v3/localStorage 断言、新增 `applyTheme('system')` 与「无 localStorage 读取」断言。
  - 注：Firmware 侧 DC 同步改动见 Firmware `CHANGELOG.md` v1.8.27。

## 2026-08-20 (96)

- fix(launcher): DD 内嵌 Donkey 的 11/12 号彻底删除（整行含序号），6/7 仍置灰占位
  - 背景：上一条 (94) 把 6/7/11/12 都做成了内嵌置灰占位；用户要求 11/12（Kimi Code Web / DeepSeek Harness）彻底删掉（整行连同序号都不显示），6（DonkeyDrifter）/7（Drifter Console）保持置灰占位不变。
  - `donkeycar/launcher/server.py`：`menuItems` 的 11/12 号由 `ddTopbarOnly:true` 改为 `ddHidden:true`；`renderMenu()` 在遍历开头新增 `if (isEmbedded && item.ddHidden) return`（内嵌时整行不渲染，序号 11/12 直接空出）；`selectItem()` 新增 `if (isEmbedded && item.ddHidden) return`（内嵌时数字键无响应）。6/7 仍 `ddTopbarOnly:true`（内嵌置灰占位），单独打开 Donkey（:8090）时 6/7/11/12 均完整可点击。
  - 测试同步：`tests/test_launcher_menu_actions.py` 的 `test_menu_6_7_11_12_embedded_only_placeholder` 重写为 `test_menu_6_7_grayed_11_12_hidden_embedded`（断言 6/7 `ddTopbarOnly`、11/12 `ddHidden` + `isEmbedded && item.ddHidden` 守卫）；launcher 相关 139 passed。
  - 注：仅 launcher 改动，Firmware 无改动、无需 OTA；前端无改动、无需重建 dist。

## 2026-08-20 (95)

- fix(console): DonkeyDrifter 顶栏 DEV 开关开启态对齐 Drifter Console 原版效果（#5cc8ff + 内描边）
  - `web_ui/frontend/src/components/ConsoleControls.tsx`：`ConsoleDevToggle` 的 `enabled` 分支由 `bg-cyan-500/25 border-cyan-500/60 text-cyan-400` 改为 `bg-[#5cc8ff]/25 border-[#5cc8ff] text-[#5cc8ff] shadow-[inset_0_0_0_1px_#5cc8ff]`，完全对齐 DC 页面 `.devOn` 的 `background:rgba(92,200,255,.25);border-color:#5cc8ff;box-shadow:inset 0 0 0 1px #5cc8ff;color:#5cc8ff`。
  - `web_ui/frontend/src/components/ConsoleControls.test.tsx`：用例 `highlights in cyan when enabled` 改名为 `highlights like the DC DEV toggle when enabled`，断言更新为 `bg-[#5cc8ff]/25` / `border-[#5cc8ff]` / `text-[#5cc8ff]` / `shadow-[inset_0_0_0_1px_#5cc8ff]`。
  - 测试同步：`npm run build`（tsc + vite）通过；`ConsoleControls.test.tsx` 11 项通过；全量 vitest 21 文件 117 项中 116 通过（`App.test.tsx` 的 Tub Manager 保持挂载用例在并行跑时偶发 waitFor 超时，单跑该文件 6 项全通过，属既有 flaky，与本次无关）。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-20 (94)

- fix(launcher): DD 内嵌 Donkey 的 6 号（DonkeyDrifter）也置灰占位——6/7/11/12 均仅内嵌时占位，单独打开 Donkey 仍完整
  - 背景：6 号「DonkeyDrifter」在内嵌于 DonkeyDrifter 的 Donkey 菜单里是自引用（用户当前已在 DD 内），属冗余入口；用户要求检查并删除，且只删 DD 内嵌的 Donkey、单独 Donkey 页（:8090）不动。
  - `donkeycar/launcher/server.py`：`menuItems` 的 6 号新增 `ddTopbarOnly:true`，并加 `phDescZh/phDescEn`（「当前已在 DonkeyDrifter 内 / Already inside DonkeyDrifter」）；`renderMenu()` 与 `selectItem()` 的占位描述由硬编码「已并入 DonkeyDrifter 顶栏」改为优先取 `item.phDescZh/phDescEn`，缺省回退到「已并入 DonkeyDrifter 顶栏 / Merged into DonkeyDrifter top bar」（7/11/12 无 phDesc、走回退）。
  - 11/12 号上一轮已加 `ddTopbarOnly`（内嵌置灰），本次无额外改动。
  - 测试同步：`tests/test_launcher_menu_actions.py` 的 `test_menu_7_11_12_embedded_only_placeholder` 重写为 `test_menu_6_7_11_12_embedded_only_placeholder`（新增 6 号 name、`当前已在 DonkeyDrifter 内`/`Already inside DonkeyDrifter`、`no === 6`/`launchDrive()` 接线断言）；launcher 相关 139 passed。
  - 注：仅 launcher 改动，Firmware 无改动、无需 OTA；前端无改动、无需重建 dist。

## 2026-08-20 (93)

- feat(console): DonkeyDrifter 顶栏静音键切换成功后经 postMessage 即时同步内嵌 Drifter Console，无需等 5s 轮询或手动刷新（Issue #117 续）
  - `web_ui/frontend/src/components/ConsoleControls.tsx`：新增导出常量 `MUTE_CHANGED_EVENT = 'dd-console-mute-changed'`；`ConsoleMuteButton.toggle()` 在 POST 成功并 `fetchMute()` 后 `window.dispatchEvent(new CustomEvent(MUTE_CHANGED_EVENT, { detail: { muted: next === 1 } }))`，广播最新静音态。
  - `web_ui/frontend/src/pages/DrifterConsolePage.tsx`：给内嵌 iframe 增加 `ref={iframeRef}`，新增 `useEffect` 监听 `MUTE_CHANGED_EVENT`，回调里 `iframeRef.current?.contentWindow?.postMessage({ type: MUTE_CHANGED_EVENT, muted }, '*')`，让车端原版 DC 页面即时更新静音图标；不重载 iframe、不丢曲线/终端状态（静音是高频轻量操作）。
  - 测试同步：`ConsoleControls.test.tsx` 新增「切换后广播 MUTE_CHANGED_EVENT 且 detail.muted 正确」用例；前端 `npm run build`（tsc + vite）通过。
## 2026-08-20 (92)

- fix(drive): 遥测曲线勾选框默认全部选中
  - `web_ui/frontend/src/pages/DrivePage.tsx`：`visibleKeys` 初始值由 `CURVES.filter((c) => c.defaultOn)` 改为 `CURVES` 全量，Drive 页遥测曲线图例默认勾选全部曲线（之前默认只勾选 5 条，其余 7 条需手动开启）。
  - 测试同步：`npm run build`（tsc + vite）通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-20 (91)

- feat(connector): Car Connector 新增「车辆设置」iframe 区块，1:1 嵌入车端 Drifter Console 的设置功能（Issue #234 后续）
  - `web_ui/frontend/src/components/CarSettingsPanel.tsx`：新增自包含组件，复用 `discoverConnectorConsoles` 做设备发现 + 设备选择下拉 + 重扫按钮，用 iframe 直连 `http://<ip>/?embedded=1` 呈现车端配网 / OTA / 开发模式 / 漂移设置 / Judge / 摇杆校准等设置；DonkeyDrifter 的 `/console` 入口保持不变。
  - `web_ui/frontend/src/pages/CarConnectorPage.tsx`：在页面末尾接入 `<CarSettingsPanel />`。
  - `web_ui/frontend/src/i18n/messages/connector.ts`：新增 `connector.carSettingsTitle` / `connector.carSettingsSubtitle`（zh/en）。
  - 测试同步：前端 `npm run build`（tsc + vite）通过。

## 2026-08-20 (90)

- fix(drive): 遥测曲线图例移到视频画面外部下方，勾选框不再遮挡摄像头
  - `web_ui/frontend/src/components/drive/TelemetryChart.tsx`：导出 `CURVES` 与新的 `TelemetryLegend` 组件；`TelemetryChart` 新增受控 `visibleKeys`/`onToggleCurve` 可选参数（不传则内部自管，保持兼容）；`overlay` 覆盖模式不再在图内渲染图例。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：持有曲线显隐状态（`visibleKeys` + `toggleCurve`），把 `TelemetryLegend` 放到视频容器下方（`mt-3 shrink-0`），曲线图本体仍以半透明浮层覆盖在画面底部。
  - 测试同步：`npm run build`（tsc + vite）通过、`TelemetryChart.test.tsx` 9 项通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-20 (89)

- fix(launcher): 7/11/12（Drifter Console / Kimi Code Web / DeepSeek Harness）仅在 DD 内嵌 Donkey 时置灰占位，单独打开 Donkey（:8090）恢复完整可点击入口
  - 背景：上一条 (84) 把 7/11/12 改为 `placeholder:true` 占位行，但 launcher 同一 `server.py` 同时服务 DD 内嵌 `/donkey` 与独立 Donkey 页（:8090），导致单独打开 Donkey 时 7/11/12 也被置灰；用户要求只改 DD 内嵌的 Donkey、单独 Donkey 页不受影响。
  - `donkeycar/launcher/server.py`：新增 `readEmbedded()` 解析 `?embedded=1` 与常量 `const isEmbedded`；`menuItems` 的 7/11/12 恢复为完整条目（原始 `name`/`cat`/`descZh`/`descEn`/`favorite`）并加 `ddTopbarOnly:true` 标记；`renderMenu()` 与 `selectItem()` 的占位守卫由 `item.placeholder` 改为 `item.placeholder || (isEmbedded && item.ddTopbarOnly)`，占位文案统一为「已并入 DonkeyDrifter 顶栏 / Merged into DonkeyDrifter top bar」；`selectItem()` 恢复 `no===7→openDrifterConsole()`、`no===11→launchKimiCodeWeb()`、`no===12→launchDshWeb()` 三个动作分支；帮助文案 `help.keyNumbers`（HTML+i18n zh/en）由「7、11、12 已并入…」改回中性「数字键 1-12：选择对应菜单项」，避免单独打开时误导。
  - `web_ui/frontend/src/pages/DonkeyMenuPage.tsx`：iframe src 由 `${getDonkeyUrl()}?lang=${lang}` 改为 `${getDonkeyUrl()}?embedded=1&lang=${lang}`，标记 DD 内嵌模式。
  - 测试同步：`tests/test_launcher_menu_actions.py` 的 `test_menu_7_11_12_merged_into_dd_topbar` 重写为 `test_menu_7_11_12_embedded_only_placeholder`（断言 7/11/12 恢复完整 name、`ddTopbarOnly:true`、`readEmbedded`/`embedded=1`/`isEmbedded`、`isEmbedded && item.ddTopbarOnly`、`no===7/11/12` 动作分支恢复）；launcher 相关 139 passed、前端 vitest 21 文件 117 项、`tsc -b --noEmit` 全部通过。
  - 注：仅 DD/launcher 改动，Firmware 无改动、无需 OTA。

## 2026-08-20 (88)

- fix(layout): DonkeyDrifter 顶栏改为纯色背景，消除与内容区之间的半透明背景边界横线（Issue #234 后续）
  - `web_ui/frontend/src/components/Layout.tsx`：`<header>` 去掉 `bg-zinc-900/50 backdrop-blur supports-[backdrop-filter]:bg-zinc-900/50`，改为 `bg-zinc-950`，与下方内容区同色，视觉上完全融合，不再有一条横向分界线。
  - 测试同步：前端 `npm run build`（tsc + vite）通过。

## 2026-08-20 (87)

- fix(drive): 遥测曲线覆盖浮层由摄像头画面上方移到下方，贴着画面底部
  - `web_ui/frontend/src/pages/DrivePage.tsx`：`TelemetryChart` 的 overlay 定位由 `absolute inset-x-3 top-14 z-20` 改为 `absolute inset-x-3 bottom-3 z-20`，曲线浮层贴到摄像头画面底部，避开顶部延迟/FPS 角标，视觉更贴合用户预期。
  - 测试同步：`npm run build`（tsc + vite）通过，产物含 `bottom-3`、不含 `top-14`。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-20 (86)

- fix(layout): DD 顶栏左右内边距由 0 调整为 12px，logo/标题与 DEV 对齐到 DC 内容左缘
  - `web_ui/frontend/src/components/Layout.tsx`：上一条 (83) 把顶栏内层容器改成全宽无内边距后过于贴边；本次改为 `px-3`（12px），与 Drifter Console 内嵌页 `body{margin:12px}` 的左侧最外框左缘对齐，右侧 DEV 同样 12px 贴右。
  - 测试同步：前端 vitest 全量 21 文件 117 项通过、`npm run build`（tsc + vite）通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-20 (85)

- feat(launcher): Donkey 菜单与 Drifter Console 内嵌时经 iframe src 的 `?lang=` 跟随 DonkeyDrifter 语言——修复「DD 已切英文、内嵌 Donkey/DC 仍是中文」的跨源语言不同步问题
  - 背景：DD（:8000）顶栏 `LanguageSwitcher` 切换语言只写 DD 自己 origin 的 `localStorage['donkeydrifter.ui.lang']`；内嵌的 launcher（:8090）与车端 DC（:80）是跨源 iframe，各自读自己 origin 的 localStorage / 车端 `/api/language`，DD 切语言不会传导过去。
  - `donkeycar/launcher/server.py`：`readStoredLanguage()` 前新增 `readUrlLanguage()`（解析 `?lang=zh|en`），`readStoredLanguage` 优先返回 `?lang=`，无参数时再走 localStorage/浏览器语言，使 launcher 首次加载即与 DD 语言一致。
  - `web_ui/frontend/src/pages/DonkeyMenuPage.tsx`：iframe src 由 `getDonkeyUrl()` 改为 `${getDonkeyUrl()}?lang=${lang}`；切换 DD 语言时 src 变化触发 iframe 重载，内嵌 Donkey 菜单随之切换。
  - `web_ui/frontend/src/pages/DrifterConsolePage.tsx`：iframe src 由 `/?embedded=1` 改为 `/?embedded=1&lang=${lang}`，把 DD 语言传给车端 DC。
  - 测试同步：`tests/test_launcher_menu_actions.py` 新增 `test_menu_reads_dd_lang_url_param`；launcher 相关 139 passed，前端 vitest 21 文件 117 项、`tsc -b --noEmit` 全部通过。
  - 注：Firmware 侧同步改动（DC 读 `?lang=`）见 Firmware `CHANGELOG.md` v1.8.25。

## 2026-08-20 (84)

- feat(launcher): Donkey 菜单 7/11/12 号（Drifter Console / Kimi Code Web / DeepSeek Harness）并入 DonkeyDrifter 顶栏，改为置灰占位行且序号不递补
  - 背景：Donkey（launcher，8090 菜单页）里的 7/11/12 号入口与 DonkeyDrifter 顶栏标签页里的高级入口重复——DC / KCW / DSH 三个入口在顶栏已经能进，Donkey 菜单内保留即冗余；用户要求删除后序号空出、不递补。
  - `donkeycar/launcher/server.py`（MENU_HTML 内嵌前端）：`menuItems` 的 7/11/12 号改为 `placeholder:true`（`name:"—"`、`cat:null`、`descZh/descEn` 标注「已并入 DonkeyDrifter 顶栏」、无常用标）；`renderMenu()` 新增占位行渲染分支（不渲染分类 pill、不渲染常用标、不可点击）；`selectItem()` 增加 `if (item.placeholder)` 守卫（点击仅轻提示已并入顶栏）并移除 `no===7/11/12` 三个动作分支；新增 `.menuItem.placeholder` 深/浅色样式；帮助文案三处（HTML + i18n zh + i18n en）同步「7、11、12 已并入 DonkeyDrifter 顶栏」。
  - 刻意保留 `openDrifterConsole`/`launchKimiCodeWeb`/`launchDshWeb` 函数定义与后端 `/api/launch/*` 端点（DD 后端仍会转发 KCW/DSH 到这些端点）。
  - 测试同步：`tests/test_launcher_menu_actions.py` 把 `test_menu_6_renamed_and_dc_moved_to_7` 重写为 `test_menu_7_11_12_merged_into_dd_topbar`（断言 placeholder 标记、双语「已并入…」、`no === 7/11/12` 不再出现、`no:8`/`no:12` 仍在）；launcher 相关测试共 138 passed。
  - 注：本次改动位于 launcher 共享源，`donkeycar/launcher/server.py` 同时服务「独立 Donkey 页（8090）」与 DD 内嵌 `/donkey`（iframe 到同一 launcher），两处页面一起生效，无法只改其中一边。Firmware 无改动、无需 OTA。

## 2026-08-20 (83)

- fix(layout): DD 顶栏 logo/标题贴左、右侧控件（含 DEV）贴右，与 Donkey 页左侧菜单左缘对齐
  - `web_ui/frontend/src/components/Layout.tsx`：顶栏内层容器去掉 `container mx-auto px-4`，改为全宽无横向内边距，使标题左侧 logo/标题贴到窗口最左、右侧版本号/GitHub/静音/主题/语言/OTA/DEV 贴到最右，与全宽 Donkey 内嵌页左侧菜单左缘对齐。
  - 测试同步：前端 vitest 全量 21 文件 117 项通过、`npm run build`（tsc + vite）通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-20 (82)

- feat(drive): 遥测曲线以半透明浮层覆盖在摄像头画面上方，摄像头铺满并裁边放大
  - `web_ui/frontend/src/pages/DrivePage.tsx`：左列视频由「按高度反推宽度居中」改为 `relative flex-1` 填满剩余空间（移动端 `aspect-video`、桌面端 `lg:aspect-auto`），`VideoStream` 传 `objectFit="cover"` 铺满并裁边放大、消除左右空边；`TelemetryChart` 改为 `overlay` 覆盖模式，`absolute inset-x-3 top-14` 贴在画面上方。
  - `web_ui/frontend/src/components/drive/VideoStream.tsx`：新增 `objectFit` 参数（默认 `contain`），内部 `img`/`video` 按 `cover`/`contain` 切换 `object-cover`/`object-contain`。
  - `web_ui/frontend/src/components/drive/TelemetryChart.tsx`：新增 `overlay` 覆盖模式——半透明底 `bg-slate-950/50` + `backdrop-blur-sm`、紧凑高度 `h-28`、默认收起曲线开关（全屏后仍可调）。
  - 测试同步：`npm run build`（tsc + vite）通过，产物含 `object-cover`/`top-14`/`h-28`/`bg-slate-950/50`/`backdrop-blur-sm`。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-20 (81)

- feat(console): DD 顶栏 OTA 改为当前页弹窗上传、DEV 开启加确认/悬浮提示，并让 DEV 状态即时同步到内嵌 DC
  - `web_ui/frontend/src/components/ConsoleControls.tsx`：`ConsoleOtaButton` 由 `<a href="http://<ip>/update" target="_blank">` 改为按钮打开本地上传弹窗（文件选择 + 上传/状态 + 成功/失败文案），用 `consolePostForm(ip, 'update', FormData)` 经同源代理上传固件，成功后提示设备重启；`ConsoleDevToggle` 增加开启确认弹窗（关闭直接生效），仅在 `enabled=false` 时点开启弹出 `console.devTitle/devBody` 确认框，确认后才 POST '1'；DEV 按钮加自定义悬浮提示（`console.devHint`，对齐 DC 文案）；成功切换后派发 `dd-console-devmode-changed` 事件。
  - `web_ui/frontend/src/pages/DrifterConsolePage.tsx`：监听 `dd-console-devmode-changed` 事件并重载 iframe（`reloadKey`），让内嵌车端 DC 立即反映最新 dev_mode。
  - `web_ui/frontend/src/i18n/messages/console.ts`：新增 `console.devTitle/devBody/devConfirm/devHint/console.cancel` 中英文案（对齐 DC `dev.title/dev.body/button.confirmDev/devHint`）。
  - `web_ui/backend/routers/console.py`：OTA `POST /update` 单独放宽超时 `PROXY_TIMEOUT=10` → `OTA_TIMEOUT=300`，避免大固件上传超时；`_forward_sync` 增加 `timeout` 参数（默认 10s）。
  - 测试同步：`ConsoleControls.test.tsx` 11 项（新增 OTA 弹窗上传/DEV 确认/DEV 悬浮提示/关闭免确认断言）、`tests/test_console.py` 4 项（新增 update 走长超时断言）；前端 vitest 全量 21 文件 117 项、`tsc -b --noEmit`/`npm run build`、后端 pytest 97 项全部通过。
  - 注：仅 DD 改动，Firmware 无改动、无需 OTA。

## 2026-08-20 (80)

- fix(drive): 虚拟摇杆把手英文改为横排两行（Virtual / Joystick），中文保持竖排（Issue #232 后续）
  - `web_ui/frontend/src/pages/DrivePage.tsx`：`useTranslation` 增加 `lang`；把手文字按语言渲染——`lang === 'en'` 时去掉 `writing-mode:vertical-rl`，改为 `flex flex-col` 把 `drive.virtualJoystick` 按空格拆成两行横排（第一行 Virtual、第二行 Joystick），中文仍走竖排分支；注释同步更新为「中文竖排、英文横排两行」。
  - 测试同步：前端 vitest 21 文件 114 项通过、`npm run check`（tsc）通过、`npm run build` 通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-20 (79)

- fix(layout): 去掉 DonkeyDrifter 顶栏与内容区之间的分隔横线（Issue #234 后续）
  - `web_ui/frontend/src/components/Layout.tsx`：`<header>` 去掉 `border-b border-zinc-800`，顶部导航/标题与下方内容视觉融合，不再有一条横向分隔线。
  - 测试同步：前端 `npm run build`（tsc + vite）通过。

## 2026-08-20 (78)

- fix(web-ui): DD 主题切换改为会话级持久化，避免手动选择永久覆盖「跟随系统」
  - `web_ui/frontend/src/lib/theme.ts`：主题持久化存储由 `localStorage` 改为 `sessionStorage`（`readStoredTheme` 读取与 `setTheme` 写入两处），手动选择仅在当前标签页会话内生效，关闭标签页后重新跟随系统，消除「点过一次主题按钮后永远不再跟随系统」的问题。
  - `web_ui/frontend/index.html`：首屏内联脚本同步改读 `sessionStorage`，旧 `localStorage` 残留不再影响首屏主题。
  - `web_ui/frontend/src/components/ThemeSwitcher.tsx`：注释更新为会话级持久化语义。
  - 测试同步：`ThemeSwitcher.test.tsx` 断言由 `localStorage` 改为 `sessionStorage`；`vitest` ThemeSwitcher 8 项通过、`npm run build`（tsc + vite）通过。

## 2026-08-20 (77)

- fix(drive): 摄像头按可用高度反推宽度并略降曲线图高度，画面更大且消除左右黑边
  - `web_ui/frontend/src/pages/DrivePage.tsx`：左列改为 `flex flex-col` + 桌面端 `lg:h-[calc(100vh-9rem)]`，摄像头区 `flex-1` 撑满剩余高度；`VideoStream` 由 `w-full + max-h` 改为 `lg:h-full lg:w-auto lg:max-w-full` 居中，按实际画面比例反推宽度，替换原先高度压缩时 `object-contain` 产生的左右黑边。
  - `web_ui/frontend/src/components/drive/TelemetryChart.tsx`：曲线区高度 `h-48` → `h-40`，为摄像头让出更多纵向空间。
  - 测试同步：`npm run build`（tsc + vite）通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-20 (76)

- fix(drive): 限制摄像头高度，让 Drive 页摄像头与下方遥测曲线同屏可见
  - `web_ui/frontend/src/pages/DrivePage.tsx`：`VideoStream` 增加 `lg:max-h-[calc(100vh-32rem)]` 视口高度上限。摄像头按实际画面比例自适应后，在常见桌面屏上画面过高会把 `TelemetryChart` 顶出首屏；加此上限后曲线无需滚动即可同屏显示。`VideoStream` 内部画面为 `object-contain`，高度被压缩时完整居中、只留黑边不裁切。
  - 测试同步：`npm run check`（tsc）通过、`npm run build`（vite）通过，产物含该类名与 `max-height: calc(100vh - 32rem)` 规则。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-20 (75)

- fix(web-ui): Donkey 内嵌页改为全屏铺满，并修正 Donkey 模式下的顶栏高亮、侧栏遮挡与帮助小球
  - `web_ui/frontend/src/pages/DonkeyMenuPage.tsx`：去掉 DD 侧标题栏与 `space-y-3` 包装，iframe 铺满顶栏以下全部可视区域（`h-[calc(100vh-3.5rem)]` + `h-full w-full border-0`），用户看到与真实 Donkey 启动页（8090）一致的完整界面。
  - `web_ui/frontend/src/App.tsx`：`isConsole` 扩展为 `isFullBleed`（`/console` 或 `/donkey`），`/donkey` 同样隐藏左侧 Loaders/Connectors 浮动抽屉，避免遮挡内嵌 launcher。
  - `web_ui/frontend/src/components/Layout.tsx`：新增 `isDonkey`/`isFullBleed`；`/donkey` 时流程锚点（Drive 等）一律不高亮；`<main>` 在 `/donkey` 改 `py-0` 全屏比例；`/donkey` 隐藏 DD 右下角 FAB，让 launcher 自带的 Donkey 帮助小球显示、不与 DD FAB 重叠。
  - `web_ui/frontend/src/components/EnterButtons.tsx`：`DonkeyEntryLink` 增加 `/donkey` 激活态（`text-cyan-500`），修复「在 Donkey 页时 Drive 为蓝色、Donkey 为灰色」。
  - 测试同步：`EnterButtons.test.tsx` 新增 Donkey 激活态断言；`App.test.tsx` 新增 `/donkey` 隐藏 SidePanel 与 FabActions 的断言；前端 vitest 21 文件 114 项、`npm run check`（tsc）、`npm run build` 全部通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-20 (74)

- fix(flow): Drive/TM/Trainer/PA 大页节标题的灰色小字由垂直居中改为基线对齐，与标题视觉平行（Issue #233）
  - `web_ui/frontend/src/pages/FlowPage.tsx`：`FlowSectionHeader` 内层容器由 `items-center` 改为 `items-baseline`，小字 span 去掉多余的 `leading-none`，与基准组件 `SectionCardTitle`（视频录制库/Top编辑器）的小字 class 保持一致，消除小字相对 `text-xl` 大标题偏高、不平行的问题。
  - 测试同步：`npm run check`（tsc）通过、`npm run build` 通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-20 (73)

- fix(drive): 虚拟摇杆抽屉展开/收起动画收窄过渡属性，减少卡顿（Issue #232 后续）
  - `web_ui/frontend/src/pages/DrivePage.tsx`：抽屉面板由 `transition-all` 改为 `will-change-[width] transition-[width]`，展开/收起只过渡 width，不再同时过渡 border 等 layout 属性，降低每帧 reflow/paint 负担。
  - `web_ui/frontend/src/components/ui/SectionCardTitle.tsx`：跑马灯副标题外层由 `transition-all` 改为 `transition-[opacity,margin-left]`，去掉 max-width 的 layout 过渡（宽度瞬时切换、由 `overflow-hidden` 裁剪），避免 hover 触发跑马灯时与抽屉展开动画叠加产生额外 reflow。
  - 测试同步：前端 vitest 21 文件 112 项通过、`npm run check`（tsc）通过、`npm run build` 通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-20 (72)

- fix(console): Drifter Console 连接条微调——「未发现设备」文案缩短、版本号样式对齐 DD 顶栏版本号、连接条与 iframe 视觉融合（Issue #234）
  - `web_ui/frontend/src/i18n/messages/console.ts`：`console.noDevice` 中英两处缩短为「未发现设备」/「No device found」，去掉「请确认同一网络」半句。
  - `web_ui/frontend/src/pages/DrifterConsolePage.tsx`：
    - 工具条去掉 `border-b border-zinc-800 bg-zinc-900/50`，改为与下方 iframe 同底色、无分隔线。
    - 版本号由 `font-mono text-xs text-zinc-400` 改为对齐顶栏 `VersionBadge` 的 `text-zinc-500 text-xs uppercase tracking-wider`，渲染为 `v{version}`（version 存纯版本号，去 V 前缀）。
  - 测试同步：前端 `npm run build`（tsc + vite）通过。
## 2026-08-20 (71)

- fix(launcher): Kimi Code Web 入口 origin 由 mDNS 主机名优先回退为局域网 IP 优先，恢复被 mDNS 迁移孤立的置顶与「完全自主」权限偏好（Issue #168 后续）
  - 背景：KCW 的置顶（`kimi-web.pinned-sessions`）、权限模式（`kimi-web.permission`）、onboarding 等 UI 偏好都存浏览器 localStorage、按 origin 隔离。前几轮为抗 DHCP 换 IP 漂移把入口 origin 稳定到 `tony007.local:58640`，但这次迁移本身把老 origin（局域网 IP `192.168.3.57:58640`）里的偏好孤立了——用户表现为「置顶全没了、原来是完全自主模式现在变逐条确认」。服务端无法跨 origin 读写浏览器 localStorage，唯一能恢复老偏好的办法是让入口 origin 回到老 IP。
  - `donkeycar/launcher/kimi_web.py`：`_entry_host()` 由 `return _mdns_hostname() or _lan_ip()` 改为 `return _lan_ip() or _mdns_hostname()`——局域网 IP 优先、mDNS 主机名兜底；同步更新模块 docstring、`_mdns_hostname()`/`_lan_url()`/`_mark_onboarded()`/`_allowed_host_values()` docstring 说明回退原因。`--allowed-host` 仍同时放行 mDNS 与局域网 IP，两种入口都能过 40301。
  - 测试同步：`tests/test_launcher_kimi_web.py` 的 mDNS 优先断言改为 IP 优先（loopback/本机 IP/local instance 三处），新增 mDNS 兜底用例（无局域网 IP 时回退 mDNS），删除已不可达的 mDNS rebind 门用例；`test_launcher_kimi_web.py` + `test_launcher_dsh_web.py` 共 81 passed。
  - 注：纯 DD launcher 改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (70)

- fix(console): Drifter Console 内嵌 iframe 改用 `?embedded=1` 参数加载，只隐藏 DD 嵌入视图里的车端 DC 标题栏，车端 DC 页面本身标题栏保持显示（Issue #234）
  - `web_ui/frontend/src/pages/DrifterConsolePage.tsx`：iframe `src` 由 `http://<ip>/` 改为 `http://<ip>/?embedded=1`。
  - 配套 Firmware 改动见 Firmware 仓库当日条目（v1.8.20 恢复 DC 标题栏显示、新增 `body.embedded .headerRow{display:none}` 与 embedded 参数检测）。

## 2026-08-19 (69)

- feat(console): Drifter Console 由 DD 风格重绘改为 iframe 1:1 嵌入车端原版，并在连接条「连接」按钮右侧显示车端固件版本号（Issue #234）
  - `web_ui/frontend/src/pages/DrifterConsolePage.tsx`：整页重写——删除 571 行 DD 风格重绘（状态 key=value 表格、遥测卡片、终端、Wi-Fi STA、OTA、开发模式、静音），改为 iframe 直接加载 `http://<ip>/`，排版与显示功能与车端 Web Console 完全一致；仅保留一条极简「发现/手动连接」工具条（设备选择下拉 + 重扫 + 手动 IP + 连接）。
  - 连接条版本号：`useEffect([selectedIp])` 调用车端 `api/status`，用 `version=(\S+)` 提取固件版本、去 `V` 前缀后以 `v1.8.19` 格式显示在「连接」按钮右侧（`font-mono text-xs text-zinc-400`）。
  - `web_ui/frontend/src/components/EnterButtons.tsx`：`DrifterConsoleEntryLink` 由「扫描车端 + `window.open` 新标签页打开车端原版」改为 `<Link to="/console">` 当前标签页内进入。
  - `web_ui/frontend/src/App.tsx`：新增 `/console` 懒加载路由与空闲预取；`isConsole` 时隐藏左侧 `SidePanel`（Loaders/Connectors 浮动抽屉不再遮挡 iframe），其它页面保持正常显示。
  - `web_ui/frontend/src/components/Layout.tsx`：`isConsole` 时流程锚点（Drive/TM/Trainer/PA）一律不高亮，Drifter Console 由 `DrifterConsoleEntryLink` 自身高亮，修复「打开 DC 时 Drive 仍为蓝色、DC 仍为灰色」；`<main>` 在 `/console` 改为 `py-0` 全屏比例。
  - `web_ui/frontend/src/i18n/messages/console.ts`：缩短「未发现设备，请确保连接同一网络」连接中提示文案。
  - 测试同步：前端 `npm run check`（tsc）与 `npm run build` 通过、vitest 全量通过。
  - 注：配套 Firmware 改动见 Firmware 仓库当日条目（v1.8.19 隐藏 DC 主页面 header 行）。

## 2026-08-19 (68)

- feat(web-ui): Donkey 菜单改为当前页内嵌显示，顶栏控件（静音/DEV/Car Connector）样式对齐 DC 与 OTA
  - `web_ui/frontend/src/App.tsx`：新增 `/donkey` 懒加载路由与空闲预取，指向新内嵌页 `DonkeyMenuPage`。
  - `web_ui/frontend/src/pages/DonkeyMenuPage.tsx`（新增）：以 iframe 嵌入 launcher(:8090) 的 Donkey 菜单页，点击顶栏 Donkey 不再新开标签页（与 Drifter Console 的 `/console` 一致）。
  - `web_ui/frontend/src/components/EnterButtons.tsx`：`DonkeyEntryLink` 由 `<a target="_blank">` 改为 `<Link to="/donkey">`，图标由 `Car` 改为 `Menu`；导出 `entryLinkCls` 供 Layout 复用。
  - `web_ui/frontend/src/components/ConsoleControls.tsx`：`ConsoleMuteButton` 静音态改 DC 蓝 `#5cc8ff`（边框/图标同色）并补 `aria-pressed`；`ConsoleDevToggle` 由滑块改为与 OTA 同款文字胶囊按钮（开启 cyan 高亮、关闭同 OTA 灰）。
  - `web_ui/frontend/src/themes/theme-mus4.css` / `theme-light.css`：`.console-mute-btn` 并入主题/语言按钮的双层内圈视觉（修复与语言切换按钮边框厚度不一致），并加静音激活态蓝色覆盖。
  - `web_ui/frontend/src/components/Layout.tsx`：Car Connector 导航项改用 `entryLinkCls`（与 KCW/DSH 同字号/弱化色）并加左侧 `Settings` 齿轮图标，桌面/移动端同步。
  - 测试同步：`EnterButtons.test.tsx` 断言 Donkey 改走 `/donkey` 内嵌路由；`ConsoleControls.test.tsx` 新增 DEV 胶囊与静音蓝态断言；前端 vitest 全量 21 文件 112 项、`npm run check`（tsc）、`npm run build` 全部通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (67)

- fix(drive): Drive 页虚拟摇杆抽屉面板移到把手左侧、标题不换行、副标题改为跑马灯（Issue #232 第五轮微调）
  - `web_ui/frontend/src/pages/DrivePage.tsx`：抽屉内部 `flex items-start gap-2` 中「面板内容」与「浮动触发把手按钮」对调，展开后顺序变为 视频画面 → 虚拟摇杆面板 → 把手开关，把手仍在面板右侧（展开时位于视频右侧更外侧）；`SectionCardTitle` 传入 `subtitleMarquee`。
  - `web_ui/frontend/src/components/ui/SectionCardTitle.tsx`：新增可选 `subtitleMarquee?: boolean` prop；标题 `<span>` 加 `whitespace-nowrap`，保证「虚拟摇杆」四字单行完整显示；副标题在 `subtitleMarquee` 为 true 时改为跑马灯渲染（外层 `overflow-hidden`、内层 `inline-block whitespace-nowrap` + `animate-[marquee-x_9s_ease-in-out_infinite]`），默认 false，不影响其他页面。
  - `web_ui/frontend/src/index.css`：新增 `@keyframes marquee-x`（`0% translateX(0)` → `72%`/`88% translateX(calc(-100% + 10rem))` 停顿 → `100% translateX(0)` 重播），实现副标题从左到右播放、到右端稍停后重播。
  - 测试同步：前端 vitest 21 文件 110 项通过、`npm run check`（tsc）通过、`npm run build` 通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (66)

- fix(web-ui): DonkeyDrifter 页主题按钮去掉「跟随系统」显示器图标，改为深/浅两态互切（默认仍跟随浏览器，但不显示跟随系统状态）（Issue #230 最终形态，DD 前端）
  - 背景：DD 前端（8000）主题按钮此前为 跟随系统/浅色/深色 三态，其中「跟随系统」显示显示器（电脑）图标；用户要求默认仍跟随浏览器，但按钮只保留太阳/月亮两态、去掉电脑图标。
  - `web_ui/frontend/src/components/ThemeSwitcher.tsx`：删除 `Monitor` 图标与 `NEXT_MODE`/`MODE_LABEL` 三态逻辑，改为按当前生效主题（`useResolvedTheme()`）在浅/深之间互切，图标仅太阳/月亮；aria-label 仅 `切换到浅色主题`/`切换到深色主题`。
  - `web_ui/frontend/src/lib/theme.ts`：删除仅三态按钮使用的 `useThemeMode` 与 `THEME_MODE_CHANGE_EVENT`；`setTheme` 不再广播 mode 事件，`useResolvedTheme` 订阅逻辑不变；`readStoredTheme` 仍默认 `system`（无存储时跟随浏览器并实时监听）。
  - `web_ui/frontend/src/components/ThemeSwitcher.test.tsx`：由三态用例改为两态用例（8 项），覆盖默认跟随系统、浅/深互切、持久化、手动选择后不再跟随。
  - 测试同步：`ThemeSwitcher` 8 项通过、`npm run check`（tsc）通过、`npm run build` 通过；完整前端 vitest 中 `App.test.tsx` 有 3 项因 `services/api` mock 缺 `getDonkeyUrl` 失败，为既有问题（PR #257 引入 `getDonkeyUrl` 未同步 mock），与本次改动无关。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (65)

- fix(web-ui): Drive 页顶部工具栏移入视频列，录制按钮右边缘与摄像头画面右边界对齐；修复 App.test mock 缺 getDonkeyUrl
  - `web_ui/frontend/src/pages/DrivePage.tsx`：顶部工具栏（左组 Park/模式/模型，右组录制条数/录制）由页面全宽独立一行移入「视频+遥测」左列（`flex-1 min-w-0`）内，右组右边缘随视频列收缩/扩展，抽屉展开时不再越过摄像头画面右边界；工具栏与视频之间加 `mb-4` 间距。录制与录制条数间隙保持 `gap-2 lg:gap-3` 不变。
  - `web_ui/frontend/src/App.test.tsx`：`vi.mock('./services/api')` 补 `getDonkeyUrl`（Issue #257 顶栏 Donkey 入口引入 `getDonkeyUrl` 后漏更新 mock，导致 3 项 App 测试失败）。
  - 测试同步：前端 vitest 21 文件 112 项通过、`tsc -b --noEmit`、`npm run build` 通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (64)

- feat(web-ui): 把 DC 头部静音/OTA/DEV/Donkey 四控件整合进 DonkeyDrifter 顶栏，重设计为 DD 风格，静音与车端 DC 双向同步
  - 背景：用户要求 DD 页面顶栏承担原 Drifter Console 头部的一部分控制——静音键放在 GitHub 图标右侧、主题切换左侧并与 DC 双向同步；OTA/DEV 开关放在语言切换右侧；Donkey 入口移入顶部导航栏并加图标（参考 Kimi/DeepSeek 入口样式）。
  - `web_ui/frontend/src/hooks/useConsoleDevice.ts`（新增）：模块级去重 + `sessionStorage` 缓存 ESP32 IP，导出 `useConsoleDevice()`（返回 `{ip, resolving}`），供静音/OTA/DEV 复用设备发现结果。
  - `web_ui/frontend/src/components/ConsoleControls.tsx`（新增）：`ConsoleMuteButton`（lucide `Volume2/VolumeX`，5s 轮询 `/api/console/proxy/<ip>/api/mute` 双向同步）、`ConsoleOtaButton`（新标签页打开 `http://<ip>/update`）、`ConsoleDevToggle`（DEV 滑块，5s 轮询 `/api/devmode`，直接切换无确认弹窗，与内嵌 `/console` 页一致）。
  - `web_ui/frontend/src/services/api.ts`：新增 `getDonkeyUrl()`（`${protocol}//${hostname}:8090/`）。
  - `web_ui/frontend/src/components/EnterButtons.tsx`：新增 `DonkeyEntryLink`（lucide `Car` 图标 + 导航链接样式，参考 Kimi/DeepSeek 入口）。
  - `web_ui/frontend/src/components/Layout.tsx`：桌面右上角顺序 `VersionBadge → GitHubLink → ConsoleMuteButton → ThemeSwitcher → LanguageSwitcher → ConsoleOtaButton → ConsoleDevToggle`；桌面导航最左侧加入 `DonkeyEntryLink`；移动端第二行与汉堡菜单面板同步接入。
  - `web_ui/frontend/src/i18n/messages/common.ts`：新增 `common.enterButtons.donkey` / `donkeyTitle`（zh/en）；`web_ui/frontend/src/i18n/messages/console.ts`：新增 `console.muteAria` / `unmuteAria` / `otaOpen` / `unreachable`（zh/en）。
  - 测试同步：新增 `ConsoleControls.test.tsx`（6 项）；`EnterButtons.test.tsx` 补 Donkey 入口断言并 mock `getDonkeyUrl`；前端 `npm run check`（tsc）、vitest 相关 13 项、`npm run build` 全部通过。
  - 注：Firmware 侧同步移除 DC 头部 Donkey/OTA/DEV 并补静音轮询（v1.8.17），见 Firmware CHANGELOG。

## 2026-08-19 (63)

- fix(web-ui): Drive 页遥测曲线图改「有新帧才重绘 + 10fps 节流」，消除空闲 60fps 空转长任务——修复 #135 切换标签页卡顿（尤其 Drive → Drifter Console）
  - 根因：`TelemetryChart` 用 `requestAnimationFrame` 每帧无条件 `setRenderTick` 触发 chart.js 重绘（60fps），即使遥测为空也持续渲染。CPU 4x 实测 Drive 页空闲 10s 产生 25 个 longtask（峰值 ~1s），主线程被连续占满，点击其它标签时路由切换/卸载被饿死，表现为「点了很久才动、一动就瞬跳」。
  - `web_ui/frontend/src/components/drive/TelemetryChart.tsx`：移除 rAF 60fps 空转循环，改为「收到新遥测帧写入环形缓冲后，按 `CHART_REDRAW_INTERVAL_MS`（100ms，~10fps）节流 `setRenderTick`」；空闲无遥测时 chart.js 不再重绘。
  - 实测（CPU 4x）：Drive 页空闲 10s longtask 0（修复前 25 个、峰值 ~1s）；Drive → `/console` 路由切换 336ms、切换后 FlowPage 干净卸载、无 longtask；FlowPage 四段导航滑动仍精准落位（err 0/1/1/0）、每段仅 1 个 ~150-180ms longtask。
  - 测试同步：前端 vitest 20 文件 105 项通过、`tsc -b --noEmit`、`npm run build` 通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (62)

- fix(web-ui): Drive 页 Park 锁定移到驾驶模式选择器左侧
  - `web_ui/frontend/src/pages/DrivePage.tsx`：顶栏左组顺序由「驾驶模式 → 模型 → Park 锁定」改为「Park 锁定 → 驾驶模式 → 模型」，Park 锁定作为状态指示置于手动/半自动/全自动选择框左侧。
  - 测试同步：前端 vitest 20 文件 105 项通过、`tsc -b --noEmit`、`npm run build` 通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (61)

- fix(web-ui): Drive 流程节标题副标题垂直对齐并复刻 SectionCardTitle 悬停动画（Issue #233 补充）
  - `web_ui/frontend/src/pages/FlowPage.tsx`：`FlowSectionHeader` 的标题 `h2` 补 `leading-none`、副标题补 `leading-none`，消除小字相对标题偏高；副标题展开宽度 `max-w-[400px]` → `max-w-[300px]`，与 `SectionCardTitle` 动画参数完全一致（`transition-all duration-300 ease-in-out`）。

## 2026-08-19 (60)

- fix(launcher): Donkey 菜单页主题按钮去掉「跟随系统」显示器图标，改为深/浅两态互切（默认仍跟随浏览器，但不显示跟随系统状态）（Issue #230 最终形态）
  - 背景：上一步三态修复后，主题按钮为 跟随系统/浅色/深色 三态，其中「跟随系统」显示显示器（电脑）图标；用户要求默认仍跟随浏览器，但按钮只保留太阳/月亮两态、去掉电脑图标。
  - `donkeycar/launcher/server.py`：
    - 删除 `icon-monitor` 显示器 SVG 与相关 CSS；图标显隐改由生效主题 `html[data-theme]` 驱动（浅色显太阳、深色显月亮），不再写 `html[data-mode]`。
    - `toggleTheme()` 由三态循环改回深↔浅两态互切（按当前生效主题取反）；`renderThemeBtn()` 的 aria-label/title 改为仅 `theme.toggleLight` / `theme.toggleDark`。
    - `initTheme()` 仍保留 `system` 默认态（无存储时跟随浏览器 `prefers-color-scheme` 并监听变化）；首屏防闪烁脚本只写生效主题 `html[data-theme]`，v3 一次性清除旧残留逻辑不变。
    - i18n 删除 `theme.followSystem` / `theme.toggleSystem`（中英）。
  - `tests/test_launcher_theme_single_button.py`：由三态用例改为两态用例，断言移除 `icon-monitor`/`data-mode`/`followSystem`/`toggleSystem`，保留默认跟随浏览器与 v3 迁移覆盖。
  - 测试同步：launcher 相关测试 138 项全部通过；`python -m py_compile donkeycar/launcher/server.py` 通过。
  - 注：仅 Donkey launcher（8090）改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (59)

- fix(drive): Drive 页右侧抽屉改为贴视频画面右侧并 sticky 顶部对齐，滚动时留在顶部不跟走（Issue #232 第四次微调）
  - `web_ui/frontend/src/pages/DrivePage.tsx`：移除 `createPortal` 与基于 scroll/resize 的把手 `top` 动态对齐逻辑（`cameraWrapRef`/`drawerRef`/`handleRef` 及对应 `useEffect` 全部删除）；视频+遥测与抽屉改为 `flex` 左右并排（`lg:flex-row`），抽屉 `aside` 用 `lg:sticky lg:top-16` 锚定在视频右侧并随滚动保持在顶部，收起时面板 `w-0 border-0`、展开时 `w-[min(24rem,calc(100vw-3.5rem))]`；把手由 `absolute right-full` 改为并排独立按钮；面板四角圆角 `rounded-lg` 对齐视频边框（`border border-zinc-800`）。
  - 测试同步：前端 vitest 20 文件 105 项通过、`tsc -b --noEmit`、`npm run build` 通过。
  - 注：本次在 `Tony-issue232-joystick-drawer-v4` 功能分支（worktree `session-issue232-v4` 作业）完成。仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (58)

- fix(web-ui): Drive 流程节标题悬停副标题字号进一步调小到 `text-xs`（12px）
  - `web_ui/frontend/src/pages/FlowPage.tsx`：`FlowSectionHeader` 悬停副标题字号 `text-sm` → `text-xs`，让灰色小字更明显变小。

## 2026-08-19 (57)

- fix(web-ui): Drive 页顶栏右组顺序调整 + Park 锁定对齐模型选择器高度并缩短文案
  - `web_ui/frontend/src/pages/DrivePage.tsx`：右组由「录制按钮 → 已录制条数」改为「已录制条数 → 录制按钮」；Park 锁定徽标由小号 `px-2 py-0.5 rounded` 改为与 `ModelSelector` 同高同大小的 `px-3 py-1.5 rounded-lg border`（红色语义保留）。
  - `web_ui/frontend/src/i18n/messages/drive.ts`：`drive.recordedCount` 中文「已录制条数 {count}」→「已录制条数: {count}」；`drive.parkLocked` 中文「Park 锁定 · 油门被钳 0」→「Park 锁定」、英文「Park locked · throttle clamped to 0」→「Park locked」。
  - 测试同步：前端 vitest 20 文件 105 项通过、`tsc -b --noEmit`、`npm run build` 通过。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (56)

- fix(launcher): Donkey 菜单页「跟随系统」仍不生效——清除旧二选一遗留的显式主题，首次访问自动恢复跟随系统（Issue #230）
  - 根因：上一版三态修复后，用户浏览器里 8090 origin 的 `localStorage['donkeydrifter.ui.theme']` 仍残留旧二选一时期的显式 `light`/`dark`，页面加载时 `initTheme()` 优先读到显式值，`mode` 不再是 `system`，因此仍不跟随系统。
  - `donkeycar/launcher/server.py`：首屏防闪烁脚本加入一次性迁移——首次访问若 `donkeydrifter.ui.theme.v3 !== '1'`，先 `removeItem('donkeydrifter.ui.theme')` 清掉旧显式残留并写入 `donkeydrifter.ui.theme.v3='1'`，之后尊重用户后续手动选择（仅清一次旧残留）。
  - `tests/test_launcher_theme_single_button.py`：新增首屏迁移字符串断言，覆盖旧残留清除逻辑。
  - 测试同步：launcher 相关测试 138 项全部通过；`python -m py_compile donkeycar/launcher/server.py` 通过。
  - 注：仅 Donkey launcher（8090）改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (55)

- fix(web-ui): Drive 流程节标题悬停副标题字号回调为 `text-sm`，与全站副标题标准一致（Issue #233 补充）
  - `web_ui/frontend/src/pages/FlowPage.tsx`：`FlowSectionHeader` 的悬停副标题（如「驾驶并采集训练数据」）字号由 `text-base` 改为 `text-sm`，避免灰色小字过大。

## 2026-08-19 (54)

- fix(drive): Drive 页右侧抽屉把手真正贴屏幕最右并对齐摄像头画面顶部（Issue #232 第三次微调）
  - 根因：上层 section 的 `content-visibility:auto` 带来 paint containment，导致把手 `fixed right-0` 实际相对 section（摄像头画面右缘）而非 viewport 定位。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：整个抽屉（把手+面板）改用 `createPortal(..., document.body)` 挂到 body，脱离 section containment；新增 `cameraWrapRef`/`drawerRef`/`handleRef`，在 scroll/resize 时用 `requestAnimationFrame` 量出「摄像头画面顶部 - 抽屉顶部」并直接写把手 `style.top`（ref 直写 DOM，避免每次滚动触发整页重渲染、复现 #135 卡顿），使把手顶部与摄像头画面顶部水平对齐。
  - 测试同步：前端 vitest 20 文件 105 项通过、`tsc -b --noEmit`、`npm run build` 通过。
  - 注：本次在 `Tony-issue232-joystick-drawer-v3` 功能分支（worktree `session-issue232-v3` 作业）完成。仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (53)

- fix(web-ui): Drive 流程节标题副标题改为悬停淡入并放大字号，抽屉「虚拟摇杆」标题统一到 SectionCardTitle 标准（Issue #233 补充）
  - `web_ui/frontend/src/pages/FlowPage.tsx`：`FlowSectionHeader` 的副标题（如 Drive 的「驾驶并采集训练数据」）由常驻 `<p class="text-sm">` 改为 `group-hover` 悬停淡入的 `<span>`，与全站卡片小标题交互一致；字号由 `text-sm` 放大到 `text-base`。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：右侧抽屉内「虚拟摇杆」标题由手写 group-hover 结构改用 `SectionCardTitle` 组件，字号/字重/颜色统一到全站标准（16px / font-semibold / text-white）。
  - 测试同步：前端 vitest 20 文件 105 项通过、`npm run check`（tsc）、`npm run build` 通过。

## 2026-08-19 (52)

- fix(web-ui): Drive 页顶栏左右分组——左侧驾驶模式/模型/Park 锁定，右侧录制/已录制条数
  - `web_ui/frontend/src/pages/DrivePage.tsx`：顶部工具栏由单组改为左右两组，`justify-between` 分居两端——左组 `DriveModeSelector` → `ModelSelector` → `rc_park` 驻车锁定徽标；右组录制按钮 → 已录制条数。模型选择器按逻辑与驾驶模式同属「车怎么开」配置，故归入左组。
  - 测试同步：前端 vitest 20 文件 105 项通过、`tsc -b --noEmit`、`npm run build` 通过（新 `DrivePage-*.js` bundle）。
  - 注：仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (51)

- fix(launcher): Donkey 菜单页主题不随浏览器深浅色同步——主题按钮改为三态（跟随系统 / 浅色 / 深色），手动选择后可切回"跟随系统"（Issue #230 同源，扩展到 Donkey 启动页）
  - 背景：Donkey 菜单页（8090 launcher）与 DD web_ui 修复前存在同一问题：手动单击主题按钮后显式主题被持久化到 localStorage（`donkeydrifter.ui.theme`），从此不再跟随浏览器，且按钮是"深/浅"二选一、没有"跟随系统"入口。
  - `donkeycar/launcher/server.py`：
    - 首屏防闪烁脚本接受 `system`，并把模式与生效主题分别写到 `html[data-mode]` / `html[data-theme]`。
    - 主题按钮新增显示器图标（`icon-monitor`），图标显隐由 `html[data-mode]` 驱动：跟随系统显显示器、浅色显太阳、深色显月亮；移除按钮上的 `data-i18n-aria/title`，改由 `renderThemeBtn()` 统一生成动态 aria-label/title，并在语言切换后重新渲染。
    - `applyTheme()` 同时写 `data-mode` 与 `data-theme`；`toggleTheme()` 由"深↔浅"二选一改为三态循环 `跟随系统 → 浅色 → 深色 → 跟随系统`；`initTheme()` 仍按存储值（含 `system`）初始化并监听 `prefers-color-scheme` 变化。
    - i18n 新增 `theme.followSystem` / `theme.toggleSystem`（中英）。
  - `tests/test_launcher_theme_single_button.py`：由"二选一"用例改为三态用例，覆盖 `data-mode` 图标显隐、三态循环、首屏 `system` 解析与 `data-mode`/`data-theme` 写入等。
  - 测试同步：launcher 相关测试 138 项全部通过；`python -m py_compile donkeycar/launcher/server.py` 通过。
  - 注：本次在 `Tony-issue230-donkey-theme-sync` 功能分支（worktree 作业）完成，仅动 DD 的 launcher 页面，Firmware 无改动、无需 OTA。

## 2026-08-19 (50)

- feat(drive): Drive 页右侧抽屉的「虚拟摇杆」触发把手改为竖排文字，贴屏幕最右缘（Issue #232 微调）
  - `web_ui/frontend/src/pages/DrivePage.tsx`：把手按钮由横向 `flex items-center` 改为 `flex flex-col items-center`，展开/收起 chevron 置顶，`t('drive.virtualJoystick')` 用 `[writing-mode:vertical-rl]` 竖排、`tracking-wider leading-none` 收紧字距；按钮 `px-1.5 py-2 rounded-l-md` 收窄为竖向窄条，仍通过 `absolute right-full` 贴屏幕右缘。
  - 测试同步：前端 vitest 全量 20 文件 105 项通过、`tsc -b --noEmit`、`npm run build` 通过。
  - 注：本次在 `Tony-issue232-joystick-drawer-v2` 功能分支（worktree `session-issue232-v2` 作业）完成。仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (49)

- feat(console): Drifter Console 完全集成进 DonkeyDrifter——当前标签页内进入 + UI 重绘为 DD 风格（Issue #234）
  - 前置修正：DD 入口按钮文案 `DrifterConsole` → `Drifter Console`（`web_ui/frontend/src/i18n/messages/common.ts` zh/en 两处）。
  - 交互：`components/EnterButtons.tsx` 的 `DrifterConsoleEntryLink` 由「扫描车端 + `window.open` 新标签页打开车端原版 DC」改为 `<Link to="/console">` 当前标签页内进入 DD 内嵌页面；`App.tsx` 新增 `/console` 懒加载路由与空闲预取。
  - 内嵌页面 `pages/DrifterConsolePage.tsx`：以 DD 组件（Card/CardTitle/Button/Input + zinc/cyan 主题）实现设备发现/手动 IP、状态 key=value 表格、遥测卡片（模式/驻车/漂移/电压/油门/转向/陀螺仪/6 通道/舵机/电调/中点/漂移补偿/偏航/油门模式）、终端（web/serial 命令 + `/api/log` 轮询）、Wi-Fi STA（扫描/连接/状态）、OTA 固件上传（`/update` multipart）、开发模式/静音开关。
  - 新增 `services/console.ts`：车端 HTTP 经 DD 后端同源代理的访问层；新增 `i18n/messages/console.ts` 并注册到 `messages/index.ts`。
  - 后端新增 `routers/console.py`：`/api/console/proxy/{ip}/{path:path}` 通用反向代理（GET/POST/PUT/DELETE/PATCH，仅 IPv4、urllib 转发、原样透传状态码/Content-Type/body，含车端 4xx/5xx 透传）；`main.py` 注册 `/api/console`。
  - 测试同步：后端新增 `tests/test_console.py`（路由注册 / IPv4 校验 / 转发方法体头透传 3 项），后端 pytest 96 passed；前端 `EnterButtons.test.tsx` 断言 Drifter Console 改为 `/console` 路由链接，vitest 20 文件 104 项、`tsc -b --noEmit`、`npm run build` 全过。
  - 注：仅 DD 改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (48)

- feat(web-ui): 全站卡片小标题统一为「左侧图标 + 悬停灰色副标题」，抽出 `SectionCardTitle` 组件（Issue #233）
  - 需求：以 TM「录制视频库」小标题为基准，把 DD 所有页面的卡片小标题统一成同款 UI——左侧语义图标 + 悬停淡入灰色副标题；副标题文案补充进 i18n 中英双语。
  - 新增 `web_ui/frontend/src/components/ui/SectionCardTitle.tsx`：复用 `CardTitle`，统一渲染图标 + 标题 + 可选副标题（`group-hover` 淡入展开，`transition-all duration-300`），并支持 `children` 追加标题行内徽标。
  - 全站替换：
    - `TubLibrary.tsx`、`TubEditor.tsx`：基准实现改为复用 `SectionCardTitle`。
    - `TubLoader.tsx`、`ConfigLoader.tsx`、`SimulatorConfig.tsx`：补齐悬停副标题。
    - `PilotArenaPage.tsx`：当前数据 / 飞行员名称 / 图像处理 / Tub 绘图 / 变换前 / 变换后。
    - `CarConnectorPage.tsx`：连接配置 / 拉取 Tub / 推送 Pilots / 远程驾驶 / 任务日志。
    - `TrainerPage.tsx` 及 trainer 组件：训练配置 / 云端训练 / 本机训练 / 环境检测 / 训练状态 / 训练日志 / 已训练模型。
    - `DrivePage.tsx`：虚拟摇杆区块标题。
  - i18n 新增副标题文案（`arena.ts` / `common.ts` / `connector.ts` / `drive.ts` / `trainer.ts` / `tubnav.ts` 中英双语）。
  - 测试同步：`npm run check`（tsc）、`npm run build`、前端 vitest 20 文件 104 项全部通过。
  - 注：本次在 `Tony-issue233-section-card-titles` 功能分支（worktree `session-issue233` 作业）完成。仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (47)

- feat(drive): 虚拟摇杆折叠框改为贴屏幕最右的抽屉，收起时摄像头画面与遥测曲线占满整页宽度（Issue #232）
  - 需求：原布局是 `grid grid-cols-1 lg:grid-cols-3`，摄像头+遥测占左 2/3、控制面板占右 1/3；折叠只是隐藏右列内部内容、右列容器仍在，画面不会放大。改为右侧抽屉后，收起时控制面板完全退出布局流，画面占满整页宽度；展开时抽屉从屏幕最右往左滑出，画面同步缩小让位。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：
    - 移除三列 grid，摄像头+遥测改为单列全宽容器；抽屉展开时在 lg 屏加 `lg:mr-[24rem]` 让位（`transition-all` 与抽屉滑动同 duration/easing，画面随抽屉缩放）。
    - 控制面板改为 `fixed right-0` 右侧抽屉（`top-[143px] lg:top-16 h-[calc(100vh-143px)] lg:h-[calc(100vh-4rem)] z-40`，与左侧 SidePanel 的偏移/层级对齐），展开 `w-[min(24rem,calc(100vw-3.5rem))]`、收起 `w-0`；面板内容区 `overflow-y-auto` 可滚动。
    - 抽屉左缘新增常驻浮动触发把手（`absolute right-full`，`rounded-l-md`）：收起时贴屏幕右缘、展开时随抽屉左缘移动；`ChevronLeft`/`ChevronRight` 表示展开/收起方向，title 复用 `drive.expandJoystick`/`drive.collapseJoystick` 文案。
    - 输入源选择、摇杆、油门条、可编程按钮、参数面板、快捷键提示整体迁入抽屉；`joystickOpen` 状态与折叠语义保持不变。
  - 测试同步：前端 vitest 全量 20 文件 104 项通过、`tsc -b --noEmit`、`npm run build` 通过。
  - 注：本次在 `Tony-issue232-joystick-drawer` 功能分支（worktree `session-issue232` 作业）完成。仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (46)

- fix(web-ui): 页面主题不随浏览器深浅色同步——主题切换改为三态（浅色 / 深色 / 跟随系统），手动选择后可切回"跟随系统"（Issue #230）
  - 背景：首次访问默认跟随浏览器 `prefers-color-scheme`；但手动单击主题切换按钮后，显式主题被持久化到 localStorage（`donkeydrifter.ui.theme`），从此不再跟随浏览器；且切换按钮是"深/浅"二选一，用户没有入口选回"跟随系统"。
  - `web_ui/frontend/src/lib/theme.ts`：新增 `THEME_MODE_CHANGE_EVENT` 与 `useThemeMode()`（订阅当前模式 `system/light/dark`）；`setTheme()` 在持久化并应用后广播模式变化事件，供切换按钮反映三态。
  - `web_ui/frontend/src/components/ThemeSwitcher.tsx`：单按钮改为三态循环 `跟随系统 → 浅色 → 深色 → 跟随系统`；图标随模式显示 `Monitor` / `Sun` / `Moon`，aria-label 说明当前模式与下一次点击动作；挂载时仍按本地存储再应用一次，与 index.html 首屏内联脚本保持一致。
  - `web_ui/frontend/src/components/ThemeSwitcher.test.tsx`：由"静音式二选一"用例改为三态用例，覆盖默认跟随系统、循环三态、切回跟随系统后恢复同步、手动选择后不再跟随、持久化挂载与未知值回退等 10 项。
  - 测试同步：前端 vitest 全量 20 文件 106 项、`tsc -b --noEmit`、`npm run build` 全部通过。
  - 注：本次在 `Tony-issue230-theme-sync` 功能分支（worktree 作业）完成，仅动 DD 前端，Firmware 无改动、无需 OTA。

## 2026-08-19 (45)

- fix(web-ui): 把 Drive 页 Park 锁定徽标从顶栏控制组中间移到顶栏右侧，作为独立状态指示（不再夹在模式选择器与模型选择器之间）
  - `web_ui/frontend/src/pages/DrivePage.tsx`：移除顶栏左组里 `DriveModeSelector` 与 `ModelSelector` 之间的 Park 徽标；在顶栏右端（`justify-between` 空位）单独渲染，`rc_park === 1` 时显示红色「Park 锁定 · 油门被钳 0」，并加 `whitespace-nowrap` 防止窄屏换行。
  - 测试同步：前端 `npm run check`、`vitest`（20 文件 104 项）与 `npm run build` 全过，无新增测试文件。
  - 注：本次在 `Tony-park-btn-pos` 功能分支（worktree `park-btn-pos` 作业）完成；仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (44)

- fix(drive): 修正 complete 模板 DriveApiBridge 输出错位，让 car/mode_cmd 真正到达 ArdModeCmd（Issue #223 后续）
  - 根因：`DriveApiBridge.run_threaded` 返回 7 元组 `(angle, throttle, mode, recording, buttons, reconnect_simulator, car_mode_cmd)`，但 `donkeycar/templates/complete.py` 的输出列表只有 6 项、缺 `reconnect_simulator` 占位，导致第 6 个返回值 `reconnect_simulator` 错接到 `car/mode_cmd`、真正的车控模式命令（第 7 个返回值）被丢弃，「前端选模式 → 车端切模式」仍不生效。
  - `donkeycar/templates/complete.py`：DriveApiBridge outputs 由 6 项补为 7 项，按返回顺序加入 `reconnect_simulator`，使 `car/mode_cmd` 落到第 7 位。
  - 测试同步：`donkeycar/tests/test_template_drive_api_bridge.py` 新增 `test_complete_template_drive_api_bridge_outputs_include_car_mode_cmd` 断言输出顺序；`test_template_drive_api_bridge.py` + `test_actuator.py` 共 34 passed / 2 skipped。
  - 注：本次在 `Tony-issue223-fix-mode-outputs` 功能分支（worktree `issue223-mode-protocol` 作业）完成；仅 DD 模板改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (43)

- fix(web-ui): 导航切换改为快速平滑滑动并修复卡死后瞬跳与滚动锚定顶走（Issue #135 第六轮）
  - 需求：点导航标签后不是瞬跳，而是像快进的手动翻页一样滑到目标分区；此前实测点击后主线程冻结、动画被压成一次瞬跳，部分场景滚动被浏览器按回原地。
  - `web_ui/frontend/src/pages/FlowPage.tsx`：
    - 自定义 rAF 滑动替代 `scrollIntoView(smooth)`：时长按距离 250–750ms + easeOutCubic，快而有翻页感；动画进度按每帧限幅增量（≤48ms）推进，主线程被数据加载占住几秒导致 rAF 全程饿死时，恢复后不会一步跳到终点（"点了很久才动、一动就瞬跳"的根源）。
    - section 常驻 `overflow-anchor:none` + 滑动期间锁 html/body：目标/途经 section 因 content-visibility 展开产生布局位移时，Chrome 滚动锚定会把视口反向顶走或把程序化滚动按回原地（实测 drive→tub 被钉在顶部约 2s、pilot→drive 先反向跳 665px 再滑回）。
    - 落定后 250/750/1500ms 三次校验：目标被布局展开推走 >32px 时补一次短滑，保证精准落位。
    - 滑动期间冻结 scroll-spy、点击瞬间激活目标 section：途经分区不再反复启停视频流/WebRTC/WebSocket（此前 IO 翻转风暴的放大链）；手动滚动时 spy 提交去抖 100ms，消除边界抖动。
    - 用户滚轮/触摸/按键立即接管：取消滑动并作废在途会话与后续校验；prefers-reduced-motion 或首次深链直接落位。
  - 实测（Playwright CPU 4x 节流）：Drive↔TM↔Trainer↔PA 四段切换全部精准落位（err=0）、滑动 0.8–1.2s 单调平滑、每段仅 1 个 ~140–175ms longtask（第五轮基线单段 836ms 峰值且落位错 936–3182px）。
  - 测试同步：前端 vitest 20 文件 104 项全过、`tsc --noEmit` 与 `npm run build` 通过（无新增测试文件，滑动动画由 Playwright 实测脚本覆盖）。
  - 注：本次在 `Tony-issue135-nav-glide-round6` 功能分支（worktree `.worktrees/issue135-r6` 作业）完成。仅 DD 前端改动，Firmware 无改动、无需 OTA。

## 2026-08-19 (42)

- fix(drive): 车控模式下行协议对齐 Firmware#111——DD 下发 `MODE <m>` 而非 `C<m>`（Issue #223 端到端修复）
  - 根因：Issue #223 DD 侧 `Arduino.set_car_mode()` 写 `C<m>\n`，但 Firmware #111 的 `CommandDispatcher` 只解析 `MODE ` / `MODE:` 前缀，两端协议不一致，导致「前端选模式 → 车端切模式」这条链路永远不通。
  - `donkeycar/parts/actuator.py`：`set_car_mode()` 下发帧由 `C{mode}\n` 改为 `MODE {mode}\n`；docstring 与 `ArdModeCmd` 注释同步由 `C<m>` 改为 `MODE <m>`。
  - 测试同步：`donkeycar/tests/test_actuator.py` `test_arduino_set_car_mode_writes_cmd_frame` 断言由 `C2\n` 改为 `MODE 2\n`；本文件 28 passed / 2 skipped。
  - 注：本次在 `Tony-issue223-fix-mode-protocol` 功能分支（worktree 作业）完成，仅 DD 改动、Firmware 无改动、无需 OTA。

## 2026-08-19 (41)

- fix(launcher): 打开 Kimi Code Web 仍反复弹「选择语言/主题」欢迎页、置顶看似丢失——入口 URL 追加 `?kimi_onboarded=1` 跳过首次 onboarding 并写入 localStorage（Issue #168 后续）
  - 根因：KCW 前端把 onboarding 完成态存 `localStorage` 键 `kimi-web.onboarded`、按 origin 隔离；置顶也是 `kimi-web.pinned-sessions`、同样按 origin。前几轮已把 origin 稳定到 `tony007.local:58640`（固定端口 + mDNS 主机名），但迁移到新 origin 后，老 origin 的 onboarding 标记不会跟随——用户每次打开都停在欢迎页、且因不敢点「下一步」而永远进不去，误以为置顶又丢了。
  - 修复：`donkeycar/launcher/kimi_web.py` 新增 `_mark_onboarded(url)`，给入口 URL 追加 `?kimi_onboarded=1`（KCW 前端在 URL 带该参数时会把 `kimi-web.onboarded` 写进当前 origin 的 localStorage 并直接进主界面，之后不带该参数也不再弹欢迎页，等效于 KCW 自己的桌面→Web 迁移通道）；`launch_kimi_code_web` 三条成功返回路径（复用、冷启动、冷启动兜底复用）统一套用 `_mark_onboarded(_lan_url(url))`。
  - 测试同步：`tests/test_launcher_kimi_web.py` 新增 `TestMarkOnboarded`（追加参数保留 `#token=` 片段、保留已有 query、已有参数不去重）3 项；`TestLaunchKimiCodeWeb` 3 处 URL 断言更新为带 `?kimi_onboarded=1`。`test_launcher_kimi_web.py` + `test_launcher_dsh_web.py` 共 81 项通过。
  - 注：本次在 `Tony-kcw-onboarding-skip` 功能分支（worktree 作业）完成。仅 DD 改动，Firmware 无改动、无需 OTA。

## 2026-08-18 (40)

- fix(trainer): 训练器 SSH 凭据不再明文落盘/入库，my-PC 默认配置不再指向云服务器（Issue #219）
  - 根因：`train_my_pc.conf` 与 `train_online.conf` 明文存 `password = dkc@2026`，且 my-PC 配置直接复制云服务器 `haowenpi.com`/`ubuntu`；`donkeycar/management/train_online.py` 的 `_load_config()` 在配置缺失时硬编码生成云服务器默认值，是 my-PC 被污染的来源。
  - 后端：
    - `donkeycar/management/train_online.py`：`_load_config()` 默认 host/user/password 全部置空，去掉硬编码云服务器与密码；`connect_ssh(credentials=None)` 支持调用方传入会话内凭据（host/user/password/key_filename），空密码改走默认 SSH 密钥认证。
    - `web_ui/backend/web_online_trainer.py`、`web_ui/backend/trainer_engine.py`：新增 `ssh_credentials` 参数并透传到 `connect_ssh`，凭据仅内存传递、不落盘。
    - `web_ui/backend/routers/trainer.py`：新增 `SSHCredentials` 模型；`OnlineTrainRequest`/`MyPcTrainRequest` 增加 `ssh` 字段；`GET /trainer/config` 不再返回真实密码（固定 `""`）；`POST /trainer/config` 不再写 `password`；训练启动把 `ssh` 凭据透传给引擎。
  - 前端：
    - `store/useStore.ts`：`trainerOnlineConfig` 默认去掉明文密码与云服务器（改空）；`trainerMyPcConfig` 保持空默认。
    - `services/api.ts`：`TrainerConfig` 去掉 `password`、新增 `SSHCredentials`；`startOnlineTrain`/`startMyPcTrain` 增加 `ssh` 参数。
    - `hooks/useTrainingJob.ts`：非敏感项仍写 conf，密码改随训练请求 `ssh` 会话内传递。
    - `components/trainer/RemoteConfigForm.tsx`、`pages/TrainerPage.tsx`、`i18n/messages/trainer.ts`：my-PC 首次使用显示填写引导提示。
  - 配置与 gitignore：`web_ui/backend/train_online.conf` 移除密码并取消 git 跟踪；新增 `web_ui/backend/train_my_pc.conf.example` 空模板；`.gitignore` 忽略两个 `.conf`。
  - 测试同步：`tests/test_trainer_mypc.py` 新增/更新——ssh 凭据透传、config 不写密码、get 返回空密码、自动创建的默认配置不含明文密码；trainer 相关 17 项通过；前端 `tsc -b --noEmit` 通过。
  - 注：历史已提交过该明文密码（`train_online.conf`、前端构建产物、`train_online.py`、`useStore.ts` 等多处），建议轮换该密码；历史清洗（filter-repo + 强推）属破坏性/共享操作，需用户另行授权后处理，本次未动历史。本次在 `Tony-issue219-trainer-ssh-credentials` 分支（worktree 作业）完成。

## 2026-08-18 (39)

- feat(drive): Drive 模式选择器与车端模式双向同步，删除「固件模式」徽标并上移 Park 徽标（Issue #223）
  - 需求：驾驶页模式选择器（user/local_angle/local）与车端实际运行模式双向同步；删除顶部只读「固件模式」徽标，Park 锁定徽标上移到模式选择器旁。
  - 协议契约（下行 Pi→ESP32，仅定义契约 + 落地 DD 侧；Firmware 侧 #111 尚未实现，端到端打通需等 Firmware）：Serial1 `Arduino.ard_device` 写 `C<m>\n`，m∈{0,1,2}（0=手动/1=半自动/2=全自动），加 `ard_lock`，非法值忽略并 warning。
  - `donkeycar/parts/drive_api_bridge.py`：新增粘滞 `car_mode`（非 latch，避免主循环漏读单次值）；`_handle_message` 收到 `car_mode` 校验 0/1/2 后存值，非法值 warning；`run_threaded` 输出元组追加第 7 元素 `car/mode_cmd`。
  - `donkeycar/parts/actuator.py`：`Arduino` 新增 `set_car_mode()`（校验 0/1/2 + `ard_lock` + `write(f"C{mode}\n")`）；新增 `ArdModeCmd` Part（变化去重后调 `controller.set_car_mode`，缺 controller 抛 ValueError）。
  - `donkeycar/templates/complete.py`：`DriveApiBridge` outputs 追加 `'car/mode_cmd'`；`ARDUINO_CONTROLLER` 分支在 `ArdRc` 后新增 `ArdModeCmd` 接线（`inputs=['car/mode_cmd']`）。
  - `web_ui/backend/routers/drive.py`：`control_fields` 追加 `car_mode`，前端 `car_mode` 透传到 bridge。
  - 前端：`DriveModeSelector.tsx` 新增 `driveModeToRcMode`/`rcModeToDriveMode` 映射（user↔0、local_angle↔1、local↔2）；`DrivePage.tsx` 发送时附带 `car_mode`、新增 effect 按 `telemetry.rc_mode` 反向同步本地模式；删除「固件模式」徽标区、Park 徽标上移到模式选择器旁；`i18n/messages/drive.ts` 删除 `drive.firmwareMode`/`drive.unknownMode`（保留 `drive.parkLocked`）。
  - 测试同步：`test_drive_api_bridge.py` 输出元组断言更新为 7 元素；`test_drive_api_bridge_telemetry.py` 新增 car_mode 粘滞返回与非法值拒绝；`test_actuator.py` 新增 `set_car_mode` 写 `C2\n`/非法不写、`ArdModeCmd` 去重、缺 controller 抛错；`web_ui/backend/tests/test_drive.py` 新增 car_mode 转发；`DriveModeSelector.test.tsx` 新增两组映射测试。已验证：`test_drive_api_bridge.py`+`test_drive_api_bridge_telemetry.py`+`test_actuator.py` 共 83 passed/2 skipped、`test_drive.py`+`test_drive_telemetry_forward.py` 共 24 passed、`test_template_drive_api_bridge.py` 5 passed；前端 vitest 20 文件 102 passed、`npm run check`/`npm run build` 通过。
  - 注：本次在 `Tony-issue223-drive-mode-sync` 功能分支（worktree `.worktrees/issue223-drive-mode-sync` 作业）完成，PR 合并前 rebase 到最新 `origin/Tony` 解 CHANGELOG 冲突（条目重编号为 (39)）。Firmware 无改动，无需 OTA。

## 2026-08-18 (38)

- fix(web-ui): Drive 页摄像头偶发卡死在「正在连接摄像头...」——MJPEG 首帧无超时、WebRTC 收到 track 却无首帧、carOnline 门控竞态三处叠加（Issue #221）
  - 背景：进入 Drive 页后偶发既没切到 WebRTC、也没回退到 MJPEG，永远停在「正在连接摄像头...」，FPS 显示 `-`。三条失效路径：① MJPEG `<img src="/drive/video">` 只有 `onError` 才重试，后端无首帧时既不触发 `onLoad` 也不触发 `onError`，`status` 永远 `loading`；② WebRTC 在 `ontrack` 即置 `connected`、`videoReady` 要等 `onloadeddata`，首帧不解码时 `webRtcConnected=true` 会重置 MJPEG 回退计时器但 `webRtcVisible` 永为 false（黑屏 + 遮罩不消失）；③ `carOnline` 初值 `null` 被 `?? false` 压成 `false`，挂载时不启动 WebRTC，随后 `null→true` 又触发整体 `closePeer` 重启会话。
  - `web_ui/frontend/src/components/drive/VideoStream.tsx`：新增 `DRIVE_VIDEO_MJPEG_FIRST_FRAME_TIMEOUT_MS=5000`，MJPEG `loading` 首帧超时按 `onError` 同路重试；fallback 门控由 `webRtcConnected` 改为 `webRtcVisible`；`carOnline` 直接传 `null`（不再 `?? false`）。
  - `web_ui/frontend/src/hooks/useDriveWebRtcVideo.ts`：新增 `DRIVE_WEBRTC_VIDEO_READY_TIMEOUT_MS=8000` 与 `videoReadyTimeoutMs` 选项，`ontrack` 后首帧迟迟不解码则超时降级重试；`carOnline` 类型放宽为 `boolean | null`，挂载生命周期与 `carOnline` 门控拆成两个 effect（`shouldRunRef` 只在「应运行」状态翻转时 start/stop，挂载 cleanup 复位兼容 StrictMode）。
  - 测试同步：`VideoStream.test.tsx` 新增「MJPEG 首帧超时后自动重试」；`useDriveWebRtcVideo.test.tsx` `HookProbe` 透传 `videoReadyTimeoutMs` 并新增「收到 track 但首帧未就绪时超时降级」。前端 vitest 全量 20 文件 102 项、`tsc -b --noEmit` 通过；相关文件 eslint 0 error、无新增警告。
  - 注：本次在 `Tony-fix-issue-221` 功能分支（worktree 作业）上完成并按分支流程提交、PR 合入 `Tony`。Firmware 无改动，无需 OTA。

## 2026-08-18 (37)

- fix(tm): 摄像头画面与边框贴合——容器 aspect-ratio 跟随当前帧实际宽高比，消除画面与边框空隙（Issue #220）
  - 根因：TM 摄像头预览容器固定 `aspect-video`（16:9），而摄像头帧实际比例（如 640×240=8:3）不同，canvas `object-contain` 等比缩放后在边框内留黑边。
  - `web_ui/frontend/src/components/TubLibrary.tsx`：
    - 新增 `frameAspect` 状态，`draw()` 内用 `image.width / image.height` 更新；无图/加载态回落 16:9（`setFrameAspect(null)`）；
    - 容器由 `aspect-video` class 改为内联 `style={{ aspectRatio: frameAspect != null ? String(frameAspect) : '16 / 9' }}`，保留边框/圆角/FPS 角标样式；
    - 顺带移除未使用的 `fields` 变量（修复既有 lint 报错）。
  - 验证：`npm run check`（tsc）通过；`npm run lint` 0 error（7 个既有 warning 与本次无关）；`npm run test` 100/100 通过。Firmware 无改动、无需 OTA。
  - 注：本次在 `Tony-fix-issue-220-tm-camera-fit` 功能分支（worktree 作业）上完成，PR #224 合入 `Tony`。

## 2026-08-18 (36)

- feat(trainer): 「我这台电脑」训练模式开箱即用——新增一键环境检测（SSH/平台/Python/donkeycar）与 Windows/Mac 适配引导（Issue #218）
  - 背景：mypc 训练档此前只是"能用 SSH 的高级用法"，用户需自己开 SSH、装 donkeycar、手写 `train_my_pc.conf`，页面无引导；远端命令是 POSIX 风格（`tar`/`cd`/bash），Windows 原生 SSH 基本要 WSL，Mac 未适配，且连接/缺依赖时只看到训练 job 失败、无修复提示。
  - `web_ui/backend/mypc_probe.py`（新增）：轻量、无副作用的预检模块——SSH 连通性检测、`uname -s`/`wsl.exe` 平台探测（Linux/macOS/Windows + WSL）、Python 解释器探测（先验配置 `python_path`，再按 `python3`/`python`/`~/miniconda3/envs/donkey/bin/python`/`/opt/homebrew/bin/python3` 等常见顺序自动探测）、`donkeycar` 包与 `donkey` CLI 校验；每项返回 `ok/warn/fail` + 可操作修复提示，汇总 `suggestions`。
  - `web_ui/backend/routers/trainer.py`：新增 `POST /api/trainer/mypc/probe`（`asyncio.to_thread` 跑阻塞的 paramiko 探测），入参为 host/user/password/port/remote_dir_base/python_path。
  - `web_ui/frontend/src/services/api.ts`：新增 `MyPcProbeResult`/`MyPcProbeCheck` 类型与 `probeMyPc()`。
  - `web_ui/frontend/src/components/trainer/MyPcProbePanel.tsx`（新增）：mypc 表单下的「环境检测」面板——检测按钮、加载态、逐项结果（绿勾/黄警告/红叉/蓝信息 + 修复提示）、检测到的 Python 一键回填表单、修复建议列表。
  - `web_ui/frontend/src/pages/TrainerPage.tsx`：mypc 模式在 RemoteConfigForm 下接入 MyPcProbePanel，`onApplyPythonPath` 回填 `python_path`。
  - `web_ui/frontend/src/i18n/messages/trainer.ts`：zh/en 各新增 10 条检测相关词条（`myPcProbe*`）。
  - `docs/guide/web-drive-console-user-guide.md`：新增「本机训练（This Computer）」章节，说明首次使用准备（SSH 开启方式）、Windows（推荐 WSL）/macOS/Linux 平台支持与默认 Python 路径、连接失败/缺依赖时的排查指引。
  - 测试同步：新增 `web_ui/backend/tests/test_trainer_mypc_probe.py`（6 项：Linux 就绪、SSH 失败、macOS 自动探测、Windows 无 WSL、缺 donkeycar、配置 python_path 优先）；`test_trainer_mypc.py` 新增探测路由端点测试。后端 pytest 全量 89 项、前端 vitest 20 文件 100 项、`tsc -b --noEmit` 全部通过。
  - 注：本次在 worktree `.worktrees/issue218-trainer-mypc-ootb` 基于最新 `origin/Tony` 建功能分支 `Tony-issue218-trainer-mypc-ootb` 作业，主工作区在 `Tony-joystick-default-collapsed` 分支有并行会话未提交改动（`main.py` SPA 深链 + 未跟踪 `train_my_pc.conf`），全程未触碰。Firmware 无改动，无需 OTA。

## 2026-08-18 (35)

- feat(web-ui): 虚拟摇杆面板默认折叠——每次进入/刷新 Drive 页都折叠为「虚拟摇杆」标题一行
  - `web_ui/frontend/src/pages/DrivePage.tsx`：`joystickOpen` 初始状态由 `useState(true)` 改为 `useState(false)`；点击标题行展开/收起交互不变。
  - 验证：`npm run build`（含 `tsc -b`）通过；无 Firmware 改动、无需 OTA。
  - 注：主工作区有并行会话在制改动，本次在 worktree（`.worktrees/joystick-default-collapsed`）基于最新 `origin/Tony` 重做（cherry-pick 原提交），分支 `Tony-joystick-default-collapsed-v2`。

## 2026-08-18 (34)

- fix(launcher): KCW 入口 URL 用 mDNS 主机名后被 kimi 的 DNS-rebinding 栅栏 403 拦截——冷启动加 `--allowed-host` 放行入口 host，复用前重探入口 host 跳过未放行的旧实例（Issue #168 后续）
  - 根因：上一轮把 KCW 入口 URL 的 host 从 DHCP 局域网 IP 改为稳定 mDNS 主机名 `tony007.local` 以稳定 origin；但 `kimi web --host`（绑 0.0.0.0）只自动放行本机接口 IP（`192.168.3.57` 返回 200），mDNS 主机名是主机名而非接口 IP、不会被自动放行——浏览器用 `Host: tony007.local` 访问即被 40301（Invalid Host header）拦下。实测 `127.0.0.1:58640` 与 `192.168.3.57:58640` 均 200、`tony007.local:58640` 403 复现。
  - `donkeycar/launcher/kimi_web.py`：
    - `_mdns_hostname()` 主机名统一小写化（`hostname.split('.')[0].lower()`），让 URL / 浏览器 Host 头 / `--allowed-host` 三者保持同一小写形式（浏览器本就把 host 小写化放进 Host 头，origin 的 host 也按小写归一，不影响 localStorage 归属）；
    - 新增 `_allowed_host_values()` 收集入口 host（mDNS 主机名）与局域网 IP（mDNS 解析不到时的回退 host），去重；
    - `_spawn_and_capture()` 冷启动命令逐项追加 `--allowed-host <host>`，放行 mDNS 主机名与局域网 IP；
    - `_live_instance_url()` 复用本机实例、把 host 改写为入口 host 后，若入口 host 与已探测 host 不同则再对入口 host 探一次——老实例（没带 `--allowed-host`）对局域网 IP 通、对 mDNS 403，直接跳过而不是返回打不开的 URL。
  - 测试同步：`tests/test_launcher_kimi_web.py` 新增 `TestMdnsHostnameAndAllowedHosts`（小写化 + allowed-host 三种组合 4 项）、`test_entry_host_must_pass_rebind_gate`（复用重探跳过 403 实例）、`test_spawn_passes_mdns_and_lan_allowed_hosts`；更新 `test_spawn_success_captures_url_and_keeps_proc` 的启动命令断言。本文件 48 项、launcher 相关 86 项全部通过。
  - 验证：手动以 `kimi web --no-open --host --port 58646 --allowed-host tony007.local --allowed-host 192.168.3.57` 起测试实例，`curl http://tony007.local:58646/api/v1/meta`（小写）与 `http://TONY007.local:58646/...`（大写）均 200，修复生效。
  - 注：本次在 `Tony-kcw-allowed-host` 功能分支（worktree 作业）上完成。Firmware 无改动，无需 OTA。

## 2026-08-18 (33)

- fix(launcher): DSH 局域网 mDNS 主机名入口被 `/api` 通用信任栅栏 403——`--trusted-host` 同时声明局域网 IP 与 mDNS 主机名（Issue #164 追加）
  - 根因：`_lan_url()` 把 dsh web 入口 URL 的 host 从回环/局域网 IP 改写为 mDNS 主机名 `TONY007.local`（`_entry_host()` mDNS 优先，issue #168 稳定 origin 设计）；但 `--trusted-host` 之前只传了局域网 IP（`_lan_ip()`）。浏览器打开 `http://TONY007.local:<port>` 时 `Host` 头是 `tony007.local:<port>`，dsh-client-connection 的 `/api` 通用信任栅栏（`isTrustedApiRequest(req, trustedHosts)`，`trustedHosts` 由 `webserver.host=0.0.0.0` 自动派生的局域网 IP + `--trusted-host` 组成）里没有 `TONY007.local` → 所有 `/api/*` 请求 403（`host.listDirectory` 只是第一个暴露的症状，随后设置页/其他功能同样不可用）。
  - `donkeycar/launcher/dsh_web.py`：
    - 从 `kimi_web` 引入 `_mdns_hostname`；
    - `_spawn_and_capture()` 参数由 `lan_ip` 改为 `trusted_hosts`（authority 列表），逐项追加 `--trusted-host`；
    - `launch_dsh_web()` 新增 `mdns_fn` 测试钩子（默认 `_mdns_hostname`），构造 `trusted_hosts = [lan_ip, mdns]`（去空、去重）后传给 `_spawn_and_capture`；
    - 模块 docstring 的 `--trusted-host` 说明同步更新。
  - 测试同步：`tests/test_launcher_dsh_web.py` `_fake_lan_ip` fixture 默认 patch `dsh_web._mdns_hostname` 返回 None（隔离真实 mDNS 探测）；新增 `test_spawn_adds_mdns_host_to_trusted_host`（断言 `--trusted-host 192.168.3.10 --trusted-host TONY007.local`）；文件 30 项全部通过。
  - 验证：本地复现——仅 `--trusted-host 192.168.3.57` 时，`Host: TONY007.local` 的 `/api/host.listDirectory` 返回 403、`Host: 192.168.3.57` 返回 200；补上 `--trusted-host TONY007.local` 后 mDNS host 返回 200（修复生效）。
  - 注：本次在 `Tony-issue164-dsh-auto-enter-projects` 功能分支（worktree 作业）追加提交、PR 合入 `Tony`。Firmware 无改动，无需 OTA。此前 (32) 的 UUID polyfill 与本次 mDNS trusted-host 是 issue #164 的两个独立根因，均需线上 launcher 更新部署后生效。

## 2026-08-18 (32)

- fix(launcher): DSH 局域网非安全上下文 `crypto.randomUUID` 缺失导致连接永不就绪、不自动进 Projects——client.js 注入 UUID 兜底（Issue #164 收尾）
  - 根因：DSH 客户端 `dsh-client-connection/lib/client.js` 用 `crypto.randomUUID()` 铸造 RPC id（`AbstractApiClient.mintRpcId()`），但浏览器经局域网 IP（`http://192.168.3.x:<port>`）访问时处于非安全上下文，`crypto.randomUUID` 为 undefined，调用抛 `TypeError` → `ConnectionController.loop()` 的 `host.describe` 被 reject → 连接永远到不了 connected → `workspaces.startInitialSelection()` 不触发 → 停在"选择工作区"不自动进 Projects（回环 `127.0.0.1` 是 secure context，正常）。
  - `donkeycar/launcher/dsh_web.py`：
    - 新增 `_connection_client_path()`（定位 client.js，与 `_connection_index_path` 同布局）；
    - 新增 `_PATCH_UUID_OLD`/`_PATCH_UUID_NEW` 锚点与 `_patch_client_uuid_polyfill()`——启动前在 client.js 顶部 CommonJS 桩之后注入 `getRandomValues` 版 RFC4122 v4 UUID 兜底，幂等自愈（已打过的跳过、源码升级未命中旧锚点也跳过、失败只告警）；
    - `launch_dsh_web()` 冷启动前在 `_patch_privileged_methods()` 之后调用 `_patch_client_uuid_polyfill()`。
  - 测试同步：`tests/test_launcher_dsh_web.py` 新增 `TestPatchClientUuidPolyfill`（补丁注入/幂等/未命中跳过/缺包跳过/launch 调用时机 5 项），文件 29 项全部通过。
  - 验证：headless Chromium 打开 `http://192.168.3.57:36600/`，`isSecureContext=False` 但 `typeof crypto.randomUUID=function`（polyfill 生效）、页面自动进入 `projects`、不再显示"选择工作区"，console 无错误；回环 `127.0.0.1` 行为一致。
  - 注：本次在 `Tony-issue164-dsh-auto-enter-projects` 功能分支（worktree 作业）上完成并按分支流程提交、PR 合入 `Tony`。Firmware 无改动，无需 OTA。此前错误的 `sec-fetch-site` 放宽补丁已一并删除（实测浏览器发 WebSocket 不带该头，与真实根因无关）。

## 2026-08-18 (31)

- feat(launcher): D 启动菜单 0 号「Drifter Console」移到 7 号、删 0 号位，6 号改名 DonkeyDrifter（小字「打开 DonkeyDrifter」）
  - 需求：D 启动页菜单中 0 号「Drifter Console」（打开 DC）移到 7 号位置、删掉 0 号位；6 号「Donkey Drifter」改名「DonkeyDrifter」，小字（desc）改为「打开 DonkeyDrifter」。
  - `donkeycar/launcher/server.py`（MENU_HTML）：
    - `menuItems`：删除 0 号「Drifter Console」条目；6 号 name「Donkey Drifter」→「DonkeyDrifter」、descZh/descEn「打开 DonkeyDrifter」/「Open DonkeyDrifter」；7 号由占位行改为「Drifter Console」（cat drive、favorite true）；编号 1-12。
    - `selectItem()`：删除 `no === 0 → openDrifterConsole()` 分支，新增 `no === 7 → openDrifterConsole()`；移除占位行轻提示分支。
    - `renderMenu()`：移除占位行渲染分支与 `.menuItem.placeholder` CSS（占位概念随 7 号恢复为真实 DC 项而移除）。
    - 键盘：数字键 `0` 不再触发 `selectItem(0)`（0 号位已删）；`2-9` 仍直选对应项，`1`+`0/1/2` 仍组合选 10/11/12。
    - 帮助文案：`数字键 0-12：选择对应菜单项（7 号已并入 6 号）` → `数字键 1-12：选择对应菜单项`（zh/en 同步）。
  - 测试同步：`tests/test_launcher_menu_actions.py` 删除 `test_menu_6_7_merged_placeholder`，新增 `test_menu_6_renamed_and_dc_moved_to_7`；模块 docstring 与注释同步。launcher 相关测试 155 项全部通过，MENU_HTML 内嵌 JS `node --check` 通过。
  - 注：本次在 `Tony-menu-reorder-dc-7` 功能分支（worktree 作业）上完成并按分支流程提交、PR 合入 `Tony`。Firmware 无改动，无需 OTA。

## 2026-08-18 (30)

- perf(web-ui): 流程页导航切换仍卡顿——四个 section 常驻挂载导致整页每次滚动都重算/重绘 + 父组件重渲染连坐所有子页面，加 `content-visibility` 与 `React.memo` 隔离（Issue #135 五轮）
  - 背景：#201/#204 已把 Drive 视频流/WS/遥测图/PA 循环按主导 section 门控，但四个 section（Drive/TM/Trainer/PA）仍常驻挂载在同一个滚动页里，且 `FlowPage` 的 `inView` 每次变化会触发父组件重渲染、默认连带所有子页面一起重渲染——切导航平滑滚动时既有视口外 section 的布局/绘制开销，又有 TM/Trainer 等重页面的无效重渲染。Playwright CPU 4x 实测：切换 PA→Drive 单次 longtask 峰值 836ms。
  - `web_ui/frontend/src/pages/FlowPage.tsx`：新增 `SECTION_STYLE`（`content-visibility: auto` + `contain-intrinsic-size: auto 640px`）应用到四个 `<section>`——DOM 与组件状态保留（保住 #135 常驻保活），但浏览器跳过视口外 section 的布局/绘制，只按占位尺寸撑开滚动高度。
  - `web_ui/frontend/src/pages/TubManagerPage.tsx` / `TrainerPage.tsx` / `DrivePage.tsx` / `PilotArenaPage.tsx`：四个页面组件用 `React.memo` 包裹（无 props 的 TM/Trainer 永不随父组件重渲染；带 `active` 的 Drive/PA 仅在 `active` 变化时重渲染）。
  - 效果：Playwright CPU 4x 实测导航切换 longtask 峰值从 836ms 降至约 170ms；视频流滚出卸载回归通过（Drive 滚到 TM 后 `img[src*=drive/video]`/`video` 卸载、占位符出现）；nav href 正确（`#/drive`/`#/tub`/`#/trainer`/`#/pilot`）。
  - 测试同步：前端 vitest 全量 20 文件 100 项、`tsc -b --noEmit`、`npm run build` 全部通过。
  - 注：本次在 `Tony-issue135-nav-lag-round5` 功能分支（worktree 作业，基于最新 origin/Tony）完成，仅动前端。Firmware 无改动，无需 OTA。已部署到 8000（从该 worktree 起后端），用户需硬刷新浏览器。

## 2026-08-18 (29)

- fix(web-ui): 修复 DD 前端深链（`/connector`、`/drive` 等）刷新/直达返回 404——根静态文件挂载改为 SPA fallback 兜底
  - 根因：`main.py` 用 `app.mount("/", StaticFiles(html=True))` 服务根目录静态文件，它注册在 `@app.get("/{full_path:path}")` SPA fallback 之前，拦截了所有路径——前端深链（无扩展名、非真实文件）被 StaticFiles 判为 404，fallback 永远轮不到，导致用户在 `/connector` 等页面刷新或直接访问时得到 `{"detail":"Not Found"}`（Issue #177 收尾时用户反馈"看不到改动/无法连接服务器"暴露）。
  - `web_ui/backend/main.py`：去掉根目录 `StaticFiles` 挂载，`spa_fallback` 改为——① 真实存在的根目录静态文件（favicon、robots.txt 等）经 `realpath` 越界校验后直接 `FileResponse`；② 不存在的 API 路径（`api`/`api/*`）保持 404；③ 其余一律回退到 `index.html` 交给前端路由。`/assets/*` 仍由独立 mount 服务，不受影响。
  - 测试同步：后端 pytest 全量 82 项通过；手动验证 `/connector`、`/drive`、`/` 返回 200、`/assets/*.js` 200、`/api/provisioning/status` 404、`/api/connector/config` 200。

## 2026-08-18 (28)

- fix(trainer): Trainer 三档标签改为「本机 / 车载电脑 / 云端」，让「本机」明确指用户自己的电脑、「车载电脑」指跑 DD 后端的 Linux 机器（Issue #170 收尾）
  - 背景：上一轮「我的电脑 / Linux 电脑」仍不够直观——「我的电脑」与「本机」语义易混，且「Linux 电脑」过于技术化、普通用户难以和"本机"区分。改为「本机」（用户浏览器/SSH 客户端所在机）、「车载电脑」（跑 DD 后端的机器）、「云端」（远端服务器）三档。
  - `web_ui/frontend/src/i18n/messages/trainer.ts`：`tabMyPc`「我的电脑」→「本机」、`tabLocal`「Linux 电脑」→「车载电脑」、`startMyPcTraining`→「在本机上训练」、`startLocalTraining`→「在车载电脑上训练」、`myPcTraining`→「本机训练」；en 同步 `This Computer / Car Computer / Train on This Computer / Train on Car Computer / This Computer Training`（`tabCloud` 云端 / Cloud 不变）。
  - `web_ui/frontend/src/components/trainer/ModeTabs.test.tsx`：三档渲染与点击断言同步新短名。
  - 测试同步：前端 vitest `ModeTabs.test.tsx` 3 项通过、`tsc -b --noEmit` 通过。
  - 注：本次改动在 `Tony-issue170-trainer-mode-naming3` 功能分支（worktree 作业）上完成并按分支流程提交、PR 合入 `Tony`。Firmware 无改动，无需 OTA。

## 2026-08-18 (27)

- fix(trainer): Trainer 三档标签由「客户端/本机/云端」改为「我的电脑 / Linux 电脑 / 云端」，消除用户对前后两档语义的混淆（Issue #170 收尾）
  - 背景：上一轮「客户端/本机」对普通用户不够直观——「本机」在用户自己电脑上操作时易被误读为"我的电脑"，与「客户端」难以区分。
  - `web_ui/frontend/src/i18n/messages/trainer.ts`：`tabMyPc`「客户端」→「我的电脑」、`tabLocal`「本机」→「Linux 电脑」、`startMyPcTraining`→「在我的电脑上训练」、`startLocalTraining`→「在 Linux 电脑上训练」、`startCloudTraining`→「在云端训练」、`myPcTraining`→「我的电脑训练」；en 同步 `My Computer / Linux PC / Train on My Computer / Train on This Linux PC / Train on Cloud / My Computer Training`（`tabCloud` 云端 / Cloud 不变）。
  - `web_ui/frontend/src/components/trainer/ModeTabs.test.tsx`：三档渲染与点击断言同步新短名。
  - 测试同步：前端 vitest `ModeTabs.test.tsx` 3 项通过、`tsc -b --noEmit` 通过。
  - 注：本次改动在 `Tony-issue170-trainer-mode-naming2` 功能分支（worktree 作业）上完成并按分支流程提交、PR 合入 `Tony`。Firmware 无改动，无需 OTA。

## 2026-08-18 (26)

- feat(web-ui): DeepSeek Harness 入口同样改为导航链接样式，放在 Kimi Code Web 右侧（Issue #175 延续）
  - `web_ui/frontend/src/components/EnterButtons.tsx`：删除已无引用的 `DshButton` 胶囊组件与 `useResolvedTheme` 导入，DeepSeek Harness 统一走 `DshEntryLink` 导航链接样式。
  - `web_ui/frontend/src/components/Layout.tsx`：桌面导航行末尾 Kimi Code Web 右侧新增 `DshEntryLink`；右上角胶囊区移除 `DshButton`（现在只保留版本号/GitHub/主题/语言切换）；手机端汉堡菜单高级入口分组顺序不变（Drift Console / Kimi Code Web / DeepSeek Harness）。
  - 测试同步：`EnterButtons.test.tsx` 删除 DSH 胶囊样式断言，DSH 成功/失败路径测试由 `DshButton` 迁至 `DshEntryLink`；vitest 全量 20 文件 99 项、`tsc -b --noEmit` 全部通过。
  - 注：Firmware 无改动，无需 OTA。

## 2026-08-18 (25)

- fix(web-ui): 流程页滚动卡顿收尾补刀——遥测图 60fps 空转、PA 播放循环、Drive UI 50ms 同步与同导航项重复点击滚动（#178 后续）
  - 背景：#201 已把 Drive 的视频流/WebSocket 按主导 section 门控（滚走即断），但仍有几处后台空转：`TelemetryChart` 的 `requestAnimationFrame` 循环在 section 滚走后仍每帧 `setRenderTick` 重绘（无数据也空转 60fps）；`PilotArenaPage` 播放时滚走仍持续 rAF 推帧与预测轮询；`DrivePage` 的 50ms UI 同步 `setInterval` 未随 `active` 停表；且顶部导航点「与当前 path 相同的项」时 `location.pathname` 不变、滚动 effect 不触发，用户点后无反应。
  - `web_ui/frontend/src/components/drive/TelemetryChart.tsx`：新增 `active` prop（默认 true）——`active=false` 时跳过遥测写缓冲与 rAF 重绘循环，滚回后自动恢复。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：50ms UI 同步 `useEffect` 加 `if (!active) return` 并补 `active` 依赖；`<TelemetryChart>` 传入 `active={active}`。
  - `web_ui/frontend/src/pages/PilotArenaPage.tsx`：播放 rAF 循环与评测调度 `useEffect` 加 `!active` 早退并补 `active` 依赖（播放中滚走即冻结，滚回续播）。
  - `web_ui/frontend/src/pages/FlowPage.tsx`：滚动 effect 依赖从 `location.pathname` 改为 `pathname + location.key`——点同一导航项（path 不变但 location.key 变）也能再次 `scrollIntoView`，修复"点了没反应"。
  - 测试同步：前端 vitest 全量 20 文件 101 项、`tsc -b --noEmit`、`npm run build` 全部通过；eslint 改动文件 0 警告。Playwright headless 实测：点 Trainer 后 Drive 区 video/img 卸载、点同 path 导航项可再次滚回目标 section。
  - 注：本次在 `Tony-issue178-flow-perf` 分支完成，基于已合入 Tony 的 #201 增量修改，仅动前端。无 Firmware 改动，无需 OTA。

## 2026-08-18 (24)

- fix(launcher): DC 点击进入 DD 报"无法连接服务器"——web 进程启动失败仍报 launched 并重定向死端口，改为报错 + 跳转页就绪轮询（用户口述报障，journalctl 实锤）
  - 背景：`donkey web` 冷启动时前端生产构建失败（源码在制改动致 `tsc -b && vite build` 报错）直接退出，但 `_wait_for_web_ready` 对"进程提前退出"只带 warning 不报错，`_launch_drive` 仍返回 `launched` + 兜底前端端口 5188；而生产模式（bundled web ui，#135）前端由后端 8000 端口托管、5188 从不监听——跳转页拿到 URL 立即重定向，Safari 报"无法连接服务器"。三个叠加缺陷：进程死了仍报 launched / 兜底端口在生产模式必死 / 跳转页无就绪轮询（2026-08-12 加过的轮询被 c613ce73 菜单页重写吞掉）。
  - `donkeycar/launcher/server.py` `_launch_drive`：`_wait_for_web_ready` 返回 warning 时区分两种情况——web 进程已退出（`poll()` 非 None）必然失败，改返回 `status:"error"` 并附具体原因与日志查看命令，不再起车进程、不写 PID 文件；进程仍在但超时、且登记未出现时，生产模式兜底前端端口从入参 5188 修正为后端端口（开发模式 vite 确实监听 5188，保持不变）。
  - `donkeycar/launcher/server.py` `LAUNCH_DRIVE_HTML`：跳转前加就绪轮询（30 次 × 1s，`mode:'no-cors'` fetch 探测目标可连，复用菜单页 launchDrive 既有模式），就绪才重定向；超时不通则停下显示"Web UI 未就绪，未跳转（可稍后重试）"并透出 warning，不盲目跳死端口；i18n 补 `waiting`/`notready` 中英词条。
  - 测试同步：`tests/test_launcher_drive_launch.py` 新增 3 项——web 进程提前退出报 error 且不起车进程不写 PID、生产模式超时前端端口修正为后端端口、开发模式超时保持入参端口；`tests/test_launcher_language_autodetect.py` 跳转页双语断言同步（新词条、3 处 failed 文案、轮询语句）。本文件 12 项全部通过，launcher/webui 相关 135 passed（terminal 2 项失败为 origin/Tony 基线遗留，与本次无关）；另起临时 launcher 实例实测 `/launch/drive` 页面含轮询逻辑与双语提示。
  - 注：本次改动在 `Tony-fix-launch-dead-port` 功能分支（worktree 作业）上完成并按分支流程提交、PR 合入 `Tony`（合并时 CHANGELOG 与多条会话条目解冲突，最终重编号为 (24)）。Firmware 无改动，无需 OTA。

## 2026-08-18 (23)

- fix(launcher): DC 上位机终端"放一会儿仍被断开"根因修复——移除应用层 PING/PONG 判死，改用内核 TCP keepalive 保活与死链检测（Issue #173 后续）
  - 背景：#173 首轮把 PTY 会话与 WS 连接解耦、断线宽限期 + sid 重连 + 自动退避重连，但服务端仍保留 #151 的"60s 无 PONG 判死"心跳——浏览器标签页冻结 / 手机锁屏时应用层 PONG 会停，服务端照样在 60s 后主动断开，用户视角"放一会儿仍断"依旧存在。
  - `donkeycar/launcher/terminal.py`：删除 `_heartbeat_loop` 应用层心跳线程与 `_PING_INTERVAL`/`_PONG_TIMEOUT` 判死逻辑；新增 `_enable_tcp_keepalive`，在 WS 连接套接字上启用内核 TCP keepalive（`SO_KEEPALIVE` + Linux `TCP_KEEPIDLE=30`/`TCP_KEEPINTVL=15`/`TCP_KEEPCNT=3`）。keepalive 探测由内核发送、对端内核 ACK，与应用层无关：冻结/锁屏的浏览器内核照常 ACK，不再被误判断线；探测包同时刷新 NAT 表项防空闲断链；只有真正的死链才会在约 75s 后让 socket 报错触发会话 detach。主读循环仍响应客户端 PING（回 PONG），只是不再主动发 PING。
  - `donkeycar/launcher/terminal_static/terminal.html`：注释同步（断线原因改为"任何原因，含 TCP keepalive 判死"）。
  - `donkeycar/tests/test_launcher_terminal.py`：删除"服务端心跳 PING"与"空闲超时断开"两个 #151 用例，新增 `test_terminal_ws_idle_keeps_connection`（空闲不判死断连）与 `test_enable_tcp_keepalive_sets_socket_options`（keepalive 参数落地）。
  - `tests/test_launcher_terminal.py`：静态断言从旧的 `lost`/`failed`/`reconnect` 文案改为新的"断线自动退避重连 + session sid 接回 + 清屏"断言。
  - 测试同步：两个 terminal 测试文件 26 项通过。

## 2026-08-18 (22)

- fix(launcher): KCW 入口 URL host 用 mDNS 主机名，置顶/模式/语言主题不再随 DHCP 换 IP 被清空（Issue #168 后续）
  - 背景：Issue #168 已固定端口 58640、缺省 cwd 落到 Projects 工作区，但浏览器把 KCW 的置顶等 UI 偏好存在 localStorage、按 origin（协议+host+端口）隔离；host 用上位机 DHCP 局域网 IP（近期从 .41 漂到 .57）时，IP 一变 origin 就变，置顶聊天仍会"全部消失"。
  - `donkeycar/launcher/kimi_web.py`：
    - 新增 `_mdns_hostname()`（`socket.gethostname()` 拼 ``<hostname>.local``，仅当 mDNS 解析到本机局域网 IP 时才采用）与 `_entry_host()`（mDNS 优先、局域网 IP 回退）。
    - `_lan_url()`：回环/通配 host 与本机局域网 IP 统一改写为稳定入口 host，mDNS 可用时入口 URL 的 host 稳定、不随 IP 漂移。
    - `_live_instance_url()`：本机实例（登记回环/通配或本机 IP）组装入口 URL 时改用 `_entry_host()`；其它远程 host 不受影响。
    - 模块 docstring 更新为"三处约束"（cwd 校验 / 固定端口 / mDNS host）。
  - 测试同步：`tests/test_launcher_kimi_web.py` 新增 4 项 mDNS 优先与 foreign host 不误改断言，autouse fixture 默认钉 `_mdns_hostname` 为 None 保持既有断言稳定；本文件 42 passed、launcher 相关 116 passed。
  - 注：本次改动在 `Tony-kcw-origin-stable` 功能分支（worktree 作业）上完成并按分支流程提交、PR 合入 `Tony`。Firmware 无改动，无需 OTA。

## 2026-08-18 (21)

- fix(web-ui): 修复流程页滚出 Drive 后视频流/WebSocket 仍在后台运行，拖慢整页切换（Issue #135 收尾）+ 后端静态资源缓存头
  - 根因：#178 把 Drive/TM/Trainer/PA 合并为纵向滚动大页后，Drive 区的视频流与 WebSocket 未按 section 可见性门控——用户滚到 TM/Trainer/PA 后，Drive 的 MJPEG 图片流、WebRTC 视频、车端 WebSocket 遥测仍在后台持续收发与 setState 重渲染，持续占主线程，导致无论切到哪个标签都卡顿（#135 用户仍报"非常卡顿"）。
  - `web_ui/frontend/src/pages/FlowPage.tsx`：滚动 spy 的 `inView` 判定从「`isIntersecting` 有任何交集即视为可见」改为「可见比例最大的主导 section 才算活跃」——原先 section 之间有 `space-y` 间距与 `scroll-mt` 滚动边距，滚走后仍留 32px 交集使 `active` 永不翻 false；改为主导 section 后，滚到 TM 时 Drive 的 `active` 正确变为 false。
  - `web_ui/frontend/src/hooks/useDriveWebsocket.ts`：新增 `enabled` 选项（默认 true）；`enabled=false` 时主动断开 WebSocket、清定时器、`setConnected(false)`、`setCarState.online=false`，不再后台收发；重新 `enabled=true` 时重连。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：`useDriveWebsocket({ enabled: active })`；`useGamepadDrive` / `useGyroDrive` 的 `enabled` 追加 `active &&`；`<VideoStream>` 改为 `active` 条件渲染（滚走卸载视频组件、停止 MJPEG/WebRTC 与 1s 统计轮询），非活跃时渲染同宽高比占位符避免布局跳动。
  - `web_ui/backend/main.py`：新增 `apply_cache_headers` 与 `cache_control_middleware`——`/assets/*` 带内容哈希的静态资源返回 `Cache-Control: public, max-age=31536000, immutable`；`text/html`（index.html/SPA fallback）返回 `Cache-Control: no-cache`，避免浏览器启发式缓存旧 index.html 导致"前端已修复但仍在跑旧 bundle"（#135 用户侧反复卡顿的重要诱因）。
  - 测试同步：新增 `web_ui/backend/tests/test_cache_headers.py`（3 项：assets immutable / html no-cache / API 不受影响）；`web_ui/frontend/src/hooks/useDriveWebsocket.test.tsx` 新增 `enabled=false 不建立连接`（1 项）。后端 pytest 全量 82 项、前端 vitest 全量 20 文件 102 项、`tsc -b --noEmit`、`npm run build` 全部通过。
  - 实测（8021 测试实例 + chrome-headless-shell）：滚到 TM 后 Drive 区 `img[src*=drive/video]`/`video` 均卸载、占位符出现（修复前仍挂载）；`useDriveWebsocket` enabled 门控单测确认不建连。无 Firmware 改动，无需 OTA。

## 2026-08-18 (20)

- fix(web-ui): DD 驾驶页虚拟摇杆折叠后面板真正缩小——消除 grid 拉伸导致的"内容只剩一行但框未变小"
  - 背景：控制面板在 `grid grid-cols-1 lg:grid-cols-3` 中作为第三列 grid item，默认 `align-self: stretch` 被拉伸到与左侧摄像头区（视频流 + 遥测图，较高）同高；折叠后内容虽只剩标题一行，但灰色面板框仍保持满高，下方"空出来"的区域实际是面板内部空白，视觉上"没变小"。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：控制区外层 div 加 `self-start`，让面板高度随内容收缩——折叠后只剩标题一行、下方真正空出；展开时顶部对齐、高度由内容决定。
  - 测试同步：前端 vitest 全量 100 项通过，`tsc -b --noEmit` 通过。

## 2026-08-18 (19)

- fix(trainer): Trainer 训练位置三档文案由口语化长名改为正式短名——客户端 / 本机 / 云端（Issue #170 收尾微调）
  - `web_ui/frontend/src/i18n/messages/trainer.ts`：`tabMyPc`「我这台电脑」→「客户端」、`tabLocal`「当前这台 Linux 电脑」→「本机」、`startMyPcTraining`「开始训练（我这台电脑）」→「开始客户端训练」、`startLocalTraining`「开始本地训练」→「开始本机训练」、`myPcTraining`「在我这台电脑上训练」→「客户端训练」；en 同步 `Client / Local / Start Client Training / Start Local Training / Client Training`（`tabCloud` 云端 / Cloud 不变）。
  - `web_ui/frontend/src/components/trainer/ModeTabs.test.tsx`：三档文案断言同步为新短名。
  - 测试同步：前端 vitest `ModeTabs.test.tsx` 3 项通过、`tsc -b --noEmit` 通过。
  - 注：本次改动在 `Tony-issue170-trainer-mode-naming` 功能分支（worktree 作业）上完成并按分支流程提交、PR 合入 `Tony`。Firmware 无改动，无需 OTA。

## 2026-08-18 (18)

- feat(web-ui): 顶栏高级入口改为导航链接样式——Drift Console 移到品牌右侧/Drive 左侧、Kimi Code Web 移到 Car Connector 右侧，弱化处理一眼可辨为高级选项（Issue #175）
  - `web_ui/frontend/src/components/EnterButtons.tsx`：重写——原 `EnterButtons` 三合一胶囊组件拆分为 `DrifterConsoleEntryLink` / `KimiCodeWebEntryLink` / `DshEntryLink`（导航链接样式：`text-xs` 小字号 + `text-zinc-500` 淡色 + 图标 `SquareTerminal`/`Sparkles`/`FlaskConical`，无胶囊外壳、不做路由激活态）与 `DshButton`（DeepSeek Harness 胶囊按钮，保留在顶栏右侧，样式不变）；点击逻辑（扫描车端/launcher 启动/空白页句柄防弹窗拦截）与 loading 态原样保留，公共启动流程抽为 `useLauncherEntry` hook，console 扫描抽为 `useDrifterConsoleEntry` hook。
  - `web_ui/frontend/src/components/Layout.tsx`：桌面导航行顺序改为 品牌 → DrifterConsole → Drive → TM → Trainer → PA → CC → KimiCodeWeb，右侧区只留 `DshButton`；手机端原第二行 EnterButtons 删除，三个高级入口以分隔线分组的弱化链接收进汉堡菜单。
  - `web_ui/frontend/src/App.test.tsx`：`services/api` mock 补 `discoverConnectorConsoles` / `launchKimiCodeWeb` / `launchDsh`（新入口组件渲染期取这些引用，mock 缺导出会抛错进 ErrorBoundary）。
  - 测试同步：`EnterButtons.test.tsx` 重写为按新组件覆盖（弱化样式断言、DSH 胶囊样式断言、成功/失败路径 8 项）；vitest 全量 19 文件 96 项、`tsc -b --noEmit`、`npm run build` 全部通过。
  - 注：本次改动在 `Tony-issue175-webui-nav-links` 功能分支（独立 worktree）上完成。Firmware 无改动，无需 OTA。

## 2026-08-18 (17)

- fix(web-ui): DD 驾驶页虚拟摇杆折叠后只留标题一行——选择框随折叠一起收起，展开时恢复
  - 背景：上一轮把输入源选择框挪进摇杆面板标题栏并让摇杆区可折叠后，折叠态标题栏右侧仍常驻输入源选择框，且面板内「可编程按键 / 控制参数 / 快捷键说明」也仍在显示，折叠后并非用户期望的"只剩一行"。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：标题栏的 `InputSourceSelector` 包进 `joystickOpen` 条件渲染（展开才显示）；原先只包摇杆圆盘区的条件渲染扩大为包住整个面板主体（竖向油门条 + 摇杆圆盘 + 控制参数条 + 可编程按键 + 参数面板 + 快捷键说明），折叠态只保留"虚拟摇杆"标题 + 展开/收起箭头一行；标题栏 `mb-4` 改为折叠时 `mb-0`，避免底部留白。
  - 测试同步：前端 vitest 全量 19 文件 98 项通过，`tsc -b --noEmit` 通过；Playwright 实测折叠态面板文本仅剩「虚拟摇杆」，展开态选择框/油门/控制参数/快捷键说明全部恢复。

## 2026-08-18 (16)

- feat(trainer): Trainer 页训练位置从「本地/云端」两档扩为三档——我这台电脑 / 当前这台 Linux 电脑 / 云端（Issue #170）
  - 背景：旧「本地」档 = 在 DD 后端所在 Linux 机器上训练；旧「云端」档 = SSH 到 `train_online.conf` 配置的远端训练；缺少"在用户自己这台电脑（SSH 客户端/浏览器所在机）上训练"的选项。方案：「我这台电脑」档复用云端 SSH 管线，但方向相反——后端 SSH 回访用户电脑，用独立配置 `train_my_pc.conf`。
  - `web_ui/frontend/src/components/trainer/ModeTabs.tsx`：两档扩为三档（`mypc` 我这台电脑 / `local` 当前这台 Linux 电脑 / `online` 云端），导出 `TrainerMode` 类型。
  - `web_ui/backend/routers/trainer.py`：新增 `MyPcTrainRequest` 与 `POST /train/mypc`（缺省 `config_file=train_my_pc.conf`）。
  - `web_ui/backend/trainer_engine.py`：`TrainingJob.mode` 与 `create_job` 支持 `mypc`；`stop_job` 对 `mypc` 走 `stop_event`（同 online）；新增 `run_mypc` 复用 `run_online` 的 SSH 管线。
  - `web_ui/frontend/src/hooks/useTrainingJob.ts`：抽出 `startSshTraining` 共用 SSH 启动逻辑，新增 `startMyPc`（写 `train_my_pc.conf`）。
  - `web_ui/frontend/src/pages/TrainerPage.tsx`：`mode` 三档；online/mypc 各一套独立表单状态，mount 时分别加载 `train_online.conf` / `train_my_pc.conf`；启动按钮按档位显示文案。
  - `web_ui/frontend/src/components/trainer/RemoteConfigForm.tsx`：新增 `titleKey` prop（云端/我这台电脑标题复用）。
  - `web_ui/frontend/src/store/useStore.ts`：新增 `trainerMyPcConfig` + `setTrainerMyPcConfig` 并持久化。
  - `web_ui/frontend/src/services/api.ts`：新增 `startMyPcTrain`。
  - `web_ui/frontend/src/i18n/messages/trainer.ts`：新增/更新 mypc 相关词条（`tabMyPc`/`tabLocal`/`tabCloud`/`startMyPcTraining`/`myPcTraining`，zh/en）。
  - 测试同步：新增 `web_ui/backend/tests/test_trainer_mypc.py`（3 项：mypc 路由建 job、缺省参数、stop 触发 stop_event）+ `web_ui/frontend/src/components/trainer/ModeTabs.test.tsx`（3 项：三档渲染/选中高亮/点击回调）。后端 pytest 全量 79 项、前端 vitest 全量 20 文件 101 项、`tsc -b --noEmit` 全部通过。
  - 注：本次改动在 `Tony-issue170-trainer-3mode` 功能分支（worktree 作业）上完成并按分支流程提交、PR 合入 `Tony`。Firmware 无改动，无需 OTA。

## 2026-08-18 (17)

- feat(web-ui): Drive/TM/Trainer/PA 合并为纵向滚动大页面，点导航锚点平滑滚动到对应区域（Issue #178）
  - 需求：DD 四个页面（Drive/TM/Trainer/PA）原为独立路由（`/`、`/drive`、`/trainer`、`/pilot`），改为一个纵向连续滚动的大页面，顺序自上而下 Drive→TM→Trainer→PA，点顶部导航滑到对应 section，形成「开车采数据→管数据→训练→评测」的流程引导；Car Connector 保持独立路由、不在合并范围。
  - `web_ui/frontend/src/App.tsx`：删除 Home 占位页与 KeepAliveTubManager；路由改为「`/connector` → CarConnectorPage」+「`/*` → FlowPage」兜底——同一兜底路由保证 `#/drive`、`#/tub`、`#/trainer`、`#/pilot` 四个 hash 深链导航切换时只改 pathname、不重挂载 FlowPage（保住 #135 常驻保活）。
  - `web_ui/frontend/src/pages/FlowPage.tsx`（新增）：四 section 固定顺序堆叠，每段带编号徽标 + 标题 + 流程描述 + 分隔线；IntersectionObserver 滚动联动（scroll spy，可见比例最大者为 activeSection）；按 pathname 平滑 scrollIntoView 到对应 section（懒加载 chunk 未就绪时 rAF 轮询等待；jsdom 无 scrollIntoView 时跳过）。
  - `web_ui/frontend/src/store/useFlowStore.ts`（新增）：zustand 存 activeSection，供 Layout 高亮当前导航。
  - `web_ui/frontend/src/pages/TubManagerPage.tsx`（新增）：TubManagerPage 从 App.tsx 迁出，作为流程页 TM section，自身逻辑不变。
  - `web_ui/frontend/src/components/Layout.tsx`：四项导航改为锚点（`/drive`、`/tub`、`/trainer`、`/pilot`），激活态随滚动联动；CC 仍是独立路由高亮；手机菜单点击即收起（含同 path 重复点击）。#179 的标题链接改动保持不变。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：新增 `active` prop，`useDriveHotkeys`/`useKeyboardDrive` 仅在 drive section 可见时启用，避免同页常驻后 R/M/U/S/A/I/J/K/L 在其它区域误触；移除页内 `drive.title` 标题（上移到 section 头）。
  - `web_ui/frontend/src/pages/PilotArenaPage.tsx`：新增 `active` prop，空格播放/暂停仅在 pilot section 可见时启用；移除页内 `arena.pageTitle`/`arena.pageDescription` 标题块（上移到 section 头）。
  - `web_ui/frontend/src/pages/TrainerPage.tsx`：移除页内 `trainer.title` 标题行，ModeTabs 右对齐保留。
  - `web_ui/frontend/src/i18n/messages/common.ts`：新增 flow.drive/tubManager/trainer/pilotArena.desc 四条流程描述（zh/en）。
  - 测试同步：`App.test.tsx` 的 keep-alive 回归测试改为断言「TM 在流程页各 section 间常驻、切 /connector 卸载、回切因已加载不重拉 tub」；vitest 全量 19 文件 98 项、`tsc -b --noEmit`、eslint（改动文件）、`npm run build` 全部通过。
  - 注：本次改动在 `Tony-issue178-unified-flow-page` 功能分支完成并按分支流程提交、PR 合入 `Tony`。Firmware 无改动，无需 OTA。

## 2026-08-18 (15)

- fix(launcher): DC 终端长时间无交互断线丢会话——PTY 会话与 WS 连接解耦，断线宽限期 + 按 sid 重连接回 + 断线输出回放补发 + 前端自动退避重连（Issue #173）
  - 背景：DC（Drifter Console）Web 终端的 PTY 会话与 WebSocket 连接一一绑定，浏览器闲置/休眠/网络抖动导致 WS 断开后服务端直接关闭 PTY，重新打开终端只能开新会话，现场输出与运行中进程全部丢失。
  - `donkeycar/launcher/terminal.py`：
    - `TerminalSession` 与连接解耦：不再持有固定 writer，新增 `attach(writer)`（接入新连接并补发回放缓冲）/ `detach(writer=None)`（定向解除，只 detach 属于本次连接的 writer，防旧连接收尾误清新 writer 的竞态）；断线期间子进程输出经 `_stash()` 存入回放缓冲（`_REPLAY_CAP` 1MiB 环形上限）。
    - 新增模块级 `_sessions` 注册表（sid→session，`_sessions_lock` 保护）、`_acquire_session(requested_sid)`（按 sid 复用存活会话或新建）、惰性启动的 `_ensure_sweeper()` 后台清扫线程（30s 周期调用 `_sweep_once()`）与 `_sweep_once(now)`（可单测的清扫单批）——断线后宽限期 `_SESSION_GRACE=900s` 内可重连接回，超时且无 writer 的会话才销毁回收。
    - `handle_terminal_ws` 解析查询参数 `?session=<sid>`，建连后首帧下发 `{"type":"session","id":..,"reattached":..}`；WS 断开只 `detach` 不 `close`，PTY 进程与输出缓冲保留；会话真正 `close()` 时从注册表注销。
  - `donkeycar/launcher/terminal_static/terminal.html`：记录服务端下发的会话 ID（`lastSid`），重连 URL 带 `?session=` 请求接回；断线后自动退避重连（500ms 起指数退避 ×2 封顶 10s，`visibilitychange`/`online` 事件立即重试）；收到 exit 帧置 `exited=true` 不再自动重连；重连未接回（新会话）时 `term.reset()` 清屏避免新旧输出混杂；断线 overlay 点击改为触发 `connect()` 而非整页 `location.reload()`；i18n 删 lost/failed 词条、新增 reconnecting。
  - 测试同步：`donkeycar/tests/test_launcher_terminal.py` fixture 适配新构造签名（`TerminalSession()` 手动注册 + attach），`_open_terminal_ws` 支持 `session_id` 参数，新增 `_read_json_control` 助手与 3 个 #173 测试——建连 session 帧下发、断线重连 reattach 保现场并补发回放缓冲、宽限期后 `_sweep_once` 销毁回收。本文件 22 项全部通过，launcher/server/terminal 相关 43 passed 2 skipped。
  - 注：本次改动在 `Tony-terminal-reattach` 功能分支（worktree 作业）上完成并按分支流程提交、PR 合入 `Tony`。Firmware 无改动，无需 OTA。

## 2026-08-18 (14)

- feat(web-ui): Trainer「高级选项」折叠行文案精简为「高级」（Issue #183 后续微调）
  - `web_ui/frontend/src/i18n/messages/trainer.ts`：`trainer.advancedOptions` 值 zh「高级选项」→「高级」、en「Advanced Options」→「Advanced」，词条 key 不变。
  - `web_ui/frontend/src/components/trainer/LocalConfigForm.tsx`：折叠行注释同步（Advanced Options → Advanced）。
  - 后续微调（同分支，PR #207）：高级折叠行改薄——去掉 `py-2` 纵向内边距、方向箭头 `w-4 h-4`→`w-3.5 h-3.5`、加 `transition-colors`，对齐 Drive 页虚拟摇杆折叠头薄款样式。
  - 测试同步：仅文案/样式变更，无测试引用旧文案；`tsc -b --noEmit` 通过。
  - 注：本次改动在 `Tony-trainer-advanced-label` 功能分支（worktree 作业）上完成并按分支流程提交、PR 合入 `Tony`。Firmware 无改动，无需 OTA。

## 2026-08-18 (13)

- feat(ui): DD/D 两个页面标题文字可点击跳转官网，效果与点击 logo 图标一致（Issue #179，跨仓库功能：DD/DC/D 三页面标题可点）
  - `web_ui/frontend/src/components/Layout.tsx`：顶栏「DonkeyDrifter」标题文字与 logo 合并进同一个 `<a href="https://www.donkeydrift.com" target="_blank" rel="noopener">`（logo `<img>` 与文字之间以 `gap-3` 保持原 12px 间距）；链接在 `font-bold text-xl` 容器内，文字继承深浅主题标题色，Tailwind reset 下无下划线/变色，仅新增指针手势。
  - `donkeycar/launcher/server.py`（Donkey 启动页）：`MENU_HTML` 中 `<h1>Donkey</h1>` 改为 `<h1><a class="titleLink" href="https://www.donkeydrift.com" target="_blank" rel="noopener">Donkey</a></h1>`；CSS 新增 `.titleLink{color:inherit;text-decoration:none}`——颜色继承 h1、无下划线，行为对齐 logoLink。
  - 测试同步：无标题专属测试需新增；验证 `tsc -b --noEmit` 通过、vitest App/components 14 文件 78 项通过、launcher `tests/test_launcher_menu_actions.py` 37 项通过。
  - DC（Drifter Console，ESP32 Web Console）侧同类改动在 Firmware 仓库同步提交（v1.8.9，已 OTA 上车）。
## 2026-08-18 (12)

- feat(launcher): 菜单 6/7 两项打通 DD 的入口合并为 6 号「Donkey Drifter」，7 号位置灰占位、其余序号一律不变（Issue #181）
  - 背景：launcher 菜单（`menuItems`，编号 0–12）中 6「Drive」与 7「Web」最终都进入同一 DD 应用（6 走 `/api/launch/drive` 进 Drive 页，7 走 `/api/launch/web` 起 DD 前后端跳首页）；用户要求合并为一个「Donkey Drifter」入口（进 DD Drive 页面），7 号位空出占位，8–12 序号保持原位不递补。
  - `donkeycar/launcher/server.py`（MENU_HTML）：
    - `menuItems`：6 号改名「Donkey Drifter」（cat 保持 drive、favorite 保持常用），desc 改为「进入 DonkeyDrift（Drive 页面）/ Enter DonkeyDrift (Drive page)」；7 号改为 `placeholder: true` 占位行（name "—"、无分类、无 favorite、desc「已合并至 6 号『Donkey Drifter』/ Merged into #6 Donkey Drifter」）；8–12 条目原样未动。
    - `renderMenu()`：占位行渲染分支——不可点击（无 onclick）、无分类 pill、无 favorite 标、`.menuItem.placeholder` 样式（置灰 opacity .45、虚线边框、无 hover/选中效果，深浅两主题各配覆盖）。
    - `selectItem()`：占位项只弹「已合并至 6」轻提示（复用 showError），不触发任何动作；删除原 `no === 7 → launchWebUI()` 分支（数字键 7 经同一入口，行为同步）。
    - 删除前端 `launchWebUI()` 函数与 `overlay.startingWeb` i18n 词条（zh/en）；帮助文案 `help.keyNumbers` 双语更新为「（7 号已并入 6 号）」。
    - 服务端：删除 `POST /api/launch/web` 路由与 `_launch_web_ui()`（排查确认无其它消费方——DD 前端/DC 均未调用，仅菜单自身与测试）；`/api/launch/drive` 与 `GET /launch/drive`（DC 入口）不动。
  - 测试同步：`tests/test_launcher_menu_actions.py` 删除 `TestLaunchWebUI`（3 项）及 `_fake_subprocess`/`_FakePopen` 助手、`_launch_web_ui` 导入；端点测试改为下线后 404 断言；前端断言类新增 `test_menu_6_7_merged_placeholder`（改名、占位标记、Web 链路不残留、8 号仍在原位）。pytest 全量 209 passed（`test_tub_manager_auto_refresh` 1 项既有失败在干净 origin/Tony 上同样失败，与本改动无关）；MENU_HTML 内嵌 JS 逐块 `node --check` 通过；临时实例实测 `/` 返回新菜单、`POST /api/launch/web` 404。


## 2026-08-18 (11)

- fix(web-ui): DD FAB 浮球群残留的菜单式语言入口移除，语言入口统一为顶栏静音式单按钮（Issue #139 遗留）
  - 背景：Issue #139 修复（PR #146）把 DD 顶栏 `LanguageSwitcher` 与 D 启动页语言入口改成了静音式单按钮，但 DD 右下角 FAB 浮球群（`FabActions.tsx`，镜像自 DC）里仍残留 🌐 语言球 + 弹出式 langMenu（中文/English 两项菜单），违反验收要点"移除原菜单式语言切换入口，不残留死代码"；DC 侧同源 FAB 群在 Firmware 侧修复时已彻底移除语言球只留 helpFab，DD 侧对齐。
  - `web_ui/frontend/src/components/FabActions.tsx`：删除 langFab（🌐 语言球）、langMenu 弹出菜单、`LANG_SEGMENTS`、`langMenuOpen` 状态与 `toggleLangMenu`/`chooseLanguage`，FAB 群只剩 fabToggle（发光圆点）+ helpFab（?）；`collapse` 外点收起逻辑同步简化。组件头注释更新为 `.fabToggle + .fabActions (.helpFab) + .helpModal`，注明语言入口在顶栏 LanguageSwitcher。
  - `web_ui/frontend/src/i18n/messages/fab.ts`：删除已无引用的 `fab.language` 词条（zh/en 各一条），头注释同步。
  - 测试同步：`FabActions.test.tsx` 新增 1 项"FAB 群不渲染任何语言按钮/菜单"（queryByRole 语言 + queryByText 🌐/中文/English 全空）；vitest 全量 19 文件 98 项通过，`npm run build` 通过。

## 2026-08-18 (10)

- feat(web-ui): Trainer 本地训练「高级选项」由勾选框改为点击展开的折叠面板（Issue #183）
  - 需求：Trainer 页本地训练配置的「高级选项」原为 checkbox 勾选形态，改为下拉折叠面板——点击整行在下方展开高级字段，再点收起，不再有勾选框。
  - `web_ui/frontend/src/components/trainer/LocalConfigForm.tsx`：勾选框替换为与 Drive 页「控制参数」面板（`ParameterPanel.tsx`）同款的整行按钮 + 右侧 ChevronDown/ChevronUp 方向箭头（lucide-react），点击切换 `advancedEnabled`，带 `aria-expanded` 无障碍标注；样式用 ParameterPanel 同款 `text-zinc-400 hover:text-zinc-200` 类名，深浅主题经 theme-light.css 类名级重映射自动适配。
  - 语义保持：`advancedEnabled` 仍是"高级覆盖生效"开关（展开=启用、收起=不启用），持久化（useStore）、`TrainerPage.tsx` 按 myconfig.py 覆盖自动置 true（面板默认展开）与训练时写 myconfig 的联动全部不动；收起时已填值保留不重置。i18n 沿用 `trainer.advancedOptions`，无新增词条。
  - 测试同步：无 LocalConfigForm 专属测试，无需新增；前端 vitest 全量 19 文件 97 项、`tsc -b --noEmit`、eslint（改动文件）、`npm run build` 全部通过。
  - 注：本次改动在 `Tony-trainer-advanced-collapse` 功能分支（worktree 作业）上完成并按分支流程提交、PR 合入 `Tony`。Firmware 无改动，无需 OTA。

## 2026-08-18 (9)

- fix(web-ui): Drive 页控制参数滑块轨道浅色模式下仍为黑色——theme-light 增补伪元素变体类名覆盖（Issue #169）
  - 根因：`ParameterPanel` 的 `ParamSlider` 把轨道色写在伪元素变体类上（`[&::-webkit-slider-runnable-track]:bg-zinc-800` / `[&::-moz-range-track]:bg-zinc-800`），Tailwind 生成的类名不是字面 `.bg-zinc-800`，`theme-light.css` 的类名级重映射（`html.theme-light .bg-zinc-800`）匹配不到，轨道在任何主题下都吃硬编码 zinc-800 黑色。
  - `web_ui/frontend/src/themes/theme-light.css`：组件级微调区新增两条覆盖规则——`html.theme-light .\[\&\:\:-webkit-slider-runnable-track\]\:bg-zinc-800::-webkit-slider-runnable-track` 与对应的 `::-moz-range-track`，颜色 `#e2e8f0`（文件中 raised controls 档，本就为滑块轨道设计的浅色）；只覆盖颜色不动尺寸，thumb（24×16px 纯白椭圆）与轨道高度（6px）均未改。
  - 测试同步：无 ParameterPanel 专属测试，无需新增；已核验产物 CSS 中 Tailwind 生成的转义类名与覆盖选择器逐字匹配、规则排序在后优先级压过原规则；vitest drive 组件 + ThemeSwitcher 6 文件 42 项、`npm run build` 全部通过。
  - 注：本次改动在 `Tony-issue169-drive-slider-track-light` 功能分支上完成并按分支流程提交、PR 合入 `Tony`。Firmware 无改动，无需 OTA。

## 2026-08-18 (10)

- refactor(web-ui): 清理 CC 页与 DC 重复的配置/选项——删除「扫描局域网找车」与无 UI 消费的 `/api/provisioning/*` 配网路由（Issue #177）
  - 背景：车端 IP 的发现/配网职责归 DC（Drifter Console，Wi-Fi 配网 + Network 卡片展示 AP/STA IP），CC（Car Connector）页另起一套「host + 局域网扫描找车」流程与之重复；DD 后端还挂了一套前端从未调用过的 `/api/provisioning/*` 配网路由，同为重复入口。
  - `web_ui/frontend/src/pages/CarConnectorPage.tsx`：「连接配置」卡删除「扫描局域网」按钮、候选 IP 列表与相关状态/回调（`foundCars`/`discovering`/`handleDiscoverCars`），host 改为纯手填；SSH 凭据、检查连接等 CC 独有职责保留。
  - `web_ui/frontend/src/services/api.ts`：删除 `discoverConnectorCars`（POST `/connector/discover`）；`discoverConnectorConsoles`（`/connector/discover_console`，launcher 页入口按钮）保留——它是"打开 DC"的入口而非配网配置。
  - `web_ui/backend/routers/connector.py`：删除 `POST /api/connector/discover`（扫 22 端口找 SSH 主机）端点。
  - `web_ui/backend/main.py` + 删除 `web_ui/backend/routers/provisioning.py`：整组 `/api/provisioning/*`（status/connect/scan/serial/scan）配网路由下线——Wi-Fi 配网由 DC 单一入口承担；`donkeycar/parts/provisioning.py`（WifiManager/ProvisioningPart 车端部件）不受影响。
  - `web_ui/frontend/src/i18n/messages/connector.ts`：zh/en 各删除 6 条只服务于扫描找车的词条（`connector.scanning`/`scanLan`/`foundHosts`/`carIpSelected`/`discoverFound`/`scanFailed`）。
  - 测试同步：`web_ui/backend/tests/test_connector.py` 删除 `/api/connector/discover` 路由断言与 2 个 discover 端点测试；`web_ui/backend/tests/test_provisioning.py` 随路由整体删除；后端 pytest 全量 76 项通过，前端 vitest 19 文件 97 项通过，`tsc --noEmit` 通过。

## 2026-08-18 (8)

- feat(web-ui): DD 驾驶页输入源选择框移入虚拟摇杆面板标题栏，摇杆区域支持折叠/展开
  - 背景：`InputSourceSelector`（摇杆/键盘/手柄/陀螺仪输入源切换）原挂在顶部工具栏（DriveModeSelector 前），与右侧虚拟摇杆面板分离——用户希望选择框与虚拟摇杆放在一起，且摇杆区域可折叠以腾出屏幕空间。
  - `web_ui/frontend/src/pages/DrivePage.tsx`：顶部工具栏删除 `InputSourceSelector`；右侧控制面板标题栏改为左侧可点标题按钮（"虚拟摇杆" + ChevronUp/ChevronDown 图标，点击切换 `joystickOpen`，默认展开），右侧放 `InputSourceSelector`——折叠后选择框仍可见可切换；摇杆主体区（`VerticalThrottleBar` + `VirtualJoystick` + `ControlBars`）包在 `joystickOpen` 条件渲染内，折叠时整块收起只留标题栏。原标题栏"支持鼠标/触屏"小字随之移除（i18n 词条 `drive.mouseTouchSupport` 保留未删）。
  - `web_ui/frontend/src/i18n/messages/drive.ts`：zh/en 各新增 `drive.collapseJoystick`（折叠虚拟摇杆/Collapse virtual joystick）、`drive.expandJoystick`（展开虚拟摇杆/Expand virtual joystick），用作折叠按钮的 aria-label/title。
  - 测试同步：前端 vitest 全量 20 文件 95 项通过，`tsc -b --noEmit` 通过；Playwright 截图验证展开/折叠两态布局正常（选择框始终在标题栏右侧、折叠后摇杆圆盘收起）。
## 2026-08-18 (7)

- fix(web-ui): 顶部导航切换 Tub Manager 严重卡顿三轮修复——TM 页常驻保活 + 懒加载 chunk 空闲预取 + 后台快捷键/播放守卫（Issue #135，二轮 dev→生产模式后用户仍报卡顿）
  - 根因（Playwright + PerformanceObserver(longtask) 对用户 8000 生产实例实测确认）：react-router 每次导航到 `/` 都完整卸载重挂载 TubManagerPage——TubLibrary（2282 条记录列表 + 图片 LRU）与 TubEditor（chart-vendor 图表）整树重建，每次切换产生 77-99ms 主线程 longtask，其余页面 0ms；用户真实浏览器（更多扩展、非无头）放大到数百 ms 体感卡顿。
  - `web_ui/frontend/src/App.tsx`：新增 `KeepAliveTubManager` 组件挂在 Routes 之外（Layout main 内、Suspense 外，ErrorBoundary 仍包住）——TubManagerPage 首次进入后常驻不卸载，用 `location.pathname === '/'` 切换 `hidden` class（面板挂 `<div data-tub-manager>` 且切走时 hidden，DOM 保留、状态不丢）；原 `<Route path="/">` 改为 `element={null}`；新增 `useIdlePrefetch` hook 空闲时（requestIdleCallback）预取 Drive/Trainer/Pilot/Connector 4 个懒加载 chunk，消除冷切换时的脚本解析卡顿。
  - `web_ui/frontend/src/components/TubLibrary.tsx`：新增 `isTubManagerRoute = useLocation().pathname === '/'` 守卫——空格键播放/暂停监听仅在 TM 页生效（切走不串页）；新增切走自动停播 effect（`isPlayingRef.current = false` + `setIsPlaying(false)`，防止后台页面持续预取图片耗资源）。
  - `web_ui/frontend/src/components/TubEditor.tsx`：全局键盘监听同样加 `isTubManagerRoute` 守卫。
  - 测试同步：`web_ui/frontend/src/App.test.tsx` 新增 keep-alive describe（mock 4 个懒加载页面组件）——TM 面板切走仍挂载且 hidden、切回恢复可见、不重拉 tub；`web_ui/frontend/src/components/TubLibrary.test.tsx` render 包 `MemoryRouter` 适配新 `useLocation` 依赖。vitest 全量 19 文件 95 项、`tsc -b --noEmit`、`npm run build` 全部通过。
  - 实测（8021 测试实例 + chrome-headless-shell，tub=/home/dkc/projects/mycar/data，2282 帧）：修复前 TM 每次切换 longtask 77-99ms；修复后热切换全部归零（R2 及 Drive↔TM 来回 x3 全 0ms），仅首轮冷加载一次性 70-84ms；功能抽查确认切走面板 hidden 仍挂载、切回立即可见、2282 帧数据完整保留不重拉。

## 2026-08-18 (6)

- feat(launcher/web-ui): DC 与 DD 页面新增「DeepSeek Harness」入口按钮；DSH 启动端点缺省进入 Projects 工作区；修复 DSH 设置页 Agents 预设/提供方目录 403（Issue #164 后续）
  - **DSH 启动端点与设置页 403 修复**：
    - `donkeycar/launcher/dsh_web.py`：新增幂等自愈补丁 `_patch_privileged_methods()`——dsh（rc.6/rc.7 相同）的 `dsh-client-connection/lib/index.js` 把 `settings.*`/`credentials.*`/`llm.discoverModels`/`agentPreset.read` 等特权方法硬编码 `isTrustedApiRequest(request, [])`（空信任表，`--trusted-host` 对其无效，上游有意设计），导致 LAN Host 访问 DSH 设置页时「正在加载/权限不可用」「加载提供方目录失败」。补丁在启动前把安装文件中的 `PRIVILEGED_METHODS.has(method) && !isTrustedApiRequest(request, [])` 替换为 `...trustedHosts)`（同函数闭包变量，即沿用 `--trusted-host` 信任表）；幂等（新代码段已存在则跳过）、dsh 升级还原文件后自动重打（未命中旧代码段则跳过仅告警）；`_connection_index_path()` 从 dsh bin realpath 定位 `<pkg>/node_modules/@deepseek-ai/dsh-client-connection/lib/index.js`，找不到返回 None 安全跳过。实机验证：打补丁重启后 LAN Host（192.168.3.57:3987）下 `settings.describe` 返回 200；伪造 Host（evil.example.com）仍 403；回环 200，安全性保持。
    - `donkeycar/launcher/server.py`：`_handle_launch_dsh` 未指定 cwd 时缺省 `/home/dkc/projects`——DSH 新会话默认工作区即 Projects（dsh-host-apiproxy 用 `process.cwd()` 作为新会话默认目录，已验证 workspace.list 返回 `/home/dkc/projects`），打开 DSH 后自动进入 Projects 工作区。
  - **DD 页面（DonkeyDrifter Web UI）新增 DSH 按钮**：
    - `web_ui/backend/routers/launch.py`：抽出 `_forward_launch(request, launcher_path)` 共用转发逻辑，新增 `@router.post("/dsh")` 转发 launcher `/api/launch/dsh`。
    - `web_ui/frontend/src/services/api.ts`：新增 `launchDsh`（复用 `LaunchKimiCodeWebResult`）。
    - `web_ui/frontend/src/components/EnterButtons.tsx`：新增 `dshLaunching` 状态与 `enterDsh`（about:blank 句柄 + 65s AbortController，交互与 Kimi Code Web 按钮同款）；按钮顺序 kimi → dsh → console（consoleFirst 时 console → kimi → dsh）。
    - `web_ui/frontend/src/i18n/messages/common.ts`：zh/en 各加 5 条 `common.enterButtons.dsh*` 词条。
    - 测试同步：`EnterButtons.test.tsx` 三按钮顺序断言更新 + 新增 dsh 启动成功/失败 2 项；`tests/test_launcher_dsh_web.py` 新增 TestPatchPrivilegedMethods（5 项：定位 index.js、命中替换、幂等、未命中跳过、锁保护）+ `test_endpoint_defaults_cwd_to_projects`。launcher 侧 24 passed，前端 vitest 全量 97 passed，`npm run build` 通过。
  - DC（ESP32 Web Console）侧同款按钮见 Firmware v1.8.7（`#openDshBtn`，POST `/api/launch/dsh`）。
## 2026-08-18 (5)

- fix(web-ui): Car Connector 页面删除顶部大标题——进入 CC 页不再显示重复的 "Car Connector" 标题
  - 背景：顶部导航已有 Car Connector 入口，页面内再显示同名大标题属于冗余信息，用户要求删掉。
  - `web_ui/frontend/src/pages/CarConnectorPage.tsx`：删除页面顶部 `<h1>{t('connector.pageTitle')}</h1>` 大标题，页面直接从「连接配置」卡片开始。
  - `web_ui/frontend/src/i18n/messages/connector.ts`：删除已无引用的 `connector.pageTitle` 词条（zh/en 各一处）。
  - 测试同步：无测试引用 `connector.pageTitle`，无需改动；vitest 全量 19 文件 94 项、`tsc -b`、`npm run build` 全部通过。
  - 注：本次改动在 `Tony-cc-remove-title` 功能分支上完成并按分支流程提交、PR 合入 `Tony`。Firmware 无改动，无需 OTA。

## 2026-08-18 (4)

- feat(web-ui): Trainer 页面 Tub 路径自动填充——进入页面自动定位正确 tub，无需每次手填
  - 背景：Trainer 本地训练的 Tub 路径输入框默认值硬编码 `./data`，与 Tub Manager / Tub Navigator 当前加载的 tub 脱节，用户每次训练前要手工复制路径。
  - `web_ui/backend/routers/trainer.py`：新增 `GET /tubs?working_dir=<dir>`——扫描 `<working_dir>/data` 本体、`data` 下每个含 `manifest.json` 的子目录（覆盖解压后的 `data/tub_xxx` 形式）及 `<working_dir>/data*` 兄弟目录，返回候选列表（`relative_path` ./data 风格 + `absolute_path`）与当前已加载的 `current_tub_path`（复用 `routers/tub.py` 全局状态）。
  - `web_ui/frontend/src/pages/TrainerPage.tsx`：mount / `configPath` / `tubPath` 变化时拉取候选并自动选中，优先级：当前加载的 tub（`store.tubPath` > 后端 `current_tub_path`，匹配后转为相对路径显示）> `./data`（若为合法 tub）> 唯一候选；用户手动编辑过（ref 标记 dirty）后不再自动覆盖。
  - `web_ui/frontend/src/components/trainer/LocalConfigForm.tsx`：Tub 路径改为「下拉选候选 + 文本框可手改任意路径」，当前已加载的 tub 在下拉中标注「当前已加载」。
  - `web_ui/frontend/src/services/api.ts`：新增 `listTrainerTubs()` 与 `TrainerTub` 类型；`web_ui/frontend/src/i18n/messages/trainer.ts`：新增 `trainer.tubPathManual` / `trainer.tubLoaded`（zh/en）。
  - 测试同步：新增 `web_ui/backend/tests/test_trainer_tubs.py` 4 项（data 目录与子 tub、无 data 为空、跳过非 tub 目录并识别 data* 兄弟、报告已加载 tub）；pytest 后端全量 85 项、前端 vitest 全量 20 文件 95 项、`tsc -b --noEmit`、eslint、`npm run build` 全部通过。
  - 注：本次改动在 `Tony-trainer-tub-autofill` 功能分支上完成并按分支流程提交、PR 合入 `Tony`。Firmware 无改动，无需 OTA。

## 2026-08-18 (3)

- feat(web-ui): Tub 导航器合入录制视频库——TM 页只保留「录制视频库」一个预览面板，TubNavigator 组件整体删除
  - `web_ui/frontend/src/components/TubLibrary.tsx`：集成原 Tub 导航器全部能力——
    - FPS 角标：播放中按实际换帧数每秒统计（#128 同款逻辑），画面冻结时角标跟随下降，暂停清零；
    - 转向/油门数值面板：读当前帧 `user/angle`（回退 `pilot/angle`）与 `user/throttle`（回退 `pilot/throttle`），无值显示「无」；
    - 帧控制排：首条/上一帧/播放/下一帧/末帧 + 刷新（`requestTubRefresh` 全量重拉，#135 手动刷新）+ 删除；
    - 标题 hover 展开「浏览 Tub 记录」副标题（`tub.subtitle`）；
    - 空格键播放/暂停快捷键（输入框聚焦时不触发）；
    - 全局图表联动（原 TN 核心职责）：换帧/播放把当前帧绝对索引 `_index` 写入全局 `currentIndex`（播放中 ~30ms 节流），Tub Editor 图表红线跟随；反向订阅 store，图表点选帧落在当前场次范围内时跳转预览（播放中不打断）；
    - 性能沉淀迁移：图片 LRU 缓存 240 条上限（#135）、预取 60 帧窗口 + 6 并发（#128）；
    - 播放行为改为单次播放（播放到末帧即停），按用户指示不迁移「播放后停止/循环播放」切换键与 M 键快捷键。
  - `web_ui/frontend/src/components/TubNavigator.tsx` / `TubNavigator.test.tsx`：删除（功能已由 TubLibrary 承接）。
  - `web_ui/frontend/src/App.tsx`：TubManagerPage 移除 `<TubNavigator />`，只渲染 TubLibrary + TubEditor。
  - `web_ui/frontend/src/App.test.tsx`：`vi.mock` 从 TubNavigator 换成 TubLibrary 桩组件。
  - `web_ui/frontend/src/i18n/messages/tubnav.ts`：删除纯 TN 键（`tub.title`/`tub.noRecordsLoaded`/`tub.timeline`/`tub.dragging`/`tub.indexLabel`/`tub.noImage*`/`tub.loop*`/`tub.playOnce*` 等 20 键 zh+en），保留 TubLibrary 在用的 `tub.subtitle`/`tub.steering`/`tub.throttle`/帧控制与刷新键、TubLoader/SimulatorConfig 全部键。
  - `web_ui/frontend/src/themes/theme-light.css`：注释里 TubNavigator index badge 措辞更新为 TubLibrary FPS badge。
  - 测试同步：`TubLibrary.test.tsx` 原有 2 项（自动选最新、pin 置顶）保持不变且通过；vitest 全量 17 文件 89 项通过，`npm run build`（tsc -b + vite build）通过。

## 2026-08-18 (2)

- fix(launcher): DC 打开 Kimi Code Web 后进入"全新状态"——复用路径不看运行目录、入口 URL origin 漂移导致 localStorage 偏好清空、缺省 cwd 落用户主目录（Issue #168）
  - `donkeycar/launcher/kimi_web.py`：①复用路径校验实例运行目录——实例登记条目无 cwd 字段，新增 `_proc_cwd(pid)` 读 `/proc/<pid>/cwd` 真实路径，`_live_instance_url` 新增 `cwd` 参数，给定 cwd 时逐一比对（`os.path.realpath` 规范化），不匹配（如在 mycar 里跑的 TUI 内嵌 server）或读不到（进程消失/无权限）都跳过不误复用，由调用方在目标目录另起；②冷启动固定专属端口——新增常量 `KIMI_WEB_PORT = 58640`，拉起命令追加 `--port 58640`（避开 kimi 默认 58627：TUI 内嵌 server 默认占它，撞上后 kimi 自动顺延端口反而漂移），入口 URL origin 固定 `http://<LAN IP>:58640`，KCW 存在 localStorage 的置顶/自主模式/语言主题等偏好不再"被清空"；③`launch_kimi_code_web` 快路径与冷启动失败兜底均以 `cwd=` 关键字调用 `live_url_fn`（首参是 instances_dir，位置传参会把 cwd 误绑到实例目录上导致复用永远失败——真实环境联调发现并已修）。
  - `donkeycar/launcher/server.py`：`_handle_launch_kimi_code_web` 缺省 cwd 从用户主目录改为 Projects 工作区 `/home/dkc/projects`（DC 按钮空体 POST 不带 cwd，此前落到主目录导致 KCW 进的是工作区列表而非 Projects；DD 菜单显式传同一目录不受影响）；显式传 cwd 仍优先；docstring 同步。
  - 测试同步：`tests/test_launcher_kimi_web.py` 更新与新增——`_live_instance_url` cwd 匹配复用/不匹配跳过/`/proc` 读不到视为不匹配 3 项；冷启动命令含 `--port <KIMI_WEB_PORT>` 断言；复用钩子改为只收关键字参数（抓位置传参回归）；端点测试 fixture 记录收到的 cwd，新增空体 POST 与显式 cwd 两项断言缺省值为 `/home/dkc/projects`。pytest `tests/test_launcher_kimi_web.py` 38 项、launcher 相关全量 113 项通过。
  - 真实环境验证：重启 launcher 服务后 DC 同款空体 POST 连发 3 次均返回 `http://192.168.3.57:58640/#token=…`（第 1 次冷启动、后 2 次日志确认复用同端口同实例），新实例 `/proc/<pid>/cwd` 确认为 `/home/dkc/projects`；固件侧无需改动（DC 按钮 JS 与 CORS 逻辑不变）。

## 2026-08-18 (1)

- fix(web-ui): DD 驾驶页输入源切换器「手柄/陀螺仪」永远灰色不可选——连接/支持检测被 `enabled` 门控形成先有鸡还是先有蛋的死锁
  - 根因：`InputSourceSelector` 中手柄项需 `gamepadConnected`、陀螺仪项需 `permissionState !== 'unsupported'` 才可点，但 `DrivePage` 传入的 `useGamepadDrive({ enabled: inputSource === 'gamepad' })` 与 `useGyroDrive({ enabled: inputSource === 'gyro' })` 都在 `!enabled` 时直接 return——未选中该输入源时检测逻辑根本不运行，状态停在初始值（`connected=false` / `permissionState='unsupported'`），按钮永远灰着点不了，形成死锁。
  - `web_ui/frontend/src/hooks/useGamepadDrive.ts`：`gamepadconnected`/`gamepaddisconnected` 监听拆为独立 effect，组件挂载即注册（不受 `enabled` 门控），选中手柄前插手柄即可点亮可选项；控制轮询 RAF 循环仍只在 `enabled` 时运行。
  - `web_ui/frontend/src/hooks/useGyroDrive.ts`：新增挂载即执行的支持性检测 effect（不受 `enabled` 门控）：无 `DeviceOrientationEvent` → `unsupported`；存在 `requestPermission`（iOS 13+）→ `prompt`；其余（Android/桌面）→ `granted`。原 `enabled` 门控的 orientation 监听 + RAF 循环不变。
  - 测试同步：新增 `web_ui/frontend/src/hooks/useGamepadDrive.test.tsx`（2 项：未 enabled 时连接检测仍运行、全部断开后复位）、`useGyroDrive.test.tsx`（3 项：非 iOS 挂载即 granted、iOS 初始 prompt、不支持时 unsupported）。前端 vitest 全量 20 文件 95 项通过，`tsc -b --noEmit` 通过。
  - 注：本次改动在 `Tony-fix-input-source-disabled` 功能分支上完成并按分支流程提交、PR 合入 `Tony`。

## 2026-08-17 (17)

- fix(launcher): Drifter Console 恢复 0 号置顶（#164 用户后续指示，撤销同日 (15) 条目的 DC 挪位）
  - `donkeycar/launcher/server.py`：menuItems 恢复 0 号 Drifter Console（`favorite: true`，置顶），DeepSeek Harness 保持 12 号（常用），编号回到 0-12；`selectItem` 恢复 `no===0 → openDrifterConsole()` 分支，删除 13 号分支；键盘恢复 0 键直达（`key==='0' → selectItem(0)`），两位输入只保留 10/11/12（按 1 后 0/1/2），删除 1+3 组合；i18n `help.keyNumbers` 改回「数字键 0-12」（zh/en + HTML data-i18n）。
  - 测试：`tests/` 全量 202 passed 无回归（菜单 HTML 无针对编号的断言，无需改测试）。

## 2026-08-17 (16)

- fix(terminal): 上位机终端页 WebSocket 连接加 10s 超时，连接卡死不再无限停在「正在连接上位机终端…」（#101，配合 Firmware v1.8.6 DC 侧探测超时）
  - `donkeycar/launcher/terminal_static/terminal.html` `connect()`：新增 `connectTimer` 10 秒定时器，超时时若 `ws.readyState===WebSocket.CONNECTING` 则清掉 `onclose`、主动 `ws.close()`，并 `showOverlay(t('failed')+' · '+t('reconnect'))` 提示连接失败可点击重连；`ws.onopen` 首行 `clearTimeout(connectTimer)` 取消定时器；`ws.onclose` 同样先 `clearTimeout` 再提示「连接丢失 · 新会话」。
  - 文案复用原 T 词典已有的 `failed` / `reconnect` 词条，中英文均无需新增。
  - 测试同步：`tests/test_launcher_terminal.py` 更新 `onclose` 断言为含 `clearTimeout` 版本；新增 `test_terminal_page_has_connect_timeout()` 断言 connectTimer/CONNECTING/ws.close/showOverlay 及中英文案存在。pytest `tests/test_launcher_terminal.py` 4 项、`donkeycar/tests/test_launcher_terminal.py`+`tests/test_launcher_menu_actions.py` 56 项全部通过。

## 2026-08-17 (15)

- feat(launcher): 启动器菜单新增「DeepSeek Harness」12 号项（常用），点击拉起/复用 `dsh web` 并跳转；Drifter Console 挪至 kimi 右侧 13 号（Issue #164）
  - `donkeycar/launcher/dsh_web.py`（新文件）：`launch_dsh_web(cwd, timeout_s=60)` 启动/复用 DeepSeek Harness web。dsh CLI 拒绝 `--host 0.0.0.0`（安全限制），用 `--patch` 临时层覆盖 webserver 配置（`host: 0.0.0.0` + `port: !!js ctx.webStartup.port ?? 3080`，port 不能省否则配置校验报缺值）实现局域网可达；`--port 0` 由 OS 分配空闲端口避免与默认 3080 冲突；`--trusted-host <本机局域网 IP>` 放行 dsh `/api` 的浏览器信任栅栏（裸 host 匹配任意端口）。就绪 banner 一行（`dsh web: http://127.0.0.1:<port> (LAN: …)`）抓 URL 后改写为局域网 IP（复用 kimi_web 的 `_lan_url`，issue #125 同款）；复用路径靠本模块 `_SPAWNED` 登记 + GET / 探测（dsh 无实例登记文件），死进程/僵死端口自动剔除后冷启动。`_resolve_dsh_binary` 先 PATH 后当前 Python 解释器同目录（systemd 干净 PATH 回退）。
  - `donkeycar/launcher/server.py`：do_POST 新增 `/api/launch/dsh` 路由与 `_handle_launch_dsh`（可选 JSON body `cwd`，非法 cwd 直接报错不回退，响应带 `_KIMI_WEB_CORS_HEADERS` 供 DC 跨域）；menuItems 重排为 1-13——1-11 不变，新增 12 号 DeepSeek Harness（`favorite: true`），DC 从 0 号置顶改 13 号（kimi 右侧）；`selectItem` 新增 12→`launchDshWeb()`、13→`openDrifterConsole()`，删除 no===0 分支；键盘两位输入扩展支持 12/13（按 1 后 400ms 内按 2/3），删除 key==='0' 分支；前端新增 `launchDshWeb()`（POST `/api/launch/dsh`，cwd 固定 `/home/dkc/projects`，成功跳转 `data.url`）；i18n `help.keyNumbers` 改「数字键 1-13」（zh/en + HTML data-i18n），新增 `overlay.startingDshWeb`（zh/en）。
  - 测试同步：新增 `tests/test_launcher_dsh_web.py` 21 项——patch 文件内容、复用不起子进程、冷启动抓 URL 且改写 LAN IP、命令行含 `--patch`/`--port 0`/`--trusted-host`、无局域网 IP 省略 trusted-host、cwd 透传、cwd 非法、binary 缺失、超时杀进程、提前退出报现场、`_SPAWNED` 死条目/僵死探测剔除、端点 200/400/500 与 CORS 头、cwd 透传；`tests/` 全量 201 passed 无回归。

## 2026-08-17 (14)

- fix(web-ui): DD 语言/主题切换按钮字体逐值对齐 DC/D——三页面按钮完全一致（#92 四轮返工：字体差异收口）
  - 根因（两处）：其一，D 页面（本机 8090）launcher 为改版前启动的旧进程，内存仍是旧 zinc 配色（#27272a），仓库源码已正确，重启进程即恢复，无需改码；其二，DD 根布局 `div.font-sans` 被主题 css 的 `.font-sans` 规则重映射为 `system-ui` 前置栈，语言/主题按钮经 preflight `font:inherit` 继承该栈，与 D/DC 显式锁定的 `:root` 栈（`-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans",…,"Apple Color Emoji","Segoe UI Emoji"`）不同，用户实测字体不一致。
  - `web_ui/frontend/src/themes/theme-mus4.css` / `theme-light.css`：`.theme-switcher-btn, .language-switcher-btn` 皮肤规则追加字体锁定——`:root` 完整字体栈 + `font-synthesis:none;text-rendering:optimizeLegibility;-webkit-font-smoothing:antialiased;-moz-osx-font-smoothing:grayscale` + `font-size:12px;font-weight:600`（主题按钮原为 16px/400，一并统一为 12px/600）。
  - 验证：Playwright 三页面实测（D=127.0.0.1:8090、DD=dev 服务器、DC=车 192.168.3.46 v1.8.5）深浅两主题语言按钮 10 项计算样式（背景/边框/内圈/字色/字体栈/字号/字重/宽/高/圆角）D vs DC、DD vs DC 全部 IDENTICAL；vitest 14 项、pytest 全量 183 项、`npm run build` 通过。Firmware 侧无改动，车上 v1.8.5 即最新，无需 OTA。


## 2026-08-17 (13)

- feat(web-ui): 补齐 DD 中文翻译——`common`、`arena`、`driveviz` 三个 i18n 命名空间的 zh 词条全部翻译为中文，顶部导航栏按要求保持英文不译
  - `web_ui/frontend/src/i18n/messages/common.ts`：zh 从"镜像当前中英混合 UI"改为完整中文——App shell（出错了/刷新 Tub 失败/错误前缀/加载中）、ConfigLoader（配置加载器标题、选择车辆目录、浏览、加载、配置已加载、未加载配置、各类加载失败、路径占位与 aria）、FileBrowserModal（选择目录、返回、未找到目录、取消、选择当前目录）、SidePanel（加载器/连接器）、GitHubLink（`DonkeyDrift GitHub 仓库`）。顶部导航五项（Tub Manager/Trainer/Drive/Pilot Arena/Car Connector）按用户要求保持英文。
  - `web_ui/frontend/src/i18n/messages/arena.ts`（Pilot Arena）：zh 补译——User/Pilot 标签（用户/Pilot）、Angle/Throttle（角度/油门）、Brightness/Blur（亮度/模糊）、Pre/Post Transformations（前置/后置变换）、Tub Plot（Tub 曲线图）、Record index（记录索引）；`configLabel`/`recordsLabel`/plot 数据集名（user angle 等）等技术术语保留原文。
  - `web_ui/frontend/src/i18n/messages/driveviz.ts`（Drive 可视化）：zh 补译——Connecting/Disconnected（连接中/已断开）、Camera feed（摄像头画面）、12 条遥测曲线名（油门/转向/陀螺仪 X/Y/Z/加速度 X/Y/Z/RC 转向/RC 油门/Pilot 角度/Pilot 油门）。
  - en 词条与组件代码均未改动。
  - 测试同步：`TelemetryChart.test.tsx` 数据集断言（dataset testid、waitForDataset、复选框标签）改用中文曲线名；`VideoStream.test.tsx` alt/aria 断言改 `摄像头画面`/`WebRTC 摄像头画面`；`GitHubLink.test.tsx` 链接名断言改 `DonkeyDrift GitHub 仓库`。前端 vitest 全量 18 文件 90 项通过，`tsc -b` 与 `npm run build` 通过。
  - 注：本次改动在 `Tony-complete-zh-translations` 功能分支上完成并按分支流程提交、PR 合入 `Tony`。

## 2026-08-17 (12)

- style(web_ui/trainer): 已训练模型删除按钮改为红色（#148 后续）
  - `web_ui/frontend/src/components/trainer/ModelsList.tsx`：模型行删除按钮配色从 `text-zinc-500 hover:text-red-400` 改为常红 `text-red-400 hover:text-red-300`，与删除语义一致、更醒目。
  - 测试：`npm run build`（tsc -b + vite build）通过。

## 2026-08-17 (11)

- fix(launcher): 上位机终端 WebSocket 增加服务端心跳保活与空闲超时判死，长时间空闲不再悄悄断连丢会话（#151）
  - 根因：`donkeycar/launcher/terminal.py` 的 WebSocket ↔ PTY 桥无任何 keepalive——只在收到客户端 PING 时回 PONG，从不主动发 PING；长时间无数据的空闲连接被 NAT 表项老化/浏览器回收悄悄断开，而协议规定断连即杀 PTY 子进程，原 shell 会话连同现场全部丢失。
  - `donkeycar/launcher/terminal.py`：新增 `_heartbeat_loop` 心跳线程（`terminal-ws-heartbeat`，随 `handle_terminal_ws` 每连接一条）——每 `_PING_INTERVAL=25s` 向客户端发 WebSocket PING 帧（浏览器协议层自动回 PONG，无需前端配合，周期性帧同时刷新 NAT 表项）；主读循环每收到一帧刷新 `last_rx`，超过 `_PONG_TIMEOUT=60s` 无任何客户端帧则置 `writer.closed` 并 `shutdown(SHUT_RDWR)` 唤醒阻塞的主读循环，走原有 finally 清理 PTY 会话；连接结束时 `stop_hb` 事件退出心跳线程。模块 docstring 帧协议说明同步补心跳帧与保活语义。
  - `donkeycar/launcher/terminal_static/terminal.html`：断连 overlay 从「连接已断开 · 点击重连」改为明确提示现场丢失——新增 `lost`/`newSession` 双语文案（zh：「连接已断开 · 终端会话已丢失 · 点击重连（将开启新会话）」；en 同义），`ws.onclose` 改用新文案；shell 正常 exit 的 overlay 维持原文案。
  - 测试同步：`donkeycar/tests/test_launcher_terminal.py` 新增 2 项端到端用例（`_open_terminal_ws` 握手辅助 + 缩短心跳参数后断言收到服务端 PING、空闲超时后服务端主动断开读到 EOF）；`tests/test_launcher_terminal.py` 新增断连 overlay 会话丢失文案静态断言 1 项。相关测试 22 项全部通过。

## 2026-08-17 (10)

- feat(web_ui/trainer): 已训练模型列表每行最右侧新增删除按钮（Issue #148）
  - `web_ui/frontend/src/components/trainer/ModelsList.tsx`：模型行操作按钮区（Copy 按钮之后）新增 Trash2 图标按钮，样式与现有按钮一致（`p-1 text-zinc-500 hover:text-red-400 transition-colors`），点击 `e.stopPropagation()` 后 `setConfirmDelete(m)` 打开已有删除确认弹窗；lucide-react 导入补 `Trash2`。删除链路此前已完整实现（`deleteModel` API、`deleting`/`confirmDelete` state、`handleDelete`、确认弹窗及中英文 i18n 文案），本次仅补缺失的触发入口。
  - 测试：`npm run build`（tsc -b + vite build）通过；vitest 全量 89/90 通过，唯一失败的 `TubNavigator.test.tsx` 为并行会话在制修改（stash 本改动后复测同样失败），与本改动无关。

## 2026-08-17 (9)

- feat(web-ui): 完成 Tub Manager（TM）页面中文翻译——`tubnav` 与 `tubeditor` 两个 i18n 命名空间的 zh 词条全部翻译为中文（#157）
  - `web_ui/frontend/src/i18n/messages/tubnav.ts`（TubNavigator + TubLoader + SimulatorConfig）：zh 从"镜像当前中英混合 UI"改为完整中文——导航器标题/副标题、未加载记录、转向/油门、时间轴、拖动中、索引标签、无图像/图像加载失败、首条/上一条/下一条/末条及 aria、播放/停止及 aria、循环/单次播放模式 aria、刷新 aria（`刷新 Tub 记录`）；TubLoader 标题/副标题/路径占位/输入框 aria/浏览/加载/请先加载配置/加载成功/未加载 Tub/选择目录/两类加载失败；SimulatorConfig 的 simHost/simMode/discover/save 四个 aria 与 `notAvailable`（`无`）。文件头注释同步改为"zh 为完整中文翻译"。
  - `web_ui/frontend/src/i18n/messages/tubeditor.ts`（TubEditor）：zh 同上改完整中文——标题/副标题、实时更新、空图表占位/空态、开始/结束索引 aria 与占位、`至`、删除中…/删除、恢复中…/恢复、缩放标签、tooltip 帧/转向/油门、数据集名 转向/油门、六条英文错误提示（范围内无记录/删除失败/恢复失败/范围无效/无可用记录/无有效记录）。文件头注释同步更新。
  - en 词条与组件代码均未改动。
  - 测试同步：`web_ui/frontend/src/components/TubNavigator.test.tsx:39` 刷新按钮定位串从 `Refresh tub records` 改为新 zh aria `刷新 Tub 记录`；前端 vitest 全量 18 文件 90 项通过。

## 2026-08-17 (8)
- style(web_ui/launcher): 三页面语言按钮配色统一为 DC/D 主题按钮（深浅切换）样式（#92 后续统一，与 Firmware v1.8.5 同批）
  - `donkeycar/launcher/server.py`（D 启动页）：`.langBtn` 基类（语言 `#langBtn` 与主题 `#themeBtn` 共用）从 DD 原生 zinc 配色（#27272a/#3f3f46/#d4d4d8，浅色 zinc-100/200/500/900）改为主题按钮配色——深色 `background:#111820;border:1px solid #344154;box-shadow:inset 0 0 0 1px #2b3441;color:#b9c5d3`、hover `#e8edf2`；浅色 `background:#f4f6f9;border-color:#ccd5df;box-shadow:inset 0 0 0 1px #d5dce4;color:#3f4f63`、hover `#1a2330`；32×32 圆形、DD 字体栈、字号/字重不变；`#themeBtn` 的 ID 颜色覆盖与基类重合（保留仅承载布局与图标尺寸），浅色段同步换值。
  - `web_ui/frontend/src/components/LanguageSwitcher.tsx`（DD）：按钮加皮肤类 `language-switcher-btn`；`web_ui/frontend/src/themes/theme-mus4.css` / `theme-light.css` 末尾新增皮肤规则（与并行主题按钮分支同款模式）——深色 #111820/#344154/#2b3441 内圈/#b9c5d3、hover #e8edf2；浅色 #f4f6f9/#ccd5df/#d5dce4 内圈/#3f4f63、hover #1a2330；`outline:none` 抵消 `.bg-zinc-800` 通用 inset 描边，保证 border+内圈双层视觉与 DC/D 一致。
  - 测试：pytest 全量 182 项通过（`.langBtn` 无精确串断言）；vitest `LanguageSwitcher.test.tsx` 6 项通过（不锁类名）；`npm run build` 通过。D/DD 页面主机（192.168.3.41:8090）本轮不在线，D/DD 侧按源码逐值对齐 + DD 构建验证，最终视觉由用户验收。
## 2026-08-17 (7)

- style(web-ui): DD 主题切换按钮显式复刻 DC/D 渲染值，三页面（DC/D/DD）主题按钮逐值一模一样（#140 后续统一收口）
  - `web_ui/frontend/src/components/ThemeSwitcher.tsx`：按钮追加 `theme-switcher-btn` 钩子类，渲染值不再依赖主题 css 对 Tailwind zinc 类的重映射。
  - `web_ui/frontend/src/themes/theme-mus4.css` / `theme-light.css`：新增 `.theme-switcher-btn` 显式规则并置于文件末尾——深色 `outline:none;background:#111820;border-color:#344154;box-shadow:inset 0 0 0 1px #2b3441;color:#b9c5d3`、hover `#e8edf2`；浅色 `#f4f6f9/#ccd5df/#d5dce4/#3f4f63`、hover `#1a2330`。修复要点：ThemeSwitcher 是 `<button>`，此前不匹配主题 css 的 `div.rounded-full.bg-zinc-800.border` 胶囊规则，漏吃到通用 `.bg-zinc-800` 的 `outline:1px solid` 压边描边而非 DC/D 的 border+inset 内圈双层视觉；显式规则同时压过该 outline，与 DC/D 完全一致（DC：Firmware v1.8.4 `.themeButton`；D：launcher `#themeBtn`，本仓 (6) 条目）。图标不变（lucide Moon/Sun 16px、stroke 2、currentColor，深色显月亮/浅色显太阳）。
  - 测试：前端 vitest 全量 90 项通过、`tsc -b` 通过、`npm run build` 通过，构建产物 dist/assets/index-*.css 中 `.theme-switcher-btn` 规则逐值核实与 DC/D 一致。语言按钮不受影响（未动 LanguageSwitcher）。

## 2026-08-17 (6)

- style(launcher): D 启动页主题按钮皮肤与 DD 渲染值逐值统一——三处（DC/D/DD）深浅切换按钮一模一样（#140 后续统一，与 Firmware v1.8.4 同批）
  - `donkeycar/launcher/server.py`：`#themeBtn` 此前复用 `.langBtn` 基类（同批 #149 语言按钮改版后基类变为 DD 原生 zinc 值 #27272a/#3f3f46），主题按钮与 DD 实际渲染脱钩；现改用 ID 覆盖独立锁定 DD 主题按钮渲染值（已核实 DD 构建产物：深色 `theme-mus4` 将 `bg-zinc-800/border-zinc-700/text-zinc-300` 重映射为 #111820/#344154/#b9c5d3，浅色 `theme-light` 为 #f4f6f9/#ccd5df/#3f4f63）：深色 `background:#111820;border-color:#344154;box-shadow:inset 0 0 0 1px #2b3441;color:#b9c5d3`、hover `#e8edf2`；浅色 `background:#f4f6f9;border-color:#ccd5df;box-shadow:inset 0 0 0 1px #d5dce4;color:#3f4f63`、hover `#1a2330`；图标 16px lucide Moon/Sun、深色显月亮/浅色显太阳不变。语言按钮 `.langBtn` 本批不动。
  - 测试同步：`tests/test_launcher_theme_single_button.py` 新增深/浅两套皮肤逐值断言（8 条精确串），pytest 全量 173 项通过。

## 2026-08-17 (5)

- style(launcher): 语言/主题按钮字体逐值复刻 DD（#92 返工：字体栈补齐）
  - `donkeycar/launcher/server.py`：`.langBtn`（语言 `#langBtn` 与主题 `#themeBtn` 共用）补 DD `web_ui/frontend/src/index.css` :root 完整字体栈（`-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans",Helvetica,Arial,sans-serif,"Apple Color Emoji","Segoe UI Emoji"`）及 `font-synthesis:none;text-rendering:optimizeLegibility;-webkit-font-smoothing:antialiased;-moz-osx-font-smoothing:grayscale`，按钮渲染字体与 DD 完全一致，不再继承页面级 `system-ui,sans-serif`（用户实测指出 D 按钮字体与 DD 不同）。
  - 测试：launcher 相关 42 项通过（无 `.langBtn` 精确串断言，仅 docstring 提及）；D 启动页设备（192.168.3.41:8090）本轮不在线，按源码逐值对齐，最终视觉由用户验收。

## 2026-08-17 (4)

- fix(launcher): `donkey web` 默认以生产模式启动 Web UI，顶部导航切换从 ~500ms 降到 ~50ms（#135 二轮修复）
  - 根因：`donkey web` 此前始终用 `npm run dev` 起 Vite dev 服务器给最终用户，dev 模式跑未优化代码 + React dev 运行时，实测顶部导航切换 400-550ms（Playwright + CPU profile 证实热点在 chart.js option 解析，为生产构建的 10 倍）；首轮修复（commit 30012564，loadedTubPath 守卫）的前端优化仍在但无法抵消 dev 模式开销，issue 被重开。生产构建由后端直接托管 dist 后实测同一 tub 仅 43-63ms（10k 记录大 tub 同样 43-77ms）。
  - `donkeycar/management/base.py`：
    - `_launch_web_ui` 重写为默认生产模式——新增 `_frontend_needs_build()`（dist/index.html 缺失或 src/public/配置文件比 dist 新则需重建），需要时先 `npm run build`，随后 uvicorn 不带 `--reload` 单进程同时托管 API 与 dist 静态文件（`frontend_port = backend_port`、`frontend_proc = None`）。
    - 新增 `--dev` 参数（Web 与 Drive 命令）：显式传入时走原有逻辑（Vite dev 服务器 + uvicorn `--reload`），供前端开发使用；端口选择逻辑同步调整为仅 dev 模式下独立选 frontend_port。
    - `run()` 的 supervise 进程列表过滤 `None` 前端进程；Drive 命令同步加 `--dev` 防止 `args.dev` AttributeError。
    - `donkeycar/launcher/server.py` 无需改动：实例登记读 `~/.donkeycar/webui.json`，生产模式下登记的 frontend_port 即 backend_port，`/` 探测依然成立。
  - 验证：新增 `tests/test_web_production_mode.py` 9 项（默认生产模式 build→单进程/无 --reload/frontend_port==backend_port、dist 新鲜跳过 build、build 失败 SystemExit、--dev 起 Vite、`_frontend_needs_build` 4 例、`--dev` 默认 False）；pytest 全量 182 项通过、前端 vitest 全量 90 项通过；端到端实测（8020 端口直接调 `_launch_web_ui`）：SPA 与 API 同端口正常服务、无前端子进程。用户需重启现有 Web UI 实例后生效。

## 2026-08-17 (3)

- fix(web-ui): Tub Library（录制视频库）Pin 按钮与删除按钮间距过大，收拢为右侧相邻按钮组（#131 迭代）
  - `web_ui/frontend/src/components/TubLibrary.tsx`：列表行原为 `justify-between` 三段布局，中间文本块与 Pin、删除图标分列两端之间，导致 Pin 悬在行中部、与垃圾桶距离过远；现将 Pin 与删除两个 `<span>` 包进同一 `flex items-center gap-1 shrink-0` 容器，两图标固定相邻、整体靠右，行内文本仍占左侧剩余空间。
  - 测试：前端 vitest 全量 90 项通过、`npm run build` 通过（TubLibrary 置顶/删除既有用例不受影响）。

## 2026-08-17 (2)

- style(launcher): 三页面（DC/D/DD）语言切换按钮样式统一为 DD 原生样式（#92 后续统一，与 Firmware 侧同批）
  - `donkeycar/launcher/server.py`：`.langBtn` 从主题重映射值（#111820 底、#344154 边框、1px #2b3441 内描边、#c3cbd6 字色、13px、hover #e8edf2、active 高亮态）改为逐值复刻 DD `LanguageSwitcher` 原生渲染——32×32 圆形、#27272a 底、1px #3f3f46 边框、12px/600、#d4d4d8 字色、hover #f4f4f5，无内描边/active 态；JS `applyLanguage` 移除 `classList.toggle('active',…)`；浅色覆盖改用同族 zinc 值（底 #f4f4f5、边框 #d4d4d8、字色 #52525b、hover #18181b）。`.langBtn` 同时被 `#themeBtn` 主题按钮复用，主题按钮样式随之统一；样式块注释同步更新为 DD 原生值说明。
  - 测试同步：launcher 相关 42 项通过（`test_launcher_language_autodetect.py`/`test_launcher_menu_actions.py`/`test_launcher_theme_single_button.py`，后两者仅 docstring 提及 `.langBtn` 无样式断言）。

## 2026-08-17 (1)

- feat(web-ui,launcher): 深浅主题切换改为静音式单按钮，单击深/浅互切，默认跟随浏览器深浅（#140）
  - `web_ui/frontend/src/components/ThemeSwitcher.tsx`：从"浅色/跟随系统/深色"三段式分段控件改为静音式单图标按钮（与 #139 语言切换同形态：32×32 圆形胶囊）——图标反映当前生效主题（深色显月亮、浅色显太阳，lucide `Moon`/`Sun`），单击在深↔浅之间互切；默认跟随浏览器 `prefers-color-scheme` 与 localStorage 持久化（沿用键 `donkeydrifter.ui.theme`）由 `src/lib/theme.ts` 已有实现承担，未手动单击前不写入存储、实时跟随浏览器切换，手动单击后持久化显式选择且不再跟随；`aria-label` 提示切换目标主题。
  - `web_ui/frontend/src/components/ThemeSwitcher.test.tsx`：测试重写为单按钮断言 8 例——月亮/太阳图标与 aria-label 反映当前主题、单击切浅色并持久化、双击回深色、默认跟随系统深浅实时变化（跟随期间不写存储）、手动单击后不再跟随系统、挂载恢复持久化皮肤、非法存储值回退跟随系统。
  - `donkeycar/launcher/server.py`（D 启动页 :8090）：移除 `#themeTabs` 浅色/跟随系统/深色三态菜单及 `renderThemeTabs`、`theme.light/auto/dark` 双语文案，改为 `#themeBtn` 静音式单图标按钮（复用 `.langBtn` 圆形样式，内联 lucide 太阳/月亮 SVG 按 `html[data-theme]` 显隐），单击 `toggleTheme()` 按当前生效主题取反并经 `setTheme` 持久化；`renderThemeBtn()` 同步更新 aria-label/title 为切换目标主题（新增 `theme.toggleLight/toggleDark` 双语文案）；首屏防闪烁与 'system' 态跟随浏览器逻辑不变。
  - 测试：前端 vitest 全量 90 项通过、`tsc -b` 通过；新增 `tests/test_launcher_theme_single_button.py` 源码断言 3 例（单按钮入口与三态移除、toggle 深浅互切与持久化、默认跟随浏览器/手动后不跟随），pytest 全量 173 项通过。

## 2026-08-16 (19)

- feat(web-ui,launcher): 语言切换改为静音式单按钮，默认跟随浏览器语言（#139）
  - `web_ui/frontend/src/components/LanguageSwitcher.tsx`：从中文/English 两段式 pill 控件改为单图标按钮——显示当前语言（中文显示"中"、英文显示"EN"），单击在中/英之间切换；`aria-pressed` 反映当前是否中文、`aria-label` 提示切换目标语言；跟随浏览器语言与 localStorage 持久化逻辑由 i18n Provider 已有实现，无需改动。
  - `web_ui/frontend/src/components/LanguageSwitcher.test.tsx`：测试同步更新为单按钮断言（按钮文字、aria-pressed、单击切换、双击回切、持久化、浏览器语言跟随），6 项通过。
  - `donkeycar/launcher/server.py`（D 启动页 :8090）：移除桌面端 `langTabs` 分段式语言切换和移动端 `langFab`+`langMenu` 弹出菜单，统一改为 `#langBtn` 单按钮——显示"中"/"EN"，单击调 `toggleLanguage()` 切换；新增 `.langBtn` CSS（深色/浅色变体）、移除 `.langTabs`/`.langFab`/`.langMenu` 全部相关 CSS 与 JS（`toggleLanguageMenu`/`closeLanguageMenu`）；`applyLanguage()` 中更新按钮文字与 active 状态；跟随浏览器语言与 localStorage 持久化逻辑不变。
  - DD 前端 `npm run build` 通过、`npm test` 93 项通过；D 启动页 `pytest tests/test_launcher_language_autodetect.py` 2 项 + `tests/test_launcher_menu_actions.py` 37 项通过。

## 2026-08-16 (18)

- feat(web-ui): Pilot Arena 自动扫描模型，唯一模型时自动选中并加载预测（#136）
  - `web_ui/frontend/src/pages/PilotArenaPage.tsx`：
    - 新增 `autoScanDoneRef`/`autoLoadDoneRef` 两个 ref 跟踪每个 viewer 的自动扫描/自动加载状态。
    - 新增 useEffect：当 `hasRecords` 且 `configPath` 可用时，自动为每个未扫描过的 viewer 调用 `refreshModels`（即自动执行"扫描模型"），无需手动点击。
    - 新增 useEffect：扫描结果只有一个模型时（`models.length === 1`），自动调用 `loadViewer`（即自动执行"加载并预测"），画面上出现预测转向线。
    - 多个模型时只自动扫描填充列表，不自动选择/加载，保留现有手动流程。
    - `unloadViewer` 中同步清理 `autoScanDoneRef`/`autoLoadDoneRef`，移除 viewer 后重建不会残留状态。
  - 前端 `npm run build` 通过。

## 2026-08-16 (17)

- feat(web-ui): 完成 Trainer 页面中文翻译（#137）
  - `web_ui/frontend/src/i18n/messages/trainer.ts`：全部 zh 词条（约 65 条）从英文原文翻译为中文，包括标题、标签页、配置项、日志、状态、删除确认弹窗等；带插值参数的词条（`{name}`/`{count}`/`{path}`/`{loss}`/`{message}`）占位符保持不变；状态标签译为 待开始/运行中/已完成/失败/已停止。
  - 文件头注释更新：原"zh values mirror the current UI strings verbatim"已失效，改为说明 zh 为完整中文翻译。
  - en 词条保持不变。前端 `npm run build` 通过。

## 2026-08-16 (16)

- feat(web-ui): DD 顶部导航标签顺序调整为 Drive → TM → Trainer → PA → CC（#138）
  - `web_ui/frontend/src/components/Layout.tsx`：`navItems` 数组重新排序为 Drive（`/drive`）→ Tub Manager（`/`）→ Trainer（`/trainer`）→ Pilot Arena（`/pilot`）→ Car Connector（`/connector`），桌面导航与手机汉堡菜单共用该数组同步生效；路由路径不变，仅改显示顺序。
  - 前端 `npm run build` 通过。

## 2026-08-16 (15)

- feat(launcher): D 页（launcher 菜单）1-5、7-10 号菜单项全部接线，点按不再弹"未实现"，与 TUI 各命令行为对齐（#126）
  - `donkeycar/launcher/server.py` 后端新增（对齐 `donkeycar/management/tui.py` 各 Command，不 import tui 依赖链，按需精简实现）：
    - 菜单 1 `_create_car`：`donkey createcar --path ~/projects/<folder>`，项目名白名单 `^[A-Za-z0-9_\-]+$`（400）、目录已存在不覆盖（409）、成功后切换当前项目并持久化 `last_project_path`（写 `~/.donkeyrc`，失败静默不阻塞）。
    - 菜单 2 `_open_project` + `_find_valid_projects_local`：只允许打开 `~/projects` 下一层的有效项目（manage.py+myconfig.py），越界或无效一律 400。
    - 菜单 3 `_clear_data`：data 不存在/为空返回 skipped；可选 zip 备份到 `data_backups/data_backup_<ts>.zip`；清空走"先 move 到 `.data_trash_<ts>` 再 rmtree"，任一步失败自动回滚（对齐 TUI trash 逻辑）。
    - 菜单 4 `_backup_data`：tar.gz 备份到 `<project>/data_cache/data-<yymmdd>-<NNN>.tar.gz`（arcname 相对路径不带 `data/` 前缀，序号当日递增）；磁盘剩余 < 数据体积×1.1+1MB 时拒绝（507），失败清理半成品。
    - 菜单 5 `_restore_data` + `_list_backups`：备份名白名单 `^data-\d{6}-\d{3}\.tar\.gz$`（防穿越）、损坏归档校验（500）、解压前磁盘检查、现有 data 先移 trash 失败回滚；`_is_safe_member_local` 拒绝绝对路径/`..` 穿越；兼容 `tar czf x.tar.gz data/` 带前缀归档（全成员 data/ 前缀则解到上级目录）。与 TUI 恢复的已知差异：不做 DataMigrator 嵌套数据整理（flatten_nested_data，依赖链重），按原样恢复。
    - 菜单 7 `_launch_web_ui`：与 #127 实例登记打通——`find_live_instance()` 存活直接复用返回 URL；否则默认端口 8000/5188 新起 `donkey web`（捆绑 web_ui --path），PID 写入登记文件供 Drive 链路清理复用。
    - 菜单 8/9/10 终端命令下发（前端经 terminal `?cmd=` 执行，后端提供支撑端点）：`GET /api/train/next-model` 扫 `<project>/models/pilot_<数字>` 取 max+1 供菜单 9 拼 `donkey train --tub ./data --model ./models/pilot_N --type linear`；菜单 8 为 `cd '<project>' && donkey ui`，菜单 10 为 `python -m donkeycar.management.train_online`。
    - 新路由：GET `/api/projects`、`/api/data/backups`、`/api/train/next-model`；POST `/api/launch/web`、`/api/createcar`、`/api/projects/open`、`/api/data/clear|backup|restore`；`LauncherHandler._read_json_body()` 统一 JSON 请求体解析（坏 JSON 400）。
  - `donkeycar/launcher/server.py` 前端（MENU_HTML）：
    - `selectItem` 全 12 项分发接线（1→createCar、2→openProject、3→clearData、4→backupData、5→restoreData、7→launchWebUI、8→launchDonkeyUI、9→launchTrainLocal、10→launchTrainOnline），删除 `overlay.notImplemented` 分支（I18N 键保留作无害兜底）。
    - 新增 I18N zh/en 键：`overlay.startingWeb/working/done`、`menu.createcar.prompt/exists`、`menu.open.prompt/none`、`menu.clear.confirm/confirmNoBackup`、`menu.train.openTerminal`、`menu.donkeyui.openTerminal`。
    - 交互：createCar prompt 项目名+已存在探测询问覆盖；openProject 列表编号选择；clearData 两次确认（含"不备份继续"分支）；restoreData 备份列表选择+确认；launchWebUI 复刻 Drive 的 30×1s 就绪轮询后跳转；8/9/10 经 `window.open('/terminal?cmd='+encodeURIComponent(cmd))` 下发。
  - `donkeycar/launcher/terminal_static/terminal.html`：支持 `?cmd=` 查询参数（decodeURIComponent + `+`→空格），WebSocket hello 之后自动发送并回显该命令一次，用于菜单 8/9/10 的终端命令自动执行。
  - 测试：新增 `tests/test_launcher_menu_actions.py` 37 项——`_launch_web_ui`（复用/新起/PID 登记/缺 donkey 二进制）、`_create_car`（非法名/已存在 409/成功切换项目/命令行与 TUI 一致/失败带 stderr）、`_open_project`（越界/无效/成功）、数据往返（backup→clear→restore 文件回来）、restore 穿越名/损坏归档/data 前缀归档、`_next_train_model` 递增、HTTP 端点（内存 ThreadingHTTPServer 全路由）、前端静态断言（接线函数、I18N 键、terminal.html autoCmd）；fixture 统一打桩 `_save_last_project_path_local` 防止测试写真实 `~/.donkeyrc`。全量 `pytest tests/` 136 项通过。
  - 涉及文件：`donkeycar/launcher/server.py`、`donkeycar/launcher/terminal_static/terminal.html`、`tests/test_launcher_menu_actions.py`（新增）

- feat(web-ui): 录制视频库支持 Pin 置顶（#131 迭代）
  - `web_ui/frontend/src/components/TubLibrary.tsx`：每条录制项右侧（删除图标左边）新增 Pin 按钮（lucide `Pin`）——点击置顶到列表最上方，已置顶项图标填充并高亮 cyan 色，再点取消；置顶组与非置顶组内部均保持时间降序（最新在上）。
  - 置顶状态按 tubPath 存 `localStorage`（key `tubLibrary.pinned.<tubPath>`，存 session_id 数组），纯前端状态、不涉及后端 API；localStorage 不可用（隐私模式等）时置顶仅本次会话内生效，不报错。删除录制时同步从置顶集合移除该 session。
  - i18n：`tublibrary.ts` 新增 `tubLibrary.pinAria`（置顶这条录制 / Pin this recording to top）、`tubLibrary.unpinAria`（取消置顶 / Unpin this recording）。
  - 测试：`TubLibrary.test.tsx` 新增置顶用例——点击较旧录制的 Pin 后移到列表首位并写入 localStorage，取消置顶后恢复最新在前顺序；前端 `npm test` 18 文件 92 例、`npm run build` 均通过。
  - 涉及文件：`web_ui/frontend/src/components/TubLibrary.tsx`、`web_ui/frontend/src/components/TubLibrary.test.tsx`、`web_ui/frontend/src/i18n/messages/tublibrary.ts`

## 2026-08-16 (14)

- fix(complete,actuator): RC 手动驾驶时将手柄实际控制量合并进 tub 录制通道（#133）
  - 根因：固件 MANUAL 模式下车由 RC 接收机直驱，Web/手柄通道 `user/angle`、`user/throttle` 全程为 0，TubWriter 只录这两个键，导致问题 tub（11656 帧）9942 条有效记录全为 0.0、Tub Editor 曲线贴 0 轴；固件串口 T 帧上行的实际控制量已由 ArdRc 发布到 `rc/steering`、`rc/throttle`（-1..1）但未进录制通道。
  - `donkeycar/parts/actuator.py`：新增 `RcRecordMerge` part——仅 `rc/mode==0`（MANUAL）、非 park 锁定且 rc 值有效（数值、非 bool）时用 `rc/steering`、`rc/throttle` 覆盖 `user/angle`、`user/throttle` 供 TubWriter 记录；SEMI/FULL AUTO、park、`rc/mode` 未知（仿真等）时原样透传，不改变既有录制行为，避免"RC 怠速值覆盖跳 0"问题复发。
  - `donkeycar/templates/complete.py`：TubWriter 注册前接入 RcRecordMerge（与 mycar 运行实例对齐）；ARDUINO_CONTROLLER 传动链补齐 ArdRc 块（发布 `rc/steering`、`rc/throttle`、`rc/mode`、`rc/park`）。
  - 不新增 tub 字段，既有 tub manifest inputs/types 一致性断言不受影响；修复不回溯历史数据，既有全 0 tub 需重新录制；SEMI_AUTO（rc/mode==1）录制仍走旧逻辑。
  - 测试：新增 `tests/test_rc_record_merge.py` 8 项单元测试（MANUAL 合并、SEMI/FULL AUTO/park/未知模式/无效值透传、bool 拒绝、模板接线断言），全部通过；真实 donkeycar Vehicle 循环仿真验证 MANUAL 下合并、SEMI 下透传；回归 `pytest tests` 107 项通过、与改动相关套件（test_actuator/test_template/test_tubwriter/test_vehicle/test_launch）39 过 2 跳、`donkeycar/tests` 排除 test_launch 全过——完整连跑在本机及 origin/Tony 基线均于 test_provisioning 附近忙转挂起，系既有环境问题，与本次改动无关。
  - 涉及文件：`donkeycar/parts/actuator.py`、`donkeycar/templates/complete.py`、`tests/test_rc_record_merge.py`（新增）

## 2026-08-16 (13)

- feat(web-ui): Loader 多 mycar 项目时自动 Browse 上次用过的项目（#129 增强）
  - 后端 `web_ui/backend/routers/config.py`：新增 `~/.donkeycar_web_loader.json` 状态文件（命名惯例同 connector 的 `~/.donkeycar_web_connector.json`）——`POST /api/config/load` 加载成功后记录 `last_car_path`；`GET /api/config/discover_projects` 返回 `last_project`（上次项目在扫描根之外但仍含 config.py+manage.py 时一并并入 projects 供前端参考；状态文件损坏/缺失时回退 None 不报错）。
  - 前端 `web_ui/frontend/src/components/ConfigLoader.tsx`：自动发现逻辑扩展——唯一项目→自动加载；多个项目且 `last_project` 在列表中→自动加载上次项目（与 localStorage 记忆互补，跨浏览器/清缓存后仍有效）；否则回退手动 Browse。`api.ts` 的 `discoverProjects` 返回类型同步补 `last_project`。
  - fix(web-ui): 顺手修复 `handleManualLoad` 中硬编码的本机路径 `/home/dkc/projects/mycar/data` 特判——其它机器上曾持久化该 tub 路径时会被误判为“需要保留的旧 tub”，现仅按 `<path>/data` 归一化比较。
  - 测试：后端 `test_config.py` 新增 `last_project` 链路 1 项（无记录 None→load 成功记录→扫描根之外并入→损坏文件回退）；前端 `ConfigLoader.test.tsx` 扩至 6 项（新增：多项目时自动加载上次项目、上次项目不在列表回退手动）。后端全量 pytest 77 项、前端全量 vitest 86 例（16 文件）、`tsc --noEmit` 均通过。
  - 涉及文件：`web_ui/backend/routers/config.py`、`web_ui/backend/tests/test_config.py`、`web_ui/frontend/src/services/api.ts`、`web_ui/frontend/src/components/ConfigLoader.tsx`、`web_ui/frontend/src/components/ConfigLoader.test.tsx`
- feat(web-ui): 进入录制视频库后自动选中最新一条录制
  - `web_ui/frontend/src/components/TubLibrary.tsx`：`refreshSessions` 拉到列表后，若当前无选中（或选中的录制已不存在，如刚被删除）则自动选中 `sessions[0]`（API 已按最新在前排序），进入页面即可直接预览最新录制；已有有效选中时保持不变。
  - 测试：新增 `web_ui/frontend/src/components/TubLibrary.test.tsx` 2 项——加载后自动请求最新录制的记录并显示帧计数、未加载 tub 时不请求列表；前端 `npm run build` 无错误，`npm test` 18 文件 89 例通过。
  - 涉及文件：`web_ui/frontend/src/components/TubLibrary.tsx`、`web_ui/frontend/src/components/TubLibrary.test.tsx`（新增）

## 2026-08-16 (12)

- fix(web-ui,templates): 修复 Tub Navigator 播放录制视频卡顿（#128），并让 WEBCAM 接受 CAMERA_FRAMERATE 配置
  - 排查结论（issue 内已实测）：录制侧帧间隔均匀（17ms 中位、>25ms 零次）无丢帧；卡顿全部在播放侧——后端每帧全量磁盘读 + 前端帧推进与图片加载解耦导致画面冻结跳帧。
  - 后端 `web_ui/backend/routers/tub.py`（`GET /api/tub/image`）：
    - 新增按 `(mtime_ns, size)` 校验的字节级 LRU 缓存（128 MiB 预算），命中直接从内存回图不再碰磁盘；超预算淘汰最旧条目。
    - 响应加 `ETag` 与 `Cache-Control: private, max-age=86400`，支持 `If-None-Match` 304 协商；重复播放同一 tub 时浏览器 disk cache 参与命中。
    - 原先两处 `FileResponse` 路径统一收敛为缓存读取逻辑，404 分支不变。
  - 前端 `web_ui/frontend/src/components/TubNavigator.tsx`：
    - 预取窗口 10 帧 → 60 帧（PREFETCH_AHEAD，覆盖 ~1s），并用 pump 模式加并发上限（PREFETCH_CONCURRENCY=6，对齐 HTTP/1.1 同源连接数），预取完成一个补位一个，不再几十个请求挤占连接。
    - 解码位图缓存复用 #135 的 LRU 上限（`touchImageCache`，240 条、命中刷新位置、超限淘汰最旧），预取写入同一缓存，长 tub 播放不再无限吃内存。
    - FPS 角标改为统计 canvas 实际换帧率（drawImage 时按 URL 去重累计），画面冻结时角标如实下降，可自检卡顿；原先统计 rAF 回调频率（恒 ~60）的问题一并去除。
    - 绘制路径去掉多余的一层 `requestAnimationFrame` 包裹，未就绪帧的加载回调直接绘制，减少一帧延迟。
  - 附带修复 `donkeycar/templates/complete.py`、`basic.py`：`Webcam` 创建传入 `framerate=cfg.CAMERA_FRAMERATE`（原先 WEBCAM 用默认 20Hz，60fps 主循环里同一帧被重复记录约 3 次）；顺带修复 complete.py stereo 分支 `Webcam(..., iCam=...)` 传了不存在的参数（一实例化即 TypeError）改为 `camera_index=0/1`，basic.py 用 `getattr(cfg, 'CAMERA_INDEX', 0)` 兜底（cfg_basic 未定义该项）。
  - 测试：新增 `tests/test_tub_image_cache.py` 5 项（ETag/Cache-Control 头、缓存命中不读磁盘、If-None-Match 304、文件变更失效、LRU 超预算淘汰）与 `tests/test_webcam_framerate.py` 3 项（complete/basic 模板 Webcam 必传 framerate、stereo 分支不得再用 iCam）；rebase 到 #135 后发现其漏更新的 `tests/test_tub_manager_auto_refresh.py` 断言仍指向旧路由刷新逻辑（在 Tony 上即失败），同步改为断言 `loadedTubPath`/`tubRefreshToken` 新逻辑；前端 `tsc -b --noEmit` 通过、vitest 89 例（18 文件）通过、eslint 无告警、后端 `tests/` 125 项全过。
  - 涉及文件：`web_ui/backend/routers/tub.py`、`web_ui/frontend/src/components/TubNavigator.tsx`、`donkeycar/templates/complete.py`、`donkeycar/templates/basic.py`、`tests/test_tub_image_cache.py`（新增）、`tests/test_webcam_framerate.py`（新增）、`tests/test_tub_manager_auto_refresh.py`

## 2026-08-16 (11)

- feat(web-ui): 录制视频库列表改为最新录制排在最上面
  - `web_ui/backend/routers/tub.py`：`GET /sessions` 返回排序由 `first_index` 升序改为降序（最新一次录制排第一，最旧排最后）；前端 TubLibrary 按返回顺序渲染，无需改动。
  - 测试：`web_ui/backend/tests/test_tub_sessions.py` 分组测试补充排序断言（最新的 `first_index` 更大、必须排在首位）；4 项通过。
  - 涉及文件：`web_ui/backend/routers/tub.py`、`web_ui/backend/tests/test_tub_sessions.py`

## 2026-08-16 (10)

- revert(tub-editor): 回退 #130 的选区框最小宽度修复，恢复 TubEditor 原有选区绘制与单击判定逻辑（用户要求撤销）
  - `git revert d63fe8e2`：`web_ui/frontend/src/components/TubEditor.tsx` 恢复原始实现（移除 `MIN_SELECTION_BOX_WIDTH` 最小框宽与 `handleMouseUp` 的 `indexDelta === 0` 判定），删除随该修复新增的 `web_ui/frontend/src/components/TubEditor.test.tsx`；同时移除原「2026-08-16 (4)」中对应的日志条目。
  - 测试：删除测试文件后不影响其它用例，前端 vitest 全量通过。
  - 涉及文件：`web_ui/frontend/src/components/TubEditor.tsx`、`web_ui/frontend/src/components/TubEditor.test.tsx`（删除）

## 2026-08-16 (9)

- feat(web-ui): 录制视频库移除循环播放按键，改为始终循环播放
  - `web_ui/frontend/src/components/TubLibrary.tsx`：删除 `isLooping` 状态与播放/暂停旁的循环切换按钮（含 `Repeat` 图标导入），播放到最后一帧后始终回到第 0 帧继续播放，不再播完自动停止；循环相关 i18n 键（`tub.loop*`）为 Tub Navigator 共用，未改动。
  - 测试：无已入库测试断言该循环按钮；前端 `npm run build`（tsc -b + vite）无错误，`npm test` 18 文件 89 例通过。
  - 涉及文件：`web_ui/frontend/src/components/TubLibrary.tsx`

## 2026-08-16 (8)

- fix(web-ui): 修复 DD 顶部导航（Tub Manager / Trainer / Drive 等）切换非常卡顿的问题（#135）
  - 根因：`TubManagerPage` 的 effect 以 `location.pathname === '/'` 为条件，每次从其它页切回 Tub Manager 都全量重拉整个 tub（上千条记录时需全量下载 + 整包写 store + TubNavigator/TubEditor 两个重组件全量重渲染，期间还有全屏 loading 遮罩），切换体验即"每次都卡"。
  - `web_ui/frontend/src/store/useStore.ts`：新增 `loadedTubPath`（当前 store 中已加载完成的 tub 路径标记，`setTub` 时写入）与 `tubRefreshToken`（手动刷新令牌）及 `requestTubRefresh()`（清空已加载标记并递增令牌）；均不参与 persist。
  - `web_ui/frontend/src/App.tsx`：`TubManagerPage` 改为仅在 `tubPath !== loadedTubPath`（首次加载或 tub 变更，含刷新页面后从持久化恢复 tubPath 的场景）或 `tubRefreshToken` 递增（手动刷新）时拉取数据，并补 `cancelled` 清理避免组件卸载后 setState；顶部导航来回切换不再触发网络请求与全量重渲染。
  - `web_ui/frontend/src/components/TubNavigator.tsx`：图片缓存增加上限 `MAX_IMAGE_CACHE_ENTRIES = 240` 与 LRU 淘汰（Map 插入序，命中刷新位置、超限淘汰最旧），长会话播放/预取不再让缓存无限增长拖慢切换；播放控制行新增手动"刷新"按钮（调用 `requestTubRefresh`，loading 时旋转禁用），替代原来导航切换隐式重拉的刷新途径。
  - `web_ui/frontend/src/i18n/messages/tubnav.ts`：新增 `tub.refresh` / `tub.refreshAria` / `tub.refreshTitle` 中英文案。
  - 测试：新增 `web_ui/frontend/src/App.test.tsx`（4 例：首次加载拉取并标记 loadedTubPath、已加载不重拉、requestTubRefresh 触发重拉、无 tubPath 不拉取）与 `web_ui/frontend/src/components/TubNavigator.test.tsx`（1 例：刷新按钮触发 requestTubRefresh 且清空 loadedTubPath）；前端 vitest 全量 83 例（16 文件）通过，`npm run build`（tsc -b + vite）无错误。
  - 涉及文件：`web_ui/frontend/src/App.tsx`、`web_ui/frontend/src/store/useStore.ts`、`web_ui/frontend/src/components/TubNavigator.tsx`、`web_ui/frontend/src/i18n/messages/tubnav.ts`、`web_ui/frontend/src/App.test.tsx`（新增）、`web_ui/frontend/src/components/TubNavigator.test.tsx`（新增）

## 2026-08-16 (7)

- feat(web-ui): Tub 页面新增"录制视频库"分区，按 session 列出每次录制的视频并可整条播放/删除（#131）
  - 需求：Web UI Tub 页面新增录制视频库——左侧列出 mycar 录制的每条视频（同一 Tub 内按 `_session_id` 分组，一次 drive 启动 = 一条录制），右侧播放器逐帧播放该 session 图像，支持整条删除（带确认弹窗），删除后 Navigator/Editor 等其它板块不再显示对应帧。
  - 后端 `web_ui/backend/routers/tub.py`：
    - `GET /sessions?tubPath=`：以只读 Tub 迭代 live records 按 `_session_id` 分组，返回每条录制的 `session_id`/`record_count`/`first_index`/`last_index`/`start_time_ms`/`end_time_ms`，按 `first_index` 排序（写入时间序），用完即 `close()`。
    - `GET /session_records?tubPath=&sessionId=`：返回单条录制全部 live records，供播放器逐帧取图（图片仍走既有 `GET /api/tub/image`，未改动）。
    - `POST /delete_session`：收集该 session 所有 `_index`（空则 404），用可写 Tub 实例调 `delete_records(indexes)` 做 manifest 软删（与逐帧删除同机制）；若删的是当前已加载 tub，则重建全局 `current_tub`/`current_records`，其它板块数据即刻同步。
    - 新增 `SessionDeleteRequest`（`tub_path` + `session_id`）Pydantic 模型。
  - 前端：
    - `web_ui/frontend/src/services/api.ts`：新增 `TubSession`/`TubRecord` 接口与 `listTubSessions`/`getSessionRecords`/`deleteTubSession` 三个 API 函数。
    - `web_ui/frontend/src/components/TubLibrary.tsx`（新增）：左列 session 列表（选中高亮、每项带删除图标、显示 `_timestamp_ms` 格式化的开始时间与帧数）+ 右侧 canvas 播放器：预取 30 帧（Navigator 仅 10 帧）、图片未就绪时停在当前帧等待而不跳帧（吸取 #128 播放卡顿教训）、支持播放/暂停/循环/逐帧步进/进度条拖动；底部整条删除按钮触发自绘确认弹窗（fixed 遮罩 + zinc-900 卡片，项目无现成 Modal 组件），确认后调 `delete_session` 并刷新列表 + 重新 `loadTub` 同步全局 store。
    - `web_ui/frontend/src/i18n/messages/tublibrary.ts`（新增）：zh/en 各 19 条 `tubLibrary.*` 文案；`web_ui/frontend/src/i18n/messages/index.ts` 注册该模块。
    - `web_ui/frontend/src/App.tsx`：TubManagerPage 中 `<TubNavigator />` 之后插入 `<TubLibrary />`。
  - 测试：新增 `web_ui/backend/tests/test_tub_sessions.py` 4 项——两次独立 Tub 实例各写 3+2 帧模拟两条录制，验证 sessions 列表分组/排序/时间戳、session_records 过滤、delete_session 软删后 sessions 与全局加载记录均不再包含已删帧（注意同一 Tub 实例不会产生新 session_id，测试须每次新开实例）；4 项通过。前端 `npm run build`（tsc -b + vite）无错误，`npm test` 14 文件 78 例通过。
  - 涉及文件：`web_ui/backend/routers/tub.py`、`web_ui/backend/tests/test_tub_sessions.py`（新增）、`web_ui/frontend/src/services/api.ts`、`web_ui/frontend/src/components/TubLibrary.tsx`（新增）、`web_ui/frontend/src/i18n/messages/tublibrary.ts`（新增）、`web_ui/frontend/src/i18n/messages/index.ts`、`web_ui/frontend/src/App.tsx`
## 2026-08-16 (6)

- fix(launcher): D 页点 6 打开 Drive 后页面加载不出来——跳转不等前端就绪 + 端口可能被二次改选（#134）
  - 根因：`_launch_drive` 在 `Popen` 返回后立即报 launched，跳转页重定向到尚未监听的 vite 端口（Vite 冷启动/首次 npm 依赖检查需数秒甚至更久），浏览器连接拒绝/白屏；且 launcher 预选端口与 `donkey web` 内部二次改选后的实际端口可能不一致，跳转到错误端口。
  - `donkeycar/launcher/server.py`：新增 `_wait_for_web_ready(web_proc, frontend_port, backend_port, timeout=90s)`——等 `donkey web` 就绪写入实例登记（`~/.donkeycar/webui.json`，登记里是 vite/uvicorn 实际监听端口，天然覆盖端口被占二次改选；以 `started_at` 不早于本次调用起点判定为本次启动写入），再 GET 实际 frontend_port 的 `/` 直到可访问才返回；web 进程提前退出或超时不报错，透出 warning 照常跳转。
  - `_launch_drive`：新起 web 时先等就绪、回读实际端口再返回 launched（跳转页拿到响应时前端已能服务页面）；车进程改在就绪后启动，`DRIVE_API_SERVER_URL` 连接实际后端端口；返回 url/端口均为实际值；复用存活实例路径行为不变（不起 web、不等就绪）。
  - `donkeycar/webui_instance.py`：新增 `probe_http_ok` 公开别名（原 `_probe_http_ok`），供 launcher 跨模块复用 HTTP 探测。
  - 测试：新增 `tests/test_launcher_drive_launch.py` 9 项——`_wait_for_web_ready` 新登记回读实际端口、vite 二次改选跟随登记端口、web 提前退出带 warning、登记不出现超时带 warning、早于调用起点的陈旧登记不认；`_launch_drive` 冷启动顺序（先 web 后车、env 连实际后端、url 用实际前端端口）、就绪超时透出 warning、复用实例跳过 web 与等待、无 mycar 项目直接报错；全量 `pytest tests/` 108 项通过。
  - 涉及文件：`donkeycar/launcher/server.py`、`donkeycar/webui_instance.py`、`tests/test_launcher_drive_launch.py`（新增）

## 2026-08-16 (5)

- feat(web-ui): Loader 自动发现唯一 mycar 项目并自动加载，无需人工 Browse（#129）
  - 后端 `web_ui/backend/routers/config.py`：新增 `GET /api/config/discover_projects?root=<dir>` 接口与 `find_car_projects()` 扫描函数——BFS 扫描 root 下含 `config.py` + `manage.py` 的目录（默认 root 为用户 home，最多下探 2 层，跳过隐藏目录与 `node_modules`/`venv`/`__pycache__` 等），返回 `{projects, count}`；扫描经 `run_in_threadpool` 不阻塞事件循环。
  - 前端 `web_ui/frontend/src/services/api.ts`：新增 `discoverProjects()` API 封装。
  - 前端 `web_ui/frontend/src/components/ConfigLoader.tsx`：新增自动发现 effect——store 无 `config` 且无已记住 `configPath` 时调用 `discoverProjects()`，恰好发现 1 个项目则复用 `handleBrowserSelect` 链路自动加载（config + `<carPath>/data` tub）；多个项目或扫描失败时静默回退现有手动 Browse 流程；`useRef` 防重复触发。
  - 测试：后端 `web_ui/backend/tests/test_config.py` 新增 3 项（唯一项目发现、多项目/无项目、隐藏目录跳过+项目内不下钻+缺 manage.py 不算项目）；前端新增 `web_ui/frontend/src/components/ConfigLoader.test.tsx` 4 项（唯一项目自动加载 config+tub、多项目不自动加载、发现失败静默回退、已有 configPath 跳过发现）。后端全量 pytest 76 项、前端全量 vitest 82 例（15 文件）、`tsc --noEmit` 均通过。
  - 涉及文件：`web_ui/backend/routers/config.py`、`web_ui/backend/tests/test_config.py`、`web_ui/frontend/src/services/api.ts`、`web_ui/frontend/src/components/ConfigLoader.tsx`、`web_ui/frontend/src/components/ConfigLoader.test.tsx`（新增）

## 2026-08-16 (3)

- fix(launcher): 修复 DC/DD/D 三处「打开 Kimi Code Web」与 DC 终端手动 `/web` 返回的链接打不开的问题（#125）
  - 根因：`kimi_web.py` 返回的 URL host 是上位机本机视角的 `localhost`/`127.0.0.1`，消费方是用户电脑/手机上的浏览器，`localhost` 指向浏览器自己自然打不开；且冷启动的 `kimi web` 默认只绑回环（banner `Network: off`），即使改写 host 局域网也访问不到。
  - `donkeycar/launcher/kimi_web.py`：
    - 冷启动命令改为 `kimi web --no-open --host`（`--host` 裸传 = 绑 `0.0.0.0`，实测 kimi ≥ 0.36 支持），局域网设备可达。
    - 新增 `_is_loopback_host`/`_lan_url`：返回前把回环/通配 host（`localhost`/`127.x`/`::1`/`0.0.0.0`）改写为本机局域网 IP（复用配网模块 `detect_lan_ip` 的 VPN/TUN 感知探测），保留端口、路径与 `#token=` 片段；探测不到局域网 IP 或 host 本就远程可达时原样返回。复用、冷启动、失败兜底三条返回路径统一改写。
    - `_live_instance_url`：登记 host 是回环的实例（如 TUI 内嵌 server）先对局域网 IP 探测 `/api/v1/meta`，通了（实际监听 0.0.0.0 只是登记写了 127.0.0.1）改用局域网 host 返回；不通视为不可复用，由调用方另拉监听 0.0.0.0 的新实例。
  - `donkeycar/launcher/server.py`：`_handle_launch_kimi_code_web` docstring 同步（移除过时的"注入 /web"描述，注明 URL 已改写为局域网 IP）；端点行为无变化，DC/DD/D 三端消费同一返回值，改 launcher 一处全部修复。
  - 测试同步：`tests/test_launcher_kimi_web.py` 新增 `_fake_lan_ip` autouse fixture 隔离真实网络探测；新增 `TestLanUrl` 6 项（回环/通配 host 识别、改写保留端口与 token、远程 host 不动、无局域网 IP 原样返回）与 `_live_instance_url` 回环实例双探测 3 项；既有断言按局域网改写更新（复用/冷启动/兜底返回 URL、启动命令含 `--host`）；全量 `pytest tests/` 108 项通过。
  - 端到端实测：本机（192.168.3.x 网段）真实拉起 `kimi web`，返回 `http://192.168.3.57:<port>/#token=...`，局域网 IP 上 HTTP 探测可达（未带 token 的 `/api/v1/meta` 返回 401，证明服务真实监听）。
  - 涉及文件：`donkeycar/launcher/kimi_web.py`、`donkeycar/launcher/server.py`、`tests/test_launcher_kimi_web.py`

## 2026-08-16 (2)

- fix(launcher,web,management): Web UI 实例登记与复用，修复 D 页按 6 号（Drive）后 Tub Manager 打不开、需再按 7 号（Web）才可用的问题（#127）
  - 根因：launcher `_launch_drive` 启动前 `pkill -f "donkey web"` 与 PID 文件全杀互杀已运行的 Web UI；且各链路动态选端口（backend 从 8100 漂移），与 7 号默认端口（8000/5188）不一致，浏览器/前端代理指向漂移端口导致页面不可用。
  - 新增 `donkeycar/webui_instance.py` 共享模块（模式参考 `kimi_web.py`）：
    - 实例登记 `~/.donkeycar/webui.json`（pid/backend_port/frontend_port/started_at，原子写入）：`read_instance`/`write_instance`/`remove_instance(only_pid)`——`only_pid` 仅清除属于自己 pid 的登记，避免误删他人后来覆盖的登记。
    - `find_live_instance()`：登记 pid 存活 + 后端 `/docs` 与前端 `/` 探测均通才算存活；失效自动清陈旧登记。
    - 车进程 PID 文件（`~/.donkeycar/drive.pid`）读写与 `kill_previous_car_processes()`：读 `/proc/<pid>/cmdline` 只杀 `manage.py drive` 车进程（释放摄像头等硬件），web 前后端进程保留复用；非 Linux 无 /proc 时退化为按 PID 全杀（与旧行为一致）。
  - `donkeycar/management/base.py`：
    - `Web.run`：先 `find_live_instance()`，存活则复用并按 `--route` 打开已有前端端口，不再重复拉起；新起路径等后端端口就绪再登记实例，退出 `finally` 按 `only_pid` 清除。
    - `Drive.run`：先只杀车进程（web 进程保留），存活实例则复用其 backend_port 注入 `DRIVE_API_SERVER_URL`、只起新车进程（PID 文件只记车进程）；无实例才新起 Web UI 并登记。
  - `donkeycar/launcher/server.py`：`_launch_drive` 删除 `_kill_orphaned_donkey_processes()`（pkill 互杀元凶）及本地 PID 副本函数，收敛到 `webui_instance`；复用存活实例只起车进程，无实例用默认端口 8000/5188 新起 `donkey web`（不再 8100 漂移）；`_get_status` 未跟踪进程时优先读实例登记，其它链路启动的 Web UI 也算 running。
  - `donkeycar/management/tui.py`：`DriveCommand.execute()` 同步复用逻辑（删除本地 PID 副本函数，探测存活实例→复用只起车进程→无则默认端口 8000 新起）；`monitor_processes` 兼容复用时无 web 进程；命令预览对复用场景显示"复用已有实例，不重复启动"。
  - 测试：新增 `tests/test_webui_instance.py` 18 项——登记读写与容错、`only_pid` 条件清除、`find_live_instance` 判定链（pid 不存活/探测失败清陈旧登记）、PID 文件往返、`kill_previous_car_processes` cmdline 过滤只杀车进程与非 Linux 退化全杀、`Web.run`/`Drive.run` 复用路径（mock 后断言不重复 Popen、车端 URL 指向复用后端端口、PID 文件只记车进程）；全量 `pytest tests/` 99 项通过。
  - 涉及文件：`donkeycar/webui_instance.py`（新增）、`donkeycar/management/base.py`、`donkeycar/launcher/server.py`、`donkeycar/management/tui.py`、`tests/test_webui_instance.py`（新增）

## 2026-08-16 (1)

- feat(launcher,web-ui): 点击 D/DD 页面左上角 logo 图标，在新标签页打开 https://www.donkeydrift.com
  - `donkeycar/launcher/server.py`（D 页 MENU_HTML）：`.headerLogo` 的 `<img>` 包进 `<a class="logoLink" href="https://www.donkeydrift.com" target="_blank" rel="noopener">`；`.headerLogo` 规则旁新增 `.logoLink{display:inline-flex}`，避免锚点行内基线问题，flex 的 `.headerRow` 视觉布局不变。
  - `web_ui/frontend/src/components/Layout.tsx`（DD 顶栏）：标题左侧 `<img src="/logo.png">` 包进 `<a href="https://www.donkeydrift.com" target="_blank" rel="noopener" className="flex items-center">`，img 原有 className 原样保留，布局/样式无可见变化。
  - 测试同步：无已入库测试断言该 logo 标记，无需修改；launcher 相关 pytest（test_launcher_terminal/test_launcher_service_unit/test_launcher_language_autodetect/test_launcher_kimi_web）30 项通过，前端 vitest 78 例（14 文件）通过，`npm run build`（tsc -b + vite）无错误。
  - 验证：worktree 临时 8190 端口启动 D 页，`curl /` 确认锚点与 CSS 均输出；DD 构建产物 `dist/assets/*.js` 含 donkeydrift.com。
  - 涉及文件：`donkeycar/launcher/server.py`、`web_ui/frontend/src/components/Layout.tsx`

## 2026-08-15 (11)

- fix(packaging): 排查并修复 macOS 上 `pip install donkeycar\[pc\]` 后 `donkey` 命令功能与 DonkeyDrifter 不一致的问题
  - 根因分析（实证验证）：
    - `donkeycar[pc]` 与 `donkeycar\[pc\]` 两种写法装出的东西**完全相同**——bash/zsh 会消耗 `\`，pip 收到的需求字符串一致；zsh 下裸 `[pc]` 触发 glob 报 `no matches found`，`\[pc\]` 只是让方括号存活到 pip 的转义写法。
    - 若反斜杠真的传给 pip（PowerShell/cmd/复制 Markdown 转义源码），新旧 pip（实测 26.1.2 / 23.3.2）均把它当本地目录，安装直接失败，不存在"装出功能不同版本"的路径。
    - 真正根因：PyPI 上 `donkeycar` 是官方上游包（autorope）。macOS 上执行该命令装的是**官方 donkeycar**——它覆盖 DonkeyDrifter 提供的 `donkeycar` 兼容包并重新生成 `donkey` console script，`tui`/`web`/`drive`/`installweb` 等 DonkeyDrifter 命令全部消失，裸 `donkey` 从进入 TUI 退化为打印 usage。
  - 修复：
    - `donkeydrifter/__init__.py`：导入时探测环境中是否存在名为 `donkeycar` 的发行包（本项目发行名是 donkeydrifter，正常安装不会注册该名），命中即向 stderr 输出醒目警告与恢复指引（`pip uninstall -y donkeycar` 后重装 `donkeydrifter[macos]`/`[pc]`）；元数据异常不阻塞导入。
    - `README.md`：Quick Start 改为 `pip install "donkeydrifter[pc]"`（引号形式，zsh 安全）；新增"安装 donkeydrifter 而非 donkeycar"醒目警告与冲突恢复命令；新增 Platform extras 小节说明 `pc`/`macos` 差异与 zsh 三种等价写法。
    - `docs/guide/donkeycar-compatibility.md`：新增"PyPI 包名与 donkey 命令"章节（两个发行包对照表、覆盖症状、恢复步骤）与"关于 `[pc]` vs `\[pc\]`"章节（三种 shell 行为实测结论）。
  - 测试：新增 `tests/test_upstream_override_warning.py` 3 项——无 donkeycar 发行包时零输出、误装后 stderr 含版本号与恢复指引、元数据异常不破坏导入；全部通过。
  - 涉及文件：`donkeydrifter/__init__.py`、`tests/test_upstream_override_warning.py`、`README.md`、`docs/guide/donkeycar-compatibility.md`

## 2026-08-15 (10)

- feat(web_ui): D/DD 切换胶囊外框统一为 DC 粗框语言——border 1px 外圈 + box-shadow inset 1px 内圈（两条相加，视觉 2px），取代与 border 重叠只剩 1px 的 outline 负偏移描边
  - `donkeycar/launcher/server.py`（D 页 MENU_HTML；主题 #themeTabs 与语言 #langTabs 两胶囊共用 .langTabs）：
    - 深色基础：`outline:1px solid #2b3441;outline-offset:-1px` → `box-shadow:inset 0 0 0 1px #2b3441`；浅色变体（`html[data-theme="light"] .langTabs`）：`outline-color:#d5dce4` → `box-shadow:inset 0 0 0 1px #d5dce4`。色值不变，只改描边实现。
  - `web_ui/frontend/src/themes/theme-mus4.css`、`web_ui/frontend/src/themes/theme-light.css`（DD ThemeSwitcher/LanguageSwitcher）：
    - 通用 `.bg-zinc-800` outline 规则不动——影响面太大（Button secondary 的 shadow-sm、Input 的 focus ring、多处 h-2 细轨道条都会被 inset 阴影波及）；新增专用选择器 `html.theme-mus4/theme-light div.rounded-full.bg-zinc-800.border{outline:none;box-shadow:inset 0 0 0 1px …}`，只命中两个切换胶囊容器（ModeTabs 容器是 bg-zinc-900，不误伤；DriveModeSelector 等其它控件族不在本次范围）。
  - 配套：Firmware 仓库同把 DC 的 RGB 开关（.langTabs）升级为同一粗框语言（v1.7.89），三处 D/DD/DC 切换键框体语言完全一致。
  - 测试同步：无已入库测试断言皮肤 CSS/模板样式，无需修改；全量验证：`tests/` + `web_ui/backend/tests/` pytest 151 项通过，前端 vitest 78 例（14 文件）通过，`npm run build`（tsc -b + vite）无错误。
  - 验证：D 页（worktree 临时 8091 实例）与 DD（vite preview 构建产物）Playwright 深/浅截图复核，两组胶囊均为 2px 粗框，与 DC 一致。
  - 部署注意：合并后需在上位机 `git pull` 并重启 `donkeydrifter-launcher.service`（D 页），DD 需重新 `npm run build`。
  - 涉及文件：`donkeycar/launcher/server.py`、`web_ui/frontend/src/themes/theme-mus4.css`、`web_ui/frontend/src/themes/theme-light.css`

## 2026-08-15 (9)

- feat(web_ui): DD 标题区入口按键文案去掉"打开 "/"Open "前缀——"打开 DrifterConsole"→"DrifterConsole"、"打开 Kimi Code Web"→"Kimi Code Web"（en 同步 "Open DrifterConsole"/"Open Kimi Code Web"→去前缀），中英文保持一致
  - `web_ui/frontend/src/i18n/messages/common.ts`：zh/en 两段各改 `common.enterButtons.drifterConsole`、`common.enterButtons.kimiCodeWeb` 两条；tooltip（`kimiCodeWebTitle`/`drifterConsoleTitle`）、失败提示（`kimiCodeWebFailed`）等其它含"打开/open"的词条一律不动。
  - `web_ui/frontend/src/components/EnterButtons.tsx` 确认无硬编码兜底文案、无渲染时前缀拼接（按钮直接渲染 i18n key），无需改动；桌面版头部与手机版汉堡菜单共用这两个 key，一处改两处同时生效。
  - 测试同步：`EnterButtons.test.tsx` 断言的是 i18n key 而非具体文案，无需修改；全量验证：后端 pytest 78 项通过，前端 vitest 78 例（14 文件）通过，`tsc -b --noEmit` 无错误，eslint 0 error（6 个 warning 均为既有、位于本次未触碰文件）。
  - 涉及文件：`web_ui/frontend/src/i18n/messages/common.ts`

## 2026-08-15 (8)

- fix(launcher): 修复 DC/DD/D 三处"打开 Kimi Code Web"全部失效（about:blank / 启动超时）——kimi 0.36.0 起 TUI 不再进 alternate-screen，旧的"PTY 注入 `kimi` → `/web`"自动化永远等不到就绪信号，每次必等满 60s 超时（避让：并行会话已合入 #118 占用 (7)，本条改号为 (8)）
  - `donkeycar/launcher/kimi_web.py` 重写启动链路（响应契约 `{"status","url"}` 不变，DC/DD/D 前端与 D 侧转发零改动）：
    - 快路径（复用）：扫描 `~/.kimi-code/server/instances/*.json` 登记（心跳新鲜 + pid 存活 + 带 `~/.kimi-code/server.token` 探测 `/api/v1/meta` 200），命中即返回 `http://<host>:<port>/#token=<token>` 入口 URL，毫秒级；kimi TUI 的内嵌 server 同样可复用。
    - 慢路径（冷启动）：无存活实例时直接拉起官方子命令 `kimi web --no-open`（0.36 起 `kimi server` 是其废弃别名），从 stdout ready banner 抓 `Local:`/`#token=` URL；二进制优先取 `~/.kimi-code/bin/kimi`（systemd 干净 PATH 下也能找到），实测冷启动 1.8s（原 TUI 链路常态 60s 超时）。失败路径杀净子进程并兜底再试一次复用（覆盖端口被登记滞后实例占用）。
    - 移除 PTY/TUI 自动化（`_BufferWriter`/`_wait_tui_ready`/`_wait_web_url`/`session_factory`），`extract_web_url`/`strip_ansi` 保留；`server.py` 仅 `launch_kimi_code_web(cwd=)` 一处调用，签名兼容。
  - `tests/test_launcher_kimi_web.py` 同步重写：保留 ANSI/URL 提取与端点 CORS 用例，新增实例复用过滤（心跳/pid/探测）、复用不起子进程、冷启动抓 URL、cwd 透传、二进制缺失、失败兜底复用、超时杀进程等用例（_FakeProc 真实管道模拟 stdout）。
  - 验证：`tests/` 全量 76 项通过；本机实测 POST 端点链路——复用路径 0.00s 返回、真实冷启动 1.8s 抓回 `#token=` URL。
  - 部署注意：合并后需在上位机 `git pull` 并重启 `donkeydrifter-launcher.service` 才生效。

## 2026-08-15 (7)

- feat(launcher): 终端页把输入行首词 postMessage 给 Drifter Console，用于 Serial 终端标签页改名
  - `donkeycar/launcher/terminal_static/terminal.html`：
    - 新增行捕获：`term.onData` 在转发 WebSocket 后追加 `trackLine(d)`——可打印字符入 `lineBuf`，退格 `\x7f`/`\b` 删尾字符，Ctrl+C/ESC 清空缓冲（方向键等转义序列不会拼出假名字），回车 `\r`/`\n` 触发 `commitLine()`。
    - `commitLine()`：取 trim 后第一个空白前的词（输入 `abc defg hijk` 上报 `abc`），截断 16 字符，非空才 `window.parent.postMessage({type:'donkeydrifter.term.name',name},'*')`（跨源 iframe，父页按 `e.source` 匹配自己的标签）。
    - TUI 防误改：`scanAltScreen()` 在 PTY 输出流扫描 `ESC[?1049h/l` 维护 `inAlt`，备用屏幕缓冲区期间（kimi/claude/codex 等全屏 TUI）清空并暂停行捕获。
  - 配套：固件侧（Firmware 仓库）新增 message 监听按 iframe 改名标签，重编号时自定义名优先。
  - 测试同步：新增 `tests/test_launcher_terminal.py` 静态断言 2 项通过；node --check 校验 script 块通过。

## 2026-08-15 (6)

- fix(launcher): D 页切换胶囊补浅色变体，深浅双色值全部改为 DD 主题重映射后的真实渲染值
  - 背景：(5) 误把 Tailwind 工具类的原始色值当作 DD 实际效果——DD 的 `src/themes/theme-mus4.css`/`theme-light.css` 会在两套主题下重映射这些工具类（如 `.bg-zinc-800` 深色实为 `#111820`、浅色实为 `#f4f6f9`），导致 (5) 的胶囊在深色下偏亮、浅色下完全保持深色（无浅色变体）。
  - 深色（theme-mus4 实际渲染值）：胶囊底色 `#27272a→#111820`、边框 `#3f3f46→#344154` 并补 1px `#2b3441` 内描边（outline -1px），未激活文字 `#a1a1aa→#8fa1b5`、hover `#e4e4e7→#e8edf2`，激活 `#0891b2→#5cc8ff` + 文字 `#fff→#061019` + 字重 400→800。
  - 浅色（theme-light 实际渲染值，新增）：胶囊 `#f4f6f9` + border `#ccd5df` + 内描边 `#d5dce4`，未激活文字 `#5b6b7d`、hover `#1a2330`；激活态深浅一致（`#5cc8ff`/`#061019`/800）。
  - hover/底色规则均以 `:not(.active)` 排除激活键，杜绝浅色下覆盖激活色（级联 (0,2,2)>(0,2,1) 曾把激活文字冲成 #5b6b7d/#1a2330）。
  - 测试同步：纯模板内 CSS 改动，无断言涉及；全量 pytest 98 项通过。Playwright 无头对拍：Donkey 胶囊与 DD（vite dev 实跑）在深色/浅色下的计算样式逐项一致（容器底色/边框/内描边/padding/gap/圆角、激活底色/文字色/字重、未激活文字色、字号），含浅色激活键悬停态。
  - 涉及文件：`donkeycar/launcher/server.py`

## 2026-08-15 (5)

- feat(launcher): D 页顶栏主题/语言切换胶囊复刻 DD 样式、整行垂直居中，11 号 Kimi Code Web 设为常用
  - `donkeycar/launcher/server.py` 菜单数据：11 号 "Kimi Code Web" `favorite: false → true`，菜单卡片显示「常用」标签。
  - 顶栏切换胶囊（`.langTabs`）逐值复刻 DD 的 `ThemeSwitcher.tsx`/`LanguageSwitcher.tsx` Tailwind 规格：容器 `bg-zinc-800(#27272a)` + 1px `border-zinc-700(#3f3f46)` + `p-1`/`gap-1`（原为 `#171c24` + 内阴影描边、固定高 24px）；按钮 `px-3 py-1`、`text-xs`（12px/16px）、字重 400（原 800），激活 `bg-cyan-600(#0891b2) text-white`（原 `#5cc8ff`），未激活 `text-zinc-400(#a1a1aa)` 且 hover 仅文字变 `zinc-200(#e4e4e7)` 不改背景，加 `transition-colors` 过渡。
  - 与 DD 行为一致：浅色模式下胶囊保持深色外观——删除 `html[data-theme="light"] .langTabs` 五条例外覆盖（DD 的胶囊为固定 Tailwind 色，无 light 变体）。
  - 顶栏整行垂直居中：`.headerRow` `align-items:flex-end → center`，删除 `.ghLink`/`.versionBadge` 的 `translateY(-1px)` 补偿与 `.headerLogo` 的 `align-self` 补丁；手机端两行布局不变。
  - 测试同步：纯模板内 CSS/数据改动，无断言涉及；全量 pytest 98 项通过。Playwright 无头实测：桌面深/浅下整行（图标/标题/GitHub/版本号/两个胶囊）垂直中心均为 29.0px 零偏差，手机端两行各自居中（28px/85px）；胶囊计算样式与 DD 逐项一致（含浅色保持深色）；11 号「常用」标签渲染确认。
  - 涉及文件：`donkeycar/launcher/server.py`

## 2026-08-15 (4)

- fix(web_ui): 顶栏胶囊与导航文本禁止换行——头部空间不足时"中文"/"跟随系统"竖排两行把切换键撑到 50px、导航 "Tub Manager" 折行
  - `web_ui/frontend/src/components/LanguageSwitcher.tsx`、`ThemeSwitcher.tsx`：分段按钮加 `whitespace-nowrap`；`Layout.tsx` 导航链接 `linkClass` 加 `whitespace-nowrap`。修后两个切换键恢复 34px，与"打开"按键同高；无头浏览器实测整行（图标/标题/导航/版本号/GitHub 图标/进入按键/切换键）垂直中心偏差全部 0.0px。
  - 测试同步：纯类名调整，无断言涉及；全量 vitest 78 例通过。
  - 涉及文件：`web_ui/frontend/src/components/LanguageSwitcher.tsx`、`web_ui/frontend/src/components/ThemeSwitcher.tsx`、`web_ui/frontend/src/components/Layout.tsx`

## 2026-08-15 (3)

- fix(web_ui): DD 标题区"打开 Drifter Console" / "打开 Kimi Code Web"按键高度由 24px（h-6）提至 34px，与右侧中英文切换键精确同高（LanguageSwitcher 总高 = 内部键 24px + 外壳 p-1×2 + border×2）
  - `web_ui/frontend/src/components/EnterButtons.tsx`：按钮类名 `h-6` 改为 `h-[34px]` 并附注释，其余样式不动；桌面端与手机端（consoleFirst）两处实例同时生效。
  - 配套：Firmware 仓库 v1.7.76 把 DC 头部三个"打开"按键同样提至 34px（`#enterDonkeyBtn,#enterDonkeyDrifterBtn,#openKimiCodeWebBtn{height:34px}` 专属规则，OTA 按钮保持 24px），已 OTA 上车确认。
  - 测试同步：纯样式类名调整，无断言涉及高度；`EnterButtons.test.tsx` 7 例及全量 vitest 回归通过。
  - 涉及文件：`web_ui/frontend/src/components/EnterButtons.tsx`

## 2026-08-15 (2)

- feat(launcher,web_ui): 实现"打开 Kimi Code Web"（issue #103/#104；配套 Firmware 侧 #59，固件 v1.7.74）
  - `donkeycar/launcher/kimi_web.py`（新增）：自动化核心——复用 `terminal.TerminalSession` 建独立 PTY bash 会话（writer 换成本模块的 `_BufferWriter` 缓冲输出，不动现有 WebSocket 桥），注入 `kimi` → TUI 就绪判定（alternate-screen 进入序列 `\x1b[?1049h` + 输出静默 2s，上限 60s）→ 注入 `/web` → 从注入点之后的输出剥 ANSI 捕获 URL（`Session:` 深链优先，`Local:`/`URL:`/`Network:` 次之，任意 http(s) 兜底）；`command not found`/`Trust this folder`/`No active session`/内嵌 server 失败均有专门报错；整体超时 120s；成功时会话保持存活（kimi web server 挂在该 PTY 前台），失败一律 close 不留孤儿。
  - `donkeycar/launcher/server.py`：新增 `POST /api/launch/kimi-code-web`——请求体可选 JSON `{"cwd": "/abs/path"}`（缺省上位机主目录；目录不存在直接报错，绝不回退）；成功 `200 {"status":"ok","url"}`、失败非 200 `{"status":"error","error"}`；**所有响应带 `Access-Control-Allow-Origin: *`**（DC 页面由 ESP32 提供服务，浏览器跨域 fetch :8090 依赖此头，仅此端点放行）；`_serve_json` 新增 `extra_headers` 参数承载。
  - D 页面（MENU_HTML）新增 **11 号菜单项"打开 Kimi Code Web"**（#104）：点击/数字键（先 1 再 1 二段输入）触发 `launchKimiCodeWeb()`，POST 固定带 `{"cwd":"/home/dkc/projects"}`（issue 要求先进入 projects 主文件夹），等待期间 overlay 显示"正在启动 Kimi Code Web（kimi 启动较慢，请耐心等待）..."，拿到 URL 后**当前标签页**跳转（区别于 #103 的新标签页）；help 文案数字键范围 0-10 改为 0-11。
  - `web_ui/backend/routers/launch.py`（新增）：`POST /api/launch/kimi-code-web` 转发路由——DD 前端与后端同源，相对路径到达本后端后原样转发到 launcher `http://localhost:8090`（125s 超时；连接失败回 502 中文错误；launcher 的业务错误 JSON 原样透传），`main.py` 挂载 `/api/launch` 前缀。
  - DD 前端（#103）：`services/api.ts` 新增 `launchKimiCodeWeb(signal)`（`validateStatus` 全放行，业务错误交给调用方按 status 判断）；`EnterButtons.tsx` 的 kimi 按钮接功能——防重复点击、点击同步上下文先 `window.open('about:blank','_blank')` 拿句柄规避弹窗拦截、`AbortController` 125s 超时、成功 `win.location.href=url`、失败关句柄并 alert；`i18n/messages/common.ts` 补 zh/en 词条（title/启动中…/失败/网络错误）。
  - 测试同步：`tests/test_launcher_kimi_web.py`（新增）19 项——strip_ansi/extract_web_url 纯函数、`_FakeSession` 脚本化 PTY（成功保活/cwd 透传/cwd 非法不建会话/command not found/Trust folder/No active session/超时回收/默认 session_factory）、内存 HTTP 服务器端点路由与 CORS 断言；`EnterButtons.test.tsx` 占位断言改为行为断言（成功填入预开标签页、失败关页+alert），共 7 例。全量回归：pytest 71 项、vitest 78 项通过。
  - 涉及文件：`donkeycar/launcher/kimi_web.py`、`donkeycar/launcher/server.py`、`web_ui/backend/routers/launch.py`、`web_ui/backend/main.py`、`web_ui/frontend/src/services/api.ts`、`web_ui/frontend/src/components/EnterButtons.tsx`、`web_ui/frontend/src/components/EnterButtons.test.tsx`、`web_ui/frontend/src/i18n/messages/common.ts`、`tests/test_launcher_kimi_web.py`

## 2026-08-15 (1)

- fix(launcher): 新开 Serial 上位机终端会话默认工作目录改为 `~/projects`（Closes #102）
  - 背景：/terminal 上位机终端新会话此前落在用户主目录 `~`（`terminal.py` `_spawn()` 的 `cwd or os.path.expanduser("~")`），每次用 kimi 等工具前都要手动 `cd`。
  - `donkeycar/launcher/terminal.py`：新增 `_default_cwd()`——优先返回 `os.path.expanduser("~/projects")`（不硬编码 `/home/dkc`），目录不存在时回退 `~`；`_spawn()` 默认 cwd 改走该函数，显式传 cwd 的调用方行为不变。
  - 测试同步：`donkeycar/tests/test_launcher_terminal.py` 新增「默认工作目录」一节 3 个用例（`~/projects` 存在时默认指向它、不存在回退 `~`、真实 bash PTY 会话 `pwd` 端到端验证），全部用 `monkeypatch.setenv("HOME", tmp_path)` 隔离机器状态；launcher 相关 27 项测试通过。
  - 涉及文件：`donkeycar/launcher/terminal.py`、`donkeycar/tests/test_launcher_terminal.py`

## 2026-08-14 (21)

- docs(readme): 重写仓库根 README
  - `README.md` 整体重写：补充平台定位（本仓库与 Firmware 仓库的 MUS4 ESP32 固件配套，构成完整漂移车平台）。
  - 新增 Features 一节：模板、数据训练、模拟器、Web UI、Launcher、MUS4 集成。
  - 新增 Repository Layout 一节，说明仓库目录结构。
  - Quick Start 注明要求 Python 3.11。
  - 仓库链接修正为 `github.com/DonkeyDrift/DonkeyDrift`。
  - 新增 Related Repositories 一节，指向 Firmware 仓库。
  - 保留原有 fork 声明、Donkeycar 兼容性说明与 License/致谢结构。
  - 测试同步：纯文档改动，无代码与测试变更，未运行测试。
  - 涉及文件：`README.md`

## 2026-08-14 (20)

- feat(launcher): 新增 `/terminal` 上位机 Web 终端——浏览器里得到上位机完整 bash 终端
  - 背景：Drifter Console 的 cmdTarget 下拉框此前只有 Web 一项（Serial 日志源在固件 v1.7.29 后与 Web 同源重复被去掉）。本改动把 Serial 选项恢复并升级为真正的上位机终端：固件侧选中 Serial 时以 iframe 嵌入 `http://<host_ip>:8090/terminal`，可在浏览器里直接使用上位机 bash（kimi/claude/codex/donkey 等全屏 TUI 程序可用）。
  - `donkeycar/launcher/terminal.py`（新增）：WebSocket↔PTY 桥——每个 ws 连接 fork 一个 PTY 跑 login shell，双向转发 stdin/stdout，支持浏览器端窗口缩放（resize 消息同步 TIOCSWINSZ）、连接关闭时回收子进程、shell 退出时主动通知前端。
  - `donkeycar/launcher/terminal_static/`（新增）：xterm.js 自包含终端页（`index.html` + 本地 vendored `xterm.js`/`xterm.css`/`addon-fit.js`，无 CDN 依赖，车内无互联网可用）。
  - `donkeycar/launcher/server.py`：新增 `/terminal` 终端页路由、`/terminal/static/*` 静态资源与 `/terminal/ws` WebSocket 端点。
  - 安全口径（用户已决策）：与固件控制台免密（Firmware v1.7.71）同口径——家用局域网场景不加认证，谁连上谁可用；后续如需暴露到非信任网络再补鉴权。
  - 测试同步：`donkeycar/tests/test_launcher_terminal.py`（新增）14 项——PTY 桥回显/resize/退出通知、路由与静态资源、server 集成。launcher + provisioning 全量 120 项通过。
  - 验证：systemd --user 重启部署后实测 `ws://192.168.3.41:8090/terminal/ws` 命令回显/窗口缩放/Ctrl-C/shell 退出通知全通；Playwright 无头浏览器对车上真实页面 E2E 九项全过（默认选中 Serial、选项顺序 serial→web、终端 iframe 自动加载并挂载 xterm、键入命令真实执行回显、切换 Web 恢复日志视图、localStorage 记住选择且刷新后恢复）。
  - 配套固件改动在 Firmware 仓库（PR #56，v1.7.72）：cmdTarget 恢复 Serial 选项（第一位、默认、记忆），选中后日志区切换为该终端 iframe。
  - 涉及文件：`donkeycar/launcher/terminal.py`、`donkeycar/launcher/terminal_static/`（index.html/xterm.js/xterm.css/addon-fit.js）、`donkeycar/launcher/server.py`、`donkeycar/tests/test_launcher_terminal.py`

## 2026-08-14 (19)

- feat(web_ui): DonkeyDrifter 手机版标题区三行布局——版本号常驻可见，进入按钮/主题/语言移入标题区
  - 背景：手机版（<lg）此前把版本号、进入按钮、主题/语言切换全部收进汉堡菜单，不展开菜单就看不到版本号。
  - `Layout.tsx`：手机版标题区改为三行——第一行 logo+标题、GitHub 图标紧跟标题右侧、版本号在 GitHub 右边（菜单收起也常驻），右端仅汉堡按钮；第二行进入按钮（DrifterConsole 在左；与当日 (18) 合并后 Donkey 键已删除，右侧为"打开 Kimi Code Web"占位键）；第三行左边浅色/跟随系统/深色切换、右边中文/English 切换。汉堡菜单展开后仅保留 5 个导航项（版本号/按钮/切换全部移出）。桌面版（≥lg）布局与按钮顺序零改动。
  - `EnterButtons.tsx`：新增 `consoleFirst` 属性，仅手机版标题区使用；桌面端默认顺序不变。（与当日 (18) 合并后 `consoleFirst` 语义以 (18) 为准：交换 kimi/console）
  - `SidePanel.tsx`：左侧 Loaders/Connectors 抽屉为 fixed 定位、顶部偏移原写死 top-16（64px，对应单行顶栏），三行标题区（实测 135px）把抽屉顶部约 70px 压进 sticky 顶栏下方被遮挡；改为手机版 `top-[143px]`（135px+8px 间距）、高度 `calc(100vh-143px)`，≥lg 保持 top-16 不变。
  - 测试同步：`EnterButtons.test.tsx` 补 2 项顺序断言，该文件共 6 项通过（与当日 (18) 合并后以 Tony 侧重写版 6 例为准）。
  - 验证：`tsc -b --noEmit` 零错误；vitest 全量 77/77 通过；Playwright 390px 手机视口（菜单开/关）与 1400px 桌面视口截图确认——手机版符合目标布局、桌面版零变化、抽屉下移后 Loaders 不再被遮挡。
  - 涉及文件：`web_ui/frontend/src/components/Layout.tsx`、`web_ui/frontend/src/components/EnterButtons.tsx`、`web_ui/frontend/src/components/EnterButtons.test.tsx`、`web_ui/frontend/src/components/SidePanel.tsx`

- fix(web_ui): 恢复被 main 合线（3a57408f）回退的主题回退逻辑
  - 根因：6b7e39bf（主题默认改回跟随系统）的三处改动在 main 合回 Tony 的 merge（3a57408f）中被旧版本覆盖回退——`theme.ts` `readStoredTheme()` catch 分支（localStorage 异常时）变回 `return 'dark'`、`ThemeSwitcher.test.tsx` 两处断言（默认态用例标题、非法存储值回退"深色"）。实现与测试互相矛盾，导致 `falls back to 深色 for unknown stored values` 在 Tony 上持续红（76/77）。
  - 修复：恢复 6b7e39bf 语义——catch 回退 `'system'`、非法存储值断言改回"跟随系统"、默认态用例标题改回"跟随系统 active by default"。`index.html` 首屏脚本与 launcher `server.py` 三处默认值未被回退，无需改动。
  - 验证：vitest 全量 77/77 通过。
  - 涉及文件：`web_ui/frontend/src/lib/theme.ts`、`web_ui/frontend/src/components/ThemeSwitcher.test.tsx`

## 2026-08-14 (18)

- feat(web_ui): 头部入口按钮——删除"打开 Donkey"，新增"打开 Kimi Code Web"占位键，"进入"改名"打开"
  - EnterButtons 组件移除 Donkey 按钮及 enterDonkey 跳转逻辑，i18n 删除 `common.enterButtons.donkey` / `donkeyTitle` 键。
  - 新增"打开 Kimi Code Web"占位按钮（功能预留，无 onClick/跳转）：桌面版头部排在"打开 DrifterConsole"左侧；手机版汉堡菜单内（`<EnterButtons consoleFirst />`）排在其右侧——`consoleFirst` 语义由交换 donkey/console 改为交换 kimi/console。
  - 按钮文案"进入 DrifterConsole"→"打开 DrifterConsole"（zh），"Enter DrifterConsole"→"Open DrifterConsole"（en），其余词条不变。
  - 测试：`EnterButtons.test.tsx` 重写为 6 例（双键渲染、桌面默认顺序、手机 consoleFirst 顺序、Kimi 占位点击无动作、DC 扫描成功新开标签、扫描失败 alert），vitest 6/6 通过；全量 77 例中唯一失败的 ThemeSwitcher 用例为 Tony 基线被 main 合线回退的既有问题（另一会话修复中），与本次无关。
  - 涉及文件：`web_ui/frontend/src/components/EnterButtons.tsx`、`web_ui/frontend/src/components/Layout.tsx`、`web_ui/frontend/src/i18n/messages/common.ts`、`web_ui/frontend/src/components/EnterButtons.test.tsx`

## 2026-08-14 (17)

- feat(launcher): Donkey 菜单页手机版顶栏两行布局 + 英文版菜单标题对齐修复
  - 手机版（≤640px）顶栏改为两行：第一行与电脑版完全一致（logo 图标 → Donkey 标题 → GitHub 图标 → 版本号），第二行最左为浅色/跟随系统/深色切换键、最右为中文/English 切换键；实现为新增仅手机端显示的 `.headerBreak` 换行元素 + `@media (max-width:640px)` 内 `#themeTabs{margin-left:0}` / `#langTabs{margin-left:auto}`，桌面端布局零改动。
  - 英文版菜单 0/1 号标题（Drifter Console / Create Car）错位修复：根源是英文分类标签 Manage/Data/Drive/Filter/Train 宽度不一，中文版二字标签天然等宽无此问题；新增 `html[lang="en"] .catPill{width:70px;justify-content:center}` 仅对英文版固定分类 pill 等宽，中文版像素级不变，电脑版与手机版同效。
  - 验证：`py_compile` 通过；8091 临时实例 + Playwright 实测——英文版 0/1/2 号标题 x 坐标均为 162（修复前错位），中文版保持 137.1 不变；手机端 390px 下主题键 x=12（最左）、语言键 x=270（贴右边框）；桌面端顶栏仍为单行。中英文 × 桌面/手机四种组合截图确认。
  - 涉及文件：`donkeycar/launcher/server.py`

## 2026-08-14 (16)

- fix(launcher): systemd 单元改 `KillMode=process`，launcher 重启不再连坐杀死 drive 进程
  - 根因：`donkeydrifter-launcher.service` 此前用默认 `KillMode=control-group`，每次停止/重启 launcher（部署新代码、手工 restart）都会按 cgroup 整体回收，把经 launcher 启动的 `donkey web`（后端 8100 + 前端 5188）与 `manage.py drive` 一并杀掉，正在使用的 DonkeyDrifter 驾驶界面随即掉线且不会自动恢复（launcher 无重启后自动重拉 drive 的逻辑）；且 `manage.py drive` 的 WS 重连循环会拖住 SIGTERM，导致 stop 触发 90s 超时报 `Failed with result 'timeout'`。今日 17:05/17:29/17:47 三次重启均复现"进不去 DonkeyDrifter"。
  - 修复：`donkeycar/launcher/donkeydrifter-launcher.service` 新增 `KillMode=process`——停止/重启只向 launcher 主进程发信号，drive 子进程继续存活；下次 `POST /api/launch/drive` 仍按 `~/.donkeycar/drive.pid` 先杀旧进程再启动，不累积孤儿。顺带消除 stop 超时（不再等子进程退出）。
  - 已同步本机已安装单元 `~/.config/systemd/user/donkeydrifter-launcher.service` 并 `systemctl --user daemon-reload`（无需重启服务，下次 stop/restart 即生效）；实机验证：daemon-reload 后 `systemctl --user restart`，8090 数秒内恢复，`manage.py drive`（8100）与 vite（5188）进程全程存活、页面持续 200。
  - 测试：新增 `tests/test_launcher_service_unit.py`（断言 `KillMode=process`、保留 `Restart=always`、无 `control-group` 回退、unit 基本形态不变）。
  - 涉及文件：`donkeycar/launcher/donkeydrifter-launcher.service`、`tests/test_launcher_service_unit.py`（新增）

## 2026-08-14 (15)

- feat(web_ui): UI 语言首访自动跟随浏览器语言
  - `web_ui/frontend/src/i18n/index.tsx` 初始化顺序改为：localStorage 已存选择优先，无存则读取 `navigator.language`——`zh` 开头（zh-CN/zh-TW 等）用中文，其余一律英文；自动检测结果不落盘，仅用户手动切换时写入 localStorage `donkeydrifter.ui.lang` 并在后续访问优先生效（关机/重启后仍记住手动选择）。
  - 测试同步：`LanguageSwitcher.test.tsx` 扩为 5 项（中文浏览器默认中文、英文浏览器首访自动英文且不落盘、点击切换并持久化、恢复已存选择、已存选择优先于浏览器语言），新增 `setBrowserLanguage` mock 辅助；`FabActions.test.tsx` 默认中文用例补浏览器语言 mock 保持确定性。
  - 验证：`tsc -b --noEmit` 零错误、`vitest` 14 个文件 75/75 通过、`npm run build` 成功。
  - 涉及文件：`web_ui/frontend/src/i18n/index.tsx`、`web_ui/frontend/src/components/LanguageSwitcher.test.tsx`、`web_ui/frontend/src/components/FabActions.test.tsx`

## 2026-08-14 (14)

- fix(launcher,provisioning): 修复 Drifter Console 上看不到上位机 IP
  - 根因①：launcher 常驻 HOSTIP 上报（`server.py` `_report_hostip_to_esp32`，30s 周期）候选端口仅 `/dev/ttyACM0/1`、`/dev/ttyUSB0`，不覆盖本车 ESP32 配网串口 `/dev/ttyS6`（UART 直连），一个都不命中等于从没发过；且裸 `open()` 不配置 termios，按端口残留波特率（默认 9600）发送，固件 115200 收到全乱码。
  - 根因②：ModemManager 会探测 `ID_MM_CANDIDATE=1` 的串口并篡改 termios（实测车上 `/dev/ttyS6` 在 `manage.py` 持有期间被从 115200 改成 9600），`ProvisioningPart` 只在打开时配置一次，被篡改后持续乱码，HOSTIP 帧固件无法解析。
  - 修复：`server.py` 候选端口补 `/dev/ttyS6` 置顶；改为每次发送前 open → tcsetattr 115200 8N1（CLOCAL|CREAD、关 ONLCR 输出翻译）→ write → tcdrain → close，被篡改下一周期自愈；IP 探测由 `hostname -I` 简易解析换用 `provisioning.detect_lan_ip()`（VPN/TUN 感知，与配网模块同一逻辑）。`provisioning.py` `_write_line()` 独立串口模式发送前重新断言波特率（Arduino 共享串口不动，由 actuator 管理）。
  - 测试：新增 `donkeycar/tests/test_launcher_hostip.py` 11 例（端口优先级与回退、115200/8N1 标志位断言、无 IP 不触碰串口、端口全灭静默、写失败换口、无 termios 平台回退）；`test_provisioning.py` 补 2 例（独立模式重设波特率、Arduino 共享模式不动波特率）。
  - 验证：本地 pytest 相关 106 项通过；实机调用修复版上报后 ESP32 `/api/status` 出现 `host_ip=192.168.3.41`（本机 IP）；分支 CI 全绿。
  - 涉及文件：`donkeycar/launcher/server.py`、`donkeycar/parts/provisioning.py`、`donkeycar/tests/test_launcher_hostip.py`（新增）、`donkeycar/tests/test_provisioning.py`

- test(tui): 同步菜单名大写排版改动，修复 Tony CI 红
  - #88 把菜单功能名改为首字母大写（"drive"→"Drive"）后漏改 `test_main_menu_sixth_item_is_drive_page` 期望，Tony 主干 CI 持续红；期望值修正为 "Drive"。
  - 涉及文件：`donkeycar/tests/test_tui_menu.py`

## 2026-08-14 (13)

- feat(web_ui,launcher): 三端主题默认由深色改回"跟随系统"（DonkeyDrifter web_ui + Donkey launcher；Drifter Console 见 Firmware v1.7.67 / Firmware#49）
  - `web_ui/frontend/src/lib/theme.ts`：`readStoredTheme()` 无存储或存储值非法时回退由 `'dark'` 改回 `'system'`（跟随系统）；用户显式点选浅色/深色后仍以存储值为准。
  - `web_ui/frontend/index.html`：首屏防闪烁脚本默认改为 `'system'`，经 `matchMedia('(prefers-color-scheme: dark)')` 解析，matchMedia 不可用时回退深色。
  - `donkeycar/launcher/server.py`：三处默认值同步——首屏内联脚本（无存储/非法值一律 matchMedia 解析）、`let uiTheme = 'system'`、`initTheme()` 兜底 `stored = 'system'`。
  - `web_ui/frontend/src/components/ThemeSwitcher.test.tsx`：默认态断言同步翻转（默认激活"跟随系统"、默认跟随系统主题变化、非法存储值回退"跟随系统"）。
  - 验证：vitest 全量 73 项通过；Playwright 实测全新浏览器（无任何存储）系统浅色 → `theme-light`、系统深色 → `theme-mus4`，切换键激活态为"跟随系统"。

## 2026-08-14 (12)

- feat(launcher): 菜单页与启动中转页语言跟随浏览器自动检测
  - `donkeycar/launcher/server.py` 菜单页（MENU_HTML）：新增 `detectBrowserLanguage()`（`navigator.language` 小写后以 `zh` 开头→中文，其余一律→英文，异常兜底中文）；`readStoredLanguage()` 改为 localStorage `donkeydrifter.ui.lang` 显式选择优先、无存储时回退浏览器检测（原先无存储时硬编码中文）。用户手动切换仍写 localStorage 持久化、跨重启优先于自动检测——与 DD web_ui（Tony-webui-lang-autodetect 在制）和 DC 固件 v1.7.66 同一语义。
  - 启动中转页 `LAUNCH_DRIVE_HTML` 补自包含中英 i18n：经同一 localStorage 键读取显式选择、无存储跟随浏览器；「正在启动/启动失败/未知错误/网络错误」四条文案双语化并全部经 `t()` 渲染，`<html lang>` 动态设置。
  - 测试同步：新增 `tests/test_launcher_language_autodetect.py` 2 项（菜单页检测接线与回退语义、中转页双语字典对齐及 `t()` 全覆盖、无残留硬编码中文）。
  - 验证：新增 2 项 pytest 通过；临时实例（127.0.0.1:18090）实测 `/` 与 `/launch/drive` 均正确下发新代码；两页全部 `<script>` 块经 `node --check` 语法校验通过。
  - 涉及文件：`donkeycar/launcher/server.py`、`tests/test_launcher_language_autodetect.py`

## 2026-08-14 (11)

- feat(web_ui): 手机版/竖屏平板响应式适配（<1024px 与手机一致）
  - 根因修复：`index.html` viewport 由写死 `width=520` 改为 `width=device-width`；`index.css` 删除 `html,body,#root` 的 `min-width: 520px`（此前手机一律按 520px 排版再整体缩小，"显示不全"即由此而来）。
  - 页头（`Layout.tsx`）：<lg 改为汉堡菜单——logo+标题常驻，右侧仅保留 GitHub 图标与汉堡按钮；菜单面板内含 5 个导航项、"进入 Donkey"/"进入 DrifterConsole"按钮、主题/语言切换、版本徽章，路由切换自动收起。≥lg 桌面布局不变（与旧版构建同宽度截图逐像素比对一致）。新增 i18n 词条 `common.nav.menu`（中「菜单」/英 "Menu"）。
  - Drive 页：顶部工具栏（输入源/模式/模型/录制/计数）改 `flex-wrap` 允许换行。
  - SidePanel 抽屉：打开宽度由固定 `w-96` 改为 `min(24rem, 100vw-3.5rem)`，窄屏下触发按钮不再被推出屏外。
  - 网格与小布局：Trainer 标题行补 `flex-wrap`；LocalConfigForm/RemoteConfigForm/CarConnectorPage 共 5 处无前缀 `grid-cols-2` 改 `grid-cols-1 lg:grid-cols-2`；CarConnectorPage 任务日志长行补 `break-all`；PilotArena 当前数据卡片 `md:grid-cols-3`→`lg:` 并补 `min-w-0 break-all` 防长路径撑破；TubNavigator 图像区 `md:`→`lg:`、首尾帧按钮组 `grid-cols-4`→`grid-cols-2 lg:grid-cols-4`；TubEditor 工具条补 `flex-wrap`。
  - 验证：vitest 全量 73 项通过；`npm run build`（tsc+vite）通过；Playwright 实测 390×844（手机）/768×1024（竖屏平板）/1280×800（桌面）× 5 个路由共 15 组全部零横向溢出；dist 已部署 8100 供手机浏览器实测。
  - 涉及文件：`web_ui/frontend/index.html`、`web_ui/frontend/src/index.css`、`web_ui/frontend/src/components/Layout.tsx`、`web_ui/frontend/src/components/SidePanel.tsx`、`web_ui/frontend/src/components/TubEditor.tsx`、`web_ui/frontend/src/components/TubNavigator.tsx`、`web_ui/frontend/src/components/trainer/LocalConfigForm.tsx`、`web_ui/frontend/src/components/trainer/RemoteConfigForm.tsx`、`web_ui/frontend/src/i18n/messages/common.ts`、`web_ui/frontend/src/pages/CarConnectorPage.tsx`、`web_ui/frontend/src/pages/DrivePage.tsx`、`web_ui/frontend/src/pages/PilotArenaPage.tsx`、`web_ui/frontend/src/pages/TrainerPage.tsx`

## 2026-08-14 (10)

- feat(launcher): 菜单新增「Drifter Console」项（0 号置顶、常用），一键打开车上控制台
  - 新增 `donkeycar/launcher/dc_discovery.py`：Drifter Console 局域网发现模块。固件 v1.7.14 起默认禁用 mDNS/NetBIOS/LLMNR 名称发现（`DISABLE_WIFI_NAME_DISCOVERY`），无法依赖主机名，改为探测 `/api/status` 的 MUS4 特征字段（`version=`/`ap_ip=`）定位车辆：先探车辆 AP 固定地址 192.168.4.1，未命中再并行扫描本机所在 /24 网段（48 线程、单地址 0.6s 超时），结果缓存 60 秒。
  - `server.py` 新增 `POST /api/launch/dc` 返回 DC URL；menuItems 将 Drifter Console 编号 0 置顶（其余项编号不变）；键盘 0 由「返回上一页/关闭标签页」改为选中 0 号，删除 history.back()/window.close() 分支；帮助按键说明更新为数字键 0-10（中英 + HTML 兜底同步）。
  - `tui.py`「驾驶」分类新增 DrifterConsoleCommand（is_favorite=True，无需 mycar 目录），经同一发现模块定位后用默认浏览器打开；TUI 菜单编号不变（0 在 TUI 仍为退出）。
  - 验证：`POST /api/launch/dc` 实测 1.8s 返回 `http://192.168.3.46/`（`/api/status` 确认为车上 MUS4 v1.7.66）；Playwright 实测点击 0 号/按 0 键跳转 DC、按 1,0 选中 10 号；截图确认 0 号置顶排版。
  - 涉及文件：`donkeycar/launcher/dc_discovery.py`（新增）、`donkeycar/launcher/server.py`、`donkeycar/management/tui.py`

- feat(launcher): 菜单功能名排版改为首字母大写、空格分词
  - 规则：每个单词首字母大写，单词间用空格连接不再用下划线；"UI" 两字母全大写。11 项依次为 Create Car / Open / Clear Data / Backup Data / Restore Data / Drive / Drifter Console / Web / Donkey UI / Train Local / Train Online；网页菜单与 TUI 命令显示名同步修改。
  - 注：TUI 参数历史以功能名为键，改名后对应功能的历史参数会重置一次。
  - 验证：临时实例 + Playwright 截图实测 11 项名称渲染正确；TUI 菜单列表逐项核对一致。
  - 涉及文件：`donkeycar/launcher/server.py`、`donkeycar/management/tui.py`

## 2026-08-14 (9)

- feat(launcher): CWD 栏标签改为双语全称，不再用缩写
  - 中文由 "CWD" 改为「当前工作目录」，英文改为 "Current Working Directory"（i18n 词条 `cwd.label`）。
  - 验证：本机测试实例 + Playwright 截图实测中/英文显示正确。
  - 涉及文件：`donkeycar/launcher/server.py`

- feat(launcher): 删除页头 "DonkeyDrifter Web Launcher" 文字
  - 页头仅保留 logo + Donkey 标题 + GitHub 图标 + 版本徽章，右侧副标题文字及其 i18n 词条移除。
  - 验证：本机测试实例 + Playwright 截图实测页头渲染正常。
  - 涉及文件：`donkeycar/launcher/server.py`

- feat(launcher): 调整菜单常用项标记：去掉 createcar/clear_data，新增 donkey_ui/train_local
  - 网页菜单（`launcher/server.py` menuItems）：1 号 createcar、3 号 clear_data 的 favorite 改为 false；8 号 donkey_ui、9 号 train_local 改为 true；现常用项为 6/7/8/9/10（drive、web、donkey_ui、train_local、train_online）。
  - 终端 TUI（`management/tui.py`）对应 Command 的 is_favorite 同步修改，与网页菜单保持一致。
  - 验证：本机临时实例（8091）+ Playwright 截图实测菜单徽标渲染正确；8090 重启后抽查页面内容一致。
  - 涉及文件：`donkeycar/launcher/server.py`、`donkeycar/management/tui.py`

- feat(launcher): 精简帮助弹窗内容
  - 键盘操作分区删除「?：显示此帮助信息」「0：返回上一页」「ESC：关闭弹窗」三条（仅删帮助文案，键盘实际功能未动）。
  - 删除「说明」分区及其唯一一条「目前仅支持通过浏览器启动「驾驶」功能（选项 6）」；中英文 i18n 词条同步移除。
  - 帮助弹窗现仅保留「键盘操作」分区下数字键 1-10 选菜单一条。
  - 验证：本机临时实例 + Playwright 截图实测帮助弹窗渲染正确；8090 重启后线上页面无残留词条。
  - 涉及文件：`donkeycar/launcher/server.py`

## 2026-08-14 (8)

- feat(web_ui,launcher): 主题默认改为深色，"跟随系统"仅在用户显式点选后生效
  - 按用户要求调整默认：此前 DD web_ui / D launcher 无持久化选择时默认"跟随系统"（首屏即按系统偏好渲染）；现默认深色，matchMedia 系统主题解析与变化监听仅在用户点选"跟随系统"后才生效。DC（Drifter Console，Firmware 仓库）同款修改在同名分支 `Tony-theme-default-dark` 另行进行。
  - DD（web_ui）：`src/lib/theme.ts` `readStoredTheme()` 无存储或存储值非法时由回退 `'system'` 改为回退 `'dark'`（`'system'` 仍是合法持久化值）；`index.html` 首屏防闪烁内联脚本同步——无有效存储值直接取深色，仅存储值为 `'system'` 时才经 matchMedia 解析。
  - D（launcher）：`donkeycar/launcher/server.py` 三处默认由 `'system'` 改为 `'dark'`——首屏防闪烁内联脚本、`let uiTheme` 初值、`initTheme()` 的 stored 兜底值；两处注释同步更新。
  - 测试：`web_ui/frontend/src/components/ThemeSwitcher.test.tsx` 默认激活分段断言由"跟随系统"改为"深色"并补"默认挂载即应用 `theme-mus4` 皮肤"断言，未知存储值回退断言同步改为"深色"，新增"默认状态下系统主题变化不生效"用例；vitest 全量 73 项通过，`server.py` 通过 py_compile。
  - 涉及文件：`web_ui/frontend/src/lib/theme.ts`、`web_ui/frontend/index.html`、`web_ui/frontend/src/components/ThemeSwitcher.test.tsx`、`donkeycar/launcher/server.py`

## 2026-08-14 (7)

- feat(web_ui): 页头 "DonkeyDrifter" 标题左侧新增 logo 图标
  - 图标文件取自主目录 `logo.png`（经 MD5 比对与 Donkey 启动页 8090 的 `/favicon.png` 为同一文件），新增为 `web_ui/frontend/public/logo.png`，构建后随 dist 以 `/logo.png` 提供。
  - 样式对齐 Donkey 启动页 headerLogo：32×32（`w-8 h-8`）、`rounded-lg`(8px)、1px `#2b3441` 边框、与标题间距 12px（`gap-3`）、flex 垂直居中；页头高度与导航布局不变。
  - 验证：Playwright 实测 8100 实页深/浅双主题页头截图，图标显示与参考样式一致；`/logo.png` HTTP 200；`npm run build` 与 `vitest`（14 文件 72 用例）全部通过。
  - 涉及文件：`web_ui/frontend/src/components/Layout.tsx`、`web_ui/frontend/public/logo.png`（新增）

## 2026-08-14 (6)

- fix(web_ui): 控制参数滑块 thumb 加宽对齐最初 Safari 原生尺寸（24×16px 纯白椭圆）
  - 用户反馈 14×12px 版本比"最初"小、比例不对：最初版本（d3349014）未自定义 thumb，其尺寸由浏览器原生渲染决定。本机实测 Firefox 153 原生为 ~16px 圆形、Linux WebKit(WPE) 为 18px 圆形，均与用户描述的"宽大于高的白色椭圆"不符；最终查 WebKit 源码 `RenderThemeCocoa.mm` 确认 Safari 原生 thumb 硬编码尺寸为 `kDefaultSliderThumbWidth=24` / `kDefaultSliderThumbHeight=16`，即 24×16px 白色椭圆，与用户描述的最初样式一致（高度 16≈15.4 被认可、宽度 24>18 补齐差距）。
  - thumb 由 14×12px 改为 `w-[24px] h-[16px]`（纯白不透明 rounded-full 椭圆形状不变），居中 margin 按公式 (轨道 6px − thumb 16px)/2 更新为 `-mt-[5px]`；轨道样式（6px 锌色）未动。
  - 验证：Playwright Chromium + WebKit 双引擎实测 8100 实页（深/浅双主题），thumb 精确渲染 24.00×16.00、纯白 (255,255,255) 不透明、与轨道垂直居中偏差 0.00px、轨道 6.00px 未变；`npm run build` 与 `vitest`（14 文件 72 用例）全部通过。
  - 涉及文件：`web_ui/frontend/src/components/drive/ParameterPanel.tsx`

## 2026-08-14 (5)

- feat(launcher): 常用项标注由 `[*]` 改为「常用」，删除帮助面板星号说明行
  - 菜单常用项徽标文字由 `[*]` 改为「常用」（英文「Common」），紫色徽标样式不变，经 i18n 词条 `menu.favorite` 随语言切换。
  - 帮助面板「说明」分组删除"带 [*] 标记的为常用功能"一行（中英文词条同步移除）。
  - 验证：本机测试实例 + Playwright 截图实测中/英文菜单徽标与帮助面板，无 JS 报错。
  - 涉及文件：`donkeycar/launcher/server.py`

## 2026-08-14 (4)

- feat(launcher): Donkey 菜单页接入 Drifter Console 全套控件、浅色主题与页头徽章
  - 右下角帮助小点：逐字复刻 DC 的 FAB 簇——18px 发光小点点击展开 🌐 语言球（向上）与 ? 帮助球（向左），帮助面板锚定右下角（× 关闭、点遮罩关闭），保留 ESC/? 键盘交互；原居中帮助弹窗移除。
  - 顶栏右侧新增 DC langTabs 胶囊分段控件：浅色/跟随系统/深色 三态主题 + 中文/English 语言切换。
  - 浅色主题整套配色对齐 DC/DD 浅色版（背景 `#eef1f5`、白渐变卡片、强调色 `#0c9bd6`、语义色浅色变体 绿 `#1fae6b`/琥珀 `#b57d0e`/红 `#e5484d`/紫 `#b14ae0`）；主题落 `<html data-theme>`，localStorage key `donkeydrifter.ui.theme`，"跟随系统"经 matchMedia 实时解析并监听；head 内联脚本防首屏闪烁。
  - i18n 走 `data-i18n` 属性扫描（textContent/aria-label/title），菜单项、分类 pill、帮助面板、启动遮罩文案全部双语；localStorage key `donkeydrifter.ui.lang`。
  - 页头 "DonkeyDrifter Web Launcher" 右侧新增 GitHub 图标（SVG 与 DD `GitHubLink.tsx` 逐字一致，新标签页打开 DonkeyDrift 仓库）与版本徽章（DD VersionBadge 样式，版本源与 DD 后端 `/api/config/version` 同为 `donkeycar._version.__version__`）；删除底部"输入编号选择功能，?帮助，0退出"提示行及其 CSS/i18n 词条。
  - 验证：本机测试实例 + Playwright 8 场景截图（深/浅 × 中/英、FAB 展开、帮助面板、语言菜单、跟随系统+浅色系统偏好）全部正确，页面无 JS 报错。
  - 涉及文件：`donkeycar/launcher/server.py`

- fix(launcher): 修复 Safari 标签页图标显示为首字符"1"而非头盔 logo
  - 根因（两层）：① Safari 固定标签页不用 PNG favicon，需专用 mask-icon（单色 SVG），缺失时按访问地址首字符显示符号（IP 访问显示"1"）；② 2026-08-14 (2) 为破 Chrome 缓存给图标链接加的 `?v=N` 查询串触发 WebKit 图标处理异常——日志显示 Safari 成功拉到图标（200）仍回退首字符符号，而 DD/DC 均为无参数 `/favicon.png` 且工作正常。
  - 修复：用 cv2 从 `logo.png` 描摹黑色头盔线条生成单色 mask-icon SVG（`fill-rule=evenodd` 保留镂空细节）；生成 180×180 `apple-touch-icon.png` 与多尺寸 `favicon.ico`（16/32/48）；`_serve_favicon` 泛化为 `_serve_icon` + `_ICON_FILES` 路由表（正确 Content-Type + 补 `Last-Modified`，与 Vite 行为一致）；所有图标链接去掉查询串与 DD/DC 对齐，取代 (2) 的 `?v=2` 方案。
  - 验证：本机测试实例四个图标 URL 均返回 200 与正确 Content-Type；SVG 描摹经浏览器放大渲染目检与原 logo 一致。
  - 涉及文件：`donkeycar/launcher/server.py`、`donkeycar/launcher/donkey_favicon.svg`（新增）、`donkeycar/launcher/donkey_touch_icon.png`（新增）、`donkeycar/launcher/donkey_favicon.ico`（新增）

## 2026-08-14 (3)

- fix(launcher): Donkey 菜单页容器去掉 900px 限宽，全宽贴合浏览器两边
  - 问题：`MENU_HTML` 的 `.container` 原为 `max-width:900px; margin:0 auto`，宽屏浏览器下页面左右两侧大片空白，与 DonkeyDrifter / Drifter Console 随浏览器宽度贴合两边的全宽设计语言不一致。
  - 修复：`.container` 改为 `width:100%; margin:0`，页头、CWD 栏、菜单面板、底部提示随浏览器宽度整行铺满（保留 body 12px 边距）。
  - 验证：本机 8091 端口测试实例 + Playwright 截图实测，1920px 宽屏下菜单整行铺满到两边，800px 窄视口下排版正常无溢出。
  - 涉及文件：`donkeycar/launcher/server.py`

## 2026-08-14 (2)

- fix(launcher): 修复 Donkey 页浏览器标签页 favicon 不显示 + 页头新增 logo 图标
  - 根因：浏览器将早期"该页无图标"的状态缓存在本地 favicon 数据库中（重启系统不会清除），导致服务端虽已正确提供图标，标签页仍不显示。
  - 修复：两处 HTML 模板（`MENU_HTML`、`LAUNCH_DRIVE_HTML`）的 favicon 链接改为 `/favicon.png?v=2`，URL 变化强制浏览器重新拉取，绕过旧缓存；favicon 响应增加 `Cache-Control: no-cache`。
  - 新增 `/favicon.ico` 路由，与 `/favicon.png` 共用同一 PNG（即 projects 主文件夹的头盔 logo，MD5 `82ddb5cf…`）。
  - 菜单页页头 Donkey 标题左侧新增 32px 可见 logo（`.headerLogo`，复用 `/favicon.png`），圆角描边样式与菜单序号徽标一致。
  - 验证：本地测试实例实测页面输出正确、`/favicon.png?v=2` 与 `/favicon.ico` 均返回 200 且字节与 logo.png 一致。
  - 涉及文件：`donkeycar/launcher/server.py`

- fix(web_ui): 滑块恢复为 #47 用户确认的 14×12px 纯白椭圆 thumb（撤销 #71 的原生回退）
  - 用户确认"最初的椭圆形"= #47 的自定义纯白椭圆（14×12px rounded-full）；#71 按字面恢复 pre-#43 原生 thumb 后在 Chrome 渲染为半透明圆环（可见轨道），非用户所要。
  - 恢复 #68 状态：`h-3 bg-transparent` + 轨道伪元素 `h-1.5 mt-[3px]` + thumb `w-[14px] h-[12px] bg-white rounded-full border-none -mt-[3px]`（居中公式 (6−12)/2=−3px）。
  - 涉及文件：`web_ui/frontend/src/components/drive/ParameterPanel.tsx`

## 2026-08-14

- fix(web_ui): 控制参数滑块恢复最初的原生样式（用户指示"直接复制最初的白色小点和轨道"）
  - ParamSlider 的 input 恢复为最初未改动版本：`w-full h-1.5 bg-zinc-800 rounded-lg appearance-none cursor-pointer`（input 自身即轨道，thumb 完全原生渲染），移除全部 `::-webkit-slider-thumb` / `::-webkit-slider-runnable-track` 等伪元素自定义样式。
  - 与最初版本唯一差别：`accent-cyan-500` → `accent-white`，保证任何浏览器下 thumb 都是纯白（Safari 下两者均渲染为白色原生椭圆）。
  - 实测（Playwright Chromium + WebKit）：该布局下原生 thumb 与轨道中心偏差 0.0px，无白色背景条（input 背景已被 bg-zinc-800 覆盖），thumb 渲染在轨道之上。
  - 验证：`npm run build` 与 `vitest`（13 文件 61 用例）全部通过。
  - 涉及文件：`web_ui/frontend/src/components/drive/ParameterPanel.tsx`

- fix(web_ui): 滑块 input 补 `bg-transparent`，消除白色背景条（用户所见"第三根线"）
  - 根因（实测验证）：Chrome/Safari 对 `appearance:none` 的 range input 默认绘制**白色背景**，上一版把 input 高度从 6px 改为 12px 且未覆盖背景后，深色面板上出现一条 12px 白色横条，轨道嵌在其中，视觉上成了"三根线"，白色 thumb 叠在白条上也难以辨认形状。
  - 修复：input 增加 `bg-transparent`；thumb 保持 `w-[14px] h-[12px]` 纯白椭圆（即 #47 用户认可的"最开始的椭圆形"尺寸）不变。
  - 验证：Playwright Chromium + WebKit 双引擎截图对比，加 `bg-transparent` 后白色横条消失，只剩锌色轨道（原始"两根线"观感）+ 居中白色椭圆 thumb；`npm run build` 与 `vitest`（13 文件 61 用例）全部通过。
  - 涉及文件：`web_ui/frontend/src/components/drive/ParameterPanel.tsx`

## 2026-08-14 (1)

- feat(web_ui): 新增 MUS4 Light 浅色皮肤并接入主题切换(切换按钮 47ee39fb 随本分支一并合入)
  - 新皮肤 `web_ui/frontend/src/themes/theme-light.css`:与深色皮肤 `theme-mus4.css` 同源同构,以 `html.theme-light` 前缀覆盖 Tailwind 工具类;色板直接对标固件自带浅色主题(`Firmware/MUS4_FW/libraries/mus4_web/src/WebConsoleAssets.h` 的 `html[data-theme="light"]` 与 `CHART_THEMES.light`)——页面 `#eef1f5`、面板 `#fff` + `135deg #fff→#edf1f6` 渐变 + 细框 `#ccd5df`,状态文字/细框/图表线用固件浅色饱和色(蓝 `#0c9bd6`、绿 `#1fae6b`、红 `#e5484d`、琥珀 `#d99a17`),FILL 实色填充语言(蓝 `#5cc8ff` 等 + 近黑文字 `#061019`)保持不变;深色皮肤所有颜色逐字节未动。
  - 主题设施 `web_ui/frontend/src/lib/theme.ts`:localStorage 持久化(key `donkeydrifter.ui.theme`)、`<html>` 皮肤 class 切换、`useResolvedTheme()` 订阅钩子(canvas/图表配色用);`web_ui/frontend/index.html` 内联脚本首屏前应用主题防闪烁(跟随系统经 matchMedia 解析);`web_ui/frontend/src/components/ThemeSwitcher.tsx` 接入真实切换;"跟随系统"经 `matchMedia('(prefers-color-scheme: dark)')` 实时解析并监听系统主题变化自动跟随。
  - canvas/图表/内联样式/Tailwind 任意值类等皮肤 CSS 覆盖不到的 JS 配色全部改为主题感知(深色值逐字节保留在三元分支中):`drive/TelemetryChart.tsx`、`TubEditor.tsx`、`pages/PilotArenaPage.tsx`、`FabActions.tsx`、`EnterButtons.tsx`、`drive/DriveModeSelector.tsx`、`drive/ModelSelector.tsx`、`drive/InputSourceSelector.tsx`、`drive/VideoStream.tsx`、`TubNavigator.tsx`、`ui/Button.tsx`。
  - 测试同步:`ThemeSwitcher.test.tsx` 新增皮肤 class 应用/挂载恢复/跟随系统解析/系统主题实时跟随等 7 个用例;`drive/DriveModeSelector.test.tsx` 新增浅色配色切换用例;vitest 全量 14 文件 72 用例通过,`tsc -b` 与 `vite build` 通过,Playwright 5 页 × 深浅双主题截图复核。
  - `theme-mus4.css` 仅更新文件头注释(皮肤机制说明),无样式改动。

## 2026-08-12 (13)

- fix(web_ui): 滑块 thumb 改为 14×12px 纯白椭圆并精确垂直居中于轨道
  - 根因（实测验证）：WebKit/Blink 在轨道被自定义样式后，将原生 thumb 的**顶边对齐轨道顶边**，导致 thumb 中心比轨道中心低 (thumb高−轨道高)/2（Chromium 实测偏下 4.9px，WebKit 实测偏下 6.9px），上一版仅靠 `h-3` + 轨道 `mt-[3px]` 无法修正。
  - 修复：thumb 用自定义样式 `w-[14px] h-[12px] bg-white rounded-full border-none`（横向椭圆，与 Safari/macOS 原生 thumb 形状一致，纯白不透明完全遮挡轨道），居中 margin 按公式计算：`margin-top = (轨道高 6px − thumb 高 12px) / 2 = -3px`，非试凑值。
  - 验证：Playwright Chromium + WebKit 双引擎截图像素级测量，thumb 中心与轨道中心偏差均为 0.0px；`npm run build` 与 `vitest`（13 文件 61 用例）全部通过。
  - 涉及文件：`web_ui/frontend/src/components/drive/ParameterPanel.tsx`

## 2026-08-12 (12)

- fix(web_ui): 滑块 thumb 垂直居中于轨道
  - input 高度从 `h-1.5`（6px）改为 `h-3`（12px）容纳原生 thumb；轨道仍 `h-1.5`（6px）但加 `mt-[3px]` 在 12px 空间中垂直居中，thumb 原生渲染（`accent-white`）在 12px 空间中自然居中于轨道。
  - 涉及文件：`web_ui/frontend/src/components/drive/ParameterPanel.tsx`

## 2026-08-12 (11)

- fix(web_ui): 滑块 thumb 恢复原生渲染，仅将轨道移到独立伪元素层
  - 移除全部自定义 `::-webkit-slider-thumb` / `::-moz-range-thumb` 样式（多轮尝试均未匹配原生形状/大小）。
  - 保留 `accent-white`（原生 thumb：形状/大小/位置完全不变，纯白色）。
  - 轨道样式从 input 背景移到 `::-webkit-slider-runnable-track` / `::-moz-range-track` 伪元素，确保轨道画在 thumb 下方而非覆盖其上。
  - 涉及文件：`web_ui/frontend/src/components/drive/ParameterPanel.tsx`

## 2026-08-12 (10)

- fix(web_ui): 滑块 thumb 宽度从 16px 缩至 14px（w-4 → w-3.5），高度/位置不变
  - 涉及文件：`web_ui/frontend/src/components/drive/ParameterPanel.tsx`

## 2026-08-12 (9)

- fix(web_ui): 滑块 thumb 改为 16×12px 椭圆形匹配 Safari 原生渲染
  - PR #55 的 `w-3 h-3`（12×12px）是正圆形，且不加 margin 在 Safari 中位置不对。
  - 用户浏览器（Safari/macOS）原生 thumb 是椭圆形（宽大于高），改为 `w-4 h-3`（16×12px）+ `rounded-full`（椭圆）+ `-mt-[3px]`（垂直居中：(12-6)/2=3px）。
  - 涉及文件：`web_ui/frontend/src/components/drive/ParameterPanel.tsx`

## 2026-08-12 (8)

- feat(launcher): Donkey 菜单页采用 Drifter Console 设计语言
  - `MENU_HTML` 完全重写为 DC 暗色仪表盘风格：背景 `#101318`、`system-ui` 字体、DC headerRow（h1 "Donkey" + version 副标题）、DC panel（`#171c24` bg + `#2b3441` border）、菜单项从 table 改为 DC state card（`linear-gradient` + `#344154` border）、分类标签用 DC 语义色 pill（管理=cyan, 数据=green, 驾驶=amber, 筛选=purple, 训练=red）、编号用 Consolas monospace cyan 徽章、DC reconnect overlay、DC dialog 风格帮助弹窗。
  - `LAUNCH_DRIVE_HTML`：`<title>` 改为 "Donkey"，添加 favicon link。
  - `do_GET` 新增 `/favicon.png` 路由 + `_serve_favicon()` 方法。
  - 新增 `donkeycar/launcher/donkey_favicon.png`：使用 projects 原有头盔 PNG 图标（与 `287205692.png` 一致）。
  - 涉及文件：`donkeycar/launcher/server.py`、`donkeycar/launcher/donkey_favicon.png`

## 2026-08-12 (7)

- fix(web_ui): 修正滑块 thumb 尺寸为 12×12px 匹配原生渲染
  - PR #53 的 `w-3 h-2`（12×8px）尺寸过小且加了不必要的 `-mt-px` 偏移，与原生 thumb 形状不符。
  - 通过 Playwright 截图对比确认：原生 thumb 约 12px 圆形、Chrome 在 `appearance: none` 下自动居中、无需手动 margin。
  - 本次改为 `w-3 h-3 rounded-full bg-white border-none`，不加 margin，与原生渲染尺寸/位置/形状一致。
  - 涉及文件：`web_ui/frontend/src/components/drive/ParameterPanel.tsx`

## 2026-08-12 (6)

- fix(web_ui): 修复滑块 thumb 无法遮挡轨道的问题（渲染层级分离）
  - 问题根因：`bg-zinc-800` 直接画在 `<input>` 元素背景上，可能与原生 thumb 的渲染层级冲突，导致轨道穿透 thumb 显示。
  - 将轨道样式从 input 背景移到 `::-webkit-slider-runnable-track` / `::-moz-range-track` 伪元素，确保轨道作为独立层绘制在 thumb 下方。
  - thumb 使用自定义 `::-webkit-slider-thumb` / `::-moz-range-thumb`：`w-3 h-2 rounded-full bg-white border-none -mt-px`（12×8px 椭圆形、垂直居中、纯白不透明），完全遮挡下方 6px 轨道。
  - 涉及文件：`web_ui/frontend/src/components/drive/ParameterPanel.tsx`

## 2026-08-12 (5)

- fix(launcher): 菜单页检测 `#drive` hash 自动启动 DonkeyDrifter
  - Drifter Console 固件 v1.7.62 起，"进入 DonkeyDrifter"按钮改为 `<a href="http://<ip>:8090/#drive" target="_blank">`，与"进入 Donkey"使用相同的 `/` 路径（仅 hash 不同），规避 Safari 无法加载 `/launch/drive` 的问题。
  - `donkeycar/launcher/server.py`：`MENU_HTML` 初始化代码检测 `location.hash === '#drive'`，自动调用 `launchDrive()` 启动驾驶。
  - 涉及文件：`donkeycar/launcher/server.py`

- feat(web_ui): 添加进入 Donkey 和进入 DrifterConsole 按钮
  - 新增 `EnterButtons` 组件，样式与 Drifter Console 的 otaButton 一致。
  - 进入 Donkey：打开 `http://<host>:8090/` Launcher。
  - 进入 DrifterConsole：扫描局域网 ESP32 设备并打开 Web Console。
  - 后端新增 `/connector/discover_console` 端点。
  - 布局：GitHub 图标右侧、语言切换键左侧。
  - 涉及文件：`web_ui/frontend/src/components/EnterButtons.tsx`、`EnterButtons.test.tsx`、`Layout.tsx`、`i18n/messages/common.ts`、`services/api.ts`、`web_ui/backend/routers/connector.py`、`web_ui/backend/tests/test_connector.py`

- feat(launcher): Donkey 菜单页采用 Drifter Console 设计语言
  - `MENU_HTML` 完全重写为 DC 暗色仪表盘风格：DC panel + state card 菜单项 + 语义色 pill 分类标签 + DC reconnect overlay + DC dialog 帮助弹窗。
  - `LAUNCH_DRIVE_HTML`：title 改为 Donkey，添加 favicon link。
  - `do_GET` 新增 `/favicon.png` 路由 + `_serve_favicon()` 方法。
  - 新增 `donkey_favicon.png`（200×200 cyan D 图标）。
  - 涉及文件：`donkeycar/launcher/server.py`、`donkeycar/launcher/donkey_favicon.png`

## 2026-08-12 (4)

- fix(web_ui): 控制参数滑块拖拽点改为纯白色（仅改颜色，不改形状）
  - 移除 PR #47 添加的全部自定义 `::-webkit-slider-thumb` / `::-moz-range-thumb` 样式（改变了原生椭圆形），改为 `accent-white`：浏览器原生渲染形状完全不变，仅将 accent-color 从 `#5cc8ff`（MUS4 主题覆写后的 accent-cyan-500）改为 `#ffffff` 纯白。
  - 涉及文件：`web_ui/frontend/src/components/drive/ParameterPanel.tsx`

## 2026-08-12 (3)

- fix(web_ui): 控制参数滑块拖拽点改为纯白不透明椭圆形
  - 上一版（#45）恢复 `accent-cyan-500` 浏览器原生渲染后，原生 thumb 仍透出下方深色轨道。
  - 本次使用自定义 `::-webkit-slider-thumb` / `::-moz-range-thumb` 样式：`w-3.5 h-3 rounded-full bg-white`，椭圆形（14×12px）、垂直居中（无 `-mt-1` 偏移）、纯白不透明，完全遮挡下方轨道。
  - 涉及文件：`web_ui/frontend/src/components/drive/ParameterPanel.tsx`

## 2026-08-12 (2)

- fix(launcher): `/launch/drive` 跳转页等待 vite 就绪后再重定向
  - 背景：POST `/api/launch/drive` 启动 `donkey web`（vite 开发服务器）时会先杀旧进程再启新进程，POST 立即返回后页面立即重定向到端口 5188，但新 vite 需数秒才就绪，导致 Safari 显示"无法连接服务器"。
  - `donkeycar/launcher/server.py`：`LAUNCH_DRIVE_HTML` 的 JS 改为先轮询前端 URL（`fetch` + `mode:'no-cors'`，最多 30 次 × 1s = 30s），就绪后再 `window.location.href` 跳转；等待期间显示进度计数器 `(N/30)`。
  - 涉及文件：`donkeycar/launcher/server.py`

- fix(web_ui): 恢复 Drive 页面控制参数滑块为浏览器原生样式
  - 上一版（#43）为滑块添加了自定义 `::-webkit-slider-thumb` / `::-moz-range-thumb` 样式（`w-3.5 h-3.5 rounded-full -mt-1 shadow-[0_0_0_2px_#09090b]`），导致拖拽点由原生椭圆形变成正圆形、垂直方向偏上、且 shadow 环仍透出轨道。
  - 本次移除全部自定义 thumb 样式，恢复为 `accent-cyan-500` 浏览器原生渲染：拖拽点恢复为椭圆形、垂直居中、完全不透明（看不到下方轨道）。
  - 涉及文件：`web_ui/frontend/src/components/drive/ParameterPanel.tsx`

## 2026-08-11 (10)

- fix(web_ui): Drive 页面控制参数面板三个显示问题修复
  - 滑块拖拽点透出轨道：白色拖拽点（`::-webkit-slider-thumb` / `::-moz-range-thumb`）添加 `shadow-[0_0_0_2px_#09090b]`，用面板背景色（zinc-950）在拖拽点周围生成 2px 实心环，遮住背后深色轨道（zinc-800），拖拽点保持纯白。
  - "重置默认"按钮文字换行：ParameterPanel 宽度从 `max-w-[320px]` 加宽到 `max-w-[360px]`（内边距 `px-3` 不变，按钮到边框距离不变）；三个按钮文本各自包裹 `<span className="whitespace-nowrap">` 双重保险防止换行。
  - 导出/导入图标大小不一致：三个图标（RotateCcw / Download / Upload）从 Tailwind `w-3 h-3` 类改为 lucide-react `size={12}` prop，统一尺寸设置方式。
  - 涉及文件：`web_ui/frontend/src/components/drive/ParameterPanel.tsx`、`web_ui/frontend/src/pages/DrivePage.tsx`

## 2026-08-11 (9)

- feat(launcher): 新增 GET `/launch/drive` 端点，返回极简跳转 HTML 页面
  - 背景：Drifter Console（ESP32 Web Console）的"进入 DonkeyDrifter"按钮原先用 `location.href` 导航到 POST-only 的 `/api/launch/drive`，GET 请求返回 404；且跨域 fetch 会被浏览器 CORS 拦截。
  - `donkeycar/launcher/server.py`：`do_GET` 新增 `/launch/drive` 路由，返回 `LAUNCH_DRIVE_HTML` 页面；页面加载后自动 fetch POST `/api/launch/drive`（同源），拿到 drive URL 后 `window.location.href` 重定向到 Drive 页面。Drifter Console 侧改为 `window.open('http://'+ip+':8090/launch/drive','_blank')` 在新标签页打开。

## 2026-08-11 (8)

- feat(launcher): 输入 6 后在新标签页打开 Drive 页面，保留 Launcher 菜单
  - 此前按 6 后 `window.location.href` 直接在当前标签页跳转，Launcher 菜单被替换掉。
  - `donkeycar/launcher/server.py`：`launchDrive()` 中改为 `window.open(url, '_blank')` 在新标签页打开；若被弹窗拦截器阻止则回退到当前页跳转。

## 2026-08-11 (7)

- fix(web_ui): DrivePage 在非安全上下文下 `crypto.randomUUID()` 崩溃导致"Something went wrong"
  - 问题：通过局域网 IP（非 localhost、非 HTTPS）访问 Drive 页面时，`crypto.randomUUID()` 不可用（返回 undefined），`createDriveClientId()` 调用时抛 TypeError；其 catch 块再次调用同一 API，异常未被捕获，传播到 React ErrorBoundary 显示"Something went wrong"。
  - `web_ui/frontend/src/services/api.ts`：新增 `generateUuid()` 辅助函数，优先使用 `crypto.randomUUID()`，不可用时回退到 `crypto.getRandomValues()`（非安全上下文也可用）；替换 `createDriveClientId()` 和 `createDriveWebRtcSession()` 默认参数中的 2 处 `crypto.randomUUID()` 调用。

## 2026-08-11 (6)

- fix(tubplot): 修复 Ubuntu 上 Tub 数据图表不显示--matplotlib 自动检测图形会话 DISPLAY 并切换 TkAgg 后端
  - 问题：`donkey tubplot` / `donkey tubhist` / `donkey cnnactivations` 在 Ubuntu 上运行时 `plt.show()` 不弹窗。根因是 matplotlib 在 `DISPLAY` 未设置时（SSH、Web 后台子进程等）默认回退到 `agg` 非交互式后端。
  - `donkeycar/management/base.py`：新增 `_ensure_display_and_backend()`（检测当前后端为 `agg` 时尝试切换 `TkAgg`）和 `_detect_graphical_display()`（从 `/proc/<pid>/environ` 读取 Xwayland/Xorg 进程的 `DISPLAY` 和 `XAUTHORITY`，支持 Wayland 下 Xwayland）；在 `ShowPredictionPlots`、`ShowHistogram`、`ShowCnnActivations` 三个类的 pyplot 导入前调用。
  - `mycar/manage.py`（本机）：菜单选项 4 和 Web 控制台启动 tubplot 时为子进程设置 `DISPLAY=:0`。
  - 验证：`donkey tubplot`（无 `--noshow`）GUI 窗口正常弹出（进程阻塞等待关闭）；`donkey tubhist` 同上且正确保存 PNG；`pytest test_tubplot` 通过。

## 2026-08-11 (5)

- feat(web_ui): DonkeyDrifter 页面 header 新增版本号显示，放在 GitHub 图标左侧
  - 背景：Drifter Console（ESP32 Web Console）已有版本号显示，DonkeyDrifter Web UI 缺失；用户要求参考 DC 样式补上。
  - `web_ui/backend/routers/config.py`：新增 `GET /version` 端点，从 `donkeycar._version.__version__` 返回 `{"version": "0.1.2"}`。
  - `web_ui/frontend/src/services/api.ts`：新增 `getVersion()` 异步函数调用 `/config/version`。
  - `web_ui/frontend/src/components/VersionBadge.tsx`（新）：版本徽章组件，挂载时请求版本号，加载中/出错时不渲染，正常时以 `text-zinc-500 text-xs uppercase tracking-wider` 样式显示 `v{version}`（参考 DC 的 `.version` 样式）。
  - `web_ui/frontend/src/components/Layout.tsx`：在 `<GitHubLink />` 左侧放置 `<VersionBadge />`。
  - 测试同步：`web_ui/backend/tests/test_config.py` 新增 `test_get_version_returns_version_string`；`web_ui/frontend/src/components/VersionBadge.test.tsx`（新）含 3 项用例（渲染版本号含 v 前缀、加载中不渲染、出错不渲染）。
  - 验证：后端 2/2 通过，前端 VersionBadge 3/3 通过，全套 54/54 通过。

## 2026-08-11 (4)

- fix(launcher): 新增孤儿进程清理--通过 pkill 按进程名搜索杀掉所有 donkey web / manage.py drive 进程
  - 背景：PID 文件方式只能杀掉最后一次启动的进程；如果用户在终端多次启动 DonkeyDrifter（或直接运行 `donkey web` 未写 PID 文件），旧进程会成为孤儿占用硬件资源。
  - `donkeycar/launcher/server.py`：新增 `_kill_orphaned_donkey_processes()`，使用 `pkill -f "donkey web"` 和 `pkill -f "manage.py drive"` 先 SIGTERM 后 SIGKILL 清理所有匹配进程；`_launch_drive()` 在 `_kill_previous_drive_processes()` 之后调用该函数作为兜底。
  - 验证：4 项测试全部通过（PID 文件杀进程、孤儿进程清理、5 次反复点击循环、混合场景）。

## 2026-08-11 (3)

- fix(launcher): 每次启动 drive 前强制杀掉上一次的进程，不再返回 already_running
  - 问题：此前 Launcher 检测到自己跟踪的进程仍在运行时直接返回 `already_running` 而不杀掉重启，导致用户反复点击"进入 DonkeyDrifter"或菜单输入 6 时无法清理旧进程（可能占用摄像头等硬件资源）。
  - `donkeycar/launcher/server.py`：`_launch_drive()` 移除 `already_running` 早退逻辑，改为每次调用都先执行 `_kill_previous_drive_processes()`（通过 `~/.donkeycar/drive.pid` 追踪并 SIGTERM→SIGKILL），再清理 launcher 内部进程引用，然后启动新进程。
  - 验证：代码逻辑检查通过（无 already_running、仅一次 kill 调用）；服务重启后 API 正常响应。

## 2026-08-11 (2)

- fix(launcher): Launcher 服务启动时通过串口向 ESP32 报告本机 IP（HOSTIP|<ipv4>），配合 Firmware v1.7.57 按钮动态获取 IP
  - `donkeycar/launcher/server.py`：新增 `_get_local_ip()`（优先返回 192.168.x.x 局域网 IP，排除 VPN/TUN 接口）、`_report_hostip_to_esp32()`（尝试 /dev/ttyACM0、/dev/ttyACM1、/dev/ttyUSB0 写入 HOSTIP 帧）、`_hostip_reporter_loop()`（每 30 秒上报一次的后台线程）、`_start_hostip_reporter()`；`run_server()` 启动时调用后者拉起 daemon 线程。
  - 说明：此为 best-effort 机制；当 `manage.py drive` 运行时，其 `ProvisioningPart` 会通过 Arduino 共享串口正确上报 HOSTIP，Launcher 的独立串口写入仅在没有车辆进程时作为补充。

## 2026-08-11

- feat(launcher): 新增 `donkeycar/launcher/` 模块--浏览器端 DonkeyDrifter 启动服务，无需打开终端即可从 ESP32 Drifter Console 一键进入 DonkeyDrifter
  - 背景：此前进入 DonkeyDrifter 需在终端输入 `donkey` 再输入 `6`，启动 `donkey web` + `manage.py drive` 两个子进程。新方案在宿主机上运行常驻 Launcher 服务（端口 8090），ESP32 Web Console 的"进入 donkey"/"进入 DonkeyDrifter"按钮直接跳转到该服务。
  - `donkeycar/launcher/server.py`：基于标准库 `http.server` 的轻量 HTTP 服务（无 Flask/FastAPI 依赖）。`GET /` 提供仿 TUI 菜单页面（dark theme、rich 风格表格、10 项菜单与 tui.py 一致、键盘数字选择）；`GET /api/status` 返回进程状态 JSON；`POST /api/launch/drive` 启动 `donkey web`（指定 `--backend-port` + `--frontend-port`，不带 `--open`）和 `manage.py drive`（注入 `DRIVE_API_SERVER_URL` 环境变量），PID 写入 `~/.donkeycar/drive.pid`，返回前端 URL（`http://<host>:<frontend_port>/#/drive`）。
  - `donkeycar/launcher/__main__.py`：入口点，支持 `--port`（默认 8090）和 `--host`（默认 0.0.0.0）参数。
  - `donkeycar/launcher/donkeydrifter-launcher.service`：systemd 用户服务模板，使用 conda 环境 Python，`WorkingDirectory=/home/dkc/projects/mycar`，`Restart=always`。
  - 前端页面 JS：键盘 1-9/10 选择菜单项（与终端一致），输入 6 触发 `/api/launch/drive` POST 并重定向；URL 中 `localhost` 替换为 `window.location.hostname` 以支持远程设备访问。
  - 安装方式：`cp donkeydrifter-launcher.service ~/.config/systemd/user/ && systemctl --user enable --now donkeydrifter-launcher`，`loginctl enable-linger dkc` 开机自启。
  - 验证：服务启动正常，`GET /` 返回菜单 HTML，`GET /api/status` 返回正确 JSON；systemd 用户服务 active (running)。

## 2026-08-10

- fix(cli): `donkey web`/`donkey drive` 自动打开浏览器前等待前端端口就绪，修复 TUI 选项 6/7 启动后浏览器打开"无法连接"页面的问题
  - 根因：`_launch_web_ui()` 拉起 Vite 前端进程后立刻 `webbrowser.open()`，Vite 需数秒才开始监听，浏览器在端口未监听时打开即显示无法连接且不会自动恢复（VS Code "View in Browser" 弹窗在端口监听后才出现，故点击总能正常打开）。
  - `donkeycar/management/base.py`：`Web` 新增 `_wait_for_port_ready()`（TCP 轮询本机端口直至可连接，默认 30s 超时）与 `_open_browser_when_frontend_ready()`（先等前端端口就绪再开浏览器；超时仍打开并打印警告，退化为旧行为由用户自行刷新）；`Web.run()` 与 `Drive.run()` 的 `--open` 路径统一改走该等待；`Drive._wait_for_backend_ready()` 复用 `_wait_for_port_ready()` 实现。
  - 测试同步：`donkeycar/tests/test_web_command.py` 的 `test_web_command_opens_requested_route` 补 `_wait_for_port_ready` monkeypatch（避免真实 socket 等待），新增 3 项用例（`_wait_for_port_ready` 对监听/关闭端口的探测、等待前端端口后再开浏览器、等待超时仍打开浏览器兜底）；`donkeycar/tests/test_drive_command.py` 新增 `test_drive_run_waits_for_frontend_port_before_opening_browser`。
  - 验证：相关 30 项测试全部通过；真实拉起 `donkey web --open` 端到端验证——浏览器打开回调在 Vite 就绪后才触发，打开瞬间该 URL 已返回 HTTP 200，退出时子进程清理正常。

## 2026-08-08

- fix(test): 修复配网循环韧性回归测试在 macOS CI 上的时序抖动（main 分支 run #198 失败）
  - 背景：main 分支 CI（macos-latest 任务）报 `donkeycar/tests/test_provisioning.py::TestProvisioningPartUpdateResilience::test_loop_continues_after_unexpected_exception` 失败（`assert 3 > 3`）——用例固定 `sleep(0.5)` 后断言循环调用超过 3 次，macOS runner 线程启动慢时 0.5s 内只跑了 3 次循环（ubuntu 与本地正常）。
  - `donkeycar/tests/test_provisioning.py`：改为轮询等待（`monotonic()` 5s 超时、20ms 间隔），循环跑过前 3 次异常调用后再 shutdown，不再依赖固定时长 sleep；测试意图（循环兜住异常继续运行）与断言不变。
  - 验证：该用例本地连跑 5 遍通过；`pytest donkeycar/tests/test_provisioning.py` 94 项全部通过。
- feat(web_ui): Web UI 全站中英文国际化（i18n）：默认中文（逐字保留现有中英混排界面），可一键切换为全英文界面，语言选择持久化、关机重启后保留
  - 新增 `web_ui/frontend/src/i18n/`：`index.tsx` 提供 `LanguageProvider`、`useTranslation()` hook 与供普通模块（services/stores）使用的独立 `t()`；支持 `{var}` 插值，回退链为 当前语言 → zh → key 本身；语言选择写入 localStorage `donkeydrifter.ui.lang`，首次访问默认 `zh`。`messages/` 下按 10 个命名空间组织字典（common/fab/tubnav/tubeditor/trainer/arena/connector/drive/driveviz/drivehooks），共 427 对 zh/en 词条，zh 侧逐字镜像现有界面，en 侧为完整英文翻译。
  - `web_ui/frontend/src/main.tsx` 挂载 `LanguageProvider`；顶栏 `LanguageSwitcher.tsx` 由占位改为真实切换；右下角 `FabActions.tsx` 语言菜单改接 i18n 上下文（两处切换等效），帮助弹窗全部文案走 `fab.*` 字典。
  - 全站 40+ 源文件（pages/components/hooks/services）的用户可见字符串——含标题、按钮、label、placeholder、aria-label、title、alt、canvas fillText、图表 legend、alert/confirm/toast/setError 及状态枚举→显示映射——全部改走 `t()`；品牌名、后端数据值（模型名/tub 名/路径/错误 message）、协议枚举值、`<kbd>` 键名、单位按约定不译。
  - 顺带修复（工作中发现）：`pages/PilotArenaPage.tsx` 模型类型加载失败分支改用 `getApiErrorMessage`（原直接渲染英文 `error.message`，与全页其他 5 处不一致）；`components/drive/VideoStream.tsx` 删除被重复注册一遍的 MJPEG 淡出 `useEffect`；`tubEditor.restoreTitle` 快捷键提示由双反斜杠 `(\\)` 修正为单 `\`；`SimulatorConfig` toast 与 `FileBrowserModal` 的关闭按钮补 `aria-label`（新增 `common.close` 词条）。
  - 测试同步：`components/LanguageSwitcher.test.tsx` 重写为 3 项用例（默认中文激活、点击切换并持久化、重新挂载恢复选择）；新增 `components/FabActions.test.tsx` 2 项用例（默认中文渲染、持久化 en 时英文渲染）；其余测试因 zh 逐字镜像原界面无需改动。验证：`tsc -b --noEmit` 零错误、`vitest` 54/54 通过、`npm run build` 通过；脚本核对 427 对词条 zh/en 完全对等、代码引用 key 无一缺失、无残留硬编码界面文案（注释与 console 除外）。

- feat(web_ui): MUS4 皮肤固化为永久主题并新增顶栏 GitHub 链接与语言切换组件（此前未提交界面统一改动，随本次一并入库）
  - `web_ui/frontend/index.html`：`<html>` 硬设 `class="theme-mus4"`；`web_ui/frontend/src/main.tsx` 无条件引入 `themes/theme-mus4.css`（不再存在运行时主题切换器）。
  - `web_ui/frontend/src/themes/theme-mus4.css`：文档头重写为"永久主题"约定，并补齐 ESP32 Drifter Console 的填充/线框视觉语言说明与对应规则（选中态实心 `#5cc8ff` + 近黑文字、状态色绿/黄/红/灰线框等）。
  - 新增 `web_ui/frontend/src/components/GitHubLink.tsx`（+ `GitHubLink.test.tsx`）：顶栏 GitHub 仓库链接图标；新增 `web_ui/frontend/src/components/LanguageSwitcher.tsx`（初版为占位组件，本次已接通真实切换，见上条）。
  - 测试同步：`GitHubLink.test.tsx` 2 项用例通过。

- feat(web_ui): 右下角帮助入口改为复刻 ESP32 Drifter Console 的 FAB 组合（发光圆点开关 + 语言球 + 帮助球 + 语言菜单 + 帮助弹窗），并移除底部页脚
  - 新增 `web_ui/frontend/src/components/FabActions.tsx`（替代 `web_ui/frontend/src/components/HelpModal.tsx`）：1:1 复刻 ESP32 `WebConsoleAssets.h` 的 `.fabToggle`（18px 发光青点、双层辉光阴影、hover 放大 1.18 倍）、`.fabActions` 展开动画（语言球上飞 56px、帮助球左飞 56px、.18s 过渡）、`.langFab`（46px 蓝球 🌐）/ `.helpFab`（46px 青球深色粗体 ?）、`.langMenu`（中文/English 菜单、选中高亮、选择持久化到 localStorage `donkeydrifter.ui.lang`）与 `.helpModal`（右下角锚定、`#5cc8ff` 边框渐变面板）；document 级点击收起行为与 ESP 一致。帮助弹窗中的快捷键列表内容保持 DonkeyDrifter 独有（播放控制 / 时间轴导航 / 选择与图表）。
  - 弹窗关闭按钮 × 与 Drifter Console「功能说明」弹窗统一为幽灵样式（28px 透明底 + `#a1a1aa`，hover `#27272a` 底白字）。
  - `web_ui/frontend/src/components/Layout.tsx`：移除底部页脚行（`<footer>` 品牌文字行）；`HelpModal` 引用替换为 `FabActions`。
  - `web_ui/frontend/src/themes/theme-mus4.css`：移除旧的 help 按钮颜色覆盖段（组件已内置 ESP 样式，覆盖段会破坏一致外观）。
  - 验证：`npm run check`（tsc）与 `npm run test`（vitest）通过；Playwright 截图核对收起 / 展开 / 语言菜单 / 帮助弹窗四态外观。

## 2026-08-07

- fix(provisioning): 配网后台线程异常防护与上位机 IP 停报诊断日志
  - 背景（实车排查）：ESP32 经 HTTP OTA 重启后，manage.py 进程的 HOSTIP 周期上报曾长时间静默停止（线程存活、串口 fd 正常、日志无任何记录），只能等进程自愈或重启；为根因定位与兜底防护做两处加固。
  - `donkeycar/parts/provisioning.py`：`update()` 两个后台循环（独立串口模式 / Arduino 共享模式）循环体加 `try/except Exception`，异常经 `logger.exception` 记录后继续运行，线程不再因未捕获异常静默死亡；`_maybe_report_host_ip()` 新增 `_host_ip_skip_count` 计数——`detect_lan_ip()` 连续探测失败时按「首次 + 每 30 次」限频输出 WARNING 告警，恢复时输出 INFO 日志（含此前连续跳过次数）。
  - 测试同步：`donkeycar/tests/test_provisioning.py` 新增 `test_no_ip_detected_warns_rate_limited_and_recovers`（限频告警与恢复日志）与 `TestProvisioningPartUpdateResilience::test_loop_continues_after_unexpected_exception`（循环连续抛异常后线程仍存活、上报仍执行）。
  - 验证：`pytest donkeycar/tests/test_provisioning.py` 94 项全部通过。

- refactor(web_ui): UI 品牌名从 `DonkeyDrifter Web UI` 统一简化为 `DonkeyDrifter`
  - 前端：`web_ui/frontend/index.html` 浏览器标签页标题改为 `DonkeyDrifter`；`web_ui/frontend/src/components/Layout.tsx` 页脚品牌文字同步修改（顶部导航本来即为 `DonkeyDrifter`，无需改动）。
  - 后端：`web_ui/backend/main.py` FastAPI `title` 改为 `DonkeyDrifter`，根路径两条 JSON 提示消息改为 `DonkeyDrifter is running`。
  - CLI：`donkeycar/management/tui.py` TUI 选项 6 的启动提示文案「将启动 DonkeyDrifter 的 Drive 标签页」同步修改。
  - 测试同步：`web_ui/backend/tests/test_branding.py`（标题与根消息断言）、`donkeycar/tests/test_web_ui_branding.py`（index.html 标题断言）更新为新名称；验证两组测试全部通过（2 + 3 passed）。`CHANGELOG.md` 与 `docs/` 中的历史记录保持原样未动。

- feat(web_ui): 移除 Web UI 的 Calibrate 校准功能，舵机/电调 PWM 校准统一在 ESP32 Drifter Console（Web Console）中进行
  - 前端：删除 `web_ui/frontend/src/pages/CalibratePage.tsx`（5 个 PWM 滑杆校准页面）；`web_ui/frontend/src/App.tsx` 移除 `/calibrate` 路由与 `CalibratePage` 懒加载；`web_ui/frontend/src/components/Layout.tsx` 移除顶部导航 Calibrate 入口；`web_ui/frontend/src/services/api.ts` 移除 `sendCalibrate()`。
  - 后端：`web_ui/backend/routers/drive.py` 移除 `CalibrateRequest` 模型与 `POST /api/drive/calibrate` 端点（原实现向车端 WebSocket 下发 `type=calibrate` 消息）。
  - 文档：`docs/guide/web-drive-console-user-guide.md` 移除「校准页面」章节、导航表 Calibrate 行、API 表 `/calibrate` 行及文件结构中的 `CalibratePage.tsx`，新增简短「校准」说明指向 ESP32 Drifter Console 与 `donkey calibrate --channel` CLI。
  - 验证：后端 `python -m pytest tests -q` 70 项全绿；前端 `npm run test` 47 项全绿、`npm run check`（tsc）无错误、`npm run lint` 0 errors（2 个既有 warning 与本次无关）。

- fix(cli): 第二次启动 `donkey drive` 时自动杀掉上一次启动的进程，释放摄像头等硬件资源，避免旧进程占用硬件导致车端离线
  - 新增 PID 记录文件 `~/.donkeycar/drive.pid`：`donkeycar/management/base.py` 与 `donkeycar/management/tui.py` 各提供一组 `_read_drive_pid_file()` / `_write_drive_pid_file()` / `_remove_drive_pid_file()` / `_kill_previous_drive_processes()` 辅助函数；`Drive.run()`（CLI）与 TUI 选项 6 `DriveCommand` 在启动新进程前读取 PID 文件，先 SIGTERM 优雅终止、0.5s 后对仍存活进程 SIGKILL，随后删除 PID 文件。
  - 只精确杀掉 PID 文件中记录的进程（前端 / 后端 / 车端三个子进程），不按端口扫杀，不会误杀其他程序；进程已不存在时静默跳过。本次启动成功后写入新的三个 PID；后端就绪超时或正常 Ctrl+C 退出时清理 PID 文件。
  - 影响范围：CLI `donkey drive` 命令与 TUI 选项 6（DriveCommand）。
  - 测试同步：`donkeycar/tests/test_drive_command.py` 的 `_FakeProcess` 补 `pid` 属性（原用例未随 PID 记录功能更新而失败）；`test_drive_run_spawns_three_processes_and_injects_env` 将 `_DRIVE_PID_FILE` monkeypatch 到临时目录，避免测试读写真实 `~/.donkeycar/drive.pid` 误杀实车进程。验证：`test_drive_command.py` / `test_tui_drive.py` / `test_tui_menu.py` 共 21 项全部通过。

- fix(web_ui): 移除前端右下角的 TRAE SOLO badge
  - `web_ui/frontend/package.json`：移除 devDependency `vite-plugin-trae-solo-badge`；`web_ui/frontend/vite.config.ts`：移除 `traeBadgePlugin` 的 import 与插件配置（dark / bottom-right / prodOnly / 点击跳转 trae.ai）。

- fix(ci): 修复 "Python package and test DonkeyDrifter" 工作流持续失败——裸 pytest 收集范围、mamba 弃用、可选依赖缺失与过时断言四类问题，CI 恢复可用（PR #11，已合并 main）
  - 新增根级 `pytest.ini`（仅 `testpaths = donkeycar/tests tests`）：裸 `pytest` 不再收集 `web_ui/`，与后端契约测试的独立依赖隔离，也避免误收集 `web_ui/` 根目录的临时调试脚本。
  - `.github/workflows/python-package-conda.yml`：删除 `mamba-version: "*"`（mamba 在 macOS runner 上触发 codesign 错误导致建环境失败，默认 conda 已足够）；新增 "Run backend contract tests" 步骤（`cd web_ui/backend && pip install -r requirements.txt && python -m pytest tests -q`），后端契约测试正式纳入 CI。
  - `web_ui/backend/requirements.txt` 末尾补充 `httpx2`（starlette TestClient 的 HTTP 客户端依赖，此前后端测试环境缺包报错）。
  - 测试适配（均为测试代码落后于既有实现、实现侧无回归，仅改测试）：
    - `tests/test_auth_part.py` 整文件重写，适配 AuthPart 惰性初始化（`setup()` 已在 `8427cf5d` 刻意移除），17 项通过。
    - `donkeycar/tests/test_serial2.py` 适配四态状态机，34 项通过。
    - `donkeycar/tests/test_tui_drive.py` 三处端口断言 8000→8100（`ee5439e1` 的有意变更），10 项通过。
    - 可选依赖缺失时跳过而非报错：`test_dgym_reconnect.py` 增加 `pytest.importorskip("gym_donkeycar")`、`test_torch.py` 模块级 importorskip torch 与 pytorch_lightning、`test_train.py` fastai_linear 用例 importorskip fastai。
    - `web_ui/backend/tests/test_branding.py` 标题断言更新为 'DonkeyDrifter Web UI'、根路径按前端 dist 是否存在分支断言（品牌名当日晚些时候再次简化为 `DonkeyDrifter`，断言随之更新，见上方 refactor 条目）；`test_provisioning.py` monkeypatch 目标改为 `donkeycar.parts.provisioning`、缺 ssid 期望码 400→422；后端契约 70 项全部通过。
  - 验证：本地 donkey 环境全量裸 `pytest`（`donkeycar/tests` + 根级 `tests/`）478 passed, 16 skipped 全绿。
- chore(repo): 解除 `web_ui/frontend/dist/` 编译产物的版本追踪（7 个历史遗留文件 `git rm --cached`，本地文件保留；`dist` 本就在 `web_ui/frontend/.gitignore` 中，此后新产物不再入库）。

## 2026-08-06

- feat(web_ui): Calibrate 页面新增 RC Channels 实时面板，与 ESP32 Drifter Console 双向同步（后端 WiFi 直连 ESP32，不动固件、无需车端 manage.py 在跑）
  - 链路：后端作为 WS 客户端直连 ESP32 遥测端口（`ws://<host>:81/`，~60Hz 二进制帧 'M4'/v2），解析出 RC Channels 字段（ch1..ch6 各通道脉宽、sd/ed 输出 duty、sm/mm 转向/油门中点、tl/tu 油门上下限、mode/park/vol）缓存并节流（200ms，对齐 ESP32 UI 的 RC DOM 刷新）广播给浏览器；浏览器下发的 `SERVO_MID`/`MOTOR_MID`/`THROTTLE_MIN`/`THROTTLE_MAX` 命令经后端 HTTP `POST /api/cmd?target=web` 转发 ESP32（首次自动 `AUTH:`，密码可配，默认为空）。两个 UI 以 ESP32 固件为唯一数据源，任一侧修改经遥测广播同步到另一侧，双向同步天然成立。
  - 后端新增 `web_ui/backend/routers/esp32.py`：`Esp32Link` 单例管理到 ESP32 的 WS 重连循环（3s 退避、配置变更 kick 立即重连）、遥测解析 `parse_telemetry_frame()`（`struct '<4BIIIHhh6fBB6H4h2fBB2f4H2h'` 与固件 `WebTelemetry.cpp::pushWifiWebSocketData()` 逐字段对齐）、命令白名单（仅 4 条校准命令，正则严格校验）、浏览器 WS 通道与空闲释放（浏览器全部断开 30s 后释放 ESP32 连接——固件仅允许 2 个并发 WS 客户端）；路由 `GET /api/esp32/status`、`GET/POST /api/esp32/config`、`POST /api/esp32/command`、`WS /api/esp32/ws`，挂载于 `web_ui/backend/main.py`。连接配置（host/password）持久化到 `esp32_link.json`（目录约定同 `drive_params.json`：DONKEY_CAR_DIR → ~/mycar → backend/data），默认 host `mus4-esp.local`（固件默认 AP SSID `MUS4-ESP` 的 mDNS 名），可用 `ESP32_HOST` 环境变量覆盖。
  - 前端新增 `web_ui/frontend/src/hooks/useEsp32Rc.ts`（连 `/api/esp32/ws`，处理 `esp32_state` 快照与 `esp32_rc` 广播，3s 自动重连，命令 100ms latest-value-wins 节流）与 `web_ui/frontend/src/components/calibrate/RcChannelsPanel.tsx`——1:1 复刻 ESP32 UI 的 RC Channels 面板：6 通道网格（CH4 Mode 黄色高亮边框、窄屏 3 列）、OUT Steering/Throttle 行、Mid S/Mid T（Set 按钮把当前 OUT 值设为中点）、Min T/Max T 滑杆（Min T 上限=Mid T、Max T 下限=Mid T 动态跟随，量程 4915-9830），样式沿用固件 rcCell 配色（#0d1219/#2b3441/#8fa1b5）；滑杆拖动期间用本地值避免遥测回跳。面板头部含连接状态点、主机设置（保存并重连）与手动重连按钮。`web_ui/frontend/src/services/api.ts` 新增 `Esp32RcTelemetry`/`Esp32Status` 类型与 `getEsp32Status`/`getEsp32Config`/`setEsp32Config`/`sendEsp32Command`/`getEsp32WebSocketUrl`。`web_ui/frontend/src/pages/CalibratePage.tsx` 顶部集成该面板；原有 5 个 PWM 滑杆（面向 PCA9685 直驱车型）保留不变。
  - 测试同步：新增 `web_ui/backend/tests/test_esp32.py` 13 个契约用例（路由挂载经 `collect_route_paths`、帧解析含坏 magic/短帧拒绝、配置持久化与非法 host 拒绝、命令白名单/首次 AUTH/ACK/NACK/认证失败 502/不可达 502、WS 快照与遥测广播）；前端新增 `src/hooks/useEsp32Rc.test.tsx` 与 `src/components/calibrate/RcChannelsPanel.test.tsx` 共 7 用例（标签渲染、Set 按钮下发 SERVO_MID/MOTOR_MID 当前 OUT 值、滑杆节流命令、Max T 下限跟随 Mid T、离线禁用控件）。
  - 验证：后端 `python -m pytest tests -q` 83 项全绿；前端 `npm run test` 54 项全绿、`npm run check` 无错误、`npm run lint` 0 errors（2 个既有 warning 与本次无关）、`npm run build` 成功；另用伪 ESP32（websockets + http.server）做实链路冒烟：二进制帧→浏览器广播、AUTH→命令 ACK、空闲自动释放连接全部符合预期。待实车联调（需 ESP32 在线时打开 Calibrate 页验证真实遥测与命令回环）。

- refactor(web_ui): 移除 UI 皮肤切换功能，Web UI 只保留 DonkeyDrifter 自身皮肤
  - 删除 `web_ui/frontend/src/components/SkinSwitcher.tsx`（顶栏 `Drifter Console UI` / `DonkeyDrifter Web UI` 分段切换按钮）及其测试 `SkinSwitcher.test.tsx`、`web_ui/frontend/src/store/useUiPrefsStore.ts`（zustand 持久化皮肤状态）、`web_ui/frontend/src/themes/theme-mus4.css`（MUS4/ESP32 Drifter Console 皮肤样式表）。
  - `web_ui/frontend/src/components/Layout.tsx`：移除 SkinSwitcher 渲染与 `theme-mus4` class 切换副作用；`web_ui/frontend/src/main.tsx`：移除 theme-mus4.css 导入；`web_ui/frontend/src/components/drive/DriveModeSelector.tsx`：清理引用 theme-mus4.css 的过期注释（`data-mode`/`mode-active` 钩子保留，仍被测试使用）。
  - 验证：`npm run test`（vitest 8 文件 47 用例全部通过）、`npm run check`（tsc 无错误）、`npm run lint`（0 errors，2 个既有 warning 与本次无关）。
  - 配套：ESP32 固件仓库（`Firmware/MUS4_FW`）同步移除 Web Console 的 DonkeyDrift 皮肤与切换按钮，两边各自只保留自己的 UI。

- fix(provisioning): 修复 TUN 模式 VPN 运行时 ESP32 Drifter Console HOST 分页显示错误上位机 IP（198.18.0.1，ESP32 不可达）的问题
  - 根因：`donkeycar/parts/provisioning.py` 的 `detect_lan_ip()` 用 UDP socket connect `8.8.8.8` 做路由查询取默认出口 IP；Clash Meta/mihomo 等 TUN 模式 VPN 会劫持默认路由到虚拟接口（本机 `Meta` 接口，198.18.0.1/30，属 198.18.0.0/15 基准测试网段伪装的假 IP），内核应答的源地址即为 VPN 假 IP，经 `HOSTIP|<ipv4>` 帧上报后 ESP32 Web Console Network 卡片 HOST 分页显示 198.18.0.1 而非真实局域网地址 192.168.3.41。
  - 修复：`detect_lan_ip()` 改为分级探测——① UDP 路由查询结果（默认出口 IP）是 RFC1918 私有地址**且不位于虚拟接口上**时直接返回（无 VPN/分流 VPN 的常见路径，行为不变）；② 出口被 VPN 劫持或 UDP 查询失败（离线局域网）时，先经 `_physical_default_iface()` 解析 `ip route show default` 找残留的物理网关默认路由（mihomo auto-route、OpenVPN def1、wg-quick 策略路由均会保留高 metric 的物理默认路由），取其接口上的 RFC1918 地址；③ 物理默认路由被完全移除时，用 `_select_lan_ip()` 从 `_enum_inet_entries()`（解析 `ip -4 -o addr show`）的接口地址表中选择——跳过回环与虚拟接口（docker/br0/br-/lxdbr/veth/tun/tap/wg/Clash Meta 等，见 `_VIRTUAL_IFACE_RE`），优先物理命名接口（wl*/en*/eth*/usb*/bond*）；④ 仍无结果保留旧行为返回默认出口地址（公网直连兼容），最后回退主机名解析。新增 `_is_rfc1918()` 统一判定 10/8、172.16/12、192.168/16，显式排除 198.18/15（VPN 假 IP）、100.64/10（CGNAT/Tailscale）、169.254/16（链路本地）。
  - 关键分支：UDP 查询结果为 RFC1918 时须先确认其接口不在 `_VIRTUAL_IFACE_RE` 之列——全隧道 WireGuard/OpenVPN 会把 10.x 隧道地址分到 wg0/tun0 并劫持默认路由，只看地址段会把隧道 IP 报给 ESP32（与 198.18.0.1 同一故障模式）。
  - 测试同步：`donkeycar/tests/test_provisioning.py` 的 `TestDetectLanIp` 全部改为 hermetic 风格（`_mock_udp`/`_mock_net` 辅助 mock socket 与两个 `ip` 命令解析函数），含 2 个 VPN 劫持回归用例（198.18 假 IP、RFC1918 隧道地址）；新增 `TestIsRfc1918`（11 个参数化地址判定）、`TestSelectLanIp`（物理优先于靠前非虚拟、跳过虚拟接口、lxdbr0/br0 网桥与 bond0 命名、非虚拟兜底、无可用地址 5 用例）、`TestEnumInetEntries`（`-o` 格式解析含 veth `@ifN` 后缀剥离、命令失败 2 用例）、`TestPhysicalDefaultIface`（TUN 劫持下认出残留物理默认路由、跳过虚拟网关路由、仅虚拟默认返回 None、命令失败 4 用例）。
  - 验证：本机复现环境（wlp1s0=192.168.3.41 + Meta=198.18.0.1）下 `detect_lan_ip()` 返回 192.168.3.41，`_physical_default_iface()` 正确认出 wlp1s0；`pytest donkeycar/tests/test_provisioning.py` 92 项全部通过。另经多视角对抗评审（correctness/test-quality/compat 三视角 + 逐条反驳验证）确认并修复了全隧道 VPN 绕过、网桥命名缺口、优先级未被测试锁定等残余问题。


## 2026-08-04

- feat(web_ui): 驾驶页模式选择器按 ESP32 Drifter Console 模式卡片配色，一种颜色代表一种模式（手动=绿 `#39d98a`、半自动=琥珀 `#ffcc66`、全自动=蓝 `#5cc8ff`）
  - `web_ui/frontend/src/components/drive/DriveModeSelector.tsx`：`MODE_OPTIONS` 为每个模式增加 `activeClass`（默认皮肤为对应模式色的 20% 底 + 同色文字，替代原先三模式统一的 cyan 激活态）；按钮新增 `data-mode` 属性与激活时的 `mode-active` 标记类，供主题精确定位每个分段。
  - `web_ui/frontend/src/themes/theme-mus4.css`：原先把所有激活分段统一覆盖为蓝色实心填充的规则，改为按 `button.mode-active[data-mode=...]` 分别填充绿/琥珀/蓝 + 黑色加粗标签（沿用 Drifter Console `.netTabs.active` 的选中态语言），hover 色分别为 `#74e4ad` / `#ffdb94` / `#8bdcff`；配色与既有固件模式徽标 `data-rc-mode` 规则一致。
  - 测试：新增 `web_ui/frontend/src/components/drive/DriveModeSelector.test.tsx` 4 个用例（渲染/点击回调/三模式激活色类/disabled），`npm run check`（tsc）与 vitest 全部通过。


## 2026-08-03

- fix(ci): 修复后端契约测试在 FastAPI 0.141 下的两处失败（`test_main_registers_arena_router`、`test_main_registers_connector_router`，macOS + Ubuntu 双红）
  - 根因：`web_ui/backend/requirements.txt` 未锁定版本，CI 当日拉到 fastapi 0.141.1；该版本 `include_router` 改为惰性挂载，`app.routes` 中存私有 `_IncludedRouter` 条目（无 `.path` 属性）而非展平后的路由，按 `{route.path for route in main.app.routes}` 遍历路由表的两处契约测试抛 `AttributeError`（2 failed / 68 passed）。本地环境仍为 fastapi 0.136.3 旧行为，故本地全绿、CI 独红。
  - 修复：新增 `web_ui/backend/tests/conftest.py::collect_route_paths()`，鸭子类型兼容两代 FastAPI——路由条目有 `.path` 直接收集；无 `.path` 但有 `original_router`（0.141+ 惰性挂载）则携带 `include_context.prefix` 递归展开嵌套路由。两处测试改用该辅助函数，不断言 FastAPI 内部结构。
  - 验证：venv 复现 CI 依赖（fastapi 0.141.1 + starlette 1.3.1）——未修复时两测试复现 CI 同款 `AttributeError`，修复后 70 passed；本地 fastapi 0.136.3 下亦 70 passed。


- fix(ci): 修复 "Python package and test DonkeyDrifter" 两处测试失败（PR #14 合并后 CI 变红）
  - 删除 `test_project_metadata.py::test_agent_docs_describe_donkeydrifter_migration_contract`：该用例读取仓库根的 `AGENTS.md`/`CLAUDE.md`，而 agent 说明文件已按约定移出版本控制（本地保留、`.gitignore` 排除），CI 环境不存在这两文件必然 FileNotFoundError（macOS + Ubuntu 双红）；迁移契约已由 `test_docs_include_compatibility_and_attribution_guides`（`docs/guide/donkeycar-compatibility.md`）覆盖。
  - 修复 `test_tui_restore.py::test_get_data_cache_dir`（仅 macOS 红）：`/var` 是 `/private/var` 的符号链接，`Path.cwd()` 返回解析后物理路径，期望值比较前对 `mkdtemp()` 结果补 `os.path.realpath()`。


- feat(provisioning): `ProvisioningPart` 周期向 ESP32 上报本机局域网 IP（`HOSTIP|<ipv4>` 帧）——配套 MUS4 固件 v1.7.39，Drifter Console Network 卡片 HOST 分页显示上位机 IP
  - `donkeycar/parts/provisioning.py` 新增 `detect_lan_ip()`：UDP socket connect 外部地址做路由查询（不实际发包）取默认出口 IPv4，过滤 127.x，失败回退主机名解析，均失败返回 None。
  - `ProvisioningProtocol` 新增 `build_host_ip(ip)` 构建 `HOSTIP|<ipv4>` 上行帧（Linux → ESP32，与既有 `STATUS|`/`OK|`/`FAIL|` 同通道）。
  - `ProvisioningPart` 新增 `host_ip_report`（默认 True）与 `host_ip_report_interval`（默认 10 秒）参数及 `_maybe_report_host_ip()` 节流上报：首次循环立即上报，之后每周期重新探测 IP（DHCP 换地址自愈），独立串口模式与 Arduino 共享串口模式的 `update()` 循环均已接入；ESP32 重启丢失运行时状态后 10 秒内自动恢复显示。
- fix(provisioning): 修复 `ProvisioningPart.run_threaded()` 签名不接收 inputs 传参导致整车崩溃的潜伏 bug
  - 场景：`Vehicle.update_parts()` 以 `p.run_threaded(*inputs)` 调用线程 Part，而 manage.py 注册该 Part 时带 `inputs=['provisioning/trigger']`；旧签名 `run_threaded(self)` 拒收位置参数抛 `TypeError`，Vehicle 主循环首次迭代即退出（此前 `PROVISIONING_ENABLED` 默认为 False，从未实车触发）。
  - 修复：`run_threaded(self, trigger=None)` 与 `run()` 对齐，接受可选 trigger dict 并支持手动触发配网；非 dict / None 输入安全忽略。
- 同步更新 `donkeycar/tests/test_provisioning.py`：新增 13 个用例（`detect_lan_ip` 四条路径、`build_host_ip` 帧构建、上报节流/禁用/无 IP 行为、`run_threaded` trigger 回归三条），全文件 64 项测试全部通过。
- 实车验证：mycar 启用 `PROVISIONING_ENABLED=True` 后重启 manage.py，ESP32（v1.7.39）`/api/status` 显示 `host_ip=192.168.3.41` 且 `host_ip_age_s` 每 ~10 秒刷新。


## 2026-08-02

- feat(tui): TUI `open` 命令在仅有一个有效项目时自动打开（PR #5，已合并 main）
  - `OpenProjectCommand.execute()`（`donkeycar/management/tui.py`）新增单项目分支：扫描 `~/projects` 后若恰好只有 1 个有效项目（含 `manage.py` + `myconfig.py`），打印提示并直接调用 `_change_to_project()` 切换进入，显示成功面板后按回车返回菜单，不再要求输入编号。
  - 0 个项目时保留"未找到有效项目"提示；多个项目时保留原有编号手动选择流程，行为均不变。
  - 启动前的 `_auto_open_project()` 原有单项目自动打开逻辑不变。
- 同步更新 `donkeycar/tests/test_tui_project_selection.py`：新增 2 个用例（单项目自动打开且不要求输入编号、多项目仍手动选择编号），全文件 11 项测试全部通过。
- feat(tui): `drive` 命令未进入项目时不再拦截，仅有一个项目时自动进入后再打开 Web Console
  - `DriveCommand.execute()`（`donkeycar/management/tui.py`）移除非 mycar 目录的红色拦截：扫描 `~/projects` 后若恰好只有 1 个有效项目，打印提示并自动调用 `_change_to_project()` 切换进入，再照常进入命令预览与确认流程。
  - 0 个或多个项目时显示黄色提示"仍将打开 Web Console 驾驶控制台，但不会启动车辆进程（manage.py）"，流程继续而不再直接退出；已在有效项目内时行为不变。
- 同步更新 `donkeycar/tests/test_tui_project_selection.py`：新增 3 个用例（单项目自动进入并记录 last_project、无项目时不拦截且不切目录、多项目时不自动进入），全文件 14 项测试全部通过。
- feat(tui): `web` 命令启动 Web UI 后自动打开浏览器
  - `WebUICommand.get_command_line()`（`donkeycar/management/tui.py`）追加 `--open`（含无 bundled 路径分支）：启动前后端后自动打开浏览器直达 Web UI 首页，不再需手动输入地址。`drive` 命令此前已带 `--open --route /drive`，`donkey_ui` 为 Kivy 桌面窗口不涉及。
- 同步更新 `donkeycar/tests/test_tui_web_command.py`：原有用例增加 `--open` 断言，新增无 bundled 路径分支用例；连同项目选择测试共 16 项全部通过。
- feat(web_ui): 顶栏新增"切换 UI 风格"分段选择条——点选分段即可切换 MUS4 Web Console（ESP32 页面）皮肤或 Donkey 默认皮肤，仅换视觉风格，功能与布局位置完全不变
  - 新增 `web_ui/frontend/src/themes/theme-mus4.css`：全部规则以 `html.theme-mus4` 前缀覆写高频 Tailwind 编译类（背景 `#101318`、面板 `#171c24`、边框 `#2b3441`、强调 `#5cc8ff`、胶囊按钮、system-ui 字体），不含任何布局属性，tsx 组件零改动；末尾另有一条仅针对 SkinSwitcher 激活段的加深规则（`#05070a`，纯颜色）。
  - 新增 `web_ui/frontend/src/store/useUiPrefsStore.ts`：zustand + persist（`donkey-ui-prefs`）持久化 `skin: 'donkey' | 'mus4'`，默认 donkey 原风格，刷新保持，对外提供 `setSkin(skin)`。
  - `Layout.tsx` 顶栏右端渲染分段选择条 `SkinSwitcher`（`web_ui/frontend/src/components/SkinSwitcher.tsx`）：pill 容器内并排 "ESP32 UI" 与 "Donkey UI" 两个分段，点击分段直接切到对应皮肤，当前生效分段背景明显加深（active 态，`aria-pressed`），一眼可辨当前 UI，六个标签页均可见；`main.tsx` 引入主题 CSS，`theme-mus4` class 切换逻辑保留在 `Layout.tsx`。
  - 新增 `web_ui/frontend/src/components/SkinSwitcher.test.tsx`（4 项用例：双分段渲染、默认激活 Donkey UI、点击切至 mus4 且 active 跟随、切回 donkey）；另新增 `src/setupTests.ts` 提供内存版 localStorage（Node ≥22 的实验性 localStorage 遮蔽 jsdom 实现，导致 zustand persist 在测试环境无存储可用），并在 `vite.config.ts` 注册 `setupFiles`。
  - chart.js 图表线条颜色由 JS 传入，不随皮肤切换。
- 验证：`npm run check` / `lint` / `vitest run`（45 项）/ `build` 全部通过。
- feat(web_ui): ESP32 皮肤向 Drifter Console 进一步对齐——补齐面板外框与红/绿/蓝三色视觉
  - `web_ui/frontend/src/themes/theme-mus4.css`（仍为纯视觉覆写，tsx 组件零改动）：
    - 面板外框：`.bg-zinc-900` 面板叠加 ESP32 `.stateCard` 同款对角渐变 `linear-gradient(135deg,#1c2430,#121821)`；并用 `outline + outline-offset:-1px` 为全部面板与内层信息块（`.bg-zinc-900*`、`.bg-zinc-800*`）绘制 1px 内嵌细框——不动布局、不覆盖 Tailwind 投影（Donkey 大量信息块本不带 border 类，此前切到 ESP32 皮肤后看不到框）。
    - 三色状态框：绿 `#39d98a`（emerald 系，正常/开启）、红 `#ef4444`（red 系，关闭/异常）、蓝 `#5cc8ff`（cyan 系，信息）分别给对应语义表面加同色系内嵌框，对应 Drifter Console 的 parkUnlocked/parkLocked/信息态边框；警告黄统一为 ESP32 的 `#ffcc66`（原 `#f59e0b`），amber 文字/表面/边框同步替换。
    - 原有边框更可见：`border-zinc-700` 提为 `#344154`（同 ESP32 `.stateCard` 边框），`border-white/10` 由半透明白改为灰蓝实色。
    - SkinSwitcher 激活段在 ESP32 皮肤下叠加青色描边，当前分段更醒目。
  - 文件头部注释的允许属性清单新增 `background-image` 与 `outline/outline-offset`，仍禁止一切布局属性。
- 验证：`npm run check` / `lint`（仅 2 条既有 warning）/ `vitest run`（45 项）/ `build` 全部通过。
- feat(web_ui): ESP32 皮肤第二轮回访——驾驶页模式按钮三着色与录制键红框（本机 Firefox headless 截图逐项验证）
  - 驾驶模式选择器按 Drifter Console 模式卡（.mode0/.mode1/.mode2）着色：仅激活分段变色——手动=绿 `#39d98a`、半自动=黄 `#ffcc66`、全自动=蓝 `#5cc8ff`，各带同色内嵌框；选择器锚定 `DriveModeSelector` 独有容器签名（`inline-flex rounded-lg overflow-hidden`），全仓库无第二处匹配。
  - 录制键常态叠加红色内嵌框（record = red 语义），选择器 `button.inline-flex.rounded-lg.bg-zinc-800:not(.border)` 全仓库仅匹配驾驶页录制键；红色状态框组补 `bg-red-400/10`（视频降级徽章）。
  - 验证方式：本机 snap Firefox 151 headless + selenium（/tmp venv，未动系统环境）分别截取 Donkey/ESP32 两种皮肤的 Tub Manager 与 Drive 页面对比图，并用 JS 强制切换 active 态逐一确认三个模式按钮的绿/黄/蓝渲染；`npm run build` 通过。
- fix(web_ui): Drive 遥测曲线捕捉不到 RC 手柄输入、陀螺仪 xyz 不显示——断点均在车上位机侧：RC 值解析后只缓存不发布、`HAVE_IMU` 关闭致 ArdImu 未注册、IMU 量纲超出图表固定量程
  - 新增 `ArdRc` 部件（`donkeycar/parts/actuator.py`）：把 `Arduino.Arduino_readline()` 解析 `T<t>S<s>` 帧时无条件更新的 `controller.steering/throttle`（-1..1）发布到 Memory 键 `rc/steering`、`rc/throttle`；刻意不接 `user/angle`，避免重蹈串口 RC 怠速值覆盖导致录制数据间歇跳 0 的历史问题。
  - `DriveApiBridge`（`donkeycar/parts/drive_api_bridge.py`）遥测协议扩展 `rc_steering`/`rc_throttle` 字段：`run_threaded`/`run` 签名末尾追加默认 None 参数（向后兼容，模板无需改），`field_name_map` 同步映射；后端 `routers/drive.py` 原样广播，无需改动。
  - 前端：`useDriveWebsocket.ts` `Telemetry` 接口加 `rc_steering?`/`rc_throttle?`；`TelemetryChart.tsx` 新增 RC Steering/RC Throttle 两条默认开启曲线，`CurveConfig` 新增 `scale` 显示缩放——gyro(rad/s)×0.2（对齐固件 Drifter Console 的 ÷5）、accel(m/s²)×(1/9.8)（1g 满量程），解决 y 轴固定 [-1,1] 下 IMU 曲线被裁剪成贴边直线的问题。
  - 车端接线（mycar 本机车辆目录，不随库分发）：注册 `ArdRc` 输出 `rc/steering`/`rc/throttle`、遥测桥 inputs 末尾追加两键、开启 `HAVE_IMU = True`（ArdImu 从 ESP32 `$IMU` 帧读取——此前固件 100Hz 上行一直被解析但零消费者）；ARDUINO_CONTROLLER 模式下 IMU 不写入 tub，避免新增 imu 键与既有 tub manifest schema 冲突触发 `datastore_v2` 断言、drive 启动即崩溃（本次排障实车复现并修复）。
  - 测试同步：`donkeycar/tests/test_drive_api_bridge_telemetry.py` 补 rc 字段入消息与 None 跳过断言；`web_ui/backend/tests/test_drive_telemetry_forward.py` 转发样例补 rc 字段；`TelemetryChart.test.tsx` 更新为默认 5 条曲线，新增 RC 写入与 scale 缩放用例（mock 数据集改渲染 JSON 数据，NaN 序列化为 null）。
- 验证：车端相关 `pytest` 85 项通过、后端契约 70 项通过、前端 `npm run check` + `vitest run` 47 项通过；实车实链验证：telemetry ~60Hz 含全部 rc/imu 字段（静止 az≈1g、RC 中位抖动合理），WebRTC 视频 60fps 发送、浏览器 53fps 接收。
- feat(web_ui): Drive 遥测接入固件 `M<m>:P<p>` 帧——Drive 页直接显示固件模式与 Park 手刹锁定徽标；实车探针借此定案 RC Throttle 恒精确 0 的根因是固件 Park 手刹锁定（rc_park=1 时 ESP32 SafetyState 持续钳油门、转向不钳），并非遥测链路故障
  - `donkeycar/parts/actuator.py`：`Arduino.__init__` 新增 `mode_data` 缓存，`Arduino_readline()` M 分支解析后无条件写入（此前 M 帧 1Hz 到达上位机但只解析不发布）；`ArdRc.run_threaded()` 扩展为四元输出 `(steering, throttle, mode, park)`，mode/park 未收到 M 帧时为 None，仅注册两键的旧调用方不受影响。
  - `DriveApiBridge`（`donkeycar/parts/drive_api_bridge.py`）：`run_threaded`/`run` 签名在 `rc_throttle` 后插入 `rc_mode`/`rc_park`（默认 None，None 字段跳过不发；插入点位于无任何位置调用方的 drift 参数之前，实车模板位置解包已对齐核对）。
  - 前端：`useDriveWebsocket.ts` `Telemetry` 接口加 `rc_mode?`/`rc_park?`；`DrivePage.tsx` 摄像头画面下方新增徽标行——`rc_park===1` 显示红色"Park 锁定 · 油门被钳 0"，并常显"固件模式：手动/半自动/全自动"。
  - 车端接线（mycar 本机车辆目录，不随库分发）：`ArdRc` 注册四输出 `rc/steering`/`rc/throttle`/`rc/mode`/`rc/park`，遥测桥 inputs 末尾同步追加 `rc/mode`、`rc/park` 两键（位置 17-18 与桥签名一致）。
  - 测试同步：`donkeycar/tests/test_drive_api_bridge_telemetry.py` 补 rc_mode/rc_park 入消息与 None 跳过断言；`web_ui/backend/tests/test_drive_telemetry_forward.py` 转发样例补两字段。
- 验证：库遥测测试 6 项、后端契约 2 项、`test_actuator.py` 25 项、前端 `npm run check` + `vitest run`（47 项）+ `build` 全部通过；实车实链探针 15s 收 897 条遥测（~60Hz）确认 rc_mode/rc_park 正常流动，rc_park=1 与 RC Throttle 精确 0 的因果关系成立。

## [0.1.2] — 2026-06-30

### 驾驶页面 (Drive UI)
- 新增 WebRTC 低延迟视频传输支持，含 MJPEG 自动回退机制
- 添加垂直油门指示器并重构控制栏布局
- 实现侧边面板多抽屉切换，菜单项支持图标与悬停交互效果
- 浮动触发按钮跟随侧边抽屉动画
- 新增实时视频延迟显示、FPS 统计与 WebRTC 连接状态追踪
- 输入源选择器重构并补充单元测试

### 后端 (Backend)
- 新增 WebRTC 信令服务（offer/answer/ICE 候选），含 TURN/ICE 服务器配置
- 实现模拟器自动恢复机制（检测、重连、状态同步）
- 新增局域网车辆扫描与连接优化
- 配置热重载与模拟器扫描优化
- WebSocket 连接异常处理与失效连接清理
- 新增 Drive API Bridge 远程驾驶桥接（含 WebRTC 视频流）
- 驾驶统计详情与录制条数即时同步

### CLI / TUI
- TUI 新增项目管理功能
- Web 命令自动打开浏览器、自动选择可用端口
- 新增调试模式支持并屏蔽冗余第三方日志
- 进程管理重构并补充测试

### 核心库 (Donkeycar)
- Arduino 控制器新增 IMU 数据支持
- 新增 ESP32 串口认证组件与单元测试
- 新增 Serial2 双向连通测试部件及端口扫描功能
- 修复 DGym 连接崩溃问题，调整默认端口并添加重连测试
- 修复 myconfig 模板中 DONKEY_GYM 默认值

### 文档 (Docs)
- 新增基于 Git Worktree 的并行开发指南
- 新增 Drive 60FPS WebRTC 设计规格
- 新增 WebRTC TURN 配置设计与视频加载优化方案
- AGENTS.md 中文本地化并持续更新

### 构建与配置
- 添加 gymnasium 和 pygame 模拟器依赖
- 环境变量配置支持（前端 API 地址、调试模式等）
- 忽略 worktree 目录

---

## [0.1.1] — 初始发布

- 基于 Donkeycar 派生的模块化自驾与漂移机器人平台
- Vehicle + Memory + Part 核心运行时架构
- Tub v2 数据录制格式
- Keras / TensorFlow / PyTorch 训练管道
- 统一 Web UI（FastAPI 后端 + React/Vite 前端）
- ESP32 串口协议与 Arduino 控制器
- CLI 工具链（createcar、calibrate、web、train 等）
- 模拟器集成（DonkeyGym）
