# M5 S0 口径定死与策略契约验收报告

- 日期：2026-12-23（实机探针跨 12-22/12-23 运行）
- 分支：`feat/rl-m5-distill`（基于 `Drive-Sim @ eb7e5d62`，含 `feat/rl-m4`）
- 状态：**S0 完成，全部验收项通过**（`tests/rl` 110 passed；实机探针 ALL_PASS=True；BC→PPO 热启动与评测契约链端到端实测通过）
- 配套证据 JSON（已入库）：
  - `docs/arch/rl-m5-s0-telemetry-probe.json`（实机受控探针 A–F 全量数值）
  - `docs/arch/rl-m5-s0-beta-recalib.json`（修正后 β 独立双口径分布）
  - `docs/arch/rl-m4-driveline.json`（已升级为 v2 真 RC 米口径，格式见 §2）
  - `docs/arch/rl-m4-train/bc_web2_anchor_card.json`（v2 重锚数据卡，对应本地 `outputs/bc_data_web2_anchor_v2`）

---

## 1. S0 拍板定案

| 决策项 | 定案 | 说明 |
|---|---|---|
| 策略主线 | **state 特权教师 → pixel 学生 On-Policy 蒸馏（Action-Chunk）**，对应 M5 C.8 视觉轨硬缺口 | 不走 0.8B VLM 进控制环 |
| 真车首选链路 | **FPV 图传采集 → PC 学生推理 → WS → WheelLink**（Human / AI-shadow / AI 三态 + CRSF 150Hz + 三级安全链） | 延续 `docs/arch/fpv-pilot-capture-plan.md` 已定案架构 |
| 平行部署出口 | **Qualcomm QCS6490 AidLux NPU**（AidLite QNN INT8 `.aidem`） | 同一学生模型 ONNX 导出，两套运行时共享契约元数据；NPU 输出扁平化与双侧校准属 S3 |
| 策略控制周期 `control_dt_s` | **0.05 s（20 Hz，`frame_skip=1`）** | 与 M2–M4 sync 训练执行语义一致；是物理 tick `0.01s` 的整数倍（`1/60≈0.0167` 在 sdsim sync 协议中非法，S0 契约层已禁止非 0.01 整数倍 dt） |
| 执行环频率解耦 | `DRIVE_LOOP_HZ` 为 Vehicle 主循环频率（complete 20Hz / simulator 60Hz），允许高于策略 dt；策略 dt 恒由 `PolicyContract.control_dt_s` 定义 | S2 Action-Chunk 按 `t_now − t_capture` 时间插值消费 chunk，不要求主循环 == 策略频率 |
| 模型输入图像尺寸 | RL 默认契约 **160×120（W×H，HWC=(120,160,3)）**，与 `DEFAULT_TRAINING_IMAGE_SIZE="160x120"`、`DonkeyDriftEnv` 默认 `img_w/h`、已有 `bc_data` 一致 | `cfg_simulator.py` 未设 `TRAINING_IMAGE_SIZE` 而按 `IMAGE_W/H` 回退为 **320×240**，属另一模板约定；`from_cfg` 如实解析，跨模板错配由契约测试证明可被抓出 |
| 契约机制 | `PolicyContract`（`donkeydrifter/rl/contract.py`）内嵌 SB3 zip（成员 `dd_contract.json`）+ sidecar `<name>.contract.json` | 训练、热启动 `--resume`、评测在**拉起 sim 之前** fail-fast 校验 dt/图像尺寸/观测布局 |

---

## 2. `gain −8.114` 根因终审：不是“增益接近 −8”，而是 `pos` 被除了 8、`cte` 没有

### 2.1 源码铁证（sdsim C# + 客户端 Python）

| 文件:行 | 原文/事实 | 结论 |
|---|---|---|
| `sdsim/Assets/Scripts/tcp/TcpCarHandler.cs:295` | `pm.carPath.GetCrossTrackErr(tm.position, ..., ref cte)` | `cte` 用**未缩放**的 `tm.position` 计算 |
| `CarPath.cs:123–172`（`GetCrossTrackErr`） | `errVec = pathSeg.ClosestVectorTo(ref pos)`；`err = errVec.magnitude * sign` | `Lines.cs` 的 `ClosestVectorTo` 返回点到直线的垂直向量，长度为 **Unity 世界距离（记 W 单位）** |
| `CarPath.cs:154–159` | `m_dir = a − b`（反向切向），`cp = Cross(m_dir, errVec)`，`cp.y>0` 取负号 | 符号规则使 **`+cte` 方向 = `right = Cross(up, tangent)`**（与 `lateral_offset` 正方向一致，已实机验证） |
| `TcpCarHandler.cs:310`（及 465） | `Vector3 pos = tm.position / 8.0f;` | 遥测 `pos_x/y/z` 是 `tm.position/8`（尺度 **M**），客户端未乘回 |
| `TcpCarHandler.cs:272–278` | `velocity = car.GetVelocity() / 8.0f`（`speed=velocity.magnitude`、`vel_x/y/z=velocity.*`）；`accel = GetAccel()/8` | `speed`、`vel`、`accel` 也都是 **M 尺度** |
| `TcpCarHandler.cs:1090`（`DoResetCar`） | `pos = node.pos + right * resetLateralOffset + Vector3.up*0.4f` | `reset_car` 的 **`lateral_offset` 是 W 单位**（直接乘到世界坐标 `node.pos` 上） |

