# M5 S1 v2 实验报告：几何 cte 同源口径下教师过门（B1 `state20_v1`）

- 日期：2026-12-23 · 分支：`feat/rl-m5-distill`
- 预注册：`m5-s1-prereg-v2`（[rl-m5-s1-prereg-v2.md](rl-m5-s1-prereg-v2.md)），锁定 commit **`65a21fa56a332751cb7eff32d9da1530f821bf93`**（commit 时间 `2026-12-23T03:08:46+08:00`，已推送 `origin/feat/rl-m5-distill`；正式 run 于 `03:08:56` 启动，**先锁定推送、后开正式 run**）。
- 证据留档（已入库）：[rl-m5-s1-v2-verdict.json](rl-m5-s1-v2-verdict.json)、[rl-m5-s1-v2-selection-summary.json](rl-m5-s1-v2-selection-summary.json)、[rl-m5-s1-v2-train-attempts.json](rl-m5-s1-v2-train-attempts.json)、[rl-m5-s1-v2-lap-probe.json](rl-m5-s1-v2-lap-probe.json)；v3 geom 锚 [rl-m5-s1r-geom-driveline.json](rl-m5-s1r-geom-driveline.json)。原始训练权重在 `outputs/rl_runs/s1v2_<arm>_s<seed>/`（gitignored），评测/选模原始 JSON 在 `outputs/s1_v2_runs/`。
- 上一轮记录：S1 v1 报告 [rl-m5-s1-report.md](rl-m5-s1-report.md)（提交 `634370ec`，按原预注册判未通过）。

## 一、结论先行

- **教师绝对门：通过（`s1_teacher_gate_pass = true`）**；**配对三态：`H1`**（`H1` 通过种子 `3/3`，`H2` `0/3`）。
- **选定蒸馏教师臂：`B1`** → `obs_layout = state20_v1`（20 维，含 `sin(yaw), cos(yaw)` 与 1.0 m / 2.5 m 前视相对方位），`cte_mode = geom`（纯几何 `TrackGeometry` 口径）。按预注册 §5.3「仅一臂过门 → 选过门那一臂」，**允许进入 S2 蒸馏**（蒸馏动作本身须另立 S2 预注册）。
- **过门臂 held-out（`d=0`，3 种子合计 72 局）**：`step_budget_rate = 1.0`（72/72 满 2000 步 / 100 s）、`offtrack_rate = 0.0`、`terminated_rate = 0.0`、`mean_ep_rew = 2038.60`（B0 三种子分别为 115.52 / 105.12 / 101.29，全部未过门）。
- **动作延迟容忍（额外 FIFO 死时间）**：B1 在 `d=1`（额外 `+50 ms`，即 1 个 20Hz 控制步）仍 **72/72 满局、0 越界、0 撞墙**，奖励保留率 `0.9262 ≥ 0.80`；`d=2`（额外 `+100 ms`）满局率跌至 `0.6667`（保留率 `0.5478`）。非退化规则给出 **`s3_suggested_max_action_delay_steps = 1`（额外死时间 ≤ 50 ms）**。
- **人驾基线：`PENDING_HUMAN_DRIVER`**（必须由真人实开 12 局；本报告与全部脚本均未使用脚本替身冒充人驾）。同参命令见 §八。

## 二、预注册纪律与可复核性核验

| 核验项 | 结果 |
|---|---|
| v2 预注册/协议/runner 锁定后零改动 | `git diff 65a21fa5 -- docs/arch/rl-m5-s1-prereg-v2.md donkeydrifter/rl/s1_v2_protocol.py scripts/rl_s1_v2_run.py` 输出 **0 字节**（报告生成时实测断言通过） |
| v1 预注册与 `s1_protocol.py` 零改动 | `git diff cd486927 -- docs/arch/rl-m5-s1-prereg.md donkeydrifter/rl/s1_protocol.py` 输出 **0 字节** |
| BC 热启动未重训/未换权重 | `stage_precheck` 强校验 SHA256 与契约通过：B0 `6b2e42a7…edc32`（`val_mse=0.007293`）、B1 `d75dde9e…add73`（`val_mse=0.007552`），`extra.cte_mode='geom'` |
| 验证集与 held-out 隔离 | 选模只用 `spawn_seed_base=30000`（12 局/候选）；held-out 只用 `50000`（2 实例 × 12 局 = 24 局/模型/延迟档，同 `(arm,seed)` 的 `d=0,1,2` 共享相同 spawn 序列）；纯 BC 参考单列不进判定 |
| 训练预算与 PPO 参数落盘一致 | 6/6 run 的 `train_meta.json` 均为 `new_steps=300000`、实际 `total_timesteps=301056`（`147 × 2048` 整 rollout 步进）、`target_kl=0.05`、`ppo_n_steps=512`、`batch_size=64`、`lr=1e-4`、`cte_mode='geom'` |
| 模型产物一致性 | 6 个 `selected_model.zip` 当前文件 SHA256 与 `selection_summary.json` 记录逐一相等；均可被 `stable_baselines3.PPO.load` 加载并对 16/20 维输入正常 `predict(deterministic=True)` |
| 中断/重试与残留 | 6 个训练 run **全部第 1 次尝试成功**（`train_attempts.jsonl` 6 条 `success`）；全部评测日志 grep 无 `Traceback`、无 `EXIT [1-9]`；跑完后 `ps` 无 `donkey_sim` 残留；本轮未发生 v1 的 Dock 外部强杀事件 |

