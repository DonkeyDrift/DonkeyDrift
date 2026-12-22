"""M5 S1 教师实验预注册协议常量与纯函数判定(先于正式 run 锁定,单测覆盖)。

对应文档:docs/arch/rl-m5-s1-prereg.md(二者必须一致;协议锁定后不得修改)。
"""

from __future__ import annotations

import statistics
from typing import Any, Dict, List, Optional

PREREG_VERSION = "m5-s1-prereg-v1"

ARMS: Dict[str, str] = {"B0": "state16_v2", "B1": "state20_v1"}
SEEDS = (7, 8, 9)
BUDGET_STEPS = 300_000
ENV_PER_RUN = 4
PPO_N_STEPS = 512
BATCH_SIZE = 64
LR = 1e-4

CTE_LIMIT_M = 1.0
MAX_CTE_W = 12.0          # W 单位(=1.5 M 离 sim 中心线外圈安全网)
MAX_EPISODE_STEPS = 2000
CTEB_DEADBAND_M = 0.25
CTEB_HUBER_M = 0.25
CURR_LATERAL_M = 0.2      # RC 米 M
CURR_HEADING_DEG = 8.0

SIM_MAX_FPS = 2000
LOOKAHEAD_DISTANCES_M = (1.0, 2.5)

VAL_SEED_BASE = 30000
VAL_EPISODES = 12
HELDOUT_SEED_BASE = 50000
HELDOUT_EP_PER_INST = 12
HELDOUT_INSTANCES = 2
DELAYS = (0, 1, 2)

ABS_OFFTRACK_MEAN_MAX = 0.15
ABS_STEP_BUDGET_MEAN_MIN = 0.60
PAIR_REL_THRESH = 0.10
CEILING_OFFTRACK_MAX = 0.05
CEILING_STEP_BUDGET_MIN = 0.90


def summarize_episodes(episodes: List[Dict[str, Any]]) -> Dict[str, Any]:
    """合并一局列表为统一 held-out 汇总指标(cte 单位 M)。"""
    n = len(episodes)
    if n == 0:
        return {"episodes": 0, "mean_ep_rew": None, "offtrack_rate": None,
                "terminated_rate": None, "step_budget_rate": None, "mean_ep_len": None}
    rews = [float(e["ep_rew"]) for e in episodes]
    off = sum(1 for e in episodes if str(e.get("end_reason", "")).startswith("cte_limit"))
    term = sum(1 for e in episodes if e.get("end_reason") == "terminated")
    sb = sum(1 for e in episodes if e.get("end_reason") == "step_budget")
    lens = [float(e["ep_len"]) for e in episodes]
    return {
        "episodes": n,
        "mean_ep_rew": round(statistics.mean(rews), 4),
        "std_ep_rew": round(statistics.pstdev(rews), 4) if n > 1 else 0.0,
        "offtrack_rate": round(off / n, 4),
        "terminated_rate": round(term / n, 4),
        "step_budget_rate": round(sb / n, 4),
        "mean_ep_len": round(statistics.mean(lens), 1),
    }


def select_validation_candidate(cands: List[Dict[str, Any]]) -> Dict[str, Any]:
    """选模验证集排序(规则预注册):mean_ep_rew 高 → step_budget_rate 高 → offtrack_rate 低 → ckpt_step 小。"""
    if not cands:
        raise ValueError("候选列表为空")
    return sorted(
        cands,
        key=lambda c: (-float(c["mean_ep_rew"]),
                       -float(c.get("step_budget_rate") or 0.0),
                       float(c.get("offtrack_rate") if c.get("offtrack_rate") is not None else 1.0),
                       int(c.get("ckpt_step") or 10**9)),
    )[0]


def _safe_mean(vals: List[Optional[float]]) -> Optional[float]:
    v = [float(x) for x in vals if x is not None]
    return round(statistics.mean(v), 4) if v else None


