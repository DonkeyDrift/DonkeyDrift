import { describe, expect, it } from 'vitest';
import {
  DEFAULT_WHEEL_FFB,
  DEFAULT_WHEEL_SIM_CONFIG,
  isButtonBound,
  mapPedal,
  mapSteering,
  mergeWheelFfb,
  mergeWheelSimConfig,
  slotOfButton,
} from './wheelSimMapping';

describe('mapPedal（踏板 0..1，center=-1 松开=0）', () => {
  const pedal = DEFAULT_WHEEL_SIM_CONFIG.throttle; // axis 1, center -1

  it('HID 踏板（松开 -1、踩到底 +1）映射到 0..1', () => {
    expect(mapPedal(-1, pedal)).toBe(0);
    expect(mapPedal(1, pedal)).toBe(1);
    expect(mapPedal(0, pedal)).toBeGreaterThan(0.4);
    expect(mapPedal(0, pedal)).toBeLessThan(0.6);
  });

  it('误配（松开停在 0 但 center=0）不会输出负油门：负值钳到 0', () => {
    const badMapping = { ...pedal, center: 0 };
    expect(mapPedal(-1, badMapping)).toBe(0);
  });

  it('未绑定轴（axis=-1）输出 0', () => {
    expect(mapPedal(0.5, { ...pedal, axis: -1 })).toBe(0);
    expect(mapPedal(undefined, pedal)).toBe(0);
  });

  it('松开侧死区抑制微抖', () => {
    const mapping = { ...pedal, deadzone: 0.1 };
    expect(mapPedal(-0.95, mapping)).toBe(0);
    expect(mapPedal(-1 + 0.05, mapping)).toBe(0);
  });
});

describe('mapSteering（有符号 -1..1）', () => {
  it('中位为 0、左右有符号', () => {
    const steering = DEFAULT_WHEEL_SIM_CONFIG.steering;
    expect(mapSteering(0, steering)).toBe(0);
    expect(mapSteering(-1, steering)).toBe(-1);
    expect(mapSteering(1, steering)).toBe(1);
  });
});

describe('slotOfButton / isButtonBound', () => {
  it('按下绑定的原始按钮返回对应 B 槽位', () => {
    const buttons = DEFAULT_WHEEL_SIM_CONFIG.buttons; // [0,1,2,3]
    expect(slotOfButton(buttons, 0)).toBe(0);
    expect(slotOfButton(buttons, 3)).toBe(3);
  });

  it('未绑定/未命中返回 -1', () => {
    expect(slotOfButton([0, 1, 2, 3], 7)).toBe(-1);
    expect(slotOfButton([5, -1, 6, 7], 1)).toBe(-1);
    expect(slotOfButton([5, -1, 6, 7], 5)).toBe(0);
  });

  it('isButtonBound 拒绝 -1 与非法值', () => {
    expect(isButtonBound(0)).toBe(true);
    expect(isButtonBound(-1)).toBe(false);
    expect(isButtonBound(1.5)).toBe(false);
    expect(isButtonBound(NaN)).toBe(false);
  });
});

describe('mergeWheelSimConfig（持久化兼容）', () => {
  it('缺省时与默认配置一致', () => {
    expect(mergeWheelSimConfig(undefined)).toEqual(DEFAULT_WHEEL_SIM_CONFIG);
    expect(mergeWheelSimConfig(null)).toEqual(DEFAULT_WHEEL_SIM_CONFIG);
  });

  it('部分字段覆盖，其余回落默认', () => {
    const merged = mergeWheelSimConfig({ brake: { axis: 5, invert: true, deadzone: 0.1, max: 0.9, center: -1 } });
    expect(merged.brake.axis).toBe(5);
    expect(merged.brake.invert).toBe(true);
    expect(merged.steering).toEqual(DEFAULT_WHEEL_SIM_CONFIG.steering);
    expect(merged.buttons).toEqual([0, 1, 2, 3]);
  });

  it('buttons 非法项回落 -1（未绑定），长度不足补齐', () => {
    type Btns = [number, number, number, number];
    const merged = mergeWheelSimConfig({ buttons: [4, -1, 6] as unknown as Btns });
    expect(merged.buttons).toEqual([4, -1, 6, -1]);
    const junk = mergeWheelSimConfig({ buttons: ['a', 2] as unknown as Btns });
    expect(junk.buttons).toEqual([-1, 2, -1, -1]);
  });

  it('保留已校准设备 id', () => {
    const merged = mergeWheelSimConfig({ padId: 'my-wheel' });
    expect(merged.padId).toBe('my-wheel');
  });
});

describe('mergeWheelSimConfig / mergeWheelFfb（ffb 段，schema v2）', () => {
  it('缺省回落默认 ffb（禁用、无端口、roadTexture 增益 0.6）', () => {
    const merged = mergeWheelSimConfig(undefined);
    expect(merged.version).toBe(2);
    expect(merged.ffb).toEqual(DEFAULT_WHEEL_FFB);
  });

  it('部分字段合并保留其余默认；增益越界钳到 0..2', () => {
    const merged = mergeWheelFfb({
      enabled: true,
      port: '  COM7  ',
      gainMaster: 9,
      effects: { collision: { enabled: false, gain: -1 } },
    });
    expect(merged.enabled).toBe(true);
    expect(merged.port).toBe('COM7');
    expect(merged.gainMaster).toBe(2);
    expect(merged.effects.collision).toEqual({ enabled: false, gain: 0 });
    expect(merged.effects.roadTexture).toEqual({ enabled: true, gain: 0.6 });
  });

  it('非法类型回落默认值', () => {
    const merged = mergeWheelFfb({
      enabled: 'yes',
      port: 5,
      gainMaster: NaN,
      effects: { roadTexture: { gain: 'x' } },
    } as never);
    expect(merged).toEqual(DEFAULT_WHEEL_FFB);
  });
});