### 墙钟与吞吐

- 全流程总墙钟：`03:08:56` → `03:43:42`（**34 分 46 秒 / 2086.3 s**）：`train` `03:08:56–03:33:32`（24 分 36 秒，≤2 并发），`select` `03:33:32–03:38:00`（4 分 28 秒，≤8 并发 sim，54 个候选 × 12 局 = 648 局），`heldout` `03:38:00–03:43:42`（5 分 42 秒，≤6 并发 sim，36 个正式任务 + 4 个 BC 参考任务 = 40 个实例任务 × 12 局 = 480 局），`verdict` <1 s。

| Run | 训练 attempt | 训练 `wall_s`（不含 EvalGate 外的重试） | `steps_per_s_incl_updates` | 训练内 EvalGate `mean_rew`（50k→300k） |
|---|---|---|---|---|
| `s1v2_B0_s7` | 1（成功） | 429.0 | 701.7 | 50k:17.6 → 100k:33.3 → 150k:77.4 → 200k:78.2 → 250k:47.9 → 300k:92.7 |
| `s1v2_B0_s8` | 1（成功） | 425.2 | 708.0 | 50k:14.6 → 100k:31.4 → 150k:55.0 → 200k:63.6 → 250k:44.2 → 300k:96.6 |
| `s1v2_B0_s9` | 1（成功） | 426.0 | 706.7 | 50k:40.4 → 100k:26.7 → 150k:77.9 → 200k:62.8 → 250k:48.4 → 300k:92.2 |
| `s1v2_B1_s7` | 1（成功） | 459.8 | 654.7 | 50k:2038.6 → 100k:401.2 → 150k:226.1 → 200k:130.1 → 250k:99.3 → 300k:139.3 |
| `s1v2_B1_s8` | 1（成功） | 453.7 | 663.6 | 50k:2037.3 → 100k:156.3 → 150k:143.3 → 200k:132.4 → 250k:97.4 → 300k:139.3 |
| `s1v2_B1_s9` | 1（成功） | 455.2 | 661.4 | 50k:2036.8 → 100k:157.9 → 150k:143.6 → 200k:482.0 → 250k:99.1 → 300k:139.6 |

## 三、三态判定与教师绝对门

### 3.1 配对三态（held-out `d=0`，每模型 24 局）

| seed | B0 `mean_ep_rew` | B1 `mean_ep_rew` | Δ(B1−B0) | 阈值 `0.1·abs(B0)` | H1 | H2 |
|---|---|---|---|---|---|---|
| 7 | 115.52 | 2039.77 | +1924.26 | 11.55 | 是 | 否 |
| 8 | 105.12 | 2038.50 | +1933.38 | 10.51 | 是 | 否 |
| 9 | 101.29 | 2037.53 | +1936.24 | 10.13 | 是 | 否 |
| **合计判定** | | | | | **3/3 → `H1`** | 0/3 |

### 3.2 教师绝对门（v2 比 v1 多一条 `terminated ≤ 0.20`，门更严）

| 臂 | `mean_offtrack_rate` ≤0.15 | `mean_step_budget_rate` ≥0.60 | `mean_terminated_rate` ≤0.20 | 综合 `pass` |
|---|---|---|---|---|
| **B0** | 0.0555 | 0.0000 | 0.9445 | **❌ 未过** |
| **B1** | 0.0000 | 1.0000 | 0.0000 | **✅ 过** |

### 3.3 与 S1 v1 对照（诚实口径说明）

| 项 | S1 v1（`m5-s1-prereg-v1`） | S1 v2（`m5-s1-prereg-v2`） |
|---|---|---|
| `cte` 口径 / `progress` | `sim`（受 `iActiveSpan` 滞后假尖峰影响）/ 节点法 | `geom`（`TrackGeometry` 同源索引）/ 几何弧长法（M） |
| `w_progress` / `max_cte_w` / `target_kl` | 1.0 / 8.0 W / SB3 默认（未启用） | 4.0 / 40.0 W（5.0 M 外圈安全网）/ 0.05 |
| 候选集与选模 | v1 规则（晚期 ckpt 为主） | 25k–300k 早中期 ckpt + `final` + 最佳内部 gate 快照；两档验证选模 |
| 教师绝对门 | `offtrack≤0.15`、`step_budget≥0.60` | 同左 **+ `terminated≤0.20`（更严）** |
| `pair_verdict_code` | `H1`（H1 3/3） | `H1`（H1 3/3） |
| B0 `offtrack / step_budget` | 0.0417 / 0.0 | 0.0555 / 0.0 |
| B1 `offtrack / step_budget` | 1.0 / 0.0 | 0.0 / 1.0 |
| `s1_teacher_gate_pass` / 选臂 | `false` / `None` | **`true` / `B1`** |

