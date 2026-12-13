import React from 'react';
import { act, render } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useDriveHotkeys } from './useDriveHotkeys';

const HookProbe: React.FC<{
  onResetCar?: () => void;
  onRestartRace?: () => void;
  onToggleRecording?: () => void;
  enabled?: boolean;
}> = ({ onResetCar, onRestartRace, onToggleRecording, enabled = true }) => {
  useDriveHotkeys({ enabled, onResetCar, onRestartRace, onToggleRecording });
  return null;
};

const mountEditable = (kind: 'input' | 'textarea' | 'contenteditable'): HTMLElement => {
  let el: HTMLElement;
  if (kind === 'contenteditable') {
    el = document.createElement('div');
    el.setAttribute('contenteditable', 'true');
    // jsdom 未实现 isContentEditable，按真实浏览器语义补上，使守卫可被触发
    Object.defineProperty(el, 'isContentEditable', { value: true });
  } else {
    el = document.createElement(kind);
  }
  document.body.appendChild(el);
  return el;
};

describe('useDriveHotkeys', () => {
  it('Backspace 触发复位小车回调且 preventDefault（拦浏览器后退）', () => {
    const onResetCar = vi.fn();
    render(<HookProbe onResetCar={onResetCar} />);

    const ev = new KeyboardEvent('keydown', { key: 'Backspace', cancelable: true });
    const prevented = !window.dispatchEvent(ev) || ev.defaultPrevented;

    expect(onResetCar).toHaveBeenCalledTimes(1);
    expect(prevented).toBe(true);
  });

  it('Enter 触发比赛重启回调且 preventDefault', () => {
    const onRestartRace = vi.fn();
    render(<HookProbe onRestartRace={onRestartRace} />);

    const ev = new KeyboardEvent('keydown', { key: 'Enter', cancelable: true });
    const prevented = !window.dispatchEvent(ev) || ev.defaultPrevented;

    expect(onRestartRace).toHaveBeenCalledTimes(1);
    expect(prevented).toBe(true);
  });

  it('R 等既有快捷键不受影响', () => {
    const onToggleRecording = vi.fn();
    render(<HookProbe onToggleRecording={onToggleRecording} />);

    act(() => {
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'r' }));
    });

    expect(onToggleRecording).toHaveBeenCalledTimes(1);
  });

  it.each(['input', 'textarea', 'contenteditable'] as const)(
    '%s 中按 Backspace/Enter 不触发复位/重启',
    (kind) => {
      const onResetCar = vi.fn();
      const onRestartRace = vi.fn();
      render(<HookProbe onResetCar={onResetCar} onRestartRace={onRestartRace} />);

      const el = mountEditable(kind);
      try {
        act(() => {
          el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Backspace', bubbles: true }));
          el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
        });
        expect(onResetCar).not.toHaveBeenCalled();
        expect(onRestartRace).not.toHaveBeenCalled();
      } finally {
        el.remove();
      }
    },
  );

  it('enabled=false 时不响应任何快捷键', () => {
    const onResetCar = vi.fn();
    const onRestartRace = vi.fn();
    render(<HookProbe onResetCar={onResetCar} onRestartRace={onRestartRace} enabled={false} />);

    act(() => {
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Backspace' }));
      window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' }));
    });

    expect(onResetCar).not.toHaveBeenCalled();
    expect(onRestartRace).not.toHaveBeenCalled();
  });
});
