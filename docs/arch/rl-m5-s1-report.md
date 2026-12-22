# M5 S1 v1 实验报告：前视观测增维教师（预注册 m5-s1-prereg-v1）

- 日期：2026-12-23 · 分支：`feat/rl-m5-distill`
- 预注册锁定提交：`cd486927`（先于任何正式 run 提交并推送至 `origin`）
- 基础设施修复提交：`e95c8cf9`（仅修 `rl_train` 异常退出码被 `try` 内 `return` 吞掉、加同参失败重试与串行调度；**预注册文档与 `s1_protocol.py` 相对 `cd486927` diff 为空**，可用 `git diff cd486927..e95c8cf9 -- docs/arch/rl-m5-s1-prereg.md donkeydrifter/rl/s1_protocol.py` 复核）
- 预注册判定结果：**`s1_teacher_gate_pass = false`（S1 教师未达标，按预注册 §五.2③ 不进入 S2 蒸馏）**
- 证据留档（本仓库已提交）：
  - `docs/arch/rl-m5-s1-v1-verdict.json`（协议函数 `compute_verdict` 原始输出）
  - `docs/arch/rl-m5-s1-v1-heldout-summary.json`（全部 6 模型 × 3 延迟档合并 24 局汇总）
  - `docs/arch/rl-m5-s1-cte-lag-diagnostic.json`（`scripts/rl_cte_lag_diagnostic.py` 复现的根因探针逐帧数据）

---

## 一、一句话结论

在配对相对指标上，前视增维臂 B1（`state20_v1`）显著优于 16 维基线臂 B0：**3/3 种子 held-out `mean_ep_rew` 均高出 ≥10% 阈值（三态判为 `H1`）**；但**两臂在预注册教师绝对门（`step_budget_rate ≥ 0.60` 且 `offtrack_rate ≤ 0.15`）上全部失败**（B1 `offtrack` 100%、B0 `step_budget` 完成率 0%，均为 `step_budget_rate=0.0`）。根因取证表明主要卡点不是模型容量或观测布局，而是 **sim 原生 `cte` 依赖的内部参考段索引 `iActiveSpan` 在特定弯段被“每帧最多 +1 节点”限流卡住，导致 `cte` 产生脱离真实几何位置的假尖峰**（截断瞬间 sim 报 `cte≈1.12 m`，而车实际距中心线折线仅 **0.41 m**）。按预注册纪律，本轮原样判负、如实留档，不改门放行；修复信号源后以**全新预注册 v2** 重测。

---

## 二、预注册判定结果（`s1_verdict.json` 原样）

### 2.1 配对三态（held-out `d=0`，每模型 2 重拉实例 × 12 局 = 24 局，`spawn_seed_base=50000`）

| 种子 | B0 `mean_ep_rew` | B1 `mean_ep_rew` | Δ = B1 − B0 | H1 阈值 `0.1·|B0|` | H1 过门 |
|---|---:|---:|---:|---:|---|
| 7 | 99.867 | 191.440 | +91.574 | 9.987 | ✓ |
| 8 | 101.903 | 174.045 | +72.142 | 10.190 | ✓ |
| 9 | 101.663 | 190.816 | +89.152 | 10.166 | ✓ |

- **三态结论：`pair_verdict_code = "H1"`**（`h1_seeds_passed = 3/3`，`h2_seeds_passed = 0`）。
- 但按预注册，三态结论只描述 B1 相对 B0 的差异，**不等于教师达标**；是否允许进入 S2 由下面 §2.2 的绝对门与 §五.2 选定规则单独决定。

### 2.2 绝对门判定（`d=0` 三种子均值）

| 臂 | `mean_ep_rew` | `mean_offtrack_rate`（门 ≤ 0.15） | `mean_step_budget_rate`（门 ≥ 0.60） | 绝对门 |
|---|---:|---:|---:|---|
| B0（`state16_v2`） | 101.1442 | 0.0417 | 0.0000 | **FAIL** |
| B1（`state20_v1`） | 185.4335 | 1.0000 | 0.0000 | **FAIL** |