def compute_verdict(ho: Dict[str, Dict[int, Dict[int, Dict[str, Any]]]]) -> Dict[str, Any]:
    """按预注册判定三态、绝对门、蒸馏教师选择与延迟敏感度。

    ho[arm][seed][d] = summarize_episodes(...) 汇总字典(arm ∈ B0,B1,seed ∈ SEEDS,d ∈ DELAYS)。
    """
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
        })

    if h1_cnt >= 2:
        code = "H1"
    elif h2_cnt >= 2:
        code = "H2"
    else:
        code = "H0"

    arm_gates = {}
    arm_means_d0 = {}
    for arm in ("B0", "B1"):
        mo = _safe_mean([ho[arm][s][0]["offtrack_rate"] for s in SEEDS])
        ms = _safe_mean([ho[arm][s][0]["step_budget_rate"] for s in SEEDS])
        mr = _safe_mean([ho[arm][s][0]["mean_ep_rew"] for s in SEEDS])
        ok = (mo is not None and ms is not None
              and mo <= ABS_OFFTRACK_MEAN_MAX and ms >= ABS_STEP_BUDGET_MEAN_MIN)
        arm_means_d0[arm] = {"mean_ep_rew": mr, "mean_offtrack_rate": mo,
                             "mean_step_budget_rate": ms}
        arm_gates[arm] = {
            "pass": bool(ok),
            "mean_offtrack_rate": mo, "offtrack_max": ABS_OFFTRACK_MEAN_MAX,
            "mean_step_budget_rate": ms, "step_budget_min": ABS_STEP_BUDGET_MEAN_MIN,
        }

    b0_ok = arm_gates["B0"]["pass"]
    b1_ok = arm_gates["B1"]["pass"]
    chosen: Optional[str] = None
    if b0_ok and b1_ok:
        if code == "H1":
            chosen = "B1"
        elif code == "H0" and arm_means_d0["B1"]["mean_ep_rew"] >= 0.9 * arm_means_d0["B0"]["mean_ep_rew"]:
            chosen = "B1"
        else:
            chosen = "B0"
    elif b1_ok:
        chosen = "B1"
    elif b0_ok:
        chosen = "B0"

    b0_sat = (arm_means_d0["B0"]["mean_offtrack_rate"] is not None
              and arm_means_d0["B0"]["mean_offtrack_rate"] <= CEILING_OFFTRACK_MAX
              and arm_means_d0["B0"]["mean_step_budget_rate"] is not None
              and arm_means_d0["B0"]["mean_step_budget_rate"] >= CEILING_STEP_BUDGET_MIN)

    delay_curves: Dict[str, Any] = {}
    for arm in ("B0", "B1"):
        pts = []
        sb_d0 = arm_means_d0[arm]["mean_step_budget_rate"]
        for d in DELAYS:
            mr = _safe_mean([ho[arm][s][d]["mean_ep_rew"] for s in SEEDS if d in ho[arm][s]])
            ms = _safe_mean([ho[arm][s][d]["step_budget_rate"] for s in SEEDS if d in ho[arm][s]])
            mo = _safe_mean([ho[arm][s][d]["offtrack_rate"] for s in SEEDS if d in ho[arm][s]])
            drop = (sb_d0 - ms) if (sb_d0 is not None and ms is not None) else None
            pts.append({"d": d, "deadtime_extra_ms": d * 50.0, "mean_ep_rew": mr,
                        "mean_step_budget_rate": ms, "mean_offtrack_rate": mo,
                        "step_budget_drop_vs_d0": round(drop, 4) if drop is not None else None})
        # S3 延迟随机化建议:step_budget 相对 d=0 下降不超过 20 个百分点的最大 d(实测数据点内)
        ok_ds = [p["d"] for p in pts if p["step_budget_drop_vs_d0"] is not None
                 and p["step_budget_drop_vs_d0"] <= 0.20]
        suggested_max_d = max(ok_ds) if ok_ds else 0
        delay_curves[arm] = {"points": pts, "s3_suggested_max_action_delay_steps": suggested_max_d}

    return {
        "prereg_version": PREREG_VERSION,
        "pair_verdict_code": code,
        "h1_seeds_passed": h1_cnt, "h2_seeds_passed": h2_cnt,
        "per_seed": per_seed,
        "d0_3seed_means": arm_means_d0,
        "abs_gates": arm_gates,
        "b0_ceiling_saturated": bool(b0_sat),
        "selected_teacher_arm": chosen,
        "s1_teacher_gate_pass": chosen is not None,
        "teacher_layout_for_s2": ARMS[chosen] if chosen else None,
        "delay_sensitivity": delay_curves,
    }