**两套长度尺度的精确关系**：定义 `W` = Unity 世界长度单位，`M` = RC 米（`pos`/`speed` 尺度，1:10 RC 车真实米级尺度），则

- **`1 M = 8 W`，`x_M = x_W / 8`，`x_W = 8 × x_M`**（精确常数，非拟合量）。
- `lateral_offset`（消息）与 sim 原始 `cte` 在 **W** 尺度；`pos`、`speed`、`vel` 在 **M**（或 M/s）尺度。
- 物理合理性印证：按 M 尺度，`pos` 范围约 `15.4m × 15.2m`（15m 级赛道）、250 节点平均间距 `0.2605 M ≈ 26 cm`（一圈约 65 m）、人驾 `speed` 中位 `2.74 m/s`、max `5.04 m/s`、横向偏差 `|cte_M|` 中位 `0.31 m`（p90 `0.83 m`）——完全符合 1:10 RC 车赛道物理尺度。此前 `pos` 与 `cte` 一个 M 一个 W 混用，才出现了荒谬尺度。

### 2.2 实机验证（本机 `donkey_sim` sync 0.05，探针 A/E）

- 固定 `node_index` 改 `lateral_offset`（W）`−2,−1,0,+1,+2`：
  - 直段 node 0：`cte` 精确为 `-2.0000, −1.0000, 0.0000, +1.0000, +2.0000`（**`cte` 与 `lateral_offset` 同单位 W，1:1，不反号**）；`pos_x` 相应移动 `+0.25` / `+0.125` / `0` / `−0.125` / `−0.25` M（**精确 1/8**）。
  - 12 节点全体：`Δcte_raw/Δlat` 斜率在 `0.964~1.000`（弯段略低于 1 的几何原因：`GetCrossTrackErr` 测到 segment 弦线的垂距，`lateral_offset` 沿 `node.rotation` 切线法向偏移，弦切夹角 `cosΔθ` + 手刹帧落位微移造成 1~4% 投影差）；`corr(lat, cte) ≥ 0.9998`；`pos` 位移比例中位 `0.12364`（期望 `0.125`）。
  - 随机课程逐对比较：请求 `lateral_m` 与实测 `cte_m`（`cte_raw/8`）回归斜率 **0.9981**，中位绝对误差 **0.0016 M（1.6 mm）**。

### 2.3 v1 旧逻辑到底错在哪、造成了什么后果

v1 `scripts/rl_driveline_extract.py` 用 **`pos`（M 尺度）算横向偏移 `signed`** 去拟合 **`cte_raw`（W 尺度）**，得 `cte_raw ≈ gain × signed`，因此 `|gain| ≈ 8`（8.1136 是 `8` 加上法线定义/曲线路段拟合偏差，且因 `signed` 用了 `(-tz, tx)` 与 `+cte` 相反的 `right` 方向而为负）。v1 注释所称“决定性实验：spawn `lateral=0` 时 `cte≈0`”只说明零点同源，**完全不能证明量纲是米**，证明力无效。

随后 v1 令 `cte_m = cte_raw / gain` 并替换 `info["cte"]`，产生了三类硬伤：

1. **`center` 与 `line` 模式的 `cte` 尺度相差 ~8.1 倍且符号相反**：
   - `center`（`cte_anchor=None`）不改 `cte` → 输出 **W** 尺度（人驾 `mean|cte_W| ≈ 3.09 W`）；`cte_limit=2.0` 实际是 **`2 W = 0.25 M`**（**57.4% 的人驾帧都超过 2.0 W**！人驾中位偏差 2.475 W > 2.0 W），`cte_deadband_m=0.5` 实际是 `0.5 W = 0.0625 M`（6.25 cm）。
   - `line`（M4 训练）把 `cte` 换成 `cte_raw/(-8.1136)` → 变成约 **M** 尺度且符号翻转；`cte_limit=2.0` 变为 `2 M = 16 W`（比物理赛道半宽 ~1.5 M 还宽），`cte_deadband=0.5` 变为 `0.5 M`。
   - `bc_reanchor.py` 把 BC 数据的 `state[:,0]` 改成 line-M 尺度，导致它与 center 模式 env 的 `state[:,0]`（W 尺度）差 8 倍。
2. **课程 `lateral` 的“米”标签与实际 W 透传错位 8 倍**：`SpawnCurriculum.lateral` docstring 写 `米`，实际把数值直接透传给 W 单位的 `lateral_offset`——标称 `±1.0m` 实际只偏移 `±1.0 W = ±0.125 M`（12.5 cm）；M4 的 `±1.8m` 实际只有 **`±1.8 W = ±0.225 M`**（22.5 cm）。
3. **组合后果（直接解释 M4 训练异常）**：在 M4 line 模式下，策略以约 `0.225 M` 的横向误差出生，而奖励死区是 `0.5 M`（50 cm）——**出生偏移全部落在奖励死区内，`cte` 奖励恒为 0**；同时 `state[0]`（`cte/2`）只有 `~0.11`（横向误差信号弱），而 `cte_limit=2.0 M` 比路宽还宽不触发截断，车只能靠撞墙（sim `terminated`）结束 episode——这与路线图 M4“课程加到 ±1.8、2.0m 走廊仍训练吃紧、ep_len 105~497”的现象完全吻合。

