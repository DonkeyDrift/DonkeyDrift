"""M5 S1 v2 预注册协议常量与纯函数(版本 m5-s1-prereg-v2;不修改 v1 s1_protocol.py)。

对应文档:docs/arch/rl-m5-s1-prereg-v2.md。正式 v2 run 开始后本文件与 v2 prereg 不得修改。
v2 相对 v1 的显式变更(全部源自 v1 实测证据并在 v2 开跑前锁定):
1. cte 改用纯几何 cte_geom(TrackGeometry,cte_mode='geom'),消除 sim iActiveSpan 限流滞后假尖峰;
   offsets 与在线 geom_seg_idx 同源(v3 geom 锚文件);
2. progress 改几何弧长增量(M),w_progress=4.0(使典型速度下每步 progress≈1.0,量级与 v1 节点进度可比);
3. sim 客户端外圈安全网 max_cte_w=40.0 W(=5.0 M,避免滞后 sim cte 触发 max_cte 假 terminated;
   走廊退出统一由干净的几何 cte_limit=1.0 M 衡量;terminated 主要反映真实撞墙/翻车/卡死);
4. PPO 加 target_kl=0.05(防止 v1/v2 探针中 50k→60k 出现的晚期策略分布漂移退化);
5. 选模候选集固定覆盖早中期 ckpt(25k/50k/75k/100k/150k/200k/300k)+ final_model + EvalGate 最佳快照
   (纯函数选出:mean_rew 最大,并列取 steps 更小者);验证选模采用两档规则(先过验证绝对门分档,再比 mean_ep_rew);
6. 教师绝对门在 v1 两条(offtrack≤0.15, step_budget≥0.60)基础上加 terminated(撞墙率)≤0.20,门更严不放水;
7. 延迟建议区间公式改用 mean_ep_rew 保留率(消除 v1 在 step_budget(0)=0 基线上 drop=0 恒成立的退化)。
其余预算(300k 总转移)、seeds{7,8,9}、课程(lateral 0.2 M / heading 8°)、lr=1e-4、ppo_n_steps=512、batch=64、
走廊 1.0 M、死区/huber 0.25 M、验证集 30000+ 与 held-out 50000+(2 实例 × 12 局)、三态阈值 ±10% 全部不变。
"""

from __future__ import annotations

import os
import re
import statistics
from typing import Any, Dict, List, Optional

from .s1_protocol import (  # noqa: F401  (只读引用 v1 不变常量;不修改该模块)
    SEEDS, ARMS, BUDGET_STEPS, ENV_PER_RUN, PPO_N_STEPS, BATCH_SIZE, LR,
    CTE_LIMIT_M, CTEB_DEADBAND_M, CTEB_HUBER_M, CURR_LATERAL_M, CURR_HEADING_DEG,
    SIM_MAX_FPS, VAL_SEED_BASE, VAL_EPISODES, HELDOUT_SEED_BASE, HELDOUT_EP_PER_INST,
    HELDOUT_INSTANCES, DELAYS, PAIR_REL_THRESH,
    summarize_episodes,
)

PREREG_VERSION = "m5-s1-prereg-v2"

CTE_MODE = "geom"
MAX_CTE_W = 40.0            # W(=5.0 M 外圈安全网)
W_PROGRESS = 4.0            # geom 弧长进度(M/步)的奖励权重
MAX_EPISODE_STEPS = 2000
TARGET_KL = 0.05            # PPO target_kl

ABS_OFFTRACK_MEAN_MAX = 0.15
ABS_STEP_BUDGET_MEAN_MIN = 0.60
ABS_TERMINATED_MEAN_MAX = 0.20

VAL_ABS_OFFTRACK_MAX = 0.15
VAL_ABS_STEP_BUDGET_MIN = 0.60
VAL_ABS_TERMINATED_MAX = 0.20

CKPT_TARGET_STEPS = (25_000, 50_000, 75_000, 100_000, 150_000, 200_000, 300_000)

