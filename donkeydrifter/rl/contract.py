"""策略部署契约(PolicyContract):dt / 模型输入图像尺寸 / 观测布局 / 单位口径。

M5 S0 目标:config.py、训练脚本、导出模型三者在控制周期 dt 与输入图像尺寸上
强一致;契约随 SB3 zip 内嵌(dd_contract.json)并同时写 sidecar(<name>.contract.json),
部署/评测前可 fail-fast 校验,杜绝「0.05s 训的模型拿去 0.02s 环里跑」或
「160×120 模型配 320×240 帧」静默错配。

频率解耦约定(S0 定案):
- control_dt_s 是**策略决策周期**(默认 0.05s = 20Hz,与 sync 训练语义一致,
  必须是 sim 物理 tick 0.01s 的整数倍)。
- 车端 Vehicle 主循环 DRIVE_LOOP_HZ 是**执行/通信环频率**,允许高于策略频率
  (如 20/30/50Hz),后续 Action-Chunk 按时间戳在 chunk 内插值消费,不要求
  DRIVE_LOOP_HZ == 1/control_dt_s;但同一时刻模型单次前向对应的动作跨度恒为
  control_dt_s(训练时同步步进严格按此推进)。
"""

from __future__ import annotations

import json
import math
import os
import tempfile
import zipfile
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple

from .units import (
    DEFAULT_CONTROL_DT_S,
    DEFAULT_TRAINING_IMAGE_WH,
    SIM_PHYSICS_TICK_S,
)

CONTRACT_ZIP_MEMBER = "dd_contract.json"
CONTRACT_FORMAT_VERSION = 1


