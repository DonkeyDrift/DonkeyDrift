"""M5 S0 遥测单位/坐标系转换、仿真 dt、async 锁存修复与人驾基线打分单测(零 sim)。"""
from __future__ import annotations

import importlib.util
import json
import math
import os
import time
from types import SimpleNamespace

import numpy as np
import pytest

from donkeydrifter.rl.env import DonkeyDriftEnv, build_state_vector
from donkeydrifter.rl.rewards import RewardConfig, reward
from donkeydrifter.rl.units import (
    M_PER_W, W_PER_M, body_vel_to_world, cte_raw_to_m,
    lateral_m_to_sim_offset, slip_beta_deg_from_body_vel, wrap_deg,
)

_REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _load_script(name):
    path = os.path.join(_REPO, "scripts", f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"_test_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_scale_constants_exact():
    assert W_PER_M == 8.0 and M_PER_W == 0.125
    assert cte_raw_to_m(8.0) == 1.0
    assert lateral_m_to_sim_offset(1.0) == 8.0


def test_body_vel_to_world_matches_heading_course_identity():
    """对所有 yaw/局部速度组合:heading − atan2(vx_w,vz_w) == slip_beta == -atan2(vel_x,vel_z)。"""
    for yaw in [0.0, 90.0, 180.0, 270.0, -45.0, 179.2]:
        h = math.radians(yaw)
        # 局部 forward/right 对应的世界向量
        fx, fz = math.sin(h), math.cos(h)
        rx, rz = math.cos(h), -math.sin(h)
        for vx, vz in [(0.0, 5.0), (1.2, 4.0), (-2.0, 3.0), (3.0, 0.5)]:
            vx_w, vz_w = body_vel_to_world(vx, vz, yaw)
            # 向量分解核对:world vel = vx*R + vz*F
            assert vx_w == pytest.approx(vx * rx + vz * fx, abs=1e-9)
            assert vz_w == pytest.approx(vx * rz + vz * fz, abs=1e-9)
            course_w = math.degrees(math.atan2(vx_w, vz_w))
            beta_from_world = wrap_deg(yaw - course_w)
            beta_local = slip_beta_deg_from_body_vel(vx, vz)
            assert beta_local == pytest.approx(beta_from_world, abs=1e-9)
            beta_fn = slip_beta_deg_from_body_vel(vx, vz)
            info = {"speed": math.hypot(vx, vz) + 0.1, "vel": (vx, 0.0, vz)}
            from donkeydrifter.rl.rewards import compute_beta_deg
            assert compute_beta_deg(None, info) == pytest.approx(beta_fn, abs=1e-9)


def test_beta_independent_of_heading_and_reversing_handled():
    from donkeydrifter.rl.rewards import compute_beta_deg
    vals = []
    for yaw in [0.0, 45.0, 120.0, -90.0, 359.0]:
        info = {"speed": 3.0, "vel": (1.0, 0.0, 3.0), "car": (0.0, 0.0, yaw)}
        vals.append(compute_beta_deg(None, info, method="auto"))
    assert max(vals) - min(vals) < 1e-9  # 与航向解耦(旧公式随 yaw 大幅摆动)
    assert compute_beta_deg(None, {"speed": 0.05, "vel": (0, 0, 0.05)}) is None


def test_build_state_vector_raw_w_vs_marked_m_and_forward_vel():
    raw = {"cte": 16.0, "speed": 4.0, "forward_vel": -999.0,  # 坏 forward_vel 不被采信
           "vel": (0.5, 0.0, 3.6), "gyro": (0.0, 1.0, 0.0), "accel": (0, 0, 0),
           "pos": (5.0, 0.0, 10.0)}
    marked = dict(raw, cte=2.0, cte_unit="m")  # 16 W / 8 = 2 M
    v_raw, d1 = build_state_vector(raw, (0.1, 0.2))
    v_m, d2 = build_state_vector(marked, (0.1, 0.2))
    assert not d1 and not d2
    assert np.allclose(v_raw, v_m)
    assert v_raw[0] == pytest.approx(1.0)       # 2 M / 2
    assert v_raw[2] == pytest.approx(0.36)      # vel_z(3.6 M/s) / 10,而非 -999
    assert v_raw[7] == pytest.approx(0.5)       # gyro_y 1.0 rad/s / 2.0(rad/s 尺度)


def test_env_step_dt_s_is_sim_dt_not_wall_time(monkeypatch):
    env = DonkeyDriftEnv(sim_path="remote", sync_mode=True, sync_time_step=0.05,
                         frame_skip=1, cte_limit=100.0)
    info = {"cte": 0.0, "speed": 1.0, "vel": (0, 0, 1), "gyro": (0, 0, 0),
            "accel": (0, 0, 0), "pos": (0, 0, 0)}
    monkeypatch.setattr(env, "_step_sync_once",
                        lambda s, t: (time.sleep(0.01) or (0.0, False, info)))
    env._cam.info = dict(info)
    out = env.step(np.array([0.0, 0.1]))[-1]
    assert out["dt_s"] == pytest.approx(0.05)
    assert out["sim_dt_s"] == pytest.approx(0.05)
    assert out["rl/step_elapsed_s"] >= 0.01  # 墙钟另存,不被塞进 dt_s
    # frame_skip=2 → 策略步物理跨度 0.1s
    env.frame_skip = 2
    env._cam.info = dict(info)
    out2 = env.step(np.array([0.0, 0.1]))[-1]
    assert out2["dt_s"] == pytest.approx(0.10)


def test_async_reset_clears_latched_game_over_without_touching_image(monkeypatch):
    """viewer.over 锁存后,env.reset(async) 清锁存且不改动 image/time_received。"""
    env = DonkeyDriftEnv(sim_path="remote", sync_mode=False, connect_timeout_s=0.2)
    sentinel_img = object()
    handler = SimpleNamespace(
        over=True, hit="wall", missed_checkpoint=True, dq=False, flipped=True,
        stuck_time=3.0, steps_since_reset=200, _np_window=[1], _np_last_pos=(1, 2),
        image_array=sentinel_img, time_received=12345.0,
    )
    fake_env = SimpleNamespace(unwrapped=SimpleNamespace(
        viewer=SimpleNamespace(handler=handler)))
    monkeypatch.setattr(env._cam, "_raw_env", lambda: fake_env.unwrapped, raising=False)
    env._cam.env = fake_env
    env._cam.info = {"pos": (0.0, 0.0, 0.0), "cte": 0.0}

    monkeypatch.setattr(env, "_wait_connected", lambda t: None)
    monkeypatch.setattr(env, "_send_sim_message", lambda m: True)
    monkeypatch.setattr(env, "_wait_new_frame", lambda tok, t: True)
    monkeypatch.setattr(env, "_wait_pose_jump", lambda p, timeout_s: True)
    monkeypatch.setattr(env, "_apply_cte_anchor", lambda info: None)
    monkeypatch.setattr(env, "_build_info", lambda: dict(env._cam.info))
    monkeypatch.setattr(env, "_build_obs", lambda: (np.zeros(16, np.float32), []))
    monkeypatch.setattr(env, "_frame_token", lambda: ("fid", 1))

    try:
        env.reset(options={"spawn_cfg": {"node_index": 1}})
    finally:
        env.close()
    assert handler.over is False and handler.hit == "none"
    assert handler.stuck_time == 0.0 and handler.steps_since_reset == 0
    assert handler.image_array is sentinel_img  # 未注入黑帧
    assert handler.time_received == 12345.0     # 未重置时钟


def _make_human_rows():
    from donkeydrifter.rl.rewards import reward as _r
    base = {"pos": [0.0, 0.0, 0.0], "speed": 2.0, "cte": 0.1, "cte_unit": "m",
            "vel": [0.0, 0.0, 2.0], "gyro": [0.0, 0.0, 0.0], "accel": [0, 0, 0],
            "car": [0.0, 0.0, 0.0], "active_node": 1, "total_nodes": 100,
            "terminated": False, "truncated": False}
    rc = RewardConfig(w_done=1.0)
    rows = []
    # 与 DecomposedRewardWrapper 一致:每局 reset 后首帧 prev=None
    prev = None
    for k in range(4):
        r = dict(base, ep=0, step_in_ep=k + 1, active_node=1 + k,
                 terminated=(k == 3),
                 end_reason="terminated" if k == 3 else None)
        r["action"] = [0.0, 0.5]
        r["reward"] = _r(prev, r, r["action"], rc)[0]
        rows.append(r)
        prev = r
    prev = None
    for k in range(2):
        r = dict(base, ep=1, step_in_ep=k + 1, active_node=10 + k,
                 truncated=(k == 1),
                 end_reason="step_budget" if k == 1 else None)
        r["action"] = [0.0, 0.5]
        r["reward"] = _r(prev, r, r["action"], rc)[0]
        rows.append(r)
        prev = r
    rows.append(dict(base, ep=2, step_in_ep=1, end_reason=None, action=[0.0, 0.5]))
    return rows


def test_human_eval_scorer_end_to_end_offline(tmp_path):
    mod = _load_script("rl_eval_human")
    d = tmp_path / "human"
    d.mkdir()
    rows = _make_human_rows()
    with open(d / "eval_frames.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    res = mod.score(str(d), label="t")
    s = res["summary"]
    assert s["episodes"] == 2 and s["incomplete_episodes_excluded"] == 1
    assert s["terminated_rate"] == pytest.approx(0.5)
    assert s["offtrack_rate"] == pytest.approx(0.0)
    assert s["cte_unit"] == "m"
    assert res["reward_replay_max_abs_diff"] < 1e-6
    # ep0 包含撞墙 -1.0 罚,重算后 ep_rew 与手算一致
    ep0 = res["episodes_detail"][0]
    assert ep0["end_reason"] == "terminated" and ep0["ep_len"] == 4
    assert ep0["components"]["done"] == pytest.approx(-1.0)


def test_human_eval_scorer_geom_progress_replay_exact(tmp_path):
    from donkeydrifter.rl.rewards import reward as _r
    mod = _load_script("rl_eval_human")
    d = tmp_path / "human_geom"
    d.mkdir()
    rc = RewardConfig(w_done=1.0, w_progress=4.0, cte_deadband_m=0.25, cte_huber_delta_m=0.25)
    reset_info = {"pos": [0.0, 0.0, 0.0], "speed": 0.0, "cte": 0.0,
                  "active_node": 0, "total_nodes": 250}
    prev = dict(reset_info)
    rows = []
    for k in range(5):
        r = {"ep": 0, "step_in_ep": k + 1, "pos": [0.0, 0.0, 0.2 * (k + 1)], "speed": 3.0,
             "cte": 0.1, "cte_unit": "m", "vel": [0.0, 0.0, 3.0], "gyro": [0, 0, 0],
             "accel": [0, 0, 0], "car": [0.0, 0.0, 0.0], "active_node": k, "total_nodes": 250,
             "rl/progress_delta_s_m": 0.2, "reset_info": (reset_info if k == 0 else None),
             "action": [0.0, 0.5], "terminated": False,
             "truncated": (k == 4), "end_reason": ("step_budget" if k == 4 else None)}
        r["reward"] = _r(prev, r, r["action"], rc)[0]
        rows.append(r)
        prev = dict(r)
    with open(d / "eval_frames.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    with open(d / "meta.json", "w", encoding="utf-8") as f:
        json.dump({"reward_cfg": {k: getattr(rc, k) for k in rc.__dataclass_fields__},
                   "cte_limit_m": 1.0, "max_steps": 2000, "anchor": "geom.json"}, f)
    res = mod.score(str(d), label="geom_human")
    assert res["reward_replay_max_abs_diff"] < 1e-9
    expected_progress = 5 * 4.0 * 0.2
    assert res["episodes_detail"][0]["components"]["progress"] == pytest.approx(expected_progress)


def test_human_eval_scorer_rejects_legacy_unmarked_cte(tmp_path):
    mod = _load_script("rl_eval_human")
    d = tmp_path / "legacy"
    d.mkdir()
    with open(d / "eval_frames.jsonl", "w", encoding="utf-8") as f:
        f.write(json.dumps({"ep": 0, "cte": 3.2}) + "\n")
    with pytest.raises(ValueError, match="cte_unit"):
        mod.score(str(d))


def test_human_eval_scorer_missing_file_message(tmp_path):
    mod = _load_script("rl_eval_human")
    with pytest.raises(FileNotFoundError, match="eval_frames.jsonl"):
        mod.score(str(tmp_path))
