"""S1 v2 几何 cte(TrackGeometry)/ geom 锚 / geom 弧长进度 / 契约一致性单测(零 sim)。"""
from __future__ import annotations

import importlib.util
import math
import os

import numpy as np
import pytest

from donkeydrifter.rl.contract import PolicyContract
from donkeydrifter.rl.env import DonkeyDriftEnv
from donkeydrifter.rl.geom_cte import (
    GEOM_CTE_MODE, SIM_CTE_MODE, TrackGeometry, load_any_cte_anchor, project_sequence,
)
from donkeydrifter.rl.rewards import RewardConfig, reward


def _straight_plus_z(n=200, step=0.5):
    """非重叠矩形闭合环:左侧直边 x=0, z=0..100 沿 +Z 前进(right=(+1,0)=+X),
    右边 x=50 回程,首尾封闭不自重叠。"""
    pts = []
    z = 0.0
    while z < 100.0 - 1e-9:
        pts.append([0.0, 0.0, z])
        z += step
    # 上边 (0,100) → (50,100)
    for k in range(50):
        pts.append([float(k), 0.0, 100.0])
    # 右边 (50,100) → (50,0)
    for k in range(200):
        pts.append([50.0, 0.0, 100.0 - k * step])
    # 下边 (50,0) → (0,0)
    for k in range(50):
        pts.append([50.0 - float(k), 0.0, 0.0])
    return pts


def test_track_geometry_sign_distance_and_hint_tracking():
    g = TrackGeometry(_straight_plus_z())
    # 左侧直边 x=0, z 从 10 起测试(远离首尾闭合段);点在 x=+0.4(右方)→ cte_geom 为 +0.4
    si, ct, s, dp = g.project([0.4, 10.0], hint_seg=None)
    assert ct == pytest.approx(0.4, abs=1e-6) and dp == pytest.approx(0.4, abs=1e-6)
    # 点在 x=-0.25 → -0.25
    _, ct2, _, _ = g.project([-0.25, 10.0], hint_seg=si)
    assert ct2 == pytest.approx(-0.25, abs=1e-6)

    # 模拟高速每步跨 2 节点(步长 1.0 m > 间距 0.5 m):hint 连续窗口必须紧跟真实位置不滞后
    prev_s = s
    pos_x = 0.3
    for k in range(1, 20):
        pz = 10.0 + 1.0 * k
        si2, ct_k, s2, _ = g.project([pos_x, pz], hint_seg=si)
        assert abs(ct_k - 0.3) < 1e-6
        ds = g.arc_delta(prev_s, s2)
        assert ds == pytest.approx(1.0, abs=1e-6)  # 弧长增量真实为 1.0m/步(不被节点差分限流)
        prev_s = s2
        si = si2


def test_track_geometry_arc_delta_wraps_ring():
    # 闭合圆环总长 L,跨越首尾 0 处差值应为小正/负值而非 L
    ang = np.linspace(0, 2 * np.pi, 200, endpoint=False)
    cl = [[50.0 * math.sin(a), 0.0, 50.0 * math.cos(a)] for a in ang]
    g = TrackGeometry(cl)
    L = g.total_len
    assert g.arc_delta(L - 0.05, 0.07) == pytest.approx(0.12, abs=1e-6)
    assert g.arc_delta(0.05, L - 0.07) == pytest.approx(-0.12, abs=1e-6)


def test_project_sequence_matches_online_env_step_by_step(monkeypatch):
    poly = [[float(i) * 0.3, 0.0, math.sin(i * 0.1) * 5.0] for i in range(250)]
    anchor = load_any_cte_anchor(os.path.join(
        os.path.dirname(__file__), "..", "..", "docs", "arch", "rl-m5-s1r-geom-driveline.json")) \
        if os.path.exists(os.path.join(
            os.path.dirname(__file__), "..", "..", "docs", "arch", "rl-m5-s1r-geom-driveline.json")) else None
    # 用简单偏移 0.1 构造自包含 line 锚避免依赖外部文件
    offsets = [0.1 * math.sin(i * 0.2) for i in range(250)]
    anchor = {"cte_mode": GEOM_CTE_MODE, "mode": "line", "offsets": offsets, "n_segments": 250,
              "format_version": 3}

    # 在线 env(不连 sim,直接喂合成 info 调 _apply_cte_anchor)
    c_geom = PolicyContract(control_dt_s=0.05, obs_layout="state16_v2",
                            extra={"state_obs_dim": 16, "cte_mode": "geom"})
    env = DonkeyDriftEnv(sim_path="remote", cte_mode="geom", lookahead_polyline=poly,
                         cte_anchor=anchor, contract=c_geom, cte_limit=10.0)
    try:
        online_vals = []
        pos_arr = []
        for k in range(60):
            pz = k * 0.27
            px = 0.2 * math.sin(k * 0.3)
            pos = (px, 0.5, pz)
            pos_arr.append((px, pz))
            info = {"pos": pos, "cte": 999.0}  # sim 给个无关大 cte,geom 模式不应采信
            env._apply_cte_anchor(info)
            online_vals.append(info["cte"])
            assert abs(info["cte_sim_m"] - 999.0 / 8.0) < 1e-9  # 原始 sim 值留档备查
        # 幂等:同一 dict 重复调不重复推进弧长
        before_delta = info.get("rl/progress_delta_s_m")
        env._apply_cte_anchor(info)
        assert info["rl/progress_delta_s_m"] == before_delta

        geom = TrackGeometry(poly)
        segs, cts, arcs = project_sequence(geom, np.array(pos_arr), None)
        expected = [cts[i] - offsets[int(segs[i])] for i in range(len(pos_arr))]
        assert np.allclose(online_vals, expected, atol=1e-9)
    finally:
        env.close()


