"""MOZA R3 串口力反馈帧构造与设备层测试。

Golden 帧取自协议文档 `docs/moza-r3-serial-ffb-protocol.md` §3 的合成示例与
标定样本（全部经实机复放验证）；停止帧字节 6=01 是急停安全语义（2026-11-17
抓包实锤），单独断言锁死。
"""
import pytest

from donkeydrifter.parts.moza_serial import (
    FRAME_INTERVAL_MS,
    Rs21SerialFfbDevice,
    SerialPortBusyError,
    SerialPortError,
    build_stop_frame,
    build_vibration_frame,
    checksum,
)

# 协议文档 §3 合成示例：30Hz @ 50% 单帧（实机手感验证过）
GOLDEN_30HZ_50PCT = bytes.fromhex('7e 0a 2d 13 77 00 01 01 00 1e 2a ab 80 00 c1')
# 协议文档 §3 停止帧（Pit House"点停止"时刻抓包）
GOLDEN_STOP = bytes.fromhex('7e 0a 2d 13 77 00 01 00 00 00 00 00 00 00 4d')


class FakeClock:
    def __init__(self):
        self.ms = 0.0

    def __call__(self):
        return self.ms

    def advance(self, ms):
        self.ms += ms


def _device(clock=None):
    frames = []
    dev = Rs21SerialFfbDevice(writer=frames.append, device_name='fake', clock=clock or FakeClock())
    return dev, frames


# ---------------------------------------------------------------- 帧构造

def test_golden_vibration_frame_30hz_50pct():
    """30Hz@50% 合成帧与实机复放样本逐字节一致。"""
    assert build_vibration_frame(30.0, 0.5) == GOLDEN_30HZ_50PCT


def test_golden_stop_frame():
    """停止帧与抓包样本逐字节一致。"""
    assert build_stop_frame() == GOLDEN_STOP


def test_stop_frame_keeps_channel_flag_and_clears_enable():
    """安全语义：字节 6=01 保留（00=基座忽略）、字节 7=00 关效果。"""
    frame = build_stop_frame()
    assert frame[6] == 0x01
    assert frame[7] == 0x00


def test_vibration_frame_flags():
    frame = build_vibration_frame(30.0, 0.5)
    assert frame[:5] == bytes.fromhex('7e 0a 2d 13 77')
    assert frame[6] == 0x01
    assert frame[7] == 0x01


def test_period_formula_samples_from_protocol():
    """文档扫频回归样本：(freq, period) 对全量吻合。"""
    samples = [(100.0, 0x0CCD), (50.0, 0x199A), (40.0, 0x2000), (20.0, 0x4000)]
    for freq, period in samples:
        frame = build_vibration_frame(freq, 0.5)
        assert (frame[10] << 8 | frame[11]) == period, f'{freq}Hz period 编码不匹配'


def test_freq_byte_independent_of_period():
    """双编码独立：30Hz → freqByte=30、period=10923（period 反算为 29，不可互推）。"""
    frame = build_vibration_frame(30.0, 0.5)
    assert frame[9] == 30
    assert (frame[10] << 8 | frame[11]) == 10923


@pytest.mark.parametrize('gain01,expected', [
    (0.58, 0x947A),  # 38010 = floor(0.58×65536)（文档标定样本）
    (0.62, 0x9EB8),  # 40632 = floor(0.62×65536)（文档标定样本）
    (1.0, 0xFFFF),   # 65536 截为 u16 满度
    (1.5, 0xFFFF),   # 超范围钳制
    (0.0, 0x0000),
    (-0.2, 0x0000),
])
def test_amp_encoding_and_clamps(gain01, expected):
    frame = build_vibration_frame(30.0, gain01)
    assert (frame[12] << 8 | frame[13]) == expected


def test_freq_clamp_bounds():
    """帧层钳制 [5,250]（period u16 下限约 5Hz）。"""
    assert build_vibration_frame(1.0, 0.5)[9] == 5
    assert build_vibration_frame(300.0, 0.5)[9] == 250


def test_checksum_matches_formula():
    """CK = (Σ 含 7E 不含 CK 全部字节 + 0x0D) & 0xFF。"""
    for frame in (GOLDEN_30HZ_50PCT, GOLDEN_STOP,
                  build_vibration_frame(23.5, 0.77)):
        assert checksum(frame[:-1]) == frame[-1]


