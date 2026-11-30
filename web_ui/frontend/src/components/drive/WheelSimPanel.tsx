import React, { useEffect, useRef, useState } from 'react';
import { ChevronDown, ChevronUp, Gauge, RotateCcw, Wand2, X } from 'lucide-react';
import { useTranslation } from '@/i18n';
import { useWheelSimStore } from '../../store/useWheelSimStore';
import { WheelAxisRole, mapPedal, mapSteering } from '../../lib/wheelSimMapping';
import type { WheelSimSnapshot } from '../../hooks/useWheelSimDrive';
import { WheelSimCalibrationWizard } from './WheelSimCalibrationWizard';

interface WheelSimPanelProps {
  snapshot: WheelSimSnapshot;
  /** 急停锁存中（油门归零 + 刹车踩满） */
  estop?: boolean;
  className?: string;
}

const AXIS_ROLES: Array<{ role: WheelAxisRole; labelKey: string }> = [
  { role: 'steering', labelKey: 'drive.wheelSimSteering' },
  { role: 'throttle', labelKey: 'drive.wheelSimThrottle' },
  { role: 'brake', labelKey: 'drive.wheelSimBrake' },
];

const BUTTON_LABEL_KEYS = [
  'drive.wheelSimBtnRecord',
  'drive.wheelSimBtnReset',
  'drive.wheelSimBtnMode',
  'drive.wheelSimBtnEstop',
];

const MiniSlider: React.FC<{
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  onChange: (value: number) => void;
}> = ({ label, value, min, max, step, onChange }) => (
  <div>
    <div className="mb-1 flex items-center justify-between text-xs text-zinc-500">
      <span>{label}</span>
      <span className="font-mono text-zinc-400">{value.toFixed(2)}</span>
    </div>
    <input
      type="range"
      min={min}
      max={max}
      step={step}
      value={value}
      onChange={(e) => onChange(Number(e.target.value))}
      className="h-3 w-full cursor-pointer accent-cyan-400"
    />
  </div>
);

/** 方向盘盘面：随转向角旋转（±135°），平滑过渡 */
const SteeringWheel: React.FC<{ angle: number; label: string }> = ({ angle, label }) => (
  <div className="relative flex h-[132px] w-[132px] items-center justify-center">
    {/* 固定指针：标出盘面转角 */}
    <div className="absolute top-0 left-1/2 h-3 w-1 -translate-x-1/2 rounded-b bg-cyan-400" />
    <svg
      viewBox="0 0 100 100"
      role="img"
      aria-label={label}
      data-testid="wheel-sim-disk"
      className="h-full w-full transition-transform duration-100 ease-out motion-reduce:transition-none"
      style={{ transform: `rotate(${angle * 135}deg)` }}
    >
      <circle cx="50" cy="50" r="43" fill="#18181b" stroke="#3f3f46" strokeWidth="8" />
      {/* 三辐条 + 轮毂 */}
      <line x1="50" y1="50" x2="50" y2="10" stroke="#52525b" strokeWidth="7" strokeLinecap="round" />
      <line x1="50" y1="50" x2="15" y2="70" stroke="#52525b" strokeWidth="7" strokeLinecap="round" />
      <line x1="50" y1="50" x2="85" y2="70" stroke="#52525b" strokeWidth="7" strokeLinecap="round" />
      <circle cx="50" cy="50" r="11" fill="#3f3f46" stroke="#71717a" strokeWidth="2" />
      {/* 顶部随动标记：看得出盘面旋转 */}
      <circle cx="50" cy="14" r="4" fill="#22d3ee" />
    </svg>
  </div>
);

/** 踏板条：0..1 横向条 + 百分比 */
const PedalBar: React.FC<{ label: string; value: number; color: string; testId: string }> = ({
  label,
  value,
  color,
  testId,
}) => (
  <div className="flex items-center gap-2 text-xs text-zinc-500">
    <span className="w-14 shrink-0">{label}</span>
    <div className="relative h-2 flex-1 overflow-hidden rounded-full bg-zinc-800">
      <div
        data-testid={testId}
        className="absolute inset-y-0 left-0 rounded-full transition-[width] duration-75 motion-reduce:transition-none"
        style={{ width: `${Math.round(value * 100)}%`, background: color }}
      />
    </div>
    <span className="w-9 shrink-0 text-right font-mono text-zinc-400">{Math.round(value * 100)}%</span>
  </div>
);