> **归因边界（必须如实说明）**：v1→v2 同时改变了 `cte` 几何化与同源索引、锚文件 v3、`max_cte_w`、弧长 `progress` 与 `w_progress=4.0`、`target_kl=0.05`、候选集与两档选模规则，属于**口径整体修复重测**，不能把 v1→v2 的整体翻案单独归因于某一个因子。**严格受控的对比是 v2 内部的 B0 vs B1**（二者仅观测布局 `state16_v2` vs `state20_v1` 不同，cte 口径、锚、奖励、课程、预算、BC 超参、选模规则完全相同），在该严格配对下 B1 3/3 种子 H1 且唯一过门。

## 四、held-out `d=0` 逐模型结果与选模来源

| Run | 选中来源 | 选中步数 | `mean_ep_rew` | 满局率 `step_budget` | 越界率 `offtrack` | 终止率 `terminated` | 平均局长 | 起点线完成圈数 `lap_count` 均值(min–max) | 平均 `abs(cte′)` (M) |
|---|---|---|---|---|---|---|---|---|---|
| `s1v2_B0_s7` | `final_model` | 301056 | 115.52 | 0.000 | 0.0833 | 0.9167 | 183.1 | 0.00 (0–0) | 0.2721 |
| `s1v2_B0_s8` | `eval_gate_best_mean_rew` | 300000 | 105.12 | 0.000 | 0.0000 | 1.0000 | 157.2 | 0.00 (0–0) | 0.2557 |
| `s1v2_B0_s9` | `ckpt_near_300000` | 300000 | 101.29 | 0.000 | 0.0833 | 0.9167 | 163.8 | 0.00 (0–0) | 0.2680 |
| `s1v2_B1_s7` | `ckpt_near_50000` | 50000 | 2039.77 | 1.000 | 0.0000 | 0.0000 | 2000.0 | 6.83 (6–7) | 0.1981 |
| `s1v2_B1_s8` | `eval_gate_best_mean_rew` | 50000 | 2038.50 | 1.000 | 0.0000 | 0.0000 | 2000.0 | 6.83 (6–7) | 0.2025 |
| `s1v2_B1_s9` | `ckpt_near_50000` | 50000 | 2037.53 | 1.000 | 0.0000 | 0.0000 | 2000.0 | 6.83 (6–7) | 0.2200 |

- **选中模型 ZIP（S2 教师产物）与 SHA256**：
  - `s1v2_B0_s7`：`outputs/rl_runs/s1v2_B0_s7/selected_model.zip`，SHA256 `485864bd60cd23032fa0a100bad6b1a09e75d90fbbe668e98fe6df1d5b9da644`
  - `s1v2_B0_s8`：`outputs/rl_runs/s1v2_B0_s8/selected_model.zip`，SHA256 `9a7dccfe1c4248544dbaa2d4ae20e0628618893b0496c2140798df79e4e6d333`
  - `s1v2_B0_s9`：`outputs/rl_runs/s1v2_B0_s9/selected_model.zip`，SHA256 `1cb55bf900a9e34349b2234393314897bbbd9002c3908277afefd4d72e8017ed`
  - `s1v2_B1_s7`：`outputs/rl_runs/s1v2_B1_s7/selected_model.zip`，SHA256 `4cd8941818bab67dcc31433233bed182a6eaa96fb84d1f2aa054e77520dfe846` **（S2 教师）**
  - `s1v2_B1_s8`：`outputs/rl_runs/s1v2_B1_s8/selected_model.zip`，SHA256 `91ee25b0bc4905676f99025568174dc89ae2b157e11165ed54578ff2e97c62e8` **（S2 教师）**
  - `s1v2_B1_s9`：`outputs/rl_runs/s1v2_B1_s9/selected_model.zip`，SHA256 `7f62d204e922ccac7d3cb68231f96fc05c045b301dc320dd803ec9a404138463` **（S2 教师）**

### 4.1 教师质量物理一致性核验（排除弧长进度刷分假象）

