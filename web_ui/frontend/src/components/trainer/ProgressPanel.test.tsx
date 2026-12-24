import '@testing-library/jest-dom/vitest';
import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, act } from '@testing-library/react';
import { LanguageProvider } from '@/i18n';
import { ProgressPanel } from './ProgressPanel';
import { TrainingJob } from '../../store/useStore';

const renderPanel = (job: TrainingJob | null) =>
  render(
    <LanguageProvider>
      <ProgressPanel job={job} />
    </LanguageProvider>,
  );

describe('ProgressPanel', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('updates duration display as ticker ticks', () => {
    const now = Date.now();
    const job: TrainingJob = {
      id: 'test-1',
      mode: 'mypc',
      status: 'running',
      progress: {
        currentEpoch: 0,
        totalEpochs: 10,
        currentStep: 0,
        totalSteps: 100,
        loss: null,
        globalPercent: 0,
      },
      logs: [],
      startedAt: new Date(now - 10000).toISOString(),
    };

    renderPanel(job);

    // flush useEffect so the interval timer is registered
    act(() => {
      vi.advanceTimersByTime(0);
    });

    // Initial duration should be 10 seconds
    expect(screen.getByText('0m 10s')).toBeInTheDocument();

    // Advance 3 seconds — ticker fires, duration should update
    act(() => {
      vi.advanceTimersByTime(3000);
    });

    expect(screen.getByText('0m 13s')).toBeInTheDocument();
  });

  it('shows initializing pulse when running with zero totalSteps', () => {
    const job: TrainingJob = {
      id: 'test-2',
      mode: 'mypc',
      status: 'running',
      progress: {
        currentEpoch: 0,
        totalEpochs: 10,
        currentStep: 0,
        totalSteps: 0,
        loss: null,
        globalPercent: 0,
      },
      logs: [],
      startedAt: new Date().toISOString(),
    };

    renderPanel(job);

    expect(screen.getByText(/Initializing training environment/)).toBeInTheDocument();
  });

  it('completed 状态强制显示 100%，即便后端进度停在中间值（Issue #740）', () => {
    const job: TrainingJob = {
      id: 'test-3',
      mode: 'local',
      status: 'completed',
      progress: {
        currentEpoch: 22,
        totalEpochs: 100,
        currentStep: 97,
        totalSteps: 437,
        loss: 0.12,
        globalPercent: 22.3,
      },
      logs: [],
      startedAt: new Date().toISOString(),
      finishedAt: new Date().toISOString(),
    };

    renderPanel(job);

    expect(screen.getByText('100.0%')).toBeInTheDocument();
    const bar = document.querySelector('.h-2 .h-full') as HTMLElement;
    expect(bar.style.width).toBe('100%');
  });

  it('进度为 0 时条宽为 0，不再垫 2% 最小宽度（Issue #740）', () => {
    const job: TrainingJob = {
      id: 'test-4',
      mode: 'local',
      status: 'running',
      progress: {
        currentEpoch: 1,
        totalEpochs: 100,
        currentStep: 0,
        totalSteps: 437,
        loss: null,
        globalPercent: 0,
      },
      logs: [],
      startedAt: new Date().toISOString(),
    };

    renderPanel(job);

    const bar = document.querySelector('.h-2 .h-full') as HTMLElement;
    expect(bar.style.width).toBe('0%');
  });

  it('小于 0.1% 的进度按真实宽度显示（两位小数标签）', () => {
    const job: TrainingJob = {
      id: 'test-5',
      mode: 'local',
      status: 'running',
      progress: {
        currentEpoch: 1,
        totalEpochs: 100,
        currentStep: 1,
        totalSteps: 437,
        loss: 0.3,
        globalPercent: 0.0229,
      },
      logs: [],
      startedAt: new Date().toISOString(),
    };

    renderPanel(job);

    expect(screen.getByText('0.02%')).toBeInTheDocument();
    const bar = document.querySelector('.h-2 .h-full') as HTMLElement;
    expect(bar.style.width).toBe('0.0229%');
  });
});
