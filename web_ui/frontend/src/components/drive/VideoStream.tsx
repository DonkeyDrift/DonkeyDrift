import React, { useEffect, useState, useRef } from 'react';
import { API_URL, getDriveVideoTransport, type DriveVideoTransport } from '../../services/api';
import { AlertTriangle, Wifi, WifiOff } from 'lucide-react';
import { useDriveWebRtcVideo } from '../../hooks/useDriveWebRtcVideo';
import type { WebRtcSignal } from '../../hooks/useDriveWebsocket';
import { useTranslation } from '@/i18n';

export const DRIVE_VIDEO_MJPEG_FALLBACK_DELAY_MS = 3000;
export const DRIVE_VIDEO_MJPEG_FIRST_FRAME_TIMEOUT_MS = 5000;
// 画面比例：未知时回退 4:3（车端相机 320×240）；拿到视频固有分辨率后跟随实际比例
export const DRIVE_VIDEO_ASPECT_RATIO = '4 / 3';
// 显示尺寸下限：320px ↔ 320×240 原生分辨率。上限不在组件内钳制：
// 画面随视频列拉伸铺满、左右与下方 Tub Manager 等区域对齐（#703 确认最终形态），
// 全屏时由 fullscreen 分支撑满调用方容器。
export const DRIVE_VIDEO_MIN_WIDTH_PX = 320;

interface VideoStreamProps {
  className?: string;
  incomingSignal?: WebRtcSignal | null;
  transport?: DriveVideoTransport;
  clientId?: string;
  onLatencyChange?: (latencyMs: number) => void;
  /** 视频 object-fit：'contain' 完整显示（可能留黑边），'cover' 填满容器并裁边放大 */
  objectFit?: 'contain' | 'cover';
  /** 全屏铺满：忽略原生像素钳制，容器撑满父级（object-fit 决定信箱黑边） */
  fullscreen?: boolean;
}

