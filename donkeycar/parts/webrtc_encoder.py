#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WebRTC 车端视频编码器调优（P0：降时延、提帧率）。

aiortc 1.15 的默认 Vp8Encoder 参数面向通用通话场景，在本车端
（ARM 8 核 + 同进程 numpy 车辆循环）实测有两处明显不合理：

- ``deadline=realtime`` 却配 ``cpu-used=-6``：realtime 模式的合法快档是
  0~16，-6 属于 good-quality 档取值，负载下编码耗时不降反升；
- ``noise-sensitivity=4``：开启 VP8 时域降噪，遥控画面无收益，纯耗 CPU。

2026-10-08 本机回环探针（scripts/webrtc_loop_probe.py，320×240@60 合成源）
A/B 实测：cpu-used -6→15、noise-sensitivity 4→0 后，端到端 p50
53.5→45.7ms，p95 68.4→59.4ms，stamp_fps 53.1→58.2。

同时把 gop_size 3000（≈50 分钟不出关键帧）缩到 4 秒一个：丢包后的画面
恢复不再完全依赖 PLI 请求（PLI 风暴是画面冻结感的常见放大器）。

初始码率从 500kbps 提到 1.5Mbps。上游 Vp8Encoder 把 ``target_bitrate`` 钳在
[250kbps, 1.5Mbps]（``codecs/vpx.py`` MAX_BITRATE），高分辨率预览（模拟器
1280×960/1920×1440）远超该上限；TunedVp8Encoder 覆写该属性，钳制区间改为
[``DRIVE_WEBRTC_BITRATE_FLOOR``（默认 0=纯按浏览器 REMB）, ``DRIVE_WEBRTC_MAX_BITRATE``
（默认 50Mbps）]。REMB 下调与显式赋值共用同一 setter，不会失控。

用法：DriveApiBridge 初始化时自动安装（默认开启）。要回退上游默认参数：

    DRIVE_WEBRTC_ENCODER_TUNE=0

要覆盖码率（bps）：

    DRIVE_WEBRTC_VIDEO_BITRATE=1000000

速度/质量档（0-16，越小质量越好越慢；默认 15 保持实车行为）：

    DRIVE_WEBRTC_VP8_CPU_USED=8
