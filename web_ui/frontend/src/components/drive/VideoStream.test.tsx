import '@testing-library/jest-dom/vitest';
import React from 'react';
import { act, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
  DRIVE_VIDEO_ASPECT_RATIO,
  DRIVE_VIDEO_MJPEG_FALLBACK_DELAY_MS,
  DRIVE_VIDEO_MJPEG_FIRST_FRAME_TIMEOUT_MS,
  DRIVE_VIDEO_MIN_WIDTH_PX,
  VideoStream,
} from './VideoStream';
import { useDriveWebRtcVideo } from '../../hooks/useDriveWebRtcVideo';

vi.mock('../../hooks/useDriveWebRtcVideo', () => ({
  useDriveWebRtcVideo: vi.fn(),
}));

const mockWebRtc = vi.mocked(useDriveWebRtcVideo);

const connectedState = () => ({
  videoRef: { current: null },
  state: 'connected' as const,
  stats: {
    active: true,
    session_id: 'session-1',
    webrtc_available: true,
    source_fps: 60,
    sent_fps: 59,
    browser_fps: 58,
    browser_p95_frame_interval_ms: 24,
    disconnect_count: 0,
    transport: 'webrtc' as const,
    degraded: false,
  },
  metrics: { browserFps: 58, p95FrameIntervalMs: 24, e2eLatencyP50Ms: 18, e2eLatencyP95Ms: 26, e2eSamples: 120 },
  error: null,
  videoReady: true,
  videoSize: null,
  renderThrottleDetected: false,
  sessionId: 'session-1',
  reconnect: vi.fn(),
});

const degradedState = () => ({
  videoRef: { current: null },
  state: 'degraded' as const,
  stats: {
    active: true,
    session_id: 'session-1',
    webrtc_available: true,
    source_fps: 0,
    sent_fps: 0,
    browser_fps: 0,
    browser_p95_frame_interval_ms: 0,
    disconnect_count: 0,
    transport: 'webrtc' as const,
    degraded: true,
  },
  metrics: { browserFps: 0, p95FrameIntervalMs: 0, e2eLatencyP50Ms: 0, e2eLatencyP95Ms: 0, e2eSamples: 0 },
  error: null,
  videoReady: false,
  videoSize: null,
  renderThrottleDetected: false,
  sessionId: 'session-1',
  reconnect: vi.fn(),
});

beforeEach(() => {
  vi.useRealTimers();
  vi.unstubAllEnvs();
  mockWebRtc.mockReturnValue(connectedState());
  // /drive/stats 常驻轮询的默认桩：保持单测封闭（不真实请求本机后端）
  vi.stubGlobal('fetch', vi.fn(async () => ({
    json: async () => ({
      online: true,
      fps: 0,
      car_ws_connected: true,
      last_seen_age_sec: 0,
      car_takeovers_10s: 0,
      multi_car_warning: false,
    }),
  })));
});