- `selected_teacher_arm = None`，`s1_teacher_gate_pass = false`，`teacher_layout_for_s2 = null`——严格按预注册规则执行，**禁止进入 S2 蒸馏**。

### 2.3 held-out 终止原因结构明细（`d=0`）

| 臂 / 种子 | 24 局终止原因分布 | `mean_ep_len`（步） | `mean_progress`（节点差合计） | 局内 `mean_abs_cte'` 均值 | 平均 `max|cte'|` |
|---|---|---:|---:|---:|---:|
| B0 s7 | {'terminated': 24} | 156.7 | 102.0 | 0.224 M | 0.703 M |
| B0 s8 | {'terminated': 22, 'cte_limit': 2} | 158.3 | 103.9 | 0.235 M | 0.755 M |
| B0 s9 | {'terminated': 23, 'cte_limit': 1} | 154.2 | 104.0 | 0.236 M | 0.763 M |
| B1 s7 | {'cte_limit': 24} | 216.2 | 194.2 | 0.295 M | 1.128 M |
| B1 s8 | {'cte_limit': 24} | 199.5 | 176.1 | 0.268 M | 1.045 M |
| B1 s9 | {'cte_limit': 24} | 215.6 | 193.6 | 0.290 M | 1.092 M |

两种截然不同的失败形态：
- **B0（16 维）**：`offtrack`（`cte_limit`）占比很低（3 种子均值 4.17%），但 **95.8% 的局以 sim `terminated`（撞墙/客户端 `max_cte` 出界/翻车卡死）告终**，平均只跑 ~156 步（~8 s）就无法继续，因此 `step_budget_rate=0`。
- **B1（前视 20 维）**：`terminated`（撞墙）几乎为 **0**，全程能沿着行车线走（局内平均 `|cte'|` 只有 `0.27–0.30 m`），平均能跑约 `195` 个节点进度，但在跑到弯道特定区域后 **100% 以 `cte_limit`（`|cte'| > 1.0 m`）截断**，无一局到达 2000 步。

### 2.4 选模与训练记录审计

模型选择严格在验证集 `spawn_seed_base=30000` 上按预注册排序键完成（未触碰 `50000` held-out 选模）：

| Run | 选中候选来源 | 验证集 `mean_ep_rew` | held-out 选中 zip sha256（前 12 位） |
|---|---|---:|---|
| `s1_B0_s7` | `final_model` | 67.664 | `9a0a695c0b9a` |
| `s1_B0_s8` | `ckpt_near_250000` | 77.038 | `192d3458fff0` |
| `s1_B0_s9` | `eval_gate_last_best` | 70.023 | `db0598cbb633` |
| `s1_B1_s7` | `final_model` | 175.632 | `b9d1d3b0bc86` |
| `s1_B1_s8` | `eval_gate_last_best` | 177.227 | `2d0a338dae56` |
| `s1_B1_s9` | `final_model` | 175.206 | `7a2831bb5292` |