### 2.4 S0 修复后口径（唯一真值）

- `DonkeyDriftEnv` 输出的 `info["cte"]` **在 center 与 line 两模式下恒为 M（RC 米）**，正方向与 sim 原始 `cte`（`right`）一致：
  - center：`cte = cte_raw × 0.125`；
  - line：`cte = cte_raw × 0.125 − offsets_m[active_node]`；
  - 同时保留 `info["cte_raw"]`（原始 W 值）和 `info["cte_unit"]="m"`；`_apply_cte_anchor` 幂等（有 `cte_unit="m"` 直接跳过）。缺 `active_node` 时退回中心线 M 值（绝不跳回 W 尺度）并累加 `_anchor_defects`。
- v1 含 `cte_unit_gain` 的文件/字典被 `load_cte_anchor()` 与 `DonkeyDriftEnv` **显式拒绝（ValueError）**。
- `driveline` v2 JSON（`format_version=2, cte_to_m=0.125, cte_units="m"`）提取时带**几何尺度自检门**：`median(|cte_m| / pos到最近中心线节点距离)` 实测 **0.9824**（期望 `[0.80, 1.10]`，旧混尺度时为 7.86），不过门拒绝产出。
- 修复后真 M 尺度下重锚结果（同一 `bc_data_web1_clean` 12,583 帧）：锚定前 `mean|cte_center_m|=0.386 M`、锚定后 `mean|cte'|=0.358 M`，`|cte'|>2 M` 占比 `0.0%`，D1.3 硬门 PASS（v2 offsets 为 M，符号与 sim cte 一致）。

---

## 3. S0 连带查实并修复的其他口径/链路缺陷

全部经过源码 + 实机或历史数据验证（非猜测）：

### 3.1 `vel` 是车身局部系，`forward_vel` 混系且慢一拍 → 修正观测与进度投影

- **证据**：`Car.cs:230` `velocity = transform.InverseTransformDirection(rb.velocity)`（`GetVelocity()` 原样返回它）；`TcpCarHandler.cs:272` `velocity/8` 后 `vel_x/y/z` 直接发 `velocity.*`。
- **实机/数据证据**：历史 teleop 68 个移动连续帧中，`atan2(vel_x, vel_z)` 直行恒为 `~0°`（倒车身位样本为 `179°`），而 `Δpos` 世界方向角随 `yaw` 变化（`yaw = 216°` 时 `Δpos` 角 `-146.7° = 213.3°`）。探针 D 进一步验证：经 `body_vel_to_world(vx, vz, yaw)` 旋转后的世界速度与 `Δpos/Δt_sim` 的方向余弦中位数 = **1.0**。
- **客户端 `forward_vel` 坏点**（`GymDonkeyCar/gym_donkeycar/envs/donkey_sim.py:753–772`）：第 759 行先用 `forward = rotate_vec(q, [0,0,1])`（**世界系**方向，且 `self.yaw/pitch/roll` 是**上一帧**的——第 774–777 行才更新）点积 `self.vel_x/y/z`（**车身局部系**分量，且也是**上一帧**的——第 769–772 行才更新），随后才更新 `vel` 与 `yaw`。
  → 三重问题：世界向量点积局部向量、慢一整帧、依赖有常量偏移争议的欧拉角旋转。实测 `corr(forward_vel, vel_z)=0.9998` 仅是数值碰巧接近，物理口径是错的。
- **修法**：
  - `build_state_vector` 第 2 个分量 `forward_vel` 改为直接取 **`vel[2]`**（局部前向速度，M/s，带符号）；`info["forward_vel"]` 原样透传保留但不再喂进策略观测。
  - `vel` 三分量继续入观测（局部系速度对驾驶策略本就是合理表征），注释与契约 `vel_frame="body"` 明确其为局部系。
  - `reward()` 的 `progress` 位移回退法：原先把世界 `Δpos` 与局部 `vel_x/vel_z` 直接点积（跨系点积）；现先用 `yaw` 经 `body_vel_to_world` 转成世界速度再投影（无 `yaw` 时返回 `0, method='none'`，不伪造）。

### 3.2 `compute_beta_deg` 公式错误 → 修正侧滑角，作废旧 μ=25° 证据

