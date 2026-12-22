"""纯几何横向误差与弧长进度(TrackGeometry)——替代 sim 滞后参考段 iActiveSpan 的 cte。

M5 S1 v1 根因实证(见 docs/arch/rl-m5-s1-report.md 与 rl-m5-s1-cte-lag-diagnostic.json):
- sim 原生 cte(CarPath.GetCrossTrackErr)测的是到「nodes[iActiveSpan] → nodes[iActiveSpan+1]
  所在无限直线」的垂距;而 iActiveSpan 每帧最多 +1 节点且只增不退(CarPath.cs:163–168)。
- 高速过弯时 iActiveSpan 持续落后车辆真实位置(实测截断时平均滞后 6.42 节点),导致车离
  中心线仅 0.41 m 却上报 cte≈1.12 m 的假尖峰;且离线 offsets 用 nearest_node_seq 而在线
  用 active_node,索引来源不同又叠加错 offset。

S1 v2 统一几何口径(在线 env、离线 offsets 提取、BC state 重建三方共用本模块同一函数):
- 参考 = 中心线折线(M 尺度 positions 的 (x, z)),第 i 段从 pts[i] 指向 pts[i+1](闭合环);
- 每帧用连续窗口跟踪 hint_seg 找最近投影线段 si(局部窗 ±window;若局部最近距离 > 2.0 m
  则全局重搜防跨段/瞬移困住);`cte_geom` = dot(pos − a_si, right_unit_si)(精确等于点相对该
  段的垂距带符号分量,直线内侧严格等于有符号垂直距离,符号与 sim 干净段 +cte(right) 一致);
- 索引一律用 **geom_seg_idx**(线段/节点统一 0..N−1 空间),离线 offsets 与在线锚定索引完全同源;
- 弧长进度 arc_s = seg_start_s[si] + u·seg_len[si],弧长增量 arc_delta 取闭合环最短有符号差(M)。
"""

from __future__ import annotations

import json
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .driveline import circular_smooth, interpolate_missing, reanchor_cte
from .obs_aug import to_polyline_xz
from .units import M_PER_W

GEOM_CTE_MODE = "geom"
SIM_CTE_MODE = "sim"
GEOM_DRIVELINE_FORMAT_VERSION = 3
LOCAL_SEARCH_WINDOW_SEGS = 64
GLOBAL_FALLBACK_DIST_M = 2.0


class TrackGeometry:
    """预计算折线段的纯几何模型(只读可跨线程共享;调用方自行保存 hint 状态)。"""

    def __init__(self, polyline_xz: Any):
        pts = (np.asarray(polyline_xz.pts, dtype=float)
               if hasattr(polyline_xz, "pts")
               else (np.asarray(polyline_xz, dtype=float)
                     if isinstance(polyline_xz, np.ndarray) and polyline_xz.ndim == 2
                     and polyline_xz.shape[1] == 2
                     else to_polyline_xz(polyline_xz)))
        if pts.ndim != 2 or pts.shape[1] != 2 or pts.shape[0] < 8:
            raise ValueError(f"TrackGeometry polyline 须为 (N>=8, 2),得到 {pts.shape}")
        if not np.all(np.isfinite(pts)):
            raise ValueError("TrackGeometry polyline 含 NaN/inf")
        self.pts = pts
        self.n = int(len(pts))
        self.a = self.pts
        self.b = np.roll(self.pts, -1, axis=0)
        self.ab = self.b - self.a
        self.seg_len = np.hypot(self.ab[:, 0], self.ab[:, 1])
        self.seg_len_safe = np.maximum(self.seg_len, 1e-9)
        self.seg_ab2 = np.maximum(np.sum(self.ab * self.ab, axis=1), 1e-12)
        # right = Cross(up, tangent):在 (x, z) 下为 (tz, -tx) —— 与 sim 干净段 +cte 方向一致
        self.right_unit = np.stack([self.ab[:, 1] / self.seg_len_safe,
                                    -self.ab[:, 0] / self.seg_len_safe], axis=1)
        self.seg_start_s = np.concatenate([[0.0], np.cumsum(self.seg_len)[:-1]])
        self.total_len = float(np.sum(self.seg_len))
        self.mean_seg_len = self.total_len / self.n
        if self.total_len <= 1e-6:
            raise ValueError("TrackGeometry 折线总长度过小")

    def _best_seg(self, p: np.ndarray, cand: np.ndarray) -> Tuple[int, float, float, float]:
        a = self.a[cand]
        ab = self.ab[cand]
        u = np.clip(np.sum((p - a) * ab, axis=1) / self.seg_ab2[cand], 0.0, 1.0)
        proj = a + u[:, None] * ab
        dx = p[0] - proj[:, 0]
        dz = p[1] - proj[:, 1]
        d2 = dx * dx + dz * dz
        j = int(np.argmin(d2))
        si = int(cand[j])
        u_best = float(u[j])
        arc_s = float((self.seg_start_s[si] + u_best * self.seg_len[si]) % self.total_len)
        # 代数恒等:dot(p − proj, right_unit) == dot(p − a, right_unit)(因 proj−a 平行 ab ⟂ right)
        cte_signed = float(np.dot(p - self.a[si], self.right_unit[si]))
        d_poly = float(math.hypot(float(dx[j]), float(dz[j])))
        return si, cte_signed, arc_s, d_poly

    def project(self, pos_xz: Sequence[float], hint_seg: Optional[int] = None,
                window: int = LOCAL_SEARCH_WINDOW_SEGS) -> Tuple[int, float, float, float]:
        """返回 (seg_idx, cte_geom_m, arc_s_m, dist_to_polyline_m)。"""
        p = np.array([float(pos_xz[0]), float(pos_xz[1])], dtype=float)
        if hint_seg is None:
            return self._best_seg(p, np.arange(self.n))
        h = int(hint_seg) % self.n
        cand = (h + np.arange(-window, window + 1)) % self.n
        si, cte, s, d_poly = self._best_seg(p, cand)
        if d_poly > GLOBAL_FALLBACK_DIST_M:
            # 偏离赛道超 2 m 或发生大跳变:全环重搜,防窗口锁死
            return self._best_seg(p, np.arange(self.n))
        return si, cte, s, d_poly

    def arc_delta(self, prev_s: float, cur_s: float) -> float:
        """闭合环上最短有符号弧长差(M):前进正、后退负、跨起终点线环绕正确。"""
        d = (float(cur_s) - float(prev_s)) % self.total_len
        if d > self.total_len / 2.0:
            d -= self.total_len
        return float(d)


