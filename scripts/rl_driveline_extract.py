#!/usr/bin/env python3
"""人驾行车线提取(v2:M5 S0 单位修正版,node→offset 表,M=RC 米)+ 硬门。

流程:每帧 pos(M 尺度)→ 最近 node(时序连续窗 ±32,局边界全搜;见
donkeydrifter/rl/driveline.py)→ 每 node 收集该帧 **cte_m = cte_raw × M_PER_W**
(精确 ×1/8,M 单位)的中位数 → 循环平滑(窗 5,忽略缺失)→ 缺 node 环形线性插值
→ offsets 表(M 单位,符号与 sim 原始 cte 一致)。

**单位真相(S0 修正,推翻 v1 的 gain≈−8.114 拟合口径)**:
sim 原始 cte 用未缩放的 tm.position 计算(CarPath.GetCrossTrackErr),单位是
**世界单位 W**;遥测 pos 是 tm.position/8(尺度 M)。1 M = 8 W 是**精确常数**。
v1 拿 M 尺度 pos 拟合 W 尺度 cte 得 gain≈−8.1136 再回除,导致:
  ① center 与 line 两模式 env 的 cte 尺度相差 ~8 倍(center 为 W,line 为 M 且反号);
  ② 课程 lateral_offset 按 W 传参而 docstring 写米(M),实际出生偏移比标称小 8 倍。
S0 统一 env 输出 cte 为 M(center 与 line 均为 M),lateral 课程以 M 输入后 ×8 转 W。

自检与硬门(不过退出码 1):
1. 尺度自检:|cte_m| 与「pos 到最近中心线节点距离(M)」的比值中位数须 ∈ [0.80, 1.10]
   (实测 ~0.98;若输入 cte 已是 M 或尺度不对,比值会掉到 ~0.125 或涨到 ~8);
2. D1.3 锚定后分布门:|cte'|>2(M) 占比 <10% 且 mean|cte'|<1.0(M)。

产出:docs/arch/rl-m4-driveline.json(format_version=2, cte_to_m=0.125, cte_units='m')
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys

import numpy as np

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _SCRIPTS_DIR)
sys.path.insert(0, os.path.dirname(_SCRIPTS_DIR))

sys.path[:] = [p for p in sys.path
               if os.path.abspath(p or os.getcwd()) != _SCRIPTS_DIR]

from donkeydrifter.rl.bc_data import load_dataset  # noqa: E402
from donkeydrifter.rl.driveline import (  # noqa: E402
    DRIVELINE_FORMAT_VERSION, circular_smooth, driveline_gate, interpolate_missing,
    nearest_node_seq, reanchor_cte,
)
from donkeydrifter.rl.units import M_PER_W, W_PER_M  # noqa: E402

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CENTERLINE_DEFAULT = os.path.join(REPO_ROOT, "docs", "arch", "rl-m4-centerline.json")
OUT_DEFAULT = os.path.join(REPO_ROOT, "docs", "arch", "rl-m4-driveline.json")
COL_CTE = 8  # META_COLUMNS.index("cte")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", default="outputs/bc_data_web1_clean")
    ap.add_argument("--centerline", default=CENTERLINE_DEFAULT)
    ap.add_argument("--window", type=int, default=32)
    ap.add_argument("--smooth-window", type=int, default=5)
    ap.add_argument("--out", default=OUT_DEFAULT)
    args = ap.parse_args()

    with open(args.centerline, encoding="utf-8") as f:
        cl_doc = json.load(f)
    centerline = cl_doc["positions"]
    n_nodes = len(centerline)

    ds = load_dataset(args.data)
    meta = ds["meta"]
    pos = meta[:, 3:6]          # META_COLUMNS: pos_x/y/z
    cte = meta[:, COL_CTE]
    ep_ids = meta[:, 0]
    valid = ~np.isnan(cte) & ~np.isnan(pos[:, 0])
    pos, cte, ep_ids = pos[valid], cte[valid], ep_ids[valid]
    print(f"[driveline] 帧 {len(pos)}(有效 cte/pos),中心线 {n_nodes} node")

    nodes = nearest_node_seq(pos, centerline, window=args.window, ep_ids=ep_ids)

    # S0 精确尺度换算:sim 原始 cte(W) × M_PER_W = cte_m(M),符号不变
    cte_m = cte * M_PER_W
    # 几何尺度自检:cte_m 为到中心线的垂直偏移(M),dmin_m 为 pos 到最近离散
    # 中心线节点的欧氏距离(M;pos 与 centerline 同为 M 尺度),理论 |cte_m| ≤ dmin_m
    # 且接近 1。若误把已 M 的 cte 再除 8,比值会掉到 ~0.12;若漏除 8 则 ~7.8。
    cl_arr = np.asarray(centerline, dtype=float)
    dmin = np.empty(len(pos), dtype=float)
    for s in range(0, len(pos), 1024):
        chunk = pos[s:s + 1024][:, [0, 2]]
        d2 = ((chunk[:, None, :] - cl_arr[None, :, [0, 2]]) ** 2).sum(-1)
        dmin[s:s + len(chunk)] = np.sqrt(d2.min(axis=1))
    valid_ratio = (np.abs(cte_m) > 0.05) & (dmin > 1e-3)
    scale_ratio = float(np.median(np.abs(cte_m[valid_ratio]) / dmin[valid_ratio])) \
        if valid_ratio.any() else float("nan")
    print(f"[driveline] 尺度自检: median(|cte_m| / dmin_pos_m) = {scale_ratio:.4f} "
          f"(期望 [0.80, 1.10];旧 W/M 混尺度时为 {scale_ratio * 8:.3f})")
    if not (0.80 <= scale_ratio <= 1.10):
        raise SystemExit(
            f"[driveline] cte 与 pos 尺度自检未过(ratio={scale_ratio:.4f})——"
            "输入 cte 尺度异常,拒绝生成锚文件")

    # 每 node 收集 **米制** cte → 中位数
    per_node: dict[int, list] = {}
    for nd, c in zip(nodes.tolist(), cte_m.tolist()):
        per_node.setdefault(nd, []).append(c)
    raw = np.full(n_nodes, np.nan)
    for nd, vals in per_node.items():
        raw[nd] = float(np.median(vals))
    covered = len(per_node)
    smoothed = circular_smooth(raw, window=args.smooth_window)
    offsets = interpolate_missing(smoothed)

    # 硬门(米制):重锚后人驾 cte' 分布
    cte_r = reanchor_cte(cte_m, nodes, offsets)
    gate = driveline_gate(cte_r)

    print(f"[driveline] 覆盖 node {covered}/{n_nodes}(缺失 {n_nodes - covered} 已插值)")
    print(f"[driveline] offset: median|o|={np.median(np.abs(offsets)):.3f} "
          f"max|o|={np.max(np.abs(offsets)):.3f}")
    before = {"over2_frac": float((np.abs(cte_m) > 2).mean()),
              "mean_abs_cte": float(np.abs(cte_m).mean())}
    print(f"[driveline] 锚定前 |cte|>2={before['over2_frac']:.1%} "
          f"mean|cte|={before['mean_abs_cte']:.3f}")
    print(f"[driveline] 锚定后 |cte'|>2={gate['over2_frac']:.1%} "
          f"mean|cte'|={gate['mean_abs_cte']:.3f} → 门 {'PASS' if gate['pass'] else 'FAIL'}")

    out = {
        "format_version": DRIVELINE_FORMAT_VERSION,
        "total_nodes": n_nodes,
        "cte_to_m": M_PER_W,
        "w_per_m": W_PER_M,
        "cte_units": "m",
        "cte_rule": "cte_m(=env 输出 cte)= cte_raw_sim * (1/8);line 模式再减 offsets[node];"
                    "offsets 单位 m(RC 米),符号与 sim 原始 cte 一致(正 = right=Cross(up,tangent))",
        "scale_self_check": {
            "median_abs_cte_m_over_dmin_pos_m": round(scale_ratio, 4),
            "expected_band": [0.80, 1.10],
        },
        "offsets": [round(float(x), 4) for x in offsets],
        "coverage": {"nodes_covered": covered,
                     "frames": int(len(pos)),
                     "per_node_counts_p50": float(np.median([len(v) for v in per_node.values()]))
                     if per_node else 0,
                     "missing_nodes_interpolated": int(n_nodes - covered)},
        "smoothing": {"window": args.smooth_window, "median_then_smooth": True},
        "search_window": args.window,
        "before_anchor": {"over2_frac": round(before["over2_frac"], 4),
                          "mean_abs_cte": round(before["mean_abs_cte"], 4)},
        "gate": gate,
        "source_data": args.data,
        "centerline_source": args.centerline,
        "recorded_at": __import__("time").strftime("%F %T"),
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"→ {args.out}")
    if not gate["pass"]:
        print("[driveline] 硬门未过——提取/映射有错,禁止进入 D2(订单纪律)",
              file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