@dataclass(frozen=True)
class PolicyContract:
    format_version: int = CONTRACT_FORMAT_VERSION
    control_dt_s: float = DEFAULT_CONTROL_DT_S
    image_width: int = DEFAULT_TRAINING_IMAGE_WH[0]
    image_height: int = DEFAULT_TRAINING_IMAGE_WH[1]
    obs_layout: str = "state16_v2"   # state16_v2 = S0 修正口径 16 维;pixel_v1 = HWC uint8 图像
    cte_unit: str = "m"              # RC 米 M(pos 尺度),sim 原始 cte 为 W = 8M
    vel_frame: str = "body"          # vel 为车身局部系(x 右 / z 前)
    speed_unit: str = "m/s"          # RC m/s(与 pos 同尺度 M/s)
    gyro_unit: str = "rad/s"         # rb.angularVelocity 原值
    extra: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if self.format_version != CONTRACT_FORMAT_VERSION:
            raise ValueError(f"未知契约 format_version={self.format_version}")
        dt = float(self.control_dt_s)
        if not math.isfinite(dt) or dt <= 0:
            raise ValueError(f"control_dt_s 必须为正有限数,得到 {self.control_dt_s}")
        ticks = dt / SIM_PHYSICS_TICK_S
        if abs(round(ticks) - ticks) > 1e-6 or round(ticks) < 1:
            raise ValueError(
                f"control_dt_s={dt} 必须是物理 tick {SIM_PHYSICS_TICK_S}s 的整数倍"
                "(如 0.05/0.02 合法,1/60≈0.0167 非法)")
        if int(self.image_width) <= 0 or int(self.image_height) <= 0:
            raise ValueError(f"图像尺寸必须为正:image_width={self.image_width}, image_height={self.image_height}")
        object.__setattr__(self, "control_dt_s", round(dt, 9))
        object.__setattr__(self, "image_width", int(self.image_width))
        object.__setattr__(self, "image_height", int(self.image_height))
        if not str(self.obs_layout).strip():
            raise ValueError("obs_layout 不能为空")
        if self.cte_unit != "m" or self.vel_frame != "body":
            raise ValueError(
                f"S0 口径已锁定 cte_unit='m', vel_frame='body';"
                f"收到 cte_unit={self.cte_unit!r}, vel_frame={self.vel_frame!r}")

    @property
    def control_hz(self) -> float:
        return 1.0 / self.control_dt_s

    @property
    def image_size_hw(self) -> Tuple[int, int]:
        return (self.image_height, self.image_width)

    @property
    def image_shape_hwc(self) -> Tuple[int, int, int]:
        return (self.image_height, self.image_width, 3)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "format_version": self.format_version,
            "control_dt_s": self.control_dt_s,
            "control_hz": round(self.control_hz, 6),
            "image_width": self.image_width,
            "image_height": self.image_height,
            "image_shape_hwc": list(self.image_shape_hwc),
            "obs_layout": self.obs_layout,
            "cte_unit": self.cte_unit,
            "vel_frame": self.vel_frame,
            "speed_unit": self.speed_unit,
            "gyro_unit": self.gyro_unit,
            "extra": dict(self.extra),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "PolicyContract":
        known = {
            "format_version", "control_dt_s", "image_width", "image_height",
            "obs_layout", "cte_unit", "vel_frame", "speed_unit", "gyro_unit", "extra",
        }
        unknown = set(d) - known - {"control_hz", "image_shape_hwc"}
        if unknown:
            raise ValueError(f"契约含未知字段 {sorted(unknown)}(防拼写错误静默吞掉)")
        kw = {k: v for k, v in d.items() if k in known}
        return cls(**kw)

    @classmethod
    def from_cfg(cls, cfg: Any, obs_layout: str = "state16_v2",
                 control_dt_s: float = DEFAULT_CONTROL_DT_S) -> "PolicyContract":
        """按车端 get_model_by_type 同款规则从 cfg 解析模型输入尺寸。

        规则(donkeycar/utils.py get_model_by_type):
        - TRAINING_IMAGE_SIZE 非空(形如 "160x120",W×H)→ 取该宽高;
        - 缺省/空 → 回退 cfg.IMAGE_W / cfg.IMAGE_H(相机采集分辨率)。
        """
        spec = getattr(cfg, "TRAINING_IMAGE_SIZE", None)
        if spec:
            s = str(spec).strip().lower().replace("*", "x")
            parts = s.split("x")
            try:
                if len(parts) != 2:
                    raise ValueError(spec)
                w, h = int(parts[0].strip()), int(parts[1].strip())
                if w <= 0 or h <= 0:
                    raise ValueError(spec)
            except (ValueError, TypeError):
                # 与 utils.get_training_image_size 的非法回退一致(160x120)
                w, h = DEFAULT_TRAINING_IMAGE_WH
        else:
            try:
                w, h = int(cfg.IMAGE_W), int(cfg.IMAGE_H)
            except AttributeError as e:
                raise ValueError(
                    "cfg 无 TRAINING_IMAGE_SIZE 且缺 IMAGE_W/IMAGE_H,无法确定模型输入尺寸") from e
            if w <= 0 or h <= 0:
                raise ValueError(f"cfg.IMAGE_W/IMAGE_H 非法: {w}x{h}")
        return cls(control_dt_s=control_dt_s, image_width=w, image_height=h,
                   obs_layout=obs_layout)

    def validate_sim_stepping(self, sync_mode: bool, sync_time_step: float,
                             frame_skip: int) -> None:
        """校验 env 步进参数与契约控制周期一致(sync 强校验,async 仅校验 tick 约束不适用)。

        有效策略周期 = sync_time_step × frame_skip(sync 一控制一物理帧,
        frame_skip 次 repeat)。S0 训练默认 frame_skip=1。
        """
        if int(frame_skip) < 1:
            raise ValueError(f"frame_skip 必须 >=1,得到 {frame_skip}")
        if sync_mode:
            effective_dt = float(sync_time_step) * int(frame_skip)
            if abs(effective_dt - self.control_dt_s) > 1e-9:
                raise ValueError(
                    f"sync 有效策略周期 {sync_time_step}×{frame_skip}={effective_dt}s "
                    f"与契约 control_dt_s={self.control_dt_s}s 不一致")

    def validate_image_hw(self, img_w: int, img_h: int) -> None:
        if (int(img_w), int(img_h)) != (self.image_width, self.image_height):
            raise ValueError(
                f"env 图像尺寸 {img_w}×{img_h}(W×H)与契约 "
                f"{self.image_width}×{self.image_height} 不一致")

    def validate_obs_layout_for_mode(self, obs_mode: str) -> None:
        if obs_mode == "state" and not self.obs_layout.startswith("state"):
            raise ValueError(f"obs_mode=state 与契约 obs_layout={self.obs_layout!r} 不匹配")
        if obs_mode == "pixel" and not self.obs_layout.startswith("pixel"):
            raise ValueError(f"obs_mode=pixel 与契约 obs_layout={self.obs_layout!r} 不匹配")

    def assert_matches(self, other: "PolicyContract", context: str = "") -> None:
        keys = ("format_version", "control_dt_s", "image_width", "image_height",
                "obs_layout", "cte_unit", "vel_frame", "speed_unit", "gyro_unit")
        diffs = [f"{k}: {getattr(self, k)!r} != {getattr(other, k)!r}"
                 for k in keys if getattr(self, k) != getattr(other, k)]
        s_dim_a = self.extra.get("state_obs_dim")
        s_dim_b = other.extra.get("state_obs_dim")
        if s_dim_a is not None and s_dim_b is not None and s_dim_a != s_dim_b:
            diffs.append(f"extra.state_obs_dim: {s_dim_a} != {s_dim_b}")
        cm_a = self.extra.get("cte_mode", "sim")
        cm_b = other.extra.get("cte_mode", "sim")
        if cm_a != cm_b:
            diffs.append(f"extra.cte_mode: {cm_a} != {cm_b}")
        if diffs:
            raise ValueError(
                f"策略契约不一致{f'({context})' if context else ''}: " + "; ".join(diffs))

    # ------------------------------------------------------------------
    # 持久化:sidecar JSON + SB3 zip 内嵌
    # ------------------------------------------------------------------

    @staticmethod
    def normalize_zip_path(model_path: str) -> str:
        return model_path if model_path.endswith(".zip") else model_path + ".zip"

    @staticmethod
    def sidecar_path(model_path: str) -> str:
        p = PolicyContract.normalize_zip_path(model_path)
        return p[:-4] + ".contract.json"

    def save_sidecar(self, model_path: str) -> str:
        path = self.sidecar_path(model_path)
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)
        return path

    def attach_to_sb3_zip(self, model_path: str) -> str:
        """把契约写入 sidecar 并嵌入 SB3 zip(幂等替换同名成员,原子落盘)。"""
        zip_path = self.normalize_zip_path(model_path)
        if not os.path.exists(zip_path):
            raise FileNotFoundError(f"SB3 zip 不存在: {zip_path}")
        self.save_sidecar(zip_path)

        payload = json.dumps(self.to_dict(), ensure_ascii=False, indent=2).encode("utf-8")
        directory = os.path.dirname(os.path.abspath(zip_path))
        fd, tmp_path = tempfile.mkstemp(prefix=".dd_contract_", suffix=".zip", dir=directory)
        os.close(fd)
        try:
            with zipfile.ZipFile(zip_path, "r") as zin, \
                    zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
                for item in zin.infolist():
                    if item.filename == CONTRACT_ZIP_MEMBER:
                        continue
                    zout.writestr(item, zin.read(item.filename))
                zout.writestr(CONTRACT_ZIP_MEMBER, payload)
            os.replace(tmp_path, zip_path)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        return zip_path

    @classmethod
    def read_from_model(cls, model_path: str) -> Optional["PolicyContract"]:
        """优先读 zip 内嵌契约;没有则回退 sidecar;均无返回 None(legacy 模型)。"""
        zip_path = cls.normalize_zip_path(model_path)
        if os.path.exists(zip_path):
            with zipfile.ZipFile(zip_path, "r") as z:
                if CONTRACT_ZIP_MEMBER in z.namelist():
                    return cls.from_dict(json.loads(z.read(CONTRACT_ZIP_MEMBER).decode("utf-8")))
        sidecar = cls.sidecar_path(model_path)
        if os.path.exists(sidecar):
            with open(sidecar, encoding="utf-8") as f:
                return cls.from_dict(json.load(f))
        return None


DEFAULT_CONTRACT = PolicyContract()


def parse_image_size_wh(spec: str) -> Tuple[int, int]:
    """解析 "160x120"(W×H)→ (160, 120)。"""
    parts = str(spec).strip().lower().replace("*", "x").split("x")
    if len(parts) != 2:
        raise ValueError(f"图像尺寸格式应为 '宽x高'(如 160x120),收到 {spec!r}")
    try:
        w, h = int(parts[0].strip()), int(parts[1].strip())
    except ValueError as e:
        raise ValueError(f"图像尺寸非整数: {spec!r}") from e
    if w <= 0 or h <= 0:
        raise ValueError(f"图像尺寸须为正: {spec!r}")
    return w, h
