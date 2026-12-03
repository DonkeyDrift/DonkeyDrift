import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const apiMock = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
}));

vi.mock('../services/api', () => ({ api: apiMock }));

import { DEFAULT_PARAMS, useDriveStore } from './useDriveStore';

describe('useDriveStore 参数竞态', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    apiMock.get.mockReset();
    apiMock.post.mockReset();
    useDriveStore.setState({
      params: structuredClone(DEFAULT_PARAMS),
      isLoading: false,
      lastSavedAt: null,
      revision: 0,
    });
  });

  afterEach(() => {
    vi.clearAllTimers();
    vi.useRealTimers();
  });

  it('加载期间本地改参不被过期 GET 覆盖', async () => {
    let resolveGet!: (value: unknown) => void;
    apiMock.get.mockReturnValue(new Promise((resolve) => { resolveGet = resolve; }));

    const loading = useDriveStore.getState().loadFromServer();
    await Promise.resolve();
    useDriveStore.getState().setParam('steerRate', 0.9);
    resolveGet({
      data: {
        success: true,
        params: { ...DEFAULT_PARAMS, steerRate: 0.1 },
        timestamp: 'old',
      },
    });
    await loading;

    expect(useDriveStore.getState().params.steerRate).toBe(0.9);
  });

  it('保存按调用顺序串行，旧慢请求不能后写覆盖新参数', async () => {
    let resolveFirst!: (value: unknown) => void;
    apiMock.post
      .mockImplementationOnce(() => new Promise((resolve) => { resolveFirst = resolve; }))
      .mockResolvedValueOnce({ data: { timestamp: 'second' } });

    const first = useDriveStore.getState().saveToServer();
    useDriveStore.getState().setParam('steerRate', 0.9);
    const second = useDriveStore.getState().saveToServer();

    await Promise.resolve();
    expect(apiMock.post).toHaveBeenCalledTimes(1);

    resolveFirst({ data: { timestamp: 'first' } });
    await first;
    await second;

    expect(apiMock.post).toHaveBeenNthCalledWith(2, '/drive/params', {
      params: expect.objectContaining({ steerRate: 0.9 }),
    });
    expect(useDriveStore.getState().lastSavedAt).toBe('second');
  });
});
