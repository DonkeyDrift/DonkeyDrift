import React, { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ChevronLeft, RefreshCw, X } from 'lucide-react';
import { useTranslation } from '@/i18n';
import { useWheelSimStore } from '../../store/useWheelSimStore';
import { AxisMapping, WheelAxisRole, mapPedal, mapSteering } from '../../lib/wheelSimMapping';
import { clampNumber } from '../../lib/gamepadMapping';

interface WheelSimCalibrationWizardProps {
  open: boolean;
  connected: boolean;
  axes: number[];
  padId?: string;
  onClose: () => void;
}

const TOTAL_STEPS = 6;
const STEER_DETECT_MS = 3000;
const PEDAL_DETECT_MS = 3000;
const DEADZONE_DETECT_MS = 2000;

type DetectKind = WheelAxisRole | 'deadzone';

interface DetectState {
  kind: DetectKind;
  startedAt: number;
  duration: number;
  baseline: number[];
  min: number[];
  max: number[];
}

const BUTTON_NAME_KEYS = [
  'drive.wheelSimBtnRecord',
  'drive.wheelSimBtnReset',
  'drive.wheelSimBtnMode',
  'drive.wheelSimBtnEstop',
];

const AxisBar: React.FC<{ value: number; color?: string }> = ({ value, color = '#52525b' }) => {
  const pct = Math.abs(value) * 50;
  const style: React.CSSProperties =
    value >= 0
      ? { left: '50%', width: pct + '%', background: color }
      : { right: '50%', width: pct + '%', background: color };
  return (
    <div className="relative h-2 flex-1 rounded-full bg-zinc-800 overflow-hidden">
      <div className="absolute top-0 bottom-0 left-1/2 w-px bg-zinc-600" />
      <div className="absolute top-0 bottom-0 rounded-full" style={style} />
    </div>
  );
};

/** 踏板输出条：0..1 */
const PedalBar: React.FC<{ label: string; value: number; color: string }> = ({ label, value, color }) => (
  <div className="flex items-center gap-2 text-[11px] text-zinc-500">
    <span className="w-10 shrink-0">{label}</span>
    <div className="relative h-2 flex-1 overflow-hidden rounded-full bg-zinc-800">
      <div className="absolute inset-y-0 left-0 rounded-full" style={{ width: `${Math.round(value * 100)}%`, background: color }} />
    </div>
    <span className="w-9 shrink-0 text-right font-mono text-zinc-400">{Math.round(value * 100)}%</span>
  </div>
);

/**
 * 方向盘模拟器交互式校准向导（仿 GamepadCalibrationWizard）：
 * 1) 识别转向轴  2) 确认转向方向  3) 识别油门踏板（记录中位/方向）
 * 4) 识别刹车踏板（记录中位/方向）  5) 顺序绑定 B1-B4 功能按钮  6) 摘要/死区采样/保存
 */
