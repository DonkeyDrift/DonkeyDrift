import { useCallback, useEffect, useRef, useState } from 'react';
import { useStore, TrainingJob, TrainerOnlineConfig, TrainerMyPcConfig } from '../store/useStore';
import {
  startLocalTrain,
  startOnlineTrain,
  startMyPcTrain,
  resumeMyPcTrain,
  stopTrain,
  getJobStatus,
  createLogStream,
  setTrainerConfig,
} from '../services/api';

type JobMode = TrainingJob['mode'];
type JobMap = Partial<Record<JobMode, TrainingJob>>;

// SSE / REST 返回的进度快照（后端 TrainingProgress 的 camelCase 形态）
interface ProgressPayload {
  currentEpoch?: number;
  totalEpochs?: number;
  currentStep?: number;
  totalSteps?: number;
  loss?: number | null;
  globalPercent?: number;
}

const progressFromPayload = (d: ProgressPayload, fallbackLoss: number | null) => ({
  currentEpoch: d.currentEpoch ?? 0,
  totalEpochs: d.totalEpochs ?? 0,
  currentStep: d.currentStep ?? 0,
  totalSteps: d.totalSteps ?? 0,
  loss: d.loss ?? fallbackLoss,
  globalPercent: d.globalPercent ?? 0,
});

/** 终态进度归位（Issue #740）：completed 必须显示 100%——后端 status 消息
 *  附带最终 progress；没带（旧后端/丢包）时沿用 fallback，completed 由前端兜底。 */
const finalProgress = (
  d: ProgressPayload | undefined,
  status: TrainingJob['status'],
  fallback: TrainingJob['progress'] | undefined = undefined,
): TrainingJob['progress'] => {
  const base = d
    ? progressFromPayload(d, fallback?.loss ?? null)
    : fallback ?? { currentEpoch: 0, totalEpochs: 0, currentStep: 0, totalSteps: 0, loss: null, globalPercent: 0 };
  if (status !== 'completed') return base;
  const ts = base.totalSteps;
  return {
    ...base,
    currentStep: ts > 0 ? ts : base.currentStep,
    globalPercent: 100,
  };
};

/**
 * 训练任务按模式（local / mypc / online）各自独立管理：车端与本机可同时
 * 训练、各自停止、各自进度与日志（Issue #735）。每个模式一条独立 SSE。
 * 刷新恢复仍基于 activeTraining（持久化最后启动的一个任务）。
 */
