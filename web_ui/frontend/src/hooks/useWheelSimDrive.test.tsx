import React from 'react';
import { render, waitFor, act } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useWheelSimDrive, WheelSimValues } from './useWheelSimDrive';
import { DEFAULT_WHEEL_SIM_CONFIG, WheelSimConfig } from '../lib/wheelSimMapping';

const makePad = (axes: number[], buttons: boolean[] = [], id = 'test-wheel'): Gamepad =>
  ({
    id,
    mapping: '',
    axes,
    buttons: buttons.map((pressed) => ({ pressed, touched: pressed, value: pressed ? 1 : 0 })),
  }) as unknown as Gamepad;

describe('useWheelSimDrive', () => {
  it('未启用（enabled=false 且 monitor=false）时不轮询、不上报', () => {
    const onChange = vi.fn();
    vi.stubGlobal('navigator', { getGamepads: () => [makePad([0, 0, 0])] });

    const Probe: React.FC = () => {
      useWheelSimDrive({ enabled: false, monitor: false, onChange });
      return null;
    };
    render(<Probe />);

    expect(onChange).not.toHaveBeenCalled();
    vi.unstubAllGlobals();
  });

  it('三轴映射：方向盘有符号、油门/刹车踏板 0..1', async () => {
    const onChange = vi.fn();
    vi.stubGlobal('navigator', { getGamepads: () => [makePad([-1, 1, -1])] });

    const Probe: React.FC = () => {
      useWheelSimDrive({ enabled: true, onChange });
      return null;
    };
    render(<Probe />);

    await waitFor(() => expect(onChange).toHaveBeenCalled());
    const values = onChange.mock.calls.at(-1)[0] as WheelSimValues;
    expect(values.angle).toBe(-1);
    expect(values.throttle).toBe(1);
    expect(values.brake).toBe(0);

    // 反向行程：油门松开、刹车踩满
    vi.stubGlobal('navigator', { getGamepads: () => [makePad([1, -1, 1])] });
    await waitFor(() => {
      const v = onChange.mock.calls.at(-1)[0] as WheelSimValues;
      expect(v.angle).toBe(1);
      expect(v.throttle).toBe(0);
      expect(v.brake).toBe(1);
    });

    vi.unstubAllGlobals();
  });

  it('任意原始按钮按下边沿触发一次，按住不重复、松开后再按再触发', async () => {
    const onButtonPress = vi.fn();
    const buttons = [false, false, false, false];
    vi.stubGlobal('navigator', { getGamepads: () => [makePad([0, 0, 0], buttons)] });

    const Probe: React.FC = () => {
      useWheelSimDrive({ enabled: true, onButtonPress });
      return null;
    };
    render(<Probe />);

    await waitFor(() => expect(onButtonPress).not.toHaveBeenCalled());

    buttons[2] = true;
    await waitFor(() => expect(onButtonPress).toHaveBeenCalledWith(2));
    expect(onButtonPress).toHaveBeenCalledTimes(1);

    // 按住不重复触发（等多帧）
    await waitFor(() => expect(onButtonPress).toHaveBeenCalledTimes(1));
    await new Promise((r) => setTimeout(r, 50));
    expect(onButtonPress).toHaveBeenCalledTimes(1);

    // 松开后再按，再次触发
    buttons[2] = false;
    await new Promise((r) => setTimeout(r, 50));
    buttons[2] = true;
    await waitFor(() => expect(onButtonPress).toHaveBeenCalledTimes(2));

    vi.unstubAllGlobals();
  });

  it('断连时清零并上报一次 0，不残留旧油门/刹车（#508）', async () => {
    const onChange = vi.fn();
    vi.stubGlobal('navigator', { getGamepads: () => [makePad([0, 1, 1])] });

    const Probe: React.FC = () => {
      useWheelSimDrive({ enabled: true, onChange });
      return null;
    };
    render(<Probe />);

    await waitFor(() => {
      const v = onChange.mock.calls.at(-1)[0] as WheelSimValues;
      expect(v.throttle).toBeGreaterThan(0.5);
      expect(v.brake).toBeGreaterThan(0.5);
    });

    vi.stubGlobal('navigator', { getGamepads: () => [null] });
    await waitFor(() => {
      const v = onChange.mock.calls.at(-1)[0] as WheelSimValues;
      expect(v).toEqual({ angle: 0, throttle: 0, brake: 0 });
    });

    vi.unstubAllGlobals();
  });

  it('值不变时也每帧连续上报（稳持心跳）', async () => {
    const onChange = vi.fn();
    vi.stubGlobal('navigator', { getGamepads: () => [makePad([0, 0.5, 0])] });

    const Probe: React.FC = () => {
      useWheelSimDrive({ enabled: true, onChange });
      return null;
    };
    render(<Probe />);

    await waitFor(() => expect(onChange.mock.calls.length).toBeGreaterThan(2));
    const count = onChange.mock.calls.length;
    await waitFor(() => expect(onChange.mock.calls.length).toBeGreaterThan(count));

    vi.unstubAllGlobals();
  });

  it('优先匹配 config.padId 的设备，未命中回落第一个', async () => {
    const onChange = vi.fn();
    const config: WheelSimConfig = { ...DEFAULT_WHEEL_SIM_CONFIG, padId: 'my-wheel' };
    vi.stubGlobal('navigator', {
      getGamepads: () => [
        makePad([1, -1, 1], [], 'other-pad'),
        makePad([-1, 1, -1], [], 'my-wheel'),
      ],
    });

    const Probe: React.FC = () => {
      useWheelSimDrive({ enabled: true, config, onChange });
      return null;
    };
    render(<Probe />);

    await waitFor(() => expect(onChange).toHaveBeenCalled());
    const v = onChange.mock.calls.at(-1)[0] as WheelSimValues;
    expect(v.angle).toBe(-1);
    expect(v.throttle).toBe(1);
    expect(v.brake).toBe(0);

    vi.unstubAllGlobals();
  });

  it('连接检测常驻：gamepadconnected/disconnect 事件更新 connected', () => {
    vi.stubGlobal('navigator', { getGamepads: () => [null] });
    const states: boolean[] = [];

    const Probe: React.FC = () => {
      const { connected } = useWheelSimDrive({ enabled: false, monitor: false });
      states.push(connected);
      return null;
    };
    render(<Probe />);
    expect(states.at(-1)).toBe(false);

    act(() => {
      window.dispatchEvent(new Event('gamepadconnected'));
    });
    expect(states.at(-1)).toBe(true);

    vi.unstubAllGlobals();
  });
});
