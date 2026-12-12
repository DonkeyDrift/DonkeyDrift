export type GamepadPreset = 'xbox' | 'z-axis' | 'wheel' | 'custom';
export type GamepadAxisRole = 'steering' | 'throttle' | 'brake';

export interface AxisMapping {
  /** 轴索引，-1 表示未指定 */
  axis: number;
  invert: boolean;
  /** 死区，0 ~ 0.3 */
  deadzone: number;
  /** 输出上限，0.2 ~ 1 */
  max: number;
  /** 中位偏移，默认 0 */
  center: number;
  /**
   * 单极踏板模式：真实方向盘/踏板通常是单极独立轴（静止在一端、踩下到另一端），
   * 与摇杆的双极模型不同。开启后 center=静止值、span=满行程（带符号，
   * 从静止到踩到底的位移），输出归一化到 0 ~ 1。
   */
  unipolar?: boolean;
  /** 单极行程：pressed - rest（可负，表示踩下时轴值下降）。默认 1 */
  span?: number;
}

/**
 * 刹车-油门叠加：把独立刹车通道并入油门，输出单一油门信号。
 * 不同车型（模拟器/实车 ESC）只需一路油门时靠它适配。
 */
export interface BrakeMixConfig {
  /** 启用后刹车并入油门、刹车通道不再单独发送；关闭则刹车走独立通道 */
  enabled: boolean;
  /** 刹车权重 0~1：油门输出 = 油门 − 刹车 × 权重 */
  weight: number;
}

export interface GamepadConfig {
  version: 1;
  preset: GamepadPreset;
  steering: AxisMapping;
  throttle: AxisMapping;
  brake: AxisMapping;
  /** 刹车-油门叠加（与轴映射无关，独立于预设） */
  brakeMix: BrakeMixConfig;
  /** 已完成校准的手柄 id（按设备记忆，避免重复弹向导） */
  padId?: string;
}

export const DEFAULT_BRAKE_MIX: BrakeMixConfig = { enabled: true, weight: 1 };

/** 单极踏板输出仍落在 0~1（刹车不像油门有倒车负向），默认轴未指定 */
const DEFAULT_BRAKE_AXIS: AxisMapping = {
  axis: -1, invert: false, deadzone: 0.08, max: 1, center: 0, unipolar: true, span: 1,
};

export const DEFAULT_GAMEPAD_CONFIG: GamepadConfig = {
  version: 1,
  preset: 'z-axis',
  // 转向默认走 Z 轴（axes[2]），中位直行、最小值=左转，无需反向
  steering: { axis: 2, invert: false, deadzone: 0.08, max: 1, center: 0 },
  // 油门沿用左摇杆 Y，前推为负故反向
  throttle: { axis: 1, invert: true, deadzone: 0.08, max: 1, center: 0 },
  // 刹车默认未指定（axis=-1 → 输出 0），由校准向导或手动选择启用
  brake: { ...DEFAULT_BRAKE_AXIS },
  brakeMix: { ...DEFAULT_BRAKE_MIX },
};

export const GAMEPAD_PRESETS: Record<Exclude<GamepadPreset, 'custom'>, GamepadConfig> = {
  xbox: {
    version: 1,
    preset: 'xbox',
    steering: { axis: 0, invert: false, deadzone: 0.1, max: 1, center: 0 },
    throttle: { axis: 1, invert: true, deadzone: 0.1, max: 1, center: 0 },
    brake: { ...DEFAULT_BRAKE_AXIS, deadzone: 0.1 },
    brakeMix: { ...DEFAULT_BRAKE_MIX },
  },
  'z-axis': {
    version: 1,
    preset: 'z-axis',
    steering: { axis: 2, invert: false, deadzone: 0.08, max: 1, center: 0 },
    throttle: { axis: 1, invert: true, deadzone: 0.08, max: 1, center: 0 },
    brake: { ...DEFAULT_BRAKE_AXIS },
    brakeMix: { ...DEFAULT_BRAKE_MIX },
  },
  wheel: {
    version: 1,
    preset: 'wheel',
    steering: { axis: 0, invert: false, deadzone: 0.03, max: 1, center: 0 },
    throttle: { axis: 1, invert: true, deadzone: 0.03, max: 1, center: 0 },
    brake: { ...DEFAULT_BRAKE_AXIS, deadzone: 0.03 },
    brakeMix: { ...DEFAULT_BRAKE_MIX },
  },
};

export const GAMEPAD_PRESET_ORDER: Array<{ id: GamepadPreset; labelKey: string }> = [
  { id: 'xbox', labelKey: 'drive.gamepadPresetXbox' },
  { id: 'z-axis', labelKey: 'drive.gamepadPresetZAxis' },
  { id: 'wheel', labelKey: 'drive.gamepadPresetWheel' },
  { id: 'custom', labelKey: 'drive.gamepadPresetCustom' },
];

export const clampNumber = (value: number, min: number, max: number): number =>
  Math.max(min, Math.min(max, value));