- B1 `d=0` 三种子平均奖励分解（每局 2000 步）：`cte=-8.949`、`progress=2047.549`、`drift=0`、`overspeed=0`、`done=0`，总奖励由真实前向弧长进度贡献，无碰撞/超速罚。
- 初看似乎有矛盾：按 `progress / w_progress` 反推几何弧长里程约 `511.9 M/局`，约为中心线周长 `64.5768 M` 的 `7.93` 倍，而 `episodes_detail` 里 `lap_count` 均值只有 `6.83`（6–7）。**事后专项探针**（`s1v2_B1_s7/selected_model.zip` 独立 sim 跑 1200 步 = 60 s 仿真时间，留档 `rl-m5-s1-v2-lap-probe.json`）查清了三件事：
  1. **`arc_delta` 无重复计数**：连续 200 步窗口内，`ds_cumsum` 增量与 `arc_s` 端点模周长差精确相符（例如 400→600 步 `ds` 增 `51.30 M`，而 `(49.75 − 63.04) mod 64.5768 = +51.29 M`），逐段望远镜求和闭合；表面采样点上 `arc_s` 从 `63.04` 变 `49.75` 是刚好每 200 步绕完 `0.792` 圈后的模周长回绕，不是倒退。
  2. **真实物理位移与速度吻合**：1200 步累计真实欧氏位移（`||Δpos_xz||` 逐步求和，M）= `291.86 M`，同时 `info['speed']` 均值 `4.874 M/s × 60 s = 292.44 M`，二者差 `0.2%`；投影弧长 `305.84 M` 比欧氏折线长 `4.8%`（曲线路径弧长大于弦长折线的正常几何关系），无任何凭空放大。
  3. **`lap` 与 `lap_count` 是两个不同来源的字段**：`info['lap']`（探针 1200 步时为 `5`）是 sim `TcpCarHandler.cs:302–305` 在**滞后索引 `iActiveSpan` 从 `>0.9N` 绕回 `<0.1N`** 时递增的计数（`iActiveSpan` 每帧最多 +1，探针实测 `max active_node 单步增量 = 1`）；而 `info['lap_count']`（探针 1200 步时为 `4`）来自 `gym_donkeycar/envs/donkey_sim.py:311–317` 的 **`on_collision_with_starting_line` 物理起点线碰撞事件**（首次触碰仅武装计时器不计数，`last_lap_time` 因 sync 下 `timeStamp` 口径为 `0.0` 不可用）。净弧长圈数 `4.74`（1200 步 `305.84 / 64.58`）与「完成 4 次完整起点线跨越（首次触碰不计）」、索引回绕 `5` 在相位差内完全一致。2000 步 `lap_count=6–7`（均值 6.83）与约 7.5–7.9 净弧长圈数同样一致。
- 另注：B1 教师 `d=0` 平均 `|cte'|`（相对人驾行车线 geom 锚）为 **`0.2069 M`**（单局最大 `mean_abs_cte` 仅 `0.2230 M`）；作为参照，离线人驾集 `bc_data_web1_clean` 在该 v3 geom 锚下的重锚 `|cte'|` 均值为 `0.3463 M`（p50 `0.2669`、p90 `0.7642`）。两者采集/出生条件不同（人驾 async、RL sync `d=0`），不作严格成绩高下结论，只说明教师轨迹贴合人驾线且稳定度很高。

## 五、延迟敏感度扫描（`d ∈ {0,1,2}`，额外 FIFO 动作死时间 0 / 50 / 100 ms）

> 口径说明：`d` 是在 20Hz 控制环（`control_dt_s=0.05 s`）上额外叠加的 FIFO 延迟步数，`d=1` = 额外 50 ms、`d=2` = 额外 100 ms 纯执行死时间（不含基础感知/链路固定延迟）。

### 臂 B0（`s3_suggested_max_action_delay_steps = 0`）

| `d` | 额外死时间 | `mean_ep_rew`（3 种子均值） | `rew_retention_vs_d0` | `step_budget` | `offtrack` | `terminated` | 各 seed 满局率 (s7/s8/s9) |
|---|---|---|---|---|---|---|---|
| 0 | 0 ms | 107.31 | 1.0000 | 0.0000 | 0.0555 | 0.9445 | 0.000/0.000/0.000 |
| 1 | 50 ms | 78.22 | 0.7289 | 0.0000 | 0.4028 | 0.5972 | 0.000/0.000/0.000 |
| 2 | 100 ms | 46.28 | 0.4313 | 0.0000 | 0.2778 | 0.7222 | 0.000/0.000/0.000 |

### 臂 B1（`s3_suggested_max_action_delay_steps = 1`）

| `d` | 额外死时间 | `mean_ep_rew`（3 种子均值） | `rew_retention_vs_d0` | `step_budget` | `offtrack` | `terminated` | 各 seed 满局率 (s7/s8/s9) |
|---|---|---|---|---|---|---|---|
| 0 | 0 ms | 2038.60 | 1.0000 | 1.0000 | 0.0000 | 0.0000 | 1.000/1.000/1.000 |
| 1 | 50 ms | 1888.25 | 0.9262 | 1.0000 | 0.0000 | 0.0000 | 1.000/1.000/1.000 |
| 2 | 100 ms | 1116.78 | 0.5478 | 0.6667 | 0.3333 | 0.0000 | 0.125/0.917/0.958 |

- **结论**：选定臂 B1 的 `s3_suggested_max_action_delay_steps = 1`（额外死时间 `≤ 50 ms` 时奖励保留率 `92.62%` 且满局率仍 `100%`；额外 `100 ms` 时满局率降至 `66.67%`、越界率升至 `33.33%`）。该规则已在预注册中固定非退化公式（消除了 v1 在 `step_budget(0)=0` 基线上白给 `d=2` 的退化），本轮在 B1 正基线分支生效。B0 因 `d=0` 满局率即为 `0`，按公式给出 `0`。

## 六、验证集选模审计（`30000` 种子，选模阶段不接触 `50000`）

### 6.1 两档选模规则实际起到了决定性作用（关键发现）