- **旧公式**：`heading = wrap(yaw + 180)`，`course = atan2(vel_x, vel_z)`（把局部速度角当世界航向角），`β = wrap(heading − course)`。在直行时 `atan2(vel_x, vel_z)≈0`，于是 `β ≈ wrap(yaw+180)`——**算出来的主要是赛道航向，不是侧滑角**；只有在 `yaw≈180°` 的那一小段路线上碰巧接近 0，骗过了当时的“直线段 sanity 闸”（当时闸还误用了侧倾轴 `gyro_z` 过滤转向）。
- **yaw 真值验证**：历史 teleop 移动帧实测 `yaw − atan2(dx, dz)` 中位差 **`-0.00°`**——`yaw` 本身就是 `atan2(x,z)` 约定的世界航向，**根本不需要 `+180` 偏移**。
- **新公式（S0 定案）**：`vel` 是局部系 ⇒ `course = heading + α`（`α = atan2(vel_x, vel_z)`）⇒ **`β = heading − course = −degrees(atan2(vel_x, vel_z))`（wrap 到 `[-180,180)`）**，纯局部几何、与 `yaw` 零点无关、无积分漂移。`speed < 0.2 M/s` 返回 `None`。`method='gyro'` 仅作显式降级诊断（已同步修正为 `gyro_y` rad/s→deg/s、`sim_dt_s` 物理步长、无 `+180`）。
- **旧 `rl_beta_analyze.py` 的第二处偏差**：`dist_stats` 悄悄过滤 `|β| <= 90°`——旧报告 `n=169`，而移动帧实际 `n=221`，**52 帧（23.5%）被静默丢弃**（滤掉的正是 `|β|` 在 90°~180° 的异常值）。新脚本不再丢弃任何有限 β，额外报告 `abs_gt_25_frac` / `abs_gt_45_frac`。
- **同一 400 帧 teleop 上新公式与独立位置差分法对比**（`scripts/rl_beta_analyze.py` 已改为真正独立的两路测量：`β_vel` 与 `β_dpos = wrap(yaw − atan2(Δpos_x, Δpos_z))`）：

| 指标 | 旧公式（过滤后报告值） | 旧公式（未过滤全量实测） | 新 `β_vel`（局部速度法） | 新 `β_dpos`（位置差分法） |
|---|---|---|---|---|
| 样本数 n | 169（滤掉 52 帧） | 221 | 221（全量） | 218（有效位移帧） |
| 直线段中位数 | `0.18°` | — | **`-0.0°`** | **`0.0°`** |
| `p50` | `-0.07°` | `2.94°` | `-0.28°` | `-0.28°` |
| `abs_p50` | `9.09°` | — | **`3.31°`** | **`2.78°`** |
| `p10 / p90` | `-42.69° / +43.76°`（伪漂移带） | `-41.5° / +143.39°` | `-178.98° / +178.25°`（尾部为倒车/朝向反转） | `-178.91° / +162.8°` |
| 15°~45° 漂移带质量占比 | 被误读为存在漂移模态 | — | **0.0%** | **0.0%** |

  两独立测量在 218 个移动帧上的绝对差：**中位 `0.45°`、p90 `2.31°`**；实机探针 30 步内 `|β_vel − β_dpos|` p90 **1.08°**。交叉验证强收敛，证明新 β 公式成立。
- **影响声明**：旧 `μ=25°` 的实证依据作废；当前这批 400 帧 teleop 以循线/倒车修正为主，不含 15°–45° 漂移模态（判定“数据不足”，这是正确结论）。S1 若启用 `w_drift`，必须用修正后公式在真实漂移数据上重标 `μ/σ`。Phase A 循线教师 `w_drift=0` 不受影响。

### 3.3 `gyro` 是 rad/s，不是 deg/s，且竖直轴是 `gyro_y`

- `Car.cs:232` `gyro = rb.angularVelocity`（Unity 世界角速度 **rad/s**，Y-up 竖直偏航轴为 `gyro_y`）。
- teleop 实测 `gyro_y` 绝对值 p90 = `1.04 rad/s`、p99 = `2.09 rad/s`（≈60°/s、120°/s），且 `gyro_y / yaw_rate_deg` 中位比 `0.01686 ≈ π/180` 印证 rad/s 单位。
- 旧 `_STATE_SCALES["gyro"] = 90.0  # deg/s` 把 ~1 rad/s 的信号除以 90，观测只剩 `~0.01`（近乎被淹没）。
- **修法**：`_STATE_SCALES["gyro"]` 改为 **`2.0`（rad/s）**，观测信号回到 ±0.5~1.0 合理区间；该变化属于观测尺度变化，契约 `obs_layout` 标记为 **`state16_v2`** 以区别于旧 16 维权重。
- 顺带修正 `curriculum.py` 的 `heading_noise` 双重随机：原来课程抽 `uniform(0, heading)` 再传给 sim 由 `System.Random(seed)` 抽 `±` → 非均匀三角分布；现直接传幅度 `heading`，由 sim 按 seed 均匀抽 `±heading`。实机 `heading=8°` 40 次出生偏移落在 `[-7.58°, +7.97°]`，正 21 次 / 负 17 次。

### 3.4 `dt_s` 是墙钟耗时（~9ms）而非物理步长（50ms）

- 原 `env.step` 写 `info["dt_s"] = step_elapsed`（`perf_counter()` 墙钟耗时）。实机测得 sync 0.05 下墙钟 `rl/step_elapsed_s` 中位数 **0.00907 s（9ms）**，比物理步长 **0.05 s** 小 **5.5 倍**——任何拿 `dt_s` 做积分的地方都积错（如旧 gyro 链）。
- **物理步长实证**：直行给油时 `speed`（M/s）与 `|Δpos| / 0.05s` 的比值中位数 = **1.025**（吻合到 2.5%），证明 sim 每次 sync 步进物理时长确为 `0.05s`（协议 `k = time_step/0.01` 次 `Physics.Simulate(0.01)`）。
- **修法**：`info["dt_s"] = info["sim_dt_s"] = sync_time_step × frame_skip`（sync）或 `frame_skip / 20.0`（async 名义遥测周期）；墙钟耗时保留在 `info["rl/step_elapsed_s"]`。

