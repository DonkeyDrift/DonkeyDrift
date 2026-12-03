import { act, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useSimCollectJob } from './useSimCollectJob';

vi.mock('@/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock('../services/api', () => ({
  createSimCollectEventStream: vi.fn(),
  getApiErrorMessage: vi.fn((error: unknown) => error instanceof Error ? error.message : 'api error'),
  getSimCollectStatus: vi.fn(),
  startSimCollect: vi.fn(),
  stopSimCollect: vi.fn(),
}));

import {
  createSimCollectEventStream,
  getSimCollectStatus,
  startSimCollect,
  stopSimCollect,
  type SimCollectStatus,
} from '../services/api';

const mockCreateEventStream = vi.mocked(createSimCollectEventStream);
const mockGetStatus = vi.mocked(getSimCollectStatus);
const mockStart = vi.mocked(startSimCollect);
const mockStop = vi.mocked(stopSimCollect);

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function fakeEventSource() {
  return {
    onmessage: null as ((event: MessageEvent) => void) | null,
    onerror: null as ((event: Event) => void) | null,
    close: vi.fn(),
  };
}

function status(jobId: string, value: SimCollectStatus['status'], step = 0): SimCollectStatus {
  return {
    job_id: jobId,
    status: value,
    step,
    steps_total: 100,
    cte: null,
    speed: null,
    result: null,
    error: null,
    logs: [],
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.useRealTimers();
});

describe('useSimCollectJob 竞态防护', () => {
  it('双击启动只发送一个请求', async () => {
    const pending = deferred<{ job_id: string; status: 'running' }>();
    mockStart.mockReturnValue(pending.promise);
    mockCreateEventStream.mockReturnValue(fakeEventSource() as never);
    const { result } = renderHook(() => useSimCollectJob());

    let first!: Promise<void>;
    act(() => {
      first = result.current.start();
      void result.current.start();
    });
    expect(mockStart).toHaveBeenCalledTimes(1);

    await act(async () => {
      pending.resolve({ job_id: 'job1', status: 'running' });
      await first;
    });
    expect(result.current.job?.jobId).toBe('job1');
  });

  it('旧 running 轮询响应不能覆盖已到达的 done 终态', async () => {
    const pendingStatus = deferred<SimCollectStatus>();
    mockStart.mockResolvedValue({ job_id: 'job1', status: 'running' });
    const es = fakeEventSource();
    mockCreateEventStream.mockReturnValue(es as never);
    mockGetStatus.mockReturnValue(pendingStatus.promise);
    const { result } = renderHook(() => useSimCollectJob());

    await act(async () => {
      await result.current.start();
    });
    act(() => {
      es.onerror?.(new Event('error'));
    });
    expect(mockGetStatus).toHaveBeenCalledTimes(1);

    act(() => {
      es.onmessage?.(new MessageEvent('message', {
        data: JSON.stringify({ type: 'status', status: 'done' }),
      }));
    });
    expect(result.current.job?.status).toBe('done');

    await act(async () => {
      pendingStatus.resolve(status('job1', 'running', 20));
      await pendingStatus.promise;
    });
    expect(result.current.job?.status).toBe('done');
  });

  it('已有终态时新的 409 不得把任务改成 error', async () => {
    mockStart.mockResolvedValueOnce({ job_id: 'job1', status: 'running' });
    const es = fakeEventSource();
    mockCreateEventStream.mockReturnValue(es as never);
    const { result } = renderHook(() => useSimCollectJob());

    await act(async () => {
      await result.current.start();
    });
    act(() => {
      es.onmessage?.(new MessageEvent('message', {
        data: JSON.stringify({ type: 'status', status: 'done' }),
      }));
    });

    mockStart.mockRejectedValueOnce({ isAxiosError: true, response: { status: 409 } });
    await act(async () => {
      await result.current.start();
    });
    expect(result.current.job?.status).toBe('done');
    expect(result.current.job?.jobId).toBe('job1');
  });

  it('同一轮询在上一请求未完成时不会叠加请求', async () => {
    vi.useFakeTimers();
    const pendingStatus = deferred<SimCollectStatus>();
    mockStart.mockResolvedValue({ job_id: 'job1', status: 'running' });
    const es = fakeEventSource();
    mockCreateEventStream.mockReturnValue(es as never);
    mockGetStatus.mockReturnValue(pendingStatus.promise);
    const { result } = renderHook(() => useSimCollectJob());

    await act(async () => {
      await result.current.start();
    });
    act(() => {
      es.onerror?.(new Event('error'));
      vi.advanceTimersByTime(6000);
    });
    expect(mockGetStatus).toHaveBeenCalledTimes(1);

    await act(async () => {
      pendingStatus.resolve(status('job1', 'done'));
      await pendingStatus.promise;
    });
    expect(result.current.job?.status).toBe('done');
    vi.useRealTimers();
  });
});
