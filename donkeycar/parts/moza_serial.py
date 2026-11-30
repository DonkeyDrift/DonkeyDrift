#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MOZA R3 串口力反馈（rs21）帧构造与设备写入层。

协议规格见 WheelLink 仓库 `docs/moza-r3-serial-ffb-protocol.md`（2026-11-15
抓包 → 解析 → 合成复放 → 手感验证闭环）。本模块是 WheelLink 生产实现
（`Rs21Frame.cs` / `Rs21SerialFfbDevice.cs`，F0–F5 实机验收）的 Python 移植，
帧字节与发送语义字节级对齐，勿单独"优化"任何常量：

- **帧流即效果**：按 ~30Hz（33ms 节流）连续发振动图案帧即出力；效果关闭时
  持续发停止帧（Pit House 同款"停止命令流"），立即断力。
- **停止帧字节 6 必须保持 01**（通道有效标志）：全零帧（字节 6=00）会被基座
  当无效命令忽略，效果自然衰减 0.5~1s（2026-11-17 抓包实锤，急停安全语义）。
- **打开端口不调 SetCommState/termios**（裸打开 + 纯写）：沿用端口现存线配置。
  Windows 用裸 CreateFileW（GENERIC_WRITE + 共享读写），POSIX 用 os.open(O_WRONLY)
  ——两者都不碰波特率配置。
- **冷启动直发有效**：无 Pit House / MOZADeviceService 会话时无需任何预热序列。

帧格式（15 字节，振动图案流 `2d 13 77`）::

    7E 0A 2D 13 77 00 01 01 00 FREQ PERIOD_H PERIOD_L AMP_H AMP_L CK

    - FREQ   = (int)freqHz（与 period 独立编码，互不反算）
    - PERIOD = round(327680 / freqHz)  u16 大端
    - AMP    = floor(gain01 × 65536)   u16 大端（gain=1.0 截为 65535）
    - CK     = (Σ 含 7E 不含 CK 的全部字节 + 0x0D) & 0xFF