1. **B1 的高性能窗口在 `25k–50k`，而非训练末端**：3 个种子的 `25k` 候选在验证集已全部满局（`val_step_budget_rate = 1.0`）；`50k` 的 `ckpt`/`snap` 模型验证满局率 `1.0`（s8 的 `ckpt_50000` 为 `0.9167` 但 `eval_gate` 的 `snap_50000` 为 `1.0`）；**从 `75k` 起 3 个种子的 ckpt 验证满局率全部掉到 `0.0`**，到 `300k`/`final` 验证 `offtrack` 普遍升至 `~1.0`（局长缩到 ~120–137 步，触发 `cte_limit` 走廊截断而非撞墙）。两档规则把 `tier=1`（过验证三门）的 `50k` 模型排在 `tier=0` 的 `300k` 之前，三个种子分别选中 `ckpt_near_50000`（s7、s9）与 `eval_gate_best_mean_rew`（即 `snap_50000`，s8），held-out `d=0` 全部 24/24 满局。**如果图省事只取 `final_model.zip`，B1 三个种子会在 held-out 全部失败。**
2. **`target_kl = 0.05` 没有阻止 `50k` 之后的累积退化（诚实纠偏，不能贪功）**：训练内独立 `EvalGate`（`5000+steps` 课程种子，3 局）在 `50k` 达 `~2037–2039`，到 `100k` 跌到 `156–401`，`300k` 仅 `~139`。SB3 的 `target_kl` 只在单次 `PPO.update` 的 epoch 循环里做 KL 早停，限制不了跨 147 个 rollout 的累积策略漂移与探索噪声带来的分布外移。本轮能拿到过门教师，**直接功臣是预注册里基于探针证据预设的早中期候选覆盖（25k/50k）+ 两档验证选模规则**，不是 PPO 末段自身稳定。对 S2/S3 的直接启示：后续任何 PPO 微调都必须配验证选模/早停，绝不可默认取 `final`。
3. **B0 在 300k 预算与 27 个候选内全程未学会闭环满局**：B0 三个种子共 27 个验证候选的 `step_budget_rate` **全部为 `0.0`**（全落在 `tier=0`），选出的模型在验证集 `mean_ep_rew≈74–75`、held-out `mean_ep_rew≈107`、平均局长 `168.0` 步，主要终止原因是 sim `terminated`（撞墙/翻车/卡死；`d=0` 时 `terminated_rate=0.9445`、越界率仅 `0.0555`，且撞车时平均 `|cte'|` 仍只有 ~0.27 M——车是在**几何锚定误差不大**的情况下撞上了墙/赛道边界或翻车）。

### 6.2 观测结构差异的机理讨论（标注：基于维度构成的合理解释，非单变量消融证明）

- `state16_v2`（B0，16 维，见 `donkeydrifter/rl/env.py:150–155`）= `[cte, speed, forward_vel, vel_x, vel_y, vel_z, gyro_x, gyro_y, gyro_z, accel_x, accel_y, accel_z, pos_x, pos_z, prev_steer, prev_throttle]`：**不含世界航向 `yaw`（或 `sin/cos(yaw)`），也不含前视点方位**。其中 `vel` 是车身局部系速度（S0 实证），其水平分量方向只反映车身侧滑角 β，**不直接给出车头相对赛道切线的航向误差**；`pos_x, pos_z` 虽含世界位置，但策略要从零在 300k 步内自学一张「位置 → 赛道切线方向 + 前方曲率」的非线性查表函数。
- `state20_v1`（B1，20 维）在 B0 前 16 维基础上显式追加了 `[sin(yaw), cos(yaw), L1=1.0m 前视相对方位/30°(clip±2), L2=2.5m 前视相对方位/30°(clip±2)]`（`obs_aug.py:85–117`），把**航向与近期道路几何直接变成线性可分特征**。这合理解释了为什么 B1 在 25k 步就 3/3 种子满局，而 B0 到 300k 仍全部候选 0 满局。同时，B1 过门与 `cte_mode='geom'` 的干净锚定/弧长奖励也密不可分（v1 的 sim cte 假尖峰下两臂均无法在走廊内存活）。

### 6.3 各 run 验证选模汇总

| Run | 候选数 | tier=1 候选数 | 选中 `source` | 选中 `ckpt_step` | 验证 `mean_ep_rew` | 验证 `step_budget` | 验证 `offtrack` | 验证 `terminated` |
|---|---|---|---|---|---|---|---|---|
| `s1v2_B0_s7` | 9 | 0 | `final_model` | 301056 | 75.16 | 0.0000 | 0.0000 | 1.0000 |
| `s1v2_B0_s8` | 9 | 0 | `eval_gate_best_mean_rew` | 300000 | 74.23 | 0.0000 | 0.0833 | 0.9167 |
| `s1v2_B0_s9` | 9 | 0 | `ckpt_near_300000` | 300000 | 73.80 | 0.0000 | 0.0000 | 1.0000 |
| `s1v2_B1_s7` | 9 | 3 | `ckpt_near_50000` | 50000 | 2037.72 | 1.0000 | 0.0000 | 0.0000 |
| `s1v2_B1_s8` | 9 | 3 | `eval_gate_best_mean_rew` | 50000 | 2035.88 | 1.0000 | 0.0000 | 0.0000 |
| `s1v2_B1_s9` | 9 | 3 | `ckpt_near_50000` | 50000 | 2035.73 | 1.0000 | 0.0000 | 0.0000 |