### 3.5 async `reset` 未解 `viewer.over` 锁存 → 第二局起首步必误终止

- **根因**（`donkey_sim.py:805–811` 与 `843–873`）：`on_telemetry` 里 `if self.over: return` 早退；`determine_episode_over` 只会把 `self.over = True`（**从不置 False**，唯一例外是 `RACE=True` 环境变量）——`over` 是**锁存 latch**，只有 `_clear_episode_state()` 能清。
  - sync `reset()` 在 `env.py` 中调用了 `handler._clear_episode_state()`（解锁）；
  - **async `reset()`** 走裸 `reset_car` 消息透传，**从未解锁** → 上一局撞车把 `over` 置 True 后，下一局所有帧 `viewer.is_game_over()` 都返回陈旧 `True`，`env.step`（async）第一拍即 `terminated`。
- **实机复现与修复验证**：修复前人驾基线冒烟 `ep1 终止(terminated) 1 帧`（该帧 `cte_m` 仅 `0.42 m`、`done=-1.0`）。加入 `_clear_async_game_over_latch()`（只清 `over/hit/flipped/stuck_time/steps_since_reset` 等标量锁存，**不动 `image_array` 和 `time_received`**，避免给后台线程注入黑帧；在发复位消息后与落位确认后各清一次）后，重跑冒烟 ep0 跑满 **192 帧**真实撞墙终止，ep1 连续跑过 **200+ 帧**不再首帧误死。单测已锁死回归。

### 3.6 sim 侧 `max_cte`（W）与 env `cte_limit`（M）是两套尺度的两道门（S1 必配）

- `donkey_sim.py:846` 还有一道客户端锁存终止：`abs(self.cte) > self.max_cte`（`self.cte` 是 **W** 原始值，`max_cte` 默认 **8.0 W = 1.0 M**）。
- S0 把 env `cte_limit` 统一成 M 后，`cte_limit=2.0 M`（16 W）会比 sim 默认 `max_cte=8 W`（**1.0 M**）更宽——即**车横向偏出 1.0 M 时就已被 sim 判 `terminated` 并触发 `w_done=-1` 碰撞/出界罚，`cte_limit` 截断与 `cte_deadband` 之外的远端惩罚根本到不了 2.0 M**。这也是旧 `cte_limit` 类参数“形同虚设”的一层隐藏机制。
- **S0 处理**：不改 sim 默认 `max_cte`（保持现有基线语义），新增显式单位参数 `DonkeyDriftEnv(..., max_cte_w=...)`（单位 W）可覆盖 `conf["max_cte"]`，并在 `env.py` docstring 写明 `1 M = 8 W` 关系。**S1 预注册必须成对指定 `max_cte_w`（W）与 `cte_limit`（M）**（例如想统一用 `cte_limit` 截断，可将 `max_cte_w` 设为 `8*cte_limit` 或略大，避免两套阈值混叠）。此关系已有契约层单测与参数校验（`max_cte_w <= 0` 报错）。

### 3.7 M4 评测侧小修 + M4 人驾基线工具链从未跑通的断链修复

- **`EvalGate` 与训练锚不一致**：`scripts/rl_train.py` 的 `EvalGate` 建 env 时没传 `cte_anchor`，训练用 line、定期过门评测却用 center。已传入 `cte_anchor` 与 `contract`，训练/过门评测口径一致。
- **人驾基线工具（roadmap A.1 要补的 M4 基线）原状从未跑通**，四处硬伤：
  1. 录制端 `--eval-mode` 只写 `eval_frames.jsonl` 和 `meta.json`（`buf` 从不 `add` → 不写 `bc_*.npz`），而打分端 `rl_eval_human.py` 第一行 `load_dataset(data_dir)` 必读 `bc_*.npz`（必抛 `FileNotFoundError`）。
  2. 录制循环直接调 `env._cam.run_threaded` 读 `env._cam.info`，**没过 `_apply_cte_anchor` / `_build_info`** → 记录的 `cte` 是未锚定 W 值、`cte_raw` 为 `None`、`active_node` 未提升为 `None`，却拿 `|cte| > 2.0` 判截断（实际在 0.25 M 处误判越界！）。
  3. 终止只看 `|cte|>2` 或 2000 帧，**完全忽略 sim `terminated`**（撞墙/翻车/卡死），既不结束局也不记 `terminated` 字段 → 离线打分永远拿不到 `w_done` 碰撞罚，与 RL held-out 终止分布不可比。
  4. 录制 jsonl 写前动作 `tele` 与动作顺序错位，且受 async `over` 锁存影响新局首帧即死。
