#!/usr/bin/env python3
"""sim 原始 cte(iActiveSpan 参考段)滞后假尖峰诊断探针(M5 S1 v1 教师未达标根因取证)。

对给定 SB3 模型在默认赛道 held-out 课程(seed 50000, lateral 0.2 M)下确定性跑若干局,
逐步同时记录:
- sim 遥测原始 cte(W)与 S0/v1 转换后锚定 cte(info['cte'], M);
- active_node(iActiveSpan, sim 内部参考节点)与真实最近折线节点/几何横向距离 dgeo(M);
- 到当前参考段 (nodes[active_node], nodes[active_node+1]) 所在无穷直线的垂距(M);
- 纯几何最近线段有符号横向误差 cte_geom(M,本包 geom 计算,供对照)。

输出 JSON 落 --out(默认 docs/arch/rl-m5-s1-cte-lag-diagnostic.json),仅取证据不改任何协议。
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time

import numpy as np

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _SCRIPTS_DIR)
sys.path.insert(0, os.path.dirname(_SCRIPTS_DIR))

from _sim_proc import launch_sim, stop_sim  # noqa: E402
sys.path[:] = [p for p in sys.path
               if os.path.abspath(p or os.getcwd()) != _SCRIPTS_DIR]

from donkeydrifter.rl import DonkeyDriftEnv, PolicyContract  # noqa: E402
from donkeydrifter.rl.curriculum import CurriculumConfig, SpawnCurriculum  # noqa: E402
from donkeydrifter.rl.driveline import load_cte_anchor  # noqa: E402
from donkeydrifter.rl.obs_aug import load_centerline_polyline_xz  # noqa: E402

DEFAULT_SIM_APP = "/Users/hwp/Dev/DKC/sdsandbox/build/donkey_sim.app"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _line_dist(p, a, b) -> float:
    ab = b - a
    nrm = float(np.hypot(ab[0], ab[1]))
    if nrm < 1e-12:
        return float(np.hypot(p[0] - a[0], p[1] - a[1]))
    return abs(float(ab[0] * (p[1] - a[1]) - ab[1] * (p[0] - a[0]))) / nrm


def _nearest_point_on_polyline(p, cl) -> tuple[float, int]:
    n = len(cl)
    a = cl
    b = np.roll(cl, -1, axis=0)
    ab = b - a
    ab2 = np.maximum(np.sum(ab * ab, axis=1), 1e-12)
    t = np.clip(np.sum((p - a) * ab, axis=1) / ab2, 0.0, 1.0)
    proj = a + t[:, None] * ab
    d = np.hypot(p[0] - proj[:, 0], p[1] - proj[:, 1])
    idx = int(np.argmin(d))
    return float(d[idx]), idx


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--model", default=os.path.join(REPO_ROOT, "outputs", "rl_runs",
                                                  "s1_B1_s7", "selected_model.zip"))
    ap.add_argument("--sim-app", default=DEFAULT_SIM_APP)
    ap.add_argument("--port", type=int, default=13811)
    ap.add_argument("--episodes", type=int, default=12)
    ap.add_argument("--out", default=os.path.join(
        REPO_ROOT, "docs", "arch", "rl-m5-s1-cte-lag-diagnostic.json"))
    args = ap.parse_args()

    anchor = load_cte_anchor(os.path.join(REPO_ROOT, "docs", "arch", "rl-m4-driveline.json"))
    offs = np.asarray(anchor["offsets"], dtype=float)
    cl = load_centerline_polyline_xz(os.path.join(REPO_ROOT, "docs", "arch",
                                               "rl-m4-centerline.json"))
    n_nodes = len(cl)
    c = PolicyContract.read_from_model(args.model)
    from stable_baselines3 import PPO
    model = PPO.load(args.model, device="cpu")

    proc = launch_sim(args.sim_app, port=args.port, headless=True,
                      log_path=os.path.join(REPO_ROOT, "outputs",
                                           f"sim_cte_lag_diag_{args.port}.log"),
                      wait_s=60.0, extra_args=["--max_fps", "2000"])
    env = DonkeyDriftEnv(sim_port=args.port, sim_path="remote", obs_mode="state",
                         img_enc="none", sync_mode=True, sync_time_step=0.05,
                         cte_limit=1.0, max_episode_steps=2000,
                         spawn_curriculum=SpawnCurriculum(CurriculumConfig(
                             lateral=0.2, heading=8.0, seed=50000)),
                         cte_anchor=anchor, contract=c, lookahead_polyline=cl,
                         max_cte_w=12.0, connect_timeout_s=90.0, name="cte-lag-diag")
    ep_records = []
    try:
        for ep in range(args.episodes):
            obs, _ = env.reset()
            steps = []
            for k in range(2000):
                act, _ = model.predict(obs, deterministic=True)
                obs, r, term, trunc, sinfo = env.step(act)
                p = np.array([float(sinfo["pos"][0]), float(sinfo["pos"][2])])
                an = int(sinfo["active_node"])
                a = cl[an % n_nodes]
                b = cl[(an + 1) % n_nodes]
                d_line = _line_dist(p, a, b)
                dgeo, near_seg = _nearest_point_on_polyline(p, cl)
                nearest_node = int(np.argmin(np.hypot(cl[:, 0] - p[0], cl[:, 1] - p[1])))
                lag = (nearest_node - an) % n_nodes
                if lag > n_nodes // 2:
                    lag -= n_nodes
                steps.append({
                    "k": k, "active_node": an, "nearest_node": nearest_node,
                    "lag_nodes": int(lag), "geom_seg_idx": near_seg,
                    "cte_info_m": round(float(sinfo["cte"]), 5),
                    "cte_raw_over_8_m": round(float(sinfo["cte_raw"]) / 8.0, 5),
                    "dist_to_ref_inf_line_m": round(d_line, 5),
                    "dgeo_polyline_m": round(dgeo, 5),
                    "offset_at_active_node_m": round(float(offs[an % len(offs)]), 5),
                    "steer": round(float(act[0]), 4), "throttle": round(float(act[1]), 4),
                    "speed_mps": round(float(sinfo["speed"]), 4),
                })
                if term or trunc:
                    break
            end = steps[-1]
            last20 = steps[-20:]
            mean_step_delta_cte = float(np.mean(np.diff([s["cte_info_m"] for s in last20]))) \
                if len(last20) > 1 else 0.0
            ep_records.append({
                "ep": ep, "len": len(steps),
                "end_reason": sinfo.get("rl/trunc_reason", "terminated" if term else "none"),
                "end_active_node": end["active_node"],
                "end_cte_info_m": end["cte_info_m"],
                "end_dgeo_polyline_m": end["dgeo_polyline_m"],
                "end_lag_nodes": end["lag_nodes"],
                "mean_dcte_per_step_last20": round(mean_step_delta_cte, 4),
                "mean_step_travel_last20_m": round(float(np.mean([
                    (steps[i]["speed_mps"]) * 0.05 for i in range(max(1, len(steps) - 20), len(steps))
                ])), 4),
                "last_20_steps": last20,
            })
    finally:
        env.close()
        stop_sim(proc=proc)

    end_nodes = [r["end_active_node"] for r in ep_records]
    doc = {
        "model": os.path.abspath(args.model),
        "recorded_at": time.strftime("%F %T"),
        "setting": {"cte_limit_m": 1.0, "max_cte_w": 12.0, "curriculum_lateral_m": 0.2,
                    "curriculum_heading_deg": 8.0, "spawn_seed_base": 50000,
                    "episodes": args.episodes, "sync_time_step": 0.05},
        "summary": {
            "episodes": len(ep_records),
            "end_reasons": {k: sum(1 for r in ep_records if r["end_reason"] == k)
                            for k in set(r["end_reason"] for r in ep_records)},
            "mean_end_cte_info_m": round(float(np.mean([r["end_cte_info_m"] for r in ep_records])), 4),
            "mean_end_dgeo_polyline_m": round(float(np.mean([r["end_dgeo_polyline_m"] for r in ep_records])), 4),
            "end_active_node_min_max": [min(end_nodes), max(end_nodes)],
            "mean_end_lag_nodes": round(float(np.mean([r["end_lag_nodes"] for r in ep_records])), 2),
        },
        "episodes": ep_records,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    print(json.dumps(doc["summary"], ensure_ascii=False, indent=2))
    print(f"→ {args.out}")


if __name__ == "__main__":
    main()