<details><summary>展开全部 6 个 run 的候选验证分数明细（共 54 个候选，点击展开）</summary>

**`s1v2_B0_s7`**

| `source` | `ckpt_step` | 验证 `mean_ep_rew` | `step_budget` | `offtrack` | `terminated` | `mean_ep_len` | 选中 |
|---|---|---|---|---|---|---|---|
| `ckpt_near_25000` | 25000 | 20.17 | 0.000 | 0.333 | 0.667 | 44.2 |  |
| `ckpt_near_50000` | 50000 | 18.67 | 0.000 | 0.417 | 0.583 | 44.2 |  |
| `ckpt_near_75000` | 75000 | 37.41 | 0.000 | 0.250 | 0.750 | 73.2 |  |
| `ckpt_near_100000` | 100000 | 39.52 | 0.000 | 0.333 | 0.667 | 74.2 |  |
| `ckpt_near_150000` | 150000 | 54.78 | 0.000 | 0.250 | 0.750 | 101.5 |  |
| `ckpt_near_200000` | 200000 | 64.37 | 0.000 | 0.167 | 0.833 | 118.7 |  |
| `ckpt_near_300000` | 300000 | 73.58 | 0.000 | 0.000 | 1.000 | 131.0 |  |
| `final_model` | 301056 | 75.16 | 0.000 | 0.000 | 1.000 | 135.0 | ✅ |
| `eval_gate_best_mean_rew` | 300000 | 73.29 | 0.000 | 0.000 | 1.000 | 127.3 |  |

**`s1v2_B0_s8`**

| `source` | `ckpt_step` | 验证 `mean_ep_rew` | `step_budget` | `offtrack` | `terminated` | `mean_ep_len` | 选中 |
|---|---|---|---|---|---|---|---|
| `ckpt_near_25000` | 25000 | 12.33 | 0.000 | 0.250 | 0.750 | 33.7 |  |
| `ckpt_near_50000` | 50000 | 18.55 | 0.000 | 0.417 | 0.583 | 43.7 |  |
| `ckpt_near_75000` | 75000 | 39.00 | 0.000 | 0.250 | 0.750 | 72.9 |  |
| `ckpt_near_100000` | 100000 | 37.88 | 0.000 | 0.333 | 0.667 | 71.6 |  |
| `ckpt_near_150000` | 150000 | 55.35 | 0.000 | 0.250 | 0.750 | 95.6 |  |
| `ckpt_near_200000` | 200000 | 68.34 | 0.000 | 0.167 | 0.833 | 118.9 |  |
| `ckpt_near_300000` | 300000 | 73.20 | 0.000 | 0.083 | 0.917 | 118.8 |  |
| `final_model` | 301056 | 69.54 | 0.000 | 0.083 | 0.917 | 115.1 |  |
| `eval_gate_best_mean_rew` | 300000 | 74.23 | 0.000 | 0.083 | 0.917 | 121.2 | ✅ |

**`s1v2_B0_s9`**

| `source` | `ckpt_step` | 验证 `mean_ep_rew` | `step_budget` | `offtrack` | `terminated` | `mean_ep_len` | 选中 |
|---|---|---|---|---|---|---|---|
| `ckpt_near_25000` | 25000 | 11.81 | 0.000 | 0.333 | 0.667 | 35.9 |  |
| `ckpt_near_50000` | 50000 | 37.03 | 0.000 | 0.250 | 0.750 | 70.8 |  |
| `ckpt_near_75000` | 75000 | 38.36 | 0.000 | 0.250 | 0.750 | 72.7 |  |
| `ckpt_near_100000` | 100000 | 39.65 | 0.000 | 0.250 | 0.750 | 74.2 |  |
| `ckpt_near_150000` | 150000 | 61.24 | 0.000 | 0.250 | 0.750 | 106.4 |  |
| `ckpt_near_200000` | 200000 | 59.39 | 0.000 | 0.250 | 0.750 | 105.2 |  |
| `ckpt_near_300000` | 300000 | 73.80 | 0.000 | 0.000 | 1.000 | 129.7 | ✅ |
| `final_model` | 301056 | 72.99 | 0.000 | 0.000 | 1.000 | 127.4 |  |
| `eval_gate_best_mean_rew` | 300000 | 71.06 | 0.000 | 0.083 | 0.917 | 121.5 |  |

**`s1v2_B1_s7`**

