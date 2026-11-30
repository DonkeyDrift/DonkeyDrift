import '@testing-library/jest-dom/vitest';
import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';
import { WheelSimPanel } from './WheelSimPanel';
import { useWheelSimStore } from '../../store/useWheelSimStore';
import { DEFAULT_WHEEL_SIM_CONFIG } from '../../lib/wheelSimMapping';
import type { WheelSimSnapshot } from '../../hooks/useWheelSimDrive';

const makeSnapshot = (over: Partial<WheelSimSnapshot> = {}): WheelSimSnapshot => ({
  connected: true,
  padId: 'test-wheel',
  mapping: '',
  axes: [0, 0, 0],
  buttons: [false, false, false, false],
  angle: 0,
  throttle: 0,
  brake: 0,
  ...over,
});

describe('WheelSimPanel', () => {
  beforeEach(() => {
    // padId 与快照设备一致，抑制「新设备自动弹出向导」，避免污染普通面板用例
    useWheelSimStore.setState({
      config: { ...DEFAULT_WHEEL_SIM_CONFIG, padId: 'test-wheel' },
      captureSlot: null,
    });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('渲染方向盘盘面、双踏板条与 B1-B4 功能按钮', () => {
    render(<WheelSimPanel snapshot={makeSnapshot()} />);

    expect(screen.getByTestId('wheel-sim-disk')).toBeInTheDocument();
    expect(screen.getByTestId('wheel-sim-throttle-bar')).toBeInTheDocument();
    expect(screen.getByTestId('wheel-sim-brake-bar')).toBeInTheDocument();
    for (let i = 0; i < 4; i++) {
      expect(screen.getByTestId(`wheel-sim-button-${i}`)).toBeInTheDocument();
    }
  });

  it('盘面随转向角旋转、踏板条宽度随值变化', () => {
    // 面板从原始轴 + 当前配置实时重算（校准即时反馈）：
    // 轴 [1, 1, -1] → 转向满右、油门踩满、刹车松开
    render(<WheelSimPanel snapshot={makeSnapshot({ axes: [1, 1, -1] })} />);

    const disk = screen.getByTestId('wheel-sim-disk');
    expect(disk).toHaveStyle({ transform: 'rotate(135deg)' });

    expect(screen.getByTestId('wheel-sim-throttle-bar')).toHaveStyle({ width: '100%' });
    expect(screen.getByTestId('wheel-sim-brake-bar')).toHaveStyle({ width: '0%' });
  });

  it('急停锁存时显示徽标', () => {
    const { rerender } = render(<WheelSimPanel snapshot={makeSnapshot()} estop={false} />);
    expect(screen.queryByTestId('wheel-sim-estop-badge')).not.toBeInTheDocument();

    rerender(<WheelSimPanel snapshot={makeSnapshot()} estop />);
    expect(screen.getByTestId('wheel-sim-estop-badge')).toBeInTheDocument();
  });

  it('按钮捕获流：点捕获后 store 进入捕获态，captureButton 绑定原始索引', () => {
    render(<WheelSimPanel snapshot={makeSnapshot()} />);

    fireEvent.click(screen.getByTestId('wheel-sim-capture-1'));
    expect(useWheelSimStore.getState().captureSlot).toBe(1);

    // 模拟按下面板外的原始按钮 7（由 DrivePage 的边沿回调转发给 store）
    act(() => {
      useWheelSimStore.getState().captureButton(7);
    });

    const state = useWheelSimStore.getState();
    expect(state.captureSlot).toBeNull();
    expect(state.config.buttons[1]).toBe(7);
    expect(state.config.buttons[0]).toBe(0);

    // 槽位显示已绑定的原始索引
    expect(screen.getByTestId('wheel-sim-capture-1')).toHaveTextContent('轴 7');
  });

  it('捕获中再点一次取消', () => {
    render(<WheelSimPanel snapshot={makeSnapshot()} />);

    fireEvent.click(screen.getByTestId('wheel-sim-capture-2'));
    expect(useWheelSimStore.getState().captureSlot).toBe(2);

    fireEvent.click(screen.getByTestId('wheel-sim-capture-2'));
    expect(useWheelSimStore.getState().captureSlot).toBeNull();
  });

  it('轴选择与反向写回 store', () => {
    render(<WheelSimPanel snapshot={makeSnapshot()} />);

    // 油门踏板轴下拉（select 的 aria-label = 油门踏板，唯一）
    const select = screen.getByRole('combobox', { name: '油门踏板' }) as HTMLSelectElement;
    fireEvent.change(select, { target: { value: '5' } });
    expect(useWheelSimStore.getState().config.throttle.axis).toBe(5);

    // 反向复选：校准区按 转向/油门/刹车 顺序各一个，取第 3 个（刹车）
    const invert = screen.getAllByRole('checkbox')[2];
    fireEvent.click(invert);
    expect(useWheelSimStore.getState().config.brake.invert).toBe(true);
  });

  it('恢复默认重置配置', () => {
    useWheelSimStore.getState().patchAxis('steering', { axis: 5 });
    useWheelSimStore.getState().setButton(0, 9);
    render(<WheelSimPanel snapshot={makeSnapshot()} />);

    fireEvent.click(screen.getByText('恢复默认'));

    expect(useWheelSimStore.getState().config).toEqual(DEFAULT_WHEEL_SIM_CONFIG);
  });

  it('按下状态点亮对应按钮', () => {
    render(<WheelSimPanel snapshot={makeSnapshot({ buttons: [false, true, false, false] })} />);

    expect(screen.getByTestId('wheel-sim-button-1')).toHaveClass('text-cyan-200');
    expect(screen.getByTestId('wheel-sim-button-0')).not.toHaveClass('text-cyan-200');
  });

  it('一键校准向导按钮打开向导对话框', () => {
    vi.useFakeTimers();
    render(<WheelSimPanel snapshot={makeSnapshot()} />);

    fireEvent.click(screen.getByTestId('wheel-sim-calibrate'));

    expect(screen.getByTestId('wheel-calibration-wizard')).toBeInTheDocument();
  });

  it('已校准设备不自动弹出向导', () => {
    render(<WheelSimPanel snapshot={makeSnapshot()} />);

    expect(screen.queryByTestId('wheel-calibration-wizard')).not.toBeInTheDocument();
  });

  it('首次连接未校准设备自动弹出校准向导', () => {
    vi.useFakeTimers();
    useWheelSimStore.setState({ config: { ...DEFAULT_WHEEL_SIM_CONFIG, padId: undefined }, captureSlot: null });
    render(<WheelSimPanel snapshot={makeSnapshot({ padId: 'brand-new-wheel' })} />);

    expect(screen.getByTestId('wheel-calibration-wizard')).toBeInTheDocument();
  });

  it('力反馈折叠区默认收起，展开后可配置开关/端口', () => {
    render(<WheelSimPanel snapshot={makeSnapshot()} />);
    expect(screen.queryByTestId('wheel-sim-ffb-enabled')).not.toBeInTheDocument();

    fireEvent.click(screen.getByTestId('wheel-sim-ffb-toggle'));
    expect(screen.getByTestId('wheel-sim-ffb-enabled')).toBeInTheDocument();
    expect(screen.getByTestId('wheel-sim-ffb-port')).toBeInTheDocument();
  });

  it('FFB 设置改动写回 store（patchFfb / patchFfbEffect）', () => {
    render(<WheelSimPanel snapshot={makeSnapshot()} />);
    fireEvent.click(screen.getByTestId('wheel-sim-ffb-toggle'));

    fireEvent.click(screen.getByTestId('wheel-sim-ffb-enabled'));
    expect(useWheelSimStore.getState().config.ffb.enabled).toBe(true);

    fireEvent.change(screen.getByTestId('wheel-sim-ffb-port'), { target: { value: 'COM5' } });
    expect(useWheelSimStore.getState().config.ffb.port).toBe('COM5');

    fireEvent.click(screen.getByTestId('wheel-sim-ffb-collision-enabled'));
    expect(useWheelSimStore.getState().config.ffb.effects.collision.enabled).toBe(false);
  });
});
