# M5 S1 v2 预注册：几何横向误差口径修复后的教师重测（m5-s1-prereg-v2）

- 协议版本：`m5-s1-prereg-v2`
- 锁定方式：本文件与 `donkeydrifter/rl/s1_v2_protocol.py`、编排器 `scripts/rl_s1_v2_run.py` 在**任何正式 v2 训练 run 启动前** commit + push 到 `origin/feat/rl-m5-distill`；git 记录为锁定凭证。
- **预注册纪律**：正式 v2 run 开始后，本文件与 `s1_v2_protocol.py` 的阈值/公式/候选规则不得修改；确需变更 = 作废全部已完成正式 v2 run、立新版预注册重来。探针与冒烟产物（`s1v2_smoke`、`s1v2_probe60k_*` 等）**不是**正式 v2 run，不进入统计；正式 v2 训练目录名固定为 `outputs/rl_runs/s1v2_<arm>_s<seed>`，编排器输出根目录为 `outputs/s1_v2_runs/`（与 v1 的 `outputs/s1_runs`、`s1_*` 完全隔离，不覆盖）。
- **与 v1 的关系**：S1 v1（`m5-s1-prereg-v1`）已按原预注册判为 `s1_teacher_gate_pass=false`（报告 `docs/arch/rl-m5-s1-report.md`，提交 `634370ec`），其失败结论原样保留、不修改门放行。v1 预注册文档与 `s1_protocol.py` 全程零改动（可用 `git diff cd486927..HEAD -- docs/arch/rl-m5-s1-prereg.md donkeydrifter/rl/s1_protocol.py` 验证为空）。v2 是**基于已证实的传感器参考缺陷证据**另立的修复重测轮，教师绝对门**比 v1 更严而非放宽**（新增撞墙率上限 ≤ 0.20）。

---

## 一、为什么要立 v2：v1 失败根因摘要（可复核证据）

1. S1 v1 实机 held-out 中，B1 的 24 局/种子 **100% 在 `cte_limit`（`|cte'|>1.0 m`）处截断**，B0 的 **~95.8% 在 sim `terminated` 终止**，两臂 `step_budget_rate` 均为 `0.0`。
2. 根因诊断探针（`scripts/rl_cte_lag_diagnostic.py`，留档 `docs/arch/rl-m5-s1-cte-lag-diagnostic.json`）证实：sim 原始 `cte`（`CarPath.GetCrossTrackErr`）测量的是车到**当前参考节点段 `(iActiveSpan, iActiveSpan+1)` 所在无限直线**的垂距，而参考索引 `iActiveSpan` **每帧最多前进 1 个节点且只增不退**（`CarPath.cs:163–168`）。实测策略在弯段平均滞后真实最近节点 **6.42 个节点**，导致：
   - 12 局全部集中在 `active_node ∈ [22, 31]` 触发 `cte_limit`；
   - 截断瞬间 `info["cte"]` 均值 **1.1236 m**，而同帧车到中心线折线的真实最小距离 `dgeo` 均值仅 **0.4095 m**；
   - 同时 v1 离线 `offsets` 用 `nearest_node_seq(pos)` 索引、在线 env 用 `active_node`（滞后的 `iActiveSpan`）索引，滞后时减错相邻节点 offset。
3. **v2 修复原则**：用纯几何 `cte_geom`（直接基于 `pos` 与中心线折线最近投影线段的有符号横向距离，连续窗口跟踪参考段索引，无 `iActiveSpan` 每帧 +1 限流），并让**离线 offsets 提取、在线 env 锚定、BC state 重建三方共用同一个 `TrackGeometry` 类和同一个 `geom_seg_idx` 索引**，从根上消除假尖峰与索引错配。

---

## 二、假设与三态判定（与 v1 相同的相对配对逻辑）

- **B0（基线臂）**：`obs_layout = state16_v2`（16 维，`state[0]` 为 geom 锚定后的 M 尺度 `cte`），`cte_mode = geom`。
- **B1（前视增维臂）**：`obs_layout = state20_v1`（B0 前 16 维相同 + `[sin(yaw), cos(yaw), L=1.0m 前视点相对方位/30° clip±2, L=2.5m 前视点相对方位/30° clip±2]`，同一中心线折线），`cte_mode = geom`。

配对三态（held-out `d=0`，每模型 2 重拉实例 × 12 局 = **24 局**，`spawn_seed_base=50000`，`s ∈ {7,8,9}`）：

