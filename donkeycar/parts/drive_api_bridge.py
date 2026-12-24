#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Drive API Bridge - 车端与 Web UI 的 WebSocket 桥接层
"""
import asyncio
import base64
import json
import logging
import math
import os
import sys
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from threading import Lock, Thread
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Dict, Optional
from fractions import Fraction
from urllib.parse import quote, urlsplit, urlunsplit

import requests

# GIL 切换间隔(毫秒,env 可调):车端是多线程 Python 进程(采集/车辆循环/
# aiortc 事件循环/编码线程池),默认 5ms 的切换量子会让事件循环线程在
# 「帧到达→唤醒→提交编码→回包发送」链路上被整车循环长切片耽搁——
# 实测编码 await 19ms 而编码本体仅 1.6ms(52fps vs 60fps 的差距全在这里)。
# 调小量子换唤醒时延;实车推理吞吐敏感,默认仅在不启用推理的模拟器链路生效
# 由 manage.py drive 注入,此处只读 env。import 时先读一次;manage.py 的注入
# 晚于 import,故 DriveApiBridge 构造时再读一次(幂等,谁后设谁生效)。
def _apply_gil_switch_interval():
    ms = float(os.environ.get("DRIVE_GIL_SWITCH_MS", "0") or 0)
    if ms > 0:
        sys.setswitchinterval(ms / 1000.0)

_apply_gil_switch_interval()


def _apply_gil_switch_interval():
    """构造期再读一次 DRIVE_GIL_SWITCH_MS。

    模板在 import 本模块之后才注入该 env 时（如 manage.py drive 内联配置），
    模块级的 import 期读取已经错过——构造期补读保证模板注入恒生效。
    """
    try:
        ms = float(os.environ.get("DRIVE_GIL_SWITCH_MS", "0") or 0)
        if ms > 0:
            sys.setswitchinterval(ms / 1000.0)
    except ValueError:
        pass

from .video_timestamp import draw_timestamp
from .frame_freshness import get_source_arrival
from . import cpu_affinity
from .webrtc_encoder import (
    install_send_loop_probe,
    install_tuned_vp8_encoder,
    resolve_tune_enabled,
    resolve_video_bitrate,
    send_loop_stats,
    tuned_encoder_stats,
)

# 车端 WebRTC 底层日志控制：默认抑制，DEBUG 模式开启
def _configure_webrtc_logging():
    if os.environ.get("DRIVE_WEB_DEBUG", "").lower() not in ("1", "true", "yes"):
        logging.getLogger("aioice").setLevel(logging.WARNING)
        logging.getLogger("aioice.ice").setLevel(logging.WARNING)
        logging.getLogger("aiortc").setLevel(logging.WARNING)

_configure_webrtc_logging()

try:
    import cv2
except Exception:  # pragma: no cover - 运行环境缺少 OpenCV 时只影响图像上传
    cv2 = None

try:
    import websockets
except Exception:  # pragma: no cover - 运行环境缺少 websockets 时由连接线程记录错误
    websockets = None


def _no_proxy_connect_kwargs():
    """车端连接永远绕过 shell 代理 env（http_proxy/all_proxy）。

    实测代理会把 ws://127.0.0.1:<port> 以 CONNECT 转发到代理机自身的回环：
    轻则握手失败（did not receive a valid HTTP response），重则代理机上
    恰有同端口服务时静默连到**错误机器的后端**。websockets>=14 用
    proxy=None 显式禁用；老版本不读代理 env，无需处理。
    """
    if websockets is None:
        return {}
    try:
        import inspect
        if "proxy" in inspect.signature(websockets.connect).parameters:
            return {"proxy": None}
    except (TypeError, ValueError):  # pragma: no cover - 签名不可读时保守不动
        pass
    return {}


WS_NO_PROXY_KWARGS = _no_proxy_connect_kwargs()
# requests 同理，用 trust_env=False 的直连 session。不能用
# proxies={"http": None}：requests 的 merge_setting 会删除值为 None 的
# 键，all_proxy env 依然生效——真机实测 answer 回传被代理拦成 502。
_direct_session = requests.Session()
_direct_session.trust_env = False

try:
    import av
except Exception:  # pragma: no cover - 运行环境缺少 av 时只影响 WebRTC 媒体轨道
    av = None

try:
    from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription, RTCIceServer, VideoStreamTrack
    try:
        from aiortc import RTCIceCandidate
    except ImportError:  # aiortc 部分版本不公开该类，回退为原始 dict
        RTCIceCandidate = None
    try:
        from aiortc.sdp import candidate_from_sdp
    except ImportError:
        candidate_from_sdp = None
except Exception:  # pragma: no cover - 运行环境缺少 aiortc 时只影响 WebRTC 媒体轨道
    RTCConfiguration = None
    RTCPeerConnection = None
    RTCSessionDescription = None
    RTCIceServer = None
    RTCIceCandidate = None
    candidate_from_sdp = None
    class VideoStreamTrack:  # type: ignore[no-redef]
        kind = "video"

        def __init__(self):
            pass

logger = logging.getLogger(__name__)


def _json_safe(value):
    """把 payload 值递归转换为 json.dumps 可接受的原生类型。

    json.dumps 的 C 编码器只认精确的内建类型：np.float32 虽是 float
    的子类，仍会被拒绝（TypeError: Object of type float32 is not JSON
    serializable）——模拟器/推理输出的 pilot/angle 等正是 float32，
    曾导致遥测发送异常从 run_threaded 穿透、整车进程崩溃退出。
    """
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        # np.float32/np.float64 是 float 子类：显式转内建 float
        return float(value)
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    item = getattr(value, "item", None)  # numpy 标量/零维数组的标量接口
    if callable(item):
        try:
            return _json_safe(item())
        except Exception:
            pass
    return value


def parse_webrtc_ice_servers(value):
    """解析前后端共用的 ICE servers JSON 配置。"""
    if not value:
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            logger.warning(f"解析 DRIVE_WEBRTC_ICE_SERVERS 失败: {exc}")
            return []
    if not isinstance(value, list):
        logger.warning("DRIVE_WEBRTC_ICE_SERVERS 必须是 JSON 数组")
        return []
    return [item for item in value if isinstance(item, dict)]


@dataclass(frozen=True)
class DriveVideoFrame:
    frame_id: int
    frame: object
    timestamp: float


class DriveVideoFrameBuffer:
    """只保留最新图像帧的低延迟缓冲。"""

    def __init__(self, width: int = 320, height: int = 240,
                 clock: Callable[[], float] = time.time, history_size: int = 120,
                 upscale_only: bool = False,
                 max_width: Optional[int] = None, max_height: Optional[int] = None):
        self.width = width
        self.height = height
        self.upscale_only = upscale_only
        # 预览编码分辨率上限：模拟器「保留原生分辨率」路径（upscale_only）
        # 的帧可远大于编码器实时能力，超限帧按宽高比缩到上限内（软件编码
        # 才能跟上帧率）。上限默认 1920×1440（见 DriveApiBridge 构造注释）。
        # None = 不设限（保留原有行为）。
        self.max_width = max_width
        self.max_height = max_height
        # 诊断：DRIVE_PREVIEW_DUMP=<png路径> 时每秒落盘一帧「缩放前」的原始
        # 预览帧（模拟器渲染分辨率）。与浏览器截图对比可区分「模拟器
        # JPEG/渲染」与「VP8/显示」哪一段在损失画质。
        self._dump_path = os.environ.get("DRIVE_PREVIEW_DUMP", "").strip()
        self.clock = clock
        self.frame_id = 0
        self.latest: Optional[DriveVideoFrame] = None
        self.timestamps = deque(maxlen=history_size)
        self.lock = Lock()
        self.waiters = []
        # 模拟器模式下记录上次消费的帧到达时刻（侧信道值），用于按内容去重；
        # 实车路径侧信道恒为 None，该字段保持 None、永不触发去重。
        self._source_arrival: Optional[float] = None
        # 诊断计数:update 总调用 / 因同源去重跳过的次数(_set_frame 直推与
        # 车辆循环 run_threaded 双写时的竞态观测用)
        self.push_total = 0
        self.push_dedup_skipped = 0
        self.push_appended = 0

    def update(self, img_arr):
        if img_arr is None:
            return None
        self.push_total += 1
        self._dump_preview_frame(img_arr)

        # 模拟器模式（frame_freshness 有值）：同一到达帧被车辆循环重复轮询时
        # 直接跳过——frame_id/时间戳只随真实新帧推进，source_fps 反映真实新帧率，
        # 旧帧不再被重复编码；帧时间戳取到达时刻，把「出帧→轮询」等待纳入时延口径。
        # 实车（侧信道为 None）：保持 update 时钟 + 不去重的原行为。
        source_ts = get_source_arrival()
        if source_ts is not None and source_ts == self._source_arrival:
            self.push_dedup_skipped += 1
            return self.latest
        self.past_dedup1 = getattr(self, "past_dedup1", 0) + 1

        frame = self._resize(img_arr)
        self.past_resize = getattr(self, "past_resize", 0) + 1
        timestamp = source_ts if source_ts is not None else self.clock()
        wakeups = []
        with self.lock:
            if source_ts is not None and source_ts == self._source_arrival:
                # 并发 update 双检：预检与加锁之间已有人消费同一到达帧
                self.push_dedup_skipped += 1
                return self.latest
            self._source_arrival = source_ts
            self.frame_id += 1
            self.timestamps.append(timestamp)
            self.push_appended += 1
            self.latest = DriveVideoFrame(frame_id=self.frame_id, frame=frame, timestamp=timestamp)
            pending_waiters = []
            for waiter in self.waiters:
                last_frame_id, loop, future = waiter
                if future.cancelled() or future.done():
                    continue
                if self.frame_id > last_frame_id:
                    wakeups.append((loop, future, self.latest))
                else:
                    pending_waiters.append(waiter)
            self.waiters = pending_waiters
        for loop, future, latest in wakeups:
            loop.call_soon_threadsafe(self._set_waiter_result, future, latest)
        return self.latest

    def _dump_preview_frame(self, img_arr):
        """每秒落盘一帧缩放前的预览帧（诊断用，默认关闭）。

        落在 resize/编码之前：文件分辨率即模拟器渲染分辨率。
        imwrite 对高分辨率帧有数毫秒级开销且每秒仅一次，不影响常态帧率；
        写失败静默忽略（诊断能力绝不能拖垮视频链路）。
        """
        if not self._dump_path or cv2 is None:
            return
        now = self.clock()
        if now - getattr(self, "_last_dump_ts", 0.0) < 1.0:
            return
        self._last_dump_ts = now
        try:
            cv2.imwrite(self._dump_path,
                        cv2.cvtColor(img_arr, cv2.COLOR_RGB2BGR))
        except Exception:
            pass

    def _resize(self, img_arr):
        shape = getattr(img_arr, "shape", None)
        if shape is None or len(shape) < 2:
            return img_arr
        h, w = shape[0], shape[1]
        if h == self.height and w == self.width:
            return img_arr
        if cv2 is None:
            return img_arr
        if self.max_width and self.max_height and \
                (w > self.max_width or h > self.max_height):
            # 超过编码分辨率上限：按宽高比等比缩到上限内（尺寸取偶，yuv420 色度对齐）
            scale = min(self.max_width / w, self.max_height / h)
            target_w = max(2, int(w * scale)) // 2 * 2
            target_h = max(2, int(h * scale)) // 2 * 2
            return cv2.resize(img_arr, (target_w, target_h))
        if self.upscale_only and h >= self.height and w >= self.width:
            # 预览源分辨率已不低于目标分辨率：保留原生高分辨率帧，避免有损降采样
            #（模拟器预览「最高画质」：渲染分辨率≥ DRIVE_VIDEO_WIDTH×HEIGHT 时直接使用）。
            return img_arr
        return cv2.resize(img_arr, (self.width, self.height))

    def get_latest(self):
        with self.lock:
            return self.latest

    @staticmethod
    def _set_waiter_result(future, latest):
        if not future.done():
            future.set_result(latest)

    async def wait_for_new_frame(self, last_frame_id: int, timeout: float):
        loop = asyncio.get_running_loop()
        with self.lock:
            if self.latest is not None and self.frame_id > last_frame_id:
                return self.latest
            future = loop.create_future()
            waiter = (last_frame_id, loop, future)
            self.waiters.append(waiter)
        try:
            return await asyncio.wait_for(future, timeout=timeout)
        except asyncio.TimeoutError:
            with self.lock:
                self.waiters = [item for item in self.waiters if item[2] is not future]
            return None
        except asyncio.CancelledError:
            with self.lock:
                self.waiters = [item for item in self.waiters if item[2] is not future]
            raise

    def stats(self):
        with self.lock:
            timestamps = list(self.timestamps)
            frame_id = self.frame_id
        if len(timestamps) < 2:
            source_fps = 0.0
        else:
            elapsed = timestamps[-1] - timestamps[0]
            source_fps = 0.0 if elapsed <= 0 else (len(timestamps) - 1) / elapsed
        stats = {"source_fps": source_fps, "frame_id": frame_id,
                 "push_total": self.push_total,
                 "push_dedup_skipped": self.push_dedup_skipped,
                 "push_appended": self.push_appended,
                 "past_dedup1": getattr(self, "past_dedup1", 0),
                 "past_resize": getattr(self, "past_resize", 0)}
        # 到达间隔分布:定位「模拟器真实发送节拍 vs 客户端消费被拖慢」。
        # p50≈16.7ms = 源节拍未被拖慢;持续 ~19ms = 采集线程被共置负载(GIL)拖住。
        if len(timestamps) >= 10:
            gaps = sorted(timestamps[i + 1] - timestamps[i] for i in range(len(timestamps) - 1))
            stats["arrival_gap_p50_ms"] = round(gaps[len(gaps) // 2] * 1000, 2)
            stats["arrival_gap_p95_ms"] = round(gaps[int(len(gaps) * 0.95)] * 1000, 2)
            # 原始最近间隔采样:直观看清缺口模式(比 p50/p95 更不易被均值掩盖)
            stats["recent_gaps_ms"] = [round((timestamps[i + 1] - timestamps[i]) * 1000, 1)
                                       for i in range(max(len(timestamps) - 9, 0), len(timestamps) - 1)]
            stats["ts_tail_age_ms"] = round((time.time() - timestamps[-1]) * 1000, 1)
        # 最原始状态:长度/总跨度/绝对尾值。appends 率与 deque 导出 fps 矛盾时
        # 以此判定是「追加真慢」还是「统计口径失真」。
        stats["deque_len"] = len(timestamps)
        if timestamps:
            stats["deque_span_ms"] = round((timestamps[-1] - timestamps[0]) * 1000, 1)
            stats["deque_tail3"] = [int(t * 1000) % 100000 for t in timestamps[-3:]]
        return stats


class DriveWebRtcVideoTrack:
    """从最新帧缓冲输出真实新帧的 WebRTC 视频轨道。"""

    def __init__(self, frame_buffer: DriveVideoFrameBuffer, fps: int = 60,
                 clock: Callable[[], float] = time.time):
        self.frame_buffer = frame_buffer
        self.fps = fps
        self.clock = clock
        self.last_frame_id = 0
        self.sent_timestamps = deque(maxlen=120)
        self.sent_frames = 0
        self.stale_frames = 0
        self.stopped = False

    async def recv(self):
        if self.stopped:
            return None
        latest = self.frame_buffer.get_latest()
        if latest is None or latest.frame_id == self.last_frame_id:
            self.stale_frames += 1
            await asyncio.sleep(0)
            return None

        self.last_frame_id = latest.frame_id
        self.sent_frames += 1
        self.sent_timestamps.append(self.clock())
        return latest

    def stop(self):
        self.stopped = True

    def stats(self):
        if len(self.sent_timestamps) < 2:
            sent_fps = 0.0
        else:
            elapsed = self.sent_timestamps[-1] - self.sent_timestamps[0]
            sent_fps = 0.0 if elapsed <= 0 else (len(self.sent_timestamps) - 1) / elapsed
        return {
            "sent_fps": sent_fps,
            "sent_frames": self.sent_frames,
            "stale_frames": self.stale_frames,
        }


class DriveAiortcVideoTrack(VideoStreamTrack):
    """aiortc 使用的视频轨道：真实新帧零等待出帧，慢源按声明 fps 补重复帧。

    出帧由两部分组成（DRIVE_WEBRTC_FRAME_PACING，默认开）：
    - 真实新帧：到达即发，不等节拍（时延口径不因节拍变差）；
    - 重复帧：源速率低于声明 fps（如模拟器 20fps 硬上限）时，在节拍槽重复
      最新帧，把「发送/呈现」帧率补齐到声明 fps——内容仍随源推进，绝不伪造
      新内容。重复帧带原帧采集印章，接收端按印章去重后时延口径仍是
      「采集→首现」真实值；source_fps 如实报告内容新帧率，瓶颈可见。
    """

    # 源静默超过该秒数不再补重复帧：断流时画面必须显式停摆（浏览器看门狗
    # 随后重连），不能把冻结帧以 60fps 持续呈现成「活着」的假象。
    REPEAT_MAX_AGE_S = 1.0

    # 按到达周期 EMA 预测新帧时刻，临近时短持有补帧槽让新帧优先。
    # 持有上限封顶，源停摆时重复帧照常出；90kHz PTS 不再按整帧槽量化。
    FRESH_RACE_WINDOW_S = 0.005
    FRESH_HOLD_MAX_S = 0.012

    def __init__(self, frame_buffer: DriveVideoFrameBuffer, fps: int = 60,
                 clock: Callable[[], float] = time.time,
                 latency_probe: bool = False,
                 pacing: Optional[bool] = None,
                 pacing_clock: Callable[[], float] = time.monotonic):
        super().__init__()
        self.frame_buffer = frame_buffer
        self.fps = fps
        self.clock = clock
        self.latency_probe = latency_probe
        # 帧内时间戳印章默认关闭（日常驾驶画面纯净优先）：浏览器端「真实 E2E」
        # 徽标（像素印章读取）需要时 env DRIVE_WEBRTC_FRAME_STAMP=1 显式开启，
        # 徽标随之从帧间隔口径升级为真时延；latency_probe（显式探针）恒开，
        # 不受该 env 影响。
        stamp_env = os.environ.get("DRIVE_WEBRTC_FRAME_STAMP", "0").strip().lower()
        self.frame_stamp = bool(latency_probe) or stamp_env not in ("0", "false", "off", "no", "")
        # 帧节拍 env DRIVE_WEBRTC_FRAME_PACING=0 可关（退回只发真实新帧）；
        # pacing_clock 走单调钟（墙钟可回拨），测试可注入假钟。
        if pacing is None:
            pace_env = os.environ.get("DRIVE_WEBRTC_FRAME_PACING", "1").strip().lower()
            pacing = pace_env not in ("0", "false", "off", "no", "")
        self.pacing = bool(pacing)
        self.pacing_clock = pacing_clock
        self.interval = 1.0 / fps
        self.repeat_frames = 0
        self._next_repeat_at: Optional[float] = None
        self._last_fresh_at: Optional[float] = None
        # 新帧到达周期/迟到量 EMA：驱动「预期新帧槽位持有」的预测
        self._fresh_period_ema: Optional[float] = None
        self._fresh_lateness_ema = 0.0
        # 补帧预算（漏桶）：以 fps 速率积累、每次出帧消耗 1。重复帧允许
        # 小额欠账出帧（≥0 即发），地板 −2 兜底——任意窗口出帧数 ≤ 按 fps
        # 积累数 + 常数；源在 30~60fps 之间时总出帧速率仍被钉在声明 fps。
        self._emit_tokens = 1.0
        self._token_refill_at: Optional[float] = None
        self.last_frame_id = 0
        self.pts = 0
        # pts 墙钟锚点：RTP 时间戳 = pts * time_base，必须跟随帧的真实
        # 采集时刻推进，而非按帧号累加；90kHz 时基保留不均匀到帧间隔。
        self._pts_anchor_t: Optional[float] = None
        self._pts_anchor_pts = 0
        self._pts_next = 0
        self._fresh_pts = 0
        self._fresh_pts_at: Optional[float] = None
        self.time_base = Fraction(1, 90000)
        self.sent_timestamps = deque(maxlen=120)
        self.sent_frames = 0
        self.stale_frames = 0
        # 真实新帧触发单调保护的次数；+1 仅为一个 90kHz tick，不是一整帧。
        self.pts_bumps = 0

    def _refill_tokens(self, now: float):
        if self._token_refill_at is None:
            self._token_refill_at = now
            return
        self._emit_tokens = min(
            2.0,
            self._emit_tokens + (now - self._token_refill_at) * self.fps)
        self._token_refill_at = now

    def _advance_repeat_slot(self, now: float):
        """节拍槽按绝对晶格推进（+= interval），asyncio 唤醒抖动不积累进 60Hz
        节拍；落后超过一槽时保相位快进（跳槽），不突发追赶。"""
        self._next_repeat_at += self.interval
        if self._next_repeat_at <= now:
            behind = now - self._next_repeat_at
            self._next_repeat_at += (int(behind / self.interval) + 1) * self.interval

    def _note_fresh_arrival(self, fresh_at: float):
        """记录新帧到达节奏：周期 EMA 预测下一个新帧时刻，迟到 EMA 自动
        加大持有窗口。停摆恢复后的巨大间隔不参与估计。"""
        prev = self._last_fresh_at
        if prev is None:
            return
        delta = fresh_at - prev
        if not 0.0 < delta < 1.0:
            return
        if self._fresh_period_ema is None:
            self._fresh_period_ema = delta
            return
        eta = prev + self._fresh_period_ema * max(
            1, round((fresh_at - prev) / self._fresh_period_ema))
        self._fresh_lateness_ema = (
            0.7 * self._fresh_lateness_ema + 0.3 * max(0.0, fresh_at - eta))
        self._fresh_period_ema = 0.7 * self._fresh_period_ema + 0.3 * delta

    def _expected_fresh_hold(self, now: float) -> float:
        """预期新帧落在本槽 pts 竞速窗口（距到达不足半槽）时的持有秒数；
        0 = 不持有。封顶 FRESH_HOLD_MAX_S，源漂移/停摆时持有自然过期。"""
        if self._fresh_period_ema is None or self._last_fresh_at is None:
            return 0.0
        eta = self._last_fresh_at + self._fresh_period_ema * max(
            1, round((now - self._last_fresh_at) / self._fresh_period_ema))
        until = eta + self._fresh_lateness_ema - now
        if until > self.interval / 2:
            return 0.0
        hold = until + self.FRESH_RACE_WINDOW_S
        return min(max(hold, 0.0), self.FRESH_HOLD_MAX_S)

    def _emit(self, latest: DriveVideoFrame, fresh: bool = False) -> "av.VideoFrame":
        """出一帧（真实新帧或重复帧），推进 pts/计数并构造编码输入帧。"""
        self.sent_frames += 1
        self.sent_timestamps.append(self.clock())
        emitted_at = self.pacing_clock()
        if self._pts_anchor_t is None:
            # 首帧：以首帧时间戳为墙钟锚点，pts 从 0 起算。
            # 早期版本这里只设锚点、下面的 target 未赋值，
            # `target if target > self.pts` 抛 UnboundLocalError，
            # WebRTC 轨道首帧即崩（tests/test_drive_webrtc_track.py 回归）。
            self._pts_anchor_t = latest.timestamp
            self._pts_anchor_pts = self._pts_next
            self.pts = self._pts_next
            self._fresh_pts = self.pts
            self._fresh_pts_at = emitted_at
        else:
            if fresh:
                target = self._pts_anchor_pts + int(round(
                    (latest.timestamp - self._pts_anchor_t) * 90000))
            else:
                # 重复帧保留采集印章，但媒体时钟须随实际经过时间推进。
                target = self._fresh_pts + int(round(
                    (emitted_at - self._fresh_pts_at) * 90000))
            # 最小单调增量为 11.1us，避免整帧量化导致超频源累计漂移。
            if target > self._pts_next:
                self._pts_next = target
            else:
                if fresh:
                    self.pts_bumps += 1
                self._pts_next += 1
            self.pts = self._pts_next
            if fresh:
                self._fresh_pts = self.pts
                self._fresh_pts_at = emitted_at
        if self.frame_stamp:
            # 印章画在副本上：latest.frame 由缓冲共享（编码重试/多消费方），
            # 相机数组可能复用内存，原地画会污染自动驾驶管线输入。
            # 重复帧同样画原帧采集时刻——接收端靠它识别重复帧并去重。
            probe_frame = latest.frame.copy()
            draw_timestamp(probe_frame, latest.timestamp)
            frame = av.VideoFrame.from_ndarray(probe_frame, format="rgb24")
        else:
            frame = av.VideoFrame.from_ndarray(latest.frame, format="rgb24")
        frame.pts = self.pts
        frame.time_base = self.time_base
        return frame

    async def recv(self):
        if av is None:
            raise RuntimeError("缺少 av 依赖，无法创建 WebRTC 视频帧")

        while True:
            latest = self.frame_buffer.get_latest()
            if latest is not None and latest.frame_id != self.last_frame_id:
                self.last_frame_id = latest.frame_id
                fresh_at = self.pacing_clock()
                self._note_fresh_arrival(fresh_at)
                self._last_fresh_at = fresh_at
                if self.pacing:
                    # 真实新帧零等待立即出帧；消耗补帧预算（可短暂透支），
                    # 并把下一个补帧节拍槽锚到本次出帧之后
                    self._refill_tokens(fresh_at)
                    self._emit_tokens = max(self._emit_tokens - 1.0, -2.0)
                    self._next_repeat_at = fresh_at + self.interval
                return self._emit(latest, fresh=True)
            if self.pacing and latest is not None:
                now = self.pacing_clock()
                if self._next_repeat_at is None:
                    self._next_repeat_at = now + self.interval
                wait = self._next_repeat_at - now
                if wait <= 0:
                    # 预期新帧将至：短持有本槽，避免紧邻新帧发送冗余重复帧。
                    hold = self._expected_fresh_hold(now)
                    if hold > 0:
                        woke = await self.frame_buffer.wait_for_new_frame(
                            self.last_frame_id, timeout=hold)
                        if woke is not None:
                            continue
                        now = self.pacing_clock()
                    self._refill_tokens(now)
                    # 预算允许欠账到地板：新帧紧贴节拍槽之后到达时（源节拍
                    # 过冲），本槽已发过重复帧、新帧再立即发 = 两连发，旧逻辑
                    # 会再跳过下槽补偿 → 呈现侧 33ms 空洞。允许下槽带小额欠账
                    # 出帧把空洞填平（间隔序列回到 60Hz 均匀），地板 −2 保证
                    # 任意窗口出帧数 ≤ 按 fps 积累数 + 常数，不超发。
                    if (self._emit_tokens >= 0.0
                            and now - self._last_fresh_at <= self.REPEAT_MAX_AGE_S):
                        self._emit_tokens -= 1.0
                        self._advance_repeat_slot(now)
                        self.repeat_frames += 1
                        return self._emit(latest)
                    # 预算透支或源已静默：跳过本槽，下个节拍槽再看
                    self._advance_repeat_slot(now)
                    continue
                woke = await self.frame_buffer.wait_for_new_frame(
                    self.last_frame_id,
                    timeout=min(wait, max(self.interval, 0.05)),
                )
                if woke is not None:
                    continue
                continue
            self.stale_frames += 1
            await self.frame_buffer.wait_for_new_frame(
                self.last_frame_id,
                timeout=max(self.interval, 0.05),
            )

    def stats(self):
        if len(self.sent_timestamps) < 2:
            sent_fps = 0.0
        else:
            elapsed = self.sent_timestamps[-1] - self.sent_timestamps[0]
            sent_fps = 0.0 if elapsed <= 0 else (len(self.sent_timestamps) - 1) / elapsed
        return {
            "sent_fps": sent_fps,
            "sent_frames": self.sent_frames,
            "repeat_frames": self.repeat_frames,
            "stale_frames": self.stale_frames,
            "pts_bumps": self.pts_bumps,
        }


class DriveApiBridge:
    """车端 WebSocket 桥接 Part。"""

    # 访问令牌来源（与 web_ui/backend/auth.py 同源）：环境变量 > 令牌文件
    API_TOKEN_ENV = "DRIVE_API_TOKEN"
    API_TOKEN_FILE = Path.home() / ".donkeycar" / "drive_api.token"

    def __init__(self, server_url: str = "ws://localhost:8000/api/drive/ws",
                 role: str = "car", reconnect_interval: float = 3.0,
                 auto_start: bool = True, video_transport: str = "webrtc",
                 video_width: int = 320, video_height: int = 240,
                 video_fps: int = 60, webrtc_enabled: bool = True,
                 webrtc_ice_servers=None, webrtc_local_description_timeout: float = 8.0,
                 jpeg_quality: int = 95, preserve_source_resolution: bool = False,
                 model_loader=None, latency_probe: bool = False,
                 webrtc_video_bitrate=None, webrtc_encoder_tune=None,
                 webrtc_vp8_cpu_used=None, webrtc_max_bitrate=None,
                 webrtc_bitrate_floor=None,
                 webrtc_preview_max_width=None, webrtc_preview_max_height=None):
        # manage.py drive 注入 DRIVE_GIL_SWITCH_MS 晚于本模块 import,构造时补读一次
        _apply_gil_switch_interval()
        self.api_token = self._load_api_token()
        self.server_url = self._with_token(
            self._with_role(server_url, role), self.api_token)
        self.http_api_base = self._http_api_base(server_url)
        self.reconnect_interval = reconnect_interval
        self.video_transport = video_transport
        self.video_fps = video_fps
        self.webrtc_enabled = webrtc_enabled
        self.webrtc_local_description_timeout = webrtc_local_description_timeout
        self.webrtc_ice_servers = parse_webrtc_ice_servers(os.environ.get("DRIVE_WEBRTC_ICE_SERVERS") or webrtc_ice_servers)
        self.jpeg_quality = jpeg_quality
        self.preserve_source_resolution = preserve_source_resolution
        # issue #003 热加载：车端常驻的可原子替换模型容器（PilotHolder）。
        # 为 None 表示当前车端模板尚未接入热加载。
        self.model_loader = model_loader
        # P2 预览编码分辨率上限：preserve_source_resolution（模拟器）路径的
        # 高分辨率帧直接进软编会把帧率拖垮（历史 1080p 实测 fps 3.9/时延 447ms）。
        # 默认上限 1920×1440（4:3 最高预览档，实车 320×240 恒低于上限不受影响）；
        # 软编 VP8 在本机 1920×1080 实测 ~3.4ms/帧，上限不再构成画质瓶颈，
        # env/参数显式 0 = 关闭上限定回原生。
        self.frame_buffer = DriveVideoFrameBuffer(
            width=video_width, height=video_height,
            upscale_only=preserve_source_resolution,
            max_width=self._resolve_preview_max(
                webrtc_preview_max_width, "DRIVE_WEBRTC_PREVIEW_MAX_WIDTH", 1920),
            max_height=self._resolve_preview_max(
                webrtc_preview_max_height, "DRIVE_WEBRTC_PREVIEW_MAX_HEIGHT", 1440),
        )
        # P0 编码调优：低时延 VP8 参数（cpu-used=15 / 关降噪 / 周期关键帧 /
        # 1.5Mbps 初始码率）。进程级补丁、幂等；可用 env/参数关闭回退上游默认。
        # 码率上限/下限与速度档由 webrtc_encoder 的 resolve_* 链解析。
        if video_transport == "webrtc" and webrtc_enabled and resolve_tune_enabled(webrtc_encoder_tune):
            install_tuned_vp8_encoder(
                bitrate=resolve_video_bitrate(webrtc_video_bitrate),
                cpu_used=webrtc_vp8_cpu_used,
                max_bitrate=webrtc_max_bitrate,
                bitrate_floor=webrtc_bitrate_floor,
            )
            install_send_loop_probe()

        self.angle = 0.0
        self.throttle = 0.0
        self.brake = 0.0
        self.estop = False
        self.mode = "user"
        self.mode_latch = None
        self.recording = False
        self.recording_latch = None
        self.car_mode = None
        self.buttons: Dict[str, bool] = {}
        self.reconnect_simulator = False
        self.reset_car = False

        self.connected = False
        self.ws = None
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        # offer 处理串行锁：setLocalDescription 隐含 ICE gathering 可能耗时数秒，
        # 期间新 offer（浏览器快速重连/会话接管）会并发进入，后到的清理会把
        # 在途 peer 关掉（InvalidStateError: RTCPeerConnection is closed）。
        # 串行化保证「最后一次 offer 的处理完整胜出」。
        self._webrtc_accept_lock: Optional[asyncio.Lock] = None
        self.running = False
        self.last_frame = 0.0
        self.thread = None
        self.last_heartbeat = 0.0
        self.last_webrtc_stats = 0.0
        self.last_car_state = 0.0
        self.last_telemetry = 0.0
        self.telemetry_interval = 0.01  # 100Hz，与固件 $IMU 上行对齐
        self.last_num_records: int = 0
        # P1a 可选：车辆线程（run_threaded 调用方）钉到媒体核之外的核
        self._vehicle_pin_attempted = False
        self.active_webrtc_session_id = None
        self.webrtc_peer = None
        self.aiortc_track = None
        self.webrtc_local_description_error = None
        # offer→answer 全链路失败原因（setRemoteDescription/createAnswer/回传任一
        # 环节抛异常都会被 _accept_webrtc_offer 记到这里并上报 stats）
        self.webrtc_answer_error = None
        self.webrtc_local_description_elapsed_ms = None
        self.webrtc_answer_sent_elapsed_ms = None
        self.local_candidates_sent = 0
        self.sent_local_ice_candidates = set()
        self.webrtc_track = DriveWebRtcVideoTrack(self.frame_buffer, fps=video_fps)

        # 端到端时延探针：在推流帧上烧入捕获时刻印章（video_timestamp），
        # 供 scripts/webrtc_loop_probe.py 解码实测；env 显式开启优先于配置项
        self.latency_probe = latency_probe or os.environ.get(
            "DRIVE_WEBRTC_LATENCY_PROBE", "").strip() in ("1", "true", "True")
        # 与后端的时钟同步（NTP 式：offset = server - (t0 + rtt/2)，取 RTT 最小样本）。
        # 探针端把车端本地戳换成后端时钟域时使用；同一台机器上 offset≈0。
        self.clock_offset_ms: Optional[float] = None
        self.clock_rtt_ms: Optional[float] = None
        self._last_clock_sync = 0.0

        if auto_start:
            self.start()

    @staticmethod
    def _resolve_preview_max(param, env_name: str, default: int) -> Optional[int]:
        """预览上限优先级：参数 > env > 默认；0 = 关闭（None 传给 buffer）。"""
        value = param
        if value is None:
            env = os.environ.get(env_name, "").strip()
            if env:
                try:
                    value = int(env)
                except ValueError:
                    logger.warning(f"忽略非法 {env_name}: {env!r}")
        if value is None:
            return default
        return None if int(value) <= 0 else int(value)

    @staticmethod
    def _with_role(server_url: str, role: str) -> str:
        separator = "&" if "?" in server_url else "?"
        return f"{server_url}{separator}role={role}"

    @classmethod
    def _load_api_token(cls) -> str:
        """车端访问令牌：DRIVE_API_TOKEN 环境变量 > ~/.donkeycar/drive_api.token。

        与后端 auth.load_or_create_token 同源（后端把令牌落盘在该文件，
        同机车进程直接复用）；取不到返回 ""（后端关闭鉴权/仅回环时的常态）。
        """
        token = os.environ.get(cls.API_TOKEN_ENV, "").strip()
        if token:
            return token
        try:
            return cls.API_TOKEN_FILE.read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    @staticmethod
    def _with_token(server_url: str, token: str) -> str:
        """把访问令牌拼进 WS URL 查询串（浏览器无法给 WS 握手自定义头，
        URL 令牌是远程车端唯一的握手凭据通道）。"""
        if not token:
            return server_url
        separator = "&" if "?" in server_url else "?"
        return f"{server_url}{separator}token={quote(token, safe='')}"

    def _auth_headers(self) -> Dict[str, str]:
        """HTTP 调用的显式令牌头（与后端 auth 的 X-Donkey-Token 通道一致）。"""
        return {"X-Donkey-Token": self.api_token} if self.api_token else {}

    @staticmethod
    def _http_api_base(server_url: str) -> str:
        parsed = urlsplit(server_url)
        scheme = "https" if parsed.scheme == "wss" else "http"
        path = parsed.path
        if path.endswith("/ws"):
            path = path[:-3]
        return urlunsplit((scheme, parsed.netloc, path.rstrip("/"), "", ""))

    def web_console_url(self) -> str:
        """返回 Web Console 前端 URL，供车辆进程启动提示使用。"""
        url = os.environ.get("DRIVE_WEB_CONSOLE_URL")
        if url:
            return url.rstrip("/")
        parsed = urlsplit(self.server_url)
        host = parsed.hostname or "localhost"
        return f"http://{host}:5188"

    def start(self):
        self.running = True
        self.thread = Thread(target=self._run_loop, daemon=True)
        self.thread.start()
        logger.info(f"DriveApiBridge 启动中，服务端地址: {self.server_url}")

    def _run_loop(self):
        # P1a 媒体线程绑核：bridge 线程 + 其编码线程池钉到高容量核，
        # 避免与车辆循环（numpy/推理）在核间迁移互相拖慢（实测 p50 -12ms）。
        if cpu_affinity.affinity_enabled():
            media = cpu_affinity.media_cpu_set()
            if cpu_affinity.pin_current_thread(media):
                logger.info(f"bridge 线程已绑核: {sorted(media)}")
        self.loop = asyncio.new_event_loop()
        self.loop.set_exception_handler(self._handle_loop_exception)
        if cpu_affinity.affinity_enabled():
            self.loop.set_default_executor(ThreadPoolExecutor(
                max_workers=4,
                initializer=cpu_affinity.pin_current_thread,
                initargs=(cpu_affinity.media_cpu_set(),),
            ))
        asyncio.set_event_loop(self.loop)
        self.loop.run_until_complete(self._connect_loop())

    def _handle_loop_exception(self, loop, context):
        message = str(context.get("message", ""))
        exception = context.get("exception")
        exception_text = repr(exception) if exception is not None else ""
        if any(token in f"{message} {exception_text}" for token in (
            "Transaction.__retry",
            "RTCIceTransport is closed",
            "NoneType",
            "sendto",
            "call_exception_handler",
        )):
            logger.debug(f"忽略已关闭 WebRTC ICE 传输的延迟回调: {message} {exception_text}")
            return
        loop.default_exception_handler(context)

    async def _connect_loop(self):
        if websockets is None:
            logger.error("缺少 websockets 依赖，无法连接 Web Console Drive")
            return

        while self.running:
            try:
                async with websockets.connect(self.server_url, **WS_NO_PROXY_KWARGS) as ws:
                    self.ws = ws
                    self.connected = True
                    logger.info("已连接到 Web Console Drive 服务端")
                    try:
                        await self._sync_clock()
                    except Exception as exc:
                        logger.debug(f"时钟同步失败（不影响主链路）: {exc!r}")
                    try:
                        async for message in ws:
                            try:
                                self._handle_message(json.loads(message))
                            except json.JSONDecodeError:
                                continue
                    finally:
                        self.connected = False
                        self.ws = None
            except Exception as e:
                server_url = getattr(self, "server_url", "")
                if "localhost" in server_url or "127.0.0.1" in server_url:
                    logger.warning(
                        f"连接失败，{self.reconnect_interval}s 后重连: {e}"
                        "（提示：server_url 包含 localhost/127.0.0.1，"
                        "若车端与后端不在同一机器，请通过 DRIVE_API_SERVER_URL "
                        "环境变量或配置项指定后端真实的局域网 IP，"
                        "例如 ws://192.168.1.10:8000/api/drive/ws）"
                    )
                else:
                    logger.warning(f"连接失败，{self.reconnect_interval}s 后重连: {e}")
            # 无论连接异常还是被服务端正常关闭（新车端连接接管时旧连接被 close），
            # 一律按 reconnect_interval 退避重连：多个车端实例并存时会互踢对方下线，
            # 无退避的热重连会打成每秒上百次的连接风暴（线上实测复现）
            await asyncio.sleep(self.reconnect_interval)

    def _handle_message(self, msg: dict):
        """处理服务端发来的控制消息。"""
        if msg.get("type") == "webrtc_signal":
            self._handle_webrtc_signal(msg)
            return
        if msg.get("type") == "reconnect_simulator":
            self.reconnect_simulator = True
            return
        if msg.get("type") == "reset_car":
            self.reset_car = True
            return
        if msg.get("type") in ("load_model", "restart_with_model"):
            # issue #003 热加载：运行时原子替换推理模型，无需重启车端进程。
            # restart_with_model 是旧后端的兼容别名（无 request_id，best-effort）。
            self._handle_load_model(msg)
            return
        if msg.get("type") == "request_car_state":
            self._send_car_state(self.last_num_records)
            return
        # 任一非法字段都归零，避免半提交或断连后旧油门残留。
        if "angle" in msg or "throttle" in msg:
            try:
                values = {}
                for field in ("angle", "throttle"):
                    if field not in msg:
                        continue
                    value = float(msg[field])
                    if not math.isfinite(value) or not -1.0 <= value <= 1.0:
                        raise ValueError(f"{field} outside [-1, 1]")
                    values[field] = value
            except (TypeError, ValueError):
                logger.warning("忽略非法控制数值并归零: angle=%r throttle=%r",
                               msg.get("angle"), msg.get("throttle"))
                self.angle = 0.0
                self.throttle = 0.0
            else:
                self.angle = values.get("angle", self.angle)
                self.throttle = values.get("throttle", self.throttle)
        # 刹车踏板 0..1：独立解析，缺失/畸形一律归 0。与 angle/throttle 的锁存
        # 语义不同——漂移 AUTO 引擎与按钮/录制帧不带 brake，必须释放踏板，
        # 防止刹车卡在旧值
        try:
            self.brake = min(1.0, max(0.0, float(msg.get("brake") or 0.0)))
        except (TypeError, ValueError):
            logger.warning("忽略畸形 brake 数值: %r，按 0 处理", msg.get("brake"))
            self.brake = 0.0
        # B4 急停锁存：与 brake「缺失即释放」相反——漂移 AUTO 引擎与按钮/录制
        # 帧不带 estop，绝不能因此解除急停保持；只有显式字段才更新（前端 60Hz
        # 控制帧总带该字段，解除由前端显式发 false）。任意真值都视为按下
        # （fail-safe：畸形输入朝「刹停」方向失效）
        if "estop" in msg:
            self.estop = bool(msg["estop"])
        if "drive_mode" in msg:
            self.mode_latch = msg["drive_mode"]
        if "recording" in msg:
            self.recording_latch = bool(msg["recording"])
        if "car_mode" in msg:
            try:
                value = int(msg["car_mode"])
                if value in (0, 1, 2):
                    self.car_mode = value
                else:
                    logger.warning("忽略非法 car_mode 命令: %r", msg["car_mode"])
            except (TypeError, ValueError):
                logger.warning("忽略非法 car_mode 命令: %r", msg["car_mode"])
        if "buttons" in msg:
            self.buttons.update(msg["buttons"])

    def _handle_load_model(self, msg: dict):
        """处理 Web 端「热加载模型」请求：后台线程加载，完成后回 model_loaded ACK。"""
        request_id = msg.get("request_id")
        model_path = msg.get("model_path")
        model_type = msg.get("model_type")

        def _fail(error: str):
            self._send_json({
                "type": "model_loaded",
                "request_id": request_id,
                "success": False,
                "error": error,
            })

        if self.model_loader is None:
            _fail("当前车端模板未接入模型热加载，请更新车端 manage.py 后重启")
            return
        if not model_path or not isinstance(model_path, str):
            _fail("model_path 无效")
            return
        path = os.path.abspath(os.path.expanduser(model_path))
        if not os.path.exists(path):
            _fail(f"模型文件不存在: {path}")
            return
        # 放到线程池加载：TFLite/TF 载入可能耗时数百毫秒到数秒，
        # 不能阻塞 WS 事件循环，否则心跳/遥测会停顿。
        self._run_async(self._async_load_model(request_id, path, model_type))

    async def _async_load_model(self, request_id, path: str, model_type):
        try:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(
                None, self.model_loader.load, path, model_type)
        except Exception as e:
            logger.error("热加载模型失败: %s", e, exc_info=True)
            self._send_json({
                "type": "model_loaded",
                "request_id": request_id,
                "success": False,
                "error": str(e),
            })
            return
        logger.info("热加载模型完成: %s (%s)", path, model_type)
        self._send_json({
            "type": "model_loaded",
            "request_id": request_id,
            "success": True,
            "model": path,
            "model_type": model_type,
        })

    def _send_json(self, payload: dict):
        if not self.loop or not self.ws:
            return
        asyncio.run_coroutine_threadsafe(
            self.ws.send(json.dumps(_json_safe(payload))), self.loop
        )

    def _handle_webrtc_signal(self, msg: dict):
        """处理 WebRTC 信令。"""
        if msg.get("signal_type") == "offer" and msg.get("session_id"):
            self.active_webrtc_session_id = msg["session_id"]
            self._run_async(self._accept_webrtc_offer(msg))
        if msg.get("signal_type") == "ice":
            self._handle_webrtc_ice(msg)

    def _run_async(self, coro):
        if self.loop and self.loop.is_running():
            return asyncio.run_coroutine_threadsafe(coro, self.loop)
        return asyncio.run(coro)

    def _build_webrtc_configuration(self):
        if not self.webrtc_ice_servers or RTCConfiguration is None or RTCIceServer is None:
            return None
        ice_servers = []
        allowed_keys = {"urls", "username", "credential", "credentialType"}
        for server in self.webrtc_ice_servers:
            kwargs = {key: value for key, value in server.items() if key in allowed_keys}
            if "urls" not in kwargs:
                continue
            try:
                ice_servers.append(RTCIceServer(**kwargs))
            except Exception as exc:
                logger.warning(f"忽略无效 WebRTC ICE server 配置: {exc}")
        if not ice_servers:
            return None
        return RTCConfiguration(iceServers=ice_servers)

    async def _close_webrtc_peer(self, peer):
        close = getattr(peer, "close", None)
        if not close:
            return
        try:
            result = close()
            if asyncio.iscoroutine(result):
                await result
        except Exception as exc:
            logger.debug(f"关闭旧 WebRTC PeerConnection 时忽略异常: {type(exc).__name__}: {exc!r}")

    async def _accept_webrtc_offer(self, msg: dict):
        if RTCPeerConnection is None or RTCSessionDescription is None:
            logger.warning("缺少 aiortc 依赖，无法建立 WebRTC PeerConnection")
            return

        if self._webrtc_accept_lock is None:
            # 绑定到 bridge 事件循环；各 offer 处理在同一循环上排队
            self._webrtc_accept_lock = asyncio.Lock()
        async with self._webrtc_accept_lock:
            # offer 处理任何一步失败都必须可见：本协程经 run_coroutine_threadsafe
            # 调度、future 无人 await，异常会被静默吞掉——真机曾表现为浏览器永久
            # MJPEG 降级，stats 里 answer/ICE 全部停滞且无任何日志可查
            self.webrtc_answer_error = None
            try:
                await self._accept_webrtc_offer_inner(msg)
            except Exception as exc:
                self.webrtc_answer_error = f"{type(exc).__name__}: {exc!r}"
                logger.warning(
                    "WebRTC offer 处理失败（浏览器将因收不到 answer 降级 MJPEG）: %s",
                    self.webrtc_answer_error, exc_info=True)

    async def _accept_webrtc_offer_inner(self, msg: dict):
        if self.webrtc_peer is not None:
            await self._close_webrtc_peer(self.webrtc_peer)
            self.webrtc_peer = None

        configuration = self._build_webrtc_configuration()
        peer = RTCPeerConnection(configuration=configuration) if configuration is not None else RTCPeerConnection()
        self.webrtc_peer = peer
        self.webrtc_local_description_error = None
        self.webrtc_local_description_elapsed_ms = None
        self.webrtc_answer_sent_elapsed_ms = None
        self.local_candidates_sent = 0
        self.sent_local_ice_candidates = set()
        if hasattr(peer, "on"):
            @peer.on("icecandidate")
            def on_icecandidate(candidate):
                self._handle_local_ice_candidate(candidate)
        self.aiortc_track = DriveAiortcVideoTrack(self.frame_buffer, fps=self.video_fps,
                                                  latency_probe=self.latency_probe)
        peer.addTrack(self.aiortc_track)
        await peer.setRemoteDescription(RTCSessionDescription(sdp=msg.get("sdp", ""), type="offer"))
        answer = await peer.createAnswer()
        started_at = time.time()
        await self._post_webrtc_answer_async(msg["session_id"], answer.sdp)
        self.webrtc_answer_sent_elapsed_ms = (time.time() - started_at) * 1000.0
        try:
            await asyncio.wait_for(peer.setLocalDescription(answer), timeout=self.webrtc_local_description_timeout)
            self.webrtc_local_description_elapsed_ms = (time.time() - started_at) * 1000.0
            self._post_local_ice_candidates_from_sdp(msg["session_id"], getattr(peer.localDescription, "sdp", ""))
        except Exception as exc:
            self.webrtc_local_description_elapsed_ms = (time.time() - started_at) * 1000.0
            self.webrtc_local_description_error = f"{type(exc).__name__}: {exc!r}"
            logger.warning(f"设置 WebRTC local description 失败，保留已回传 answer: {self.webrtc_local_description_error}")

    def _handle_webrtc_ice(self, msg: dict):
        if msg.get("session_id") != self.active_webrtc_session_id or self.webrtc_peer is None:
            return
        candidate = msg.get("candidate")
        if not candidate:
            return
        self._run_async(self.webrtc_peer.addIceCandidate(self._build_remote_ice_candidate(candidate)))

    def _build_remote_ice_candidate(self, candidate: dict):
        if candidate_from_sdp is not None and candidate.get("candidate"):
            parsed = candidate_from_sdp(candidate["candidate"])
            if isinstance(parsed, dict):
                parsed["sdpMid"] = candidate.get("sdpMid")
                parsed["sdpMLineIndex"] = candidate.get("sdpMLineIndex")
            else:
                setattr(parsed, "sdpMid", candidate.get("sdpMid"))
                setattr(parsed, "sdpMLineIndex", candidate.get("sdpMLineIndex"))
            return parsed
        if RTCIceCandidate is not None:
            return RTCIceCandidate(**candidate)
        return candidate

    def _candidate_key(self, candidate: dict) -> str:
        return "|".join([
            str(candidate.get("candidate", "")),
            str(candidate.get("sdpMid", "")),
            str(candidate.get("sdpMLineIndex", "")),
        ])

    def _post_local_ice_candidate_once(self, session_id: str, candidate: dict):
        if session_id != self.active_webrtc_session_id:
            return
        key = self._candidate_key(candidate)
        if key in self.sent_local_ice_candidates:
            return
        self.sent_local_ice_candidates.add(key)
        self.local_candidates_sent += 1
        self._run_async(self._post_webrtc_ice_async(session_id, candidate))

    def _extract_ice_candidates_from_sdp(self, sdp: str):
        candidates = []
        sdp_mid = None
        sdp_mline_index = -1
        for raw_line in sdp.splitlines():
            line = raw_line.strip()
            if line.startswith("m="):
                sdp_mline_index += 1
                sdp_mid = None
                continue
            if line.startswith("a=mid:"):
                sdp_mid = line.removeprefix("a=mid:")
                continue
            if not line.startswith("a=candidate:"):
                continue
            candidates.append({
                "candidate": line.removeprefix("a="),
                "sdpMid": sdp_mid,
                "sdpMLineIndex": max(sdp_mline_index, 0),
            })
        return candidates

    def _post_local_ice_candidates_from_sdp(self, session_id: str, sdp: str):
        if session_id != self.active_webrtc_session_id:
            return
        for candidate in self._extract_ice_candidates_from_sdp(sdp):
            self._post_local_ice_candidate_once(session_id, candidate)

    def _handle_local_ice_candidate(self, candidate):
        if not self.active_webrtc_session_id or candidate is None:
            return
        candidate_text = candidate.to_sdp() if hasattr(candidate, "to_sdp") else getattr(candidate, "candidate", None)
        if not candidate_text:
            return
        self._post_local_ice_candidate_once(self.active_webrtc_session_id, {
            "candidate": candidate_text,
            "sdpMid": getattr(candidate, "sdpMid", None),
            "sdpMLineIndex": getattr(candidate, "sdpMLineIndex", None),
        })

    def _post_json(self, path: str, payload: dict):
        url = f"{self.http_api_base}{path}"
        response = _direct_session.post(
            url, json=payload, timeout=3, headers=self._auth_headers())
        response.raise_for_status()
        return response

    async def _post_json_async(self, path: str, payload: dict):
        """在线程池中执行同步 HTTP 请求，避免阻塞 asyncio 事件循环。"""
        url = f"{self.http_api_base}{path}"
        loop = asyncio.get_running_loop()
        response = await loop.run_in_executor(
            None, lambda: _direct_session.post(
                url, json=payload, timeout=3, headers=self._auth_headers())
        )
        response.raise_for_status()
        return response

    async def _get_json_async(self, path: str, timeout: float = 3.0):
        url = f"{self.http_api_base}{path}"
        loop = asyncio.get_running_loop()
        response = await loop.run_in_executor(
            None, lambda: _direct_session.get(
                url, timeout=timeout, headers=self._auth_headers())
        )
        response.raise_for_status()
        return response.json()

    async def _sync_clock(self, samples: int = 5):
        """NTP 式采样后端 /time，取 RTT 最小样本估算本机→后端时钟偏移。

        自身不抛异常：时钟同步是探针的辅助能力，失败只降级（offset 维持
        上次值/None），调用点（连接循环、run_threaded 保鲜）无需各自兜底。
        """
        best_rtt = None
        best_offset = None
        try:
            for _ in range(samples):
                t0 = time.time()
                resp = await self._get_json_async("/time")
                t1 = time.time()
                rtt = t1 - t0
                offset = float(resp.get("server_time", t1)) - (t0 + rtt / 2.0)
                if best_rtt is None or rtt < best_rtt:
                    best_rtt, best_offset = rtt, offset
        except Exception as exc:
            logger.debug(f"时钟同步采样失败（保留上次结果）: {exc!r}")
            return
        self.clock_rtt_ms = best_rtt * 1000.0
        self.clock_offset_ms = best_offset * 1000.0
        self._last_clock_sync = time.time()

    def _post_webrtc_answer(self, session_id: str, sdp: str):
        self._post_json("/webrtc/answer", {
            "session_id": session_id,
            "sdp": sdp,
            "type": "answer",
        })

    async def _post_webrtc_answer_async(self, session_id: str, sdp: str):
        await self._post_json_async("/webrtc/answer", {
            "session_id": session_id,
            "sdp": sdp,
            "type": "answer",
        })

    def _post_webrtc_ice(self, session_id: str, candidate: dict):
        self._post_json("/webrtc/ice", {
            "session_id": session_id,
            "source": "car",
            "candidate": candidate,
        })

    async def _post_webrtc_ice_async(self, session_id: str, candidate: dict):
        await self._post_json_async("/webrtc/ice", {
            "session_id": session_id,
            "source": "car",
            "candidate": candidate,
        })

    def _send_webrtc_stats(self):
        if not self.active_webrtc_session_id:
            return
        source_stats = self.frame_buffer.stats()
        track = self.aiortc_track or self.webrtc_track
        track_stats = track.stats()
        # 预览帧实际编码尺寸（画质验收口径：应等于模拟器渲染分辨率）与
        # 编码器实际生效码率/速度档
        latest = self.frame_buffer.get_latest()
        frame_width = frame_height = None
        if latest is not None:
            shape = getattr(latest.frame, "shape", None)
            if shape is not None and len(shape) >= 2:
                frame_height, frame_width = int(shape[0]), int(shape[1])
        self._send_json({
            "type": "webrtc_stats",
            "session_id": self.active_webrtc_session_id,
            "source_fps": source_stats.get("source_fps", 0.0),
            "frame_width": frame_width,
            "frame_height": frame_height,
            "declared_fps": int(self.video_fps),
            "encoder": tuned_encoder_stats(),
            "arrival_gap_p50_ms": source_stats.get("arrival_gap_p50_ms"),
            "arrival_gap_p95_ms": source_stats.get("arrival_gap_p95_ms"),
            "push_total": source_stats.get("push_total", 0),
            "push_dedup_skipped": source_stats.get("push_dedup_skipped", 0),
            "push_appended": source_stats.get("push_appended", 0),
            "past_dedup1": source_stats.get("past_dedup1", 0),
            "past_resize": source_stats.get("past_resize", 0),
            "recent_gaps_ms": source_stats.get("recent_gaps_ms"),
            "ts_tail_age_ms": source_stats.get("ts_tail_age_ms"),
            "deque_len": source_stats.get("deque_len"),
            "deque_span_ms": source_stats.get("deque_span_ms"),
            "deque_tail3": source_stats.get("deque_tail3"),
            "send_loop": send_loop_stats(),
            "sent_fps": track_stats.get("sent_fps", 0.0),
            "stale_frames": track_stats.get("stale_frames", 0),
            "pts_bumps": track_stats.get("pts_bumps", 0),
            "peer_connection_state": getattr(self.webrtc_peer, "connectionState", None),
            "ice_connection_state": getattr(self.webrtc_peer, "iceConnectionState", None),
            "ice_gathering_state": getattr(self.webrtc_peer, "iceGatheringState", None),
            "local_description_error": self.webrtc_local_description_error,
            "answer_error": self.webrtc_answer_error,
            "local_description_elapsed_ms": self.webrtc_local_description_elapsed_ms,
            "answer_sent_elapsed_ms": self.webrtc_answer_sent_elapsed_ms,
            "local_candidates_sent": self.local_candidates_sent,
            "clock_offset_ms": self.clock_offset_ms,
            "clock_rtt_ms": self.clock_rtt_ms,
        })

    def _send_heartbeat(self):
        self._send_json({"type": "heartbeat"})

    def _send_car_state(self, num_records=0):
        self._send_json({
            "num_records": int(num_records or 0),
            "drive_mode": self.mode,
            "recording": bool(self.recording),
        })

    def _send_frame(self, img_arr, num_records=0, mode=None, recording=None):
        if cv2 is None:
            return
        frame = cv2.cvtColor(img_arr, cv2.COLOR_RGB2BGR)
        ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, self.jpeg_quality])
        if not ok:
            return
        frame_b64 = base64.b64encode(encoded.tobytes()).decode("ascii")
        self._send_json({
            "type": "frame",
            "data": frame_b64,
            "num_records": int(num_records or 0),
            "drive_mode": mode or self.mode,
            "recording": recording if recording is not None else self.recording,
        })

    def _maybe_send_telemetry(self, now, **fields):
        """按 telemetry_interval 节流发送遥测；未连接或无字段时不发。

        内部入参名（imu_gz 等）映射为消息字段名（gz 等），对齐固件 WebConsole。
        """
        if not self.connected:
            return
        if now - self.last_telemetry < self.telemetry_interval:
            return
        field_name_map = {
            "imu_gz": "gz", "imu_gx": "gx", "imu_gy": "gy",
            "imu_ax": "ax", "imu_ay": "ay", "imu_az": "az",
            "steering": "steering", "throttle": "throttle",
            "pilot_angle": "pilot_angle", "pilot_throttle": "pilot_throttle",
            "rc_steering": "rc_steering", "rc_throttle": "rc_throttle",
            "rc_mode": "rc_mode", "rc_park": "rc_park",
            "drift_yaw_error": "dye",
            "drift_steering_correction": "dsc",
            "drift_throttle_mode": "dtm",
            "sim_connected": "sim_connected",
        }
        payload = {"type": "telemetry", "t": int(now * 1000)}
        for arg_name, value in fields.items():
            if value is None:
                continue
            msg_key = field_name_map.get(arg_name, arg_name)
            payload[msg_key] = value
        if len(payload) <= 2:
            # 仅含 type/t，无任何遥测字段，不发
            return
        self.last_telemetry = now
        try:
            self._send_json(payload)
        except Exception as e:
            # 遥测发送失败只记录不抛出：与帧发送同款防护，避免序列化等
            # 异常从 run_threaded 穿透导致 vehicle 停机（issue #003）
            logger.debug(f"发送遥测失败: {e}")

    def update(self):
        return None

    def run_threaded(self, img_arr=None, num_records=0, mode=None, recording=None,
                    imu_gz=None, imu_gx=None, imu_gy=None,
                    imu_ax=None, imu_ay=None, imu_az=None,
                    steering=None, throttle=None,
                    pilot_angle=None, pilot_throttle=None,
                    rc_steering=None, rc_throttle=None,
                    rc_mode=None, rc_park=None,
                    drift_yaw_error=None, drift_steering_correction=None,
                    drift_throttle_mode=None, sim_connected=None):
        # P1a 可选绑核：默认关闭（车辆线程保持全核自由度，实车推理不受限）；
        # DRIVE_WEBRTC_AFFINITY_PIN_VEHICLE=1 时钉到媒体核之外的核（实测再省 ~3ms）
        if not self._vehicle_pin_attempted:
            self._vehicle_pin_attempted = True
            if (cpu_affinity.affinity_enabled()
                    and cpu_affinity.pin_vehicle_thread_enabled()):
                cpus = cpu_affinity.vehicle_cpu_set()
                if cpu_affinity.pin_current_thread(cpus):
                    logger.info(f"车辆线程已绑核: {sorted(cpus)}（DRIVE_WEBRTC_AFFINITY_PIN_VEHICLE=1）")
        if img_arr is not None and self.video_transport == "webrtc":
            self.frame_buffer.update(img_arr)
            now = time.time()
            if self.connected and now - self.last_heartbeat >= 3.0:
                self.last_heartbeat = now
                self._send_heartbeat()
            if now - self.last_webrtc_stats >= 1.0:
                self.last_webrtc_stats = now
                self._send_webrtc_stats()
            # 时钟同步保鲜（60s）：异步发起即返回，绝不阻塞车辆循环
            if now - self._last_clock_sync >= 60.0 and self.loop is not None and self.loop.is_running():
                self._last_clock_sync = now
                try:
                    asyncio.run_coroutine_threadsafe(self._sync_clock(), self.loop)
                except Exception:
                    pass
            if now - self.last_car_state >= 1.0:
                self.last_car_state = now
                self.last_num_records = int(num_records or 0)
                self._send_car_state(self.last_num_records)
            aiortc_sent_frames = getattr(self.aiortc_track, "sent_frames", 0)
            if (RTCPeerConnection is None or av is None or aiortc_sent_frames == 0) and self.connected and now - self.last_frame > 0.05:
                self.last_frame = now
                self.last_num_records = int(num_records or 0)
                try:
                    self._send_frame(img_arr, self.last_num_records, mode, recording)
                except Exception as e:
                    logger.debug(f"发送降级帧失败: {e}")
        else:
            now = time.time()
            if now - self.last_car_state >= 1.0:
                self.last_car_state = now
                self.last_num_records = int(num_records or 0)
                self._send_car_state(self.last_num_records)
            if self.connected and img_arr is not None and now - self.last_frame > 0.05:
                self.last_frame = now
                self.last_num_records = int(num_records or 0)
                try:
                    self._send_frame(img_arr, self.last_num_records, mode, recording)
                except Exception as e:
                    logger.debug(f"发送帧失败: {e}")

        self._maybe_send_telemetry(now, imu_gz=imu_gz, imu_gx=imu_gx, imu_gy=imu_gy,
                                   imu_ax=imu_ax, imu_ay=imu_ay, imu_az=imu_az,
                                   steering=steering, throttle=throttle,
                                   pilot_angle=pilot_angle, pilot_throttle=pilot_throttle,
                                   rc_steering=rc_steering, rc_throttle=rc_throttle,
                                   rc_mode=rc_mode, rc_park=rc_park,
                                   drift_yaw_error=drift_yaw_error,
                                   drift_steering_correction=drift_steering_correction,
                                   drift_throttle_mode=drift_throttle_mode,
                                   sim_connected=sim_connected)

        if mode is not None:
            self.mode = mode
        if self.mode_latch is not None:
            self.mode = self.mode_latch
            self.mode_latch = None

        if recording is not None:
            self.recording = recording
        if self.recording_latch is not None:
            self.recording = self.recording_latch
            self.recording_latch = None

        car_mode_cmd = self.car_mode

        buttons = self.buttons
        self.buttons = {}
        reconnect = self.reconnect_simulator
        self.reconnect_simulator = False
        reset_car = self.reset_car
        self.reset_car = False
        # 返回元组（10 元组，位置与模板 outputs 严格一致）：
        # (angle, throttle, mode, recording, buttons, reconnect_simulator,
        #  car_mode_cmd, reset_car, brake, estop)。brake/estop 追加在末位，
        # 前 8 位语义不变。
        return self.angle, self.throttle, self.mode, self.recording, buttons, reconnect, car_mode_cmd, reset_car, self.brake, self.estop

    def run(self, img_arr=None, num_records=0, mode=None, recording=None,
            imu_gz=None, imu_gx=None, imu_gy=None,
            imu_ax=None, imu_ay=None, imu_az=None,
            steering=None, throttle=None,
            pilot_angle=None, pilot_throttle=None,
            rc_steering=None, rc_throttle=None,
            rc_mode=None, rc_park=None,
            drift_yaw_error=None, drift_steering_correction=None,
            drift_throttle_mode=None, sim_connected=None):
        return self.run_threaded(img_arr, num_records, mode, recording,
                                 imu_gz=imu_gz, imu_gx=imu_gx, imu_gy=imu_gy,
                                 imu_ax=imu_ax, imu_ay=imu_ay, imu_az=imu_az,
                                 steering=steering, throttle=throttle,
                                 pilot_angle=pilot_angle, pilot_throttle=pilot_throttle,
                                 rc_steering=rc_steering, rc_throttle=rc_throttle,
                                 rc_mode=rc_mode, rc_park=rc_park,
                                 drift_yaw_error=drift_yaw_error,
                                 drift_steering_correction=drift_steering_correction,
                                 drift_throttle_mode=drift_throttle_mode,
                                 sim_connected=sim_connected)

    def shutdown(self):
        self.running = False
        self.webrtc_track.stop()
        if self.loop and self.loop.is_running() and self.webrtc_peer is not None:
            try:
                asyncio.run_coroutine_threadsafe(self._close_webrtc_peer(self.webrtc_peer), self.loop)
            except Exception:
                pass
            self.webrtc_peer = None
        if self.loop and self.ws:
            try:
                asyncio.run_coroutine_threadsafe(self.ws.close(), self.loop)
            except Exception:
                pass
        logger.info("DriveApiBridge 已停止")
