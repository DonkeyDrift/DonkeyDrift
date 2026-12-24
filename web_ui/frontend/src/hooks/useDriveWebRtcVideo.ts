import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from '@/i18n';
import {
  API_URL,
  createDriveClientId,
  createDriveWebRtcSession,
  getDriveWebRtcStats,
  sendDriveWebRtcBrowserStats,
  sendDriveWebRtcIce,
  sendDriveWebRtcOffer,
  type DriveWebRtcStats,
} from '../services/api';
import {
  FRAME_STAMP_SAMPLE_HEIGHT,
  FRAME_STAMP_SAMPLE_WIDTH,
  readFrameTimestamp,
} from '../utils/frameTimestamp';
import type { WebRtcSignal } from './useDriveWebsocket';

export type DriveVideoState = 'idle' | 'connecting' | 'connected' | 'unstable' | 'reconnecting' | 'degraded' | 'error';

export const DRIVE_WEBRTC_NEGOTIATION_TIMEOUT_MS = 12000;
export const DRIVE_WEBRTC_VIDEO_READY_TIMEOUT_MS = 8000;
// connectionState=disconnected 的自愈宽限：网络瞬断（Wi-Fi 抖动）可能自行恢复，
// 宽限期内回到 connected 则不打断；超过宽限仍断开才重连。
export const DRIVE_WEBRTC_DISCONNECT_GRACE_MS = 3000;
// 页面可见、track 已就绪后，渲染帧停止超过该时长判定画面卡死
// （解码器等关键帧卡住时 connectionState 仍是 connected，只有渲染能暴露）。
export const DRIVE_WEBRTC_STALL_RECOVERY_MS = 6000;
// track muted（对端媒体包停止到达）超过该时长判定上行链路死亡并重连。
export const DRIVE_WEBRTC_MUTE_RECOVERY_MS = 6000;

interface UseDriveWebRtcVideoOptions {
  incomingSignal?: WebRtcSignal | null;
  peerConnectionFactory?: () => RTCPeerConnection;
  negotiationTimeoutMs?: number;
  retryIntervalMs?: number;
  videoReadyTimeoutMs?: number;
  disabled?: boolean;
  clientId?: string;
  carOnline?: boolean | null;
  /** connectionState=disconnected 的自愈宽限毫秒数 */
  disconnectGraceMs?: number;
  /** 渲染帧停止多久判定卡死并重连（页面可见时才生效） */
  stallRecoveryMs?: number;
  /** track muted 多久判定媒体断流并重连 */
  muteRecoveryMs?: number;
  /** 卡死看门狗轮询间隔（测试用） */
  watchdogIntervalMs?: number;
}

export interface DriveVideoMetrics {
  browserFps: number;
  callbackFps?: number;
  presentedFps?: number;
  missedCallbacks?: number;
  p95FrameIntervalMs: number;
  /** 真实端到端时延 p50/p95（captureTime→expectedDisplayTime），无采样时为 0 */
  e2eLatencyP50Ms: number;
  e2eLatencyP95Ms: number;
  e2eSamples: number;
}

/** 240 个有效样本：日常 15Hz 约 16s，逐帧诊断 60Hz 约 4s。 */
export const E2E_SAMPLE_WINDOW = 240;

export const FRAME_STAMP_SAMPLE_INTERVAL_MS = 1000 / 15;

/** 单次 e2e 采样有效性上限：超过视为异常值（时钟毛刺/标签缺失），丢弃 */
export const E2E_SAMPLE_MAX_MS = 1000;

/** 浏览器→后端时钟同步间隔（NTP 式采样 /drive/time，保 offset 不漂移） */
export const DRIVE_CLOCK_SYNC_INTERVAL_MS = 30000;

/** 时钟同步采样次数：取 RTT 最小样本估算 offset */
export const DRIVE_CLOCK_SYNC_SAMPLES = 3;

/** p50/p95 计算：排序后取分位点（样本 <2 时返回 0） */
export const calculatePercentile = (samples: number[], ratio: number): number => {
  if (samples.length === 0) return 0;
  const sorted = [...samples].sort((a, b) => a - b);
  const index = Math.min(sorted.length - 1, Math.max(0, Math.ceil(sorted.length * ratio) - 1));
  return sorted[index] ?? 0;
};

export const getDriveWebRtcIceServers = (): RTCIceServer[] => {
  const raw = import.meta.env.VITE_DRIVE_WEBRTC_ICE_SERVERS?.trim();
  if (!raw) {
    return [];
  }
  try {
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) {
      console.warn('VITE_DRIVE_WEBRTC_ICE_SERVERS 必须是 JSON 数组');
      return [];
    }
    return parsed.filter((item) => item && typeof item === 'object') as RTCIceServer[];
  } catch (exc) {
    console.warn('解析 VITE_DRIVE_WEBRTC_ICE_SERVERS 失败', exc);
    return [];
  }
};

const EMPTY_STATS: DriveWebRtcStats = {
  active: false,
  session_id: null,
  webrtc_available: false,
  source_fps: 0,
  sent_fps: 0,
  browser_fps: 0,
  browser_p95_frame_interval_ms: 0,
  disconnect_count: 0,
  stale_frames: 0,
  peer_connection_state: null,
  ice_connection_state: null,
  ice_gathering_state: null,
  local_description_error: null,
  local_description_elapsed_ms: null,
  answer_sent_elapsed_ms: null,
  local_candidates_sent: 0,
  offer_to_answer_elapsed_ms: null,
  inbound_fps: 0,
  render_fps_gap: 0,
  frames_dropped: 0,
  jitter_ms: 0,
  jitter_buffer_delay_ms: 0,
  e2e_latency_p50_ms: 0,
  e2e_latency_p95_ms: 0,
  e2e_samples: 0,
  transport: 'webrtc',
  degraded: false,
};

