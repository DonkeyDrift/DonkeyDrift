"""WheelFfb Part、wheel profile 规范化与 gym 遥测适配器测试。

效果映射/降级/停止流语义全部走注入假时钟 + 假设备，不触硬件。
"""
import json
import os

import pytest

from donkeydrifter.parts.moza_serial import (
    SerialPortBusyError,
    SerialPortError,
)
from donkeydrifter.parts.wheel_ffb import (
    DEFAULT_WHEEL_PROFILE,
    FfbTelemetry,
    GymTelemetryAdapter,
    JOLT_COOLDOWN_MS,
    OPEN_RETRY_MS,
    PROFILE_RELOAD_TICKS,
    ROAD_BASE_GAIN,
    ROAD_FREQ_MAX_HZ,
    ROAD_FREQ_MIN_HZ,
    WheelFfb,
    WheelFfbConfig,
    load_wheel_profile,
    merge_wheel_profile,
)


class FakeClock:
    def __init__(self):
        self.ms = 0.0

    def __call__(self):
        return self.ms

    def advance(self, ms):
        self.ms += ms


class FakeDevice:
    def __init__(self, name='COM5', fail_write=False):
        self.device_name = name
        self.calls = []
        self.closed = False
        self.fail_write = fail_write

    def _record(self, *args):
        if self.fail_write:
            raise SerialPortError('模拟写入失败')
        self.calls.append(args)

    def apply_vibration(self, freq, gain):
        self._record('apply_vibration', freq, gain)

    def apply_tremor(self, gain):
        self._record('apply_tremor', gain)

    def pulse(self, gain, duration_ms):
        self._record('pulse', gain, duration_ms)

    def stop_all(self):
        self.calls.append(('stop_all',))

    def close(self):
        self.closed = True


class FakeFactory:
    """device_factory：可编程异常次数与出货设备。"""

    def __init__(self, device=None, errors=()):
        self.device = device or FakeDevice()
        self.errors = list(errors)
        self.ports = []

    def __call__(self, port):
        self.ports.append(port)
        if self.errors:
            raise self.errors.pop(0)
        return self.device


class FakeTelemetry:
    def __init__(self, sample=None):
        self.sample = sample or FfbTelemetry(fresh=True, speed=5.0)

    def __call__(self):
        return self.sample


def _part(telemetry=None, config=None, factory=None, clock=None, profile_path=None):
    clock = clock or FakeClock()
    factory = factory or FakeFactory()
    part = WheelFfb(
        telemetry=telemetry or FakeTelemetry(),
        profile_path=profile_path,
        config=config or WheelFfbConfig(enabled=True, port='COM5'),
        device_factory=factory,
        clock=clock,
        sleep=lambda s: None,
    )
    return part, factory, clock


# ---------------------------------------------------------------- profile

def test_merge_profile_defaults_for_missing():
    merged = merge_wheel_profile(None)
    assert merged['version'] == 2
    assert merged['steering'] == DEFAULT_WHEEL_PROFILE['steering']
    assert merged['ffb']['enabled'] is False
    assert merged['ffb']['effects']['roadTexture']['gain'] == 0.6
    assert merged['ffb']['effects']['collision']['gain'] == 1.0


def test_merge_profile_pedal_partial_keeps_pedal_center_default():
    """部分字段合并也必须继承踏板默认 center=-1（不能落到 steering 的 0）。"""
    merged = merge_wheel_profile({'throttle': {'axis': 3}})
    assert merged['throttle']['axis'] == 3
    assert merged['throttle']['center'] == -1.0
    assert merged['brake']['center'] == -1.0


def test_merge_profile_clamps_and_type_fallbacks():
    merged = merge_wheel_profile({
        'steering': {'axis': 'x', 'deadzone': 0.9, 'max': 5, 'center': 3.0, 'invert': 1},
        'buttons': ['a', 2],
        'ffb': {'enabled': 1, 'port': '  COM5  ', 'gainMaster': 9.0,
                'effects': {'collision': {'gain': -1}, 'roadTexture': {'enabled': 'yes'}}},
    })
    assert merged['steering']['axis'] == 0        # 非法 → 默认
    assert merged['steering']['deadzone'] == 0.5  # 钳制
    assert merged['steering']['max'] == 1.0
    assert merged['steering']['center'] == 1.0
    assert merged['steering']['invert'] is True
    assert merged['buttons'] == [-1, 2, -1, -1]   # 部分数组按位解析：非法/缺位 → -1（与前端一致）
    assert merged['ffb']['enabled'] is True
    assert merged['ffb']['port'] == 'COM5'
    assert merged['ffb']['gainMaster'] == 2.0
    assert merged['ffb']['effects']['collision']['gain'] == 0.0
    assert merged['ffb']['effects']['roadTexture']['enabled'] is True
    assert 'version' in merged and merged['version'] == 2


def test_merge_profile_drops_unknown_keys():
    merged = merge_wheel_profile({'steering': {'axis': 1, 'hack': True}, 'evil': 1})
    assert 'hack' not in merged['steering']
    assert 'evil' not in merged