- `Δ_s = mean_ep_rew(B1,s) − mean_ep_rew(B0,s)`，阈值 `T_s = 0.10 × |mean_ep_rew(B0,s)|`：
  - **H1**：`Δ_s ≥ +T_s` 的种子数 ≥ 2/3；
  - **H2**：`Δ_s ≤ −T_s` 的种子数 ≥ 2/3；
  - **H0**：其余。
- 三态结论只描述相对差异，**不决定教师是否达标**；达标由 §五 绝对门决定。

---

## 三、v2 全部实验参数（锁定）

| 项 | 锁定值 |
|---|---|
| sim 与墙钟帧率 | `/Users/hwp/Dev/DKC/sdsandbox/build/donkey_sim.app`；`sim_max_fps = 2000`（`--max_fps 2000`，S1 已实证 200 步物理轨迹与默认帽逐位差 `0.0`，只提速不改物理） |
| 步进与动作 | `sync_mode=True`，`sync_time_step = control_dt_s = 0.05 s`（20Hz），`frame_skip=1`；动作 `[steer, throttle]∈[-1,1]^2`（`brake` 不入）；动作延迟注入 `d` 由 FIFO 实现（默认 `d=0`） |
| cte 口径（geom） | `TrackGeometry`（`donkeydrifter/rl/geom_cte.py`）：中心线折线 `docs/arch/rl-m4-centerline.json`（`positions` 的 `(x,z)`，M 尺度，250 段闭合环）；局部窗口 `±64` 段围绕上一帧 `geom_seg_idx` 找最近投影段（若局部最近点距 > `2.0 m` 则全环重搜防困住），`reset` 后首帧 `hint=None` 全环搜索；`cte_geom = dot(pos − a_si, right_unit_si)`（`right_unit = (ab_z, −ab_x)/len`，与干净 sim `+cte` 同号）；line 模式 `info["cte"] = cte_geom − offsets[geom_seg_idx]`（M），center 模式为 `cte_geom`；`info["cte_raw"]` 保留 sim 原始 W 值、`info["cte_sim_m"]` 保留 sim cte 的 M 换算值供审计（不进 obs/reward/截断） |
| geom 行车线锚文件 | `docs/arch/rl-m5-s1r-geom-driveline.json`（由 `scripts/rl_geom_driveline_extract.py` 在人驾集 `bc_data_web1_clean` 上用与在线同一 `TrackGeometry`/`project_sequence` 计算 `cte_geom` 和 `geom_seg_idx` 生成；`format_version=3, cte_mode="geom", n_segments=250`；已通过 `corr(cte_geom, sim_cte_M)=0.9954 > 0.98`、覆盖率 `242/250=96.8% ≥ 90%`、`driveline_gate` PASS） |
| `progress` 与奖励 `RewardConfig` | env 每步在 geom 模式计算 `rl/progress_delta_s_m = arc_delta(prev_arc_s, arc_s)`（闭合环最短有符号弧长差，单位 **M/步**）；`reward()` 遇到该键走 `geom_arc` 分支：`progress = rl/progress_delta_s_m`（带 `progress_speed_floor_mps=0.3` 速度门，低速为 0）。`RewardConfig`：`w_cte=1.0, cte_deadband_m=0.25, cte_huber_delta_m=0.25, w_drift=0.0, w_progress=4.0, progress_speed_floor_mps=0.3, w_overspeed=0.5, speed_max_mps=8.0, w_step=0.0, w_timeout=0.0, w_done=1.0`（`w_progress=4.0` 使 `progress` 奖励量级与 v1 节点进度可比，典型每步 ≈1.0；该 `RewardConfig` 同时用于训练、内部 gate、验证选模、held-out 与 BC 参考，`rl_eval` 命令显式传 `--w-progress 4.0 --cte-deadband-m 0.25 --cte-huber-delta-m 0.25` 双重锁定） |
| 走廊与出界阈值（成对） | `cte_limit = 1.0 M`（几何锚定后 `|cte'|>1.0 M` 触发 env `truncated`，记为 `offtrack_rate`）；`max_cte_w = 40.0 W`（= **5.0 M** 离 sim 线段的外圈安全网，防止滞后 sim 原始 `cte` 触发客户端 `max_cte` 假 `terminated`；使 `terminated` 主要反映真实撞墙 `hit`、翻车 `flipped`、卡死 `stuck_time`）；`max_episode_steps = 2000` |
| 人驾几何分布参照（锁定参数前离线计算） | v3 geom line 锚下人驾 `|cte'|`：p50=`0.267 m`、p90=`0.764 m`、mean=`0.346 m`、`|cte'|>1.0 m` 占比 `4.75%` |
| 出生课程 | `SpawnCurriculum(lateral=0.2 M, heading=8.0°)`（`lateral` M ×8 转 W `lateral_offset`；`heading_noise=8.0` 由 sim 均匀抽 ±8°）。训练 worker 课程 seed = `PPO seed + rank × 1000`（`rank∈0..3`）；训练内 `EvalGate` 课程同 `lateral=0.2 / heading=8.0`、seed 为 `5000 + num_timesteps`；验证选模 `spawn_seed_base = 30000`；held-out `spawn_seed_base = 50000` |
| 训练预算 | `--steps 300000`（`learn(total_timesteps=300000, reset_num_timesteps=True)`，SB3 整 rollout 步进实际约 `301,056` 转移，6 run 一致并在报告中如实记录实际值） |
| PPO 超参 | `MlpPolicy`（默认 `[64,64]` Tanh），`lr = 1e-4`，`ppo_n_steps = 512`（每 env；`envs=4` 时单轮 rollout `2048` 转移），`batch_size = 64`，`gamma = 0.99`，**`target_kl = 0.05`**（显式传入 `PPO` 构造/`PPO.load custom_objects` 并赋给 `model.target_kl`），其余 SB3 默认；`--envs 4`（`ThreadedVecEnv`） |
| 训练并发与端口 | 全局最多 **2 个训练 run 并发**，同 seed 的 B0/B1 配对提交；每个 run 从端口槽池 `{11000, 11100}` 领取并归还（内部 worker 端口 `base+3*i`、EvalGate `base+50`、校准闸 `base+60` 互不重叠，启动前全端口占用预检）。单 run 若因外部中断/异常未产出合格 `final_model.zip`（未过 `_train_v2_done` 完整性与参数校验），移档保留至 `*_prev_unmatched_*`/`*_failed_a*_` 后最多重试 **3 次同参**（每次尝试均从槽池重新领端口、退避 15 s、写 `outputs/s1_v2_runs/train_attempts.jsonl` 审计）；已完成且参数严格匹配的正式 run 不重跑 |
| 预锁定 BC 热启动（不重训、不换权重） | 在锁定本预注册**之前**已用固定配方训好并冻结；训练前 `stage_precheck` 强校验 SHA256、`obs_layout` 与 `extra.cte_mode == "geom"`。配方：数据集由 `scripts/bc_build_state_v2_data.py --cte-mode geom` 从 `bc_data_web1_clean` 重建（`outputs/bc_data_s1r_geom_16`、`outputs/bc_data_s1r_geom_20`，均 `roundtrip_max_diff=0.0`、`gates_pass_all_hard=True`），`bc_train.py --mode state --epochs 25 --lr 3e-4 --batch 256 --hard-oversample 0.3 --seed 0 --time-step 0.05 --obs-layout <臂标签> --cte-mode geom`（探针五门全过、自检 `max|SB3−BC|=0.0`）。<br>**B0** zip `outputs/s1_v2_bc/B0/bc.zip`，SHA256 `6b2e42a72d78017b5b65342d85c1fd8b961f2a49aa06f1c7d6e32a037baedc32`，`val_mse=0.007293`；<br>**B1** zip `outputs/s1_v2_bc/B1/bc.zip`，SHA256 `d75dde9e05216ab2524c994e768415c382a76c240d30048959989a9b77eadd73`，`val_mse=0.007552`。<br>B0 的 seeds {7,8,9} 共用 B0 zip，B1 的 seeds {7,8,9} 共用 B1 zip 做 `--resume`；`rl_train` 预检 `--resume` zip 契约（含 `cte_mode`）与本 run 契约一致 |
| 契约隔离 | 模型契约 `extra` 含 `state_obs_dim`、`cte_mode="geom"`、`sim_max_fps`、`reward_cfg`；`assert_matches` 校验 `state_obs_dim` 与 `cte_mode`（默认缺省视为 `sim`）。v1（sim cte）与 v2（geom cte）模型契约在 `--resume`/`rl_eval` 上不能混用（`rl_eval` 校验显式/契约 `cte_mode` 一致并自动从模型契约继承 `obs_layout` 与 `cte_mode`） |

