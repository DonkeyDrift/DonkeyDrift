import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import {
  AxisMapping,
  DEFAULT_WHEEL_SIM_CONFIG,
  WheelAxisRole,
  WheelFfbProfile,
  WheelSimConfig,
  isButtonBound,
  mergeWheelFfb,
  mergeWheelSimConfig,
} from '../lib/wheelSimMapping';

interface WheelSimStore {
  config: WheelSimConfig;
  /** B1-B4 按钮索引捕获中的槽位（0..3），null = 未在捕获 */
  captureSlot: number | null;
  /** 修改单个轴的映射 */
  patchAxis: (role: WheelAxisRole, patch: Partial<AxisMapping>) => void;
  /** 同时设置三轴死区（死区采样用） */
  setDeadzone: (deadzone: number) => void;
  /** 修改 ffb 段（总开关/端口/总增益） */
  patchFfb: (patch: Partial<Omit<WheelFfbProfile, 'effects'>>) => void;
  /** 修改单个 ffb 效果（collision / roadTexture） */
  patchFfbEffect: (key: keyof WheelFfbProfile['effects'], patch: Partial<{ enabled: boolean; gain: number }>) => void;
  /** 绑定/解绑功能按钮（-1 = 解绑） */
  setButton: (slot: number, rawIndex: number) => void;
  /** 记录已完成校准的设备 id */
  bindPad: (padId: string) => void;
  /** 进入按钮捕获：下一次任意原始按钮按下即绑定到该槽位 */
  beginCapture: (slot: number) => void;
  /** 消费一次原始按钮按下：捕获中则绑定并退出捕获 */
  captureButton: (rawIndex: number) => void;
  cancelCapture: () => void;
  reset: () => void;
}

export const useWheelSimStore = create<WheelSimStore>()(
  persist(
    (set, get) => ({
      config: DEFAULT_WHEEL_SIM_CONFIG,
      captureSlot: null,

      patchAxis: (role, patch) => {
        set((state) => ({
          config: { ...state.config, [role]: { ...state.config[role], ...patch } },
        }));
      },

      setDeadzone: (deadzone) => {
        set((state) => ({
          config: {
            ...state.config,
            steering: { ...state.config.steering, deadzone },
            throttle: { ...state.config.throttle, deadzone },
            brake: { ...state.config.brake, deadzone },
          },
        }));
      },

      patchFfb: (patch) => {
        set((state) => ({
          config: {
            ...state.config,
            ffb: mergeWheelFfb({ ...state.config.ffb, ...patch }),
          },
        }));
      },

      patchFfbEffect: (key, patch) => {
        set((state) => ({
          config: {
            ...state.config,
            ffb: mergeWheelFfb({
              ...state.config.ffb,
              effects: { ...state.config.ffb.effects, [key]: patch },
            }),
          },
        }));
      },

      setButton: (slot, rawIndex) => {
        if (slot < 0 || slot > 3) return;
        set((state) => {
          const buttons = [...state.config.buttons] as WheelSimStore['config']['buttons'];
          buttons[slot] = Number.isInteger(rawIndex) ? rawIndex : -1;
          return { config: { ...state.config, buttons } };
        });
      },

      bindPad: (padId) => {
        set((state) => ({ config: { ...state.config, padId } }));
      },

      beginCapture: (slot) => {
        if (slot < 0 || slot > 3) return;
        set({ captureSlot: slot });
      },

      captureButton: (rawIndex) => {
        const slot = get().captureSlot;
        if (slot === null || !isButtonBound(rawIndex)) return;
        get().setButton(slot, rawIndex);
        set({ captureSlot: null });
      },

      cancelCapture: () => set({ captureSlot: null }),

      reset: () => set({ config: DEFAULT_WHEEL_SIM_CONFIG, captureSlot: null }),
    }),
    {
      name: 'donkey-wheel-sim-config',
      version: 1,
      merge: (persisted, current) => {
        const saved = (persisted as { config?: Partial<WheelSimConfig> } | undefined)?.config;
        return { ...current, config: mergeWheelSimConfig(saved) };
      },
    },
  ),
);
