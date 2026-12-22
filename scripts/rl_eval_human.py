#!/usr/bin/env python3
"""人驾基线离线打分(rl_teleop_record.py --eval-mode 的 eval_frames.jsonl → RL 同口径指标)。

口径与 RL held-out(rl_eval.py + DecomposedRewardWrapper)一致:
- 直接消费录制端写出的 eval_frames.jsonl(录制端已按 env._apply_cte_anchor 锚定 M 并做
  post-action 计分),逐行用同一 donkeydrifter.rl.rewards.reward 函数重算交叉核对;
- 分解 reward:Phase A cfg(RewardConfig(w_done=1.0)),与 rl_train/rl_eval 相同;
- 局划分与终止原因完全采用录制端在线判定(end_reason: terminated / cte_limit / step_budget;
  sim 撞墙 terminated 已含 -w_done 碰撞罚);无 end_reason 的末段记为 incomplete 单独计数,
  不混入完整局统计,避免人工退出/超时截断污染均值;
- 输出与 rl_eval.py 兼容的 summary 键(episodes/mean_ep_rew/std_ep_rew/offtrack_rate/
  terminated_rate/mean_ep_len/mean_abs_cte_all)+ cte_unit='m'。

用法:
    .venv/bin/python scripts/rl_eval_human.py --data outputs/bc_human_eval \
        --tag human_baseline
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from typing import Any, Dict, List

import numpy as np

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _SCRIPTS_DIR)
sys.path.insert(0, os.path.dirname(_SCRIPTS_DIR))

sys.path[:] = [p for p in sys.path
               if os.path.abspath(p or os.getcwd()) != _SCRIPTS_DIR]

from donkeydrifter.rl.rewards import RewardConfig, reward  # noqa: E402

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _row_to_info(row: Dict[str, Any]) -> Dict[str, Any]:
    car = row.get("car") if row.get("car") is not None else row.get("rpy")
    info = {
        "pos": tuple(row.get("pos") or (None, None, None)),
        "speed": row.get("speed"),
        "cte": row.get("cte"),
        "vel": tuple(row.get("vel") or (None, None, None)),
        "gyro": tuple(row.get("gyro") or (None, None, None)),
        "accel": tuple(row.get("accel") or (None, None, None)),
        "car": tuple(car) if car is not None else None,
        "active_node": row.get("active_node"),
        "total_nodes": row.get("total_nodes"),
        "terminated": bool(row.get("terminated", False)),
        "truncated": bool(row.get("truncated", False)),
    }
    if row.get("rl/progress_delta_s_m") is not None:
        info["rl/progress_delta_s_m"] = float(row["rl/progress_delta_s_m"])
    return info


def load_frames(data_dir: str) -> List[Dict[str, Any]]:
    path = os.path.join(data_dir, "eval_frames.jsonl")
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"找不到 {path}(人驾基线输入为 rl_teleop_record.py --eval-mode 产出的 "
            f"eval_frames.jsonl,不是 bc_*.npz)")
    rows = []
    with open(path, encoding="utf-8") as f:
        for ln, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            if r.get("cte_unit") != "m":
                raise ValueError(
                    f"{path}:{ln} 缺 cte_unit='m' 标记——疑似旧口径(未锚定 W 尺度)录制文件,"
                    "请用修复后的 scripts/rl_teleop_record.py --eval-mode 重新录制")
            rows.append(r)
    return rows


def score(data_dir: str, driveline_path: str = None, centerline_path: str = None,
          label: str = "human", anchor: str = "line") -> dict:
    rows = load_frames(data_dir)
    meta_doc = {}
    meta_path = os.path.join(data_dir, "meta.json")
    if os.path.exists(meta_path):
        with open(meta_path, encoding="utf-8") as mf:
            meta_doc = json.load(mf)
    if isinstance(meta_doc.get("reward_cfg"), dict):
        kw = {k: v for k, v in meta_doc["reward_cfg"].items()
              if k in RewardConfig.__dataclass_fields__}
        cfg = RewardConfig(**kw)
    else:
        cfg = RewardConfig(w_done=1.0)
    cte_limit_val = float(meta_doc.get("cte_limit_m", 2.0))
    max_steps_val = int(meta_doc.get("max_steps", 2000))

    raw_eps: List[Dict[str, Any]] = []
    cur_rows: List[Dict[str, Any]] = []
    cur_ep = None
    for r in rows:
        ep = int(r.get("ep", 0))
        if cur_ep is not None and ep != cur_ep and cur_rows:
            raw_eps.append({"ep": cur_ep, "rows": cur_rows})
            cur_rows = []
        cur_ep = ep
        cur_rows.append(r)
    if cur_rows:
        raw_eps.append({"ep": cur_ep, "rows": cur_rows})

    episodes = []
    incomplete_eps = 0
    max_replay_diff = 0.0
    comp_keys = ("cte", "progress", "drift", "overspeed", "step", "timeout", "done")

    for pack in raw_eps:
        info_prev = None
        total_replay = 0.0
        comp_sum = {k: 0.0 for k in comp_keys}
        ctes = []
        last = None
        n_rows = 0
        for r in pack["rows"]:
            if n_rows == 0 and isinstance(r.get("reset_info"), dict):
                info_prev = _row_to_info(r["reset_info"])
            info_c = _row_to_info(r)
            act = r.get("action") or [0.0, 0.0]
            r_rep, comps = reward(info_prev, info_c, act, cfg)
            if r.get("reward") is not None:
                max_replay_diff = max(max_replay_diff, abs(float(r["reward"]) - r_rep))
            # 用重算值汇总(自洽,杜绝录制/打分版本漂移造成两本账)
            total_replay += r_rep
            for k in comp_keys:
                comp_sum[k] += float(comps.get(k, 0.0) or 0.0)
            cte_v = info_c["cte"]
            if cte_v is not None:
                try:
                    ctes.append(abs(float(cte_v)))
                except (TypeError, ValueError):
                    pass
            info_prev = info_c
            last = r
            n_rows += 1
        end_reason = (last or {}).get("end_reason")
        complete = bool(end_reason)
        if not complete:
            incomplete_eps += 1
            continue
        episodes.append({
            "ep": pack["ep"], "ep_rew": round(total_replay, 3), "ep_len": n_rows,
            "end_reason": end_reason,
            "mean_abs_cte": round(float(np.mean(ctes)), 3) if ctes else None,
            "max_abs_cte": round(float(np.max(ctes)), 3) if ctes else None,
            "components": {k: round(v, 3) for k, v in comp_sum.items()},
        })

    n = len(episodes)
    rews = [e["ep_rew"] for e in episodes]
    off = sum(1 for e in episodes if str(e["end_reason"]).startswith("cte_limit"))
    summary = {
        "episodes": n,
        "incomplete_episodes_excluded": incomplete_eps,
        "mean_ep_rew": round(statistics.mean(rews), 3) if rews else None,
        "std_ep_rew": round(statistics.pstdev(rews), 3) if n > 1 else (0.0 if n == 1 else None),
        "offtrack_rate": round(off / n, 3) if n else None,
        "terminated_rate": round(sum(1 for e in episodes if e["end_reason"] == "terminated") / n, 3)
        if n else None,
        "step_budget_rate": round(sum(1 for e in episodes if e["end_reason"] == "step_budget") / n, 3)
        if n else None,
        "mean_ep_len": round(statistics.mean(e["ep_len"] for e in episodes), 1) if n else None,
        "mean_abs_cte_all": round(float(np.mean([e["mean_abs_cte"] for e in episodes
                                                 if e["mean_abs_cte"] is not None])), 3)
        if any(e["mean_abs_cte"] is not None for e in episodes) else None,
        "cte_unit": "m",
    }
    return {"label": label, "data": os.path.abspath(data_dir),
            "anchor": {"mode": anchor, "source": meta_doc.get("anchor") or driveline_path,
                       "cte_unit": "m", "cte_limit": cte_limit_val, "max_steps": max_steps_val},
            "reward_cfg": {k: getattr(cfg, k) for k in cfg.__dataclass_fields__},
            "reward_replay_max_abs_diff": round(max_replay_diff, 9),
            "episodes_detail": episodes, "summary": summary}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", required=True, help="eval 模式产物目录(含 eval_frames.jsonl)")
    ap.add_argument("--tag", required=True)
    ap.add_argument("--anchor", choices=["line", "center"], default="line")
    ap.add_argument("--driveline", default=os.path.join(REPO_ROOT, "docs", "arch",
                                                        "rl-m4-driveline.json"))
    ap.add_argument("--out-dir", default=os.path.join(REPO_ROOT, "outputs", "rl_eval"))
    args = ap.parse_args()
    result = score(args.data, args.driveline, label=args.tag, anchor=args.anchor)
    os.makedirs(args.out_dir, exist_ok=True)
    out = os.path.join(args.out_dir, f"eval_human_{args.tag}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps(result["summary"], ensure_ascii=False))
    print(f"→ {out}")


if __name__ == "__main__":
    main()
