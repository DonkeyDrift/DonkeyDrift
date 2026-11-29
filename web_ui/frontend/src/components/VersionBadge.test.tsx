import '@testing-library/jest-dom/vitest';
import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { VersionBadge } from './VersionBadge';

vi.mock('@/services/api', () => ({
  getVersion: vi.fn(),
  getHarnessStatus: vi.fn(),
  checkHarnessUpdates: vi.fn(),
  installHarnessUpdate: vi.fn(),
}));

const { getVersion, getHarnessStatus, checkHarnessUpdates, installHarnessUpdate } = await import('@/services/api');

const idleProject = {
  channel: 'stable' as const,
  state: 'idle',
  latest_version: null,
  target_tag: null,
  staged_tag: null,
  installed_version: '0.1.2',
  error: null,
  head_installed: false,
  updated_at: '2026-11-29T00:00:00+00:00',
};

const statusWith = (project_update: Partial<typeof idleProject>) => ({
  background_enabled: true,
  interval_s: 86400,
  last_check_at: null,
  last_check_ok: true,
  updateable_count: 0,
  updates: [],
  project_update: { ...idleProject, ...project_update },
});

describe('VersionBadge', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(getHarnessStatus).mockResolvedValue(statusWith({}) as never);
  });

  afterEach(() => {
    cleanup();
  });

  it('renders the version with a v prefix', async () => {
    vi.mocked(getVersion).mockResolvedValue('0.1.2');
    render(<VersionBadge />);
    await waitFor(() => {
      expect(screen.getByText('v0.1.2')).toBeInTheDocument();
    });
  });

  it('renders nothing while loading', () => {
    vi.mocked(getVersion).mockReturnValue(new Promise(() => {}));
    const { container } = render(<VersionBadge />);
    expect(container).toBeEmptyDOMElement();
  });

  it('renders nothing on error', async () => {
    vi.mocked(getVersion).mockRejectedValue(new Error('network'));
    vi.mocked(getHarnessStatus).mockRejectedValue(new Error('network'));
    const { container } = render(<VersionBadge />);
    await waitFor(() => {
      expect(getVersion).toHaveBeenCalled();
    });
    expect(container).toBeEmptyDOMElement();
  });

  it('expands an indeterminate fetch progress capsule on click', async () => {
    vi.mocked(getVersion).mockResolvedValue('0.1.2');
    vi.mocked(getHarnessStatus).mockResolvedValue(
      statusWith({ state: 'fetching', target_tag: 'v0.2.0', latest_version: '0.2.0' }) as never,
    );
    render(<VersionBadge />);
    const badge = await screen.findByTestId('project-update-badge');
    fireEvent.click(badge);
    expect(await screen.findByText('正在获取更新…')).toBeInTheDocument();
  });

  it('asks for confirmation before installing a staged update', async () => {
    vi.mocked(getVersion).mockResolvedValue('0.1.2');
    vi.mocked(getHarnessStatus).mockResolvedValue(
      statusWith({ state: 'staged', staged_tag: 'v0.2.0', target_tag: 'v0.2.0', latest_version: '0.2.0' }) as never,
    );
    vi.mocked(installHarnessUpdate).mockResolvedValue({ status: 'ok', message: 'ok', restarting: true });
    render(<VersionBadge />);
    fireEvent.click(await screen.findByTestId('project-update-badge'));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('重启并安装 v0.2.0？')).toBeInTheDocument();
    vi.mocked(getHarnessStatus).mockResolvedValue(
      statusWith({ state: 'restarting', target_tag: 'v0.2.0', latest_version: '0.2.0', head_installed: true }) as never,
    );
    fireEvent.click(within(dialog).getByRole('button', { name: '重启安装' }));
    await waitFor(() => {
      expect(installHarnessUpdate).toHaveBeenCalledWith('project', 'donkeydrift');
    });
    expect(await screen.findByText('正在重启…')).toBeInTheDocument();
  });

  it('retries a failed update check from the error badge', async () => {
    vi.mocked(getVersion).mockResolvedValue('0.1.2');
    vi.mocked(getHarnessStatus).mockResolvedValue(
      statusWith({ state: 'error', error: 'network down' }) as never,
    );
    vi.mocked(checkHarnessUpdates).mockResolvedValue({
      ok: true,
      checked_at: '2026-11-29T00:00:00+00:00',
      updates: [],
      updateable_count: 0,
      errors: [],
    });
    render(<VersionBadge />);
    fireEvent.click(await screen.findByTestId('project-update-badge'));
    await waitFor(() => {
      expect(checkHarnessUpdates).toHaveBeenCalledTimes(1);
    });
  });
});
