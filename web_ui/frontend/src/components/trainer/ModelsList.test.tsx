import '@testing-library/jest-dom/vitest';
import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { ModelsList, computeHoverPlacement, HOVER_PREVIEW_W, HOVER_PREVIEW_H } from './ModelsList';

// 回归测试（issue 001）：loss 曲线浮窗遮挡相邻行操作按钮。
// 修复后：悬停不再弹出；点击 loss 徽章打开真正的 modal（遮罩 + 居中 +
// 点击遮罩 / X / Esc 关闭），不再覆盖列表按钮。

vi.mock('@/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    lang: 'zh',
  }),
}));

const mockListModels = vi.fn();
const mockLoadModelToCar = vi.fn<(...args: unknown[]) => Promise<{ message: string }>>(
  () => Promise.resolve({ message: 'ok' }),
);
vi.mock('../../services/api', () => ({
  listModels: (...args: unknown[]) => mockListModels(...args),
  deleteModel: vi.fn(() => Promise.resolve()),
  downloadModelUrl: vi.fn(() => '/download'),
  loadModelToCar: (...args: unknown[]) => mockLoadModelToCar(...args),
  importModel: vi.fn(() => Promise.resolve()),
  uploadModelLoss: vi.fn(() => Promise.resolve()),
  // NpuConvertModal 依赖（行内「转 NPU」按钮打开弹窗时才会调用）
  getAimoKeyStatus: vi.fn(() => Promise.resolve({ sdk: true, key: true, keySource: 'env' })),
  listTrainerTubs: vi.fn(() => Promise.resolve({ tubs: [], current_tub_path: '' })),
  startAimoConvert: vi.fn(() => Promise.resolve({ job_id: 'j1', status: 'pending' })),
  stopTrain: vi.fn(() => Promise.resolve()),
  getJobStatus: vi.fn(() => Promise.resolve({ result_path: null })),
  createLogStream: vi.fn(() => ({ onmessage: null, onerror: null, close: vi.fn() })),
  API_URL: 'http://localhost',
  getApiErrorMessage: vi.fn(() => 'error'),
}));

vi.mock('../../store/useStore', () => ({
  useStore: () => ({ configPath: '/models', trainingJob: null }),
}));

const models = [
  {
    name: 'm1.tflite',
    size: 1024,
    modified: '2026-09-04T00:00:00Z',
    path: '/models/m1.tflite',
    previewPath: '/previews/m1.png',
    finalLoss: 0.1234,
    bestLoss: 0.1,
  },
  {
    name: 'm2.tflite',
    size: 2048,
    modified: '2026-09-04T00:00:00Z',
    path: '/models/m2.tflite',
    finalLoss: 0.5678,
  },
  {
    name: 'm3.tflite',
    size: 4096,
    modified: '2026-09-04T00:00:00Z',
    path: '/models/m3.tflite',
  },
];