- **修复**：
  - 录制端 eval 循环改为与 RL 同构的后动作帧流程：读动作 → `run_threaded` 并等新帧 → `env._apply_cte_anchor`（M）→ `env._build_info()` → `sim_term = viewer.is_game_over()` → 按 `sim terminated > cte_limit(2.0 M) > step_budget(2000)` 优先级定 `end_reason` → 用同一个 `reward(prev, cur, action, RewardConfig(w_done=1.0))` 当场计分写进 `eval_frames.jsonl`（每行带 `cte_unit="m"`、`cte_raw`（W）、`terminated`、`truncated`、`end_reason`、`reward_components`、`action`）。支持 `--script` 自动脚本在 eval 模式驱动以便无人工冒烟。`finally` 安全关闭文件并清 sim 与 env，`meta.json` 增写 `contract` 与 `spawn_points`。
  - 打分端 `rl_eval_human.py` 直接读 `eval_frames.jsonl`：按录制局边界切分，逐行用 `reward()` 重算交叉核对（输出 `reward_replay_max_abs_diff` 审计值），无 `cte_unit='m'` 的旧文件明确拒绝；人工中断/超时的未完结尾段单列 `incomplete_episodes_excluded` 不混入均值；summary 键与 `rl_eval.py` 对齐。
  - 配套单测（离线合成 jsonl + 拒绝旧格式 + 缺文件报错）与实机端到端冒烟均通过。

---

## 4. 策略契约与文件改动清单

### 4.1 新增模块

- `donkeydrifter/rl/units.py`：单位与坐标系唯一定义源（`W_PER_M=8.0`、`M_PER_W=0.125`、`SIM_PHYSICS_TICK_S=0.01`、`DEFAULT_CONTROL_DT_S=0.05`、`cte_raw_to_m`、`lateral_m_to_sim_offset`、`heading_deg_from_info`、`body_forward_vel_mps`、`body_vel_to_world`、`slip_beta_deg_from_body_vel`），docstring 内附 C# 行号与实机证据。
- `donkeydrifter/rl/contract.py`：`PolicyContract`（frozen dataclass）+ `DEFAULT_CONTRACT`（`control_dt_s=0.05`、`image=160×120`、`obs_layout="state16_v2"`、`cte_unit="m"`、`vel_frame="body"`、`gyro_unit="rad/s"`）+ `parse_image_size_wh`。
  - 构造期硬校验：`control_dt_s` 必须是 `0.01s` 物理 tick 整数倍（`0.033` / `1/60` 直接 `ValueError`），图像尺寸为正，`cte_unit/vel_frame` 锁定。
  - 校验方法：`validate_sim_stepping`（sync 下 `sync_time_step × frame_skip == control_dt_s`）、`validate_image_hw`、`validate_obs_layout_for_mode`、`assert_matches`。
  - 配置解析：`from_cfg(cfg, ...)` 严格按车端 `get_model_by_type` 规则（有 `TRAINING_IMAGE_SIZE` 用它，无则回退 `IMAGE_W×IMAGE_H`），保证 config 与车端推理解析同源。
  - 持久化：`attach_to_sb3_zip` 原子重写 zip 嵌入 `dd_contract.json`（幂等替换、绝无重名重复成员）并写 sidecar `<name>.contract.json`；`read_from_model` 优先读 zip 内嵌、回退 sidecar，legacy 无契约模型返回 `None`；`from_dict` 拒绝未知字段（防拼写错误静默吞掉）。
- 新增脚本 `scripts/rl_telemetry_contract_probe.py`：实机受控 A–F 探针（`--port` 默认 9553，可用 `--out` 指定报告路径，非零退出码代表硬校验失败）。

### 4.2 修改模块与脚本（行为要点）

| 文件 | 关键改动 |
|---|---|
| `donkeydrifter/rl/env.py` | `build_state_vector` 统一 M `cte`（raw W 自动 `×M_PER_W`，带 `cte_unit='m'` 不重复换算）+ `forward_vel` 取 `vel_z` + `gyro` 按 rad/s `/2.0`；新增 `contract` 参数（建连前校验，未传则按 env 参数派生 `self.contract`）；`cte` 在 center/line 统一输出 M；拒绝 v1 `cte_unit_gain`；`dt_s/sim_dt_s` 为物理步长；async `reset` 清 `over` 锁存；新增 `max_cte_w` 可选参数 |
| `donkeydrifter/rl/rewards.py` | `compute_beta_deg` 改局部 `vel` 精确侧滑角；`progress` 位移法先转世界速度再投影；gyro 积分链用 `yaw`（无 +180）+ `gyro_y`（rad/s）+ `sim_dt_s`；docstring/注释同步 M 单位 |
| `donkeydrifter/rl/curriculum.py` | `lateral`（M）经 `×8` 转 W 输出 `lateral_offset`；`heading_noise` 传幅度不再双重随机 |
| `donkeydrifter/rl/driveline.py` | 新增 `DRIVELINE_FORMAT_VERSION=2` 与 `load_cte_anchor`（加载 v2、拒绝 v1） |
| `scripts/rl_driveline_extract.py` | 去掉错误的 `signed/gain` 拟合，改用精确 `M_PER_W`；新增尺度自检门（`0.80~1.10`）；输出 v2 JSON（不再写 `cte_unit_gain`） |
| `scripts/bc_reanchor.py` | 用 `load_cte_anchor` v2；`cte` 取 `meta[:,8]`（原始 W）× `M_PER_W` 并做 `mean|cte_center_m|` 合理区间自检；card 记录 v2 规则 |
| `scripts/rl_train.py` | 契约与锚预检放在 `launch_sim` 和建 `run_dir` **之前**；`--resume` 有内嵌契约时强校验一致；训练 env / `EvalGate` / `calibration_gate` 传 `contract`；`EvalGate` 补传 `cte_anchor`；`final_model` 立即嵌契约，`finally` 兜底为 run_dir 下所有 zip（ckpt/snap/crash）嵌契约；`train_meta.json` 写契约；课程 help 标明 M/度单位 |
| `scripts/rl_eval.py` | 用 `load_cte_anchor`；模型 zip 有内嵌契约时校验 `--time-step` 与 state 布局一致（不一致在 `launch_sim` 前抛 `ValueError`），并把契约传给 env；输出 json 记录完整 `contract` 与 `contract_source` |
| `scripts/bc_train.py` | 新增 `--time-step`（默认 0.05）与 `--image-size`（默认 `160x120`）；pixel 模式训练前预检数据图像 `(H,W)` 与契约一致；`export_to_sb3_zip` 用 `contract.image_shape_hwc` 替代硬编码 `(120,160,3)` 并内嵌契约；`self_check` 按契约尺寸生成测试图并回读校验 `contract_match`；CLI 要求 `pass and contract_match` 同时过；summary 记录契约 |
| `scripts/rl_teleop_record.py` | eval-mode 录制闭环按 §3.7 重写；`--spawn-lateral` 标明 M 单位并经 `lateral_m_to_sim_offset` 转 W；锚改 `load_cte_anchor` |
| `scripts/rl_eval_human.py` | 重写为直接消费 `eval_frames.jsonl` 并用 `reward()` 重放（见 §3.7） |
| `scripts/rl_beta_analyze.py` | 重写为独立双口径（局部 `vel` 法 + `Δpos+yaw` 法），不再过滤掉 `|β|>90°` 样本，`gyro` 诊断轴改 `gyro_y` |
| `donkeycar/templates/cfg_simulator.py` | 仅加注释说明模板 320×240 模型回退尺寸与 RL 契约 160×120 的边界（不改任何数值配置） |
| `donkeydrifter/rl/__init__.py` | 导出 `PolicyContract`、`DEFAULT_CONTRACT` |

