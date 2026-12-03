import React, { useEffect, useRef, useState, useCallback } from 'react';
import { VideoStream } from '../components/drive/VideoStream';
import { TelemetryChart, TelemetryLegend, CURVES } from '../components/drive/TelemetryChart';
import { VirtualJoystick } from '../components/drive/VirtualJoystick';
import { ControlBars } from '../components/drive/ControlBars';
import { VerticalThrottleBar } from '../components/drive/VerticalThrottleBar';
import { DriveModeSelector, DriveMode, driveModeToRcMode, rcModeToDriveMode } from '../components/drive/DriveModeSelector';
import { useDriveWebsocket, type WebRtcSignal, type Telemetry } from '../hooks/useDriveWebsocket';
import { useDriveControlLoop } from '../hooks/useDriveControlLoop';
import { useKeyboardDrive } from '../hooks/useKeyboardDrive';
import { useDriveHotkeys } from '../hooks/useDriveHotkeys';
import { ProgrammableButtons } from '../components/drive/ProgrammableButtons';
import { ParameterPanel } from '../components/drive/ParameterPanel';
import { InputSourceSelector, InputSource } from '../components/drive/InputSourceSelector';
import { GamepadConfigPanel } from '../components/drive/GamepadConfigPanel';
import { WheelSimPanel } from '../components/drive/WheelSimPanel';
import { ModelSelector } from '../components/drive/ModelSelector';
import { SimCollectCard } from '../components/drive/SimCollectCard';
import { DriftCard } from '../components/drive/DriftCard';
import { DriveTargetCard, type DriveTarget } from '../components/drive/DriveTargetCard';
import { GamepadBridgeCard } from '../components/drive/GamepadBridgeCard';
import { useDriveStore } from '../store/useDriveStore';
import { useGamepadStore } from '../store/useGamepadStore';
import { useWheelSimStore } from '../store/useWheelSimStore';
import { useStore } from '../store/useStore';
import { useTelemetryStore } from '../store/useTelemetryStore';
import { createDriveClientId, listModels, loadModelToCar, getApiErrorMessage } from '../services/api';
import { sendResetCar } from '../services/apiDrive';
import { useGamepadDrive } from '../hooks/useGamepadDrive';
import { useWheelSimDrive } from '../hooks/useWheelSimDrive';
import { useWheelProfileSync } from '../hooks/useWheelProfileSync';
import { useGyroDrive } from '../hooks/useGyroDrive';
import { useElementWidth, useElementHeight } from '../hooks/useElementWidth';
import { useTranslation } from '@/i18n';
import { cn } from '../lib/utils';
import { freshControl } from '../lib/inputFreshness';
import { slotOfButton } from '../lib/wheelSimMapping';
import { AlertTriangle, Circle, ChevronLeft, ChevronRight, Info, Joystick, Loader2, Lock, Maximize2, Minimize2, RotateCcw, WifiOff } from 'lucide-react';
import { SectionCardTitle } from '../components/ui/SectionCardTitle';

type DrivePageProps = {
  /** 该 section 是否在视口内：滚走后停用全局快捷键/键盘驾驶，避免误触（#178） */
  active?: boolean;
};

// ESP32 手柄输入源：rc 遥测断流判定阈值。车端正常按 100Hz 上行 rc 通道，
// 超过该间隔未收到数据（车离线/固件未上行）时输出 0，不沿用旧油门（#371）。
const ESP32_RC_STALE_MS = 500;

// 右侧摇杆抽屉「右缘常驻 + 连续缩放」布局（docs/issues/008）：窄屏不再折叠到视频下方。
// 抽屉（面板 + 把手）以 transform-origin:top right 随所在行宽连续缩放，负 margin-left 把
// 缩放省下的占位还给视频列；视频列保不住 DOCK_MIN_VIDEO_W 时切「悬浮模式」——
// 抽屉绝对定位吸附右缘、面板降为 DOCK_OVERLAY_OPACITY 半透明浮层浮于视频之上。
const DOCK_PANEL_W = 384; // 与面板 w-96（24rem）一致
const DOCK_CLUSTER_W = DOCK_PANEL_W + 8 + 30; // 设计基准：面板 + 簇内 gap-2 + 把手（zh 竖排）
const DOCK_MIN_SCALE = 0.62;
const DOCK_MIN_VIDEO_W = 320;
const DOCK_OVERLAY_OPACITY = 0.4; // 悬浮模式面板整体不透明度（设计方案确认值）

// 遥测曲线单图布局：视频列实测宽度低于该值时曲线叠加回画面上（宽屏默认下置面板）。
// 取值与 VideoStream 显示尺寸上限（DRIVE_VIDEO_MAX_WIDTH_PX=640）对齐——视频已到最大
// 钳制宽度仍放不下下置面板的列宽以下，叠加比下置更省竖向空间；全屏恒为叠加。
const CURVE_OVERLAY_MAX_W = 640;

