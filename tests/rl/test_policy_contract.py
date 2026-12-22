"""M5 S0 策略契约(PolicyContract)与 config/env/导出模型一致性单测(零 sim)。"""
from __future__ import annotations

import importlib.util
import json
import os
import zipfile
from types import SimpleNamespace

import numpy as np
import pytest

from donkeydrifter.rl.contract import (
    CONTRACT_ZIP_MEMBER, DEFAULT_CONTRACT, PolicyContract, parse_image_size_wh,
)
from donkeydrifter.rl.env import DonkeyDriftEnv

_REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _load_cfg_module(name):
    path = os.path.join(_REPO, "donkeycar", "templates", f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"_test_cfg_{name}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_defaults_lock_20hz_and_160x120():
    c = DEFAULT_CONTRACT
    assert c.control_dt_s == 0.05 and c.control_hz == 20.0
    assert (c.image_width, c.image_height) == (160, 120)
    assert c.image_shape_hwc == (120, 160, 3)
    assert c.cte_unit == "m" and c.vel_frame == "body" and c.gyro_unit == "rad/s"


@pytest.mark.parametrize("dt", [0.05, 0.02, 0.04, 0.01])
def test_tick_multiple_valid_dt(dt):
    assert PolicyContract(control_dt_s=dt).control_dt_s == pytest.approx(dt)


@pytest.mark.parametrize("dt", [1 / 60, 0.033333, 0.0, -0.05, float("nan")])
def test_invalid_dt_rejected_at_construction(dt):
    with pytest.raises(ValueError):
        PolicyContract(control_dt_s=dt)


def test_cfg_complete_matches_default_contract_dt_and_image():
    """config 模板(cfg_complete)TRAINING_IMAGE_SIZE 与 DRIVE_LOOP_HZ 对 20Hz 环一致。"""
    cfg = _load_cfg_module("cfg_complete")
    c = PolicyContract.from_cfg(cfg, obs_layout="state16_v2",
                                control_dt_s=1.0 / cfg.DRIVE_LOOP_HZ)
    assert c.image_size_hw == (120, 160)
    assert c.control_dt_s == 0.05
    c.assert_matches(DEFAULT_CONTRACT, context="cfg_complete vs DEFAULT_CONTRACT")


def test_from_cfg_matches_car_get_model_by_type_fallback_rule():
    """无 TRAINING_IMAGE_SIZE 时与 get_model_by_type 一致回退 IMAGE_W×IMAGE_H。"""
    legacy = SimpleNamespace(TRAINING_IMAGE_SIZE=None, IMAGE_W=320, IMAGE_H=240)
    c = PolicyContract.from_cfg(legacy)
    assert (c.image_width, c.image_height) == (320, 240)
    # simulator 模板正是 320×240 无 TRAINING_IMAGE_SIZE:from_cfg 如实识别 320×240,
    # 与 RL 默认契约 160×120 不一致时 assert_matches 必须报错抓出跨模板错配。
    cfg_sim = _load_cfg_module("cfg_simulator")
    c_sim = PolicyContract.from_cfg(cfg_sim)
    assert c_sim.image_size_hw == (240, 320)
    with pytest.raises(ValueError, match="image_width|image_height"):
        c_sim.assert_matches(DEFAULT_CONTRACT)


def test_env_contract_enforced_before_sim_connect():
    """显式契约与 env 步进/图像参数冲突时在构造阶段(连 sim 前)抛 ValueError。"""
    with pytest.raises(ValueError, match="control_dt_s|策略周期"):
        DonkeyDriftEnv(sim_path="remote", sync_mode=True, sync_time_step=0.02,
                       contract=DEFAULT_CONTRACT)
    with pytest.raises(ValueError, match="obs_layout"):
        DonkeyDriftEnv(sim_path="remote", obs_mode="pixel",
                       contract=DEFAULT_CONTRACT)  # state 契约配 pixel 模式
    # 未传契约时 env 如实派生自身 dt 与图像尺寸
    env = DonkeyDriftEnv(sim_path="remote", sync_mode=True, sync_time_step=0.02)
    assert env.contract.control_dt_s == pytest.approx(0.02)


def test_env_default_image_matches_rl_pixel_env_default():
    env_px = DonkeyDriftEnv(sim_path="remote", obs_mode="pixel")
    assert env_px.observation_space.shape == DEFAULT_CONTRACT.image_shape_hwc


def test_parse_image_size_wh():
    assert parse_image_size_wh("160x120") == (160, 120)
    assert parse_image_size_wh("320X240") == (320, 240)
    with pytest.raises(ValueError):
        parse_image_size_wh("160")


def test_sb3_zip_contract_embed_roundtrip_and_ppo_load(tmp_path):
    """契约写入 SB3 zip 后:幂等单成员、PPO.load 正常推理、回读契约完全一致。"""
    from stable_baselines3 import PPO
    import gymnasium as gym

    class _D(gym.Env):
        metadata = {}
        action_space = gym.spaces.Box(-1.0, 1.0, (2,), np.float32)
        observation_space = gym.spaces.Box(-np.inf, np.inf, (16,), np.float32)

        def reset(self, *, seed=None, options=None):
            return np.zeros(16, np.float32), {}

        def step(self, a):
            return np.zeros(16, np.float32), 0.0, False, False, {}

    ppo = PPO("MlpPolicy", _D(), device="cpu", n_steps=8, batch_size=4)
    prefix = str(tmp_path / "m")
    ppo.save(prefix)
    c = PolicyContract(control_dt_s=0.05, obs_layout="state16_v2",
                       extra={"line": "test"})
    zip_path = c.attach_to_sb3_zip(prefix)
    assert os.path.exists(zip_path)
    assert os.path.exists(c.sidecar_path(zip_path))
    c.attach_to_sb3_zip(prefix)  # 二次写入不产重复 member

    with zipfile.ZipFile(zip_path) as z:
        assert z.namelist().count(CONTRACT_ZIP_MEMBER) == 1
        raw = json.loads(z.read(CONTRACT_ZIP_MEMBER).decode("utf-8"))
        assert raw["control_dt_s"] == 0.05

    loaded = PolicyContract.read_from_model(zip_path)
    assert PolicyContract.from_dict(loaded.to_dict()) == c

    model = PPO.load(zip_path, device="cpu")
    act, _ = model.predict(np.zeros(16, np.float32), deterministic=True)
    assert act.shape == (2,)

    # 无 zip 只有 sidecar 时也能独立回读;无契约的 legacy 路径返回 None
    side_only = tmp_path / "side_only"
    c.save_sidecar(str(side_only))
    got = PolicyContract.read_from_model(str(side_only))
    assert got is not None and PolicyContract.from_dict(got.to_dict()) == c
    assert PolicyContract.read_from_model(str(tmp_path / "no_such_model")) is None


def test_from_dict_rejects_unknown_keys():
    d = DEFAULT_CONTRACT.to_dict()
    d["control_d_s"] = 0.02  # 拼写错误字段
    with pytest.raises(ValueError, match="未知字段"):
        PolicyContract.from_dict(d)


def test_export_uses_contract_image_size_not_hardcoded(tmp_path):
    """非默认 128×96 输入契约下,PixelBC 导出 zip 的 observation_space 与契约一致。"""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "_bc_train_mod", os.path.join(_REPO, "scripts", "bc_train.py"))
    bt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bt)
    import torch

    c = PolicyContract(control_dt_s=0.05, image_width=128, image_height=96,
                       obs_layout="pixel_v1")
    model = bt.PixelBC()
    with torch.no_grad():
        model(torch.zeros(2, 3, 96, 128))
    zip_path = bt.export_to_sb3_zip(model, "pixel", 3, str(tmp_path / "px"), contract=c)
    from stable_baselines3 import PPO
    loaded = PPO.load(zip_path, device="cpu")
    # SB3 CnnPolicy 内部将 HWC 输入空间转为 CHW:(3, H, W)
    assert tuple(loaded.observation_space.shape) == (3, 96, 128)
    chk = bt.self_check(model, "pixel", 3, zip_path, n=8, contract=c)
    assert chk["pass"] and chk["contract_match"]
