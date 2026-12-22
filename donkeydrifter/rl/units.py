"""RL 遥测物理单位与坐标系唯一定义源(M5 S0,2026-12-23 定案)。

全部结论由 sdsim C# 源码 + 本机实机探针 + 历史 teleop 数据三方交叉验证
(验收报告 docs/arch/rl-m5-s0-contract-report.md):

两套长度尺度(切勿混用):
- W(Unity 世界长度单位):tm.position / PathNode.pos / reset_car lateral_offset /
  sim 原始遥测 cte 的单位。
- M(RC 米,pos/speed 尺度):遥测 pos / speed / vel / accel 的单位。
  sdsim C# 证据(TcpCarHandler.cs):
    L273  Vector3 velocity = car.GetVelocity() / 8.0f;  → speed=velocity.magnitude、vel_x/y/z=velocity.*
    L275  Vector3 accel = car.GetAccel() / 8.0f;
    L310  Vector3 pos = tm.position / 8.0f;
  而 cte 在 L295 用未除 8 的 tm.position 计算(CarPath.GetCrossTrackErr):
    L159  err = errVec.magnitude * sign  (errVec 为到直线的垂直向量,长度即 W 单位距离)
  精确换算关系:1 M = 8 W,即 x_M = x_W / 8,x_W = 8 * x_M(无任何拟合误差)。

实机探针实测(2026-12-22/23,donkey_sim sync 0.05):
- lateral_offset 从 -2 到 +2(W),cte 精确为 -2.0000..+2.0000(斜率 1.0000),
  pos 位移幅值 = lat/8 = 0.125 M/单位 lat;+cte 方向与 lateral_offset 位移方向
  (right = Cross(up, tangent))完全一致。
- 因此 M4 旧 gain=-8.1136 是拿 W 尺度的 cte 对 M 尺度 pos 拟合出来的伪增益;
  cte 本身已是 W 单位,转 RC 米 M 只需精确乘 M_PER_W(1/8),符号不变。

速度坐标系(Car.cs:230):
  velocity = transform.InverseTransformDirection(rb.velocity) → **车身局部系**:
  vel_x 沿 transform.right(右为正)、vel_y 沿 transform.up、vel_z 沿 transform.forward
  (车头前向为正;直线前进时 vel_z≈speed>0,vel_x≈0)。量纲 M/s。
  客户端 donkey_sim.py 的 forward_vel 用「上一帧欧拉角构造的世界 forward」点积
  「上一帧局部 vel」,混系且滞后一帧,不可直接使用;真车身前向速度就是 vel_z。

航向与侧滑角:
  遥测 car 元组 = (roll, pitch, yaw)(donkey_sim.py info 组装),yaw = car[2](度)。
  世界航向角在 atan2(x, z) 约定下 H_world ≡ yaw(历史 teleop 移动帧实测
  yaw - atan2(dx, dz) 中位差 -0.00°,不需要 +180 偏移)。
  车身局部速度角 α = atan2(vel_x, vel_z) 满足 course = heading + α ⇒
  heading - course = -α = -degrees(atan2(vel_x, vel_z)) = 精确侧滑角 β(度)。
  无需位置差分、无积分漂移、不依赖 yaw 零点偏移。

陀螺仪(Car.cs:232 gyro = rb.angularVelocity):
  Unity Rigidbody.angularVelocity 为**世界系角速度,单位 rad/s**(竖直轴为 gyro_y,
  Y-up)。量纲不是 deg/s。
"""

from __future__ import annotations

import math
from typing import Any, Dict, Optional, Tuple

__all__ = [
    "W_PER_M", "M_PER_W", "SIM_PHYSICS_TICK_S", "DEFAULT_CONTROL_DT_S",
    "DEFAULT_TRAINING_IMAGE_WH", "DEFAULT_SPEED_MIN_FOR_BETA",
    "RAD_TO_DEG", "DEG_TO_RAD",
    "wrap_deg", "cte_raw_to_m", "lateral_m_to_sim_offset",
    "heading_deg_from_info", "body_forward_vel_mps", "body_vel_to_world",
    "slip_beta_deg_from_body_vel",
]

W_PER_M = 8.0
M_PER_W = 1.0 / W_PER_M  # 0.125
SIM_PHYSICS_TICK_S = 0.01
DEFAULT_CONTROL_DT_S = 0.05
DEFAULT_TRAINING_IMAGE_WH = (160, 120)  # (W, H),与 DEFAULT_TRAINING_IMAGE_SIZE="160x120" 一致
DEFAULT_SPEED_MIN_FOR_BETA = 0.2        # M/s,低于此速度速度方向噪声大,β 无定义

RAD_TO_DEG = 180.0 / math.pi
DEG_TO_RAD = math.pi / 180.0


def wrap_deg(angle_deg: float) -> float:
    """wrap 到 [-180, 180)。"""
    return (float(angle_deg) + 180.0) % 360.0 - 180.0


def _num(v: Any) -> Optional[float]:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def cte_raw_to_m(cte_raw: Any) -> Optional[float]:
    """sim 原始 cte(W 单位)→ RC 米 M(精确 ×1/8,不反号)。"""
    x = _num(cte_raw)
    return None if x is None else x * M_PER_W


def lateral_m_to_sim_offset(lateral_m: float) -> float:
    """RC 米 M → reset_car lateral_offset 消息字段单位(W)。"""
    return float(lateral_m) * W_PER_M


def heading_deg_from_info(info: Dict[str, Any]) -> Optional[float]:
    """世界航向角(度,atan2(x,z) 约定,等于 sim yaw)。"""
    car = (info or {}).get("car")
    if car is None or len(car) < 3:
        return None
    yaw = _num(car[2])
    return None if yaw is None else wrap_deg(yaw)


def body_forward_vel_mps(info: Dict[str, Any]) -> Optional[float]:
    """车身前向速度(M/s,带符号):取局部系 vel[2],不用混系滞后的 forward_vel。"""
    vel = (info or {}).get("vel")
    if vel is None or len(vel) < 3:
        return None
    return _num(vel[2])


def body_vel_to_world(vx_body: float, vz_body: float,
                      yaw_deg: float) -> Tuple[float, float]:
    """车身局部速度(M/s,vx 向右、vz 向前)→ 世界 XZ 速度(M/s,atan2(x,z) 航向 yaw)。

    推导:前向单位向量 F=(sinH, cosH),右向单位向量 R=(cosH, -sinH),
    v_world = vz*F + vx*R。
    """
    h = math.radians(float(yaw_deg))
    vx, vz = float(vx_body), float(vz_body)
    vx_w = vx * math.cos(h) + vz * math.sin(h)
    vz_w = -vx * math.sin(h) + vz * math.cos(h)
    return vx_w, vz_w


def slip_beta_deg_from_body_vel(vel_x_mps: float, vel_z_mps: float) -> float:
    """侧滑角 β = heading - course(度):-atan2(vel_x, vel_z) 转角度并 wrap。

    vel_x > 0(速度偏向车头右侧)时 β < 0;纯直线同向时 β ≈ 0。
    """
    alpha = math.degrees(math.atan2(float(vel_x_mps), float(vel_z_mps)))
    return wrap_deg(-alpha)
