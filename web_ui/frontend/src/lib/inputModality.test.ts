import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import {
  installInputModalityTracker,
  setInputModality,
  INPUT_MODALITY_ATTR,
} from './inputModality';

describe('inputModality', () => {
  let uninstall: () => void = () => {};

  beforeEach(() => {
    document.documentElement.removeAttribute(INPUT_MODALITY_ATTR);
  });

  afterEach(() => {
    uninstall();
    document.documentElement.removeAttribute(INPUT_MODALITY_ATTR);
  });

  it('安装后默认标记为 keyboard（键盘焦点环可见）', () => {
    uninstall = installInputModalityTracker();
    expect(document.documentElement.getAttribute(INPUT_MODALITY_ATTR)).toBe('keyboard');
  });

  it('pointerdown 切到 pointer：Safari 点击按钮后焦点环隐藏', () => {
    uninstall = installInputModalityTracker();
    document.dispatchEvent(new Event('pointerdown', { bubbles: true }));
    expect(document.documentElement.getAttribute(INPUT_MODALITY_ATTR)).toBe('pointer');
  });

  it('pointerdown 之后 Tab 键切回 keyboard：键盘导航焦点环恢复', () => {
    uninstall = installInputModalityTracker();
    document.dispatchEvent(new Event('pointerdown', { bubbles: true }));
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true }));
    expect(document.documentElement.getAttribute(INPUT_MODALITY_ATTR)).toBe('keyboard');
  });

  it('带修饰键的按键（Cmd/Ctrl/Alt）不切回 keyboard', () => {
    uninstall = installInputModalityTracker();
    document.dispatchEvent(new Event('pointerdown', { bubbles: true }));
    document.dispatchEvent(
      new KeyboardEvent('keydown', { key: 'Tab', metaKey: true, bubbles: true })
    );
    expect(document.documentElement.getAttribute(INPUT_MODALITY_ATTR)).toBe('pointer');
  });

  it('重复安装是幂等的，卸载后移除标记并可再次安装', () => {
    const first = installInputModalityTracker();
    const second = installInputModalityTracker();
    second();
    expect(document.documentElement.getAttribute(INPUT_MODALITY_ATTR)).toBe('keyboard');
    first();
    expect(document.documentElement.hasAttribute(INPUT_MODALITY_ATTR)).toBe(false);
    uninstall = installInputModalityTracker();
    expect(document.documentElement.getAttribute(INPUT_MODALITY_ATTR)).toBe('keyboard');
  });

  it('setInputModality 可直接设置标记', () => {
    setInputModality('pointer');
    expect(document.documentElement.getAttribute(INPUT_MODALITY_ATTR)).toBe('pointer');
    setInputModality('keyboard');
    expect(document.documentElement.getAttribute(INPUT_MODALITY_ATTR)).toBe('keyboard');
  });
});
