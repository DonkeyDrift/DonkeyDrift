"""M5 S1 预注册协议纯函数与编排器参数一致性单测(锁定预注册规则,防事后移动)。"""
from __future__ import annotations

import importlib.util
import os

import pytest

from donkeydrifter.rl.s1_protocol import (
    ARMS, BUDGET_STEPS, CTEB_DEADBAND_M, CTEB_HUBER_M, CTE_LIMIT_M, CURR_HEADING_DEG,
    CURR_LATERAL_M, MAX_CTE_W, MAX_EPISODE_STEPS, compute_verdict,
    select_validation_candidate, summarize_episodes,
)

_REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _load_runner():
    path = os.path.join(_REPO, "scripts", "rl_s1_run.py")
    spec = importlib.util.spec_from_file_location("_s1_runner_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ep(reward: float, end: str = "step_budget", length: int = 2000):
    return {"ep_rew": reward, "end_reason": end, "ep_len": length}


def _mk_cell(reward: float, off: float = 0.1, sb: float = 0.9):
    return {"mean_ep_rew": reward, "offtrack_rate": off, "step_budget_rate": sb,
            "episodes": 24, "mean_ep_len": 1800}


def test_summarize_episodes_counts_all_end_reasons():
    eps = [_ep(10), _ep(20), _ep(-5, "cte_limit", 100), _ep(-1, "terminated", 50)]
    s = summarize_episodes(eps)
    assert s["episodes"] == 4
    assert s["offtrack_rate"] == pytest.approx(0.25)
    assert s["terminated_rate"] == pytest.approx(0.25)
    assert s["step_budget_rate"] == pytest.approx(0.5)
    assert s["mean_ep_rew"] == pytest.approx(6.0)


def test_verdict_h1_and_selection():
    ho = {"B0": {}, "B1": {}}
    for s in (7, 8, 9):
        ho["B0"][s] = {0: _mk_cell(1000, 0.05, 0.95), 1: _mk_cell(900, 0.1, 0.85), 2: _mk_cell(700, 0.2, 0.7)}
        ho["B1"][s] = {0: _mk_cell(1200, 0.05, 0.95), 1: _mk_cell(1150, 0.05, 0.92), 2: _mk_cell(1050, 0.1, 0.88)}
    v = compute_verdict(ho)
    assert v["pair_verdict_code"] == "H1"
    assert v["selected_teacher_arm"] == "B1"
    assert v["s1_teacher_gate_pass"] is True
    assert v["teacher_layout_for_s2"] == "state20_v1"
    assert v["delay_sensitivity"]["B1"]["s3_suggested_max_action_delay_steps"] == 2


def test_verdict_both_fail_gate_blocks_distillation():
    ho = {"B0": {}, "B1": {}}
    for s in (7, 8, 9):
        ho["B0"][s] = {0: _mk_cell(500, 0.4, 0.3), 1: _mk_cell(400), 2: _mk_cell(300)}
        ho["B1"][s] = {0: _mk_cell(800, 0.2, 0.4), 1: _mk_cell(700), 2: _mk_cell(600)}
    v = compute_verdict(ho)
    assert v["s1_teacher_gate_pass"] is False
    assert v["selected_teacher_arm"] is None and v["teacher_layout_for_s2"] is None


def test_verdict_h2_or_partial_pass_rules():
    ho = {"B0": {}, "B1": {}}
    # B1 显著差(H2)但两臂绝对门都过 → 选 B0
    for s in (7, 8, 9):
        ho["B0"][s] = {0: _mk_cell(1500, 0.05, 0.95), 1: _mk_cell(1200), 2: _mk_cell(1000)}
        ho["B1"][s] = {0: _mk_cell(1200, 0.05, 0.95), 1: _mk_cell(1000), 2: _mk_cell(800)}
    v = compute_verdict(ho)
    assert v["pair_verdict_code"] == "H2" and v["selected_teacher_arm"] == "B0"
    # 仅 B1 过绝对门 → 选 B1
    ho2 = {"B0": {}, "B1": {}}
    for s in (7, 8, 9):
        ho2["B0"][s] = {0: _mk_cell(1500, 0.5, 0.2), 1: _mk_cell(1000), 2: _mk_cell(500)}
        ho2["B1"][s] = {0: _mk_cell(800, 0.05, 0.95), 1: _mk_cell(700), 2: _mk_cell(600)}
    v2 = compute_verdict(ho2)
    assert v2["pair_verdict_code"] == "H2" and v2["selected_teacher_arm"] == "B1"


def test_select_validation_candidate_tiebreak():
    cands = [
        {"mean_ep_rew": 100.0, "step_budget_rate": 0.5, "offtrack_rate": 0.2, "ckpt_step": 300000, "name": "a"},
        {"mean_ep_rew": 120.0, "step_budget_rate": 0.4, "offtrack_rate": 0.4, "ckpt_step": 150000, "name": "b"},
        {"mean_ep_rew": 120.0, "step_budget_rate": 0.8, "offtrack_rate": 0.1, "ckpt_step": 250000, "name": "c"},
    ]
    assert select_validation_candidate(cands)["name"] == "c"


def test_runner_commands_match_prereg_constants():
    r = _load_runner()
    tc = r.build_train_cmd("B1", 8, 11100)
    # 把 flag → value 映射出来逐项核对
    kv = {tc[i]: tc[i + 1] for i in range(2, len(tc) - 1, 2)}
    assert kv["--steps"] == str(BUDGET_STEPS)
    assert kv["--obs-layout"] == ARMS["B1"]
    assert kv["--seed"] == "8"
    assert float(kv["--cte-limit"]) == CTE_LIMIT_M
    assert float(kv["--max-cte-w"]) == MAX_CTE_W
    assert float(kv["--cte-deadband-m"]) == CTEB_DEADBAND_M
    assert float(kv["--cte-huber-delta-m"]) == CTEB_HUBER_M
    assert float(kv["--curriculum-lateral"]) == CURR_LATERAL_M
    assert float(kv["--curriculum-heading"]) == CURR_HEADING_DEG
    assert int(kv["--max-episode-steps"]) == MAX_EPISODE_STEPS

    ec = r.build_eval_cmd("m.zip", "tagx", "/tmp/out", 13100, 50000, 12, 2)
    ekv = {ec[i]: ec[i + 1] for i in range(2, len(ec) - 1, 2)}
    assert ekv["--spawn-seed-base"] == "50000" and ekv["--action-delay-steps"] == "2"
    assert float(ekv["--cte-limit"]) == CTE_LIMIT_M


def test_find_candidates_selection_set(tmp_path):
    r = _load_runner()
    run_dir = tmp_path / "run"
    (run_dir / "ckpt").mkdir(parents=True)
    for st in (25000, 150000, 275000, 300000):
        (run_dir / "ckpt" / f"ppo_{st}_steps.zip").write_bytes(b"z")
    (run_dir / "final_model.zip").write_bytes(b"z")
    (run_dir / "train_meta.json").write_text('{"new_steps": 300000}', encoding="utf-8")
    cands = r.find_candidates(str(run_dir))
    sources = {c["source"] for c in cands}
    assert "final_model" in sources and "ckpt_near_150000" in sources and "ckpt_near_250000" in sources
    # 最近 250k 的应是 275k
    c250 = [c for c in cands if c["source"] == "ckpt_near_250000"][0]
    assert c250["ckpt_step"] == 275000