export const WheelSimPanel: React.FC<WheelSimPanelProps> = ({
  snapshot,
  estop = false,
  className = '',
}) => {
  const { t } = useTranslation();
  const { config, captureSlot, patchAxis, patchFfb, patchFfbEffect, beginCapture, cancelCapture, reset } =
    useWheelSimStore();
  const [calibOpen, setCalibOpen] = useState(true);
  const [ffbOpen, setFfbOpen] = useState(false);
  const [wizardOpen, setWizardOpen] = useState(false);
  const dismissedPadsRef = useRef<Set<string>>(new Set());

  // 首次连接未校准设备（本地无 padId 记录）自动弹出校准向导，每台设备每会话一次
  // （与 GamepadConfigPanel 同款行为）
  useEffect(() => {
    if (!snapshot.connected || !snapshot.padId) return;
    if (config.padId === snapshot.padId) return;
    if (dismissedPadsRef.current.has(snapshot.padId)) return;
    dismissedPadsRef.current.add(snapshot.padId);
    setWizardOpen(true);
  }, [snapshot.connected, snapshot.padId, config.padId]);

  const axisCount = Math.max(
    snapshot.axes.length,
    config.steering.axis + 1,
    config.throttle.axis + 1,
    config.brake.axis + 1,
    6,
  );
  const axisOptions = Array.from({ length: axisCount }, (_, i) => i);
  const wheelAngle = mapSteering(snapshot.axes[config.steering.axis], config.steering);
  const throttleOut = mapPedal(snapshot.axes[config.throttle.axis], config.throttle);
  const brakeOut = mapPedal(snapshot.axes[config.brake.axis], config.brake);

  return (
    <div
      data-testid="wheel-sim-panel"
      className={`w-full space-y-3 rounded-lg border border-zinc-800 bg-zinc-950 p-3 ${className}`}
    >
      {/* 盘面 + 状态 */}
      <div className="flex flex-col items-center gap-1">
        <div className="flex w-full items-center justify-between text-xs text-zinc-500">
          <span className="inline-flex items-center gap-1.5 font-medium">
            <Gauge className="h-4 w-4" />
            {t('drive.sourceWheelSim')}
            {snapshot.connected && <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />}
          </span>
          {estop && (
            <span
              data-testid="wheel-sim-estop-badge"
              className="rounded border border-red-500/40 bg-red-500/15 px-1.5 py-0.5 font-medium text-red-400"
            >
              {t('drive.wheelSimEstopActive')}
            </span>
          )}
        </div>
        <SteeringWheel angle={wheelAngle} label={t('drive.sourceWheelSim')} />
      </div>

      {/* 踏板 */}
      <div className="space-y-1.5">
        <PedalBar
          label={t('drive.wheelSimThrottle')}
          value={throttleOut}
          color="#34d399"
          testId="wheel-sim-throttle-bar"
        />
        <PedalBar
          label={t('drive.wheelSimBrake')}
          value={brakeOut}
          color="#f87171"
          testId="wheel-sim-brake-bar"
        />
      </div>

      {/* B1-B4 功能按钮 */}
      <div>
        <p className="mb-1.5 text-xs uppercase tracking-wider text-zinc-500">{t('drive.wheelSimButtons')}</p>
        <div className="grid grid-cols-4 gap-1.5">
          {[0, 1, 2, 3].map((i) => {
            const down = snapshot.buttons[i] ?? false;
            return (
              <div key={i} className="flex flex-col items-center gap-1">
                <div
                  data-testid={`wheel-sim-button-${i}`}
                  className={`flex h-9 w-full items-center justify-center rounded border text-xs font-bold transition-colors ${
                    down
                      ? 'border-cyan-400/70 bg-cyan-500/25 text-cyan-200'
                      : 'border-zinc-800 bg-zinc-800 text-zinc-500'
                  }`}
                >
                  B{i + 1}
                </div>
                <span className="text-[10px] leading-none text-zinc-500">{t(BUTTON_LABEL_KEYS[i])}</span>
              </div>
            );
          })}
        </div>
      </div>

      {/* 校准 */}
      <div className="rounded-lg border border-zinc-800">
        <button
          type="button"
          onClick={() => setCalibOpen(!calibOpen)}
          data-testid="wheel-sim-calib-toggle"
          className="flex w-full items-center justify-between px-3 py-2 text-xs text-zinc-400 hover:text-zinc-200"
        >
          <span className="font-medium">{t('drive.wheelSimCalibration')}</span>
          {calibOpen ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
        </button>

        {calibOpen && (
          <div className="space-y-3 border-t border-zinc-800 px-3 pb-3 pt-3">
            <div className="flex items-center justify-between text-xs text-zinc-500">
              <span className="uppercase tracking-wider">{t('drive.wheelSimDevice')}</span>
              <span className="max-w-[190px] truncate">
                {snapshot.connected ? snapshot.padId || '-' : t('drive.wheelSimNoDevice')}
              </span>
            </div>

            {AXIS_ROLES.map(({ role, labelKey }) => (
              <div key={role} className="space-y-1.5 rounded-md border border-zinc-800/70 p-2">
                <div className="flex items-center justify-between gap-2">
                  <p className="text-xs font-medium text-zinc-400">{t(labelKey)}</p>
                  <div className="flex items-center gap-2">
                    <select
                      aria-label={t(labelKey)}
                      value={config[role].axis}
                      onChange={(e) => patchAxis(role, { axis: Number(e.target.value) })}
                      className="rounded-md border border-zinc-700 bg-zinc-800 px-2 py-1 text-xs text-zinc-200"
                    >
                      {axisOptions.map((i) => (
                        <option key={i} value={i}>
                          {t('drive.gamepadAxisIndex', { index: i })}
                        </option>
                      ))}
                    </select>
                    <label className="flex items-center gap-1 text-xs text-zinc-400">
                      <input
                        type="checkbox"
                        checked={config[role].invert}
                        onChange={(e) => patchAxis(role, { invert: e.target.checked })}
                        className="accent-cyan-400"
                      />
                      {t('drive.wheelSimInvert')}
                    </label>
                  </div>
                </div>
                <div className="grid grid-cols-3 gap-2">
                  <MiniSlider
                    label={t('drive.wheelSimCenter')}
                    value={config[role].center}
                    min={-1}
                    max={1}
                    step={0.05}
                    onChange={(value) => patchAxis(role, { center: value })}
                  />
                  <MiniSlider
                    label={t('drive.wheelSimDeadzone')}
                    value={config[role].deadzone}
                    min={0}
                    max={0.3}
                    step={0.01}
                    onChange={(value) => patchAxis(role, { deadzone: value })}
                  />
                  <MiniSlider
                    label={t('drive.wheelSimMax')}
                    value={config[role].max}
                    min={0.2}
                    max={1}
                    step={0.05}
                    onChange={(value) => patchAxis(role, { max: value })}
                  />
                </div>
              </div>
            ))}

            {/* B1-B4 按钮索引捕获 */}
            <div>
              <p className="mb-1.5 text-xs uppercase tracking-wider text-zinc-500">{t('drive.wheelSimButtons')}</p>
              <div className="grid grid-cols-2 gap-1.5">
                {[0, 1, 2, 3].map((slot) => {
                  const capturing = captureSlot === slot;
                  const index = config.buttons[slot];
                  return (
                    <button
                      key={slot}
                      type="button"
                      data-testid={`wheel-sim-capture-${slot}`}
                      onClick={() => (capturing ? cancelCapture() : beginCapture(slot))}
                      className={`flex items-center justify-between gap-1 rounded border px-2 py-1.5 text-xs transition-colors ${
                        capturing
                          ? 'border-cyan-400/70 bg-cyan-500/20 text-cyan-200'
                          : 'border-zinc-700 bg-zinc-800 text-zinc-400 hover:text-zinc-200'
                      }`}
                    >
                      <span className="font-medium">B{slot + 1}</span>
                      <span className="truncate">
                        {capturing
                          ? t('drive.wheelSimCapturing')
                          : index >= 0
                            ? t('drive.gamepadAxisIndex', { index })
                            : t('drive.wheelSimUnbound')}
                      </span>
                      {capturing ? (
                        <X className="h-3.5 w-3.5 shrink-0" />
                      ) : (
                        <span className="shrink-0 text-zinc-500">{t('drive.wheelSimCapture')}</span>
                      )}
                    </button>
                  );
                })}
              </div>
              {captureSlot !== null && (
                <p className="mt-1 text-[10px] text-zinc-500">{t('drive.wheelSimCapturedHint')}</p>
              )}
            </div>

            <div className="flex gap-2 border-t border-zinc-800 pt-2">
              <button
                type="button"
                onClick={() => setWizardOpen(true)}
                data-testid="wheel-sim-calibrate"
                className="flex flex-1 items-center justify-center gap-1 rounded bg-cyan-500/15 px-2 py-1.5 text-xs text-cyan-300 hover:bg-cyan-500/25"
              >
                <Wand2 className="h-3.5 w-3.5 shrink-0" />
                <span className="whitespace-nowrap">{t('drive.gamepadCalibrate')}</span>
              </button>
              <button
                type="button"
                onClick={reset}
                className="flex items-center justify-center gap-1 rounded bg-zinc-800 px-2 py-1.5 text-xs text-zinc-400 hover:text-zinc-200"
              >
                <RotateCcw className="h-3.5 w-3.5 shrink-0" />
                {t('drive.wheelSimReset')}
              </button>
            </div>
          </div>
        )}
      </div>

      {/* 力反馈（MOZA R3 串口；设置随 wheel profile 落盘，由车端 WheelFfb Part 消费） */}
      <div className="rounded-lg border border-zinc-800">
        <button
          type="button"
          onClick={() => setFfbOpen(!ffbOpen)}
          data-testid="wheel-sim-ffb-toggle"
          className="flex w-full items-center justify-between px-3 py-2 text-xs text-zinc-400 hover:text-zinc-200"
        >
          <span className="font-medium">{t('drive.wheelSimFfb')}</span>
          {ffbOpen ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
        </button>

        {ffbOpen && (
          <div className="space-y-3 border-t border-zinc-800 px-3 pb-3 pt-3">
            <label className="flex items-center justify-between text-xs text-zinc-400">
              <span>{t('drive.wheelSimFfbEnable')}</span>
              <input
                type="checkbox"
                data-testid="wheel-sim-ffb-enabled"
                checked={config.ffb.enabled}
                onChange={(e) => patchFfb({ enabled: e.target.checked })}
                className="accent-cyan-400"
              />
            </label>

            <div className="flex items-center justify-between gap-2 text-xs text-zinc-400">
              <span>{t('drive.wheelSimFfbPort')}</span>
              <input
                type="text"
                data-testid="wheel-sim-ffb-port"
                value={config.ffb.port}
                placeholder={t('drive.wheelSimFfbPortPlaceholder')}
                onChange={(e) => patchFfb({ port: e.target.value })}
                className="w-32 rounded-md border border-zinc-700 bg-zinc-800 px-2 py-1 text-xs text-zinc-200"
              />
            </div>

            <MiniSlider
              label={t('drive.wheelSimFfbMaster')}
              value={config.ffb.gainMaster}
              min={0}
              max={2}
              step={0.05}
              onChange={(value) => patchFfb({ gainMaster: value })}
            />

            {(
              [
                ['collision', 'drive.wheelSimFfbCollision'],
                ['roadTexture', 'drive.wheelSimFfbRoad'],
              ] as const
            ).map(([key, labelKey]) => (
              <div key={key} className="space-y-1.5 rounded-md border border-zinc-800/70 p-2">
                <label className="flex items-center justify-between text-xs text-zinc-400">
                  <span>{t(labelKey)}</span>
                  <input
                    type="checkbox"
                    data-testid={`wheel-sim-ffb-${key}-enabled`}
                    checked={config.ffb.effects[key].enabled}
                    onChange={(e) => patchFfbEffect(key, { enabled: e.target.checked })}
                    className="accent-cyan-400"
                  />
                </label>
                <MiniSlider
                  label={t('drive.wheelSimFfbGain')}
                  value={config.ffb.effects[key].gain}
                  min={0}
                  max={2}
                  step={0.05}
                  onChange={(value) => patchFfbEffect(key, { gain: value })}
                />
              </div>
            ))}

            <p className="text-[10px] leading-relaxed text-zinc-500">{t('drive.wheelSimFfbHint')}</p>
          </div>
        )}
      </div>

      {/* 面板内小结：当前映射输出 */}
      <div className="space-y-1 text-xs text-zinc-500">
        <div className="flex items-center justify-between">
          <span>{t('drive.gamepadAngle')}</span>
          <span className="font-mono text-zinc-400">{wheelAngle.toFixed(2)}</span>
        </div>
        <div className="flex items-center justify-between">
          <span>{t('drive.wheelSimThrottle')}</span>
          <span className="font-mono text-zinc-400">{throttleOut.toFixed(2)}</span>
        </div>
        <div className="flex items-center justify-between">
          <span>{t('drive.wheelSimBrake')}</span>
          <span className="font-mono text-zinc-400">{brakeOut.toFixed(2)}</span>
        </div>
      </div>

      <WheelSimCalibrationWizard
        open={wizardOpen}
        connected={snapshot.connected}
        axes={snapshot.axes}
        padId={snapshot.padId}
        onClose={() => setWizardOpen(false)}
      />
    </div>
  );
};
