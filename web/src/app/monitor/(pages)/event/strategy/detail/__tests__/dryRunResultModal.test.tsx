import React from 'react';
import { cleanup, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import DryRunResultModal, { DryRunResult } from '../dryRunResultModal';

vi.mock('@/app/monitor/hooks', () => ({
  useLevelList: () => [{ value: 'critical', label: '严重' }],
}));

beforeEach(() => {
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false,
    media: '',
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    dispatchEvent: vi.fn(),
  });
});

afterEach(cleanup);

const t = (key: string, fallback?: string) => fallback || key;

const dimensions = [
  { name: 'instance_id' },
  { name: 'agent_id', description: '拨测节点' },
];

const renderModal = (data: DryRunResult) =>
  render(
    <DryRunResultModal
      open
      data={data}
      dimensions={dimensions}
      onClose={vi.fn()}
      t={t}
    />
  );

const reasonCell = (text: string) => {
  const cell = screen.getByText(text).closest('td');
  expect(cell).toBeTruthy();
  return cell as HTMLTableCellElement;
};

describe('预检结果弹窗', () => {
  it('弹窗加宽到 1100，原因列约 240 且整句留在格子里', () => {
    const sentence = '本轮命中 0/5，现网不会建告警';
    renderModal({
      items: [
        {
          instance_id: 'inst-1',
          instance_name: 'https://aisre.canway.net/very/long/probe/target',
          metric_instance_id: "('inst-1','edge-node-very-long-name')",
          verdict: 'ok',
          current_value: 100,
          compared_value: 100,
          matched_threshold: null,
          conditions: [],
          reason: sentence,
        },
      ],
    });

    const dialog = screen.getByRole('dialog');
    expect(dialog.style.width).toBe('1100px');

    const cell = reasonCell(sentence);
    expect(cell.textContent).toBe(sentence);
    expect(cell.textContent).not.toContain('...');
    expect(cell.className).not.toContain('ant-table-cell-ellipsis');
    expect(cell.className).toContain('whitespace-normal');
    expect(cell.className).toContain('break-words');
    expect(cell.querySelector('.truncate')).toBeNull();
    expect(cell.getAttribute('title')).toBeNull();

    const table = cell.closest('table');
    const reasonCol = table?.querySelector('col:last-child') as HTMLElement | null;
    expect(reasonCol?.style.width).toBe('240px');

    const assetCell = screen
      .getByText('https://aisre.canway.net/very/long/probe/target')
      .closest('td');
    expect(assetCell?.className).toContain('ant-table-cell-ellipsis');
    expect(assetCell?.querySelector('.truncate')).toBeTruthy();

    const dimensionCell = screen
      .getByText('拨测节点: edge-node-very-long-name')
      .closest('td');
    expect(dimensionCell?.className).toContain('ant-table-cell-ellipsis');
    expect(dimensionCell?.querySelector('.truncate')).toBeTruthy();
  });

  it('条件和命中阈值整列都是破折号时仍显示', () => {
    renderModal({
      items: [
        {
          instance_name: 'https://bklite.ai',
          verdict: 'ok',
          current_value: 1,
          compared_value: 1,
          matched_threshold: null,
          conditions: [],
          reason: '无数据',
        },
        {
          instance_name: 'https://aisre.canway.net',
          verdict: 'hold',
          current_value: 2,
          compared_value: 2,
          matched_threshold: null,
          conditions: [],
        },
      ],
    });

    const dialog = screen.getByRole('dialog');
    expect(within(dialog).getByRole('columnheader', { name: '条件' })).toBeTruthy();
    expect(
      within(dialog).getByRole('columnheader', { name: '命中阈值' })
    ).toBeTruthy();

    const headers = within(dialog).getAllByRole('columnheader');
    const conditionIndex = headers.findIndex((header) => header.textContent === '条件');
    const thresholdIndex = headers.findIndex(
      (header) => header.textContent === '命中阈值'
    );
    const rows = within(dialog).getAllByRole('row').slice(1);
    rows.forEach((row) => {
      const cells = within(row).getAllByRole('cell');
      expect(cells[conditionIndex]?.textContent).toBe('—');
      expect(cells[thresholdIndex]?.textContent).toBe('—');
    });
  });

  it('带前缀的长原因换行后仍完整，条件表达式继续省略', () => {
    const sentence = '条件 b 未命中任何级别；本轮命中 1/2，现网不会建告警';
    const expression = 'http_node_success_rate < 99 and node = edge-very-long';
    renderModal({
      items: [
        {
          instance_name: 'https://bklite.ai',
          verdict: 'hold',
          current_value: 1,
          compared_value: 1,
          matched_threshold: null,
          conditions: [
            {
              ref: 'b',
              metric_name: '单点成功率',
              expression,
              value: 100,
              gate_passed: false,
            },
          ],
          reason: sentence,
        },
      ],
    });

    const cell = reasonCell(sentence);
    expect(cell.textContent).toBe(sentence);
    expect(cell.className).not.toContain('ant-table-cell-ellipsis');
    expect(cell.className).toContain('whitespace-normal');
    expect(cell.querySelector('.truncate')).toBeNull();

    const expressionNode = screen.getByText(
      `b 单点成功率 = ${expression} 100 fail`
    );
    expect(expressionNode.className).toContain('truncate');
    expect(expressionNode.closest('td')?.className).not.toContain('whitespace-normal');
  });
});
