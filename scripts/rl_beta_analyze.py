#!/usr/bin/env python3
"""侧滑角 β 分布离线分析 + 独立双口径校准闸门(M5 S0 修正版)。

输入:rl_teleop_record.py 的非 eval 产物目录(teleop.npz,可多目录合并)。
注意 teleop.npz 来自原始未锚定遥测:vel 为车身局部系速度(M/s)、pos 为 M 尺度坐标、
speed 为 M/s、cte 为 sim 原始 W 尺度、rpy=(roll, pitch, yaw)(度)。

方法(两条**物理来源独立**的测量互验,取代 S0 前共享同一错误公式的伪互验):
  1. β_vel(局部速度法,主口径,与运行时 compute_beta_deg 完全一致):
     β = wrap_deg(-degrees(atan2(vel_x, vel_z)))。由 sdsim C# 源码与实机证实
     vel 为车身局部系(vel_x 右向、vel_z 前向),该式严格等于 heading − course。
  2. β_dpos(位置差分航迹法,独立交叉验证):
     course = atan2(Δpos_x, Δpos_z)(世界 XZ 位移方向,仅取连续帧 dt∈[0.01,0.2]s
     且位移非零),heading = yaw(rpy[:,2] 直读,**无 +180 偏移**——S0 实测
     yaw − atan2(dx,dz) 中位差为 -0.00°),β = wrap_deg(heading − course)。

⚠ 历史声明作废:旧版 wrap(yaw+180 − atan2(vel_x, vel_z)) 把世界航向减去局部速度角,
直线段仅在 yaw≈180° 的局部路段"碰巧≈0",在其它航向路段把赛道转角误计为 β,因此
旧 `rl_beta_analysis.json` 的分布(以及据此对 μ=25° 的判断)不能作为侧滑角标定依据。
gyro 链积分在 sdsim 上受 rb.angularVelocity 采样与姿态耦合影响,仅保留链漂移诊断,
不再作为 β 主口径。

用法:
    .venv/bin/python scripts/rl_beta_analyze.py outputs/rl_teleop_* --out docs/arch/rl-m5-s0-beta-recalib.json
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from donkeydrifter.rl.rewards import compute_beta_deg, wrap_deg  # noqa: E402
from donkeydrifter.rl.units import M_PER_W, RAD_TO_DEG  # noqa: E402

OUT_DEFAULT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "outputs", "rl_beta_analysis.json")

SPEED_FLOOR = 0.2          # M/s,航向无定义
GATE_SPEED_MIN, GATE_SPEED_MAX = 1.5, 20.0   # M/s
GATE_SPEED_CV_MAX = 0.25
GATE_GYRO_YAW_ABS_MAX_DPS = 8.0  # gyro_y 偏航角速度上限(deg/s;旧版误用 gyro_z 侧倾轴)
GATE_CTE_ABS_MAX_M = 0.5         # RC 米 M(cte 列由 W × M_PER_W 换算)
GATE_MEDIAN_TOL_DEG = 5.0


def load_frames(paths: list) -> dict:
    merged: dict[str, list] = {}
    order = ["t", "frame_id", "pos", "speed", "forward_vel", "cte",
             "gyro", "accel", "vel", "rpy", "action"]
    for p in paths:
        npz_path = p if p.endswith(".npz") else os.path.join(p, "teleop.npz")
        data = np.load(npz_path, allow_pickle=False)
        for k in order:
            merged.setdefault(k, []).append(np.asarray(data[k]))
    return {k: np.concatenate(v, axis=0) for k, v in merged.items()}


def compute_betas(d: dict) -> dict:
    t, vel, rpy, gyro, speed = d["t"], d["vel"], d["rpy"], d["gyro"], d["speed"]
    n = len(t)
    yaw = rpy[:, 2] if rpy.shape[1] >= 3 else np.full(n, np.nan)
    vx = vel[:, 0]
    vz = vel[:, 2]

    # 1) 主口径:调用运行时同一函数 compute_beta_deg(method='auto')保证逐位同源
    beta_vel = np.full(n, np.nan)
    for i in range(n):
        info = {"speed": float(speed[i]) if not np.isnan(speed[i]) else None,
                "vel": (vx[i], vel[i, 1], vz[i])}
        b = compute_beta_deg(None, info, method="auto")
        if b is not None:
            beta_vel[i] = b

    # 2) 独立位置差分航迹法:连续帧 Δpos 的世界方向 vs yaw 直读
    beta_dpos = np.full(n, np.nan)
    for i in range(1, n):
        dt = float(t[i] - t[i - 1])
        dx = float(d["pos"][i, 0] - d["pos"][i - 1, 0])
        dz = float(d["pos"][i, 2] - d["pos"][i - 1, 2])
        disp = math.hypot(dx, dz)
        if (0.01 <= dt <= 0.2 and disp > 1e-4 and speed[i] >= SPEED_FLOOR
                and not np.isnan(yaw[i])):
            course_pos = math.degrees(math.atan2(dx, dz))
            beta_dpos[i] = wrap_deg(float(yaw[i]) - course_pos)

    # gyro 链相对 yaw 的漂移诊断(不作 β 主口径):gyro_y rad/s → deg/s,yaw 无 +180 偏移
    chain_yaw_dev = np.full(n, np.nan)
    h = None
    for i in range(n):
        dt = float(t[i] - t[i - 1]) if i > 0 else 0.0
        if not (0.0 < dt < 0.5):
            h = float(wrap_deg(yaw[i])) if not np.isnan(yaw[i]) else None
            continue
        gy_dps = float(gyro[i, 1]) * RAD_TO_DEG if not np.isnan(gyro[i, 1]) else 0.0
        if h is None:
            if not np.isnan(yaw[i]):
                h = float(wrap_deg(yaw[i]))
        else:
            h = wrap_deg(h + gy_dps * dt)
        if h is not None and not np.isnan(yaw[i]):
            chain_yaw_dev[i] = wrap_deg(h - float(yaw[i]))

    return {"beta_vel": beta_vel, "beta_dpos": beta_dpos,
            "chain_yaw_dev": chain_yaw_dev}


def straight_mask(d: dict, fps: float = 20.0) -> np.ndarray:
    """1s 滑窗直线匀速段标记(逐帧);偏航轴用 gyro_y(rad/s→deg/s),cte 转 M。"""
    n = len(d["t"])
    w = max(3, int(round(fps)))
    speed = d["speed"]
    yaw_rate_dps = np.abs(d["gyro"][:, 1]) * RAD_TO_DEG
    cte_m = np.abs(d["cte"]) * M_PER_W
    mask = np.zeros(n, dtype=bool)
    for i in range(n):
        lo, hi = max(0, i - w // 2), min(n, i + w // 2 + 1)
        s = speed[lo:hi]
        s = s[~np.isnan(s)]
        if len(s) < w // 2:
            continue
        m = float(np.mean(s))
        if not (GATE_SPEED_MIN <= m <= GATE_SPEED_MAX):
            continue
        if m > 0 and float(np.std(s)) / m > GATE_SPEED_CV_MAX:
            continue
        if abs(float(np.nanmedian(yaw_rate_dps[lo:hi]))) > GATE_GYRO_YAW_ABS_MAX_DPS:
            continue
        if abs(float(np.nanmedian(cte_m[lo:hi]))) > GATE_CTE_ABS_MAX_M:
            continue
        mask[i] = True
    return mask


def dist_stats(beta: np.ndarray) -> dict:
    b = beta[~np.isnan(beta)]
    if len(b) == 0:
        return {"n": 0}
    hist, edges = np.histogram(b, bins=36, range=(-90.0, 90.0))
    abs_b = np.abs(b)
    return {
        "n": int(len(b)),
        "mean": round(float(np.mean(b)), 2),
        "std": round(float(np.std(b)), 2),
        "p10": round(float(np.percentile(b, 10)), 2),
        "p50": round(float(np.percentile(b, 50)), 2),
        "p90": round(float(np.percentile(b, 90)), 2),
        "abs_p50": round(float(np.percentile(abs_b, 50)), 2),
        "abs_p90": round(float(np.percentile(abs_b, 90)), 2),
        "abs_gt_25_frac": round(float((abs_b >= 25.0).mean()), 4),
        "abs_gt_45_frac": round(float((abs_b >= 45.0).mean()), 4),
        "out_of_hist_band_gt90_frac": round(float((abs_b > 90.0).mean()), 4),
        "hist_counts": [int(x) for x in hist],
        "hist_edges": [round(float(x), 1) for x in edges],
        "note": "n 含全部有限 β(不再丢弃 |β|>90°);直方图仅画 [-90,90] 区间",
    }


def verdict_on_mu25(stats: dict) -> dict:
    """裁定 μ=25° 假设(基于修正后的真实侧滑角 β;样本量与漂移带质量门保留)。"""
    n = stats.get("n", 0)
    counts = stats.get("hist_counts")
    edges = stats.get("hist_edges")
    if n < 200 or not counts:
        return {"verdict": "数据不足", "reason": f"有效 β 样本 {n} < 200 或分布退化"}
    centers = [(edges[i] + edges[i + 1]) / 2.0 for i in range(len(counts))]
    band_n = sum(cnt for c, cnt in zip(centers, counts) if 15.0 <= abs(c) <= 45.0)
    drift_mass = band_n / max(n, 1)
    if drift_mass < 0.15:
        return {"verdict": "数据不足",
                "reason": f"漂移带(|β|∈15°~45°)质量占比 {drift_mass:.1%} < 15%,"
                          "数据不含足够漂移模态(循线/慢速数据属正常)",
                "drift_mass_frac": round(drift_mass, 3)}
    band_counts = [(abs(c), cnt) for c, cnt in zip(centers, counts) if 15.0 <= abs(c) <= 45.0]
    peak = max(band_counts, key=lambda x: x[0])[0] if band_counts else None
    if peak is not None and abs(peak - 25.0) <= 5.0:
        return {"verdict": "支持",
                "reason": f"漂移带峰位 ≈{peak:.0f}° 与 μ=25° 距离 ≤5°",
                "drift_mass_frac": round(drift_mass, 3), "peak_deg": round(peak, 1)}
    return {"verdict": "推翻",
            "reason": f"漂移带峰位 ≈{peak:.0f}° 偏离 μ=25°(质量占比 {drift_mass:.1%}),"
                      "实测峰位见直方图",
            "drift_mass_frac": round(drift_mass, 3), "peak_deg": round(peak, 1)}


def analyze(paths: list) -> dict:
    d = load_frames(paths)
    betas = compute_betas(d)
    straight = straight_mask(d)
    res = {"inputs": paths, "frames_total": int(len(d["t"])),
           "frames_moving": int(np.sum(d["speed"] >= SPEED_FLOOR)),
           "frames_straight_window": int(np.sum(straight)),
           "method": "S0 修正版:β_vel=compute_beta_deg(局部 vel) vs β_dpos=yaw−atan2(Δpos)(独立位置差分)"}

    gate = {}
    for key, name in (("beta_vel", "局部速度法"), ("beta_dpos", "位置差分法")):
        seg = betas[key][straight]
        seg = seg[~np.isnan(seg)]
        med = float(np.median(seg)) if len(seg) else None
        ok = med is not None and abs(med) <= GATE_MEDIAN_TOL_DEG
        gate[name] = {"n_straight": int(len(seg)),
                      "median_deg": None if med is None else round(med, 2),
                      "pass": bool(ok)}
    valid_both = ~np.isnan(betas["beta_vel"]) & ~np.isnan(betas["beta_dpos"])
    diff = np.abs(betas["beta_vel"][valid_both] - betas["beta_dpos"][valid_both])
    diff = np.minimum(diff, 360.0 - diff)  # wrap 差
    gate["conclusion"] = (
        "两独立口径直线段 β 中位数均 ≤5°,侧滑角公式与坐标系一致"
        if gate["局部速度法"]["pass"] and gate["位置差分法"]["pass"]
        else "存在口径在直线段不收敛(见上),β 分布结论降级使用")
    res["sanity_gate"] = gate
    res["cross_method_abs_diff_deg"] = {
        "n": int(valid_both.sum()),
        "p50": round(float(np.percentile(diff, 50)), 2) if valid_both.any() else None,
        "p90": round(float(np.percentile(diff, 90)), 2) if valid_both.any() else None,
        "note": "两独立测量(局部 vel vs Δpos+yaw)在全部移动帧上的绝对差分布",
    }

    res["beta_vel"] = dist_stats(betas["beta_vel"])
    res["beta_dpos"] = dist_stats(betas["beta_dpos"])
    res["beta_yaw"] = res["beta_vel"]  # 兼容旧读取键(值已指向修正后 β_vel)
    dev = betas["chain_yaw_dev"][~np.isnan(betas["chain_yaw_dev"])]
    res["gyro_chain_vs_yaw_drift_deg"] = {
        "n": int(len(dev)),
        "abs_max": round(float(np.max(np.abs(dev))), 2) if len(dev) else None,
        "abs_p95": round(float(np.percentile(np.abs(dev), 95)), 2) if len(dev) else None,
        "note": "gyro_y(rad/s)积分链相对 yaw 直读的累计偏差(含滑移转向/姿态耦合差,仅诊断参考)",
    } if len(dev) else {"n": 0}

    primary = res["beta_vel"] if gate["局部速度法"]["pass"] else res["beta_dpos"]
    res["mu25_assessment"] = verdict_on_mu25(primary)
    res["mu25_note"] = (
        "μ/σ 仍为声明式超参;S0 前旧 β 公式错误导致的历史 μ=25° 结论作废,"
        "本分析基于修正后真实侧滑角,但仍须在含真实漂移模态的样本集上标定")
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="+", help="teleop 产物目录(含 teleop.npz)或 npz 路径")
    ap.add_argument("--out", default=OUT_DEFAULT)
    args = ap.parse_args()
    paths = []
    for p in args.paths:
        paths.extend(sorted(glob.glob(p)) or [p])
    res = analyze(paths)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print(json.dumps({k: v for k, v in res.items()
                      if k in ("frames_total", "frames_moving", "frames_straight_window",
                               "sanity_gate", "cross_method_abs_diff_deg", "beta_vel",
                               "beta_dpos", "mu25_assessment")},
                     ensure_ascii=False, indent=2))
    print(f"→ {args.out}")


if __name__ == "__main__":
    main()
