import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import React from 'react';
import { IntlProvider } from 'react-intl';
import rootZh from '@/locales/zh.json';
import appZh from '@/app/ops-analysis/locales/zh.json';
import type { CommittedMerge } from '@/app/ops-analysis/composedLineBar/merge';
import {
  MERGE_PICKER_SEARCH_AFTER,
  MergeChartPicker,
  scrollDashboardWidgetIntoView,
  type MergePickerAssessment,
  type MergePickerCandidate,
} from '../mergeChartPicker';

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
});

afterEach(cleanup);

const flattenMessages = (value: unknown, prefix = ''): Record<string, string> => {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return {};
  return Object.entries(value as Record<string, unknown>).reduce<Record<string, string>>((acc, [key, child]) => {
    const id = prefix ? `${prefix}.${key}` : key;
    if (child && typeof child === 'object') Object.assign(acc, flattenMessages(child, id));
    else if (typeof child === 'string') acc[id] = child;
    return acc;
  }, {});
};

const messages = { ...flattenMessages(rootZh), ...flattenMessages(appZh) };

const committed = { initiatorId: 'a' } as CommittedMerge;

const candidate = (
  id: string,
  title: string,
  chartType: 'line' | 'bar' = 'line',
): MergePickerCandidate => ({ id, title, chartType });

const renderPicker = ({
  candidates = [candidate('b', '闭环', 'bar')],
  onAssess = vi.fn(async (): Promise<MergePickerAssessment> => ({ kind: 'ready', committed })),
  onCommit = vi.fn(),
  onLocate = vi.fn(),
  onClose = vi.fn(),
}: {
  candidates?: MergePickerCandidate[];
  onAssess?: (id: string) => Promise<MergePickerAssessment>;
  onCommit?: (committed: CommittedMerge) => void;
  onLocate?: (id: string) => void;
  onClose?: () => void;
} = {}) => {
  render(
    <IntlProvider locale="zh" messages={messages}>
      <MergeChartPicker
        open
        initiatorTitle="新建"
        candidates={candidates}
        onAssess={onAssess}
        onCommit={onCommit}
        onLocate={onLocate}
        onClose={onClose}
      />
    </IntlProvider>,
  );
  return { onAssess, onCommit, onLocate, onClose };
};

const mergeButton = () => screen.getByRole('button', { name: /合\s*并/ });

