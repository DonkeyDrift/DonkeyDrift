import axios from 'axios';
import { t } from '@/i18n';

const DEFAULT_API_BASE = '/api';
const RAW_API_BASE = import.meta.env.VITE_API_BASE_URL?.trim();
export const API_URL = RAW_API_BASE && RAW_API_BASE.length > 0 ? RAW_API_BASE.replace(/\/$/, '') : DEFAULT_API_BASE;

export type DriveVideoTransport = 'auto' | 'webrtc' | 'mjpeg';

export const getDriveVideoTransport = (): DriveVideoTransport => {
  const value = import.meta.env.VITE_DRIVE_VIDEO_TRANSPORT?.trim().toLowerCase();
  return value === 'webrtc' || value === 'mjpeg' ? value : 'auto';
};

/**
 * 生成 UUID v4，兼容非安全上下文（HTTP + 非 localhost）。
 * crypto.randomUUID() 仅在 secure context（HTTPS 或 localhost）下可用，
 * 通过局域网 IP 访问时需回退到 crypto.getRandomValues()。
 */
export const generateUuid = (): string => {
  if (typeof crypto?.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = [...bytes].map((b) => b.toString(16).padStart(2, '0'));
  return `${hex.slice(0, 4).join('')}-${hex.slice(4, 6).join('')}-${hex.slice(6, 8).join('')}-${hex.slice(8, 10).join('')}-${hex.slice(10, 16).join('')}`;
};

export const createDriveClientId = (): string => {
  const key = 'donkeydrifter_drive_client_id';
  try {
    const existing = window.sessionStorage.getItem(key);
    if (existing) {
      return existing;
    }
    const created = generateUuid();
    window.sessionStorage.setItem(key, created);
    return created;
  } catch {
    return generateUuid();
  }
};

export const api = axios.create({
  baseURL: API_URL,
  headers: {
    'Content-Type': 'application/json',
  },
});

export const getDriveCarWebSocketUrl = (clientId?: string) => {
  const apiBase = API_URL.replace(/\/$/, '');
  const query = clientId ? `?client_id=${encodeURIComponent(clientId)}` : '';
  // 显式指定了 http(s) 后端地址（VITE_API_BASE_URL）：直接用，把 http 换成 ws
  if (apiBase.startsWith('http://') || apiBase.startsWith('https://')) {
    return `${apiBase.replace(/^http/, 'ws')}/drive/ws${query}`;
  }
  // 未显式指定：用相对 /api 路径，走 Vite 代理（vite.config.ts 的 ws:true 转发到后端）。
  // 这样浏览器 ws 连自身端口的 /api/drive/ws，由 Vite 代理转给 --backend-port 选定的后端，
  // 不再硬编码 8000，与 donkey web --backend-port 联动一致。
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const host = window.location.host; // hostname:port（含 dev 服务器端口）
  return `${protocol}//${host}${apiBase}/drive/ws${query}`;
};

export const getApiErrorMessage = (error: unknown, fallback = t('common.unknownError')) => {
  if (axios.isAxiosError(error)) {
    const detail = error.response?.data?.detail;
    if (typeof detail === 'string') return detail;
    // 服务器不可达时给出明确提示
    if (!error.response && error.message === 'Network Error') {
      return t('common.cannotConnectBackend');
    }
    return error.message || fallback;
  }
  if (error instanceof Error) {
    return error.message;
  }
  return fallback;
};

// 「data 文件夹还没有」的两种后端响应：目录不存在（404 Directory not
// found）与目录存在但尚无录制（400 manifest.json missing）。自动连接 /
// 刷新恢复场景把它们当正常空状态静默处理，不作为错误弹给用户。
export const isTubMissingError = (error: unknown): boolean => {
  if (!axios.isAxiosError(error)) return false;
  const status = error.response?.status;
  const detail = error.response?.data?.detail;
  if (typeof detail !== 'string') return false;
  if (status === 404) return detail.includes('Directory not found');
  if (status === 400) return detail.includes('manifest.json missing');
  return false;
};

export const getVersion = async (): Promise<string> => {
  const response = await api.get('/config/version');
  return response.data.version as string;
};

export const loadConfig = async (path: string) => {
  const response = await api.post('/config/load', { path });
  return response.data;
};

export const loadMyconfig = async (path: string) => {
  const response = await api.post('/config/load_myconfig', { path });
  return response.data;
};

export const saveTrainingConfig = async (payload: {
  path: string;
  enabled: boolean;
  config: Record<string, string | number | boolean>;
}) => {
  const response = await api.post('/config/save_training', payload);
  return response.data;
};

/** wheel profile（<car>/wheel_profile.json）读写；shape 见 lib/wheelSimMapping */
export const loadWheelProfile = async (path: string) => {
  const response = await api.get('/config/wheel_profile', { params: { path } });
  return response.data as {
    status: boolean;
    path: string;
    exists: boolean;
    profile: Record<string, unknown>;
  };
};

export const saveWheelProfile = async (path: string, profile: Record<string, unknown>) => {
  const response = await api.post('/config/wheel_profile', { path, profile });
  return response.data as { status: boolean; message: string; profile: Record<string, unknown> };
};

export const selectDirectory = async () => {
  const response = await api.get('/config/select_directory');
  return response.data;
};

export const browseDirectory = async (path?: string) => {
  const response = await api.get('/config/browser', { params: { path } });
  return response.data;
};

export const discoverProjects = async (root?: string): Promise<{
  status: boolean;
  root: string;
  projects: string[];
  count: number;
  last_project: string | null;
}> => {
  const response = await api.get('/config/discover_projects', { params: { root } });
  return response.data;
};

export const loadTub = async (path: string) => {
  const response = await api.post('/tub/load', { path });
  return response.data;
};

export const getRecords = async (offset = 0, limit = 100) => {
  const response = await api.get('/tub/records', { params: { offset, limit } });
  return response.data;
};

export const deleteRecords = async (indexes: number[]) => {
  const response = await api.post('/tub/delete', { indexes });
  return response.data;
};

export const restoreRecords = async (indexes: number[]) => {
  const response = await api.post('/tub/restore', { indexes });
  return response.data;
};

export interface TubSession {
  session_id: string;
  record_count: number;
  first_index: number;
  last_index: number;
  start_time_ms: number | null;
  end_time_ms: number | null;
}

export interface TubRecord {
  [key: string]: unknown;
  _index?: number;
  _session_id?: string;
  _timestamp_ms?: number;
}

export interface ChildTubInfo {
  name: string;
  path: string;
  record_count: number;
  total_physical: number;
  deleted_count: number;
  last_modified_ms: number;
}

export const listTubSessions = async (tubPath: string) => {
  const response = await api.get('/tub/sessions', { params: { tubPath } });
  return response.data as {
    status: boolean;
    path: string;
    sessions: TubSession[];
    // sessions 为空（如全部被软删）时后端附带，供「子 tub」切换引导
    child_tubs?: ChildTubInfo[];
  };
};

// 家族聚合视图：一个录制家族的跨 tub 会话（_session_id 跨 tub 会撞名，
// 必须按 (tub_path, session_id) 复合键区分，见 issue 方案 B）
export interface FamilyTubSession extends TubSession {
  tub_path: string;
  tub_name: string;
}

export const listFamilyTubSessions = async (tubPath: string) => {
  const response = await api.get('/tub/family_sessions', { params: { tubPath } });
  return response.data as {
    status: boolean;
    path: string;
    family_root: string;
    sessions: FamilyTubSession[];
    // 家族聚合为空（成员全删/无成员）时后端附带，供「子 tub」切换引导
    child_tubs?: ChildTubInfo[];
  };
};

export const listChildTubs = async (tubPath: string) => {
  const response = await api.get('/tub/child_tubs', { params: { tubPath } });
  return response.data as { status: boolean; path: string; child_tubs: ChildTubInfo[] };
};

export const getSessionRecords = async (tubPath: string, sessionId: string) => {
  const response = await api.get('/tub/session_records', {
    params: { tubPath, sessionId },
  });
  return response.data as { status: boolean; path: string; records: TubRecord[] };
};

export const deleteTubSession = async (tubPath: string, sessionId: string) => {
  const response = await api.post('/tub/delete_session', {
    tub_path: tubPath,
    session_id: sessionId,
  });
  return response.data as {
    status: boolean;
    message: string;
    deleted_count: number;
    record_count: number | null;
    deleted_indexes: number[] | null;
  };
};

export const downloadTubSession = (
  tubPath: string,
  sessionId: string,
  startTimeMs: number | null,
) => {
  const params = new URLSearchParams({ tubPath, sessionId });
  if (startTimeMs != null) {
    params.set('startTimeMs', String(startTimeMs));
  }
  const link = document.createElement('a');
  link.href = `${API_URL}/tub/download_session?${params.toString()}`;
  // Let the server set the filename via Content-Disposition
  link.download = '';
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
};

export const getImageUrl = (path: string, tubPath?: string) => {
  let url = `${API_URL}/tub/image?path=${encodeURIComponent(path)}`;
  if (tubPath) {
    url += `&tubPath=${encodeURIComponent(tubPath)}`;
  }
  return url;
};

// ------------------------------------------------------------------
// AI Clean APIs（AI 一键批量清理「碰撞后倒车」数据，issue #373）
// ------------------------------------------------------------------
export interface AiCleanCandidate {
  path: string;
  name: string;
  is_current: boolean;
}

export interface AiCleanSegment {
  start_index: number;
  end_index: number;
  frame_count: number;
  indexes: number[];
  reason_code: 'stop_then_reverse' | 'plunge_reverse' | string;
  detail: {
    collision_index?: number | null;
    reverse_start_index?: number | null;
    reverse_frames?: number | null;
    peak_forward_throttle?: number | null;
  };
}

export interface AiCleanTubScan {
  tub_path: string;
  record_count?: number;
  segments?: AiCleanSegment[];
  segment_count?: number;
  frame_count?: number;
  error?: string;
}

export interface AiCleanExecuteResult {
  tub_path: string;
  deleted_count?: number;
  error?: string;
}

export const listAiCleanCandidates = async (tubPath: string) => {
  const response = await api.get('/tub/ai_clean/candidates', { params: { tubPath } });
  return response.data as { status: boolean; current: string; tubs: AiCleanCandidate[] };
};

export const scanAiClean = async (tubPaths: string[], sessionId?: string | null) => {
  const response = await api.post('/tub/ai_clean/scan', {
    tub_paths: tubPaths,
    ...(sessionId ? { session_id: sessionId } : {}),
  });
  return response.data as {
    status: boolean;
    tubs: AiCleanTubScan[];
    total_segments: number;
    total_frames: number;
  };
};

export const executeAiClean = async (
  deletions: { tub_path: string; indexes: number[] }[],
) => {
  const response = await api.post('/tub/ai_clean/execute', { deletions });
  return response.data as {
    status: boolean;
    results: AiCleanExecuteResult[];
    total_deleted: number;
    record_count: number | null;
    deleted_indexes: number[] | null;
  };
};

// ------------------------------------------------------------------
// Trainer APIs
// ------------------------------------------------------------------
export interface TrainerConfig {
  host: string;
  user: string;
  remote_dir_base: string;
  model_name: string;
  python_path: string;
  /** 模型类型（linear/categorical/...），远程训练命令 --type 参数 */
  model_type?: string;
  /** SSH 私钥路径（可选，留空用密码认证） */
  key_path?: string;
}

export interface SSHCredentials {
  host?: string;
  user?: string;
  password?: string;
  key_filename?: string;
}

export const getTrainerConfig = async (configFile = 'train_online.conf') => {
  const response = await api.get('/trainer/config', { params: { config_file: configFile } });
  return response.data;
};

export const setTrainerConfig = async (cfg: TrainerConfig, configFile = 'train_online.conf') => {
  const response = await api.post('/trainer/config', cfg, { params: { config_file: configFile } });
  return response.data;
};

export interface MyPcProbeCheck {
  name: string;
  status: 'ok' | 'warn' | 'fail' | 'info';
  message: string;
  hint: string;
}

export interface MyPcProbeResult {
  ok: boolean;
  platform: string;
  shell: string;
  python_path: string;
  checks: MyPcProbeCheck[];
  suggestions: string[];
}

export const probeMyPc = async (cfg: {
  host: string;
  user: string;
  password: string;
  port?: number;
  remote_dir_base?: string;
  python_path?: string;
  key_path?: string;
}): Promise<MyPcProbeResult> => {
  const response = await api.post('/trainer/mypc/probe', cfg);
  return response.data;
};

export interface MyPcClientInfo {
  ip: string;
  is_loopback: boolean;
  hostname: string;
  username: string;
  verified: boolean;
  ssh: string; // '' | 'ok' | 'auth_failed' | 'unreachable'
}

export async function getMyPcClientInfo(password?: string): Promise<MyPcClientInfo> {
  // POST + JSON body（而非 GET query）：密码绝不进访问日志
  const response = await api.post('/trainer/mypc/client-info', {
    password: password || '',
  });
  return response.data;
}

export interface MyPcKnownHost {
  host: string;
  user: string;
  python_path: string;
  remote_dir_base: string;
  last_used_at: number;
  reachable: boolean;
  // 安全约束：历史记录不含密码，前端永远不要从这里取密码
}

export async function getMyPcKnownHosts(): Promise<MyPcKnownHost[]> {
  const response = await api.get('/trainer/mypc/known-hosts');
  return response.data.hosts;
}

export const installMyPc = async (cfg: {
  host: string;
  user: string;
  password: string;
  port?: number;
  repo_path: string;
  gym_path: string;
  python_path?: string;
  key_path?: string;
}) => {
  const response = await api.post('/trainer/mypc/install', cfg);
  return response.data as { job_id: string; status: string };
};

export const listModels = async (workingDir?: string) => {
  const response = await api.get('/trainer/models', { params: workingDir ? { working_dir: workingDir } : {} });
  return response.data;
};

export const downloadModelUrl = (path: string): string => {
  return `${API_URL}/trainer/models/download?path=${encodeURIComponent(path)}`;
};

export const deleteModel = async (path: string) => {
  const response = await api.delete('/trainer/models', { params: { path } });
  return response.data;
};

// FormData 上传统一配置：显式置空 Content-Type。axios 实例默认带
// application/json，若随请求发出，后端按 JSON 解析 multipart 体会直接 422
// （「导入失败: Request failed with status code 422」）。置 null 后 axios 在
// toJSON 阶段丢弃该头，交给浏览器/XHR 按 FormData 自动生成带 boundary 的
// multipart/form-data；不能手动设成 multipart/form-data——那样会丢 boundary。
const formDataRequestConfig = {
  headers: { 'Content-Type': null },
} as const;

export const importModel = async (
  file: File,
  workingDir?: string,
  lossImage?: File,
  metaJson?: File,
) => {
  const form = new FormData();
  form.append('file', file);
  if (lossImage) {
    form.append('loss_image', lossImage);
  }
  if (metaJson) {
    form.append('meta_json', metaJson);
  }
  if (workingDir) {
    form.append('working_dir', workingDir);
  }
  const response = await api.post('/trainer/models/import', form, formDataRequestConfig);
  return response.data;
};

export const uploadModelLoss = async (
  name: string,
  workingDir?: string,
  lossImage?: File,
  metaJson?: File,
) => {
  const form = new FormData();
  if (lossImage) {
    form.append('loss_image', lossImage);
  }
  if (metaJson) {
    form.append('meta_json', metaJson);
  }
  if (workingDir) {
    form.append('working_dir', workingDir);
  }
  const response = await api.post(
    `/trainer/models/${encodeURIComponent(name)}/loss`,
    form,
    formDataRequestConfig,
  );
  return response.data;
};

export const loadModelToCar = async (modelPath: string, workingDir?: string) => {
  const response = await api.post('/drive/load_model', { model_path: modelPath, working_dir: workingDir });
  return response.data;
};

export interface DriveWebRtcStats {
  active: boolean;
  session_id: string | null;
  webrtc_available: boolean;
  source_fps: number;
  sent_fps: number;
  browser_fps: number;
  browser_p95_frame_interval_ms: number;
  disconnect_count: number;
  stale_frames?: number;
  peer_connection_state?: string | null;
  ice_connection_state?: string | null;
  ice_gathering_state?: string | null;
  local_description_error?: string | null;
  local_description_elapsed_ms?: number | null;
  answer_sent_elapsed_ms?: number | null;
  local_candidates_sent?: number;
  offer_to_answer_elapsed_ms?: number | null;
  inbound_fps?: number;
  render_fps_gap?: number;
  frames_dropped?: number;
  jitter_ms?: number;
  jitter_buffer_delay_ms?: number;
  e2e_latency_p50_ms?: number;
  e2e_latency_p95_ms?: number;
  e2e_samples?: number;
  /** 诊断口径：同一印章样本三锚点时延拆解（now/present/display）与回调迟滞、vsync 量子 */
  e2e_latency_max_ms?: number;
  e2e_present_p50_ms?: number;
  e2e_present_p95_ms?: number;
  e2e_display_p50_ms?: number;
  e2e_display_p95_ms?: number;
  callback_late_p95_ms?: number;
  vsync_quantum_p95_ms?: number;
  /** 真实新帧触发 PTS 单调保护的次数，最小增量为一个 90kHz tick */
  pts_bumps?: number;
  /** 车端↔后端时钟偏移（后端钟 − 车端钟，ms）：像素印章 e2e 的车钟域校正项 */
  clock_offset_ms?: number;
  transport: 'webrtc' | 'mjpeg';
  degraded: boolean;
}

export const createDriveWebRtcSession = async (clientId: string = generateUuid()) => {
  const response = await api.post('/drive/webrtc/session', { client_id: clientId });
  return response.data as { success: boolean; session_id: string; single_client: boolean };
};

export const sendDriveWebRtcOffer = async (sessionId: string, sdp: string) => {
  const response = await api.post('/drive/webrtc/offer', { session_id: sessionId, sdp, type: 'offer' });
  return response.data as { success: boolean };
};

export const sendDriveWebRtcIce = async (sessionId: string, candidate: RTCIceCandidateInit) => {
  const response = await api.post('/drive/webrtc/ice', { session_id: sessionId, source: 'client', candidate });
  return response.data as { success: boolean };
};

export const sendDriveWebRtcBrowserStats = async (
  sessionId: string,
  metrics: {
    browser_fps: number;
    browser_p95_frame_interval_ms: number;
    inbound_fps?: number;
    frames_dropped?: number;
    jitter_ms?: number;
    jitter_buffer_delay_ms?: number;
    e2e_latency_p50_ms?: number;
    e2e_latency_p95_ms?: number;
    e2e_samples?: number;
    e2e_latency_max_ms?: number;
    e2e_present_p50_ms?: number;
    e2e_present_p95_ms?: number;
    e2e_display_p50_ms?: number;
    e2e_display_p95_ms?: number;
    callback_late_p95_ms?: number;
    vsync_quantum_p95_ms?: number;
  }
) => {
  const response = await api.post('/drive/webrtc/browser-stats', { session_id: sessionId, ...metrics });
  return response.data as { success: boolean };
};

export const getDriveWebRtcStats = async () => {
  const response = await api.get('/drive/webrtc/stats');
  return response.data as DriveWebRtcStats;
};

export const listBackups = async (workingDir?: string) => {
  const response = await api.get('/trainer/backups', { params: workingDir ? { working_dir: workingDir } : {} });
  return response.data;
};

export interface TrainerTub {
  name: string;
  relative_path: string;
  absolute_path: string;
}

export const listTrainerTubs = async (workingDir?: string): Promise<{ tubs: TrainerTub[]; current_tub_path: string }> => {
  const response = await api.get('/trainer/tubs', { params: workingDir ? { working_dir: workingDir } : {} });
  return response.data as { tubs: TrainerTub[]; current_tub_path: string };
};

export const startLocalTrain = async (params: {
  tub: string;
  model: string;
  model_type: string;
  transfer?: string;
  working_dir?: string;
  // 只训练选中的录制会话；undefined/空 = 不筛选（请求体与旧版一致）
  session_ids?: string[];
  // 按 tub 分组的会话筛选 {tub绝对路径: [session_id,...]}（跨 tub 撞名必须带
  // tub 维度）；优先于平坦 session_ids，两者都缺省 = 家族全量
  session_filter?: Record<string, string[]>;
}) => {
  const response = await api.post('/trainer/train/local', params);
  return response.data;
};

export const startOnlineTrain = async (params: {
  config_file?: string;
  working_dir?: string;
  ssh?: SSHCredentials;
  tub?: string;
}) => {
  const response = await api.post('/trainer/train/online', params);
  return response.data;
};

export const startMyPcTrain = async (params: {
  config_file?: string;
  working_dir?: string;
  ssh?: SSHCredentials;
  tub?: string;
}) => {
  const response = await api.post('/trainer/train/mypc', params);
  return response.data;
};

// mypc 断点续训：请求体/响应结构与 startMyPcTrain 完全一致
export const resumeMyPcTrain = async (params: {
  config_file?: string;
  working_dir?: string;
  ssh?: SSHCredentials;
  tub?: string;
}) => {
  const response = await api.post('/trainer/train/mypc/resume', params);
  return response.data;
};

export const stopTrain = async (jobId: string) => {
  const response = await api.post(`/trainer/train/${jobId}/stop`);
  return response.data;
};

export const getJobStatus = async (jobId: string) => {
  const response = await api.get(`/trainer/train/${jobId}/status`);
  return response.data;
};

export const createLogStream = (jobId: string) => {
  return new EventSource(`${API_URL}/trainer/train/${jobId}/logs`);
};

// ------------------------------------------------------------------
// AIMO cloud NPU conversion (.aidem)
// ------------------------------------------------------------------
export interface AimoKeyStatus {
  sdk: boolean;
  key: boolean;
  keySource: 'env' | 'file' | null;
}

export const getAimoKeyStatus = async (): Promise<AimoKeyStatus> => {
  const response = await api.get('/trainer/aimo/key-status');
  return response.data as AimoKeyStatus;
};

// 状态查询 / 停止 / SSE 日志复用训练任务的 getJobStatus / stopTrain / createLogStream
export const startAimoConvert = async (params: {
  model_path: string;
  out_dir?: string;
  working_dir?: string;
  precision?: 'INT8' | 'INT16' | 'FP16';
  calib_tubs?: string | null;
  calib_max?: number;
  calib_mix_synth?: number;
  calib_dataset?: string;
  timeout_s?: number;
}) => {
  const response = await api.post('/trainer/train/aimo', params);
  return response.data as { job_id: string; status: string };
};

// ------------------------------------------------------------------
// Car Connector APIs
// ------------------------------------------------------------------
export interface ConnectorConfig {
  host: string;
  user: string;
  port: number;
  car_dir: string;
  key_path?: string | null;
  auto_sync?: boolean;
  auto_sync_tub?: string;
  auto_sync_local_path?: string;
  last_sync_at?: string | null;
  last_sync_result?: string | null;
}

export type ConnectorJobState = 'pending' | 'running' | 'completed' | 'failed' | 'stopped';

export interface ConnectorJobStatus {
  id: string;
  kind: string;
  status: ConnectorJobState;
  progress: number;
  logs: string[];
  error?: string | null;
  started_at: string;
  finished_at?: string | null;
}

export const getConnectorConfig = async () => {
  const response = await api.get('/connector/config');
  return response.data as { config: ConnectorConfig };
};

export const setConnectorConfig = async (config: ConnectorConfig) => {
  const response = await api.post('/connector/config', config);
  return response.data as { config: ConnectorConfig };
};

export const checkConnectorStatus = async () => {
  const response = await api.post('/connector/status');
  return response.data as {
    online: boolean;
    message: string;
    auto_sync: { enabled: boolean; triggered: boolean };
    last_sync: { at: string | null; result: string | null };
  };
};

export const setConnectorAutoSync = async (enabled: boolean) => {
  const response = await api.post('/connector/auto_sync', { enabled });
  return response.data as {
    auto_sync: { enabled: boolean };
    last_sync: { at: string | null; result: string | null };
  };
};

export const listConnectorTubs = async () => {
  const response = await api.get('/connector/remote/tubs');
  return response.data as { items: string[] };
};

export const listConnectorModels = async () => {
  const response = await api.get('/connector/remote/models');
  return response.data as { items: string[] };
};

export const pullConnectorTub = async (payload: {
  remote_tub: string;
  local_data_path: string;
  create_new_dir: boolean;
  car_dir?: string;
}) => {
  const response = await api.post('/connector/tub/pull', payload);
  return response.data as { job_id: string; status: ConnectorJobState };
};

export const pushConnectorPilots = async (payload: {
  local_models_path: string;
  formats: string[];
  car_dir?: string;
}) => {
  const response = await api.post('/connector/pilots/push', payload);
  return response.data as { job_id: string; status: ConnectorJobState };
};

export const startConnectorDrive = async (payload: {
  model_type?: string;
  pilot?: string;
  bridge_server_url?: string;
  car_dir?: string;
}) => {
  const response = await api.post('/connector/drive/start', payload);
  return response.data as { job_id: string; status: ConnectorJobState };
};

export const stopConnectorDrive = async (payload: { pid?: number; car_dir?: string } = {}) => {
  const response = await api.post('/connector/drive/stop', payload);
  return response.data as { job_id: string; status: ConnectorJobState };
};

export const getConnectorDriveStatus = async () => {
  const response = await api.get('/connector/drive/status');
  return response.data as { pid: number | null };
};

export const getConnectorJobStatus = async (jobId: string) => {
  const response = await api.get(`/connector/jobs/${jobId}/status`);
  return response.data as ConnectorJobStatus;
};

export const stopConnectorJob = async (jobId: string) => {
  const response = await api.post(`/connector/jobs/${jobId}/stop`);
  return response.data;
};

export const createConnectorJobStream = (jobId: string) => {
  return new EventSource(`${API_URL}/connector/jobs/${jobId}/events`);
};

export const getConnectorLocalIps = async () => {
  const response = await api.get('/connector/local_ips');
  return response.data as { ips: { ip: string; interface: string; priority: number }[]; count: number };
};

export const discoverConnectorConsoles = async () => {
  // 9s 前端超时：后端逐 IP 扫描可能远慢于浏览器耐心，超时按扫描失败处理，
  // 让 #/console 的「正在扫描局域网…」能终结并落到失败引导文案（手动输入 IP）。
  const response = await api.post('/connector/discover_console', undefined, { timeout: 9000 });
  return response.data as {
    status: boolean;
    found: { ip: string; port: number; reachable: boolean }[];
    count: number;
    scanned: number;
    message: string;
  };
};

export interface LaunchKimiCodeWebResult {
  status: string;
  url?: string;
  error?: string;
}

export const launchKimiCodeWeb = async (signal?: AbortSignal): Promise<LaunchKimiCodeWebResult> => {
  // 转发到 launcher（:8090）的自动化端点；kimi 冷启动可达数十秒，launcher
  // 端整体超时 120s，客户端须耐心等待（调用方用 AbortController 控制超时）。
  // validateStatus 全放行：launcher 的业务错误（非 200）同样带 JSON
  // {status, error} 体，交给调用方按 status 判断，不按 HTTP 状态码抛异常。
  const response = await api.post('/launch/kimi-code-web', {}, {
    signal,
    validateStatus: () => true,
  });
  return response.data as LaunchKimiCodeWebResult;
};

export interface RestartDrivingResult {
  // 与 launcher（:8090）_launch_drive 返回一致：成功 {status:'launched', url, ...}，
  // 失败 {status:'error', error}；warning 为启动就绪探测超时等非致命提示
  status: string;
  url?: string;
  warning?: string | null;
  error?: string;
}

export const restartDriving = async (signal?: AbortSignal): Promise<RestartDrivingResult> => {
  // 转发到 launcher 的 /api/launch/drive：先杀旧 manage.py drive 再按最新
  // myconfig.py 重启（驾驶目标切换保存后调用）。validateStatus 全放行：
  // launcher 的业务错误（非 200）同样带 JSON {status, error} 体，
  // 交给调用方按 status 判断，不按 HTTP 状态码抛异常。
  const response = await api.post('/launch/drive', {}, {
    signal,
    validateStatus: () => true,
  });
  return response.data as RestartDrivingResult;
};

export const launchDsh = async (signal?: AbortSignal): Promise<LaunchKimiCodeWebResult> => {
  // 同 launchKimiCodeWeb：DeepSeek Harness（dsh web）经后端转发到 launcher
  // 的 /api/launch/dsh；dsh 冷启动数秒、launcher 端整体超时 60s。
  const response = await api.post('/launch/dsh', {}, {
    signal,
    validateStatus: () => true,
  });
  return response.data as LaunchKimiCodeWebResult;
};

export const launchZcode = async (signal?: AbortSignal): Promise<LaunchKimiCodeWebResult> => {
  // zcode 端点不启动子进程、只返回 /terminal?cmd=zcode URL，毫秒级响应
  const response = await api.post('/launch/zcode', {}, {
    signal,
    validateStatus: () => true,
  });
  return response.data as LaunchKimiCodeWebResult;
};

export const launchZcodeRemote = async (signal?: AbortSignal): Promise<LaunchKimiCodeWebResult> => {
  // zcode-remote 唤醒端点：确保 Z Code 桌面端进程在线（不在则拉起），
  // 毫秒级响应；点击「ZCode」远控入口时 fire-and-forget 调用，失败静默。
  const response = await api.post('/launch/zcode-remote', {}, {
    signal,
    validateStatus: () => true,
  });
  return response.data as LaunchKimiCodeWebResult;
};

export interface ZcodeRemoteLinkResult {
  status: string;
  url?: string;
  error?: string;
}

export const fetchZcodeRemoteLink = async (
  signal?: AbortSignal,
): Promise<ZcodeRemoteLinkResult> => {
  // zcode-remote 取链端点：向本机 Z Code 桌面端实时取一条新鲜远控链接
  // （未开启则代开启；桌面端不在线则拉起或用持久化凭证现拼）。点击
  // 「ZCode」时调用，冷启动可能耗时数十秒，调用方需给足超时。
  const response = await api.post('/zcode-remote/link', {}, {
    signal,
    timeout: 30000,
    validateStatus: () => true,
  });
  return response.data as ZcodeRemoteLinkResult;
};

// Donkey 菜单/启动页由 launcher（:8090）服务，与后端 launch.py 的
// LAUNCHER_BASE_URL 约定一致；从浏览器侧按当前访问主机推导。
export const getDonkeyUrl = (): string =>
  `${window.location.protocol}//${window.location.hostname}:8090/`;

// ------------------------------------------------------------------
// Harness Updater APIs（CC 页「Harness 下载 + 一键更新」板块，issue #404）
// ------------------------------------------------------------------
export interface HarnessComponentInstall {
  type: 'npm' | 'url';
  package?: string | null;
  download_url?: string | null;
  linux_deb?: string | null;
  doc_url?: string | null;
}

export interface HarnessComponent {
  id: string;
  kind: 'cli' | 'desktop';
  name: string;
  installed: boolean;
  version: string | null;
  path: string | null;
  // 最近一次更新检查（后台周期/手动一键检查）得出的可更新信息；未检查过时缺省。
  latest_version?: string | null;
  update_available?: boolean;
  install: HarnessComponentInstall;
}

export interface HarnessInfo {
  id: string;
  name: string;
  vendor: string;
  remote_default: string | null;
  components: HarnessComponent[];
}

export interface HarnessCatalog {
  ok: boolean;
  harnesses: HarnessInfo[];
  checked_at: string;
}

export interface HarnessUpdateItem {
  kind: 'harness' | 'project' | 'component' | 'firmware';
  harness_id?: string;
  component_id?: string;
  id?: string;
  name: string;
  installed: boolean;
  installed_version: string | null;
  latest_version: string | null;
  updateable: boolean;
  install_type?: string;
  package?: string | null;
  doc_url?: string | null;
  asset?: string | null;
  asset_name?: string | null;
  vehicle_ip?: string | null;
  note?: string | null;
  tag?: string | null;
  channel?: 'stable' | 'beta' | null;
}

export type ProjectUpdateState =
  | 'idle'
  | 'checking'
  | 'available'
  | 'fetching'
  | 'staged'
  | 'installing'
  | 'restarting'
  | 'error';

export interface ProjectUpdateStatus {
  channel: 'stable' | 'beta';
  state: ProjectUpdateState;
  latest_version: string | null;
  target_tag: string | null;
  staged_tag: string | null;
  installed_version: string | null;
  error: string | null;
  head_installed: boolean;
  updated_at: string;
}

export interface HarnessCheckResult {
  ok: boolean;
  checked_at: string;
  updates: HarnessUpdateItem[];
  updateable_count: number;
  errors: string[];
}

export interface HarnessStatus {
  background_enabled: boolean;
  interval_s: number;
  last_check_at: string | null;
  last_check_ok: boolean | null;
  updateable_count: number | null;
  updates: HarnessUpdateItem[];
  project_update?: ProjectUpdateStatus;
}

export const getHarnessCatalog = async (): Promise<HarnessCatalog> => {
  const response = await api.get('/harness/catalog');
  return response.data as HarnessCatalog;
};

export const getHarnessStatus = async (): Promise<HarnessStatus> => {
  const response = await api.get('/harness/status');
  return response.data as HarnessStatus;
};

export const downloadHarness = async (harnessId: string, componentId: string) => {
  const response = await api.post('/harness/download', {
    harness_id: harnessId,
    component_id: componentId,
  });
  return response.data as { status: string; path?: string; url?: string; message: string };
};

export const installHarness = async (harnessId: string, componentId: string) => {
  const response = await api.post('/harness/install', {
    harness_id: harnessId,
    component_id: componentId,
  });
  return response.data as { status: string; path?: string; url?: string; message: string };
};

export const checkHarnessUpdates = async (): Promise<HarnessCheckResult> => {
  const response = await api.post('/harness/check');
  return response.data as HarnessCheckResult;
};

export const installHarnessUpdate = async (kind: string, id: string) => {
  const response = await api.post('/harness/install-update', { kind, id });
  return response.data as { status: string; message: string; restarting?: boolean };
};

export const setProjectUpdateChannel = async (channel: 'stable' | 'beta') => {
  const response = await api.post('/harness/project/channel', { channel });
  return response.data as { ok: boolean; channel: 'stable' | 'beta' };
};

export const flashFirmware = async (ip: string, assetPath?: string) => {
  const response = await api.post('/harness/ota/flash', { ip, asset_path: assetPath });
  return response.data as { status: string; message: string };
};

// ------------------------------------------------------------------
// Pilot Arena APIs
// ------------------------------------------------------------------
export interface ArenaModel {
  name: string;
  path: string;
  format: string;
  size: number;
  modified: string;
  compatible: boolean;
}

export interface ArenaPilot {
  id: string;
  name: string;
  model_path: string;
  model_type: string;
  loaded_at: string;
}

export interface ArenaPrediction {
  status: boolean;
  record_index: number;
  user: { angle: number; throttle: number };
  pilot: { angle: number; throttle: number };
}

export interface ArenaPredictionPoint {
  index: number;
  user_angle: number;
  user_throttle: number;
  pilot_angle: number;
  pilot_throttle: number;
}

export interface ArenaMetricSummary {
  count: number;
  mae: number;
  rmse: number;
  bias: number;
  max_abs_error: number;
}

export interface ArenaPredictionsSummary {
  angle: ArenaMetricSummary | null;
  throttle: ArenaMetricSummary | null;
}

export interface ArenaPredictionsResponse {
  status: boolean;
  limit: number;
  points: ArenaPredictionPoint[];
  summary: ArenaPredictionsSummary;
}

export const listArenaModelTypes = async () => {
  const response = await api.get('/arena/model-types');
  return response.data;
};

export const listArenaModels = async (params: { workingDir?: string; modelType?: string } = {}) => {
  const response = await api.get('/arena/models', {
    params: {
      ...(params.workingDir ? { working_dir: params.workingDir } : {}),
      ...(params.modelType ? { model_type: params.modelType } : {}),
    },
  });
  return response.data as { models: ArenaModel[] };
};

export const loadArenaPilot = async (payload: {
  model_path: string;
  model_type: string;
  config_path?: string;
}) => {
  const response = await api.post('/arena/pilots/load', payload);
  return response.data as { status: boolean; pilot: ArenaPilot };
};

export const unloadArenaPilot = async (pilotId: string) => {
  const response = await api.delete(`/arena/pilots/${pilotId}`);
  return response.data;
};

export const predictArenaPilot = async (pilotId: string, payload: {
  record_index: number;
  config_path?: string;
  user_angle_field?: string;
  user_throttle_field?: string;
  pre_transformations?: string[];
  augmentations?: string[];
  post_transformations?: string[];
  brightness?: number | null;
  blur?: number | null;
}) => {
  const response = await api.post(`/arena/pilots/${pilotId}/predict`, payload);
  return response.data as ArenaPrediction;
};

export const getArenaPreviewUrl = (pilotId: string, params: {
  recordIndex: number;
  configPath?: string;
  userAngleField?: string;
  userThrottleField?: string;
  preTransformations?: string[];
  augmentations?: string[];
  postTransformations?: string[];
  brightness?: number | null;
  blur?: number | null;
}) => {
  const search = new URLSearchParams({
    record_index: String(params.recordIndex),
    t: String(Date.now()),
  });
  if (params.configPath) search.set('config_path', params.configPath);
  if (params.userAngleField) search.set('user_angle_field', params.userAngleField);
  if (params.userThrottleField) search.set('user_throttle_field', params.userThrottleField);
  if (params.preTransformations?.length) search.set('pre_transformations', params.preTransformations.join(','));
  if (params.augmentations?.length) search.set('augmentations', params.augmentations.join(','));
  if (params.postTransformations?.length) search.set('post_transformations', params.postTransformations.join(','));
  if (params.brightness !== undefined && params.brightness !== null) search.set('brightness', String(params.brightness));
  if (params.blur !== undefined && params.blur !== null) search.set('blur', String(params.blur));
  return `${API_URL}/arena/pilots/${pilotId}/preview?${search.toString()}`;
};

export const getArenaPredictions = async (pilotId: string, payload: {
  config_path?: string;
  start?: number;
  limit?: number;
  user_angle_field?: string;
  user_throttle_field?: string;
  pre_transformations?: string[];
  augmentations?: string[];
  post_transformations?: string[];
  brightness?: number | null;
  blur?: number | null;
}) => {
  const response = await api.post(`/arena/pilots/${pilotId}/predictions`, payload);
  return response.data as ArenaPredictionsResponse;
};

// ------------------------------------------------------------------
// Simulator Discovery APIs
// ------------------------------------------------------------------
export interface SimulatorHost {
  ip: string;
  port: number;
  latency_ms: number;
  reachable: boolean;
}

export const discoverSimulator = async (carPath?: string) => {
  const response = await api.post('/config/discover_simulator', { car_path: carPath });
  return response.data as { status: boolean; found: SimulatorHost[]; count: number; scanned: number; message: string };
};

export const saveSimulatorConfig = async (payload: {
  path: string;
  config: Record<string, string | number | boolean>;
}) => {
  const response = await api.post('/config/save_simulator', payload);
  return response.data as { status: boolean; message: string };
};

// ------------------------------------------------------------------
// Sim Collect APIs（模拟器采集：后端 SSH 到 Mac 启动 DonkeySim 跑采集）
// ------------------------------------------------------------------
export interface SimCollectStartParams {
  steps?: number;
  kp?: number;
  kd?: number;
  throttle?: number;
  min_throttle?: number;
  keep_sim?: boolean;
}

export type SimCollectJobState = 'pending' | 'running' | 'done' | 'error' | 'stopped';

export interface SimCollectResult {
  steps: number;
  mean_cte: number;
  max_cte: number;
  /** 0 = 未冲出赛道，1 = 冲出赛道 */
  crashed: number;
  result_out: string;
}

export interface SimCollectStatus {
  job_id: string;
  status: SimCollectJobState;
  step: number;
  steps_total: number;
  cte: number | null;
  speed: number | null;
  result: SimCollectResult | null;
  error: string | null;
  /** 最后 200 行日志 */
  logs: string[];
}

/** 启动采集；已有任务在跑时后端返回 409（调用方按 axios error 处理）。 */
export const startSimCollect = async (params: SimCollectStartParams = {}) => {
  const response = await api.post('/simcollect/start', params);
  return response.data as { job_id: string; status: SimCollectJobState };
};

export const getSimCollectStatus = async (jobId: string) => {
  const response = await api.get(`/simcollect/${jobId}/status`);
  return response.data as SimCollectStatus;
};

export const stopSimCollect = async (jobId: string) => {
  const response = await api.post(`/simcollect/${jobId}/stop`);
  return response.data as { job_id: string; status: SimCollectJobState };
};

export const createSimCollectEventStream = (jobId: string) => {
  return new EventSource(`${API_URL}/simcollect/${jobId}/events`);
};

// ------------------------------------------------------------------
// AI Config APIs（多供应商 AI 模型配置，issue #403；供 TE「AI 一键筛选」#402 等消费）
// 安全约定：后端永不返回明文 api_key / oauth token，只返回掩码与「是否已配置」。
// ------------------------------------------------------------------
export interface AiConfigAccount {
  id: string;
  name: string;
  api_key_masked: string | null;
  has_api_key: boolean;
  oauth_connected: boolean;
  base_url: string | null;
  models: string[] | null;
}

export interface AiConfigProvider {
  id: string;
  name: string;
  icon: string;
  base_url: string;
  oauth: boolean;
  api_format: 'openai' | 'anthropic' | string;
  custom: boolean;
  default_models: string[];
  // 该供应商是否已有可用凭据（任一账号有 API Key 或已连 OAuth）；后端列表接口返回。
  configured?: boolean;
  accounts: AiConfigAccount[];
}

export interface AiConfigProvidersResponse {
  providers: AiConfigProvider[];
  active_provider: string | null;
  active_account: string | null;
}

export interface AiActiveConfig {
  active_provider: string | null;
  name?: string;
  account_id?: string | null;
  account_name?: string | null;
  model?: string | null;
  base_url?: string;
  oauth?: boolean;
  configured: boolean;
}

export const listAiConfigProviders = async (): Promise<AiConfigProvidersResponse> => {
  const response = await api.get('/ai-config/providers');
  return response.data;
};

export const fetchActiveAiConfig = async (): Promise<AiActiveConfig> => {
  const response = await api.get('/ai-config/active');
  return response.data;
};

export const saveAiConfigAccount = async (
  providerId: string,
  payload: {
    account_id?: string;
    name?: string;
    api_key?: string;
    base_url?: string;
    models?: string[];
  },
): Promise<{ status: boolean; account: AiConfigAccount }> => {
  const response = await api.post(`/ai-config/providers/${providerId}`, payload);
  return response.data;
};

export const deleteAiConfigAccount = async (
  providerId: string,
  accountId: string,
): Promise<{ status: boolean }> => {
  const response = await api.delete(`/ai-config/providers/${providerId}/accounts/${accountId}`);
  return response.data;
};

export const setActiveAiProvider = async (
  providerId: string,
  accountId?: string | null,
): Promise<AiActiveConfig> => {
  const response = await api.post(`/ai-config/providers/${providerId}/active`, {
    account_id: accountId ?? null,
  });
  return response.data;
};

export const createCustomAiProvider = async (payload: {
  name: string;
  base_url: string;
  models?: string[];
  api_format?: string;
  provider_id?: string;
}): Promise<{ status: boolean; provider_id: string }> => {
  const response = await api.post('/ai-config/custom', payload);
  return response.data;
};

export const deleteCustomAiProvider = async (
  providerId: string,
): Promise<{ status: boolean }> => {
  const response = await api.delete(`/ai-config/custom/${providerId}`);
  return response.data;
};

export interface AiOAuthDeviceCode {
  status: boolean;
  device_code: string;
  user_code: string;
  verification_uri: string;
  expires_in: number;
  interval: number;
}

export const startAiOAuthDeviceCode = async (
  providerId = 'codex',
): Promise<AiOAuthDeviceCode> => {
  const response = await api.post('/ai-config/oauth/device-code', { provider_id: providerId });
  return response.data;
};

export interface AiOAuthPollResult {
  status: 'pending' | 'expired' | 'success' | 'error';
  account?: AiConfigAccount;
  detail?: string;
}

export const pollAiOAuthDeviceCode = async (
  deviceCode: string,
  userCode?: string,
): Promise<AiOAuthPollResult> => {
  const response = await api.post('/ai-config/oauth/poll', {
    device_code: deviceCode,
    user_code: userCode,
  });
  return response.data;
};

export interface AiConfigTestResult {
  ok: boolean;
  message: string;
  status_code?: number;
  latency_ms?: number;
  detail?: string;
}

export const testAiConfigConnection = async (payload?: {
  provider_id?: string;
  account_id?: string;
}): Promise<AiConfigTestResult> => {
  const response = await api.post('/ai-config/test', payload ?? {});
  return response.data;
};
