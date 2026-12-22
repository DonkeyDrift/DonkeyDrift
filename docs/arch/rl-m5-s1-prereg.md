# M5 S1 预注册：前视观测增维教师实验（锁定于正式训练 run 之前）

- 协议版本：`m5-s1-prereg-v1`
- 锁定方式：本文件与 `donkeydrifter/rl/s1_protocol.py`、执行编排器 `scripts/rl_s1_run.py` 先于任何正式 S1 训练 run **commit + push 到 `origin/feat/rl-m5-distill`**；git 提交与推送记录即锁定凭证。
- **预注册纪律**：正式 run 开始后本文件与 `s1_protocol.py` 判定阈值/公式不得修改；确需变更 = 作废全部已完成正式 run、立新版 prereg 重来。冒烟产物（`s1_smoke` 等）不进入本实验统计。
- 前置：M5 S0 已完成（`docs/arch/rl-m5-s0-contract-report.md`）。`cte` 已统一为 M（RC 米），课程 `lateral` 为真 M，β/`vel`/`gyro`/`dt_s`/async 锁存口径已修正。
- 关联报告（实验完成后撰写）：`docs/arch/rl-m5-s1-report.md`。

---

## 一、目的、假设与三态判定

### 1.1 目的

训练能用于 S2 视觉学生蒸馏的 **state 特权教师**（sim 特权状态输入，不直接上真车），并干净回答：

1. 在统一修正口径（`cte` M、`vel` 局部系、`gyro` rad/s、`dt` 物理步长）与相同训练预算/课程/奖励/锚下，**加入车头朝向 `sin/cos(yaw)` 与双尺度前视点相对方位**（`state20_v1`）相比原 16 维布局（`state16_v2`）是否提升 held-out 表现；
2. 教师对 **0 / 1 / 2 步动作纯延迟**（对应额外 0 / 50 / 100 ms 死时间）的敏感度曲线，供 S3 sim-to-real 延迟随机化定区间。

### 1.2 两臂（唯一差异 = `obs_layout`）

| 臂 | `obs_layout` | 观测构成 |
|---|---|---|
| **B0（基线）** | `state16_v2` | 16 维（`cte_M/2, speed/10, vel_z/10, 局部vel/5, gyro(rad/s)/2, accel/10, pos_xz/50, prev_steer, prev_throttle`） |
| **B1（前视增维）** | `state20_v1` | B0 前 16 维**逐位相同** + `[sin(yaw), cos(yaw), F(L=1.0m), F(L=2.5m)]`；其中 `F(L) = clip(wrap_deg(atan2(P_L.x−x, P_L.z−z) − yaw)/30, −2, +2)`（中心线 `docs/arch/rl-m4-centerline.json` 折线弧长前视点，M 尺度） |

除 `obs_layout`（及因此需配套的 `StateBC` 输入维数、BC 数据集 `state` 列维度）外，两臂数据帧源、锚、奖励、课程、训练步数、PPO 超参、选模与评测参数**逐项相同**。

### 1.3 配对三态结论（B1 vs B0，held-out `d=0`）

设每个种子 `s ∈ {7,8,9}` 的 held-out 均值为 `mean_ep_rew`（每种子 2 个重拉 sim 实例 × 12 局 = **24 局**合并均值，与 M3 同口径）：

- `Δ_s = mean_ep_rew(B1, s) − mean_ep_rew(B0, s)`，阈值 `T_s = 0.10 × |mean_ep_rew(B0, s)|`：
  - **H1（支持前视增维有效）**：`Δ_s ≥ +T_s` 的种子数 ≥ 2/3；
  - **H2（推翻/前视增维有害）**：`Δ_s ≤ −T_s` 的种子数 ≥ 2/3；
  - **H0（不确定/无明显差异）**：其余情形。
- 附注信息（只记录、不改判据）：若 B0 同时满足 `mean_offtrack_rate ≤ 0.05` 且 `mean_step_budget_rate ≥ 0.90`，置 `b0_ceiling_saturated=True`（提示走廊内接近天花板）。

---

## 二、实验参数总表（全部锁定）