def project_sequence(geom: TrackGeometry, pos_xz_arr: np.ndarray,
                     ep_ids: Optional[np.ndarray] = None,
                     window: int = LOCAL_SEARCH_WINDOW_SEGS) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """离线批量逐帧调用 geom.project(与在线 env 完全同一函数与同一 hint 规则)。

    返回 (seg_idx[N] int, cte_geom[N] float, arc_s[N] float)。
    """
    arr = np.asarray(pos_xz_arr, dtype=float)
    segs = np.zeros(len(arr), dtype=np.int64)
    ctes = np.zeros(len(arr), dtype=np.float64)
    arcs = np.zeros(len(arr), dtype=np.float64)
    hint: Optional[int] = None
    prev_ep = None
    for i in range(len(arr)):
        ep = None if ep_ids is None else ep_ids[i]
        if i == 0 or ep != prev_ep:
            hint = None  # 局边界全搜,与 env.reset 后首帧 hint=None 一致
        si, ct, s, _ = geom.project(arr[i], hint_seg=hint, window=window)
        segs[i] = si
        ctes[i] = ct
        arcs[i] = s
        hint = si
        prev_ep = ep
    return segs, ctes, arcs


def build_geom_offsets_from_human(cte_geom: np.ndarray, seg_idx: np.ndarray,
                                  n_segs: int, smooth_window: int = 5) -> Tuple[List[float], dict]:
    """按 geom 线段索引汇总人驾 cte_geom 中位数 → 环形平滑 → 缺段插值(单位 M)。"""
    per_seg: Dict[int, List[float]] = {}
    for si, c in zip(seg_idx.tolist(), cte_geom.tolist()):
        per_seg.setdefault(int(si), []).append(float(c))
    raw = np.full(n_segs, np.nan, dtype=float)
    for si, vals in per_seg.items():
        raw[si] = float(np.median(vals))
    smoothed = circular_smooth(raw, window=smooth_window)
    offsets = interpolate_missing(smoothed)
    return [float(x) for x in offsets], {
        "segments_covered": len(per_seg), "segments_total": int(n_segs),
        "missing_interpolated": int(n_segs - len(per_seg)),
        "median_per_seg_count": float(np.median([len(v) for v in per_seg.values()])) if per_seg else 0,
    }


def load_geom_cte_anchor(source: Any) -> Optional[Dict[str, Any]]:
    """加载 geom 锚:返回 env 用字典(mode='line'/'center', cte_mode='geom', offsets M)。

    None / "" / "center" 或 mode='center' → 返回 {"cte_mode": "geom", "mode": "center"} 由
    env 处理;若希望 center 直接传 None 给 env 再显式 cte_mode='geom',调用方按需处理。
    """
    if source is None or source == "" or source == "center":
        return None
    if isinstance(source, dict):
        doc = dict(source)
    else:
        with open(source, encoding="utf-8") as f:
            doc = json.load(f)
    if doc.get("cte_mode") != GEOM_CTE_MODE:
        # 兼容 v2 sim 锚:交回上层传统 loader
        from .driveline import load_cte_anchor
        return load_cte_anchor(doc)
    if doc.get("mode") == "center":
        return {"cte_mode": GEOM_CTE_MODE, "mode": "center"}
    offsets = [float(x) for x in doc["offsets"]]
    if len(offsets) < 2 or any(not math.isfinite(x) for x in offsets):
        raise ValueError("geom offsets 须为至少 2 个有限数值(M)")
    if int(doc.get("format_version", GEOM_DRIVELINE_FORMAT_VERSION)) != GEOM_DRIVELINE_FORMAT_VERSION:
        raise ValueError(f"geom 锚 format_version 期望 {GEOM_DRIVELINE_FORMAT_VERSION}")
    return {"cte_mode": GEOM_CTE_MODE, "mode": "line", "offsets": offsets,
            "format_version": GEOM_DRIVELINE_FORMAT_VERSION}


def load_any_cte_anchor(source: Any) -> Optional[Dict[str, Any]]:
    """统一锚加载入口:自动识别 geom(format_version=3 / cte_mode='geom')与 v2 sim 锚。"""
    if source is None or source == "" or source == "center":
        return None
    if isinstance(source, dict):
        doc = dict(source)
    else:
        with open(source, encoding="utf-8") as f:
            doc = json.load(f)
    if doc.get("cte_mode") == GEOM_CTE_MODE or doc.get("format_version") == GEOM_DRIVELINE_FORMAT_VERSION:
        return load_geom_cte_anchor(doc)
    from .driveline import load_cte_anchor
    return load_cte_anchor(doc)