export const DrivePage = React.memo(function DrivePage({ active = true }: DrivePageProps) {
  const { t, lang } = useTranslation();
  const [webRtcSignal, setWebRtcSignal] = useState<WebRtcSignal | null>(null);
  const clientIdRef = useRef(createDriveClientId());
  // 100Hz 遥测走旁路 feed，不落本组件 state（#135 第八轮）：只把 rc_mode/rc_park
  // 这类低频字段在“值变化”时落一次 state，供驾驶模式跟随与 Park 锁定徽标使用。
  const lastRcModeRef = useRef<number | null>(null);
  const lastRcParkRef = useRef<number | null>(null);
  // ESP32 手柄输入源：缓存遥测 rc_steering/rc_throttle 最新值与到达时刻（断流安全判断用）
  const esp32Ref = useRef({ angle: 0, throttle: 0, updatedAt: 0 });
  // handleTelemetry/getCurrentControl 是稳定回调（不随输入源重建、避免 ws 重连），经 ref 读当前输入源
  const inputSourceRef = useRef<InputSource>('joystick');
  const [rcMode, setRcMode] = useState<number | null>(null);
  const [rcPark, setRcPark] = useState<number | null>(null);
  const [simConnected, setSimConnected] = useState(true);
  // 驾驶目标派生用的一次性标记：见过 sim_connected 遥测 → 模拟器；见过 rc_mode → 真车。
  // 用 ref 守门、只在 false→true 时 setState，避免 100Hz 遥测引发高频重渲染。
  const seenSimTelemetryRef = useRef(false);
  const seenRcTelemetryRef = useRef(false);
  const [seenSimTelemetry, setSeenSimTelemetry] = useState(false);
  const [seenRcTelemetry, setSeenRcTelemetry] = useState(false);
  // 手动选择的驾驶目标（DriveTargetCard 保存成功后设置，优先于遥测/配置派生）
  const [manualTarget, setManualTarget] = useState<'car' | 'sim' | null>(null);

  const handleTelemetry = useCallback((t: Telemetry) => {
    useTelemetryStore.getState().push(t);
    // ESP32 手柄输入源：缓存车端上行的 rc 通道最新值（值域 -1..1，固件 T 帧）
    if (typeof t.rc_steering === 'number' || typeof t.rc_throttle === 'number') {
      esp32Ref.current = {
        angle: typeof t.rc_steering === 'number' ? t.rc_steering : 0,
        throttle: typeof t.rc_throttle === 'number' ? t.rc_throttle : 0,
        updatedAt: Date.now(),
      };
    }
    if (typeof t.rc_mode === 'number' && t.rc_mode !== lastRcModeRef.current) {
      lastRcModeRef.current = t.rc_mode;
      setRcMode(t.rc_mode);
    }
    // 一次性标记：含 rc_mode 字段即真车遥测（仅首次落 state）
    if (typeof t.rc_mode === 'number' && !seenRcTelemetryRef.current) {
      seenRcTelemetryRef.current = true;
      setSeenRcTelemetry(true);
    }
    if (typeof t.rc_park === 'number' && t.rc_park !== lastRcParkRef.current) {
      lastRcParkRef.current = t.rc_park;
      setRcPark(t.rc_park);
    }
    if (typeof t.sim_connected === 'boolean') {
      setSimConnected(t.sim_connected);
      // 一次性标记：含 sim_connected 字段即模拟器遥测（仅首次落 state）
      if (!seenSimTelemetryRef.current) {
        seenSimTelemetryRef.current = true;
        setSeenSimTelemetry(true);
      }
    }
  }, []);

  // 另一页面正在驾驶（后端多客户端仲裁拒绝本页控制）时显示提示，
  // 4s 无新拒绝自动消失；本页一旦发送非零控制抢占成功，拒绝即停。
  const [driverConflict, setDriverConflict] = useState(false);
  const driverConflictTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const handleControlRejected = useCallback((reason: string) => {
    if (reason !== 'not_driver') return;
    setDriverConflict(true);
    if (driverConflictTimerRef.current) clearTimeout(driverConflictTimerRef.current);
    driverConflictTimerRef.current = setTimeout(() => setDriverConflict(false), 4000);
  }, []);
  useEffect(() => () => {
    if (driverConflictTimerRef.current) clearTimeout(driverConflictTimerRef.current);
  }, []);

  const { connected, carState, send } = useDriveWebsocket({
    enabled: active,
    onWebRtcSignal: setWebRtcSignal,
    onTelemetry: handleTelemetry,
    onControlRejected: handleControlRejected,
    clientId: clientIdRef.current,
  });

  // 输入合并：摇杆 + 键盘，后发生效；updatedAt 供 mux 新鲜度检查（#508）
  const joystickRef = useRef({ angle: 0, throttle: 0, updatedAt: 0 });
  const keyboardRef = useRef({ angle: 0, throttle: 0, updatedAt: 0 });
  const lastInputType = useRef<'joystick' | 'keyboard' | 'gamepad' | 'gyro' | 'wheel-sim'>('joystick');

  const [angle, setAngle] = useState(0);
  const [throttle, setThrottle] = useState(0);
  const [mode, setMode] = useState<DriveMode>('user');
  const [recording, setRecording] = useState(false);
  const [recordStartTime, setRecordStartTime] = useState<number | null>(null);
  const [recordDuration, setRecordDuration] = useState(0);
  const [recordingLock, setRecordingLock] = useState(false);
  const recordingLockRef = useRef(false);
  // 模拟器复位按钮：800ms 防连点锁 + 结果提示（4s 自动消失）
  const [resetCarLock, setResetCarLock] = useState(false);
  const resetCarLockRef = useRef(false);
  const [resetNotice, setResetNotice] = useState<string | null>(null);
  const resetNoticeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [currentModel, setCurrentModel] = useState<string>('');
  const [modelLoading, setModelLoading] = useState(false);
  const [modelNotice, setModelNotice] = useState<string | null>(null);
  const [models, setModels] = useState<string[]>([]);
  const [modelsLoading, setModelsLoading] = useState(false);
  const [inputSource, setInputSource] = useState<InputSource>('joystick');
  useEffect(() => {
    inputSourceRef.current = inputSource;
  }, [inputSource]);
  // 急停锁存（方向盘模拟器 B4）：锁存期间油门强制归零 + 刹车踩满。
  // ref 为控制回路真值、state 供 UI 徽标；切走 wheel-sim 输入源即解除。
  const [estop, setEstop] = useState(false);
  const estopRef = useRef(false);
  useEffect(() => {
    if (inputSource !== 'wheel-sim' && estopRef.current) {
      estopRef.current = false;
      setEstop(false);
    }
  }, [inputSource]);
  const [dockPanel, setDockPanel] = useState<'joystick' | 'sim' | null>(null);
  const joystickOpen = dockPanel === 'joystick';
  const simCollectOpen = dockPanel === 'sim';
  // 摇杆抽屉布局：观测「视频 + 抽屉」行的实际宽度，驱动连续缩放与悬浮模式（docs/issues/008）。
  // 注意 main 用的是 Tailwind container（640/768/1024/1280 断点量化），行宽非连续变化属预期。
  const [dockRowRef, dockRowW] = useElementWidth<HTMLDivElement>();
  // 抽屉自然宽随语言（把手横/竖排）与展开态变化：实测值用于对齐（负 margin）与悬浮阈值；
  // 缩放分母用设计常量，保证缩放手感不随语言抖动
  const [dockAsideRef, dockAsideW] = useElementWidth<HTMLElement>(DOCK_CLUSTER_W);
  // 缩放分支内视频列恒剩 348px（320 底线 + 12 gap + 16 余量）
  const dockScale = Math.min(1, Math.max(DOCK_MIN_SCALE, (dockRowW - 360) / DOCK_CLUSTER_W));
  // 悬浮阈值按「展开态等效宽」判定（收起时 = 把手 + 面板 + gap，恰与展开自然宽相等），
  // 保证收起/展开切换时模式不跳变
  const dockOpenW = dockPanel !== null ? dockAsideW : dockAsideW + DOCK_PANEL_W + 8;
  const dockOverlay = dockRowW < DOCK_MIN_VIDEO_W + 12 + DOCK_MIN_SCALE * dockOpenW;
  // 悬浮模式下面板顶对齐视频顶：实测工具栏高度让过（工具栏 mb-4 = 16px 间距）
  const [driveToolbarRef, driveToolbarH] = useElementHeight<HTMLDivElement>();
  const [fullscreen, setFullscreen] = useState(false);
  // 视频容器：ref 供原生全屏用，实测宽度驱动曲线下置/叠加布局切换（与 dockOverlay 同模式，
  // 不依赖 window.innerWidth，规避页面留白/滚动条偏差）
  const [videoContainerRef, videoContainerW] = useElementWidth<HTMLDivElement>();
  // 曲线显隐（合并单图后统一一套，不再分转向/油门两组）：默认核心驾驶信号，
  // 陀螺仪/加速度 6 条默认关、由图例勾选开启，避免单图 12 条线过密
  const [curveVisibleKeys, setCurveVisibleKeys] = useState<Set<string>>(
    () => new Set(CURVES.filter((c) => c.defaultOn).map((c) => c.key as string)),
  );
  const gamepadRef = useRef({ angle: 0, throttle: 0, updatedAt: 0 });
  const gyroRef = useRef({ angle: 0, throttle: 0, updatedAt: 0 });
  const wheelRef = useRef({ angle: 0, throttle: 0, brake: 0, updatedAt: 0 });

  const toggleCurve = useCallback((key: string) => {
    setCurveVisibleKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) {
        next.delete(key);
      } else {
        next.add(key);
      }
      return next;
    });
  }, []);

  // 全选/全不选：把全部曲线一次性设为显示或隐藏
  const setCurveAll = useCallback((select: boolean) => {
    setCurveVisibleKeys(select ? new Set(CURVES.map((c) => c.key as string)) : new Set());
  }, []);

  // 曲线布局模式：默认下置面板；视频列实测宽不足 CURVE_OVERLAY_MAX_W 或全屏时叠加到画面上
  const curveOverlay = fullscreen || videoContainerW < CURVE_OVERLAY_MAX_W;

  const toggleFullscreen = useCallback(() => {
    const el = videoContainerRef.current;
    if (!el) return;
    if (document.fullscreenElement === el) {
      void document.exitFullscreen();
    } else {
      void el.requestFullscreen();
    }
  }, []);

  // 原生全屏状态随浏览器 fullscreenchange 同步（含 ESC 退出），驱动图标与曲线高度。
  useEffect(() => {
    const onChange = () => setFullscreen(document.fullscreenElement === videoContainerRef.current);
    document.addEventListener('fullscreenchange', onChange);
    return () => document.removeEventListener('fullscreenchange', onChange);
  }, []);

  const { params, loadFromServer } = useDriveStore();
  const { config, configPath } = useStore();

  // 页面加载时从服务端拉取参数
  useEffect(() => {
    loadFromServer();
  }, [loadFromServer]);

  // 从 Trainer 加载已训练模型列表
  useEffect(() => {
    if (!configPath) return;
    setModelsLoading(true);
    listModels(configPath)
      .then((data) => {
        const items = (data.models || []) as { name: string }[];
        setModels(items.map((m) => m.name));
      })
      .catch(() => {
        setModels([]);
      })
      .finally(() => {
        setModelsLoading(false);
      });
  }, [configPath]);

  useKeyboardDrive({
    enabled: active && inputSource === 'keyboard',
    params,
    onChange: (a, t) => {
      keyboardRef.current = { angle: a, throttle: t, updatedAt: Date.now() };
      lastInputType.current = 'keyboard';
    },
  });

  const { config: gamepadConfig } = useGamepadStore();
  const {
    connected: gamepadConnected,
    padId: gamepadPadId,
    mapping: gamepadMapping,
    axes: gamepadAxes,
  } = useGamepadDrive({
    enabled: active && inputSource === 'gamepad',
    // 抽屉打开时也要轴快照：手柄设置面板/校准向导需要实时轴值
    monitor: active && joystickOpen,
    config: gamepadConfig,
    onChange: (a, t) => {
      gamepadRef.current = { angle: a, throttle: t, updatedAt: Date.now() };
      lastInputType.current = 'gamepad';
    },
  });

  const { permissionState, requestPermission } = useGyroDrive({
    enabled: active && inputSource === 'gyro',
    onChange: (a, t) => {
      gyroRef.current = { angle: a, throttle: t, updatedAt: Date.now() };
      lastInputType.current = 'gyro';
    },
  });

  // 切换到陀螺仪时自动请求权限
  useEffect(() => {
    if (inputSource === 'gyro' && permissionState === 'prompt') {
      requestPermission();
    }
  }, [inputSource, permissionState, requestPermission]);

  const getCurrentControl = useCallback(() => {
    const now = Date.now();
    let c: { angle: number; throttle: number; brake: number };
    // ESP32 手柄：选中即由车端 rc 通道唯一驱动（不与其它输入合并），
    // 透传回控制/录制链路；遥测断流超 ESP32_RC_STALE_MS 时输出 0，不沿用旧油门。
    if (inputSourceRef.current === 'esp32') {
      c = freshControl(esp32Ref.current, now, ESP32_RC_STALE_MS);
    } else {
      // 本地输入源与 esp32 源同款新鲜度检查（#508）：输入 hook 停摆（section
      // 滚出视口后停表 #178）、手柄断连、键盘 blur 后 ref 冻结，超过
      // LOCAL_INPUT_STALE_MS 未更新即输出 0，不沿用冻结的旧油门/转向。
      const ref =
        lastInputType.current === 'keyboard' ? keyboardRef :
        lastInputType.current === 'gamepad' ? gamepadRef :
        lastInputType.current === 'wheel-sim' ? wheelRef :
        lastInputType.current === 'gyro' ? gyroRef : joystickRef;
      c = freshControl(ref.current, now);
    }
    // 急停锁存（B4）：覆盖在任何输入之上——油门强制归零、踏板刹车抑制，
    // estop 标志随帧下发（车端置 brake=1 用模拟器 hand brake 刹停保持，
    // 真车无独立刹车通道则仅切断动力，见 ThrottleBrakeMerge）。
    const stopped = estopRef.current;
    return {
      angle: c.angle,
      throttle: stopped ? 0 : c.throttle,
      brake: stopped ? 0 : c.brake,
      estop: stopped,
      drive_mode: mode,
    };
  }, [mode]);

  // 摇杆输入回调：稳定引用（读 ref、无闭包依赖），避免 20Hz 重渲染时把
  // VirtualJoystick 的 memo/比较打穿
  const handleJoystickChange = useCallback((a: number, t: number) => {
    joystickRef.current = { angle: a, throttle: t, updatedAt: Date.now() };
    lastInputType.current = 'joystick';
  }, []);

  // 控制循环：60Hz 持续发送完整控制状态，避免视频链路影响控制输出。
  useDriveControlLoop({
    connected,
    send,
    getControl: getCurrentControl,
  });

  // wheel profile 服务端同步（校准/FFB 设置落 <car>/wheel_profile.json）
  useWheelProfileSync();

  // UI 显示无需驱动控制发送，按较低频率同步即可；section 滚走后停表（#178）。
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => {
      const control = getCurrentControl();
      setAngle(control.angle);
      setThrottle(control.throttle);
    }, 50);
    return () => clearInterval(timer);
  }, [getCurrentControl, active]);

  // 录制时长计时器
  useEffect(() => {
    let timer: ReturnType<typeof setInterval> | null = null;
    if (recording && recordStartTime) {
      timer = setInterval(() => {
        setRecordDuration(Math.floor((Date.now() - recordStartTime) / 1000));
      }, 1000);
    } else {
      setRecordDuration(0);
    }
    return () => {
      if (timer) clearInterval(timer);
    };
  }, [recording, recordStartTime]);

  // 同步车端模式
  useEffect(() => {
    setMode(carState.driveMode as DriveMode);
    setRecording(carState.recording);
    if (carState.recording && !recordStartTime) {
      setRecordStartTime(Date.now());
    }
    if (!carState.recording) {
      setRecordStartTime(null);
    }
  }, [carState.driveMode, carState.recording, recordStartTime]);

  // 车端真实模式（ESP32 rc_mode）变化时，选择器跟随（遥控器/DC 端切换）。
  // 仅接受 0/1/2；无遥测时由上面的 carState.driveMode 兜底。
  useEffect(() => {
    if (rcMode === 0 || rcMode === 1 || rcMode === 2) {
      setMode(rcModeToDriveMode(rcMode));
    }
  }, [rcMode]);

  const handleModeChange = useCallback((newMode: DriveMode) => {
    setMode(newMode);
    send({ drive_mode: newMode, car_mode: driveModeToRcMode(newMode) });
  }, [send]);

  const handleModelChange = useCallback((modelName: string) => {
    setCurrentModel(modelName);
    setModelNotice(null);
    // 「无模型」仅清空页面选择，不请求车端（车端暂无卸载通道）。
    if (!modelName || !configPath) return;
    // 选模型 = 请求车端运行期热加载（issue #003），无需重启车端进程。
    const modelPath = `./models/${modelName}`;
    setModelLoading(true);
    loadModelToCar(modelPath, configPath)
      .then((res) => {
        if (res?.success && !res?.restart_required) {
          setModelNotice(t('drive.modelLoaded'));
        } else if (res?.restart_required) {
          setModelNotice(t('drive.modelRestartRequired'));
        } else {
          setModelNotice(res?.message || t('drive.modelLoadFailed'));
        }
      })
      .catch((err) => {
        setModelNotice(`${t('drive.modelLoadFailed')}: ${getApiErrorMessage(err)}`);
      })
      .finally(() => setModelLoading(false));
  }, [configPath, t]);

  const cycleMode = useCallback(() => {
    const modes: DriveMode[] = ['user', 'local_angle', 'local'];
    const idx = modes.indexOf(mode);
    handleModeChange(modes[(idx + 1) % modes.length]);
  }, [handleModeChange, mode]);

  const toggleRecording = useCallback(() => {
    if (recordingLockRef.current) return;
    recordingLockRef.current = true;
    setRecordingLock(true);
    window.setTimeout(() => {
      recordingLockRef.current = false;
      setRecordingLock(false);
    }, 800);

    const next = !recording;
    setRecording(next);
    send({ recording: next });
    if (next) {
      setRecordStartTime(Date.now());
    } else {
      setRecordStartTime(null);
    }
  }, [recording, send]);

  // 就近复位模拟器小车：后端转发 reset_car 给车端，dgym 发 reset_to_nearest。
  // 旧版模拟器会静默忽略该消息；失败（车端离线等）在按钮下方提示。
  const handleResetCar = useCallback(() => {
    if (resetCarLockRef.current) return;
    resetCarLockRef.current = true;
    setResetCarLock(true);
    window.setTimeout(() => {
      resetCarLockRef.current = false;
      setResetCarLock(false);
    }, 800);

    sendResetCar()
      .then(() => setResetNotice(t('drive.resetCar')))
      .catch((err) => {
        setResetNotice(`${t('drive.resetCarFailed')}: ${getApiErrorMessage(err)}`);
      })
      .finally(() => {
        if (resetNoticeTimerRef.current) clearTimeout(resetNoticeTimerRef.current);
        resetNoticeTimerRef.current = setTimeout(() => setResetNotice(null), 4000);
      });
  }, [t]);


  // 方向盘模拟器：HID 游戏手柄轮询（转向/油门/刹车踏板 + B1-B4 按钮边沿）。
  // 置于录制/复位/模式等动作定义之后，按钮边沿直接派发驾驶台固定动作。
  const wheelConfig = useWheelSimStore((s) => s.config);
  const handleWheelButtonPress = useCallback((rawIndex: number) => {
    // 按钮索引捕获中：消费这次按下完成绑定，不触发动作
    const store = useWheelSimStore.getState();
    if (store.captureSlot !== null) {
      store.captureButton(rawIndex);
      return;
    }
    const slot = slotOfButton(store.config.buttons, rawIndex);
    if (slot === 0) toggleRecording();
    else if (slot === 1) handleResetCar();
    else if (slot === 2) cycleMode();
    else if (slot === 3) {
      // 急停锁存开关（B4）：油门归零 + 刹车踩满，再按解除
      const next = !estopRef.current;
      estopRef.current = next;
      setEstop(next);
    }
  }, [toggleRecording, handleResetCar, cycleMode]);

  const wheelSnapshot = useWheelSimDrive({
    enabled: active && inputSource === 'wheel-sim',
    monitor: active && joystickOpen,
    config: wheelConfig,
    onChange: (v) => {
      wheelRef.current = { ...v, updatedAt: Date.now() };
      lastInputType.current = 'wheel-sim';
    },
    onButtonPress: handleWheelButtonPress,
  });

  // 快捷键（仅在 drive section 可见时启用，避免流程页其它区域误触 #178）
  useDriveHotkeys({
    enabled: active && carState.online,
    onToggleRecording: toggleRecording,
    onCycleMode: cycleMode,
    onSetModeUser: () => handleModeChange('user'),
    onSetModeAutoSteer: () => handleModeChange('local_angle'),
    onSetModeFullAuto: () => handleModeChange('local'),
  });

  const formatDuration = (s: number) => {
    const min = Math.floor(s / 60);
    const sec = s % 60;
    return `${min}:${sec.toString().padStart(2, '0')}`;
  };

  // 驾驶目标派生：手动选择优先；其次按已见遥测（sim_connected → 模拟器，
  // rc_mode → 真车）；都没有则退回配置里的 DONKEY_GYM，配置未加载为 unknown。
  const driveTarget: DriveTarget = manualTarget
    ?? (seenSimTelemetry
      ? 'sim'
      : seenRcTelemetry
        ? 'car'
        : (typeof config?.DONKEY_GYM === 'boolean'
          ? (config.DONKEY_GYM ? 'sim' : 'car')
          : 'unknown'));

  return (
    <div className="space-y-4">
      <DriveTargetCard
        target={driveTarget}
        carOnline={carState.online}
        simConnected={simConnected}
        onSelectTarget={setManualTarget}
      />
      {/* 手柄桥模式：仅真车目标下显示（ESP32 双槽位 车固件 ↔ RC_BLE_Bridge 切换） */}
      {driveTarget === 'car' && <GamepadBridgeCard />}
      {/* 模式卡随目标切换：真车/未知显示漂移卡；模拟器采集移到右侧抽屉把手（虚拟摇杆下侧） */}
      {driveTarget !== 'sim' && <DriftCard />}
      {/* 视频 + 遥测 | 右侧抽屉：任何屏宽保持左右并排，抽屉右缘常驻、随宽度连续缩放（008）；
          窄屏抽屉转悬浮半透明浮层，不再折叠到视频下方 */}
      <div ref={dockRowRef} className="relative flex flex-row items-start gap-3">
        {/* 左：视频 + 遥测（顶部工具栏与视频同列，右边缘与视频画面右边界对齐）。
            lg 用 min-h 而非固定 h：曲线下置面板比原图例行高，固定高度下 flex 会压缩
            视频容器、裁掉画面上下（VideoStream 高度由宽度按 4:3 推导，不随容器高走） */}
        <div className="flex-1 min-w-0 flex flex-col lg:min-h-[calc(100vh-9rem)]">
          <div ref={driveToolbarRef} className="flex flex-wrap items-center justify-between gap-2 mb-4 shrink-0">
            {/* 左：Park 状态 + 驾驶模式 + 模型 */}
            <div className="flex flex-wrap items-center gap-2 lg:gap-3">
              {rcPark === 1 && (
                <span
                  className="inline-flex items-center gap-1 text-red-400 text-xs font-medium whitespace-nowrap"
                  data-rc-park={rcPark}
                >
                  <Lock className="w-3.5 h-3.5" aria-hidden />
                  {t('drive.parkLocked')}
                </span>
              )}
              {simConnected === false && (
                <span
                  className="inline-flex items-center gap-1 text-amber-400 text-xs font-medium whitespace-nowrap"
                  data-sim-connected={simConnected}
                >
                  <WifiOff className="w-3.5 h-3.5" aria-hidden />
                  {t('drive.simOfflineReconnecting')}
                </span>
              )}
              {driverConflict && (
                <span
                  className="inline-flex items-center gap-1 text-amber-400 text-xs font-medium whitespace-nowrap"
                  data-driver-conflict="true"
                  role="status"
                >
                  <AlertTriangle className="w-3.5 h-3.5" aria-hidden />
                  {t('drive.driverConflict')}
                </span>
              )}
              {estop && (
                <span
                  className="inline-flex items-center gap-1 text-red-400 text-xs font-medium whitespace-nowrap"
                  data-estop="true"
                  role="status"
                >
                  <AlertTriangle className="w-3.5 h-3.5" aria-hidden />
                  {t('drive.wheelSimEstopActive')}
                </span>
              )}
              <DriveModeSelector value={mode} onChange={handleModeChange} disabled={!carState.online} />
              <ModelSelector
                value={currentModel}
                options={models}
                onChange={handleModelChange}
                disabled={!carState.online || modelsLoading || modelLoading}
              />
              {modelLoading && (
                <span
                  className="inline-flex items-center gap-1 text-cyan-400 text-xs font-medium whitespace-nowrap"
                  data-model-loading="true"
                >
                  <Loader2 className="w-3.5 h-3.5 animate-spin motion-reduce:animate-none" aria-hidden />
                  {t('drive.modelLoading')}
                </span>
              )}
              {!modelLoading && modelNotice && (
                <span
                  className="inline-flex items-center gap-1 text-amber-400 text-xs font-medium whitespace-nowrap"
                  data-model-notice="true"
                  role="status"
                >
                  <Info className="w-3.5 h-3.5" aria-hidden />
                  {modelNotice}
                </span>
              )}
            </div>
            {/* 右：已录制条数 + 录制 */}
            <div className="flex flex-wrap items-center gap-2 lg:gap-3">
              <span className="text-xs text-zinc-500 whitespace-nowrap">
                {t('drive.recordedCount', { count: carState.numRecords })}
              </span>
              <button
                onClick={toggleRecording}
                disabled={!carState.online || recordingLock}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 max-lg:min-h-[40px] rounded-lg text-xs font-medium transition-colors tnum
                  ${recording
                    ? 'bg-red-500/20 text-red-400 hover:bg-red-500/30'
                    : 'bg-zinc-800 text-zinc-400 hover:text-zinc-200 hover:bg-zinc-700'
                  }
                  ${!carState.online || recordingLock ? 'opacity-50 cursor-not-allowed' : ''}
                `}
              >
                {recording ? (
                  <Circle className="w-3.5 h-3.5 fill-current animate-pulse motion-reduce:animate-none text-red-400" />
                ) : (
                  <Circle className="w-3.5 h-3.5" />
                )}
                {recording ? t('drive.recording', { duration: formatDuration(recordDuration) }) : t('drive.record')}
              </button>
            </div>
          </div>

          {/* 摄像头：画面比例锁定 4:3（320×240），显示尺寸随页面宽度在 320×240~640×480 之间缩放
              （VideoStream 内钳制，全屏同样受限）；遥测曲线合并为单图——宽屏下置面板、窄屏叠加在
              画面下方（curveOverlay 实测切换）；右下角为原生全屏放大 */}
          <div
            ref={videoContainerRef}
            className={cn(
              'relative shrink-0 bg-black flex items-center justify-center',
              !fullscreen && 'rounded-lg overflow-hidden',
            )}
          >
            {/* 画面尺寸包装（≤640、与钳制后的画面同宽）：圆角/曲线浮层/全屏按钮锚定在这层
                跟随画面而非整块黑底容器——宽屏有黑边时圆角不落黑边、按钮不飞出画面外；
                全屏时该层撑满整屏，浮层与按钮行为与原先一致 */}
            <div
              className={cn(
                'relative flex w-full items-center justify-center',
                fullscreen ? 'h-full' : 'max-w-[640px] rounded-lg overflow-hidden',
              )}
            >
              {active ? (
                <VideoStream objectFit="cover" incomingSignal={webRtcSignal} clientId={clientIdRef.current} />
              ) : (
                <div className="w-full h-full min-h-[240px] bg-zinc-950 border border-zinc-800 rounded-lg" />
              )}
              {curveOverlay && (
                <div className="absolute inset-x-3 bottom-3 z-20">
                  <TelemetryChart
                    active={active}
                    overlay
                    visibleKeys={curveVisibleKeys}
                    onToggleCurve={toggleCurve}
                    chartHeightClassName={fullscreen ? 'h-44' : undefined}
                  />
                </div>
              )}
              {/* 全屏/放大：画面右下角（与遥测浮层同 inset，叠在曲线之上 z-30） */}
              <button
                type="button"
                onClick={toggleFullscreen}
                title={fullscreen ? t('driveViz.exitFullscreen') : t('driveViz.fullscreen')}
                aria-label={fullscreen ? t('driveViz.exitFullscreen') : t('driveViz.fullscreen')}
                className="absolute right-3 bottom-3 z-30 p-2 rounded-lg bg-slate-950/60 backdrop-blur-sm border border-white/10 text-slate-200 hover:text-white hover:bg-slate-900/70 transition-colors"
              >
                {fullscreen ? <Minimize2 size={18} /> : <Maximize2 size={18} />}
              </button>
            </div>
          </div>
          {/* 曲线（合并单图）：宽屏为视频下方面板（内置图例 + 全选，宽度与钳制后的画面对齐）；
              窄屏叠加在画面上，合并后的图例放视频下方保持可操作；全屏时无外部内容 */}
          {curveOverlay ? (
            !fullscreen && (
              <div className="mt-3 shrink-0">
                <TelemetryLegend visibleKeys={curveVisibleKeys} onToggle={toggleCurve} onToggleAll={setCurveAll} />
              </div>
            )
          ) : (
            <div className="mt-3 shrink-0 mx-auto w-full max-w-[640px]">
              <TelemetryChart
                active={active}
                visibleKeys={curveVisibleKeys}
                onToggleCurve={toggleCurve}
                onToggleAllCurves={setCurveAll}
              />
            </div>
          )}
        </div>

        {/* 右：摇杆抽屉（面板 + 把手）——右缘常驻（008）：贴地时以负 margin-left 把缩放省出的
            占位还给视频列（负左边距使抽屉整体左移、右缘仍齐容器右缘），悬浮模式绝对定位
            吸附右缘浮于视频之上；缩放锚定右上角，sticky 行为在贴地分支保持不变 */}
        <aside
          ref={dockAsideRef}
          className={cn(
            'z-40 shrink-0 transition-[margin,transform] duration-300 ease-in-out will-change-transform',
            dockOverlay ? 'absolute right-2.5' : 'lg:sticky lg:top-16',
          )}
          style={{
            transform: `scale(${dockScale})`,
            transformOrigin: 'top right',
            top: dockOverlay ? driveToolbarH + 16 : undefined,
            marginLeft: dockOverlay ? undefined : -Math.round(dockAsideW * (1 - dockScale)),
          }}
        >
          <div className="flex items-start gap-2">
            {/* 面板槽：摇杆 / 模拟器采集共用（互斥展开，把手点哪个显示哪个）；
                夹在视频画面与把手列之间；宽度固定自然宽，缩放交给 transform */}
            <div
              className={`${dockPanel !== null ? 'w-96 border' : 'w-0 border-0'} max-h-[calc(100vh-143px)] lg:max-h-[calc(100vh-4rem)] bg-zinc-900 border-zinc-800 shadow-float overflow-y-auto overflow-x-hidden rounded-lg will-change-[width,opacity] transition-[width,opacity] duration-300 ease-in-out ${
                dockPanel !== null && dockOverlay ? 'border-cyan-500/30 backdrop-blur-[2px]' : ''
              }`}
              style={dockPanel !== null && dockOverlay ? { opacity: DOCK_OVERLAY_OPACITY } : undefined}
            >
              <div className={`p-4 space-y-4 transition-opacity duration-300 ${dockPanel !== null ? 'opacity-100' : 'opacity-0'}`}>
                {joystickOpen && (
                  <>
                    <div className="flex items-center justify-between gap-2">
                      <SectionCardTitle
                        icon={<Joystick className="w-5 h-5" />}
                        title={t('drive.virtualJoystick')}
                        subtitle={t('drive.virtualJoystickSubtitle')}
                        subtitleMarquee
                      />
                      <InputSourceSelector
                        value={inputSource}
                        onChange={setInputSource}
                        gamepadConnected={gamepadConnected}
                        gyroAvailable={permissionState !== 'unsupported'}
                      />
                    </div>
                    <div className="flex flex-col items-center gap-4">
                      {inputSource === 'wheel-sim' ? (
                        <WheelSimPanel snapshot={wheelSnapshot} estop={estop} className="max-w-[360px]" />
                      ) : (
                        <>
                          <div className="grid grid-cols-[auto_220px] gap-6">
                            <VerticalThrottleBar throttle={throttle} className="h-[220px]" />
                            <div className="flex flex-col items-center gap-2 w-[220px]">
                              <VirtualJoystick
                                scale={dockScale}
                                onChange={handleJoystickChange}
                                size={220}
                              />
                              <ControlBars angle={angle} className="w-full" />
                            </div>
                          </div>
                          <ProgrammableButtons className="w-full max-w-[240px]" />
                        </>
                      )}
                      {driveTarget === 'sim' && (
                        <div className="w-full max-w-[240px] flex flex-col items-center gap-1">
                          <button
                            onClick={handleResetCar}
                            disabled={resetCarLock || !carState.online}
                            title={t('drive.resetCarHint')}
                            className="w-full flex items-center justify-center gap-2 rounded-lg border bg-zinc-900 px-3 py-2 text-sm text-zinc-200 border-zinc-800 transition-colors hover:bg-zinc-800 hover:text-white disabled:opacity-40 disabled:cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70"
                          >
                            <RotateCcw className={cn('w-4 h-4', resetCarLock && 'animate-spin')} />
                            {t('drive.resetCar')}
                          </button>
                          {resetNotice && (
                            <div className="text-xs text-zinc-400 text-center">{resetNotice}</div>
                          )}
                        </div>
                      )}
                      {inputSource !== 'wheel-sim' && (
                        <GamepadConfigPanel
                          axes={gamepadAxes}
                          padId={gamepadPadId}
                          mapping={gamepadMapping}
                          connected={gamepadConnected}
                          defaultOpen={inputSource === 'gamepad'}
                          className="max-w-[360px]"
                        />
                      )}
                      <ParameterPanel className="w-full max-w-[360px]" />
                      <div className="text-xs text-zinc-500 text-center">
                        {t('drive.hotkeysLine1')}<br />
                        {t('drive.hotkeysLine2')}
                      </div>
                    </div>
                  </>
                )}
                {/* 模拟器采集：仅模拟器目标渲染；有任务时内容自动展开详情 */}
                {simCollectOpen && driveTarget === 'sim' && <SimCollectCard />}
              </div>
            </div>

            {/* 浮动触发把手列：虚拟摇杆在上、模拟器采集在下（同款样式，中文竖排、英文横排两行）。
                hit-44 把触控热区扩到 44px（视觉尺寸不变，抽屉布局常量 DOCK_CLUSTER_W 不受影响） */}
            <div className="flex flex-col items-center gap-2 shrink-0">
              <button
                onClick={() => setDockPanel(joystickOpen ? null : 'joystick')}
                title={joystickOpen ? t('drive.collapseJoystick') : t('drive.expandJoystick')}
                className="hit-44 shrink-0 border rounded-lg transition-all duration-300 shadow-lg flex flex-col items-center gap-1 px-1.5 py-2 bg-zinc-900 text-zinc-400 border-zinc-800 hover:bg-zinc-800 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70"
              >
                {joystickOpen ? <ChevronRight className="w-4 h-4 shrink-0" /> : <ChevronLeft className="w-4 h-4 shrink-0" />}
                {lang === 'en' ? (
                  <span className="flex flex-col items-center leading-none text-xs font-medium tracking-wide">
                    {t('drive.virtualJoystick').split(' ').map((word) => (
                      <span key={word}>{word}</span>
                    ))}
                  </span>
                ) : (
                  <span className="text-xs font-medium [writing-mode:vertical-rl] tracking-wider leading-none">
                    {t('drive.virtualJoystick')}
                  </span>
                )}
              </button>
              {driveTarget === 'sim' && (
                <button
                  onClick={() => setDockPanel(simCollectOpen ? null : 'sim')}
                  title={simCollectOpen ? t('drive.collapseSimCollect') : t('drive.expandSimCollect')}
                  className="hit-44 shrink-0 border rounded-lg transition-all duration-300 shadow-lg flex flex-col items-center gap-1 px-1.5 py-2 bg-zinc-900 text-zinc-400 border-zinc-800 hover:bg-zinc-800 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/70"
                >
                  {simCollectOpen ? <ChevronRight className="w-4 h-4 shrink-0" /> : <ChevronLeft className="w-4 h-4 shrink-0" />}
                  {lang === 'en' ? (
                    <span className="flex flex-col items-center leading-none text-xs font-medium tracking-wide">
                      {t('drive.simCollectTitle').split(' ').map((word) => (
                        <span key={word}>{word}</span>
                      ))}
                    </span>
                  ) : (
                    <span className="text-xs font-medium [writing-mode:vertical-rl] tracking-wider leading-none">
                      {t('drive.simCollectTitle')}
                    </span>
                  )}
                </button>
              )}
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
});