- BC 热启动：B0（`state16_v2`）25 epoch `val_mse=0.007288`（steer `0.010356` / thr `0.004220`），B1（`state20_v1`）`val_mse=0.007542`（steer `0.010451` / thr `0.004633`），两臂 `self-check max|SB3−BC|` 均为 `0.0`、契约匹配通过、探针五门全过（未 `--skip-probe`）。
- PPO 训练吞吐与步数：`--envs 4` 并行实测含 PPO 更新吞吐 `625–793 步/s`；`total_timesteps` 记录为 **301,056**——原因是 SB3 `learn` 按整 rollout 步进（`n_steps × envs = 512×4 = 2048` 每轮，`ceil(300000/2048)=147` 轮 × 2048 = `301,056` 转移，比 300k 多 0.35%）。6 个 run 步数完全一致，对 A/B 公平；此处如实记录实际转移数。
- 中断与重跑审计：第一轮 2 并发训练中 `s8` 两臂在 ~15k 步处被外部中断；macOS 统一日志确认是 **Dock 进程对当时 8 个 headless sim 执行了外部 `force quit`**（`02:04:02–02:04:23`，非 sim 崩溃）。已完成 300k 的 `s7`/`s9` 四臂按 runner 验收规则原样复用，未重跑；`s8` 两臂在修复退出码 bug 后串行各 **1 次尝试即成功**（`train_attempts.jsonl`：`B0 8 attempt 1 success 416.7s`、`B1 8 attempt 1 success 454.5s`），参数与预注册逐字一致。
- 内部周期 `EvalGate` 瑕疵如实记录：训练脚本内部 `EvalGate` 建课程时未透传 `curriculum_lateral=0.2`，使用了默认 `lateral=1.0 M` 出生，导致内部 gate 奖励偏低（约 6~150），该问题只影响内部快照生成，外部验证选模（统一 `0.2 M` 验证集）和 held-out 均不受内部 gate 分数影响。

### 2.5 延迟敏感度结果（`d=0,1,2` 额外物理死时间 = 0 / 50 / 100 ms）

| 臂 | 延迟 `d` | `mean_ep_rew`（3 种子均值） | `mean_offtrack_rate` | `mean_step_budget_rate` |
|---|---:|---:|---:|---:|
| B0 | d=0（+0ms） | 101.1442 | 0.0417 | 0.0 |
| B0 | d=1（+50ms） | 88.9479 | 0.25 | 0.0 |
| B0 | d=2（+100ms） | 52.0929 | 0.3889 | 0.0 |
| B1 | d=0（+0ms） | 185.4335 | 1.0 | 0.0 |
| B1 | d=1（+50ms） | 255.87 | 1.0 | 0.0 |
| B1 | d=2（+100ms） | 373.0323 | 0.9722 | 0.0278 |

- 协议脚本按预注册公式 `s3_suggested_max_action_delay_steps` 输出值在 `s1_verdict.json` 中记为 `2`，**但这是预注册公式在零基线上的退化结果，明确标注不可作为 S3 依据**：预注册规则 `step_budget_drop_vs_d0 ≤ 0.20` 用的是 `step_budget_rate` 下降量，而 `d=0` 时两臂 `step_budget` 本来就全是 `0.0`，于是 `drop = 0 − 0 = 0 ≤ 0.20` 恒成立，自动选出最大的 `d=2`。这属于预注册公式的边界条件缺陷，本轮不修改 `s1_protocol.py`，如实报告该退化事实。
- 从非退化指标看延迟影响：**B0 对延迟单调敏感**（`mean_ep_rew` `101.1 → 88.9 → 52.1`，`offtrack_rate` `0.042 → 0.25 → 0.39`，每加 50ms 死时间明显变差）；**B1 在 s8 上出现反常非单调**（`d=2` 时 s8 `mean_ep_len` 达 `871.6` 步、含 2 局跑满 2000 步，而 `d=0` 平均仅 `199.5` 步）——下文证明其与固定的假 `cte` 弯角相位干扰一致（改变动作时序偶然错开坏参考段相位），不能解读为「延迟越大开得越好」。

---

## 三、失败根因取证：`sim cte` 的参考段 `iActiveSpan` 限流滞后制造假横向误差尖峰

### 3.1 sdsim C# 代码机制（`CarPath.cs` / `Lines.cs`）

