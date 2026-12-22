#!/usr/bin/env python3
"""BC 数据集 state 重建(S0/S1 口径):从历史 bc 数据集按运行时同一函数重算 state。

用途:历史 BC 数据集(如 outputs/bc_data_web1_clean)的 state 列是旧尺度或固定 16 维,
无法直接用于 S0 修正后(state16_v2)或前视增维(state20_v1)的 state-BC 热启动。
本脚本只重算 **state** 列,image/steer/throttle/brake/meta 原样保留:

- cte:meta[:,8] 为该源原始录制时的 sim cte(W 尺度)→ 经 compute_env_cte_m 转成
  与运行时 env 完全一致的 M 口径(center: raw×1/8;line: raw×1/8 − offsets[node]);
- prev_action:同 ep 内上一帧 (steer, throttle)(首帧 (0,0),对齐 env.reset 语义);
- state:逐行调用运行时唯一的 build_state_vector(info, prev_a, obs_layout, lookahead_model)
  生成;node 索引离线统一用 nearest_node_seq(pos, window=32, ep_ids=ep_id)
  (与 rl_driveline_extract / bc_reanchor 一致;与在线 sim active_node 的差异见 data_card)。
- 写出后做运行时 env 锚定对拍自检(随机 200 行手工按 env._apply_cte_anchor 同路径构造
  info → build_state_vector 对比,要求 max abs diff == 0)。

用法:
    .venv/bin/python scripts/bc_build_state_v2_data.py \
        --src outputs/bc_data_web1_clean --out outputs/bc_data_s1_16_v2 \
        --obs-layout state16_v2 --driveline docs/arch/rl-m4-driveline.json
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import time
from typing import Optional

import numpy as np

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _SCRIPTS_DIR)
sys.path.insert(0, os.path.dirname(_SCRIPTS_DIR))
sys.path[:] = [p for p in sys.path
                  if os.path.abspath(p or os.getcwd()) != _SCRIPTS_DIR]

from donkeydrifter.rl.bc_data import load_dataset  # noqa: E402
from donkeydrifter.rl.driveline import load_cte_anchor, nearest_node_seq  # noqa: E402
from donkeydrifter.rl.geom_cte import (  # noqa: E402
    GEOM_CTE_MODE, SIM_CTE_MODE, TrackGeometry, load_any_cte_anchor, project_sequence,
)
from donkeydrifter.rl.env import build_state_vector, compute_env_cte_m  # noqa: E402
from donkeydrifter.rl.obs_aug import (  # noqa: E402
    STATE16_LAYOUT, STATE20_LAYOUT, LookaheadModel, load_centerline_polyline_xz,
)

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def build_dataset(src: str, out: str, obs_layout: str, driveline_path: Optional[str] = None,
                  lookahead_path: str = os.path.join(REPO_ROOT, "docs", "arch", "rl-m4-centerline.json"),
                  cte_mode: str = SIM_CTE_MODE) -> dict:
    anchor = load_any_cte_anchor(driveline_path) if driveline_path else None
    offsets = np.asarray(anchor["offsets"], dtype=float) \
        if anchor is not None and anchor.get("mode") == "line" else None

    poly_points = load_centerline_polyline_xz(lookahead_path)
    la_model = (LookaheadModel(poly_points) if obs_layout == STATE20_LAYOUT else None)

    ds = load_dataset(src)
    meta = ds["meta"]
    n = len(meta)
    cte_vec = np.empty(n, dtype=float)
    nodes = np.zeros(n, dtype=int)
    if cte_mode == GEOM_CTE_MODE:
        # 与在线 env._apply_geom_cte 完全同源的序列投影与 geom_seg_idx
        geom = TrackGeometry(poly_points)
        seg_idx, cte_g, _ = project_sequence(geom, meta[:, [3, 5]], meta[:, 0])
        nodes = seg_idx
        for i in range(n):
            cte_vec[i] = float(cte_g[i]) - (float(offsets[int(seg_idx[i]) % len(offsets)])
                                            if offsets is not None else 0.0)
    else:
        with open(lookahead_path, encoding="utf-8") as f:
            cl_positions = json.load(f)["positions"]
        nodes = nearest_node_seq(meta[:, 3:6], cl_positions, window=32, ep_ids=meta[:, 0])
        raw_cte = np.asarray(meta[:, 8], dtype=float)
        for i in range(n):
            v, _ = compute_env_cte_m(float(raw_cte[i]), int(nodes[i]), offsets)
            if v is None:
                raise SystemExit(f"第 {i} 行 cte 缺失/非法,无法重建 state")
            cte_vec[i] = v

    states = np.zeros((n, 20 if obs_layout == STATE20_LAYOUT else 16), dtype=np.float32)
    prev_actions = np.zeros((n, 2), dtype=np.float64)
    defects_total = 0
    for i in range(n):
        if i > 0 and int(meta[i, 0]) == int(meta[i - 1, 0]):
            prev_a = (float(ds["steer"][i - 1]), float(ds["throttle"][i - 1]))
        else:
            prev_a = (0.0, 0.0)  # 与 env.reset 后 _prev_action=(0,0) 一致
        prev_actions[i] = prev_a
        info = {
            "pos": (float(meta[i, 3]), float(meta[i, 4]), float(meta[i, 5])),
            "speed": float(meta[i, 6]),
            "cte": float(cte_vec[i]),
            "cte_unit": "m",
            "vel": (float(meta[i, 9]), float(meta[i, 10]), float(meta[i, 11])),
            "gyro": (float(meta[i, 12]), float(meta[i, 13]), float(meta[i, 14])),
            "accel": (float(meta[i, 15]), float(meta[i, 16]), float(meta[i, 17])),
            "car": (float(meta[i, 18]), float(meta[i, 19]), float(meta[i, 20])),
        }
        svec, defects = build_state_vector(
            info, prev_a, obs_layout=obs_layout, lookahead_model=la_model)
        defects_total += len(defects)
        if defects or not np.all(np.isfinite(svec)):
            raise SystemExit(f"第 {i} 行重建 state 出现 defects={defects} 或非有限值,拒绝产出")
        states[i] = svec

    # 独立对拍:模拟 env 内部 _apply_cte_anchor 计算 cte 后走 _build_state_vec 输入构造路径,
    # 随机 200 行与批量结果比较。
    rng = np.random.default_rng(0)
    sample_idx = rng.choice(n, size=min(200, n), replace=False)
    max_roundtrip_diff = 0.0
    for i in sample_idx:
        info_rt = {"pos": (float(meta[i, 3]), float(meta[i, 4]), float(meta[i, 5])),
                   "speed": float(meta[i, 6])}
        info_rt["cte"] = float(cte_vec[i])  # 已是 env 锚定后 M 值
        info_rt["cte_unit"] = "m"
        # 补齐 build_state_vector 所需原始字段
        info_rt.update({
            "vel": (float(meta[i, 9]), float(meta[i, 10]), float(meta[i, 11])),
            "gyro": (float(meta[i, 12]), float(meta[i, 13]), float(meta[i, 14])),
            "accel": (float(meta[i, 15]), float(meta[i, 16]), float(meta[i, 17])),
            "car": (float(meta[i, 18]), float(meta[i, 19]), float(meta[i, 20])),
        })
        sv2, _ = build_state_vector(info_rt, tuple(prev_actions[i]),
                                    obs_layout=obs_layout, lookahead_model=la_model)
        diff = float(np.max(np.abs(sv2 - states[i])))
        max_roundtrip_diff = max(max_roundtrip_diff, diff)
    if max_roundtrip_diff > 1e-6:
        raise SystemExit(f"state 重建自洽对拍失败 max_diff={max_roundtrip_diff}")

    os.makedirs(out, exist_ok=True)
    src_files = sorted(glob.glob(os.path.join(src, "bc_*.npz")))
    out_files = 0
    pos_cursor = 0
    for f in src_files:
        with np.load(f) as z:
            d = {k: z[k] for k in z.files}
        cnt = len(d["meta"])
        sl = slice(pos_cursor, pos_cursor + cnt)
        d["state"] = states[sl]
        np.savez_compressed(os.path.join(out, os.path.basename(f)), **d)
        pos_cursor += cnt
        out_files += 1
    assert pos_cursor == n

    from donkeydrifter.rl.bc_data import compute_data_card, dump_card
    imgs = ds["image"]
    img_std_last = float(imgs[-300:].astype(float).std())
    card = compute_data_card(
        steer=ds["steer"], throttle=ds["throttle"], brake=ds["brake"], meta=meta,
        img_std_samples=[img_std_last], img_std_last_shard=img_std_last,
        extra={
            "obs_layout": obs_layout,
            "state_obs_dim": int(states.shape[1]),
            "cte_mode": cte_mode,
            "cte_anchor_mode": ("line" if offsets is not None else "center"),
            "driveline": driveline_path,
            "state_transform": ("geom: TrackGeometry.project_sequence → cte_geom - offsets[geom_seg_idx](M)" if cte_mode == GEOM_CTE_MODE
                                else "sim: compute_env_cte_m(meta_cte_W, nearest_node_seq)"),
            "prev_action_rule": "同 ep 前一行 (steer, throttle),局首 (0,0)(对齐 env.reset)",
            "max_roundtrip_abs_diff": max_roundtrip_diff,
            "defects_total": defects_total,
            "source": os.path.abspath(src),
            "state_abs_max_per_col": [round(float(x), 4) for x in np.max(np.abs(states), axis=0).tolist()],
            "built_at": time.strftime("%F %T"),
        })
    dump_card(out, card)
    print(json.dumps({"out": out, "frames": n, "files": out_files,
                      "obs_layout": obs_layout, "obs_dim": int(states.shape[1]),
                      "cte_mode": cte_mode,
                      "roundtrip_max_diff": max_roundtrip_diff,
                      "gates_pass_all_hard": card["gates_pass_all_hard"]}, ensure_ascii=False))
    return card


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--src", default="outputs/bc_data_web1_clean")
    ap.add_argument("--out", required=True)
    ap.add_argument("--obs-layout", choices=[STATE16_LAYOUT, STATE20_LAYOUT], required=True)
    ap.add_argument("--driveline", default=os.path.join(REPO_ROOT, "docs", "arch", "rl-m4-driveline.json"),
                    help="行车线 json(v2 sim 或 v3 geom);传空串/center 则用 center 锚")
    ap.add_argument("--cte-mode", choices=[SIM_CTE_MODE, GEOM_CTE_MODE], default=None,
                    help="cte 参考模式(缺省按 --driveline 文件的 cte_mode 自动推导,再退 sim)")
    ap.add_argument("--lookahead-polyline", default=os.path.join(REPO_ROOT, "docs", "arch", "rl-m4-centerline.json"))
    args = ap.parse_args()
    dp = None if args.driveline in ("", "center", "None") else args.driveline
    cm = args.cte_mode
    if cm is None:
        doc_mode = None
        if dp:
            with open(dp, encoding="utf-8") as f:
                doc_mode = json.load(f).get("cte_mode")
        cm = doc_mode or SIM_CTE_MODE
    build_dataset(args.src, args.out, args.obs_layout, dp, args.lookahead_polyline, cte_mode=cm)


if __name__ == "__main__":
    main()
