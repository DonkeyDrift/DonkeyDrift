import { useEffect, useRef } from 'react';
import { useStore } from '../store/useStore';
import { useWheelSimStore } from '../store/useWheelSimStore';
import { loadWheelProfile, saveWheelProfile } from '../services/api';
import { mergeWheelSimConfig } from '../lib/wheelSimMapping';

const SAVE_DEBOUNCE_MS = 800;

/**
 * wheel profile 服务端同步（<car>/wheel_profile.json，schema v2）：
 * - configPath 就绪时 hydrate：服务端为权威（localStorage 只是离线缓存）；
 * - 配置变更后防抖写回；后端不可达时静默（继续用本地缓存）。
 *
 * 挂在 DrivePage（方向盘输入源消费处）。写回的 profile 由服务端
 * merge_wheel_profile 规范化后再落盘，车端 WheelFfb Part 消费同一份文件。
 */
export function useWheelProfileSync() {
  const configPath = useStore((s) => s.configPath);
  const config = useWheelSimStore((s) => s.config);
  const hydratedRef = useRef<string>('');
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // hydrate：切换项目时拉取服务端 profile（服务端 > localStorage 缓存）
  useEffect(() => {
    if (!configPath) return;
    let alive = true;
    loadWheelProfile(configPath)
      .then((data) => {
        if (!alive || !data?.profile) return;
        useWheelSimStore.setState({ config: mergeWheelSimConfig(data.profile as never) });
        hydratedRef.current = configPath;
      })
      .catch(() => {
        // 后端不可达/无项目：保留 localStorage 缓存，不打扰用户
      });
    return () => {
      alive = false;
    };
  }, [configPath]);

  // 防抖写回（仅 hydrate 之后的修改；换项目时取消在途写回避免串写）
  useEffect(() => {
    if (!configPath || hydratedRef.current !== configPath) return;
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => {
      saveWheelProfile(configPath, config as unknown as Record<string, unknown>).catch(() => {
        // 离线容错：本地缓存仍在
      });
    }, SAVE_DEBOUNCE_MS);
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, [configPath, config]);
}