"""
import math
import sys
import time

# 振动帧总长（含起始 7E 与末尾校验和）。
VIBRATION_FRAME_LENGTH = 15

# 校验和种子：CK = (Σ帧内全部字节含 7E、不含 CK，再 +0x0D) & 0xFF。
CHECKSUM_SEED = 0x0D

# 频率参数换算常量：period = round(327680 / freqHz)（freqByte = (int)freqHz 独立编码）。
FREQ_SCALE = 327680.0

# period 下限：保证单字节 freqByte 不溢出（327680/1285 ≈ 254.9）。
MIN_PERIOD = 1285

# 帧间隔（毫秒）：33ms ≈ 30Hz，与 Pit House 实测发送节奏一致。
FRAME_INTERVAL_MS = 33

# 颤动载波默认频率（Hz）：30Hz 手心可感。
TREMOR_HZ = 30.0


class SerialPortError(OSError):
    """串口打开/写入失败（设备不存在、USB 拔出等）。"""


class SerialPortBusyError(SerialPortError):
    """串口被占用（MOZA Pit House / MOZADeviceService 独占）→ 调用方降级。"""


def checksum(frame_without_checksum):
    """校验和：CK = (Σ(含 7E、不含 CK 的全部字节) + 0x0D) & 0xFF。"""
    return (CHECKSUM_SEED + sum(frame_without_checksum)) & 0xFF


def build_vibration_frame(freq_hz, gain01):
    """构造振动图案帧。发送节奏（~30Hz）由设备层节流，本函数只负责字节。

    频率字段为独立双编码（实测 Pit House 帧回归得出）：freqByte = (int)freqHz，
    period = round(327680/freqHz)——二者互不反算（30Hz → freqByte=30、period=10923）。

    :param freq_hz: 载波频率 Hz，内部钳制到 [5,250]（period 为 u16，下限约 5Hz）。
    :param gain01: 强度 0..1，编码为 Q16 大端（amp = floor(gain×65536)，1.0 截为 65535）。
    """
    freq_hz = min(max(freq_hz, 5.0), 250.0)
    freq_byte = int(freq_hz)
    period = int(round(FREQ_SCALE / freq_hz))
    period = min(max(period, MIN_PERIOD), 65535)
    amp = int(math.floor(min(max(gain01, 0.0), 1.0) * 65536.0))
    amp = min(amp, 65535)  # gain=1.0 → 65536，截为 u16 满度

    frame = bytearray(VIBRATION_FRAME_LENGTH)
    frame[0] = 0x7E
    frame[1] = 0x0A
    frame[2] = 0x2D
    frame[3] = 0x13
    frame[4] = 0x77
    frame[5] = 0x00
    frame[6] = 0x01
    frame[7] = 0x01
    frame[8] = 0x00
    frame[9] = freq_byte
    frame[10] = (period >> 8) & 0xFF
    frame[11] = period & 0xFF
    frame[12] = (amp >> 8) & 0xFF
    frame[13] = amp & 0xFF
    frame[14] = checksum(frame[:14])
    return bytes(frame)


def build_stop_frame():
    """显式停止帧（关使能变体）：Pit House"点停止"时刻实测发出的帧
    （7e 0a 2d 13 77 00 01 00 00 00 00 00 00 00 4d，2026-11-17 抓包）。

    字节 6 = 通道有效标志**必须保持 01**——全零帧（字节 6=00）会被基座当无效
    命令忽略，效果自然衰减 0.5~1s；字节 7 置 00 = 关效果 → 立即断力。
    """
    frame = bytearray(VIBRATION_FRAME_LENGTH)
    frame[0] = 0x7E
    frame[1] = 0x0A
    frame[2] = 0x2D
    frame[3] = 0x13
    frame[4] = 0x77
    frame[5] = 0x00
    frame[6] = 0x01  # 通道标志保留（00 = 基座忽略此帧）
    frame[7] = 0x00  # 关效果
    frame[14] = checksum(frame[:14])
    return bytes(frame)


class Rs21SerialFfbDevice:
    """MOZA R3 串口力反馈设备（薄层，Python 移植自 WheelLink `Rs21SerialFfbDevice.cs`）。

    线程约定与 C# 版一致：全部方法假定单线程调用（WheelFfb 的 update 线程）；
    close() 例外（释放路径），内部幂等。

    测试缝隙：直接构造注入 writer/clock（不触硬件）::

        Rs21SerialFfbDevice(writer=buf.write, device_name='fake', clock=fake_ms)
    """

    def __init__(self, writer, device_name, clock=None, closer=None):
        self._write_raw = writer
        self._close_fn = closer
        self._now = clock if clock is not None else (lambda: time.monotonic() * 1000.0)
        self.device_name = device_name

        self._last_send_ms = None
        self._tremor_gain = 0.0
        self._tremor_hz = TREMOR_HZ
        self._pulse_gain = 0.0
        self._pulse_until_ms = float('-inf')
        self._active = False  # 是否处于"发帧中"（决定停止时是否补停止帧）
        self._closed = False

    # -- 打开 ----------------------------------------------------------

    @classmethod
    def open(cls, port_name):
        """打开真实串口。失败（端口不存在 / 被 Pit House 独占）抛 SerialPortError。

        打开策略与 C# 生产实现一致：裸打开 + 纯写，**不调 SetCommState/termios**，
        沿用端口现存线配置（协议文档 §1"复放时不要动配置"）。
        """
        name = (port_name or '').strip()
        if not name:
            raise ValueError('port_name 不能为空')
        if sys.platform == 'win32':
            return cls._open_windows(name)
        return cls._open_posix(name)

    @classmethod
    def _open_windows(cls, port_name):
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        generic_write = 0x40000000
        share_read_write = 0x00000003
        open_existing = 3
        invalid_handle = ctypes.c_void_p(-1).value

        create_file_w = kernel32.CreateFileW
        create_file_w.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                                  wintypes.DWORD, ctypes.c_void_p,
                                  wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
        create_file_w.restype = wintypes.HANDLE
        write_file = kernel32.WriteFile
        write_file.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                               ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        write_file.restype = wintypes.BOOL

        path = port_name if port_name.startswith('\\\\.\\') else '\\\\.\\' + port_name
        handle = create_file_w(path, generic_write, share_read_write, None,
                               open_existing, 0, None)
        if not handle or handle == invalid_handle:
            err = ctypes.get_last_error()
            if err == 5:  # ERROR_ACCESS_DENIED：Pit House/MOZADeviceService 独占
                raise SerialPortBusyError(
                    err, f'打开 {port_name} 失败：端口被占用（MOZA Pit House？），'
                         f'请退出后重试（Win32={err}）')
            raise SerialPortError(err, f'打开 {port_name} 失败（Win32={err}）')

        def _write(data):
            written = wintypes.DWORD(0)
            ok = write_file(handle, data, len(data), ctypes.byref(written), None)
            if not ok or written.value != len(data):
                raise SerialPortError(
                    f'串口写入失败（Win32={ctypes.get_last_error()}，written={written.value}）')

        def _closer():
            kernel32.CloseHandle(handle)

        return cls(writer=_write, device_name=port_name, closer=_closer)

    @classmethod
    def _open_posix(cls, port_name):
        import os

        try:
            fd = os.open(port_name, os.O_WRONLY | os.O_NOCTTY)
        except PermissionError as exc:
            raise SerialPortBusyError(
                f'打开 {port_name} 失败：端口被占用（{exc}）') from exc
        except OSError as exc:
            raise SerialPortError(f'打开 {port_name} 失败（{exc}）') from exc

        def _write(data):
            n = os.write(fd, data)
            if n != len(data):
                raise SerialPortError(f'串口写入不完整（{n}/{len(data)}）')

        def _closer():
            os.close(fd)

        return cls(writer=_write, device_name=port_name, closer=_closer)

    # -- 效果控制（语义与 C# 版逐条对齐） --------------------------------

    def apply_vibration(self, freq_hz, gain01):
        """指定频率的持续振动（gain01 0..1；0 = 停止）。本层按 FRAME_INTERVAL_MS 节流。"""
        if self._closed:
            return
        self._tremor_hz = min(max(freq_hz, 1.0), 200.0)
        self._tremor_gain = min(max(gain01, 0.0), 1.0)
        self._try_send()

    def apply_tremor(self, gain01):
        """设置持续颤动强度（0..1；0 = 停止），载波固定 TREMOR_HZ。"""
        if self._closed:
            return
        self._tremor_gain = min(max(gain01, 0.0), 1.0)
        self._try_send()

    def pulse(self, gain01, duration_ms):
        """一次性脉冲：duration_ms 内以脉冲强度覆盖颤动强度（到期自动回落）。"""
        if self._closed:
            return
        self._pulse_gain = min(max(gain01, 0.0), 1.0)
        self._pulse_until_ms = self._now() + max(0, duration_ms)
        self._try_send()

    def stop_all(self):
        """立即停止全部效果：清强度并进入停止命令流（急停/failsafe 语义）。"""
        if self._closed:
            return
        self._pulse_gain = 0.0
        self._pulse_until_ms = float('-inf')
        self._tremor_gain = 0.0
        self._try_send()  # 首帧停止帧立即发；后续由调用方节拍维持停止流

    def close(self):
        """释放端口；若仍在发帧先补停止帧（进程退出路径的确定性收尾）。幂等。"""
        if self._closed:
            return
        if self._active:
            try:
                self._write_frame(build_stop_frame())
            except Exception:
                pass  # 释放失败不影响退出
        self._clear_state()
        self._closed = True
        if self._close_fn is not None:
            try:
                self._close_fn()
            except Exception:
                pass

    # -- 内部 -----------------------------------------------------------

    def _try_send(self):
        """发一帧（语义与 C# TrySend 逐条对齐）。

        强度 ≤0 且在发帧中：立即发停止帧并**保持停止命令流**——基座按最后一条
        命令执行，单条停止帧/停发会让活动效果自然衰减 0.5~1s（2026-11-17 实测）。
        从未发过帧（_active=False）则静默——无事可停，不上电刷帧。
        """
        now = self._now()
        amp = self._pulse_gain if now < self._pulse_until_ms else self._tremor_gain
        if amp <= 0:
            if not self._active:
                return
            self._write_frame(build_stop_frame())
            return

        if self._last_send_ms is not None and now - self._last_send_ms < FRAME_INTERVAL_MS:
            return

        self._last_send_ms = now
        self._write_frame(build_vibration_frame(self._tremor_hz, amp))
        self._active = True

    def _clear_state(self):
        self._last_send_ms = None
        self._tremor_gain = 0.0
        self._pulse_gain = 0.0
        self._pulse_until_ms = float('-inf')
        self._active = False

    def _write_frame(self, frame):
        self._write_raw(frame)