# 预锁定 BC 热启动模型(在 v2 prereg 提交前已用固定配方训好;SHA256 写入 prereg 并在 runner 中强校验)
PRELOCKED_BC_ZIPS: Dict[str, str] = {
    "B0": "outputs/s1_v2_bc/B0/bc.zip",
    "B1": "outputs/s1_v2_bc/B1/bc.zip",
}
PRELOCKED_BC_SHA256: Dict[str, str] = {
    "B0": "6b2e42a72d78017b5b65342d85c1fd8b961f2a49aa06f1c7d6e32a037baedc32",
    "B1": "d75dde9e05216ab2524c994e768415c382a76c240d30048959989a9b77eadd73",
}
GEOM_DRIVELINE = "docs/arch/rl-m5-s1r-geom-driveline.json"
LOOKAHEAD_JSON = "docs/arch/rl-m4-centerline.json"


def select_best_eval_gate_snapshot(gate_history: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """从内部 eval_gate.json 历史选 mean_rew 最高(并列取 steps 更小)且 snapshot 非空的一条。

    纯确定性规则(预注册锁定),不人工挑快照目录。
    """
    valid = [h for h in (gate_history or []) if h.get("snapshot") and h.get("mean_rew") is not None]
    if not valid:
        return None
    return sorted(valid, key=lambda h: (-float(h["mean_rew"]), int(h.get("steps") or 0)))[0]


def find_v2_candidates(run_dir: str) -> List[Dict[str, Any]]:
    """预注册候选集:CKPT_TARGET_STEPS 各最近 ckpt + final_model + 最佳内部 gate 快照(realpath 去重)。"""
    cands: List[Dict[str, Any]] = []
    seen = set()

    def _add(path: str, source: str, ckpt_step: int):
        if not os.path.exists(path):
            return
        rp = os.path.realpath(path)
        if rp in seen:
            return
        seen.add(rp)
        cands.append({"path": os.path.abspath(path), "source": source, "ckpt_step": int(ckpt_step)})

    ckpt_dir = os.path.join(run_dir, "ckpt")
    ckpts = []
    if os.path.isdir(ckpt_dir):
        for fn in os.listdir(ckpt_dir):
            m = re.fullmatch(r"ppo_(\d+)_steps\.zip", fn)
            if m:
                ckpts.append((int(m.group(1)), os.path.join(ckpt_dir, fn)))
    for target in CKPT_TARGET_STEPS:
        if ckpts:
            bn, bp = min(ckpts, key=lambda item: (abs(item[0] - target), item[0]))
            _add(bp, f"ckpt_near_{target}", bn)

    meta_p = os.path.join(run_dir, "train_meta.json")
    fstep = 300000
    if os.path.exists(meta_p):
        import json
        fstep = int(json.load(open(meta_p, encoding="utf-8")).get("total_timesteps", 300000))
    _add(os.path.join(run_dir, "final_model.zip"), "final_model", fstep)

    gate_p = os.path.join(run_dir, "eval_gate.json")
    if os.path.exists(gate_p):
        import json
        best_g = select_best_eval_gate_snapshot(json.load(open(gate_p, encoding="utf-8")))
        if best_g is not None:
            snap = str(best_g["snapshot"])
            m = re.search(r"(\d+)", snap)
            _add(os.path.join(run_dir, snap, "model.zip"), "eval_gate_best_mean_rew",
                 int(m.group(1)) if m else int(best_g.get("steps", 0)))
    return cands


def passes_validation_absolute(c: Dict[str, Any]) -> bool:
    return (c.get("step_budget_rate") is not None and c.get("offtrack_rate") is not None
            and c.get("terminated_rate") is not None
            and float(c["step_budget_rate"]) >= VAL_ABS_STEP_BUDGET_MIN
            and float(c["offtrack_rate"]) <= VAL_ABS_OFFTRACK_MAX
            and float(c["terminated_rate"]) <= VAL_ABS_TERMINATED_MAX)


def select_v2_validation_candidate(cands: List[Dict[str, Any]]) -> Dict[str, Any]:
    """两档验证选模:先按是否满足验证绝对门分档(1 优先于 0),档内按 mean_ep_rew→step_budget→-offtrack→-terminated→小 ckpt_step。"""
    if not cands:
        raise ValueError("候选列表为空")

    def key(c):
        tier = 1 if passes_validation_absolute(c) else 0
        return (-tier, -float(c["mean_ep_rew"]),
                -float(c.get("step_budget_rate") or 0.0),
                float(c.get("offtrack_rate") if c.get("offtrack_rate") is not None else 1.0),
                float(c.get("terminated_rate") if c.get("terminated_rate") is not None else 1.0),
                int(c.get("ckpt_step") or 10**9))

    return sorted(cands, key=key)[0]


def _mean(vals) -> Optional[float]:
    v = [float(x) for x in vals if x is not None]
    return round(statistics.mean(v), 4) if v else None


def compute_v2_verdict(ho: Dict[str, Dict[int, Dict[int, Dict[str, Any]]]]) -> Dict[str, Any]:
    """v2 三态(H1/H2/H0 同 v1 ±10%)与绝对门(offtrack≤0.15、step_budget≥0.60、terminated≤0.20)及延迟曲线。"""
    per_seed = []
    h1_cnt = h2_cnt = 0
    for s in SEEDS:
        b0 = float(ho["B0"][s][0]["mean_ep_rew"])
        b1 = float(ho["B1"][s][0]["mean_ep_rew"])
        delta = b1 - b0
        thresh = PAIR_REL_THRESH * abs(b0)
        if delta >= thresh:
            h1_cnt += 1
        if delta <= -thresh:
            h2_cnt += 1
        per_seed.append({
            "seed": s,
            "B0_mean_ep_rew": round(b0, 3), "B1_mean_ep_rew": round(b1, 3),
            "delta": round(delta, 3), "thresh_abs": round(thresh, 3),
            "pass_h1": bool(delta >= thresh), "pass_h2": bool(delta <= -thresh),
            "B0_offtrack": ho["B0"][s][0]["offtrack_rate"],
            "B1_offtrack": ho["B1"][s][0]["offtrack_rate"],
            "B0_step_budget": ho["B0"][s][0]["step_budget_rate"],
            "B1_step_budget": ho["B1"][s][0]["step_budget_rate"],
            "B0_terminated": ho["B0"][s][0]["terminated_rate"],
            "B1_terminated": ho["B1"][s][0]["terminated_rate"],
        })
    code = "H1" if h1_cnt >= 2 else ("H2" if h2_cnt >= 2 else "H0")

    arm_gates, arm_means = {}, {}
    for arm in ("B0", "B1"):
        mo = _mean([ho[arm][s][0]["offtrack_rate"] for s in SEEDS])
        ms = _mean([ho[arm][s][0]["step_budget_rate"] for s in SEEDS])
        mt = _mean([ho[arm][s][0]["terminated_rate"] for s in SEEDS])
        mr = _mean([ho[arm][s][0]["mean_ep_rew"] for s in SEEDS])
        ok = (mo is not None and ms is not None and mt is not None
              and mo <= ABS_OFFTRACK_MEAN_MAX and ms >= ABS_STEP_BUDGET_MEAN_MIN
              and mt <= ABS_TERMINATED_MEAN_MAX)
        arm_means[arm] = {"mean_ep_rew": mr, "mean_offtrack_rate": mo,
                          "mean_step_budget_rate": ms, "mean_terminated_rate": mt}
        arm_gates[arm] = {
            "pass": bool(ok),
            "mean_offtrack_rate": mo, "offtrack_max": ABS_OFFTRACK_MEAN_MAX,
            "mean_step_budget_rate": ms, "step_budget_min": ABS_STEP_BUDGET_MEAN_MIN,
            "mean_terminated_rate": mt, "terminated_max": ABS_TERMINATED_MEAN_MAX,
        }

    b0_ok, b1_ok = arm_gates["B0"]["pass"], arm_gates["B1"]["pass"]
    chosen: Optional[str] = None
    if b0_ok and b1_ok:
        if code == "H1":
            chosen = "B1"
        elif code == "H0" and arm_means["B1"]["mean_ep_rew"] >= 0.9 * arm_means["B0"]["mean_ep_rew"]:
            chosen = "B1"
        else:
            chosen = "B0"
    elif b1_ok:
        chosen = "B1"
    elif b0_ok:
        chosen = "B0"

    delay_curves: Dict[str, Any] = {}
    for arm in ("B0", "B1"):
        pts = []
        r_d0 = arm_means[arm]["mean_ep_rew"]
        for d in DELAYS:
            mr = _mean([ho[arm][s][d]["mean_ep_rew"] for s in SEEDS if d in ho[arm][s]])
            ms = _mean([ho[arm][s][d]["step_budget_rate"] for s in SEEDS if d in ho[arm][s]])
            mo = _mean([ho[arm][s][d]["offtrack_rate"] for s in SEEDS if d in ho[arm][s]])
            mt = _mean([ho[arm][s][d]["terminated_rate"] for s in SEEDS if d in ho[arm][s]])
            retain = (mr / r_d0) if (mr is not None and r_d0 is not None and r_d0 > 0) else None
            pts.append({"d": d, "deadtime_extra_ms": d * 50.0, "mean_ep_rew": mr,
                        "mean_step_budget_rate": ms, "mean_offtrack_rate": mo,
                        "mean_terminated_rate": mt,
                        "rew_retention_vs_d0": round(retain, 4) if retain is not None else None})
        # 非退化规则(预注册):r_d0 > 0 时收 rew_retention_vs_d0 >= 0.80 的 d;
        # r_d0 <= 0 时收 mean_step_budget_rate(d) > 0 且 step_budget(0)-step_budget(d) <= 0.20 的 d;
        # 无满足项记 0,不白给 d=2。
        ok_ds = []
        for p in pts:
            if r_d0 is not None and r_d0 > 0:
                if p["rew_retention_vs_d0"] is not None and p["rew_retention_vs_d0"] >= 0.80:
                    ok_ds.append(p["d"])
            else:
                if p["d"] in DELAYS and p["mean_step_budget_rate"] is not None and p["mean_step_budget_rate"] > 0:
                    drop = (arm_means[arm]["mean_step_budget_rate"] or 0.0) - p["mean_step_budget_rate"]
                    if drop <= 0.20:
                        ok_ds.append(p["d"])
        delay_curves[arm] = {"points": pts,
                             "s3_suggested_max_action_delay_steps": max(ok_ds) if ok_ds else 0,
                             "rule": ("r_d0>0: mean_ep_rew(d)>=0.8*r_d0; else: step_budget(d)>0 and "
                                      "step_budget(0)-step_budget(d)<=0.20; empty -> 0")}

    return {
        "prereg_version": PREREG_VERSION,
        "pair_verdict_code": code,
        "h1_seeds_passed": h1_cnt, "h2_seeds_passed": h2_cnt,
        "per_seed": per_seed,
        "d0_3seed_means": arm_means,
        "abs_gates": arm_gates,
        "selected_teacher_arm": chosen,
        "s1_teacher_gate_pass": chosen is not None,
        "teacher_layout_for_s2": ARMS[chosen] if chosen else None,
        "teacher_cte_mode_for_s2": CTE_MODE if chosen else None,
        "teacher_artifact_rule_for_s2": (
            {"selected_teacher_run_pattern": "s1v2_<arm>_s<seed>", "use_per_seed_selected_model": True}
            if chosen else None),
        "delay_sensitivity": delay_curves,
    }
