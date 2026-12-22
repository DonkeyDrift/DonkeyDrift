"""M2 D3:出生课程(纯类,零 sim 依赖)。

订单已核事实 4:env 通道对 spawn 字段是**字面透传**,fork send_reset_car 的
「seed 决定 lateral 带符号 ± 随机」没有继承——**带符号随机必须在训练侧自己
生成**。本类即训练侧的随机源:同一课程 seed → 完全相同的 spawn_cfg 序列
(可复现性由单测断言);sim 侧姿态复现另由 reset 消息里的 seed 保证
(sdsim 的 System.Random(seed),M1 smoke #7 与 M2 确定性验证均实测)。

单位口径(M5 S0 修正,2026-12-23):
- lateral 单位为 **RC 米 M**(与 pos/speed 同尺度),经 lateral_m_to_sim_offset
  (×8)换算为 sim reset_car 的 lateral_offset 消息字段(世界单位 W)。
  S0 前直接透传 M 数值给 W 字段,导致声明 ±1.0m 实际只偏移 ±0.125m(8× 偏小)。
- heading 单位为 **度**,传幅度给 sim 的 heading_noise,由 sim 侧 System.Random(seed)
  均匀抽 ±heading(DoResetCar: (rand*2-1)*heading_noise)。S0 前课程先抽
  uniform(0, heading) 再叠 sim ±,造成非均匀三角分布且幅度衰减。
课程幅度仍是超参,须按 held-out 评测校准。
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any, Dict, Optional

from .units import lateral_m_to_sim_offset

__all__ = ["CurriculumConfig", "SpawnCurriculum"]


@dataclass(frozen=True)
class CurriculumConfig:
    """出生课程参数(lateral 单位 RC 米 M,heading 单位度,见模块 docstring)。"""

    lateral: float = 1.0        # ±RC 米(M),带符号均匀随机(内部 ×8 转为 sim W 单位)
    heading: float = 8.0        # ±度(幅度),sim 侧按 seed 均匀抽 ±heading
    node_min: int = 0           # 出生节点范围;0/0 = 不限(sim 全赛道)
    node_max: int = 0
    seed: Optional[int] = None  # 课程种子:决定 spawn_cfg 序列(训练侧)与 sim 姿态


class SpawnCurriculum:
    """按课程种子逐 episode 生成 spawn_cfg 消息字段(字面透传给 reset)。"""

    def __init__(self, cfg: Optional[CurriculumConfig] = None):
        self.cfg = cfg or CurriculumConfig()
        self._rng = random.Random(self.cfg.seed)
        self.episode_index = 0

    def sample(self) -> Dict[str, Any]:
        """采样一次出生配置;序列由课程种子唯一确定。"""
        c = self.cfg
        fields: Dict[str, Any] = {}
        if c.lateral > 0.0:
            # 带符号 ±均匀(M)→ ×8 转 W 透传给 sim lateral_offset
            lat_m = self._rng.uniform(-c.lateral, c.lateral)
            fields["lateral_offset"] = round(lateral_m_to_sim_offset(lat_m), 4)
        if c.heading > 0.0:
            # 传幅度给 sim;sim 按同一消息 seed 均匀抽 ±heading(防双重随机)
            fields["heading_noise"] = float(c.heading)
        if c.node_min > 0 or c.node_max > 0:
            fields["node_min"] = int(c.node_min)
            fields["node_max"] = int(c.node_max)
        # episode 级 seed:同时是课程序列的一部分(可复现)与 sim 姿态随机的
        # 种子(sdsim System.Random;heading 的 ± 抽签在 sim 侧)
        fields["seed"] = self._rng.randrange(1, 2**31)
        self.episode_index += 1
        return fields

    def reset_sequence(self) -> None:
        """重置 RNG 到课程种子(复现性断言/复跑用)。"""
        self._rng = random.Random(self.cfg.seed)
        self.episode_index = 0
