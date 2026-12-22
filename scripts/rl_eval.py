#!/usr/bin/env python3
"""held-out / 延迟扰动评测执行器(M5 S1 版;兼容 M3/M4 调用签名)。

口径与公平性纪律:
- 被评 zip 内嵌 PolicyContract 时:dt、obs_layout、state_obs_dim 必须与评测环境一致,
  否则在拉起 sim 之前 fail-fast(杜绝 0.05s 模型进 0.02s 环、16 维模型进 20 维 obs);
- reward 权重优先取模型契约 extra['reward_cfg'](训练 reward),显式 CLI 覆盖优先;
  所有实际使用的 reward_cfg 写进结果 json(防 A/B 或延迟扫描各算一套 reward);
- spawn_curriculum(lateral M / heading deg)显式可配并记录;seed 由 --spawn-seed-base
  控制(prereg:held-out 50000+,模型选择验证集 30000+,训练课程 1000+ 系,互不重叠);
- 延迟敏感度:--action-delay-steps N 在 env 动作通道注入固定 N 步纯延迟(0=关闭,
  不改变物理 dt,只保持 N 步前的动作),结果显式标记 eval_perturbation;
- 关闭顺序:env.close() → stop_sim(proc=sim_proc) 只杀精确子进程 Popen,零 pkill。

用法:
    .venv/bin/python scripts/rl_eval.py --model <model.zip> --tag m5s1_b1_s7_d0 \
        --port 9301 --episodes 12 --cte-anchor docs/arch/rl-m4-driveline.json \
        --cte-limit 1.0 --max-cte-w 12.0 --curriculum-lateral 0.2 --curriculum-heading 8.0
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time

import numpy as np

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _SCRIPTS_DIR)
sys.path.insert(0, os.path.dirname(_SCRIPTS_DIR))

from _sim_proc import launch_sim, resolve_sim_exe, stop_sim  # noqa: E402
sys.path[:] = [p for p in sys.path
               if os.path.abspath(p or os.getcwd()) != _SCRIPTS_DIR]

from donkeydrifter.rl import DonkeyDriftEnv  # noqa: E402
from donkeydrifter.rl.contract import PolicyContract  # noqa: E402
from donkeydrifter.rl.curriculum import CurriculumConfig, SpawnCurriculum  # noqa: E402
from donkeydrifter.rl.driveline import load_cte_anchor  # noqa: E402
from donkeydrifter.rl.geom_cte import GEOM_CTE_MODE, SIM_CTE_MODE, load_any_cte_anchor  # noqa: E402
from donkeydrifter.rl.obs_aug import (  # noqa: E402
    STATE16_LAYOUT, STATE20_LAYOUT, load_centerline_polyline_xz,
)
from donkeydrifter.rl.rewards import DecomposedRewardWrapper, RewardConfig  # noqa: E402

DEFAULT_SIM_APP = "/Users/hwp/Dev/DKC/sdsandbox/build/donkey_sim.app"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _resolve_reward_cfg(contract: Optional[PolicyContract],
                        cte_deadband_m=None, cte_huber_delta_m=None,
                        w_progress=None) -> RewardConfig:
    base_kw = {}
    if contract is not None and isinstance(contract.extra.get("reward_cfg"), dict):
        for k, v in contract.extra["reward_cfg"].items():
            if k in RewardConfig.__dataclass_fields__:
                base_kw[k] = v
    base_kw.setdefault("w_done", 1.0)
    if cte_deadband_m is not None:
        base_kw["cte_deadband_m"] = float(cte_deadband_m)
    if cte_huber_delta_m is not None:
        base_kw["cte_huber_delta_m"] = float(cte_huber_delta_m)
    if w_progress is not None:
        base_kw["w_progress"] = float(w_progress)
    return RewardConfig(**base_kw)


def evaluate(model_path: str, sim_app: str, port: int, episodes: int,
             spawn_seed_base: int, max_steps: int, time_step: float,
             cte_limit: float, label: str, anchor_path=None,
             max_cte_w=None, action_delay_steps: int = 0,
             lookahead_polyline=None, obs_layout=None,
             curriculum_lateral: float = 1.0, curriculum_heading: float = 8.0,
             sim_max_fps: int = 2000,
             cte_deadband_m=None, cte_huber_delta_m=None,
             cte_mode=None, w_progress=None) -> dict:
    from stable_baselines3 import PPO

    anchor_cfg = load_any_cte_anchor(anchor_path) if anchor_path else None
    embedded_contract = PolicyContract.read_from_model(model_path)
    contract_source = "model_zip" if embedded_contract is not None else "cli_default_legacy"
    eff_cte_mode = cte_mode or (
        embedded_contract.extra.get("cte_mode") if embedded_contract is not None else None) \
        or (anchor_cfg.get("cte_mode") if isinstance(anchor_cfg, dict) and anchor_cfg.get("cte_mode") else None) \
        or SIM_CTE_MODE
    if embedded_contract is not None:
        if obs_layout is not None and obs_layout != embedded_contract.obs_layout:
            raise ValueError(
                f"显式 obs_layout={obs_layout} 与模型契约 {embedded_contract.obs_layout} 不一致")
        c_model = str(embedded_contract.extra.get("cte_mode", SIM_CTE_MODE))
        if c_model != eff_cte_mode:
            raise ValueError(f"评测 cte_mode={eff_cte_mode} 与模型契约 extra.cte_mode={c_model} 不一致")
        embedded_contract.validate_sim_stepping(True, time_step, 1)
        embedded_contract.validate_obs_layout_for_mode("state")
        contract = embedded_contract
    else:
        layout = obs_layout or STATE16_LAYOUT
        dim = 20 if layout == STATE20_LAYOUT else 16
        contract = PolicyContract(control_dt_s=time_step, obs_layout=layout,
                                  extra={"state_obs_dim": dim, "cte_mode": eff_cte_mode})
    effective_layout = contract.obs_layout
    poly_path = lookahead_polyline or os.path.join(
        REPO_ROOT, "docs", "arch", "rl-m4-centerline.json")
    poly_xz = load_centerline_polyline_xz(poly_path) \
        if (effective_layout == STATE20_LAYOUT or lookahead_polyline or eff_cte_mode == GEOM_CTE_MODE) else None
    if effective_layout == STATE20_LAYOUT and poly_xz is None:
        raise ValueError("state20_v1 评测缺少可用 lookahead_polyline 中心线")

    reward_cfg = _resolve_reward_cfg(contract, cte_deadband_m, cte_huber_delta_m, w_progress)
    model = PPO.load(model_path, device="cpu")

    # 模型输入维度与契约核对(fail-fast 在建 env/拉 sim 之前)
    expected_obs_dim = int(contract.extra.get("state_obs_dim",
                                              20 if effective_layout == STATE20_LAYOUT else 16))
    model_obs_shape = tuple(model.observation_space.shape)
    if model_obs_shape != (expected_obs_dim,):
        raise ValueError(f"模型 observation_space={model_obs_shape} 与契约 state_obs_dim="
                         f"{expected_obs_dim}(obs_layout={effective_layout})不一致")

    extra_sim_args = ["--max_fps", str(int(sim_max_fps))] if sim_max_fps and sim_max_fps > 0 else None
    proc = launch_sim(sim_app, port=port, headless=True,
                      log_path=os.path.join(REPO_ROOT, "outputs",
                                            f"sim_eval_{label}_{port}.log"),
                      extra_args=extra_sim_args)
    env = DonkeyDriftEnv(sim_port=port, sim_path="remote", obs_mode="state",
                         img_enc="none", sync_mode=True, sync_time_step=time_step,
                         cte_limit=cte_limit, max_episode_steps=max_steps,
                         spawn_curriculum=SpawnCurriculum(CurriculumConfig(
                             lateral=curriculum_lateral,
                             heading=curriculum_heading,
                             seed=spawn_seed_base)),
                         cte_anchor=anchor_cfg, contract=contract,
                         lookahead_polyline=poly_xz, max_cte_w=max_cte_w,
                         cte_mode=eff_cte_mode,
                         action_delay_steps=action_delay_steps,
                         connect_timeout_s=90.0, name=f"eval-{label}")
    episodes_out = []
    try:
        wrapped = DecomposedRewardWrapper(env, cfg=reward_cfg)
        for ep in range(episodes):
            obs, _info = wrapped.reset()
            done = False
            total = 0.0
            steps = 0
            comp_sum = {"cte": 0.0, "progress": 0.0, "drift": 0.0,
                        "overspeed": 0.0, "done": 0.0}
            ctes = []
            end_reason = "max_steps"
            sinfo = _info
            while not done:
                action, _ = model.predict(obs, deterministic=True)
                obs, r, term, trunc, sinfo = wrapped.step(action)
                total += r
                steps += 1
                cte_v = sinfo.get("cte")
                if cte_v is not None:
                    try:
                        ctes.append(float(cte_v))
                    except (TypeError, ValueError):
                        pass
                comps = sinfo.get("reward_components") or {}
                for k in comp_sum:
                    comp_sum[k] += float(comps.get(k, 0.0) or 0.0)
                if term:
                    end_reason = "terminated"
                    break
                if trunc:
                    end_reason = sinfo.get("rl/trunc_reason", "truncated")
                    break
            episodes_out.append({
                "ep": ep, "ep_rew": round(total, 3), "ep_len": steps,
                "end_reason": end_reason,
                "lap_count": sinfo.get("lap_count"),
                "last_lap_time": sinfo.get("last_lap_time"),
                "mean_abs_cte": round(float(np.mean(np.abs(ctes))), 4) if ctes else None,
                "max_abs_cte": round(float(np.max(np.abs(ctes))), 4) if ctes else None,
                "components": {k: round(v, 3) for k, v in comp_sum.items()},
            })
    finally:
        env.close()
        stop_sim(proc=proc)

    rews = [e["ep_rew"] for e in episodes_out]
    n = len(episodes_out)
    off = sum(1 for e in episodes_out if str(e["end_reason"]).startswith("cte_limit"))
    sb = sum(1 for e in episodes_out if e["end_reason"] == "step_budget")
    summary = {
        "episodes": n,
        "mean_ep_rew": round(statistics.mean(rews), 3) if rews else None,
        "std_ep_rew": round(statistics.pstdev(rews), 3) if n > 1 else (0.0 if n == 1 else None),
        "offtrack_rate": round(off / n, 4) if n else None,
        "terminated_rate": round(sum(1 for e in episodes_out if e["end_reason"] == "terminated") / n, 4)
        if n else None,
        "step_budget_rate": round(sb / n, 4) if n else None,
        "mean_ep_len": round(statistics.mean(e["ep_len"] for e in episodes_out), 1) if n else None,
        "mean_abs_cte_all": round(float(np.mean([e["mean_abs_cte"] for e in episodes_out
                                                 if e["mean_abs_cte"] is not None])), 4)
        if any(e["mean_abs_cte"] is not None for e in episodes_out) else None,
        "mean_progress_sum": round(statistics.mean(
            [e["components"]["progress"] for e in episodes_out]), 3) if n else None,
        "cte_unit": "m",
    }
    return {"label": label, "model": os.path.abspath(model_path),
            "anchor": {"mode": (anchor_cfg.get("mode", "line") if isinstance(anchor_cfg, dict) else "line") if anchor_cfg else "center",
                       "source": anchor_path,
                       "cte_unit": "m", "m_per_w": 0.125,
                       "cte_limit": cte_limit, "cte_limit_unit": "m"},
            "contract": contract.to_dict(), "contract_source": contract_source,
            "reward_cfg": {k: getattr(reward_cfg, k) for k in reward_cfg.__dataclass_fields__},
            "eval_perturbation": {"action_delay_steps": int(action_delay_steps)},
            "eval_setup": {"max_cte_w": max_cte_w, "max_steps": max_steps,
                           "time_step": time_step, "cte_limit_m": cte_limit,
                           "curriculum_lateral_m": curriculum_lateral,
                           "curriculum_heading_deg": curriculum_heading,
                           "spawn_seed_base": spawn_seed_base,
                           "obs_layout": effective_layout,
                           "cte_mode": eff_cte_mode,
                           "sim_max_fps": sim_max_fps},
            "port": port, "episodes_detail": episodes_out, "summary": summary}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--model", required=True, help="SB3 zip 路径")
    ap.add_argument("--tag", required=True, help="输出文件名标识")
    ap.add_argument("--sim-app", default=DEFAULT_SIM_APP)
    ap.add_argument("--port", type=int, default=9301)
    ap.add_argument("--episodes", type=int, default=12, help="局数")
    ap.add_argument("--spawn-seed-base", type=int, default=50000,
                    help="spawn 种子基数(prereg:验证选模 30000+,held-out 50000+)")
    ap.add_argument("--max-steps", type=int, default=2000)
    ap.add_argument("--time-step", type=float, default=0.05)
    ap.add_argument("--cte-limit", type=float, default=2.0, help="走廊截断阈值(M,RC 米)")
    ap.add_argument("--max-cte-w", type=float, default=None, help="sim 客户端出界阈值(W,默认 None=8.0)")
    ap.add_argument("--cte-anchor", default=None, help="v2 行车线锚 json;缺省=center")
    ap.add_argument("--curriculum-lateral", type=float, default=1.0, help="评测出生横向 ±(M)")
    ap.add_argument("--curriculum-heading", type=float, default=8.0, help="评测出生朝向幅度(度)")
    ap.add_argument("--action-delay-steps", type=int, default=0,
                    help="动作延迟注入步数(0=无;1/2 用于延迟敏感度评测,结果显式标记)")
    ap.add_argument("--obs-layout", default=None, help="缺省自动取模型契约 obs_layout")
    ap.add_argument("--lookahead-polyline", default=None, help="前视中心线 json(缺省 rl-m4-centerline.json)")
    ap.add_argument("--sim-max-fps", type=int, default=2000, help="sim --max_fps(默认 2000,0=不传)")
    ap.add_argument("--cte-deadband-m", type=float, default=None,
                    help="奖励 cte 死区(M;缺省取模型训练 reward_cfg)")
    ap.add_argument("--cte-huber-delta-m", type=float, default=None,
                    help="奖励 cte huber delta(M;缺省取模型训练 reward_cfg)")
    ap.add_argument("--w-progress", type=float, default=None,
                    help="奖励 progress 权重(缺省取模型训练 reward_cfg 或默认 1.0;BC 参考需显式传与 PPO 同值)")
    ap.add_argument("--cte-mode", choices=["sim", "geom"], default=None,
                    help="cte 参考模式(缺省自动取模型契约 extra.cte_mode 或锚文件的 cte_mode,再退 sim)")
    ap.add_argument("--out-dir", default=os.path.join(REPO_ROOT, "outputs", "rl_eval"))
    args = ap.parse_args()

    t0 = time.time()
    result = evaluate(args.model, args.sim_app, args.port, args.episodes,
                      args.spawn_seed_base, args.max_steps, args.time_step,
                      args.cte_limit, args.tag, anchor_path=args.cte_anchor,
                      max_cte_w=args.max_cte_w, action_delay_steps=args.action_delay_steps,
                      lookahead_polyline=args.lookahead_polyline, obs_layout=args.obs_layout,
                      curriculum_lateral=args.curriculum_lateral,
                      curriculum_heading=args.curriculum_heading,
                      sim_max_fps=args.sim_max_fps,
                      cte_deadband_m=args.cte_deadband_m,
                      cte_huber_delta_m=args.cte_huber_delta_m,
                      cte_mode=args.cte_mode, w_progress=args.w_progress)
    result["meta"] = {"anchor_cli": args.cte_anchor or "center(未显式指定)",
                      "sim_app": resolve_sim_exe(args.sim_app),
                      "wall_s": round(time.time() - t0, 1),
                      "finished_at": time.strftime("%F %T")}
    os.makedirs(args.out_dir, exist_ok=True)
    out = os.path.join(args.out_dir, f"eval_{args.tag}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps(result["summary"], ensure_ascii=False))
    print(f"→ {out}")


if __name__ == "__main__":
    main()
