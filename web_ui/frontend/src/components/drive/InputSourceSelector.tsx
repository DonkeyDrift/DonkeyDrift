import React, { useState } from 'react';
import { Gamepad2, Smartphone, Joystick, Keyboard, Cpu, Gauge, ChevronDown, ChevronUp } from 'lucide-react';
import { useTranslation } from '@/i18n';
import { Menu } from '../Menu';

export type InputSource = 'joystick' | 'keyboard' | 'gamepad' | 'wheel-sim' | 'gyro' | 'esp32';

interface InputSourceSelectorProps {
  value: InputSource;
  onChange: (source: InputSource) => void;
  gamepadConnected?: boolean;
  gyroAvailable?: boolean;
  className?: string;
}

const SOURCES: { value: InputSource; labelKey: string; icon: React.ReactNode }[] = [
  { value: 'joystick', labelKey: 'drive.sourceJoystick', icon: <Joystick className="w-3.5 h-3.5" /> },
  { value: 'keyboard', labelKey: 'drive.sourceKeyboard', icon: <Keyboard className="w-3.5 h-3.5" /> },
  { value: 'gamepad', labelKey: 'drive.sourceGamepad', icon: <Gamepad2 className="w-3.5 h-3.5" /> },
  { value: 'wheel-sim', labelKey: 'drive.sourceWheelSim', icon: <Gauge className="w-3.5 h-3.5" /> },
  { value: 'gyro', labelKey: 'drive.sourceGyro', icon: <Smartphone className="w-3.5 h-3.5" /> },
  { value: 'esp32', labelKey: 'drive.sourceEsp32', icon: <Cpu className="w-3.5 h-3.5" /> },
];

export const InputSourceSelector: React.FC<InputSourceSelectorProps> = ({
  value,
  onChange,
  gamepadConnected = false,
  gyroAvailable = true,
  className = '',
}) => {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);

  const selected = SOURCES.find((s) => s.value === value)!;
  const others = SOURCES.filter((s) => s.value !== value);

  const isDisabled = (source: InputSource) =>
    ((source === 'gamepad' || source === 'wheel-sim') && !gamepadConnected) ||
    (source === 'gyro' && !gyroAvailable);

  /** 手柄/方向盘模拟器共用连接态指示 */
  const hasDeviceDot = (source: InputSource) =>
    (source === 'gamepad' || source === 'wheel-sim') && gamepadConnected;

  const handleSelect = (source: InputSource) => {
    if (isDisabled(source)) return;
    onChange(source);
    setOpen(false);
  };

  return (
    <Menu
      open={open}
      onOpenChange={setOpen}
      data-testid="input-source-selector"
      className={`relative inline-block ${className}`}
      panelClassName="top-full left-0 w-max min-w-full pt-1"
      trigger={
        <button
          onClick={() => setOpen(!open)}
          className="px-3 py-1.5 rounded-lg border border-zinc-800 bg-zinc-900 text-xs font-medium flex items-center justify-between gap-2 text-cyan-400 hover:bg-zinc-800 transition-colors whitespace-nowrap"
          title={t('drive.inputSource')}
        >
          <span className="flex items-center gap-1.5">
            {selected.icon}
            <span>{t(selected.labelKey)}</span>
            {hasDeviceDot(selected.value) && (
              <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
            )}
          </span>
          {open ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
        </button>
      }
    >
      <div className="rounded-lg border border-zinc-800 bg-zinc-900 shadow-float overflow-hidden">
        {others.map((src) => {
          const disabled = isDisabled(src.value);
          return (
            <button
              key={src.value}
              onClick={() => handleSelect(src.value)}
              disabled={disabled}
              className={`w-full px-3 py-1.5 text-xs font-medium flex items-center gap-1.5 transition-colors text-left whitespace-nowrap
                ${disabled
                  ? 'text-zinc-600 cursor-not-allowed'
                  : 'text-zinc-400 hover:text-zinc-200 hover:bg-zinc-800'
                }
              `}
              title={
                src.value === 'gamepad'
                  ? gamepadConnected ? t('drive.gamepadConnected') : t('drive.gamepadNotDetected')
                  : src.value === 'wheel-sim'
                    ? gamepadConnected ? t('drive.wheelSimConnected') : t('drive.wheelSimNotDetected')
                    : src.value === 'gyro'
                      ? gyroAvailable ? t('drive.gyroSupported') : t('drive.gyroNotSupported')
                      : t(src.labelKey)
              }
            >
              {src.icon}
              <span>{t(src.labelKey)}</span>
              {hasDeviceDot(src.value) && (
                <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
              )}
            </button>
          );
        })}
      </div>
    </Menu>
  );
};
