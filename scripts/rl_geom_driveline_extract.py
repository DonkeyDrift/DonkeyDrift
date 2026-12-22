#!/usr/bin/env python3
"""S1 v2 几何行车线提取:从人驾 bc 数据用 TrackGeometry 同源计算 cte_geom → offsets(M)。

与在线 env 的 geom 模式共用同一个 TrackGeometry.project 与 project_sequence(同一线段
索引 geom_seg_idx),彻底消除 sim 滞后 iActiveSpan 假尖峰与离线/在线索引不一致。

自检硬门(不过退出码 1,拒绝产出):
1. cte_geom 与 sim 原始 cte(M=raw/8)整体相关系数 > 0.98(同源同号验证);
2. 线段覆盖率 >= 90% 节点;
3. 重锚后人驾分布满足既有 driveline_gate(|cte'|>2 M <10%, mean|cte'|<1.0 M)。

产出:docs/arch/rl-m5-s1r-geom-driveline.json(format_version=3, cte_mode='geom')
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _SCRIPTS_DIR)
sys.path.insert(0, os.path.dirname(_SCRIPTS_DIR))
sys.path[:] = [p for p in sys.path
                  if os.path.abspath(p or os.getcwd()) != _SCRIPTS_DIR]

from donkeydrifter.rl.bc_data import load_dataset  # noqa: E402
from donkeydrifter.rl.driveline import driveline_gate, reanchor_cte  # noqa: E402
from donkeydrifter.rl.geom_cte import (  # noqa: E402
    GEOM_DRIVELINE_FORMAT_VERSION, TrackGeometry, build_geom_offsets_from_human,
    project_sequence,
)
from donkeydrifter.rl.obs_aug import load_centerline_polyline_xz  # noqa: E402
from donkeydrifter.rl.units import M_PER_W, W_PER_M  # noqa: E402

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", default="outputs/bc_data_web1_clean")
    ap.add_argument("--centerline", default=os.path.join(REPO_ROOT, "docs", "arch", "rl-m4-centerline.json"))
    ap.add_argument("--out", default=os.path.join(REPO_ROOT, "docs", "arch", "rl-m5-s1r-geom-driveline.json"))
    ap.add_argument("--smooth-window", type=int, default=5)
    args = ap.parse_args()

    poly = load_centerline_polyline_xz(args.centerline)
    geom = TrackGeometry(poly)
    ds = load_dataset(args.data)
    meta = ds["meta"]
    pos_xz = meta[:, [3, 5]]
    seg_idx, cte_g, arc_s = project_sequence(geom, pos_xz, meta[:, 0])
    cte_sim_m = meta[:, 8] * M_PER_W
    corr = float(np.corrcoef(cte_g, cte_sim_m)[0, 1])
    print(f"[geom-driveline] corr(cte_geom, sim_cte_M) = {corr:.4f}(门 > 0.98)")

    offsets, cov = build_geom_offsets_from_human(cte_g, seg_idx, geom.n,
                                                smooth_window=args.smooth_window)
    cte_r = reanchor_cte(cte_g, seg_idx, offsets)
    gate = driveline_gate(cte_r)
    abs_g = np.abs(cte_g)
    abs_r = np.abs(cte_r)
    cov_ok = cov["segments_covered"] >= int(0.9 * geom.n)
    spike_frac = float((np.abs(cte_g - cte_sim_m) > 0.2).mean())
    ok = (corr > 0.98 and cov_ok and bool(gate["pass"]))
    out = {
        "format_version": GEOM_DRIVELINE_FORMAT_VERSION,
        "cte_mode": "geom",
        "mode": "line",
        "cte_units": "m",
        "m_per_w": M_PER_W,
        "w_per_m": W_PER_M,
        "n_segments": int(geom.n),
        "total_len_m": round(geom.total_len, 4),
        "mean_seg_len_m": round(geom.mean_seg_len, 5),
        "cte_rule": "在线与离线同一 TrackGeometry.project(pos_xz, hint, window=64): cte_geom=dot(p-a, right_unit); line cte=cte_geom-offsets[geom_seg_idx](M)",
        "polyline_source": os.path.abspath(args.centerline),
        "source_data": os.path.abspath(args.data),
        "self_check": {"corr_geom_vs_sim_cte_m": round(corr, 5), "corr_min": 0.98,
                       "coverage_ok": bool(cov_ok),
                       "diff_gt_0p2m_frac_sim_vs_geom": round(spike_frac, 5)},
        "human_cte_geom_abs_m": {"p50": round(float(np.percentile(abs_g, 50)), 4),
                                 "p90": round(float(np.percentile(abs_g, 90)), 4),
                                 "p99": round(float(np.percentile(abs_g, 99)), 4),
                                 "over_1m_frac": round(float((abs_g > 1.0).mean()), 4)},
        "human_reanchored_abs_m": {"p50": round(float(np.percentile(abs_r, 50)), 4),
                                   "p90": round(float(np.percentile(abs_r, 90)), 4),
                                   "mean": round(float(np.mean(abs_r)), 4),
                                   "over_1m_frac": round(float((abs_r > 1.0).mean()), 4)},
        "offsets": [round(float(x), 5) for x in offsets],
        "coverage": cov,
        "gate": gate,
        "recorded_at": time.strftime("%F %T"),
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: out[k] for k in ("self_check", "human_reanchored_abs_m", "coverage", "gate")},
                     ensure_ascii=False, indent=2))
    print(f"→ {args.out} (PASS={ok})")
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