### 预注册前探针依据声明（诚实留痕）

在锁定本预注册前，仅做了一次性小规模工程探针（`s1v2_smoke` 8k 步与 `s1v2_probe60k_B1_s7` 60k 步，seeds/目录名与正式 `s1v2_*` 完全独立）以验证管线与预算有效性：60k 探针内部 `EvalGate`（已修正为 `0.2 M` 课程）在 20k/40k 已达 3/3 满局；在 held-out 上其 `ckpt_25k`、`ckpt_50k`、`snap_40k` 均 12/12 满局，而 61k `final` 发生退化（`step_budget≈0`）。因此 v2 预注册加入 `target_kl=0.05` 防晚期分布漂移，并把候选集固定覆盖 25k–300k 早中期 ckpt 与最佳内部快照，避免只选晚期 ckpt 漏掉优质模型。该探针模型不进入 v2 正式比较与判定。

---

## 四、模型选择（与 held-out 严格隔离）

### 4.1 候选集（`find_v2_candidates`，纯确定性函数）

按序收集并对 `realpath` 去重（重复保留首次来源）：

1. 对目标步数序列 **`(25000, 50000, 75000, 100000, 150000, 200000, 300000)`**：依次取 `ckpt/ppo_<N>_steps.zip` 中 `N` 与目标差最小者（并列取 `N` 更小者，`source = ckpt_near_<target>`）；
2. `final_model.zip`（`ckpt_step` 取 `train_meta.json` 的 `total_timesteps`）；
3. `eval_gate.json` 中 `mean_rew` 最大的非空 `snapshot` 对应目录的 `model.zip`（并列取 `steps` 更小者，`source = eval_gate_best_mean_rew`）。

