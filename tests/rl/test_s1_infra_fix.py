"""M5 S1 基础设施修复单测:rl_train 异常退出码非 0 与 runner 失败重试不丢证据。"""
from __future__ import annotations

import importlib.util
import json
import os
from types import SimpleNamespace

import gymnasium as gym
import numpy as np
import pytest


def _load_script(name):
    path = os.path.join(os.path.dirname(__file__), "..", "..", "scripts", f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"_infra_test_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_rl_train_learn_failure_exits_with_code_2(tmp_path, monkeypatch):
    import stable_baselines3
    rt = _load_script("rl_train")
    monkeypatch.setattr(rt, "OUT_ROOT", str(tmp_path))

    class FakeEnv(gym.Env):
        metadata = {}

        def __init__(self, *a, **kw):
            super().__init__()
            self.observation_space = gym.spaces.Box(-np.inf, np.inf, (16,), np.float32)
            self.action_space = gym.spaces.Box(-1, 1, (2,), np.float32)
            self.sim_connected = True

        def reset(self, *, seed=None, options=None):
            return np.zeros(16, np.float32), {}

        def step(self, a):
            return np.zeros(16, np.float32), 0.0, False, True, {}

        def close(self):
            pass

    class FakePPO:
        def __init__(self, *a, **kw):
            self.num_timesteps = 0

        @classmethod
        def load(cls, *a, **kw):
            raise AssertionError("本测试不 resume")

        def learn(self, *a, **kw):
            raise ConnectionError("forced sim loss")

        def save(self, path):
            with open(path if str(path).endswith(".zip") else str(path) + ".zip", "wb") as f:
                f.write(b"PK")  # 占位非合法 zip 时 attach 会走 except 容错(不阻断退出码)

    fake_proc = SimpleNamespace(pid=424242)
    stopped = []
    monkeypatch.setattr(rt, "_ports_free_or_raise", lambda ports: None)
    monkeypatch.setattr(rt, "launch_sims_parallel", lambda *a, **kw: [fake_proc])
    monkeypatch.setattr(rt, "stop_sim", lambda proc=None, port=None: stopped.append(proc))
    monkeypatch.setattr(rt, "DonkeyDriftEnv", FakeEnv)
    monkeypatch.setattr(stable_baselines3, "PPO", FakePPO)
    monkeypatch.setattr(sys_mod := __import__("sys"), "argv", [
        "rl_train.py", "--steps", "16", "--skip-gate", "--eval-every", "0",
        "--run-name", "fake_exit_test", "--port", "39950",
    ])

    with pytest.raises(SystemExit) as ei:
        rt.main()
    assert ei.value.code == 2  # 旧 bug(try 内 return)不会抛 SystemExit,导致进程退出码=0
    assert fake_proc in stopped  # sim 仍按精确子进程 Popen 清理


def test_train_with_retry_succeeds_after_failures_and_preserves_dirs(tmp_path):
    runner = _load_script("rl_s1_run")
    monkeypatch_repo = str(tmp_path)
    # 把 runner 里 REPO_ROOT 指到 tmp_path,避免碰真实 outputs/rl_runs
    import donkeydrifter.rl.s1_protocol as proto  # noqa
    orig_repo = runner.REPO_ROOT
    runner.REPO_ROOT = monkeypatch_repo
    try:
        arm, seed = "B0", 8
        run_dir = os.path.join(monkeypatch_repo, "outputs", "rl_runs", f"s1_{arm}_s{seed}")
        os.makedirs(run_dir, exist_ok=True)
        with open(os.path.join(run_dir, "old_marker.txt"), "w") as f:
            f.write("prev_failed_evidence")

        state = {"calls": 0}
        sleeps = []

        def fake_run(cmd, log):
            state["calls"] += 1
            os.makedirs(run_dir, exist_ok=True)
            with open(os.path.join(run_dir, f"try_{state['calls']}.txt"), "w") as f:
                f.write("x")
            if state["calls"] < 3:
                raise RuntimeError(f"sim externally killed (try {state['calls']})")

        def fake_done(a, s):
            return state["calls"] >= 3

        runner._train_with_retry(arm, seed, str(tmp_path / "s1root"), str(tmp_path / "logs"),
                                 fake_run, fake_done, sleep_fn=sleeps.append, max_attempts=3)
        assert state["calls"] == 3 and sleeps == [15.0, 15.0]
        assert os.path.exists(os.path.join(run_dir, "try_3.txt"))
        # 旧目录与前两次失败目录均保留未删
        parents = [d for d in os.listdir(os.path.dirname(run_dir))
                   if d.startswith(f"s1_{arm}_s{seed}") and os.path.isdir(os.path.join(os.path.dirname(run_dir), d))]
        assert len(parents) == 4  # 1 个正式目录 + 3 个保留备份(初始旧目录 + 前 2 次失败目录)
        audit = [json.loads(l) for l in open(tmp_path / "s1root" / "train_attempts.jsonl")]
        assert [r["status"] for r in audit] == ["failed", "failed", "success"]
    finally:
        runner.REPO_ROOT = orig_repo


def test_train_with_retry_gives_up_after_max_attempts(tmp_path):
    runner = _load_script("rl_s1_run")
    orig_repo = runner.REPO_ROOT
    runner.REPO_ROOT = str(tmp_path)
    try:
        calls = {"n": 0}

        def always_fail(cmd, log):
            calls["n"] += 1
            raise RuntimeError("kill")

        with pytest.raises(RuntimeError, match="连续 3 次失败"):
            runner._train_with_retry("B1", 8, str(tmp_path / "r"), str(tmp_path / "l"),
                                     always_fail, lambda a, s: False,
                                     sleep_fn=lambda s: None, max_attempts=3)
        assert calls["n"] == 3
    finally:
        runner.REPO_ROOT = orig_repo
