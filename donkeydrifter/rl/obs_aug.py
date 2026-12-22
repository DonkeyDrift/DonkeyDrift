"""state 观测增维(纯函数/纯几何,零 sim 依赖):yaw(sin/cos)+双尺度前视目标点相对方位角。

M5 S1 前情:state16_v2 缺车头朝向 yaw 与前向赛道几何预览,策略看不到前方弯道
(docs/arch/rl-optimization-roadmap.md B.4)。S1 新增布局 **state20_v1**(20 维):

  下标 [0:16]:与 state16_v2 完全相同(cte_M/2, speed/10, vel_z/10, 局部 vel/5,
              gyro(rad/s)/2, accel/10, pos_xz/50, prev_steer, prev_throttle);
  下标 [16]:sin(yaw_rad),[17]:cos(yaw_rad) —— yaw 取 info["car"][2](世界航向,
              atan2(x,z) 约定,度,无 +180 偏移),用 sin/cos 消除 ±180° 环绕跳变;
  下标 [18]:前视点 L1(弧长向前 LOOKAHEAD_DISTANCES_M[0]=1.0 m)相对方位特征;
  下标 [19]:前视点 L2(弧长向前 LOOKAHEAD_DISTANCES_M[1]=2.5 m)相对方位特征。

前视特征定义(纯追踪几何,同时编码「横向偏离回正」与「前方弯道曲率」):
  对车位置在中心线折线上的最近投影点,沿折线前进弧长距离 d(闭合环取模),取折线上
  前视点 P_L;世界方位角 phi = atan2(P_L.x − x, P_L.z − z)(度,与 yaw 同约定),
  相对方位 δ = wrap_deg(phi − yaw),特征 = clip(δ / 30.0, −2.0, +2.0)(±60° 截断,
  直道居中时 δ≈0、特征≈0,保线性方向与量级,无 atan2 环绕跳变)。

尺度纪律:polyline 与 pos_xz 必须同为 **M(RC 米,pos 尺度)**——仓库
docs/arch/rl-m4-centerline.json 的 positions 即 info["pos"](M 尺度)直接采得,
load_centerline_polyline_xz 原样取 (x, z) 不乘任何系数。
"""

from __future__ import annotations

import json
import math
from typing import Any, List, Optional, Sequence, Tuple

import numpy as np

from .units import wrap_deg

STATE16_LAYOUT = "state16_v2"
STATE20_LAYOUT = "state20_v1"
PIXEL_LAYOUT = "pixel_v1"
STATE_LAYOUTS = (STATE16_LAYOUT, STATE20_LAYOUT)

LOOKAHEAD_DISTANCES_M: Tuple[float, float] = (1.0, 2.5)
LOOKAHEAD_ANGLE_SCALE_DEG = 30.0
LOOKAHEAD_ANGLE_CLIP = 2.0


def to_polyline_xz(points: Sequence[Sequence[float]]) -> np.ndarray:
    """把 [[x,y,z],...] 或 [[x,z],...] 转成 (N,2) 的 (x,z) float 数组(M 尺度)。"""
    arr = np.asarray(points, dtype=float)
    if arr.ndim != 2 or arr.shape[0] < 8:
        raise ValueError(f"polyline 须为 (N>=8, 2或3) 数组,得到 shape={arr.shape}")
    if arr.shape[1] >= 3:
        out = arr[:, [0, 2]].copy()
    elif arr.shape[1] == 2:
        out = arr.copy()
    else:
        raise ValueError(f"polyline 列数须 >=2,得到 {arr.shape[1]}")
    if not np.all(np.isfinite(out)):
        raise ValueError("polyline 含 NaN/inf")
    return out


def load_centerline_polyline_xz(path: str) -> np.ndarray:
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    positions = doc["positions"] if isinstance(doc, dict) else doc
    return to_polyline_xz(positions)


class LookaheadModel:
    """预计算折线弧长的前视几何模型(闭合环,单次调用约数十微秒,可跨线程只读共享)。"""

    def __init__(self, polyline_xz: Any):
        self.pts = to_polyline_xz(polyline_xz) if not isinstance(polyline_xz, np.ndarray) \
            or polyline_xz.shape[1] != 2 else np.asarray(polyline_xz, dtype=float)
        if self.pts.ndim != 2 or self.pts.shape[1] != 2 or len(self.pts) < 8:
            raise ValueError("LookaheadModel polyline_xz 须为 (N>=8, 2)")
        self.n = int(len(self.pts))
        self.seg_b = np.roll(self.pts, -1, axis=0)  # 闭合环:末点连回首点
        self.seg_ab = self.seg_b - self.pts
        self.seg_ab2 = np.maximum(np.sum(self.seg_ab * self.seg_ab, axis=1), 1e-12)
        self.seg_len = np.sqrt(self.seg_ab2)
        self.seg_start_s = np.concatenate([[0.0], np.cumsum(self.seg_len)[:-1]])
        self.total_len = float(np.sum(self.seg_len))
        if self.total_len <= 1e-6:
            raise ValueError("LookaheadModel 折线总长度过小(退化折线)")

    def features(self, pos_xz: Sequence[float], yaw_deg: Any,
                 distances_m: Tuple[float, float] = LOOKAHEAD_DISTANCES_M) -> Tuple[List[float], bool]:
        """返回 ([feat_L1, feat_L2], ok);pos/yaw 无效时返回 ([0.0,0.0], False)。"""
        try:
            px, pz = float(pos_xz[0]), float(pos_xz[1])
        except (TypeError, ValueError, IndexError):
            return [0.0, 0.0], False
        try:
            yaw = float(yaw_deg)
        except (TypeError, ValueError):
            return [0.0, 0.0], False
        if not (math.isfinite(px) and math.isfinite(pz) and math.isfinite(yaw)):
            return [0.0, 0.0], False

        p = np.array([px, pz], dtype=float)
        ap = p - self.pts
        t = np.clip(np.sum(ap * self.seg_ab, axis=1) / self.seg_ab2, 0.0, 1.0)
        proj = self.pts + t[:, None] * self.seg_ab
        d2 = np.sum((p - proj) ** 2, axis=1)
        i_seg = int(np.argmin(d2))
        s_car = float(self.seg_start_s[i_seg] + t[i_seg] * self.seg_len[i_seg])

        out = []
        for d in distances_m:
            s_target = (s_car + float(d)) % self.total_len
            j = int(np.searchsorted(self.seg_start_s, s_target, side="right")) - 1
            j = max(0, min(self.n - 1, j))
            u = (s_target - float(self.seg_start_s[j])) / max(float(self.seg_len[j]), 1e-12)
            pl = self.pts[j] + u * self.seg_ab[j]
            phi = math.degrees(math.atan2(float(pl[0] - px), float(pl[1] - pz)))
            rel = wrap_deg(phi - yaw)
            val = rel / LOOKAHEAD_ANGLE_SCALE_DEG
            val = max(-LOOKAHEAD_ANGLE_CLIP, min(LOOKAHEAD_ANGLE_CLIP, val))
            out.append(float(val))
        return out, True


def yaw_sincos_from_info(info: dict) -> Tuple[Optional[float], Optional[float]]:
    car = (info or {}).get("car")
    if car is None or len(car) < 3 or car[2] is None:
        return None, None
    try:
        yaw = float(car[2])
    except (TypeError, ValueError):
        return None, None
    if not math.isfinite(yaw):
        return None, None
    rad = math.radians(yaw)
    return math.sin(rad), math.cos(rad)
