"""M5 S1 v2 协议纯函数与 rl_train target_kl 接线单测。"""
from __future__ import annotations

import importlib.util
import json
import os
from types import SimpleNamespace

import gymnasium as gym
import numpy as np
import pytest

from donkeydrifter.rl.s1_v2_protocol import (
    ABS_TERMINATED_MEAN_MAX, PRELOCKED_BC_SHA256, PREREG_VERSION,
    compute_v2_verdict, find_v2_candidates, select_best_eval_gate_snapshot,
    select_v2_validation_candidate,
)


def _cell(r, off=0.0, sb=1.0, term=0.0):
    return {"mean_ep_rew": r, "offtrack_rate": off, "step_budget_rate": sb,
            "terminated_rate": term, "episodes": 24, "mean_ep_len": 2000}


def test_prelocked_bc_sha_constants_format():
    assert PREREG_VERSION == "m5-s1-prereg-v2"
    for arm in ("B0", "B1"):
        assert len(PRELOCKED_BC_SHA256[arm]) == 64
        # 若本机文件在,SHA256 必须与预注册值一致(锁定后不许变)
        import hashlib
        p = os.path.join(os.path.dirname(__file__), "..", "..",
                         "outputs", "s1_v2_bc", arm, "bc.zip")
        if os.path.exists(p):
            h = hashlib.sha256(open(p, "rb").read()).hexdigest()
            assert h == PRELOCKED_BC_SHA256[arm]


def test_best_eval_gate_snapshot_deterministic():
    hist = [
        {"steps": 20000, "mean_rew": 2010.0, "snapshot": "snap_20000"},
        {"steps": 40000, "mean_rew": 2010.0, "snapshot": "snap_40000"},  # 同分取更早 steps
        {"steps": 60000, "mean_rew": 900.0, "snapshot": None},
    ]
    best = select_best_eval_gate_snapshot(hist)
    assert best["snapshot"] == "snap_20000"
    assert select_best_eval_gate_snapshot([]) is None
    assert select_best_eval_gate_snapshot([{"steps": 1, "mean_rew": 5, "snapshot": None}]) is None


def test_two_tier_selection_prefers_passing_gate_over_high_rew_crasher():
    cands = [
        {"mean_ep_rew": 2500.0, "step_budget_rate": 0.2, "offtrack_rate": 0.0, "terminated_rate": 0.8,
         "ckpt_step": 100000, "name": "high_rew_crasher"},
        {"mean_ep_rew": 1950.0, "step_budget_rate": 0.95, "offtrack_rate": 0.02, "terminated_rate": 0.03,
         "ckpt_step": 50000, "name": "clean_teacher"},
        {"mean_ep_rew": 1900.0, "step_budget_rate": 0.90, "offtrack_rate": 0.05, "terminated_rate": 0.05,
         "ckpt_step": 25000, "name": "clean_teacher_lower_rew"},
    ]
    assert select_v2_validation_candidate(cands)["name"] == "clean_teacher"


def test_v2_verdict_gates_include_terminated_and_nondenerate_delay():
    ho = {"B0": {}, "B1": {}}
    for s in (7, 8, 9):
        # B0 撞墙率 0.30 超新门 0.20(offtrack/step_budget 都达标也不行)
        ho["B0"][s] = {0: _cell(1800, off=0.0, sb=0.95, term=0.30),
                       1: _cell(1600, term=0.2), 2: _cell(1500, term=0.2)}
        # B1 全优,且 d=1 保留率 0.92 ≥0.8、d=2 保留率 0.70 <0.8 → 建议 max_d=1
        ho["B1"][s] = {0: _cell(2000, off=0.0, sb=1.0, term=0.0),
                       1: _cell(1840, off=0.02, sb=0.95, term=0.02),
                       2: _cell(1400, off=0.15, sb=0.8, term=0.05)}
    v = compute_v2_verdict(ho)
    assert ABS_TERMINATED_MEAN_MAX == 0.20
    assert v["abs_gates"]["B0"]["pass"] is False and v["abs_gates"]["B0"]["mean_terminated_rate"] == 0.30
    assert v["abs_gates"]["B1"]["pass"] is True
    assert v["selected_teacher_arm"] == "B1" and v["s1_teacher_gate_pass"] is True
    assert v["delay_sensitivity"]["B1"]["s3_suggested_max_action_delay_steps"] == 1
    # 验证零基线退化修复:若 d=0 mean_rew<=0 且 step_budget=0 → 建议 0,不会白给 2
    ho2 = {"B0": {}, "B1": {}}
    for s in (7, 8, 9):
        ho2["B0"][s] = {d: _cell(0.0, off=0.2, sb=0.0, term=0.8) for d in (0, 1, 2)}
        ho2["B1"][s] = {0: _cell(1000), 1: _cell(900), 2: _cell(850)}
    v2 = compute_v2_verdict(ho2)
    assert v2["delay_sensitivity"]["B0"]["s3_suggested_max_action_delay_steps"] == 0


