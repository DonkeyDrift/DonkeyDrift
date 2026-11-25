import { useEffect, useRef, useState } from 'react';
import {
  DEFAULT_WHEEL_SIM_CONFIG,
  WheelSimConfig,
  isButtonBound,
  mapPedal,
  mapSteering,
} from '../lib/wheelSimMapping';

export interface WheelSimValues {
  angle: number;
  throttle: number;
  brake: number;
}

interface UseWheelSimDriveOptions {
  /** 是否为当前输入源：为 true 时输出 angle/throttle/brake 与按钮边沿 */
  enabled?: boolean;
  /** 面板打开（输入源不一定是我）时也需要轴/按钮快照 */
  monitor?: boolean;
  config?: WheelSimConfig;
  onChange?: (values: WheelSimValues) => void;
  /** 任意原始按钮（gamepad.buttons 索引）按下边沿（false→true）时触发 */
  onButtonPress?: (rawIndex: number) => void;
}

export interface WheelSimSnapshot {
  connected: boolean;
  padId: string;
  mapping: string;
  axes: number[];
  /** B1-B4 按下状态（按 config.buttons 解析，未绑定恒 false） */
  buttons: boolean[];
  angle: number;
  throttle: number;
  brake: number;
}

const SNAPSHOT_INTERVAL_MS = 50;

/**
 * 方向盘模拟器输入 Hook（HTML5 Gamepad API）
 * 与 useGamepadDrive 同款连接检测/断连清零/每帧心跳语义（#508），
 * 额外支持刹车踏板轴与 B1-B4 功能按钮（原始按钮索引边沿回调）。
 * 设备选择：优先 config.padId 匹配，未绑定/未命中时取第一个已连接手柄。
 */
export const useWheelSimDrive = ({
  enabled = true,
  monitor = false,
  config = DEFAULT_WHEEL_SIM_CONFIG,
  onChange,
  onButtonPress,
}: UseWheelSimDriveOptions = {}): WheelSimSnapshot => {
  const [connected, setConnected] = useState(false);
  const [snapshot, setSnapshot] = useState<{
    padId: string;
    mapping: string;
    axes: number[];
    buttons: boolean[];
    angle: number;
    throttle: number;
    brake: number;
  }>({ padId: '', mapping: '', axes: [], buttons: [false, false, false, false], angle: 0, throttle: 0, brake: 0 });
  const rafRef = useRef<number | null>(null);
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;
  const onButtonPressRef = useRef(onButtonPress);
  onButtonPressRef.current = onButtonPress;
  const configRef = useRef(config);
  configRef.current = config;
  const lastValueRef = useRef<WheelSimValues>({ angle: 0, throttle: 0, brake: 0 });
  const prevButtonsRef = useRef<boolean[]>([false, false, false, false]);

  // 连接检测常驻运行（不受 enabled/monitor 门控），否则切换菜单里选项永远灰着。
  // 除 gamepadconnected/gamepaddisconnected 事件外，再以「轮询 + 用户手势」兜底：
  // macOS Safari/Chrome 只有在页面获得焦点时按过手柄按键后才把手柄暴露给页面。
  useEffect(() => {
    const detect = () => {
      const pads = navigator.getGamepads?.() ?? [];
      setConnected(pads.filter((p) => p !== null && p.connected !== false).length > 0);
    };

    const handleConnect = () => setConnected(true);
    const handleDisconnect = () => detect();

    window.addEventListener('gamepadconnected', handleConnect);
    window.addEventListener('gamepaddisconnected', handleDisconnect);
    window.addEventListener('focus', detect);
    window.addEventListener('pointerdown', detect);
    window.addEventListener('keydown', detect);
    const timer = window.setInterval(detect, 1000);
    detect();

    return () => {
      window.removeEventListener('gamepadconnected', handleConnect);
      window.removeEventListener('gamepaddisconnected', handleDisconnect);
      window.removeEventListener('focus', detect);
      window.removeEventListener('pointerdown', detect);
      window.removeEventListener('keydown', detect);
      window.clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    if (!enabled && !monitor) return;

    let lastSnapshotAt = 0;
    const poll = () => {
      const pads = navigator.getGamepads?.() ?? [];
      const list = Array.from(pads).filter((p) => p !== null && p.connected !== false);
      const preferred = configRef.current.padId;
      const pad = (preferred ? list.find((p) => p.id === preferred) : undefined) ?? list[0] ?? null;

      if (pad) {
        setConnected(true);
        const current = configRef.current;
        const angle = mapSteering(pad.axes[current.steering.axis], current.steering);
        const throttle = mapPedal(pad.axes[current.throttle.axis], current.throttle);
        const brake = mapPedal(pad.axes[current.brake.axis], current.brake);
        // B1-B4 解析 + 原始按钮边沿（捕获/动作共用，消费方自行决定语义）
        const pressed = current.buttons.map((idx) =>
          isButtonBound(idx) ? (pad.buttons[idx]?.pressed ?? false) : false,
        );
        if (enabled) {
          // 每帧上报（不按值变化门控）：mux 侧新鲜度检查以「轮询仍在跑」为活判据
          lastValueRef.current = { angle, throttle, brake };
          onChangeRef.current?.({ angle, throttle, brake });
          for (let raw = 0; raw < pad.buttons.length; raw++) {
            const isDown = pad.buttons[raw]?.pressed ?? false;
            const wasDown = prevButtonsRef.current[raw] ?? false;
            if (isDown && !wasDown) onButtonPressRef.current?.(raw);
          }
        }
        prevButtonsRef.current = Array.from(pad.buttons, (b) => b?.pressed ?? false);
        const now = Date.now();
        if (monitor && now - lastSnapshotAt >= SNAPSHOT_INTERVAL_MS) {
          lastSnapshotAt = now;
          setSnapshot({
            padId: pad.id,
            mapping: pad.mapping,
            axes: Array.from(pad.axes),
            buttons: pressed,
            angle,
            throttle,
            brake,
          });
        }
      } else {
        setConnected(false);
        prevButtonsRef.current = [];
        // 断连兜底：清零并上报一次 0，防止 60Hz 控制循环继续发送断连瞬间的旧油门（#508）
        const last = lastValueRef.current;
        if (last.angle !== 0 || last.throttle !== 0 || last.brake !== 0) {
          lastValueRef.current = { angle: 0, throttle: 0, brake: 0 };
          onChangeRef.current?.({ angle: 0, throttle: 0, brake: 0 });
        }
      }

      rafRef.current = requestAnimationFrame(poll);
    };

    rafRef.current = requestAnimationFrame(poll);

    return () => {
      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
    };
  }, [enabled, monitor]);

  return {
    connected,
    padId: snapshot.padId,
    mapping: snapshot.mapping,
    axes: snapshot.axes,
    buttons: snapshot.buttons,
    angle: snapshot.angle,
    throttle: snapshot.throttle,
    brake: snapshot.brake,
  };
};