# ---------------------------------------------------------------- 设备层

def test_vibration_frames_throttled_to_frame_interval():
    clock = FakeClock()
    dev, frames = _device(clock)
    dev.apply_tremor(0.5)
    dev.apply_tremor(0.5)
    assert len(frames) == 1  # 33ms 内不重发
    clock.advance(FRAME_INTERVAL_MS)
    dev.apply_tremor(0.5)
    assert len(frames) == 2


def test_stop_stream_unthrottled_while_active():
    """活动 → 强度归零：每次调用都发停止帧（停止命令流，立即断力）。"""
    clock = FakeClock()
    dev, frames = _device(clock)
    dev.apply_tremor(0.5)
    assert len(frames) == 1
    dev.apply_tremor(0.0)
    dev.apply_tremor(0.0)
    dev.apply_tremor(0.0)
    assert len(frames) == 4
    assert frames[1:] == [GOLDEN_STOP] * 3


def test_silent_when_never_active():
    """从未出过力：0 强度不上电刷帧（无事可停）。"""
    dev, frames = _device()
    dev.apply_tremor(0.0)
    dev.stop_all()
    assert frames == []


def test_pulse_overrides_tremor_until_expiry():
    clock = FakeClock()
    dev, frames = _device(clock)
    dev.apply_tremor(0.5)
    clock.advance(FRAME_INTERVAL_MS)
    dev.pulse(1.0, 200)          # 脉冲覆盖
    clock.advance(FRAME_INTERVAL_MS)
    dev.apply_tremor(0.5)        # 仍处脉冲期 → 用脉冲强度
    assert (frames[2][12] << 8 | frames[2][13]) == 0xFFFF
    clock.advance(200)           # 脉冲到期回落
    dev.apply_tremor(0.5)
    assert (frames[3][12] << 8 | frames[3][13]) == 0x8000


def test_apply_vibration_sets_freq_byte():
    dev, frames = _device()
    dev.apply_vibration(30.0, 0.5)
    assert frames[0] == GOLDEN_30HZ_50PCT


def test_apply_vibration_clamps_freq_to_1_200():
    """设备层钳 [1,200]（帧层再钳 [5,250]，wire 上 0.5Hz → freqByte=5）。"""
    clock = FakeClock()
    dev, frames = _device(clock)
    dev.apply_vibration(0.5, 0.5)
    assert frames[0][9] == 5
    clock.advance(FRAME_INTERVAL_MS)
    dev.apply_vibration(300.0, 0.5)
    assert frames[1][9] == 200


def test_stop_all_clears_pulse_and_streams_stop():
    clock = FakeClock()
    dev, frames = _device(clock)
    dev.apply_tremor(0.5)
    dev.pulse(1.0, 1000)
    clock.advance(FRAME_INTERVAL_MS)
    dev.stop_all()
    assert frames[-1] == GOLDEN_STOP
    clock.advance(FRAME_INTERVAL_MS)
    dev.apply_tremor(0.0)  # 引擎节拍维持停止流
    assert frames[-1] == GOLDEN_STOP


def test_close_writes_stop_frame_when_active_and_is_idempotent():
    clock = FakeClock()
    closed = []
    frames = []
    dev = Rs21SerialFfbDevice(writer=frames.append, device_name='fake',
                              clock=clock, closer=lambda: closed.append(1))
    dev.apply_tremor(0.5)
    dev.close()
    dev.close()
    assert frames[-1] == GOLDEN_STOP
    assert closed == [1]
    dev.apply_tremor(0.9)  # 关闭后静默
    assert len(frames) == 2


def test_close_silent_when_never_active():
    closed = []
    frames = []
    dev = Rs21SerialFfbDevice(writer=frames.append, device_name='fake',
                              clock=FakeClock(), closer=lambda: closed.append(1))
    dev.close()
    assert frames == []
    assert closed == [1]


def test_open_rejects_empty_port():
    with pytest.raises(ValueError):
        Rs21SerialFfbDevice.open('  ')


def test_serial_error_hierarchy():
    """占用错误可被单独捕获（Pit House 降级路径依赖）。"""
    assert issubclass(SerialPortBusyError, SerialPortError)
    assert issubclass(SerialPortError, OSError)
