#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合成车端视频源：以精确节拍生成运动画面，喂给 DriveApiBridge 真实链路。

用途：无需真实相机/实车即可闭环验证 WebRTC 视频链路的帧率与时延。
生成的画面为滚动条纹 + 逐帧变化内容（逼编码器持续出帧，不会跳帧）。
配合 scripts/webrtc_loop_probe.py 构成完整闭环测试。

用法：
  python scripts/synthetic_car_video.py --server ws://127.0.0.1:8123/api/drive/ws \
      --fps 60 --probe
"""
import argparse
import os
import signal
import sys
import time
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from donkeycar.parts.drive_api_bridge import DriveApiBridge  # noqa: E402


_GRID_CACHE: dict = {}


def _grid(width: int, height: int) -> tuple:
    """按 (width, height) 缓存的 uint8 坐标平面（进程内一次性构造）。"""
    key = (width, height)
    if key not in _GRID_CACHE:
        yy, xx = np.mgrid[0:height, 0:width]
        _GRID_CACHE[key] = (yy.astype(np.uint8), xx.astype(np.uint8))
    return _GRID_CACHE[key]


def generate_frame(counter: int, width: int, height: int) -> np.ndarray:
    """滚动对角条纹：每帧内容唯一且持续运动。

    uint8 环绕运算（溢出自动 mod 256）+ 坐标平面缓存：高分辨率
    （1280×960/1920×1440）下每帧生成仍只需数毫秒，合成源才能以真实
    120fps 节拍喂帧——旧 int64 mgrid 全量运算在 1440p 约 15ms/帧，
    120fps 场景会「测不动源」（生成比节拍还慢）。
    """
    yy, xx = _grid(width, height)
    phase = np.uint8(counter * 3)
    r = (xx + yy + phase) * 5
    g = (xx - yy + np.uint8(counter * 6)) * 7
    b = (xx // 2 + np.uint8(counter * 9)) * 11
    return np.stack([r, g, b], axis=2)


def main() -> int:
    # 低负载纪律：合成源自降优先级，不抢用户前台工作
    try:
        os.nice(10)
    except (AttributeError, OSError):
        pass
    parser = argparse.ArgumentParser(description="合成车端 60fps 视频源")
    parser.add_argument("--server", default="ws://127.0.0.1:8000/api/drive/ws")
    parser.add_argument("--fps", type=float, default=60.0, help="内容生产节拍（捕获帧率）")
    parser.add_argument("--video-fps", type=int, default=60,
                        help="声明给 WebRTC 轨道的视频帧率（与内容节拍解耦，"
                             "对应实车 DRIVE_VIDEO_FPS=60 + 模拟器 20fps 源）")
    parser.add_argument("--width", type=int, default=320)
    parser.add_argument("--height", type=int, default=240)
    parser.add_argument("--probe", action="store_true", help="开启时延印章")
    args = parser.parse_args()

    bridge = DriveApiBridge(
        server_url=args.server,
        role="car",
        video_transport="webrtc",
        video_width=args.width,
        video_height=args.height,
        video_fps=args.video_fps,
        auto_start=True,
        latency_probe=args.probe,
    )

    running = True

    def _stop(_sig, _frm):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    print(f"合成源启动：{args.fps:.1f}fps {args.width}x{args.height} → {args.server}"
          f"{'（探针印章开）' if args.probe else ''}", flush=True)
    counter = 0
    interval = 1.0 / args.fps
    next_tick = time.monotonic()
    dropped_ticks = 0
    while running:
        next_tick += interval
        sleep = next_tick - time.monotonic()
        if sleep > 0:
            # 分层睡眠：粗睡到 2ms 内再自旋对齐。time.sleep 过冲 ~1-3ms，
            # 会让「60fps 源」实测间隔 p95 到 20ms——真实相机是硬件节拍
            # （±<1ms），合成源须贴近硬件口径，否则测的是 Python 调度抖动
            if sleep > 0.002:
                time.sleep(sleep - 0.002)
            while time.monotonic() < next_tick:
                pass
        else:
            # 节拍落后（GC/调度抖动）：跳过补偿，避免突发补帧
            dropped_ticks += 1
            next_tick = time.monotonic()
        bridge.run_threaded(img_arr=generate_frame(counter, args.width, args.height),
                            num_records=0)
        counter += 1

    bridge.shutdown()
    print(f"合成源退出：共 {counter} 帧，掉拍 {dropped_ticks}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
