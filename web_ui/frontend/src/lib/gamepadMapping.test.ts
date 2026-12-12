import { describe, expect, it } from 'vitest';
import {
  DEFAULT_GAMEPAD_CONFIG,
  GAMEPAD_PRESETS,
  applyDeadzone,
  clampNumber,
  detectPreset,
  mapAxis,
  mergeGamepadConfig,
  mixBrakeThrottle,
} from './gamepadMapping';

describe('gamepadMapping', () => {
  it('死区内的输入归零，死区外重新归一化', () => {
    expect(applyDeadzone(0.05, 0.1)).toBe(0);
    expect(applyDeadzone(-0.05, 0.1)).toBe(0);
    expect(applyDeadzone(0.5, 0.1)).toBeCloseTo((0.5 - 0.1) / 0.9, 5);
    expect(applyDeadzone(-1, 0.1)).toBeCloseTo(-1, 5);
  });

  it('Z 轴中位直行，最小值输出左转为负', () => {
    const mapping = DEFAULT_GAMEPAD_CONFIG.steering;
    expect(mapping.axis).toBe(2);
    expect(mapAxis(0, mapping)).toBe(0);
    expect(mapAxis(-1, mapping)).toBeCloseTo(-1, 5);
    expect(mapAxis(1, mapping)).toBeCloseTo(1, 5);
  });

  it('反向把左右对调', () => {
    const mapping = { ...DEFAULT_GAMEPAD_CONFIG.steering, invert: true };
    expect(mapAxis(-1, mapping)).toBeCloseTo(1, 5);
    expect(mapAxis(1, mapping)).toBeCloseTo(-1, 5);
  });

  it('中位偏移可补偿不自居中的轴', () => {
    const mapping = { ...DEFAULT_GAMEPAD_CONFIG.steering, center: 0.5, deadzone: 0.05 };
    expect(mapAxis(0.5, mapping)).toBe(0);
    expect(mapAxis(0.9, mapping)).toBeGreaterThan(0);
  });

  it('上限缩放输出', () => {
    const mapping = { ...DEFAULT_GAMEPAD_CONFIG.steering, max: 0.5 };
    expect(mapAxis(1, mapping)).toBeCloseTo(0.5, 5);
  });

  it('未指定轴时输出 0', () => {
    expect(mapAxis(0.8, { ...DEFAULT_GAMEPAD_CONFIG.steering, axis: -1 })).toBe(0);
    expect(mapAxis(undefined, DEFAULT_GAMEPAD_CONFIG.steering)).toBe(0);
  });

  it('油门预设为 Y 轴反向', () => {
    expect(DEFAULT_GAMEPAD_CONFIG.throttle.axis).toBe(1);
    expect(DEFAULT_GAMEPAD_CONFIG.throttle.invert).toBe(true);
    expect(mapAxis(-1, DEFAULT_GAMEPAD_CONFIG.throttle)).toBeCloseTo(1, 5);
  });

  it('detectPreset 能识别预设与自定义', () => {
    expect(detectPreset(DEFAULT_GAMEPAD_CONFIG)).toBe('z-axis');
    expect(detectPreset(GAMEPAD_PRESETS.xbox)).toBe('xbox');
    expect(detectPreset({ ...DEFAULT_GAMEPAD_CONFIG, steering: { ...DEFAULT_GAMEPAD_CONFIG.steering, invert: true } })).toBe('custom');
  });

  it('单极踏板：静止在一端、踩下归一化到 0~1', () => {
    const brake = { axis: 3, invert: false, deadzone: 0.05, max: 1, center: -1, unipolar: true, span: 2 };
    expect(mapAxis(-1, brake)).toBe(0);        // 松开（静止端）
    expect(mapAxis(1, brake)).toBeCloseTo(1, 5); // 踩到底
    expect(mapAxis(0, brake)).toBeCloseTo(applyDeadzone(0.5, 0.05), 5);
  });

  it('刹车默认未指定轴（axis=-1）时输出 0', () => {
    expect(DEFAULT_GAMEPAD_CONFIG.brake.axis).toBe(-1);
    expect(mapAxis(0.8, DEFAULT_GAMEPAD_CONFIG.brake)).toBe(0);
  });

  it('mergeGamepadConfig 为旧数据补齐默认字段', () => {
    const merged = mergeGamepadConfig({ steering: { axis: 3 } as never });
    expect(merged.steering.axis).toBe(3);
    expect(merged.steering.deadzone).toBe(DEFAULT_GAMEPAD_CONFIG.steering.deadzone);
    expect(merged.throttle.axis).toBe(1);
    expect(merged.version).toBe(1);
  });

  it('clampNumber 限制范围', () => {
    expect(clampNumber(2, 0, 1)).toBe(1);
    expect(clampNumber(-2, 0, 1)).toBe(0);
  });

  it('刹车-油门叠加：踩刹车油门下降、油门松开时输出负值（倒车）', () => {
    const mix = { enabled: true, weight: 1 };
    // 未踩刹车：原样透传油门
    expect(mixBrakeThrottle(0.8, 0, mix)).toEqual({ throttle: 0.8, brake: 0 });
    // 踩刹车：油门下降，刹车并入油门后通道置 0
    expect(mixBrakeThrottle(0.8, 0.5, mix).throttle).toBeCloseTo(0.3, 5);
    expect(mixBrakeThrottle(0.8, 0.5, mix).brake).toBe(0);
    // 油门松开 + 踩刹车：输出负值倒车
    expect(mixBrakeThrottle(0, 1, mix)).toEqual({ throttle: -1, brake: 0 });
  });

  it('刹车权重缩放叠加强度，输出限幅到 -1~1', () => {
    expect(mixBrakeThrottle(0.5, 1, { enabled: true, weight: 0.5 }).throttle).toBeCloseTo(0, 5);
    expect(mixBrakeThrottle(0.5, 1, { enabled: true, weight: 0 }).throttle).toBeCloseTo(0.5, 5);
    expect(mixBrakeThrottle(-0.5, 1, { enabled: true, weight: 1 }).throttle).toBe(-1);
    // 权重越界被夹到合法区间
    expect(mixBrakeThrottle(0.5, 1, { enabled: true, weight: 5 }).throttle).toBeCloseTo(-0.5, 5);
  });

  it('关闭叠加时刹车走独立通道，油门不被削减', () => {
    expect(mixBrakeThrottle(0.4, 0.6, { enabled: false, weight: 1 })).toEqual({ throttle: 0.4, brake: 0.6 });
  });

  it('叠加默认启用且权重为 1', () => {
    expect(DEFAULT_GAMEPAD_CONFIG.brakeMix).toEqual({ enabled: true, weight: 1 });
  });
});