| `source` | `ckpt_step` | 验证 `mean_ep_rew` | `step_budget` | `offtrack` | `terminated` | `mean_ep_len` | 选中 |
|---|---|---|---|---|---|---|---|
| `ckpt_near_25000` | 25000 | 2014.04 | 1.000 | 0.000 | 0.000 | 2000.0 |  |
| `ckpt_near_50000` | 50000 | 2037.72 | 1.000 | 0.000 | 0.000 | 2000.0 | ✅ |
| `ckpt_near_75000` | 75000 | 250.07 | 0.000 | 1.000 | 0.000 | 261.8 |  |
| `ckpt_near_100000` | 100000 | 381.62 | 0.000 | 0.583 | 0.417 | 386.8 |  |
| `ckpt_near_150000` | 150000 | 66.67 | 0.000 | 1.000 | 0.000 | 86.3 |  |
| `ckpt_near_200000` | 200000 | 118.86 | 0.000 | 1.000 | 0.000 | 136.2 |  |
| `ckpt_near_300000` | 300000 | 120.64 | 0.000 | 1.000 | 0.000 | 137.1 |  |
| `final_model` | 301056 | 120.15 | 0.000 | 1.000 | 0.000 | 137.0 |  |
| `eval_gate_best_mean_rew` | 50000 | 2037.67 | 1.000 | 0.000 | 0.000 | 2000.0 |  |

**`s1v2_B1_s8`**

| `source` | `ckpt_step` | 验证 `mean_ep_rew` | `step_budget` | `offtrack` | `terminated` | `mean_ep_len` | 选中 |
|---|---|---|---|---|---|---|---|
| `ckpt_near_25000` | 25000 | 2005.86 | 1.000 | 0.000 | 0.000 | 2000.0 |  |
| `ckpt_near_50000` | 50000 | 1868.32 | 0.917 | 0.083 | 0.000 | 1836.0 |  |
| `ckpt_near_75000` | 75000 | 228.74 | 0.000 | 1.000 | 0.000 | 241.1 |  |
| `ckpt_near_100000` | 100000 | 121.92 | 0.000 | 1.000 | 0.000 | 139.5 |  |
| `ckpt_near_150000` | 150000 | 121.75 | 0.000 | 1.000 | 0.000 | 138.4 |  |
| `ckpt_near_200000` | 200000 | 121.74 | 0.000 | 1.000 | 0.000 | 137.8 |  |
| `ckpt_near_300000` | 300000 | 120.86 | 0.000 | 1.000 | 0.000 | 137.4 |  |
| `final_model` | 301056 | 102.50 | 0.000 | 1.000 | 0.000 | 119.5 |  |
| `eval_gate_best_mean_rew` | 50000 | 2035.88 | 1.000 | 0.000 | 0.000 | 2000.0 | ✅ |

**`s1v2_B1_s9`**

| `source` | `ckpt_step` | 验证 `mean_ep_rew` | `step_budget` | `offtrack` | `terminated` | `mean_ep_len` | 选中 |
|---|---|---|---|---|---|---|---|
| `ckpt_near_25000` | 25000 | 2012.88 | 1.000 | 0.000 | 0.000 | 2000.0 |  |
| `ckpt_near_50000` | 50000 | 2035.73 | 1.000 | 0.000 | 0.000 | 2000.0 | ✅ |
| `ckpt_near_75000` | 75000 | 207.61 | 0.000 | 1.000 | 0.000 | 221.4 |  |
| `ckpt_near_100000` | 100000 | 122.43 | 0.000 | 1.000 | 0.000 | 139.5 |  |
| `ckpt_near_150000` | 150000 | 121.69 | 0.000 | 1.000 | 0.000 | 138.2 |  |
| `ckpt_near_200000` | 200000 | 256.03 | 0.000 | 0.667 | 0.333 | 265.0 |  |
| `ckpt_near_300000` | 300000 | 84.81 | 0.000 | 1.000 | 0.000 | 102.8 |  |
| `final_model` | 301056 | 84.34 | 0.000 | 1.000 | 0.000 | 102.3 |  |
| `eval_gate_best_mean_rew` | 50000 | 2035.31 | 1.000 | 0.000 | 0.000 | 2000.0 |  |

</details>

## 七、纯 BC 热启动参考（非门，仅参照）

下表来自 `bc_reference_only_not_gate`（预锁定 `bc.zip` 直接在 held-out `50000`、2 实例×12 局、`d=0` 同奖励同走廊评测，**不参与**三态与绝对门）：

| 参考模型 | 局数 | `mean_ep_rew` | `step_budget` | `offtrack` | `terminated` | `mean_ep_len` |
|---|---|---|---|---|---|---|
| 纯 BC `B0`（未跑 PPO） | 24 | -7.63 | 0.0000 | 0.3750 | 0.6250 | 196.7 |
| 纯 BC `B1`（未跑 PPO） | 24 | 7.77 | 0.0000 | 0.3750 | 0.6250 | 54.9 |

- 纯 BC 模仿人驾在闭环下因协变量漂移很快失控（B1 纯 BC 平均仅 `54.9` 步，B0 `196.7` 步，满局率均 `0.0`），但**作为 PPO 热启动**使 B1 在 25k 步内达到满局驾驶。这一对比直接支持 S2 设计：**纯离线行为克隆不足以闭环满局，蒸馏/学生训练应配合在线交互（DAgger 类标签聚合或学生闭环 rollout 上的教师标注）与/或蒸馏后短程 RL 微调（配验证选模）**。

