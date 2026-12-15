import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import UnifiedFilterConfigModal from '@/app/ops-analysis/components/unifiedFilter/unifiedFilterConfigModal';
import {
  APPLICATION_TOPOLOGY_DEPTH_FILTER_ID,
  APPLICATION_TOPOLOGY_FILTER_ID,
} from '@/app/ops-analysis/utils/applicationTopologyCanvasFilter';
import { datasourceFilterId } from '@/app/ops-analysis/utils/filterSourceIdentity';
import { ROOM3D_FILTER_ID } from '@/app/ops-analysis/utils/room3DScreenFilter';
import type { LayoutItem, UnifiedFilterDefinition } from '@/app/ops-analysis/types/dashBoard';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';

const HANDLE = 'portable::host-top10';
const HOST_ID = datasourceFilterId(HANDLE, 'instance_ids', 'string');
const ORG_ID = datasourceFilterId(HANDLE, 'organization', 'string');
const ROOM_SPLIT_ID = datasourceFilterId(HANDLE, 'server_room_id', 'string');
const SYSTEM_SPLIT_ID = datasourceFilterId(HANDLE, 'application_system_id', 'string');

const translate = (key: string) => {
  const messages: Record<string, string> = {
    'dashboard.room3DFilterName': '机房',
    'dashboard.applicationTopologyFilterName': '应用系统',
    'dashboard.applicationTopologyDepth': '展开层级',
    'dashboard.applicationTopology': '应用拓扑',
    'dashboard.noFiltersConfigured': '暂未配置筛选项',
    'dashboard.unifiedFilterConfig': '全局筛选',
    'dashboard.filterKey': '参数名',
    'dashboard.filterName': '显示名称',
    'dashboard.filterSource': '数据源',
    'dashboard.defaultValue': '默认值',
    'dashboard.enabled': '启用',
    'dashboard.configure': '配置',
    'common.confirm': '确认',
    'common.cancel': '取消',
    'common.inputTip': '请输入',
    'paramInput.controlType': '控件类型',
    'paramInput.control.input': '文本输入',
    'paramInput.control.select': '下拉选择',
    'paramInput.control.radio': '单选框',
    'paramInput.control.organization': '组织选择',
    'dataSource.paramTypes.string': '字符串',
    'dataSource.room3D': '3D机房',
  };
  return messages[key] ?? key;
};

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: translate,
  }),
}));

vi.mock('@/app/ops-analysis/api/dataSource', () => ({
  useDataSourceApi: () => ({
    getDataSourceList: vi.fn(),
    getSourceDataByApiId: vi.fn(),
  }),
}));

vi.mock('@/components/group-tree-select', () => ({
  default: () => <input aria-label="organization" />,
}));

const hostSource = (
  params: DatasourceItem['params'],
): DatasourceItem => ({
  id: 7,
  name: '主机资源使用率Top10',
  rest_api: 'monitor/get_host_resource_top',
  desc: '',
  params: params ?? [],
  chart_type: ['single'],
  namespaces: [],
  portable_key: 'host-top10',
} as DatasourceItem);

const usageSource = hostSource([
  {
    name: 'instance_ids',
    alias_name: '主机',
    type: 'string',
    filterType: 'filter',
    value: null,
  },
  {
    name: 'organization',
    alias_name: '组织',
    type: 'string',
    filterType: 'filter',
    value: null,
    inputConfig: { control: 'organization' },
  },
]);

const chart = (
  bindings: Record<string, boolean> | undefined,
  extra: Record<string, unknown> = {},
): LayoutItem => ({
  i: 'chart',
  x: 0,
  y: 0,
  w: 6,
  h: 4,
  name: '主机资源使用率Top10',
  valueConfig: {
    dataSource: 7,
    ...(bindings ? { filterBindings: bindings } : {}),
    ...extra,
  },
});

const organizationRow = (
  overrides: Partial<UnifiedFilterDefinition> = {},
): UnifiedFilterDefinition => ({
  id: ORG_ID,
  key: 'organization',
  name: '业务组织',
  type: 'string',
  defaultValue: null,
  order: 0,
  enabled: true,
  inputConfig: { control: 'organization' },
  ...overrides,
});

const renderModal = (
  layoutItems: LayoutItem[],
  definitions: UnifiedFilterDefinition[],
  dataSources: DatasourceItem[] = [usageSource],
) => {
  const onConfirm = vi.fn();
  render(
    <UnifiedFilterConfigModal
      open
      onCancel={vi.fn()}
      onConfirm={onConfirm}
      definitions={definitions}
      layoutItems={layoutItems}
      dataSources={dataSources}
    />,
  );
  return onConfirm;
};

const confirmDialog = async (onConfirm: ReturnType<typeof vi.fn>) => {
  const dialog = await screen.findByRole('dialog');
  const user = userEvent.setup();
  await user.click(within(dialog).getByRole('button', { name: '确 认' }));
  await waitFor(() => {
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });
  return onConfirm.mock.calls[0]?.[0] as UnifiedFilterDefinition[];
};