interface BrowserInboundStats {
  inbound_fps?: number;
  frames_dropped?: number;
  jitter_ms?: number;
  jitter_buffer_delay_ms?: number;
}

interface PresentedFrameObservation {
  time: number;
  count: number;
}

export const recordPresentedFrame = (
  window: PresentedFrameObservation[], time: number, count: number | undefined,
): PresentedFrameObservation[] => {
  if (!Number.isFinite(time) || time < 0 || count === undefined
    || !Number.isSafeInteger(count) || count < 0) {
    return [];
  }
  const previous = window.at(-1);
  if (previous && (time <= previous.time || count <= previous.count)) {
    return [{ time, count }];
  }
  return [...window.slice(-119), { time, count }];
};

export const calculatePresentationMetrics = (
  window: PresentedFrameObservation[],
): Pick<DriveVideoMetrics, 'presentedFps' | 'missedCallbacks'> => {
  if (window.length < 2) return {};
  const first = window[0];
  const last = window[window.length - 1];
  return {
    presentedFps: (last.count - first.count) * 1000 / (last.time - first.time),
    missedCallbacks: last.count - first.count - (window.length - 1),
  };
};

export const calculateVideoMetrics = (timestamps: number[]): DriveVideoMetrics => {
  if (timestamps.length < 2) {
    return { browserFps: 0, p95FrameIntervalMs: 0, e2eLatencyP50Ms: 0, e2eLatencyP95Ms: 0, e2eSamples: 0 };
  }
  const intervals = timestamps.slice(1).map((value, index) => value - timestamps[index]);
  const elapsed = timestamps[timestamps.length - 1] - timestamps[0];
  const sorted = [...intervals].sort((a, b) => a - b);
  const p95Index = Math.min(sorted.length - 1, Math.ceil(sorted.length * 0.95) - 1);
  return {
    browserFps: elapsed <= 0 ? 0 : ((timestamps.length - 1) * 1000) / elapsed,
    p95FrameIntervalMs: sorted[p95Index] ?? 0,
    e2eLatencyP50Ms: 0,
    e2eLatencyP95Ms: 0,
    e2eSamples: 0,
  };
};

const collectBrowserInboundStats = async (peer: RTCPeerConnection | null): Promise<BrowserInboundStats> => {
  if (!peer?.getStats) {
    return {};
  }
  const reports = await peer.getStats();
  for (const report of reports.values()) {
    const value = report as RTCInboundRtpStreamStats & {
      kind?: string;
      framesPerSecond?: number;
      framesDropped?: number;
      jitterBufferDelay?: number;
      jitterBufferEmittedCount?: number;
    };
    if (value.type !== 'inbound-rtp' || value.kind !== 'video') {
      continue;
    }
    const jitterBufferDelayMs = value.jitterBufferDelay !== undefined && value.jitterBufferEmittedCount
      ? (value.jitterBufferDelay / value.jitterBufferEmittedCount) * 1000
      : undefined;
    return {
      inbound_fps: value.framesPerSecond,
      frames_dropped: value.framesDropped,
      jitter_ms: value.jitter !== undefined ? value.jitter * 1000 : undefined,
      jitter_buffer_delay_ms: jitterBufferDelayMs,
    };
  }
  return {};
};

