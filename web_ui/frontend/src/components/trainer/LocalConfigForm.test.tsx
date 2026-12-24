import '@testing-library/jest-dom/vitest';
import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { LanguageProvider } from '@/i18n';
import { LocalConfigForm } from './LocalConfigForm';
import { useStore, type TrainerLocalConfig } from '../../store/useStore';
import type { TrainerTub } from '../../services/api';

const renderForm = (
  config: Partial<TrainerLocalConfig> = {},
  onConfigChange = vi.fn()
) =>
  render(
    <LanguageProvider>
      <LocalConfigForm
        config={{ ...useStore.getState().trainerLocalConfig, ...config }}
        onConfigChange={onConfigChange}
        tubCandidates={[] as TrainerTub[]}
        currentTubPath=""
      />
    </LanguageProvider>
  );

describe('LocalConfigForm 车载电脑：只剩 Tub 选择器', () => {
  it('只显示 Tub 选择器与工作目录，不再内嵌高级选项折叠行', () => {
    const { container } = renderForm();

    expect(screen.getByLabelText('Tub Path')).toBeInTheDocument();
    // 高级折叠行与模型/超参数字段已迁出（LocalAdvancedFields 独立渲染）
    expect(screen.queryByRole('button', { name: 'Advanced' })).toBeNull();
    expect(
      screen.queryByPlaceholderText('e.g. my_model')
    ).toBeNull();
    expect(screen.queryByText('Batch Size')).toBeNull();
    expect(container.querySelectorAll('select')).toHaveLength(1);
  });

  it('手动输入 tub 路径触发 onConfigChange({ tub })', () => {
    const onConfigChange = vi.fn();
    renderForm({}, onConfigChange);

    const input = screen.getByDisplayValue('./data');
    fireEvent.change(input, { target: { value: './data2' } });
    expect(onConfigChange).toHaveBeenCalledWith({ tub: './data2' });
  });
});
