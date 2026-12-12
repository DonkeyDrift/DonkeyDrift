import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import {
  AxisMapping,
  BrakeMixConfig,
  DEFAULT_GAMEPAD_CONFIG,
  GAMEPAD_PRESETS,
  GamepadAxisRole,
  GamepadConfig,
  GamepadPreset,
  detectPreset,
  mergeGamepadConfig,
} from '../lib/gamepadMapping';

interface GamepadStore {
  config: GamepadConfig;
  /** 应用预设（custom 只切换标记，不改数值） */
  setPreset: (preset: GamepadPreset) => void;
  /** 修改单个轴的映射，并重新推断 preset */
  patchAxis: (role: GamepadAxisRole, patch: Partial<AxisMapping>) => void;
  /** 同时设置转向/油门/刹车死区 */
  setDeadzone: (deadzone: number) => void;
  /** 修改刹车-油门叠加配置（与轴映射无关，不影响 preset） */
  setBrakeMix: (patch: Partial<BrakeMixConfig>) => void;
  /** 记录已完成校准的手柄 id */
  bindPad: (padId: string) => void;
  reset: () => void;
}

export const useGamepadStore = create<GamepadStore>()(
  persist(
    (set, get) => ({
      config: DEFAULT_GAMEPAD_CONFIG,

      setPreset: (preset) => {
        const { padId, brakeMix } = get().config;
        if (preset === 'custom') {
          set((state) => ({ config: { ...state.config, preset: 'custom' } }));
          return;
        }
        // 预设只描述轴映射；叠加配置与 padId 属于用户设置，切预设时保留
        set({ config: { ...GAMEPAD_PRESETS[preset], padId, brakeMix } });
      },

      patchAxis: (role, patch) => {
        set((state) => {
          const next: GamepadConfig = {
            ...state.config,
            [role]: { ...state.config[role], ...patch },
          };
          return { config: { ...next, preset: detectPreset(next) } };
        });
      },

      setDeadzone: (deadzone) => {
        set((state) => {
          const next: GamepadConfig = {
            ...state.config,
            steering: { ...state.config.steering, deadzone },
            throttle: { ...state.config.throttle, deadzone },
            brake: { ...state.config.brake, deadzone },
          };
          return { config: { ...next, preset: detectPreset(next) } };
        });
      },

      setBrakeMix: (patch) => {
        set((state) => ({
          config: { ...state.config, brakeMix: { ...state.config.brakeMix, ...patch } },
        }));
      },

      bindPad: (padId) => {
        set((state) => ({ config: { ...state.config, padId } }));
      },
      reset: () => set({ config: DEFAULT_GAMEPAD_CONFIG }),
    }),
    {
      name: 'donkey-gamepad-config',
      version: 1,
      merge: (persisted, current) => {
        const saved = (persisted as { config?: Partial<GamepadConfig> } | undefined)?.config;
        return { ...current, config: mergeGamepadConfig(saved) };
      },
    },
  ),
);
