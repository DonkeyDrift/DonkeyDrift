import React from 'react';
import { SlidersHorizontal } from 'lucide-react';
import { SectionCardTitle } from '../ui/SectionCardTitle';
import { TubSelector } from './TubSelector';
import { useStore, type TrainerLocalConfig } from '../../store/useStore';
import { useTranslation } from '@/i18n';
import type { TrainerTub } from '../../services/api';

interface LocalConfigFormProps {
  config: TrainerLocalConfig;
  onConfigChange: (patch: Partial<TrainerLocalConfig>) => void;
  tubCandidates: TrainerTub[];
  currentTubPath: string;
}

/**
 * 车载 Linux 电脑训练配置卡：只保留 Tub 选择器与工作目录提示。
 * 模型配置/超参数移入 TrainerPage 的独立 AdvancedOptions（LocalAdvancedFields）。
 */
export const LocalConfigForm: React.FC<LocalConfigFormProps> = ({
  config,
  onConfigChange,
  tubCandidates,
  currentTubPath,
}) => {
  const { t } = useTranslation();
  const { configPath } = useStore();

  return (
    <div className="bg-zinc-900 border border-zinc-800 rounded-lg p-4 space-y-4">
      <SectionCardTitle
        icon={<SlidersHorizontal className="w-5 h-5" />}
        title={t('trainer.trainingConfig')}
      />

      <div className="space-y-1">
        <TubSelector
          tub={config.tub}
          onTubChange={(v) => onConfigChange({ tub: v })}
          tubCandidates={tubCandidates}
          currentTubPath={currentTubPath}
        />
        <div className="text-xs text-zinc-600">{t('trainer.workingDir', { path: configPath })}</div>
      </div>
    </div>
  );
};