describe('global filter modal follow listing', () => {
  beforeEach(() => {
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      value: vi.fn().mockImplementation(() => ({
        matches: false,
        addListener: vi.fn(),
        removeListener: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        dispatchEvent: vi.fn(),
      })),
    });
  });

  afterEach(() => {
    cleanup();
  });

  it('omits an unfollowed host row and does not write it back on confirm', async () => {
    const onConfirm = renderModal(
      [chart({ instance_ids__string: false })],
      [organizationRow()],
    );
    const dialog = await screen.findByRole('dialog');

    expect(within(dialog).queryByText('instance_ids')).toBeNull();
    expect(within(dialog).queryByDisplayValue('主机')).toBeNull();
    expect(within(dialog).getByText('organization')).not.toBeNull();
    expect(within(dialog).getByDisplayValue('业务组织')).not.toBeNull();

    const saved = await confirmDialog(onConfirm);
    expect(saved.map((item) => item.id)).toEqual([ORG_ID]);
    expect(saved[0]).toEqual(expect.objectContaining({
      key: 'organization',
      name: '业务组织',
      enabled: true,
      inputConfig: { control: 'organization' },
    }));
    expect(saved.some((item) => item.key === 'instance_ids' || item.id === HOST_ID)).toBe(false);
  });

  it('shows the host row again after linkage is turned back on', async () => {
    const onConfirm = renderModal(
      [chart(undefined)],
      [organizationRow()],
    );
    const dialog = await screen.findByRole('dialog');

    expect(within(dialog).getByText('instance_ids')).not.toBeNull();
    expect(within(dialog).getByDisplayValue('主机')).not.toBeNull();
    expect(within(dialog).getByDisplayValue('业务组织')).not.toBeNull();

    const saved = await confirmDialog(onConfirm);
    expect(saved.map((item) => item.id).sort()).toEqual([HOST_ID, ORG_ID].sort());
    expect(saved.find((item) => item.id === HOST_ID)).toEqual(expect.objectContaining({
      key: 'instance_ids',
      name: '主机',
      enabled: true,
    }));
    expect(saved.find((item) => item.id === ORG_ID)).toEqual(expect.objectContaining({
      name: '业务组织',
      enabled: true,
      inputConfig: { control: 'organization' },
    }));
  });

  it('keeps a disabled followed row so the component switch stays locked', async () => {
    const onConfirm = renderModal(
      [chart({ instance_ids__string: false })],
      [organizationRow({ enabled: false, name: '业务组织' })],
    );
    const dialog = await screen.findByRole('dialog');

    expect(within(dialog).queryByText('instance_ids')).toBeNull();
    expect(within(dialog).getByDisplayValue('业务组织')).not.toBeNull();
    expect(within(dialog).getByRole('switch').getAttribute('aria-checked')).toBe('false');

    const saved = await confirmDialog(onConfirm);
    expect(saved).toEqual([
      expect.objectContaining({
        id: ORG_ID,
        name: '业务组织',
        enabled: false,
        inputConfig: { control: 'organization' },
      }),
    ]);
  });

  it('keeps scene filter ids when a chart param of the same name is unfollowed', async () => {
    const onConfirm = renderModal(
      [
        {
          i: 'room',
          x: 0,
          y: 0,
          w: 12,
          h: 8,
          name: '3D机房',
          valueConfig: { chartType: 'room3D', sceneWidgetType: 'room3D' },
        },
        {
          i: 'topology',
          x: 0,
          y: 8,
          w: 12,
          h: 8,
          name: '应用拓扑',
          valueConfig: { chartType: 'applicationTopology' },
        },
        chart({
          [`${ROOM_SPLIT_ID}`]: false,
          instance_ids__string: false,
          application_system_id__string: false,
          application_topology_depth__string: false,
        }, {
          dataSourceParams: [
            {
              name: 'server_room_id',
              alias_name: '机房',
              type: 'string',
              filterType: 'filter',
              value: null,
            },
            {
              name: 'application_system_id',
              alias_name: '应用系统',
              type: 'string',
              filterType: 'filter',
              value: null,
            },
            {
              name: 'application_topology_depth',
              alias_name: '展开层级',
              type: 'string',
              filterType: 'filter',
              value: null,
            },
          ],
        }),
      ],
      [],
      [hostSource([
        {
          name: 'server_room_id',
          alias_name: '机房',
          type: 'string',
          filterType: 'filter',
          value: null,
        },
        {
          name: 'application_system_id',
          alias_name: '应用系统',
          type: 'string',
          filterType: 'filter',
          value: null,
        },
        {
          name: 'application_topology_depth',
          alias_name: '展开层级',
          type: 'string',
          filterType: 'filter',
          value: null,
        },
        {
          name: 'instance_ids',
          alias_name: '主机',
          type: 'string',
          filterType: 'filter',
          value: null,
        },
      ])],
    );

    const saved = await confirmDialog(onConfirm);
    const ids = saved.map((item) => item.id);
    expect(ids).toContain(ROOM3D_FILTER_ID);
    expect(ids).toContain(APPLICATION_TOPOLOGY_FILTER_ID);
    expect(ids).toContain(APPLICATION_TOPOLOGY_DEPTH_FILTER_ID);
    expect(ids).not.toContain(ROOM_SPLIT_ID);
    expect(ids).not.toContain(SYSTEM_SPLIT_ID);
    expect(ids).not.toContain(HOST_ID);
    expect(saved.find((item) => item.id === ROOM3D_FILTER_ID)?.name).toBe('机房');
  });
});
