#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""方向盘力反馈 Part（MOZA R3 串口振动图案流）+ wheel profile 共享配置。

数据流：模拟器遥测（speed / collision_impulse / hit）→ 效果映射 →
`moza_serial.Rs21SerialFfbDevice` 30Hz 图案帧 → MOZA R3 基座振动。

设计约束（与 MEMORY 教训一致）：

- **不参与 Memory 元组契约**：本 Part 无 inputs/outputs，遥测经构造器持有的
  适配器直接读（同 SimConnectionState 模式），不给存量 manage.py 的 8→9 元组
  再加压力（位置错位会静默截断，见 MEMORY 教训 1/5）。
- **FFB 不可用绝不影响控制回路**：串口打不开（Pit House 独占 / 设备不在）就
  降级为哑模式并按 5s 节奏重试（WheelLink `SerialFfbEngine` 同款语义），
  任何异常吞在本 Part 内。
- **急停语义**：效果归零/停用/退出走停止帧流（字节 6=01 变体，立即断力），
  不是"停发了事"（单帧/停发会自然衰减 0.5~1s，见协议文档 §3）。

wheel profile（`wheel_profile.json`）是轴映射/按钮/死区/FFB 增益的共享配置：
浏览器校准向导与本 Part、以及后续 WheelLink 都读同一份（schema 见
`docs/spec/wheel-profile.schema.json`）。缺失/损坏时回退默认值，绝不抛穿。
"""
import json
import logging
import os
import time
from dataclasses import dataclass

from donkeydrifter.parts.moza_serial import (
    FRAME_INTERVAL_MS,
    Rs21SerialFfbDevice,
    SerialPortBusyError,
    SerialPortError,
)

logger = logging.getLogger(__name__)

# ---- 效果映射参数（手感标定用，暂无实机细调；增益在 profile ffb 段微调） ----

# 路面纹理：speed 达到该值（m/s，gym speed 量纲）即满幅
ROAD_FULL_SPEED = 10.0
ROAD_BASE_GAIN = 0.25      # 满速时的基础强度（× roadTexture.gain × gainMaster）
ROAD_FREQ_MIN_HZ = 22.0    # 静止附近载波
ROAD_FREQ_MAX_HZ = 40.0    # 满速载波

# 碰撞猛震：一次性脉冲（覆盖路面纹理），冷却防同一碰撞连发
JOLT_BASE_GAIN = 0.85
JOLT_DURATION_MS = 220
JOLT_COOLDOWN_MS = 400
IMPULSE_EPSILON = 1e-3

# 串口打开重试节奏（SerialFfbEngine 同款）
OPEN_RETRY_MS = 5000.0

# profile 文件热更新检查节奏（约 1s）
PROFILE_RELOAD_TICKS = 30


@dataclass
class FfbTelemetry:
    """一次遥测采样（gym 遥测量纲）。fresh=False 时一律无力。"""
    speed: float = 0.0
    collision_impulse: float = 0.0
    hit: str = 'none'
    fresh: bool = False


class GymTelemetryAdapter:
    """把 DonkeyGymEnv 实例状态转成 FfbTelemetry（仅读，不碰 Memory 元组契约）。

    与 SimConnectionState 同模式：构造时持有 gym 引用。info 字典在 dgym 内是
    整体换引用（原子赋值），跨线程读安全；缺键（首帧遥测前）按默认值兜底。
    """

    def __init__(self, gym):
        self._gym = gym

    def __call__(self):
        gym = self._gym
        info = getattr(gym, 'info', None) or {}
        hit = info.get('hit', 'none')
        return FfbTelemetry(
            speed=_as_float(info.get('speed')),
            collision_impulse=_as_float(info.get('collision_impulse')),
            hit=str(hit) if hit is not None else 'none',
            fresh=bool(getattr(gym, 'connected', False)),
        )


def _as_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _clamp(value, lo, hi):
    return min(max(value, lo), hi)


# ---- wheel profile（共享 schema v2，TS 侧镜像于 lib/wheelSimMapping.ts） ----

DEFAULT_WHEEL_PROFILE = {
    'version': 2,
    'steering': {'axis': 0, 'invert': False, 'deadzone': 0.03, 'max': 1.0, 'center': 0.0},
    'throttle': {'axis': 1, 'invert': False, 'deadzone': 0.03, 'max': 1.0, 'center': -1.0},
    'brake': {'axis': 2, 'invert': False, 'deadzone': 0.03, 'max': 1.0, 'center': -1.0},
    'buttons': [0, 1, 2, 3],
    'ffb': {
        'enabled': False,
        'port': '',
        'gainMaster': 1.0,
        'effects': {
            'collision': {'enabled': True, 'gain': 1.0},
            'roadTexture': {'enabled': True, 'gain': 0.6},
        },
    },
}

_AXIS_ROLES = ('steering', 'throttle', 'brake')
_EFFECT_KEYS = ('collision', 'roadTexture')


def _merge_axis(role, saved):
    base = dict(DEFAULT_WHEEL_PROFILE[role])
    if not isinstance(saved, dict):
        return base
    axis = saved.get('axis', base['axis'])
    try:
        axis = int(axis)
    except (TypeError, ValueError):
        axis = base['axis']
    base['axis'] = axis if axis >= -1 else -1
    base['invert'] = bool(saved.get('invert', base['invert']))
    for key, lo, hi in (('deadzone', 0.0, 0.5), ('max', 0.0, 1.0), ('center', -1.0, 1.0)):
        try:
            base[key] = _clamp(float(saved.get(key, base[key])), lo, hi)
        except (TypeError, ValueError):
            pass
    return base


def _merge_effect(key, saved):
    base = DEFAULT_WHEEL_PROFILE['ffb']['effects'][key]
    if not isinstance(saved, dict):
        return dict(base)
    out = dict(base)
    out['enabled'] = bool(saved.get('enabled', base['enabled']))
    try:
        out['gain'] = _clamp(float(saved.get('gain', base['gain'])), 0.0, 2.0)
    except (TypeError, ValueError):
        pass
    return out


def merge_wheel_profile(saved):
    """把用户 profile（可能残缺/越界）合并钳制到 schema v2 规范形状。

    缺字段回默认、越界钳制、类型错误回默认——语义与前端
    `mergeWheelSimConfig` 一致；未知字段丢弃。永不抛异常。
    """
    out = {
        'version': 2,
        'steering': _merge_axis('steering', None),
        'throttle': _merge_axis('throttle', None),
        'brake': _merge_axis('brake', None),
        'buttons': list(DEFAULT_WHEEL_PROFILE['buttons']),
        'ffb': {
            'enabled': False,
            'port': '',
            'gainMaster': 1.0,
            'effects': {
                'collision': _merge_effect('collision', None),
                'roadTexture': _merge_effect('roadTexture', None),
            },
        },
    }
    if not isinstance(saved, dict):
        return out

    for role in _AXIS_ROLES:
        out[role] = _merge_axis(role, saved.get(role))

    buttons = saved.get('buttons')
    if isinstance(buttons, (list, tuple)):
        # 与前端 normalizeButtons 一致：提供数组即按位解析，缺位/非法 → -1（未绑定），
        # 不回填默认绑定（否则 2 键配置会把 B3/B4 幽灵绑定到默认按钮）。
        merged = []
        for i in range(4):
            v = buttons[i] if i < len(buttons) else None
            try:
                raw = int(v)
            except (TypeError, ValueError):
                raw = -1
            merged.append(raw if raw >= 0 else -1)
        out['buttons'] = merged

    pad_id = saved.get('padId')
    if isinstance(pad_id, str) and pad_id:
        out['padId'] = pad_id

    ffb = saved.get('ffb')
    if isinstance(ffb, dict):
        out['ffb']['enabled'] = bool(ffb.get('enabled', False))
        port = ffb.get('port', '')
        out['ffb']['port'] = str(port).strip() if isinstance(port, str) else ''
        try:
            out['ffb']['gainMaster'] = _clamp(float(ffb.get('gainMaster', 1.0)), 0.0, 2.0)
        except (TypeError, ValueError):
            pass
        effects = ffb.get('effects')
        if isinstance(effects, dict):
            for key in _EFFECT_KEYS:
                out['ffb']['effects'][key] = _merge_effect(key, effects.get(key))
    return out


def load_wheel_profile(path):
    """读 wheel_profile.json 并规范化；文件缺失/损坏回默认值，不抛穿。"""
    try:
        with open(path, 'r', encoding='utf-8') as f:
            saved = json.load(f)
    except FileNotFoundError:
        return merge_wheel_profile(None)
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        logger.warning('wheel profile 读取失败（%s），回退默认值：%s', path, exc)
        return merge_wheel_profile(None)
    return merge_wheel_profile(saved)


@dataclass
class WheelFfbConfig:
    """profile ffb 段的类型化视图（默认关闭：无 profile = 无力反馈）。"""
    enabled: bool = False
    port: str = ''
    gain_master: float = 1.0
    collision_enabled: bool = True
    collision_gain: float = 1.0
    road_texture_enabled: bool = True
    road_texture_gain: float = 0.6

    @classmethod
    def from_profile(cls, profile):
        ffb = (profile or {}).get('ffb') or {}
        effects = ffb.get('effects') or {}
        collision = effects.get('collision') or {}
        road = effects.get('roadTexture') or {}
        return cls(
            enabled=bool(ffb.get('enabled', False)),
            port=str(ffb.get('port', '') or '').strip(),
            gain_master=_clamp(_as_float(ffb.get('gainMaster', 1.0)), 0.0, 2.0),
            collision_enabled=bool(collision.get('enabled', True)),
            collision_gain=_clamp(_as_float(collision.get('gain', 1.0)), 0.0, 2.0),
            road_texture_enabled=bool(road.get('enabled', True)),
            road_texture_gain=_clamp(_as_float(road.get('gain', 0.6)), 0.0, 2.0),
        )


class WheelFfb:
    """方向盘力反馈 Part（threaded：update 线程内 30Hz 图案流）。

    效果模型（模拟器 Phase 1）：

    - 路面纹理：speed 越快颤动越强/越快（持续，随速缩放）；
    - 碰撞猛震：collision_impulse/hit 触发一次性脉冲（覆盖纹理，带冷却）；
    - 遥测不新鲜（断连/陈旧）→ 无力；禁用 → 停止流 + 关串口。

    用法（complete.py gym 分支，SimConnectionState 同模式）::

        V.add(WheelFfb(telemetry=GymTelemetryAdapter(gym),
                       profile_path='wheel_profile.json'), threaded=True)
    """

    TICK_MS = FRAME_INTERVAL_MS

    def __init__(self, telemetry, profile_path=None, config=None,
                 device_factory=None, clock=None, sleep=None):
        self._telemetry = telemetry
        self._profile_path = os.path.abspath(profile_path) if profile_path else None
        self._device_factory = device_factory or Rs21SerialFfbDevice.open
        self._clock = clock if clock is not None else (lambda: time.monotonic() * 1000.0)
        self._sleep = sleep if sleep is not None else time.sleep

        profile = None
        if self._profile_path:
            profile = load_wheel_profile(self._profile_path)
        if config is None:
            config = WheelFfbConfig.from_profile(profile)
        self._config = config
        self._profile_mtime = self._read_mtime()

        self._device = None
        self._running = True
        self._next_open_attempt_ms = 0.0
        self._last_jolt_ms = float('-inf')
        self._ticks = 0
        self.status = 'disabled' if not config.enabled else 'retrying'

    # -- vehicle 接口 ----------------------------------------------------

    def update(self):
        """30Hz 节拍：重载 profile → 效果计算 → 图案帧（异常一律吞掉不穿车端）。"""
        try:
            while self._running:
                tick_start = self._clock()
                try:
                    self._tick()
                except Exception:
                    logger.exception('WheelFfb tick 异常（已吞掉，不影响控制回路）')
                elapsed = self._clock() - tick_start
                self._sleep(max(0.0, (self.TICK_MS - elapsed) / 1000.0))
        finally:
            self._teardown()

    def run_threaded(self):
        return None

    def shutdown(self):
        self._running = False
        self._teardown()

    # -- 内部 -----------------------------------------------------------

    def _tick(self):
        self._ticks += 1
        if self._profile_path and self._ticks % PROFILE_RELOAD_TICKS == 0:
            self._maybe_reload_profile()

        cfg = self._config
        if not cfg.enabled:
            self._teardown()
            self.status = 'disabled'
            return

        device = self._ensure_device()
        if device is None:
            return

        try:
            sample = self._telemetry()
        except Exception:
            logger.exception('WheelFfb 遥测读取异常，按不新鲜处理')
            sample = FfbTelemetry(fresh=False)

        try:
            if not sample.fresh:
                device.apply_tremor(0.0)  # 停止命令流（活动过才有帧，无事可停则静默）
                return
            self._apply_effects(device, sample)
        except (SerialPortError, OSError) as exc:
            # 写入失败（USB 拔出等）：收设备重开，不影响控制回路
            self._teardown()
            self.status = 'retrying'
            self._next_open_attempt_ms = self._clock() + OPEN_RETRY_MS
            logger.warning('力反馈写入失败（%s），%.0fs 后重试', exc, OPEN_RETRY_MS / 1000.0)
            return
        self.status = 'ok'

    def _apply_effects(self, device, sample):
        cfg = self._config

        # 路面纹理（持续颤动）
        gain = 0.0
        freq_hz = ROAD_FREQ_MIN_HZ
        if cfg.road_texture_enabled and sample.speed > 0:
            speed_norm = _clamp(sample.speed / ROAD_FULL_SPEED, 0.0, 1.0)
            gain = ROAD_BASE_GAIN * cfg.road_texture_gain * cfg.gain_master * speed_norm
            freq_hz = ROAD_FREQ_MIN_HZ + (ROAD_FREQ_MAX_HZ - ROAD_FREQ_MIN_HZ) * speed_norm
        device.apply_vibration(freq_hz, gain)

        # 碰撞猛震（一次性脉冲，覆盖纹理）
        if cfg.collision_enabled and self._collision_triggered(sample):
            jolt = JOLT_BASE_GAIN * cfg.collision_gain * cfg.gain_master
            device.pulse(_clamp(jolt, 0.0, 1.0), JOLT_DURATION_MS)

    def _collision_triggered(self, sample):
        impulse = max(sample.collision_impulse, 0.0)
        triggered = sample.hit not in ('none', '', None) or impulse > IMPULSE_EPSILON
        now = self._clock()
        if triggered and now - self._last_jolt_ms >= JOLT_COOLDOWN_MS:
            self._last_jolt_ms = now
            return True
        return False

    def _ensure_device(self):
        if self._device is not None:
            return self._device
        if self._clock() < self._next_open_attempt_ms:
            return None
        try:
            self._device = self._device_factory(self._config.port)
        except SerialPortBusyError as exc:
            # Pit House / MOZADeviceService 独占：降级 + 5s 重试
            self.status = 'port_busy'
            self._next_open_attempt_ms = self._clock() + OPEN_RETRY_MS
            logger.warning('力反馈降级：%s', exc)
            return None
        except (SerialPortError, OSError, ValueError) as exc:
            self.status = 'retrying'
            self._next_open_attempt_ms = self._clock() + OPEN_RETRY_MS
            logger.warning('力反馈串口打开失败（%s），%.0fs 后重试', exc, OPEN_RETRY_MS / 1000.0)
            return None
        logger.info('力反馈串口已打开：%s', self._device.device_name)
        self.status = 'ok'
        return self._device

    def _teardown(self):
        device, self._device = self._device, None
        if device is not None:
            try:
                device.stop_all()
            except Exception:
                pass
            try:
                device.close()
            except Exception:
                pass

    def _maybe_reload_profile(self):
        mtime = self._read_mtime()
        if mtime is None or mtime == self._profile_mtime:
            return
        self._profile_mtime = mtime
        profile = load_wheel_profile(self._profile_path)
        new_cfg = WheelFfbConfig.from_profile(profile)
        old_cfg = self._config
        self._config = new_cfg
        logger.info('wheel profile 已热更新（enabled=%s port=%s）', new_cfg.enabled, new_cfg.port)
        if (new_cfg.enabled != old_cfg.enabled) or (new_cfg.port != old_cfg.port):
            self._teardown()  # 端口变化/禁用 → 重开或收力
            self._next_open_attempt_ms = 0.0

    def _read_mtime(self):
        if not self._profile_path:
            return None
        try:
            return os.path.getmtime(self._profile_path)
        except OSError:
            return None