---

## 5. S0 验收证据汇总

### 5.1 单元测试与模板测试

```bash
.venv/bin/python -m pytest tests/rl -q
# 结果：110 passed（含新增契约、单位、β 恒等式、async 锁存、人驾打分、128×96 非默认尺寸导出测试）

.venv/bin/python -m pytest donkeycar/tests/test_template_complete_gym_wiring.py \
    donkeycar/tests/test_tflite_input_shape.py -q
# 结果：10 passed
```

### 5.2 实机口径探针（`scripts/rl_telemetry_contract_probe.py`）

命令：`.venv/bin/python scripts/rl_telemetry_contract_probe.py --port 9553` → **退出码 0，`ALL_PASS=True`**：

| 探针项 | 实测关键数值 | 判定 |
|---|---|---|
| A 横向尺度 | `pos` 位移/`lat` 斜率中位 `0.12364`（期望 `0.125`）；`env cte_m − cte_raw/8` 最大误差 **0.0** | PASS |
| B state 同源 | 原始遥测（未标 `cte_unit`）经 `build_state_vector` vs env 内部 `_build_state_vec` 最大差 **0.0** | PASS |
| C 物理 dt | `dt_s/sim_dt_s` 全部精确 `0.05`；墙钟耗时中位 `0.00907s`；`speed/(|Δpos|/0.05s)` 中位 `1.0253` | PASS |
| D 局部速度与 β | 世界速度旋转后与 `Δpos` 余弦中位 **1.0**；`β_vel` vs `β_dpos` 绝对差 p50 `0.144°`、p90 `1.083°` | PASS |
| E 课程单位与朝向 | 逐对请求 M ↔ 实测 `cte_m` 斜率 **0.9981**、中位误差 `0.0016 m`；`heading=8°` 偏移 `[-7.58°, +7.97°]`（正 21/负 17） | PASS |
| F v2 line 锚 + 契约 | 带 `DEFAULT_CONTRACT` + v2 锚跑满 20 步，`state[0]=cte/2` 与 reward 全部有效 | PASS |

探针结束后 `stop_sim` 精确清理对应实例，`lsof` 与 `ps` 确认无残留 `donkey_sim`。

### 5.3 BC 数据 → 训练导出 → PPO 热启动 → 评测 契约链端到端实测

1. v2 重锚：`scripts/bc_reanchor.py --out outputs/bc_data_web2_anchor_v2 --driveline docs/arch/rl-m4-driveline.json` 成功，`mean|cte_center_m|=0.386 M`、`mean|cte'|=0.358 M`、硬门 PASS（输出到独立 `_v2` 目录，未覆盖历史本地目录 `outputs/bc_data_web2_anchor`）。
2. BC 训练导出：`bc_train.py --data outputs/bc_data_web2_anchor_v2 --mode state --epochs 1 --skip-probe --out outputs/s0_bc_v2_smoke/bc` → 导出 `bc.zip` 内嵌契约，`self-check max|SB3−BC| = 0.00e+00`，`contract_match=True`。
3. PPO 热启动：`rl_train.py --resume outputs/s0_bc_v2_smoke/bc.zip --cte-anchor docs/arch/rl-m4-driveline.json --curriculum-lateral 0.2 --steps 2048 ...` → 契约预检通过，2048 步训练正常完成，`final_model.zip` 内嵌契约与 `train_meta.json["contract"]` 完全一致（`control_dt_s=0.05, image=160×120`）。
4. 评测匹配与错配：
   - `rl_eval.py` 匹配 `--time-step 0.05`：正常评测，`contract_source: "model_zip"`。
   - 错配 `--time-step 0.02`：退出码非 0，`ValueError: sync 有效策略周期 0.02×1=0.02s 与契约 control_dt_s=0.05s 不一致`，**未拉起 sim**（端口无 LISTEN）。
   - `--resume` 错配 `--time-step 0.02`：退出码 **2**，日志 `契约/锚预检失败(未启动 sim): ... control_dt_s: 0.05 != 0.02`，**未创建 `run_dir`、未拉起 sim**。

