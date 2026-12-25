import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

import OperateModal from '../operateModal';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';

const {
  translate,
  userInfo,
  opsAnalysis,
  namespaceApi,
  dataConnectionApi,
  dataSourceApi,
} = vi.hoisted(() => {
  const translate = (key: string) => key;
  const userInfo = {
    selectedGroup: { id: 1 },
    isSuperUser: true,
    groupTree: [{ id: 1, name: 'Default', hasAuth: true, subGroups: [] }],
  };
  const opsAnalysis = {
    namespaceList: [{ id: 1, name: 'PERM-NS-1' }],
    namespacesLoading: false,
    refreshNamespaces: async () => undefined,
  };
  const namespaceApi = {
    getTagList: async () => [{ id: 1, name: '监控' }],
  };
  const dataConnectionApi = {
    getDataConnectionList: async () => ({ items: [] }),
    createDataConnection: async () => undefined,
  };
  const dataSourceApi = {
    createDataSource: async () => ({ id: 21 }),
    updateDataSource: async () => undefined,
    patchDataSource: async () => undefined,
    deleteDataSource: async () => undefined,
    previewDataSource: async () => ({ items: [], count: 0, fields: [] }),
    previewDataSourceConfig: async () => undefined,
    submitExcelMaterialization: async () => undefined,
    retryExcelMaterialization: async () => undefined,
    getDataSourceDetail: async () => undefined,
    testDataSourceConnection: async () => undefined,
    testDataSourceConnectionConfig: async () => undefined,
    extractDataSourceConnection: async () => undefined,
  };
  return {
    translate,
    userInfo,
    opsAnalysis,
    namespaceApi,
    dataConnectionApi,
    dataSourceApi,
  };
});

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }),
  });
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  vi.stubGlobal('ResizeObserver', ResizeObserverStub);
  Element.prototype.scrollTo = () => undefined;
});

afterEach(() => {
  vi.restoreAllMocks();
  cleanup();
});

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: translate,
  }),
}));

vi.mock('@/context/userInfo', () => ({
  useUserInfoContext: () => userInfo,
}));

vi.mock('@/app/ops-analysis/context/common', () => ({
  useOpsAnalysis: () => opsAnalysis,
}));

vi.mock('@/app/ops-analysis/api/namespace', () => ({
  useNamespaceApi: () => namespaceApi,
}));

vi.mock('@/app/ops-analysis/api/dataConnection', () => ({
  useDataConnectionApi: () => dataConnectionApi,
}));

vi.mock('@/app/ops-analysis/api/dataSource', () => ({
  useDataSourceApi: () => dataSourceApi,
}));

const mysqlRow = {
  id: 11,
  name: 'mysql-options',
  source_type: 'mysql',
  desc: '',
  params: [],
  chart_type: [],
  namespaces: [],
  tag: [1],
  groups: [1],
  connection_config: {
    host: '127.0.0.1',
    port: 3306,
    database: 'demo',
    username: 'u',
    password: 'p',
  },
  query_config: { sql: 'select 1' },
} as unknown as DatasourceItem;

const prometheusRow = {
  id: 12,
  name: 'prom-options',
  source_type: 'prometheus',
  desc: '',
  params: [
    { name: 'query', alias_name: 'PromQL', type: 'string', filterType: 'params', value: 'up', required: true },
  ],
  chart_type: [],
  namespaces: [],
  tag: [1],
  groups: [1],
  connection_config: { url: 'http://prom', auth_type: 'none' },
  query_config: { query: 'up', query_type: 'instant' },
} as unknown as DatasourceItem;

const natsRow = {
  id: 13,
  name: 'nats-options',
  source_type: 'nats',
  rest_api: 'demo/options',
  desc: '',
  params: [],
  chart_type: [],
  namespaces: [1],
  tag: [1],
  groups: [1],
} as unknown as DatasourceItem;

const waitForDrawerReady = async () => {
  await screen.findByRole('checkbox', { name: '监控' });
};