1. `CarPath.GetCrossTrackErr`（`CarPath.cs:123–172`）构造参考段 `LineSeg3d(a.pos, c.pos)`（`a = nodes[iActiveSpan]`，`c = nodes[iActiveSpan + lookAhead]`，`lookAhead=1`），再调 `Lines.cs` 的 `Line3d.ClosestVectorTo`——它算的是**点到「过 a 的无限直线」的垂距**（不是到线段或中心线折线的最近距离）。
2. 参考索引 `iActiveSpan` 的更新规则（`CarPath.cs:163–168`）：仅当 `Vector3.Distance(a.pos, pos) > Vector3.Distance(b.pos, pos)` 时 `iActiveSpan = (iActiveSpan + 1) % count`——**每帧最多前进 1 个节点，且永不后退、无跨多节点追赶**。
3. 本赛道 250 个节点的间距极不均匀（中心线实测相邻间距 `mean=0.2605 m`，`min=0.0217 m`、`max=0.7822 m`），且策略把速度提起来后一个 50 ms 物理步进（`0.05s`）行驶 `~0.18–0.33 m`，在节点密集/弯道处**每步跨越 1~2 个以上节点索引**。参考索引被 `+1/帧` 封顶后，逐渐落后于车辆真实所在位置，一旦落后几节点，弯道上旧参考弦的朝向与车辆当前位置关系失真，`cte` 开始以接近车辆前进速度的幅度线性虚涨。

### 3.2 实机逐帧复现证据（`scripts/rl_cte_lag_diagnostic.py`）

对 S1 `s1_B1_s7` 代表模型用 held-out 同参（`seed=50000, lateral=0.2 M, cte_limit=1.0 M, max_cte_w=12 W`）重跑 12 局：

- 终止原因：`{'cte_limit': 12}`（**12/12 全部是 `cte_limit`**）；
- 截断帧 `info['cte']` 均值 = **1.1236 M**，而同帧车到中心线折线的真实最小几何距离 `dgeo` 均值仅 = **0.4095 M**（不到前者的一半）；
- 截断帧 `active_node` 全部集中在 **[22, 31]** 号节点小区间，截断时 `nearest_node − active_node` 平均滞后 **6.42 个节点**。

单局最后 6 步的典型形态（取自同一探针实测逐帧序列）：

| 步序 | `active_node` | 真实最近节点 | 滞后节点数 | `info.cte`（锚定后, M） | `cte_raw/8`（未减 offset, M） | 参考段无限直线垂距(M) | 真实折线距离 `dgeo`(M) | steer 输出 |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 178 | 20 | 25 | 5 | 0.2756 | 0.3480 | 0.3057 | 0.1691 | 0.316 |
| 179 | 21 | 26 | 5 | 0.4176 | 0.4284 | 0.3762 | 0.2167 | 0.414 |
| 180 | 22 | 27 | 5 | 0.6037 | 0.5234 | 0.4342 | 0.2858 | 0.239 |
| 181 | 23 | 29 | 6 | 0.7613 | 0.5822 | 0.5199 | 0.3443 | 0.482 |
| 182 | 24 | 30 | 6 | 0.9680 | 0.6908 | 0.6360 | 0.3921 | 0.296 |
| 183 | 25 | 32 | 7 | 1.1488 | 0.8123 | 0.7415 | 0.3710 | 0.337 |

读表要点：
- `cte_raw/8`（sim 原始 `cte` 按精确 1/8 换算）与「到 `active_node` 参考段无限直线的垂距」精确吻合——证明 S0 的单位换算与 `line` 锚定代码本身**没有算错**，错的是**sim 上报的原始 `cte` 所参考的那一段已经是 6 个节点之前的旧段**；
- 在 `cte` 从 ~0.3 m 冲到 >1.1 m 触发截断的过程中，`dgeo` 始终只有 **0.17~0.40 m**（车在真实赛道内、且离墙很远，`terminated=False`）；
- `state[0]` 正是用这个失真的 `cte` 喂给策略的，策略在弯角收到虚假的横向误差信号后做出修正（表中持续 0.3~0.5 的正向 steer），进一步把自己推向真实的偏离/截断——**形成「假信号诱发真偏离」的自证闭环**。

此外还有一处叠加偏差：`rl-m4-driveline.json` 离线生成 `offsets` 时的 node 索引来自 `nearest_node_seq(pos)`，而在线 `env` 的 line 锚定减的是 `offsets[active_node]`（滞后的 `iActiveSpan`）——**离线索引与在线索引来源不同**，在 `iActiveSpan` 滞后时减错了相邻弯段节点的 offset。