// React.memo：DrivePage 的转向/油门显示 state 以 20Hz 更新会重渲染整页，
// 视频 subtree（WebRTC <video> + 徽标）props 稳定，memo 掉这批无效重渲染
export const VideoStream = React.memo(function VideoStream({
  className = '',
  incomingSignal = null,
  transport,
  clientId,
  onLatencyChange,
  objectFit = 'contain',
  fullscreen = false,
}: VideoStreamProps) {
  const { t } = useTranslation();
  const [status, setStatus] = useState<'loading' | 'connected' | 'error'>('loading');
  const [retryCount, setRetryCount] = useState(0);
  const [mjpegFps, setMjpegFps] = useState(0);
  const [carOnline, setCarOnline] = useState<boolean | null>(null);
  const [mjpegFallbackAllowed, setMjpegFallbackAllowed] = useState(false);
  const [multiCarWarning, setMultiCarWarning] = useState(false);
  const imgRef = useRef<HTMLImageElement>(null);
  const retryTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const fallbackTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const mjpegFadeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const mjpegFirstFrameTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const prevWebRtcVisibleRef = useRef(false);
  const selectedTransport = transport ?? getDriveVideoTransport();
  const forceMjpeg = selectedTransport === 'mjpeg';
  const diagnosticMode = import.meta.env.VITE_DRIVE_WEBRTC_DIAGNOSTIC === '1';
  const { videoRef, state, stats, metrics, videoReady, videoSize, renderThrottleDetected } = useDriveWebRtcVideo({ incomingSignal, disabled: forceMjpeg, clientId, carOnline });

  const streamUrl = `${API_URL}/drive/video`;
  const [mjpegSrc, setMjpegSrc] = useState<string | undefined>(streamUrl);
  const mjpegSrcTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // 浮层阴影走语义 shadow-lg（--shadow-lg）：Apple 扁平浮层阴影（深/浅各有取值）
  const webRtcConnected = state === 'connected' && !stats.degraded;
  const webRtcVisible = webRtcConnected && videoReady;
  const degraded = forceMjpeg || mjpegFallbackAllowed;
  const [mjpegVisible, setMjpegVisible] = useState(!webRtcVisible);
  const browserFps = Math.round(metrics.browserFps || stats.browser_fps || 0);
  const fpsTooltip = metrics.presentedFps !== undefined
    ? t('driveViz.fpsPresentedTooltip', {
      presented: metrics.presentedFps.toFixed(1),
      callback: (metrics.callbackFps ?? 0).toFixed(1),
      missed: metrics.missedCallbacks ?? 0,
      interval: metrics.p95FrameIntervalMs.toFixed(1),
    })
    : t('driveViz.fpsCallbackTooltip', { interval: metrics.p95FrameIntervalMs.toFixed(1) });
  // 徽标显示像素印章采样，缺失时使用浏览器 captureTime 估计；
  // 日常抽样不保证首次呈现，逐帧诊断保留内容去重测量；
  // 比例跟随视频固有宽高比（模拟器预览可能 16:9 或高分辨率 4:3），未知前回退 4:3
  const displayAspectRatio = videoSize
    ? `${videoSize.width} / ${videoSize.height}`
    : DRIVE_VIDEO_ASPECT_RATIO;
  // 内容帧率（源出帧）与呈现帧率显著不一致 = 轨道在补重复帧（如模拟器只出 60
  // 而声明 120）：徽标加 C 标记并把内容帧率写进悬停提示，不把补帧误当真实帧率
  const sourceFps = Number(stats.source_fps) || 0;
  const fpsDiverges = webRtcConnected && sourceFps > 0 && Math.abs(browserFps - sourceFps) > 5;
  // 徽标优先显示真实端到端时延：rVFC captureTime 通路（浏览器原生）优先，
  // 浏览器不提供时走像素印章兜底（帧内嵌车端捕获时刻，经双段时钟对齐）；
  // 两者皆无时回退旧的 p95 帧间隔（帧到达节奏，非时延，仅作降级参考）
  const e2eP95Ms = metrics.e2eLatencyP95Ms || stats.e2e_latency_p95_ms || 0;
  const hasTrueE2e = e2eP95Ms > 0 && (metrics.e2eSamples > 0 || (stats.e2e_samples ?? 0) > 0);
  const latencyMs = Math.round(hasTrueE2e ? e2eP95Ms : metrics.p95FrameIntervalMs || stats.browser_p95_frame_interval_ms || 0);

  const resetRetry = () => {
    if (retryTimerRef.current) {
      clearTimeout(retryTimerRef.current);
      retryTimerRef.current = null;
    }
  };

  const resetFallbackTimer = () => {
    if (fallbackTimerRef.current) {
      clearTimeout(fallbackTimerRef.current);
      fallbackTimerRef.current = null;
    }
  };

  const scheduleRetry = () => {
    resetRetry();
    retryTimerRef.current = setTimeout(() => {
      setRetryCount((c) => c + 1);
    }, 2000);
  };

  useEffect(() => {
    setStatus('loading');
    return () => resetRetry();
  }, [retryCount]);

  // MJPEG 首帧超时：后端无首帧时 <img> 既不 onLoad 也不 onError，会永远停在 loading；
  // 超时后按 onError 同路重试（retryCount++ 重挂载 <img>），避免卡死。
  useEffect(() => {
    if (status !== 'loading') {
      return;
    }
    mjpegFirstFrameTimerRef.current = setTimeout(() => {
      mjpegFirstFrameTimerRef.current = null;
      setStatus('error');
      resetRetry();
      retryTimerRef.current = setTimeout(() => {
        setRetryCount((c) => c + 1);
      }, 2000);
    }, DRIVE_VIDEO_MJPEG_FIRST_FRAME_TIMEOUT_MS);
    return () => {
      if (mjpegFirstFrameTimerRef.current) {
        clearTimeout(mjpegFirstFrameTimerRef.current);
        mjpegFirstFrameTimerRef.current = null;
      }
    };
  }, [status]);

  useEffect(() => {
    if (forceMjpeg) {
      resetFallbackTimer();
      return;
    }
    if (webRtcVisible) {
      resetFallbackTimer();
      setMjpegFallbackAllowed(false);
      return;
    }
    if (!fallbackTimerRef.current) {
      fallbackTimerRef.current = setTimeout(() => {
        fallbackTimerRef.current = null;
        setMjpegFallbackAllowed(true);
      }, DRIVE_VIDEO_MJPEG_FALLBACK_DELAY_MS);
    }
    return () => undefined;
  }, [forceMjpeg, webRtcVisible]);

  useEffect(() => resetFallbackTimer, []);

  useEffect(() => {
    const wasVisible = prevWebRtcVisibleRef.current;
    if (webRtcVisible && !wasVisible) {
      // WebRTC 刚连上：等它完全渐入（500ms）后再淡出 MJPEG，避免中间 Gap 闪烁
      mjpegFadeTimerRef.current = setTimeout(() => {
        setMjpegVisible(false);
      }, 500);
    } else if (!webRtcVisible) {
      if (mjpegFadeTimerRef.current) {
        clearTimeout(mjpegFadeTimerRef.current);
        mjpegFadeTimerRef.current = null;
      }
      if (mjpegSrcTimerRef.current) {
        clearTimeout(mjpegSrcTimerRef.current);
        mjpegSrcTimerRef.current = null;
      }
      setMjpegVisible(true);
      setMjpegSrc(streamUrl);
    }
    prevWebRtcVisibleRef.current = webRtcVisible;
    return () => {
      if (mjpegFadeTimerRef.current) {
        clearTimeout(mjpegFadeTimerRef.current);
        mjpegFadeTimerRef.current = null;
      }
    };
  }, [webRtcVisible, streamUrl]);

  // MJPEG 淡出动画完成后彻底断开 src，避免在 WebRTC 显示期间仍后台解码/占用带宽
  useEffect(() => {
    if (!mjpegVisible && mjpegSrc) {
      mjpegSrcTimerRef.current = setTimeout(() => {
        mjpegSrcTimerRef.current = null;
        setMjpegSrc(undefined);
      }, 500);
    } else if (mjpegVisible && !mjpegSrc) {
      setMjpegSrc(streamUrl);
    }
    return () => {
      if (mjpegSrcTimerRef.current) {
        clearTimeout(mjpegSrcTimerRef.current);
        mjpegSrcTimerRef.current = null;
      }
    };
  }, [mjpegVisible, mjpegSrc, streamUrl]);

  // 车端在线状态与多车端抢占告警：不依赖降级状态常驻轮询
  // （WebRTC 正常时也需要 carOnline 供其心跳判断、multi_car_warning 提示多开）
  useEffect(() => {
    let mounted = true;
    const loadStats = async () => {
      try {
        const response = await fetch(`${API_URL}/drive/stats`);
        const data = await response.json();
        if (mounted) {
          setMjpegFps(Number(data.fps) || 0);
          setCarOnline(Boolean(data.online));
          setMultiCarWarning(Boolean(data.multi_car_warning));
        }
      } catch {
        if (mounted) {
          setMjpegFps(0);
        }
      }
    };

    loadStats();
    const timer = setInterval(loadStats, 1000);
    return () => {
      mounted = false;
      clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    onLatencyChange?.(latencyMs);
  }, [latencyMs, onLatencyChange]);

  // 无本地或后端 E2E 样本时才提示，避免后端上报尚未到达时误报。
  useEffect(() => {
    if (webRtcConnected && !hasTrueE2e) {
      console.warn(
        '[drive-webrtc] 当前徽章显示的是帧间隔而非真实 E2E 时延。' +
        '像素时间戳测量需车端启用 DRIVE_WEBRTC_FRAME_STAMP=1；逐帧诊断还需前端 VITE_DRIVE_WEBRTC_DIAGNOSTIC=1。',
      );
    }
  }, [hasTrueE2e, webRtcConnected]);

  const statusMeta = (() => {
    if (forceMjpeg) {
      return { icon: Wifi, text: t('driveViz.transportMjpeg'), color: 'text-amber-400', pulse: false };
    }
    if (webRtcConnected) {
      return { icon: Wifi, text: t('driveViz.transportWebRtc'), color: 'text-emerald-400', pulse: false };
    }
    if (!degraded) {
      return { icon: Wifi, text: t('driveViz.connecting'), color: 'text-zinc-400', pulse: true };
    }
    switch (status) {
      case 'connected':
        return { icon: Wifi, text: t('driveViz.mjpegFallback'), color: 'text-amber-400', pulse: false };
      case 'loading':
        return { icon: Wifi, text: t('driveViz.connecting'), color: 'text-zinc-400', pulse: true };
      case 'error':
      default:
        return { icon: WifiOff, text: t('driveViz.disconnected'), color: 'text-red-400', pulse: false };
    }
  })();
  const StatusIcon = statusMeta.icon;

  return (
    <div
      className={`relative bg-zinc-950 overflow-hidden ${className}`}
      style={fullscreen
        ? { width: '100%', height: '100%' }
        : {
            // 高度固定走 aspectRatio；height:auto 防调用方传入 h-full 之类把比例顶掉
            aspectRatio: displayAspectRatio,
            width: '100%',
            minWidth: DRIVE_VIDEO_MIN_WIDTH_PX,
            // 适配屏幕高度（#708）：画面高度随视口走、最多占屏高 70%，任何屏幕都完整可见；
            // 高度受限时配合 object-fit:contain 完整显示、不裁切不变形
            maxHeight: '70vh',
            height: 'auto',
          }}
    >
      {/* 摄像头未连接时不画四角取景框，仅靠容器圆角呈现干净外框 */}

      <div className="absolute top-2 left-2 z-30 flex items-start gap-2">
        <div className="rounded-md border border-white/10 bg-zinc-900/85 px-2 py-1 text-center shadow-lg min-w-[4.5rem]">
          <div className={`text-xs leading-none flex items-center justify-center gap-1 ${statusMeta.color}`}>
            <StatusIcon className={`w-3 h-3 ${statusMeta.pulse ? 'animate-pulse motion-reduce:animate-none' : ''}`} />
            {statusMeta.text}
          </div>
          <div className="text-base font-mono leading-tight text-cyan-400">
            {latencyMs > 0 ? `${latencyMs}ms` : '-'}
            {hasTrueE2e && (
              <span
                className="ml-1 text-[10px] text-zinc-400"
                title={t(diagnosticMode ? 'driveViz.e2eDiagnosticTooltip' : 'driveViz.e2eSampledTooltip')}
              >E2E</span>
            )}
            {diagnosticMode && <span className="ml-1 text-[10px] text-amber-400">{t('driveViz.diagnostic')}</span>}
          </div>
        </div>
        {degraded && (
          <span className="rounded bg-amber-400/10 px-2 py-0.5 text-xs text-amber-300">
            {t('driveViz.non60FpsPath')}
          </span>
        )}
        {renderThrottleDetected && (
          <span className="rounded bg-red-400/10 px-2 py-0.5 text-xs text-red-300" title={t('driveViz.renderThrottleTooltip')}>
            {t('driveViz.renderThrottle')}
          </span>
        )}
      </div>
      <div
        className="absolute right-2 top-2 z-30 rounded-md border border-white/10 bg-zinc-900/85 px-2 py-1 text-center shadow-lg"
        title={[
          webRtcConnected ? fpsTooltip : null,
          fpsDiverges ? t('driveViz.fpsContentTooltip', { content: sourceFps.toFixed(1) }) : null,
        ].filter(Boolean).join(' ') || undefined}
      >
        <div className="text-xs text-zinc-400 uppercase leading-none">FPS</div>
        <div className="text-base font-mono leading-tight text-cyan-400">
          {webRtcConnected ? browserFps : mjpegFps}
          {fpsDiverges && <span className="ml-1 text-[10px] text-cyan-500/80">C</span>}
        </div>
      </div>
      {/* 多车端抢占告警：10 秒内车端槽位多次易主 = 多个 manage.py drive 互踢 */}
      {multiCarWarning && (
        <div className="absolute inset-x-2 bottom-2 z-40 flex items-center gap-2 rounded-md border border-red-400/30 bg-red-950/70 px-3 py-2 text-xs text-red-200 shadow-lg backdrop-blur-md">
          <AlertTriangle className="h-4 w-4 shrink-0 animate-pulse motion-reduce:animate-none" aria-hidden />
          <span>{t('driveViz.multiCarWarning')}</span>
        </div>
      )}
      {/* MJPEG 层：始终预加载，WebRTC 完全显示后才淡出，避免中间 Gap 闪烁 */}
      <img
        key={retryCount}
        ref={imgRef}
        src={mjpegSrc}
        alt={t('driveViz.cameraFeedAlt')}
        onLoad={() => setStatus('connected')}
        onError={() => {
          setStatus('error');
          scheduleRetry();
        }}
        className={`absolute inset-0 w-full h-full ${objectFit === 'cover' ? 'object-cover' : 'object-contain'} transition-opacity duration-500 ${mjpegVisible ? 'opacity-100' : 'opacity-0'}`}
      />
      {/* WebRTC 层：覆盖在 MJPEG 上方，首帧就绪后先渐入，完全显示后 MJPEG 再淡出 */}
      {!forceMjpeg && (
        <video
          ref={videoRef}
          aria-label={t('driveViz.webrtcFeedLabel')}
          autoPlay
          playsInline
          muted
          disablePictureInPicture
          className={`absolute inset-0 w-full h-full ${objectFit === 'cover' ? 'object-cover' : 'object-contain'} transition-opacity duration-500 ${
            webRtcVisible ? 'opacity-100 z-10' : 'opacity-0 pointer-events-none'
          }`}
        />
      )}
      {!webRtcVisible && status !== 'connected' && (
        <div className="absolute inset-0 flex items-center justify-center bg-zinc-950/80 pointer-events-none z-20">
          <div className="text-center text-zinc-500 text-sm">
            {carOnline === false
              ? t('driveViz.carOfflineWaiting')
              : status === 'loading' ? t('driveViz.connectingCamera') : t('driveViz.cameraNotConnected')}
          </div>
        </div>
      )}
    </div>
  );
});
