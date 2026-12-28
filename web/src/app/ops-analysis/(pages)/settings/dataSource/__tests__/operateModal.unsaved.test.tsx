import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Modal } from 'antd';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

import OperateModal from '../operateModal';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';

const row = {
  id: 7,
  name: '验收-级联指标图',
  source_type: 'nats',
  rest_api: 'demo/accept_cascade_chart_params',
  desc: '仅本地验收',
  params: [],
  chart_type: ['line'],
  namespaces: [1],
  tag: [1],
  groups: [1],
} as unknown as DatasourceItem;

const {
  translate,
  userInfo,
  opsAnalysis,
  namespaceApi,
  dataConnectionApi,
  dataSourceApi,
} = vi.hoisted(() => {
  const translate = (key: string, _default?: string, values?: { label: string }) =>
    key === 'dataSource.missingRequiredParams' ? `请补充必填参数：${values?.label}` : key;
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
  const savedRow: Partial<DatasourceItem> = {
    id: 7,
    name: '验收-级联指标图',
    source_type: 'nats',
    rest_api: 'demo/accept_cascade_chart_params',
    desc: '仅本地验收',
    params: [],
    chart_type: ['line'],
    namespaces: [1],
    tag: [1],
    groups: [1],
  };
  const dataSourceApi = {
    createDataSource: async () => undefined,
    updateDataSource: async () => undefined,
    patchDataSource: async () => undefined,
    deleteDataSource: async () => undefined,
    previewDataSource: async () => ({ items: [], count: 0, fields: [] }),
    previewDataSourceConfig: async () => undefined,
    submitExcelMaterialization: async () => undefined,
    retryExcelMaterialization: async () => undefined,
    getDataSourceDetail: async (id: number): Promise<Partial<DatasourceItem>> =>
      id === 8 ? { ...savedRow, id: 8, groups: [1, 4] } : savedRow,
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

let confirmSpy: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
  confirmSpy = vi.spyOn(Modal, 'confirm');
});

afterEach(() => {
  vi.restoreAllMocks();
  Modal.destroyAll();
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

describe('data source required parameters', () => {
  it('restores the saved switch and allows required widget inputs without a default', async () => {
    const user = userEvent.setup();
    const params: DatasourceItem['params'] = [
      { name: 'host', alias_name: '主机', type: 'string', filterType: 'filter', value: '' },
      { name: 'region', alias_name: '地区', type: 'string', filterType: 'params', value: '', required: true },
    ];
    vi.spyOn(dataSourceApi, 'getDataSourceDetail').mockResolvedValueOnce({ ...row, params });
    const save = vi.spyOn(dataSourceApi, 'updateDataSource');
    render(<OperateModal open mode="edit" currentRow={row} onClose={vi.fn()} />);

    const host = await screen.findByRole('switch', { name: '主机 dataSource.required' });
    const region = screen.getByRole('switch', { name: '地区 dataSource.required' });
    expect(host.getAttribute('aria-checked')).toBe('false');
    expect(region.getAttribute('aria-checked')).toBe('true');
    await user.click(host);
    await user.click(region);
    await user.click(screen.getByRole('button', { name: 'common.confirm' }));
    await waitFor(() => expect(save).toHaveBeenCalledWith(row.id, expect.objectContaining({
      params: [{ ...params[0], required: true }, { ...params[1], required: false }],
    })));
  });

  it('blocks preview until all required defaults are provided and uses the PromQL preview query', async () => {
    const user = userEvent.setup();
    const source: DatasourceItem = {
      ...row,
      source_type: 'prometheus',
      connection_config: { url: 'https://example.com' },
      query_config: { query: 'up', query_type: 'instant' },
      params: [
        { name: 'query', alias_name: 'PromQL', type: 'string', filterType: 'params', value: '' },
        { name: 'time_range', alias_name: '时间范围', type: 'timeRange', filterType: 'filter', value: [1704067200000, 1704070800000], required: true },
        { name: 'host', alias_name: '主机', type: 'string', filterType: 'filter', value: ' ', required: true },
      ],
    };
    vi.spyOn(dataSourceApi, 'getDataSourceDetail').mockResolvedValueOnce(source);
    const preview = vi.spyOn(dataSourceApi, 'previewDataSource');
    const previewNew = vi.spyOn(dataSourceApi, 'previewDataSourceConfig');
    render(<OperateModal open mode="edit" currentRow={source} onClose={vi.fn()} />);

    const query = await screen.findByRole('switch', { name: 'PromQL dataSource.required' });
    expect(query.hasAttribute('disabled')).toBe(true);
    expect(query.getAttribute('aria-checked')).toBe('true');
    const button = screen.getByRole('button', { name: 'dataSource.samplePreview' });
    await user.click(button);
    expect(await screen.findByText('请补充必填参数：主机')).toBeTruthy();
    expect(preview).not.toHaveBeenCalled();
    expect(previewNew).not.toHaveBeenCalled();
    const host = screen.getByDisplayValue(' ', { trim: false });
    await user.clear(host);
    await user.type(host, 'web-01');
    await user.click(button);
    await waitFor(() => expect(preview).toHaveBeenCalledWith(row.id, expect.objectContaining({
      query_config: expect.objectContaining({
        host: 'web-01', query: 'up',
        time_range: ['2024-01-01T00:00:00.000Z', '2024-01-01T01:00:00.000Z'],
      }),
    })));
  });
});

describe('saved data source authentication', () => {
  it.each([
    ['mysql', 'basic', 'password'],
    ['elasticsearch', 'api_key', 'api_key'],
    ['prometheus', 'bearer', 'token'],
  ] as const)('restores the %s placeholder only when the edit is blank', async (sourceType, authType, field) => {
    const user = userEvent.setup();
    const source = {
      ...row,
      source_type: sourceType,
      connection_config: { auth_type: authType, [field]: '******' },
    };
    vi.spyOn(dataSourceApi, 'getDataSourceDetail').mockResolvedValueOnce(source);
    render(<OperateModal open mode="edit" currentRow={source} onClose={vi.fn()} />);

    const input = await screen.findByDisplayValue('******') as HTMLInputElement;
    expect(input.id).toBe(`connection_config_${field}`);
    await user.click(input);
    expect(input.value).toBe('');
    await user.tab();
    expect(input.value).toBe('******');
    await user.type(input, 'edited');
    await user.tab();
    expect(input.value).toBe('edited');
  });
});

describe('data source drawer unsaved guard', () => {
  it('closes an untouched edit drawer without the discard prompt', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();

    render(
      <OperateModal open mode="edit" currentRow={row} onClose={onClose} />,
    );

    await waitFor(() => {
      expect(screen.getByDisplayValue('验收-级联指标图')).toBeTruthy();
    });

    const natsCard = screen.getByRole('button', {
      name: 'dataSource.sourceTypes.nats',
    });
    expect(natsCard.getAttribute('aria-disabled')).toBe('true');
    expect(natsCard.getAttribute('aria-pressed')).toBe('true');

    await user.click(screen.getByRole('button', { name: 'common.cancel' }));

    expect(onClose).toHaveBeenCalledTimes(1);
    expect(confirmSpy).not.toHaveBeenCalled();
  });

  it('still asks before closing after a real edit', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();

    render(
      <OperateModal open mode="edit" currentRow={row} onClose={onClose} />,
    );

    const name = await screen.findByDisplayValue('验收-级联指标图');
    await user.clear(name);
    await user.type(name, '改过的名称');
    await user.click(screen.getByRole('button', { name: 'common.cancel' }));

    expect(onClose).not.toHaveBeenCalled();
    expect(confirmSpy).toHaveBeenCalledTimes(1);
  });

  it('closes when a saved group is outside the current organization tree', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    const outsideTreeRow = {
      ...row,
      id: 8,
      groups: [1, 4],
    } as DatasourceItem;

    render(
      <OperateModal open mode="edit" currentRow={outsideTreeRow} onClose={onClose} />,
    );

    await waitFor(() => {
      expect(screen.getByDisplayValue('验收-级联指标图')).toBeTruthy();
    });

    await user.click(screen.getByRole('button', { name: 'common.cancel' }));

    expect(onClose).toHaveBeenCalledTimes(1);
    expect(confirmSpy).not.toHaveBeenCalled();
  });

  it('closes an untouched create drawer after the default namespace is filled in', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();

    render(<OperateModal open mode="add" onClose={onClose} />);

    const natsCard = await screen.findByRole('button', {
      name: 'dataSource.sourceTypes.nats',
    });
    expect(natsCard.getAttribute('aria-disabled')).not.toBe('true');

    await user.click(natsCard);

    await waitFor(() => {
      const checkbox = screen.getByRole('checkbox', { name: 'PERM-NS-1' }) as HTMLInputElement;
      expect(checkbox.checked).toBe(true);
    });

    await user.click(screen.getByRole('button', { name: 'common.cancel' }));

    expect(onClose).toHaveBeenCalledTimes(1);
    expect(confirmSpy).not.toHaveBeenCalled();
  });
});
