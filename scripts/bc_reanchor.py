#!/usr/bin/env python3
"""BC 数据重锚变换 v2(未锚定 bc 数据 → 行车线锚 M 口径,供 line 模式训练)。

S0 口径修正:统一以 **RC 米 M** 表达 state[:,0] 与 cte 列,公式:
    cte_center_m = meta[:,8](原始 sim cte,W 尺度) × (1/8)
    cte_new(M)   = cte_center_m − offsets_m[node]
    state[:,0]   = cte_new / 2.0(state cte 缩放 _STATE_SCALES['cte']=2.0)
    meta[:,8]    = cte_new(M 单位锚定值)
node 由 pos(M 尺度)对中心线最近搜索(时序连续窗,局边界全搜)。
拒绝 v1 driveline(含 cte_unit_gain);要求源数据集 meta[:,8] 为原始 W 尺度 cte
(尺度自检 median(|cte_center_m|/|offset+cte_new| 关系) 与门共同校验)。

规则与前后分布写入新目录 data_card.json(原始目录不动)。
"""

from __future__ import annotations

import argparse
import glob
import json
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
    driveline_gate, load_cte_anchor, nearest_node_seq, reanchor_cte,
)
from donkeydrifter.rl.units import M_PER_W  # noqa: E402

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COL_CTE = 8
STATE_CTE_SCALE = 2.0  # env state obs 的 cte 分量缩放(_STATE_SCALES["cte"])


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--src", default="outputs/bc_data_web1_clean")
    ap.add_argument("--out", default="outputs/bc_data_web2_anchor")
    ap.add_argument("--driveline", default="docs/arch/rl-m4-driveline.json")
    ap.add_argument("--centerline", default="docs/arch/rl-m4-centerline.json")
    args = ap.parse_args()

    anchor = load_cte_anchor(args.driveline)
    if anchor is None:
        raise SystemExit("--driveline 为 center 锚,无需重锚变换")
    offsets = np.asarray(anchor["offsets"], dtype=float)
    with open(args.centerline, encoding="utf-8") as f:
        cl = np.asarray(json.load(f)["positions"], dtype=float)

    ds = load_dataset(args.src)
    meta_all, state_all = ds["meta"], ds["state"]
    nodes = nearest_node_seq(meta_all[:, 3:6], cl, window=32, ep_ids=meta_all[:, 0])
    # meta[:,8] 为录制时 tele["cte"]:未锚定源数据里它是 sim 原始 W 尺度 cte。
    # 尺度自检:转换后 mean|cte_center_m| 应与 pos 到中心线的横向偏差同量级
    # (0.1~1.0 M);若源 meta[:,8] 已被锚定或尺度不符则拒绝。
    cte_center_m = np.asarray(meta_all[:, COL_CTE], dtype=float) * M_PER_W
    mean_abs_center = float(np.nanmean(np.abs(cte_center_m)))
    print(f"[reanchor] cte_center 尺度自检: mean|cte_center_m|={mean_abs_center:.3f} M")
    if not (0.05 < mean_abs_center < 1.5):
        raise SystemExit(
            f"[reanchor] 源 meta[:,8] 尺度异常(mean|cte_center_m|={mean_abs_center:.3f} M;"
            "正常未锚定 W 尺度 cte 换算后应约 0.2~0.6 M)——拒绝重锚")
    cte_new = reanchor_cte(cte_center_m, nodes, offsets)  # M 锚定

    os.makedirs(args.out, exist_ok=True)
    n_files = 0
    for f in sorted(glob.glob(os.path.join(args.src, "bc_*.npz"))):
        d = dict(np.load(f))
        lo, hi = int(d["meta"][0, 0]), None  # ep_id 连续段定位(meta 已按局连续)
        ep = int(d["meta"][0, 0])
        sel = np.where(meta_all[:, 0].astype(int) == ep)[0]
        if len(sel) != len(d["meta"]):  # 同 ep_id 分片不存在(逐局文件),直接按序
            sel = np.arange(0, 0)
        st = d["state"].copy()
        mt = d["meta"].copy()
        if len(sel) == len(st):
            st[:, 0] = cte_new[sel] / STATE_CTE_SCALE
            mt[:, COL_CTE] = cte_new[sel]
        else:
            # 兜底:按全局序同位替换(逐局文件与全局拼接一一对应的前缀段)
            start = int(np.where(meta_all[:, 0].astype(int) == ep)[0][0])
            st[:, 0] = cte_new[start:start + len(st)] / STATE_CTE_SCALE
            mt[:, COL_CTE] = cte_new[start:start + len(st)]
        np.savez_compressed(os.path.join(args.out, os.path.basename(f)),
                            **{**d, "state": st, "meta": mt})
        n_files += 1

    # 新口径 data card(含换算规则与前后分布)
    card = {
        "pairs_total": int(len(cte_new)),
        "episodes": int(len(set(meta_all[:, 0].astype(int).tolist()))),
        "transform": {"rule": "cte_center_m = cte_raw_W * (1/8); cte_m = cte_center_m - offset_m[node]; state[:,0]=cte_m/2",
                      "cte_unit": "m", "cte_to_m": M_PER_W, "format_version": 2,
                      "driveline": args.driveline,
                      "node_mapping": "nearest centerline node, window ±32, ep-reset"},
        "cte_before_m": {"over2_frac": float((np.abs(cte_center_m) > 2).mean()),
                         "mean_abs": float(np.abs(cte_center_m).mean())},
        "cte_after_m": {"over2_frac": float((np.abs(cte_new) > 2).mean()),
                        "mean_abs": float(np.abs(cte_new).mean())},
        "gate": driveline_gate(cte_new),
        "steer_hard_frac": float((np.abs(ds["steer"]) > 0.3).mean()),
        "img_std_last": float(ds["image"][-300:].astype(float).std()),
        "recorded_at": __import__("time").strftime("%F %T"),
    }
    with open(os.path.join(args.out, "data_card.json"), "w", encoding="utf-8") as f:
        json.dump(card, f, ensure_ascii=False, indent=2)
    print(json.dumps({k: card[k] for k in
                      ("pairs_total", "episodes", "cte_before_m", "cte_after_m", "gate")},
                     ensure_ascii=False, indent=1))
    print(f"{n_files} 局 → {args.out}")


if __name__ == "__main__":
    main()
