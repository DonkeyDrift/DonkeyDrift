import React, { useMemo } from 'react';
import { useTranslation } from '@/i18n';
import { detectLocalOs, LOCAL_OS_LABELS } from '../../lib/os';

export type TrainerMode = 'mypc' | 'local' | 'online';

interface ModeTabsProps {
  mode: TrainerMode;
  onChange: (mode: TrainerMode) => void;
}

const MODES: { value: TrainerMode; labelKey: string }[] = [
  { value: 'mypc', labelKey: 'trainer.tabMyPc' },
  { value: 'local', labelKey: 'trainer.tabLocal' },
  { value: 'online', labelKey: 'trainer.tabCloud' },
];

export const ModeTabs: React.FC<ModeTabsProps> = ({ mode, onChange }) => {
  const { t } = useTranslation();
  // mypc = 浏览器所在电脑：标签按本机系统显示「本机 (Mac)/(Windows)/(Linux)」（#677，#691）
  const localOs = useMemo(() => detectLocalOs(), []);

  const labelOf = (value: TrainerMode, labelKey: string) => {
    if (value !== 'mypc') return t(labelKey);
    return localOs ? t(labelKey, { os: LOCAL_OS_LABELS[localOs] }) : t('trainer.tabMyPcNoOs');
  };

  return (
    <div className="flex bg-zinc-900 rounded-full p-1 border border-zinc-800">
      {MODES.map(({ value, labelKey }) => (
        <button
          key={value}
          onClick={() => onChange(value)}
          className={`px-4 py-1.5 rounded-full text-sm font-medium transition-colors ${
            mode === value
              ? 'bg-cyan-600 text-white'
              : 'text-zinc-400 hover:text-zinc-200'
          }`}
        >
          {labelOf(value, labelKey)}
        </button>
      ))}
    </div>
  );
};