| 项 | 锁定值 |
|---|---|
| sim 构建与墙钟帧率 | `/Users/hwp/Dev/DKC/sdsandbox/build/donkey_sim.app`（2026-12-13 构建）；`sim_max_fps = 2000`（sim CLI `--max_fps 2000` 解除默认 120fps 主循环墙钟帽；S1 预检实测同 seed 同动作 200 步位置差 max abs = **0.0**，单 sim 回到 ~388 步/s，物理轨迹不变） |
| 步进与策略周期 | `sync_mode=True`，`sync_time_step = control_dt_s = 0.05 s`（20 Hz），`frame_skip = 1`；动作 `[steer, throttle] ∈ [-1,1]^2`（无 brake 维） |
| 契约 `image_width/height` | `160 / 120`（state 策略不用图，契约字段与全局默认一致） |
| cte 锚与尺度 | `line` 锚：`docs/arch/rl-m4-driveline.json`（`format_version=2, cte_to_m=0.125`）；env 输出 `cte` 恒为 **M（RC 米）** |
| 奖励 `RewardConfig` | `w_cte=1.0, cte_deadband_m=0.25, cte_huber_delta_m=0.25, w_drift=0.0, drift_mu_deg=25.0, drift_sigma_deg=10.0, drift_speed_floor_mps=2.0, drift_speed_ref_mps=6.0, w_progress=1.0, progress_speed_floor_mps=0.3, w_overspeed=0.5, speed_max_mps=8.0, w_step=0.0, w_timeout=0.0, w_done=1.0, node_spacing_m=1.0`（progress node 法单位=节点差，与 M3/M4 一致；`w_drift=0` 故 μ/σ 不参与计算） |
| 走廊与 sim 出界阈值（成对锁定） | `cte_limit = 1.0 M`（围绕行车线走廊截断，env `truncated`）；`max_cte_w = 12.0 W`（=1.5 M 离 sim 中心线外圈锁存安全网，避免 sim 默认 8 W=1.0 M 抢在走廊阈值前触发）；`max_episode_steps = 2000` |
| 标定依据（开跑前人驾离线统计） | 同一 v2 line 锚下人驾 `|cte'_line|` 分位：p50=0.274 M、p90=0.795 M、p95=0.993 M；`|cte'_line|>1.0 M` 占比 **4.90%** → 走廊 `1.0 M` 对人驾分布不过苛；死区 `0.25 M` 接近人驾中位偏移 |
| 出生课程 | `SpawnCurriculum(lateral=0.2 M, heading=8.0°)`（`lateral` M 内部 ×8 转 W `lateral_offset`，`heading_noise=8.0` 由 sim 按 seed 均匀抽 ±8°）。训练 worker 课程种子 = `PPO seed + rank × 1000`（`rank ∈ 0..3`）；held-out 课程种子基数 = **50000** |
| 训练预算 | **300,000 环境转移总步数/种子**（`--steps 300000`，`learn(total_timesteps=300000, reset_num_timesteps=True)`，多 env 下为各 worker 合计总转移） |
| 并行与调度 | 每 run `--envs 4`（`ThreadedVecEnv` 4 线程并发步进 4 个独立 sim）。全局最多 **2 个训练 run 并发**，端口基准槽 `11000`、`11100`（各 run 内部 worker 端口 `base + 3*i` i∈0..3、EvalGate `base+50`、校准闸 `base+60`，互不重叠）。任务按 `(B0,s), (B1,s)` 同 seed 配对提交，使同 seed 两臂在 2 槽内同批/相邻时段运行（减小机器负载时段偏差） |
| PPO 超参 | `MlpPolicy`（SB3 默认 `[64,64]` Tanh），`lr = 1e-4`（续训强制 1e-4），`ppo_n_steps = 512`（每 env；单轮 rollout 合计 `512×4 = 2048` 转移），`batch_size = 64`，`gamma = 0.99`，其余 SB3 2.9.2 默认；`device` 由 SB3 默认（本机实测解析为 `cpu`） |
| BC 训练数据 | 由 `scripts/bc_build_state_v2_data.py` 从 `outputs/bc_data_web1_clean`（12,583 帧 / 35 局）重建 `state`（保留 image/action/meta）：`outputs/bc_data_s1_16_v2`（16 维）与 `outputs/bc_data_s1_20_v1`（20 维），`line` 锚 M 口径，离线 node 用 `nearest_node_seq(pos, window=32, ep_ids)`，局首 `prev_action=(0,0)`。已验证 `roundtrip_max_diff=0.0` 与五门 `gates_pass_all_hard=True`（在线 env 用 sim `active_node`，离线 node 映射差仅对应相邻平滑 offset 厘米级差异，如实声明） |
| BC 训练超参（每臂各训一次） | `scripts/bc_train.py --mode state --epochs 25 --lr 3e-4 --batch 256 --hard-oversample 0.3 --seed 0 --time-step 0.05 --obs-layout <臂标签>`（brake>0 默认过滤；探针硬门不跳过、必须全过；`self_check.pass` 且 `contract_match` 必须为 True，导出 zip 契约 `obs_layout` 与 `state_obs_dim` 匹配） |
| BC 热启动方式 | **B0 的 seeds {7,8,9} 共用 B0 那一个 `bc.zip`** `--resume`；**B1 的 seeds {7,8,9} 共用 B1 那一个 `bc.zip`** `--resume`。`rl_train` 预检 `--resume` zip 内嵌契约与本 run 契约（`control_dt_s`、`obs_layout`、`state_obs_dim` 等）一致才启动 sim |
| 内部周期快照 | `--eval-every 50000`（总转移间隔）、`--gate-episodes 3`（内部课程种子 offset `5000 + num_timesteps`，与 30000/50000 系不重叠），内部 EvalGate 奖励/走廊/锚与训练一致，改进时保存 `snap_<steps>/model.zip`；`CheckpointCallback` 按 `save_freq = 25_000 // envs = 6250`（vec 步）≈ 每 25,000 总转移存 `ckpt/ppo_<steps>_steps.zip`。所有导出/ckpt/snap zip 均内嵌训练契约（含 `reward_cfg`） |