def test_find_v2_candidates_covers_early_ckpts_and_best_gate(tmp_path):
    run_dir = tmp_path / "run"
    (run_dir / "ckpt").mkdir(parents=True)
    for st in (25000, 50000, 75000, 100000, 150000, 200000, 300000):
        (run_dir / "ckpt" / f"ppo_{st}_steps.zip").write_bytes(b"z")
    (run_dir / "final_model.zip").write_bytes(b"z")
    (run_dir / "train_meta.json").write_text('{"total_timesteps": 301056}', encoding="utf-8")
    (run_dir / "snap_40000").mkdir()
    (run_dir / "snap_40000" / "model.zip").write_bytes(b"z")
    (run_dir / "eval_gate.json").write_text(json.dumps([
        {"steps": 40000, "mean_rew": 2019.1, "snapshot": "snap_40000"},
        {"steps": 60000, "mean_rew": 1052.6, "snapshot": None},
    ]), encoding="utf-8")
    cands = find_v2_candidates(str(run_dir))
    srcs = {c["source"] for c in cands}
    assert "ckpt_near_25000" in srcs and "ckpt_near_50000" in srcs
    assert "ckpt_near_100000" in srcs and "eval_gate_best_mean_rew" in srcs
    c75 = [c for c in cands if c["source"] == "ckpt_near_75000"][0]
    assert c75["ckpt_step"] == 75000
    assert len(cands) == 9  # 7 目标 ckpt + final_model + best gate snap(final_model 与 ckpt 路径不同)


def test_rl_train_target_kl_passed_to_ppo(tmp_path, monkeypatch):
    import stable_baselines3
    spec = importlib.util.spec_from_file_location(
        "rt_tkl", os.path.join(os.path.dirname(__file__), "..", "..", "scripts", "rl_train.py"))
    rt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rt)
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

    captured = {}

    class FakePPO:
        def __init__(self, *a, **kw):
            captured["init_kw"] = kw
            self.num_timesteps = 0
            self.target_kl = kw.get("target_kl")
        def learn(self, *a, **kw):
            raise RuntimeError("stop after init")
        def save(self, p):
            with open(str(p) + ".zip", "wb") as f:
                f.write(b"PK")

    monkeypatch.setattr(rt, "_ports_free_or_raise", lambda ports: None)
    monkeypatch.setattr(rt, "launch_sims_parallel", lambda *a, **kw: [SimpleNamespace(pid=123456)])
    monkeypatch.setattr(rt, "stop_sim", lambda proc=None, port=None: None)
    monkeypatch.setattr(rt, "DonkeyDriftEnv", FakeEnv)
    monkeypatch.setattr(stable_baselines3, "PPO", FakePPO)
    monkeypatch.setattr(__import__("sys"), "argv", [
        "rl_train.py", "--steps", "16", "--skip-gate", "--eval-every", "0", "--target-kl", "0.05",
        "--run-name", "tkl_test", "--port", "39960", "--cte-mode", "geom",
        "--cte-anchor", os.path.join(os.path.dirname(__file__), "..", "..",
                                     "docs", "arch", "rl-m5-s1r-geom-driveline.json"),
    ])
    with pytest.raises(SystemExit) as ei:
        rt.main()
    assert ei.value.code == 2  # learn 抛异常 → SystemExit(2)
    assert captured["init_kw"].get("target_kl") == 0.05


def test_v2_runner_cmds_match_prereg_constants_and_precheck():
    spec = importlib.util.spec_from_file_location(
        "v2runner_test_mod", os.path.join(os.path.dirname(__file__), "..", "..", "scripts", "rl_s1_v2_run.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    rep = m.stage_precheck()
    assert rep["B0"]["sha256"] == PRELOCKED_BC_SHA256["B0"]
    assert rep["B1"]["sha256"] == PRELOCKED_BC_SHA256["B1"]

    from donkeydrifter.rl.s1_v2_protocol import (
        W_PROGRESS, CTE_LIMIT_M, MAX_CTE_W, TARGET_KL, CTEB_DEADBAND_M, CTEB_HUBER_M, CURR_LATERAL_M,
    )
    tc = m.build_train_cmd_v2("B1", 7, 11000)
    kv = {tc[i]: tc[i + 1] for i in range(2, len(tc) - 1, 2)}
    assert float(kv["--target-kl"]) == TARGET_KL
    assert kv["--cte-mode"] == "geom"
    assert float(kv["--cte-limit"]) == CTE_LIMIT_M
    assert float(kv["--max-cte-w"]) == MAX_CTE_W
    assert float(kv["--w-progress"]) == W_PROGRESS
    assert float(kv["--cte-deadband-m"]) == CTEB_DEADBAND_M
    assert float(kv["--curriculum-lateral"]) == CURR_LATERAL_M
    assert kv["--cte-anchor"].endswith("rl-m5-s1r-geom-driveline.json")
    assert kv["--run-name"] == "s1v2_B1_s7"  # 与 v1 run_name 严格隔离

    ec = m.build_eval_cmd_v2("m.zip", "t", "/tmp/x", 13000, 50000, 12, 2)
    ekv = {ec[i]: ec[i + 1] for i in range(2, len(ec) - 1, 2)}
    assert float(ekv["--w-progress"]) == W_PROGRESS
    assert float(ekv["--max-cte-w"]) == MAX_CTE_W
    assert ekv["--action-delay-steps"] == "2"
    assert "--cte-mode" not in ekv and "--obs-layout" not in ekv  # 自动从模型契约继承