describe('VideoStream', () => {
  it('默认渲染 WebRTC video 与 FPS 指标（e2e 采样存在时徽标显示端到端时延）', () => {
    render(<VideoStream />);

    expect(screen.getByText('WebRTC')).toBeInTheDocument();
    expect(screen.getByText('58')).toBeInTheDocument();
    expect(screen.getByText('26ms')).toBeInTheDocument();
    expect(screen.getByText('E2E')).toBeInTheDocument();
    expect(screen.queryByText('P95 24ms')).not.toBeInTheDocument();
    expect(screen.queryByText('源 60')).not.toBeInTheDocument();
    expect(screen.queryByText('发 59')).not.toBeInTheDocument();
    expect(screen.getByLabelText('WebRTC 摄像头画面')).toHaveClass('opacity-100');
    expect(screen.getByAltText('摄像头画面')).toHaveClass('opacity-0');
  });

  it('画面比例锁定 4:3、宽度随容器拉伸铺满（仅保留 320px 下限，#703）', () => {
    const { container } = render(<VideoStream />);
    const box = container.firstElementChild as HTMLElement;
    expect(box.style.aspectRatio).toBe(DRIVE_VIDEO_ASPECT_RATIO);
    expect(box.style.width).toBe('100%');
    expect(box.style.minWidth).toBe(`${DRIVE_VIDEO_MIN_WIDTH_PX}px`);
    expect(box.style.maxWidth).toBe('');
    expect(box.style.height).toBe('auto');
  });

  it('FPS 提示区分合成提交与回调漏采', () => {
    const state = connectedState();
    mockWebRtc.mockReturnValue({
      ...state,
      metrics: {
        ...state.metrics, browserFps: 60, presentedFps: 60, callbackFps: 30, missedCallbacks: 30,
      },
    });
    render(<VideoStream />);
    expect(screen.getByText('60')).toBeInTheDocument();
    const title = screen.getByText('FPS').parentElement?.getAttribute('title');
    expect(title).toContain('提交合成 60.0fps');
    expect(title).toContain('回调 30.0fps');
    expect(title).toContain('漏采回调 30 次');
    expect(title).toContain('回调间隔 P95');
  });

  it('元数据不可用时 FPS 提示注明回调计数回退', () => {
    render(<VideoStream />);
    const title = screen.getByText('FPS').parentElement?.getAttribute('title');
    expect(title).toContain('无有效 presentedFrames 对照');
    expect(title).toContain('FPS 使用视频回调计数');
  });

  it('拿到视频固有分辨率后比例跟随流、宽度仍随容器拉伸', () => {
    mockWebRtc.mockReturnValue({
      ...connectedState(),
      videoSize: { width: 1280, height: 960 },
    });
    const { container } = render(<VideoStream />);
    const box = container.firstElementChild as HTMLElement;
    expect(box.style.aspectRatio).toBe('1280 / 960');
    expect(box.style.maxWidth).toBe('');
    expect(box.style.minWidth).toBe(`${DRIVE_VIDEO_MIN_WIDTH_PX}px`);
  });

  it('非全屏画面高度按屏幕高度钳制（70vh），任何屏幕完整可见（#708）', () => {
    const { container } = render(<VideoStream />);
    const box = container.firstElementChild as HTMLElement;
    expect(box.style.maxHeight).toBe('70vh');
    expect(box.style.aspectRatio).toBe(DRIVE_VIDEO_ASPECT_RATIO);
  });

  it('全屏模式忽略原生像素钳制并铺满容器', () => {
    mockWebRtc.mockReturnValue({
      ...connectedState(),
      videoSize: { width: 1280, height: 960 },
    });
    const { container } = render(<VideoStream fullscreen />);
    const box = container.firstElementChild as HTMLElement;
    expect(box.style.width).toBe('100%');
    expect(box.style.height).toBe('100%');
    expect(box.style.maxWidth).toBe('');
    expect(box.style.aspectRatio).toBe('');
  });

  it('内容帧率与呈现帧率显著不一致时 FPS 徽标加 C 标记并给出内容帧率提示', () => {
    mockWebRtc.mockReturnValue({
      ...connectedState(),
      stats: { ...connectedState().stats, source_fps: 30 },
      metrics: { ...connectedState().metrics, browserFps: 58 },
    });
    render(<VideoStream />);

    expect(screen.getByText('C')).toBeInTheDocument();
    const title = screen.getByText('FPS').parentElement?.getAttribute('title');
    expect(title).toContain('内容帧率 30.0fps');
  });

  it('WebRTC 连接时通过 onLatencyChange 回传 P95 延迟', () => {
    const onLatencyChange = vi.fn();
    render(<VideoStream onLatencyChange={onLatencyChange} />);

    expect(onLatencyChange).toHaveBeenCalledWith(26);
  });

  it('有真实 e2e 采样时徽标显示端到端时延并带 E2E 标记', () => {
    render(<VideoStream />);

    expect(screen.getByText('26ms')).toBeInTheDocument();
    expect(screen.getByText('E2E')).toBeInTheDocument();
    expect(screen.queryByText('24ms')).not.toBeInTheDocument();
  });

  it('日常 E2E 提示明确抽样不保证首次呈现', () => {
    vi.stubEnv('VITE_DRIVE_WEBRTC_DIAGNOSTIC', '0');
    const warnSpy = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    try {
      render(<VideoStream />);
      expect(screen.getByText('E2E').getAttribute('title')).toContain('15Hz');
      expect(screen.getByText('E2E').getAttribute('title')).toContain('不保证首次呈现');
      expect(warnSpy).not.toHaveBeenCalled();
    } finally {
      warnSpy.mockRestore();
    }
  });

  it('诊断 E2E 提示明确逐帧读取存在开销', () => {
    vi.stubEnv('VITE_DRIVE_WEBRTC_DIAGNOSTIC', '1');
    render(<VideoStream />);
    expect(screen.getByText('E2E').getAttribute('title')).toContain('逐帧');
    expect(screen.getByText('E2E').getAttribute('title')).toContain('读回开销');
  });

  it('无真实 e2e 采样时徽标回退 p95 帧间隔且不带 E2E 标记', () => {
    mockWebRtc.mockReturnValue({
      ...connectedState(),
      metrics: { browserFps: 58, p95FrameIntervalMs: 24, e2eLatencyP50Ms: 0, e2eLatencyP95Ms: 0, e2eSamples: 0 },
    });
    render(<VideoStream />);

    expect(screen.getByText('24ms')).toBeInTheDocument();
    expect(screen.queryByText('E2E')).not.toBeInTheDocument();
  });

  it('WebRTC 降级后在 fallback 延迟前 video 透明、MJPEG 可见', () => {
    vi.useFakeTimers();
    mockWebRtc.mockReturnValue(degradedState());

    render(<VideoStream />);

    expect(screen.getByLabelText('WebRTC 摄像头画面')).toHaveClass('opacity-0');
    expect(screen.getByAltText('摄像头画面')).toHaveClass('opacity-100');
    expect(screen.queryByText('非 60FPS 验收路径')).not.toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(DRIVE_VIDEO_MJPEG_FALLBACK_DELAY_MS - 1);
    });

    expect(screen.getByLabelText('WebRTC 摄像头画面')).toHaveClass('opacity-0');
    expect(screen.getByAltText('摄像头画面')).toHaveClass('opacity-100');
    vi.useRealTimers();
  });

  it('WebRTC 超过 fallback 延迟后 video 透明、MJPEG 可见且显示降级标签', () => {
    vi.useFakeTimers();
    mockWebRtc.mockReturnValue(degradedState());

    render(<VideoStream />);

    act(() => {
      vi.advanceTimersByTime(DRIVE_VIDEO_MJPEG_FALLBACK_DELAY_MS);
    });

    expect(screen.getByAltText('摄像头画面')).toHaveClass('opacity-100');
    expect(screen.getByLabelText('WebRTC 摄像头画面')).toHaveClass('opacity-0');
    expect(screen.getByText('非 60FPS 验收路径')).toBeInTheDocument();
    vi.useRealTimers();
  });

  it('fallback 后 WebRTC 重试成功会切回 video 覆盖 MJPEG', () => {
    vi.useFakeTimers();
    mockWebRtc.mockReturnValue(degradedState());
    const { rerender } = render(<VideoStream />);

    act(() => {
      vi.advanceTimersByTime(DRIVE_VIDEO_MJPEG_FALLBACK_DELAY_MS);
    });
    expect(screen.getByAltText('摄像头画面')).toHaveClass('opacity-100');

    mockWebRtc.mockReturnValue(connectedState());
    // VideoStream 已 memo：需用变化的 props 触发重渲染（生产中 hook 内部 setState
    // 自会触发重渲染，这里 hook 被 mock，状态翻转只能由父级重渲染带入）
    rerender(<VideoStream clientId="retry-2" />);

    // WebRTC 立即开始渐入
    expect(screen.getByLabelText('WebRTC 摄像头画面')).toHaveClass('opacity-100');
    // MJPEG 还在等待 500ms 延迟，等 WebRTC 完全显示后才开始淡出
    expect(screen.getByAltText('摄像头画面')).toHaveClass('opacity-100');
    expect(screen.queryByText('非 60FPS 验收路径')).not.toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(screen.getByAltText('摄像头画面')).toHaveClass('opacity-0');
    vi.useRealTimers();
  });

  it('mjpeg 模式直接显示 MJPEG 降级且不渲染 WebRTC video', () => {
    render(<VideoStream transport="mjpeg" />);

    expect(screen.getByText('MJPEG')).toBeInTheDocument();
    expect(screen.getByText('非 60FPS 验收路径')).toBeInTheDocument();
    expect(screen.queryByLabelText('WebRTC 摄像头画面')).not.toBeInTheDocument();
    expect(screen.getByAltText('摄像头画面')).toBeInTheDocument();
  });

  it('MJPEG 首帧超时后自动重试', async () => {
    vi.useFakeTimers();
    mockWebRtc.mockReturnValue(degradedState());
    vi.stubGlobal('fetch', vi.fn(async () => ({
      json: async () => ({ online: true, fps: 0, car_ws_connected: true, last_seen_age_sec: 0 }),
    })));

    render(<VideoStream transport="mjpeg" />);

    // 首帧超时前仍显示连接中
    await act(async () => {
      vi.advanceTimersByTime(DRIVE_VIDEO_MJPEG_FIRST_FRAME_TIMEOUT_MS - 1);
    });
    expect(screen.getByText('正在连接摄像头...')).toBeInTheDocument();

    // 超时后按 onError 同路进入 error
    await act(async () => {
      vi.advanceTimersByTime(1);
    });
    expect(screen.getByText('摄像头未连接')).toBeInTheDocument();

    // 2 秒后重试回到 loading
    await act(async () => {
      vi.advanceTimersByTime(2000);
    });
    expect(screen.getByText('正在连接摄像头...')).toBeInTheDocument();

    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('多车端抢占告警：stats 返回 multi_car_warning 时渲染告警横幅', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({
      json: async () => ({
        online: true,
        fps: 1,
        car_ws_connected: true,
        last_seen_age_sec: 0,
        car_takeovers_10s: 12,
        multi_car_warning: true,
      }),
    })));

    render(<VideoStream />);

    await waitFor(() => {
      expect(screen.getByText('多个车端进程抢占连接：关闭多余的 manage.py drive 进程，等待自动恢复')).toBeInTheDocument();
    });
    vi.unstubAllGlobals();
  });

  it('车端离线且超过 fallback 延迟后显示 DriveApiBridge 连接诊断', async () => {
    vi.useFakeTimers();
    mockWebRtc.mockReturnValue({
      videoRef: { current: null },
      state: 'degraded',
      stats: {
        active: false,
        session_id: null,
        webrtc_available: false,
        source_fps: 0,
        sent_fps: 0,
        browser_fps: 0,
        browser_p95_frame_interval_ms: 0,
        disconnect_count: 0,
        transport: 'webrtc',
        degraded: true,
      },
      metrics: { browserFps: 0, p95FrameIntervalMs: 0, e2eLatencyP50Ms: 0, e2eLatencyP95Ms: 0, e2eSamples: 0 },
      error: null,
      videoReady: false,
      videoSize: null,
      renderThrottleDetected: false,
      sessionId: null,
      reconnect: vi.fn(),
    });
    vi.stubGlobal('fetch', vi.fn(async () => ({
      json: async () => ({ online: false, fps: 0, car_ws_connected: false, last_seen_age_sec: null }),
    })));

    render(<VideoStream />);
    await act(async () => {
      vi.advanceTimersByTime(DRIVE_VIDEO_MJPEG_FALLBACK_DELAY_MS);
    });
    vi.useRealTimers();

    await waitFor(() => {
      expect(screen.getByText('车端离线：等待 DriveApiBridge 连接到 /api/drive/ws?role=car')).toBeInTheDocument();
    });
    vi.unstubAllGlobals();
  });
});