describe('MergeChartPicker', () => {
  it('does not preselect, and merges only after the row is chosen and confirmed', async () => {
    const user = userEvent.setup();
    const { onAssess, onCommit } = renderPicker();
    expect(screen.getByText('选择要与「新建」合并的图表')).toBeTruthy();
    expect(screen.queryByText(/请先选择/)).toBeNull();
    expect(screen.getByRole('radio', { name: '闭环' })).toHaveProperty('checked', false);
    expect(mergeButton()).toHaveProperty('disabled', true);
    expect(onAssess).not.toHaveBeenCalled();
    const list = screen.getByTestId('merge-chart-list');
    const footer = document.querySelector('.ant-modal-footer') as HTMLElement;
    expect(list.contains(mergeButton())).toBe(false);
    expect(footer.style.marginTop).toBe('16px');

    await user.click(screen.getByRole('radio', { name: '闭环' }));
    expect(screen.getByRole('radio', { name: '闭环' })).toHaveProperty('checked', true);
    expect(onAssess).toHaveBeenCalledTimes(1);
    expect(onAssess).toHaveBeenCalledWith('b');
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.queryByText('正在核对分类轴和单位')).toBeNull();
    expect(screen.queryByTestId('merge-chart-feedback')).toBeNull();
    expect(mergeButton()).toHaveProperty('disabled', false);

    expect(onCommit).not.toHaveBeenCalled();
    await user.click(mergeButton());
    expect(onCommit).toHaveBeenCalledTimes(1);
    expect(onCommit).toHaveBeenCalledWith(committed);
  });

  it('explains an empty list and keeps merge disabled', () => {
    const { onCommit } = renderPicker({ candidates: [] });
    expect(screen.getByText('当前没有可以合并的折线图或柱状图')).toBeTruthy();
    expect(mergeButton()).toHaveProperty('disabled', true);
    expect(onCommit).not.toHaveBeenCalled();
  });

  it('shows search only when there are more than five charts and filters by title', async () => {
    const user = userEvent.setup();
    const few = Array.from({ length: MERGE_PICKER_SEARCH_AFTER }, (_, index) => (
      candidate(`id-${index}`, `图${index}`)
    ));
    const { rerender } = render(
      <IntlProvider locale="zh" messages={messages}>
        <MergeChartPicker
          open
          initiatorTitle="新建"
          candidates={few}
          onAssess={vi.fn(async () => ({ kind: 'ready', committed }))}
          onCommit={vi.fn()}
          onLocate={vi.fn()}
          onClose={vi.fn()}
        />
      </IntlProvider>,
    );
    expect(screen.queryByPlaceholderText('搜索图表')).toBeNull();
    expect(screen.queryByText('搜索图表')).toBeNull();

    const many = [...few, candidate('extra', '工单闭环')];
    rerender(
      <IntlProvider locale="zh" messages={messages}>
        <MergeChartPicker
          open
          initiatorTitle="新建"
          candidates={many}
          onAssess={vi.fn(async () => ({ kind: 'ready', committed }))}
          onCommit={vi.fn()}
          onLocate={vi.fn()}
          onClose={vi.fn()}
        />
      </IntlProvider>,
    );
    const search = screen.getByPlaceholderText('搜索图表');
    expect(search).toBeTruthy();
    expect(screen.queryByText('搜索图表')).toBeNull();
    await user.type(search, '闭环');
    expect(screen.getByRole('radio', { name: '工单闭环' })).toBeTruthy();
    expect(screen.queryByRole('radio', { name: '图0' })).toBeNull();
  });

  it('deselects the selected chart when that row is clicked again', async () => {
    const user = userEvent.setup();
    const warning = '两个图表的单位不同，数值会分到左右两个轴。';
    const { onAssess, onCommit } = renderPicker({
      candidates: [candidate('b', '闭环', 'bar'), candidate('c', '流量', 'line')],
      onAssess: vi.fn(async () => ({
        kind: 'confirm',
        messages: [warning],
        committed,
      })),
    });
    await user.click(screen.getByText('闭环'));
    expect(screen.getByRole('radio', { name: '闭环' })).toHaveProperty('checked', true);
    expect(await screen.findByText(warning)).toBeTruthy();
    expect(mergeButton()).toHaveProperty('disabled', false);
    expect(onAssess).toHaveBeenCalledTimes(1);

    await user.click(screen.getByText('闭环'));
    expect(screen.getByRole('radio', { name: '闭环' })).toHaveProperty('checked', false);
    expect(screen.getByRole('radio', { name: '流量' })).toHaveProperty('checked', false);
    expect(screen.queryByText(warning)).toBeNull();
    expect(screen.queryByText(/请先选择/)).toBeNull();
    expect(mergeButton()).toHaveProperty('disabled', true);
    expect(onAssess).toHaveBeenCalledTimes(1);
    expect(onCommit).not.toHaveBeenCalled();

    await user.click(screen.getByRole('radio', { name: '闭环' }));
    expect(screen.getByRole('radio', { name: '闭环' })).toHaveProperty('checked', true);
    await user.click(screen.getByRole('radio', { name: '闭环' }));
    expect(screen.getByRole('radio', { name: '闭环' })).toHaveProperty('checked', false);
    expect(screen.queryByText(warning)).toBeNull();
    expect(screen.queryByText(/请先选择/)).toBeNull();
    expect(mergeButton()).toHaveProperty('disabled', true);
  });

  it('shows a unit warning in the same dialog and still allows merge', async () => {
    const user = userEvent.setup();
    const warning = '两个图表的单位不同，数值会分到左右两个轴。';
    const { onCommit } = renderPicker({
      onAssess: vi.fn(async () => ({
        kind: 'confirm',
        messages: [warning],
        committed,
      })),
    });
    await user.click(screen.getByRole('radio', { name: '闭环' }));
    const warningNode = await screen.findByText(warning);
    expect(screen.getByTestId('merge-chart-list').contains(warningNode)).toBe(false);
    expect(screen.getByTestId('merge-chart-feedback').contains(warningNode)).toBe(true);
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(mergeButton()).toHaveProperty('disabled', false);
    expect(onCommit).not.toHaveBeenCalled();
  });

  it('shows a refusal in the same dialog and does not merge', async () => {
    const user = userEvent.setup();
    const refusal = '分类轴没有能对齐的刻度，没有合并，原来的两张图保持不动。';
    const { onCommit } = renderPicker({
      onAssess: vi.fn(async () => ({ kind: 'refuse', message: refusal })),
    });
    await user.click(screen.getByRole('radio', { name: '闭环' }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveProperty('textContent', refusal);
    expect(screen.getByTestId('merge-chart-list').contains(alert)).toBe(false);
    expect(screen.getByTestId('merge-chart-feedback').contains(alert)).toBe(true);
    expect(mergeButton()).toHaveProperty('disabled', true);
    expect(onCommit).not.toHaveBeenCalled();
  });

  it('cancel closes without merging', async () => {
    const user = userEvent.setup();
    const { onClose, onCommit } = renderPicker();
    await user.click(screen.getByRole('button', { name: /取\s*消/ }));
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(onCommit).not.toHaveBeenCalled();
  });

  it('locate selects the row and scrolls to it without merging or closing', async () => {
    const user = userEvent.setup();
    const { onLocate, onCommit, onAssess, onClose } = renderPicker();
    await user.click(screen.getByRole('button', { name: /定\s*位/ }));
    expect(onLocate).toHaveBeenCalledTimes(1);
    expect(onLocate).toHaveBeenCalledWith('b');
    expect(onAssess).toHaveBeenCalledTimes(1);
    expect(onAssess).toHaveBeenCalledWith('b');
    expect(screen.getByRole('radio', { name: '闭环' })).toHaveProperty('checked', true);
    expect(onCommit).not.toHaveBeenCalled();
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByText('选择要与「新建」合并的图表')).toBeTruthy();
  });

  it('keeps merge disabled with a spinner and no checking line while the result is pending', async () => {
    const user = userEvent.setup();
    let resolveAssess: (value: MergePickerAssessment) => void = () => undefined;
    const onAssess = vi.fn(() => new Promise<MergePickerAssessment>((resolve) => {
      resolveAssess = resolve;
    }));
    const { onCommit } = renderPicker({ onAssess });
    await user.click(screen.getByRole('radio', { name: '闭环' }));
    expect(screen.queryByText('正在核对分类轴和单位')).toBeNull();
    expect(screen.queryByTestId('merge-chart-feedback')).toBeNull();
    expect(mergeButton()).toHaveProperty('disabled', true);
    expect(mergeButton().className).toMatch(/ant-btn-loading/);
    resolveAssess({ kind: 'refuse', message: '有一侧没有查到数据，没有合并，原来的两张图保持不动。' });
    const alert = await screen.findByRole('alert');
    expect(screen.getByTestId('merge-chart-list').contains(alert)).toBe(false);
    expect(screen.getByTestId('merge-chart-feedback').contains(alert)).toBe(true);
    expect(mergeButton()).toHaveProperty('disabled', true);
    expect(onCommit).not.toHaveBeenCalled();
  });

  it('replaces the previous note only after the next result arrives', async () => {
    const user = userEvent.setup();
    const warning = '两个图表的单位不同，数值会分到左右两个轴。';
    let resolveNext: (value: MergePickerAssessment) => void = () => undefined;
    const onAssess = vi.fn()
      .mockResolvedValueOnce({ kind: 'confirm', messages: [warning], committed })
      .mockImplementationOnce(() => new Promise<MergePickerAssessment>((resolve) => {
        resolveNext = resolve;
      }));
    renderPicker({
      candidates: [candidate('b', '闭环', 'bar'), candidate('c', '流量', 'line')],
      onAssess,
    });
    await user.click(screen.getByRole('radio', { name: '闭环' }));
    expect(await screen.findByText(warning)).toBeTruthy();

    await user.click(screen.getByRole('radio', { name: '流量' }));
    expect(screen.getByText(warning)).toBeTruthy();
    expect(screen.queryByText('正在核对分类轴和单位')).toBeNull();
    expect(mergeButton()).toHaveProperty('disabled', true);
    expect(mergeButton().className).toMatch(/ant-btn-loading/);

    resolveNext({ kind: 'ready', committed });
    await waitFor(() => {
      expect(screen.queryByText(warning)).toBeNull();
    });
    expect(screen.queryByText('正在核对分类轴和单位')).toBeNull();
    expect(screen.queryByTestId('merge-chart-feedback')).toBeNull();
    expect(mergeButton()).toHaveProperty('disabled', false);
  });
});

describe('scrollDashboardWidgetIntoView', () => {
  it('scrolls the widget shell into view', () => {
    const shell = document.createElement('div');
    shell.dataset.nodeKind = 'widget';
    const card = document.createElement('div');
    shell.appendChild(card);
    document.body.appendChild(shell);
    const seen: ScrollIntoViewOptions[] = [];
    shell.scrollIntoView = (options) => {
      seen.push(options as ScrollIntoViewOptions);
    };
    scrollDashboardWidgetIntoView(card);
    expect(seen).toEqual([{ block: 'center', inline: 'nearest' }]);
    shell.remove();
  });
});
