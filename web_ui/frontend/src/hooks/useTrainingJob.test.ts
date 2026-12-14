import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderHook, waitFor, act } from '@testing-library/react';
import { useStore } from '../store/useStore';
import { useTrainingJob } from './useTrainingJob';

vi.mock('../services/api', () => ({
  getJobStatus: vi.fn(),
  createLogStream: vi.fn(),
  startLocalTrain: vi.fn(),
  startOnlineTrain: vi.fn(),
  startMyPcTrain: vi.fn(),
  resumeMyPcTrain: vi.fn(),
  stopTrain: vi.fn(),
  setTrainerConfig: vi.fn(),
}));

import { getJobStatus, createLogStream, startLocalTrain } from '../services/api';

const mockGetJobStatus = vi.mocked(getJobStatus);
const mockCreateLogStream = vi.mocked(createLogStream);
const mockStartLocalTrain = vi.mocked(startLocalTrain);

function fakeEventSource() {
  return {
    onmessage: null as ((event: MessageEvent) => void) | null,
    onerror: null as ((event: Event) => void) | null,
    close: vi.fn(),
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const runningStatus = {
  job_id: 'job1',
  mode: 'local',
  status: 'running',
  progress: {
    currentEpoch: 3,
    totalEpochs: 10,
    currentStep: 5,
    totalSteps: 20,
    loss: 0.5,
    globalPercent: 32.5,
  },
  started_at: '2026-01-01T00:00:00',
  finished_at: null,
  error: null,
};

beforeEach(() => {
  vi.clearAllMocks();
  useStore.setState({ trainingJob: null, activeTraining: null, configPath: '' });
});

describe('useTrainingJob 刷新后恢复训练进度', () => {
  it('存在 running 的 activeTraining：拉状态、重建 job、重连 SSE', async () => {
    useStore.setState({ activeTraining: { id: 'job1', mode: 'local' } });
    mockGetJobStatus.mockResolvedValue(runningStatus);
    mockCreateLogStream.mockReturnValue(fakeEventSource() as never);

    renderHook(() => useTrainingJob());

    await waitFor(() => expect(mockGetJobStatus).toHaveBeenCalledWith('job1'));
    await waitFor(() => expect(mockCreateLogStream).toHaveBeenCalledWith('job1'));

    const job = useStore.getState().trainingJob;
    expect(job).not.toBeNull();
    expect(job?.status).toBe('running');
    expect(job?.progress.currentEpoch).toBe(3);
    expect(job?.progress.globalPercent).toBe(32.5);
  });

  it('activeTraining 已终态：展示终态并清空持久化 id，且不重连 SSE', async () => {
    useStore.setState({ activeTraining: { id: 'job2', mode: 'online' } });
    mockGetJobStatus.mockResolvedValue({
      ...runningStatus,
      job_id: 'job2',
      mode: 'online',
      status: 'completed',
      progress: { ...runningStatus.progress, currentEpoch: 10, globalPercent: 100 },
      finished_at: '2026-01-01T01:00:00',
    });

    renderHook(() => useTrainingJob());

    await waitFor(() => expect(mockGetJobStatus).toHaveBeenCalledWith('job2'));
    await waitFor(() => expect(useStore.getState().activeTraining).toBeNull());
    expect(useStore.getState().trainingJob?.status).toBe('completed');
    expect(mockCreateLogStream).not.toHaveBeenCalled();
  });

  it('activeTraining 无效（后端已无此任务）：清空标记并回到空闲态', async () => {
    useStore.setState({ activeTraining: { id: 'gone', mode: 'local' } });
    mockGetJobStatus.mockRejectedValue(new Error('404'));

    renderHook(() => useTrainingJob());

    await waitFor(() => expect(useStore.getState().activeTraining).toBeNull());
    expect(useStore.getState().trainingJob).toBeNull();
  });

  it('没有 activeTraining 时不请求状态', () => {
    renderHook(() => useTrainingJob());
    expect(mockGetJobStatus).not.toHaveBeenCalled();
    expect(mockCreateLogStream).not.toHaveBeenCalled();
  });
});

describe('useTrainingJob 启动与恢复竞态', () => {
  it('双击启动只发送一个请求', async () => {
    const pending = deferred<{ job_id: string }>();
    mockStartLocalTrain.mockReturnValue(pending.promise as never);
    mockCreateLogStream.mockReturnValue(fakeEventSource() as never);
    const { result } = renderHook(() => useTrainingJob());

    const params = { tub: '/tmp/tub', model: 'pilot', model_type: 'tflite_linear' };
    let first!: Promise<void>;
    act(() => {
      first = result.current.startLocal(params);
      void result.current.startLocal(params);
    });

    expect(mockStartLocalTrain).toHaveBeenCalledTimes(1);
    await act(async () => {
      pending.resolve({ job_id: 'new-job' });
      await first;
    });
    expect(useStore.getState().trainingJob?.id).toBe('new-job');
  });

  it('旧 rehydrate 响应不得覆盖启动的新任务', async () => {
    const pendingStatus = deferred<typeof runningStatus>();
    useStore.setState({ activeTraining: { id: 'old-job', mode: 'local' } });
    mockGetJobStatus.mockReturnValue(pendingStatus.promise);
    mockStartLocalTrain.mockResolvedValue({ job_id: 'new-job' } as never);
    mockCreateLogStream.mockReturnValue(fakeEventSource() as never);
    const { result } = renderHook(() => useTrainingJob());

    await waitFor(() => expect(mockGetJobStatus).toHaveBeenCalledWith('old-job'));
    await act(async () => {
      await result.current.startLocal({ tub: '/tmp/tub', model: 'pilot', model_type: 'tflite_linear' });
    });
    expect(useStore.getState().trainingJob?.id).toBe('new-job');

    await act(async () => {
      pendingStatus.resolve({ ...runningStatus, job_id: 'old-job' });
      await pendingStatus.promise;
    });
    expect(useStore.getState().trainingJob?.id).toBe('new-job');
    expect(useStore.getState().activeTraining?.id).toBe('new-job');
    expect(mockCreateLogStream).toHaveBeenCalledTimes(1);
    expect(mockCreateLogStream).toHaveBeenCalledWith('new-job');
  });

  it('旧 SSE 消息不得修改新任务（旧任务终态后同模式重启，残留消息被身份守卫拦截）', async () => {
    useStore.setState({ activeTraining: { id: 'job1', mode: 'local' } });
    mockGetJobStatus.mockResolvedValue(runningStatus);
    const oldEs = fakeEventSource();
    mockCreateLogStream.mockReturnValue(oldEs as never);
    const { result } = renderHook(() => useTrainingJob());
    await waitFor(() => expect(mockCreateLogStream).toHaveBeenCalledWith('job1'));

    // 旧任务先到终态（产品语义：running 中不允许同模式重启）
    act(() => {
      oldEs.onmessage?.(new MessageEvent('message', {
        data: JSON.stringify({ type: 'status', status: 'completed' }),
      }));
    });
    await waitFor(() =>
      expect(result.current.jobs.local?.status).toBe('completed')
    );

    // 同模式启动新任务：新连接建立
    const newEs = fakeEventSource();
    mockCreateLogStream.mockReturnValue(newEs as never);
    mockStartLocalTrain.mockResolvedValue({ job_id: 'job2' } as never);
    await act(async () => {
      await result.current.startLocal({
        tub: '/tmp/tub', model: 'pilot', model_type: 'linear',
      });
    });
    expect(result.current.jobs.local?.id).toBe('job2');

    // 旧连接的残留消息不得污染新任务（连接身份守卫拦截）
    act(() => {
      oldEs.onmessage?.(new MessageEvent('message', { data: JSON.stringify({ type: 'log', line: 'stale' }) }));
      oldEs.onmessage?.(new MessageEvent('message', { data: JSON.stringify({ type: 'status', status: 'completed' }) }));
    });

    const job = result.current.jobs.local!;
    expect(job.id).toBe('job2');
    expect(job.logs).toEqual([]);
    expect(job.status).toBe('running');
  });


});

describe('useTrainingJob SSE 连接生命周期（#488）', () => {
  it('训练中卸载组件：EventSource 被关闭（不随页面离开泄漏）', async () => {
    useStore.setState({ activeTraining: { id: 'job1', mode: 'local' } });
    mockGetJobStatus.mockResolvedValue(runningStatus);
    const es = fakeEventSource();
    mockCreateLogStream.mockReturnValue(es as never);

    const { unmount } = renderHook(() => useTrainingJob());
    await waitFor(() => expect(mockCreateLogStream).toHaveBeenCalledWith('job1'));

    unmount();
    expect(es.close).toHaveBeenCalledTimes(1);
  });

  it('非训练态卸载组件：不误关（无连接可关）', () => {
    const { unmount } = renderHook(() => useTrainingJob());
    unmount();
    expect(mockCreateLogStream).not.toHaveBeenCalled();
  });
});

describe('useTrainingJob 终态进度归位（Issue #740）', () => {
  it('收到 completed 终态：进度强制 100%，步数/epoch 归位', async () => {
    useStore.setState({ activeTraining: { id: 'job1', mode: 'local' } });
    mockGetJobStatus.mockResolvedValue(runningStatus);
    const es = fakeEventSource();
    mockCreateLogStream.mockReturnValue(es as never);
    const { result } = renderHook(() => useTrainingJob());
    await waitFor(() => expect(mockCreateLogStream).toHaveBeenCalledWith('job1'));

    act(() => {
      es.onmessage?.(new MessageEvent('message', {
        data: JSON.stringify({
          type: 'status',
          status: 'completed',
          progress: {
            currentEpoch: 10, totalEpochs: 10,
            currentStep: 20, totalSteps: 20,
            loss: 0.5, globalPercent: 100,
          },
        }),
      }));
    });

    const job = result.current.jobs.local!;
    expect(job.status).toBe('completed');
    expect(job.progress.globalPercent).toBe(100);
    expect(job.progress.currentStep).toBe(20);
    expect(job.progress.currentEpoch).toBe(10);
  });

  it('收到 completed 终态但消息不带 progress（旧后端）：前端兜底 100%', async () => {
    useStore.setState({ activeTraining: { id: 'job1', mode: 'local' } });
    mockGetJobStatus.mockResolvedValue(runningStatus);
    const es = fakeEventSource();
    mockCreateLogStream.mockReturnValue(es as never);
    const { result } = renderHook(() => useTrainingJob());
    await waitFor(() => expect(mockCreateLogStream).toHaveBeenCalledWith('job1'));

    act(() => {
      es.onmessage?.(new MessageEvent('message', {
        data: JSON.stringify({ type: 'status', status: 'completed' }),
      }));
    });

    const job = result.current.jobs.local!;
    expect(job.status).toBe('completed');
    expect(job.progress.globalPercent).toBe(100);
    // 沿用刷新恢复时已知的 epoch/step，而非归零
    expect(job.progress.totalEpochs).toBe(10);
    expect(job.progress.totalSteps).toBe(20);
  });

  it('收到 stopped 终态：进度保留最后值，不强制 100%', async () => {
    useStore.setState({ activeTraining: { id: 'job1', mode: 'local' } });
    mockGetJobStatus.mockResolvedValue(runningStatus);
    const es = fakeEventSource();
    mockCreateLogStream.mockReturnValue(es as never);
    const { result } = renderHook(() => useTrainingJob());
    await waitFor(() => expect(mockCreateLogStream).toHaveBeenCalledWith('job1'));

    act(() => {
      es.onmessage?.(new MessageEvent('message', {
        data: JSON.stringify({ type: 'status', status: 'stopped' }),
      }));
    });

    const job = result.current.jobs.local!;
    expect(job.status).toBe('stopped');
    expect(job.progress.globalPercent).toBe(32.5);
  });

  it('实时 progress 事件 loss 为 null 时沿用上次 loss', async () => {
    useStore.setState({ activeTraining: { id: 'job1', mode: 'local' } });
    mockGetJobStatus.mockResolvedValue(runningStatus);
    const es = fakeEventSource();
    mockCreateLogStream.mockReturnValue(es as never);
    const { result } = renderHook(() => useTrainingJob());
    await waitFor(() => expect(mockCreateLogStream).toHaveBeenCalledWith('job1'));

    act(() => {
      es.onmessage?.(new MessageEvent('message', {
        data: JSON.stringify({
          type: 'progress',
          data: { currentEpoch: 4, totalEpochs: 10, currentStep: 6, totalSteps: 20, loss: null, globalPercent: 35 },
        }),
      }));
    });

    const job = result.current.jobs.local!;
    expect(job.progress.globalPercent).toBe(35);
    expect(job.progress.loss).toBe(0.5);
  });
});
