import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { message } from 'antd';
import { IntlProvider } from 'react-intl';
import { afterEach, beforeAll, expect, it, vi } from 'vitest';
import type { UnifiedFilterDefinition } from '@/app/ops-analysis/types/dashBoard';
import SingleValueNodePanel from '../singleValueNodePanel';

const { getSourceDataByApiId, getDataSourceBriefList, dataSource } = vi.hoisted(() => {
  const dataSource = {
    id: 42,
    name: '机房容量',
    params: [
      { name: 'room', type: 'string', alias_name: '机房', filterType: 'filter', value: '', required: true },
    ],
  };
  return {
    dataSource,
    getDataSourceBriefList: vi.fn(async () => [dataSource]),
    getSourceDataByApiId: vi.fn(async () => ({ data: { size: 1 } })),
  };
});

vi.mock('@/app/ops-analysis/api/dataSource', () => ({
  useDataSourceApi: () => ({ getSourceDataByApiId, getDataSourceBriefList }),
}));
vi.mock('@/app/ops-analysis/context/common', () => ({
  useOpsAnalysis: () => ({ dataSources: [dataSource] }),
}));
vi.mock('@/app/ops-analysis/components/singleValueSettingsSection', () => ({
  SingleValueSettingsSection: ({ onFetchSingleValueDataFields }: { onFetchSingleValueDataFields: () => void }) => (
    <button type="button" onClick={onFetchSingleValueDataFields}>刷新</button>
  ),
}));

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }),
  });
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});

const room: UnifiedFilterDefinition = {
  id: 'room__string', key: 'room', type: 'string', name: '机房', order: 0, enabled: true,
};

it('拓扑单值切换联动后，刷新字段和确认使用同一独立值，缺参时均拦截', async () => {
  const warning = vi.spyOn(message, 'warning').mockImplementation(vi.fn());
  const onConfirm = vi.fn();
  render(
    <IntlProvider locale="zh" messages={{}}>
      <SingleValueNodePanel
        visible
        nodeType="single-value"
        editingNodeData={{ id: 'node', type: 'single-value', name: '容量', valueConfig: { dataSource: 42 } }}
        filterDefinitions={[room]}
        globalFilterValues={{ [room.id]: 'A' }}
        onConfirm={onConfirm}
      />
    </IntlProvider>,
  );
  const input = await screen.findByDisplayValue('A');
  fireEvent.click(screen.getByText('刷新'));
  await waitFor(() => expect(getSourceDataByApiId).toHaveBeenCalledWith(42, { room: 'A' }));
  fireEvent.click(screen.getByRole('switch'));
  fireEvent.change(input, { target: { value: '   ' } });
  fireEvent.click(screen.getByText('刷新'));
  await waitFor(() => expect(warning).toHaveBeenCalledWith(expect.stringContaining('机房')));
  fireEvent.click(screen.getByText('topology.nodeConfig.confirm'));
  expect(await screen.findByText('请配置机房')).toBeTruthy();
  expect(getSourceDataByApiId).toHaveBeenCalledTimes(1);
  expect(onConfirm).not.toHaveBeenCalled();
  fireEvent.change(input, { target: { value: 'B' } });
  fireEvent.click(screen.getByText('刷新'));
  await waitFor(() => expect(getSourceDataByApiId).toHaveBeenLastCalledWith(42, { room: 'B' }));
  fireEvent.click(screen.getByText('topology.nodeConfig.confirm'));
  await waitFor(() => expect(onConfirm).toHaveBeenCalledWith(expect.objectContaining({
    dataSourceParams: [expect.objectContaining({ name: 'room', value: 'B' })],
    filterBindings: { [room.id]: false },
  })));
});