describe('ModelsList', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockListModels.mockResolvedValue({ models });
  });

  it('悬停有 loss 图的模型行延迟后显示 loss 曲线浮窗，移出消失', async () => {
    render(<ModelsList />);
    await waitFor(() => expect(screen.getByText('m1.tflite')).toBeInTheDocument());

    const row = screen.getByText('m1.tflite').closest('div.bg-zinc-950');
    fireEvent.mouseEnter(row!);

    // 防抖：尚未到 300ms 阈值，浮窗不出现
    expect(screen.queryByTestId('loss-chart-tooltip')).toBeNull();

    await waitFor(
      () => expect(screen.getByTestId('loss-chart-tooltip')).toBeInTheDocument(),
      { timeout: 1500 },
    );

    // 移动光标位置不变：不再跟随光标（Issue #746）
    const tooltip = screen.getByTestId('loss-chart-tooltip');
    const leftBefore = tooltip.style.left;
    const topBefore = tooltip.style.top;
    fireEvent.mouseMove(row!, { clientX: 500, clientY: 500 });
    expect(tooltip.style.left).toBe(leftBefore);
    expect(tooltip.style.top).toBe(topBefore);

    fireEvent.mouseLeave(row!);
    expect(screen.queryByTestId('loss-chart-tooltip')).toBeNull();
  });

  it('Issue #746：宽屏左侧有空位时钉在「已训练模型」卡片左边、左栏下方', () => {
    const grid = document.createElement('div');
    grid.setAttribute('data-trainer-grid', '');
    const leftCol = document.createElement('div');
    const rightCol = document.createElement('div');
    const card = document.createElement('div');
    rightCol.appendChild(card);
    grid.append(leftCol, rightCol);

    // 桌面 1440×900：卡片在右栏 [740..1400, 300..660]，左栏底部在 280（在卡片之上）
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 900 });
    leftCol.getBoundingClientRect = () =>
      ({ left: 24, right: 716, top: 60, bottom: 280, width: 692, height: 220 } as DOMRect);
    card.getBoundingClientRect = () =>
      ({ left: 740, right: 1400, top: 300, bottom: 660, width: 660, height: 360 } as DOMRect);

    const p = computeHoverPlacement(card);
    expect(p).toEqual({ kind: 'fixed', left: 740 - HOVER_PREVIEW_W - 12, top: 300 });
  });

  it('Issue #746：左栏向下侵入卡片纵向范围但下方仍够放时，下移到左栏底部以下', () => {
    const grid = document.createElement('div');
    grid.setAttribute('data-trainer-grid', '');
    const leftCol = document.createElement('div');
    const card = document.createElement('div');
    grid.append(leftCol, card);

    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 900 });
    // 左栏底部在 360，卡片在 [300..700]：360+12+230 = 602 <= 700，仍可钉在左栏下方
    leftCol.getBoundingClientRect = () =>
      ({ left: 24, right: 716, top: 60, bottom: 360, width: 692, height: 300 } as DOMRect);
    card.getBoundingClientRect = () =>
      ({ left: 740, right: 1400, top: 300, bottom: 700, width: 660, height: 400 } as DOMRect);

    const p = computeHoverPlacement(card);
    expect(p).toEqual({ kind: 'fixed', left: 740 - HOVER_PREVIEW_W - 12, top: 372 });
  });

  it('Issue #746：左侧空间不足（窄屏单列）或左栏展开占满时退回 inline（卡片内列表下方）', () => {
    const grid = document.createElement('div');
    grid.setAttribute('data-trainer-grid', '');
    const leftCol = document.createElement('div');
    const card = document.createElement('div');
    grid.append(leftCol, card);

    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 900 });
    // 场景 1：窄屏单列，card.left = 16，左侧放不下
    leftCol.getBoundingClientRect = () =>
      ({ left: 16, right: 374, top: 60, bottom: 260, width: 358, height: 200 } as DOMRect);
    card.getBoundingClientRect = () =>
      ({ left: 16, right: 374, top: 300, bottom: 660, width: 358, height: 360 } as DOMRect);
    expect(computeHoverPlacement(card)).toEqual({ kind: 'inline' });

    // 场景 2：桌面两栏但高级选项展开，左栏内容（子元素）拉到 bottom = 600，卡片下只剩 60px < HOVER_PREVIEW_H
    const expanded = document.createElement('div');
    leftCol.appendChild(expanded);
    expanded.getBoundingClientRect = () =>
      ({ left: 24, right: 716, top: 60, bottom: 600, width: 692, height: 540 } as DOMRect);
    card.getBoundingClientRect = () =>
      ({ left: 740, right: 1400, top: 300, bottom: 300 + HOVER_PREVIEW_H + 100, width: 660, height: HOVER_PREVIEW_H + 100 } as DOMRect);
    expect(computeHoverPlacement(card)).toEqual({ kind: 'inline' });
  });

  it('Issue #746：左栏容器被 grid 拉伸到与右栏同高，但内容只到上方——仍按内容底边判定左侧有空位', () => {
    // 真机实测：左栏是 grid item（align-items:stretch），容器盒 bottom=664 与卡片底齐平，
    // 但它最后一个子元素（高级选项折叠面板）bottom=302，在卡片顶 342 之上 → 左侧其实有空白。
    // 误用容器盒底边会永远判成"左侧被占满"，全部退回 inline 并触发悬停闪烁死循环。
    const grid = document.createElement('div');
    grid.setAttribute('data-trainer-grid', '');
    const leftCol = document.createElement('div');
    const child = document.createElement('div');
    leftCol.appendChild(child);
    const card = document.createElement('div');
    grid.append(leftCol, card);

    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 900 });
    leftCol.getBoundingClientRect = () =>
      ({ left: 92, right: 704, top: 68, bottom: 664, width: 612, height: 596 } as DOMRect);
    child.getBoundingClientRect = () =>
      ({ left: 92, right: 704, top: 248, bottom: 302, width: 612, height: 54 } as DOMRect);
    card.getBoundingClientRect = () =>
      ({ left: 728, right: 1340, top: 342, bottom: 664, width: 612, height: 322 } as DOMRect);

    expect(computeHoverPlacement(card)).toEqual({
      kind: 'fixed',
      left: 728 - HOVER_PREVIEW_W - 12,
      top: 342,
    });
  });

  it('Issue #746：inline 回退渲染在列表下方（放上方会让行离开光标触发 mouseleave，形成闪烁死循环）', async () => {
    // jsdom 无布局（rect 全 0）→ computeHoverPlacement 走 inline
    render(<ModelsList />);
    await waitFor(() => expect(screen.getByText('m1.tflite')).toBeInTheDocument());

    const row = screen.getByText('m1.tflite').closest('div.bg-zinc-950');
    fireEvent.mouseEnter(row!);
    await waitFor(
      () => expect(screen.getByTestId('loss-chart-tooltip')).toBeInTheDocument(),
      { timeout: 1500 },
    );

    const tip = screen.getByTestId('loss-chart-tooltip');
    expect(tip.getAttribute('data-placement')).toBe('inline');
    const list = row!.closest('.max-h-64')!;
    // 列表在文档顺序上先于预览：预览插入不改变任何行的位置
    expect(list.compareDocumentPosition(tip) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it('Issue #749：fixed 预览 Portal 到 body，不留在卡片子树里（section 的 content-visibility:auto 会成为 fixed 包含块）', async () => {
    render(<ModelsList />);
    await waitFor(() => expect(screen.getByText('m1.tflite')).toBeInTheDocument());

    // 把卡片伪造成宽屏两栏下的几何：左侧有空间 → fixed
    const card = screen.getByText('trainer.trainedModels').closest('div.bg-zinc-900') as HTMLElement;
    card.getBoundingClientRect = () =>
      ({ left: 740, right: 1400, top: 300, bottom: 700, width: 660, height: 400 } as DOMRect);

    const row = screen.getByText('m1.tflite').closest('div.bg-zinc-950');
    fireEvent.mouseEnter(row!);
    await waitFor(
      () => expect(screen.getByTestId('loss-chart-tooltip')).toBeInTheDocument(),
      { timeout: 1500 },
    );

    const tip = screen.getByTestId('loss-chart-tooltip');
    expect(tip.getAttribute('data-placement')).toBe('fixed');
    expect(tip.parentElement).toBe(document.body);
    expect(card.contains(tip)).toBe(false);
    expect(tip.style.left).toBe(`${740 - HOVER_PREVIEW_W - 12}px`);
    expect(tip.style.top).toBe('300px');
  });

  it('Issue #746：悬停显示后滚动页面立即隐藏预览', async () => {
    render(<ModelsList />);
    await waitFor(() => expect(screen.getByText('m1.tflite')).toBeInTheDocument());

    const row = screen.getByText('m1.tflite').closest('div.bg-zinc-950');
    fireEvent.mouseEnter(row!);
    await waitFor(
      () => expect(screen.getByTestId('loss-chart-tooltip')).toBeInTheDocument(),
      { timeout: 1500 },
    );

    fireEvent.scroll(window);
    expect(screen.queryByTestId('loss-chart-tooltip')).toBeNull();
  });

  it('点击 loss 徽章打开 modal', async () => {
    render(<ModelsList />);
    await waitFor(() => expect(screen.getByText('m1.tflite')).toBeInTheDocument());

    fireEvent.click(screen.getByRole('button', { name: 'trainer.viewLossChart' }));

    const overlay = screen.getByTestId('loss-chart-overlay');
    expect(overlay).toBeInTheDocument();
    // 全屏遮罩而非跟随行的 fixed popover
    expect(overlay.className).toContain('fixed inset-0');
    const img = screen.getByRole('img', { name: 'trainer.lossChartAlt' });
    expect(img).toBeInTheDocument();
    expect(img.getAttribute('src')).toContain('/trainer/models/preview?path=');
    expect(img.getAttribute('src')).toContain(encodeURIComponent(models[0].previewPath));
  });

  it('点击遮罩关闭 modal', async () => {
    render(<ModelsList />);
    await waitFor(() => expect(screen.getByText('m1.tflite')).toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: 'trainer.viewLossChart' }));

    fireEvent.click(screen.getByTestId('loss-chart-overlay'));

    expect(screen.queryByTestId('loss-chart-overlay')).toBeNull();
  });

  it('按 Esc 关闭 modal', async () => {
    render(<ModelsList />);
    await waitFor(() => expect(screen.getByText('m1.tflite')).toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: 'trainer.viewLossChart' }));

    fireEvent.keyDown(window, { key: 'Escape' });

    expect(screen.queryByTestId('loss-chart-overlay')).toBeNull();
  });

  it('点击 X 按钮关闭 modal', async () => {
    render(<ModelsList />);
    await waitFor(() => expect(screen.getByText('m1.tflite')).toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: 'trainer.viewLossChart' }));

    fireEvent.click(screen.getByRole('button', { name: 'trainer.close' }));

    expect(screen.queryByTestId('loss-chart-overlay')).toBeNull();
  });

  it('点击操作按钮（删除）不会误触打开 loss modal', async () => {
    render(<ModelsList />);
    await waitFor(() => expect(screen.getByText('m1.tflite')).toBeInTheDocument());

    fireEvent.click(screen.getAllByRole('button', { name: 'trainer.deleteModel' })[0]);

    expect(screen.queryByTestId('loss-chart-overlay')).toBeNull();
    expect(screen.getByText('trainer.deleteConfirm')).toBeInTheDocument();
  });

  it('点击操作按钮（复制路径）不会误触打开 loss modal', async () => {
    Object.assign(window.navigator, {
      clipboard: { writeText: vi.fn().mockResolvedValue(undefined) },
    });
    render(<ModelsList />);
    await waitFor(() => expect(screen.getByText('m1.tflite')).toBeInTheDocument());

    fireEvent.click(screen.getAllByRole('button', { name: 'trainer.copyPath' })[0]);

    expect(screen.queryByTestId('loss-chart-overlay')).toBeNull();
  });

  it('无 loss 数据的模型显示补传入口与无数据提示', async () => {
    render(<ModelsList />);
    await waitFor(() => expect(screen.getByText('m3.tflite')).toBeInTheDocument());

    expect(screen.getByText('trainer.noLossData')).toBeInTheDocument();
    // m2（无图但有 finalLoss）与 m3（完全无 loss）都提供补传入口
    expect(screen.getAllByRole('button', { name: 'trainer.uploadLoss' })).toHaveLength(2);
  });

  it('点击补传按钮打开补传对话框', async () => {
    render(<ModelsList />);
    await waitFor(() => expect(screen.getByText('m3.tflite')).toBeInTheDocument());

    fireEvent.click(screen.getAllByRole('button', { name: 'trainer.uploadLoss' })[1]);

    expect(screen.getByTestId('upload-loss-dialog')).toBeInTheDocument();
  });

  it('加载到车端传相对路径 ./models/<name>（后端拒绝绝对路径）', async () => {
    // 回归：列表项 m.path 是绝对路径，而 /drive/load_model 只接受 models/
    // 内的相对路径；直接传 m.path 会 400「model_path 必须是相对路径」。
    render(<ModelsList />);
    await waitFor(() => expect(screen.getByText('m1.tflite')).toBeInTheDocument());

    fireEvent.click(screen.getAllByRole('button', { name: 'trainer.loadToCar' })[0]);

    await waitFor(() =>
      expect(mockLoadModelToCar).toHaveBeenCalledWith('./models/m1.tflite', '/models'),
    );
  });

  it('可转换类型的行显示「转 NPU」按钮，点击打开弹窗并预填路径', async () => {
    render(<ModelsList />);
    await waitFor(() => expect(screen.getByText('m1.tflite')).toBeInTheDocument());

    // 三个 .tflite 行都有按钮
    expect(screen.getAllByRole('button', { name: 'trainer.npuConvert' })).toHaveLength(3);

    fireEvent.click(screen.getAllByRole('button', { name: 'trainer.npuConvert' })[0]);

    const dialog = screen.getByTestId('npu-convert-dialog');
    expect(dialog).toBeInTheDocument();
    expect(
      screen.getByTestId('npu-model-path').getAttribute('value'),
    ).toBe(models[0].path);
  });

  it('.h5 / .aidem 行不显示「转 NPU」按钮', async () => {
    mockListModels.mockResolvedValue({
      models: [
        { name: 'pilot.h5', size: 1, modified: '2026-10-01T00:00:00Z', path: '/m/pilot.h5' },
        { name: 'pilot.aidem', size: 1, modified: '2026-10-01T00:00:00Z', path: '/m/pilot.aidem' },
      ],
    });
    render(<ModelsList />);
    await waitFor(() => expect(screen.getByText('pilot.h5')).toBeInTheDocument());

    expect(screen.queryByRole('button', { name: 'trainer.npuConvert' })).toBeNull();
  });

  it('头部「转 NPU」按钮打开空路径弹窗', async () => {
    render(<ModelsList />);
    await waitFor(() => expect(screen.getByText('m1.tflite')).toBeInTheDocument());

    fireEvent.click(screen.getByTestId('npu-convert-open'));

    expect(screen.getByTestId('npu-convert-dialog')).toBeInTheDocument();
    expect(screen.getByTestId('npu-model-path').getAttribute('value')).toBe('');
  });
});