每个 run 候选数 ≤ 9（去重后通常 7~9 个）。

### 4.2 验证集评测与两档选模（`select_v2_validation_candidate`）

- 评测器：`scripts/rl_eval.py`（`predict(deterministic=True)`）；每个候选跑 **1 个 sim 实例 × 12 局**；
- 验证集 `spawn_seed_base = 30000`；`cte-anchor = geom v3`；`max_steps=2000`、`cte_limit=1.0 M`、`max_cte_w=40.0 W`、`curriculum lateral=0.2 M / heading=8°`；奖励显式 `--w-progress 4.0 --cte-deadband-m 0.25 --cte-huber-delta-m 0.25`（与训练 `reward_cfg` 完全一致）；`obs_layout` 与 `cte_mode` 由候选 zip 契约自动继承并强校验；
- 验证集指标汇总用统一 `summarize_episodes`（`mean_ep_rew, offtrack_rate, terminated_rate, step_budget_rate`）；
- **两档排序键**（按序）：
  1. `tier` 降序：满足验证绝对门 `step_budget_rate ≥ 0.60` **且** `offtrack_rate ≤ 0.15` **且** `terminated_rate ≤ 0.20` 者为 `tier=1`（优先于 `tier=0`）；
  2. `mean_ep_rew` 降序；
  3. `step_budget_rate` 降序；
  4. `offtrack_rate` 升序；
  5. `terminated_rate` 升序；
  6. `ckpt_step` 升序。
- 胜者复制为 `<run_dir>/selected_model.zip`（重嵌契约、记 sha256），全部候选分数与选择结果写入 `<run_dir>/selection.json` 与 `outputs/s1_v2_runs/selection_summary.json`；选模**绝不读取 `50000` held-out 结果**。

选模并发上限 **8 个独立 sim**，端口槽池 `{12000, 12100, ..., 12700}`（`queue.Queue` 领取/归还；各槽间隔 100、每 sim 仅占 `port`/`port+1`）。

---

## 五、held-out、绝对门、教师选定与延迟规则（锁定）

### 5.1 held-out 与延迟扫描

- 对 6 个 `selected_model.zip`（B0/B1 × s∈{7,8,9}），按 `d ∈ {0, 1, 2}`（额外物理死时间 0/50/100 ms）逐档评测；
- 每组评测：**2 个独立重拉 sim 实例 × 每实例 12 局 = 24 局**，两实例共用 `spawn_seed_base = 50000`（M3 既定「重拉实例测 PhysX 方差」口径）；同一 `(arm, seed)` 的 `d=0,1,2` 面对相同 2×12 spawn 序列，严格配对；
- 汇总指标：`summarize_episodes`（`mean_ep_rew`、`offtrack_rate`、`terminated_rate`、`step_budget_rate`、`mean_ep_len`，同时保留两实例各自 `mean_ep_rew` 记录）；
- 另测 **纯 BC 热启动参考**（B0/B1 各自的预锁定 `bc.zip`，`d=0`，同样 `50000` 种子 2 实例 × 12 局与完全相同的奖励/走廊参数）：结果单列于 `bc_reference_only_not_gate`，**只作参照，绝不进入假设检验或绝对门判定**。
- held-out 并发上限 **6 个独立 sim**，端口槽池 `{13000, 13100, ..., 13500}`（领取/归还，间隔 100）。