### 3.3 为什么 B0 表现为撞墙多、B1 表现为固定点假截断多，以及延迟反常

- 两臂都在同一个被污染的 `cte` 观测与奖励下训练。B1（有前视点方位信息）在非坏参考段路段循线很好（局内平均 `|cte'|≈0.27 m`），到特定节点区被假 `cte` 干扰到越出 `1.0 M` 走廊阈值截断（还没撞墙）；B0 没有前视几何，只能局部反应，遇到假 `cte` 后在真实弯道里把车头方向调坏（失去前视稳定性）撞墙 `terminated`，所以 B1 相对 B0 在 `mean_ep_rew` 上 3/3 种子显著更好（`H1`），但两者都无法稳定跑满全程。
- 延迟扫描下 `d` 改变了车辆到达节点 22–31 时的速度/相位，改变了 `iActiveSpan` 是否卡在该坏参考段的概率（如 B1 s8 `d=2` 恰好绕开相位陷阱而多跑），因此出现非单调的延迟曲线——这也反证瓶颈是**状态参考段滞后的离散相位伪影**，而非连续的物理控制带宽限制。

---

## 四、结论与后续处置（严格按预注册边界）

1. **S1 v1 最终判定不变**：`pair_verdict_code = H1`（前视 `state20_v1` 相对 `state16_v2` 在 `mean_ep_rew` 上 3/3 种子提升约 1.8 倍），**但 `s1_teacher_gate_pass = false`（两臂教师绝对门均未过）**。本轮产出的模型**不用于 S2 正式蒸馏**（可作失败对照存档于 `outputs/rl_runs/s1_*`）。
2. **不修旧门、不篡改 `s1_protocol.py`**：S1 v1 结果原样保留并入库；`m5-s1-prereg-v1` 与判定代码相对锁定提交保持原状。
3. **另立全新预注册 `m5-s1-prereg-v2`（S1 修复重测轮）**，只改有证据支撑的失效环节：
   - 用 **Python 侧纯几何 `cte_geom`**（基于 `pos` 与中心线折线最近线段投影，连续窗口跟踪线段索引，支持任意单帧跨多节点，直接测量到中心线的真实有符号横向距离）替代 sim `cte` 的滞后 `iActiveSpan` 参考；离线提取锚 offsets 与在线 env **共用同一个 `TrackGeometry` 类与同一个 segment 索引**（消除离线 `nearest_node_seq` 与在线 `active_node` 不一致）；
   - `progress` 改为同一 `TrackGeometry` 的**真实弧长增量**（不再使用滞后的 `active_node` 差分）；
   - 选模候选集统一为 **3 个等距训练 ckpt**（100k / 200k / 300k，去重），不再纳入受内部 `EvalGate` 出生参数影响的 `snap_*` 快照；
   - **其余全部与 v1 保持一致**：同样的两臂（`state16_v2` vs `state20_v1`）、同样的 25-epoch BC 数据规模与超参（在 `geom` 口径上同源重建 `state`）、300k 预算、`lr=1e-4`、PPO 超参、课程 `0.2 M/8°`、走廊 `1.0 M` 与 `max_cte_w=12 W`、奖励死区/Huber（`0.25 M`，progress 改为米制弧长增量并相应在 v2 预注册中显式锁定权重尺度）、验证集 `30000+` 选模、held-out `50000+`、以及**完全不变的三态阈值与绝对门（`offtrack ≤ 0.15, step_budget ≥ 0.60`）**和延迟 `d=0,1,2` 扫描（v2 修正退化基线规则为基于 `mean_ep_rew` 或 `terminated+cte_limit` 非零基线的明确公式，写入新 prereg 后再跑）。
4. **人驾基线**：仍为 `PENDING_HUMAN_DRIVER`（须真人实开；v2 完成后可再按 v2 同参命令一次录齐，避免开两次）。
