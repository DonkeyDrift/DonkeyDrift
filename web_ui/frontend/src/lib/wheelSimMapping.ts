import { AxisMapping, mapAxis, applyDeadzone, clampNumber, clampUnit } from './gamepadMapping';

export type { AxisMapping } from './gamepadMapping';

const clamp01 = (value: number): number => clampNumber(value, 0, 1);

/** 方向盘模拟器三轴角色：方向盘转向 + 油门踏板 + 刹车踏板 */
export type WheelAxisRole = 'steering' | 'throttle' | 'brake';

/** B1-B4 功能按钮在 gamepad.buttons 里的索引，-1 = 未绑定 */
export type WheelButtonIndices = [number, number, number, number];

export interface WheelSimConfig {
  version: 1;
  steering: AxisMapping;
  throttle: AxisMapping;
  brake: AxisMapping;
  buttons: WheelButtonIndices;
  /** 已完成校准的设备 id（按设备记忆，避免重复校准） */
  padId?: string;
}

/**
 * 踏板默认映射：HID 踏板轴松开时通常停在逻辑最小值（Gamepad API 归一化为 -1），
 * 故 center=-1 让松开=0、踩到底=1；若设备松开停在 0，可在校准区把 center 调成 0。
 */
export const DEFAULT_WHEEL_SIM_CONFIG: WheelSimConfig = {
  version: 1,
  steering: { axis: 0, invert: false, deadzone: 0.03, max: 1, center: 0 },
  throttle: { axis: 1, invert: false, deadzone: 0.03, max: 1, center: -1 },
  brake: { axis: 2, invert: false, deadzone: 0.03, max: 1, center: -1 },
  buttons: [0, 1, 2, 3],
};

export const WHEEL_AXIS_ROLES: WheelAxisRole[] = ['steering', 'throttle', 'brake'];

/**
 * 踏板映射：松开位置记在 center（HID 踏板松开通常停在 -1），踩下方向由 invert
 * 决定（默认朝 +1）。行程按「松开→踩满」重新归一化到 0..1，死区/上限作用在
 * 踏板单位上；误配（如负向行程）钳到 0，不会输出负油门。
 */
export const mapPedal = (raw: number | undefined, mapping: AxisMapping): number => {
  if (mapping.axis < 0 || raw === undefined || !Number.isFinite(raw)) return 0;
  const rest = mapping.center;
  const dir = mapping.invert ? -1 : 1;
  // 踏板满行程宽度：invert 时朝 -1 踩，否则朝 +1 踩（Gamepad API 轴域 -1..1）
  const span = mapping.invert ? rest + 1 : 1 - rest;
  if (!(span > 0)) return 0;
  const pressed = clamp01((dir * (raw - rest)) / span);
  return clamp01(applyDeadzone(pressed, mapping.deadzone) * mapping.max);
};

/** 转向映射：保留 -1..1 有符号输出 */
export const mapSteering = (raw: number | undefined, mapping: AxisMapping): number =>
  clampUnit(mapAxis(raw, mapping));

/** 按按钮索引取 B1-B4 槽位（0..3），未绑定/未命中返回 -1 */
export const slotOfButton = (buttons: WheelButtonIndices, rawIndex: number): number =>
  buttons.indexOf(rawIndex);

export const isButtonBound = (index: number): boolean => Number.isInteger(index) && index >= 0;

/** buttons 必须是 4 个整数索引；缺失/非法项回落 -1（未绑定） */
const normalizeButtons = (buttons?: number[] | null): WheelButtonIndices => {
  const src = Array.isArray(buttons) ? buttons : [];
  return [0, 1, 2, 3].map((i) => {
    const v = src[i];
    return Number.isInteger(v) && (v as number) >= 0 ? (v as number) : -1;
  }) as WheelButtonIndices;
};

/** 读取持久化数据时与默认值深合并，兼容旧版本缺少字段的情况 */
export const mergeWheelSimConfig = (partial?: Partial<WheelSimConfig> | null): WheelSimConfig => {
  const defaults = DEFAULT_WHEEL_SIM_CONFIG;
  const saved = partial ?? {};
  return {
    version: 1,
    steering: { ...defaults.steering, ...(saved.steering ?? {}) },
    throttle: { ...defaults.throttle, ...(saved.throttle ?? {}) },
    brake: { ...defaults.brake, ...(saved.brake ?? {}) },
    // 整组缺失回落默认绑定；部分缺失按未绑定（-1）处理
    buttons: Array.isArray(saved.buttons)
      ? normalizeButtons(saved.buttons)
      : ([...defaults.buttons] as WheelButtonIndices),
    padId: saved.padId,
  };
};