def test_load_wheel_profile_missing_file_returns_defaults(tmp_path):
    profile = load_wheel_profile(str(tmp_path / 'wheel_profile.json'))
    assert profile == merge_wheel_profile(None)


def test_load_wheel_profile_corrupt_file_returns_defaults(tmp_path):
    path = tmp_path / 'wheel_profile.json'
    path.write_text('{broken', encoding='utf-8')
    profile = load_wheel_profile(str(path))
    assert profile == merge_wheel_profile(None)


def test_load_wheel_profile_roundtrip(tmp_path):
    path = tmp_path / 'wheel_profile.json'
    path.write_text(json.dumps({'ffb': {'enabled': True, 'port': 'COM7'}}), encoding='utf-8')
    profile = load_wheel_profile(str(path))
    assert profile['ffb']['enabled'] is True
    assert profile['ffb']['port'] == 'COM7'


def test_config_from_profile_mapping():
    cfg = WheelFfbConfig.from_profile(merge_wheel_profile({
        'ffb': {'enabled': True, 'port': 'COM5', 'gainMaster': 0.5,
                'effects': {'collision': {'enabled': False, 'gain': 2.0},
                            'roadTexture': {'gain': 0.2}}},
    }))
    assert cfg.enabled is True
    assert cfg.port == 'COM5'
    assert cfg.gain_master == 0.5
    assert cfg.collision_enabled is False
    assert cfg.collision_gain == 2.0
    assert cfg.road_texture_gain == 0.2


# ---------------------------------------------------------------- gym 适配器

class _Gym:
    def __init__(self, info, connected=True):
        self.info = info
        self.connected = connected


def test_gym_telemetry_adapter_reads_info_and_freshness():
    adapter = GymTelemetryAdapter(_Gym({'speed': 12.0, 'collision_impulse': 3.0,
                                        'hit': 'none'}, connected=False))
    sample = adapter()
    assert sample.speed == 12.0
    assert sample.collision_impulse == 3.0
    assert sample.hit == 'none'
    assert sample.fresh is False


def test_gym_telemetry_adapter_tolerates_missing_keys():
    adapter = GymTelemetryAdapter(_Gym({}, connected=True))
    sample = adapter()
    assert sample.speed == 0.0
    assert sample.collision_impulse == 0.0
    assert sample.hit == 'none'
    assert sample.fresh is True


# ---------------------------------------------------------------- 效果映射

def test_fresh_speed_drives_road_texture():
    telem = FakeTelemetry(FfbTelemetry(speed=5.0, fresh=True))
    part, factory, clock = _part(telemetry=telem)
    part._tick()
    device = factory.device
    assert device.calls[0][0] == 'apply_vibration'
    _, freq, gain = device.calls[0]
    speed_norm = 0.5
    assert freq == pytest.approx(ROAD_FREQ_MIN_HZ + (ROAD_FREQ_MAX_HZ - ROAD_FREQ_MIN_HZ) * speed_norm)
    assert gain == pytest.approx(ROAD_BASE_GAIN * 0.6 * 1.0 * speed_norm)


def test_speed_over_full_scale_is_clamped():
    telem = FakeTelemetry(FfbTelemetry(speed=100.0, fresh=True))
    part, factory, _ = _part(telemetry=telem)
    part._tick()
    _, freq, gain = factory.device.calls[0]
    assert freq == ROAD_FREQ_MAX_HZ
    assert gain == pytest.approx(ROAD_BASE_GAIN * 0.6)


def test_stale_telemetry_sends_zero_force():
    part, factory, _ = _part(telemetry=FakeTelemetry(FfbTelemetry(fresh=False)))
    part._tick()
    assert factory.device.calls == [('apply_tremor', 0.0)]


def test_collision_impulse_triggers_pulse_with_cooldown():
    telem = FakeTelemetry(FfbTelemetry(speed=0.0, collision_impulse=2.0, fresh=True))
    part, factory, clock = _part(telemetry=telem)
    part._tick()
    part._tick()  # 冷却期内不重发
    pulses = [c for c in factory.device.calls if c[0] == 'pulse']
    assert len(pulses) == 1
    assert pulses[0][2] > 0  # duration
    clock.advance(JOLT_COOLDOWN_MS + 1)
    part._tick()
    pulses = [c for c in factory.device.calls if c[0] == 'pulse']
    assert len(pulses) == 2


def test_hit_flag_triggers_pulse_even_without_impulse():
    telem = FakeTelemetry(FfbTelemetry(speed=0.0, hit='left', fresh=True))
    part, factory, _ = _part(telemetry=telem)
    part._tick()
    assert any(c[0] == 'pulse' for c in factory.device.calls)


def test_pulse_respects_collision_gain_config():
    telem = FakeTelemetry(FfbTelemetry(collision_impulse=2.0, fresh=True))
    cfg = WheelFfbConfig(enabled=True, port='COM5', gain_master=0.5,
                         collision_enabled=True, collision_gain=0.5)
    part, factory, _ = _part(telemetry=telem, config=cfg)
    part._tick()
    pulse = next(c for c in factory.device.calls if c[0] == 'pulse')
    assert pulse[1] == pytest.approx(0.85 * 0.5 * 0.5)


