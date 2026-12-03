import '@testing-library/jest-dom/vitest';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderHook, act } from '@testing-library/react';
import { useWheelProfileSync } from './useWheelProfileSync';
import { useStore } from '../store/useStore';
import { useWheelSimStore } from '../store/useWheelSimStore';
import { loadWheelProfile, saveWheelProfile } from '../services/api';
import { DEFAULT_WHEEL_SIM_CONFIG, DEFAULT_WHEEL_FFB } from '../lib/wheelSimMapping';

vi.mock('../services/api', () => ({
  loadWheelProfile: vi.fn(),
  saveWheelProfile: vi.fn(async () => ({ status: true, message: '', profile: {} })),
}));

const mockedLoad = vi.mocked(loadWheelProfile);
const mockedSave = vi.mocked(saveWheelProfile);

const SERVER_PROFILE = {
  version: 2,
  steering: { axis: 3, invert: true, deadzone: 0.05, max: 1, center: 0 },
  throttle: { axis: 1, invert: false, deadzone: 0.03, max: 1, center: -1 },
  brake: { axis: 2, invert: false, deadzone: 0.03, max: 1, center: -1 },
  buttons: [0, 1, 2, 3],
  ffb: {
    enabled: true,
    port: 'COM5',
    gainMaster: 0.8,
    effects: {
      collision: { enabled: true, gain: 1 },
      roadTexture: { enabled: true, gain: 0.6 },
    },
  },
};

describe('useWheelProfileSync（服务端 hydrate + 防抖写回）', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    mockedLoad.mockReset();
    mockedSave.mockReset();
    mockedSave.mockResolvedValue({ status: true, message: '', profile: {} });
    useStore.setState({ configPath: '' });
    useWheelSimStore.setState({ config: { ...DEFAULT_WHEEL_SIM_CONFIG }, captureSlot: null });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('configPath 就绪后从服务端 hydrate（服务端 > localStorage 缓存）', async () => {
    mockedLoad.mockResolvedValue({
      status: true,
      path: 'C:/mycar/wheel_profile.json',
      exists: true,
      profile: SERVER_PROFILE as never,
    });
    useStore.setState({ configPath: 'C:/mycar' });
    renderHook(() => useWheelProfileSync());

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });

    const config = useWheelSimStore.getState().config;
    expect(mockedLoad).toHaveBeenCalledWith('C:/mycar');
    expect(config.steering.axis).toBe(3);
    expect(config.steering.invert).toBe(true);
    expect(config.ffb.enabled).toBe(true);
    expect(config.ffb.port).toBe('COM5');
    expect(config.ffb.gainMaster).toBe(0.8);
  });

  it('配置变更后防抖写回服务端（800ms 合并为一次）', async () => {
    mockedLoad.mockResolvedValue({
      status: true,
      path: 'C:/mycar/wheel_profile.json',
      exists: true,
      profile: SERVER_PROFILE as never,
    });
    useStore.setState({ configPath: 'C:/mycar' });
    renderHook(() => useWheelProfileSync());
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    mockedSave.mockClear();

    // 快速连续修改（端口 + 总增益）→ 防抖合并为一次保存
    act(() => {
      useWheelSimStore.getState().patchFfb({ port: 'COM9' });
      useWheelSimStore.getState().patchFfb({ gainMaster: 1.5 });
    });
    expect(mockedSave).not.toHaveBeenCalled();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(800);
    });
    expect(mockedSave).toHaveBeenCalledTimes(1);
    expect(mockedSave).toHaveBeenCalledWith('C:/mycar', expect.objectContaining({
      ffb: expect.objectContaining({ port: 'COM9', gainMaster: 1.5 }),
    }));
  });

  it('后端不可达时保留本地缓存（离线容错）', async () => {
    mockedLoad.mockRejectedValue(new Error('offline'));
    useStore.setState({ configPath: 'C:/mycar' });
    renderHook(() => useWheelProfileSync());

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });

    expect(useWheelSimStore.getState().config).toEqual(DEFAULT_WHEEL_SIM_CONFIG);
    expect(mockedSave).not.toHaveBeenCalled();
  });

  it('未选择项目时不拉取不写回', async () => {
    renderHook(() => useWheelProfileSync());
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    expect(mockedLoad).not.toHaveBeenCalled();
    expect(mockedSave).not.toHaveBeenCalled();
  });

  it('hydrate 前的本地修改不触发写回（避免覆盖未拉取的服务端状态）', async () => {
    let resolveLoad: (v: never) => void = () => {};
    mockedLoad.mockReturnValue(new Promise((resolve) => {
      resolveLoad = resolve as never;
    }));
    useStore.setState({ configPath: 'C:/mycar' });
    renderHook(() => useWheelProfileSync());

    act(() => {
      useWheelSimStore.getState().patchFfb({ port: 'COM1' });
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    expect(mockedSave).not.toHaveBeenCalled();

    await act(async () => {
      resolveLoad({
        status: true,
        path: 'x',
        exists: true,
        profile: { ...SERVER_PROFILE, ffb: { ...DEFAULT_WHEEL_FFB } },
      } as never);
      await vi.advanceTimersByTimeAsync(0);
    });
  });
});
