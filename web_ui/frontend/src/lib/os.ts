// 本机（浏览器所在电脑）的操作系统探测：Trainer 的 mypc 标签按系统显示
// 「本机（Mac）/（Windows）/（Linux）」；识别不了时返回 null（仅显示「本机」）。
export type LocalOs = 'mac' | 'windows' | 'linux';

export function detectLocalOs(): LocalOs | null {
  const nav = typeof navigator !== 'undefined' ? navigator : undefined;
  const ua = (nav?.userAgent || '').toLowerCase();
  const platform = (nav?.platform || '').toLowerCase();
  const uadPlatform = (
    nav as (Navigator & { userAgentData?: { platform?: string } }) | undefined
  )?.userAgentData?.platform?.toLowerCase() ?? '';
  if (platform.includes('mac') || uadPlatform.includes('mac') || ua.includes('mac os') || ua.includes('macintosh')) {
    return 'mac';
  }
  if (platform.includes('win') || uadPlatform.includes('win') || ua.includes('windows')) {
    return 'windows';
  }
  if (platform.includes('linux') || uadPlatform.includes('linux') || ua.includes('linux') || ua.includes('x11')) {
    return 'linux';
  }
  return null;
}

export const LOCAL_OS_LABELS: Record<LocalOs, string> = {
  mac: 'Mac',
  windows: 'Windows',
  linux: 'Linux',
};