def test_env_geom_contract_cte_mode_mismatch_rejected():
    poly = _straight_plus_z()
    with pytest.raises(ValueError, match="cte_mode"):
        DonkeyDriftEnv(sim_path="remote", cte_mode="geom", lookahead_polyline=poly,
                       contract=PolicyContract(obs_layout="state16_v2",
                                               extra={"state_obs_dim": 16, "cte_mode": "sim"}))
    # cte_mode=geom 缺中心线时构造前 fail-fast
    with pytest.raises(ValueError, match="lookahead_polyline"):
        DonkeyDriftEnv(sim_path="remote", cte_mode="geom")


def test_reward_geom_arc_progress_and_speed_floor():
    cfg = RewardConfig(w_done=1.0, w_progress=4.0, cte_deadband_m=0.25, cte_huber_delta_m=0.25)
    prev = {"speed": 3.0}
    cur = {"speed": 3.0, "cte": 0.0, "rl/progress_delta_s_m": 0.25}
    _, comps = reward(prev, cur, cfg=cfg)
    assert comps["progress_method"] == "geom_arc"
    assert comps["progress"] == pytest.approx(4.0 * 0.25)

    # 低于速度门 progress=0(即使弧长增量为正)
    cur_slow = dict(cur, speed=0.1)
    _, c2 = reward(prev, cur_slow, cfg=cfg)
    assert c2["progress"] == 0.0 and c2["progress_method"] == "none"

    # 倒车负弧长为负进度
    cur_rev = dict(cur)
    cur_rev["rl/progress_delta_s_m"] = -0.2
    _, c3 = reward(prev, cur_rev, cfg=cfg)
    assert c3["progress"] == pytest.approx(-0.8)


def test_bc_geom_dataset_builder_uses_same_env_cte(tmp_path):
    # 小规模合成数据集(不依赖外部大文件)
    from donkeydrifter.rl.bc_data import EpisodeBuffer, write_episode_npz, load_dataset
    spec = importlib.util.spec_from_file_location(
        "_bcbuild_mod", os.path.join(os.path.dirname(__file__), "..", "..",
                                     "scripts", "bc_build_state_v2_data.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    poly_path = tmp_path / "poly.json"
    poly = [[float(i) * 0.5, 0.0, float(i) * 0.5] for i in range(250)]
    import json
    poly_path.write_text(json.dumps({"positions": poly}), encoding="utf-8")
    offsets = [0.05 * math.sin(i * 0.1) for i in range(250)]
    anchor_path = tmp_path / "ganchor.json"
    anchor_path.write_text(json.dumps({
        "format_version": 3, "cte_mode": "geom", "mode": "line", "n_segments": 250,
        "offsets": offsets}), encoding="utf-8")

    src_dir = tmp_path / "src"
    src_dir.mkdir()
    buf = EpisodeBuffer(0)
    rng = np.random.default_rng(3)
    for i in range(80):
        tele = {"pos": (i * 0.05, 0.5, i * 0.05), "speed": 2.0, "cte": 1.0,
                "vel": (0.1, 0, 2.0), "gyro": (0, 0.2, 0), "accel": (0, 0, 0.1),
                "car": (0, 0, 45.0), "active_node": i, "total_nodes": 250}
        buf.add(rng.integers(0, 255, (120, 160, 3), dtype=np.uint8),
                np.zeros(16, np.float32), (0.2, 0.5, 0.0), tele, i, i * 0.05)
    write_episode_npz(str(src_dir), buf)

    out_dir = tmp_path / "out"
    mod.build_dataset(str(src_dir), str(out_dir), "state16_v2", str(anchor_path),
                      str(poly_path), cte_mode="geom")
    ds_out = load_dataset(str(out_dir))
    st = ds_out["state"]
    assert st.shape == (80, 16)
    # cte_geom 应在 ±0.1 以内(state[0]*2 = 锚定 cte M,误差应远小于 sim 给的假 cte=1 W)
    assert np.max(np.abs(st[:, 0] * 2.0)) < 0.5