---

## 三、模型选择（验证集与 held-out 严格隔离）

### 3.1 候选集（每 run 固定、去重后最多 4 个）

1. `final_model.zip`（300k 终点）；
2. `ckpt/` 中 `num_timesteps` 最接近 **150,000** 的 `ppo_<N>_steps.zip`；
3. `ckpt/` 中最接近 **250,000** 的 `ppo_<N>_steps.zip`；
4. `eval_gate.json` 最后一个 `snapshot != None` 记录对应的 `snap_*/model.zip`（不存在则略去）。

去重规则：按 `realpath` 去重（按上述顺序保留首个来源名）。

### 3.2 验证集评测与选模公式

- 评测执行器：`scripts/rl_eval.py`（`predict(deterministic=True)`），**每个候选**跑 **1 sim 实例 × 12 局**；
- 验证集 `spawn_seed_base = 30000`（训练课程种子为 7/8/9 系 + offset，held-out 为 50000，互不重叠）；
- 走廊/课程/`max_steps=2000`/`max_cte_w=12.0`/`time_step=0.05` 与 held-out 完全相同；奖励权重自动取模型契约中的训练 `reward_cfg`（即 `cte_deadband=0.25, huber=0.25` 等）；
- 选模排序键（`select_validation_candidate`，严格按序）：
  1. `mean_ep_rew` **降序**；
  2. `step_budget_rate` 降序；
  3. `offtrack_rate` 升序；
  4. `ckpt_step` 升序（文件内记录步数较小者优先）。

胜出的候选拷贝为该 run 的正式代表模型 `<run_dir>/selected_model.zip`（重嵌契约并记 sha256），全部候选验证分数写入 `selection.json`。选模阶段只使用 `30000` 验证集结果，**绝不使用 `50000` held-out 分数挑选模型**。

---

## 四、held-out 与延迟敏感度评测（锁定）

对 6 个 `selected_model.zip`（2 臂 × 3 seeds），按全部 3 档延迟评测：

- 延迟档位：`d ∈ {0, 1, 2}`（`action_delay_steps = d`，env 动作通道 FIFO 纯延迟，`d=0` 零延迟恒等；`d=1/2` 对应额外 50 ms / 100 ms 物理动作死时间，`prev_action` 观测记录实际下发的已执行动作；物理步长恒为 `0.05s` 不变）；
- 每组评测：**2 个独立重拉 sim 实例 × 每实例 12 局 = 24 局**（沿用 M3 prereg「2 重拉实例测 PhysX 实例方差」口径，两实例共用 `spawn_seed_base = 50000`，局参数与验证集除种子基数外完全一致；结果同时记录合并 24 局指标与两实例各自 `mean_ep_rew`）；
- 配对保证：同一 `(arm, seed)` 在 `d=0,1,2` 上面对完全相同的 2×12 spawn 序列（`SpawnCurriculum(seed=50000)`），可做严格配对延迟衰减分析；
- 合并指标口径（`summarize_episodes`）：`mean_ep_rew`（24 局 `ep_rew` 算术均值）、`offtrack_rate`（`end_reason` 以 `cte_limit` 开头的局占比）、`terminated_rate`（sim `terminated` 局占比）、`step_budget_rate`（`step_budget` 跑满 2000 步局占比）、`mean_ep_len`；
- 并发与端口：held-out 评测最多 **4 个 sim 并发**，从端口基准槽池 `{13000, 13100, 13200, 13300}` 领取/归还（验证选模槽池 `{12000, 12100, 12200, 12300}`，训练槽池 `{11000, 11100}`；各阶段时间不交叠、各阶段内槽基准间隔 100 且每实例仅占 `port`/`port+1` → 结构性无端口冲突）；sim 生命周期由各脚本精确子进程 `Popen` 清理，严禁 `pkill`。

