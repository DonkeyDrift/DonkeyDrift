import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AlertCircle, Download, Loader2, RefreshCw } from 'lucide-react';
import {
  checkHarnessUpdates,
  getHarnessStatus,
  getVersion,
  installHarnessUpdate,
  type ProjectUpdateState,
  type ProjectUpdateStatus,
} from '@/services/api';
import { Button } from './ui/Button';
import { Modal } from './Modal';
import { useTranslation } from '@/i18n';

const ACTIVE_STATES: ReadonlySet<ProjectUpdateState> = new Set([
  'checking',
  'available',
  'fetching',
  'installing',
  'restarting',
]);

// Header version badge + one-click project update entry. The update flow mirrors
// the firmware Web Console: automatic check/fetch, staged state waits for one
// explicit install click, and a plain backend/device restart applies pending work.
export const VersionBadge: React.FC = () => {
  const { t } = useTranslation();
  const [version, setVersion] = useState<string | null>(null);
  const [project, setProject] = useState<ProjectUpdateStatus | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [checking, setChecking] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const mountedRef = useRef(true);

  const refreshStatus = useCallback(async () => {
    try {
      const status = await getHarnessStatus();
      if (mountedRef.current) setProject(status.project_update ?? null);
    } catch {
      // Keep the last known state; the recursive poll retries shortly.
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    let cancelled = false;
    getVersion()
      .then((value) => {
        if (!cancelled) setVersion(value);
      })
      .catch(() => {
        // No version badge on error; update states can still appear independently.
      });
    return () => {
      cancelled = true;
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    let cancelled = false;
    const poll = async () => {
      try {
        const status = await getHarnessStatus();
        if (!cancelled) setProject(status.project_update ?? null);
      } catch {
        // Keep the last known state; the recursive poll retries shortly.
      } finally {
        if (!cancelled) {
          const state = project?.state ?? 'idle';
          timer = setTimeout(poll, ACTIVE_STATES.has(state) ? 1000 : 5000);
        }
      }
    };
    void poll();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [project?.state]);

  const checkNow = useCallback(async () => {
    setChecking(true);
    setLocalError(null);
    try {
      await checkHarnessUpdates();
      await refreshStatus();
    } catch (error) {
      setLocalError(error instanceof Error ? error.message : String(error));
    } finally {
      setChecking(false);
    }
  }, [refreshStatus]);

  const install = useCallback(async () => {
    setInstalling(true);
    setLocalError(null);
    setConfirmOpen(false);
    try {
      const result = await installHarnessUpdate('project', 'donkeydrift');
      if (result.status !== 'ok') throw new Error(result.message);
      setProject((prev) =>
        prev
          ? { ...prev, state: 'restarting', staged_tag: null, target_tag: prev.target_tag ?? prev.staged_tag }
          : prev,
      );
    } catch (error) {
      setLocalError(error instanceof Error ? error.message : String(error));
      await refreshStatus();
    } finally {
      setInstalling(false);
    }
  }, [refreshStatus]);

  const state: ProjectUpdateState = installing
    ? 'installing'
    : checking
      ? 'checking'
      : project?.state ?? 'idle';
  const tag = project?.staged_tag || project?.target_tag || project?.latest_version || '';
  const displayVersion = project?.installed_version || version;
  const errorText = localError || project?.error || '';

  const onClick = () => {
    if (state === 'installing' || state === 'restarting') return;
    if (state === 'staged') {
      setConfirmOpen(true);
      return;
    }
    if (state === 'fetching') {
      setExpanded((value) => !value);
      return;
    }
    if (state === 'available' || state === 'checking' || state === 'error') {
      void checkNow();
      return;
    }
    setExpanded((value) => !value);
  };

  if (state === 'idle') {
    if (!displayVersion) return null;
    return (
      <span className="whitespace-nowrap text-xs uppercase tracking-wider text-zinc-500">
        v{displayVersion}
      </span>
    );
  }

  const showText = expanded || state === 'staged' || state === 'installing' || state === 'restarting';
  let label = '';
  if (state === 'checking') label = t('harness.projectChecking');
  else if (state === 'available') label = t('harness.projectAvailable');
  else if (state === 'fetching') label = t('harness.projectFetching');
  else if (state === 'staged') label = `${t('harness.projectInstall')}${tag ? ` ${tag}` : ''}`;
  else if (state === 'installing') label = t('harness.projectInstalling');
  else if (state === 'restarting') label = t('harness.projectRestarting');
  else if (state === 'error') label = t('harness.projectError');

  const tone =
    state === 'error'
      ? 'border-red-500/50 bg-red-500/10 text-red-400'
      : state === 'staged' || state === 'restarting'
        ? 'border-cyan-500/50 bg-cyan-500/10 text-cyan-300'
        : 'border-zinc-700 bg-zinc-900 text-zinc-300 hover:border-cyan-500/50 hover:text-cyan-300';

  return (
    <>
      <button
        type="button"
        data-testid="project-update-badge"
        onClick={onClick}
        disabled={state === 'installing' || state === 'restarting'}
        aria-label={state === 'staged' ? label : t('harness.projectUpdate')}
        title={errorText || label}
        className={`hit-44 flex h-8 min-w-8 max-w-[240px] items-center justify-center gap-2 overflow-hidden rounded-full border px-1 text-xs font-medium transition-all duration-200 disabled:cursor-not-allowed disabled:opacity-70 ${showText ? 'px-3' : ''} ${tone}`}
      >
        {state === 'checking' || state === 'fetching' || state === 'installing' ? (
          <Loader2 className="h-4 w-4 shrink-0 animate-spin" aria-hidden="true" />
        ) : state === 'staged' || state === 'restarting' ? (
          <RefreshCw className={`h-4 w-4 shrink-0 ${state === 'restarting' ? 'animate-spin' : ''}`} aria-hidden="true" />
        ) : state === 'error' ? (
          <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
        ) : (
          <Download className="h-4 w-4 shrink-0" aria-hidden="true" />
        )}
        {showText && <span className="truncate">{label}</span>}
        {state === 'fetching' && expanded && (
          <span className="h-1 w-12 shrink-0 overflow-hidden rounded-full bg-zinc-700" aria-hidden="true">
            <span className="block h-full w-1/3 animate-pulse rounded-full bg-cyan-400" />
          </span>
        )}
      </button>

      <Modal
        open={confirmOpen}
        onClose={() => setConfirmOpen(false)}
        label={t('harness.projectConfirmTitle').replace('{version}', tag)}
        className="w-full max-w-md rounded-lg border border-zinc-700 bg-zinc-900 p-5 shadow-float"
      >
        <h2 className="text-lg font-semibold text-zinc-100">{t('harness.projectConfirmTitle').replace('{version}', tag)}</h2>
        <p className="mt-2 text-sm text-zinc-400">{t('harness.projectConfirmBody')}</p>
        {errorText && <p className="mt-2 break-words text-sm text-red-400">{errorText}</p>}
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="secondary" onClick={() => setConfirmOpen(false)}>
            {t('harness.projectCancel')}
          </Button>
          <Button onClick={() => void install()} loading={installing}>
            <RefreshCw className="h-4 w-4" />
            {t('harness.projectInstall')}
          </Button>
        </div>
      </Modal>
    </>
  );
};
