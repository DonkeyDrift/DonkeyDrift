import React from 'react';
import { useTranslation } from '@/i18n';
import type { TrainerLocalConfig } from '../../store/useStore';
import { MODEL_TYPES } from './modelTypes';

interface LocalAdvancedFieldsProps {
  config: TrainerLocalConfig;
  onConfigChange: (patch: Partial<TrainerLocalConfig>) => void;
}

/**
 * 车载 Linux 电脑的高级内容（模型配置 + 训练超参数），
 * 由 TrainerPage 嵌在独立 AdvancedOptions 折叠区域里渲染。
 * advancedEnabled 的展开语义由折叠容器（AdvancedOptions.onToggle）接管。
 */
export const LocalAdvancedFields: React.FC<LocalAdvancedFieldsProps> = ({
  config,
  onConfigChange,
}) => {
  const { t } = useTranslation();

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <div className="space-y-1">
          <label className="text-xs text-zinc-500">{t('trainer.modelName')}</label>
          <input
            type="text"
            value={config.model}
            onChange={(e) => onConfigChange({ model: e.target.value })}
            placeholder={t('trainer.modelNamePlaceholder')}
            className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
          />
        </div>

        <div className="space-y-1">
          <label className="text-xs text-zinc-500">{t('trainer.modelType')}</label>
          <select
            value={config.modelType}
            onChange={(e) => onConfigChange({ modelType: e.target.value })}
            className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
          >
            {MODEL_TYPES.map((type) => (
              <option key={type} value={type}>{type}</option>
            ))}
          </select>
        </div>

        <div className="space-y-1 lg:col-span-2">
          <label className="text-xs text-zinc-500">{t('trainer.transferModel')}</label>
          <input
            type="text"
            value={config.transfer}
            onChange={(e) => onConfigChange({ transfer: e.target.value })}
            placeholder={t('trainer.transferPlaceholder')}
            className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
          />
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <div className="space-y-1">
          <label className="text-xs text-zinc-500">{t('trainer.batchSize')}</label>
          <input
            type="number"
            value={config.batchSize}
            onChange={(e) => onConfigChange({ batchSize: parseInt(e.target.value, 10) })}
            className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
          />
        </div>

        <div className="space-y-1">
          <label className="text-xs text-zinc-500">{t('trainer.trainTestSplit')}</label>
          <input
            type="number"
            step="0.01"
            min="0"
            max="1"
            value={config.trainTestSplit}
            onChange={(e) => onConfigChange({ trainTestSplit: parseFloat(e.target.value) })}
            className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
          />
        </div>

        <div className="space-y-1">
          <label className="text-xs text-zinc-500">{t('trainer.maxEpochs')}</label>
          <input
            type="number"
            value={config.maxEpochs}
            onChange={(e) => onConfigChange({ maxEpochs: parseInt(e.target.value, 10) })}
            className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
          />
        </div>

        <div className="space-y-1">
          <label className="text-xs text-zinc-500">{t('trainer.learningRate')}</label>
          <input
            type="number"
            step="0.0001"
            value={config.learningRate}
            onChange={(e) => onConfigChange({ learningRate: parseFloat(e.target.value) })}
            className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
          />
        </div>

        <div className="space-y-1">
          <label className="text-xs text-zinc-500">{t('trainer.earlyStopPatience')}</label>
          <input
            type="number"
            value={config.earlyStopPatience}
            onChange={(e) => onConfigChange({ earlyStopPatience: parseInt(e.target.value, 10) })}
            className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
          />
        </div>

        <div className="space-y-1">
          <label className="text-xs text-zinc-500">{t('trainer.pruneValLossLimit')}</label>
          <input
            type="number"
            step="0.1"
            value={config.pruneValLossDegradationLimit}
            onChange={(e) => onConfigChange({ pruneValLossDegradationLimit: parseFloat(e.target.value) })}
            className="w-full rounded-md border border-zinc-700 bg-zinc-800 px-3 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-cyan-500 focus:border-transparent"
          />
        </div>

        <label className="flex items-center gap-2 cursor-pointer">
          <input
            type="checkbox"
            checked={config.showPlot}
            onChange={(e) => onConfigChange({ showPlot: e.target.checked })}
            className="w-4 h-4 rounded border-zinc-700 bg-zinc-950 text-cyan-600 focus:ring-cyan-600"
          />
          <span className="text-xs text-zinc-400">{t('trainer.showPlot')}</span>
        </label>

        <label className="flex items-center gap-2 cursor-pointer">
          <input
            type="checkbox"
            checked={config.useEarlyStop}
            onChange={(e) => onConfigChange({ useEarlyStop: e.target.checked })}
            className="w-4 h-4 rounded border-zinc-700 bg-zinc-950 text-cyan-600 focus:ring-cyan-600"
          />
          <span className="text-xs text-zinc-400">{t('trainer.useEarlyStop')}</span>
        </label>

        <label className="flex items-center gap-2 cursor-pointer">
          <input
            type="checkbox"
            checked={config.createTfLite}
            onChange={(e) => onConfigChange({ createTfLite: e.target.checked })}
            className="w-4 h-4 rounded border-zinc-700 bg-zinc-950 text-cyan-600 focus:ring-cyan-600"
          />
          <span className="text-xs text-zinc-400">{t('trainer.createTfLite')}</span>
        </label>
      </div>
    </div>
  );
};
