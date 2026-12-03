import '@testing-library/jest-dom/vitest';
import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';
import { WheelSimCalibrationWizard } from './WheelSimCalibrationWizard';
import { useWheelSimStore } from '../../store/useWheelSimStore';
import { DEFAULT_WHEEL_SIM_CONFIG } from '../../lib/wheelSimMapping';

const Wizard: React.FC<{ axes: number[]; onClose?: () => void }> = ({ axes, onClose }) => (
  <WheelSimCalibrationWizard open connected axes={axes} padId="test-wheel" onClose={onClose ?? vi.fn()} />
);

describe('WheelSimCalibrationWizard', () => {
  beforeEach(() => {
    useWheelSimStore.setState({ config: DEFAULT_WHEEL_SIM_CONFIG, captureSlot: null });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('打开后自动识别转向轴：动作最大的轴被绑定', () => {
    vi.useFakeTimers();
    const { rerender } = render(<Wizard axes={[0, 0, 0, 0]} />);
    // 300ms 后自动开始识别
    act(() => {
      vi.advanceTimersByTime(300);
    });
    // 轴 2 大幅左右动作 3 秒+
    for (let k = 0; k < 6; k += 1) {
      act(() => {
        rerender(<Wizard axes={[0, 0, k % 2 ? 0.9 : -0.9, 0]} />);
        vi.advanceTimersByTime(600);
      });
    }
    expect(useWheelSimStore.getState().config.steering.axis).toBe(2);
  });

  it('油门踏板识别：绑定轴、松开位置记为中位、默认不反向', () => {
    vi.useFakeTimers();
    const { rerender } = render(<Wizard axes={[-1, -1, 0, 0]} />);
    act(() => {
      vi.advanceTimersByTime(300);
    });
    // 进入油门踏板步骤（下一步 ×2，自动开始识别）
    fireEvent.click(screen.getByText('下一步'));
    fireEvent.click(screen.getByText('下一步'));
    for (let k = 0; k < 6; k += 1) {
      act(() => {
        rerender(<Wizard axes={[-1, k % 2 ? 1 : -1, 0, 0]} />);
        vi.advanceTimersByTime(600);
      });
    }
    const cfg = useWheelSimStore.getState().config;
    expect(cfg.throttle.axis).toBe(1);
    expect(cfg.throttle.center).toBe(-1);
    expect(cfg.throttle.invert).toBe(false);
  });

  it('刹车踏板按下方向朝 -1 时自动设置反向、中位记为松开值', () => {
    vi.useFakeTimers();
    const { rerender } = render(<Wizard axes={[0, 0, 1, 0]} />);
    act(() => {
      vi.advanceTimersByTime(300);
    });
    fireEvent.click(screen.getByText('下一步'));
    fireEvent.click(screen.getByText('下一步'));
    fireEvent.click(screen.getByText('下一步'));
    // 刹车轴 2：松开 +1、踩下 -1
    for (let k = 0; k < 6; k += 1) {
      act(() => {
        rerender(<Wizard axes={[0, 0, k % 2 ? -1 : 1, 0]} />);
        vi.advanceTimersByTime(600);
      });
    }
    const cfg = useWheelSimStore.getState().config;
    expect(cfg.brake.axis).toBe(2);
    expect(cfg.brake.center).toBe(1);
    expect(cfg.brake.invert).toBe(true);
  });

  it('方向确认步骤可切换反向', () => {
    render(<Wizard axes={[0, 0, 0, 0]} />);
    fireEvent.click(screen.getByText('下一步'));
    expect(useWheelSimStore.getState().config.steering.invert).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: /左右相反/ }));
    expect(useWheelSimStore.getState().config.steering.invert).toBe(true);
  });

  it('按钮步骤顺序捕获：绑定后自动推进，跳过记为未绑定', () => {
    vi.useFakeTimers();
    render(<Wizard axes={[0, 0, 0, 0]} />);
    fireEvent.click(screen.getByText('下一步'));
    fireEvent.click(screen.getByText('下一步'));
    fireEvent.click(screen.getByText('下一步'));
    fireEvent.click(screen.getByText('下一步'));
    expect(screen.getByTestId('wheel-wiz-waiting')).toHaveTextContent('录制');

    // 模拟按下面板原始按钮 7（由 DrivePage 边沿回调转发给 store）
    act(() => {
      useWheelSimStore.getState().captureButton(7);
    });
    expect(useWheelSimStore.getState().config.buttons[0]).toBe(7);
    expect(screen.getByTestId('wheel-wiz-waiting')).toHaveTextContent('复位');

    // 跳过 B2，直接绑定 B3
    fireEvent.click(screen.getByTestId('wheel-wiz-skip-button'));
    expect(screen.getByTestId('wheel-wiz-waiting')).toHaveTextContent('模式');
    act(() => {
      useWheelSimStore.getState().captureButton(5);
    });
    expect(useWheelSimStore.getState().config.buttons[2]).toBe(5);
    expect(useWheelSimStore.getState().config.buttons[1]).toBe(-1);

    // 跳过 B4 → 全部完成
    fireEvent.click(screen.getByTestId('wheel-wiz-skip-button'));
    expect(screen.queryByTestId('wheel-wiz-waiting')).not.toBeInTheDocument();
  });

  it('完成步骤可采样死区并写入三轴', () => {
    vi.useFakeTimers();
    const onClose = vi.fn();
    const axes = [0, 0, 0, 0];
    const { rerender } = render(<WheelSimCalibrationWizard open connected axes={axes} padId="w" onClose={onClose} />);
    for (let i = 0; i < 5; i += 1) fireEvent.click(screen.getByText('下一步'));
    fireEvent.click(screen.getByRole('button', { name: /测死区/ }));
    // 静置噪声 ±0.01，持续 2 秒+
    for (let k = 0; k < 5; k += 1) {
      act(() => {
        vi.advanceTimersByTime(600);
        rerender(<WheelSimCalibrationWizard open connected axes={[0.01, -0.01, 0, 0]} padId="w" onClose={onClose} />);
      });
    }
    const cfg = useWheelSimStore.getState().config;
    // noise 0.01 + 0.03 → 钳到下限 0.04
    expect(cfg.steering.deadzone).toBe(0.04);
    expect(cfg.throttle.deadzone).toBe(0.04);
    expect(cfg.brake.deadzone).toBe(0.04);
  });

  it('保存并关闭写入 padId 并回调关闭', () => {
    const onClose = vi.fn();
    render(<WheelSimCalibrationWizard open connected axes={[0, 0, 0, 0]} padId="my-wheel" onClose={onClose} />);
    for (let i = 0; i < 5; i += 1) fireEvent.click(screen.getByText('下一步'));
    fireEvent.click(screen.getByText('保存并关闭'));
    expect(useWheelSimStore.getState().config.padId).toBe('my-wheel');
    expect(onClose).toHaveBeenCalled();
    expect(useWheelSimStore.getState().captureSlot).toBeNull();
  });

  it('未连接时提示无法识别', () => {
    render(<WheelSimCalibrationWizard open connected={false} axes={[]} onClose={vi.fn()} />);
    expect(screen.getByText('未检测到方向盘（请按任意按键激活）')).toBeInTheDocument();
  });
});