"""
import logging
import multiprocessing
import os
import time
from fractions import Fraction

logger = logging.getLogger(__name__)

DEFAULT_VIDEO_BITRATE = 1500000  # 默认 1.5 Mbps（实车 320×240@60 路径保持）
DEFAULT_GOP_SIZE = 240  # 60fps × 4s：周期关键帧，丢包恢复有界
DEFAULT_MAX_BITRATE = 50_000_000  # TunedVp8Encoder 码率上限（解除上游 1.5M 硬钳）
DEFAULT_BITRATE_FLOOR = 0  # REMB 调节下限；0 = 无下限（旧行为：上游 250kbps）
DEFAULT_VP8_CPU_USED = "15"  # libvpx 速度/质量档；越小质量越好越慢

try:
    import av
    from aiortc.codecs.vpx import Vp8Encoder, number_of_threads
    from aiortc.mediastreams import convert_timebase
    import aiortc.rtcrtpsender
except Exception:  # pragma: no cover - 与 drive_api_bridge 同策略：缺依赖只禁用 WebRTC
    av = None
    Vp8Encoder = None
    number_of_threads = None
    convert_timebase = None
    aiortc = None


# 最近创建的调优编码器（进程内单例引用）：aiortc 在 RTCRtpSender 内部创建
# 编码器、外部拿不到句柄，stats 上报实际生效码率/速度档靠构造时自登记。
_ACTIVE_ENCODER = None


def tuned_encoder_stats() -> dict:
    """当前 VP8 编码器的实际码率与速度档；未安装/未创建时为空 dict。"""
    encoder = _ACTIVE_ENCODER
    if encoder is None:
        return {}
    return {
        "target_bitrate": getattr(encoder, "target_bitrate", None),
        "cpu_used": getattr(encoder, "cpu_used", None),
    }


class TunedVp8Encoder(Vp8Encoder if Vp8Encoder is not None else object):
    """上游 Vp8Encoder 的低时延替换：仅改编码器创建参数，收发/打包全兼容。

    encode() 复制自 aiortc 1.15 ``codecs/vpx.py``（该库在 codec context
    创建上没有留子类钩子），升级 aiortc 时需对照上游差异。

    与上游差异：``target_bitrate`` 的钳制区间由 [250kbps, 1.5Mbps] 改为
    [min_bitrate（默认 250kbps）, max_bitrate（默认 50Mbps）]——高分辨率
    预览需要远超 1.5Mbps 的码率。REMB 下调与显式赋值共用同一 setter。
    """

    def __init__(self, bitrate: int = DEFAULT_VIDEO_BITRATE,
                 gop_size: int = DEFAULT_GOP_SIZE,
                 cpu_used: str = DEFAULT_VP8_CPU_USED,
                 max_bitrate: int = DEFAULT_MAX_BITRATE,
                 min_bitrate: int = DEFAULT_BITRATE_FLOOR):
        self.cpu_used = str(cpu_used)
        self.max_bitrate = int(max_bitrate or 0)
        self.min_bitrate = int(min_bitrate or 0)
        super().__init__()
        self.target_bitrate = int(bitrate)
        self.gop_size = int(gop_size)
        # 配置码率即天花板：REMB 估算只允许在 [floor, 配置码率] 内调节（下调为主，
        # 回升不越过配置值）。高帧率下 aiortc 接收端（回环探针）的 REMB 估算会
        # 虚高到 50M+，若不把上限收缩到配置值，码率会被顶满上限、编码器反复重建
        # （码率变化 >10% 触发）并拖慢帧率——实测 1440p120 从 ~93fps 掉到 83fps。
        if self.max_bitrate > 0:
            self.max_bitrate = min(self.max_bitrate, self.target_bitrate)
        global _ACTIVE_ENCODER
        _ACTIVE_ENCODER = self

    @property
    def target_bitrate(self) -> int:
        # 上游把值存在名字改写后的 _Vp8Encoder__target_bitrate 里，覆写属性
        # 必须显式用改写后的名字，否则读写的不是同一份存储。
        return self._Vp8Encoder__target_bitrate

    @target_bitrate.setter
    def target_bitrate(self, bitrate: int) -> None:
        floor = self.min_bitrate if self.min_bitrate > 0 else 250000
        bitrate = max(floor, int(bitrate))
        if self.max_bitrate > 0:
            bitrate = min(bitrate, self.max_bitrate)
        self._Vp8Encoder__target_bitrate = bitrate

    def encode(self, frame, force_keyframe: bool = False):
        _t0 = time.perf_counter()
        if frame.format.name != "yuv420p":
            frame = frame.reformat(format="yuv420p")

        if self.codec and (
            frame.width != self.codec.width
            or frame.height != self.codec.height
            # 码率变化超过 10%（REMB 下调）时重建编码器使新码率生效
            or abs(self.target_bitrate - self.codec.bit_rate) / self.codec.bit_rate
            > 0.1
        ):
            self.codec = None

        if force_keyframe:
            frame.pict_type = av.video.frame.PictureType.I

        if self.codec is None:
            self.codec = av.CodecContext.create("libvpx", "w")
            self.codec.width = frame.width
            self.codec.height = frame.height
            self.codec.bit_rate = self.target_bitrate
            self.codec.pix_fmt = "yuv420p"
            self.codec.gop_size = self.gop_size
            self.codec.qmin = 2
            self.codec.qmax = 56
            self.codec.options = {
                "bufsize": str(self.target_bitrate),
                # realtime 模式速度/质量档（上游为 good-quality 档的 -6）
                "cpu-used": self.cpu_used,
                "deadline": "realtime",
                "lag-in-frames": "0",
                "minrate": str(self.target_bitrate),
                "maxrate": str(self.target_bitrate),
                # 关闭时域降噪（上游为 4，纯耗 CPU）
                "noise-sensitivity": "0",
                "overshoot-pct": "15",
                "partitions": "0",
                "static-thresh": "1",
                "undershoot-pct": "100",
            }
            self.codec.thread_count = number_of_threads(
                frame.width * frame.height, multiprocessing.cpu_count()
            )

        data_to_send = b""
        for package in self.codec.encode(frame):
            data_to_send += bytes(package)

        payloads = self._packetize(data_to_send, self.picture_id)
        timestamp = convert_timebase(frame.pts, frame.time_base, Fraction(1, 90000))
        self.picture_id = (self.picture_id + 1) % (1 << 15)
        SEND_LOOP["encode_work_s"] += time.perf_counter() - _t0
        return payloads, timestamp


_installed = False

# 发送循环分段耗时(诊断):_run_rtp 是 recv→编码(await 线程池)→逐包发送的
# 串行循环,单帧串行耗时直接决定发送帧率上限。encode_s 只含编码 await,
# send_s 只含发包;loop_s = 相邻两帧 _next_encoded_frame 入口间隔(真实节拍)。
SEND_LOOP = {"frames": 0, "encode_s": 0.0, "send_s": 0.0,
             "loop_s": 0.0, "t_prev": None, "first_at": None, "last_reset": None,
             "encode_work_s": 0.0}


def install_send_loop_probe():
    """给 aiortc RTCRtpSender 串行发送循环装计时探针(进程级、幂等)。"""
    if aiortc is None:
        return False
    from aiortc.rtcrtpsender import RTCRtpSender
    from aiortc.rtcdtlstransport import RTCDtlsTransport

    if getattr(RTCRtpSender, "_donkeydrift_probed", False):
        return True

    orig_next = RTCRtpSender._next_encoded_frame

    async def timed_next(self, codec):
        now = time.perf_counter()
        if SEND_LOOP["t_prev"] is not None:
            SEND_LOOP["loop_s"] += now - SEND_LOOP["t_prev"]
        SEND_LOOP["t_prev"] = now
        t0 = now
        try:
            return await orig_next(self, codec)
        finally:
            SEND_LOOP["encode_s"] += time.perf_counter() - t0
            SEND_LOOP["frames"] += 1

    orig_send = RTCDtlsTransport._send_rtp

    async def timed_send(self, data):
        t0 = time.perf_counter()
        try:
            return await orig_send(self, data)
        finally:
            SEND_LOOP["send_s"] += time.perf_counter() - t0

    RTCRtpSender._next_encoded_frame = timed_next
    RTCRtpSender._donkeydrift_probed = True
    RTCDtlsTransport._send_rtp = timed_send
    RTCDtlsTransport._donkeydrift_probed = True
    logger.info("已安装发送循环计时探针")
    return True


def send_loop_stats():
    """返回并清零发送循环统计;loop_avg = 串行循环真实帧节拍(秒/帧)。"""
    frames = SEND_LOOP["frames"]
    stats = {
        "frames": frames,
        "encode_avg_ms": round(SEND_LOOP["encode_s"] / frames * 1000, 2) if frames else 0.0,
        "encode_work_ms": round(SEND_LOOP["encode_work_s"] / frames * 1000, 2) if frames else 0.0,
        "send_avg_ms": round(SEND_LOOP["send_s"] / frames * 1000, 2) if frames else 0.0,
        "loop_avg_ms": round(SEND_LOOP["loop_s"] / max(frames - 1, 1) * 1000, 2) if frames > 1 else 0.0,
    }
    for key in ("frames", "encode_s", "send_s", "loop_s", "encode_work_s"):
        SEND_LOOP[key] = 0.0
    SEND_LOOP["t_prev"] = None
    return stats


def resolve_video_bitrate(param=None) -> int:
    """码率优先级：构造参数 > DRIVE_WEBRTC_VIDEO_BITRATE > 默认 1.5Mbps。"""
    if param is not None:
        return int(param)
    env = os.environ.get("DRIVE_WEBRTC_VIDEO_BITRATE", "").strip()
    if env:
        try:
            return int(env)
        except ValueError:
            logger.warning(f"忽略非法 DRIVE_WEBRTC_VIDEO_BITRATE: {env!r}")
    return DEFAULT_VIDEO_BITRATE


def resolve_tune_enabled(param=None) -> bool:
    """调优开关优先级：构造参数 > DRIVE_WEBRTC_ENCODER_TUNE > 默认开。"""
    if param is not None:
        return bool(param)
    return os.environ.get("DRIVE_WEBRTC_ENCODER_TUNE", "").strip().lower() not in (
        "0", "false", "no", "off",
    )


def resolve_vp8_cpu_used(param=None) -> str:
    """速度/质量档优先级：构造参数 > DRIVE_WEBRTC_VP8_CPU_USED > 默认 15。"""
    value = param
    if value is None:
        value = os.environ.get("DRIVE_WEBRTC_VP8_CPU_USED", "").strip()
    if value is None or str(value).strip() == "":
        return DEFAULT_VP8_CPU_USED
    try:
        return str(max(0, min(16, int(value))))
    except (TypeError, ValueError):
        logger.warning(f"忽略非法 DRIVE_WEBRTC_VP8_CPU_USED: {value!r}")
        return DEFAULT_VP8_CPU_USED


def _resolve_int_env(param, env_name: str, default: int) -> int:
    """构造参数 > env > 默认的整数解析（config 传出的字符串亦可）。"""
    value = param
    if value is None:
        value = os.environ.get(env_name, "").strip() or None
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        logger.warning(f"忽略非法 {env_name}: {value!r}")
        return default


def resolve_max_bitrate(param=None) -> int:
    """码率上限优先级：构造参数 > DRIVE_WEBRTC_MAX_BITRATE > 默认 50Mbps。"""
    value = _resolve_int_env(param, "DRIVE_WEBRTC_MAX_BITRATE", DEFAULT_MAX_BITRATE)
    return value if value > 0 else DEFAULT_MAX_BITRATE


def resolve_bitrate_floor(param=None) -> int:
    """REMB 下限优先级：构造参数 > DRIVE_WEBRTC_BITRATE_FLOOR > 默认 0。"""
    value = _resolve_int_env(param, "DRIVE_WEBRTC_BITRATE_FLOOR", DEFAULT_BITRATE_FLOOR)
    return value if value > 0 else 0


def install_tuned_vp8_encoder(bitrate: int = DEFAULT_VIDEO_BITRATE,
                              gop_size: int = DEFAULT_GOP_SIZE,
                              cpu_used=None,
                              max_bitrate=None,
                              bitrate_floor=None) -> bool:
    """把 aiortc 的 VP8 编码器替换为调优版（进程级、幂等）。

    只拦截 VP8；协商到其他编码器（如 H264）时回落上游实现。
    cpu_used / max_bitrate / bitrate_floor 走 resolve_* 优先级（参数 > env > 默认）。
    返回是否安装成功（缺 aiortc/av 依赖时 False）。
    """
    global _installed
    if aiortc is None or Vp8Encoder is None:
        return False
    if _installed:
        return True

    cpu = resolve_vp8_cpu_used(cpu_used)
    maxbr = resolve_max_bitrate(max_bitrate)
    floor = resolve_bitrate_floor(bitrate_floor)
    global _ACTIVE_ENCODER
    _ACTIVE_ENCODER = None

    original_get_encoder = aiortc.rtcrtpsender.get_encoder

    def get_encoder(codec):
        if getattr(codec, "name", "") == "VP8":
            return TunedVp8Encoder(bitrate=bitrate, gop_size=gop_size,
                                   cpu_used=cpu, max_bitrate=maxbr,
                                   min_bitrate=floor)
        return original_get_encoder(codec)

    aiortc.rtcrtpsender.get_encoder = get_encoder
    _installed = True
    logger.info(
        "已安装调优 VP8 编码器: cpu-used=%s noise-sensitivity=0 gop=%d "
        "码率=%dbps 上限=%dbps 下限=%dbps"
        "（DRIVE_WEBRTC_ENCODER_TUNE=0 可回退）",
        cpu, gop_size, bitrate, maxbr, floor,
    )
    return True
