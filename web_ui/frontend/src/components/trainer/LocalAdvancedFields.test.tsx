import '@testing-library/jest-dom/vitest';
import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { LanguageProvider } from '@/i18n';
import { LocalAdvancedFields } from './LocalAdvancedFields';
import { useStore, type TrainerLocalConfig } from '../../store/useStore';

const renderFields = (
  config: Partial<TrainerLocalConfig> = {},
  onConfigChange = vi.fn()
) =>
  render(
    <LanguageProvider>
      <LocalAdvancedFields
        config={{ ...useStore.getState().trainerLocalConfig, ...config }}
        onConfigChange={onConfigChange}
      />
    </LanguageProvider>
  );

describe('LocalAdvancedFields 车载电脑高级内容', () => {
  it('渲染模型名称/类型/迁移模型与全部超参数', () => {
    const { container } = renderFields();

    expect(
      screen.getByPlaceholderText('e.g. my_model')
    ).toBeInTheDocument();
    expect(
      screen.getByPlaceholderText('path to base model')
    ).toBeInTheDocument();
    expect(screen.getByText('Batch Size')).toBeInTheDocument();
    expect(screen.getByText('Max Epochs')).toBeInTheDocument();
    expect(screen.getByText('Learning Rate')).toBeInTheDocument();
    expect(container.querySelectorAll('select')).toHaveLength(1);
  });

  it('编辑模型名称触发 onConfigChange({ model })', () => {
    const onConfigChange = vi.fn();
    renderFields({}, onConfigChange);

    fireEvent.change(screen.getByPlaceholderText('e.g. my_model'), {
      target: { value: 'pilot_v2' },
    });
    expect(onConfigChange).toHaveBeenCalledWith({ model: 'pilot_v2' });
  });

  it('切换「生成 TF Lite」触发 onConfigChange({ createTfLite })', () => {
    const onConfigChange = vi.fn();
    const { container } = renderFields(
      { createTfLite: true },
      onConfigChange
    );

    // showPlot / useEarlyStop / createTfLite 三个复选框，最后一个为 createTfLite
    const boxes = Array.from(
      container.querySelectorAll('input[type="checkbox"]')
    ) as HTMLInputElement[];
    fireEvent.click(boxes[boxes.length - 1]);
    expect(onConfigChange).toHaveBeenCalledWith({ createTfLite: false });
  });
});