export function useTrainingJob() {
  const {
    setTrainingJob,
    setActiveTraining,
    clearActiveTraining,
    configPath,
  } = useStore();

  const [jobs, setJobs] = useState<JobMap>({});
  const eventSources = useRef<Partial<Record<JobMode, EventSource>>>({});
  // 在途 start 请求防抖：双击/重复点击只发一个请求（同主干语义）
  const startInFlightRef = useRef(false);

  const closeSse = useCallback((mode: JobMode) => {
    const es = eventSources.current[mode];
    if (es) {
      es.close();
      delete eventSources.current[mode];
    }
  }, []);

  const patchJob = useCallback((
    mode: JobMode,
    patch: Partial<TrainingJob> | ((cur: TrainingJob) => Partial<TrainingJob>) | null,
  ) => {
    setJobs((prev) => {
      if (patch === null) {
        const next = { ...prev };
        delete next[mode];
        return next;
      }
      const cur = prev[mode];
      if (!cur) return prev;
      return { ...prev, [mode]: { ...cur, ...(typeof patch === 'function' ? patch(cur) : patch) } };
    });
  }, []);

  const appendLog = useCallback((mode: JobMode, line: string) => {
    setJobs((prev) => {
      const cur = prev[mode];
      if (!cur) return prev;
      // 日志上限：防止超长训练把内存撑爆（与旧单例一致的截断口径）
      const logs = [...cur.logs, line];
      return { ...prev, [mode]: { ...cur, logs: logs.length > 5000 ? logs.slice(-5000) : logs } };
    });
  }, []);

  const connectSSE = useCallback((mode: JobMode, jobId: string) => {
    closeSse(mode);

    const es = createLogStream(jobId);
    eventSources.current[mode] = es;

    es.onmessage = (event) => {
      // 旧连接的残留消息不得修改重连后的新任务
      if (eventSources.current[mode] !== es) return;
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === 'log') {
          appendLog(mode, msg.line);
        } else if (msg.type === 'progress') {
          const d = msg.data || {};
          // loss 为 null 表示本行没有 loss 信息（如终态 100% 事件），沿用上次值
          patchJob(mode, (prev) => ({
            progress: progressFromPayload(d, prev.progress.loss),
          }));
        } else if (msg.type === 'error') {
          // 后端训练流程异常时推送的 error 消息，显示到日志面板，避免静默失败
          appendLog(mode, msg.message || 'Unknown error');
        } else if (msg.type === 'status') {
          if (['completed', 'failed', 'stopped'].includes(msg.status)) {
            const finalStatus = msg.status as TrainingJob['status'];
            patchJob(mode, (cur) => ({
              status: finalStatus,
              finishedAt: new Date().toISOString(),
              errorMessage: msg.error ?? null,
              // 终态进度归位（Issue #740）：后端 status 消息附带最终 progress
              // （已完成 = 100%）；没带时沿用当前进度，completed 由前端兜底到 100%
              progress: finalProgress(msg.progress, finalStatus, cur.progress),
            }));
            closeSse(mode);
          }
        }
      } catch {
        // ignore malformed messages
      }
    };

    es.onerror = () => {
      const cur = jobsRef.current[mode];
      if (cur && ['completed', 'failed', 'stopped'].includes(cur.status)) {
        closeSse(mode);
      }
    };
  }, [appendLog, closeSse, patchJob]);

  // SSE onerror / 启动拦截需要读最新 jobs（避免闭包旧值）；
  // 同时把最近操作的 job 镜像到 store.trainingJob（向后兼容：
  // 其它消费方与既有单测仍读 store 单例）
  const jobsRef = useRef<JobMap>({});
  const lastModeRef = useRef<JobMode | null>(null);
  useEffect(() => {
    jobsRef.current = jobs;
    const last = lastModeRef.current;
    setTrainingJob(last ? jobs[last] ?? null : null);
  }, [jobs, setTrainingJob]);

  // 卸载时关闭全部 SSE（不随页面离开泄漏）
  useEffect(() => () => {
    (Object.keys(eventSources.current) as JobMode[]).forEach((mode) => {
      eventSources.current[mode]?.close();
      delete eventSources.current[mode];
    });
  }, []);

  // 刷新页面后恢复训练进度：activeTraining 已持久化（id + 模式），
  // 据此从 /status 拉回进度快照并重连 SSE 继续收实时事件。
  const rehydratedRef = useRef(false);
  useEffect(() => {
    if (rehydratedRef.current) return;
    rehydratedRef.current = true;

    const active = useStore.getState().activeTraining;
    if (!active) return;
    if (jobsRef.current[active.mode as JobMode]) return;

    const mode = active.mode as JobMode;
    getJobStatus(active.id)
      .then((status) => {
        // 响应回来前用户已手动启动了该模式的新任务：不得覆盖
        if (jobsRef.current[mode]) return;
        const job: TrainingJob = {
          id: active.id,
          mode: active.mode,
          status: status.status,
          // 刷新恢复的进度以 /status 快照为准；已完成的任务后端已归位 100%，
          // 旧后端记录则由 finalProgress 兜底
          progress: finalProgress(status.progress, status.status),
          logs: [],
          startedAt: status.started_at ?? new Date().toISOString(),
          finishedAt: status.finished_at,
          errorMessage: status.error ?? null,
        };
        jobsRef.current = { ...jobsRef.current, [mode]: job };
        lastModeRef.current = mode;
        setJobs((prev) => ({ ...prev, [mode]: job }));
        if (status.status === 'running') {
          connectSSE(mode, active.id);
        } else {
          // 已终态：展示一次结果即可，清掉持久化 id 避免下次刷新再复活
          clearActiveTraining();
        }
      })
      .catch(() => {
        // 任务已不存在（后端重启等）：清掉失效 id，回到空闲态
        clearActiveTraining();
      });
  }, [clearActiveTraining, connectSSE]);

  const startLocal = useCallback(async (params: {
    tub: string;
    model: string;
    model_type: string;
    transfer?: string;
    session_ids?: string[];
    session_filter?: Record<string, string[]>;
  }) => {
    // 只拦截同模式重复启动；其它模式的训练互不影响（Issue #735）
    if (startInFlightRef.current || jobsRef.current.local?.status === 'running') {
      return;
    }
    startInFlightRef.current = true;

    try {
    const { job_id } = await startLocalTrain({
      ...params,
      working_dir: configPath,
    });

    const job: TrainingJob = {
      id: job_id,
      mode: 'local',
      status: 'running',
      progress: {
        currentEpoch: 0,
        totalEpochs: 0,
        currentStep: 0,
        totalSteps: 0,
        loss: null,
        globalPercent: 0,
      },
      logs: [],
      startedAt: new Date().toISOString(),
      errorMessage: null,
    };

    jobsRef.current = { ...jobsRef.current, local: job };
    lastModeRef.current = 'local';
    setJobs((prev) => ({ ...prev, local: job }));
    setActiveTraining(job_id, 'local');
    connectSSE('local', job_id);
    } finally {
      startInFlightRef.current = false;
    }
  }, [configPath, setActiveTraining, connectSSE]);

  // Shared pipeline for SSH-based training ('online' = cloud server,
  // 'mypc' = the user's own computer, reached via SSH callback).
  // cfg 由调用方传入（而非读 store），避免闭包拿到旧的 store 值。
  const startSshTraining = useCallback(async (
    mode: 'online' | 'mypc',
    configFile: string,
    cfg: TrainerOnlineConfig & { tub?: string },
    start: typeof startOnlineTrain,
  ) => {
    if (startInFlightRef.current || jobsRef.current[mode]?.status === 'running') {
      return;
    }
    startInFlightRef.current = true;

    try {
    // 非敏感设置持久化到 conf；密码只在会话内随请求传递，不落盘。
    await setTrainerConfig({
      host: cfg.host,
      user: cfg.user,
      remote_dir_base: cfg.remoteDirBase,
      model_name: cfg.modelName,
      model_type: cfg.modelType,
      python_path: cfg.pythonPath,
      key_path: cfg.keyPath,
    }, configFile);

    const { job_id } = await start({
      config_file: configFile,
      working_dir: configPath,
      tub: cfg.tub || undefined,
      ssh: {
        host: cfg.host,
        user: cfg.user,
        password: cfg.password,
      },
    });

    const job: TrainingJob = {
      id: job_id,
      mode,
      status: 'running',
      progress: {
        currentEpoch: 0,
        totalEpochs: 0,
        currentStep: 0,
        totalSteps: 0,
        loss: null,
        globalPercent: 0,
      },
      logs: [],
      startedAt: new Date().toISOString(),
      errorMessage: null,
    };

    jobsRef.current = { ...jobsRef.current, [mode]: job };
    lastModeRef.current = mode;
    setJobs((prev) => ({ ...prev, [mode]: job }));
    setActiveTraining(job_id, mode);
    connectSSE(mode, job_id);
    } finally {
      startInFlightRef.current = false;
    }
  }, [configPath, setActiveTraining, connectSSE]);

  const startOnline = useCallback(async (cfg: TrainerOnlineConfig) =>
    startSshTraining('online', 'train_online.conf', cfg, startOnlineTrain),
  [startSshTraining]);

  const startMyPc = useCallback(async (cfg: TrainerMyPcConfig) =>
    startSshTraining('mypc', 'train_my_pc.conf', cfg, startMyPcTrain),
  [startSshTraining]);

  const resumeMyPc = useCallback(async (cfg: TrainerMyPcConfig) =>
    startSshTraining('mypc', 'train_my_pc.conf', cfg, resumeMyPcTrain),
  [startSshTraining]);

  const stopJob = useCallback(async (mode: JobMode) => {
    const job = jobsRef.current[mode];
    if (!job || job.status !== 'running') {
      return;
    }
    await stopTrain(job.id);
    patchJob(mode, {
      status: 'stopped',
      finishedAt: new Date().toISOString(),
    });
    closeSse(mode);
  }, [patchJob, closeSse]);

  return {
    jobs,
    startLocal,
    startOnline,
    startMyPc,
    resumeMyPc,
    stopJob,
  };
}