export const WheelSimCalibrationWizard: React.FC<WheelSimCalibrationWizardProps> = ({
  open,
  connected,
  axes,
  padId,
  onClose,
}) => {
  const { t } = useTranslation();
  // setDeadzone/beginCapture/cancelCapture 一律走 getState() 直调（见 armCapture/
  // releaseCapture/finishDetect），避免与捕获编排的 ref 状态产生双数据源
  const { config, captureSlot, patchAxis, bindPad } = useWheelSimStore();
  const [step, setStep] = useState(0);
  const [detecting, setDetecting] = useState(false);
  const [progress, setProgress] = useState(0);
  const [detectedAxis, setDetectedAxis] = useState<number | null>(null);
  const [restValue, setRestValue] = useState<number | null>(null);
  const [deadzoneResult, setDeadzoneResult] = useState<number | null>(null);
  const [btnSlot, setBtnSlot] = useState(0);
  const [skipped, setSkipped] = useState<number[]>([]);
  const detectRef = useRef<DetectState | null>(null);
  const axesRef = useRef<number[]>(axes);
  axesRef.current = axes;
  // 按钮捕获编排：armed = 正在等 slot 的绑定；sawArmed = 已观察到捕获态生效
  // （先观察到 beginCapture 生效、再观察到 captureSlot 被消费，才推进——
  // 避免进入步骤瞬间 captureSlot 尚未更新就被误判为「已消费」）
  const armedRef = useRef<number | null>(null);
  const sawArmedRef = useRef(false);
  const ownedCaptureRef = useRef(false);
  const stepRef = useRef(0);
  stepRef.current = step;

  const finishDetect = useCallback(() => {
    const state = detectRef.current;
    if (!state) return;
    detectRef.current = null;
    setDetecting(false);
    setProgress(1);

    const snapshot = useWheelSimStore.getState();
    if (state.kind === 'deadzone') {
      const bound = [
        snapshot.config.steering.axis,
        snapshot.config.throttle.axis,
        snapshot.config.brake.axis,
      ];
      let noise = 0;
      for (const idx of bound) {
        noise = Math.max(noise, Math.abs(state.min[idx] ?? 0), Math.abs(state.max[idx] ?? 0));
      }
      const dz = Math.round(clampNumber(noise + 0.03, 0.04, 0.3) * 100) / 100;
      snapshot.setDeadzone(dz);
      setDeadzoneResult(dz);
      return;
    }

    let best = -1;
    let bestRange = 0;
    for (let i = 0; i < state.baseline.length; i += 1) {
      const range = (state.max[i] ?? 0) - (state.min[i] ?? 0);
      if (range > bestRange) {
        bestRange = range;
        best = i;
      }
    }
    if (best >= 0 && bestRange > 0.25) {
      const patch: Partial<AxisMapping> = { axis: best };
      if (state.kind !== 'steering') {
        // 踏板：松开位置记为中位；按下方向自动判定（朝 -1 踩 → 反向）
        const base = state.baseline[best] ?? 0;
        patch.center = base;
        patch.invert = base - (state.min[best] ?? 0) > (state.max[best] ?? 0) - base;
        setRestValue(base);
      } else {
        setRestValue(null);
      }
      snapshot.patchAxis(state.kind, patch);
      setDetectedAxis(best);
    } else {
      setDetectedAxis(null);
      setRestValue(null);
    }
  }, []);

  const startDetect = useCallback((kind: DetectKind, duration: number) => {
    const count = Math.max(axesRef.current.length, 1);
    const baseline = Array.from({ length: count }, (_, i) => axesRef.current[i] ?? 0);
    detectRef.current = {
      kind,
      startedAt: Date.now(),
      duration,
      baseline,
      min: baseline.slice(),
      max: baseline.slice(),
    };
    setDetecting(true);
    setProgress(0);
    setDetectedAxis(null);
    setDeadzoneResult(null);
    if (kind !== 'deadzone') setRestValue(null);
  }, []);

  // 累积轴变化并在到达时长后结算识别结果
  useEffect(() => {
    const state = detectRef.current;
    if (!state) return;
    const now = Date.now();
    for (let i = 0; i < axes.length; i += 1) {
      const value = axes[i];
      state.min[i] = state.min[i] === undefined ? value : Math.min(state.min[i], value);
      state.max[i] = state.max[i] === undefined ? value : Math.max(state.max[i], value);
    }
    setProgress(Math.min(1, (now - state.startedAt) / state.duration));
    if (now - state.startedAt >= state.duration) finishDetect();
  }, [axes, finishDetect]);

  const releaseCapture = useCallback(() => {
    ownedCaptureRef.current = false;
    armedRef.current = null;
    sawArmedRef.current = false;
    useWheelSimStore.getState().cancelCapture();
  }, []);

  const armCapture = useCallback((slot: number) => {
    const store = useWheelSimStore.getState();
    armedRef.current = slot;
    sawArmedRef.current = false;
    if (slot <= 3) {
      ownedCaptureRef.current = true;
      setBtnSlot(slot);
      store.beginCapture(slot);
    } else {
      ownedCaptureRef.current = false;
      setBtnSlot(4);
      store.cancelCapture();
    }
  }, []);

  // 按钮捕获：观察到捕获态生效后再被消费（绑定完成）→ 自动推进到下一个按钮
  useEffect(() => {
    if (!open || step !== 4) return;
    const slot = armedRef.current;
    if (slot === null || slot > 3) return;
    if (captureSlot === slot) {
      sawArmedRef.current = true;
      return;
    }
    if (captureSlot === null && sawArmedRef.current && armedRef.current === slot) {
      sawArmedRef.current = false;
      armedRef.current = null;
      armCapture(slot + 1);
    }
  }, [captureSlot, open, step, armCapture]);

  // 打开时重置并自动识别转向轴；关闭时仅回收本向导发起的按钮捕获
  useEffect(() => {
    if (!open) {
      detectRef.current = null;
      setDetecting(false);
      if (ownedCaptureRef.current) releaseCapture();
      return;
    }
    if (!connected) return;
    setStep(0);
    setDetectedAxis(null);
    setDeadzoneResult(null);
    setRestValue(null);
    setBtnSlot(0);
    setSkipped([]);
    // 守卫步骤：300ms 内用户已翻页时不再自动开始，避免覆盖后续步骤的识别状态
    const timer = window.setTimeout(() => {
      if (stepRef.current === 0) startDetect('steering', STEER_DETECT_MS);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [open, connected, startDetect, releaseCapture]);

  if (!open) return null;

  const steerPreview = mapSteering(axes[config.steering.axis], config.steering);
  const throttlePreview = mapPedal(axes[config.throttle.axis], config.throttle);
  const brakePreview = mapPedal(axes[config.brake.axis], config.brake);
  const axisCount = Math.max(axes.length, 1);

  const goTo = (next: number) => {
    if (step === 4 && next !== 4) releaseCapture();
    // 离开步骤即放弃该步骤未完成的识别，避免 spinner 状态带进后续步骤
    detectRef.current = null;
    setDetecting(false);
    setStep(next);
    setDetectedAxis(null);
    setDeadzoneResult(null);
    setRestValue(null);
    if (next === 2) startDetect('throttle', PEDAL_DETECT_MS);
    if (next === 3) startDetect('brake', PEDAL_DETECT_MS);
    if (next === 4) armCapture(0);
  };

  const handleSkipButton = () => {
    // 跳过 = 该功能不绑定按钮（解绑），与「无需绑定的可跳过」语义一致
    setSkipped((prev) => (prev.includes(btnSlot) ? prev : [...prev, btnSlot]));
    useWheelSimStore.getState().setButton(btnSlot, -1);
    armCapture(btnSlot + 1);
  };

  const handleSave = () => {
    if (ownedCaptureRef.current) releaseCapture();
    if (padId) bindPad(padId);
    onClose();
  };

  const axisList = (
    <div className="mt-3 space-y-1.5">
      {Array.from({ length: axisCount }, (_, i) => {
        const value = axes[i] ?? 0;
        const active = i === detectedAxis;
        return (
          <div key={i} className="flex items-center gap-2 text-[10px] text-zinc-500">
            <span className={'w-10 shrink-0 ' + (active ? 'text-cyan-400' : '')}>
              {t('drive.gamepadAxisIndex', { index: i })}
            </span>
            <AxisBar value={value} color={active ? '#22d3ee' : '#52525b'} />
            <span className="w-10 shrink-0 text-right font-mono">{value.toFixed(2)}</span>
          </div>
        );
      })}
    </div>
  );

  const progressBar = (
    <div className="mt-3">
      <div className="h-1.5 w-full overflow-hidden rounded-full bg-zinc-800">
        <div className="h-full rounded-full bg-cyan-500 transition-[width] duration-100" style={{ width: progress * 100 + '%' }} />
      </div>
      <p className="mt-1.5 text-[11px] text-cyan-300">{t('drive.gpWizDetecting')}</p>
    </div>
  );

  const detectButton = (kind: DetectKind, duration: number, labelKey: string) => (
    <button
      type="button"
      onClick={() => startDetect(kind, duration)}
      className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-3 py-1.5 text-[11px] text-cyan-300 hover:bg-cyan-500/20"
    >
      <RefreshCw className="h-3.5 w-3.5" />
      {t(labelKey)}
    </button>
  );

  const pedalStepBody = (kind: 'throttle' | 'brake', hintKey: string, detectLabelKey: string, preview: number, color: string) => (
    <div>
      <p className="text-[12px] text-zinc-400">{t(hintKey)}</p>
      {axisList}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {detecting ? progressBar : detectedAxis !== null ? (
          <span className="text-[11px] text-emerald-400">{t('drive.gpWizDetected', { index: detectedAxis })}</span>
        ) : (
          detectButton(kind, PEDAL_DETECT_MS, detectLabelKey)
        )}
      </div>
      {restValue !== null && (
        <p className="mt-2 text-[11px] text-emerald-400">{t('drive.wheelWizRestSet', { value: restValue.toFixed(2) })}</p>
      )}
      <div className="mt-3">
        <PedalBar
          label={kind === 'throttle' ? t('drive.wheelSimThrottle') : t('drive.wheelSimBrake')}
          value={preview}
          color={color}
        />
      </div>
    </div>
  );

  const stepBody = () => {
    if (!connected && step < 5) {
      return <p className="text-[12px] text-amber-400">{t('drive.wheelSimNotDetected')}</p>;
    }
    if (step === 0) {
      return (
        <div>
          <p className="text-[12px] text-zinc-400">{t('drive.wheelWizStepSteerHint')}</p>
          {axisList}
          {detecting ? progressBar : detectedAxis !== null ? (
            <p className="mt-3 text-[11px] text-emerald-400">{t('drive.gpWizDetected', { index: detectedAxis })}</p>
          ) : (
            <div className="mt-3">{detectButton('steering', STEER_DETECT_MS, 'drive.gpWizDetectSteer')}</div>
          )}
        </div>
      );
    }
    if (step === 1) {
      return (
        <div>
          <p className="text-[12px] text-zinc-400">{t('drive.gpWizStepDirHint')}</p>
          <div className="mt-3 flex items-center gap-2 text-[11px] text-zinc-500">
            <span className="w-10 shrink-0">{t('drive.gamepadAngle')}</span>
            <AxisBar value={steerPreview} color="#22d3ee" />
            <span className="w-12 shrink-0 text-right font-mono">{steerPreview.toFixed(2)}</span>
          </div>
          <button
            type="button"
            onClick={() => patchAxis('steering', { invert: !config.steering.invert })}
            className="mt-3 rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-[11px] text-zinc-300 hover:bg-zinc-700"
          >
            {config.steering.invert ? t('drive.gpWizInverted') : t('drive.gpWizNormal')} · {t('drive.gpWizDirectionFlip')}
          </button>
        </div>
      );
    }
    if (step === 2) {
      return pedalStepBody('throttle', 'drive.wheelWizStepThrottleHint', 'drive.wheelWizDetectThrottle', throttlePreview, '#34d399');
    }
    if (step === 3) {
      return pedalStepBody('brake', 'drive.wheelWizStepBrakeHint', 'drive.wheelWizDetectBrake', brakePreview, '#f87171');
    }
    if (step === 4) {
      return (
        <div>
          <p className="text-[12px] text-zinc-400">{t('drive.wheelWizStepButtonsHint')}</p>
          <div className="mt-3 space-y-1.5">
            {[0, 1, 2, 3].map((slot) => {
              const index = config.buttons[slot];
              const active = slot === btnSlot && btnSlot <= 3;
              return (
                <div
                  key={slot}
                  className={`flex items-center justify-between rounded-lg border px-2.5 py-1.5 text-[12px] ${
                    active ? 'border-cyan-500/50 bg-cyan-500/10' : 'border-zinc-800'
                  }`}
                  data-testid={`wheel-wiz-button-row-${slot}`}
                >
                  <span className={active ? 'text-cyan-300' : 'text-zinc-400'}>
                    B{slot + 1} · {t(BUTTON_NAME_KEYS[slot])}
                  </span>
                  <span className="font-mono text-[11px] text-zinc-500">
                    {index >= 0
                      ? t('drive.wheelWizBtnBound', { index })
                      : skipped.includes(slot)
                        ? t('drive.wheelWizBtnSkipped')
                        : t('drive.wheelSimUnbound')}
                  </span>
                </div>
              );
            })}
          </div>
          {btnSlot <= 3 ? (
            <div className="mt-3">
              <p className="animate-pulse text-[11px] text-cyan-300 motion-reduce:animate-none" data-testid="wheel-wiz-waiting">
                {t('drive.wheelWizPressFor', { name: t(BUTTON_NAME_KEYS[btnSlot]) })}
              </p>
              <button
                type="button"
                onClick={handleSkipButton}
                data-testid="wheel-wiz-skip-button"
                className="mt-2 rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-[11px] text-zinc-300 hover:bg-zinc-700"
              >
                {t('drive.gpWizSkip')}
              </button>
            </div>
          ) : (
            <p className="mt-3 text-[11px] text-emerald-400">{t('drive.wheelWizStepButtonsTitle')}</p>
          )}
        </div>
      );
    }
    const row = (label: string, value: React.ReactNode) => (
      <div className="flex items-center justify-between border-b border-zinc-800 py-1.5 text-[12px] last:border-0">
        <span className="text-zinc-500">{label}</span>
        <span className="font-mono text-zinc-300">{value}</span>
      </div>
    );
    return (
      <div>
        <p className="text-[12px] text-zinc-400">{t('drive.wheelWizStepDoneHint')}</p>
        <div className="mt-3 rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-1">
          {row(
            t('drive.gpWizSummarySteering'),
            t('drive.gamepadAxisIndex', { index: config.steering.axis }) +
              ' · ' +
              (config.steering.invert ? t('drive.gpWizInverted') : t('drive.gpWizNormal')),
          )}
          {row(
            t('drive.gpWizSummaryThrottle'),
            t('drive.gamepadAxisIndex', { index: config.throttle.axis }) +
              ' · ' +
              t('drive.wheelWizRestSet', { value: config.throttle.center.toFixed(2) }),
          )}
          {row(
            t('drive.wheelWizSummaryBrake'),
            t('drive.gamepadAxisIndex', { index: config.brake.axis }) +
              ' · ' +
              t('drive.wheelWizRestSet', { value: config.brake.center.toFixed(2) }),
          )}
          {row(
            t('drive.wheelWizSummaryButtons'),
            config.buttons.map((v) => (v >= 0 ? String(v) : '—')).join(' / '),
          )}
          {row(t('drive.gpWizSummaryDeadzone'), config.steering.deadzone.toFixed(2))}
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {!detecting && (
            <button
              type="button"
              onClick={() => startDetect('deadzone', DEADZONE_DETECT_MS)}
              className="rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-[11px] text-zinc-300 hover:bg-zinc-700"
            >
              {t('drive.gpWizDetectDeadzone')}
            </button>
          )}
          {detecting && progressBar}
          {deadzoneResult !== null && (
            <p className="text-[11px] text-emerald-400">{t('drive.gpWizDeadzoneSet', { value: deadzoneResult.toFixed(2) })}</p>
          )}
          <button
            type="button"
            onClick={() => goTo(0)}
            className="rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-[11px] text-zinc-300 hover:bg-zinc-700"
          >
            {t('drive.gpWizRecalibrate')}
          </button>
        </div>
      </div>
    );
  };

  return createPortal(
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/60 p-4" role="dialog" aria-modal="true" data-testid="wheel-calibration-wizard">
      <div className="w-full max-w-md rounded-xl border border-zinc-700 bg-zinc-900 p-4 shadow-2xl">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-sm font-medium text-zinc-200">
            {t('drive.wheelWizTitle')}
            <span className="text-[11px] font-normal text-zinc-500">{t('drive.gpWizStep', { current: step + 1, total: TOTAL_STEPS })}</span>
          </div>
          <button type="button" onClick={onClose} aria-label={t('drive.gpWizClose')} className="rounded p-1 text-zinc-500 hover:bg-zinc-800 hover:text-zinc-200">
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="mt-3 flex gap-1.5">
          {Array.from({ length: TOTAL_STEPS }, (_, i) => (
            <span key={i} className={'h-1 flex-1 rounded-full ' + (i <= step ? 'bg-cyan-500' : 'bg-zinc-700')} />
          ))}
        </div>
        <div className="mt-4">
          <h4 className="mb-1 text-[13px] font-medium text-zinc-200">
            {[
              t('drive.gpWizStepSteerTitle'),
              t('drive.gpWizStepDirTitle'),
              t('drive.wheelWizStepThrottleTitle'),
              t('drive.wheelWizStepBrakeTitle'),
              t('drive.wheelWizStepButtonsTitle'),
              t('drive.gpWizStepDoneTitle'),
            ][step]}
          </h4>
          {stepBody()}
        </div>
        <div className="mt-5 flex items-center justify-between gap-2">
          <button type="button" onClick={onClose} className="rounded-lg px-3 py-1.5 text-[11px] text-zinc-500 hover:text-zinc-300">
            {t('drive.gpWizSkip')}
          </button>
          <div className="flex items-center gap-2">
            {step > 0 && (
              <button type="button" onClick={() => goTo(step - 1)} className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-[11px] text-zinc-300 hover:bg-zinc-700">
                <ChevronLeft className="h-3.5 w-3.5" />
                {t('drive.gpWizPrev')}
              </button>
            )}
            {step < TOTAL_STEPS - 1 ? (
              <button type="button" onClick={() => goTo(step + 1)} className="rounded-lg border border-cyan-500/50 bg-cyan-500/15 px-3 py-1.5 text-[11px] text-cyan-300 hover:bg-cyan-500/25">
                {t('drive.gpWizNext')}
              </button>
            ) : (
              <button type="button" onClick={handleSave} className="rounded-lg border border-cyan-500/50 bg-cyan-500/15 px-3 py-1.5 text-[11px] text-cyan-300 hover:bg-cyan-500/25">
                {t('drive.gpWizSave')}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>,
    document.body,
  );
};