## 八、人驾基线（`PENDING_HUMAN_DRIVER`）与后续真人实测步骤

人驾基线未跑（必须由真人实开，脚本不伪造）。跑完后台实验、确认无 `donkey_sim` 残留后，在终端执行预注册 §5.5 锁定的同参命令（geom 锚自动推导 `cte_mode='geom'`，`cte_limit=1.0 M`，`w_progress=4.0 / deadband=0.25 / huber=0.25`，`max_cte_w=40.0 W`，课程 `0.2 M / 8°`，种子 `50000`，12 局；端口 `13901` 已避开所有 RL 端口槽段；人驾为 async 自然节拍、RL 为 sync 0.05 s，此差异在预注册中已声明）：

```bash
.venv/bin/python scripts/rl_teleop_record.py --eval-mode --eval-episodes 12 \
  --eval-seed-base 50000 --cte-anchor docs/arch/rl-m5-s1r-geom-driveline.json \
  --eval-cte-limit 1.0 --max-cte-w 40.0 --eval-max-steps 2000 \
  --eval-curriculum-lateral 0.2 --eval-curriculum-heading 8.0 \
  --cte-deadband-m 0.25 --cte-huber-delta-m 0.25 --w-progress 4.0 \
  --out outputs/bc_human_eval_s1v2 --port 13901

.venv/bin/python scripts/rl_eval_human.py --data outputs/bc_human_eval_s1v2 --tag m5_s1v2_human
```

打分结果写入 `outputs/rl_eval/eval_human_m5_s1v2_human.json`（核对 `reward_replay_max_abs_diff` 应 `< 1e-6`，`summary` 含 `mean_ep_rew / offtrack_rate / terminated_rate / step_budget_rate / mean_ep_len`）。拿到真人实测结果后再补入本节替换 `PENDING_HUMAN_DRIVER`。

## 九、S2 蒸馏交接建议（不改变 S1 判定，供 S2 预注册参考）

1. **教师产物**：B1 三种子各用各的 `selected_model.zip`（路径与 SHA256 见 §四；预注册规定 `use_per_seed_selected_model=True`，是否三种子教师分别蒸馏再筛选/集成由 S2 预注册明确）。教师契约：`obs_layout='state20_v1'`、`state_obs_dim=20`、`cte_mode='geom'`、`control_dt_s=0.05`、`cte_unit='m'`、`vel_frame='body'`、`speed_unit='m/s'`、`gyro_unit='rad/s'`；环境侧必须传 `--cte-anchor docs/arch/rl-m5-s1r-geom-driveline.json`（v3 geom 锚）与 `lookahead_polyline=docs/arch/rl-m4-centerline.json`（`LookaheadModel` 折线）以及 `max_cte_w=40.0`。注意：**B1 教师 obs 的 `cte` 是「相对人驾 geom 行车线的 `cte'`」（line 模式），而前视 `LookaheadModel` 用的是中心线 `rl-m4-centerline.json`**——学生若用图像输入则无需这些几何量，但给教师打标签的 env 必须严格保持同一配置。
2. **特权教师 → 视觉学生**：教师 obs 含 `pos`/`cte`/`vel`/`gyro`/`yaw`/前视几何等仿真与地图特权信息；像素学生只拿相机图像（`pixel` 布局），是典型 POMDP。建议学生侧用**帧堆叠（如 4 帧）或历史/循环结构 + `prev_action`**，并可加**特权辅助头**（训练时从视觉骨干特征回归教师可见的 `cte_geom`/航向误差/`speed`/侧滑 β 等），提升表征样本效率。同时教师输出为连续 `[steer, throttle]∈[-1,1]^2`（20Hz）。若做 NPU（QCS6490 / AidLite）部署，导出时把 `uint8→float` 归一化位置（图内/图外）与 SB3 `CnnPolicy` 展平顺序锁死并做 PyTorch↔TFLite/NPU 双侧 `max|Δaction|` 校准。
3. **延迟预算与域随机化**：B1 教师在额外动作死时间 `50 ms` 内稳健（满局率 `1.0`、保留率 `0.926`），但 `100 ms` 满局率降至 `0.667`。真车相机曝光 + 采集 + NPU 推理 + 执行器延迟很可能逼近 `50 ms` → 建议 S2/S3 预注册考虑**动作延迟域随机化（如每 episode 或每步在 `d∈{0,1}` 采样，或等价帧延迟扰动）**以及 **S2 端到端延迟实测门**。
4. **若 S2/S3 再做任何 PPO 阶段**：本轮已证明 `target_kl=0.05` 不能防止 50k 之后的累积漂移（B1 75k 起全面退化、300k `offtrack≈1`），**必须保留验证集选模与早停/较小总步数上限**；蒸馏阶段优先用在线交互式教师标注抑制协变量漂移。
5. **人驾基线补齐**：S2 开跑前或并行由真人跑完 §八命令（不阻塞 S1 已锁定的教师判定结论，因为人驾门不在 S1 v2 预注册绝对门内——本轮教师判定 100% 由预注册的 RL held-out 指标决定）。