export const useDriveWebRtcVideo = (options: UseDriveWebRtcVideoOptions = {}) => {
  const {
    incomingSignal,
    peerConnectionFactory,
    negotiationTimeoutMs = DRIVE_WEBRTC_NEGOTIATION_TIMEOUT_MS,
    // retryIntervalMs is part of the public API but not yet wired internally
    // eslint-disable-next-line @typescript-eslint/no-unused-vars
    retryIntervalMs = 5000,
    videoReadyTimeoutMs = DRIVE_WEBRTC_VIDEO_READY_TIMEOUT_MS,
    disabled = false,
    clientId,
    carOnline,
    disconnectGraceMs = DRIVE_WEBRTC_DISCONNECT_GRACE_MS,
    stallRecoveryMs = DRIVE_WEBRTC_STALL_RECOVERY_MS,
    muteRecoveryMs = DRIVE_WEBRTC_MUTE_RECOVERY_MS,
    watchdogIntervalMs = 1000,
  } = options;
  const { t } = useTranslation();
  const diagnosticMode = import.meta.env.VITE_DRIVE_WEBRTC_DIAGNOSTIC === '1';
  const videoRef = useRef<HTMLVideoElement>(null);
  const peerRef = useRef<RTCPeerConnection | null>(null);
  const sessionIdRef = useRef<string | null>(null);
  const clientIdRef = useRef(clientId ?? createDriveClientId());
  const frameTimestampsRef = useRef<number[]>([]);
  const presentedFramesRef = useRef<PresentedFrameObservation[]>([]);
  const e2eSamplesRef = useRef<number[]>([]);
  const frameCallbackRef = useRef<number | null>(null);
  const frameCallbackVideoRef = useRef<HTMLVideoElement | null>(null);
  const lastBrowserStatsSentAtRef = useRef(0);
  const lastMetricsAtRef = useRef(0);
  const trackReceivedRef = useRef(false);
  const negotiationTimerRef = useRef<number | null>(null);
  const retryTimerRef = useRef<number | null>(null);
  const videoReadyRef = useRef(false);
  const videoReadyTimerRef = useRef<number | null>(null);
  const retryAttemptRef = useRef(0);
  const mountedRef = useRef(false);
  const attemptIdRef = useRef(0);
  const startInFlightRef = useRef(false);
  const shouldRunRef = useRef(false);
  // 中途故障恢复：最近一次渲染帧的本地时刻（rVFC 才有）、track 静音起点、
  // disconnected 自愈宽限定时器、stats 轮询镜像（被接管判定用）。
  const lastPresentationAtRef = useRef(0);
  const mutedAtRef = useRef(0);
  const disconnectTimerRef = useRef<number | null>(null);
  const statsRef = useRef<DriveWebRtcStats>(EMPTY_STATS);
  // 像素印章 e2e 通路：浏览器↔后端时钟偏移（秒，NTP 式 /drive/time 采样），
  // null = 未同步，像素通路不产样（宁缺毋滥，避免跨钟域假数）。
  const clockOffsetRef = useRef<number | null>(null);
  const stampCanvasRef = useRef<HTMLCanvasElement | null>(null);
  // 画布被跨域帧污染（SecurityError）等结构性失败：永久关像素通路，不逐帧重试
  const stampBrokenRef = useRef(false);
  // 已采样过的印章值：车端 60Hz 节拍会给同一内容帧补重复帧（同印章），
  // 逐帧诊断取首现；日常抽样只能保证同一印章不重复计入，不能保证捕获首现。
  const stampSeenRef = useRef<Set<number>>(new Set());
  // 三锚点诊断样本（同一抽样集）：present=合成提交、display=预期可见、
  // late=回调迟滞、quantum=合成→可见 vsync 量子。定位 e2e 尾部在哪一段。
  const e2ePresentSamplesRef = useRef<number[]>([]);
  const e2eDisplaySamplesRef = useRef<number[]>([]);
  const lateSamplesRef = useRef<number[]>([]);
  const quantumSamplesRef = useRef<number[]>([]);
  const stampActiveRef = useRef(false);
  const lastStampSampleAtRef = useRef<number | null>(null);

  const startRef = useRef<() => void>(() => undefined);

  const [state, setState] = useState<DriveVideoState>('idle');
  const [stats, setStats] = useState<DriveWebRtcStats>(EMPTY_STATS);
  const [metrics, setMetrics] = useState<DriveVideoMetrics>(
    { browserFps: 0, p95FrameIntervalMs: 0, e2eLatencyP50Ms: 0, e2eLatencyP95Ms: 0, e2eSamples: 0 });
  const [error, setError] = useState<string | null>(null);
  const [videoReady, setVideoReady] = useState(false);
  // 流的固有分辨率（loadedmetadata/resize 时刷新）：前端按「原生像素」显示的依据，
  // 换流/重连（closePeer）时清空回到默认钳制
  const [videoSize, setVideoSize] = useState<{ width: number; height: number } | null>(null);
  const [renderThrottleDetected, setRenderThrottleDetected] = useState(false);
  const renderThrottleAtRef = useRef<number | null>(null);
  const wakeLockRef = useRef<WakeLockSentinel | null>(null);

  const createPeer = useCallback(() => {
    if (peerConnectionFactory) {
      return peerConnectionFactory();
    }
    return new RTCPeerConnection({ iceServers: getDriveWebRtcIceServers() });
  }, [peerConnectionFactory]);

  const closePeer = useCallback(() => {
    if (negotiationTimerRef.current !== null) {
      window.clearTimeout(negotiationTimerRef.current);
      negotiationTimerRef.current = null;
    }
    if (videoReadyTimerRef.current !== null) {
      window.clearTimeout(videoReadyTimerRef.current);
      videoReadyTimerRef.current = null;
    }
    if (disconnectTimerRef.current !== null) {
      window.clearTimeout(disconnectTimerRef.current);
      disconnectTimerRef.current = null;
    }
    lastPresentationAtRef.current = 0;
    mutedAtRef.current = 0;
    videoReadyRef.current = false;
    setVideoSize(null);
    // React 卸载时会先清空 videoRef，取消回调必须使用注册时的元素引用。
    if (frameCallbackRef.current !== null) {
      frameCallbackVideoRef.current?.cancelVideoFrameCallback?.(frameCallbackRef.current);
      frameCallbackRef.current = null;
    }
    frameCallbackVideoRef.current = null;
    e2eSamplesRef.current = [];
    e2ePresentSamplesRef.current = [];
    e2eDisplaySamplesRef.current = [];
    lateSamplesRef.current = [];
    quantumSamplesRef.current = [];
    stampActiveRef.current = false;
    lastStampSampleAtRef.current = null;
    stampSeenRef.current.clear();
    frameTimestampsRef.current = [];
    presentedFramesRef.current = [];
    lastMetricsAtRef.current = 0;
    lastBrowserStatsSentAtRef.current = 0;
    if (videoRef.current) {
      videoRef.current.onloadeddata = null;
    }
    peerRef.current?.close();
    peerRef.current = null;
    setVideoReady(false);
  }, []);

  const scheduleRetry = useCallback(() => {
    if (retryTimerRef.current !== null) {
      window.clearTimeout(retryTimerRef.current);
    }
    const attempt = retryAttemptRef.current;
    const delay = Math.min(500 * Math.pow(2, attempt), 8000);
    retryAttemptRef.current = attempt + 1;
    retryTimerRef.current = window.setTimeout(() => {
      retryTimerRef.current = null;
      startRef.current();
    }, delay);
  }, []);

  // 中途故障恢复：WebRTC 在「传输已死/画面卡死」时 connectionState 可能长期
  // 停在 connected（issue #221 修的是首帧黑屏，这里修的是中途卡死不恢复）。
  // 恢复动作 = 关闭当前 peer 并按退避重连；若 stats 轮询发现活跃会话已换成
  // 别的客户端，说明本页签被接管，回退 MJPEG 且不再重连（避免多页签互踢拉锯）。
  const recover = useCallback((reason: string) => {
    if (!mountedRef.current) {
      return;
    }
    // 现场诊断口：卡死/断流恢复原因可在浏览器控制台回溯
    console.info(`[drive-webrtc] recover: ${reason}`);
    const polledSession = statsRef.current.session_id;
    const superseded = Boolean(
      polledSession && sessionIdRef.current && polledSession !== sessionIdRef.current,
    );
    closePeer();
    if (superseded) {
      setState('idle');
      setStats((current) => ({ ...current, degraded: true }));
      return;
    }
    setState('reconnecting');
    scheduleRetry();
  }, [closePeer, scheduleRetry]);

  // 时钟锚：NTP 式采样后端 /drive/time（3 次取 RTT 最小），offset =
  // server_time − 本机中点时刻（秒）。失败保留上次 offset（首同步失败保持 null，
  // 像素通路随之静默停用，不产跨钟域假数）。
  const syncClock = useCallback(async () => {
    let bestRttMs = Number.POSITIVE_INFINITY;
    let bestOffset: number | null = null;
    for (let i = 0; i < DRIVE_CLOCK_SYNC_SAMPLES; i += 1) {
      const t0 = Date.now();
      let body: { server_time?: unknown };
      try {
        const resp = await fetch(`${API_URL}/drive/time`, { cache: 'no-store' });
        if (!resp.ok) return;
        body = await resp.json();
      } catch {
        return;
      }
      const t1 = Date.now();
      const serverTime = Number(body?.server_time);
      if (!Number.isFinite(serverTime)) return;
      const rttMs = t1 - t0;
      if (rttMs < bestRttMs) {
        bestRttMs = rttMs;
        bestOffset = serverTime - (t0 + rttMs / 2) / 1000;
      }
    }
    if (bestOffset !== null) {
      clockOffsetRef.current = bestOffset;
    }
  }, []);

  // 像素印章 e2e：canvas 采样呈现帧左上角印章区并解码车端捕获时刻，
  // 与「本机钟 + 时钟锚」对齐，计算捕获→回调/预计显示时延，非屏幕出光实测。
  // 印章可读时以此口径优先：它是重复帧的唯一身份（60Hz 节拍补帧沿用原帧
  // 印章），captureTime 通路区分不出重复帧。返回 null 时才退回 captureTime。
  const readPixelStampE2e = useCallback((
    perfNowMs: number,
    unixNowMs: number,
    metadata: { presentationTime?: number; expectedDisplayTime?: number },
  ): {
    stamp: number;
    e2eMs: number;
    e2ePresentMs: number | null;
    e2eDisplayMs: number | null;
  } | null => {
    if (stampBrokenRef.current) return null;
    const offsetSec = clockOffsetRef.current;
    const video = videoRef.current;
    if (offsetSec === null || !video) return null;
    if (video.readyState < 2) return null;
    // 源帧比印章区小（如 160×120 mock）→ 车端 draw_timestamp 同样跳过，无印章
    if (video.videoWidth < FRAME_STAMP_SAMPLE_WIDTH || video.videoHeight < FRAME_STAMP_SAMPLE_HEIGHT) {
      return null;
    }
    try {
      let canvas = stampCanvasRef.current;
      if (!canvas) {
        canvas = document.createElement('canvas');
        canvas.width = FRAME_STAMP_SAMPLE_WIDTH;
        canvas.height = FRAME_STAMP_SAMPLE_HEIGHT;
        stampCanvasRef.current = canvas;
      }
      const ctx = canvas.getContext('2d', { willReadFrequently: true });
      if (!ctx) return null;
      // 源矩形取帧左上 240×24（印章在编码帧左上，resize 后绘制），
      // 1:1 拷贝到画布：drawImage 源坐标按视频固有像素，与 CSS 缩放无关
      ctx.drawImage(
        video,
        0, 0, FRAME_STAMP_SAMPLE_WIDTH, FRAME_STAMP_SAMPLE_HEIGHT,
        0, 0, FRAME_STAMP_SAMPLE_WIDTH, FRAME_STAMP_SAMPLE_HEIGHT,
      );
      const image = ctx.getImageData(0, 0, FRAME_STAMP_SAMPLE_WIDTH, FRAME_STAMP_SAMPLE_HEIGHT);
      const stamp = readFrameTimestamp(image.data, FRAME_STAMP_SAMPLE_WIDTH);
      if (stamp === null) return null;
      // 印章是车端钟域，先经车端→后端 offset 归一，再与本机↔后端锚对齐。
      // 入口时刻（画布读回之前）采样本机钟：读回耗时不掺进任何锚点；
      // presentationTime/expectedDisplayTime 处 performance.now 时基，
      // 经 perf→unix 常量映射换算到 unix 钟再与印章相减。
      const carOffsetSec = ((statsRef.current.clock_offset_ms ?? 0) as number) / 1000;
      const perfToUnixMs = unixNowMs - perfNowMs;
      const anchorE2e = (anchorPerfMs: number) =>
        ((anchorPerfMs + perfToUnixMs) / 1000 + offsetSec - stamp - carOffsetSec) * 1000;
      const inRange = (v: number | undefined): number | null =>
        v !== undefined && Number.isFinite(v) && v >= 0 && v <= E2E_SAMPLE_MAX_MS ? v : null;
      const e2eMs = inRange(anchorE2e(perfNowMs));
      if (e2eMs === null) return null;
      const presentRaw = Number.isFinite(metadata.presentationTime)
        ? anchorE2e(metadata.presentationTime as number) : undefined;
      const displayRaw = Number.isFinite(metadata.expectedDisplayTime)
        ? anchorE2e(metadata.expectedDisplayTime as number) : presentRaw;
      return {
        stamp,
        e2eMs,
        e2ePresentMs: inRange(presentRaw),
        e2eDisplayMs: inRange(displayRaw),
      };
    } catch (exc) {
      // 只有跨域污染（画布 SecurityError）是结构性失败才永久停用；
      // 其余偶发异常丢弃本帧即可，避免一次毛刺永久杀死测量通路
      if (exc instanceof DOMException && exc.name === 'SecurityError') {
        stampBrokenRef.current = true;
      }
      return null;
    }
  }, []);

  const scheduleFrameStats = useCallback(() => {
    const video = videoRef.current;
    if (!video?.requestVideoFrameCallback) {
      return;
    }
    const scheduledPeer = peerRef.current;
    if (frameCallbackRef.current !== null) {
      frameCallbackVideoRef.current?.cancelVideoFrameCallback?.(frameCallbackRef.current);
    }
    frameCallbackVideoRef.current = video;
    const onFrame: VideoFrameRequestCallback = (_now, metadata) => {
      if (!mountedRef.current || peerRef.current !== scheduledPeer) return;
      // 入口先采两个钟：画布读回/回调排队耗时不得掺进 e2e（readPixelStampE2e 内用）
      const perfNowMs = performance.now();
      const unixNowMs = Date.now();
      // 先订阅下一帧，再执行可能阻塞的像素读回，避免注册落后于下一次合成。
      frameCallbackRef.current = video.requestVideoFrameCallback(onFrame);
      lastPresentationAtRef.current = perfNowMs;
      frameTimestampsRef.current = [...frameTimestampsRef.current.slice(-119), metadata.presentationTime];
      presentedFramesRef.current = recordPresentedFrame(
        presentedFramesRef.current, metadata.presentationTime, metadata.presentedFrames,
      );
      // 真实端到端时延：像素印章口径优先（可识别 60Hz 节拍重复帧），
      // 无印章时退回 captureTime 通路：expectedDisplayTime(呈现时刻) −
      // captureTime(采集时刻)，两者同处浏览器时钟域（Chrome 经 RTCP SR 映射），
      // 无需跨机时钟同步；captureTime 含 ≤半帧周期的 pts 量化误差，
      // 且重复帧的 captureTime 是补帧出帧时刻（时延会报小）——开节拍补帧时
      // 该通路样本仅供参考，精确口径以像素印章为准。
      let sampledE2e: number | null = null;
      // 只对像素读回限频；FPS 和看门狗仍跟随每个呈现回调。
      let pixelSample: ReturnType<typeof readPixelStampE2e> = null;
      const canReadStamp = clockOffsetRef.current !== null && !stampBrokenRef.current
        && video.readyState >= 2
        && video.videoWidth >= FRAME_STAMP_SAMPLE_WIDTH
        && video.videoHeight >= FRAME_STAMP_SAMPLE_HEIGHT;
      const stampSampleDue = canReadStamp && (diagnosticMode
        || lastStampSampleAtRef.current === null
        || perfNowMs - lastStampSampleAtRef.current >= FRAME_STAMP_SAMPLE_INTERVAL_MS);
      if (stampSampleDue) {
        lastStampSampleAtRef.current = perfNowMs;
        pixelSample = readPixelStampE2e(perfNowMs, unixNowMs, metadata);
      }
      if (pixelSample !== null) {
        stampActiveRef.current = true;
      }
      if (pixelSample !== null) {
        // 日常模式取首次抽到的该印章，逐帧诊断才是首次呈现。
        const seen = stampSeenRef.current;
        if (!seen.has(pixelSample.stamp)) {
          seen.add(pixelSample.stamp);
          if (seen.size > 512) {
            const oldest = seen.values().next().value;
            if (oldest !== undefined) seen.delete(oldest);
          }
          sampledE2e = pixelSample.e2eMs;
          // 三锚点诊断（同一抽样集）：present/display 已在读取处过滤值域；
          // late=回调迟滞、quantum=合成→可见 vsync 量子
          const pushDiag = (ref: { current: number[] }, value: number | null | undefined) => {
            if (value === null || value === undefined || !Number.isFinite(value)) return;
            if (value < 0 || value > E2E_SAMPLE_MAX_MS) return;
            ref.current = [...ref.current.slice(-(E2E_SAMPLE_WINDOW - 1)), value];
          };
          pushDiag(e2ePresentSamplesRef, pixelSample.e2ePresentMs);
          pushDiag(e2eDisplaySamplesRef, pixelSample.e2eDisplayMs);
          pushDiag(lateSamplesRef, perfNowMs - metadata.presentationTime);
          if (pixelSample.e2ePresentMs !== null && pixelSample.e2eDisplayMs !== null) {
            quantumSamplesRef.current = [
              ...quantumSamplesRef.current.slice(-(E2E_SAMPLE_WINDOW - 1)),
              pixelSample.e2eDisplayMs - pixelSample.e2ePresentMs,
            ];
          }
        }
      } else if (!stampActiveRef.current || stampSampleDue) {
        // 已确认有印章但本帧未抽样时，不混入无法识别重复帧的 captureTime。
        const captureTime = (metadata as VideoFrameCallbackMetadata & { captureTime?: number }).captureTime;
        if (captureTime !== undefined && metadata.expectedDisplayTime !== undefined) {
          const e2e = metadata.expectedDisplayTime - captureTime;
          if (e2e >= 0 && e2e <= E2E_SAMPLE_MAX_MS) {
            sampledE2e = e2e;
          }
        }
      }
      if (sampledE2e !== null) {
        e2eSamplesRef.current = [...e2eSamplesRef.current.slice(-(E2E_SAMPLE_WINDOW - 1)), sampledE2e];
      }
      const updateMetrics = perfNowMs - lastMetricsAtRef.current >= 500;
      const sessionId = sessionIdRef.current;
      const reportStats = Boolean(sessionId
        && metadata.presentationTime - lastBrowserStatsSentAtRef.current >= 1000);
      if (updateMetrics || reportStats) {
        const callbackMetrics = calculateVideoMetrics(frameTimestampsRef.current);
        const presentationMetrics = calculatePresentationMetrics(presentedFramesRef.current);
        const nextMetrics: DriveVideoMetrics = {
          ...callbackMetrics,
          ...presentationMetrics,
          callbackFps: callbackMetrics.browserFps,
          browserFps: presentationMetrics.presentedFps ?? callbackMetrics.browserFps,
          e2eLatencyP50Ms: calculatePercentile(e2eSamplesRef.current, 0.5),
          e2eLatencyP95Ms: calculatePercentile(e2eSamplesRef.current, 0.95),
          e2eSamples: e2eSamplesRef.current.length,
        };
        // FPS/延迟徽标无需逐帧刷新：500ms 节流一次（#135）。
        if (updateMetrics) {
          lastMetricsAtRef.current = perfNowMs;
          setMetrics(nextMetrics);
        }
        if (sessionId && reportStats && nextMetrics.browserFps > 0) {
          lastBrowserStatsSentAtRef.current = metadata.presentationTime;
          collectBrowserInboundStats(peerRef.current)
            .then((inboundStats) => {
              const present = e2ePresentSamplesRef.current;
              const display = e2eDisplaySamplesRef.current;
              const late = lateSamplesRef.current;
              const quantum = quantumSamplesRef.current;
              return sendDriveWebRtcBrowserStats(sessionId, {
                browser_fps: nextMetrics.browserFps,
                browser_p95_frame_interval_ms: nextMetrics.p95FrameIntervalMs,
                e2e_latency_p50_ms: nextMetrics.e2eSamples > 0 ? nextMetrics.e2eLatencyP50Ms : undefined,
                e2e_latency_p95_ms: nextMetrics.e2eSamples > 0 ? nextMetrics.e2eLatencyP95Ms : undefined,
                e2e_samples: nextMetrics.e2eSamples,
                e2e_latency_max_ms: nextMetrics.e2eSamples > 0
                  ? Math.max(...e2eSamplesRef.current) : undefined,
                e2e_present_p50_ms: present.length ? calculatePercentile(present, 0.5) : undefined,
                e2e_present_p95_ms: present.length ? calculatePercentile(present, 0.95) : undefined,
                e2e_display_p50_ms: display.length ? calculatePercentile(display, 0.5) : undefined,
                e2e_display_p95_ms: display.length ? calculatePercentile(display, 0.95) : undefined,
                callback_late_p95_ms: late.length ? calculatePercentile(late, 0.95) : undefined,
                vsync_quantum_p95_ms: quantum.length ? calculatePercentile(quantum, 0.95) : undefined,
                ...inboundStats,
              });
            })
            .catch(() => undefined);
        }
      }
    };
    frameCallbackRef.current = video.requestVideoFrameCallback(onFrame);
  }, [diagnosticMode, readPixelStampE2e]);

  const start = useCallback(async () => {
    if (startInFlightRef.current) {
      return;
    }
    const attemptId = ++attemptIdRef.current;
    startInFlightRef.current = true;
    const isCurrentAttempt = () => mountedRef.current && attemptId === attemptIdRef.current;
    if (disabled) {
      startInFlightRef.current = false;
      setState('degraded');
      setStats((current) => ({ ...current, degraded: true }));
      return;
    }
    if (typeof RTCPeerConnection === 'undefined' && !peerConnectionFactory) {
      startInFlightRef.current = false;
      setState('degraded');
      setStats((current) => ({ ...current, degraded: true }));
      return;
    }

    if (retryTimerRef.current !== null) {
      window.clearTimeout(retryTimerRef.current);
      retryTimerRef.current = null;
    }
    // 重入前先关掉旧 peer：carOnline 抖动等路径会带旧连接再次 start()，
    // 旧 peer 不关会在后台维持 ICE/DTLS（泄漏）并占用视频元素流
    closePeer();
    setState('connecting');
    trackReceivedRef.current = false;
    try {
      const session = await createDriveWebRtcSession(clientIdRef.current);
      if (!isCurrentAttempt()) {
        startInFlightRef.current = false;
        return;
      }
      sessionIdRef.current = session.session_id;
      const peer = createPeer();
      if (!isCurrentAttempt()) {
        peer.close();
        startInFlightRef.current = false;
        return;
      }
      peerRef.current = peer;

      peer.addTransceiver?.('video', { direction: 'recvonly' });
      peer.onicecandidate = (event) => {
        if (!isCurrentAttempt()) return;
        if (event.candidate && sessionIdRef.current) {
          sendDriveWebRtcIce(sessionIdRef.current, event.candidate.toJSON()).catch(() => undefined);
        }
      };
      // 连接状态监控：Wi-Fi 抖动/锁屏/会话被其他页签抢占后，媒体路径死亡
      // 但没有任何信令通知本页——必须自己盯 connectionState 触发恢复。
      peer.onconnectionstatechange = () => {
        if (!isCurrentAttempt() || peerRef.current !== peer) return;
        const connectionState = peer.connectionState;
        if (connectionState === 'failed' || connectionState === 'closed') {
          recover(`connectionState=${connectionState}`);
        } else if (connectionState === 'disconnected') {
          if (disconnectTimerRef.current === null) {
            disconnectTimerRef.current = window.setTimeout(() => {
              disconnectTimerRef.current = null;
              if (peerRef.current === peer && peer.connectionState === 'disconnected') {
                recover('connectionState=disconnected');
              }
            }, disconnectGraceMs);
          }
        } else if (connectionState === 'connected' && disconnectTimerRef.current !== null) {
          window.clearTimeout(disconnectTimerRef.current);
          disconnectTimerRef.current = null;
        }
      };
      peer.ontrack = (event) => {
        if (!isCurrentAttempt()) return;
        const receiver = event.receiver as RTCRtpReceiver & {
          playoutDelayHint?: number;
          jitterBufferTarget?: number | null;
        };
        // 双通道压低接收端缓冲：playoutDelayHint 是旧 API（Chrome 可能忽略），
        // jitterBufferTarget=0 是标准替代；目标 = 帧到即播，最小化抖动缓冲时延
        if ('playoutDelayHint' in receiver) {
          receiver.playoutDelayHint = 0;
        }
        if ('jitterBufferTarget' in receiver) {
          try {
            receiver.jitterBufferTarget = 0;
          } catch {
            // 部分实现仅接受 null/有限正值，设置失败按原值运行
          }
        }
        trackReceivedRef.current = true;
        retryAttemptRef.current = 0;
        // track 静音 = 对端媒体包停止到达（车端编码器停摆/上行链路死亡），
        // 由看门狗在 muteRecoveryMs 后判定恢复；恢复到帧则取消。
        event.track.onmute = () => {
          mutedAtRef.current = Date.now();
        };
        event.track.onunmute = () => {
          mutedAtRef.current = 0;
        };
        if (negotiationTimerRef.current !== null) {
          window.clearTimeout(negotiationTimerRef.current);
          negotiationTimerRef.current = null;
        }
        if (videoRef.current) {
          videoRef.current.srcObject = event.streams[0] ?? new MediaStream([event.track]);
          videoRef.current.onloadeddata = () => {
            videoReadyRef.current = true;
            if (videoReadyTimerRef.current !== null) {
              window.clearTimeout(videoReadyTimerRef.current);
              videoReadyTimerRef.current = null;
            }
            if (mountedRef.current) {
              setVideoReady(true);
            }
          };
          scheduleFrameStats();
        }
        // 收到 track 但首帧迟迟不解码时，超时降级重试，避免黑屏且遮罩卡死
        videoReadyTimerRef.current = window.setTimeout(() => {
          if (!videoReadyRef.current) {
            setState('degraded');
            setStats((current) => ({ ...current, degraded: true }));
            closePeer();
            scheduleRetry();
          }
        }, videoReadyTimeoutMs);
        setState('connected');
      };

      const offer = await peer.createOffer();
      if (!isCurrentAttempt()) {
        peer.close();
        startInFlightRef.current = false;
        return;
      }
      await peer.setLocalDescription(offer);
      if (!isCurrentAttempt()) {
        peer.close();
        startInFlightRef.current = false;
        return;
      }
      await sendDriveWebRtcOffer(session.session_id, peer.localDescription?.sdp ?? offer.sdp ?? '');
      if (!isCurrentAttempt()) {
        startInFlightRef.current = false;
        return;
      }
      negotiationTimerRef.current = window.setTimeout(() => {
        if (!trackReceivedRef.current) {
          setState('degraded');
          setStats((current) => ({ ...current, degraded: true }));
          closePeer();
          scheduleRetry();
        }
      }, negotiationTimeoutMs);
      setStats((current) => ({ ...current, active: true, session_id: session.session_id, webrtc_available: true }));
      startInFlightRef.current = false;
    } catch (exc) {
      if (!isCurrentAttempt()) {
        startInFlightRef.current = false;
        return;
      }
      setError(exc instanceof Error ? exc.message : t('driveHooks.webRtcConnectFailed'));
      setState('degraded');
      setStats((current) => ({ ...current, degraded: true }));
      closePeer();
      scheduleRetry();
      startInFlightRef.current = false;
    }
  }, [closePeer, createPeer, disconnectGraceMs, disabled, negotiationTimeoutMs, peerConnectionFactory, recover, scheduleFrameStats, scheduleRetry, t, videoReadyTimeoutMs]);

  useEffect(() => {
    startRef.current = start;
  }, [start]);

  // 挂载/卸载生命周期：只负责 mountedRef 与最终清理，不随 carOnline 变化重建
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      attemptIdRef.current += 1;
      startInFlightRef.current = false;
      shouldRunRef.current = false;
      if (retryTimerRef.current !== null) {
        window.clearTimeout(retryTimerRef.current);
        retryTimerRef.current = null;
      }
      closePeer();
    };
  }, [closePeer]);

  // 视频固有分辨率跟随：<video> 元素由 VideoStream 常驻渲染，挂载时绑定一次；
  // 换流/分辨率变化（loadedmetadata/resize）刷新 videoSize，前端据此按原生像素显示
  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    const applyVideoSize = () => {
      if (video.videoWidth > 0 && video.videoHeight > 0) {
        setVideoSize({ width: video.videoWidth, height: video.videoHeight });
      }
    };
    video.addEventListener('loadedmetadata', applyVideoSize);
    video.addEventListener('resize', applyVideoSize);
    applyVideoSize();
    return () => {
      video.removeEventListener('loadedmetadata', applyVideoSize);
      video.removeEventListener('resize', applyVideoSize);
    };
  }, []);

  // carOnline 门控：null 视为未知→乐观启动；false 停止；true 启动。
  // 只在「应运行」状态真正翻转时才 start/stop，避免 null→true 触发整体重启竞态。
  useEffect(() => {
    const shouldRun = carOnline !== false;
    if (shouldRun && !shouldRunRef.current) {
      start();
    } else if (!shouldRun && shouldRunRef.current) {
      attemptIdRef.current += 1;
      startInFlightRef.current = false;
      if (retryTimerRef.current !== null) {
        window.clearTimeout(retryTimerRef.current);
        retryTimerRef.current = null;
      }
      closePeer();
    }
    shouldRunRef.current = shouldRun;
  }, [carOnline, closePeer, start]);

  useEffect(() => {
    if (!incomingSignal || incomingSignal.session_id !== sessionIdRef.current || !peerRef.current) {
      return;
    }
    if (incomingSignal.signal_type === 'answer' && incomingSignal.sdp) {
      peerRef.current.setRemoteDescription({ type: 'answer', sdp: incomingSignal.sdp }).catch((exc) => {
        setError(exc instanceof Error ? exc.message : t('driveHooks.setAnswerFailed'));
        setState('error');
      });
    }
    if (incomingSignal.signal_type === 'ice' && incomingSignal.candidate) {
      peerRef.current.addIceCandidate(incomingSignal.candidate).catch((exc) => {
        setError(exc instanceof Error ? exc.message : t('driveHooks.addIceCandidateFailed'));
        setState('error');
      });
    }
  }, [incomingSignal, t]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      getDriveWebRtcStats()
        .then(setStats)
        .catch(() => undefined);
    }, 1000);
    return () => window.clearInterval(timer);
  }, []);

  // 浏览器↔后端时钟锚：挂载即同步一次 + 周期刷新，供像素印章 e2e 换算。
  // 同步失败保持既有 offset（或 null），不打断视频；disabled（MJPEG 模式）无印章可读。
  useEffect(() => {
    if (disabled) return undefined;
    syncClock().catch(() => undefined);
    const timer = window.setInterval(() => {
      syncClock().catch(() => undefined);
    }, DRIVE_CLOCK_SYNC_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [disabled, syncClock]);

  // stats 镜像到 ref：recover/看门狗里读最新轮询结果做「被接管」判定，
  // 不经过 state 闭包（避免陈旧 session_id 误判）。
  useEffect(() => {
    statsRef.current = stats;
  }, [stats]);

  // 渲染降频检测：浏览器接收帧率正常但呈现帧率过低（后台标签/窗口遮挡/省电策略），
  // 持续 2 秒即告警，帮助用户识别 "source/sent/inbound 都 60fps 但画面卡顿" 的场景。
  useEffect(() => {
    const inbound = stats.inbound_fps ?? 0;
    const rendered = metrics.browserFps ?? 0;
    const connected = state === 'connected' && stats.peer_connection_state === 'connected';
    if (connected && inbound >= 50 && rendered > 0 && rendered < 40) {
      if (renderThrottleAtRef.current === null) {
        renderThrottleAtRef.current = performance.now();
      } else if (performance.now() - renderThrottleAtRef.current >= 2000) {
        setRenderThrottleDetected(true);
      }
    } else {
      renderThrottleAtRef.current = null;
      setRenderThrottleDetected(false);
    }
  }, [metrics.browserFps, stats.inbound_fps, stats.peer_connection_state, state]);

  // 中途卡死看门狗：只在页面可见且已成功出画后工作。
  // - track muted 超时：对端媒体包停止到达（车端停摆/链路单通）；
  // - 渲染帧停止超时：传输看似正常但解码卡住（等关键帧等不到）。
  // 后台标签 rVFC 不触发、track 可能静音，属于正常现象，必须跳过。
  useEffect(() => {
    const timer = window.setInterval(() => {
      if (document.visibilityState !== 'visible') return;
      if (!trackReceivedRef.current || !videoReadyRef.current) return;
      const peer = peerRef.current;
      if (!peer || peer.connectionState !== 'connected') return;
      if (mutedAtRef.current > 0 && Date.now() - mutedAtRef.current >= muteRecoveryMs) {
        recover('track muted');
        return;
      }
      if (
        lastPresentationAtRef.current > 0
        && performance.now() - lastPresentationAtRef.current >= stallRecoveryMs
      ) {
        recover('render stall');
      }
    }, watchdogIntervalMs);
    return () => window.clearInterval(timer);
  }, [muteRecoveryMs, recover, stallRecoveryMs, watchdogIntervalMs]);

  // 回到前台时重置渲染/静音时钟：后台期间 rVFC 停止是正常现象，
  // 不重置的话切回页面的第一秒会被看门狗误判为卡死。
  // 同时请求屏幕常亮 WakeLock，减少移动端/笔记本因息屏或省电策略降频。
  useEffect(() => {
    const releaseWakeLock = () => {
      if (wakeLockRef.current) {
        wakeLockRef.current.release().catch(() => undefined);
        wakeLockRef.current = null;
      }
    };
    const requestWakeLock = async () => {
      if (!('wakeLock' in navigator) || wakeLockRef.current) return;
      try {
        wakeLockRef.current = await (navigator as Navigator & { wakeLock: { request: (type: string) => Promise<WakeLockSentinel> } }).wakeLock.request('screen');
        wakeLockRef.current.addEventListener('release', () => {
          wakeLockRef.current = null;
        });
      } catch {
        // 浏览器不支持或用户拒绝：静默失败，不影响视频
      }
    };
    const onVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        lastPresentationAtRef.current = performance.now();
        mutedAtRef.current = 0;
        if (state === 'connected') {
          requestWakeLock();
        }
      } else {
        releaseWakeLock();
      }
    };
    document.addEventListener('visibilitychange', onVisibilityChange);
    if (document.visibilityState === 'visible' && state === 'connected') {
      requestWakeLock();
    }
    return () => {
      document.removeEventListener('visibilitychange', onVisibilityChange);
      releaseWakeLock();
    };
  }, [state]);

  return useMemo(() => ({
    videoRef,
    state,
    stats,
    metrics,
    error,
    videoReady,
    videoSize,
    renderThrottleDetected,
    sessionId: sessionIdRef.current,
    reconnect: start,
  }), [error, metrics, renderThrottleDetected, start, state, stats, videoReady, videoSize]);
};