def test_collision_disabled_no_pulse():
    telem = FakeTelemetry(FfbTelemetry(collision_impulse=2.0, fresh=True))
    cfg = WheelFfbConfig(enabled=True, port='COM5', collision_enabled=False)
    part, factory, _ = _part(telemetry=telem, config=cfg)
    part._tick()
    assert not any(c[0] == 'pulse' for c in factory.device.calls)


# ---------------------------------------------------------------- 降级/生命周期

def test_disabled_config_never_opens_port():
    cfg = WheelFfbConfig(enabled=False, port='COM5')
    part, factory, _ = _part(config=cfg)
    part._tick()
    assert factory.ports == []
    assert part.status == 'disabled'


def test_port_busy_degrades_then_retries():
    factory = FakeFactory(errors=[SerialPortBusyError('Pit House 占用')])
    part, _, clock = _part(factory=factory)
    part._tick()
    assert part.status == 'port_busy'
    assert factory.device.calls == []
    part._tick()  # 重试窗口未到
    assert len(factory.ports) == 1
    clock.advance(OPEN_RETRY_MS + 1)
    part._tick()
    assert len(factory.ports) == 2
    assert part.status == 'ok'


def test_write_failure_tears_down_and_retries():
    telem = FakeTelemetry(FfbTelemetry(speed=5.0, fresh=True))
    factory = FakeFactory(device=FakeDevice(fail_write=True))
    part, _, clock = _part(telemetry=telem, factory=factory)
    part._tick()
    assert part.status == 'retrying'
    assert factory.device.closed is True
    clock.advance(OPEN_RETRY_MS + 1)
    factory.device = FakeDevice()  # 换好设备，重开成功
    part._tick()
    assert part.status == 'ok'


def test_shutdown_stops_and_closes_device():
    telem = FakeTelemetry(FfbTelemetry(speed=5.0, fresh=True))
    part, factory, _ = _part(telemetry=telem)
    part._tick()  # 出过力
    part.shutdown()
    device = factory.device
    assert device.closed is True
    assert device.calls[-1] == ('stop_all',)


def test_shutdown_idempotent_and_safe_without_device():
    part, factory, _ = _part(config=WheelFfbConfig(enabled=False))
    part.shutdown()
    part.shutdown()
    assert factory.device.calls == []


def test_run_threaded_returns_none_without_inputs():
    part, _, _ = _part()
    assert part.run_threaded() is None


def test_update_loop_uses_teardown_when_stopping():
    """update() 循环退出时必须收力关串口（finally 路径）。"""
    telem = FakeTelemetry(FfbTelemetry(speed=5.0, fresh=True))
    factory = FakeFactory()
    clock = FakeClock()
    part = WheelFfb(telemetry=telem, config=WheelFfbConfig(enabled=True, port='COM5'),
                    device_factory=factory, clock=clock, sleep=lambda s: None)
    part._tick_before = part._tick

    def tick_then_stop():
        part._tick_before()
        part._running = False

    part._tick = tick_then_stop
    part.update()
    assert factory.device.closed is True
    assert factory.device.calls[-1] == ('stop_all',)


def test_tick_swallows_telemetry_exception():
    def boom():
        raise RuntimeError('遥测炸了')

    part, factory, _ = _part(telemetry=boom)
    part._tick()  # 不抛穿
    assert factory.device.calls == [('apply_tremor', 0.0)]


# ---------------------------------------------------------------- 热更新

def test_profile_hot_reload_reopens_on_port_change(tmp_path):
    path = tmp_path / 'wheel_profile.json'
    path.write_text(json.dumps({'ffb': {'enabled': True, 'port': 'COM5'}}), encoding='utf-8')
    os.utime(path, (1000.0, 1000.0))

    factory = FakeFactory()
    part, _, clock = _part(factory=factory, profile_path=str(path))
    part._tick()
    assert factory.ports == ['COM5']

    first = factory.device
    path.write_text(json.dumps({'ffb': {'enabled': True, 'port': 'COM9'}}), encoding='utf-8')
    os.utime(path, (2000.0, 2000.0))
    for _ in range(PROFILE_RELOAD_TICKS):
        part._tick()
    assert first.closed is True          # 端口变化 → 旧设备收力关闭
    assert factory.ports[-1] == 'COM9'   # 重开到新端口


def test_profile_hot_reload_disable_tears_down(tmp_path):
    path = tmp_path / 'wheel_profile.json'
    path.write_text(json.dumps({'ffb': {'enabled': True, 'port': 'COM5'}}), encoding='utf-8')
    os.utime(path, (1000.0, 1000.0))

    factory = FakeFactory()
    part, _, clock = _part(factory=factory, profile_path=str(path))
    part._tick()

    path.write_text(json.dumps({'ffb': {'enabled': False}}), encoding='utf-8')
    os.utime(path, (2000.0, 2000.0))
    for _ in range(PROFILE_RELOAD_TICKS):
        part._tick()
    assert factory.device.closed is True
    assert part.status == 'disabled'
