#!/usr/bin/env python3
"""RL PPO 训练执行器(M5 S1 版,兼容 M2–M4 单 env 模式与 S0 契约纪律)。

铁律(内置):
- --lr 默认 1e-4(续训/热启动 3e-4 过热发散纪律);
- --steps 语义恒为**本次新增环境转移步数**(显式 reset_num_timesteps=True,与 envs 数无关);
- eval 过门立即独立命名快照(禁止同路径覆盖);CheckpointCallback 按 vec-step 粒度
  折算为 ~25k 环境转移一次;learn() 异常自动存 *.crash 保命档;
- 所有 sim 实例只按精确子进程 Popen 清理(stop_sim(proc=p)),严禁 pkill/按端口盲杀;
- 活性监控:支持多 env(逐 env 追踪 episode 收束与 reward 冻结;sim 全部健康;
  fps 带宽随 env 数缩放),掉出带宽 loud 抛错退出;
- 契约纪律(S0/S1):启动 sim 前完成 PolicyContract / cte_anchor / --resume 契约预检;
  导出模型内嵌 dd_contract.json + sidecar。控制周期 dt 与 DRIVE_LOOP_HZ 解耦。
- 吞吐说明(S1 实测):sdsim 默认 max_fps=120 会把 sync 主循环卡在 1/120s=8.33ms/步
  (与物理 time_step 无关);--sim-max-fps 2000(默认)通过 sim 官方 CLI --max_fps 解除
  墙钟帧率帽,实测 200 步轨迹与默认帽逐位一致(max abs pos diff = 0.0),单 sim 回到
  ~385 步/s;多 env 用线程池并发步进独立 sim(ThreadedVecEnv),4 sim 实测聚合 ~1100 步/s。
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import statistics
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from typing import List, Optional

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _SCRIPTS_DIR)
sys.path.insert(0, os.path.dirname(_SCRIPTS_DIR))

from _sim_proc import launch_sim, stop_sim  # noqa: E402
# sys.path 卫生:scripts/ 里有 tf_profile_demo.py 等,移除 scripts 目录再 import torch/SB3
sys.path[:] = [p for p in sys.path
               if os.path.abspath(p or os.getcwd()) != _SCRIPTS_DIR]

import gymnasium as gym  # noqa: E402
import numpy as np  # noqa: E402

from donkeydrifter.rl import DonkeyDriftEnv  # noqa: E402
from donkeydrifter.rl.contract import DEFAULT_CONTRACT, PolicyContract  # noqa: E402
from donkeydrifter.rl.curriculum import CurriculumConfig, SpawnCurriculum  # noqa: E402
from donkeydrifter.rl.driveline import load_cte_anchor  # noqa: E402
from donkeydrifter.rl.geom_cte import GEOM_CTE_MODE, SIM_CTE_MODE, load_any_cte_anchor  # noqa: E402
from donkeydrifter.rl.obs_aug import (  # noqa: E402
    STATE16_LAYOUT, STATE20_LAYOUT, load_centerline_polyline_xz,
)
from donkeydrifter.rl.rewards import DecomposedRewardWrapper, RewardConfig  # noqa: E402
from donkeydrifter.rl.vec_env import ThreadedVecEnv  # noqa: E402

DEFAULT_SIM_APP = "/Users/hwp/Dev/DKC/sdsandbox/build/donkey_sim.app"
DEFAULT_LOOKAHEAD_JSON = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                      "docs", "arch", "rl-m4-centerline.json")
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_ROOT = os.path.join(REPO_ROOT, "outputs")

FPS_MIN = 30.0
FPS_PER_ENV_MAX = 2000.0   # 单 env 步进速率上限(多 env 按 num_envs 倍放大带宽上限)
NO_EPISODE_STEPS_LIMIT = 20000
EP_REW_FREEZE_EPS = 1e-6
EP_REW_FREEZE_ROUNDS = 3


def _reward_cfg(cte_deadband_m: Optional[float] = None,
                cte_huber_delta_m: Optional[float] = None,
                w_progress: Optional[float] = None) -> RewardConfig:
    """Phase A:w_drift=0(循线向)+ w_done 显式开;deadband/huber/w_progress 可显式覆盖。"""
    kw = {}
    if cte_deadband_m is not None:
        kw["cte_deadband_m"] = float(cte_deadband_m)
    if cte_huber_delta_m is not None:
        kw["cte_huber_delta_m"] = float(cte_huber_delta_m)
    if w_progress is not None:
        kw["w_progress"] = float(w_progress)
    return RewardConfig(w_done=1.0, **kw)


def _obs_dim_for_layout(layout: str) -> int:
    return 20 if layout == STATE20_LAYOUT else 16


def _sim_extra_args(sim_max_fps: Optional[int]) -> Optional[List[str]]:
    if sim_max_fps is not None and int(sim_max_fps) > 0:
        return ["--max_fps", str(int(sim_max_fps))]
    return None


def _ports_free_or_raise(ports: List[int]) -> None:
    for p in ports:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.25)
            if s.connect_ex(("127.0.0.1", int(p))) == 0:
                raise RuntimeError(
                    f"端口 {p} 已被占用,拒启(请先排查占用进程,严禁复用僵尸 sim)")


def launch_sims_parallel(sim_app: str, ports: List[int], sim_max_fps: Optional[int],
                         log_prefix: str, wait_s: float = 90.0) -> List:
    """并发拉起多个 headless sim;任一失败时精确按子进程 Popen 清掉已启动的全部实例。

    纪律(单测守住):每个成功拉起的 Popen 只清理一次(按对象 id 去重);异常路径
    必须**无超时**等待全部 future 落定再清理——若用短超时跳过慢 future,随后退出
    ThreadPoolExecutor 时慢 future 才完成,就会留下无人认领的孤儿 sim。
    """
    extra = _sim_extra_args(sim_max_fps)
    procs_by_id = {}

    def _one(p: int):
        return launch_sim(sim_app, port=p, headless=True,
                          log_path=os.path.join(OUT_ROOT, f"{log_prefix}_{p}.log"),
                          wait_s=wait_s, extra_args=extra)

    with ThreadPoolExecutor(max_workers=max(1, len(ports))) as ex:
        futs = [ex.submit(_one, p) for p in ports]
        try:
            for f in futs:
                p = f.result()
                procs_by_id[id(p)] = p
        except Exception:
            for f in futs:
                try:
                    p = f.result()  # 无超时等待落定,确保慢启动子进程也被收集
                    procs_by_id[id(p)] = p
                except Exception:
                    pass
            for p in procs_by_id.values():
                try:
                    stop_sim(proc=p)
                except Exception:
                    pass
            raise
    return list(procs_by_id.values())


class ComponentLogger(gym.Wrapper):
    """每步把分解 reward 的各分量落 jsonl(每 worker 独立文件,线程安全)。"""

    def __init__(self, env, log_path: str):
        super().__init__(env)
        self._fh = open(log_path, "w", encoding="utf-8")
        self._n = 0
        self._ep_rew = 0.0
        self._ep_steps = 0

    def reset(self, **kwargs):
        self._ep_rew = 0.0
        self._ep_steps = 0
        return self.env.reset(**kwargs)

    def step(self, action):
        obs, rew, term, trunc, info = self.env.step(action)
        comps = info.get("reward_components") or {}
        self._ep_rew += rew
        self._ep_steps += 1
        self._n += 1
        rec = {"i": self._n, "step_index": info.get("rl/step_index"),
               "reward": round(float(rew), 5),
               "raw_reward": round(float(info.get("raw_reward", 0.0)), 5),
               "ep_rew": round(self._ep_rew, 3), "ep_steps": self._ep_steps,
               "terminated": bool(term), "truncated": bool(trunc)}
        for k in ("cte", "progress", "drift", "overspeed", "step", "timeout", "done"):
            v = comps.get(k)
            if v is not None:
                rec[k] = round(float(v), 5)
        if comps.get("progress_method"):
            rec["progress_method"] = comps["progress_method"]
        self._fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if self._n % 256 == 0:
            self._fh.flush()
        return obs, rew, term, trunc, info

    def close(self):
        try:
            self._fh.flush()
            self._fh.close()
        except Exception:
            pass
        return self.env.close()


class LivenessMonitor:
    """活性监控(支持单 env 与多 env):fps 带宽/sim 全连接/逐 env 无收束/ep_rew 冻结。"""

    def __init__(self, env_ref, check_interval_s: float = 5.0,
                 num_envs: int = 1, fps_min: float = FPS_MIN,
                 fps_max: Optional[float] = None,
                 no_episode_steps_limit: int = NO_EPISODE_STEPS_LIMIT):
        self._env_ref = env_ref
        self._interval = float(check_interval_s)
        self.num_envs = max(1, int(num_envs))
        self.fps_min = float(fps_min)
        self.fps_max = float(fps_max) if fps_max is not None else FPS_PER_ENV_MAX * self.num_envs
        self.no_episode_steps_limit = int(no_episode_steps_limit)
        self._last_t = None
        self._last_steps = 0
        self._episode_rews: list = []
        self._cur_ep_rew = [0.0] * self.num_envs
        self._steps_since_ep = [0] * self.num_envs
        self._freeze_rounds = 0

    def reset_window(self) -> None:
        self._last_t = None

    def feed(self, num_timesteps: int, dones, infos) -> None:
        for idx in range(self.num_envs):
            info = infos[idx] if infos is not None and idx < len(infos) else {}
            info = info or {}
            comps = info.get("reward_components") or {}
            self._cur_ep_rew[idx] += float(comps.get("total", 0.0) or 0.0)
            if dones is not None and idx < len(dones) and bool(dones[idx]):
                self._episode_rews.append(self._cur_ep_rew[idx])
                self._cur_ep_rew[idx] = 0.0
                self._steps_since_ep[idx] = 0
            else:
                self._steps_since_ep[idx] += 1

        now = time.time()
        if self._last_t is None:
            self._last_t, self._last_steps = now, num_timesteps
            return
        if now - self._last_t < self._interval:
            return
        fps = (num_timesteps - self._last_steps) / max(now - self._last_t, 1e-6)
        self._last_t, self._last_steps = now, num_timesteps

        raw_envs = self._env_ref()
        env_list = list(raw_envs) if isinstance(raw_envs, (list, tuple)) else [raw_envs]
        connected = all(e is not None and bool(getattr(e, "sim_connected", False))
                        for e in env_list)
        last_rew = self._episode_rews[-1] if self._episode_rews else float("nan")
        print(f"[liveness] steps={num_timesteps} fps={fps:.1f} "
              f"envs_connected={sum(1 for e in env_list if e is not None and getattr(e, 'sim_connected', False))}/{len(env_list)} "
              f"episodes={len(self._episode_rews)} last_ep_rew={last_rew:.2f}", flush=True)

        problems = []
        if not (self.fps_min <= fps <= self.fps_max):
            problems.append(f"steps/s={fps:.1f} 落出带宽 [{self.fps_min},{self.fps_max}](假步进/卡死嫌疑)")
        if not connected:
            problems.append("sim 连接失活")
        worst_idle = max(self._steps_since_ep) if self._steps_since_ep else 0
        if worst_idle > self.no_episode_steps_limit:
            problems.append(f"{worst_idle} 步无 episode 收束(逐 env 最大)")
        if len(self._episode_rews) >= 10:
            m_r = statistics.mean(self._episode_rews[-5:])
            m_p = statistics.mean(self._episode_rews[-10:-5])
            if abs(m_r - m_p) < EP_REW_FREEZE_EPS:
                self._freeze_rounds += 1
            else:
                self._freeze_rounds = 0
            if self._freeze_rounds >= EP_REW_FREEZE_ROUNDS:
                problems.append(f"ep_rew 冻结 {self._freeze_rounds} 轮(近5局均值 {m_r:.3f})")
        if problems:
            print("\n!!!!!!!! 活性告警(loud)!!!!!!!!", flush=True)
            for p in problems:
                print("!! " + p, flush=True)
            print("!!!!!!!! 按纪律退出,绝不静默空转 !!!!!!!!\n", flush=True)
            raise RuntimeError("liveness: " + "; ".join(problems))


class KLToBCMonitor:
    """policy‖BC 高斯 KL 只监控不进损失(判定不用 KL)。"""

    def __init__(self, ref_zip: str, log_path: str, every: int = 1000):
        from stable_baselines3 import PPO
        self.ref = PPO.load(ref_zip, device="cpu").policy
        self.ref.eval()
        self.every = max(1, int(every))
        self._fh = open(log_path, "w", encoding="utf-8")
        self._n = 0
        self._buf: list = []

    def feed(self, model, obs) -> None:
        self._n += 1
        if self._n % self.every:
            return
        import torch
        from torch.distributions import kl_divergence as _torch_kl
        with torch.no_grad():
            ot, _ = model.policy.obs_to_tensor(np.asarray(obs)[None])
            kl = float(_torch_kl(model.policy.get_distribution(ot).distribution,
                                 self.ref.get_distribution(ot).distribution).mean().item())
        self._buf.append(kl)
        self._fh.write(json.dumps({"step": self._n, "kl": round(kl, 6)}) + "\n")
        if len(self._buf) % 5 == 0:
            mean = statistics.mean(self._buf[-10:])
            print(f"[kl] step~{self._n} KL(policy‖BC) recent-mean={mean:.4f}", flush=True)

    def close(self):
        try:
            self._fh.flush()
            self._fh.close()
        except Exception:
            pass


class EvalGate:
    """训练期快速过门快照(独立 sim 实例;与训练同 obs 布局/锚/奖励/deadband)。"""

    def __init__(self, sim_app: str, port: int, time_step: float,
                 episodes: int, run_dir: str, max_episode_steps: int,
                 curriculum_seed_offset: int = 5000,
                 contract: Optional[PolicyContract] = None,
                 cte_anchor: Optional[dict] = None,
                 lookahead_polyline=None, cte_limit: float = 2.0,
                 max_cte_w: Optional[float] = None,
                 reward_cfg: Optional[RewardConfig] = None,
                 sim_max_fps: Optional[int] = 2000,
                 cte_mode: str = SIM_CTE_MODE,
                 curriculum_lateral: Optional[float] = None,
                 curriculum_heading: Optional[float] = None):
        self.sim_app = sim_app
        self.port = port
        self.time_step = time_step
        self.episodes = episodes
        self.run_dir = run_dir
        self.max_episode_steps = max_episode_steps
        self.seed_offset = curriculum_seed_offset
        self.contract = contract
        self.cte_anchor = cte_anchor
        self.lookahead_polyline = lookahead_polyline
        self.cte_limit = float(cte_limit)
        self.max_cte_w = max_cte_w
        self.reward_cfg = reward_cfg or _reward_cfg()
        self.sim_max_fps = sim_max_fps
        self.cte_mode = cte_mode
        self.curriculum_lateral = curriculum_lateral
        self.curriculum_heading = curriculum_heading
        self.best = float("-inf")
        self.history: list = []

    def run(self, model, num_timesteps: int) -> None:
        proc = launch_sim(self.sim_app, port=self.port, headless=True,
                          log_path=os.path.join(OUT_ROOT, f"sim_evalgate_{self.port}.log"),
                          extra_args=_sim_extra_args(self.sim_max_fps))
        curr_kw = {}
        if self.curriculum_lateral is not None:
            curr_kw["lateral"] = float(self.curriculum_lateral)
        if self.curriculum_heading is not None:
            curr_kw["heading"] = float(self.curriculum_heading)
        env = DonkeyDriftEnv(sim_port=self.port, sim_path="remote", obs_mode="state",
                             img_enc="none", sync_mode=True, sync_time_step=self.time_step,
                             cte_limit=self.cte_limit, max_episode_steps=self.max_episode_steps,
                             spawn_curriculum=SpawnCurriculum(CurriculumConfig(
                                 seed=self.seed_offset + num_timesteps, **curr_kw)),
                             cte_anchor=self.cte_anchor, contract=self.contract,
                             lookahead_polyline=self.lookahead_polyline,
                             cte_mode=self.cte_mode, max_cte_w=self.max_cte_w,
                             connect_timeout_s=90.0, name="rl-evalgate")
        rews = []
        try:
            wrapped = DecomposedRewardWrapper(env, cfg=self.reward_cfg)
            for _ in range(self.episodes):
                obs, _info = wrapped.reset()
                done = False
                total = 0.0
                while not done:
                    action, _ = model.predict(obs, deterministic=True)
                    obs, r, term, trunc, _info2 = wrapped.step(action)
                    total += r
                    done = term or trunc
                rews.append(total)
        finally:
            env.close()
            stop_sim(proc=proc)
        mean = float(np.mean(rews)) if rews else float("-inf")
        improved = mean > self.best
        snap_name = None
        if improved:
            self.best = mean
            snap_dir = os.path.join(self.run_dir, f"snap_{num_timesteps}")
            os.makedirs(snap_dir, exist_ok=True)
            model.save(os.path.join(snap_dir, "model"))
            if self.contract is not None:
                self.contract.attach_to_sb3_zip(os.path.join(snap_dir, "model"))
            snap_name = f"snap_{num_timesteps}"
        self.history.append({"steps": num_timesteps, "mean_rew": round(mean, 3),
                             "episodes": [round(x, 3) for x in rews],
                             "snapshot": snap_name})
        with open(os.path.join(self.run_dir, "eval_gate.json"), "w", encoding="utf-8") as f:
            json.dump(self.history, f, ensure_ascii=False, indent=2)
        print(f"[eval-gate] steps={num_timesteps} mean_rew={mean:.2f} "
              f"episodes={[round(x, 1) for x in rews]} -> "
              f"{'独立快照 ' + snap_name if improved else '未过门'}", flush=True)


def calibration_gate(sim_app: str, port: int, run_dir: str, time_step: float,
                     contract: Optional[PolicyContract] = None,
                     lookahead_polyline=None, cte_anchor=None,
                     reward_cfg: Optional[RewardConfig] = None,
                     cte_limit: float = 2.0, max_cte_w: Optional[float] = None,
                     sim_max_fps: Optional[int] = 2000,
                     cte_mode: str = SIM_CTE_MODE) -> dict:
    """弱版校准闸:straight demo 过 env+reward,累计 >0 且分量符号正确。"""
    proc = launch_sim(sim_app, port=port, headless=True,
                      log_path=os.path.join(OUT_ROOT, f"sim_gate_{port}.log"),
                      extra_args=_sim_extra_args(sim_max_fps))
    env = DonkeyDriftEnv(sim_port=port, sim_path="remote", obs_mode="state",
                         img_enc="none", sync_mode=True, sync_time_step=time_step,
                         contract=contract, lookahead_polyline=lookahead_polyline,
                         cte_anchor=cte_anchor, cte_limit=cte_limit, max_cte_w=max_cte_w,
                         cte_mode=cte_mode,
                         connect_timeout_s=90.0, name="rl-gate")
    try:
        wrapped = DecomposedRewardWrapper(env, cfg=reward_cfg or _reward_cfg())
        wrapped.reset(options={"spawn_cfg": {"node_index": 0, "lateral_offset": 0.0,
                                             "heading_noise": 0.0}, "seed": 123})
        total = 0.0
        acc = {"cte": 0.0, "progress": 0.0, "drift": 0.0, "overspeed": 0.0, "done": 0.0}
        n = 120
        methods = set()
        for _ in range(n):
            _, r, term, trunc, info = wrapped.step((0.0, 0.5))
            total += r
            comps = info.get("reward_components") or {}
            for k in acc:
                acc[k] += comps.get(k, 0.0)
            if comps.get("progress_method"):
                methods.add(comps["progress_method"])
            if term or trunc:
                break
        checks = {
            "total_positive": total > 0,
            "progress_nonneg": acc["progress"] > 0,
            "drift_off_phaseA": acc["drift"] == 0.0,
            "overspeed_nonpos": acc["overspeed"] <= 0.0,
        }
        ok = all(checks.values())
        out = {"status": "pass" if ok else "fail", "steps": n,
               "cumulative_reward": round(total, 3),
               "component_sums": {k: round(v, 3) for k, v in acc.items()},
               "progress_methods": sorted(methods), "checks": checks}
        os.makedirs(run_dir, exist_ok=True)
        with open(os.path.join(run_dir, "calibration_gate.json"), "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        print("[gate] " + json.dumps(out, ensure_ascii=False), flush=True)
        return out
    finally:
        env.close()
        stop_sim(proc=proc)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sim-app", default=DEFAULT_SIM_APP)
    ap.add_argument("--port", type=int, default=9091,
                    help="训练 worker sim 基准端口(每个 sim 占 port+3*i 与 +1,步长 3 隔离)")
    ap.add_argument("--eval-port", type=int, default=None, help="训练内 EvalGate sim 端口(默认 base+50)")
    ap.add_argument("--gate-port", type=int, default=None, help="收尾校准闸 sim 端口(默认 base+60)")
    ap.add_argument("--steps", type=int, default=100_000,
                    help="本次新增环境转移总步数(多 env 下为所有 worker 合计,非每 env 步数)")
    ap.add_argument("--envs", type=int, default=1,
                    help="并行训练 env/sim 实例数;1=DummyVecEnv(历史行为),>1=ThreadedVecEnv 并发步进")
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--run-name", default="rl_m2_smoke")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--time-step", type=float, default=DEFAULT_CONTRACT.control_dt_s,
                    help="sync 步长/策略控制周期 dt(默认 0.05=20Hz;须为物理 tick 0.01 整数倍)")
    ap.add_argument("--ppo-n-steps", type=int, default=None,
                    help="每个 env 每次 rollout 的 PPO n_steps(默认 max(64, 2048//envs),使单次更新 rollout≈2048)")
    ap.add_argument("--batch-size", type=int, default=64, help="PPO minibatch batch_size(默认 64)")
    ap.add_argument("--target-kl", type=float, default=None,
                    help="PPO target_kl 早停约束(默认 None=SB3 默认不启用;防晚期分布漂移退化)")
    ap.add_argument("--sim-max-fps", type=int, default=2000,
                    help="headless sim --max_fps 墙钟帧率上限(默认 2000 解除 120Hz 帽;0=不传用 sim 默认)")
    ap.add_argument("--resume", default=None)
    ap.add_argument("--max-episode-steps", type=int, default=2000)
    ap.add_argument("--eval-every", type=int, default=50_000, help="内部过门间隔(环境转移步数;0=关闭周期过门)")
    ap.add_argument("--gate-episodes", type=int, default=3)
    ap.add_argument("--curriculum-lateral", type=float, default=1.0,
                    help="出生横向 ± 幅度(RC 米 M;内部 ×8 转 W)")
    ap.add_argument("--curriculum-heading", type=float, default=8.0,
                    help="出生朝向噪声幅度(度;sim 按 seed 均匀抽 ±heading)")
    ap.add_argument("--cte-limit", type=float, default=2.0, help="走廊截断阈值(M,RC 米)")
    ap.add_argument("--max-cte-w", type=float, default=None,
                    help="客户端 sim 出界锁存阈值 max_cte(W 单位;缺省 None 用 sim 默认 8.0 W)")
    ap.add_argument("--cte-deadband-m", type=float, default=None, help="cte 奖励死区(M,默认 RewardConfig 0.5)")
    ap.add_argument("--cte-huber-delta-m", type=float, default=None, help="cte huber delta(M,默认 RewardConfig 0.5)")
    ap.add_argument("--w-progress", type=float, default=None, help="progress 奖励权重(缺省 RewardConfig 1.0;geom 米制进度常用 4.0)")
    ap.add_argument("--cte-mode", choices=[SIM_CTE_MODE, GEOM_CTE_MODE], default=None,
                    help="cte 参考模式(缺省自动从锚文件 cte_mode 推导,无锚时 sim)")
    ap.add_argument("--obs-layout", choices=[STATE16_LAYOUT, STATE20_LAYOUT], default=STATE16_LAYOUT)
    ap.add_argument("--lookahead-polyline", default=DEFAULT_LOOKAHEAD_JSON,
                    help="state20_v1 前视几何与 geom cte 中心线 JSON(positions 为 M 尺度 [x,y,z])")
    ap.add_argument("--cte-anchor", default=None,
                    help="行车线锚 json(v2 sim 或 v3 geom);缺省=center。训练与评测必须一致")
    ap.add_argument("--kl-monitor", action="store_true")
    ap.add_argument("--kl-every", type=int, default=1000)
    ap.add_argument("--skip-gate", action="store_true")
    args = ap.parse_args()

    from stable_baselines3 import PPO
    from stable_baselines3.common.callbacks import BaseCallback, CheckpointCallback
    from stable_baselines3.common.vec_env import DummyVecEnv

    # 一切预检在建 run_dir / 拉 sim 之前完成
    envs = int(args.envs)
    if envs < 1:
        print("[train] --envs 须 >=1", file=sys.stderr, flush=True)
        sys.exit(2)
    ppo_n_steps = int(args.ppo_n_steps) if args.ppo_n_steps else max(64, 2048 // envs)
    batch_size = int(args.batch_size)
    eval_port = int(args.eval_port or (args.port + 50))
    gate_port = int(args.gate_port or (args.port + 60))
    worker_ports = [int(args.port) + 3 * i for i in range(envs)]
    sim_base_ports = list(worker_ports) + [eval_port, gate_port]

    try:
        if len(set(sim_base_ports)) != len(sim_base_ports):
            raise ValueError(f"sim 基准端口冲突: {sim_base_ports}")
        all_sock_ports = [p for b in sim_base_ports for p in (b, b + 1)]
        if len(set(all_sock_ports)) != len(all_sock_ports):
            raise ValueError(f"sim 占用端口(N/N+1)存在跨实例重叠: {sorted(all_sock_ports)}")
        _ports_free_or_raise(all_sock_ports)

        anchor_cfg = load_any_cte_anchor(args.cte_anchor) if args.cte_anchor else None
        resolved_cte_mode = args.cte_mode or (
            anchor_cfg.get("cte_mode") if isinstance(anchor_cfg, dict) and anchor_cfg.get("cte_mode") else SIM_CTE_MODE)
        reward_cfg = _reward_cfg(args.cte_deadband_m, args.cte_huber_delta_m, args.w_progress)
        contract = PolicyContract(
            control_dt_s=args.time_step,
            image_width=DEFAULT_CONTRACT.image_width,
            image_height=DEFAULT_CONTRACT.image_height,
            obs_layout=args.obs_layout,
            extra={"state_obs_dim": _obs_dim_for_layout(args.obs_layout),
                   "cte_mode": resolved_cte_mode,
                   "sim_max_fps": int(args.sim_max_fps),
                   "reward_cfg": asdict(reward_cfg)})
        contract.validate_sim_stepping(True, args.time_step, 1)
        if ppo_n_steps < 1 or batch_size < 1 or (ppo_n_steps * envs) % batch_size != 0:
            raise ValueError(f"PPO rollout 尺寸 ppo_n_steps({ppo_n_steps})×envs({envs})="
                             f"{ppo_n_steps * envs} 须能被 batch_size({batch_size})整除")
        lookahead_poly = load_centerline_polyline_xz(args.lookahead_polyline) \
            if args.lookahead_polyline else None
        if (args.obs_layout == STATE20_LAYOUT or resolved_cte_mode == GEOM_CTE_MODE) and lookahead_poly is None:
            raise ValueError(f"obs_layout={args.obs_layout}/cte_mode={resolved_cte_mode} 需要 --lookahead-polyline 中心线文件")
        if args.resume:
            resume_contract = PolicyContract.read_from_model(args.resume)
            if resume_contract is not None:
                resume_contract.assert_matches(contract, context="--resume 模型契约")
            elif resume_contract is None and (args.obs_layout != STATE16_LAYOUT or resolved_cte_mode != SIM_CTE_MODE):
                raise ValueError("--resume 模型无内嵌契约,不能确认与当前 obs_layout/cte_mode 兼容")
    except (ValueError, FileNotFoundError, RuntimeError) as e:
        print(f"[train] 预检失败(未启动任何 sim、未建 run 目录): {e}", file=sys.stderr, flush=True)
        sys.exit(2)

    run_dir = os.path.join(OUT_ROOT, "rl_runs", args.run_name)
    os.makedirs(run_dir, exist_ok=True)
    print(f"[train] run_dir={run_dir} envs={envs} worker_ports={worker_ports} "
          f"lr={args.lr} 新增总转移步数={args.steps} dt={contract.control_dt_s}s "
          f"obs={args.obs_layout} cte_mode={resolved_cte_mode} sim_max_fps={args.sim_max_fps} "
          f"ppo_n_steps={ppo_n_steps} bs={batch_size}", flush=True)

    # 每 worker 独立 SpawnCurriculum(独立 RNG,无线程竞争;种子按 rank 确定性偏移)
    curricula = [SpawnCurriculum(CurriculumConfig(
        lateral=args.curriculum_lateral, heading=args.curriculum_heading,
        seed=int(args.seed) + rank * 1000)) for rank in range(envs)]

    sim_procs: List = []
    vec = None
    kl_mon = None
    exit_code = 0
    try:
        sim_procs = launch_sims_parallel(
            args.sim_app, worker_ports, args.sim_max_fps, f"sim_train_{args.run_name}")

        def _make_env(rank: int):
            def _fn():
                env = DonkeyDriftEnv(
                    sim_port=worker_ports[rank], sim_path="remote", obs_mode="state",
                    img_enc="none", sync_mode=True, sync_time_step=args.time_step,
                    cte_limit=args.cte_limit, max_episode_steps=args.max_episode_steps,
                    spawn_curriculum=curricula[rank], cte_anchor=anchor_cfg,
                    contract=contract, lookahead_polyline=lookahead_poly,
                    max_cte_w=args.max_cte_w, cte_mode=resolved_cte_mode,
                    connect_timeout_s=90.0, frame_wait_timeout_s=2.0,
                    name=f"{args.run_name}-w{rank}")
                log_name = "components.jsonl" if rank == 0 else f"components_worker{rank}.jsonl"
                return ComponentLogger(DecomposedRewardWrapper(env, cfg=reward_cfg),
                                       log_path=os.path.join(run_dir, log_name))
            return _fn

        env_fns = [_make_env(r) for r in range(envs)]
        vec = DummyVecEnv(env_fns) if envs == 1 else ThreadedVecEnv(env_fns)

        eval_gate = EvalGate(args.sim_app, eval_port, args.time_step,
                             args.gate_episodes, run_dir, args.max_episode_steps,
                             contract=contract, cte_anchor=anchor_cfg,
                             lookahead_polyline=lookahead_poly,
                             cte_limit=args.cte_limit, max_cte_w=args.max_cte_w,
                             reward_cfg=reward_cfg, sim_max_fps=args.sim_max_fps,
                             cte_mode=resolved_cte_mode,
                             curriculum_lateral=args.curriculum_lateral,
                             curriculum_heading=args.curriculum_heading)
        liveness = LivenessMonitor(
            env_ref=lambda: [e.unwrapped for e in vec.envs], num_envs=envs)

        if args.kl_monitor:
            if not args.resume:
                raise SystemExit("--kl-monitor 需要 --resume <bc.zip> 作为 KL 参照")
            kl_mon = KLToBCMonitor(args.resume, os.path.join(run_dir, "kl_monitor.jsonl"),
                                   every=args.kl_every)
            print(f"[kl] 监控开启(参照 {args.resume};只记录不进损失)", flush=True)

        gate_interval = int(args.eval_every)

        class _Adapter(BaseCallback):
            def __init__(self):
                super().__init__()
                self._gate_at = gate_interval

            def _on_step(self) -> bool:
                liveness.feed(self.num_timesteps, self.locals.get("dones"),
                              self.locals.get("infos"))
                if kl_mon is not None:
                    new_obs = self.locals.get("new_obs")
                    if new_obs is not None and len(new_obs):
                        kl_mon.feed(self.model, new_obs[0])
                if gate_interval > 0 and self.num_timesteps >= self._gate_at:
                    self._gate_at += gate_interval
                    eval_gate.run(self.model, self.num_timesteps)
                    liveness.reset_window()
                return True

        if args.resume:
            model = PPO.load(args.resume, env=vec, seed=args.seed,
                             custom_objects={"learning_rate": args.lr,
                                             "n_steps": ppo_n_steps,
                                             "batch_size": batch_size,
                                             "target_kl": args.target_kl})
            model.n_steps = ppo_n_steps
            model.batch_size = batch_size
            model.learning_rate = args.lr
            model.target_kl = args.target_kl
            print(f"[train] resume {args.resume}(lr={args.lr}, n_steps={ppo_n_steps}, bs={batch_size}, "
                  f"target_kl={args.target_kl})", flush=True)
        else:
            model = PPO("MlpPolicy", vec, seed=args.seed, learning_rate=args.lr,
                        n_steps=ppo_n_steps, batch_size=batch_size, gamma=0.99,
                        target_kl=args.target_kl, tensorboard_log=run_dir, verbose=0)
        print(f"[train] learn 新增转移步数={args.steps}(reset_num_timesteps=True 显式口径)",
              flush=True)

        ckpt = CheckpointCallback(save_freq=max(1, 25_000 // envs),
                                  save_path=os.path.join(run_dir, "ckpt"),
                                  name_prefix="ppo")
        t0 = time.time()
        try:
            model.learn(total_timesteps=args.steps, reset_num_timesteps=True,
                        callback=[ckpt, _Adapter()], tb_log_name=args.run_name)
        except Exception as e:
            crash = os.path.join(run_dir, f"model_{int(time.time())}.crash")
            try:
                model.save(crash)
            except Exception as se:
                print(f"[train] crash 档保存失败: {se}", flush=True)
            print(f"[train] learn 异常退出(已存 {crash}): {type(e).__name__}: {e}", flush=True)
            traceback.print_exc()
            # 不能用 bare return:try 内 return 会在执行完 finally 后直接结束函数,
            # 跳过 finally 之后的 sys.exit(exit_code) 导致异常也报 exit 0(实战已踩)。
            # SystemExit 属 BaseException,不被 except Exception 捕获,finally 照常执行且退出码=2。
            raise SystemExit(2) from e
        wall = time.time() - t0

        final = os.path.join(run_dir, "final_model")
        model.save(final)
        contract.attach_to_sb3_zip(final)
        fps = model.num_timesteps / max(wall, 1e-6)
        meta = {"run_name": args.run_name, "new_steps": args.steps, "envs": envs,
                "worker_ports": worker_ports,
                "total_timesteps": model.num_timesteps, "lr": args.lr,
                "seed": args.seed, "time_step": args.time_step,
                "ppo_n_steps": ppo_n_steps, "batch_size": batch_size,
                "target_kl": args.target_kl,
                "sim_max_fps": args.sim_max_fps,
                "obs_layout": args.obs_layout,
                "cte_mode": resolved_cte_mode,
                "lookahead_polyline": (args.lookahead_polyline
                                       if (args.obs_layout == STATE20_LAYOUT or resolved_cte_mode == GEOM_CTE_MODE)
                                       else None),
                "contract": contract.to_dict(),
                "wall_s": round(wall, 1), "steps_per_s_incl_updates": round(fps, 1),
                "sb3": __import__("stable_baselines3").__version__,
                "torch": __import__("torch").__version__,
                "reward_cfg": asdict(reward_cfg),
                "anchor": {"mode": (anchor_cfg.get("mode", "line") if isinstance(anchor_cfg, dict) else "line") if anchor_cfg else "center",
                           "source": args.cte_anchor,
                           "cte_mode": resolved_cte_mode,
                           "cte_unit": "m", "m_per_w": 0.125,
                           "cte_limit_m": args.cte_limit},
                "max_cte_w": args.max_cte_w,
                "max_episode_steps": args.max_episode_steps,
                "curriculum": {"lateral_m": args.curriculum_lateral,
                               "heading_deg": args.curriculum_heading,
                               "base_seed": args.seed},
                "finished_at": time.strftime("%F %T")}
        with open(os.path.join(run_dir, "train_meta.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        print(f"[train] 完成:新增 {model.num_timesteps} 转移步 / {wall:.0f}s "
              f"= {fps:.1f} 步/s(含更新)→ {final}", flush=True)

        if not args.skip_gate:
            calibration_gate(args.sim_app, gate_port, run_dir, args.time_step,
                             contract=contract, lookahead_polyline=lookahead_poly,
                             cte_anchor=anchor_cfg, reward_cfg=reward_cfg,
                             cte_limit=args.cte_limit, max_cte_w=args.max_cte_w,
                             sim_max_fps=args.sim_max_fps, cte_mode=resolved_cte_mode)
    finally:
        try:
            if vec is not None:
                vec.close()
        except Exception as e:
            print(f"[train] vec.close 异常(忽略): {e}", flush=True)
        if kl_mon is not None:
            kl_mon.close()
        # 红线:只按精确子进程 Popen 清理自家 sim(不传 port,杜绝端口兜底误杀其他实例)
        for p in sim_procs:
            try:
                stop_sim(proc=p)
            except Exception as se:
                print(f"[train] stop_sim 异常(忽略): {se}", flush=True)
        if os.path.isdir(run_dir):
            for root_dir, _dirs, files in os.walk(run_dir):
                for fname in files:
                    if fname.endswith(".zip"):
                        try:
                            contract.attach_to_sb3_zip(os.path.join(root_dir, fname))
                        except Exception as ce:
                            print(f"[train] 写契约失败 {fname}(忽略): {ce}", flush=True)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