const selectedChartLabels = () => {
  const field = screen.getByText('dataSource.chartType').closest('.ant-form-item');
  if (!field) {
    throw new Error('chart type field missing');
  }
  return [...field.querySelectorAll('.ant-select-selection-item')].map(
    (item) => item.getAttribute('title') || item.textContent || '',
  );
};

describe('data source chart type empty option-only', () => {
  it('defaults a new mysql source to table', async () => {
    const user = userEvent.setup();
    render(<OperateModal open mode="add" onClose={vi.fn()} />);

    await user.click(await screen.findByRole('button', { name: 'dataSource.sourceTypes.mysql' }));
    await waitForDrawerReady();
    await waitFor(() => {
      expect(selectedChartLabels()).toContain('dataSource.table');
    });
  });

  it('defaults a new prometheus source to the prometheus chart set', async () => {
    const user = userEvent.setup();
    render(<OperateModal open mode="add" onClose={vi.fn()} />);

    await user.click(await screen.findByRole('button', { name: 'dataSource.sourceTypes.prometheus' }));
    await waitForDrawerReady();
    await waitFor(() => {
      expect(selectedChartLabels()).toEqual(expect.arrayContaining([
        'dataSource.lineChart',
        'dataSource.table',
      ]));
    });
  });

  it('saves a mysql source after the chart type is cleared', async () => {
    const user = userEvent.setup();
    const mysqlWithTable = { ...mysqlRow, chart_type: ['table'] } as DatasourceItem;
    vi.spyOn(dataSourceApi, 'getDataSourceDetail').mockResolvedValueOnce(mysqlWithTable);
    const save = vi.spyOn(dataSourceApi, 'updateDataSource');
    render(<OperateModal open mode="edit" currentRow={mysqlWithTable} onClose={vi.fn()} />);

    await screen.findByDisplayValue('mysql-options');
    await waitForDrawerReady();
    expect(selectedChartLabels()).toEqual(['dataSource.table']);
    const field = screen.getByText('dataSource.chartType').closest('.ant-form-item') as HTMLElement;
    await user.click(field.querySelector('.ant-select-selection-item-remove') as HTMLElement);
    expect(selectedChartLabels()).toEqual([]);
    await user.click(screen.getByRole('button', { name: 'common.confirm' }));
    await waitFor(() => expect(save).toHaveBeenCalledWith(
      mysqlWithTable.id,
      expect.objectContaining({ chart_type: [] }),
    ));
  });

  it('saves a prometheus source after the chart type is cleared', async () => {
    const user = userEvent.setup();
    vi.spyOn(dataSourceApi, 'getDataSourceDetail').mockResolvedValueOnce(prometheusRow);
    const save = vi.spyOn(dataSourceApi, 'updateDataSource');
    render(<OperateModal open mode="edit" currentRow={prometheusRow} onClose={vi.fn()} />);

    await screen.findByDisplayValue('prom-options');
    await waitForDrawerReady();
    expect(selectedChartLabels()).toEqual([]);
    await user.click(screen.getByRole('button', { name: 'common.confirm' }));
    await waitFor(() => expect(save).toHaveBeenCalledWith(
      prometheusRow.id,
      expect.objectContaining({ chart_type: [] }),
    ));
  });

  it('saves a nats source with an empty chart type list', async () => {
    const user = userEvent.setup();
    vi.spyOn(dataSourceApi, 'getDataSourceDetail').mockResolvedValueOnce(natsRow);
    const save = vi.spyOn(dataSourceApi, 'updateDataSource');
    render(<OperateModal open mode="edit" currentRow={natsRow} onClose={vi.fn()} />);

    await screen.findByDisplayValue('nats-options');
    await waitForDrawerReady();
    expect(selectedChartLabels()).toEqual([]);
    await user.click(screen.getByRole('button', { name: 'common.confirm' }));
    await waitFor(() => expect(save).toHaveBeenCalledWith(
      natsRow.id,
      expect.objectContaining({ chart_type: [] }),
    ));
  });
});