---

## 五、绝对门与 S2 蒸馏教师选定规则（锁定）

### 5.1 教师绝对门（沿用 M4 prereg 已锁定门值，作用于 `d=0` 的 3 种子均值）

对每臂分别计算 3 种子（s∈{7,8,9}）24 局合并指标的均值 `mean_offtrack_rate`、`mean_step_budget_rate`：

- `mean_offtrack_rate ≤ 0.15`（`ABS_OFFTRACK_MEAN_MAX`）；
- `mean_step_budget_rate ≥ 0.60`（`ABS_STEP_BUDGET_MEAN_MIN`）。

两条同时满足记该臂 `pass = True`（任一指标缺失视为不过）。

### 5.2 蒸馏教师选定规则

记 `b0_ok`、`b1_ok` 为两臂绝对门结果，`code` 为三态结论：

1. **两臂都过**（`b0_ok and b1_ok`）：
   - `code == "H1"` → 选 **B1**；
   - `code == "H0"` 且 `mean_rew(B1) ≥ 0.9 × mean_rew(B0)` → 选 **B1**；
   - 其余（含 `code == "H2"`）→ 选 **B0**。
2. **仅一臂过**（`b0_ok ^ b1_ok`）→ 选过门那一臂。
3. **两臂都未过** → `selected_teacher_arm = None`，**`s1_teacher_gate_pass = False`：S1 教师未达标，禁止进入 S2 蒸馏**，如实报告数值与失败原因，后续若要加预算/调配方必须另立预注册。

### 5.3 延迟敏感度与 S3 建议区间算法（纯计算，不作门判定）

对每臂 `B0/B1` 计算 `d=0,1,2` 的 3 种子均值曲线（`mean_ep_rew`、`mean_step_budget_rate`、`mean_offtrack_rate`）及 `step_budget_drop_vs_d0 = step_budget(d=0) − step_budget(d)`，按固定规则给出 S3 训练延迟随机化参考：

- `s3_suggested_max_action_delay_steps = max{ d ∈ {0,1,2} : step_budget_drop_vs_d0 ≤ 0.20 }`（若无满足项记 0）。

---

## 六、人驾基线状态（诚实声明）

- 人驾基线 12 局**必须由人在环实开**；本轮自动化执行**不使用脚本替身数据充当人驾基线**，S1 报告中人驾基线状态记为 **`PENDING_HUMAN_DRIVER`**，不进入任何假设检验与绝对门计算（教师门只用上面 §五 的仿真 held-out 绝对门，已预注册锁定）。
- 供人工实开的一键同参命令已就绪（与 S1 held-out 同课程种子 50000、同走廊 1.0 M、同 `max_cte_w` 12.0 W、同奖励 deadband/huber、同锚；仅控制模式为人驾自然 async 节拍，与 RL sync 0.05 的差异如实声明）：

```bash
.venv/bin/python scripts/rl_teleop_record.py --eval-mode --eval-episodes 12 \
  --eval-seed-base 50000 --cte-anchor docs/arch/rl-m4-driveline.json \
  --eval-cte-limit 1.0 --max-cte-w 12.0 --eval-max-steps 2000 \
  --eval-curriculum-lateral 0.2 --eval-curriculum-heading 8.0 \
  --cte-deadband-m 0.25 --cte-huber-delta-m 0.25 \
  --out outputs/bc_human_eval_s1 --port 13501

.venv/bin/python scripts/rl_eval_human.py \
  --data outputs/bc_human_eval_s1 --tag m5_s1_human
```

（按键：`w/s` 油门、`a/d` 转向、`space` 刹车、`q` 退出并落盘；工具链已在 S0 修复并实机冒烟验证。）

---

## 七、产物索引（锁定路径）

- 正式训练目录：`outputs/rl_runs/s1_{B0|B1}_s{7|8|9}/`（含 `train_meta.json`、`components*.jsonl`、`ckpt/`、`snap_*/`、`selection.json`、`selected_model.zip`、`final_model.zip`）；
- 编排器产物：`outputs/s1_runs/`（`bc_summary.json`、`selection_summary.json`、`val_eval/`、`heldout_eval/`、`heldout_summary.json`、`s1_verdict.json`、`logs/`）；
- 训练与评测脚本：`scripts/rl_train.py`、`scripts/rl_eval.py`、`scripts/bc_train.py`；协议纯函数：`donkeydrifter/rl/s1_protocol.py`。
