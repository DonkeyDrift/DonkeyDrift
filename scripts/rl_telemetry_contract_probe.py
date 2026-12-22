#!/usr/bin/env python3
"""M5 S0 实机遥测/契约口径探针(sdsim sync,受控实验,非离线推断)。

验证项(全部硬断言,不过退出码 1;报告落 JSON):
  A. lateral_offset(W) ↔ sim 原始 cte(W) 斜率 1.0、↔ pos(M) 位移比例 1/8(M_PER_W);
     +cte 与 right 位移同向(带符号向量最小二乘,避免无符号范数回归抵消)。
  B. center 模式 env 输出 cte(M)=cte_raw/8,与 pos 到中心线距离(M)同尺度;
     且 env.state_vector() 与「未标 cte_unit 的原始 cam.info 直接喂 build_state_vector」
     逐位一致(证明网页录制器 raw info 与训练 env obs 同源)。
  C. 物理步长 vs 墙钟耗时:sync 0.05 下 info['dt_s']/sim_dt_s == 0.05,墙钟耗时
     rl/step_elapsed_s 明显更小;直行给油时 |Δpos|/sim_dt 与 speed(M/s) 吻合,
     证明物理推进时长确为 0.05s 而非墙钟 ~8ms。
  D. vel 为车身局部系:经 yaw 旋转 body_vel_to_world 后与 Δpos/sim_dt 方向余弦
     中位数 >0.95、幅值比中位数 ∈ [0.8, 1.2];直行时局部角 atan2(vel_x,vel_z)≈0;
     新 β 公式与独立位置差分航迹法 β 一致(|β_diff| p90 < 5°)。
  E. SpawnCurriculum 单位修复实机效果:lateral=1.0(M)出生产生的 |cte_m| 中位数
     接近 1.0 M(旧版实际只 0.125 M);heading=8.0° 出生偏角落在 [-8°,+8°] 且双侧都有。
  F. v2 line 锚 + PolicyContract 实机接入:line env cte 为 M 锚定值,观测/奖励有限且
     state[0] = cte/2,评测 wrapper 正常运行。

用法:
    .venv/bin/python scripts/rl_telemetry_contract_probe.py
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

from donkeydrifter.rl import DEFAULT_CONTRACT, DonkeyDriftEnv, PolicyContract  # noqa: E402
from donkeydrifter.rl.curriculum import CurriculumConfig, SpawnCurriculum  # noqa: E402
from donkeydrifter.rl.driveline import load_cte_anchor  # noqa: E402
from donkeydrifter.rl.env import build_state_vector  # noqa: E402
from donkeydrifter.rl.rewards import RewardConfig, compute_beta_deg, wrap_deg  # noqa: E402
from donkeydrifter.rl.units import (  # noqa: E402
    M_PER_W, W_PER_M, body_vel_to_world,
)

DEFAULT_SIM_APP = "/Users/hwp/Dev/DKC/sdsandbox/build/donkey_sim.app"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _slope(y, x) -> float:
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    return float(np.sum(x * y) / max(np.sum(x * x), 1e-12))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sim-app", default=DEFAULT_SIM_APP)
    ap.add_argument("--port", type=int, default=9553)
    ap.add_argument("--out", default=os.path.join(
        REPO_ROOT, "docs", "arch", "rl-m5-s0-telemetry-probe.json"))
    args = ap.parse_args()

    checks = {}
    out = {"sim_app": args.sim_app, "port": args.port,
           "recorded_at": time.strftime("%F %T")}

    proc = launch_sim(args.sim_app, port=args.port, headless=True,
                      log_path=os.path.join(REPO_ROOT, "outputs",
                                           f"sim_s0_contract_probe_{args.port}.log"),
                      wait_s=60.0)
    try:
        # ---- 阶段 1:center env 测 A/B/C/D ----
        contract = DEFAULT_CONTRACT
        env = DonkeyDriftEnv(sim_port=args.port, sim_path="remote", obs_mode="state",
                             img_enc="none", sync_mode=True,
                             sync_time_step=contract.control_dt_s,
                             contract=contract, cte_anchor=None,
                             connect_timeout_s=90.0, name="s0-contract-probe")
        try:
            _, info0 = env.reset()
            total_nodes = int(info0["total_nodes"])

            # A. 横向扫描(取模 12 节点 × 5 档 lat)
            nodes_probe = [int(i * total_nodes / 12) % total_nodes for i in range(12)]
            lats_w = [-2.0, -1.0, 0.0, 1.0, 2.0]
            lat_rows = []
            for n in nodes_probe:
                for lat in lats_w:
                    _, ri = env.reset(
                        options={"spawn_cfg": {"node_index": n, "lateral_offset": lat,
                                               "heading_noise": 0.0}},
                        seed=4242)
                    lat_rows.append({"node": n, "lat_w": lat,
                                     "pos_xz": [float(ri["pos"][0]), float(ri["pos"][2])],
                                     "cte_raw_w": float(ri["cte_raw"]),
                                     "cte_env_m": float(ri["cte"])})
            slopes_cte_w, slopes_pos_m, ratios_cte_over_pos, corr_all = [], [], [], []
            per_node_max_err_cte_m = 0.0
            for n in nodes_probe:
                sub = [r for r in lat_rows if r["node"] == n]
                b0 = [r for r in sub if r["lat_w"] == 0.0][0]
                ls = [r["lat_w"] for r in sub]
                dx = [r["pos_xz"][0] - b0["pos_xz"][0] for r in sub]
                dz = [r["pos_xz"][1] - b0["pos_xz"][1] for r in sub]
                dc = [r["cte_raw_w"] - b0["cte_raw_w"] for r in sub]
                sx, sz = _slope(dx, ls), _slope(dz, ls)  # pos 位移向量 / lat(W)
                # 单位 lat(W) 对应的 pos(M) 位移模长 = |s_xz|
                pos_per_lat_m = math.hypot(sx, sz)
                slopes_pos_m.append(pos_per_lat_m)
                slopes_cte_w.append(_slope(dc, ls))
                ratios_cte_over_pos.append(abs(dc[-1]) / max(math.hypot(dx[-1], dz[-1]), 1e-9))
                corr_all.append(float(np.corrcoef(ls, dc)[0, 1]))
                for r in sub:
                    # env center cte(M) 应精确 = cte_raw / 8
                    err = abs(r["cte_env_m"] - r["cte_raw_w"] * M_PER_W)
                    per_node_max_err_cte_m = max(per_node_max_err_cte_m, err)

            # 注:弯段斜率略偏离 1.0(0.964~1.0)来自物理几何:GetCrossTrackErr 测的是到
            # segment 弦线(而非 node.rotation 切线)的垂距,弦切夹角 cosΔθ 投影 + 手刹帧
            # 落位微移带来 1~4% 衰减;直段 node 0 精确 1.0000。容差 ±6% 足以与 8×/1/8×
            # 尺度错配(800% 偏差)明确区分。
            a_ok = (
                all(0.94 <= s <= 1.06 for s in slopes_cte_w)
                and all(0.118 <= s <= 0.132 for s in slopes_pos_m)
                and all(c > 0.995 for c in corr_all)
                and per_node_max_err_cte_m < 1e-6
            )
            checks["A_lateral_cte_pos_scale"] = {
                "pass": bool(a_ok),
                "slope_cte_w_per_lat_w": [round(s, 5) for s in slopes_cte_w],
                "slope_pos_m_per_lat_w_median": round(float(np.median(slopes_pos_m)), 5),
                "expected_pos_m_per_lat_w": M_PER_W,
                "corr_lat_vs_cte_min": round(min(corr_all), 6),
                "max_abs_env_cte_m_minus_raw_over_8": per_node_max_err_cte_m,
            }

            # B. state_vector 同源:模拟网页录制器拿到的**未锚定原始遥测**
            # (cte 字段为原始 sim W 值,无 cte_unit/cte_raw 标记)与 env 锚定后输出对比。
            raw_info = dict(env._cam.info)
            raw_info["cte"] = raw_info.get("cte_raw")
            raw_info.pop("cte_unit", None)
            raw_info.pop("cte_raw", None)
            sv_raw, d_raw = build_state_vector(raw_info, env._prev_action)
            sv_env, d_env = env._build_state_vec(env._prev_action)
            b_ok = bool(not d_raw and np.allclose(sv_raw, sv_env, atol=1e-7))
            checks["B_state_vector_raw_vs_env_identical"] = {
                "pass": b_ok, "max_abs_diff": float(np.max(np.abs(sv_raw - sv_env))),
            }

            # C/D. 直行给油测物理步长与速度坐标系(多找几个节点取最长直行段)
            best_motion = None
            for start_node in [0, 10, 20, 40, 100]:
                env.reset(options={"spawn_cfg": {"node_index": start_node,
                                                "lateral_offset": 0.0,
                                                "heading_noise": 0.0}}, seed=777)
                seq = []
                env._apply_cte_anchor(env._cam.info)
                seq.append(env._build_info())
                for _k in range(25):
                    _, _, term, trunc, inf = env.step(np.array([0.0, 0.3], dtype=np.float32))
                    seq.append(dict(inf))
                    if term or trunc:
                        break
                if len(seq) >= 18:
                    best_motion = seq
                    break
            if best_motion is None:
                best_motion = seq

            dts_info = [float(f["dt_s"]) for f in best_motion[1:]]
            sim_dts = [float(f["sim_dt_s"]) for f in best_motion[1:]]
            wall_s = [float(f["rl/step_elapsed_s"]) for f in best_motion[1:]]
            speed_vs_dpos_ratios = []
            cos_sims = []
            vel_local_angles = []
            beta_vel_vals = []
            beta_dpos_vals = []
            for a, b in zip(best_motion[:-1], best_motion[1:]):
                dt_sim = float(b["sim_dt_s"])
                dx = float(b["pos"][0] - a["pos"][0])
                dz = float(b["pos"][2] - a["pos"][2])
                disp_dt = math.hypot(dx, dz) / dt_sim
                if disp_dt < 0.3:
                    continue
                speed_vs_dpos_ratios.append(float(b["speed"]) / disp_dt)
                vx_w, vz_w = body_vel_to_world(float(b["vel"][0]), float(b["vel"][2]),
                                               float(b["car"][2]))
                vnorm = math.hypot(vx_w, vz_w)
                dnorm = math.hypot(dx, dz)
                cos_sims.append((vx_w * dx + vz_w * dz) / max(vnorm * dnorm, 1e-9))
                vel_local_angles.append(math.degrees(math.atan2(float(b["vel"][0]),
                                                                float(b["vel"][2]))))
                bv = compute_beta_deg(a, b, method="auto")
                # 独立位置差分 β = wrap(yaw - atan2(dx,dz))
                course_pos = math.degrees(math.atan2(dx, dz))
                bp = wrap_deg(float(b["car"][2]) - course_pos)
                if bv is not None:
                    beta_vel_vals.append(bv)
                    beta_dpos_vals.append(bp)
            beta_abs_diffs = [abs(wrap_deg(x - y)) for x, y in zip(beta_vel_vals, beta_dpos_vals)]

            c_ok = (
                all(abs(x - 0.05) < 1e-9 for x in dts_info)
                and all(abs(x - 0.05) < 1e-9 for x in sim_dts)
                and float(np.median(wall_s)) < 0.03
                and 0.85 < float(np.median(speed_vs_dpos_ratios)) < 1.15
            )
            checks["C_physical_dt_vs_wall_clock"] = {
                "pass": bool(c_ok),
                "dt_s_unique": sorted(set(round(x, 6) for x in dts_info)),
                "wall_step_elapsed_s_median": round(float(np.median(wall_s)), 5),
                "speed_over_dpos_per_sim_dt_median": round(float(np.median(speed_vs_dpos_ratios)), 4),
            }
            d_ok = (
                float(np.median(cos_sims)) > 0.95
                and 0.8 < float(np.median(speed_vs_dpos_ratios)) < 1.2
                and (np.percentile(np.abs(beta_abs_diffs), 90) if beta_abs_diffs else 999) < 5.0
            )
            checks["D_vel_body_frame_and_beta_crosscheck"] = {
                "pass": bool(d_ok),
                "world_vel_vs_dpos_cos_median": round(float(np.median(cos_sims)), 5),
                "vel_local_angle_abs_median_deg": round(float(np.median(np.abs(vel_local_angles))), 4),
                "beta_vel_vs_beta_dpos_abs_diff_p50_deg": round(float(np.median(beta_abs_diffs)), 3) if beta_abs_diffs else None,
                "beta_vel_vs_beta_dpos_abs_diff_p90_deg": round(float(np.percentile(beta_abs_diffs, 90)), 3) if beta_abs_diffs else None,
            }

            # E. SpawnCurriculum lateral(M→W)与 heading 双侧幅度实机验证
            lat_cur = SpawnCurriculum(CurriculumConfig(lateral=1.0, heading=0.0, seed=314))
            req_m_list, act_m_list = [], []
            for _ in range(40):
                cfg = lat_cur.sample()  # lateral_offset 已是 W(= req_m × 8)
                _, ri = env.reset(options={"spawn_cfg": cfg}, seed=None)
                req_m = float(cfg["lateral_offset"]) * M_PER_W  # 本次请求横向偏移(M)
                req_m_list.append(req_m)
                act_m_list.append(float(ri["cte"]))            # center env cte 已 M
            req_arr = np.asarray(req_m_list, dtype=float)
            act_arr = np.asarray(act_m_list, dtype=float)
            pair_err_m = np.abs(act_arr - req_arr)
            pair_slope = _slope(act_arr.tolist(), req_arr.tolist())
            head_cur = SpawnCurriculum(CurriculumConfig(lateral=0.0, heading=8.0, seed=2718))
            base_yaw = None
            yaw_offsets_deg = []
            for i in range(40):
                cfg = head_cur.sample()
                _, ri = env.reset(options={"spawn_cfg": {"node_index": 0,
                                                        "heading_noise": cfg["heading_noise"],
                                                        "seed": cfg["seed"]}}, seed=None)
                yw = float(ri["car"][2])
                if base_yaw is None:
                    # 用同节点 heading_noise=0 基准 yaw
                    _, r_base = env.reset(options={"spawn_cfg": {"node_index": 0,
                                                                "lateral_offset": 0.0,
                                                                "heading_noise": 0.0}}, seed=None)
                    base_yaw = float(r_base["car"][2])
                yaw_offsets_deg.append(wrap_deg(yw - base_yaw))
            n_pos_h = sum(1 for x in yaw_offsets_deg if x > 0.5)
            n_neg_h = sum(1 for x in yaw_offsets_deg if x < -0.5)
            # 逐对判据(消除 n 样本均匀分布中位数的抽样波动):请求 lateral_m 与实测
            # cte_m 必须 1:1 对应(误差仅弯段弦切投影 ~cm 级);旧版未×8 时实测会是
            # 请求的 1/8(斜率 0.125),斜率判据直接抓住。
            e_ok = (0.94 <= pair_slope <= 1.06
                    and float(np.median(pair_err_m)) < 0.03
                    and float(np.mean(pair_err_m)) < 0.06
                    and max(abs(x) for x in yaw_offsets_deg) <= 8.5
                    and n_pos_h >= 5 and n_neg_h >= 5)
            checks["E_curriculum_lateral_m_and_heading"] = {
                "pass": bool(e_ok),
                "pair_slope_actual_cte_m_vs_requested_m": round(pair_slope, 5),
                "pair_abs_err_m_median": round(float(np.median(pair_err_m)), 4),
                "pair_abs_err_m_mean": round(float(np.mean(pair_err_m)), 4),
                "heading_noise_8deg_offsets_min_max": [round(min(yaw_offsets_deg), 2),
                                                       round(max(yaw_offsets_deg), 2)],
                "heading_pos_count": n_pos_h, "heading_neg_count": n_neg_h,
            }
        finally:
            env.close()

        # ---- 阶段 2:line 锚 v2 + PolicyContract 实机 20 步 ----
        anchor = load_cte_anchor(os.path.join(REPO_ROOT, "docs", "arch",
                                             "rl-m4-driveline.json"))
        env2 = DonkeyDriftEnv(sim_port=args.port, sim_path="remote", obs_mode="state",
                              img_enc="none", sync_mode=True, sync_time_step=0.05,
                              contract=DEFAULT_CONTRACT, cte_anchor=anchor,
                              cte_limit=2.0, connect_timeout_s=90.0, name="s0-line-probe")
        try:
            from donkeydrifter.rl.rewards import DecomposedRewardWrapper
            wrapped = DecomposedRewardWrapper(env2, cfg=RewardConfig(w_done=1.0))
            obs, ri = wrapped.reset(options={"spawn_cfg": {
                "node_index": 0, "lateral_offset": 0.0, "heading_noise": 0.0}})
            max_cte_scale_err = 0.0
            steps_ok = 0
            for k in range(20):
                obs, r, term, trunc, sinfo = wrapped.step(np.array([0.0, 0.2], dtype=np.float32))
                if abs(float(sinfo["cte"]) - (float(sinfo["cte_raw"]) * M_PER_W
                                              - anchor["offsets"][int(sinfo["active_node"]) % len(anchor["offsets"])])) > 1e-4:
                    break
                if abs(float(obs[0]) - float(sinfo["cte"]) / 2.0) > 1e-5:
                    break
                if not math.isfinite(float(r)):
                    break
                steps_ok += 1
                if term or trunc:
                    break
            checks["F_line_anchor_v2_and_contract"] = {
                "pass": steps_ok >= 1 and (steps_ok == 20 or term or trunc),
                "steps_executed": steps_ok,
                "last_cte_m": None if steps_ok == 0 else round(float(sinfo.get("cte", 0.0)), 4),
                "anchor_format_version": anchor["format_version"],
            }
        finally:
            env2.close()
    finally:
        stop_sim(proc=proc, port=args.port)

    out["checks"] = checks
    out["all_pass"] = all(c["pass"] for c in checks.values())
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out["checks"], ensure_ascii=False, indent=2))
    print(f"ALL_PASS={out['all_pass']} → {args.out}")
    sys.exit(0 if out["all_pass"] else 1)


if __name__ == "__main__":
    main()