### 5.2 教师绝对门（作用于 `d=0` 三种子均值；比 v1 多一条撞墙率约束）

对每臂 3 种子（s∈{7,8,9}）的 24 局合并指标求均值，须同时满足三条才记 `pass = True`：

1. `mean_offtrack_rate ≤ 0.15`（几何走廊越界率）；
2. `mean_step_budget_rate ≥ 0.60`（2000 步满局完成率）；
3. `mean_terminated_rate ≤ 0.20`（物理撞墙/翻车/卡死终止率，v2 新增更严约束）。

任何指标缺失视为不过。

### 5.3 蒸馏教师选定规则

记 `b0_ok`、`b1_ok` 为两臂绝对门，`code` 为三态结论：

1. **两臂都过**：`code == "H1"` → 选 **B1**；`code == "H0"` 且 `mean_rew(B1) ≥ 0.9 × mean_rew(B0)` → 选 **B1**；其余（含 `H2`）→ 选 **B0**。
2. **仅一臂过** → 选过门那一臂。
3. **两臂都未过** → `selected_teacher_arm = None`、`s1_teacher_gate_pass = false`，**禁止进入 S2 蒸馏**，如实上报。

过门后，S2 蒸馏教师权重取该臂 **3 个种子的 `selected_model.zip`**（`s1v2_<chosen_arm>_s{7,8,9}/selected_model.zip`；多种子集成或逐种子教师由 S2 预注册指定，v2 不额外替 S2 锁定单一教师种子）。

### 5.4 延迟敏感度建议规则（修复 v1 零基线退化）

对每臂 `d ∈ {0,1,2}` 计算 3 种子均值 `mean_ep_rew(d)`、`mean_step_budget_rate(d)`、`mean_offtrack_rate(d)`、`mean_terminated_rate(d)` 与 `rew_retention_vs_d0 = mean_ep_rew(d) / mean_ep_rew(0)`（仅当 `mean_ep_rew(0) > 0` 计算）：

- 若 `mean_ep_rew(0) > 0`：`s3_suggested_max_action_delay_steps = max{ d ∈ {0,1,2} : rew_retention_vs_d0(d) ≥ 0.80 }`（空集记 `0`）；
- 若 `mean_ep_rew(0) ≤ 0`（退化基线兜底，不白给高延迟）：`s3_suggested_max_action_delay_steps = max{ d ∈ {0,1,2} : step_budget_rate(d) > 0 且 step_budget_rate(0) − step_budget_rate(d) ≤ 0.20 }`（空集记 `0`；即要求该 `d` 本身完成率非零，且相对 `d=0` 完成率下降不超过 `0.20`，`d=0` 仅当自身完成率 `> 0` 时入选）。

### 5.5 预注册人驾基线命令（仍为 `PENDING_HUMAN_DRIVER`）

人驾基线必须由真人实开；S1 v2 自动实验不伪造脚本替身数据，报告中人驾基线记 `PENDING_HUMAN_DRIVER`。修复后同参命令（与 v2 held-out 同 geom 锚——`cte_mode` 由 v3 锚文件自动推导为 `geom`、同走廊 `1.0 M`、同奖励 `w_progress=4.0 / deadband=0.25 / huber=0.25`、同课程 `0.2 M/8°`；`max_cte_w=40.0 W`；仅人驾为 async 自然节拍、RL 为 sync 0.05；端口 `13901` 避开训练/选模/held-out 全部端口槽段）：

```bash
.venv/bin/python scripts/rl_teleop_record.py --eval-mode --eval-episodes 12 \
  --eval-seed-base 50000 --cte-anchor docs/arch/rl-m5-s1r-geom-driveline.json \
  --eval-cte-limit 1.0 --max-cte-w 40.0 --eval-max-steps 2000 \
  --eval-curriculum-lateral 0.2 --eval-curriculum-heading 8.0 \
  --cte-deadband-m 0.25 --cte-huber-delta-m 0.25 --w-progress 4.0 \
  --out outputs/bc_human_eval_s1v2 --port 13901

.venv/bin/python scripts/rl_eval_human.py --data outputs/bc_human_eval_s1v2 --tag m5_s1v2_human
```
