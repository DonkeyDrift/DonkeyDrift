import { act, renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useDriveHotkeys } from './useDriveHotkeys';

describe('useDriveHotkeys', () => {
  it('系统长按重复事件不再次触发驾驶动作', () => {
    const callbacks = {
      onToggleRecording: vi.fn(),
      onCycleMode: vi.fn(),
      onSetModeUser: vi.fn(),
      onSetModeAutoSteer: vi.fn(),
      onSetModeFullAuto: vi.fn(),
    };
    renderHook(() => useDriveHotkeys(callbacks));

    act(() => {
      for (const key of ['r', 'm', 'u', 's', 'a']) {
        window.dispatchEvent(new KeyboardEvent('keydown', { key, repeat: false }));
        window.dispatchEvent(new KeyboardEvent('keydown', { key, repeat: true }));
      }
    });

    expect(callbacks.onToggleRecording).toHaveBeenCalledTimes(1);
    expect(callbacks.onCycleMode).toHaveBeenCalledTimes(1);
    expect(callbacks.onSetModeUser).toHaveBeenCalledTimes(1);
    expect(callbacks.onSetModeAutoSteer).toHaveBeenCalledTimes(1);
    expect(callbacks.onSetModeFullAuto).toHaveBeenCalledTimes(1);
  });

  it('enabled=false 时不响应任何驾驶快捷键', () => {
    const callbacks = {
      enabled: false,
      onToggleRecording: vi.fn(),
      onCycleMode: vi.fn(),
      onSetModeUser: vi.fn(),
      onSetModeAutoSteer: vi.fn(),
      onSetModeFullAuto: vi.fn(),
    };
    renderHook(() => useDriveHotkeys(callbacks));

    act(() => {
      for (const key of ['r', 'm', 'u', 's', 'a']) {
        window.dispatchEvent(new KeyboardEvent('keydown', { key }));
      }
    });

    expect(callbacks.onToggleRecording).not.toHaveBeenCalled();
    expect(callbacks.onCycleMode).not.toHaveBeenCalled();
    expect(callbacks.onSetModeUser).not.toHaveBeenCalled();
    expect(callbacks.onSetModeAutoSteer).not.toHaveBeenCalled();
    expect(callbacks.onSetModeFullAuto).not.toHaveBeenCalled();
  });
});
