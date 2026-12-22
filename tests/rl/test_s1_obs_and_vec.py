"""M5 S1 前视观测增维(state20_v1)、动作延迟注入、ThreadedVecEnv、rl_train/rl_eval 预检单测。"""
from __future__ import annotations

import importlib.util
import math
import os
import socket
from types import SimpleNamespace

import gymnasium as gym
import numpy as np
import pytest

from donkeydrifter.rl.contract import PolicyContract
from donkeydrifter.rl.env import DonkeyDriftEnv, build_state_vector
from donkeydrifter.rl.obs_aug import LookaheadModel, to_polyline_xz
from donkeydrifter.rl.units import wrap_deg
from donkeydrifter.rl.vec_env import ThreadedVecEnv

_REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _load_script(name):
    path = os.path.join(_REPO, "scripts", f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"_s1_test_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
# LookaheadModel 与 state20_v1(解析直线,闭式精确期望值)
# ---------------------------------------------------------------------------

def _line_minus_z(n=2000, step=0.5):
    # 点列 (0, 0, -i*step):沿 -Z 方向节点依次编号,车投影恰落在节点上时前视点精确为 (0, -s-d)
    return [[0.0, 0.0, -float(i) * step] for i in range(n)]


def test_lookahead_analytic_exact_on_straight_line():
    lm = LookaheadModel(_line_minus_z())  # 闭合尾段在 s≈999.5,远离 s=100 测试区
    # 节点 s=100 对应 z=-100.0;L1=1.0m → (0, -101.0);L2=2.5m → (0, -102.5)
    for yaw in [0.0, 90.0, 135.0, 179.9, -179.9, 180.0]:
        feats, ok = lm.features([-0.3, -100.0], yaw)
        assert ok
        exp = []
        for dx, dz in [(0.0 - (-0.3), -101.0 - (-100.0)), (0.0 - (-0.3), -102.5 - (-100.0))]:
            phi = math.degrees(math.atan2(dx, dz))
            rel = wrap_deg(phi - yaw)
            exp.append(max(-2.0, min(2.0, rel / 30.0)))
        assert feats == pytest.approx(exp, abs=1e-6)

    # 车道中心直行 yaw=180(沿 -Z):两个前视特征均为 0
    feats_center, _ = lm.features([0.0, -100.0], 180.0)
    assert max(abs(x) for x in feats_center) < 1e-9

    # 航向 ±180° 环绕连续无跳变
    fa, _ = lm.features([0.0, -100.0], 179.9)
    fb, _ = lm.features([0.0, -100.0], -179.9)
    assert max(abs(a - b) for a, b in zip(fa, fb)) < 0.01


def test_polyline_validation():
    with pytest.raises(ValueError):
        to_polyline_xz([[0.0, 0.0, 0.0]] * 4)
    with pytest.raises(ValueError):
        to_polyline_xz([[0.0, 0.0, float(i)] for i in range(7)] + [[float("nan"), 0, 1]])


def test_state20_build_state_vector_prefix_and_contract():
    lm = LookaheadModel(_line_minus_z(1000, 0.5))
    info = {"pos": (0.0, 0.0, -100.0), "speed": 3.0, "cte": 2.0, "cte_unit": "m",
            "vel": (0.2, 0.0, 3.0), "gyro": (0, 0.5, 0), "accel": (0, 0, 1.0),
            "car": (0.0, 0.0, 135.0)}
    v16, d16 = build_state_vector(info, (0.1, 0.4), obs_layout="state16_v2")
    v20, d20 = build_state_vector(info, (0.1, 0.4), obs_layout="state20_v1", lookahead_model=lm)
    assert len(v16) == 16 and len(v20) == 20
    assert np.array_equal(v20[:16], v16)  # 前 16 维与 state16_v2 逐位相同
    assert not d16 and not d20
    assert v20[16] == pytest.approx(math.sin(math.radians(135.0)))
    assert v20[17] == pytest.approx(math.cos(math.radians(135.0)))
    assert abs(v20[18]) > 0.5 and abs(v20[19]) > 0.5  # 135° 朝向下前视点方位非零

    v_missing, d_missing = build_state_vector(info, (0.1, 0.4), obs_layout="state20_v1")
    assert "lookahead" in d_missing and v_missing[18] == 0.0 and v_missing[19] == 0.0

    c20 = PolicyContract(obs_layout="state20_v1", extra={"state_obs_dim": 20})
    env = DonkeyDriftEnv(sim_path="remote", contract=c20, lookahead_polyline=lm)
    try:
        assert env.obs_layout == "state20_v1" and env.observation_space.shape == (20,)
        assert "state_obs_dim" in env.contract.extra
    finally:
        env.close()

    with pytest.raises(ValueError, match="obs_layout"):
        DonkeyDriftEnv(sim_path="remote", obs_layout="state20_v1", contract=PolicyContract(
            obs_layout="state16_v2"))


# ---------------------------------------------------------------------------
# action_delay_steps 动作延迟队列
# ---------------------------------------------------------------------------

def test_action_delay_fifo_and_prev_action(monkeypatch):
    env = DonkeyDriftEnv(sim_path="remote", sync_mode=True, sync_time_step=0.05,
                         action_delay_steps=2, cte_limit=100.0)
    received = []
    info_base = {"cte": 0.0, "speed": 2.0, "vel": (0, 0, 2), "gyro": (0, 0, 0),
                 "accel": (0, 0, 0), "pos": (0, 0, 0)}

    def fake_sync(steer, throttle):
        received.append((steer, throttle))
        env._cam.info = dict(info_base)
        return 0.0, False, env._cam.info

    monkeypatch.setattr(env, "_step_sync_once", fake_sync)
    try:
        actions = [(1.0, 0.2), (0.0, 0.4), (-1.0, 0.8), (0.5, 0.9), (0.3, 0.3)]
        obs_list = []
        for a in actions:
            obs, *_ = env.step(np.array(a, dtype=np.float32))
            obs_list.append(obs)
        expected_received = [(0.0, 0.0), (0.0, 0.0), (1.0, 0.2), (0.0, 0.4), (-1.0, 0.8)]
        assert np.allclose(np.array(received), np.array(expected_received), atol=1e-6)
        # state obs [14],[15] = prev_action = 本帧实际下发执行的动作
        assert float(obs_list[2][14]) == pytest.approx(1.0, abs=1e-5)
        assert float(obs_list[3][14]) == pytest.approx(0.0, abs=1e-5)

        env._clear_action_delay()
        env._cam.info = dict(info_base)
        env.step(np.array([0.9, 0.9], dtype=np.float32))
        assert received[-1] == (0.0, 0.0)
    finally:
        env.close()


# ---------------------------------------------------------------------------
# ThreadedVecEnv 与 DummyVecEnv 语义等价 + PPO 兼容
# ---------------------------------------------------------------------------

class _CycleEnv(gym.Env):
    metadata = {}

    def __init__(self, seed: int, ep_len: int = 4):
        super().__init__()
        self.observation_space = gym.spaces.Box(-np.inf, np.inf, (4,), np.float32)
        self.action_space = gym.spaces.Box(-1, 1, (2,), np.float32)
        self.rng = np.random.default_rng(seed)
        self.ep_len = ep_len
        self.t = 0
        self.ep = 0

    def reset(self, *, seed=None, options=None):
        self.t = 0
        self.ep += 1
        return np.full(4, float(self.ep), np.float32) + self.rng.normal(0, 0.1, 4), {"ep": self.ep}

    def step(self, a):
        self.t += 1
        obs = np.full(4, self.t + self.ep * 10.0, np.float32) + float(a[0])
        if self.t >= self.ep_len:
            term = (self.ep % 2 == 1)
            trunc = not term
            return obs, 0.5, term, trunc, {"ep": self.ep}
        return obs, 0.5, False, False, {"ep": self.ep}


def test_threaded_vec_env_matches_dummy_exactly():
    from stable_baselines3.common.vec_env import DummyVecEnv
    fns1 = [lambda i=i: _CycleEnv(i, ep_len=3 + i) for i in range(4)]
    fns2 = [lambda i=i: _CycleEnv(i, ep_len=3 + i) for i in range(4)]
    dv = DummyVecEnv(fns1)
    tv = ThreadedVecEnv(fns2)
    try:
        o_d = dv.reset()
        o_t = tv.reset()
        assert np.allclose(o_d, o_t, atol=1e-7)
        rng = np.random.default_rng(123)
        for step in range(25):
            acts = rng.uniform(-1, 1, (4, 2)).astype(np.float32)
            od, rd, dd, id_ = dv.step(acts)
            ot, rt, dt, it = tv.step(acts)
            assert np.allclose(od, ot, atol=1e-7)
            assert np.allclose(rd, rt) and np.array_equal(dd, dt)
            for i in range(4):
                assert bool(id_[i]["TimeLimit.truncated"]) == bool(it[i]["TimeLimit.truncated"])
                if "terminal_observation" in id_[i]:
                    assert "terminal_observation" in it[i]
                    assert np.array_equal(id_[i]["terminal_observation"],
                                          it[i]["terminal_observation"])
                else:
                    assert "terminal_observation" not in it[i]
    finally:
        tv.close()
        dv.close()


def test_threaded_vec_env_works_with_ppo_learn():
    from stable_baselines3 import PPO
    tv = ThreadedVecEnv([lambda i=i: _CycleEnv(100 + i, ep_len=5) for i in range(2)])
    try:
        model = PPO("MlpPolicy", tv, n_steps=8, batch_size=16, n_epochs=2, device="cpu", verbose=0)
        model.learn(total_timesteps=64, reset_num_timesteps=True)
        assert model.num_timesteps >= 64
    finally:
        tv.close()


# ---------------------------------------------------------------------------
# rl_train 端口预检 / launch 失败清理 / LivenessMonitor 多 env
# ---------------------------------------------------------------------------

def test_ports_free_precheck_and_launch_failure_cleanup(monkeypatch):
    rt = _load_script("rl_train")
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    occupied_port = s.getsockname()[1]
    try:
        with pytest.raises(RuntimeError, match="已被占用"):
            rt._ports_free_or_raise([occupied_port])
    finally:
        s.close()

    launched = []
    stopped = []

    import time as _time

    def fake_launch(app, port=None, headless=True, log_path=None, wait_s=90, extra_args=None):
        if port == 20007:
            raise TimeoutError("sim 未监听")
        if port == 20004:
            _time.sleep(0.15)  # 慢于 0.1s:若清理用短超时跳过它,会漏停(孤儿 sim 回归)
        p = SimpleNamespace(pid=910000 + port, port=port)
        launched.append(p)
        return p

    monkeypatch.setattr(rt, "launch_sim", fake_launch)
    monkeypatch.setattr(rt, "stop_sim", lambda proc=None, port=None: stopped.append(proc))
    with pytest.raises(TimeoutError):
        rt.launch_sims_parallel("dummy.app", [20001, 20004, 20007], 2000, "test_cleanup")
    assert len(stopped) == 2 and len(launched) == 2
    assert {id(x) for x in stopped} == {id(x) for x in launched}
    assert all(st is not None for st in stopped)


def test_liveness_monitor_multi_env_counts_and_fps_scale(monkeypatch):
    rt = _load_script("rl_train")
    clock = {"t": 100.0}
    monkeypatch.setattr(rt.time, "time", lambda: clock["t"])
    envs = [SimpleNamespace(sim_connected=True) for _ in range(4)]
    mon = rt.LivenessMonitor(env_ref=lambda: envs, check_interval_s=5.0, num_envs=4,
                             no_episode_steps_limit=100)
    mon.feed(0, [False] * 4, [{} for _ in range(4)])
    for k in range(5):
        d = [False] * 4
        d[1] = True
        mon.feed((k + 1) * 1500, d, [{"reward_components": {"total": 1.0}}] * 4)
    assert len(mon._episode_rews) == 5
    assert mon._steps_since_ep[1] == 0 and mon._steps_since_ep[0] > 0
    clock["t"] += 5.0
    mon.feed(5 * 1500, [False] * 4, [{} for _ in range(4)])  # fps=1500 ∈ [30,8000] 不触发上限误报

    clock["t"] += 10.0
    with pytest.raises(RuntimeError, match="liveness"):
        mon.feed(5 * 1500 + 100, [False] * 4, [{} for _ in range(4)])


# ---------------------------------------------------------------------------
# bc_train 20 维导出 & rl_eval 契约预检(不拉 sim)
# ---------------------------------------------------------------------------

def test_bc_train_20dim_export_and_self_check(tmp_path):
    bt = _load_script("bc_train")
    c = PolicyContract(obs_layout="state20_v1", extra={"state_obs_dim": 20})
    model = bt.StateBC(obs_dim=20)
    zpath = bt.export_to_sb3_zip(model, "state", 20, str(tmp_path / "bc20"), contract=c)
    loaded_c = PolicyContract.read_from_model(zpath)
    assert loaded_c.obs_layout == "state20_v1" and loaded_c.extra["state_obs_dim"] == 20
    chk = bt.self_check(model, "state", 20, zpath, n=32, contract=c)
    assert chk["pass"] and chk["contract_match"]

    with pytest.raises(ValueError, match="obs_dim"):
        bt.export_to_sb3_zip(model, "state", 16, str(tmp_path / "bad"))


def test_rl_eval_rejects_contract_mismatch_before_sim_launch(tmp_path, monkeypatch):
    from stable_baselines3 import PPO
    reval = _load_script("rl_eval")

    class _D(gym.Env):
        metadata = {}

        def __init__(self):
            super().__init__()
            self.action_space = gym.spaces.Box(-1, 1, (2,), np.float32)
            self.observation_space = gym.spaces.Box(-np.inf, np.inf, (20,), np.float32)

        def reset(self, *, seed=None, options=None):
            return np.zeros(20, np.float32), {}

        def step(self, a):
            return np.zeros(20, np.float32), 0.0, False, False, {}

    ppo = PPO("MlpPolicy", _D(), device="cpu", n_steps=8, batch_size=4)
    zpath = str(tmp_path / "m20")
    ppo.save(zpath)
    PolicyContract(obs_layout="state20_v1", extra={"state_obs_dim": 20}).attach_to_sb3_zip(zpath)

    calls = {"launch": 0}

    def forbidden_launch(*a, **kw):
        calls["launch"] += 1
        raise AssertionError("契约预检失败前禁止拉起 sim")

    monkeypatch.setattr(reval, "launch_sim", forbidden_launch)
    with pytest.raises(ValueError, match="control_dt_s"):
        reval.evaluate(zpath, "dummy.app", 39999, 1, 50000, 100, 0.02, 1.0, "bad_dt")
    with pytest.raises(ValueError, match="obs_layout"):
        reval.evaluate(zpath, "dummy.app", 39999, 1, 50000, 100, 0.05, 1.0, "bad_layout",
                       obs_layout="state16_v2")
    assert calls["launch"] == 0