export const clampUnit = (value: number): number => clampNumber(value, -1, 1);

/** 去死区并重新归一化到 0..1 的有效区间 */
export const applyDeadzone = (value: number, deadzone: number): number => {
  const d = clampNumber(deadzone, 0, 0.9);
  if (!Number.isFinite(value) || Math.abs(value) < d) return 0;
  const sign = value > 0 ? 1 : -1;
  return sign * ((Math.abs(value) - d) / (1 - d));
};

/**
 * 单极踏板映射：center=静止值、span=满行程 → 归一化到 0~1。
 * invert 把 0/1 对调（一般不需要，方向由 span 符号决定）。
 */
export const mapUnipolarAxis = (raw: number, mapping: AxisMapping): number => {
  const span = mapping.span && Math.abs(mapping.span) >= 0.05 ? mapping.span : 1;
  const norm = (raw - mapping.center) / span;
  const flipped = mapping.invert ? 1 - norm : norm;
  const result = clampNumber(applyDeadzone(flipped, mapping.deadzone) * mapping.max, 0, 1);
  // 归一化 -0，避免把负零写进控制帧
  return result === 0 ? 0 : result;
};

/** 单轴映射：中位偏移 → 去死区 → 反向 → 限幅 */
export const mapAxis = (raw: number | undefined, mapping: AxisMapping): number => {
  if (mapping.axis < 0 || raw === undefined || !Number.isFinite(raw)) return 0;
  if (mapping.unipolar) return mapUnipolarAxis(raw, mapping);
  const centered = raw - mapping.center;
  const value = applyDeadzone(centered, mapping.deadzone);
  const signed = mapping.invert ? -value : value;
  const result = clampUnit(signed * mapping.max);
  // 归一化 -0，避免把负零写进控制帧
  return result === 0 ? 0 : result;
};

/**
 * 刹车-油门叠加：输出 = 油门 − 刹车 × 权重（限幅 -1 ~ 1）。
 * 踩刹车后油门下降；油门松开时踩刹车即输出负值（倒车）。
 * 关闭叠加（或刹车为 0）时原样返回，刹车仍走独立通道。
 */
export const mixBrakeThrottle = (
  throttle: number,
  brake: number,
  mix: BrakeMixConfig = DEFAULT_BRAKE_MIX,
): { throttle: number; brake: number } => {
  if (!mix.enabled || brake === 0) return { throttle, brake };
  const weight = clampNumber(mix.weight, 0, 1);
  const mixed = clampUnit(throttle - brake * weight);
  // 归一化 -0，避免把负零写进控制帧
  return { throttle: mixed === 0 ? 0 : mixed, brake: 0 };
};

/** 轴序号对应的常见含义提示 */
export const axisHint = (index: number, mapping?: string): string => {
  const standard = ['左摇杆 X', '左摇杆 Y', '右摇杆 X / Z', '右摇杆 Y'];
  const generic = ['左摇杆 X', '左摇杆 Y', 'Z / 右摇杆 X', 'Rz / 右摇杆 Y'];
  const table = mapping === 'standard' ? standard : generic;
  return table[index] ?? '';
};

const sameAxis = (a: AxisMapping, b: AxisMapping): boolean =>
  a.axis === b.axis &&
  a.invert === b.invert &&
  !!a.unipolar === !!b.unipolar &&
  Math.abs((a.span ?? 1) - (b.span ?? 1)) < 0.005 &&
  Math.abs(a.deadzone - b.deadzone) < 0.005 &&
  Math.abs(a.max - b.max) < 0.005 &&
  Math.abs(a.center - b.center) < 0.005;

export const detectPreset = (config: GamepadConfig): GamepadPreset => {
  const entries = Object.entries(GAMEPAD_PRESETS) as Array<
    [Exclude<GamepadPreset, 'custom'>, GamepadConfig]
  >;
  for (const [id, preset] of entries) {
    if (sameAxis(config.steering, preset.steering)
      && sameAxis(config.throttle, preset.throttle)
      && sameAxis(config.brake, preset.brake)) {
      return id;
    }
  }
  return 'custom';
};

/** 读取持久化数据时与默认值深合并，兼容旧版本缺少字段的情况 */
export const mergeGamepadConfig = (partial?: Partial<GamepadConfig> | null): GamepadConfig => ({
  ...DEFAULT_GAMEPAD_CONFIG,
  ...partial,
  version: 1,
  preset: partial?.preset ?? DEFAULT_GAMEPAD_CONFIG.preset,
  steering: { ...DEFAULT_GAMEPAD_CONFIG.steering, ...(partial?.steering ?? {}) },
  throttle: { ...DEFAULT_GAMEPAD_CONFIG.throttle, ...(partial?.throttle ?? {}) },
  brake: { ...DEFAULT_GAMEPAD_CONFIG.brake, ...(partial?.brake ?? {}) },
  brakeMix: { ...DEFAULT_BRAKE_MIX, ...(partial?.brakeMix ?? {}) },
});