### 5.4 人驾基线工具链实机冒烟（脚本替身，非人驾数据，仅 `outputs/`）

- `rl_teleop_record.py --eval-mode --script straight --duration 20 --eval-episodes 3 ...` + `rl_eval_human.py`：正常产出 `eval_frames.jsonl` 与 `meta.json`、完成打分 json、sim 与连接全部清理。
- 行为符合预期：ep0 跑 192 帧后由真实 sim `terminated` 结束（含 `w_done=-1.0` 罚），ep1 不再首帧误死，跑到 20s 脚本时长上限（200+ 帧）记为未完结尾段并被离线打分正确排除。

---

## 6. 对 M1–M4 历史结论的影响（诚实口径声明）

1. **观测布局版本升级为 `state16_v2`**：`cte` 分量从 W 尺度（`cte_W/2`）变为 M 尺度（`cte_M/2`）、`forward_vel` 改取真前向 `vel_z`、`gyro` 缩放从 `/90`（deg/s 误标）改为 `/2`（rad/s）。因此：
   - **旧的 16 维 M3/M4 checkpoint（无内嵌契约，obs 属 `state16_v1` 尺度）不能直接与 `state16_v2` env 混用做对比评测**（`cte` 输入会小 8 倍、`gyro` 大 45 倍）。`state16_v2` 标签与 `PolicyContract` 正是为了在机器层面区分这一点。
   - M3 历史 held-out 结论（在当时 env 与数据同源自洽下得出）作为历史事实保留；S1 教师应以新 `state16_v2`（及后续观测增维布局）重新训练并以同一新契约做 held-out 对比。
2. **M4 line-anchor D2 结论需重审**：M4 D2 训练建立在「cte 尺度被压缩 ~8 倍 + 课程 lateral 缩 8 倍全落在死区内 + 死区/走廊混用 M 与 W」的畸变通道上。因此 M4 当前的未闭环状态不能归因于「米制走廊/课程方向本身错误」，而主要是**单位换算与尺度错配 bug**。S1 应在修复后的口径上重跑干净的教师基线，而不是在旧 M4 权重上盲目堆预算。
3. **μ=25° 漂移目标角证据作废**：如 §3.2，旧 β 公式与 `|β|≤90` 过滤共同制造了假漂移分布；S1 如需 Phase B 漂移奖励，必须基于真实漂移样本重新标定。

---

## 7. S1 入口行动清单（直接承接本契约）

1. **先定 sim 出界阈值与 `cte` 死区/截断的成对预注册参数**：
   - 显式决定 `max_cte_w`（W，sim 锁存终止）与 `cte_limit`（M，env 截断）的搭配（建议保持 sim 默认 `max_cte_w=8.0`（=1.0 M）时，把 `cte_limit` 设在 `<1.0 M` 以内作为更紧的策略走廊，或反过来显式调大 `max_cte_w` 让 `cte_limit` 生效；二选一写死，不许含糊）。
   - 课程 `lateral` 现在真正以 RC 米 M 生效：在 `max_cte=1.0 M` 下，建议教师课程从 `lateral ≈ 0.25~0.4 M` 起步（留出追走空间，不再拍 ±1.8 M），`heading` 按度给幅度。
2. **教师观测增维（roadmap B.4）后重训 state 教师**：
   - 新观测建议加 `yaw`（`info["car"][2]`，度，可用 `sin/cos` 两维防 wrap 不连续）+ node 进度/前方曲率预览；
   - 一旦维度不再是 16，`PolicyContract.obs_layout` 显式改为对应版本名（如 `"state20_v1"`，env 已支持任何 `state*` 前缀的 `obs_layout` 校验）；`StateBC` 用 `obs_dim=X.shape[1]` 自适应，`bc_train.py` 导出 zip 自动携带新 `obs_layout`。
3. **收口 M4 held-out 与人驾基线**（人驾基线工具链已修好并验证可跑）：按预注册的 `spawn_seed_base=50000+` 同源课程在相同 `cte` M 口径、相同 `max_cte_w` 与 `cte_limit` 下跑 12 局人驾与 held-out 教师对比；人驾实开 12 局需人在键盘/方向盘前执行（脚本替身不能当正式基线数字）。
4. **pixel 学生契约规划（S2 前置）**：默认输入尺寸 160×120；为解决 POMDP（单帧看不到速度/角速度），S2 设计帧堆叠（如 K 帧通道堆叠）或 `[图像, prev_action/紧凑状态]` 输入时，在契约中用独立 `obs_layout`（如 `pixel_k3_v1`）和 `extra` 显式记录堆叠帧数/帧间隔，确保训练 env、数据采集、导出模型与 NPU 输入张量严格同构。
