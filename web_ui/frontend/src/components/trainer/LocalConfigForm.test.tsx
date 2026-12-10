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

describe('LocalConfigForm 车载电脑模型字段折叠进高级选项', () => {
  it('默认（高级选项收起）：只显示 Tub 选择器，不渲染模型名称/类型/迁移模型', () => {
    const { container } = renderForm();

    // Tub 选择器始终可见
    expect(screen.getByLabelText('Tub Path')).toBeInTheDocument();
    // 模型字段折叠：无模型名称/迁移模型输入、唯一的下拉是 Tub 选择器
    expect(
      screen.queryByPlaceholderText('e.g. my_model')
    ).toBeNull();
    expect(screen.queryByText('Transfer Model (optional)')).toBeNull();
    expect(container.querySelectorAll('select')).toHaveLength(1);
  });

  it('展开高级选项：渲染模型名称/类型/迁移模型与超参数', () => {
    const { container } = renderForm({ advancedEnabled: true });

    expect(
      screen.getByPlaceholderText('e.g. my_model')
    ).toBeInTheDocument();
    expect(
      screen.getByPlaceholderText('path to base model')
    ).toBeInTheDocument();
    // Tub 选择器 + 模型类型 = 2 个下拉
    expect(container.querySelectorAll('select')).toHaveLength(2);
    expect(screen.getByText('Batch Size')).toBeInTheDocument();
  });

  it('点击「高级选项」行切换 advancedEnabled', () => {
    const onConfigChange = vi.fn();
    renderForm({ advancedEnabled: false }, onConfigChange);

    fireEvent.click(
      screen.getByRole('button', { name: 'Advanced' })
    );
    expect(onConfigChange).toHaveBeenCalledWith({ advancedEnabled: true });
  });

  it('展开后编辑模型名称触发 onConfigChange({ model })', () => {
    const onConfigChange = vi.fn();
    renderForm({ advancedEnabled: true }, onConfigChange);

    fireEvent.change(
      screen.getByPlaceholderText('e.g. my_model'),
      { target: { value: 'pilot_v2' } }
    );
    expect(onConfigChange).toHaveBeenCalledWith({ model: 'pilot_v2' });
  });
});
